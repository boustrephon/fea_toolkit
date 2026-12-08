"""Eurocode 2 (EN 1992-1-1) N-M-M interaction surface.

Implements the parabola-rectangle concrete stress-strain (Table 3.1) and
elasto-plastic reinforcement, with the four-pair strain-limit profile
(including the compressive-strain reduction for pure axial load), and returns
the N-M-M capacity surface via the slice/strip engine
(:mod:`fea_toolkit.capacity._nmm`).

Unit convention (see :mod:`fea_toolkit.capacity`): strengths are authored in
SI (Pa) and scaled with :func:`fea_toolkit.utils.stress_scale_factor`; geometry
is in model length units; the surface is returned in model force / force·length
units.
"""

from ._common import force_length_unit_label, force_unit_label, stress_scale_factor
from ._nmm import section_analysis
from ._section_nmm import NMMSurfaceResult, make_strain_func

# ── Nationally-determined parameters (EC2 recommended values) ────────
_ALPHA_CC = 1.0  # long-term / unfavourable-effects coefficient
_GAMMA_C = 1.5  # concrete material factor (persistent/transient)
_GAMMA_S = 1.15  # reinforcement material factor
_EUD_EUK = 0.9  # e_ud / e_uk ratio (class A)
_EUK = 0.025  # characteristic ultimate strain (class A)
_TOL = 1.0e-6


def _concrete_stress(e, f_cd, ec2, ecu2, n):
    """Parabola-rectangle concrete stress (compression positive, model units)."""
    if e <= 0.0 or e > ecu2:
        return 0.0
    if e > ec2:
        return f_cd
    return f_cd * (1.0 - (1.0 - e / ec2) ** n)


def _rebar_stress(e, f_yd, es):
    """Elasto-plastic reinforcement stress (model units)."""
    e_y = f_yd / es
    if e > e_y:
        return f_yd
    if e < -e_y:
        return -f_yd
    return es * e


def _balanced_strain(x, x2, x4, e_y, ecu2):
    """Balanced-point strain profile: linear from ``e_y`` to ``ecu2``."""
    eta = (x - x2) / (x4 - x2)
    return (1.0 - eta) * e_y + eta * (1.0 - _TOL) * ecu2


def nmm_surface(
    perimeter,
    rebar,
    f_ck_pa,
    f_yk_pa,
    units,
    es_pa=200.0e9,
    n_ang=36,
    n_slices=15,
    dev_tol=0.005,
    max_l=0.4,
):
    """Return the Eurocode 2 N-M-M surface.

    Args:
        perimeter: Closed polygon of ``(x, y)`` vertices in model length units
            (first point repeated, centroid at the origin).
        rebar: List of ``(area, (x, y))`` point-areas in model units.
        f_ck_pa: Concrete characteristic cylinder strength (Pa).
        f_yk_pa: Reinforcement characteristic yield strength (Pa).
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
    f_ck = f_ck_pa * stress
    f_yk = f_yk_pa * stress
    es = es_pa * stress

    # ── Material parameters (model stress units) ──────────────────────
    f_cd = _ALPHA_CC * f_ck / _GAMMA_C
    f_yd = f_yk / _GAMMA_S  # horizontal (elasto-plastic) plateau, no hardening
    f_ck_mpa = f_ck_pa / 1e6  # Table 3.1 expressions are MPa-based

    ec2 = 0.002 if f_ck_mpa < 50.0 else (2.0 + 0.085 * (f_ck_mpa - 50.0) ** 0.53) / 1000.0
    ecu2 = 0.0035 if f_ck_mpa < 50.0 else (2.6 + 35.0 * ((90.0 - f_ck_mpa) / 100.0) ** 4) / 1000.0
    n = 2.0 if f_ck_mpa <= 50.0 else 1.4 + 23.4 * ((90.0 - f_ck_mpa) / 100.0) ** 4
    e_y = -f_yd / es  # steel yield strain (tension, negative)
    e_ud = -_EUD_EUK * _EUK  # steel ultimate (tension, negative)

    def conc(e):
        return _concrete_stress(e, f_cd, ec2, ecu2, n)

    def steel(e):
        return _rebar_stress(e, f_yd, es)

    def strain_func(x1, x2, x3, x4):
        e_lims = [
            [(1.0 - _TOL) * e_ud, e_ud + (x4 - x2) / (x3 - x2) * (e_y - e_ud)],
            [(1.0 - _TOL) * e_ud, (1.0 - _TOL) * ecu2],
            [(x2 - x1) / (x4 - x1) * ecu2, (1.0 - _TOL) * ecu2],
            [(1.0 - _TOL) * ec2, (1.0 - _TOL) * ec2],
        ]
        return make_strain_func(e_lims, x2, x4)

    def bal_func(x1, x2, x3, x4):
        return lambda x, mu=1.0: _balanced_strain(x, x2, x4, e_y, ecu2)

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
        code="EC2",
        clause_key="EC2:3.1.5",
    )
