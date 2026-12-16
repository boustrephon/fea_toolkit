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


def test_transient_eq1_runs_and_gives_plausible_drift():
    """The transient runner reproduces the EQ1 response in a plausible band.

    The measured EQ1 peak drift is 0.85 %; the gross-stiffness first-pass model
    under-predicts (cracked-section stiffness and damping calibration are the
    remaining work), so this only asserts the path runs to completion and lands
    in a broad band.  Gated on the record being present in the local mirror.
    """
    record = "RSN737_LOMAP_AGW090.AT2"
    if not Path(record_path(record)).exists():
        pytest.skip("PEER NGA record not in the local ground-motion mirror")

    result = run_transient(record)
    assert result["converged_steps"] == result["num_steps"], (
        f"transient failed to converge: {result['converged_steps']}/{result['num_steps']} steps"
    )
    assert 0.001 < result["peak_drift"] < 0.02, result["peak_drift"]
