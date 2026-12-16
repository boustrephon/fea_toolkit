"""The ``run_static`` verb — solve the model's static load cases.

Wraps :func:`~fea_toolkit.analysis.linear.run_case_set`, which builds the
OpenSees domain **once** for the whole case set and returns the results as
in-memory archive arrays — nothing is written to disk, so a case view needs no
file.

The per-case raw results are kept on
:attr:`~fea_toolkit.workflow.steps.StepContext.case_results`, which is what a
later :mod:`fea_toolkit.workflow.verbs.combine` step reads to form
combinations.  Splitting solve from reduce is what lets a recipe re-run the
reduction against a different combination set without re-solving.
"""

from typing import Any

from ..config_keys import BUILDER_CONFIG_KEYS
from ..steps import CASES, ParamSpec, Step, StepContext, StepResult, validate_params
from ._tcl import EXPORT_TCL_PARAMS, maybe_export_tcl

__all__ = ["RUN_STATIC_PARAMS", "run_static"]

RUN_STATIC_PARAMS: dict[str, ParamSpec] = {
    "cases": ParamSpec(
        default={},
        type=dict,
        help=(
            "Cases to solve as {case name: {pattern: factor}}, the shape "
            "analysis.list_static_cases() returns.  Empty solves every static "
            "case the model defines."
        ),
    ),
    "config": ParamSpec(
        default={},
        type=dict,
        help=(
            "OpenSees builder overrides — element type, releases, solver settings, "
            "…  Leave a key at its default to let the builder choose."
        ),
        manifest=BUILDER_CONFIG_KEYS,
    ),
    "backend": ParamSpec(
        default="auto",
        type=str,
        choices=("auto", "opensees", "pynite"),
        help=(
            "Solver engine: 'auto' prefers OpenSees and falls back to PyNite, "
            "'opensees' always uses OpenSees, 'pynite' always uses PyNiteFEA."
        ),
        label="Solver engine",
    ),
    **EXPORT_TCL_PARAMS,
}


def run_static(context: StepContext, step: Step) -> list[StepResult]:
    """Solve the requested static cases against the prepared topology.

    The ``backend`` parameter (``"auto"`` / ``"opensees"`` / ``"pynite"``)
    selects the solver: ``"auto"`` prefers OpenSees and falls back to PyNite via
    :func:`~fea_toolkit.pynite.runtime.resolve_backend`, ``"pynite"`` dispatches
    to :func:`~fea_toolkit.pynite.runner.run_static_pynite_cases`, and
    ``"opensees"`` runs :func:`~fea_toolkit.analysis.linear.run_case_set`.  In
    the "separate" build (no bundled ``openseespy``) the OpenSees solve is
    delegated to the interpreter resolved by
    :func:`~fea_toolkit.opensees.runtime.resolve_opensees_python` via
    :func:`~fea_toolkit.opensees.delegate.run_static_out_of_process`.

    Args:
        context: The run's working state.  Its ``model`` must already be
            prepared (a :mod:`fea_toolkit.workflow.verbs.mesh` step normally
            precedes this one); its ``case_results`` accumulates the raw results.
        step: The step to run.  ``params["cases"]`` selects the cases.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.CASES` result whose payload is the
        archive arrays — ``{name: ndarray}`` — ready for a viewer or an NPZ
        write.

    Note:
        After the solve, each solved case's summed reactions are compared
        against its applied loads; a case that does not balance (beyond a small
        numerical tolerance) is flagged through ``context.pipeline_log.warning``
        so a dropped load or omitted support reaction is visible up front rather
        than only as a non-zero Δ row in the load/reaction summary.

    Raises:
        ValueError: If a parameter is not declared by this verb.
        RuntimeError: If the out-of-process solve fails (its trailing subprocess
            output is included in the message).
    """
    from ...analysis.case_listing import list_static_cases

    params: dict[str, Any] = validate_params("run_static", RUN_STATIC_PARAMS, step.params)
    maybe_export_tcl(context, "run_static", params)

    cases = params["cases"] or list_static_cases(context.model_data, context.model)
    case_names = ", ".join(cases)

    raw: dict = {}
    from ...pynite.runtime import resolve_backend

    backend = resolve_backend(
        params.get("backend", "auto"),
        mesh_model=context.model,
        md=context.model_data,
        opensees_python=context.opensees_python,
    )
    context.log(f"Solver: {'PyNiteFEA' if backend == 'pynite' else 'OpenSees'}")
    if backend == "pynite":
        from ...pynite.runner import run_static_pynite_cases

        result = run_static_pynite_cases(
            context.model_data,
            context.model,
            cases,
            config=params["config"] or None,
            raw_out=raw,
            should_cancel=context.cancel,
            on_progress=context.progress,
            log=context.pipeline_log,
        )
    else:
        from ...opensees.runtime import opensees_available

        if opensees_available():
            from ...analysis.linear import run_case_set

            result = run_case_set(
                context.model_data,
                context.model,
                cases,
                config=params["config"] or None,
                raw_out=raw,
                should_cancel=context.cancel,
                on_progress=context.progress,
            )
        else:
            from ...opensees.delegate import run_static_out_of_process

            raw, result = run_static_out_of_process(context, cases, params["config"] or {})
    context.case_results.update(raw)
    # Per-case applied + summed summaries — what a later load_verification step
    # formats into the load/reaction table without a second solve.
    context.results["static_summaries"] = result["summaries"]

    # ── Equilibrium check ──────────────────────────────────────────
    # A solved case whose summed reactions don't balance its applied loads (the
    # load/reaction summary's Δ columns) is flagged up front — a dropped load, an
    # under-restrained model, or an omitted support reaction would otherwise only
    # be visible as a non-zero Δ row in the table.
    for summary in result["summaries"]:
        applied = summary.get("applied", {})
        summed = summary.get("summed", {})
        scale = max(abs(float(applied.get(c, 0.0) or 0.0)) for c in ("fx", "fy", "fz"))
        tolerance = max(1.0, 1e-3 * scale)
        residuals = []
        for comp in ("fx", "fy", "fz"):
            delta = float(applied.get(comp, 0.0) or 0.0) + float(summed.get(comp, 0.0) or 0.0)
            if abs(delta) > tolerance:
                residuals.append(f"{comp.upper()} Δ={delta:+.1f}")
        if residuals:
            msg = (
                f"Load/reaction imbalance for case '{summary['analysis']}': {', '.join(residuals)}"
            )
            if context.pipeline_log is not None:
                context.pipeline_log.warning("static", msg)
            else:
                context.log(msg)

    context.log(
        f"Static cases: {len(result['cases'])} solved ({case_names})"
        + (f", {len(result['failed'])} failed: {result['failed']}" if result["failed"] else "")
    )
    if result["cancelled"]:
        context.log("Static cases: run cancelled")
        # Propagate the in-step cancellation so run_recipe marks the run
        # cancelled even when run_static is the final step.
        context.cancelled = True
    return [StepResult(kind=CASES, label="Static cases", payload=result["arrays"])]
