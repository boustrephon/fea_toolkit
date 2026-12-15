"""Kim–LaFave–Song strength benchmark for the bidirectional ``Joint3D`` element.

Validates the Altoontash–Deierlein ``Joint3D`` element against the published
Kim–LaFave–Song (KLS) peak joint shear strength (``capacity/kim_lafave_song.py``).
The element's three rotational springs are seeded with the KLS peak
shear-equivalent moment (``τ_max · V_joint``); the test pushes an isolated 3D
interior-joint sub-assemblage in the two orthogonal lateral directions and
asserts each dominant spring reaches that peak — i.e. the element correctly
transmits the KLS strength, and the recovered peak shear stress equals the
formula's ``τ_max``.

Gated on ``_joint3d_binding_works()`` (the OpenSeesPy 3.8.0 ``element("Joint3D",
…)`` no-damage binding is broken on a stock wheel; a local rebuild with the
``== 12 → == 0`` fix constructs it).  On a stock wheel the two build tests
*xfail* so CI stays green.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.kim_lafave_song_joint import (
    JOINT_VOLUME,
    build_joint,
    kls_peak_moment,
    pushover,
)
from fea_toolkit.capacity.kim_lafave_song import joint_shear_stress_pa


def _joint3d_binding_works() -> bool:
    """Return True if the wheel constructs the ``Joint3D`` no-damage form.

    Mirrors ``tests/test_joint3d_bidirectional.py`` — probed once at import so
    the build tests *xfail* on the broken stock wheel while passing on a
    rebuilt one, without a hard skip that would hide the upstream bug.
    """
    try:
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i, (x, y, z) in enumerate(
            [
                (-1.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (0.0, -1.0, 0.0),
                (0.0, 1.0, 0.0),
                (0.0, 0.0, -1.0),
                (0.0, 0.0, 1.0),
            ]
        ):
            ops.node(i + 1, x, y, z)
        for tag in (20, 21, 22):
            ops.uniaxialMaterial("Elastic", tag, 1.0e9)
        ops.element("Joint3D", 100, 1, 2, 3, 4, 5, 6, 1000, 20, 21, 22, 0)
        return True
    except Exception:
        return False
    finally:
        ops.wipe()


_JOINT3D_BINDING_REASON = (
    "OpenSeesPy element('Joint3D') no-damage form is broken (routes to the "
    "unimplemented -damage branch); fixed by a local rebuild, upstream "
    "OpenSees/OpenSees PR #1882 pending"
)

joint3d_build = pytest.mark.xfail(
    not _joint3d_binding_works(), reason=_JOINT3D_BINDING_REASON, strict=True
)


@pytest.fixture(autouse=True)
def _wipe():
    ops.wipe()
    yield
    ops.wipe()


@joint3d_build
def test_joint3d_reaches_kls_peak_in_x():
    m_peak = kls_peak_moment()
    build_joint(ops, m_peak)
    moments, _ = pushover(ops, direction=1)
    # push +X drives the x'z'-plane spring (index 1); it should plateau at m_peak.
    assert moments[1] == pytest.approx(m_peak, rel=0.02)


@joint3d_build
def test_joint3d_reaches_kls_peak_in_y():
    m_peak = kls_peak_moment()
    build_joint(ops, m_peak)
    moments, _ = pushover(ops, direction=2)
    # push +Y drives the y'z'-plane spring (index 0); it should plateau at m_peak.
    assert moments[0] == pytest.approx(m_peak, rel=0.02)


def test_peak_shear_stress_matches_kls_formula():
    """The recovered peak shear stress (m_peak / V_joint) equals the KLS τ_max."""
    tau = joint_shear_stress_pa(30.0e6, 0.15)
    m_peak = kls_peak_moment()
    recovered = m_peak / JOINT_VOLUME
    assert recovered == pytest.approx(tau, rel=1e-9)


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling — OpenSees-free)
# ═══════════════════════════════════════════════════════════════


def test_build_model_meshes_to_six_face_joint3d_spec():
    """The production builder meshes to a six-face ``joint3d`` joint with the ±Y members re-pointed."""
    from fea_toolkit.benchmarks.kim_lafave_song_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    spec = mm.rc_joints.get("joint")
    assert spec is not None
    assert spec.tier == "joint3d"
    assert spec.left_beam_node and spec.right_beam_node
    assert spec.bottom_column_node and spec.top_column_node
    assert spec.neg_y_face_node and spec.pos_y_face_node
    # The transverse beams frame into the ±Y faces.
    assert mm.frame_elements["t1"].node_j == spec.neg_y_face_node
    assert mm.frame_elements["t2"].node_i == spec.pos_y_face_node


def test_benchmark_recipe_opens_the_kls_joint():
    """``benchmark_recipe('kim_lafave_song_joint')`` presets build_model + mesh + cyclic_push.

    Only ``build_model`` is pre-run (the "pre-filled" recipe); the mesh and the
    cyclic analysis are present but left for the user to edit and run.
    """
    from examples.sample_model import make_sample_model
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import run_recipe

    recipe = benchmark_recipe("kim_lafave_song_joint")
    assert [step.verb for step in recipe.steps] == ["build_model", "mesh", "cyclic_push"]
    assert [step.enabled for step in recipe.steps] == [True, False, False]

    run = run_recipe(recipe, make_sample_model())
    assert run.results[0].kind == "model"  # only build_model pre-ran

    # Enabling the mesh step (as ticking + running does) yields the joint.
    recipe.set_enabled(1, True)
    run = run_recipe(recipe, make_sample_model())
    assert run.document.model.rc_joints["joint"].tier == "joint3d"


@joint3d_build
def test_build_model_runs_modal_analysis():
    """The six-face 3D production model is non-singular: modal analysis converges."""
    from fea_toolkit.analysis.modal import run_modal_analysis
    from fea_toolkit.benchmarks.kim_lafave_song_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    modal = run_modal_analysis(mm, n_modes=4)
    periods = modal.data["modal"]["periods"]
    assert len(periods) >= 1
    assert all(t > 0.0 for t in periods)
