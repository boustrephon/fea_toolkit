"""**File ▸ Export S2K…** — writing the parsed model to a SAP2000 ``.s2k`` export.

Qt-dependent (``needs_gui``).  The action writes ``store.raw()`` — the parsed
``SAPModelData``, not the OpenSees-oriented split/meshed topology — through
:func:`fea_toolkit.io.s2k_writer.write_s2k`, so a saved file reopens with
``load_model_data``.  Because it needs only the parsed model (no preprocessing),
the action is live as soon as a model is open.
"""

import pytest

pytestmark = pytest.mark.needs_gui


def _model():
    """A small sample model."""
    from examples.sample_model import make_sample_model

    return make_sample_model()


@pytest.fixture()
def window(qapp, monkeypatch, tmp_path):
    """A ``MainWindow`` showing the sample model."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    win = MainWindow(model=_model())
    win.resize(900, 700)
    win.show()
    try:
        yield win
    finally:
        try:
            win.close()
        finally:
            import openseespy.opensees as ops

            ops.wipe()


def _patch_dialog(monkeypatch, target):
    """Return *target* from ``QFileDialog.getSaveFileName``."""
    from qtpy.QtWidgets import QFileDialog

    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **k: (str(target), "SAP2000 text export (*.s2k *.$2k)")),
    )


def test_export_s2k_is_enabled_while_a_model_is_open(window):
    """The action needs only a parsed model, so it is live on open (no mesh)."""
    assert window._actions["file.export_s2k"].isEnabled() is True


def test_export_s2k_writes_a_round_trippable_file(window, tmp_path, monkeypatch):
    from fea_toolkit.io import load_model_data

    target = tmp_path / "exported.s2k"
    _patch_dialog(monkeypatch, target)
    window._on_export_s2k()

    assert target.exists()
    assert load_model_data(str(target)) is not None
    assert "Exported S2K to" in window._message_log.toPlainText()


def test_export_s2k_without_a_model_warns_and_writes_nothing(window, tmp_path, monkeypatch):
    target = tmp_path / "nothing.s2k"
    _patch_dialog(monkeypatch, target)
    window._session.reset()
    window._on_export_s2k()

    assert not target.exists()
    assert "needs a loaded model" in window._message_log.toPlainText()
