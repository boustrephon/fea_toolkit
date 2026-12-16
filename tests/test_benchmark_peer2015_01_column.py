"""PEER 2015/01 column benchmark smoke test: build + modal period."""

import math

from fea_toolkit.benchmarks.peer2015_01_column import build_column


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
