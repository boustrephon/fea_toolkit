"""Seismic-input dialogs — generate/import spectra and ground motions.

The GUI's surface for the :class:`~fea_toolkit.seismic.SeismicInputLibrary`: a
manager dialog listing the session's named spectra and ground-motion records,
plus the three editors behind it — a design-code spectrum generator, an
import-from-record spectrum generator, and a ground-motion file importer.  Each
editor returns a declarative entry that the manager stores in the library; the
``response_spectrum`` step's ``spectrum_source="library"`` then resolves a named
spectrum from that library at run time.

All entry construction is delegated to the Qt-free factories on
:class:`~fea_toolkit.seismic.SpectrumEntry` /
:class:`~fea_toolkit.seismic.GroundMotionEntry`, so the dialogs only collect
parameters and build entries — the data logic is unit-testable without a
running GUI.
"""

from typing import Any, Optional

from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...seismic import GroundMotionEntry, SeismicInputLibrary, SpectrumEntry

__all__ = ["SeismicInputsDialog"]

#: The design codes the generator offers, mapped to their friendly labels.
_CODE_LABELS = {
    "GB50011": "GB 50011 (China)",
    "EC8": "EN 1998-1 (Eurocode 8)",
    "IEC62271-207": "IEC 62271-207 (switchgear)",
}


def _spin(
    value: float, minimum: float = 0.0, maximum: float = 1e9, decimals: int = 4
) -> QDoubleSpinBox:
    """A ``QDoubleSpinBox`` with a sensible default range and precision."""
    box = QDoubleSpinBox()
    box.setRange(minimum, maximum)
    box.setDecimals(decimals)
    box.setValue(value)
    return box


class GenerateSpectrumDialog(QDialog):
    """Collect the parameters of a design-code spectrum and return an entry.

    The parameter form is code-specific: GB 50011 (``alpha_max`` / ``tg`` /
    ``zeta``), EN 1998-1 (``ag_r`` / ``ground_type`` / ``spectrum_type`` / ``q``)
    and IEC 62271-207 (``pga`` / ``zeta``).  Acceleration values are authored in
    SI (m/s²), matching the library's authoring convention.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Generate response spectrum")
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self._form = form
        self._name = QLineEdit("RS1")
        form.addRow("Name", self._name)

        self._code = QComboBox()
        for code, label in _CODE_LABELS.items():
            self._code.addItem(label, code)
        self._code.currentIndexChanged.connect(self._on_code_changed)
        form.addRow("Code", self._code)

        self._alpha_max = _spin(0.16)
        self._tg = _spin(0.35, decimals=3)
        self._zeta_gb = _spin(0.05, minimum=0.01, maximum=0.20)
        self._ag_r = _spin(1.0)
        self._ground_type = QComboBox()
        self._ground_type.addItems(["A", "B", "C", "D", "E"])
        self._spectrum_type = QComboBox()
        self._spectrum_type.addItems(["1", "2"])
        self._q = _spin(1.0, minimum=1.0, decimals=2)
        self._pga = _spin(1.0)
        self._zeta_iec = _spin(0.05, minimum=0.01, maximum=0.20)

        form.addRow("α_max", self._alpha_max)
        form.addRow("Tg (s)", self._tg)
        form.addRow("ζ", self._zeta_gb)
        form.addRow("agR (m/s²)", self._ag_r)
        form.addRow("Ground type", self._ground_type)
        form.addRow("Spectrum type", self._spectrum_type)
        form.addRow("q", self._q)
        form.addRow("PGA (m/s²)", self._pga)
        form.addRow("ζ (IEC)", self._zeta_iec)
        self._description = QLineEdit()
        form.addRow("Description", self._description)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._gb_fields = [self._alpha_max, self._tg, self._zeta_gb]
        self._ec8_fields = [self._ag_r, self._ground_type, self._spectrum_type, self._q]
        self._iec_fields = [self._pga, self._zeta_iec]
        self._on_code_changed()

    def _set_field_visible(self, widget: QWidget, visible: bool) -> None:
        """Show or hide a form row — its label and field together."""
        label = self._form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)
        widget.setVisible(visible)

    def _on_code_changed(self, _index: int = 0) -> None:
        """Show only the fields the selected code reads."""
        code = self._code.currentData()
        for widget in self._gb_fields:
            self._set_field_visible(widget, code == "GB50011")
        for widget in self._ec8_fields:
            self._set_field_visible(widget, code == "EC8")
        for widget in self._iec_fields:
            self._set_field_visible(widget, code == "IEC62271-207")

    def entry(self) -> SpectrumEntry:
        """The :class:`SpectrumEntry` this dialog's fields describe."""
        code = self._code.currentData()
        name = self._name.text().strip() or "RS1"
        description = self._description.text().strip()
        if code == "GB50011":
            params = {
                "alpha_max": self._alpha_max.value(),
                "tg": self._tg.value(),
                "zeta": self._zeta_gb.value(),
            }
        elif code == "EC8":
            params = {
                "ag_r": self._ag_r.value(),
                "ground_type": self._ground_type.currentText(),
                "spectrum_type": int(self._spectrum_type.currentText()),
                "q": self._q.value(),
            }
        else:
            params = {"pga": self._pga.value(), "zeta": self._zeta_iec.value()}
        return SpectrumEntry.from_code(name, code, params, description=description)

    @staticmethod
    def get_request(parent: Optional[QWidget] = None) -> Optional[SpectrumEntry]:
        """Run the dialog modally and return the entry, or ``None``."""
        dialog = GenerateSpectrumDialog(parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.entry()


class RecordSpectrumDialog(QDialog):
    """Derive a response spectrum from a named ground-motion record."""

    def __init__(self, records: list, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Spectrum from ground motion")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._name = QLineEdit("RS-record")
        form.addRow("Name", self._name)
        self._record = QComboBox()
        self._record.addItems(records)
        form.addRow("Record", self._record)
        self._zeta = _spin(0.05, minimum=0.01, maximum=0.20)
        form.addRow("ζ", self._zeta)
        self._description = QLineEdit()
        form.addRow("Description", self._description)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def entry(self) -> SpectrumEntry:
        """The record-derived :class:`SpectrumEntry`."""
        return SpectrumEntry.from_record(
            self._name.text().strip() or "RS-record",
            self._record.currentText(),
            zeta=self._zeta.value(),
            description=self._description.text().strip(),
        )

    @staticmethod
    def get_request(records: list, parent: Optional[QWidget] = None) -> Optional[SpectrumEntry]:
        """Run the dialog modally and return the entry, or ``None``."""
        dialog = RecordSpectrumDialog(records, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.entry()


class SpectrumImportDialog(QDialog):
    """Import a response spectrum from a PEER or generic CSV/text file.

    The unit is auto-detected (a PEER ``AA`` column is in g; a CSV may carry a
    ``UNITS OF`` line, else g), but the dropdown overrides it.
    """

    _UNIT_OPTIONS = (
        ("Auto-detect (g default)", None),
        ("g", "g"),
        ("m/s²", "m/s2"),
        ("cm/s²", "cm/s2"),
        ("in/s²", "in/s2"),
        ("ft/s²", "ft/s2"),
        ("model (as authored)", "model"),
    )

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Import spectrum")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._name = QLineEdit("RS-import")
        form.addRow("Name", self._name)

        path_row = QHBoxLayout()
        self._path = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._on_browse)
        path_row.addWidget(self._path, 1)
        path_row.addWidget(browse)
        form.addRow("File", path_row)

        self._unit = QComboBox()
        for label, token in self._UNIT_OPTIONS:
            self._unit.addItem(label, token)
        form.addRow("Units", self._unit)

        self._column = QSpinBox()
        self._column.setRange(1, 20)
        self._column.setValue(1)
        self._column.setToolTip(
            "1-based spectral-acceleration column to read (1 = first value after "
            "the period; higher values select a further direction/component)."
        )
        form.addRow("Sa column", self._column)

        self._description = QLineEdit()
        form.addRow("Description", self._description)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import spectrum",
            "",
            "Response spectra (*.050 *.020 *.000 *.csv *.txt);;All files (*)",
        )
        if path:
            self._path.setText(path)

    def entry(self) -> SpectrumEntry:
        """The :class:`SpectrumEntry` this dialog's fields describe."""
        return SpectrumEntry.from_file(
            self._name.text().strip() or "RS-import",
            self._path.text().strip(),
            unit=self._unit.currentData(),
            column=self._column.value(),
            description=self._description.text().strip(),
        )

    @staticmethod
    def get_request(parent: Optional[QWidget] = None) -> Optional[SpectrumEntry]:
        """Run the dialog modally and return the entry, or ``None``."""
        dialog = SpectrumImportDialog(parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.entry()


class ImportGroundMotionDialog(QDialog):
    """Pick a ground-motion file and its processing options."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Import ground motion")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._name = QLineEdit("GM1")
        form.addRow("Name", self._name)

        path_row = QHBoxLayout()
        self._path = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._on_browse)
        path_row.addWidget(self._path, 1)
        path_row.addWidget(browse)
        form.addRow("File", path_row)

        self._baseline = QCheckBox("Baseline-correct on read")
        form.addRow("", self._baseline)
        self._scale = _spin(1.0, minimum=0.0)
        form.addRow("Amplitude scale", self._scale)
        self._use_pga = QCheckBox("Scale to target PGA (m/s²)")
        self._pga = _spin(1.0)
        form.addRow("", self._use_pga)
        form.addRow("Target PGA", self._pga)
        self._description = QLineEdit()
        form.addRow("Description", self._description)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import ground motion",
            "",
            "Ground-motion records (*.at2 *.AT2 *.smc *.csv *.txt);;All files (*)",
        )
        if path:
            self._path.setText(path)

    def entry(self) -> GroundMotionEntry:
        """The :class:`GroundMotionEntry` these fields describe."""
        return GroundMotionEntry.from_file(
            self._name.text().strip() or "GM1",
            self._path.text().strip(),
            baseline=self._baseline.isChecked(),
            scale=self._scale.value(),
            target_pga=self._pga.value() if self._use_pga.isChecked() else None,
            description=self._description.text().strip(),
        )

    @staticmethod
    def get_request(parent: Optional[QWidget] = None) -> Optional[GroundMotionEntry]:
        """Run the dialog modally and return the entry, or ``None``."""
        dialog = ImportGroundMotionDialog(parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.entry()


class SeismicInputsDialog(QDialog):
    """Manage the session's :class:`~fea_toolkit.seismic.SeismicInputLibrary`.

    Lists the named spectra and ground-motion records side by side, with buttons
    to generate/import new entries, remove a selection, and see a one-line
    summary of the selected entry.
    """

    def __init__(self, library: SeismicInputLibrary, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._library = library
        self.setWindowTitle("Seismic inputs")
        layout = QVBoxLayout(self)

        row = QHBoxLayout()

        spectra_col = QVBoxLayout()
        spectra_col.addWidget(QLabel("Spectra"))
        self._spectra = QListWidget()
        spectra_col.addWidget(self._spectra, 1)
        spectra_buttons = QHBoxLayout()
        add_code = QPushButton("Add code…")
        add_code.clicked.connect(self._on_add_code)
        from_record = QPushButton("From record…")
        from_record.clicked.connect(self._on_from_record)
        import_spec = QPushButton("Import…")
        import_spec.clicked.connect(self._on_import_spectrum)
        spectra_buttons.addWidget(add_code)
        spectra_buttons.addWidget(from_record)
        spectra_buttons.addWidget(import_spec)
        spectra_col.addLayout(spectra_buttons)
        row.addLayout(spectra_col, 1)

        records_col = QVBoxLayout()
        records_col.addWidget(QLabel("Ground motions"))
        self._records = QListWidget()
        records_col.addWidget(self._records, 1)
        add_record = QPushButton("Add ground motion…")
        add_record.clicked.connect(self._on_add_record)
        records_col.addWidget(add_record)
        row.addLayout(records_col, 1)

        layout.addLayout(row)

        bottom = QHBoxLayout()
        remove = QPushButton("Remove")
        remove.clicked.connect(self._on_remove)
        self._preview = QLabel("")
        self._preview.setWordWrap(True)
        bottom.addWidget(remove)
        bottom.addWidget(self._preview, 1)
        layout.addLayout(bottom)

        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close)

        self._spectra.currentItemChanged.connect(self._on_selection_changed)
        self._records.currentItemChanged.connect(self._on_selection_changed)
        self._refresh()

    def _refresh(self) -> None:
        """Re-list the library's spectra and records."""
        self._spectra.clear()
        self._records.clear()
        for name in self._library.list_spectra():
            self._spectra.addItem(name)
        for name in self._library.list_records():
            self._records.addItem(name)
        self._preview.setText("")

    def _on_add_code(self) -> None:
        entry = GenerateSpectrumDialog.get_request(self)
        if entry is not None:
            self._library.add_spectrum(entry)
            self._refresh()

    def _on_from_record(self) -> None:
        records = self._library.list_records()
        if not records:
            return
        entry = RecordSpectrumDialog.get_request(records, self)
        if entry is not None:
            self._library.add_spectrum(entry)
            self._refresh()

    def _on_import_spectrum(self) -> None:
        entry = SpectrumImportDialog.get_request(self)
        if entry is not None:
            self._library.add_spectrum(entry)
            self._refresh()

    def _on_add_record(self) -> None:
        entry = ImportGroundMotionDialog.get_request(self)
        if entry is not None:
            self._library.add_record(entry)
            self._refresh()

    def _on_remove(self) -> None:
        if self._spectra.currentItem() is not None:
            self._library.remove_spectrum(self._spectra.currentItem().text())
        elif self._records.currentItem() is not None:
            self._library.remove_record(self._records.currentItem().text())
        self._refresh()

    def _on_selection_changed(self, current: Any, _previous: Any) -> None:
        """Keep one list's selection at a time, driving remove and preview.

        Selecting an entry in one list clears the other list's current item (its
        signal is blocked so this does not recurse), so :meth:`_on_remove` and
        :meth:`_preview_text` — which both read ``currentItem()`` — always act on
        the list the user last touched.
        """
        if current is not None:
            if self.sender() is self._spectra:
                self._records.blockSignals(True)
                self._records.setCurrentItem(None)
                self._records.blockSignals(False)
            elif self.sender() is self._records:
                self._spectra.blockSignals(True)
                self._spectra.setCurrentItem(None)
                self._spectra.blockSignals(False)
        self._preview.setText(self._preview_text())

    def _preview_text(self) -> str:
        """A one-line summary of the selected entry (no file I/O for records)."""
        spec_item = self._spectra.currentItem()
        if spec_item is not None:
            name = spec_item.text()
            entry = self._library.get_spectrum(name)
            if entry.kind == "arrays":
                peak = max((abs(v) for v in entry.Sa), default=0.0)
                return f"{name}: imported arrays — {len(entry.T)} points, peak Sa ≈ {peak:.3g}"
            if entry.kind == "record":
                return f"{name}: from record {entry.record!r} (ζ={entry.zeta})"
            return f"{name}: {entry.code} {entry.description or ''}".strip()
        record_item = self._records.currentItem()
        if record_item is not None:
            name = record_item.text()
            entry = self._library.get_record(name)
            return f"{name}: {entry.path} {entry.description or ''}".strip()
        return ""

    @staticmethod
    def open(library: SeismicInputLibrary, parent: Optional[QWidget] = None) -> None:
        """Open the manager dialog modally against *library*."""
        dialog = SeismicInputsDialog(library, parent)
        dialog.exec()
