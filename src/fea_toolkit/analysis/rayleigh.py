"""Rayleigh's quotient as a fundamental-period hand-check on a static solve.

The Rayleigh quotient turns a static solution — an applied load, the
displacement it produced, and the nodal mass — into an estimate of the
fundamental frequency, with **no eigenvalue solve**:

    ω² ≈ Σᵢ Fᵢ·δᵢ / Σᵢ mᵢ (δᵢ·δᵢ)

``Fᵢ`` is the applied nodal load that produced the displacement ``δᵢ`` (so
``F = K δ`` at equilibrium) and ``mᵢ`` the nodal mass.  The result is an
**upper bound on ω₁** — hence a lower bound on T₁ — and is *exact when the
static displacement is proportional to the first mode* (δ ∝ φ₁), equivalently
when the load is **F ∝ M φ₁** (mass times the mode, not F ∝ φ₁ in general).
The bound is for a **linear static response** under the stiffness matrix of the
target eigenproblem (``F = K δ`` with the same ``K`` the eigenproblem poses); an
incremental response is acceptable only when its tangent stiffness equals that
eigenproblem stiffness — the quotient does not bound the frequency of a
generally nonlinear equilibrium state.
That is why the load is chosen to *resemble* the first mode: wind, notional
loads, or a triangular story-force distribution (see ``docs/teaching.md`` §9.4).

The one hard requirement is **mass**: no mass, no period.  The mass is the
*lumped seismic mass* from the model's MASS SOURCE — see
:meth:`~fea_toolkit.opensees._runner_static.AnalysisBuilder.compute_seismic_masses`
— not the weight (divide weights by ``g`` first).  All three inputs share the
model's own consistent units (force, mass, length); the returned period is then
in seconds, with no hardcoded physical constant.  This module is pure — no
OpenSees, no Qt, no NumPy — so it is importable anywhere and unit-tested
without extras.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Optional

from ..i18n import translate
from ..model.sap_data import JointLoad

__all__ = [
    "RayleighResult",
    "joint_load_force_vector",
    "mass_proportional_load",
    "mass_proportional_rotation_load",
    "rayleigh_period",
]


@dataclass(frozen=True)
class RayleighResult:
    """The outcome of a Rayleigh period estimate.

    Attributes:
        omega: Angular frequency (rad/s) — an upper bound on ω₁.
        period: Fundamental period (s) — a lower bound on T₁.
        frequency: Cyclic frequency (Hz).
        generalized_stiffness: The numerator ``Σᵢ Fᵢ·δᵢ`` (+ ``Σᵢ Mᵢ·θᵢ`` when
            rotational mass is supplied) — the applied load's work.  Exposed
            because comparing it with :attr:`generalized_mass` is the "how good
            was the load-shape guess?" diagnostic.
        generalized_mass: The denominator ``Σᵢ mᵢ δᵢ·δᵢ`` (+ ``Σᵢ Iᵢ θᵢ·θᵢ``
            when rotational mass is supplied).
        generalized_rotational_stiffness: The rotational share of
            :attr:`generalized_stiffness` — ``Σᵢ Mᵢ·θᵢ`` (``0.0`` for a
            translational-only estimate).
        generalized_rotational_mass: The rotational share of
            :attr:`generalized_mass` — ``Σᵢ Iᵢ θᵢ·θᵢ`` (``0.0`` for a
            translational-only estimate).
    """

    omega: float
    period: float
    frequency: float
    generalized_stiffness: float
    generalized_mass: float
    generalized_rotational_stiffness: float = 0.0
    generalized_rotational_mass: float = 0.0


def _xyz(values: Sequence[float]) -> tuple[float, float, float]:
    """The first three components of *values*, zero-padded to length three."""
    vals = tuple(float(v) for v in values[:3])
    return vals + (0.0,) * (3 - len(vals))


def _rxyz(values: Sequence[float]) -> tuple[float, float, float]:
    """The 4th–6th components of *values*, zero-padded to length three.

    Reads ``(rx, ry, rz)`` from a six-component ``(dx, dy, dz, rx, ry, rz)``
    vector; a three-component vector yields ``(0.0, 0.0, 0.0)``.
    """
    vals = tuple(float(v) for v in values[3:6])
    return vals + (0.0,) * (3 - len(vals))


def _reject_moment_components(
    forces: Mapping[str, Sequence[float]],
    nodes: set[str],
) -> None:
    """Raise if any participating node's force carries a non-zero moment.

    The Rayleigh estimate is translational only — the lumped seismic mass has
    no rotational inertia — so a non-zero moment component in the applied load
    would contribute moment–rotation work this module cannot account for.  It
    is rejected rather than silently dropped.
    """
    for node in nodes:
        comps = forces.get(node)
        if comps is None:
            continue
        for comp in comps[3:]:
            if float(comp) != 0.0:
                raise ValueError(
                    translate(
                        "rayleigh_period: force on node {node!r} carries a moment "
                        "component — the lumped seismic mass has no rotational "
                        "inertia, so a translational period cannot include moment "
                        "work; supply translational (fx, fy, fz) forces only"
                    ).format(node=node)
                )


def rayleigh_period(
    masses: Mapping[str, float],
    displacements: Mapping[str, Sequence[float]],
    forces: Mapping[str, Sequence[float]],
    rotational_masses: Optional[Mapping[str, Sequence[float]]] = None,
) -> RayleighResult:
    """Estimate the fundamental period from a static solution by Rayleigh's quotient.

    ``ω² = Σᵢ Fᵢ·δᵢ / Σᵢ mᵢ (δᵢ·δᵢ)``.  The **numerator** (the applied load's
    work ``Σ F·δ``) is accumulated over the **full supplied displacement
    field** — every node in ``displacements``, with a node absent from
    ``forces`` treated as unloaded (zero force) — so a loaded node that carries
    no mass still contributes its ``F·δ`` work.  The **denominator** (the
    generalized mass ``Σ m δ·δ``) is accumulated over the **mass-filtered**
    set — the intersection of ``displacements`` with ``masses`` (widened, when
    ``rotational_masses`` is supplied, to also admit ``rotational_masses``) —
    so a node carrying only rotational inertia (no translational mass) still
    contributes its ``I·θ·θ`` / ``M·θ`` terms while a massless node adds
    nothing to the generalized mass.

    By default the estimate is **translational only** — the lumped seismic mass
    carries no rotational inertia, so a translational period ignores rotations
    and a non-zero *moment* component in a force vector is rejected outright
    (see the ``Raises`` section).  Pass ``rotational_masses`` (``{node_id:
    (Ix, Iy, Iz)}``, e.g. ``builder.node_rotational_masses``) to include the
    rotational DOFs, in which case the quotient becomes

    ``ω² = (Σ F·δ + Σ M·θ) / (Σ m δ·δ + Σ I θ·θ)``

    with ``M·θ = mx·rx + my·ry + mz·rz`` and ``I θ·θ = Ix·rx² + Iy·ry² +
    Iz·rz²``.  This lets the same hand-check estimate a *torsional* period.
    A torsional load has two parts, one per mass term: tangential forces on the
    translational masses about the rotation centre — the gyratory ``Σ m·δ²``
    term, equal to ``θ²·Σ m·r²`` for a rigid rotation through ``θ``, so the
    polar moment ``Σ m·r²`` is recovered only by dividing by ``θ²`` — and the
    moments :func:`mass_proportional_rotation_load` supplies from intrinsic
    rotary inertia (``M = I·ê_axis``); read the resulting displacements and
    call with ``rotational_masses``.

    Args:
        masses: ``{node_id: mass}`` — lumped seismic mass per node (model mass
            units), e.g. from ``builder.compute_seismic_masses()``.  May be
            empty (``{}``) when every participating node carries only
            rotational inertia supplied via ``rotational_masses``.
        displacements: ``{node_id: (dx, dy, dz)}`` from the static solve.
        forces: ``{node_id: (fx, fy, fz)}`` — the applied load that produced the
            displacements (e.g. the lateral pattern's joint loads, assembled
            with :func:`joint_load_force_vector`).  Must be the load that the
            displacement is the *response* to, in the same sign convention.  A
            node missing from the mapping is treated as unloaded (zero force),
            since :func:`joint_load_force_vector` omits unloaded nodes.  A
            non-zero moment component (a 4th–6th element) raises
            :class:`ValueError` unless ``rotational_masses`` is given;
            rotational components in ``displacements`` are ignored when
            ``rotational_masses`` is not given.
        rotational_masses: Optional ``{node_id: (Ix, Iy, Iz)}`` — the rotational
            mass moment of inertia per node (model mass·length² units), e.g.
            ``builder.node_rotational_masses``.  When provided, the rotational
            DOFs are included in both the numerator and denominator.  An empty
            mapping (``{}``) still enables the rotational path — moment
            components are then accepted — while ``None`` keeps the estimate
            translational and rejects non-zero moments.  A node carrying a
            moment force with no (or all-zero) inertia still contributes its
            moment–rotation work to the numerator, but adds nothing to the
            generalized mass.

    Returns:
        A :class:`RayleighResult`.

    Raises:
        ValueError: If no mass (neither translational nor rotational) is given,
            if the massed node set and ``displacements`` share no node, if the
            displacement field has no magnitude on any massed node, if the load
            does no work on the displacements (a load that is not the one that
            produced them, or whose sign is reversed), or if a displaced node's
            force carries a non-zero moment component and no
            ``rotational_masses`` was given.

    Examples:
        >>> builder.build_domain()
        >>> masses = builder.compute_seismic_masses()        # {node_id: mass}
        >>> # run a static case under a lateral pattern, read its nodal
        >>> # displacements {node_id: (dx, dy, dz)} and its joint loads
        >>> forces = joint_load_force_vector(md.joint_loads, pattern="WIND")
        >>> rayleigh_period(masses, displacements, forces).period
    """
    include_rotations = rotational_masses is not None
    if not masses and not include_rotations:
        raise ValueError(
            translate(
                "rayleigh_period: masses are required — run compute_seismic_masses() "
                "(the Rayleigh quotient needs nodal mass or rotational inertia, not "
                "just displacements)"
            )
        )

    if include_rotations:
        mass_nodes = (set(masses) | set(rotational_masses)) & set(displacements)
    else:
        mass_nodes = set(masses) & set(displacements)
    if not mass_nodes:
        raise ValueError(
            translate(
                "rayleigh_period: masses (and rotational masses) and displacements "
                "share no node ids — key both by the same node identifier"
            )
        )

    # The numerator is the applied load's work, so it is accumulated over the
    # full displacement field (a loaded node without mass still does F·δ work);
    # the denominator is the generalized mass, so it stays mass-filtered.
    work_nodes = set(displacements)

    if not include_rotations:
        _reject_moment_components(forces, work_nodes)

    stiffness_sum = 0.0
    rot_stiffness_sum = 0.0
    for node in work_nodes:
        dx, dy, dz = _xyz(displacements[node])
        fx, fy, fz = _xyz(forces.get(node, (0.0, 0.0, 0.0)))
        stiffness_sum += fx * dx + fy * dy + fz * dz
        if include_rotations:
            rx, ry, rz = _rxyz(displacements[node])
            mx, my, mz = _rxyz(forces.get(node, (0.0, 0.0, 0.0)))
            rot_stiffness_sum += mx * rx + my * ry + mz * rz

    mass_sum = 0.0
    rot_mass_sum = 0.0
    for node in mass_nodes:
        mass = masses.get(node, 0.0)
        dx, dy, dz = _xyz(displacements[node])
        mass_sum += mass * (dx * dx + dy * dy + dz * dz)
        if include_rotations:
            rx, ry, rz = _rxyz(displacements[node])
            ix, iy, iz = _xyz(rotational_masses.get(node, (0.0, 0.0, 0.0)))
            rot_mass_sum += ix * rx * rx + iy * ry * ry + iz * rz * rz

    total_stiffness = stiffness_sum + rot_stiffness_sum
    total_mass = mass_sum + rot_mass_sum

    if total_mass <= 0.0:
        raise ValueError(
            translate("rayleigh_period: the displacement field has no magnitude on any massed node")
        )
    if total_stiffness <= 0.0:
        raise ValueError(
            translate(
                "rayleigh_period: the load does no work on the displacements — the force "
                "vector is not the one that produced this displacement (or its sign is reversed)"
            )
        )

    omega_sq = total_stiffness / total_mass
    omega = math.sqrt(omega_sq)
    return RayleighResult(
        omega=omega,
        period=2.0 * math.pi / omega,
        frequency=omega / (2.0 * math.pi),
        generalized_stiffness=total_stiffness,
        generalized_mass=total_mass,
        generalized_rotational_stiffness=rot_stiffness_sum,
        generalized_rotational_mass=rot_mass_sum,
    )


def joint_load_force_vector(
    loads: Iterable[JointLoad],
    pattern: Optional[str] = None,
    scale: float = 1.0,
    include_moments: bool = False,
) -> dict[str, tuple[float, ...]]:
    """Assemble global nodal forces from joint loads.

    Sums each joint load's ``(fx, fy, fz)`` per node.  By default a joint load
    carrying a non-zero moment (``mx``/``my``/``mz``) is rejected with
    :class:`ValueError` rather than silently dropped — the lumped seismic mass
    carries no rotational inertia, so a translational Rayleigh estimate cannot
    account for the moment–rotation work.  Pass ``include_moments=True`` to
    return six-component ``(fx, fy, fz, mx, my, mz)`` vectors instead, for the
    rotational Rayleigh path (alongside :func:`rayleigh_period`'s
    ``rotational_masses``).  Loads are read as-authored in global coordinates —
    a non-``GLOBAL`` ``coord_sys`` is not rotated.

    Args:
        loads: The joint loads (e.g. ``SAPModelData.joint_loads``).
        pattern: Only loads in this pattern (``None`` → all).
        scale: Applied to every component (e.g. a load-case factor).
        include_moments: When ``True``, also sum ``(mx, my, mz)`` and return
            six-component vectors; moments are then no longer rejected.

    Returns:
        ``{node_id: (fx, fy, fz)}`` in model force units — or
        ``{node_id: (fx, fy, fz, mx, my, mz)}`` when ``include_moments``.

    Raises:
        ValueError: If a matching joint load carries a non-zero moment and
            ``include_moments`` is ``False``.
    """
    out: dict[str, list[float]] = {}
    for load in loads:
        if pattern is not None and load.pattern != pattern:
            continue
        if not include_moments and (load.mx != 0.0 or load.my != 0.0 or load.mz != 0.0):
            raise ValueError(
                translate(
                    "joint_load_force_vector: joint load on node {node_id!r} "
                    "carries a moment (mx/my/mz) — this helper assembles "
                    "translational forces only, and the lumped seismic mass has no "
                    "rotational inertia to form a rotational Rayleigh estimate; "
                    "pass include_moments=True to assemble the moments too"
                ).format(node_id=load.node_id)
            )
        acc = out.setdefault(load.node_id, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        acc[0] += load.fx * scale
        acc[1] += load.fy * scale
        acc[2] += load.fz * scale
        if include_moments:
            acc[3] += load.mx * scale
            acc[4] += load.my * scale
            acc[5] += load.mz * scale
    if include_moments:
        return {node: (acc[0], acc[1], acc[2], acc[3], acc[4], acc[5]) for node, acc in out.items()}
    return {node: (acc[0], acc[1], acc[2]) for node, acc in out.items()}


def mass_proportional_load(
    masses: Mapping[str, float],
    direction: str = "X",
) -> dict[str, tuple[float, float, float]]:
    """The mass-proportional load in *direction* — the first Ritz-vector pattern.

    ``Fᵢ = mᵢ · ê_direction`` (a uniform-acceleration field), keyed by the same
    node id as ``masses``.  This is the starting load of the load-dependent Ritz
    method (``f = M r`` with ``r`` the rigid-body influence vector): the first
    Ritz vector is simply the static solution under it, so feeding this to
    :func:`rayleigh_period` together with that solution's displacements gives the
    "first-Ritz" estimate of the fundamental frequency in *direction* — one
    static solve per direction, no eigenvalue solve.

    The magnitude (and sign) is arbitrary for a Rayleigh estimate: scaling every
    force scales every displacement identically, so the quotient
    ``Σ F·δ / Σ m δ²`` is unchanged.  A unit reference (``mᵢ · 1``, positive
    along ``+direction``) is therefore returned; scale by ``g`` only if you need
    physical load values (e.g. a literal self-weight in ``Z``).

    Args:
        masses: ``{node_id: mass}`` (e.g. ``builder.compute_seismic_masses()``).
        direction: ``"X"``, ``"Y"`` or ``"Z"`` (case-insensitive).

    Returns:
        ``{node_id: (fx, fy, fz)}`` — a load in *direction* proportional to the
        node's mass.

    Raises:
        ValueError: If *direction* is not one of X / Y / Z.
    """
    axis = {"X": 0, "Y": 1, "Z": 2}.get(direction.upper())
    if axis is None:
        raise ValueError(
            translate(
                "mass_proportional_load: unknown direction {direction!r} (expected X, Y or Z)"
            ).format(direction=direction)
        )
    out: dict[str, tuple[float, float, float]] = {}
    for node, mass in masses.items():
        components = [0.0, 0.0, 0.0]
        components[axis] = mass
        out[node] = (components[0], components[1], components[2])
    return out


def mass_proportional_rotation_load(
    rotational_masses: Mapping[str, Sequence[float]],
    axis: str = "RZ",
) -> dict[str, tuple[float, float, float, float, float, float]]:
    """The mass-proportional torque about *axis* — the moment half of a torsional load.

    ``Mᵢ = Iᵢ · ê_axis`` (a uniform angular-acceleration field), keyed by the
    same node id as ``rotational_masses``.  This is the rotational analogue of
    :func:`mass_proportional_load`, but it supplies only the *moment* part of a
    torsional load: the other part is tangential forces on the translational
    masses about the rotation centre (the gyratory ``Σ m·r²`` term), which this
    helper does **not** build.  Feeding this torque (together with the static
    solution's rotations) to :func:`rayleigh_period` with ``rotational_masses``
    still gives a valid Rayleigh upper bound on the **lowest** frequency — not
    on the torsion-dominated frequency.  A torque *can* couple translational and
    rotational response (the rotation it induces carries the tangential
    displacements of the off-axis masses), but it need not: a torque can also
    produce rotation without translation, and that uncoupled case is still
    bounded by the same quotient.  A torque-only estimate
    therefore **requires the torque to produce a nonzero rotational response**:
    with no rotational inertia (an absent or all-zero ``rotational_masses``) the
    torque induces no rotation, the load does no work, and the estimate is
    unavailable — in that case supply the *tangential* forces on the
    translational masses instead.  The full mass-proportional torsional load is
    the sum of both parts.

    Args:
        rotational_masses: ``{node_id: (Ix, Iy, Iz)}`` (e.g.
            ``builder.node_rotational_masses``).
        axis: ``"RX"``, ``"RY"`` or ``"RZ"`` (case-insensitive) — the axis the
            torque acts about.

    Returns:
        ``{node_id: (0, 0, 0, mx, my, mz)}`` — a pure torque proportional to the
        node's inertia about *axis* (six-component vectors).

    Raises:
        ValueError: If *axis* is not one of RX / RY / RZ.
    """
    axis_idx = {"RX": 0, "RY": 1, "RZ": 2}.get(axis.upper())
    if axis_idx is None:
        raise ValueError(
            translate(
                "mass_proportional_rotation_load: unknown axis {axis!r} (expected RX, RY or RZ)"
            ).format(axis=axis)
        )
    out: dict[str, tuple[float, float, float, float, float, float]] = {}
    for node, inertia in rotational_masses.items():
        ix, iy, iz = _xyz(inertia)
        components = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        components[3 + axis_idx] = (ix, iy, iz)[axis_idx]
        out[node] = (
            components[0],
            components[1],
            components[2],
            components[3],
            components[4],
            components[5],
        )
    return out
