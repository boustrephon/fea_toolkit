"""Rayleigh period hand-check — the quotient, its validation, and the helper."""

import math

import pytest

from fea_toolkit.analysis.rayleigh import (
    RayleighResult,
    joint_load_force_vector,
    mass_proportional_load,
    rayleigh_period,
)
from fea_toolkit.model.sap_data import JointLoad


def test_single_dof_gives_exact_period():
    # m = 1, applied force F = 1 produces displacement delta = 1 (so k = 1).
    result = rayleigh_period(
        {"n": 1.0},
        {"n": (1.0, 0.0, 0.0)},
        {"n": (1.0, 0.0, 0.0)},
    )
    assert isinstance(result, RayleighResult)
    assert result.omega == pytest.approx(1.0)
    assert result.period == pytest.approx(2.0 * math.pi)
    assert result.frequency == pytest.approx(1.0 / (2.0 * math.pi))
    assert result.generalized_stiffness == pytest.approx(1.0)
    assert result.generalized_mass == pytest.approx(1.0)


def test_two_dof_is_exact_for_the_first_mode_shape():
    # 2-DOF shear building, masses m = 1 each, story stiffness 1 each.
    # K = [[2,-1],[-1,1]]; first mode phi = [1, phi] with phi = (1+sqrt5)/2,
    # and omega_1^2 = (3 - sqrt5)/2.  Feeding F = K phi must return it exactly.
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    f_a = 2.0 - phi
    f_b = phi - 1.0
    result = rayleigh_period(
        {"a": 1.0, "b": 1.0},
        {"a": (1.0, 0.0, 0.0), "b": (phi, 0.0, 0.0)},
        {"a": (f_a, 0.0, 0.0), "b": (f_b, 0.0, 0.0)},
    )
    exact_omega_sq = (3.0 - math.sqrt(5.0)) / 2.0
    assert result.omega**2 == pytest.approx(exact_omega_sq)
    assert result.period == pytest.approx(2.0 * math.pi / math.sqrt(exact_omega_sq))


def test_non_modal_load_shape_is_an_upper_bound_on_omega():
    # A linear displacement shape [1, 2] is not the first mode, so the Rayleigh
    # quotient must overestimate omega_1 (underestimate the period).
    exact_omega = math.sqrt((3.0 - math.sqrt(5.0)) / 2.0)
    # F = K * [1, 2] = [2*1 - 1*2, -1*1 + 1*2] = [0, 1]
    result = rayleigh_period(
        {"a": 1.0, "b": 1.0},
        {"a": (1.0, 0.0, 0.0), "b": (2.0, 0.0, 0.0)},
        {"a": (0.0, 0.0, 0.0), "b": (1.0, 0.0, 0.0)},
    )
    assert result.omega >= exact_omega
    assert result.period <= 2.0 * math.pi / exact_omega


def test_mass_is_required():
    with pytest.raises(ValueError, match="masses"):
        rayleigh_period({}, {"n": (1.0, 0.0, 0.0)}, {"n": (1.0, 0.0, 0.0)})


def test_no_shared_nodes_raises():
    with pytest.raises(ValueError, match="share no node"):
        rayleigh_period({"a": 1.0}, {"b": (1.0, 0.0, 0.0)}, {"b": (1.0, 0.0, 0.0)})


def test_zero_displacement_raises():
    with pytest.raises(ValueError, match="no magnitude"):
        rayleigh_period({"n": 1.0}, {"n": (0.0, 0.0, 0.0)}, {"n": (1.0, 0.0, 0.0)})


def test_opposing_force_raises():
    with pytest.raises(ValueError, match="no work"):
        rayleigh_period({"n": 1.0}, {"n": (1.0, 0.0, 0.0)}, {"n": (-1.0, 0.0, 0.0)})


def test_intersection_ignores_extra_keys():
    result = rayleigh_period(
        {"a": 1.0, "extra": 99.0},
        {"a": (1.0, 0.0, 0.0), "other": (5.0, 5.0, 5.0)},
        {"a": (1.0, 0.0, 0.0)},
    )
    assert result.omega == pytest.approx(1.0)


def test_unloaded_massed_node_contributes_to_denominator():
    # A node with mass and displacement but no entry in the sparse force
    # mapping still contributes its m·δ² to the denominator (and zero to the
    # numerator), matching a zero force on that node.
    result = rayleigh_period(
        {"a": 1.0, "b": 1.0},
        {"a": (1.0, 0.0, 0.0), "b": (1.0, 0.0, 0.0)},
        {"a": (1.0, 0.0, 0.0)},
    )
    # F·δ = 1 over node a; Σm δ² = 1·1 + 1·1 = 2 → ω² = 1/2.
    assert result.generalized_stiffness == pytest.approx(1.0)
    assert result.generalized_mass == pytest.approx(2.0)
    assert result.omega**2 == pytest.approx(0.5)


def test_joint_load_force_vector_sums_and_filters_by_pattern():
    loads = [
        JointLoad(pattern="WIND", node_id="1", fx=10.0, fy=2.0),
        JointLoad(pattern="WIND", node_id="1", fx=5.0),
        JointLoad(pattern="DEAD", node_id="1", fz=-100.0),
        JointLoad(pattern="WIND", node_id="2", fx=20.0),
    ]
    vec = joint_load_force_vector(loads, pattern="WIND")
    assert set(vec) == {"1", "2"}
    assert vec["1"] == pytest.approx((15.0, 2.0, 0.0))
    assert vec["2"] == pytest.approx((20.0, 0.0, 0.0))


def test_joint_load_force_vector_scales():
    loads = [JointLoad(pattern="WIND", node_id="1", fx=10.0)]
    assert joint_load_force_vector(loads, scale=1.5)["1"] == pytest.approx((15.0, 0.0, 0.0))


def test_joint_load_force_vector_rejects_moments():
    loads = [JointLoad(pattern="WIND", node_id="1", fx=10.0, my=5.0)]
    with pytest.raises(ValueError, match="moment"):
        joint_load_force_vector(loads)


def test_rayleigh_period_rejects_moment_force():
    with pytest.raises(ValueError, match="moment"):
        rayleigh_period(
            {"n": 1.0},
            {"n": (1.0, 0.0, 0.0, 0.0, 0.1, 0.0)},
            {"n": (1.0, 0.0, 0.0, 0.0, 2.0, 0.0)},
        )


def test_rotation_without_moment_is_ignored():
    # A translational load may produce a rotation on a coupled DOF; the
    # rotational displacement is ignored and the estimate stays translational.
    result = rayleigh_period(
        {"n": 1.0},
        {"n": (1.0, 0.0, 0.0, 0.5, 0.0, 0.0)},
        {"n": (1.0, 0.0, 0.0)},
    )
    assert result.omega == pytest.approx(1.0)


def test_mass_proportional_load_in_three_directions():
    masses = {"a": 2.0, "b": 3.0}
    assert mass_proportional_load(masses, "X") == {"a": (2.0, 0.0, 0.0), "b": (3.0, 0.0, 0.0)}
    assert mass_proportional_load(masses, "y") == {"a": (0.0, 2.0, 0.0), "b": (0.0, 3.0, 0.0)}
    assert mass_proportional_load(masses, "Z") == {"a": (0.0, 0.0, 2.0), "b": (0.0, 0.0, 3.0)}


def test_mass_proportional_load_rejects_unknown_direction():
    with pytest.raises(ValueError, match="direction"):
        mass_proportional_load({"a": 1.0}, "Q")


def test_mass_proportional_load_feeds_rayleigh_period():
    # A single mass m = 2 under its mass-proportional load F = m; for stiffness
    # k = 1 the static displacement is delta = F/k = 2, so the Rayleigh quotient
    # recovers omega^2 = k/m = 0.5 exactly.
    result = rayleigh_period(
        {"n": 2.0},
        {"n": (2.0, 0.0, 0.0)},
        mass_proportional_load({"n": 2.0}, "X"),
    )
    assert result.omega**2 == pytest.approx(0.5)


def test_mass_proportional_load_magnitude_is_irrelevant():
    # Scaling the load (and hence the displacement) by a factor leaves the
    # quotient unchanged — the "gravity scale" g cancels out of the frequency.
    m = 4.0
    r1 = rayleigh_period({"n": m}, {"n": (1.0, 0.0, 0.0)}, {"n": (m * 1.0, 0.0, 0.0)})
    r2 = rayleigh_period({"n": m}, {"n": (2.0, 0.0, 0.0)}, {"n": (m * 2.0, 0.0, 0.0)})
    assert r1.omega == pytest.approx(r2.omega)
