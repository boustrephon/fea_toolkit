"""Tests for the slice/strip N-M-M capacity modules.

The pure tension / compression axial capacities of a unit-square section are
cross-checked against the independently-tested ``rc_section`` package, from
which the engine (:mod:`fea_toolkit.capacity._nmm`) is vendored.
"""

import math

import pytest

from fea_toolkit.capacity import ec2_nmm_surface, hk_nmm_surface, perimeter_rebar_from_rect_section
from fea_toolkit.model.sap_data import ConcreteRectangularSection


def _unit_square():
    """A centroid-centred unit square (mm) with four 0.01 mm² corner bars."""
    sec = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5), (-0.5, -0.5)]
    bar = [
        (0.01, (-0.4, -0.4)),
        (0.01, (0.4, -0.4)),
        (0.01, (0.4, 0.4)),
        (0.01, (-0.4, 0.4)),
    ]
    return sec, bar


def _extrema(surface):
    n_min = min(min(p[0] for p in curve) for curve in surface)
    n_max = max(max(p[0] for p in curve) for curve in surface)
    return n_min, n_max


def test_hk_axial_capacities():
    sec, bar = _unit_square()
    res = hk_nmm_surface(sec, bar, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)
    n_min, n_max = _extrema(res.surface)
    assert n_min == pytest.approx(-17.3913, rel=1e-4)
    assert n_max == pytest.approx(34.5433, rel=1e-4)
    assert res.code == "HK"


def test_ec2_axial_capacities():
    sec, bar = _unit_square()
    res = ec2_nmm_surface(sec, bar, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)
    n_min, n_max = _extrema(res.surface)
    # The elasto-plastic (no-hardening) plateau uses f_yk/γ_s, so pure tension is
    # f_yk/γ_s × ΣA_bar = 500/1.15 × 0.04 ≈ 17.3913 (no 1.1 k-multiplier).
    assert n_min == pytest.approx(-17.3913, rel=1e-4)
    assert n_max == pytest.approx(41.6000, rel=1e-4)
    assert res.code == "EC2"


def test_surface_structure_and_symmetry():
    sec, bar = _unit_square()
    res = hk_nmm_surface(sec, bar, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)
    assert len(res.surface) == 4
    assert len(res.mu) == 4
    for curve in res.surface:
        assert len(curve) > 0
        for pt in curve:
            assert len(pt) == 3

    # a centroid-centred section has an angle-independent axial extent
    n_mins = [min(p[0] for p in curve) for curve in res.surface]
    n_maxs = [max(p[0] for p in curve) for curve in res.surface]
    assert n_mins == pytest.approx([n_mins[0]] * 4, rel=1e-6)
    assert n_maxs == pytest.approx([n_maxs[0]] * 4, rel=1e-6)


def test_result_labels():
    sec, bar = _unit_square()
    res = hk_nmm_surface(sec, bar, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)
    assert res.force_units == "N"
    assert res.moment_units == "N·mm"


def test_unit_consistency():
    # the same physical 400 x 600 section in mm and m must give the same force
    sec_mm = [(-200.0, -300.0), (200.0, -300.0), (200.0, 300.0), (-200.0, 300.0), (-200.0, -300.0)]
    bar_mm = [
        (490.87, (-160.0, -260.0)),
        (490.87, (160.0, -260.0)),
        (490.87, (-160.0, 260.0)),
        (490.87, (160.0, 260.0)),
    ]
    res_mm = hk_nmm_surface(sec_mm, bar_mm, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)

    sec_m = [(x / 1000.0, y / 1000.0) for x, y in sec_mm]
    bar_m = [(a / 1e6, (x / 1000.0, y / 1000.0)) for a, (x, y) in bar_mm]
    res_m = hk_nmm_surface(sec_m, bar_m, 40e6, 500e6, {"F": "N", "L": "m"}, n_ang=4, n_slices=8)

    assert _extrema(res_mm.surface) == pytest.approx(_extrema(res_m.surface), rel=1e-6)


def test_perimeter_rebar_from_rect_section():
    section = ConcreteRectangularSection(
        name="C400x600",
        shape="Concrete Rectangular",
        material="C40",
        depth=600.0,
        bf=400.0,
        cover=40.0,
        top_bars=2,
        bot_bars=2,
        top_bar_dia=25.0,
        bot_bar_dia=25.0,
    )
    perimeter, rebar = perimeter_rebar_from_rect_section(section)

    assert perimeter[0] == (-200.0, -300.0)
    assert perimeter[2] == (200.0, 300.0)
    assert perimeter[-1] == (-200.0, -300.0)  # closed

    area = math.pi * 25.0**2 / 4.0
    assert len(rebar) == 4
    assert sorted(y for _, (_, y) in rebar) == pytest.approx([-260.0, -260.0, 260.0, 260.0])
    assert sorted(x for _, (x, _) in rebar) == pytest.approx([-160.0, -160.0, 160.0, 160.0])
    for a, _ in rebar:
        assert a == pytest.approx(area)


def test_perimeter_rebar_rejects_no_bars_and_single_face():
    """No bars, or bars on only one face, cannot form an N-M-M surface."""
    no_bars = ConcreteRectangularSection(
        name="C400x600",
        shape="Concrete Rectangular",
        material="C40",
        depth=600.0,
        bf=400.0,
        cover=40.0,
        top_bars=0,
        bot_bars=0,
        top_bar_dia=25.0,
        bot_bar_dia=25.0,
    )
    with pytest.raises(ValueError, match="at least one reinforcing bar"):
        perimeter_rebar_from_rect_section(no_bars)

    one_face = ConcreteRectangularSection(
        name="C400x600",
        shape="Concrete Rectangular",
        material="C40",
        depth=600.0,
        bf=400.0,
        cover=40.0,
        top_bars=2,
        bot_bars=0,
        top_bar_dia=25.0,
        bot_bar_dia=25.0,
    )
    with pytest.raises(ValueError, match="at least two faces"):
        perimeter_rebar_from_rect_section(one_face)


def test_perimeter_rebar_rejects_invalid_geometry():
    """Nonpositive dims, negative cover, or cover >= half a dim fail clearly."""

    def make(**overrides):
        defaults = {
            "name": "C400x600",
            "shape": "Concrete Rectangular",
            "material": "C40",
            "depth": 600.0,
            "bf": 400.0,
            "cover": 40.0,
            "top_bars": 2,
            "bot_bars": 2,
            "top_bar_dia": 25.0,
            "bot_bar_dia": 25.0,
        }
        defaults.update(overrides)
        return ConcreteRectangularSection(**defaults)

    with pytest.raises(ValueError, match="positive width"):
        perimeter_rebar_from_rect_section(make(bf=0.0))
    with pytest.raises(ValueError, match="positive depth"):
        perimeter_rebar_from_rect_section(make(depth=0.0))
    with pytest.raises(ValueError, match="non-negative cover"):
        perimeter_rebar_from_rect_section(make(cover=-1.0))
    with pytest.raises(ValueError, match="cover < width"):
        perimeter_rebar_from_rect_section(make(bf=80.0, cover=40.0))
    with pytest.raises(ValueError, match="cover < depth"):
        perimeter_rebar_from_rect_section(make(depth=80.0, cover=40.0))
    # Non-finite geometry must be rejected rather than propagated: NaN/Inf
    # compare false against every bound, so they would otherwise slip through.
    with pytest.raises(ValueError, match="finite width"):
        perimeter_rebar_from_rect_section(make(bf=float("nan")))
    with pytest.raises(ValueError, match="finite depth"):
        perimeter_rebar_from_rect_section(make(depth=float("inf")))
    with pytest.raises(ValueError, match="finite cover"):
        perimeter_rebar_from_rect_section(make(cover=float("nan")))


def test_nmm_surface_from_section():
    section = ConcreteRectangularSection(
        name="C400x600",
        shape="Concrete Rectangular",
        material="C40",
        depth=600.0,
        bf=400.0,
        cover=40.0,
        top_bars=2,
        bot_bars=2,
        top_bar_dia=25.0,
        bot_bar_dia=25.0,
    )
    perimeter, rebar = perimeter_rebar_from_rect_section(section)
    res = hk_nmm_surface(perimeter, rebar, 40e6, 500e6, {"F": "N", "L": "mm"}, n_ang=4, n_slices=8)

    n_min, n_max = _extrema(res.surface)
    assert n_min < 0.0 < n_max


def test_xyz_util_uses_a_nonzero_boundary_when_the_surface_crosses_zero():
    """A zero z-bound must not divide by zero; use the same-sign bound instead."""
    from fea_toolkit.capacity._nmm import section_analysis

    tri_zero = [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (0.0, 1.0, 0.0)]
    tri_five = [(-1.0, -1.0, 5.0), (1.0, -1.0, 5.0), (0.0, 1.0, 5.0)]
    pf, u, _, zs = section_analysis.xyz_util((0.0, 0.0, 3.0), [tri_zero, tri_five], ax=2)
    assert pf is True
    assert u == pytest.approx(0.6)
    assert zs == pytest.approx([0.0, 5.0])


def test_xyz_util_falls_back_when_both_boundaries_are_zero():
    """Two coincident zero bounds return the 9999.9 sentinel, not a crash."""
    from fea_toolkit.capacity._nmm import section_analysis

    tri = [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (0.0, 1.0, 0.0)]
    _, u, _, _ = section_analysis.xyz_util((0.0, 0.0, 0.0), [tri, tri], ax=2)
    assert u == 9999.9


def test_util_ratio_uses_magnitude_for_the_opposite_boundary():
    """The opposite-boundary fallback stays nonnegative by taking magnitudes."""
    from fea_toolkit.capacity._nmm import section_analysis

    # pt_k negative, same-side (zmin) boundary zero → fall back to zmax=5.
    assert section_analysis._util_ratio(-3, 0, 5) == pytest.approx(0.6)
    # pt_k positive, same-side (zmax) boundary zero → fall back to zmin=-5.
    assert section_analysis._util_ratio(3, -5, 0) == pytest.approx(0.6)
