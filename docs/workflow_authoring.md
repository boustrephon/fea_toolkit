---
title: "Workflow Authoring — Steps and Recipes"
description: "The declarative workflow layer: a recipe is an ordered list of steps, each a verb applied to a Selection, saved as data. Architecture, verbs, and the two ways to make an element non-structural."
status: "partial"
tags: [workflow, recipe, steps, architecture, gui, selection, verbs, declarative]
category: [core-pipeline]
related: [gui.md, gui_roadmap.md, analysis.md, workflow.md, report_generation.md]
---
# Workflow Authoring — Steps and Recipes

> **Status: ⚠️ Partial.** For the current per-phase status, see the
> [Done Log](history/_done_log.md) (P29, P30, P32 — completed) and the
> [Pending Work Log](_pending_work.md) (P31 — pending).  This document is the
> *design / spec* — the phase → item → content map is in [Roadmap](#8-roadmap);
> statuses themselves are not tracked here.

## 1. Why this layer exists

The toolkit's analysis primitives — `Preprocessor`, `run_case_set`,
`build_combination_results`, `capacity.*`, `plotting.report.*` — are composed
**explicitly by the caller** (`docs/analysis.md`). A script composes them with
Python control flow. That is powerful, but it is *code*: it cannot be inspected
as a workflow, edited in a GUI, or diffed as a document, and it cannot be reused
without copying it.

The workflow layer is the **declarative counterpart**. The unit is a **step** —
a verb, a :class:`~fea_toolkit.model.selection.Selection`, and parameters — and a
**recipe** is an ordered list of steps:

```python
from fea_toolkit.io.s2k_parser import SAP2000Parser
from fea_toolkit.model.selection import Selection
from fea_toolkit.workflow import Recipe, run_recipe

md = SAP2000Parser("model.s2k").parse().get_model_data()

masonry = Selection(sections=["brick wall"], element_types=["Area"])

recipe = Recipe(name="Masonry building")
recipe.add("scale_sections", masonry, {"factor": 0.01})
recipe.add("mesh", masonry, {"split_slabs_at_walls": True})
recipe.add("run_static", params={"cases": {"Self weight": {"Self weight": 1.0}}})
recipe.add("combine", params={"envelope_mode": "maxmin"})

run = run_recipe(recipe, md, log=print)
```

A recipe is **pure data**, so it can be saved, reviewed, replayed and handed on
— and exported back to a script when code is what is wanted. What it cannot
express is the one thing code can: a loop, a conditional or a computed value.
That is the deliberate trade (configuration-as-data, not configuration-as-code):
in exchange for giving up control flow, the workflow becomes inspectable,
editable and reproducible.

## 2. The two concepts

| Concept | What it is | Lives in |
|---|---|---|
| **Step** | `(verb, Selection, params, optional)` — one operation applied to a selection | `workflow/steps.py` |
| **Recipe** | An ordered list of steps, plus a name | `workflow/recipe.py` |
| **Verb** | The operation itself: an implementation plus the parameters it declares | `workflow/verbs/` |
| **Spec** | The declarative description of a verb — name, parameters, help, prerequisites, documentation pages and paper DOIs | `workflow/registry.py` |

## 3. Package layout, and why it is split this way

```
src/fea_toolkit/workflow/
├── __init__.py         # the public surface: Recipe, run_recipe, STEP_SPECS, …
├── steps.py            # the vocabulary — Step, StepResult, StepSpec, ParamSpec,
│                       #   StepContext, StepError.  No I/O, no OpenSees, no Qt.
├── registry.py         # STEP_SPECS — the manifest, as pure data
├── recipe.py           # Recipe: ordered steps, dict/JSON/Python, run_recipe()
└── verbs/
    ├── mesh.py             # one module per verb: its implementation AND its
    ├── scale_sections.py   #   declared parameters, so the two cannot drift
    ├── run_static.py
    └── combine.py
```

Three properties of this shape are load-bearing:

1. **A verb's implementation and its parameter list live together** (in
   `verbs/`), so a parameter the implementation reads but does not declare
   cannot exist — there is no second place to forget to update.
2. **The manifest is separate and is pure data** (`registry.py`). A caller that
   wants to know the vocabulary — the GUI building its "Add step" menu and its
   parameter forms, a validator, a help listing — imports the registry and
   nothing else.
3. **Every verb keeps its heavy imports inside the function body.** So reading
   the manifest does **not** load OpenSees, and a parameter form can be rendered
   before a model is open. `tests/test_recipe.py` asserts this in a subprocess.

## 4. The verbs

Registration order in `registry.py` is the order a menu should offer them, and
the order they make sense in: prepare properties, prepare topology, solve,
reduce.

| Verb | Kind | What it wraps | Needs |
|---|---|---|---|
| `check_connectivity` | `table` | `model.checks.check_model_connectivity` | — |
| `check_self_weight` | `table` | `model.checks.check_self_weight_consistency` | — |
| `check_brace_buckling` | `table` | `model.checks.check_brace_buckling` | — |
| `new_model` | `session` | `model.model_builder.new_model` — an empty template becomes the document | — |
| `import_tables` | `session` | `io.table_import.read_model_tables` / `read_tables_csv` | — |
| `add_nodes` | `model` | `ModelBuilder.add_node` (id-stable, copy-on-write) | — |
| `add_frames` | `model` | `ModelBuilder.add_frame` (+ optional section assignment) | — |
| `add_areas` | `model` | `ModelBuilder.add_area` | — |
| `assign_section` | `model` | `ModelBuilder.assign_section` over a `Selection` | — |
| `add_loads` | `model` | `ModelBuilder.add_distributed_load` / `add_joint_load` | — |
| `remove_frames` | `model` | deletes the selected frames and their loads | — |
| `scale_sections` | `model` | edits the matched sections' stiffness properties in place | — |
| `mesh` | `geometry` | `Preprocessor.run(md, load_shell_selection=…)` | — |
| `save_model` | `table` | `io.stage_writer.write_model_file` | a topology |
| `run_static` | `cases` | `analysis.linear.run_case_set` | a topology |
| `load_verification` | `table` | `analysis.linear.static_load_verification` | a topology |
| `combine` | `cases` | `analysis.combinations.build_combination_results` | solved cases |
| `chart` | `figure` | `plotting.report.plot_storey_displacements` | solved cases |

The three checks are **model-only**: they run on the parsed model with no
OpenSees domain and no results, which is why they come first and why they are the
first `table` steps. A `chart` verb is *not* in the same position — every
`plotting.report.*` function needs results (a DataFrame, a result dict), so the
figure verb follows the results plumbing rather than preceding it.

The **authoring verbs** (`new_model`, `import_tables`, `add_nodes`, `add_frames`,
`add_areas`, `assign_section`, `add_loads`, `remove_frames`) are the recipe
surface over :mod:`fea_toolkit.model.model_builder` and
:mod:`fea_toolkit.io.table_import` — see `docs/model_authoring.md`.  They are how
a model is *obtained* (from a template or a table bundle) and *edited* (add /
assign / remove) before the `mesh` step, and they obey the same id-stability
contract as the other `MODEL` verbs (§4.2).

That plumbing has since landed: a recipe's solved cases **and** its combinations
reach the GUI as result views.  The enabling change is that **both `cases` verbs
now return the same object** — the in-memory results archive
`io.npz_writer.results_arrays()` assembles — so one registration path serves a
solve and a reduction alike, and a viewer, a save or an NPZ write needs no
per-verb branch (§3.7).  The `chart` verb then adds a *third* result kind — a
`figure` — assembled from the same archive (nodal displacements) rather than by
re-solving: the storey displacement / drift profile is the one
`plotting.report.*` chart the current results can feed, and the rest (storey
forces, pushover, modal, capacity spectrum) arrive with P32's analysis verbs.

There is **one verb per check**, not one `check` verb with a "which check"
parameter: the checks take different arguments, so a single verb would have to
declare every check's parameters and leave most of them inapplicable — a
parameter surface that lies.

A verb's parameter surface is **exactly** what its `ParamSpec` list declares; an
undeclared key is rejected rather than ignored, so a typo cannot silently change
a model. Defaults are filled at run time, not written into the recipe file, so a
saved recipe stays readable and round-trips faithfully.

### 4.1 What each step sees

`run_recipe` threads one `StepContext` through the steps, so each sees what the
previous produced:

* every editing verb (`add_nodes`, `add_frames`, `add_areas`, `assign_section`,
  `add_loads`, `remove_frames`, `scale_sections`, `isolate_base`,
  `fix_shell_only_base`) replaces `model_data` with an edited **copy** — the
  caller's parsed model is never mutated;
* `mesh` replaces `model` (the prepared topology), and the following
  `run_static` solves *that*;
* `run_static` fills `case_results`, which `combine` reduces.

### 4.2 Selections, and the id-stability contract

A `select` step stores a **named selection** on the context — the workflow
layer's scoping primitive — and a later step references it through its
`Selection.selections` field.  A selection is *declared intent*, not a computed
result: `select` records the criterion (the expression) and any explicit picks
verbatim, and the consuming step re-resolves it against the **current** model at
run time.  That is why a `MODEL` step (the `scale_sections` / `isolate_base` /
`fix_shell_only_base` editors and the `add_nodes` / `add_frames` / `add_areas` /
`assign_section` / `add_loads` / `remove_frames` authoring verbs) drops every
model-derived result but keeps the `select` report (`StepResult.model_independent`)
— and why a derived check or analysis table does **not** survive it.

That retention is sound only because the `MODEL` verbs edit the model while
**preserving existing element ids** — the additive verbs (`add_nodes`,
`add_frames`, `add_areas`, `add_loads`) allocate fresh ids and never renumber,
and the editors (`scale_sections`, `isolate_base`, `fix_shell_only_base`,
`assign_section`) change properties / assignments in place — so an explicit pick
(`pick_elements`) is a handle into the element table that stays valid as long as
that table is not re-tagged or renumbered.  `remove_frames` is the one verb that
*removes* ids: it deletes the selected frames (and their loads), so a pick naming
a removed id no longer resolves — the caller's intent.  The document-lifecycle
verbs that replace or clear the model (`new_model`, `import_tables`,
`build_model`, `open`, `close`) are document resets that **clear or replace the
selection store** outright.  The contract: **a `MODEL` step must not re-tag or
renumber elements without also refreshing `context.named_selections`** — a future
verb that does must clear or re-resolve the store the way `build_model` / `open`
do.

### 4.3 Precursors — what a step needs, and what it produces

A step's output and its inputs are declared, not implicit.  `StepSpec.kind`
names what the step **produces** (`geometry`, `model`, `cases`, `table`,
`figure`); `StepSpec.needs` names the kinds that must **already exist** for the
step to run.  This is the precursor mechanism, and it is consumed everywhere the
vocabulary is used:

* **`run_recipe` validates it.**  A step whose `needs` is unsatisfied is a
  *structural* error, not a per-verb failure: the run stops with a `StepError`
  naming the missing kind and the verbs that produce it — the same "fail where
  the mistake is made, not at the end of a run" policy as `Recipe.add`'s
  parameter checking.
* **The Recipe panel greys it.**  A step that cannot run yet is shown disabled,
  so authoring prevents the error the validator would otherwise raise.
* **The command palette (P31) and the report (P32) read it.**  The same two
  fields drive palette validation and the report's analysis order, so ordering
  knowledge has one home and cannot drift.

Validation is **order-based, not a graph**: the run scans the steps in order and
tracks the set of satisfied kinds — initialised with `model` when a starting
topology is supplied.  A later step still reads an earlier step's output through
`StepContext` (see *What each step sees*); `kind`/`needs` is the *declaration* of
what must precede what, never a scheduler.  Composition stays explicit, exactly
as in `fea_toolkit.analysis`, while prerequisites become checkable.

The `modal` kind is the mechanism's first *conditional* prerequisite:
`response_spectrum` always declares `needs=("geometry", "modal")`, but
`pushover` declares only `("geometry",)` — a modal result is needed only for
the `mode1` lateral pattern, and that run-time requirement is enforced by
`resolve_modal_result` (a uniform / triangular / pattern / point push needs no
modal step).

### 4.4 Provenance — a verb's docs and DOIs

`StepSpec.docs` lists the `docs/*.md` pages that describe or validate a verb,
and `StepSpec.citations` the paper DOIs its method is sourced from — e.g.
`pushover` cites the Vecchio & Emara (1992) frame (`10.14359/1283`) and `ida`
the IMK model (`10.1002/eqe.495`).  Both are authored beside the verb in
`registry.py`, under the same one-home rule as `help` and `needs`, and the GUI's
per-verb **Help** dialog renders them as clickable links (`docs/gui.md`).
Standards (ASCE 41-17, GB 50010-2010, FEMA 355C) have no DOI and stay named in
the verb's `help`.  `tests/test_recipe.py` asserts every referenced doc exists
and every citation is a well-formed DOI.

### 4.5 Failure, and cancellation

* A **non-optional** step that raises stops the run with a `StepError` carrying
  the step's index, its verb and the original exception. The default is strict
  because a silently-skipped step is a silently-different model.
* A step marked **`optional=True`** is the exception: its failure is logged, it
  contributes no outputs, and the run continues. The consequence is deliberate:
  if a *later* step needed the failed step's output it will fail in turn — the
  recipe being honest about its own dependency, rather than auto-skipping
  dependents (which would need the dependency-graph machinery this layer exists
  to avoid).
* `cancel()` is polled **between** steps, never mid-step — matching the GUI
  worker's cooperative cancellation.

## 5. Recipes as data

| Method | Purpose |
|---|---|
| `to_dict` / `from_dict` | the editable form; JSON-native, round-trips losslessly |
| `to_json(path)` / `from_json(path)` | save and load |
| `to_python()` | the same recipe as a runnable script, for version control |

An **absent** selection (`None`, "act on everything") and an **empty** selection
(`""`, "matches everything") stay distinct through a round-trip, because a verb
reports them differently even though both select all.

## 6. The two ways to make an element non-structural

Masonry walls are the case that motivates both, and they are **independent** — a
recipe may use either, or both:

| | **1. Reduce the stiffness in place** | **2. Leave the elements out** |
|---|---|---|
| Verb | `scale_sections` | `mesh` with a `selection` (loads-only) |
| Built in OpenSees? | yes | no — never written |
| Loads | stay on the element | reassigned to supporting frames as edge loads |
| Mass | retained through the element | must be injected explicitly |
| The knob | a stiffness property | the selection itself |
| Why you would | the wall should still stiffen the frame a little | the wall must not enter the stiffness system at all |

**The knob differs per element kind.** Stiffness lives in `A`/`I33`/`I22`/`J` for
a frame and in `thickness` for a shell, so `scale_sections`' default
`attributes="auto"` scales whichever of those a matched section actually carries,
and reports what it changed. A shell wall in a real SAP model often has `A/I/J`
left at zero — inherited defaults that nothing populates — so a frame-shaped
attribute list genuinely changes nothing on it, and the verb says so rather than
appearing to work:

```
scale_sections: factor 0.01 on ['A', 'I33', 'I22', 'J']
    — 0 section(s) scaled, 1 unchanged (every named property is zero)
```

One caveat worth knowing: a shell's `thickness` drives its **mass** as well as
its stiffness, so scaling it lightens the wall too. A wall whose weight must be
preserved exactly is better served by strategy 2, with the mass supplied
explicitly.

## 7. The GUI surface

The Recipe panel (`gui/views/recipe_panel.py`) is a **view over a `Recipe`** — it
keeps no second copy of the workflow state, and it builds every parameter field
from the verb's `ParamSpec`, so a form cannot drift from the schema and a new
verb appears in its Add menu without touching the panel.

* **Recipe dock** (bottom, beside the Message Log): the step list, Add / Remove /
  Up / Down, the selected step's selection editor and parameter form, and the
  Optional flag.
* **`&Recipe` menu**: Run recipe, Open / Save / Export as Python, Clear.
* **Model ▸ Split elements / Mesh areas** are **presets over the recipe**: each
  writes the step it stands for and runs the recipe, so one click still does what
  it always did — while the work is now visible, editable and saveable instead of
  hidden in a handler. Its result is still registered under the GUI's own view
  names (`Processed`, `Meshed`).

Steps are frozen dataclasses, so an edit **replaces** the step in the recipe
rather than mutating it; the recipe object stays the single source of truth.

## 8. Roadmap

| Phase | Register item | Content |
|---|---|---|
| **A** | [P29](history/_done_log.md) | the `workflow` package: steps, recipes, registry, and the four verbs |
| **B** | [P29](history/_done_log.md) | the Recipe panel, the `&Recipe` menu, the Model-menu presets |
| **C** | **[P30](history/_done_log.md)** | **computed results become visible** — the three model-check verbs (`check_connectivity`, `check_self_weight`, `check_brace_buckling`), a recipe's solved cases and combinations as result views, the `chart` verb (`storey_displacements`) plus the GUI's **first figure view** and a check-table view, the capacity checks (`member_shear_capacity`, `wall_shear_check`, `hinge_length`) plus the `mesh_checks` verb, and the other `plotting.report.*` charts (`storey_forces`, pushover, modal, CSM) |
| **D** | **[P31](_pending_work.md)** | **authoring ergonomics** — the command palette (`Ctrl+K`) compiling a command string into a step, a command-echo log recording every action as its equivalent step, and importing a Python script back into a recipe |
| **E** | **[P32](history/_done_log.md)** | **the report pipeline joins the vocabulary** — the *analysis* verbs the reconciliation needs (`modal`, `response_spectrum`, `pushover`) and `generate_report` composing the same registry; the greyed `Analysis ▸ Modal / Response spectrum / Pushover` entries as recipe presets; see *Resolving the `generate_report` duality* below |

> **Statuses are tracked in the [Done Log](history/_done_log.md) (P29/P30/P32)
> and the [Pending Work Log](_pending_work.md) (P31); this table is the phase →
> register-item → content map only.**

**C, D and E are deliberately separate register items** (P30, P31, P32): C makes
computed results *visible*, D makes authoring *fast*, and E reconciles an
existing public pipeline with the new vocabulary.  None depends on another, so
they can be scheduled, reviewed and delivered independently.

**Precursors are the cross-cutting enabler (Decision 0).**  Phase E's analysis
verbs introduce the first real prerequisite chain — `modal` before
`response_spectrum` / `pushover` — and it must not become ad-hoc context slots.
The plan formalises the existing `StepSpec.kind` / `needs` fields into a
validated precursor mechanism (see *Precursors* under *The verbs*): `kind` is
what a step produces, `needs` what it consumes, `run_recipe` validates the chain
in order; the GUI reads the same two fields, and the palette (D) and the report
(E) are planned to read them too.

**Why E is not part of C.**  C's verbs (`check`, `chart`) are ones the report
pipeline barely uses.  The *real* overlap between `Recipe` and
`generate_report` is the **modal / response-spectrum / pushover** analyses — which
are not verbs yet — together with the report's storage and HTML-rendering
stages, which are not model operations at all and should not become verbs.  That
is three new verbs plus a change to a stable public entry point: a different
scope and a different risk from "draw a result", so it is its own item.

### 8.1 Resolving the `generate_report` duality — its own item (P32)

> **Resolved 2026-10-02 — this section and its alternatives are historical.**
> P32 landed the **verb route (blended)**: the `modal`, `response_spectrum` and
> `pushover` verbs were added to the vocabulary, and `generate_report` now
> composes those same verbs instead of calling the analysis functions directly,
> keeping its own storage (NPZ/HDF5) and HTML-rendering stages — which are
> *not* verbs.  The report's public signature was left untouched throughout,
> and the `Analysis ▸ Modal / Response spectrum / Pushover` menu entries became
> recipe presets over those verbs.  See `docs/history/_done_log.md` → P32
> (landed 2026-10-02).

`generate_report(config)` is a fixed, complete pipeline with a stable public
signature; a recipe is the same idea, editable.  The two previously coexisted
(`docs/report_generation.md` records the position from its side); that
coexistence was **deliberate and temporary**.

Reconciling them means one of:

* **an adapter** — `generate_report` stays exactly as it is, and internally
  builds and runs a `Recipe`, so the report config becomes a shorthand for one;
* **verbs for the stages** — the report's stages are exposed as verbs, and both
  the report script and the GUI compose them the same way.

Surveying the report's stages makes the choice much narrower than it looks.  Its
stages are *modal → response spectrum → pushover → combination reduction → chart
rendering → archive write → HTML report*.  The first three are model operations
and belong in the vocabulary; the last three are storage and presentation and do
**not** — forcing a Quarto render into a verb would be a category error.  So the
practical reconciliation is:

1. add the missing analysis verbs (`modal`, `response_spectrum`, `pushover`);
2. have `generate_report` compose those same verbs rather than calling the
   analysis functions directly, keeping its own storage and rendering stages;
3. leave the report's public signature untouched throughout.

The formal decision between the adapter and the verb route was the first task
of **P32**; the survey above already pointed at a blend, and P32 landed that
blend — the verb route for the three analysis stages, the report keeping its
storage and rendering stages.  What must **not** happen is a piecemeal merge:
`generate_report` is a public entry point, so a half-migrated pipeline is worse
than two clearly-separated ones — the migration landed as one composed change,
not a gradual splice.



Phase C also introduced the GUI's first **figure view** — nothing in the
application rendered a chart before — which is what makes `chart` a step like any
other: its `figure` result is drawn on an embedded Matplotlib canvas, beside the
`table` result's read-only grid, with the same central stacked area that hosts
the 3-D viewport.

## 9. Boundaries

* **No analysis logic, no topology logic** in this layer — every verb delegates
  to the two-stage pipeline (see *Package layout*, above).
* **No dependency graph.** Steps run in the order written. Composition is
  explicit, exactly as it is in `fea_toolkit.analysis`.  *Precursors* — what a
  step needs and what it produces (`kind`/`needs`) — are declared and validated
  in order, but never scheduled: there is no topological sort and no edge
  inference, so a recipe stays a readable, hand-editable list.
* **No new required dependencies.** The layer is stdlib plus the package.
* **The Qt-free half stays Qt-free.** `steps.py`, `registry.py` and `recipe.py`
  import neither Qt nor OpenSees, which is what lets the vocabulary be tested and
  rendered without either.
* **Non-breaking by construction.** The layer is additive: no existing module's
  behaviour changes, so a script such as `admin_linear_v3.py` runs unchanged.

**What this layer must never do.** It owns no analysis logic and no topology
mutation of its own: every verb delegates to the existing two-stage pipeline. A
recipe *describes* work; it never reimplements it. This is the project rule that
reusable logic belongs in the package and not in the entry point
(`.clinerules` §9, anti-pattern 14) applied to the GUI.
