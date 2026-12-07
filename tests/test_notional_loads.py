"""The ``notional_loads`` verb and ``storey_gravity_loads`` — AISC 360-16 §C2.2b.

Pure model editing (no OpenSees): the verb tallies each storey's gravity and
emits ``Nᵢ = 0.002·α·Yᵢ`` as lateral joint loads.
"""

import pytest

from fea_toolkit.model.sap_data import (
    FrameElement,
    JointLoad,
    Material,
    Node,
    SAPModelData,
    Section,
)
from fea_toolkit.model.self_weight import storey_gravity_loads
from fea_toolkit.workflow import Recipe, Step, run_recipe


def _two_storey_model() -> SAPModelData:
    """Two storeys: base (z=0), floor (z=3), roof (z=6); one column per storey.

    Each column weighs ``A·unit_weight·L = 0.01·1000·3 = 30``, split half to each
    end node, plus a ``−60`` downward joint load at the floor — so the storey
    gravity is 15 (base) / 90 (floor) / 15 (roof).
    """
    return SAPModelData(
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 0.0, 0.0, 6.0),
        },
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=2.0e11, unit_weight=1000.0)},
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="STEEL",
                A=0.01,
                I33=2.0,
                I22=1.0,
                J=0.5,
            )
        },
        frame_elements={
            "1": FrameElement("1", 1, "1", "2"),
            "2": FrameElement("2", 2, "2", "3"),
        },
        area_elements={},
        frame_assignments={"1": "COL", "2": "COL"},
        area_assignments={},
        joint_loads=[JointLoad(pattern="DEAD", node_id="2", fz=-60.0)],
        groups={},
        frame_auto_mesh={},
    )


def test_storey_gravity_tallies_self_weight_and_joint_gravity():
    rows = storey_gravity_loads(_two_storey_model())
    assert [(e, round(g, 9)) for e, g, _ in rows] == [
        (0.0, 15.0),
        (3.0, 90.0),
        (6.0, 15.0),
    ]
    assert [sorted(ids) for _, _, ids in rows] == [["1"], ["2"], ["3"]]


def test_notional_loads_push_x_and_skip_the_base():
    run = run_recipe(
        Recipe(steps=[Step("notional_loads", None, {"direction": "+X"})]),
        _two_storey_model(),
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    by_node = {jl.node_id: jl.fx for jl in loads}
    # Base skipped; floor 0.002·90, roof 0.002·15, in +X.
    assert by_node == {"2": pytest.approx(0.002 * 90.0), "3": pytest.approx(0.002 * 15.0)}
    assert all(jl.fy == 0.0 for jl in loads)


def test_notional_loads_respect_the_asd_factor_and_minus_direction():
    run = run_recipe(
        Recipe(steps=[Step("notional_loads", None, {"alpha": 1.6, "direction": "-Y"})]),
        _two_storey_model(),
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    by_node = {jl.node_id: jl.fy for jl in loads}
    assert by_node["2"] == pytest.approx(-0.002 * 1.6 * 90.0)
    assert by_node["3"] == pytest.approx(-0.002 * 1.6 * 15.0)


def test_unknown_direction_raises():
    from fea_toolkit.workflow.steps import StepError

    with pytest.raises(StepError, match="direction"):
        run_recipe(
            Recipe(steps=[Step("notional_loads", None, {"direction": "+Z"})]), _two_storey_model()
        )


def test_notional_loads_registers_its_pattern_with_zero_self_weight():
    run = run_recipe(
        Recipe(steps=[Step("notional_loads", None, {"direction": "+X"})]),
        _two_storey_model(),
    )
    patterns = run.results[0].payload.load_patterns
    assert "Notional +X" in patterns
    assert patterns["Notional +X"].self_weight_factor == 0.0


def test_the_callers_model_is_never_mutated():
    model = _two_storey_model()
    run_recipe(Recipe(steps=[Step("notional_loads", None, {})]), model)
    assert [jl.pattern for jl in model.joint_loads] == ["DEAD"]
