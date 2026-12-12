"""The ``set_*`` modelling verbs — Selection-scoped nonlinear modelling choices.

Four verbs share one shape (the ``docs/rc_joint_model.md`` "surface" section and
``docs/_pending_work.md`` P61/P62): each records a
:class:`~fea_toolkit.model.sap_data.ModellingOverride` on a *copy* of the working
model, scoped by the step's ``Selection``.  The Preprocessor resolves the records
at mesh time — the member choices (``set_element_formulation`` /
``set_material_model`` / ``set_hinge_model``) become selection groups feeding the
three-level ``frame_element_properties`` resolution, and ``set_joint_model``
scopes which RC joints get which tier (``rigid`` | ``shear_panel`` |
``lowes_altoontash``) — and the builder only emits.
This is the one spelling of a nonlinear modelling choice (``.clinerules`` §3.12
anti-pattern 17): the verbs are thin wrappers that *record intent*, never a
second implementation of the pipeline.

The Preprocessor import stays inside each function, so importing this module —
and therefore the verb manifest — does not load OpenSees.
"""

from typing import Any

from ...model.sap_data import (
    OVERRIDE_ELEMENT_FORMULATION,
    OVERRIDE_HINGE_MODEL,
    OVERRIDE_JOINT_MODEL,
    OVERRIDE_MATERIAL_MODEL,
    ModellingOverride,
)
from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = [
    "SET_ELEMENT_FORMULATION_PARAMS",
    "SET_HINGE_MODEL_PARAMS",
    "SET_JOINT_MODEL_PARAMS",
    "SET_MATERIAL_MODEL_PARAMS",
    "run_set_element_formulation",
    "run_set_hinge_model",
    "run_set_joint_model",
    "run_set_material_model",
]


def _record_override(
    context: StepContext,
    kind: str,
    params: dict[str, Any],
    selection: Any,
) -> list[StepResult]:
    """Append a :class:`ModellingOverride` to a copy of the working model.

    The parsed model is copied first (the Preprocessor's
    ``_copy_for_preprocessing``), so the caller's model is never mutated.  The
    edited model replaces ``context.model_data``, which the next ``mesh`` step
    reads and resolves.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        kind: The :class:`ModellingOverride.kind`.
        params: The verb's validated parameters.
        selection: The step's ``Selection`` (``None`` = whole model).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    from ...opensees.preprocessor import _copy_for_preprocessing

    model = _copy_for_preprocessing(context.model_data)
    model.modelling_overrides.append(
        ModellingOverride(
            kind=kind,
            params=params,
            selection=selection.to_string() if selection is not None else None,
        )
    )
    context.model_data = model
    return [StepResult(kind=MODEL, label=f"{kind} override recorded", payload=model)]


# ── set_element_formulation ────────────────────────────────────────────────

SET_ELEMENT_FORMULATION_PARAMS: dict[str, ParamSpec] = {
    "element_type": ParamSpec(
        default="",
        type=str,
        help=(
            "Frame element formulation for the selected members ('' = the "
            "role default), e.g. 'forceBeamColumn', 'dispBeamColumn'."
        ),
    ),
    "material_strategy": ParamSpec(
        default="",
        type=str,
        help="Section/material strategy ('' = default), e.g. 'fiber_rc', 'elastic'.",
    ),
    "integration": ParamSpec(
        default="",
        type=str,
        allow_none=True,
        help="Integration rule ('' = default): 'Lobatto', 'Legendre', 'HingeRadau', …",
    ),
    "num_int_pts": ParamSpec(
        default=0,
        type=int,
        help="Integration points along the member (0 = element default).",
    ),
}


def run_set_element_formulation(context: StepContext, step: Step) -> list[StepResult]:
    """Scope a frame element formulation to a Selection.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the members (``None`` =
            every frame).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("set_element_formulation", SET_ELEMENT_FORMULATION_PARAMS, step.params)
    return _record_override(context, OVERRIDE_ELEMENT_FORMULATION, params, step.selection)


# ── set_material_model ─────────────────────────────────────────────────────

SET_MATERIAL_MODEL_PARAMS: dict[str, ParamSpec] = {
    "material_strategy": ParamSpec(
        default="fiber_rc",
        type=str,
        choices=("elastic", "fiber_steel", "fiber_rc", "steel02"),
        help="Section/material strategy for the selected members.",
    ),
}


def run_set_material_model(context: StepContext, step: Step) -> list[StepResult]:
    """Scope a member material strategy to a Selection.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the members (``None`` =
            every frame).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("set_material_model", SET_MATERIAL_MODEL_PARAMS, step.params)
    return _record_override(context, OVERRIDE_MATERIAL_MODEL, params, step.selection)


# ── set_hinge_model ────────────────────────────────────────────────────────

SET_HINGE_MODEL_PARAMS: dict[str, ParamSpec] = {
    "hinge_params": ParamSpec(
        default={},
        type=dict,
        help=(
            "Per-member hinge parameters (model units), e.g. "
            "{'lpI': 0.15, 'lpJ': 0.15} — see docs/element_properties_config.md."
        ),
    ),
}


def run_set_hinge_model(context: StepContext, step: Step) -> list[StepResult]:
    """Scope lumped-hinge parameters to a Selection.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the members (``None`` =
            every frame).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("set_hinge_model", SET_HINGE_MODEL_PARAMS, step.params)
    return _record_override(context, OVERRIDE_HINGE_MODEL, params, step.selection)


# ── set_joint_model ────────────────────────────────────────────────────────

SET_JOINT_MODEL_PARAMS: dict[str, ParamSpec] = {
    "tier": ParamSpec(
        default="joint3d",
        type=str,
        choices=("rigid", "shear_panel", "joint3d", "lowes_altoontash"),
        help=(
            "Joint tier for the selected joints: 'rigid' (Level 1 — no joint "
            "element, rigid end zones), 'joint3d' (the bidirectional Joint3D "
            "element — three KLS-calibrated rotational springs; the default "
            "nonlinear tier), 'shear_panel' (Level 2 — two cores + one MCFT "
            "shear-panel rotational spring) or 'lowes_altoontash' (Level 3 — "
            "the native 13-spring beamColumnJoint, the detailed validator / "
            "assessment tier)."
        ),
    ),
    "bond": ParamSpec(
        default="strong",
        type=str,
        choices=("strong", "weak"),
        help="BarSlip bond-strength flag for the selected joints.",
    ),
    "bars": ParamSpec(
        default={},
        type=dict,
        help=(
            "Per-group bar override, e.g. {'column': {'nbars': 8, 'dbar': 0.02}, "
            "'beam_top': {...}, 'beam_bottom': {...}} — names the bars that "
            "actually pass through / anchor in the joint."
        ),
    ),
}


def run_set_joint_model(context: StepContext, step: Step) -> list[StepResult]:
    """Scope a joint tier to a Selection of joint nodes.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the joint nodes (``None`` =
            every RC beam-column joint).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("set_joint_model", SET_JOINT_MODEL_PARAMS, step.params)
    return _record_override(context, OVERRIDE_JOINT_MODEL, params, step.selection)
