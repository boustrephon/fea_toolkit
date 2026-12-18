---
title: "Desktop GUI"
description: "User guide to the fea_toolkit desktop GUI: launching it, the panels and menus, selection in both directions, camera controls, display toggles, and the mouse-interaction settings file."
status: "partial"
tags: [gui, pyside6, pyvistaqt, desktop, selection, interaction, settings]
category: [export-viz]
related: [gui_roadmap.md, dev_notes.md, viewer.md, _pending_work.md]
---
# Desktop GUI

An optional PySide6 desktop application (`fea-gui`) that shows a model in an
embedded PyVista viewport with a browsable Model Tree, a property inspector, a
message log and two-way selection between the tree and the 3-D view.

**Status: partially complete.**  Milestones 1–4 of the
[Desktop GUI Roadmap](gui_roadmap.md) have landed — viewport, application
chrome, lazy Model Tree + inspector, and bidirectional selection with
configurable mouse interaction — and milestone 5's **analysis** slice is in:
**Analysis ▸ Static** solves the model's own load cases in the
application and shows each as a results view, and **File ▸ Save
results…** writes one out.  **Modal analysis** / **Response spectrum** /
**Pushover** / **Nonlinear time-history** / **IDA** are wired up as recipe
presets;
modal analysis still fails to complete (see
[What is still missing](#13-what-is-still-missing)).  Element labels, the
Property Tree and window-layout persistence are still ahead;
see [What is still missing](#13-what-is-still-missing).

## 1. Installing and launching

The GUI is an **opt-in extra** and needs **Python 3.10 or newer** (the core
toolkit stays on 3.9 for Rhino 8's embedded interpreter):

```bash
pip install -e ".[gui]"      # PySide6 + pyvistaqt + qtpy (+ pyobjc on macOS)
fea-gui                      # launch with a built-in demo portal frame
fea-gui path/to/model.s2k    # or open a SAP2000 model / JSON export
python -m fea_toolkit.gui    # same entry point, for launchers and scripts
```

`File ▸ Open` (`Ctrl+O`) parses a `.s2k` or JSON file and displays it.  What you
see first is the **parsed** model, as drawn in SAP2000; `Model ▸ Mesh…` then
runs the Preprocessor and replaces the display with the prepared topology (see
[Preprocessing](#9-preprocessing-split-and-mesh)).

The same open runs by **drag-and-drop** — a CSi text export (`.s2k`, `.e2k`,
`.f2k`, `.$sf`), a saved `.json` document, or a `.zip` project bundle dropped
onto the window replaces the displayed model (a project also restores its
results, figures and views).

## 2. The window

| Area | What it is |
|---|---|
| Central viewport | Four viewports (iso / front / top / side) sharing one scene; the model is coloured by section |
| **Model** dock (left, top) | Tabs: **Model Tree** (live — a **DataViews** group, then the model's own groups; a **Collapse all** header button) and **Property Tree** (repurposed as a Quantities/Takeoff panel, not yet implemented) |
| **Inspector** dock (left, bottom) | Every field of the selected object, read-only — plus a node's supports, an element's section/material/groups and its applied loads |
| **Messages** dock (bottom) | Log of what the application did, including any settings-file problems |
| Status bar | Unit system, cursor coordinates, a busy indicator while preprocessing runs, and read-outs reserved for the analysis milestone |
| Toolbars | Top: **Main** (Open, Open project, Open example, Save project, Save results, Run, Stop, Mesh) and **View** (Zoom to fit, Reset view, Cycle orientation, Single/Quad, the Visibility drop-down, the decoration radio buttons, Maximise view, Config).  Both are **icon-only** by default (hover for the localised label) and **View ▸ Toolbar text** switches them to text labels (`display.toolbar_style`) |

The Model Tree is **lazy**: groups (Nodes, Frame Elements, Materials, …) list
their entities only when expanded, so a model with hundreds of thousands of
elements stays responsive.

## 3. DataViews

The Model Tree opens with a **DataViews** group (internally keyed ``"views"``):
named lenses over the model, one row per view, added as you work.

| View | Added by | Shows |
|---|---|---|
| **Unprocessed** | opening a file | the members exactly as drawn in SAP2000 |
| **Processed** | `Model ▸ Mesh…` (create shells off) | the split sub-elements an analysis would build |
| **Meshed** | `Model ▸ Mesh…` | the above, plus the shell elements for areas |

A step that fans out — a modal run's mode shapes, a response-spectrum run's
directions, a pushover run's ADRS curves *and* per-direction deformed shapes —
**bundles** its results: the step's summary view (its table, or the first curve)
is a parent row, and the per-mode / per-direction views nest under it rather
than flooding the DataViews list flat.

A **figure** result (a pushover ADRS curve or a cyclic hysteresis) renders on
the central figure canvas rather than the viewport, and appears in the
DataViews group nested under its summary table — select the row to show it.

Selecting a view redraws the scene with that view's geometry and **keeps the
camera**, so comparing the drawn model with the prepared one does not move your
viewpoint.  The Inspector reports the selected view's **counts**, never its
geometry: nodes, frame elements (the total, including superseded split parents,
and the analysis-ready count), area elements, materials and sections — plus what
produced it.

```
name             Processed
kind             geometry
source           Recipe: Split
units            N · m · T
n_nodes          128
n_frames         96
n_frames_active  90
```

### 3.1 Derived views

**Edit ▸ Duplicate view** copies the active view and asks for a **selection
expression** — the same language the command line and scripts use:

```
section=Roof slab z=3:6     # a section, between two elevations
type=Node id=12             # a joint
material=C30                # by material
group=Walls                 # by group
```

The duplicate shares its parent's geometry — no second copy of the model — so a
dozen refinements cost one model between them, and **Edit ▸ Edit view
selection…** re-filters it later.  An empty expression means "everything the
parent shows", and the view is labelled `… · unfiltered`.

The Inspector lists a derived view's `parent` and `selection` beside its counts,
and those counts are the **filtered** ones — what you are actually looking at,
not the parent's totals.

A selection that names **joints** shows the members framing into them, as FEA
preprocessors do: select joint `12` and you see that joint and the members
attached to it (one hop), not a lone marker.  A selection that names only
elements shows those elements and their joints.  Those two readings are
deliberately different — the reasoning is in
[Development Notes](dev_notes.md) → *Selection: two resolutions*.

### 3.2 Results views

**File ▸ Open results…** reads an `.npz` / `.h5` results archive and adds a
**view per load case**, labelled with the case name (qualified by its
combination when the two differ).  An archive carries the geometry it was
written from, so this works with **no model open**: the views draw the analysed
geometry, and the case views share one display model between them.

The same open runs **without a dialog** — drag an `.npz` / `.h5` / `.hdf5`
archive onto the window and each load case becomes a view; a dropped file that
is not a readable archive is logged (and reported when nothing opened).

Those views are display-only — an archive has no materials, loads or restraints
and no unit system — so `Model ▸ Mesh…` stays
disabled while one is displayed.  Open the `.s2k` when you want to preprocess or
re-analyse (`File ▸ Open`), and the results views are replaced by that model's
own views.

**Results ▸ Deformed shape** draws the active case's **deformed shape** over that
geometry, auto-scaled so the largest displacement is **10 % of the model's
size** — the **Deform %** knob in the Config dialog (the gear button) overrides that (the value is a
percentage of the model diagonal, so a millimetre model and a metre model read
the same way).  The action is enabled only for a case view whose archive
actually carries nodal displacement — an archive written without it leaves the
button greyed — and the scale is a *display* factor: the displacements are read
in model units and never modified.

Switching views clears the overlay and unchecks the action, because a deformed
shape belongs to **one** case's geometry: drawing case A's shape over case B's
members would be a lie.  **Results ▸ Clear results** does the same on demand.

**Results ▸ Animate deformed shape** brings the active shape to life.  For a
single displacement field — a mode shape, a static case, a response-spectrum
direction — it oscillates the shape through zero at the chosen scale, so a mode
visibly vibrates.  For a pushover view it instead **steps through the recorded
push history**: each increment's deformed shape is drawn in turn, so the
progression to the fully-pushed shape is visible.  A **nonlinear time-history**
view steps through the ground-motion record the same way, with the current
time shown in the status bar.  The action is enabled exactly
when **Deformed shape** is; unchecking either leaves the shape at rest.

**Results ▸ Force diagrams** draws the active case's **member end forces** as
flag diagrams, in whichever component the **Force** selector names.  The
selector offers SAP2000's local-DOF vocabulary — `P` (axial),
`V2` / `V3` (the local-2 / local-3 shears), `T` (torsion), `M2` / `M3` (the
local-2 / local-3 moments) — and opens on `M3`.  Those are the same six local
DOFs a member-end release frees, and they map onto the schema's `Fx … Mz` result
keys (`FORCE_QUANTITY_LABELS` in `model/sap_data.py`), so the label is a
*display* name and the key underneath is unchanged.  The labels name the **axis**
a component acts along or about; the values remain the recorded OpenSees
`localForces`, and so do not adopt SAP2000's output sign convention.

The diagram follows the shape's rules: enabled only for a case view whose archive
carries end forces, with the selector greyed alongside it.  Its size is
**auto-scaled to 10 % of the model** — the **Flags %** box (a percentage of the
model diagonal, like the deformed shape's) overrides it.  The two overlays have
**separate** knobs, because a displacement amplification and a
length-per-force factor are different quantities; both are unit-agnostic, so a
whole-building flag diagram no longer overwhelms the scene.  Switching views and
**Results ▸ Clear results** drop it.  The two overlays are independent, so
turning off the shape leaves the diagram drawn and vice versa.

### 3.3 Reporting an object's results

**Right-clicking an object in a results view** opens the context menu with a
report action when the object under the cursor has a result the active case
recorded:

* a **frame member** — **Report end forces…** opens the member's **six local end
  forces** (`Fx Fy Fz Mx My Mz`), one row per end, each end labelled with its node
  (`I (node 12)` / `J (node 15)`), with the archive's units (`Units: kN · m`).
  When the picked element is a sub-element of a split member, a **This element /
  Whole member** toggle aggregates every sub-element (one row per end, each
  prefixed by the sub-element id).  A 2-D **force flag diagram** — the area
  between the member axis and the section-force curve, red for positive values
  and blue for negative, with an `Fx` … `Mz` selector — is drawn beside the
  table, so an aggregated member's interior stations are visible.  The dialog
  stays open while you work: selecting another member re-renders it for that
  member, and its last-used size, position and selected diagram component are
  remembered between opens.
* a **node** — **Report displacements…** opens the node's **six displacements**
  (`Dx Dy Dz Rx Ry Rz`, rotations in radians), with the length unit (`Units: m`).
  When the node is a **support** the active case recorded a reaction for,
  a second **Report reactions…** action opens the node's **six restraint
  reactions** (`Fx Fy Fz Mx My Mz`), with the archive's units (`Units: kN · m`).
* an **area** — **Report corner forces…** opens the area's **corner forces**, one
  row per corner (`Fx Fy Fz Mx My Mz`), each labelled with its node (`Corner 1
  (node 12)`), with the archive's units (`Units: kN · m`).

Each action appears only while a **results view** is active *and* the cursor is
over an object the active case recorded that quantity for — a node report needs a
case that recorded rotations (a static solve; a translations-only mode shape has
none), the node reaction action appears only for a support node the case recorded
a reaction for (a static solve with reactions extracted), an area report needs a
case that recorded corner forces, and an object the archive drew but recorded
nothing for reports nothing rather than fabricating zeros.  The rows are assembled by a Qt-free controller
(`gui/controllers/object_report.py`) from the active case's arrays through the
same `ResultsRepository` seam the overlays read, and the dialog
(`gui/views/object_report_dialog.py`) only lays them out.  The end forces and
corner forces are the recorded OpenSees local-force vectors, so — like the
force-diagram flags — they keep the local-axis convention rather than SAP2000's
output sign convention.

### 3.4 Running an analysis

**Analysis ▸ Static** solves the model's own load cases inside the application.

1. **Model ▸ Mesh…** must have been run first.  **Static**
   deliberately does *not* preprocess for you — a topology change is something
   to see reported, not something to happen silently — so until then **Static** stays
   greyed and its tooltip names the step it needs.  **The shells matter:**
   in a building-shell model the walls and slabs are what tie the members
   together, so *create shells* must be on (the dialog's default) — a split-only mesh
   leaves those areas as loads-only, members that frame into them stay detached,
   and the run reports a non-convergence rather than quietly solving something
   else (the Model Review's *floating sub-structures* count warns of this before
   you run).
2. The dialog lists the model's **static cases**, each with a **load
   multiplier** (default `1.0`, meaning *exactly as the `.s2k` defines it*).
   Tick several to run several solves.  The model's **combinations** are listed
   too — ticking one runs the cases it needs and then reduces them to
   composites — and a combination that needs a case this slice cannot run (a
   response-spectrum leaf, say) is greyed with the reason rather than quietly
   skipped.
3. Optionally author a **custom case**: name it, then tick load patterns and set
   each one's factor — the `{"ULT": {"Dead": 1.4, "Live": 1.6}}` form as a UI.
   It is one more solve, of factored patterns.
4. **Static** solves on a worker, with a progress bar, a **Stop** that takes effect
   at the next case boundary, and a Message Log line per case.  The factor is a
   **load** multiplier, not a post-scaling of results — scaling results is what a
   *combination* does.

Each solved case becomes a **view**, exactly like a case from an opened archive,
so **Results ▸ Deformed shape** and **Force diagrams** work on it immediately.
**Nothing is written to disk**: the result is held in memory and served through
the same read seam an archive uses.  Re-running a case replaces its view; a
different case is added beside it.

**File ▸ Save results…** writes the displayed case's archive when persistence is
wanted — always asking for a path, with a suggested name, so variants that differ
by a small change can be kept side by side.

**Analysis ▸ Modal analysis**, **Response spectrum**, **Pushover**,
**Nonlinear time-history** and **IDA** are also
wired as **presets over the recipe** (like **Model ▸ Mesh…**): each opens the
step dialog for its verb and, on OK, appends the step and runs the recipe — a
spectrum, pushover, nonlinear-dynamic or IDA run prepends a default `modal` step first, since those
verbs need its result.  **Nonlinear time-history** and **IDA** require
OpenSeesPy to be available **in-process**: configuring an external OpenSees
interpreter in the settings file does not enable them, and the out-of-process
runner does not support these verbs yet (see
[OpenSees runtime](#72-opensees-runtime-the-separate-build)).  Modal / spectrum /
pushover are **still in process**: the presets run,
but the underlying analyses are not yet reliable — modal analysis starts and
then fails to complete.  Because a spectrum / pushover / nonlinear-dynamic /
IDA preset prepends a **required** `modal` step, a modal failure stops the
recipe run at that step, so those dependent analyses cannot complete through
the preset flow until the modal analysis is reliable (see
[What is still missing](#13-what-is-still-missing)).

#### Running an analysis on an example (benchmark) model

**File ▸ Open example…** lists the example builders and the validated
benchmarks.  Opening one presets its recipe and runs only `build_model`, so the
model appears immediately.  A benchmark without analysis steps opens as
`build_model → mesh` (both run, then un-tick themselves); the four RC-joint
benchmarks (`melo_slab_joint`, `melo_joint`, `kim_lafave_song_joint`,
`lowes_altoontash_joint`) open
**pre-filled**: `build_model` runs, while `mesh` and `cyclic_push` (with the
control node, material and curve already filled in) are present but un-ticked,
ready to edit and run.  A completed step's Run checkbox clears, which is why a
later Run logs it as `skipped (disabled)` — it is done, not skipped because of
a problem.

To analyse a benchmark, tick the `mesh` step (and any analysis step), edit its
parameters, and press Run.  The Analysis menu covers `modal` /
`response_spectrum` / `pushover` / `nonlinear_dynamic` / `ida`; the other verbs
— including the RC-joint **`cyclic_push`** (reversing displacement →
hysteresis) — are reached through the Recipe dock (pre-filled, or the **Add**
menu).  A worked example is in
[melo_slab_joint_benchmark.md](melo_slab_joint_benchmark.md#running-it-from-the-gui).

### 3.5 Seismic inputs

**Analysis ▸ Seismic inputs…** opens the session's seismic-input library — the
named response spectra and ground-motion records a response-spectrum analysis
can draw on:

* **Spectra** — generate one from a design code (GB 50011, EN 1998-1,
  IEC 62271-207), import one from a PEER ``.050`` spectrum file or a CSV/text
  file (units auto-detected, default g), or derive one from an imported
  ground-motion record.  The model's own parsed ``FUNCTION - RESPONSE SPECTRUM``
  / ``AUTO SEISMIC`` definitions are also available, through the spectrum
  *source* the response-spectrum step chooses rather than the library.
* **Ground motions** — import a PEER ``.AT2``, a USGS ``.smc`` or a two-column
  CSV, with optional baseline correction, PGA scaling and an amplitude factor.

A spectrum generated or imported here is resolved in the **model's own unit
system** when a ``response_spectrum`` step runs with ``spectrum_source =
library`` and its name — the library stores the *definition* (code + parameters,
or record name + grid), not a resolved snapshot, so one entry re-resolves
correctly against whichever model is open.  The **Response spectrum** preset's
step dialog offers the library's spectra in the *spectrum* dropdown.  Ground
motions in the library feed the record-derived spectra; routing them into
nonlinear time-history / IDA is a separate, later workstream.

### 3.6 A view is a lens

A view is a **lens, not a copy**: every view shares the one model in memory, and
re-running `Split` refreshes the `Processed` view rather than piling up
duplicates.  That holds for results views too — a dozen cases cost one model
between them.

## 4. Camera controls

The viewport uses VTK's *terrain* interaction style, so the model's **Z axis
stays vertical** while you orbit:

| Gesture | Effect |
|---|---|
| Left-drag | Orbit (hold `Shift` to constrain to one axis) |
| Middle-drag | Pan |
| Right-drag, or the wheel | Zoom (dolly) |
| `R` | Reset the camera (same as **View ▸ Zoom to fit**) |
| View cube (top right) | Click a face, edge or corner to snap to that view |
| **View ▸ Camera** | Isometric / Top (XY) / Front (XZ) / Side (YZ) |

## 5. Quad view

The central area is a **2×2 grid of viewports** — **Isometric**, **Front (XZ)**,
**Top (XY)** and **Side (YZ)** — that all show the **same scene**.  The scene is
rendered once and each viewport gets its **own copy** of every actor (the same
geometry, a fresh mapper per view), so the four panes never share a
``vtkActor`` — this keeps screen-space properties (a node marker's point size)
correct in every projection.  `gui/views/quad_viewport.py` owns the grid; the
primary (isometric) viewport is the one the rest of the window and its tests
refer to as the interactor.

By default the window opens in **single view** — the active viewport fills the
central area and the other three are hidden — and **View ▸ Single view**
(checkable) toggles between the two layouts.  The choice is remembered as the
`display.single_view` setting (see below).

* **Clicking a viewport makes it active** (its caption is bolded); picks,
  marquee selections and the **View ▸ Camera** menu all act on the active
  viewport.
* **Per-view orientation** — each viewport's small ↻ button cycles its
  orientation through iso / front / top / side.
* **Camera sync** — the four views share a focal point: orbiting or zooming one
  re-aims the others at the same world point while each keeps its own direction.
* **Annotation glyphs are per-view.**  The selection highlight (yellow tube /
  blue sphere / orange slab), the support symbols, the text labels and the
  applied-load glyphs are drawn in the **active** viewport only, never mirrored
  into the other three — a support shown in the front view stays there rather
  than being re-drawn over a different projection where it would read as
  misplaced.  The model skeleton, the node markers and the results overlays
  (deformed shape, force flags) stay shared across the four views.
* **View ▸ Zoom to fit** / **Reset view** reorient every viewport — **Reset
  view** also puts iso / front / top / side back.

## 6. Selecting

Selection works in **both directions**, and both sides share one Qt-free
identity index (`gui/controllers/selection.py`), so they cannot drift apart:

* **Tree → viewport.**  Clicking a row in the Model Tree highlights that entity
  in the 3-D view (orange for a frame or area element, blue for a node) and
  fills the Inspector.  Each selection *replaces* the previous highlight.
* **Viewport → tree.**  **Left-click** an element in the viewport: its entry in
  the Model Tree is selected, the containing group is expanded and scrolled to,
  and the Inspector and highlight follow.  Clicking a joint selects the
  **node**, not the member passing through it.  The message log names what was
  picked in full — *Selected node 146 in the tree from the viewport.* — so a
  selection can be identified from the log alone.
* **A left-*drag* orbits** and never selects — a press that travels more than
  `drag_threshold_px` is treated as camera movement.
* **Clicking empty space clears** the selection (highlight and Inspector).

Selectable entities are the ones with geometry of their own: **frames, area
elements, nodes, links and support springs**.  A spring is node-scoped — it is
selected (and hidden) through the node it supports.  Materials, sections and
load definitions have no geometry, so selecting them clears the highlight.

What the highlight looks like depends on the entity: a frame or a link gets a
**tube** (a link's tube is drawn at least 10 % larger than its box), a node a
**blue sphere**, a spring a **green marker 10 % larger than the spring glyph**,
and an area element a **thin orange slab straddling it**.  The slab carries
volume rather than lying on the element, for the same reason the frame cue is a
tube: a highlight drawn coincident with a translucent slab can wash out or
z-fight, and a selection cue has to read.

## 7. Mouse interaction is configurable

People arrive with different expectations, so the mouse behaviour is not
hard-coded — a **preset** or any individual knob can be set in a settings file.

| Preset | Behaviour |
|---|---|
| `click_drag` *(default)* | A clean left click selects; left-drag orbits; nothing is modal |
| `right_click` | The right button selects; the left button stays pure camera control |

Settings file — `$FEA_TOOLKIT_GUI_CONFIG` if set, else
`~/.config/fea_toolkit/gui.json`:

```json
{
  "preset": "click_drag",
  "drag_threshold_px": 4,
  "pick_tolerance": 0.010
}
```

| Key | Default | Meaning |
|---|---|---|
| `preset` | `"click_drag"` | Named starting point (`click_drag`, `right_click`, `select_orbit`) |
| `pick_button` | `"left"` | Which button selects — `"left"` or `"right"` |
| `drag_threshold_px` | `5` | Pointer travel (logical pixels) above which a press is a *drag*, not a click |
| `pick_tolerance` | `0.010` | Size of the invisible picking region around an element, as a fraction of the viewport diagonal.  Raise it if clicking feels unforgiving, lower it if nearby members steal your clicks |
| `node_priority` | `true` | Prefer a node over the member passing through it |
| `node_snap_tolerance` | `0.012` | Tolerance for that node-first pick |
| `add_modifier` | `"shift"` | Modifier key held to add a pick to the current selection |
| `toggle_modifier` | `"control"` | Modifier key held to toggle a pick |
| `marquee_modifier` | `"alt"` | Modifier key that turns a drag into a rubber-band selection |
| `marquee_add_modifier` | `"shift"` | Held **with** the marquee modifier to *union* the rubber-band set with the current selection |
| `marquee_remove_modifier` | `"control"` | Held **with** the marquee modifier to *subtract* the rubber-band set from the current selection |
| `select_mode` | `false` | Explicit Select / Orbit mode — a drag marquee-selects instead of orbiting |

The **display-quality knobs** (Shells opacity, Shrink, Deform %, Flags % and the
Force selector) are also remembered between sessions, in a `display` section of
the same file:

```json
{
  "preset": "click_drag",
  "display": { "shrink": 0.9, "shell_opacity": 0.7 }
}
```

| Key | Default | Meaning |
|---|---|---|
| `shell_opacity` | `0.7` | Opacity of area elements (shells) |
| `shrink` | `1.0` | Fraction of true size elements are drawn at (`1.0` = off) |
| `deformed_scale` | `10.0` | Deformed-shape size, % of the model diagonal |
| `force_scale` | `10.0` | Force-diagram size, % of the model diagonal |
| `force_quantity` | `"M3"` | End-force component drawn as a flag diagram (a SAP local-DOF label) |
| `single_view` | `true` | Show one viewport (the active view) instead of the 2×2 quad grid |
| `toolbar_style` | `"icons"` | Toolbar buttons as `"icons"` (icon-only, hover for the label) or `"text"` |
| `language` | `"en"` | Interface language — `"en"`, `"es"`, `"ar"` (العربية), `"zh-Hant-HK"` (Traditional) or `"zh-Hans-CN"` (Simplified) |

The display section is written when the window closes; the interaction keys and
anything else in the file are left untouched.  A `window` section (written on
close, restored on open) holds the window geometry and the dock/toolbar layout —
`saveGeometry()` / `saveState()` hex — so a rearranged or hidden panel set
survives a restart.

The file is read at start-up; the Message Log states which policy is in force
("Left-click an element to select it; drag to orbit") and **reports anything it
did not understand** — an unknown key, an out-of-range value or unreadable JSON
leaves the defaults in place and says so, rather than failing silently.

### 7.1 Theme

A `theme` section sets the dock panels' title-bar colour — one style-sheet
string applied once at start-up:

```json
{
  "theme": { "panel_colour": "#3a3f44" }
}
```

| Key | Default | Meaning |
|---|---|---|
| `panel_colour` | `""` (platform default) | Any Qt-recognised colour name or `#rrggbb` string, used to tint the dock panels' title bars.  An invalid colour is reported in the Message Log and ignored |

### 7.2 OpenSees runtime (the "separate" build)

The packaged "separate" app does **not** embed OpenSeesPy.  To run an analysis
it shells out to a Python environment that *does* have OpenSeesPy installed.
Name that interpreter in an `opensees` section of the same settings file:

```json
{
  "opensees": { "python": "/path/to/venv/bin/python" }
}
```

| Key | Default | Meaning |
|---|---|---|
| `opensees.python` | *(auto-detected)* | The Python interpreter that runs analysis out-of-process — an environment with `openseespy` **and** `fea_toolkit` installed. |

When `opensees.python` is absent, the solver falls back to the
`FEA_TOOLKIT_OPENSEES_PYTHON` environment variable, then to a `python3` on
`PATH`.  The chosen interpreter is logged when a solve is delegated
("delegating … analysis to …"), and a failed run reports the subprocess's own
traceback in the Message Log.

Every OpenSees solve verb — `run_static`, `modal`, `response_spectrum` and
`pushover` — uses this path when `openseespy` cannot be imported in-process; a
`response_spectrum` / `pushover` step ships the modal result its `modal` step
produced to the subprocess rather than re-running it.  The **Analysis ▸ Static**
dialog (static cases) uses the same out-of-process solve.

At start-up the Message Log reports where OpenSeesPy was found and its version
— `OpenSeesPy 3.8.0.0 available in-process.` or `OpenSeesPy not bundled —
analyses delegate to <interpreter> (OpenSeesPy 3.8.0.0).` — so a misconfigured
environment is visible immediately instead of at the first failed solve.

See `build_nuitka.md` for the full build-and-distribute guide (naming the app,
adding an icon, and setting up the OpenSeesPy environment).

Selecting supports **multiple** entities: a clean click replaces, Shift-click
adds, Ctrl/Cmd-click toggles, and a drag with the marquee modifier (Alt/Opt, or,
under the ``select_orbit`` preset, any drag) rubber-band-selects.  Hold **Shift**
with the marquee
modifier to *union* the box with the current selection, and **Ctrl** (⌘) with
it to *subtract* the box from the current selection; a marquee with neither
replaces.  A left-to-right marquee is a *window* (only elements fully inside
the box); a right-to-left marquee is a *crossing* (everything the box touches).
The ``select_orbit`` preset offers the explicit Select / Orbit arrangement, in
which a drag marquee-selects instead of orbiting.  The viewport selection can
be read back as a ``Selection`` (``MainWindow.current_selection()``) for a
workflow step.

**Right-clicking** the viewport opens a context menu: **Copy selection** puts the
selection on the clipboard as a selection expression (`type=Frame …`), **Mass /
weight of selection…** reports the selected elements' self-weight, **Hide
selected** / **Isolate selected** / **Show all** dig into a crowded model, and —
on a results view, with a member or node under the cursor — **Report end
forces…** / **Report displacements…** open that object's results table
([Reporting an object's results](#33-reporting-an-objects-results)).  The
menu appears only when the right button is *not* the selecting button — under the
`right_click` preset the right button still selects, and the menu is not shown.

**Right-clicking a Model Tree row** opens a second context menu.  On a **group
row** (Materials, Sections, Stories, Frame Elements, Area Elements) it offers a
checkable **Colour by …** menu — Material, Section, Story and Nearest Story
(only the fields the displayed model can resolve are listed) — which recolours
every drawn element by that attribute in place of the default section colouring.
On an **entity row** it offers **Hide** / **Isolate** / **Show all** (the same
digging actions as the viewport menu, scoped to what that row names) and
selection arithmetic — **Add to selection**, **Remove from selection**,
**Invert in selection** — against the current viewport selection.

**Colour by Story** follows the ETABS convention: an element belongs to the
storey at its **top**, so a column is named for the storey above it (its own
top level).  **Colour by Nearest Story** instead assigns the storey nearest the
element's mid-height Z.  An element whose field cannot be resolved is drawn
grey.

## 8. Display toggles

| Control | State |
|---|---|
| **View ▸ Display ▸ Show nodes** | Live — show or hide the node markers |
| **View ▸ Display ▸ Show beams** | Live — show or hide frame elements |
| **View ▸ Display ▸ Extruded shapes** | Live — draw each frame as an extruded solid (its cross-section swept along the member) instead of a thin line; off by default.  The detail level (`plates` or `solid`) is a display setting |
| **View ▸ Display ▸ Show shells** | Live — show or hide area elements |
| **View ▸ Display ▸ Show links** | Live — show or hide link (connection / isolator / damper) elements, drawn as oriented boxes sized from their directional stiffnesses (a length link spans its joints, with its box capped at 10 % of its own length — 5 % half-extent — so a very tall building doesn't blow it up; a zero-length link is a short box bigger than a node) |
| **View ▸ Display ▸ Show springs** | Live — show or hide soil/foundation support springs, drawn as support glyphs (a coil, or an oriented box via `spring_style`) sized from their directional stiffnesses |
| **View ▸ Display ▸ Show restraints** | Live — support symbols at restrained nodes (style via the **Support** selector) |
| **View ▸ Display ▸ Clear highlights** | Live — drop the selection highlight |
| **View ▸ Display ▸ Show element labels** | Not yet — nothing draws labels, so the toggle waits for that renderer ([P23](_pending_work.md)) |
| **View ▸ Display ▸ Show loads** | Live — draws the **Load** source's glyphs (rectangular/trapezoidal flags for line loads, arrows for point loads, a grid of arrows or a one-sided extrusion flag for area pressures), scaled by **Loads %**; the **Area** selector picks the area-glyph style.  Glyphs draw only on the elements they act on, so **Show beams/shells/nodes** hide them with their hosts |
| **View ▸ Display ▸ Colour area loads** | Live — recolours the area elements themselves by their shell-face pressure (diverging scale with a colour bar), tied to **Show shells**; the exact value is in the Inspector when the element is selected |
| **View ▸ Display ▸ Show load values** | Live — annotates each applied-load glyph with its magnitude and unit (a force for point loads, an intensity for line loads, a pressure for area loads); shows only while **Show loads** is on, off by default |
| **View ▸ Display ▸ Show force diagrams** | Live — the same toggle as **Results ▸ Force diagrams**, kept in lockstep |

### 8.1 Display quality

The results controls (Deformed shape + **Deform %**, Force diagrams + **Flags %** + the Force selector) and two display-quality knobs sit in the **Config** dialog (the gear button on the View toolbar).  The dialog's **top row** is the **Language** selector — marked with a small **globe** icon, offering English, Español, العربية, 繁體中文（香港）and 简体中文（大陆）— which re-renders the whole interface live and is remembered as the `display.language` setting.  The menu/toolbar **labels, their hover tooltips, the dock titles and the dialog's own labels** are all localised:

| Knob | What it does | Default |
|---|---|---|
| **Shells** | Opacity of area elements.  Applied in place, so turning it stays interactive; frame lines are untouched | `0.70` |
| **Shrink** | Draw every element at this fraction of its true size, centred, which opens up the joints (SAP2000's *shrink elements*) | `1.00` — off |

Both are *display* transforms: the model, the selection and any results are
unaffected, and a value set here is kept while you switch views.  Shrink
re-draws the model in place, keeping the camera and the tree selection.

### 8.2 Supports

**View ▸ Display ▸ Show restraints** draws a support symbol at every restrained
node; the **Support** selector in the Config dialog picks the style:

- **Block** (default) — one glyph per restrained DOF: a plate for each
  restrained translation (U1/U2/U3) and a larger disc for each restrained
  rotation (R1/R2/R3).  Correct for any set.
- **Arrow** — the earlier look: an arrow pointing at the joint for each
  restrained translation and a curl for each restrained rotation.
- **Standard** — the textbook symbols: a hatched ground band for a fixed base,
  a pin triangle for `[1,1,1,0,0,0]`, and a roller (triangle on two circles)
  for a single restrained translation.

Symbols scale with the model and need no setup; turning the toggle off hides
them.

A **restrained node is itself drawn green and a little larger** than a free one,
so a model's supports read at a glance without counting glyphs.  The green marker
is deliberately smaller than the blue selection sphere, and a different colour, so
"restrained" and "selected" are never confused.

Selecting a **node** also reports its support conditions in the Inspector:

| Property | Value |
|---|---|
| Restraints | `Fixed (U1 U2 U3 R1 R2 R3)`, `Pinned (U1 U2 U3)`, or just `U2 U3` for an unconventional set |
| Constraint | the joint constraint assigned to the node, e.g. `D1 (DIAPHRAGM)` |

Only rows with something to say appear, and a results archive — which carries no
restraints — adds none.

Selecting a **frame or area** reports, beyond its own fields, its assignment and
group memberships (a node reports groups too):

| Property | Value |
|---|---|
| Section | the assigned section, e.g. `UB300 (I/Wide Flange)` |
| Material | that section's material, e.g. `Steel` |
| Groups | the groups the element belongs to, comma-joined |

These are looked up from the model at click time (see `history/_done_log.md`
for why this is a scan, not a pre-built index).



The toggles are re-checked whenever a model is displayed, so what the menu says
always matches what is on screen.

## 9. Preprocessing (split and mesh)

Opening a file shows the model as it was drawn.  One Model-menu action —
**Mesh…** — runs the package's Preprocessor over it and swaps the display for the
prepared topology.  It is a **preset over a recipe**: the dialog writes the step
it stands for into the Recipe dock and then runs the recipe, so one click still
prepares the model while the work it performed becomes visible and editable —
see [Workflows (recipes)](#10-workflows-recipes).

| Action | What it does |
|---|---|
| **Model ▸ Mesh…** | Composes the `mesh` step in a dialog — split members at joints (`split_elements`), create shell elements for areas (`create_shells`), split slabs at walls — and runs it on OK |

Both run on a **worker thread**, so the window keeps repainting, and the Message
Log reports the outcome:

```
Preprocessed: 4 frame elements (2 split sub-elements, 1 superseded parents), 0 area elements.
```

Splitting is **opt-in per element in the model itself**: it happens where the
SAP2000 auto-mesh flags (`AtJoints`, `AtFrames`) ask for it.  A model that asks
for nothing is reported as *"no element requested splitting"* — that is a
result, not a failure.

Whenever a member is split, the original is kept (flagged `inactive`, carrying
its `child_ids`) and each sub-element records its `parent_id`, so the whole
hierarchy is browsable: the sub-elements are rows of their own in the Model Tree
and the Inspector shows the parent/child fields.  Each run also registers its
result as a **view** ([DataViews](#3-dataviews)), so the members as drawn and the
analysis-ready sub-elements are one click apart.  Preprocessing does not move the
camera.

The actions are enabled only while a **parsed** model is loaded.  The
Preprocessor consumes a `SAPModelData` and returns a `MeshModel`, so every run
starts again from the file's own model rather than from an already-split one.

## 10. Workflows (recipes)

A **recipe** is the sequence of operations a model is put through — mesh it,
soften a section, solve the cases, reduce the combinations — held as data rather
than buried in a handler.  The **Recipe** dock at the bottom of the window shows
it as an ordered list of **steps**.

Each step is a *verb* applied to a *selection*, with its own parameters:

| Verb | What it does |
|---|---|
| `scale_sections` | Scales a selection's section stiffness **in place** — the masonry "soften the wall" option, keeping the elements, their loads and their mass |
| `mesh` | Splits frames and meshes areas into shells.  Areas matching the step's selection are held back as **loads-only**: no shell element is created, and their loads become edge loads on the supporting frames |
| `run_static` | Solves the model's static load cases |
| `combine` | Reduces the solved cases into load combinations |

The panel offers **Add** (a menu of verbs), **Remove**, **Up / Down** to reorder,
and a one-line summary of the selected step.  Double-clicking a step, or the
**Edit step…** button, opens a **Step dialog** — the same shape as
**Analysis ▸ Static** — with the step's **selection** (the same expression language
as a derived view, e.g. `section=brick wall type=Area`, with a `…` button that
opens the selection composer) and a **parameter form built from the verb's own
declaration**, so the form cannot drift from what the verb accepts.  **Add**
opens the same dialog pre-filled for the chosen verb.  A `dict`-typed parameter
whose verb declares a *manifest* — today `run_static`'s **config**, the OpenSees
builder overrides — renders as a **collapsible Configuration** group (one widget
per option, its help as a hover tooltip, in a height-capped scroll area, closed
by default), not a raw literal; a step's parameters are emitted only when they
differ from their declared default, so the builder applies its own.  Tick
**Optional** when a step's failure should be logged and the run continue instead
of stopping.

Right-click a step in the list and choose **Help** to open a read-only dialog for
that step's verb: its `StepSpec.help`, every parameter's name / type / default /
choices / help, its `needs` prerequisite, and clickable **Documentation** /
**Citations** links (the verb's `docs` pages and paper DOIs) — all rendered from
the Qt-free `STEP_SPECS`, so the dialog cannot drift from what the verb accepts.  **Copy
command** puts the step's command-string spelling (`mesh create_shells=true`) on
the clipboard, and **Copy as Python** a one-step `RECIPE` literal.  The same
**Configuration (optional)** group appears at the foot of the **Analysis ▸ Static**
dialog.

The **Add** menu lists every verb the registry declares — beyond the four in the
table above, the three model checks, the `capacity.*` checks, `mesh_checks` and
`chart`.  A recipe's solved cases and combinations **are** registered as result
views, its checks as a check-table view, and its `chart` step as an embedded
figure.  The `chart` kinds — storey displacements/forces, response spectra,
pushover, modal, CSM and **IDA** (peak drift vs `Sa(T1, 5 %)/g`) — each render
as an embedded figure.  **Recipe ▸ Command…** (`Ctrl+K`) opens the command
palette: a command string compiles into a step and is inserted into the recipe
(see [Workflow Command Palette](workflow_palette.md)).

**Recipe ▸ Run recipe** (`Ctrl+Shift+R`) runs the steps in order on a worker
thread, registering a prepared model as a geometry view, reporting each step in
the Message Log, and registering each solved case — a static case or a load
combination — as a **result view**.  Nothing is written to disk: the views read
the run's in-memory archive through the same `ResultsRepository` an opened `.npz`
is served from.

> **Which one to use.**  **Analysis ▸ Static** solves a case set against the model
> as currently displayed, and is the quicker route once the model's *preparation*
> is settled.  Use a **recipe** when the preparation is itself part of the answer:
> it records the mesh, the loads-only selection and the section changes *beside*
> the solve, so the whole workflow is visible, saveable and replayable rather
> than living in your memory of which menu items you clicked.  Both register
> their cases as views.

**Analysis ▸ Analysis wizard…** guides the modal-dependent chain in one dialog:
it lists Modal analysis → Response spectrum → Pushover → Nonlinear time-history
→ IDA, greying each analysis until its precursors are satisfied (by the recipe,
or by an earlier tick in the dialog), then appends the chosen steps — modal
first — and runs the recipe once.  The same chain is reachable step-by-step
through the Analysis menu's individual presets.

**Two masonry options, both available and independent.**  `scale_sections`
*keeps* the wall elements and reduces their stiffness, so their weight stays with
them; a `mesh` step whose selection matches the walls *leaves them out* of the
OpenSees model entirely, reassigning their loads to the supporting frames.  The
right one depends on whether the wall should still stiffen the frame a little or
must not enter the stiffness system at all.

**Recipe ▸ Save recipe…** writes the recipe as JSON, **Open recipe…** reads one
back, and **Export as Python…** writes it as a runnable script — so a workflow
built by clicking can be kept, reviewed, diffed and re-run from a terminal.

**Help ▸ Copy model context…** puts a plain-text snapshot of the session on the
clipboard — model provenance, unit system, entity counts, the current selection,
the recipe (as JSON) and the open views — sized to paste into an LLM
conversation or a bug report.

Design notes and the full verb reference:
[`workflow_authoring.md`](workflow_authoring.md).

## 11. Menus at a glance

Live items work today; the rest are present but greyed, each naming the
milestone or backlog item that will wire it — a menu that appears later is more
jarring than a greyed-out one.

| Menu | Live | Greyed |
|---|---|---|
| **File** | Open (`Ctrl+O`), Open results…, Save model…, Save results…, Export S2K…, Quit | Export Tcl, Export screenshot |
| **Edit** | Duplicate view, Edit view selection… | Copy, Preferences |
| **View** | Zoom to fit, Reset view, Single view, Maximise view, Toolbar text, Panels, Camera (Isometric / Top / Front / Side), Display (Show nodes, Show beams, Show shells, Show links, Show springs, Show restraints, Show loads, Colour area loads, Show force diagrams, Clear highlights) | Show element labels, Reset layout |
| **Model** | Mesh… (composes a `mesh` step in a dialog and runs it on OK), Combinations (Edit… / Open… / Save…), Name selection… | Units |
| **Analysis** | Static (`Ctrl+R`), Modal analysis, Response spectrum, Seismic inputs… (*Linear*); Pushover, Nonlinear time-history…, IDA… (*Nonlinear*); Analysis wizard…, Stop | — |
| **Recipe** | Run recipe (`Ctrl+Shift+R`), Open recipe…, Save recipe…, Export as Python…, Import script…, Command… (`Ctrl+K`), Clear recipe | — |
| **Results** | Deformed shape (+ Deform %), Force diagrams (+ Force selector + Flags %), Shell results (+ Shell selector), Animate deformed shape, Clear results | Storey response, Pushover curve |
| **Help** | Documentation, Modeling guidance, Benchmark register, LLM guide, Source repository, Copy model context…, About | — |
| Toolbars | Main: Open, Open project, Open example, Save project, Save results, Run, Stop, Mesh — icon-only by default (View ▸ Toolbar text toggles text) | Save results (until a result is shown), Export Tcl |
| View toolbar | Zoom to fit, Reset view, Cycle orientation, Single/Quad, the Visibility drop-down, the decoration radio buttons (Centreline / Extrusions / Loads / 1D force / 2D force / Deformed / Animated), Maximise view, the Config gear (scales, quantities, load source, styles) | Show labels |

## 12. Application identity

The window title, the About box and Qt's own naming read **FEA Toolkit**
(`gui/app.py` → `APP_NAME`), and on macOS the Application menu's *About* /
*Hide* / *Quit* items are retitled accordingly at launch.

The application's mission statement (`gui/app.py` → `APP_MISSION`, composed
from `APP_WHAT` + `APP_WHY`) is:

> **What** — a study and teaching desktop app that imports CSi structural
> models, shows their geometry, loading and results in 3-D, runs linear, modal,
> response-spectrum, pushover and nonlinear time-history analyses through
> OpenSees, and checks member and wall capacities against named code clauses.
>
> **Why** — the model and its results can be explored interactively (rotated,
> queried and inspected in the GUI) or taken away as a readable command, an
> exportable script and a replayable animation, so a learner can see the load
> path, the governing check and the clause behind each answer.

It is shown in the **Help ▸ About** box alongside the version.  Design grows
script-first: the toolkit *checks* design (capacity vs. demand, clause-cited)
rather than auto-sizes; a new check arrives as a `capacity/` module plus a verb
in `STEP_SPECS`, and a script becomes part of the library through
`Recipe.to_python()` / `from_python()`.

The **bold menu-bar label, the Dock entry and the Cmd-Tab name still say
`Python`**, because macOS paints those from the interpreter's framework bundle
and no runtime Qt or Python call changes that.  A self-contained bundle that
drives a *separately installed* OpenSees is the recorded route
([P22](_pending_work.md)); the probe evidence is in
[Development Notes](dev_notes.md).

## 13. What is still missing

*(Verified against commit `8083ce10`, 2026-11-15: the rows that listed load
glyphs, shell (area) results and the `check` / `chart` verbs as missing have
been removed — those features are documented above under [Display
toggles](#8-display-toggles), [Menus at a glance](#11-menus-at-a-glance) and
[Workflows (recipes)](#10-workflows-recipes).)*

| Missing | Effect today |
|---|---|
| Modal / spectrum / pushover analyses (milestone 5, the rest) | The three menu entries are wired as recipe presets and run, but the underlying analyses are not yet reliable — modal analysis starts and then fails to complete |
| Nonlinear time-history result visualisation | **Analysis ▸ Nonlinear time-history** runs **only with OpenSeesPy in-process** (the out-of-process runner does not support this verb); its peak quantities are summarised as a table view and its transient history is animated in the viewport (**Results ▸ Animate** steps through the record) |
| Storey-response / pushover-curve menu plots (milestone 7) | The **Results ▸ Storey response** / **Pushover curve** menu items are still greyed; the same plots render as embedded figures from a recipe's `chart` step |
| Window-layout persistence (milestone 8) | The mouse policy and the display-quality knobs **are** remembered (see the settings file above); dock positions and window geometry are not |
| Element labels and the Property Tree ([P23](_pending_work.md)) | Both still greyed.  The Property Tree is repurposed as a Quantities/Takeoff panel (aggregated weights by material/section/group), superseding the earlier "list sections/materials/loads/cases" idea, which the Model Tree already covers.  The explicit interaction modes (Select / Orbit + marquee) landed with milestone 4 |

## 14. Troubleshooting

**Clicking in the viewport does nothing.**  The click has to land *on*
geometry: a left-*drag* (further than `drag_threshold_px`) belongs to the
camera and a click on empty space deliberately clears the selection.  If
clicking still feels unforgiving, raise `pick_tolerance` (say `0.016`); if
neighbouring members steal clicks, lower it.  Decoration — highlights, labels,
force flags — is deliberately **not** pickable, so clicking a highlighted member
selects the member underneath it.

**Selection uses the wrong button.**  The first lines of the Message Log state
the policy in force; a `preset` of `right_click` (or a `pick_button`) in the
settings file moves selection to the other button.

**The settings file seems to be ignored.**  Unrecognised keys, invalid values
and malformed JSON are reported in the Message Log together with the file path
— look there first.

**The model shows fewer elements than expected.**  Members that were split are
displayed as their sub-elements.  Switch to the **Unprocessed** view to see the
members exactly as drawn in SAP2000; a model that was never preprocessed already
shows them that way.

**Preprocessing reports no change.**  Splitting happens only where the model asks
for it — the SAP2000 auto-mesh flags (`AtJoints`, `AtFrames`) — and meshing needs
area elements.  The Message Log says *"no element requested splitting"* when the
model asks for none.

## 15. For contributors

* The `gui` subpackage is imported lazily and must not import Qt at package
  import time: `gui/views/__init__.py` and `gui/models/__init__.py` re-export
  their Qt classes through PEP 562 `__getattr__` for exactly this reason, and
  `tests/test_lazy_imports.py` pins it.
* Nothing expensive runs on the GUI thread: `gui/controllers/worker.py`
  (`TaskWorker`) is the one worker, and cancellation is **cooperative** — an
  atomic `preprocess_model` call cannot be interrupted mid-call, so a cancel only
  takes effect at the next task boundary.
* Qt tests carry the `needs_gui` marker (skipped without the `[gui]` extra) and
  run head-less under `QT_QPA_PLATFORM=offscreen`.  Picking itself cannot run
  there — the offscreen platform has no GL context — so its tests use a plain
  off-screen `pv.Plotter`.
* The platform facts worth knowing before touching the viewport — what PyVista's
  pickers actually return, why the gesture comes from Qt events rather than VTK
  observers, the logical-versus-device pixel conversion and the calibrated pick
  tolerance — are written up in [Development Notes](dev_notes.md).

### 15.1 Editing the toolbar icons

The toolbar icons are 24 × 24 px SVGs in `src/fea_toolkit/gui/icons/`, mapped
from stable keys in `fea_toolkit.gui.icons.FILES` and resolved at runtime with
`importlib.resources.files(...)`.  There is no compiled `.qrc` resource and no
cache, so an edited SVG is picked up on the next launch (with an editable
`pip install -e .`):

* **Restyle an existing icon** — overwrite the `.svg` **keeping the filename**
  (e.g. `open.svg`); no code change is needed.
* **Add a new icon** — drop in a new `something.svg`, add a `FILES` entry in
  `gui/icons/__init__.py`, and reference the new key from `gui/main_window.py`
  where the toolbar action/control is built.
* **Non-editable installs** — `pip install .` and the Nuitka-built `fea-gui`
  binary copy/bake the SVGs at build time, so editing source files then needs a
  reinstall/rebuild (`--include-package-data=fea_toolkit.gui` for Nuitka).
* The SVGs are dark strokes on a transparent background (a light toolbar is
  assumed); a dark theme would need a second tinted set or `QIcon` mode
  recolouring.  Authoring guidance (Inkscape, viewBox, stroke widths) lives in
  [gui_roadmap.md](gui_roadmap.md) §1.3, and the `test_gui_toolbar.py`
  `test_every_packaged_icon_loads` test guards that each packaged icon still
  loads.
