"""PEER 2015/01 column benchmark smoke test: build + modal period."""

import math
from pathlib import Path

import pytest

from fea_toolkit.benchmarks.peer2015_01_column import (
    PEER2015_01_TESTS,
    build_column,
    record_path,
    run_matrix,
    run_sequence,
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


def test_six_record_matrix_eq1_matches_and_all_converge():
    """The six-record matrix converges; EQ1 (the calibrated anchor) matches.

    The later tests (EQ3/EQ4/EQ6) under-predict drift because the model rebuilds
    a fresh column each run, while the physical test did not repair the column
    between runs (documented in ``docs/peer2015_01_column_benchmark.md``).
    Gated on all six records being present in the mirror.
    """
    if not all(Path(record_path(r)).exists() for _, r, *_ in PEER2015_01_TESTS):
        pytest.skip("PEER NGA records not in the local ground-motion mirror")

    rows = run_matrix()
    by_name = {row["name"]: row for row in rows}
    # EQ1 — the calibrated anchor — matches within ±15 %.
    assert 0.0072 < by_name["EQ1"]["drift"] < 0.0098, by_name["EQ1"]["drift"]
    # Every test converges and yields positive, finite response quantities.
    for row in rows:
        assert row["converged"], f"{row['name']} did not converge"
        assert row["drift"] > 0.0
        assert row["shear"] > 0.0
        assert row["moment"] > 0.0


def test_sequence_carries_damage_and_matches_measured_drift():
    """The six-test sequence (no repair) carries damage and matches the measured
    peak drift across EQ1–EQ6.

    EQ6's base shear/moment remain under-predicted (documented tooling
    limitation — the `ReinforcingSteel` rebar bar-buckling material is absent
    from the shipped OpenSeesPy wheel).  Gated on all six records being present
    in the mirror.
    """
    if not all(Path(record_path(r)).exists() for _, r, *_ in PEER2015_01_TESTS):
        pytest.skip("PEER NGA records not in the local ground-motion mirror")

    rows = run_sequence()
    by_name = {row["name"]: row for row in rows}
    for row in rows:
        assert row["converged"], f"{row['name']} did not converge"
        assert row["drift"] > 0.0 and row["shear"] > 0.0 and row["moment"] > 0.0
    # EQ1–EQ6 drift within ±20 % of the measured value.
    for name in ("EQ1", "EQ2", "EQ3", "EQ4", "EQ5", "EQ6"):
        row = by_name[name]
        lo, hi = 0.8 * row["drift_meas"], 1.2 * row["drift_meas"]
        assert lo < row["drift"] < hi, (
            f"{name} drift {row['drift']:.4f} outside ±20 % of {row['drift_meas']:.4f}"
        )
