"""Tests for the AISC 360-16 Direct Analysis Method module (``capacity/aisc360.py``).

Pure computation — no OpenSees.  Formula references are the DAM provisions
(AISC 360-16 §C2.3, §H1.1, and Appendix 8).
"""

import pytest

from fea_toolkit.capacity.aisc360 import (
    b1_moment_amplification,
    b2_moment_amplification,
    cm_factor,
    h1_interaction,
    notional_load,
    reduced_axial_stiffness,
    reduced_flexural_stiffness,
    tau_b,
)

# ── tau_b (Eqs. C2-2a / C2-2b) ──


def test_tau_b_is_one_at_or_below_half():
    assert tau_b(0.0) == 1.0
    assert tau_b(0.5) == 1.0
    assert tau_b(0.25) == 1.0


def test_tau_b_parabola_above_half():
    assert tau_b(0.6) == pytest.approx(4 * 0.6 * 0.4)
    assert tau_b(0.9) == pytest.approx(4 * 0.9 * 0.1)


def test_tau_b_returns_to_zero_at_unity_and_clamps():
    assert tau_b(1.0) == pytest.approx(0.0)
    # Out-of-range ratios are clamped into [0, 1] before evaluating.
    assert tau_b(1.5) == pytest.approx(0.0)
    assert tau_b(-0.1) == pytest.approx(1.0)


# ── notional load (Eq. C2-1) ──


def test_notional_load_lrfd_and_asd():
    assert notional_load(1.0, 500.0) == pytest.approx(0.002 * 1.0 * 500.0)
    assert notional_load(1.6, 500.0) == pytest.approx(0.002 * 1.6 * 500.0)


# ── Cm (Eq. A-8-4) ──


def test_cm_factor_reverse_and_single_curvature():
    # Positive M1/M2 = reverse (double) curvature; negative = single curvature.
    assert cm_factor(0.5, 1.0) == pytest.approx(0.6 - 0.4 * 0.5)
    assert cm_factor(-0.5, 1.0) == pytest.approx(0.6 - 0.4 * -0.5)


def test_cm_factor_no_bending_moment_returns_one():
    assert cm_factor(0.0, 0.0) == pytest.approx(1.0)


# ── B1 (Eq. A-8-3) ──


def test_b1_amplifies_and_never_reduces():
    assert b1_moment_amplification(1.0, 1.0, 100.0, 400.0) == pytest.approx(1.0 / 0.75)
    # Cm/(...) below 1.0 is floored at 1.0.
    assert b1_moment_amplification(0.6, 1.0, 100.0, 400.0) == pytest.approx(1.0)


def test_b1_diverges_at_buckling():
    assert b1_moment_amplification(1.0, 1.0, 400.0, 400.0) == float("inf")
    assert b1_moment_amplification(1.0, 1.0, 100.0, 0.0) == float("inf")


# ── B2 (Eq. A-8-6) ──


def test_b2_amplifies_and_floors():
    assert b2_moment_amplification(1.0, 100.0, 400.0) == pytest.approx(1.0 / 0.75)
    assert b2_moment_amplification(1.0, 0.0, 400.0) == pytest.approx(1.0)


def test_b2_diverges_at_story_buckling():
    assert b2_moment_amplification(1.0, 400.0, 400.0) == float("inf")


# ── reduced stiffness (§C2.3) ──


def test_reduced_axial_stiffness_is_80_percent():
    assert reduced_axial_stiffness(1000.0) == pytest.approx(800.0)


def test_reduced_flexural_stiffness_includes_tau_b():
    assert reduced_flexural_stiffness(1000.0, 0.9) == pytest.approx(0.8 * 0.9 * 1000.0)
    assert reduced_flexural_stiffness(1000.0) == pytest.approx(0.8 * 1000.0)


# ── H1 interaction (Eqs. H1-1a / H1-1b) ──


def test_h1_axial_dominant_branch():
    # Pr/Pc = 0.3 >= 0.2 -> Pr/Pc + (8/9)(Mrx/Mcx).
    r = h1_interaction(Pr=30.0, Pc=100.0, Mrx=10.0, Mcx=50.0)
    assert r.dcr == pytest.approx(0.3 + (8.0 / 9.0) * 0.2)
    assert r.value == pytest.approx(1.0)
    assert r.clause_key == "AISC360:H1.1"
    assert r.governing_clause_display() == "AISC 360-16 §H1.1"


def test_h1_bending_dominant_branch():
    # Pr/Pc = 0.1 < 0.2 -> Pr/(2Pc) + Mrx/Mcx.
    r = h1_interaction(Pr=10.0, Pc=100.0, Mrx=10.0, Mcx=50.0)
    assert r.dcr == pytest.approx(0.05 + 0.2)
    assert r.extra["governs"] == "bending"


def test_h1_includes_biaxial_bending():
    r = h1_interaction(Pr=30.0, Pc=100.0, Mrx=10.0, Mcx=50.0, Mry=5.0, Mcy=25.0)
    assert r.extra["bending"] == pytest.approx(0.2 + 0.2)


def test_h1_degenerate_capacity_returns_infinite_utilization():
    r = h1_interaction(Pr=30.0, Pc=0.0, Mrx=10.0, Mcx=50.0)
    assert r.dcr == float("inf")
    assert r.clause_key == "AISC360:H1.1"
