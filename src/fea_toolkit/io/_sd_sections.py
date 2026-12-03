"""Section Designer (SD) geometry: rebuild ``SDSection.polygons`` from tables.

The ``FRAME SECTION PROPERTIES 01 - GENERAL`` table records a Section Designer
section only as ``Shape="SD Section"`` plus its *computed* elastic properties
(``Area`` / ``I33`` / ``I22`` / ``TorsConst``).  The actual cross-section
geometry lives in the numbered ``SECTION DESIGNER PROPERTIES NN - …`` tables
(one per shape: I/Wide Flange, Channel, Tee, Angle, Double Angle, Box/Tube,
Pipe, Plate, Solid Rectangle, Solid Circle, Solid Segment, Solid Sector,
Polygon).  This module reads those tables and rebuilds
:class:`~fea_toolkit.model.sap_data.SDSection.polygons` so the composite
geometry (e.g. a grout-filled CHS pile casing around an H-pile) is carried into
the toolkit for visualisation and, eventually, fibre meshing.

Coordinate convention (matching :mod:`fea_toolkit.model.section_profiles`): a
polygon vertex is ``(y, z)`` = ``(local 2, local 3)`` = ``(depth, width)`` — the
SD table's ``Y`` column is local 2 (depth / major), its ``X`` column is local 3
(width / minor).  ``Height`` is the depth, ``Width`` / ``Diameter`` the width.
The section's ``AxisAngle`` rotation is **not** applied to the polygons — it is
stored on ``SDSection.angle`` and applied at frame assignment, not baked into
the shape (see :func:`apply_sd_geometry` for the geometry behaviour).

Only the shape geometry is parsed.  Reinforcement / reference-line / Caltrans /
bridge sub-tables (``02``/``03``/``17``–``29``) and ``30 - FIBER GENERAL`` are
deliberately skipped — they do not change the elastic cross-section, and fibre
discretisation is a later concern.

A hollow shape (box/tube, pipe) is emitted as its outer loop plus a ``VOID``
hole.  When a solid shape exactly fills that hole — a grout-filled CHS, or a
steel core inside a grout opening — the fill and the hole are **coincident**
loops, and :mod:`fea_toolkit.model.section_profiles` resolves the pair by
nesting the solid fill one level deeper than the void it fills (so the
even/odd outer/hole parity still alternates).  A hollow shape whose walls
overlap (a non-positive inner height / width for a box/tube, or a non-positive
``od - 2*t`` for a pipe) is emitted as a solid — its outer loop alone, no
``VOID`` — so a degenerate hole is never recorded.  The section's recorded
``A``/``I33``/``I22`` remain authoritative (this module does not overwrite
them).
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Callable

from ..model.sap_data import SDSection, Section

__all__ = ["apply_sd_geometry"]

logger = logging.getLogger(__name__)

#: Number of segments used to approximate a circle / arc.  128 keeps the
#: polygon area within ~0.02 % of the true circle, so the loops' implied
#: area / moments stay comparable to the section's recorded A/I/J.
_CIRCLE_SEGMENTS = 128

#: CSI material spellings that mark a void / opening shape.
_VOID_MATERIALS = {"OPENING", "VOID", "NONE"}

#: Canonical material name stored for a void loop.
_VOID = "VOID"

#: ``SECTION DESIGNER PROPERTIES NN - SUFFIX`` → the suffix (e.g. ``SHAPE PIPE``).
_SD_TABLE_RE = re.compile(r"^SECTION DESIGNER PROPERTIES\s+\d+\s*-\s*(.+)$")

#: A loop of ``(y, z)`` = ``(local 2, local 3)`` vertices.
_Loop = list[tuple[float, float]]


def _num(rec: dict[str, Any], key: str, default: float = 0.0) -> float:
    """Read a numeric field, tolerating a missing / non-numeric cell."""
    value = rec.get(key)
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _material(rec: dict[str, Any]) -> str:
    """The shape's material, with CSI's void/opening spellings canonicalised."""
    name = str(rec.get("ShapeMat") or rec.get("MATERIAL") or "").strip()
    if name.upper() in _VOID_MATERIALS:
        return _VOID
    return name


def _rotate(pts: _Loop, yc: float, xc: float, angle_deg: float) -> _Loop:
    """Rotate ``(y, z)`` points counter-clockwise about ``(yc, xc)``."""
    if angle_deg == 0.0:
        return pts
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    return [(yc + (y - yc) * c - (z - xc) * s, xc + (y - yc) * s + (z - xc) * c) for y, z in pts]


def _circle_loop(yc: float, xc: float, radius: float, n: int = _CIRCLE_SEGMENTS) -> _Loop:
    """A closed ``n``-gon approximating a circle centred at ``(yc, xc)``."""
    return [
        (
            yc + radius * math.cos(2.0 * math.pi * i / n),
            xc + radius * math.sin(2.0 * math.pi * i / n),
        )
        for i in range(n)
    ]


def _rect_loop(yc: float, xc: float, depth: float, width: float) -> _Loop:
    """A rectangle centred at ``(yc, xc)`` — ``depth`` along y, ``width`` along x."""
    h, w = depth / 2.0, width / 2.0
    return [
        (yc - h, xc - w),
        (yc + h, xc - w),
        (yc + h, xc + w),
        (yc - h, xc + w),
    ]


# ── Shape converters ────────────────────────────────────────────────────────
# Each returns ``[(material, loop), …]`` — one loop per solid part, with a
# hollow shape (box/tube, pipe) contributing an outer loop plus a ``VOID`` hole.


def _i_wide_flange(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    h = _num(rec, "Height")
    wt = _num(rec, "TopWidth")
    tt = _num(rec, "TopThick")
    tw = _num(rec, "WebThick")
    wb = _num(rec, "BotWidth")
    tb = _num(rec, "BotThick")
    loop = [
        (yc + h / 2, xc - wt / 2),
        (yc + h / 2, xc + wt / 2),
        (yc + h / 2 - tt, xc + wt / 2),
        (yc + h / 2 - tt, xc + tw / 2),
        (yc - h / 2 + tb, xc + tw / 2),
        (yc - h / 2 + tb, xc + wb / 2),
        (yc - h / 2, xc + wb / 2),
        (yc - h / 2, xc - wb / 2),
        (yc - h / 2 + tb, xc - wb / 2),
        (yc - h / 2 + tb, xc - tw / 2),
        (yc + h / 2 - tt, xc - tw / 2),
        (yc + h / 2 - tt, xc - wt / 2),
    ]
    return [(_material(rec), _rotate(loop, yc, xc, _num(rec, "Rotation")))]


def _channel(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    h = _num(rec, "Height")
    wt = _num(rec, "TopWidth")
    tt = _num(rec, "TopThick")
    wb = _num(rec, "BotWidth")
    tb = _num(rec, "BotThick")
    tw = _num(rec, "WebThick")
    # Open channel (C-section): web at the back, flanges extending forward.
    # The perimeter traces the outer flange faces, the two flange tips and the
    # inner web face, leaving the C's void open instead of enclosing a
    # near-solid rectangle.
    back = xc - wb / 2.0
    loop = [
        (yc - h / 2, back),  # bottom web back
        (yc + h / 2, back),  # top web back
        (yc + h / 2, back + wt),  # top flange tip
        (yc + h / 2 - tt, back + wt),  # top flange inner (front face)
        (yc + h / 2 - tt, back + tw),  # web front, below the top flange
        (yc - h / 2 + tb, back + tw),  # web front, above the bottom flange
        (yc - h / 2 + tb, back + wb),  # bottom flange inner (front face)
        (yc - h / 2, back + wb),  # bottom flange tip
    ]
    return [(_material(rec), _rotate(loop, yc, xc, _num(rec, "Rotation")))]


def _tee(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    h = _num(rec, "Height")
    wt = _num(rec, "TopWidth")
    tt = _num(rec, "TopThick")
    tw = _num(rec, "WebThick")
    loop = [
        (yc - h / 2, xc - tw / 2),
        (yc + h / 2 - tt, xc - tw / 2),
        (yc + h / 2 - tt, xc - wt / 2),
        (yc + h / 2, xc - wt / 2),
        (yc + h / 2, xc + wt / 2),
        (yc + h / 2 - tt, xc + wt / 2),
        (yc + h / 2 - tt, xc + tw / 2),
        (yc - h / 2, xc + tw / 2),
    ]
    return [(_material(rec), _rotate(loop, yc, xc, _num(rec, "Rotation")))]


def _angle(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    vh = _num(rec, "VerticalLegHeight", _num(rec, "Height"))
    hw = _num(rec, "HorizontalLegWidth", _num(rec, "Width"))
    vth = _num(rec, "VerticalLegThick", _num(rec, "Thick"))
    hth = _num(rec, "HorizontalLegThick", _num(rec, "Thick"))
    # The vertical leg's thickness ``vth`` offsets from the vertical back
    # (along x); the horizontal leg's thickness ``hth`` offsets from the
    # horizontal back (along y).
    loop = [
        (yc - vh / 2, xc - hw / 2),
        (yc + vh / 2, xc - hw / 2),
        (yc + vh / 2, xc - hw / 2 + vth),
        (yc - vh / 2 + hth, xc - hw / 2 + vth),
        (yc - vh / 2 + hth, xc + hw / 2),
        (yc - vh / 2, xc + hw / 2),
    ]
    return [(_material(rec), _rotate(loop, yc, xc, _num(rec, "Rotation")))]


def _double_angle(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    vh = _num(rec, "VerticalLegHeight", _num(rec, "Height"))
    hw = _num(rec, "HorizontalLegWidth", _num(rec, "Width"))
    vth = _num(rec, "VerticalLegThick", _num(rec, "Thick"))
    hth = _num(rec, "HorizontalLegThick", _num(rec, "Thick"))
    gap = _num(rec, "BackToBackDistance", _num(rec, "Gap"))
    mat = _material(rec)
    # The right-hand angle, centred on (yc, xc) — the same L shape as
    # ``_angle`` (vertical leg on the left, horizontal leg along the bottom).
    base = [
        (yc - vh / 2, xc - hw / 2),
        (yc + vh / 2, xc - hw / 2),
        (yc + vh / 2, xc - hw / 2 + vth),
        (yc - vh / 2 + hth, xc - hw / 2 + vth),
        (yc - vh / 2 + hth, xc + hw / 2),
        (yc - vh / 2, xc + hw / 2),
    ]
    half = gap / 2.0 + hw / 2.0
    loops: list[tuple[str, _Loop]] = []
    for sign in (-1.0, 1.0):
        off = sign * half
        if sign < 0.0:
            # Reflect the left angle about the section's vertical centre so its
            # legs face outward from the gap, then position it.
            loop = [(y, 2.0 * xc - x + off) for (y, x) in base]
        else:
            loop = [(y, x + off) for (y, x) in base]
        loops.append((mat, _rotate(loop, yc, xc, _num(rec, "Rotation"))))
    return loops


def _box_tube(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    h = _num(rec, "Height")
    w = _num(rec, "Width")
    tt = _num(rec, "TopThick", _num(rec, "Thick"))
    tb = _num(rec, "BotThick", _num(rec, "Thick"))
    tl = _num(rec, "LeftThick", _num(rec, "Thick"))
    tr = _num(rec, "RightThick", _num(rec, "Thick"))
    outer = _rect_loop(yc, xc, h, w)
    inner_h = h - tt - tb
    inner_w = w - tl - tr
    # A non-positive inner dimension means the walls overlap (a solid, or a
    # malformed dim set) — emit the material loop without a void so a degenerate
    # hole is never recorded.
    if inner_h > 0.0 and inner_w > 0.0:
        inner = _rect_loop(yc + (tb - tt) / 2.0, xc + (tl - tr) / 2.0, inner_h, inner_w)
        return [(_material(rec), outer), (_VOID, inner)]
    return [(_material(rec), outer)]


def _pipe(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    od = _num(rec, "OuterDiam")
    t = _num(rec, "WallThick")
    inner_r = (od - 2.0 * t) / 2.0
    # Skip the void when the wall would consume the whole section (od − 2·t is
    # not positive) — a zero/negative inner radius is a solid, not a hole.
    if inner_r > 0.0:
        return [
            (_material(rec), _circle_loop(yc, xc, od / 2.0)),
            (_VOID, _circle_loop(yc, xc, inner_r)),
        ]
    return [(_material(rec), _circle_loop(yc, xc, od / 2.0))]


def _plate(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    return [(_material(rec), _rect_loop(yc, xc, _num(rec, "Height"), _num(rec, "Width")))]


def _solid_rect(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    return [(_material(rec), _rect_loop(yc, xc, _num(rec, "Height"), _num(rec, "Width")))]


def _solid_circle(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    return [
        (
            _material(rec),
            _circle_loop(_num(rec, "YCenter"), _num(rec, "XCenter"), _num(rec, "Diameter") / 2.0),
        )
    ]


def _solid_segment(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    # A circle cut by a chord: the chord endpoints plus the major arc.
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    r = _num(rec, "Diameter") / 2.0
    chord = _num(rec, "ChordDepth", _num(rec, "Depth"))
    a = 2.0 * math.acos(max(-1.0, min(1.0, (r - chord) / r))) if r > 0 else 0.0
    half = a / 2.0
    n = max(4, _CIRCLE_SEGMENTS // 2)
    loop = [
        (yc + r * math.cos(half), xc - r * math.sin(half)),
        (yc + r * math.cos(half), xc + r * math.sin(half)),
    ]
    loop += [
        (
            yc + r * math.cos(half + (2.0 * math.pi - a) * i / n),
            xc + r * math.sin(half + (2.0 * math.pi - a) * i / n),
        )
        for i in range(1, n)
    ]
    return [(_material(rec), loop)]


def _solid_sector(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    yc = _num(rec, "YCenter")
    xc = _num(rec, "XCenter")
    r = _num(rec, "Diameter") / 2.0
    angle = _num(rec, "SectorAngle", _num(rec, "Angle"))
    n = max(3, int(round(_CIRCLE_SEGMENTS * angle / 360.0)))
    loop = [(yc, xc)]
    loop += [
        (
            yc + r * math.cos(math.radians(angle) * i / n),
            xc + r * math.sin(math.radians(angle) * i / n),
        )
        for i in range(n + 1)
    ]
    return [(_material(rec), loop)]


def _polygon(rec: dict[str, Any]) -> list[tuple[str, _Loop]]:
    # Corner coordinates inlined as ``X1/Y1 … Xn/Yn`` (the E2K one-row-per-corner
    # ``POLYCORNER`` layout is grouped in ``apply_sd_geometry``).
    loop: _Loop = []
    for i in range(1, 256):
        if rec.get(f"X{i}") is None or rec.get(f"Y{i}") is None:
            break
        loop.append((_num(rec, f"Y{i}"), _num(rec, f"X{i}")))
    if loop:
        return [(_material(rec), loop)]
    return []


#: Shape-table suffix → converter.
_SHAPE_CONVERTERS: dict[str, Callable[[dict[str, Any]], list[tuple[str, _Loop]]]] = {
    "SHAPE I/WIDE FLANGE": _i_wide_flange,
    "SHAPE CHANNEL": _channel,
    "SHAPE TEE": _tee,
    "SHAPE ANGLE": _angle,
    "SHAPE DOUBLE ANGLE": _double_angle,
    "SHAPE BOX/TUBE": _box_tube,
    "SHAPE PIPE": _pipe,
    "SHAPE PLATE": _plate,
    "SHAPE SOLID RECTANGLE": _solid_rect,
    "SHAPE SOLID CIRCLE": _solid_circle,
    "SHAPE SOLID SEGMENT": _solid_segment,
    "SHAPE SOLID SECTOR": _solid_sector,
    "SHAPE POLYGON": _polygon,
}


def apply_sd_geometry(
    raw_tables: dict[str, list[dict[str, Any]]], sections: dict[str, Section]
) -> None:
    """Populate each :class:`SDSection`'s ``polygons`` and ``angle`` in place.

    The polygons are the section's own cross-section in its local 2/3 axes —
    **unrotated** by ``AxisAngle``, so the area / moments they imply match the
    section's ``FRAME SECTION PROPERTIES`` values.  ``angle`` records the
    ``AxisAngle`` (the rotation of the section's local axes relative to the
    frame's), which is applied at frame assignment, not baked into the shape.

    Args:
        raw_tables: The parser's ``{table_name: [row, …]}`` export.
        sections: The parsed sections (keyed by name); non-SD sections are
            ignored, and SD sections without any shape table are left empty.
    """
    sd_sections = {name: sec for name, sec in sections.items() if isinstance(sec, SDSection)}
    if not sd_sections:
        return

    # Axis angle per section (SECTION DESIGNER PROPERTIES 01 - GENERAL).
    angles: dict[str, float] = {}
    for rec in raw_tables.get("SECTION DESIGNER PROPERTIES 01 - GENERAL", []):
        name = str(rec.get("SectionName") or "")
        if name in sd_sections:
            angles[name] = _num(rec, "AxisAngle")

    # Collect shape loops per section, in the tables' authored order.
    shapes: dict[str, list[tuple[str, _Loop]]] = {name: [] for name in sd_sections}
    for table_name, rows in raw_tables.items():
        match = _SD_TABLE_RE.match(table_name)
        if match is None:
            continue
        converter = _SHAPE_CONVERTERS.get(match.group(1).upper())
        if converter is None:
            continue
        for rec in rows:
            name = str(rec.get("SectionName") or "")
            if name not in shapes:
                continue
            try:
                converted = converter(rec)
            except (TypeError, ValueError, ArithmeticError, KeyError) as exc:
                logger.warning(
                    "Skipping malformed Section Designer shape row in %r for section %r: %s",
                    table_name,
                    name,
                    exc,
                )
                continue
            if converted:
                shapes[name].extend(converted)

    for name, sec in sd_sections.items():
        loops = shapes[name]
        if not loops:
            continue
        sec.polygons = [(mat, list(loop)) for mat, loop in loops]
        sec.angle = angles.get(name, 0.0)
