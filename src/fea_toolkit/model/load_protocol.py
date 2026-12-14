"""Load / excitation protocols — the unified ``P(t) = λ(t)·P_ref`` abstraction.

OpenSees's load model (see Michael Scott, *Load Patterns and Time Series*,
2021) expresses every applied action as the sum of time-varying scalars times
reference load vectors::

    P(t) = Σ λ_i(t) · P_ref,i

:class:`LoadProtocol` mirrors that: a subclass chooses how the **reference
vector** ``P_ref`` is built (nodal/member forces, a prescribed displacement at
a control node, or mass-proportional acceleration), while its ``curve`` is the
**time-varying scalar** ``λ(t)`` and ``analysis_kind`` is the governing-equation
axis (static vs transient), orthogonal to the protocol kind.

Three protocol kinds:

* ``force`` — ``P_ref`` from authored loads (``LoadPattern`` / ``LoadCase``).
  Static → monotonic pushover / quasi-static cyclic force; transient →
  dynamic force history (wind, machinery, impact).
* ``displacement`` — ``P_ref`` via an ``sp`` constraint at control node(s).
  Static → quasi-static cyclic (RC-joint benchmarks); transient → imposed
  displacement history with inertia.
* ``acceleration`` — ``P_ref = -m·ι`` (``UniformExcitation``).  Transient only
  (ground motion); static acceleration is meaningless (no inertia).

This module is OpenSees-free and imports nothing outside the standard library,
so it is safe inside Rhino 8 and importable by the GUI before a model is open.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CurveSegment:
    """One leg of a piecewise-linear loading curve ``λ(t)``.

    The scalar ``λ`` ramps linearly from the previous leg's terminal value to
    ``value`` over ``n_steps`` equal increments.  A monotonic pushover is one
    segment; a symmetric cyclic ladder (0 → +θ → −θ → +2θ → −2θ → …) is a
    sequence of segments alternating sign.

    Attributes:
        value: Terminal load-factor / displacement / acceleration of the leg.
        n_steps: Number of equal increments from the previous leg's terminal
            value to ``value`` (default 1).
    """

    value: float
    n_steps: int = 1


@dataclass
class LoadProtocol:
    """Base load / excitation protocol — ``P(t) = λ(t)·P_ref``.

    Subclasses choose how the reference vector ``P_ref`` is built; the
    ``curve`` is the scalar ``λ(t)`` and ``analysis_kind`` the governing-
    equation axis.  See the module docstring for the full taxonomy.

    Attributes:
        name: Protocol label (the name a verb / benchmark references).
        curve: Ordered :class:`CurveSegment` legs defining ``λ(t)``.
        analysis_kind: ``"static"`` or ``"transient"`` — the governing-equation
            axis, orthogonal to :attr:`kind`.
    """

    name: str
    curve: list[CurveSegment] = field(default_factory=list)
    analysis_kind: str = "static"  # "static" | "transient"

    @property
    def kind(self) -> str:
        """Protocol kind — ``"force"``, ``"displacement"`` or ``"acceleration"``."""
        raise NotImplementedError


@dataclass
class ForceProtocol(LoadProtocol):
    """Force-controlled protocol — ``P_ref`` from authored nodal/member loads.

    ``pattern_name`` names a ``LoadPattern`` (or ``load_case_name`` a static
    ``LoadCase``) whose loads form the reference vector; the curve's ``λ``
    scales it.  Under ``analysis_kind="transient"`` this is a dynamic force
    history (wind, machinery, impact) applied as a ``Plain`` pattern with a
    ``Path`` series — whose dense sample values are *force_history*.

    Attributes:
        pattern_name: ``LoadPattern`` name whose loads form ``P_ref``.
        load_case_name: Alternative — a static ``LoadCase`` whose pattern
            assignments form ``P_ref`` (supply one, not both).
        force_history: Dense ``λ(t)`` force samples (model units) for a
            transient force history — the ``Path`` series source.  Orthogonal to
            ``curve`` (the coarse piecewise-linear legs used for static
            pushover / quasi-static cyclic); empty for a static force protocol.
            Populated by :func:`load_force_history` (wind / machinery IO).
        dt: Uniform time step between consecutive ``force_history`` samples
            (``0.0`` when there is no transient history).
    """

    pattern_name: str = ""
    load_case_name: str = ""
    force_history: list[float] = field(default_factory=list)
    dt: float = 0.0

    @property
    def kind(self) -> str:
        return "force"


@dataclass
class DisplacementProtocol(LoadProtocol):
    """Displacement-controlled protocol — ``P_ref`` via an ``sp`` at a control node.

    ``control_node_id`` names the node whose DOF is prescribed; the curve's
    ``λ`` is the displacement history (static cyclic for RC-joint benchmarks,
    or an imposed-displacement transient history).

    Attributes:
        control_node_id: SAP node id of the control node.
        dof: Global DOF (1..6: X, Y, Z, RX, RY, RZ) that is prescribed.
    """

    control_node_id: str = ""
    dof: int = 1

    @property
    def kind(self) -> str:
        return "displacement"


@dataclass
class AccelerationProtocol(LoadProtocol):
    """Acceleration-controlled protocol — ``P_ref = -m·ι`` (``UniformExcitation``).

    Transient-only: the reference vector is mass-proportional and the curve's
    ``λ`` is the ground acceleration ``ü_g(t)`` (typically a ``Path`` series
    from a ground-motion file).

    Attributes:
        direction: Excitation axis (``"X"``, ``"Y"`` or ``"Z"``).
        gm_file: Ground-motion file path (the ``ü_g(t)`` series source).
    """

    direction: str = "X"
    gm_file: str = ""

    @property
    def kind(self) -> str:
        return "acceleration"


def expand_curve(curve: list[CurveSegment]) -> tuple[list[float], list[float]]:
    """Expand a piecewise-linear curve to the ``(times, values)`` Path series.

    ``times = [0, 1, 2, …, N]`` is the pseudo-time step index (one entry per
    equal increment), and ``values`` traces the ladder linearly from ``0.0``
    through each leg's terminal ``value``.  At every leg boundary ``values``
    equals that leg's ``value`` exactly — the prescribed-displacement
    **no-unload** property the ``SP`` + ``Path`` cyclic runner relies on (the
    control DOF moves monotonically toward each requested peak, never snapping
    back to an earlier integrator state).  A leg with ``n_steps <= 0`` is
    clamped to a single increment (a zero-step leg would otherwise advance
    ``current`` without producing a sample, desyncing the following leg).

    Args:
        curve: Ordered :class:`CurveSegment` legs defining ``λ(t)``.

    Returns:
        ``(times, values)`` of equal length ``1 + Σ max(n_steps, 1)``.
    """
    times: list[float] = [0.0]
    values: list[float] = [0.0]
    current = 0.0
    for seg in curve:
        n_steps = max(int(seg.n_steps), 1)
        for i in range(1, n_steps + 1):
            frac = i / n_steps
            times.append(float(len(times)))
            values.append(current + (float(seg.value) - current) * frac)
        current = float(seg.value)
    return times, values


# ── Canonical kind labels (for validation and registry manifests) ──

#: Canonical protocol kinds.
PROTOCOL_KINDS: tuple[str, ...] = ("force", "displacement", "acceleration")

#: Canonical analysis kinds (the governing-equation axis).
ANALYSIS_KINDS: tuple[str, ...] = ("static", "transient")


# ── Wind / machinery force-history IO (source, not engine) ─────────────────


def load_force_history(
    path: str,
    *,
    name: str = "Wind",
    dt: float = 0.0,
    scale: float = 1.0,
    force_column: int = 1,
) -> ForceProtocol:
    """Read a wind / machinery force-history file into a :class:`ForceProtocol`.

    The file is a plain-text time series — one sample per line, with the time
    and force separated by whitespace or commas (``time force``).  Blank lines,
    ``#`` comments and any non-numeric header line are skipped.  Each sample's
    *force_column*-th value (0-based, default 1 — the second column) becomes the
    protocol's ``force_history`` — a dense ``λ(t)`` in model units, optionally
    scaled by *scale* — and ``dt`` is the uniform sample interval.  Unless *dt*
    is supplied, the interval is inferred from the timestamp column and every
    adjacent interval must match it (a non-uniform history is rejected so the
    returned samples always align with their timestamps).

    This is **IO, not engine**: the returned protocol is a data object for the
    transient runner to turn into a ``Plain`` pattern + ``Path`` series, so the
    reader is OpenSees-free and safe inside Rhino 8.

    Args:
        path: Path to the force-history file.
        name: Protocol label (default ``"Wind"``).
        dt: Uniform time step override (``0.0`` → inferred from the time column).
        scale: Scale factor applied to every force sample.
        force_column: Index (0-based) of the force column.

    Returns:
        A transient ``ForceProtocol`` whose ``force_history`` holds the scaled
        force series and ``dt`` the sample interval.

    Raises:
        ValueError: When the file yields fewer than two samples, when the
            timestamp column is not uniformly spaced (and no ``dt`` override is
            supplied), or when no positive ``dt`` can be determined (e.g. a
            single-column file without a supplied *dt*).
    """
    from pathlib import Path

    times: list[float] = []
    forces: list[float] = []
    with open(Path(path), encoding="utf-8") as handle:
        for line in handle:
            body = line.split("#", 1)[0]
            tokens = body.replace(",", " ").split()
            if len(tokens) < 2:
                continue
            try:
                sample = [float(token) for token in tokens]
            except ValueError:
                continue  # header line / non-numeric cell
            times.append(sample[0])
            forces.append(sample[force_column] * scale)

    if len(forces) < 2:
        raise ValueError(f"load_force_history: '{path}' yielded no parseable (time, force) samples")
    if dt <= 0.0:
        # Infer dt from the timestamp column, but only accept a uniform history:
        # a non-uniform sample spacing would desynchronise ``force_history`` from
        # its timestamps.  Reject non-uniform timestamps (the caller may supply
        # ``dt=`` to override an otherwise-irregular history).
        dt = times[1] - times[0]
        if any(
            abs((times[i + 1] - times[i]) - dt) > 1e-9 * max(abs(dt), 1.0)
            for i in range(1, len(times) - 1)
        ):
            raise ValueError(
                f"load_force_history: '{path}' has non-uniform time steps; "
                "supply dt= explicitly or resample the history to a uniform grid"
            )
    if dt <= 0.0:
        raise ValueError(
            f"load_force_history: cannot infer a positive time step from '{path}'; "
            "supply dt= explicitly"
        )
    return ForceProtocol(name=name, analysis_kind="transient", force_history=forces, dt=dt)
