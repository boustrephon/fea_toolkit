"""Tests for the tabular model importer (``io/table_import.py``).

The importer is OpenSees-free; these tests exercise column mapping, SI-vs-model
unit scaling, reference validation, the JSON bundle and the CSV-directory form.
"""

import json

import pytest

from fea_toolkit.io import (
    build_model_from_tables,
    model_tables_from_dict,
    read_model_tables,
    read_tables_csv,
)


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
