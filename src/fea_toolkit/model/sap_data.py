"""Intermediate data model for SAP2000/ETABS models."""

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from ..utils import (
    DEFAULT_E_C_PA,
    DEFAULT_E_S_PA,
    DEFAULT_FC_PA,
    DEFAULT_FY_REBAR_PA,
    # Material-property defaults (SI units — single source of truth in utils.py)
    DEFAULT_FY_STEEL_PA,
    DEFAULT_G_C_PA,
    DEFAULT_G_MOD_FRAC,
    DEFAULT_NU_C,
    DEFAULT_NU_S,
    DEFAULT_RHO_MC_SI,
    DEFAULT_RHO_MS_SI,
    DEFAULT_RHO_WC_SI,
    DEFAULT_RHO_WS_SI,
    force_to_si_factor,
    length_to_si_factor,
    lineal_force_to_si_factor,
    mass_density_scale_factor,
    mass_density_to_si_factor,
    stress_scale_factor,
    stress_to_si_factor,
    weight_density_scale_factor,
    weight_density_to_si_factor,
)
from .load_protocol import LoadProtocol


@dataclass
class CoordSys:
    """Coordinate system."""

    name: str
    coord_type: str  # "Cartesian", "Cylindrical", "Spherical"
    x: float = 0
    y: float = 0
    z: float = 0
    xx: float = 0
    yy: float = 0
    zz: float = 0


default_coord_sys = CoordSys(name="GLOBAL", coord_type="Cartesian")


@dataclass
class Node:
    """Finite element node."""

    node_id: str  # SAP2000 label (e.g., "1")
    node_tag: int  # numeric tag for OpenSees etc
    x: float
    y: float
    z: float
    is_special: bool = False


@dataclass
class Restraint:
    """Boundary conditions at a node."""

    dofs: list[int]  # [U1, U2, U3, R1, R2, R3] where 1 = fixed, 0 = free


@dataclass
class LinkElement:
    """A link (connection / isolator / damper) between two joints.

    Parsed from ``CONNECTIVITY - LINK``.  A single-joint (grounded) link has
    no end J — SAP2000 omits the ``JointJ`` column for such links, so
    ``node_j`` is the empty string.  Local axes come from
    ``LINK LOCAL AXES ASSIGNMENTS 1 - TYPICAL`` (``angle``) and
    ``2 - ADVANCED`` (``coord_dir1`` / ``coord_dir2`` reference vectors); for a
    zero-length link (e.g. a base isolator) the reference vectors are the only
    way to orient it.
    """

    link_id: str  # SAP2000 label (e.g. "ISO_1")
    node_i: str  # SAP2000 joint label at end I
    node_j: str = ""  # SAP2000 joint label at end J (empty for a grounded link)
    angle: float = 0.0  # rotation about local 1 (degrees, TYPICAL table)
    coord_dir1: str = ""  # primary local-axis reference (e.g. "+Z")
    coord_dir2: str = ""  # secondary local-plane reference (e.g. "+X")


#: Local DOF order for a link's six directional properties (U1..R3), matching
#: the ``LINK PROPERTY DEFINITIONS 02 - LINEAR`` ``DOF`` column.
LINK_DOF_ORDER: tuple[str, ...] = ("U1", "U2", "U3", "R1", "R2", "R3")


@dataclass
class LinkProperty:
    """A SAP2000/ETABS link property (connection / isolator / damper).

    Every link property carries six directional properties in the order U1,
    U2, U3, R1, R2, R3.  For a *linear* link these are the spring stiffness
    and dashpot damping; for the nonlinear types (Rubber Isolator, Friction
    Isolator, Gap, Hook, Plastic-Wen, …) the ``02 - LINEAR`` table holds their
    *effective* (linearised) stiffness and damping, which elastic static /
    modal / response-spectrum analyses use.  Type-specific nonlinear
    parameters (``LINK PROPERTY DEFINITIONS 03+``) are parsed into
    :attr:`nonlinear_params` (see :data:`LINK_NONLINEAR_PARAMS`).
    """

    name: str
    link_type: str  # "Linear", "Rubber Isolator", "Friction Isolator", …
    ke: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 effective stiffness
    ce: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 effective damping
    fixed: list[bool] = field(default_factory=lambda: [False] * 6)  # U1..R3 rigidly connected
    #: Reference deformation length / area (``LINK PROPERTY DEFINITIONS 01 -
    #: GENERAL`` ``DefLength`` / ``DefArea``) — the geometric normalisation of a
    #: link whose stiffness is authored as a material modulus.  Recorded for
    #: provenance; the toolkit reads the effective stiffness ``ke`` directly, so
    #: these are not consumed.  Zero when the table does not carry them.
    def_length: float = 0.0
    def_area: float = 0.0
    #: Raw per-DOF nonlinear tokens (ETABS ``$ LINK PROPERTIES`` grammar —
    #: ``K``/``OPEN``/``F``/``YIELD``/``R``/``MU``/``RADIUS``).  Interpreted
    #: into :attr:`nonlinear_params` by the parser (P49 Phase 2).
    nonlinear: dict[str, Any] = field(default_factory=dict)
    #: Type-specific nonlinear parameters, as a discriminated sub-dataclass
    #: (see :data:`LINK_NONLINEAR_PARAMS`).  ``None`` for a linear link.
    nonlinear_params: Optional["LinkNonlinearParams"] = None


class LinkNonlinearParams:
    """Marker base for type-specific nonlinear link parameters (P49 Phase 2).

    One sub-dataclass per link type (see :data:`LINK_NONLINEAR_PARAMS`).
    Every field carries the *nonlinear-only* parameters — the effective
    stiffness/damping used by elastic analyses stay on :class:`LinkProperty`
    (``ke``/``ce``), so the two representations never fight over the same
    value.
    """


@dataclass
class GapParams(LinkNonlinearParams):
    """Nonlinear parameters for a Gap (compression-only) link."""

    open: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 initial gap
    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 nonlinear stiffness


@dataclass
class HookParams(LinkNonlinearParams):
    """Nonlinear parameters for a Hook (tension-only) link."""

    open: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 initial gap
    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 nonlinear stiffness


@dataclass
class WenParams(LinkNonlinearParams):
    """Nonlinear parameters for a Plastic (Wen) link."""

    fy: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 yield force
    ratio: float = 0.0  # post-yield stiffness ratio
    n: float = 2.0  # yield (sharpness) exponent
    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 nonlinear stiffness


@dataclass
class RubberIsolatorParams(LinkNonlinearParams):
    """Nonlinear parameters for a Rubber Isolator link."""

    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # initial nonlinear stiffness
    fy: list[float] = field(default_factory=lambda: [0.0] * 6)  # yield force
    ratio: float = 0.0  # post-yield stiffness ratio (Kd / Ke)


@dataclass
class FrictionIsolatorParams(LinkNonlinearParams):
    """Nonlinear parameters for a Friction (sliding) Isolator link."""

    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # initial nonlinear stiffness
    radius: float = 0.0  # pendulum radius (length)
    mu: float = 0.0  # slow friction coefficient
    mu_fast: float = 0.0  # fast friction coefficient
    rate: float = 0.0  # friction velocity rate parameter


def _fit_line(xs, ys):
    """Least-squares fit of a line to ``(xs, ys)``; returns ``(slope, intercept)``."""
    n = len(xs)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return 0.0, ys[0]
    xm = sum(xs) / n
    ym = sum(ys) / n
    num = sum((x - xm) * (y - ym) for x, y in zip(xs, ys))
    den = sum((x - xm) * (x - xm) for x in xs)
    slope = num / den if den != 0.0 else 0.0
    return slope, ym - slope * xm


def _fit_piecewise_linear(u, fw, tol=1.0e-9):
    """Split a clean piecewise-linear backbone into its linear segments.

    Returns a list of ``(u_start, u_end, slope, intercept)`` per segment in
    increasing ``u``.  Kinks are detected where the local slope changes by more
    than ``tol`` (relative); each segment is then least-squares fitted.
    """
    n = len(u)
    if n == 0:
        return []
    if n == 1:
        return [(u[0], u[0], 0.0, fw[0])]
    slopes = []
    for i in range(n - 1):
        du = u[i + 1] - u[i]
        slopes.append((fw[i + 1] - fw[i]) / du if du != 0.0 else 0.0)
    bounds = [0]
    for i in range(1, n - 1):
        s_prev = slopes[i - 1]
        s_next = slopes[i]
        scale = max(abs(s_prev), abs(s_next), 1.0)
        if abs(s_prev - s_next) > tol * scale:
            bounds.append(i)
    bounds.append(n - 1)
    segs = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        xs = u[a : b + 1]
        ys = fw[a : b + 1]
        slope, intercept = _fit_line(xs, ys)
        segs.append((u[a], u[b], slope, intercept))
    return segs


@dataclass
class TriplePendulumParams(LinkNonlinearParams):
    """Nonlinear parameters for a Triple Friction Pendulum isolator link.

    Maps to the OpenSees ``TripleFrictionPendulum`` element (Dao et al. 2013):
    three friction-pendulum mechanisms in series.  ``radius`` are the effective
    pendulum radii ``L_i = R_i - h_i``; ``ubar`` the slider displacement limits
    ``d_i``; ``mu`` the friction coefficients.  The axial (``-P``) material —
    the bearing's *compression* stiffness — is taken from ``ke[0]`` on
    :class:`LinkProperty`; ``Kvt`` here is the separate *tension* stiffness
    (a bearing carries ~no tension, so it is a small value).
    """

    radius: list[float] = field(default_factory=lambda: [0.0] * 3)  # effective radii (length)
    ubar: list[float] = field(default_factory=lambda: [0.0] * 3)  # slider displacement limits
    mu: list[float] = field(default_factory=lambda: [0.0] * 3)  # friction coefficients
    W: float = 0.0  # reference axial load (force)
    Uy: float = 0.001  # yield (sliding-start) displacement (length)
    Kvt: float = 0.0  # tension stiffness (force/length)
    minFv: float = 0.0  # minimum vertical force for friction activation (force)
    tol: float = 1.0e-8  # element internal convergence tolerance

    def backbone(self, n_points_per_regime: int = 12) -> tuple[list[float], list[float]]:
        """Evaluate the normalised backbone ``(u, F/W)`` of the triple pendulum.

        Uses the three-mechanism series model with the inner mechanism counted
        double (it slides on two surfaces): the effective radii accumulate as
        ``2*L1``, ``2*L1+L2``, ``2*L1+L2+L3`` and the regime boundaries are the
        friction-transition displacements.  ``mu`` must be non-decreasing.

        Raises:
            ValueError: If ``mu`` is not non-decreasing, or a friction-transition
                displacement exceeds the declared slider capacity (so the
                regime endpoints would move backward).
        """
        L1, L2, L3 = self.radius
        m1, m2, m3 = self.mu
        U1, U2, U3 = self.ubar
        if not (m1 <= m2 <= m3):
            raise ValueError(f"mu must be non-decreasing, got {self.mu!r}")
        R1 = 2.0 * L1
        R2 = R1 + L2
        R3 = R2 + L3
        u1 = R1 * (m2 - m1)
        u2 = u1 + R2 * (m3 - m2)
        u_cap = 2.0 * U1 + U2 + U3
        # An individual slider can reach its travel limit *before* a friction
        # transition; the aggregate u_cap check alone would miss that ordering
        # and evaluate a backbone past the point the mechanism should have
        # locked.  Reject such parameter sets explicitly.
        u1_cap = 2.0 * U1  # the inner mechanism slides on two surfaces
        if u1 > u1_cap:
            raise ValueError(
                f"friction-transition displacement u1={u1:g} exceeds the inner "
                f"slider capacity 2*U1={u1_cap:g}; the inner slider stops before "
                "the first friction transition"
            )
        u2_cap = u1_cap + U2
        if u2 > u2_cap:
            raise ValueError(
                f"friction-transition displacement u2={u2:g} exceeds the slider "
                f"capacity 2*U1+U2={u2_cap:g}; an outer slider stops before the "
                "second friction transition"
            )
        if u2 > u_cap:
            raise ValueError(
                f"friction-transition displacement u2={u2:g} exceeds the slider "
                f"capacity u_cap={u_cap:g}; the regime endpoints would move "
                "backward or exceed the declared capacity"
            )
        b1 = m1
        b2 = (m1 * R1 + m2 * L2) / R2 if R2 else b1
        b3 = (m1 * R1 + m2 * L2 + m3 * L3) / R3 if R3 else b2
        regimes = (
            (0.0, u1, 1.0 / R1 if R1 else 0.0, b1),
            (u1, u2, 1.0 / R2 if R2 else 0.0, b2),
            (u2, u_cap, 1.0 / R3 if R3 else 0.0, b3),
        )
        xs: list[float] = []
        for a, b, _, _ in regimes:
            for j in range(n_points_per_regime + 1):
                xs.append(a + (b - a) * j / n_points_per_regime)
        out: list[float] = []
        for x in xs:
            if not out or abs(x - out[-1]) > 1.0e-12:
                out.append(x)
        fw: list[float] = []
        for x in out:
            for a, b, s, c in regimes:
                if a - 1.0e-12 <= x <= b + 1.0e-12:
                    fw.append(s * x + c)
                    break
            else:
                fw.append(regimes[-1][2] * x + regimes[-1][3])
        return out, fw

    @classmethod
    def from_backbone(cls, points, W: float = 1.0) -> "TriplePendulumParams":
        """Recover ``(radius, mu, ubar)`` from a monotonic backbone.

        Args:
            points: Iterable of ``(displacement, force)`` pairs.  ``force`` is
                the absolute base shear, normalised by ``W``.
            W: Axial load used to normalise the force column.  Set ``W=1.0``
                when ``points`` are already the base-shear coefficient ``F/W``.

        Returns:
            A :class:`TriplePendulumParams` with ``radius``/``mu`` recovered
            from the backbone's slopes and intercepts.  ``ubar`` is
            *underdetermined* from a monotonic backbone — its intermediate
            kinks are friction-transition displacements, not slider limits, so
            only the terminal capacity ``2*Ubar1 + Ubar2 + Ubar3`` is known;
            the returned ``ubar`` is a placeholder that satisfies the recovered
            transition bounds (so ``backbone()`` reproduces the input) and must
            be refined from the bearing datasheet.

        The assumed force law is the three-mechanism series model with the
        inner mechanism counted double (see :meth:`backbone`).  The OpenSees
        ``TripleFrictionPendulum`` element uses the Fenz-Constantinou model
        (surface-swapping kinematics), so the recovered radii are leading-order
        effective radii, to be refined once the CSI backbone format is known
        (``docs/triple_pendulum_backbone_plan.md`` §6).
        """
        raw = sorted((float(p[0]), float(p[1]) / W) for p in points)
        u: list[float] = []
        fw: list[float] = []
        for x, y in raw:
            if u and abs(x - u[-1]) < 1.0e-12:
                fw[-1] = (fw[-1] + y) / 2.0
            else:
                u.append(x)
                fw.append(y)
        if not u:
            raise ValueError("empty backbone")
        # Rebase the displacement origin to the first point so the fitted
        # intercepts are consistent with :meth:`backbone` (which evaluates from
        # ``u = 0``).  Without this, a backbone authored with a nonzero origin
        # fits its intercepts on the absolute displacements and then evaluates
        # them from zero — a silent mismatch.
        u0 = u[0]
        if u0 != 0.0:
            u = [x - u0 for x in u]
        segs = _fit_piecewise_linear(u, fw)
        n = len(segs)
        if n == 0:
            raise ValueError("empty backbone")
        if n > 3:
            raise ValueError(
                f"backbone fit produced {n} regimes; the triple-pendulum model "
                "stores at most three (radius, mu, ubar) triplets"
            )
        slopes = [s for (_, _, s, _) in segs]
        intercepts = [c for (_, _, _, c) in segs]
        # Reject backbones the series model cannot reproduce: a non-positive
        # regime slope (a negative/zero effective radius) inverts the regime
        # ordering and cannot be represented by a triple pendulum.
        if any(s <= 0.0 for s in slopes):
            raise ValueError(
                f"backbone fit produced non-positive regime slope(s) {slopes!r}; "
                "the series model requires strictly positive, decreasing slopes"
            )
        radii_eff = [1.0 / s for s in slopes]
        if n == 3:
            R1, R2, R3 = radii_eff[0], radii_eff[1], radii_eff[2]
            if not (0.0 < R1 < R2 < R3):
                raise ValueError(
                    f"backbone fit produced non-monotonic effective radii "
                    f"(R1={R1:g}, R2={R2:g}, R3={R3:g}); the series model "
                    "requires increasing composite radii"
                )
            L1 = R1 / 2.0
            L2 = R2 - R1
            L3 = R3 - R2
            b1, b2, b3 = intercepts[0], intercepts[1], intercepts[2]
            m1 = b1
            m2 = (b2 * R2 - m1 * R1) / L2 if L2 else b2
            m3 = (b3 * R3 - m1 * R1 - m2 * L2) / L3 if L3 else b3
            radius = [L1, L2, L3]
            mu = [m1, m2, m3]
        elif n == 2:
            R1, R3 = radii_eff[0], radii_eff[1]
            if R3 <= R1:
                raise ValueError(
                    f"backbone fit produced a non-increasing effective radius "
                    f"(R1={R1:g}, R3={R3:g}); the two-regime series model "
                    "cannot represent it"
                )
            L1 = R1 / 2.0
            L2 = L3 = (R3 - R1) / 2.0
            b1, b3 = intercepts[0], intercepts[1]
            m1 = b1
            m2 = m3 = (b3 * R3 - m1 * R1) / (L2 + L3) if (L2 + L3) else b3
            radius = [L1, L2, L3]
            mu = [m1, m2, m3]
        else:  # n == 1
            L1 = radii_eff[0] / 2.0
            m1 = intercepts[0]
            radius = [L1, 0.0, 0.0]
            mu = [m1, m1, m1]
        u_cap = u[-1] - u[0]
        if not (mu[0] <= mu[1] <= mu[2]):
            raise ValueError(
                f"backbone fit recovered non-monotonic friction coefficients "
                f"{mu!r}; the series model requires non-decreasing mu"
            )
        # The individual slider capacities are underdetermined from a monotonic
        # backbone — its kinks are friction-transition displacements, not slider
        # limits — so only the terminal capacity ``2*U1 + U2 + U3 = u_cap`` is
        # known.  Assign a placeholder split that *also* satisfies the recovered
        # transition bounds (``2*U1 >= u1``, ``2*U1 + U2 >= u2``), so
        # ``recovered.backbone()`` reproduces the input transitions instead of
        # raising on a placeholder whose inner capacity is too small.  The split
        # remains arbitrary and must be refined from the bearing datasheet.
        L1, L2, L3 = radius
        m1, m2, m3 = mu
        u1 = 2.0 * L1 * (m2 - m1)
        u2 = u1 + (2.0 * L1 + L2) * (m3 - m2)
        if u2 <= u_cap:
            ubar = [u1 / 2.0, u2 - u1, u_cap - u2]
        else:
            # A recovered transition beyond the terminal capacity is not a valid
            # triple-pendulum backbone; keep the equal split so ``backbone()``
            # still reports the inconsistency through its own transition checks.
            ubar = [u_cap / 4.0, u_cap / 4.0, u_cap / 4.0]
        return cls(radius=radius, ubar=ubar, mu=mu, W=W)


@dataclass
class DamperParams(LinkNonlinearParams):
    """Nonlinear parameters for a Damper link.

    ``c`` is the *nonlinear* dashpot coefficient (units ``F·(s/L)^cexp``),
    distinct from the effective damping ``Ce`` carried on
    :class:`LinkProperty` (a linearised coefficient).  For a linear damper
    (``cexp == 1``) ``c`` equals ``ce``; for an exponential damper they differ.
    """

    cexp: float = 1.0  # velocity exponent (1.0 = linear, <1 = nonlinear)
    c: list[float] = field(default_factory=lambda: [0.0] * 6)  # U1..R3 dashpot coefficient C
    k: list[float] = field(default_factory=lambda: [0.0] * 6)  # stiffness (bilinear/friction)
    fy: list[float] = field(default_factory=lambda: [0.0] * 6)  # yield force (bilinear/friction)
    ratio: float = 0.0  # post-yield stiffness ratio (bilinear/friction)
    damper_type: str = ""  # "Exponential" / "Linear" / "Bilinear" / "Friction"


#: Canonical link type → nonlinear-parameter dataclass (P49 Phase 2).
#: ``Linear`` and the uncovered types (the multilinear backbones and the S2K
#: triple-pendulum / high-damping-rubber tables in
#: :data:`UNCOVERED_LINK_TYPES`) have no entry, so
#: :attr:`LinkProperty.nonlinear_params` stays ``None`` for them — they
#: linearise on effective stiffness.  ``T/C
#: Friction Isolator`` reuses :class:`FrictionIsolatorParams` — it is a
#: single-concave pendulum whose velocity-dependent friction (Slow/Fast/Rate)
#: maps onto ``mu``/``mu_fast``/``rate``; the tension-friction half
#: (SlowT/FastT/RateT) has no ``singleFPBearing`` representation and is
#: dropped at emission (see ``opensees._links``).
LINK_NONLINEAR_PARAMS: dict[str, type[LinkNonlinearParams]] = {
    "Gap": GapParams,
    "Hook": HookParams,
    "Plastic (Wen)": WenParams,
    "Rubber Isolator": RubberIsolatorParams,
    "Friction Isolator": FrictionIsolatorParams,
    "T/C Friction Isolator": FrictionIsolatorParams,
    "Triple Friction Pendulum": TriplePendulumParams,
    "Damper": DamperParams,
}


# ═══════════════════════════════════════════════════════════════════════════
# Link-type import coverage (single source of truth for "can we parse this?")
# ═══════════════════════════════════════════════════════════════════════════

#: Canonical link types the importer *and* emitter fully handle.  ``Linear``
#: carries no nonlinear parameters but is emitted; the nonlinear types map to a
#: params dataclass in :data:`LINK_NONLINEAR_PARAMS` and an emitter family in
#: ``opensees._links``.
COVERED_LINK_TYPES: frozenset[str] = frozenset(
    {
        "Linear",
        "Gap",
        "Hook",
        "Plastic (Wen)",
        "Rubber Isolator",
        "Friction Isolator",
        "T/C Friction Isolator",
        "Triple Friction Pendulum",
    }
)

#: Damper subtypes emitted as per-DOF uniaxial materials.  ETABS canonicalises
#: the exponential damper to the bare ``"Damper"`` token; SAP2000 writes
#: ``"Damper - Exponential"`` / ``"Damper - Linear"`` / …
COVERED_DAMPER_SUBTYPES: frozenset[str] = frozenset(
    {"", "Exponential", "Linear", "Bilinear", "Friction"}
)

#: Damper subtypes recognised but with no clean per-DOF uniaxial emitter.
UNCOVERED_DAMPER_SUBTYPES: frozenset[str] = frozenset(
    {"Friction Spring Based", "Friction Directional", "Friction Orthotropic"}
)

#: Link types recognised but not yet imported — mapped to a short reason string
#: for the ``NotImplementedWarning``.  These are the silent data-loss edges: the
#: parser currently drops their type-specific data (force-deformation backbones
#: and the newer isolator tables).
UNCOVERED_LINK_TYPES: dict[str, str] = {
    "Multilinear Elastic": "multilinear force-deformation backbone",
    "Multilinear Plastic": "multilinear-plastic force-deformation backbone",
    "Triple Pendulum Isolator": "triple pendulum force-deformation backbone",
    "High Damping Rubber Isolator": "high-damping rubber bearing",
}


def link_type_status(link_type: str) -> Optional[str]:
    """Return ``None`` if a link type is fully imported + emitted, else a reason.

    Classifies the canonical ``link_type`` string (SAP2000 ``LinkType``, or the
    ETABS token normalised through ``_normalize_link_type``) into:

    * ``None`` — covered: a linear / isolator / damper type the toolkit imports
      and emits.
    * a short reason string — uncovered: recognised but not imported (the
      multilinear backbones, the S2K triple-pendulum / high-damping-rubber
      isolator tables, unsupported damper subtypes) or an unknown type.

    Both parsers and the emitter consult this, so adding a newly supported type
    is a one-line edit here.
    """
    if link_type in COVERED_LINK_TYPES:
        return None
    if link_type.startswith("Damper"):
        subtype = link_type[len("Damper") :].strip(" -")
        if subtype in COVERED_DAMPER_SUBTYPES:
            return None
        if subtype in UNCOVERED_DAMPER_SUBTYPES:
            return f"damper subtype {subtype!r}"
        return f"unknown damper subtype {subtype!r}"
    return UNCOVERED_LINK_TYPES.get(link_type, f"unrecognised link type {link_type!r}")


@dataclass
class Constraint:
    """Boundary conditions at a node."""

    name: str
    constraint_type: str  # e.g. BODY
    coord_sys: str = "GLOBAL"
    constraint_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class FrameEndOffset:
    """Rigid end offset (rigid zone) at each end of a frame element.

    Values are in model length units (typically m or mm).
    ``end_i`` / ``end_j`` are longitudinal offsets measured from the node
    toward the element interior (zero = elastic portion extends to the
    node).

    ``off_y_i`` / ``off_z_i`` / ``off_y_j`` / ``off_z_j`` are lateral
    offsets in the local y/z plane, typically derived from cardinal point
    (insertion point) settings.  These shift the section position relative
    to the reference line.  See :class:`FrameElement` for the cardinal
    point numbering scheme (1–11).

    ``rigid_factor`` is SAP2000's rigid-zone factor for the *longitudinal*
    offsets — the fraction of the offset length, measured from the node,
    that is treated as fully rigid (``1.0`` = fully rigid, the default;
    ``0.0`` = the offset retains the full section flexibility).  It mirrors
    the ``RigidFactor`` column of SAP2000's frame end-offset table.
    """

    end_i: float = 0.0  # Longitudinal offset at I-end
    end_j: float = 0.0  # Longitudinal offset at J-end
    off_y_i: float = 0.0  # Lateral y-offset at I-end (from cardinal pt)
    off_z_i: float = 0.0  # Lateral z-offset at I-end (from cardinal pt)
    off_y_j: float = 0.0  # Lateral y-offset at J-end (from cardinal pt)
    off_z_j: float = 0.0  # Lateral z-offset at J-end (from cardinal pt)
    rigid_factor: float = 1.0  # Rigid-zone factor (0 = flexible, 1 = rigid)


@dataclass
class JointPanelZone:
    """SAP2000 / ETABS beam-column joint panel-zone assignment at one joint.

    Parsed from ``JOINT PANEL ZONE ASSIGNMENTS`` (S2K) and ``PANEL ZONE
    ASSIGNMENTS`` (E2K).  SAP2000/ETABS model the beam-column joint as a
    panel-zone *assignment* on a joint (node): the joint is split into two
    coincident joints — the beams to one, every other object to the other —
    coupled by a rotational spring whose stiffness is defined one of three ways
    (``PZFrom``):

    * ``elastic`` — derived from the column section (optionally with a doubler
      plate, ``DoublerPl``).
    * ``user`` — specified rotational stiffnesses ``MajorStiff`` / ``MinorStiff``.
    * ``link`` — supplied by a link property, ``PZLink``.

    The toolkit maps a panel-zone assignment to the Level 2 (``shear_panel``)
    joint tier; the explicit ``user`` stiffness and the ``link`` property are
    recorded but not yet consumed (the MCFT shear-panel envelope is supplied by
    ``joint_shear_panel``).

    Attributes:
        pz_from: ``"elastic"``, ``"user"`` or ``"link"`` (lower-cased at parse).
        doubler_plate: Doubler-plate thickness (``elastic``), model length units.
        major_stiffness: Major-axis rotational stiffness (``user``), model units.
        minor_stiffness: Minor-axis rotational stiffness (``user``), model units.
        link_name: Link property name (``link``).
    """

    pz_from: str = "elastic"
    doubler_plate: float = 0.0
    major_stiffness: float = 0.0
    minor_stiffness: float = 0.0
    link_name: str = ""


# Local DOF order used by SAP2000 frame end releases.
# P = axial, V2/V3 = shear (local 2/3), T = torsion, M2/M3 = moment (local 2/3).
FRAME_RELEASE_DOF_LABELS = ("P", "V2", "V3", "T", "M2", "M3")

#: SAP2000's local-DOF names for the six frame force components, mapped to the
#: toolkit's own result-quantity keys.  The two vocabularies name the **same**
#: six local DOFs — :data:`FRAME_RELEASE_DOF_LABELS` for a member-end release,
#: these for a recorded force — so a UI can offer the readable SAP names while
#: every reader underneath keeps the x/y/z keys the schema and the plotters use
#: (``"M3"`` is a *label*; ``"Mz"`` is the key).
#:
#: The correspondence is established, not assumed: a frame's local axes come
#: from :func:`~fea_toolkit.model.geometry_core.get_local_axes`, which takes
#: ``vz`` from ``get_SAP_vecxz`` (SAP2000 local z, i.e. axis **3**) and
#: ``vy = vz × vx`` (axis **2**) — so local y/z *are* SAP's 2/3.
#:
#: These name the **axis** a component acts along or about.  They do not adopt
#: SAP's output sign convention: the values remain OpenSees ``localForces``.
FORCE_QUANTITY_LABELS: dict[str, str] = {
    "P": "Fx",
    "V2": "Fy",
    "V3": "Fz",
    "T": "Mx",
    "M2": "My",
    "M3": "Mz",
}

#: Shell (area) stress/force resultant labels → the per-case ``shell_*`` array
#: key underneath.  The shell overlay reads these keys from
#: :meth:`fea_toolkit.io.results_repository.ResultsRepository.shell_forces`:
#: ``fx``/``fy``/``fxy`` are the membrane resultants (``Nx``/``Ny``/``Nxy``)
#: and ``mx``/``my``/``mxy`` the bending resultants (``Mx``/``My``/``Mxy``) —
#: all per unit width, in model units.
SHELL_FORCE_QUANTITY_LABELS: dict[str, str] = {
    "Nx": "fx",
    "Ny": "fy",
    "Nxy": "fxy",
    "Mx": "mx",
    "My": "my",
    "Mxy": "mxy",
}


@dataclass
class FrameRelease:
    """Frame element end-release and partial-fixity assignment.

    Mirrors SAP2000's *"FRAME RELEASE ASSIGNMENTS 1 - GENERAL"* table
    (columns ``PI, V2I, V3I, TI, M2I, M3I`` for End I and
    ``PJ, V2J, V3J, TJ, M2J, M3J`` for End J — each a Yes/No release
    flag) plus the companion *"... 2 - PARTIAL FIXITY"* table which
    supplies a spring stiffness for released DOFs.

    ``end_i`` / ``end_j`` are 6-element int lists ordered
    ``[P, V2, V3, T, M2, M3]`` where ``1`` = released (freed) and
    ``0`` = connected (rigid).

    ``end_i_k`` / ``end_j_k`` carry the partial-fixity spring stiffness
    (model units — force/length for translational DOFs, moment/radian for
    rotational DOFs) for each local DOF, parallel to ``end_i``/``end_j``.
    ``None`` means "no spring" (a full release, or a fully connected
    DOF); a positive value marks semi-rigid (partial-fixity) behaviour.
    SAP2000 requires the DOF to be released before a partial-fixity
    spring may be specified.
    """

    frame_id: str
    end_i: list[int] = field(default_factory=lambda: [0] * 6)
    end_j: list[int] = field(default_factory=lambda: [0] * 6)
    end_i_k: list[Optional[float]] = field(default_factory=lambda: [None] * 6)
    end_j_k: list[Optional[float]] = field(default_factory=lambda: [None] * 6)

    def _flags(self, end: str) -> list[int]:
        return self.end_i if end.upper() == "I" else self.end_j

    def released_labels(self, end: str) -> list[str]:
        """Return released local-DOF labels for ``end`` (``"I"`` or ``"J"``).

        Args:
            end: ``"I"`` or ``"J"`` (case-insensitive) selecting the end.

        Returns:
            List of released DOF labels, e.g. ``["M2", "M3"]``.  Empty when
            the end is fully connected.
        """
        return [lab for lab, flag in zip(FRAME_RELEASE_DOF_LABELS, self._flags(end)) if flag]

    def released_indices(self, end: str) -> list[int]:
        """Return 0-based indices of released DOFs for ``end``.

        Index ``i`` corresponds to OpenSees local DOF ``i + 1``
        (see :data:`FRAME_RELEASE_DOF_LABELS`).  **All** released DOFs are
        returned, including those carrying a partial-fixity spring — use
        ``end_i_k`` / ``end_j_k`` (or :attr:`has_partial_fixity`) to
        distinguish a fully released DOF (no spring) from a semi-rigid one.
        """
        return [i for i, flag in enumerate(self._flags(end)) if flag]

    def retained_indices(self, end: str) -> list[int]:
        """Return 0-based indices of retained (rigidly connected) DOFs."""
        return [i for i, flag in enumerate(self._flags(end)) if not flag]

    @property
    def has_releases(self) -> bool:
        """True when at least one DOF is released at either end."""
        return any(self.end_i) or any(self.end_j)

    @property
    def has_partial_fixity(self) -> bool:
        """True when any released DOF carries a partial-fixity spring."""
        return any(k for k in self.end_i_k if k) or any(k for k in self.end_j_k if k)


@dataclass
class AreaMesh:
    """Auto-mesh settings for an area element (from AREA MESH ASSIGNMENTS).

    Controls how SAP2000 subdivides the area into smaller shell elements
    for analysis.
    """

    auto_mesh: bool = False
    no_auto_mesh_at_edges: bool = False
    no_sub_mesh: bool = False
    min_size: float = 0.0
    max_size: float = 0.0


@dataclass
class AreaEdgeConstraint:
    """Edge constraint assignment for a single edge of an area element.

    SAP2000 uses these to enforce connectivity between coarse and fine
    meshes along shared edges.
    """

    area_id: str = ""
    edge: int = 0
    constraint: str = "Default"


@dataclass
class StressStrainCurve:
    """Hysteretic stress-strain curve parameters for uniaxial materials.

    These parameters appear across the SAP2000 MATERIAL PROPERTIES 03X
    family of tables (03A – Steel, 03B – Concrete, 03E – Rebar,
    03F – Tendon, 03G – Other).

    Not all fields apply to every material type; consult the relevant
    table for context-specific usage:

    ========== =========== ========== ============ ===========
    Field      03A Steel   03B Concr  03E Rebar    03F Tendon
    ========== =========== ========== ============ ===========
    ss_curve    Simple      Mander     Simple       "270 ksi"
    ss_hys      Kinematic   Takeda     Kinematic    Kinematic
    s_hard      0.015       —          0.01         —
    s_fc        —           0.002      —            —
    s_cap       —           0.005      0.09         —
    s_max       0.11        —          —            —
    s_rup       0.17        —          —            —
    final_slope -0.1        -0.1       -0.1         -0.1
    coup_mod    Von Mises   Mod. D-P   Von Mises    Von Mises
    f_angle     —           0.0        —            —
    d_angle     —           0.0        —            —
    use_ct_def  —           —          No           —
    ========== =========== ========== ============ ===========

    Args:
        ss_curve_opt: Stress-strain curve option (``"Simple"``,
            ``"Mander"``, or a custom label like ``"270 ksi"``).
        ss_hys_type: Hysteresis type (``"Kinematic"``, ``"Takeda"``,
            ``"Isotropic"``, etc.).
        s_hard: Strain at onset of hardening (steel/rebar).
        s_fc: Strain at peak compressive strength ``fc'`` (concrete).
        s_cap: Strain at crushing / cap point.
        s_max: Strain at maximum strength (steel).
        s_rup: Rupture strain (steel).
        final_slope: Normalised post-peak stiffness (fraction of initial
            elastic modulus, typically negative).
        coup_mod_type: Coupling / damage model type (e.g. ``"Von Mises"``,
            ``"Modified Darwin-Pecknold"``).
        f_angle: Flow angle (concrete).
        d_angle: Dilation angle (concrete).
        use_ct_def: Whether to use CT definition for confinement
            (rebar, ``"Yes"`` / ``"No"``).
    """

    ss_curve_opt: str = "Simple"
    ss_hys_type: str = "Kinematic"
    s_hard: Optional[float] = None
    s_fc: Optional[float] = None
    s_cap: Optional[float] = None
    s_max: Optional[float] = None
    s_rup: Optional[float] = None
    final_slope: Optional[float] = None
    coup_mod_type: str = "Von Mises"
    f_angle: Optional[float] = None
    d_angle: Optional[float] = None
    use_ct_def: bool = False


@dataclass
class Material:
    """Material properties from SAP2000, including all tables."""

    name: str
    type: str  # "Steel", "Concrete", "Rebar", "Tendon", etc.
    grade: Optional[str] = None
    E_mod: float = 0.0  # Young's modulus (Pa)
    G_mod: float = 0.0  # Shear modulus (Pa)
    nu: float = 0.0  # Poisson's ratio
    unit_weight: float = 0.0  # N/m³
    unit_mass: float = 0.0  # kg/m³
    Fy: Optional[float] = None  # Nominal yield strength (steel, rebar, tendon) – Pa
    Fu: Optional[float] = None  # Nominal ultimate strength – Pa
    # Strain-hardening ratio Esh/Es (dimensionless).  Authored per material and
    # shared by the member Steel02 ``b`` and the joint BarSlip ``esh`` (P62).
    hardening_ratio: Optional[float] = None
    Fc: Optional[float] = None  # Concrete unconfined compressive strength – Pa
    eFc: Optional[float] = None  # Confined compressive strength (fcc') – Pa (NOT strain)
    # Effective yield / ultimate from the 03A / 03E tables (used for design
    # or capacity curves — distinct from nominal Fy/Fu).
    eff_Fy: Optional[float] = None
    eff_Fu: Optional[float] = None
    # Hysteretic stress-strain curve parameters (from MATERIAL PROPERTIES 03X)
    ss_curve: Optional[StressStrainCurve] = None
    extra: dict[str, Any] = field(default_factory=dict)  # all other properties
    #: True when ``unit_weight`` / ``unit_mass`` were authored explicitly (e.g.
    #: by the PyNite importer, which reads PyNite's ``rho`` verbatim).  An
    #: explicit zero is then preserved by :func:`apply_material_defaults` rather
    #: than being treated as "missing" and replaced with a default density.
    _density_explicit: bool = False

    def shear_modulus(self, E_mod: Optional[float] = None) -> float:
        """Elastic shear modulus (model units).

        Returns ``G_mod`` when set; otherwise derives ``G = E / (2·(1+ν))``,
        defaulting ν by material type (concrete ``DEFAULT_NU_C``, else
        ``DEFAULT_NU_S``) when ν is missing.

        Args:
            E_mod: Optional E override used instead of ``self.E_mod`` when
                deriving G (callers that apply their own E fallback pass it).
        """
        if self.G_mod and self.G_mod > 0:
            return self.G_mod
        E = self.E_mod if E_mod is None else E_mod
        nu = self.nu
        if not nu:
            nu = DEFAULT_NU_C if (self.type or "").lower() == "concrete" else DEFAULT_NU_S
        return E / (2.0 * (1.0 + nu))


# ============================================================================
# Section type hierarchy
# ============================================================================

# Mapping of SAP2000/ETABS shape names to canonical internal identifiers.
# New names should be added here as needed.
SHAPE_NAMES = {
    # I / Wide flange
    "I/Wide Flange": "I",
    "WIDE FLANGE": "I",
    "Steel I/Wide Flange": "I",
    # Channel
    "Channel": "CH",
    "CHANNEL": "CH",
    "Steel Channel": "CH",
    "Concrete Channel": "CH",
    # Single angle
    "Angle": "A",
    "Steel Angle": "A",
    "Concrete Angle": "A",
    # Double angle
    "Double Angle": "AA",
    "Steel Double Angle": "AA",
    "Concrete Double Angle": "AA",
    # Tee
    "Tee": "T",
    # Rectangular solid
    "Rectangular": "R",
    "Rectangle": "R",
    "RECTANGLE": "R",
    "Steel Plate": "R",
    "Concrete Rectangular": "R",
    "Concrete Circular": "C",
    # Circular solid
    "Circle": "C",
    "CIRCLE": "C",
    "Steel Rod": "C",
    "Steel Circle": "C",
    "Concrete Circle": "C",
    # Pipe / CHS
    "Pipe": "CHS",
    "PIPE": "CHS",
    "Steel Pipe": "CHS",
    "Concrete Pipe": "CHS",
    "Filled Steel Pipe": "CHS",
    # Box / RHS
    "Box/Tube": "RHS",
    "Tube": "RHS",
    "TUBE": "RHS",
    "Steel Tube": "RHS",
    "Concrete Tube": "RHS",
    "Filled Steel Tube": "RHS",
    # General / catalogue
    "General": "GEN",
    "GENERAL": "GEN",
    "NA": "GEN",
    # SD Section
    "SD Section": "SD",
    # Nonprismatic
    "Nonprismatic": "NP",
    # Encased
    "Concrete Encasement Rectangle": "ECR",
    "Concrete Encasement Circle": "ECC",
    # Deck
    "Steel Deck": "DK",
}


@dataclass(frozen=True)
class SectionDisplayBox:
    """A rectangular envelope for a frame section, in model length units.

    Attributes:
        breadth: Overall breadth ``B`` (the local-z extent).
        depth: Overall depth ``D`` (the local-y extent).
        wall: Wall thickness for a hollow box (``0.0`` for a solid envelope).
        source: Where the dimensions came from — ``"explicit"``,
            ``"back_calc_solid"`` or ``"back_calc_hollow"``.
    """

    breadth: float
    depth: float
    wall: float = 0.0
    source: str = "explicit"

    def diagonal(self) -> float:
        """The envelope's corner-to-corner diagonal ``sqrt(B² + D²)``."""
        return math.hypot(self.breadth, self.depth)


@dataclass
class Section:
    """Base class for all frame section types.

    Stores the derived section properties common to all shapes (area, inertias,
    torsional constant, plastic moduli) plus shape‑specific dimensions in
    subclasses.

    Subclasses should override :meth:`to_fiber_patches` to generate OpenSees
    fiber patch definitions for nonlinear analysis.
    """

    name: str  # Section name (SAP2000 label)
    shape: str  # Original SAP2000 shape name e.g. "I/Wide Flange"
    material: str  # Reference to Material.name
    A: float = 0.0  # Cross-sectional area
    I33: float = 0.0  # Major-axis moment of inertia
    I22: float = 0.0  # Minor-axis moment of inertia
    J: float = 0.0  # Torsional constant
    # Plastic moduli (from manufacturer DB where available)
    Z33: Optional[float] = None
    Z22: Optional[float] = None
    # Extra
    manufacturer: Optional[str] = None
    # Stiffness modifiers from FRAME SECTION PROPERTIES 01 - GENERAL
    # (AMod, A2Mod, A3Mod, JMod, I2Mod, I3Mod — 1.0 = no modification)
    modifiers: dict[str, float] = field(default_factory=dict)
    # Section centroid location relative to the section reference point, in
    # the local 2 / 3 directions (SAP2000 ``CGOffset2`` / ``CGOffset3``).
    # Zero for doubly-symmetric shapes; non-zero for channel / angle / tee.
    cg_offset_2: float = 0.0
    cg_offset_3: float = 0.0
    # Shear-centre eccentricity in the local 2 / 3 directions (SAP2000
    # ``EccV2`` / ``EccV3``), measured from the centroid.  Zero for
    # doubly-symmetric shapes.
    ecc_v2: float = 0.0
    ecc_v3: float = 0.0
    # Trilinear flexural backbone (EI1/EI2/EI3 rigidities + break curvatures
    # d1/d2) for concentrated-plasticity members (the SAC/Ohtori benchmark).
    # ``None`` unless stamped by ``benchmarks.sac.enrich_trilinear``.  Kept
    # after ``ecc_v3`` so positional construction of the base ``Section`` class
    # is unchanged; for *subclasses* the positional order shifts, because
    # dataclass base fields precede the subclass fields (``ISection.depth``,
    # ``BoxSection`` dimensions, etc. now follow ``d2``).
    ei1: Optional[float] = None
    ei2: Optional[float] = None
    ei3: Optional[float] = None
    d1: Optional[float] = None
    d2: Optional[float] = None
    # IMK (``IMKBilin``) hinge parameters for collapse-level steel members,
    # stamped by ``benchmarks.sac.enrich_imk`` as a flattened ``dict[str, float]``
    # (``benchmarks.imk_calibration.SteelIMKParams.to_dict``).  ``None`` unless a
    # collapse-level hinge calibration has been applied.  Kept after ``d2`` so
    # the positional order of the base ``Section`` class is unchanged.
    imk_params: Optional[dict[str, float]] = None
    # Elastic section moduli (``S33``/``S22``) — first-yield ``M = fy·S``.
    # ``Z33``/``Z22`` above are the *plastic* moduli (US/CSi convention).
    # ``None`` when the source did not provide an elastic modulus (e.g. the
    # AISC steel catalogue supplies only plastic ``Zx``/``Zy``); derive from
    # ``2·I33/depth`` / ``2·I22/bf`` when one is needed.  Appended after
    # ``imk_params`` so the positional order of every earlier field is kept.
    S33: Optional[float] = None
    S22: Optional[float] = None
    # Shear areas in the local 2 / 3 directions (SAP2000 ``AS2`` / ``AS3``).
    # ``None`` when the source did not provide them; ``shear_areas()`` then
    # falls back to the shape-specific closed form (or ``None``).  Appended
    # after ``S22`` so the positional order of every earlier field is kept.
    AS2: Optional[float] = None
    AS3: Optional[float] = None

    @property
    def shape_id(self) -> str:
        """Canonical shape identifier (see SHAPE_NAMES)."""
        return SHAPE_NAMES.get(self.shape, "GEN")

    # ── Fiber-section material roles ──
    def fiber_roles(self) -> list[str]:
        """Material roles required by :meth:`to_fiber_patches`, in creation order.

        Each role is a key of the ``materials`` mapping passed to
        :meth:`to_fiber_patches`, and also fixes the OpenSees uniaxial law the
        builders create for it (see ``opensees/_sections.py``):

        * ``"steel"``    — structural steel (``Steel01``)
        * ``"concrete"`` — unconfined concrete cover / fill (``Concrete01``)
        * ``"core"``     — confined concrete core (``Concrete01``, Mander)
        * ``"rebar"``    — reinforcing steel (``Steel02``)

        The base section returns a single structural-steel role only when the
        concrete subclass overrides :meth:`to_fiber_patches` (so the builders
        have fiber patches to attach that role to); a section that keeps the
        base ``NotImplementedError`` implementation returns an empty list, and
        the builders fall back to an elastic section.  Concrete and composite
        subclasses override this to declare the extra roles the builders must
        create materials for.
        """
        if type(self).to_fiber_patches is Section.to_fiber_patches:
            return []
        return ["steel"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        """Return the SAP2000 material name backing a fiber role, or ``None``.

        ``None`` signals the builders to fall back to framework defaults for
        that role.  Composite sections (encased / filled tube) override this
        to map each role to its own material reference.
        """
        return self.material if role == "steel" else None

    def confinement_steel_fy(self, materials: dict) -> float:
        """Yield strength of the steel that confines the core (model units).

        Resolves the transverse (tie/spiral/hoop) steel yield for RC sections
        from ``tie_fy`` → ``tie_rebar_mat`` → ``rebar_material``, falling back
        to ``0.0`` when no confinement steel is defined.  Composite filled-tube
        sections override this to return the steel *tube's* yield strength,
        because their confinement comes from the tube, not from ties.
        """
        fy = getattr(self, "tie_fy", None) or 0.0
        if fy <= 0:
            name = getattr(self, "tie_rebar_mat", None) or getattr(self, "rebar_material", None)
            mat = materials.get(name) if name else None
            if mat is not None:
                fy = getattr(mat, "Fy", 0.0) or 0.0
        return fy

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Generate OpenSees ``patch`` definitions for fiber sections.

        Args:
            materials: Role → OpenSees material-tag mapping.  The roles are
                declared by :meth:`fiber_roles`; each emitted patch references
                the tag of the material role its region is made of.
            nfy: Number of fibres along the local y direction.
            nfz: Number of fibres along the local z direction.

        Returns:
            List of ``('rect'|'circ'|'straight'|'circ_layer', mat_tag, …)``
            tuples.

        Raises:
            NotImplementedError: If the section type does not support fiber
                conversion (e.g. general catalogue sections).
        """
        raise NotImplementedError(f"Fiber conversion not implemented for {type(self).__name__}")

    def shear_areas(self) -> Optional[tuple[float, float]]:
        """Timoshenko shear areas ``(Avy, Avz)``, parsed or closed-form.

        Returns the shear areas for the two transverse local directions, used by
        the shear-deformable ``ElasticTimoshenkoBeam`` element.  ``Avy`` is the
        strong-axis shear area (SAP2000 ``AS2`` — the web for an I-shape) and
        ``Avz`` the weak-axis (SAP2000 ``AS3`` — the flanges).  The parsed
        ``AS2``/``AS3`` win when both are positive; otherwise the shape-specific
        closed form (:meth:`_closed_form_shear_areas`) is used — solid rectangle
        ``5/6·A``, solid circle ``9/10·A``, I-section web/flange.  ``None`` when
        neither is available, so a caller can warn rather than silently emit a
        flexure-only "Timoshenko" beam (anti-pattern 18).
        """
        if self.AS2 is not None and self.AS3 is not None and self.AS2 > 0.0 and self.AS3 > 0.0:
            return (self.AS2, self.AS3)
        return self._closed_form_shear_areas()

    def _closed_form_shear_areas(self) -> Optional[tuple[float, float]]:
        """Shape-specific closed-form shear areas (override); ``None`` by default."""
        return None


def _rect_patches_from_regions(
    mat_tag: int,
    nfy: int,
    nfz: int,
    regions: list[tuple[float, float, float, float]],
) -> list[tuple]:
    """Build centroid-shifted rectangular fiber patches from (y1, z1, y2, z2) regions.

    Regions are expressed in a local frame (y = depth / strong axis, z = width /
    weak axis).  The helper computes the composite-area centroid of all regions
    and re-centres them on the origin so the emitted fiber section has vanishing
    first moments (sum A*ybar = sum A*zbar = 0).  This matters for asymmetric
    shapes (channel, tee, angle, double angle): the SAP2000 section properties
    (A, I33, I22) are centroidal, so the fibre mesh must be centred on the
    centroid, not the bounding-box centre.

    Args:
        mat_tag: OpenSees material tag.
        nfy: Number of fibres along the y (depth) direction per patch.
        nfz: Number of fibres along the z (width) direction per patch.
        regions: ``(y1, z1, y2, z2)`` rectangles, mutually disjoint.

    Returns:
        List of ``('rect', mat_tag, nfy, nfz, y1, z1, y2, z2)`` tuples,
        centroid-shifted.  An empty list is returned when the total area is
        non-positive (degenerate / zero-dimension input).
    """
    total_area = 0.0
    first_y = 0.0
    first_z = 0.0
    for y1, z1, y2, z2 in regions:
        height = abs(y2 - y1)
        width = abs(z2 - z1)
        area = height * width
        total_area += area
        first_y += area * (y1 + y2) / 2.0
        first_z += area * (z1 + z2) / 2.0
    if total_area <= 0.0:
        return []
    cy = first_y / total_area
    cz = first_z / total_area
    return [
        ("rect", mat_tag, nfy, nfz, y1 - cy, z1 - cz, y2 - cy, z2 - cz)
        for (y1, z1, y2, z2) in regions
    ]


# --- Shape‑specific subclasses -------------------------------------------------


@dataclass
class ISection(Section):
    """I / Wide-flange section with equal flanges.

    OpenSees fiber representation: bottom flange → web → top flange,
    all as rectangular patches.
    """

    depth: float = 0.0  # Overall depth D
    bf: float = 0.0  # Flange width B
    tf: float = 0.0  # Flange thickness
    tw: float = 0.0  # Web thickness
    # Display-only physical dimensions (for the visualiser), kept separate from
    # the analysis ``depth``/``tw`` (panel-zone geometry) so a display fallback
    # never feeds the panel-zone computation.
    depth_disp: Optional[float] = None
    tw_disp: Optional[float] = None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        mat_tag = materials["steel"]
        y1 = -self.depth / 2.0
        y2 = -self.depth / 2.0 + self.tf
        y3 = self.depth / 2.0 - self.tf
        y4 = self.depth / 2.0
        return [
            ("rect", mat_tag, nfy, nfz, y1, -self.bf / 2, y2, self.bf / 2),
            ("rect", mat_tag, nfy, nfz, y2, -self.tw / 2, y3, self.tw / 2),
            ("rect", mat_tag, nfy, nfz, y3, -self.bf / 2, y4, self.bf / 2),
        ]

    def _closed_form_shear_areas(self) -> Optional[tuple[float, float]]:
        """I-section shear areas: web (strong-axis) and flanges (weak-axis)."""
        avy = self.depth * self.tw
        avz = 2.0 * self.bf * self.tf
        if avy <= 0.0 or avz <= 0.0:
            return None
        return (avy, avz)


@dataclass
class GeneralSection(Section):
    """Generic section from catalogue or with directly specified properties.

    No shape‑specific dimensions are stored — all derived properties
    (A, I33, I22, J, etc.) are provided by SAP2000 / the catalogue.
    """

    def fiber_roles(self) -> list[str]:
        return []

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        raise NotImplementedError(
            "Fiber conversion requires a known shape type "
            "(I, Pipe, Box, etc.), not a General section"
        )


@dataclass
class PipeSection(Section):
    """Circular hollow section / pipe (CHS)."""

    od: float = 0.0  # Outer diameter
    t: float = 0.0  # Wall thickness

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Annular ring via ``patch circ``."""
        R = self.od / 2.0
        return [
            ("circ", materials["steel"], nfy, nfz, 0.0, 0.0, max(0.0, R - self.t), R, 0.0, 360.0),
        ]


@dataclass
class BoxSection(Section):
    """Rectangular hollow section / box / tube (RHS)."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B
    tf: float = 0.0  # Flange (top/bottom) thickness
    tw: float = 0.0  # Web (left/right) thickness
    # Display-only physical dimensions (see :class:`ISection`).
    depth_disp: Optional[float] = None
    tw_disp: Optional[float] = None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Four rectangular patches for the flanges and webs."""
        mat_tag = materials["steel"]
        D, B = self.depth, self.bf
        tf, tw = self.tf, self.tw
        half = D / 2.0
        hb = B / 2.0
        return [
            # Top flange
            ("rect", mat_tag, nfy, nfz, half - tf, -hb, half, hb),
            # Bottom flange
            ("rect", mat_tag, nfy, nfz, -half, -hb, -half + tf, hb),
            # Left web
            ("rect", mat_tag, nfy, nfz, -half + tf, -hb, half - tf, -hb + tw),
            # Right web
            ("rect", mat_tag, nfy, nfz, -half + tf, hb - tw, half - tf, hb),
        ]


@dataclass
class RectangularSection(Section):
    """Solid rectangular section."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B

    def fiber_roles(self) -> list[str]:
        return ["concrete", "core", "rebar"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role in ("concrete", "core"):
            return self.material
        if role == "rebar":
            return getattr(self, "rebar_material", None)
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 12, nfz: int = 6
    ) -> list[tuple]:
        """Fiber patches: confined concrete core + cover + steel reinforcement.

        Material roles:
            ``"concrete"`` → unconfined cover (Concrete01)
            ``"core"``     → confined core (Concrete01)
            ``"rebar"``    → steel reinforcement (Steel02)

        Steel reinforcement is set to 0.6 % of the gross cross-sectional
        area, distributed equally between top and bottom layers with a
        cover of 40 mm.
        """
        d, b = self.depth, self.bf
        cv = 0.04  # 40 mm clear cover
        half_d, half_b = d / 2.0, b / 2.0
        core_y1, core_y2 = -half_d + cv, half_d - cv
        core_z1, core_z2 = -half_b + cv, half_b - cv

        patches: list[tuple] = [
            ("rect", materials["core"], nfy, nfz, core_y1, core_z1, core_y2, core_z2),
        ]
        # Unconfined cover patches (top, bottom, left, right)
        if cv > 0:
            patches.extend(
                [
                    ("rect", materials["concrete"], 1, nfz, -half_d, core_z1, core_y1, core_z2),
                    ("rect", materials["concrete"], 1, nfz, core_y2, core_z1, half_d, core_z2),
                    ("rect", materials["concrete"], nfy, 1, core_y1, -half_b, core_y2, core_z1),
                    ("rect", materials["concrete"], nfy, 1, core_y1, core_z2, core_y2, half_b),
                ]
            )

        # Steel reinforcement at 0.6 % of gross area
        total_steel = 0.006 * d * b
        n_bars = max(4, round(b * 2 / 0.15))  # ≈150 mm spacing
        bar_area = total_steel / n_bars if n_bars > 0 else 0.0
        if bar_area > 0:
            bar_dia = 2.0 * math.sqrt(bar_area / math.pi)
            y_top = -half_d + cv
            y_bot = half_d - cv
            top_bars = (n_bars + 1) // 2  # ceil for odd counts
            bot_bars = n_bars // 2  # floor for odd counts
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    top_bars,
                    bar_dia,
                    y_top,
                    -half_b + cv,
                    y_top,
                    half_b - cv,
                )
            )
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    bot_bars,
                    bar_dia,
                    y_bot,
                    -half_b + cv,
                    y_bot,
                    half_b - cv,
                )
            )

        return patches

    def _closed_form_shear_areas(self) -> Optional[tuple[float, float]]:
        """Solid-rectangle shear areas ``5/6·A`` in both directions."""
        if self.A <= 0.0:
            return None
        av = (5.0 / 6.0) * self.A
        return (av, av)


@dataclass
class CircularSection(Section):
    """Solid circular section / rod."""

    diameter: float = 0.0

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Solid circle via ``patch circ`` with zero inner radius."""
        R = self.diameter / 2.0
        return [
            ("circ", materials["steel"], nfy, nfz, 0.0, 0.0, 0.0, R, 0.0, 360.0),
        ]

    def _closed_form_shear_areas(self) -> Optional[tuple[float, float]]:
        """Solid-circular shear areas ``9/10·A`` in both directions."""
        if self.A <= 0.0:
            return None
        av = (9.0 / 10.0) * self.A
        return (av, av)


#: Default strain at the unconfined peak compressive stress (magnitude), used
#: by :meth:`ConcreteRectangularSection.kent_park_confinement` when a caller
#: does not supply ``eps0`` (e.g. from a stress–strain curve's ``s_fc``).
_DEFAULT_EC_UNCONF = 0.002


@dataclass
class ConcreteRectangularSection(Section):
    """Reinforced concrete rectangular section.

    SAP2000 shape: ``Concrete Rectangular``

    Confinement fields (``tie_diameter``, ``tie_spacing``, ``tie_fy``,
    ``tie_config``) describe the transverse reinforcement and feed the
    Mander et al. (1988) confinement model via
    :meth:`fiber_confinement`.  When any required tie field is missing
    (``None`` / ``<= 0``), no confinement modelling is applied and a
    conventional heuristic core (1.25–1.3 × f'c) is used by the builders.
    """

    depth: float = 0.0  # D (local y direction)
    bf: float = 0.0  # B (local z direction)
    cover: float = 0.0  # Clear cover to rebar centreline
    top_bars: int = 0
    bot_bars: int = 0
    top_bar_dia: float = 0.0
    bot_bar_dia: float = 0.0
    # SAP2000 longitudinal rebar material name from
    # "FRAME SECTION PROPERTIES 02 - CONCRETE COLUMN" / 03 - CONCRETE BEAM
    # (``RebarMatL``).  None → framework uses rebar-specific SI defaults
    # (DEFAULT_FY_REBAR_PA / DEFAULT_E_S_PA) scaled to model units.
    rebar_material: Optional[str] = None

    # ── Transverse (tie/hoop) reinforcement — Mander confinement ──
    # All geometric values are in model units; ``tie_fy`` is in model
    # stress units.  From "FRAME SECTION PROPERTIES 02 - CONCRETE COLUMN"
    # (``TieSizeL`` / ``TieSpacingT`` / ``RebarMatT``) when available.
    tie_diameter: Optional[float] = None  # tie bar diameter
    tie_spacing: Optional[float] = None  # centre-to-centre spacing
    tie_length: Optional[float] = (
        None  # total transverse steel length per hoop (model length units)
    )
    tie_fy: Optional[float] = None  # tie yield strength
    # SAP2000 transverse rebar material name (``RebarMatT``).  Used to
    # resolve ``tie_fy`` when not provided directly.  None → framework
    # falls back to the section's longitudinal ``rebar_material``.
    tie_rebar_mat: Optional[str] = None
    tie_config: str = "standard"  # "standard" | "cross_tie" | "spiral"
    ecu_max: float = 0.025  # cap on Mander spalling (ecu)
    # Longitudinal bar counts for the Mander effective-confinement
    # coefficient ``ke``.  ``long_count_x`` runs along the width (bf),
    # ``long_count_y`` along the depth (D).  0 = derive from top/bot bars.
    long_count_x: int = 0
    long_count_y: int = 0

    def _closed_form_shear_areas(self) -> Optional[tuple[float, float]]:
        """Solid-rectangle shear areas ``5/6·A`` in both directions."""
        if self.A <= 0.0:
            return None
        av = (5.0 / 6.0) * self.A
        return (av, av)

    def fiber_confinement(self, fc: float, tie_fy: float) -> Optional[dict[str, float]]:
        """Compute Mander confined-core properties for this section.

        Uses the Mander et al. (1988) model implemented in
        :mod:`fea_toolkit.model.confinement`.  All quantities use the
        same (model) unit system — the Mander engine is unit-agnostic as
        long as stress, length and strain inputs are internally
        consistent.

        Args:
            fc: Unconfined concrete compressive strength (model units).
            tie_fy: Transverse (tie) rebar yield strength (model units).

        Returns:
            Dict with keys ``fcc`` (confined strength), ``ecc`` (strain at
            confined peak) and ``ecu`` (ultimate/spalling strain) when
            complete tie data is present and geometrically valid, else
            ``None`` to signal that the caller should fall back to a
            conventional heuristic core.
        """
        if not (
            self.tie_diameter
            and self.tie_diameter > 0
            and self.tie_spacing
            and self.tie_spacing > 0
            and tie_fy
            and tie_fy > 0
        ):
            return None
        # Core dimensions to the centreline of the perimeter hoop.
        # Mander uses centreline-to-centreline of the tie, i.e. clear
        # cover + one tie diameter.
        core_bc = self.bf - 2.0 * self.cover - self.tie_diameter
        core_dc = self.depth - 2.0 * self.cover - self.tie_diameter
        if core_bc <= 0 or core_dc <= 0:
            return None
        from .confinement import ConfinementData, mander_confined

        lcx = self.long_count_x or self.top_bars or 0
        # Depth-direction bar count.  An unset long_count_y defaults to 2
        # (a single pair of bars along the depth) rather than bot_bars,
        # which would over-count the bars running along the width face.
        lcy = self.long_count_y or 2
        try:
            data = ConfinementData(
                fc=fc,
                tie_diameter=self.tie_diameter,
                tie_spacing=self.tie_spacing,
                tie_fy=tie_fy,
                core_bc=core_bc,
                core_dc=core_dc,
                long_diameter=max(self.top_bar_dia or 0.0, self.bot_bar_dia or 0.0),
                long_count_x=max(lcx, 0),
                long_count_y=max(lcy, 0),
                tie_config=self.tie_config or "standard",
                ecu_max=self.ecu_max,
            )
            res = mander_confined(data)
        except ValueError:
            return None
        return {"fcc": res.fcc, "ecc": res.ecc, "ecu": res.ecu}

    def kent_park_confinement(
        self, fc: float, tie_fy: float, *, eps0: float = _DEFAULT_EC_UNCONF, stress_to_psi: float
    ) -> Optional[dict[str, float]]:
        """Compute modified Kent--Park (Scott et al. 1982) confined-concrete points.

        Requires the transverse-steel fields ``tie_diameter`` (→ bar area),
        ``tie_spacing`` and ``tie_length`` plus a positive ``tie_fy``.  Returns
        ``None`` when any is missing (the caller falls back to Mander or the
        1.25× heuristic), exactly as :meth:`fiber_confinement` does.

        Args:
            fc: Unconfined concrete compressive strength (model units).
            tie_fy: Transverse (tie) rebar yield strength (model units).
            eps0: Strain at the unconfined peak stress (magnitude).  Defaults to
                :data:`_DEFAULT_EC_UNCONF` (0.002); callers may pass a
                stress–strain curve's ``s_fc`` instead.
            stress_to_psi: Model-stress → psi conversion factor (required — no
                default, so callers state their unit system explicitly).

        Returns:
            Dict with the ``Concrete01`` envelope points ``unconf_fcu``,
            ``unconf_ecu``, ``conf_fc``, ``conf_ec``, ``conf_fcu``, ``conf_ecu``
            (compression negative), or ``None`` when tie data is incomplete.
        """
        if not (
            self.tie_diameter
            and self.tie_diameter > 0
            and self.tie_spacing
            and self.tie_spacing > 0
            and self.tie_length
            and self.tie_length > 0
            and tie_fy
            and tie_fy > 0
        ):
            return None
        tie_area = math.pi * self.tie_diameter**2 / 4.0
        from .confinement import kent_park_confined

        return kent_park_confined(
            fc,
            eps0,
            self.depth,
            self.bf,
            self.cover,
            self.tie_spacing,
            self.tie_length,
            tie_fy,
            tie_area,
            stress_to_psi=stress_to_psi,
        )

    def fiber_roles(self) -> list[str]:
        return ["concrete", "core", "rebar"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role in ("concrete", "core"):
            return self.material
        if role == "rebar":
            return self.rebar_material
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 12, nfz: int = 6
    ) -> list[tuple]:
        """Fiber patches: confined core + unconfined cover + rebar layers.

        Material roles:
            ``"concrete"`` → unconfined concrete (Concrete01)
            ``"core"``     → confined concrete (Concrete01)
            ``"rebar"``    → steel rebar (Steel02)
        """
        d, b = self.depth, self.bf
        cv = self.cover
        if cv < 0:
            raise ValueError(f"Negative cover ({cv}) in section {self.name}")
        half_d, half_b = d / 2.0, b / 2.0
        if cv >= half_d or cv >= half_b:
            raise ValueError(
                f"Cover ({cv}) exceeds half-dimension in section {self.name}: "
                f"half_d={half_d}, half_b={half_b}"
            )
        core_y1, core_y2 = -half_d + cv, half_d - cv
        core_z1, core_z2 = -half_b + cv, half_b - cv

        patches: list[tuple] = [
            ("rect", materials["core"], nfy, nfz, core_y1, core_z1, core_y2, core_z2),
        ]
        # Unconfined cover patches — only emit when cover > 0 to avoid
        # zero-area degenerate patches.
        if cv > 0:
            patches.append(
                ("rect", materials["concrete"], nfy, 1, core_y2, -half_b, half_d, half_b),
            )
            patches.append(
                ("rect", materials["concrete"], nfy, 1, -half_d, -half_b, core_y1, half_b),
            )
        if cv > 0 and core_y2 > core_y1:
            patches.append(
                (
                    "rect",
                    materials["concrete"],
                    1,
                    max(1, nfz - 2),
                    core_y1,
                    -half_b,
                    core_y2,
                    core_z1,
                )
            )
            patches.append(
                (
                    "rect",
                    materials["concrete"],
                    1,
                    max(1, nfz - 2),
                    core_y1,
                    core_z2,
                    core_y2,
                    half_b,
                )
            )
        # Rebar layers — convert diameter to cross-sectional area
        if self.top_bars and self.top_bar_dia > 0:
            area_bar = math.pi * (self.top_bar_dia / 2.0) ** 2
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    self.top_bars,
                    area_bar,
                    half_d - cv,
                    -half_b + cv,
                    half_d - cv,
                    half_b - cv,
                )
            )
        if self.bot_bars and self.bot_bar_dia > 0:
            area_bar = math.pi * (self.bot_bar_dia / 2.0) ** 2
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    self.bot_bars,
                    area_bar,
                    -half_d + cv,
                    -half_b + cv,
                    -half_d + cv,
                    half_b - cv,
                )
            )
        return patches


@dataclass
class ConcreteCircularSection(Section):
    """Reinforced concrete circular section.

    SAP2000 shape: ``Concrete Circular``

    Confinement fields (``tie_diameter``, ``tie_spacing``, ``tie_fy``,
    ``tie_config``) describe the spiral/circular hoop reinforcement and
    feed the Mander et al. (1988) confinement model via
    :meth:`fiber_confinement`.  When any required tie field is missing,
    no confinement modelling is applied and a conventional heuristic
    core (1.25–1.3 × f'c) is used by the builders.
    """

    diameter: float = 0.0
    cover: float = 0.0
    bar_count: int = 0
    bar_dia: float = 0.0
    # SAP2000 longitudinal rebar material name (``RebarMatL``) — see
    # :class:`ConcreteRectangularSection`.
    rebar_material: Optional[str] = None

    # ── Transverse (spiral/hoop) reinforcement — Mander confinement ──
    # Geometric values in model units; ``tie_fy`` in model stress units.
    tie_diameter: Optional[float] = None  # spiral/hoop bar diameter
    tie_spacing: Optional[float] = None  # centre-to-centre pitch
    tie_fy: Optional[float] = None  # transverse yield strength
    # SAP2000 transverse rebar material name (``RebarMatT``).  Used to
    # resolve ``tie_fy`` when not provided directly.  None → framework
    # falls back to the section's longitudinal ``rebar_material``.
    tie_rebar_mat: Optional[str] = None
    tie_config: str = "spiral"  # "spiral" | "standard" | "cross_tie"
    ecu_max: float = 0.025  # cap on Mander spalling (ecu)

    def fiber_confinement(self, fc: float, tie_fy: float) -> Optional[dict[str, float]]:
        """Compute Mander confined-core properties for this section.

        Uses the Mander et al. (1988) model implemented in
        :mod:`fea_toolkit.model.confinement`.  For circular sections the
        ``"spiral"`` configuration is used (perimeter spiral or circular
        hoops).

        Args:
            fc: Unconfined concrete compressive strength (model units).
            tie_fy: Transverse (spiral/hoop) rebar yield strength (model
                units).

        Returns:
            Dict with keys ``fcc``, ``ecc`` and ``ecu`` when complete tie
            data is present and geometrically valid, else ``None``.
        """
        if not (
            self.tie_diameter
            and self.tie_diameter > 0
            and self.tie_spacing
            and self.tie_spacing > 0
            and tie_fy
            and tie_fy > 0
        ):
            return None
        core_d = self.diameter - 2.0 * self.cover - self.tie_diameter
        if core_d <= 0:
            return None
        from .confinement import ConfinementData, mander_confined

        try:
            data = ConfinementData(
                fc=fc,
                tie_diameter=self.tie_diameter,
                tie_spacing=self.tie_spacing,
                tie_fy=tie_fy,
                core_bc=core_d,
                core_dc=core_d,
                long_diameter=self.bar_dia or 0.0,
                long_count_x=self.bar_count or 0,
                long_count_y=self.bar_count or 0,
                tie_config=self.tie_config or "spiral",
                ecu_max=self.ecu_max,
            )
            res = mander_confined(data)
        except ValueError:
            return None
        return {"fcc": res.fcc, "ecc": res.ecc, "ecu": res.ecu}

    def fiber_roles(self) -> list[str]:
        return ["concrete", "core", "rebar"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role in ("concrete", "core"):
            return self.material
        if role == "rebar":
            return self.rebar_material
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 12, nfz: int = 6
    ) -> list[tuple]:
        """Fiber patches: confined core ring + unconfined cover + rebar ring."""
        R = self.diameter / 2.0
        cv = self.cover
        if cv < 0:
            raise ValueError(f"Negative cover ({cv}) in section {self.name}")
        if cv >= R:
            raise ValueError(f"Cover ({cv}) exceeds radius ({R}) in section {self.name}")
        R_core = max(0.0, R - cv)
        patches: list[tuple] = [
            ("circ", materials["core"], nfy, nfz, 0.0, 0.0, 0.0, R_core, 0.0, 360.0),
        ]
        # Cover ring — only emit when cover > 0 to avoid degenerate zero-area patch.
        if cv > 0:
            patches.append(
                ("circ", materials["concrete"], nfy, nfz, 0.0, 0.0, R_core, R, 0.0, 360.0),
            )
        if self.bar_count and self.bar_dia > 0:
            area_bar = math.pi * (self.bar_dia / 2.0) ** 2
            R_rebar = R - self.cover
            patches.append(
                (
                    "circ_layer",
                    materials["rebar"],
                    self.bar_count,
                    area_bar,
                    0.0,
                    0.0,
                    R_rebar,
                    0.0,
                    360.0,
                )
            )
        return patches


@dataclass
class ChannelSection(Section):
    """Channel / C‑section."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B
    tf: float = 0.0  # Flange thickness
    tw: float = 0.0  # Web thickness

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Three rectangular patches (bottom flange -> web -> top flange), centroid-shifted.

        The web sits at one edge (z in [0, tw]) with both flanges extending to
        the other side (z in [0, bf]); the web spans only the depth between the
        flanges so the three patches are disjoint.  The composite centroid is
        re-centred on the origin by :func:`_rect_patches_from_regions`.
        """
        D, B, tf, tw = self.depth, self.bf, self.tf, self.tw
        half = D / 2.0
        return _rect_patches_from_regions(
            materials["steel"],
            nfy,
            nfz,
            [
                # Bottom flange
                (-half, 0.0, -half + tf, B),
                # Web (between the flanges)
                (-half + tf, 0.0, half - tf, tw),
                # Top flange
                (half - tf, 0.0, half, B),
            ],
        )


@dataclass
class AngleSection(Section):
    """Single angle section (L)."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B
    tf: float = 0.0  # Flange thickness
    tw: float = 0.0  # Web thickness

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Two rectangular patches (vertical + horizontal leg), centroid-shifted.

        The vertical leg runs along y (z in [0, tw]) and the horizontal leg
        along z (y in [0, tf]); the horizontal leg starts at the outer face of
        the vertical leg so the patches are disjoint.  The heel sits at the
        origin of the local frame; the composite centroid is re-centred on the
        origin by :func:`_rect_patches_from_regions`.
        """
        D, B, tf, tw = self.depth, self.bf, self.tf, self.tw
        return _rect_patches_from_regions(
            materials["steel"],
            nfy,
            nfz,
            [
                # Vertical leg
                (0.0, 0.0, D, tw),
                # Horizontal (outstanding) leg
                (0.0, tw, tf, B),
            ],
        )


@dataclass
class DoubleAngleSection(Section):
    """Double angle section (2L)."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B (overall width including gap)
    tf: float = 0.0  # Flange thickness
    tw: float = 0.0  # Web thickness
    dis: float = 0.0  # Gap between angles

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Four rectangular patches (two back-to-back angles), centroid-shifted.

        The two angles face each other with their heel planes separated by
        ``dis``; each outstanding horizontal leg spans to the overall width
        ``bf``.  The assembly is symmetric about z; the composite centroid is
        re-centred on the origin by :func:`_rect_patches_from_regions`.
        """
        D, B, tf, tw = self.depth, self.bf, self.tf, self.tw
        gap = max(0.0, min(self.dis, B))
        half_gap = gap / 2.0
        return _rect_patches_from_regions(
            materials["steel"],
            nfy,
            nfz,
            [
                # Left vertical leg
                (0.0, -half_gap - tw, D, -half_gap),
                # Left horizontal (outstanding) leg
                (0.0, -B / 2.0, tf, -half_gap - tw),
                # Right vertical leg
                (0.0, half_gap, D, half_gap + tw),
                # Right horizontal (outstanding) leg
                (0.0, half_gap + tw, tf, B / 2.0),
            ],
        )


@dataclass
class TeeSection(Section):
    """Tee section (T)."""

    depth: float = 0.0  # D
    bf: float = 0.0  # B
    tf: float = 0.0  # Flange thickness
    tw: float = 0.0  # Web (stem) thickness

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Two rectangular patches (flange + stem), centroid-shifted.

        The flange sits at the top (y in [D - tf, D], z in [-B/2, B/2]) and the
        stem hangs below (y in [0, D - tf], z in [-tw/2, tw/2]); the patches are
        disjoint.  The composite centroid is re-centred on the origin by
        :func:`_rect_patches_from_regions` (the flange makes the tee asymmetric
        about y).
        """
        D, B, tf, tw = self.depth, self.bf, self.tf, self.tw
        return _rect_patches_from_regions(
            materials["steel"],
            nfy,
            nfz,
            [
                # Flange
                (D - tf, -B / 2.0, D, B / 2.0),
                # Stem
                (0.0, -tw / 2.0, D - tf, tw / 2.0),
            ],
        )


@dataclass
class SDSection(Section):
    """Section Designer section — may be composite, with multiple materials.

    Each polygon is a closed loop of ``(y, z)`` = ``(local 2, local 3)``
    coordinates associated with a material.  For composite sections the list
    holds contributions from steel, concrete, rebar etc., with a void/opening
    loop stored under material ``"VOID"``.  ``angle`` is the section
    local-axis angle (degrees, counter-clockwise about +local 1) — the rotation
    of the section's local axes relative to the frame's, applied at frame
    assignment.  The stored ``polygons`` are the section's **own** cross-section
    and are **not** rotated by ``angle``.
    """

    polygons: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)
    # Each tuple: (material_name, [(y1, z1), (y2, z2), ...])
    angle: float = 0.0
    # Section local-axis angle (degrees, CCW about +local 1) — frame assignment.

    def fiber_roles(self) -> list[str]:
        return []

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Placeholder — SD polygons require triangulation / meshing."""
        raise NotImplementedError(
            "Fiber conversion for SD sections requires polygon meshing — not yet implemented"
        )


@dataclass
class EncasedSection(Section):
    """Composite encased section (e.g. concrete‑encased steel).

    Stores the embedded (steel) section plus the encasement geometry and
    material.
    """

    embedded_section: Optional["Section"] = None
    encasement_material: str = ""
    encasement_depth: float = 0.0
    encasement_bf: float = 0.0

    def fiber_roles(self) -> list[str]:
        """Fiber roles, empty when the encasement has no dimensions.

        A zero / negative ``encasement_depth`` or ``encasement_bf`` means no
        concrete encasement geometry was supplied (the parsers do not populate
        it), so :meth:`to_fiber_patches` would raise :class:`ValueError`.  The
        builders use the elastic fallback instead of reaching that error.
        """
        if self.encasement_depth <= 0 or self.encasement_bf <= 0:
            return []
        return ["steel", "concrete"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role == "steel":
            return (
                self.embedded_section.material
                if self.embedded_section is not None
                else self.material
            )
        if role == "concrete":
            return self.encasement_material or None
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Steel core + concrete encasement patches.

        The concrete encasement is emitted as a full rectangle and the embedded
        (steel) section's patches are overlaid on top.  The steel region is
        therefore counted twice (once as concrete, once as steel) — a documented
        simplification; a proper composite section would subtract the embedded
        steel region from the encasement.
        """
        D, B = self.encasement_depth, self.encasement_bf
        if D <= 0 or B <= 0:
            raise ValueError(f"Encased section {self.name} has invalid encasement dims ({D} x {B})")
        patches: list[tuple] = [
            ("rect", materials["concrete"], nfy, nfz, -D / 2.0, -B / 2.0, D / 2.0, B / 2.0),
        ]
        if self.embedded_section is not None:
            # The embedded section is steel; pass the full role map so its own
            # to_fiber_patches() resolves its ``"steel"`` tag.
            patches.extend(
                self.embedded_section.to_fiber_patches(materials=materials, nfy=nfy, nfz=nfz)
            )
        return patches


@dataclass
class ConcreteFilledTubeSection(Section):
    """Concrete-filled steel tube (CFT) — rectangular hollow section (RHS).

    A steel tube (four wall patches) filled with a concrete core and an
    optional longitudinal rebar layer.  This covers the ``SHAPE
    "Filled Steel Tube"`` (RHS) case; the ``Filled Steel Pipe`` (CHS) analogue
    is :class:`ConcreteFilledPipeSection`.
    """

    depth: float = 0.0  # outer depth D
    bf: float = 0.0  # outer width B
    tf: float = 0.0  # flange (top/bottom) wall thickness
    tw: float = 0.0  # web (left/right) wall thickness
    fill_material: str = ""  # concrete fill material name
    # SAP2000 longitudinal rebar material name (``RebarMatL``).  None →
    # framework rebar defaults (see :class:`ConcreteRectangularSection`).
    rebar_material: Optional[str] = None
    # Optional longitudinal rebar (0 / absent → no rebar layers).  ``cover``
    # is measured from the inner tube face to the rebar centreline.
    cover: float = 0.0
    top_bars: int = 0
    bot_bars: int = 0
    top_bar_dia: float = 0.0
    bot_bar_dia: float = 0.0

    def fiber_roles(self) -> list[str]:
        return ["steel", "concrete", "rebar"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role == "steel":
            return self.material
        if role == "concrete":
            return self.fill_material or None
        if role == "rebar":
            return self.rebar_material
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Steel tube + unconfined concrete core (+ optional rebar).

        The concrete core is modelled as **unconfined** — the steel tube's
        confinement of the fill is not Mander-tie confinement, so a
        conservative unconfined core is used until a CFT confinement model
        lands (guardrail §12).
        """
        D, B, tf, tw = self.depth, self.bf, self.tf, self.tw
        half_d, half_b = D / 2.0, B / 2.0
        patches: list[tuple] = [
            # Steel tube (top/bottom flanges, left/right webs)
            ("rect", materials["steel"], nfy, nfz, half_d - tf, -half_b, half_d, half_b),
            ("rect", materials["steel"], nfy, nfz, -half_d, -half_b, -half_d + tf, half_b),
            (
                "rect",
                materials["steel"],
                nfy,
                nfz,
                -half_d + tf,
                -half_b,
                half_d - tf,
                -half_b + tw,
            ),
            (
                "rect",
                materials["steel"],
                nfy,
                nfz,
                -half_d + tf,
                half_b - tw,
                half_d - tf,
                half_b,
            ),
        ]
        # Concrete core (inner void)
        cy1, cy2 = -half_d + tf, half_d - tf
        cz1, cz2 = -half_b + tw, half_b - tw
        if cy2 > cy1 and cz2 > cz1:
            patches.append(("rect", materials["concrete"], nfy, nfz, cy1, cz1, cy2, cz2))
        # Optional longitudinal rebar (top/bottom layers)
        if self.top_bars and self.top_bar_dia > 0:
            area_bar = math.pi * (self.top_bar_dia / 2.0) ** 2
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    self.top_bars,
                    area_bar,
                    cy2 - self.cover,
                    cz1 + self.cover,
                    cy2 - self.cover,
                    cz2 - self.cover,
                )
            )
        if self.bot_bars and self.bot_bar_dia > 0:
            area_bar = math.pi * (self.bot_bar_dia / 2.0) ** 2
            patches.append(
                (
                    "straight",
                    materials["rebar"],
                    self.bot_bars,
                    area_bar,
                    cy1 + self.cover,
                    cz1 + self.cover,
                    cy1 + self.cover,
                    cz2 - self.cover,
                )
            )
        return patches


@dataclass
class ConcreteFilledPipeSection(Section):
    """Concrete-filled steel pipe (CFT) — circular hollow section (CHS).

    A steel pipe (annular wall) filled with a concrete core and an optional
    longitudinal rebar ring.  The concrete core is modelled as **unconfined**
    (see :class:`ConcreteFilledTubeSection`); a CFT confinement model is
    planned (see ``docs/cft_confinement_plan.md``).
    """

    od: float = 0.0  # outer diameter
    t: float = 0.0  # wall thickness
    fill_material: str = ""  # concrete fill material name
    # SAP2000 longitudinal rebar material name (``RebarMatL``).  None →
    # framework rebar defaults (see :class:`ConcreteRectangularSection`).
    rebar_material: Optional[str] = None
    # Optional longitudinal rebar ring (0 / absent → no rebar).  ``cover`` is
    # measured from the inner pipe face to the rebar centreline.
    cover: float = 0.0
    bar_count: int = 0
    bar_dia: float = 0.0

    def fiber_roles(self) -> list[str]:
        return ["steel", "concrete", "rebar"]

    def fiber_role_material(self, role: str) -> Optional[str]:
        if role == "steel":
            return self.material
        if role == "concrete":
            return self.fill_material or None
        if role == "rebar":
            return self.rebar_material
        return None

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        """Steel pipe + unconfined concrete core (+ optional rebar ring).

        The concrete core is modelled as **unconfined** — the pipe's
        confinement of the fill is not Mander-tie confinement, so a
        conservative unconfined core is used until a CFT confinement model
        lands (guardrail §12).
        """
        R = self.od / 2.0
        R_core = max(0.0, R - self.t)
        patches: list[tuple] = [
            # Steel pipe (annular wall)
            ("circ", materials["steel"], nfy, nfz, 0.0, 0.0, R_core, R, 0.0, 360.0),
        ]
        # Concrete core (inner void)
        if R_core > 0:
            patches.append(
                ("circ", materials["concrete"], nfy, nfz, 0.0, 0.0, 0.0, R_core, 0.0, 360.0)
            )
        # Optional longitudinal rebar ring
        if self.bar_count and self.bar_dia > 0:
            area_bar = math.pi * (self.bar_dia / 2.0) ** 2
            R_rebar = R_core - self.cover
            if R_rebar > 0:
                patches.append(
                    (
                        "circ_layer",
                        materials["rebar"],
                        self.bar_count,
                        area_bar,
                        0.0,
                        0.0,
                        R_rebar,
                        0.0,
                        360.0,
                    )
                )
        return patches


@dataclass
class ShellSection(Section):
    """Shell / area section (2‑D)."""

    thickness: float = 0.0
    # SAP2000 area-section rebar material name from
    # "AREA SECTION PROPERTY DESIGN PARAMETERS" (``RebarMat``).  None →
    # framework defaults apply for nonlinear wall/slab analysis.
    rebar_material: Optional[str] = None
    # CSI "Modeling Type" / ``Type`` field — the shell formulation as authored
    # in the source model: ``"Shell-Thin"``, ``"Shell-Thick"``, ``"Membrane"``,
    # ``"Plate-Thin"``, ``"Plate-Thick"`` (ETABS ``"SHELL"`` is normalised to
    # ``"Shell-Thin"``).  ``None`` = unspecified → thin default.  Selects the
    # shell element family; see ``opensees/shell_families.py``.
    shell_type: Optional[str] = None
    # Bending (out-of-plane) thickness from SAP2000 ``BendThick``.  A shell
    # authored with a distinct bending thickness — e.g. a thin slab whose
    # membrane thickness differs from its flexural thickness — keeps the two
    # apart; ``None`` means the membrane :attr:`thickness` governs bending too.
    bend_thick: Optional[float] = None
    # SAP2000 area-section stiffness modifiers, keyed by the CSI column name:
    # ``F11Mod``/``F22Mod``/``F12Mod`` (membrane), ``M11Mod``/``M22Mod``/``M12Mod``
    # (bending), ``V13Mod``/``V23Mod`` (transverse shear).  ``None`` = unmodified.
    stiffness_modifiers: Optional[dict[str, float]] = None
    # SAP2000 ``DrillDOF`` — whether the section retains the drilling (normal
    # rotation) degree of freedom.  ``None`` = unspecified.
    drill_dof: Optional[bool] = None

    def fiber_roles(self) -> list[str]:
        return []

    def to_fiber_patches(
        self, materials: dict[str, int], nfy: int = 8, nfz: int = 4
    ) -> list[tuple]:
        raise NotImplementedError("Fiber conversion is not applicable to ShellSection")


@dataclass
class DeckSection(ShellSection):
    """Composite metal-deck shell section (SAFE ``DECK PROPERTY DEFINITIONS``).

    Extends :class:`ShellSection` with the composite deck's metal-deck
    material and deck (rib) depth; the concrete topping thickness is held by
    :attr:`ShellSection.thickness`.
    """

    deck_material: Optional[str] = None  # metal deck material name
    deck_depth: float = 0.0  # deck rib depth


# ── Element creation properties (resolved by Preprocessor) ─────────────


@dataclass
class FrameElementProperties:
    """Resolved element creation parameters for a single frame element.

    Populated by the Preprocessor from config (three-level resolution:
    per-ID override → selection group → role default), consumed by the
    AnalysisBuilder when creating OpenSees elements.

    Args:
        element_type: OpenSees element command name, e.g.
            ``"elasticBeamColumn"``, ``"nonlinearBeamColumn"``,
            ``"dispBeamColumn"``, ``"forceBeamColumn"``, ``"truss"``.
            ``None`` means "not set for this member" — the builder falls
            back to the global ``element_type`` config key.
        material_strategy: Controls section/material creation.
            ``"elastic"``, ``"fiber_steel"``, ``"fiber_rc"``,
            ``"steel02"``.  ``None`` means "not set for this member".
        integration_type: Integration rule for beam-column elements.
            ``None`` / ``"Lobatto"``, ``"Legendre"``, ``"Radau"``,
            ``"NewtonCotes"``, ``"HingeRadau"``, ``"HingeMidpoint"``,
            ``"HingeRadauTwo"``, ``"UserHinge"``.
        num_integration_points: Number of integration points.
            0 = use element default (3 for elastic, 4-5 for fiber).
        hinge_params: Dict of hinge parameters keyed by name, e.g.
            ``{"lpI": 0.1, "lpJ": 0.1}`` for hinge plasticity models.
            Each supported key has an assumed unit type (values authored in
            the model's unit system): ``lpI``/``lpJ`` are lengths (L);
            ``My``/``My_pos``/``My_neg``/``Mc``/``Mc_pos``/``Mc_neg``/``Mp``
            are moments (F·L); any other key (plastic rotations, ratios, …)
            is dimensionless and left unchanged by unit conversion.  See
            ``docs/element_properties_config.md``.
    """

    element_type: Optional[str] = None
    material_strategy: Optional[str] = None
    integration_type: Optional[str] = None
    num_integration_points: int = 0
    hinge_params: Optional[dict[str, float]] = None


@dataclass
class AreaElementProperties:
    """Resolved element creation parameters for a single area element.

    Populated by the Preprocessor from config (three-level resolution:
    per-ID override → selection group → role default), consumed by the
    AnalysisBuilder when creating OpenSees shell elements.

    Args:
        element_type: OpenSees shell element command, the ``"auto"`` sentinel
            (resolve the family from the section's ``shell_type``), or
            ``None`` for loads-only (no element created, mass still added).
            Explicit names: ``"ShellDKGQ"``, ``"ShellNLDKGQ"``,
            ``"ASDShellQ4"``, ``"ShellMITC4"`` (legacy quad-only).  See
            ``opensees/shell_families.py``.
        material_strategy: Controls section/material creation.
            ``"elastic"``, ``"layered_rc"``, ``"layered_steel"``.
        thickness: Override shell thickness (model units).
            ``None`` = use value from SAP section properties.
        nd_material_names: References into the ``nd_materials`` dict
            for this area's layered section (only used when
            ``material_strategy`` is ``"layered_rc"`` /
            ``"layered_steel"``).
        layer_stack: Direct list of :class:`ShellFiberLayer` objects,
            overriding ``nd_material_names`` if both are present.
        layered_section_group_key: Key used to look up the layered section
            group configuration (e.g. from the element property config or
            area ID). Only relevant when ``material_strategy`` is
            ``"layered_rc"`` / ``"layered_steel"``.
    """

    element_type: Optional[str] = "auto"  # == opensees.shell_families.SHELL_FAMILY_AUTO
    material_strategy: str = "elastic"
    thickness: Optional[float] = None
    nd_material_names: list[str] = field(default_factory=list)
    layer_stack: list["ShellFiberLayer"] = field(default_factory=list)
    layered_section_group_key: Optional[str] = None


@dataclass
class NDMaterial:
    """Multi‑axial (nD) material for nonlinear shell analysis.

    These are used with ``LayeredShellFiberSection`` in Xara/OpenSeesRT.

    Args:
        name: Unique material name.
        material_type: ``"ElasticIsotropic"``, ``"J2PlateFibre"``,
            ``"ConcreteS"``, ``"PlaneStressUserMaterial"``, or
            ``"PlateFromPlaneStress"``.
        E: Young's modulus (Pa).
        nu: Poisson's ratio.
        fy: Yield stress for J2PlateFibre (Pa).
        Hiso: Isotropic hardening modulus for J2PlateFibre.
        Hkin: Kinematic hardening modulus for J2PlateFibre.
        fc: Compressive strength for ConcreteS / PlaneStressUserMaterial
            (Pa, positive magnitude).
        ft: Tensile strength for ConcreteS / PlaneStressUserMaterial (Pa).
        Es: Steel rebar stiffness for ConcreteS (0 = plain concrete).
        fcu: Crushing strength for PlaneStressUserMaterial (Pa, positive
            magnitude; OpenSees stores negative).
        epsc0: Strain at peak compressive strength for
            PlaneStressUserMaterial (positive magnitude; OpenSees stores
            negative).
        epscu: Crushing strain for PlaneStressUserMaterial (positive
            magnitude; OpenSees stores negative).
        epstu: Ultimate tensile strain for PlaneStressUserMaterial.
        stc: Shear retention factor (0..1) reducing shear stiffness after
            tensile cracking for PlaneStressUserMaterial.
        nstatevs: Number of material state variables for
            PlaneStressUserMaterial (defaults to the OpenSeesPy example
            value 40).
        nprops: Number of material properties for PlaneStressUserMaterial
            (7 for the standard damage/smeared-crack model).
        Eout: Out-of-plane shear modulus for ``PlateFromPlaneStress`` (Pa).
            ``None`` derives ``G = E / (2(1+nu))`` automatically.
        density: Mass density for ``FSAM`` (mass per volume, passed through
            unit scaling unchanged).  Non-zero is required for dynamic
            analysis.
        sx: Name of the uniaxial steel material for the x direction in
            ``model_data.materials`` (``FSAM`` only).  Resolved to an
            OpenSees tag at build time.
        sy: Name of the uniaxial steel material for the y direction in
            ``model_data.materials`` (``FSAM`` only).
        conc: Name of the uniaxial concrete material in
            ``model_data.materials`` (``FSAM`` only).  The concrete law must
            implement ``getCrackingStrain()`` (e.g. ``ConcreteCM``).
        rou_x: x-direction reinforcement ratio (dimensionless, ``FSAM`` only).
        rou_y: y-direction reinforcement ratio (dimensionless, ``FSAM`` only).
        alfadow: Wall inclination angle (degrees, ``FSAM`` only; 45 is
            typical).
    """

    name: str
    material_type: str = "ElasticIsotropic"
    E: float = 200.0e9
    nu: float = 0.3
    fy: float = 400.0e6
    Hiso: float = 0.0
    Hkin: float = 0.0
    fc: float = 30.0e6
    ft: float = 3.0e6
    Es: float = 0.0
    fcu: float = 25.5e6
    epsc0: float = 0.002
    epscu: float = 0.006
    epstu: float = 0.001
    stc: float = 0.2
    nstatevs: int = 40
    nprops: int = 7
    Eout: Optional[float] = None
    # ── FSAM (fixed-strut-angle model) fields ──
    density: float = 0.0
    sx: str = ""
    sy: str = ""
    conc: str = ""
    rou_x: float = 0.0
    rou_y: float = 0.0
    alfadow: float = 45.0

    def fsam_referenced_material_names(self) -> tuple[str, ...]:
        """Return the uniaxial material names referenced by an FSAM law.

        For ``material_type == "FSAM"`` this is ``(sx, sy, conc)``
        (empty strings omitted); for all other types it is empty.

        Returns:
            Tuple of uniaxial material names referenced by this nD
            material.
        """
        if self.material_type != "FSAM":
            return ()
        return tuple(n for n in (self.sx, self.sy, self.conc) if n)

    def to_tcl(
        self,
        tag: int,
        wrapper_tag: int = 0,
        mat_tags: Optional[dict[str, int]] = None,
    ) -> str:
        """Return the Tcl command to create this nD material in OpenSees.

        Args:
            tag: Integer tag for this material.
            wrapper_tag: For ``PlateFromPlaneStress``, the tag for the
                plane-stress material being wrapped.  Ignored for other
                types.
            mat_tags: Dict mapping uniaxial material name → integer tag.
                Required for ``FSAM`` (its ``sx`` / ``sy`` / ``conc``
                fields reference uniaxial material names, which must be
                resolved to tags).  Ignored for other types.

        Returns:
            Tcl command string.

        Raises:
            LookupError: If any of ``sx`` / ``sy`` / ``conc`` is empty (an
                unset FSAM reference) or if a referenced uniaxial material
                name for ``FSAM`` is missing from *mat_tags*.
        """
        t = self.material_type
        if t == "ElasticIsotropic":
            return f"nDMaterial ElasticIsotropic {tag} {self.E:g} {self.nu:g}"
        if t == "J2PlateFibre":
            return (
                f"nDMaterial J2PlateFibre {tag} {self.E:g} {self.nu:g}"
                f" {self.fy:g} {self.Hiso:g} {self.Hkin:g}"
            )
        if t == "ConcreteS":
            return (
                f"nDMaterial ConcreteS {tag} {self.E:g} {self.nu:g}"
                f" {self.fc:g} {self.ft:g} {self.Es:g}"
            )
        if t == "PlaneStressUserMaterial":
            # OpenSees sign convention: fcu/epsc0/epscu are negative.
            return (
                f"nDMaterial PlaneStressUserMaterial {tag} {self.nstatevs} {self.nprops} "
                f"{self.fc:g} {self.ft:g} {-self.fcu:g} "
                f"{-self.epsc0:g} {-self.epscu:g} {self.epstu:g} {self.stc:g}"
            )
        if t == "PlateFromPlaneStress":
            src = wrapper_tag or tag
            eout = self.Eout if self.Eout is not None else self.E / (2.0 * (1.0 + self.nu))
            return f"nDMaterial PlateFromPlaneStress {tag} {src} {eout:g}"
        if t == "FSAM":
            # OpenSees command (verified against the shipped wheel):
            #   nDMaterial FSAM $mattag $rho $sX $sY $conc $rouX $rouY $nu $alfadow
            # sX / sY / conc are uniaxial material TAGS resolved from names.
            if not mat_tags:
                raise LookupError(
                    f"FSAM material '{self.name}' requires mat_tags to resolve "
                    f"uniaxial material names (sx={self.sx!r}, sy={self.sy!r}, "
                    f"conc={self.conc!r}) to tags"
                )
            # Validate the references are set before resolving tags.  Empty
            # names (the dataclass default) are unset references, reported
            # per-field rather than as missing tags.
            unset = [
                fld
                for fld, val in (("sx", self.sx), ("sy", self.sy), ("conc", self.conc))
                if not val
            ]
            if unset:
                raise LookupError(
                    f"FSAM material '{self.name}' has unset uniaxial material "
                    f"reference(s): {', '.join(unset)}"
                )
            missing = sorted(n for n in (self.sx, self.sy, self.conc) if n not in mat_tags)
            if missing:
                raise LookupError(
                    f"FSAM material '{self.name}' references uniaxial material(s) "
                    f"{missing} not present in the model materials"
                )
            return (
                f"nDMaterial FSAM {tag} {self.density:g} "
                f"{mat_tags[self.sx]} {mat_tags[self.sy]} {mat_tags[self.conc]} "
                f"{self.rou_x:g} {self.rou_y:g} {self.nu:g} {self.alfadow:g}"
            )
        return f"nDMaterial {t} {tag} {self.E:g} {self.nu:g}"


@dataclass
class ShellFiberLayer:
    """A single layer in a ``LayeredShellFiberSection``.

    Args:
        thickness: Layer thickness (same units as model).
        nd_material: Name of the :class:`NDMaterial` for this layer.
        n_ip: Number of integration points through this layer (default 4).
    """

    thickness: float
    nd_material: str
    n_ip: int = 4


@dataclass
class LayeredShellSection:
    """Layered shell section for nonlinear shear wall analysis.

    Corresponds to ``LayeredShellFiberSection`` in Xara/OpenSeesRT.
    Each layer is a :class:`ShellFiberLayer` with an nD material reference.

    Usage::

        section = LayeredShellSection(
            name="WallSec",
            layers=[
                ShellFiberLayer(0.15, "Concrete"),
                ShellFiberLayer(0.01, "Rebar"),
                ShellFiberLayer(0.15, "Concrete"),
            ],
        )
    """

    name: str
    layers: list[ShellFiberLayer] = field(default_factory=list)

    def to_tcl(self, tag: int, mat_tags: dict[str, int]) -> str:
        """Return the Tcl command to create this layered shell section.

        Emits ``section LayeredShell <tag> <nLayers>`` followed by
        ``<matTag> <thickness>`` for each layer.

        .. note::

           The OpenSees ``LayeredShell`` section syntax accepts only
           ``(matTag, thickness)`` per layer — the ``nIP`` field on
           :class:`ShellFiberLayer` is metadata for display purposes only.

        Args:
            tag: Integer tag for the section.
            mat_tags: Dict mapping NDMaterial name → integer tag.

        Returns:
            Tcl ``section LayeredShell ...`` command string.

        Raises:
            KeyError: If any layer's ``nd_material`` is not in
                *mat_tags*.
        """
        parts = [f"section LayeredShell {tag} {len(self.layers)}"]
        for layer in self.layers:
            mt = mat_tags[layer.nd_material]  # fail hard on missing material
            parts.append(f"{mt} {layer.thickness:g}")
        return "   ".join(parts)


# --- Non‑section dataclasses ---------------------------------------------------


@dataclass
class FrameElement:
    """1D frame element connectivity.

    ``cardinal_point`` is the SAP2000/ETABS insertion point (1–11):

    =====  ===============
    Value  Position
    =====  ===============
    1      Bottom left
    2      Bottom centre
    3      Bottom right
    4      Middle left
    5      Middle centre
    6      Middle right
    7      Top left
    8      Top centre
    9      Top right
    10     Centroid (default)
    11     Shear centre
    =====  ===============

    ``mirror_2`` / ``mirror_3`` and ``transform_stiffness`` mirror the
    remaining columns of SAP2000's ``FRAME INSERTION POINT ASSIGNMENTS``
    table.  ``transform_stiffness`` corresponds to the GUI option *"do not
    transform frame stiffness for offsets from centroid"* in inverted
    form — ``True`` (SAP2000's ``Transform=Yes`` default) means the
    stiffness *is* transformed to account for the offset from the centroid.
    """

    elem_id: str  # SAP2000 frame label
    elem_tag: int  # numeric tag for OpenSees etc
    node_i: str
    node_j: str
    angle: float = 0.0  # Rotation about local x‑axis (degrees)
    inactive: bool = False
    parent_id: Optional[str] = None
    child_ids: list[str] = field(default_factory=list)
    t_locations: list[float] = field(
        default_factory=list
    )  # parametric positions 0..1 where split occurs
    cardinal_point: int = (
        10  # Insertion point per SAP2000/ETABS (1-11; 10=centroid, 5=middle center)
    )
    # Insertion-point flags (SAP2000 "FRAME INSERTION POINT ASSIGNMENTS")
    mirror_2: bool = False  # Mirror the section about local 2
    mirror_3: bool = False  # Mirror the section about local 3
    transform_stiffness: bool = True  # Transform stiffness for centroid offset
    # IMK (IMKBilin) hinge parameters stamped by ``benchmarks.sac.enrich_imk`` —
    # per-member (computed with the member's *actual* length).  Read by the
    # builder's ``hinge_backbone="imk"`` path in preference to the section-level
    # ``Section.imk_params``.  ``None`` when the member carries no IMK hinge
    # (e.g. the 3-story leaning column / rigid-axial link bay).
    imk_params: Optional[dict[str, float]] = None
    # Per-end IMK hinge overrides (start = ``node_i``, end = ``node_j``).  When
    # set, they win over ``imk_params`` for that member end — used by the
    # IK-2005 generic frames, whose ground-storey column carries a total-M-θ
    # base spring (``k0 = Kc``) at the base only, with a rigid (near-rigid) top.
    imk_params_i: Optional[dict[str, float]] = None
    imk_params_j: Optional[dict[str, float]] = None


# ── Null vs opening area markers ────────────────────────────────────
# CSI's built-in ``"NONE"`` section marks a *null* (geometric) area — an object
# drawn for a purpose other than contributing shell stiffness: a load patch
# (whose uniform load transfers to the enclosing slab) or a meshing guide.
# It is **not** an opening.  A true *opening* (a hole cut in a slab/wall) is
# recognised only when it is explicitly designated as one — e.g. the legacy
# ETABS 9.7 ``OPENING "YES"`` assignment flag (parsed inline by the e2k parser)
# or an explicit opening section name listed below.
_NULL_SECTION_NAMES = {"NONE"}
_OPENING_SECTION_NAMES: frozenset[str] = frozenset()


def is_null_section(name: Any) -> bool:
    """True when *name* is the built-in ``"NONE"`` (geometric/null) section.

    A null area carries no shell stiffness and is excluded from analysis, but
    it is *not* a hole: its loads (if any) transfer to the enclosing slab, and
    its boundary is a meshing constraint.  Case is not significant.
    """
    return str(name or "").strip().upper() in _NULL_SECTION_NAMES


def is_opening_section(name: Any) -> bool:
    """True when *name* is an explicit *opening* (void) section marker.

    Unlike :func:`is_null_section`, this is a positive designation of a hole.
    Most CSI exports mark openings with the ``OPENING "YES"`` assignment flag
    (handled inline by the e2k parser) rather than by a section name; this
    predicate covers the rare case of an explicit opening section name.  Case
    is not significant.
    """
    return str(name or "").strip().upper() in _OPENING_SECTION_NAMES


@dataclass
class AreaElement:
    """2D shell/area element connectivity.

    ``opening`` marks an *explicit* opening (a void hole cut in the slab/wall).
    ``null`` marks the built-in ``"NONE"`` (geometric) object — excluded from
    analysis, but kept as a load patch / meshing guide rather than a hole.  See
    :func:`is_opening_section` and :func:`is_null_section`.

    ``inactive`` is set to ``True`` when the super-element has been
    subdivided into mesh sub-elements.

    ``parent_id`` / ``child_ids`` track the subdivision hierarchy
    (mirroring :class:`FrameElement`).  The parent is the original
    super-element; children are the mesh sub-elements created by
    :func:`~fea_toolkit.model.geometry.mesh_area_elements`.

    ``joint_offsets`` / ``offset_over`` carry the ``AREA OVERWRITES - JOINT
    OFFSETS`` data — the shell reference surface is offset from the corner
    joints along the face normal (see ``docs/area_offsets.md``).
    """

    area_id: str
    area_tag: int
    node_ids: list[str]  # ordered corner nodes
    thickness: float = 0.0
    opening: bool = False  # True when this area is an explicit opening (void)
    null: bool = False  # True when this area is the built-in "NONE" (geometric) object
    #: Per-corner joint offsets from ``AREA OVERWRITES - JOINT OFFSETS``
    #: (``Offset1..Offset4``, model length units) — ``None`` when the area has no
    #: such row.  Applied per-corner by the Preprocessor (offset corner nodes +
    #: rigid links, see ``docs/area_offsets.md``).
    joint_offsets: Optional[list[float]] = None
    #: The ``OffsetOver`` column ("Object" / "Joint") alongside ``joint_offsets``.
    #: Parsed and retained, but not interpreted — both spellings collapse to a
    #: per-corner normal translation.
    offset_over: str = ""
    inactive: bool = False  # True when superseded by mesh sub‑elements
    parent_id: Optional[str] = None
    child_ids: list[str] = field(default_factory=list)


@dataclass
class Group:
    """Named group of objects."""

    name: str
    color: Optional[str] = None
    objects: list[str] = field(default_factory=list)  # "Frame:123", "Area:456", "Joint:1"


@dataclass
class LoadCase:
    """SAP2000 load case."""

    case_name: str
    case_type: str
    design_type_option: str  # "Prog Det"
    design_type: str  # 'DEAD', 'LIVE', 'SUPERDEAD', 'WIND', 'QUAKE', etc.
    design_action_option: str  # "Prog Det"
    design_action: str  # 'Non-Composite', 'Long-Term Composite', 'Short-Term Composite', etc.
    initial_condition: str = "Zero"
    modal_case: str = ""
    run_case: bool = False
    case_data: dict[str, Any] = field(
        default_factory=dict
    )  # "CASE - MODAL ..." or "CASE - RESPONSE SPECTRUM ..." etc


def patterns_from_case(lc: LoadCase) -> dict[str, float]:
    """Extract ``{LoadName: LoadSF}`` assignments from a static load case.

    Reads the ``CASE - STATIC 1 - LOAD ASSIGNMENTS`` block of *lc*.

    Args:
        lc: Static load case whose pattern assignments are to be extracted.

    Returns:
        Mapping of load-pattern name to its scale factor.  Records that
        lack an explicit ``LoadSF`` default to ``1.0``; a missing or
        malformed assignment block yields an empty dict.
    """
    sd = lc.case_data.get("CASE - STATIC 1 - LOAD ASSIGNMENTS", [])
    if isinstance(sd, list):
        return {
            a["LoadName"]: a.get("LoadSF", 1.0)
            for a in sd
            if isinstance(a, dict) and "LoadName" in a
        }
    if isinstance(sd, dict) and "LoadName" in sd:
        return {sd["LoadName"]: sd.get("LoadSF", 1.0)}
    return {}


@dataclass
class LoadPattern:
    """SAP2000 load pattern."""

    name: str
    pattern_type: str  # 'DEAD', 'LIVE', 'SUPERDEAD', 'WIND', 'QUAKE', etc.
    self_weight_factor: float = 0.0
    auto_data: dict[str, Any] = field(default_factory=dict)  # data from AUTO* tables


@dataclass
class LoadCombinationEntry:
    """One reference inside a load combination.

    A ``COMBINATION DEFINITIONS`` row names either a load case or another
    combination; the ``.s2k`` table carries no type flag (unlike ETABS's
    ``.e2k``, where each line has a ``LOAD`` / ``LOADCASE`` / ``SPEC`` /
    ``COMBO`` token), so ``kind`` is classified after parsing by resolving
    ``name`` against the model's load cases and combinations.

    Attributes:
        name: Load-case name (leaf) or combination name (branch).
        factor: Scale factor applied to the referenced result.
        kind: ``"case"`` (leaf — static, response-spectrum or modal load
            case), ``"combo"`` (branch — another combination), or
            ``"unknown"`` (the name resolves to neither, e.g. a partially
            exported model).
        mode: SAP ``Mode`` column value for a modal-case reference, else
            ``None``.
        magnitude: Author-supplied hint that this reference's result is a
            **magnitude** (a response-spectrum or SRSS-style quantity) rather
            than a signed field.  The ``.s2k`` parser leaves it ``False`` —
            :func:`~fea_toolkit.model.load_combinations._is_magnitude_entry`
            infers it from the load case's type instead.  It exists so an
            *external* combination definition can declare the fork semantics
            without the caller also having to supply the model's ``load_cases``.
    """

    name: str
    factor: float
    kind: str = "case"
    mode: Optional[int] = None
    magnitude: bool = False


@dataclass
class LoadCombination:
    """SAP2000 load combination.

    Built by :meth:`~fea_toolkit.io.s2k_parser.SAP2000Parser._get_load_combinations`
    from the ``COMBINATION DEFINITIONS`` table.

    The parsed collection is a **flat dictionary** keyed by combination name
    (``SAPModelData.load_combinations``); combinations reference each other by
    name through :attr:`entries` rather than nesting their definitions.

    Attributes:
        name: Combination name (``ComboName``).
        combo_type: Combination operator — ``"Linear Add"``, ``"Envelope"``,
            ``"Absolute Add"``, ``"SRSS"``, ``"Range Add"``, etc.
        entries: Order-preserving, duplicate-preserving list of references —
            one per ``CaseName`` / ``ScaleFactor`` row.  SAP2000 permits the
            same case or combination to appear more than once in a
            combination, and both the ordering and the repeats are kept.
        design: Non-empty design-type overrides from the combination's
            first row, keyed by SAP column (``SteelDesign``,
            ``ConcDesign``, ``AlumDesign``, ``ColdDesign``).
    """

    name: str
    combo_type: str
    entries: list[LoadCombinationEntry] = field(default_factory=list)
    design: dict[str, str] = field(default_factory=dict)


@dataclass
class MassSource:
    """SAP2000 mass source definition."""

    name: str
    elements: bool = False
    masses: bool = False
    loads: bool = False
    is_default: bool = False
    load_pattern: dict[str, float] = field(default_factory=dict)


@dataclass
class ShellUniformLoadSet:
    """ETABS shell uniform load set (``$ SHELL UNIFORM LOAD SETS``).

    A named bundle of gravity-direction pressures keyed by load pattern
    (e.g. ``{"Roof": {"SDL": 0.0034, "Live": 0.00098}}``), assigned to shell
    objects via ``$ SHELL OBJECT LOADS`` ``TYPE "UNIFLOADSET" "name"``.  The
    parser expands the reference into concrete :class:`AreaUniformLoad` records
    at parse time; this dataclass preserves the original definition (and
    ``SAPModelData.shell_uniform_load_set_assignments`` the per-area
    assignment) for introspection and editability.
    """

    name: str
    load_pattern: dict[str, float] = field(default_factory=dict)


@dataclass
class JointLoad:
    """ "JOINT LOADS - FORCE" : Concentrated load at a joint."""

    pattern: str  # name of the load pattern
    # coord_sys: CoordSys
    node_id: str
    # node_tag: int
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0
    mx: float = 0.0
    my: float = 0.0
    mz: float = 0.0
    coord_sys: str = "GLOBAL"


@dataclass
class AreaUniformLoad:
    """Uniform pressure load on an area element.

    ``value`` is the pressure (force/area) in ``direction`` (global or
    local axis).  ``to_frame`` marks SAP2000's *"AREA LOADS - UNIFORM TO
    FRAME"* assignment — the load is applied to the frame elements along
    the panel edges (``distribution`` OneWay/TwoWay) rather than to the
    shell object itself.  ``to_frame=False`` (the plain *"AREA LOADS -
    UNIFORM"* table) is a shell-object pressure, applied to the panel's
    own joints when the panel is meshed as a shell element, and to its
    perimeter frames only when it is a loads-only panel.
    """

    pattern: str  # load pattern name
    area_id: str  # area element ID
    coord_sys: str = "GLOBAL"  # 'GLOBAL' or 'Local'
    direction: str = "Gravity"  # 'Gravity', 'X', 'Y', 'Z', 'Local1', 'Local2', 'Local3'
    value: float = 0.0  # pressure (force/area)
    # ── Uniform-to-Frame (SAP) extension ──────────────────────────
    to_frame: bool = False  # True → apply to panel edge frames
    distribution: str = "TwoWay"  # 'OneWay' | 'TwoWay'
    # ── ETABS UNIFLOADSET provenance ─────────────────────────────
    # The named shell uniform load set this load was expanded from (``None`` for
    # a direct ``UNIFF`` pressure).  Lets re-expansion drop and regenerate exactly
    # the set-derived loads without touching a same-named ``UNIFF`` pressure.
    source_set: Optional[str] = None


@dataclass
class GravityLoad:
    """# "FRAME LOADS - GRAVITY"
    Frame=5   LoadPat="leg stiffener_1_t=20"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1.05
    """

    pattern: str
    # coord_sys: CoordSys
    frame_id: str
    # frame_tag: int
    multiplier_x: float = 0.0
    multiplier_y: float = 0.0
    multiplier_z: float = 0.0
    coord_sys: str = "GLOBAL"


@dataclass
class AreaGravityLoad:
    """AREA LOADS - GRAVITY table entry.

    Area=1   LoadPat="DEAD"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1
    """

    pattern: str
    area_id: str
    multiplier_x: float = 0.0
    multiplier_y: float = 0.0
    multiplier_z: float = 0.0
    coord_sys: str = "GLOBAL"


@dataclass
class FramePointLoad:
    """Concentrated load at a point along a frame ("FRAME LOADS - POINT").

    A single scalar load — a force (``load_type="Force"``) or a moment
    (``load_type="Moment"``) — applied at one position along a frame member,
    resolved in a direction exactly like the distributed-load sibling
    (:class:`FrameDistributedLoad`).  ``value`` is the magnitude in model
    units at ``rdist`` (0..1) from the I-end; ``dist`` is the same position in
    absolute model length units.

    Frame=5   LoadPat="DEAD"   CoordSys=GLOBAL   Type=Force   Dir=Gravity   DistType=RelDist   RelDist=0.5   AbsDist=2.54   F=100
    """

    pattern: str
    frame_id: str
    direction: str  # 'Gravity', 'X', 'Y', 'Z', 'LocalX', 'LocalY', 'LocalZ'
    load_type: str  # 'Force' or 'Moment'
    value: float  # magnitude (force or moment) in model units
    rdist: float  # relative distance from start (0..1)
    dist: float  # absolute distance from start (model units)
    coord_sys: str = "GLOBAL"
    load_id: str = ""  # stable id set on the retained authored source
    parent_load_id: str = ""  # a redistributed child's authored source load_id
    inactive: bool = False  # True for the retained authored source load


@dataclass
class FrameDistributedLoad:
    """ "FRAME LOADS - DISTRIBUTED" : Distributed load on a frame element.
    Frame=5   LoadPat="wind +X"   CoordSys=GLOBAL   Type=Force   Dir=X   DistType=RelDist  RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=5.08   FOverLA=1.65   FOverLB=1.65
    """

    pattern: str
    # coord_sys: CoordSys
    frame_id: str
    # frame_tag: int
    direction: str  # 'Gravity', 'Projected', 'LocalX', etc.
    load_type: str  # 'Force' or 'Moment'
    shape: str  # 'Uniform', 'Linear', 'Trapezoidal'
    val_a: float  # intensity at start (force/length)
    val_b: float  # intensity at end
    rdist_a: float  # relative distance from start
    rdist_b: float  # relative distance from start
    dist_a: float  # absolute distance from start (in model units)
    dist_b: float  # absolute distance from start
    coord_sys: str = "GLOBAL"
    load_id: str = ""  # stable id set on the retained authored source
    parent_load_id: str = ""  # a redistributed child's authored source load_id
    inactive: bool = False  # True for the retained authored source load
    #: True when this load was authored as PyNite self-weight (``add_member_self_weight``
    #: / a flagged ``self_weight=True`` dist load).  The PyNite builder re-applies the
    #: ``self_weight`` flag so a modal path keeps the consistent-mass treatment for the
    #: flagged member instead of ordinary load-derived mass.
    self_weight: bool = False


def apply_material_defaults(materials: dict[str, Material], units: dict[str, str]) -> None:
    """Fill missing material properties with SI defaults scaled to model units.

    Material-property defaults are authored in SI (Pa, N/m³, kg/m³) and
    scaled to the target unit system by the canonical ``utils`` factors:

        model_value = SI_default * scale_factor(units)

    After calling this, all materials are guaranteed to have non-zero
    values for E_mod, Fy, Fc, unit_weight, unit_mass, etc.  Consumers
    can read these values directly — no fallback logic needed.

    This is the **single source of truth** for material defaulting.
    :meth:`SAPModelData.apply_material_defaults` and
    :meth:`MeshModel.apply_material_defaults` delegate here, and the
    Preprocessor invokes it at the MeshModel boundary.

    Args:
        materials: Materials to fill in-place.
        units: Model unit dict (``{"F": ..., "L": ..., "T": ...}``).
    """
    ssf = stress_scale_factor(units)  # Pa → model stress
    wdsf = weight_density_scale_factor(units)  # N/m³ → model W-density
    mdsf = mass_density_scale_factor(units)  # kg/m³ → model M-density

    for mat in materials.values():
        is_concrete = mat.type and mat.type.lower() == "concrete"

        # E_mod — use concrete modulus for concrete, steel modulus otherwise
        if not mat.E_mod or mat.E_mod <= 0:
            if is_concrete:
                mat.E_mod = DEFAULT_E_C_PA * ssf
            else:
                mat.E_mod = DEFAULT_E_S_PA * ssf

        # Fy — use rebar default for rebar/tendon, steel default otherwise
        if not mat.Fy or mat.Fy <= 0:
            if mat.type and mat.type.lower() in ("rebar", "tendon"):
                mat.Fy = DEFAULT_FY_REBAR_PA * ssf
            else:
                mat.Fy = DEFAULT_FY_STEEL_PA * ssf

        # Fc (concrete compressive strength) — only for concrete materials
        if is_concrete and (not mat.Fc or mat.Fc <= 0):
            mat.Fc = DEFAULT_FC_PA * ssf

        # G_mod — derive from E_mod via Poisson's ratio if missing
        if not mat.G_mod or mat.G_mod <= 0:
            if mat.nu and abs(mat.nu) > 1e-12:
                mat.G_mod = mat.E_mod / (2.0 * (1.0 + abs(mat.nu)))
            elif is_concrete:
                mat.G_mod = DEFAULT_G_C_PA * ssf
            else:
                mat.G_mod = DEFAULT_G_MOD_FRAC * mat.E_mod

        # unit_weight (N/m³ → model units).  An explicitly-authored density —
        # including an explicit zero (a PyNite weightless material) — is kept;
        # only a *missing* density (defaulted 0.0) is filled.
        if not getattr(mat, "_density_explicit", False) and (
            not mat.unit_weight or abs(mat.unit_weight) < 1e-12
        ):
            if is_concrete:
                mat.unit_weight = DEFAULT_RHO_WC_SI * wdsf
            else:
                mat.unit_weight = DEFAULT_RHO_WS_SI * wdsf

        # unit_mass (kg/m³ → model units)
        if not getattr(mat, "_density_explicit", False) and (
            not mat.unit_mass or abs(mat.unit_mass) < 1e-12
        ):
            if is_concrete:
                mat.unit_mass = DEFAULT_RHO_MC_SI * mdsf
            else:
                mat.unit_mass = DEFAULT_RHO_MS_SI * mdsf


@dataclass
class ResponseSpectrumFunction:
    """A response-spectrum function from the ``FUNCTION - RESPONSE SPECTRUM`` table.

    Attributes:
        name: SAP function name (e.g. ``"UNIFRS"``).
        periods: Period ordinates (s), ascending.
        accels: Spectral accelerations (model acceleration units), one per period.
        damping: Function damping ratio (``FuncDamp``), default 0.05.
    """

    name: str
    periods: list[float]
    accels: list[float]
    damping: float = 0.05


# ═══════════════════════════════════════════════════════════════════
# SAFE-specific model extensions (parsed by io.f2k_parser / io.safe_db_parser)
# ═══════════════════════════════════════════════════════════════════


@dataclass
class PointSpring:
    """SAFE point-spring definition (``SPRING PROPERTY DEFINITIONS - POINT SPRINGS``)."""

    name: str
    stiffness: dict[str, float] = field(default_factory=dict)  # UX/UY/UZ/RX/RY/RZ
    nonlinear_option: str = "None (Linear)"
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class LineSpring:
    """SAFE line-spring definition (``SPRING PROPERTY DEFINITIONS - LINE SPRINGS``)."""

    name: str
    vertical_stiffness: float = 0.0
    rotational_stiffness: float = 0.0
    nonlinear_option: str = "None (Linear)"
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class AreaSpring:
    """SAFE area-spring definition (``SPRING PROPERTY DEFINITIONS - AREA SPRINGS``)."""

    name: str
    stiffness: dict[str, float] = field(default_factory=dict)  # U1/U2/U3
    nonlinear_options: dict[str, str] = field(default_factory=dict)  # per-direction
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class JointSpring:
    """A SAP2000 joint spring (``JOINT SPRING ASSIGNMENTS``) — a linear-elastic
    support connecting one joint to ground.

    SAP2000 has two spellings: ``1 - UNCOUPLED`` (six diagonal stiffnesses) and
    ``2 - COUPLED`` (a 6×6 symmetric stiffness matrix).  The stiffness is given
    in the joint's *local* coordinate system when ``coord_sys == "Local"``
    (which defaults to global unless the joint carries a rotated local-axes
    assignment — an advanced reference-vector assignment, or a nonzero
    angle-only rotation), in the global system when ``coord_sys == "Global"``,
    or in a named alternate coordinate system otherwise.

    Attributes:
        node_id: The SAP joint the spring attaches to.
        coord_sys: ``"Global"``, ``"Local"``, or a named coordinate system.
        stiffness: Six diagonal stiffnesses in ``U1..R3`` order — the uncoupled
            spelling, or the diagonal of a coupled matrix.  ``0.0`` means no
            spring in that DOF.
        coupled: Whether the source was the coupled (6×6) table; ``True`` means
            off-diagonal terms were present and are diagonalised away on import.
        off_diagonal: The raw off-diagonal columns of a coupled table, keyed by
            their column name (e.g. ``"U1U2"``) — retained for honesty so the
            importer can warn with the real dropped magnitudes rather than
            discarding them silently.
    """

    node_id: str
    coord_sys: str = "Local"
    stiffness: list[float] = field(default_factory=lambda: [0.0] * 6)
    coupled: bool = False
    off_diagonal: dict[str, float] = field(default_factory=dict)


@dataclass
class TendonProperty:
    """SAFE tendon section property (``TENDON SECTION PROPERTIES``)."""

    name: str
    material: str = ""
    strand_area: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class DesignStrip:
    """SAFE design strip (``STRIP OBJECT CONNECTIVITY``).

    ``segments`` holds one dict per strip segment with the start/end points
    and the start/end half-widths (left/right) captured as-authored.
    """

    name: str
    layer: str = "A"
    auto_widen: bool = False
    segments: list[dict[str, Any]] = field(default_factory=list)  # .f2k polyline segments
    ends: list[dict[str, Any]] = field(default_factory=list)  # .$sf A/B end points + widths
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class StoryDefinition:
    """A storey parsed from ETABS's ``$ STORIES - IN SEQUENCE FROM TOP``.

    The story table names each level, gives its absolute elevation (accumulated
    bottom-up from ``HEIGHT``/``ELEV``) and, for multi-tower models, the tower
    the level belongs to (``TOWER``).  ``MASTERSTORY`` / ``SIMILARTO`` record
    the "similar stories" mirroring relationship.  SAP2000 and SAFE exports
    carry no story table, so :attr:`SAPModelData.stories` is empty for them.

    This is a parse-time fact, distinct from the detection-time
    ``StoryLevel`` that :func:`fea_toolkit.model.stories.identify_stories`
    derives from it.

    Attributes:
        name: The ETABS story label (e.g. ``"ROOF"``, ``"2F"``).
        elevation: Absolute Z of the level in model length units.
        tower: The tower this story belongs to, or ``None`` in a single-tower
            model (``TOWER`` keyword).
        is_master: ``MASTERSTORY "Yes"`` — other stories may be ``similar_to``
            this one.
        similar_to: The master story this story mirrors (``SIMILARTO``), or
            ``None`` when it is not similar to another story.
    """

    name: str
    elevation: float
    tower: Optional[str] = None
    is_master: bool = False
    similar_to: Optional[str] = None


@dataclass
class ModellingOverride:
    """One Selection-scoped nonlinear modelling choice authored by a ``set_*`` verb.

    Carries *intent*, never a resolved result: a ``kind``, the parameters the
    verb accepted, and the ``Selection`` that scopes it (as its
    ``Selection.to_string()`` expression — ``None`` means the whole model).
    The :class:`~fea_toolkit.opensees.preprocessor.Preprocessor` resolves the
    records at mesh time, in order, against the working model (a later record
    overrides an earlier one **per field** on the same element — independent
    verbs on the same scope compose), exactly as the design note
    ``docs/rc_joint_model.md`` prescribes: the verb presets the choice, the
    Preprocessor resolves the selection, the builder only emits.

    Attributes:
        kind: One of ``"element_formulation"``, ``"material_model"``,
            ``"hinge_model"`` or ``"joint_model"``.
        params: The verb's parameters (already validated).
        selection: The ``Selection.to_string()`` expression scoping the
            override; ``None`` or ``""`` means the whole model.
    """

    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    selection: Optional[str] = None


#: ``ModellingOverride.kind`` vocabulary — shared between the ``set_*`` verbs
#: (which author a record) and the Preprocessor (which resolves it).  Kept here
#: in the model layer so the resolver in ``opensees/`` never imports ``workflow``.
OVERRIDE_ELEMENT_FORMULATION = "element_formulation"
OVERRIDE_MATERIAL_MODEL = "material_model"
OVERRIDE_HINGE_MODEL = "hinge_model"
OVERRIDE_JOINT_MODEL = "joint_model"


@dataclass
class SAPModelData:
    """Complete SAP2000 model data for export to OpenSees or Rhino."""

    nodes: dict[str, Node]
    restraints: dict[str, Restraint]
    materials: dict[str, Material]
    sections: dict[str, Section]
    frame_elements: dict[str, FrameElement]
    area_elements: dict[str, AreaElement]
    frame_assignments: dict[str, str]  # frame_id -> section_name
    area_assignments: dict[str, str]  # area_id -> section_name
    groups: dict[str, Group]
    frame_auto_mesh: dict[str, dict[str, Any]]  # frame_id -> auto mesh settings
    frame_end_offsets: dict[str, FrameEndOffset] = field(default_factory=dict)
    # Frame end releases keyed by frame ID (frames with no release are absent).
    frame_releases: dict[str, FrameRelease] = field(default_factory=dict)
    # Beam-column joint panel-zone assignments, keyed by joint (node) id —
    # parsed from ``JOINT PANEL ZONE ASSIGNMENTS`` (S2K) / ``PANEL ZONE
    # ASSIGNMENTS`` (E2K).  A joint with an entry defaults to the Level 2
    # ``shear_panel`` tier in the Preprocessor.  Empty when the source carries
    # no explicit panel zone.
    joint_panel_zones: dict[str, JointPanelZone] = field(default_factory=dict)
    area_mesh: dict[str, AreaMesh] = field(default_factory=dict)
    area_edge_constraints: dict[str, list[AreaEdgeConstraint]] = field(default_factory=dict)
    # Joint constraint definitions keyed by constraint name (e.g. "D1", "BODY1").
    # ``constraint_type`` distinguishes BODY / DIAPHRAGM / EQUAL / etc.
    constraints: dict[str, Constraint] = field(default_factory=dict)
    # Joint constraint assignments: SAP joint ID -> constraint name.
    constraint_assignments: dict[str, str] = field(default_factory=dict)
    # ETABS storey levels parsed from ``$ STORIES - IN SEQUENCE FROM TOP`` —
    # name, absolute elevation, tower, and the master/similar flags.  ``[]``
    # for SAP2000 / SAFE, which export no story table.  Read by
    # :func:`fea_toolkit.model.stories.identify_stories` to preserve the
    # imported story names.
    stories: list[StoryDefinition] = field(default_factory=list)
    # Loads (to be expanded later)
    load_cases: dict[str, LoadCase] = field(default_factory=dict)
    load_patterns: dict[str, LoadPattern] = field(default_factory=dict)
    # Authored load/excitation protocols — the ``P(t) = λ(t)·P_ref``
    # abstraction (monotonic pushover, static cyclic, dynamic force /
    # displacement, ground motion).  See ``model/load_protocol.py`` and
    # ``docs/analysis_framework.md``.
    load_protocols: list[LoadProtocol] = field(default_factory=list)
    # Response-spectrum functions ("FUNCTION - RESPONSE SPECTRUM" table), keyed
    # by name — a named demand spectrum the ``response_spectrum`` verb imports.
    response_spectrum_functions: dict[str, ResponseSpectrumFunction] = field(default_factory=dict)
    # Named load combinations ("COMBINATION DEFINITIONS" table), keyed by
    # combination name.
    load_combinations: dict[str, LoadCombination] = field(default_factory=dict)
    joint_loads: list[JointLoad] = field(default_factory=list)
    added_masses: dict[str, float] = field(default_factory=dict)
    # Rotational mass moments of inertia per joint (``JOINT ADDED MASS
    # ASSIGNMENTS``, columns ``MMI1``/``MMI2``/``MMI3``), keyed by node id —
    # ``(Ix, Iy, Iz)`` about the joint's global X/Y/Z axes.  Only ``Global``
    # (representable) inertia is kept here; a non-``Global`` assignment is
    # recorded in ``added_rotational_mass_coord_sys`` instead.  Consumed by the
    # builder only behind the opt-in ``config["rotational_mass"]`` flag and the
    # MASS SOURCE ``Masses`` selection (the lumped seismic mass carries no
    # rotational inertia by default).
    added_rotational_masses: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    # Sparse node id → ``CoordSys`` of a non-``Global`` rotational-mass
    # assignment.  OpenSees ``mass`` is diagonal-only, so such inertia cannot
    # be rotated faithfully and is dropped (with a warning) at consumption
    # time, without discarding any ``Global`` contribution on the same joint.
    added_rotational_mass_coord_sys: dict[str, str] = field(default_factory=dict)
    frame_dist_loads: list[FrameDistributedLoad] = field(default_factory=list)
    frame_point_loads: list[FramePointLoad] = field(default_factory=list)
    area_uniform_loads: list[AreaUniformLoad] = field(default_factory=list)
    area_gravity_loads: list[AreaGravityLoad] = field(default_factory=list)
    frame_gravity_loads: list[GravityLoad] = field(default_factory=list)
    mass_sources: dict[str, MassSource] = field(default_factory=dict)
    # ETABS shell uniform load sets — the original ``$ SHELL UNIFORM LOAD SETS``
    # definitions (keyed by set name) and the per-area assignment
    # (``area_id -> set_name``).  The reference is *also* expanded into
    # ``area_uniform_loads`` at parse time; these two fields retain the
    # authoring structure for introspection and editability.
    shell_uniform_load_sets: dict[str, ShellUniformLoadSet] = field(default_factory=dict)
    shell_uniform_load_set_assignments: dict[str, str] = field(default_factory=dict)
    # Multi-axial (nD) materials for nonlinear shell analysis
    nd_materials: dict[str, NDMaterial] = field(default_factory=dict)
    # Layered shell sections for nonlinear shear walls
    layered_shell_sections: dict[str, LayeredShellSection] = field(default_factory=dict)
    # ── SAFE-specific objects (parsed by io.f2k_parser / io.safe_db_parser) ──
    # Point/line/area spring definitions (soil / foundation support) and their
    # per-object assignments; empty for SAP2000 / ETABS models.
    point_springs: dict[str, PointSpring] = field(default_factory=dict)
    point_spring_assignments: dict[str, str] = field(default_factory=dict)
    line_springs: dict[str, LineSpring] = field(default_factory=dict)
    line_spring_assignments: dict[str, str] = field(default_factory=dict)
    area_springs: dict[str, AreaSpring] = field(default_factory=dict)
    area_spring_assignments: dict[str, str] = field(default_factory=dict)
    # SAP2000 joint springs (``JOINT SPRING ASSIGNMENTS``) — per-joint linear
    # elastic supports, distinct from the SAFE point/line/area springs above.
    # A list (not a dict) because each entry is already keyed to a node.
    joint_springs: list[JointSpring] = field(default_factory=list)
    # Tendon section properties and design strips (SAFE).
    tendons: dict[str, TendonProperty] = field(default_factory=dict)
    design_strips: dict[str, DesignStrip] = field(default_factory=dict)
    # Punching-shear design overwrites, keyed by the supported point id
    # (SAFE PUNCHING SHEAR DESIGN OVERWRITES).  ``{}`` for other formats.
    punching_shear: dict[str, Any] = field(default_factory=dict)
    # SAFE-authored object roles: area_id -> "floor" | "wall".
    area_roles: dict[str, str] = field(default_factory=dict)
    # SAFE automatic-mesh intent (global max size + per-area overrides),
    # consumed by the gmsh floor-meshing stage.  ``{}`` for SAP2000 / ETABS.
    floor_mesh_options: dict[str, Any] = field(default_factory=dict)
    # The source program the model was parsed from: ``"SAP2000"``, ``"ETABS"``
    # or ``"SAFE"``.  Set by each parser; ``"SAP2000"`` for hand-built models.
    # Used to tailor UI defaults (e.g. the mesh dialog's storey-detection flag).
    program: str = "SAP2000"
    # Provenance — the file path the model was parsed from (empty for a model
    # built in code).  Used by the analysis verbs' Tcl-export QC checkbox to
    # place the dump next to its source.
    source: str = ""
    # Default units used for all coordinates and section properties
    units: dict[str, str] = field(default_factory=lambda: {"F": "N", "L": "m", "T": "C"})
    # Link (connection / isolator) connectivity and its resolved properties.
    # Kept last so the positional order of every earlier field is unchanged
    # (these were added after ``frame_end_offsets``).  ``link_connectivity``
    # is parsed from ``CONNECTIVITY - LINK``; ``link_assignments`` maps link id
    # -> property name; ``link_properties`` holds the parsed
    # ``LINK PROPERTY DEFINITIONS`` (see ``docs/_pending_work.md`` P49).
    link_connectivity: list[LinkElement] = field(default_factory=list)
    link_assignments: dict[str, str] = field(default_factory=dict)
    link_properties: dict[str, LinkProperty] = field(default_factory=dict)
    # Selection-scoped nonlinear modelling choices authored by the ``set_*``
    # verbs (``set_element_formulation`` / ``set_material_model`` /
    # ``set_hinge_model`` / ``set_joint_model``) and resolved by the
    # Preprocessor at mesh time.  Empty for a model with no overrides.
    modelling_overrides: list[ModellingOverride] = field(default_factory=list)

    @property
    def opening_area_ids(self) -> set[str]:
        """IDs of area elements flagged as openings (voids)."""
        return {aid for aid, a in self.area_elements.items() if getattr(a, "opening", False)}

    @property
    def null_area_ids(self) -> set[str]:
        """IDs of area elements flagged as null (geometric) objects."""
        return {aid for aid, a in self.area_elements.items() if getattr(a, "null", False)}

    # ── Unit conversion factors ──────────────────────────────────────────
    # These are computed from self.units and provide a consistent way to
    # convert between model units and SI for code-based formulae.
    #
    # The properties are thin wrappers around the canonical conversion
    # functions in ``fea_toolkit.utils``:
    #
    #   value_in_SI = value_in_model_units * md.<factor>
    #   value_in_model_units = value_in_SI / md.<factor>
    #
    # e.g. ``md.length_factor == utils.length_to_si_factor(md.units)``,
    # and ``md.weight_density_factor == 1.0 / weight_density_scale_factor(md.units)``.

    @property
    def length_factor(self) -> float:
        """Factor to convert model length → metres.

        ``value_in_m = value_in_model_units * length_factor``

        Wraps :func:`fea_toolkit.utils.length_to_si_factor`.
        """
        return length_to_si_factor(self.units)

    @property
    def force_factor(self) -> float:
        """Factor to convert model force → Newtons.

        ``value_in_N = value_in_model_units * force_factor``

        Wraps :func:`fea_toolkit.utils.force_to_si_factor`.
        """
        return force_to_si_factor(self.units)

    @property
    def stress_factor(self) -> float:
        """Factor to convert model stress → Pascals.

        ``value_in_Pa = value_in_model_units * stress_factor``

        Wraps :func:`fea_toolkit.utils.stress_to_si_factor`.
        """
        return stress_to_si_factor(self.units)

    @property
    def weight_density_factor(self) -> float:
        """Factor to convert model weight density → N/m³.

        ``value_in_N_per_m3 = value_in_model_units * weight_density_factor``

        Wraps :func:`fea_toolkit.utils.weight_density_to_si_factor`.
        """
        return weight_density_to_si_factor(self.units)

    @property
    def mass_density_factor(self) -> float:
        """Factor to convert model mass density → kg/m³.

        ``value_in_kg_per_m3 = value_in_model_units * mass_density_factor``

        Wraps :func:`fea_toolkit.utils.mass_density_to_si_factor`.
        """
        return mass_density_to_si_factor(self.units)

    @property
    def lineal_force_factor(self) -> float:
        """Factor to convert model force-per-length → N/m.

        ``value_in_N_per_m = value_in_model_units * lineal_force_factor``

        Wraps :func:`fea_toolkit.utils.lineal_force_to_si_factor`.
        """
        return lineal_force_to_si_factor(self.units)

    # ── Unit conversion convenience methods ─────────────────────────────

    def model_length_to_m(self, value: float) -> float:
        """Convert a value from model length units to metres."""
        return value * self.length_factor

    def model_force_to_n(self, value: float) -> float:
        """Convert a value from model force units to Newtons."""
        return value * self.force_factor

    def model_stress_to_pa(self, value: float) -> float:
        """Convert a value from model stress units to Pascals."""
        return value * self.stress_factor

    def m_to_model_length(self, value: float) -> float:
        """Convert a value from metres to model length units."""
        Lf = self.length_factor
        return value / Lf if Lf != 0 else value

    def n_to_model_force(self, value: float) -> float:
        """Convert a value from Newtons to model force units."""
        Ff = self.force_factor
        return value / Ff if Ff != 0 else value

    # ── Material defaults ───────────────────────────────────────────────

    def apply_material_defaults(self) -> None:
        """Fill missing material properties with SI defaults scaled to model units.

        Material-property defaults are authored in SI (Pa, N/m³, kg/m³)
        and scaled to the model's unit system by the canonical
        ``utils`` factors:

            model_value = SI_default * scale_factor(units)

        After calling this, all materials are guaranteed to have non-zero
        values for E_mod, Fy, Fc, unit_weight, unit_mass, etc.  Consumers
        can read these values directly — no fallback logic needed.

        Delegates to the module-level :func:`apply_material_defaults`
        (the single source of truth shared with :class:`MeshModel`).
        """
        apply_material_defaults(self.materials, self.units)

    # ── Utility methods ──────────────────────────────────────────

    def max_node_tag(self) -> int:
        """Return the maximum ``node_tag`` in the model, or 0 if empty."""
        return max((n.node_tag for n in self.nodes.values()), default=0)

    def auto_detect_static_cases(self) -> list[str]:
        """Return names of static (LinStatic) load cases from the model."""
        if not self.load_cases:
            return []
        cases = []
        for lc in (
            self.load_cases.values() if isinstance(self.load_cases, dict) else self.load_cases
        ):
            if getattr(lc, "case_type", "").lower() in ("linstatic", "static"):
                cases.append(getattr(lc, "case_name", str(lc)))
        return cases

    # ── ETABS uniform-load-set editability ────────────────────────

    def reexpand_uniform_load_sets(self) -> list[AreaUniformLoad]:
        """Regenerate set-derived area loads from the current set definitions.

        Drops every :class:`AreaUniformLoad` whose ``source_set`` is set (those
        expanded from a ``UNIFLOADSET`` reference at parse time) and re-emits one
        gravity-direction load per ``(pattern, value)`` pair for each shell still
        assigned to a set.  Direct ``UNIFF`` pressures (``source_set is None``)
        are left untouched.

        Call this after editing :attr:`shell_uniform_load_sets` (or
        :attr:`shell_uniform_load_set_assignments`) so that
        :attr:`area_uniform_loads` — the analysis source of truth — matches the
        edited authoring structure.  The helper relies on the ``source_set``
        provenance set by the ETABS parser; a hand-built model must mark its
        set-derived loads accordingly.

        Returns:
            The freshly expanded loads (also stored back onto
            ``self.area_uniform_loads``).
        """
        retained = [ld for ld in self.area_uniform_loads if ld.source_set is None]
        expanded: list[AreaUniformLoad] = []
        assignments = self.shell_uniform_load_set_assignments or {}
        sets = self.shell_uniform_load_sets or {}
        for area_id, set_name in assignments.items():
            entry = sets.get(set_name)
            if entry is None:
                continue
            for pattern, value in entry.load_pattern.items():
                expanded.append(
                    AreaUniformLoad(
                        pattern=pattern,
                        area_id=area_id,
                        direction="Gravity",
                        value=value,
                        source_set=set_name,
                    )
                )
        self.area_uniform_loads = retained + expanded
        return expanded

    def summary_dict(self) -> dict[str, Any]:
        """Return a one‑row dict of model statistics."""
        xs = [n.x for n in self.nodes.values()]
        ys = [n.y for n in self.nodes.values()]
        zs = [n.z for n in self.nodes.values()]
        return {
            "Nodes": len(self.nodes),
            "Frames": len(self.frame_elements),
            "Areas": len(self.area_elements),
            "Materials": len(self.materials),
            "Sections": len(self.sections),
            "X span (m)": max(xs) - min(xs) if xs else 0,
            "Y span (m)": max(ys) - min(ys) if ys else 0,
            "Z span (m)": max(zs) - min(zs) if zs else 0,
            "Units": str(self.units),
        }
