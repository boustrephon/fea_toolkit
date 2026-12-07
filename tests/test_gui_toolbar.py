"""Toolbar-icon and dock-maximise behaviour (needs the ``[gui]`` extra).

Covers the packaged-icon lookup, the icon/``text`` toolbar-style toggle, the
maximise/restore dock toggle with its View ▸ Panels companion, and the
window-state (geometry + dock layout) persistence round-trip.
"""

import pytest

pytestmark = pytest.mark.needs_gui


@pytest.fixture()
def window(qapp, monkeypatch, tmp_path):
    """A ``MainWindow`` showing the sample model, its config file pinned."""
    from examples.sample_model import make_sample_model
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))
    win = MainWindow(model=make_sample_model())
    yield win
    win.close()


def test_every_packaged_icon_loads():
    """Every SVG in the icon map produces a non-null ``QIcon``."""
    from fea_toolkit.gui.icons import FILES, icon

    assert len(FILES) == 25
    for name in FILES:
        assert not icon(name).isNull(), f"{name!r} did not load"


def test_toolbar_actions_carry_icons(window):
    """The mapped actions (and the two-state toggles) have non-null icons."""
    from fea_toolkit.gui.main_window import _ACTION_ICONS

    for key in _ACTION_ICONS:
        assert not window._actions[key].icon().isNull(), key
    assert not window._actions["view.single_view"].icon().isNull()
    assert not window._actions["view.maximise_view"].icon().isNull()


def test_toolbars_default_to_icon_only(window):
    """Icon-only is the default toolbar style."""
    from qtpy.QtCore import Qt

    assert window._toolbar_main.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert window._toolbar_view.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_toolbar_text_toggle_switches_to_text(window):
    """View ▸ Toolbar text flips both toolbars to text labels."""
    from qtpy.QtCore import Qt

    window._actions["view.toolbar_text"].setChecked(True)
    assert window._toolbar_main.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly
    assert window._toolbar_view.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly
    # Run and Stop carry icons now, so in icon mode they follow the toolbar.
    window._actions["view.toolbar_text"].setChecked(False)
    run_btn = window._toolbar_main.widgetForAction(window._actions["analysis.run"])
    assert not window._actions["analysis.run"].icon().isNull()
    assert run_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_maximise_view_hides_and_restores_the_panels(window):
    """The maximise toggle hides every panel, and restore brings them back."""
    action = window._actions["view.maximise_view"]
    docks = window._panel_docks()
    assert docks, "no panel docks found"
    assert all(not d.isHidden() for d in docks)

    action.setChecked(True)
    assert all(d.isHidden() for d in docks)

    action.setChecked(False)
    assert all(not d.isHidden() for d in docks)


def test_closing_every_panel_individually_still_restores(window):
    """Closing each panel by hand (not via maximise) still restores on un-toggle.

    With no pre-maximise snapshot (``_panels_visible_before`` empty), a restore
    must fall back to showing every panel rather than leaving them all hidden.
    """
    action = window._actions["view.maximise_view"]
    docks = window._panel_docks()
    for dock in docks:
        dock.setVisible(False)
    # Every panel hidden by hand makes the toggle read "maximised"…
    assert action.isChecked()
    # …but toggling it off restores the panels (fallback: show all).
    action.setChecked(False)
    assert all(not d.isHidden() for d in docks)


def test_restore_uses_fallback_after_a_consumed_snapshot(window):
    """A consumed pre-maximise snapshot must not steer a later restore.

    Sequence: only the Model panels open, maximise + restore (consuming the
    snapshot), open the Recipe panel, close every panel individually, then
    restore.  The final restore must fall back to showing *every* panel — the
    snapshot was consumed on the first restore — not resurrect the pre-maximise
    subset (which would leave the Recipe panel hidden).  A subsequent explicit
    maximise still captures the then-visible panels.
    """
    action = window._actions["view.maximise_view"]
    docks = window._panel_docks()
    recipe = window._recipe_controller._dock

    # Only the Model panels are open — the Recipe panel is not yet shown.
    recipe.setVisible(False)

    # Maximise, then restore: the snapshot is consumed on restore.
    action.setChecked(True)
    assert all(d.isHidden() for d in docks)
    action.setChecked(False)
    assert recipe.isHidden()  # it was hidden before maximising
    assert all(not d.isHidden() for d in docks if d is not recipe)

    # Open the Recipe panel, then close every panel individually.
    recipe.setVisible(True)
    assert all(not d.isHidden() for d in docks)
    for dock in docks:
        dock.setVisible(False)
    assert action.isChecked()  # every panel hidden reads as "maximised"

    # Restore: the consumed snapshot means the fallback shows every panel.
    action.setChecked(False)
    assert all(not d.isHidden() for d in docks)

    # A subsequent explicit maximise still captures the currently visible panels.
    action.setChecked(True)
    assert all(d.isHidden() for d in docks)
    action.setChecked(False)
    assert all(not d.isHidden() for d in docks)


def test_view_panels_menu_lists_every_panel(window):
    """View ▸ Panels holds one toggle per panel dock."""
    menus = [
        a for a in window._view_menu.actions() if a.menu() is not None and a.text() == "Panels"
    ]
    assert len(menus) == 1
    titles = [a.text() for a in menus[0].menu().actions()]
    assert titles == [d.windowTitle() for d in window._panel_docks()]


def test_language_selector_switches_live(window):
    """The config-dialog language combo re-translates the actions and docks."""
    combo = window._language
    assert combo.count() == 5  # en, es, ar, zh-Hant-HK, zh-Hans-CN

    combo.setCurrentIndex(combo.findData("zh-Hans-CN"))
    assert window._actions["file.open"].text() == "打开"
    assert window._tree_dock.windowTitle() == "模型"

    combo.setCurrentIndex(combo.findData("es"))
    assert window._actions["file.open"].text() == "Abrir"
    assert window._tree_dock.windowTitle() == "Modelo"

    combo.setCurrentIndex(combo.findData("en"))
    assert window._actions["file.open"].text() == "Open"


def test_standalone_button_tooltips_retranslate(window):
    """The Visibility and Settings buttons re-translate their tooltips, not just labels."""
    combo = window._language
    combo.setCurrentIndex(combo.findData("zh-Hans-CN"))
    assert window._config_button.toolTip() == "显示设置：比例、量、荷载来源、样式"
    assert window._visibility_button.toolTip() == "显示或隐藏节点标记、框架、壳与支承"
    combo.setCurrentIndex(combo.findData("en"))
    assert (
        window._config_button.toolTip()
        == "Display settings: scales, quantities, load source, styles"
    )
    assert (
        window._visibility_button.toolTip()
        == "Show or hide node markers, frames, shells and restraints"
    )


def test_language_switch_flips_layout_direction(window):
    """Switching to Arabic flips the application to right-to-left layout."""
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication

    combo = window._language
    combo.setCurrentIndex(combo.findData("ar"))
    assert QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert window.isRightToLeft()

    combo.setCurrentIndex(combo.findData("en"))
    assert QApplication.layoutDirection() == Qt.LayoutDirection.LeftToRight
    assert not window.isRightToLeft()


def test_window_state_round_trips_dock_visibility(qapp, monkeypatch, tmp_path):
    """A hidden panel (via maximise) is still hidden after a reopen."""
    from examples.sample_model import make_sample_model
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    win1 = MainWindow(model=make_sample_model())
    win1._actions["view.maximise_view"].setChecked(True)
    assert all(d.isHidden() for d in win1._panel_docks())
    win1.close()

    win2 = MainWindow(model=make_sample_model())
    try:
        assert all(d.isHidden() for d in win2._panel_docks())
        assert win2._actions["view.maximise_view"].isChecked()
    finally:
        win2.close()


def test_maximised_reopen_restores_the_pre_maximise_layout(qapp, monkeypatch, tmp_path):
    """Reopening a maximised window keeps its pre-maximise panels for unmaximise."""
    from examples.sample_model import make_sample_model
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    win1 = MainWindow(model=make_sample_model())
    docks = win1._panel_docks()
    assert all(not d.isHidden() for d in docks)
    win1._actions["view.maximise_view"].setChecked(True)  # maximise
    assert all(d.isHidden() for d in docks)
    win1.close()

    win2 = MainWindow(model=make_sample_model())
    try:
        assert all(d.isHidden() for d in win2._panel_docks())
        assert win2._actions["view.maximise_view"].isChecked()
        # Unmaximise restores the panels that were visible before maximising.
        win2._actions["view.maximise_view"].setChecked(False)
        assert all(not d.isHidden() for d in win2._panel_docks())
    finally:
        win2.close()
