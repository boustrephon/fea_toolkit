"""Tests for the model-authoring editing verbs (``workflow/verbs/model_edits.py``
and the ``new_model`` / ``import_tables`` document verbs).

These exercise the verbs directly through a ``StepContext``, asserting the
id-stability contract (the caller's model is never mutated, duplicate ids raise,
tags continue) and the document-reset behaviour.
"""

import json

import pytest

from fea_toolkit.model.model_builder import ModelBuilder
from fea_toolkit.model.sap_data import FrameDistributedLoad, SAPModelData, Section
from fea_toolkit.model.selection import Selection
from fea_toolkit.workflow.steps import Step, StepContext
from fea_toolkit.workflow.verbs.import_tables import run_import_tables
from fea_toolkit.workflow.verbs.model_edits import (
    run_add_frames,
    run_add_loads,
    run_add_nodes,
    run_assign_section,
    run_remove_frames,
)
from fea_toolkit.workflow.verbs.new_model import run_new_model


def _column() -> SAPModelData:
    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", 0.0, 0.0, 3.0)
    b.add_material("Steel", "Steel", E_mod=2.0e11, si=True)
    b.add_section(
        Section(
            name="COL", shape="I/Wide Flange", material="Steel", A=0.01, I33=1e-4, I22=1e-4, J=1e-6
        )
    )
    b.add_frame("1", "1", "2", section="COL")
    b.add_load_pattern("DEAD", "Dead", self_weight_factor=1)
    return b.build()


def _ctx(md):
    return StepContext(model_data=md)


# ── new_model / import_tables (document verbs) ───────────────────────


def test_new_model_replaces_document():
    ctx = StepContext(model_data=_column())
    ctx.named_selections["stale"] = object()
    result = run_new_model(
        ctx, Step("new_model", params={"units": {"F": "KN", "L": "m", "T": "C"}})
    )
    assert ctx.model_data.units == {"F": "KN", "L": "m", "T": "C"}
    assert ctx.model_data.nodes == {}
    assert ctx.model is None
    assert ctx.named_selections == {}
    assert result[0].kind == "model"


def test_import_tables_replaces_document(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "units": {"F": "KN", "L": "m", "T": "C"},
                "tables": {"nodes": [{"id": "1", "x": 0.0, "y": 0.0, "z": 0.0}]},
            }
        )
    )
    ctx = StepContext(model_data=_column())
    run_import_tables(ctx, Step("import_tables", params={"path": str(path)}))
    assert sorted(ctx.model_data.nodes) == ["1"]
    assert ctx.model is None


# ── Editing verbs (id-stability + copy-on-write) ─────────────────────


def test_add_nodes_is_id_stable_and_does_not_mutate_caller():
    md = _column()
    ctx = _ctx(md)
    run_add_nodes(
        ctx, Step("add_nodes", params={"node_rows": [{"id": "3", "x": 1.0, "y": 0.0, "z": 3.0}]})
    )
    assert "3" in ctx.model_data.nodes
    assert "3" not in md.nodes  # caller's model untouched
    assert ctx.model_data.nodes["3"].node_tag == 3  # continues from max tag 2


def test_add_nodes_duplicate_raises():
    ctx = _ctx(_column())
    with pytest.raises(ValueError, match="already exists"):
        run_add_nodes(
            ctx,
            Step("add_nodes", params={"node_rows": [{"id": "1", "x": 0.0, "y": 0.0, "z": 9.0}]}),
        )


def test_add_frames_assigns_section():
    md = _column()
    ctx = _ctx(md)
    run_add_frames(
        ctx,
        Step(
            "add_frames",
            params={"frames": [{"id": "2", "node_i": "1", "node_j": "2", "section": "COL"}]},
        ),
    )
    assert "2" in ctx.model_data.frame_elements
    assert "2" not in md.frame_elements
    assert ctx.model_data.frame_assignments["2"] == "COL"
    assert ctx.model_data.frame_elements["2"].elem_tag == 2


def test_assign_section_scopes_to_selection():
    md = _column()
    md.sections["NEW"] = Section(
        name="NEW", shape="Rectangular", material="Steel", A=0.01, I33=1e-4, I22=1e-4, J=1e-6
    )
    ctx = _ctx(md)
    run_assign_section(
        ctx,
        Step(
            "assign_section",
            selection=Selection(element_types=["Frame"]),
            params={"section_name": "NEW"},
        ),
    )
    assert ctx.model_data.frame_assignments["1"] == "NEW"


def test_assign_section_unknown_section_raises():
    ctx = _ctx(_column())
    with pytest.raises(ValueError, match="unknown section"):
        run_assign_section(
            ctx,
            Step(
                "assign_section",
                selection=Selection(element_types=["Frame"]),
                params={"section_name": "MISSING"},
            ),
        )


def test_add_loads():
    ctx = _ctx(_column())
    run_add_loads(
        ctx,
        Step(
            "add_loads",
            params={
                "frame_loads": [
                    {
                        "pattern": "DEAD",
                        "frame": "1",
                        "direction": "Gravity",
                        "val_a": 20.0,
                        "val_b": 20.0,
                    }
                ],
                "joint_loads": [{"pattern": "DEAD", "node": "2", "fz": -5.0}],
            },
        ),
    )
    assert len(ctx.model_data.frame_dist_loads) == 1
    assert ctx.model_data.joint_loads[0].fz == -5.0


def test_remove_frames_drops_their_loads():
    md = _column()
    md.frame_dist_loads.append(
        FrameDistributedLoad(
            pattern="DEAD",
            frame_id="1",
            direction="Gravity",
            load_type="Force",
            shape="Uniform",
            val_a=20.0,
            val_b=20.0,
            rdist_a=0.0,
            rdist_b=1.0,
            dist_a=0.0,
            dist_b=3.0,
        )
    )
    ctx = _ctx(md)
    run_remove_frames(ctx, Step("remove_frames", selection=Selection(element_types=["Frame"])))
    assert ctx.model_data.frame_elements == {}
    assert ctx.model_data.frame_dist_loads == []
    assert "1" in md.frame_elements  # caller's model untouched


# ── Recipe integration ───────────────────────────────────────────────


def test_recipe_new_model_then_add_then_mesh():
    from fea_toolkit.workflow import Recipe, run_recipe

    recipe = Recipe(name="build")
    recipe.add("new_model", params={"units": {"F": "KN", "L": "m", "T": "C"}})
    recipe.add(
        "add_nodes",
        params={
            "node_rows": [
                {"id": "1", "x": 0.0, "y": 0.0, "z": 0.0},
                {"id": "2", "x": 0.0, "y": 0.0, "z": 3.0},
            ]
        },
    )
    recipe.add("add_frames", params={"frames": [{"id": "1", "node_i": "1", "node_j": "2"}]})
    run = run_recipe(recipe, _column(), log=lambda _msg: None)
    md = run.document.model_data
    assert sorted(md.nodes) == ["1", "2"]
    assert "1" in md.frame_elements
    assert run.document_reset is True
