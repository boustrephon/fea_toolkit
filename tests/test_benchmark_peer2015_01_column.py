"""PEER 2015/01 column benchmark smoke test: build + modal period."""

import math
from pathlib import Path

import pytest

from fea_toolkit.benchmarks.peer2015_01_column import (
    build_column,
    record_path,
    run_transient,
)


def _modal_period() -> float:
    import openseespy.opensees as ops

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    build_column()
    ops.constraints("Plain")
    ops.numberer("Plain")
    ops.system("FullGeneral")
    eig = ops.eigen(1)
    period = 2.0 * math.pi / math.sqrt(eig[0])
    ops.wipe()
    return period


def test_column_builds_and_modal_period_is_plausible():
    """The column builds and its fundamental period is in a plausible band.

    The gross-stiffness cantilever estimate is ≈ 0.6 s; the cracked section
    (which the force-based fiber element reproduces only once loads crack the
    concrete) is not asserted here — this smoke test only checks the model is
    sane and the eigen solve converges.
    """
    period = _modal_period()
    assert 0.3 < period < 2.0, f"unexpected fundamental period {period:.3f} s"


def test_transient_eq1_matches_measured_drift():
    """The calibrated transient runner reproduces the measured EQ1 drift.

    Measured EQ1 peak drift is 0.85 % (report Table 3.1).  The calibrated model
    (cracked stiffness ``concrete_ec_factor=0.6`` + 2 % damping) reproduces it
    within the T3 band.  Gated on the record being present in the mirror.
    """
    record = "RSN737_LOMAP_AGW090.AT2"
    if not Path(record_path(record)).exists():
        pytest.skip("PEER NGA record not in the local ground-motion mirror")

    result = run_transient(record)
    assert result["converged_steps"] == result["num_steps"], (
        f"transient failed to converge: {result['converged_steps']}/{result['num_steps']} steps"
    )
    # Measured 0.85 % — assert within ±15 % (the T3 experimental band).
    assert 0.0072 < result["peak_drift"] < 0.0098, result["peak_drift"]
