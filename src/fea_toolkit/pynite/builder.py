"""Map a frozen :class:`~fea_toolkit.model.mesh_model.MeshModel` onto a PyNite model.

This is the PyNite analogue of the OpenSees ``AnalysisBuilder``: a **one-way**
function ``MeshModel → FEModel3D`` that reads the frozen topology and its
declarative modelling specs and emits PyNite primitive elements.  It never
writes back to the mesh, and it does **not** use PyNite's *parametric meshers*
(``ShearWall`` / ``add_rectangle_mesh``) — those would re-derive topology the
Preprocessor already froze.  It does insert a frozen ``PhysMember`` subclass
(``add_member`` builds a ``PhysMember``) whose ``descritize()`` emits a single
sub-member, so the connectivity stays exactly as frozen.

Coordinate convention (see ``docs/pynite_backend.md`` §3): PyNite is Y-up while
fea_toolkit is Z-up, so the whole model is carried across by a rigid rotation of
−90° about the global X axis — ``(x, y, z) → (x, z, −y)`` — and results are read
back through its inverse.  Member-local axes do **not** stay aligned under this
rotation in general (PyNite's default local basis and CSI's differ by an
orientation-dependent roll), so each member's ``rotation`` is offset by
:func:`_member_roll_delta` — after which local loads and forces map 1:1 with no
sign flip.
"""

from __future__ import annotations

import copy
from typing import Optional

import numpy as np

from ..model.sap_data import DEFAULT_NU_C, DEFAULT_NU_S, apply_material_defaults

__all__ = [
    "PyniteBuilder",
    "from_pynite_point",
    "from_pynite_vec6",
    "to_pynite_point",
    "to_pynite_vec6",
]


# ── Coordinate transform: Z-up (fea_toolkit) → Y-up (PyNite) ──


def to_pynite_point(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Rotate a point from fea_toolkit (Z-up) into PyNite (Y-up) coordinates."""
    return (x, z, -y)


def from_pynite_point(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Inverse of :func:`to_pynite_point` — read a PyNite point back."""
    return (x, -z, y)


def to_pynite_vec6(fx, fy, fz, mx, my, mz):
    """Rotate a global (force, moment) 6-vector into PyNite's Y-up frame."""
    return (fx, fz, -fy, mx, mz, -my)


def from_pynite_vec6(fx, fy, fz, mx, my, mz):
    """Inverse of :func:`to_pynite_vec6`."""
    return (fx, -fz, fy, mx, -mz, my)


# ── Distributed-load direction mapping ──
# fea_toolkit direction → (PyNite direction, intensity sign).  The +value
# convention is preserved: a positive 'Gravity' load (downward, −Z) becomes −Y.
_DIST_DIR_MAP: dict[str, tuple[str, float]] = {
    "X": ("FX", 1.0),
    "Y": ("FZ", -1.0),
    "Z": ("FY", 1.0),
    "Gravity": ("FY", -1.0),
    "LocalX": ("Fx", 1.0),
    "LocalY": ("Fy", 1.0),
    "LocalZ": ("Fz", 1.0),
}

#: fea_toolkit moment direction → (PyNite moment direction, intensity sign).
#: The moment vector transforms like the force vector under the Z→Y rotation:
#: global X → MX, global Y → −MZ, global Z → MY; member-local axes stay aligned.
_MOMENT_DIR_MAP: dict[str, tuple[str, float]] = {
    "X": ("MX", 1.0),
    "Y": ("MZ", -1.0),
    "Z": ("MY", 1.0),
    "LocalX": ("Mx", 1.0),
    "LocalY": ("My", 1.0),
    "LocalZ": ("Mz", 1.0),
}

#: fea_toolkit (Z-up) nodal-spring DOF → PyNite support-spring DOF, under the
#: same Z→Y rotation as :meth:`PyniteBuilder._add_supports` (DX←UX, DY←UZ,
#: DZ←UY, RX←RX, RY←RZ, RZ←RY).
_SPRING_DOF_MAP: tuple[str, ...] = ("DX", "DZ", "DY", "RX", "RZ", "RY")


def _pynite_default_local3_zup(i_xyz, j_xyz) -> np.ndarray:
    """Replicate PyNite ``Member3D.T()``'s default local-3 axis (fea Z-up).

    PyNite computes its local axes in a Y-up frame; the builder carries the
    whole model Z-up → Y-up via ``(x, y, z) → (x, z, −y)``.  PyNite selects its
    vertical / horizontal / general branch by comparing the member's *absolute*
    end coordinates with ``math.isclose`` (relative tolerance 1e-9, no absolute
    tolerance), so the classification — and hence the default local axes —
    depends on the absolute coordinates, not just the axis direction: a member
    that leans by a tiny amount flips from the general to the vertical branch
    once the model is translated far from the origin.  Given the two end points
    in fea_toolkit Z-up coordinates, this returns PyNite's *default* local 3-axis
    (before any member ``rotation``) expressed back in Z-up, replicating
    ``Member3D.T()``'s branches verbatim so the roll offset and the solver
    transformation share one basis.
    """
    import math

    import numpy as np

    xi, yi, zi = (float(c) for c in i_xyz)
    xj, yj, zj = (float(c) for c in j_xyz)
    # fea Z-up → PyNite Y-up: (X, Y, Z) = (x, z, -y).
    Xi, Yi, Zi = xi, zi, -yi
    Xj, Yj, Zj = xj, zj, -yj
    length = math.hypot(Xj - Xi, Yj - Yi, Zj - Zi)
    if length < 1e-12:
        return np.array([0.0, 0.0, 1.0])
    x = np.array([(Xj - Xi) / length, (Yj - Yi) / length, (Zj - Zi) / length])
    if math.isclose(Xi, Xj) and math.isclose(Zi, Zj):
        # Vertical in Y-up (X and Z constant): z = [0, 0, 1].
        z = np.array([0.0, 0.0, 1.0])
    elif math.isclose(Yi, Yj):
        # Horizontal in Y-up (Y constant): y = [0, 1, 0], z = x × y.
        z = np.cross(x, np.array([0.0, 1.0, 0.0]))
        z = z / np.linalg.norm(z)
    else:
        # General: project x onto the XZ plane.
        proj = np.array([Xj - Xi, 0.0, Zj - Zi])
        z = np.cross(proj, x) if Yj > Yi else np.cross(x, proj)
        z = z / np.linalg.norm(z)
    # Y-up → Z-up: (X, Y, Z) → (X, −Z, Y).
    return np.array([z[0], -z[2], z[1]])


def _member_roll_delta(i_xyz, j_xyz) -> float:
    """Signed roll (deg) mapping PyNite's default local-3 onto CSI's default.

    Both CSI (:func:`~fea_toolkit.model.geometry.get_local_axes` at angle 0) and
    PyNite (``Member3D.T()``) build their local frame as a rotation about the
    member axis; their *default* bases differ by a roll angle that depends on
    the member's orientation (for a near-vertical member PyNite's general
    branch and CSI's vertical branch can be up to ±180° apart).  The builder
    passes ``rotation = angle + delta`` so PyNite's local axes align with the
    toolkit's; the importer reverses it on read-back.  The PyNite side is
    computed from the *absolute* end coordinates (see
    :func:`_pynite_default_local3_zup`), so the delta matches PyNite's actual
    solver basis even when the model is translated.
    """
    import math

    import numpy as np

    from ..model.geometry import get_local_axes

    axis = np.array([j_xyz[0] - i_xyz[0], j_xyz[1] - i_xyz[1], j_xyz[2] - i_xyz[2]], dtype=float)
    vx, _vy, vz = get_local_axes(axis, 0.0)
    z_pn = _pynite_default_local3_zup(i_xyz, j_xyz)
    cos_a = float(np.dot(z_pn, vz))
    sin_a = float(np.dot(vx, np.cross(z_pn, vz)))
    return math.degrees(math.atan2(sin_a, cos_a))


class PyniteBuilder:
    """One-way mapping of a frozen ``MeshModel`` onto a PyNite ``FEModel3D``.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor (the same
            frozen ``MeshModel`` the ``AnalysisBuilder`` consumes).
        config: Optional flat builder-config dict — recognised keys include
            ``ignore_self_mass`` (zero PyNite's consistent self-mass so a caller
            can supply lumped nodal mass, e.g. the modal runner); unknown keys
            are ignored.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or ``bool``);
            ``None`` silently collects skipped-load warnings on
            :attr:`warnings`.

    Attributes:
        warnings: Human-readable list of mapping caveats (skipped loads /
            unsupported features) accumulated during :meth:`build`.
    """

    def __init__(self, mesh_model, config: Optional[dict] = None, log=None) -> None:
        self.mesh_model = mesh_model
        self.config = dict(config or {})
        self.log = log
        self.model = None
        self._materials = None
        self.warnings: list[str] = []

    def _warn(self, message: str) -> None:
        self.warnings.append(message)
        log = self.log
        if log is not None and hasattr(log, "warning"):
            log.warning("pynite", message)

    # ── Build ──────────────────────────────────────────────────────

    def build(self):
        """Create and return the PyNite ``FEModel3D`` for the frozen topology.

        Raises:
            ImportError: If PyNiteFEA is not installed (or Python < 3.11).
        """
        from Pynite import FEModel3D  # heavy import stays inside

        # Each build attempt reports only that attempt's warnings — a previous
        # (possibly failed) build must not leak its caveats into this one.
        self.warnings = []

        mm = self.mesh_model
        if getattr(mm, "links", None):
            raise NotImplementedError(
                "PyNite cannot model link elements (isolators / connections); "
                "run with the OpenSees backend."
            )
        if getattr(mm, "diaphragm_components", None):
            raise NotImplementedError(
                f"PyNite cannot model rigid-diaphragm constraint groups "
                f"({len(mm.diaphragm_components)} present) — its primitive "
                "elements provide no rigid tie; run with the OpenSees backend "
                "(backend='opensees')."
            )
        if getattr(mm, "rigid_body_components", None):
            raise NotImplementedError(
                f"PyNite cannot model rigid-body constraint groups "
                f"({len(mm.rigid_body_components)} present) — its primitive "
                "elements provide no rigid tie; run with the OpenSees backend "
                "(backend='opensees')."
            )
        # Guarantee non-zero model-unit E/G/unit_weight on builder-owned copies
        # so the mapping below can read them directly (same contract the
        # OpenSees builder relies on) — without mutating the caller's frozen
        # materials (a build must not change its inputs, even on failure).
        materials = {name: copy.copy(mat) for name, mat in mm.materials.items()}
        apply_material_defaults(materials, mm.units)
        self._materials = materials

        model = FEModel3D()
        self.model = model

        self._add_nodes()
        self._add_materials()
        self._add_sections()
        self._add_members()
        self._add_quads()
        self._add_supports()
        self._add_springs()
        self._add_releases()
        self._add_loads()
        self._add_combos()
        return model

    # ── Nodes / materials / sections ───────────────────────────────

    def _add_nodes(self) -> None:
        for nid, node in self.mesh_model.nodes.items():
            x, y, z = to_pynite_point(node.x, node.y, node.z)
            self.model.add_node(nid, x, y, z)

    def _add_materials(self) -> None:
        for name, mat in self._materials.items():
            nu = mat.nu
            if not nu:
                nu = DEFAULT_NU_C if (mat.type or "").lower() == "concrete" else DEFAULT_NU_S
            # PyNite's `rho` is *weight density* (force/volume), not mass — see
            # its `add_member_self_weight` (rho·A) and `consistent_m` (rho·L·A/g).
            # `ignore_self_mass` zeroes it so the caller can supply lumped mass as
            # nodal loads (matching OpenSees) without double-counting PyNite's
            # consistent self-mass.
            rho = 0.0 if self.config.get("ignore_self_mass") else mat.unit_weight
            self.model.add_material(name, mat.E_mod, mat.shear_modulus(), nu, rho, mat.Fy)

    def _add_sections(self) -> None:
        for name, sec in self.mesh_model.sections.items():
            A = getattr(sec, "A", 0.0) or 0.0
            I22 = getattr(sec, "I22", 0.0) or 0.0
            I33 = getattr(sec, "I33", 0.0) or 0.0
            J = getattr(sec, "J", 0.0) or 0.0
            mods = getattr(sec, "modifiers", {}) or {}
            amod = mods.get("AMod", 1.0)
            i22mod = mods.get("I2Mod", 1.0)
            i33mod = mods.get("I3Mod", 1.0)
            jmod = mods.get("JMod", 1.0)
            # I22 → Iy (weak), I33 → Iz (strong) — same convention as OpenSees
            # `elasticSection(E, A, Iz, Iy, G, J)`.
            self.model.add_section(name, A * amod, I22 * i22mod, I33 * i33mod, J * jmod)

    # ── Members / supports / releases ─────────────────────────────

    def _add_members(self) -> None:
        from Pynite.Member3D import Member3D
        from Pynite.PhysMember import PhysMember

        class _FrozenPhysMember(PhysMember):
            """A ``PhysMember`` that never auto-subdivides at intermediate nodes.

            PyNite's ``PhysMember.descritize()`` scans every node for collinear
            intermediate points and breaks the member there (``Analysis._renumber``
            calls it on every member).  That would silently re-wire the frozen
            MeshModel's connectivity — an unrelated node lying on a member's axis
            becomes connected and can act as a support.  This subclass always
            emits a single sub-member spanning the original two endpoints, copying
            its releases and loads (the single-segment case of the stock method).
            """

            def descritize(self) -> None:
                self.sub_members = {}
                sub = Member3D(
                    self.model,
                    self.name + "a",
                    self.i_node,
                    self.j_node,
                    self.material.name,
                    self.section.name,
                    self.rotation,
                    self.tension_only,
                    self.comp_only,
                )
                sub.Releases = list(self.Releases)
                for combo_name in self.model.load_combos:
                    sub.active[combo_name] = True
                for dist_load in self.DistLoads:
                    sub.DistLoads.append(list(dist_load))
                for pt_load in self.PtLoads:
                    sub.PtLoads.append(list(pt_load))
                self.sub_members[sub.name] = sub

        mm = self.mesh_model
        for eid, elem in mm.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            sec_name = mm.frame_assignments.get(eid)
            if not sec_name:
                self._warn(f"frame {eid}: no section assignment — skipped")
                continue
            sec = mm.sections.get(sec_name)
            if sec is None:
                self._warn(f"frame {eid}: unknown section {sec_name!r} — skipped")
                continue
            if sec.material not in mm.materials:
                self._warn(f"frame {eid}: unknown material {sec.material!r} — skipped")
                continue
            # Insert the member directly (not via ``add_member``) so PyNite's
            # automatic subdivision cannot change its connectivity.  The
            # rotation is the authored roll plus the orientation delta between
            # PyNite's default local basis and the toolkit's, so the two local
            # frames align and local loads / forces map 1:1.
            ni = self.mesh_model.nodes.get(elem.node_i)
            nj = self.mesh_model.nodes.get(elem.node_j)
            if ni is not None and nj is not None:
                rotation = (getattr(elem, "angle", 0.0) or 0.0) + _member_roll_delta(
                    (ni.x, ni.y, ni.z), (nj.x, nj.y, nj.z)
                )
            else:
                rotation = getattr(elem, "angle", 0.0) or 0.0
            self.model.members[eid] = _FrozenPhysMember(
                self.model,
                eid,
                self.model.nodes[elem.node_i],
                self.model.nodes[elem.node_j],
                sec.material,
                sec_name,
                rotation=rotation,
            )

    def _add_supports(self) -> None:
        mm = self.mesh_model
        for nid, restraint in mm.restraints.items():
            if nid not in mm.nodes:
                continue
            dofs = restraint.dofs  # [U1, U2, U3, R1, R2, R3]
            # Under the Z→Y rotation: DX←U1, DY←U3, DZ←U2, RX←R1, RY←R3, RZ←R2.
            self.model.def_support(
                nid,
                bool(dofs[0]),
                bool(dofs[2]),
                bool(dofs[1]),
                bool(dofs[3]),
                bool(dofs[5]),
                bool(dofs[4]),
            )

    def _add_quads(self) -> None:
        """Map area (shell) elements onto PyNite quads (``add_quad``)."""
        mm = self.mesh_model
        loads_only = set(getattr(mm, "loads_only_area_ids", set()))
        for aid, area in mm.area_elements.items():
            if aid in loads_only:
                continue
            if getattr(area, "opening", False) or getattr(area, "null", False):
                continue
            if getattr(area, "inactive", False):
                continue
            nids = area.node_ids
            if len(nids) != 4:
                self._warn(
                    f"area {aid}: {len(nids)}-node shell has no PyNite quad equivalent — skipped"
                )
                continue
            sec_name = mm.area_assignments.get(aid, "")
            sec = mm.sections.get(sec_name) if sec_name else None
            if sec is None:
                self._warn(f"area {aid}: no section assignment — skipped")
                continue
            material = getattr(sec, "material", "")
            if material not in mm.materials:
                self._warn(f"area {aid}: unknown material {material!r} — skipped")
                continue
            thickness = getattr(area, "thickness", 0.0) or 0.0
            if thickness <= 0.0:
                self._warn(f"area {aid}: zero thickness — skipped")
                continue
            # A Membrane (in-plane-only) *formulation* cannot be reproduced (PyNite
            # quads/plates are always bending-capable), so it is rejected.  The
            # membrane *stiffness modifiers* are carried through: kx_mod/ky_mod map
            # the section's f11/f22 modifiers (default 1.0).
            shell_type = str(getattr(sec, "shell_type", None) or "").strip().lower()
            if shell_type == "membrane":
                raise NotImplementedError(
                    f"area {aid}: PyNite cannot reproduce a Membrane shell "
                    "formulation (in-plane only); use a shell/plate section or "
                    "run with the OpenSees backend."
                )
            mods = getattr(sec, "modifiers", {}) or {}
            quad_name = self.model.add_quad(
                aid,
                nids[0],
                nids[1],
                nids[2],
                nids[3],
                thickness,
                material,
                kx_mod=mods.get("f11", 1.0),
                ky_mod=mods.get("f22", 1.0),
            )
            # Record the material name on the element as a side-channel: PyNite's
            # ``Quad3D`` copies only ``E``/``nu`` and drops the name, so this
            # makes our own build→import round-trip lossless (see
            # docs/pynite_backend.md §2).
            self.model.quads[quad_name].material_name = material

    def _add_springs(self) -> None:
        """Map resolved nodal (soil) springs onto PyNite support springs."""
        mm = self.mesh_model
        for spring in getattr(mm, "point_springs", []) or []:
            nid = spring.node_id
            if nid not in mm.nodes:
                continue
            if getattr(spring, "compression_only", None):
                raise NotImplementedError(
                    f"PyNite cannot model compression-only spring DOFs on node "
                    f"{nid}: its support springs are bidirectional linear.  Run "
                    "with the OpenSees backend (which emits ENT for these DOFs)."
                )
            stiffness = getattr(spring, "stiffness", None) or [0.0] * 6
            for index, dof in enumerate(_SPRING_DOF_MAP):
                k = stiffness[index] if index < len(stiffness) else 0.0
                if k:
                    self.model.def_support_spring(nid, dof, k)

    def _add_releases(self) -> None:
        mm = self.mesh_model
        for eid, rel in mm.frame_releases.items():
            # Guard against the member actually present in the PyNite model:
            # inactive parents and members skipped for missing section/material
            # assignments are absent, and ``def_releases`` would raise.
            if eid not in self.model.members:
                continue
            # A partial-fixity spring (a semi-rigid end) has no PyNite
            # primitive: ``def_releases`` can only free a DOF fully, so a
            # semi-rigid connection would silently degrade to a full release.
            if rel.has_partial_fixity:
                raise NotImplementedError(
                    f"frame release on {eid} carries a partial-fixity spring "
                    "stiffness, which the PyNite backend cannot represent; run "
                    "with the OpenSees backend."
                )
            # end_i / end_j order [P, V2, V3, T, M2, M3] ↔ PyNite
            # (Dx, Dy, Dz, Rx, Ry, Rz) — local axes aligned, so 1:1.
            ei, ej = rel.end_i, rel.end_j
            self.model.def_releases(
                eid,
                bool(ei[0]),
                bool(ei[1]),
                bool(ei[2]),
                bool(ei[3]),
                bool(ei[4]),
                bool(ei[5]),
                bool(ej[0]),
                bool(ej[1]),
                bool(ej[2]),
                bool(ej[3]),
                bool(ej[4]),
                bool(ej[5]),
            )

    # ── Loads / combinations ───────────────────────────────────────

    def _add_loads(self) -> None:
        self._reject_unsupported_loads()
        self._add_joint_loads()
        self._add_member_dist_loads()
        self._add_member_point_loads()
        self._add_self_weights()

    def _reject_unsupported_loads(self) -> None:
        """Fail fast on loads PyNite cannot faithfully model.

        Area (shell) pressure, area gravity and per-frame gravity loads have no
        faithful PyNite equivalent in the builder today; raising here is
        deliberate (guardrails §9 anti-pattern 18) — a silently-dropped load
        would produce a silently-different model.  An inert gravity assignment
        (every ``multiplier_*`` zero) is ignored, matching the capability check
        in :func:`~fea_toolkit.pynite.runtime.pynite_unsupported`.
        """
        mm = self.mesh_model
        # SAP "UNIFORM TO FRAME" records were already converted by the
        # Preprocessor into ``edge_loads_from_areas`` (frame distributed loads),
        # and a plain uniform pressure on a *loads-only* panel was likewise
        # transferred to its perimeter edges — so only genuine shell pressures
        # (a ``to_frame=False`` load on an area that actually becomes a shell)
        # still require shell loading and must be rejected here.
        loads_only = set(getattr(mm, "loads_only_area_ids", set()))
        area_pressures = [
            load
            for load in (getattr(mm, "area_uniform_loads", None) or [])
            if not getattr(load, "to_frame", False)
            and getattr(load, "area_id", "") not in loads_only
        ]

        def _nonzero_gravity(loads) -> list:
            return [
                load
                for load in loads
                if any(
                    float(getattr(load, f"multiplier_{axis}", 0.0) or 0.0) != 0.0
                    for axis in ("x", "y", "z")
                )
            ]

        for label, loads in (
            ("area uniform loads", area_pressures),
            (
                "area gravity loads",
                _nonzero_gravity(getattr(mm, "area_gravity_loads", None) or []),
            ),
            (
                "frame gravity loads",
                _nonzero_gravity(getattr(mm, "frame_gravity_loads", None) or []),
            ),
        ):
            if loads:
                raise NotImplementedError(
                    f"PyNite cannot model {label} yet ({len(loads)} present); "
                    "remove them or run with the OpenSees backend "
                    "(backend='opensees')."
                )

    def _member_length(self, frame_id: str) -> float:
        """Straight-line length of a frame element (model length units)."""
        elem = self.mesh_model.frame_elements.get(frame_id)
        if elem is None:
            return 0.0
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            return 0.0
        return ((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2) ** 0.5

    def _add_joint_loads(self) -> None:
        for jl in self.mesh_model.joint_loads:
            if str(jl.coord_sys or "").upper() not in ("", "GLOBAL"):
                self._warn(
                    f"joint load on {jl.node_id}: non-GLOBAL coord_sys {jl.coord_sys!r} skipped"
                )
                continue
            fx, fy, fz, mx, my, mz = to_pynite_vec6(jl.fx, jl.fy, jl.fz, jl.mx, jl.my, jl.mz)
            for comp, direction in (
                (fx, "FX"),
                (fy, "FY"),
                (fz, "FZ"),
                (mx, "MX"),
                (my, "MY"),
                (mz, "MZ"),
            ):
                if comp != 0.0:
                    self.model.add_node_load(jl.node_id, direction, comp, jl.pattern)

    def _add_member_dist_loads(self) -> None:
        # Both the authored frame distributed loads and the edge loads the
        # Preprocessor derived from area pressures are frame distributed loads;
        # convert each source load exactly once.
        loads = list(self.mesh_model.frame_dist_loads)
        loads += list(getattr(self.mesh_model, "edge_loads_from_areas", None) or [])
        for ld in loads:
            if getattr(ld, "inactive", False):
                continue
            if ld.frame_id not in self.model.members:
                self._warn(
                    f"distributed load on {ld.frame_id}: member not built "
                    "(missing/unknown section or material) — skipped"
                )
                continue
            if str(getattr(ld, "load_type", "Force")).strip().lower() != "force":
                raise NotImplementedError(
                    f"PyNite cannot model distributed {ld.load_type!r} loads "
                    f"(load on {ld.frame_id}): PyNite distributed loads are "
                    "force-only.  Remove it or run with the OpenSees backend."
                )
            direction = str(ld.direction or "").strip()
            if direction == "Projected":
                raise NotImplementedError(
                    f"PyNite cannot model a distributed 'Projected' load on "
                    f"{ld.frame_id}: it needs horizontal-projection scaling that "
                    "the backend does not apply.  Remove it or run with the "
                    "OpenSees backend (backend='opensees')."
                )
            mapped = _DIST_DIR_MAP.get(direction)
            if mapped is None:
                self._warn(
                    f"distributed load on {ld.frame_id}: unknown direction {direction!r} skipped"
                )
                continue
            pdir, sign = mapped
            # Redistributed (split-child) loads carry child-relative ``rdist_*``
            # and zeroed ``dist_*`` (see ``_redistribute_span_load_to_children``),
            # so the absolute endpoints must be rebuilt from the child's length.
            length = self._member_length(ld.frame_id)
            # Re-apply the self_weight flag so a flagged (imported) self-weight
            # load keeps PyNite's consistent-mass treatment on the modal path.
            self.model.add_member_dist_load(
                ld.frame_id,
                pdir,
                ld.val_a * sign,
                ld.val_b * sign,
                ld.rdist_a * length,
                ld.rdist_b * length,
                ld.pattern,
                self_weight=bool(getattr(ld, "self_weight", False)),
            )

    def _add_member_point_loads(self) -> None:
        for pl in getattr(self.mesh_model, "frame_point_loads", []) or []:
            if getattr(pl, "inactive", False):
                continue
            if pl.frame_id not in self.model.members:
                self._warn(
                    f"point load on {pl.frame_id}: member not built "
                    "(missing/unknown section or material) — skipped"
                )
                continue
            direction = str(pl.direction or "").strip()
            if direction == "Projected":
                self._warn(f"point 'Projected' load on {pl.frame_id} skipped")
                continue
            if str(getattr(pl, "load_type", "Force")).strip().lower() == "moment":
                mapped = _MOMENT_DIR_MAP.get(direction)
            else:
                mapped = _DIST_DIR_MAP.get(direction)
            if mapped is None:
                self._warn(f"point load on {pl.frame_id}: unknown direction {direction!r} skipped")
                continue
            pdir, sign = mapped
            # A redistributed (split-child) point load carries a child-relative
            # ``rdist`` and a zeroed ``dist``, so the position is rebuilt from
            # the child's length (``rdist * L`` also holds for unsplit frames).
            self.model.add_member_pt_load(
                pl.frame_id,
                pdir,
                pl.value * sign,
                pl.rdist * self._member_length(pl.frame_id),
                pl.pattern,
            )

    def _add_self_weights(self) -> None:
        from ..model.openings import net_area

        loads_only = set(getattr(self.mesh_model, "loads_only_area_ids", set()))
        for pname, lp in self.mesh_model.load_patterns.items():
            swf = getattr(lp, "self_weight_factor", 0.0) or 0.0
            if swf == 0.0:
                continue
            # Frame self-weight: SAP self-weight is +down (−Z).  PyNite's
            # ``add_member_self_weight`` weighs PyNite's *stored* section area
            # (``A·AMod``), so apply a per-member distributed load at the
            # authored ``A × WMod`` — matching the OpenSees builder — while AMod
            # stays folded into the stiffness section (``_add_sections``).
            for eid, elem in self.mesh_model.frame_elements.items():
                if getattr(elem, "inactive", False):
                    continue
                sec = self.mesh_model.sections.get(self.mesh_model.frame_assignments.get(eid, ""))
                if sec is None:
                    continue
                mat = self._materials.get(getattr(sec, "material", ""))
                if mat is None:
                    continue
                a = getattr(sec, "A", 0.0) or 0.0
                unit_weight = mat.unit_weight or 0.0
                if a <= 0.0 or unit_weight == 0.0:
                    continue
                wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
                wmod = 1.0 if wmod is None else float(wmod)
                w = -swf * unit_weight * a * wmod  # downward (−FY)
                length = self._member_length(eid)
                if w != 0.0 and length > 0.0:
                    self.model.add_member_dist_load(
                        eid, "FY", w, w, 0.0, length, pname, self_weight=True
                    )
            # Shell self-weight: ``add_member_self_weight`` ignores quads, so a
            # shell-only model would otherwise receive no gravity.  Distribute
            # each active shell's weight to its corner nodes as a downward (−Y)
            # nodal load, matching the OpenSees builder's convention
            # (``net_area × thickness × unit_weight``, split equally).  Loads-only
            # panels (already transferred to perimeter edge loads) are skipped.
            for aid, area in self.mesh_model.area_elements.items():
                if aid in loads_only:
                    continue
                if getattr(area, "inactive", False):
                    continue
                if getattr(area, "opening", False) or getattr(area, "null", False):
                    continue
                sec = self.mesh_model.sections.get(self.mesh_model.area_assignments.get(aid, ""))
                if sec is None:
                    continue
                mat = self._materials.get(getattr(sec, "material", ""))
                if mat is None:
                    continue
                thickness = getattr(area, "thickness", 0.0) or 0.0
                if thickness <= 0.0:
                    continue
                area_mag = net_area(self.mesh_model, area)
                if area_mag <= 0.0:
                    continue
                weight = area_mag * thickness * (mat.unit_weight or 0.0) * swf
                if weight == 0.0:
                    continue
                node_ids = getattr(area, "node_ids", None) or []
                if not node_ids:
                    continue
                per_node = -weight / len(node_ids)  # downward: −Z (fea) = −Y (PyNite)
                for nid in node_ids:
                    if nid in self.mesh_model.nodes:
                        self.model.add_node_load(nid, "FY", per_node, pname)

    def _add_combos(self) -> None:
        from ..model.sap_data import patterns_from_case

        load_cases = getattr(self.mesh_model, "load_cases", None) or {}
        for cname, combo in self.mesh_model.load_combinations.items():
            ctype = str(combo.combo_type or "").strip().lower()
            if ctype not in ("linear add", "linearadd"):
                self._warn(
                    f"combination {cname} ({combo.combo_type!r}) skipped "
                    "(PyNite combinations are linear-add only)"
                )
                continue
            factors: dict[str, float] = {}
            for entry in combo.entries:
                if entry.kind == "combo":
                    raise NotImplementedError(
                        f"combination {cname}: nested combo reference "
                        f"{entry.name!r} is not supported by the PyNite backend; "
                        "expand it to direct load cases or run with the OpenSees backend."
                    )
                # A static-case reference expands through its assigned load
                # patterns (the strings PyNite loads are keyed by); a name that
                # is not a load case is a direct pattern reference (e.g. an
                # imported PyNite model whose combinations reference its load
                # cases, which double as the pattern names).
                lc = load_cases.get(entry.name)
                pats = patterns_from_case(lc) if lc is not None else {}
                if pats:
                    for pname, pf in pats.items():
                        factors[pname] = factors.get(pname, 0.0) + entry.factor * pf
                else:
                    factors[entry.name] = factors.get(entry.name, 0.0) + entry.factor
            if factors:
                self.model.add_load_combo(cname, factors)
