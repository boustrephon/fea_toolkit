"""Main application window for the fea_toolkit desktop GUI.

Milestone 2 built the application *chrome* (menubar, toolbars, docks, message
log, status bar) around the central 3-D viewport that Milestone 1 embedded, and
Milestone 3 added the lazy Model Tree and the property inspector.  Most domain
actions are still present but disabled, each labelled with the milestone that
will wire it (``docs/gui_roadmap.md`` §9.6) -- a menu that appears later is
more jarring than a greyed-out one.

Live: opening a model (``Open`` / :meth:`MainWindow.open_path`), the camera and
view controls (single/quad panes, the visibility drop-down and the decoration
radio buttons), the message log, the units and cursor readouts, tree selection
driving the inspector and -- since Milestone 4 -- highlighting the selected
entity in the viewport, plus the results overlays and the ``File ▸ Open Recent``
list.  The toolbars are **icon-only** by default (``View ▸ Toolbar text``
switches to labels); the dock panels can be hidden to maximise the viewport
(``View ▸ Maximise view``); and the interface language is chosen live from the
Config dialog's **Language** selector (English / Español / العربية / 繁體中文 /
简体中文, with right-to-left layout for Arabic).
"""

import contextlib
import math
from typing import Any, Optional

import numpy as np
from qtpy.QtCore import (
    QByteArray,
    QItemSelection,
    QItemSelectionModel,
    QItemSelectionRange,
    QMimeData,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from qtpy.QtGui import (
    QAction,
    QDesktopServices,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QGuiApplication,
    QIcon,
    QKeySequence,
)
from qtpy.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..i18n import LANGUAGES, is_rtl, set_language, tr
from ..io.model_loader import (
    ETABS_SUFFIXES,
    SAFE_DB_SUFFIXES,
    SAFE_SUFFIXES,
    TEXT_SUFFIXES,
)
from .app import APP_MISSION, APP_NAME
from .controllers.analysis_controller import AnalysisController
from .controllers.colour_by import (
    COLOUR_FIELDS,
    FIELD_LABELS,
    colour_by_field,
    frame_labels,
    shell_labels,
    story_levels,
)
from .controllers.interaction import default_config_path, marquee_mode
from .controllers.marquee import (
    point_in_rect,
    polygon_hits_rect,
    polygon_inside_rect,
    segment_hits_rect,
    segment_inside_rect,
)
from .controllers.object_report import (
    area_report,
    force_unit_label,
    frame_diagram_figure,
    frame_report_scopes,
    has_pushover_displacements,
    has_pushover_forces,
    node_history_figure,
    node_reaction_report,
    node_report,
    node_units_label,
    pushover_case_segment,
)
from .controllers.project_controller import ProjectController
from .controllers.recent_files import (
    RecentFiles,
    load_recent_files,
    remember_path,
    save_recent_files,
)
from .controllers.recipe_controller import RecipeController
from .controllers.results_presenter import ResultsPresenter
from .controllers.selection import CATEGORY_GROUPS, CATEGORY_NOUNS, SelectionIndex, selection_set_op
from .controllers.settings import (
    load_gui_settings,
    load_opensees_setting,
    load_theme_settings,
    load_window_state,
    save_display_settings,
    save_window_state,
    theme_stylesheet,
)
from .controllers.view_registry import (
    FIGURE,
    GEOMETRY,
    RESULTS,
    TABLE,
    View,
    ViewRegistry,
    _case_of,
)
from .controllers.view_state import clear_view_state, load_view_state, save_view_state
from .doc_links import DOCS_URL
from .icons import icon, icon_path
from .models.tree_model import ModelTreeModel
from .session import Session
from .views.interactor import PickResult, ViewportInteraction
from .views.message_log import MessageLog
from .views.property_inspector import PropertyInspector
from .views.qt_mouse import install_mouse_filter
from .views.quad_viewport import QuadViewport

_PROJECT_URL = "https://github.com/boustrephon/fea_toolkit"
#: File extensions dropped onto the window are opened as results archives.
_RESULTS_DROP_EXTENSIONS = (".npz", ".h5", ".hdf5")
#: File extensions dropped onto the window are opened as models — the CSi text
#: exports :func:`~fea_toolkit.io.model_loader.load_model_data` dispatches on,
#: plus the saved-document ``.json`` envelope.
_MODEL_DROP_EXTENSIONS = (
    *TEXT_SUFFIXES,
    *ETABS_SUFFIXES,
    *SAFE_SUFFIXES,
    *SAFE_DB_SUFFIXES,
    ".json",
)
#: File extensions dropped onto the window are opened as a project bundle — the
#: zip ``File ▸ Save project…`` writes, plus the legacy ``.fea`` spelling.
_PROJECT_DROP_EXTENSIONS = (".zip", ".fea")
#: Documentation pages the Help menu links to, keyed by short name — the MkDocs
#: site serves each ``docs/*.md`` as a ``<name>/`` directory URL.
_DOC_PAGES = {
    "gui": "gui/",
    "modeling": "modeling_guidance/",
    "benchmarks": "benchmark_register/",
    "llm": "llm_guide/",
}
_CURSOR_POLL_MS = 60
_SELECT_COLOR = (1.0, 1.0, 0.0)  # selected frame / area element — translucent yellow
_SELECT_NODE_COLOR = (1.0, 1.0, 0.0)  # selected node — the same yellow cue

#: The load-source combo's first entry — "show every load at its authored
#: value", i.e. *no* pattern narrowing (``pattern_factors=None``).  Its data is
#: a tagged sentinel so it can never collide with a case / combination /
#: pattern name (a SAP2000 name is a bare identifier, so the ``<…>`` tag cannot
#: appear in one), and the sentinel persists as ``load_source`` across displays.
_ALL_LOADS_LABEL = "All loads"
_ALL_LOADS_DATA = "<fea_toolkit:all-loads>"

#: A ``LoadSource.kind`` -> model-tree group key, the reverse of the load-source
#: combo.  Used to mirror a load-source selection back into the Model Tree
#: (``load_cases`` / ``load_combinations`` / ``load_patterns``).
_LOAD_SOURCE_GROUPS = {
    "case": "load_cases",
    "combination": "load_combinations",
    "pattern": "load_patterns",
}

#: Model-tree group key -> render category, the reverse of
#: ``controllers.selection.CATEGORY_GROUPS`` (which maps render category ->
#: group key).  Used to turn selected tree rows back into a highlight / a
#: ``Selection``.
_GROUP_CATEGORY = {group: category for category, group in CATEGORY_GROUPS.items()}

#: Model-tree group keys whose right-click menu offers "Colour by …".
_COLOURABLE_GROUPS = frozenset(
    {"materials", "sections", "stories", "frame_elements", "area_elements"}
)

#: Model-tree group key -> display-toggle action key.  The element-visibility
#: mirror: a group's checkbox and its toolbar toggle are one state.
_VISIBILITY_ACTIONS = {
    "nodes": "view.show_nodes",
    "frame_elements": "view.show_frames",
    "area_elements": "view.show_shells",
    "links": "view.show_links",
    "springs": "view.show_springs",
    "restraints": "view.show_restraints",
}

#: Skeleton render category -> model-tree group key, for mirroring a live
#: skeleton toggle back into the tree (``_apply_skeleton_visibility``).
_CATEGORY_GROUP = {
    "nodes": "nodes",
    "frames": "frame_elements",
    "shells": "area_elements",
    "links": "links",
    "springs": "springs",
}

#: Skeleton render category -> its load-glyph category.  The load glyphs drawn
#: on a skeleton (node loads on the node markers, frame loads on the frame
#: elements, shell loads on the area elements) follow its visibility, so the
#: two are toggled together.  Shared by the direct toggle handlers and
#: :meth:`MainWindow._sync_display_toggles` so the association lives in one
#: place.
_SKELETON_LOAD_GLYPHS = {
    "nodes": "loads_nodes",
    "frames": "loads_frames",
    "shells": "loads_shells",
}


# ── Toolbar icon map ─────────────────────────────────────────────────
#: Action key → packaged icon name (see :data:`fea_toolkit.gui.icons.FILES`).
_ACTION_ICONS = {
    "file.open": "open",
    "file.open_project": "open_project",
    "file.open_example": "open_examples",
    "file.save_project": "save_project",
    "file.save_results": "save_results",
    "analysis.run": "static",
    "analysis.stop": "stop",
    "view.fit": "zoom_extents",
    "view.reset_view": "reset_view",
    "view.cycle_orientation": "cycle",
    "model.mesh": "mesh",
    "decoration.centreline": "centreline",
    "decoration.deformed": "deflected",
    "decoration.animated": "animated",
    "decoration.extrusions": "extrusions",
    "decoration.loads": "loads",
    "decoration.force": "forces_1d",
    "decoration.shell": "forces_2d",
}


def _two_state_icon(off_name: str, on_name: str) -> QIcon:
    """A single ``QIcon`` that swaps between two SVGs by checked (On/Off) state.

    The Off state shows when a checkable action is unchecked; the On state when
    it is checked.  Used for the single/quad toggle and the maximise/restore
    toggle, which are one button whose icon reflects its state.
    """
    qicon = QIcon()
    qicon.addFile(icon_path(off_name), QSize(), QIcon.Mode.Normal, QIcon.State.Off)
    qicon.addFile(icon_path(on_name), QSize(), QIcon.Mode.Normal, QIcon.State.On)
    return qicon


def _menu_header(text: str) -> QAction:
    """A disabled menu action used as a section heading in a menu."""
    action = QAction(tr(text))
    action.setEnabled(False)
    return action


def _entity_identity(entity: Any) -> tuple[Optional[str], Optional[str]]:
    """Locate *entity* in the viewport as ``(attribute_name, value)``.

    Frame elements, area elements and nodes each carry their SAP2000 label in
    a differently-named attribute; everything else in the tree (materials,
    sections, load definitions) has no geometry of its own, so it returns
    ``(None, None)`` and is not highlighted.
    """
    for attr in ("elem_id", "area_id", "node_id", "link_id"):
        value = getattr(entity, attr, None)
        if value:
            return attr, str(value)
    return None, None


def _model_file_format(path: str, chosen_filter: str) -> tuple[str, str]:
    """Resolve a save-model format from *path* and the chosen dialog filter.

    An explicit extension in *path* wins; otherwise the selected filter decides
    and its canonical extension is appended.  ``"h5"`` covers both ``.h5`` and
    ``.hdf5`` (:func:`~fea_toolkit.io.stage_writer.write_model_stages` accepts
    ``fmt="h5"`` for either).
    """
    lower = path.lower()
    if lower.endswith(".json"):
        return "json", path
    if lower.endswith(".npz"):
        return "npz", path
    if lower.endswith((".h5", ".hdf5")):
        return "h5", path
    if "JSON" in chosen_filter:
        return "json", path + ".json"
    if "NPZ" in chosen_filter:
        return "npz", path + ".npz"
    return "h5", path + ".h5"


class _NldStepHistory:
    """Lazy per-step displacement frames for a nonlinear-dynamic result.

    A transient history is one 2-D array per node (``(n_steps, 3)``).  The
    per-step ``{node_id: (dx, dy, dz)}`` dicts an animation frame needs are
    materialised one at a time by :meth:`frame` — never eagerly — so a large
    model's history costs one array per node, not one dict per step.
    """

    __slots__ = ("_arrays",)

    def __init__(self, arrays: dict) -> None:
        self._arrays = arrays

    def __len__(self) -> int:
        return max((a.shape[0] for a in self._arrays.values()), default=0)

    def __bool__(self) -> bool:
        return self.__len__() > 0

    def frame(self, k: int) -> dict:
        """The ``{node_id: (dx, dy, dz)}`` field at step *k*."""
        field: dict = {}
        for node_id, arr in self._arrays.items():
            if k >= arr.shape[0]:
                continue
            field[node_id] = np.array([arr[k, 0], arr[k, 1], arr[k, 2]], dtype=float)
        return field

    def peak_frame(self) -> dict:
        """The step whose largest nodal displacement norm is greatest.

        Each node's displacement norms are computed once with NumPy over its
        whole history, then reduced per step across nodes — so an empty history
        returns ``{}`` and the *first* maximum step wins, exactly as the
        per-step / per-node loop did.
        """
        n_steps = self.__len__()
        if n_steps == 0:
            return {}
        step_max = np.full(n_steps, -np.inf)
        for arr in self._arrays.values():
            if arr.shape[0] == 0:
                continue
            norms = np.linalg.norm(arr[: arr.shape[0], :3], axis=1)
            step_max[: arr.shape[0]] = np.maximum(step_max[: arr.shape[0]], norms)
        return self.frame(int(np.argmax(step_max)))


def _frame_disp_norm(frame: dict) -> float:
    """The largest nodal displacement magnitude in a per-step frame."""
    if not frame:
        return 0.0
    best = 0.0
    for value in frame.values():
        arr = np.asarray(value, dtype=float)
        if arr.size >= 3:
            best = max(best, float(np.linalg.norm(arr[:3])))
        elif arr.size == 2:
            best = max(best, float(np.linalg.norm(arr[:2])))
    return best


def _step_frame_at(frames: Any, k: int) -> dict:
    """The per-step frame at index *k* — for a list or an :class:`_NldStepHistory`."""
    if isinstance(frames, _NldStepHistory):
        return frames.frame(k)
    return frames[k]


def _peak_step_frame(frames: Any) -> dict:
    """The step frame with the largest nodal displacement norm, else ``{}``."""
    if isinstance(frames, _NldStepHistory):
        return frames.peak_frame()
    if not frames:
        return {}
    return max(frames, key=_frame_disp_norm)


class MainWindow(QMainWindow):
    """Top-level window hosting the 3-D viewport and the application chrome.

    Args:
        model: Optional model to render immediately -- a ``SAPModelData``, a
            ``MeshModel`` or an ``AnalysisBuilder``.
        parent: Optional Qt parent widget.
    """

    def __init__(self, model: Optional[Any] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        # Accept a drag-and-drop of a results archive (.npz / .h5 / .hdf5).
        self.setAcceptDrops(True)

        self._model: Any = None
        self._session = Session()
        self._source_label = ""
        self._external_combinations: dict = {}
        self._viewer: Any = None
        self._interactor: Any = None
        self._quad: Any = None
        self._backend: Any = None
        self._selection_index: Any = None
        self._interaction: Any = None
        self._mouse_filter: Any = None
        #: The modeless object-report dialog and the ``label -> report`` resolver
        #: that keeps it live while the user selects other members.
        self._object_report_dialog: Any = None
        self._object_report_resolver: Any = None
        #: The frame label the live object report is showing, retained apart from
        #: the tree selection so a case/view switch can re-resolve the same member
        #: even when the selection no longer pins a single frame.
        self._object_report_label: Optional[str] = None
        #: The active colour-by field (``None`` = default section colouring).
        self._color_field: Optional[str] = None
        #: The camera and hidden set right after ``View ▸ Reset view``, so
        #: ``closeEvent`` can tell an unchanged view from one the user has moved.
        self._reset_view_baseline: Optional[tuple] = None
        #: The active decoration (see :meth:`_set_view_mode`) — ``"centreline"``
        #: by default, or one of extrusions / loads / force / shell / deformed /
        #: animated.  The toolbar radio buttons and the menu toggles are kept in
        #: step by :meth:`_sync_view_mode_actions`.
        self._view_mode = "centreline"
        self._decoration_actions: dict = {}
        #: Panel objectNames shown before the last "maximise view" — so a restore
        #: never re-opens a panel the user had already closed.
        self._panels_visible_before: set = set()
        #: ``(label_widget, msgid)`` pairs from the config dialog, for live retranslate.
        self._config_labels: list = []
        #: ``(menu, msgid)`` pairs for the menu-bar titles, for live retranslate.
        self._menu_titles: list = []
        #: Whether a saved window geometry was restored (read by ``app.main``).
        self.restored_geometry = False
        #: Whether a saved dock layout was restored (drives ``showEvent`` sizing).
        self._restored_layout = False
        self._policy, self._display, self._policy_notes = load_gui_settings()
        set_language(self._display.language)
        self._apply_layout_direction(self._display.language)
        self._theme, self._theme_notes = load_theme_settings()
        #: Recently-opened paths (most-recent-first), for File ▸ Open Recent.
        self._recent, self._recent_notes = load_recent_files()
        #: A support-style change made while supports are hidden — re-showing
        #: them must rebuild (not just re-show stale glyphs).
        self._restraint_style_dirty = False
        #: A spring-style change made while springs are hidden — re-showing
        #: them must rebuild (not just re-show stale glyphs).
        self._spring_style_dirty = False
        self._cursor_timer: Optional[QTimer] = None
        self._interaction_enabled = False
        self._actions: dict = {}
        self._stack: Any = None
        self._table_page: Any = None
        self._figure_page: Any = None
        self._figure_canvases: dict = {}
        self._anim_timer: Optional[QTimer] = None
        self._anim_displacements: dict = {}
        self._anim_base_scale: float = 1.0
        self._anim_peak_frame: dict = {}
        self._anim_phase: float = 0.0
        self._anim_frames: list = []
        self._anim_frame_index: int = 0
        self._anim_step_mode: bool = False
        self._anim_times: list = []
        self._nld_frames: dict = {}
        self._nld_times: dict = {}
        self._results_presenter = ResultsPresenter(
            self._session,
            self.log,
            lambda view: self._show_view(view, rebuild_tree=True),
            self.show_model,
            self._nld_step_frames,
            self._nld_frames,
            self._nld_times,
            self._set_view_actions_enabled,
        )
        self._project_controller = ProjectController()
        self._recipe_controller = RecipeController(self)
        #: The modeless "Open example" chooser (builders + benchmarks), built
        #: eagerly in :meth:`_build_docks`.
        self._example_dialog: Any = None

        self._create_viewport()
        self._create_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_docks()
        self.restored_geometry = self._restore_window_state()
        self._build_status_bar()
        self._set_model_actions_enabled(False)
        self._set_analysis_actions_enabled()
        self._set_view_actions_enabled()
        self._decorate_view()
        self._apply_theme()
        for note in [*self._policy_notes, *self._theme_notes, *self._recent_notes]:
            self.log(note, "warn")
        self._log_opensees_runtime()
        button = "Left-click" if self._policy.pick_button == "left" else "Right-click"
        marquee = self._policy.marquee_modifier.capitalize()
        add = self._policy.marquee_add_modifier.capitalize()
        remove = self._policy.marquee_remove_modifier.capitalize()
        self.log(
            f"Ready.  {button} an element to select it; drag to orbit.  "
            f"{marquee}+drag marquee-selects ({add}: add, {remove}: remove)."
        )

        if model is not None:
            self._remember_source(model)
            self.show_model(model)

    def _apply_theme(self) -> None:
        """Apply the ``theme`` settings as one style-sheet string, if any.

        The panel colour is resolved here (not in ``settings.py``) because only
        Qt can decide whether a colour name is valid; an invalid value is
        reported rather than silently ignored by the style engine.
        """
        colour = self._theme.panel_colour
        if not colour:
            return
        from qtpy.QtGui import QColor

        if not QColor(colour).isValid():
            self.log(f"Theme panel colour {colour!r} is not a valid colour; ignored.", "warn")
            return
        self.setStyleSheet(theme_stylesheet(self._theme))

    def _remember_source(self, model: Any, source: str = "") -> None:
        """Wrap the loaded model in a store and start a fresh list of views.

        The Preprocessor consumes a ``SAPModelData`` and returns a ``MeshModel``,
        and it preprocesses a *copy* — so re-running it from the parsed source is
        always safe, while re-running on a ``MeshModel`` would not be.  Handed a
        ``MeshModel`` or ``AnalysisBuilder`` directly (tests, scripts, a stage
        file) there is nothing to preprocess and the Model-menu actions stay
        disabled; the model still gets a view so the tree and Inspector work.

        Args:
            model: The model about to be displayed.
            source: Human-readable provenance, e.g. the file name.
        """
        from ..io.model_store import InMemoryModelStore
        from ..model.mesh_model import MeshModel
        from ..model.sap_data import SAPModelData

        self._source_label = source
        self._reset_view_baseline = None
        self._session.reset()
        self._external_combinations: dict = {}
        self._reset_session_display()
        if isinstance(model, SAPModelData):
            self._session.store = InMemoryModelStore(model, source=source)
            self._session.views = ViewRegistry(self._session.store)
            self._session.views.add_geometry("unprocessed", "Unprocessed", model, source=source)
            # Let the recipe step dialog seed the ``run_static`` cases editor
            # from this model's own static cases.
            panel = self._recipe_controller.panel
            if panel is not None:
                panel.set_model_data(model)
        elif isinstance(model, MeshModel):
            self._session.views.add_geometry("processed", "Processed", model, source=source)

    # ── Viewport ────────────────────────────────────────────────────

    def _create_viewport(self) -> None:
        """Create the quad view (four PyVistaQt viewports) and its render backend.

        The central area is a stacked widget: page 0 is the 3-D viewport — now a
        2×2 grid of ``QtInteractor``s (iso / front / top / side) sharing one
        scene — and pages 1 and 2 are created lazily for a table view and a
        figure view (P30 phase C) — a model view draws geometry, but a ``check``
        step produces a table and a ``chart`` step a figure, neither of which
        belongs in the viewport.
        """
        # Quad-view-ready container (roadmap design rule 10), now holding the
        # 2×2 grid rather than a single viewport.
        self._viewport_container = QWidget(self)
        self._viewport_layout = QVBoxLayout(self._viewport_container)
        self._viewport_layout.setContentsMargins(0, 0, 0, 0)

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._viewport_container)  # page 0: the viewport
        self.setCentralWidget(self._stack)

        # The primary (isometric) viewport keeps the ``_interactor`` /
        # ``_backend`` names the rest of the window and its tests rely on; the
        # other three viewports mirror its scene through the same backend.
        self._quad = QuadViewport(self._viewport_container)
        self._viewport_layout.addWidget(self._quad)
        self._interactor = self._quad.primary_interactor
        self._backend = self._quad.backend
        self._create_interaction()
        self._quad.install_camera_sync()
        self._quad.set_single_view(self._display.single_view)

    # ── Picking (viewport -> tree) ───────────────────────────────────

    def _create_interaction(self) -> None:
        """Wire viewport gestures to selection, per the interaction policy.

        The gesture comes from a **Qt event filter** (`views/qt_mouse.py`), not
        from VTK observers: measured on macOS, the widget forwards a press to
        the interactor but never the matching release, so a release-driven
        gesture as a VTK observer can never complete (`docs/dev_notes.md`).

        Every viewport gets its own picker (so a click in any of the four
        selects), each forwarding to the same handlers after marking itself the
        active view.  The primary keeps the ``_interaction`` / ``_mouse_filter``
        names the pick tests drive directly.
        """
        self._secondary_interactions: list = []
        for index, interactor in enumerate(self._quad.interactors):
            interaction = ViewportInteraction(
                interactor,
                policy=self._policy,
                on_pick=self._make_pick_handler(index),
                node_actors=lambda plotter=interactor: self._backend.actors_in("nodes", plotter),
                on_marquee=self._make_marquee_handler(index),
            )
            mouse_filter = install_mouse_filter(
                interactor,
                interaction,
                self,
                on_context_menu=self._make_context_menu_handler(index, interaction),
            )
            if index == 0:
                self._interaction = interaction
                self._mouse_filter = mouse_filter
            else:
                self._secondary_interactions.append((interactor, interaction, mouse_filter))

    def _make_pick_handler(self, index: int):
        """Return an ``on_pick`` that marks viewport *index* active, then picks."""

        def _handle(result: PickResult) -> None:
            self._quad.set_active(index)
            self._on_viewport_pick(result)

        return _handle

    def _make_marquee_handler(self, index: int):
        """Return an ``on_marquee`` that marks viewport *index* active, then selects."""

        def _handle(start: tuple, end: tuple, modifiers: tuple = ()) -> None:
            self._quad.set_active(index)
            self._on_marquee(start, end, modifiers)

        return _handle

    def _make_context_menu_handler(self, index: int, interaction: Any):
        """Return an ``on_context_menu`` that marks viewport *index* active first.

        The callback receives ``(global_pos, device_xy)`` for the clean
        right-click; the device coordinates are what let the handler pick the
        object under the cursor for a results report.
        """

        def _handle(global_pos: Any, device_xy: Any) -> None:
            self._quad.set_active(index)
            self._on_viewport_context_menu(global_pos, device_xy, interaction)

        return _handle

    def _on_viewport_pick(self, result: PickResult) -> None:
        """Apply a click to the selection: replace, add, toggle, or clear.

        Args:
            result: The pick from the interaction adapter (``hit`` is ``False``
                when the click met no geometry).  ``result.modifiers`` decides
                the action -- empty for replace, the policy's add / toggle
                modifiers otherwise.
        """
        if self._viewer is None or self._selection_index is None:
            return
        category = self._backend.category_of_actor(result.actor) if result.hit else None
        label = self._selection_index.label(category, result.index) if category else None
        if label is None:
            # A click on empty space clears -- unless a modifier is holding the
            # current selection open.
            if not result.modifiers:
                self._clear_selection()
            return
        group_key = self._selection_index.group_key(category)
        if self._select_entity_in_tree(group_key, label, modifiers=result.modifiers):
            noun = CATEGORY_NOUNS.get(category, "entity")
            self.log(f"Selected {noun} {label} in the tree from the viewport.")

    def _clear_selection(self) -> None:
        """Empty the inspector, the tree selection and the viewport highlight."""
        self._inspector.show_object(None)
        if self._viewer is not None:
            self._viewer.clear_highlights()
        selection = self._tree_view.selectionModel()
        if selection is not None:
            selection.clear()

    def _select_entity_in_tree(self, group_key: str, label: str, modifiers: tuple = ()) -> bool:
        """Select the row for *label* with the flag *modifiers* imply.

        Expand *group_key*, apply a replace / add / toggle to the tree selection
        and scroll the row into view.  Selecting the row drives the inspector and
        the viewport highlight through the ordinary tree wiring.

        Args:
            group_key: Group key, e.g. ``"frame_elements"``.
            label: The entity's SAP label.
            modifiers: Canonical modifier names held at the pick; the policy's
                add / toggle modifier decide the selection flag, empty means
                replace.

        Returns:
            ``True`` when the row existed and was selected.
        """
        index = self._tree_model.index_for(group_key, label)
        if index is None:
            return False
        self._tree_view.expand(index.parent())
        model = self._tree_view.selectionModel()
        if self._policy.toggle_modifier in modifiers:
            flag = QItemSelectionModel.SelectionFlag.Toggle
        elif self._policy.add_modifier in modifiers:
            flag = QItemSelectionModel.SelectionFlag.Select
        else:
            flag = QItemSelectionModel.SelectionFlag.ClearAndSelect
        model.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        model.select(index, flag)
        self._tree_view.scrollTo(index)
        return True

    # ── Multi-selection (viewport -> tree -> Selection) ───────────────

    def _on_marquee(self, start: tuple, end: tuple, modifiers: tuple = ()) -> None:
        """Rubber-band select what the drag rectangle encloses or touches.

        A left-to-right drag is a *window* marquee (only fully-enclosed entities);
        a right-to-left drag is a *crossing* marquee (whatever the box touches).
        The modifiers held alongside the marquee decide replace / union /
        difference (see :func:`fea_toolkit.gui.controllers.interaction.marquee_mode`).

        Args:
            start, end: Rectangle corners in VTK *device* pixels (bottom-left
                origin), the drag's anchor and release.
            modifiers: Canonical modifier names held at the press.
        """
        if self._viewer is None or self._selection_index is None:
            return
        x0, y0 = start
        x1, y1 = end
        if abs(x1 - x0) < 3 or abs(y1 - y0) < 3:
            return  # a click-sized box is a pick, not a marquee
        window = x1 >= x0  # left-to-right -> window, right-to-left -> crossing
        frames, areas, nodes, links = self._marquee_entities(x0, y0, x1, y1, window)

        mode = marquee_mode(self._policy, modifiers)
        if mode in ("union", "difference"):
            current_frames, current_areas, current_nodes, current_links = self._selected_entities()
            if mode == "union":
                frames = current_frames | frames
                areas = current_areas | areas
                nodes = current_nodes | nodes
                links = current_links | links
            else:
                frames = current_frames - frames
                areas = current_areas - areas
                nodes = current_nodes - nodes
                links = current_links - links
        self._select_many(frames, areas, nodes, links)
        total = len(frames) + len(areas) + len(nodes) + len(links)
        kind = "window" if window else "crossing"
        verb = {"replace": "selected", "union": "added", "difference": "removed"}[mode]
        self.log(f"Marquee ({kind}) {verb} {total} entit{'y' if total == 1 else 'ies'}.")

    def _marquee_entities(self, x0: float, y0: float, x1: float, y1: float, window: bool) -> tuple:
        """``(frame_ids, area_ids, node_ids, link_ids)`` sets inside the rectangle.

        A *window* marquee keeps only what is fully enclosed; a *crossing* marquee
        keeps whatever the rectangle touches.  A link is tested by its drawn
        centreline (a zero-length link's stub degenerates to a point); a spring
        rides its node's position.
        """
        import vtk

        renderer = self._quad.active_interactor.renderer

        def project(world: Any) -> tuple:
            coord = vtk.vtkCoordinate()
            coord.SetCoordinateSystemToWorld()
            coord.SetValue(*[float(v) for v in world])
            disp = coord.GetComputedDisplayValue(renderer)
            return float(disp[0]), float(disp[1])

        index = self._selection_index
        frame_test = segment_inside_rect if window else segment_hits_rect
        area_test = polygon_inside_rect if window else polygon_hits_rect
        frames = {
            f.elem_id
            for f in index.frames
            if frame_test(*project(f.start), *project(f.end), x0, y0, x1, y1)
        }
        areas = {
            s.area_id
            for s in index.shells
            if area_test([project(v) for v in s.vertices], x0, y0, x1, y1)
        }
        nodes = {
            n.node_id for n in index.nodes if point_in_rect(*project(n.position), x0, y0, x1, y1)
        }
        links = set()
        for link in index.links:
            a = project(link.start)
            if link.zero_length:
                hit = point_in_rect(*a, x0, y0, x1, y1)
            else:
                b = project(link.end)
                hit = frame_test(*a, *b, x0, y0, x1, y1)
            if hit:
                links.add(link.link_id)
        # Springs are node-scoped: a marquee that touches a spring selects its node.
        nodes |= {
            s.node_id for s in index.springs if point_in_rect(*project(s.position), x0, y0, x1, y1)
        }
        return frames, areas, nodes, links

    def _select_many(self, frames: set, areas: set, nodes: set, links: set) -> None:
        """Replace the tree selection with *frames* / *areas* / *nodes* / *links*."""
        model = self._tree_view.selectionModel()
        if model is None:
            return
        model.clearSelection()
        entities = (
            [("frame_elements", label) for label in sorted(frames)]
            + [("area_elements", label) for label in sorted(areas)]
            + [("nodes", label) for label in sorted(nodes)]
            + [("links", label) for label in sorted(links)]
        )
        # A selected node also selects its spring row — a spring is node-scoped.
        if self._selection_index is not None:
            spring_nodes = {s.node_id for s in self._selection_index.springs}
            entities += [("springs", nid) for nid in sorted(nodes) if nid in spring_nodes]
        selection = QItemSelection()
        last_index = None
        for group_key, label in entities:
            index = self._tree_model.index_for(group_key, label)
            if index is None:
                continue
            self._tree_view.expand(index.parent())
            selection.append(QItemSelectionRange(index))
            last_index = index
        if last_index is not None:
            model.setCurrentIndex(last_index, QItemSelectionModel.SelectionFlag.NoUpdate)
        model.select(selection, QItemSelectionModel.SelectionFlag.Select)

    def _selected_entities(self) -> tuple:
        """``(frame_ids, area_ids, node_ids, link_ids)`` sets for the selection.

        A spring row (category ``"springs"``) contributes its node id, so a
        selected spring is scoped as its node — a spring is a node condition.
        """
        frames: set = set()
        areas: set = set()
        nodes: set = set()
        links: set = set()
        model = self._tree_view.selectionModel()
        if model is None:
            return frames, areas, nodes, links
        for index in model.selectedIndexes():
            if index.column() != 0:
                continue
            group = self._tree_model._group_of(index)
            if group is None:
                continue
            category = _GROUP_CATEGORY.get(group.key)
            if category is None:
                continue
            entity = index.data(Qt.ItemDataRole.UserRole)
            label = (
                getattr(entity, "elem_id", None)
                or getattr(entity, "area_id", None)
                or getattr(entity, "node_id", None)
                or getattr(entity, "link_id", None)
            )
            if label is None:
                continue
            ({"frames": frames, "shells": areas, "nodes": nodes, "links": links, "springs": nodes})[
                category
            ].add(str(label))
        return frames, areas, nodes, links

    def _refresh_selection_highlight(self) -> None:
        """Re-highlight the viewport to match the full tree selection."""
        if self._viewer is None:
            return
        frames, areas, nodes, links = self._selected_entities()
        self._viewer.clear_highlights()
        if frames or areas or links:
            self._viewer.highlight_elements(
                frame_ids=sorted(frames),
                area_ids=sorted(areas),
                link_ids=sorted(links),
                color=_SELECT_COLOR,
            )
        if nodes:
            self._viewer.highlight_nodes(sorted(nodes), color=_SELECT_NODE_COLOR)
            # Also highlight the spring glyphs on the selected nodes (a spring is
            # node-scoped); this no-ops for nodes without a spring.
            self._viewer.highlight_springs(sorted(nodes), color=_SELECT_NODE_COLOR)

    def _on_selection_changed(self, *_args) -> None:
        """Keep the viewport highlight and a live object report in step."""
        self._refresh_selection_highlight()
        self._refresh_object_report()

    def current_selection(self) -> Optional[Any]:
        """The current visual selection as a ``Selection``, or ``None``.

        Collapses the selected tree rows into a scoping ``Selection`` a workflow
        step (or a duplicate view) can take.  Best-effort: ``element_ids`` is
        shared between frames and areas, so a frame id that collides with an
        area id cannot be told apart once collapsed -- the same ambiguity the
        expression grammar has.  Links go to ``link_ids``; a selected spring
        contributes its node to ``node_ids`` (a spring is node-scoped).
        """
        frames, areas, nodes, links = self._selected_entities()
        if not (frames or areas or nodes or links):
            return None
        from ..model.selection import Selection

        types = []
        if frames:
            types.append("Frame")
        if areas:
            types.append("Area")
        if nodes:
            types.append("Node")
        if links:
            types.append("Link")
        return Selection(
            element_types=types,
            element_ids=sorted(frames | areas) or None,
            node_ids=sorted(nodes) or None,
            link_ids=sorted(links) or None,
        )

    # ── Tree context menu (colour-by + entity set arithmetic) ─────────

    def _on_tree_context_menu(self, pos) -> None:
        """Open a context menu for the tree row under *pos*.

        A **group** row (Materials, Sections, Stories, Frame Elements, Area
        Elements) offers *Colour by …*; an **entity** row offers Hide / Isolate
        and Add / Remove / Invert in selection, scoped to what that entity names.
        """
        index = self._tree_view.indexAt(pos)
        if not index.isValid():
            return
        if self._tree_model._is_group(index):
            self._group_context_menu(index, pos)
        else:
            self._entity_context_menu(index, pos)

    def _available_colour_fields(self) -> set:
        """The colour-by fields the displayed model can actually resolve."""
        model = self._model
        if model is None:
            return set()
        fields = {"section"}
        if getattr(model, "sections", {}) or {}:
            fields.add("material")
        if story_levels(model):
            fields.add("story")
            fields.add("nearest_story")
        return fields

    def _group_context_menu(self, index, pos) -> None:
        """Colour-by menu for a group row (see :meth:`_on_tree_context_menu`)."""
        group = self._tree_model._group_of(index)
        if group is None or group.key not in _COLOURABLE_GROUPS:
            return
        menu = QMenu(self)
        available = self._available_colour_fields()
        for field in COLOUR_FIELDS:
            if field not in available:
                continue
            action = menu.addAction(f"Colour by {FIELD_LABELS[field]}")
            action.setCheckable(True)
            action.setChecked(self._color_field == field)
            action.triggered.connect(lambda _checked=False, f=field: self._set_colour_field(f))
        if not available:
            menu.addAction("Colour by (nothing to colour by)").setEnabled(False)
        menu.exec(self._tree_view.viewport().mapToGlobal(pos))

    def _set_colour_field(self, field: str) -> None:
        """Recolour the display by *field* (``"material"`` / ``"section"`` / ``"story"``)."""
        self._color_field = field
        self._refresh_display()
        self.log(f"Coloured elements by {FIELD_LABELS[field].lower()}.")

    def _entity_context_menu(self, index, pos) -> None:
        """Hide / Isolate / selection arithmetic for an entity row."""
        group = self._tree_model._group_of(index)
        entity = index.data(Qt.ItemDataRole.UserRole)
        if group is None or entity is None:
            return
        if group.key == "selections":
            scope = self._named_selection_scope(entity)
        else:
            scope = self._entity_scope(group, entity)
        if scope is None:
            return
        frames, areas, nodes, links = scope
        refs = (
            {f"Frame:{fid}" for fid in frames}
            | {f"Area:{aid}" for aid in areas}
            | {f"Link:{lid}" for lid in links}
        )
        if self._selection_index is not None:
            # A scoped node that carries a spring hides/isolates as
            # ``Spring:<node_id>`` — the same spelling the global selection
            # actions use.  Ordinary (spring-less) nodes stay nodes.
            spring_nodes = {s.node_id for s in self._selection_index.springs}
            refs |= {f"Spring:{nid}" for nid in nodes if nid in spring_nodes}

        menu = QMenu(self)
        hide = menu.addAction("Hide")
        hide.setEnabled(bool(refs))
        hide.triggered.connect(lambda: self._hide_scope(refs))
        isolate = menu.addAction("Isolate")
        isolate.setEnabled(bool(refs))
        isolate.triggered.connect(lambda: self._isolate_scope(refs))
        menu.addSeparator()
        add = menu.addAction("Add to selection")
        add.setEnabled(bool(frames or areas or nodes or links))
        add.triggered.connect(lambda: self._tree_selection_op("union", frames, areas, nodes, links))
        remove = menu.addAction("Remove from selection")
        remove.setEnabled(bool(frames or areas or nodes or links))
        remove.triggered.connect(
            lambda: self._tree_selection_op("difference", frames, areas, nodes, links)
        )
        invert = menu.addAction("Invert in selection")
        invert.setEnabled(bool(frames or areas or nodes or links))
        invert.triggered.connect(
            lambda: self._tree_selection_op("toggle", frames, areas, nodes, links)
        )
        menu.addSeparator()
        show_all = menu.addAction("Show all")
        show_all.triggered.connect(self._on_show_all)
        if group.key == "selections":
            menu.addSeparator()
            name = getattr(entity, "name", None)
            delete = menu.addAction("Delete selection")
            delete.setEnabled(bool(name))
            delete.triggered.connect(lambda: self._delete_named_selection(name))
        menu.exec(self._tree_view.viewport().mapToGlobal(pos))

    def _entity_scope(self, group, entity) -> Optional[tuple[set, set, set, set]]:
        """``(frame_ids, area_ids, node_ids, link_ids)`` the *entity* names, or ``None``.

        A frame / area / node / link / spring row names a single entity; a
        material, section or story row names every drawable element carrying
        that attribute.  A spring row contributes its node (node-scoped).
        """
        key = group.key
        if key in ("frame_elements", "area_elements", "nodes", "links", "springs"):
            attr, value = _entity_identity(entity)
            if attr is None or value is None:
                return None
            if attr == "elem_id":
                return {str(value)}, set(), set(), set()
            if attr == "area_id":
                return set(), {str(value)}, set(), set()
            if attr == "link_id":
                return set(), set(), set(), {str(value)}
            return set(), set(), {str(value)}, set()  # node_id — node or spring
        field = {"materials": "material", "sections": "section", "stories": "story"}.get(key)
        if field is None:
            return None
        name = getattr(entity, "name", None)
        if not name:
            return None
        name = str(name)
        frames = {eid for eid, label in frame_labels(self._model, field).items() if label == name}
        areas = {aid for aid, label in shell_labels(self._model, field).items() if label == name}
        return frames, areas, set(), set()

    def _named_selection_scope(self, named) -> tuple[set, set, set, set]:
        """``(frames, areas, nodes, links)`` a named selection resolves to.

        A named selection is resolved against the displayed model: its explicit
        element / node picks plus any criteria (sections, materials, story, …)
        expand into bare-id sets — the same shape :meth:`_entity_scope` returns,
        so the selection-arithmetic menu actions treat it like an entity row.
        An unresolvable selection yields four empty sets.
        """
        model = self._model
        if model is None or named is None:
            return set(), set(), set(), set()
        from ..model.named_selection import resolve_named_selections
        from ..model.selection import Selection

        try:
            resolved = resolve_named_selections(
                Selection(selections=[named.name]),
                self._session.named_selections,
                model,
            )
        except ValueError:
            self.log(f"Named selection {named.name!r} could not be resolved.", "warn")
            return set(), set(), set(), set()
        return (
            set(resolved.get_frame_ids(model)),
            set(resolved.get_area_ids(model)),
            set(resolved.get_node_ids(model)),
            set(resolved.get_link_ids(model)),
        )

    def _delete_named_selection(self, name) -> None:
        """Remove the named selection *name* and rebuild the **Selections** group.

        The inverse of **Model ▸ Name selection…**: drops the entry from
        :attr:`Session.named_selections` and refreshes the tree, so the deleted
        selection no longer appears (and a step referencing it can no longer
        resolve it).  A name that is not present is a no-op that only logs.
        """
        if name in self._session.named_selections:
            del self._session.named_selections[name]
            self._rebuild_tree()
            self.log(f"Deleted selection {name!r}.")
        else:
            self.log(f"Selection {name!r} no longer exists.", "warn")

    def _tree_selection_op(self, op: str, frames: set, areas: set, nodes: set, links: set) -> None:
        """Apply a set operation between the selection and the named entities."""
        current = self._selected_entities()
        self._select_many(*selection_set_op(current, (frames, areas, nodes, links), op))
        verbs = {
            "union": "Added",
            "difference": "Removed",
            "toggle": "Toggled",
            "replace": "Selected",
        }
        self.log(f"{verbs[op]} selection.")

    # ── Selection read-outs and the context menu ──────────────────────

    def _on_copy_selection(self) -> None:
        """Copy the current selection to the clipboard as a selection expression."""
        selection = self.current_selection()
        if selection is None:
            self.log("Nothing selected to copy.", "warn")
            return
        expr = selection.to_string()
        QGuiApplication.clipboard().setText(expr)
        self.log(f"Copied selection: {expr}")

    def _on_selection_weight(self) -> None:
        """Report the self-weight of the current selection in a dialog."""
        selection = self.current_selection()
        if selection is None or self._model is None:
            self.log("Nothing selected to weigh.", "warn")
            return
        from ..model.self_weight import selection_weight

        weight = selection_weight(self._model, selection)
        if weight.count == 0:
            self.log(
                "The selection has no weightable elements (nodes only, or no "
                "section/material with a unit weight).",
                "warn",
            )
            return
        message = (
            f"{weight.frame_count} frame(s), {weight.area_count} area(s)\n\n"
            f"Frame weight:  {weight.frame_weight:.4g} {weight.unit}\n"
            f"Area weight:   {weight.area_weight:.4g} {weight.unit}\n"
            f"Total weight:  {weight.total:.4g} {weight.unit}"
        )
        QMessageBox.information(self, "Selection weight", message)

    def _on_viewport_context_menu(self, global_pos: Any, device_xy: Any, interaction: Any) -> None:
        """Open a context menu for the selection and the object under the cursor.

        The right button reaches here only when it is not the policy's pick
        button (see ``views/qt_mouse.py``), so a ``right_click`` preset keeps its
        button for selection and never opens the menu.  *device_xy* is the click
        in VTK device pixels, so the object under the cursor can be picked and
        reported on rather than only the current selection.
        """
        menu = self._build_viewport_context_menu(device_xy, interaction)
        menu.exec(global_pos)

    def _build_viewport_context_menu(self, device_xy: Any, interaction: Any) -> QMenu:
        """Build (but do not show) the viewport context menu.

        Kept apart from :meth:`exec` so the menu's contents — and, in particular,
        that triggering the report action hands the assembled table to the
        dialog — are testable without the modal loop.
        """
        menu = QMenu(self)
        has_selection = self.current_selection() is not None

        copy_action = menu.addAction("Copy selection")
        copy_action.setEnabled(has_selection)
        copy_action.triggered.connect(self._on_copy_selection)

        weight_action = menu.addAction("Mass / weight of selection…")
        weight_action.setEnabled(has_selection)
        weight_action.triggered.connect(self._on_selection_weight)

        report = self._report_for_pick(interaction, device_xy)
        if report is not None:
            action_label, table, units, scopes, diagram = report[:5]
            resolver = report[5] if len(report) > 5 else None
            label = report[6] if len(report) > 6 else None
            report_action = menu.addAction(action_label)

            def _trigger(
                _checked=False,
                t=table,
                u=units,
                s=scopes,
                d=diagram,
                r=resolver,
                picked_label=label,
            ):
                # The picked label is handed to _show_object_report, which records
                # it only when it opens the report — building (and possibly
                # dismissing) the menu must not move the retained label the live
                # dialog follows.
                self._show_object_report(t, u, s, d, resolver=r, label=picked_label)

            report_action.triggered.connect(_trigger)

        reaction = self._reaction_for_pick(interaction, device_xy)
        if reaction is not None:
            action_label, table, units, _scopes, _diagram = reaction
            reaction_action = menu.addAction(action_label)

            def _trigger_reaction(_checked=False, t=table, u=units):
                self._show_object_report(t, u, None, None)

            reaction_action.triggered.connect(_trigger_reaction)

        history = self._hysteresis_for_pick(interaction, device_xy)
        if history is not None:
            history_label, history_kind, history_payload = history
            history_action = menu.addAction(history_label)
            history_action.triggered.connect(
                lambda _checked=False, k=history_kind, p=history_payload: self._show_history_chart(
                    k, p
                )
            )

        menu.addSeparator()
        menu.addAction(self._actions["view.hide_selected"])
        menu.addAction(self._actions["view.isolate_selected"])
        menu.addAction(self._actions["view.show_all"])

        return menu

    def _report_for_pick(
        self, interaction: Any, device_xy: Any
    ) -> Optional[tuple[str, Any, str, Optional[dict], Any, Optional[Any], Optional[str]]]:
        """``(action_label, table, units, scopes, diagram_builder[, resolver[, label]])``, or ``None``.

        Reports the object under the cursor — not merely the current selection —
        by picking at *device_xy*.  A frame (member) end-force, node
        six-displacement or area corner-force report is produced, depending on the
        picked category, and only while the active view is a results view that
        recorded that quantity; otherwise this returns ``None`` so the menu omits
        the action.  ``scopes`` is the frame report's ``{label: Table}`` mapping
        (so a split member can offer a ``"Whole member"`` scope) and
        ``diagram_builder`` a ``(scope, quantity) -> Figure`` callable — both
        ``None`` for the node and area reports.  The frame report also returns a
        sixth element, a ``label -> (table, units, scopes, diagram_builder)``
        resolver the modeless dialog uses to follow the selection, and a seventh
        element, the picked frame ``label`` that :meth:`_show_object_report`
        records when the report opens; the node and area reports return the
        five-tuple form.
        """
        if self._viewer is None or self._selection_index is None:
            return None
        result = interaction.pick_at(*device_xy)
        if not result.hit:
            return None
        category = self._backend.category_of_actor(result.actor)
        label = self._selection_index.label(category, result.index) if category else None
        if not category or label is None:
            return None
        active = self._session.views.active
        if active is None or active.kind != RESULTS or not active.case:
            return None
        repository = self._session.views.results(active.key)
        if repository is None:
            return None
        if category == "frames":
            case_name = active.case
            scopes = frame_report_scopes(repository, case_name, label)
            if scopes and "This element" in scopes:

                def diagram(scope="element", quantity="mz"):
                    return frame_diagram_figure(
                        repository, case_name, label, scope=scope, quantity=quantity
                    )

                # The picked label is carried out to the menu action, which hands
                # it to _show_object_report — the only place an open records it —
                # so building the menu (even if then dismissed) never moves the
                # retained label.
                return (
                    "Report end forces…",
                    scopes["This element"],
                    force_unit_label(repository),
                    scopes,
                    diagram,
                    self._frame_report_resolver(),
                    label,
                )
        elif category == "nodes":
            table = node_report(repository, active.case, label)
            if table is not None:
                return "Report displacements…", table, node_units_label(repository), None, None
        elif category == "shells":
            table = area_report(repository, active.case, label)
            if table is not None:
                return "Report corner forces…", table, force_unit_label(repository), None, None
        return None

    def _reaction_for_pick(
        self, interaction: Any, device_xy: Any
    ) -> Optional[tuple[str, Any, str, Optional[dict], Any]]:
        """``(action_label, table, units, scopes, diagram_builder)`` for a node reaction, or ``None``.

        Complements :meth:`_report_for_pick` with the support-node reaction
        table: reactions exist only at restrained (support) nodes, so this
        returns ``None`` for any other category, or for a node the active case
        recorded no reaction for — the menu then omits the action.
        """
        if self._viewer is None or self._selection_index is None:
            return None
        result = interaction.pick_at(*device_xy)
        if not result.hit:
            return None
        category = self._backend.category_of_actor(result.actor)
        if category != "nodes":
            return None
        label = self._selection_index.label(category, result.index)
        if label is None:
            return None
        active = self._session.views.active
        if active is None or active.kind != RESULTS or not active.case:
            return None
        repository = self._session.views.results(active.key)
        if repository is None:
            return None
        table = node_reaction_report(repository, active.case, label)
        if table is None:
            return None
        return "Report reactions…", table, force_unit_label(repository), None, None

    def _hysteresis_for_pick(
        self, interaction: Any, device_xy: Any
    ) -> Optional[tuple[str, str, tuple]]:
        """``(action_label, kind, payload)`` for a pushover history chart, or ``None``.

        Complements :meth:`_report_for_pick` with the per-step (protocol) charts:
        a frame under the cursor in a pushover/cyclic results view offers a
        force-history chart (``kind="force"``), and a node offers a
        displacement-history chart (``kind="node"``) — each read from the
        retained ``pushover/<direction>/<load_type>/…`` per-step arrays, so only
        while the active view recorded that history.  The payload is
        ``(repository, case, label)`` for the opener to consume.
        """
        if self._viewer is None or self._selection_index is None:
            return None
        result = interaction.pick_at(*device_xy)
        if not result.hit:
            return None
        category = self._backend.category_of_actor(result.actor)
        label = self._selection_index.label(category, result.index) if category else None
        if not category or label is None:
            return None
        active = self._session.views.active
        if active is None or active.kind != RESULTS or not active.case:
            return None
        repository = self._session.views.results(active.key)
        if repository is None:
            return None
        case = active.case

        if category == "frames" and has_pushover_forces(repository, case):
            return f"Chart force history ({label})…", "force", (repository, case, label)

        if category == "nodes" and has_pushover_displacements(repository, case):
            return f"Chart displacement history ({label})…", "node", (repository, case, label)

        return None

    def _show_history_chart(self, kind: str, payload: tuple) -> None:
        """Open the picked per-step chart — a force dialog or a node figure."""
        repository, case, label = payload
        if kind == "force":
            self._show_force_history(repository, case, label)
            return
        figure = node_history_figure(repository, case, label)
        if figure is None:
            self.log("No per-step history recorded for that object.", "warn")
            return
        self._results_presenter.show_figure_result(f"Chart displacement history ({label})", figure)

    def _show_force_history(self, repository: Any, case: str, elem_id: str) -> None:
        """Open the force-history dialog for *elem_id* with a component selector."""
        from .views.force_history_dialog import ForceHistoryDialog

        dialog = ForceHistoryDialog(repository, case, elem_id, parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.show()

    def _show_object_report(
        self,
        table: Any,
        units: str,
        scopes: Any = None,
        diagram_builder: Any = None,
        resolver: Any = None,
        label: Optional[str] = None,
    ) -> None:
        """Open the read-only results dialog for *table*, modeless.

        The dialog stays open while the user keeps working, and — when *resolver*
        is supplied (the frame report) — follows the selection: selecting another
        member re-renders the dialog for that member (see
        :meth:`_refresh_object_report`).

        Args:
            table: The default :class:`~fea_toolkit.workflow.steps.Table`.
            units: Optional ``"force · length"`` label shown under the title.
            scopes: Optional ``{label: Table}`` mapping; the dialog renders a
                scope toggle when it carries more than one entry.
            diagram_builder: Optional ``(scope, quantity) -> Figure`` callable
                that builds the frame report's force flag diagram.
            resolver: Optional ``label -> (table, units, scopes, diagram_builder)``
                callable that rebuilds the report for a newly-selected frame.
            label: Optional SAP label of the member this report was opened for.
                Recorded on :attr:`_object_report_label` — the only place an open
                assigns it, so building the context menu never moves the retained
                label the live dialog follows.
        """
        from .views.object_report_dialog import ObjectReportDialog

        if self._object_report_dialog is not None:
            self._object_report_dialog.close()
        dialog = ObjectReportDialog(
            table, units=units, scopes=scopes, diagram_builder=diagram_builder, parent=self
        )
        self._object_report_dialog = dialog
        self._object_report_resolver = resolver
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.destroyed.connect(lambda _obj=None, d=dialog: self._on_object_report_destroyed(d))
        dialog.show()
        if label is not None:
            self._object_report_label = label

    def _on_object_report_destroyed(self, dialog: Any) -> None:
        """Forget a closed (and deleted) object-report dialog.

        Only clears the reference when *dialog* is still the live one — a new
        dialog may have been opened before the old one's deletion lands.
        """
        if dialog is self._object_report_dialog:
            self._object_report_dialog = None
            self._object_report_resolver = None

    def _frame_report_resolver(self) -> Any:
        """A ``label -> (table, units, scopes, diagram_builder)`` for a frame label.

        Re-derives the active results view at call time, so the live dialog
        follows case/view switches as well as the selection.  Returns ``None``
        for a label the active case recorded no forces for.
        """

        def resolve(label: str):
            active = self._session.views.active
            if active is None or active.kind != RESULTS or not active.case:
                return None
            repository = self._session.views.results(active.key)
            if repository is None:
                return None
            scopes = frame_report_scopes(repository, active.case, label)
            if not (scopes and "This element" in scopes):
                return None

            def diagram(scope="element", quantity="mz", _label=label):
                return frame_diagram_figure(
                    repository, active.case, _label, scope=scope, quantity=quantity
                )

            return scopes["This element"], force_unit_label(repository), scopes, diagram

        return resolve

    def _refresh_object_report(self) -> None:
        """Update a live (modeless) object-report dialog for the reported frame.

        The reported frame label is retained separately from the tree selection,
        so a case/view switch re-resolves the *same* member even when the
        selection no longer pins a single frame (or is empty).  The resolver
        re-derives the active results view at call time, so this also follows
        case/view switches.
        """
        dialog = self._object_report_dialog
        if dialog is None or not dialog.isVisible() or self._object_report_resolver is None:
            return
        frames, areas, nodes, _links = self._selected_entities()
        if len(frames) == 1 and not areas and not nodes:
            label = next(iter(frames))
        else:
            label = self._object_report_label
        if label is None:
            return
        report = self._object_report_resolver(label)
        if report is None:
            return
        self._object_report_label = label
        table, units, scopes, diagram_builder = report
        dialog.refresh(table, units, scopes, diagram_builder)

    # ── Actions ─────────────────────────────────────────────────────

    def _real_action(
        self,
        text: str,
        slot: Any,
        *,
        shortcut: Optional[str] = None,
        tip: Optional[str] = None,
    ) -> QAction:
        """Build a connected, enabled action (shared by menus and toolbars)."""
        act = QAction(tr(text), self)
        act.setProperty("_msgid", text)  # English source, for live retranslate
        act.setProperty("_tip_msgid", tip)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        label = tr(text)
        hover = tr(tip) if tip else label
        act.setStatusTip(hover)
        act.setToolTip(hover)
        act.triggered.connect(slot)
        return act

    def _placeholder(self, text: str, milestone: str) -> QAction:
        """Build a disabled placeholder tagged with the milestone that wires it."""
        act = QAction(tr(text), self)
        act.setProperty("_msgid", text)
        tip = f"Available in {milestone}"
        act.setProperty("_tip_msgid", tip)
        act.setStatusTip(tip)
        act.setToolTip(tip)
        act.setEnabled(False)
        return act

    def _toggle_action(
        self,
        text: str,
        slot: Any,
        *,
        tip: Optional[str] = None,
        checked: bool = True,
        enabled: bool = True,
    ) -> QAction:
        """Build a checkable action (a display toggle).

        The geometry toggles start **checked** — the model is drawn unless asked
        otherwise — while a *results* overlay starts unchecked and disabled,
        because it needs a view that can supply the data.
        """
        act = QAction(tr(text), self)
        act.setProperty("_msgid", text)
        act.setProperty("_tip_msgid", tip)
        act.setCheckable(True)
        act.setChecked(checked)
        label = tr(text)
        hover = tr(tip) if tip else label
        act.setStatusTip(hover)
        act.setToolTip(hover)
        act.setEnabled(enabled)
        act.toggled.connect(slot)
        return act

    def _create_actions(self) -> None:
        """Create every action once so menus and toolbars can share them."""
        a = self._actions

        # ── Live in M2 ──
        a["file.open"] = self._real_action(
            "Open", self._on_open, shortcut="Ctrl+O", tip="Open a SAP2000 / ETABS model"
        )
        a["file.open_example"] = self._real_action(
            "Open example\u2026",
            self._on_open_example,
            tip="Open the example models and validated benchmarks (build_model + mesh)",
        )
        a["file.open_results"] = self._real_action(
            "Open results\u2026",
            self._on_open_results,
            tip="Open an NPZ/HDF5 results archive and add a view per load case",
        )
        a["file.quit"] = self._real_action("Quit", self.close, shortcut="Ctrl+Q")
        a["view.fit"] = self._real_action("Zoom to fit", self._on_zoom_fit)
        a["view.reset_view"] = self._real_action(
            "Reset view",
            self._on_reset_view,
            tip="Reset the camera, show all hidden elements, and forget this model's saved view state",
        )
        a["view.maximise_view"] = self._toggle_action(
            "Maximise view",
            self._on_maximise_view_toggled,
            tip="Hide the dock panels to maximise the 3-D viewport; toggle to restore them",
            checked=False,
        )
        a["view.toolbar_text"] = self._toggle_action(
            "Toolbar text",
            self._on_toolbar_text_toggled,
            tip="Show toolbar buttons as language-specific text labels instead of icons",
            checked=self._display.toolbar_style == "text",
        )
        a["view.single_view"] = self._toggle_action(
            "Single view",
            self._on_single_view_toggled,
            tip="Show the active viewport full-size (single) or a 2×2 grid of four (quad)",
            checked=self._display.single_view,
        )
        a["view.iso"] = self._real_action("Isometric", self._view_iso, tip="Isometric view")
        a["view.xy"] = self._real_action("Top (XY)", self._view_xy, tip="Look down the Z axis")
        a["view.xz"] = self._real_action("Front (XZ)", self._view_xz, tip="Look along the Y axis")
        a["view.yz"] = self._real_action("Side (YZ)", self._view_yz, tip="Look along the X axis")
        a["view.cycle_orientation"] = self._real_action(
            "Cycle orientation",
            self._cycle_orientation,
            tip="Advance the active viewport to the next orientation (iso → front → top → side)",
        )
        a["help.docs"] = self._real_action("Documentation", self._on_docs)
        a["help.modeling"] = self._real_action(
            "Modeling guidance",
            lambda: self._open_docs("modeling"),
            tip="Open the modeling guidance for choosing elements and hinges",
        )
        a["help.benchmarks"] = self._real_action(
            "Benchmark register",
            lambda: self._open_docs("benchmarks"),
            tip="Open the register of validated benchmark studies",
        )
        a["help.llm"] = self._real_action(
            "LLM guide", lambda: self._open_docs("llm"), tip="Open the LLM / AI assistant guide"
        )
        a["help.source"] = self._real_action(
            "Source repository",
            lambda: QDesktopServices.openUrl(QUrl(_PROJECT_URL)),
            tip="Open the project repository on GitHub",
        )
        a["help.copy_context"] = self._real_action(
            "Copy model context\u2026",
            self._on_copy_context,
            tip="Copy a plain-text snapshot (model, selection, recipe, views) to the clipboard",
        )
        a["help.about"] = self._real_action(f"About {APP_NAME}", self._on_about)

        # ── macOS application-menu roles ──
        # On macOS Qt places a role-carrying action in the Application menu and
        # labels the item from the action text; elsewhere the role is inert.
        # Qt's own items would read "About Python" / "Quit Python" -- the
        # process bundle names them (docs/dev_notes.md).
        a["file.quit"].setMenuRole(QAction.MenuRole.QuitRole)
        a["help.about"].setMenuRole(QAction.MenuRole.AboutRole)

        # ── Greyed placeholders (each names its milestone) ──
        a["file.save_model"] = self._real_action(
            "Save model\u2026",
            self._on_save_model,
            tip="Write the meshed model to a JSON, NPZ or HDF5 file",
        )
        a["file.save_model"].setEnabled(False)
        a["file.save_results"] = self._real_action(
            "Save results\u2026",
            self._on_save_results,
            tip="Write the displayed result to an NPZ archive",
        )
        a["file.save_results"].setEnabled(False)
        a["file.save_project"] = self._real_action(
            "Save project\u2026",
            self._on_save_project,
            tip="Write the model, recipe, results and figures to a project directory",
        )
        a["file.save_project"].setEnabled(False)
        a["file.open_project"] = self._real_action(
            "Open project\u2026",
            self._on_open_project,
            tip="Reload a saved project (.zip archive) without re-running analyses",
        )
        a["file.export_tcl"] = self._placeholder("Export Tcl", "Milestone 7")
        a["file.export_s2k"] = self._real_action(
            "Export S2K\u2026",
            self._on_export_s2k,
            tip="Write the loaded SAP2000 model to a .s2k text export",
        )
        a["file.export_s2k"].setEnabled(False)
        a["file.export_image"] = self._real_action(
            "Export screenshot\u2026",
            self._on_export_image,
            tip="Save the current viewport to a PNG image",
        )
        a["edit.copy"] = self._real_action(
            "Copy selection",
            self._on_copy_selection,
            tip="Copy the current selection to the clipboard as a selection expression",
        )
        a["edit.duplicate_view"] = self._real_action(
            "Duplicate view",
            self._on_duplicate_view,
            tip="Copy the current view and narrow it with a selection expression",
        )
        a["edit.edit_selection"] = self._real_action(
            "Edit view selection\u2026",
            self._on_edit_view_selection,
            tip="Change the selection expression of a derived view",
        )
        a["edit.preferences"] = self._placeholder("Preferences", "Milestone 8")
        a["edit.preferences"].setMenuRole(QAction.MenuRole.PreferencesRole)
        a["view.show_nodes"] = self._toggle_action(
            "Show nodes", self._on_show_nodes, tip="Show or hide node markers"
        )
        a["view.show_shells"] = self._toggle_action(
            "Show shells", self._on_show_shells, tip="Show or hide area elements"
        )
        a["view.show_frames"] = self._toggle_action(
            "Show beams", self._on_show_frames, tip="Show or hide frame elements"
        )
        a["view.show_links"] = self._toggle_action(
            "Show links",
            self._on_show_links,
            tip="Show or hide link (connection / isolator / damper) elements",
        )
        a["view.show_springs"] = self._toggle_action(
            "Show springs",
            self._on_show_springs,
            tip="Show or hide soil/foundation support springs",
        )
        a["view.show_extruded"] = self._toggle_action(
            "Extruded shapes",
            self._on_show_extruded,
            tip=(
                "Draw each frame as an extruded solid (its cross-section swept "
                "along the member) instead of a thin line"
            ),
            checked=self._display.show_extruded,
        )
        a["view.show_restraints"] = self._toggle_action(
            "Show restraints",
            self._on_show_restraints,
            tip="Show or hide support symbols at restrained nodes",
        )
        a["view.show_labels"] = self._placeholder("Show element labels", "P23")
        a["view.show_loads"] = self._toggle_action(
            "Show loads",
            self._on_show_loads,
            tip="Show or hide applied-load glyphs (flags for line loads, arrows for point loads, arrows/flags for area loads)",
            checked=False,
        )
        a["view.show_load_colours"] = self._toggle_action(
            "Colour area loads",
            self._on_show_load_colours,
            tip="Colour each area element by its shell-face pressure (with a scale bar)",
            checked=False,
        )
        a["view.show_load_values"] = self._toggle_action(
            "Show load values",
            self._on_show_load_values,
            tip="Annotate each applied-load glyph with its magnitude and unit",
            checked=self._display.show_load_values,
        )
        a["view.show_forces"] = self._toggle_action(
            "Show force diagrams",
            self._on_forces_toggled,
            tip="Toggle the active load case's member end forces",
            checked=False,
            enabled=False,
        )
        a["view.clear_highlights"] = self._real_action(
            "Clear highlights", self._on_clear_highlights, tip="Drop the selection highlight"
        )
        a["view.hide_selected"] = self._real_action(
            "Hide selected", self._on_hide_selected, tip="Hide the selected elements"
        )
        a["view.isolate_selected"] = self._real_action(
            "Isolate selected",
            self._on_isolate_selected,
            tip="Hide everything but the selected elements",
        )
        a["view.show_all"] = self._real_action(
            "Show all", self._on_show_all, tip="Restore every hidden element"
        )
        # ── Decoration radio buttons (one active view at a time) ──
        # These are the single source of truth for which *decoration* is shown:
        # centreline (no overlay) or one of extrusions / loads / 1D force / 2D
        # force / deformed / animated.  Each is a checkable toolbar button whose
        # ``triggered`` routes through :meth:`_set_view_mode`, which keeps them —
        # and the equivalent menu toggles — mutually exclusive.
        for mode, label, tip in (
            ("centreline", "Centreline", "Draw the line skeleton only — no overlays"),
            ("extrusions", "Extrusions", "Draw each frame as an extruded solid"),
            ("loads", "Loads", "Draw the applied-load glyphs"),
            ("force", "1D force", "Draw the member end-force flag diagram"),
            ("shell", "2D force", "Colour areas by their stress/force resultants"),
            ("deformed", "Deformed", "Draw the deformed shape"),
            ("animated", "Animated", "Animate the deformed shape"),
        ):
            act = QAction(tr(label), self)
            act.setProperty("_msgid", label)
            act.setProperty("_tip_msgid", tip)
            act.setCheckable(True)
            act.setToolTip(tr(tip))
            act.setStatusTip(tr(tip))
            act.triggered.connect(lambda _checked=False, m=mode: self._set_view_mode(m))
            a[f"decoration.{mode}"] = act
            self._decoration_actions[mode] = act
        a["view.reset_layout"] = self._placeholder("Reset layout", "Milestone 8")
        a["model.mesh"] = self._real_action(
            "Mesh…",
            self._on_mesh_dialog,
            tip="Preprocess: split frames at joints and mesh areas (runs on a worker)",
        )
        a["model.selections"] = self._real_action(
            "Name selection\u2026",
            self._on_name_selection,
            tip="Save the current selection under a name (shown in the tree's Selections group)",
        )
        a["model.units"] = self._placeholder("Units", "a future release")
        a["model.combinations_edit"] = self._real_action(
            "Edit combinations\u2026",
            self._on_combinations_edit,
            tip="Add, edit or delete the external load-combination set (listed in the load-source dropdown)",
        )
        a["model.combinations_open"] = self._real_action(
            "Open combinations\u2026",
            self._on_combinations_open,
            tip="Load an external load-combination set from JSON",
        )
        a["model.combinations_save"] = self._real_action(
            "Save combinations\u2026",
            self._on_combinations_save,
            tip="Save the external load-combination set to JSON",
        )
        # ── Recipe: the workflow as an ordered list of steps ──
        a["recipe.run"] = self._real_action(
            "Run recipe",
            self._recipe_controller.run,
            shortcut="Ctrl+Shift+R",
            tip="Run the recipe's steps in order, on a worker",
        )
        a["recipe.clear"] = self._real_action(
            "Clear recipe", self._recipe_controller.clear, tip="Empty the Recipe panel"
        )
        a["recipe.open"] = self._real_action(
            "Open recipe\u2026",
            self._recipe_controller.open,
            tip="Read a recipe from a JSON file and show it in the panel",
        )
        a["recipe.save"] = self._real_action(
            "Save recipe\u2026",
            self._recipe_controller.save,
            tip="Write the Recipe panel's steps to a JSON file",
        )
        a["recipe.export"] = self._real_action(
            "Export as Python\u2026",
            self._recipe_controller.export,
            tip="Write the recipe as a runnable Python script",
        )
        a["recipe.command"] = self._real_action(
            "Command\u2026",
            self._recipe_controller.command,
            shortcut="Ctrl+K",
            tip="Compile a command string into a recipe step (verb + KEY=VALUE clauses)",
        )
        a["recipe.import"] = self._real_action(
            "Import script\u2026",
            self._recipe_controller.import_script,
            tip="Import a recipe's RECIPE = {...} literal from a Python script",
        )
        for key in ("recipe.run", "recipe.clear", "recipe.save", "recipe.export"):
            a[key].setEnabled(False)
        a["analysis.run"] = self._real_action(
            "Static",
            self._on_analysis_run,
            shortcut="Ctrl+R",
            tip="Solve the model's linear static cases or combinations (needs a preprocessed model)",
        )
        a["analysis.modal"] = self._real_action(
            "Modal analysis",
            self._on_modal_preset,
            tip="Solve the eigenvalue (modal) problem against the preprocessed model",
        )
        a["analysis.spectrum"] = self._real_action(
            "Response spectrum",
            self._on_spectrum_preset,
            tip="CQC response-spectrum combination for one direction",
        )
        a["analysis.pushover"] = self._real_action(
            "Pushover",
            self._on_pushover_preset,
            tip="Nonlinear static (pushover) analysis with CSM evaluation",
        )
        a["analysis.nonlinear_dynamic"] = self._real_action(
            "Nonlinear time-history\u2026",
            self._on_nonlinear_dynamic_preset,
            tip="Nonlinear dynamic analysis of a ground-motion record (time history)",
        )
        a["analysis.ida"] = self._real_action(
            "IDA\u2026",
            self._on_ida_preset,
            tip="Incremental dynamic analysis \u2014 collapse intensity over a record ladder",
        )
        a["analysis.wizard"] = self._real_action(
            "Analysis wizard\u2026",
            self._on_analysis_wizard,
            tip="Pick the modal \u2192 spectrum \u2192 pushover \u2192 time-history chain in one guided dialog",
        )
        a["analysis.seismic"] = self._real_action(
            "Seismic inputs…",
            self._on_seismic_inputs,
            tip="Generate or import response spectra and ground-motion records (for a response-spectrum analysis)",
        )
        for key in (
            "analysis.modal",
            "analysis.spectrum",
            "analysis.pushover",
            "analysis.nonlinear_dynamic",
            "analysis.ida",
            "analysis.wizard",
        ):
            a[key].setEnabled(False)
        a["analysis.stop"] = self._real_action(
            "Stop",
            self._on_analysis_stop,
            tip="Stop the running analysis at its next case boundary",
        )
        a["analysis.stop"].setEnabled(False)
        a["results.deformed"] = self._toggle_action(
            "Deformed shape",
            self._on_deformed_toggled,
            tip="Draw the active load case's deformed shape, amplified by the scale",
            checked=False,
            enabled=False,
        )
        a["results.forces"] = self._toggle_action(
            "Force diagrams",
            self._on_forces_toggled,
            tip="Draw the active load case's member end forces, in the chosen component",
            checked=False,
            enabled=False,
        )
        a["results.shell_forces"] = self._toggle_action(
            "Shell results",
            self._on_shell_forces_toggled,
            tip="Draw the active load case's area stress/force resultants, in the chosen component",
            checked=False,
            enabled=False,
        )
        a["results.animate"] = self._toggle_action(
            "Animate deformed shape",
            self._on_animate_toggled,
            tip="Oscillate the active view's deformed shape (a mode shape, a static or RS field)",
            checked=False,
            enabled=False,
        )
        a["results.storey"] = self._placeholder("Storey response", "Milestone 7")
        a["results.pushover_curve"] = self._placeholder("Pushover curve", "Milestone 7")
        a["results.clear"] = self._real_action(
            "Clear results",
            self._on_clear_results,
            tip="Remove the deformed shape and force diagrams from the viewport",
        )

        self._apply_action_icons()

    def _apply_action_icons(self) -> None:
        """Attach packaged SVGs to the toolbar actions (menus share the icon).

        The single/quad and maximise/restore toggles get a two-state icon that
        reflects their checked state.
        """
        a = self._actions
        for key, name in _ACTION_ICONS.items():
            if key in a:
                a[key].setIcon(icon(name))
        a["view.single_view"].setIcon(_two_state_icon("four_panel", "single_panel"))
        a["view.maximise_view"].setIcon(_two_state_icon("maximise", "minimise"))

    # ── Menus + toolbars ────────────────────────────────────────────

    def _add_menu(self, parent, msgid: str):
        """Add a menu titled ``tr(msgid)``, recorded for live retranslation.

        The title is ``tr(msgid)`` **verbatim**, so an ``&`` mnemonic marker
        carried by a (translated or English) title is passed straight through to
        Qt — keyboard access is preserved per locale, and nothing strips it.
        """
        menu = parent.addMenu(tr(msgid))
        self._menu_titles.append((menu, msgid))
        return menu

    def _build_menus(self) -> None:
        a = self._actions
        bar = self.menuBar()

        m = self._add_menu(bar, "&File")
        m.addAction(a["file.open"])
        m.addAction(a["file.open_example"])
        m.addAction(a["file.open_results"])
        m.addAction(a["file.open_project"])
        self._recent_menu = self._add_menu(m, "Open Recent")
        self._rebuild_recent_menu()
        m.addSeparator()
        for key in (
            "file.save_model",
            "file.save_results",
            "file.save_project",
            "file.export_s2k",
            "file.export_tcl",
            "file.export_image",
        ):
            m.addAction(a[key])
        m.addSeparator()
        m.addAction(a["file.quit"])

        m = self._add_menu(bar, "&Edit")
        m.addAction(a["edit.copy"])
        m.addAction(a["edit.duplicate_view"])
        m.addAction(a["edit.edit_selection"])
        m.addSeparator()
        m.addAction(a["edit.preferences"])

        m = self._add_menu(bar, "&View")
        self._view_menu = m
        m.addAction(a["view.fit"])
        m.addAction(a["view.reset_view"])
        m.addAction(a["view.single_view"])
        m.addAction(a["view.maximise_view"])
        m.addSeparator()
        camera = self._add_menu(m, "Camera")
        for key in ("view.iso", "view.xy", "view.xz", "view.yz", "view.cycle_orientation"):
            camera.addAction(a[key])
        display = self._add_menu(m, "Display")
        for key in (
            "view.show_nodes",
            "view.show_shells",
            "view.show_frames",
            "view.show_links",
            "view.show_springs",
            "view.show_extruded",
            "view.show_restraints",
            "view.show_labels",
            "view.show_loads",
            "view.show_load_colours",
            "view.show_load_values",
            "view.show_forces",
        ):
            display.addAction(a[key])
        display.addSeparator()
        display.addAction(a["view.hide_selected"])
        display.addAction(a["view.isolate_selected"])
        display.addAction(a["view.show_all"])
        display.addAction(a["view.clear_highlights"])
        m.addSeparator()
        m.addAction(a["view.toolbar_text"])
        m.addAction(a["view.reset_layout"])

        m = self._add_menu(bar, "&Model")
        for key in ("model.mesh", "model.selections", "model.units"):
            m.addAction(a[key])
        combos = self._add_menu(m, "Combinations")
        for key in (
            "model.combinations_edit",
            "model.combinations_open",
            "model.combinations_save",
        ):
            combos.addAction(a[key])

        m = self._add_menu(bar, "&Analysis")
        m.addAction(_menu_header("Linear"))
        m.addAction(a["analysis.run"])
        m.addAction(a["analysis.modal"])
        m.addAction(a["analysis.spectrum"])
        m.addAction(a["analysis.seismic"])
        m.addSeparator()
        m.addAction(_menu_header("Nonlinear"))
        m.addAction(a["analysis.pushover"])
        m.addAction(a["analysis.nonlinear_dynamic"])
        m.addAction(a["analysis.ida"])
        m.addSeparator()
        m.addAction(a["analysis.wizard"])
        m.addSeparator()
        m.addAction(a["analysis.stop"])

        m = self._add_menu(bar, "&Recipe")
        m.addAction(a["recipe.run"])
        m.addSeparator()
        m.addAction(a["recipe.open"])
        m.addAction(a["recipe.save"])
        m.addAction(a["recipe.export"])
        m.addAction(a["recipe.import"])
        m.addSeparator()
        m.addAction(a["recipe.command"])
        m.addSeparator()
        m.addAction(a["recipe.clear"])

        m = self._add_menu(bar, "&Results")
        for key in (
            "results.deformed",
            "results.forces",
            "results.shell_forces",
            "results.animate",
            "results.storey",
            "results.pushover_curve",
        ):
            m.addAction(a[key])
        m.addSeparator()
        m.addAction(a["results.clear"])

        m = self._add_menu(bar, "&Help")
        m.addAction(a["help.docs"])
        m.addAction(a["help.modeling"])
        m.addAction(a["help.benchmarks"])
        m.addAction(a["help.llm"])
        m.addSeparator()
        m.addAction(a["help.source"])
        m.addAction(a["help.copy_context"])
        m.addSeparator()
        m.addAction(a["help.about"])

    def _build_toolbars(self) -> None:
        a = self._actions

        # The overlay scales sit on the toolbar rather than in a dialog: they are
        # adjusted *while* looking at the shape/diagram, and re-drawing on every
        # change is what makes finding a readable size quick.  Each is a
        # **percentage of the model diagonal** — the auto-scale's own target —
        # so the knob is unit-agnostic and never exposes a raw length-per-force
        # factor, which is what made a whole-building flag diagram enormous.
        self._deformed_scale = QDoubleSpinBox(self)
        self._deformed_scale.setObjectName("deformed_scale")
        self._deformed_scale.setRange(0.1, 1000.0)
        self._deformed_scale.setDecimals(1)
        self._deformed_scale.setSingleStep(5.0)
        self._deformed_scale.setValue(self._display.deformed_scale)
        self._deformed_scale.setSuffix("%")
        self._deformed_scale.setToolTip("Deformed-shape size (% of model diagonal)")
        self._deformed_scale.setStatusTip("Deformed-shape size (% of model diagonal)")
        self._deformed_scale.valueChanged.connect(self._on_deformed_scale_changed)

        self._force_scale = QDoubleSpinBox(self)
        self._force_scale.setObjectName("force_scale")
        self._force_scale.setRange(0.1, 1000.0)
        self._force_scale.setDecimals(1)
        self._force_scale.setSingleStep(5.0)
        self._force_scale.setValue(self._display.force_scale)
        self._force_scale.setSuffix("%")
        self._force_scale.setToolTip("Force-diagram size (% of model diagonal)")
        self._force_scale.setStatusTip("Force-diagram size (% of model diagonal)")
        self._force_scale.valueChanged.connect(self._on_force_scale_changed)

        self._load_scale = QDoubleSpinBox(self)
        self._load_scale.setObjectName("load_scale")
        self._load_scale.setRange(0.1, 1000.0)
        self._load_scale.setDecimals(1)
        self._load_scale.setSingleStep(5.0)
        self._load_scale.setValue(self._display.load_scale)
        self._load_scale.setSuffix("%")
        self._load_scale.setToolTip("Applied-load glyph size (% of model diagonal)")
        self._load_scale.setStatusTip("Applied-load glyph size (% of model diagonal)")
        self._load_scale.valueChanged.connect(self._on_load_scale_changed)

        # Which load source "Show loads" draws — a pattern, static case or
        # (linear) combination.  The list depends on the model, so it is
        # repopulated in :meth:`_load_source_factors` on every display.
        self._load_source = QComboBox(self)
        self._load_source.setObjectName("load_source")
        self._load_source.setToolTip(
            "Load source drawn when Show loads is on (pattern, case or combination)"
        )
        self._load_source.setStatusTip("Load source drawn when Show loads is on")
        self._load_source.currentIndexChanged.connect(self._on_load_source_changed)

        # How an area pressure is drawn — a grid of arrows or a one-sided
        # extrusion flag.  The combo holds the style name as user data and the
        # display text as a title, mirroring the force/shell quantity combos.
        from .controllers.settings import AREA_LOAD_STYLES

        self._area_style = QComboBox(self)
        self._area_style.setObjectName("load_area_style")
        for style in AREA_LOAD_STYLES:
            self._area_style.addItem(style.title(), style)
        self._area_style.setCurrentIndex(
            max(0, self._area_style.findData(self._display.load_area_style))
        )
        self._area_style.setToolTip("How an area pressure is drawn (arrows or extrusion)")
        self._area_style.setStatusTip("How an area pressure is drawn")
        self._area_style.currentIndexChanged.connect(self._on_area_style_changed)

        # How a support restraint is drawn — per-DOF plates and discs, the
        # earlier arrows/curls, or the textbook fixed/pin/roller symbols.  The
        # combo holds the style name as user data, mirroring the area-style combo.
        from .controllers.settings import RESTRAINT_STYLES, SPRING_STYLES

        self._restraint_style = QComboBox(self)
        self._restraint_style.setObjectName("restraint_style")
        for style in RESTRAINT_STYLES:
            self._restraint_style.addItem(style.title(), style)
        self._restraint_style.setCurrentIndex(
            max(0, self._restraint_style.findData(self._display.restraint_style))
        )
        self._restraint_style.setToolTip(
            "How support restraints are drawn (block, arrow or standard)"
        )
        self._restraint_style.setStatusTip("How support restraints are drawn")
        self._restraint_style.currentIndexChanged.connect(self._on_restraint_style_changed)

        # How a support spring is drawn — a coil (default) or an oriented box.
        self._spring_style = QComboBox(self)
        self._spring_style.setObjectName("spring_style")
        for style in SPRING_STYLES:
            self._spring_style.addItem(style.title(), style)
        self._spring_style.setCurrentIndex(
            max(0, self._spring_style.findData(self._display.spring_style))
        )
        self._spring_style.setToolTip("How support springs are drawn (coil or box)")
        self._spring_style.setStatusTip("How support springs are drawn")
        self._spring_style.currentIndexChanged.connect(self._on_spring_style_changed)

        # Which end-force component a flag diagram shows.  The SAP local-DOF
        # names read better than the schema's x/y/z keys and are the same six
        # local DOFs (see FORCE_QUANTITY_LABELS); the combo therefore holds the
        # *label* and the handler passes the key underneath it.
        from ..model.sap_data import FORCE_QUANTITY_LABELS

        self._force_quantity = QComboBox(self)
        self._force_quantity.setObjectName("force_quantity")
        for label in FORCE_QUANTITY_LABELS:
            self._force_quantity.addItem(label)
        self._force_quantity.setCurrentText(self._display.force_quantity)
        self._force_quantity.setToolTip("End-force component drawn as a flag diagram")
        self._force_quantity.setStatusTip("End-force component drawn as a flag diagram")
        self._force_quantity.currentIndexChanged.connect(self._on_force_quantity_changed)
        self._force_quantity.setEnabled(False)  # until a view carries end forces

        # Which area resultant a shell overlay shows.  The SAP stress-resultant
        # names (Nx/Ny/Nxy/Mx/My/Mxy) read better than the schema's x/y keys;
        # the combo holds the *label* and the handler passes the key underneath
        # (see SHELL_FORCE_QUANTITY_LABELS).
        from ..model.sap_data import SHELL_FORCE_QUANTITY_LABELS

        self._shell_quantity = QComboBox(self)
        self._shell_quantity.setObjectName("shell_quantity")
        for label in SHELL_FORCE_QUANTITY_LABELS:
            self._shell_quantity.addItem(label)
        self._shell_quantity.setCurrentText(self._display.shell_quantity)
        self._shell_quantity.setToolTip("Area resultant drawn as a shell overlay")
        self._shell_quantity.setStatusTip("Area resultant drawn as a shell overlay")
        self._shell_quantity.currentIndexChanged.connect(self._on_shell_quantity_changed)
        self._shell_quantity.setEnabled(False)  # until a view carries shell resultants

        # Display quality knobs.  Opacity is an actor property, so it updates in
        # place; shrink is geometry and needs the model redrawn — the two are
        # wired differently for that reason.
        self._shell_opacity = QDoubleSpinBox(self)
        self._shell_opacity.setObjectName("shell_opacity")
        self._shell_opacity.setRange(0.05, 1.0)
        self._shell_opacity.setDecimals(2)
        self._shell_opacity.setSingleStep(0.05)
        self._shell_opacity.setValue(self._display.shell_opacity)
        self._shell_opacity.setToolTip("Opacity of area elements (shells)")
        self._shell_opacity.setStatusTip("Opacity of area elements (shells)")
        self._shell_opacity.valueChanged.connect(self._on_shell_opacity_changed)

        self._shrink = QDoubleSpinBox(self)
        self._shrink.setObjectName("shrink")
        self._shrink.setRange(0.5, 1.0)
        self._shrink.setDecimals(2)
        self._shrink.setSingleStep(0.05)
        self._shrink.setValue(self._display.shrink)
        self._shrink.setToolTip("Draw elements shrunken, opening up the joints")
        self._shrink.setStatusTip("Draw elements shrunken, opening up the joints")
        self._shrink.valueChanged.connect(self._on_shrink_changed)

        # Log-scaled sliders accompany the three percentage scales (Deform %,
        # Flags %, Loads %).  Each spin box stays editable and wheel-scrollable;
        # the slider beside it sweeps the same range on a log scale, so a
        # four-decade span (0.1% → 1000%) is actually usable.
        self._deformed_slider = self._bind_log_slider(self._deformed_scale, 0.1, 1000.0)
        self._force_slider = self._bind_log_slider(self._force_scale, 0.1, 1000.0)
        self._load_slider = self._bind_log_slider(self._load_scale, 0.1, 1000.0)

        self._build_config_dialog()

        def _put(bar: QToolBar, key: Any) -> None:
            """Add one entry: ``None`` is a separator, otherwise an action."""
            if key is None:
                bar.addSeparator()
            else:
                bar.addAction(a[key])

        main = QToolBar("Main", self)
        main.setObjectName("toolbar_main")
        main.setMovable(False)
        for key in (
            "file.open",
            "file.open_project",
            "file.open_example",
            "file.save_project",
            "file.save_results",
            None,
            "analysis.run",
            "analysis.stop",
            None,
            "model.mesh",
        ):
            _put(main, key)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, main)
        self._toolbar_main = main

        # The graphic controls move to the *top* toolbar (from the right edge),
        # and stay movable so a user who prefers them on the right can drag the
        # toolbar back there — Qt persists nothing, so the top is the default.
        view = QToolBar("View", self)
        view.setObjectName("toolbar_view")
        view.setMovable(True)

        view.addAction(a["view.fit"])
        view.addAction(a["view.reset_view"])
        view.addAction(a["view.cycle_orientation"])
        view.addAction(a["view.single_view"])
        view.addSeparator()

        # Element-type visibility is a drop-down checkbox menu.
        visibility = QToolButton(view)
        visibility.setText(tr("Visibility"))
        visibility.setIcon(icon("visibility"))
        visibility.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        visibility.setToolTip(tr("Show or hide node markers, frames, shells and restraints"))
        vis_menu = QMenu(visibility)
        for key in (
            "view.show_nodes",
            "view.show_frames",
            "view.show_shells",
            "view.show_links",
            "view.show_springs",
            "view.show_restraints",
            "view.show_labels",
        ):
            vis_menu.addAction(a[key])
        visibility.setMenu(vis_menu)
        view.addWidget(visibility)
        view.addSeparator()

        # Decoration radio buttons (one active view at a time).
        for mode in (
            "centreline",
            "extrusions",
            "loads",
            "force",
            "shell",
            "deformed",
            "animated",
        ):
            view.addAction(a[f"decoration.{mode}"])
        view.addSeparator()

        # Maximise / restore the dock panels so the 3-D viewport fills the window.
        view.addAction(a["view.maximise_view"])

        # Config (gear) opens the modeless display-settings dialog.
        config_btn = QToolButton(view)
        config_btn.setText(tr("Settings"))
        config_btn.setIcon(icon("settings"))
        config_btn.setToolTip(tr("Display settings: scales, quantities, load source, styles"))
        config_btn.clicked.connect(self._on_open_config)
        view.addWidget(config_btn)

        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, view)
        self._toolbar_view = view
        self._visibility_button = visibility
        self._config_button = config_btn

        self._apply_toolbar_style()

    def _apply_toolbar_style(self) -> None:
        """Apply the ``toolbar_style`` display setting to both toolbars.

        Icon-only (the default) shows each SVG with the localised label as the
        hover text; ``"text"`` shows the label.
        """
        style = (
            Qt.ToolButtonStyle.ToolButtonTextOnly
            if self._display.toolbar_style == "text"
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self._toolbar_main.setToolButtonStyle(style)
        self._toolbar_view.setToolButtonStyle(style)
        # The Visibility and Config buttons are QToolButtons, not actions, so
        # they carry their own style.
        for button in (self._visibility_button, self._config_button):
            button.setToolButtonStyle(style)

    def _on_toolbar_text_toggled(self, checked: bool) -> None:
        """**View ▸ Toolbar text**: switch the toolbars between icons and text."""
        from dataclasses import replace

        self._display = replace(self._display, toolbar_style="text" if checked else "icons")
        self._apply_toolbar_style()

    def _panel_docks(self) -> list:
        """The dock panels that a maximise/restore toggles (trees, inspector,
        message log and recipe)."""
        docks = [self._tree_dock, self._inspector_dock, self._log_dock]
        recipe_dock = getattr(self._recipe_controller, "_dock", None)
        if recipe_dock is not None:
            docks.append(recipe_dock)
        return docks

    def _on_maximise_view_toggled(self, checked: bool) -> None:
        """Hide the dock panels (checked) or restore the previously shown ones.

        ``isHidden()`` (not ``isVisible()``) records the before-state, so a panel
        the user had already closed stays closed on restore.  When no before-state
        snapshot exists — the toggle became checked because every panel was closed
        by hand rather than through an explicit maximise — the restore falls back
        to showing every panel, so it can never leave the window fully hidden.
        Qt keeps each dock's ``toggleViewAction()`` in step with ``setVisible``,
        so the View ▸ Panels menu follows automatically.

        This is the simple *hide/show* form of "maximise the view".  The
        auto-hide / collapse-to-edge-tab style (Visual Studio / Blender, where a
        panel tucks into a slim tab that pops out on hover) is a possible future
        enhancement — ``QDockWidget`` has no native support for it, so it would
        need custom edge tab-bars and is deliberately deferred.
        """
        docks = self._panel_docks()
        if checked:
            self._panels_visible_before = {d.objectName() for d in docks if not d.isHidden()}
            for dock in docks:
                dock.setVisible(False)
        else:
            # Restore the panels that were visible before maximising.  When no
            # snapshot exists — the action became checked because every panel was
            # closed individually (via _sync_maximise_checked), not through an
            # explicit maximise — fall back to showing every panel, so a restore
            # never leaves the window with all panels hidden.
            restore = self._panels_visible_before or {d.objectName() for d in docks}
            for dock in docks:
                if dock.objectName() in restore:
                    dock.setVisible(True)
            # Consume the snapshot: a later restore must not resurrect panels the
            # user has since closed (it falls back to showing every panel), and a
            # subsequent explicit maximise re-captures the then-visible panels.
            self._panels_visible_before = set()

    def _sync_maximise_checked(self) -> None:
        """Set ``view.maximise_view`` to reflect whether every panel is hidden."""
        action = self._actions.get("view.maximise_view")
        if action is None:
            return
        hidden = all(dock.isHidden() for dock in self._panel_docks())
        action.blockSignals(True)
        action.setChecked(hidden)
        action.blockSignals(False)

    def _restore_window_state(self) -> bool:
        """Restore the saved window geometry and dock/toolbar state, best effort.

        Returns:
            ``True`` when a saved geometry was applied (so the caller can skip
            its default resize), else ``False``.
        """
        saved = load_window_state()
        restored_geometry = False
        if saved.get("geometry"):
            try:
                restored_geometry = bool(
                    self.restoreGeometry(QByteArray.fromHex(saved["geometry"].encode("ascii")))
                )
            except (UnicodeEncodeError, ValueError):
                # A corrupted / non-ASCII geometry hex cannot be restored — leave
                # the window at its default size rather than raising.
                restored_geometry = False
        restored_layout = False
        if saved.get("state"):
            try:
                restored_layout = bool(
                    self.restoreState(QByteArray.fromHex(saved["state"].encode("ascii")))
                )
            except (UnicodeEncodeError, ValueError):
                restored_layout = False
            # The maximised toggle follows the restored panel visibility.
            self._sync_maximise_checked()
        self._restored_layout = restored_layout
        # A maximised window persists the panels it had shown before maximising,
        # so a reopen can restore that pre-maximise layout on unmaximise.
        panels_before = saved.get("panels_visible_before")
        if isinstance(panels_before, list):
            self._panels_visible_before = set(panels_before)
        return restored_geometry

    def _save_window_state(self) -> None:
        """Persist the window geometry and dock/toolbar state, best effort."""
        geometry_hex = bytes(self.saveGeometry().toHex()).decode("ascii")
        state_hex = bytes(self.saveState().toHex()).decode("ascii")
        # Persist the pre-maximise panel set only while the window is actually
        # maximised (every panel hidden), so a reopen can unmaximise faithfully.
        maximised = all(dock.isHidden() for dock in self._panel_docks())
        panels_before = sorted(self._panels_visible_before) if maximised else []
        for note in save_window_state(
            default_config_path(),
            geometry_hex,
            state_hex,
            panels_visible_before=panels_before,
        ):
            self.log(note, "warn")

    def _config_label(self, msgid: str) -> QLabel:
        """A ``tr()``-wrapped label, recorded so :meth:`_retranslate_ui` re-sets it."""
        label = QLabel(tr(msgid))
        self._config_labels.append((label, msgid))
        return label

    def _build_config_dialog(self) -> None:
        """Build the modeless display-settings dialog behind the gear button.

        A plain ``QDialog`` shown with :meth:`QDialog.show` (never ``exec()``) so
        the user can keep it open while adjusting the viewport; it floats as a
        tool window and is slightly translucent.  Every control re-applies live
        because each is the *same* widget (and signal) the old toolbar used.
        """
        self._config_dialog = QDialog(self)
        self._config_dialog.setWindowTitle(tr("Display settings"))
        self._config_dialog.setWindowFlag(Qt.WindowType.Tool, True)
        self._config_dialog.setWindowOpacity(0.92)
        self._config_dialog.setModal(False)

        grid = QGridLayout(self._config_dialog)

        # Language leads the dialog: it re-renders the whole interface, so the
        # one UI-wide preference sits above the viewport-specific knobs.  A small
        # globe marks the locale control, as is conventional for language pickers.
        self._language_label = QLabel(tr("Language"))
        self._language = QComboBox(self._config_dialog)
        for code, name in LANGUAGES:
            self._language.addItem(name, code)
        self._language.setCurrentIndex(max(0, self._language.findData(self._display.language)))
        self._language.currentIndexChanged.connect(self._on_language_changed)
        language_row = QWidget(self._config_dialog)
        language_row_layout = QHBoxLayout(language_row)
        language_row_layout.setContentsMargins(0, 0, 0, 0)
        language_row_layout.setSpacing(4)
        globe = QLabel()
        globe.setPixmap(icon("globe").pixmap(16, 16))
        language_row_layout.addWidget(globe)
        language_row_layout.addWidget(self._language_label)
        language_row_layout.addStretch(1)
        grid.addWidget(language_row, 0, 0)
        grid.addWidget(self._language, 0, 1, 1, 2)

        grid.addWidget(self._config_label("Deform %"), 1, 0)
        grid.addWidget(self._deformed_slider, 1, 1)
        grid.addWidget(self._deformed_scale, 1, 2)
        grid.addWidget(self._config_label("Flags %"), 2, 0)
        grid.addWidget(self._force_slider, 2, 1)
        grid.addWidget(self._force_scale, 2, 2)
        grid.addWidget(self._config_label("Loads %"), 3, 0)
        grid.addWidget(self._load_slider, 3, 1)
        grid.addWidget(self._load_scale, 3, 2)
        grid.addWidget(self._config_label("Force"), 4, 0)
        grid.addWidget(self._force_quantity, 4, 1, 1, 2)
        grid.addWidget(self._config_label("Shell"), 5, 0)
        grid.addWidget(self._shell_quantity, 5, 1, 1, 2)
        grid.addWidget(self._config_label("Load source"), 6, 0)
        grid.addWidget(self._load_source, 6, 1, 1, 2)
        grid.addWidget(self._config_label("Area"), 7, 0)
        grid.addWidget(self._area_style, 7, 1, 1, 2)
        grid.addWidget(self._config_label("Shells"), 8, 0)
        grid.addWidget(self._shell_opacity, 8, 1, 1, 2)
        grid.addWidget(self._config_label("Shrink"), 9, 0)
        grid.addWidget(self._shrink, 9, 1, 1, 2)
        # Support / spring glyph styles live at the bottom, under the numeric
        # knobs, so the two "how a support is drawn" selectors sit together.
        grid.addWidget(self._config_label("Support"), 10, 0)
        grid.addWidget(self._restraint_style, 10, 1, 1, 2)
        grid.addWidget(self._config_label("Spring"), 11, 0)
        grid.addWidget(self._spring_style, 11, 1, 1, 2)
        self._reset_button = QPushButton(tr("Reset to defaults"))
        self._reset_button.clicked.connect(self._on_reset_display)
        grid.addWidget(self._reset_button, 12, 0, 1, 3)

    def _bind_log_slider(
        self, spin: QDoubleSpinBox, low: float, high: float, steps: int = 1000
    ) -> QSlider:
        """Return a horizontal log-scaled slider kept in step with *spin*.

        The slider sweeps ``[low, high]`` logarithmically; the spin box keeps its
        linear, editable read-out.  The slider's signals are blocked while either
        widget updates its partner, so moving one never re-enters the other and
        the spin box's own ``valueChanged`` (which re-renders the overlay) still
        fires when the slider moves it.
        """
        from math import log10

        slider = QSlider(Qt.Orientation.Horizontal, self)
        slider.setRange(0, steps)
        slider.setSingleStep(1)
        span = log10(high) - log10(low)

        def to_position(value: float) -> int:
            return int(round(steps * (log10(value) - log10(low)) / span))

        def to_value(position: int) -> float:
            return float(low * (high / low) ** (position / steps))

        def sync_from_spin(value: float) -> None:
            slider.blockSignals(True)
            slider.setValue(max(0, min(steps, to_position(value))))
            slider.blockSignals(False)

        def sync_from_slider(position: int) -> None:
            slider.blockSignals(True)
            spin.setValue(to_value(position))
            slider.blockSignals(False)

        spin.valueChanged.connect(sync_from_spin)
        slider.valueChanged.connect(sync_from_slider)
        sync_from_spin(spin.value())
        return slider

    def _on_open_config(self) -> None:
        """**Config**: show the modeless display-settings dialog."""
        self._config_dialog.show()
        self._config_dialog.raise_()
        self._config_dialog.activateWindow()

    def _on_language_changed(self, _index: int) -> None:
        """Config ▸ Language: switch the interface language live."""
        from dataclasses import replace

        lang = self._language.currentData()
        if not lang or lang == self._display.language:
            return
        self._display = replace(self._display, language=lang)
        set_language(lang)
        self._apply_layout_direction(lang)
        self._retranslate_ui()

    def _apply_layout_direction(self, language: str) -> None:
        """Set the whole application's layout direction for *language*.

        RTL scripts (Arabic, Hebrew, …) flip every layout, menu, toolbar and
        dock to right-to-left; Qt mirrors them automatically, and the Unicode
        bidi algorithm keeps embedded numbers / unit labels / technical notation
        left-to-right inside the text.  The 3-D viewport is outside Qt's layout
        system and is deliberately left as-is.
        """
        direction = (
            Qt.LayoutDirection.RightToLeft if is_rtl(language) else Qt.LayoutDirection.LeftToRight
        )
        QApplication.setLayoutDirection(direction)

    def _retranslate_ui(self) -> None:
        """Re-apply the current language to every already-built label.

        Actions are built once with :func:`fea_toolkit.i18n.tr`, so a live
        language switch re-walks them (and the widget buttons — labels *and*
        tooltips — dock titles, menu-bar titles and config-dialog labels) and
        re-sets each string from its stored English msgid.  The ``_menu_header``
        section headings
        ("Linear" / "Nonlinear") are not held in :attr:`_actions`, so they
        translate at start-up only and do not live-switch — a known minor gap.

        ``tr(msgid)`` is applied **verbatim**, so a translated title carrying a
        Qt ``&`` mnemonic marker keeps its per-locale keyboard accelerator — the
        re-set never strips the ampersand.
        """
        for act in self._actions.values():
            msgid = act.property("_msgid")
            if not msgid:
                continue
            act.setText(tr(msgid))
            tip_msgid = act.property("_tip_msgid")
            hover = tr(tip_msgid) if tip_msgid else tr(msgid)
            act.setStatusTip(hover)
            act.setToolTip(hover)
        # Widget buttons and the config dialog's own labels.
        self._visibility_button.setText(tr("Visibility"))
        self._visibility_button.setToolTip(
            tr("Show or hide node markers, frames, shells and restraints")
        )
        self._config_button.setText(tr("Settings"))
        self._config_button.setToolTip(
            tr("Display settings: scales, quantities, load source, styles")
        )
        self._language_label.setText(tr("Language"))
        self._reset_button.setText(tr("Reset to defaults"))
        for label, msgid in self._config_labels:
            label.setText(tr(msgid))
        self._config_dialog.setWindowTitle(tr("Display settings"))
        # Dock titles, and their View ▸ Panels menu toggles.
        for dock in self._panel_docks():
            msgid = dock.property("_title_msgid")
            if msgid:
                dock.setWindowTitle(tr(msgid))
                dock.toggleViewAction().setText(tr(msgid))
        # Menu titles (top-level and submenus), including View ▸ Panels.
        for menu, msgid in self._menu_titles:
            menu.setTitle(tr(msgid))

    def _on_reset_display(self) -> None:
        """Restore every display knob to its default, live in the dialog."""
        from .controllers.settings import DISPLAY_DEFAULTS

        self._apply_display_values(
            {
                "shell_opacity": DISPLAY_DEFAULTS.shell_opacity,
                "shrink": DISPLAY_DEFAULTS.shrink,
                "deformed_scale": DISPLAY_DEFAULTS.deformed_scale,
                "force_scale": DISPLAY_DEFAULTS.force_scale,
                "load_scale": DISPLAY_DEFAULTS.load_scale,
                "force_quantity": DISPLAY_DEFAULTS.force_quantity,
                "shell_quantity": DISPLAY_DEFAULTS.shell_quantity,
                "restraint_style": DISPLAY_DEFAULTS.restraint_style,
                "load_area_style": DISPLAY_DEFAULTS.load_area_style,
            }
        )

    # ── Docks ───────────────────────────────────────────────────────

    @staticmethod
    def _placeholder_panel(text: str, milestone: str) -> QLabel:
        """An empty dock panel that names the milestone which fills it."""
        label = QLabel(f"{text} \u2014 {milestone}")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setEnabled(False)
        label.setWordWrap(True)
        return label

    def _build_docks(self) -> None:
        """Left: the Model Tree over the Inspector; bottom: the Message Log."""
        self._tree_model = ModelTreeModel(parent=self)
        self._tree_model.visibilityToggled.connect(self._on_tree_visibility_toggled)
        self._tree_view = QTreeView(self)
        self._tree_view.setObjectName("tree_model")
        self._tree_view.setModel(self._tree_model)
        # Rows are materialised only when a group is expanded (see
        # ModelTreeModel), so a large model stays responsive.
        self._tree_view.setUniformRowHeights(True)
        self._tree_view.setAlternatingRowColors(True)
        self._tree_view.setColumnWidth(0, 200)
        # Multi-select: Shift/Ctrl-click add/toggle, and a marquee selects many.
        self._tree_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tree_view.selectionModel().currentChanged.connect(self._on_tree_selection)
        self._tree_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        # Right-click menus: colour-by on a group row, hide/isolate/selection
        # arithmetic on an entity row (see _on_tree_context_menu).
        self._tree_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree_view.customContextMenuRequested.connect(self._on_tree_context_menu)

        trees = QTabWidget(self)
        trees.setObjectName("tabs_trees")

        # A one-row header above the tree holds the collapse-all action.  The
        # tree is lazy — a group lists its entities only when expanded — so
        # collapsing is always cheap, while an "expand all" would materialise
        # every group of a large model and is deliberately not offered.
        tree_panel = QWidget(self)
        tree_layout = QVBoxLayout(tree_panel)
        tree_layout.setContentsMargins(0, 0, 0, 0)
        tree_layout.setSpacing(0)
        header = QWidget(tree_panel)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(4, 2, 4, 2)
        header_layout.setSpacing(4)
        collapse_btn = QToolButton(header)
        collapse_btn.setText("Collapse all")
        collapse_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        collapse_btn.setAutoRaise(True)
        collapse_btn.setToolTip("Collapse every group in the Model Tree")
        collapse_btn.clicked.connect(self._tree_view.collapseAll)
        header_layout.addWidget(collapse_btn)
        header_layout.addStretch(1)
        tree_layout.addWidget(header)
        tree_layout.addWidget(self._tree_view, 1)

        trees.addTab(tree_panel, "Model Tree")
        trees.addTab(self._placeholder_panel("Property tree", "a future release"), "Property Tree")
        self._tree_dock = QDockWidget(tr("Model"), self)
        self._tree_dock.setProperty("_title_msgid", "Model")
        self._tree_dock.setObjectName("dock_trees")
        self._tree_dock.setWidget(trees)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._tree_dock)

        self._inspector = PropertyInspector(self)
        self._inspector_dock = QDockWidget(tr("Inspector"), self)
        self._inspector_dock.setProperty("_title_msgid", "Inspector")
        self._inspector_dock.setObjectName("dock_inspector")
        self._inspector_dock.setWidget(self._inspector)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._inspector_dock)
        self.splitDockWidget(self._tree_dock, self._inspector_dock, Qt.Orientation.Vertical)

        self._message_log = MessageLog(self)
        self._message_log.setObjectName("log_messages")
        self._log_dock = QDockWidget(tr("Messages"), self)
        self._log_dock.setProperty("_title_msgid", "Messages")
        self._log_dock.setObjectName("dock_messages")
        self._log_dock.setWidget(self._message_log)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._log_dock)
        self._recipe_controller.build_dock()
        # A panel reopened via View ▸ Panels must refresh the maximise toggle —
        # connect each dock's visibility change to the synchroniser (which blocks
        # its own signals so it never overwrites _panels_visible_before).
        for dock in self._panel_docks():
            dock.visibilityChanged.connect(self._sync_maximise_checked)
        self._build_panels_menu()
        self._build_example_dialog()

    def _build_panels_menu(self) -> None:
        """Append a View ▸ Panels submenu with one show/hide toggle per panel."""
        panels = self._add_menu(self._view_menu, "Panels")
        for dock in self._panel_docks():
            panels.addAction(dock.toggleViewAction())

    def _build_example_dialog(self) -> None:
        """Build the modeless "Open example" chooser (builders + benchmarks).

        The chooser replaced the persistent Benchmark Library dock: choosing an
        example is an *entry point* — used once to preset a ``build_model`` +
        ``mesh`` recipe into the Recipe dock — not a workspace, so it should not
        hold dock space beside the Model Tree and the Recipe dock
        (``docs/gui_roadmap.md`` §1.1 reserves the left dock for the trees and
        the inspector).
        """
        from .views.benchmark_dialog import BenchmarkDialog

        self._example_dialog = BenchmarkDialog(self)
        self._example_dialog.open_requested.connect(self._open_example)

    def _on_open_example(self) -> None:
        """**File ▸ Open example…**: show the chooser dialog (modeless)."""
        self._example_dialog.show()
        self._example_dialog.raise_()
        self._example_dialog.activateWindow()

    def _open_example(self, example_id: str) -> None:
        """Preset the chosen example's ``build_model`` + ``mesh`` recipe and run it.

        One spelling of "open an example" (anti-pattern 17): a builder id
        (``builder:<name>``) presets through
        :func:`~fea_toolkit.benchmarks.catalogue.builder_recipe`, a catalogue id
        through :func:`~fea_toolkit.benchmarks.catalogue.benchmark_recipe`.  The
        recipe is then run immediately, so the example appears in the viewport
        and the Model Tree (the user-choice ``build_model`` parameters — e.g.
        the frame code — are edited in the step dialog, then re-run).
        """
        from ..benchmarks.catalogue import (
            benchmark_for_builder,
            benchmark_recipe,
            builder_recipe,
        )

        if example_id.startswith("builder:"):
            builder = example_id[len("builder:") :]
            entry = benchmark_for_builder(builder)
            recipe = benchmark_recipe(entry.id) if entry is not None else builder_recipe(builder)
            self._recipe_controller.panel.set_recipe(recipe)
            self.log(f"Building example {builder!r} …")
        else:
            try:
                recipe = benchmark_recipe(example_id)
            except (KeyError, ValueError) as exc:
                self.log(f"Could not open benchmark {example_id!r}: {exc}", "error")
                return
            self._recipe_controller.panel.set_recipe(recipe)
            self.log(f"Building benchmark {example_id!r} …")
        self._recipe_controller.run()

    def _size_bottom_docks(self) -> None:
        """Keep the Messages and Recipe docks to a fifth of the window height.

        Both sit in the bottom dock area beside each other, so they share one
        strip; sizing them together keeps the viewport dominant.
        """
        height = max(60, int(self.height() * 0.2))
        docks = [self._log_dock, self._recipe_controller.dock]
        self.resizeDocks(docks, [height] * len(docks), Qt.Orientation.Vertical)

    # ── Status bar ──────────────────────────────────────────────────

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.showMessage("Ready")

        self._units_label = QLabel("units \u2014")
        self._elem_label = QLabel("elem \u2014")
        self._coord_label = QLabel("x \u2014  y \u2014  z \u2014")
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setFixedWidth(160)
        self._progress.setVisible(False)

        for widget in (self._units_label, self._elem_label, self._coord_label, self._progress):
            bar.addPermanentWidget(widget)

    # ── View decoration (cursor readout) ─────────────────────────────

    def _decorate_view(self) -> None:
        """Prepare the status-bar cursor readout.

        The *interaction* extras -- ``enable_terrain_style`` (which keeps the
        model's Z axis vertical while orbiting) and ``track_mouse_position``
        (which feeds the status-bar coordinates) -- both need a live
        interactor, so they are installed from :meth:`showEvent`: pyvista
        raises ``RuntimeError`` for an off-screen or never-shown plotter.
        """
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(_CURSOR_POLL_MS)
        self._cursor_timer.timeout.connect(self._update_cursor_position)

    def showEvent(self, event):
        """Install the interactive extras once the viewport is live.

        ``enable_terrain_style`` keeps the viewport's Z axis vertical (terrain
        interaction); ``track_mouse_position`` feeds the status-bar cursor
        coordinates.  Both require an interactive viewport, so they are
        best-effort: an off-screen or never-shown plotter logs a warning and
        the window still opens (off-screen rendering is a legitimate use).
        """
        super().showEvent(event)
        # Size the bottom docks only when no saved layout was restored — a
        # restored ``restoreState()`` layout already carries its dock sizes.
        if not self._restored_layout:
            self._size_bottom_docks()
        if self._interaction_enabled:
            return
        self._interaction_enabled = True
        try:
            for interactor in self._quad.interactors:
                interactor.enable_terrain_style()
            self._interactor.track_mouse_position()
        except RuntimeError:
            self.log(
                "Interactive view controls unavailable (non-interactive viewport).",
                "warn",
            )
            return
        self._cursor_timer.start()

    def _update_cursor_position(self) -> None:
        """Refresh the status-bar coordinate readout from the last mouse event.

        Picking legitimately misses when the cursor is outside the render
        window or over no geometry, in which case the readout simply keeps its
        previous value -- so a failed pick is a no-op, not an error.
        """
        try:
            point = self._quad.active_interactor.pick_mouse_position()
        except Exception:
            return
        if point is None:
            return
        self._coord_label.setText(
            f"x {float(point[0]):.4g}  y {float(point[1]):.4g}  z {float(point[2]):.4g}"
        )

    # ── Model display ───────────────────────────────────────────────

    def _merge_hidden(self, view_selection: Any) -> Any:
        """Layer the hidden-element set over *view_selection* as exclusions.

        ``None`` when there is nothing to hide and no view lens.  Otherwise a
        ``Selection`` whose ``exclude_element_ids`` carries the hidden ids over
        any lens already on *view_selection*.  A node-scoped lens is returned
        unchanged: its joint expansion does not consult ``exclude_element_ids``
        (a known limitation), so folding the exclusions in would be ignored.
        "Node-scoped" means any lens that expands from joints — ``element_types``
        naming ``Node``, a ``node_ids`` / ``exclude_node_ids`` / ``constraints``
        criterion, or a type exclusion that leaves nodes in — not only one whose
        ``element_types`` names ``Node``.
        """
        if not self._session.hidden_elem_ids and view_selection is None:
            return None
        from dataclasses import replace

        from ..model.selection import Selection

        base = view_selection if view_selection is not None else Selection()
        if base._selects_nodes_explicitly():
            return view_selection
        excluded = set(base.exclude_element_ids or ())
        excluded.update(self._session.hidden_elem_ids)
        return replace(base, exclude_element_ids=sorted(excluded))

    def _warn_if_view_node_scoped(self) -> None:
        """Warn when hide / isolate cannot take visible effect on the active view.

        A node-scoped lens is the one case :meth:`_merge_hidden` returns
        unchanged — its joint expansion does not consult ``exclude_element_ids``
        — so the freshly hidden elements remain visible until the user switches
        to a view whose selection is not node-scoped.  "Node-scoped" means any
        lens that expands from joints — ``element_types`` naming ``Node``, a
        ``node_ids`` / ``exclude_node_ids`` / ``constraints`` criterion, or a
        type exclusion that leaves nodes in — not only one whose
        ``element_types`` names ``Node``.
        """
        view = self._session.views.active
        selection = view.selection if view is not None else None
        if selection is not None and selection._selects_nodes_explicitly():
            self.log(
                "This view's selection is node-scoped, so hidden elements remain visible here.",
                "warn",
            )

    def show_model(
        self,
        model: Any,
        color_by_section: bool = True,
        *,
        collapse_to_parents: bool = False,
        selection: Any = None,
        reset_view: bool = True,
        rebuild_tree: bool = True,
    ) -> None:
        """Render *model* into the embedded viewport.

        Args:
            model: A ``SAPModelData``, a ``MeshModel`` or an ``AnalysisBuilder``.
            color_by_section: Colour elements by section name.
            collapse_to_parents: Draw the unsplit members rather than their
                split sub-elements.  The GUI reaches the drawn members through
                the **Unprocessed** view instead, so this is ``False`` here and
                remains for callers that want the collapsed render directly.
            selection: Optional ``Selection`` narrowing what is drawn — a view's
                lens, applied without copying the model.
            reset_view: Reset the camera first.  ``False`` keeps the current
                camera of every viewport, which is what switching views wants.
            rebuild_tree: Rebuild the Model Tree for *model*.  ``False`` for a
                pure display change — the same model, so rebuilding would only
                throw away the user's selection and expansion.
        """
        from ..model.mesh_model import MeshModel
        from ..model.sap_data import SAPModelData
        from ..plotting.viewer import ModelViewer

        selection = self._merge_hidden(selection)

        cameras = None
        if not reset_view:
            cameras = [None] * len(self._quad.interactors)
            for index, interactor in enumerate(self._quad.interactors):
                with contextlib.suppress(Exception):
                    cameras[index] = interactor.camera_position

        # A new model replaces the previous scene outright -- the backend
        # *appends* actors, so without this the old geometry would linger
        # behind the new one.  A results overlay belongs to *one* view's
        # geometry, so a *view switch* remembers it (redrawn for the new case
        # below) while a fresh model load resets it upstream in
        # :meth:`_remember_source`.
        view_mode = self._view_mode
        self._stop_animation()
        self._backend.clear()

        if isinstance(model, MeshModel):
            viewer = ModelViewer(
                mesh_model=model,
                backend=self._backend,
                collapse_to_parents=collapse_to_parents,
                selection=selection,
            )
        elif isinstance(model, SAPModelData):
            viewer = ModelViewer(
                model_data=model,
                backend=self._backend,
                collapse_to_parents=collapse_to_parents,
                selection=selection,
            )
        else:
            viewer = ModelViewer(
                builder=model,
                backend=self._backend,
                collapse_to_parents=collapse_to_parents,
                selection=selection,
            )

        show_loads = self._actions["view.show_loads"].isChecked()
        show_load_colours = self._actions["view.show_load_colours"].isChecked()
        show_load_values = show_loads and self._actions["view.show_load_values"].isChecked()
        frame_colors = shell_colors = None
        if self._color_field is not None:
            frame_colors, shell_colors = colour_by_field(model, self._color_field)
        viewer.show_model(
            show_nodes=self._actions["view.show_nodes"].isChecked(),
            show_frames=self._actions["view.show_frames"].isChecked(),
            show_shells=self._actions["view.show_shells"].isChecked(),
            show_links=self._actions["view.show_links"].isChecked(),
            show_springs=self._actions["view.show_springs"].isChecked(),
            spring_style=self._display.spring_style,
            color_by_section=color_by_section,
            shell_opacity=float(self._shell_opacity.value()),
            shrink=float(self._shrink.value()),
            show_restraints=self._actions["view.show_restraints"].isChecked(),
            restraint_style=self._display.restraint_style,
            show_loads=show_loads,
            load_factors=self._load_source_factors(model)
            if show_loads or show_load_colours
            else None,
            load_scale=self._load_scale.value() / 100.0,
            load_area_style=self._display.load_area_style,
            show_load_colours=show_load_colours,
            show_load_values=show_load_values,
            show_extruded=self._actions["view.show_extruded"].isChecked(),
            extruded_detail=self._display.extruded_detail,
            frame_colors=frame_colors,
            shell_colors=shell_colors,
        )
        self._viewer = viewer
        self._model = model
        self._selection_index = SelectionIndex.from_viewer(viewer)
        # The Inspector describes one object, but support conditions live on the
        # model (keyed by node id), so it is given the parsed source — which keeps
        # its restraints and constraint assignments across every view — rather
        # than the model currently drawn.  With no store (an archive) it falls
        # back to the displayed model, which simply has neither.
        self._inspector.set_source_model(
            self._session.store.raw() if self._session.store is not None else model
        )
        # Resolved soil springs live on the preprocessed MeshModel (its
        # ``point_springs`` is a resolved list), not the raw SAPModelData — so
        # the Inspector is given the processed model for those, alongside the
        # raw model (above) for the spring definitions and assignments.
        processed = self._session.store.preprocessed() if self._session.store is not None else None
        if processed is None and isinstance(model, MeshModel):
            processed = model
        self._inspector.set_processed_model(processed)
        if rebuild_tree:
            self._tree_model.set_model(
                self._tree_store(model),
                self._session.views.views(),
                self._session.named_selections,
            )
        if cameras is None:
            self._quad.apply_orientations()
        else:
            for interactor, camera in zip(self._quad.interactors, cameras):
                if camera is not None:
                    with contextlib.suppress(Exception):
                        interactor.camera_position = camera
        self._update_units_label()
        self._set_model_actions_enabled(self._session.store is not None)
        self._set_analysis_actions_enabled()
        self._set_view_actions_enabled()
        self._reapply_view_mode(view_mode)
        # Re-assert the model-skeleton visibility from the buttons as the last
        # step of a (re-)render.  ``show_model`` already draws the skeleton
        # according to the toggles, but a view switch also re-draws the results
        # overlays and any path that re-shows a category afterwards would leave
        # the viewport showing a beam / shell / node layer its button says is
        # off.  Forcing the visibility back here keeps the display following
        # the buttons across a case or mode change.
        self._sync_display_toggles()
        self.log("Displayed model geometry.")

    def _tree_store(self, fallback: Any) -> Any:
        """The store the Model Tree reads — the session's, or a transient one.

        The tree reads the session's store when it supplies the geometry the
        view currently displays (the raw model or its preprocessed mesh), so an
        HDF5-backed store can serve collections without materialising a graph.
        Otherwise a transient in-memory store wraps *fallback* — a standalone
        results archive's display model — so tree nodes and ``index_for``
        resolve against the geometry actually on screen.
        """
        store = self._session.store
        if store is not None and (
            fallback is None or fallback is store.raw() or fallback is store.preprocessed()
        ):
            return store
        if fallback is None:
            return None
        from ..io.model_store import InMemoryModelStore

        return InMemoryModelStore(fallback)

    def _reset_session_display(self) -> None:
        """Reset the display and results toggles for a freshly opened model.

        Called when a new model replaces the previous one — never when switching
        views of the same model, where the user's visibility and overlay choices
        must survive (see :meth:`_reapply_view_mode`).
        """
        for key in (
            "view.show_nodes",
            "view.show_frames",
            "view.show_shells",
            "view.show_links",
            "view.show_springs",
            "view.show_restraints",
        ):
            self._set_toggle_checked(key, True)
        # Loads are dense, so they start hidden until asked for.
        self._set_toggle_checked("view.show_loads", False)
        self._set_toggle_checked("view.show_load_colours", False)
        # ... and the load source falls back to the new model's first case.
        from dataclasses import replace

        self._display = replace(self._display, load_source="")
        self._load_source.clear()
        # Extruded shapes is a user preference, not a per-model default: it
        # keeps the state the settings file loaded (off unless the user asked).
        self._set_toggle_checked("view.show_extruded", self._display.show_extruded)
        self._stop_animation()
        # A fresh model's transient histories belong to the previous session —
        # clear them so a stale nonlinear-dynamic result can never animate.
        self._nld_frames.clear()
        self._nld_times.clear()
        # The session's named selections and last run were already cleared by
        # ``_remember_source`` → ``Session.reset()``.
        self._set_toggle_checked("results.animate", False)
        self._set_toggle_checked("results.deformed", False)
        self._sync_force_toggles(False)
        self._set_toggle_checked("results.shell_forces", False)
        # Reset the decoration to centreline (or extrusions, if that preference
        # was saved) and put the toolbar radio buttons in step.
        self._view_mode = "extrusions" if self._display.show_extruded else "centreline"
        self._sync_view_mode_actions()

    def _update_units_label(self) -> None:
        """Show the model's unit system in the status bar."""
        from ..io.model_store import model_header

        if self._model is None:
            self._units_label.setText("units \u2014")
            return
        self._units_label.setText(model_header(self._model).units_label())

    # ── Logging ─────────────────────────────────────────────────────

    def _log_opensees_runtime(self) -> None:
        """Report where OpenSeesPy will run (and its version) to the message log.

        One line at start-up tells the user whether the "separate" build found
        OpenSeesPy in-process or will delegate to the configured interpreter —
        including the OpenSeesPy version, so a wrong or stale environment is
        visible immediately instead of at the first failed solve.  When *no*
        solver is available (neither OpenSeesPy nor PyNiteFEA), a warning is
        logged so an analysis attempt that would fail is explained up front.
        """
        from ..opensees.runtime import describe_opensees_runtime, opensees_runnable
        from ..pynite.runtime import pynite_available

        explicit = load_opensees_setting()
        try:
            self.log(describe_opensees_runtime(explicit))
        except Exception as exc:  # a broken interpreter must not break start-up
            self.log(f"Could not detect the OpenSeesPy runtime: {exc}", "warn")
        # ``opensees_runnable`` probes a subprocess and returns ``False`` (never
        # raises) when the configured interpreter is missing or unusable, so the
        # availability check needs no guard — a broken interpreter still leaves
        # the PyNite fallback in play.
        if not opensees_runnable(explicit) and not pynite_available():
            self.log(
                "No usable solver was found: neither OpenSeesPy nor PyNiteFEA "
                "could run.  Check the configured interpreter or install a "
                "supported solver before running an analysis.",
                "warn",
            )

    def log(self, message: str, level: str = "info") -> None:
        """Append a line to the message log (``info`` | ``warn`` | ``error``)."""
        log_widget = getattr(self, "_message_log", None)
        if log_widget is not None:
            log_widget.log(message, level)

    def _on_tree_selection(self, current, _previous=None) -> None:
        """Show the selected entity in the inspector and highlight it below.

        Two kinds of row reach here: a **view** (switch the scene and report the
        view's counts) and a **model entity** (inspect it and highlight it).  The
        viewport half rides on ``ModelViewer.highlight_elements`` /
        ``highlight_nodes``, which resolve SAP labels back to geometry from the
        *same* extracted geometry the display was built from -- so the reverse
        (tree -> viewport) direction needs no cell-id map, only the pick
        direction does (``docs/gui_roadmap.md`` design rule 7).
        """
        entity = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        if isinstance(entity, View):
            self._activate_view(entity)
            return
        self._inspector.show_object(entity)
        self._highlight_entity(entity)
        name = self._load_entity_name(entity)
        if name is not None:
            self._select_load_source(name)

    def _activate_view(self, view: View) -> None:
        """Display the scene *view* names, without disturbing the tree.

        The geometry lives in the registry, so a view carries only its counts and
        provenance; the camera is kept, because switching between views of the
        same model should not move the user's viewpoint.
        """
        self._show_view(view)

    def _show_view(
        self, view: View, *, rebuild_tree: bool = False, reset_view: bool = False
    ) -> None:
        """Render *view* — its source, through its selection — and report it.

        A geometry or results view draws the model into the viewport; a table or
        figure view raises its own central page instead, because those payloads
        are not model geometry.

        Args:
            view: The view to display.
            rebuild_tree: Rebuild the Model Tree.  Needed when the view's *name*
                changed (the row's label is the name); a rebuild invalidates the
                current index, so it is skipped for a plain switch — otherwise Qt
                reports an empty selection and the Inspector is cleared again.
            reset_view: Fit every viewport to the incoming geometry instead of
                keeping the current cameras.  A plain view switch keeps the
                cameras (``False``); opening a fresh project fits the viewports
                so the outgoing project's secondary cameras are not restored,
                and the caller then restores the primary camera it saved.
        """
        previous = self._session.views.active
        self._session.views.set_active(view.key)
        if previous is not None and previous.key != view.key:
            # A view switch invalidates the animation that was drawing the old
            # view's history: stop the timer and clear the toggle so animation
            # can only restart from the newly active view's data.
            self._stop_animation()
            self._set_toggle_checked("results.animate", False)
        if view.kind in (GEOMETRY, RESULTS):
            # A node-scoped lens ignores the hidden-element exclusions, so the
            # hidden elements stay visible until a non-node-scoped view is shown.
            if self._session.hidden_elem_ids:
                self._warn_if_view_node_scoped()
            source = self._session.views.source(view.key)
            if source is None:
                return
            self._stack.setCurrentWidget(self._viewport_container)
            self.show_model(
                source,
                reset_view=reset_view,
                rebuild_tree=rebuild_tree,
                selection=view.selection,
            )
        elif view.kind == TABLE:
            if rebuild_tree:
                self._rebuild_tree()
            self._show_table_view(view)
        elif view.kind == FIGURE:
            if rebuild_tree:
                self._rebuild_tree()
            self._show_figure_view(view)
        else:
            return
        self._inspector.show_object(self._session.views.get(view.key))
        self._set_view_actions_enabled()
        # A case/view switch changes the data the live object report reads, so
        # re-resolve the reported frame against the newly active view.
        self._refresh_object_report()
        self.log(f"Showing view: {view.name}.")

    def _rebuild_tree(self) -> None:
        """Refresh the Model Tree for the current model and registered views.

        ``show_model`` repopulates the tree as a side effect of drawing geometry,
        so a geometry or results view keeps it current.  A table or figure view
        raises its own central page and never calls ``show_model``, which left
        every table/figure registered by a recipe run invisible in the
        **DataViews** group (the tree's key for it is ``"views"``).  This
        repopulates the tree without touching the viewport.
        """
        self._tree_model.set_model(
            self._tree_store(self._model),
            self._session.views.views(),
            self._session.named_selections,
        )
        self._sync_tree_visibility()

    def _show_table_view(self, view: View) -> None:
        """Render a ``table`` view — a check's findings as a read-only grid.

        The cells are pre-formatted by the verb that produced the
        :class:`~fea_toolkit.workflow.steps.Table`, so this is a renderer: it
        lays the payload out verbatim and never reformats a value.
        """
        from qtpy.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

        table = self._session.views.table(view.key)
        if table is None:
            return
        if self._table_page is None:
            self._table_page = QWidget(self)
            layout = QVBoxLayout(self._table_page)
            layout.setContentsMargins(6, 6, 6, 6)
            self._table_widget = QTableWidget(self._table_page)
            self._table_widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self._table_widget.horizontalHeader().setSectionResizeMode(
                QHeaderView.ResizeMode.Stretch
            )
            layout.addWidget(self._table_widget)
            self._stack.addWidget(self._table_page)

        self._table_widget.clear()
        self._table_widget.setColumnCount(len(table.columns))
        self._table_widget.setRowCount(len(table.rows))
        self._table_widget.setHorizontalHeaderLabels([str(c) for c in table.columns])
        self._table_widget.setVerticalHeaderLabels([str(i + 1) for i in range(len(table.rows))])
        for row, cells in enumerate(table.rows):
            for column, cell in enumerate(cells):
                self._table_widget.setItem(row, column, QTableWidgetItem(str(cell)))
        self._stack.setCurrentWidget(self._table_page)

    def _show_figure_view(self, view: View) -> None:
        """Render a ``figure`` view — a chart's Matplotlib figure on a canvas.

        Each figure is embedded in **exactly one** canvas, created lazily and
        cached by figure key.  A Matplotlib figure must not be re-parented across
        multiple canvases: wrapping the same figure in a new
        :class:`~matplotlib.backends.backend_qtagg.FigureCanvasQTAgg` on every
        switch re-runs its layout each time, so the legend and markers visibly
        inflate.  The page is shared; only the canvas widget it shows changes.
        """
        figure = self._session.views.figure(view.key)
        if figure is None:
            return
        if self._figure_page is None:
            self._figure_page = QWidget(self)
            self._figure_layout = QVBoxLayout(self._figure_page)
            self._figure_layout.setContentsMargins(0, 0, 0, 0)
            self._stack.addWidget(self._figure_page)

        # Detach the canvas currently on the page without deleting it — a cached
        # canvas stays alive and is re-attached when its figure is shown again.
        while self._figure_layout.count():
            item = self._figure_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()

        canvas = self._figure_canvases.get(view.key)
        if canvas is None or getattr(canvas, "figure", None) is not figure:
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

            canvas = FigureCanvasQTAgg(figure)
            self._figure_canvases[view.key] = canvas
        self._figure_layout.addWidget(canvas)
        canvas.show()
        canvas.draw()
        self._stack.setCurrentWidget(self._figure_page)

    # ── Derived views (Edit menu) ────────────────────────────────────

    def _on_duplicate_view(self) -> None:
        """**Edit ▸ Duplicate view**: copy the active view and narrow it.

        The duplicate is a *lens on a lens* — it shares its parent's geometry and
        adds a ``Selection`` — so the dialog asks for that selection straight
        away: an unfiltered duplicate would just be the parent again.
        """
        parent = self._session.views.active
        if parent is None:
            return
        from .views.selection_dialog import SelectionDialog

        selection = SelectionDialog.edit(parent.selection, self)
        if selection is None:  # cancelled
            return
        key = self._next_derived_key(parent.key)
        name = f"{parent.name} \u00b7 {selection.to_string() or 'unfiltered'}"
        view = self._session.views.add_derived(key, name, parent.key, selection)
        if view is None:
            return
        self._show_view(view, rebuild_tree=True)
        self.log(f"Added view: {name}.")

    def _on_edit_view_selection(self) -> None:
        """**Edit ▸ Edit view selection…**: re-filter the active derived view."""
        view = self._session.views.active
        if view is None or view.parent is None:
            return
        parent = self._session.views.get(view.parent)
        from .views.selection_dialog import SelectionDialog

        selection = SelectionDialog.edit(view.selection, self)
        if selection is None:  # cancelled
            return
        stem = parent.name if parent is not None else view.name
        name = f"{stem} \u00b7 {selection.to_string() or 'unfiltered'}"
        updated = self._session.views.add_derived(view.key, name, view.parent, selection)
        if updated is None:
            return
        self._show_view(updated, rebuild_tree=True)
        self.log(f"Updated view: {name}.")

    def _next_derived_key(self, parent_key: str) -> str:
        """A derived-view key no registered view is using."""
        index = 1
        while self._session.views.get(f"{parent_key}:{index}") is not None:
            index += 1
        return f"{parent_key}:{index}"

    def _set_view_actions_enabled(self) -> None:
        """Enable duplication / selection editing to match the active view."""
        active = self._session.views.active
        self._actions["edit.duplicate_view"].setEnabled(active is not None)
        self._actions["edit.edit_selection"].setEnabled(
            active is not None and active.kind == GEOMETRY and active.parent is not None
        )
        # A deformed shape needs a results view that carries displacement:
        # a pressed button that could only report "nothing to draw" is worse
        # than a disabled one that is greyed until it can work.
        repository = self._session.views.results(active.key) if active is not None else None
        case = _case_of(active)
        self._actions["results.deformed"].setEnabled(
            repository is not None and bool(case) and repository.has_displacements(case)
        )
        # Animation animates the deformed shape, so it is enabled exactly when
        # the deformed overlay is (a displacement field is its only input) — or
        # when the active view is a nonlinear-dynamic table whose transient
        # history is stored separately and animates in the viewport.
        nld_key = active.key if active is not None else None
        has_nld_history = bool(nld_key and self._nld_frames.get(nld_key))
        self._actions["results.animate"].setEnabled(
            has_nld_history
            or (repository is not None and bool(case) and repository.has_displacements(case))
        )
        # The same rule for the flag diagram, on end forces — and the quantity
        # selector is greyed with it, so it cannot look like it is choosing
        # something the archive has none of.
        has_forces = repository is not None and bool(case) and repository.has_forces(case)
        self._actions["results.forces"].setEnabled(has_forces)
        self._actions["view.show_forces"].setEnabled(has_forces)
        self._force_quantity.setEnabled(has_forces)
        # The shell overlay is enabled exactly when the archive recorded shell
        # resultants — and its quantity selector is greyed with it.
        has_shell_forces = (
            repository is not None and bool(case) and repository.has_shell_forces(case)
        )
        self._actions["results.shell_forces"].setEnabled(has_shell_forces)
        self._shell_quantity.setEnabled(has_shell_forces)
        # The decoration radio buttons mirror their result overlays' readiness.
        self._actions["decoration.force"].setEnabled(has_forces)
        self._actions["decoration.shell"].setEnabled(has_shell_forces)
        self._actions["decoration.deformed"].setEnabled(
            self._actions["results.deformed"].isEnabled()
        )
        self._actions["decoration.animated"].setEnabled(
            self._actions["results.animate"].isEnabled()
        )
        # Saving needs a result to write — the active view decides.
        self._actions["file.save_results"].setEnabled(repository is not None)

    def _highlight_entity(self, entity: Any) -> None:
        """Highlight *entity* in the viewport, replacing the previous highlight.

        Entities with no geometry of their own (materials, sections, load
        definitions) simply clear the highlight.
        """
        if self._viewer is None:
            return
        self._viewer.clear_highlights()
        attr, value = _entity_identity(entity)
        if attr is None:
            return
        if attr == "node_id":
            self._viewer.highlight_nodes([value], color=_SELECT_NODE_COLOR)
        elif attr == "area_id":
            self._viewer.highlight_elements(area_ids=[value], color=_SELECT_COLOR)
        else:
            self._viewer.highlight_elements(frame_ids=[value], color=_SELECT_COLOR)

    def _on_clear_highlights(self) -> None:
        """Drop the current selection highlight from the viewport."""
        if self._viewer is not None:
            self._viewer.clear_highlights()

    # ── Decoration / view mode (single source of truth) ─────────────

    def _set_view_mode(self, mode: str) -> None:
        """Activate one decoration and turn every other one off.

        The seven toolbar radio buttons (centreline / extrusions / loads /
        1D force / 2D force / deformed / animated) all route here, so exactly
        one decoration is active at a time — the combinations the user asked to
        forbid (extrusions over a deflected shape or force diagram, say).
        ``centreline`` is the base: it clears every overlay and leaves the line
        skeleton drawn, which is what picking, marquee and right-click rely on.

        The overlay handlers (:meth:`_on_deformed_toggled` and friends) keep
        their own logic; this method only drives them in the right order and
        then re-syncs the buttons and menu toggles via
        :meth:`_sync_view_mode_actions`.
        """
        from dataclasses import replace

        previous = self._view_mode
        self._view_mode = mode
        extruded_was = previous == "extrusions"
        loads_were = previous == "loads"

        # Clear every overlay, then every decoration.
        self._stop_animation()
        self._clear_deformed()
        self._clear_forces()
        self._clear_shell_forces()
        self._set_toggle_checked("results.deformed", False)
        self._set_toggle_checked("results.animate", False)
        self._sync_force_toggles(False)
        self._set_toggle_checked("results.shell_forces", False)
        self._set_toggle_checked("view.show_loads", False)
        self._set_toggle_checked("view.show_extruded", False)
        self._display = replace(self._display, show_extruded=False)

        geometry_changed = (mode == "extrusions") != extruded_was or (mode == "loads") != loads_were

        if mode == "extrusions":
            self._display = replace(self._display, show_extruded=True)
            self._set_toggle_checked("view.show_extruded", True)
            self._refresh_display()
        elif mode == "loads":
            self._set_toggle_checked("view.show_loads", True)
            self._refresh_display()
        elif mode in ("deformed", "animated", "force", "shell"):
            if geometry_changed:
                # Rebuild without extrusions/loads; show_model re-applies the
                # overlay for the new mode via _reapply_view_mode.
                self._refresh_display()
            elif mode == "deformed":
                if not self._apply_deformed() and not self._apply_deformed_history_frame():
                    self._view_mode = "centreline"
            elif mode == "animated":
                if not self._apply_animate():
                    self._view_mode = "centreline"
            elif mode == "force":
                if not self._apply_forces():
                    self._view_mode = "centreline"
            elif not self._apply_shell_forces():
                self._view_mode = "centreline"
        elif geometry_changed:
            # centreline (or an unknown mode): drop the extrusions / loads.
            self._refresh_display()

        self._sync_view_mode_actions()

    def _sync_view_mode_actions(self) -> None:
        """Set the radio buttons and menu toggles to match ``self._view_mode``.

        Uses :meth:`_set_toggle_checked` (signals blocked) so re-asserting the
        state never re-enters a handler.
        """
        mode = self._view_mode
        for name in self._decoration_actions:
            self._set_toggle_checked(f"decoration.{name}", name == mode)
        self._set_toggle_checked("view.show_extruded", mode == "extrusions")
        self._set_toggle_checked("view.show_loads", mode == "loads")
        self._sync_force_toggles(mode == "force")
        self._set_toggle_checked("results.shell_forces", mode == "shell")
        self._set_toggle_checked("results.deformed", mode in ("deformed", "animated"))
        self._set_toggle_checked("results.animate", mode == "animated")

    def _reapply_view_mode(self, mode: str) -> None:
        """Re-draw the single active overlay after :meth:`show_model` rebuilt.

        :meth:`show_model` clears the scene, so the one decoration that was on
        must be re-read from the new view's case (and the animation restarted)
        rather than silently dropped.  A view that cannot supply the data is
        skipped — its action was just disabled by :meth:`_set_view_actions_enabled`.
        """
        if mode == "animated":
            if self._actions["results.animate"].isEnabled():
                self._apply_animate()
        elif mode == "deformed" and self._actions["results.deformed"].isEnabled():
            self._apply_deformed()
        elif mode == "force" and self._actions["results.forces"].isEnabled():
            self._apply_forces()
        elif mode == "shell" and self._actions["results.shell_forces"].isEnabled():
            self._apply_shell_forces()

    # ── Results overlays (Results menu) ─────────────────────────────

    def _on_deformed_toggled(self, checked: bool) -> None:
        """**Results ▸ Deformed shape**: overlay the active case's deformation.

        Routed through :meth:`_set_view_mode`, so the deformed shape is one
        decoration among the others (mutually exclusive).  The amplification is
        a *display* choice: the archive's displacements are read in model units
        and never modified, only drawn at the scale.
        """
        self._set_view_mode("deformed" if checked else "centreline")

    def _apply_deformed(self) -> bool:
        """Draw the active case's deformed shape; ``False`` when there is none."""
        displacements = self._active_displacements()
        if not displacements:
            self.log("No displacement data in this view — nothing to deform.", "error")
            return False

        self._viewer.overlay_deformed(
            displacements,
            scale=None,
            auto_fraction=self._deformed_scale.value() / 100.0,
        )
        self._viewer.show()
        self.log(f"Deformed shape: {self._deformed_scale.value():g}% of model.")
        return True

    def _apply_deformed_history_frame(self) -> bool:
        """Draw a static frame of the active nonlinear-dynamic history.

        :meth:`_apply_deformed` reads the active results repository, which a
        nonlinear-dynamic table view does not have — its transient history lives
        in ``_nld_frames``.  ``_apply_deformed``'s callers fall back here —
        stopping that view's animation, and re-scaling the deformed overlay — so
        the shape rests at its peak frame rather than dropping to the centreline.
        Returns ``False`` when there is no history to draw.
        """
        view = self._session.views.active
        key = view.key if view is not None else None
        frames = self._nld_frames.get(key) if key else None
        if not frames:
            return False
        frame = _peak_step_frame(frames)
        if not frame:
            return False
        fraction = self._deformed_scale.value() / 100.0
        self._viewer.overlay_deformed(
            frame,
            scale=self._viewer.deformed_amplification(frame, fraction),
        )
        self._viewer.show()
        self.log(f"Deformed shape: {self._deformed_scale.value():g}% of model.")
        return True

    def _on_deformed_scale_changed(self, _value: float) -> None:
        """Update the deformed overlay after its size changed.

        In ``deformed`` mode the overlay is re-drawn at the new size; in
        ``animated`` mode the running animation's base amplification is re-derived
        so its next tick uses the new size.  Only these two modes are affected —
        changing the knob must not *start* drawing, which would make the spin box
        a second way to trigger the action.  The deformed shape and the flag
        diagram now have **separate** knobs, because an amplification and a
        length-per-force factor are not the same number; both are expressed as a
        percentage of the model diagonal so neither needs to know the model's
        units.  When the active view has no results repository (a nonlinear-
        dynamic table view), :meth:`_apply_deformed_history_frame` supplies the
        peak-frame overlay instead, matching :meth:`_set_view_mode`.
        """
        if self._view_mode == "deformed":
            self._clear_deformed()
            if not self._apply_deformed():
                self._apply_deformed_history_frame()
        elif self._view_mode == "animated":
            fraction = self._deformed_scale.value() / 100.0
            reference = self._anim_peak_frame if self._anim_step_mode else self._anim_displacements
            if reference:
                self._anim_base_scale = self._viewer.deformed_amplification(reference, fraction)

    def _on_force_scale_changed(self, _value: float) -> None:
        """Re-draw the flag diagram after its size changed (same rule: no start)."""
        if self._view_mode == "force":
            self._clear_forces()
            self._apply_forces()

    def _on_clear_results(self) -> None:
        """**Results ▸ Clear results**: remove every results overlay."""
        self._set_view_mode("centreline")
        self.log("Cleared the results overlay.")

    def _active_results_source(self) -> tuple[Any, str]:
        """``(repository, case)`` for the active view — ``(None, "")`` without one.

        Every results accessor needs the same pair, and the force overlay needs
        it twice: once for the entries and once for how the archive records
        them.
        """
        view = self._session.views.active
        repository = self._session.views.results(view.key) if view is not None else None
        case = _case_of(view) or ""
        return repository, case

    def _active_displacements(self) -> dict:
        """``{node_id: (dx, dy, dz)}`` for the active results view, else ``{}``."""
        repository, case = self._active_results_source()
        if repository is None or not case:
            return {}
        return repository.nodal_displacements(case)

    def _clear_deformed(self) -> None:
        """Remove the deformed overlay, leaving the model itself drawn."""
        if self._viewer is not None:
            self._viewer.clear_deformed()

    def _pushover_step_frames(self, repository: Any, case: str) -> list:
        """Per-step displacement fields for a pushover/cyclic case, else ``[]``.

        A pushover (or cyclic) results view carries its full
        ``pushover/<direction>/<load_type>/node_disp_*`` history (threaded through
        ``ResultsPresenter.show_pushover_result`` / ``show_cyclic_result``); this
        turns it into ``[{node_id: (dx, dy, dz)}]`` per recorded step so the
        animation can step through it.  Non-pushover/cyclic cases return ``[]``.
        """
        import numpy as np

        parsed = pushover_case_segment(case)
        if parsed is None:
            return []
        direction, load_type = parsed
        raw = repository.to_arrays()
        dx = raw.get(f"pushover/{direction}/{load_type}/node_disp_x")
        tags = raw.get(f"pushover/{direction}/{load_type}/node_tag")
        if dx is None or tags is None:
            return []
        dy = raw.get(f"pushover/{direction}/{load_type}/node_disp_y")
        dz = raw.get(f"pushover/{direction}/{load_type}/node_disp_z")
        # Map the sorted pushover node tags back to node ids via the geometry.
        geo_tags = raw.get("node_tag")
        geo_ids = raw.get("node_sap_id")
        tag_to_id: dict = {}
        if geo_tags is not None:
            for i, tag in enumerate(np.asarray(geo_tags)):
                node_id = str(np.asarray(geo_ids)[i]) if geo_ids is not None else str(tag)
                tag_to_id[int(tag)] = node_id
        n_step = dx.shape[0]
        frames = []
        for k in range(n_step):
            field: dict = {}
            for j, tag in enumerate(np.asarray(tags)):
                node_id = tag_to_id.get(int(tag), str(tag))
                field[node_id] = np.array(
                    [
                        float(dx[k, j]),
                        float(dy[k, j]) if dy is not None else 0.0,
                        float(dz[k, j]) if dz is not None else 0.0,
                    ],
                    dtype=float,
                )
            frames.append(field)
        return frames

    def _active_step_frames(self) -> tuple[list, list]:
        """Per-step frames and time labels for the active view, else ``([], [])``.

        Pushover histories are read from the results archive; nonlinear-dynamic
        histories from the transient payload stored when its result was shown.
        A view with no recorded history animates as a single oscillating field
        instead (see :meth:`_on_animate_toggled`).
        """
        repository, case = self._active_results_source()
        if repository is not None:
            frames = self._pushover_step_frames(repository, case)
            if frames:
                return frames, []
        view = self._session.views.active
        key = view.key if view is not None else None
        if key:
            frames = self._nld_frames.get(key)
            if frames:
                return frames, self._nld_times.get(key, [])
        return [], []

    def _analysis_tag_map(self) -> dict:
        """``{node_tag: node_id}`` for the analysis mesh, not the displayed model.

        Transient histories are keyed by the OpenSees node tag the solver
        assigned, while the deformed overlay is keyed by node id.  The mapping
        must come from the mesh the analysis ran on — whose generated (split /
        meshed) nodes carry the tags in the history — not whichever model the
        viewport happens to display, so an animation started from an unprocessed
        or external-results view still re-keys generated-node tags correctly.
        Falls back to the displayed model's mapping when no store holds a mesh.
        """
        mesh = self._session.store.preprocessed() if self._session.store is not None else None
        nodes = getattr(mesh, "nodes", None) or {}
        tag_to_id = {
            getattr(node, "node_tag", None): node_id
            for node_id, node in nodes.items()
            if getattr(node, "node_tag", None) is not None
        }
        if not tag_to_id and self._viewer is not None:
            tag_to_id = self._viewer.node_ids_by_tag()
        return tag_to_id

    def _nld_step_frames(self, payload: Any) -> tuple[Any, list]:
        """Per-step displacement frames for a nonlinear-dynamic result.

        The ``nonlinear_dynamic`` verb's payload carries the transient
        ``data["displacements"]`` — ``{node_tag: ndarray(shape=(n_steps, 3))}``
        — keyed by the OpenSees node tag the solver assigned.  Each history is
        converted to a NumPy array once and re-keyed to the node id the overlay
        draws, and the per-step ``{node_id: (dx, dy, dz)}`` fields are built one
        tick at a time by the returned :class:`_NldStepHistory` — never eagerly
        on the GUI thread.  Returns an empty history when the payload holds no
        transient.
        """
        data = getattr(payload, "data", None) or {}
        if not isinstance(data, dict):
            return _NldStepHistory({}), []
        history = data.get("displacements") or {}
        if not isinstance(history, dict) or not history:
            return _NldStepHistory({}), []
        tag_to_id = self._analysis_tag_map()
        arrays: dict = {}
        for tag, hist in history.items():
            arr = np.asarray(hist, dtype=float)
            if arr.ndim != 2 or arr.shape[1] < 3:
                continue
            node_id = tag_to_id.get(tag, str(tag))
            arrays[node_id] = arr
        times = data.get("times")
        time_labels = (
            [float(t) for t in np.asarray(times, dtype=float)] if times is not None else []
        )
        return _NldStepHistory(arrays), time_labels

    def _restore_transient_histories(self, repository) -> None:
        """Restore transient animation histories from a reopened project's archive.

        A saved project persists the nonlinear-dynamic transient block (via
        :func:`~fea_toolkit.io.npz_writer.collect_transient_arrays`) under each
        run's result label; on reopen the summary table is rebuilt but its
        animation history is not, so this re-keys the block back into
        ``_nld_frames`` / ``_nld_times`` — the same dicts the live path fills —
        so Results ▸ Animate works without re-running the analysis.
        """
        from .controllers.view_registry import _table_key

        restored = 0
        for case in repository.transient_cases():
            if not repository.has_transient_displacements(case):
                continue
            times, _base_shear, displacements = repository.transient_nodal_displacements(case)
            if not displacements:
                continue
            key = _table_key(case)
            self._nld_frames[key] = _NldStepHistory(displacements)
            self._nld_times[key] = (
                [float(t) for t in np.asarray(times, dtype=float)] if times is not None else []
            )
            restored += 1
        if restored:
            self._set_view_actions_enabled()

    def _ensure_analysis_mesh_displayed(self) -> None:
        """Render the geometry the active step history is keyed to.

        A nonlinear-dynamic history is re-keyed by the store mesh's node ids
        (via :meth:`_analysis_tag_map`), so animating it must draw that mesh.  A
        pushover history is keyed to its archive's own geometry — the results
        view's source model — so it must draw that, never the preprocessed store
        mesh (which may be a different model).
        """
        repository, _ = self._active_results_source()
        if repository is not None:
            view = self._session.views.active
            target = self._session.views.source(view.key) if view is not None else None
        else:
            target = self._session.store.preprocessed() if self._session.store is not None else None
        if target is not None and self._model is not target:
            self.show_model(target, reset_view=False, rebuild_tree=False)

    def _on_animate_toggled(self, checked: bool) -> None:
        """**Results ▸ Animate deformed shape**: animate the active shape.

        A single displacement field (a mode shape, a static/RS field) oscillates
        at a sinusoidally varying scale; a pushover or nonlinear-dynamic view
        steps through its recorded history instead.  Routed through
        :meth:`_set_view_mode`: animation is the deformed shape plus motion, so
        turning it off leaves the shape at rest (``deformed``) rather than
        clearing it.
        """
        self._set_view_mode("animated" if checked else "deformed")

    def _apply_animate(self) -> bool:
        """Start the animation timer; ``False`` when there is nothing to animate."""
        fraction = self._deformed_scale.value() / 100.0
        frames, times = self._active_step_frames()
        if frames:
            self._anim_step_mode = True
            self._anim_frames = frames
            self._anim_frame_index = 0
            self._anim_times = times
            # Bring the viewport forward before the history is drawn into it, and
            # make sure the geometry the history is keyed to is what is drawn —
            # the store mesh for a nonlinear-dynamic history, the archive's own
            # geometry for a pushover one — not a previously displayed
            # unprocessed / external-results model.
            self._stack.setCurrentWidget(self._viewport_container)
            self._ensure_analysis_mesh_displayed()
            # Base the scale on the peak frame, not the last one, so a decaying
            # history whose peak is mid-record is never amplified by its
            # near-zero final frame.
            self._anim_peak_frame = _peak_step_frame(frames)
            self._anim_base_scale = self._viewer.deformed_amplification(
                self._anim_peak_frame, fraction
            )
        else:
            displacements = self._active_displacements()
            if not displacements:
                self.log("No displacement data in this view — nothing to animate.", "error")
                return False
            self._anim_step_mode = False
            self._anim_frames = []
            self._anim_times = []
            self._viewer.overlay_deformed(displacements, scale=None, auto_fraction=fraction)
            self._viewer.show()
            self._anim_displacements = displacements
            self._anim_base_scale = self._viewer.deformed_amplification(displacements, fraction)
        self._anim_phase = 0.0
        if self._anim_timer is None:
            self._anim_timer = QTimer(self)
            self._anim_timer.setInterval(40)
            self._anim_timer.timeout.connect(self._anim_tick)
        self._anim_timer.start()
        return True

    def _anim_tick(self) -> None:
        """Redraw the animated shape at the next phase (oscillate) or step."""
        if self._anim_step_mode and self._anim_frames:
            frame = _step_frame_at(self._anim_frames, self._anim_frame_index)
            if self._anim_times:
                self.statusBar().showMessage(
                    f"t = {self._anim_times[self._anim_frame_index]:.3f} s"
                )
            self._anim_frame_index = (self._anim_frame_index + 1) % len(self._anim_frames)
            self._viewer.overlay_deformed(frame, scale=self._anim_base_scale)
            self._viewer.show()
            return

        self._anim_phase += 0.25  # ≈ 6.25 rad/s at 40 ms → ~1 Hz
        scale = self._anim_base_scale * math.sin(self._anim_phase)
        self._viewer.overlay_deformed(self._anim_displacements, scale=scale)
        self._viewer.show()

    def _stop_animation(self) -> None:
        """Stop the deformed-shape animation timer without re-drawing."""
        if self._anim_timer is not None:
            self._anim_timer.stop()
        if self._anim_times:
            self.statusBar().showMessage("Ready")

    def _sync_force_toggles(self, checked: bool) -> None:
        """Keep the two force-diagram toggles in lockstep.

        ``Results ▸ Force diagrams`` and ``View ▸ Display ▸ Show force
        diagrams`` are one operation with two menu spellings, so neither can
        drift out of step with the other (see :meth:`_set_toggle_checked`,
        which sets a toggle without re-entering its handler).

        Args:
            checked: The state both toggles should hold.
        """
        self._set_toggle_checked("results.forces", checked)
        self._set_toggle_checked("view.show_forces", checked)

    def _on_forces_toggled(self, checked: bool) -> None:
        """**Results ▸ Force diagrams**: flag the active case's end forces.

        Also the handler for **View ▸ Display ▸ Show force diagrams**, so the
        two spellings of the one toggle always agree.  Routed through
        :meth:`_set_view_mode`, so the diagram is one decoration among the others.

        The chosen quantity is a *label*: the selector shows SAP's local-DOF
        names and this reads the schema key underneath, so ``"M3"`` becomes
        ``"Mz"`` (see :data:`~fea_toolkit.model.sap_data.FORCE_QUANTITY_LABELS`).
        As with the deformed shape the amplification is a *display* choice — the
        archive's forces are read in model units and never modified.
        """
        self._set_view_mode("force" if checked else "centreline")

    def _apply_forces(self) -> bool:
        """Draw the member end-force flag diagram; ``False`` when there is none."""
        forces = self._active_element_forces()
        if not forces:
            self.log("No element forces in this view — nothing to draw.", "error")
            return False

        from ..model.sap_data import FORCE_QUANTITY_LABELS

        label = self._force_quantity.currentText()
        # Thread the recorded span/point loads into the overlay so a loaded
        # member's flag is subdivided into its reconstructed interior shape
        # (P19 Option A) instead of a straight I→J line.
        repository, case = self._active_results_source()
        span_loads = repository.span_loads(case) if repository is not None and case else {}
        point_loads = repository.point_loads(case) if repository is not None and case else {}
        self._viewer.overlay_forces(
            forces,
            quantity=FORCE_QUANTITY_LABELS.get(label, label),
            use_local=self._active_forces_are_local(),
            scale_factor=None,
            auto_fraction=self._force_scale.value() / 100.0,
            span_loads=span_loads,
            point_loads=point_loads,
        )
        self._viewer.show()
        self.log(f"Force diagram: {label} at {self._force_scale.value():g}% of model.")
        return True

    def _on_force_quantity_changed(self, _index: int) -> None:
        """Re-draw the flag diagram after the quantity changed.

        Only when it is already on — choosing a quantity must not *start*
        drawing, the same rule the scale box follows.
        """
        if self._view_mode == "force":
            self._clear_forces()
            self._apply_forces()

    def _active_element_forces(self) -> dict:
        """``{elem_id: {key: value}}`` for the active results view, else ``{}``."""
        repository, case = self._active_results_source()
        if repository is None or not case:
            return {}
        return repository.element_forces(case)

    def _active_forces_are_local(self) -> bool:
        """Whether the active view's archive records its end forces element-local.

        The flag diagram draws *local* component values, so it has to know
        before it reads them — see :meth:`ResultsRepository.forces_are_local`.
        """
        repository, _case = self._active_results_source()
        return repository.forces_are_local() if repository is not None else False

    def _clear_forces(self) -> None:
        """Remove the force-flag overlay, leaving the model itself drawn."""
        if self._viewer is not None:
            self._viewer.clear_forces()

    def _on_shell_forces_toggled(self, checked: bool) -> None:
        """**Results ▸ Shell results**: colour areas by the active case's resultants.

        The shell counterpart of the force-flag diagram: each area element is
        coloured by the chosen resultant on the same diverging scale.  Routed
        through :meth:`_set_view_mode`, so the shell overlay is one decoration
        among the others.  The chosen quantity is a *label* (``Nx``/``Ny``/
        ``Nxy``/``Mx``/``My``/``Mxy``) read through
        :data:`~fea_toolkit.model.sap_data.SHELL_FORCE_QUANTITY_LABELS`.
        """
        self._set_view_mode("shell" if checked else "centreline")

    def _apply_shell_forces(self) -> bool:
        """Draw the area-resultant overlay; ``False`` when there is none."""
        shell_forces = self._active_shell_forces()
        if not shell_forces:
            self.log("No shell resultants in this view — nothing to draw.", "error")
            return False

        from ..model.sap_data import SHELL_FORCE_QUANTITY_LABELS

        label = self._shell_quantity.currentText()
        self._viewer.overlay_shell_forces(
            shell_forces,
            quantity=SHELL_FORCE_QUANTITY_LABELS.get(label, label),
        )
        self._viewer.show()
        self.log(f"Shell results: {label}.")
        return True

    def _on_shell_quantity_changed(self, _index: int) -> None:
        """Re-draw the shell overlay after the resultant changed.

        Only when it is already on — choosing a resultant must not *start*
        drawing, the same rule the force quantity selector follows.
        """
        if self._view_mode == "shell":
            self._clear_shell_forces()
            self._apply_shell_forces()

    def _active_shell_forces(self) -> dict:
        """``{shell_id: {component: value}}`` for the active results view, else ``{}``."""
        repository, case = self._active_results_source()
        if repository is None or not case:
            return {}
        return repository.shell_forces(case)

    def _clear_shell_forces(self) -> None:
        """Remove the shell scalar-field overlay, leaving the model itself drawn."""
        if self._viewer is not None:
            self._viewer.clear_shell_forces()

    def _set_toggle_checked(self, key: str, checked: bool) -> None:
        """Set a results toggle without re-entering its handler.

        Args:
            key: Action key, e.g. ``"results.deformed"``.
            checked: The state to set.
        """
        action = self._actions.get(key)
        if action is None or action.isChecked() == checked:
            return
        action.blockSignals(True)
        action.setChecked(checked)
        action.blockSignals(False)

    def _apply_skeleton_visibility(self, category: str, visible: bool) -> None:
        """Apply *visible* to a skeleton category and its load glyphs in one batch.

        Args:
            category: The skeleton render category (``"nodes"``, ``"frames"``,
                ``"shells"``, ``"links"`` or ``"springs"``).
            visible: The visibility to apply to both the skeleton and its load
                glyphs.
        """
        glyph = _SKELETON_LOAD_GLYPHS.get(category)
        targets = {category: visible}
        if glyph is not None:
            targets[glyph] = visible
        self._backend.set_categories_visible(targets)
        group = _CATEGORY_GROUP.get(category)
        if group is not None:
            self._tree_model.set_group_checked(group, visible)

    def _on_show_nodes(self, checked: bool) -> None:
        """Show or hide the node-marker overlay (and the loads on those nodes)."""
        self._apply_skeleton_visibility("nodes", checked)

    def _on_show_shells(self, checked: bool) -> None:
        """Show or hide the area-element overlay (and the loads on those areas)."""
        self._apply_skeleton_visibility("shells", checked)

    def _on_show_frames(self, checked: bool) -> None:
        """Show or hide the frame-element overlay (and the loads on those frames)."""
        self._apply_skeleton_visibility("frames", checked)

    def _on_show_links(self, checked: bool) -> None:
        """Show or hide the link (connection / isolator / damper) overlay."""
        self._apply_skeleton_visibility("links", checked)

    def _on_show_springs(self, checked: bool) -> None:
        """Show or hide the soil/foundation support-spring overlay."""
        if checked and self._spring_style_dirty:
            # The style changed while the springs were hidden, so the existing
            # glyph actors are stale — rebuild them in the new style rather than
            # re-showing the old ones.
            self._spring_style_dirty = False
            self._refresh_display()
            return
        self._apply_skeleton_visibility("springs", checked)

    def _sync_display_toggles(self) -> None:
        """Force the model-skeleton categories to match the display buttons.

        The **View ▸ Display** toggles are the single source of truth for
        whether nodes, beams, shells and supports are shown.  :meth:`show_model`
        draws (or skips) them from that state, but a re-render can be followed
        by other work — the results overlays, or a re-shown category — so this
        re-applies the button state to whatever actors exist, guaranteeing the
        viewport cannot show a layer whose button is off.  All the skeleton
        categories (nodes, frames, shells, links, their load glyphs, and the
        supports) are applied in one batch, so the pass renders once rather than
        once per category.
        """
        if self._backend is None:
            return
        show_nodes = self._actions["view.show_nodes"].isChecked()
        show_frames = self._actions["view.show_frames"].isChecked()
        show_shells = self._actions["view.show_shells"].isChecked()
        show_links = self._actions["view.show_links"].isChecked()
        show_springs = self._actions["view.show_springs"].isChecked()
        show_restraints = self._actions["view.show_restraints"].isChecked()
        visible: dict[str, bool] = {
            "nodes": show_nodes,
            "frames": show_frames,
            "shells": show_shells,
            "links": show_links,
            "springs": show_springs,
            "restraints": show_restraints,
        }
        for skeleton, glyph in _SKELETON_LOAD_GLYPHS.items():
            visible[glyph] = visible[skeleton]
        self._backend.set_categories_visible(visible)
        self._sync_tree_visibility()

    def _sync_tree_visibility(self) -> None:
        """Mirror the display toggles into the tree's group checkboxes.

        The View ▸ Display toggles are the single source of truth for element
        visibility; each element-category tree group carries a checkbox that is
        a second, linked view of the same state.  Called whenever the toggles are
        (re-)asserted — after a render and after a tree rebuild — so the two stay
        in lockstep.
        """
        for key, action_key in _VISIBILITY_ACTIONS.items():
            action = self._actions.get(action_key)
            if action is not None:
                self._tree_model.set_group_checked(key, action.isChecked())

    def _on_tree_visibility_toggled(self, key: str, checked: bool) -> None:
        """A tree group's visibility checkbox was toggled — mirror it into the display."""
        action_key = _VISIBILITY_ACTIONS.get(key)
        if action_key is None:
            return
        action = self._actions.get(action_key)
        if action is None or action.isChecked() == checked:
            return
        # setChecked fires the _on_show_* handler (viewport re-render), which
        # re-syncs the tree checkbox — a no-op here, so no feedback loop.
        action.setChecked(checked)

    def _on_show_extruded(self, checked: bool) -> None:
        """**View ▸ Display ▸ Extruded shapes**: toggle extruded-solid frames.

        Routed through :meth:`_set_view_mode`, so extrusions are one decoration
        among the others (a geometry change, so it re-renders).
        """
        self._set_view_mode("extrusions" if checked else "centreline")

    def _on_show_restraints(self, checked: bool) -> None:
        """Show or hide the support symbols."""
        if checked and self._restraint_style_dirty:
            # The style changed while the supports were hidden, so the existing
            # glyph actors are stale — rebuild them in the new style rather than
            # re-showing the old ones.
            self._restraint_style_dirty = False
            self._refresh_display()
            return
        self._backend.set_category_visible("restraints", checked)
        self._tree_model.set_group_checked("restraints", checked)

    def _on_show_loads(self, checked: bool) -> None:
        """**View ▸ Display ▸ Show loads**: show or hide applied-load glyphs.

        Routed through :meth:`_set_view_mode`, so loads are one decoration among
        the others (a geometry change, so it re-renders).
        """
        self._set_view_mode("loads" if checked else "centreline")

    def _on_show_load_colours(self, _checked: bool) -> None:
        """Colour shells by their face pressure; a geometry change, so re-render."""
        self._refresh_display()

    def _on_show_load_values(self, _checked: bool) -> None:
        """Show or hide the magnitude labels on the load glyphs (never starts)."""
        if self._actions["view.show_loads"].isChecked():
            self._refresh_display()

    def _on_area_style_changed(self, _index: int) -> None:
        """Re-draw area glyphs in the chosen style (never starts drawing)."""
        from dataclasses import replace

        style = self._area_style.currentData() or "arrows"
        self._display = replace(self._display, load_area_style=style)
        if self._actions["view.show_loads"].isChecked():
            self._refresh_display()

    def _on_restraint_style_changed(self, _index: int) -> None:
        """Re-draw supports in the chosen style (never starts drawing them)."""
        from dataclasses import replace

        style = self._restraint_style.currentData() or "block"
        self._display = replace(self._display, restraint_style=style)
        if self._actions["view.show_restraints"].isChecked():
            self._refresh_display()
        else:
            # Supports are hidden: remember the change so re-showing them
            # rebuilds the glyphs in the new style.
            self._restraint_style_dirty = True

    def _on_spring_style_changed(self, _index: int) -> None:
        """Re-draw support springs in the chosen glyph style (never starts drawing)."""
        from dataclasses import replace

        style = self._spring_style.currentData() or "coil"
        self._display = replace(self._display, spring_style=style)
        if self._actions["view.show_springs"].isChecked():
            self._refresh_display()
        else:
            # Springs are hidden: remember the change so re-showing them
            # rebuilds the glyphs in the new style.
            self._spring_style_dirty = True

    def _on_load_scale_changed(self, _value: float) -> None:
        """Re-size the load glyphs when shown (same rule: the knob never starts)."""
        if self._actions["view.show_loads"].isChecked():
            self._refresh_display()

    def _on_load_source_changed(self, _index: int) -> None:
        """Re-draw the loads for the newly selected source (never starts drawing)."""
        from dataclasses import replace

        name = self._load_source.currentData() or ""
        self._display = replace(self._display, load_source=name)
        if (
            self._actions["view.show_loads"].isChecked()
            or self._actions["view.show_load_colours"].isChecked()
        ):
            self._refresh_display()
        self._mirror_load_source_in_tree(name)

    def _load_entity_name(self, entity) -> Optional[str]:
        """The load-source name of a load pattern/case/combination entity, else ``None``.

        Mirrors a Model Tree selection into the Display Settings' load source: a
        :class:`~fea_toolkit.model.sap_data.LoadPattern` names its ``name``, a
        :class:`~fea_toolkit.model.sap_data.LoadCase` its ``case_name`` and a
        :class:`~fea_toolkit.model.sap_data.LoadCombination` its ``name`` — the
        same names :func:`fea_toolkit.model.load_glyphs.list_load_sources` uses
        as its source keys.
        """
        from ..model.sap_data import LoadCase, LoadCombination, LoadPattern

        if isinstance(entity, LoadPattern):
            return str(getattr(entity, "name", "") or "")
        if isinstance(entity, LoadCase):
            return str(getattr(entity, "case_name", "") or "")
        if isinstance(entity, LoadCombination):
            return str(getattr(entity, "name", "") or "")
        return None

    def _select_load_source(self, name: str) -> None:
        """Select *name* in the load-source combo (remembered even while loads are hidden).

        The combo is only populated while loads are shown, so the choice is
        recorded on ``_display`` first and applied by :meth:`_load_source_factors`
        on the next display; the combo itself is updated when it already lists
        *name*.
        """
        if not name:
            return
        from dataclasses import replace

        self._display = replace(self._display, load_source=name)
        idx = self._load_source.findData(name)
        if idx < 0 or self._load_source.currentData() == name:
            return
        self._load_source.blockSignals(True)
        self._load_source.setCurrentIndex(idx)
        self._load_source.blockSignals(False)
        if (
            self._actions["view.show_loads"].isChecked()
            or self._actions["view.show_load_colours"].isChecked()
        ):
            self._refresh_display()

    def _mirror_load_source_in_tree(self, name: str) -> None:
        """Select the Model Tree row a load source *name* corresponds to (mirroring)."""
        if name in ("", _ALL_LOADS_DATA):
            return
        kinds = getattr(self, "_load_source_kinds", {})
        group = _LOAD_SOURCE_GROUPS.get(kinds.get(name, ""))
        if group is None:
            return
        self._select_entity_in_tree(group, name)

    def _load_source_factors(self, model: Any) -> Optional[dict[str, float]]:
        """Populate the load-source combo for *model* and return the selected factors.

        Lists every pattern, static case and linear combination of the model
        (plus any external combination set) under a leading **All loads** entry,
        selecting the persisted ``load_source`` when it still exists and
        otherwise **All loads** — the default.  Returns the selected source's
        ``{pattern: factor}`` map, or ``None`` for **All loads** (every load at
        its authored value, no narrowing) or when the model has no loads.
        """
        from ..model.load_glyphs import list_load_sources

        sources = list_load_sources(model, getattr(self, "_external_combinations", None))
        desired = self._display.load_source or ""

        self._load_source.blockSignals(True)
        self._load_source.clear()
        self._load_source.addItem(_ALL_LOADS_LABEL, _ALL_LOADS_DATA)
        self._load_source_kinds = {src.name: src.kind for src in sources}
        for src in sources:
            self._load_source.addItem(f"{src.kind.title()} · {src.name}", src.name)
        resolved = False
        if desired:
            idx = self._load_source.findData(desired)
            if idx >= 0:
                self._load_source.setCurrentIndex(idx)
                resolved = True
        if not resolved:
            # ``addItem`` auto-selected "All loads" (index 0); it is an opt-in,
            # not the startup default, so fall back to the first *source*.
            self._load_source.setCurrentIndex(1 if self._load_source.count() > 1 else 0)
        self._load_source.blockSignals(False)

        selected = self._load_source.currentData()
        factors: Optional[dict[str, float]] = None
        if selected is not None and selected != _ALL_LOADS_DATA:
            for src in sources:
                if src.name == selected:
                    factors = dict(src.patterns)
                    break
        inspector = getattr(self, "_inspector", None)
        if inspector is not None:
            inspector.set_load_factors(factors)
        return factors

    def _on_hide_selected(self) -> None:
        """**View ▸ Display ▸ Hide selected**: hide the selected elements.

        Folds the selected element ids (frames, areas, links, and any spring on
        a selected node) into the persistent hidden set, then re-renders in
        place.  A node-only selection is a no-op unless the node carries a
        support spring — a lone joint has no surface to hide, and
        ``Selection.resolve_connected`` drops its nodes automatically once their
        elements are hidden.
        """
        self._hide_scope(self._selected_element_refs())

    def _hide_scope(self, refs: set[str]) -> None:
        """Hide the type-qualified *refs* (``"Frame:1"`` / ``"Area:2"`` /
        ``"Link:L1"`` / ``"Spring:118"``)."""
        if not refs:
            self.log("Nothing selected to hide.", "warn")
            return
        self._session.hidden_elem_ids.update(refs)
        self._refresh_display()
        self.log(f"Hid {len(refs)} element(s).")
        self._warn_if_view_node_scoped()

    def _on_show_all(self) -> None:
        """**View ▸ Display ▸ Show all**: restore every hidden element."""
        if not self._session.hidden_elem_ids:
            self.log("Nothing is hidden.", "warn")
            return
        self._session.hidden_elem_ids.clear()
        self._refresh_display()
        self.log("Restored all hidden elements.")

    def _on_reset_view(self) -> None:
        """**View ▸ Reset view**: return to a clean view and forget the saved state.

        Resets the camera — restoring the four viewports to their default
        orientations — restores every hidden element and clears the saved
        per-model state, so a strange saved view cannot follow the model to its
        next open.  Display *preferences* (opacity, shrink, …) are untouched —
        those are user settings, not this model's state.
        """
        if self._quad is not None:
            self._quad.reset_orientations()
        if self._session.hidden_elem_ids:
            self._session.hidden_elem_ids.clear()
            self._refresh_display()
        if self._source_label:
            for note in clear_view_state(self._source_label):
                self.log(note, "warn")
        self._reset_view_baseline = (
            self._current_camera(),
            frozenset(self._session.hidden_elem_ids),
        )
        self.log("Reset the view to defaults.")

    def _all_element_ids(self) -> set[str]:
        """Every drawable id the displayed model can draw — ``Frame:`` /
        ``Area:`` / ``Link:`` / ``Spring:``.

        Ids are type-qualified so a frame and an area (or a link and a spring)
        sharing a SAP label stay distinct — ``Selection.exclude_element_ids`` is
        a flat list that cannot tell them apart on its own.  Inactive
        (split/meshed) parents are skipped, so an id that is never drawn cannot
        leak into the hidden set.
        """
        return self._session._drawable_element_ids(self._model)

    def _restore_hidden_elements(self, hidden: Any, model: Any) -> set[str]:
        """Restore a saved hidden set, dropping it when it names another topology.

        A hidden set captured while the model was preprocessed (split/meshed)
        references child ids (``Frame:5_af_0_1``, ``Area:100_sub_0_0``) that do
        not exist in the freshly-parsed raw model.  Re-applying it would hide
        raw members that merely share ids with the processed topology, so when
        any saved id is not drawable in *model* the whole set is treated as
        stale and dropped.
        """
        if not isinstance(hidden, list):
            return set()
        ids = {str(ref) for ref in hidden}
        if ids and not ids <= self._session._drawable_element_ids(model):
            self.log(
                f"Dropping {len(ids)} hidden element(s) saved for a different "
                "(preprocessed) topology.",
                "warn",
            )
            return set()
        return ids

    def _selected_element_refs(self) -> set[str]:
        """Type-qualified element ids for the current tree selection.

        Unlike :meth:`current_selection` — which collapses frames and areas into
        one ``element_ids`` list — this keeps the type, so a frame and an area
        that share a SAP label are hidden/isolated independently.  A selected
        link adds ``Link:<id>``; a selected node adds ``Spring:<node_id>`` when
        it carries a support spring (a spring is node-scoped).
        """
        frames, areas, nodes, links = self._selected_entities()
        refs = (
            {f"Frame:{fid}" for fid in frames}
            | {f"Area:{aid}" for aid in areas}
            | {f"Link:{lid}" for lid in links}
        )
        if self._selection_index is not None:
            spring_nodes = {s.node_id for s in self._selection_index.springs}
            refs |= {f"Spring:{nid}" for nid in nodes if nid in spring_nodes}
        return refs

    def _on_isolate_selected(self) -> None:
        """**View ▸ Display ▸ Isolate selected**: hide everything but the selection.

        The inverse of ``Hide selected``: the hidden set is *replaced* by every
        drawable element id minus the selected ones, so only the selection (and
        its shared joints) remains.  ``Show all`` restores the full model.
        """
        self._isolate_scope(self._selected_element_refs())

    def _isolate_scope(self, keep: set[str]) -> None:
        """Hide everything but the type-qualified *keep* refs."""
        if not keep:
            self.log("Nothing selected to isolate.", "warn")
            return
        self._session.hidden_elem_ids = self._all_element_ids() - keep
        self._refresh_display()
        self.log(f"Isolated {len(keep)} element(s).")
        self._warn_if_view_node_scoped()

    def _on_shell_opacity_changed(self, value: float) -> None:
        """Apply the new shell opacity to the drawn actors, in place.

        No re-render: opacity is a render property, so this stays responsive.
        A view rendered *later* takes the value from the spin box, so the setting
        survives a view switch.
        """
        if self._viewer is not None:
            self._viewer.set_shell_opacity(float(value))

    def _on_shrink_changed(self, _value: float) -> None:
        """Re-draw with the new shrink factor.

        Unlike opacity this changes the *geometry*, so it needs a re-render —
        done in place by :meth:`_refresh_display`, which keeps the camera and the
        tree selection.
        """
        self._refresh_display()

    def _refresh_display(self) -> None:
        """Re-render the active view in place after a display-only change.

        The source, the camera and the Model Tree are all kept: this is the same
        model drawn differently, so resetting any of them would lose the user's
        place.  A no-op when no view is active — the controls are usable before
        anything is open.
        """
        active = self._session.views.active
        source = self._session.views.source(active.key) if active is not None else None
        if source is None:
            return
        self.show_model(
            source,
            reset_view=False,
            rebuild_tree=False,
            selection=active.selection,
        )

    # ── Preprocessing (Model menu) ───────────────────────────────────

    def _on_combinations_edit(self) -> None:
        """**Model ▸ Combinations ▸ Edit…**: add / edit / delete the external set."""
        from .views.combination_editor import CombinationDialog

        edited = CombinationDialog.edit(self._external_combinations, self)
        if edited is None:
            return
        self._external_combinations = edited
        self._refresh_display()
        self.log(f"Load combinations updated: {len(edited)} combination(s).")

    def _on_combinations_open(self) -> None:
        """**Model ▸ Combinations ▸ Open…**: load an external set from JSON."""
        from ..io.combination_set import read_combination_set

        path, _ = QFileDialog.getOpenFileName(
            self, "Open combinations", "", "Combination JSON (*.json)"
        )
        if not path:
            return
        try:
            self._external_combinations = read_combination_set(path)
        except (OSError, ValueError, TypeError) as exc:
            self.log(f"Could not read combinations: {exc}", "error")
            return
        self._refresh_display()
        self.log(f"Loaded {len(self._external_combinations)} combination(s) from {path}.")

    def _on_combinations_save(self) -> None:
        """**Model ▸ Combinations ▸ Save…**: write the external set to JSON."""
        from ..io.combination_set import write_combination_set

        path, _ = QFileDialog.getSaveFileName(
            self, "Save combinations", "combinations.json", "Combination JSON (*.json)"
        )
        if not path:
            return
        try:
            write_combination_set(path, self._external_combinations)
        except OSError as exc:
            self.log(f"Could not save combinations: {exc}", "error")
            return
        self.log(f"Saved {len(self._external_combinations)} combination(s) to {path}.")

    def _on_name_selection(self) -> None:
        """**Model ▸ Name selection…**: save the current selection under a name.

        A named selection is a saved
        :class:`~fea_toolkit.model.named_selection.NamedSelection`; it appears in
        the tree's **Selections** group and is what a step's
        ``Selection.selections`` field references by name.  It is authored from
        either the current viewport / tree selection (a graphical pick, when one
        exists) or a ``Selection.from_string`` expression.
        """
        from qtpy.QtWidgets import QInputDialog, QMessageBox

        from ..model.named_selection import NamedSelection
        from ..model.selection import Selection

        name, ok = QInputDialog.getText(self, "Name selection", "Selection name:")
        name = name.strip()
        if not ok or not name:
            return

        pick = self.current_selection()
        if pick is not None:
            n_entities = len(pick.element_ids or []) + len(pick.node_ids or [])
            entity_word = "entity" if n_entities == 1 else "entities"
            use_pick = QMessageBox.question(
                self,
                "Name selection",
                f"Use the current viewport/tree selection ({n_entities} {entity_word}) "
                "instead of an expression?",
            )
            if use_pick == QMessageBox.StandardButton.Yes:
                element_ids = list(pick.element_ids or [])
                # A bare picked id collides across element types (a frame and an
                # area can both be labelled "1"), so qualify the ids with the
                # pick's single element type when it has one — the saved selection
                # then resolves the same members the graphical pick showed.
                types = list(pick.element_types or [])
                if types in (["Frame"], ["Area"]):
                    element_ids = [f"{types[0]}:{eid}" for eid in element_ids]
                named = NamedSelection(
                    name=name,
                    element_ids=element_ids,
                    node_ids=list(pick.node_ids or []),
                )
                self._session.named_selections[name] = named
                self.log(
                    f"Named selection {name!r}: {len(named.element_ids)} element(s), "
                    f"{len(named.node_ids)} node(s) from the viewport pick"
                )
                self._rebuild_tree()
                return

        expression, ok = QInputDialog.getText(
            self, "Selection expression", f"Expression for {name} (empty = whole model):"
        )
        if not ok:
            return
        try:
            selection = (
                Selection.from_string(expression.strip()) if expression.strip() else Selection()
            )
        except ValueError as exc:
            self.log(f"Invalid selection expression: {exc}", "error")
            return
        self._session.named_selections[name] = NamedSelection(name=name, selection=selection)
        self.log(f"Named selection {name!r}: {selection.to_string() or 'whole model'}")
        self._rebuild_tree()

    def _on_mesh_dialog(self) -> None:
        """**Model ▸ Mesh…**: compose the ``mesh`` step in a dialog, then run it.

        The Model-menu entry is a preset over the recipe: the dialog composes the
        meshing step the way the Recipe panel's Add does, and accepting appends
        the step and runs the recipe — so one click still preprocesses, while
        the step stays visible, editable and saveable in the Recipe panel instead
        of hidden in a handler.
        """
        from ..workflow import Step
        from .views.step_dialog import StepDialog

        if self._session.store is None:
            self.log("Open a SAP2000 model before preprocessing.", "warn")
            return
        edited = StepDialog.edit(Step(verb="mesh"), self, model_data=self._session.store.raw())
        if edited is None:
            return
        if edited.params.get("create_shells", True):
            label = "Splitting elements at joints and meshing areas"
        else:
            label = "Splitting elements at joints"
        self._recipe_controller.preset_step(edited, label)

    def _mesh_preset(self, config: dict, label: str) -> None:
        """Append a ``mesh`` step for *config* and run it — the non-interactive form.

        Tests and programmatic callers use this instead of the dialog; it is the
        same preset the Model menu stands for, without the prompt.

        Args:
            config: The Preprocessor configuration the preset stands for.
            label: What the Message Log should say is happening.
        """
        if self._session.store is None:
            self.log("Open a SAP2000 model before preprocessing.", "warn")
            return
        from ..workflow import Step

        self._recipe_controller.preset_step(Step(verb="mesh", params=config), label)

    # ── Analysis presets (Analysis menu) ─────────────────────────────

    def _on_modal_preset(self) -> None:
        """**Analysis ▸ Modal analysis**: compose a ``modal`` step and run it."""
        self._analysis_preset("modal", "Modal analysis")

    def _on_spectrum_preset(self) -> None:
        """**Analysis ▸ Response spectrum**: compose an RS step and run it."""
        self._analysis_preset("response_spectrum", "Response spectrum")

    def _on_seismic_inputs(self) -> None:
        """**Analysis ▸ Seismic inputs…**: manage the session's seismic-input library."""
        from .views.seismic_inputs_dialog import SeismicInputsDialog

        SeismicInputsDialog.open(self._session.seismic_inputs, self)

    def _on_pushover_preset(self) -> None:
        """**Analysis ▸ Pushover**: compose a pushover step and run it."""
        self._analysis_preset("pushover", "Pushover")

    def _on_nonlinear_dynamic_preset(self) -> None:
        """**Analysis ▸ Nonlinear time-history**: compose and run a nonlinear_dynamic step."""
        self._analysis_preset("nonlinear_dynamic", "Nonlinear dynamic")

    def _on_ida_preset(self) -> None:
        """**Analysis ▸ IDA**: compose and run an ida step."""
        self._analysis_preset("ida", "IDA")

    def _on_analysis_wizard(self) -> None:
        """**Analysis ▸ Analysis wizard…**: guide the modal→…→IDA chain in one dialog.

        Lists the analysis chain, greying each analysis until its precursors are
        satisfied (by the recipe, or by an earlier tick in this dialog), then
        composes the chosen steps — modal first — and runs the recipe once, so
        the whole chain resolves in a single pass.
        """
        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        if store is None or mesh is None:
            self.log(
                "This analysis needs a preprocessed model \u2014 use Model \u25b8 "
                "Split elements or Mesh areas first.",
                "warn",
            )
            return
        if self._recipe_controller.is_running():
            self.log("An analysis is already running.", "warn")
            return

        from ..workflow import Step, satisfied_kinds, step_to_command
        from ..workflow.verbs.modal import resolve_default_modal_case
        from .views.analysis_wizard import AnalysisWizard
        from .views.step_dialog import StepDialog

        produced = satisfied_kinds(list(self._session.recipe), initial={"geometry"})
        verbs = AnalysisWizard.get_request(produced, self)
        if not verbs:
            return

        default_modal = resolve_default_modal_case(store.raw())
        # The modal precursor is resolved lazily, after the first *dependent*
        # step is actually accepted — enabling/adding it upfront would mutate
        # the recipe even when every dependent dialog is cancelled.  When the
        # wizard itself adds the modal step, that step (named *default_modal*)
        # is the precursor; otherwise an existing recipe modal step supplies the
        # name (a CUSTOM precursor must not be silently replaced by the source
        # default) — matching _analysis_preset()/RecipeController.ensure_modal_precursor().
        from dataclasses import replace

        adds_modal = "modal" in verbs
        modal_case: str = ""
        accepted = 0
        for verb in verbs:
            if verb == "modal":
                params = {"name": default_modal} if default_modal else {}
                step = Step(verb=verb, params=params)
            else:
                if verb in ("nonlinear_dynamic", "ida"):
                    # These verbs need a ground-motion record (and the IDA ladder)
                    # before the step can run — collect them in a dialog, exactly as
                    # _analysis_preset() does, instead of adding a step that will
                    # fail validation for a missing ground_motion_file.
                    prefill = {"modal_case": default_modal} if default_modal else {}
                    step = StepDialog.edit(
                        Step(verb=verb, params=prefill),
                        self,
                        store.raw(),
                        hidden_params={"modal_case"},
                    )
                    if step is None:
                        continue  # cancelled — skip this step
                else:
                    params = {"modal_case": default_modal} if default_modal else {}
                    step = Step(verb=verb, params=params)
                # This dependent step is accepted: ensure its modal precursor now
                # and realign an unchanged default prefill — or an omitted
                # ``modal_case`` (hidden for ``nonlinear_dynamic``/``ida``) — to
                # the precursor that will actually run.
                if not modal_case:
                    modal_case = (
                        default_modal
                        if adds_modal
                        else self._recipe_controller.ensure_modal_precursor(default_modal)
                    )
                if modal_case and step.params.get("modal_case", "") in ("", default_modal):
                    step = replace(step, params={**step.params, "modal_case": modal_case})
            self._recipe_controller.add_step(step)
            accepted += 1
            self.log(f"command: {step_to_command(step)}")
        if not accepted:
            self.log("Analysis wizard: no steps were accepted.", "info")
            return
        self._recipe_controller.set_pending_label("Analysis wizard")
        self._recipe_controller.run()

    def _analysis_preset(self, verb: str, label: str) -> None:
        """Compose an analysis step in a dialog, append it, and run the recipe.

        The Analysis-menu entries are presets over the recipe, exactly as
        **Model ▸ Mesh** is: the dialog composes the step, and accepting appends
        it and runs the recipe — so an analysis is a visible, editable,
        exportable step rather than a hidden handler.

        Args:
            verb: The analysis verb — ``"modal"``, ``"response_spectrum"``,
                ``"pushover"``, ``"nonlinear_dynamic"`` or ``"ida"``.
            label: What the Message Log should say is happening.
        """
        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        if store is None or mesh is None:
            self.log(
                "This analysis needs a preprocessed model \u2014 use Model \u25b8 "
                "Split elements or Mesh areas first.",
                "warn",
            )
            return
        if self._recipe_controller.is_running():
            self.log("An analysis is already running.", "warn")
            return

        from ..workflow import Step
        from ..workflow.verbs.modal import resolve_default_modal_case
        from .views.step_dialog import StepDialog

        default_modal = resolve_default_modal_case(store.raw())
        prefill = AnalysisController.preset_prefill(verb, default_modal)
        if verb == "response_spectrum" and self._session.seismic_inputs.list_spectra():
            # The common case: the user generated/imported a spectrum, so default
            # the step to resolve it from the library rather than an explicit
            # T_spec/Sa_spec pair they would have to type by hand.
            prefill.setdefault("spectrum_source", "library")

        edited = StepDialog.edit(
            Step(verb=verb, params=prefill),
            self,
            store.raw(),
            self._session.seismic_inputs,
            hidden_params={"modal_case"}
            if verb in ("response_spectrum", "pushover", "nonlinear_dynamic", "ida")
            else None,
        )
        if edited is None:
            return
        if verb in ("response_spectrum", "pushover", "nonlinear_dynamic", "ida"):
            from dataclasses import replace

            selected = self._recipe_controller.ensure_modal_precursor(default_modal)
            # ``modal_case`` is hidden in the preset (auto-managed), so always
            # point the step at the modal precursor the preset just ensured.
            if selected:
                edited = replace(edited, params={**edited.params, "modal_case": selected})
        self._recipe_controller.preset_step(edited, label)

    def _set_model_actions_enabled(self, enabled: bool) -> None:
        """Enable the preprocessing actions — they need a parsed source model.

        Args:
            enabled: Whether a ``SAPModelData`` is loaded and can be preprocessed.
        """
        for key in ("model.mesh",):
            self._actions[key].setEnabled(enabled)

    def _set_analysis_actions_enabled(self) -> None:
        """Enable **Analysis ▸ Run** only when a preprocessed model exists.

        ``run_static_cases`` needs a ``MeshModel`` beside the parsed model, and
        Run deliberately does **not** preprocess on its own: a topology change
        the user should see reported comes from ``Model ▸ Split`` / ``Mesh
        areas`` (P27, refinement 1).  Until one has been run, the action stays
        greyed and its tooltip names the step it needs.  A run already in flight
        also keeps it disabled, so a second dialog cannot be opened over it.
        """
        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        running = self._recipe_controller.is_running()
        enabled = mesh is not None and not running
        for key in (
            "analysis.run",
            "analysis.modal",
            "analysis.spectrum",
            "analysis.pushover",
            "analysis.nonlinear_dynamic",
            "analysis.ida",
            "analysis.wizard",
        ):
            self._actions[key].setEnabled(enabled)
        # Saving the meshed model needs the same preprocessed ``MeshModel``, but
        # is safe while an analysis runs (the topology is frozen), so it is not
        # gated on ``running``.
        self._actions["file.save_model"].setEnabled(mesh is not None)
        # A project can be saved with just a model (results are optional), so it
        # is gated on a loaded model rather than on a preprocessed mesh.  The S2K
        # export is the same: it writes the parsed SAP model, which exists as
        # soon as a model is open, so it is not gated on preprocessing either.
        self._actions["file.save_project"].setEnabled(self._session.store is not None)
        self._actions["file.export_s2k"].setEnabled(self._session.store is not None)
        action = self._actions["analysis.run"]
        if mesh is None:
            action.setToolTip(
                "Static analysis \u2014 needs a preprocessed model: Model \u25b8 Split elements or Mesh areas"
            )
        else:
            action.setToolTip("Solve the model's linear static cases or combinations")

    # ── Handlers ────────────────────────────────────────────────────

    def _on_open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open model",
            "",
            "Structural model (*.s2k *.S2K *.$2k *.$2K *.e2k *.E2K *.$et *.$ET *.f2k *.F2K *.$sf *.$SF *.json *.JSON);;All files (*)",
        )
        if path and not self.open_path(path):
            QMessageBox.critical(
                self, "Open failed", f"Could not open:\n{path}\n\nSee the message log."
            )

    # ── Recent files ─────────────────────────────────────────────────

    def _remember_recent(self, path: str) -> None:
        """Add *path* to the front of the recent list and persist it.

        Called by the open paths (``open_path`` / ``open_results_path`` /
        ``open_project_path``) after a successful load, so the menu and the
        settings file stay current without a separate save step.
        """
        self._recent = remember_path(self._recent, path)
        self._rebuild_recent_menu()
        for note in save_recent_files(self._recent):
            self.log(note, "warn")

    def _rebuild_recent_menu(self) -> None:
        """Repopulate the ``File ▸ Open Recent`` submenu from ``self._recent``."""
        menu = getattr(self, "_recent_menu", None)
        if menu is None:
            return
        menu.clear()
        if not self._recent.paths:
            empty = menu.addAction("(no recent files)")
            empty.setEnabled(False)
            return
        for path in self._recent.paths:
            action = menu.addAction(path)
            action.setToolTip(path)
            action.triggered.connect(lambda _checked=False, p=path: self._open_recent_path(p))
        menu.addSeparator()
        clear = menu.addAction("Clear recent")
        clear.triggered.connect(self._clear_recent)

    def _clear_recent(self) -> None:
        """Empty the recent-files list and forget it on disk."""
        self._recent = RecentFiles(count=self._recent.count, paths=[])
        self._rebuild_recent_menu()
        for note in save_recent_files(self._recent):
            self.log(note, "warn")

    def _open_recent_path(self, path: str) -> None:
        """Re-open a recent file, dispatching on its extension as a drop would."""
        lower = path.lower()
        if lower.endswith(_RESULTS_DROP_EXTENSIONS):
            ok = self.open_results_path(path)
        elif lower.endswith(_PROJECT_DROP_EXTENSIONS):
            ok = self._confirm_project_open(path) and self.open_project_path(path)
        else:
            ok = self.open_path(path)
        if not ok:
            QMessageBox.critical(
                self, "Open failed", f"Could not open:\n{path}\n\nSee the message log."
            )

    # ── Drag-and-drop ────────────────────────────────────────────────

    @staticmethod
    def _drop_targets(mime_data: QMimeData) -> list[str]:
        """The local file paths carried by a drag's URL list."""
        if not mime_data.hasUrls():
            return []
        return [url.toLocalFile() for url in mime_data.urls() if url.isLocalFile()]

    @staticmethod
    def _is_droppable(path: str) -> bool:
        """Whether a dropped file is a results archive, model or project bundle."""
        lower = path.lower()
        return (
            lower.endswith(_RESULTS_DROP_EXTENSIONS)
            or lower.endswith(_MODEL_DROP_EXTENSIONS)
            or lower.endswith(_PROJECT_DROP_EXTENSIONS)
        )

    def _droppable_paths(self, mime_data: QMimeData) -> list[str]:
        """The local archive-or-model paths in a drag's URL list."""
        return [p for p in self._drop_targets(mime_data) if self._is_droppable(p)]

    def _open_dropped_files(self, paths: list[str]) -> int:
        """Open each dropped archive, model or project; return how many opened.

        Results archives open one view per load case via
        :meth:`open_results_path`; project bundles rebuild a saved session via
        :meth:`open_project_path` after :meth:`_confirm_project_open`; model
        files replace the displayed model via :meth:`open_path` — the same three
        paths the File menus use.
        """
        opened = 0
        for path in paths:
            lower = path.lower()
            if lower.endswith(_RESULTS_DROP_EXTENSIONS):
                ok = self.open_results_path(path)
            elif lower.endswith(_PROJECT_DROP_EXTENSIONS):
                if not self._confirm_project_open(path):
                    continue
                ok = self.open_project_path(path)
            else:
                ok = self.open_path(path)
            if ok:
                opened += 1
        return opened

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._droppable_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._droppable_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._droppable_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        if self._open_dropped_files(paths) == 0:
            QMessageBox.warning(
                self,
                "Nothing opened",
                "None of the dropped files is a readable results archive, model or project.\n\nSee the message log.",
            )

    def _on_open_results(self) -> None:
        """**File ▸ Open results…**: choose an archive and register its cases."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open results",
            "",
            "Results archive (*.npz *.h5 *.hdf5);;All files (*)",
        )
        if path and not self.open_results_path(path):
            QMessageBox.critical(
                self,
                "Open failed",
                f"Could not open results:\n{path}\n\nSee the message log.",
            )

    def open_results_path(self, path: str) -> bool:
        """Open a results archive and register one view per load case.

        Dialog-free so tests can drive it directly.  An archive carries its own
        display geometry, so this works with **no model open** — the views draw
        the geometry the archive was written from.  The ``open_results`` verb is
        the single loader, called here synchronously (the archive needs no
        model, so the worker's run guard is not involved); the
        :meth:`~fea_toolkit.gui.controllers.results_presenter.ResultsPresenter.open_results`
        fan-out then registers one view per case, keyed by the archive so two
        archives sharing a case name do not overwrite each other.

        Args:
            path: Archive path (NPZ or HDF5).

        Returns:
            ``False`` when the file is missing, unreadable or not a results
            archive; ``True`` otherwise.
        """
        from pathlib import Path

        from ..io.npz_reader import is_results_archive
        from ..workflow.steps import CASES, Step, StepContext
        from ..workflow.verbs.open_results import run_open_results

        self.log(f"Opening results {path} \u2026")
        try:
            if not is_results_archive(path):
                self.log(f"{path} is not a results archive.", "error")
                return False
            context = StepContext(None, log=self.log)  # open_results rebuilds model_data/model
            results = run_open_results(context, Step(verb="open_results", params={"path": path}))
        except Exception as exc:
            self.log(f"Failed to open results {path}: {exc}", "error")
            return False

        name = Path(path).name
        arrays = None
        opened = []
        for result in results:
            if result.kind == CASES:
                arrays = result.payload
                opened = self._results_presenter.open_results(name, arrays)
        self.log(f"Opened {len(opened)} results view(s) from {name}.")

        # IDA (IK-2005 collapse) — register a figure view when the archive
        # carries an ``ida`` block (schema v5).
        if arrays:
            try:
                from ..io.results_schema import ida_record_names

                if ida_record_names(arrays):
                    from ..plotting.viz_ida import plot_ida_summary

                    figure = plot_ida_summary(arrays)
                    if figure is not None:
                        self._session.views.add_figure(
                            "ida", "IDA collapse", figure, source=name, activate=False
                        )
                        self._rebuild_tree()
            except Exception as exc:  # pragma: no cover - defensive
                self.log(f"Could not build the IDA view: {exc}", "error")
        self._remember_recent(path)
        return True

    def _on_export_image(self) -> None:
        """**File ▸ Export screenshot…**: save the viewport to a PNG.

        Uses PyVista's ``screenshot()``, so what is written is exactly what the
        viewport shows.  The path is always prompted for, with a suggested name.
        """
        from pathlib import Path

        stem = Path(self._source_label).stem or "viewport"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export screenshot", f"{stem}.png", "PNG image (*.png)"
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        try:
            self._interactor.screenshot(path)
        except Exception as exc:  # pragma: no cover - a filesystem/GL failure
            self.log(f"Could not export the screenshot: {exc}", "error")
            return
        self.log(f"Saved screenshot to {path}.")

    def _on_export_s2k(self) -> None:
        """**File ▸ Export S2K…**: write the loaded model to a SAP2000 ``.s2k`` export.

        The parsed ``SAPModelData`` (``store.raw()``) is what is written — the
        model as loaded, not the OpenSees-oriented split/meshed topology, because
        ``.s2k`` is SAP2000's native text format and knows nothing of the
        toolkit's preprocessing.  The write itself is
        :func:`~fea_toolkit.io.s2k_writer.write_s2k`.
        """
        from pathlib import Path

        store = self._session.store
        model = store.raw() if store is not None else None
        if model is None:
            self.log("Export S2K needs a loaded model \u2014 open one first.", "warn")
            return

        stem = Path(self._source_label).stem or "model"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export S2K",
            f"{stem}.s2k",
            "SAP2000 text export (*.s2k *.$2k);;All files (*)",
        )
        if not path:
            return
        requested = path
        if not path.lower().endswith((".s2k", ".$2k")):
            path += ".s2k"
        if path != requested and Path(path).exists():
            answer = QMessageBox.question(
                self,
                "Confirm overwrite",
                f"{path} already exists.\nOverwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            from ..io.s2k_writer import write_s2k

            written = write_s2k(model, path)
        except Exception as exc:  # pragma: no cover - a filesystem failure
            self.log(f"Could not export S2K: {exc}", "error")
            return
        self.log(f"Exported S2K to {written}.")

    def _on_save_results(self) -> None:
        """**File ▸ Save results…**: write the displayed result to a chosen NPZ.

        The path is always prompted for — with a suggested name — rather than a
        fixed output, so variants differing by a small change can be kept side
        by side (P27, refinement 2).  What is saved is the archive the active
        view is reading, so the file round-trips to exactly what the view shows,
        and the run itself stays viewable without it.
        """
        from pathlib import Path

        view = self._session.views.active
        repository = self._session.views.results(view.key) if view is not None else None
        if repository is None:
            self.log("Nothing to save \u2014 show a results case first.", "warn")
            return

        case = _case_of(view) or "results"
        stem = Path(self._source_label).stem or "results"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save results", f"{stem}_{case}.npz", "Results archive (*.npz)"
        )
        if not path:
            return
        if not path.lower().endswith(".npz"):
            path += ".npz"

        try:
            saved = repository.write(path)
        except Exception as exc:  # pragma: no cover - a filesystem failure
            self.log(f"Could not save results: {exc}", "error")
            return
        self.log(f"Saved results to {saved}.")

    def _on_save_model(self) -> None:
        """**File ▸ Save model…**: write the meshed model to a chosen file.

        The preprocessed ``MeshModel`` is what is saved; a parsed model that has
        not been meshed yet has nothing to write, so the action stays greyed
        until ``Model ▸ Split elements`` / ``Mesh areas`` has produced one.  The
        format follows the chosen extension: ``.json`` writes the lossless
        codec payload (a ``MeshModel`` round-trip through
        :func:`~fea_toolkit.io.model_codec.json_to_model`), while ``.npz`` /
        ``.h5`` write the self-describing stage file (both ``sap`` and ``mesh``
        stages, so the file can be re-analysed or imported).  The write itself
        is :func:`~fea_toolkit.io.stage_writer.write_model_file`, shared with the
        ``save_model`` recipe verb, so the menu and a recipe save identically.
        """
        from pathlib import Path

        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        if mesh is None:
            self.log(
                "Save model needs a preprocessed model \u2014 use Model \u25b8 Split "
                "elements or Mesh areas first.",
                "warn",
            )
            return

        stem = Path(self._source_label).stem or "model"
        path, chosen = QFileDialog.getSaveFileName(
            self,
            "Save model",
            f"{stem}_mesh.h5",
            "Model file (*.h5 *.npz *.json);;HDF5 stage file (*.h5 *.hdf5);;"
            "NPZ stage file (*.npz);;JSON codec (*.json)",
        )
        if not path:
            return

        requested = path
        fmt, path = _model_file_format(path, chosen)
        if path != requested and Path(path).exists():
            answer = QMessageBox.question(
                self,
                "Confirm overwrite",
                f"{path} already exists.\nOverwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            from ..io.stage_writer import write_model_file

            written = write_model_file(path, sap=store.raw(), mesh=mesh, fmt=fmt)
        except Exception as exc:
            self.log(f"Could not save model: {exc}", "error")
            return
        self.log(f"Saved model to {written}.")

    # ── Project bundle (File ▸ Save/Open project) ────────────────────

    def _on_save_project(self) -> None:
        """**File ▸ Save project…**: write the full session to a single ``.zip`` archive.

        A project is a zip archive (``<name>.zip``) holding the model stage, the
        results archive, the recipe, the ordered view list, the seismic-input
        library and the figure / table payloads — everything needed to
        reconstruct the session without re-running an analysis.
        """
        from pathlib import Path

        if self._session.store is None:
            self.log("Open a model before saving a project.", "warn")
            return

        stem = Path(self._source_label).stem or "project"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project", f"{stem}.zip", "FEA project (*.zip)"
        )
        if not path:
            return
        requested = path
        target = Path(path)
        if target.suffix.lower() != ".zip":
            target = Path(f"{target}.zip")
        if str(target) != requested and target.exists():
            answer = QMessageBox.question(
                self,
                "Confirm overwrite",
                f"{target} already exists.\nOverwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        notes = self._project_controller.save(
            self._session,
            target,
            name=stem,
            source_label=self._source_label,
            camera=self._current_camera(),
            display=self._collect_display_values(),
        )
        for note in notes:
            self.log(note, "warn")
        self.log(f"Saved project to {target}.")

    def _on_open_project(self) -> None:
        # A project is a single ``<name>.zip`` file (a zip), so the native file
        # picker is the right tool — it lists and selects it without the macOS
        # directory picker's quirk of hiding folders whose names carry a file
        # extension.  ``open_project_path`` also still accepts a legacy ``.fea``
        # directory when handed a path directly.
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open project",
            "",
            "FEA project (*.zip);;All files (*)",
        )
        if not path:
            return
        if not self._confirm_project_open(path):
            return
        if not self.open_project_path(path):
            QMessageBox.critical(
                self,
                "Open failed",
                f"Could not open project:\n{path}\n\nSee the message log.",
            )

    def _confirm_project_open(self, path: str) -> bool:
        """Preview a recognised project archive's members and ask before opening.

        The member list is read from the zip's central directory — nothing is
        extracted — so the user sees what the archive holds before it is
        unpacked.  A directory or a non-project file returns ``True`` and is
        left to :meth:`open_project_path` to open or report.
        """
        from pathlib import Path

        if Path(path).is_dir() or not self._project_controller.is_project(path):
            return True
        members = "\n".join(self._project_controller.member_summary(path)) or "(no members)"
        answer = QMessageBox.question(
            self,
            "Open project",
            f"This project contains:\n\n{members}\n\nOpen it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    def open_project_path(self, path: str) -> bool:
        """Load a project (directory or ``.zip`` archive) and rebuild the session.

        Dialog-free so tests can drive it directly.  The model, results, tables
        and figures are read back from the bundle and re-registered as views — so
        nothing is re-run — and the active view, camera and hidden set are
        restored from the manifest.  The session itself is rebuilt Qt-free by
        :meth:`Session.from_bundle`; this method only re-attaches the GUI
        (recipe panel, display knobs, viewport camera).
        """
        self.log(f"Opening project {path} …")
        try:
            if not self._project_controller.is_project(path):
                self.log(f"{path} is not a project (directory or .zip archive).", "error")
                return False
            for member in self._project_controller.member_summary(path):
                self.log(f"  · {member}")
            session, bundle = self._project_controller.load(path)
        except Exception as exc:
            self.log(f"Failed to open project {path}: {exc}", "error")
            return False

        if bundle.get("sap") is None:
            self.log("Project has no model stage; nothing to display.", "error")
            return False

        self._save_view_state()
        self._session = session

        manifest = bundle["manifest"] or {}
        self._source_label = (manifest.get("project") or {}).get("source_label", "")
        self._reset_view_baseline = None
        # The presenter was constructed against the previous ``Session`` object;
        # re-point it at the loaded one so recipe results and external archives
        # register in the displayed project's session.
        self._results_presenter.set_session(session)
        # The newly opened project owns the transient histories — clear the
        # window's cached frames/times in place first (even when the project
        # carries no results repository), then restore only from this project.
        self._nld_frames.clear()
        self._nld_times.clear()
        if bundle.get("results") is not None:
            self._restore_transient_histories(bundle["results"])
        panel = self._recipe_controller.panel
        if panel is not None:
            panel.set_session(session)
            panel.set_recipe(session.recipe)
        self._apply_display_values(manifest.get("display") or {})

        active = session._preferred_open_view(manifest.get("active_view"))
        if active is None:
            views = session.views.views()
            active = views[0] if views else None
        if active is not None:
            self._show_view(active, rebuild_tree=True, reset_view=True)
            self._restore_camera((manifest.get("viewport") or {}).get("camera_position"))

        self.log(f"Opened project: {len(session.views)} view(s).")
        self._remember_recent(path)
        return True

    def _adopt_model(
        self, model: Any, *, source: str, named_selections: dict, clear_recipe: bool = False
    ) -> None:
        """Adopt *model* as the displayed document — the shared open/adopt sequence.

        Preserves the outgoing model's view, wraps *model* in a fresh store (via
        :meth:`_remember_source`), restores the document's named selections and
        saved visibility, raises the viewport page and re-renders.  ``File ▸ Open``
        passes ``clear_recipe=True`` (a fresh model starts an empty recipe); a
        recipe run's document adoption passes ``False`` (the recipe just authored
        survives).

        Args:
            model: The ``SAPModelData`` / ``MeshModel`` to display.
            source: Human-readable provenance (the file path, or ``""``).
            named_selections: The document's ``{name: NamedSelection}`` store.
            clear_recipe: Whether to empty the Recipe panel (a user-initiated
                open does; a recipe-run adoption does not).
        """
        self._save_view_state()  # preserve the outgoing model's view before switching
        self._remember_source(model, source=source)
        if clear_recipe:
            panel = self._recipe_controller.panel
            if panel is not None:
                panel.clear()
        self._session.named_selections = dict(named_selections)
        state, notes = load_view_state(source)
        for note in notes:
            # A stale state (the model was re-edited) is an ordinary outcome, so
            # it is logged at info; anything else is a warning.
            level = "info" if "is stale" in note else "warn"
            self.log(note, level)
        self._session.hidden_elem_ids = self._restore_hidden_elements(
            state.get("hidden_elem_ids"), model
        )
        # Show the model in the viewport even if a table/figure page is active.
        self._stack.setCurrentWidget(self._viewport_container)
        self.show_model(model)
        self._restore_camera(state.get("camera_position"))

    def _clear_document(self) -> None:
        """Empty the displayed document (a recipe run ended in ``close``).

        Resets the session to "no document" (via ``_remember_source(None)``,
        which also clears the source label, the reset baseline, the external
        combinations and the display toggles), then clears the viewport, the
        tree and the inspector so the window shows nothing rather than the model
        the recipe started from.
        """
        self._save_view_state()
        self._remember_source(None, source="")
        self._backend.clear()
        self._viewer = None
        self._model = None
        self._selection_index = None
        self._tree_model.set_model(None, [], {})
        self._inspector.show_object(None)
        self._set_model_actions_enabled(False)
        self._set_analysis_actions_enabled()
        self._set_view_actions_enabled()

    def open_path(self, path: str) -> bool:
        """Parse *path* and display it; return False on failure (no dialog).

        A saved document (a ``__document__`` envelope written by the ``save``
        verb) is decoded through the envelope-aware loader so its named
        selections are restored with the model.  The ``open`` verb is the single
        loader — invoked here synchronously (a model parse is fast and must not
        go through the worker) — and :meth:`_adopt_model` then adopts the
        document the verb produced.

        Dialog-free so tests can drive it directly.
        """
        from ..workflow.steps import Step, StepContext
        from ..workflow.verbs.open import run_open

        self.log(f"Opening {path} \u2026")
        try:
            context = StepContext(None, log=self.log)
            run_open(context, Step(verb="open", params={"path": path}))
        except Exception as exc:
            self.log(f"Failed to open {path}: {exc}", "error")
            return False
        self._adopt_model(
            context.model_data,
            source=path,
            named_selections=dict(context.named_selections),
            clear_recipe=True,
        )
        self._remember_recent(path)
        # Echo the model path to the terminal (in addition to the GUI log), so a
        # scripted or headless launch also reports which model opened.  This is
        # the success report, so it runs only after the session is adopted, the
        # viewport is updated and the recent-file list is updated — and it is
        # best-effort, so a broken stdout stream or an encoding error cannot
        # interrupt those steps.
        with contextlib.suppress(Exception):
            print(f"Opened model: {path}")
        return True

    def _on_zoom_fit(self) -> None:
        self._quad.apply_orientations()

    def _on_single_view_toggled(self, checked: bool) -> None:
        """**View ▸ Single view**: collapse to one viewport or restore the 2×2 grid."""
        from dataclasses import replace

        self._quad.set_single_view(checked)
        self._display = replace(self._display, single_view=checked)

    def _view_iso(self) -> None:
        self._quad.set_orientation(self._quad.active_index, "iso")

    def _view_xy(self) -> None:
        self._quad.set_orientation(self._quad.active_index, "xy")

    def _view_xz(self) -> None:
        self._quad.set_orientation(self._quad.active_index, "xz")

    def _view_yz(self) -> None:
        self._quad.set_orientation(self._quad.active_index, "yz")

    def _cycle_orientation(self) -> None:
        self._quad.cycle_orientation(self._quad.active_index)

    def _on_docs(self) -> None:
        """**Help ▸ Documentation**: open the documentation site."""
        QDesktopServices.openUrl(QUrl(DOCS_URL))

    def _open_docs(self, page: str) -> None:
        """Open one documentation page on the MkDocs site.

        Args:
            page: A key in ``_DOC_PAGES`` naming the page to open.
        """
        QDesktopServices.openUrl(QUrl(DOCS_URL + _DOC_PAGES[page]))

    def _on_copy_context(self) -> None:
        """**Help ▸ Copy model context…**: snapshot the session to the clipboard.

        Assembles a paste-able plain-text summary — model provenance, unit
        system, entity counts, the current selection, the recipe and the open
        views — so a user can paste it into an LLM conversation or a bug report.
        """
        from ..io.model_store import model_header
        from .controllers.context_snapshot import build_context_snapshot

        model = self._model
        source = self._source_label
        units = ""
        counts: dict = {}
        if model is not None:
            header = model_header(model)
            units = header.units_label()
            counts = {
                "nodes": header.n_nodes,
                "frames": header.n_frames,
                "active frames": header.n_frames_active,
                "areas": header.n_shells,
                "materials": header.n_materials,
                "sections": header.n_sections,
            }

        selection = ""
        sel = self.current_selection()
        if sel is not None:
            selection = sel.to_string()

        recipe_json = ""
        recipe = self._session.recipe
        if len(recipe):
            recipe_json = recipe.to_json()

        views = [(view.name, view.kind) for view in self._session.views.views()]

        snapshot = build_context_snapshot(
            source=source,
            units=units,
            counts=counts,
            selection=selection,
            recipe_json=recipe_json,
            views=views,
        )
        QGuiApplication.clipboard().setText(snapshot)
        self.log(f"Copied model context ({len(snapshot)} characters) to the clipboard.")

    def _on_about(self) -> None:
        from .. import __version__ as version

        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {version}<br><br>"
            f"{APP_MISSION}<br><br>"
            f'Documented at <a href="{DOCS_URL}">{DOCS_URL.rstrip("/")}</a>.',
        )

    # ── Analysis (Analysis menu) ────────────────────────────────────

    def _on_analysis_run(self) -> None:
        """**Analysis ▸ Run…**: pick cases, then run the static recipe.

        The listing is built Qt-free (``analysis.case_listing``) and handed to
        the dialog, which adds the per-case load multipliers; what comes back is
        a ``[run_static, combine, load_verification]`` recipe — one spelling of
        "solve static cases and show the load/reaction summary", exactly what the
        Recipe menu authors step by step.  Nothing is written to disk — the
        in-memory archive is registered as one view per case, so a result can be
        looked at without an NPZ.  ``File ▸ Save results`` persists one when
        wanted.
        """
        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        if store is None or mesh is None:
            self.log(
                "Run needs a preprocessed model \u2014 use Model \u25b8 Split elements "
                "or Mesh areas first.",
                "warn",
            )
            return
        if self._recipe_controller.is_running():
            self.log("An analysis is already running.", "warn")
            return

        from ..analysis.case_listing import (
            list_combinations,
            list_patterns,
            list_static_cases,
        )
        from .views.analysis_dialog import AnalysisDialog

        md = store.raw()
        request = AnalysisDialog.get_request(
            list_static_cases(md, mesh),
            list_combinations(md),
            list_patterns(md),
            self,
            mesh_model=mesh,
            md=md,
        )
        if request is None:  # cancelled
            return

        self.run_static_analysis(
            request.cases, request.combinations, config=request.config, backend=request.backend
        )

    def run_static_analysis(
        self,
        cases: dict,
        combinations: Optional[list] = None,
        config: Optional[dict] = None,
        backend: str = "auto",
    ) -> bool:
        """Solve *cases* (and reduce *combinations*) via the verbs — dialog-free.

        The entry point the dialog defers to, and that tests drive directly,
        exactly as :meth:`open_results_path` is for ``File ▸ Open results``.  It
        appends ``run_static``, ``combine`` (when combinations are named) and
        ``load_verification`` steps and runs the recipe, so the static solve and
        its reaction summary have one spelling — the verbs — rather than a
        private ``run_case_set`` path beside the recipe.

        Args:
            cases: ``{case: {pattern: factor}}`` to solve.
            combinations: Combination names to reduce — resolved against the
                model's definitions by the ``combine`` verb.
            config: Optional ``AnalysisBuilder`` config overrides, applied to
                both the solve and the summary's standalone re-solve fallback.
            backend: Solver engine for the ``run_static`` step — ``"auto"`` /
                ``"opensees"`` / ``"pynite"`` (default ``"auto"``).

        Returns:
            ``True`` when the run started; ``False`` when it cannot yet (no
            preprocessed model) or one is already running.
        """
        store = self._session.store
        mesh = store.preprocessed() if store is not None else None
        if store is None or mesh is None:
            self.log(
                "Run needs a preprocessed model \u2014 use Model \u25b8 Split elements "
                "or Mesh areas first.",
                "warn",
            )
            return False
        if self._recipe_controller.is_running():
            self.log("An analysis is already running.", "warn")
            return False

        steps = AnalysisController.static_steps(cases, combinations, config, backend)
        self._recipe_controller.run_steps(steps, "Static analysis")
        return True

    def _on_analysis_stop(self) -> None:
        """**Analysis ▸ Stop**: ask the worker to stop at its next step boundary.

        Cancellation is cooperative, exactly as the threading model requires: a
        recipe run ends between steps, and a static solve ends between cases
        rather than mid-solve.
        """
        worker = self._recipe_controller.worker
        if worker is None or not worker.isRunning():
            return
        worker.cancel()
        self._actions["analysis.stop"].setEnabled(False)
        self.log("Stop requested \u2014 the run ends at the next case boundary.", "warn")

    # ── Teardown ────────────────────────────────────────────────────

    def closeEvent(self, event):
        """Stop the cursor timer, detach the mouse filter and release the render window."""
        with contextlib.suppress(Exception):
            self._save_display_settings()
            self._save_view_state()
            self._save_window_state()
        if self._cursor_timer is not None:
            self._cursor_timer.stop()
        if self._mouse_filter is not None:
            self._interactor.removeEventFilter(self._mouse_filter)
            self._mouse_filter = None
        for _interactor, _interaction, mouse_filter in getattr(self, "_secondary_interactions", []):
            _interactor.removeEventFilter(mouse_filter)
        if self._recipe_controller.is_running():
            # Preprocessing is atomic, so this only gives it a grace period
            # rather than interrupting it mid-call.
            worker = self._recipe_controller.worker
            worker.cancel()
            worker.wait(3000)
        if self._quad is not None:
            for interactor in self._quad.interactors:
                with contextlib.suppress(Exception):
                    interactor.close()
        super().closeEvent(event)

    def _collect_display_values(self) -> dict:
        """The display knobs, shared by the settings save and the project save."""
        return {
            "shell_opacity": float(self._shell_opacity.value()),
            "shrink": float(self._shrink.value()),
            "deformed_scale": float(self._deformed_scale.value()),
            "force_scale": float(self._force_scale.value()),
            "load_scale": float(self._load_scale.value()),
            "force_quantity": self._force_quantity.currentText(),
            "shell_quantity": self._shell_quantity.currentText(),
            "restraint_style": self._restraint_style.currentData(),
            "spring_style": self._spring_style.currentData(),
            "show_extruded": self._display.show_extruded,
            "extruded_detail": self._display.extruded_detail,
            "show_nodes": self._actions["view.show_nodes"].isChecked(),
            "show_frames": self._actions["view.show_frames"].isChecked(),
            "show_shells": self._actions["view.show_shells"].isChecked(),
            "show_links": self._actions["view.show_links"].isChecked(),
            "show_springs": self._actions["view.show_springs"].isChecked(),
            "show_restraints": self._actions["view.show_restraints"].isChecked(),
            "show_loads": self._actions["view.show_loads"].isChecked(),
            "load_source": self._display.load_source,
            "load_area_style": self._display.load_area_style,
            "show_load_colours": self._actions["view.show_load_colours"].isChecked(),
            "show_load_values": self._actions["view.show_load_values"].isChecked(),
        }

    def _apply_display_values(self, display: dict) -> None:
        """Restore a saved ``display`` section onto the widgets and render state.

        The numeric knobs and the force-quantity selector are set on their
        widgets (with signals blocked, so no per-knob re-render fires), and the
        frozen :class:`~fea_toolkit.gui.controllers.settings.DisplaySettings`
        fields that carry the restraint style, extruded-frame toggle and detail
        are replaced.  The decoration is then applied through
        :meth:`_set_view_mode` (so any active overlay is cleared and the toolbar
        follows) and the scene is refreshed once, so the project reopens with
        the look it was saved with.

        Values are resolved through :func:`~fea_toolkit.gui.controllers.settings
        .resolve_display`, so an out-of-range or unknown key in a stale manifest
        falls back to the default rather than corrupting a widget.
        """
        if not display:
            return
        from dataclasses import replace

        from .controllers.settings import resolve_display

        resolved, notes = resolve_display(display)
        for note in notes:
            self.log(note, "warn")

        for widget, name in (
            (self._shell_opacity, "shell_opacity"),
            (self._shrink, "shrink"),
            (self._deformed_scale, "deformed_scale"),
            (self._force_scale, "force_scale"),
            (self._load_scale, "load_scale"),
        ):
            widget.blockSignals(True)
            widget.setValue(float(getattr(resolved, name)))
            widget.blockSignals(False)

        self._force_quantity.setCurrentText(resolved.force_quantity)
        self._shell_quantity.setCurrentText(resolved.shell_quantity)
        idx = self._area_style.findData(resolved.load_area_style)
        if idx >= 0:
            self._area_style.setCurrentIndex(idx)
        idx = self._restraint_style.findData(resolved.restraint_style)
        if idx >= 0:
            self._restraint_style.setCurrentIndex(idx)
        idx = self._spring_style.findData(resolved.spring_style)
        if idx >= 0:
            self._spring_style.setCurrentIndex(idx)

        self._display = replace(
            self._display,
            restraint_style=resolved.restraint_style,
            spring_style=resolved.spring_style,
            show_extruded=resolved.show_extruded,
            extruded_detail=resolved.extruded_detail,
            load_source=resolved.load_source,
            load_area_style=resolved.load_area_style,
        )
        self._set_toggle_checked("view.show_nodes", resolved.show_nodes)
        self._set_toggle_checked("view.show_frames", resolved.show_frames)
        self._set_toggle_checked("view.show_shells", resolved.show_shells)
        self._set_toggle_checked("view.show_links", resolved.show_links)
        self._set_toggle_checked("view.show_springs", resolved.show_springs)
        self._set_toggle_checked("view.show_restraints", resolved.show_restraints)
        self._set_toggle_checked("view.show_load_colours", resolved.show_load_colours)
        self._set_toggle_checked("view.show_load_values", resolved.show_load_values)
        # The decoration is applied through the view-mode transition handler so
        # any active overlay is cleared and the toolbar follows; extrusions win
        # over loads, since the decorations are mutually exclusive.
        if resolved.show_extruded:
            decoration = "extrusions"
        elif resolved.show_loads:
            decoration = "loads"
        else:
            decoration = "centreline"
        self._set_view_mode(decoration)
        self._refresh_display()

    def _save_display_settings(self) -> None:
        """Write the display knobs to the settings file, best effort.

        ``single_view`` is a user layout preference, not a per-model display
        value, so it is written to the settings file here rather than through
        :meth:`_collect_display_values` (which also feeds ``File ▸ Save
        project``).

        A failure to save is reported in the log rather than raised, so closing
        the window never blocks on a read-only config directory.
        """
        values = self._collect_display_values()
        values["single_view"] = self._display.single_view
        values["toolbar_style"] = self._display.toolbar_style
        values["language"] = self._display.language
        for note in save_display_settings(default_config_path(), values):
            self.log(note, "warn")

    def _current_camera(self) -> Optional[list]:
        """The current camera position, best effort (``None`` when unavailable)."""
        camera = None
        with contextlib.suppress(Exception):
            raw = self._interactor.camera_position
            if raw:
                camera = [list(map(float, row)) for row in raw]
        return camera

    def _save_view_state(self) -> None:
        """Write the camera and hidden set for the open model, best effort.

        Skipped when no model is open (``_source_label`` is empty), and when the
        displayed model is not the one ``_source_label`` names — after
        ``File ▸ Open results`` the archive draws its own geometry, so its camera
        and visibility must not overwrite the model's saved state.  Also skipped
        while the view is unchanged since a ``View ▸ Reset view``, so the reset
        does not recreate the state it just cleared.  A failure is logged rather
        than raised, exactly like :meth:`_save_display_settings`.
        """
        if not self._source_label:
            return
        if self._session.store is not None:
            displayed = self._model
            if (
                displayed is not self._session.store.raw()
                and displayed is not self._session.store.preprocessed()
            ):
                return
        camera = self._current_camera()
        if self._reset_view_baseline is not None:
            baseline_camera, baseline_hidden = self._reset_view_baseline
            if (
                camera == baseline_camera
                and frozenset(self._session.hidden_elem_ids) == baseline_hidden
            ):
                return
        state: dict = {}
        # A hidden set only applies to the raw model a later open restores.  If
        # the user hid elements while viewing the preprocessed (split/meshed)
        # topology, those ids reference child elements absent from the raw file,
        # and restoring them would re-hide raw members that merely share ids
        # with the processed topology — so keep only the camera in that case.
        if self._session.store is None or self._model is not self._session.store.preprocessed():
            state["hidden_elem_ids"] = sorted(self._session.hidden_elem_ids)
        if camera:
            state["camera_position"] = camera
        for note in save_view_state(self._source_label, state):
            self.log(note, "warn")

    def _restore_camera(self, camera: Any) -> None:
        """Restore a saved camera position, best effort (bad data is ignored)."""
        if not camera:
            return
        with contextlib.suppress(Exception):
            self._interactor.camera_position = camera
