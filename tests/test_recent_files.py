"""The ``recent`` settings section — ``File ▸ Open Recent``'s retained paths."""

import json

from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
from fea_toolkit.gui.controllers.recent_files import (
    DEFAULT_RECENT_COUNT,
    RecentFiles,
    load_recent_files,
    remember_path,
    resolve_recent,
    save_recent_files,
)


def test_remember_path_promotes_to_front_and_caps():
    recent = RecentFiles(count=3, paths=["b", "a"])
    assert remember_path(recent, "a").paths == ["a", "b"]
    assert remember_path(recent, "c").paths == ["c", "b", "a"]  # dropped the 4th


def test_remember_path_ignores_blank():
    recent = RecentFiles(count=3, paths=["a"])
    assert remember_path(recent, "   ").paths == ["a"]


def test_resolve_recent_missing_section_uses_defaults():
    recent, notes = resolve_recent(None)
    assert recent.count == DEFAULT_RECENT_COUNT
    assert recent.paths == []
    assert notes == []


def test_resolve_recent_clamps_count_and_trims_paths():
    recent, notes = resolve_recent({"count": 500, "paths": ["a", "b", "c"]})
    assert recent.count == 50
    assert recent.paths == ["a", "b", "c"]
    assert notes == []


def test_resolve_recent_rejects_bad_values():
    recent, notes = resolve_recent({"count": "eight", "paths": "not-a-list"})
    assert recent.count == DEFAULT_RECENT_COUNT
    assert recent.paths == []
    assert any("count" in note for note in notes)
    assert any("paths" in note for note in notes)


def test_save_and_load_round_trip_preserves_other_sections(monkeypatch, tmp_path):
    path = tmp_path / "gui.json"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(path))
    path.write_text(json.dumps({"preset": "click_drag", "display": {"shrink": 0.9}}))

    assert save_recent_files(RecentFiles(count=4, paths=["/a", "/b"])) == []
    data = json.loads(path.read_text())
    assert data["recent"] == {"count": 4, "paths": ["/a", "/b"]}
    assert data["preset"] == "click_drag"  # untouched
    assert data["display"] == {"shrink": 0.9}  # untouched

    recent, notes = load_recent_files()
    assert recent.count == 4
    assert recent.paths == ["/a", "/b"]
    assert notes == []


def test_load_missing_file_uses_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    recent, notes = load_recent_files()
    assert recent == RecentFiles()
    assert notes == []


def test_load_gui_settings_strips_the_recent_section(monkeypatch, tmp_path):
    """``load_gui_settings`` must not report ``recent`` as an unknown key."""
    from fea_toolkit.gui.controllers.settings import load_gui_settings

    path = tmp_path / "gui.json"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(path))
    path.write_text(json.dumps({"preset": "click_drag", "recent": {"count": 3, "paths": ["/x"]}}))

    policy, _display, notes = load_gui_settings()
    assert policy.preset == "click_drag"
    assert not any("recent" in note for note in notes)
