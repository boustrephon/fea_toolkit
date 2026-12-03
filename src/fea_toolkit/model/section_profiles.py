"""Frame-section cross-section outlines — pure geometry, no backend.

The profile polygons for frame sections, kept free of any Rhino / PyVista
import so a section can be extruded to a solid in either backend.  These are the
single source of truth: :mod:`fea_toolkit.rhino.geometry` wraps them into Rhino
curves for ``Extrusion.Create``, and a PyVista renderer can sweep them into
extruded solid actors.

The convention: the profile lives in the section's local **YZ** plane, with
``x = width`` (along the element's local *z* axis) and ``y = depth`` (along the
element's local *y* axis) — the same convention :mod:`fea_toolkit.rhino.geometry`
uses.  The section's *depth* is its major (strong-axis) dimension, sitting on
the local 2-axis, and its *width* the minor dimension on the local 3-axis,
matching CSI and the OpenSees fibre-section patches.
"""

from __future__ import annotations

import math
import warnings
from typing import Any, Optional, Union

from .sap_data import (
    BoxSection,
    ChannelSection,
    CircularSection,
    ConcreteCircularSection,
    ConcreteRectangularSection,
    ISection,
    PipeSection,
    RectangularSection,
    SDSection,
    Section,
)
from .section_display import back_calc_display_box
from .section_properties import polygon_props

__all__ = [
    "ProfileOutline",
    "profile_box",
    "profile_channel",
    "profile_i",
    "profile_rect",
    "section_plates",
    "section_profile_outline",
]


def profile_rect(depth: float, bf: float) -> list[tuple[float, float]]:
    """Solid rectangular profile in the YZ plane.

    Args:
        depth: Section depth — the profile's extent along the element's local
            *y* axis (the profile's ``y`` coordinate).
        bf: Section breadth / flange width — the profile's extent along the
            element's local *z* axis (the profile's ``x`` coordinate).

    Returns:
        A ``list`` of four ``(x, y)`` points, one per corner, tracing the
        rectangle **clockwise** in the YZ plane.
    """
    h, w = depth / 2.0, bf / 2.0
    return [(-w, -h), (-w, h), (w, h), (w, -h)]


def profile_i(depth: float, bf: float, tf: float, tw: float) -> list[tuple[float, float]]:
    """I / wide-flange profile in the YZ plane.

    Args:
        depth: Section depth (overall height along the local *y* axis).
        bf: Flange width (overall breadth along the local *z* axis).
        tf: Flange thickness.
        tw: Web thickness.

    Returns:
        A ``list`` of twelve ``(x, y)`` points tracing the I outline —
        flanges and web as one closed perimeter — **counter-clockwise** in the
        YZ plane.
    """
    h = depth / 2.0
    w = bf / 2.0
    wi = tw / 2.0
    fi = h - tf
    return [
        (-w, -h),
        (w, -h),
        (w, -fi),
        (wi, -fi),
        (wi, fi),
        (w, fi),
        (w, h),
        (-w, h),
        (-w, fi),
        (-wi, fi),
        (-wi, -fi),
        (-w, -fi),
    ]


def profile_box(
    depth: float, bf: float, tf: float, tw: float
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Box / RHS (hollow rectangle) profile in the YZ plane.

    Args:
        depth: Section depth (overall height along the local *y* axis).
        bf: Section breadth (overall width along the local *z* axis).
        tf: Wall (flange) thickness.
        tw: Wall (web) thickness.

    Returns:
        The outer and inner boundaries as two separate closed loops, a
        ``tuple`` ``(outer, inner)`` with *outer* first — each loop a ``list``
        of four ``(x, y)`` points.  The inner loop is the box's void; returning
        it separately lets an extrusion consumer keep it as a hole instead of
        tracing a self-intersecting single path that opens the left wall.
    """
    h = depth / 2.0
    w = bf / 2.0
    hi = h - tf
    wi = w - tw
    outer = [(-w, -h), (w, -h), (w, h), (-w, h)]
    inner = [(-wi, -hi), (wi, -hi), (wi, hi), (-wi, hi)]
    return outer, inner


def profile_channel(depth: float, bf: float, tf: float, tw: float) -> list[tuple[float, float]]:
    """Channel / C-section profile in the YZ plane (CW winding).

    Args:
        depth: Section depth (overall height along the local *y* axis).
        bf: Flange width (overall breadth along the local *z* axis).
        tf: Flange thickness.
        tw: Web thickness.

    Returns:
        A ``list`` of eight ``(x, y)`` points tracing the channel outline
        **clockwise** in the YZ plane.
    """
    h = depth / 2.0
    w = bf / 2.0
    fi = h - tf
    wi = tw / 2.0
    return [
        (-w, -h),
        (-w, h),
        (w, h),
        (w, fi),
        (wi, fi),
        (wi, -fi),
        (w, -fi),
        (w, -h),
    ]


#: The shape a :func:`section_profile_outline` returns — a polygonal
#: ``("polygon", [(x, y), ...])``, a hollow ``("polygon", (outer, inner))``
#: (where *outer* and *inner* are two closed loops), a ``("circle", radius)``
#: pair, or a multi-region ``("regions", [(outer, [holes...]), ...])`` list
#: (one outer boundary plus its holes per disjoint solid part).  A single
#: union rather than a dataclass keeps the Rhino / PyVista call sites plain.
ProfileOutline = tuple[str, Any]

#: One extruded region: an outer boundary loop plus zero or more holes (all
#: closed ``(x, y)`` loops in the profile convention).
Region = tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]


# ── Section Designer (SD) polygon helpers ──
# ``SDSection.polygons`` stores each material's closed corner loop in
# ``(local 2, local 3)`` order (the E2K ``(SD Y, SD X)`` mapping); the profile
# convention used by the other helpers is ``(x, y)`` = ``(local 3, local 2)``.


def _loop_sides(loop: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """The perimeter edges of a closed loop, as open two-point polylines."""
    n = len(loop)
    return [[loop[i], loop[(i + 1) % n]] for i in range(n)]


def _point_in_loop(pt: tuple[float, float], loop: list[tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test (on-boundary counts as inside)."""
    x, y = pt
    inside = False
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            x_cross = (x1 - x0) * (y - y0) / (y1 - y0) + x0
            if x < x_cross:
                inside = not inside
    return inside


def _loop_inside(inner: list[tuple[float, float]], outer: list[tuple[float, float]]) -> bool:
    """True when every vertex of *inner* lies inside (or on) *outer*."""
    return all(_point_in_loop(pt, outer) for pt in inner)


def _simplify_loop(loop: list[tuple[float, float]], scale: float) -> list[tuple[float, float]]:
    """Canonical boundary: drop duplicate and redundant collinear vertices.

    Two loops that trace the same boundary with different vertex counts (e.g. a
    rectangle authored with four corners vs the same rectangle subdivided with
    collinear midpoints) must still compare as coincident, so the boundary
    comparison in :func:`_loops_coincident` first canonicalises each loop:
    consecutive duplicates are removed, then collinear vertices are dropped one
    at a time — re-checking the neighbours that became adjacent after each
    removal — never reducing a valid loop below three vertices.

    Args:
        loop: A closed ``(y, z)`` corner list.
        scale: A length scale (``sqrt(area)``) for the collinearity tolerance.

    Returns:
        The simplified corner list (same winding as the input).
    """
    if len(loop) < 3:
        return list(loop)
    tol = 1e-6 * scale if scale > 0 else 1e-12

    # Drop consecutive duplicates, wrap-aware (a closed loop may repeat its
    # first vertex as the last).
    pts: list[tuple[float, float]] = []
    for pt in loop:
        if pts and math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) <= tol:
            continue
        pts.append(pt)
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= tol:
        pts.pop()
    if len(pts) < 3:
        return pts

    # Drop collinear interior vertices, re-checking the updated neighbours after
    # each removal (dropping one vertex can make its two neighbours collinear),
    # and never reducing a valid loop below three vertices.  A worklist of
    # affected indices keeps this O(N): each removal only re-queues the two
    # neighbours that became adjacent, so a finely-discretised smooth curve
    # (e.g. an 8192-point circle) is simplified in one sweep instead of
    # collapsing below three corners.
    n = len(pts)
    nxt = [(i + 1) % n for i in range(n)]
    prev = [(i - 1) % n for i in range(n)]
    alive = [True] * n
    remaining = n

    def _collinear(i: int) -> bool:
        a = pts[prev[i]]
        b = pts[i]
        c = pts[nxt[i]]
        cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        seg = max(
            math.hypot(b[0] - a[0], b[1] - a[1]),
            math.hypot(c[0] - a[0], c[1] - a[1]),
            1e-12,
        )
        return abs(cross) <= tol * seg

    todo = list(range(n))
    while todo and remaining > 3:
        i = todo.pop()
        if not alive[i]:
            continue
        if not _collinear(i):
            continue
        alive[i] = False
        remaining -= 1
        p = prev[i]
        nx = nxt[i]
        nxt[p] = nx
        prev[nx] = p
        todo.append(p)
        todo.append(nx)

    return [pts[i] for i in range(n) if alive[i]]


def _loops_coincident(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> bool:
    """True when two loops trace the same boundary (equal area, centroid and corners).

    Coincident loops — a pipe's inner hole and the grout circle that fills it,
    or a grout opening and the steel core that fills it — share geometry but
    opposite roles, so they must not count as mutually containing (see
    :func:`_loop_depths`).  Area and centroid equality alone is not enough: two
    distinct boundaries (e.g. a square and a circle) can share both, so the
    corner points must also match before the loops are treated as coincident.
    """
    pa = polygon_props(a)
    pb = polygon_props(b)
    area = max(abs(pa["A"]), abs(pb["A"]))
    if area == 0.0:
        return False
    if abs(pa["A"] - pb["A"]) > 1e-6 * area:
        return False
    scale = math.sqrt(area)
    if math.hypot(pa["cy"] - pb["cy"], pa["cz"] - pb["cz"]) > 1e-6 * scale:
        return False
    # Boundary-geometry check: every corner of one loop must coincide with a
    # corner of the other (exact void/solid fill pairs share their corner
    # points), so same-area/same-centroid loops with different boundaries are
    # not merged.  Each boundary is canonicalised first (duplicates and
    # collinear vertices removed) so equivalent loops match despite different
    # vertex counts.
    sa = _simplify_loop(a, scale)
    sb = _simplify_loop(b, scale)
    if len(sa) != len(sb):
        return False
    tol = 1e-6 * scale
    return all(any(math.hypot(ay - by, az - bz) <= tol for by, bz in sb) for ay, az in sa)


def _loop_strictly_inside(
    inner: list[tuple[float, float]], outer: list[tuple[float, float]]
) -> bool:
    """True when *inner* lies strictly inside *outer* (not coincident)."""
    return not _loops_coincident(inner, outer) and _loop_inside(inner, outer)


def _loop_depths(
    loops: list[list[tuple[float, float]]],
    materials: Optional[list[str]] = None,
) -> list[int]:
    """Containment depth per loop, with coincident void/solid pairs resolved.

    Each loop's depth is the number of *strictly containing* loops.  A solid
    loop that exactly coincides with a void loop — a fill (grout inside a CHS,
    a steel core inside a grout opening) — sits one level deeper than the void
    it fills, so the even/odd outer/hole parity still alternates across the
    coincident pair instead of both loops reading the same depth.
    """
    n = len(loops)
    depth = [0] * n
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if _loops_coincident(loops[i], loops[j]):
                if (
                    materials is not None
                    and i < len(materials)
                    and j < len(materials)
                    # The solid (non-void) fill nests *inside* the void it fills.
                    and not _is_void_material(materials[i])
                    and _is_void_material(materials[j])
                ):
                    depth[i] += 1
                continue
            if _loop_inside(loops[i], loops[j]):
                depth[i] += 1
    return depth


# ── Void / opening material markers ──
# CSI marks openings with a reserved material name rather than a physical
# material: Section Designer sections export a hole's polygon with
# ``MATERIAL "VOID"``, and null LINE/AREA objects use the built-in ``"None"``
# (``"NONE"``) section (see the CSiXRevit import mapping and
# ``docs/e2k_import_plan.md``).  Case is not significant.
_VOID_MATERIAL_NAMES = {"VOID", "NONE"}


def _is_void_material(name: str) -> bool:
    """True when *name* is a CSI void/opening marker rather than a material."""
    return str(name or "").strip().upper() in _VOID_MATERIAL_NAMES


def _signed_loop_properties(
    loops: list[list[tuple[float, float]]],
    materials: Optional[list[str]] = None,
    base_material: Optional[str] = None,
) -> dict[str, float]:
    """Composite elastic properties of loops, holes subtracted by nesting depth.

    Each loop is a closed ``(y, z)`` = ``(local 2, local 3)`` corner list.  A
    loop's containment depth — the number of other loops that contain it —
    classifies it as an outer boundary (even depth, positive) or a hole (odd
    depth, negative), so the composite area, centroid and second moments treat
    holes as voids.

    CSI void markers (``"VOID"`` in Section Designer sections; ``"None"`` /
    ``"NONE"`` for null objects) are recognised when *materials* is supplied,
    so a nested loop marked as a void is subtracted silently.  A nested loop
    whose material differs from the *base_material* and is *not* a void marker
    is ambiguous — it may be a nested *solid* (an embedded material) rather
    than a void, and nested solid materials are unsupported — so a warning is
    emitted and the loop is still subtracted as a hole.

    Returns ``{"A", "cy", "cz", "I33", "I22"}``; a non-positive signed area
    returns all zeros.
    """
    if not loops:
        return {"A": 0.0, "cy": 0.0, "cz": 0.0, "I33": 0.0, "I22": 0.0}
    props = [polygon_props(loop) for loop in loops]
    depths = _loop_depths(loops, materials)
    signs = []
    for i, loop in enumerate(loops):
        is_hole = depths[i] % 2 == 1
        if is_hole and materials is not None and i < len(materials) and base_material:
            mat = str(materials[i] or "").strip()
            base = str(base_material or "").strip()
            if mat and base and mat.upper() != base.upper() and not _is_void_material(mat):
                warnings.warn(
                    f"Nested loop {i} has material {mat!r} differing from the "
                    f"base material {base!r}; nested solid materials are "
                    "unsupported and the loop is subtracted as a hole.",
                    UserWarning,
                    stacklevel=2,
                )
        signs.append(-1.0 if is_hole else 1.0)
    area = sum(s * p["A"] for s, p in zip(signs, props))
    if area <= 0.0:
        return {"A": 0.0, "cy": 0.0, "cz": 0.0, "I33": 0.0, "I22": 0.0}
    cy = sum(s * p["A"] * p["cy"] for s, p in zip(signs, props)) / area
    cz = sum(s * p["A"] * p["cz"] for s, p in zip(signs, props)) / area
    i33 = sum(s * (p["I33"] + p["A"] * (p["cy"] - cy) ** 2) for s, p in zip(signs, props))
    i22 = sum(s * (p["I22"] + p["A"] * (p["cz"] - cz) ** 2) for s, p in zip(signs, props))
    return {"A": area, "cy": cy, "cz": cz, "I33": i33, "I22": i22}


def _rotate_loops_about(
    loops: list[list[tuple[float, float]]],
    cy: float,
    cz: float,
    angle_deg: float,
) -> list[list[tuple[float, float]]]:
    """Rotate ``(local 2, local 3)`` loops counter-clockwise about +local 1.

    Applies the Section Designer section local-axis angle: the section's local
    2/3 axes rotate counter-clockwise about the positive local 1 axis — the same
    convention as the frame ``ANG`` — so the shape rotates CCW in the 2-3 plane.
    Rotation is about the section centroid ``(cy, cz)``, which preserves it.
    """
    if angle_deg == 0.0:
        return loops
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    return [
        [(cy + (y - cy) * c - (z - cz) * s, cz + (y - cy) * s + (z - cz) * c) for y, z in loop]
        for loop in loops
    ]


def _sd_loops(section: SDSection) -> list[list[tuple[float, float]]]:
    """The SD section's polygon loops, centred and in profile ``(x, y)`` order.

    Each stored loop is a closed ``(local 2, local 3)`` corner list; the loops
    are shifted so the composite **area centroid** sits at the origin (so the
    section centres on the member axis, like the parametric profiles) and then
    transposed to ``(x, y)`` = ``(local 3, local 2)`` (``x`` = width along local
    3, ``y`` = depth along local 2).
    """
    loops = [list(loop) for (_mat, loop) in section.polygons if len(loop) >= 3]
    if not loops:
        return []
    materials = [mat for (mat, loop) in section.polygons if len(loop) >= 3]
    props = _signed_loop_properties(loops, materials)
    cy, cz = props["cy"], props["cz"]
    return [[(z - cz, y - cy) for (y, z) in loop] for loop in loops]


def _sd_regions(section: SDSection) -> list[Region]:
    """The SD section's extruded regions — outer boundaries with their holes.

    Classifies the centred, transposed loops into **outer boundaries** (even
    nesting depth) and **holes** (odd nesting depth) by counting how many other
    loops contain each one, then groups each hole under its tightest enclosing
    outer.  Returns one ``(outer, [holes...])`` per disjoint solid part.  An
    island *inside* a hole reads as its own outer region — the flat region list
    cannot nest a region inside another region's hole.
    """
    materials = [mat for (mat, loop) in section.polygons if len(loop) >= 3]
    loops = [list(loop) for (_mat, loop) in section.polygons if len(loop) >= 3]
    if not loops:
        return []
    props = _signed_loop_properties(loops, materials)
    cy, cz = props["cy"], props["cz"]
    prof = [[(z - cz, y - cy) for (y, z) in loop] for loop in loops]
    depth = _loop_depths(loops, materials)
    outers = [prof[i] for i, d in enumerate(depth) if d % 2 == 0]
    holes = [prof[i] for i, d in enumerate(depth) if d % 2 == 1]
    regions: list[Region] = []
    for outer in outers:
        tighter = [o for o in outers if o is not outer and _loop_strictly_inside(o, outer)]
        region_holes = [
            hole
            for hole in holes
            if _loop_strictly_inside(hole, outer)
            and not any(_loop_strictly_inside(hole, o) for o in tighter)
        ]
        regions.append((outer, region_holes))
    return regions


def _display_depth(section: Any) -> float:
    """The section depth to draw: the display-only dim when present, else ``depth``."""
    d = getattr(section, "depth_disp", None)
    if d is None or d <= 0:
        d = getattr(section, "depth", None)
    return float(d) if d is not None and d > 0 else 0.0


def _display_tw(section: Any) -> float:
    """The section web thickness to draw: display-only when present, else ``tw``."""
    t = getattr(section, "tw_disp", None)
    if t is None or t <= 0:
        t = getattr(section, "tw", None)
    return float(t) if t is not None and t > 0 else 0.0


def section_profile_outline(
    section: Union[Section, Any], materials: Optional[dict] = None
) -> Optional[ProfileOutline]:
    """The closed cross-section outline of *section*.

    Returns ``("polygon", [(x, y), ...])`` for polygonal sections, or
    ``("polygon", (outer, inner))`` for a hollow section (a box, where
    *outer* and *inner* are the two closed loops), or ``("circle", radius)``
    for circular ones — the same shape
    :mod:`fea_toolkit.rhino.geometry` consumes for ``Extrusion.Create``.  A
    catalogue section with zero dimensions is back-calculated to a
    representative box (a solid rectangle, or a hollow one for steel); only when
    no inertia is usable does it fall back to a ``sqrt(A)`` square (or 0.1), so a
    section with no geometry still has an outline.
    A :class:`~fea_toolkit.model.sap_data.SDSection` returns its polygon
    perimeter (centred on the composite centroid); a multi-polygon composite
    becomes ``("regions", [(outer, [holes...]), ...])`` — one outer boundary
    per disjoint part, each with its holes.

    Args:
        section: Any :class:`~fea_toolkit.model.sap_data.Section` (or a subtype).
        materials: Optional ``{name: Material}`` mapping, used to decide whether
            a zero-dimension section is steel (and so back-calculated as a hollow
            box).

    Returns:
        A ``("polygon", points)`` / ``("polygon", (outer, inner))`` /
        ``("circle", radius)`` pair, or a ``("regions", [(outer, [holes...]),
        ...])`` list, or ``None`` if the section cannot be outlined.
    """
    pts_2d: Any = None
    is_circle = False
    radius = 0.0

    if isinstance(section, (RectangularSection, ConcreteRectangularSection)):
        if section.depth > 0 and section.bf > 0:
            pts_2d = profile_rect(section.depth, section.bf)
    elif isinstance(section, (CircularSection, ConcreteCircularSection)):
        is_circle = True
        radius = section.diameter / 2.0
    elif isinstance(section, ISection):
        depth = _display_depth(section)
        if depth > 0 and section.bf > 0:
            pts_2d = profile_i(depth, section.bf, section.tf, _display_tw(section))
    elif isinstance(section, PipeSection):
        if section.od > 0:
            is_circle = True
            radius = section.od / 2.0
    elif isinstance(section, BoxSection):
        depth = _display_depth(section)
        if depth > 0 and section.bf > 0:
            pts_2d = profile_box(depth, section.bf, section.tf, _display_tw(section))
    elif isinstance(section, ChannelSection) and section.depth > 0 and section.bf > 0:
        pts_2d = profile_channel(section.depth, section.bf, section.tf, section.tw)
    elif isinstance(section, SDSection):
        regions = _sd_regions(section)
        if regions:
            if len(regions) == 1:
                outer, holes = regions[0]
                if not holes:
                    return ("polygon", outer)
                if len(holes) == 1:
                    return ("polygon", (outer, holes[0]))
            return ("regions", regions)

    # Fallback for catalogue sections with zero dimensions.
    if pts_2d is None and not is_circle:
        box = back_calc_display_box(section, materials)
        if box is not None and box.wall > 0.0:
            return ("polygon", profile_box(box.depth, box.breadth, box.wall, box.wall))
        if box is not None:
            pts_2d = profile_rect(box.depth, box.breadth)
        else:
            side = (section.A**0.5) if section.A > 0 else 0.1
            pts_2d = profile_rect(side, side)

    if is_circle:
        if radius <= 0:
            radius = ((section.A / 3.14159) ** 0.5) if section.A > 0 else 0.05
        return ("circle", radius)

    if pts_2d is None:
        return None
    return ("polygon", pts_2d)


# ── Plate / surface decomposition (the efficient render path) ─────────
# A thin-walled section is a handful of open *plate* mid-lines (an I-section is
# three — two flanges and a web); a solid section is its open perimeter sides.
# Each returned polyline is swept along the member axis as flat quads, so this
# path has far fewer faces than the closed perimeter and needs no end caps.


def _circle_open_points(radius: float, segments: int) -> list[tuple[float, float]]:
    """An open circle outline as *segments* points (no closing duplicate)."""
    pts: list[tuple[float, float]] = []
    for i in range(segments):
        theta = 2.0 * math.pi * i / segments
        pts.append((radius * math.cos(theta), radius * math.sin(theta)))
    return pts


def _rect_sides(h: float, w: float) -> list[list[tuple[float, float]]]:
    """The four perimeter sides of a rectangle, as open edges (no closure)."""
    return [
        [(-w, -h), (w, -h)],
        [(w, -h), (w, h)],
        [(w, h), (-w, h)],
        [(-w, h), (-w, -h)],
    ]


def _zero_dimension_plates(
    section: Section, materials: Optional[dict] = None
) -> list[list[tuple[float, float]]]:
    """Fallback plates for a catalogue section with no real dimensions.

    A section with inertias but no dimensions is back-calculated to a
    representative box (a solid rectangle, or a hollow one for steel); the
    legacy ``sqrt(A)`` square is kept only when no inertia is usable.
    """
    box = back_calc_display_box(section, materials)
    if box is not None:
        return _rect_sides(box.depth / 2.0, box.breadth / 2.0)
    side = (section.A**0.5) if section.A > 0 else 0.1
    return _rect_sides(side / 2.0, side / 2.0)


def section_plates(
    section: Union[Section, Any],
    *,
    circle_segments: int = 8,
    materials: Optional[dict] = None,
) -> list[list[tuple[float, float]]]:
    """The open plate/surface decomposition of *section*.

    Each returned item is an **open** polyline in the local YZ plane, swept along
    the member axis as flat quads (no end caps): a thin-walled section becomes
    its plate mid-lines (I-section → two flanges + a web, channel → web + two
    flanges, box → four sides), a solid section becomes its open perimeter, an
    SD (Section Designer) section becomes the perimeter edges of all its
    polygon loops (every outer and hole boundary), and a
    circular section becomes an open tube of *circle_segments* sides.  A
    catalogue section with zero dimensions is back-calculated to a
    representative box (a solid rectangle, or a hollow one for steel); only when
    no inertia is usable does it fall back to a ``sqrt(A)`` square.

    Args:
        section: Any :class:`~fea_toolkit.model.sap_data.Section` (or a subtype).
        circle_segments: Number of sides used for a circular section's tube.
        materials: Optional ``{name: Material}`` mapping, used to decide whether
            a zero-dimension section is steel (and so back-calculated as a hollow
            box).

    Returns:
        A list of open polylines, each a list of ``(x, y)`` points.
    """
    if isinstance(section, (RectangularSection, ConcreteRectangularSection)):
        if section.depth <= 0 or section.bf <= 0:
            return _zero_dimension_plates(section, materials)
        return _rect_sides(section.depth / 2.0, section.bf / 2.0)

    if isinstance(section, (CircularSection, ConcreteCircularSection, PipeSection)):
        if isinstance(section, (CircularSection, ConcreteCircularSection)):
            radius = section.diameter / 2.0
        else:
            radius = section.od / 2.0
        if radius <= 0:
            radius = ((section.A / math.pi) ** 0.5) if section.A > 0 else 0.05
        return [_circle_open_points(radius, circle_segments)]

    if isinstance(section, ISection):
        depth = _display_depth(section)
        if depth <= 0 or section.bf <= 0:
            return _zero_dimension_plates(section, materials)
        h, w = depth / 2.0, section.bf / 2.0
        tf = section.tf
        return [
            [(-w, h - tf / 2.0), (w, h - tf / 2.0)],  # top flange
            [(-w, -(h - tf / 2.0)), (w, -(h - tf / 2.0))],  # bottom flange
            [(0.0, -(h - tf / 2.0)), (0.0, h - tf / 2.0)],  # web
        ]

    if isinstance(section, ChannelSection):
        if section.depth <= 0 or section.bf <= 0:
            return _zero_dimension_plates(section, materials)
        h, w = section.depth / 2.0, section.bf / 2.0
        tf = section.tf
        web_x = -(w - section.tw / 2.0)  # the left wall's midline
        return [
            [(web_x, -(h - tf / 2.0)), (web_x, h - tf / 2.0)],  # web
            [(-w, h - tf / 2.0), (w, h - tf / 2.0)],  # top flange
            [(-w, -(h - tf / 2.0)), (w, -(h - tf / 2.0))],  # bottom flange
        ]

    if isinstance(section, BoxSection):
        depth = _display_depth(section)
        if depth <= 0 or section.bf <= 0:
            return _zero_dimension_plates(section, materials)
        h, w = depth / 2.0, section.bf / 2.0
        tf, tw = section.tf, _display_tw(section)
        y = h - tf / 2.0
        x = w - tw / 2.0
        return [
            [(-w, y), (w, y)],  # top flange
            [(-w, -y), (w, -y)],  # bottom flange
            [(-x, -y), (-x, y)],  # left web
            [(x, -y), (x, y)],  # right web
        ]

    if isinstance(section, SDSection):
        loops = _sd_loops(section)
        if not loops:
            return _zero_dimension_plates(section, materials)
        sides: list[list[tuple[float, float]]] = []
        for loop in loops:
            sides.extend(_loop_sides(loop))
        return sides

    return _zero_dimension_plates(section, materials)
