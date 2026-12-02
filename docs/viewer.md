---
title: "Visualisation Toolkit"
description: "PyVista-based 3D viewer, backend-agnostic renderer, interactive browser viewer, and HTML export."
status: "complete"
tags: [visualisation, pyvista, viewer, html-export, interactive]
category: [export-viz]
related: [results_schema.md, rhino_export.md, report_generation.md]
---
# Visualisation toolkit

The ``fea_toolkit.plotting`` package provides two complementary
visualisation stacks:

| Stack | Backend | Purpose |
|---|---|---|
| **``ModelViewer``** | PyVista (pluggable) | Backend‑agnostic 3D model viewer — show model, overlay deformed shape / force flags, highlight elements, annotate. |
| **Standalone 3D plots** (unified) | PyVista | Direct‑call 3D plots — mesh, deformed shape, mode shapes, force/moment diagrams. |
| **Standalone 2D plots** (`plot_*`) | Matplotlib | Elevation‑based force diagrams, pushover capacity curves, ADRS spectra. |
| **Interactive viewer** (`plot_interactive_viewer`) | PyVista + widgets | Widget‑driven viewer with radio buttons, combo selector, click‑to‑inspect elements. |
| **NPZ standalone** (`plot_force_diagram`) | PyVista / Matplotlib | Plot from a saved ``.npz`` file without needing the original builder. |

---

## Quick reference

| Function | Backend | What it shows | Best for |
|---|---|---|---|
| `ModelViewer(builder, collapse_to_parents=True).show_model()` | PyVista | 3D model with unsplit parent elements | Viewing original SAP2000 geometry |
| `plot_mesh(source, collapse_to_parents=True)` | PyVista | 3D mesh with children collapsed to parents | Seeing engineer‑drawn elements instead of solver‑split ones |
| `compare_meshes(a, b, collapse_to_parents=True)` | PyVista | Side‑by‑side comparison with collapsed parents | Comparing unsplit variants |
| `ModelViewer(...).overlay_deformed()` | PyVista | Deformed shape overlay | Static / modal / RS displacement results |
| `ModelViewer(...).overlay_forces()` | PyVista | Force/moment flag diagram | Static element forces |
| `ModelViewer(...).highlight_elements()` | PyVista | Highlighted elements | Marking braces, issues, discussion topics |
| `ModelViewer(...).annotate()` | PyVista | Text annotation | Labelling features |
| `plot_mesh(source)` | PyVista | 3D mesh from builder **or** NPZ dict | Unified mesh viewing |
| `plot_deformed_displacement_3d(source, disp)` | PyVista | Displaced shape with node colouring and value labels — unified replacement | Static / RS / modal displacement |
| `plot_mode_animation(source, shapes, mode)` | PyVista | Mode shape animation from builder **or** NPZ | Unified modal viz |
| `plot_force_diagram(source, forces)` | PyVista/Matplotlib | Unified 2D/3D force/moment diagram from builder, dict **or** NPZ | Unified force viz |
| `plot_pushover_curve(results)` | Matplotlib | Capacity curve | Pushover summary |
| `plot_pushover_curve_enhanced(results)` | Matplotlib | Capacity curve + stiffness lines | Detailed pushover review |
| `plot_capacity_spectrum(adrs, spec, pt)` | Matplotlib | ADRS format capacity + demand + performance point | CSM (ATC‑40) |
| `plot_interactive_viewer(builder, forces)` | PyVista + widgets | Full interactive viewer | Exploration, demos |
| `plot_force_diagram(path)` | Matplotlib/PyVista | 2D/3D force from saved NPZ | Post‑hoc analysis |
| `compare_meshes(a, b, collapse_to_parents=True)` | PyVista | Side‑by‑side mesh comparison with collapsed parents | Model diffing (unsplit) |
| `plot_building_views(md)` | PyVista | Four‑view layout (plan, elevation, 3D, section‑coloured) | Model overview, reports |
| `plot_model_comparison(md, labels)` | PyVista | Top‑down comparison of two model variants | Design iterations, mesh variants |

---

## 1. ``ModelViewer`` — backend‑agnostic 3D viewer

The :class:`~fea_toolkit.plotting.viewer.ModelViewer` provides a
backend‑agnostic 3D viewer for structural models and analysis results.
It is designed for both interactive exploration and **LLM-assisted
discussions** — you (or an AI assistant) can call it to display a model,
overlay results, highlight problem areas, and annotate specific elements.

### 1.1 Source types and the ``collapse_to_parents`` option

``ModelViewer`` and all unified plot functions (``plot_mesh``, ``compare_meshes``,
``plot_deformed_displacement_3d``, ``plot_mode_animation``, ``plot_force_diagram``)
accept three source types:

1. **``SAPModelData``** — raw importer output, before any preprocessing.
   Shows the geometry exactly as parsed from SAP2000.
2. **``AnalysisBuilder``** or **``MeshModel``** — post‑split topology.
   By default shows split children (solver‑ready elements).
3. **NPZ dict** — serialised results from a unified ``.npz`` file.

When ``collapse_to_parents=True``, split children are replaced by their
original unsplit parent elements.  The displayed geometry then matches what
the engineer drew in SAP2000 (one beam per bay, one column per storey),
while the underlying analysis still uses the solver‑ready split mesh.  Only
the **roots** are drawn: an intermediate level produced by a *second* split
pass (an inactive element that itself has a parent) is skipped, so a
twice-split member collapses to one original member rather than a stack of
parents.

Applied loads collapse the same way: the Preprocessor retains the **authored**
load (keyed to the parent, flagged ``inactive``) alongside the redistributed
child loads, each child carrying ``parent_load_id`` back to its source.  A
collapsed view therefore draws the authored load on the parent (a single flag
on the unsplit member, one pressure face on the unsplit panel), while the
default view draws the redistributed children.  The colour-fill works in both
modes because ``area_load_values`` keys both the panel id and its leaves.

This works for all three source types:

- **Builder / MeshModel**: inactive parent elements are read directly from
  the model's ``frame_elements`` / ``area_elements`` dicts.
- **NPZ**: parent endpoints are stored in new ``frame_parent_node_*`` arrays
  (see ``docs/results_schema.md``).
- **SAPModelData**: the data is inherently unsplit — ``collapse_to_parents``
  is a no‑op (no splitting has occurred).

### 1.2 Quick start

```python
from fea_toolkit.plotting import ModelViewer

# From a built AnalysisBuilder
viewer = ModelViewer(builder)
viewer.show_model(show_nodes=True, color_by_section=True)
viewer.show()

# Or from raw model data (no builder needed)
viewer = ModelViewer(model_data=md)
viewer.show_model()
viewer.show()

# Or from a MeshModel directly (post-split topology, no builder)
viewer = ModelViewer(mesh_model=mm)
viewer.show_model()
viewer.show()
```

### 1.3 Constructor

```python
ModelViewer(builder=None, model_data=None, mesh_model=None, backend="pyvista", **kwargs)
```

| Argument | Default | Description |
|---|---|---|
| `builder` | `None` | An :class:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder` that has been built. Uses split elements if available. |
| `model_data` | `None` | A :class:`~fea_toolkit.model.sap_data.SAPModelData`. Ignored if *builder* is given. |
| `mesh_model` | `None` | A :class:`~fea_toolkit.model.mesh_model.MeshModel`. Ignored if *builder* or *model_data* given. Post-split topology — sufficient for ``show_model()`` without a builder. Results overlays warn and return early. |
| `backend` | `"pyvista"` | Render backend name. Currently supports ``"pyvista"``. |
| `**kwargs` | — | Passed to the backend constructor (e.g. ``off_screen=True``). |

### 1.4 Model display

```python
viewer.show_model(show_nodes=True, show_shells=True, show_links=True,
                  show_springs=True, spring_style="coil",
                  color_by_section=True, opacity=1.0, node_size=0.02,
                  shrink=1.0, shell_opacity=None, show_restraints=True,
                  show_loads=False, load_factors=None, load_scale=0.05,
                  load_area_style="arrows", load_arrows_per_shell=9,
                  show_load_colours=False, show_load_values=False)
```

Draws the structural model — frame elements as coloured lines, shell
elements as polygon faces (**quads stay quads**, so no fan diagonal is drawn
across a slab; triangles stay triangles and only 5+ sided elements are fanned),
link (connection / isolator) elements as oriented boxes, and nodes as points.
Elements are coloured by section name by default (links by their assigned
property name).

Three display options are available, all applied while drawing so the model
itself is never modified:

* ``shrink`` draws every element at that fraction of its true size, centred on
  its true position — SAP2000's *shrink elements*, which opens up the joints so
  they can be seen and picked (``0.9`` leaves a 5 % gap at each end of a member,
  and a 10 % margin inside a slab).  Highlights are shrunk with the model they
  mark, or they would stick out past it.
* ``shell_opacity`` sets area-element opacity **alone**.  ``None`` (the default)
  falls back to ``opacity``, keeping the single-knob behaviour; passing a value
  lets a slab go translucent while the frame lines stay crisp.
* ``show_restraints`` draws a support symbol at every restrained node, sized to
  the model.  ``restraint_style`` picks the look: ``"block"`` (the default — a
  plate per translation, a disc per rotation), ``"arrow"`` (an arrow per
  translation, a curl per rotation), or ``"standard"`` (the textbook
  fixed/pin/roller symbols).  See :mod:`fea_toolkit.plotting.restraint_glyphs`.
* ``show_links`` draws each link element as an oriented box.  A length link is a
  box swept between its two joints; a zero-length (grounded or coincident) link
  is a short box centred on its node, bigger than a node marker.  The box's
  cross-section is sized from the link's transverse directional stiffnesses
  (compressed with ``log1p``, floored at a quarter of the stiffest direction and
  at twice the node size) and oriented along its local axes — see
  :mod:`fea_toolkit.model.link_display`.  For a length link the box is additionally
  capped at ``LINK_LENGTH_FRACTION`` (5 %) of the link's own span per
  half-extent, so the size tracks the *element* rather than the whole model (a
  725 m tower no longer draws a 20 mm rod link as a tens-of-metres box).
  A fully-rigid link (all six DOFs ``Fixed``) draws as a thin "rigid tie"
  instead.
* ``show_springs`` draws each soil/foundation support spring as a support glyph
  sized from its directional stiffnesses.  ``spring_style`` picks ``"coil"`` (a
  coiled spring, the default) or ``"box"`` (an oriented cuboid) — see
  `docs/soil_springs.md`.
* ``show_loads`` draws applied-load glyphs — a **rectangular flag** for a uniform
  distributed load, a **trapezoidal flag** for a linear/trapezoidal one (read
  as-authored, before the builder decomposes them), an **arrow** for joint and
  frame point loads, and a **grid of arrows** over the face (or a one-sided
  **extrusion flag**, via ``load_area_style``) for an area pressure.
  ``load_factors`` is an optional ``{pattern: factor}`` map
  narrowing and scaling which loads are drawn — pass a
  :class:`~fea_toolkit.model.load_glyphs.LoadSource`'s ``patterns`` (from
  :func:`~fea_toolkit.model.load_glyphs.list_load_sources`) to show one pattern,
  static case or combination; ``None`` draws every load at factor 1.0.
  ``load_scale`` is the fraction of the model diagonal a peak load value is drawn
  at; the peak *intensity* of line loads, the peak *force* of point loads and the
  peak *pressure* of area loads are each normalised to that length, so every kind
  stays legible together.  ``load_arrows_per_shell`` sets how many arrows cover
  each area face.  Off by default — the glyphs are dense.  A glyph only draws
  when its host element (frame, area or node) is drawn, so hiding a beam or
  slab also hides the loads applied to it.  See
  :mod:`fea_toolkit.model.load_glyphs`.
* ``show_load_colours`` recolours the area elements themselves by their
  shell-face pressure (the diverging warm/cool scale with a scalar bar) instead
  of by section — there is no separate overlay, so the colour-fill shows and
  hides with the shells.  A value can be read back from the colour bar or,
  exactly, from the GUI's Inspector
  (:func:`fea_toolkit.model.load_queries.load_rows`).
* ``show_load_values`` annotates each applied-load glyph with its magnitude and
  unit — a point load is a force, a line load an intensity (force per length,
  or moment per length for a distributed moment), an area load a pressure
  (force per area) — at the glyph's peak/anchored position.  Only draws while
  ``show_loads`` is on; off by default (the glyphs are dense).

Change the opacity live, without re-drawing:

```python
viewer.set_shell_opacity(0.7)   # in place — an actor property, not geometry
```

### 1.5 Results overlay

```python
viewer.overlay_deformed(displacements=None, scale=1.0,
                        color=(0.3, 0.6, 1.0))
```

Overlays the deformed shape.  If *displacements* is ``None``, reads
``nodal_displacements`` from the builder's cached static results
(populated by ``run_static_analysis()``); otherwise pass
``{node_id: (dx, dy, dz)}``.

Both **frames and shells** deform: frame centrelines and shell faces are
displaced by the nodes they sit on, so a slab bends with the frame it is
attached to.  A shell-only model (a slab with no frames) is auto-scaled from
its own vertices.

```python
viewer.overlay_forces(elem_forces=None, quantity="Mz",
                      use_local=True, scale_factor=None)
```

Overlays force/moment flag diagrams.  Quantities: ``'Mz'``, ``'My'``,
``'Mx'``, ``'Fx'``, ``'Fz'``, ``'Fy'``.  Auto-scales flags to ~10 %
of the model diagonal.

The flag diagram is a **local-quantity** visualisation — geometry is
extruded in the member's local transverse direction — so the driving
values must be local components:

* If *elem_forces* is ``None`` and the viewer was built from a builder,
  the forces are read via ``builder.extract_static_element_forces()``
  (run ``run_static_analysis()`` first).
* Otherwise pass a dict.  Two shapes are accepted:

  * ``{elem_id: {"mz_i_local": v_i, "mz_j_local": v_j}}`` — keyed by SAP
    element id or OpenSees tag, using ``{q}_i`` / ``{q}_j`` keys;
  * the tag-keyed, upper-case form returned by
    ``builder.extract_static_element_forces()``, e.g.
    ``{1: {"Mz": v_i, "Mz_j": v_j, ...}}``.

``use_local=False`` reads the base (non-``_local``) keys; since the flag
plane is local, global components are only geometrically consistent when
the global and local axes coincide (e.g. planar frames), and a
``UserWarning`` is emitted.

### 1.6 Highlighting

```python
viewer.highlight_elements(
    frame_ids=["1", "5", "12"],      # frame element IDs
    area_ids=None,                     # area element IDs
    color=(1.0, 0.0, 0.0),            # RGB 0..1
    label="Buckled braces",            # optional text label
    radius=0.03,                       # tube radius
)

viewer.highlight_nodes(
    node_ids=["10", "47"],
    color=(0.0, 1.0, 0.0),
    label="High displacement",
)
```

### 1.7 Annotation

```python
viewer.annotate(
    text="Check this joint",
    node_id="5",                       # attach to a node
    # or use explicit position:
    # position=np.array([10.0, 0.0, 5.0]),
    color=(1.0, 1.0, 0.0),
    font_size=14,
)
```

### 1.8 Output

```python
viewer.show()                          # open interactive window
viewer.screenshot("view.png")          # save image
viewer.export_html("view.html")        # save interactive HTML
viewer.clear()                         # remove all actors
```

The following display, overlay, highlight, and annotation methods
return ``self`` for chaining:

* ``show_model()``
* ``overlay_deformed()``
* ``overlay_forces()``
* ``highlight_elements()``
* ``highlight_nodes()``
* ``annotate()``

```python
viewer.show_model().highlight_elements(["1"], label="Issue").show()
```

Methods that open, export, or clear the plot (``show()``, ``screenshot()``,
``export_html()``, ``clear()``) do **not** return ``self`` and terminate
the chain.

### 1.9 Backend architecture

```
ModelViewer (backend-agnostic)
    │
    ├── extracts geometry from builder / model data
    │   into FrameGeom, ShellGeom, NodeGeom
    │
    └── delegates rendering to a RenderBackend
            │
            ├── PyVistaRenderer   ← macOS, Linux, Windows
            └── RhinoRenderer     ← planned (Windows + Rhino 8)
```

To add a new backend, implement :class:`~fea_toolkit.plotting.renderers.base.RenderBackend`
and register it in ``viewer._resolve_backend()``.

---

## 2. Standalone 3D plots (PyVista)

These are direct‑call functions in :mod:`fea_toolkit.plotting.viz` that
create a PyVista window (or return a plotter for Jupyter) for a specific
result type.  All accept a ``notebook=True`` keyword for Jupyter.
``plot_deformed_displacement_3d`` accepts ``selection=``, which *restricts*
the elements drawn; ``plot_mesh`` accepts ``highlight_selection=``, which
**overdraws** what a ``Selection`` matches without hiding anything.

### 2.1 3D model view

```python
from fea_toolkit.plotting import plot_mesh
from fea_toolkit.model.selection import Selection

sel = Selection(element_types=["Frame"], sections=["2xR3"])   # or ['Node'], ...

plot_mesh(
    builder,
    show_nodes=True,
    show_node_labels=False,            # show_frame_labels / show_area_labels too
    collapse_to_parents=True,          # unsplit engineer-drawn elements
    node_colors={"298": "#ff2d2d"},    # per-node colour overrides (SAP joint IDs)
    highlight_selection=sel,           # overdraw a Selection: yellow lines / dots
    selection_color="yellow",
    notebook=False,
)
```

``highlight_selection`` **overdraws** (never hides) the elements a
:class:`~fea_toolkit.model.selection.Selection` matches — thick half-opaque
lines over frames, large dots over nodes, translucent faces over areas, tubes
over links, and markers over springs.  Pass
a single ``Selection``, a list of them, or explicit IDs
(``highlight_selection={"frames": ["1"], "nodes": ["5"]}``) for a model-less
NPZ source.  The ``constraints`` criterion — e.g.
``Selection(constraints=["Fix"])`` — selects the joints assigned to a SAP2000
constraint group (BODY / DIAPHRAGM / EQUAL / WELD alike); it needs a
``.s2k``-backed source, since only ``SAPModelData`` carries
``constraint_assignments``.  See also ``--select`` in
``examples/view_model.py``.  A ``NOT``-prefixed clause negates a criterion —
``Selection.from_string("NOT section=2xR3")`` highlights everything *except*
the ``2xR3`` members.

Links and support springs are selectable too: ``type=Link`` / ``link=L1,L2``
name link (connection / isolator) elements, and ``type=Spring`` names the nodes
carrying a support spring (a spring is node-scoped, so it is keyed by its node).
Any id-bearing field accepts the qualified ``Type:Label`` form — ``Frame:1`` /
``Area:2`` / ``Node:3`` / ``Link:L1`` / ``Spring:118`` — the same spelling
groups and hide/isolate use.  See `docs/soil_springs.md` §5.

### 2.2 Deformed shape (unified)

The unified function accepts a **builder**, **AnalysisBuilder**, or **NPZ data dict**
and supports node colouring by displacement magnitude, value labels, and screenshot
export at multiple camera angles.

```python
from fea_toolkit.plotting import plot_deformed_displacement_3d

# From a builder (static analysis)
plot_deformed_displacement_3d(
    builder,
    results,                 # from builder.run_static_analysis()
    scale=10.0,
    shrink=0.05,             # shrink frame lines toward midpoint
    color_nodes=True,        # colour nodes by displacement magnitude
    colormap="plasma",       # colour scheme
    show_labels=True,        # show displacement value labels
    max_labels=10,           # limit to top N nodes
    label_threshold=0.05,    # minimum displacement ratio to label
    label_unit="m",          # unit suffix on labels
    selection=sel,           # optional Selection to restrict elements
)

# From an AnalysisBuilder (v2 pipeline)
plot_deformed_displacement_3d(
    analysis_builder,
    displacements,           # nodal displacement dict
    scale=10.0,
)

# From saved NPZ or HDF5 results
import numpy as np
from fea_toolkit.io.npz_reader import read_results, _get_static_cases

data = read_results("results.npz")   # or "results.h5"

# Reconstruct displacement dict from flat arrays
# (keys like "static/DEAD/node_dx", "static/DEAD/node_dy", "static/DEAD/node_dz")
cases = _get_static_cases(data)
case = cases[0] if cases else None
disp = {}
if case is not None:
    tags = data["node_tag"]
    dx = data.get(f"static/{case}/node_dx", np.zeros(len(tags)))
    dy = data.get(f"static/{case}/node_dy", np.zeros(len(tags)))
    dz = data.get(f"static/{case}/node_dz", np.zeros(len(tags)))
    for i, t in enumerate(tags):
        disp[int(t)] = (float(dx[i]), float(dy[i]), float(dz[i]))

plot_deformed_displacement_3d(
    data,
    disp,
    scale=10.0,
    color_nodes=True,
    show_labels=True,
)
```

### 2.3 RS deformed shape (CQC‑combined)

```python
from fea_toolkit.plotting import plot_deformed_displacement_3d

disp = builder.compute_rs_nodal_displacements(...)
plot_deformed_displacement_3d(builder, disp, scale=10.0)
```

Coloured by displacement magnitude (blue–white–red scale).

### 2.4 Mode shape

```python
from fea_toolkit.plotting import mass_participation_ratios, plot_mode_animation

shapes = builder.extract_mode_shapes(num_modes=6)
pl = plot_mode_animation(
    builder, shapes, mode=0,
    scale=5.0,             # % of model's largest dimension (default 5)
    shrink=0.05,           # gap between frame elements
    periods=modal["periods"],
    # Six-DOF mass participation, read from OpenSees modalProperties()
    participation=mass_participation_ratios(modal["modal_props"]),
    animate=True,
    notebook=True,
)
```

### 2.5 3D force / moment diagram

```python
from fea_toolkit.plotting import plot_force_diagram

plot_force_diagram(
    builder,
    force_data=elem_forces,   # from builder.extract_static_element_forces()
    quantity="Mz",            # Mz, My, Mx, Fx, Fy, Fz
    mode="flag",              # "flag" or "tube"
    dimension="3d",
    window_title="PyVista - tower.s2k",   # render-window caption (3D only)
)
```

``title`` and ``window_title`` are different things: ``title`` is drawn
**inside** the plot (2D axes title / 3D upper-edge text), while
``window_title`` sets the PyVista render window's title bar — used by
``examples/view_model.py`` to stamp the input file's base name on every
window it opens.  ``None`` (the default) keeps PyVista's own title.

---

## 3. Standalone 2D plots (Matplotlib)

These produce publication‑quality 2D figures and return the
``matplotlib.figure.Figure`` so the caller can ``.savefig()`` or
``.show()``.

### 3.1 Force / moment vs elevation

Standalone 2D force-vs-elevation plots are produced from an NPZ results
file via ``plot_force_diagram``:

```python
from fea_toolkit.plotting import plot_force_diagram

fig = plot_force_diagram(
    "results.npz",        # from builder.export_results_to_npz()
    quantity="Mz",        # Fx, Fy, Fz, Mx, My, Mz
    kind="static", dimension="2d",
    use_local=True,       # local or global coordinates
    title="Major-axis moment vs elevation",
)
fig.savefig("moment.png")
```

For CQC‑combined results:

```python
from fea_toolkit.plotting import plot_force_diagram

rs_forces = builder.extract_element_rs_forces(...)
fig = plot_force_diagram(
    rs_forces["element_results"],
    quantity="My_i",
    kind="rs", dimension="2d",
)
```

### 3.2 Pushover capacity curve

```python
from fea_toolkit.plotting import plot_pushover_curve

fig = plot_pushover_curve(pushover_results)
```

Enhanced version with stiffness indicators and design drift marker:

```python
from fea_toolkit.plotting import plot_pushover_curve_enhanced

fig = plot_pushover_curve_enhanced(
    pushover_results,
    design_disp=0.15,     # optional vertical marker (m)
)
```

### 3.3 Capacity spectrum (ADRS)

```python
from fea_toolkit.plotting import plot_capacity_spectrum

adrs = builder.pushover_to_adrs(...)
fig = plot_capacity_spectrum(
    adrs,
    spectrum_periods,      # from design spectrum
    spectrum_accels,
    performance_point=pp,  # optional, from compute_performance_point()
)
```

---

## 4. Interactive widget‑driven viewer

:func:`~fea_toolkit.plotting.interactive_viewer.plot_interactive_viewer`
opens a PyVista window with on‑screen controls for exploring results.

```python
from fea_toolkit.plotting import plot_interactive_viewer

plot_interactive_viewer(
    builder,
    combo_forces={
        "Dead":  forces_dead,
        "Live":  forces_live,
        "Wind":  forces_wind,
        "RS-X":  forces_rs_x,
    },
    combo_results={
        "Dead":  res_dead,
        "Live":  res_live,
        "Wind":  res_wind,
    },
    initial_combo="Dead",
    initial_quantity="Mz",
)
```

### 4.1 Controls

| Widget | Location | Purpose |
|---|---|---|
| **Radio buttons** (x6) | Left side | Switch between Mz / My / Mx / Fz / Fy / Fx |
| **Text slider** | Top centre | Cycle through load combos (Dead → Live → Wind → …) |
| Checkbox 1 | Left (below radios) | Toggle centreline overlay |
| Checkbox 2 | Left | Toggle element labels (tag + section name) |
| Checkbox 3 | Left | Toggle reaction arrows (red = horizontal, green = vertical) |
| **Click on element** | — | Floating overlay: element tag, SAP ID, section, material |
| **Click on flag** | — | Floating overlay: numeric force/moment value with unit |

### 4.2 Data flow

```python
# 1. Run static analyses
forces_dead = builder.extract_static_element_forces()
res_dead    = builder.run_static_analysis()

# 2. Change pattern scales, re-run
forces_wind = builder.extract_static_element_forces()
res_wind    = builder.run_static_analysis(pattern_scales={...})

# 3. Launch viewer
plot_interactive_viewer(
    builder,
    combo_forces={"Dead": forces_dead, "Wind": forces_wind},
    combo_results={"Dead": res_dead, "Wind": res_wind},
)
```

---

## 5. NPZ standalone plots

These functions load a ``.npz`` file created by
:func:`~fea_toolkit.io.npz_writer.write_results_npz`
(or :meth:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder.export_results`)
and produce plots **without** needing the original ``AnalysisBuilder``
or model objects.

```python
from fea_toolkit.plotting import plot_force_diagram

# 2D force vs elevation (Matplotlib)
fig = plot_force_diagram(
    "results.npz",
    quantity="Mz",
    kind="static", dimension="2d",
    use_local=True,
    combo=None,           # combo prefix, or None for primary
)

# 3D force diagram (PyVista)
plot_force_diagram(
    "results.npz",
    quantity="Mz",
    kind="static", dimension="3d",
    mode="flag",          # "flag" or "tube"
    use_local=True,
    combo=None,
)
```

These are particularly useful for:
- Generating views of results exported from a headless / batch run.
- Sharing visualisations with colleagues who don't have the original model.
- Quick post‑processing in a separate script.

---

## 6. LLM decision guide

When you are an AI assistant and the user asks about visualising the
structural model or results, use this guide to choose the right tool.

### 6.1 General principles

**Use `selection` to focus discussion.** All unified 3D functions
that accept a builder source also accept a
``selection=Selection(...)`` keyword.  Pass a ``Selection`` to
isolate critical elements (e.g. braces in a buckling check, columns
in a drift review) or to hide distracting detail.  This works for
mesh viewing, deformed shape, mode animation, and force diagrams.

**Use the unified functions.** The unified entry points — ``plot_mesh``,
``plot_deformed_displacement_3d``, ``plot_mode_animation``, and
``plot_force_diagram`` — each accept a builder, AnalysisBuilder, **or** a
data dict loaded from a results file (NPZ/HDF5); ``plot_force_diagram``
additionally dispatches 2D-vs-3D and static-vs-RS from the input shape.
The legacy ``plot_*_3d`` / ``plot_npz_*`` function families were removed
in the 2026-08 deprecation cleanup — ``plot_force_diagram`` is the single
force/moment-diagram entry point, and the unified mesh/deformed/mode
functions replace the old source-based variants.

**Load results from NPZ or HDF5.** Results can be saved and loaded
independently of the builder, which is useful for headless/batch runs
and sharing with colleagues who don't have the original model.

```python
from fea_toolkit.io.npz_reader import read_results, read_results_hdf5

# Auto-detect format from extension
data = read_results("results.npz")   # or "results.h5"

# The returned dict uses flat keys following the unified schema:
data["node_tag"]                      # (N,) int — OpenSees node tags
data["node_x"], data["node_y"], data["node_z"]  # (N,) float — coordinates
data["frame_sap_id"]                  # (N,) str — element IDs
data["frame_node_i"], data["frame_node_j"]  # (N,) int — connectivity
data["frame_sec_name"]                # (N,) str — section assignments

# Static results use grouped keys:
data["static/DEAD/fx_i"]              # element forces at I-end, local X
data["static/DEAD/node_dx"]           # nodal displacements in X
data["static_case_labels"]            # list of available cases

# Modal results use "modal/" prefix:
data["modal/period"]                  # (N,) float — periods per mode
data["modal/mode_dx"]                 # (N_nodes × N_modes) — mode shapes
data["modal/mx_ratio"]                # mass participation ratios

# RS results use "rs/" prefix:
data["rs/period"]                     # modal periods for RS analysis
data["rs/v_base_x"], data["rs/v_cqc_x"]  # base shears
```

To explore what's available in a loaded file:
```python
# List all available keys
sorted(data.keys())

# See which static cases exist
from fea_toolkit.io.npz_reader import _get_static_cases
cases = _get_static_cases(data)
```

---

### 6.2 "Show me the model"
→ ``plot_mesh(source)`` (or ``ModelViewer(builder).show_model().show()``)
Best for general inspection, getting a feel for the structure.
*Unified:* pass a builder, AnalysisBuilder, or a data dict (NPZ/HDF5).
Use ``selection=Selection(...)`` to view only specific frame elements
(builder source only).  Use ``shrink=0.05`` to create gaps at joints.

### 6.3 "Show me the model with section colours"
→ ``plot_mesh(source, color_by_section=True)``
Elements are coloured by their section name by default.
Use ``selection=Selection(sections=['COL', 'BEAM'])`` to isolate
specific section types.

### 6.4 "Show me the deformed shape"
- **Unified (builder, AnalysisBuilder, or NPZ/HDF5 dict):**
  ``plot_deformed_displacement_3d(source, disp, ...)``
  — displaced frame + node colouring + value labels + screenshot export.
  Use ``selection=Selection(...)`` to restrict to specific elements
  (builder source only).  Use ``shrink=0.05`` to create gaps between
  connected frame elements.
- **Static / RS/CQC:** ``plot_deformed_displacement_3d(source, disp, ...)``
  (builder, AnalysisBuilder, or NPZ/HDF5 dict) or
  ``ModelViewer(builder).overlay_deformed()``
- **Modal:** ``plot_mode_animation(source, shapes, mode, ...)``

When loading from a results file, nodal displacements live at
``data["static/{case}/node_dx"]`` etc.  Reconstruct the displacement
dict as ``{tag: (dx, dy, dz)}`` by iterating over nodes and their
displacement arrays.

### 6.5 "Show me the forces / moments"
- **Unified (builder, AnalysisBuilder, or NPZ/HDF5 dict):**
  ``plot_force_diagram(source, force_data, quantity="Mz")``
  — 3D flag or tube diagram on the structure.
  Use ``selection=Selection(...)`` to isolate specific elements.
- **3D flags on structure (unified):**
  ``plot_force_diagram(source, force_data, quantity="Mz")``
- **CQC‑combined 2D:**
  ``plot_force_diagram(rs_results["element_results"], quantity="My_i", kind="rs", dimension="2d")``

When loading from a results file, element forces are accessed per
static case: ``data["static/{case}/fx_i"]``, ``data["static/{case}/my_j"]``,
etc.  Pass the loaded dict directly as *source* and set
``force_data=None`` — forces are read automatically.

### 6.6 "Show me the mode shapes"
- **Unified (builder, AnalysisBuilder, or NPZ/HDF5 dict):**
  ``plot_mode_animation(source, shapes, mode=0, ...)``
  — animated or static mode shape.
  Use ``selection=Selection(...)`` to focus on elements of interest.
  Use ``shrink=0.05`` to visualise element connections.

When loading from a results file, pass ``mode_shapes=None`` — the
shapes are extracted automatically from the ``modal/mode_dx``,
``modal/mode_dy``, ``modal/mode_dz`` arrays.

### 6.7 "Show me the pushover curve"
- **Basic:** ``plot_pushover_curve(pushover_results)``
- **Enhanced (stiffness, drift):**
  ``plot_pushover_curve_enhanced(pushover_results, design_disp=0.15)``

### 6.8 "Show me the capacity spectrum"
→ ``plot_capacity_spectrum(adrs, periods, accels, performance_point=pp)``

### 6.9 "I want to explore interactively"
→ ``plot_interactive_viewer(builder, combo_forces={...}, combo_results={...})``
Best for demos, exploration, and when the user wants to switch between
quantities / combos themselves — widget‑driven: radio buttons for
quantity, slider for load case.

### 6.10 "I have a results file from an earlier run"
Uses the unified ``read_results()`` dispatcher (auto-detects NPZ or HDF5):

```python
from fea_toolkit.io.npz_reader import read_results

data = read_results("results.npz")   # or "results.h5"
```

- **Mesh:** ``plot_mesh(data)``
- **Deformed shape:** ``plot_deformed_displacement_3d(data, displacements_dict)``
- **Mode shapes:** ``plot_mode_animation(data, None, mode=0)``
- **Forces (3D flags):** ``plot_force_diagram(data, force_data=None, combo="DEAD", quantity="Mz")``
- **2D force (matplotlib):** ``plot_force_diagram("path.npz", quantity="Mz", dimension="2d")``
- **3D force:** ``plot_force_diagram("path.npz", quantity="Mz", dimension="3d")``

### 6.11 "Compare two models"
→ ``compare_meshes(source_a, source_b)``
Shows a side‑by‑side view of two meshes.  Each source can be a builder,
AnalysisBuilder, or NPZ/HDF5 data dict.  Useful for comparing original
vs. subdivided meshes, or two design iterations.

### 6.12 "Highlight specific elements"
→ ``ModelViewer(builder).show_model().highlight_elements(
    frame_ids=["1","5"], label="Braces"
).show()``

The ``ModelViewer`` also supports ``highlight_nodes()`` and
``annotate()`` for marking discussion points directly on the model.

### 6.13 "Show me reactions"
→ ``builder.run_static_analysis()["reactions"]``
(``{node_id: {fx, fy, fz, mx, my, mz}}``), or
``plot_force_diagram(source, force_data, quantity="Mz")`` for internal
force diagrams.

### 6.14 "Check element connectivity / mesh quality"
→ ``plot_mesh(source, show_nodes=True, shrink=0.05)``
To see mesh subdivisions, add ``show_mesh_nodes=True`` (highlights
mesh‑created nodes in green).  Use ``selection=Selection(element_ids=['1'])``
to zoom in on a specific element and its neighbours.

### 6.15 "What elements are connected to this one?"
→ For *shared-node* connectivity, join on the endpoint arrays
``frame_node_i`` / ``frame_node_j`` (frame elements) and ``shell_node_1``
through ``shell_node_4`` (shell/area elements) — all read from
``fea_toolkit.io.npz_reader`` — to find every element that shares a node with
the one in question.  For
*subdivision* relationships (a split parent and its children), use
``npz_build_child_map()`` / ``npz_build_parent_map()``.  Then feed the
resulting element IDs into ``selection=Selection(element_ids=[...])`` for
visual inspection.

### 6.16 "Show me the building views"
→ ``plot_building_views(md)`` (or ``plot_building_views(md, mesh_model=mm)``)
Opens a PyVista window with a four-panel layout: plan view (top-left),
elevation (top-right), 3D (bottom-left), and section-coloured 3D (bottom-right).
Best for getting a quick overview of the model geometry in a report-friendly format.

### 6.17 "Compare two model variants"
→ ``compare_meshes(a, b)`` — side‑by‑side 3D view of two meshes.
Each source can be a builder, AnalysisBuilder, or NPZ/HDF5 data dict.
Useful for comparing original vs. subdivided meshes, or two design iterations.
Alternatively, ``plot_model_comparison(md, labels)`` for a top-down 2D overlay.

### 6.18 "Export a view for sharing"
→ ``ModelViewer(builder).show_model().export_html("view.html")``
Saves a self‑contained interactive HTML file — viewable in any browser
without Python or PyVista.

---

## 7. Import summary

```python
# Backend‑agnostic viewer
from fea_toolkit.plotting import ModelViewer

# Standalone 3D plots (PyVista)
from fea_toolkit.plotting import (
    plot_mesh,                          # unified (builder or NPZ)
    compare_meshes,                     # side-by-side comparison
    plot_deformed_displacement_3d,      # unified (builder, AnalysisBuilder, or NPZ)
    plot_mode_animation,                # unified (builder or NPZ)
    plot_force_diagram,                  # unified (builder or NPZ)
    plot_building_views,                # four-view layout
    plot_model_comparison,              # top-down variant comparison
)

# Standalone 2D plots (Matplotlib) — use plot_force_diagram(..., kind="rs") for
# CQC-combined RS forces vs elevation
from fea_toolkit.plotting import (
    plot_pushover_curve,
    plot_pushover_curve_enhanced,
    plot_capacity_spectrum,
)

# Interactive widget viewer (PyVista)
from fea_toolkit.plotting import plot_interactive_viewer

# NPZ standalone plots — plot_force_diagram("path.npz", quantity="Mz")
# (already imported in the 3D block above)
```
