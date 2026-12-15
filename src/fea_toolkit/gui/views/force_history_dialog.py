"""Force-history chart dialog — member end forces vs step, with a selector.

A modeless dialog (like :class:`~fea_toolkit.gui.views.object_report_dialog.
ObjectReportDialog`) that plots one member's end-force history against the
recorded step (pseudo-time).  A check-box drop-down menu selects which force
components are drawn, so several (e.g. My and Mz) can be overlaid at once.
"""

from typing import Any, Optional

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

__all__ = ["ForceHistoryDialog"]

#: Force components the selector offers — ``(display label, schema key)``, in
#: the same spelling ``frame_hysteresis_figure`` expects.
_FORCE_OPTIONS = (
    ("Fx", "fx"),
    ("Fy", "fy"),
    ("Fz", "fz"),
    ("Mx", "mx"),
    ("My", "my"),
    ("Mz", "mz"),
)


class ForceHistoryDialog(QDialog):
    """One member's end-force history vs step, with a check-box component selector.

    Args:
        repository: The results repository the chart reads.
        case: The pushover/cyclic case label, as in ``repository.cases()``.
        elem_id: The member's SAP label, as the archive keys it.
        parent: Optional Qt parent widget.
    """

    def __init__(
        self,
        repository: Any,
        case: str,
        elem_id: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._case = case
        self._elem_id = elem_id
        self._canvas: Any = None

        title = f"{case} \u2014 {elem_id} force history"
        self.setWindowTitle(title)
        self.resize(680, 560)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"<b>{title}</b>"))

        row = QHBoxLayout()
        row.addWidget(QLabel("Components:"))
        self._component_button = QToolButton(self)
        self._component_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._menu = QMenu(self._component_button)
        for label, key in _FORCE_OPTIONS:
            action = self._menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == "mz")
            action.setData(key)
        self._component_button.setMenu(self._menu)
        row.addWidget(self._component_button)
        row.addStretch(1)
        layout.addLayout(row)

        self._figure_layout = QVBoxLayout()
        layout.addLayout(self._figure_layout, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Wire the toggles last, after the layout is built, so the initial
        # ``setChecked`` calls above cannot trigger a rebuild too early.
        for action in self._menu.actions():
            action.toggled.connect(self._on_component_changed)
        self._sync_button_text()
        self._rebuild()

    def _checked_quantities(self) -> tuple[str, ...]:
        """The checked component keys, in menu order."""
        return tuple(str(action.data()) for action in self._menu.actions() if action.isChecked())

    def _sync_button_text(self) -> None:
        """Show the checked components on the button, e.g. ``"My, Mz"``."""
        labels = [action.text() for action in self._menu.actions() if action.isChecked()]
        self._component_button.setText(", ".join(labels) or "\u2014")

    def _on_component_changed(self, *_args: Any) -> None:
        """Rebuild the chart for the currently checked components."""
        self._sync_button_text()
        self._rebuild()

    def _rebuild(self) -> None:
        """(Re)draw the force-history chart for the checked components."""
        from ..controllers.object_report import frame_hysteresis_figure

        quantities = self._checked_quantities()
        figure = (
            frame_hysteresis_figure(
                self._repository, self._case, self._elem_id, quantities=quantities
            )
            if quantities
            else None
        )
        if self._canvas is not None:
            self._figure_layout.removeWidget(self._canvas)
            self._canvas.deleteLater()
            self._canvas = None
        if figure is None:
            return
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self._canvas = FigureCanvasQTAgg(figure)
        self._figure_layout.addWidget(self._canvas)
        self._canvas.draw()
