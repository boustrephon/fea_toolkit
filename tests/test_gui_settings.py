"""Tests for the GUI display-settings module (``gui/controllers/settings.py``)."""

import json

import pytest

from fea_toolkit.gui.controllers.settings import (
    DISPLAY_DEFAULTS,
    THEME_DEFAULTS,
    TOOLBAR_STYLES,
    ThemeSettings,
    load_analysis_config,
    load_gui_settings,
    load_opensees_setting,
    load_report_geometry,
    load_report_quantity,
    load_theme_settings,
    load_window_state,
    resolve_display,
    resolve_theme,
    save_analysis_config,
    save_display_settings,
    save_report_geometry,
    save_report_quantity,
    save_window_state,
    theme_stylesheet,
)


def test_defaults_when_the_file_is_missing(tmp_path):
    policy, display, notes = load_gui_settings(tmp_path / "none.json")
    assert display == DISPLAY_DEFAULTS
    assert display.shell_opacity == 0.7
    assert display.shrink == 1.0
    assert display.force_quantity == "M3"
    assert policy.pick_button == "left"
    assert notes == []


def test_display_section_is_applied_and_interaction_keys_still_parse(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(
        json.dumps({"preset": "right_click", "display": {"shrink": 0.9, "shell_opacity": 0.5}})
    )
    policy, display, notes = load_gui_settings(path)
    assert display.shrink == 0.9
    assert display.shell_opacity == 0.5
    assert policy.pick_button == "right"
    # The ``display`` key must not leak into the interaction resolver's notes.
    assert notes == []


def test_opensees_section_is_read_and_does_not_leak_into_interaction_notes(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(
        json.dumps({"preset": "click_drag", "opensees": {"python": "/venv/bin/python"}})
    )
    assert load_opensees_setting(path) == "/venv/bin/python"
    # The ``opensees`` key must not surface as "unknown interaction setting".
    _policy, _display, notes = load_gui_settings(path)
    assert notes == []


def test_opensees_setting_is_none_when_absent_or_malformed(tmp_path):
    assert load_opensees_setting(tmp_path / "missing.json") is None

    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"opensees": {"python": 42}}))
    assert load_opensees_setting(path) is None

    path.write_text(json.dumps({"opensees": "not-an-object"}))
    assert load_opensees_setting(path) is None


def test_theme_defaults_when_missing(tmp_path):
    theme, notes = load_theme_settings(tmp_path / "none.json")
    assert theme == THEME_DEFAULTS
    assert theme.panel_colour == ""
    assert notes == []


def test_theme_section_is_read_and_does_not_leak_into_interaction_notes(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"preset": "click_drag", "theme": {"panel_colour": "#3a3f44"}}))
    theme, notes = load_theme_settings(path)
    assert theme.panel_colour == "#3a3f44"
    assert notes == []
    # The ``theme`` key must not surface as "unknown interaction setting".
    _policy, _display, interaction_notes = load_gui_settings(path)
    assert interaction_notes == []


def test_resolve_theme_rejects_unknown_key_and_non_string_colour():
    theme, notes = resolve_theme({"panel_colour": "grey", "wibble": 1})
    assert theme.panel_colour == "grey"
    assert any("wibble" in note for note in notes)

    theme, notes = resolve_theme({"panel_colour": 42})
    assert theme == THEME_DEFAULTS
    assert any("not a string" in note for note in notes)


def test_theme_stylesheet_is_empty_by_default_and_embeds_the_colour():
    assert theme_stylesheet(ThemeSettings()) == ""
    qss = theme_stylesheet(ThemeSettings(panel_colour="#3a3f44"))
    assert "QDockWidget::title" in qss
    assert "background: #3a3f44" in qss


def test_unknown_display_key_is_reported():
    settings, notes = resolve_display({"shrink": 0.8, "wibble": 1})
    assert settings.shrink == 0.8
    assert any("wibble" in note for note in notes)


def test_bad_numeric_value_falls_back_to_the_default():
    settings, notes = resolve_display({"shrink": "not-a-number"})
    assert settings.shrink == DISPLAY_DEFAULTS.shrink
    assert any("shrink" in note for note in notes)


def test_unknown_force_quantity_falls_back_to_the_default():
    settings, notes = resolve_display({"force_quantity": "NOPE"})
    assert settings.force_quantity == DISPLAY_DEFAULTS.force_quantity
    assert any("force_quantity" in note for note in notes)


def test_a_known_shell_quantity_is_accepted():
    settings, notes = resolve_display({"shell_quantity": "Mx"})
    assert settings.shell_quantity == "Mx"
    assert notes == []


def test_unknown_shell_quantity_falls_back_to_the_default():
    settings, notes = resolve_display({"shell_quantity": "NOPE"})
    assert settings.shell_quantity == DISPLAY_DEFAULTS.shell_quantity
    assert any("shell_quantity" in note for note in notes)


def test_restraint_style_defaults_to_block():
    assert DISPLAY_DEFAULTS.restraint_style == "block"


def test_restraint_style_is_applied():
    settings, notes = resolve_display({"restraint_style": "arrow"})
    assert settings.restraint_style == "arrow"
    assert notes == []


def test_restraint_style_accepts_standard():
    settings, notes = resolve_display({"restraint_style": "standard"})
    assert settings.restraint_style == "standard"
    assert notes == []


def test_unknown_restraint_style_falls_back_to_the_default():
    settings, notes = resolve_display({"restraint_style": "nope"})
    assert settings.restraint_style == DISPLAY_DEFAULTS.restraint_style
    assert any("restraint_style" in note for note in notes)


def test_toolbar_style_defaults_to_icons():
    assert DISPLAY_DEFAULTS.toolbar_style == "icons"


def test_toolbar_style_accepts_text():
    settings, notes = resolve_display({"toolbar_style": "text"})
    assert settings.toolbar_style == "text"
    assert notes == []


def test_unknown_toolbar_style_falls_back_to_the_default():
    settings, notes = resolve_display({"toolbar_style": "labels"})
    assert settings.toolbar_style == DISPLAY_DEFAULTS.toolbar_style
    assert any("toolbar_style" in note for note in notes)


def test_language_defaults_to_english():
    assert DISPLAY_DEFAULTS.language == "en"


def test_language_is_applied():
    settings, notes = resolve_display({"language": "zh-Hans-CN"})
    assert settings.language == "zh-Hans-CN"
    assert notes == []


def test_unknown_language_falls_back_to_the_default():
    settings, notes = resolve_display({"language": "fr"})
    assert settings.language == DISPLAY_DEFAULTS.language
    assert any("language" in note for note in notes)


def test_window_state_round_trips_through_the_settings_file(tmp_path):
    """The ``window`` section (geometry + state hex) survives a write/read."""
    target = tmp_path / "gui.json"
    assert save_window_state(target, "0102", "a0b1c2") == []
    assert load_window_state(target) == {"geometry": "0102", "state": "a0b1c2"}


def test_window_state_does_not_clobber_other_sections(tmp_path):
    """Saving the window section preserves the display section (and vice versa)."""
    target = tmp_path / "gui.json"
    save_display_settings(target, {"shrink": 0.8})
    save_window_state(target, "01", "02")
    assert load_window_state(target) == {"geometry": "01", "state": "02"}
    resolved, _ = resolve_display(json.loads(target.read_text())["display"])
    assert resolved.shrink == 0.8


def test_window_state_is_empty_when_absent(tmp_path):
    assert load_window_state(tmp_path / "missing.json") == {}
    assert TOOLBAR_STYLES == ("icons", "text")


def test_save_window_state_with_invalid_utf8_reports_failure(tmp_path):
    """Invalid UTF-8 returns a failure note and leaves the unreadable file intact."""
    target = tmp_path / "gui.json"
    target.write_bytes(b"\xff\xfe\x00invalid")
    before = target.read_bytes()
    notes = save_window_state(target, "0102", "a0b1c2")
    assert notes  # a failure note, not a silent overwrite
    assert any("could not read" in note for note in notes)
    assert target.read_bytes() == before  # the unreadable file is preserved


def test_show_extruded_defaults_to_false():
    assert DISPLAY_DEFAULTS.show_extruded is False
    assert DISPLAY_DEFAULTS.extruded_detail == "plates"


def test_show_extruded_and_detail_are_applied():
    settings, notes = resolve_display({"show_extruded": True, "extruded_detail": "solid"})
    assert settings.show_extruded is True
    assert settings.extruded_detail == "solid"
    assert notes == []


def test_bad_show_extruded_falls_back_to_the_default():
    settings, notes = resolve_display({"show_extruded": "yes"})
    assert settings.show_extruded is DISPLAY_DEFAULTS.show_extruded
    assert any("show_extruded" in note for note in notes)


def test_visibility_toggles_default_to_shown():
    assert DISPLAY_DEFAULTS.show_nodes is True
    assert DISPLAY_DEFAULTS.show_frames is True
    assert DISPLAY_DEFAULTS.show_shells is True
    assert DISPLAY_DEFAULTS.show_restraints is True


def test_visibility_toggles_are_applied():
    settings, notes = resolve_display(
        {"show_nodes": False, "show_frames": False, "show_shells": False, "show_restraints": False}
    )
    assert settings.show_nodes is False
    assert settings.show_frames is False
    assert settings.show_shells is False
    assert settings.show_restraints is False
    assert notes == []


def test_bad_visibility_toggle_falls_back_to_the_default():
    settings, notes = resolve_display({"show_nodes": "no"})
    assert settings.show_nodes is DISPLAY_DEFAULTS.show_nodes
    assert any("show_nodes" in note for note in notes)


def test_single_view_defaults_to_on():
    assert DISPLAY_DEFAULTS.single_view is True


def test_single_view_is_applied():
    settings, notes = resolve_display({"single_view": False})
    assert settings.single_view is False
    assert notes == []


def test_bad_single_view_falls_back_to_the_default():
    settings, notes = resolve_display({"single_view": "yes"})
    assert settings.single_view is DISPLAY_DEFAULTS.single_view
    assert any("single_view" in note for note in notes)


def test_unknown_extruded_detail_falls_back_to_the_default():
    settings, notes = resolve_display({"extruded_detail": "wireframe"})
    assert settings.extruded_detail == DISPLAY_DEFAULTS.extruded_detail
    assert any("extruded_detail" in note for note in notes)


def test_load_area_style_defaults_to_arrows():
    assert DISPLAY_DEFAULTS.load_area_style == "arrows"
    assert DISPLAY_DEFAULTS.show_load_colours is False


def test_load_area_style_is_applied_and_validated():
    settings, notes = resolve_display({"load_area_style": "extrusion", "show_load_colours": True})
    assert settings.load_area_style == "extrusion"
    assert settings.show_load_colours is True
    assert notes == []

    settings, notes = resolve_display({"load_area_style": "spheres"})
    assert settings.load_area_style == DISPLAY_DEFAULTS.load_area_style
    assert any("load_area_style" in note for note in notes)


def test_show_load_values_defaults_off_and_is_validated():
    assert DISPLAY_DEFAULTS.show_load_values is False

    settings, notes = resolve_display({"show_load_values": True})
    assert settings.show_load_values is True
    assert notes == []

    settings, notes = resolve_display({"show_load_values": "yes"})
    assert settings.show_load_values is DISPLAY_DEFAULTS.show_load_values
    assert any("show_load_values" in note for note in notes)


def test_non_finite_numeric_value_falls_back_to_the_default():
    for value in (float("nan"), float("inf"), float("-inf")):
        settings, notes = resolve_display({"shell_opacity": value})
        assert settings.shell_opacity == DISPLAY_DEFAULTS.shell_opacity
        assert any("shell_opacity" in note for note in notes)


def test_out_of_range_numeric_value_falls_back_to_the_default():
    settings, notes = resolve_display({"shrink": 2.0, "shell_opacity": 0.0})
    assert settings.shrink == DISPLAY_DEFAULTS.shrink
    assert settings.shell_opacity == DISPLAY_DEFAULTS.shell_opacity
    assert any("shrink" in note for note in notes)
    assert any("shell_opacity" in note for note in notes)


def test_non_dict_display_section_is_reported():
    settings, notes = resolve_display(["not", "a", "mapping"])
    assert settings == DISPLAY_DEFAULTS
    assert any("JSON object" in note for note in notes)


def test_report_geometry_round_trips(tmp_path):
    path = tmp_path / "gui.json"
    assert load_report_geometry(path) == ""  # no file → no saved geometry

    assert save_report_geometry(path, "deadbeef") == []
    assert load_report_geometry(path) == "deadbeef"


def test_report_geometry_preserves_other_sections(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"preset": "right_click", "display": {"shrink": 0.9}}))

    assert save_report_geometry(path, "cafe") == []

    data = json.loads(path.read_text())
    assert data["preset"] == "right_click"
    assert data["display"]["shrink"] == 0.9
    assert data["report"]["geometry"] == "cafe"
    # The new section is also stripped from the interaction resolver's view.
    policy, _display, notes = load_gui_settings(path)
    assert policy.pick_button == "right"
    assert notes == []


def test_report_geometry_rejects_a_non_string(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"report": {"geometry": 123}}))
    assert load_report_geometry(path) == ""


def test_report_quantity_round_trips(tmp_path):
    path = tmp_path / "gui.json"
    assert load_report_quantity(path) == ""  # no file → no saved quantity

    assert save_report_quantity(path, "my") == []
    assert load_report_quantity(path) == "my"


def test_report_quantity_preserves_other_sections(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"preset": "right_click", "report": {"geometry": "deadbeef"}}))

    assert save_report_quantity(path, "fx") == []

    data = json.loads(path.read_text())
    assert data["preset"] == "right_click"
    # Saving the quantity must not clobber the saved geometry.
    assert data["report"]["geometry"] == "deadbeef"
    assert data["report"]["quantity"] == "fx"
    # The ``report`` section is still stripped from the interaction resolver's view.
    policy, _display, notes = load_gui_settings(path)
    assert policy.pick_button == "right"
    assert notes == []


def test_report_quantity_rejects_a_non_string(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"report": {"quantity": 42}}))
    assert load_report_quantity(path) == ""


def test_analysis_config_round_trips(tmp_path):
    path = tmp_path / "gui.json"
    assert load_analysis_config(path) == {}  # no file -> no saved config

    assert save_analysis_config(path, {"solver_test_tol": 1e-8, "solver_algorithm": "Newton"}) == []
    assert load_analysis_config(path) == {"solver_test_tol": 1e-8, "solver_algorithm": "Newton"}


def test_analysis_config_preserves_other_sections(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"preset": "right_click", "display": {"shrink": 0.9}}))

    assert save_analysis_config(path, {"solver_test_tol": 1e-8}) == []

    data = json.loads(path.read_text())
    assert data["preset"] == "right_click"
    assert data["display"]["shrink"] == 0.9
    assert data["analysis"]["solver_test_tol"] == 1e-8
    # The new section is also stripped from the interaction resolver's view.
    policy, _display, notes = load_gui_settings(path)
    assert policy.pick_button == "right"
    assert notes == []


def test_analysis_config_rejects_a_non_object(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"analysis": [1, 2, 3]}))
    assert load_analysis_config(path) == {}


def test_save_analysis_config_with_a_malformed_file_reports_failure(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text("{not valid json")
    notes = save_analysis_config(path, {"solver_test_tol": 1e-8})
    assert any("not saved" in note for note in notes)
    # The malformed file is left untouched, not overwritten.
    assert path.read_text() == "{not valid json"


def test_save_display_settings_with_a_malformed_file_reports_failure(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text("{not valid json")
    notes = save_display_settings(path, {"shrink": 0.8})
    assert any("not saved" in note for note in notes)
    # The malformed file is left untouched, not overwritten.
    assert path.read_text() == "{not valid json"


def test_save_display_settings_with_a_non_object_file_reports_failure(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text("[1, 2, 3]")
    notes = save_display_settings(path, {"shrink": 0.8})
    assert any("not saved" in note for note in notes)
    # A valid-but-non-object file is likewise left untouched, not overwritten.
    assert path.read_text() == "[1, 2, 3]"


def test_save_round_trip_preserves_interaction_keys(tmp_path):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"preset": "right_click", "pick_tolerance": 0.004}))
    notes = save_display_settings(path, {"shrink": 0.85, "shell_opacity": 0.6})
    assert notes == []

    data = json.loads(path.read_text())
    assert data["preset"] == "right_click"
    assert data["pick_tolerance"] == 0.004
    assert data["display"]["shrink"] == 0.85

    policy, display, notes = load_gui_settings(path)
    assert display.shrink == 0.85
    assert display.shell_opacity == 0.6
    assert policy.pick_button == "right"
    assert policy.pick_tolerance == 0.004


@pytest.mark.needs_gui
def test_display_settings_round_trip_through_main_window(qapp, monkeypatch, tmp_path):
    """Closing a window persists the knobs; a new window reloads them."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    win = MainWindow()
    win._shell_opacity.setValue(0.42)
    win._shrink.setValue(0.6)
    win.close()  # closeEvent -> _save_display_settings

    data = json.loads((tmp_path / "gui.json").read_text())
    assert data["display"]["shell_opacity"] == pytest.approx(0.42)
    assert data["display"]["shrink"] == pytest.approx(0.6)

    win2 = MainWindow()
    assert win2._display.shell_opacity == pytest.approx(0.42)
    assert win2._display.shrink == pytest.approx(0.6)
    win2.close()


@pytest.mark.needs_gui
def test_apply_display_values_restores_widgets(qapp, monkeypatch, tmp_path):
    """``_apply_display_values`` pushes a saved display dict onto the widgets."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    win = MainWindow()
    win._apply_display_values(
        {
            "shell_opacity": 0.3,
            "shrink": 0.6,
            "deformed_scale": 25.0,
            "force_scale": 35.0,
            "force_quantity": "V2",
            "restraint_style": "arrow",
            "show_extruded": True,
            "extruded_detail": "solid",
            "load_area_style": "extrusion",
            "show_load_colours": True,
            "show_load_values": True,
        }
    )
    assert win._shell_opacity.value() == pytest.approx(0.3)
    assert win._shrink.value() == pytest.approx(0.6)
    assert win._deformed_scale.value() == pytest.approx(25.0)
    assert win._force_scale.value() == pytest.approx(35.0)
    assert win._force_quantity.currentText() == "V2"
    assert win._display.restraint_style == "arrow"
    assert win._restraint_style.currentData() == "arrow"
    assert win._display.show_extruded is True
    assert win._display.extruded_detail == "solid"
    assert win._display.load_area_style == "extrusion"
    assert win._area_style.currentData() == "extrusion"
    assert win._actions["view.show_extruded"].isChecked() is True
    assert win._actions["view.show_load_colours"].isChecked() is True
    assert win._actions["view.show_load_values"].isChecked() is True
    win.close()


@pytest.mark.needs_gui
def test_single_view_config_is_honoured_and_persisted(qapp, monkeypatch, tmp_path):
    """The ``display.single_view`` config starts the layout and round-trips."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))
    (tmp_path / "gui.json").write_text(json.dumps({"display": {"single_view": False}}))

    win = MainWindow()
    assert win._quad.single_view is False  # config starts it in quad view
    win._actions["view.single_view"].setChecked(True)  # user switches to single
    assert win._quad.single_view is True
    win.close()  # closeEvent -> _save_display_settings

    data = json.loads((tmp_path / "gui.json").read_text())
    assert data["display"]["single_view"] is True

    win2 = MainWindow()
    assert win2._display.single_view is True
    assert win2._quad.single_view is True
    win2.close()
