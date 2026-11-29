"""Qt tests for the seismic-input dialogs.

Gated by ``needs_gui`` — the dialogs are Qt.  They are self-contained (no model
or file reference), so they are driven directly here; the modal file-picker and
the matplotlib preview are not exercised.
"""

import pytest

pytestmark = pytest.mark.needs_gui


def test_generate_spectrum_dialog_builds_gb50011_entry(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import GenerateSpectrumDialog

    dialog = GenerateSpectrumDialog()
    dialog._name.setText("rare")
    dialog._alpha_max.setValue(0.5)
    dialog._tg.setValue(0.35)
    entry = dialog.entry()
    assert entry.name == "rare"
    assert entry.kind == "code"
    assert entry.code == "GB50011"
    assert entry.params == {"alpha_max": 0.5, "tg": 0.35, "zeta": 0.05}


def test_generate_spectrum_dialog_builds_iec_entry(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import GenerateSpectrumDialog

    dialog = GenerateSpectrumDialog()
    dialog._code.setCurrentIndex(2)  # IEC 62271-207
    dialog._pga.setValue(1.2)
    entry = dialog.entry()
    assert entry.code == "IEC62271-207"
    assert entry.params["pga"] == pytest.approx(1.2)


def test_import_ground_motion_dialog_builds_entry(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import ImportGroundMotionDialog

    dialog = ImportGroundMotionDialog()
    dialog._name.setText("gm")
    dialog._path.setText("/tmp/rec.at2")
    dialog._baseline.setChecked(True)
    dialog._scale.setValue(1.5)
    entry = dialog.entry()
    assert entry.name == "gm"
    assert entry.kind == "file"
    assert entry.format == ".at2"
    assert entry.baseline is True
    assert entry.scale == pytest.approx(1.5)
    assert entry.target_pga is None


def test_record_spectrum_dialog_builds_entry(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import RecordSpectrumDialog

    dialog = RecordSpectrumDialog(["gm1", "gm2"])
    dialog._name.setText("rs")
    dialog._record.setCurrentText("gm2")
    dialog._zeta.setValue(0.03)
    entry = dialog.entry()
    assert entry.kind == "record"
    assert entry.record == "gm2"
    assert entry.zeta == pytest.approx(0.03)


def test_seismic_inputs_dialog_lists_library_entries(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import SeismicInputsDialog
    from fea_toolkit.seismic import GroundMotionEntry, SeismicInputLibrary, SpectrumEntry

    library = SeismicInputLibrary()
    library.add_spectrum(SpectrumEntry.from_code("rare", "GB50011", {"alpha_max": 0.5, "tg": 0.35}))
    library.add_record(GroundMotionEntry.from_file("gm", "/tmp/x.at2"))

    dialog = SeismicInputsDialog(library)
    assert dialog._spectra.count() == 1
    assert dialog._records.count() == 1
    assert dialog._spectra.item(0).text() == "rare"
    assert dialog._records.item(0).text() == "gm"
    dialog.close()


def test_step_dialog_spectrum_dropdown_lists_library(qapp):
    from qtpy.QtWidgets import QComboBox

    from fea_toolkit.gui.views.step_dialog import StepDialog
    from fea_toolkit.seismic import SeismicInputLibrary, SpectrumEntry
    from fea_toolkit.workflow import Step

    library = SeismicInputLibrary()
    library.add_spectrum(SpectrumEntry.from_code("rare", "GB50011", {"alpha_max": 0.5, "tg": 0.35}))
    dialog = StepDialog(Step(verb="response_spectrum"), seismic_inputs=library)
    widget = dialog._widgets["spectrum"]
    assert isinstance(widget, QComboBox)
    assert [widget.itemText(i) for i in range(widget.count())] == ["rare"]
    dialog.close()


def test_step_dialog_visibility_follows_spectrum_source(qapp):
    from fea_toolkit.gui.views.step_dialog import StepDialog
    from fea_toolkit.seismic import SeismicInputLibrary, SpectrumEntry
    from fea_toolkit.workflow import Step

    library = SeismicInputLibrary()
    library.add_spectrum(SpectrumEntry.from_code("rare", "GB50011", {"alpha_max": 0.5, "tg": 0.35}))
    dialog = StepDialog(Step(verb="response_spectrum"), seismic_inputs=library)

    # "explicit": the spectrum name field is hidden, the T_spec/Sa_spec pair shown.
    assert dialog._widgets["spectrum_source"].currentText() == "explicit"
    assert dialog._widgets["spectrum"].isHidden() is True
    assert dialog._widgets["T_spec"].isHidden() is False
    assert dialog._widgets["Sa_spec"].isHidden() is False

    # "library": the spectrum name field is shown, the explicit pair hidden.
    dialog._widgets["spectrum_source"].setCurrentText("library")
    assert dialog._widgets["spectrum"].isHidden() is False
    assert dialog._widgets["T_spec"].isHidden() is True
    assert dialog._widgets["Sa_spec"].isHidden() is True
    dialog.close()


def test_step_dialog_hides_modal_case_in_preset(qapp):
    from fea_toolkit.gui.views.step_dialog import StepDialog
    from fea_toolkit.workflow import Step

    dialog = StepDialog(Step(verb="response_spectrum"), hidden_params={"modal_case"})
    assert "modal_case" not in dialog._widgets
    dialog.close()


def test_generate_dialog_hides_non_selected_code_fields(qapp):
    from fea_toolkit.gui.views.seismic_inputs_dialog import GenerateSpectrumDialog

    dialog = GenerateSpectrumDialog()
    # Default is GB 50011 (index 0): the EC8/IEC fields are hidden (label + field).
    assert dialog._alpha_max.isHidden() is False
    assert dialog._ag_r.isHidden() is True
    assert dialog._pga.isHidden() is True

    dialog._code.setCurrentIndex(2)  # IEC 62271-207
    assert dialog._pga.isHidden() is False
    assert dialog._alpha_max.isHidden() is True
    dialog.close()


def test_spectrum_import_dialog_builds_entry(qapp, tmp_path):
    from fea_toolkit.gui.views.seismic_inputs_dialog import SpectrumImportDialog

    path = tmp_path / "spec.txt"
    path.write_text("0.0, 0.3\n1.0, 0.2\n")
    dialog = SpectrumImportDialog()
    dialog._name.setText("spec")
    dialog._path.setText(str(path))
    dialog._unit.setCurrentIndex(0)  # auto-detect → g
    entry = dialog.entry()
    assert entry.name == "spec"
    assert entry.kind == "arrays"
    assert entry.unit == "g"
    dialog.close()
