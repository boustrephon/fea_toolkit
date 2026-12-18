"""Static and modal runners for the PyNite backend.

Wraps :class:`~fea_toolkit.pynite.builder.PyniteBuilder` + PyNite's
``analyze_linear`` / ``analyze_modal``, returning the same result shapes as the
OpenSees ``AnalysisBuilder`` so the two backends can be compared directly (see
``docs/pynite_backend.md`` §5).  :func:`run_static_pynite_cases` is the per-case
solver the ``run_static`` verb dispatches to, and :func:`applied_load_totals`
is the frame-load account its load/reaction summary reads.
"""

from __future__ import annotations

import copy
import math
from typing import Optional

import numpy as np

from ..model.geometry import get_local_axes, span_load_local_intensities
from ..model.openings import net_area
from ..model.sap_data import FrameDistributedLoad, apply_material_defaults
from ..utils import sum_reactions_with_overturning
from .builder import PyniteBuilder, from_pynite_point, from_pynite_vec6

__all__ = ["applied_load_totals", "run_static_pynite", "run_static_pynite_cases"]

#: The six global force/moment components, in the order the applied-load and
#: reaction summaries carry them.
_FORCE_KEYS = ("fx", "fy", "fz", "mx", "my", "mz")

#: PyNite's 12 local end-force components, in ``Member3D.f()`` order, mapped to
#: the NPZ frame-force array keys.  The builder aligns PyNite's local basis with
#: the toolkit's via ``_member_roll_delta``, so the *key* mapping is 1:1 with no
#: sign flip.
_END_FORCE_KEYS = (
    "fx_i",
    "fy_i",
    "fz_i",
    "mx_i",
    "my_i",
    "mz_i",
    "fx_j",
    "fy_j",
    "fz_j",
    "mx_j",
    "my_j",
    "mz_j",
)


def _member_length(mm, elem) -> float:
    """Straight-line length of a frame element (model length units)."""
    ni = mm.nodes.get(elem.node_i)
    nj = mm.nodes.get(elem.node_j)
    if ni is None or nj is None:
        return 0.0
    return math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)


def _defaulted_materials(mesh_model) -> dict:
    """Builder-owned material copies with SI defaults applied (never mutating).

    ``PyniteBuilder.build`` copies the mesh materials and calls
    ``apply_material_defaults`` on them, so the solver reads defaulted
    ``unit_weight`` (and E/G/nu).  The self-weight summary and span-load
    records must read the same effective values, or a model authored with an
    unset (zero) density would report zero self-weight while the solver applied
    the default density.  ``apply_material_defaults`` keeps an explicitly
    authored zero (``_density_explicit``), so a weightless material stays
    weightless.
    """
    materials = {name: copy.copy(mat) for name, mat in mesh_model.materials.items()}
    apply_material_defaults(materials, mesh_model.units)
    return materials


def _assert_supported(mesh_model, md=None) -> None:
    """Refuse to solve a model PyNite cannot faithfully model.

    The builder maps frames, quads (4-node shells) and nodal springs, but has no
    primitive for member end offsets, wall macro-elements, panel-zone springs,
    rigid diaphragms, joint constraints or triangular areas — any of those would
    be *silently dropped*, producing a silently-different model (guardrails §9
    anti-pattern 18).  Failing fast with an actionable message is deliberate.
    """
    from .runtime import pynite_unsupported

    reasons = pynite_unsupported(mesh_model, md)
    if reasons:
        raise RuntimeError(
            "PyNite cannot solve this model: "
            + "; ".join(reasons)
            + ".  Run with the OpenSees backend "
            "(backend='opensees', or 'auto' when OpenSees is available)."
        )


def _direction_global(mm, elem, direction: str) -> tuple[float, float, float]:
    """Resolve a frame-load direction to a global unit vector.

    Global directions (``X`` / ``Y`` / ``Z`` / ``Gravity``) are constants; local
    directions (``LocalX`` / ``LocalY`` / ``LocalZ``) are rotated to global by
    the member's CSI local axes — the same transform the OpenSees builder uses.
    """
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
    if direction in local_map:
        ni = mm.nodes.get(elem.node_i)
        nj = mm.nodes.get(elem.node_j)
        axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z], dtype=float)
        vx, vy, vz = get_local_axes(axis, getattr(elem, "angle", 0.0) or 0.0)
        t = np.column_stack([vx, vy, vz])
        return tuple((t @ np.array(local_map[direction])).tolist())
    return dir_map.get(direction, (0.0, 0.0, 0.0))


def applied_load_totals(mesh_model, pattern_scales: Optional[dict[str, float]] = None) -> dict:
    """Per-pattern applied-load totals ``{pattern: {fx, fy, fz, mx, my, mz}}``.

    A backend-agnostic account of the loads the builder applies, read straight
    from the frozen ``MeshModel`` — frame and shell self-weight (the shell
    weight with the same authored-area × WMod mapping the builder uses), joint
    loads, frame gravity, distributed and point loads.  Self-weight is computed
    from *defaulted* material densities (SI defaults applied to a copy, exactly
    as ``PyniteBuilder.build`` does), so an authored-but-unset density reports
    the same weight the solver applies.  Area (shell) *pressure* is not summed
    here: it is carried by the quad elements, not by the frame-load lists this
    helper walks.  Each total is the load's own contribution (already scaled by
    its pattern factor), so summing a case's patterns gives the case's factored
    applied load — the same contract ``AnalysisBuilder._applied_load_totals``
    exposes, computed here without an OpenSees build.
    """

    def _empty():
        return dict.fromkeys(_FORCE_KEYS, 0.0)

    def _scale(pname: str) -> float:
        if pattern_scales is None:
            return 1.0
        return float(pattern_scales.get(pname, 1.0))

    totals: dict[str, dict[str, float]] = {}

    def add(pname: str, **comps: float) -> None:
        d = totals.setdefault(pname, _empty())
        for k, v in comps.items():
            d[k] += v

    mm = mesh_model
    materials = _defaulted_materials(mm)

    # Self-weight — one −Z total per active member (and shell) carrying a weight
    # density, matching the builder's self-weight mapping.
    loads_only = set(getattr(mm, "loads_only_area_ids", set()))
    for pname, lp in mm.load_patterns.items():
        swf = getattr(lp, "self_weight_factor", 0.0) or 0.0
        if abs(swf) < 1e-12:
            continue
        fz = 0.0
        for eid, elem in mm.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            sec = mm.sections.get(mm.frame_assignments.get(eid, ""))
            if sec is None:
                continue
            mat = materials.get(sec.material)
            if mat is None:
                continue
            # Authored area × WMod, matching the builder (default 1.0 when
            # missing; an explicit zero suppresses the weight).
            wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
            wmod = 1.0 if wmod is None else float(wmod)
            fz -= (
                (getattr(sec, "A", 0.0) or 0.0)
                * (mat.unit_weight or 0.0)
                * _member_length(mm, elem)
                * wmod
            )
        # Shell self-weight, matching the builder's corner-node distribution —
        # exclude loads-only panels and openings.
        for aid, area in mm.area_elements.items():
            if aid in loads_only:
                continue
            if (
                getattr(area, "inactive", False)
                or getattr(area, "opening", False)
                or getattr(area, "null", False)
            ):
                continue
            sec = mm.sections.get(mm.area_assignments.get(aid, ""))
            if sec is None:
                continue
            mat = materials.get(sec.material)
            if mat is None:
                continue
            thickness = getattr(area, "thickness", 0.0) or 0.0
            if thickness <= 0.0:
                continue
            area_mag = net_area(mm, area)
            if area_mag <= 0.0:
                continue
            fz -= area_mag * thickness * (mat.unit_weight or 0.0)
        add(pname, fz=fz * swf * _scale(pname))

    # Joint loads (global, already six-component).
    for jl in getattr(mm, "joint_loads", []):
        s = _scale(jl.pattern)
        add(
            jl.pattern,
            fx=jl.fx * s,
            fy=jl.fy * s,
            fz=jl.fz * s,
            mx=jl.mx * s,
            my=jl.my * s,
            mz=jl.mz * s,
        )

    # Frame gravity loads (explicit multipliers on member self-weight).
    for gl in getattr(mm, "frame_gravity_loads", []):
        elem = mm.frame_elements.get(gl.frame_id)
        if elem is None or getattr(elem, "inactive", False):
            continue
        sec = mm.sections.get(mm.frame_assignments.get(gl.frame_id, ""))
        if sec is None:
            continue
        mat = materials.get(sec.material)
        if mat is None:
            continue
        w = (getattr(sec, "A", 0.0) or 0.0) * (mat.unit_weight or 0.0) * _member_length(mm, elem)
        s = _scale(gl.pattern)
        add(
            gl.pattern,
            fx=w * gl.multiplier_x * s,
            fy=w * gl.multiplier_y * s,
            fz=w * gl.multiplier_z * s,
        )

    # Distributed loads (force type) — total = average intensity × span × length.
    # Both the authored frame distributed loads and the edge loads the
    # Preprocessor derived from area pressures are frame distributed loads, so
    # both contribute to the factored applied-load accounting.
    dist_loads = list(getattr(mm, "frame_dist_loads", []) or [])
    dist_loads += list(getattr(mm, "edge_loads_from_areas", []) or [])
    for ld in dist_loads:
        if getattr(ld, "inactive", False):
            continue
        if str(getattr(ld, "load_type", "Force")).strip().lower() != "force":
            continue
        elem = mm.frame_elements.get(ld.frame_id)
        if elem is None or getattr(elem, "inactive", False):
            continue
        gdir = _direction_global(mm, elem, str(ld.direction or "").strip())
        span = abs((ld.rdist_b or 0.0) - (ld.rdist_a or 0.0))
        avg = (ld.val_a + ld.val_b) * 0.5 * span * _member_length(mm, elem)
        s = _scale(ld.pattern)
        add(ld.pattern, fx=avg * gdir[0] * s, fy=avg * gdir[1] * s, fz=avg * gdir[2] * s)

    # Point loads (force / moment).
    for pl in getattr(mm, "frame_point_loads", []):
        if getattr(pl, "inactive", False):
            continue
        elem = mm.frame_elements.get(pl.frame_id)
        if elem is None or getattr(elem, "inactive", False):
            continue
        gdir = _direction_global(mm, elem, str(pl.direction or "").strip())
        s = _scale(pl.pattern)
        if str(getattr(pl, "load_type", "Force")).strip().lower() == "moment":
            add(
                pl.pattern,
                mx=pl.value * gdir[0] * s,
                my=pl.value * gdir[1] * s,
                mz=pl.value * gdir[2] * s,
            )
        else:
            add(
                pl.pattern,
                fx=pl.value * gdir[0] * s,
                fy=pl.value * gdir[1] * s,
                fz=pl.value * gdir[2] * s,
            )

    return totals


#: Distributed-load directions the PyNite builder actually applies (mirrors
#: ``PyniteBuilder._DIST_DIR_MAP``) — the only directions the span-load
#: projection (:func:`~fea_toolkit.model.geometry_frames.span_load_local_intensities`)
#: represents faithfully.  That helper strips the direction internally, so a
#: whitespace-padded spelling (e.g. ``" X "``) projects identically to the
#: builder's own ``direction.strip()`` — no extra normalization is needed here.
_SPAN_LOAD_DIRECTIONS = frozenset(("X", "Y", "Z", "Gravity", "LocalX", "LocalY", "LocalZ"))


def _span_load_records(mesh_model, patterns: dict[str, float]) -> list[dict]:
    """Element-local, case-scaled span-load records for one case's patterns.

    The PyNite analogue of the OpenSees builder's ``LoadMixin._record_span_load``:
    for every distributed load the builder actually applied — the explicit
    ``frame_dist_loads`` / ``edge_loads_from_areas`` plus the full-span frame
    self-weight the builder emits per self-weight pattern — the clamped
    parametric span and the local ``(wx/wy/wz)`` trapezoid, scaled by the load's
    pattern factor in *patterns*.  These are the ``span_loads`` entries the
    archive writer turns into the ``span_load_*`` block (schema v6), so a
    member-force diagram over a PyNite archive reconstructs the interior force
    instead of the straight I→J line — parity with the OpenSees path.

    Args:
        mesh_model: Frozen topology (``frame_dist_loads`` +
            ``edge_loads_from_areas`` hold the applied distributed loads).
        patterns: The case's ``{pattern: factor}`` mapping; only loads whose
            pattern is present are recorded, scaled by its factor.

    Returns:
        A list of ``{"frame_id", "a", "b", "wx_a", "wy_a", "wz_a", "wx_b",
        "wy_b", "wz_b"}`` records.
    """
    records: list[dict] = []
    materials = _defaulted_materials(mesh_model)
    loads = list(getattr(mesh_model, "frame_dist_loads", []) or [])
    loads += list(getattr(mesh_model, "edge_loads_from_areas", []) or [])
    for load in loads:
        if getattr(load, "inactive", False):
            continue
        if str(getattr(load, "load_type", "Force")).strip().lower() != "force":
            continue
        if str(getattr(load, "direction", "") or "").strip() not in _SPAN_LOAD_DIRECTIONS:
            continue
        if load.pattern not in patterns:
            continue
        elem = mesh_model.frame_elements.get(load.frame_id)
        if elem is None or getattr(elem, "inactive", False):
            continue
        ni = mesh_model.nodes.get(elem.node_i)
        nj = mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z], dtype=float)
        vx, vy, vz = get_local_axes(axis, float(getattr(elem, "angle", 0.0) or 0.0))
        sl = span_load_local_intensities(load, vx, vy, vz)
        scale = float(patterns[load.pattern])
        records.append(
            {
                "frame_id": load.frame_id,
                "a": sl["a"],
                "b": sl["b"],
                "wx_a": sl["wx_a"] * scale,
                "wy_a": sl["wy_a"] * scale,
                "wz_a": sl["wz_a"] * scale,
                "wx_b": sl["wx_b"] * scale,
                "wy_b": sl["wy_b"] * scale,
                "wz_b": sl["wz_b"] * scale,
            }
        )

    # Frame self-weight: the builder emits a full-span downward (−Z) distributed
    # load at ``swf × unit_weight × A × WMod`` per active member (self_weight
    # flagged), which the explicit-load loop above does not see — record it too,
    # scaled by the case factor, so the archive's span-load block matches the
    # loads PyNite actually applied.
    for pname, factor in patterns.items():
        lp = mesh_model.load_patterns.get(pname)
        swf = float(getattr(lp, "self_weight_factor", 0.0) or 0.0)
        if abs(swf) < 1e-12:
            continue
        for eid, elem in mesh_model.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            sec = mesh_model.sections.get(mesh_model.frame_assignments.get(eid, ""))
            if sec is None:
                continue
            mat = materials.get(sec.material)
            if mat is None:
                continue
            a = getattr(sec, "A", 0.0) or 0.0
            unit_weight = mat.unit_weight or 0.0
            if a <= 0.0 or unit_weight == 0.0:
                continue
            wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
            wmod = 1.0 if wmod is None else float(wmod)
            w = swf * unit_weight * a * wmod  # downward intensity (positive)
            if w == 0.0:
                continue
            ni = mesh_model.nodes.get(elem.node_i)
            nj = mesh_model.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z], dtype=float)
            vx, vy, vz = get_local_axes(axis, float(getattr(elem, "angle", 0.0) or 0.0))
            sl = span_load_local_intensities(
                FrameDistributedLoad(
                    pattern=pname,
                    frame_id=eid,
                    direction="Gravity",
                    load_type="Force",
                    shape="Uniform",
                    val_a=w,
                    val_b=w,
                    rdist_a=0.0,
                    rdist_b=1.0,
                    dist_a=0.0,
                    dist_b=1.0,
                ),
                vx,
                vy,
                vz,
            )
            scale = float(factor)
            records.append(
                {
                    "frame_id": eid,
                    "a": sl["a"],
                    "b": sl["b"],
                    "wx_a": sl["wx_a"] * scale,
                    "wy_a": sl["wy_a"] * scale,
                    "wz_a": sl["wz_a"] * scale,
                    "wx_b": sl["wx_b"] * scale,
                    "wy_b": sl["wy_b"] * scale,
                    "wz_b": sl["wz_b"] * scale,
                }
            )
    return records


def _span_point_records(mesh_model, patterns: dict[str, float]) -> list[dict]:
    """Element-local, case-scaled point-force records for one case's patterns.

    The PyNite analogue of the OpenSees builder's ``LoadMixin._record_point_load``:
    for every frame point *force* the builder applied (``frame_point_loads``,
    force type only — point moments have no point-load record), the clamped
    parametric position and the local ``(px/py/pz)`` force, scaled by the load's
    pattern factor in *patterns*.  Nodal forces (joint loads, self-weight corner
    loads) are deliberately **not** recorded here.
    """
    records: list[dict] = []
    for pl in getattr(mesh_model, "frame_point_loads", []) or []:
        if getattr(pl, "inactive", False):
            continue
        if str(getattr(pl, "load_type", "Force")).strip().lower() != "force":
            continue
        direction = str(getattr(pl, "direction", "") or "").strip()
        if direction not in _SPAN_LOAD_DIRECTIONS:
            continue
        if pl.pattern not in patterns:
            continue
        elem = mesh_model.frame_elements.get(pl.frame_id)
        if elem is None or getattr(elem, "inactive", False):
            continue
        ni = mesh_model.nodes.get(elem.node_i)
        nj = mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z], dtype=float)
        vx, vy, vz = get_local_axes(axis, float(getattr(elem, "angle", 0.0) or 0.0))
        gdir = _direction_global(mesh_model, elem, direction)
        T = np.column_stack([vx, vy, vz])
        local = T.T @ np.array(gdir)
        value = float(pl.value) * float(patterns[pl.pattern])
        records.append(
            {
                "frame_id": pl.frame_id,
                "a": max(0.0, min(1.0, float(getattr(pl, "rdist", 0.0) or 0.0))),
                "px": value * local[0],
                "py": value * local[1],
                "pz": value * local[2],
            }
        )
    return records


def _extract_case(model, mesh_model, combo_name: str) -> dict:
    """Read displacements, element forces and reactions for one solved combo."""
    displacements: dict[str, list[float]] = {}
    for nid, node in model.nodes.items():
        if combo_name not in node.DX:
            continue
        dx, dy, dz, rx, ry, rz = from_pynite_vec6(
            node.DX[combo_name],
            node.DY[combo_name],
            node.DZ[combo_name],
            node.RX[combo_name],
            node.RY[combo_name],
            node.RZ[combo_name],
        )
        displacements[nid] = [dx, dy, dz, rx, ry, rz]

    element_forces: dict[str, list[float]] = {key: [] for key in _END_FORCE_KEYS}
    for eid, elem in mesh_model.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        member = model.members.get(eid)
        if member is None:
            # An active frame the builder skipped (no/unknown section or
            # material) still occupies a geometry-order slot — fill it with NaN
            # so the force arrays stay aligned with the archive geometry
            # (``frame_sap_id`` and each force value stay paired per frame).
            for key in _END_FORCE_KEYS:
                element_forces[key].append(float("nan"))
            continue
        sub_members = list(getattr(member, "sub_members", {}).values())
        if sub_members:
            # Read the I-end components from the first solved sub-member and the
            # J-end components from the last — a physical member that PyNite
            # subdivided at intermediate nodes has no single ``f()``, and the
            # frozen builder members carry a single sub-member (so this also
            # covers them).  Keep a single archive slot for the original frame.
            f_i = np.asarray(sub_members[0].f(combo_name)).reshape(-1)[:6]
            f_j = np.asarray(sub_members[-1].f(combo_name)).reshape(-1)[6:12]
            f = np.concatenate([f_i, f_j])
        else:
            f = np.asarray(member.f(combo_name)).reshape(-1)
        for index, key in enumerate(_END_FORCE_KEYS):
            element_forces[key].append(float(f[index]))

    reactions: dict[str, dict[str, float]] = {}
    # Reactions come from both fixed supports and nodal springs: a spring
    # (soil) node carries a reaction even though it is not in ``restraints``.
    reaction_nodes = set(mesh_model.restraints)
    for spring in getattr(mesh_model, "point_springs", []) or []:
        reaction_nodes.add(spring.node_id)
    for nid in reaction_nodes:
        node = model.nodes.get(nid)
        if node is None or combo_name not in node.RxnFX:
            continue
        fx, fy, fz, mx, my, mz = from_pynite_vec6(
            node.RxnFX[combo_name],
            node.RxnFY[combo_name],
            node.RxnFZ[combo_name],
            node.RxnMX[combo_name],
            node.RxnMY[combo_name],
            node.RxnMZ[combo_name],
        )
        reactions[nid] = {"fx": fx, "fy": fy, "fz": fz, "mx": mx, "my": my, "mz": mz}

    return {
        "nodal_displacements": displacements,
        "element_forces": element_forces,
        "reactions": reactions,
    }


def run_static_pynite(
    mesh_model,
    pattern_scales: Optional[dict[str, float]] = None,
    config: Optional[dict] = None,
    log=None,
) -> dict:
    """Build the frozen ``MeshModel`` in PyNite and run a linear static solve.

    The requested load patterns are combined into a single PyNite load
    combination (named ``"PYNITE"``) and solved with ``analyze_linear``.
    Displacements, element forces and reactions are read back into the
    fea_toolkit Z-up frame, so the returned dict is directly comparable with
    ``AnalysisBuilder.run_static_analysis(pattern_scales=...)``.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        pattern_scales: Load-pattern name → factor (default: every pattern at
            1.0).  Combined into one superposition, so a single-pattern call
            reproduces a single OpenSees case.
        config: Optional builder-config dict forwarded to
            :class:`~fea_toolkit.pynite.builder.PyniteBuilder`.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        ``{"nodal_displacements": {node_id: [dx, dy, dz, rx, ry, rz]},
        "element_forces": {key: [per-active-element floats]},
        "reactions": {node_id: {"fx", "fy", "fz", "mx", "my", "mz"}}}`` in
        model units and the fea_toolkit (Z-up) frame.

    Raises:
        ImportError: If PyNiteFEA is not installed (or Python < 3.11).
    """
    _assert_supported(mesh_model)
    builder = PyniteBuilder(mesh_model, config=config, log=log)
    model = builder.build()

    if pattern_scales is None:
        pattern_scales = dict.fromkeys(mesh_model.load_patterns, 1.0)

    combo_name = "PYNITE"
    model.add_load_combo(combo_name, dict(pattern_scales))
    model.analyze_linear()
    return _extract_case(model, mesh_model, combo_name)


def run_static_pynite_cases(
    md,
    mesh_model,
    cases: dict[str, dict[str, float]],
    *,
    config: Optional[dict] = None,
    raw_out: Optional[dict] = None,
    should_cancel=None,
    on_progress=None,
    log=None,
) -> dict:
    """Solve each ``{case: {pattern: factor}}`` entry with PyNite, in one pass.

    The PyNite analogue of ``analysis.linear.run_case_set`` for the solver half:
    it builds the model once, adds one load combination per case, solves them in
    a single ``analyze_linear``, then assembles the same result contract the
    ``run_static`` verb expects — per-case ``nodal_displacements`` and
    ``element_forces`` for :func:`~fea_toolkit.io.npz_writer.results_arrays`, and
    a per-case ``{analysis, applied, summed}`` summary for
    :func:`~fea_toolkit.analysis.linear.render_load_reaction_rows`.  Combination
    reduction stays the ``combine`` verb's job, exactly as on the OpenSees path.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData` — supplies
            the unit labels for the archive.
        mesh_model: Pre-processed topology from the Preprocessor.
        cases: ``{case_name: {pattern: factor}}`` to solve, in run order.
        config: Optional builder-config dict forwarded to ``PyniteBuilder``.
        raw_out: Optional dict filled with each case's raw payload
            (``nodal_displacements`` / ``element_forces``) — the shape
            :func:`~fea_toolkit.analysis.combinations.build_combination_results`
            reduces, so a later ``combine`` step works on the PyNite path.
        should_cancel: Optional zero-argument callable polled before the solve.
        on_progress: Optional ``(index, case_name, total)`` callback, called per
            case during extraction (the solve itself is a single pass).
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        ``{"arrays", "cases", "failed", "unreduced", "cancelled", "summaries"}``
        — the same shape :func:`~fea_toolkit.analysis.linear.run_case_set`
        returns (``"unreduced"`` is always empty here; reduction is the
        ``combine`` verb's concern).

    Notes:
        The archive produced here carries **frame** results only —
        ``nodal_displacements`` / ``element_forces`` per case, plus the
        per-element ``span_load_*`` block (the element-local, case-scaled
        distributed loads) so a member-force diagram reconstructs the interior
        force — parity with the OpenSees archive.  Quad (shell) force
        resultants (``shell_forces`` / ``shell_corner_forces``) are **not**
        exported; a caller that needs shell results must run the OpenSees
        backend.
    """
    from ..io.npz_writer import results_arrays

    _assert_supported(mesh_model, md)
    builder = PyniteBuilder(mesh_model, config=config, log=log)
    model = builder.build()

    case_items: list[tuple[str, dict[str, float], str]] = []
    for index, (case_name, patterns) in enumerate(cases.items(), start=1):
        if should_cancel is not None and should_cancel():
            break
        combo = f"PYNITE:{index}:{case_name}"
        # Snapshot the factors once and use that same snapshot for both the
        # solve and the case summary, so a later mutation of the caller's
        # mapping cannot change the reported factors independently of the load
        # PyNite actually applied.
        snapshot = dict(patterns)
        model.add_load_combo(combo, snapshot)
        case_items.append((case_name, snapshot, combo))

    cancelled = len(case_items) < len(cases)
    if should_cancel is not None and should_cancel():
        cancelled = True

    raw: dict = {} if raw_out is None else raw_out
    case_payloads: dict = {}  # only the successes produced by this call
    summaries: list = []
    failed: list = []
    total = len(case_items)

    if not cancelled:
        if on_progress is not None:
            # Signal the batch-solving phase (index 0, no case name) so the
            # recipe's case indicator can show that solving is active before
            # any per-case extraction begins.
            on_progress(0, "", total)
        # Poll for cancellation immediately after the progress callback and
        # before the (non-interruptible) batch solve: a stop requested while the
        # solver UI was drawing must still skip ``analyze_linear``.
        if should_cancel is not None and should_cancel():
            cancelled = True
        else:
            try:
                model.analyze_linear()
            except Exception as exc:
                # A solver failure marks every registered case failed and
                # returns the documented case-set result instead of propagating.
                failed.extend(case_name for case_name, _p, _c in case_items)
                if log is not None and hasattr(log, "warning"):
                    log.warning("pynite", f"batch solve failed — {exc}")
            else:
                # The batch solve is a single pass and is not interruptible, but
                # the cooperative contract is still honoured: poll for
                # cancellation between extractions, stopping with only the
                # results already published.
                for index, (case_name, patterns, combo) in enumerate(case_items, start=1):
                    if should_cancel is not None and should_cancel():
                        cancelled = True
                        break
                    if on_progress is not None:
                        on_progress(index, case_name, total)
                    # Poll again immediately after the progress callback: a stop
                    # requested while the UI drew this case (including the last)
                    # must still mark the run cancelled before extraction.
                    if should_cancel is not None and should_cancel():
                        cancelled = True
                        break
                    try:
                        out = _extract_case(model, mesh_model, combo)
                        summed = sum_reactions_with_overturning(out["reactions"], mesh_model.nodes)
                        totals = applied_load_totals(mesh_model, patterns)
                        applied = dict.fromkeys(_FORCE_KEYS, 0.0)
                        for pname in patterns:
                            t = totals.get(pname)
                            if t:
                                for k in _FORCE_KEYS:
                                    applied[k] += t[k]
                        summary = {
                            "analysis": case_name,
                            "applied": applied,
                            "summed": dict(summed),
                        }
                        payload = {
                            "nodal_displacements": out["nodal_displacements"],
                            "element_forces": out["element_forces"],
                            "span_loads": _span_load_records(mesh_model, patterns),
                            "point_loads": _span_point_records(mesh_model, patterns),
                            "reactions": out["reactions"],
                        }
                    except Exception as exc:
                        failed.append(case_name)
                        if log is not None and hasattr(log, "warning"):
                            log.warning("pynite", f"{case_name} failed — {exc}")
                    else:
                        summaries.append(summary)
                        raw[case_name] = payload
                        case_payloads[case_name] = payload

    arrays = results_arrays(md, static_results=case_payloads, mesh_model=mesh_model)
    return {
        "arrays": arrays,
        "cases": list(case_payloads),
        "failed": failed,
        "unreduced": [],
        "cancelled": cancelled,
        "summaries": summaries,
    }


# ── Modal ──────────────────────────────────────────────────────────
# fea_toolkit (Z-up) mass direction → (PyNite nodal-load direction, PyNite
# mass_direction).  The load magnitude sign is irrelevant (PyNite takes abs),
# but the axis must match: our Z ↔ PyNite Y, our Y ↔ PyNite -Z, our X ↔ PyNite X.
_MASS_DIR_TO_PYNITE = {
    "X": ("FX", "X"),
    "Y": ("FZ", "Z"),
    "Z": ("FY", "Y"),
}


def _unique_case_name(model, base: str) -> str:
    """A load-case / combo name that collides with nothing already authored.

    PyNite's ``analyze_modal`` converts the named mass combo's loads to mass; a
    synthetic name must not shadow an authored load case or combination, or
    PyNite would fold the wrong loads into the modal mass.
    """
    taken: set[str] = set(model.load_combos)
    for node in model.nodes.values():
        for _, _, case in node.NodeLoads:
            taken.add(case)
    for member in model.members.values():
        for dist in member.DistLoads:
            taken.add(dist[5])
        for pt in member.PtLoads:
            taken.add(pt[3])
    name = base
    counter = 2
    while name in taken:
        name = f"{base}_{counter}"
        counter += 1
    return name


def _has_active_shells(mesh_model) -> bool:
    """True when the mesh carries an active structural quad (a shell)."""
    loads_only = set(getattr(mesh_model, "loads_only_area_ids", set()))
    for aid, area in getattr(mesh_model, "area_elements", {}).items():
        if aid in loads_only:
            continue
        if (
            getattr(area, "inactive", False)
            or getattr(area, "opening", False)
            or getattr(area, "null", False)
        ):
            continue
        if len(getattr(area, "node_ids", ())) == 4:
            return True
    return False


def _frame_self_masses(mesh_model, g) -> dict[str, float]:
    """Lumped translational mass from frame element self-mass (authored A × MMod).

    Mirrors the OpenSees builder's ``_mass_from_elements`` frame loop: each
    active frame contributes ``A · unit_weight · L / g · MMod`` (the authored
    area, scaled by the mass modifier), lumped half to each end node.  This is
    what the default self-mass path supplies, so the modal mass does not depend
    on the stiffness-modified area PyNite stores via ``add_section``.
    """
    masses: dict[str, float] = {}
    mm = mesh_model
    for eid, elem in mm.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        sec = mm.sections.get(mm.frame_assignments.get(eid, ""))
        if sec is None:
            continue
        mat = mm.materials.get(sec.material)
        if mat is None or abs(mat.unit_weight) < 1e-12:
            continue
        ni = mm.nodes.get(elem.node_i)
        nj = mm.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = _member_length(mm, elem)
        if length < 1e-12:
            continue
        weight = (getattr(sec, "A", 0.0) or 0.0) * mat.unit_weight * length
        mmod = (getattr(sec, "modifiers", {}) or {}).get("MMod")
        mmod = 1.0 if mmod is None else float(mmod)
        mass = weight / g * mmod
        masses[elem.node_i] = masses.get(elem.node_i, 0.0) + mass * 0.5
        masses[elem.node_j] = masses.get(elem.node_j, 0.0) + mass * 0.5
    return masses


def _physical_translational_mass_dofs(mesh_model, masses) -> int:
    """Free translational DOFs carrying physical lumped mass.

    PyNite's ``M()`` adds a tiny stabilization mass to every massless DOF, so a
    lumped-mass modal solve (translation-only node mass) would otherwise return
    spurious high-frequency modes from the massless rotational DOFs.  The mode
    request is clamped to the count of *physical* translational mass DOFs so
    those artifacts are never reported.
    """
    dofs = 0
    for nid, m in masses.items():
        if m <= 0:
            continue
        r = mesh_model.restraints.get(nid)
        if r is not None:
            fixed_trans = sum(bool(r.dofs[i]) for i in range(3))
            dofs += 3 - fixed_trans
        else:
            dofs += 3
    return dofs


def run_modal_pynite(
    mesh_model,
    num_modes: int = 12,
    masses: Optional[dict[str, float]] = None,
    mass_direction: str = "X",
    gravity: Optional[float] = None,
    config: Optional[dict] = None,
    log=None,
) -> dict:
    """Build the frozen ``MeshModel`` in PyNite and run a modal (eigen) solve.

    Mass comes from **either** source, so they never double-count:

    * **member self-mass** (``masses=None``) — derived as lumped frame self-mass
      ``A · unit_weight · L / g · MMod`` (the authored area, scaled by the mass
      modifier, exactly as the OpenSees builder computes it) and supplied through
      the same lumped path below;
    * **lumped nodal mass** (``masses`` given) — *masses* (``{node_id: mass}``,
      model mass units) is mapped to ``F = m·g`` nodal loads in *mass_direction*,
      which PyNite converts back to lumped translational mass (``node.M``,
      translation only) — the same diagonal mass OpenSees poses.

    ``mass_direction`` is a *load-conversion selector*, not a mass-direction
    filter: the lumped mass is supplied as ``F = m·g`` nodal loads along one
    axis, and PyNite converts those loads back to a **diagonal** translational
    mass — so a mass supplied in any one direction populates all three
    translational mass terms (``node.M``).  There is no need to run X/Y/Z
    solves and merge their results.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        num_modes: Number of modes to extract.
        masses: Optional lumped translational mass per node (model mass units),
            e.g. ``{node_id: m}`` from ``added_masses``.  ``None`` uses member
            self-mass only; when given, member self-mass is ignored so the two
            never double-count.
        mass_direction: Which axis to apply the ``m·g`` conversion load along
            (``"X"``, ``"Y"`` or ``"Z"`` in the fea_toolkit Z-up frame).  This is
            a conversion detail only: the resulting mass is diagonal, so it
            populates all three translational terms.  Default ``"X"``.
        gravity: Acceleration due to gravity; ``None`` derives it from the
            model's length unit via :func:`~fea_toolkit.utils.g_from_units`.
        config: Optional builder-config dict forwarded to
            :class:`~fea_toolkit.pynite.builder.PyniteBuilder`.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        ``{"periods": [...], "frequencies": [...], "eigenvalues": [...],
        "num_modes": int, "num_modes_requested": int,
        "shapes": {mode: {node_tag: (dx, dy, dz)}}}`` — the
        periods/frequencies in the model's own units (seconds / Hz), shapes in
        the fea_toolkit (Z-up) frame, and ``num_modes_requested`` (the caller's
        *num_modes*, before any clamp to the reduced system size and then to the
        physical translational mass DOFs).  Each shape is keyed by the node's
        integer **tag** (not its SAP string id), matching the OpenSees modal
        backend and the RC-Tcl mode1 lateral-load lookup.

    Raises:
        ImportError: If PyNiteFEA is not installed (or Python < 3.11).
        ValueError: If *mass_direction* is not one of X / Y / Z, a *masses*
            entry is negative, or the lumped-mass path has no physical
            translational mass DOFs (a massless model).
        RuntimeError: If the self-mass path (``masses=None``) is used with active
            structural shells, which PyNite cannot supply mass for.
    """
    import math

    from ..utils import g_from_units

    direction = mass_direction.strip().upper()
    if direction not in _MASS_DIR_TO_PYNITE:
        raise ValueError(f"mass_direction must be X, Y or Z (got {mass_direction!r})")
    load_dir, pynite_dir = _MASS_DIR_TO_PYNITE[direction]

    if gravity is None:
        gravity = g_from_units(mesh_model.units)

    _assert_supported(mesh_model)
    # PyNite supplies no mass for quads/plates; the self-mass path
    # (``masses=None``) leaves structural shells massless, so a modal solve would
    # silently drop their mass.  Only the lumped path (``masses`` given) can
    # carry shell mass, so reject the self-mass path when active structural
    # shells are present.
    if masses is None:
        if _has_active_shells(mesh_model):
            raise RuntimeError(
                "PyNite cannot supply shell mass in modal analysis (quads/plates "
                "carry no mass); run with the OpenSees backend (backend='opensees') "
                "or supply lumped shell mass via ``masses``."
            )
        # Default self-mass path: derive lumped frame self-mass (authored area ×
        # MMod) exactly as the OpenSees builder does, then feed it through the
        # lumped path below so the modal mass does not depend on the
        # stiffness-modified area PyNite stores via ``add_section``.
        masses = _frame_self_masses(mesh_model, gravity)
    builder = PyniteBuilder(
        mesh_model, config={**(config or {}), "ignore_self_mass": True}, log=log
    )
    model = builder.build()

    # Clamp the requested mode count below the reduced system's size.  PyNite
    # solves ``scipy.sparse.linalg.eigsh(k=num_modes)``, which requires
    # ``k < N`` (the matrix dimension), so requesting as many modes as there are
    # free DOFs would raise.
    requested_modes = num_modes
    n_fixed_dofs = sum(
        sum(bool(d) for d in (getattr(r, "dofs", None) or []))
        for r in mesh_model.restraints.values()
    )
    system_size = 6 * len(mesh_model.nodes) - n_fixed_dofs
    if system_size < 2:
        raise ValueError(
            f"PyNite's modal solve needs at least 2 free DOFs, but this model "
            f"has {system_size}; solve the reduced system directly or run the "
            "OpenSees backend."
        )
    num_modes = max(1, min(num_modes, system_size - 1))
    if num_modes != requested_modes and log is not None and hasattr(log, "warning"):
        log.warning(
            "pynite",
            f"modal: requested {requested_modes} modes exceeds the reduced "
            f"system size ({system_size}); using {num_modes}",
        )

    if masses is not None:
        # Lumped-mass path: PyNite's self-mass is zeroed (ignore_self_mass) and
        # the lumped masses are fed as nodal loads, converted back by node.M().
        # Lumped translational mass populates only the translational DOFs of the
        # massed nodes; the remaining free DOFs carry PyNite's tiny
        # stabilization mass, whose modes are artifacts, so the request is
        # clamped to the physical translational mass DOFs and no
        # stabilization-mass mode is reported.
        physical_dofs = _physical_translational_mass_dofs(mesh_model, masses)
        if physical_dofs == 0:
            raise ValueError(
                "run_modal_pynite: the lumped-mass path is massless (no physical "
                "translational mass DOFs — every massed node is fully restrained "
                "or carries zero mass); supply nonzero mass on a free node."
            )
        num_modes = max(1, min(num_modes, physical_dofs))
        if num_modes != requested_modes and log is not None and hasattr(log, "warning"):
            log.warning(
                "pynite",
                f"modal: requested {requested_modes} modes exceeds the physical "
                f"translational mass DOFs ({physical_dofs}); using {num_modes}",
            )
        mass_case = _unique_case_name(model, "MASS")
        for nid, m in masses.items():
            if m < 0:
                raise ValueError(
                    f"run_modal_pynite: node {nid!r} carries a negative mass "
                    f"{m!r}, which cannot be converted to a nodal load."
                )
            if m:
                model.add_node_load(nid, load_dir, m * gravity, mass_case)
        mass_combo = _unique_case_name(model, "MASS")
        model.add_load_combo(mass_combo, {mass_case: 1.0})

    model.analyze_modal(num_modes, mass_combo, pynite_dir, gravity)

    frequencies = list(model.frequencies)
    # Select valid solver indices once (excluding zero / non-finite
    # frequencies), then build every modal field from the same indices so
    # frequencies, periods, eigenvalues, shapes and num_modes stay aligned.
    valid = [i for i, f in enumerate(frequencies) if f > 0.0 and math.isfinite(f)]
    periods = [1.0 / frequencies[i] for i in valid]
    eigenvalues = [(2.0 * math.pi * frequencies[i]) ** 2 for i in valid]

    shapes: dict[int, dict[int, tuple[float, float, float]]] = {}
    for mode_index, i in enumerate(valid):
        combo = f"Mode {i + 1}"
        per_node: dict[int, tuple[float, float, float]] = {}
        for nid, node in model.nodes.items():
            if combo not in node.DX:
                continue
            dx, dy, dz = from_pynite_point(node.DX[combo], node.DY[combo], node.DZ[combo])
            # Key shapes by the OpenSees integer node tag (not the SAP string
            # id), so archive writing and the mode1 pushover loader resolve the
            # same nodes as the OpenSees modal backend.
            ft_node = mesh_model.nodes.get(nid)
            if ft_node is None:
                continue
            per_node[ft_node.node_tag] = (dx, dy, dz)
        shapes[mode_index] = per_node

    return {
        "periods": periods,
        "frequencies": [frequencies[i] for i in valid],
        "eigenvalues": eigenvalues,
        "num_modes": len(valid),
        "num_modes_requested": requested_modes,
        "shapes": shapes,
    }
