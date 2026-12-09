"""Lowes--Altoontash (2003) beam-column joint -- Park--Ruitong Unit 1.

Reference implementation: the OpenSees ``beamColumnJoint`` example ``PR1.tcl``
(N. Mitra, Feb 2003) and its calibration procedures ``procMKPC.tcl`` /
``procUniaxialPinching.tcl``, reproducing PEER Report 2003/10 (Lowes, Mitra &
Altoontash 2004).

The joint super-element is 13 one-dimensional components -- 8 bar-slip springs,
1 shear-panel spring and 4 interface-shear springs -- wired to 4 external nodes.
The native ``beamColumnJoint`` element *is* wrapped in the shipped OpenSeesPy
wheel (verified 2026-12-09: it dispatches to ``BeamColumnJoint2d`` in a 2D
domain and ``BeamColumnJoint3d`` in a 3D domain); this module nonetheless
composes the joint from primitives -- ``BarSlip`` (bar-slip), ``Pinching4``
(shear panel) and a stiff-elastic material (interface shear) behind
``zeroLength`` springs and rigid links -- as an independent implementation that
cross-checks the native element and exposes the 13 springs directly for
calibration inspection.

Units: N, mm (the PR1 specimen is authored in mm / MPa).  Strengths are authored
here in the *specimen's* own unit system, not SI -- this is a benchmark
generator (direct construction, ``.clinerules`` 4.6 exception), not a parser path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BarSlipSpec:
    """Calibration inputs for one BarSlip spring (Lowes--Altoontash 4.2)."""

    fc: float  # concrete compressive strength (MPa, positive)
    fs: float  # bar yield strength (MPa)
    es: float  # bar Young's modulus (MPa)
    fsu: float  # bar ultimate strength (MPa)
    esh: float  # strain-hardening modulus (MPa)
    dbar: float  # bar diameter (mm)
    ljoint: float  # bar development length within the joint (mm)
    nbars: int  # number of bars in the group
    wid: float  # joint width (mm)
    dep: float  # joint depth (mm)
    bsflag: str = "strong"  # bond-strength flag: "strong" | "weak"
    location: str = "column"  # "beamTop" | "beamBot" | "column"


# Beam and column bar groups (PR1.tcl ``bs_*`` / ``cs_*``).
PR1_BEAM_BOTTOM = BarSlipSpec(
    fc=45.9,
    fs=294.0,
    es=210400.0,
    fsu=434.0,
    esh=0.002322 * 210400.0,
    dbar=16.0,
    ljoint=406.0,
    nbars=2,
    wid=305.0,
    dep=457.0,
    location="beamBot",
)
PR1_BEAM_TOP = BarSlipSpec(
    fc=45.9,
    fs=294.0,
    es=210400.0,
    fsu=434.0,
    esh=0.002322 * 210400.0,
    dbar=16.0,
    ljoint=406.0,
    nbars=5,
    wid=305.0,
    dep=457.0,
    location="beamTop",
)
PR1_COLUMN = BarSlipSpec(
    fc=45.9,
    fs=498.0,
    es=196600.0,
    fsu=660.0,
    esh=0.004216 * 196600.0,
    dbar=16.0,
    ljoint=457.0,
    nbars=3,
    wid=305.0,
    dep=406.0,
    location="column",
)

# Joint geometry.
PR1_JOINT_WIDTH = 406.0  # column depth (colY)
PR1_JOINT_HEIGHT = 457.0  # beam depth (bmY)
PR1_JOINT_DEPTH = 305.0  # column width (colZ)
PR1_JOINT_VOLUME = PR1_JOINT_WIDTH * PR1_JOINT_HEIGHT * PR1_JOINT_DEPTH

# Interface-shear springs are deliberately near-rigid (PR1.tcl
# ``uniaxialMaterial Elastic 1 10000000000.0``): a force-vs-displacement
# stiffness in N/mm that pins shear transfer at the beam/column interfaces.
PR1_INTERFACE_SHEAR_E = 1.0e10

# Shear-panel envelope (MCFT, PR1.tcl): shear-equivalent moment (N.mm) vs shear
# distortion (dimensionless).  Damage parameters transcribed *exactly* from
# PR1.tcl (the Pinching4 "energy" damage rule, PEER 2003/10 §3.3): reloading
# ratio rDisp, reloading-force ratio rForce, unloading-strength ratio uForce,
# unloading/reloading stiffness-degradation coefficients gammaK/gammaD, the
# strength-degradation set gammaF and the maximum-energy exponent gammaE.
PR1_SHEAR_PANEL_STRESS = (2.1932, 4.0872, 4.4862, 4.4862e-3)  # MPa (p4 = p3 * 1e-3)
PR1_SHEAR_PANEL_DISTORTION = (0.0002, 0.004465, 0.0131, 0.0269)
PR1_GAMMA_K = (1.13364492409642, 0.0, 0.10111033064469, 0.0, 0.91652498468618)
PR1_GAMMA_D = (0.12, 0.0, 0.23, 0.0, 0.95)
PR1_GAMMA_F = (1.11, 0.0, 0.319, 0.0, 0.125)
PR1_GAMMA_E = 10.0
PR1_R_DISP = (0.25, 0.25)
PR1_R_FORCE = (0.15, 0.15)
PR1_U_FORCE = (0.0, 0.0)


def bar_slip_material_args(spec: BarSlipSpec) -> tuple:
    """Arguments for ``ops.uniaxialMaterial('BarSlip', tag, *args)``."""
    return (
        spec.fc,
        spec.fs,
        spec.es,
        spec.fsu,
        spec.esh,
        spec.dbar,
        spec.ljoint,
        spec.nbars,
        spec.wid,
        spec.dep,
        spec.bsflag,
        spec.location,
    )


def shear_panel_pinching4_args(joint_volume: float = PR1_JOINT_VOLUME) -> list:
    """Full 39-argument ``Pinching4`` tuple for the shear-panel spring."""
    pos_f = [v * joint_volume for v in PR1_SHEAR_PANEL_STRESS]
    pos_d = list(PR1_SHEAR_PANEL_DISTORTION)
    args = []
    for f, d in zip(pos_f, pos_d):
        args += [f, d]
    for f, d in zip(pos_f, pos_d):
        args += [-f, -d]
    args += [
        PR1_R_DISP[0],
        PR1_R_FORCE[0],
        PR1_U_FORCE[0],
        PR1_R_DISP[1],
        PR1_R_FORCE[1],
        PR1_U_FORCE[1],
    ]
    args += list(PR1_GAMMA_K) + list(PR1_GAMMA_D) + list(PR1_GAMMA_F)
    args += [PR1_GAMMA_E, "energy"]
    return args
