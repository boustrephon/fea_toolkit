"""AISC 360-16 §E3/§F2/§H1 member design — the DAM's ``K = 1`` wiring.

Pure computation (no OpenSees): the §E3 column strength, §F2 plastic moment and
the :func:`member_design_check` wiring that feeds second-order (or B1/B2-amplified)
demands into :func:`h1_interaction`.
"""

import math

import pytest

from fea_toolkit.capacity.aisc360 import (
    MemberDesignResult,
    column_strength,
    flexural_buckling_stress,
    flexural_strength,
    h1_interaction,
    member_demands_from_forces,
    member_design_check,
    plastic_moment,
)
from fea_toolkit.capacity.stability import euler_buckling_load
from fea_toolkit.model.sap_data import (
    FrameElement,
    ISection,
    Material,
    Node,
    SAPModelData,
    Section,
)

Fy = 345.0e6  # 345 MPa (A992)
E = 200.0e9  # 200 GPa


def test_flexural_buckling_stress_inelastic_regime():
    # Fy/Fe = 1.0 <= 2.25 -> Fcr = 0.658^1.0 · Fy.
    assert flexural_buckling_stress(Fy, Fy) == pytest.approx(0.658 * Fy)
    # Boundary λ = 2.25 is still inelastic.
    assert flexural_buckling_stress(2.25 * 100.0, 100.0) == pytest.approx(0.658**2.25 * 225.0)


def test_flexural_buckling_stress_elastic_regime():
    # Fy/Fe = 4.0 > 2.25 -> Fcr = 0.877 · Fe.
    fe = Fy / 4.0
    assert flexural_buckling_stress(Fy, fe) == pytest.approx(0.877 * fe)
    # Non-positive inputs -> 0.0 (no fabricated stress).
    assert flexural_buckling_stress(0.0, Fy) == 0.0
    assert flexural_buckling_stress(Fy, 0.0) == 0.0


def test_column_strength_and_plastic_moment():
    assert column_strength(Fy, Fy, 0.01) == pytest.approx(0.658 * Fy * 0.01)
    assert plastic_moment(Fy, 1.0e-3) == pytest.approx(Fy * 1.0e-3)
    # Missing / non-positive plastic modulus -> 0.0, not a fabricated moment.
    assert plastic_moment(Fy, None) == 0.0
    assert plastic_moment(Fy, 0.0) == 0.0


def _column_model() -> SAPModelData:
    """A 3 m pinned column: A = 0.01 m², I22 = 1e-5, I33 = 4e-5, Z33/Z22 set."""
    return SAPModelData(
        nodes={"1": Node("1", 1, 0.0, 0.0, 0.0), "2": Node("2", 2, 0.0, 0.0, 3.0)},
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=E, Fy=Fy)},
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="STEEL",
                A=0.01,
                I22=1.0e-5,
                I33=4.0e-5,
                J=0.0,
                Z33=2.0e-3,
                Z22=5.0e-4,
            )
        },
        frame_elements={"C1": FrameElement("C1", 1, "1", "2")},
        area_elements={},
        frame_assignments={"C1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )


def test_member_design_check_wires_e3_f2_h1():
    md = _column_model()
    (r,) = member_design_check(
        md,
        ["C1"],
        axial_demand={"C1": 1.5e6},
        moment_major={"C1": 2.0e5},
        moment_minor={"C1": 5.0e4},
    )
    assert isinstance(r, MemberDesignResult)
    assert r.elem_id == "C1"
    assert r.section == "COL"
    assert r.clause_key == "AISC360:H1.1"

    # §E3: Fe = Pe/Ag -> Pn = Fcr·Ag, Pc = 0.9·Pn.
    pe = euler_buckling_load(E, 1.0e-5, 1.0, 3.0)
    pn = column_strength(Fy, pe / 0.01, 0.01)
    assert r.Pn == pytest.approx(pn)
    assert r.Pc == pytest.approx(0.90 * pn)

    # §F2: Mnx = Fy·Z33, Mcx = 0.9·Mnx.
    assert r.Mnx == pytest.approx(Fy * 2.0e-3)
    assert r.Mcx == pytest.approx(0.90 * Fy * 2.0e-3)
    assert r.Mny == pytest.approx(Fy * 5.0e-4)

    # §H1.1: the wired demands against the wired capacities.
    assert r.dcr == pytest.approx(h1_interaction(1.5e6, r.Pc, 2.0e5, r.Mcx, 5.0e4, r.Mcy).dcr)
    # Squash-load sanity: Pn cannot exceed Fy·Ag.
    assert 0.0 < r.Pn < Fy * 0.01


def test_member_design_check_skips_members_without_fy():
    md = _column_model()
    md.materials["STEEL"].Fy = None
    assert member_design_check(md, ["C1"], axial_demand={"C1": 1.0e6}) == []


def test_member_design_check_resolves_a_leaf_to_its_root():
    md = _column_model()
    # Subdivide C1 (inactive root) into two active children.
    md.frame_elements = {
        "C1": FrameElement("C1", 1, "1", "2", inactive=True, child_ids=["C1-0", "C1-1"]),
        "C1-0": FrameElement("C1-0", 2, "1", "3", parent_id="C1"),
        "C1-1": FrameElement("C1-1", 3, "3", "2", parent_id="C1"),
    }
    md.nodes["3"] = Node("3", 3, 0.0, 0.0, 1.5)
    md.frame_assignments = {"C1": "COL"}

    results = member_design_check(
        md,
        ["C1-0", "C1-1"],  # leaves — must resolve to the single root "C1"
        axial_demand={"C1-0": 1.0e6, "C1-1": 1.2e6},  # governing = most compressive
    )
    assert len(results) == 1
    assert results[0].elem_id == "C1"
    assert results[0].Pr == pytest.approx(1.2e6)


def test_real_wshape_column_from_the_in_code_catalogue():
    """A code-generated W14x48 column yields a finite, sane Pn/Mn/DCR.

    The section properties come from :mod:`fea_toolkit.model.steel_sections`
    (the in-code AISC table), so this exercises the same path a caller would
    use to build a realistic steel model without an external catalogue.
    """
    from fea_toolkit.model.steel_sections import get_section_properties

    props = get_section_properties("W14X48")
    assert props is not None

    md = SAPModelData(
        nodes={"1": Node("1", 1, 0.0, 0.0, 0.0), "2": Node("2", 2, 0.0, 0.0, 4.0)},
        restraints={},
        materials={"A992": Material(name="A992", type="Steel", E_mod=E, Fy=Fy)},
        sections={
            "W14X48": Section(
                name="W14X48",
                shape="I/Wide Flange",
                material="A992",
                A=props["A"],
                I22=props["I22"],
                I33=props["I33"],
                J=props["J"],
                Z33=props["Z33"],
                Z22=props["Z22"],
            )
        },
        frame_elements={"C1": FrameElement("C1", 1, "1", "2")},
        area_elements={},
        frame_assignments={"C1": "W14X48"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )

    (r,) = member_design_check(
        md,
        ["C1"],
        axial_demand={"C1": 1.0e6},
        moment_major={"C1": 2.0e5},
    )
    pe = euler_buckling_load(E, props["I22"], 1.0, 4.0)
    assert r.Pn == pytest.approx(column_strength(Fy, pe / props["A"], props["A"]))
    assert r.Mnx == pytest.approx(Fy * props["Z33"])
    assert math.isfinite(r.dcr)
    assert 0.0 < r.Pn < Fy * props["A"]


# ── §F2 lateral-torsional buckling (W14x99, imperial) ──
_W14X99 = {
    "Fy": 50.0,
    "E": 29000.0,
    "Zx": 173.0,
    "Sx": 157.0,
    "Iy": 402.0,
    "A": 29.1,
    "J": 5.37,
    "h0": 13.42,
}
_MP_W14X99 = 50.0 * 173.0  # Mp = 8650 kip-in


def test_flexural_strength_fully_supported_is_plastic():
    assert flexural_strength(**_W14X99, Lb=0.0) == pytest.approx(_MP_W14X99)


def test_flexural_strength_is_plastic_below_lp():
    # Lb = 100 in < Lp ≈ 157 in → plastic moment.
    assert flexural_strength(**_W14X99, Lb=100.0) == pytest.approx(_MP_W14X99)


def test_flexural_strength_reduces_with_ltb():
    inelastic = flexural_strength(**_W14X99, Lb=200.0)  # Lp < Lb < Lr
    elastic = flexural_strength(**_W14X99, Lb=600.0)  # Lb > Lr
    assert 0.0 < inelastic < _MP_W14X99
    assert 0.0 < elastic < inelastic  # the elastic branch keeps dropping


def test_flexural_strength_missing_property_returns_zero():
    assert (
        flexural_strength(
            Fy=50.0, E=29000.0, Zx=173.0, Sx=0.0, Iy=402.0, A=29.1, J=5.37, h0=13.42, Lb=200.0
        )
        == 0.0
    )


def test_member_design_check_applies_ltb_when_lb_given():
    md = SAPModelData(
        nodes={"1": Node("1", 1, 0.0, 0.0, 0.0), "2": Node("2", 2, 0.0, 0.0, 168.0)},
        restraints={},
        materials={"A992": Material(name="A992", type="Steel", E_mod=29000.0, Fy=50.0)},
        sections={
            "W14X99": ISection(
                name="W14X99",
                shape="I/Wide Flange",
                material="A992",
                A=29.1,
                I22=402.0,
                I33=1110.0,
                J=5.37,
                Z33=173.0,
                Z22=83.6,
                S33=157.0,
                depth=14.2,
                bf=14.6,
                tf=0.780,
                tw=0.485,
            )
        },
        frame_elements={"C1": FrameElement("C1", 1, "1", "2")},
        area_elements={},
        frame_assignments={"C1": "W14X99"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )

    (r,) = member_design_check(
        md,
        ["C1"],
        axial_demand={"C1": 400.0},
        moment_major={"C1": 250.0 * 12.0},
        moment_minor={"C1": 80.0 * 12.0},
        Lb={"C1": 14.0 * 12.0},
    )
    # LTB reduces the major-axis capacity below the plastic moment Mp = 8650.
    assert r.Mnx < _MP_W14X99
    assert r.Mcx == pytest.approx(642.0 * 12.0, rel=0.01)  # φbMnx = 642 kip-ft
    # Minor axis stays plastic — LTB never governs minor-axis bending.
    assert r.Mny == pytest.approx(50.0 * 83.6)
    # The full H.1A interaction (published 0.929).
    assert r.dcr == pytest.approx(0.929, rel=0.02)


def test_flexural_strength_rejects_negative_lb():
    """A negative unbraced length is rejected, not treated as fully supported."""
    with pytest.raises(ValueError, match="Lb"):
        flexural_strength(**_W14X99, Lb=-1.0)


def test_member_design_check_rejects_negative_lb():
    """A negative Lb on a member is rejected, not read as fully supported."""
    md = _column_model()
    with pytest.raises(ValueError, match="negative unbraced length"):
        member_design_check(md, ["C1"], axial_demand={"C1": 1.0e6}, Lb={"C1": -1.0})


def test_member_design_check_skips_i_section_without_ltb_geometry():
    """A positive Lb on an I-section with no depth/tf is unavailable, not plastic.

    The plain ``Section(shape="I/Wide Flange")`` carries ``shape_id == "I"`` but
    no ``depth``/``tf``, so the LTB reduction cannot be computed.  The member is
    skipped rather than silently given the unreduced plastic moment.
    """
    md = _column_model()  # a plain Section, no depth/tf
    assert member_design_check(md, ["C1"], axial_demand={"C1": 1.0e6}, Lb={"C1": 3.0}) == []


# ── member_demands_from_forces — the solve → design-check bridge ──


def test_member_demands_from_forces_reduces_local_end_forces():
    # The local ``fx`` is compression-positive at the I-end (a compressed
    # member yields ``fx_i = +P``); the J-end is its equal-and-opposite
    # reaction, not a second sample.  Moments envelope over both ends.
    forces = {
        "1": {
            "fx_i": 1000.0,
            "fx_j": -1000.0,
            "mz_i": 50.0,
            "mz_j": -80.0,
            "my_i": 10.0,
            "my_j": -20.0,
        },
        # A member in pure tension clamps to zero compression.
        "2": {
            "fx_i": -500.0,
            "fx_j": 500.0,
            "mz_i": 0.0,
            "mz_j": 0.0,
            "my_i": 0.0,
            "my_j": 0.0,
        },
    }
    axial, moment_major, moment_minor = member_demands_from_forces(forces)
    assert axial == {"1": 1000.0, "2": 0.0}
    assert moment_major == {"1": 80.0, "2": 0.0}
    assert moment_minor == {"1": 20.0, "2": 0.0}


def test_member_demands_from_forces_recovers_j_end_compression():
    # When the I-end records no compression but the J-end carries it (recorded
    # compression-negative), the negated J-end force recovers the compression.
    axial, _, _ = member_demands_from_forces({"1": {"fx_i": 0.0, "fx_j": -1200.0}})
    assert axial == {"1": 1200.0}


def test_member_demands_from_forces_prefers_the_local_alias():
    # A global archive can carry only the explicit *_local aliases; those are
    # the member-local values the design check needs, not the bare (global) ones.
    forces = {
        "1": {
            "fx_i": 1.0,
            "fx_j": -1.0,
            "mz_i": 0.0,
            "mz_j": 0.0,
            "my_i": 0.0,
            "my_j": 0.0,
            "fx_i_local": 1000.0,
            "fx_j_local": -1000.0,
            "mz_i_local": 50.0,
            "mz_j_local": -80.0,
            "my_i_local": 10.0,
            "my_j_local": -20.0,
        }
    }
    axial, moment_major, moment_minor = member_demands_from_forces(forces)
    assert axial == {"1": 1000.0}
    assert moment_major == {"1": 80.0}
    assert moment_minor == {"1": 20.0}


# ── member_groups — combining a string of collinear roots into one member ──


def _segmented_column_model() -> SAPModelData:
    """A column authored as three collinear 1 m segments (one per floor)."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 0.0, 0.0, 1.0),
        "3": Node("3", 3, 0.0, 0.0, 2.0),
        "4": Node("4", 4, 0.0, 0.0, 3.0),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"STEEL": Material(name="STEEL", type="Steel", E_mod=E, Fy=Fy)},
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="STEEL",
                A=0.01,
                I22=1.0e-5,
                I33=4.0e-5,
                J=0.0,
                Z33=2.0e-3,
                Z22=5.0e-4,
            )
        },
        frame_elements={
            "C1": FrameElement("C1", 1, "1", "2"),
            "C2": FrameElement("C2", 2, "2", "3"),
            "C3": FrameElement("C3", 3, "3", "4"),
        },
        area_elements={},
        frame_assignments={"C1": "COL", "C2": "COL", "C3": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )


def test_member_groups_combine_a_chain_of_collinear_roots():
    md = _segmented_column_model()

    results = member_design_check(
        md,
        ["C1", "C2", "C3"],
        axial_demand={"C1": 1.0e6, "C2": 1.2e6, "C3": 1.1e6},
        moment_major={"C2": 2.0e5},
        member_groups={"COL": ["C1", "C2", "C3"]},
    )

    # One combined member under the group label, enveloping all three segments.
    (r,) = results
    assert r.elem_id == "COL"
    assert r.leaves == ("C1", "C2", "C3")
    assert r.Pr == pytest.approx(1.2e6)  # most compressive segment governs
    assert r.Mrx == pytest.approx(2.0e5)  # the only bending demand, on C2

    # §E3 sees the member's end-to-end length (3 m = the summed spans), not a
    # single 1 m segment.
    pe = euler_buckling_load(E, 1.0e-5, 1.0, 3.0)
    assert r.Pn == pytest.approx(column_strength(Fy, pe / 0.01, 0.01))

    # A member not listed in the group is still checked on its own.
    md2 = _segmented_column_model()
    (solo,) = member_design_check(md2, ["C2"], axial_demand={"C2": 1.2e6})
    assert solo.elem_id == "C2"
    assert solo.leaves == ("C2",)
    # And its §E3 length is its own 1 m span.
    pe_1m = euler_buckling_load(E, 1.0e-5, 1.0, 1.0)
    assert solo.Pn == pytest.approx(column_strength(Fy, pe_1m / 0.01, 0.01))


def test_column_strength_governs_by_the_weaker_axis():
    """§E3 flexural buckling governs by the weaker of the two local axes.

    A section with ``I33 < I22`` (an unusual minor-axis-strong shape) must
    buckle about its 3-3 axis — the lower ``Fe`` — not the assumed I22 axis.
    """
    md = _column_model()
    md.sections["COL"].I33 = 0.5e-5  # now I33 < I22 (1.0e-5): the 3-3 axis governs
    (r,) = member_design_check(md, ["C1"], axial_demand={"C1": 1.0e6})
    pe = euler_buckling_load(E, 0.5e-5, 1.0, 3.0)
    assert r.Pn == pytest.approx(column_strength(Fy, pe / 0.01, 0.01))


def test_member_groups_reject_a_label_colliding_with_an_element_id():
    """A group label that doubles as an element id is rejected, not silently
    allowed to bypass the element-demand envelope."""
    md = _segmented_column_model()
    with pytest.raises(ValueError, match="collides with a frame element id"):
        member_design_check(
            md,
            ["C1", "C2", "C3"],
            axial_demand={"C1": 1.0e6, "C2": 1.2e6, "C3": 1.1e6},
            member_groups={"C1": ["C2", "C3"]},  # "C1" is also an element id
        )
