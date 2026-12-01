"""Tests for ``fea_toolkit.io.s2k_writer`` — the SAP2000 ``.s2k`` text exporter.

The writer is the inverse of :mod:`fea_toolkit.io.s2k_parser`, so the core
assertion in every test is a **round-trip**: build a ``SAPModelData``, render
it to ``.s2k`` text, parse the text back through the real parser, and compare.
"""

import pytest

from fea_toolkit.io import load_model_data, model_to_s2k, write_s2k
from fea_toolkit.model.sap_data import (
    AreaElement,
    AreaGravityLoad,
    AreaUniformLoad,
    BoxSection,
    Constraint,
    FrameDistributedLoad,
    FrameElement,
    FrameEndOffset,
    FramePointLoad,
    GravityLoad,
    ISection,
    JointLoad,
    LoadCase,
    LoadCombination,
    LoadCombinationEntry,
    LoadPattern,
    MassSource,
    Material,
    Node,
    PipeSection,
    Restraint,
    SAPModelData,
    ShellSection,
)


def _sample_model() -> SAPModelData:
    """A small model exercising every table the writer emits."""
    return SAPModelData(
        units={"F": "KN", "L": "m", "T": "C"},
        program="SAP2000",
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 4.0),
            "3": Node("3", 3, 0.8, 0.0, 0.0),
            "4": Node("4", 4, 0.8, 0.0, 4.0),
        },
        restraints={
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "3": Restraint([1, 1, 1, 0, 0, 0]),
        },
        constraints={
            "TIE": Constraint(
                "TIE",
                "BODY",
                coord_sys="GLOBAL",
                constraint_data={"UX": True, "UY": True},
            )
        },
        constraint_assignments={"2": "TIE"},
        materials={
            "S355": Material(
                name="S355",
                type="Steel",
                E_mod=205000000.0,
                G_mod=78850000.0,
                nu=0.3,
                unit_weight=77.0,
                unit_mass=7.85,
                Fy=355000.0,
            )
        },
        sections={
            "PIPE": PipeSection(
                name="PIPE",
                shape="Pipe",
                material="S355",
                A=0.00028,
                I33=4.4e-8,
                I22=4.4e-8,
                J=8.8e-8,
                od=0.038,
                t=0.0025,
            ),
            "BOX": BoxSection(
                name="BOX",
                shape="Box/Tube",
                material="S355",
                A=0.0018,
                I33=6.2e-6,
                I22=2.1e-6,
                J=4.8e-6,
                depth=0.16,
                bf=0.08,
                tf=0.004,
                tw=0.004,
            ),
            "COL": ISection(
                name="COL",
                shape="I/Wide Flange",
                material="S355",
                A=0.2,
                I33=0.02,
                I22=0.02,
                J=0.0,
                depth=0.2,
                bf=0.2,
                tf=0.02,
                tw=0.02,
            ),
        },
        frame_elements={
            "1": FrameElement("1", 1, "1", "2"),
            "2": FrameElement("2", 2, "3", "4"),
            "3": FrameElement("3", 3, "2", "4"),
        },
        frame_assignments={"1": "COL", "2": "BOX", "3": "PIPE"},
        area_elements={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={
            "WX": LoadPattern("WX", "Wind", 0.0),
            "DEAD": LoadPattern("DEAD", "Dead", 1.0),
        },
        joint_loads=[JointLoad("WX", "2", fx=1.0)],
        frame_dist_loads=[
            FrameDistributedLoad(
                pattern="WX",
                frame_id="3",
                direction="X",
                load_type="Force",
                shape="Uniform",
                val_a=0.5,
                val_b=0.5,
                rdist_a=0.0,
                rdist_b=1.0,
                dist_a=0.0,
                dist_b=0.8,
                coord_sys="GLOBAL",
            )
        ],
        frame_point_loads=[
            FramePointLoad(
                pattern="DEAD",
                frame_id="1",
                direction="Gravity",
                load_type="Force",
                value=-10.0,
                rdist=0.5,
                dist=2.0,
            )
        ],
        frame_gravity_loads=[GravityLoad("DEAD", "1", multiplier_z=-1.0)],
        mass_sources={
            "MSRC1": MassSource(
                "MSRC1",
                elements=True,
                loads=True,
                masses=False,
                is_default=True,
                load_pattern={"DEAD": 1.0},
            )
        },
    )


def _round_trip(model: SAPModelData, tmp_path):
    path = tmp_path / "model.s2k"
    write_s2k(model, path)
    return load_model_data(path)


def test_rejects_non_model():
    with pytest.raises(TypeError, match="SAPModelData"):
        model_to_s2k({"nodes": {}})


def test_geometry_and_assignments_round_trip(tmp_path):
    md = _sample_model()
    out = _round_trip(md, tmp_path)

    assert set(out.nodes) == set(md.nodes)
    assert set(out.frame_elements) == set(md.frame_elements)
    assert out.frame_elements["1"].node_i == "1"
    assert out.frame_elements["1"].node_j == "2"
    assert out.frame_assignments == md.frame_assignments


def test_sections_round_trip(tmp_path):
    out = _round_trip(_sample_model(), tmp_path)

    assert set(out.sections) == {"PIPE", "BOX", "COL"}
    pipe = out.sections["PIPE"]
    assert isinstance(pipe, PipeSection)
    assert pipe.od == pytest.approx(0.038)
    assert pipe.t == pytest.approx(0.0025)

    box = out.sections["BOX"]
    assert isinstance(box, BoxSection)
    assert box.depth == pytest.approx(0.16)
    assert box.bf == pytest.approx(0.08)

    assert isinstance(out.sections["COL"], ISection)


def test_material_round_trips_with_yield(tmp_path):
    out = _round_trip(_sample_model(), tmp_path)
    m = out.materials["S355"]
    assert m.type == "Steel"
    assert m.E_mod == pytest.approx(205000000.0)
    assert m.Fy == pytest.approx(355000.0)
    assert m.nu == pytest.approx(0.3)


def test_restraints_and_constraints_round_trip(tmp_path):
    out = _round_trip(_sample_model(), tmp_path)

    assert out.restraints["1"].dofs == [1, 1, 1, 1, 1, 1]
    assert out.restraints["3"].dofs == [1, 1, 1, 0, 0, 0]
    assert "TIE" in out.constraints
    assert out.constraint_assignments == {"2": "TIE"}


def test_loads_and_mass_source_round_trip(tmp_path):
    out = _round_trip(_sample_model(), tmp_path)

    assert len(out.joint_loads) == 1
    assert out.joint_loads[0].node_id == "2"
    assert out.joint_loads[0].fx == pytest.approx(1.0)

    assert len(out.frame_dist_loads) == 1
    dl = out.frame_dist_loads[0]
    assert dl.frame_id == "3"
    assert dl.direction == "X"
    assert dl.val_a == pytest.approx(0.5)

    assert len(out.frame_point_loads) == 1
    assert out.frame_point_loads[0].value == pytest.approx(-10.0)

    assert len(out.frame_gravity_loads) == 1
    assert out.frame_gravity_loads[0].multiplier_z == pytest.approx(-1.0)

    assert set(out.mass_sources) == {"MSRC1"}
    ms = out.mass_sources["MSRC1"]
    assert ms.elements is True and ms.loads is True and ms.is_default is True
    assert ms.load_pattern == {"DEAD": 1.0}


def test_formatting_quotes_and_bools(tmp_path):
    text = model_to_s2k(_sample_model())

    assert 'CurrUnits="KN, m, C"' in text
    assert 'Shape="Box/Tube"' in text
    assert 'Shape="I/Wide Flange"' in text
    assert "U1=Yes" in text  # fully fixed restraint
    assert "IsDefault=Yes" in text


def test_inactive_frames_and_loads_are_skipped():
    md = _sample_model()
    md.frame_elements["2"].inactive = True
    md.frame_dist_loads[0].inactive = True

    text = model_to_s2k(md)
    connectivity = text.split('TABLE:  "CONNECTIVITY - FRAME"')[1].split("TABLE:")[0]
    assert "Frame=2" not in connectivity
    assert "FOverLA" not in text  # only dist load was marked inactive


def test_write_s2k_is_idempotent(tmp_path):
    md = _sample_model()
    first = model_to_s2k(md)
    out = _round_trip(md, tmp_path)
    second = model_to_s2k(out)
    assert first == second


def test_write_s2k_returns_resolved_path(tmp_path):
    md = _sample_model()
    path = write_s2k(md, tmp_path / "shared.s2k")
    assert (tmp_path / "shared.s2k").exists()
    assert path.endswith("shared.s2k")


def test_empty_optional_tables_are_omitted():
    md = _sample_model()
    md.mass_sources = {}
    md.load_patterns = {}
    md.joint_loads = []
    md.frame_dist_loads = []
    text = model_to_s2k(md)
    assert 'TABLE:  "MASS SOURCE"' not in text
    assert 'TABLE:  "LOAD PATTERN DEFINITIONS"' not in text
    assert 'TABLE:  "JOINT LOADS - FORCE"' not in text


def _area_model() -> SAPModelData:
    """A model with one shell slab, an area section and area loads."""
    md = _sample_model()
    md.sections["SLAB"] = ShellSection(
        name="SLAB",
        shape="Shell",
        material="S355",
        thickness=0.2,
        shell_type="Shell-Thin",
    )
    md.area_elements = {
        "A1": AreaElement(area_id="A1", area_tag=100, node_ids=["1", "3", "4", "2"])
    }
    md.area_assignments = {"A1": "SLAB"}
    md.area_uniform_loads = [
        AreaUniformLoad(pattern="DEAD", area_id="A1", direction="Gravity", value=5.0)
    ]
    md.area_gravity_loads = [AreaGravityLoad(pattern="DEAD", area_id="A1", multiplier_z=-1.0)]
    return md


def test_area_elements_round_trip(tmp_path):
    out = _round_trip(_area_model(), tmp_path)

    assert set(out.area_elements) == {"A1"}
    assert out.area_elements["A1"].node_ids == ["1", "3", "4", "2"]
    assert out.area_assignments == {"A1": "SLAB"}
    assert isinstance(out.sections["SLAB"], ShellSection)
    assert out.sections["SLAB"].thickness == pytest.approx(0.2)

    assert len(out.area_uniform_loads) == 1
    assert out.area_uniform_loads[0].value == pytest.approx(5.0)
    assert len(out.area_gravity_loads) == 1
    assert out.area_gravity_loads[0].multiplier_z == pytest.approx(-1.0)


def test_shell_sections_do_not_leak_into_frame_table():
    text = model_to_s2k(_area_model())
    frame_block = text.split('TABLE:  "FRAME SECTION PROPERTIES 01 - GENERAL"')[1].split("TABLE:")[
        0
    ]
    assert "SLAB" not in frame_block
    assert 'TABLE:  "AREA SECTION PROPERTIES"' in text


def test_load_cases_and_combinations_round_trip(tmp_path):
    md = _sample_model()
    md.load_cases = {
        "DEAD": LoadCase(
            case_name="DEAD",
            case_type="LinStatic",
            design_type_option="Prog Det",
            design_type="Dead",
            design_action_option="Prog Det",
            design_action="Non-Composite",
            initial_condition="Zero",
            run_case=True,
            case_data={
                "CASE - STATIC 1 - LOAD ASSIGNMENTS": {
                    "LoadType": "Load pattern",
                    "LoadName": "DEAD",
                    "LoadSF": 1.0,
                }
            },
        )
    }
    md.load_combinations = {
        "ULS": LoadCombination(
            name="ULS",
            combo_type="Linear Add",
            entries=[LoadCombinationEntry(name="DEAD", factor=1.3)],
        )
    }

    out = _round_trip(md, tmp_path)
    assert set(out.load_cases) == {"DEAD"}
    assert out.load_cases["DEAD"].case_type == "LinStatic"
    assert set(out.load_combinations) == {"ULS"}
    assert out.load_combinations["ULS"].combo_type == "Linear Add"
    assert out.load_combinations["ULS"].entries[0].factor == pytest.approx(1.3)


def test_auto_static_cases_are_generated_when_no_cases_exist():
    text = model_to_s2k(_sample_model())  # has patterns, no load cases
    assert 'TABLE:  "LOAD CASE DEFINITIONS"' in text
    assert "Case=WX   Type=LinStatic" in text
    assert "Case=DEAD   Type=LinStatic" in text
    assert 'TABLE:  "CASE - STATIC 1 - LOAD ASSIGNMENTS"' in text


def test_auto_static_cases_can_be_disabled():
    text = model_to_s2k(_sample_model(), auto_static_cases=False)
    assert 'TABLE:  "LOAD CASE DEFINITIONS"' not in text


def test_real_load_cases_suppress_synthesis():
    md = _sample_model()
    md.load_cases = {
        "ONLY": LoadCase(
            case_name="ONLY",
            case_type="LinStatic",
            design_type_option="Prog Det",
            design_type="Dead",
            design_action_option="Prog Det",
            design_action="Non-Composite",
            run_case=True,
        )
    }
    text = model_to_s2k(md)
    assert "Case=ONLY" in text
    assert "Case=WX   Type=LinStatic" not in text


def test_diaphragm_constraint_axis_round_trips_as_text(tmp_path):
    """A DIAPHRAGM constraint's ``Axis`` ("Z") survives export and parse as text."""
    md = _sample_model()
    md.constraints["D1"] = Constraint(
        "D1",
        "DIAPHRAGM",
        coord_sys="GLOBAL",
        constraint_data={"Axis": "Z"},
    )
    md.constraint_assignments["2"] = "D1"

    out = _round_trip(md, tmp_path)
    assert out.constraints["D1"].constraint_type == "DIAPHRAGM"
    assert out.constraints["D1"].constraint_data["Axis"] == "Z"


def test_program_control_writes_version():
    text = model_to_s2k(_sample_model())
    assert 'TABLE:  "PROGRAM CONTROL"' in text
    assert "Version=25.1.0" in text


def test_frame_local_axes_round_trip(tmp_path):
    md = _sample_model()
    md.frame_elements["1"].angle = 90.0

    out = _round_trip(md, tmp_path)
    assert out.frame_elements["1"].angle == pytest.approx(90.0)

    text = model_to_s2k(md)
    assert 'TABLE:  "FRAME LOCAL AXES ASSIGNMENTS 1 - TYPICAL"' in text
    assert "Frame=1   Angle=90" in text


def test_frame_end_offsets_round_trip(tmp_path):
    md = _sample_model()
    md.frame_end_offsets["1"] = FrameEndOffset(end_i=0.2, end_j=0.2, rigid_factor=0.5)

    out = _round_trip(md, tmp_path)
    off = out.frame_end_offsets["1"]
    assert off.end_i == pytest.approx(0.2)
    assert off.end_j == pytest.approx(0.2)
    assert off.rigid_factor == pytest.approx(0.5)


def test_frame_insertion_point_round_trip(tmp_path):
    md = _sample_model()
    md.frame_elements["1"].cardinal_point = 8

    out = _round_trip(md, tmp_path)
    assert out.frame_elements["1"].cardinal_point == 8

    text = model_to_s2k(md)
    assert 'TABLE:  "FRAME INSERTION POINT ASSIGNMENTS"' in text
    assert 'CardinalPt="8 (top center)"' in text
