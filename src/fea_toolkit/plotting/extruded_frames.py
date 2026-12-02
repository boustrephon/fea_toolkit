"""Vectorised construction of extruded frame meshes (no PyVista import).

Turns a list of :class:`~fea_toolkit.plotting.renderers.base.FrameGeom` into one
combined ``(points, faces, colours)`` triple by sweeping each member's section
cross-section along its axis.  Two detail levels are offered:

* ``"plates"`` — the efficient path.  Thin-walled sections become their open
  plate mid-lines (an I-section is three plates), solid sections become their
  open perimeter sides, and circular sections become an open tube.  No end caps,
  so a large model costs far fewer faces than a closed sweep.
* ``"solid"`` — the closed perimeter (matching Rhino's ``Extrusion.Create``),
  with end caps.

The construction is fully vectorised and batched into a single mesh: member axes
are computed in one pass, and members are grouped by section so each unique
cross-section is swept in one broadcast over every member that uses it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import numpy as np

from ..model.geometry import get_local_axes
from ..model.section_profiles import section_plates, section_profile_outline

__all__ = ["ExtrudedMesh", "build_extruded_frame_mesh", "build_link_mesh", "local_axes_batch"]


@dataclass
class ExtrudedMesh:
    """The combined mesh for every extruded member.

    Attributes:
        points: ``(N, 3)`` vertex coordinates.
        faces: Flat VTK faces array — ``[n, i0, i1, ...]`` per face.
        face_colors: ``(F, 3)`` one RGB row per face, aligned with the faces in
            *faces*.
    """

    points: np.ndarray
    faces: np.ndarray
    face_colors: np.ndarray


def local_axes_batch(
    axes: np.ndarray, angles: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorised ``(vx, vy, vz)`` for ``M`` member axes.

    Matches :func:`~fea_toolkit.model.geometry.get_local_axes` for every row —
    including the vertical-member ``local_x × global_X`` fallback (≡ ±global Y)
    and the rotation about the local x-axis — but in one numpy pass over the
    whole model.

    Args:
        axes: ``(M, 3)`` member axis vectors (I→J, need not be unit).
        angles: ``(M,)`` rotation about the local x-axis, degrees.

    Returns:
        ``(vx, vy, vz)`` — each ``(M, 3)`` of unit, orthonormal vectors.
    """
    axes = np.asarray(axes, dtype=float)
    angles = np.asarray(angles, dtype=float)
    if axes.ndim == 1:
        axes = axes[None, :]
        angles = np.atleast_1d(angles)

    norm = np.linalg.norm(axes, axis=1)
    norm = np.where(norm < 1e-12, 1.0, norm)
    vx = axes / norm[:, None]

    global_y = np.array([0.0, 1.0, 0.0])
    global_z = np.array([0.0, 0.0, 1.0])

    cos_sim = vx @ global_z
    vertical = np.abs(cos_sim) > 0.9999

    # Default vecxz = cross(local_x, global_Z); a vertical member uses
    # cross(local_x, global_X) (≡ ±global_Y).
    vecxz = np.cross(vx, global_z)
    sign = np.where(cos_sim > 0.0, 1.0, -1.0)
    vecxz[vertical] = global_y * sign[vertical, None]
    # Project out any axial component (near-vertical members).
    vecxz = vecxz - np.einsum("ij,ij->i", vecxz, vx)[:, None] * vx

    # Rodrigues rotation about vx by *angle*; angle=0 leaves vecxz unchanged.
    theta = np.deg2rad(angles)
    c = np.cos(theta)
    s = np.sin(theta)
    vecxz = vecxz * c[:, None] + np.cross(vx, vecxz) * s[:, None]

    vz = vecxz / np.linalg.norm(vecxz, axis=1)[:, None]
    vy = np.cross(vz, vx)
    vy = vy / np.linalg.norm(vy, axis=1)[:, None]
    return vx, vy, vz


def _shrunk_segment_batch(starts: np.ndarray, ends: np.ndarray, shrink: float):
    """Pull each segment's endpoints toward its midpoint by *shrink*.

    Args:
        starts: Member start points, ``(M, 3)``.
        ends: Member end points, ``(M, 3)``.
        shrink: Fraction of the original length to keep (``1.0`` = no shrink).

    Returns:
        ``(shrunk_starts, shrunk_ends)`` — the endpoints pulled toward each
        segment's midpoint by *shrink*, each ``(M, 3)``.  When *shrink* is
        ``>= 1.0`` the inputs are returned unchanged.
    """
    if shrink >= 1.0:
        return starts, ends
    mid = (starts + ends) * 0.5
    return mid + (starts - mid) * shrink, mid + (ends - mid) * shrink


def _circle_ring(radius: float, segments: int) -> np.ndarray:
    """``(segments, 2)`` points around a circle (open — no closing duplicate).

    Args:
        radius: Circle radius.
        segments: Number of points on the ring.

    Returns:
        ``(segments, 2)`` array of ``(x, y)`` points, evenly spaced around the
        circle without a closing duplicate.
    """
    theta = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
    return np.column_stack([radius * np.cos(theta), radius * np.sin(theta)])


def _swap_profile_columns(pts: np.ndarray) -> np.ndarray:
    """Swap a profile's ``(width, depth)`` columns to ``(depth, width)``.

    The shared section-profile functions emit ``(x, y) = (width, depth)``.
    :func:`_sweep_mesh` maps column 0 onto the member's local *y* axis (``vy``)
    and column 1 onto its local *z* axis (``vz``), so swapping here places the
    section's *depth* on the major (local-y) axis and its *width* on the minor
    (local-z) axis — matching CSI, the OpenSees fibre-section patches and Rhino.
    Without it a non-square section renders rotated 90° about the member axis.
    """
    return np.ascontiguousarray(pts[:, ::-1])


def _sweeps(
    section: Any,
    detail: str,
    circle_segments: int,
    materials: Optional[dict] = None,
) -> list[tuple[np.ndarray, bool, bool, list[np.ndarray]]]:
    """The ``(points, closed, caps, inners)`` sweeps for one section.

    ``"plates"`` produces the open plate decomposition (no caps); ``"solid"``
    produces the closed perimeter (with caps).  Each sweep's *points* are the
    cross-section coordinates in the local YZ plane, ``(P, 2)`` with column 0
    along the member's local *y* axis (depth) and column 1 along its local *z*
    axis (width); a hollow section carries its inner boundaries in *inners* so
    the sweep can seal the material between each pair of loops with annular
    caps.  A multi-region section contributes one sweep per region.

    Args:
        section: The section to sweep.
        detail: ``"plates"`` (open plates, no caps) or ``"solid"`` (closed
            perimeter, with caps).
        circle_segments: Number of sides used to approximate a circular section.

    Returns:
        A list of ``(points, closed, caps, inners)`` tuples, one per sweep.
    """
    if detail == "plates":
        polylines = section_plates(section, circle_segments=circle_segments, materials=materials)
        sweeps: list[tuple[np.ndarray, bool, bool, list[np.ndarray]]] = []
        for poly in polylines:
            pts = _swap_profile_columns(np.asarray(poly, dtype=float))
            if pts.shape[0] > 2:
                # An open tube (a circular section's perimeter) — closed loop, no caps.
                sweeps.append((pts, True, False, []))
            else:
                # A flat plate — one open edge.
                sweeps.append((pts, False, False, []))
        return sweeps

    outline = section_profile_outline(section, materials)
    if outline is None:
        return []
    kind, value = outline
    if kind == "circle":
        return [(_circle_ring(float(value), circle_segments), True, True, [])]
    if kind == "regions":
        return [
            (
                _swap_profile_columns(np.asarray(outer, dtype=float)),
                True,
                True,
                [_swap_profile_columns(np.asarray(h, dtype=float)) for h in holes],
            )
            for outer, holes in value
        ]
    if isinstance(value, tuple):
        # Hollow section (e.g. a box): sweep the outer and inner boundaries as
        # two closed tubes and seal the material between them with annular caps,
        # so the inner boundary stays a hole in the solid.  The inner loop is
        # reversed inside ``_sweep_mesh`` so its faces point into the void.
        outer, inner = value
        return [
            (
                _swap_profile_columns(np.asarray(outer, dtype=float)),
                True,
                True,
                [_swap_profile_columns(np.asarray(inner, dtype=float))],
            )
        ]
    return [(_swap_profile_columns(np.asarray(value, dtype=float)), True, True, [])]


def _sweep_mesh(
    pts2d: np.ndarray,
    closed: bool,
    caps: bool,
    s0: np.ndarray,
    s1: np.ndarray,
    vy: np.ndarray,
    vz: np.ndarray,
    inners: Optional[list[np.ndarray]] = None,
) -> tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]:
    """Sweep one cross-section over ``M`` members.

    Args:
        pts2d: Cross-section coordinates in the local YZ plane, ``(P, 2)``.
        closed: Whether the cross-section is a closed loop (otherwise an open
            polyline is swept).
        caps: Whether to append end caps (only valid when *closed*).
        s0: Member start points, ``(M, 3)``.
        s1: Member end points, ``(M, 3)``.
        vy: Member local Y axes, ``(M, 3)``.
        vz: Member local Z axes, ``(M, 3)``.
        inners: Optional inner boundaries, each ``(Q, 2)``, for a hollow or
            multi-region section.  Each is swept as a second tube whose faces
            point into the void (its reversal follows the outer loop's winding)
            and, when *caps* is set and the loop shares the outer's vertex count
            (``Q == P``), annular caps join the two rings at each end, leaving
            the void open.  When the counts differ, that hole's caps are omitted.

    Returns:
        ``(points, quads, caps)`` — ``points`` is ``(K, 3)`` the combined
        vertex array, ``quads`` is ``(Q, 4)`` vertex indices into *points*, and
        ``caps`` is ``(2M, P)`` (solid disk caps) or ``(2M*P, 4)`` (annular
        quad caps) vertex indices into *points*, or ``None`` when no caps are
        produced.
    """
    M = s0.shape[0]

    def _loop_quads(loop: np.ndarray, loop_closed: bool) -> tuple[np.ndarray, np.ndarray]:
        """Side-wall quads for one loop; returns ``(points, quads)``."""
        P_ = loop.shape[0]
        if loop_closed:
            i0 = np.arange(P_)
            i1 = (i0 + 1) % P_
        else:
            i0 = np.arange(P_ - 1)
            i1 = i0 + 1
        p0 = loop[i0]  # (E, 2)
        p1 = loop[i1]  # (E, 2)
        o0 = p0[:, 0:1, None] * vy[None, :, :] + p0[:, 1:2, None] * vz[None, :, :]
        o1 = p1[:, 0:1, None] * vy[None, :, :] + p1[:, 1:2, None] * vz[None, :, :]
        b0 = s0[None, :, :] + o0
        b1 = s0[None, :, :] + o1
        t0 = s1[None, :, :] + o0
        t1 = s1[None, :, :] + o1
        corners = np.stack([b0, b1, t1, t0], axis=2)  # (E, M, 4, 3)
        pts = corners.reshape(-1, 3)  # (E*M*4, 3)
        base = np.arange(corners.shape[0] * corners.shape[1], dtype=np.int64) * 4
        quads = np.stack([base, base + 1, base + 2, base + 3], axis=1)  # (E*M, 4)
        return pts, quads

    points, quads = _loop_quads(pts2d, closed)

    caps_arr: Optional[np.ndarray] = None

    if inners:
        # Hollow section: sweep each inner boundary as a second tube whose faces
        # point into the void, then seal the material between the outer ring and
        # each inner ring with annular quad caps where the two loops share a
        # vertex count.  Both the inner-tube reversal and the cap winding follow
        # the outer loop's signed area, so a clockwise profile still gets
        # outward-facing caps.  A hole whose vertex count differs from the
        # outer's leaves its ends open — annular caps would need annulus
        # triangulation, which is not implemented.
        P = pts2d.shape[0]
        i0 = np.arange(P)
        i1 = (i0 + 1) % P
        signed_area = 0.5 * np.sum(pts2d[i0, 0] * pts2d[i1, 1] - pts2d[i1, 0] * pts2d[i0, 1])
        ccw = signed_area >= 0.0
        for inner in inners:
            # A CCW outer pairs with a reversed (CW) inner so the inner tube
            # faces into the void; a CW outer's inner loop already points right.
            inner_pts, inner_quads = _loop_quads(inner[::-1] if ccw else inner, True)
            inner_offset = points.shape[0]
            points = np.concatenate([points, inner_pts], axis=0)
            quads = np.concatenate([quads, inner_quads + inner_offset], axis=0)

        if caps:
            # Only holes whose vertex count matches the outer's can be capped
            # (annulus triangulation is not implemented); when none match, skip
            # the cap vertices entirely so no unused points are appended.
            matchable = [inner for inner in inners if inner.shape[0] == P]
            if not matchable:
                return points, quads, None
            o_all = pts2d[:, 0:1, None] * vy[None, :, :] + pts2d[:, 1:2, None] * vz[None, :, :]
            o_bottom = (s0[None, :, :] + o_all).reshape(P * M, 3)
            o_top = (s1[None, :, :] + o_all).reshape(P * M, 3)
            cap_side = points.shape[0]
            points = np.concatenate([points, o_bottom, o_top], axis=0)
            o_ring = (np.arange(M)[None, :] + np.arange(P)[:, None] * M).T  # (M, P)
            o_bottom_idx = o_ring + cap_side
            o_top_idx = o_ring + cap_side + P * M

            parts: list[np.ndarray] = []
            cursor = points.shape[0]
            for inner in matchable:
                Q = inner.shape[0]
                i_all = inner[:, 0:1, None] * vy[None, :, :] + inner[:, 1:2, None] * vz[None, :, :]
                i_bottom = (s0[None, :, :] + i_all).reshape(Q * M, 3)
                i_top = (s1[None, :, :] + i_all).reshape(Q * M, 3)
                points = np.concatenate([points, i_bottom, i_top], axis=0)
                i_ring = (np.arange(M)[None, :] + np.arange(Q)[:, None] * M).T  # (M, Q)
                i_bottom_idx = i_ring + cursor
                i_top_idx = i_ring + cursor + Q * M
                cursor += 2 * Q * M

                # The outer and inner loops share a vertex count, so edge j of
                # the outer ring pairs with edge j of the inner ring.
                E = P
                j = np.arange(E)
                jn = (j + 1) % E
                top_faces = np.stack(
                    [o_top_idx[:, j], o_top_idx[:, jn], i_top_idx[:, jn], i_top_idx[:, j]],
                    axis=2,
                ).reshape(M * E, 4)
                bottom_faces = np.stack(
                    [
                        o_bottom_idx[:, j],
                        i_bottom_idx[:, j],
                        i_bottom_idx[:, jn],
                        o_bottom_idx[:, jn],
                    ],
                    axis=2,
                ).reshape(M * E, 4)
                if not ccw:
                    top_faces = top_faces[:, ::-1]
                    bottom_faces = bottom_faces[:, ::-1]
                parts.append(np.concatenate([bottom_faces, top_faces], axis=0))
            if parts:
                caps_arr = np.concatenate(parts, axis=0)

        return points, quads, caps_arr

    # Solid (single) loop: a disk cap per end, wound outward based on the
    # profile's signed area, so CCW and CW profiles both get outward normals.
    if caps and closed:
        P = pts2d.shape[0]
        i0 = np.arange(P)
        i1 = (i0 + 1) % P
        signed_area = 0.5 * np.sum(pts2d[i0, 0] * pts2d[i1, 1] - pts2d[i1, 0] * pts2d[i0, 1])
        o_all = pts2d[:, 0:1, None] * vy[None, :, :] + pts2d[:, 1:2, None] * vz[None, :, :]
        bottom = (s0[None, :, :] + o_all).reshape(P * M, 3)
        top = (s1[None, :, :] + o_all).reshape(P * M, 3)
        side_vertices = points.shape[0]
        points = np.concatenate([points, bottom, top], axis=0)
        ring = (np.arange(M)[None, :] + np.arange(P)[:, None] * M).T  # (M, P)
        # Offset both rings past the swept side vertices so they index the
        # appended cap vertices.  Reverse whichever ring needs the opposite
        # winding: a CCW profile (positive area) winds outward at the top, so
        # the bottom ring is reversed; a CW profile is the mirror image.
        ccw = signed_area >= 0.0
        if ccw:
            bottom_ring = ring[:, ::-1] + side_vertices
            top_ring = ring + side_vertices + P * M
        else:
            bottom_ring = ring + side_vertices
            top_ring = ring[:, ::-1] + side_vertices + P * M
        caps_arr = np.concatenate([bottom_ring, top_ring], axis=0)  # (2M, P)

    return points, quads, caps_arr


def build_extruded_frame_mesh(
    frames: list[Any],
    sections: dict[str, Any],
    colors: dict[str, tuple[float, float, float]],
    *,
    detail: str = "plates",
    circle_segments: int = 8,
    shrink: float = 1.0,
    materials: Optional[dict] = None,
    element_colors: Optional[dict[str, tuple[float, float, float]]] = None,
) -> ExtrudedMesh:
    """Build one combined mesh for every member's extruded section.

    Args:
        frames: The members to draw (each exposes ``start``, ``end``, ``section``
            and ``angle``).
        sections: ``{section_name: Section}`` — the model's sections.
        colors: ``{section_name: (r, g, b)}`` — RGB in 0..1.
        detail: ``"plates"`` (efficient, no caps) or ``"solid"`` (closed, caps).
        circle_segments: Sides used to approximate a circular section.
        shrink: Display shrink toward each member's midpoint (``1.0`` = true).
        materials: Optional ``{name: Material}`` mapping, used to back-calculate
            a zero-dimension section's outline.
        element_colors: Optional ``{frame_elem_id: (r, g, b)}`` recolouring each
            member by its own id instead of its section colour.  Members of one
            section that carry different colours are swept separately.

    Returns:
        An :class:`ExtrudedMesh`, or an empty mesh when nothing can be swept.
    """
    n = len(frames)
    empty = ExtrudedMesh(
        points=np.zeros((0, 3)),
        faces=np.zeros(0, dtype=np.int64),
        face_colors=np.zeros((0, 3)),
    )
    if n == 0:
        return empty

    starts = np.array([f.start for f in frames], dtype=float)
    ends = np.array([f.end for f in frames], dtype=float)
    angles = np.array([float(getattr(f, "angle", 0.0)) for f in frames], dtype=float)
    s0, s1 = _shrunk_segment_batch(starts, ends, shrink)
    _vx, vy, vz = local_axes_batch(s1 - s0, angles)

    groups: dict[tuple, list[int]] = {}
    for i, f in enumerate(frames):
        if element_colors is not None and f.elem_id in element_colors:
            rgb = element_colors[f.elem_id]
        elif element_colors is not None:
            # A frame omitted from the per-element map falls back to grey — the
            # same fallback PyVistaRenderer.render_frames uses — so the line
            # skeleton and the extruded solid agree on uncoloured members.
            rgb = (0.5, 0.5, 0.5)
        else:
            rgb = colors.get(f.section, (0.5, 0.5, 0.5))
        groups.setdefault((f.section, rgb), []).append(i)

    points_parts: list[np.ndarray] = []
    faces_parts: list[np.ndarray] = []
    color_parts: list[np.ndarray] = []
    vertex_offset = 0

    for (sec_name, rgb), member_idx in groups.items():
        idxs = np.asarray(member_idx, dtype=int)
        section = sections.get(sec_name)
        if section is None:
            # A section referenced by a frame but absent from the model's section
            # dict has nothing to sweep — skip it so rendering continues.
            continue
        sweeps = _sweeps(section, detail, circle_segments, materials)
        if not sweeps:
            continue
        for pts2d, closed, caps, inners in sweeps:
            points, quads, caps_arr = _sweep_mesh(
                pts2d, closed, caps, s0[idxs], s1[idxs], vy[idxs], vz[idxs], inners=inners
            )
            if len(points) == 0:
                continue
            q = quads + vertex_offset
            faces: list[np.ndarray] = []
            n_faces = q.shape[0]
            if n_faces:
                quad_faces = np.empty((n_faces, 5), dtype=np.int64)
                quad_faces[:, 0] = 4
                quad_faces[:, 1:] = q
                faces.append(quad_faces)
            if caps_arr is not None and caps_arr.shape[0]:
                c = caps_arr + vertex_offset
                cap_faces = np.empty((c.shape[0], c.shape[1] + 1), dtype=np.int64)
                cap_faces[:, 0] = c.shape[1]
                cap_faces[:, 1:] = c
                faces.append(cap_faces)
                n_faces += c.shape[0]

            points_parts.append(points)
            faces_parts.append(np.concatenate([f.ravel() for f in faces]))
            color_parts.append(np.tile(rgb, (n_faces, 1)))
            vertex_offset += len(points)

    if not points_parts:
        return empty
    return ExtrudedMesh(
        points=np.concatenate(points_parts, axis=0),
        faces=np.concatenate(faces_parts, axis=0),
        face_colors=np.concatenate(color_parts, axis=0),
    )


def _link_axes(link: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Resolved local ``(vx, vy, vz)`` axes for *link*, with a safe fallback.

    Prefers the link's own resolved axes; falls back to the I→J geometry (via
    :func:`~fea_toolkit.model.geometry.get_local_axes`), and finally to the
    global axes for a zero-length link that could not be oriented.
    """
    vx, vy, vz = link.vx, link.vy, link.vz
    if vx is not None and vy is not None and vz is not None:
        return (
            np.asarray(vx, dtype=float),
            np.asarray(vy, dtype=float),
            np.asarray(vz, dtype=float),
        )
    axis = np.asarray(link.end, dtype=float) - np.asarray(link.start, dtype=float)
    if float(np.linalg.norm(axis)) > 1e-12:
        return get_local_axes(axis, 0.0)
    return (
        np.array([1.0, 0.0, 0.0]),
        np.array([0.0, 1.0, 0.0]),
        np.array([0.0, 0.0, 1.0]),
    )


def build_link_mesh(
    links: list[Any],
    colors: dict[str, tuple[float, float, float]],
    shrink: float = 1.0,
) -> ExtrudedMesh:
    """Build one combined mesh for every link's oriented box.

    Each link becomes a rectangular box swept along its local-1 axis: a length
    link sweeps from its I to J joint, a zero-length link sweeps a short box
    centred on its node.  The cross-section is ``2·depth_half`` ×
    ``2·breadth_half`` in the local 2/3 plane, so the box's proportions reflect
    the link's directional stiffnesses and its orientation the local axes.

    Args:
        links: The links to draw (each exposes ``start``, ``end``,
            ``zero_length``, ``vx``/``vy``/``vz``, ``axial_half``,
            ``depth_half``, ``breadth_half`` and ``property``).
        colors: ``{property_name: (r, g, b)}`` — RGB in 0..1.
        shrink: Display shrink toward each link's midpoint (``1.0`` = true
            geometry), matching the pickable centreline's shrink so the box
            lines up with it and with the selection highlight.

    Returns:
        An :class:`ExtrudedMesh`, or an empty mesh when nothing can be drawn.
    """
    empty = ExtrudedMesh(
        points=np.zeros((0, 3)),
        faces=np.zeros(0, dtype=np.int64),
        face_colors=np.zeros((0, 3)),
    )
    if not links:
        return empty

    points_parts: list[np.ndarray] = []
    faces_parts: list[np.ndarray] = []
    color_parts: list[np.ndarray] = []
    vertex_offset = 0

    for link in links:
        depth_half = float(link.depth_half or 0.0)
        breadth_half = float(link.breadth_half or 0.0)
        if depth_half <= 0.0 or breadth_half <= 0.0:
            continue
        vx, vy, vz = _link_axes(link)
        start = np.asarray(link.start, dtype=float)
        if link.zero_length:
            half = float(link.axial_half or 0.0)
            s0 = (start - vx * half)[None, :]
            s1 = (start + vx * half)[None, :]
        else:
            s0 = start[None, :]
            s1 = np.asarray(link.end, dtype=float)[None, :]
        s0, s1 = _shrunk_segment_batch(s0, s1, shrink)

        # The rectangle in the local 2/3 plane: column 0 is local-2 (depth),
        # column 1 is local-3 (breadth), matching ``_sweep_mesh``'s mapping.
        pts2d = np.array(
            [
                (-depth_half, -breadth_half),
                (depth_half, -breadth_half),
                (depth_half, breadth_half),
                (-depth_half, breadth_half),
            ],
            dtype=float,
        )
        points, quads, caps_arr = _sweep_mesh(
            pts2d, True, True, s0, s1, vy[None, :], vz[None, :], inners=None
        )
        if len(points) == 0:
            continue

        q = quads + vertex_offset
        faces: list[np.ndarray] = []
        n_faces = q.shape[0]
        if n_faces:
            quad_faces = np.empty((n_faces, 5), dtype=np.int64)
            quad_faces[:, 0] = 4
            quad_faces[:, 1:] = q
            faces.append(quad_faces)
        if caps_arr is not None and caps_arr.shape[0]:
            c = caps_arr + vertex_offset
            cap_faces = np.empty((c.shape[0], c.shape[1] + 1), dtype=np.int64)
            cap_faces[:, 0] = c.shape[1]
            cap_faces[:, 1:] = c
            faces.append(cap_faces)
            n_faces += c.shape[0]

        rgb = colors.get(link.property, (0.5, 0.5, 0.5))
        points_parts.append(points)
        faces_parts.append(np.concatenate([f.ravel() for f in faces]))
        color_parts.append(np.tile(rgb, (n_faces, 1)))
        vertex_offset += len(points)

    if not points_parts:
        return empty
    return ExtrudedMesh(
        points=np.concatenate(points_parts, axis=0),
        faces=np.concatenate(faces_parts, axis=0),
        face_colors=np.concatenate(color_parts, axis=0),
    )
