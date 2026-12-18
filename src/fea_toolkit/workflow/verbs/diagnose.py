"""The ``diagnose`` verb — assess why a static solve would fail or be ill-conditioned.

Wraps :func:`fea_toolkit.opensees.diagnostics.diagnose_static_failure`, the
read-only failure diagnostic built in :mod:`fea_toolkit.opensees.diagnostics`.
This verb is the *proactive* spelling of the same assessment the
``run_static_analysis`` failure path already emits automatically: instead of
running after a failed solve, it runs on demand against the prepared topology
so a user can review (and fix) the faults before solving.

The heavy import stays inside the function, so importing the manifest still does
not load OpenSees.
"""

from typing import Any

from ..config_keys import BUILDER_CONFIG_KEYS
from ..steps import TABLE, ParamSpec, Step, StepContext, StepResult, Table, validate_params

__all__ = ["DIAGNOSE_PARAMS", "run_diagnose"]

DIAGNOSE_PARAMS: dict[str, ParamSpec] = {
    "mode": ParamSpec(
        default="failed",
        type=str,
        choices=("failed", "ill_conditioned"),
        help=(
            "'failed' runs the full check set (topology, stiffness, solver); "
            "'ill_conditioned' runs only the stiffness and solver checks (the "
            "model solves, but with a large load/reaction imbalance)."
        ),
    ),
    "config": ParamSpec(
        default={},
        type=dict,
        help=(
            "OpenSees builder overrides used to interpret the model (element type, "
            "solver algorithm, link method, …).  Leave empty for builder defaults."
        ),
        manifest=BUILDER_CONFIG_KEYS,
    ),
    "build_domain": ParamSpec(
        default=False,
        type=bool,
        label="Build domain",
        help=(
            "Build the OpenSees domain first so the eigenvalue-based checks "
            "(mechanism A3, stiffness contrast B1) run — in an isolated "
            "subprocess, so the build never wipes the caller's live domain.  "
            "Off (default) keeps the verb read-only over the mesh, and those "
            "checks are simply skipped."
        ),
    ),
}

#: The table column order for a finding (see AnalysisDiagnostic.to_table_rows).
_DIAGNOSE_COLUMNS = ("Code", "Severity", "Issue", "Detail", "Recommendation")


def run_diagnose(context: StepContext, step: Step) -> list[StepResult]:
    """Assess why a static solve would fail or be ill-conditioned.

    Wraps :func:`fea_toolkit.opensees.diagnostics.diagnose_static_failure`, which
    reads the ``MeshModel`` a ``mesh`` step produced.  This verb does not solve;
    it runs the read-only diagnostic checks and reports each finding as a table
    row (Code / Severity / Issue / Detail / Recommendation).

    Args:
        context: The run's working state.  ``model`` must hold the ``MeshModel``
            a previous ``mesh`` step produced; ``model_data`` is not consulted.
        step: The step to run; ``params`` carry the mode, the builder config and
            the ``build_domain`` switch.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per
        finding, or a single "no issues" row.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    params: dict[str, Any] = validate_params("diagnose", DIAGNOSE_PARAMS, step.params)
    mesh = context.model
    if mesh is None:
        context.log("Diagnose: no prepared topology — run a mesh step first")
        return []

    if params["build_domain"]:
        # Building the domain calls ``ops.wipe()``, which would destroy the
        # caller's live OpenSees state — so the build + eigen probe run in an
        # isolated subprocess (also the only path the "separate" build, without
        # openseespy, can take).
        from ...opensees.delegate import run_diagnose_out_of_process

        diag = run_diagnose_out_of_process(context, params["mode"], params["config"] or {})
    else:
        # Mesh/config-only checks read the mesh, not the OpenSees domain, so they
        # stay in-process (``probe=False`` skips the eigen checks).  When
        # OpenSeesPy is unavailable in-process (the "separate" build, or an
        # external ``context.opensees_python`` interpreter), a lightweight
        # wrapper supplies ``mesh_model`` / ``config`` so those checks still run
        # without importing ``AnalysisBuilder`` — and ``build_domain=False``
        # never constructs a domain either way.
        from types import SimpleNamespace

        from ...opensees.diagnostics import diagnose_static_failure

        try:
            from ...opensees.analysis_builder import AnalysisBuilder

            builder = AnalysisBuilder(mesh, dict(params["config"] or {}))
        except ImportError:
            builder = SimpleNamespace(mesh_model=mesh, config=dict(params["config"] or {}))
        diag = diagnose_static_failure(builder, mode=params["mode"], probe=False)

    if diag.findings:
        rows = tuple(tuple(row[c] for c in _DIAGNOSE_COLUMNS) for row in diag.to_table_rows())
    else:
        rows = (("—", "OK", "No issues found — the model should solve.", "", ""),)
    table = Table(title="Analysis diagnostics", columns=_DIAGNOSE_COLUMNS, rows=rows)

    context.log(f"Diagnose: {diag.summary}")
    return [StepResult(kind=TABLE, label="Analysis diagnostics", payload=table)]
