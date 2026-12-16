"""DesignSafe G+4 bare-frame transcription — build + modal smoke test.

Requires the DesignSafe dataset (Bhat & Singh 2024) at the path below, which
is *not* committed to the repository; the tests skip when it is absent (see
``docs/designsafe_rc_frame_benchmark.md``).
"""

from pathlib import Path

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.designsafe_rc_frame import build_bare_frame, modal_periods

#: Candidate locations for the DesignSafe G+4 bare-frame model directory.
_TCL_DIR_CANDIDATES = (
    Path.home()
    / "Downloads/Simulation--fly-ash-brick-and-aac-block-masonry-infilled-rc-frame-buildings-opensees-models-and-responses/data/Model--opensees-model-data/data/G+4 Bare Frame",
)


def _find_tcl_dir():
    for candidate in _TCL_DIR_CANDIDATES:
        if (candidate / "main.tcl").exists():
            return candidate
    return None


TCL_DIR = _find_tcl_dir()

pytestmark = pytest.mark.skipif(TCL_DIR is None, reason="DesignSafe dataset not present")


@pytest.fixture(autouse=True)
def _clean_domain():
    yield
    ops.wipe()


class TestBareFrameTranscription:
    def test_build_counts_match_dataset(self):
        stats = build_bare_frame(TCL_DIR)
        # The G+4 bare frame: 190 elastic beams, 120 fiber columns, 380 IMK
        # hinges + 120 RCJointModel3D rigid zeroLength links = 500 zeroLength,
        # 596 rigid links, 10 fiber sections.
        assert stats["elastic_beam"] == 190
        assert stats["force_beam"] == 120
        assert stats["zero_length"] == 500
        assert stats["fiber_section"] == 10
        assert stats["elastic_section"] == 1
        assert stats["rigid_link"] == 596

    def test_modal_periods(self):
        periods = modal_periods(TCL_DIR, 6)
        assert len(periods) == 6
        assert all(p > 0.0 for p in periods)
        # Flexible bare RC frame — fundamental period in the expected band.
        assert 2.0 < periods[0] < 6.0
        # X and Y translational modes come first (closely spaced), then higher
        # modes — the periods are monotonically decreasing.
        assert periods == sorted(periods, reverse=True)
