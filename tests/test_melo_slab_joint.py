"""Melo/Pohoryles C1 / C-EC8 six-face ``Joint3D`` (slab + transverse beams).

The follow-on to ``test_melo_joint.py``: exercises the two ±Y (transverse-beam)
faces that C-noSLT leaves empty, with the slab modelled as a T-beam effective
flange on the ±X beams.  This first increment is a build-and-run smoke test of
the six-face topology — the member-flexure ``Fmax`` comparison (C1 = 63.1 kN,
C-EC8 = 123.9 kN) is the next increment.

Gated on ``_joint3d_binding_works()`` (the OpenSeesPy 3.8.0
``element("Joint3D", …)`` no-damage binding is broken on a stock wheel; a local
rebuild with the ``== 12 → == 0`` fix constructs it).  On a stock wheel the
build test *xfails* so CI stays green; the section-helper tests always run.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.melo_slab_joint import (
    SPECIMENS,
    beam_fmax_kn,
    build_joint,
    build_nonlinear_joint,
    column_fmax_kn,
    cyclic,
    pushover,
    section_fmax_kn,
    t_section_props,
)


def _joint3d_binding_works() -> bool:
    """Return True if the wheel constructs the ``Joint3D`` no-damage form."""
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
# Section helper (OpenSees-free — always run)
# ═══════════════════════════════════════════════════════════════


def test_t_section_full_flange_area_and_strong_axis():
    """The full-width flange (1.95 m) adds ~0.2925 m² and dominates the strong axis."""
    area, iz, iy = t_section_props(1.95)
    assert area == pytest.approx(0.4275, rel=1e-6)  # 0.135 web + 0.2925 flange
    # Strong axis (Iy) exceeds the bare 450×300 rectangle (2.278e-3 m⁴).
    assert iy > 2.278e-3
    # Weak axis (Iz) exceeds the bare rectangle (1.0125e-3 m⁴).
    assert iz > 1.0125e-3


def test_t_section_web_width_collapses_to_rectangle():
    """b_eff = beam width (0.30 m) reduces to a 0.30 × 0.60 rectangle."""
    area, iz, iy = t_section_props(0.30)
    assert area == pytest.approx(0.18, rel=1e-6)
    assert iy == pytest.approx(0.30 * 0.60**3 / 12.0, rel=1e-6)  # 0.0054
    assert iz == pytest.approx(0.60 * 0.30**3 / 12.0, rel=1e-6)  # 0.00135


def test_specimens_have_expected_targets():
    """The two follow-on targets are recorded (Tables 1–2 + results)."""
    assert SPECIMENS["c1"]["fmax_kn"] == pytest.approx(63.1)
    assert SPECIMENS["c_ec8"]["fmax_kn"] == pytest.approx(123.9)
    assert SPECIMENS["c1"]["fc_mpa"] == pytest.approx(23.4)
    assert SPECIMENS["c_ec8"]["fc_mpa"] == pytest.approx(32.7)


# ═══════════════════════════════════════════════════════════════
# Section-level moment-capacity check (OpenSees-free — always run)
# ═══════════════════════════════════════════════════════════════


def test_section_fmax_reproduces_experiment_within_15pct():
    """The member-flexure section sweep reproduces Fmax to ~15 % for both.

    C1 (column hinging) comes in ~12 % high (the axial-load P-M enhancement is
    approximate); C-EC8 (beam hinging) comes in ~12 % low (the slab
    reinforcement is not tabulated in Table 1, so the beam capacity is a lower
    bound).
    """
    assert section_fmax_kn(SPECIMENS["c1"]) == pytest.approx(63.1, rel=0.15)
    assert section_fmax_kn(SPECIMENS["c_ec8"]) == pytest.approx(123.9, rel=0.15)


def test_c1_is_column_governed():
    """C1 fails by column hinging — the column, not the beam, is the weaker member."""
    assert column_fmax_kn(SPECIMENS["c1"]) < beam_fmax_kn(SPECIMENS["c1"])


def test_cec8_is_beam_governed():
    """C-EC8 is capacity-designed (strong-column/weak-beam) — the beam is much weaker."""
    assert beam_fmax_kn(SPECIMENS["c_ec8"]) < 0.6 * column_fmax_kn(SPECIMENS["c_ec8"])


def test_section_fmax_dispatches_to_governing_member():
    """The dispatch picks the governing member for each specimen."""
    assert section_fmax_kn(SPECIMENS["c1"]) == pytest.approx(column_fmax_kn(SPECIMENS["c1"]))
    assert section_fmax_kn(SPECIMENS["c_ec8"]) == pytest.approx(beam_fmax_kn(SPECIMENS["c_ec8"]))


# ═══════════════════════════════════════════════════════════════
# Build-and-run smoke test (xfail on a stock wheel)
# ═══════════════════════════════════════════════════════════════


@joint3d_build
def test_six_face_joint3d_builds_and_pushes():
    """The six-face Joint3D (T-beams ±X, transverse beams ±Y) builds and runs.

    Seeding a peak moment and pushing +X recovers that spring moment (the
    seed→recover property, now with all six faces active), confirming the
    transverse-beam faces transmit their members' forces without breaking the
    build or the pushover.
    """
    m_peak = 146900.0  # reuse the C-noSLT experimental peak moment as a seed
    build_joint(ops, m_peak)
    moments, disp, base_shear = pushover(ops)
    # push +X drives the x′z′-plane spring (index 1); it plateaus at m_peak.
    assert moments[1] == pytest.approx(m_peak, rel=0.02)
    assert disp > 0.0
    assert abs(base_shear) > 0.0


@joint3d_build
def test_six_face_joint3d_cyclic_hysteresis():
    """The six-face Joint3D runs a cyclic (reversing) push without unloading.

    The column top is prescribed a displacement ladder through an ``sp`` +
    ``Path`` series; the imposed displacement traces the ladder exactly (the
    regression gate for the SP + Path mechanism) and the base shear (beam-tip
    couple) reverses sign across the zero crossing — the hysteresis loop.
    """
    m_peak = 146900.0
    disp, shear = cyclic(ops, m_peak, curve=((0.005, 10), (-0.005, 20), (0.010, 20)))
    assert len(disp) == 50
    # Imposed displacement traces the requested peaks — no unload.
    assert disp[-1] == pytest.approx(0.010, abs=1e-6)
    assert min(disp) == pytest.approx(-0.005, abs=1e-6)
    assert max(disp) == pytest.approx(0.010, abs=1e-6)
    # Base shear reverses sign across the reversal (hysteresis).
    assert max(shear) > 0.0
    assert min(shear) < 0.0


@joint3d_build
def test_nonlinear_six_face_builds():
    """The nonlinear fibre-section six-face model constructs end-to-end.

    The member-flexure pushover does not converge yet (the ``Joint3D`` rigid
    links + fibre-section members make the lateral tangent near-singular —
    §3.13), so this asserts only the build: all six members, the fibre
    sections and the ``Joint3D`` element are created without error.
    """
    assert build_nonlinear_joint(ops, SPECIMENS["c1"]) == 100
    ops.wipe()
    assert build_nonlinear_joint(ops, SPECIMENS["c_ec8"]) == 100


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling — OpenSees-free)
# ═══════════════════════════════════════════════════════════════


def test_build_model_meshes_to_six_face_joint3d_spec():
    """The production builder meshes to a six-face ``joint3d`` joint with the ±Y members re-pointed."""
    from fea_toolkit.benchmarks.melo_slab_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    spec = mm.rc_joints.get("joint")
    assert spec is not None
    assert spec.tier == "joint3d"
    # All six faces present; the ±Y faces carry the transverse beams.
    assert spec.left_beam_node and spec.right_beam_node
    assert spec.bottom_column_node and spec.top_column_node
    assert spec.neg_y_face_node and spec.pos_y_face_node
    assert mm.frame_elements["t1"].node_j == spec.neg_y_face_node
    assert mm.frame_elements["t2"].node_i == spec.pos_y_face_node


def test_benchmark_recipe_opens_the_melo_slab_joint():
    """``benchmark_recipe('melo_slab_joint')`` presets build_model + mesh + cyclic_push.

    Only ``build_model`` is pre-run (the "pre-filled" recipe): the mesh and the
    cyclic analysis are present — with the control node, material and ladder
    filled in — but left for the user to edit and run.
    """
    from examples.sample_model import make_sample_model
    from fea_toolkit.benchmarks.catalogue import benchmark_recipe
    from fea_toolkit.workflow import run_recipe

    recipe = benchmark_recipe("melo_slab_joint")
    assert [step.verb for step in recipe.steps] == ["build_model", "mesh", "cyclic_push"]
    assert [step.enabled for step in recipe.steps] == [True, False, False]
    assert recipe.steps[2].params["control_node_id"] == "ctop"
    assert recipe.steps[2].params["material_type"] == "rc"
    assert recipe.steps[2].params["curve"] == [[0.01, 4], [-0.01, 8]]

    run = run_recipe(recipe, make_sample_model())
    assert run.results[0].kind == "model"  # only build_model pre-ran

    # Enabling the mesh step (as ticking + running does) yields the joint.
    recipe.set_enabled(1, True)
    run = run_recipe(recipe, make_sample_model())
    assert run.document.model.rc_joints["joint"].tier == "joint3d"


@joint3d_build
def test_build_model_runs_modal_analysis():
    """The six-face production model is non-singular: modal analysis converges."""
    from fea_toolkit.analysis.modal import run_modal_analysis
    from fea_toolkit.benchmarks.melo_slab_joint import build_model
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mm = preprocess_model(build_model(), {"split_elements": False})
    modal = run_modal_analysis(mm, n_modes=4)
    periods = modal.data["modal"]["periods"]
    assert len(periods) >= 1
    assert all(t > 0.0 for t in periods)
