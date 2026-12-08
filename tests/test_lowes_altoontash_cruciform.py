"""Tests for the Park--Ruitong Unit 1 cruciform benchmark (P13, M2 AC1).

Verifies the PR1 frame builds for the Lowes--Altoontash joint and its two
low-cost alternatives (rigid panel zone, shear-panel-only rotational spring),
and that their monotonic pushover strengths are consistent and sane.  The
published Park--Ruitong Unit 1 targets are: experimental maximum strength
80.3 kN, initial stiffness 2.33 kN/mm (cyclic response); the monotonic backbone
sits above the cyclic peak (cyclic degradation), so the assertion bounds
reflect that.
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
    kent_park_confined,
    pushover_backbone,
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


@pytest.mark.parametrize("joint_type", ["rigid", "rotational", "lowes"])
def test_pushover_peak_consistent(joint_type):
    """Each joint model runs and reaches a sane, consistent monotonic peak."""
    ops.wipe()
    try:
        _, _, peak = pushover_backbone(ops, joint_type, dmax=40.0, dstep=0.5)
    finally:
        ops.wipe()
    # Monotonic backbone sits above the published cyclic peak (80.3 kN) but the
    # beam-governed strength is bounded well below any unphysical value.
    assert 80.0 < peak < 130.0


def test_low_cost_alternatives_match_lowes():
    """Rigid and rotational-spring joints reproduce the Lowes peak within 5%."""
    peaks = {}
    for jt in ("rigid", "rotational", "lowes"):
        ops.wipe()
        try:
            _, _, peak = pushover_backbone(ops, jt, dmax=40.0, dstep=0.5)
        finally:
            ops.wipe()
        peaks[jt] = peak
    lowes = peaks["lowes"]
    for jt in ("rigid", "rotational"):
        assert peaks[jt] == pytest.approx(lowes, rel=0.05)
