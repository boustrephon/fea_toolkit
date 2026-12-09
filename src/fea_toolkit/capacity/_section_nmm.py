"""Shared plumbing for the slice/strip N-M-M capacity modules.

The vendored engine (:mod:`fea_toolkit.capacity._nmm`) provides the geometry
slicing, section integration and surface sampling; this module supplies the
shared result dataclass and the strain-limit parameterisation used by the
code-specific modules (:mod:`fea_toolkit.capacity.hk_concrete`,
:mod:`fea_toolkit.capacity.eurocode2`).
"""

import math
from dataclasses import dataclass
from itertools import accumulate

from ._common import safe_float


@dataclass
class NMMSurfaceResult:
    """N-M-M interaction surface for a reinforced-concrete section.

    Attributes:
        surface: ``surface[angle]`` is a list of ``(N, My, Mz)`` triples in
            model force / force·length units tracing the capacity surface at
            that rotation angle.
        mu: ``mu[angle]`` holds the strain parameter (0 → 1) matching each
            surface point.
        force_units: Display label for ``N`` (e.g. ``"kN"``).
        moment_units: Display label for ``My`` / ``Mz`` (e.g. ``"kN·m"``).
        code: Design-code identifier (``"HK"`` / ``"EC2"``).
        clause_key: Machine-readable clause identifier for i18n display.
    """

    surface: list[list[tuple[float, float, float]]]
    mu: list[list[float]]
    force_units: str
    moment_units: str
    code: str
    clause_key: str


def make_strain_func(e_lims, x_left, x_right):
    """Build a ``strain(x, mu)`` function from a list of strain-limit pairs.

    ``e_lims`` is a list of ``(e_left, e_right)`` pairs ordered from the
    maximum-tension to the maximum-compression limit.  The returned function
    interpolates piecewise-linearly through them as ``mu`` runs 0 → 1, giving
    the strain at position ``x`` (perpendicular to the neutral axis).

    Args:
        e_lims: Ordered ``(left, right)`` strain-limit pairs.
        x_left: Position of the ``left`` strain limit.
        x_right: Position of the ``right`` strain limit.

    Returns:
        A function ``strain(x, mu)``.
    """
    e_rngs = [max(a2 - a1, b2 - b1) for (a1, b1), (a2, b2) in zip(e_lims[:-1], e_lims[1:])]
    e_sum = sum(e_rngs)
    mu_e = [e / e_sum for e in e_rngs]
    mu_cum = [0.0, *accumulate(mu_e)]
    mu_cum[-1] = 1.01  # cover the whole range in the mu checks below

    def strain(x, mu=0.0):
        j = next(i for i, x0 in enumerate(mu_cum) if x0 > mu)
        m = (mu - mu_cum[j - 1]) / mu_e[j - 1]
        eta = (x - x_left) / (x_right - x_left)
        return (1.0 - eta) * ((1.0 - m) * e_lims[j - 1][0] + m * e_lims[j][0]) + eta * (
            (1.0 - m) * e_lims[j - 1][1] + m * e_lims[j][1]
        )

    return strain


def _even_spacing(start, stop, n):
    """Return ``n`` points evenly spaced between ``start`` and ``stop`` (inclusive)."""
    if n <= 1:
        return [(start + stop) / 2.0]
    return [start + (stop - start) * i / (n - 1) for i in range(n)]


def perimeter_rebar_from_rect_section(section):
    """Build ``(perimeter, rebar)`` inputs for a rectangular RC section.

    The section object is duck-typed: it needs ``bf`` (width), ``depth``,
    ``cover``, ``top_bars`` / ``bot_bars`` and ``top_bar_dia`` / ``bot_bar_dia``
    attributes in model length units — matching
    :class:`fea_toolkit.model.sap_data.ConcreteRectangularSection`.  Bars are
    distributed evenly across the width at the top and bottom faces.

    Args:
        section: Rectangular RC section object.

    Returns:
        ``(perimeter, rebar)`` — a closed, centroid-centred polygon and a list
        of ``(area, (x, y))`` point-areas, in model units.

    Raises:
        ValueError: If the section geometry is invalid — a nonpositive width
            (``bf``) or depth, a negative ``cover``, or a cover at least half
            of either dimension — or if it defines no reinforcing bars, or
            every bar lands on a single face (the same y-coordinate), which
            cannot form an N-M-M surface.
    """
    b = safe_float(getattr(section, "bf", 0.0))
    d = safe_float(getattr(section, "depth", 0.0))
    cover = safe_float(getattr(section, "cover", 0.0))

    # Validate the geometry before generating any bars, so an invalid section
    # fails here with a geometry error rather than a confusing bar-count /
    # single-face error further down.  Non-finite values are rejected first:
    # NaN/Inf compare false against every bound below, so without this they
    # would silently propagate into the perimeter and bar coordinates.
    if not math.isfinite(b):
        raise ValueError(f"perimeter_rebar_from_rect_section needs a finite width, got b={b!r}")
    if not math.isfinite(d):
        raise ValueError(f"perimeter_rebar_from_rect_section needs a finite depth, got d={d!r}")
    if not math.isfinite(cover):
        raise ValueError(
            f"perimeter_rebar_from_rect_section needs a finite cover, got cover={cover!r}"
        )
    if b <= 0.0:
        raise ValueError(f"perimeter_rebar_from_rect_section needs a positive width, got b={b!r}")
    if d <= 0.0:
        raise ValueError(f"perimeter_rebar_from_rect_section needs a positive depth, got d={d!r}")
    if cover < 0.0:
        raise ValueError(
            f"perimeter_rebar_from_rect_section needs a non-negative cover, got cover={cover!r}"
        )
    if 2.0 * cover >= b:
        raise ValueError(
            "perimeter_rebar_from_rect_section needs 2*cover < width; "
            f"got 2*cover={2.0 * cover!r}, b={b!r}"
        )
    if 2.0 * cover >= d:
        raise ValueError(
            "perimeter_rebar_from_rect_section needs 2*cover < depth; "
            f"got 2*cover={2.0 * cover!r}, d={d!r}"
        )

    perimeter = [
        (-b / 2.0, -d / 2.0),
        (b / 2.0, -d / 2.0),
        (b / 2.0, d / 2.0),
        (-b / 2.0, d / 2.0),
        (-b / 2.0, -d / 2.0),
    ]

    rebar = []
    x_start, x_stop = -b / 2.0 + cover, b / 2.0 - cover
    for attr, y_sign in (("top", 1.0), ("bot", -1.0)):
        count = int(safe_float(getattr(section, f"{attr}_bars", 0)))
        dia = safe_float(getattr(section, f"{attr}_bar_dia", 0.0))
        if count <= 0 or dia <= 0.0:
            continue
        area = math.pi * dia**2 / 4.0
        for x in _even_spacing(x_start, x_stop, count):
            rebar.append((area, (x, y_sign * (d / 2.0 - cover))))

    if not rebar:
        raise ValueError(
            "perimeter_rebar_from_rect_section needs at least one reinforcing bar; "
            "the section's top/bottom bar counts are all zero."
        )
    y_values = [y for _, (_, y) in rebar]
    if min(y_values) == max(y_values):
        raise ValueError(
            "perimeter_rebar_from_rect_section needs bars on at least two faces "
            "(top and bottom); all bars share one y-coordinate, which cannot form "
            "an N-M-M surface."
        )

    return perimeter, rebar
