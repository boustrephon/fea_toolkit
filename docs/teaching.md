---
title: "Teaching with fea_toolkit"
description: "How to teach structural analysis and design with the toolkit: interactive GUI exploration or the recipe → command → script → animation takeaway, with videos as one of several output routes."
status: "draft"
tags: [teaching, education, gui, recipe, visualisation, videos]
category: [core-pipeline]
related: [philosophy.md, workflow_authoring.md, workflow_palette.md, gui.md, viewer.md, llm_guide.md]
---

# Teaching with fea_toolkit

This is a **usage guide, not a plan**: it documents how the toolkit can be
used to teach structural analysis and design with the features that already
exist.  It adds no aims, no verbs and no code.

Two routes run through everything below, and a lesson can use either or both:

- **Route 1 — explore.**  The desktop GUI lets a learner rotate, query and
  inspect the model and its results live: show or hide beams, shells, nodes,
  loads and restraints; read the object report for any member; step a
  nonlinear time-history frame by frame.  See `gui.md`.
- **Route 2 — take away.**  The same workflow can be expressed as a *recipe*
  and handed over as a readable command, an exportable script and (for
  analysis results) a replayable animation.  See `workflow_authoring.md`.

The rest of this page is organised around the three questions a learner asks
about a structure — **where does the force go, does it pass, and on whose
authority** — and the features that answer each.

## 1. What you can show

Each item is an existing public function, given exactly as it appears.

| To show | Call |
|---|---|
| The model (geometry) | `plot_mesh(builder)` |
| The deformed shape | `plot_deformed_displacement_3d(builder, results, scale=100)` |
| A mode shape (animated) | `plot_mode_animation(builder, shapes, mode=0)` |
| Member forces | `plot_force_diagram(builder, forces, quantity="Mz")` |
| The pushover capacity curve | `plot_pushover_curve(results)` |
| Storey profiles | `plot_storey_forces(...)` / `plot_storey_displacements(...)` |
| A still image | `ModelViewer(builder).show_model().screenshot("view.png")` |
| A shareable 3-D scene | `ModelViewer(builder).show_model().export_html("view.html")` |

## 2. The load path — where does the force go?

- Force diagrams (`plot_force_diagram`) trace axial / shear / moment along each
  member; the deformed shape shows which members move.
- `storey_shears` sums forces up the building; `load_verification` and
  `check_self_weight_consistency` compare applied against reacted loads.
- The linear first-order model is a superposition of load cases, so the path
  is *visible* rather than buried in a solve — the pedagogical point of
  `philosophy.md`'s two tiers.

## 3. The governing check — does it pass?

- `capacity_dcr(demand, capacity)` gives the demand/capacity ratio:
  **DCR ≤ 1 satisfied; DCR > 1 overstressed.**
- The specific checks — `member_shear_capacity`, `wall_shear_check`,
  `hinge_length`, `check_brace_buckling` — each name *which* check governs.

## 4. The clause — on whose authority?

- Every capacity result carries `.value`, `.units` and a `.governing_clause`
  (e.g. GB 50010-2010, ASCE 41-17 §10.8).
- The rule is **cite, don't invent** (`llm_guide.md` §3): a limit is quoted
  with its code and clause, or not quoted at all.

## 5. The recipe is the outline

A *recipe* is an ordered list of steps; its steps are the chapters of a
lesson.  Each step has a one-line `help`, linked `docs/*.md` and (for analysis
verbs) paper DOIs, from the verb manifest (`registry.py` → `STEP_SPECS`).

- The one-line spelling of any step is its **command** — `step_to_command` /
  `compile_command` (`workflow_palette.md`), e.g. `wall_shear_check
  section=Core Nxy=5000 Ny=10000`.
- The Ctrl+K palette compiles a typed command into a step, and the message log
  echoes each step's command, so a GUI session *reads back* as a sequence of
  named operations.

## 6. The script is the transcript

- `Recipe.to_python()` turns a recipe into a runnable Python script; a
  workflow assembled by clicking becomes code a student can keep, re-run and
  version.  `Recipe.from_python()` imports it back.

## 7. Worked chains

Each chain is a "do this, then this" path; the footnote on each records what is
*not* provided, so a reader is never pointed at a feature that does not exist.

- **A mode-shape animation.**  `modal` → `plot_mode_animation(builder, shapes,
  mode=…)`, or write a GIF with `save_mode_gif(builder, shapes, 0, periods,
  scale, out_dir)` from `fea_toolkit.plotting`.¹
- **A force-diagram still.**  `run_static` → `save_results` (NPZ) →
  `plot_force_diagram(npz_path, quantity="Mz", off_screen=True)` →
  `plotter.screenshot("mz.png")`.²
- **A deformed shape.**  `run_static` →
  `plot_deformed_displacement_3d(builder, results, scale=…)` →
  `ModelViewer(builder).screenshot(...)`.³
- **A narrated check.**  `wall_shear_check section=Core Nxy=… Ny=…` → read the
  step's `governing_clause` as the caption.⁴
- **Hand out a model + recipe.**  Give a student a `.s2k` (or a sample model)
  and a recipe JSON; they open it in the GUI and drive both routes.⁵

¹ `save_mode_gif` writes an animated GIF via `imageio` (the `[report]` extra);
   MP4/ffmpeg is not bundled.
² `plot_force_diagram` returns a PyVista plotter (or `None`); set
   `off_screen=True` and call `plotter.screenshot(...)`.
³ The GIF form of the deformed/mode sweep is `save_mode_gif` (see ¹); a
   generic "animate any step" helper is not provided.
⁴ The `.governing_clause` is the authority; the toolkit checks and explains,
   it does not auto-size members.
⁵ There is no bundled lesson library; this route is "provide your own model +
   recipe", documented so a course can build one.

## 8. Where videos fit

Video is one *output*, not an aim.  The same ingredients that teach on screen
can be captured: record the GUI while exploring (Route 1), or render offline
frames into a GIF with `save_mode_gif` (Route 2).  Screen capture and
`screenshot` / `export_html` need no extra dependency; GIF export needs the
`[report]` extra.  MP4/ffmpeg is not provided — the honest ceiling is
screenshots, HTML and GIF, and anything beyond that is a script the author
writes, not a toolkit feature.
