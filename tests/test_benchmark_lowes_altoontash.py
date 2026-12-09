"""Smoke tests for the Lowes--Altoontash joint calibration (P13, M2 AC1).

Verifies the two hardest-to-get-right springs -- the ``BarSlip`` bar-slip and the
``Pinching4`` shear panel -- build and respond, before the full 13-spring
super-element composition (``beamColumnJoint`` -> ``zeroLength`` + rigid links)
is wired and validated against the published Park--Ruitong hysteresis.
"""

import math

from fea_toolkit.benchmarks.lowes_altoontash import (
    PR1_BEAM_BOTTOM,
    PR1_GAMMA_D,
    PR1_GAMMA_E,
    PR1_GAMMA_F,
    PR1_GAMMA_K,
    PR1_R_DISP,
    PR1_R_FORCE,
    PR1_SHEAR_PANEL_DISTORTION,
    PR1_SHEAR_PANEL_STRESS,
    PR1_U_FORCE,
    bar_slip_material_args,
    shear_panel_pinching4_args,
)


def _monotonic_pull(material_name, args, disp_max, n_steps=200):
    """Pull a single-DOF zeroLength spring; return |force| magnitudes.

    ``eleResponse('force')[0]`` is the force at node 1 (the reaction), which is
    negative under the applied +x displacement; we return its magnitude.
    """
    import openseespy.opensees as ops

    magnitudes = []
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 2, "-ndf", 3)
        ops.node(1, 0.0, 0.0)
        ops.node(2, 0.0, 0.0)
        ops.fix(1, 1, 1, 1)
        ops.fix(2, 0, 1, 1)
        ops.uniaxialMaterial(material_name, 1, *args)
        ops.element("zeroLength", 1, 1, 2, "-mat", 1, "-dir", 1)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 1.0, 0.0, 0.0)
        ops.constraints("Plain")
        ops.numberer("Plain")
        ops.system("BandGeneral")
        ops.test("NormUnbalance", 1.0e-6, 20)
        ops.algorithm("Newton")
        ops.integrator("DisplacementControl", 2, 1, disp_max / n_steps)
        ops.analysis("Static")
        for _ in range(n_steps):
            if ops.analyze(1) != 0:
                break
            magnitudes.append(abs(ops.eleResponse(1, "force")[0]))
    finally:
        ops.wipe()
    return magnitudes


def test_bar_slip_backbone_responds():
    """The BarSlip spring builds and develops a finite, growing resistance."""
    spec = PR1_BEAM_BOTTOM
    args = bar_slip_material_args(spec)
    mags = _monotonic_pull("BarSlip", args, disp_max=10.0)
    assert len(mags) > 0, "no converged steps"
    assert all(math.isfinite(m) for m in mags)
    peak = max(mags)
    a_bar = math.pi * spec.dbar**2 / 4.0
    expected_yield = spec.fs * spec.nbars * a_bar  # N
    # The backbone must reach a meaningful fraction of the bar-group yield
    # force (not necessarily the exact yield -- that is benchmark validation).
    assert peak >= 0.3 * expected_yield
    assert peak <= 1.2 * spec.fsu * spec.nbars * a_bar


def test_shear_panel_pinching4_builds_and_responds():
    """The shear-panel Pinching4 builds (39 args) and responds finitely."""
    args = shear_panel_pinching4_args()
    assert len(args) == 39
    mags = _monotonic_pull("Pinching4", args, disp_max=0.03)
    assert len(mags) > 0, "no converged steps"
    assert all(math.isfinite(m) for m in mags)
    assert max(mags) > 0.0


def test_shear_panel_damage_params_transcribed_exactly():
    """Pin the shear-panel damage parameters to the PR1.tcl transcription.

    These are the exact values from the ``beamColumnJoint`` example's
    ``Pinching4`` material (PEER 2003/10 §3.3), transcribed 2026-12-08.  The
    test guards against a silent drift back to generic pinching defaults.
    """
    assert PR1_SHEAR_PANEL_STRESS == (2.1932, 4.0872, 4.4862, 4.4862e-3)
    assert PR1_SHEAR_PANEL_DISTORTION == (0.0002, 0.004465, 0.0131, 0.0269)
    assert PR1_R_DISP == (0.25, 0.25)
    assert PR1_R_FORCE == (0.15, 0.15)
    assert PR1_U_FORCE == (0.0, 0.0)
    assert PR1_GAMMA_K == (1.13364492409642, 0.0, 0.10111033064469, 0.0, 0.91652498468618)
    assert PR1_GAMMA_D == (0.12, 0.0, 0.23, 0.0, 0.95)
    assert PR1_GAMMA_F == (1.11, 0.0, 0.319, 0.0, 0.125)
    assert PR1_GAMMA_E == 10.0
    # The damage rule is "energy", not "cycle" or "ductility".
    assert shear_panel_pinching4_args()[-1] == "energy"
