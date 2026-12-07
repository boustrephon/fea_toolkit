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

    ``M1`` / ``M2`` are the **smaller / larger** end moments.  The ratio is
    **positive for reverse (double) curvature** and **negative for single
    curvature** (AISC 360-16 Eq. A-8-4 user note).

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
    # A negative axial demand (tension) must not act as compression credit —
    # §H1 is the compression + bending check, so a member in tension clamps to
    # zero axial utilisation rather than reducing its bending utilisation.
    Pr = max(Pr, 0.0)
    pr_pc = Pr / Pc if Pc > 0.0 else (float("inf") if Pr > 0.0 else 0.0)
    # A nonzero demand with no positive capacity is infinite utilisation; a zero
    # demand contributes nothing and must not require a positive capacity — a
    # member with no bending demand is checked on axial alone even when its
    # bending capacity is absent (e.g. no plastic modulus supplied).
    if (
        (Pr > 0.0 and Pc <= 0.0)
        or (abs(Mrx) > 0.0 and Mcx <= 0.0)
        or (abs(Mry) > 0.0 and Mcy <= 0.0)
    ):
        return CapacityResult(
            value=1.0,
            units="",
            demand=float("inf"),
            dcr=float("inf"),
            governing_clause="AISC 360-16 §H1.1",
            clause_key="AISC360:H1.1",
            extra={"pr_pc": pr_pc},
        )
    # Omit zero-demand bending terms so a zero ``Mrx``/``Mry`` does not require a
    # positive ``Mcx``/``Mcy``.
    bending = 0.0
    if abs(Mrx) > 0.0:
        bending += abs(Mrx) / Mcx
    if abs(Mry) > 0.0:
        bending += abs(Mry) / Mcy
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

    Raises:
        ValueError: If ``Lb`` is negative — a negative unbraced length is not a
            valid LTB input and must not be read as "fully supported".
    """
    if Lb < 0.0:
        raise ValueError(
            f"flexural_strength: Lb must be >= 0 (got {Lb!r}); a negative unbraced "
            "length is not a valid lateral-torsional-buckling input"
        )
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
    when the section is **not** an I-section (a box, pipe, channel, … — the
    I-section LTB formula does not apply) or has no usable ``depth``/``tf``
    (a plain :class:`Section` rather than an :class:`ISection`).
    :func:`member_design_check` only calls this for an I-section (``shape_id ==
    "I"``) with a positive ``Lb``, so a ``None`` return there means the member is
    **unavailable** (skipped), never given the unreduced plastic moment; a
    non-I section falls through to the plastic moment without calling this.
    """
    if getattr(sec, "shape_id", None) != "I":
        return None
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
        elem_id: The member ID — a root (parent) element, or a ``member_groups``
            label the check combined several roots into.
        leaves: The sorted active leaf element IDs whose forces were enveloped
            into this member's demands.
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
    leaves: tuple = ()


def _resolve_member_demand(
    label: str,
    roots: list[str],
    demand: dict[str, float],
    elements: dict,
    by_magnitude: bool,
) -> float:
    """Resolve a member's governing demand across its roots and active leaves.

    Args:
        label: The member's id — a root element, or a ``member_groups`` label.
        roots: The root element ids the member spans (one for a plain member).
        demand: ``{element_id: value}``, keyed by the label, a root, or any
            active leaf.
        elements: The model's ``frame_elements`` map.
        by_magnitude: ``True`` selects the largest-magnitude value (bending);
            ``False`` selects the largest signed value (compressive-positive
            axial, mirroring :func:`member_stability`).

    Returns:
        The governing demand, or ``0.0`` when nothing is recorded.
    """
    if not demand:
        return 0.0
    if label in demand:
        return float(demand[label])
    values: list[float] = []
    for root in roots:
        if root in demand:
            values.append(float(demand[root]))
            continue
        values.extend(
            float(demand[leaf]) for leaf in collect_descendants(root, elements) if leaf in demand
        )
    if not values:
        return 0.0
    return max(values, key=abs) if by_magnitude else max(values)


def _members_to_check(
    member_ids, member_groups: Optional[dict[str, list[str]]], elements: dict
) -> list[tuple[str, list[str]]]:
    """Resolve the selection (+ optional groups) to ``[(label, [roots])]``.

    Each ``member_groups`` entry ``{label: [ids]}`` becomes one combined member
    — the union of the listed elements' roots — checked once.  Every *member_id*
    not already covered by a group becomes its own single-root member.  Order is
    groups first (declaration order), then the remaining selection.

    Args:
        member_ids: Frame element IDs the step was scoped to (leaves or roots).
        member_groups: ``{label: [element ids]}`` declaring combined members.
        elements: The model's ``frame_elements`` map.

    Returns:
        ``[(label, [root ids])]`` — one entry per design member.
    """
    groups = member_groups or {}
    members: list[tuple[str, list[str]]] = []
    covered: set[str] = set()
    for label, ids in groups.items():
        if label in elements:
            # A group label that doubles as an element id would let the
            # ``label in demand`` shortcut bypass the group's element envelope
            # (a key that is both a group name and an element id is ambiguous),
            # so reject the collision outright.
            raise ValueError(
                f"member_groups label {label!r} collides with a frame element id; "
                "choose a label that is not an element id"
            )
        roots: list[str] = []
        for mid in ids:
            root = get_root_parent(mid, elements) or mid
            if root not in roots:
                roots.append(root)
            covered.add(root)
        if roots:
            members.append((label, roots))
    for mid in member_ids:
        root = get_root_parent(mid, elements) or mid
        if root in covered:
            continue
        covered.add(root)
        members.append((root, [root]))
    return members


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
    member_groups: Optional[dict[str, list[str]]] = None,
) -> list[MemberDesignResult]:
    """Per-member §H1 interaction DCR at ``K = 1`` — the DAM's design step.

    Feeds the second-order (rigorous) or B1/B2-amplified (Appendix 8) demands
    into the member checks, in model units:

    * **§E3 column strength** — ``Pn = Fcr·Ag`` from the elastic buckling
      stress about the **weaker** of the two local axes (the smaller
      ``Fe = P_e/Ag``, with ``P_e`` from
      :func:`~fea_toolkit.capacity.stability.euler_buckling_load`, ``K = 1``);
    * **§F2 flexural strength** — ``Mny = Fy·Z22`` (plastic); ``Mnx`` is the
      :func:`flexural_strength` (incl. lateral-torsional buckling) when *Lb* is
      supplied for an I-section, otherwise the plastic ``Fy·Z33`` (fully
      supported).  An I-section with a positive ``Lb`` but no ``depth``/``tf``
      geometry is **skipped** rather than given the unreduced plastic moment;
    * **§H1.1 interaction** — :func:`h1_interaction` with the available
      strengths ``Pc = φc·Pn``, ``Mcx = φb·Mnx``, ``Mcy = φb·Mny``.

    Each *member_id* is resolved to its **root parent** (as
    :func:`member_stability` does), so a subdivided member is checked once
    against the parent's unsupported length and section.  An optional
    *member_groups* map further combines several **collinear roots** — the case
    where one physical member was authored as a string of connected elements
    (e.g. a column broken at every floor, or a beam split at an intermediate
    load point) — into a single member: its demands are enveloped over all the
    listed elements and its length is their summed span.

    The demand dicts are taken **as supplied**.  They typically come from
    :func:`member_demands_from_forces`, which reduces each element's two **end**
    forces (not interior stations) — so a member whose governing moment is
    interior must be subdivided (so that station becomes an element boundary) or
    have its demand supplied explicitly; see that helper's note.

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
            the plastic moment (the fully-supported limit).  A **negative**
            value raises; a positive value on an I-section whose ``depth``/``tf``
            are missing skips the member rather than giving it the unreduced
            plastic moment.
        member_groups: ``{label: [element ids]}`` — combine each listed string
            of (typically collinear) elements into one design member, checked
            once under the *label*.  The listed ids may be roots or leaves; each
            is resolved to its root, the group's demands are enveloped over all
            of them, and its length is the sum of their spans.  The group is
            assumed **uniform-section** — the first element's section is used for
            the whole chain (a stepped/tapered member is out of scope).  Elements
            not in any group are checked individually.
        k: Effective length factor (``1.0`` — the DAM convention).
        phi_c: Axial resistance factor (``0.90`` LRFD).
        phi_b: Flexural resistance factor (``0.90`` LRFD).

    Returns:
        One :class:`MemberDesignResult` per design member — each ``member_groups``
        label first (declaration order), then each un-grouped root parent — in
        first-seen order.  Members whose section, material, ``E_mod``, ``Fy``
        or a flexural inertia (``I33``/``I22``) is missing or nonpositive — or
        an I-section carrying a positive ``Lb`` but no ``depth``/``tf`` geometry
        — are skipped rather than given fabricated capacities.

    Raises:
        ValueError: If a member's resolved ``Lb`` is negative.
    """
    moment_major = moment_major or {}
    moment_minor = moment_minor or {}
    Lb = Lb or {}

    elements = md.frame_elements
    assignments = md.frame_assignments
    nodes = md.nodes
    materials = md.materials
    sections = md.sections

    results: list[MemberDesignResult] = []
    for label, roots in _members_to_check(member_ids, member_groups, elements):
        # Section — the first root (or its leaf) with an assignment.  A grouped
        # member is assumed to share one section (a stepped member is out of scope).
        sec_name = ""
        for root in roots:
            sec_name = assignments.get(root) or ""
            if sec_name:
                break
            for leaf in collect_descendants(root, elements):
                sec_name = assignments.get(leaf) or ""
                if sec_name:
                    break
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

        # Length — a single root's span, or the summed spans of a grouped
        # (collinear chain) member, so §E3 sees the member's end-to-end length.
        length = 0.0
        for root in roots:
            elem = elements.get(root)
            if elem is None:
                continue
            ni = nodes.get(elem.node_i)
            nj = nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            length += math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if length < 1e-12:
            continue

        leaves = tuple(
            sorted({leaf for root in roots for leaf in collect_descendants(root, elements)})
        )

        A = (sec.A or 0.0) if (sec.A or 0.0) > 0 else 0.0
        i33 = sec.I33 or 0.0
        i22 = sec.I22 or 0.0

        # §E3 column strength — flexural buckling about **both** local axes;
        # the weaker axis (the smaller elastic buckling stress ``Fe = Pe/Ag``)
        # governs.  A nonpositive inertia about either axis means the section
        # data is incomplete, so the member is skipped rather than discarding
        # that (zero-Euler-load) axis and checking only the other — which would
        # fabricate a passing result from a zero-stiffness axis.
        if i33 <= 0.0 or i22 <= 0.0:
            continue
        p_e_candidates = [euler_buckling_load(E, inertia, k, length) for inertia in (i33, i22)]
        p_e_governing = min(p_e_candidates)
        fe = p_e_governing / A if A > 0.0 else 0.0
        pn = column_strength(Fy, fe, A)
        pc = phi_c * pn

        # §F2 flexural strengths.  The major-axis capacity is the full §F2
        # flexural strength (incl. lateral-torsional buckling) when an unbraced
        # length and an I-section are available; otherwise the plastic moment
        # (the fully-supported limit).  LTB never governs minor-axis bending.
        mny = plastic_moment(Fy, sec.Z22)
        mcy = phi_b * mny

        lb = _resolve_member_demand(label, roots, Lb, elements, by_magnitude=True)
        if lb < 0.0:
            raise ValueError(
                f"member_design_check: negative unbraced length {lb!r} for member "
                f"{label!r} is invalid"
            )
        if lb > 0.0 and getattr(sec, "shape_id", None) == "I":
            flex = _i_section_flexure(sec)
            if flex is None:
                # A positive Lb on an I-section must reduce the major-axis
                # capacity for lateral-torsional buckling; with no usable
                # depth/tf geometry the member is unavailable, never silently
                # given the unreduced plastic moment.
                continue
            sx, h0 = flex
            mnx = flexural_strength(Fy, E, sec.Z33, sx, sec.I22, A, sec.J or 0.0, h0, lb)
        else:
            mnx = plastic_moment(Fy, sec.Z33)
        mcx = phi_b * mnx

        pr = _resolve_member_demand(label, roots, axial_demand, elements, by_magnitude=False)
        mrx = abs(_resolve_member_demand(label, roots, moment_major, elements, by_magnitude=True))
        mry = abs(_resolve_member_demand(label, roots, moment_minor, elements, by_magnitude=True))

        dcr = h1_interaction(pr, pc, mrx, mcx, mry, mcy).dcr

        results.append(
            MemberDesignResult(
                elem_id=label,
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
                leaves=leaves,
            )
        )
    return results


def _end_component(entry: dict[str, float], component: str, end: str) -> float:
    """One local end-force component, preferring the explicit ``*_local`` alias.

    :meth:`~fea_toolkit.io.results_repository.ResultsRepository.element_forces`
    exposes each component both under its bare key (``fx_i``) and, when the
    value is element-local, under a ``{component}_{end}_local`` alias.  A local
    archive's bare arrays *are* the local values, but a legacy global archive
    may carry only the explicit aliases — so read the alias first and fall back.

    Args:
        entry: One element's ``{component_end: value}`` force map.
        component: ``"fx"`` / ``"fy"`` / ``"fz"`` / ``"mx"`` / ``"my"`` / ``"mz"``.
        end: ``"i"`` or ``"j"``.

    Returns:
        The component value, or ``0.0`` when the archive did not record it.
    """
    key = f"{component}_{end}"
    value = entry.get(f"{key}_local")
    if value is None:
        value = entry.get(key)
    return 0.0 if value is None else float(value)


def member_demands_from_forces(
    forces: dict[str, dict[str, float]],
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    """Reduce solved element end-forces to per-element AISC design demands.

    The bridge between a solved case's element forces and
    :func:`member_design_check`: each element's two end forces collapse to one
    governing value per demand, keyed by element id, ready for
    :func:`member_design_check` to envelope across a member's sub-elements
    (``collect_descendants`` leaves) and resolve to the root member.

    Sign conventions follow the toolkit's local-force layout (the
    ``eleResponse(tag, "localForces")`` 12-component order
    ``(N, Vy, Vz, T, My, Mz)`` per end, see :func:`member_force_at_t`):

    * **axial** — ``max(0, fx_i, −fx_j)``, the compressive force.  The local
      ``fx`` is **compression-positive** at the I-end (verified: a compressed
      column yields ``fx_i = +P``), but the J-end can carry the compression in
      an archive whose I-end value is absent or not the compression sample, so
      the negated J-end force is also admitted.  A member in tension clamps to
      ``0.0`` (``§H1`` is the compression + bending check).
    * **moment_major** — ``max(|mz_i|, |mz_j|)``, the strong-axis (local 3-3)
      moment.
    * **moment_minor** — ``max(|my_i|, |my_j|)``, the weak-axis (local 2-2)
      moment.

    The envelope is over each element's two **end** forces only.  A member whose
    governing bending moment is *interior* (e.g. a beam under a distributed
    load) is therefore captured only when the member is subdivided so that the
    interior station becomes an element boundary — the span-load subdivision
    does this for disp-based elements; a single un-subdivided force/elastic
    element under a distributed load reports only its end moments.  Feed
    interior stations via :func:`member_force_at_t` (with the recorded span
    loads) when the governing section is interior.

    Args:
        forces: ``{elem_id: {component_end: value}}`` as
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.element_forces`
            returns it (local end forces).

    Returns:
        ``(axial, moment_major, moment_minor)`` — three ``{elem_id: value}``
        dicts in model units (forces, and force × length).  The same three keys
        :func:`member_design_check` takes as its ``axial_demand`` /
        ``moment_major`` / ``moment_minor`` parameters.
    """
    axial: dict[str, float] = {}
    moment_major: dict[str, float] = {}
    moment_minor: dict[str, float] = {}

    for elem_id, entry in forces.items():
        # Compression is carried by whichever end reports it: the I-end is
        # compression-positive (``fx_i = +P``), but the J-end may carry the
        # compression in an archive where the I-end value is absent or not the
        # compression sample — so also admit the negated J-end force.
        axial[elem_id] = max(
            0.0,
            _end_component(entry, "fx", "i"),
            -_end_component(entry, "fx", "j"),
        )
        moment_major[elem_id] = max(
            abs(_end_component(entry, "mz", "i")), abs(_end_component(entry, "mz", "j"))
        )
        moment_minor[elem_id] = max(
            abs(_end_component(entry, "my", "i")), abs(_end_component(entry, "my", "j"))
        )

    return axial, moment_major, moment_minor
