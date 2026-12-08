"""The ``notional_loads`` verb and ``storey_gravity_loads`` — AISC 360-16 §C2.2b.

Pure model editing (no OpenSees): the verb tallies each storey's gravity and
emits ``Nᵢ = 0.002·α·Yᵢ`` as lateral joint loads.
"""

import pytest

from fea_toolkit.model.sap_data import (
    FrameElement,
    JointLoad,
    LoadPattern,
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
    assert [(e, round(g, 9)) for e, g, _ids, _w in rows] == [
        (0.0, 15.0),
        (3.0, 90.0),
        (6.0, 15.0),
    ]
    assert [sorted(ids) for _, _, ids, _w in rows] == [["1"], ["2"], ["3"]]


def test_storey_gravity_returns_per_node_contributions():
    """Each level reports its per-node gravity share, for weighted placement."""
    model = SAPModelData(
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 6.0, 0.0, 3.0),
        },
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=2.0e11, unit_weight=0.0)},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        joint_loads=[
            JointLoad(pattern="DEAD", node_id="2", fz=-90.0),
            JointLoad(pattern="DEAD", node_id="3", fz=-30.0),
        ],
        groups={},
        frame_auto_mesh={},
    )
    floor = next(r for r in storey_gravity_loads(model) if r[0] == 3.0)
    _elev, total, node_ids, node_gravity = floor
    assert total == pytest.approx(120.0)
    assert sorted(node_ids) == ["2", "3"]
    assert node_gravity == {"2": pytest.approx(90.0), "3": pytest.approx(30.0)}


def test_notional_loads_weighted_by_gravity_contribution():
    """The notional load is placed proportionally to each node's gravity."""
    model = SAPModelData(
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 6.0, 0.0, 3.0),
        },
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=2.0e11, unit_weight=0.0)},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        joint_loads=[
            JointLoad(pattern="DEAD", node_id="2", fz=-90.0),
            JointLoad(pattern="DEAD", node_id="3", fz=-30.0),
        ],
        groups={},
        frame_auto_mesh={},
    )
    run = run_recipe(
        Recipe(steps=[Step("notional_loads", None, {"direction": "+X"})]),
        model,
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    by_node = {jl.node_id: jl.fx for jl in loads}
    # Floor gravity 120 → N = 0.002·120, split 90:30 → 0.002·90 : 0.002·30.
    assert by_node == {"2": pytest.approx(0.002 * 90.0), "3": pytest.approx(0.002 * 30.0)}
    assert all(jl.fy == 0.0 for jl in loads)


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


def _two_column_model() -> SAPModelData:
    """Two parallel columns A (nodes 1→2) and B (nodes 3→4), base→top z=3.

    Each column weighs ``A·unit_weight·L = 0.01·1000·3 = 30``, split half to
    each end node (15 each).
    """
    return SAPModelData(
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 4.0, 0.0, 0.0),
            "4": Node("4", 4, 4.0, 0.0, 3.0),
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
            "A": FrameElement("A", 1, "1", "2"),
            "B": FrameElement("B", 2, "3", "4"),
        },
        area_elements={},
        frame_assignments={"A": "COL", "B": "COL"},
        area_assignments={},
        joint_loads=[],
        groups={},
        frame_auto_mesh={},
    )


def test_notional_loads_floor_only_selection_keeps_the_floor():
    """Selecting only node "2" still places the floor notional load (0.12 +X).

    The base is excluded by elevation, not by position in the gravity list, so a
    selection that omits the base must not also skip the selected floor.
    """
    from fea_toolkit.model.selection import Selection

    run = run_recipe(
        Recipe(
            steps=[
                Step(
                    "notional_loads",
                    Selection(element_types=["Node"], node_ids=["2"]),
                    {"direction": "+X"},
                )
            ]
        ),
        _two_storey_model(),
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    by_node = {jl.node_id: jl.fx for jl in loads}
    # Only the floor (node "2"), whose gravity is the 60 downward joint load.
    assert by_node == {"2": pytest.approx(0.002 * 60.0)}
    assert all(jl.fy == 0.0 for jl in loads)


def test_notional_loads_column_selection_does_not_touch_other_columns():
    """A frame-only selection of column A assigns loads to A's nodes, never B's."""
    from fea_toolkit.model.selection import Selection

    run = run_recipe(
        Recipe(
            steps=[
                Step(
                    "notional_loads",
                    Selection(element_types=["Frame"], element_ids=["A"]),
                    {"direction": "+X"},
                )
            ]
        ),
        _two_column_model(),
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    node_ids = {jl.node_id for jl in loads}
    # Column A's top node (gravity 15) only — B's nodes (3/4) are untouched.
    assert node_ids == {"2"}


def _dead_live_model() -> SAPModelData:
    """Two storeys with DEAD self-weight + joint load, and a LIVE joint load.

    Columns weigh ``0.01·1000·3 = 30`` each (15 to each end), so self-weight is
    base 15 / floor 30 / roof 15.  A ``−60`` DEAD joint load and a ``−40`` LIVE
    joint load sit at the floor, so DEAD is 15/90/15 and LIVE is 0/40/0.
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
        joint_loads=[
            JointLoad(pattern="DEAD", node_id="2", fz=-60.0),
            JointLoad(pattern="LIVE", node_id="2", fz=-40.0),
        ],
        load_patterns={
            "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1.0),
            "LIVE": LoadPattern(name="LIVE", pattern_type="Live", self_weight_factor=0.0),
        },
        groups={},
        frame_auto_mesh={},
    )


def test_storey_gravity_splits_by_source_pattern():
    """``pattern`` restricts the tally; frame self-weight stays with DEAD."""
    dead = {e: g for e, g, *_ in storey_gravity_loads(_dead_live_model(), pattern="DEAD")}
    live = {e: g for e, g, *_ in storey_gravity_loads(_dead_live_model(), pattern="LIVE")}
    merged = {e: g for e, g, *_ in storey_gravity_loads(_dead_live_model())}
    assert dead == {0.0: 15.0, 3.0: 90.0, 6.0: 15.0}
    assert live == {0.0: 0.0, 3.0: 40.0, 6.0: 0.0}
    assert merged == {0.0: 15.0, 3.0: 130.0, 6.0: 15.0}
    for elev, value in merged.items():
        assert value == pytest.approx(dead[elev] + live[elev])


def test_storey_gravity_unknown_pattern_carries_no_self_weight():
    """A pattern absent from ``load_patterns`` tallies nothing (no self-weight leak)."""
    rows = storey_gravity_loads(_dead_live_model(), pattern="WIND")
    assert [(e, g) for e, g, *_ in rows] == [(0.0, 0.0), (3.0, 0.0), (6.0, 0.0)]


def test_storey_gravity_applies_authored_self_weight_multiplier():
    """A partial ``self_weight_factor`` scales frame self-weight, not joint loads."""
    model = _dead_live_model()
    model.load_patterns["DEAD"].self_weight_factor = 0.5
    dead = {e: g for e, g, *_ in storey_gravity_loads(model, pattern="DEAD")}
    # Frame self-weight halves (30 → 15 per column, 7.5 to each end); the −60
    # DEAD joint load at the floor is unaffected by the multiplier.
    assert dead == {0.0: 7.5, 3.0: 75.0, 6.0: 7.5}


def test_notional_loads_source_pattern_filters_the_tally():
    """``source_pattern="LIVE"`` emits notional loads from LIVE gravity only."""
    run = run_recipe(
        Recipe(steps=[Step("notional_loads", None, {"direction": "+X", "source_pattern": "LIVE"})]),
        _dead_live_model(),
    )
    loads = [jl for jl in run.results[0].payload.joint_loads if jl.pattern.startswith("Notional")]
    by_node = {jl.node_id: jl.fx for jl in loads}
    # LIVE gravity is 40 at the floor only; base/roof are zero (skipped).
    assert by_node == {"2": pytest.approx(0.002 * 40.0)}


def test_notional_loads_unknown_source_pattern_raises():
    """A typo'd source pattern fails loudly, never silently (zero notional loads)."""
    from fea_toolkit.workflow.steps import StepError

    with pytest.raises(StepError, match="source_pattern"):
        run_recipe(
            Recipe(
                steps=[Step("notional_loads", None, {"direction": "+X", "source_pattern": "WIND"})]
            ),
            _dead_live_model(),
        )
