"""Opening a results archive from the GUI: one view per load case.

Qt-dependent (``needs_gui``).  The fixture archive is written with numpy alone —
an archive is a *format*, not a model — and it carries the geometry a view
draws, which is what lets these views work with **no model open at all**.
"""

import numpy as np
import pytest

pytestmark = pytest.mark.needs_gui


def _write_archive(
    tmp_path, *, cases=("DEAD", "COMB1"), with_displacement=False, with_forces=False
):
    """A minimal results archive: one member, two nodes, those cases.

    ``with_displacement`` adds nodal displacement — a cantilever bending 0.02 m
    at the base and 0.10 m at the tip, so an amplified shape is recognisable by
    eye and assertable exactly.

    ``with_forces`` adds an end-force block with one distinguishing value per
    component, so the *size* of a drawn flag identifies the quantity it came
    from (the flag height is ``|value| * scale``, and the J-end negates it).
    """
    path = tmp_path / "results.npz"
    payload = {f"static/{case}/fx_i": np.zeros(1) for case in cases}
    if with_displacement:
        for case in cases:
            payload[f"static/{case}/node_dx"] = np.array([0.02, 0.10])
    if with_forces:
        # The toolkit's writers always declare this, so a realistic archive
        # carries it; `test_a_legacy_archive_reads_its_bare_arrays_as_global`
        # strips it again to cover a file from elsewhere.
        payload["forces_coordinate_system"] = np.array(["local"], dtype=str)
        for case in cases:
            payload.update(
                {
                    f"static/{case}/fx_i": np.array([1.0]),
                    f"static/{case}/fx_j": np.array([1.0]),
                    f"static/{case}/fy_i": np.array([2.0]),
                    f"static/{case}/fy_j": np.array([-2.0]),
                    f"static/{case}/my_i": np.array([3.0]),
                    f"static/{case}/my_j": np.array([-3.0]),
                    f"static/{case}/mz_i": np.array([4.0]),
                    f"static/{case}/mz_j": np.array([-4.0]),
                }
            )
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2], dtype=int),
        node_sap_id=np.array(["1", "2"], dtype=str),
        node_x=np.zeros(2),
        node_y=np.zeros(2),
        node_z=np.array([0.0, 10.0]),
        frame_eid=np.array([1], dtype=int),
        frame_sap_id=np.array(["1"], dtype=str),
        frame_sec_name=np.array(["UB300"], dtype=str),
        frame_parent_sap_id=np.array([""], dtype=str),
        frame_node_i=np.array([1], dtype=int),
        frame_node_j=np.array([2], dtype=int),
        static_case_labels=np.array(list(cases), dtype=str),
        static_case_group=np.array(list(cases), dtype=str),
        **payload,
    )
    return path


@pytest.fixture()
def window(qapp, monkeypatch, tmp_path):
    """A ``MainWindow`` with **no model** — the archive must stand on its own."""
    from fea_toolkit.gui.controllers.interaction import CONFIG_ENV_VAR
    from fea_toolkit.gui.main_window import MainWindow

    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "absent.json"))
    win = MainWindow()
    win.resize(900, 700)
    win.show()
    yield win
    win.close()


def test_opening_an_archive_registers_one_view_per_case(window, tmp_path):
    assert window.open_results_path(str(_write_archive(tmp_path))) is True

    assert [view.name for view in window._session.views.views()] == ["DEAD", "COMB1"]
    assert window._session.views.active.name == "DEAD"
    assert "Opened 2 results view(s)" in window._message_log.toPlainText()


def test_window_accepts_dropped_results_archives(window):
    """The window is a drop target for results archives (drag-and-drop)."""
    assert window.acceptDrops() is True


def test_drop_targets_extracts_only_local_files(window):
    from qtpy.QtCore import QMimeData, QUrl

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("/tmp/results.npz"), QUrl("https://example.com/x.h5")])
    assert window._drop_targets(mime) == ["/tmp/results.npz"]


def test_droppable_paths_filters_unsupported_files(window):
    from qtpy.QtCore import QMimeData, QUrl

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("/tmp/a.npz"), QUrl.fromLocalFile("/tmp/b.txt")])
    assert window._droppable_paths(mime) == ["/tmp/a.npz"]


def test_is_droppable_matches_results_model_and_project_extensions(window):
    assert window._is_droppable("results.npz")
    assert window._is_droppable("results.H5")
    assert window._is_droppable("results.hdf5")
    assert window._is_droppable("model.s2k")
    assert window._is_droppable("model.e2k")
    assert window._is_droppable("model.f2k")
    assert window._is_droppable("model.$et")
    assert window._is_droppable("model.$sf")
    assert window._is_droppable("model.$2k")
    assert window._is_droppable("document.json")
    assert window._is_droppable("session.zip")
    assert window._is_droppable("session.fea")
    assert not window._is_droppable("notes.txt")


def test_open_dropped_files_opens_archives_and_skips_unreadable(window, tmp_path):
    archive = str(_write_archive(tmp_path))
    bad = str(tmp_path / "not-an-archive.npz")
    assert window._open_dropped_files([archive, bad]) == 1
    assert [view.name for view in window._session.views.views()] == ["DEAD", "COMB1"]


def test_open_dropped_files_routes_archives_models_and_projects(window, monkeypatch):
    """Results → open_results_path; projects → open_project_path; models → open_path."""
    calls = []

    def fake_open_results(path):
        calls.append(("results", path))
        return True

    def fake_open_project(path):
        calls.append(("project", path))
        return True

    def fake_open_path(path):
        calls.append(("model", path))
        return True

    monkeypatch.setattr(window, "open_results_path", fake_open_results)
    monkeypatch.setattr(window, "open_project_path", fake_open_project)
    monkeypatch.setattr(window, "open_path", fake_open_path)

    dropped = ["a.npz", "b.s2k", "c.zip", "d.fea", "e.json", "f.h5"]
    assert window._open_dropped_files(dropped) == 6
    assert calls == [
        ("results", "a.npz"),
        ("model", "b.s2k"),
        ("project", "c.zip"),
        ("project", "d.fea"),
        ("model", "e.json"),
        ("results", "f.h5"),
    ]


def test_visibility_toggles_survive_a_case_switch(window, tmp_path):
    """Show-nodes / show-frames persist across a results-view switch, not reset."""
    window.open_results_path(str(_write_archive(tmp_path)))

    window._actions["view.show_nodes"].setChecked(False)
    window._actions["view.show_frames"].setChecked(False)

    assert window._select_entity_in_tree("views", "COMB1") is True
    assert window._actions["view.show_nodes"].isChecked() is False
    assert window._actions["view.show_frames"].isChecked() is False


def test_the_hidden_model_stays_hidden_across_a_case_switch(window, tmp_path):
    """The model skeleton stays off across a view switch, not just the buttons.

    The user's workflow: show a deformed shape, hide nodes / beams / shells to
    see it, then switch load case (or mode).  The skeleton must not reappear —
    its visibility follows the buttons, so an unchecked button means no model
    actors are drawn, and the deformed overlay is the only thing that redraws.
    """
    window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
    window._actions["results.deformed"].setChecked(True)
    window._actions["view.show_nodes"].setChecked(False)
    window._actions["view.show_frames"].setChecked(False)
    window._actions["view.show_shells"].setChecked(False)

    assert window._select_entity_in_tree("views", "COMB1") is True

    assert window._backend.actors("nodes") == []
    assert window._backend.actors("frames") == []
    assert window._backend.actors("shells") == []
    assert window._backend.actors("deformed"), "the deformed overlay should survive"


def test_toggling_the_skeleton_back_on_draws_it_again_after_a_switch(window, tmp_path):
    """A hidden skeleton is re-drawn by a view switch once its button is on.

    Turning the button on does not re-render on its own — :meth:`show_model`
    is what draws the skeleton — so the round-trip is: button on → switch view
    → skeleton drawn → button off → hidden.
    """
    window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
    window._actions["view.show_frames"].setChecked(False)
    assert window._select_entity_in_tree("views", "COMB1") is True
    assert window._backend.actors("frames") == []

    # The user's workaround: re-enable the button, then switch again.
    window._actions["view.show_frames"].setChecked(True)
    assert window._select_entity_in_tree("views", "DEAD") is True
    frame_actors = window._backend.actors("frames")
    assert frame_actors, "the skeleton was not re-drawn with the button on"
    assert all(a.GetVisibility() == 1 for a in frame_actors), "re-drawn frames are not visible"

    window._actions["view.show_frames"].setChecked(False)
    assert all(a.GetVisibility() == 0 for a in window._backend.actors("frames"))


def test_sync_display_toggles_reasserts_the_button_state(window, tmp_path):
    """``_sync_display_toggles`` hides a category its button says is off."""
    window.open_results_path(str(_write_archive(tmp_path)))
    frame = window._backend.actors("frames")[0]
    assert frame.GetVisibility()

    window._actions["view.show_frames"].setChecked(False)
    assert not frame.GetVisibility()

    # A re-render that ignored the button re-shows the actor; the sync must
    # hide it again so the viewport cannot drift from the buttons.
    frame.SetVisibility(True)
    assert frame.GetVisibility()
    window._sync_display_toggles()
    assert not frame.GetVisibility()


def test_the_shell_skeleton_follows_its_button(window, tmp_path):
    """Unchecking Show shells hides the area elements, not just the button.

    Mirrors ``test_sync_display_toggles_reasserts_the_button_state`` for the
    area-element category, which the frame-only ``_write_archive`` never
    exercises.
    """
    window.open_results_path(str(_write_shell_archive(tmp_path)))
    shells = window._backend.actors("shells")
    assert shells, "the archive's shell did not render"
    assert all(a.GetVisibility() for a in shells)

    window._actions["view.show_shells"].setChecked(False)

    assert not any(a.GetVisibility() for a in window._backend.actors("shells"))


def test_sync_display_toggles_hides_shells_in_every_pane(window, tmp_path):
    """``_sync_display_toggles`` re-hides a shell its button says is off, in both
    the primary and the Front pane — not just the direct toggle handler."""
    window.open_results_path(str(_write_shell_archive(tmp_path)))
    shells = window._backend.actors("shells")
    assert shells, "the archive's shell did not render"

    front = window._quad.interactors[1]
    front_copies = [
        copy
        for plotter, copy in window._backend._mirror_copies.get("shells", [])
        if plotter is front
    ]
    assert front_copies, "the shell was not mirrored into the Front pane"

    window._actions["view.show_shells"].setChecked(False)
    assert not any(a.GetVisibility() for a in shells)
    assert not any(a.GetVisibility() for a in front_copies)

    # Simulate a re-render that ignored the button: re-show the actors, then
    # let the sync pass re-assert the off state in every pane.
    for actor in [*shells, *front_copies]:
        actor.SetVisibility(True)
    assert all(a.GetVisibility() for a in shells)
    assert all(a.GetVisibility() for a in front_copies)

    window._sync_display_toggles()

    assert not any(a.GetVisibility() for a in window._backend.actors("shells"))
    assert not any(a.GetVisibility() for a in front_copies)


def test_the_archive_draws_without_a_model(window, tmp_path):
    """Self-contained: the view renders the geometry the archive carries."""
    window.open_results_path(str(_write_archive(tmp_path)))

    frames, _shells, nodes = window._viewer.geometry()

    assert len(frames) == 1
    assert len(nodes) == 2
    assert window._model is window._session.views.source("results:results.npz:DEAD")


def test_the_case_views_share_one_model(window, tmp_path):
    """A lens, not a copy: a dozen cases cost one display model between them."""
    window.open_results_path(str(_write_archive(tmp_path)))

    assert window._session.views.source("results:results.npz:DEAD") is window._session.views.source(
        "results:results.npz:COMB1"
    )


def test_the_tree_lists_the_case_views(window, tmp_path):
    window.open_results_path(str(_write_archive(tmp_path)))

    assert window._tree_model.index_for("views", "DEAD") is not None
    assert window._tree_model.index_for("views", "COMB1") is not None


def test_preprocessing_stays_unavailable(window, tmp_path):
    """An archive is display-only: there is no store behind it to preprocess."""
    window.open_results_path(str(_write_archive(tmp_path)))

    assert window._session.store is None
    assert window._actions["model.mesh"].isEnabled() is False


def test_a_case_from_another_combination_is_qualified(window, tmp_path):
    """A case whose group differs from its name is qualified in the tree."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    path = _write_archive(tmp_path, cases=("COMB1",))
    # The writer records the combination a case was generated from; here it
    # differs from the case name, so the view name must say so.
    data = dict(np.load(path, allow_pickle=False))
    data["static_case_group"] = np.array(["COMB2"], dtype=str)
    np.savez_compressed(path, **data)

    window.open_results_path(str(path))

    assert NpzResultsRepository(path).case_meta("COMB1")["group"] == "COMB2"
    assert window._session.views.get("results:results.npz:COMB1").name == "COMB1 (COMB2)"


def test_a_case_from_its_own_group_keeps_the_plain_name(window, tmp_path):
    """A case whose group equals its name shows the plain name, not a qualified one."""
    path = _write_archive(tmp_path, cases=("COMB1",))

    window.open_results_path(str(path))

    assert window._session.views.get("results:results.npz:COMB1").name == "COMB1"


def test_a_file_that_is_not_a_results_archive_is_reported(window, tmp_path):
    other = tmp_path / "other.npz"
    np.savez_compressed(other, something=np.zeros(2))

    assert window.open_results_path(str(other)) is False
    assert "not a results archive" in window._message_log.toPlainText()


def test_a_missing_file_is_reported(window, tmp_path):
    assert window.open_results_path(str(tmp_path / "nope.npz")) is False
    assert "Failed to open results" in window._message_log.toPlainText()


# ═══════════════════════════════════════════════════════════════════
# Deformed shape — M7's first results action
# ═══════════════════════════════════════════════════════════════════


def _deformed_points(window):
    """The deformed overlay's vertices as drawn (``None`` when there is none)."""
    actors = window._backend.actors("deformed")
    if not actors:
        return None
    return np.asarray(actors[0].mapper.dataset.points, dtype=float)


class TestDeformedShape:
    """Results ▸ Deformed shape, driven through the real actions.

    Amplification is a *display* factor: the archive's displacements are read in
    model units and never modified, so every expected value below is the
    archive's number times the toolbar's scale.
    """

    def test_it_is_disabled_without_displacement(self, window, tmp_path):
        """No displacement in the archive → greyed, not a button that only refuses."""
        window.open_results_path(str(_write_archive(tmp_path)))
        assert window._actions["results.deformed"].isEnabled() is False

    def test_it_is_enabled_once_a_case_carries_displacement(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        assert window._actions["results.deformed"].isEnabled() is True

    def test_it_draws_the_shape_autoscaled_to_ten_percent_of_the_model(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        window._actions["results.deformed"].trigger()

        points = _deformed_points(window)
        assert points is not None, "no deformed overlay was drawn"
        # Auto-scale: max displacement 0.10 m → 10 % of the 10 m model → ×10.
        assert points[0] == pytest.approx([0.2, 0.0, 0.0])  # base: 0.02 × 10
        assert points[1] == pytest.approx([1.0, 0.0, 10.0])  # tip: 0.10 × 10

    def test_changing_the_size_redraws_at_the_new_percentage(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        window._actions["results.deformed"].trigger()
        window._deformed_scale.setValue(20.0)

        points = _deformed_points(window)
        assert points[1] == pytest.approx([2.0, 0.0, 10.0])  # 20 % → ×20

    def test_a_large_displacement_stays_bounded_by_the_model(self, window, tmp_path):
        """Auto-scale is unit-agnostic: a 5 m sway still reads as 10 % of the model."""
        path = _write_archive(tmp_path, with_displacement=True)
        data = dict(np.load(path, allow_pickle=False))
        for case in ("DEAD", "COMB1"):
            data[f"static/{case}/node_dx"] = np.array([0.02, 5.0])
        np.savez_compressed(path, **data)

        window.open_results_path(str(path))
        window._actions["results.deformed"].trigger()

        points = _deformed_points(window)
        assert points[1] == pytest.approx([1.0, 0.0, 10.0])  # 5 m × (0.1 × 10 / 5)

    def test_the_scale_alone_never_starts_drawing(self, window, tmp_path):
        """Turning the knob must not be a second way to trigger the action."""
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        window._deformed_scale.setValue(200.0)
        assert _deformed_points(window) is None

    def test_switching_cases_reapplies_the_overlay(self, window, tmp_path):
        """The overlay follows the switch: it is redrawn for the new case, not dropped."""
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        window._actions["results.deformed"].trigger()
        assert _deformed_points(window) is not None

        assert window._select_entity_in_tree("views", "COMB1") is True
        assert _deformed_points(window) is not None
        assert window._actions["results.deformed"].isChecked() is True

    def test_clear_results_removes_the_overlay(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_displacement=True)))
        window._actions["results.deformed"].trigger()
        window._actions["results.clear"].trigger()

        assert _deformed_points(window) is None
        assert window._actions["results.deformed"].isChecked() is False


def _write_shell_disp_archive(tmp_path):
    """A quad slab with a displacement field, for the deformed-shell path.

    The four corners carry a +X sway proportional to their X coordinate (nodes 2
    and 3 move 1.0 m), so the deformed quad is a recognisable shear of the flat
    one and assertable exactly.
    """
    path = tmp_path / "shell_disp.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2, 3, 4], dtype=int),
        node_sap_id=np.array(["1", "2", "3", "4"], dtype=str),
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
        **{
            "static/DEAD/node_dx": np.array([0.0, 1.0, 1.0, 0.0]),
            "static/DEAD/node_dy": np.zeros(4),
            "static/DEAD/node_dz": np.zeros(4),
        },
    )
    return path


def _deformed_shell_points(window):
    """The deformed shell overlay's vertices (``None`` when there is none).

    The deformed category holds a frame-centreline actor (lines) and, now, a
    shell actor (faces); this returns the *faces* one, which is the shell.
    """
    for actor in window._backend.actors("deformed"):
        dataset = actor.mapper.dataset
        if dataset.GetNumberOfPolys() > 0:
            return np.asarray(dataset.points, dtype=float)
    return None


class TestShellDeformation:
    """Deformed shape displaces shell faces, not just frame centrelines.

    A slab with no frames at all still deforms: its shell vertices take the
    displacement of the nodes they sit on, auto-scaled to ten percent of the
    model (now measured from the shell itself).
    """

    def test_a_slab_deforms_its_shell(self, window, tmp_path):
        window.open_results_path(str(_write_shell_disp_archive(tmp_path)))
        assert window._actions["results.deformed"].isEnabled() is True
        window._actions["results.deformed"].trigger()

        points = _deformed_shell_points(window)
        assert points is not None, "no deformed shell overlay was drawn"
        # Auto-scale: max |disp| 1.0 m → 10 % of the model diagonal (sqrt(4²+4²)).
        sway = 0.1 * (4.0**2 + 4.0**2) ** 0.5
        assert points[0] == pytest.approx([0.0, 0.0, 0.0])  # node 1 fixed
        assert points[1] == pytest.approx([4.0 + sway, 0.0, 0.0])  # node 2
        assert points[2] == pytest.approx([4.0 + sway, 4.0, 0.0])  # node 3
        assert points[3] == pytest.approx([0.0, 4.0, 0.0])  # node 4 fixed


# ═══════════════════════════════════════════════════════════════════
# Force diagrams — M7's second results action
# ═══════════════════════════════════════════════════════════════════


def _write_force_free_archive(tmp_path):
    """The same archive with a case that carries no force arrays at all.

    A perfectly valid archive — recording displacement without forces is
    normal — and the state the force action has to stay greyed for.
    """
    path = _write_archive(tmp_path)
    data = {
        key: value
        for key, value in dict(np.load(path, allow_pickle=False)).items()
        if not key.startswith("static/")
    }
    np.savez_compressed(path, **data)
    return path


def _flag_offset(window):
    """The drawn flag's largest distance from the member axis (``None`` if none).

    The fixture member runs along global Z, and each of the six quantities is
    extruded *perpendicular* to the member (``_flag_direction`` maps them onto
    the local y or z axis), so the offset from the z-axis is the force times
    the scale — without having to know which of the two axes it went along.
    """
    actors = window._backend.actors("force_flags")
    if not actors:
        return None
    points = np.asarray(actors[0].mapper.dataset.points, dtype=float)
    return float(np.hypot(points[:, 0], points[:, 1]).max())


class TestForceDiagrams:
    """Results ▸ Force diagrams, driven through the real action and selector.

    The archive carries ``fx = 1``, ``fy = 2``, ``my = 3`` and ``mz = 4``, so a
    flag's size says *which* quantity was drawn — a selector wired to the wrong
    key, or to none at all, draws a diagram of the wrong size rather than an
    empty scene.
    """

    def test_it_is_disabled_without_end_forces(self, window, tmp_path):
        """No force arrays → greyed, selector included, not a button that refuses."""
        window.open_results_path(str(_write_force_free_archive(tmp_path)))

        assert window._actions["results.forces"].isEnabled() is False
        assert window._force_quantity.isEnabled() is False

    def test_it_is_enabled_once_a_case_carries_forces(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))

        assert window._actions["results.forces"].isEnabled() is True
        assert window._actions["view.show_forces"].isEnabled() is True
        assert window._force_quantity.isEnabled() is True

    def test_the_display_toggle_is_the_same_operation_as_the_results_toggle(self, window, tmp_path):
        """View ▸ Display ▸ Show force diagrams draws the diagram, and the two
        toggles stay in lockstep — one operation, two menu spellings."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["view.show_forces"].trigger()

        assert _flag_offset(window) == pytest.approx(1.0)
        assert window._actions["view.show_forces"].isChecked() is True
        assert window._actions["results.forces"].isChecked() is True

        window._actions["results.forces"].trigger()  # toggle off from the other menu

        assert _flag_offset(window) is None
        assert window._actions["view.show_forces"].isChecked() is False
        assert window._actions["results.forces"].isChecked() is False

    def test_the_selector_opens_on_m3(self, window, tmp_path):
        """Bending is what a diagram is usually read for: M3 is the ``Mz`` key."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))

        assert window._force_quantity.currentText() == "M3"

    def test_it_draws_the_diagram_autoscaled_to_ten_percent_of_the_model(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()

        # Auto-scale: the largest flag (mz = 4) is 10 % of the 10 m model.
        assert _flag_offset(window) == pytest.approx(1.0)

    def test_changing_the_size_redraws_at_the_new_percentage(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()
        window._force_scale.setValue(50.0)

        assert _flag_offset(window) == pytest.approx(5.0)  # 50 % of the 10 m model

    def test_a_huge_force_stays_bounded_by_the_model(self, window, tmp_path):
        """Auto-scale is unit-agnostic: a million-unit moment still fits the model."""
        path = _write_archive(tmp_path, with_forces=True)
        data = dict(np.load(path, allow_pickle=False))
        for case in ("DEAD", "COMB1"):
            data[f"static/{case}/mz_i"] = np.array([4.0e6])
            data[f"static/{case}/mz_j"] = np.array([-4.0e6])
        np.savez_compressed(path, **data)

        window.open_results_path(str(path))
        window._actions["results.forces"].trigger()

        assert _flag_offset(window) == pytest.approx(1.0)  # still 10 % of the model

    def test_the_scale_alone_never_starts_drawing(self, window, tmp_path):
        """Turning the knob must not be a second way to trigger the action."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._force_scale.setValue(200.0)

        assert _flag_offset(window) is None

    def test_the_selector_chooses_the_component(self, window, tmp_path):
        """The label maps to its schema key: M3 draws ``mz``, P draws ``fx``."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()

        window._force_quantity.setCurrentText("P")

        assert _flag_offset(window) == pytest.approx(1.0)  # fx = 1 → 10 % of model

    def test_the_selector_reads_the_local_dof_it_names(self, window, tmp_path):
        """V2 is the local-2 shear — ``fy`` (2), not ``my`` (3) and not ``mz``."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()

        window._force_quantity.setCurrentText("V2")

        assert _flag_offset(window) == pytest.approx(1.0)  # fy = 2 → 10 % of model

    def test_the_selector_alone_never_starts_drawing(self, window, tmp_path):
        """Choosing a component must not be a second way to trigger the action."""
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._force_quantity.setCurrentText("V2")

        assert _flag_offset(window) is None

    def test_a_legacy_archive_reads_its_bare_arrays_as_global(self, window, tmp_path):
        """No ``forces_coordinate_system`` flag: the values are global, and read so.

        Every archive this toolkit writes declares ``local``, but a file from
        elsewhere may not — and a flag diagram of global components is only
        geometrically honest when the local and global axes coincide, which
        ``overlay_forces`` warns about rather than hides.
        """
        path = _write_archive(tmp_path, with_forces=True)
        data = {
            key: value
            for key, value in dict(np.load(path, allow_pickle=False)).items()
            if key != "forces_coordinate_system"
        }
        np.savez_compressed(path, **data)

        window.open_results_path(str(path))
        with pytest.warns(UserWarning):
            window._actions["results.forces"].trigger()

        assert _flag_offset(window) == pytest.approx(1.0)  # still mz = 4 → 10 % of model

    def test_switching_cases_reapplies_the_overlay(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()
        assert _flag_offset(window) is not None

        assert window._select_entity_in_tree("views", "COMB1") is True
        assert _flag_offset(window) is not None
        assert window._actions["results.forces"].isChecked() is True
        assert window._actions["view.show_forces"].isChecked() is True

    def test_clear_results_removes_the_overlay(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))
        window._actions["results.forces"].trigger()
        window._actions["results.clear"].trigger()

        assert _flag_offset(window) is None
        assert window._actions["results.forces"].isChecked() is False
        assert window._actions["view.show_forces"].isChecked() is False

    def test_the_shape_and_the_diagram_are_mutually_exclusive(self, window, tmp_path):
        """One decoration at a time: turning the diagram on drops the shape."""
        window.open_results_path(
            str(_write_archive(tmp_path, with_displacement=True, with_forces=True))
        )
        window._actions["results.deformed"].trigger()
        assert _deformed_points(window) is not None

        window._actions["results.forces"].trigger()
        assert _flag_offset(window) is not None
        assert _deformed_points(window) is None  # the shape was replaced

        window._actions["results.deformed"].trigger()  # switch back

        assert _deformed_points(window) is not None
        assert _flag_offset(window) is None  # the diagram was replaced


# ═══════════════════════════════════════════════════════════════════
# Shell results — the area-resultant overlay (P36)
# ═══════════════════════════════════════════════════════════════════


def _write_shell_archive(tmp_path):
    """A minimal shell-bearing archive: two quads, one case with resultants.

    Component values are ``{1..6}`` on ``A1`` and ``{7..12}`` on ``A2``, so the
    larger shell's face is always saturated red (positive max) whatever the
    selected resultant, while ``A1``'s face colour identifies the quantity.
    """
    path = tmp_path / "shell_results.npz"
    shell_forces = {
        "A1": {"fx": 1.0, "fy": 2.0, "fxy": 3.0, "mx": 4.0, "my": 5.0, "mxy": 6.0},
        "A2": {"fx": 7.0, "fy": 8.0, "fxy": 9.0, "mx": 10.0, "my": 11.0, "mxy": 12.0},
    }
    payload = {
        "static/DEAD/shell_sap_id": np.array(["A1", "A2"], dtype=str),
        "static/DEAD/shell_elem_tag": np.array([11, 12], dtype=int),
        "static/DEAD/shell_sec_name": np.array(["Slab", "Slab"], dtype=str),
    }
    for component in ("fx", "fy", "fxy", "mx", "my", "mxy"):
        payload[f"static/DEAD/shell_{component}"] = np.array(
            [shell_forces[aid][component] for aid in ("A1", "A2")], dtype=float
        )
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2, 3, 4], dtype=int),
        node_sap_id=np.array(["1", "2", "3", "4"], dtype=str),
        node_x=np.array([0.0, 4.0, 4.0, 0.0]),
        node_y=np.array([0.0, 0.0, 4.0, 4.0]),
        node_z=np.zeros(4),
        frame_eid=np.array([], dtype=int),
        frame_sap_id=np.array([], dtype=str),
        frame_sec_name=np.array([], dtype=str),
        frame_parent_sap_id=np.array([], dtype=str),
        frame_node_i=np.array([], dtype=int),
        frame_node_j=np.array([], dtype=int),
        shell_eid=np.array([11, 12], dtype=int),
        shell_sap_id=np.array(["A1", "A2"], dtype=str),
        shell_sec_name=np.array(["Slab", "Slab"], dtype=str),
        shell_parent_sap_id=np.array(["", ""], dtype=str),
        shell_node_1=np.array([1, 1], dtype=int),
        shell_node_2=np.array([2, 2], dtype=int),
        shell_node_3=np.array([3, 3], dtype=int),
        shell_node_4=np.array([4, 4], dtype=int),
        static_case_labels=np.array(["DEAD"], dtype=str),
        static_case_group=np.array(["DEAD"], dtype=str),
        **payload,
    )
    return path


def _shell_cell_colors(window):
    """The shell overlay's per-face RGB (``None`` when there is no overlay)."""
    actors = window._backend.actors("shell_forces")
    if not actors:
        return None
    return np.asarray(actors[0].mapper.dataset.cell_data["rgb"], dtype=float)


class TestShellResults:
    """Results ▸ Shell results, driven through the real action and selector.

    ``A2`` always carries the largest resultant, so its face is saturated red
    whatever the quantity; ``A1``'s colour identifies which key was read.
    """

    def test_it_is_disabled_without_shell_resultants(self, window, tmp_path):
        window.open_results_path(str(_write_archive(tmp_path, with_forces=True)))

        assert window._actions["results.shell_forces"].isEnabled() is False
        assert window._shell_quantity.isEnabled() is False

    def test_it_is_enabled_once_a_case_carries_shell_resultants(self, window, tmp_path):
        window.open_results_path(str(_write_shell_archive(tmp_path)))

        assert window._actions["results.shell_forces"].isEnabled() is True
        assert window._shell_quantity.isEnabled() is True

    def test_the_selector_opens_on_nxy(self, window, tmp_path):
        window.open_results_path(str(_write_shell_archive(tmp_path)))

        assert window._shell_quantity.currentText() == "Nxy"

    def test_it_draws_the_overlay(self, window, tmp_path):
        window.open_results_path(str(_write_shell_archive(tmp_path)))
        window._actions["results.shell_forces"].trigger()

        colors = _shell_cell_colors(window)
        assert colors is not None and colors.shape[0] == 2  # one face per shell
        # A2 is the largest value in every resultant → saturated red.
        assert colors[1] == pytest.approx([1.0, 0.1, 0.0], abs=1e-2)

    def test_the_selector_reads_the_resultant_it_names(self, window, tmp_path):
        """Nxy normalises by 9 (A1 red ≈ 0.53); Nx normalises by 7 (A1 red = 0.4)."""
        window.open_results_path(str(_write_shell_archive(tmp_path)))
        window._actions["results.shell_forces"].trigger()
        assert _shell_cell_colors(window)[0][0] == pytest.approx(0.533, abs=1e-2)

        window._shell_quantity.setCurrentText("Nx")

        assert _shell_cell_colors(window)[0][0] == pytest.approx(0.4, abs=1e-2)

    def test_the_selector_alone_never_starts_drawing(self, window, tmp_path):
        window.open_results_path(str(_write_shell_archive(tmp_path)))
        window._shell_quantity.setCurrentText("Nx")

        assert _shell_cell_colors(window) is None

    def test_clear_results_removes_the_overlay(self, window, tmp_path):
        window.open_results_path(str(_write_shell_archive(tmp_path)))
        window._actions["results.shell_forces"].trigger()
        window._actions["results.clear"].trigger()

        assert _shell_cell_colors(window) is None
        assert window._actions["results.shell_forces"].isChecked() is False


def test_open_ida_archive_registers_a_figure_view(window, tmp_path):
    """An archive carrying an ``ida`` block also registers a figure view."""
    from examples.sample_model import make_sample_model
    from fea_toolkit.io.npz_writer import write_results_npz
    from tests.test_ida_schema import _synthetic_ida_result

    path = write_results_npz(
        str(tmp_path / "ida.npz"), make_sample_model(), ida_results=_synthetic_ida_result()
    )
    assert window.open_results_path(path) is True
    view = window._session.views.get("ida")
    assert view is not None
    assert view.kind == "figure"
    # The figure is also exposed through the Model Tree's view lookup (labelled
    # by its display name).
    assert window._tree_model.index_for("views", "IDA collapse") is not None
