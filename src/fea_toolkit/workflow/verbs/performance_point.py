"""The ``performance_point`` verb — CSM/ADRS post-processing of a capacity curve.

Consumes the capacity result a preceding
:mod:`~fea_toolkit.workflow.verbs.pushover` step stored on the context, plus a
:mod:`~fea_toolkit.workflow.verbs.modal` result, and computes the ADRS capacity
spectrum and performance point via
:func:`~fea_toolkit.analysis.pushover.run_performance_point_analysis`.  Pure
post-processing — no OpenSees solve, so importing this module does not load
OpenSees.
"""

from typing import Any

from ..steps import (
    PERFORMANCE_POINT,
    ParamSpec,
    Step,
    StepContext,
    StepResult,
    validate_params,
)
from .modal import resolve_modal_result

__all__ = ["PERFORMANCE_POINT_PARAMS", "run_performance_point"]

PERFORMANCE_POINT_PARAMS: dict[str, ParamSpec] = {
    "method": ParamSpec(
        default="csm",
        type=str,
        choices=("csm", "n2", "madrs", "coefficient"),
        help="Performance-point method — only 'csm' (ATC-40 capacity spectrum) is implemented.",
    ),
    "bilinearize_method": ParamSpec(
        default="composite",
        type=str,
        choices=("composite", "stiffness_change", "equal_energy", "rc", "de_luca_10pct"),
        help="CSM bilinearisation method.",
    ),
    "bilinearize_config": ParamSpec(
        default={},
        type=dict,
        help="Optional dict passed to the bilinearisation function.",
    ),
    "tg": ParamSpec(
        default=0.25,
        type=float,
        help="GB 50011 characteristic period (s), for the demand-spectrum fallback.",
    ),
    "alpha_max_rare": ParamSpec(
        default=0.50,
        type=float,
        help="Seismic influence coefficient (rare event), for the demand-spectrum fallback.",
    ),
    "zeta": ParamSpec(
        default=0.05,
        type=float,
        help="Damping ratio, for the demand-spectrum fallback.",
    ),
    "directions": ParamSpec(
        default="4dir",
        type=str,
        help="Push direction(s) — '4dir' or a single '+X'/'-X'/'+Y'/'-Y'.",
    ),
    "modal_case": ParamSpec(
        default="",
        type=str,
        help="Name of the modal step whose shapes/masses drive the ADRS conversion.",
        label="Modal result",
    ),
    "name": ParamSpec(
        default="Performance Point",
        type=str,
        help="Result label.",
    ),
}


def run_performance_point(context: StepContext, step: Step) -> list[StepResult]:
    """Compute CSM/ADRS performance points from a capacity result.

    Args:
        context: The run's working state.  ``results["pushover"]`` (the
            capacity result) and a modal result must already be present
            (``pushover`` then ``modal`` steps precede this).
        step: The step to run.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.PERFORMANCE_POINT` result whose
        payload is the merged capacity + CSM :class:`AnalysisResult` (the
        historical per-direction shape, so the plotting layer is unchanged).

    Raises:
        ValueError: If a parameter is not declared, ``method`` is not ``"csm"``,
            the capacity/modal result is missing, or the modal result lacks
            ``nodal_masses`` (the PyNite backend returns periods and shapes
            only).
    """
    from ...analysis.base import AnalysisResult
    from ...analysis.pushover import run_performance_point_analysis

    params: dict[str, Any] = validate_params(
        "performance_point", PERFORMANCE_POINT_PARAMS, step.params
    )
    if params["method"] != "csm":
        raise ValueError(
            f"performance_point method {params['method']!r} is not implemented; "
            "only 'csm' is available (n2 / madrs / coefficient are pending)"
        )

    capacity = context.results.get("pushover")
    if capacity is None:
        raise ValueError("performance_point needs a preceding pushover step (a capacity result)")

    modal_result = resolve_modal_result(context, params["modal_case"])
    data = getattr(modal_result, "data", modal_result)
    if not isinstance(data, dict):
        data = {"modal": data}
    modal = data.get("modal", {})
    if not isinstance(modal, dict) or not modal.get("nodal_masses"):
        raise ValueError(
            "performance_point needs a modal result with 'nodal_masses' (produced "
            "by the OpenSees modal backend); the PyNite backend returns periods "
            "and shapes only."
        )

    pp = run_performance_point_analysis(
        capacity,
        modal_result,
        tg=params["tg"],
        alpha_max_rare=params["alpha_max_rare"],
        zeta=params["zeta"],
        directions=params["directions"],
        name=params["name"],
        bilinearize_method=params["bilinearize_method"],
        bilinearize_config=params["bilinearize_config"] or None,
    )

    # Merge the CSM output onto the capacity result so the plotting layer
    # (plot_csm_4panel) sees the historical combined per-direction shape.
    merged: dict[str, Any] = {}
    for direction, cap in capacity.data.items():
        entry = dict(cap) if isinstance(cap, dict) else {"results": cap}
        entry.update(pp.data.get(direction, {}))
        merged[direction] = entry
    combined = AnalysisResult(
        name=params["name"],
        analysis_type="PerformancePoint",
        data=merged,
        metadata=pp.metadata,
    )

    context.results["performance_point"] = combined
    context.log(f"Performance point ({params['directions']}): complete")
    return [StepResult(kind=PERFORMANCE_POINT, label="Performance point", payload=combined)]
