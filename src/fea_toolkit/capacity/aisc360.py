"""AISC 360-16 Direct Analysis Method (DAM) — stability and interaction.

The DAM (Chapter C) replaces effective-length factors with four explicit
requirements applied *in the analysis*: a second-order analysis (or B1/B2
amplification of a first-order one), notional loads (out-of-plumbness), reduced
stiffness (residual stress + out-of-straightness), and member design with
``K = 1.0``.  This module holds the **pure code formulas** — no OpenSees — in
model units, mirroring the one-module-per-code convention of ``capacity/``.

See ``docs/dam_steel_frames.md`` for the design note.
"""

from __future__ import annotations

from ._common import CapacityResult

#: Reduced-stiffness factors (AISC 360-16 §C2.3) — ``EA* = 0.8·EA`` and
#: ``EI* = 0.8·τ_b·EI``.
_AXIAL_STIFFNESS_FACTOR = 0.8
_FLEXURAL_STIFFNESS_FACTOR = 0.8


def tau_b(alpha_pr_pns: float) -> float:
    """Flexural-stiffness reduction factor ``τ_b`` (AISC 360-16 §C2.3(b)).

    ``τ_b = 1.0`` when ``α·Pr/Pns ≤ 0.5``; otherwise
    ``τ_b = 4(α·Pr/Pns)[1 − (α·Pr/Pns)]`` (Eqs. C2-2a / C2-2b).

    Args:
        alpha_pr_pns: ``α·Pr/Pns`` — the factored axial demand ratio, with
            ``α = 1.0`` (LRFD) / ``1.6`` (ASD) and ``Pns = Fy·Ag``.

    Returns:
        ``τ_b`` in ``[0, 1]`` (``1.0`` up to the 0.5 threshold, then a parabola
        returning to ``0.0`` at ``α·Pr/Pns = 1``).
    """
    r = min(max(alpha_pr_pns, 0.0), 1.0)
    if r <= 0.5:
        return 1.0
    return 4.0 * r * (1.0 - r)


def notional_load(alpha: float, Y_i: float) -> float:
    """Notional load ``N_i = 0.002·α·Y_i`` (AISC 360-16 §C2.2b, Eq. C2-1).

    Applied laterally at each level as the frame out-of-plumbness; ``Y_i`` is the
    gravity load applied at that level from the governing load combination.

    Args:
        alpha: ``1.0`` (LRFD) or ``1.6`` (ASD).
        Y_i: Gravity load at the level, in model force units.

    Returns:
        The notional lateral load at that level, in model force units.
    """
    return 0.002 * alpha * Y_i


def cm_factor(m1: float, m2: float) -> float:
    """Equivalent-uniform-moment factor ``Cm = 0.6 − 0.4(M1/M2)`` (Eq. A-8-4).

    ``M1`` / ``M2`` are the **smaller / larger** end moments, positive for
    **single curvature** (same-sign end moments) and negative for reverse
    curvature.

    Returns:
        ``Cm`` (``1.0`` when *m2* vanishes — the no-bending limit).
    """
    if abs(m2) < 1e-15:
        return 1.0
    return 0.6 - 0.4 * (m1 / m2)


def b1_moment_amplification(cm: float, alpha: float, Pr: float, Pe1: float) -> float:
    """No-sway (P-δ) amplification ``B1 = Cm/(1 − α·Pr/Pe1) ≥ 1`` (Eq. A-8-3).

    ``Pe1 = π²EI*/(K1·L)²`` is the member's Euler load (``K1 = 1.0`` under the
    DAM) — compute it with
    :func:`fea_toolkit.capacity.stability.euler_buckling_load`.

    Returns:
        ``B1`` (floored at ``1.0``), or ``inf`` when ``α·Pr ≥ Pe1``.
    """
    if Pe1 <= 0.0:
        return float("inf")
    denom = 1.0 - alpha * Pr / Pe1
    if denom <= 0.0:
        return float("inf")
    return max(cm / denom, 1.0)


def b2_moment_amplification(alpha: float, P_story: float, Pe_story: float) -> float:
    """Sway (P-Δ) amplification ``B2 = 1/(1 − α·Pstory/Pe_story) ≥ 1`` (Eq. A-8-6).

    ``Pe_story = RM·Σ(HL/ΔH)`` — the story elastic buckling strength from a
    first-order lateral-load analysis.

    Returns:
        ``B2`` (floored at ``1.0``), or ``inf`` when ``α·Pstory ≥ Pe_story``.
    """
    if Pe_story <= 0.0:
        return float("inf")
    denom = 1.0 - alpha * P_story / Pe_story
    if denom <= 0.0:
        return float("inf")
    return max(1.0 / denom, 1.0)


def reduced_axial_stiffness(EA: float) -> float:
    """Reduced axial stiffness ``EA* = 0.8·EA`` (AISC 360-16 §C2.3(a)).

    Applied to **all** members (see the user note in §C2.3 — reducing only some
    members can distort the force redistribution).
    """
    return _AXIAL_STIFFNESS_FACTOR * EA


def reduced_flexural_stiffness(EI: float, tau_b: float = 1.0) -> float:
    """Reduced flexural stiffness ``EI* = 0.8·τ_b·EI`` (AISC 360-16 §C2.3(b))."""
    return _FLEXURAL_STIFFNESS_FACTOR * tau_b * EI


def h1_interaction(
    Pr: float,
    Pc: float,
    Mrx: float,
    Mcx: float,
    Mry: float = 0.0,
    Mcy: float = 1.0,
) -> CapacityResult:
    """Flexure + compression interaction (AISC 360-16 §H1.1, Eqs. H1-1a/b).

    For doubly/singly symmetric members subject to flexure and compression:

    * ``Pr/Pc ≥ 0.2`` → ``Pr/Pc + (8/9)(Mrx/Mcx + Mry/Mcy) ≤ 1.0``;
    * ``Pr/Pc < 0.2`` → ``Pr/(2Pc) + (Mrx/Mcx + Mry/Mcy) ≤ 1.0``.

    Args:
        Pr: Required axial strength (compression).
        Pc: Available axial compressive strength.
        Mrx: Required major-axis flexural strength.
        Mcx: Available major-axis flexural strength.
        Mry: Required minor-axis flexural strength (default 0).
        Mcy: Available minor-axis flexural strength (default 1 — degenerates
            cleanly when only major-axis bending is checked).

    Returns:
        A :class:`CapacityResult` with ``value = 1.0`` (the interaction limit),
        ``demand = dcr = utilisation`` and ``clause_key = "AISC360:H1.1"``.
    """
    pr_pc = Pr / Pc if Pc > 0.0 else float("inf")
    if Pc <= 0.0 or Mcx <= 0.0 or Mcy <= 0.0:
        return CapacityResult(
            value=1.0,
            units="",
            demand=float("inf"),
            dcr=float("inf"),
            governing_clause="AISC 360-16 §H1.1",
            clause_key="AISC360:H1.1",
            extra={"pr_pc": pr_pc},
        )
    bending = abs(Mrx) / Mcx + abs(Mry) / Mcy
    util = pr_pc + (8.0 / 9.0) * bending if pr_pc >= 0.2 else 0.5 * pr_pc + bending
    return CapacityResult(
        value=1.0,
        units="",
        demand=util,
        dcr=util,
        governing_clause="AISC 360-16 §H1.1",
        clause_key="AISC360:H1.1",
        extra={
            "pr_pc": pr_pc,
            "bending": bending,
            "governs": "axial" if pr_pc >= 0.2 else "bending",
        },
    )
