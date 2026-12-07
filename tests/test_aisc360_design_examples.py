"""Regression tests against published AISC Design Examples.

Each test reproduces a worked example from AISC's *Design Examples* companion to
the 360 Specification (the same class of verification as the AISC Benchmark
Case 2 moments used in ``test_second_order_reconstruction.py``).  The inputs and
published results are factual single numbers, cited by example number — not the
reproduced tables/figures/narrative.  All values are in the example's own
units (ksi, in, ft, kip).

Sources
-------
* E.1A / E.1D — AISC *Design Examples* v15.0 (AISC, 2017), pp. E-4–E-8.
* H.1A — AISC *Design Examples* v16.0 (AISC, 2023), Example H.1A.
"""

import pytest

from fea_toolkit.capacity.aisc360 import (
    column_strength,
    flexural_buckling_stress,
    flexural_strength,
    h1_interaction,
    member_design_check,
)
from fea_toolkit.model.sap_data import FrameElement, Material, Node, SAPModelData, Section

E = 29000.0  # ksi
Fy = 50.0  # ksi (A992)


def test_example_e1d_w14x90_column_strength():
    """E.1D: W14x90, x-x axis governs (Fe = 83.3 ksi → Fcr = 38.9 ksi, Pn = 1030 kip)."""
    # Published Fe = 83.3 ksi (from KL/r = 360 in / 6.14 in = 58.6).
    fcr = flexural_buckling_stress(Fy, 83.3)
    assert fcr == pytest.approx(38.9, rel=0.01)  # published Fcr = 38.9 ksi

    pn = column_strength(Fy, 83.3, 26.5)  # Ag = 26.5 in² (W14x90)
    assert pn == pytest.approx(1030.0, rel=0.01)  # published Pn = 1030 kips
    assert 0.90 * pn == pytest.approx(927.0, rel=0.01)  # published φcPn = 927 kips


def test_example_e1a_w14x132_column_via_member_design_check():
    """E.1A: W14x132, 30 ft pinned both axes → weak (y-y) axis governs, φcPn = 893 kip."""
    ag = 38.8  # in² (AISC Manual Table 1-1)
    ry = 3.76  # in
    rx = 6.28  # in
    i22 = ag * ry**2  # weak-axis inertia, in⁴
    i33 = ag * rx**2  # strong-axis inertia, in⁴

    md = SAPModelData(
        nodes={"1": Node("1", 1, 0.0, 0.0, 0.0), "2": Node("2", 2, 0.0, 0.0, 360.0)},
        restraints={},
        materials={"A992": Material(name="A992", type="Steel", E_mod=E, Fy=Fy)},
        sections={
            "W14X132": Section(
                name="W14X132",
                shape="I/Wide Flange",
                material="A992",
                A=ag,
                I22=i22,
                I33=i33,
                J=0.0,
            )
        },
        frame_elements={"C1": FrameElement("C1", 1, "1", "2")},
        area_elements={},
        frame_assignments={"C1": "W14X132"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )

    (r,) = member_design_check(md, ["C1"], axial_demand={"C1": 100.0})
    # Pn = Fcr·Ag = 25.6 ksi · 38.8 in² ≈ 992 kip; φcPn = 0.90·992 ≈ 893 kip.
    assert r.Pn == pytest.approx(992.0, rel=0.01)
    assert r.Pc == pytest.approx(893.0, rel=0.01)  # published φcPn = 893 kips
    # With no bending demand the H1-1b interaction is 0.5·Pr/Pc ≈ 0.056 — the
    # zero bending terms must not trip the missing-bending-capacity guard
    # (the W14×132 here has no plastic modulus, so Mcx = Mcy = 0).
    assert r.dcr == pytest.approx(0.5 * 100.0 / 893.0, rel=0.01)


@pytest.mark.parametrize(
    ("pr", "pc", "mrx", "mcx", "mry", "mcy", "expected"),
    [
        # H.1A LRFD: W14x99, Pr=400 kip, Mrx=250, Mry=80 kip-ft;
        # Pc=1130 kip, Mcx=642, Mcy=311 kip-ft (Manual Table 6-1).
        (400.0, 1130.0, 250.0, 642.0, 80.0, 311.0, 0.929),
        # H.1A ASD: Pa=267 kip, Max=167, May=53.3 kip-ft;
        # Pc=750 kip, Mcx=427, Mcy=207 kip-ft.
        (267.0, 750.0, 167.0, 427.0, 53.3, 207.0, 0.933),
    ],
)
def test_example_h1a_interaction(pr, pc, mrx, mcx, mry, mcy, expected):
    """H.1A: biaxial beam-column interaction via Eq. H1-1a (Pr/Pc ≥ 0.2)."""
    r = h1_interaction(pr, pc, mrx, mcx, mry, mcy)
    assert r.dcr == pytest.approx(expected, rel=0.01)
    assert r.extra["governs"] == "axial"  # Pr/Pc ≥ 0.2 selects H1-1a
    assert r.clause_key == "AISC360:H1.1"


def test_example_h1a_w14x99_flexural_strength_with_ltb():
    """H.1A's φbMnx = 642 kip-ft is the LTB-reduced W14x99 strength at Lb = 14 ft.

    The published capacity (AISC Manual Table 6-1) sits just below the plastic
    moment ``Mp = Fy·Zx = 8650 kip-in`` — Lb = 14 ft exceeds Lp ≈ 13.1 ft, so
    lateral-torsional buckling governs the strong-axis strength.
    """
    mn = flexural_strength(
        Fy=50.0, E=29000.0, Zx=173.0, Sx=157.0, Iy=402.0, A=29.1, J=5.37, h0=13.42, Lb=14.0 * 12.0
    )
    assert mn < 50.0 * 173.0  # LTB reduces below Mp
    assert 0.90 * mn / 12.0 == pytest.approx(642.0, rel=0.01)  # φbMnx = 642 kip-ft
