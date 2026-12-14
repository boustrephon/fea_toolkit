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
    ``Path`` series.

    Attributes:
        pattern_name: ``LoadPattern`` name whose loads form ``P_ref``.
        load_case_name: Alternative — a static ``LoadCase`` whose pattern
            assignments form ``P_ref`` (supply one, not both).
    """

    pattern_name: str = ""
    load_case_name: str = ""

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


# ── Canonical kind labels (for validation and registry manifests) ──

#: Canonical protocol kinds.
PROTOCOL_KINDS: tuple[str, ...] = ("force", "displacement", "acceleration")

#: Canonical analysis kinds (the governing-equation axis).
ANALYSIS_KINDS: tuple[str, ...] = ("static", "transient")
