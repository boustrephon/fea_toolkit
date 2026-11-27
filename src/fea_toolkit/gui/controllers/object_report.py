"""Assemble tabular results reports for the object under the cursor, Qt-free.

The viewport context menu reports analysis results for the entity a right-click
hit.  This module is the data half: given the active results repository and the
picked entity's SAP label, it distils the case's arrays into a
:class:`~fea_toolkit.workflow.steps.Table` that the dialog renders verbatim — the
same split as :mod:`fea_toolkit.gui.views.property_inspector`, so it is
unit-tested without the ``[gui]`` extra.

The frame (member) end-force, node six-displacement and area corner-force
reports are implemented.
"""

from typing import Any, Optional

import numpy as np

from ...workflow.steps import Table

__all__ = [
    "area_report",
    "force_unit_label",
    "frame_force_report",
    "length_unit_label",
    "node_report",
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
    """A compact ``"force · length"`` unit label for *repository*, or ``""``.

    Args:
        repository: The :class:`~fea_toolkit.io.results_repository.ResultsRepository`
            the report reads.

    Returns:
        The joined unit labels the archive recorded (e.g. ``"N · m"``), or ``""``
        when it records none.
    """
    parts = [
        part
        for part in (
            _metadata_text(repository, "force_unit"),
            _metadata_text(repository, "length_unit"),
        )
        if part
    ]
    return " · ".join(parts)


def length_unit_label(repository: Any) -> str:
    """The archive's length-unit label (``"m"``), or ``""`` when unrecorded.

    Args:
        repository: The :class:`~fea_toolkit.io.results_repository.ResultsRepository`
            the report reads.

    Returns:
        The recorded length-unit label, or ``""``.
    """
    return _metadata_text(repository, "length_unit")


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


def _format(value: Any) -> str:
    """A force value as fixed-significance text, ``"—"`` when absent."""
    try:
        return f"{float(value):.4g}"
    except (TypeError, ValueError):
        return "\u2014"


def frame_force_report(repository: Any, case: str, elem_id: str) -> Optional[Table]:
    """Tabular end forces for one frame element in *case*.

    Args:
        repository: The results repository; its
            :meth:`~fea_toolkit.io.results_repository.ResultsRepository.element_forces`
            supplies the ``{component}_{end}`` values.
        case: Static load-case label, as in ``repository.cases()``.
        elem_id: The frame's SAP label, as the archive keys it.

    Returns:
        A two-row table (I-end / J-end) over the six local end-force components,
        or ``None`` when *case* recorded no forces for *elem_id* — a normal
        state, so callers report it rather than raising.
    """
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
        rows.append((label, *[_format(entry.get(f"{key}_{end}")) for key, _ in _FORCE_COMPONENTS]))
    return Table(
        title=f"Frame {elem_id} \u00b7 {case}",
        columns=("End", *[label for _, label in _FORCE_COMPONENTS]),
        rows=tuple(rows),
    )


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
