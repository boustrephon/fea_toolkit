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


class ObjectReportDialog(QDialog):
    """Show one object's results table, read-only, with an optional scope toggle.

    Args:
        table: The default :class:`~fea_toolkit.workflow.steps.Table` whose cells
            are pre-formatted; its ``title`` / ``columns`` / ``rows`` are rendered
            verbatim.
        units: Optional ``"force · length"`` label shown under the title.
        scopes: Optional ``{label: Table}`` mapping — when it carries more than
            one entry, a radio toggle switches between them (the frame report's
            "This element" / "Whole member" choice).  ``None`` or a single entry
            renders the table with no toggle.
        parent: Optional Qt parent widget.
    """

    def __init__(
        self,
        table: Any,
        units: str = "",
        parent: Optional[QWidget] = None,
        scopes: Optional[dict] = None,
    ) -> None:
        super().__init__(parent)
        self._scopes = dict(scopes) if scopes else {}
        title = str(getattr(table, "title", "") or "Object report")
        self.setWindowTitle(f"{title} \u2014 results")
        self.resize(480, 220)

        layout = QVBoxLayout(self)
        self._title_label = QLabel(f"<b>{title}</b>")
        layout.addWidget(self._title_label)
        if units:
            layout.addWidget(QLabel(f"Units: {units}"))

        self._scope_buttons: list = []
        if len(self._scopes) > 1:
            row = QHBoxLayout()
            for index, label in enumerate(self._scopes):
                button = QRadioButton(label, self)
                button.setChecked(index == 0)
                button.toggled.connect(lambda checked, i=index: checked and self._render_scope(i))
                self._scope_buttons.append(button)
                row.addWidget(button)
            row.addStretch(1)
            layout.addLayout(row)

        widget = QTableWidget(self)
        widget.verticalHeader().setVisible(False)
        widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        widget.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(widget, 1)
        self._table = widget

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._render_table(table)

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

    def _render_scope(self, index: int) -> None:
        """Show the scope at *index*, updating the table and title."""
        table = list(self._scopes.values())[index]
        self._render_table(table)
        title = str(getattr(table, "title", "") or "Object report")
        self._title_label.setText(f"<b>{title}</b>")
        self.setWindowTitle(f"{title} \u2014 results")
