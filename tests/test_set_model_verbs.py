"""Tests for the ``set_*`` modelling verbs (Selection-scoped nonlinear choices).

Verifies that each verb records a
:class:`~fea_toolkit.model.sap_data.ModellingOverride` on a *copy* of the working
model (never the caller's), and that the Preprocessor resolves the records at
mesh time — the member choices become selection groups feeding
``frame_element_properties``, and ``set_joint_model`` scopes which RC joints get
the native 13-spring model.  Pure preprocessing; no OpenSees model involved.
"""

import pytest

from fea_toolkit.io.model_codec import json_to_model, model_to_json
from fea_toolkit.model.sap_data import (
    ConcreteRectangularSection,
    FrameElement,
    LoadPattern,
    Material,
    ModellingOverride,
    Node,
    SAPModelData,
)
from fea_toolkit.model.selection import Selection
from fea_toolkit.opensees.preprocessor import preprocess_model
from fea_toolkit.workflow.steps import Step, StepContext
from fea_toolkit.workflow.verbs.set_models import (
    run_set_element_formulation,
    run_set_hinge_model,
    run_set_joint_model,
    run_set_material_model,
)

UNITS = {"F": "N", "L": "m", "T": "C"}

#: A minimal MCFT shear-panel envelope (SI Pa / distortion) for the Pinching4 tiers.
_SHEAR_PANEL = {
    "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
    "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
}


def _rc_frame() -> SAPModelData:
    """A one-joint RC frame: two columns and two beams meeting at node 2."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 0.0, 0.0, 3.0),  # joint
        "3": Node("3", 3, 0.0, 0.0, 6.0),
        "4": Node("4", 4, -3.0, 0.0, 3.0),
        "5": Node("5", 5, 3.0, 0.0, 3.0),
    }
    materials = {
        "CONC": Material("CONC", "Concrete", Fc=30.0e6, E_mod=3.0e10),
        "REBAR": Material("REBAR", "Rebar", Fy=500.0e6, Fu=660.0e6, E_mod=200.0e9),
    }
    sections = {
        "RC_COL": ConcreteRectangularSection(
            name="RC_COL",
            shape="Rectangular",
            material="CONC",
            depth=0.4,
            bf=0.4,
            cover=0.04,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.02,
            bot_bar_dia=0.02,
            rebar_material="REBAR",
        ),
        "RC_BM": ConcreteRectangularSection(
            name="RC_BM",
            shape="Rectangular",
            material="CONC",
            depth=0.5,
            bf=0.3,
            cover=0.04,
            top_bars=3,
            bot_bars=2,
            top_bar_dia=0.016,
            bot_bar_dia=0.016,
            rebar_material="REBAR",
        ),
    }
    frame_elements = {
        "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
        "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
        "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="4", node_j="2"),
        "b2": FrameElement(elem_id="b2", elem_tag=4, node_i="2", node_j="5"),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={},
        materials=materials,
        sections=sections,
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments={"c1": "RC_COL", "c2": "RC_COL", "b1": "RC_BM", "b2": "RC_BM"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
        frame_dist_loads=[],
        joint_loads=[],
        units=UNITS,
    )


def _two_storey_frame() -> SAPModelData:
    """Two two-column interior joints (node 2 and node 3), one bay each storey."""
    md = _rc_frame()
    md.nodes.update(
        {
            "3": Node("3", 3, 0.0, 0.0, 6.0),
            "6": Node("6", 6, -3.0, 0.0, 6.0),
            "7": Node("7", 7, 3.0, 0.0, 6.0),
            "8": Node("8", 8, 0.0, 0.0, 9.0),
        }
    )
    md.frame_elements["c3"] = FrameElement(elem_id="c3", elem_tag=5, node_i="3", node_j="8")
    md.frame_elements["b3"] = FrameElement(elem_id="b3", elem_tag=6, node_i="6", node_j="3")
    md.frame_elements["b4"] = FrameElement(elem_id="b4", elem_tag=7, node_i="3", node_j="7")
    md.frame_assignments["c3"] = "RC_COL"
    md.frame_assignments["b3"] = "RC_BM"
    md.frame_assignments["b4"] = "RC_BM"
    return md


# ── Recording (the verb surface) ───────────────────────────────────────────


def test_set_joint_model_records_override_on_a_copy():
    md = _rc_frame()
    ctx = StepContext(md)
    step = Step(
        "set_joint_model",
        selection=Selection(node_ids=["2"]),
        params={"tier": "lowes_altoontash", "bond": "weak"},
    )
    result = run_set_joint_model(ctx, step)
    assert result[0].kind == "model"
    # The caller's model is untouched; the context carries the edited copy.
    assert md.modelling_overrides == []
    assert ctx.model_data is not md
    assert ctx.model_data.modelling_overrides == [
        ModellingOverride(
            kind="joint_model",
            params={"tier": "lowes_altoontash", "bond": "weak", "bars": {}},
            selection="node=2",
        )
    ]


def test_set_element_formulation_records_override():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_element_formulation(
        ctx,
        Step(
            "set_element_formulation",
            selection=Selection(sections=["RC_COL"]),
            params={"element_type": "forceBeamColumn", "num_int_pts": 5},
        ),
    )
    ov = ctx.model_data.modelling_overrides[0]
    assert ov.kind == "element_formulation"
    assert ov.selection == "section=RC_COL"
    assert ov.params["element_type"] == "forceBeamColumn"
    assert ov.params["num_int_pts"] == 5


# ── set_joint_model resolution ─────────────────────────────────────────────


def test_set_joint_model_enables_joint_without_global_config():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_joint_model(ctx, Step("set_joint_model", selection=Selection(node_ids=["2"])))
    # No global ``joint_model`` config — the override alone gates the joint.
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    assert "2" in mm.rc_joints


def test_set_joint_model_scoped_to_selected_joint():
    md = _two_storey_frame()
    ctx = StepContext(md)
    run_set_joint_model(ctx, Step("set_joint_model", selection=Selection(node_ids=["2"])))
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    assert set(mm.rc_joints) == {"2"}  # node 3 is not selected, not modelled


def test_set_joint_model_rigid_tier_applies_end_zones():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_joint_model(
        ctx, Step("set_joint_model", selection=Selection(node_ids=["2"]), params={"tier": "rigid"})
    )
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    # The rigid tier emits no joint element, but applies Level-1 end zones at
    # the selected joint (0.5 factor × the 0.5 m beam depth).
    assert mm.rc_joints == {}
    assert mm.frame_end_offsets["c1"].end_j == pytest.approx(0.25)
    assert mm.frame_end_offsets["c1"].end_i == 0.0


def test_set_joint_model_shear_panel_tier_sets_spec_tier():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_joint_model(
        ctx,
        Step(
            "set_joint_model", selection=Selection(node_ids=["2"]), params={"tier": "shear_panel"}
        ),
    )
    mm = preprocess_model(
        ctx.model_data, {"split_elements": False, "joint_shear_panel": _SHEAR_PANEL}
    )
    assert mm.rc_joints["2"].tier == "shear_panel"


def test_set_joint_model_bars_and_bond_override():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_joint_model(
        ctx,
        Step(
            "set_joint_model",
            selection=Selection(node_ids=["2"]),
            params={"bond": "weak", "bars": {"column": {"nbars": 8, "dbar": 0.025}}},
        ),
    )
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    spec = mm.rc_joints["2"]
    assert spec.bond == "weak"
    assert spec.column.nbars == 8
    assert spec.column.dbar == pytest.approx(0.025)


# ── Member-choice resolution (frame_element_properties) ───────────────────


def test_set_element_formulation_scopes_members():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_element_formulation(
        ctx,
        Step(
            "set_element_formulation",
            selection=Selection(sections=["RC_COL"]),
            params={"element_type": "forceBeamColumn", "num_int_pts": 5},
        ),
    )
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    assert mm.frame_element_properties["c1"].element_type == "forceBeamColumn"
    assert mm.frame_element_properties["c1"].num_integration_points == 5
    # Beams fall back to the role default, not the column override (an unset
    # ``element_type`` stays ``None``; the builder applies the global default).
    assert mm.frame_element_properties["b1"].element_type is None


def test_set_material_model_scopes_members():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_material_model(
        ctx,
        Step(
            "set_material_model",
            selection=Selection(sections=["RC_COL"]),
            params={"material_strategy": "fiber_rc"},
        ),
    )
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    assert mm.frame_element_properties["c1"].material_strategy == "fiber_rc"
    assert mm.frame_element_properties["b1"].material_strategy is None


def test_set_hinge_model_scopes_members():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_hinge_model(
        ctx,
        Step(
            "set_hinge_model",
            selection=Selection(sections=["RC_COL"]),
            params={"hinge_params": {"lpI": 0.15, "lpJ": 0.15}},
        ),
    )
    mm = preprocess_model(ctx.model_data, {"split_elements": False})
    assert mm.frame_element_properties["c1"].hinge_params == {"lpI": 0.15, "lpJ": 0.15}
    assert mm.frame_element_properties["b1"].hinge_params is None


# ── Codec round-trip ───────────────────────────────────────────────────────


def test_modelling_overrides_codec_round_trip():
    md = _rc_frame()
    ctx = StepContext(md)
    run_set_joint_model(
        ctx, Step("set_joint_model", selection=Selection(node_ids=["2"]), params={"bond": "weak"})
    )
    clone = json_to_model(model_to_json(ctx.model_data), cls=SAPModelData)
    assert clone.modelling_overrides == ctx.model_data.modelling_overrides
