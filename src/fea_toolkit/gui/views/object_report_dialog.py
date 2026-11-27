"""Object report dialog: tabular analysis results for the object under the cursor.

Read-only, like :class:`~fea_toolkit.gui.views.property_inspector.PropertyInspector`:
the cells are pre-formatted by
:mod:`fea_toolkit.gui.controllers.object_report`, so this widget lays them out
verbatim.  A ``QTableWidget`` is the right fit (a handful of rows for one object)
— the Inspector's own reasoning.  The planned graphics pane (a force diagram) will
be added here alongside the table.
"""

from typing import Any, Optional

from qtpy.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

__all__ = ["ObjectReportDialog"]


class ObjectReportDialog(QDialog):
    """Show one object's results table, read-only.

    Args:
        table: A :class:`~fea_toolkit.workflow.steps.Table` whose cells are
            pre-formatted; its ``title`` / ``columns`` / ``rows`` are rendered
            verbatim.
        units: Optional ``"force · length"`` label shown under the title.
        parent: Optional Qt parent widget.
    """

    def __init__(self, table: Any, units: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        title = str(getattr(table, "title", "") or "Object report")
        self.setWindowTitle(f"{title} \u2014 results")
        self.resize(480, 220)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"<b>{title}</b>"))
        if units:
            layout.addWidget(QLabel(f"Units: {units}"))

        widget = QTableWidget(len(table.rows), len(table.columns), self)
        widget.setHorizontalHeaderLabels([str(column) for column in table.columns])
        widget.verticalHeader().setVisible(False)
        widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        widget.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, cells in enumerate(table.rows):
            for column, cell in enumerate(cells):
                widget.setItem(row, column, QTableWidgetItem(str(cell)))
        layout.addWidget(widget, 1)
        self._table = widget

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
