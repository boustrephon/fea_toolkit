"""Tests for Section Designer (SD) geometry parsing (``io._sd_sections``)."""

import math

import pytest

from fea_toolkit.io._sd_sections import (
    _angle,
    _box_tube,
    _channel,
    _double_angle,
    _i_wide_flange,
    _pipe,
    _solid_circle,
    apply_sd_geometry,
)
from fea_toolkit.model.sap_data import SDSection
from fea_toolkit.model.section_profiles import (
    _loop_depths,
    _loops_coincident,
    _sd_regions,
    _signed_loop_properties,
)


def _props(loops):
    return _signed_loop_properties([list(loop) for (_m, loop) in loops])


def test_pipe_is_an_annulus():
    loops = _pipe(
        {"ShapeMat": "S450", "YCenter": 0.0, "XCenter": 0.0, "OuterDiam": 0.61, "WallThick": 0.008}
    )
    assert len(loops) == 2
    outer_mat, _outer = loops[0]
    inner_mat, _inner = loops[1]
    assert outer_mat == "S450" and inner_mat == "VOID"
    # The annulus area is π/4·(D² − (D−2t)²).
    assert _props(loops)["A"] == pytest.approx(math.pi / 4 * (0.61**2 - 0.594**2), rel=1e-3)


def test_solid_circle_material_and_radius():
    loops = _solid_circle({"ShapeMat": "C30/37", "YCenter": 0.0, "XCenter": 0.0, "Diameter": 0.594})
    assert len(loops) == 1
    mat, _loop = loops[0]
    assert mat == "C30/37"
    assert _props(loops)["A"] == pytest.approx(math.pi / 4 * 0.594**2, rel=1e-3)


def test_i_wide_flange_outline_area():
    rec = {
        "ShapeMat": "S450",
        "YCenter": 0.0,
        "XCenter": 0.0,
        "Height": 0.3379,
        "TopWidth": 0.3254,
        "TopThick": 0.0305,
        "WebThick": 0.0305,
        "BotWidth": 0.3254,
        "BotThick": 0.0305,
    }
    loops = _i_wide_flange(rec)
    assert len(loops) == 1
    expected = 2 * 0.3254 * 0.0305 + 0.0305 * (0.3379 - 2 * 0.0305)
    assert _props(loops)["A"] == pytest.approx(expected, rel=1e-6)


def test_opening_shape_is_canonicalised_to_void():
    loops = _solid_circle({"ShapeMat": "Opening", "YCenter": 0.0, "XCenter": 0.0, "Diameter": 0.3})
    assert loops[0][0] == "VOID"


def test_channel_traces_an_open_c_section():
    rec = {
        "ShapeMat": "S450",
        "YCenter": 0.0,
        "XCenter": 0.0,
        "Height": 0.3,
        "TopWidth": 0.1,
        "TopThick": 0.01,
        "BotWidth": 0.1,
        "BotThick": 0.01,
        "WebThick": 0.01,
    }
    loops = _channel(rec)
    assert len(loops) == 1
    # The open-C area is the two flanges plus the web,
    # ``A = wt·tt + wb·tb + tw·(h − tt − tb)`` — the void stays open, so this
    # is not the near-solid bounding rectangle the old outline traced.
    expected = 2 * 0.1 * 0.01 + 0.01 * (0.3 - 2 * 0.01)
    assert _props(loops)["A"] == pytest.approx(expected, rel=1e-6)


def test_box_tube_hole_is_centred_with_distinct_wall_thicknesses():
    loops = _box_tube(
        {
            "ShapeMat": "S450",
            "YCenter": 0.0,
            "XCenter": 0.0,
            "Height": 0.4,
            "Width": 0.3,
            "TopThick": 0.01,
            "BotThick": 0.02,
            "LeftThick": 0.03,
            "RightThick": 0.04,
        }
    )
    _outer_mat, outer = loops[0]
    _inner_mat, inner = loops[1]
    outer_x = [x for _y, x in outer]
    inner_x = [x for _y, x in inner]
    # The void's left/right faces keep the authored wall thicknesses.
    assert min(inner_x) - min(outer_x) == pytest.approx(0.03)
    assert max(outer_x) - max(inner_x) == pytest.approx(0.04)


def test_angle_uses_leg_specific_thicknesses():
    loops = _angle(
        {
            "ShapeMat": "S450",
            "YCenter": 0.0,
            "XCenter": 0.0,
            "VerticalLegHeight": 0.1,
            "HorizontalLegWidth": 0.15,
            "VerticalLegThick": 0.01,
            "HorizontalLegThick": 0.02,
        }
    )
    assert len(loops) == 1
    expected = 0.1 * 0.01 + 0.15 * 0.02 - 0.01 * 0.02
    assert _props(loops)["A"] == pytest.approx(expected, rel=1e-6)


def test_double_angle_mirrors_the_left_angle():
    loops = _double_angle(
        {
            "ShapeMat": "S450",
            "YCenter": 0.0,
            "XCenter": 0.0,
            "VerticalLegHeight": 0.1,
            "HorizontalLegWidth": 0.15,
            "VerticalLegThick": 0.01,
            "HorizontalLegThick": 0.02,
            "BackToBackDistance": 0.01,
        }
    )
    assert len(loops) == 2
    left = loops[0][1]  # sign = -1, appended first
    right = loops[1][1]  # sign = +1
    # Right angle: vertical back (leftmost) at xc + gap/2.
    assert min(x for _y, x in right) == pytest.approx(0.005)
    # Left angle: reflected, vertical back (rightmost) at xc - gap/2.
    assert max(x for _y, x in left) == pytest.approx(-0.005)
    # Both legs carry the same area as the single angle.
    single = 0.1 * 0.01 + 0.15 * 0.02 - 0.01 * 0.02
    assert _props([loops[0]])["A"] == pytest.approx(single, rel=1e-6)
    assert _props([loops[1]])["A"] == pytest.approx(single, rel=1e-6)


def test_apply_sd_geometry_builds_polygons():
    raw_tables = {
        "SECTION DESIGNER PROPERTIES 01 - GENERAL": [
            {"SectionName": "SD1", "AxisAngle": 30.0},
        ],
        "SECTION DESIGNER PROPERTIES 10 - SHAPE PIPE": [
            {
                "SectionName": "SD1",
                "ShapeMat": "S450",
                "YCenter": 0.0,
                "XCenter": 0.0,
                "OuterDiam": 0.61,
                "WallThick": 0.008,
            }
        ],
        "SECTION DESIGNER PROPERTIES 13 - SHAPE SOLID CIRCLE": [
            {
                "SectionName": "SD1",
                "ShapeMat": "C30/37",
                "YCenter": 0.0,
                "XCenter": 0.0,
                "Diameter": 0.594,
            }
        ],
    }
    sections = {"SD1": SDSection(name="SD1", shape="SD Section", material="S450")}
    apply_sd_geometry(raw_tables, sections)

    sec = sections["SD1"]
    assert sec.angle == 30.0
    assert [mat for mat, _ in sec.polygons] == ["S450", "VOID", "C30/37"]


def test_steel_only_composite_matches_recorded_properties():
    """Pipe + H-pile composite (no coincident fill) matches the .s2k values."""
    rec_pipe = {
        "ShapeMat": "S450",
        "YCenter": 0.0,
        "XCenter": 0.0,
        "OuterDiam": 0.61,
        "WallThick": 0.008,
    }
    rec_h = {
        "ShapeMat": "S450",
        "YCenter": 0.0,
        "XCenter": 0.0,
        "Height": 0.3379,
        "TopWidth": 0.3254,
        "TopThick": 0.0305,
        "WebThick": 0.0305,
        "BotWidth": 0.3254,
        "BotThick": 0.0305,
    }
    loops = _pipe(rec_pipe) + _i_wide_flange(rec_h)
    props = _props(loops)
    # The Dolphin "H-PILE (steel only)" section records A=0.04342, I33=0.001210,
    # I22=0.000861 — the strong-axis (I33) dominates because depth > width.
    assert props["A"] == pytest.approx(0.04342, rel=1e-3)
    assert props["I33"] > props["I22"]
    assert props["I33"] == pytest.approx(0.001210, rel=1e-2)
    assert props["I22"] == pytest.approx(0.000861, rel=1e-2)


_H_REC = {
    "Height": 0.3379,
    "TopWidth": 0.3254,
    "TopThick": 0.0305,
    "WebThick": 0.0305,
    "BotWidth": 0.3254,
    "BotThick": 0.0305,
}


def test_coincident_fill_resolves_nesting():
    """A pipe + grout fill + embedded H-pile resolves to three disjoint regions."""
    opening = _i_wide_flange({**_H_REC, "ShapeMat": "Opening", "YCenter": 0.0, "XCenter": 0.0})
    steel = _i_wide_flange({**_H_REC, "ShapeMat": "S450", "YCenter": 0.0, "XCenter": 0.0})
    pipe = _pipe(
        {"ShapeMat": "S450", "YCenter": 0.0, "XCenter": 0.0, "OuterDiam": 0.61, "WallThick": 0.008}
    )
    grout = _solid_circle({"ShapeMat": "C30/37", "YCenter": 0.0, "XCenter": 0.0, "Diameter": 0.594})

    sec = SDSection(name="grout-pile", shape="SD Section", material="C30/37")
    sec.polygons = opening + steel + pipe + grout

    materials = [m for m, _ in sec.polygons]
    loops = [list(loop) for _, loop in sec.polygons]
    props = _signed_loop_properties(loops, materials)
    # Everything (pipe + grout + H-pile) fills the Ø610 pipe circle.
    assert props["A"] == pytest.approx(math.pi / 4 * 0.61**2, rel=1e-2)

    regions = _sd_regions(sec)
    # pipe annulus (1 hole) + grout (1 hole, the H-pile opening) + steel H-pile.
    assert len(regions) == 3
    hole_counts = sorted(len(holes) for _outer, holes in regions)
    assert hole_counts == [0, 1, 1]


def test_coincident_loops_match_despite_vertex_counts():
    """A void and its fill trace the same boundary even at different resolutions."""
    rect4 = [(0.0, 0.0), (0.0, 0.3), (0.3, 0.3), (0.3, 0.0)]
    # The same rectangle with collinear midpoints on each side.
    rect8 = [
        (0.0, 0.0),
        (0.0, 0.15),
        (0.0, 0.3),
        (0.15, 0.3),
        (0.3, 0.3),
        (0.3, 0.15),
        (0.3, 0.0),
        (0.15, 0.0),
    ]
    assert _loops_coincident(rect4, rect8)
    # A different shape of the same area/centroid must still be distinct.
    circle = [
        (0.15 + 0.169 * math.cos(math.radians(a)), 0.15 + 0.169 * math.sin(math.radians(a)))
        for a in range(0, 360, 15)
    ]
    assert not _loops_coincident(rect4, circle)


def test_high_resolution_curves_stay_distinct():
    """Finely-discretised smooth curves must not collapse to coincident loops.

    A unit circle and an ellipse with semiaxes 2 and 0.5 share area (π) and
    centroid (origin) but trace different boundaries.  At 8192 vertices the
    per-vertex collinearity tolerance is looser than the local curvature, so
    the collinear-removal pass used to over-remove every vertex and make the
    two loops (wrongly) compare coincident.  The simplified loops must stay
    non-degenerate and distinct.
    """
    n = 8192
    circle = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
    ellipse = [
        (2.0 * math.cos(2 * math.pi * i / n), 0.5 * math.sin(2 * math.pi * i / n)) for i in range(n)
    ]
    assert not _loops_coincident(circle, ellipse)
    assert not _loops_coincident(ellipse, circle)
    # ``_loop_depths`` must not treat them as a coincident solid/void fill
    # pair (that would nest the solid one level deeper than the void).
    assert _loop_depths([circle, ellipse], materials=["STEEL", "VOID"]) == [0, 0]
    assert _loop_depths([circle, ellipse]) == [0, 0]
