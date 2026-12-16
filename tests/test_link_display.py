"""Display-box sizing for link elements — pure, unit-tested (P49 visualisation).

The link box mirrors :mod:`fea_toolkit.model.section_display`'s frame fallback:
the two transverse translational stiffnesses (``ke[U2]`` / ``ke[U3]``) drive a
rectangular cross-section, compressed with ``log1p`` and floored so a zero
stiffness still shows a visible side.
"""

import pytest

from fea_toolkit.model.link_display import (
    LINK_LENGTH_FRACTION,
    link_display_box,
    link_is_rigid,
    max_link_rotational_stiffness,
    max_link_translational_stiffness,
    spring_display_box,
)
from fea_toolkit.model.sap_data import LinkProperty


def _prop(ke=(1e6, 1e5, 2e5, 0.0, 0.0, 0.0), fixed=None):
    return LinkProperty(
        name="P",
        link_type="Linear",
        ke=list(ke),
        fixed=list(fixed or [False] * 6),
    )


def test_max_translational_stiffness_ignores_rotational():
    props = {"A": _prop(ke=(1e5, 2e5, 3e5, 9e9, 9e9, 9e9))}
    assert max_link_translational_stiffness(props) == 3e5


def test_max_translational_stiffness_empty_is_zero():
    assert max_link_translational_stiffness({}) == 0.0
    assert max_link_translational_stiffness(None) == 0.0


def test_max_rotational_stiffness_ignores_translational():
    props = {"A": _prop(ke=(9e9, 9e9, 9e9, 1e5, 2e5, 3e5))}
    assert max_link_rotational_stiffness(props) == 3e5


def test_max_rotational_stiffness_empty_is_zero():
    assert max_link_rotational_stiffness({}) == 0.0
    assert max_link_rotational_stiffness(None) == 0.0


def test_stiffer_transverse_direction_draws_larger():
    box = link_display_box(_prop(ke=(0.0, 1e5, 2e5)), node_size=0.02, model_diag=10.0, k_ref=2e5)
    # U3 (2e5) > U2 (1e5): the local-3 breadth outgrows the local-2 depth.
    assert box.breadth_half > box.depth_half


def test_relative_floor_is_a_quarter_of_the_largest():
    box = link_display_box(_prop(ke=(0.0, 0.0, 1e6)), node_size=0.02, model_diag=10.0, k_ref=1e6)
    # A zero U2 stiffness still draws at 1/4 of the stiffest (U3) direction.
    assert box.depth_half == pytest.approx(box.breadth_half / 4.0, rel=1e-6)


def test_absolute_floor_is_twice_the_node_size():
    box = link_display_box(_prop(ke=(0.0, 0.0, 0.0)), node_size=0.02, model_diag=0.001, k_ref=0.0)
    assert box.source == "minimal"
    assert box.depth_half == pytest.approx(2 * 0.02)


def test_zero_stiffness_yields_a_minimal_cube():
    box = link_display_box(None, node_size=0.02, model_diag=10.0, k_ref=0.0)
    assert box.source == "minimal"
    assert box.axial_half == box.depth_half == box.breadth_half


def test_fixed_dof_renders_at_full_reference_size():
    box = link_display_box(
        _prop(ke=(0.0, 0.0, 0.0), fixed=[False, True, False]),
        node_size=0.02,
        model_diag=10.0,
        k_ref=1e6,
    )
    # A fixed U2 is rigid → clamped to k_ref, so it outgrows the free U3.
    assert box.depth_half >= box.breadth_half


def test_link_is_rigid_requires_all_six_dofs_fixed():
    assert link_is_rigid(_prop(fixed=[True] * 6))
    assert not link_is_rigid(_prop(fixed=[True] * 5 + [False]))
    assert not link_is_rigid(_prop())
    assert not link_is_rigid(None)


def test_spring_display_box_sizes_from_translational_stiffness():
    box = spring_display_box(
        [1e6, 1e5, 2e5, 0.0, 0.0, 0.0], node_size=0.02, model_diag=10.0, k_ref=1e6
    )
    # UZ (2e5) > UY (1e5), and UX (1e6) is the largest → axial is the biggest.
    assert box.axial_half >= box.breadth_half >= box.depth_half
    # A zero-stiffness vector still yields positive half-extents (the floor).
    box = spring_display_box([0.0] * 6, node_size=0.02, model_diag=1.0, k_ref=0.0)
    assert box.axial_half > 0.0 and box.depth_half > 0.0 and box.breadth_half > 0.0


def test_length_cap_bounds_the_model_diagonal_ceiling():
    # A tall model (diag 730 m) would size the stiffest direction at
    # LINK_SIZE_FRACTION × diag ≈ 29 m; the cap anchors it to its own length.
    cap = LINK_LENGTH_FRACTION * 11.0
    box = link_display_box(
        _prop(ke=(0.0, 1e10, 1e10)),
        node_size=0.02,
        model_diag=730.0,
        k_ref=1e10,
        max_half=cap,
    )
    assert box.depth_half == pytest.approx(cap)
    assert box.breadth_half == pytest.approx(cap)
    # The softer axial direction stays inside the cap too.
    assert box.axial_half <= cap


def test_length_cap_also_bounds_the_floor():
    # A soft link's transverse size would otherwise sit at the
    # LINK_MIN_FRACTION × diag floor (0.005 × 730 = 3.65 m); the cap pulls it
    # down to the element's own scale.
    cap = LINK_LENGTH_FRACTION * 11.0
    box = link_display_box(
        _prop(ke=(25556.0, 0.0, 0.0)),
        node_size=0.02,
        model_diag=730.0,
        k_ref=1e10,
        max_half=cap,
    )
    assert box.depth_half == pytest.approx(cap)
    assert box.breadth_half == pytest.approx(cap)


def test_length_cap_bounds_the_minimal_cube():
    cap = LINK_LENGTH_FRACTION * 11.0
    box = link_display_box(
        _prop(ke=(0.0, 0.0, 0.0)),
        node_size=0.02,
        model_diag=730.0,
        k_ref=0.0,
        max_half=cap,
    )
    assert box.source == "minimal"
    assert box.depth_half == pytest.approx(cap)


def test_a_zero_max_half_leaves_the_diagonal_behaviour_uncapped():
    box = link_display_box(
        _prop(ke=(0.0, 1e6, 0.0)),
        node_size=0.02,
        model_diag=10.0,
        k_ref=1e6,
        max_half=0.0,
    )
    uncapped = link_display_box(
        _prop(ke=(0.0, 1e6, 0.0)),
        node_size=0.02,
        model_diag=10.0,
        k_ref=1e6,
    )
    assert box.depth_half == pytest.approx(uncapped.depth_half)
