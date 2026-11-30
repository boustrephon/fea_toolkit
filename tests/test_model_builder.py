"""Tests for the programmatic model-authoring surface (``model/model_builder.py``).

``ModelBuilder`` is OpenSees-free, so these tests run without ``openseespy``;
they assert tag allocation, id-stability, unit scaling and the template shape.
"""

import pytest

from fea_toolkit.model import ModelBuilder, SAPModelData, new_model
from fea_toolkit.model.sap_data import ISection, Node

# ── new_model template ───────────────────────────────────────────────


def test_new_model_is_an_empty_template():
    md = new_model(units={"F": "KN", "L": "m", "T": "C"})
    assert isinstance(md, SAPModelData)
    assert md.nodes == {}
    assert md.frame_elements == {}
    assert md.area_elements == {}
    assert md.materials == {}
    assert md.sections == {}
    assert md.load_patterns == {}
    assert md.units == {"F": "KN", "L": "m", "T": "C"}
    assert md.program == "SAP2000"


def test_new_model_defaults_to_si_units():
    assert new_model().units == {"F": "N", "L": "m", "T": "C"}


# ── Tag allocation ───────────────────────────────────────────────────


def test_builder_allocates_tags_independently_per_kind():
    b = ModelBuilder()
    a = b.add_node("A", 0.0, 0.0, 0.0)
    c = b.add_node("B", 0.0, 0.0, 3.0)
    f = b.add_frame("1", "A", "B")
    area = b.add_area("S1", ["A", "B"])
    # Nodes, frames and areas each count from 1, exactly as the parsers do.
    assert (a.node_tag, c.node_tag) == (1, 2)
    assert f.elem_tag == 1
    assert area.area_tag == 1


def test_explicit_tag_advances_the_counter():
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0, tag=100)
    nxt = b.add_node("2", 0.0, 0.0, 1.0)
    assert b.model.nodes["1"].node_tag == 100
    assert nxt.node_tag == 101


def test_builder_wrapping_an_existing_model_continues_tags():
    md = new_model()
    md.nodes["1"] = Node(node_id="1", node_tag=7, x=0.0, y=0.0, z=0.0)
    b = ModelBuilder(model=md)
    n = b.add_node("2", 0.0, 0.0, 1.0)
    assert n.node_tag == 8


# ── Id-stability ─────────────────────────────────────────────────────


def test_duplicate_node_id_raises():
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    with pytest.raises(ValueError):
        b.add_node("1", 1.0, 1.0, 1.0)


def test_duplicate_material_name_raises():
    b = ModelBuilder()
    b.add_material("Steel", "Steel", E_mod=2.0e11)
    with pytest.raises(ValueError):
        b.add_material("Steel", "Steel", E_mod=2.0e11)


def test_duplicate_frame_id_raises():
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", 0.0, 0.0, 3.0)
    b.add_frame("F1", "1", "2")
    with pytest.raises(ValueError):
        b.add_frame("F1", "1", "2")


# ── Unit handling ────────────────────────────────────────────────────


def test_si_material_is_scaled_once():
    # kN-m model → stress unit is kPa (Pa × 1e-3).
    b = ModelBuilder(units={"F": "KN", "L": "m", "T": "C"})
    steel = b.add_material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8, si=True)
    assert steel.E_mod == pytest.approx(2.0e8)
    assert steel.Fy == pytest.approx(2.5e5)


def test_model_unit_material_passes_through_unchanged():
    b = ModelBuilder(units={"F": "KN", "L": "m", "T": "C"})
    steel = b.add_material("Steel", "Steel", E_mod=2.0e8, Fy=2.5e5)
    assert steel.E_mod == 2.0e8
    assert steel.Fy == 2.5e5


# ── Elements, sections, loads ────────────────────────────────────────


def test_add_frame_and_area_assign_sections():
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", 0.0, 0.0, 3.0)
    b.add_node("3", 1.0, 0.0, 0.0)
    b.add_node("4", 1.0, 0.0, 3.0)
    b.add_section(
        ISection(
            name="COL",
            shape="I/Wide Flange",
            material="S",
            A=0.01,
            I33=1e-4,
            I22=1e-4,
            J=1e-6,
            depth=0.3,
            bf=0.3,
            tw=0.01,
            tf=0.015,
        )
    )
    b.add_frame("F1", "1", "2", section="COL")
    b.add_area("S1", ["1", "2", "4", "3"], section="COL", thickness=0.15)
    assert b.model.frame_assignments["F1"] == "COL"
    assert b.model.area_assignments["S1"] == "COL"
    assert b.model.area_elements["S1"].thickness == 0.15


def test_add_loads_and_mass_source_append():
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", 0.0, 0.0, 10.0)
    b.add_frame("1", "1", "2")
    b.add_load_pattern("DEAD", "Dead", self_weight_factor=1.0)
    b.add_distributed_load("DEAD", "1", "Gravity", val_a=20.0, val_b=20.0)
    b.add_joint_load("DEAD", "2", fz=-50.0)
    b.add_mass_source("MS", elements=True, loads=True, load_pattern={"DEAD": 1.0})
    assert len(b.model.frame_dist_loads) == 1
    assert b.model.joint_loads[0].fz == -50.0
    assert b.model.mass_sources["MS"].elements is True


def test_build_returns_the_model():
    b = ModelBuilder()
    assert b.build() is b.model
