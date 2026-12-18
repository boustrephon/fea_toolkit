"""The check verbs — pre-analysis checks, as ``table`` steps.

Three kinds of check live here, all demand-free (no solved results):

* **model checks** (``check_connectivity``, ``check_self_weight``,
  ``check_brace_buckling``) — wrap :mod:`fea_toolkit.model.checks`, which works
  on the parsed model alone;
* **capacity checks** (``member_shear_capacity``, ``wall_shear_check``,
  ``hinge_length``) — wrap :mod:`fea_toolkit.capacity`, the section/member
  capacity models, reporting *capacity* without comparing against a solved
  demand;
* **mesh quality** (``mesh_checks``) — wraps :mod:`fea_toolkit.mesh.checks` on
  the topology a ``mesh`` step produced.

**Why separate verbs rather than one `check` verb with a "which check" parameter.**
The checks take different arguments (a tolerance, a load-totals mapping, brace
ids and a K factor, a wall's membrane resultants, a concrete section).  One
verb with a `choices` selector would have to declare every check's parameters
and leave most of them inapplicable to most runs — a parameter surface that
*lies*.  Separate verbs keep each surface flat and true, and adding a check is
adding a verb.  The one exception is ``mesh_checks``, whose three metrics share
identical input and differ only in the metric — there a `metric` choice is
truthful.

Each verb keeps its heavy import inside the function, so importing the manifest
still does not load OpenSees.
"""

from typing import Any

from ..steps import (
    TABLE,
    ParamSpec,
    Step,
    StepContext,
    StepResult,
    Table,
    validate_params,
)

__all__ = [
    "BRACE_BUCKLING_PARAMS",
    "CONNECTIVITY_PARAMS",
    "HINGE_LENGTH_PARAMS",
    "MEMBER_DESIGN_CHECK_PARAMS",
    "MEMBER_SHEAR_CAPACITY_PARAMS",
    "MESH_CHECKS_PARAMS",
    "MESH_CONNECTIVITY_PARAMS",
    "SELF_WEIGHT_PARAMS",
    "WALL_SHEAR_CHECK_PARAMS",
    "run_check_brace_buckling",
    "run_check_connectivity",
    "run_check_mesh_connectivity",
    "run_check_self_weight",
    "run_hinge_length",
    "run_member_design_check",
    "run_member_shear_capacity",
    "run_mesh_checks",
    "run_wall_shear_check",
]

CONNECTIVITY_PARAMS: dict[str, ParamSpec] = {
    "tol": ParamSpec(
        default=1e-6,
        type=float,
        help="Coordinate tolerance for duplicate-node detection, in model length units.",
    ),
    "make_selections": ParamSpec(
        default=True,
        type=bool,
        label="Create selections",
        help=(
            "Create a named selection for each disconnected (floating) structure and "
            "each orphaned node, so they can be reviewed and fixed one at a time."
        ),
    ),
}

#: Name prefixes for the diagnostic selections this check publishes — one per
#: floating (disconnected) structure and one per orphaned node.  A re-run clears
#: only the selections this check previously generated (tracked by their
#: ``NamedSelection.source`` tag, see ``_CONNECTIVITY_SOURCE`` below), so the
#: store never accumulates stale diagnostics from an earlier, differently-shaped
#: model.
_FLOATING_SEL_PREFIX = "Floating component "
_ORPHAN_SEL_PREFIX = "Orphan node "

#: Name prefix for the null-DOF diagnostic selections the mesh check publishes —
#: one per node with a free degree of freedom (a shell's drilling rotation, a
#: missing support, …).
_NULL_DOF_SEL_PREFIX = "Null DOF node "

#: Source tags identifying which check owns a published diagnostic selection.
#: A re-run deletes only the selections carrying *its own* tag (tracked on
#: ``NamedSelection.source``, not by name prefix), so the connectivity and mesh
#: checks never delete each other's diagnostics, and a user-authored selection
#: that shares a generated name is never overwritten.
_CONNECTIVITY_SOURCE = "check_connectivity"
_MESH_CONNECTIVITY_SOURCE = "check_mesh_connectivity"

MESH_CONNECTIVITY_PARAMS: dict[str, ParamSpec] = {
    "make_selections": ParamSpec(
        default=True,
        type=bool,
        label="Create selections",
        help=(
            "Create a named selection for each null-DOF node (a free degree of "
            "freedom) and each floating (disconnected) structure, so they can be "
            "reviewed and fixed one at a time."
        ),
    ),
}

SELF_WEIGHT_PARAMS: dict[str, ParamSpec] = {
    "atol": ParamSpec(
        default=0.0,
        type=float,
        help="Absolute tolerance for the comparison; 0.0 lets the check use 1% of expected.",
    ),
    "verbose": ParamSpec(
        default=False,
        type=bool,
        help="Print the check's own summary to stdout as well as returning it.",
    ),
}

BRACE_BUCKLING_PARAMS: dict[str, ParamSpec] = {
    "brace_ids": ParamSpec(
        default=[],
        type=list,
        help="Element ids to check.  Empty uses the step's selection, or checks nothing.",
    ),
    "K": ParamSpec(
        default=1.0,
        type=float,
        help="Effective length factor (1.0 = pinned-pinned).",
    ),
    "print_results": ParamSpec(
        default=False,
        type=bool,
        help="Print the check's own table to stdout as well as returning it.",
    ),
}

MESH_CHECKS_PARAMS: dict[str, ParamSpec] = {
    "metric": ParamSpec(
        default="report",
        type=str,
        choices=("report", "aspect_ratios", "flatness", "skew"),
        help=(
            "Which metric to report — 'report' runs all three with their warning "
            "thresholds and a passed verdict; the others report one value per area."
        ),
    ),
    "aspect_warn": ParamSpec(
        default=4.0,
        type=float,
        help="Aspect-ratio warning threshold (default 4.0).",
    ),
    "flatness_warn": ParamSpec(
        default=0.02,
        type=float,
        help="Flatness-deviation warning threshold (default 0.02).",
    ),
    "skew_warn": ParamSpec(
        default=30.0,
        type=float,
        help="Skew warning threshold in degrees (default 30).",
    ),
}

#: ``hinge_length`` has no tunables — the plastic-hinge length formula is fixed
#: by the code (ASCE 41-17 §10.8).  The empty set still rejects an undeclared
#: parameter, so a recipe cannot reach an option the verb does not expose.
HINGE_LENGTH_PARAMS: dict[str, ParamSpec] = {}

MEMBER_SHEAR_CAPACITY_PARAMS: dict[str, ParamSpec] = {
    "aggregate_size_mm": ParamSpec(
        default=19.0,
        type=float,
        help="Coarse-aggregate size in mm (default 19), for the crack-spacing term.",
    ),
    "theta_deg": ParamSpec(
        default=35.0,
        type=float,
        help="Diagonal-compression field angle in degrees (default 35, CSA General Method).",
    ),
}

WALL_SHEAR_CHECK_PARAMS: dict[str, ParamSpec] = {
    "Nxy": ParamSpec(
        default=0.0,
        type=float,
        help="In-plane membrane shear resultant, force per unit width (model units).",
    ),
    "Ny": ParamSpec(
        default=0.0,
        type=float,
        help="Vertical membrane resultant, force per unit width (model units).",
    ),
}

MEMBER_DESIGN_CHECK_PARAMS: dict[str, ParamSpec] = {
    "case": ParamSpec(
        default="",
        type=str,
        help=(
            "Solved case (or combination) whose element forces provide the demands.  "
            "When set, the axial / major / minor demands are read from that case's "
            "solved element forces — enveloped across each member's sub-elements — "
            "and the explicit 'axial' / 'moment_major' / 'moment_minor' dicts are "
            "ignored.  Leave empty to use the explicit demand dicts instead."
        ),
    ),
    "member_groups": ParamSpec(
        default={},
        type=dict,
        help=(
            "Combine a string of (typically collinear) elements into one design "
            "member, keyed by a member label: {label: [element ids ...]}.  Each "
            "group is resolved to its roots and checked once — its forces enveloped "
            "over all the listed elements, its length their summed span, and its "
            "section assumed uniform (taken from the first element; stepped/tapered "
            "chains are out of scope).  Elements not in any group are checked "
            "individually."
        ),
    ),
    "axial": ParamSpec(
        default={},
        type=dict,
        help="Per-member compressive axial force, keyed by element id (compressive-positive).",
    ),
    "moment_major": ParamSpec(
        default={},
        type=dict,
        help="Per-member major-axis moment (local 3-3 axis), keyed by element id.",
    ),
    "moment_minor": ParamSpec(
        default={},
        type=dict,
        help="Per-member minor-axis moment (local 2-2 axis), keyed by element id.",
    ),
    "Lb": ParamSpec(
        default={},
        type=dict,
        help="Per-member unbraced length for lateral-torsional buckling, keyed by element id.",
    ),
    "k": ParamSpec(
        default=1.0,
        type=float,
        help="Effective length factor (1.0 — the Direct Analysis Method convention).",
    ),
    "phi_c": ParamSpec(
        default=0.90,
        type=float,
        help="Axial resistance factor (0.90 LRFD).",
    ),
    "phi_b": ParamSpec(
        default=0.90,
        type=float,
        help="Flexural resistance factor (0.90 LRFD).",
    ),
}


def _pairs(title: str, mapping: dict) -> Table:
    """A two-column ``check / value`` table from an ordered mapping.

    Args:
        title: The table's title.
        mapping: The rows, in order.

    Returns:
        The table, every value rendered as text.
    """
    return Table(
        title=title,
        columns=("check", "value"),
        rows=tuple((str(name), str(value)) for name, value in mapping.items()),
    )


def _num(value: Any) -> str:
    """Render a number as a short, noise-free string for a table cell.

    Floats use six significant digits (so ``0.05`` stays ``0.05`` and
    ``500000.0`` stays ``500000``); anything else is passed through :func:`str`.

    Args:
        value: The cell value.

    Returns:
        Its string form.
    """
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _publish_selections(context: StepContext, source: str, items: list[tuple[str, Any]]) -> int:
    """Replace the diagnostic selections owned by *source* with *items*.

    Deletes only the named selections this check previously generated (tracked
    by their ``NamedSelection.source`` tag), leaving the other check's
    diagnostics and any user-authored selection untouched.  A generated name
    that collides with a selection this check does not own is skipped rather
    than overwritten.

    Args:
        context: The run's working state; ``named_selections`` is written and
            the document marked dirty when anything is created.
        source: The owning check's source tag.
        items: ``[(name, NamedSelection)]`` pairs to publish.

    Returns:
        The number of selections created.
    """
    for name in list(context.named_selections):
        if getattr(context.named_selections[name], "source", None) == source:
            del context.named_selections[name]

    created = 0
    for name, selection in items:
        existing = context.named_selections.get(name)
        if existing is not None and getattr(existing, "source", None) != source:
            # A user-authored (or the other check's) selection already uses this
            # name — do not overwrite it.
            continue
        context.named_selections[name] = selection
        created += 1

    if created:
        context.document_dirty = True
    return created


def _publish_diagnostic_selections(context: StepContext, result: dict[str, Any]) -> int:
    """Publish one named selection per floating structure and orphaned node.

    The connectivity check names its findings so the user can review (and then
    fix) them one at a time: each disconnected (floating) component becomes a
    named selection carrying its frames and nodes, and each orphaned node a
    named selection carrying that node.  Selections this check published in an
    earlier run are cleared first (only its own, tracked by ``source``), so a
    re-run on a changed model refreshes rather than accumulates.

    Args:
        context: The run's working state; its ``named_selections`` store is
            written and the document marked dirty when anything is created.
        result: The :func:`fea_toolkit.model.checks.check_model_connectivity`
            report.

    Returns:
        The number of selections created.
    """
    from ...model.named_selection import NamedSelection

    items: list[tuple[str, Any]] = []
    for i, comp in enumerate(result.get("floating_components") or [], start=1):
        name = f"{_FLOATING_SEL_PREFIX}{i}"
        items.append(
            (
                name,
                NamedSelection(
                    name=name,
                    source=_CONNECTIVITY_SOURCE,
                    element_ids=[f"Frame:{fid}" for fid in comp.get("frames") or []],
                    node_ids=list(comp.get("nodes") or []),
                ),
            )
        )
    for orphan in result.get("orphan_nodes") or []:
        nid = orphan.get("node_id")
        if not nid:
            continue
        name = f"{_ORPHAN_SEL_PREFIX}{nid}"
        items.append((name, NamedSelection(name=name, source=_CONNECTIVITY_SOURCE, node_ids=[nid])))

    created = _publish_selections(context, _CONNECTIVITY_SOURCE, items)
    if created:
        context.log(f"connectivity: created {created} diagnostic selection(s)")
    return created


def run_check_connectivity(context: StepContext, step: Step) -> list[StepResult]:
    """Check the model for the faults that make a stiffness matrix singular.

    Wraps :func:`fea_toolkit.model.checks.check_model_connectivity`.  When
    ``make_selections`` is on (the default), each disconnected structure and
    orphaned node is also published as a named selection.

    Args:
        context: The run's working state.  ``model_data`` is the model checked —
            the copy an earlier step may have edited, not the caller's original.
        step: The step to run; ``params`` carries the tolerance and the
            ``make_selections`` switch.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result counting each fault
        the check looks for.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...model.checks import check_model_connectivity

    params: dict[str, Any] = validate_params("check_connectivity", CONNECTIVITY_PARAMS, step.params)
    result = check_model_connectivity(context.model_data, tol=params["tol"])

    if params["make_selections"]:
        _publish_diagnostic_selections(context, result)

    table = _pairs(
        "Connectivity",
        {
            "orphan nodes": len(result.get("orphan_nodes") or []),
            "shell-only base nodes": len(result.get("shell_only_base_nodes") or []),
            "duplicate coordinates": len(result.get("duplicate_coords") or []),
            "zero-area sections": len(result.get("zero_area_sections") or []),
            "components": len(result.get("components") or []),
            "floating components": len(result.get("floating_components") or []),
            "link-released DOFs (mechanisms)": len(result.get("link_release_mechanisms") or []),
            "summary": result.get("summary", ""),
        },
    )
    context.log(f"Connectivity: {table.rows[-1][1]}")
    return [StepResult(kind=TABLE, label="Connectivity", payload=table)]


def _publish_mesh_diagnostic_selections(context: StepContext, result: dict[str, Any]) -> int:
    """Publish one named selection per null-DOF node and floating structure.

    The mesh connectivity check's diagnostic selections: each node with a free
    degree of freedom (a shell's drilling rotation, a missing support) becomes a
    named selection carrying that node, and each floating (disconnected)
    structure a named selection carrying its frames and nodes.  Selections this
    check published in an earlier run are cleared first (only its own, tracked
    by ``source``), so a re-run on a changed mesh refreshes rather than
    accumulates.

    Args:
        context: The run's working state; its ``named_selections`` store is
            written and the document marked dirty when anything is created.
        result: The :func:`fea_toolkit.model.checks.check_mesh_connectivity`
            report.

    Returns:
        The number of selections created.
    """
    from ...model.named_selection import NamedSelection

    items: list[tuple[str, Any]] = []
    for entry in result.get("null_dof_nodes") or []:
        nid = entry.get("node_id")
        if not nid:
            continue
        name = f"{_NULL_DOF_SEL_PREFIX}{nid}"
        items.append(
            (name, NamedSelection(name=name, source=_MESH_CONNECTIVITY_SOURCE, node_ids=[nid]))
        )
    for i, comp in enumerate(result.get("floating_components") or [], start=1):
        name = f"{_FLOATING_SEL_PREFIX}{i}"
        items.append(
            (
                name,
                NamedSelection(
                    name=name,
                    source=_MESH_CONNECTIVITY_SOURCE,
                    element_ids=[f"Frame:{fid}" for fid in comp.get("frames") or []],
                    node_ids=list(comp.get("nodes") or []),
                ),
            )
        )

    created = _publish_selections(context, _MESH_CONNECTIVITY_SOURCE, items)
    if created:
        context.log(f"check_mesh_connectivity: created {created} diagnostic selection(s)")
    return created


def run_check_mesh_connectivity(context: StepContext, step: Step) -> list[StepResult]:
    """Check the meshed topology for the faults that make a stiffness matrix singular.

    Wraps :func:`fea_toolkit.model.checks.check_mesh_connectivity`, which reads
    the ``MeshModel`` a ``mesh`` step produced — the checks are about the
    *meshed* topology the solver actually analyses, so this verb needs a
    prepared model (unlike ``check_connectivity``, which reads the raw model).
    Its headline finding is the **null-DOF census**: every node with a free
    degree of freedom, which is the direct cause of a singular stiffness matrix.
    When ``make_selections`` is on (the default), each such node and each
    floating structure is also published as a named selection.

    Args:
        context: The run's working state.  ``model`` must hold the ``MeshModel``
            a previous ``mesh`` step produced; ``model_data`` is not consulted.
        step: The step to run; ``params`` carry the ``make_selections`` switch.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result counting each fault.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...model.checks import check_mesh_connectivity

    params: dict[str, Any] = validate_params(
        "check_mesh_connectivity", MESH_CONNECTIVITY_PARAMS, step.params
    )
    result = check_mesh_connectivity(context.model)

    if params["make_selections"]:
        _publish_mesh_diagnostic_selections(context, result)

    null_dofs = result.get("null_dof_nodes") or []
    null_detail = ", ".join(f"{m['node_id']} ({', '.join(m['dofs'])})" for m in null_dofs) or "none"
    table = _pairs(
        "Mesh connectivity",
        {
            "orphan nodes (removed)": len(result.get("orphan_nodes") or []),
            "components": len(result.get("components") or []),
            "floating components": len(result.get("floating_components") or []),
            "link-released DOFs": len(result.get("link_release_mechanisms") or []),
            "null-DOF nodes": len(null_dofs),
            "null-DOF nodes (details)": null_detail,
            "summary": result.get("summary", ""),
        },
    )
    context.log(f"Mesh connectivity: {result.get('summary', '')}")
    return [StepResult(kind=TABLE, label="Mesh connectivity", payload=table)]


def run_check_self_weight(context: StepContext, step: Step) -> list[StepResult]:
    """Compare the model's self-weight against the weight its geometry implies.

    Wraps :func:`fea_toolkit.model.checks.check_self_weight_consistency`.

    Args:
        context: The run's working state.  ``model_data`` supplies the geometry.
        step: The step to run; ``params`` carries the tolerance and verbosity.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result: the expected and
        applied totals, their discrepancy, the tolerance and the verdict.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...model.checks import check_self_weight_consistency

    params: dict[str, Any] = validate_params("check_self_weight", SELF_WEIGHT_PARAMS, step.params)
    result = check_self_weight_consistency(
        context.model_data,
        atol=params["atol"] or None,
        verbose=params["verbose"],
    )

    table = _pairs(
        "Self-weight",
        {
            "expected": result.get("expected"),
            "applied": result.get("applied"),
            "discrepancy": result.get("discrepancy"),
            "tolerance": result.get("tolerance"),
            "passed": result.get("passed"),
        },
    )
    context.log(f"Self-weight: passed={result.get('passed')}")
    return [StepResult(kind=TABLE, label="Self-weight", payload=table)]


def run_check_brace_buckling(context: StepContext, step: Step) -> list[StepResult]:
    """Check the named braces against Euler buckling.

    Wraps :func:`fea_toolkit.model.checks.check_brace_buckling`.

    Args:
        context: The run's working state.  ``model_data`` supplies the sections.
        step: The step to run.  ``selection`` narrows the braces when
            ``brace_ids`` is empty, so a check can be scoped like any other step;
            ``params`` carries the K factor and the printing flag.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per brace,
        holding whatever quantities the check reported for it.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...model.checks import check_brace_buckling

    params: dict[str, Any] = validate_params(
        "check_brace_buckling", BRACE_BUCKLING_PARAMS, step.params
    )
    brace_ids = set(params["brace_ids"])
    if not brace_ids and step.selection is not None:
        # The step's selection scopes the check exactly as it scopes any other
        # step, so a recipe does not have to name ids a second way.
        brace_ids = set(step.selection.get_frame_ids(context.model_data))

    result = check_brace_buckling(
        context.model_data,
        brace_ids=brace_ids,
        K=params["K"],
        print_results=params["print_results"],
    )
    first = next(iter(result.values())) if result else {}
    columns = ("element", *first.keys())
    rows = tuple(
        (str(elem_id), *(str(value) for value in values.values()))
        for elem_id, values in result.items()
    )
    table = Table(title="Brace buckling", columns=columns, rows=rows)
    context.log(f"Brace buckling: {len(rows)} brace(s) checked")
    return [StepResult(kind=TABLE, label="Brace buckling", payload=table)]


def run_mesh_checks(context: StepContext, step: Step) -> list[StepResult]:
    """Report the quality of the meshed areas — aspect ratio, flatness and skew.

    Wraps :mod:`fea_toolkit.mesh.checks`, which reads the ``MeshModel`` a
    ``mesh`` step produced — the checks are about the *meshed* topology, so this
    verb is the one check that needs a prepared model.

    Args:
        context: The run's working state.  ``model`` must hold the ``MeshModel``
            a previous ``mesh`` step produced; ``model_data`` is not consulted.
        step: The step to run; ``params`` carry the metric and its thresholds.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result: a summary verdict
        for ``metric=\"report\"``, or one value per area for a single metric.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...mesh.checks import aspect_ratios, flatness, report, skew

    params: dict[str, Any] = validate_params("mesh_checks", MESH_CHECKS_PARAMS, step.params)

    areas = context.model.area_elements
    nodes = context.model.nodes
    metric = params["metric"]
    if metric == "report":
        result = report(
            areas,
            nodes,
            aspect_warn=params["aspect_warn"],
            flatness_warn=params["flatness_warn"],
            skew_warn=params["skew_warn"],
        )
        rows = [
            ("elements", str(result["n_elements"])),
            ("passed", str(result["passed"])),
        ]
        rows += [("warning", warning) for warning in result["warnings"]]
        title = "Mesh quality"
        table = Table(title=title, columns=("check", "value"), rows=tuple(rows))
    else:
        fn = {"aspect_ratios": aspect_ratios, "flatness": flatness, "skew": skew}[metric]
        title = {"aspect_ratios": "Aspect ratios", "flatness": "Flatness", "skew": "Skew"}[metric]
        values = fn(areas, nodes)
        rows = tuple((aid, _num(value)) for aid, value in sorted(values.items()))
        table = Table(title=title, columns=("area", "value"), rows=rows)

    context.log(f"Mesh checks: {metric} over {len(areas)} area(s)")
    return [StepResult(kind=TABLE, label=title, payload=table)]


def run_hinge_length(context: StepContext, step: Step) -> list[StepResult]:
    """Plastic hinge length ``L_p`` (ASCE 41-17 §10.8) for the selected members.

    Wraps :func:`fea_toolkit.model.checks.compute_asce41_hinge_length`, which
    reads the member's section and material and returns ``L_p`` in model
    length units.

    Args:
        context: The run's working state.  ``model_data`` supplies the members,
            sections, materials and units (``None`` selection = every member).
        step: The step to run; ``selection`` picks the members.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per member.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    import math

    from ...model.checks import compute_asce41_hinge_length

    validate_params("hinge_length", HINGE_LENGTH_PARAMS, step.params)
    md = context.model_data
    if step.selection is None:
        frame_ids = set(md.frame_elements)
    else:
        frame_ids = set(step.selection.get_frame_ids(md))

    rows = []
    for eid in sorted(frame_ids):
        elem = md.frame_elements.get(eid)
        if elem is None:
            continue
        sec_name = md.frame_assignments.get(eid, "")
        ni = md.nodes.get(elem.node_i)
        nj = md.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if length < 1e-12:
            continue
        rows.append(
            (eid, sec_name, _num(length), _num(compute_asce41_hinge_length(md, sec_name, length)))
        )

    table = Table(
        title="Plastic hinge length",
        columns=("element", "section", "length", "Lp"),
        rows=tuple(rows),
    )
    context.log(f"Hinge length: {len(rows)} member(s) checked")
    return [StepResult(kind=TABLE, label="Hinge length", payload=table)]


def run_member_shear_capacity(context: StepContext, step: Step) -> list[StepResult]:
    """Nominal RC shear capacity (simplified MCFT) for the selected frame sections.

    Wraps :func:`fea_toolkit.capacity.shear_capacity.member_shear_capacity`, run
    with zero demand forces so the table reports *capacity* (``Vc``/``Vs``/``Vn``)
    rather than a demand/capacity ratio.  Sections without a concrete strength
    are skipped and logged, not failed.

    Args:
        context: The run's working state.  ``model_data`` supplies the sections,
            materials and units (``None`` selection = every frame section).
        step: The step to run; ``selection`` picks the members whose sections are
            checked; ``params`` carry the aggregate size and strut angle.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per section.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...capacity.shear_capacity import member_shear_capacity

    params: dict[str, Any] = validate_params(
        "member_shear_capacity", MEMBER_SHEAR_CAPACITY_PARAMS, step.params
    )
    md = context.model_data
    if step.selection is None:
        sec_names = sorted({name for name in md.frame_assignments.values() if name})
    else:
        sec_names = sorted(
            {
                md.frame_assignments[fid]
                for fid in step.selection.get_frame_ids(md)
                if fid in md.frame_assignments
            }
        )

    rows = []
    for sec_name in sec_names:
        section = md.sections.get(sec_name)
        if section is None:
            continue
        concrete = md.materials.get(section.material)
        if concrete is None or (concrete.Fc or 0) <= 0:
            context.log(
                f"member_shear_capacity: section {sec_name!r} has no concrete strength — skipped"
            )
            continue
        try:
            result = member_shear_capacity(
                section,
                concrete,
                units=md.units,
                aggregate_size_mm=params["aggregate_size_mm"],
                theta_deg=params["theta_deg"],
            )
        except ValueError as exc:
            context.log(f"member_shear_capacity: section {sec_name!r} skipped: {exc}")
            continue
        rows.append(
            (
                sec_name,
                _num(result.vc),
                _num(result.vs),
                _num(result.vn),
                _num(result.vn_upper),
                _num(result.d),
                _num(result.dv),
                _num(result.bw),
            )
        )

    table = Table(
        title="Member shear capacity",
        columns=("section", "Vc", "Vs", "Vn", "Vn_upper", "d", "dv", "bw"),
        rows=tuple(rows),
    )
    context.log(f"Member shear capacity: {len(rows)} section(s) checked")
    return [StepResult(kind=TABLE, label="Member shear capacity", payload=table)]


def _root_frame_ids(model) -> list[str]:
    """The design members — frame elements that are not a child of another.

    In a prepared :class:`~fea_toolkit.model.mesh_model.MeshModel` a frame that
    was split at its joints is ``inactive`` with ``child_ids``; its active leaf
    sub-elements carry a ``parent_id``.  The roots (``parent_id`` absent or
    dangling) are the *members* a design check operates on — one row each,
    enveloping the leaves' forces.
    """
    elements = model.frame_elements
    all_ids = set(elements)
    return sorted(
        eid
        for eid, elem in elements.items()
        if elem.parent_id is None or elem.parent_id not in all_ids
    )


def _case_demands(context: StepContext, case: str):
    """Read a solved case's element forces and reduce them to design demands.

    Assembles the in-memory archive from ``context.case_results`` (the same seam
    :mod:`fea_toolkit.workflow.verbs.chart` uses) and reduces the case's local
    end forces with :func:`~fea_toolkit.capacity.aisc360.member_demands_from_forces`.

    Args:
        context: The run's working state (``case_results`` + ``model``).
        case: A solved case or combination label.

    Returns:
        ``(axial, moment_major, moment_minor, interior_loaded_ids)`` — the
        three demand dicts keyed by element id plus the set of element ids
        whose governing moment may be interior: those carrying a span load or
        an interior point load, and those under compression with equal
        single-curvature (opposite-sign) end moments (whose interior P-δ moment
        the end-forces-only envelope understates) — or ``None`` when the case
        is absent, recorded no element forces, or recorded only **global**
        forces (no member-local values, so the local Pr/Mr demands cannot be
        computed).
    """
    from ...capacity.aisc360 import _end_component, member_demands_from_forces
    from ...io.npz_writer import results_arrays
    from ...io.results_repository import NpzResultsRepository

    # A restored archive's end-force convention is retained by ``open_results``
    # under ``context.results["forces_coordinate_system"]``.  ``results_arrays``
    # only ever writes "local" archives, so rebuilding a *global* case through it
    # would overwrite that convention and let the helper read a global ``fx`` as
    # a local axial force — reject such a case **before** conversion.  A genuinely
    # local solved case (no retained convention, or ``"local"``) proceeds.
    if context.results.get("forces_coordinate_system") == "global":
        return None

    arrays = results_arrays(
        context.model_data,
        static_results=context.case_results,
        mesh_model=context.model,
    )
    repo = NpzResultsRepository(arrays)
    forces = repo.element_forces(case)
    if not forces:
        return None
    axial, moment_major, moment_minor = member_demands_from_forces(forces)
    # Members whose governing moment may be interior — any span (distributed)
    # load, or a concentrated point load away from the member ends — are
    # rejected later because the end-forces-only envelope understates their
    # interior moment.  A point load at an end (a == 0 or a == 1) is already
    # captured by the end forces, so it does not trigger the rejection.
    interior_loaded_ids = set(repo.span_loads(case))
    for eid, loads in repo.point_loads(case).items():
        if any(0.0 < float(pl["a"]) < 1.0 for pl in loads):
            interior_loaded_ids.add(eid)
    # A second class of interior-governing members: an element under
    # compression with **equal single-curvature** (opposite-sign) end moments
    # and no transverse load bows under the axial force, so its interior
    # P-δ moment ``N·v`` exceeds the end moments — which the end-forces-only
    # envelope misses.  Such members are rejected too, rather than checked
    # against the understated end-moment demand (see dam_steel_frames.md §3 for
    # why a single PDelta element carries no member-bow P-δ).  We **skip**
    # rather than reconstruct that interior demand because a faithful estimate
    # needs the B1 amplification (``Cm``, ``Pe1``) *and* knowledge of whether
    # the case is second-order — neither of which this verb's ``case`` path
    # currently carries — so the honest answer is to refuse the check.
    for eid, entry in forces.items():
        if max(0.0, _end_component(entry, "fx", "i"), -_end_component(entry, "fx", "j")) <= 0.0:
            continue
        for comp in ("mz", "my"):
            mi = _end_component(entry, comp, "i")
            mj = _end_component(entry, comp, "j")
            if mi * mj < 0.0 and abs(abs(mi) - abs(mj)) <= 1e-6 * max(abs(mi), abs(mj)):
                interior_loaded_ids.add(eid)
                break
    return axial, moment_major, moment_minor, interior_loaded_ids


def run_member_design_check(context: StepContext, step: Step) -> list[StepResult]:
    """AISC 360-16 §H1 per-member interaction DCR (``K = 1``) for the selected frames.

    Wraps :func:`fea_toolkit.capacity.aisc360.member_design_check`, which pairs
    the §E3 column strength and the §F2 flexural strength (incl. lateral-
    torsional buckling when an ``Lb`` is supplied for an I-section) with the
    §H1.1 interaction.

    The demands come from one of two places:

    * **a solved case** (``params["case"]`` set) — the member forces are read
      from that case's solved element forces and enveloped across each design
      member's sub-elements (the ``leaves`` column lists them).  This is the
      end-to-end path: ``mesh`` → ``run_static`` → ``member_design_check``.
    * **explicit demand dicts** (``case`` empty) — the step's ``axial`` /
      ``moment_major`` / ``moment_minor`` dicts, for a hand-fed second-order
      (or B1/B2-amplified) demand.

    Several collinear roots may be combined into one design member with
    ``params["member_groups"]`` (``{label: [element ids]}``) — e.g. a column
    authored one frame per floor — so the member is checked once under its
    label, with demands enveloped across the chain and its §E3 length the
    summed span.

    Members whose section, material or ``Fy`` is missing are skipped rather than
    given fabricated capacities.  On the solved-case path, a member whose
    governing moment may be interior — one carrying a span (distributed) load,
    an interior point load, or (under compression) equal single-curvature end
    moments whose interior P-δ moment the envelope understates — is also
    skipped and logged, because the end-forces-only envelope understates that
    interior moment.  A ``member_groups`` entry that names such a skipped root
    is dropped wholesale — and **none** of its roots is checked individually,
    since a surviving sibling alone would fabricate a shortened member.

    Args:
        context: The run's working state.  ``model_data`` supplies the members,
            sections, materials and units; ``model`` (the prepared mesh) and
            ``case_results`` are read when ``params["case"]`` is set.
        step: The step to run.  ``selection`` picks the members; ``params`` carry
            the demand source (``case`` or the explicit dicts), the optional
            ``member_groups`` grouping, ``Lb`` and the resistance factors.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per
        design member with its sub-elements (``leaves``), the demands, available
        strengths and the §H1.1 DCR.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...capacity.aisc360 import member_design_check

    params: dict[str, Any] = validate_params(
        "member_design_check", MEMBER_DESIGN_CHECK_PARAMS, step.params
    )
    md = context.model_data
    case = params["case"] or ""
    member_groups = params["member_groups"] or None

    if case:
        # Drive the demands from a solved case.  The mesh the solve ran on
        # supplies the split hierarchy, so a design member is its root and the
        # case's leaf forces envelope onto it (member_design_check resolves
        # each id to its root parent).
        mesh = context.model
        if mesh is None or case not in context.case_results:
            context.log(f"Member design check: no solved case {case!r} — skipped")
            return []
        demands = _case_demands(context, case)
        if demands is None:
            context.log(f"Member design check: case {case!r} recorded no element forces — skipped")
            return []
        axial, moment_major, moment_minor, interior_loaded_ids = demands
        model = mesh
        if step.selection is None:
            frame_ids = _root_frame_ids(mesh)
        else:
            frame_ids = sorted(step.selection.get_frame_ids(mesh))
        # A member whose governing moment may be interior (a span load or an
        # interior point load) is understated by the end-forces-only envelope —
        # reject such members rather than check them against an understated
        # demand.
        from ...model.tree_utils import get_root_parent

        interior_roots = {get_root_parent(eid, mesh.frame_elements) for eid in interior_loaded_ids}
        interior_roots.discard(None)
        skipped = sorted(
            fid for fid in frame_ids if get_root_parent(fid, mesh.frame_elements) in interior_roots
        )
        if skipped:
            context.log(
                f"Member design check: skipping {len(skipped)} interior-governing member(s) "
                f"(interior moment understated by the end-forces envelope): "
                f"{', '.join(skipped)}"
            )
        frame_ids = [
            fid
            for fid in frame_ids
            if get_root_parent(fid, mesh.frame_elements) not in interior_roots
        ]
        # A root removed above must not be reintroduced through member_groups:
        # drop the whole group (its members are meant to be checked together),
        # never a shortened group or the original loaded chain.
        if params["member_groups"]:
            filtered_groups: dict = {}
            dropped = []
            dropped_roots: set = set()
            for label, ids in params["member_groups"].items():
                group_roots = {get_root_parent(eid, mesh.frame_elements) for eid in ids}
                if group_roots & interior_roots:
                    dropped.append(label)
                    dropped_roots |= group_roots
                else:
                    filtered_groups[label] = ids
            if dropped:
                context.log(
                    f"Member design check: dropping {len(dropped)} member group(s) that "
                    f"include an interior-governing root: {', '.join(dropped)}"
                )
            member_groups = filtered_groups or None
            # A root that belongs to a dropped group must not be checked on its
            # own either: the group was meant to be checked as one member, so a
            # surviving (non-interior-governing) root alone would fabricate a
            # shortened member.  Remove every dropped-group root from the
            # selection so only intact groups and unrelated members remain.
            frame_ids = [
                fid
                for fid in frame_ids
                if get_root_parent(fid, mesh.frame_elements) not in dropped_roots
            ]
        else:
            member_groups = None
    else:
        axial = params["axial"]
        moment_major = params["moment_major"] or None
        moment_minor = params["moment_minor"] or None
        model = md
        if step.selection is None:
            frame_ids = sorted(md.frame_elements)
        else:
            frame_ids = sorted(step.selection.get_frame_ids(md))

    results = member_design_check(
        model,
        frame_ids,
        axial_demand=axial,
        moment_major=moment_major,
        moment_minor=moment_minor,
        Lb=params["Lb"] or None,
        member_groups=member_groups,
        k=params["k"],
        phi_c=params["phi_c"],
        phi_b=params["phi_b"],
    )

    # Member composition is reviewable: each row names the sub-elements whose
    # forces were enveloped into the member's demands (a grouped member lists
    # the leaves of every element in its chain).
    rows = tuple(
        (
            r.elem_id,
            ", ".join(r.leaves),
            r.section,
            _num(r.Pr),
            _num(r.Pc),
            _num(r.Mrx),
            _num(r.Mcx),
            _num(r.Mry),
            _num(r.Mcy),
            _num(r.dcr),
            str(r.dcr <= 1.0),
        )
        for r in results
    )
    table = Table(
        title="Member design (AISC 360-16 §H1)",
        columns=(
            "element",
            "leaves",
            "section",
            "Pr",
            "Pc",
            "Mrx",
            "Mcx",
            "Mry",
            "Mcy",
            "DCR",
            "ok",
        ),
        rows=rows,
    )
    context.log(f"Member design check: {len(rows)} member(s) checked")
    return [StepResult(kind=TABLE, label="Member design", payload=table)]


def run_wall_shear_check(context: StepContext, step: Step) -> list[StepResult]:
    """In-plane shear / normal stress check (GB 50010) for the selected walls.

    Wraps :func:`fea_toolkit.capacity.gb50010.wall_shear_check`.  The demands are
    the step's ``Nxy`` / ``Ny`` membrane resultants — the check reports the
    stresses against the code limits rather than reading a solved case, so it
    stays a pre-analysis "what-if" check.  Areas without a shell section (or a
    concrete strength) are skipped and logged.

    Args:
        context: The run's working state.  ``model_data`` supplies the walls,
            their shell sections and materials (``None`` selection = every area).
        step: The step to run; ``selection`` picks the walls; ``params`` carry the
            ``Nxy`` / ``Ny`` resultants.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.TABLE` result — one row per wall.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    from ...capacity.gb50010 import wall_shear_check

    params: dict[str, Any] = validate_params(
        "wall_shear_check", WALL_SHEAR_CHECK_PARAMS, step.params
    )
    md = context.model_data
    if step.selection is None:
        area_ids = set(md.area_elements)
    else:
        area_ids = set(step.selection.get_area_ids(md))

    rows = []
    for aid in sorted(area_ids):
        sec_name = md.area_assignments.get(aid, "")
        section = md.sections.get(sec_name)
        thickness = getattr(section, "thickness", None) if section is not None else None
        if thickness is None or float(thickness) <= 0:
            context.log(f"wall_shear_check: area {aid!r} has no shell thickness — skipped")
            continue
        concrete = md.materials.get(section.material)
        if concrete is None or (concrete.Fc or 0) <= 0:
            context.log(
                f"wall_shear_check: area {aid!r} material has no concrete strength — skipped"
            )
            continue
        result = wall_shear_check(params["Nxy"], params["Ny"], float(thickness), concrete, md.units)
        rows.append(
            (
                aid,
                _num(result.tau),
                _num(result.tau_limit),
                _num(result.sigma),
                _num(result.sigma_limit),
                str(result.ok_shear),
                str(result.ok_normal),
            )
        )

    table = Table(
        title="Wall shear check",
        columns=("area", "tau", "tau_limit", "sigma", "sigma_limit", "ok_shear", "ok_normal"),
        rows=tuple(rows),
    )
    context.log(f"Wall shear check: {len(rows)} wall(s) checked")
    return [StepResult(kind=TABLE, label="Wall shear check", payload=table)]
