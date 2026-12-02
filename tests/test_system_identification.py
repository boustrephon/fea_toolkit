"""Unit tests for the solver-free structural-system identification."""

from fea_toolkit.model.sap_data import (
    AreaElement,
    Constraint,
    FrameElement,
    LoadCase,
    LoadPattern,
    Material,
    Node,
    PipeSection,
    Restraint,
    SAPModelData,
    Section,
    ShellSection,
)
from fea_toolkit.model.system_identification import identify_systems


def _steel() -> Material:
    return Material(name="Steel", type="Steel", unit_weight=7850.0)


def _concrete() -> Material:
    return Material(name="Concrete", type="Concrete", unit_weight=2500.0)


def _column(sec: str = "COL") -> Section:
    return Section(name=sec, shape="I/Wide Flange", material="Steel", A=0.01)


def _brace_section() -> PipeSection:
    return PipeSection(name="BRACE", shape="Pipe", material="Steel", A=0.001, od=0.1, t=0.005)


def _braced_frame() -> SAPModelData:
    """Single-storey braced frame: 2 columns, a top beam, one diagonal brace."""
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=3.0),
        "4": Node(node_id="4", node_tag=4, x=4.0, y=0.0, z=3.0),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1]), "2": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": _steel()},
        sections={"COL": _column(), "BRACE": _brace_section()},
        frame_elements={
            "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="3"),
            "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="4"),
            "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="3", node_j="4"),
            "x1": FrameElement(elem_id="x1", elem_tag=4, node_i="1", node_j="4"),
        },
        area_elements={},
        frame_assignments={"c1": "COL", "c2": "COL", "b1": "COL", "x1": "BRACE"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )


def _moment_frame() -> SAPModelData:
    """Single-storey moment frame (no braces, no walls)."""
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=3.0),
        "4": Node(node_id="4", node_tag=4, x=4.0, y=0.0, z=3.0),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1]), "2": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": _steel()},
        sections={"COL": _column()},
        frame_elements={
            "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="3"),
            "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="4"),
            "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="3", node_j="4"),
        },
        area_elements={},
        frame_assignments={"c1": "COL", "c2": "COL", "b1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )


def _wall_building() -> SAPModelData:
    """One vertical wall shell plus a horizontal roof slab."""
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=4.0, y=0.0, z=3.0),
        "4": Node(node_id="4", node_tag=4, x=0.0, y=0.0, z=3.0),
        "5": Node(node_id="5", node_tag=5, x=0.0, y=4.0, z=3.0),
        "6": Node(node_id="6", node_tag=6, x=4.0, y=4.0, z=3.0),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"Concrete": _concrete()},
        sections={
            "WALL": ShellSection(name="WALL", shape="Shell", material="Concrete", thickness=0.2),
            "SLAB": ShellSection(name="SLAB", shape="Shell", material="Concrete", thickness=0.2),
        },
        frame_elements={},
        area_elements={
            "w1": AreaElement(area_id="w1", area_tag=1, node_ids=["1", "2", "3", "4"]),
            "s1": AreaElement(area_id="s1", area_tag=2, node_ids=["3", "4", "6", "5"]),
        },
        frame_assignments={},
        area_assignments={"w1": "WALL", "s1": "SLAB"},
        groups={},
        frame_auto_mesh={},
    )


def test_braced_frame_is_identified():
    report = identify_systems(_braced_frame())
    assert report.lateral.kind == "braced_frame"
    assert report.lateral.has_braces is True
    assert report.lateral.has_walls is False
    assert report.lateral.brace_count == 1
    assert report.lateral.column_count == 2
    assert report.lateral.beam_count == 1


def test_moment_frame_is_identified():
    report = identify_systems(_moment_frame())
    assert report.lateral.kind == "moment_frame"
    assert report.lateral.has_moment_frames is True
    assert report.lateral.has_braces is False
    assert report.lateral.has_walls is False


def test_wall_building_is_identified():
    report = identify_systems(_wall_building())
    assert report.lateral.kind == "wall"
    assert report.lateral.has_walls is True
    assert report.lateral.wall_count == 1
    assert report.gravity.has_diaphragm is True
    assert report.gravity.diaphragm_kind == "shell"
    assert report.gravity.slab_count == 1


def test_materials_and_principal():
    report = identify_systems(_braced_frame())
    assert report.principal_material == "Steel"
    assert len(report.materials) == 1
    assert report.materials[0].share == 1.0


def test_orientation_mix():
    report = identify_systems(_braced_frame())
    frames = report.orientation.frames
    assert frames["vertical"].count == 2  # two columns
    assert frames["horizontal"].count == 1  # the beam
    assert frames["inclined"].count == 1  # the brace


def test_orientation_walls_are_vertical():
    report = identify_systems(_wall_building())
    areas = report.orientation.areas
    assert areas["vertical"].count == 1  # the wall
    assert areas["horizontal"].count == 1  # the slab


def test_rigid_diaphragm_constraint_detected():
    model = _moment_frame()
    model.constraints = {
        "D1": Constraint(name="D1", constraint_type="DIAPHRAGM", constraint_data={"Axis": "Z"})
    }
    model.constraint_assignments = {"3": "D1", "4": "D1"}
    report = identify_systems(model)
    assert report.gravity.diaphragm_kind == "rigid_constraint"
    assert report.gravity.rigid_constraint_count == 1


def test_load_case_families():
    model = _moment_frame()
    model.load_cases = {
        "DEAD": LoadCase(
            case_name="DEAD",
            case_type="LinStatic",
            design_type_option="Prog Det",
            design_type="DEAD",
            design_action_option="Prog Det",
            design_action="Non-Composite",
        ),
        "WIND X": LoadCase(
            case_name="WIND X",
            case_type="LinStatic",
            design_type_option="Prog Det",
            design_type="WIND",
            design_action_option="Prog Det",
            design_action="Non-Composite",
        ),
        "MODAL": LoadCase(
            case_name="MODAL",
            case_type="LinModal",
            design_type_option="Prog Det",
            design_type="MODAL",
            design_action_option="Prog Det",
            design_action="Non-Composite",
        ),
    }
    model.load_patterns = {"DEAD": LoadPattern(name="DEAD", pattern_type="Dead")}
    report = identify_systems(model)
    families = {f.family: f.case_names for f in report.load_case_families}
    assert families["gravity"] == ["DEAD"]
    assert families["lateral"] == ["WIND X"]
    assert families["modal"] == ["MODAL"]


def test_empty_model_reports_none():
    model = _moment_frame()
    model.frame_elements = {}
    report = identify_systems(model)
    assert report.lateral.kind == "none"
    assert report.principal_material == ""


def test_format_solver_confirmation():
    from fea_toolkit.model.system_identification import format_solver_confirmation

    analysis = {
        "ok": True,
        "periods": [1.0, 0.5],
        "mass_participation": [
            {"mode": 1, "period": 1.0, "mx": 80.0, "my": 5.0},
            {"mode": 2, "period": 0.5, "mx": 10.0, "my": 85.0},
        ],
        "mass_source": {"total_mass": 100.0, "total_weight": 981.0},
        "static": {"summed_reactions": {"fx": 0.0, "fy": 0.0, "fz": 981.0}},
        "load_verification": [{"Load Pattern": "DEAD"}],
    }
    text = format_solver_confirmation(analysis, "kN")
    assert "1.000" in text
    assert "981.0 kN" in text
    assert "80.0" in text
    assert "1 pattern(s)" in text


def test_format_solver_confirmation_none_and_error():
    from fea_toolkit.model.system_identification import format_solver_confirmation

    assert format_solver_confirmation(None, "kN") == ""
    assert "failed" in format_solver_confirmation({"error": "boom"}, "kN")
