"""The named-selection GUI surface (Model ▸ Name selection…, Selections tree group)."""

import pytest

pytestmark = pytest.mark.needs_gui


def _model():
    from examples.sample_model import make_sample_model

    return make_sample_model()


@pytest.fixture()
def window(qapp, monkeypatch, tmp_path):
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    win = MainWindow(model=_model())
    win.resize(900, 700)
    win.show()
    try:
        yield win
    finally:
        win.close()


def test_name_selection_action_is_live(window):
    action = window._actions["model.selections"]
    assert action.isEnabled()
    assert action.text() == "Name selection\u2026"


def test_name_selection_stores_and_rebuilds_the_tree(window, monkeypatch):
    from qtpy.QtWidgets import QInputDialog

    replies = iter([("core", True), ("section=COL", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(replies))

    window._on_name_selection()

    assert "core" in window._session.named_selections
    assert window._session.named_selections["core"].selection.to_string() == "section=COL"
    assert "Named selection 'core'" in window._message_log.toPlainText()


def test_build_groups_includes_and_omits_a_selections_group():
    from fea_toolkit.gui.models.model_index import build_groups
    from fea_toolkit.io.model_store import InMemoryModelStore
    from fea_toolkit.model.named_selection import NamedSelection

    named = {"core": NamedSelection(name="core")}
    groups = build_groups(InMemoryModelStore(_model()), selections=named)
    assert any(group.key == "selections" and group.label == "Selections" for group in groups)

    groups = build_groups(InMemoryModelStore(_model()), selections={})
    assert not any(group.key == "selections" for group in groups)


def test_name_selection_uses_the_viewport_pick_when_chosen(window, monkeypatch):
    """A current viewport/tree selection becomes the named selection's ids."""
    from qtpy.QtWidgets import QInputDialog, QMessageBox

    frames, _shells, _nodes = window._viewer.geometry()
    window._select_entity_in_tree("frame_elements", frames[0].elem_id)

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("core", True))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    window._on_name_selection()

    assert "core" in window._session.named_selections
    named = window._session.named_selections["core"]
    # The pick's element type qualifies the id so a same-id area cannot collide.
    assert named.element_ids == [f"Frame:{frames[0].elem_id}"]
    assert named.node_ids == []
    assert named.selection.to_string() == ""  # a pick carries ids, not criteria


def test_named_selection_scope_resolves_picks_and_criteria(window):
    """A named selection expands into (frames, areas, nodes, links) id sets."""
    from fea_toolkit.model.named_selection import NamedSelection
    from fea_toolkit.model.selection import Selection

    frame_id = next(iter(window._model.frame_elements))
    node_id = next(iter(window._model.nodes))

    picks = NamedSelection(
        name="picks",
        selection=Selection(),
        element_ids=[f"Frame:{frame_id}"],
        node_ids=[node_id],
    )
    window._session.named_selections["picks"] = picks
    frames, areas, nodes, links = window._named_selection_scope(picks)
    assert frames == {frame_id}
    assert nodes == {node_id}
    assert not areas and not links

    criteria = NamedSelection(name="criteria", selection=Selection(sections=["UB300"]))
    window._session.named_selections["criteria"] = criteria
    frames, areas, nodes, links = window._named_selection_scope(criteria)
    assert frames == {frame_id}  # "UB300" is the sample column's section
    assert not areas and not nodes and not links


def test_delete_named_selection_removes_and_rebuilds_the_tree(window):
    """The Delete selection action drops the entry and refreshes the tree."""
    from fea_toolkit.model.named_selection import NamedSelection

    window._session.named_selections["core"] = NamedSelection(name="core")
    window._delete_named_selection("core")

    assert "core" not in window._session.named_selections
    assert "Deleted selection 'core'" in window._message_log.toPlainText()

    # A name that is no longer present is a no-op that only logs.
    window._delete_named_selection("core")
    assert "Selection 'core' no longer exists" in window._message_log.toPlainText()
