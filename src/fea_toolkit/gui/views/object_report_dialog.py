"""Object report dialog: tabular analysis results for the object under the cursor.

Read-only, like :class:`~fea_toolkit.gui.views.property_inspector.PropertyInspector`:
the cells are pre-formatted by
:mod:`fea_toolkit.gui.controllers.object_report`, so this widget lays them out
verbatim.  A ``QTableWidget`` is the right fit (a handful of rows for one object)
— the Inspector's own reasoning.  For the frame report a 2-D force flag diagram
(built by the controller's ``frame_diagram_figure``) is drawn beside the table on
a Matplotlib canvas, with a quantity selector.
"""

import logging
from typing import Any, Optional

from qtpy.QtCore import QByteArray, Qt
from qtpy.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

__all__ = ["ObjectReportDialog"]

logger = logging.getLogger(__name__)

#: Initial window size — tall enough that the flag diagram has room to breathe
#: beside the table (the old 480×220 squeezed the Matplotlib canvas).
_WINDOW_SIZE = (760, 620)

#: Window opacity (0..1) — slightly translucent so the 3-D viewport stays
#: readable behind the modeless report dialog.
_WINDOW_OPACITY = 0.92

#: Diagram quantities the selector offers — ``(display label, schema key)`` in
#: the same spelling the controller's ``frame_diagram_figure`` expects.
_QUANTITY_OPTIONS = (
    ("Fx", "fx"),
    ("Fy", "fy"),
    ("Fz", "fz"),
    ("Mx", "mx"),
    ("My", "my"),
    ("Mz", "mz"),
)


class ObjectReportDialog(QDialog):
    """Show one object's results table, read-only, with a scope toggle and diagram.

    Args:
        table: The default :class:`~fea_toolkit.workflow.steps.Table` whose cells
            are pre-formatted; its ``title`` / ``columns`` / ``rows`` are rendered
            verbatim.
        units: Optional ``"force · length"`` label shown under the title.
        scopes: Optional ``{label: Table}`` mapping — when it carries more than
            one entry, a radio toggle switches between them (the frame report's
            "This element" / "Whole member" choice).  ``None`` or a single entry
            renders the table with no toggle.
        diagram_builder: Optional ``(scope, quantity) -> Figure`` callable that
            builds the frame report's 2-D force flag diagram; when given, a quantity
            selector and a Matplotlib canvas are shown beside the table.
        parent: Optional Qt parent widget.
    """

    def __init__(
        self,
        table: Any,
        units: str = "",
        parent: Optional[QWidget] = None,
        scopes: Optional[dict] = None,
        diagram_builder: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self._scopes = dict(scopes) if scopes else {}
        self._diagram_builder = diagram_builder
        self._current_scope = 0
        self._current_quantity = _QUANTITY_OPTIONS[-1][1]  # "mz"
        self._canvas: Any = None
        title = str(getattr(table, "title", "") or "Object report")
        self.setWindowTitle(f"{title} \u2014 results")
        self.resize(*_WINDOW_SIZE)
        self.setWindowOpacity(_WINDOW_OPACITY)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._restore_geometry()

        layout = QVBoxLayout(self)
        self._title_label = QLabel(f"<b>{title}</b>")
        layout.addWidget(self._title_label)
        self._units_label = QLabel(f"Units: {units}" if units else "")
        layout.addWidget(self._units_label)

        self._scope_buttons: list = []
        self._scope_layout = QHBoxLayout()
        layout.addLayout(self._scope_layout)
        self._rebuild_scope_buttons()

        widget = QTableWidget(self)
        widget.verticalHeader().setVisible(False)
        widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        widget.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(widget, 1)
        self._table = widget

        self._quantity_combo: Any = None
        self._diagram_layout: Any = None
        if self._diagram_builder is not None:
            row = QHBoxLayout()
            row.addWidget(QLabel("Diagram:"))
            combo = QComboBox(self)
            for label, key in _QUANTITY_OPTIONS:
                combo.addItem(label, key)
            combo.setCurrentIndex(len(_QUANTITY_OPTIONS) - 1)
            combo.currentIndexChanged.connect(self._on_quantity_changed)
            row.addWidget(combo)
            row.addStretch(1)
            layout.addLayout(row)
            self._quantity_combo = combo

            self._diagram_layout = QVBoxLayout()
            layout.addLayout(self._diagram_layout, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._restore_quantity()
        self._render_table(table)
        self._rebuild_diagram()

    def _render_table(self, table: Any) -> None:
        """Fill the table widget with *table*'s pre-formatted cells."""
        widget = self._table
        widget.clear()
        widget.setRowCount(len(table.rows))
        widget.setColumnCount(len(table.columns))
        widget.setHorizontalHeaderLabels([str(column) for column in table.columns])
        for row, cells in enumerate(table.rows):
            for column, cell in enumerate(cells):
                widget.setItem(row, column, QTableWidgetItem(str(cell)))

    def _rebuild_scope_buttons(self) -> None:
        """Recreate the scope radio buttons to match :attr:`_scopes`."""
        while self._scope_layout.count():
            item = self._scope_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._scope_buttons = []
        if len(self._scopes) <= 1:
            return
        for index, label in enumerate(self._scopes):
            button = QRadioButton(label, self)
            button.setChecked(index == 0)
            button.toggled.connect(lambda checked, i=index: checked and self._render_scope(i))
            self._scope_buttons.append(button)
            self._scope_layout.addWidget(button)
        self._scope_layout.addStretch(1)

    def refresh(
        self,
        table: Any,
        units: str = "",
        scopes: Optional[dict] = None,
        diagram_builder: Optional[Any] = None,
    ) -> None:
        """Swap the dialog's contents for a newly-selected object, in place.

        Rebuilds the scope toggle (a split vs unsplit member changes the
        choices), resets to the first scope, and redraws the table and diagram.
        The quantity selector keeps its current choice, so flipping between
        members keeps the component the user is reading.

        Args:
            table: The new default :class:`~fea_toolkit.workflow.steps.Table`.
            units: Optional ``"force · length"`` label shown under the title.
            scopes: Optional ``{label: Table}`` mapping (the frame report's
                scope toggle).
            diagram_builder: Optional ``(scope, quantity) -> Figure`` callable.
        """
        self._scopes = dict(scopes) if scopes else {}
        self._diagram_builder = diagram_builder
        self._current_scope = 0
        if self._quantity_combo is not None:
            self._current_quantity = self._quantity_combo.itemData(
                self._quantity_combo.currentIndex()
            )

        title = str(getattr(table, "title", "") or "Object report")
        self._title_label.setText(f"<b>{title}</b>")
        self._units_label.setText(f"Units: {units}" if units else "")
        self.setWindowTitle(f"{title} \u2014 results")

        self._rebuild_scope_buttons()
        self._render_table(table)
        self._rebuild_diagram()

    def _restore_geometry(self) -> None:
        """Reopen at the last-used size and position, when one was saved.

        Called once at construction, after the default size is set: a saved
        geometry wins, otherwise the dialog keeps :data:`_WINDOW_SIZE` and lets
        the window manager place it.
        """
        from ..controllers.settings import load_report_geometry

        geometry_hex = load_report_geometry()
        if not geometry_hex:
            return
        try:
            self.restoreGeometry(QByteArray.fromHex(geometry_hex.encode("ascii")))
        except (TypeError, ValueError):
            logger.warning("Ignoring an unreadable saved report-dialog geometry.")

    def _save_geometry(self) -> None:
        """Persist the dialog's geometry so the next report reopens where it was."""
        from ..controllers.settings import save_report_geometry

        geometry_hex = bytes(self.saveGeometry().toHex()).decode("ascii")
        for note in save_report_geometry(geometry_hex=geometry_hex):
            logger.warning("%s", note)

    def _restore_quantity(self) -> None:
        """Reopen the diagram on the last-used quantity, when one was saved.

        Called once at construction, after the quantity combo is built: a saved
        quantity (e.g. ``"my"``) wins, otherwise the dialog keeps its ``"mz"``
        default.  The combo is updated without firing ``currentIndexChanged`` —
        the diagram is drawn once at the end of construction — and
        :attr:`_current_quantity` is set directly so that first diagram uses it.
        """
        from ..controllers.settings import load_report_quantity

        if self._quantity_combo is None:
            return
        saved = load_report_quantity()
        index = self._quantity_combo.findData(saved) if saved else -1
        if index < 0:
            return
        self._quantity_combo.blockSignals(True)
        try:
            self._quantity_combo.setCurrentIndex(index)
        finally:
            self._quantity_combo.blockSignals(False)
        self._current_quantity = saved

    def _save_quantity(self) -> None:
        """Persist the selected diagram quantity for the next frame report.

        A no-op for the node/area reports, which have no quantity selector —
        closing one must not overwrite the quantity a frame report saved.
        """
        if self._quantity_combo is None:
            return
        from ..controllers.settings import save_report_quantity

        for note in save_report_quantity(quantity=self._current_quantity):
            logger.warning("%s", note)

    def reject(self) -> None:
        """The Close button — persist the geometry and quantity, then dismiss."""
        self._save_geometry()
        self._save_quantity()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        """The window close (X) — persist the geometry and quantity, then close."""
        self._save_geometry()
        self._save_quantity()
        super().closeEvent(event)

    def _current_scope_name(self) -> Optional[str]:
        """The label of the currently selected scope, or ``None``."""
        names = list(self._scopes)
        if not names:
            return None
        return names[self._current_scope]

    def _diagram_scope(self) -> str:
        """The controller's ``scope`` spelling for the current toggle."""
        return "member" if self._current_scope_name() == "Whole member" else "element"

    def _render_scope(self, index: int) -> None:
        """Show the scope at *index*, updating the table, title and diagram."""
        self._current_scope = index
        table = list(self._scopes.values())[index]
        self._render_table(table)
        title = str(getattr(table, "title", "") or "Object report")
        self._title_label.setText(f"<b>{title}</b>")
        self.setWindowTitle(f"{title} \u2014 results")
        self._rebuild_diagram()

    def _on_quantity_changed(self, index: int) -> None:
        """Rebuild the diagram for the newly selected quantity."""
        self._current_quantity = self._quantity_combo.itemData(index)
        self._rebuild_diagram()

    def _rebuild_diagram(self) -> None:
        """(Re)draw the force flag diagram for the current scope and quantity.

        A refresh with ``diagram_builder=None`` (a node or area report following
        a frame report) removes the previous canvas rather than leaving it behind.
        """
        if self._diagram_builder is None or self._diagram_layout is None:
            if self._canvas is not None and self._diagram_layout is not None:
                self._diagram_layout.removeWidget(self._canvas)
                self._canvas.deleteLater()
                self._canvas = None
            return
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        figure = self._diagram_builder(scope=self._diagram_scope(), quantity=self._current_quantity)
        if self._canvas is not None:
            self._diagram_layout.removeWidget(self._canvas)
            self._canvas.deleteLater()
            self._canvas = None
        if figure is None:
            return
        self._canvas = FigureCanvasQTAgg(figure)
        self._diagram_layout.addWidget(self._canvas)
        self._canvas.draw()
