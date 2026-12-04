"""Frame-section elastic properties derived from dimensions — pure geometry.

ETABS parametric ``FRAMESECTION`` records carry only the shape *dimensions*
(``D``/``B``/``TF``/``TW``/``T``/``DIS``), not the derived section properties
that SAP2000's ``FRAME SECTION PROPERTIES`` tables give explicitly.  This module
computes those derived properties — area, second moments of area, the
St. Venant torsional constant and the elastic section moduli — from the
dimensions, so an ETABS model can be built without a manufacturer catalogue.

Conventions (matching CSI / SAP2000, US sign convention):

* ``depth`` (``D``) is the strong-axis dimension along the local 2-axis and
  ``bf`` (``B``) the weak-axis dimension along the local 3-axis.
* ``I33`` is the moment of inertia for bending about the local 3-axis (uses
  ``depth``); ``I22`` is for bending about the local 2-axis (uses ``bf``).
* ``J`` is the St. Venant torsional constant: the thin-wall summation
  ``Σ b·t³/3`` over the plates of an open section, Bredt's formula
  ``4·Am² / ∮ ds/t`` for the closed box, and the rectangular-bar series for
  the solid rectangle.
* ``S33`` / ``S22`` are the *elastic* section moduli (``I33/(D/2)`` /
  ``I22/(B/2)`` = ``2·I33/D`` / ``2·I22/B``) — first-yield ``M = fy·S``.
* ``Z33`` / ``Z22`` are the *plastic* section moduli (``b·d²/4`` for a solid
  rectangle), matching CSi's ``Z33``/``Z22`` columns — full-plastic
  ``Mp = fy·Z``.  For an asymmetric shape whose extreme fibre is not at
  ``D/2`` / ``B/2`` from the centroid (channel weak axis, angle, double
  angle, tee) the affected modulus is returned as ``0.0`` for both the
  elastic and the plastic modulus.

Centroid offsets (``cg_offset_2`` / ``cg_offset_3``) are **not** populated here:
their sign depends on the section reference-point convention, which must be
pinned down against a real ETABS export before being emitted (see
``docs/e2k_import_plan.md``, "M2 hardening").  The stiffness quantities above
are centroidal and complete regardless.

The formulas are ported from ``E2K_utilities.section_utilities``
(``I_props``/``CH_props``/``RH_props``/``CHS_props``/``A_props``/``T_props``/
``R_props``/``C_props``), with ``J`` and the elastic moduli added where the
reference omits them.
"""

from __future__ import annotations

import math

__all__ = [
    "angle_props",
    "box_props",
    "channel_props",
    "circle_props",
    "double_angle_props",
    "i_props",
    "pipe_props",
    "polygon_props",
    "rect_props",
    "tee_props",
]


def _zeros() -> dict[str, float]:
    return {
        "A": 0.0,
        "I33": 0.0,
        "I22": 0.0,
        "J": 0.0,
        "S33": 0.0,
        "S22": 0.0,
        "Z33": 0.0,
        "Z22": 0.0,
    }


def rect_props(depth: float, width: float) -> dict[str, float]:
    """Elastic properties of a solid rectangle from ``D × B``.

    ``I33 = B·D³/12`` (strong axis), ``I22 = D·B³/12`` (weak axis) and the
    St. Venant torsional constant from the closed-form rectangular-bar series
    (first term plus the ``0.21`` correction).
    """
    d, b = depth, width
    if d <= 0.0 or b <= 0.0:
        return _zeros()
    long_side, short_side = (d, b) if d >= b else (b, d)
    ratio = short_side / long_side
    j = long_side * short_side**3 * (1.0 / 3.0 - 0.21 * ratio * (1.0 - ratio**4 / 12.0))
    return {
        "A": d * b,
        "I33": b * d**3 / 12.0,
        "I22": d * b**3 / 12.0,
        "J": j,
        "S33": b * d**2 / 6.0,
        "S22": d * b**2 / 6.0,
        "Z33": b * d**2 / 4.0,
        "Z22": d * b**2 / 4.0,
    }


def circle_props(diameter: float) -> dict[str, float]:
    """Elastic properties of a solid circular section / rod from ``D``."""
    d = diameter
    if d <= 0.0:
        return _zeros()
    i = math.pi * d**4 / 64.0
    return {
        "A": math.pi * d**2 / 4.0,
        "I33": i,
        "I22": i,
        "J": math.pi * d**4 / 32.0,
        "S33": math.pi * d**3 / 32.0,
        "S22": math.pi * d**3 / 32.0,
        "Z33": d**3 / 6.0,
        "Z22": d**3 / 6.0,
    }


def pipe_props(od: float, t: float) -> dict[str, float]:
    """Elastic properties of a circular hollow section (pipe) from ``od``/``t``."""
    if od <= 0.0 or t <= 0.0 or 2.0 * t >= od:
        return _zeros()
    di = od - 2.0 * t
    i = math.pi * (od**4 - di**4) / 64.0
    return {
        "A": math.pi * (od**2 - di**2) / 4.0,
        "I33": i,
        "I22": i,
        "J": math.pi * (od**4 - di**4) / 32.0,
        "S33": 2.0 * i / od,
        "S22": 2.0 * i / od,
        "Z33": (od**3 - di**3) / 6.0,
        "Z22": (od**3 - di**3) / 6.0,
    }


def i_props(depth: float, bf: float, tf: float, tw: float) -> dict[str, float]:
    """Elastic properties of an I / wide-flange section from ``D B TF TW``."""
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    web = d - 2.0 * tf
    if web <= 0.0:
        return _zeros()
    i33 = b * d**3 / 12.0 - (b - tw) * web**3 / 12.0
    i22 = tf * b**3 / 6.0 + web * tw**3 / 12.0
    return {
        "A": b * d - (b - tw) * web,
        "I33": i33,
        "I22": i22,
        "J": (2.0 * b * tf**3 + web * tw**3) / 3.0,
        "S33": 2.0 * i33 / d,
        "S22": 2.0 * i22 / b,
        "Z33": b * tf * (d - tf) + tw * (d / 2.0 - tf) ** 2,
        "Z22": b**2 * tf / 2.0 + web * tw**2 / 4.0,
    }


def channel_props(depth: float, bf: float, tf: float, tw: float) -> dict[str, float]:
    """Elastic properties of a channel from ``D B TF TW``.

    ``I22`` is centroidal (the weak-axis centroid offset is removed); the weak
    section moduli ``S22``/``Z22`` are returned as ``0.0`` because the extreme
    fibre is not at ``B/2`` from the centroid.
    """
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    web = d - 2.0 * tf
    if web <= 0.0:
        return _zeros()
    a = b * d - (b - tw) * web
    cy = (tf * b**2 + 0.5 * web * tw**2) / a
    i33 = b * d**3 / 12.0 - (b - tw) * web**3 / 12.0
    i22 = (2.0 * tf * b**3 + web * tw**3) / 3.0 - a * cy**2
    return {
        "A": a,
        "I33": i33,
        "I22": i22,
        "J": (2.0 * b * tf**3 + web * tw**3) / 3.0,
        "S33": 2.0 * i33 / d,
        "S22": 0.0,
        "Z33": b * tf * (d - tf) + tw * (d / 2.0 - tf) ** 2,
        "Z22": 0.0,
    }


def box_props(depth: float, bf: float, tf: float, tw: float) -> dict[str, float]:
    """Elastic properties of a rectangular hollow section (box/tube).

    ``J`` uses Bredt's thin-wall formula ``4·Am² / ∮ ds/t`` with the median-line
    dimensions ``(B−tw)`` and ``(D−tf)``.
    """
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    inner_d = d - 2.0 * tf
    inner_b = b - 2.0 * tw
    if inner_d <= 0.0 or inner_b <= 0.0:
        return _zeros()
    i33 = b * d**3 / 12.0 - inner_b * inner_d**3 / 12.0
    i22 = d * b**3 / 12.0 - inner_d * inner_b**3 / 12.0
    # Bredt: J = 4·Am² / ∮ ds/t, median line u=B−tw (×tf), v=D−tf (×tw).
    u = b - tw
    v = d - tf
    j = 2.0 * u**2 * v**2 * tf * tw / (u * tw + v * tf)
    return {
        "A": b * d - inner_b * inner_d,
        "I33": i33,
        "I22": i22,
        "J": j,
        "S33": 2.0 * i33 / d,
        "S22": 2.0 * i22 / b,
        "Z33": b * d**2 / 4.0 - inner_b * inner_d**2 / 4.0,
        "Z22": d * b**2 / 4.0 - inner_d * inner_b**2 / 4.0,
    }


def angle_props(depth: float, bf: float, tf: float, tw: float) -> dict[str, float]:
    """Elastic properties of a single angle from ``D B TF TW``.

    ``I33`` / ``I22`` are about the geometric (local 2/3) axes, centroidal.  The
    section moduli are returned as ``0.0`` (principal-axis moduli would need the
    product of inertia and axis rotation).
    """
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    a = b * d - (d - tf) * (b - tw)
    if a <= 0.0:
        return _zeros()
    cz = 0.5 * (d**2 * tw + tf**2 * (b - tw)) / a
    cy = 0.5 * (b**2 * tf + tw**2 * (d - tf)) / a
    i33 = (tw * d**3 + b * tf**3 - tw * tf**3) / 3.0 - a * cz**2
    i22 = (tf * b**3 + d * tw**3 - tf * tw**3) / 3.0 - a * cy**2
    return {
        "A": a,
        "I33": i33,
        "I22": i22,
        "J": (b * tf**3 + d * tw**3) / 3.0,
        "S33": 0.0,
        "S22": 0.0,
        "Z33": 0.0,
        "Z22": 0.0,
    }


def double_angle_props(
    depth: float, bf: float, tf: float, tw: float, dis: float = 0.0
) -> dict[str, float]:
    """Elastic properties of a back-to-back double angle from ``D B TF TW DIS``.

    ``B`` is the overall width (two legs plus the gap ``DIS``); ``I22`` uses the
    parallel-axis theorem to translate each leg to the symmetric centroid.
    """
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    b0 = 0.5 * (b - dis)
    if b0 <= 0.0:
        return _zeros()
    a_leg = b0 * d - (d - tf) * (b0 - tw)
    if a_leg <= 0.0:
        return _zeros()
    cz = 0.5 * (d**2 * tw + tf**2 * (b0 - tw)) / a_leg
    cy = 0.5 * (b0**2 * tf + tw**2 * (d - tf)) / a_leg
    i33 = 2.0 * ((tw * d**3 + b0 * tf**3 - tw * tf**3) / 3.0 - a_leg * cz**2)
    i22_leg = (tf * b0**3 + d * tw**3 - tf * tw**3) / 3.0 - a_leg * cy**2
    i22 = 2.0 * (i22_leg + a_leg * (0.5 * dis + cy) ** 2)
    return {
        "A": 2.0 * a_leg,
        "I33": i33,
        "I22": i22,
        "J": 2.0 * (b0 * tf**3 + d * tw**3) / 3.0,
        "S33": 0.0,
        "S22": 0.0,
        "Z33": 0.0,
        "Z22": 0.0,
    }


def tee_props(depth: float, bf: float, tf: float, tw: float) -> dict[str, float]:
    """Elastic properties of a tee (flange + stem) from ``D B TF TW``."""
    d, b = depth, bf
    if d <= 0.0 or b <= 0.0 or tf <= 0.0 or tw <= 0.0:
        return _zeros()
    a = (b - tw) * tf + d * tw
    cz = 0.5 * ((b - tw) * tf**2 + d**2 * tw) / a
    i33 = ((b - tw) * tf**3 + d**3 * tw) / 3.0 - a * cz**2
    i22 = (b**3 * tf + (d - tf) * tw**3) / 12.0
    return {
        "A": a,
        "I33": i33,
        "I22": i22,
        "J": (b * tf**3 + (d - tf) * tw**3) / 3.0,
        "S33": 0.0,
        "S22": 0.0,
        "Z33": 0.0,
        "Z22": 0.0,
    }


def polygon_props(vertices: list[tuple[float, float]]) -> dict[str, float]:
    """Elastic properties of a solid polygon from its ``(y, z)`` corner loop.

    ``vertices`` are the closed corner loop in the section local 2-3 plane,
    each point an ``(y, z)`` pair with ``y`` along the local 2-axis and ``z``
    along the local 3-axis (the closing edge, last → first, is implied).  The
    area, centroid and centroidal second moments are evaluated with the
    shoelace / Green's-theorem formulas; the result follows the module
    convention (``I33 = ∫y²dA`` about the local 3-axis, ``I22 = ∫z²dA`` about
    the local 2-axis).

    ``J`` is the polar second moment ``I33 + I22`` — an upper-bound
    approximation to the St. Venant torsional constant of a *solid* section
    (exact for a circle).  Section moduli are **not** returned: they need the
    extreme-fibre distances, which depend on the section's orientation.

    Args:
        vertices: The ``(y, z)`` corner coordinates in perimeter order
            (clockwise or anticlockwise).

    Returns:
        ``{"A", "I33", "I22", "J", "cy", "cz"}`` — the area, the centroidal
        second moments, the polar moment and the centroid ``(cy, cz)``.
        Degenerate (fewer than three vertices or zero area) input returns all
        zeros.
    """
    empty = {"A": 0.0, "I33": 0.0, "I22": 0.0, "J": 0.0, "cy": 0.0, "cz": 0.0}
    n = len(vertices)
    if n < 3:
        return empty
    a2 = 0.0
    cy_num = 0.0
    cz_num = 0.0
    i33_o = 0.0
    i22_o = 0.0
    for i in range(n):
        y0, z0 = vertices[i]
        y1, z1 = vertices[(i + 1) % n]
        cross = y0 * z1 - y1 * z0
        a2 += cross
        cy_num += (y0 + y1) * cross
        cz_num += (z0 + z1) * cross
        i33_o += (y0 * y0 + y0 * y1 + y1 * y1) * cross
        i22_o += (z0 * z0 + z0 * z1 + z1 * z1) * cross
    if abs(a2) < 1e-15:
        return empty
    area = abs(a2) * 0.5
    cy = cy_num / (3.0 * a2)
    cz = cz_num / (3.0 * a2)
    i33 = abs(i33_o) / 12.0 - area * cy * cy
    i22 = abs(i22_o) / 12.0 - area * cz * cz
    i33 = max(i33, 0.0)
    i22 = max(i22, 0.0)
    return {"A": area, "I33": i33, "I22": i22, "J": i33 + i22, "cy": cy, "cz": cz}
