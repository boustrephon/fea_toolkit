"""Shared plumbing for the slice/strip N-M-M capacity modules.

The vendored engine (:mod:`fea_toolkit.capacity._nmm`) provides the geometry
slicing, section integration and surface sampling; this module supplies the
shared result dataclass and the strain-limit parameterisation used by the
code-specific modules (:mod:`fea_toolkit.capacity.hk_concrete`,
:mod:`fea_toolkit.capacity.eurocode2`).
"""

from dataclasses import dataclass
from itertools import accumulate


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
