"""The object-report wiring and dialog (``needs_gui``).

The data assembly is Qt-free (``test_object_report.py``); here the *wiring* is
covered: the context-menu path that picks the object under the cursor, and the
read-only dialog that renders the assembled table.
"""

import numpy as np
import pytest

pytestmark = pytest.mark.needs_gui


@pytest.fixture()
def window(qapp, monkeypatch, tmp_path):
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    win = MainWindow()
    win.resize(900, 700)
    win.show()
    yield win
    win.close()


def _open_forces_archive(window, tmp_path):
    """Open a one-member force-bearing archive and return its frame id."""
    path = tmp_path / "report.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2], dtype=int),
        node_sap_id=np.array(["10", "20"], dtype=str),
        node_x=np.zeros(2),
        node_y=np.zeros(2),
        node_z=np.array([0.0, 3.0]),
        frame_eid=np.array([11], dtype=int),
        frame_sap_id=np.array(["F1"], dtype=str),
        frame_sec_name=np.array(["UB300"], dtype=str),
        frame_parent_sap_id=np.array([""], dtype=str),
        frame_node_i=np.array([1], dtype=int),
        frame_node_j=np.array([2], dtype=int),
        static_case_labels=np.array(["DEAD"], dtype=str),
        static_case_group=np.array(["DEAD"], dtype=str),
        forces_coordinate_system=np.array(["local"], dtype=str),
        force_unit=np.array(["kN"], dtype=str),
        length_unit=np.array(["m"], dtype=str),
        **{
            f"static/DEAD/{component}_{end}": np.array([sign * value])
            for end, sign in (("i", 1), ("j", -1))
            for component, value in (
                ("fx", 1.0),
                ("fy", 2.0),
                ("fz", 3.0),
                ("mx", 4.0),
                ("my", 5.0),
                ("mz", 6.0),
            )
        },
    )
    assert window.open_results_path(str(path)) is True
    return "F1"


def test_report_for_pick_reads_the_picked_frames_forces(window, tmp_path, monkeypatch):
    from fea_toolkit.gui.views.interactor import PickResult

    _open_forces_archive(window, tmp_path)
    frame_actor = window._backend.actors("frames")[0]
    monkeypatch.setattr(
        window._interaction, "pick_at", lambda *_: PickResult(actor=frame_actor, index=0)
    )

    action_label, table, units, scopes, diagram, resolver, label = window._report_for_pick(
        window._interaction, (0.0, 0.0)
    )

    assert action_label == "Report end forces…"
    assert label == "F1"
    assert units == "F: kN · M: kN·m"
    assert table.columns == ("End", "Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows[0][0] == "I (node 10)"
    assert table.rows[1][0] == "J (node 20)"
    # F1 is unsplit, so the scope mapping carries a single entry (no toggle).
    assert set(scopes) == {"This element"}
    # The diagram builder builds a Matplotlib figure for the member.
    assert diagram is not None
    assert diagram(quantity="mz") is not None
    # The resolver rebuilds the report for another frame label.
    assert resolver is not None
    assert resolver("F1")[0].title == "Frame F1 · DEAD"


def test_report_for_pick_returns_none_without_a_model(window):
    # No model open → no viewer/index → nothing reportable, whatever the pick.
    assert window._report_for_pick(window._interaction, (0.0, 0.0)) is None


def test_the_dialog_renders_the_table(qapp):
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    table = Table(
        title="Frame F1 · DEAD",
        columns=("End", "Fx", "Fy"),
        rows=(("I (node 10)", "1", "2"), ("J (node 20)", "-1", "-2")),
    )
    dialog = ObjectReportDialog(table, units="kN · m")

    assert dialog._table.rowCount() == 2
    assert dialog._table.columnCount() == 3
    assert dialog._table.horizontalHeaderItem(0).text() == "End"
    assert dialog._table.item(0, 1).text() == "1"
    assert dialog._table.item(1, 0).text() == "J (node 20)"


def test_the_dialog_opens_large_translucent_and_on_top(qapp, monkeypatch, tmp_path):
    from qtpy.QtCore import Qt

    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    # No saved geometry → the dialog keeps its default (large) size.
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))

    table = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))
    dialog = ObjectReportDialog(table, units="kN · m")

    # Room for the flag diagram, not the old cramped 480×220.
    assert dialog.width() >= 700
    assert dialog.height() >= 500
    # Slightly translucent (Qt quantises the opacity to ~1/255 steps), and
    # pinned above the viewport.
    assert dialog.windowOpacity() == pytest.approx(0.92, abs=0.005)
    assert dialog.windowOpacity() < 1.0
    assert bool(dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)


def test_the_dialog_remembers_its_last_geometry(qapp, monkeypatch, tmp_path):
    """A reopened report appears at the size and position it was closed at."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    table = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))

    first = ObjectReportDialog(table, units="kN · m")
    first.move(120, 140)
    first.resize(640, 480)
    first.close()  # closeEvent persists the geometry

    second = ObjectReportDialog(table, units="kN · m")
    geometry = second.geometry()
    assert (geometry.x(), geometry.y()) == (120, 140)
    assert (geometry.width(), geometry.height()) == (640, 480)
    second.close()


def test_the_close_button_also_persists_geometry(qapp, monkeypatch, tmp_path):
    """``reject()`` (the Close button) hides without a close event, so it must
    save the geometry itself."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    table = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))

    first = ObjectReportDialog(table, units="kN · m")
    first.move(200, 220)
    first.resize(500, 400)
    first.reject()  # the Close button path

    second = ObjectReportDialog(table, units="kN · m")
    geometry = second.geometry()
    assert (geometry.x(), geometry.y()) == (200, 220)
    assert (geometry.width(), geometry.height()) == (500, 400)
    second.close()


def test_the_dialog_switches_scope_with_the_toggle(qapp):
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    element = Table(
        title="Frame 1-0 · DEAD",
        columns=("End", "Fx"),
        rows=(("I (node 10)", "1"), ("J (node 20)", "2")),
    )
    member = Table(
        title="Member 1 · DEAD",
        columns=("End", "Fx"),
        rows=(("1-0 I (node 10)", "1"), ("1-0 J (node 20)", "2"), ("1-1 J (node 30)", "3")),
    )
    dialog = ObjectReportDialog(
        element, units="kN · m", scopes={"This element": element, "Whole member": member}
    )

    assert len(dialog._scope_buttons) == 2
    assert dialog._scope_buttons[0].text() == "This element"
    assert dialog._scope_buttons[1].text() == "Whole member"
    assert dialog._table.rowCount() == 2  # the default scope

    dialog._scope_buttons[1].setChecked(True)
    assert dialog._table.rowCount() == 3
    assert dialog.windowTitle().startswith("Member 1")


def test_the_dialog_draws_the_force_diagram_when_given_a_builder(qapp, monkeypatch, tmp_path):
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    # No saved quantity → the diagram defaults to "mz".
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))

    table = Table(
        title="Frame F1 · DEAD",
        columns=("End", "Fx"),
        rows=(("I (node 10)", "1"),),
    )
    calls = []

    def builder(scope="element", quantity="mz"):
        from matplotlib.figure import Figure

        calls.append((scope, quantity))
        figure = Figure()
        figure.add_subplot(111)
        return figure

    dialog = ObjectReportDialog(table, units="kN · m", diagram_builder=builder)

    assert dialog._quantity_combo is not None
    assert dialog._canvas is not None
    assert calls == [("element", "mz")]

    dialog._quantity_combo.setCurrentIndex(0)  # "Fx"
    assert calls[-1] == ("element", "fx")


def test_the_dialog_remembers_its_last_quantity(qapp, monkeypatch, tmp_path):
    """A reopened frame report returns to the last-selected diagram component."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    table = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))

    def builder(scope="element", quantity="mz"):
        from matplotlib.figure import Figure

        figure = Figure()
        figure.add_subplot(111)
        return figure

    first = ObjectReportDialog(table, units="kN · m", diagram_builder=builder)
    first._quantity_combo.setCurrentIndex(3)  # "Mx"
    assert first._current_quantity == "mx"
    first.close()  # closeEvent persists the quantity

    second = ObjectReportDialog(table, units="kN · m", diagram_builder=builder)
    assert second._quantity_combo.currentData() == "mx"
    assert second._current_quantity == "mx"
    second.close()


def test_a_diagramless_report_does_not_clobber_the_saved_quantity(qapp, monkeypatch, tmp_path):
    """Closing a node/area report (no diagram) keeps a frame report's quantity."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "gui.json"))

    frame = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))

    def builder(scope="element", quantity="mz"):
        from matplotlib.figure import Figure

        figure = Figure()
        figure.add_subplot(111)
        return figure

    frame_dialog = ObjectReportDialog(frame, units="kN · m", diagram_builder=builder)
    frame_dialog._quantity_combo.setCurrentIndex(0)  # "Fx"
    frame_dialog.close()  # saves quantity "fx"

    # A node report has no quantity selector — closing it must not reset "fx".
    node = Table(title="Node 10 · DEAD", columns=("Dx", "Dy"), rows=(("0.01", "0.02"),))
    node_dialog = ObjectReportDialog(node, units="m")
    assert node_dialog._quantity_combo is None
    node_dialog.close()

    reopened = ObjectReportDialog(frame, units="kN · m", diagram_builder=builder)
    assert reopened._quantity_combo.currentData() == "fx"
    reopened.close()


def test_triggering_the_report_action_hands_the_table_to_the_dialog(window, monkeypatch):
    """The menu action passes the assembled table — not Qt's ``checked`` bool.

    ``QAction.triggered`` emits a ``checked`` argument; the connection must
    absorb it rather than let it overwrite the table the lambda closes over
    (which made the dialog construct from a ``bool`` and never appear).
    """
    from fea_toolkit.workflow.steps import Table

    table = Table(
        title="Frame F1 · DEAD",
        columns=("End", "Fx"),
        rows=(("I (node 10)", "1"),),
    )
    shown = []
    monkeypatch.setattr(
        window,
        "_show_object_report",
        lambda t, u, s=None, d=None, resolver=None, label=None: shown.append((t, u, s, d)),
    )
    monkeypatch.setattr(
        window,
        "_report_for_pick",
        lambda *_: ("Report end forces…", table, "kN · m", None, None),
    )

    menu = window._build_viewport_context_menu((0.0, 0.0), window._interaction)
    action = next(a for a in menu.actions() if a.text() == "Report end forces…")
    action.trigger()

    assert shown == [(table, "kN · m", None, None)]


def test_building_the_menu_does_not_move_the_retained_label(window, monkeypatch):
    """Picking a frame records its label only when the report action runs.

    Building (and dismissing) the context menu must not change the retained
    label the live dialog follows; triggering the action opens the report,
    which stores the picked label.
    """
    from fea_toolkit.workflow.steps import Table

    table = Table(
        title="Frame F2 · DEAD",
        columns=("End", "Fx"),
        rows=(("I (node 10)", "1"),),
    )
    window._object_report_label = "F1"
    monkeypatch.setattr(
        window,
        "_report_for_pick",
        lambda *_: ("Report end forces…", table, "kN · m", None, None, None, "F2"),
    )

    menu = window._build_viewport_context_menu((0.0, 0.0), window._interaction)

    # Merely building the menu (as on a dismissed right-click) leaves the
    # retained label untouched.
    assert window._object_report_label == "F1"

    action = next(a for a in menu.actions() if a.text() == "Report end forces…")
    action.trigger()

    # Triggering the action records the picked frame's label.
    assert window._object_report_label == "F2"


def test_the_modeless_dialog_refreshes_for_a_new_selection(window, monkeypatch):
    """The report dialog stays open and re-renders when another member is selected."""
    from fea_toolkit.gui.views.object_report_dialog import ObjectReportDialog
    from fea_toolkit.workflow.steps import Table

    table = Table(title="Frame F1 · DEAD", columns=("End", "Fx"), rows=(("I (node 10)", "1"),))
    calls = []

    def resolver(label):
        calls.append(label)
        new = Table(title=f"Frame {label} · DEAD", columns=("End", "Fx"), rows=(("I", "1"),))
        return new, "kN · m", {"This element": new}, None

    window._show_object_report(table, "kN · m", scopes={"This element": table}, resolver=resolver)
    dialog = window._object_report_dialog

    assert isinstance(dialog, ObjectReportDialog)
    assert dialog.isVisible()  # modeless — shown, not exec()'d

    monkeypatch.setattr(window, "_selected_entities", lambda: ({"F1"}, set(), set(), set()))
    window._refresh_object_report()

    assert calls == ["F1"]
    assert dialog.windowTitle().startswith("Frame F1")


def _open_node_archive(window, tmp_path):
    """Open a two-node archive with six-DOF displacements and return node ``10``."""
    path = tmp_path / "nodes.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2], dtype=int),
        node_sap_id=np.array(["10", "20"], dtype=str),
        node_x=np.array([0.0, 3.0]),
        node_y=np.zeros(2),
        node_z=np.zeros(2),
        frame_eid=np.array([], dtype=int),
        frame_sap_id=np.array([], dtype=str),
        frame_sec_name=np.array([], dtype=str),
        frame_parent_sap_id=np.array([], dtype=str),
        frame_node_i=np.array([], dtype=int),
        frame_node_j=np.array([], dtype=int),
        static_case_labels=np.array(["DEAD"], dtype=str),
        static_case_group=np.array(["DEAD"], dtype=str),
        length_unit=np.array(["m"], dtype=str),
        **{
            "static/DEAD/node_dx": np.array([0.01, 0.0]),
            "static/DEAD/node_dy": np.array([0.02, 0.0]),
            "static/DEAD/node_dz": np.array([0.03, 0.0]),
            "static/DEAD/node_rx": np.array([0.001, 0.0]),
            "static/DEAD/node_ry": np.array([0.002, 0.0]),
            "static/DEAD/node_rz": np.array([0.003, 0.0]),
        },
    )
    assert window.open_results_path(str(path)) is True
    return "10"


def test_report_for_pick_reads_the_picked_nodes_displacements(window, tmp_path, monkeypatch):
    from fea_toolkit.gui.views.interactor import PickResult

    _open_node_archive(window, tmp_path)
    node_actor = window._backend.actors("nodes")[0]
    monkeypatch.setattr(
        window._interaction,
        "pick_at",
        lambda *_: PickResult(actor=node_actor, index=0, node=True),
    )

    action_label, table, units, scopes, diagram = window._report_for_pick(
        window._interaction, (0.0, 0.0)
    )

    assert action_label == "Report displacements…"
    assert scopes is None
    assert diagram is None
    assert units == "D: m · R: rad"
    assert table.columns == ("Dx", "Dy", "Dz", "Rx", "Ry", "Rz")
    assert table.rows[0] == ("0.01", "0.02", "0.03", "0.001", "0.002", "0.003")


def _open_node_reaction_archive(window, tmp_path):
    """Open a two-node archive with reactions at node ``10`` (the support) only."""
    path = tmp_path / "reactions.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2], dtype=int),
        node_sap_id=np.array(["10", "20"], dtype=str),
        node_x=np.array([0.0, 3.0]),
        node_y=np.zeros(2),
        node_z=np.zeros(2),
        frame_eid=np.array([], dtype=int),
        frame_sap_id=np.array([], dtype=str),
        frame_sec_name=np.array([], dtype=str),
        frame_parent_sap_id=np.array([], dtype=str),
        frame_node_i=np.array([], dtype=int),
        frame_node_j=np.array([], dtype=int),
        static_case_labels=np.array(["DEAD"], dtype=str),
        static_case_group=np.array(["DEAD"], dtype=str),
        force_unit=np.array(["kN"], dtype=str),
        length_unit=np.array(["m"], dtype=str),
        **{
            "static/DEAD/reaction_node_sap_id": np.array(["10"], dtype=str),
            "static/DEAD/reaction_fx": np.array([100.0]),
            "static/DEAD/reaction_fy": np.array([-20.0]),
            "static/DEAD/reaction_fz": np.array([800.0]),
            "static/DEAD/reaction_mx": np.array([1.0]),
            "static/DEAD/reaction_my": np.array([2.0]),
            "static/DEAD/reaction_mz": np.array([3.0]),
        },
    )
    assert window.open_results_path(str(path)) is True
    return "10", "20"


def test_reaction_for_pick_reads_the_support_nodes_reactions(window, tmp_path, monkeypatch):
    from fea_toolkit.gui.views.interactor import PickResult

    _open_node_reaction_archive(window, tmp_path)
    node_actor = window._backend.actors("nodes")[0]
    monkeypatch.setattr(
        window._interaction,
        "pick_at",
        lambda *_: PickResult(actor=node_actor, index=0, node=True),
    )

    action_label, table, units, scopes, diagram = window._reaction_for_pick(
        window._interaction, (0.0, 0.0)
    )

    assert action_label == "Report reactions…"
    assert scopes is None
    assert diagram is None
    assert units == "F: kN · M: kN·m"
    assert table.columns == ("Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows[0] == ("100", "-20", "800", "1", "2", "3")


def test_reaction_for_pick_returns_none_without_reactions(window, tmp_path, monkeypatch):
    from fea_toolkit.gui.views.interactor import PickResult

    # A case with no reaction arrays omits the action for any node — the
    # displacement-only archive has none, so the reaction report is not offered.
    _open_node_archive(window, tmp_path)
    node_actor = window._backend.actors("nodes")[0]
    monkeypatch.setattr(
        window._interaction,
        "pick_at",
        lambda *_: PickResult(actor=node_actor, index=0, node=True),
    )

    assert window._reaction_for_pick(window._interaction, (0.0, 0.0)) is None


def _open_shell_archive(window, tmp_path):
    """Open a one-quad shell archive with corner forces and return area ``A1``."""
    path = tmp_path / "shells.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2, 3, 4], dtype=int),
        node_sap_id=np.array(["10", "20", "30", "40"], dtype=str),
        node_x=np.array([0.0, 4.0, 4.0, 0.0]),
        node_y=np.array([0.0, 0.0, 4.0, 4.0]),
        node_z=np.zeros(4),
        frame_eid=np.array([], dtype=int),
        frame_sap_id=np.array([], dtype=str),
        frame_sec_name=np.array([], dtype=str),
        frame_parent_sap_id=np.array([], dtype=str),
        frame_node_i=np.array([], dtype=int),
        frame_node_j=np.array([], dtype=int),
        shell_eid=np.array([11], dtype=int),
        shell_sap_id=np.array(["A1"], dtype=str),
        shell_sec_name=np.array(["Slab"], dtype=str),
        shell_parent_sap_id=np.array([""], dtype=str),
        shell_node_1=np.array([1], dtype=int),
        shell_node_2=np.array([2], dtype=int),
        shell_node_3=np.array([3], dtype=int),
        shell_node_4=np.array([4], dtype=int),
        static_case_labels=np.array(["DEAD"], dtype=str),
        static_case_group=np.array(["DEAD"], dtype=str),
        force_unit=np.array(["kN"], dtype=str),
        length_unit=np.array(["m"], dtype=str),
        **{
            "static/DEAD/shell_corner_sap_id": np.array(["A1"], dtype=str),
            "static/DEAD/shell_corner_forces": np.array(
                [[corner * 100.0 + component + 1 for corner in range(4) for component in range(6)]]
            ),
        },
    )
    assert window.open_results_path(str(path)) is True
    return "A1"


def test_report_for_pick_reads_the_picked_areas_corner_forces(window, tmp_path, monkeypatch):
    from fea_toolkit.gui.views.interactor import PickResult

    _open_shell_archive(window, tmp_path)
    shell_actor = window._backend.actors("shells")[0]
    monkeypatch.setattr(
        window._interaction,
        "pick_at",
        lambda *_: PickResult(actor=shell_actor, index=0),
    )

    action_label, table, units, scopes, diagram = window._report_for_pick(
        window._interaction, (0.0, 0.0)
    )

    assert action_label == "Report corner forces…"
    assert scopes is None
    assert diagram is None
    assert units == "F: kN · M: kN·m"
    assert table.columns == ("Corner", "Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows[0] == ("Corner 1 (node 10)", "1", "2", "3", "4", "5", "6")
    assert table.rows[3][0] == "Corner 4 (node 40)"


def test_the_force_history_dialog_offers_a_component_selector(qapp, monkeypatch):
    """The check-box menu defaults to Mz and overrides My + Mz together."""
    from fea_toolkit.gui.controllers import object_report
    from fea_toolkit.gui.views.force_history_dialog import ForceHistoryDialog

    def fake_figure(repository, case, elem_id, *, quantities=("mz",)):
        from matplotlib.figure import Figure

        figure = Figure()
        figure.add_subplot(111)
        return figure

    monkeypatch.setattr(object_report, "frame_hysteresis_figure", fake_figure)

    dialog = ForceHistoryDialog(None, "Cyclic-X", "b2")
    assert dialog._component_button.text() == "Mz"
    assert dialog._canvas is not None

    my_action = next(a for a in dialog._menu.actions() if a.text() == "My")
    my_action.setChecked(True)
    assert dialog._component_button.text() == "My, Mz"
    assert dialog._canvas is not None
    dialog.close()
