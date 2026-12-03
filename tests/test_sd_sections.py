"""Tests for Section Designer (SD) geometry parsing (``io._sd_sections``)."""

import math

import pytest

from fea_toolkit.io._sd_sections import (
    _i_wide_flange,
    _pipe,
    _solid_circle,
    apply_sd_geometry,
)
from fea_toolkit.model.sap_data import SDSection
from fea_toolkit.model.section_profiles import _sd_regions, _signed_loop_properties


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
    loops = _solid_circle(
        {"ShapeMat": "Opening", "YCenter": 0.0, "XCenter": 0.0, "Diameter": 0.3}
    )
    assert loops[0][0] == "VOID"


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
    pipe = _pipe({"ShapeMat": "S450", "YCenter": 0.0, "XCenter": 0.0, "OuterDiam": 0.61, "WallThick": 0.008})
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
