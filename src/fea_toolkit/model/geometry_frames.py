"""Frame-element geometry helpers.

Element splitting, load redistribution to nodes/edges, rigid end offsets,
and their private helpers.  Re-exported by :mod:`fea_toolkit.model.geometry`.

The public helpers are **copy-on-write**: they may add entries to the dicts
they are handed (split nodes in ``nodes``, children in the element dict) and
they write a *replacement* back under an existing key when an element changes,
but they never mutate the ``FrameElement`` / ``Node`` **objects** they are
given.  That is what lets
:class:`~fea_toolkit.opensees.preprocessor.Preprocessor` share the caller's
objects instead of deep-copying the whole model — see ``docs/dev_notes.md``
→ *Copy-on-write replaces the model deepcopy*.
"""

from __future__ import annotations

import math
import warnings
from collections import defaultdict
from dataclasses import replace
from typing import Any, Optional

import numpy as np

from .geometry_core import (
    SpatialGrid,
    _segment_intersection_3d,
    compute_t_location,
    get_SAP_vecxz,
    list_interp,
    point_on_segment,
    polygon_area_3d,
)
from .openings import point_in_polygon_2d
from .sap_data import (
    AreaElement,
    AreaUniformLoad,
    FrameDistributedLoad,
    FrameElement,
    FrameEndOffset,
    Node,
)
from .tree_utils import get_root_parent


def split_elements_at_joints(
    nodes: dict[str, dict[str, float]],
    elements: dict[str, dict[str, Any]],
    assignments: dict[str, Any],
    dist_loads: dict[str, Any],
    auto_mesh: dict[str, dict[str, Any]],
    frame_dist_loads: dict[str, Any],
    tol: float = 1e-3,
    verbose: bool = False,
) -> tuple[dict[str, dict], dict[str, Any], dict[str, Any]]:
    """Split frame elements at nodes that lie on them, using spatial grid.

    Only splits if ``auto_mesh[eid].get('AtJoints')`` is True.
    Uses a :class:`SpatialGrid` with cell size auto-sized to about 1 %
    of model extent for fast bounding-box pre-filtering.

    Args:
        nodes: ``{node_id: {x, y, z}}``.
        elements: ``{elem_id: {i, j, id, ...}}``.
        assignments: ``{elem_id: section_name}`` — propagated to children.
        dist_loads: Distributed loads — split proportionally across children.
        auto_mesh: ``{elem_id: {AtJoints: bool}}``.
        frame_dist_loads: Legacy parameter (unused, kept for signature compat).
        tol: Perpendicular-distance tolerance for a joint lying on a member, in
            model length units (default ``1e-3``).
        verbose: Print progress if True.

    Returns:
        ``(new_elements, new_assignments, new_dist_loads)`` tuple with
        parent-child tracking and redistributed loads.
    """
    if not elements:
        return elements, assignments, dist_loads

    # Build spatial grid of all nodes
    node_coords = {nid: (nd["x"], nd["y"], nd["z"]) for nid, nd in nodes.items()}
    # Estimate grid cell size as 1% of model extent
    all_coords = np.array(list(node_coords.values()))
    extent = np.max(all_coords, axis=0) - np.min(all_coords, axis=0)
    cell_size = max(1.0, np.mean(extent) / 100.0)
    grid = SpatialGrid(cell_size)
    for nid, coord in node_coords.items():
        grid.add_point(nid, coord)

    new_elements = {}
    new_assignments = {}
    new_dist_loads = {}
    # Determine next element ID (assuming numeric IDs)
    existing_ids = [
        int(e.get("id", 0)) for e in elements.values() if str(e.get("id", "0")).isdigit()
    ]
    next_id = max(existing_ids) + 1 if existing_ids else 1

    for eid, el in elements.items():
        mesh_flag = auto_mesh.get(eid, {}).get("AtJoints", False)
        if not mesh_flag:
            # Keep as is
            new_elements[eid] = el
            if eid in assignments:
                new_assignments[eid] = assignments[eid]
            if eid in dist_loads:
                new_dist_loads[eid] = dist_loads[eid]
            continue

        a = np.array(node_coords[el["i"]])
        b = np.array(node_coords[el["j"]])
        # Bounding box enlarged by tol
        mins = np.minimum(a, b) - tol
        maxs = np.maximum(a, b) + tol
        candidates = grid.points_in_bbox(tuple(mins), tuple(maxs))

        ab = b - a
        length_sq = float(np.dot(ab, ab))
        intermediate = []
        for nid, coord in candidates:
            if nid == el["i"] or nid == el["j"]:
                continue
            if point_on_segment(coord, a, b, tol):
                # Un-clamped projection within the member endpoints — exclude a
                # candidate that overhangs an end (``point_on_segment`` admits a
                # ``tol``-scaled overhang, and admitting it would fabricate a
                # zero-length child at the clamp).
                if length_sq > 0.0:
                    t_raw = float(np.dot(np.asarray(coord) - a, ab) / length_sq)
                    if t_raw < 0.0 or t_raw > 1.0:
                        continue
                intermediate.append((nid, coord))

        if not intermediate:
            new_elements[eid] = el
            if eid in assignments:
                new_assignments[eid] = assignments[eid]
            if eid in dist_loads:
                new_dist_loads[eid] = dist_loads[eid]
            continue

        # Sort by distance from a
        def dist_from_a(item, a=a):
            coord = item[1]
            return math.hypot(coord[0] - a[0], coord[1] - a[1], coord[2] - a[2])

        intermediate.sort(key=dist_from_a)
        ordered_nodes = [el["i"]] + [nid for nid, _ in intermediate] + [el["j"]]

        for k in range(len(ordered_nodes) - 1):
            new_eid = f"{eid}-{k}"
            new_el_id = next_id
            next_id += 1
            new_el = el.copy()
            new_el["id"] = new_el_id
            new_el["i"] = ordered_nodes[k]
            new_el["j"] = ordered_nodes[k + 1]
            new_elements[new_eid] = new_el
            # Propagate assignments and loads
            if eid in assignments:
                new_assignments[new_eid] = assignments[eid]
            if eid in dist_loads:
                new_dist_loads[new_eid] = dist_loads[eid]

    if verbose:
        print(f"split_elements_at_joints: {len(elements)} → {len(new_elements)} elements")
    return new_elements, new_assignments, new_dist_loads


def trapezoidal_force_split(
    f_data: tuple[tuple[float, float], tuple[float, float]], t_values: list[float]
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Splits TRAPF data based on t-parameters -
    returns (n + 1) values for a set of n t-parameters

    Args:
        f_data (_type_): ((RDSTART, FSTART), (RDEND, FEND))
        t_values (_type_): t-parameters

    Returns:
        _type_: Collections of tuples ((RDSTART, FSTART), (RDEND, FEND))
        based on the t-parameters

    Examples:
        >> f_data = ((0.2, 1.2), (0.8, 5.1))
        >> t_values = [0.1, 0.5, 0.75, 0.95]
        >> trapf_split(f_data, t_values)
        [((0, 0), (1, 0)), ((0.25, 1.2), (1, 3.1499999999999995)), ((0, 3.1499999999999995), (1, 4.7749999999999995)), ((0, 4.7749999999999995), (0.2500000000000003, 5.1)), ((0, 0), (1, 0))]
    """
    tt, ff = zip(*f_data)
    # print(tt,ff)
    t_values = sorted({0, *t_values, 1.0})
    f_values = [list_interp(t, tt, ff) for t in t_values]
    # print(f_values, '**')
    data_list = []
    for t1, t2, f1, f2 in zip(t_values[:-1], t_values[1:], f_values[:-1], f_values[1:]):
        # print(t1, t2, f1, f2)
        if f1 == 0 and f2 != 0:  # left transition
            dt = (tt[0] - t1) / (t2 - t1)
            data_list.append(((dt, ff[0]), (1, f2)))
        elif f1 != 0 and f2 == 0:  # right transition
            dt = (tt[1] - t1) / (t2 - t1)
            data_list.append(((0, f1), (dt, ff[1])))
        elif f1 != 0 and f2 != 0:
            data_list.append(((0, f1), (1, f2)))
        elif f1 == 0 and f2 == 0 and t1 < tt[0] and t2 > tt[1]:
            dt1 = (tt[0] - t1) / (t2 - t1)
            dt2 = (tt[1] - t1) / (t2 - t1)
            data_list.append(((dt1, ff[0]), (dt2, ff[1])))
        elif f1 == 0 and f2 == 0:
            data_list.append(((0, 0), (1, 0)))
    return data_list


def _flexible_interval(
    a: Any,
    b: Any,
    end_i: float,
    end_j: float,
) -> tuple[float, float]:
    """Return the flexible (elastic) parametric span ``(t_i, t_j)`` of a frame.

    Longitudinal end offsets shorten the elastic portion to
    ``[end_i/L, 1 - end_j/L]`` along the reference line ``a → b``.  Points
    outside this interval lie inside the rigid end zones and must not split the
    flexible member.  Returns the interval clamped to ``[0, 1]``; when the
    offsets consume the whole member the interval is inverted (``t_i > t_j``)
    and every split point must be omitted.
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    length = float(np.linalg.norm(b - a))
    if length < 1e-12:
        return 0.0, 1.0
    t_i = min(1.0, max(0.0, end_i) / length)
    t_j = max(0.0, min(1.0, 1.0 - max(0.0, end_j) / length))
    return t_i, t_j


def _warn_split_in_rigid_zone(
    elem_id: str,
    t: float,
    end_i: float,
    end_j: float,
    what: str,
) -> None:
    """Warn that a split point was omitted because it lies in a rigid end zone."""
    warnings.warn(
        f"Frame {elem_id!r}: {what} at t={t:.3g} falls inside the rigid end zone "
        f"(end_i={end_i:g}, end_j={end_j:g}); the split is omitted.",
        UserWarning,
        stacklevel=3,
    )


def _warn_nonuniform_load_over_flexible_length(
    elem_id: str,
    end_i: float,
    end_j: float,
) -> None:
    """Warn that a non-uniform load on an offset member is redistributed over
    the full reference length rather than the flexible length."""
    warnings.warn(
        f"Frame {elem_id!r}: a non-uniform distributed load is redistributed "
        f"relative to the full reference length, but the member's end offsets "
        f"(end_i={end_i:g}, end_j={end_j:g}) apply eleLoad over the flexible "
        f"length; the child load intensities may be mis-scaled.",
        UserWarning,
        stacklevel=3,
    )


def split_elements(
    nodes: dict[str, Node],
    elements: dict[str, FrameElement],
    assignments: dict[str, str],
    dist_loads: list[FrameDistributedLoad],
    auto_mesh: dict[str, dict[str, Any]],
    tol: float = 1e-3,
    verbose: bool = False,
    frame_end_offsets: Optional[dict[str, FrameEndOffset]] = None,
) -> tuple[dict[str, FrameElement], dict[str, str], list[FrameDistributedLoad]]:
    """Split elements at joints (if AtJoints=True) and/or frame-frame
    intersections (if AtFrames=True), then redistribute distributed loads.

    Uses a :class:`SpatialGrid` (default cell_size=1.0) for fast
    broad-phase filtering of candidate nodes during the AtJoints pass.

    The two flags are **independent** — see the truth table:

    ========== ========== ==============================================
    AtJoints   AtFrames   Splits at
    ========== ========== ==============================================
    ``True``   ``False``  Existing joint nodes on the element
    ``False``  ``True``   Frame-frame intersections (new or reused
                          ``split_n_*`` / joint nodes)
    ``True``   ``True``   Both — joints AND frame intersections
    ``False``  ``False``  No splitting
    ========== ========== ==============================================

    When *AtJoints* is ``False`` and *AtFrames* is ``True``, only nodes
    whose ``node_id`` is in the tracked AtFrames set (either newly created
    ``split_n_*`` nodes **or** existing joint nodes whose coordinates
    coincide with an AtFrames intersection) are accepted as split points.

    New ``Node`` objects created at frame-frame intersections use unique
    ``node_id`` (``split_n_N``) and ``node_tag`` values.  These are added
    to the *nodes* dict in-place.  Callers must ensure corresponding
    ``ops.node()`` calls are made in the OpenSees model.

    Storey-level splitting (splitting at identified storey elevations)
    is logically separate and would be controlled by a distinct config
    option such as ``split_at_storeys``.

    Args:
        nodes: ``{node_id: Node}`` — may be extended with new
            ``split_n_*`` nodes created at frame-frame intersections.
        elements: ``{elem_id: FrameElement}`` — inactive parents and
            new children returned.
        assignments: ``{elem_id: section_name}``.
        dist_loads: Distributed loads to redistribute across children.
        auto_mesh: ``{elem_id: {AtJoints: bool, AtFrames: bool}}``.
        tol: Perpendicular-distance tolerance for a joint lying on a member, in
            model length units (default ``1e-3``).
        verbose: Print progress.
        frame_end_offsets: Optional ``{elem_id: FrameEndOffset}`` of parsed
            longitudinal/lateral end offsets.  Longitudinal offsets shorten the
            flexible span, so a split point (joint or frame intersection) that
            falls inside a rigid end zone is omitted with a warning rather than
            splitting the rigid region.

    Returns:
        ``(new_elements, new_assignments, new_dist_loads)`` with parent-
        child tracking and redistributed loads.

    Examples:
        >>> new_elems, new_assign, new_loads = split_elements(
        ...     nodes, elements, assignments, dist_loads,
        ...     auto_mesh={"B1": {"AtJoints": True, "AtFrames": True}},
        ... )
    """
    # Build node coords dict

    node_coords = {nid: (node.x, node.y, node.z) for nid, node in nodes.items()}
    # Create spatial grid (default cell_size=1.0) for fast broad-phase
    # pre-filtering of candidate nodes.  Auto-sizing based on model
    # extent could be added here for very large models (see
    # split_elements_at_joints for the pattern).
    grid = SpatialGrid()
    for nid, coord in node_coords.items():
        grid.add_point(nid, coord)

    # ---- AtFrames: find frame-frame intersections and create new nodes ----
    # Collect elements that want frame-frame splitting
    at_frames_ids = [
        eid for eid, el in elements.items() if auto_mesh.get(eid, {}).get("AtFrames", False)
    ]
    # Track all node IDs involved in AtFrames (created or reused)
    at_frames_nodes: set = set()

    if at_frames_ids:
        # Determine next node ID and tag for new split nodes
        existing_ids = set(nodes.keys())
        next_node_tag = max((nd.node_tag for nd in nodes.values()), default=0) + 1
        next_node_num = 1
        while f"split_n_{next_node_num}" in existing_ids:
            next_node_num += 1

        # Build array of endpoints for all AtFrames elements
        at_frames_elems = [(eid, el) for eid, el in elements.items() if eid in at_frames_ids]

        # Precompute 3D bounding boxes for broad-phase filtering
        _elem_bbox: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for eid, el in at_frames_elems:
            pa = node_coords[el.node_i]
            pb = node_coords[el.node_j]
            _elem_bbox[eid] = (
                np.array([min(pa[0], pb[0]), min(pa[1], pb[1]), min(pa[2], pb[2])]),
                np.array([max(pa[0], pb[0]), max(pa[1], pb[1]), max(pa[2], pb[2])]),
            )

        _bbox_tol = tol  # expand bounding boxes slightly for robustness

        for i in range(len(at_frames_elems)):
            eid_a, el_a = at_frames_elems[i]
            a = np.array(node_coords[el_a.node_i])
            b = np.array(node_coords[el_a.node_j])
            if np.linalg.norm(b - a) < 1e-12:
                continue
            bbox_a_min, bbox_a_max = _elem_bbox[eid_a]
            for j in range(i + 1, len(at_frames_elems)):
                eid_b, el_b = at_frames_elems[j]
                # Broad-phase: skip if bounding boxes do not overlap
                bbox_b_min, bbox_b_max = _elem_bbox[eid_b]
                if np.any(bbox_a_max + _bbox_tol < bbox_b_min - _bbox_tol) or np.any(
                    bbox_b_max + _bbox_tol < bbox_a_min - _bbox_tol
                ):
                    continue
                c = np.array(node_coords[el_b.node_i])
                d = np.array(node_coords[el_b.node_j])
                if np.linalg.norm(d - c) < 1e-12:
                    continue
                # Skip if they share a node (already joined)
                node_ids_a = {el_a.node_i, el_a.node_j}
                node_ids_b = {el_b.node_i, el_b.node_j}
                if node_ids_a & node_ids_b:
                    continue
                p, s, t = _segment_intersection_3d(a, b, c, d, tol=tol)
                if p is None:
                    continue
                # Dimensionless tolerance for each member (physical ``tol`` ÷ its
                # own length), so the endpoint / rigid-zone / t-dedup checks are
                # scale-free; the coordinate-based node-reuse check below stays
                # a physical distance in model length units.
                len_a = float(np.linalg.norm(b - a))
                len_b = float(np.linalg.norm(d - c))
                tol_a = tol / len_a if len_a > 0.0 else tol
                tol_b = tol / len_b if len_b > 0.0 else tol

                split_a = tol_a < s < 1 - tol_a
                split_b = tol_b < t < 1 - tol_b
                # Omit splits that land inside a rigid end zone — the rigid
                # offset already bridges that region, so there is no flexible
                # material there to split (and a child spanning only the rigid
                # zone would receive a ``-jntOffset`` longer than itself).
                if split_a:
                    off_a = (frame_end_offsets or {}).get(eid_a)
                    if off_a is not None and (off_a.end_i > 0.0 or off_a.end_j > 0.0):
                        t_i, t_j = _flexible_interval(a, b, off_a.end_i, off_a.end_j)
                        if not (t_i + tol_a < s < t_j - tol_a):
                            split_a = False
                            _warn_split_in_rigid_zone(
                                eid_a, s, off_a.end_i, off_a.end_j, "frame intersection"
                            )
                if split_b:
                    off_b = (frame_end_offsets or {}).get(eid_b)
                    if off_b is not None and (off_b.end_i > 0.0 or off_b.end_j > 0.0):
                        t_i, t_j = _flexible_interval(c, d, off_b.end_i, off_b.end_j)
                        if not (t_i + tol_b < t < t_j - tol_b):
                            split_b = False
                            _warn_split_in_rigid_zone(
                                eid_b, t, off_b.end_i, off_b.end_j, "frame intersection"
                            )
                if not split_a and not split_b:
                    continue

                # Reuse any existing node at this location (joint or split_n_).
                # The match is a physical distance in model length units, so the
                # raw ``tol`` is used — never scaled by member length.
                used_nid = None
                mins = (float(p[0]) - tol, float(p[1]) - tol, float(p[2]) - tol)
                maxs = (float(p[0]) + tol, float(p[1]) + tol, float(p[2]) + tol)
                for nid_check, coord in grid.points_in_bbox(mins, maxs):
                    dist = math.hypot(
                        coord[0] - float(p[0]),
                        coord[1] - float(p[1]),
                        coord[2] - float(p[2]),
                    )
                    if dist <= tol:
                        used_nid = nid_check
                        break
                if used_nid is None:
                    # Create a new node at the intersection
                    used_nid = f"split_n_{next_node_num}"
                    next_node_num += 1
                    new_node = Node(
                        node_id=used_nid,
                        node_tag=next_node_tag,
                        x=float(p[0]),
                        y=float(p[1]),
                        z=float(p[2]),
                    )
                    next_node_tag += 1
                    nodes[used_nid] = new_node
                    node_coords[used_nid] = (float(p[0]), float(p[1]), float(p[2]))
                    grid.add_point(used_nid, (float(p[0]), float(p[1]), float(p[2])))
                at_frames_nodes.add(used_nid)

                # If element A needs splitting, record the intermediate node
                # Record t-location with tolerance-based dedup
                # (set() only catches exact duplicates)
                if split_a:
                    merged = [*list(el_a.t_locations), s]
                    merged.sort()
                    deduped = []
                    prev = None
                    for val in merged:
                        if prev is None or abs(val - prev) > tol_a:
                            deduped.append(val)
                        prev = val
                    # Copy-on-write: replace instead of assigning, so the
                    # caller's element is never mutated.  The local snapshot
                    # list is updated too, so a later (i, j) pair accumulates
                    # its split location on the new object.
                    el_a = replace(el_a, t_locations=deduped)
                    elements[eid_a] = el_a
                    at_frames_elems[i] = (eid_a, el_a)
                if split_b:
                    merged = [*list(el_b.t_locations), t]
                    merged.sort()
                    deduped = []
                    prev = None
                    for val in merged:
                        if prev is None or abs(val - prev) > tol_b:
                            deduped.append(val)
                        prev = val
                    # Copy-on-write: replace instead of assigning (see above).
                    el_b = replace(el_b, t_locations=deduped)
                    elements[eid_b] = el_b
                    at_frames_elems[j] = (eid_b, el_b)

    new_elements = {}
    new_assignments = {}
    new_dist_loads = []  # will hold new loads for child elements
    next_tag = max((elem.elem_tag for elem in elements.values()), default=0) + 1

    for eid, el in elements.items():
        # Check if auto-mesh and AtJoints is True, or has AtFrames t_locations
        mesh_flag = auto_mesh.get(eid, {}).get("AtJoints", False) or bool(el.t_locations)
        if not mesh_flag:
            # No splitting
            new_elements[eid] = el
            if eid in assignments:
                new_assignments[eid] = assignments[eid]
            # Keep original loads unchanged
            for ld in dist_loads:
                if ld.frame_id == eid:
                    new_dist_loads.append(ld)
            continue

        a = np.array(node_coords[el.node_i])
        b = np.array(node_coords[el.node_j])
        length = float(np.linalg.norm(b - a))

        if length < 1e-12:
            # Zero‑length element – keep as is
            new_elements[eid] = el
            if eid in assignments:
                new_assignments[eid] = assignments[eid]
            continue

        # Dimensionless tolerance (physical ``tol`` ÷ member length) for the
        # parametric endpoint / rigid-zone / dedup checks below.
        t_tol = tol / length if length > 0.0 else tol

        # Find intermediate nodes
        mins = np.minimum(a, b) - tol
        maxs = np.maximum(a, b) + tol
        candidates = grid.points_in_bbox(tuple(mins), tuple(maxs))
        intermediate = []
        at_joints = auto_mesh.get(eid, {}).get("AtJoints", False)
        off = (frame_end_offsets or {}).get(eid)
        end_i = off.end_i if off is not None else 0.0
        end_j = off.end_j if off is not None else 0.0
        has_rigid_zone = off is not None and (end_i > 0.0 or end_j > 0.0)
        t_i, t_j = _flexible_interval(a, b, end_i, end_j)
        ab = b - a
        length_sq = float(np.dot(ab, ab))
        for nid, coord in candidates:
            if nid in (el.node_i, el.node_j):
                continue
            if point_on_segment(coord, a, b, tol):
                # If AtJoints is False, only split at AtFrames-tracked nodes
                if not at_joints and nid not in at_frames_nodes:
                    continue
                # Un-clamped projection: exclude a candidate whose projection
                # overhangs the member endpoints (``point_on_segment`` admits a
                # ``tol``-scaled overhang and ``compute_t_location`` would clamp
                # it to 0/1, fabricating a zero-length child).  An interior
                # off-axis joint stays eligible.
                t_raw = float(np.dot(np.asarray(coord) - a, ab) / length_sq)
                if t_raw < 0.0 or t_raw > 1.0:
                    continue
                t = compute_t_location(coord, a, b)
                # Exclude a joint projected at a frame endpoint (``t`` at the
                # boundary): a coincident endpoint node is handled by node
                # merging/tying upstream, never a zero-length child here.  This
                # mirrors the AtFrames guard's strictly-interior boundary.
                if t <= t_tol or t >= 1.0 - t_tol:
                    continue
                # Omit splits inside a rigid end zone (see the AtFrames note).
                if has_rigid_zone and not (t_i + t_tol < t < t_j - t_tol):
                    _warn_split_in_rigid_zone(eid, t, end_i, end_j, f"joint {nid!r}")
                    continue
                intermediate.append((nid, t))
        if not intermediate:
            # no split
            new_elements[eid] = el
            if eid in assignments:
                new_assignments[eid] = assignments[eid]
            for ld in dist_loads:
                if ld.frame_id == eid:
                    new_dist_loads.append(ld)
            continue

        # Sort intermediate by t, then deduplicate *coincident* nodes — a node
        # at the same location, not merely the same parametric station.  Two
        # distinct joints connected to attached frames that happen to project
        # to nearly the same ``t`` must both survive, or the dropped node's
        # frame reference goes stale.
        intermediate.sort(key=lambda x: x[1])
        deduped = []
        prev_t = None
        prev_coord = None
        for nid, t in intermediate:
            coord = node_coords[nid]
            if (
                prev_t is not None
                and prev_coord is not None
                and abs(t - prev_t) <= t_tol
                and math.hypot(
                    coord[0] - prev_coord[0],
                    coord[1] - prev_coord[1],
                    coord[2] - prev_coord[2],
                )
                <= tol
            ):
                continue  # a coincident duplicate of the retained node
            deduped.append((nid, t))
            prev_t = t
            prev_coord = coord
        intermediate = deduped

        t_locs = [t for _, t in intermediate]
        node_list = [el.node_i] + [nid for nid, _ in intermediate] + [el.node_j]

        # Mark the original inactive — on a *copy*: ``replace`` gives the
        # marked parent fresh ``t_locations`` / ``child_ids`` lists, so the
        # caller's element (possibly the user's SAPModelData) stays untouched
        # while the loop below can still append its children to ``parent``.
        parent = replace(el, inactive=True, t_locations=t_locs, child_ids=[])
        new_elements[eid] = parent
        # Keep assignment on parent (for possible later use)
        if eid in assignments:
            new_assignments[eid] = assignments[eid]

        # Create child elements
        child_elements = []
        for k in range(len(node_list) - 1):
            child_id = f"{eid}-{k}"
            child_tag = next_tag
            next_tag += 1
            child = FrameElement(
                elem_id=child_id,
                elem_tag=child_tag,
                node_i=node_list[k],
                node_j=node_list[k + 1],
                angle=parent.angle,
                parent_id=eid,
                inactive=False,
            )
            new_elements[child_id] = child
            new_assignments[child_id] = assignments.get(eid, "")
            parent.child_ids.append(child_id)
            child_elements.append(child)

        # Now split distributed loads on this element — retaining the authored
        # load (inactive) alongside the child loads so a collapsed view can
        # draw the original span and audit can trace child → source.
        elem_loads = [ld for ld in dist_loads if ld.frame_id == eid]
        # A member with longitudinal end offsets applies ``eleLoad`` over its
        # *flexible* length (between the ``-jntOffset`` faces), but the
        # redistribution below positions each load relative to the full
        # reference line.  For a uniform load this is harmless (constant
        # intensity); for a non-uniform load the child intensities are
        # mis-scaled, so warn.
        if has_rigid_zone and any(abs(ld.val_a - ld.val_b) > 1e-12 for ld in elem_loads):
            _warn_nonuniform_load_over_flexible_length(eid, end_i, end_j)
        for idx, ld in enumerate(elem_loads):
            if abs(ld.val_a) < 1e-12 and abs(ld.val_b) < 1e-12:
                continue  # a zero load contributes nothing — drop, as before
            lid = f"{eid}:{idx}"
            new_dist_loads.append(replace(ld, load_id=lid, inactive=True))

            # Compute global fractions for load start/end
            t_a = ld.dist_a / length if length > 0 else 0.0
            t_b = ld.dist_b / length if length > 0 else 1.0
            t_a = max(0.0, min(1.0, t_a))
            t_b = max(0.0, min(1.0, t_b))

            f_data = ((t_a, ld.val_a), (t_b, ld.val_b))
            segments = trapezoidal_force_split(f_data, t_locs)

            for seg_idx, child in enumerate(child_elements):
                if seg_idx >= len(segments):
                    break
                seg = segments[seg_idx]
                ((t_start_local, f_start), (t_end_local, f_end)) = seg
                if abs(f_start) < 1e-12 and abs(f_end) < 1e-12:
                    continue

                child_len = float(
                    np.linalg.norm(
                        np.array(node_coords[child.node_j]) - np.array(node_coords[child.node_i])
                    )
                )
                child_dist_a = t_start_local * child_len
                child_dist_b = t_end_local * child_len
                shape = "Uniform" if abs(f_start - f_end) < 1e-6 else "Linear"

                child_load = FrameDistributedLoad(
                    pattern=ld.pattern,
                    frame_id=child.elem_id,
                    direction=ld.direction,
                    load_type=ld.load_type,
                    shape=shape,
                    val_a=f_start,
                    val_b=f_end,
                    rdist_a=t_start_local,
                    rdist_b=t_end_local,
                    dist_a=child_dist_a,
                    dist_b=child_dist_b,
                    parent_load_id=lid,
                )
                new_dist_loads.append(child_load)

    if verbose:
        print(f"split_elements: {len(elements)} elements → {len(new_elements)} elements")
        print(f"  {len(dist_loads)} loads → {len(new_dist_loads)} loads")
    return new_elements, new_assignments, new_dist_loads


def child_length(child, node_coords):
    a = np.array(node_coords[child.node_i])
    b = np.array(node_coords[child.node_j])
    return np.linalg.norm(b - a)


def span_load_local_intensities(
    load: FrameDistributedLoad,
    vec_x: np.ndarray,
    vec_y: np.ndarray,
    vec_z: np.ndarray,
) -> dict[str, float]:
    """Project a :class:`FrameDistributedLoad` onto the element's local axes.

    The single source of truth for turning a SAP2000 distributed-load
    ``direction`` into local intensities: global directions (``Gravity`` /
    ``X`` / ``Y`` / ``Z``) are projected onto ``(vec_x, vec_y, vec_z)`` by dot
    products, and the parser-normalised local spellings (``LocalX`` /
    ``LocalY`` / ``LocalZ``) are the local 1/2/3 components as-is.  The span is
    clamped to ``[0, 1]``.

    The returned ``a``/``b`` span and ``wx_*`` / ``wy_*`` / ``wz_*`` trapezoid
    are exactly the ``span_loads`` entry that
    :func:`member_force_at_t` consumes, so a writer records them verbatim and a
    reader reconstructs the interior force without re-deriving the projection.

    Args:
        load: The distributed load definition.
        vec_x: Unit local x axis (along the member, i→j).
        vec_y: Unit local y axis.
        vec_z: Unit local z axis.

    Returns:
        ``{"a", "b", "wx_a", "wy_a", "wz_a", "wx_b", "wy_b", "wz_b"}`` — the
        clamped parametric span and the local intensities (force/length) at
        each end, **unscaled** (the caller applies any pattern factor).
    """
    direction = (load.direction or "").strip()
    if direction == "Gravity":
        global_dir = np.array([0.0, 0.0, -1.0])
    elif direction == "X":
        global_dir = np.array([1.0, 0.0, 0.0])
    elif direction == "Y":
        global_dir = np.array([0.0, 1.0, 0.0])
    elif direction == "Z":
        global_dir = np.array([0.0, 0.0, 1.0])
    else:
        global_dir = np.array([0.0, 0.0, -1.0])

    if direction == "LocalX":
        local_dir = np.array([1.0, 0.0, 0.0])
    elif direction == "LocalY":
        local_dir = np.array([0.0, 1.0, 0.0])
    elif direction == "LocalZ":
        local_dir = np.array([0.0, 0.0, 1.0])
    else:
        local_dir = np.array(
            [
                float(np.dot(global_dir, vec_x)),
                float(np.dot(global_dir, vec_y)),
                float(np.dot(global_dir, vec_z)),
            ]
        )

    va = float(load.val_a)
    vb = float(load.val_b)
    ldx, ldy, ldz = (float(c) for c in local_dir)
    return {
        "a": max(0.0, min(1.0, float(load.rdist_a))),
        "b": max(0.0, min(1.0, float(load.rdist_b))),
        "wx_a": va * ldx,
        "wy_a": va * ldy,
        "wz_a": va * ldz,
        "wx_b": vb * ldx,
        "wy_b": vb * ldy,
        "wz_b": vb * ldz,
    }


def beam_load_to_nodal_loads(
    load: FrameDistributedLoad,
    elem: FrameElement,
    node_coords: dict[str, tuple[float, float, float]],
    length: float,
) -> dict[str, dict[str, float]]:
    """Convert a distributed beam load into statically equivalent nodal loads.

    Used as a fallback where ``eleLoad`` cannot be applied directly: geometric
    transformations that do **not** support ``eleLoad`` (notably
    ``Corotational`` in 3D, per the OpenSees documentation) and
    ``dispBeamColumn`` elements, which silently drop partial-span
    ``-beamUniform`` loads.  The load is projected onto the element's local
    axes — global directions (``Gravity``/``X``/``Y``/``Z``) through the
    local-axis transform, and the parser-normalised local spellings
    (``LocalX``/``LocalY``/``LocalZ``) as-is — and the fixed-end forces are
    computed assuming a prismatic beam.

    Args:
        load: The distributed load definition.
        elem: The frame element the load acts on.
        node_coords: ``{node_id: (x, y, z)}`` dict for both end nodes.
        length: Element length (in model length units).

    Returns:
        A dict ``{"i": {fx, fy, fz, mx, my, mz}, "j": {fx, fy, fz, mx, my, mz}}``
        with the equivalent nodal forces at each end, expressed in **global**
        coordinates so they can be applied via :func:`openseespy.opensees.load`,
        plus ``"i_local"`` / ``"j_local"`` — the same consistent load vectors in
        the element **local** frame as ``(N, Vy, Vz, T, My, Mz)`` 6-tuples (the
        ``fe_*`` entries :func:`member_force_at_t` subtracts to reconstruct a
        nodalised load's interior force).
    """
    a = np.array(node_coords[elem.node_i])
    b = np.array(node_coords[elem.node_j])
    vec_x = (b - a) / length
    # Build local axes
    vec_x_norm = vec_x
    vecxz = get_SAP_vecxz(vec_x_norm, elem.angle)
    vec_z = vecxz / np.linalg.norm(vecxz)
    vec_y = np.cross(vec_z, vec_x_norm)
    vec_y = vec_y / np.linalg.norm(vec_y)

    # Project the load onto the local axes (single source of truth shared with
    # the OpenSees builder) and read the clamped partial-span parameters.
    sl = span_load_local_intensities(load, vec_x, vec_y, vec_z)
    wx_a, wy_a, wz_a = sl["wx_a"], sl["wy_a"], sl["wz_a"]
    wx_b, wy_b, wz_b = sl["wx_b"], sl["wy_b"], sl["wz_b"]
    aL, bL = sl["a"], sl["b"]
    L = length

    # --- Fixed-end forces for a trapezoidal load on a prismatic beam ---
    # Reference:  Gere & Timoshenko, "Mechanics of Materials"
    #
    # Decompose into: uniform(w_start) + triangular(w_tri)
    #   w_tri = w_end - w_start       — linearly varying part (triangular)
    #
    # For uniform load w_start over [aL, bL]:
    #   V_i += w_start * span * L * (1 - (aL + bL) / 2)
    #   V_j += w_start * span * L * (aL + bL) / 2
    #   M_i += w_start * (span * L)² / 12
    #   M_j -= w_start * (span * L)² / 12
    #
    # For triangular load w_tri (0 at aL, w_tri at bL):
    #   V_i += w_tri * span * L / 2 * (1 - (2*aL + bL) / 3)
    #   V_j += w_tri * span * L / 2 * (2*aL + bL) / 3
    #   M_i += w_tri * (span * L)² / 30
    #   M_j -= w_tri * (span * L)² / 20

    def fixed_end_forces(
        w_start: float, w_end: float, a_frac: float, b_frac: float, L_total: float
    ) -> tuple[float, float, float, float]:
        """Return (V_i, V_j, M_i, M_j) for one load component.

        Decomposes a trapezoid into a uniform part (``w_start``) plus a
        triangular part (0 → ``w_tri``) and computes fixed-end forces
        using standard beam formulae.
        """
        s = b_frac - a_frac
        if s < 1e-12 or (abs(w_start) < 1e-12 and abs(w_end) < 1e-12):
            return (0.0, 0.0, 0.0, 0.0)

        sL = s * L_total  # loaded length
        centre = (a_frac + b_frac) * 0.5  # mid-point of loaded region

        # --- Uniform part (w_start over the full loaded span) ---
        # Using w_start (not the value closer to zero) is required so the
        # decomposition reconstructs the trapezoid exactly:
        #   w(a_frac) = w_start + 0      = w_start
        #   w(b_frac) = w_start + w_tri  = w_end
        # The "closer to zero" choice breaks this for decreasing loads
        # (e.g. 10 -> 4 would decompose to 4 + (-6) and reconstruct
        # 10 -> -2).
        V_i_uni = w_start * sL * (1.0 - centre)
        V_j_uni = w_start * sL * centre
        M_i_uni = w_start * sL * sL / 12.0
        M_j_uni = -w_start * sL * sL / 12.0

        # --- Triangular part (0 at a_frac, w_tri at b_frac) ---
        w_tri = w_end - w_start
        if abs(w_tri) > 1e-12:
            F_tri = 0.5 * w_tri * sL  # total triangular force
            # Centroid of triangle from node i: (a_frac + 2*s/3) * L
            c_tri = a_frac + 2.0 * s / 3.0
            V_i_tri = F_tri * (1.0 - c_tri)
            V_j_tri = F_tri * c_tri
            # Fixed-end moment for triangular load on [0, sL]:
            #   M_i = w_tri * sL^2 / 30
            #   M_j = -w_tri * sL^2 / 20
            M_i_tri = w_tri * sL * sL / 30.0
            M_j_tri = -w_tri * sL * sL / 20.0
        else:
            V_i_tri = V_j_tri = M_i_tri = M_j_tri = 0.0

        return (V_i_uni + V_i_tri, V_j_uni + V_j_tri, M_i_uni + M_i_tri, M_j_uni + M_j_tri)

    # Compute local fixed-end forces for each direction.
    # wy (local y) → shear in y, moment about local z.
    # wz (local z) → shear in z, moment about local y.
    # wx (axial)   → axial force, no moment.
    Viy, Vjy, Miz, Mjz = fixed_end_forces(wy_a, wy_b, aL, bL, L)
    Viz, Vjz, Miy, Mjy = fixed_end_forces(wz_a, wz_b, aL, bL, L)
    Vix, Vjx, _, _ = fixed_end_forces(wx_a, wx_b, aL, bL, L)

    # Transform local forces back to global coordinates
    T = np.column_stack([vec_x, vec_y, vec_z])  # local-to-global transform

    f_i_local = np.array([Vix, Viy, Viz])
    m_i_local = np.array([0.0, Miy, Miz])  # wx (axial) → no moment
    f_j_local = np.array([Vjx, Vjy, Vjz])
    m_j_local = np.array([0.0, Mjy, Mjz])

    f_i_global = T @ f_i_local
    m_i_global = T @ m_i_local
    f_j_global = T @ f_j_local
    m_j_global = T @ m_j_local

    return {
        "i": {
            "fx": f_i_global[0],
            "fy": f_i_global[1],
            "fz": f_i_global[2],
            "mx": m_i_global[0],
            "my": m_i_global[1],
            "mz": m_i_global[2],
        },
        "j": {
            "fx": f_j_global[0],
            "fy": f_j_global[1],
            "fz": f_j_global[2],
            "mx": m_j_global[0],
            "my": m_j_global[1],
            "mz": m_j_global[2],
        },
        # Local (element-frame) consistent load vectors — the ``fe_*`` entries
        # :func:`member_force_at_t` subtracts so a nodalised load can still be
        # reconstructed.  ``(N, Vy, Vz, T, My, Mz)`` per end.
        "i_local": (Vix, Viy, Viz, 0.0, Miy, Miz),
        "j_local": (Vjx, Vjy, Vjz, 0.0, Mjy, Mjz),
    }


def _trapezoid_integrals(
    wa: float,
    wb: float,
    span: float,
    a: float,
    a_eff: float,
    b_eff: float,
    ts: float,
) -> tuple[float, float]:
    """Closed-form ``(∫w dt, ∫w(t−ts) dt)`` of a trapezoid over ``[a_eff, b_eff]``.

    The intensity is ``w(t) = wa + slope·(t − a)`` over ``[a, b]``
    (``slope = (wb − wa) / span``); only the part inside ``[a_eff, b_eff]``
    (``a ≤ a_eff < b_eff ≤ b``) is integrated.  The second moment is taken about
    the section at parametric ``ts``.
    """
    u1 = a_eff - a
    u2 = b_eff - a
    d = u2 - u1
    slope = (wb - wa) / span
    i1 = wa * d + slope * (u2 * u2 - u1 * u1) / 2.0
    c = a - ts
    i2 = wa * c * d + (wa + slope * c) * (u2 * u2 - u1 * u1) / 2.0 + slope * (u2**3 - u1**3) / 3.0
    return i1, i2


def _gauss_legendre(f, a: float, b: float, n: int = 6) -> float:
    """Gauss-Legendre quadrature of a scalar callable *f* over ``[a, b]``.

    Integrates ``f(t)`` — a scalar function of the parametric coordinate — over
    the normalised interval ``[a, b]``.  Used by
    :func:`_segmented_gauss_legendre` for the displaced lever-arm moment
    ``∫ w_x(t)·v(t) dt`` of an axial span load through the bow: on a single
    knot-free segment the integrand is a linear ``w_x`` times a linear bow ``v``
    (at most quadratic), so a 6-point rule is exact.  The segmentation at the
    bow's interpolation knots (rather than one rule spanning them) keeps that
    exactness.  The callable is evaluated one node at a time because the bow
    callables take a scalar ``t``.
    """
    nodes, weights = np.polynomial.legendre.leggauss(n)
    total = 0.0
    for node, weight in zip(nodes, weights):
        t = 0.5 * (b - a) * (node + 1.0) + a
        total += weight * f(t)
    return 0.5 * (b - a) * total


def _segmented_gauss_legendre(f, a: float, b: float, knots, n: int = 6) -> float:
    """Gauss-Legendre quadrature of *f* over ``[a, b]``, split at *knots*.

    A linear span load carried through a piecewise-linear bow is not a single
    polynomial across an interior bow knot, so a fixed Gauss rule spanning the
    knot loses accuracy.  Splitting the interval at the bow's interpolation
    knots restores exactness: on each segment the integrand is at most
    quadratic.  *knots* is ``None`` or empty for a smooth (knot-less)
    integrand, in which case the full interval is integrated as-is.
    """
    if knots is None:
        return _gauss_legendre(f, a, b, n)
    interior = [float(k) for k in knots if a < float(k) < b]
    if not interior:
        return _gauss_legendre(f, a, b, n)
    pts = [a, *interior, b]
    total = 0.0
    for lo, hi in zip(pts[:-1], pts[1:]):
        if hi > lo:
            total += _gauss_legendre(f, lo, hi, n)
    return total


def member_force_at_t(
    end_force_i, span_loads, t, length, point_loads=None, displaced_shape=None, pdelta_shear=True
):
    """Local interior force/moment at parametric position *t* (0..1).

    Reconstructs the section force from the I-end force and the span loads by
    transporting the end force to *t* (force constant, moment linear) and adding
    the resultant of every span load between the I-end and the section — the
    inverse of collapsing a distributed load to an end pair, and the same
    superposition the element performs internally.  These are **statics** —
    ``dV/dx = −w`` / ``dM/dx = V`` — so the reconstruction is exact for elastic
    *and* post-yield members alike, given the true end force (see
    ``docs/member_force_reconstruction.md``).

    Args:
        end_force_i: The I-end local force ``(N, Vy, Vz, T, My, Mz)``, in the
            element's local frame (x along the member, i→j), as returned by
            ``eleResponse(tag, "localForces")``.
        span_loads: Iterable of ``{"a", "b", "wx_a", "wy_a", "wz_a", "wx_b",
            "wy_b", "wz_b"}`` — one trapezoidal distributed load over the
            parametric span ``[a, b]``, local intensities (force/length) varying
            linearly from the ``_a`` values (at ``a``) to the ``_b`` values (at
            ``b``).  A record may additionally carry ``fe_fx`` … ``fe_mz`` — the
            element-local **consistent load vector** at the I-end
            ``(N, Vy, Vz, T, My, Mz)`` that a *nodalised* load applied to the
            nodes; its transport is subtracted first, so the solved end force
            (which already contains it) is corrected back to the true interior
            force before the span-load resultants are re-added.
        point_loads: Optional iterable of ``{"a", "px", "py", "pz"}`` — one
            concentrated load at parametric ``a``.  A *force* record carries the
            local force components ``px/py/pz`` and contributes a shear step and
            a moment kink at ``a``; a *moment* record carries ``mx/my/mz`` (the
            local torsion/bending components) and contributes a pure moment step
            at ``a`` with no shear change.  A record may additionally carry
            ``fe_fx`` … ``fe_mz`` — the element-local **consistent load vector**
            at the I-end that a *nodalised* point load applied to the nodes; its
            transport is subtracted first, so the solved end force (which already
            contains it) is corrected back before the point-load step is re-added.
        t: Parametric position (clamped to 0..1).
        length: Member length in model units.
        displaced_shape: Optional callable ``t -> (v_y, v_z, dv_y_dx, dv_z_dx)``
            returning the member's **second-order bow** — the local transverse
            displacement *relative to the straight chord*, and its derivative
            w.r.t. the axial coordinate ``x``, at parametric *t*.  When supplied,
            the compressive axial force ``N`` acting through the bow adds the
            P-δ moment ``Mz += N·v_y`` and ``My −= N·v_z`` (the two moments
            follow opposite positive senses — ``My`` sagging +ve, ``Mz`` the
            opposite), each reduced by the displaced lever arms of the axial
            loads below the section (``∫w_x·v dx′`` for a distributed axial load
            and ``px·v(x_p)`` for a concentrated one) so a *varying* ``N`` is
            not lumped into ``N(t)·v(t)``; and the matching shear ``dM/dx`` —
            ``Vy −= N·dv_y/dx`` and ``Vz −= N·dv_z/dx`` (``Vz = dMy/dx``,
            ``Vy = −dMz/dx``).  ``None`` (default) is the first-order
            reconstruction.
        pdelta_shear: Whether the P-δ bow also contributes the tangent-section
            shear terms (``Vy``/``Vz``).  The bow **moment** terms (``N·v``)
            are always applied when a ``displaced_shape`` is supplied; the
            matching shear terms ``N·dv/dx`` are the *tangent-section* shear
            — the internal force in the deformed member's local frame — and a
            caller that needs the **fixed-frame** force resultant (e.g. a storey
            cut, which must sum to the solved *global* element forces) passes
            ``False`` so the bow-derivative terms do not make the reported
            global shear vary.

    Returns:
        ``(N, Vy, Vz, T, My, Mz)`` at the section.

    Sign convention: ``N`` axial (compression +ve — the I-end resisting-force
    convention of ``eleResponse(tag, "localForces")``, matching
    :func:`fea_toolkit.capacity.stability.member_stability`'s compressive-positive
    demand), ``Vy``/``Vz`` transverse shears, ``T`` torsion, ``My``/``Mz``
    bending.  For a simply-supported beam under a downward ``wz`` load, midspan
    ``My = wL²/8`` (sagging, +ve) and ``Vz = 0``.

    The function is **not connectivity-aware**: *end_force_i*, *span_loads* and
    *point_loads* must all be expressed in the same I-end local frame (x along
    i→j, loads measured from the I-end).  A caller that reverses the member's
    connectivity must re-express all three in the new frame (the new I-end
    force and the mirrored ``a``/``b`` positions); ``t`` is already parametric
    0..1 measured from that I-end, so it needs no separate sign flip.
    """
    N, Vy, Vz, T, My, Mz = (float(c) for c in end_force_i[:6])
    L = float(length)
    ts = min(max(float(t), 0.0), 1.0)
    x = ts * L

    # Materialise the load iterables once — the function walks each twice
    # (first the first-order resultants, then the displaced lever-arm
    # correction), so a generator must not be exhausted by the first pass.
    span_loads = list(() if span_loads is None else span_loads)
    point_loads = list(() if point_loads is None else point_loads)

    # Transport the I-end force to the section: force constant, moment linear.
    My += x * Vz
    Mz += -x * Vy

    for ld in span_loads:
        a = min(max(float(ld["a"]), 0.0), 1.0)
        b = min(max(float(ld["b"]), 0.0), 1.0)
        if b <= a:
            continue
        # Subtract the element's consistent-load vector (non-zero only for a
        # nodalised load): the solved I-end force already carries this vector,
        # so transport it back out before re-adding the span-load resultants —
        # together they reconstruct the *true* interior force.
        fe_fx = float(ld.get("fe_fx", 0.0))
        fe_fy = float(ld.get("fe_fy", 0.0))
        fe_fz = float(ld.get("fe_fz", 0.0))
        fe_mx = float(ld.get("fe_mx", 0.0))
        fe_my = float(ld.get("fe_my", 0.0))
        fe_mz = float(ld.get("fe_mz", 0.0))
        if fe_fx or fe_fy or fe_fz or fe_mx or fe_my or fe_mz:
            N -= fe_fx
            Vy -= fe_fy
            Vz -= fe_fz
            T -= fe_mx
            My -= fe_my + x * fe_fz
            Mz -= fe_mz - x * fe_fy
        a_eff, b_eff = a, min(b, ts)
        if b_eff <= a_eff:
            continue
        span = b - a
        for w_a_key, w_b_key in (("wx_a", "wx_b"), ("wy_a", "wy_b"), ("wz_a", "wz_b")):
            wa = float(ld[w_a_key])
            wb = float(ld[w_b_key])
            if abs(wa) < 1e-15 and abs(wb) < 1e-15:
                continue
            i1, i2 = _trapezoid_integrals(wa, wb, span, a, a_eff, b_eff, ts)
            if w_a_key == "wx_a":
                N += L * i1
            elif w_a_key == "wy_a":
                Vy += L * i1
                Mz += L * L * i2
            else:  # wz
                Vz += L * i1
                My += -L * L * i2

    for pl in point_loads or ():
        a = min(max(float(pl["a"]), 0.0), 1.0)
        # Subtract the element's consistent-load vector (non-zero only for a
        # nodalised point load): the solved I-end force already carries this
        # vector, so transport it back out before re-adding the point-load step.
        fe_fx = float(pl.get("fe_fx", 0.0))
        fe_fy = float(pl.get("fe_fy", 0.0))
        fe_fz = float(pl.get("fe_fz", 0.0))
        fe_mx = float(pl.get("fe_mx", 0.0))
        fe_my = float(pl.get("fe_my", 0.0))
        fe_mz = float(pl.get("fe_mz", 0.0))
        if fe_fx or fe_fy or fe_fz or fe_mx or fe_my or fe_mz:
            N -= fe_fx
            Vy -= fe_fy
            Vz -= fe_fz
            T -= fe_mx
            My -= fe_my + x * fe_fz
            Mz -= fe_mz - x * fe_fy
        if ts <= a:
            continue
        px = float(pl["px"])
        py = float(pl["py"])
        pz = float(pl["pz"])
        mx = float(pl.get("mx", 0.0))
        my = float(pl.get("my", 0.0))
        mz = float(pl.get("mz", 0.0))
        x_p = a * L
        N += px
        Vy += py
        Vz += pz
        T += mx
        My += my + pz * (x - x_p)
        Mz += mz - py * (x - x_p)

    if displaced_shape is not None:
        knots = getattr(displaced_shape, "knots", None)
        v_y, v_z, dv_y, dv_z = displaced_shape(ts)
        # Second-order P-δ: the compressive axial force N acting through the
        # bow (displacement relative to the straight chord) adds a bending
        # moment.  For a *constant* N this is ``N·v``; when N varies along the
        # member each axial-load increment (a distributed ``wx`` span load or a
        # concentrated ``px`` point load) acts at its **own** displaced lever
        # arm, so the moment is ``N(x)·v(x) − ∫w_x·v dx′ − Σ px·v(x_p)`` — the
        # total ``N·v`` minus the lever arms of the axial loads below the
        # section.  Subtracting ``px·v(x_p)`` cancels the ``px·v(x)`` jump
        # inside ``N·v``, so a concentrated axial force without a concentrated
        # couple leaves the moment *continuous* across its application point.
        # My and Mz follow the opposite positive senses of the first-order terms
        # (My sagging +ve, Mz the opposite), so the z-bow contributes −N·v_z to
        # My while the y-bow contributes +N·v_y to Mz.  The matching shear is
        # the derivative of that (lever-corrected) moment: dM/dx = N·dv/dx —
        # Vz = dMy/dx → −N·dv_z/dx, Vy = −dMz/dx → −N·dv_y/dx.  The N'·v terms
        # cancel (the lever derivative removes the N'·v that differentiating
        # ``N·v`` would contribute), so the shear is ``N·dv/dx`` regardless of
        # whether N varies.
        lever_y = 0.0
        lever_z = 0.0
        for pl in point_loads or ():
            a_p = min(max(float(pl["a"]), 0.0), 1.0)
            px = float(pl["px"])
            if a_p >= ts or abs(px) < 1e-15:
                continue
            v_y_p, v_z_p, _dv_y_p, _dv_z_p = displaced_shape(a_p)
            lever_y += px * v_y_p
            lever_z += px * v_z_p
        for ld in span_loads:
            a = min(max(float(ld["a"]), 0.0), 1.0)
            b = min(max(float(ld["b"]), 0.0), 1.0)
            if b <= a:
                continue
            a_eff, b_eff = a, min(b, ts)
            if b_eff <= a_eff:
                continue
            wa = float(ld["wx_a"])
            wb = float(ld["wx_b"])
            if abs(wa) < 1e-15 and abs(wb) < 1e-15:
                continue
            span = b - a
            lever_y += L * _segmented_gauss_legendre(
                lambda tt, wa=wa, wb=wb, span=span, a=a: (
                    (wa + (wb - wa) * (tt - a) / span) * displaced_shape(tt)[0]
                ),
                a_eff,
                b_eff,
                knots,
            )
            lever_z += L * _segmented_gauss_legendre(
                lambda tt, wa=wa, wb=wb, span=span, a=a: (
                    (wa + (wb - wa) * (tt - a) / span) * displaced_shape(tt)[1]
                ),
                a_eff,
                b_eff,
                knots,
            )
        Mz += N * v_y - lever_y
        My -= N * v_z - lever_z
        if pdelta_shear:
            Vy -= N * dv_y
            Vz -= N * dv_z

    return (N, Vy, Vz, T, My, Mz)


#: Local force/moment component index in :func:`member_force_at_t`'s 6-tuple
#: ``(N, Vy, Vz, T, My, Mz)``, keyed by the schema's lower-case spelling and
#: the shear/torsion aliases the renderers use.
_LOCAL_FORCE_COMPONENT_INDEX = {
    "fx": 0,
    "n": 0,
    "fy": 1,
    "vy": 1,
    "fz": 2,
    "vz": 2,
    "mx": 3,
    "t": 3,
    "my": 4,
    "mz": 5,
}


def _insert_load_breakpoints(ts: np.ndarray, span_loads: list, point_loads: list) -> np.ndarray:
    """Refine a sampling grid with the loads' boundary stations.

    Inserts each load boundary into *ts* so a step / kink / jump lands on a
    station instead of being smeared across a whole sampling interval:

    * a span-load ``a``/``b`` boundary is a **kink** (continuous value, slope
      change) — the boundary itself suffices;
    * a point load is a **jump** in some component (a shear step for a force, a
      moment jump for a moment) — both the position and a point an infinitesimal
      distance *past* it are inserted, because :func:`member_force_at_t` applies
      the point-load step only for ``t > a`` (so ``t = a`` is the left limit and
      ``t = a + eps`` the right limit).

    The result is sorted and de-duplicated.
    """
    eps = 1e-6
    extra: list[float] = []
    for pl in point_loads:
        p = min(max(float(pl.get("a", 0.0)), 0.0), 1.0)
        extra.append(p)
        if p < 1.0:
            extra.append(min(p + eps, 1.0))
    for ld in span_loads:
        a = min(max(float(ld.get("a", 0.0)), 0.0), 1.0)
        b = min(max(float(ld.get("b", 1.0)), 0.0), 1.0)
        if b > a:
            extra.extend([a, b])
    if not extra:
        return ts
    return np.unique(np.concatenate([ts, np.asarray(extra, dtype=float)]))


def sample_member_forces(
    end_force_i,
    span_loads,
    length: float,
    component: str,
    n_samples: int = 5,
    point_loads=None,
    displaced_shape=None,
) -> tuple[np.ndarray, np.ndarray]:
    """Sample one local force component at ``n_samples`` stations along a member.

    The shared sampler behind the per-member force diagram: it re-expands the
    I-end force plus the span loads into the interior distribution via
    :func:`member_force_at_t` and returns the chosen component at ``n_samples``
    evenly spaced parametric stations, so a loaded member's parabolic (or
    piecewise-uniform) shape is drawn instead of a straight I→J line.  The
    evenly spaced grid is refined with each load boundary (a span-load ``a``/``b``
    and a point-load ``a`` plus a point just past it) so a step / kink / jump is
    drawn sharply instead of smeared across an interval.  With no span loads the
    transport reduces to "force constant, moment linear", so the two end values
    are recovered at ``t = 0`` and ``t = 1``.

    Args:
        end_force_i: The I-end local force ``(N, Vy, Vz, T, My, Mz)``.
        span_loads: Iterable of ``span_loads`` entries (see
            :func:`member_force_at_t`); empty for an unloaded member.
        length: Member length in model units.
        component: Local component key — ``"fx"``/``"fy"``/``"fz"``/``"mx"``/
            ``"my"``/``"mz"`` (case-insensitive), with ``"n"``/``"vy"``/
            ``"vz"``/``"t"`` accepted as aliases.
        n_samples: Number of stations (clamped to at least 2).
        point_loads: Optional iterable of point-load entries (see
            :func:`member_force_at_t`).
        displaced_shape: Optional second-order bow callable (see
            :func:`member_force_at_t`), threaded through to every station.

    Returns:
        ``(ts, values)`` — ``ts`` the parametric stations ``0..1`` and
        ``values`` the reconstructed component at each.

    Raises:
        KeyError: If *component* is not a known local force component.
    """
    index = _LOCAL_FORCE_COMPONENT_INDEX[str(component).lower()]
    # Materialise the load iterables once so a generator is not consumed by the
    # first station and left empty for every subsequent one.
    span_loads = list(() if span_loads is None else span_loads)
    point_loads = list(() if point_loads is None else point_loads)
    ts = np.linspace(0.0, 1.0, max(2, int(n_samples)))
    ts = _insert_load_breakpoints(ts, span_loads, point_loads)
    values = np.array(
        [
            member_force_at_t(end_force_i, span_loads, t, length, point_loads, displaced_shape)[
                index
            ]
            for t in ts
        ],
        dtype=float,
    )
    return ts, values


def bow_shape_from_displacements(node_tags, node_xyz, node_disp, vx, vy, vz, length):
    """Build a second-order bow callable from per-node displacements.

    Returns the ``t -> (v_y, v_z, dv_y_dx, dv_z_dx)`` callable that
    :func:`member_force_at_t`'s *displaced_shape* parameter expects: the member's
    local transverse displacement *relative to the straight chord* (the bow) and
    its x-derivative, interpolated from the displaced node positions.

    The bow is only meaningful for a member with **interior** nodes (a
    subdivided member): a two-node member's chord passes through both ends, so
    its bow is identically zero.

    Args:
        node_tags: Ordered node tags/ids from one end of the member to the
            other, including any interior nodes.
        node_xyz: ``{tag: (x, y, z)}`` undeformed node coordinates.
        node_disp: ``{tag: (dx, dy, dz)}`` global displacement vectors.
        vx: The member's local x (axial) unit vector (length-3).
        vy: The member's local y unit vector (length-3).
        vz: The member's local z unit vector (length-3).
        length: The member's total length.

    Returns:
        A callable ``t -> (v_y, v_z, dv_y_dx, dv_z_dx)`` for ``t`` in 0..1.
    """
    vx = np.asarray(vx, dtype=float)
    vy = np.asarray(vy, dtype=float)
    vz = np.asarray(vz, dtype=float)
    origin = np.asarray(node_xyz[node_tags[0]], dtype=float)

    t_nodes = []
    bow_y = []
    bow_z = []
    for tag in node_tags:
        p = np.asarray(node_xyz[tag], dtype=float) - origin
        t_nodes.append(float(np.dot(p, vx)) / float(length))
        d = np.asarray(node_disp[tag], dtype=float)[:3]
        bow_y.append(float(np.dot(d, vy)))
        bow_z.append(float(np.dot(d, vz)))
    t_nodes = np.asarray(t_nodes)
    bow_y = np.asarray(bow_y)
    bow_z = np.asarray(bow_z)

    # Subtract the straight chord between the end nodes.
    chord_y = bow_y[0] + (bow_y[-1] - bow_y[0]) * t_nodes
    chord_z = bow_z[0] + (bow_z[-1] - bow_z[0]) * t_nodes
    bow_y = bow_y - chord_y
    bow_z = bow_z - chord_z

    # Piecewise-constant slopes of the bow.  ``t_nodes`` is parametric (t = x/L),
    # so the derivative w.r.t. the physical axial coordinate ``x`` is the
    # t-derivative divided by the member length (dv/dx = dv/dt · dt/dx = dv/dt / L).
    dt = np.diff(t_nodes)
    dt[dt <= 0.0] = np.inf
    slope_y = np.diff(bow_y) / dt / length
    slope_z = np.diff(bow_z) / dt / length
    if slope_y.size == 0:
        slope_y = np.zeros(1)
        slope_z = np.zeros(1)

    def shape(t):
        tt = min(max(float(t), 0.0), 1.0)
        v_y = float(np.interp(tt, t_nodes, bow_y))
        v_z = float(np.interp(tt, t_nodes, bow_z))
        idx = min(max(int(np.searchsorted(t_nodes, tt, side="right")) - 1, 0), slope_y.size - 1)
        return (v_y, v_z, float(slope_y[idx]), float(slope_z[idx]))

    # Expose the interpolation knots so ``member_force_at_t`` can segment its
    # lever-arm quadrature at the bow's kinks — the bow is piecewise-linear,
    # not a single smooth polynomial across the whole member.
    shape.knots = t_nodes.tolist()
    return shape


def beam_moment_to_nodal_moments(
    load: FrameDistributedLoad,
    elem: FrameElement,
    node_coords: dict[str, tuple[float, float, float]],
    length: float,
) -> Optional[dict[str, dict[str, float]]]:
    """Statically-equivalent nodal moments for a distributed *moment* load.

    OpenSees ``eleLoad`` has no distributed-moment form, so the moment
    intensity is integrated over the loaded ``rdist_a``–``rdist_b`` span and
    the resultant is split between the two ends in proportion to the span
    centroid's position — the standard static-equivalent pair (both the
    resultant and the first moment match the distributed load).

    The moment axis is resolved from ``load.direction``: ``"X"``/``"Y"``/
    ``"Z"`` are global axes; ``"LocalX"``/``"LocalY"``/``"LocalZ"`` are the
    element local 1/2/3 axes (so ``"LocalX"`` is torsion about the member).
    The direction is matched after stripping surrounding whitespace (so
    ``" X "`` resolves like ``"X"``).  ``"Gravity"`` and any other token are
    not a moment axis, so ``None`` is returned and the caller skips the load.
    The direction is validated *before* the length, so an unsupported token
    returns ``None`` even for a zero-length member, while a supported
    direction on a zero-length (degenerate) member returns zero end moments
    instead of dividing by a vanishing length.

    Args:
        load: The distributed moment load (``load_type == "Moment"``).
        elem: The frame element the load acts on.
        node_coords: ``{node_id: (x, y, z)}`` for both end nodes.
        length: Element length (in model length units).

    Returns:
        ``{"i": {fx…mz}, "j": {fx…mz}}`` with zero forces and the two
        statically-equivalent end moments in **global** coordinates, or
        ``None`` for a non-moment direction.  A supported direction on a
        zero-length member yields zero end moments.  ``val_a`` / ``val_b``
        are the intensities at ``rdist_a`` / ``rdist_b``; a linear intensity
        is integrated exactly, so a partial-span uniform moment yields an
        unequal end-moment pair.
    """
    zeros = {"fx": 0.0, "fy": 0.0, "fz": 0.0, "mx": 0.0, "my": 0.0, "mz": 0.0}

    direction = str(load.direction).strip()
    if direction not in ("X", "Y", "Z", "LocalX", "LocalY", "LocalZ"):
        return None

    if length <= 0.0:
        return {"i": dict(zeros), "j": dict(zeros)}

    if direction == "X":
        axis = np.array([1.0, 0.0, 0.0])
    elif direction == "Y":
        axis = np.array([0.0, 1.0, 0.0])
    elif direction == "Z":
        axis = np.array([0.0, 0.0, 1.0])
    else:
        a = np.array(node_coords[elem.node_i])
        b = np.array(node_coords[elem.node_j])
        vec_x = (b - a) / length
        vecxz = get_SAP_vecxz(vec_x, elem.angle)
        vec_z = vecxz / np.linalg.norm(vecxz)
        vec_y = np.cross(vec_z, vec_x)
        vec_y = vec_y / np.linalg.norm(vec_y)
        axis = {"LocalX": vec_x, "LocalY": vec_y, "LocalZ": vec_z}[direction]

    a = float(load.rdist_a)
    b = float(load.rdist_b)
    if b < a:
        a, b = b, a
        ma, mb = load.val_b, load.val_a
    else:
        ma, mb = load.val_a, load.val_b
    a = min(max(a, 0.0), 1.0)
    b = min(max(b, 0.0), 1.0)

    span = (b - a) * length
    if span <= 0.0:
        return {"i": dict(zeros), "j": dict(zeros)}

    resultant = 0.5 * (ma + mb) * span
    # First moment of the linear intensity about end ``i``, computed directly
    # (no division by ``ma + mb``), so a pure couple — ``ma + mb == 0`` and a
    # zero resultant — still yields its equal-and-opposite end pair.
    first_moment = a * length * resultant + span * span * (ma + 2.0 * mb) / 6.0
    m_j = first_moment / length
    m_i = resultant - m_j

    mx_i, my_i, mz_i = axis * m_i
    mx_j, my_j, mz_j = axis * m_j

    return {
        "i": {"fx": 0.0, "fy": 0.0, "fz": 0.0, "mx": mx_i, "my": my_i, "mz": mz_i},
        "j": {"fx": 0.0, "fy": 0.0, "fz": 0.0, "mx": mx_j, "my": my_j, "mz": mz_j},
    }


def convert_area_loads_to_edge_loads(
    nodes: dict[str, Node],
    area_elements: dict[str, AreaElement],
    frame_elements: dict[str, FrameElement],
    area_loads: list[AreaUniformLoad],
) -> list[FrameDistributedLoad]:
    """Convert uniform area loads to equivalent frame edge loads.

    The pressure on each panel is split among the frame elements matching
    the panel's edges using the **nearest-supported-edge** partition -- a
    generalisation of the classic 45 degree yield-line / tributary method:

    * every point of the panel is assigned to the *supported* edge it is
      closest to -- for a fully-supported rectangle this reproduces the
      standard two-way pattern (trapezoids on the long edges, triangles
      on the short edges);
    * a panel with ``distribution == "OneWay"`` spans between its two
      opposite supported edges, each carrying half the panel load
      (matching SAP2000's ``OneWay`` flag);
    * edges without a matching frame contribute nothing, and their share
      is redistributed to the remaining supported edges -- the transferred
      force always sums to exactly ``pressure x panel_area`` (sum of
      tributary areas is the panel area), so load is neither silently
      lost nor doubled.

    If a panel has *no* supported edge, a ``RuntimeWarning`` is raised and
    the load is dropped -- the model should mesh the panel as a shell
    element or add a frame along its edge.

    Args:
        nodes: Node dict from ``SAPModelData.nodes``.
        area_elements: Area element dict from ``SAPModelData.area_elements``.
        frame_elements: Frame element dict from ``SAPModelData.frame_elements``.
        area_loads: List of area uniform loads.

    Returns:
        List of ``FrameDistributedLoad`` objects for the edge frame elements.
    """
    # Build lookup: pair of node IDs -> frame element ID
    edge_map = {}  # (node_i, node_j) sorted -> frame_id
    for eid, elem in frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        key = tuple(sorted((elem.node_i, elem.node_j)))
        edge_map.setdefault(key, eid)

    # Also need node coords
    node_coords = {nid: np.array([n.x, n.y, n.z]) for nid, n in nodes.items()}

    result_loads = []

    for al in area_loads:
        area = area_elements.get(al.area_id)
        if area is None:
            continue
        nids = area.node_ids
        if len(nids) < 3:
            continue
        pts = np.array([node_coords[nid] for nid in nids])
        area_val = polygon_area_3d([pts[i] for i in range(len(nids))])
        if area_val < 1e-12:
            continue

        P = al.value  # pressure

        # Supported edges (those with a matching frame element)
        supported: list = []
        for k in range(len(nids)):
            n_a = nids[k]
            n_b = nids[(k + 1) % len(nids)]
            key = tuple(sorted((n_a, n_b)))
            frame_id = edge_map.get(key)
            if frame_id is None:
                continue
            p_a = pts[k]
            p_b = pts[(k + 1) % len(nids)]
            edge_len = float(np.linalg.norm(p_b - p_a))
            if edge_len < 1e-12:
                continue
            supported.append((k, frame_id, p_a, p_b, edge_len))

        if not supported:
            warnings.warn(
                f"Area load on panel {al.area_id} has no supported edge -- "
                "load dropped; mesh the panel as a shell element or add a "
                "frame along its edge.",
                RuntimeWarning,
            )
            continue

        # Tributary area per supported edge (sum is the panel area)
        distribution = str(getattr(al, "distribution", "TwoWay") or "TwoWay")
        if distribution.lower() == "oneway":
            trib = _one_way_tributary(pts, supported, area_val)
        else:
            trib = _nearest_edge_tributary(pts, supported, area_val)

        direction = "Z" if al.direction == "Gravity" else al.direction

        by_k = {
            k: (frame_id, p_a, p_b, edge_len) for (k, frame_id, p_a, p_b, edge_len) in supported
        }
        for kidx, tarea in trib.items():
            if tarea < 1e-12:
                continue
            frame_id, p_a, p_b, edge_len = by_k[kidx]
            w = P * tarea / edge_len

            # Create the edge load -- uniform over the full span
            result_loads.append(
                FrameDistributedLoad(
                    pattern=al.pattern,
                    frame_id=frame_id,
                    direction=direction,
                    load_type="Force",
                    shape="Uniform",
                    val_a=w,
                    val_b=w,
                    rdist_a=0.0,
                    rdist_b=1.0,
                    dist_a=0.0,
                    dist_b=edge_len,
                    coord_sys=al.coord_sys,
                )
            )

    return result_loads


def transfer_null_area_loads(
    area_elements: dict[str, AreaElement],
    area_assignments: dict[str, str],
    nodes: dict[str, Node],
    area_uniform_loads: list[AreaUniformLoad],
) -> list[AreaUniformLoad]:
    """Re-parent null-area uniform loads onto the slab mesh under each patch.

    A null (``"NONE"``) area is a *load patch*, not a shell: its uniform
    pressure must reach the slab it overlays.  After meshing, the patch's
    pressure is re-assigned to the active slab sub-elements whose centroid
    lies inside the patch polygon.  Because those sub-elements tile the patch,
    the builder's existing per-shell nodal distribution sums the transferred
    force back to ``pressure × patch_area`` — the load is conserved, not
    doubled.  A patch with no slab beneath it keeps its load on the patch's
    own corners (the pre-existing fallback), so nothing is silently dropped.

    Only *uniform* pressures are transferred; gravity and one-way / deck
    distribution are deferred follow-ons.  ``to_frame`` (SAP ``UNIFORM TO
    FRAME``) loads are left untouched — they are edge loads on the patch's
    perimeter frames and flow through the edge-load conversion instead.

    Args:
        area_elements: ``{area_id: AreaElement}`` (post-mesh: parents inactive,
            sub-elements active; null areas remain active and unmeshed).
        area_assignments: ``{area_id: section_name}`` — a slab sub-element has
            a section assignment; a null area has none.
        nodes: ``{node_id: Node}``.
        area_uniform_loads: The model's uniform area-load list.

    Returns:
        A new ``list[AreaUniformLoad]``: non-null and ``to_frame`` loads
        unchanged, null-area loads replaced by one re-parented load per patch
        sub-element.
    """
    null_ids = {aid for aid, a in area_elements.items() if getattr(a, "null", False)}
    transferred = [
        ld
        for ld in area_uniform_loads
        if ld.area_id in null_ids and not getattr(ld, "to_frame", False)
    ]
    if not transferred:
        return area_uniform_loads

    retained = [
        ld
        for ld in area_uniform_loads
        if ld.area_id not in null_ids or getattr(ld, "to_frame", False)
    ]
    slabs = [
        (aid, a)
        for aid, a in area_elements.items()
        if not getattr(a, "inactive", False)
        and not getattr(a, "null", False)
        and not getattr(a, "opening", False)
        and area_assignments.get(aid)
    ]

    for ld in transferred:
        patch = area_elements.get(ld.area_id)
        if patch is None:
            retained.append(ld)
            continue
        sub_ids = _slab_sub_elements_under(patch, slabs, nodes)
        if not sub_ids:
            retained.append(ld)
            continue
        retained.extend(replace(ld, area_id=sub_id) for sub_id in sub_ids)

    return retained


def _slab_sub_elements_under(
    patch: AreaElement,
    slabs: list[tuple[str, AreaElement]],
    nodes: dict[str, Node],
    z_tol: float = 1e-6,
) -> list[str]:
    """Slab sub-element ids whose centroid lies inside *patch*'s footprint.

    The patch and candidate slabs are assumed coplanar and approximately
    horizontal; both are projected to the (x, y) plane for the point-in-polygon
    test on each candidate's centroid.
    """
    corners = [(nodes[n].x, nodes[n].y) for n in patch.node_ids if n in nodes]
    if len(corners) < 3:
        return []
    zs = [nodes[n].z for n in patch.node_ids if n in nodes]
    patch_z = sum(zs) / len(zs) if zs else 0.0

    result: list[str] = []
    for aid, area in slabs:
        pts = [nodes[n] for n in area.node_ids if n in nodes]
        if len(pts) < 3:
            continue
        if abs(sum(p.z for p in pts) / len(pts) - patch_z) > z_tol:
            continue
        cx = sum(p.x for p in pts) / len(pts)
        cy = sum(p.y for p in pts) / len(pts)
        if point_in_polygon_2d((cx, cy), corners):
            result.append(aid)
    return result


def _nearest_edge_tributary(
    pts: np.ndarray,
    supported: list,
    area_val: float,
) -> dict:
    """Partition a convex panel among its supported edges by nearest-edge.

    Points in the panel are assigned to the closest *supported* edge
    segment (a Voronoi partition that reproduces the 45 degree yield-line
    pattern for rectangles).  Returns ``{edge_index_in_supported:
    tributary_area}`` summing to exactly ``area_val``.

    Sampling is vectorised: a uniform lattice is placed over the
    centroid-fan triangulation and each lattice point is assigned to the
    nearest supported edge segment, then the counts are normalised so the
    tributary areas sum to exactly the panel area.
    """
    e0 = pts[1] - pts[0]
    nrm = np.cross(e0, pts[2] - pts[0])
    nrm = nrm / np.linalg.norm(nrm)
    x_axis = e0 / np.linalg.norm(e0)
    y_axis = np.cross(nrm, x_axis)

    p2 = np.column_stack([pts @ x_axis, pts @ y_axis])  # (n, 2)
    c = p2.mean(axis=0)

    segs = [(p2[k], p2[(k + 1) % len(p2)]) for (k, *_rest) in supported]

    max_dim = float(max(np.ptp(p2[:, 0]), np.ptp(p2[:, 1])))
    n = int(np.clip(np.ceil(max_dim / 0.05), 24, 200))

    cells = []
    for k in range(len(p2)):
        a = p2[k]
        b = p2[(k + 1) % len(p2)]
        tri_area = 0.5 * abs((a[0] - c[0]) * (b[1] - c[1]) - (a[1] - c[1]) * (b[0] - c[0]))
        if tri_area < 1e-12:
            continue
        ii, jj = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        mask = (ii + jj) < n
        i = ii[mask].astype(float)
        j = jj[mask].astype(float)
        u = (i + 0.5) / n
        v = (j + 0.5) / n
        w = 1.0 - u - v
        pts_t = u[:, None] * a[None, :] + v[:, None] * b[None, :] + w[:, None] * c[None, :]
        cells.append(pts_t)

    if not cells:
        raise ValueError("panel could not be sampled for tributary partition")

    P = np.concatenate(cells, axis=0)  # (m, 2)

    def _seg_dists(P):
        cols = []
        for (ax, ay), (bx, by) in segs:
            a = np.array([ax, ay])
            b = np.array([bx, by])
            ab = b - a
            denom = float(np.dot(ab, ab))
            if denom < 1e-18:
                cols.append(np.linalg.norm(P - a, axis=1))
                continue
            t = np.clip((P - a) @ ab / denom, 0.0, 1.0)
            proj = a[None, :] + t[:, None] * ab[None, :]
            cols.append(np.linalg.norm(P - proj, axis=1))
        return np.column_stack(cols)

    idx = _seg_dists(P).argmin(axis=1)
    counts = np.bincount(idx, minlength=len(segs))
    n_samples = int(counts.sum())
    if n_samples == 0:
        raise ValueError("panel could not be sampled for tributary partition")

    trib = {supported[i][0]: float(cnt) / n_samples * area_val for i, cnt in enumerate(counts)}
    return trib


def _one_way_tributary(
    pts: np.ndarray,
    supported: list,
    area_val: float,
) -> dict:
    """SAP ``OneWay`` distribution: span between two opposite supported edges.

    The panel spans across its short direction onto the two opposite
    supported edges with the *smallest* midpoint separation (for a
    rectangle: the two long edges); each carries half the panel load.
    """
    mids = [(k, (p_a + p_b) * 0.5) for (k, _fid, p_a, p_b, _len) in supported]

    if len(mids) == 1:
        return {mids[0][0]: area_val}

    best_pair = None
    best_d = np.inf
    for i in range(len(mids)):
        for j in range(i + 1, len(mids)):
            ki, kj = mids[i][0], mids[j][0]
            if (ki + 1) % len(pts) == kj or (kj + 1) % len(pts) == ki:
                continue  # adjacent edges
            d = float(np.linalg.norm(mids[i][1] - mids[j][1]))
            if d < best_d:
                best_d = d
                best_pair = (i, j)

    if best_pair is None:
        return _nearest_edge_tributary(pts, supported, area_val)

    i, j = best_pair
    return {mids[i][0]: area_val / 2.0, mids[j][0]: area_val / 2.0}


def subdivide_elements(
    elements: dict[str, FrameElement],
    assignments: dict[str, str],
    nodes: dict[str, Node],
    n_segments: int = 4,
    imperfection_ratio: float = 1.0 / 500.0,
    brace_ids: Optional[set] = None,
    end_offset: float = 0.0,
    next_tag: int = 1,
) -> tuple[dict[str, FrameElement], dict[str, str], dict[str, Node], int, list[tuple]]:
    """Subdivide selected frame elements into *n_segments* sub‑elements
    with a small initial imperfection to trigger buckling under compression.

    This implements **Approach A** for brace buckling modelling — subdivided
    element with ``Corotational`` geometric transformation.  The imperfection
    is applied as a lateral offset at internal nodes, perpendicular to the
    element local axis.

    .. note::
       Approach A is **experimental**.  ``Corotational`` geometry with
       imperfect subdivided elements does **not** converge under gravity
       loads (known OpenSees limitation).  A two-stage rebuild approach
       (``Linear`` for gravity → ``Corotational`` for push) would be
       needed to make this work.  See ``docs/pushover_analysis.md`` for
       the current status.

    Bug fixes applied:

    *   **Missing ``set_brace_selection()``** — subdivision was never
        triggered.  Now called in ``run_pushover_4dir``.
    *   **Double subdivision** — ``run_static_analysis`` rebuilds the
        model; now skips already-inactive elements.
    *   **``split_elements`` conflict** — split children overlapped with
        subdivided elements; ``split_elements=False`` now used.
    *   **``forceBeamColumn`` element-level failure** — switched to
        ``dispBeamColumn`` which has no element-level iteration.

    When *end_offset* > 0 (for steel gusset plates), the brace is trimmed
    at both ends and **rigid link** elements are created between the original
    working points and the offset brace ends.

    Args:
        elements: ``{elem_id: FrameElement}`` of **all** frame elements —
            inactive parents are *replaced* under the same key (copy-on-write);
            the objects the caller passed in are never mutated.
        assignments: ``{elem_id: section_name}`` (updated in place).
        nodes: ``{node_id: Node}`` — new nodes are added here.
        n_segments: Number of sub‑elements to create (default 4).
        imperfection_ratio: Lateral offset as a fraction of element length
            (default ``L/500``, per ASCE 41 imperfection recommendations).
        brace_ids: Set of element IDs to subdivide.  If ``None``, no elements
            are subdivided (caller must provide a selection).
        end_offset: Distance from each working point to the gusset plate
            face (model length units).  Default 0.0 (no offset).  Set to
            typical gusset plate dimension for braced steel frames.
        next_tag: Next available numeric tag for new nodes and elements.

    Returns:
        ``(elements, assignments, nodes, next_tag, rigid_links)`` with the
        subdivided elements added and original elements preserved (inactive).
        ``rigid_links`` is a list of ``(link_id, node_i, node_j, link_tag)``
        tuples describing the rigid offset segments.
    """
    if brace_ids is None:
        brace_ids = set()

    rigid_links: list[tuple] = []

    for eid in list(brace_ids):
        elem = elements.get(eid)
        # Skip already-inactive elements — prevents double subdivision when
        # the model is rebuilt (e.g., run_static_analysis with pattern_scales).
        if elem is None or getattr(elem, "inactive", False):
            continue

        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue

        p_i = np.array([ni.x, ni.y, ni.z])
        p_j = np.array([nj.x, nj.y, nj.z])
        vec = p_j - p_i
        length = np.linalg.norm(vec)
        if length < 1e-12:
            continue

        # Unit vector along the element
        u = vec / length

        # Clamp offset so it doesn't consume the whole element
        half = length * 0.45
        d = min(end_offset, half)

        if d > 0:
            # Create offset nodes at each end (working point → gusset face)
            p_start = p_i + u * d
            p_end = p_j - u * d

            offset_i_id = f"{eid}_offset_i"
            offset_i_tag = next_tag
            next_tag += 1
            nodes[offset_i_id] = Node(
                node_id=offset_i_id,
                node_tag=offset_i_tag,
                x=float(p_start[0]),
                y=float(p_start[1]),
                z=float(p_start[2]),
            )

            offset_j_id = f"{eid}_offset_j"
            offset_j_tag = next_tag
            next_tag += 1
            nodes[offset_j_id] = Node(
                node_id=offset_j_id,
                node_tag=offset_j_tag,
                x=float(p_end[0]),
                y=float(p_end[1]),
                z=float(p_end[2]),
            )

            # Rigid link at I‑end
            link_i_id = f"{eid}_rigid_i"
            link_i_tag = next_tag
            next_tag += 1
            rigid_links.append((link_i_id, elem.node_i, offset_i_id, link_i_tag))

            # Rigid link at J‑end
            link_j_id = f"{eid}_rigid_j"
            link_j_tag = next_tag
            next_tag += 1
            rigid_links.append((link_j_id, offset_j_id, elem.node_j, link_j_tag))

            brace_start_id = offset_i_id
            brace_end_id = offset_j_id
            p_start_arr = p_start
            p_end_arr = p_end
        else:
            brace_start_id = elem.node_i
            brace_end_id = elem.node_j
            p_start_arr = p_i
            p_end_arr = p_j

        effective_vec = p_end_arr - p_start_arr
        effective_len = np.linalg.norm(effective_vec)
        if effective_len < 1e-12:
            continue

        u_eff = effective_vec / effective_len
        # Perpendicular direction for imperfection
        ref = np.array([0.0, 0.0, 1.0])
        if abs(np.dot(u_eff, ref)) > 0.99:
            ref = np.array([1.0, 0.0, 0.0])
        perp = np.cross(u_eff, ref)
        perp = perp / np.linalg.norm(perp)
        imperfection = effective_len * imperfection_ratio

        # Mark the original inactive on a copy (copy-on-write — the caller's
        # element must not be mutated); ``child_ids`` is attached after the
        # segment loop below.
        elem = replace(elem, inactive=True)
        elements[eid] = elem

        prev_node_id = brace_start_id
        seg_tags = []

        for seg in range(n_segments):
            # Node at the END boundary of this segment.
            # The sinusoidal imperfection is evaluated at each node position,
            # giving a smooth half-sine shape along the brace length.
            t_end = (seg + 1) / n_segments
            imp_amp = imperfection * math.sin(t_end * math.pi)
            end_pt = p_start_arr + effective_vec * t_end + perp * imp_amp

            if seg < n_segments - 1:
                new_node_id = f"{eid}_sub_{seg}_end"
                new_tag = next_tag
                next_tag += 1
                nodes[new_node_id] = Node(
                    node_id=new_node_id,
                    node_tag=new_tag,
                    x=float(end_pt[0]),
                    y=float(end_pt[1]),
                    z=float(end_pt[2]),
                )
                j_node_id = new_node_id
            else:
                j_node_id = brace_end_id

            sub_elem_id = f"{eid}_sub_{seg}"
            sub_tag = next_tag
            next_tag += 1

            elements[sub_elem_id] = FrameElement(
                elem_id=sub_elem_id,
                elem_tag=sub_tag,
                node_i=prev_node_id,
                node_j=j_node_id,
                angle=elem.angle,
                parent_id=eid,
            )
            seg_tags.append(sub_elem_id)
            if eid in assignments:
                assignments[sub_elem_id] = assignments[eid]
            prev_node_id = j_node_id

        # Track child elements on the original brace — on a copy, with a
        # fresh list, written back into the dict the caller owns.
        elements[eid] = replace(elem, child_ids=seg_tags)

    return elements, assignments, nodes, next_tag, rigid_links


def subdivide_members_for_span_loads(
    elements: dict[str, FrameElement],
    assignments: dict[str, str],
    nodes: dict[str, Node],
    dist_loads: list,
    next_tag: int = 1,
    n_uniform_segments: int = 4,
) -> tuple[dict[str, FrameElement], dict[str, str], dict[str, Node], list, int]:
    """Subdivide members carrying partial-span / non-uniform loads (P50 Option 1).

    ``dispBeamColumn`` drops partial-span ``-beamUniform`` loads, so a member
    carrying one falls back to a statically-equivalent nodal pair and loses its
    interior-force / fiber-demand distribution.  Subdividing at the load's
    ``rdist_a`` / ``rdist_b`` boundaries (and, for a non-uniform load, into
    ``n_uniform_segments`` pieces) turns every load into a full-span uniform
    ``-beamUniform``, which ``dispBeamColumn`` applies natively.  Both force and
    moment distributed loads are subdivided (moments are re-keyed like forces).
    Copy-on-write: the parent is marked ``inactive`` and its children carry
    ``parent_id``; generated node/element ids are de-conflicted against the
    existing dicts, and only members that were actually subdivided have their
    source loads re-keyed (a candidate with no interior split point keeps its
    loads).

    Returns ``(elements, assignments, nodes, dist_loads, next_tag)``.
    """
    boundaries_by_elem: dict[str, list[float]] = {}
    for ld in dist_loads:
        if getattr(ld, "load_type", "Force") not in ("Force", "Moment"):
            continue
        a = max(0.0, min(1.0, float(ld.rdist_a)))
        b = max(0.0, min(1.0, float(ld.rdist_b)))
        if abs(a) < 1e-12 and abs(b - 1.0) < 1e-12 and abs(ld.val_a - ld.val_b) < 1e-12:
            continue
        points = boundaries_by_elem.setdefault(ld.frame_id, [])
        points.extend((a, b))
        if abs(ld.val_a - ld.val_b) > 1e-12:
            points.extend(
                a + (b - a) * i / n_uniform_segments for i in range(1, n_uniform_segments)
            )

    # Elements actually subdivided (their loads are re-keyed to active children
    # below); a candidate skipped for having no interior split point keeps its
    # loads, so it must not be recorded here.
    subdivided_ids: set[str] = set()

    new_loads: list = []
    for eid, raw_points in boundaries_by_elem.items():
        elem = elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            continue
        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        p_i = np.array([ni.x, ni.y, ni.z], dtype=float)
        p_j = np.array([nj.x, nj.y, nj.z], dtype=float)
        parent_len = float(np.linalg.norm(p_j - p_i))
        if parent_len < 1e-12:
            continue
        points = sorted({p for p in raw_points if p > 1e-12 and p < 1.0 - 1e-12})
        if not points:
            continue

        child_spans: list[tuple[float, float, str]] = []
        child_ids: list[str] = []
        prev_node_id = elem.node_i
        prev_t = 0.0
        for t_end in [*points, 1.0]:
            if t_end >= 1.0 - 1e-12:
                j_node_id = elem.node_j
            else:
                new_node_id = f"{eid}_span_{len(child_ids)}_end"
                suffix = 0
                while new_node_id in nodes:
                    suffix += 1
                    new_node_id = f"{eid}_span_{len(child_ids)}_end_{suffix}"
                new_tag = next_tag
                next_tag += 1
                pt = p_i + (p_j - p_i) * t_end
                nodes[new_node_id] = Node(
                    node_id=new_node_id,
                    node_tag=new_tag,
                    x=float(pt[0]),
                    y=float(pt[1]),
                    z=float(pt[2]),
                )
                j_node_id = new_node_id
            sub_elem_id = f"{eid}_span_{len(child_ids)}"
            suffix = 0
            while sub_elem_id in elements:
                suffix += 1
                sub_elem_id = f"{eid}_span_{len(child_ids)}_{suffix}"
            sub_tag = next_tag
            next_tag += 1
            elements[sub_elem_id] = FrameElement(
                elem_id=sub_elem_id,
                elem_tag=sub_tag,
                node_i=prev_node_id,
                node_j=j_node_id,
                angle=elem.angle,
                parent_id=eid,
            )
            if eid in assignments:
                assignments[sub_elem_id] = assignments[eid]
            child_spans.append((prev_t, t_end, sub_elem_id))
            child_ids.append(sub_elem_id)
            prev_node_id = j_node_id
            prev_t = t_end

        subdivided_ids.add(eid)
        elements[eid] = replace(elem, inactive=True, child_ids=child_ids)

        # Redistribute the loads: each child gets a full-span uniform load at
        # the midpoint intensity of the portion of each load it overlaps.
        for ld in dist_loads:
            if ld.frame_id != eid or getattr(ld, "load_type", "Force") not in ("Force", "Moment"):
                continue
            a = max(0.0, min(1.0, float(ld.rdist_a)))
            b = max(0.0, min(1.0, float(ld.rdist_b)))
            for t_a, t_b, child_id in child_spans:
                lo, hi = max(a, t_a), min(b, t_b)
                if hi <= lo:
                    continue
                w = list_interp((lo + hi) * 0.5, [a, b], [float(ld.val_a), float(ld.val_b)])
                new_loads.append(
                    replace(
                        ld,
                        frame_id=child_id,
                        rdist_a=0.0,
                        rdist_b=1.0,
                        dist_a=0.0,
                        dist_b=(t_b - t_a) * parent_len,
                        val_a=w,
                        val_b=w,
                        shape="Uniform",
                        load_id="",
                        parent_load_id=getattr(ld, "load_id", "")
                        or getattr(ld, "parent_load_id", ""),
                    )
                )

    # Keep loads on elements that were not actually subdivided.  A candidate in
    # ``boundaries_by_elem`` with no interior split point was skipped above and
    # must keep its original loads.
    for ld in dist_loads:
        if ld.frame_id not in subdivided_ids:
            new_loads.append(ld)

    return elements, assignments, nodes, new_loads, next_tag


def apply_frame_end_offsets(
    elements: dict[str, FrameElement],
    assignments: dict[str, str],
    nodes: dict[str, Node],
    offsets: dict[str, FrameEndOffset],
    next_tag: int = 1,
) -> tuple[dict[str, FrameElement], dict[str, str], dict[str, Node], int, list[tuple]]:
    """Apply rigid end offsets to frame elements.

    For each frame with a non-zero offset, the elastic portion is shortened
    and stiff beam elements (rigid links) bridge the gap between the original
    node and the offset elastic end.

    Args:
        elements: ``{elem_id: FrameElement}`` — shortened elements are
            *replaced* under the same key (copy-on-write); the objects the
            caller passed in are never mutated.
        assignments: ``{elem_id: section_name}`` (updated in place).
        nodes: ``{node_id: Node}`` — new offset nodes are added here.
        offsets: ``{elem_id: FrameEndOffset}`` — keyed by the elements to
            shorten.  The caller re-maps offsets onto split leaves first, since
            this function skips inactive parents.
        next_tag: Next available numeric tag for new nodes and elements.

    Returns:
        ``(elements, assignments, nodes, next_tag, rigid_links)``.
        ``rigid_links`` is a list of ``(link_id, node_i, node_j, link_tag)``
        tuples.
    """
    rigid_links: list[tuple] = []

    for eid, off in offsets.items():
        if off.end_i == 0.0 and off.end_j == 0.0:
            continue

        elem = elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            continue

        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue

        p_i = np.array([ni.x, ni.y, ni.z], dtype=float)
        p_j = np.array([nj.x, nj.y, nj.z], dtype=float)
        vec = p_j - p_i
        length = float(np.linalg.norm(vec))
        if length < 1e-12:
            continue

        u = vec / length

        # Clamp offsets so the elastic portion doesn't vanish.  The offset was
        # authored (and validated) against the *original* member, so a split
        # leaf must clamp against its root parent's length rather than its own
        # shorter span — clamping against the leaf length would reduce a
        # validated offset (e.g. ``end_i=2`` on a 3-unit first leaf) to the
        # leaf-length cap.
        ref_len = length
        root_id = get_root_parent(eid, elements)
        if root_id is not None:
            root = elements.get(root_id)
            if root is not None:
                ri = nodes.get(root.node_i)
                rj = nodes.get(root.node_j)
                if ri is not None and rj is not None:
                    root_len = float(
                        np.linalg.norm(np.array([rj.x - ri.x, rj.y - ri.y, rj.z - ri.z]))
                    )
                    ref_len = max(ref_len, root_len)
        half = ref_len * 0.45
        d_i = min(off.end_i, half)
        d_j = min(off.end_j, half)
        # Guard against collapsing a short split leaf.  The clamp above uses the
        # root parent's length so a validated offset (e.g. ``end_i=2`` on a
        # 3-unit first leaf) is kept in full, but the pair must still leave a
        # positive elastic portion of *this leaf's* own span — a leaf shorter
        # than 0.45 × root length would otherwise be consumed entirely.  Scale
        # both offsets down proportionally when that would happen.
        total = d_i + d_j
        if total >= length:
            scale = (length * 0.9) / total
            d_i *= scale
            d_j *= scale

        # I‑end offset: only create a new node if there is a non‑zero offset.
        if d_i > 0:
            offset_i_id = f"{eid}_off_i"
            offset_i_tag = next_tag
            next_tag += 1
            p_start = p_i + u * d_i
            nodes[offset_i_id] = Node(
                node_id=offset_i_id,
                node_tag=offset_i_tag,
                x=float(p_start[0]),
                y=float(p_start[1]),
                z=float(p_start[2]),
            )
            rigid_i_id = f"{eid}_rigid_i"
            rigid_i_tag = next_tag
            next_tag += 1
            rigid_links.append((rigid_i_id, elem.node_i, offset_i_id, rigid_i_tag))
        else:
            offset_i_id = elem.node_i  # keep original node

        # J‑end offset: only create a new node if there is a non‑zero offset.
        if d_j > 0:
            offset_j_id = f"{eid}_off_j"
            offset_j_tag = next_tag
            next_tag += 1
            p_end = p_j - u * d_j
            nodes[offset_j_id] = Node(
                node_id=offset_j_id,
                node_tag=offset_j_tag,
                x=float(p_end[0]),
                y=float(p_end[1]),
                z=float(p_end[2]),
            )
            rigid_j_id = f"{eid}_rigid_j"
            rigid_j_tag = next_tag
            next_tag += 1
            rigid_links.append((rigid_j_id, offset_j_id, elem.node_j, rigid_j_tag))
        else:
            offset_j_id = elem.node_j  # keep original node

        # Shorten the original element to the offset length — on a copy, so
        # the caller's element is never mutated (copy-on-write).
        elements[eid] = replace(elem, node_i=offset_i_id, node_j=offset_j_id)

    return elements, assignments, nodes, next_tag, rigid_links


def derive_rigid_end_offsets(
    elements: dict[str, FrameElement],
    assignments: dict[str, str],
    nodes: dict[str, Node],
    sections: dict,
    factor: float = 0.5,
    absolute: Optional[float] = None,
    joint_extents: Optional[dict[str, float]] = None,
    verbose: bool = False,
) -> dict[str, FrameEndOffset]:
    """Auto-derive rigid end offsets from intersecting-member dimensions.

    Models the rigid beam-column joint zone (Level 1 of the joint-fidelity
    taxonomy): at each end of a frame element the elastic portion is
    shortened by ``factor x D``, where ``D`` is the largest section depth
    of the *non-collinear* members meeting at that node - i.e. the
    intersecting member's dimension in the plane of flexure.  A beam end
    is offset by (``factor x``) the column depth and vice versa; collinear
    continuations (e.g. the adjacent beam) are ignored.  The default
    ``factor = 0.5`` moves flexure out to the joint face (half the
    intersecting member's depth).

    Args:
        elements: ``{elem_id: FrameElement}`` - post-split children are
            fine; each end is considered independently, so only the
            outermost children (which meet a non-collinear member) receive
            an offset.
        assignments: ``{elem_id: section_name}``.
        nodes: ``{node_id: Node}``.
        sections: ``{section_name: Section}`` - the ``depth`` (falling
            back to ``bf`` then ``diameter``) gives the intersecting
            member's flexural-plane dimension.
        factor: Fraction of the intersecting member's **full** depth used
            as the offset (default 0.5 -> flexure starts at the joint face).
        absolute: Optional fixed offset length; overrides the derived
            ``factor x D`` when not ``None``.
        joint_extents: Optional ``{node_id: dimension}`` of an explicit
            joint-element panel.  Subtracted from the derived offset (never
            below zero) so a rigid link does not double-count an explicit
            joint element.
        verbose: Print each derived offset.

    Returns:
        ``{elem_id: FrameEndOffset}`` for members with at least one
        non-zero derived longitudinal offset.
    """
    # node -> connected element ids (inactive elements skipped).
    by_node: dict[str, list[str]] = defaultdict(list)
    for eid, elem in elements.items():
        if getattr(elem, "inactive", False):
            continue
        by_node[elem.node_i].append(eid)
        by_node[elem.node_j].append(eid)

    result: dict[str, FrameEndOffset] = {}
    for eid, elem in elements.items():
        if getattr(elem, "inactive", False):
            continue
        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z], dtype=float)
        norm = float(np.linalg.norm(axis))
        if norm < 1e-12:
            continue
        u_e = axis / norm

        derived = {"end_i": 0.0, "end_j": 0.0}
        for end_key, node_id in (("end_i", elem.node_i), ("end_j", elem.node_j)):
            d_max = 0.0
            for cid in by_node.get(node_id, ()):
                if cid == eid:
                    continue
                other = elements.get(cid)
                if other is None or getattr(other, "inactive", False):
                    continue
                ci = nodes.get(other.node_i)
                cj = nodes.get(other.node_j)
                if ci is None or cj is None:
                    continue
                axis_c = np.array([cj.x - ci.x, cj.y - ci.y, cj.z - ci.z], dtype=float)
                norm_c = float(np.linalg.norm(axis_c))
                if norm_c < 1e-12:
                    continue
                u_c = axis_c / norm_c
                # Collinear continuation - not an intersecting member.
                if abs(float(np.dot(u_e, u_c))) > 0.9999:
                    continue
                sec = sections.get(assignments.get(cid))
                d = (
                    float(getattr(sec, "depth", 0.0) or 0.0)
                    or float(getattr(sec, "bf", 0.0) or 0.0)
                    or float(getattr(sec, "diameter", 0.0) or 0.0)
                )
                d_max = max(d_max, d)
            if d_max <= 0.0:
                continue
            length = float(absolute) if absolute is not None else factor * d_max
            if joint_extents and node_id in joint_extents:
                length = max(0.0, length - float(joint_extents[node_id]))
            if length > 0.0:
                derived[end_key] = length

        if derived["end_i"] > 0.0 or derived["end_j"] > 0.0:
            result[eid] = FrameEndOffset(end_i=derived["end_i"], end_j=derived["end_j"])
            if verbose:
                print(
                    f"  rigid end zones: {eid} offset_i={derived['end_i']:.4g} "
                    f"offset_j={derived['end_j']:.4g}"
                )

    return result
