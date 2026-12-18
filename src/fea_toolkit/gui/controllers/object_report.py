"""Assemble tabular results reports for the object under the cursor, Qt-free.

The viewport context menu reports analysis results for the entity a right-click
hit.  This module is the data half: given the active results repository and the
picked entity's SAP label, it distils the case's arrays into a
:class:`~fea_toolkit.workflow.steps.Table` that the dialog renders verbatim — the
same split as :mod:`fea_toolkit.gui.views.property_inspector`, so it is
unit-tested without the ``[gui]`` extra.

The frame (member) end-force (with whole-member aggregation and a 2-D force
flag diagram), node six-displacement and area corner-force reports are
implemented.
"""

import math
from typing import Any, Optional

import numpy as np

from ..._unit_scaling import force_scale_factor, length_scale_factor
from ...i18n import translate
from ...model.geometry import sample_member_forces
from ...workflow.steps import Table

__all__ = [
    "area_report",
    "force_unit_label",
    "frame_diagram_figure",
    "frame_force_report",
    "frame_hysteresis_figure",
    "frame_member_elements",
    "frame_member_root",
    "frame_report_scopes",
    "has_pushover_displacements",
    "has_pushover_forces",
    "length_unit_label",
    "node_history_figure",
    "node_reaction_report",
    "node_report",
    "node_units_label",
    "pushover_case_segment",
]

#: End-force components in the schema's spelling, with their display labels.
#: The archive writes each one per end — ``{component}_i`` / ``{component}_j`` —
#: see :data:`~fea_toolkit.io.results_schema.STATIC_FORCE_ARRAYS`.
_FORCE_COMPONENTS = (
    ("fx", "Fx"),
    ("fy", "Fy"),
    ("fz", "Fz"),
    ("mx", "Mx"),
    ("my", "My"),
    ("mz", "Mz"),
)

#: Nodal displacement components, in 6-DOF order, with their display labels.
_NODE_DISPLACEMENT_COMPONENTS = (
    ("dx", "Dx"),
    ("dy", "Dy"),
    ("dz", "Dz"),
    ("rx", "Rx"),
    ("ry", "Ry"),
    ("rz", "Rz"),
)

# ── Zero cutoff (authored in SI, scaled to the model's units) ─────────────
# The flag diagram and the frame end-force table (the "Report end forces…"
# dialog) snap values below this cutoff to zero — a floating-point residual
# from the solver, not a structural response.  It is a *display* concern only:
# the cut is applied to the drawn curve / rendered cell, never to the recorded
# values the repository holds.  Each threshold is converted to the model's
# units via :func:`fea_toolkit._unit_scaling.force_scale_factor` /
# :func:`fea_toolkit._unit_scaling.length_scale_factor`, so a kN-m model and an
# N-mm model cut off the *same* physical magnitude.  Tune here, not at the
# call sites.
_ZERO_FORCE_SI = 1e-3  # N — 1 mN
_ZERO_MOMENT_SI = 1e-3  # N·m


def _units_dict(repository: Any) -> dict:
    """``{'F': ..., 'L': ...}`` from the archive's unit metadata.

    A missing unit reads as ``None``; the scaling functions fall back to SI
    (``N`` / ``m``) for an unknown entry.
    """
    return {
        "F": _metadata_text(repository, "force_unit"),
        "L": _metadata_text(repository, "length_unit"),
    }


def _force_cutoff(repository: Any) -> float:
    """The force cutoff in model units (:data:`_ZERO_FORCE_SI`, scaled)."""
    return _ZERO_FORCE_SI * force_scale_factor(_units_dict(repository))


def _moment_cutoff(repository: Any) -> float:
    """The moment cutoff in model units (force × length scale)."""
    units = _units_dict(repository)
    return _ZERO_MOMENT_SI * force_scale_factor(units) * length_scale_factor(units)


def _component_cutoff(repository: Any, key: str) -> float:
    """The zero cutoff for a force/moment component *key*, in model units.

    Moments (``mx``/``my``/``mz``) use the moment cutoff; the forces
    (``fx``/``fy``/``fz``) use the force cutoff.  Shared by the flag diagram
    and the frame end-force table.
    """
    return _moment_cutoff(repository) if key.lower().startswith("m") else _force_cutoff(repository)


def _metadata_text(repository: Any, name: str) -> str:
    """One file-level metadata scalar as text, or ``""`` when absent."""
    value = repository.metadata(name)
    if value is None:
        return ""
    array = np.asarray(value)
    if array.size == 0:
        return ""
    return str(array.ravel()[0]).strip()


def force_unit_label(repository: Any) -> str:
    """A combined force / moment unit label for *repository*, or ``""``.

    Forces and moments carry different units (force vs force·length), so the
    label qualifies each — ``"F: kN · M: kN·m"`` — for the frame and area
    reports, whose tables mix force and moment columns.

    Args:
        repository: The :class:`~fea_toolkit.io.results_repository.ResultsRepository`
            the report reads.

    Returns:
        A qualified ``"F: <force> · M: <force>·<length>"`` label, ``"F: <force>"``
        when only the force unit is recorded, or ``""`` when the archive records
        no force unit.
    """
    force = _metadata_text(repository, "force_unit")
    length = _metadata_text(repository, "length_unit")
    if not force:
        return ""
    moment = f"{force}·{length}" if length else ""
    if moment:
        return f"F: {force} · M: {moment}"
    return f"F: {force}"


def length_unit_label(repository: Any) -> str:
    """The archive's length-unit label (``"m"``), or ``""`` when unrecorded.

    Args:
        repository: The :class:`~fea_toolkit.io.results_repository.ResultsRepository`
            the report reads.

    Returns:
        The recorded length-unit label, or ``""``.
    """
    return _metadata_text(repository, "length_unit")


def node_units_label(repository: Any) -> str:
    """A combined translation / rotation unit label for *repository*.

    Translations are in the archive's length unit and rotations in radians, so
    the label qualifies each — ``"D: m · R: rad"`` — for the six-DOF node
    report.

    Args:
        repository: The :class:`~fea_toolkit.io.results_repository.ResultsRepository`
            the report reads.

    Returns:
        ``"D: <length> · R: rad"`` when the length unit is recorded, otherwise
        ``"R: rad"`` (rotations are always in radians).
    """
    length = _metadata_text(repository, "length_unit")
    if length:
        return f"D: {length} · R: rad"
    return "R: rad"


def _node_ids_of_frame(repository: Any, elem_id: str) -> tuple[str, str]:
    """The ``(i, j)`` SAP node ids of *elem_id*, resolved from the geometry.

    The archive's ``frame_node_i`` / ``frame_node_j`` are OpenSees node *tags*;
    these are mapped back to the SAP ids the geometry names its nodes with, so
    an end row can say which node it belongs to.
    """
    geometry = repository.display_geometry()
    frame_ids = [str(value) for value in geometry.get("frame_sap_id", [])]
    if elem_id not in frame_ids:
        return "", ""
    index = frame_ids.index(elem_id)

    node_tags = [int(value) for value in geometry.get("node_tag", [])]
    node_ids = [str(value) for value in geometry.get("node_sap_id", [])]
    id_of_tag = {
        str(tag): node_ids[i] if i < len(node_ids) else str(tag) for i, tag in enumerate(node_tags)
    }

    def _node_id(key: str) -> str:
        values = geometry.get(key)
        if values is None or index >= len(values):
            return ""
        return id_of_tag.get(str(int(values[index])), "")

    return _node_id("frame_node_i"), _node_id("frame_node_j")


def _corner_node_ids_of_shell(repository: Any, area_id: str) -> list:
    """The four corner SAP node ids of *area_id*, resolved from the geometry.

    The geometry's ``shell_node_1..4`` are OpenSees node *tags*; these are
    mapped back to SAP ids so a corner row can say which node it belongs to.  A
    missing (or repeated) corner yields ``""``, keeping the list four entries
    long to match the 24-entry force vector.
    """
    geometry = repository.display_geometry()
    shell_ids = [str(value) for value in geometry.get("shell_sap_id", [])]
    if area_id not in shell_ids:
        return ["", "", "", ""]
    index = shell_ids.index(area_id)

    node_tags = [int(value) for value in geometry.get("node_tag", [])]
    node_ids = [str(value) for value in geometry.get("node_sap_id", [])]
    id_of_tag = {
        str(tag): node_ids[i] if i < len(node_ids) else str(tag) for i, tag in enumerate(node_tags)
    }

    corners = []
    for column in (1, 2, 3, 4):
        values = geometry.get(f"shell_node_{column}")
        if values is None or index >= len(values):
            corners.append("")
            continue
        corners.append(id_of_tag.get(str(int(values[index])), ""))
    return corners


def _format(value: Any, cutoff: float = 0.0) -> str:
    """A numeric value as fixed-significance text, ``"—"`` when absent.

    A value whose magnitude is below *cutoff* is reported as ``"0"`` — a
    solver residual is not a structural response.  The default (``0.0``) means
    "no cutoff", so reports that must show recorded values verbatim leave it
    unset.
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "\u2014"
    if cutoff and abs(number) < cutoff:
        number = 0.0
    return f"{number:.4g}"


def frame_member_root(repository: Any, elem_id: str) -> str:
    """The SAP id of the whole member *elem_id* belongs to, or *elem_id*.

    A split child names its original parent in ``frame_parent_sap_id`` and its
    ultimate split root in ``frame_root_sap_id`` (the latter may be absent from
    an older archive).  An unsplit element — or one the archive does not cover —
    is its own member.
    """
    geometry = repository.display_geometry()
    frame_ids = [str(value) for value in geometry.get("frame_sap_id", [])]
    if elem_id not in frame_ids:
        return elem_id
    index = frame_ids.index(elem_id)
    roots = [str(value) for value in geometry.get("frame_root_sap_id", [])]
    parents = [str(value) for value in geometry.get("frame_parent_sap_id", [])]
    root = (roots[index] if index < len(roots) else "") or (
        parents[index] if index < len(parents) else ""
    )
    return root or elem_id


def frame_member_elements(repository: Any, elem_id: str) -> list:
    """The ordered leaf ids of the whole member *elem_id* belongs to.

    For an unsplit element this is ``[elem_id]``; for a split child it is every
    leaf sharing the same ``frame_root_sap_id`` (falling back to
    ``frame_parent_sap_id`` for archives that predate the root column), in the
    archive's geometry order — which is the build order, so the list runs
    end-to-end along the member.
    """
    root = frame_member_root(repository, elem_id)
    geometry = repository.display_geometry()
    frame_ids = [str(value) for value in geometry.get("frame_sap_id", [])]
    if root == elem_id or elem_id not in frame_ids:
        return [elem_id]
    roots = [str(value) for value in geometry.get("frame_root_sap_id", [])]
    parents = [str(value) for value in geometry.get("frame_parent_sap_id", [])]
    # Resolve each frame's member key independently — its nonempty root id,
    # otherwise its parent id — so an archive that records a root for only
    # some children still groups the whole member (an empty root must not
    # hide a child whose parent does match).
    keys = [
        (roots[i] if i < len(roots) else "") or (parents[i] if i < len(parents) else "")
        for i in range(len(frame_ids))
    ]
    return [fid for i, fid in enumerate(frame_ids) if keys[i] == root]


def pushover_case_segment(case: str) -> Optional[tuple[str, str]]:
    """Parse a pushover/cyclic case label into ``(direction, load_type)``.

    Pushover cases are ``Pushover<direction>-<load_type>`` (a signed 2-char
    direction, e.g. ``+X``); cyclic cases are ``Cyclic-<direction>`` (a single
    axis, load type ``cyclic``).  Returns ``None`` for any other label.

    Args:
        case: The results-case label, as in ``repository.cases()``.

    Returns:
        ``(direction, load_type)``, or ``None`` for a non-pushover/cyclic label.
    """
    if case.startswith("Pushover"):
        rest = case[len("Pushover") :]
        if len(rest) >= 4 and rest[2] == "-":
            return rest[:2], rest[3:]
        # Legacy case label without a load type.
        return rest, "uniform"
    if case.startswith("Cyclic-"):
        direction = case[len("Cyclic-") :]
        return (direction, "cyclic") if direction else None
    return None


def _pushover_segment(repository: Any, case: str) -> Optional[tuple[str, str, dict]]:
    """``(direction, load_type, raw)`` for a pushover/cyclic *case*, or ``None``.

    A pushover results case is labelled ``Pushover<direction>-<load_type>`` (e.g.
    ``Pushover+X-uniform``); a cyclic one ``Cyclic-<direction>``.  The per-step
    history lives under the ``pushover/<direction>/<load_type>/`` namespace, so
    the hysteresis/history charts read it straight off
    ``repository.to_arrays()`` rather than the ``static/<case>/`` blocks the
    force/flag reports use.
    """
    parsed = pushover_case_segment(case)
    if parsed is None:
        return None
    direction, load_type = parsed
    raw = repository.to_arrays()
    prefix = f"pushover/{direction}/{load_type}/"
    if not any(key.startswith(prefix) for key in raw):
        return None
    return direction, load_type, raw


def has_pushover_forces(repository: Any, case: str) -> bool:
    """Whether *case* carries per-step frame end forces — the cheap pre-check.

    The counterpart of :meth:`has_displacements` for the force-history chart:
    force recording is optional, so a caller deciding whether to *offer* a
    hysteresis action asks here rather than building the figure.
    """
    segment = _pushover_segment(repository, case)
    if segment is None:
        return False
    direction, load_type, raw = segment
    prefix = f"pushover/{direction}/{load_type}/frame_"
    return any(key.startswith(prefix) and key.endswith("_i") for key in raw)


def has_pushover_displacements(repository: Any, case: str) -> bool:
    """Whether *case* carries per-step nodal displacement history.

    The cheap pre-check for the node-history chart.
    """
    segment = _pushover_segment(repository, case)
    if segment is None:
        return False
    direction, load_type, raw = segment
    return f"pushover/{direction}/{load_type}/node_disp_x" in raw


def frame_hysteresis_figure(
    repository: Any, case: str, elem_id: str, *, quantities: tuple[str, ...] = ("mz",)
) -> Any:
    """Build a 2-D force-history chart for one frame element.

    The x-axis is the recorded step index (the pushover's pseudo-time); the
    y-axis is each requested end-force *quantities* at both ends (one legend
    entry per component and end).  For a cyclic protocol this is the member's
    force history.

    Args:
        repository: The results repository.
        case: The pushover case label, e.g. ``"Pushover+X-uniform"``.
        elem_id: The frame's SAP label, as the archive keys it.
        quantities: Lower-case component keys (``"fx"`` … ``"mz"``) matching the
            archive's ``frame_{quantity}_{end}`` arrays; each is drawn at both
            ends.

    Returns:
        A ``matplotlib.figure.Figure``, or ``None`` when the case recorded no
        per-step force for *elem_id* in any of *quantities*.
    """
    segment = _pushover_segment(repository, case)
    if segment is None:
        return None
    direction, load_type, raw = segment
    prefix = f"pushover/{direction}/{load_type}/"
    frame_ids = [str(v) for v in np.asarray(raw.get(prefix + "frame_sap_id", []))]
    if elem_id not in frame_ids:
        return None
    index = frame_ids.index(elem_id)

    step = raw.get(prefix + "step")
    if step is not None:
        x = np.asarray(step, dtype=float)
    else:
        n_step = 0
        for quantity in quantities:
            arr = raw.get(prefix + f"frame_{quantity}_i")
            if arr is not None and np.asarray(arr).ndim >= 2:
                n_step = np.asarray(arr).shape[0]
                break
        x = np.arange(n_step, dtype=float)

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(6, 5))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    drawn = False
    for quantity in quantities:
        i_hist = raw.get(prefix + f"frame_{quantity}_i")
        j_hist = raw.get(prefix + f"frame_{quantity}_j")
        if i_hist is None or j_hist is None:
            continue
        i_hist = np.asarray(i_hist, dtype=float)
        j_hist = np.asarray(j_hist, dtype=float)
        if i_hist.ndim < 2 or index >= i_hist.shape[1]:
            continue
        ax.plot(x, i_hist[:, index], lw=1.2, label=f"{quantity.upper()} {translate('I-end')}")
        ax.plot(x, j_hist[:, index], lw=1.2, label=f"{quantity.upper()} {translate('J-end')}")
        drawn = True
    if not drawn:
        return None
    ax.axhline(0.0, color="0.6", lw=0.8)
    ax.set_xlabel(translate("Step"))
    ax.set_ylabel(translate("(model units)"))
    ax.set_title(f"{case} — {elem_id}")
    ax.grid(True, alpha=0.3)
    ax.legend()
    return fig


def node_history_figure(repository: Any, case: str, node_id: str, *, component: str = "x") -> Any:
    """Build a 2-D displacement-history chart for one node.

    The x-axis is the recorded step index (the pushover's pseudo-time); the
    y-axis is the picked node's displacement *component* over the recorded steps.

    Args:
        repository: The results repository.
        case: The pushover case label, e.g. ``"Pushover+X-uniform"``.
        node_id: The node's SAP label, as the archive keys it.
        component: A translation axis (``"x"`` / ``"y"`` / ``"z"``), matching the
            archive's ``node_disp_{axis}`` arrays.

    Returns:
        A ``matplotlib.figure.Figure``, or ``None`` when the case recorded no
        per-step displacement for *node_id* / *component*.
    """
    segment = _pushover_segment(repository, case)
    if segment is None:
        return None
    direction, load_type, raw = segment
    prefix = f"pushover/{direction}/{load_type}/"
    recorded_tags = [int(v) for v in np.asarray(raw.get(prefix + "node_tag", []))]
    comp = raw.get(prefix + f"node_disp_{component}")
    if comp is None or comp.ndim < 2:
        return None

    geometry = repository.display_geometry()
    geo_ids = [str(v) for v in np.asarray(geometry.get("node_sap_id", []))]
    geo_tags = [int(v) for v in np.asarray(geometry.get("node_tag", []))]
    id_of_tag = {
        str(tag): geo_ids[i] if i < len(geo_ids) else str(tag) for i, tag in enumerate(geo_tags)
    }
    tag_of_id = {node_id: int(tag) for tag, node_id in id_of_tag.items()}
    tag = tag_of_id.get(node_id)
    if tag is None or tag not in recorded_tags:
        return None
    index = recorded_tags.index(tag)

    step = raw.get(prefix + "step")
    x = np.arange(comp.shape[0], dtype=float) if step is None else np.asarray(step, dtype=float)
    xlabel = translate("Step")

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(6, 5))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.plot(x, comp[:, index], lw=1.2)
    ax.axhline(0.0, color="0.6", lw=0.8)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(f"{component.upper()} {translate('(model units)')}")
    ax.set_title(f"{case} — {node_id} {component.upper()}")
    ax.grid(True, alpha=0.3)
    return fig


def frame_force_report(
    repository: Any, case: str, elem_id: str, *, scope: str = "element"
) -> Optional[Table]:
    """Tabular end forces for one frame element — or a whole member — in *case*.

    Args:
        repository: The results repository; its
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.element_forces`
            supplies the ``{component}_{end}`` values.
        case: Static load-case label, as in ``repository.cases()``.
        elem_id: The frame's SAP label, as the archive keys it.
        scope: ``"element"`` (default) for the single picked element, or
            ``"member"`` for the whole split member the element belongs to
            (one row per sub-element end).

    Returns:
        A table over the six local end-force components — two rows (I-end /
        J-end) for the ``"element"`` scope, one row per sub-element end for the
        ``"member"`` scope — or ``None`` when *case* recorded no forces for
        *elem_id* — a normal state, so callers report it rather than raising.
    """
    if scope == "member":
        return _frame_member_force_report(repository, case, elem_id)
    return _frame_element_force_report(repository, case, elem_id)


def _frame_element_force_report(repository: Any, case: str, elem_id: str) -> Optional[Table]:
    """The single-element end-force table behind ``scope="element"``."""
    forces = repository.element_forces(case)
    entry = forces.get(elem_id)
    if not entry:
        return None
    node_i, node_j = _node_ids_of_frame(repository, elem_id)
    rows = []
    for end in ("i", "j"):
        node_id = node_i if end == "i" else node_j
        prefix = "I" if end == "i" else "J"
        label = f"{prefix} (node {node_id})" if node_id else f"{prefix}-end"
        rows.append(
            (
                label,
                *[
                    _format(
                        entry.get(f"{key}_{end}_local", entry.get(f"{key}_{end}")),
                        cutoff=_component_cutoff(repository, key),
                    )
                    for key, _ in _FORCE_COMPONENTS
                ],
            )
        )
    return Table(
        title=f"Frame {elem_id} \u00b7 {case}",
        columns=("End", *[label for _, label in _FORCE_COMPONENTS]),
        rows=tuple(rows),
    )


def _frame_member_force_report(repository: Any, case: str, elem_id: str) -> Optional[Table]:
    """The whole-member end-force table behind ``scope="member"``."""
    elements = frame_member_elements(repository, elem_id)
    if len(elements) <= 1:
        return _frame_element_force_report(repository, case, elem_id)
    forces = repository.element_forces(case)
    rows = []
    for child in elements:
        entry = forces.get(child)
        if not entry:
            continue
        node_i, node_j = _node_ids_of_frame(repository, child)
        for end in ("i", "j"):
            node_id = node_i if end == "i" else node_j
            prefix = "I" if end == "i" else "J"
            label = f"{child} {prefix} (node {node_id})" if node_id else f"{child} {prefix}-end"
            rows.append(
                (
                    label,
                    *[
                        _format(
                            entry.get(f"{key}_{end}_local", entry.get(f"{key}_{end}")),
                            cutoff=_component_cutoff(repository, key),
                        )
                        for key, _ in _FORCE_COMPONENTS
                    ],
                )
            )
    if not rows:
        return None
    return Table(
        title=f"Member {frame_member_root(repository, elem_id)} \u00b7 {case}",
        columns=("End", *[label for _, label in _FORCE_COMPONENTS]),
        rows=tuple(rows),
    )


def frame_report_scopes(repository: Any, case: str, elem_id: str) -> dict:
    """``{scope label: Table}`` for the frame report's scope toggle.

    Always contains ``"This element"``; adds ``"Whole member"`` when *elem_id*
    belongs to a split member with more than one sub-element.  A caller renders
    a scope toggle only when the returned dict has more than one entry.
    """
    scopes: dict = {}
    element = _frame_element_force_report(repository, case, elem_id)
    if element is not None:
        scopes["This element"] = element
    if len(frame_member_elements(repository, elem_id)) > 1:
        member = _frame_member_force_report(repository, case, elem_id)
        if member is not None:
            scopes["Whole member"] = member
    return scopes


def _node_coords(repository: Any) -> dict:
    """``{node_tag: (x, y, z)}`` for the geometry's nodes."""
    geometry = repository.display_geometry()
    tags = [str(int(value)) for value in geometry.get("node_tag", [])]
    xs = [float(value) for value in geometry.get("node_x", [])]
    ys = [float(value) for value in geometry.get("node_y", [])]
    zs = [float(value) for value in geometry.get("node_z", [])]
    return {
        tag: (
            xs[i] if i < len(xs) else 0.0,
            ys[i] if i < len(ys) else 0.0,
            zs[i] if i < len(zs) else 0.0,
        )
        for i, tag in enumerate(tags)
    }


def _frame_member_stations(repository: Any, elements: list) -> list:
    """The ordered node positions along the member's sub-elements, deduplicated."""
    coords = _node_coords(repository)
    geometry = repository.display_geometry()
    frame_ids = [str(value) for value in geometry.get("frame_sap_id", [])]
    frame_i = [int(value) for value in geometry.get("frame_node_i", [])]
    frame_j = [int(value) for value in geometry.get("frame_node_j", [])]
    stations = []
    for elem in elements:
        if elem not in frame_ids:
            continue
        index = frame_ids.index(elem)
        for tag in (
            str(frame_i[index]) if index < len(frame_i) else "",
            str(frame_j[index]) if index < len(frame_j) else "",
        ):
            pos = coords.get(tag)
            if pos is None:
                continue
            if not stations or stations[-1] != pos:
                stations.append(pos)
    return stations


def _local_end_force_tuple(entry: dict) -> Optional[tuple]:
    """The I-end local force 6-tuple ``(N, Vy, Vz, T, My, Mz)`` from a force entry.

    Prefers the ``*_local`` aliases so a legacy (global) archive still
    reconstructs in the element-local frame; returns ``None`` when any
    component is missing (then the caller falls back to the straight I→J line).
    """
    values = []
    for key in ("fx", "fy", "fz", "mx", "my", "mz"):
        value = entry.get(f"{key}_i_local", entry.get(f"{key}_i"))
        if value is None:
            return None
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            return None
    return tuple(values)


def frame_diagram_figure(
    repository: Any, case: str, elem_id: str, *, scope: str = "element", quantity: str = "mz"
) -> Any:
    """Build a 2-D **flag** diagram for one frame member.

    The x-axis is the running distance along the member; the quantity is drawn
    as a filled flag — the area between the member axis and the section-force
    curve, red for positive values and blue for negative — the 2-D counterpart
    of the 3-D flag diagram.  When the archive records the element's span
    loads, the interior is reconstructed from the I-end force via
    :func:`~fea_toolkit.model.geometry_frames.member_force_at_t`, so a loaded
    member's parabolic/segmented shape is drawn instead of a straight line.
    The diagram is what lets an aggregated parent show the interior stations
    its end-force table alone cannot.

    Args:
        repository: The results repository.
        case: Static load-case label, as in ``repository.cases()``.
        elem_id: The frame's SAP label, as the archive keys it.
        scope: ``"element"`` or ``"member"`` — which sub-elements to draw.
        quantity: A lower-case component key (``"fx"`` … ``"mz"``) matching the
            archive's ``{quantity}_{end}`` arrays.

    Returns:
        A ``matplotlib.figure.Figure``, or ``None`` when the member has no
        drawable geometry or no recorded forces for *quantity*.
    """
    from matplotlib.figure import Figure

    elements = frame_member_elements(repository, elem_id) if scope == "member" else [elem_id]
    forces = repository.element_forces(case)
    span_loads = repository.span_loads(case)
    point_loads = repository.point_loads(case)
    stations = _frame_member_stations(repository, elements)
    if len(stations) < 2:
        return None

    lengths = [0.0]
    for a, b in zip(stations[:-1], stations[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    pos_to_x = dict(zip(stations, lengths))

    coords = _node_coords(repository)
    geometry = repository.display_geometry()
    frame_ids = [str(value) for value in geometry.get("frame_sap_id", [])]
    frame_i = [int(value) for value in geometry.get("frame_node_i", [])]
    frame_j = [int(value) for value in geometry.get("frame_node_j", [])]

    xs: list = []
    ys: list = []
    for elem in elements:
        entry = forces.get(elem)
        if not entry or elem not in frame_ids:
            continue
        index = frame_ids.index(elem)
        i_pos = coords.get(str(frame_i[index]) if index < len(frame_i) else "")
        j_pos = coords.get(str(frame_j[index]) if index < len(frame_j) else "")
        if i_pos is None or j_pos is None or i_pos not in pos_to_x or j_pos not in pos_to_x:
            continue
        value_i = entry.get(f"{quantity}_i")
        value_j = entry.get(f"{quantity}_j")
        if value_i is None or value_j is None:
            continue
        x_i = pos_to_x[i_pos]
        x_j = pos_to_x[j_pos]
        loads = span_loads.get(elem, [])
        pls = point_loads.get(elem, [])
        end_i = _local_end_force_tuple(entry)
        # An unloaded member (no recorded span *or* point loads) draws the
        # straight I→J transport — two points, one per end.  The interior
        # sampler must not run here: with no loads ``member_force_at_t``
        # reduces to "force constant, moment linear", which for a
        # simply-supported end force (Vz constant, My = 0 at both ends)
        # produces a non-zero linear ramp the end-force table alone does not
        # describe.
        if (loads or pls) and end_i is not None and x_j > x_i:
            # Reconstructed interior distribution (P19 Option A): sample the
            # component along the member from the I-end force + span/point loads.
            ts, values = sample_member_forces(end_i, loads, x_j - x_i, quantity, point_loads=pls)
            xs.extend(float(x_i + float(t) * (x_j - x_i)) for t in ts)
            ys.extend(float(value) for value in values)
        else:
            xs.extend([x_i, x_j])
            # The archive records the two ends in the action-reaction
            # convention (``F_j = -F_i`` for a load-free member — OpenSees
            # ``localForces`` reports the J-end as the reaction pair for *every*
            # component: axial, shear, torsion and bending alike), while a flag
            # draws the continuous section force.  Negate the recorded J-end so
            # the two ends read in one sign convention.
            ys.extend([float(value_i), -float(value_j)])

    if not xs:
        return None

    figure = Figure(figsize=(4.0, 2.8), tight_layout=True)
    ax = figure.add_subplot(111)
    x_arr = np.asarray(xs, dtype=float)
    y_arr = np.asarray(ys, dtype=float)
    # Snap sub-cutoff residuals to zero so the flag doesn't draw a hairline
    # ridge for a member end the solver left at ~1e-12 instead of exactly 0.
    cutoff = _component_cutoff(repository, quantity)
    if cutoff:
        y_arr[np.abs(y_arr) < cutoff] = 0.0
    # Flag fills — positive values red, negative blue, between the member axis
    # (y = 0) and the section-force curve.
    ax.fill_between(
        x_arr, 0.0, y_arr, where=y_arr >= 0.0, color="tab:red", alpha=0.45, interpolate=True
    )
    ax.fill_between(
        x_arr, 0.0, y_arr, where=y_arr < 0.0, color="tab:blue", alpha=0.45, interpolate=True
    )
    ax.plot(x_arr, y_arr, color="0.2", linewidth=1.0, marker="o", markersize=2)
    ax.axhline(0.0, color="0.6", linewidth=0.6)
    ax.set_xlabel("Position along member")
    ax.set_ylabel(quantity)
    ax.set_title(f"{frame_member_root(repository, elem_id)} \u00b7 {case}")
    return figure


def node_report(repository: Any, case: str, node_id: str) -> Optional[Table]:
    """Tabular six-DOF displacements for one node in *case*.

    Args:
        repository: The results repository; its
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.nodal_displacements_6dof`
            supplies the ``(dx, dy, dz, rx, ry, rz)`` values.
        case: Static load-case label, as in ``repository.cases()``.
        node_id: The node's SAP label, as the archive keys it.

    Returns:
        A one-row table over the six displacement components (rotations in
        radians), or ``None`` when *case* recorded no rotations for the node — a
        translations-only result (a mode shape) has no six-DOF report, and an
        unrecorded node reports nothing rather than fabricating zeros.
    """
    if not repository.has_rotations(case):
        return None
    displacements = repository.nodal_displacements_6dof(case).get(node_id)
    if displacements is None:
        return None
    row = tuple(_format(displacements[i]) for i in range(len(_NODE_DISPLACEMENT_COMPONENTS)))
    return Table(
        title=f"Node {node_id} \u00b7 {case}",
        columns=tuple(label for _key, label in _NODE_DISPLACEMENT_COMPONENTS),
        rows=(row,),
    )


def node_reaction_report(repository: Any, case: str, node_id: str) -> Optional[Table]:
    """Tabular six-DOF restraint reactions for one node in *case*.

    Reactions exist only at restrained (support) nodes, so a node without a
    recorded reaction returns ``None`` — the caller omits the menu action
    rather than showing an empty table.

    Args:
        repository: The results repository; its
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.nodal_reactions`
            supplies the ``(fx, fy, fz, mx, my, mz)`` values.
        case: Static load-case label, as in ``repository.cases()``.
        node_id: The node's SAP label, as the archive keys it.

    Returns:
        A one-row table over the six force/moment components (forces and
        moments in the archive's units), or ``None`` when *case* recorded no
        reaction for *node_id*.
    """
    if not repository.has_reactions(case):
        return None
    reactions = repository.nodal_reactions(case).get(node_id)
    if reactions is None:
        return None
    row = tuple(
        _format(reactions[i], cutoff=_component_cutoff(repository, key))
        for i, (key, _label) in enumerate(_FORCE_COMPONENTS)
    )
    return Table(
        title=f"Node {node_id} \u00b7 {case}",
        columns=tuple(label for _key, label in _FORCE_COMPONENTS),
        rows=(row,),
    )


def area_report(repository: Any, case: str, area_id: str) -> Optional[Table]:
    """Tabular corner forces for one area (shell) element in *case*.

    Args:
        repository: The results repository; its
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.shell_corner_forces`
            supplies the 24-entry local corner-force vector.
        case: Static load-case label, as in ``repository.cases()``.
        area_id: The area's SAP label, as the archive keys it.

    Returns:
        A four-row table (one per corner) over the six local force components,
        or ``None`` when *case* recorded no corner forces for *area_id* — a
        normal state, so callers report it rather than raising.
    """
    if not repository.has_shell_corner_forces(case):
        return None
    forces = repository.shell_corner_forces(case).get(area_id)
    if forces is None:
        return None
    corner_ids = _corner_node_ids_of_shell(repository, area_id)
    rows = []
    for corner in range(4):
        node_id = corner_ids[corner] if corner < len(corner_ids) else ""
        label = f"Corner {corner + 1}"
        if node_id:
            label = f"{label} (node {node_id})"
        cells = [_format(forces[corner * 6 + offset]) for offset in range(6)]
        rows.append((label, *cells))
    return Table(
        title=f"Area {area_id} \u00b7 {case}",
        columns=("Corner", *[label for _, label in _FORCE_COMPONENTS]),
        rows=tuple(rows),
    )
