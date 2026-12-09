"""PR1-reproduction test for the unit-aware Lowes--Altoontash calibration.

Feeds the production calibration module
(:mod:`fea_toolkit.capacity.lowes_altoontash`) the Park--Ruitong Unit 1 section
inputs, authored in the toolkit's SI convention (strengths/moduli in Pa,
geometry in the model's mm), and asserts it reproduces the committed PR1
materials in :mod:`fea_toolkit.benchmarks.lowes_altoontash` — the ``BarSlip``
argument tuples and the 39-argument ``Pinching4`` shear-panel tuple — to
numerical precision.

This is the "correctness anchor" from ``docs/rc_joint_model.md``: it catches a
1000× unit-scaling bug (SI Pa vs model MPa) and any MCFT transcription drift at
the cheapest possible layer, with no OpenSees model involved.
"""

import pytest

from fea_toolkit.benchmarks.lowes_altoontash import (
    PR1_BEAM_BOTTOM,
    PR1_BEAM_TOP,
    PR1_COLUMN,
    PR1_INTERFACE_SHEAR_E,
)
from fea_toolkit.benchmarks.lowes_altoontash import (
    bar_slip_material_args as bench_bar_slip_args,
)
from fea_toolkit.benchmarks.lowes_altoontash import (
    shear_panel_pinching4_args as bench_shear_panel_args,
)
from fea_toolkit.capacity.lowes_altoontash import (
    BarSlipSpec,
    bar_slip_material_args,
    interface_shear_stiffness,
    shear_panel_pinching4_args,
)

# Park--Ruitong Unit 1 (1988) inputs, authored in the capacity convention:
# strengths and moduli in SI (Pa), geometry in the model length unit (mm).
UNITS = {"F": "N", "L": "mm", "T": "C"}

BEAM_BOTTOM = BarSlipSpec(
    fc=45.9e6,
    fs=294.0e6,
    es=210.4e9,
    fsu=434.0e6,
    esh=0.002322 * 210.4e9,
    dbar=16.0,
    ljoint=406.0,
    nbars=2,
    wid=305.0,
    dep=457.0,
    location="beamBot",
)
BEAM_TOP = BarSlipSpec(
    fc=45.9e6,
    fs=294.0e6,
    es=210.4e9,
    fsu=434.0e6,
    esh=0.002322 * 210.4e9,
    dbar=16.0,
    ljoint=406.0,
    nbars=5,
    wid=305.0,
    dep=457.0,
    location="beamTop",
)
COLUMN = BarSlipSpec(
    fc=45.9e6,
    fs=498.0e6,
    es=196.6e9,
    fsu=660.0e6,
    esh=0.004216 * 196.6e9,
    dbar=16.0,
    ljoint=457.0,
    nbars=3,
    wid=305.0,
    dep=406.0,
    location="column",
)

# MCFT shear-panel envelope, authored in SI (Pa) — the committed PR1 stress
# points (MPa) × 1e6, with the dimensionless distortion unchanged.
SHEAR_PANEL_STRESS_PA = (2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3)
SHEAR_PANEL_DISTORTION = (0.0002, 0.004465, 0.0131, 0.0269)

# Joint volume (mm³): column depth × beam depth × column width.
JOINT_VOLUME_MM3 = 406.0 * 457.0 * 305.0


def _assert_args_equal(actual, expected):
    """Assert two material argument sequences agree to numerical precision."""
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected):
        if isinstance(e, str):
            assert a == e
        else:
            assert a == pytest.approx(e, rel=1e-12, abs=1e-12)


@pytest.mark.parametrize(
    ("spec", "bench"),
    [
        (BEAM_BOTTOM, PR1_BEAM_BOTTOM),
        (BEAM_TOP, PR1_BEAM_TOP),
        (COLUMN, PR1_COLUMN),
    ],
)
def test_bar_slip_material_args_reproduce_pr1(spec, bench):
    """The SI-authored bar groups reproduce the committed PR1 ``BarSlip`` args."""
    _assert_args_equal(
        bar_slip_material_args(spec, UNITS),
        bench_bar_slip_args(bench),
    )


def test_shear_panel_pinching4_reproduces_pr1():
    """The MCFT envelope reproduces the committed PR1 ``Pinching4`` tuple."""
    actual = shear_panel_pinching4_args(
        SHEAR_PANEL_STRESS_PA,
        SHEAR_PANEL_DISTORTION,
        JOINT_VOLUME_MM3,
        UNITS,
    )
    expected = bench_shear_panel_args()
    assert len(actual) == 39
    _assert_args_equal(actual, expected)


def test_interface_shear_stiffness_reproduces_pr1():
    """The near-rigid interface-shear stiffness reproduces 1e10 N/mm."""
    assert interface_shear_stiffness(UNITS) == pytest.approx(PR1_INTERFACE_SHEAR_E, rel=1e-12)


def test_stress_scaling_in_kn_m_model():
    """SI strengths scale to kN/m² in a kN-m model — no hard-coded N/mm.

    The same physical bar (45.9 MPa concrete, 16 mm bar) authored in SI and a
    kN-m model scales to 45900 kN/m² (not 45.9 — a hard-coded N/mm² value that
    would be 1000× under-strength — nor 45.9e6, 1000× over-strength).
    """
    kn_m_units = {"F": "kN", "L": "m", "T": "C"}
    spec = BarSlipSpec(
        fc=45.9e6,
        fs=294.0e6,
        es=210.4e9,
        fsu=434.0e6,
        esh=0.002322 * 210.4e9,
        dbar=0.016,
        ljoint=0.406,
        nbars=2,
        wid=0.305,
        dep=0.457,
        location="beamBot",
    )
    args = bar_slip_material_args(spec, kn_m_units)
    assert args[0] == pytest.approx(45900.0, rel=1e-12)  # fc (kN/m² = 45.9 MPa)
    assert args[5] == pytest.approx(0.016)  # dbar passes through in metres
