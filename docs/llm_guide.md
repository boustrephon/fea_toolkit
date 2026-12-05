---
title: "LLM & AI Assistant Guide"
description: "Canonical goal-to-code mapping, full public API surface by domain, key technical constraints, and how to help an engineer interpret a model, its analyses and its results — structured for language model consumption."
status: "complete"
tags: [llm, ai, guide, api-reference, usage, environment]
category: [core-pipeline]
---
# LLM / AI Assistant Guide for fea_toolkit

This document is structured for **language model consumption**. It provides
a canonical mapping from user goals to code, lists the full public API surface
by category, documents key technical constraints, and teaches how to help an
engineer understand a model, its analyses and its results (§3).

---

## 1. Canonical Import Patterns

### 1.1 One-liner: discover the full API

```python
import fea_toolkit
# Then inspect: fea_toolkit.__all__, fea_toolkit.io.__all__, etc.
```

### 1.2 Quick start (4 lines — minimal pipeline)

```python
from fea_toolkit import SAP2000Parser, preprocess_model, AnalysisBuilder
md = SAP2000Parser("model.s2k").parse().get_model_data()
mesh = preprocess_model(md, {"element_type": "elasticBeamColumn"})
builder = AnalysisBuilder(mesh, {}).build_domain()
```

### 1.3 Subpackage imports (by domain)

| Domain | Import | What you get |
|--------|--------|-------------|
| Core model | `from fea_toolkit import SAPModelData, Selection` | Dataclass types + filter |
| I/O | `from fea_toolkit.io import ...` | Parser, NPZ, reports, ground motion |
| OpenSees | `from fea_toolkit.opensees import ...` | Preprocessor, AnalysisBuilder, Tcl export |
| Plotting | `from fea_toolkit.plotting import ...` | 3D views, deformed shapes, force diagrams |
| Analysis | `from fea_toolkit.analysis import ...` | Analysis functions returning typed `AnalysisResult` (modal, static, RS, pushover, NLD) |
| Capacity | `from fea_toolkit.capacity import ...` | Code-specified member capacities (GB 50010, ASCE 41) + DCR |
| Workflow | `from fea_toolkit.workflow import Recipe, Step, run_recipe` | Declarative recipes — verbs (`mesh`, `scale_sections`, `run_static`, `combine`) applied to a `Selection`, saved as JSON and exportable to Python. See `docs/workflow_authoring.md` |
| Model | `from fea_toolkit.model import ...` | Geometry, stories, checks, CSM |
| Utilities | `from fea_toolkit.utils import ...` | Facade over `_unit_scaling`, `_loads_infer`, `_flags`, `_cqc` — units, load inference, CQC |
| i18n | `from fea_toolkit.i18n import ...` | `translate()` / `set_language()` / `clause_display()` — the interface-language shim (see §11) |

---

## 2. Task → Function Reference

### 2.1 Data Ingestion

```
"Parse a SAP2000 model"              → SAP2000Parser(path).parse().get_model_data()
"Parse an ETABS model"               → ETABSParser(path).parse().get_model_data()
"Parse a SAFE model"                 → SAFEF2KParser(path).parse().get_model_data()  # .f2k; .$sf → SAFEDBParser
"Parse any text model"               → load_model_data(path)  # .s2k / .$2k / .e2k / .$et / .f2k / .$sf / .json
"Cache parsed data to JSON"          → parser.to_json(path)   # raw tables, not the model
"Load JSON cache"                    → parser.from_json(path)
"Serialize the model object itself"  → model_to_json(md) / json_to_model(payload, cls=SAPModelData)
"Enrich sections from catalogue"     → SectionLibrary(path).enrich_section(sec)
"Build a model from tables"          → from fea_toolkit.io import build_model_from_tables
"Import a table bundle (JSON)"       → from fea_toolkit.io import read_model_tables
"Import a directory of CSVs"         → from fea_toolkit.io import read_tables_csv
"Export a model to a table bundle"   → from fea_toolkit.io import model_tables_to_dict / write_model_tables
```

### 2.2 Model Topology

```
"Split frames at intersecting nodes" → Preprocessor with config split_elements=True
"Split areas at frame edges"         → from fea_toolkit.model import split_areas_at_frame_edges
"Mesh area elements"                 → from fea_toolkit.model import mesh_area_elements
"Apply edge constraints"             → AnalysisBuilder.build_domain() handles this
"Detect unconnected shell edges"     → from fea_toolkit.model import find_constraint_edges
"Detect wall nodes inside slabs"     → from fea_toolkit.model import find_wall_nodes_inside_slabs
"Remove floating orphan nodes"       → from fea_toolkit.model import remove_floating_nodes
```

### 2.3 Element Selection (for targeted display / export)

```
"Select all braces"                  → Selection.from_brace_sections(model)
"Select areas with specific section" → Selection(element_types=['Area'], sections=['Slab 200mm'])
"Filter by group"                    → Selection(groups=['Moment Frame'])
"Get a self-contained subset model"  → selection.filter_model(md)
```

### 2.4 Analysis

```
"Run linear static"                  → run_static_analysis(mesh_model, md)
"Run modal / eigenvalue"             → run_modal_analysis(mesh_model)
"Run response spectrum (CQC)"        → run_response_spectrum_analysis(mesh_model, modal_result, direction, T_spec, Sa_spec)
"Run pushover"                       → run_pushover_analysis(mesh_model, modal_result)
"Run 4-direction pushover"           → from fea_toolkit.opensees import run_pushover_4dir
"Compute seismic masses (from units)" → builder.compute_seismic_masses()  # g derived from model units
"Extract element RS forces"          → builder.extract_element_rs_forces()

Returned dict keys for run_static_analysis():
  nodal_displacements: Dict[node_id, (dx, dy, dz, rx, ry, rz)]
  reactions:           Dict[node_id, {fx, fy, fz, mx, my, mz}] (if extract_reactions=True)
  load_reaction_check: {applied_fz, reaction_fz, delta} (if extract_reactions=True)
  # Element end forces are NOT returned here.  Use
  # builder.extract_static_element_forces() (element-keyed), or
  # builder.export_static_results(path, results) for a force-bearing NPZ.

Returned dict keys for modal:
  periods:     List[float]
  frequencies: List[float]
  modal_data:  pd.DataFrame with mode, omega, T, mx, my, mz, sum_mx, ...
  mode_shapes: Dict[mode_idx, Dict[node_tag, (dx, dy, dz)]]

Returned dict keys for pushover:
  pushover_curves: Dict[direction, {disp: [...], force: [...]}]
  pushover_results: Dict[direction, raw_step_data]
```

**3D-only**: all analysis workflows run in the OpenSees 3D domain
(`ndm=3`, `ndf=6`).  Planar ("2D") frames are modelled as planar 3D models
with out-of-plane restraints.  **2D OpenSees analyses are used only in
tests** (standalone hand-check benchmarks), never in the toolkit pipeline —
see `.clinerules` §3.11.

### 2.5 Post-Processing

```
"Compute storey displacements"       → from fea_toolkit.model import storey_displacements
"Compute storey drifts"              → from fea_toolkit.model import storey_drifts
"Compute storey shears"              → from fea_toolkit.model import storey_shears
"Compute modal storey drifts (CQC)"  → from fea_toolkit.model import modal_storey_drifts
"Capacity Spectrum Method (ADRS)"    → from fea_toolkit.model import pushover_to_adrs, compute_performance_point
"Mander confined concrete"           → from fea_toolkit.model import mander_confined
```

### 2.6 Checks & Diagnostics

```
"Check model connectivity"          → from fea_toolkit.model import check_model_connectivity
"Check split connectivity"          → from fea_toolkit.model import check_model_connectivity
  (pass after-split model)
"Check mesh connectivity"           → check with after-mesh model
"Check self-weight consistency"     → from fea_toolkit.model import check_self_weight_consistency
"Check brace buckling (Euler)"      → from fea_toolkit.model import check_brace_buckling
"GB 50010 member capacity"          → from fea_toolkit.capacity import moment_capacity, shear_capacity
"GB 50010 wall stress check"        → from fea_toolkit.capacity import wall_shear_check
"ASCE 41 plastic hinge length"      → from fea_toolkit.capacity import hinge_length
"Demand/capacity ratio (DCR)"       → from fea_toolkit.capacity import capacity_dcr
"Singularity diagnosis"             → builder.diagnose_singularity()
```

### 2.7 Visualisation

```
"Plot 3D model (undisplaced)"       → plot_mesh(builder)
"Plot deformed shape"               → plot_deformed_displacement_3d(builder, results, scale=100)
"Plot mode shape animation"         → plot_mode_animation(builder, modal_result)
"Plot force/moment diagrams"         → plot_force_diagram(builder, builder.extract_static_element_forces(), quantity='Mz')
"Plot pushover capacity curves"     → plot_pushover_curve(results)
"Plot capacity spectrum (ADRS)"     → plot_capacity_spectrum(adrs_result)
"Plot storey forces"                → from fea_toolkit.plotting import plot_storey_forces
"Interactive browser viewer"        → plot_interactive_viewer(builder, results)
"Export 3D scene to HTML"           → ModelViewer(...).export_html(path)
"Compare two meshes"                → compare_meshes(mesh1, mesh2)
"Plot model from NPZ"               → from fea_toolkit.io import npz_to_pyvista_frame_mesh
"Load a model (s2k / parsed JSON)"  → from fea_toolkit.io import load_model_data
"Selection from a string"           → Selection.from_string("type=Frame; section=2xR3")
"Exclude elements (everything but X)" → Selection(exclude_sections=['COL'])   # or from_string("NOT section=COL")
"NPZ force diagram"                 → from fea_toolkit.plotting import plot_force_diagram
"Highlight a Selection (yellow)"    → plot_mesh(builder, highlight_selection=Selection(sections=['2xR3']))
"Select joints of a constraint group" → Selection(constraints=['Fix']).get_node_ids(md)
"Highlight a constraint group (red)"  → plot_mesh(builder, node_colors={jid: '#ff2d2d'})  # jids ← md.constraint_assignments
```

### 2.8 Export

```
"Export results to NPZ"             → from fea_toolkit.io import write_results_npz
"Export to HDF5"                    → from fea_toolkit.io import write_results
"Export model to Tcl script"        → from fea_toolkit.opensees import export_mesh_model_to_tcl
"Export to Rhino 8"                 → from fea_toolkit.rhino import RhinoImporter
"Colour Rhino from NPZ"             → from fea_toolkit.rhino import colour_from_npz
"Keep Mesh geometry uncoloured"     → apply_results(..., colour_members=False)
"Stepped result colour scale"       → apply_results(..., scale_mode="stepped", n_steps=9)
"Clip result colour outliers"       → apply_results(..., clip_pct=10)
```

### 2.9 Reporting

```
"Generate a full report"            → from fea_toolkit import generate_report
"Modal summary table"               → from fea_toolkit.io import modal_table
"Section summary"                   → from fea_toolkit.io import section_summary
"Load pattern totals"               → from fea_toolkit.io import load_pattern_totals
"Brace buckling table"              → from fea_toolkit.model import brace_buckling_check
```

---

### 2.10 Model authoring

```
"Start a new model (template)"        → from fea_toolkit.model import new_model
"Build a model programmatically"      → from fea_toolkit.model import ModelBuilder
"Add a node"                          → builder.add_node("1", x, y, z)
"Add a frame / area"                  → builder.add_frame("1", "A", "B", section="COL") / builder.add_area("S1", ["A","B","C","D"])
"Add a material (SI, auto-scaled)"    → builder.add_material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8, si=True)
"Add a material (model units)"        → builder.add_material("Steel", "Steel", E_mod=2.0e8, Fy=2.5e5)
"Register / assign a section"         → builder.add_section(ISection(...)) / builder.assign_section(frame_id, name)
"Add a load"                          → builder.add_distributed_load(...) / .add_point_load(...) / .add_joint_load(...) / .add_area_uniform_load(...)
"Add a load case"                     → builder.add_load_case("WX", "LinStatic", design_type="WIND")
"Add a mass source / group"           → builder.add_mass_source("MS", elements=True, loads=True) / .add_group("Lateral")
"Edit a model as a recipe step"       → recipe.add("add_frames", params={"frames": [{"id": "F1", "node_i": "1", "node_j": "2", "section": "COL"}]}) / recipe.add("add_loads", ...)
"Start a recipe from an empty model"  → recipe.add("new_model", params={"units": {"F": "KN", "L": "m", "T": "C"}})
"Import tables as a recipe step"      → recipe.add("import_tables", params={"path": "tables.json"})
"Assign a section to a selection"     → recipe.add("assign_section", selection, params={"section_name": "COL"})
"Remove a selection of frames"        → recipe.add("remove_frames", selection)
```

`ModelBuilder` allocates OpenSees tags exactly as the parsers do (node / frame /
area tags each from `1`, independently) and rejects a duplicate id / name rather
than silently overwriting it.  `add_material(..., si=True)` authors
strengths/moduli in **SI (Pa)** and scales once to the model's units (§4.6); the
default `si=False` takes values already in model units (the direct-construction
exception).  The working model is `builder.model` (or `builder.build()`); call
`md.apply_material_defaults()` once materials are in place.  Load cases and
combinations round-trip through the table bundle (`build_model_from_tables` /
`model_tables_to_dict`) as `load_cases`, `load_combinations` and the flat
`load_combination_entries` table (§2.1) — so a combination can be edited
row-by-row in a spreadsheet.  See `docs/model_authoring.md`.

---

## 3. Helping an engineer understand a model, its analyses and its results

§2 maps a goal to a function call; this section maps an **engineer's question**
to a *reading*.  The workflow is always **review → analyse → interpret**, and
every limit you quote must come from a named code/clause or from a
`governing_clause` the toolkit computed — never from memory.

### 3.1 Step 1 — Review the model (solver-free, before any analysis)

Start every consultation with the standalone review.  It answers *"is this
model sensible, complete and fully connected?"* and surfaces the modelling
problems that precede a singular stiffness matrix or a silently wrong result:

```bash
python -m fea_toolkit.model.review model.s2k
python -m fea_toolkit.model.review model.s2k --format markdown --out review.md
python -m fea_toolkit.model.review model.s2k --analysis --num-modes 6          # + modal/static confirmation
python -m fea_toolkit.model.review model.s2k --self-weight --brace-buckling    # solver-free physics
python -m fea_toolkit.model.review model.s2k --response-spectrum               # GB 50011 CQC base shear
```

Full reference and every flag: `docs/model_review.md`.

### 3.2 Step 2 — Analyse the case the question needs

Run in increasing sophistication — linear static → modal → response spectrum →
pushover — using the exact calls in §2.  Only run what the question asks for.
This is the *fit-for-purpose* principle in action: use the simplest model that
captures the phenomenon, and escalate to nonlinear only when the screening says
it is needed.  The story θ and the member `B1` screen for **second-order
(geometric) effects only**; **material** nonlinearity (yielding, plastic
redistribution) is triggered independently by strength demand/capacity,
deformation demands and the analysis objective — a case can need nonlinearity
even when θ and `B1` are low.  See `docs/philosophy.md`.

### 3.3 Step 3 — Translate the numbers (evidence-based cheat-sheet)

| Result | How to read it |
|---|---|
| **Modal** — `periods`, `frequencies`, `modal_data` (`mx`/`my`/`mz`/`sum_mx`), `mode_shapes` | The fundamental period describes the structure's dynamic character; `sum_mx`/`sum_my` are the mass participation in each direction.  `--min-participation 1` is a review *display threshold* — it hides low-participation modes from the table, but it is **not** proof that a mode is insignificant.  Before excluding a mode from interpretation, check the response-specific effects for that mode (member forces, displacements, storey drifts).  See `docs/modal_analysis.md`. |
| **Storey drift** — `storey_displacements` / `storey_drifts` / `modal_storey_drifts` | Drift ratio = inter-storey displacement ÷ storey height, computed via a CM-based rigid-body fit.  The toolkit computes the ratio (see `docs/storey_response.md`) but does **not** encode a code limit — quote GB 50011 / ASCE 7 by clause and compare. |
| **Response spectrum** — base shear / overturning / roof displacement (via `model.review --response-spectrum` or `run_response_spectrum_analysis`) | CQC combines the modal responses (reducing to SRSS when modes are well separated); overturning is the moment of the storey shears about the base.  See `docs/model_review.md`, `docs/results_schema.md`. |
| **Pushover** — `pushover_curves[dir] = {disp, force}` → `pushover_to_adrs` → `compute_performance_point` | The capacity curve's plateau is the structure's strength; convert to ADRS and intersect the demand spectrum to read the performance point and ductility demand.  See `docs/pushover_analysis.md`. |
| **DCR** — `capacity_dcr(demand, capacity)` against `moment_capacity` / `shear_capacity` (each returns a `CapacityResult` with `.value`, `.units`, `.governing_clause`, `.clause_key`, and `.governing_clause_display()`) | **DCR ≤ 1 satisfied; DCR > 1 = demand exceeds capacity** — the member is overstressed.  Report the governing clause from the result (render it with `.governing_clause_display()` — §11); don't re-derive it.  See `docs/capacity.md`. |
| **Wall shear** — `wall_shear_check(Nxy, Ny, t, concrete, units)` returns a `WallShearCheckResult` with stress-check fields `.tau`, `.sigma`, `.tau_limit`, `.sigma_limit`, `.ok_shear`, `.ok_normal` | Compare the in-plane stresses against their limits: `tau ≤ tau_limit` (`.ok_shear`) and `sigma ≤ sigma_limit` (`.ok_normal`).  It is a stress check, not a `CapacityResult` — it has no `.value` / `.governing_clause` / `.governing_clause_display()`.  See `docs/capacity.md`. |
| **Euler brace buckling** — `check_brace_buckling` / `brace_buckling_check` (`P_cr`, `P_demand`, `ratio`) | `ratio = demand / P_cr`; approaching 1 means buckling governs.  The checker flags `ratio > 0.5` as worth attention. |
| **Self-weight consistency** — `check_self_weight_consistency` (`expected`, `applied`, `discrepancy`, `passed`) | `expected` is computed from section geometry × unit weight, `applied` from the load totals.  A large `discrepancy` is a *model bug* (missing/mis-scaled self-weight), not an analysis artefact. |
| **Connectivity** — `check_model_connectivity` (`orphan_nodes`, `shell_only_base_nodes`, `duplicate_coords`, `zero_area_sections`, `floating_components`, `n_components`) | These are the defects that make the stiffness matrix singular — fix them before analysing.  A `floating_components` entry is a *disconnected sub-assembly* (e.g. a pile-cap shell whose corner joints reach no frame/link/constraint/restraint). |
| **Load/reaction equilibrium** — `run_static_analysis(extract_reactions=True)` → `load_reaction_check` (`applied_fz`, `reaction_fz`, `delta`) | `delta ≈ 0` checks **vertical** force balance only (applied vs. reacted `Fz`) — it does **not** check horizontal force or moment balance.  A large `delta` means a vertical load was missed or double-counted. |

### 3.4 Where the results live

- **In-process**: the result dicts returned by each `run_*` (keys in §2).
- **On disk**: `write_results_npz()` / `builder.export_results()` → the unified
  NPZ schema (`nid`/`eid`/`mid`/`dof`/`end`/`step`), read back with
  `read_results_npz()` for standalone plotting — `docs/results_schema.md`.

### 3.5 Guardrails for the consultative role

- **Cite, don't invent.**  Quote limits with the code and clause, or the
  `governing_clause` / `clause_key` the capacity module already attached
  (render it with `.governing_clause_display()` — never machine-translate a
  clause citation, §11).  Do not assert a threshold the toolkit does not
  compute.
- **Units first.**  Results are in the model's unit system (`md.units`); derive
  gravity with `g_from_units()` — never hardcode (§5).
- **Consistency ≠ compliance.**  A passing review means *internally coherent*,
  not *code-compliant* — say so, and defer design decisions to the engineer.
- **Never reproduce CSI material.**  Cite/link SAP2000®/CSI® documentation;
  never paste manual text, tables or figures (`.clinerules` §5.8).

---

## 4. Visualisation Dispatch Rules

| Input type | What to call |
|------------|-------------|
| `AnalysisBuilder` instance + results dict | `plot_mesh(builder)`, `plot_deformed_displacement_3d(builder, results)` |
| NPZ file path | `read_results_npz(path)` → data dict → `npz_to_pyvista_frame_mesh(data)`, `plot_force_diagram(data, quantity="Mz")` |
| Results dict only (no builder) | Use NPZ path as intermediate — write to NPZ, then read back for plotting |
| `MeshModel` + `SAPModelData` | `plot_mesh(builder)` (builder wraps both) |

All plot functions gracefully degrade to a warning if PyVista is not installed.

### 4.1 PyVista animation timer — verified contract

`plotter.add_timer_event(max_steps, duration, callback)` — the keyword is
**`duration`**, never `interval`, and the callback always receives exactly one
argument (`step`).  PyVista renders each frame itself, so a callback registered
through `add_timer_event` must **not** call `plotter.render()`.
`_add_animation_timer` (in `plotting/viz_common.py`) returns `True` when PyVista
owns the timer and `False` on the raw VTK `AddObserver("TimerEvent")` fallback —
that path does not render, so the caller renders there.  Read
`docs/dev_notes.md` → *PyVista animation timer* before changing it: this API has
already caused one frozen-animation bug by a guessed keyword.

---

## 5. Known OpenSeesPy Constraints

### 5.1 Nonlinear element choice (steel frames) — `docs/modeling_guidance.md` (guidance, not rules)

The single most important modeling heuristic, distilled from the benchmark
verification: **force-based elements (`beamWithHinges`, `forceBeamColumn`,
`nonlinearBeamColumn`) invert the element flexibility matrix and fail at both
the too-soft and too-stiff extremes of member stiffness**, while the
displacement-based **lumped hinge** (`elasticBeamColumn` + `zeroLength`
springs) has been the robust default across the whole stiffness range. This is
**guidance, not rules** — we are still learning, and the benchmarks are evidence
of what has *been considered* to work, not proof of optimality. Before choosing
elements or a hinge formulation for a nonlinear model, consult
`docs/modeling_guidance.md` — it also covers the cyclic-law choice (`Hysteretic`
robust, `Clough` degradation unstable on strong records), damping anchors, and
a non-convergence debugging table.

- Too soft (small `I`) → "could not invert flexibility" at **build**.
- Too stiff (large `I`, base/foundation members) → the same message at a **load
  step** (an element that builds is not guaranteed to run).

### 5.2 Broken features
- **8-argument trapezoidal `eleLoad`**: broken in OpenSeesPy 3.8.0.0.
  Toolkit decomposes non-uniform loads into 4 partial-span uniform segments.
- **`Corotational` geomTransf + `eleLoad`**: does not work in 3D. Warning emitted.
- **`Bilin` uniaxial material is deprecated — use `IMKBilin`.**  OpenSees warns
  ``DO NOT USE THE "Bilin" MATERIAL, IT HAS BEEN REPLACED. Use "IMKBilin" or
  "HystereticSM" INSTEAD.``  The old `Bilin` argument list no longer works.
  Target `IMKBilin`'s 21-arg signature
  (``Ke dp_pos dpc_pos du_pos Fy_pos FmaxFy_pos FresFy_pos dp_neg dpc_neg du_neg
  Fy_neg FmaxFy_neg FresFy_neg Lamda_S Lamda_C Lamda_K c_S c_C c_K D_pos D_neg``),
  all strengths/deformations positive.  `IMKBilin`'s post-capping stiffness is
  ``K_pc = −Fcap/dpc``, so map the calibrated ``θpc → dpc = mc_my·θpc/(mc_my−res)``.
  See `docs/imk_deterioration_model.md` §4.

### 5.3 Recommended brace modelling
- **Static pushover**: `Truss` + `Hysteretic` (Approach B) — robust, asymmetric.
- **Dynamic**: `Truss` + `Hysteretic` + `Fatigue` — wrap with `brace_fatigue=True`.
- **Do NOT use** Approach A (subdivided beam-column) — gravity convergence fails.

### 5.4 Element type → load support

| Element | Uniform load | Partial uniform | Trapezoidal |
|---------|-------------|----------------|-------------|
| `elasticBeamColumn` ✅ | ✅ | ✅ | ❌ (decomposed) |
| `forceBeamColumn` ✅ | ✅ | ✅ | ❌ (decomposed) |
| `dispBeamColumn` ✅ | ✅ | ✅ | ❌ (decomposed) |
| `nonlinearBeamColumn` ✅ | ✅ | ✅ | ❌ (decomposed) |

### 5.5 Other constraints
- Always derive `g` from units via `fea_toolkit.utils.g_from_units(units)`.
  Never hardcode `9.81`.
- Type stubs for OpenSeesPy live in `typings/openseespy/opensees/__init__.pyi`.
  Pylance must have `python.analysis.stubPath` pointed there.

### 5.6 Solver convergence (RC models with LayeredShell walls)

RC models with LayeredShell walls (resolved via the Preprocessor's
``shell_layers`` config) can fail the **gravity stage** with two distinct
OpenSees error signatures:

| Symptom | Root cause | Practical fix |
|---|---|---|
| `Norm ≈ 1.000e-4` vs tol `1e-4` — repeated "analyze failed" | Near-miss tolerance: the residual sits just above `solver_test_tol` due to floating-point noise at the `LayeredShell` stiffness floor | Relax `solver_test_tol` to `2e-4` |
| `Norm = NaN` during the gravity step | Sudden LayeredShell stiffness shock when shells activate in a single `LoadControl` step | Ramp gravity with `gravity_num_substeps: 10` |
| `Norm = NaN` during the gravity step (Elwood limit-state columns) | Inflated `P_g` collapses the shear limit surface to a zero `LimitState` backbone, or the `LimitState` material's known fragility | Check `_derive_gravity_axial_loads()` / supply `column_gravity_loads`; use the CenterCol recipe (`solver_constraints: "Penalty"`, `solver_system: "ProfileSPD"`, `gravity_num_substeps: 5`) — see `docs/shear_failure_modelling.md` Phase 3 |
| `Norm = NaN` at push step 1 on a **large** model (> ~5,000 equations) | `solver_system: "BandGen"` banded factorisation breaks down (wide bandwidth → slow AND numerically fragile; Newton stalls then NaN) | Set `solver_system: "UmfPack"`. The builder auto-selects `UmfPack` above 600 nodes unless set explicitly. See `docs/pushover_analysis.md` and Portwood Digital (Feb 2026) |
| `numeric analysis returns 1` (UmfPack zero pivot) at **random** steps — LayeredShell smeared-crack walls | The `ConcreteS`/`J2PlateFibre` tangent is exactly singular at crack formation (perfectly plastic `J2PlateFibre` with `Hkin=0` → zero eigenvalue after yield) | Rebar hardening `Hkin ≈ 1 % E`; if still marginal, model walls elastically (nonlinear fibre frames retained). Push loop stops cleanly on `-2` integrator failure. See `docs/pushover_analysis.md` |

**Theory**

The LayeredShell elements used for nonlinear RC walls (via
``nd_materials``) have a much lower stiffness at zero load than
elastic elements.  When the full gravity combination (dead + live) is
applied in a single ``LoadControl(1.0)`` step, the strain jumps from 0
to the full service level in one increment — the tangent stiffness
evaluation at the unloaded state produces a near-singular system and
the Newton iteration diverges to NaN.  Substepping (``gravity_num_substeps``
> 1) replaces the single big jump with a sequence of small, stable
increments that each converge on the first Newton iteration.

Separately, the solver convergence test compares the residual norm
against an absolute tolerance.  For full-building models with kN-m
units, a residual of exactly 1.000e-4 can sit marginally *above* a
tolerance of 1e-4 due to round-off — OpenSees reports this as a
failure even though the state is physically converged.  Relaxing the
tolerance by a factor of 2 eliminates these near-miss failures without
affecting accuracy.  **That ``2e-4`` value is a ``NormUnbalance``
tolerance for kN-m units only — it is not a general target.**
``NormDispIncr`` (a displacement-increment test) and any other unit
system need their own tolerance chosen from the desired per-DOF
accuracy, not from this round-off near-miss.

**Practical points (LLMs: follow these rules)**

1. **Always** include ``"solver_test_tol": 2e-4`` and
   ``"solver_test_max_iter": 1000`` in the config for RC + LayeredShell
   pushover runs.  The ``2e-4`` value is a ``NormUnbalance`` tolerance for
   the documented kN-m unit system **only**; ``NormDispIncr`` (and other unit
   systems) require a separately chosen tolerance based on the desired
   accuracy — see `docs/pushover_analysis.md`.
   Note: the default **primary** pushover test budget is 20
   iterations; the per-step automatic fallback (relaxed
   ``NormUnbalance`` + ``ModifiedNewton -initial``, see
   `docs/pushover_analysis.md` §2.2) uses a separate **1000**-iteration
   budget.  Setting ``solver_test_max_iter: 1000`` in the config
   **intentionally overrides the primary budget from 20 to 1000** —
   for RC + LayeredShell this gives the Cholesky zero-pivot path
   enough Newton iterations to converge in the primary solver so the
   algorithm-switching fallback is not needed.
2. ``gravity_num_substeps`` — omit the key to accept the
   ``AnalysisBuilder`` automatic value: 1 for frame-only models, and
   ``AnalysisBuilder.LAYERED_SHELL_GRAVITY_SUBSTEPS`` (= 10) when the
   mesh contains LayeredShell sections (auto-detected).  Set the key
   explicitly **only** to choose a different substep count (e.g.
   ``"gravity_num_substeps": 20``).
3. **Verify** the run log shows zero failures:
   `grep -c "analyze failed" run.log  # → 0`.
4. If a run still fails after these settings, the builder's built-in
   per-step fallback (relaxed ``NormUnbalance`` tolerance +
   ``ModifiedNewton -initial``, then restore the primary settings)
   automatically kicks in for the pushover loop — no manual intervention
   needed.  The gravity stage additionally adapts by halving/quartering
   the load increment on failure.
5. Use the ``venv_opensees`` Python environment for these models — the
   stock interpreter produced NaN results in the LayeredShell gravity
   stage.

Full theory and worked example: `docs/pushover_analysis.md`
→ *Gravity convergence (LayeredShell RC models)*.

### 5.7 Convergence error codes (`-2` vs `-3`) and √N tolerance scaling

The integer returned by ``analyze`` is a *hint*, not a diagnosis — read the
failure **stage** (build, gravity, or a lateral/transient step) and the
**accompanying solver message** before touching any setting, because the same
code can mean different things (cross-checked against the community survey in
`docs/modeling_guidance.md` §8):

| Return code | Typical signature | Meaning | Fix |
|---|---|---|---|
| `-2` | usually `…factorization failed, matrix singular U(i,i) = 0` (then `Integrator failed at iteration: 0`) | An **integrator / factorization failure** — most often a singular tangent (a rigid-body mode, unconnected DOF, or wrong connectivity makes it singular before any iteration), but `-2` can also occur **without** a singular matrix when the integrator fails for another reason — e.g. `DisplacementControl::newStep()` prescribing zero displacement at an uncoupled control DOF. | Read the message: a *singular matrix* points to a model problem — check boundary conditions and connectivity, and run a modal analysis to surface the free/rigid mode. A non-singular failure is **not** solver-only — check the integrator inputs (the load/control pairing, e.g. a zero displacement at an uncoupled control DOF) and the preceding model-update messages before choosing a remedy. |
| `-3` | `CTest*::test() - failed to converge … analyze failed, returned: -3` | A **failed convergence test** at this step — but a singular linear solve inside `solveCurrentStep()` can also surface as `-3`, so the code alone does not prove the iteration merely missed tolerance. | Read the messages **and the stage**.  A singular matrix at **build or the initial (unloaded) state** is an *initially singular model* — check boundary conditions and connectivity, and run a modal analysis (do **not** tune convergence).  A singular matrix that appears **during gravity loading** is a different case: it is a *load-induced* singularity, not an unloaded one — assess it as possible physical instability or material failure (an element losing stiffness once gravity is applied) before recommending model corrections.  Only call it load-induced after confirming the **unloaded tangent was nonsingular** *and* that the singularity emerges during gravity loading: a changed trial state alone is **not** evidence of a load-induced singularity.  Do **not** assume a singular matrix at the **first Newton iteration** of the first gravity `analyze` step is the unloaded tangent — `LoadControl` applies the load increment (and a `Transformation` constraint handler may modify the trial state) *before* that solve, so the trial state has usually already left the unloaded configuration.  When `LoadControl` or `Transformation` may change the trial state before the solve, assess the zero-load behavior separately (e.g. a modal / eigenvalue analysis at zero load) rather than inferring it from the failing solve.  A singular matrix that appears **only during a nonlinear step** — and does not recover with a smaller increment — is usually the *structure* reaching physical instability, not a modelling defect — check for member yielding, strength/ductility capacity exhaustion and incipient collapse (a lost lateral-resistance mechanism, a hinge entering its descending branch) before recommending model corrections.  A singular **trial state** is not itself proof of instability, and converging at a smaller step is **not** proof of stability: retry with a **smaller load increment** — or, for a transient analysis, a **smaller time step** — purely as a *diagnostic*.  A trial-state failure that converges at a smaller step only shows that smaller step's trial state was well-conditioned; before concluding the structure is stable, continue the analysis to the **original target** and assess the response (member forces, drifts, any hinge entering its descending branch) — the smaller step may merely defer the same instability.  Keep smaller time steps as that diagnostic for singular transient trial states; reserve algorithm changes and tolerance relaxation for a solve that is genuinely non-singular and merely missed tolerance — keep any tolerance change restricted to that genuinely non-singular miss, checking the material models first (`modeling_guidance.md` §6). |

**Tolerance scaling (√N).**  The convergence test compares the 2-norm of a
residual or displacement vector against an absolute tolerance.  With residuals
spread over ``N`` equations the norm grows roughly as ``√N``, so a fixed norm
tolerance is much stricter on a large model.  Scale the norm tolerance by **√N**
(a ballpark ``N`` is fine) to keep the per-DOF accuracy unchanged — the default
``1e-8`` is already far tighter than physically necessary.  The
``solver_test_tol: 2e-4`` figure from the RC + LayeredShell section above is a
``NormUnbalance`` target for kN-m units, **not** a general value: a
``NormDispIncr`` test or a different unit system needs its own tolerance chosen
from the desired accuracy.  Use ``NormDispIncr`` instead of ``NormUnbalance`` for very stiff members
or the ``Penalty`` constraint handler, whose penalty forces enter the residual
norm.

### 5.8 Solver selection: avoid `BandSPD` on fully-constrained patch tests

**Rule (LLMs: follow this)**: when a test or script builds a *single
element* (or a rigid-body-singular patch) where **every node DOF is
either fixed or prescribed by an `sp` command** — leaving **zero free
equations** — do **NOT** use `ops.system("BandSPD")`.  `BandSPD`
delegates to LAPACK `DPBSV`, which does not check for a zero-equation
system and fails with the misleading error:

```
BandSPDLinLapackSolver::solve() - OpenSees code error
On entry to DPBSV , parameter number  8 had an illegal value
```

This is a **known OpenSees limitation** (M. Scott, *"Most Solvers Can Be
Marplots"*, Aug 2020): only `UmfPack` checks for zero equations and
handles that case.  Use `ops.system("UmfPack")` instead — for a linear
static analysis the solver choice does not change the results.

This exact situation occurs in
`tests/test_layered_shell.py::TestShellForceResultants::test_record_step_layered_shell_shear_resultant`:
all four nodes of the single `ShellNLDKGQ` element are fully constrained
(`fix` on nodes 1–2, `fix` + `sp` on nodes 3–4) so the solver sees zero
free equations — the test intentionally uses `UmfPack`.  It also matches
the real Project B shear-wall wall type (`ShellNLDKGQ` + 5-layer
`LayeredShell`), which needs 6-DOF nodes and drilling stiffness.
Prescribing the full boundary field (`ux = γ₀·y`, `uy = 0`) on a single
element therefore requires `UmfPack`.

### 5.9 Pushover fallback algorithm chain

The pushover runner (`_runner_pushover.py`) builds a fallback algorithm chain
(`[Newton, NewtonLineSearch, ModifiedNewton -initial, KrylovNewton]`).  Only the
primary algorithm is in effect when `analysis("Static")` is constructed; the
remaining members are installed later, one per attempt, through `setAlgorithm()`
(the `ops.algorithm` command), and each takes effect on the next `analyze(1)`.
So the chain *does* fire — after the primary Newton fails a step, the loop
selects `NewtonLineSearch` before the next `analyze(1)`, then
`ModifiedNewton -initial`, then `KrylovNewton` (OpenSees lets the algorithm be
changed during an analysis, so re-creating `analysis("Static")` is *not*
required).  Two observations (both from the Duong flexure-shear benchmark,
2026-12-01) still bound what this chain can achieve:

1. **Quasi-Newton / line-search algorithms diverge force-based elements.**  When
   `fiber_element_type` is `forceBeamColumn` / `nonlinearBeamColumn` /
   `beamWithHinges`, switching to `KrylovNewton` or `NewtonLineSearch` makes the
   element's internal state determination fail
   (`ForceBeamColumn3d::update - failed to get compatible element forces`).
   That is why the *static* runner restricts its chain to Newton-only for
   force-based elements via `_uses_force_based_elements()`.
2. **Adaptive step-halving (re-creating the `DisplacementControl` integrator
   mid-push) was observed to unload the structure.**  On the Duong model the load
   factor dropped 345 → 18 → −279 when the integrator was re-created.  That is a
   benchmark observation, not an OpenSees API contract — it does not by itself
   establish that the displacement target was reset.  The *static* runner's
   `LoadControl` load factor lives on the domain instead, so its substep-halving
   resumes monotonically.

**Rule (LLMs: follow this):** do **not** add adaptive step-halving to the push
loop by re-creating the `DisplacementControl` integrator — the benchmark shows it
unloading rather than halving monotonically.  The benchmark-validated pushover
recovery is *primary Newton + the relaxed-test fallback* (`NormUnbalance` +
scaled tolerance + 1000 iterations): switching the convergence test takes effect
without re-creating the analysis, so it is the one fallback that works.  A proper
adaptive pushover (algorithm switching + step-halving) needs a
`while control_disp < max_disp` loop with monotonic displacement tracking —
tracked as P55 in `docs/_pending_work.md`.

---

## 6. Selection Patterns (for targeted visualisation)

### 6.1 Basic filtering
```python
from fea_toolkit import Selection

# Combine criteria: AND across fields, OR within lists
sel = Selection(
    element_types=['Frame'],
    sections=['IPE 300', 'IPE 400'],
    groups=['Moment Frame'],
)
frame_ids = sel.get_frame_ids(model)
```

### 6.2 Excluding elements
Prefix any `KEY=VALUE` clause with `NOT` to remove the matching elements.  The
dataclass form is the mirror `exclude_*` field — `NOT section=COL` is exactly
`Selection(exclude_sections=["COL"])`.  The string form is for **text entry**
(GUI selection field, CLI `--select`, recipe JSON); the dataclass form is for
**Python code**.  They are the same object:

```python
# "Everything except the columns" — no positive filter, one exclusion
Selection(exclude_sections=["COL"])
Selection.from_string("NOT section=COL")     # same object

# NOT negates exactly the one clause after it:
Selection.from_string("type=Area NOT section=Roof slab")  # areas, minus Roof slab
Selection.from_string("NOT section=COL NOT type=Area")    # remove both sets (union)
```

**Combine a positive criterion with a negative one** — they AND together — when
you want a subset *minus* a specific case:

```python
# All C30 material, but NOT the DUMMY section
Selection(materials=["C30"], exclude_sections=["DUMMY"])
Selection.from_string("material=C30 NOT section=DUMMY")
```

A value named `NOT` is written after `=` (`section=NOT`) and is never confused
with the keyword.

### 6.3 Create a standalone subset model for plotting
```python
subset = sel.filter_model(model)
# subset now contains only selected elements + their dependencies
# Can be parsed into a new AnalysisBuilder or exported
```

### 6.4 Typical use cases
- Show only lateral system: `Selection(groups=['Lateral'])`
- Show only braces: `Selection.from_brace_sections(model)`
- Show only areas: `Selection(element_types=['Area'])`
- Show everything except a section: `Selection(exclude_sections=['COL'])`

---

## 7. Architecture Rules (Do NOT Violate)

| Rule | Why |
|------|-----|
| Never import `ops` in `model/` subpackage | Model code must be OpenSees-free |
| Never mutate `MeshModel` from `AnalysisBuilder` | Builder is one-way: reads frozen topology + modelling specs, emits the OpenSees domain, writes nothing back (no adding nodes / re-pointing elements) |
| Never put analysis logic in `builder.py` (Tcl export only) | Legacy; use `analysis_builder.py` |
| Never use 8-arg trapezoidal `eleLoad` | Broken in OpenSeesPy |
| Never hardcode `9.81` for gravity | Must derive from model units |
| Never hardcode English in new user-facing strings (report / GUI / error / caption) | Route them through `fea_toolkit.i18n.translate()` (alias `tr`); English is the msgid and the fallback — see §11 |
| Never machine-translate a clause citation or code identifier | Clause keys / config keys / dataclass field names / NPZ keys stay English & stable; render the clause *display* from the catalog (`clause_display()` / `governing_clause_display()`) — see §11 |
| Always call `ops.wipe()` in test teardown | OpenSees global state persists |
| Use `field(default_factory=...)` for mutable defaults in dataclasses | Prevents shared mutable state |
| Use PEP 585 built-in generics (`dict`, `list`, `tuple`, `set`) in annotations; import only `Optional`/`Union`/`Any`/`ClassVar`/`NamedTuple`/`TYPE_CHECKING` from `typing` | Python 3.9 floor already supports PEP 585; ruff `UP006`/`UP035` flag `typing.Dict`/`List`/`Tuple`/`Set` |
| Never add `ndm`/`ndf` dispatch to the main workflow | Analysis is 3D-only (`ndm=3`, `ndf=6`); 2D OpenSees is test-only (`.clinerules` §3.11) |
| Always catch `RuntimeError` from `AnalysisBuilder.run_static_analysis()` when non-convergence is acceptable | Raises on non-convergence (since commit `ba891f50`); never returns empty dicts on failure — see §8 |
| Never `git push --mirror`, a wildcard refspec, `git bundle --all`, or share the repo folder including `.git` | Publishes the local-only `refs/cline/checkpoints/*`, which snapshot client data from `local/`/`data/`; the repo is public — see `.clinerules` §6.4 |
| Don't disable or prune Cline's checkpointing unprompted | It is the per-step undo for LLM edits |

> Push branches and release tags only.  Sanity check: `git ls-remote origin | grep -F 'refs/cline/checkpoints/'` must be empty, and a `git ls-remote` that errors means verification failed — never read a broken query's empty output as clean.

---

## 8. Quick Debugging

### 8.1 ImportError
```python
# If fea_toolkit is not installed via pip:
import sys; sys.path.insert(0, "src")
from fea_toolkit import SAP2000Parser  # now works from repo root
```

### 8.2 Document missing
```
# docs/llm_guide.md  ← you are here
# docs/documentation_index.md ← full documentation index with tags
# examples/README.md ← example scripts index
# Planning spine (one owner per fact — .clinerules §7.4):
#   benchmark_register.md = index/status
#   benchmark_roadmap.md  = plan (build order + candidate sources)
#   _pending_work.md      = sequencing/status (active work log)
#   history/_done_log.md  = completed work (archive)
```

### 8.3 OpenSeesPy not found
```python
from fea_toolkit import ops_version
print(ops_version())
# Returns e.g. "3.8.0.0"
```

### 8.4 Plotting fails silently
```python
# Install optional deps:
pip install pyvista matplotlib
```

### 8.5 `ModuleNotFoundError: No module named 'pandas'`

pandas is an **optional** extra (`[report]`), so the library never imports it
eagerly: `import fea_toolkit` works in a pandas-free interpreter and only a
pandas-backed helper raises `RuntimeError` naming the missing package.

```bash
# Library use — install the extra you need:
pip install -e ".[report]"
```

* **Tests**: CI installs `".[report,mesh-remesh]"`, so a test module that
  exercises pandas-backed helpers imports `pandas` at module level (e.g.
  `tests/test_storey_response.py`); a test that must *also* collect on a
  minimal install uses `pytest.importorskip("pandas")` at the point of use.
* **Do not** work around it with `__import__("pandas")` or an unguarded
  function-local `import pandas`.

Full policy: `docs/dev_notes.md` → *Optional dependencies in tests — the pandas
policy*.

### 8.6 Animation runs but the window only redraws on click

The timer fell back to the raw VTK observer, which never repaints.  Check
`_add_animation_timer` in `plotting/viz_common.py`: the PyVista call must pass
`duration=`, not `interval=` — no PyVista release has ever accepted `interval`.
A `True` return means PyVista's timer took it (and renders each frame); `False`
means the caller must call `plotter.render()` itself.  See
`docs/dev_notes.md` → *PyVista animation timer*.

### 8.7 Wrong interpreter / environment (LLM tool shells)

Tool shells do **not** inherit an activated venv — ``python3`` may resolve to a
base/miniforge interpreter rather than the project environment.  For any
OpenSeesPy-dependent run or validation, use the canonical environment
explicitly:

```bash
# The project's dev/validation environment (Python 3.12, openseespy 3.8.0.0).
# Point VENV at the project virtualenv explicitly (substitute your own path):
VENV="/path/to/your/venv"

# Run the example with the venv interpreter:
"$VENV/bin/python" examples/foo.py

# ...or activate it first:
source "$VENV/bin/activate"
```

Confirm the interpreter and OpenSeesPy version actually in use before trusting
results (identical openseespy version across environments → equivalent FEA
results; differing versions → re-validate):

```bash
"$VENV/bin/python" -c "import sys, fea_toolkit; print(sys.executable); print(fea_toolkit.ops_version())"
```

### 8.8 Why a plain `pytest` run skips ~237 tests

A Qt-less interpreter (no `[gui]` extra — `pyvistaqt`/`PySide6`/`qtpy` absent)
skips every `needs_gui` test (~235 of them) plus the `rhino3dm` and `tabulate`
`importorskip`s, so `pytest -q` there reports **"~237 skipped"**.  That is the
marker gate doing its job, not breakage: install the `[gui]` extra
(`pip install -e ".[gui]"`) and the same run drops to **1 skip** (`rhino3dm`,
an optional Rhino-8-only dependency).  CI encodes this split deliberately — the
`lint-and-test` matrix job does not install the extra, and a dedicated headless
`gui` job runs `tests/test_gui_*.py`.  See `.clinerules` §5.5 and
`tests/conftest.py`.

### 8.9 `run_static_analysis()` raises `RuntimeError` on non-convergence

Since commit ``ba891f50``, ``AnalysisBuilder.run_static_analysis()`` **raises
``RuntimeError``** when the solve does not converge (it used to return an empty
dict).  Do **not** assume empty dicts on failure.  Where non-convergence is an
expected/acceptable outcome (failure-reproduction examples, per-direction
pushover sweeps), catch it explicitly:

```python
try:
    grav = builder.run_static_analysis(extract_reactions=True)
except RuntimeError as exc:
    # documented non-convergence — handle and continue
```

Reference pattern: ``src/fea_toolkit/opensees/pushover.py`` and
``examples/wall_pushover_fsam_layered.py``.

### 8.10 Stale installed `fea_toolkit`

Examples import the package from source via a ``sys.path`` shim, which can mask
an outdated pip-installed copy.  If behaviour looks stale, verify which copy is
loaded and resync:

```bash
"$VENV/bin/python" -c "import fea_toolkit; print(fea_toolkit.__file__); print(fea_toolkit.__version__)"
"$VENV/bin/python" -m pip install -e .   # editable — tracks the working tree
```

---

## 9. Contributor backlog — add usage examples to function docstrings

> **Complete (2026-10).**  All six items below have ``Examples:`` blocks now:
> items 4–5 landed in `a927369c`, items 1 and 6 in `4e78ad47`, and items 2–3
> across both commits (all dated 2026-10-11; `ad2d0d35` added none).
> This section is retained as the historical task list; no item is open.

The following modules have Google-style docstrings with ``Args:`` and
``Returns:`` but, at the time this list was written, **no usage examples**.
Adding a ``Examples:`` block to key public functions dramatically improves LLM
output quality (pattern-matching from docstring examples is one of the most
reliable ways LLMs produce correct code).

Priority order for adding docstring examples:

1. ``src/fea_toolkit/opensees/analysis_builder.py`` — all ``run_*()`` methods
2. ``src/fea_toolkit/plotting/viz_model.py`` / ``src/fea_toolkit/plotting/viz_pushover.py`` — the ``plot_*()`` functions (``viz.py`` is now a re-export facade)
3. ``src/fea_toolkit/model/storey_response.py`` — storey-level methods
4. ``src/fea_toolkit/io/npz_writer.py`` — ``write_results_npz()``
5. ``src/fea_toolkit/model/selection.py`` — ``filter_model()``, ``from_brace_sections()``
6. ``src/fea_toolkit/model/geometry_frames.py`` (``split_elements()``) / ``src/fea_toolkit/model/geometry_mesh.py`` (``mesh_area_elements()``) — ``geometry.py`` is now a re-export facade

Example format to follow (from existing docstrings):

```python
def plot_mesh(builder, **kwargs):
    \"\"\"Plot the structural model in 3D.

    Args:
        builder: ...

    Examples:
        >>> from fea_toolkit import AnalysisBuilder, plot_mesh
        >>> builder = AnalysisBuilder(mesh, {}).build_domain()
        >>> plot_mesh(builder)
    \"\"\"
```


---

## 10. Desktop GUI (the `[gui]` extra)

The desktop app lives under `fea_toolkit/gui/` and is **Python 3.10+**, shipped
via the `[gui]` extra (`qtpy`, `PySide6`, `pyvistaqt`) — the core package never
imports it, and `import fea_toolkit.workflow` must not load OpenSees or Qt.  It
is a **thin shell** over the two-stage pipeline: it imports, displays and runs,
but never reimplements analysis or topology.

### 10.1 Where the code lives

| Concern | Module | Notes |
|---|---|---|
| Bootstrap + identity | `gui/app.py` | `APP_NAME`, `APP_MISSION`, `configure_application()`, the macOS Application-menu retitle, the `fea-gui` entry point |
| The main window | `gui/main_window.py` | menubar / toolbars / docks, drag-and-drop routing, Help ▸ About, `open_project_path` |
| Controllers (Qt-free logic) | `gui/controllers/` | `selection.py`, `settings.py`, `context_snapshot.py`, `colour_by.py`, `view_registry.py` |
| Dialogs & views | `gui/views/` | `analysis_dialog.py`, `recipe_panel.py`, `verb_help_dialog.py`, `benchmark_library_panel.py`, … |
| Project bundle | `gui/project.py` | Qt-free / OpenSees-free save & load of a `.zip` session |
| Doc / DOI URLs | `gui/doc_links.py` | `DOCS_URL`, `doc_url()`, `doi_url()` — the single spelling of a link |

### 10.2 Goal → code

- **Add a menu action** → register it in `MainWindow._make_actions()`
  (`self._actions`), then wire it in `_build_menubar()`.
- **Add a dialog / panel** → a class in `gui/views/`, opened from a
  `MainWindow` handler; keep its *logic* Qt-free where possible.
- **Add an operation the GUI performs** → it must be a `workflow` *verb* (a
  step in a recipe), so a menu action at most *presets* a step and runs the
  recipe — never a second code path (`.clinerules` §3.12, anti-pattern 17).
- **Open documentation / a DOI** → `doc_links.doc_url()` / `doi_url()`, never a
  hand-written URL.
- **Drag-and-drop a file** → `MainWindow._drop_targets()` /
  `_is_droppable()` / `_open_dropped_files()` route by suffix to
  `open_results_path` (NPZ/H5), `open_project_path` (`.zip` / `.fea`) or
  `open_path` (model files); the drop handlers are thin wrappers over plain
  testable helpers.

### 10.3 Constraints

- **Lazy heavy imports**: `gui/project.py` and the `workflow` verbs import
  nothing heavy at module scope — OpenSees / PyVista / matplotlib load inside
  the function that uses them, so a GUI can render a verb's parameter form
  before a model is open.
- **3-D only**: the GUI drives the 3-D `AnalysisBuilder` path (`.clinerules`
  §3.11); there is no 2-D GUI mode.
- **Testing**: GUI tests live in `tests/test_gui_*.py` with the `needs_gui`
  marker (`tests/conftest.py` forces `QT_QPA_PLATFORM=offscreen`); run them
  with the `[gui]` extra installed — `pip install -e ".[gui]"`.
- **Unit-agnostic**: never hardcode `g` or material constants in the window —
  everything derives from the model's unit system (§4.6).

---

## 11. Internationalization — what to translate vs. what to look up

The toolkit separates two things that are easy to conflate (see
`docs/milestones.md` §5): the **design-code axis** (which *codes* are
implemented — a physics/coverage concern) and the **interface-language axis**
(which *language* the user sees — a presentation concern).  The single seam
between them is a clause **key** (stable, language-independent) rendered as a
**display** string (localized).  The shim is `fea_toolkit/i18n.py`; English is
the msgid and the fallback, so the mechanism is a no-op with an empty catalog.

### 11.1 Look up — never translate a citation or a stable identifier

- **Clause citations.**  A `CapacityResult` carries a stable `clause_key`
  (`"GB50010:6.2.10"`) and an English `governing_clause` display
  (`"GB 50010 §6.2.10"`).  Render it with `result.governing_clause_display()`
  (or `i18n.clause_display(key)`) — the catalog returns that language's form
  and falls back to English.  **Never** machine-translate a clause string and
  never invent a clause number: quote the `governing_clause` / `clause_key`
  the capacity module attached (§3).
- **Code identifiers, config keys, dataclass field names, NPZ schema keys, the
  `Selection` string grammar, recipe verb names.**  These are the *API* — they
  stay English and unchanged.  Localizing them breaks serialization, recipes
  and the one-to-one task→function mapping.  Look them up, don't translate
  them.

### 11.2 Translate — route new user-facing text through the catalog

- New **report / GUI / error / caption** strings go through
  `fea_toolkit.i18n.translate(msgid, language=None)` (alias `tr`) — never
  hardcoded English.  English is the msgid; an untranslated string falls back
  to English automatically, so adding a string never requires a translation.
- The current language: `set_language(lang)` / `get_language()`;
  `set_language_from_config()` reads the `display.language` setting
  (`{"language": "es"}` or `{"display": {"language": "es"}}`).
- Developer log text and tracebacks stay English — they are not user-facing.
- **GUI**: route new GUI strings through `fea_toolkit.i18n.translate()` like
  every other surface — the shared toolkit catalog, not a separate Qt `tr()`
  catalog.  Qt widgets take a concrete `str`, not a callable, so translate
  eagerly at the call site (e.g. ``label.setText(translate("base shear"))``);
  any Qt-side adapter, if ever added, must read the shared `CATALOGS` /
  `translate()` rather than maintain a parallel `.qm` catalog.

