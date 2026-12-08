"""The ``notional_loads`` verb — AISC 360-16 §C2.2b notional loads.

The Direct Analysis Method models frame out-of-plumbness as a **notional load**
applied laterally at each level: ``Nᵢ = 0.002·α·Yᵢ``, where ``α = 1.0`` (LRFD) /
``1.6`` (ASD) and ``Yᵢ`` is the gravity load at level ``i``.  This verb tallies
each storey's gravity (frame self-weight + downward joint loads, via
:func:`fea_toolkit.model.self_weight.storey_gravity_loads`), computes ``Nᵢ`` with
:func:`fea_toolkit.capacity.aisc360.notional_load` (the 0.002·α factor lives in
exactly one place), and emits it as lateral ``JointLoad``s distributed across
the nodes at each storey level in proportion to each node's gravity
contribution, in the requested direction.

The **base** (lowest) level is skipped — a notional load is applied at the
floor/roof levels, not at the restrained ground.  The base is always the
**whole model's** lowest node elevation, independent of the selection, so a
selection that omits the base still places loads at the selected floor/roof
rather than skipping that level as if it were the base.  One step emits one
direction's loads under its own pattern (``"Notional +X"``, …); a full DAM case
authors one step per lateral direction and runs them alongside the gravity +
second-order analysis.

The step is **scoped by ``selection``**: both the gravity tally and the lateral
load placement are restricted to the nodes/frames the selection names (a
selection of only node A leaves node B untouched); ``None`` uses the whole
model.  The ``pattern`` parameter names the **output** pattern.  The optional
``source_pattern`` parameter narrows the gravity tally to one source load
pattern (frame self-weight included only when that pattern carries
self-weight); leaving it empty keeps the tally unfactored and
pattern-merged.

Like the other authoring verbs, the model is **copied before it is edited** and
the heavy imports stay inside the function, so the manifest loads OpenSees-free.
"""

from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = ["NOTIONAL_LOADS_PARAMS", "run_notional_loads"]

NOTIONAL_LOADS_PARAMS: dict[str, ParamSpec] = {
    "alpha": ParamSpec(
        default=1.0,
        type=float,
        help="Load factor α: 1.0 (LRFD) or 1.6 (ASD).",
    ),
    "direction": ParamSpec(
        default="+X",
        type=str,
        help="Lateral direction to push: '+X', '-X', '+Y' or '-Y'.",
    ),
    "pattern": ParamSpec(
        default="",
        type=str,
        help=(
            "Name of the *output* load pattern the emitted notional loads are "
            "written under; empty → 'Notional {direction}'.  It is not a "
            "source-pattern filter — use ``source_pattern`` to narrow the "
            "gravity tally to one source pattern."
        ),
    ),
    "source_pattern": ParamSpec(
        default="",
        type=str,
        help=(
            "Optional *source* load pattern the gravity tally is restricted to; "
            "empty → tally every pattern merged.  Must name an existing load "
            "pattern (unknown names raise).  Frame self-weight is included only "
            "when this pattern carries self-weight (its self_weight_factor is "
            "non-zero)."
        ),
    ),
    "z_tolerance": ParamSpec(
        default=0.5,
        type=float,
        help="Storey-clustering band, in model length units.",
    ),
}


def run_notional_loads(context: StepContext, step: Step) -> list[StepResult]:
    """Emit AISC 360-16 §C2.2b notional loads at each storey level.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            edited copy.
        step: The step to run.  ``params`` are ``alpha``, ``direction``,
            ``pattern``, ``source_pattern`` and ``z_tolerance``.  ``selection``
            (when set) scopes both the gravity tally and the load placement to
            the nodes/frames it names; ``None`` uses the whole model.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result.

    Raises:
        ValueError: On an unknown *direction*, or a parameter not declared.
    """
    params: dict[str, Any] = validate_params("notional_loads", NOTIONAL_LOADS_PARAMS, step.params)
    alpha = params["alpha"]
    direction = str(params["direction"]).strip()
    pattern = params["pattern"] or f"Notional {direction}"
    source_pattern = params["source_pattern"] or None
    z_tolerance = params["z_tolerance"]

    sign = -1.0 if direction.startswith("-") else 1.0
    axis = direction.lstrip("+-").upper()
    if axis not in ("X", "Y"):
        raise ValueError(
            f"notional_loads: unknown direction {direction!r} (expected '+X', '-X', '+Y', '-Y')"
        )

    from ...capacity.aisc360 import notional_load
    from ...model.model_builder import ModelBuilder
    from ...model.self_weight import storey_gravity_loads
    from ...opensees.preprocessor import _copy_for_preprocessing

    b = ModelBuilder(model=_copy_for_preprocessing(context.model_data))
    if source_pattern is not None:
        from ...analysis.case_listing import list_patterns

        known = list_patterns(b.model)
        if source_pattern not in known:
            raise ValueError(
                f"notional_loads: unknown source_pattern {source_pattern!r}; "
                f"known load patterns: {known}"
            )
    # Register the notional-load pattern before adding its loads, so the emitted
    # joint loads reference a defined pattern.  Use zero self-weight for a newly
    # registered pattern; an existing pattern (same name) is left untouched.
    if pattern not in b.model.load_patterns:
        b.add_load_pattern(pattern, "Other", self_weight_factor=0.0)
    # Resolve the selection's scope — the frames and nodes it names (or the
    # whole model when the selection is None) — and use it consistently for the
    # gravity tally and the lateral-load placement, so a selection of only node
    # A does not affect node B.
    if step.selection is None:
        frame_ids = None
        node_ids = None
    else:
        frame_ids = set(step.selection.get_frame_ids(b.model))
        # A selected frame contributes its self-weight to its end nodes, so
        # those nodes are in scope for placement even when not named directly.
        node_ids = set()
        for eid in frame_ids:
            elem = b.model.frame_elements.get(eid)
            if elem is not None:
                node_ids.add(elem.node_i)
                node_ids.add(elem.node_j)
        # Independently selected nodes join the scope only when the selection
        # names nodes in their own right (``element_types`` includes ``Node``
        # etc.) — a section- or type-only selection must not drag every joint
        # into scope.
        if step.selection.selects_nodes_explicitly():
            node_ids.update(step.selection.get_node_ids(b.model))
    gravity = storey_gravity_loads(
        b.model, z_tolerance, frame_ids=frame_ids, node_ids=node_ids, pattern=source_pattern
    )

    # The model base is the lowest node elevation over the *whole* model — not
    # the lowest selected level — so a selection that excludes the base still
    # places notional loads at the selected floor/roof instead of skipping that
    # level as if it were the base.
    base_z = min((nd.z for nd in b.model.nodes.values()), default=0.0)

    applied = 0
    storeys = 0
    # Exclude only the base level: notional loads act at the floor/roof levels,
    # not at the restrained ground.
    for elev, yi, level_node_ids, node_gravity in gravity:
        if abs(elev - base_z) <= z_tolerance:
            continue
        ni = notional_load(alpha, yi)
        if ni <= 0.0 or not level_node_ids:
            continue
        storeys += 1
        # Distribute the notional load proportionally to each node's gravity
        # contribution, so a more heavily-loaded node carries more of it; equal
        # (or all-zero) contributions reduce to the even split.
        weights = [node_gravity.get(nid, 0.0) for nid in level_node_ids]
        total = sum(weights)
        for nid, w in zip(level_node_ids, weights):
            share = ni * (w / total) if total > 0.0 else ni / len(level_node_ids)
            b.add_joint_load(
                pattern,
                nid,
                fx=share * sign if axis == "X" else 0.0,
                fy=share * sign if axis == "Y" else 0.0,
            )
            applied += 1

    context.model_data = b.model
    context.log(
        f"notional_loads: {direction} (α={alpha}) on {storeys} storey(s) — "
        f"{applied} joint load(s) as {pattern!r}"
    )
    return [StepResult(kind=MODEL, label="Notional loads added", payload=b.model)]
