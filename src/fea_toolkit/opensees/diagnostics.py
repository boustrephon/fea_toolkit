"""Failure diagnostics for the static solver.

Read-only assessment run after ``AnalysisBuilder.run_static_analysis`` fails (or
reports an ill-conditioned solve): explains *why* the analysis failed and
recommends *how* to fix it.

Each check is an independent ``(builder) -> list[Finding]`` function, so new
checks can be appended without reworking the orchestrator
(:func:`diagnose_static_failure`) — the two eigenvalue-based checks (A3/B1) are
the one exception: they share a single precomputed spectrum and take
``lam_min``/``lam_max`` instead of ``builder``.  The module imports ``ops`` at
module level — it is the *implementation*, not the workflow manifest, so a GUI
can still import a ``diagnose`` verb's parameter form without loading OpenSees
(the verb imports this module lazily inside its function).
"""

import contextlib
import logging
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

import openseespy.opensees as ops

from ..model.checks import check_mesh_connectivity, null_dof_nodes
from ..model.sap_data import ShellSection

if TYPE_CHECKING:
    from .analysis_builder import AnalysisBuilder

logger = logging.getLogger(__name__)

__all__ = ["AnalysisDiagnostic", "Finding", "diagnose_static_failure"]


# ═══════════════════════════════════════════════════════════════════
# Result containers
# ═══════════════════════════════════════════════════════════════════


@dataclass
class Finding:
    """A single diagnosed problem, with a code, severity and recommendation."""

    code: str  # e.g. "A1" .. "C3"
    severity: str  # "CRITICAL" | "WARNING" | "INFO"
    title: str  # short headline
    detail: str  # what was found, with the offending node/section ids
    recommendation: str  # what to change


@dataclass
class AnalysisDiagnostic:
    """The full read-only assessment produced by :func:`diagnose_static_failure`."""

    mode: str  # "failed" | "ill_conditioned"
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""

    def render(self) -> str:
        """Render the findings as a plain-text report."""
        if not self.findings:
            return f"{self.summary} (no issues found)"
        lines = [self.summary, ""]
        for f in self.findings:
            lines.append(f"{f.severity:8} {f.code}: {f.title}")
            lines.append(f"            {f.detail}")
            lines.append(f"            → {f.recommendation}")
            lines.append("")
        return "\n".join(lines).rstrip()

    def to_table_rows(self) -> list[dict[str, str]]:
        """Flatten the findings into rows a ``Table`` verb can render."""
        return [
            {
                "Code": f.code,
                "Severity": f.severity,
                "Issue": f.title,
                "Detail": f.detail,
                "Recommendation": f.recommendation,
            }
            for f in self.findings
        ]


# ═══════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════

_SEVERITY_RANK = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}

#: Full eigen is O(n³); above this many free DOFs the condition-number probe
#: (B1) only computes the smallest eigenvalue (mechanism check), not λ_max.
_EIGEN_MAX_DOF = 1200

#: Largest stiffness eigenvalue (ω², rad²/s²) accepted as a genuine mode in the
#: eigen probe — the same DBL_MAX-sentinel separator the modal runner uses
#: (``_runner_modal._MAX_EIGENVALUE``).  ``ops.eigen("-fullGenLapack", N)`` on a
#: model with fewer free DOFs than ``N`` pads the result with ``DBL_MAX ≈
#: 1.8e308`` sentinels that ``math.isfinite`` alone does not reject, so λ_max
#: (and the B1 condition-number estimate) would be corrupted by them.
_MAX_EIGENVALUE = 1.0e30


def _is_linear(builder: "AnalysisBuilder") -> Optional[bool]:
    """Call the builder's ``_model_is_linear()`` defensively."""
    fn = getattr(builder, "_model_is_linear", None)
    if fn is None:
        return None
    try:
        return bool(fn())
    except Exception:  # pragma: no cover — defensive
        return None


def _probe_eigenvalues(builder: "AnalysisBuilder") -> tuple[Optional[float], Optional[float]]:
    """Return ``(lambda_min, lambda_max)`` via a defensive eigenvalue probe.

    The full eigen is O(n³), so the probe only runs for small models (≤
    ``_EIGEN_MAX_DOF``); above that it returns ``(None, None)`` and the static
    A1/A2 checks still carry the mechanism detection.  Returns ``(None, None)``
    when the domain is not built or the probe raises.

    The stiffness checks (A3 mechanism, B1 condition number) want the
    *standard* eigenproblem ``Kφ = λφ`` — mass-independent.  OpenSees's
    ``eigen`` command only poses the generalised problem ``Kφ = λMφ``, so a
    massless domain (``M = 0``) yields "undetermined/infinite" eigenvalues
    (``fullGenLapack`` returns DBL_MAX sentinels) and ARPACK fails outright
    ("Starting vector is zero").  The probe therefore temporarily gives every
    free DOF a unit mass (``M = I``, reducing the generalised problem to the
    standard one) and restores the real masses afterwards — it never leaves a
    model's seismic mass mutated.  It uses ``fullGenLapack`` (a direct solver),
    which returns the true zero eigenvalue of a rigid-body mechanism rather
    than the spurious value the iterative ARPACK reports on a singular matrix.
    """
    mesh = builder.mesh_model
    n_dof = len(getattr(mesh, "nodes", None) or {}) * 6
    try:
        if not ops.getNodeTags():
            return None, None  # domain not built
        if n_dof > _EIGEN_MAX_DOF:
            return None, None  # full eigen is O(n³) — skip large models
        ops.constraints(builder.config.get("solver_constraints", "Transformation"))
        ops.numberer("RCM")
        ops.system(builder.config.get("solver_system", "BandGen"))
        # Temporarily pose M = I so the generalised solve returns the stiffness
        # eigenvalues; save and restore the real nodal masses (including any
        # rotational inertia) so the diagnostic is non-destructive.
        node_tags = list(ops.getNodeTags())
        saved_mass: dict[int, tuple[float, ...]] = {}
        for tag in node_tags:
            try:
                saved_mass[tag] = tuple(float(x) for x in ops.nodeMass(tag))
            except Exception:  # pragma: no cover — defensive
                saved_mass[tag] = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        try:
            for tag in node_tags:
                ops.mass(tag, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
            all_vals = ops.eigen("-fullGenLapack", n_dof)
        finally:
            for tag, mass in saved_mass.items():
                with contextlib.suppress(Exception):  # pragma: no cover — defensive
                    ops.mass(tag, *mass)
        finite = [v for v in all_vals if math.isfinite(v) and v < _MAX_EIGENVALUE]
        if not finite:
            return None, None
        # ``fullGenLapack`` returns the genuine eigenvalues ascending, followed
        # by trailing zeros for the over-requested modes (``n_dof`` exceeds the
        # free-DOF count).  The smallest genuine eigenvalue is therefore the
        # *first* element — ``min()`` would pick up a trailing zero and misreport
        # a healthy model as a mechanism — while ``max()`` is unaffected by them.
        return finite[0], max(finite)
    except Exception:  # pragma: no cover — defensive
        return None, None


# ═══════════════════════════════════════════════════════════════════
# A — topology / restraint (singularity, mechanism, disconnection)
# ═══════════════════════════════════════════════════════════════════


def _check_null_dof(builder: "AnalysisBuilder") -> list[Finding]:
    """A1 — nodes with a stiffness-free (null) degree of freedom."""
    nulls = null_dof_nodes(builder.mesh_model)
    if not nulls:
        return []
    preview = ", ".join(f"{m['node_id']} ({', '.join(m['dofs'])})" for m in nulls[:6])
    if len(nulls) > 6:
        preview += f", … (+{len(nulls) - 6} more)"
    return [
        Finding(
            code="A1",
            severity="CRITICAL",
            title=f"{len(nulls)} node(s) with a null (stiffness-free) degree of freedom",
            detail=(
                f"Node(s): {preview}. A null DOF leaves the stiffness matrix "
                "singular — the solve reports a zero pivot or a diverging residual."
            ),
            recommendation=(
                "Restrain the DOF, connect the node to a structural member, or set "
                "fix_shell_drilling=True for a shell-only drilling (R3) node."
            ),
        )
    ]


def _check_floating_components(builder: "AnalysisBuilder") -> list[Finding]:
    """A2 — structural components not connected to a support (rigid-body)."""
    report = check_mesh_connectivity(builder.mesh_model)
    floating = report.get("floating_components") or []
    if not floating:
        return []
    total = sum(c["n_nodes"] for c in floating)
    kinds = ", ".join(f"{c['kind']}×{c['n_nodes']}" for c in floating[:6])
    if len(floating) > 6:
        kinds += f", … (+{len(floating) - 6} more)"
    return [
        Finding(
            code="A2",
            severity="CRITICAL",
            title=f"{len(floating)} floating component(s) not connected to a support ({total} node(s))",
            detail=f"Component(s): {kinds}. An unsupported component is a rigid-body mechanism.",
            recommendation="Connect each component to the structure, or add a support.",
        )
    ]


def _check_mechanism(lam_min: Optional[float]) -> list[Finding]:
    """A3 — a rigid-body mode (near-zero or negative lowest eigenvalue)."""
    if lam_min is None or lam_min > 1e-8:
        return []
    return [
        Finding(
            code="A3",
            severity="CRITICAL",
            title="The model has a rigid-body mechanism",
            detail=f"Lowest eigenvalue λ_min = {lam_min:.3e} ≤ 0 — a free rigid-body mode.",
            recommendation="Restrain the free DOF, or remove the member-end release that leaves it free.",
        )
    ]


def _check_mpc_conflicts(builder: "AnalysisBuilder") -> list[Finding]:
    """A4 — rigid-link endpoints already tied by another MPC."""
    if builder.config.get("link_method", "mpc") != "mpc":
        return []
    fn = getattr(builder, "_link_mpc_conflict_nodes", None)
    if fn is None:
        return []
    try:
        conflict = fn()
    except Exception:  # pragma: no cover — defensive
        return []
    if not conflict:
        return []
    return [
        Finding(
            code="A4",
            severity="WARNING",
            title=f"{len(conflict)} rigid-link endpoint(s) already tied by another MPC",
            detail=f"Node(s): {', '.join(sorted(conflict)[:8])}. Overlapping MPCs silently degrade the domain.",
            recommendation="Resolve the overlapping constraint, or set link_method='element' for those links.",
        )
    ]


# ═══════════════════════════════════════════════════════════════════
# B — stiffness / ill-conditioning
# ═══════════════════════════════════════════════════════════════════


def _check_stiffness_contrast(lam_min: Optional[float], lam_max: Optional[float]) -> list[Finding]:
    """B1 — a wide stiffness gap (large condition number)."""
    if lam_min is None or lam_max is None or lam_min <= 0 or lam_max <= 0:
        return []
    kappa = lam_max / lam_min
    if kappa < 1e8:
        return []
    return [
        Finding(
            code="B1",
            severity="WARNING",
            title=f"Large stiffness contrast (condition number κ ≈ {kappa:.1e})",
            detail=(
                f"λ_min ≈ {lam_min:.3e} vs λ_max ≈ {lam_max:.3e}. A wide stiffness "
                "gap (e.g. a thin slab beside very stiff links) makes the solve "
                "ill-conditioned — Newton's residual check fails even though the "
                "displacements are correct."
            ),
            recommendation=(
                "Use solver_algorithm='Linear' (or 'auto'); model rigid links as "
                "MPCs (link_method='mpc'); verify the thin-shell bending thickness."
            ),
        )
    ]


def _check_thin_shell(builder: "AnalysisBuilder") -> list[Finding]:
    """B2 — shell sections with a distinct bending thickness or extreme modifier."""
    suspects: list[str] = []
    for name, sec in (getattr(builder.mesh_model, "sections", None) or {}).items():
        if not isinstance(sec, ShellSection):
            continue
        issues: list[str] = []
        bend = sec.bend_thick
        if (
            bend is not None
            and sec.thickness > 0
            and abs(bend - sec.thickness) / sec.thickness > 0.5
        ):
            issues.append(
                f"BendThick={bend} vs Thickness={sec.thickness} ({bend / sec.thickness:.1f}×)"
            )
        mods = sec.stiffness_modifiers or {}
        extreme = [
            k
            for k in ("M11Mod", "M22Mod", "M12Mod")
            if mods.get(k) is not None and (mods[k] < 0.5 or mods[k] > 2.0)
        ]
        if extreme:
            issues.append("bending modifier " + ", ".join(f"{k}={mods[k]}" for k in extreme))
        # Orthotropic modifiers (M11Mod ≠ M22Mod, F11Mod ≠ F22Mod) are honoured
        # through an orthotropic PlateFiber section, so they are no longer a gap —
        # only an *extreme* modifier (above) is flagged, to confirm the reduction.
        if issues:
            suspects.append(f"{name}: " + "; ".join(issues))
    if not suspects:
        return []
    detail = "; ".join(suspects[:6]) + ("; …" if len(suspects) > 6 else "")
    return [
        Finding(
            code="B2",
            severity="WARNING",
            title=f"{len(suspects)} shell section(s) with a distinct bending thickness or extreme modifier",
            detail=detail,
            recommendation=(
                "Confirm the shell's flexural (bending) thickness is intended — a "
                "thin membrane slab beside stiff links is a common ill-conditioning source."
            ),
        )
    ]


def _check_link_method(builder: "AnalysisBuilder") -> list[Finding]:
    """B3 — rigid links modelled as very stiff beams rather than MPCs."""
    method = builder.config.get("link_method", "mpc")
    if method == "mpc":
        return []
    return [
        Finding(
            code="B3",
            severity="INFO",
            title="Rigid links are modelled as very stiff beam elements (link_method='element')",
            detail="A very stiff elastic beam beside soft members creates a wide stiffness contrast.",
            recommendation="Prefer link_method='mpc' (default) — a rigidLink MPC adds no stiffness.",
        )
    ]


# ═══════════════════════════════════════════════════════════════════
# C — solver configuration
# ═══════════════════════════════════════════════════════════════════


def _check_solver_config(builder: "AnalysisBuilder") -> list[Finding]:
    """C1–C3 — solver-algorithm / solver-system configuration advice."""
    findings: list[Finding] = []
    algo = builder.config.get("solver_algorithm", "auto")
    is_linear = _is_linear(builder)

    if is_linear is True and algo == "Newton":
        findings.append(
            Finding(
                code="C1",
                severity="WARNING",
                title="Iterative Newton on a linear model (solver_algorithm='Newton')",
                detail=(
                    "Newton's convergence test (NormDispIncr) can fail on an "
                    "ill-conditioned linear model even when the solution is correct."
                ),
                recommendation=(
                    "Use solver_algorithm='Linear' (or 'auto', which auto-selects "
                    "Linear for linear models)."
                ),
            )
        )
    if algo == "Linear" and is_linear is False:
        findings.append(
            Finding(
                code="C2",
                severity="WARNING",
                title="solver_algorithm='Linear' on a nonlinear model",
                detail="A single direct solve linearises the response (fiber / P-Delta / nonlinear links are ignored).",
                recommendation="Use solver_algorithm='auto' or 'Newton' for the nonlinear response.",
            )
        )

    system = builder.config.get("solver_system", "BandGen")
    n_nodes = len(getattr(builder.mesh_model, "nodes", None) or {})
    if system == "BandGen" and n_nodes >= 600:
        findings.append(
            Finding(
                code="C3",
                severity="INFO",
                title=f"BandGen equation solver on a {n_nodes}-node model",
                detail="The banded solver is memory-heavy on large models.",
                recommendation=(
                    "Use solver_system='UmfPack' (or omit it — the builder "
                    "auto-selects UmfPack above 600 nodes)."
                ),
            )
        )
    return findings


# ═══════════════════════════════════════════════════════════════════
# Orchestrator
# ═══════════════════════════════════════════════════════════════════


def diagnose_static_failure(
    builder: "AnalysisBuilder",
    *,
    mode: str = "failed",
    last_error: Optional[BaseException] = None,
    probe: bool = True,
) -> AnalysisDiagnostic:
    """Assess why a static solve failed or is ill-conditioned.

    Read-only: it inspects the built domain and the mesh and never mutates them.
    ``mode="failed"`` runs the full check set (topology, stiffness, solver);
    ``mode="ill_conditioned"`` runs the stiffness and solver checks only (the
    model solved, so the singularity checks are skipped).  *last_error* is
    folded into the summary for context.  *probe* gates the eigenvalue-based
    checks (A3 mechanism, B1 stiffness contrast): when ``False`` the probe is
    skipped entirely, so the diagnostic never touches the live OpenSees domain
    (used when the caller has not successfully built a domain).

    Args:
        builder: The :class:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder`
            whose ``run_static_analysis`` failed or reported ill-conditioning.
        mode: ``"failed"`` or ``"ill_conditioned"``.
        last_error: The exception that aborted the solve, if any.
        probe: Run the eigenvalue probe for A3 / B1 (default ``True``).  Set
            ``False`` when no domain has been successfully built, so those
            checks are skipped rather than run against a partial domain.

    Returns:
        An :class:`AnalysisDiagnostic` of severity-ordered :class:`Finding` s.
    """
    findings: list[Finding] = []
    # Compute the eigenvalue spectrum once and share it between the two
    # eigenvalue-based checks (A3 mechanism, B1 condition number) — the probe is
    # a full O(n³) eigen solve, so running it twice was pure waste.
    lam_min: Optional[float] = None
    lam_max: Optional[float] = None
    if probe:
        lam_min, lam_max = _probe_eigenvalues(builder)
    if mode == "failed":
        findings.extend(_check_null_dof(builder))
        findings.extend(_check_floating_components(builder))
        if probe:
            findings.extend(_check_mechanism(lam_min))
        findings.extend(_check_mpc_conflicts(builder))
    if probe:
        findings.extend(_check_stiffness_contrast(lam_min, lam_max))
    findings.extend(_check_thin_shell(builder))
    findings.extend(_check_link_method(builder))
    findings.extend(_check_solver_config(builder))

    findings.sort(key=lambda f: _SEVERITY_RANK.get(f.severity, 3))

    n_crit = sum(1 for f in findings if f.severity == "CRITICAL")
    n_warn = sum(1 for f in findings if f.severity == "WARNING")
    n_info = sum(1 for f in findings if f.severity == "INFO")
    parts = []
    if n_crit:
        parts.append(f"{n_crit} critical")
    if n_warn:
        parts.append(f"{n_warn} warning")
    if n_info:
        parts.append(f"{n_info} info")
    body = ", ".join(parts) if parts else "no issues found"
    err_note = f"; last error: {last_error}" if last_error is not None else ""
    summary = f"Diagnostics ({mode}): {body}{err_note}"

    return AnalysisDiagnostic(mode=mode, findings=findings, summary=summary)
