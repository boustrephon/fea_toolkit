"""Editing verbs — add, assign and remove model objects on a copied model.

These are the *edit* half of model authoring: thin wrappers over
:class:`~fea_toolkit.model.model_builder.ModelBuilder` that mutate a copy of the
working ``SAPModelData`` before it is meshed.  Each verb follows the same
contract as the existing :mod:`~fea_toolkit.workflow.verbs.scale_sections`:

* the parsed model is **copied first** (the Preprocessor's
  ``_copy_for_preprocessing``), so the caller's model is never mutated;
* edits are **id-stable** — a duplicate id raises (the builder's guard), tags
  continue from the highest present tag, and nothing is renumbered — so a named
  selection stays valid across the edit;
* the edited model replaces ``context.model_data``, which the next step (usually
  :mod:`~fea_toolkit.workflow.verbs.mesh`) reads.

The Preprocessor import is inside each function, so importing this module — and
therefore the manifest — does not load OpenSees.
"""

from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = [
    "ADD_AREAS_PARAMS",
    "ADD_FRAMES_PARAMS",
    "ADD_LOADS_PARAMS",
    "ADD_NODES_PARAMS",
    "ASSIGN_SECTION_PARAMS",
    "REMOVE_FRAMES_PARAMS",
    "run_add_areas",
    "run_add_frames",
    "run_add_loads",
    "run_add_nodes",
    "run_assign_section",
    "run_remove_frames",
]

ADD_NODES_PARAMS: dict[str, ParamSpec] = {
    "node_rows": ParamSpec(
        default=[],
        type=list,
        help="Node rows to add: [{'id', 'x', 'y', 'z', 'is_special'?}, ...].",
    ),
}

ADD_FRAMES_PARAMS: dict[str, ParamSpec] = {
    "frames": ParamSpec(
        default=[],
        type=list,
        help="Frames to add: [{'id', 'node_i', 'node_j', 'section'?, 'angle'?}, ...].",
    ),
}

ADD_AREAS_PARAMS: dict[str, ParamSpec] = {
    "areas": ParamSpec(
        default=[],
        type=list,
        help="Areas to add: [{'id', 'nodes', 'thickness'?, 'section'?}, ...].",
    ),
}

ASSIGN_SECTION_PARAMS: dict[str, ParamSpec] = {
    "section_name": ParamSpec(
        default="",
        type=str,
        help="Section name to assign to the selected frames/areas (required).",
    ),
}

ADD_LOADS_PARAMS: dict[str, ParamSpec] = {
    "frame_loads": ParamSpec(
        default=[],
        type=list,
        help="Distributed loads: [{'pattern', 'frame', 'direction', 'val_a', 'val_b', ...}, ...].",
    ),
    "joint_loads": ParamSpec(
        default=[],
        type=list,
        help="Joint loads: [{'pattern', 'node', 'fx'?, ..., 'mz'?}, ...].",
    ),
}

REMOVE_FRAMES_PARAMS: dict[str, ParamSpec] = {}


def _require(row: dict, key: str, verb: str) -> Any:
    value = row.get(key)
    if value is None or value == "":
        raise ValueError(f"{verb}: row {row!r} is missing required key {key!r}")
    return value


def _row_id(row: Any, key: str, verb: str) -> str:
    return str(_require(row, key, verb))


def _copy_and_build(context: StepContext):
    """Return a ``ModelBuilder`` wrapping a copy-on-write clone of the model."""
    from ...model.model_builder import ModelBuilder
    from ...opensees.preprocessor import _copy_for_preprocessing

    return ModelBuilder(model=_copy_for_preprocessing(context.model_data))


def run_add_nodes(context: StepContext, step: Step) -> list[StepResult]:
    """Add nodes to the working model.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``params`` carry ``node_rows`` — a list of
            ``{'id', 'x', 'y', 'z', 'is_special'?}`` mappings.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("add_nodes", ADD_NODES_PARAMS, step.params)
    b = _copy_and_build(context)
    for row in params["node_rows"]:
        if not isinstance(row, dict):
            raise ValueError(f"add_nodes: each node must be a mapping, got {row!r}")
        b.add_node(
            _row_id(row, "id", "add_nodes"),
            float(_require(row, "x", "add_nodes")),
            float(_require(row, "y", "add_nodes")),
            float(_require(row, "z", "add_nodes")),
            is_special=bool(row.get("is_special", False)),
        )
    context.model_data = b.model
    context.log(f"add_nodes: {len(params['node_rows'])} node(s) added")
    return [StepResult(kind=MODEL, label="Nodes added", payload=b.model)]


def run_add_frames(context: StepContext, step: Step) -> list[StepResult]:
    """Add frame elements to the working model.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``params`` carry ``frames`` — a list of
            ``{'id', 'node_i', 'node_j', 'section'?, 'angle'?}`` mappings.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("add_frames", ADD_FRAMES_PARAMS, step.params)
    b = _copy_and_build(context)
    for row in params["frames"]:
        if not isinstance(row, dict):
            raise ValueError(f"add_frames: each frame must be a mapping, got {row!r}")
        b.add_frame(
            _row_id(row, "id", "add_frames"),
            _row_id(row, "node_i", "add_frames"),
            _row_id(row, "node_j", "add_frames"),
            section=row.get("section") or None,
            angle=float(row.get("angle", 0.0)),
        )
    context.model_data = b.model
    context.log(f"add_frames: {len(params['frames'])} frame(s) added")
    return [StepResult(kind=MODEL, label="Frames added", payload=b.model)]


def run_add_areas(context: StepContext, step: Step) -> list[StepResult]:
    """Add area elements to the working model.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``params`` carry ``areas`` — a list of
            ``{'id', 'nodes', 'thickness'?, 'section'?}`` mappings; ``nodes`` is
            a list of ids or a comma/space-separated string.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("add_areas", ADD_AREAS_PARAMS, step.params)
    b = _copy_and_build(context)
    for row in params["areas"]:
        if not isinstance(row, dict):
            raise ValueError(f"add_areas: each area must be a mapping, got {row!r}")
        nodes = row.get("nodes") or []
        if isinstance(nodes, str):
            nodes = [token for token in nodes.replace(",", " ").split() if token]
        b.add_area(
            _row_id(row, "id", "add_areas"),
            [str(n) for n in nodes],
            thickness=float(row.get("thickness", 0.0)),
            section=row.get("section") or None,
        )
    context.model_data = b.model
    context.log(f"add_areas: {len(params['areas'])} area(s) added")
    return [StepResult(kind=MODEL, label="Areas added", payload=b.model)]


def run_assign_section(context: StepContext, step: Step) -> list[StepResult]:
    """Assign a section to the selected frames and areas.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the elements (``None`` =
            every frame and area); ``params`` carry the ``section_name``.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.

    Raises:
        ValueError: If ``section_name`` is empty or not present in the model's
            ``sections``.
    """
    from ...opensees.preprocessor import _copy_for_preprocessing

    params = validate_params("assign_section", ASSIGN_SECTION_PARAMS, step.params)
    section = params["section_name"]
    if not section:
        raise ValueError("assign_section: 'section_name' is required")

    model = _copy_for_preprocessing(context.model_data)
    if section not in model.sections:
        raise ValueError(
            f"assign_section: unknown section {section!r}; it must already be "
            "registered in the model's sections"
        )
    if step.selection is None:
        frames = list(model.frame_elements)
        areas = list(model.area_elements)
    else:
        frames = step.selection.get_frame_ids(model)
        areas = step.selection.get_area_ids(model)
    for eid in frames:
        model.frame_assignments[eid] = section
    for aid in areas:
        model.area_assignments[aid] = section

    context.model_data = model
    context.log(f"assign_section: {section!r} on {len(frames)} frame(s), {len(areas)} area(s)")
    return [StepResult(kind=MODEL, label="Section assigned", payload=model)]


def run_add_loads(context: StepContext, step: Step) -> list[StepResult]:
    """Add distributed and joint loads to the working model.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``params`` carry ``frame_loads`` (list of
            ``{'pattern', 'frame', 'direction', 'val_a', 'val_b', ...}``) and
            ``joint_loads`` (list of ``{'pattern', 'node', 'fx'?, ..., 'mz'?}``).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    params = validate_params("add_loads", ADD_LOADS_PARAMS, step.params)
    b = _copy_and_build(context)
    for row in params["frame_loads"]:
        if not isinstance(row, dict):
            raise ValueError(f"add_loads: each frame load must be a mapping, got {row!r}")
        b.add_distributed_load(
            _row_id(row, "pattern", "add_loads"),
            _row_id(row, "frame", "add_loads"),
            _row_id(row, "direction", "add_loads"),
            load_type=str(row.get("load_type", "Force")),
            shape=str(row.get("shape", "Uniform")),
            val_a=float(row.get("val_a", 0.0)),
            val_b=float(row.get("val_b", 0.0)),
            rdist_a=float(row.get("rdist_a", 0.0)),
            rdist_b=float(row.get("rdist_b", 1.0)),
            dist_a=float(row.get("dist_a", 0.0)),
            dist_b=float(row.get("dist_b", 0.0)),
        )
    for row in params["joint_loads"]:
        if not isinstance(row, dict):
            raise ValueError(f"add_loads: each joint load must be a mapping, got {row!r}")
        b.add_joint_load(
            _row_id(row, "pattern", "add_loads"),
            _row_id(row, "node", "add_loads"),
            fx=float(row.get("fx", 0.0)),
            fy=float(row.get("fy", 0.0)),
            fz=float(row.get("fz", 0.0)),
            mx=float(row.get("mx", 0.0)),
            my=float(row.get("my", 0.0)),
            mz=float(row.get("mz", 0.0)),
        )
    context.model_data = b.model
    context.log(
        f"add_loads: {len(params['frame_loads'])} frame load(s), "
        f"{len(params['joint_loads'])} joint load(s)"
    )
    return [StepResult(kind=MODEL, label="Loads added", payload=b.model)]


def run_remove_frames(context: StepContext, step: Step) -> list[StepResult]:
    """Remove the selected frame elements (and their loads) from the model.

    This is the "generate-then-delete" counterpart to :func:`run_add_frames`.
    Removing is id-safe: only the selected ids are deleted and nothing is
    renumbered, but the removed ids are gone — a named selection that picked a
    removed id no longer resolves to an element (which is the caller's intent).

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``selection`` scopes the frames (``None`` =
            every frame).

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.
    """
    from ...opensees.preprocessor import _copy_for_preprocessing

    model = _copy_for_preprocessing(context.model_data)
    if step.selection is None:
        ids = list(model.frame_elements)
    else:
        ids = step.selection.get_frame_ids(model)
    removed = {eid for eid in ids if eid in model.frame_elements}
    for eid in removed:
        del model.frame_elements[eid]
        model.frame_assignments.pop(eid, None)
    # Drop any load that referenced a removed frame, so the archive and the
    # solver never see a load on an element that no longer exists.
    model.frame_dist_loads = [
        load for load in model.frame_dist_loads if load.frame_id not in removed
    ]
    model.frame_point_loads = [
        load for load in model.frame_point_loads if load.frame_id not in removed
    ]

    context.model_data = model
    context.log(f"remove_frames: {len(removed)} frame(s) removed")
    return [StepResult(kind=MODEL, label="Frames removed", payload=model)]
