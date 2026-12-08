"""Hong Kong concrete code (CoP 2013) N-M-M interaction surface.

Implements the code's parabolic concrete stress-strain and elasto-plastic
reinforcement, with the three-pair strain-limit profile, and returns the N-M-M
capacity surface via the slice/strip engine
(:mod:`fea_toolkit.capacity._nmm`).

Unit convention (see :mod:`fea_toolkit.capacity`): strengths are authored in
SI (Pa) and scaled with :func:`fea_toolkit.utils.stress_scale_factor`; geometry
is in model length units; the surface is returned in model force / force·length
units.
"""

import math

from ._common import force_length_unit_label, force_unit_label, stress_scale_factor
from ._nmm import section_analysis
from ._section_nmm import NMMSurfaceResult, make_strain_func

# ── Material partial-safety factors (HK CoP 2013 Table 2.3) ──────────
_GAMMA_C = 1.5  # concrete in flexure / axial
_GAMMA_S = 1.15  # reinforcement
_TOL = 1.0e-6  # keep strains just inside the limits


def _concrete_stress(e, f_max, e_0, e_cu):
    """Parabolic-rectangle concrete stress (compression positive, model units)."""
    if e > e_cu:
        return 0.0
    if e > e_0:
        return f_max
    return max(0.0, f_max * (1.0 - (e / e_0 - 1.0) ** 2))


def _steel_stress(e, f_yd, es, e_u):
    """Elasto-plastic steel stress (model units)."""
    if abs(e) >= e_u:
        return 0.0
    return max(-f_yd, min(f_yd, es * e))


def _balanced_strain(x, x2, x4, e_y, e_cu):
    """Balanced-point strain profile: linear from ``e_y`` to ``e_cu``."""
    eta = (x - x2) / (x4 - x2)
    return (1.0 - eta) * e_y + eta * (1.0 - _TOL) * e_cu


def nmm_surface(
    perimeter,
    rebar,
    f_cu_pa,
    f_y_pa,
    units,
    es_pa=200.0e9,
    n_ang=36,
    n_slices=15,
    dev_tol=0.0005,
    max_l=0.4,
):
    """Return the Hong Kong concrete code N-M-M surface.

    Args:
        perimeter: Closed polygon of ``(x, y)`` vertices in model length units
            (first point repeated, centroid at the origin).
        rebar: List of ``(area, (x, y))`` point-areas in model units.
        f_cu_pa: Concrete cube strength (Pa).
        f_y_pa: Reinforcement yield strength (Pa).
        units: Model units dict ``{"F": ..., "L": ..., "T": ...}``.
        es_pa: Reinforcement Young's modulus (Pa).
        n_ang: Number of rotation angles.
        n_slices: Number of slices per angle.
        dev_tol: Adaptive-sampling deviation tolerance.
        max_l: Adaptive-sampling maximum segment length (scaled space).

    Returns:
        :class:`fea_toolkit.capacity._section_nmm.NMMSurfaceResult`.
    """
    stress = stress_scale_factor(units)
    f_cu = f_cu_pa * stress
    f_y = f_y_pa * stress
    es = es_pa * stress
    f_cu_mpa = f_cu_pa / 1e6  # the E-modulus expression is MPa-empirical

    # ── Material parameters (model stress units) ──────────────────────
    e_d_mpa = (3.46 * math.sqrt(f_cu_mpa / _GAMMA_C) + 3.21) * 1000.0
    e_d = e_d_mpa * 1e6 * stress
    f_max = 0.67 * f_cu / _GAMMA_C
    e_0 = 1.34 * f_cu / _GAMMA_C / e_d
    e_cu = 0.0035 - 0.00006 * math.sqrt(max(0.0, f_cu_mpa - 60.0))
    f_yd = f_y / _GAMMA_S
    e_y = -f_yd / es  # steel yield strain (tension, negative)
    e_u = -0.005  # steel ultimate strain (tension, negative)

    def conc(e):
        return _concrete_stress(e, f_max, e_0, e_cu)

    def steel(e):
        return _steel_stress(e, f_yd, es, 0.1)

    def strain_func(x1, x2, x3, x4):
        e_lims = [
            [(1.0 - _TOL) * e_u, e_u + (x4 - x2) / (x3 - x2) * (e_y - e_u)],
            [(1.0 - _TOL) * e_u, (1.0 - _TOL) * e_cu],
            [(1.0 - _TOL) * e_cu, (1.0 - _TOL) * e_cu],
        ]
        return make_strain_func(e_lims, x2, x4)

    def bal_func(x1, x2, x3, x4):
        return lambda x, mu=1.0: _balanced_strain(x, x2, x4, e_y, e_cu)

    mu, nmm = section_analysis.nmm_curves(
        (perimeter, conc),
        (rebar, steel),
        strain_func,
        bal_func,
        n_ang=n_ang,
        n_slices=n_slices,
        dev_tol=dev_tol,
        max_l=max_l,
    )

    return NMMSurfaceResult(
        surface=nmm,
        mu=[list(m) for m in mu],
        force_units=force_unit_label(units),
        moment_units=force_length_unit_label(units),
        code="HK",
        clause_key="HKCoP2013:6.1",
    )
