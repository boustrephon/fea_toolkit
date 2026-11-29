"""Member-scale second-order (P-δ) stability — Euler buckling and moment amplification.

This module is the **member** counterpart to the story stability coefficient
``θ`` in :mod:`fea_toolkit.model.storey_response`.  Where ``θ`` screens the
*system* (P-Δ sway), these functions screen the *member* (P-δ bowing): the
Euler buckling load ``P_e = π²EI/(kL)²`` and the no-sway moment-amplification
factor ``B1 = Cm/(1 − P_r/P_e)`` — the member-level ingredient of the
Direct Analysis Method (AISC 360 §C).  Both are **first-order estimates** of
the second-order effect — screening flags, not a substitute for a second-order
(P-Δ/P-δ) analysis.

Parent scoping
--------------
:func:`member_stability` resolves each member to its **root parent** (via
:func:`~fea_toolkit.model.tree_utils.get_root_parent`) so that a member
subdivided into children is checked against the parent's **unsupported
length**, never a child's fragmented length — slenderness is a property of
the unsupported length, not the mesh.  The section (E, I, A) is inherited by
the children, so it is resolved from either the root or a leaf.

Unit convention
---------------
``E`` is the material elastic modulus in model stress units; ``I``, ``A`` and
``L`` are in model units.  ``P_e`` is returned in model force units.  Axial
forces are **compressive-positive**.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from ..model.tree_utils import collect_descendants, get_root_parent

if TYPE_CHECKING:
    from ..model.sap_data import SAPModelData

# ── Pure mechanics ──


def euler_buckling_load(E: float, inertia: float, k: float, L: float) -> float:
    """Elastic flexural buckling load ``P_e = π²EI/(kL)²``.

    Args:
        E: Elastic modulus, in model stress units.
        inertia: Moment of inertia about the buckling axis, in model length⁴
            units.
        k: Effective length factor (``1.0`` = pinned–pinned; the Direct
            Analysis Method convention).
        L: Unsupported length, in model length units.

    Returns:
        The Euler buckling load in model force units, or ``0.0`` when any of
        ``E``, ``inertia``, ``k`` or ``L`` is not positive.
    """
    if E <= 0.0 or inertia <= 0.0 or k <= 0.0 or L <= 0.0:
        return 0.0
    return math.pi**2 * E * inertia / (k * L) ** 2


def slenderness_ratio(k: float, L: float, inertia: float, A: float) -> float:
    """Non-dimensional slenderness ``λ = kL/r`` with ``r = √(I/A)``.

    Args:
        k: Effective length factor.
        L: Unsupported length, in model length units.
        inertia: Moment of inertia about the buckling axis, in model length⁴
            units.
        A: Cross-sectional area, in model length² units.

    Returns:
        The slenderness ratio, or ``float("inf")`` when ``k``, ``L``, ``A`` or
        ``inertia`` is not positive (no meaningful slenderness).
    """
    if k <= 0.0 or L <= 0.0 or A <= 0.0 or inertia <= 0.0:
        return float("inf")
    r = math.sqrt(inertia / A)
    return (k * L) / r if r > 0.0 else float("inf")


def moment_amplification_factor(p: float, p_e: float, cm: float = 1.0) -> float:
    """No-sway moment-amplification factor ``B1 = Cm/(1 − P/P_e)``.

    The first-order estimate of the member P-δ amplification of the bending
    moment.  ``Cm`` is the equivalent-uniform-moment factor (``1.0`` for a
    uniform moment, lower for a reverse-curvature gradient).

    Args:
        p: Compressive axial force (compressive-positive), in model force units.
        p_e: Euler buckling load (see :func:`euler_buckling_load`).
        cm: Equivalent-uniform-moment factor.

    Returns:
        The amplification factor, floored at ``1.0`` for finite results
        (``B1`` never reduces the moment), or ``float("inf")`` when ``P_e`` is
        not positive or ``P ≥ P_e`` (the elastic buckling load is reached, so
        the first-order amplification diverges).
    """
    if p_e <= 0.0:
        return float("inf")
    denom = 1.0 - p / p_e
    if denom <= 0.0:
        return float("inf")
    return max(cm / denom, 1.0)


# ── Member-level check ──


@dataclass
class MemberStabilityResult:
    """P-δ stability screening result for one member (root parent).

    Attributes:
        elem_id: Root (parent) member ID the check was resolved to.
        section: Section name.
        length: Unsupported length ``L`` (the parent's node-to-node length).
        E: Elastic modulus used, in model stress units.
        inertia: Moment of inertia about the buckling axis, in model length⁴
            units.
        A: Cross-sectional area, in model length² units — ``0.0`` when the
            section has no positive area (the area-dependent results below are
            then unavailable rather than fabricated).
        radius_of_gyration: ``r = √(I/A)`` in model length units, or
            ``float("inf")`` when the area is not positive.
        slenderness: ``λ = kL/r`` (dimensionless), or ``float("inf")`` when the
            area (or inertia) is not positive.
        p_e: Euler buckling load ``P_e`` in model force units.
        p_demand: Compressive axial demand ``N`` in model force units.
        axial_ratio: ``N/P_e`` — the P-δ amplification denominator's
            ``P_r/P_e`` (dimensionless).
        amplification: ``B1 = Cm/(1 − N/P_e)`` — the P-δ moment-amplification
            factor (``float("inf")`` at buckling).
    """

    elem_id: str
    section: str
    length: float
    E: float
    inertia: float
    A: float
    radius_of_gyration: float
    slenderness: float
    p_e: float
    p_demand: float
    axial_ratio: float
    amplification: float


def _resolve_axial_demand(
    root: str,
    axial_demand: Optional[dict[str, float]],
    elements: dict,
) -> float:
    """Resolve a member's governing compressive axial demand.

    Axial forces are **compressive-positive** (see the module docstring), so
    the governing demand is the **most compressive** (largest signed) value
    across the root's leaves.  Selecting by magnitude (``max(..., key=abs)``)
    would let a larger-magnitude *tension* (negative) value discard a smaller
    but real compression — the opposite of what a P-δ screen needs, since the
    amplification grows with compression, not tension.
    """
    if not axial_demand:
        return 0.0
    if root in axial_demand:
        return float(axial_demand[root])
    leaves = collect_descendants(root, elements)
    values = [axial_demand[leaf] for leaf in leaves if leaf in axial_demand]
    if not values:
        return 0.0
    return max(values)


def member_stability(
    md: SAPModelData,
    member_ids,
    *,
    k: float = 1.0,
    axial_demand: Optional[dict[str, float]] = None,
    bending_axis: str = "minor",
    cm: float = 1.0,
) -> list[MemberStabilityResult]:
    """Screen members against elastic (P-δ) buckling and moment amplification.

    Each *member_id* is resolved to its **root parent**, so a member
    subdivided into children is checked once against the parent's unsupported
    length rather than each child's fragmented length.  Results are returned in
    first-seen root order.

    Args:
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        member_ids: Frame element IDs to check (leaves or roots; each is
            resolved to its root parent).
        k: Effective length factor (default ``1.0`` — the Direct Analysis
            Method convention of no effective-length factor).
        axial_demand: ``{element_id: compressive axial force N}``, keyed by
            root or by any active leaf.  Compressive-positive.
        bending_axis: ``"minor"`` (default, uses ``I22`` with ``I33`` fallback)
            or ``"major"`` (uses ``I33`` with ``I22`` fallback) — the axis of
            inertia about which flexural buckling is screened.
        cm: Equivalent-uniform-moment factor for
            :func:`moment_amplification_factor`.

    Returns:
        One :class:`MemberStabilityResult` per unique root parent.

    Raises:
        ValueError: On an unknown *bending_axis*.
    """
    if bending_axis not in ("minor", "major"):
        raise ValueError(f"bending_axis must be 'minor' or 'major', got {bending_axis!r}")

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

    results: list[MemberStabilityResult] = []
    for root in roots:
        elem = elements.get(root)
        if elem is None:
            continue

        # Section name: the root's assignment first, then any active leaf's.
        sec_name = assignments.get(root)
        if not sec_name:
            for leaf in collect_descendants(root, elements):
                sec_name = assignments.get(leaf)
                if sec_name:
                    break
        if not sec_name or sec_name not in sections:
            continue
        sec = sections[sec_name]

        mat = materials.get(sec.material)
        if mat is None:
            continue
        # A positive material modulus is used as-is (model units — the
        # framework scales SI-authored materials once, §4.6).  A missing or
        # non-positive ``E_mod`` (``None`` or ``0``) is *not* substituted with
        # an arbitrary default: the member's modulus-dependent results are
        # unavailable, so the member is skipped rather than given a fabricated
        # stiffness.
        E = mat.E_mod
        if not E or E <= 0.0:
            continue

        if bending_axis == "major":
            inertia = (sec.I33 or 0) if (sec.I33 or 0) > 0 else (sec.I22 or 0)
        else:
            inertia = (sec.I22 or 0) if (sec.I22 or 0) > 0 else (sec.I33 or 0)
        if inertia <= 0:
            continue
        # Missing / non-positive area is not substituted with an arbitrary
        # value: ``slenderness_ratio`` and the radius of gyration below mark
        # the area-dependent results unavailable (``inf``) for such sections.
        A = (sec.A or 0) if (sec.A or 0) > 0 else 0.0

        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if L < 1e-12:
            continue

        demand = _resolve_axial_demand(root, axial_demand, elements)
        p_e = euler_buckling_load(E, inertia, k, L)
        slenderness = slenderness_ratio(k, L, inertia, A)
        r = math.sqrt(inertia / A) if A > 0.0 else float("inf")
        axial_ratio = demand / p_e if p_e > 0 else float("inf")
        amplification = moment_amplification_factor(demand, p_e, cm)

        results.append(
            MemberStabilityResult(
                elem_id=root,
                section=sec_name,
                length=L,
                E=E,
                inertia=inertia,
                A=A,
                radius_of_gyration=r,
                slenderness=slenderness,
                p_e=p_e,
                p_demand=demand,
                axial_ratio=axial_ratio,
                amplification=amplification,
            )
        )
    return results
