"""Tests for the Park--Ruitong Unit 1 cruciform benchmark (P13, M2 AC1).

Verifies the PR1 frame builds for the Lowes--Altoontash joint and its two
low-cost alternatives (rigid panel zone, shear-panel-only rotational spring),
and that their pushover strengths are consistent and close to the published
Park--Ruitong Unit 1 maximum strength of 80.3 kN.  The base shear is recovered
from the beam-tip roller reactions (global equilibrium) -- the column's own
reported shear is corrupted by the joint's rigid-link MPCs.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.lowes_altoontash_cruciform import (
    COL_COV,
    COL_TS_AREA,
    COL_TS_FY,
    COL_TS_LENGTH,
    COL_TS_SPACE,
    COL_UNCONF_EC,
    COL_UNCONF_FC,
    COL_Y,
    COL_Z,
    hysteresis_metrics,
    kent_park_confined,
    pushover_backbone,
    pushover_backbone_3d,
    run_cyclic,
)


def test_kent_park_confined_valid():
    """The modified Kent--Park concrete points are negative and monotonic."""
    col = kent_park_confined(
        COL_UNCONF_FC,
        COL_UNCONF_EC,
        COL_Y,
        COL_Z,
        COL_COV,
        COL_TS_SPACE,
        COL_TS_LENGTH,
        COL_TS_FY,
        COL_TS_AREA,
    )
    # Concrete01 expects fc < fcu < 0 and epscu < epsc < 0 (all compression, the
    # crushing strain is more negative than the peak strain).
    assert col["conf_fc"] < col["conf_fcu"] < 0.0
    assert col["conf_ecu"] < col["conf_ec"] < 0.0
    assert col["unconf_fcu"] < 0.0
    # confinement raises the peak strength above unconfined (|fc|):
    assert abs(col["conf_fc"]) > abs(COL_UNCONF_FC)


@pytest.mark.parametrize("joint_type", ["rigid", "rotational", "composed", "native"])
def test_pushover_peak_close_to_published(joint_type):
    """Each joint model runs and lands within ~15% of the published 80.3 kN."""
    ops.wipe()
    try:
        _, _, peak = pushover_backbone(ops, joint_type, dmax=60.0, dstep=0.5)
    finally:
        ops.wipe()
    assert 65.0 < peak < 92.0


def test_low_cost_alternatives_match_composed():
    """Rigid and rotational-spring joints reproduce the composed peak within 5%."""
    peaks = {}
    for jt in ("rigid", "rotational", "composed"):
        ops.wipe()
        try:
            _, _, peak = pushover_backbone(ops, jt, dmax=60.0, dstep=0.5)
        finally:
            ops.wipe()
        peaks[jt] = peak
    composed = peaks["composed"]
    for jt in ("rigid", "rotational"):
        assert peaks[jt] == pytest.approx(composed, rel=0.05)


def test_cyclic_converges_and_peaks_near_published():
    """The reversed-cyclic protocol converges and peaks near 80.3 kN."""
    ops.wipe()
    try:
        drifts, _, peak = run_cyclic(ops, "composed", peaks=(30.0,), dstep=0.1)
    finally:
        ops.wipe()
    assert len(drifts) > 100  # a full push-pull cycle was driven
    assert 65.0 < peak < 92.0


def test_native_element_matches_composition():
    """The native ``beamColumnJoint`` element reproduces the 13-spring composition.

    The native element and the explicit composition are the *same* Lowes--Altoontash
    model built two ways, so their pushover peaks must agree (within 5%) and both
    land within ~15% of the published 80.3 kN.
    """
    ops.wipe()
    try:
        _, _, comp = pushover_backbone(ops, "composed", dmax=60.0, dstep=0.5)
        ops.wipe()
        _, _, native = pushover_backbone(ops, "native", dmax=60.0, dstep=0.5)
    finally:
        ops.wipe()
    assert native == pytest.approx(comp, rel=0.05)
    assert 65.0 < native < 92.0


def test_native_element_builds_and_runs_in_3d():
    """The native ``beamColumnJoint`` builds and runs in a 3D domain (Phase 2 smoke test).

    In a ``ndm=3``/``ndf=6`` domain the ``beamColumnJoint`` command dispatches to
    ``BeamColumnJoint3d``; the planar-3D cruciform builds, converges in a
    monotonic pushover, and reproduces the 2D native peak within 1% — confirming
    the 3D element is wired correctly and its in-plane physics is unchanged.
    """
    ops.wipe()
    try:
        _, _, peak_2d = pushover_backbone(ops, "native", dmax=60.0, dstep=0.5)
        ops.wipe()
        _, _, peak_3d = pushover_backbone_3d(ops, dmax=60.0, dstep=0.5)
    finally:
        ops.wipe()
    assert 65.0 < peak_3d < 92.0
    assert peak_3d == pytest.approx(peak_2d, rel=0.01)


def _cyclic_metrics(joint_type):
    ops.wipe()
    try:
        drifts, shears, _ = run_cyclic(ops, joint_type, peaks=(10.0, 45.0), dstep=0.1)
    finally:
        ops.wipe()
    return hysteresis_metrics(drifts, shears)


def test_hysteresis_shape_ordering():
    """The composed joint is the most pinched; rigid the least.

    Pinching ratio (strength at zero drift / peak, PEER 2003/10) falls and
    energy dissipation rises from the composed model to the rigid joint.
    """
    m = {jt: _cyclic_metrics(jt) for jt in ("rigid", "rotational", "composed")}
    # Most pinched (lowest pinching ratio) for the full 13-spring composed model.
    assert m["composed"]["pinching_ratio"] < m["rigid"]["pinching_ratio"]
    assert m["composed"]["pinching_ratio"] < m["rotational"]["pinching_ratio"]
    # Least energy dissipation for the most pinched model.
    assert m["composed"]["energy_per_cycle"] < m["rigid"]["energy_per_cycle"]
    assert m["composed"]["energy_per_cycle"] < m["rotational"]["energy_per_cycle"]
    # All ratios are sane (0 < pinching <= 1).
    for jt in m:
        assert 0.0 < m[jt]["pinching_ratio"] <= 1.0
