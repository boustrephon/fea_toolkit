"""Unit tests for the shared physical-quantities takeoff (``model/quantities.py``)."""

from fea_toolkit.model.checks import check_self_weight_consistency
from fea_toolkit.model.quantities import QuantitiesReport, QuantityGroup, model_quantities
from fea_toolkit.model.sap_data import (
    AreaElement,
    FrameElement,
    Group,
    Material,
    Node,
    Restraint,
    SAPModelData,
    Section,
    ShellSection,
)
from fea_toolkit.model.selection import Selection


def _model() -> SAPModelData:
    """A small SI model: one 2 m steel beam and one 1 m × 1 m concrete slab.

    Beam weight ``0.01 × 7850 × 2 = 157 N``; slab ``1 × 0.2 × 2500 = 500 N``;
    total ``657 N`` (the same fixture ``test_self_weight.py`` uses).
    """
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=2.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=0.0, y=1.0, z=0.0),
        "4": Node(node_id="4", node_tag=4, x=1.0, y=1.0, z=0.0),
        "5": Node(node_id="5", node_tag=5, x=1.0, y=0.0, z=0.0),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={
            "Steel": Material(name="Steel", type="Steel", unit_weight=7850.0),
            "Concrete": Material(name="Concrete", type="Concrete", unit_weight=2500.0),
        },
        sections={
            "BEAM": Section(name="BEAM", shape="I/Wide Flange", material="Steel", A=0.01),
            "SLAB": ShellSection(name="SLAB", shape="Shell", material="Concrete", thickness=0.2),
        },
        frame_elements={
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2"),
        },
        area_elements={
            "10": AreaElement(area_id="10", area_tag=10, node_ids=["1", "3", "4", "5"]),
        },
        frame_assignments={"1": "BEAM"},
        area_assignments={"10": "SLAB"},
        groups={},
        frame_auto_mesh={},
    )


def test_totals_and_grouping():
    report = model_quantities(_model())
    assert report.total.weight == 657.0
    assert report.frame_total.weight == 157.0
    assert report.area_total.weight == 500.0
    assert report.frame_total.count == 1
    assert report.area_total.count == 1
    assert report.by_material["Steel"].weight == 157.0
    assert report.by_material["Concrete"].weight == 500.0
    assert report.by_section["BEAM"].weight == 157.0
    assert report.by_section["SLAB"].weight == 500.0
    assert report.force_unit == "N"
    assert report.length_unit == "m"


def test_volume_and_area_fields():
    report = model_quantities(_model())
    beam = next(r for r in report.rows if r.kind == "frame")
    slab = next(r for r in report.rows if r.kind == "area")
    assert beam.length == 2.0
    assert beam.area == 0.01
    assert beam.volume == 0.02
    assert slab.area == 1.0
    assert slab.volume == 0.2


def test_by_group():
    model = _model()
    model.groups = {"G1": Group(name="G1", objects=["Frame:1", "Area:10"])}
    report = model_quantities(model)
    assert "G1" in report.by_group
    assert report.by_group["G1"].weight == 657.0


def test_selection_narrows():
    report = model_quantities(_model(), Selection(element_types=["Frame"]))
    assert report.frame_total.count == 1
    assert report.area_total.count == 0
    assert report.total.weight == 157.0


def test_agrees_with_self_weight_check():
    model = _model()
    report = model_quantities(model)
    check = check_self_weight_consistency(model, verbose=False)
    assert report.total.weight == check["expected"]
    assert {k: v.weight for k, v in report.by_material.items()} == check["by_material"]


def test_self_weight_check_applies_wmod_to_expected():
    """The analysis self-weight check scales frame weight by the section WMod."""
    from fea_toolkit.model.checks import check_self_weight_consistency

    # BEAM: A=0.01 × unit_weight 7850 × L=2 = 157 N; slab = 500 N (no WMod).
    for wmod, expected_frame in ((0.0, 0.0), (0.5, 78.5), (1.0, 157.0)):
        model = _model()
        model.sections["BEAM"].modifiers = {"WMod": wmod}
        check = check_self_weight_consistency(model, verbose=False)
        assert check["expected"] == expected_frame + 500.0
        # The geometric takeoff stays unmodified.
        assert check["by_section"]["BEAM"] == 157.0


def test_inactive_and_unassigned_are_skipped():
    model = _model()
    model.frame_elements["2"] = FrameElement(
        elem_id="2", elem_tag=2, node_i="2", node_j="1", inactive=True
    )
    model.frame_assignments["2"] = "BEAM"
    # an area with no assignment is also skipped
    model.area_elements["11"] = AreaElement(
        area_id="11", area_tag=11, node_ids=["1", "3", "4", "5"]
    )
    report = model_quantities(model)
    assert report.frame_total.count == 1
    assert report.area_total.count == 1
    assert report.total.weight == 657.0


def test_defaults():
    report = QuantitiesReport()
    assert report.total.weight == 0.0
    assert isinstance(report.by_material, dict)
    group = QuantityGroup()
    assert group.count == 0 and group.weight == 0.0
