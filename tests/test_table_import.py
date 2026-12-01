"""Tests for the tabular model importer (``io/table_import.py``).

The importer is OpenSees-free; these tests exercise column mapping, SI-vs-model
unit scaling, reference validation, the JSON bundle and the CSV-directory form.
"""

import json

import pytest

from fea_toolkit.io import (
    build_model_from_tables,
    model_tables_from_dict,
    model_tables_to_dict,
    read_model_tables,
    read_tables_csv,
    write_model_tables,
)
from fea_toolkit.model.sap_data import patterns_from_case


def _portal_tables() -> dict:
    """A small two-node column with a section, a load and a mass source."""
    return {
        "nodes": [
            {"id": "1", "x": 0.0, "y": 0.0, "z": 0.0},
            {"id": "2", "x": 0.0, "y": 0.0, "z": 3.0},
        ],
        "restraints": [{"node": "1", "dofs": [1, 1, 1, 1, 1, 1]}],
        "materials": [{"name": "Steel", "type": "Steel", "E_mod": 2.0e11, "Fy": 2.5e8}],
        "sections": [
            {
                "name": "COL",
                "shape": "I/Wide Flange",
                "material": "Steel",
                "A": 0.01,
                "I33": 1e-4,
                "I22": 1e-4,
                "J": 1e-6,
            }
        ],
        "frames": [{"id": "1", "node_i": "1", "node_j": "2", "section": "COL"}],
        "load_patterns": [{"name": "DEAD", "pattern_type": "Dead", "self_weight_factor": 1.0}],
        "frame_loads": [
            {
                "pattern": "DEAD",
                "frame": "1",
                "direction": "Gravity",
                "val_a": 20.0,
                "val_b": 20.0,
            }
        ],
        "mass_sources": [
            {"name": "MS", "elements": True, "loads": True, "load_pattern": {"DEAD": 1.0}}
        ],
    }


def test_build_model_from_tables_si_scaling():
    md = build_model_from_tables(_portal_tables(), units={"F": "KN", "L": "m", "T": "C"})
    assert sorted(md.nodes) == ["1", "2"]
    assert (md.nodes["1"].node_tag, md.nodes["2"].node_tag) == (1, 2)
    assert md.frame_elements["1"].node_i == "1"
    assert md.frame_assignments["1"] == "COL"
    # SI material scaled once to kPa (kN-m model): 2e11 Pa → 2e8 kPa.
    assert md.materials["Steel"].E_mod == pytest.approx(2.0e8)
    assert md.materials["Steel"].Fy == pytest.approx(2.5e5)
    assert len(md.frame_dist_loads) == 1
    assert md.mass_sources["MS"].loads is True
    assert md.mass_sources["MS"].load_pattern == {"DEAD": 1.0}


def test_material_units_model_passes_through():
    md = build_model_from_tables(
        _portal_tables(), units={"F": "KN", "L": "m", "T": "C"}, material_units="model"
    )
    assert md.materials["Steel"].E_mod == 2.0e11


def test_invalid_material_units_raises():
    with pytest.raises(ValueError, match="material_units"):
        build_model_from_tables({}, material_units="bogus")


def test_dangling_node_reference_raises():
    tables = _portal_tables()
    tables["frames"] = [{"id": "1", "node_i": "1", "node_j": "99", "section": "COL"}]
    with pytest.raises(ValueError, match="unknown node"):
        build_model_from_tables(tables)


def test_dangling_section_reference_raises():
    tables = _portal_tables()
    tables["frames"] = [{"id": "1", "node_i": "1", "node_j": "2", "section": "NOPE"}]
    with pytest.raises(ValueError, match="unknown section"):
        build_model_from_tables(tables)


def test_dangling_load_pattern_reference_raises():
    tables = _portal_tables()
    tables["frame_loads"] = [
        {"pattern": "WIND", "frame": "1", "direction": "X", "val_a": 1.0, "val_b": 1.0}
    ]
    with pytest.raises(ValueError, match="unknown load pattern"):
        build_model_from_tables(tables)


def test_missing_required_column_raises():
    tables = {"nodes": [{"id": "1", "x": 0.0, "y": 0.0}]}  # no z
    with pytest.raises(ValueError, match="missing required column"):
        build_model_from_tables(tables)


def test_duplicate_id_raises():
    tables = {
        "nodes": [
            {"id": "1", "x": 0.0, "y": 0.0, "z": 0.0},
            {"id": "1", "x": 1.0, "y": 0.0, "z": 0.0},
        ]
    }
    with pytest.raises(ValueError, match="already exists"):
        build_model_from_tables(tables)


def test_areas_joint_loads_and_groups():
    tables = {
        "nodes": [
            {"id": "A", "x": 0.0, "y": 0.0, "z": 0.0},
            {"id": "B", "x": 1.0, "y": 0.0, "z": 0.0},
            {"id": "C", "x": 1.0, "y": 1.0, "z": 0.0},
            {"id": "D", "x": 0.0, "y": 1.0, "z": 0.0},
        ],
        "materials": [{"name": "C30", "type": "Concrete", "E_mod": 3.0e10}],
        "sections": [{"name": "SLAB", "material": "C30", "A": 0.15}],
        "areas": [
            {"id": "S1", "nodes": ["A", "B", "C", "D"], "thickness": 0.15, "section": "SLAB"}
        ],
        "load_patterns": [{"name": "LIVE", "pattern_type": "Live"}],
        "joint_loads": [{"pattern": "LIVE", "node": "D", "fz": -5.0}],
        "groups": [{"name": "Roof", "color": "red", "objects": ["Area:S1"]}],
    }
    md = build_model_from_tables(tables)
    assert md.area_elements["S1"].node_ids == ["A", "B", "C", "D"]
    assert md.area_assignments["S1"] == "SLAB"
    assert md.joint_loads[0].fz == -5.0
    assert md.groups["Roof"].objects == ["Area:S1"]


def test_schema_version_mismatch_raises():
    with pytest.raises(ValueError, match="schema_version"):
        model_tables_from_dict({"schema_version": 99, "tables": {}})


def test_unknown_table_raises():
    with pytest.raises(ValueError, match="unknown table"):
        model_tables_from_dict({"schema_version": 1, "tables": {"bogus": []}})


def test_read_model_tables(tmp_path):
    path = tmp_path / "model.mt.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "units": {"F": "KN", "L": "m", "T": "C"},
                "tables": _portal_tables(),
            }
        )
    )
    md = read_model_tables(str(path))
    assert sorted(md.nodes) == ["1", "2"]
    assert md.units == {"F": "KN", "L": "m", "T": "C"}


def test_read_tables_csv(tmp_path):
    (tmp_path / "nodes.csv").write_text("id,x,y,z\n1,0,0,0\n2,0,0,3\n")
    (tmp_path / "restraints.csv").write_text("node,dofs\n1,1 1 1 1 1 1\n")
    (tmp_path / "materials.csv").write_text("name,type,E_mod,Fy\nSteel,Steel,2e11,2.5e8\n")
    (tmp_path / "sections.csv").write_text(
        "name,shape,material,A,I33,I22,J\nCOL,I/Wide Flange,Steel,0.01,1e-4,1e-4,1e-6\n"
    )
    (tmp_path / "frames.csv").write_text("id,node_i,node_j,section\n1,1,2,COL\n")
    (tmp_path / "manifest.json").write_text('{"units": {"F": "KN", "L": "m", "T": "C"}}')
    md = read_tables_csv(str(tmp_path))
    assert md.frame_assignments["1"] == "COL"
    assert md.materials["Steel"].E_mod == pytest.approx(2.0e8)
    assert md.nodes["1"].node_tag == 1


# ── Point / area loads and the round-trip exporter ───────────────────


def _full_tables() -> dict:
    """A frame + shell model exercising every load table."""
    return {
        "nodes": [
            {"id": "1", "x": 0.0, "y": 0.0, "z": 0.0},
            {"id": "2", "x": 0.0, "y": 0.0, "z": 3.0},
            {"id": "3", "x": 1.0, "y": 0.0, "z": 0.0},
            {"id": "4", "x": 1.0, "y": 0.0, "z": 3.0},
        ],
        "restraints": [{"node": "1", "dofs": [1, 1, 1, 1, 1, 1]}],
        "materials": [{"name": "Steel", "type": "Steel", "E_mod": 2.0e11, "Fy": 2.5e8}],
        "sections": [
            {"name": "COL", "material": "Steel", "A": 0.01, "I33": 1e-4, "I22": 1e-4, "J": 1e-6}
        ],
        "frames": [{"id": "F1", "node_i": "1", "node_j": "2", "section": "COL"}],
        "areas": [{"id": "S1", "nodes": ["1", "2", "4", "3"], "thickness": 0.15, "section": "COL"}],
        "load_patterns": [{"name": "DEAD", "pattern_type": "Dead", "self_weight_factor": 1.0}],
        "frame_loads": [
            {"pattern": "DEAD", "frame": "F1", "direction": "Gravity", "val_a": 20.0, "val_b": 20.0}
        ],
        "point_loads": [
            {
                "pattern": "DEAD",
                "frame": "F1",
                "direction": "Z",
                "load_type": "Force",
                "value": 10.0,
                "rdist": 0.5,
                "dist": 1.5,
            }
        ],
        "joint_loads": [{"pattern": "DEAD", "node": "2", "fz": -5.0}],
        "area_loads": [{"pattern": "DEAD", "area": "S1", "direction": "Gravity", "value": 1.0}],
        "mass_sources": [{"name": "MS", "elements": True}],
        "groups": [{"name": "Roof", "objects": ["Area:S1"]}],
    }


def test_point_and_area_load_import():
    md = build_model_from_tables(_full_tables(), units={"F": "KN", "L": "m", "T": "C"})
    assert len(md.frame_point_loads) == 1
    assert md.frame_point_loads[0].value == 10.0
    assert len(md.area_uniform_loads) == 1
    assert md.area_uniform_loads[0].value == 1.0


def test_model_tables_round_trip():
    md = build_model_from_tables(_full_tables(), units={"F": "KN", "L": "m", "T": "C"})
    payload = model_tables_to_dict(md)
    md2 = model_tables_from_dict(payload)
    assert sorted(md2.nodes) == sorted(md.nodes)
    assert sorted(md2.frame_elements) == sorted(md.frame_elements)
    assert sorted(md2.area_elements) == sorted(md.area_elements)
    assert md2.frame_assignments == md.frame_assignments
    assert md2.area_assignments == md.area_assignments
    assert len(md2.frame_dist_loads) == len(md.frame_dist_loads)
    assert len(md2.frame_point_loads) == len(md.frame_point_loads)
    assert len(md2.joint_loads) == len(md.joint_loads)
    assert len(md2.area_uniform_loads) == len(md.area_uniform_loads)
    assert md2.mass_sources["MS"].elements is True
    assert md2.groups["Roof"].objects == ["Area:S1"]
    assert md2.materials["Steel"].E_mod == pytest.approx(md.materials["Steel"].E_mod)


def test_write_then_read_model_tables(tmp_path):
    md = build_model_from_tables(_full_tables(), units={"F": "KN", "L": "m", "T": "C"})
    path = tmp_path / "m.json"
    write_model_tables(str(path), md)
    md2 = read_model_tables(str(path))
    assert sorted(md2.nodes) == sorted(md.nodes)
    assert len(md2.frame_point_loads) == 1
    assert len(md2.area_uniform_loads) == 1


def test_export_warns_on_unrepresented_data():
    import warnings as _warnings

    from fea_toolkit.model.model_builder import ModelBuilder
    from fea_toolkit.model.sap_data import ISection

    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", 0.0, 0.0, 3.0)
    b.add_material("Steel", "Steel", E_mod=2.0e11)
    b.add_section(
        ISection(
            name="COL",
            shape="I/Wide Flange",
            material="Steel",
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
    b.add_frame("1", "1", "2", section="COL")
    md = b.build()
    md.added_masses["2"] = 100.0  # outside the editable minimum

    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always")
        model_tables_to_dict(md)
    messages = [str(w.message) for w in caught]
    assert any("flattened" in m for m in messages)  # ISection → base Section
    assert any("added_masses" in m for m in messages)  # unrepresented field


# ── Load cases and combinations ──────────────────────────────────────


def _case_combo_tables() -> dict:
    """A model with load patterns, cases and a combination."""
    return {
        "nodes": [
            {"id": "1", "x": 0.0, "y": 0.0, "z": 0.0},
            {"id": "2", "x": 0.0, "y": 0.0, "z": 3.0},
        ],
        "materials": [{"name": "Steel", "type": "Steel", "E_mod": 2.0e11}],
        "sections": [
            {"name": "COL", "material": "Steel", "A": 0.01, "I33": 1e-4, "I22": 1e-4, "J": 1e-6}
        ],
        "frames": [{"id": "F1", "node_i": "1", "node_j": "2", "section": "COL"}],
        "load_patterns": [
            {"name": "DEAD", "pattern_type": "Dead", "self_weight_factor": 1.0},
            {"name": "LIVE", "pattern_type": "Live"},
        ],
        "load_cases": [
            {
                "case_name": "D",
                "case_type": "LinStatic",
                "design_type": "DEAD",
                "assignments": {"DEAD": 1.0},
            },
            {
                "case_name": "L",
                "case_type": "LinStatic",
                "design_type": "LIVE",
                "assignments": {"LIVE": 1.0},
            },
        ],
        "load_combinations": [{"name": "ULS", "combo_type": "Linear Add"}],
        "load_combination_entries": [
            {"combination": "ULS", "ref": "D", "factor": 1.2},
            {"combination": "ULS", "ref": "L", "factor": 1.6},
        ],
    }


def test_load_cases_and_combinations_import():
    md = build_model_from_tables(_case_combo_tables())
    assert set(md.load_cases) == {"D", "L"}
    assert md.load_cases["D"].case_type == "LinStatic"
    assert patterns_from_case(md.load_cases["D"]) == {"DEAD": 1.0}
    combo = md.load_combinations["ULS"]
    assert combo.combo_type == "Linear Add"
    assert [(e.name, e.factor, e.kind) for e in combo.entries] == [
        ("D", 1.2, "case"),
        ("L", 1.6, "case"),
    ]


def test_case_combo_round_trip():
    md = build_model_from_tables(_case_combo_tables())
    md2 = model_tables_from_dict(model_tables_to_dict(md))
    assert set(md2.load_cases) == {"D", "L"}
    assert patterns_from_case(md2.load_cases["D"]) == {"DEAD": 1.0}
    combo = md2.load_combinations["ULS"]
    assert [(e.name, e.factor, e.kind) for e in combo.entries] == [
        ("D", 1.2, "case"),
        ("L", 1.6, "case"),
    ]


def test_nested_combination_entry_kind_is_resolved():
    tables = _case_combo_tables()
    tables["load_combinations"] = [
        {"name": "ULS", "combo_type": "Linear Add"},
        {"name": "SERVICE", "combo_type": "Linear Add"},
    ]
    tables["load_combination_entries"] = [
        {"combination": "ULS", "ref": "D", "factor": 1.2},
        {"combination": "ULS", "ref": "L", "factor": 1.6},
        {"combination": "SERVICE", "ref": "ULS", "factor": 1.0},
    ]
    md = build_model_from_tables(tables)
    assert md.load_combinations["SERVICE"].entries[0].kind == "combo"
    # Round-trip preserves the resolved kind.
    md2 = model_tables_from_dict(model_tables_to_dict(md))
    assert md2.load_combinations["SERVICE"].entries[0].kind == "combo"
