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
