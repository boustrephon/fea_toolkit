"""DesignSafe G+4 bare-frame transcription — build + modal + NLTHA validation.

Requires the DesignSafe dataset (Bhat & Singh 2024) at the path below, which
is *not* committed to the repository; the tests skip when it is absent (see
``docs/designsafe_rc_frame_benchmark.md``).
"""

import os
from pathlib import Path

import numpy as np
import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.designsafe_rc_frame import (
    build_bare_frame,
    build_frame,
    modal_periods,
    run_matrix,
    run_nltha,
    run_pushover,
)

#: The DesignSafe download folder's basename (a macOS duplicate download may add
#: a `` (99)``-style suffix, so it is globbed rather than named exactly).
_DS_NAME = "Simulation--fly-ash-brick-and-aac-block-masonry-infilled-rc-frame-buildings-opensees-models-and-responses*"


def _dataset_root() -> Path:
    """Resolve the DesignSafe dataset root (``Model--opensees-model-data``).

    Priority: the ``DESIGNSAFE_DS_ROOT`` environment variable (pointing at the
    download folder, i.e. the ``Simulation--fly-ash-…`` top level), then a glob
    under ``~/Downloads``, ``~/data`` and the checkout's ``local/`` directory,
    then a conventional ``~/Downloads`` fallback.
    """
    env = os.environ.get("DESIGNSAFE_DS_ROOT")
    if env:
        return Path(env) / "data/Model--opensees-model-data"
    repo = Path(__file__).resolve().parents[2]  # the fea_toolkit/ checkout
    for base in (Path.home() / "Downloads", Path.home() / "data", repo / "local"):
        for p in sorted(base.glob(_DS_NAME)):
            root = p / "data/Model--opensees-model-data"
            if root.exists():
                return root
    return (
        Path.home()
        / "Downloads/Simulation--fly-ash-brick-and-aac-block-masonry-infilled-rc-frame-buildings-opensees-models-and-responses/data/Model--opensees-model-data"
    )


_DS_ROOT = _dataset_root()

TCL_DIR = _DS_ROOT / "data/G+4 Bare Frame"
AAC_DIR = _DS_ROOT / "data/G+4 Infilled Frame/AAC Block Infill/Full"
GM_DIR = _DS_ROOT / "Input--ground-motions/data/Ground Motions at MCE/G+4 Bare Frame/2475"
AAC_GM_DIR = (
    _DS_ROOT / "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Full/2475"
)
AAC_RESP_DIR = (
    _DS_ROOT
    / "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G + 4 Infilled Frame/AAC Block/Fully Infilled/2475"
)
AAC_PILOTIS_DIR = _DS_ROOT / "data/G+4 Infilled Frame/AAC Block Infill/Pilotis"
FLYASH_PILOTIS_DIR = _DS_ROOT / "data/G+4 Infilled Frame/Fly Ash Brick Infill/Pilotis"
RESP_DIR = (
    _DS_ROOT
    / "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G +4 Bare Frame/2475"
)

_HAS_DATASET = (TCL_DIR / "main.tcl").exists() and (GM_DIR / "histories/1.txt").exists()

pytestmark = pytest.mark.skipif(not _HAS_DATASET, reason="DesignSafe dataset not present")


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


class TestInfilledFrameTranscription:
    def test_build_aac_strut_counts(self):
        # The AAC-infilled model = the bare frame + 380 masonry diagonal struts
        # (truss, unit area) driven by 12 Pinching4 materials.  The RC frame
        # itself is unchanged; only the struts are added.
        import warnings

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            bare = build_frame(TCL_DIR)
            aac = build_frame(AAC_DIR)
        assert aac["truss"] == 380
        assert aac["elastic_beam"] == bare["elastic_beam"] == 190
        assert aac["force_beam"] == bare["force_beam"] == 120
        # The 12 Pinching4 diagonal-strut materials (one per strut aspect group).
        assert (AAC_DIR / "materials.tcl").read_text().count("uniaxialMaterial Pinching4") == 12
        # The strut transcription must not skip any Tcl command.
        unhandled = [w for w in caught if "unhandled" in str(w.message)]
        assert not unhandled, unhandled

    def test_build_pilotis_strut_counts(self):
        # The Pilotis (open-ground) models drop the ground-floor struts: 304
        # truss elements driven by 6 Pinching4 materials (vs 380/12 for Full).
        # This is also the first test to build a fly-ash model, so it exercises
        # the fly-ash Pinching4 replay.
        import warnings

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            aac = build_frame(AAC_PILOTIS_DIR)
            flyash = build_frame(FLYASH_PILOTIS_DIR)
        assert aac["truss"] == flyash["truss"] == 304
        assert aac["elastic_beam"] == flyash["elastic_beam"] == 190
        assert (AAC_PILOTIS_DIR / "materials.tcl").read_text().count(
            "uniaxialMaterial Pinching4"
        ) == 6
        assert (FLYASH_PILOTIS_DIR / "materials.tcl").read_text().count(
            "uniaxialMaterial Pinching4"
        ) == 6
        unhandled = [w for w in caught if "unhandled" in str(w.message)]
        assert not unhandled, unhandled


class TestBareFrameNLTHA:
    @pytest.mark.slow
    def test_disp_x_matches_committed_pair0(self):
        # Run a short slice of pair 0 and compare the DISPX history against the
        # committed response (which is rounded to 3 decimals, hence the 5e-3 mm
        # floor on the absolute error).
        result = run_nltha(TCL_DIR, GM_DIR, 0, n_steps=200)
        assert result["ok"] == 0
        ref = np.loadtxt(RESP_DIR / "DISPX_0.txt")[:200]
        mine = np.loadtxt(result["dispx_file"])
        assert mine.shape == ref.shape
        # Compare the time column separately, then the five displacement
        # columns (nodes 1..5, including the roof master node).
        assert np.allclose(mine[:, 0], ref[:, 0]), "DISPX time column mismatch"
        for i in range(1, 6):
            rel = np.abs(mine[:, i] - ref[:, i]).max() / max(np.abs(ref[:, i]).max(), 1e-12)
            assert rel < 0.02, f"node {i} DISPX relative error {rel:.3%}"
        # Interstory drift (computed in post-processing) against DriftX_0.
        ref_drift = np.loadtxt(RESP_DIR / "DriftX_0.txt")[:200]
        for i in range(5):
            rel = abs(result["peak_drift_x"][i] - abs(ref_drift[:, i]).max()) / max(
                abs(ref_drift[:, i]).max(), 1e-12
            )
            assert rel < 0.02, f"level {i + 1} DriftX relative error {rel:.3%}"


class TestInfilledFrameNLTHA:
    @pytest.mark.slow
    def test_aac_full_pair1_matches_committed(self):
        # The AAC-infilled frame: pair 0's component file is absent from the
        # Full GM folder, so pair 1 (both components present) is the smoke pair.
        result = run_nltha(AAC_DIR, AAC_GM_DIR, 1, n_steps=200)
        assert result["ok"] == 0
        ref = np.loadtxt(AAC_RESP_DIR / "DISPX_1.txt")[:200]
        mine = np.loadtxt(result["dispx_file"])
        assert mine.shape == ref.shape
        # Compare the time column separately, then the five displacement
        # columns (nodes 1..5, including the roof master node).
        assert np.allclose(mine[:, 0], ref[:, 0]), "DISPX time column mismatch"
        for i in range(1, 6):
            rel = np.abs(mine[:, i] - ref[:, i]).max() / max(np.abs(ref[:, i]).max(), 1e-12)
            assert rel < 0.02, f"node {i} DISPX relative error {rel:.3%}"
        ref_drift = np.loadtxt(AAC_RESP_DIR / "DriftX_1.txt")[:200]
        for i in range(5):
            rel = abs(result["peak_drift_x"][i] - abs(ref_drift[:, i]).max()) / max(
                abs(ref_drift[:, i]).max(), 1e-12
            )
            assert rel < 0.02, f"level {i + 1} DriftX relative error {rel:.3%}"


class TestBareFramePushover:
    @pytest.mark.slow
    def test_pushover_peak_base_shear(self):
        # Load-controlled push (inverted-triangular); the peak (pre-softening)
        # base-shear capacity should sit in the expected band for a flexible
        # 5-storey bare RC frame (~10–30 % of the 19 350 kN weight).
        result = run_pushover(TCL_DIR, n_steps=150, max_base_shear=6.0e6)
        assert len(result["drift"]) > 10
        peak = max(result["base_shear"])
        assert 2.0e6 < peak < 6.0e6, f"peak base shear {peak / 1e3:.0f} kN"
        assert result["drift"][-1] > 0.0


class TestBareFrameMatrix:
    @pytest.mark.slow
    def test_matrix_runner_smoke(self):
        # One pair, short slice — validates the parallel runner + the peak
        # comparison plumbing without the full ~18-min record.
        summary = run_matrix(TCL_DIR, GM_DIR, RESP_DIR, n_procs=1, pairs=[0], n_steps=100)
        assert summary["n_pairs"] == 1
        assert summary["n_converged"] == 1
        assert summary["overall_max_rel_err"]["disp_x_max_rel_err"] < 0.05
