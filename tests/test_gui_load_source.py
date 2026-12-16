"""Load-source combo default and its Model Tree mirroring (needs the ``[gui]`` extra).

Pins the two behaviours behind the load-display quirk fix: the load-source combo
defaults to the first case (not "All loads"), and selecting a load pattern / case
in the Model Tree mirrors into the combo.
"""

import pytest

pytestmark = pytest.mark.needs_gui


@pytest.fixture()
def demo_window(qapp, monkeypatch, tmp_path):
    """A ``MainWindow`` showing the built-in demo frame (three load cases)."""
    from fea_toolkit.gui.app import _demo_model
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))
    win = MainWindow(model=_demo_model())
    yield win
    win.close()


def _show_loads(win) -> None:
    """Turn on **Show loads** (populates the load-source combo and re-renders)."""
    win._actions["view.show_loads"].setChecked(True)


def test_load_source_defaults_to_the_first_case_not_all_loads(demo_window):
    """The combo lists every source under a leading "All loads", but selects the first."""
    from fea_toolkit.gui.main_window import _ALL_LOADS_DATA

    _show_loads(demo_window)
    assert demo_window._load_source.count() >= 2
    assert demo_window._load_source.currentData() != _ALL_LOADS_DATA
    assert demo_window._load_source.currentData() == "POINT"  # first case in model order


def test_selecting_a_load_case_in_the_tree_sets_the_load_source(demo_window):
    _show_loads(demo_window)
    demo_window._select_entity_in_tree("load_cases", "JOINT")
    assert demo_window._display.load_source == "JOINT"
    assert demo_window._load_source.currentData() == "JOINT"


def test_selecting_a_load_pattern_in_the_tree_sets_the_load_source(demo_window):
    _show_loads(demo_window)
    demo_window._select_entity_in_tree("load_patterns", "UDL")
    assert demo_window._display.load_source == "UDL"
    assert demo_window._load_source.currentData() == "UDL"
