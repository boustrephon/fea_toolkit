"""Property inspector: the selected entity's fields, read-only.

Small and fixed-size by nature (a handful of fields for one object), so a
``QTableWidget`` is appropriate here -- unlike the Model Tree, which must stay
lazy (``docs/gui_roadmap.md`` design rule 6).
"""

from dataclasses import fields, is_dataclass
from typing import Any, Optional

from qtpy.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...model.load_queries import load_rows

# Attribute names that identify an entity, tried in order.
_ID_ATTRS = ("elem_id", "area_id", "node_id", "name", "id")
_MAX_VALUE_CHARS = 120


def _display(value: Any) -> str:
    """Format a field value compactly for a table cell."""
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple, dict, set)):
        text = repr(value)
        return text if len(text) <= _MAX_VALUE_CHARS else text[: _MAX_VALUE_CHARS - 3] + "..."
    return str(value)


def describe(obj: Any) -> list:
    """Return ``[(field_name, display_value), ...]`` for *obj*.

    Dataclass instances (the model layer's normal shape) are described field by
    field; anything else falls back to its ``__dict__``.

    Args:
        obj: The object to describe, or ``None``.

    Returns:
        One ``(name, value)`` pair per field, or an empty list.
    """
    if obj is None:
        return []
    if is_dataclass(obj) and not isinstance(obj, type):
        return [(f.name, _display(getattr(obj, f.name, None))) for f in fields(obj)]
    if hasattr(obj, "__dict__"):
        return [(key, _display(val)) for key, val in sorted(vars(obj).items())]
    return []


def object_title(obj: Any) -> str:
    """A short ``"ClassName  id"`` heading for *obj* (``""`` for ``None``)."""
    if obj is None:
        return "No selection"
    for attr in _ID_ATTRS:
        value = getattr(obj, attr, None)
        if value:
            return f"{type(obj).__name__}  {value}"
    return type(obj).__name__


def _support_rows(obj: Any, source_model: Any, processed_model: Any = None) -> list:
    """A node's support rows — restraints and its joint constraint.

    Only nodes have them, and a node's conditions live on the *model* rather than
    on the node, so both the object and the context have to agree.  The rows are
    read from the raw source first, then from the preprocessed ``MeshModel``:
    a panel-face node created by the joint split exists only in the processed
    model, whose inherited restraint must still be reported.  Anything else,
    and any model that carries none (a results archive), reports nothing.
    """
    from ...model.sap_data import Node
    from ...model.supports import support_rows

    if not isinstance(obj, Node):
        return []
    rows: list = []
    seen: set = set()
    for model in (source_model, processed_model):
        if model is None:
            continue
        for name, value in support_rows(model, obj.node_id):
            if name not in seen:
                seen.add(name)
                rows.append((name, value))
    return rows


def _context_rows(obj: Any, model: Any) -> list:
    """An element's section, material and groups, read from the model.

    Frames and areas carry their assignment on the model, not on themselves, so
    this enriches their own fields exactly as :func:`_support_rows` does for a
    node's restraints.  Any entity type gains its group memberships.
    """
    from ...model.element_context import element_rows

    return element_rows(model, obj)


def _spring_rows(obj: Any, model: Any, processed: Any = None) -> list:
    """A node / line / area's soil springs (SAFE foundation support), read from
    the model.

    Mirrors :func:`_support_rows`: a spring is an assignment (plus a
    definition) stored on the model, so describing one entity needs both the
    object and the context.  The assignment details come from *model* (the raw
    ``SAPModelData``), while the resolved nodal springs come from *processed*
    (the ``MeshModel``).  ``None`` (no model, or a results archive, which
    carries none) adds no spring rows.
    """
    from ...model.springs import spring_rows

    if model is None and processed is None:
        return []
    return spring_rows(model, obj, processed=processed)


def _meshing_rows(obj: Any, model: Any) -> list:
    """An element's meshing settings (role, mesh option, size, …)."""
    from ...model.meshing import meshing_rows

    if model is None:
        return []
    return meshing_rows(model, obj)


class PropertyInspector(QWidget):
    """Read-only property table for the current selection.

    Args:
        parent: Optional Qt parent widget.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._source_model: Any = None
        self._processed_model: Any = None
        self._load_factors: Any = None
        self._title = QLabel(object_title(None), self)
        self._title.setEnabled(False)

        table = QTableWidget(0, 2, self)
        table.setObjectName("inspector_table")
        table.setHorizontalHeaderLabels(["Property", "Value"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._table = table

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self._title)
        layout.addWidget(table)

    def set_source_model(self, model: Any) -> None:
        """Set the model that supplies a node's restraints and constraint.

        The Inspector describes one *object*, but support conditions are stored
        on the model — ``restraints`` and ``constraint_assignments`` are keyed by
        node id — so the context is set alongside the display rather than threaded
        through every :meth:`show_object` call.  ``None`` (no model, or a results
        archive, which carries none) adds no support rows.

        Args:
            model: A ``SAPModelData`` or ``MeshModel``, or ``None``.
        """
        self._source_model = model

    def set_processed_model(self, model: Any) -> None:
        """Set the processed model that supplies resolved nodal springs.

        The Inspector's soil-spring rows resolve a node's ``NodalSpring`` from
        the preprocessed :class:`~fea_toolkit.model.mesh_model.MeshModel` (whose
        ``point_springs`` is a resolved list), while the spring *definitions and
        assignments* (``point_spring_assignments``, ``line_spring_assignments``,
        ``area_spring_assignments``) live on the raw ``SAPModelData`` set by
        :meth:`set_source_model`.  ``None`` adds no resolved-spring rows.

        Args:
            model: A ``MeshModel``, or ``None``.
        """
        self._processed_model = model

    def set_load_factors(self, factors: Any) -> None:
        """Set the active load source's ``{pattern: factor}`` map (or ``None``).

        Applied-load rows (:func:`~fea_toolkit.model.load_queries.load_rows`)
        are filtered and scaled by these factors so the Inspector reports the
        same factored value the viewport draws for the selected source.
        ``None`` (no loads, or every load at authored value) is the default.
        """
        self._load_factors = factors

    def show_object(self, obj: Any) -> None:
        """Display *obj*'s fields (``None`` clears the inspector).

        A node also reports its support conditions — restrained DOFs and its
        joint constraint — taken from the model set by
        :meth:`set_source_model`; and its soil springs (SAFE foundation
        support: a direct point spring, a line spring on a frame that ends at
        it, an area spring on an area it is a corner of, or — from the model set
        by :meth:`set_processed_model` — the resolved nodal spring).  A frame or
        area additionally reports its assigned section, that section's material,
        the groups it belongs to, its line/area spring, and the applied loads
        referencing it (see
        :func:`fea_toolkit.model.load_queries.load_rows`), resolved through the
        same model.
        """
        self._title.setText(object_title(obj))
        self._title.setEnabled(obj is not None)
        rows = (
            describe(obj)
            + _support_rows(obj, self._source_model, self._processed_model)
            + _spring_rows(obj, self._source_model, self._processed_model)
            + _meshing_rows(obj, self._source_model)
            + _context_rows(obj, self._source_model)
            + load_rows(self._source_model, obj, self._load_factors)
        )
        self._table.setRowCount(len(rows))
        for row, (name, value) in enumerate(rows):
            self._table.setItem(row, 0, QTableWidgetItem(name))
            self._table.setItem(row, 1, QTableWidgetItem(value))
