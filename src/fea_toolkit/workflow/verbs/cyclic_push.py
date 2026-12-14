"""The ``cyclic_push`` verb — static cyclic (reversing) displacement analysis.

Drives a :class:`~fea_toolkit.model.load_protocol.DisplacementProtocol` through
:func:`~fea_toolkit.analysis.pushover.run_cyclic_analysis` — the ``SP`` +
``Path`` prescribed-displacement runner, which avoids the ``DisplacementControl``
re-creation unload hazard.  This is the RC-joint benchmark's cyclic path (a
symmetric drift ladder, C1/EC8-style).

The heavy import lives inside the function, so importing this module — and the
verb manifest — does not load OpenSees.
"""

from typing import Any

from ..config_keys import BUILDER_CONFIG_KEYS
from ..steps import PUSHOVER, ParamSpec, Step, StepContext, StepResult, validate_params
from ._tcl import EXPORT_TCL_PARAMS, maybe_export_tcl

__all__ = ["CYCLIC_PUSH_PARAMS", "run_cyclic_push"]

CYCLIC_PUSH_PARAMS: dict[str, ParamSpec] = {
    "curve": ParamSpec(
        default=[],
        type=list,
        help="Cyclic displacement ladder as [[value, n_steps], ...] legs, e.g. [[0.01, 4], [-0.01, 8], [0.02, 8]].",
    ),
    "direction": ParamSpec(
        default="X",
        type=str,
        choices=("X", "Y", "Z"),
        help="Control DOF direction.",
    ),
    "control_node_id": ParamSpec(
        default="",
        type=str,
        help="SAP node id of the control node (the node whose DOF is prescribed).",
    ),
    "control_node_tag": ParamSpec(
        default=None,
        type=int,
        allow_none=True,
        help="OpenSees node tag of the control node (alternative to control_node_id).",
    ),
    "gravity_patterns": ParamSpec(
        default={},
        type=dict,
        help="Gravity load patterns → scale factor, applied before the cyclic protocol.",
    ),
    "material_type": ParamSpec(
        default="steel",
        type=str,
        choices=("steel", "rc"),
        help="Section material — steel, or reinforced concrete (forceBeamColumn fibres).",
    ),
    "record_element_forces": ParamSpec(
        default=False,
        type=bool,
        help="Retain per-step frame end forces (the hysteresis of member forces).",
    ),
    "name": ParamSpec(
        default="Cyclic",
        type=str,
        help="Result label.",
    ),
    "config": ParamSpec(
        default={},
        type=dict,
        help="OpenSees builder overrides, merged over the material-type defaults.",
        manifest=BUILDER_CONFIG_KEYS,
    ),
    **EXPORT_TCL_PARAMS,
}


def run_cyclic_push(context: StepContext, step: Step) -> list[StepResult]:
    """Run a static cyclic displacement analysis.

    Args:
        context: The run's working state.  ``model`` must already be prepared
            (a ``mesh`` step normally precedes this).
        step: The step to run.  ``params["curve"]`` is the displacement ladder.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.PUSHOVER` result whose payload is
        the cyclic :class:`~fea_toolkit.analysis.base.AnalysisResult`.

    Raises:
        ValueError: If a parameter is not declared, or the curve is empty.
        RuntimeError: If the out-of-process runner is requested (not supported).
    """
    from ...analysis.pushover import run_cyclic_analysis
    from ...model.load_protocol import CurveSegment, DisplacementProtocol
    from ...opensees.runtime import opensees_available

    params: dict[str, Any] = validate_params("cyclic_push", CYCLIC_PUSH_PARAMS, step.params)
    maybe_export_tcl(context, "cyclic_push", params)

    if not params["curve"]:
        raise ValueError("cyclic_push needs a non-empty 'curve' — e.g. [[0.01, 4], [-0.01, 8]]")

    curve = [CurveSegment(value=float(leg[0]), n_steps=int(leg[1])) for leg in params["curve"]]
    protocol = DisplacementProtocol(name=params["name"], curve=curve, analysis_kind="static")

    if not opensees_available():
        raise RuntimeError(
            "cyclic_push: the out-of-process OpenSees runner does not support "
            "cyclic analysis yet — run with openseespy installed."
        )

    result = run_cyclic_analysis(
        context.model,
        protocol,
        gravity_patterns=params["gravity_patterns"] or None,
        direction=params["direction"],
        control_node_id=params["control_node_id"] or None,
        control_node_tag=params["control_node_tag"],
        material_type=params["material_type"],
        name=params["name"],
        config=params["config"] or None,
        record_element_forces=params["record_element_forces"],
        log=context.pipeline_log,
    )
    context.results["cyclic_push"] = result
    context.log(f"Cyclic push ({params['direction']}): complete")
    return [StepResult(kind=PUSHOVER, label="Cyclic push", payload=result)]
