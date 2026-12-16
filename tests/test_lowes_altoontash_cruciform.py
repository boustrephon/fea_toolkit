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
    run_cyclic_3d,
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


def test_cyclic_3d_native_converges_and_peaks_near_published():
    """The native ``BeamColumnJoint3d`` element runs reversed-cyclic in 3D.

    The production-domain (``ndm=3``/``ndf=6``) spelling of the benchmark's
    cyclic protocol converges and lands near the published 80.3 kN — the 3D
    element is validated cyclically, not only monotonically.
    """
    ops.wipe()
    try:
        drifts, _, peak = run_cyclic_3d(ops, "native", peaks=(30.0,), dstep=0.1)
    finally:
        ops.wipe()
    assert len(drifts) > 100  # a full push-pull cycle was driven
    assert 65.0 < peak < 92.0


def test_cyclic_3d_native_matches_2d():
    """``BeamColumnJoint3d`` reproduces ``BeamColumnJoint2d`` cyclically in 3D.

    The native ``beamColumnJoint`` element dispatches to ``BeamColumnJoint2d`` in
    a 2D domain and ``BeamColumnJoint3d`` in a 3D domain; under reversed-cyclic
    loading of the same planar cruciform the two produce the same peak within
    1%, so validating the 2D element *does* transfer to the 3D production domain.
    """
    ops.wipe()
    try:
        _, _, peak_2d = run_cyclic(ops, "native", peaks=(30.0,), dstep=0.1)
        ops.wipe()
        _, _, peak_3d = run_cyclic_3d(ops, "native", peaks=(30.0,), dstep=0.1)
    finally:
        ops.wipe()
    assert peak_3d == pytest.approx(peak_2d, rel=0.01)
    assert 65.0 < peak_3d < 92.0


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


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling — OpenSees-free)
# ═══════════════════════════════════════════════════════════════


def test_build_model_meshes_to_lowes_altoontash_spec():
    """The production builder meshes to a Level 3 ``lowes_altoontash`` joint."""
    from fea_toolkit.benchmarks.lowes_altoontash_cruciform import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    shear_panel = {
        "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
        "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
    }
    mm = preprocess_model(
        build_model(), {"split_elements": False, "joint_shear_panel": shear_panel}
    )
    spec = mm.rc_joints.get("2")
    assert spec is not None
    assert spec.tier == "lowes_altoontash"
    assert spec.width == pytest.approx(406.0)
    assert spec.height == pytest.approx(457.0)
    assert spec.depth == pytest.approx(305.0)


def test_benchmark_recipe_opens_the_pr1_joint():
    """``benchmark_recipe('lowes_altoontash_joint')`` presets build_model + mesh + cyclic_push.

    Only ``build_model`` is pre-run (the "pre-filled" recipe); the mesh and the
    cyclic analysis are present but left for the user to edit and run.
    """
    from examples.sample_model import make_sample_model
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import run_recipe

    recipe = benchmark_recipe("lowes_altoontash_joint")
    assert [step.verb for step in recipe.steps] == ["build_model", "mesh", "cyclic_push"]
    assert [step.enabled for step in recipe.steps] == [True, False, False]

    run = run_recipe(recipe, make_sample_model())
    assert run.results[0].kind == "model"  # only build_model pre-ran

    # Enabling the mesh step (as ticking + running does) yields the joint.
    recipe.set_enabled(1, True)
    run = run_recipe(recipe, make_sample_model())
    assert run.document.model.rc_joints["2"].tier == "lowes_altoontash"


def test_build_model_runs_modal_analysis():
    """The production cruciform is non-singular: modal analysis converges.

    The builder carries the ``joint_shear_panel`` envelope on the frozen joint
    spec, so the native ``beamColumnJoint`` element is emitted and the model
    has no mechanism — a prerequisite for the GUI's modal / pushover review.
    """
    from fea_toolkit.analysis.modal import run_modal_analysis
    from fea_toolkit.benchmarks.lowes_altoontash_cruciform import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    shear_panel = {
        "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
        "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
    }
    mm = preprocess_model(
        build_model(), {"split_elements": False, "joint_shear_panel": shear_panel}
    )
    modal = run_modal_analysis(mm, n_modes=4)
    periods = modal.data["modal"]["periods"]
    assert len(periods) >= 1
    assert all(t > 0.0 for t in periods)


def test_full_recipe_runs_modal_and_pushover():
    """``build_model → mesh → modal → pushover`` runs end-to-end on the PR1 joint.

    The envelope the catalogue bakes into the ``mesh`` step flows onto the
    frozen spec, so the native ``beamColumnJoint`` element is emitted by the
    analysis steps without the builder config being re-supplied.
    """
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import Step, run_recipe

    recipe = benchmark_recipe("lowes_altoontash_joint")
    # The benchmark opens pre-filled (mesh + cyclic_push unticked); enable the
    # mesh so the appended modal/pushover steps have a prepared topology.
    recipe.set_enabled(1, True)
    recipe.steps.append(Step("modal", params={"n_modes": 4}))
    recipe.steps.append(
        Step(
            "pushover",
            params={
                "material_type": "rc",
                "directions": "+X",
                "max_disp_val": 30.0,
                "num_steps": 12,
            },
        )
    )
    run = run_recipe(recipe, None)
    kinds = [result.kind for result in run.results]
    assert kinds == ["model", "geometry", "modal", "pushover"]
    assert run.failures == []
