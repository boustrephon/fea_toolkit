"""The ``dam_reduced_stiffness`` workflow verb — AISC 360-16 §C2.3 reduced stiffness.

Pure model editing (no OpenSees): the verb scales the axial and flexural
stiffness of the selected frame sections separately — ``A ×0.8`` and
``I ×0.8·τ_b`` — rather than a single shared ``E``.
"""

import pytest

from fea_toolkit.model.sap_data import FrameElement, Material, Node, SAPModelData, Section
from fea_toolkit.model.selection import Selection
from fea_toolkit.workflow import Recipe, Step, run_recipe


def _frame_model() -> SAPModelData:
    """One steel column: a frame element on a section with non-zero A/I33/I22."""
    return SAPModelData(
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
        },
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=2.0e11)},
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
        frame_elements={"1": FrameElement("1", 1, "1", "2")},
        area_elements={},
        frame_assignments={"1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )


def test_axial_and_flexural_stiffness_are_reduced_separately():
    run = run_recipe(
        Recipe(steps=[Step("dam_reduced_stiffness", None, {"tau_b": 0.9})]),
        _frame_model(),
    )
    col = run.results[0].payload.sections["COL"]
    # Gross section properties are preserved for gravity self-weight and capacity.
    assert col.A == 0.01
    assert col.I33 == 2.0
    assert col.I22 == 1.0
    # The reductions live in the stiffness modifiers the builder folds into the
    # analysis section: AMod ×0.8, I2Mod/I3Mod ×0.8·τ_b.
    assert col.modifiers["AMod"] == pytest.approx(0.8)
    assert col.modifiers["I3Mod"] == pytest.approx(0.8 * 0.9)
    assert col.modifiers["I2Mod"] == pytest.approx(0.8 * 0.9)


def test_tau_b_defaults_to_unity():
    run = run_recipe(
        Recipe(steps=[Step("dam_reduced_stiffness", None, {})]),
        _frame_model(),
    )
    col = run.results[0].payload.sections["COL"]
    assert col.A == 0.01
    assert col.modifiers["AMod"] == pytest.approx(0.8)
    assert col.modifiers["I3Mod"] == pytest.approx(0.8)  # τ_b = 1 → 0.8·1
    assert col.modifiers["I2Mod"] == pytest.approx(0.8)


def test_the_callers_model_is_never_mutated():
    model = _frame_model()
    run_recipe(Recipe(steps=[Step("dam_reduced_stiffness", None, {})]), model)
    assert model.sections["COL"].A == 0.01
    assert model.sections["COL"].I33 == 2.0


def test_a_selection_that_matches_nothing_leaves_sections_alone():
    run = run_recipe(
        Recipe(steps=[Step("dam_reduced_stiffness", Selection(sections=["NOPE"]), {})]),
        _frame_model(),
    )
    assert run.results[0].payload.sections["COL"].A == 0.01


def test_the_reduced_section_is_replaced_not_mutated():
    """Copy-on-write: the reduced section is a new object."""
    model = _frame_model()
    source = model.sections["COL"]
    reduced = run_recipe(Recipe(steps=[Step("dam_reduced_stiffness", None, {})]), model)
    payload = reduced.results[0].payload
    assert payload.sections["COL"] is not source
    assert source.A == 0.01
