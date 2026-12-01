"""The ``new_model`` verb — start a new, empty model as the working document.

Wraps :func:`~fea_toolkit.model.model_builder.new_model`: an empty
``SAPModelData`` template with its ten required fields filled, a unit system and
a source program.  The built model *replaces* the working document, so following
``add_nodes`` / ``add_frames`` / ``mesh`` steps build on the empty model, not
whatever model the recipe started from.
"""

from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = ["NEW_MODEL_PARAMS", "run_new_model"]

NEW_MODEL_PARAMS: dict[str, ParamSpec] = {
    "units": ParamSpec(
        default={},
        type=dict,
        help="Model unit dict {'F': ..., 'L': ..., 'T': ...} (default SI: N, m, C).",
    ),
    "program": ParamSpec(default="SAP2000", type=str, help="Source program tag."),
}


def run_new_model(context: StepContext, step: Step) -> list[StepResult]:
    """Start a new empty model as the working document.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            empty model and the prepared topology / results / named selections
            are cleared (a document reset, mirroring ``build_model`` / ``open``).
        step: The step to run.  ``params`` carry ``units`` and ``program``.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result carrying the empty
        ``SAPModelData``.
    """
    from ...model.model_builder import new_model

    params: dict[str, Any] = validate_params("new_model", NEW_MODEL_PARAMS, step.params)
    model = new_model(units=params["units"] or None, program=params["program"])

    context.model_data = model
    context.model = None
    context.case_results.clear()
    context.results.clear()
    context.named_selections.clear()
    context.document_path = ""
    context.document_dirty = False
    context.log(f"new_model: empty {params['program']} model created")
    return [StepResult(kind=MODEL, label="New model", payload=model)]
