---
title: "Load Cases and Combinations"
description: "The three-tier load model — patterns, cases, combinations — as an analysis input: which tier drives a solve, the two routes to combined results, and why only one of them survives nonlinearity."
status: "complete"
tags: [loads, load-case, combination, analysis, results]
category: [model-features, core-pipeline]
related: [load_combinations.md, analysis.md, results_schema.md, units_conversion.md, gui.md]
---
# Load Cases and Combinations

SAP2000 organises loading in three tiers, and the toolkit models all three:

| Tier | What it is | Toolkit type | Drives a solve? |
|---|---|---|---|
| **Load pattern** | A named spatial distribution of load — self-weight, a floor load, a wind pressure — with its own type and self-weight factor | `model.sap_data.LoadPattern` (`name`, `pattern_type`, `self_weight_factor`, `auto_data`) | No |
| **Load case** | An **analysis case**: it assigns one or more load patterns, each with a load scale factor, and running it solves the structure once | `model.sap_data.LoadCase` (`case_name`, `case_type`, `case_data`) | **Yes** — one case is one solve |
| **Load combination** | A reference graph over load cases (and other combinations) carrying factors, evaluated against **results** for design | `model.sap_data.LoadCombination` / `LoadCombinationEntry` | No — it reduces results |

[Load Combinations](load_combinations.md) documents the third tier in full:
parsing, reference classification, tree building, the five CSI operators, sign
forking and external definition sets.  This page covers the part that decides
**what gets solved** — the pattern → case → combination chain as an analysis
input, and how a combination's results end up beside a case's.

For CSI's own definitions of these terms see the links under *References*;
nothing from CSI's documentation is reproduced here.

## 1. A load case is what drives a solve

`AnalysisBuilder.run_static_analysis()` accepts an optional **pattern → scale**
map:

```python
builder.run_static_analysis(pattern_scales={"Dead": 1.4, "Live": 1.6})
```

When `pattern_scales` is supplied the domain is rebuilt with **only those
patterns active** (`build_domain()` → `create_loads(pattern_scales=…)`), each
pattern's loads scaled by its own factor.  So the call above is a *single* solve
of a factored **ultimate** case — not two solves combined afterwards.  The scale
is applied per load family (frame distributed, joint, area gravity, area
uniform, and the edge loads derived from loaded areas), so every load belonging
to a pattern is factored together.

There are three ways to arrive at that map:

| You have | Use |
|---|---|
| A static case defined **in the model** | `patterns_from_case(lc)` — reads the case's `CASE - STATIC 1 - LOAD ASSIGNMENTS` block into `{pattern: factor}` (a record without an explicit `LoadSF` counts as `1.0`) |
| A case you want to **author in code** | the dict form below — no `.s2k` edit, no parser round-trip |
| A single pattern on its own | `{"Dead": 1.0}` |

The dict form is what makes a hand-defined case possible:

```python
run_linear_cases(md, mesh_model, linear_cfg={"cases": [{"ULT": {"Dead": 1.4, "Live": 1.6}}]})
```

`run_linear_cases()` auto-detects every `LinStatic` case in the model and merges
`linear_cfg["cases"]` over it: an entry that is a **string** names a model case,
an entry that is a **dict** defines one, keyed `{case_name: {pattern: factor}}`.
Cases whose patterns all turn out to carry no load (no self-weight factor and no
load records of any family) are dropped rather than run.

## 2. Two routes to combined results

| Route | Mechanism | Valid when |
|---|---|---|
| **A — factored case, one solve** | `run_static_analysis(pattern_scales={…})` | Always — the **only** correct route for a nonlinear analysis |
| **B — combine case results afterwards** | solve the constituent cases, then `build_combination_results(cases, model=md)` (or `export_results(…, expand_combinations=True)`) | **Linear** analyses only |

For a **linear** static analysis the two are numerically identical: the response
is linear in the load, so `1.4·R(Dead) + 1.6·R(Live)` equals
`R(1.4·Dead + 1.6·Live)`.  Superposition is what makes route B legal — and
cheap, since one set of case results then feeds any number of combinations.

Route B is **invalid** once the analysis is nonlinear — P-Delta, nonlinear
materials, staged construction — because the response is no longer linear in the
load, so the factored patterns have to be applied *together*, in one solve.
That asymmetry is why SAP2000 separates a **load case** (drives an analysis, may
hold several factored patterns) from a **load combination** (a linear or
enveloping reduction of case *results*).  The same three-tier split appears
across FEA generally: NASTRAN `LOAD` → `SUBCASE` → combination, Abaqus
loads/BCs → step with its own amplitude and scale, ANSYS load step with `FACT`,
OpenSees `pattern` + constant time series.

The toolkit mirrors the split exactly: routes A and B are both available and
neither replaces the other.

## 3. Running many cases — the build-once optimisation

`analysis.linear.run_static_cases()` solves a set of cases.  Historically each
case rebuilt the OpenSees domain from scratch — `run_static_analysis(
pattern_scales=…)` calls `build_domain()` (which runs `ops.wipe()`) before every
solve — so a model with *N* cases reconstructed its nodes, materials, sections,
elements, diaphragms and edge constraints *N* times.

For **linear** cases that reconstruction is pure waste: the topology never
changes, only the active load patterns do.  `run_static_cases` therefore reuses
one domain when it is worthwhile, via `_should_build_once(ab_config, n_cases,
n_nodes)`.  The domain is built **once**, the diaphragms / rigid bodies / edge
constraints are applied once, and each case then swaps its loads in and
re-solves.  The gate is deliberately conservative:

| Criterion | Reason |
|---|---|
| `element_type == "elasticBeamColumn"` and no `create_fiber_sections` | build-once assumes every case starts from a zero state, which only holds for a **linear-elastic** build |
| `len(cases) >= 5` **or** `len(mesh_model.nodes) >= 1000` | below both, the per-case rebuild's simplicity and failure isolation beat a ~tens-of-milliseconds saving |

The thresholds are the module constants `analysis.linear._BUILD_ONCE_MIN_CASES`
and `_BUILD_ONCE_MIN_NODES`, and are tunable.

`run_static_cases` announces the path it takes on stdout, so a monitored run
makes the decision visible: **`Build-once: reusing one OpenSees domain … —
per-case rebuild skipped`** when the gate engages, or **`Rebuilding the
OpenSees domain per case`** otherwise.

### 3.1 What `rebuild=False` does — the `wipeAnalysis` contract

`run_static_analysis(..., rebuild=False)` is the per-case half.  It does **not**
call `build_domain()`; when `pattern_scales` is given it (1)
`_create_loads(pattern_scales=…)` — this case's loads only, skipping the
diaphragm re-application `create_loads` performs; when `pattern_scales` is
`None` the loads were already supplied out-of-band (the manual
`remove_load_patterns()` → `create_loads(…)` recipe).  Either way it then
(2) `ops.setTime(0.0)`; (3) `ops.wipeAnalysis()`, and re-creates the analysis
objects in the solver setup that follows.  `run_static_cases` additionally
calls `AnalysisBuilder.remove_load_patterns()` before each case **and** in a
`finally`, so a failed case cannot leak its loads into the next.

The manual recipe goes through `create_loads(…)`, so it does re-enter the
diaphragm step — but `_apply_rigid_diaphragms()` is **idempotent**:
`build_domain()` already applied the diaphragms once, and a `_diaphragms_applied`
flag (set on the first application, reset only by the `ops.wipe()` inside
`build_domain`) makes every later call short-circuit.  Repeated
`remove_load_patterns()` → `create_loads(…)` passes therefore swap loads without
ever duplicating a `rigidDiaphragm` MPC on the already-constrained domain.

Steps (2) and (3) exist because of the OpenSees `wipeAnalysis` contract, which
differs from `wipe`:

| `wipe()` | `wipeAnalysis()` |
|---|---|
| destroys nodes, elements, materials, sections, **all SP and MP constraints**, loads, recorders, and analysis objects | destroys **only** the analysis objects — constraint handler, numberer, system, test, algorithm, integrator, analysis |
| resets the pseudo-time | **does not** reset the pseudo-time |
| — | keeps the domain's `fix`/`sp` and multipoint constraints (`rigidDiaphragm`, `rigidLink`/`equalDOF`, `equationConstraint`) **and** keeps the loads active |

So after `wipeAnalysis()` everything the *analysis* owns must be re-created
(which `run_static_analysis`'s solver setup does), while the *domain* — nodes,
elements, and the SP/MP constraints — survives and must **not** be re-applied.
The pseudo-time is the one trap: a `Linear` time-series scales loads by the
accumulated time, so without `ops.setTime(0.0)` each case would apply its loads
at an ever-growing factor.

The two paths are numerically equivalent for linear cases; `test_case_listing`
pins this for a plain frame and for a model whose tops are tied by a `rigidLink`
MP constraint (the constraint survives `wipeAnalysis` and the re-solved case
matches the rebuild).

## 4. API summary

| Call | Purpose |
|---|---|
| `model.sap_data.patterns_from_case(lc)` | A static case's `{pattern: factor}` map |
| `AnalysisBuilder.run_static_analysis(pattern_scales=…, extract_reactions=…)` | One solve → `{nodal_displacements, reactions, load_reaction_check}`; also cached on `_last_static_results` for the result-aware viewers |
| `AnalysisBuilder.static_element_force_arrays()` | Component-keyed element forces (`fx_i … mz_j`), aligned to the exported geometry |
| `AnalysisBuilder.extract_static_element_forces()` | The same forces keyed by element tag |
| `analysis.linear.run_linear_cases(md, mesh_model, linear_cfg=…, raw_out=…)` | Runs the model's static cases plus any overrides and returns a summary table; `raw_out` collects per-case `{nodal_displacements, element_forces}` |
| `analysis.case_listing.list_static_cases(md, mesh_model=None, config_cases=…)` | The model's static cases as `{case: {pattern: factor}}` — the shape the two runners below consume |
| `analysis.linear.run_static_cases(mesh_model, cases, *, config=…, raw_out=…, should_cancel=…, on_progress=…)` | Runs *only* static cases (no RS/modal pass), with cooperative cancellation polled between cases and a per-case progress hook |
| `analysis.linear.run_case_set(md, mesh_model, cases, *, combinations=…, config=…)` | Solves the cases, reduces the requested combinations, assembles the in-memory archive dict — nothing written to disk |
| `analysis.static.run_static_analysis(…, collect_raw=True)` | The same run wrapped in an `AnalysisResult` whose `data["static_raw"]` holds the writer-shaped per-case results |
| `analysis.combinations.build_combination_results(cases, model=md, envelope_mode=…, return_meta=True)` | Route B: composites in the same payload shape, plus `{group, kind, family, coords}` metadata |
| `io.npz_writer.results_arrays(md, static_results=…, mesh_model=…, case_meta=…)` | Assembles the `{name: ndarray}` archive dict without writing it |
| `io.npz_writer.save_results_arrays(path, arrays)` | Writes an already-assembled dict — the write half of the in-memory seam |
| `AnalysisBuilder.export_results(path, static_results=…, model=md, expand_combinations=True)` | Route B in one call, straight to a file |
| `AnalysisBuilder.export_static_results(path, results, case_name)` | Route A → one force-bearing archive for a single case |

Two behaviours worth knowing before you rely on them:

- **Element forces are read from the current OpenSees domain.**  Call
  `static_element_force_arrays()` (or `export_static_results()`) *immediately*
  after the solve that produced the results — a later static, modal or pushover
  run on the same builder overwrites the domain and the forces with it.
- **`envelope_mode`** chooses how an enveloping combination is expanded:
  `"maxmin"` (the default) yields one maximum and one minimum composite per
  quantity; `"per_path"` yields one composite per referenced branch.  The
  variants and their names are documented in
  [Load Combinations](load_combinations.md) → *Variant metadata*.

## 5. Results: in memory first

A case's **payload** is a plain dict — `{"nodal_displacements": {node_id: [dx…rz]},
"element_forces": {tag: {fx_i … mz_j}}}` — and a composite produced by route B has
exactly the same shape, so the two merge into one mapping
(`{**cases, **combined}`).  That payload is the real boundary; the archive is its
serialization:

| Step | API | Touches disk? |
|---|---|---|
| List | `list_static_cases(…)` — the static cases the model offers | No |
| Solve | `run_static_analysis(…)`, `run_linear_cases(…)`, `run_static_cases(…)`, `run_case_set(…)` | No |
| Combine (route B) | `build_combination_results(…)` | No |
| Assemble | `results_arrays(…)` — the in-memory archive (`run_case_set` returns it) | No |
| Serialize | `write_results_npz(…)`, `save_results_arrays(path, arrays)`, `export_results(…)` | Yes |
| Read | `read_results(path)` → the same dict | Yes |

The read side is deliberately format-independent: `ResultsRepository` — and its
`NpzResultsRepository` implementation — serves cases, per-case arrays, file-level
metadata and display geometry from a `{name: array}` dict, so **a repository can
be built over results that were never written to disk**.  `NpzResultsRepository(dict)`
is the in-memory form, and everything a view needs hangs off it: `cases()`,
`case_meta()`, `as_model()` for the drawable geometry, `nodal_displacements(case)`
and `element_forces(case)` for the deformed-shape and force-diagram overlays, plus
the cheap `has_displacements()` / `has_forces()` pre-checks a UI consults before
offering an action.  The reasoning behind a NumPy-typed boundary is in
[Development Notes](dev_notes.md) → *Results repository and the NumPy-typed seam*.

That assembly is a public function: `io.npz_writer.results_arrays()` returns the
archive as a `{name: ndarray}` dict — the representation `NpzResultsRepository`
serves — and `write_results_npz()` is that plus `save_results_arrays(path,
arrays)`, the write half of the seam.  So **the same dict** can be registered in
memory *or* written, instead of writing an archive and reading it back just to
look at a result.

**The producer side is OpenSees' query API, and the file-recorder door is being
held open.**  Results today come from `ops.nodeDisp` / `nodeReaction` /
`eleResponse` / `nodeEigenvector` and are written by the toolkit — with one
measured exception (RS element forces, whose recorder mode is slower on wall time
but far fewer calls).  A recorder-based ingest is the recorded escape hatch for
very large or many-step models, where per-step accumulation in Python is the
wrong shape: it may be added later, but only as a second **producer** for this
same payload dict, reaching consumers through `ResultsRepository` and living in
`opensees/` — so nothing downstream changes when it arrives.  See
[Development Notes](dev_notes.md) → *Reading results out of OpenSees* and
**P26** in `docs/_pending_work.md`.

**Composites are ordinary cases.**  A combination's composites are stored as
`static/{composite}/…` blocks with the usual per-case arrays, so every plotter and
viewer treats them exactly like a load case.  What distinguishes them is the
identity columns — `static_case_group` / `_family` / `_coords` — which record
which combination a composite came from and which variant it is, so
`SEISM [+RSX]` and `SEISM [-RSX]` cannot be confused.  See
[Results Schema](results_schema.md).

**Units.**  Scale factors are dimensionless and loads are in the model's own unit
system throughout ([Units](units_conversion.md)).  Nothing in this layer converts
units: a case's factors multiply loads that are already in model units, and the
results come back in the same system.

## 6. Worked example — an ultimate case, both routes

```python
from fea_toolkit.analysis.combinations import build_combination_results
from fea_toolkit.analysis.linear import run_linear_cases
from fea_toolkit.io.npz_writer import write_results_npz
from fea_toolkit.io.s2k_parser import SAP2000Parser
from fea_toolkit.opensees.preprocessor import preprocess_model

md = SAP2000Parser("model.s2k").parse().get_model_data()
mesh = preprocess_model(md)

cases: dict = {}

# Route A — a case authored in code: the factored ultimate case, solved once.
# `run_linear_cases` also runs the model's own static cases, so this single call
# yields ULT *and* the model cases (plus their displacements and element forces)
# in `cases`.  Drop the `linear_cfg` to run the model's cases alone.
run_linear_cases(
    md, mesh, linear_cfg={"cases": [{"ULT": {"Dead": 1.4, "Live": 1.6}}]}, raw_out=cases
)

# Route B — expand every combination from those case results.
combined, meta = build_combination_results(cases, model=md, return_meta=True)

# Persistence is a separate step; `{**cases, **combined}` is already the results.
write_results_npz(
    "results.npz", md, static_results={**cases, **combined}, mesh_model=mesh, case_meta=meta
)
```

Note that `ULT` here is a *case*, not a combination: it is one solve of factored
patterns, which is what makes it valid for a nonlinear analysis.  The model's own
combinations come back from `build_combination_results` instead, because they
reduce case results.

## 7. The GUI is the consumer

**Analysis ▸ Run…** (milestone 5 in the [GUI Roadmap](gui_roadmap.md)) is where
this becomes clickable: it lists the model's static cases and combinations — each
case with a **load multiplier** — runs the chosen set on a worker, and shows each
result as a case view.  Because the read seam is dict-based, the in-memory path
above means **no archive is needed to look at a result** — `File ▸ Save results…`
writes one when persistence is wanted.

The Qt-free pieces are the seam: `analysis/case_listing.py` answers *what can be
run*, and `analysis/linear.run_case_set()` answers *run it* — solve the cases,
reduce any combinations, assemble the archive dict.  The dialog is a thin view
over the two.  See `docs/_pending_work.md` → **P27**.

## References

- CSI SAP2000 help — *Load Patterns*, *Load Cases*, *Load Combinations*:
  help.csiamerica.com.  CSI's knowledge base (wiki.csiamerica.com) covers the
  combination operators.  Both are **linked, not reproduced** — see
  [Licence](licence.md).
- [Load Combinations](load_combinations.md) — the combination engine: operators,
  tree building, sign forking, external definition sets, variant metadata.
- [Analysis Helpers](analysis.md) — the `analysis` subpackage's function API.
- [Results Schema](results_schema.md) — array names, case labels and the
  identity columns.
- `docs/_pending_work.md` → **P12** for combination implementation status.


