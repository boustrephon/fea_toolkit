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

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from ..model.tree_utils import collect_descendants, get_root_parent
from ._common import CapacityResult
from .stability import euler_buckling_load

if TYPE_CHECKING:
    from ..model.sap_data import SAPModelData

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


# ═══════════════════════════════════════════════════════════════
# Member capacities (§E3 compression, §F2 flexure) + the H1 wiring
# ═══════════════════════════════════════════════════════════════


def flexural_buckling_stress(Fy: float, Fe: float) -> float:
    """Critical compressive stress ``Fcr`` (AISC 360-16 §E3, Eqs. E3-2/E3-3).

    ``Fe = π²E/(KL/r)²`` is the elastic buckling stress; ``Fcr`` switches
    between the inelastic curve ``0.658^(Fy/Fe)·Fy`` and the elastic curve
    ``0.877·Fe`` at the ``Fy/Fe = 2.25`` boundary (``KL/r = 4.71·√(E/Fy)``).

    Args:
        Fy: Yield stress, model stress units.
        Fe: Elastic buckling stress, model stress units.

    Returns:
        ``Fcr`` in model stress units, or ``0.0`` when ``Fy`` or ``Fe`` is not
        positive.
    """
    if Fy <= 0.0 or Fe <= 0.0:
        return 0.0
    lam = Fy / Fe
    if lam <= 2.25:
        return 0.658**lam * Fy
    return 0.877 * Fe


def column_strength(Fy: float, Fe: float, Ag: float) -> float:
    """Nominal compressive strength ``Pn = Fcr·Ag`` (AISC 360-16 §E3).

    Args:
        Fy: Yield stress, model stress units.
        Fe: Elastic buckling stress, model stress units (compute it from
            :func:`fea_toolkit.capacity.stability.euler_buckling_load` as
            ``P_e / Ag``).
        Ag: Gross cross-sectional area, model length² units.

    Returns:
        ``Pn`` in model force units.
    """
    return flexural_buckling_stress(Fy, Fe) * max(Ag, 0.0)


def plastic_moment(Fy: float, Z: Optional[float]) -> float:
    """Nominal plastic flexural strength ``Mp = Fy·Z`` (AISC 360-16 §F2).

    The compact-section plastic limit for a doubly symmetric member with full
    lateral support (``Lb = 0``).  Lateral-torsional buckling of an unbraced
    length is the :func:`flexural_strength` reduction below; local buckling of
    noncompact/slender flanges and webs is still not applied.

    Args:
        Fy: Yield stress, model stress units.
        Z: Plastic section modulus, model length³ units.

    Returns:
        ``Mp`` in model force × length units, or ``0.0`` when ``Fy`` or ``Z`` is
        not positive.
    """
    if Fy <= 0.0 or not Z or Z <= 0.0:
        return 0.0
    return Fy * Z


def flexural_strength(
    Fy: float,
    E: float,
    Zx: float,
    Sx: float,
    Iy: float,
    A: float,
    J: float,
    h0: float,
    Lb: float,
    Cb: float = 1.0,
) -> float:
    """Nominal flexural strength ``Mn`` (AISC 360-16 §F2), incl. lateral-torsional buckling.

    Doubly symmetric compact I-shape bent about its strong axis.  ``Mn`` is the
    lesser of the plastic moment ``Mp = Fy·Zx`` and the LTB limit, selected by
    the unbraced length ``Lb`` against the limiting lengths:

    * ``Lb ≤ Lp`` → ``Mn = Mp`` (plastic);
    * ``Lp < Lb ≤ Lr`` → ``Mn = Cb[Mp − (Mp − 0.7Fy·Sx)(Lb − Lp)/(Lr − Lp)]``
      (inelastic LTB);
    * ``Lb > Lr`` → ``Mn = Fcr·Sx`` (elastic LTB, Eq. F2-4), floored at ``Mp``.

    ``rts`` (the LTB radius of gyration) is computed from the I-shape warping
    approximation ``Cw ≈ Iy·h0²/4`` (web term neglected):
    ``rts = √(Iy·h0 / (2·Sx))``.  ``h0`` is the flange-centroid distance
    (``depth − tf``).  ``c = 1.0`` for a doubly symmetric I-shape, so the ``Lr``
    expression (Eq. F2-6) uses that value.

    Args:
        Fy: Yield stress, model stress units.
        E: Elastic modulus, model stress units.
        Zx: Plastic section modulus about the strong axis, model length³ units.
        Sx: Elastic section modulus about the strong axis, model length³ units.
        Iy: Moment of inertia about the weak axis, model length⁴ units.
        A: Cross-sectional area, model length² units.
        J: Torsional constant, model length⁴ units.
        h0: Distance between flange centroids (``depth − tf``), model length units.
        Lb: Unbraced length for LTB, model length units (``0`` → fully supported).
        Cb: Lateral-torsional buckling modification factor (``1.0``).

    Returns:
        ``Mn`` in model force × length units, or ``0.0`` when ``Fy``/``Zx`` are
        not positive or an LTB-relevant input is not positive.
    """
    Mp = plastic_moment(Fy, Zx)
    if Mp <= 0.0 or Lb <= 0.0:
        return Mp  # fully supported (Lb = 0) → plastic limit; or no plastic strength
    if not all(v > 0.0 for v in (E, Sx, Iy, A, J, h0)):
        return 0.0  # cannot check LTB without a positive property — no fabricated strength

    ry = math.sqrt(Iy / A)
    rts = math.sqrt(Iy * h0 / (2.0 * Sx))
    Lp = 1.76 * ry * math.sqrt(E / Fy)

    c = J / (Sx * h0)
    Lr = (
        1.95 * rts * (E / (0.7 * Fy)) * math.sqrt(c + math.sqrt(c * c + 6.76 * (0.7 * Fy / E) ** 2))
    )

    if Lb <= Lp:
        return Mp
    if Lb <= Lr:
        mn = Cb * (Mp - (Mp - 0.7 * Fy * Sx) * (Lb - Lp) / (Lr - Lp))
        return min(mn, Mp)
    fcr = Cb * math.pi**2 * E / (Lb / rts) ** 2 * math.sqrt(1 + 0.078 * c * (Lb / rts) ** 2)
    return min(fcr * Sx, Mp)


def _i_section_flexure(sec) -> Optional[tuple[float, float]]:
    """Return ``(Sx, h0)`` for a doubly symmetric I-section, or ``None``.

    ``Sx`` is the section's elastic strong-axis modulus, derived from
    ``2·I33/depth`` when ``S33`` is absent; ``h0 = depth − tf``.  Returns ``None``
    when the section has no usable ``depth``/``tf`` (a plain :class:`Section`
    rather than an :class:`ISection`), so :func:`member_design_check` can fall
    back to the plastic moment rather than fabricate an LTB check.
    """
    depth = getattr(sec, "depth", None)
    tf = getattr(sec, "tf", None)
    if not depth or not tf or depth <= 0.0 or tf <= 0.0 or tf >= depth:
        return None
    sx = sec.S33 if (sec.S33 and sec.S33 > 0.0) else None
    if sx is None:
        i33 = sec.I33 or 0.0
        sx = 2.0 * i33 / depth if i33 > 0.0 else 0.0
    h0 = depth - tf
    if sx <= 0.0 or h0 <= 0.0:
        return None
    return sx, h0


@dataclass
class MemberDesignResult:
    """Per-member AISC 360-16 §H1 interaction result (``K = 1``, DAM).

    Attributes:
        elem_id: Root (parent) member ID the check resolved to.
        section: Section name.
        Pr: Required axial compressive strength (model force units).
        Pn: Nominal compressive strength ``Fcr·Ag`` (§E3).
        Pc: Available compressive strength ``φc·Pn``.
        Mrx: Required major-axis flexural strength (model force × length units).
        Mnx: Nominal major-axis flexural strength ``Fy·Z33`` (§F2).
        Mcx: Available major-axis flexural strength ``φb·Mnx``.
        Mry: Required minor-axis flexural strength.
        Mny: Nominal minor-axis flexural strength ``Fy·Z22`` (§F2).
        Mcy: Available minor-axis flexural strength ``φb·Mny``.
        dcr: §H1.1 interaction utilisation (``≤ 1.0`` acceptable).
        phi_c: Axial resistance factor (``0.90`` LRFD).
        phi_b: Flexural resistance factor (``0.90`` LRFD).
        clause_key: Stable clause identifier (``"AISC360:H1.1"``).
    """

    elem_id: str
    section: str
    Pr: float
    Pn: float
    Pc: float
    Mrx: float
    Mnx: float
    Mcx: float
    Mry: float
    Mny: float
    Mcy: float
    dcr: float
    phi_c: float = 0.90
    phi_b: float = 0.90
    clause_key: str = "AISC360:H1.1"


def _resolve_demand(
    root: str, demand: dict[str, float], elements: dict, by_magnitude: bool
) -> float:
    """Resolve a member's governing demand across its root and active leaves.

    Args:
        root: Root (parent) member ID.
        demand: ``{element_id: value}``, keyed by root or any active leaf.
        elements: The model's ``frame_elements`` map.
        by_magnitude: ``True`` selects the largest-magnitude value (bending);
            ``False`` selects the largest signed value (compressive-positive
            axial, mirroring :func:`member_stability`).

    Returns:
        The governing demand, or ``0.0`` when nothing is recorded.
    """
    if not demand:
        return 0.0
    if root in demand:
        return float(demand[root])
    leaves = collect_descendants(root, elements)
    values = [demand[leaf] for leaf in leaves if leaf in demand]
    if not values:
        return 0.0
    return max(values, key=abs) if by_magnitude else max(values)


def member_design_check(
    md: SAPModelData,
    member_ids,
    *,
    axial_demand: dict[str, float],
    moment_major: Optional[dict[str, float]] = None,
    moment_minor: Optional[dict[str, float]] = None,
    Lb: Optional[dict[str, float]] = None,
    k: float = 1.0,
    phi_c: float = 0.90,
    phi_b: float = 0.90,
) -> list[MemberDesignResult]:
    """Per-member §H1 interaction DCR at ``K = 1`` — the DAM's design step.

    Feeds the second-order (rigorous) or B1/B2-amplified (Appendix 8) demands
    into the member checks, in model units:

    * **§E3 column strength** — ``Pn = Fcr·Ag`` from the weak-axis elastic
      buckling stress ``Fe = P_e/Ag`` (``P_e`` from
      :func:`~fea_toolkit.capacity.stability.euler_buckling_load`, ``K = 1``);
    * **§F2 flexural strength** — ``Mny = Fy·Z22`` (plastic); ``Mnx`` is the
      :func:`flexural_strength` (incl. lateral-torsional buckling) when *Lb* is
      supplied for an I-section, otherwise the plastic ``Fy·Z33`` (fully
      supported);
    * **§H1.1 interaction** — :func:`h1_interaction` with the available
      strengths ``Pc = φc·Pn``, ``Mcx = φb·Mnx``, ``Mcy = φb·Mny``.

    Each *member_id* is resolved to its **root parent** (as
    :func:`member_stability` does), so a subdivided member is checked once
    against the parent's unsupported length and section.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        member_ids: Frame element IDs to check (leaves or roots).
        axial_demand: ``{element_id: compressive axial force}``, compressive-
            positive, keyed by root or active leaf.
        moment_major: ``{element_id: major-axis moment}`` (local 3-3 axis),
            keyed by root or leaf.
        moment_minor: ``{element_id: minor-axis moment}`` (local 2-2 axis),
            keyed by root or leaf.
        Lb: ``{element_id: unbraced length for lateral-torsional buckling}``,
            keyed by root or leaf.  When absent for a member (or the section is
            not an I-section), the major-axis flexural strength falls back to
            the plastic moment (the fully-supported limit).
        k: Effective length factor (``1.0`` — the DAM convention).
        phi_c: Axial resistance factor (``0.90`` LRFD).
        phi_b: Flexural resistance factor (``0.90`` LRFD).

    Returns:
        One :class:`MemberDesignResult` per unique root parent (first-seen
        order).  Members whose section, material, ``E_mod`` or ``Fy`` is missing
        are skipped rather than given fabricated capacities.
    """
    moment_major = moment_major or {}
    moment_minor = moment_minor or {}
    Lb = Lb or {}

    elements = md.frame_elements
    assignments = md.frame_assignments
    nodes = md.nodes
    materials = md.materials
    sections = md.sections

    seen: set[str] = set()
    roots: list[str] = []
    for mid in member_ids:
        root = get_root_parent(mid, elements) or mid
        if root not in seen:
            seen.add(root)
            roots.append(root)

    results: list[MemberDesignResult] = []
    for root in roots:
        elem = elements.get(root)
        if elem is None:
            continue

        sec_name = assignments.get(root)
        if not sec_name:
            for leaf in collect_descendants(root, elements):
                sec_name = assignments.get(leaf)
                if sec_name:
                    break
        sec = sections.get(sec_name) if sec_name else None
        if sec is None:
            continue

        mat = materials.get(sec.material)
        if mat is None:
            continue
        E = mat.E_mod
        Fy = mat.Fy
        if not E or E <= 0.0 or not Fy or Fy <= 0.0:
            continue

        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if length < 1e-12:
            continue

        A = (sec.A or 0.0) if (sec.A or 0.0) > 0 else 0.0
        i22 = sec.I22 or 0.0

        # §E3 column strength — weak-axis (I22) buckling governs an unbraced
        # column; Fe = Pe/Ag.
        p_e = euler_buckling_load(E, i22, k, length)
        fe = p_e / A if A > 0.0 else 0.0
        pn = column_strength(Fy, fe, A)
        pc = phi_c * pn

        # §F2 flexural strengths.  The major-axis capacity is the full §F2
        # flexural strength (incl. lateral-torsional buckling) when an unbraced
        # length and an I-section are available; otherwise the plastic moment
        # (the fully-supported limit).  LTB never governs minor-axis bending.
        mny = plastic_moment(Fy, sec.Z22)
        mcy = phi_b * mny

        lb = _resolve_demand(root, Lb, elements, by_magnitude=True)
        flex = _i_section_flexure(sec) if lb > 0.0 else None
        if flex is not None:
            sx, h0 = flex
            mnx = flexural_strength(Fy, E, sec.Z33, sx, sec.I22, A, sec.J or 0.0, h0, lb)
        else:
            mnx = plastic_moment(Fy, sec.Z33)
        mcx = phi_b * mnx

        pr = _resolve_demand(root, axial_demand, elements, by_magnitude=False)
        mrx = abs(_resolve_demand(root, moment_major, elements, by_magnitude=True))
        mry = abs(_resolve_demand(root, moment_minor, elements, by_magnitude=True))

        dcr = h1_interaction(pr, pc, mrx, mcx, mry, mcy).dcr

        results.append(
            MemberDesignResult(
                elem_id=root,
                section=sec_name,
                Pr=pr,
                Pn=pn,
                Pc=pc,
                Mrx=mrx,
                Mnx=mnx,
                Mcx=mcx,
                Mry=mry,
                Mny=mny,
                Mcy=mcy,
                dcr=dcr,
                phi_c=phi_c,
                phi_b=phi_b,
            )
        )
    return results
