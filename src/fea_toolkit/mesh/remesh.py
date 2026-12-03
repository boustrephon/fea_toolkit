"""Optional constrained quadrilateral remeshing via Gmsh (GPL v2+).

This module provides an alternative to the built-in structured subdivision
(``mesh_area_elements``) using Gmsh's unstructured 2D mesher.  It supports
**line constraints** so frame-element edges that lie on or cross an area
boundary are preserved in the resulting mesh, avoiding the need for post-
process edge constraints.

Requires ``gmsh`` (``pip install fea_toolkit[mesh-remesh]``).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional

import numpy as np

# ── Internal helpers ───────────────────────────────────────────────────


def _check_gmsh() -> bool:
    """Return True if ``gmsh`` is available."""
    try:
        import gmsh  # noqa: F401

        return True
    except ImportError:
        return False


def _propagate_gmsh_edge_restraints(
    corner_ids: list[str],
    corners: list[tuple[float, float, float]],
    new_nodes: list[tuple[str, np.ndarray]],
    restraints: dict[str, Any],
) -> None:
    """Propagate corner restraints onto Gmsh-created boundary/interior nodes.

    A new node lying strictly between the two corner nodes of a parent edge
    inherits the bitwise AND of those corners' restraints; a new interior node
    inherits any DOF common to all four corners.  Mirrors
    :func:`~fea_toolkit.model.geometry_mesh._propagate_edge_restraints` for
    the unstructured Gmsh mesh (whose nodes have no regular grid to index).
    """
    if not restraints or not new_nodes:
        return

    from ..model.sap_data import Restraint

    def _and(r1, r2):
        return [a & b for a, b in zip(r1.dofs, r2.dofs)]

    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    for nid, p in new_nodes:
        if nid in restraints:
            continue
        on_edge = False
        for ci, cj in edges:
            a = np.array(corners[ci], dtype=float)
            b = np.array(corners[cj], dtype=float)
            ab = b - a
            denom = float(np.dot(ab, ab))
            if denom < 1e-12:
                continue
            cross = float(np.linalg.norm(np.cross(ab, p - a)))
            edge_len = float(np.linalg.norm(ab))
            if edge_len <= 1e-12:
                continue
            # Fixed absolute collinearity tolerance: the perpendicular distance
            # must be essentially zero.  A tolerance that scales with edge
            # length (``1e-3 * edge_len``) widens into an interior band on long
            # edges and wrongly restrains nodes well off the edge (e.g. a node
            # 5 units away on a 10000-unit edge).
            if cross / edge_len > 1e-6:
                continue  # not collinear with this edge
            t = float(np.dot(p - a, ab) / denom)
            if not (0.0 <= t <= 1.0):
                continue  # beyond the edge segment
            on_edge = True
            if 1e-6 < t < 1.0 - 1e-6:  # intermediate node only
                r1 = restraints.get(corner_ids[ci])
                r2 = restraints.get(corner_ids[cj])
                if r1 is not None and r2 is not None:
                    dofs = _and(r1, r2)
                    if any(dofs):
                        restraints[nid] = Restraint(dofs=dofs)
            break
        if on_edge:
            continue
        # Interior node: DOFs common to all four corners.
        rs = [restraints.get(cid) for cid in corner_ids]
        if all(r is not None for r in rs):
            common = [
                rs[0].dofs[k] & rs[1].dofs[k] & rs[2].dofs[k] & rs[3].dofs[k] for k in range(6)
            ]
            if any(common):
                restraints[nid] = Restraint(dofs=list(common))


# ========================================================================
# Public API
# ========================================================================


def remesh_areas(
    area_elements: dict[str, Any],
    area_assignments: dict[str, str],
    nodes: dict[str, Any],
    area_mesh: dict[str, Any],
    line_constraints: Optional[dict[str, list[tuple[str, str, str]]]] = None,
    *,
    groups: Optional[dict[str, Any]] = None,
    restraints: Optional[dict[str, Any]] = None,
    next_tag: int = 1,
    target_length: float = 0.5,
    recombine: bool = True,
    verbose: bool = False,
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any], int]:
    """Remesh quadrilateral areas via Gmsh, preserving frame edges and
    restrained support points as embedded constraints.

    Each area marked for meshing is sent to Gmsh as a surface.  A frame edge
    (``line_constraints``) is embedded as a 1-D curve **only when both its
    endpoints coincide with the area's corner nodes**; a mid-edge endpoint has
    no surface vertex to reuse, so such an edge is skipped — split the area at
    the frame edge first (see ``docs/area_meshing_strategy.md``) or use the
    GEO-based ``mesh_floors``.  Restrained nodes on the area are embedded as
    0-D points, so the mesh conforms to them — no post-hoc
    ``equationConstraint`` is needed.  A restrained node lying exactly on a
    line constraint (a support on a diagonal frame edge) is fragmented against
    that curve so it becomes a shared vertex of the split curve; the shell, the
    curve and the support then share one mesh node.
    Sub-elements inherit the parent's section, thickness and group membership
    and carry ``parent_id`` with the parent recorded (inactive, copy-on-write)
    in ``child_ids`` — the same contract as ``mesh_area_elements()``.

    Every parameter after ``line_constraints`` is keyword-only: the optional
    switches (``groups``, ``restraints``, ``next_tag``, ``target_length``, …)
    are all passed by keyword by every caller, and the separator keeps a
    positional ``target_length`` from silently binding to ``groups``.

    Args:
        area_elements: ``{area_id: AreaElement}`` with ``.node_ids``,
            ``.thickness``, ``.inactive``.
        area_assignments: ``{area_id: section_name}``.
        nodes: ``{node_id: Node}`` with ``.x``, ``.y``, ``.z``,
            ``.node_tag``.
        area_mesh: ``{area_id: AreaMesh}`` with ``.auto_mesh``,
            ``.max_size``.
        line_constraints: ``{area_id: [(frame_id, node_a, node_b), ...]}`` —
            Frame edges to preserve, keyed by area.  Each tuple contains the
            frame ID (for reference) and the two endpoint node IDs whose
            coordinates are resolved from the *nodes* dict and embedded as
            1D curves in the Gmsh surface.  Build this with
            :func:`constrain_line`.
        groups: Optional ``{group_name: Group}`` — group memberships are
            propagated to sub-elements (each child is appended to every
            group that contained the parent area ID).
        restraints: Optional ``{node_id: Restraint}`` — restrained nodes on
            the area are embedded as 0-D mesh points, and corner restraints
            are propagated to new boundary nodes (bitwise AND of the two
            edge corners; interior nodes take the common DOFs).
        next_tag: First free numeric tag for new nodes and sub-elements
            (seeded above every existing tag).
        target_length: Target mesh element edge length (same units as
            model).  Overridden by ``max_size`` from ``area_mesh`` when
            available.
        recombine: If True, Gmsh recombines triangles into quads via the
            Blossom algorithm.
        verbose: If True, prints Gmsh progress.

    Returns:
        ``(area_elements, area_assignments, nodes, next_tag)`` with the
        same contract as ``mesh_area_elements()`` — original areas are
        marked inactive and new sub-elements are added.
    """
    if not _check_gmsh():
        raise ImportError(
            "gmsh is required for remesh_areas(). "
            "Install with: pip install fea_toolkit[mesh-remesh]"
        )

    import gmsh

    if line_constraints is None:
        line_constraints = {}

    gmsh.initialize()
    if not verbose:
        gmsh.option.set_number("General.Terminal", 0)

    try:
        # ── Coordinate registry populated per-area from corner
        # nodes only, so adjacent areas' shared edges are still
        # deduplicated without collapsing intentionally separate
        # nodes at the same coordinate. ──
        # Role A — exact-coincident dedup: this tight key (1e-6)
        # reuses a node only when the grid point is essentially
        # bit-identical to an existing corner node.  Deliberate:
        # distinct coincident nodes (release/offset/duplicate) must
        # not be collapsed during Gmsh remeshing.
        def _coord_key(x, y, z):
            return (round(x, 6), round(y, 6), round(z, 6))

        _coord_to_id: dict[tuple, str] = {}

        # Seed both counters above every existing tag (the parser uses a
        # shared node/element tag namespace) and the caller's hint, so new
        # Gmsh nodes and sub-elements never collide with existing tags.
        max_node_tag = max((nd.node_tag for nd in nodes.values()), default=0)
        max_area_tag = max((ae.area_tag for ae in area_elements.values()), default=0)
        next_node_tag = max(max_node_tag, max_area_tag, next_tag - 1) + 1
        next_tag = next_node_tag

        for aid, mesh in area_mesh.items():
            if not getattr(mesh, "auto_mesh", False):
                continue
            # Resolve characteristic length: prefer max_size from mesh
            # assignment, fall back to the caller-supplied target_length.
            lc = getattr(mesh, "max_size", 0.0)
            if lc <= 0.0:
                lc = target_length
            if lc <= 0.0:
                continue

            elem = area_elements.get(aid)
            if elem is None or len(getattr(elem, "node_ids", [])) != 4:
                continue
            if getattr(elem, "inactive", False):
                continue

            nids = list(elem.node_ids)
            pts = []
            for nid in nids:
                nd = nodes.get(nid)
                if nd is None:
                    break
                pts.append((nd.x, nd.y, nd.z))
            if len(pts) != 4:
                continue

            # Seed coordinate registry from this area's corner nodes,
            # plus any frame-constraint endpoint nodes already in the
            # registry from previous areas (so shared edges stay connected).
            for nid in nids:
                nd = nodes.get(nid)
                if nd is not None:
                    _coord_to_id[_coord_key(nd.x, nd.y, nd.z)] = nid

            # Each area gets its own Gmsh model so node tags don't
            # accumulate across iterations.
            gmsh.model.add(f"area_{aid}")

            # --- Add corner points to Gmsh model ---
            point_tags = []
            for pt in pts:
                tag = gmsh.model.occ.add_point(*pt, lc)
                point_tags.append(tag)

            # --- Create surface from 4 edges ---
            lines = []
            for k in range(4):
                tag = gmsh.model.occ.add_line(point_tags[k], point_tags[(k + 1) % 4])
                lines.append(tag)
            loop = gmsh.model.occ.add_curve_loop(lines)
            surf = gmsh.model.occ.add_surface_filling(loop)

            # --- Embed line constraints (frame edges) ---
            # A constraint endpoint that is an area corner must reuse the
            # corner's existing OCC point — creating a fresh OCC point at the
            # same coordinate leaves the curve floating off the surface and the
            # mesh cannot be generated.  Mid-edge endpoints are not surface
            # vertices, so they are skipped: preserve those by splitting the
            # area at the frame edge first (``split_areas_at_frame_edges`` /
            # ``split_slabs_at_walls``) or via the GEO-based ``mesh_floors``.
            frame_constraints = line_constraints.get(aid, [])
            constraint_curves: list[int] = []
            if frame_constraints:
                corner_by_coord = {_coord_key(*pt): tag for pt, tag in zip(pts, point_tags)}
                # The four boundary curves already belong to the surface's
                # curve loop.  A frame edge between two *adjacent* corners
                # coincides with one of them, so reuse that curve rather than
                # adding — and embedding — a duplicate (which the mesher cannot
                # resolve).
                boundary_by_pair: dict[tuple[int, int], int] = {}
                for k in range(4):
                    a = point_tags[k]
                    b = point_tags[(k + 1) % 4]
                    boundary_by_pair[(a, b)] = lines[k]
                    boundary_by_pair[(b, a)] = lines[k]
                for fid, nid_a, nid_b in frame_constraints:
                    nd_a = nodes.get(nid_a)
                    nd_b = nodes.get(nid_b)
                    if nd_a is None or nd_b is None:
                        continue
                    pta = (nd_a.x, nd_a.y, nd_a.z)
                    ptb = (nd_b.x, nd_b.y, nd_b.z)
                    ta = corner_by_coord.get(_coord_key(*pta))
                    tb = corner_by_coord.get(_coord_key(*ptb))
                    if ta is None or tb is None:
                        continue  # mid-edge endpoint — not a surface vertex
                    if (ta, tb) in boundary_by_pair:
                        continue  # adjacent corners — already a boundary curve
                    curve = gmsh.model.occ.add_line(ta, tb)
                    constraint_curves.append(curve)
                    # Seed the registry so the mesh node at each endpoint reuses
                    # the frame's existing node rather than creating a duplicate.
                    _coord_to_id[_coord_key(*pta)] = nid_a
                    _coord_to_id[_coord_key(*ptb)] = nid_b

            # ── Collect support points (restrained nodes on this area) ──
            # Restrained nodes lying on the area surface are embedded as 0-D
            # mesh points so columns/walls land on mesh nodes (the same intent
            # as mesh_floors' embedded support points).  A restrained node that
            # coincides with a line constraint (e.g. a support on a diagonal
            # frame edge) is fragmented against that curve below so it becomes a
            # shared vertex; the registry seeding reuses the existing node id, so
            # the shell, the curve and the support share one mesh node.
            support_pts: list[int] = []
            if restraints:
                diag1 = np.array(pts[2]) - np.array(pts[0])
                diag2 = np.array(pts[3]) - np.array(pts[1])
                n_face = np.cross(diag1, diag2)
                n_len = float(np.linalg.norm(n_face))
                if n_len > 1e-12:
                    n_face = n_face / n_len
                    dom = int(np.argmax(np.abs(n_face)))
                    ia, ib = [(1, 2), (2, 0), (0, 1)][dom]
                    poly2d = [(float(p[ia]), float(p[ib])) for p in pts]
                    from ..model.openings import point_in_polygon_2d

                    for nid in restraints:
                        if nid in nids:
                            continue
                        nd = nodes.get(nid)
                        if nd is None:
                            continue
                        p = np.array([nd.x, nd.y, nd.z], dtype=float)
                        if abs(float(np.dot(p - np.array(pts[0]), n_face))) > 1e-3:
                            continue  # off this area's plane
                        if point_in_polygon_2d((float(p[ia]), float(p[ib])), poly2d):
                            support_pts.append(gmsh.model.occ.add_point(nd.x, nd.y, nd.z, lc))
                            # Seed the registry so the mapped mesh node reuses this
                            # existing node id (the shell must connect to the
                            # restrained node, not a duplicate at the same point).
                            _coord_to_id.setdefault(_coord_key(nd.x, nd.y, nd.z), nid)

            gmsh.model.occ.synchronize()

            # A support lying exactly on a line constraint (a restrained node
            # on a diagonal frame edge) must become a *vertex* of that curve:
            # gmsh's mesher hangs reconciling a coincident 0-D point that is not
            # a vertex of the embedded 1-D curve.  Fragment the curves with the
            # support points first, then embed the (possibly split) curves and
            # the points together so the shell, the curve and the support share
            # one mesh node.
            embedded_curves = constraint_curves
            if support_pts and constraint_curves:
                _frag, _map = gmsh.model.occ.fragment(
                    [(1, c) for c in constraint_curves],
                    [(0, p) for p in support_pts],
                    removeObject=False,
                    removeTool=False,
                )
                gmsh.model.occ.synchronize()
                embedded_curves = [t for d, t in _frag if d == 1]
            if embedded_curves:
                gmsh.model.mesh.embed(1, embedded_curves, 2, surf)
            if support_pts:
                gmsh.model.mesh.embed(0, support_pts, 2, surf)

            # --- Mesh settings ---
            gmsh.option.set_number("Mesh.CharacteristicLengthMin", lc * 0.5)
            gmsh.option.set_number("Mesh.CharacteristicLengthMax", lc)
            gmsh.option.set_number("Mesh.Algorithm", 6)  # Frontal Delaunay

            # --- Generate 2D mesh ---
            gmsh.model.mesh.generate(2)

            if recombine:
                gmsh.model.mesh.recombine()

            # --- Extract mesh nodes ---
            node_tags_local, coords, _ = gmsh.model.mesh.getNodes()
            coord_map = dict(zip(node_tags_local, coords.reshape((-1, 3))))

            # Separate corner nodes from interior/edge nodes
            {(round(pt[0], 6), round(pt[1], 6), round(pt[2], 6)) for pt in pts}

            # Get element types and connectivity for this surface
            all_elem_types, _all_elem_tags, all_conn = gmsh.model.mesh.getElements(2, surf)
            quad_conn: list[list[int]] = []
            for etype_idx, etype in enumerate(all_elem_types):
                if etype == 3:  # 4-node quad
                    conn = np.array(all_conn[etype_idx]).reshape((-1, 4))
                    quad_conn.extend(conn.tolist())

            # This API only supports quad meshes — skip if
            # no quads were produced (e.g. recombine=False).
            if not quad_conn:
                gmsh.model.remove()
                continue

            # --- Map Gmsh nodes back to fea_toolkit nodes,
            # reusing any previously-created node at the same coordinate. ---
            sub_node_map: dict[int, str] = {}  # gmsh_tag → fea_toolkit_id
            new_gmsh_nodes: list[tuple[str, np.ndarray]] = []
            for gmsh_tag in node_tags_local:
                coord = coord_map[gmsh_tag]
                key = (round(coord[0], 6), round(coord[1], 6), round(coord[2], 6))
                existing = _coord_to_id.get(key)
                if existing is not None:
                    sub_node_map[gmsh_tag] = existing
                    continue
                # New interior/edge node
                nid = f"{aid}_gmsh_{gmsh_tag}"
                ntag = next_node_tag
                next_node_tag += 1
                from ..model.sap_data import Node

                nodes[nid] = Node(
                    node_id=nid,
                    node_tag=ntag,
                    x=float(coord[0]),
                    y=float(coord[1]),
                    z=float(coord[2]),
                )
                _coord_to_id[key] = nid
                sub_node_map[gmsh_tag] = nid
                new_gmsh_nodes.append((nid, coord))
                next_tag = max(next_tag, ntag + 1)

            # Propagate corner restraints onto new boundary/interior nodes
            # (mirrors mesh_area_elements' _propagate_edge_restraints).
            if restraints and new_gmsh_nodes:
                _propagate_gmsh_edge_restraints(
                    corner_ids=nids,
                    corners=pts,
                    new_nodes=new_gmsh_nodes,
                    restraints=restraints,
                )

            # --- Create sub-area elements from Gmsh quads ---
            sec_name = area_assignments.get(aid, "")
            # Sub-area IDs use sequential ``{aid}_gmsh_{n}`` suffixes.  If
            # this function has been called before with the same
            # ``area_elements`` dict, resume from the next unused suffix so
            # previously generated sub-areas are preserved rather than
            # overwritten.
            prefix = f"{aid}_gmsh_"
            sub_count = 0
            for existing_id in area_elements:
                if existing_id.startswith(prefix):
                    try:
                        sub_count = max(sub_count, int(existing_id[len(prefix) :]) + 1)
                    except ValueError:
                        continue
            # Parent is deactivated on a copy (copy-on-write, matching
            # mesh_area_elements); ``child_ids`` is a fresh list for appends.
            parent = replace(elem, inactive=True, child_ids=list(elem.child_ids))
            # Groups containing the parent propagate to each child.
            parent_groups: list[str] = []
            if groups is not None:
                parent_ref = f"Area:{aid}"
                for gname, g in groups.items():
                    if parent_ref in g.objects:
                        parent_groups.append(gname)
            created_sub_count = 0
            for row in quad_conn:
                sub_id = f"{aid}_gmsh_{sub_count}"
                sub_tag = next_tag
                next_tag += 1
                sub_nodes = [sub_node_map[int(t)] for t in row]
                from ..model.sap_data import AreaElement

                area_elements[sub_id] = AreaElement(
                    area_id=sub_id,
                    area_tag=sub_tag,
                    node_ids=sub_nodes,
                    thickness=getattr(elem, "thickness", 0.0),
                    parent_id=aid,
                )
                parent.child_ids.append(sub_id)
                if sec_name:
                    area_assignments[sub_id] = sec_name
                if parent_groups:
                    sub_ref = f"Area:{sub_id}"
                    for gname in parent_groups:
                        groups[gname].objects.append(sub_ref)
                sub_count += 1
                created_sub_count += 1

            # Only mark original as inactive when at least one new
            # 4-node quad element was actually created in this call
            # (pre-existing sub-areas from earlier calls don't count).
            if created_sub_count > 0:
                area_elements[aid] = parent

            # Remove this area's Gmsh model so the next iteration
            # starts fresh (no node-tag carryover).
            gmsh.model.remove()

    finally:
        gmsh.finalize()
    return area_elements, area_assignments, nodes, next_tag


def constrain_line(
    area_id: str,
    frame_id: str,
    node_a: str,
    node_b: str,
    nodes: dict[str, Any],
    constraints: dict[str, list[tuple[str, str, str]]],
) -> None:
    """Register a frame element edge as a line constraint for a given area.

    This is a convenience helper to build the ``line_constraints`` dict
    for :func:`remesh_areas`.  Call it for each frame element whose
    endpoints lie on (or cross) the area's boundary.

    Args:
        area_id: The area element ID to constrain.
        frame_id: The frame element ID (for reference).
        node_a: Node ID of one end of the frame edge.
        node_b: Node ID of the other end.
        nodes: ``{node_id: Node}`` — used to resolve coordinates for
            deduplication.
        constraints: The ``line_constraints`` dict being built (modified
            in place).  Values are lists of ``(frame_id, node_a, node_b)``
            tuples.
    """
    if area_id not in constraints:
        constraints[area_id] = []
    constraints[area_id].append((frame_id, node_a, node_b))
