---
title: "Desktop GUI Roadmap"
description: "Framework decision and architecture for a Qt/PySide6 desktop application wrapping the import → view → query → analyse → results workflow."
status: "partial"
tags: [gui, qt, pyside6, pyvistaqt, architecture, planning, roadmap]
category: [planning]
related: [viewer.md, workflow.md, results_schema.md, rhino_export.md, report_generation.md]
---
# Desktop GUI Roadmap

## Status: ⚠️ Partial — the application chrome and the workflow-modelling path are built.  For the current per-milestone / per-item status, see the [Done Log](history/_done_log.md) and the [Pending Work Log](_pending_work.md): the workflow items **P29–P36** are complete, and **P22** (the GUI roadmap) remains open.

> **User-facing guide:** [`docs/gui.md`](gui.md) — what the application does
> today, how to select, the camera and display controls, and the settings file.
> This file is the *design* record: architecture, design rules, risks and the
> milestone plan.

This document records the **framework decision** and the **proposed
architecture** for a native desktop GUI that wraps the workflow already
implemented in the package.  Ten of its milestones have landed and an eleventh
(**workflow authoring**, P29–P36) is complete; the completed workflow items live
in the [Done Log](history/_done_log.md) and the [Pending Work
Log](_pending_work.md), the one open GUI item (**P22**) is tracked in the
[Pending Work Log](_pending_work.md), and the workflow layer itself is specified
in [`workflow_authoring.md`](workflow_authoring.md).

> **Where this sketch has diverged from the code.** The §6 tree below is the
> original proposal; two entries no longer match.  `actions/` was never built
> and is superseded by the workflow layer (see the note under §6, and P29).
> `panels/` was likewise not used: the widgets live in `gui/views/` (dialogs and
> the inspector alongside `recipe_panel.py`) with the Qt item models in
> `gui/models/` and the (mostly Qt-free) state in `gui/controllers/`.

---

## 1. Goal

A native, document-centric desktop application — the classic CAE arrangement
that ParaView, Ansys Mechanical, ABAQUS/CAE and FreeCAD all converged on, and
the same layout as SAP2000 / ETABS / Salome-Meca — built around a central 3-D
visualisation screen.

### 1.1 Target layout

```
┌──────────────────────────────────────────────────────────────────────────┐
│ File   Edit   View   Model   Analysis   Results   Help                   │ ← menu bar
├──────────────────────────────────────────────────────────────────────────┤
│ [Open] [Save] │ [Run ▶] [Stop ■] │ [Mesh…]                            │ ← toolbar
├────────────────────────────┬───────────────────────────────┬─────────────┤
│ ╭ Model Tree ╮ ╭ Property ╮│                               │ View        │
│ │ ▸ Geometry │ │ Tree     ││                               │  [Iso]      │
│ │ ▾ Mesh     │ │  Sections││                               │  [X][Y][Z]  │
│ │   ▸ Nodes  │ │ Materials││        3-D Viewport             │ Display     │
│ │   ▸ Elems  │ │  Loads   ││  (pyvistaqt QtInteractor)     │  ☑ Nodes    │
│ │ ▸ Loads    │ │  Cases   ││                               │  ☑ Labels   │
│ │ ▸ Results  │ │          ││                               │  ☑ Loads    │
│ ╰────────────╯ ╰──────────╯│                               │  ☐ Forces   │
│ ╭ Property Inspector ─────╮│                               │             │
│ │ Frame 4521  (SEC-BEAM)  ││                               │  [view cube]│
│ │   E  =  210 GPa         ││                               │             │
│ │   ν  =  0.30            ││                               │             │
│ │   A  =  8.4e-3 m²       ││                               │             │
│ ╰─────────────────────────╯│                               │             │
├────────────────────────────┴───────────────────────────────┴─────────────┤
│ [info]  Parsed model.s2k — 4 812 nodes, 7 233 frames  (0.8 s)            │ ← message
│ [warn]  12 joints share duplicate coordinates                            │   log
│ [error] Combination "EQ-X" references missing case "SX"                  │
├──────────────────────────────────────────────────────────────────────────┤
│ Ready │ x 12.40  y −3.10  z 0.00 │ Elem 4521 │ ██████░░░░ 47 %           │ ← status bar
└──────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Dock layout

Everything maps onto `QMainWindow` primitives:

| Region | Qt primitive | Purpose |
|---|---|---|
| **Menubar** | `QMainWindow.menuBar()` | File / Edit / View / Model / Analysis / Results / Help |
| **Toolbar** | `QToolBar` (top) | Open, save, run/stop, mesh |
| **View toolbar** | `QToolBar` (top) | Single/Quad, Zoom to fit, Cycle orientation, the Visibility drop-down, the decoration radio buttons, Config |
| **Model Tree + Property Tree** | `QDockWidget` (`LeftDockWidgetArea`), top half — tabbed | Entity hierarchy (lazy) + a Quantities/Takeoff tab (P23) |
| **Property Inspector** | `QDockWidget` (`LeftDockWidgetArea`), bottom half — `splitDockWidget` | Editable properties of the current selection |
| **3-D viewport** | `setCentralWidget(QWidget container)` | The `QtInteractor`, plus room for a future quad view |
| **Message Log** | `QDockWidget` (`BottomDockWidgetArea`) | Read-only, severity-coloured log (info / warn / error) |
| **Status Bar** | `QMainWindow.statusBar()` | Cursor coordinates, element ID, units, solve progress — sits *below* the bottom dock |

The left dock is split **vertically**: Model Tree and Property Tree share the
top half as tabs, the Property Inspector takes the bottom half — leaving the
right side free for a future colour-bar legend, result probes, or a second
viewport.  PyVista's in-render helpers (`add_axes()`,
`add_camera_orientation_widget()`) supply the axes triad and the view cube
inside the viewport itself.

> **The Property Tree changed.**  The §1.1 sketch's "Sections / Materials /
> Loads / Cases" listing is already the Model Tree's job
> (`models/model_index.py`).  The second tab is repurposed as a
> **Quantities / Takeoff** panel — see [P23](_pending_work.md).

The workflow it must support is the one the toolkit already encodes:

1. Import models from `*.s2k` / `*.e2k` (later PyRite, OpenSees).
2. Display geometry **and loading**.
3. Query objects for their properties / materials.
4. Initiate analyses.
5. View results.

### 1.3 Toolbar icons — authoring and packaging

✅ **Landed (2026-12).**  Toolbar actions are icon-only by default (``QIcon``
from packaged SVG), with **View ▸ Toolbar text** switching to language-specific
text labels (``display.toolbar_style``).  The icons live in
``src/fea_toolkit/gui/icons/`` (one 24 × 24 px Inkscape SVG per action, mapped
in ``fea_toolkit.gui.icons.FILES``), ship via
``[tool.setuptools.package-data] "fea_toolkit.gui.icons" = ["*.svg"]``, and are
resolved at runtime with ``importlib.resources.files("fea_toolkit.gui.icons")``.

The original authoring guidance still holds:

* **Author in Inkscape as vector SVG**, one file per icon, on a **24 × 24 px**
  viewBox with ~2 px padding and 1.5–2 px strokes aligned to the pixel grid.
  Qt (via PySide6) loads ``.svg`` directly, so a single file scales to any DPI —
  no raster exports required.
* The Nuitka build must include the same files
  (``--include-package-data=fea_toolkit.gui``).

Every toolbar button is icon-ified: the Run / Stop actions are covered by
``static.svg`` / ``stop.svg`` (authored as "Icon 27/28").

---

## 2. Recommendation (TL;DR)

**Build the GUI on Qt for Python, using PySide6 as the binding (accessed
through `qtpy`) and `pyvistaqt` to embed the existing PyVista renderer into
the Qt window.  Ship it as a new optional `[gui]` extra — not a core
dependency.**

This is the only realistic way to obtain the exact chrome listed above while
reusing the 3-D rendering the package already provides.

The two layers are **complementary, not alternatives**: **PySide6 is the
application shell** (windows, menus, toolbars, docks, dialogs, widgets);
**`pyvistaqt` is a bridge** that provides no UI of its own and simply places a
PyVista/VTK canvas into a Qt window as an ordinary `QWidget`
(`QtInteractor`).  The existing `ModelViewer` geometry and rendering logic is
kept — it is pointed at the embedded `QtInteractor` instead of calling
`plotter.show()` on a standalone window.

---

## 3. Framework comparison

The outline describes a native engineering desktop app.  Qt maps onto every
requested element directly; the alternatives do not.

| Framework | Verdict |
|---|---|
| **Qt (PySide6 / PyQt6)** | ✅ **Recommended.** Native docking (`QDockWidget`), tree/property widgets (`QTreeView` + `QAbstractItemModel`), `QMenuBar` / `QToolBar` / `QStatusBar`, and **PyVista's official Qt integration** (`pyvistaqt`). |
| **Tkinter** | ❌ No first-class VTK embedding (only a weak `vtkTkRenderWindowInteractor`); poor docking and tree/property UI. |
| **wxPython** | ⚠️ Capable (wx + VTK), but no official PyVista backend, less modern, uncommon in FEA tooling — more work for no benefit. |
| **PyVista in-window widgets** (current `plot_interactive_viewer`) | ⚠️ Excellent for a single viewport, but `add_radio_button_widget` etc. render *inside* the VTK window. They cannot produce a menubar, dockable panels or a real status bar — this is a widget overlay, not a desktop app. |
| **Web (trame / Panel / `export_html`)** | ⚠️ Viable if browser delivery is ever wanted — PyVista ships a `trame` backend and the toolkit already has `export_html()`. But no native menubar/toolbar/docking, and packaging differs entirely. |
| **Dear PyGui** | ❌ Fast immediate-mode UI with a small widget set, but no docking/tree/property widgets worth the name and no native PyVista viewport (it needs an external OpenGL bridge). Integration effort is high, and `ModelViewer` logic would not carry over. |

### 3.1 Why Qt

- **It is the de-facto standard** for structural-engineering desktop tools,
  and every requested UI element has a first-class Qt widget.
- **`pyvistaqt` is the official PyVista Qt helper** (MIT, maintained by the
  PyVista team, current release 0.13.1).  It provides `QtInteractor`,
  `MainWindow`, `BackgroundPlotter` and `MultiPlotter`, and abstracts the
  binding through **`qtpy`** — so the code does not care whether the user has
  PySide6 or PyQt6 installed.
- **It reuses the entire existing plotting investment** — the
  `RenderBackend` ABC (`plotting/renderers/base.py`) was written precisely so
  the render *target* can be swapped.  A Qt application becomes a new
  `QtRenderBackend` rather than a rewrite.

### 3.2 How the two layers fit together

```
PySide6  (QMainWindow, menus, toolbars, docks, dialogs)
   └── central widget: QWidget container
          └── QtInteractor            (from pyvistaqt)
                 └── renders via PyVista / VTK
```

`QtInteractor` is a normal widget: drop it into a layout beside the trees and
inspector like any other.  Ansys' TBROM GUI uses exactly this stack (PySide6
shell + PyVista/PyVistaQt viewport), so the combination is well-trodden.

### 3.3 Version compatibility (verify at scaffold time)

The binding and `pyvistaqt` versions must be pinned **as a verified pair**, not
assumed compatible.  A historical incompatibility — `pyvistaqt` against
**PySide 6.7**, where `QtPrintSupport` was missing `QDragEnterEvent` — is the
precedent: the resolution was to pin the binding to an older release until
`pyvistaqt` caught up.  **Verified against PyPI on 2026-09-23**: the current
releases are `pyvistaqt 0.13.1` (`requires-python >=3.10`; depends on `pyvista`
+ `qtpy`, with the Qt binding installed separately) and `PySide6` (latest at that date `6.11.2`)
(`requires-python <3.14, >=3.9`).  The pin is therefore
**`PySide6>=6.10` + `pyvistaqt>=0.13.1` + `qtpy`** — the `qtpy` abstraction
keeps a PyQt6 switch possible.  Because the 6.7 regression was a *pairing*
incompatibility, the pair is smoke-tested in-process (the project rule is to
verify third-party APIs, never to guess a version pairing).  **Milestone 1
validated the pair** (2026-09-23): `PySide6 6.11.2` x `pyvistaqt 0.13.1` x
`qtpy 2.4.3` on Python 3.12 -- a `MainWindow` embeds a `QtInteractor` and
renders a sample model head-less (`QT_QPA_PLATFORM=offscreen`).

### 3.4 Performance characteristics of the chosen stack

Two properties of the embedded renderer shape the `QtRenderBackend` design:

1. **Bulk `add_mesh` is slower on `QtInteractor` than on a standalone
   `Plotter`.**  Adding many separate meshes one at a time is the bottleneck
   (one report measured thousands of meshes at ~30 s on `QtInteractor` versus
   ~1 s on `Plotter`).  The mitigation is to batch geometry into a
   **`MultiBlock`** composite and pass **`render=False`** during the bulk
   adds, then trigger a single `render()` at the end.  A typical FEA model is
   a few large meshes rather than thousands of small ones, but the toolkit's
   split mesh can be heavily fragmented, so batching is a design requirement,
   not an optimisation.
2. **Realtime streaming has limits.**  Continuously-updated point clouds
   beyond roughly one million points degrade, and volume/glyph refreshes
   require full regeneration.  Static post-processing (load once, rotate,
   slice, probe) is unaffected; **frame-by-frame transient animation** (mode
   shapes, pushover playback) must manage updates deliberately.

---

## 4. Fit with the existing codebase

Every workflow item already has a package entry point; the GUI is largely a
**thin orchestration and state layer** over them.

| Workflow step | Existing API |
|---|---|
| Import `*.s2k` | `SAP2000Parser(path).parse().get_model_data()` |
| Display geometry | `ModelViewer` / `plot_mesh` (backend-agnostic `RenderBackend`) |
| Display loading | `RenderBackend.render_loads()` fed by `fea_toolkit.model.load_glyphs.extract_load_glyphs()` — see §4.1 |
| Query objects | `plot_interactive_viewer` already does click → element ID / SAP label / section / material; plus `Selection`, `model.review`, and the `Section` / `Material` dataclasses |
| Initiate analyses | `AnalysisBuilder.run_static_analysis()` / `run_modal_analysis()` / `run_response_spectrum_analysis()` / `run_pushover_analysis()` |
| View results | `plot_deformed_displacement_3d`, `plot_force_diagram`, `plot_pushover_curve`, `write_results_npz` |

### 4.1 The one net-new capability: load rendering

`render_loads()` has since landed on `RenderBackend` (PyVista + Qt), fed by
:func:`fea_toolkit.model.load_glyphs.extract_load_glyphs`, so "display
loading" is no longer a gap; a follow-up toggle annotates each glyph with its
magnitude and unit (`show_load_values` on `ModelViewer.show_model`, the GUI's
**View ▸ Display ▸ Show load values**).  The original plan called for two
additions, both now in place:

1. A model-layer extractor resolving applied loads into glyphs — arrows for
   joint/point loads, flags for line loads on frames, arrows/extrusions for
   area loads.
2. A `render_loads(...)` method on `RenderBackend` plus its PyVista/Qt
   implementations.

---

## 5. Licensing & packaging notes

- **PySide6 is LGPL-3.0 / GPL-2.0 / commercial**; **PyQt6 is GPL-3.0 /
  commercial**.  This project is **GPL-3.0-or-later**, so *both are
  compatible*.  **PySide6 is the recommended default**: it is the official
  Qt Company binding (no Riverbank/sip licensing politics) and its LGPL
  terms make the "is my app a derivative work?" question moot.  Writing
  against `qtpy` keeps the choice reversible.
- **`pyvistaqt` ≥ 0.12 requires Python ≥ 3.10.**  The package floor is 3.9
  (the Rhino 8 embedded-interpreter syntax floor), but the GUI is a *desktop
  app*, not something that runs inside Rhino — and PyVista itself cannot be
  installed in Rhino's embedded interpreter (see `tests/conftest.py`).  The
  clean separation is therefore a **new `[gui]` extra that requires Python
  3.10+**, leaving the core untouched at 3.9.  The CI matrix (3.10 / 3.12)
  already satisfies it.
- **OpenSeesPy redistribution caveat already stands** (see §5.8 of the
  project guardrails) and becomes more visible once a packaged GUI exists: a
  shipped application that imports OpenSeesPy requires OSU's commercial
  licence for commercial use.  A status-bar / About disclaimer is
  appropriate.
- **Future option — a self-contained bundle that does *not* import
  OpenSeesPy.**  The caveat above governs *shipping* software that imports
  OpenSeesPy; it does not govern an application that ships none of it and instead
  drives a **separately-installed OpenSees interpreter as an external
  program**.  Such a bundle (py2app / PyInstaller) would also be the only way
  to fix the macOS application name (`docs/dev_notes.md` → *macOS
  application-menu label*).  The groundwork exists — `opensees/builder.py`
  writes Tcl (`export_model_to_tcl`, `pushover_tcl`,
  `tcl_materials_and_sections`) — and the remaining work is well defined:
  analysis-case Tcl for static / modal / spectrum / pushover, a subprocess
  runner with stdout streaming and cancellation, a recorder-output → NPZ
  importer so the existing viewers and reports work unchanged, a capability
  matrix for anything the Tcl deck cannot express, and packaging compliance
  for what *is* bundled (Qt's LGPL-3.0 notices and relink obligation, plus
  signing / notarisation).  Not scheduled — recorded as the future option in
  **P22** of `docs/_pending_work.md`, with the licence position in
  `docs/licence.md`.

---

## 6. Architecture, as built

The subpackage is optional and lazily imported, so the core never depends on Qt.
This is the layout **as built**.  The original sketch named a `panels/`
directory, an `actions/` one, and a `viewport/` one; the panels exist but as
`views/` + `models/`, and the other two were resolved differently — the note
after the tree says how.

```
src/fea_toolkit/gui/                 # optional [gui] extra; imported lazily
├── __init__.py                      # lazy re-exports; guards the Qt import
├── __main__.py                      # `python -m fea_toolkit.gui`
├── app.py                           # QApplication bootstrap + run_gui() entry
├── main_window.py                   # QMainWindow: menubar, toolbars, docks, status
│                                    #   bar — and the wiring between them
├── session.py                       # Session — the document state, Qt-free
├── project.py                       # project .zip save/load (manifest, figures, tables)
├── doc_links.py                     # help links (doc references)
├── render_backend.py                # QtRenderBackend → pyvistaqt.QtInteractor
├── controllers/                     # state and orchestration: unit-tested without
│   │                                #   the [gui] extra — worker.py is Qt
│   ├── analysis_controller.py       # Analysis-menu preset step composition
│   ├── project_controller.py        # session ↔ project archive round-trip
│   ├── recipe_controller.py         # recipe-run orchestration
│   ├── results_presenter.py         # table / figure / results view fan-out
│   ├── view_registry.py             # the DataViews group: named lenses over the models
│   ├── interaction.py               # the mouse-interaction policy (configurable)
│   ├── selection.py                 # the tree ↔ viewport identity index
│   ├── worker.py                    # TaskWorker — progress, cancel, GC hand-off (Qt)
│   └── settings.py, view_state.py, colour_by.py, context_snapshot.py,
│       marquee.py, object_report.py, recent_files.py, _atomic.py  # leaf helpers
├── models/                          # Qt item models (no widgets)
│   ├── model_index.py               # the flat index that identity resolution uses
│   └── tree_model.py                # lazy QAbstractItemModel over the model
└── views/                           # the panels — every widget, one module each
    ├── interactor.py                # pick results, viewport interaction
    ├── qt_mouse.py                  # the Qt event filter behind the mouse policy
    ├── property_inspector.py        # the selected object's dataclass as a form
    ├── message_log.py               # bottom dock: severity-coloured, read-only
    ├── recipe_panel.py              # the Recipe dock — steps, params, selection
    ├── analysis_dialog.py           # Analysis ▸ Run… — cases, multipliers, combinations
    ├── analysis_wizard.py           # guided analysis setup
    ├── command_palette.py           # Ctrl+K command palette (P31)
    ├── quad_viewport.py             # iso/front/top/side shared-scene viewports
    └── …                            # selection_dialog, step_dialog, verb_help_dialog,
                                     #   cases_editor, combination_editor, config_editor,
                                     #   seismic_inputs_dialog, object_report_dialog,
                                     #   benchmark_dialog, benchmark_library_panel
```

> **What became of the sketch's directories.** The panels exist, but not as
> `panels/`:
>
> * `panels/model_tree.py` → the tree is `models/tree_model.py` (the lazy item
>   model) driven by a `QTreeView` built in `main_window.py`; the Qt-free
>   identity index it leans on is `models/model_index.py`.
> * `panels/property_inspector.py`, `panels/message_log.py` → `views/`, beside the
>   dialogs (`analysis_dialog.py`, `selection_dialog.py`) and the workflow's
>   `recipe_panel.py`.  The **Recipe dock is a panel too**, and the newest one.
> * `panels/property_tree.py` → **not built**; the tab is a greyed placeholder,
>   repurposed as a **Quantities / Takeoff** panel rather than the §1.1
>   object-*kind* groups (which the Model Tree already lists) — see
>   [P23](_pending_work.md).
> * `controllers/session.py` → became the **`ModelStore` seam** in
>   `io/model_store.py`, deliberately *outside* the GUI so "a view is a lens" and
>   the NumPy-typed storage contract hold without Qt (design rule 11).
> * `controllers/persistence.py` → **not built**; dock/geometry persistence is
>   milestone 8.
> * `controllers/` grew `interaction.py`, `view_registry.py` and `worker.py`
>   instead — all Qt-free **except** `worker.py` (its `TaskWorker` is a
>   `QThread` wrapper, Qt-dependent), so the Qt-free controllers are
>   unit-tested without the `[gui]` extra.
> * `viewport/` → the `QWidget` container is built in `main_window.py` and the
>   renderer is `render_backend.py`; there was no need for a subpackage.
> * `actions/` → **superseded by the workflow layer**
>   (`src/fea_toolkit/workflow/`, `docs/workflow_authoring.md`).  One `QAction`
>   handler module per operation grows a menu entry per feature and hides the
>   workflow inside handlers: operations are now **verbs** in a registry, a
>   workflow is a **recipe** of steps, and the authoring surface is the Recipe
>   panel.  `Model ▸ Mesh…` composes a `mesh` step in a dialog and runs the
>   recipe on OK ([P29](history/_done_log.md), [P33](history/_done_log.md)).

### 6.1 Design rules

The GUI must respect the existing architectural contracts:

1. **Backend-agnostic.**  Add `QtRenderBackend` alongside `PyVistaRenderer`;
   `ModelViewer` stays as-is and targets whichever backend.  No new 2-D
   dispatch — the 3-D-only rule (`ndm=3`, `ndf=6`) stands.
2. **Model-view separation.**  The GUI never mutates `MeshModel` after
   preprocessing and never adds analysis logic; it only *calls* the
   `Preprocessor` / `AnalysisBuilder`.  This preserves the frozen-topology
   contract and the two-stage pipeline.
3. **Threading.**  OpenSees solves are long-running and would freeze the Qt
   event loop if run on the main thread.  Analyses run on a
   `QThread` / `ThreadPoolExecutor`; progress and completion are marshalled
   back to the UI via Qt signals (status bar + optional progress dialog).

   **Stop / cancellation.**  The toolbar's **Stop** action requests
   cancellation *cooperatively* — it sets a `threading.Event` (or a
   `QAtomicInt` flag) owned by the worker; it never kills the thread.  The
   worker checks the flag between OpenSees `analyze()` steps (the pushover
   loop is step-wise and therefore interruptible) and between analysis
   stages.  On seeing the request it stops issuing further `analyze()` calls,
   calls `ops.wipe()` to release the OpenSees domain, emits
   `finished(cancelled=True)`, and re-enables the run action, leaving the
   status bar and message log to record the cancellation.  A single atomic
   solve (a one-shot `analyze()` for static/modal) is **not** interruptible
   mid-call: there Stop takes effect only at the next step/stage boundary, so
   the GUI disables the Stop control during an atomic solve and re-enables it
   once a step-wise loop is reached.  A forced thread kill is deliberately
   avoided — it would leave OpenSees global state inconsistent and break the
   `ops.wipe()` hygiene the rest of the toolkit relies on.
4. **Flexible input pattern.**  The viewport accepts `SAPModelData`,
   `MeshModel`, `AnalysisBuilder`, **or** an NPZ path — exactly as the
   existing plot functions already do.
5. **Optional-dependency guard.**  No bare `import PySide6` / `import
   pyvistaqt` at package import time; the whole `gui` subpackage is imported
   lazily, mirroring the existing `pandas` / `h5py` policy.
6. **Lazy tree population.**  The Model Tree is a `QTreeView` driven by a
   custom `QAbstractItemModel` with **lazy population** — logical groups
   (parts, materials, load sets, result sets) expand into individual entities
   only on demand.  **Never `QTreeWidget`**, and never populate every node: a
   large model would produce hundreds of thousands of items and the UI would
   crawl.
7. **Bidirectional selection sync.**  ✅ **Implemented.**  A **tree** selection
   highlights the entity in the 3-D view, and a **viewport right-click** selects
   and scrolls to the matching tree row.  `controllers/selection.py` owns the
   forward index (Qt-free) and `main_window.py` does the wiring:

   * **forward** — render identity → SAP label: the picked **actor** identifies
     the batch (`PyVistaRenderer.category_of_actor`) and the **cell index** from
     the scene picker identifies the element within it.  *Correction
     (2026-09-23):* this rule originally claimed the callback supplies a cell
     id — it does not (verified against pyvista 0.48.1; see `docs/dev_notes.md`
     → *PyVista picking contract*).  `enable_mesh_picking` installs the picker
     (`plotter.iren.picker`), so the index is read from there.  Node ids come
     from that same cell picker — a node cloud's vertex cells index straight
     into the node list — so no second, mutually-exclusive picker is needed.
   * **reverse** — SAP label → geometry: **no map is required**, because
     `ModelViewer.highlight_elements` / `highlight_nodes` resolve the SAP label
     against the same extracted geometry the display was built from.

   A pick resolves the label, expands the (lazy) group, selects the row and
   scrolls to it, which then drives the inspector and the viewport highlight
   through the ordinary tree wiring — one click refreshes all three views.  The
   index is rebuilt whenever the geometry is re-batched, so pick ids never
   drift from what is displayed.
8. **GPU-friendly viewport updates.**  Batch geometry into a `MultiBlock` and
   render once (see §3.4); never `add_mesh` in a loop with rendering left on.
9. **Persistent layout.**  Save window geometry and dock state
   (`saveGeometry()` / `saveState()`) and restore them in `__init__` — users
   rearrange docks and expect it to stick.  *(Implemented 2026-12 as a
   ``window`` section of the existing ``gui.json`` settings file — see
   :mod:`fea_toolkit.gui.controllers.settings` — rather than a separate
   ``QSettings`` store, so the test suite's ``FEA_TOOLKIT_GUI_CONFIG``
   isolation covers it too.)*
10. **Quad-view ready.**  `setCentralWidget()` takes a `QWidget` **container**
    from day one, even though it currently holds a single viewport, so a grid
    of `QtInteractor`s (iso / front / top / side) can be added later with no
    refactor.
11. **A view is a lens, and the storage seam stays NumPy-typed.**  ✅
    **Implemented for geometry views.**  The Model Tree's **DataViews** group holds
    named lenses — `Unprocessed` / `Processed` / `Meshed` today — each a small
    display-safe record (name, provenance, counts) while the geometry lives
    **once**, in `gui/controllers/view_registry.py`.  A view never carries or
    copies a model: switching one rebuilds the scene (and the pick index) from
    the shared object, keeps the camera, and deliberately does *not* rebuild the
    tree.  Counts come from `io/model_store.py::model_header`, so adding a view
    is metadata work — never a graph walk.  Model topology and results reach the
    GUI only through the two seams (`ModelStore`, `ResultsRepository`), whose
    contract is that data crosses as NumPy arrays and case metadata as explicit
    columns; the five rules and their enforcement live in
    `docs/dev_notes.md` → *Results repository and the NumPy-typed seam*.  Derived
    views (parent reference plus a `Selection`) and HDF5-backed lazy
    materialisation are the recorded follow-on slices.
12. **A workflow is authored, not implied.**  ✅ **Implemented (P29–P36).**
    An operation the application performs is a
    **step** — a verb, a `Selection`, parameters — and a sequence of them is a
    **recipe**, edited in the Recipe dock and saved as data
    (`docs/workflow_authoring.md`).  A menu action at most *presets* a step: it
    writes the step it stands for and runs the recipe, so what the application
    did is always visible, editable and replayable rather than hidden in a
    handler.  When a GUI action cannot be expressed as a step, that is the
    signal to add a verb — not to add a second code path in the window.

---

## 7. Phased plan

1. **Scaffold the extra.**  Add `[gui]` to `pyproject.toml` (`PySide6`,
   `pyvistaqt`, `qtpy`), document the 3.10+ requirement for the extra, verify
   the binding/`pyvistaqt` version pair (§3.3), and create a stub
   `gui/__init__.py` with lazy import guards.
2. **Embed the viewport.**  Refactor `PyVistaRenderer` to accept an injected
   plotter, add `QtRenderBackend` (batched `MultiBlock`, render-once), give
   `setCentralWidget` a `QWidget` container, and prove `ModelViewer` renders
   into a `QtInteractor` inside a bare `QMainWindow`.  *(Lowest-risk spike — it
   proves the whole stack.)*
3. **Main-window chrome.**  Menubar + top `QToolBar` + right-edge vertical
   view toolbar + the dock layout (left: tabbed trees over inspector; bottom:
   message log) + status bar (coordinates / element ID / progress) + the
   in-render axes triad and view cube.
4. **Trees + inspector.**  Model Tree (lazy) and Property Tree driven from
   `SAPModelData`; Property Inspector populating from the selected object's
   dataclass (`Section` / `Material` / load / case).
5. **Bidirectional selection sync.**  Tree ↔ viewport in both directions
   (`controllers/selection.py`), including the existing pick data (element ID /
   SAP label / section / material).
6. **Import + analysis actions.**  `QAction`s calling `SAP2000Parser` and
   `AnalysisBuilder.run_*()` on a worker thread, with progress and results
   marshalled to the status bar and message log.
7. **Load rendering.**  New `render_loads()` on `RenderBackend` plus the
   model-layer glyph extractor (§4.1) — the only net-new viz feature.
8. **Results + export.**  Reuse the `plot_*` / `write_results_npz` surface for
   the "View results" and "Export" menus.
9. **Persistence.**  Geometry + dock-state save/restore (as a `window` section
   of `gui.json`, not `QSettings` — see §9 item 9).
10. **Tests.**  Headless `QApplication` with the `offscreen` platform plugin
    (`QT_QPA_PLATFORM=offscreen`), `ops.wipe()` hygiene, a `needs_gui` marker
    alongside the existing `needs_pyvista` marker.
11. **Workflow authoring (P29–P36, added 2026-09-29).**  The `workflow` package
    (verbs, steps, recipes as data), the **Recipe dock**, the `&Recipe` menu,
    and the Model-menu items re-cast as **presets over the recipe**.  Per-phase
    status lives in the [Done Log](history/_done_log.md) and the [Pending Work
    Log](_pending_work.md) (P29–P36); the phase → item → content map is in
    [`workflow_authoring.md`](workflow_authoring.md#8-roadmap).

---

## 8. Open decisions

### 8.1 Resolved (2026-09-23)

- **Native desktop (Qt) vs web (trame/Panel)** — **native Qt**.  The requested
  chrome (menubar, dockable trees, inspector, status bar) is a native-desktop
  idiom; native Qt reuses the existing PyVista/`RenderBackend` stack
  in-process and is the most responsive and resource-efficient option for a
  single-user local tool.  A web front-end cannot move the compute into the
  browser — OpenSeesPy is a CPython C extension — so "web" would mean a
  client-server application (browser client + Python/VTK server), not a pure
  web app.  It is therefore **deferred until a concrete zero-install, cloud or
  multi-user requirement appears**, at which point it becomes an *additional*
  `trame` render backend reusing the same analysis core rather than a rewrite.
  **iOS is out of scope**: neither PySide6 nor the PyVista/VTK stack ports to
  iOS, and the only iOS route (a hosted server with a thin client) runs into
  the OpenSeesPy commercial-licence constraint (§5.8 of the project
  guardrails).
- **Binding default** — **PySide6**, written against `qtpy` so a PyQt6 switch
  stays possible.
- **Panels (Option A)** — all three are kept: Model Tree and Property Tree
  share the left dock's top half as tabs, with the Property Inspector below.
- **Message Log** — **included**, as the bottom dock.
- **Python floor** — the `[gui]` extra requires **3.10+** (driven by
  `pyvistaqt`); the core stays at 3.9.

### 8.2 Resolved (implementation-plan follow-up, 2026-09-23)

1. **Version pinning** — verified against PyPI: `PySide6 6.10.1` ×
   `pyvistaqt 0.13.1` × `qtpy` (§3.3).  Smoke-test the pair in milestone 1.
2. **First milestone scope** — start with the viewport-embedding spike plus the
   main-window chrome (lowest risk; proves the whole stack before any
   orchestration is built).

---

## 9. Implementation plan (concrete)

This section converts §7's milestones into concrete artefacts — the packaging
changes, the file layout, the key classes, the threading model, the
per-milestone acceptance criteria and the testing strategy.

> **Note (post-R6):** this §9 plan predates the R1–R6 controller decomposition.
> The actual `gui/controllers/` now holds `results_presenter.py`,
> `project_controller.py`, `analysis_controller.py` and `recipe_controller.py`
> (beside `view_registry.py`, `worker.py`, `selection.py`, …); the document
> state lives in `gui/session.py` (`Session`), the document envelope in
> `io/document.py`, and the results write seam in `ResultsRepository.write()`.
> `MainWindow.run_static_analysis` builds a `[run_static, combine,
> load_verification]` recipe (via `AnalysisController.static_steps`) rather than
> a monolithic `run_analysis`.  Treat §9.2/§9.3 as the original proposal, not
> the current layout or signatures.

### 9.1 Packaging changes

- **New optional extra** in `pyproject.toml`:

  ```toml
  [project.optional-dependencies]
  gui = [
      "PySide6>=6.10",
      "pyvistaqt>=0.13.1",
      "qtpy",
  ]
  ```

  `pyvista` is already a core dependency.  The `[gui]` extra requires
  **Python 3.10+** (driven by `pyvistaqt`), while the core stays at 3.9; this
  is documented rather than enforced by a per-extra `python_version` marker.

- **New console script** alongside `fea-review` / `fea-tables`:

  ```toml
  [project.scripts]
  fea-gui = "fea_toolkit.gui.app:main"
  ```

- **New subpackage** `src/fea_toolkit/gui/` (§9.2).  No `PySide6` /
  `pyvistaqt` import may appear at package import time (design rule 5).

### 9.2 File layout

```
src/fea_toolkit/gui/
  __init__.py          # exposes launch_gui(); lazy import guard
  app.py               # QApplication bootstrap, high-DPI, main()
  main_window.py       # QMainWindow: menus, toolbars, docks, status bar
  render_backend.py    # QtRenderBackend(RenderBackend) wrapping pyvistaqt.QtInteractor
  controllers/
    __init__.py
    app_controller.py  # SAPModelData → MeshModel → AnalysisBuilder → results state
    selection.py       # bidirectional tree ↔ viewport selection + identity maps
    analysis.py        # worker threads for run_static/modal/spectrum/pushover
  models/
    __init__.py
    tree_model.py      # ModelTreeModel(QAbstractItemModel), lazy
    results_model.py   # load-combination / result-set enumeration
  views/
    __init__.py
    model_tree.py      # QTreeView wrapper over ModelTreeModel
    property_inspector.py  # selected dataclass → read-only form
    message_log.py     # QPlainTextEdit + info/warn/error levels
    viewport.py        # central QWidget container (quad-view ready) + QtInteractor
  widgets/
    __init__.py
    view_cube.py       # in-render axes triad / orientation cube
    progress.py        # progress bar + dialog wiring
```

The only change *outside* `gui/` is the `RenderBackend` refactor plus the
load-glyph additions (§9.4).

### 9.3 Key classes and signatures

```python
# gui/controllers/app_controller.py
class AppController(QObject):
    model_loaded = Signal(object)          # SAPModelData
    mesh_ready = Signal(object)            # MeshModel
    analysis_started = Signal(str)
    analysis_finished = Signal(str, object)  # kind, results
    progress = Signal(int, str)            # percent, message
    log = Signal(str, str)                 # level, message

    def open_model(self, path: str) -> None: ...
    def preprocess(self, config: dict) -> None: ...
    def run_analysis(self, kind: str, config: dict) -> None: ...
    def export_results(self, path: str) -> None: ...
```

```python
# gui/models/tree_model.py
class ModelTreeModel(QAbstractItemModel):
    def canFetchMore(self, parent) -> bool: ...
    def fetchMore(self, parent) -> None: ...   # populate a group on expand
```

```python
# gui/controllers/selection.py
class SelectionController(QObject):
    # owns cell_id ↔ SAP label and point_id ↔ node id maps (rebuilt per re-batch)
    def on_tree_selection(self, rows) -> None: ...
    def on_viewport_pick(self, cell_id: Optional[int]) -> None: ...
```

```python
# gui/render_backend.py
class QtRenderBackend(RenderBackend):
    def __init__(self, plotter: "pyvistaqt.QtInteractor") -> None: ...
    def render_loads(self, loads: list[LoadGeom], scale: float = 1.0) -> None: ...
    def show(self) -> None: ...   # no-op — the Qt event loop owns rendering
```

`ModelViewer` (core) is reused unchanged, but its `__init__` gains an optional
`backend: Optional[RenderBackend] = None` so the GUI can inject a
`QtRenderBackend` instead of `ModelViewer._resolve_backend()` building one.

### 9.4 The load-rendering gap (§4.1, concrete)

1. **`LoadGeom`** dataclass in `plotting/renderers/base.py` (mirrors
   `FrameGeom` / `ShellGeom`): `kind` (`"joint" | "line" | "area" |
   "gravity"`), `anchor: np.ndarray`, `direction: np.ndarray`,
   `magnitude: float`, `label: str`.
2. **`extract_load_glyphs(source) -> list[LoadGeom]`** in `model/`
   (OpenSees-free), accepting `SAPModelData` or `MeshModel` and resolving
   `JointLoad`, `FrameDistributedLoad`, area loads and gravity into glyphs.
   Magnitudes are read **in model units** and scaled only for display; gravity
   is implied through `g_from_units(units)` — no physical-constant hardcoding.
3. **`RenderBackend.render_loads(loads, scale=1.0)`** abstract method, plus
   PyVista and Qt implementations (arrows/glyphs via `pv.Arrow` / `glyph`).

### 9.5 Threading model

- The **GUI thread never calls `ops.*`**.  Parsing, preprocessing and every
  `run_*()` run on workers.
- Analysis runs on a dedicated `QThread`; progress and completion cross back via
  `Signal`s.  Cancellation is cooperative (`threading.Event`, checked between
  `analyze()` steps and stages); the worker always ends with `ops.wipe()` in a
  `finally`.  A single atomic `analyze()` is not interruptible mid-call — Stop
  is disabled then and re-enabled at step boundaries.  One analysis at a time.

### 9.6 Milestones with acceptance criteria

> Per-milestone status is tracked in the [Pending Work Log](_pending_work.md);
> the ✅ / ⚠️ markers below are a historical snapshot.

| # | Milestone | Acceptance criteria |
|---|---|---|
| 1 | Binding + viewport spike | `PySide6 6.10` × `pyvistaqt 0.13.1` import under 3.10+; `fea-gui` launches a bare `QMainWindow` with a `QtInteractor`; `ModelViewer` renders a sample model into it |
| 2 | ✅ Chrome | menubar, toolbars, dock layout, message log, status bar (units + coords live; elem/progress wired later), axes triad + view cube.  Domain actions present but greyed, each naming its milestone |
| 3 | ✅ Trees + inspector | lazy Model Tree over `SAPModelData`/`MeshModel` (`ModelTreeModel` + the Qt-free `model_index`); the Inspector shows the selected dataclass's fields.  The Property Tree is still pending; the actor-category display toggles landed with Milestone 4 (nodes / shells — element *labels* have no renderer yet, so that toggle stays greyed) |
| 4 | ✅ Selection sync | both directions work.  **Tree→viewport**: `ModelViewer.highlight_elements` / `highlight_nodes`, redrawn (replacing the old highlight) on every click.  **Viewport→tree**: a right-click resolves the picked batch + cell index through the Qt-free `SelectionIndex`, expands the lazy group, selects the row and scrolls to it — which then drives the inspector and the highlight through the ordinary tree wiring.  Verified end-to-end against real pyvista picks (`tests/test_picking.py`, `tests/test_gui_pick.py`) |
| 5 | ⚠️ Partial — static-linear runs | ✅ Open runs `SAP2000Parser` on a worker; **Analysis ▸ Run…** lists the model's static cases and combinations (with a per-case load multiplier), solves them via `run_case_set` on a worker with progress + log, registers each result as a **view** through `ResultsRepository` — **no archive written** — and `File ▸ Save results…` writes one when wanted. Modal / spectrum / pushover landed as recipe presets via **P32** (workflow Phase E). Stop cancels cooperatively at a case boundary |
| 6 | ✅ Load rendering | `render_loads()` + `extract_load_glyphs()` draw applied loads scaled to model units — **rectangular flags** for uniform line loads, **trapezoidal flags** for linear/trapezoidal loads (read as-authored, *before* the builder's uniform decomposition), **arrows** for joint and frame point loads, and **area pressures** as a grid of arrows or a one-sided extrusion flag.  Glyphs carry their host element (`owner_kind`/`owner_id`) and draw under per-owner overlay categories, so hiding a beam/slab/node hides its loads.  A **Load source selector** (static cases and linear combinations, plus any *orphan* pattern no case references — never "all", defaulting to the first case) drives `list_load_sources` / `extract_load_glyphs(pattern_factors=…)`, a **Combinations editor** (Model ▸ Combinations) add/edits/deletes an external JSON set, a **Colour area loads** toggle recolours the shells themselves by pressure (`render_shells(scalar_field=…)` + `area_load_values` — no separate overlay), and the **Inspector** reports an element's applied loads factored by the active source (`model/load_queries.load_rows`).  Gravity glyphs and superposed combination envelopes are designed for but deferred |
| 7 | ✅ Deformed shape + force diagrams (storey response outstanding) | ✅ a results case's **deformed shape** draws from its own archive (`Results ▸ Deformed shape`, amplified by the toolbar `Scale` box) and its **member force diagrams** draw with the SAP local-DOF vocabulary (`Results ▸ Force diagrams` + the Force selector); `File ▸ Save results…` writes the displayed result to an NPZ.  **Still to come:** storey response — the storey profiles need member-interior force stations ([P19](_pending_work.md)) — and the pushover curve |
| 8 | ✅ Persistence | window geometry + dock/toolbar state round-trip via a `window` section of `gui.json` (`saveGeometry` / `saveState` hex, restored in `MainWindow.__init__`); reuses the `FEA_TOOLKIT_GUI_CONFIG` test isolation rather than a separate `QSettings` store |
| 9 | Tests | headless `QT_QPA_PLATFORM=offscreen` suite green; `needs_gui` marker; `ops.wipe()` hygiene |
| 10 | ✅ Quad-view | central `QWidget` container hosts iso/front/top/side `QtInteractor`s sharing **one scene** (the primary renders, the other three mirror its actors, so a visibility/opacity change updates every view); per-view orientation buttons, active-viewport picking and camera sync (`gui/views/quad_viewport.py`) |
| 11 | ✅ workflow authoring (P29–P33) | ✅ **P29** (Phases A–B): the `workflow` package (verbs, steps, recipes as data), the **Recipe dock**, the `&Recipe` menu and the Model-menu presets.  **P30** (Phase C) — the three model-check verbs (`check_connectivity`, `check_self_weight`, `check_brace_buckling`) ✅ landed, a recipe's solved cases and combinations ✅ register as result views, and the `chart` verb plus the GUI's first figure view and a check-table view ✅ landed, and the capacity checks (`member_shear_capacity`, `wall_shear_check`, `hinge_length`) plus the `mesh_checks` verb ✅ landed; the four charts (`storey_forces`, pushover, modal, CSM) ✅ landed (2026-10-11) — **P33** (GUI ergonomics: the `StepDialog`, one `Model ▸ Mesh…` entry, the toolbar reorganisation and *Show beams*) ✅ landed (2026-09-30) — **P32** (Phase E, the modal/RS/pushover verbs and the `generate_report` reconciliation) ✅ landed (2026-10-02) — **P31** (Phase D, the command palette) ✅ landed (2026-11-14) — `docs/workflow_authoring.md` |

### 9.7 Testing strategy

- **New `needs_gui` marker** (registered in `pyproject.toml` markers, like
  `needs_pyvista`) — skipped when Qt/`pyvistaqt` is unavailable or there is no
  display; conftest sets `QT_QPA_PLATFORM=offscreen` for headless runs.
- **Where the tests live** -- a flat `tests/` directory of `test_*.py` files
  (the project convention, guardrails §1.4).  GUI tests use a `test_gui_*`
  prefix (`test_gui_smoke.py` today; `test_gui_tree_model.py`,
  `test_gui_selection.py`, `test_gui_render_backend.py`,
  `test_gui_analysis_worker.py` … as the milestones land).  The one Qt-free
  piece -- the load-glyph extractor -- is a **model-layer** function, so its
  test follows the model naming (`test_loads_glyphs.py`) and carries no
  marker.  Shared Qt policy lives **only** in `tests/conftest.py`.
- **CI** -- a dedicated `gui-test` job installs the `[gui]` extra on one
  Python version (3.12) and runs `tests/test_gui_*.py` head-less; the main
  `lint-and-test` matrix keeps `[report,mesh-remesh]` and skips the GUI
  tests.  This keeps the ~430 MB Qt install off every matrix leg.  The job uses the **`offscreen`** platform instead (no Xvfb): an `xvfb`/`xcb` run was tried first, but `offscreen` hosts the embedded viewport on Linux, so the extra X server and its xcb/Mesa package set are not needed.  The job also emits the resolved platform name -- and, on failure, the pytest tail -- as check annotations, because job logs need repository admin rights.
- **No-Qt unit tests** for the pure logic: `ModelTreeModel` row/column math,
  `SelectionController` identity maps, `extract_load_glyphs` (all Qt-free).
- **Qt smoke tests (offscreen)**: launch `MainWindow`, load
  `make_sample_model()`, assert the tree/inspector populate, run one static
  analysis, quit.
- `pytest-qt` is **optional** — a dev/test dependency to agree before adding
  (§5.2); raw `QApplication` suffices for smoke tests.

### 9.8 Risks and mitigations

| Risk | Mitigation |
|---|---|
| VTK/Qt object lifetime leaks | `closeEvent` → `render_window.Finalize()`; `deleteLater()` on dock/view widgets |
| OpenSeesPy global state | `ops.wipe()` in worker `finally`; single-analysis-at-a-time |
| `PySide6`×`pyvistaqt` pairing regression (6.7 precedent) | verified pair (§9.1); smoke-test in M1 |
| Accidental `pyvistaqt` import in core | it lives only under `gui/`; lazy import guard; conftest asserts core import does not touch Qt |
| Long analysis freezes UI | worker thread + progress + cooperative Stop |
| `[gui]` extra on Rhino 8 embedded interpreter | documented as unavailable there (same as `needs_pyvista`) |

### 9.9 Object results report (right-click probe)

A **probe over the results view**: right-clicking an entity reports that entity's
analysis results in a read-only dialog — the tabular counterpart of the deformed
shape and force-diagram overlays.  It is wired through the existing picking and
results seams: the context menu receives the right-click's device coordinates,
picks the object under the cursor (`ViewportInteraction.pick_at` →
`SelectionIndex.label`), and — while the active view is a results view — distils
the active case's arrays into a `workflow.steps.Table` via a Qt-free controller
(`gui/controllers/object_report.py`), rendered by `gui/views/object_report_dialog.py`.

**Landed (2026-11):** the **frame member** report (six local end forces
`Fx Fy Fz Mx My Mz`, one row per end, each end labelled with its node, a
**This element / Whole member** scope toggle that aggregates a split member's
sub-elements, and a 2-D **force diagram** — quantity vs position along the member,
with an `Fx` … `Mz` selector — so an aggregated member's interior stations are
visible), the **node** report (six displacements `Dx Dy Dz Rx Ry Rz`,
rotations in radians) and the **area** report (per-corner forces
`Fx Fy Fz Mx My Mz`, one row per corner, each labelled with its node).  The frame
report reads the archive's existing `fx_i … mz_j` arrays through
`ResultsRepository.element_forces` and walks `frame_root_sap_id` /
`frame_parent_sap_id` for the aggregation; the node report required the schema to
persist the rotational DOFs (`node_rx` / `node_ry` / `node_rz`), and the area
report required the raw corner-force vector — both now written by the static
producers (via `ops.nodeDisp` / `ops.eleResponse(tag, "forces")`) and read back
through `ResultsRepository.nodal_displacements_6dof` /
`ResultsRepository.shell_corner_forces`.  Documented in [`gui.md`](gui.md) →
*Reporting an object's results*.
