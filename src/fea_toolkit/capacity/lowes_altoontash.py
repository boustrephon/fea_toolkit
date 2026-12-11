"""Lowes--Altoontash (2003) beam-column joint calibration (PEER 2003/10).

Produces the OpenSees *material arguments* for the 13-spring Lowes--Altoontash
beam-column joint super-element (Lowes, Mitra & Altoontash 2004; PEER Report
2003/10; Mitra & Lowes, ASCE J. Struct. Eng. 133(1) 2007).  The super-element
is 8 bar-slip springs, 4 interface-shear springs and 1 shear-panel spring; this
module calibrates each from SI-authored inputs (see ``docs/rc_joint_model.md``).

* **Bar-slip** (``BarSlip`` × 8) — from each bar group's concrete strength,
  bar yield / ultimate strength, Young's modulus, bar diameter, development
  length, bar count, joint dimensions and bond condition.
* **Interface shear** (near-rigid ``Elastic`` × 4) — a pinned large stiffness;
  no calibration.
* **Shear panel** (``Pinching4`` × 1) — the MCFT envelope
  (``procUniaxialPinching.tcl``) over the joint volume, with the Pinching4
  "energy" damage rule (PEER 2003/10 §3.3).

Unit convention (``.clinerules`` §4.6, shared with
:mod:`fea_toolkit.capacity`): strengths and moduli are authored in **SI (Pa)**
and scaled to the model's unit system with
:func:`fea_toolkit.utils.stress_scale_factor`; geometry (bar diameters, joint
dimensions) is in the model's length unit.  The module never hand-converts and
never scales twice.  The ``benchmarks.lowes_altoontash`` reference hard-codes
N/mm/MPa under the §4.6 direct-construction exception;
``tests/test_capacity_lowes_altoontash`` cross-checks this module against it
(the PR1 reproduction test).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..utils import force_scale_factor, length_scale_factor, stress_scale_factor

# ═══════════════════════════════════════════════════════════════════
# Pinching4 "energy" damage rule (PEER 2003/10 §3.3, PR1.tcl)
# ═══════════════════════════════════════════════════════════════════
# Dimensionless — no unit scaling.  Transcribed from the beamColumnJoint
# example's Pinching4 material (``procUniaxialPinching.tcl``).
GAMMA_K = (1.13364492409642, 0.0, 0.10111033064469, 0.0, 0.91652498468618)
GAMMA_D = (0.12, 0.0, 0.23, 0.0, 0.95)
GAMMA_F = (1.11, 0.0, 0.319, 0.0, 0.125)
GAMMA_E = 10.0
R_DISP = (0.25, 0.25)
R_FORCE = (0.15, 0.15)
U_FORCE = (0.0, 0.0)

# Near-rigid interface-shear stiffness, authored in SI (N/m).
_INTERFACE_SHEAR_SI = 1.0e13


@dataclass(frozen=True)
class BarSlipSpec:
    """Calibration inputs for one ``BarSlip`` spring (Lowes--Altoontash §4.2).

    Strengths and moduli (``fc``, ``fs``, ``es``, ``fsu``, ``esh``) are
    authored in SI (Pa); geometry (``dbar``, ``ljoint``, ``wid``, ``dep``) is
    in the model's length unit.  ``nbars`` is a count and ``bsflag`` /
    ``location`` are the OpenSees ``BarSlip`` string flags.
    """

    fc: float
    fs: float
    es: float
    fsu: float
    esh: float
    dbar: float
    ljoint: float
    nbars: int
    wid: float
    dep: float
    bsflag: str = "strong"
    location: str = "column"


def bar_slip_material_args(spec: BarSlipSpec, units: dict) -> tuple:
    """Return the 12 arguments for ``ops.uniaxialMaterial('BarSlip', tag, *args)``.

    The stress-valued fields are scaled from SI (Pa) to the model's stress
    unit with :func:`fea_toolkit.utils.stress_scale_factor`; the geometry
    fields are already in the model's length unit and pass through unchanged.

    These are the 12 *calibration* values only.  The builder's native-joint
    emitter appends the explicit ``damage``/``unit`` flags to this tuple so
    OpenSees never infers the unit system from the ``fc`` magnitude; this pure
    calibration tuple is unit-agnostic and stops at ``location``.

    Args:
        spec: Bar-slip calibration inputs (SI strengths, model-length geometry).
        units: Model units dict, e.g. ``{"F": "N", "L": "mm", "T": "C"}``.

    Returns:
        The ``BarSlip`` argument tuple in model units.
    """
    s = stress_scale_factor(units)
    return (
        spec.fc * s,
        spec.fs * s,
        spec.es * s,
        spec.fsu * s,
        spec.esh * s,
        spec.dbar,
        spec.ljoint,
        spec.nbars,
        spec.wid,
        spec.dep,
        spec.bsflag,
        spec.location,
    )


def interface_shear_stiffness(units: dict) -> float:
    """Return the near-rigid interface-shear ``Elastic`` stiffness (force/length).

    Authored in SI (N/m) and scaled to the model's unit system.  The value is
    a pinned large stiffness with no calibration — it only enforces shear
    transfer at the member/column interfaces.

    Args:
        units: Model units dict.

    Returns:
        Interface-shear stiffness in model force/length.
    """
    return _INTERFACE_SHEAR_SI * force_scale_factor(units) / length_scale_factor(units)


def shear_panel_pinching4_args(
    stress_pa: tuple[float, ...],
    distortion: tuple[float, ...],
    joint_volume: float,
    units: dict,
    *,
    gamma_k: tuple[float, ...] = GAMMA_K,
    gamma_d: tuple[float, ...] = GAMMA_D,
    gamma_f: tuple[float, ...] = GAMMA_F,
    gamma_e: float = GAMMA_E,
    r_disp: tuple[float, float] = R_DISP,
    r_force: tuple[float, float] = R_FORCE,
    u_force: tuple[float, float] = U_FORCE,
) -> list:
    """Return the 39-argument ``Pinching4`` tuple for the shear-panel spring.

    The shear panel is the MCFT envelope (``procUniaxialPinching.tcl``)
    expressed as a shear-stress envelope ``stress_pa`` (SI Pa, positive) over
    ``distortion`` (dimensionless).  The Pinching4 force axis is the
    shear-equivalent moment ``stress × joint_volume``: each stress point is
    scaled to the model's stress unit and multiplied by ``joint_volume``
    (model length³) to give model force × length.  The damage parameters
    default to the PEER 2003/10 §3.3 "energy" rule.

    Args:
        stress_pa: Four MCFT envelope stresses (Pa, positive).
        distortion: Four matching shear distortions (dimensionless).
        joint_volume: Joint volume in model length³.
        units: Model units dict.
        gamma_k: Pinching4 stiffness-degradation parameters.
        gamma_d: Pinching4 reloading-degradation parameters.
        gamma_f: Pinching4 strength-degradation parameters.
        gamma_e: Pinching4 maximum-energy exponent.
        r_disp: Reloading displacement ratios.
        r_force: Reloading force ratios.
        u_force: Unloading force ratios.

    Returns:
        The full ``Pinching4`` argument list in model units.
    """
    s = stress_scale_factor(units)
    pos_f = [v * s * joint_volume for v in stress_pa]
    pos_d = list(distortion)
    args = []
    for f, d in zip(pos_f, pos_d):
        args += [f, d]
    for f, d in zip(pos_f, pos_d):
        args += [-f, -d]
    args += [
        r_disp[0],
        r_force[0],
        u_force[0],
        r_disp[1],
        r_force[1],
        u_force[1],
    ]
    args += list(gamma_k) + list(gamma_d) + list(gamma_f)
    args += [gamma_e, "energy"]
    return args


__all__ = [
    "GAMMA_D",
    "GAMMA_E",
    "GAMMA_F",
    "GAMMA_K",
    "R_DISP",
    "R_FORCE",
    "U_FORCE",
    "BarSlipSpec",
    "bar_slip_material_args",
    "interface_shear_stiffness",
    "shear_panel_pinching4_args",
]
