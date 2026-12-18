"""Standalone review and integrity checks for parsed SAP2000 (.s2k) models.

This module provides a **solver-free first-pass review** of a
:class:`~fea_toolkit.model.sap_data.SAPModelData` instance: an inventory
of the model contents, connectivity diagnostics (loose nodes, duplicate
coordinates, independent/floating sub-structures) and a collection of
data-integrity checks that catch the issues which typically precede a
singular stiffness matrix or a silently wrong analysis.

The review never builds an OpenSees domain.  An optional second phase
(``include_analysis=True``) runs a modal and a linear-static analysis via
the normal Preprocessor → AnalysisBuilder pipeline to confirm static and
dynamic behaviour (periods, mass participation, reactions and
singularity detection).

Public API
----------
review_model
    Run the full review on a :class:`SAPModelData` instance.
review_s2k_file
    Parse a ``.s2k`` path and review it in one call.
print_review_report
    Print a human-readable console summary.
format_review_markdown
    Render the review as a Markdown document.
main
    Command-line entry point — ``python -m fea_toolkit.model.review <path>``.

The core review has **no pandas dependency** (it returns plain dicts and
lists) so it stays importable in dependency-light environments.
"""

import argparse
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from .._unit_scaling import force_unit_label, length_unit_label
from .checks import (
    _constraint_is_supported,
    _constraint_nodes_connected,
    _constraint_ties_translations,
    _supported_constraint_groups,
    check_brace_buckling,
    check_model_connectivity,
    check_self_weight_consistency,
)
from .sap_data import FRAME_RELEASE_DOF_LABELS, SAPModelData, patterns_from_case

__all__ = [
    "format_review_markdown",
    "format_review_report",
    "main",
    "print_review_report",
    "review_model",
    "review_s2k_file",
]


def _nonstructural_areas(md: SAPModelData) -> list[dict[str, Any]]:
    """List null (``"NONE"``) and opening (void) areas — non-structural patches.

    These areas carry no shell stiffness and are excluded from the domain, but
    they are not holes: a null patch's uniform load is meant to transfer to an
    enclosing slab, and its boundary is a meshing constraint.  Surfacing them
    here lets a reviewer confirm each one has somewhere to hand its load to.

    Args:
        md: Parsed model data.

    Returns:
        List of ``{area_id, kind, section, nodes, n_uniform_loads}`` dicts,
        sorted by area id.
    """
    rows: list[dict[str, Any]] = []
    for aid, area in md.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        kind = (
            "opening"
            if getattr(area, "opening", False)
            else ("null" if getattr(area, "null", False) else None)
        )
        if kind is None:
            continue
        n_loads = sum(1 for ld in md.area_uniform_loads if getattr(ld, "area_id", "") == aid)
        rows.append(
            {
                "area_id": aid,
                "kind": kind,
                "section": md.area_assignments.get(aid, ""),
                "nodes": list(area.node_ids),
                "n_uniform_loads": n_loads,
            }
        )
    rows.sort(key=lambda r: _natural_key(r["area_id"]))
    return rows


def _plane_location(u: float, v: float) -> str:
    """Classify a parametric quad position as ``interior`` / ``edge`` / ``corner``."""
    eps = 1e-6
    on_u = u <= eps or u >= 1.0 - eps
    on_v = v <= eps or v >= 1.0 - eps
    if on_u and on_v:
        return "corner"
    if on_u or on_v:
        return "edge"
    return "interior"


def _triangle_uv_location(pos, tri):
    """Barycentric ``(u, v, location)`` of *pos* on a 3-corner triangle.

    Maps the barycentric weights ``(w0, w1, w2)`` of ``tri[0..2]`` onto
    ``(u, v) = (w1, w2)`` (so ``tri[0]`` is the ``(0, 0)`` origin, mirroring
    the quad convention) and classifies the point as ``interior`` / ``edge`` /
    ``corner`` from the number of near-zero weights.  Returns ``None`` when the
    point projects outside the triangle or lies off the triangle's plane — the
    barycentric weights alone ignore the out-of-plane component, so an
    off-plane point must be rejected explicitly (mirroring the residual check
    the quad branch does).
    """
    import numpy as np

    a, b, c = tri
    v0 = b - a
    v1 = c - a
    v2 = pos - a
    nrm = np.cross(v0, v1)
    n_len = float(np.linalg.norm(nrm))
    if n_len > 1e-30:
        dist = abs(float(np.dot(nrm, v2))) / n_len
        scale = max(float(np.linalg.norm(v0)), float(np.linalg.norm(v1)), 1e-12)
        if dist > max(1e-8, 0.01 * scale):
            return None
    d00 = float(np.dot(v0, v0))
    d01 = float(np.dot(v0, v1))
    d11 = float(np.dot(v1, v1))
    d20 = float(np.dot(v2, v0))
    d21 = float(np.dot(v2, v1))
    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-30:
        return None
    w1 = (d11 * d20 - d01 * d21) / denom
    w2 = (d00 * d21 - d01 * d20) / denom
    w0 = 1.0 - w1 - w2
    eps = 1e-6
    if w0 < -eps or w1 < -eps or w2 < -eps:
        return None
    w0 = max(0.0, w0)
    w1 = max(0.0, w1)
    w2 = max(0.0, w2)
    n_zero = sum(1 for w in (w0, w1, w2) if w <= eps)
    if n_zero >= 2:
        location = "corner"
    elif n_zero == 1:
        location = "edge"
    else:
        location = "interior"
    return w1, w2, location


def _unconnected_plane_nodes(md: SAPModelData) -> list[dict[str, Any]]:
    """Find nodes lying in/on a structural shell but not connected to it.

    For each active, non-null, non-opening area, every model node that is
    **not** one of the area's own corner nodes is projected onto the area's
    surface — its offset mid-surface when the area carries joint offsets — via
    a bilinear-quad projection (see
    :func:`~fea_toolkit.model.geometry_mesh._point_uv_on_quad`) or, for a
    3-corner (triangular) area, a barycentric point-in-triangle test.  A node
    whose projection lands on the surface — interior, on an edge, or
    coincident with a corner — but whose id is absent from the area's node
    list and which is not tied to the shell through a supported constraint is
    a gap: any load or stiffness applied at that node does not reach the
    shell.  A node tied to a shell corner through a supported constraint that
    couples all three translations (a ``BODY`` tie — a Z-axis diaphragm leaves
    vertical displacement untied and does not qualify) is exempt — the rigid
    tie carries its load into the shell (cf. P58).

    This is *informational*, not blocking: a node deliberately placed in a
    shell's plane (e.g. a load-application point that a later mesh will tie in)
    is a legitimate finding for the reviewer to confirm, not necessarily an
    error.  Node coordinates are precomputed once into a uniform spatial grid
    and each area queries only the grid cells overlapping its offset surface's
    expanded bounding box, so the expensive plane + projection checks run only
    for near-surface candidates — except when that box spans more cells than
    there are nodes, in which case the query falls back to scanning every node
    (the per-node filters below keep the result identical).  The
    cheap plane pre-filter uses a
    scale-aware tolerance (a fraction of the area's corner-to-corner span plus
    the surface's own deviation from the reference plane for a warped quad), so
    it never rejects a node the projection would accept, regardless of the
    model's unit system.

    Args:
        md: Parsed model data.

    Returns:
        List of ``{area_id, section, node_id, u, v, location}`` dicts, sorted
        by area id then node id.
    """
    import numpy as np

    from .geometry_mesh import _point_uv_on_quad, area_offset_vectors

    # Precompute node coordinates once and index them in a uniform grid, so
    # each area's candidate scan queries only the cells overlapping its
    # expanded bounding box (falling back to a full-node scan when that box
    # outgrows the occupied cells, at the query below).
    node_coords = [(nid, np.array([nd.x, nd.y, nd.z], dtype=float)) for nid, nd in md.nodes.items()]

    # Cell size derives from the model extent so the grid adapts to the unit
    # system; a degenerate (single-point / extentless) model falls back to
    # unit cells.
    if node_coords:
        _all_pos = np.array([p for _nid, p in node_coords])
        _extent = _all_pos.max(axis=0) - _all_pos.min(axis=0)
        cell = float(np.max(_extent)) / 50.0
    else:
        cell = 1.0
    if cell <= 0.0:
        cell = 1.0
    node_grid: dict[tuple[int, int, int], list[tuple[str, np.ndarray]]] = defaultdict(list)
    for nid, pos in node_coords:
        node_grid[tuple(np.floor(pos / cell).astype(int))].append((nid, pos))

    # Nodes tied to a *corner of the current area* through a supported
    # constraint that couples all three translations (a BODY tie; a Z-axis
    # diaphragm leaves vertical displacement untied) are not "unconnected" —
    # the rigid tie carries their load into the shell, so flagging them would
    # be a false positive (P58).  A node tied through such a constraint to the
    # structure *elsewhere* (not at this area's corner) is still a gap on this
    # shell and must stay detectable.
    constraint_groups = _supported_constraint_groups(md)
    _constraints = getattr(md, "constraints", None) or {}
    group_ties: dict[str, bool] = {
        cname: _constraint_ties_translations(_constraints.get(cname)) for cname in constraint_groups
    }
    node_constraint_groups: dict[str, list[str]] = defaultdict(list)
    for cname, members in constraint_groups.items():
        for nid in members:
            node_constraint_groups[nid].append(cname)

    findings: list[dict[str, Any]] = []
    for aid, area in md.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        if getattr(area, "null", False) or getattr(area, "opening", False):
            continue
        corner_nodes = [md.nodes.get(nid) for nid in area.node_ids]
        if len(corner_nodes) < 3 or any(nd is None for nd in corner_nodes):
            continue
        corner_set = set(area.node_ids)
        pts = [np.array([nd.x, nd.y, nd.z], dtype=float) for nd in corner_nodes]
        # Project onto the *offset* mid-surface when the area carries joint
        # offsets — otherwise the "node in the shell's plane" test uses the
        # joint plane and misses the true reference surface.
        _offsets = area_offset_vectors(area, md.nodes)
        if len(_offsets) == len(pts):
            pts = [pts[k] + np.array(_offsets[k], dtype=float) for k in range(len(pts))]

        # Plane normal from the first two edges; a degenerate (collinear) area
        # has no well-defined plane and is skipped.
        v1 = pts[1] - pts[0]
        v2 = pts[-1] - pts[0]
        n_plane = np.cross(v1, v2)
        n_len = float(np.linalg.norm(n_plane))
        if n_len <= 1e-12:
            continue
        n_plane /= n_len
        plane_offset = float(np.dot(n_plane, pts[0]))

        # Scale-aware plane tolerance: 5% of the area's corner-to-corner span,
        # looser than the projection's own 1%-of-diagonal residual test.  A
        # warped (non-planar) quad's corners themselves deviate from the
        # reference plane, so fold that deviation into the bound — otherwise a
        # node on the warped surface near a far corner is rejected by the
        # single-corner plane.
        span = max(float(np.linalg.norm(pts[i] - pts[0])) for i in range(1, len(pts)))
        corner_dev = max(abs(float(np.dot(n_plane, p)) - plane_offset) for p in pts[1:])
        plane_tol = 0.05 * span + corner_dev

        # Broad phase: a node can only land on the surface when it lies inside
        # the offset surface's axis-aligned bounding box, expanded by the plane
        # tolerance.  Query the grid for the cells overlapping that box, so the
        # plane + projection checks run only for near-surface candidates.
        arr = np.array(pts)
        lo = arr.min(axis=0) - plane_tol
        hi = arr.max(axis=0) + plane_tol
        is_triangle = len(pts) == 3

        lo_cell = np.floor(lo / cell).astype(int)
        hi_cell = np.floor(hi / cell).astype(int)
        n_query_cells = int(
            (hi_cell[0] - lo_cell[0] + 1)
            * (hi_cell[1] - lo_cell[1] + 1)
            * (hi_cell[2] - lo_cell[2] + 1)
        )
        candidates: list[tuple[str, np.ndarray]] = []
        if n_query_cells > len(node_coords):
            # The query box spans more cells than there are nodes — walking that
            # many (mostly empty) cells costs more than scanning every node
            # directly.  Scan every node instead; the per-node bbox/plane filters
            # below keep the result identical.
            candidates = node_coords
        else:
            for cx in range(lo_cell[0], hi_cell[0] + 1):
                for cy in range(lo_cell[1], hi_cell[1] + 1):
                    for cz in range(lo_cell[2], hi_cell[2] + 1):
                        candidates.extend(node_grid.get((cx, cy, cz), ()))

        for nid, pos in candidates:
            if nid in corner_set:
                continue
            # Exempt only when a supported constraint group that ties the
            # node's translations (a BODY tie, not a Z-axis diaphragm) reaches
            # a corner of *this* area — a node tied to the structure elsewhere
            # is still unconnected to this shell.
            if any(
                member in corner_set
                for cname in node_constraint_groups.get(nid, ())
                if group_ties.get(cname)
                for member in constraint_groups.get(cname, ())
            ):
                continue
            if (
                pos[0] < lo[0]
                or pos[0] > hi[0]
                or pos[1] < lo[1]
                or pos[1] > hi[1]
                or pos[2] < lo[2]
                or pos[2] > hi[2]
            ):
                continue
            if abs(float(np.dot(n_plane, pos)) - plane_offset) > plane_tol:
                continue
            if is_triangle:
                hit = _triangle_uv_location(pos, pts)
                if hit is None:
                    continue
                u, v, location = hit
            else:
                uv = _point_uv_on_quad(pos, pts)
                if uv is None:
                    continue
                u, v = uv
                location = _plane_location(u, v)
            findings.append(
                {
                    "area_id": aid,
                    "section": md.area_assignments.get(aid, ""),
                    "node_id": nid,
                    "u": round(float(u), 4),
                    "v": round(float(v), 4),
                    "location": location,
                }
            )

    findings.sort(key=lambda f: (_natural_key(f["area_id"]), _natural_key(f["node_id"])))
    return findings


# ═══════════════════════════════════════════════════════════════════
# Inventory / breakdown
# ═══════════════════════════════════════════════════════════════════


def _count_by(values) -> dict[str, int]:
    """Count a stream of hashable values into a frequency-sorted dict."""
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[str(value)] += 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _inventory(md: SAPModelData) -> dict[str, int]:
    """Return a flat count of every model object category."""
    return {
        "nodes": len(md.nodes),
        "restraints": len(md.restraints),
        "frame_elements": len(md.frame_elements),
        "area_elements": len(md.area_elements),
        "materials": len(md.materials),
        "sections": len(md.sections),
        "frame_section_assignments": len(md.frame_assignments),
        "area_section_assignments": len(md.area_assignments),
        "frame_releases": len(md.frame_releases),
        "groups": len(md.groups),
        "constraints": len(md.constraints),
        "constraint_assignments": len(md.constraint_assignments),
        "load_cases": len(md.load_cases),
        "load_patterns": len(md.load_patterns),
        "joint_loads": len(md.joint_loads),
        "frame_distributed_loads": len(md.frame_dist_loads),
        "frame_point_loads": len(md.frame_point_loads),
        "frame_gravity_loads": len(md.frame_gravity_loads),
        "area_uniform_loads": len(md.area_uniform_loads),
        "area_gravity_loads": len(md.area_gravity_loads),
        "mass_sources": len(md.mass_sources),
        "frame_auto_mesh": len(md.frame_auto_mesh),
        "frame_end_offsets": len(md.frame_end_offsets),
    }


def _fmt_vec(*vals: float) -> str:
    """Format a force/moment vector compactly (trailing zeros dropped)."""
    return "(" + ", ".join(f"{v:g}" for v in vals) + ")"


def _joint_load_totals(md: SAPModelData) -> dict[str, dict[str, dict]]:
    """Group joint loads by (node, pattern) and sum their six components.

    SAP2000 can split one applied joint load into several ``JOINT LOADS -
    FORCE`` rows (an edited load leaves the old and new entries side by side).
    Grouping by (node, pattern) and summing surfaces the *effective* nodal
    load, and ``n_rows`` flags the duplicates that were merged.

    Returns:
        ``{node_id: {pattern: {"fx", "fy", "fz", "mx", "my", "mz", "n_rows"}}}``.
    """
    totals: dict[str, dict[str, dict]] = {}
    for jl in md.joint_loads:
        entry = totals.setdefault(jl.node_id, {}).setdefault(
            jl.pattern,
            {"fx": 0.0, "fy": 0.0, "fz": 0.0, "mx": 0.0, "my": 0.0, "mz": 0.0, "n_rows": 0},
        )
        entry["fx"] += jl.fx
        entry["fy"] += jl.fy
        entry["fz"] += jl.fz
        entry["mx"] += jl.mx
        entry["my"] += jl.my
        entry["mz"] += jl.mz
        entry["n_rows"] += 1
    return totals


def _breakdown(md: SAPModelData) -> dict[str, dict[str, int]]:
    """Return per-type breakdowns for restraints, materials and loads."""
    return {
        "restraint_dof_patterns": _count_by(
            "".join(str(d) for d in r.dofs) for r in md.restraints.values()
        ),
        "material_types": _count_by(m.type for m in md.materials.values()),
        "section_types": _count_by(type(s).__name__ for s in md.sections.values()),
        "load_case_types": _count_by(lc.case_type for lc in md.load_cases.values()),
        "load_pattern_types": _count_by(lp.pattern_type for lp in md.load_patterns.values()),
    }


def _bounds(md: SAPModelData) -> Optional[dict[str, float]]:
    """Return the model bounding box, or ``None`` for an empty model."""
    if not md.nodes:
        return None
    xs = [n.x for n in md.nodes.values()]
    ys = [n.y for n in md.nodes.values()]
    zs = [n.z for n in md.nodes.values()]
    return {
        "x_min": min(xs),
        "x_max": max(xs),
        "x_span": max(xs) - min(xs),
        "y_min": min(ys),
        "y_max": max(ys),
        "y_span": max(ys) - min(ys),
        "z_min": min(zs),
        "z_max": max(zs),
        "z_span": max(zs) - min(zs),
    }


def _natural_key(value: str):
    """Sort key that orders numeric-looking IDs naturally (``"2"`` < ``"10"``)."""
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in str(value).split("-"))


def _release_summary(md: SAPModelData) -> dict[str, Any]:
    """Summarise frame end releases parsed from the FRAME RELEASE table(s)."""
    by_dof: dict[str, int] = dict.fromkeys(FRAME_RELEASE_DOF_LABELS, 0)
    rows: list[dict[str, Any]] = []
    for frame_id, release in md.frame_releases.items():
        end_i = release.released_labels("I")
        end_j = release.released_labels("J")
        for label in set(end_i) | set(end_j):
            by_dof[label] += 1
        rows.append({"frame_id": frame_id, "end_i": end_i, "end_j": end_j})
    rows.sort(key=lambda r: _natural_key(r["frame_id"]))
    return {"n_frames_with_releases": len(rows), "by_dof": by_dof, "releases": rows}


def _constraint_support_label(ctype: str, count: int, supported: dict[str, int]) -> str:
    """Return the toolkit-support status label for a constraint-type row.

    Args:
        ctype: Constraint type (already upper-cased).
        count: Total number of definitions of that type.
        supported: ``{type: supported_count}`` from
            :func:`_constraint_summary`.

    Returns:
        ``"Supported by toolkit"`` when every definition of the type is
        supported, ``"No"`` when none is, and ``"Partial"`` when only some
        are (e.g. a mix of Z-axis and X-axis ``DIAPHRAGM`` groups).
    """
    n = supported.get(ctype, 0)
    if n == count:
        return "Supported by toolkit"
    if n == 0:
        return "No"
    return "Partial"


def _constraint_summary(md: SAPModelData) -> dict[str, Any]:
    """Summarise joint constraint definitions and their OpenSees support.

    ``CONSTRAINT DEFINITIONS - <TYPE>`` groups are parsed into
    ``md.constraints``.  Only two types are converted to OpenSees
    constraints: Z-axis ``DIAPHRAGM`` groups (``ops.rigidDiaphragm``) and
    global-coordinate ``BODY`` groups (``ops.rigidLink('beam')`` /
    ``ops.equalDOF`` MPCs).  Every other type — ``EQUAL``, ``WELD``,
    ``BEAM``, ``ROD``, ``PLATE``, ``LOCAL`` — is parsed but **not applied**,
    so the analysis silently omits that stiffness.  A missing rigid-body
    constraint in particular makes the model softer than SAP2000 (most
    visibly in torsion), so the review surfaces it rather than letting it pass
    unnoticed.

    Support is classified **per definition** (see
    :func:`~fea_toolkit.model.checks._constraint_is_supported`), so an X- or
    Y-axis ``DIAPHRAGM`` — or a non-global ``BODY`` definition — is reported
    as unsupported even when other definitions of the same type in the model
    are supported.

    Args:
        md: Parsed model data.

    Returns:
        ``{"by_type": {type: total}, "supported": {type: supported_count},
        "unsupported": [{name, type, n_joints}, ...], "n_supported": int}``.
    """
    assignments = getattr(md, "constraint_assignments", {}) or {}
    joint_counts: dict[str, int] = defaultdict(int)
    for _jid, cname in assignments.items():
        joint_counts[cname] += 1

    by_type: dict[str, int] = defaultdict(int)
    supported: dict[str, int] = defaultdict(int)
    unsupported: list[dict[str, Any]] = []
    for name, con in md.constraints.items():
        ctype = str(getattr(con, "constraint_type", "") or "").upper() or "UNKNOWN"
        by_type[ctype] += 1
        if _constraint_is_supported(con):
            supported[ctype] += 1
        else:
            unsupported.append({"name": name, "type": ctype, "n_joints": joint_counts.get(name, 0)})
    unsupported.sort(key=lambda row: _natural_key(row["name"]))
    return {
        "by_type": dict(by_type),
        "supported": dict(supported),
        "unsupported": unsupported,
        "n_supported": sum(supported.values()),
    }


# ═══════════════════════════════════════════════════════════════════
# Integrity checks
# ═══════════════════════════════════════════════════════════════════


def _integrity(md: SAPModelData, tol: float) -> dict[str, Any]:
    """Run data-integrity checks on the parsed model.

    Args:
        md: Parsed model data.
        tol: Length tolerance for degenerate-element detection.

    Returns:
        Dict of issue lists plus a ``counts`` summary mapping each issue
        category to the number of offenders found.
    """
    # ── Elements referencing missing nodes ──
    missing_node_refs = []
    for eid, elem in md.frame_elements.items():
        missing = [n for n in (elem.node_i, elem.node_j) if n not in md.nodes]
        if missing:
            missing_node_refs.append({"element": eid, "kind": "Frame", "missing_nodes": missing})
    for aid, area in md.area_elements.items():
        missing = [n for n in area.node_ids if n not in md.nodes]
        if missing:
            missing_node_refs.append({"element": aid, "kind": "Area", "missing_nodes": missing})

    # ── Unassigned (active) elements ──
    unassigned_frames = [
        eid
        for eid, elem in md.frame_elements.items()
        if not getattr(elem, "inactive", False) and eid not in md.frame_assignments
    ]
    unassigned_areas = [
        aid
        for aid, area in md.area_elements.items()
        if not getattr(area, "inactive", False) and aid not in md.area_assignments
    ]

    # ── Active elements assigned to undefined sections ──
    # Every assignment value must resolve to a section defined in
    # ``md.sections``; a dangling reference would abort section creation
    # (or silently drop the element) downstream, so it is blocking.
    undefined_section_refs = []
    for eid, elem in md.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        sec_name = md.frame_assignments.get(eid)
        if sec_name is not None and sec_name not in md.sections:
            undefined_section_refs.append({"element": eid, "kind": "Frame", "section": sec_name})
    for aid, area in md.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        sec_name = md.area_assignments.get(aid)
        if sec_name is not None and sec_name not in md.sections:
            undefined_section_refs.append({"element": aid, "kind": "Area", "section": sec_name})

    # ── Sections referencing missing materials ──
    missing_material_refs = [
        {"section": name, "material": sec.material}
        for name, sec in md.sections.items()
        if sec.material and sec.material not in md.materials
    ]

    # ── Degenerate (zero / near-zero length) frames ──
    zero_length_elements = []
    for eid, elem in md.frame_elements.items():
        ni, nj = md.nodes.get(elem.node_i), md.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if length <= tol:
            zero_length_elements.append({"element": eid, "length": length})

    # ── Duplicate / overlapping frames (same unordered node pair) ──
    pair_map: dict[frozenset, list[str]] = defaultdict(list)
    for eid, elem in md.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        pair_map[frozenset((elem.node_i, elem.node_j))].append(eid)
    duplicate_elements = [
        {"nodes": sorted(pair), "elements": elems}
        for pair, elems in pair_map.items()
        if len(elems) > 1
    ]

    # ── Unreferenced assets ──
    used_sections = set(md.frame_assignments.values()) | set(md.area_assignments.values())
    unreferenced_sections = [name for name in md.sections if name not in used_sections]
    used_materials = {sec.material for sec in md.sections.values() if sec.material}
    unreferenced_materials = [name for name in md.materials if name not in used_materials]

    # ── Loads pointing at missing targets / undefined patterns ──
    dangling = {"joints": [], "frames": [], "areas": []}
    used_patterns: set[str] = set()
    for jl in md.joint_loads:
        used_patterns.add(jl.pattern)
        if jl.node_id not in md.nodes:
            dangling["joints"].append(jl.node_id)
    for dl in md.frame_dist_loads:
        used_patterns.add(dl.pattern)
        if dl.frame_id not in md.frame_elements:
            dangling["frames"].append(dl.frame_id)
    for gl in md.frame_gravity_loads:
        used_patterns.add(gl.pattern)
        if gl.frame_id not in md.frame_elements:
            dangling["frames"].append(gl.frame_id)
    for al in md.area_uniform_loads:
        used_patterns.add(al.pattern)
        if al.area_id not in md.area_elements:
            dangling["areas"].append(al.area_id)
    for agl in md.area_gravity_loads:
        used_patterns.add(agl.pattern)
        if agl.area_id not in md.area_elements:
            dangling["areas"].append(agl.area_id)

    # ── Loads at nodes not referenced by any active element ──
    # A joint load at a node no frame, area, link, spring or (structure-tied)
    # constraint references cannot reach the structure — the load is
    # effectively dropped (and the node is an orphan, cf.
    # ``remove_floating_nodes``).  A supported ``BODY`` / Z-axis ``DIAPHRAGM``
    # member is exempt only when its constraint group reaches a structural
    # (frame/area) node or a support — directly, or transitively through links
    # / other constraints — the rigid constraint then carries the load into the
    # structure (the Dolphin mooring-dolphin's bollard / deck points are
    # connected exactly this way, through a rigid body).  Flag the rest so the
    # reviewer can confirm the tie that is meant to carry the load point.
    connected_nodes: set[str] = set()
    for elem in md.frame_elements.values():
        if not getattr(elem, "inactive", False):
            connected_nodes.add(elem.node_i)
            connected_nodes.add(elem.node_j)
    for area in md.area_elements.values():
        if getattr(area, "inactive", False):
            continue
        # Null ("NONE") and opening (void) areas carry no shell stiffness, so
        # their corner nodes do not count as structural connections — matching
        # the exclusions in ``connected_components``.
        if getattr(area, "null", False) or getattr(area, "opening", False):
            continue
        connected_nodes.update(area.node_ids)
    connected_nodes.update(_constraint_nodes_connected(md))
    for link in getattr(md, "link_connectivity", None) or []:
        connected_nodes.add(getattr(link, "node_i", ""))
        connected_nodes.add(getattr(link, "node_j", ""))
    for spring in getattr(md, "joint_springs", None) or []:
        connected_nodes.add(getattr(spring, "node_id", ""))
    floating_load_nodes = [
        {"node": jl.node_id, "pattern": jl.pattern, "fz": jl.fz}
        for jl in md.joint_loads
        if jl.node_id in md.nodes and jl.node_id not in connected_nodes
    ]

    referenced_in_cases: set[str] = set()
    for lc in md.load_cases.values():
        referenced_in_cases |= set(patterns_from_case(lc).keys())
    active_patterns = used_patterns | referenced_in_cases
    unknown_patterns = sorted(p for p in active_patterns if p not in md.load_patterns)
    unreferenced_patterns = [name for name in md.load_patterns if name not in active_patterns]

    result: dict[str, Any] = {
        "missing_node_refs": missing_node_refs,
        "unassigned_frames": unassigned_frames,
        "unassigned_areas": unassigned_areas,
        "undefined_section_refs": undefined_section_refs,
        "missing_material_refs": missing_material_refs,
        "zero_length_elements": zero_length_elements,
        "duplicate_elements": duplicate_elements,
        "unreferenced_sections": unreferenced_sections,
        "unreferenced_materials": unreferenced_materials,
        "unreferenced_patterns": unreferenced_patterns,
        "dangling_loads": dangling,
        "floating_load_nodes": floating_load_nodes,
        "unknown_patterns": unknown_patterns,
    }
    result["counts"] = {
        key: len(value) if isinstance(value, list) else sum(len(v) for v in value.values())
        for key, value in result.items()
    }
    return result


# ═══════════════════════════════════════════════════════════════════
# Engineering observations
# ═══════════════════════════════════════════════════════════════════


def _observations(md: SAPModelData) -> dict[str, Any]:
    """Derive engineering-review observations from the model data.

    These are not pass/fail checks — they surface modelling choices a
    reviewer should consciously confirm (support fixity, insertion
    points, mass source and auto-mesh usage).
    """
    restraint_patterns: dict[tuple, int] = defaultdict(int)
    for restraint in md.restraints.values():
        restraint_patterns[tuple(restraint.dofs)] += 1

    translation_only = bool(restraint_patterns) and all(
        pattern[:3] == (1, 1, 1) and pattern[3:] == (0, 0, 0) for pattern in restraint_patterns
    )
    fully_fixed = bool(restraint_patterns) and all(all(pattern) for pattern in restraint_patterns)

    non_default_cardinal = [
        {"element": eid, "cardinal_point": elem.cardinal_point}
        for eid, elem in md.frame_elements.items()
        if elem.cardinal_point != 10
    ]

    def _mass_source_entry(name, ms) -> dict[str, Any]:
        return {
            "name": name,
            "is_default": ms.is_default,
            "from_elements": ms.elements,
            "from_masses": ms.masses,
            "from_loads": ms.loads,
            "n_patterns": len(ms.load_pattern),
            "load_patterns": dict(ms.load_pattern),
        }

    # Prefer the entry flagged as the model default — a model may list
    # several sources in arbitrary dictionary order, so stopping at the
    # first item can surface a non-default source.  When no source is
    # flagged default, fall back to the first entry (reported with
    # ``is_default=False``) so a source is still surfaced.
    mass_source = None
    for name, ms in md.mass_sources.items():
        if ms.is_default:
            mass_source = _mass_source_entry(name, ms)
            break
    if mass_source is None and md.mass_sources:
        name, ms = next(iter(md.mass_sources.items()))
        mass_source = _mass_source_entry(name, ms)

    return {
        "restraint_patterns": {
            "".join(str(d) for d in pattern): count
            for pattern, count in sorted(restraint_patterns.items(), key=lambda kv: -kv[1])
        },
        "all_translation_only": translation_only,
        "all_fully_fixed": fully_fixed,
        "non_default_cardinal_points": non_default_cardinal,
        "auto_mesh_assigned": len(md.frame_auto_mesh),
        "mass_source": mass_source,
    }


# ═══════════════════════════════════════════════════════════════════
# Optional solver-free checks (self-weight / brace buckling)
# ═══════════════════════════════════════════════════════════════════


def _self_weight(md: SAPModelData) -> dict[str, Any]:
    """Compute the model's analytical self-weight (solver-free).

    Delegates to
    :func:`~fea_toolkit.model.checks.check_self_weight_consistency`, which
    derives the expected weight from element geometry and material unit
    weights and returns it broken down by section **and** by material.

    Confirming the *applied* load against the support reactions is the
    analysis phase's job (the ``load_verification`` block of the OpenSees
    pass), so the ``applied`` / ``discrepancy`` / ``passed`` keys are left
    as ``None`` here rather than reporting a misleading zero-applied
    comparison.

    Args:
        md: Parsed model data.

    Returns:
        Dict with ``expected``, ``by_section``, ``by_material``,
        ``applied``, ``discrepancy`` and ``passed``.
    """
    sw = check_self_weight_consistency(md, verbose=False)
    return {
        "expected": sw["expected"],
        "by_section": sw["by_section"],
        "by_material": sw.get("by_material", {}),
        "applied": None,
        "discrepancy": None,
        "passed": None,
    }


def _brace_buckling(md: SAPModelData, k_factor: float = 1.0) -> dict[str, Any]:
    """Run the Euler brace-buckling check when the model has braces.

    Braces are auto-detected by section shape (Pipe / Angle / Double
    Angle / Tee / Channel) through
    :meth:`~fea_toolkit.model.selection.Selection.from_brace_sections`.
    When the model contains no brace sections the check is skipped and
    ``detected`` is ``False`` — no Euler capacity is fabricated for
    non-brace members.

    Args:
        md: Parsed model data.
        k_factor: Effective length factor ``K`` (default 1.0 —
            pinned-pinned).

    Returns:
        Dict with ``detected`` (bool), ``k_factor`` (float) and
        ``members`` (``{elem_id: {P_cr, P_demand, ratio, slenderness,
        length, section, A, I22}}`` — empty when no braces are present).
    """
    from .selection import Selection

    brace_ids = set(Selection.from_brace_sections(md).get_frame_ids(md))
    if not brace_ids:
        return {"detected": False, "k_factor": k_factor, "members": {}}
    members = check_brace_buckling(md, brace_ids=brace_ids, K=k_factor, print_results=False)
    if not members:
        return {"detected": False, "k_factor": k_factor, "members": {}}
    return {"detected": True, "k_factor": k_factor, "members": members}


# ═══════════════════════════════════════════════════════════════════
# Optional OpenSees analysis phase
# ═══════════════════════════════════════════════════════════════════


def _run_analysis(md: SAPModelData, config: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Run the optional OpenSees modal + linear-static phase.

    Thin adapter delegating to
    :func:`~fea_toolkit.opensees.analysis_builder.run_review_analysis`,
    which owns the OpenSees domain construction and analysis execution.
    The import is lazy so this module stays importable without an OpenSees
    runtime.

    Args:
        md: Parsed model data.
        config: Optional builder config dict.

    Returns:
        Dict with ``ok``, ``periods``, ``mass_participation``, ``static``
        and ``error`` keys.
    """
    try:
        from ..opensees.analysis_builder import run_review_analysis
    except Exception as exc:  # pragma: no cover - optional environment
        return {
            "ok": False,
            "periods": [],
            "mass_participation": [],
            "static": None,
            "error": f"OpenSees not available: {exc}",
        }
    return run_review_analysis(md, config)


def _write_geometry_npz(md: SAPModelData, path: Any) -> tuple[Optional[str], Optional[str]]:
    """Write a geometry-only archive (no OpenSees required).

    Used when ``export_npz`` is requested **without** the analysis phase.
    The canonical
    :func:`~fea_toolkit.io.unified_writer.write_results` writer is imported
    lazily so the review module stays importable without the I/O stack
    loaded.  Using the unified writer (rather than the legacy
    ``write_results_npz``) keeps every archive the review produces —
    geometry-only or geometry + results — on the same canonical schema.

    Args:
        md: Parsed model data.
        path: Output ``.npz`` file path.

    Returns:
        ``(npz_path, error)`` — the resolved path (or ``None``) and an
        ``"ExcType: message"`` string (or ``None``).  Failures are captured
        rather than raised so a review never aborts on an export error.
    """
    try:
        from ..io.unified_writer import write_results

        return write_results(str(path), model=md, fmt="npz"), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _npz_contents(path: Any) -> Optional[dict[str, Any]]:
    """Summarise a written NPZ archive (geometry + analysis results).

    Thin, failure-tolerant wrapper over
    :func:`~fea_toolkit.io.npz_reader.describe_results_npz`, imported
    lazily so the solver-free review stays import-light.

    Args:
        path: Path to the written ``.npz`` archive.

    Returns:
        The archive summary dict, or ``None`` when it cannot be read.
    """
    try:
        from ..io.npz_reader import describe_results_npz

        return describe_results_npz(str(path))
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════
# Public review API
# ═══════════════════════════════════════════════════════════════════

_BLOCKING_INTEGRITY = (
    "missing_node_refs",
    "unassigned_frames",
    "unassigned_areas",
    "undefined_section_refs",
    "missing_material_refs",
    "zero_length_elements",
    "unknown_patterns",
    "dangling_loads",
)


def _table_coverage_dict(raw_tables: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Triage parsed tables into handled / known-gap / ignored / unhandled.

    Args:
        raw_tables: The parser's ``raw_tables`` mapping, or ``None`` when the
            caller has no access to it (e.g. a hand-built ``SAPModelData``).

    Returns:
        The coverage summary dict (see
        :meth:`fea_toolkit.io.table_registry.TableCoverage.to_dict`), or
        ``None`` when ``raw_tables`` is ``None``.
    """
    if raw_tables is None:
        return None
    from ..io.table_registry import table_coverage

    return table_coverage(raw_tables).to_dict()


def _is_clean(result: dict[str, Any]) -> bool:
    """Return True when the review found no blocking issues."""
    conn = result["connectivity"]
    if conn["orphan_nodes"] or conn["duplicate_coords"] or conn["floating_components"]:
        return False
    counts = result["integrity"]["counts"]
    if any(counts.get(key) for key in _BLOCKING_INTEGRITY):
        return False
    analysis = result.get("analysis")
    return analysis is None or bool(analysis.get("ok"))


def review_model(
    md: SAPModelData,
    *,
    file: Optional[Any] = None,
    raw_tables: Optional[dict[str, Any]] = None,
    tol: float = 1e-6,
    include_analysis: bool = False,
    analysis_config: Optional[dict[str, Any]] = None,
    self_weight: bool = False,
    brace_buckling: bool = False,
    brace_k: float = 1.0,
    export_npz: Optional[Any] = None,
) -> dict[str, Any]:
    """Run the full model review on parsed SAP2000 data.

    Args:
        md: Parsed model data (:class:`SAPModelData`).
        file: Optional source path recorded in the result.
        raw_tables: Optional parser ``raw_tables`` mapping.  When given, the
            result gains a ``table_coverage`` section that triages every table
            in the file into handled / known-gap / ignored / unhandled (see
            :mod:`fea_toolkit.io.table_registry`).  ``None`` (the default)
            leaves the section as ``None``.
        tol: Coordinate / length tolerance for duplicate-coordinate and
            degenerate-element detection.
        include_analysis: When True, run the optional OpenSees
            modal + linear-static phase (requires openseespy; slow).
        analysis_config: Optional builder config for the analysis phase.
            Additional keys ``load_verify`` and ``wind_check`` (bool)
            enable the applied-vs-reaction equilibrium table and the
            wind-load sanity check respectively; ``response_spectrum``
            (bool) runs the GB 50011 response-spectrum pass, configured by
            the nested ``spectrum`` dict (``level``, ``intensity``,
            ``site_class``, ``acceleration``, ``damping``, ``n_modes`` and
            ``directions``).
        self_weight: When True, add the solver-free analytical
            self-weight block (element weight by section) under
            ``result["self_weight"]``.
        brace_buckling: When True, run the Euler brace-buckling check
            under ``result["brace_buckling"]``.  The check is skipped
            (``detected=False``) when the model has no brace sections.
        brace_k: Effective length factor ``K`` for the brace-buckling
            check (default 1.0).
        export_npz: Optional output ``.npz`` path.  When given, a unified
            NPZ archive (geometry, per :func:`~fea_toolkit.io.npz_writer.
            write_results_npz`) is written under ``result["npz"]``.
            With ``include_analysis=True`` the archive also carries the
            meshed geometry plus the modal and static results; without it
            only the raw model geometry is written.

    Returns:
        A nested dict with keys ``file``, ``units``, ``inventory``,
        ``joint_load_totals``, ``breakdown``, ``bounds``, ``connectivity``,
        ``releases``, ``integrity``, ``observations``, ``self_weight``,
        ``brace_buckling``, ``analysis``, ``npz``, ``npz_error``,
        ``npz_contents`` and ``ok``.
    """
    if not math.isfinite(tol) or tol < 0:
        raise ValueError(f"tol must be a finite, non-negative number, got {tol!r}")
    connectivity_report = check_model_connectivity(md, tol=tol)
    components = connectivity_report["components"]
    floating = connectivity_report["floating_components"]
    structural = connectivity_report["structural_components"]
    nonstructural_areas = _nonstructural_areas(md)
    unconnected = _unconnected_plane_nodes(md)

    result: dict[str, Any] = {
        "file": str(file) if file is not None else None,
        "table_coverage": _table_coverage_dict(raw_tables),
        "units": dict(md.units),
        "inventory": _inventory(md),
        "joint_load_totals": _joint_load_totals(md),
        "breakdown": _breakdown(md),
        "bounds": _bounds(md),
        "connectivity": {
            "orphan_nodes": connectivity_report["orphan_nodes"],
            "duplicate_coords": connectivity_report["duplicate_coords"],
            "shell_only_base_nodes": connectivity_report["shell_only_base_nodes"],
            "zero_area_sections": connectivity_report["zero_area_sections"],
            "n_components": len(components),
            "components": components,
            "floating_components": floating,
            "n_structural_components": len(structural),
            "structural_components": structural,
            "nonstructural_areas": nonstructural_areas,
            "unconnected_plane_nodes": unconnected,
        },
        "releases": _release_summary(md),
        "constraints": _constraint_summary(md),
        "integrity": _integrity(md, tol),
        "observations": _observations(md),
        "self_weight": _self_weight(md) if self_weight else None,
        "brace_buckling": _brace_buckling(md, brace_k) if brace_buckling else None,
        "analysis": None,
        "npz": None,
        "npz_error": None,
        "npz_contents": None,
    }

    if include_analysis:
        analysis_cfg = dict(analysis_config or {})
        if export_npz and not analysis_cfg.get("export_npz"):
            analysis_cfg["export_npz"] = str(export_npz)
        result["analysis"] = _run_analysis(md, analysis_cfg or None)
        # Surface the export result at the top level for both paths.
        result["npz"] = result["analysis"].get("npz")
        result["npz_error"] = result["analysis"].get("npz_error")
        # When an export was requested but the analysis produced no archive
        # (e.g. it failed before the export step), fall back to a
        # geometry-only write so the requested path is still honoured.
        if export_npz and not result["npz"]:
            result["npz"], result["npz_error"] = _write_geometry_npz(md, export_npz)
    elif export_npz:
        # Geometry-only export — no OpenSees domain required.
        result["npz"], result["npz_error"] = _write_geometry_npz(md, export_npz)

    if result["npz"]:
        # Manifest of what the archive holds (geometry + analysis results).
        result["npz_contents"] = _npz_contents(result["npz"])

    result["ok"] = _is_clean(result)
    return result


def review_s2k_file(
    path: Any,
    *,
    tol: float = 1e-6,
    include_analysis: bool = False,
    analysis_config: Optional[dict[str, Any]] = None,
    self_weight: bool = False,
    brace_buckling: bool = False,
    brace_k: float = 1.0,
    export_npz: Optional[Any] = None,
) -> dict[str, Any]:
    """Parse a ``.s2k`` / ``.e2k`` file and run the full review on it.

    Args:
        path: Path to the ``.s2k`` / ``.$2k`` or ETABS ``.e2k`` / ``.$et``
            text export.
        tol: Forwarded to :func:`review_model`.
        include_analysis: Forwarded to :func:`review_model`.
        analysis_config: Forwarded to :func:`review_model`.
        self_weight: Forwarded to :func:`review_model`.
        brace_buckling: Forwarded to :func:`review_model`.
        brace_k: Forwarded to :func:`review_model`.
        export_npz: Forwarded to :func:`review_model`.

    Returns:
        The review result dict (see :func:`review_model`).
    """
    source = Path(path)
    if source.suffix.lower() in (".e2k", ".$et"):
        from ..io.e2k_parser import ETABSParser

        parser = ETABSParser(source)
        parser.parse()
        raw_tables: Optional[dict[str, Any]] = None
    else:
        from ..io.s2k_parser import SAP2000Parser

        parser = SAP2000Parser(source)
        parser.parse()
        raw_tables = parser.raw_tables
    md = parser.get_model_data()
    return review_model(
        md,
        file=source,
        raw_tables=raw_tables,
        tol=tol,
        include_analysis=include_analysis,
        analysis_config=analysis_config,
        self_weight=self_weight,
        brace_buckling=brace_buckling,
        brace_k=brace_k,
        export_npz=export_npz,
    )


# ═══════════════════════════════════════════════════════════════════
# Reporting
# ═══════════════════════════════════════════════════════════════════


def _display_modes(
    analysis: dict[str, Any],
    max_modes: int = 0,
    min_participation: float = 0.0,
) -> tuple[list[dict[str, Any]], int]:
    """Select the modal rows a report should display.

    Args:
        analysis: The ``analysis`` sub-dict of a review result.
        max_modes: Cap on the number of rows displayed; ``0`` (or ``None``)
            shows every mode.
        min_participation: Drop modes whose largest translational mass
            participation (the max of ``MX`` / ``MY`` / ``MZ``, in percent)
            falls below this value.  ``0.0`` keeps every mode.

    Returns:
        ``(rows, hidden)`` — the rows to display, in mode order, and the
        number of rows suppressed by the two filters combined.
    """
    rows = list(analysis.get("mass_participation") or [])
    total = len(rows)
    if min_participation and min_participation > 0.0:
        rows = [
            row
            for row in rows
            if max(
                abs(float(row.get("mx", 0.0))),
                abs(float(row.get("my", 0.0))),
                abs(float(row.get("mz", 0.0))),
            )
            >= min_participation
        ]
    if max_modes and max_modes > 0:
        rows = rows[:max_modes]
    return rows, total - len(rows)


def _format_table(rows: list[dict[str, Any]], tablefmt: str = "grid") -> str:
    """Render a list of row dicts as a table string.

    Uses :mod:`tabulate` — an *optional* dependency (``pip install -e
    ".[report]"``) — when it is importable, so the plain-text report gains
    bordered/gridded tables without making the solver-free review depend on
    a third-party library.  When ``tabulate`` is absent the function falls
    back to a dependency-free fixed-width layout (or, for Markdown formats,
    a native pipe table), keeping the review importable everywhere.

    Values are rendered verbatim, so callers should pre-format numbers
    (e.g. ``f"{value:.1f}"``) to control precision and unit suffixes.

    Args:
        rows: Row dicts.  The keys of the first row define the columns
            and their order.
        tablefmt: ``tabulate`` table format (default ``"grid"``).  The
            Markdown formats ``"github"`` / ``"pipe"`` / ``"markdown"``
            also select a pipe table in the dependency-free fallback.

    Returns:
        The rendered table, or an empty string when *rows* is empty.
    """
    if not rows:
        return ""
    cols = list(rows[0].keys())

    try:
        from tabulate import tabulate as _tabulate
    except ImportError:
        _tabulate = None
    if _tabulate is not None:
        # ``disable_numparse`` keeps caller-formatted values verbatim (e.g.
        # "0.1250" is not collapsed to 0.125) and left-aligns them, so the
        # rendered table matches the strings the formatters built.
        return _tabulate(rows, headers="keys", tablefmt=tablefmt, disable_numparse=True)

    # ── Dependency-free fallback ──────────────────────────────────
    if tablefmt in ("github", "pipe", "markdown"):
        header = "| " + " | ".join(str(c) for c in cols) + " |"
        separator = "|" + "|".join("---" for _ in cols) + "|"
        body = ["| " + " | ".join(str(row.get(c, "")) for c in cols) + " |" for row in rows]
        return "\n".join([header, separator, *body])

    widths = {c: len(str(c)) for c in cols}
    for row in rows:
        for c in cols:
            widths[c] = max(widths[c], len(str(row.get(c, ""))))
    lines = ["  ".join(str(c).ljust(widths[c]) for c in cols)]
    lines.append("  ".join("-" * widths[c] for c in cols))
    lines.extend("  ".join(str(row.get(c, "")).ljust(widths[c]) for c in cols) for row in rows)
    return "\n".join(lines)


def _apply_indent(text: str, prefix: str = "  ") -> str:
    """Indent every non-empty line of *text* by *prefix*."""
    return "\n".join((prefix + line) if line else line for line in text.splitlines())


def _limit_rows(rows: list[Any], limit: int = 0) -> tuple[list[Any], int]:
    """Apply an optional display cap, mirroring ``_display_modes``.

    Args:
        rows: Rows to display.
        limit: Maximum rows to keep; ``0`` (or ``None``) keeps every row.

    Returns:
        ``(shown, hidden)`` — the capped rows and the number suppressed.
    """
    if limit and limit > 0 and len(rows) > limit:
        return rows[:limit], len(rows) - limit
    return rows, 0


# (result key, column label) for the six mass-participation ratios.
_MODAL_RATIO_COLS = (
    ("mx", "Mx"),
    ("my", "My"),
    ("mz", "Mz"),
    ("rx", "Rx"),
    ("ry", "Ry"),
    ("rz", "Rz"),
)


def _modal_table_rows(
    rows: list[dict[str, Any]],
    totals: Optional[dict[str, float]] = None,
) -> list[dict[str, Any]]:
    """Build table rows for modal participation entries.

    Renders the rotational (Rx/Ry/Rz) as well as the translational
    (Mx/My/Mz) mass-participation ratios — the 6-DOF presentation used by
    the report pipeline's ``modal_table_enhanced()`` — and, when *totals*
    is supplied, appends a final ``SUM`` row.

    Args:
        rows: ``mass_participation`` entries from a review result.
        totals: Optional per-ratio sums (see :func:`_modal_totals`), added
            as a trailing ``SUM`` row.

    Returns:
        Row dicts with pre-formatted string values (see
        :func:`_format_table`).
    """
    out: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = {
            "Mode": str(row.get("mode", "")),
            "Period (s)": f"{float(row.get('period', 0.0)):.4f}",
        }
        for key, label in _MODAL_RATIO_COLS:
            entry[f"{label} (%)"] = f"{float(row.get(key, 0.0)):.2f}"
        out.append(entry)
    if totals:
        entry = {"Mode": "SUM", "Period (s)": "\u2014"}
        for key, label in _MODAL_RATIO_COLS:
            entry[f"{label} (%)"] = f"{float(totals.get(key, 0.0)):.2f}"
        out.append(entry)
    return out


def _modal_totals(analysis: dict[str, Any]) -> dict[str, float]:
    """Sum mass participation across **all** modes.

    Mirrors the SUM row of ``modal_table_enhanced()`` but sums every mode
    (not just the displayed subset), so a filtered table still reports the
    full cumulative participation.

    Args:
        analysis: The ``analysis`` sub-dict of a review result.

    Returns:
        Dict of per-ratio sums keyed ``mx``/``my``/``mz``/``rx``/``ry``/
        ``rz``; empty when there are no modal rows.
    """
    rows = analysis.get("mass_participation") or []
    if not rows:
        return {}
    return {key: sum(float(row.get(key, 0.0)) for row in rows) for key, _ in _MODAL_RATIO_COLS}


def _reaction_table_rows(
    reactions: dict[str, float],
    force_unit: str,
    length_unit: str,
) -> list[dict[str, Any]]:
    """Build a single-row table for the summed support reactions.

    Args:
        reactions: ``{"fx": ..., ..., "mz": ...}`` summed reactions.
        force_unit: Force-unit label (e.g. ``"kN"``).
        length_unit: Length-unit label (e.g. ``"m"``).

    Returns:
        A one-row list of pre-formatted values (see :func:`_format_table`).
    """
    row: dict[str, Any] = {"Reaction": "Summed (all supports)"}
    for comp, label in (("fx", "Fx"), ("fy", "Fy"), ("fz", "Fz")):
        row[f"{label} ({force_unit})"] = f"{float(reactions.get(comp, 0.0)):,.3g}"
    for comp, label in (("mx", "Mx"), ("my", "My"), ("mz", "Mz")):
        row[f"{label} ({force_unit}\u00b7{length_unit})"] = (
            f"{float(reactions.get(comp, 0.0)):,.3g}"
        )
    return [row]


def _response_spectrum_rows(
    rs: dict[str, Any],
    force_unit: str,
    length_unit: str,
) -> list[dict[str, Any]]:
    """Build the per-direction response-spectrum summary rows.

    One row per excitation direction, carrying the CQC- and SRSS-combined
    base shear and overturning moment plus the CQC/SRSS roof displacement.

    Args:
        rs: The ``response_spectrum`` block of a review result.
        force_unit: Force-unit label (e.g. ``"kN"``).
        length_unit: Length-unit label (e.g. ``"m"``).

    Returns:
        Row dicts with pre-formatted string values (see
        :func:`_format_table`).
    """
    rows: list[dict[str, Any]] = []
    for direction, data in (rs.get("directions") or {}).items():
        rows.append(
            {
                "Direction": direction,
                f"V CQC ({force_unit})": f"{float(data.get('base_shear_cqc', 0.0)):,.1f}",
                f"V SRSS ({force_unit})": f"{float(data.get('base_shear_srss', 0.0)):,.1f}",
                f"M CQC ({force_unit}\u00b7{length_unit})": (
                    f"{float(data.get('base_moment_cqc', 0.0)):,.1f}"
                ),
                f"M SRSS ({force_unit}\u00b7{length_unit})": (
                    f"{float(data.get('base_moment_srss', 0.0)):,.1f}"
                ),
                f"Roof CQC ({length_unit})": f"{float(data.get('roof_disp_cqc', 0.0)):,.5f}",
                f"Roof SRSS ({length_unit})": f"{float(data.get('roof_disp_srss', 0.0)):,.5f}",
            }
        )
    return rows


def _rs_shear_key(rs: dict[str, Any]) -> str:
    """Return the combined base-shear key for the active combination rule.

    Args:
        rs: The ``response_spectrum`` block of a review result.

    Returns:
        ``"base_shear_srss"`` when the active rule is SRSS, else
        ``"base_shear_cqc"`` (the default).
    """
    combination = str(rs.get("combination") or "cqc").lower()
    return "base_shear_srss" if combination == "srss" else "base_shear_cqc"


def _display_rs_modes(
    rs: dict[str, Any],
    analysis: dict[str, Any],
    min_participation: float = 0.0,
) -> tuple[list[int], int]:
    """Select the per-mode base-shear rows a report should display.

    The response-spectrum counterpart of :func:`_display_modes`: a mode is
    kept when **either** direction's per-mode base shear exceeds
    ``min_participation`` percent of that direction's combined (total) base
    shear — the value the table footer reports, so the share is measured
    against the same number the reader sees.  Magnitudes are compared,
    because the shears carry a sign convention.

    Args:
        rs: The ``response_spectrum`` block of a review result.
        analysis: The ``analysis`` sub-dict of the same review result.
        min_participation: Drop modes whose base shear is below this
            percentage of the direction total.  ``0.0`` keeps every mode.

    Returns:
        ``(indices, hidden)`` — the **original** mode positions to display
        (so the per-mode shear and ``Sa`` arrays stay aligned when rows are
        dropped), and the number of modes suppressed.  Every mode is kept
        when the threshold is zero, or when no direction has a non-zero
        total to take a share of.
    """
    directions = rs.get("directions") or {}
    modes = list(analysis.get("mass_participation") or [])
    n_rows = min(
        max((len(d.get("modal_base_shear") or []) for d in directions.values()), default=0),
        len(modes),
    )
    if min_participation <= 0.0 or n_rows == 0:
        return list(range(n_rows)), 0
    shear_key = _rs_shear_key(rs)
    totals = {
        direction: abs(float((data or {}).get(shear_key, 0.0) or 0.0))
        for direction, data in directions.items()
    }
    if not any(totals.values()):
        return list(range(n_rows)), 0
    threshold = min_participation / 100.0
    kept: list[int] = []
    for i in range(n_rows):
        for direction, data in directions.items():
            total = totals[direction]
            shear = data.get("modal_base_shear") or []
            if total > 0.0 and i < len(shear) and abs(float(shear[i])) > threshold * total:
                kept.append(i)
                break
    return kept, n_rows - len(kept)


def _response_spectrum_mode_rows(
    rs: dict[str, Any],
    analysis: dict[str, Any],
    force_unit: str,
    indices: Optional[list[int]] = None,
) -> list[dict[str, Any]]:
    """Build the per-mode response-spectrum base-shear rows.

    One row per mode with one shear column per excitation direction, so the
    modal make-up of the RS base shear can be read alongside the
    mass-participation table.  Mode numbers and periods come from the modal
    pass (``analysis["mass_participation"]``) rather than being duplicated.

    When the analysis carries the seismic mass (``analysis["mass_source"]``)
    two groups of columns are added per direction, each omitted when its
    input is absent or zero so the table degrades gracefully:

    * ``Sa X`` / ``Sa Y`` — the demand spectral acceleration at the modal
      period, in units of *g* (the per-mode ``spectral_accels`` scaled by
      the model gravity), placed after the period and before the shears;
    * ``α X`` / ``α Y`` — the **base-shear coefficient** ``V / W``, i.e. the
      per-mode base shear divided by the total seismic weight
      (dimensionless).

    A final footer row carries the **combined** base shear for the active
    combination rule (``rs["combination"]``, i.e. the ``--rs-combination``
    value, default ``cqc``) and is titled with that rule — ``CQC`` or
    ``SRSS`` — so the table shows how the per-mode shears add up.

    Args:
        rs: The ``response_spectrum`` block of a review result.
        analysis: The ``analysis`` sub-dict of the same review result.
        force_unit: Force-unit label (e.g. ``"kN"``).
        indices: Original mode positions to render, as returned by
            :func:`_display_rs_modes`.  ``None`` renders every mode.

    Returns:
        Row dicts with pre-formatted string values (see
        :func:`_format_table`).  The trailing combined row is present
        whenever the block carries directions.
    """
    directions = rs.get("directions") or {}
    modes = list(analysis.get("mass_participation") or [])
    n = max((len(d.get("modal_base_shear") or []) for d in directions.values()), default=0)
    mass = analysis.get("mass_source") or {}
    total_weight = float(mass.get("total_weight", 0.0) or 0.0)
    gravity = float(mass.get("gravity", 0.0) or 0.0)
    rows: list[dict[str, Any]] = []
    if indices is None:
        indices = list(range(min(n, len(modes))))
    for i in indices:
        mode = modes[i]
        row: dict[str, Any] = {
            "Mode": str(mode.get("mode", i + 1)),
            "Period (s)": f"{float(mode.get('period', 0.0)):.4f}",
        }
        if gravity > 0.0:
            for direction, data in directions.items():
                sa = data.get("spectral_accels") or []
                row[f"Sa {direction} (g)"] = (
                    f"{float(sa[i]) / gravity:,.4f}" if i < len(sa) else "—"
                )
        for direction, data in directions.items():
            shear = data.get("modal_base_shear") or []
            row[f"V {direction} ({force_unit})"] = (
                f"{float(shear[i]):,.1f}" if i < len(shear) else "\u2014"
            )
        if total_weight > 0.0:
            for direction, data in directions.items():
                shear = data.get("modal_base_shear") or []
                row[f"α {direction}"] = (
                    f"{float(shear[i]) / total_weight:,.5f}" if i < len(shear) else "—"
                )
        rows.append(row)

    # Footer: the combined base shear for the *active* combination rule only
    # (``--rs-combination``, default CQC), titled with that rule.
    combination = str(rs.get("combination") or "cqc").lower()
    # The footer is the direction total, so it is always shown — even when
    # the min-participation filter drops every mode — which also keeps the
    # share denominator visible.
    if directions:
        shear_key = _rs_shear_key(rs)
        summary: dict[str, Any] = {
            "Mode": combination.upper(),
            "Period (s)": "\u2014",
        }
        if gravity > 0.0:
            # The combined row has no single modal period, so no Sa.
            for direction in directions:
                summary[f"Sa {direction} (g)"] = "—"
        for direction, data in directions.items():
            summary[f"V {direction} ({force_unit})"] = f"{float(data.get(shear_key, 0.0)):,.1f}"
        if total_weight > 0.0:
            for direction, data in directions.items():
                summary[f"α {direction}"] = f"{float(data.get(shear_key, 0.0)) / total_weight:,.5f}"
        rows.append(summary)
    return rows


def _mass_unit_label(units: dict[str, Any]) -> str:
    """Return a display label for the model's consistent mass unit.

    Mass is force·time²/length; SAP2000 analyses always use seconds, so the
    label derives from the force/length pair (``kN``‑``m`` → tonnes,
    ``N``‑``m`` → kg, ``lbf``‑``ft`` → slugs).  Unrecognised pairs fall back
    to the explicit ``F·s²/L`` form.

    Args:
        units: Model units dict, e.g. ``{"F": "KN", "L": "m"}``.

    Returns:
        Conventional mass-unit label (e.g. ``"t"``).
    """
    fu = force_unit_label(units)
    lu = length_unit_label(units)
    return {
        ("kN", "m"): "t",
        ("N", "m"): "kg",
        ("lbf", "ft"): "slug",
        ("lb", "ft"): "slug",
    }.get((fu, lu), f"{fu}\u00b7s\u00b2/{lu}")


def _mass_component_rows(
    mass: dict[str, Any], units: dict[str, Any], force_unit: str
) -> list[dict[str, Any]]:
    """Build the seismic-mass component breakdown rows.

    One row per contributing source — element self-weight (material
    density), masses assigned directly to joints, and load patterns — each
    expressed as a mass and its equivalent weight (mass × g).

    Args:
        mass: The ``mass_source`` block of a review result.
        units: Model units dict, e.g. ``{"F": "KN", "L": "m"}``.
        force_unit: Force-unit label (e.g. ``"KN"``).

    Returns:
        Row dicts with pre-formatted string values (see
        :func:`_format_table`), or an empty list when the result carries no
        ``components`` breakdown.
    """
    components = mass.get("components") or {}
    if not components:
        return []
    mu = _mass_unit_label(units)
    gravity = float(mass.get("gravity", 0.0))
    rows: list[dict[str, Any]] = []
    for key, label in (
        ("elements", "Self-weight (material density)"),
        ("masses", "Node masses"),
        ("loads", "Load patterns"),
    ):
        m = float(components.get(key, 0.0))
        rows.append(
            {
                "Component": label,
                f"Mass ({mu})": f"{m:,.3f}",
                f"Weight ({force_unit})": f"{m * gravity:,.1f}",
            }
        )
    return rows


def _npz_manifest_rows(contents: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the NPZ archive manifest table rows.

    Lists what the archive holds — geometry (with counts) and which
    analysis results (static cases, modal modes, response spectrum, …) —
    so the report states the contents without the reader opening the file.

    Args:
        contents: Dict from :func:`_npz_contents`.

    Returns:
        Row dicts with pre-formatted string values (see
        :func:`_format_table`).
    """
    geo = contents.get("geometry") or {}
    if geo.get("present"):
        geometry = (
            f"{geo.get('n_nodes', 0)} nodes, "
            f"{geo.get('n_frames', 0)} frames, "
            f"{geo.get('n_shells', 0)} shells"
        )
    else:
        geometry = "not stored"

    results: list[str] = []
    if contents.get("static_cases"):
        results.append(f"static [{', '.join(contents['static_cases'])}]")
    if contents.get("n_modes"):
        results.append(f"modal ({contents['n_modes']} modes)")
    for extra in ("rs", "pushover", "shell_forces"):
        if extra in (contents.get("analysis_types") or []):
            results.append(extra)

    units = contents.get("units")
    return [
        {"Item": "Geometry", "Detail": geometry},
        {
            "Item": "Results",
            "Detail": "; ".join(results) if results else "none (geometry only)",
        },
        {
            "Item": "Units",
            "Detail": f"{units.get('force')}, {units.get('length')}" if units else "-",
        },
        {"Item": "Arrays", "Detail": str(contents.get("n_arrays", 0))},
        {"Item": "Created", "Detail": str(contents.get("created") or "-")},
    ]


def format_review_report(
    result: dict[str, Any],
    max_modes: int = 0,
    min_participation: float = 0.0,
    num_braces: int = 0,
    show_ignored_tables: bool = False,
) -> str:
    """Render a review result as a plain-text report.

    Args:
        result: Review dict returned by :func:`review_model`.
        max_modes: Cap on the number of modal rows displayed; ``0`` shows
            every computed mode (the default).
        min_participation: Hide modes whose largest translational mass
            participation is below this percentage, and per-mode base-shear
            rows below this percentage of the direction total
            (``0.0`` = show all).
        num_braces: Cap on the number of brace rows displayed in the
            brace-buckling section; ``0`` shows every brace.
        show_ignored_tables: When ``True``, also list the deliberately-ignored
            tables in the table-coverage section (off by default — that bucket
            is typically the largest and least interesting).

    Returns:
        A multi-line plain-text report.
    """
    inv = result["inventory"]
    breakdown = result["breakdown"]
    conn = result["connectivity"]
    releases = result["releases"]
    integrity = result["integrity"]
    observations = result["observations"]
    constraints = result.get("constraints") or {"by_type": {}, "supported": {}, "unsupported": []}
    units = result["units"]
    lu = units.get("L", "m")

    lines: list[str] = []
    add = lines.append

    add("=" * 70)
    add("SAP2000 MODEL REVIEW")
    if result.get("file"):
        add(f"  File : {result['file']}")
    add(f"  Units: {units.get('F')}, {units.get('L')}, {units.get('T')}")
    add(f"  Status: {'PASS - no blocking issues' if result['ok'] else 'ISSUES FOUND'}")
    if result.get("npz"):
        add(f"  NPZ  : {result['npz']}")
    if result.get("npz_error"):
        add(f"  NPZ  : FAILED - {result['npz_error']}")
    add("=" * 70)

    add("")
    add("-- Inventory " + "-" * 57)
    for key, value in inv.items():
        add(f"  {key:<34}{value:>10}")

    jlt = result.get("joint_load_totals") or {}
    if jlt:
        add("")
        add("-- Joint load totals " + "-" * 48)
        for node in sorted(jlt):
            for pattern, e in sorted(jlt[node].items()):
                note = f"  (merged from {e['n_rows']} rows)" if e["n_rows"] > 1 else ""
                add(
                    f"  node {node:<10} {pattern:<18} "
                    f"F={_fmt_vec(e['fx'], e['fy'], e['fz'])}  "
                    f"M={_fmt_vec(e['mx'], e['my'], e['mz'])}{note}"
                )

    add("")
    add("-- Breakdown " + "-" * 57)
    for name, counts in breakdown.items():
        if not counts:
            continue
        add(f"  {name}:")
        for key, value in counts.items():
            add(f"      {key:<26}{value:>8}")

    bounds = result.get("bounds")
    if bounds:
        add("")
        add("-- Bounding box " + "-" * 54)
        add(
            f"  X: {bounds['x_min']:.3f} .. {bounds['x_max']:.3f}  (span {bounds['x_span']:.3f} {lu})"
        )
        add(
            f"  Y: {bounds['y_min']:.3f} .. {bounds['y_max']:.3f}  (span {bounds['y_span']:.3f} {lu})"
        )
        add(
            f"  Z: {bounds['z_min']:.3f} .. {bounds['z_max']:.3f}  (span {bounds['z_span']:.3f} {lu})"
        )

    add("")
    add("-- Connectivity " + "-" * 54)
    add(f"  Connected components:                {conn['n_components']:>8}")
    add(f"  Orphan (loose) nodes:                {len(conn['orphan_nodes']):>8}")
    add(f"  Duplicate coordinates:               {len(conn['duplicate_coords']):>8}")
    add(f"  Floating sub-structures (unsupported):{len(conn['floating_components']):>7}")
    for comp in conn["floating_components"]:
        add(f"      - nodes={comp['n_nodes']} frames={comp['n_frames']} areas={comp['n_areas']}")
    add(f"  Independent structural assemblies:  {conn.get('n_structural_components', 0):>8}")
    link_mech = conn.get("link_release_mechanisms", [])
    add(f"  Link-released DOFs (mechanisms):     {len(link_mech):>8}")
    for row in link_mech:
        dofs = ",".join(row["dofs"])
        add(
            f"      - node {row['node_id']}: {dofs} free — released by link(s) "
            f"{','.join(row['links'])} ({row['link_prop']})"
        )
    for row in conn.get("nonstructural_areas", []):
        add(
            f"      - non-structural patch {row['area_id']} ({row['kind']}, "
            f"{len(row['nodes'])} nodes, {row['n_uniform_loads']} uniform load(s))"
        )
    unconnected = conn.get("unconnected_plane_nodes", [])
    if unconnected:
        add(f"  Nodes on a shell plane, not connected:{len(unconnected):>6}")
        for row in unconnected:
            add(
                f"      - node {row['node_id']} ({row['location']}) on area {row['area_id']} "
                f"u={row['u']:.3f} v={row['v']:.3f}"
            )

    add("")
    add("-- Element releases " + "-" * 50)
    add(f"  Frames with releases: {releases['n_frames_with_releases']}")
    if releases["n_frames_with_releases"]:
        for key, value in releases["by_dof"].items():
            if value:
                add(f"      {key:<6}{value:>8}")

    add("")
    add("-- Constraints " + "-" * 55)
    by_type = constraints["by_type"]
    supported = constraints.get("supported", {})
    if not by_type:
        add("  No joint constraint definitions.")
    else:
        for ctype, count in sorted(by_type.items()):
            tag = _constraint_support_label(ctype, count, supported)
            add(f"  {ctype:<14}{count:>6}   [{tag}]")
        for row in constraints["unsupported"]:
            add(
                f"      ! '{row['name']}' ({row['type']}, {row['n_joints']} joints) "
                f"parsed but not supported by the toolkit"
            )

    add("")
    add("-- Integrity " + "-" * 57)
    for key, value in integrity["counts"].items():
        add(f"  {key:<34}{value:>7}  [{'OK' if value == 0 else 'REVIEW'}]")

    add("")
    add("-- Observations " + "-" * 54)
    add(f"  Support DOF patterns: {observations['restraint_patterns']}")
    if observations["all_translation_only"]:
        add("  All supports are translation-only (pinned / simply supported bases).")
    if observations["all_fully_fixed"]:
        add("  All supports are fully fixed.")
    add(
        f"  Non-default insertion (cardinal) points: {len(observations['non_default_cardinal_points'])}"
    )
    add(f"  Frames with auto-mesh assignment: {observations['auto_mesh_assigned']}")
    ms = observations["mass_source"]
    if ms is None:
        add("  Mass source: NONE DEFINED")
    else:
        add(
            f"  Mass source: '{ms['name']}' (default={ms['is_default']}, "
            f"elements={ms['from_elements']}, masses={ms['from_masses']}, "
            f"loads={ms['from_loads']}, patterns={ms['n_patterns']})"
        )
        patterns = ms.get("load_patterns") or {}
        if patterns:
            add(
                "  Mass source load patterns: "
                + ", ".join(f"{name} x{mult:g}" for name, mult in patterns.items())
            )

    table_cov = result.get("table_coverage")
    if table_cov is not None:
        counts = table_cov["counts"]
        add("")
        add("-- Table coverage " + "-" * 52)
        if table_cov["clean"]:
            add("  No unrecognised tables.")
        else:
            add(f"  UNHANDLED (unrecognised): {counts['unhandled']}")
            for name, rows in sorted(table_cov["unhandled"].items()):
                add(f"      {name:<46}{rows:>7} rows")
        if table_cov["known_gaps"]:
            add(f"  Known gaps (tracked, not parsed): {counts['known_gaps']}")
            for name, info in sorted(table_cov["known_gaps"].items()):
                add(f"      {name:<46}{info['rows']:>7} rows")
        add(
            f"  Handled {counts['handled']}   Known gaps {counts['known_gaps']}   "
            f"Ignored {counts['ignored']}   Unhandled {counts['unhandled']}"
        )
        if show_ignored_tables and table_cov["ignored"]:
            add("  Ignored (deliberately skipped):")
            for name, rows in sorted(table_cov["ignored"].items()):
                add(f"      {name:<46}{rows:>7} rows")

    force_unit = units.get("F", "N")

    self_weight = result.get("self_weight")
    if self_weight is not None:
        add("")
        add("-- Self-weight (analytical) " + "-" * 42)
        add(f"  Expected self-weight: {self_weight['expected']:.1f} {force_unit}")
        if self_weight.get("passed") is not None:
            status = "PASS" if self_weight["passed"] else "FAIL"
            add(
                f"  Applied {self_weight.get('applied')} {force_unit} / "
                f"discrepancy {self_weight.get('discrepancy')}  [{status}]"
            )
        by_section = self_weight.get("by_section") or {}
        if by_section:
            add("  By section:")
            rows = [
                {"Section": name, f"Weight ({force_unit})": f"{weight:.1f}"}
                for name, weight in sorted(by_section.items(), key=lambda kv: -kv[1])
            ]
            rows.append(
                {"Section": "Total", f"Weight ({force_unit})": f"{self_weight['expected']:.1f}"}
            )
            add(_apply_indent(_format_table(rows)))
        by_material = self_weight.get("by_material") or {}
        if by_material:
            add("  By material:")
            rows = [
                {"Material": name, f"Weight ({force_unit})": f"{weight:.1f}"}
                for name, weight in sorted(by_material.items(), key=lambda kv: -kv[1])
            ]
            rows.append(
                {"Material": "Total", f"Weight ({force_unit})": f"{self_weight['expected']:.1f}"}
            )
            add(_apply_indent(_format_table(rows)))

    brace = result.get("brace_buckling")
    if brace is not None:
        add("")
        add("-- Brace buckling " + "-" * 51)
        if not brace.get("detected"):
            add("  No brace sections found in model.")
        else:
            members = brace["members"]
            rows = [
                {
                    "Element": eid,
                    "Section": r["section"],
                    f"Length ({lu})": f"{r['length']:.3f}",
                    "Slenderness": f"{r['slenderness']:.1f}",
                    f"P_cr ({force_unit})": f"{r['P_cr']:.0f}",
                }
                for eid, r in sorted(members.items(), key=lambda kv: -kv[1]["length"])
            ]
            shown, hidden = _limit_rows(rows, num_braces)
            add(f"  Effective length factor K = {brace['k_factor']}   braces = {len(members)}")
            add(_apply_indent(_format_table(shown)))
            if hidden:
                add(f"      ... {hidden} further brace(s) not shown")

    analysis = result.get("analysis")
    if analysis is not None:
        add("")
        add("-- Analysis (OpenSees) " + "-" * 47)
        if analysis["ok"]:
            add(f"  Static + modal: OK ({len(analysis['periods'])} modes)")
            rows, hidden = _display_modes(analysis, max_modes, min_participation)
            add(
                _apply_indent(
                    _format_table(_modal_table_rows(rows, _modal_totals(analysis) or None))
                )
            )
            if hidden:
                add(f"      ... {hidden} further mode(s) not shown")
            static = analysis.get("static") or {}
            add(f"  Patterns applied: {static.get('patterns_applied')}")
            add(f"  Supports with reactions: {static.get('n_supports')}")
            reactions = static.get("summed_reactions")
            if reactions:
                add(_apply_indent(_format_table(_reaction_table_rows(reactions, force_unit, lu))))
            mass = analysis.get("mass_source")
            if mass:
                src = mass.get("name") or "default"
                patterns = ", ".join(
                    f"{name} x{mult:g}" for name, mult in (mass.get("load_patterns") or {}).items()
                )
                detail = f"mass source '{src}'"
                if patterns:
                    detail += f", patterns: {patterns}"
                add(
                    f"  Seismic mass ({detail}): {mass['total_mass']:,.3f} "
                    f"{_mass_unit_label(units)}  =  weight "
                    f"{mass['total_weight']:,.1f} {force_unit}"
                )
                component_rows = _mass_component_rows(mass, units, force_unit)
                if component_rows:
                    add(_apply_indent(_format_table(component_rows)))
        else:
            add(f"  FAILED: {analysis['error']}")

        lv = analysis.get("load_verification")
        if lv:
            add("")
            add("  -- Load verification (applied vs reactions) --")
            add(_apply_indent(_format_table(lv)))
        elif analysis.get("load_verification_error"):
            add(f"  Load verification FAILED: {analysis['load_verification_error']}")

        wind = analysis.get("wind")
        if wind:
            add("")
            add("  -- Wind sanity check --")
            if isinstance(wind, dict):
                add(_apply_indent(_format_table(wind.get("rows") or [])))
                add(
                    "  Basis: pressure = |base reaction| / projected face area "
                    "(+X wind \u2192 Y\u00b7Z face, +Y wind \u2192 X\u00b7Z face), "
                    "from the Wind+X / Wind+Y load cases."
                )
                if wind.get("within_10pct"):
                    add("  Pressures are within 10 % of each other.")
            else:
                add(_apply_indent(str(wind)))
        elif analysis.get("wind_error"):
            add(f"  Wind check FAILED: {analysis['wind_error']}")

        rs = analysis.get("response_spectrum")
        if rs:
            add("")
            add("  -- Response spectrum --")
            spec = rs.get("spectrum") or {}
            add(
                f"  {spec.get('code', 'GB50011')} {spec.get('label', '')}"
                f" - intensity {spec.get('intensity')}, site {spec.get('site_class')}, "
                f"{float(spec.get('damping') or 0.05):.0%} damping, "
                f"{spec.get('n_modes')} modes"
            )
            rows = _response_spectrum_rows(rs, force_unit, lu)
            if rows:
                add(_apply_indent(_format_table(rows)))
            indices, hidden = _display_rs_modes(rs, analysis, min_participation)
            mode_rows = _response_spectrum_mode_rows(rs, analysis, force_unit, indices)
            if mode_rows:
                add("  Per-mode base shear:")
                add(_apply_indent(_format_table(mode_rows)))
                if hidden:
                    add(f"      ... {hidden} further mode(s) not shown")
        elif analysis.get("response_spectrum_error"):
            add(f"  Response spectrum FAILED: {analysis['response_spectrum_error']}")

    npz_contents = result.get("npz_contents")
    if npz_contents:
        add("")
        add("-- NPZ archive contents " + "-" * 46)
        add(f"  {npz_contents.get('path')}")
        add(_apply_indent(_format_table(_npz_manifest_rows(npz_contents))))

    add("")
    add("=" * 70)
    return "\n".join(lines)


def print_review_report(
    result: dict[str, Any],
    max_modes: int = 0,
    min_participation: float = 0.0,
    num_braces: int = 0,
    show_ignored_tables: bool = False,
) -> None:
    """Print the plain-text review report (see :func:`format_review_report`).

    Args:
        result: Review dict returned by :func:`review_model`.
        max_modes: Cap on the number of modal rows displayed (``0`` = all).
        min_participation: Hide modes below this mass-participation
            percentage (``0.0`` = show all).
        num_braces: Cap on the number of brace rows displayed (``0`` = all).
        show_ignored_tables: Also list deliberately-ignored tables in the
            table-coverage section.
    """
    print(
        format_review_report(
            result,
            max_modes=max_modes,
            min_participation=min_participation,
            num_braces=num_braces,
            show_ignored_tables=show_ignored_tables,
        )
    )


def format_review_markdown(
    result: dict[str, Any],
    max_modes: int = 0,
    min_participation: float = 0.0,
    num_braces: int = 0,
    show_ignored_tables: bool = False,
) -> str:
    """Render a review result as a Markdown document.

    Args:
        result: Review dict returned by :func:`review_model`.
        max_modes: Cap on the number of modal rows displayed; ``0`` shows
            every computed mode (the default).
        min_participation: Hide modes whose largest translational mass
            participation is below this percentage, and per-mode base-shear
            rows below this percentage of the direction total
            (``0.0`` = show all).
        num_braces: Cap on the number of brace rows displayed in the
            brace-buckling section; ``0`` shows every brace.
        show_ignored_tables: When ``True``, also list the deliberately-ignored
            tables in the table-coverage section.

    Returns:
        A Markdown string with inventory, connectivity, releases,
        integrity, observation, table-coverage, self-weight, brace-buckling
        and analysis sections.
    """
    inv = result["inventory"]
    units = result["units"]
    lu = units.get("L", "m")
    conn = result["connectivity"]
    releases = result["releases"]
    integrity = result["integrity"]
    observations = result["observations"]
    constraints = result.get("constraints") or {"by_type": {}, "supported": {}, "unsupported": []}

    md: list[str] = []
    add = md.append
    add("# SAP2000 Model Review")
    add("")
    if result.get("file"):
        add(f"**File:** `{result['file']}`  ")
    add(f"**Units:** {units.get('F')}, {units.get('L')}, {units.get('T')}  ")
    add(f"**Status:** {'PASS - no blocking issues' if result['ok'] else 'ISSUES FOUND'}  ")
    if result.get("npz"):
        add(f"**NPZ:** `{result['npz']}`  ")
    if result.get("npz_error"):
        add(f"**NPZ export failed:** {result['npz_error']}  ")
    add("")

    add("## Inventory")
    add("")
    add("| Object | Count |")
    add("|---|---:|")
    for key, value in inv.items():
        add(f"| {key.replace('_', ' ')} | {value} |")
    add("")

    jlt = result.get("joint_load_totals") or {}
    if jlt:
        add("## Joint load totals")
        add("")
        add("| Node | Pattern | F (Fx, Fy, Fz) | M (Mx, My, Mz) | Rows |")
        add("|---|---|---|---:|---:|")
        for node in sorted(jlt):
            for pattern, e in sorted(jlt[node].items()):
                f = _fmt_vec(e["fx"], e["fy"], e["fz"])
                m = _fmt_vec(e["mx"], e["my"], e["mz"])
                add(f"| `{node}` | `{pattern}` | {f} | {m} | {e['n_rows']} |")
        add("")

    add("## Breakdown")
    add("")
    for name, counts in result["breakdown"].items():
        if not counts:
            continue
        joined = ", ".join(f"`{key}`={value}" for key, value in counts.items())
        add(f"**{name.replace('_', ' ')}:** {joined}")
        add("")

    add("## Connectivity")
    add("")
    add(f"- Connected components: **{conn['n_components']}**")
    add(f"- Orphan (loose) nodes: **{len(conn['orphan_nodes'])}**")
    add(f"- Duplicate coordinates: **{len(conn['duplicate_coords'])}**")
    add(f"- Floating sub-structures (no support): **{len(conn['floating_components'])}**")
    add(f"- Independent structural assemblies: **{conn.get('n_structural_components', 0)}**")
    link_mech = conn.get("link_release_mechanisms", [])
    add(f"- Link-released DOFs (mechanisms): **{len(link_mech)}**")
    for row in link_mech:
        dofs = ", ".join(f"`{d}`" for d in row["dofs"])
        add(
            f"  - node `{row['node_id']}`: {dofs} free — released by link(s) "
            f"`{'`, `'.join(row['links'])}` (`{row['link_prop']}`)"
        )
    for row in conn.get("nonstructural_areas", []):
        add(
            f"- Non-structural patch `{row['area_id']}` ({row['kind']}): "
            f"{len(row['nodes'])} nodes, {row['n_uniform_loads']} uniform load(s)"
        )
    unconnected = conn.get("unconnected_plane_nodes", [])
    if unconnected:
        add(f"- Nodes on a shell plane but not connected: **{len(unconnected)}**")
        for row in unconnected:
            add(
                f"  - node `{row['node_id']}` ({row['location']}) on area `{row['area_id']}` "
                f"at u={row['u']}, v={row['v']}"
            )
    add("")

    add("## Element releases")
    add("")
    add(f"Frames with releases: **{releases['n_frames_with_releases']}**")
    add("")
    if releases["n_frames_with_releases"]:
        add("| Frame | End I | End J |")
        add("|---|---|---|")
        for row in releases["releases"][:100]:
            end_i = ", ".join(row["end_i"]) or "—"
            end_j = ", ".join(row["end_j"]) or "—"
            add(f"| {row['frame_id']} | {end_i} | {end_j} |")
        add("")

    add("## Constraints")
    add("")
    by_type = constraints["by_type"]
    supported = constraints.get("supported", {})
    if not by_type:
        add("_No joint constraint definitions._")
    else:
        add("| Type | Count | Supported by toolkit |")
        add("|---|---:|:---|")
        for ctype, count in sorted(by_type.items()):
            status = _constraint_support_label(ctype, count, supported)
            add(f"| {ctype} | {count} | {status} |")
        add("")
        for row in constraints["unsupported"]:
            add(
                f"> \u26a0 **`{row['name']}`** ({row['type']}, "
                f"{row['n_joints']} joints) is parsed but **not supported** "
                "by the toolkit."
            )
    add("")

    add("## Integrity")
    add("")
    add("| Check | Count | Status |")
    add("|---|---:|---|")
    for key, value in integrity["counts"].items():
        add(f"| {key.replace('_', ' ')} | {value} | {'OK' if value == 0 else 'REVIEW'} |")
    add("")

    add("## Observations")
    add("")
    add(f"- Support DOF patterns (U1U2U3R1R2R3): `{observations['restraint_patterns']}`")
    add(f"- All supports translation-only: **{observations['all_translation_only']}**")
    add(f"- All supports fully fixed: **{observations['all_fully_fixed']}**")
    add(f"- Non-default insertion points: **{len(observations['non_default_cardinal_points'])}**")
    add(f"- Frames with auto-mesh: **{observations['auto_mesh_assigned']}**")
    ms = observations["mass_source"]
    add(f"- Mass source: **{ms['name'] if ms else 'NONE'}**")
    if ms and ms.get("load_patterns"):
        joined = ", ".join(f"`{name}` \u00d7{mult:g}" for name, mult in ms["load_patterns"].items())
        add(f"- Mass source load patterns: {joined}")
    add("")

    table_cov = result.get("table_coverage")
    if table_cov is not None:
        counts = table_cov["counts"]
        add("## Table coverage")
        add("")
        if table_cov["clean"]:
            add("No unrecognised tables.")
            add("")
        else:
            add(
                f"**{counts['unhandled']} unrecognised table(s)** — SAP2000 may "
                "have added a table, or the toolkit has never handled it."
            )
            add("")
            add("| Table | Rows |")
            add("|---|---:|")
            for name, rows in sorted(table_cov["unhandled"].items()):
                add(f"| `{name}` | {rows} |")
            add("")
        if table_cov["known_gaps"]:
            add(f"**Known gaps** ({counts['known_gaps']}) — tracked, not parsed:")
            add("")
            add("| Table | Rows | Reason |")
            add("|---|---:|---|")
            for name, info in sorted(table_cov["known_gaps"].items()):
                add(f"| `{name}` | {info['rows']} | {info['reason']} |")
            add("")
        add(
            f"Handled **{counts['handled']}** \u00b7 Known gaps **{counts['known_gaps']}** "
            f"\u00b7 Ignored **{counts['ignored']}** \u00b7 Unhandled **{counts['unhandled']}**"
        )
        add("")
        if show_ignored_tables and table_cov["ignored"]:
            add("**Ignored** (deliberately skipped):")
            add("")
            add("| Table | Rows |")
            add("|---|---:|")
            for name, rows in sorted(table_cov["ignored"].items()):
                add(f"| `{name}` | {rows} |")
            add("")

    force_unit = units.get("F", "N")

    self_weight = result.get("self_weight")
    if self_weight is not None:
        add("## Self-weight (analytical)")
        add("")
        add(f"Expected self-weight: **{self_weight['expected']:.1f} {force_unit}**")
        add("")
        if self_weight.get("passed") is not None:
            status = "PASS" if self_weight["passed"] else "FAIL"
            add(
                f"Applied: `{self_weight.get('applied')}` {force_unit} — "
                f"discrepancy `{self_weight.get('discrepancy')}` — **{status}**"
            )
            add("")
        by_section = self_weight.get("by_section") or {}
        if by_section:
            add("**By section**")
            add("")
            rows = [
                {"Section": name, f"Weight ({force_unit})": f"{weight:.1f}"}
                for name, weight in sorted(by_section.items(), key=lambda kv: -kv[1])
            ]
            rows.append(
                {"Section": "Total", f"Weight ({force_unit})": f"{self_weight['expected']:.1f}"}
            )
            add(_format_table(rows, tablefmt="github"))
            add("")
        by_material = self_weight.get("by_material") or {}
        if by_material:
            add("**By material**")
            add("")
            rows = [
                {"Material": name, f"Weight ({force_unit})": f"{weight:.1f}"}
                for name, weight in sorted(by_material.items(), key=lambda kv: -kv[1])
            ]
            rows.append(
                {"Material": "Total", f"Weight ({force_unit})": f"{self_weight['expected']:.1f}"}
            )
            add(_format_table(rows, tablefmt="github"))
            add("")

    brace = result.get("brace_buckling")
    if brace is not None:
        add("## Brace buckling")
        add("")
        if not brace.get("detected"):
            add("_No brace sections found in model._")
            add("")
        else:
            members = brace["members"]
            add(
                f"Effective length factor K = {brace['k_factor']}. "
                f"Braces checked: **{len(members)}**."
            )
            add("")
            rows = [
                {
                    "Element": eid,
                    "Section": r["section"],
                    f"Length ({lu})": f"{r['length']:.3f}",
                    "Slenderness": f"{r['slenderness']:.1f}",
                    f"P_cr ({force_unit})": f"{r['P_cr']:.0f}",
                }
                for eid, r in sorted(members.items(), key=lambda kv: -kv[1]["length"])
            ]
            shown, hidden = _limit_rows(rows, num_braces)
            add(_format_table(shown, tablefmt="github"))
            add("")
            if hidden:
                add(f"_{hidden} further brace(s) not shown._")
                add("")

    analysis = result.get("analysis")
    if analysis is not None:
        add("## Analysis (OpenSees)")
        add("")
        if analysis["ok"]:
            add(f"Static + modal completed ({len(analysis['periods'])} modes).")
            add("")
            rows, hidden = _display_modes(analysis, max_modes, min_participation)
            add(
                _format_table(
                    _modal_table_rows(rows, _modal_totals(analysis) or None),
                    tablefmt="github",
                )
            )
            add("")
            if hidden:
                add(f"_{hidden} further mode(s) not shown._")
                add("")
            static = analysis.get("static") or {}
            add(
                f"Patterns applied: **{static.get('patterns_applied')}** \u00b7 "
                f"supports with reactions: **{static.get('n_supports')}**"
            )
            add("")
            reactions = static.get("summed_reactions")
            if reactions:
                add(
                    _format_table(
                        _reaction_table_rows(reactions, force_unit, lu), tablefmt="github"
                    )
                )
                add("")
            mass = analysis.get("mass_source")
            if mass:
                src = mass.get("name") or "default"
                patterns = ", ".join(
                    f"`{name}` \u00d7{mult:g}"
                    for name, mult in (mass.get("load_patterns") or {}).items()
                )
                detail = f"mass source **{src}**"
                if patterns:
                    detail += f" (patterns: {patterns})"
                add(
                    f"Seismic mass ({detail}): **{mass['total_mass']:,.3f} "
                    f"{_mass_unit_label(units)}** \u2014 weight "
                    f"**{mass['total_weight']:,.1f} {force_unit}**."
                )
                component_rows = _mass_component_rows(mass, units, force_unit)
                if component_rows:
                    add("")
                    add(_format_table(component_rows, tablefmt="github"))
                add("")
        else:
            add(f"**FAILED:** {analysis['error']}")
        add("")

        lv = analysis.get("load_verification")
        if lv:
            add("### Load verification (applied vs reactions)")
            add("")
            add(_format_table(lv, tablefmt="github"))
            add("")
        elif analysis.get("load_verification_error"):
            add(f"**Load verification FAILED:** {analysis['load_verification_error']}")
            add("")

        wind = analysis.get("wind")
        if wind:
            add("### Wind sanity check")
            add("")
            if isinstance(wind, dict):
                add(_format_table(wind.get("rows") or [], tablefmt="github"))
                add("")
                add(
                    "_Basis: pressure = |base reaction| / projected face area "
                    "(+X wind \u2192 Y\u00b7Z face, +Y wind \u2192 X\u00b7Z face), "
                    "from the Wind+X / Wind+Y load cases._"
                )
                add("")
                if wind.get("within_10pct"):
                    add("_Pressures are within 10 % of each other._")
                    add("")
            else:
                add(str(wind))
                add("")
        elif analysis.get("wind_error"):
            add(f"**Wind check FAILED:** {analysis['wind_error']}")
            add("")

        rs = analysis.get("response_spectrum")
        if rs:
            add("### Response spectrum")
            add("")
            spec = rs.get("spectrum") or {}
            directions = ", ".join(spec.get("directions") or [])
            add(
                f"GB 50011 spectrum: **{spec.get('label', '')}** \u00b7 intensity "
                f"**{spec.get('intensity')}** \u00b7 site class "
                f"**{spec.get('site_class')}** \u00b7 damping "
                f"**{float(spec.get('damping') or 0.05):.0%}** \u00b7 "
                f"{spec.get('n_modes')} modes"
                + (f" \u00b7 directions {directions}" if directions else "")
                + "."
            )
            add("")
            rows = _response_spectrum_rows(rs, force_unit, lu)
            if rows:
                add(_format_table(rows, tablefmt="github"))
                add("")
            indices, hidden = _display_rs_modes(rs, analysis, min_participation)
            mode_rows = _response_spectrum_mode_rows(rs, analysis, force_unit, indices)
            if mode_rows:
                add("**Per-mode base shear**")
                add("")
                add(_format_table(mode_rows, tablefmt="github"))
                add("")
                if hidden:
                    add(f"_{hidden} further mode(s) not shown._")
                    add("")
        elif analysis.get("response_spectrum_error"):
            add(f"**Response spectrum FAILED:** {analysis['response_spectrum_error']}")
            add("")

    npz_contents = result.get("npz_contents")
    if npz_contents:
        add("## NPZ archive")
        add("")
        add(f"`{npz_contents.get('path')}`")
        add("")
        add(_format_table(_npz_manifest_rows(npz_contents), tablefmt="github"))
        add("")

    return "\n".join(md)


# ═══════════════════════════════════════════════════════════════════
# Command-line interface
# ═══════════════════════════════════════════════════════════════════


def main(argv: Optional[list[str]] = None) -> int:
    """Command-line entry point for the SAP2000 model review.

    The model file is always supplied by the caller — nothing is
    hard-coded to a project directory.

    Usage::

        python -m fea_toolkit.model.review path/to/model.s2k
        python -m fea_toolkit.model.review model.s2k --analysis
        python -m fea_toolkit.model.review model.s2k --format markdown --out review.md
        python -m fea_toolkit.model.review model.s2k --analysis --min-participation 1
        python -m fea_toolkit.model.review model.s2k --analysis --max-modes 3
        python -m fea_toolkit.model.review model.s2k --self-weight --brace-buckling
        python -m fea_toolkit.model.review model.s2k --load-verify --wind-check
        python -m fea_toolkit.model.review model.s2k --response-spectrum
        python -m fea_toolkit.model.review model.s2k --response-spectrum \\
            --spectrum-level rare --spectrum-intensity 7 --spectrum-site-class II
        python -m fea_toolkit.model.review model.s2k --response-spectrum \\
            --rs-element-forces --rs-combination cqc --npz review.npz
        python -m fea_toolkit.model.review model.s2k --analysis --npz results.npz

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: ``0`` when the review is clean, ``1`` when
        issues were found, ``2`` on a usage/file error.
    """
    parser = argparse.ArgumentParser(
        prog="fea_toolkit.model.review",
        description="Review and check a SAP2000 / ETABS model file.",
    )
    parser.add_argument(
        "path",
        help="Path to the .s2k / .$2k / .e2k / .$et file to review.",
    )
    parser.add_argument(
        "--analysis",
        action="store_true",
        help="Run the optional OpenSees modal + linear-static pass.",
    )
    parser.add_argument(
        "--tol",
        type=float,
        default=1e-6,
        help="Coordinate / length tolerance (default: 1e-6).",
    )
    parser.add_argument(
        "--format",
        choices=("text", "markdown"),
        default="text",
        help="Report format (default: text).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Write the report to this file instead of stdout.",
    )
    parser.add_argument(
        "--tables",
        action="store_true",
        help=(
            "Expand the table-coverage section: also list the deliberately-ignored "
            "SAP2000 tables (unrecognised tables are always shown)."
        ),
    )
    parser.add_argument(
        "--num-modes",
        type=int,
        default=12,
        help="Number of modes to compute in the analysis pass (default: 12).",
    )
    parser.add_argument(
        "--max-modes",
        type=int,
        default=0,
        help="Cap the number of modal rows shown in the report (default: 0 = all).",
    )
    parser.add_argument(
        "--min-participation",
        type=float,
        default=0.0,
        metavar="PCT",
        help=(
            "Hide modes whose largest translational mass participation "
            "(max of MX/MY/MZ) is below PCT percent, and per-mode base-shear "
            "rows whose shear is below PCT percent of the direction total "
            "(default: 0 = show all)."
        ),
    )
    parser.add_argument(
        "--self-weight",
        action="store_true",
        help="Report the analytical self-weight (element weight by section).",
    )
    parser.add_argument(
        "--brace-buckling",
        action="store_true",
        help=(
            "Run the Euler brace-buckling check.  Skipped automatically when "
            "the model contains no brace sections."
        ),
    )
    parser.add_argument(
        "--k-factor",
        type=float,
        default=1.0,
        help="Effective length factor K for --brace-buckling (default: 1.0).",
    )
    parser.add_argument(
        "--num-braces",
        type=int,
        default=0,
        help="Cap the number of brace rows shown in the report (default: 0 = all).",
    )
    parser.add_argument(
        "--load-verify",
        action="store_true",
        help="Run applied-vs-reaction load verification (implies --analysis).",
    )
    parser.add_argument(
        "--wind-check",
        action="store_true",
        help="Run the wind load sanity check (implies --analysis).",
    )
    parser.add_argument(
        "--response-spectrum",
        action="store_true",
        help="Run the GB 50011 response-spectrum pass (implies --analysis).",
    )
    parser.add_argument(
        "--spectrum-level",
        choices=("frequent", "fortification", "rare"),
        default="rare",
        help="GB 50011 seismic level for --response-spectrum (default: rare).",
    )
    parser.add_argument(
        "--spectrum-intensity",
        type=int,
        choices=(6, 7, 8, 9),
        default=7,
        help="GB 50011 seismic intensity for --response-spectrum (default: 7).",
    )
    parser.add_argument(
        "--spectrum-site-class",
        choices=("I0", "I1", "II", "III", "IV"),
        default="II",
        help="GB 50011 site class for --response-spectrum (default: II).",
    )
    parser.add_argument(
        "--spectrum-acceleration",
        type=float,
        default=0.10,
        help=(
            "Peak ground acceleration (g) used for the fortification level "
            "of --response-spectrum (default: 0.10)."
        ),
    )
    parser.add_argument(
        "--spectrum-damping",
        type=float,
        default=0.05,
        help="Damping ratio for --response-spectrum (default: 0.05).",
    )
    parser.add_argument(
        "--rs-element-forces",
        action="store_true",
        help=(
            "Also record per-element response-spectrum forces in the NPZ "
            "archive (implies --response-spectrum).  Enables per-element RS "
            "force diagrams; costs an extra mode loop over every element."
        ),
    )
    parser.add_argument(
        "--rs-combination",
        choices=("cqc", "srss"),
        default="cqc",
        help="Modal combination rule for --rs-element-forces (default: cqc).",
    )
    parser.add_argument(
        "--rs-element-extraction",
        choices=("per_mode", "recorder"),
        default=None,
        help=(
            "How --rs-element-forces reads per-mode element forces.  "
            "'per_mode' (default) runs one responseSpectrumAnalysis per mode "
            "and reads each element with eleResponse; 'recorder' runs one "
            "all-modes pass behind an Element recorder.  Both give identical "
            "results; on a 1263-element model the per-mode loop is faster "
            "(0.09 s vs 0.72 s) because the recorder's text output dominates."
        ),
    )
    parser.add_argument(
        "--npz",
        default=None,
        metavar="PATH",
        help=(
            "Write a unified NPZ archive to PATH.  Without --analysis the "
            "archive contains the model geometry only; with --analysis it "
            "also contains the meshed geometry plus the modal and static "
            "results."
        ),
    )
    args = parser.parse_args(argv)

    source = Path(args.path)
    if not source.is_file():
        print(f"error: file not found: {source}", file=sys.stderr)
        return 2

    run_analysis = (
        args.analysis
        or args.load_verify
        or args.wind_check
        or args.response_spectrum
        or args.rs_element_forces
    )
    analysis_config = (
        {
            "num_modes": args.num_modes,
            "load_verify": args.load_verify,
            "wind_check": args.wind_check,
            "response_spectrum": args.response_spectrum or args.rs_element_forces,
            "spectrum": {
                "level": args.spectrum_level,
                "intensity": args.spectrum_intensity,
                "site_class": args.spectrum_site_class,
                "acceleration": args.spectrum_acceleration,
                "damping": args.spectrum_damping,
                "element_forces": args.rs_element_forces,
                "combination": args.rs_combination,
                "element_extraction": args.rs_element_extraction,
            },
        }
        if run_analysis
        else None
    )
    try:
        result = review_s2k_file(
            source,
            tol=args.tol,
            include_analysis=run_analysis,
            analysis_config=analysis_config,
            self_weight=args.self_weight,
            brace_buckling=args.brace_buckling,
            brace_k=args.k_factor,
            export_npz=args.npz,
        )
    except (OSError, ValueError) as exc:
        print(f"error: cannot review {source}: {exc}", file=sys.stderr)
        return 2
    report = (
        format_review_markdown(
            result,
            max_modes=args.max_modes,
            min_participation=args.min_participation,
            num_braces=args.num_braces,
            show_ignored_tables=args.tables,
        )
        if args.format == "markdown"
        else format_review_report(
            result,
            max_modes=args.max_modes,
            min_participation=args.min_participation,
            num_braces=args.num_braces,
            show_ignored_tables=args.tables,
        )
    )

    if args.out:
        try:
            Path(args.out).write_text(report, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {args.out}: {exc}", file=sys.stderr)
            return 2
        print(f"Report written to {args.out}")
    else:
        print(report)

    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
