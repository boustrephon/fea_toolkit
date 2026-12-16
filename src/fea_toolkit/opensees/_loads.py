"""Analysis-builder mixin: loads and rigid diaphragms."""

import contextlib
import logging
import math
from typing import Any, Optional

import numpy as np
import openseespy.opensees as ops

from ..model.geometry import (
    area_load_direction,
    beam_load_to_nodal_loads,
    beam_moment_to_nodal_moments,
    get_local_axes,
    polygon_area_3d,
)
from ..model.openings import collect_opening_areas, net_area
from ..model.sap_data import FrameElement
from ..model.tree_utils import collect_descendants

logger = logging.getLogger(__name__)


def _beam_point_force_consistent(a: float, length: float) -> tuple[float, float, float, float]:
    """Cubic-Hermite interpolation factors for a point transverse force.

    A point transverse force ``P`` at parametric position *a* (0..1) on a
    prismatic beam of *length* yields consistent nodal loads ``P*N1`` (force at
    the I-end), ``P*N2`` (moment at the I-end), ``P*N3`` (force at the J-end)
    and ``P*N4`` (moment at the J-end) — the standard work-equivalent pair for
    the cubic Euler-Bernoulli shape functions, reproducing both the resultant
    and its first moment.
    """
    a2 = a * a
    a3 = a2 * a
    n1 = 1.0 - 3.0 * a2 + 2.0 * a3
    n2 = length * (a - 2.0 * a2 + a3)
    n3 = 3.0 * a2 - 2.0 * a3
    n4 = length * (-a2 + a3)
    return n1, n2, n3, n4


def _beam_point_moment_consistent(a: float, length: float) -> tuple[float, float, float, float]:
    """Bending shape-function derivatives for a point *moment* (dN/dx).

    A point bending moment ``M`` at parametric position *a* (0..1) on a
    prismatic beam of *length* yields consistent nodal loads ``M*dN1`` (force
    at the I-end), ``M*dN2`` (moment at the I-end), ``M*dN3`` (force at the
    J-end) and ``M*dN4`` (moment at the J-end), using the derivative of the
    cubic Hermite shape functions w.r.t. ``x``.  A pure moment therefore
    produces a self-equilibrating transverse force pair plus the two end
    bending moments.
    """
    a2 = a * a
    dn1 = 6.0 * (a2 - a) / length
    dn2 = 1.0 - 4.0 * a + 3.0 * a2
    dn3 = 6.0 * (a - a2) / length
    dn4 = -2.0 * a + 3.0 * a2
    return dn1, dn2, dn3, dn4


class LoadMixin:
    """Load-pattern creation, gravity axial-load derivation, and rigid-diaphragm application."""

    def create_loads(
        self,
        pattern_scales: Optional[dict[str, float]] = None,
    ) -> None:
        """Create load patterns on the OpenSees domain.

        Args:
            pattern_scales: Dict mapping pattern name → scale factor.
                If provided, only these patterns are created.  If None,
                all patterns from the mesh model are applied.
        """
        self._create_loads(pattern_scales=pattern_scales)
        self._apply_rigid_diaphragms()

    def remove_load_patterns(self) -> None:
        """Remove the load patterns (and time-series) of the last load pass.

        Used by the build-once static-case runner: the OpenSees domain is
        built once and each case swaps in its own loads.  Removing the
        previous case's patterns before creating the next — and in a
        ``finally`` so a failed case cannot leak its loads into the next —
        keeps loads from accumulating across cases.  Idempotent: removing an
        empty set is a no-op.
        """
        for ptag in list(getattr(self, "_created_pattern_tags", ()) or ()):
            with contextlib.suppress(Exception):
                ops.remove("loadPattern", ptag)
        for ts_tag in list(getattr(self, "_created_ts_tags", ()) or ()):
            with contextlib.suppress(Exception):
                ops.remove("timeSeries", ts_tag)
        self._created_pattern_tags = []
        self._created_ts_tags = []

    @staticmethod
    def _is_gravity_pattern(pattern: Any) -> bool:
        """True for DEAD / SUPERDEAD / GRAVITY-type load patterns."""
        name = str(getattr(pattern, "name", "") or "").upper()
        ptype = str(getattr(pattern, "pattern_type", "") or "").upper()
        swf = float(getattr(pattern, "self_weight_factor", 0.0) or 0.0)
        return (
            ptype.startswith(("DEAD", "SUPER", "GRAV"))
            or name.startswith(("DEAD", "GRAV"))
            or swf > 0.0
        )

    def _is_unsectioned_frame(self, eid: str) -> bool:
        """Whether frame *eid* has no section, so its element is never built.

        The builder skips a frame whose section assignment is empty, but it
        still records a tag for that frame in :attr:`frame_tag_map`.  A load
        emitted against that tag would therefore target a non-existent element
        and be silently dropped by OpenSees — so such loads are detected here
        and routed to the frame's end nodes instead (see
        :meth:`_apply_point_loads` and the distributed / edge load loops).
        """
        return not (self.mesh_model.frame_assignments or {}).get(eid, "")

    def _warn_unsectioned_load(self, frame_id: str, kind: str) -> None:
        """Warn once that a load on a no-section frame was routed to its ends."""
        warned = getattr(self, "_warned_unsectioned_loads", None)
        if warned is None:
            warned = self._warned_unsectioned_loads = set()
        key = (frame_id, kind)
        if key in warned:
            return
        warned.add(key)
        logger.warning(
            "Frame %s has no section (its element is not built); its %s load is "
            "applied as equivalent nodal loads at its end nodes instead.",
            frame_id,
            kind,
        )

    def _top_node_id(self, elem: FrameElement) -> str:
        """ID of the higher-Z end of a frame element (gravity convention)."""
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            return elem.node_j
        return elem.node_j if nj.z >= ni.z else elem.node_i

    def _member_self_weight(self, eid: str) -> float:
        """Total self-weight of a frame element (model force, downward +).

        Scaled by the section's ``WMod`` modifier (1.0 when missing or ``None``;
        an explicit zero suppresses the weight).
        """
        elem = self.mesh_model.frame_elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            return 0.0
        sec_name = self.mesh_model.frame_assignments.get(eid)
        sec = self.mesh_model.sections.get(sec_name) if sec_name else None
        mat = self.mesh_model.materials.get(sec.material) if sec is not None else None
        if sec is None or mat is None:
            return 0.0
        a = float(getattr(sec, "A", 0.0) or 0.0)
        if a <= 0.0 or mat.unit_weight == 0.0:
            return 0.0
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            return 0.0
        L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        # Default to 1.0 only when the modifier is missing or None — an
        # explicit zero suppresses this member's self-weight (so e.g.
        # ``_stack_gravity_axial`` excludes it).
        wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
        wmod = 1.0 if wmod is None else float(wmod)
        return a * mat.unit_weight * L * wmod

    def _member_vertical_gravity_load(self, eid: str, grav_patterns: set) -> float:
        """Total vertical gravity load on a member (model force, downward +).

        Self-weight (scaled by the section's ``WMod`` modifier, with the
        pattern's ``self_weight_factor`` and explicit ``frame_gravity_loads``
        multipliers) plus the vertical component of distributed loads in gravity
        patterns.  Positive = downward (compression at a supporting joint).
        """
        elem = self.mesh_model.frame_elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            return 0.0
        sec_name = self.mesh_model.frame_assignments.get(eid)
        sec = self.mesh_model.sections.get(sec_name) if sec_name else None
        mat = self.mesh_model.materials.get(sec.material) if sec is not None else None
        if sec is None or mat is None:
            return 0.0
        a = float(getattr(sec, "A", 0.0) or 0.0)
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            return 0.0
        L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)

        total = 0.0
        # WMod scales the member self-weight here too, matching the plain
        # self-weight emission path (``_create_loads``) and
        # ``_member_self_weight``.
        wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
        wmod = 1.0 if wmod is None else float(wmod)
        # ── Self-weight (per gravity pattern, with its SWF) ──
        for pname in grav_patterns:
            pat = self.mesh_model.load_patterns.get(pname)
            if pat is None:
                continue
            swf = float(getattr(pat, "self_weight_factor", 0.0) or 0.0)
            if mat.unit_weight != 0.0 and a > 0.0 and swf != 0.0:
                total += a * mat.unit_weight * L * swf * wmod
            # Explicit frame gravity-load multipliers (vertical component)
            for gl in getattr(self.mesh_model, "frame_gravity_loads", []):
                if gl.pattern == pname and gl.frame_id == eid:
                    mz = float(getattr(gl, "multiplier_z", 0.0) or 0.0)
                    if mat.unit_weight != 0.0 and a > 0.0:
                        total += a * mat.unit_weight * L * mz * wmod

        # ── Distributed loads projected onto the global vertical axis ──
        for dl in self.mesh_model.frame_dist_loads:
            if dl.pattern not in grav_patterns or dl.frame_id != eid:
                continue
            gdir = self._load_global_direction(dl, elem)
            span = (
                float(getattr(dl, "rdist_b", 1.0) or 1.0)
                - float(getattr(dl, "rdist_a", 0.0) or 0.0)
            ) * L
            wavg = 0.5 * (
                float(getattr(dl, "val_a", 0.0) or 0.0) + float(getattr(dl, "val_b", 0.0) or 0.0)
            )
            # Positive vertical component (z_down = -1) contributes compression.
            total += -wavg * gdir[2] * span
        return total

    def _load_global_direction(self, dl: Any, elem: FrameElement) -> tuple:
        """Global direction vector of a distributed-load direction string."""
        direction = str(getattr(dl, "direction", "Gravity"))
        if direction == "Gravity":
            return (0.0, 0.0, -1.0)
        if direction == "X":
            return (1.0, 0.0, 0.0)
        if direction == "Y":
            return (0.0, 1.0, 0.0)
        if direction == "Z":
            return (0.0, 0.0, 1.0)
        # Local directions: compute from mesh geometry (ops domain not yet built)
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is not None and nj is not None:
            vec_x = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z])
            if np.linalg.norm(vec_x) > 1e-12:
                try:
                    vx, vy, vz = get_local_axes(vec_x, float(getattr(elem, "angle", 0.0) or 0.0))
                    if direction == "LocalX":
                        return tuple(vx)
                    if direction == "LocalY":
                        return tuple(vy)
                    if direction == "LocalZ":
                        return tuple(vz)
                except Exception:
                    pass
        return (0.0, 0.0, -1.0)

    def _record_span_load(
        self,
        frame_id: str,
        a: float,
        b: float,
        wx_a: float,
        wy_a: float,
        wz_a: float,
        wx_b: float,
        wy_b: float,
        wz_b: float,
        fe: Optional[tuple] = None,
    ) -> None:
        """Append one applied span load to the current case's reconstruction block.

        Records the element-local, case-scaled trapezoid — exactly the
        ``span_loads`` entry
        :func:`~fea_toolkit.model.geometry_frames.member_force_at_t` consumes —
        so the archive can reconstruct the member's interior force diagram.
        *fe* is the element-local **consistent load vector** at the I-end
        ``(N, Vy, Vz, T, My, Mz)`` that a *nodalised* load applied to the nodes
        (the ``i_local`` of ``beam_load_to_nodal_loads``, scaled); it is recorded
        as the ``fe_*`` fields so ``member_force_at_t`` can subtract its
        transport.  ``None`` / omitted is the ``eleLoad`` case — no correction.
        """
        record = {
            "frame_id": frame_id,
            "a": max(0.0, min(1.0, a)),
            "b": max(0.0, min(1.0, b)),
            "wx_a": wx_a,
            "wy_a": wy_a,
            "wz_a": wz_a,
            "wx_b": wx_b,
            "wy_b": wy_b,
            "wz_b": wz_b,
        }
        fe = tuple((fe or ())[:6])
        fe = fe + (0.0,) * (6 - len(fe))
        if any(fe):
            record.update(
                {
                    "fe_fx": fe[0],
                    "fe_fy": fe[1],
                    "fe_fz": fe[2],
                    "fe_mx": fe[3],
                    "fe_my": fe[4],
                    "fe_mz": fe[5],
                }
            )
        if not hasattr(self, "_case_span_loads"):
            self._case_span_loads = []
        self._case_span_loads.append(record)

    def _record_point_load(
        self,
        frame_id: str,
        a: float,
        px: float,
        py: float,
        pz: float,
        fe: Optional[tuple] = None,
        mx: Optional[float] = None,
        my: Optional[float] = None,
        mz: Optional[float] = None,
    ) -> None:
        """Append one applied point load to the current case's reconstruction block.

        Records the element-local, case-scaled point load — the ``point_loads``
        entry :func:`~fea_toolkit.model.geometry_frames.member_force_at_t`
        consumes — so a member's shear step / moment kink is reconstructed.  A
        point *force* stores ``px/py/pz``; a point *moment* stores ``mx/my/mz``
        (the local ``(torsion, bending-y, bending-z)`` components, added by
        ``member_force_at_t`` as a pure moment step with no shear change).  *fe*
        is the element-local **consistent load vector** at the I-end
        ``(N, Vy, Vz, T, My, Mz)`` that a *nodalised* point load applied to the
        nodes (the local I-end consistent pair of ``_apply_point_loads``'s
        ``Corotational`` / ``Moment`` branches); it is recorded as the ``fe_*``
        fields so ``member_force_at_t`` subtracts its transport.  ``None`` /
        omitted is the ``-beamPoint`` case (no correction).
        """
        record = {
            "frame_id": frame_id,
            "a": max(0.0, min(1.0, a)),
            "px": px,
            "py": py,
            "pz": pz,
        }
        for key, val in (("mx", mx), ("my", my), ("mz", mz)):
            if val:
                record[key] = float(val)
        fe = tuple((fe or ())[:6])
        fe = fe + (0.0,) * (6 - len(fe))
        if any(fe):
            record.update(
                {
                    "fe_fx": fe[0],
                    "fe_fy": fe[1],
                    "fe_fz": fe[2],
                    "fe_mx": fe[3],
                    "fe_my": fe[4],
                    "fe_mz": fe[5],
                }
            )
        if not hasattr(self, "_case_point_loads"):
            self._case_point_loads = []
        self._case_point_loads.append(record)

    @staticmethod
    def _element_is_vertical(elem: FrameElement, nodes: dict) -> bool:
        """True when the element is aligned with the global Z axis (a column).

        Only Z-aligned members qualify as "the column directly above" for
        the gravity-axial recursion in :meth:`_stack_gravity_axial`.  An
        *axis*-aligned check would also flag horizontal roof beams, whose
        self-weights and floor loads are already covered by
        :meth:`_member_vertical_gravity_load` — recursing into them
        double-counts the whole roof grid and inflates ``P_g``.
        """
        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            return False
        dx = nj.x - ni.x
        dy = nj.y - ni.y
        dz = nj.z - ni.z
        L = math.hypot(dx, dy, dz)
        if L <= 0.0:
            return False
        return abs(dz) / L > 0.99

    def _stack_gravity_axial(self, eid: str, _visiting: Optional[set] = None) -> float:
        """Tributary gravity axial force at the top of a column (compression +).

        Recurses up the vertical column stack so multi-storey columns pick
        up the storeys above: at each joint the joint loads plus one half
        of every non-column member's vertical gravity load are summed, and
        the column above contributes its own self-weight and its top joint
        tributary.  A ``column_gravity_loads`` override always wins over
        this estimate (see :meth:`_derive_gravity_axial_loads`).
        """
        _visiting = set() if _visiting is None else _visiting
        if eid in _visiting:
            return 0.0
        _visiting = _visiting | {eid}
        elem = self.mesh_model.frame_elements.get(eid)
        if elem is None:
            return 0.0
        grav = {n for n, p in self.mesh_model.load_patterns.items() if self._is_gravity_pattern(p)}
        top_id = self._top_node_id(elem)
        nodes = self.mesh_model.nodes
        P = 0.0
        # Joint loads at the column top (vertical component, compression +)
        for jl in self.mesh_model.joint_loads:
            if jl.pattern in grav and jl.node_id == top_id:
                P += max(-float(getattr(jl, "fz", 0.0) or 0.0), 0.0)
        # Members framing into the top joint
        for eid2, elem2 in self.mesh_model.frame_elements.items():
            if eid2 == eid or getattr(elem2, "inactive", False):
                continue
            if top_id not in (elem2.node_i, elem2.node_j):
                continue
            if self._element_is_vertical(elem2, nodes):
                # Column directly above: its self-weight is carried at its
                # base (= this joint) plus the axial at its own top.
                P += self._member_self_weight(eid2) + self._stack_gravity_axial(eid2, _visiting)
            else:
                P += 0.5 * self._member_vertical_gravity_load(eid2, grav)
        return max(P, 0.0)

    def _derive_gravity_axial_loads(self, col_ids: list) -> dict[str, float]:
        """Per-column operating gravity axial load ``P_g`` (compression +).

        Explicit ``column_gravity_loads`` overrides win; otherwise the
        tributary estimate of :meth:`_stack_gravity_axial` is used.
        """
        overrides = self.config.get("column_gravity_loads") or {}
        result: dict[str, float] = {}
        for eid in col_ids:
            if eid in overrides:
                result[eid] = float(overrides[eid] or 0.0)
            else:
                result[eid] = self._stack_gravity_axial(eid)
        return result

    def _rejects_partial_span_eleload(self) -> bool:
        """True when the current domain's beam-columns mishandle partial-span eleLoad.

        ``dispBeamColumn`` / ``dispBeamColumnNL`` silently drop any
        ``-beamUniform`` load carrying partial-span ``a b`` arguments
        (``DispBeamColumn3d::addLoad() -- load type unknown``), while
        ``mixedBeamColumn`` and ``ElasticTimoshenkoBeam`` ignore the partial-span
        bounds and apply the load as if it were full-span.  All four therefore
        need partial-span and non-uniform distributed *force* loads to fall back
        to statically-equivalent nodal loads; ``elasticBeamColumn``,
        ``forceBeamColumn`` and ``nonlinearBeamColumn`` apply them correctly.

        The element type is read from the most recent ``build_domain()``
        overrides (``_last_build_overrides``), because ``build_domain()``
        restores ``self.config["element_type"]`` after the fiber rebuild.
        """
        overrides = getattr(self, "_last_build_overrides", None) or {}
        elem_type = overrides.get("element_type") or self.config.get(
            "element_type", "elasticBeamColumn"
        )
        return elem_type in (
            "dispBeamColumn",
            "dispBeamColumnNL",
            "mixedBeamColumn",
            "ElasticTimoshenkoBeam",
        )

    def _uses_corotational_transform(self) -> bool:
        """True when the current domain's frames use a Corotational transformation.

        ``Corotational`` does not support ``eleLoad`` in 3D (the element drops
        the load), so beam-distributed loads must fall back to
        statically-equivalent nodal loads and beam-point loads to their
        consistent nodal loads (transverse via the cubic-Hermite shape
        functions, axial via linear interpolation).  The transformation type is
        read from the most recent ``build_domain()`` overrides — the same source
        :meth:`_rejects_partial_span_eleload` uses.
        """
        overrides = getattr(self, "_last_build_overrides", None) or {}
        config = getattr(self, "config", None) or {}
        transf = overrides.get("geom_transf_type") or config.get("geom_transf_type", "Linear")
        return transf == "Corotational"

    def _apply_point_loads(
        self, pname: str, point_loads: list, elements: dict, scale: float
    ) -> float:
        """Emit one pattern's frame point loads, returning their ``|value|`` total.

        Point forces — transverse *and* axial — use ``eleLoad -beamPoint`` (the
        ``Py Pz xL Px`` form, an exact interior diagram).  Point moments have no
        ``-beamPoint`` form, so the bending components fall back to their
        consistent nodal loads (transverse forces plus end moments) via the
        cubic-Hermite shape-function derivatives, while the torsion component
        keeps a linear ``1-rdist`` / ``rdist`` split.  Under a ``Corotational``
        transformation neither eleLoad form works in 3D, so forces fall back to
        the same consistent nodal loads — transverse via the shape functions,
        axial via linear interpolation — warned once per member+type.
        """
        total = 0.0
        warned = getattr(self, "_warned_point_fallback", None)
        if warned is None:
            warned = self._warned_point_fallback = set()

        local_map = {
            "LocalX": (1.0, 0.0, 0.0),
            "LocalY": (0.0, 1.0, 0.0),
            "LocalZ": (0.0, 0.0, 1.0),
        }
        dir_map = {
            "Gravity": (0.0, 0.0, -1.0),
            "X": (1.0, 0.0, 0.0),
            "Y": (0.0, 1.0, 0.0),
            "Z": (0.0, 0.0, 1.0),
        }

        for pl in point_loads:
            if pl.pattern != pname:
                continue
            tag = self.frame_tag_map.get(pl.frame_id)
            if tag is None:
                continue
            elem = elements.get(pl.frame_id)
            if elem is None or getattr(elem, "inactive", False):
                continue
            ni = self.mesh_model.nodes.get(elem.node_i)
            nj = self.mesh_model.nodes.get(elem.node_j)
            if ni is None:
                continue

            value = pl.value * scale
            vx, vy, vz = self.get_local_axes(elem)
            T = np.column_stack([vx, vy, vz])
            # Normalize the direction once so a whitespace-padded spelling
            # (e.g. " X ") projects identically to the shared projection helper.
            direction = str(getattr(pl, "direction", "") or "").strip()
            if direction in local_map:
                g_local = np.array(local_map[direction])
                g_global = T @ g_local
            else:
                g_global = np.array(dir_map.get(direction, (0.0, 0.0, 0.0)))
                g_local = np.linalg.solve(T, g_global)

            totals = self._point_load_totals.setdefault(
                pname, dict.fromkeys(("fx", "fy", "fz", "mx", "my", "mz"), 0.0)
            )
            if pl.load_type == "Moment":
                mx, my, mz = (value * g_global).tolist()
                rdist = max(0.0, min(1.0, float(pl.rdist)))
                length = (
                    math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z) if nj is not None else 0.0
                )
                # Decompose the global moment into torsion (about the member
                # axis, local X) and the two bending components (about local Y
                # and local Z).
                m_local = T.T @ np.array([mx, my, mz])
                m_t, m_by, m_bz = float(m_local[0]), float(m_local[1]), float(m_local[2])
                if length > 0.0:
                    dn1, dn2, dn3, dn4 = _beam_point_moment_consistent(rdist, length)
                    f_i_local = np.array([0.0, m_bz * dn1, -m_by * dn1])
                    f_j_local = np.array([0.0, m_bz * dn3, -m_by * dn3])
                    m_i_local = np.array([m_t * (1.0 - rdist), m_by * dn2, m_bz * dn2])
                    m_j_local = np.array([m_t * rdist, m_by * dn4, m_bz * dn4])
                else:
                    # Degenerate element (no J-end or zero length): keep only
                    # the torsion split; the bending terms have no span.
                    f_i_local = np.zeros(3)
                    f_j_local = np.zeros(3)
                    m_i_local = np.array([m_t * (1.0 - rdist), 0.0, 0.0])
                    m_j_local = np.array([m_t * rdist, 0.0, 0.0])
                f_i = (T @ f_i_local).tolist()
                f_j = (T @ f_j_local).tolist()
                m_i = (T @ m_i_local).tolist()
                m_j = (T @ m_j_local).tolist()
                ops.load(ni.node_tag, f_i[0], f_i[1], f_i[2], m_i[0], m_i[1], m_i[2])
                if nj is not None:
                    ops.load(nj.node_tag, f_j[0], f_j[1], f_j[2], m_j[0], m_j[1], m_j[2])
                # Record the point moment with its consistent-load correction
                # (schema v10) and its local moment components, so the interior
                # moment step (no shear change) is reconstructed.
                fe_i = (
                    float(f_i_local[0]),
                    float(f_i_local[1]),
                    float(f_i_local[2]),
                    float(m_i_local[0]),
                    float(m_i_local[1]),
                    float(m_i_local[2]),
                )
                self._record_point_load(
                    pl.frame_id, rdist, 0.0, 0.0, 0.0, fe=fe_i, mx=m_t, my=m_by, mz=m_bz
                )
                totals["mx"] += mx
                totals["my"] += my
                totals["mz"] += mz
                key = (pl.frame_id, "Moment")
                if key not in warned:
                    warned.add(key)
                    logger.warning(
                        "Frame point moment on %s has no eleLoad form — applied as "
                        "consistent nodal loads (bending via the shape-function "
                        "derivatives, torsion via a linear end split).",
                        pl.frame_id,
                    )
                total += abs(value)
                continue

            local = value * g_local
            lx, ly, lz = float(local[0]), float(local[1]), float(local[2])
            rdist = max(0.0, min(1.0, float(pl.rdist)))
            gfx, gfy, gfz = (value * g_global).tolist()
            if self._is_unsectioned_frame(pl.frame_id):
                # A no-section frame is never built, so there is no element to
                # receive an ``eleLoad``.  Apply the point force as a simple
                # linear split between the frame's end nodes (force only — the
                # endpoints are what the "None" frame actually connects to).
                self._warn_unsectioned_load(pl.frame_id, "point")
                ops.load(
                    ni.node_tag,
                    gfx * (1.0 - rdist),
                    gfy * (1.0 - rdist),
                    gfz * (1.0 - rdist),
                    0.0,
                    0.0,
                    0.0,
                )
                if nj is not None:
                    ops.load(
                        nj.node_tag,
                        gfx * rdist,
                        gfy * rdist,
                        gfz * rdist,
                        0.0,
                        0.0,
                        0.0,
                    )
            elif self._uses_corotational_transform():
                # Corotational drops eleLoad in 3D — replace the beam point
                # load with its consistent nodal loads: transverse components
                # via the cubic-Hermite shape functions (nodal forces *and* end
                # moments), the axial component via linear interpolation.
                length = (
                    math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z) if nj is not None else 0.0
                )
                if length > 0.0:
                    n1, n2, n3, n4 = _beam_point_force_consistent(rdist, length)
                    f_i_local = np.array([lx * (1.0 - rdist), ly * n1, lz * n1])
                    f_j_local = np.array([lx * rdist, ly * n3, lz * n3])
                    m_i_local = np.array([0.0, -lz * n2, ly * n2])
                    m_j_local = np.array([0.0, -lz * n4, ly * n4])
                else:
                    # Degenerate element: keep only the axial linear split.
                    f_i_local = np.array([lx * (1.0 - rdist), 0.0, 0.0])
                    f_j_local = np.array([lx * rdist, 0.0, 0.0])
                    m_i_local = np.zeros(3)
                    m_j_local = np.zeros(3)
                f_i = (T @ f_i_local).tolist()
                f_j = (T @ f_j_local).tolist()
                m_i = (T @ m_i_local).tolist()
                m_j = (T @ m_j_local).tolist()
                ops.load(ni.node_tag, f_i[0], f_i[1], f_i[2], m_i[0], m_i[1], m_i[2])
                if nj is not None:
                    ops.load(nj.node_tag, f_j[0], f_j[1], f_j[2], m_j[0], m_j[1], m_j[2])
                # Record the point load with its consistent-load correction
                # (schema v10): the solved end force already carries the
                # consistent nodal pair, so record it so the reconstruction can
                # subtract it and recover the true shear step / moment kink.
                fe_i = (
                    float(f_i_local[0]),
                    float(f_i_local[1]),
                    float(f_i_local[2]),
                    float(m_i_local[0]),
                    float(m_i_local[1]),
                    float(m_i_local[2]),
                )
                self._record_point_load(pl.frame_id, rdist, lx, ly, lz, fe=fe_i)
                key = (pl.frame_id, "Force")
                if key not in warned:
                    warned.add(key)
                    logger.warning(
                        "Frame point force on %s has no eleLoad form under a "
                        "Corotational transformation — applied as consistent nodal "
                        "loads (transverse via shape functions, axial via linear "
                        "interpolation).",
                        pl.frame_id,
                    )
            elif abs(lx) > 1e-12 or abs(ly) > 1e-12 or abs(lz) > 1e-12:
                ops.eleLoad("-ele", tag, "-type", "-beamPoint", ly, lz, rdist, lx)
                self._record_point_load(pl.frame_id, rdist, lx, ly, lz)
            totals["fx"] += gfx
            totals["fy"] += gfy
            totals["fz"] += gfz
            total += abs(value)
        return total

    def _create_loads(
        self,
        pattern_scales: Optional[dict[str, float]] = None,
    ) -> None:
        """Create OpenSees load patterns from MeshModel data."""

        elements = self.mesh_model.frame_elements
        assignments = self.mesh_model.frame_assignments
        dist_loads = self.mesh_model.frame_dist_loads
        edge_loads = self.edge_loads_from_areas
        openings = collect_opening_areas(self.mesh_model.area_elements)

        # Frame point loads (FRAME LOADS - POINT) are parsed and visualised;
        # they are now propagated to OpenSees (see _apply_point_loads).
        _point_loads = getattr(self.mesh_model, "frame_point_loads", None) or []

        patterns_created: set = set()
        self.load_totals = {}
        self._sw_load_totals = {}
        self._gravity_load_totals = {}
        self._joint_load_totals = {}
        self._dist_load_totals = {}
        self._point_load_totals = {}
        # Span loads actually applied via ``eleLoad`` this pass (element-local,
        # case-scaled trapezoids) — the P19 Option A reconstruction input.
        self._case_span_loads: list[dict] = []
        self._case_point_loads: list[dict] = []
        # Tags of the load patterns / time-series created by this pass, so
        # remove_load_patterns() can delete them before the next build-once case.
        self._created_pattern_tags: list[int] = []
        self._created_ts_tags: list[int] = []

        # ── Pre-compute frame + area self-weight per-node ────────
        # Stored as a list of (node_tag, fz) tuples; applied per-pattern
        # during the pattern loop below if the pattern's swf > 0.
        _sw_node_loads: list[tuple[int, float]] = []
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            # Reuse the WMod-scaled member self-weight so the emitted
            # self-weight agrees with the gravity-axial tributary estimate
            # (``_member_self_weight`` applies ``WMod``, preserving an
            # explicit zero).
            total_w = self._member_self_weight(eid)
            if total_w <= 0.0:
                continue
            nd_i = self.mesh_model.nodes.get(elem.node_i)
            nd_j = self.mesh_model.nodes.get(elem.node_j)
            if nd_i is not None:
                _sw_node_loads.append((nd_i.node_tag, -total_w * 0.5))
            if nd_j is not None:
                _sw_node_loads.append((nd_j.node_tag, -total_w * 0.5))

        # ── Area element self-weight ─────────────────────────────
        from ..model.sap_data import ShellSection as _ShellSec

        for aid, area in self.mesh_model.area_elements.items():
            if getattr(area, "inactive", False):
                continue
            sec_name = self.mesh_model.area_assignments.get(aid, "")
            sec = self.mesh_model.sections.get(sec_name)
            if sec is None or not isinstance(sec, _ShellSec):
                continue
            mat = self.mesh_model.materials.get(sec.material)
            if mat is None or mat.unit_weight == 0:
                continue
            t = getattr(sec, "thickness", 0.0)
            if t <= 0:
                continue
            poly = [self.mesh_model.nodes.get(nid) for nid in area.node_ids]
            poly = [nd for nd in poly if nd is not None]
            if len(poly) < 3:
                continue
            area_3d = net_area(self.mesh_model, area, openings=openings)
            total_w = area_3d * t * mat.unit_weight
            n_corners = len(poly)
            for nd in poly:
                _sw_node_loads.append((nd.node_tag, -total_w / n_corners))

        # Pattern loop — deterministic tag generation
        all_patterns = set()
        for ld in dist_loads:
            all_patterns.add(ld.pattern)
        for ld in edge_loads:
            all_patterns.add(ld.pattern)
        for pl in _point_loads:
            all_patterns.add(pl.pattern)
        for jl in getattr(self.mesh_model, "joint_loads", []):
            all_patterns.add(jl.pattern)
        for gl in getattr(self.mesh_model, "frame_gravity_loads", []):
            all_patterns.add(gl.pattern)
        for agl in getattr(self.mesh_model, "area_gravity_loads", []):
            all_patterns.add(agl.pattern)
        for aul in getattr(self.mesh_model, "area_uniform_loads", []):
            all_patterns.add(aul.pattern)
        # Include patterns with self_weight_factor > 0 so their self-weight
        # can be activated even when they have no explicit load entries.
        for pn, lp in self.mesh_model.load_patterns.items():
            if abs(getattr(lp, "self_weight_factor", 0.0)) > 1e-12:
                all_patterns.add(pn)
        # Assign deterministic tags based on sorted pattern names
        _pat_tags = {pname: (1000 + i, 100 + i) for i, pname in enumerate(sorted(all_patterns))}

        for pname in sorted(all_patterns):
            if pattern_scales is not None and pname not in pattern_scales:
                continue
            scale = pattern_scales.get(pname, 1.0) if pattern_scales else 1.0

            ts_tag, ptag = _pat_tags.get(pname, (1000, 100))
            ops.timeSeries("Linear", ts_tag)
            ops.pattern("Plain", ptag, ts_tag)
            patterns_created.add(pname)
            self._created_ts_tags.append(ts_tag)
            self._created_pattern_tags.append(ptag)

            load_total = 0.0

            # Frame distributed loads
            for ld in dist_loads:
                if ld.pattern != pname:
                    continue
                tag = self.frame_tag_map.get(ld.frame_id)
                if tag is None:
                    continue
                elem = elements.get(ld.frame_id)
                if elem is None or getattr(elem, "inactive", False):
                    continue
                ni = self.mesh_model.nodes.get(elem.node_i)
                nj = self.mesh_model.nodes.get(elem.node_j)
                if ni is None or nj is None:
                    continue

                # Uniform distributed *moments* (e.g. ETABS ``UNIFM``) have no
                # ``eleLoad`` form, so they are replaced by statically
                # equivalent nodal end moments ``m·L/2`` about the load axis.
                if getattr(ld, "load_type", "Force") == "Moment":
                    node_coords = {
                        elem.node_i: (ni.x, ni.y, ni.z),
                        elem.node_j: (nj.x, nj.y, nj.z),
                    }
                    _L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                    nodal = beam_moment_to_nodal_moments(ld, elem, node_coords, _L)
                    if nodal is None:
                        logger.warning(
                            "Frame distributed moment on %s has non-moment direction %r — skipped.",
                            ld.frame_id,
                            ld.direction,
                        )
                        continue
                    m_i, m_j = nodal["i"], nodal["j"]
                    # ``pattern_scales`` scales force loads via ``val_a``/``val_b``
                    # above; the moment branch derives nodal moments from the
                    # unscaled load, so apply the scale here (forces are zero).
                    m_i = {k: v * scale for k, v in m_i.items()}
                    m_j = {k: v * scale for k, v in m_j.items()}
                    ops.load(ni.node_tag, 0.0, 0.0, 0.0, m_i["mx"], m_i["my"], m_i["mz"])
                    ops.load(nj.node_tag, 0.0, 0.0, 0.0, m_j["mx"], m_j["my"], m_j["mz"])
                    if pname not in self._dist_load_totals:
                        self._dist_load_totals[pname] = dict.fromkeys(
                            ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                        )
                    for _k in ("mx", "my", "mz"):
                        self._dist_load_totals[pname][_k] += m_i[_k] + m_j[_k]
                    continue

                wa = ld.val_a * scale
                wb = ld.val_b * scale
                aL = ld.rdist_a
                bL = ld.rdist_b

                vx, vy, vz = self.get_local_axes(elem)
                T = np.column_stack([vx, vy, vz])
                local_map = {
                    "LocalX": (1.0, 0.0, 0.0),
                    "LocalY": (0.0, 1.0, 0.0),
                    "LocalZ": (0.0, 0.0, 1.0),
                }
                # Normalize the direction once so a whitespace-padded spelling
                # (e.g. " X ") projects identically to the shared projection
                # helper (``span_load_local_intensities`` strips too).
                direction = str(getattr(ld, "direction", "") or "").strip()
                if direction in local_map:
                    # Local directions are already in the element frame.
                    g_local = np.array(local_map[direction])
                    gx, gy, gz = T @ g_local
                else:
                    dir_map = {
                        "Gravity": (0, 0, -1),
                        "X": (1, 0, 0),
                        "Y": (0, 1, 0),
                        "Z": (0, 0, 1),
                    }
                    gx, gy, gz = dir_map.get(direction, (0, 0, 0))
                    g_local = np.linalg.solve(T, np.array([gx, gy, gz]))
                wy_a = g_local[1] * wa
                wz_a = g_local[2] * wa
                wx_a = g_local[0] * wa
                wy_b = g_local[1] * wb
                wz_b = g_local[2] * wb
                wx_b = g_local[0] * wb

                is_uniform = abs(wa - wb) < 1e-12
                is_full_span = abs(aL) < 1e-12 and abs(bL - 1.0) < 1e-12

                # ``dispBeamColumn`` (the default fiber pushover element)
                # silently drops partial-span ``-beamUniform`` loads, so apply
                # the statically-equivalent (consistent) nodal pair instead —
                # preserving the correct resultant (verified against support
                # reactions).  The span load is recorded with its consistent
                # load vector (fe) so the interior force diagram is still
                # reconstructed exactly (schema v9); the remaining "fiber
                # demands are approximate" gap is the P50 subdivision concern.
                if self._is_unsectioned_frame(ld.frame_id):
                    # A no-section frame is never built, so there is no element
                    # to receive an ``eleLoad``.  Apply the distributed load's
                    # total force to the frame's end nodes (force only — the
                    # endpoints are what the "None" frame actually connects to).
                    self._warn_unsectioned_load(ld.frame_id, "distributed")
                    _L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                    nodal = beam_load_to_nodal_loads(
                        ld,
                        elem,
                        {
                            elem.node_i: (ni.x, ni.y, ni.z),
                            elem.node_j: (nj.x, nj.y, nj.z),
                        },
                        _L,
                    )
                    n_i = {k: v * scale for k, v in nodal["i"].items()}
                    n_j = {k: v * scale for k, v in nodal["j"].items()}
                    ops.load(ni.node_tag, n_i["fx"], n_i["fy"], n_i["fz"], 0.0, 0.0, 0.0)
                    ops.load(nj.node_tag, n_j["fx"], n_j["fy"], n_j["fz"], 0.0, 0.0, 0.0)
                elif self._uses_corotational_transform() or (
                    self._rejects_partial_span_eleload() and not (is_uniform and is_full_span)
                ):
                    _L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                    nodal = beam_load_to_nodal_loads(
                        ld,
                        elem,
                        {
                            elem.node_i: (ni.x, ni.y, ni.z),
                            elem.node_j: (nj.x, nj.y, nj.z),
                        },
                        _L,
                    )
                    n_i = {k: v * scale for k, v in nodal["i"].items()}
                    n_j = {k: v * scale for k, v in nodal["j"].items()}
                    ops.load(
                        ni.node_tag,
                        n_i["fx"],
                        n_i["fy"],
                        n_i["fz"],
                        n_i["mx"],
                        n_i["my"],
                        n_i["mz"],
                    )
                    ops.load(
                        nj.node_tag,
                        n_j["fx"],
                        n_j["fy"],
                        n_j["fz"],
                        n_j["mx"],
                        n_j["my"],
                        n_j["mz"],
                    )
                    # Record the span load with its consistent-load correction
                    # (schema v9): the solved end force already carries the
                    # consistent nodal pair, so record it so the reconstruction
                    # can subtract it and recover the true interior.
                    fe_i = tuple(float(v) * scale for v in nodal["i_local"])
                    self._record_span_load(
                        ld.frame_id, aL, bL, wx_a, wy_a, wz_a, wx_b, wy_b, wz_b, fe=fe_i
                    )
                elif is_uniform and is_full_span:
                    ops.eleLoad("-ele", tag, "-type", "-beamUniform", wy_a, wz_a, wx_a)
                    self._record_span_load(ld.frame_id, aL, bL, wx_a, wy_a, wz_a, wx_b, wy_b, wz_b)
                elif is_uniform:
                    ops.eleLoad("-ele", tag, "-type", "-beamUniform", wy_a, wz_a, wx_a, aL, bL)
                    self._record_span_load(ld.frame_id, aL, bL, wx_a, wy_a, wz_a, wx_b, wy_b, wz_b)
                else:
                    L_seg = bL - aL
                    for i in range(4):
                        seg_a = aL + i * L_seg / 4
                        seg_b = aL + (i + 1) * L_seg / 4
                        xi = (i + 0.5) / 4
                        seg_wx = wx_a + (wx_b - wx_a) * xi
                        seg_wy = wy_a + (wy_b - wy_a) * xi
                        seg_wz = wz_a + (wz_b - wz_a) * xi
                        ops.eleLoad(
                            "-ele",
                            tag,
                            "-type",
                            "-beamUniform",
                            seg_wy,
                            seg_wz,
                            seg_wx,
                            seg_a,
                            seg_b,
                        )
                        self._record_span_load(
                            ld.frame_id,
                            seg_a,
                            seg_b,
                            seg_wx,
                            seg_wy,
                            seg_wz,
                            seg_wx,
                            seg_wy,
                            seg_wz,
                        )

                load_total += abs(wa + wb) * 0.5 * abs(bL - aL)

                # Per-component applied total (for equilibrium verification).
                # val_a/b are intensities (force/length); the total force is
                # the average intensity over the parametric span, multiplied
                # by the element length, projected on the global direction.
                if getattr(ld, "load_type", "Force") != "Moment":
                    _L_elem = math.sqrt(
                        (nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2
                    )
                    if pname not in self._dist_load_totals:
                        self._dist_load_totals[pname] = dict.fromkeys(
                            ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                        )
                    _avg = (wa + wb) * 0.5 * abs(bL - aL) * _L_elem
                    self._dist_load_totals[pname]["fx"] += _avg * gx
                    self._dist_load_totals[pname]["fy"] += _avg * gy
                    self._dist_load_totals[pname]["fz"] += _avg * gz

            # Frame point loads (FRAME LOADS - POINT)
            load_total += self._apply_point_loads(pname, _point_loads, elements, scale)

            # Edge loads (from area-to-frame conversion)
            for ld in edge_loads:
                if ld.pattern != pname:
                    continue
                tag = self.frame_tag_map.get(ld.frame_id)
                if tag is None:
                    continue
                # Look up the unsplit (original) frame element to get
                # its local axes for projecting the global direction.
                elem = self.mesh_model.frame_elements.get(ld.frame_id)
                if elem is None or getattr(elem, "inactive", False):
                    continue
                ni = self.mesh_model.nodes.get(elem.node_i)
                nj = self.mesh_model.nodes.get(elem.node_j)
                if ni is None or nj is None:
                    continue
                try:
                    vx, vy, vz = self.get_local_axes(elem)
                except Exception:
                    continue
                # Determine the global direction vector
                if ld.direction == "Gravity":
                    gdir = np.array([0.0, 0.0, -1.0])
                elif ld.direction == "X":
                    gdir = np.array([1.0, 0.0, 0.0])
                elif ld.direction == "Y":
                    gdir = np.array([0.0, 1.0, 0.0])
                elif ld.direction == "Z":
                    gdir = np.array([0.0, 0.0, 1.0])
                elif ld.direction == "LocalX":
                    gdir = vx
                elif ld.direction == "LocalY":
                    gdir = vy
                elif ld.direction == "LocalZ":
                    gdir = vz
                else:
                    gdir = np.array([0.0, 0.0, -1.0])
                wa = ld.val_a * scale
                wb = ld.val_b * scale
                a_overL = max(0.0, min(1.0, ld.rdist_a))
                b_overL = max(0.0, min(1.0, ld.rdist_b))
                # Project global direction onto local axes
                wx_a = wa * np.dot(gdir, vx)
                wy_a = wa * np.dot(gdir, vy)
                wz_a = wa * np.dot(gdir, vz)
                wx_b = wb * np.dot(gdir, vx)
                wy_b = wb * np.dot(gdir, vy)
                wz_b = wb * np.dot(gdir, vz)
                # Apply using the same approach as the legacy Builder
                is_uniform = abs(wa - wb) < 1e-6
                is_full_span = abs(a_overL) < 1e-12 and abs(b_overL - 1.0) < 1e-12
                # ``dispBeamColumn`` drops partial-span eleLoad and
                # ``Corotational`` drops eleLoad entirely in 3D — fall back to
                # the statically-equivalent (consistent) nodal pair.  The span
                # load is recorded with its consistent load vector (fe) so the
                # interior is reconstructed exactly (see ``_record_span_load``).
                if self._is_unsectioned_frame(ld.frame_id):
                    # A no-section frame is never built: apply the edge load's
                    # total force to the frame's end nodes (force only).
                    self._warn_unsectioned_load(ld.frame_id, "edge")
                    _L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                    nodal = beam_load_to_nodal_loads(
                        ld,
                        elem,
                        {
                            elem.node_i: (ni.x, ni.y, ni.z),
                            elem.node_j: (nj.x, nj.y, nj.z),
                        },
                        _L,
                    )
                    n_i = {k: v * scale for k, v in nodal["i"].items()}
                    n_j = {k: v * scale for k, v in nodal["j"].items()}
                    ops.load(ni.node_tag, n_i["fx"], n_i["fy"], n_i["fz"], 0.0, 0.0, 0.0)
                    ops.load(nj.node_tag, n_j["fx"], n_j["fy"], n_j["fz"], 0.0, 0.0, 0.0)
                elif self._uses_corotational_transform() or (
                    self._rejects_partial_span_eleload() and not (is_uniform and is_full_span)
                ):
                    _L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                    nodal = beam_load_to_nodal_loads(
                        ld,
                        elem,
                        {
                            elem.node_i: (ni.x, ni.y, ni.z),
                            elem.node_j: (nj.x, nj.y, nj.z),
                        },
                        _L,
                    )
                    n_i = {k: v * scale for k, v in nodal["i"].items()}
                    n_j = {k: v * scale for k, v in nodal["j"].items()}
                    ops.load(
                        ni.node_tag,
                        n_i["fx"],
                        n_i["fy"],
                        n_i["fz"],
                        n_i["mx"],
                        n_i["my"],
                        n_i["mz"],
                    )
                    ops.load(
                        nj.node_tag,
                        n_j["fx"],
                        n_j["fy"],
                        n_j["fz"],
                        n_j["mx"],
                        n_j["my"],
                        n_j["mz"],
                    )
                    # Record the span load with its consistent-load correction
                    # (schema v9), as for the frame-distributed fallback above.
                    fe_i = tuple(float(v) * scale for v in nodal["i_local"])
                    self._record_span_load(
                        ld.frame_id,
                        a_overL,
                        b_overL,
                        wx_a,
                        wy_a,
                        wz_a,
                        wx_b,
                        wy_b,
                        wz_b,
                        fe=fe_i,
                    )
                elif is_uniform and is_full_span:
                    ops.eleLoad("-ele", tag, "-type", "-beamUniform", wy_a, wz_a, wx_a)
                    self._record_span_load(
                        ld.frame_id, a_overL, b_overL, wx_a, wy_a, wz_a, wx_b, wy_b, wz_b
                    )
                elif is_uniform:
                    ops.eleLoad(
                        "-ele", tag, "-type", "-beamUniform", wy_a, wz_a, wx_a, a_overL, b_overL
                    )
                    self._record_span_load(
                        ld.frame_id, a_overL, b_overL, wx_a, wy_a, wz_a, wx_b, wy_b, wz_b
                    )
                else:
                    # Non-uniform → decompose into partial-span segments
                    N = 4
                    span_frac = b_overL - a_overL
                    for i in range(N):
                        seg_a = a_overL + i * span_frac / N
                        seg_b = a_overL + (i + 1) * span_frac / N
                        xi = (i + 0.5) / N
                        wy_mid = wy_a + (wy_b - wy_a) * xi
                        wz_mid = wz_a + (wz_b - wz_a) * xi
                        wx_mid = wx_a + (wx_b - wx_a) * xi
                        ops.eleLoad(
                            "-ele",
                            tag,
                            "-type",
                            "-beamUniform",
                            wy_mid,
                            wz_mid,
                            wx_mid,
                            seg_a,
                            seg_b,
                        )
                        self._record_span_load(
                            ld.frame_id,
                            seg_a,
                            seg_b,
                            wx_mid,
                            wy_mid,
                            wz_mid,
                            wx_mid,
                            wy_mid,
                            wz_mid,
                        )
                load_total += abs(wa) * abs(b_overL - a_overL)

                # Per-component applied total (for equilibrium verification).
                # Edge loads are intensities (force/length); the total force
                # is the average intensity over the parametric span times the
                # element length, projected on the global direction.
                _L_elem = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                if pname not in self._dist_load_totals:
                    self._dist_load_totals[pname] = dict.fromkeys(
                        ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                    )
                _avg = (wa + wb) * 0.5 * abs(b_overL - a_overL) * _L_elem
                self._dist_load_totals[pname]["fx"] += _avg * float(gdir[0])
                self._dist_load_totals[pname]["fy"] += _avg * float(gdir[1])
                self._dist_load_totals[pname]["fz"] += _avg * float(gdir[2])

            # ── Self-weight for this pattern ────────────────────────
            # Apply if the pattern has self_weight_factor > 0 (e.g. DEAD swf=1).
            # Look up the pattern's swf from MeshModel load_patterns (passed
            # through from SAP2000 by the Preprocessor).
            _lp = self.mesh_model.load_patterns.get(pname)
            swf = getattr(_lp, "self_weight_factor", 0.0) if _lp else 0.0
            if abs(swf) > 1e-12:
                sw_scale = swf * scale
                sw_total = 0.0
                _sw_fz_total = 0.0
                for node_tag, fz in _sw_node_loads:
                    ops.load(node_tag, 0.0, 0.0, fz * sw_scale, 0.0, 0.0, 0.0)
                    sw_total += abs(fz * sw_scale)
                    _sw_fz_total += fz * sw_scale
                # Store per-pattern for check_self_weight_consistency
                if pname not in self._sw_load_totals:
                    self._sw_load_totals[pname] = dict.fromkeys(
                        ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                    )
                self._sw_load_totals[pname]["fz"] += _sw_fz_total
                load_total += sw_total

            # ── Joint loads (SAP2000 "JOINT LOADS - FORCE") ──────────
            # Point forces/moments at joints are applied as nodal loads.
            # Previously these were parsed and carried through the
            # Preprocessor but never emitted to the OpenSees domain
            # (Gap 4 discovery — the Vecchio & Emara benchmark's 700 kN
            # column loads were silently dropped).
            for jl in getattr(self.mesh_model, "joint_loads", []):
                if jl.pattern != pname:
                    continue
                node = self.mesh_model.nodes.get(jl.node_id)
                if node is None:
                    continue
                ops.load(
                    node.node_tag,
                    jl.fx * scale,
                    jl.fy * scale,
                    jl.fz * scale,
                    jl.mx * scale,
                    jl.my * scale,
                    jl.mz * scale,
                )
                load_total += scale * (
                    abs(jl.fx) + abs(jl.fy) + abs(jl.fz) + abs(jl.mx) + abs(jl.my) + abs(jl.mz)
                )
                if pname not in self._joint_load_totals:
                    self._joint_load_totals[pname] = dict.fromkeys(
                        ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                    )
                for _k in ("fx", "fy", "fz", "mx", "my", "mz"):
                    self._joint_load_totals[pname][_k] += getattr(jl, _k) * scale

            self.load_totals[pname] = load_total

        # ── Frame gravity loads (explicit multipliers on self-weight) ──
        for gl in getattr(self.mesh_model, "frame_gravity_loads", []):
            pname = gl.pattern
            if pattern_scales is not None and pname not in pattern_scales:
                continue
            scale = pattern_scales.get(pname, 1.0) if pattern_scales else 1.0
            if abs(scale) < 1e-12:
                continue
            # Create pattern if needed
            if pname not in patterns_created:
                ts_tag, ptag = _pat_tags.get(pname, (1000, 100))
                ops.timeSeries("Linear", ts_tag)
                ops.pattern("Plain", ptag, ts_tag)
                patterns_created.add(pname)
            elem = elements.get(gl.frame_id)
            if elem is None or getattr(elem, "inactive", False):
                continue
            sec_name = assignments.get(gl.frame_id, "")
            if not sec_name:
                continue
            sec = self.mesh_model.sections.get(sec_name)
            if sec is None:
                continue
            mat = self.mesh_model.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            ni = self.mesh_model.nodes.get(elem.node_i)
            nj = self.mesh_model.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            L = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
            if L < 1e-12:
                continue
            # WMod-scaled member self-weight (the same value the gravity-axial
            # tributary estimate uses), so explicit gravity multipliers stay
            # consistent with the plain self-weight path.
            total_w = self._member_self_weight(gl.frame_id)
            fx = total_w * gl.multiplier_x * scale * 0.5
            fy = total_w * gl.multiplier_y * scale * 0.5
            fz = total_w * gl.multiplier_z * scale * 0.5
            ops.load(ni.node_tag, fx, fy, fz, 0.0, 0.0, 0.0)
            ops.load(nj.node_tag, fx, fy, fz, 0.0, 0.0, 0.0)
            if pname not in self._gravity_load_totals:
                self._gravity_load_totals[pname] = {
                    "fx": 0.0,
                    "fy": 0.0,
                    "fz": 0.0,
                    "mx": 0.0,
                    "my": 0.0,
                    "mz": 0.0,
                }
            self._gravity_load_totals[pname]["fx"] += fx * 2
            self._gravity_load_totals[pname]["fy"] += fy * 2
            self._gravity_load_totals[pname]["fz"] += fz * 2
        # ── Area gravity loads (explicit multipliers) ────────────
        for agl in getattr(self.mesh_model, "area_gravity_loads", []):
            pname = agl.pattern
            if pattern_scales is not None and pname not in pattern_scales:
                continue
            scale = pattern_scales.get(pname, 1.0) if pattern_scales else 1.0
            if abs(scale) < 1e-12:
                continue
            if pname not in patterns_created:
                ts_tag, ptag = _pat_tags.get(pname, (1000, 100))
                ops.timeSeries("Linear", ts_tag)
                ops.pattern("Plain", ptag, ts_tag)
                patterns_created.add(pname)
            area_elem = self.mesh_model.area_elements.get(agl.area_id)
            if area_elem is None:
                continue
            if getattr(area_elem, "inactive", False):
                # Parent was split/meshed — apply to all leaf descendants
                sub_ids = collect_descendants(agl.area_id, self.mesh_model.area_elements)
                if not sub_ids:
                    continue
                for sub_id in sub_ids:
                    sub_elem = self.mesh_model.area_elements[sub_id]
                    sec_name = self.mesh_model.area_assignments.get(sub_id, "")
                    if not sec_name:
                        continue
                    sec = self.mesh_model.sections.get(sec_name)
                    if sec is None:
                        continue
                    mat = self.mesh_model.materials.get(sec.material)
                    if mat is None or abs(mat.unit_weight) < 1e-12:
                        continue
                    thickness = getattr(sub_elem, "thickness", 0.0) or 0.0
                    if thickness < 1e-12:
                        continue
                    corner_pts = []
                    for nid in sub_elem.node_ids:
                        nd = self.mesh_model.nodes.get(nid)
                        if nd is None:
                            break
                        corner_pts.append((nd.x, nd.y, nd.z))
                    if len(corner_pts) < 3:
                        continue
                    area_mag = net_area(self.mesh_model, sub_elem, openings=openings)
                    if area_mag < 1e-12:
                        continue
                    sw_per_area = thickness * mat.unit_weight
                    tfx = sw_per_area * area_mag * agl.multiplier_x * scale
                    tfy = sw_per_area * area_mag * agl.multiplier_y * scale
                    tfz = sw_per_area * area_mag * agl.multiplier_z * scale
                    # Per-component applied total (for equilibrium verification)
                    if pname not in self._gravity_load_totals:
                        self._gravity_load_totals[pname] = dict.fromkeys(
                            ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                        )
                    self._gravity_load_totals[pname]["fx"] += tfx
                    self._gravity_load_totals[pname]["fy"] += tfy
                    self._gravity_load_totals[pname]["fz"] += tfz
                    n_c = len(sub_elem.node_ids)
                    for nid in sub_elem.node_ids:
                        nd = self.mesh_model.nodes.get(nid)
                        if nd is not None:
                            ops.load(nd.node_tag, tfx / n_c, tfy / n_c, tfz / n_c, 0.0, 0.0, 0.0)
                continue
            # Active (unmeshed) area element
            sec_name = self.mesh_model.area_assignments.get(agl.area_id, "")
            if not sec_name:
                continue
            sec = self.mesh_model.sections.get(sec_name)
            if sec is None:
                continue
            mat = self.mesh_model.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            thickness = getattr(area_elem, "thickness", 0.0) or 0.0
            if thickness < 1e-12:
                continue
            corner_pts = []
            for nid in area_elem.node_ids:
                nd = self.mesh_model.nodes.get(nid)
                if nd is None:
                    break
                corner_pts.append((nd.x, nd.y, nd.z))
            if len(corner_pts) < 3:
                continue
            area_mag = net_area(self.mesh_model, area_elem, openings=openings)
            if area_mag < 1e-12:
                continue
            sw_per_area = thickness * mat.unit_weight
            tfx = sw_per_area * area_mag * agl.multiplier_x * scale
            tfy = sw_per_area * area_mag * agl.multiplier_y * scale
            tfz = sw_per_area * area_mag * agl.multiplier_z * scale
            # Per-component applied total (for equilibrium verification)
            if pname not in self._gravity_load_totals:
                self._gravity_load_totals[pname] = dict.fromkeys(
                    ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                )
            self._gravity_load_totals[pname]["fx"] += tfx
            self._gravity_load_totals[pname]["fy"] += tfy
            self._gravity_load_totals[pname]["fz"] += tfz
            n_c = len(area_elem.node_ids)
            for nid in area_elem.node_ids:
                nd = self.mesh_model.nodes.get(nid)
                if nd is not None:
                    ops.load(nd.node_tag, tfx / n_c, tfy / n_c, tfz / n_c, 0.0, 0.0, 0.0)

        # ── Area uniform loads → panel/shell nodes (SAP Uniform-Shell) ──
        # SAP2000 "AREA LOADS - UNIFORM" applies the pressure to the shell
        # object itself; the load reaches the structure through the panel's
        # joints.  When shells are enabled (create_shells=True) the
        # Preprocessor skips the perimeter edge-load conversion, so apply the
        # pressure here as consistent nodal loads on the panel's own nodes
        # (P·A/n_c per node), mirroring the area-gravity path above.
        # Loads-only panels (loads_only_area_ids) and explicit ``to_frame``
        # loads are handled by the edge-load conversion instead.  Shells exist
        # when the preprocessor meshed areas (the analysis verbs do not carry
        # the preprocessor's ``create_shells`` flag), so derive it from the mesh
        # rather than the builder config.
        if self.mesh_model.area_elements:
            loads_only = set(getattr(self.mesh_model, "loads_only_area_ids", set()))
            for aul in getattr(self.mesh_model, "area_uniform_loads", []):
                if getattr(aul, "to_frame", False):
                    continue
                pname = aul.pattern
                if pattern_scales is not None and pname not in pattern_scales:
                    continue
                scale = pattern_scales.get(pname, 1.0) if pattern_scales else 1.0
                if abs(scale) < 1e-12:
                    continue
                if aul.area_id in loads_only:
                    continue
                area_elem = self.mesh_model.area_elements.get(aul.area_id)
                if area_elem is None:
                    continue
                if getattr(area_elem, "inactive", False):
                    leaf_ids = collect_descendants(aul.area_id, self.mesh_model.area_elements)
                    if not leaf_ids:
                        continue
                else:
                    leaf_ids = [aul.area_id]
                warned = False
                for sub_id in leaf_ids:
                    sub = self.mesh_model.area_elements[sub_id]
                    nds = [self.mesh_model.nodes.get(nid) for nid in sub.node_ids]
                    nds = [nd for nd in nds if nd is not None]
                    if len(nds) < 3:
                        continue
                    pts = [(nd.x, nd.y, nd.z) for nd in nds]
                    # Resolve the direction per face: the global axes are
                    # static, but the area local 1/2/3 axes depend on the
                    # face's orientation (local 3 is the face normal).
                    dir_unit = area_load_direction(aul.direction, pts)
                    if dir_unit is None:
                        if not warned:
                            logger.warning(
                                "Area uniform load on %s has unresolved direction %r — "
                                "skipped (no nodal-pressure path)",
                                aul.area_id,
                                aul.direction,
                            )
                            warned = True
                        continue
                    area_mag = polygon_area_3d(pts)
                    if area_mag < 1e-12:
                        continue
                    tf = aul.value * area_mag * scale
                    tfx = tf * dir_unit[0]
                    tfy = tf * dir_unit[1]
                    tfz = tf * dir_unit[2]
                    if pname not in self._dist_load_totals:
                        self._dist_load_totals[pname] = dict.fromkeys(
                            ("fx", "fy", "fz", "mx", "my", "mz"), 0.0
                        )
                    self._dist_load_totals[pname]["fx"] += tfx
                    self._dist_load_totals[pname]["fy"] += tfy
                    self._dist_load_totals[pname]["fz"] += tfz
                    n_c = len(nds)
                    for nd in nds:
                        ops.load(
                            nd.node_tag,
                            tfx / n_c,
                            tfy / n_c,
                            tfz / n_c,
                            0.0,
                            0.0,
                            0.0,
                        )

    @staticmethod
    def _select_diaphragm_master(tags):
        """Select the node tag nearest the centroid of the given tags.

        Reads each node's coordinate from the OpenSees domain once and
        caches the ``(x, y)`` values, then returns the tag whose cached
        position is closest to the centroid of all cached points.  Used to
        pick a diaphragm master for both the per-group and per-elevation
        paths.

        Args:
            tags: Sequence of OpenSees node tags in the diaphragm group.

        Returns:
            The node tag whose cached ``(x, y)`` is nearest the centroid.
        """
        coords = {t: tuple(ops.nodeCoord(t)[:2]) for t in tags}
        xs = [c[0] for c in coords.values()]
        ys = [c[1] for c in coords.values()]
        cx = sum(xs) / len(xs)
        cy = sum(ys) / len(ys)
        return min(
            tags,
            key=lambda t: (coords[t][0] - cx) ** 2 + (coords[t][1] - cy) ** 2,
        )

    def _apply_rigid_diaphragms(self) -> int:
        """Apply rigid diaphragm constraints at detected storey levels.

        Diaphragm definitions come from ``MeshModel``, which the Preprocessor
        populates from two sources:

        1. **S2K joint constraints** — Z-axis ``DIAPHRAGM`` constraints parsed
           from ``CONSTRAINT DEFINITIONS - DIAPHRAGM`` +
           ``JOINT CONSTRAINT ASSIGNMENTS`` (the canonical source for frame-only
           models with explicit diaphragm definitions).
        2. **Horizontal area elements** — fallback for models without explicit
           constraints.

        Explicit S2K constraints are recorded as
        ``mesh_model.diaphragm_components`` — one ``(mean_z, [node_id, ...])``
        tuple per constraint.  This preserves the S2K constraint grouping so
        **independent diaphragms at the same elevation are not merged** (e.g.
        two building wings separated by a seismic gap).  The builder emits one
        ``rigidDiaphragm`` per group, picking the centroid node inside each
        group as its master.  ``mesh_model.diaphragm_levels`` is the storey
        elevation list derived from horizontal areas / constraints.

        Rigid diaphragms are created **only** when explicitly required — by
        the model declaring S2K constraint groups, or by the config asking for
        them.  The ``rigid_diaphragms`` config is the contract:

        * **absent** — apply **only** the explicit S2K constraint groups
          (``diaphragm_components``).  Slab-derived ``diaphragm_levels`` are
          **never** auto-applied: shell elements already provide in-plane
          diaphragm stiffness, and auto-applying to slab levels regressed
          gravity convergence (bisect: ``1cf374d``).
        * ``True`` — explicitly **create** rigid diaphragms.  The Preprocessor
          forces storey-based detection (``identify_stories()``); the builder
          applies those components, falling back to per-elevation slab levels
          only when no components were detected (avoids double application).
        * ``False`` — explicitly **disable** all rigid diaphragms, even when
          the model declares its own constraints.
        * ``[z1, z2, ...]`` — explicit Z levels, merged per elevation
          (legacy form; per-group components are ignored).
        * ``[{name, nodes|selection}, ...]`` — explicit named groups (resolved
          to ``diaphragm_components`` by the Preprocessor).
        """
        # Idempotency guard: ``create_loads`` re-enters this method on every
        # load pass (and ``build_domain`` already applied diaphragms once), so
        # a second application on the same OpenSees domain would emit duplicate
        # ``rigidDiaphragm`` MPCs.  The flag is reset by ``build_domain``
        # right after ``ops.wipe()`` destroys the previous domain's constraints.
        if getattr(self, "_diaphragms_applied", False):
            return 0

        levels = self.mesh_model.diaphragm_levels
        config_val = self.config.get("rigid_diaphragms", None)
        if config_val is False:
            return 0  # explicit opt-out — skip even if levels were detected

        # Distinguish the two list forms:
        #   [z1, z2, ...]              → legacy explicit Z list (merge by elevation)
        #   [{name, nodes|selection}]  → explicit named groups (one
        #                                rigidDiaphragm per component, resolved by
        #                                the Preprocessor)
        if (
            isinstance(config_val, list)
            and config_val
            and any(isinstance(item, dict) for item in config_val)
            and not all(isinstance(item, dict) for item in config_val)
        ):
            raise ValueError(
                "rigid_diaphragms must be either an all-numeric legacy Z list "
                "([z1, z2, ...]) or an all-dict list of explicit named groups "
                "([{name, nodes/selection}, ...]) - mixed lists containing both "
                "dicts and non-dicts are not supported."
            )
        is_legacy_z_list = isinstance(config_val, list) and not (
            bool(config_val) and all(isinstance(item, dict) for item in config_val)
        )
        if is_legacy_z_list:
            levels = sorted(float(z) for z in config_val)
            existing_components = getattr(self.mesh_model, "diaphragm_components", [])
            if existing_components:
                logger.warning(
                    "rigid_diaphragms as a legacy [z1, z2, ...] list will merge %d "
                    "independent constraint group(s) into per-elevation diaphragms. "
                    "Use explicit group dicts ({name, nodes|selection}) to preserve "
                    "independent diaphragm identity at the same elevation.",
                    len(existing_components),
                )

        components = getattr(self.mesh_model, "diaphragm_components", [])
        # Per-group path runs for explicit S2K constraint groups / named
        # groups / forced storey detection (components).  It is blocked only
        # by a legacy Z-list override, which forces per-elevation merging.
        apply_groups = bool(components) and not is_legacy_z_list
        # Slab-derived levels are applied ONLY when explicitly requested:
        # a legacy Z-list always forces per-elevation; `rigid_diaphragms: True`
        # falls back to per-elevation only when no components were detected
        # (storey detection / S2K constraints), avoiding double application.
        apply_levels = is_legacy_z_list or (config_val is True and not apply_groups)

        if not apply_groups and not apply_levels:
            return 0

        applied = 0

        # ── Per-group path: preserve S2K constraint identity ──────
        if apply_groups:
            for _z, node_ids in components:
                tags = []
                for nid in node_ids:
                    nd = self.mesh_model.nodes.get(nid)
                    if nd is None:
                        continue
                    try:
                        ops.nodeCoord(nd.node_tag)
                        tags.append(nd.node_tag)
                    except Exception as exc:
                        raise RuntimeError(
                            f"Node tag {nd.node_tag} (id={nid}) from diaphragm "
                            f"component at z={_z:.3f} does not exist in the "
                            f"OpenSees domain. The node may have been removed "
                            f"during preprocessing."
                        ) from exc
                if len(tags) < 2:
                    continue

                master = self._select_diaphragm_master(tags)
                slaves = [t for t in tags if t != master]
                try:
                    ops.rigidDiaphragm(3, master, *slaves)
                    applied += 1
                except Exception as exc:
                    logger.warning(
                        "rigidDiaphragm failed for group at z=%.3f (master=%d, %d slaves): %s",
                        _z,
                        master,
                        len(slaves),
                        exc,
                    )
                    continue

        # ── Per-elevation path: merge all nodes near each level ──
        if apply_levels:
            z_tol = float(getattr(self.mesh_model, "diaphragm_z_tolerance", 0.01))
            for z in levels:
                tags_at_z = []
                for nid, nd in self.mesh_model.nodes.items():
                    # Internal frame-end-offset nodes are rigid-link slaves of
                    # the real joint — never sweep them into a diaphragm.
                    if nid.endswith(("_off_i", "_off_j")):
                        continue
                    if abs(nd.z - float(z)) > z_tol:
                        continue
                    try:
                        ops.nodeCoord(nd.node_tag)
                        tags_at_z.append(nd.node_tag)
                    except Exception:
                        continue
                if len(tags_at_z) < 2:
                    continue

                master = self._select_diaphragm_master(tags_at_z)
                slaves = [t for t in tags_at_z if t != master]
                try:
                    ops.rigidDiaphragm(3, master, *slaves)
                    applied += 1
                except Exception as exc:
                    logger.warning(
                        "rigidDiaphragm failed for elevation z=%.3f (master=%d, %d slaves): %s",
                        float(z),
                        master,
                        len(slaves),
                        exc,
                    )
                    continue
        self._diaphragms_applied = True
        return applied

    def _apply_floor_ux_ties(self) -> int:
        """Apply 1-DOF horizontal floor ties (``equalDOF`` on ux).

        The SAC benchmark's ``slv_tbl`` is a **master-slave horizontal tie**
        (direction 1 only), not a full rigid diaphragm: every node at a floor
        level is tied to that level's master node in the lateral (X) DOF so the
        floor translates as a rigid horizontal bar, while each node keeps its
        own vertical and rotational DOFs.  The builder emits one
        ``ops.equalDOF(master, slave, 1)`` per slave.

        Driven by the ``floor_ux_ties`` config — a list of node-ID groups,
        each ``[master_id, slave_id, ...]``.  Node IDs resolve to OpenSees tags
        through ``mesh_model.nodes``; a group with fewer than two node IDs, or
        whose master is missing, is skipped with a warning (a missing slave is
        also skipped with a warning).  Applied inside :meth:`build_domain`, so
        the ties survive the transient runner's per-record domain rebuilds.

        Returns:
            Number of ``equalDOF`` ties applied.
        """
        groups = self.config.get("floor_ux_ties", None)
        if not groups:
            return 0
        applied = 0
        for group in groups:
            if len(group) < 2:
                logger.warning(
                    "floor_ux_ties group %r has fewer than two node IDs — skipped",
                    group,
                )
                continue
            master = self.mesh_model.nodes.get(group[0])
            if master is None:
                logger.warning(
                    "floor_ux_ties master node ID %r not found — skipping group",
                    group[0],
                )
                continue
            for nid in group[1:]:
                nd = self.mesh_model.nodes.get(nid)
                if nd is None:
                    logger.warning(
                        "floor_ux_ties slave node ID %r not found — skipped",
                        nid,
                    )
                    continue
                ops.equalDOF(master.node_tag, nd.node_tag, 1)
                applied += 1
        return applied


# ── Standalone load-transform helpers ───────────────────────────────


def global_to_local_distributed_load(ele_tag, global_force_vector):
    """Transform a global distributed load vector into OpenSees local coordinates
    and applies it to a 3D beam element.

    global_force_vector: list/array [Wx, Wy, Wz] (Force per unit true length)

    Apply to OpenSees 3D beam (Format: wy, wz, wx)
        ops.eleLoad('-ele', ele_tag, '-type', '-beamUniform', wy, wz, wx)
    """
    # 1. Fetch node coordinates for the element
    node_tags = ops.eleNodes(ele_tag)
    i_node, j_node = node_tags[0], node_tags[1]

    pos_i = np.array(ops.nodeCoord(i_node))
    pos_j = np.array(ops.nodeCoord(j_node))

    # 2. Get local X-axis (element vector)
    element_vector = pos_j - pos_i
    true_length = np.linalg.norm(element_vector)
    if true_length <= 0.0:
        raise ValueError(
            f"global_to_local_distributed_load: element {ele_tag} has zero "
            "length (coincident end nodes); cannot normalise the element axis."
        )
    local_x = element_vector / true_length

    # 3. Retrieve the cross-product vector used in the element's geometric transformation
    # OpenSees stores geomTransf tags. Here, we fetch the defined local Y/Z or look it up.
    # Note: If OpenSees 'eleResponse' doesn't support 'yaxis' directly for your element type,
    # extract the vecxz vector used when you defined the geomTransf.
    try:
        local_y = np.array(ops.eleResponse(ele_tag, "yaxis"))
        local_z = np.array(ops.eleResponse(ele_tag, "zaxis"))
    except Exception:
        # Fallback manual calculation if eleResponse isn't available for the element type.
        # Note: OpenSees beam-column elements (elasticBeamColumn, forceBeamColumn, etc.)
        # delegate 'yaxis'/'zaxis' to CrdTransf::setResponse, which supports them.
        # This fallback exists for element types where the delegation may not apply.
        v = np.array([0.0, 0.0, 1.0]) if abs(local_x[2]) < 0.999 else np.array([1.0, 0.0, 0.0])
        local_z = np.cross(local_x, v)
        local_z = local_z / np.linalg.norm(local_z)
        local_y = np.cross(local_z, local_x)

    # 4. Project global load onto local axes via dot products
    W = np.array(global_force_vector)
    wx = np.dot(W, local_x)
    wy = np.dot(W, local_y)
    wz = np.dot(W, local_z)

    return wx, wy, wz
