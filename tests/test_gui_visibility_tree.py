"""Element-visibility checkboxes in the Model Tree (needs the ``[gui]`` extra).

Pins the mirror between the View ▸ Display category toggles and the tree's group
checkboxes: toggling either updates the other, and only the element-category
groups carry a checkbox.
"""

import pytest

pytestmark = pytest.mark.needs_gui


@pytest.fixture()
def demo_window(qapp, monkeypatch, tmp_path):
    """A ``MainWindow`` showing the built-in demo frame."""
    from fea_toolkit.gui.app import _demo_model
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))
    win = MainWindow(model=_demo_model())
    yield win
    win.close()


def _group_index(win, key):
    """The top-level model index of the tree group *key*."""
    row = next(r for r, group in enumerate(win._tree_model._groups) if group.key == key)
    return win._tree_model.index(row, 0)


def test_tree_checkbox_mirrors_the_show_frames_toggle(demo_window):
    """Toggling the display action updates the tree checkbox (and back)."""
    win = demo_window
    assert win._tree_model.group_checked("frame_elements") is True
    win._actions["view.show_frames"].setChecked(False)
    assert win._tree_model.group_checked("frame_elements") is False
    win._actions["view.show_frames"].setChecked(True)
    assert win._tree_model.group_checked("frame_elements") is True


def test_tree_checkbox_toggles_the_show_frames_action(demo_window):
    """Checking/unchecking a tree group toggles the display action.

    The view passes the check state as the raw integer (Qt stores the enum as an
    int in the QVariant), so the test feeds the same ``0``/``2`` integers.
    """
    from qtpy.QtCore import Qt

    win = demo_window
    idx = _group_index(win, "frame_elements")
    assert (
        win._tree_model.setData(idx, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
        is True
    )
    assert win._actions["view.show_frames"].isChecked() is False
    assert (
        win._tree_model.setData(idx, Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
        is True
    )
    assert win._actions["view.show_frames"].isChecked() is True


def test_checkboxes_appear_only_on_visibility_groups(demo_window):
    """Only the element-category groups are checkable; inspection groups are not."""
    from qtpy.QtCore import Qt

    win = demo_window
    assert bool(
        win._tree_model.flags(_group_index(win, "frame_elements")) & Qt.ItemFlag.ItemIsUserCheckable
    )
    assert not bool(
        win._tree_model.flags(_group_index(win, "materials")) & Qt.ItemFlag.ItemIsUserCheckable
    )
