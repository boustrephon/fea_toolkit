"""Melo/Pohoryles C-noSLT joint-shear benchmark for the bidirectional ``Joint3D``.

Validates the Altoontash–Deierlein ``Joint3D`` element against the
**C-noSLT** full-scale interior joint specimen (Pohoryles et al. 2021,
*Eng. Struct.* 234:111991; Melo et al. 2021, *MethodsX* 8:101409), which fails
in joint shear at a measured peak lateral force ``Fmax = 45.2 kN``.

Two comparison levels, mirroring the benchmark module's split:

1. **Element mechanics** — seed the springs with the *experimental* peak
   shear-equivalent moment (``τ_jh,exp · V_joint`` derived from 45.2 kN via the
   reported MethodsX equilibrium) and assert the recovered spring moment
   plateaus there (the seed→recover property already proven in the KLS
   benchmark) *and* the base shear recovers ``M_joint/(H_col − h_b)`` exactly —
   ``1.275×`` the experimental ``Fmax`` (the element's ``τ·V_joint`` lever vs
   the MethodsX lever).

2. **Strength model** — the Kim–LaFave–Song simplified peak (2.97 MPa)
   under-predicts the experimental joint shear stress (3.63 MPa), because
   C-noSLT's ``BI ≈ 0.089`` sits below the KLS calibration range and it has no
   joint transverse reinforcement.

Gated on ``_joint3d_binding_works()`` (the OpenSeesPy 3.8.0
``element("Joint3D", …)`` no-damage binding is broken on a stock wheel; a local
rebuild with the ``== 12 → == 0`` fix constructs it).  On a stock wheel the two
build tests *xfail* so CI stays green; the strength tests always run.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.melo_joint import (
    BEAM_DEPTH,
    BEAM_HALF_SPAN,
    COL_DEPTH,
    COLUMN_HALF_HEIGHT,
    FMAX_EXP_KN,
    JOINT_VOLUME,
    beam_reinforcement_index,
    build_joint,
    experimental_joint_shear_stress_pa,
    experimental_peak_moment,
    kls_tau_max_pa,
    pushover,
)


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


# ═══════════════════════════════════════════════════════════════
# Strength inputs (OpenSees-free — always run)
# ═══════════════════════════════════════════════════════════════


def test_beam_reinforcement_index_matches_nsel_definition():
    """BI = ρ_b·f_yb/f′c with ρ_b = total bar area / gross beam section."""
    # 7 Ø12 bars, 300 × 450 mm beam, fy=450 MPa, f′c=29.6 MPa.
    assert beam_reinforcement_index() == pytest.approx(0.0892, rel=1e-3)
    # ρ_b itself is total area (791.7 mm²) / (300 × 450 mm²).
    assert beam_reinforcement_index(fy_pa=1.0, fc_pa=1.0) == pytest.approx(0.00586, rel=1e-3)


def test_kls_tau_max_is_2_97_mpa():
    assert kls_tau_max_pa() == pytest.approx(2.97e6, rel=0.01)


def test_experimental_joint_shear_stress_from_fmax():
    """The MethodsX equilibrium turns Fmax = 45.2 kN into τ_jh ≈ 3.63 MPa."""
    assert experimental_joint_shear_stress_pa() == pytest.approx(3.63e6, rel=0.01)


def test_kls_underpredicts_experiment():
    """C-noSLT is below the KLS calibration range and unconfined → under-predict."""
    assert kls_tau_max_pa() < experimental_joint_shear_stress_pa()


def test_experimental_peak_moment_is_tau_times_volume():
    tau = experimental_joint_shear_stress_pa()
    assert experimental_peak_moment() == pytest.approx(tau * JOINT_VOLUME, rel=1e-9)


# ═══════════════════════════════════════════════════════════════
# Joint3D build tests (xfail on a stock wheel)
# ═══════════════════════════════════════════════════════════════


@joint3d_build
def test_joint3d_recovers_experimental_peak_moment():
    """Seeding τ_jh,exp·V_joint recovers that spring moment (element mechanics)."""
    m_exp = experimental_peak_moment()
    build_joint(ops, m_exp)
    moments, _, _ = pushover(ops)
    # push +X drives the x′z′-plane spring (index 1); it plateaus at m_peak.
    assert moments[1] == pytest.approx(m_exp, rel=0.02)


@joint3d_build
def test_joint3d_base_shear_recovers_moment_over_clear_height():
    """Seeding τ_jh,exp·V_joint recovers M/(H_col − h_b) — 1.275× the experimental Fmax.

    The base-shear convention is validated: the beam-tip roller couple recovers
    the applied lateral load exactly, and the cruciform's lateral capacity is
    ``V = M_joint / (H_col − h_b)`` (the clear column height, 2.55 m).  Seeding
    the experimental shear-equivalent moment ``τ_jh,exp·V_joint = 146.9 kN·m``
    therefore recovers 57.6 kN, which is 1.275× the measured ``Fmax = 45.2 kN``.
    The factor is the element's ``τ·V_joint`` lever (``h_b``) against the
    MethodsX effective lever (``2·L_b − h_c − h_b`` = 3.25 m) — the ``Joint3D``
    element over-predicts the lateral strength of this cruciform by 27.5 %.
    """
    m_exp = experimental_peak_moment()
    build_joint(ops, m_exp)
    _, _, base_shear = pushover(ops)
    clear_height = 2.0 * COLUMN_HALF_HEIGHT - BEAM_DEPTH  # 2.55 m
    methodsx_lever = 2.0 * BEAM_HALF_SPAN - COL_DEPTH - BEAM_DEPTH  # 3.25 m
    assert abs(base_shear) == pytest.approx(m_exp / clear_height, rel=0.01)
    assert abs(base_shear) / 1000.0 == pytest.approx(
        FMAX_EXP_KN * methodsx_lever / clear_height, rel=0.01
    )


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling — OpenSees-free)
# ═══════════════════════════════════════════════════════════════


def _manifest_kls_moment() -> float:
    """The committed manifest's KLS ``seed_moment_nm`` (the ``joint3d`` peak)."""
    import json

    from fea_toolkit.benchmarks.melo_joint import manifest_path

    return float(json.loads(manifest_path().read_text())["models"]["kls"]["seed_moment_nm"])


def test_build_model_meshes_to_joint3d_spec():
    """The production builder meshes to a six-face ``joint3d`` joint at the centre."""
    from fea_toolkit.benchmarks.melo_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    spec = mm.rc_joints.get("joint")
    assert spec is not None
    assert spec.tier == "joint3d"
    # Six faces: two ±X beams, two ±Z columns, two empty ±Y faces.
    assert spec.left_beam_node and spec.right_beam_node
    assert spec.bottom_column_node and spec.top_column_node
    assert spec.neg_y_face_node and spec.pos_y_face_node


def test_build_model_joint3d_peak_moment_matches_manifest():
    """The KLS peak seeding each spring matches the committed manifest."""
    from fea_toolkit.benchmarks.melo_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    spec = mm.rc_joints["joint"]
    assert spec.joint3d_peak_moment == pytest.approx(_manifest_kls_moment(), rel=1e-6)


def test_benchmark_recipe_opens_the_melo_joint():
    """``benchmark_recipe('melo_joint')`` presets build_model + mesh + cyclic_push.

    Only ``build_model`` is pre-run (the "pre-filled" recipe); the mesh and the
    cyclic analysis are present but left for the user to edit and run.
    """
    from examples.sample_model import make_sample_model
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import run_recipe

    recipe = benchmark_recipe("melo_joint")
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
    """The production cruciform is non-singular: modal analysis converges.

    The builder derives the members' elastic section properties (A, I33, I22,
    J) from the rectangle, so the stiffness matrix is not singular — a
    prerequisite for the GUI's modal / pushover review paths.
    """
    from fea_toolkit.analysis.modal import run_modal_analysis
    from fea_toolkit.benchmarks.melo_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    modal = run_modal_analysis(mm, n_modes=4)
    periods = modal.data["modal"]["periods"]
    assert len(periods) >= 1
    assert all(t > 0.0 for t in periods)


@joint3d_build
def test_full_recipe_runs_modal_and_pushover():
    """``build_model → mesh → modal → pushover`` runs end-to-end on the joint.

    The GUI review path for the joint benchmark: after the geometry recipe, a
    modal step and an RC pushover step complete, producing the deformed-shape /
    summary / ADRS results the viewer renders.
    """
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import Step, run_recipe

    recipe = benchmark_recipe("melo_joint")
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
                "max_disp_val": 0.03,
                "num_steps": 12,
            },
        )
    )
    run = run_recipe(recipe, None)
    kinds = [result.kind for result in run.results]
    assert kinds == ["model", "geometry", "modal", "pushover"]
    assert run.failures == []
