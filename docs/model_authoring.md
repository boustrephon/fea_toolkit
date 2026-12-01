---
title: "Model Authoring — Building and Editing Models"
description: "How model generation and editing fit the pipeline: obtain a SAPModelData by any means (parse, build, import tables, edit), with the ModelBuilder surface, unit and id-stability rules, and the tabular-import and editing-verb layers."
status: "complete"
tags: [modeling, authoring, builder, import, workflow, units, selection]
category: [core-pipeline]
related: [analysis.md, workflow_authoring.md, units_conversion.md, json_serialization.md, llm_guide.md]
---

# Model Authoring — Building and Editing Models

> **Status: ✅ Complete.**  All three phases are landed: the
> :class:`~fea_toolkit.model.model_builder.ModelBuilder` /
> :func:`~fea_toolkit.model.model_builder.new_model` template (A), the tabular
> importer (B) and the editing verbs (C).  The graphical grid-and-click authoring
> (§6) is a separate, future GUI milestone.

## 1. Where authoring fits the pipeline

The toolkit's pipeline is *obtain a `SAPModelData` → preprocess → analyse → store
→ visualise*.  Everything downstream of ingestion is agnostic to **how** the
`SAPModelData` came to be: the `Preprocessor`, `AnalysisBuilder`, the NPZ storage
and the viewers consume the same dataclass whether it was parsed from a `.s2k`
or built by hand.

Model generation and editing therefore **widen Stage 1 (Ingestion)**, not add a
new stage.  The single boundary is:

> **"Anything that hands a `SAPModelData` to `preprocess_model` is a source."**

There are four routes to that object, all converging on the same dataclass:

| Route | How | Where |
|---|---|---|
| **Parse** | `.s2k` / `.e2k` / `.f2k` / `.$sf` text, or raw-table / model-codec JSON | `io/` |
| **Build** | programmatic construction (the `ModelBuilder`) | `model/model_builder.py` |
| **Import** | tabular / CSV data mapped onto the dataclasses | `io/table_import.py` *(planned)* |
| **Edit** | transform an existing `SAPModelData` (add/assign/remove) | `workflow/verbs/` *(planned)* |

## 2. Why not the benchmark route, and why the template alone is not enough

The benchmark generators (`fema355c`, `sac`, `generic_frame`, `e_defense`) already
return `SAPModelData`, and the `build_model` verb already surfaces them.  But a
benchmark is a **frozen, evidence-backed validation fixture** (DOIs, transcribed
tables, byte-exact tests); a user's model is *the thing under design*, mutable and
unvalidated.  Routing user-facing authoring through `benchmarks/` would drag
benchmark-provenance obligations onto ordinary modelling work.  The benchmark
route stays as the "open an example" convenience it already is.

A bare "`SAPModelData` template" is necessary but not sufficient: it gives an
*empty* model, but not tag allocation, unit handling or the add/assign operations
that make authoring safe.  The template is therefore the *seed* of the builder
(:func:`~fea_toolkit.model.model_builder.new_model`), not the whole answer.

## 3. Phase A — the `ModelBuilder` (landed)

`model/model_builder.py` is **OpenSees-free** and imports nothing from the
`opensees` package, so it is safe inside Rhino 8.  It has two layers:

* :func:`~fea_toolkit.model.model_builder.new_model` — fills the ten required
  `SAPModelData` fields with empty containers and sets `units` / `program`.
* :class:`~fea_toolkit.model.model_builder.ModelBuilder` — wraps a `SAPModelData`
  (a fresh one, or an existing one for editing) and owns tag allocation, with one
  `add_*` method per model object.

### 3.1 Tag allocation — independent per object kind

The parser assigns **node**, **frame** and **area** tags each from `1`, in
independent counters (`io/s2k_parser.py` `_get_all_nodes` / `_get_frame_elements`
/ `_get_all_areas`).  The builder reproduces that exactly, so a hand-built model
is indistinguishable from a parsed one.  A caller may override with `tag=`, and
the counter advances past it, so an explicit tag never causes a later collision.

### 3.2 Id-stability

Every `add_*` **rejects a duplicate id / name** rather than silently overwriting
an existing object — a silent overwrite is a silently-different model.  Wrapping
an existing model (`ModelBuilder(model=md)`) continues tag allocation from the
highest tag present, so editing never re-tags (the same contract the workflow
layer's `MODEL` verbs honour — see `docs/workflow_authoring.md` §4.2).

### 3.3 Unit discipline (§4.6)

`add_material(..., si=False)` (the default) takes values already in the model's
unit system — the sanctioned *direct-`SAPModelData`-construction* exception.
`add_material(..., si=True)` authors strengths/moduli in **SI (Pa)** and densities
in **N/m³ / kg/m³**, scaled exactly once via `stress_scale_factor` /
`weight_density_scale_factor` / `mass_density_scale_factor`, so a caller cannot
apply the scaling twice or omit it.  `nu` (dimensionless) is never scaled.
Nothing hardcodes `9.81`: gravity still routes through `g_from_units()`.

## 4. Phases B and C

* **Phase B — tabular import/export (landed).**  `io/table_import.py` maps
  tabular / CSV data onto the builder's mutators: `build_model_from_tables` (the
  core), `read_model_tables` / `write_model_tables` (a versioned JSON bundle),
  and `read_tables_csv` (one ``<table>.csv`` per table).  It covers the editable
  minimum for generating analyses — geometry, properties, loads (patterns,
  distributed / point / joint / area loads, mass sources) and the case/combination
  reduction (`load_cases`, `load_combinations`, `load_combination_entries`) —
  validates the schema version and reference integrity, and takes an explicit
  ``units`` + ``material_units`` declaration.  The exporter (`model_tables_to_dict`)
  is *faithful or loud*: it writes everything it can and warns on data outside the
  minimum (shaped sections flattened, constraints, links, …), so a round-trip never
  silently changes a model.
* **Phase C — editing verbs (landed).**  `MODEL`-kind recipe verbs — `add_nodes`,
  `add_frames`, `add_areas`, `assign_section`, `add_loads`, `remove_frames` —
  thin wrappers over the builder (copy-on-write, id-stable, `Selection`-scoped),
  plus the `new_model` / `import_tables` `SESSION` verbs.  These are what make
  authoring composable and replayable in the GUI and recipes (one operation, one
  spelling — anti-pattern 17).

## 5. Roadmap

| Phase | Content | Status |
|---|---|---|
| **A** | `model/model_builder.py` (`new_model` + `ModelBuilder`), `tests/test_model_builder.py`, `examples/sample_model.py` migrated onto it | ✅ landed |
| **B** | `io/table_import.py` (tabular/CSV → `SAPModelData`), schema + validation | ✅ landed |
| **C** | editing verbs (`MODEL` kind) + `import_tables` / `new_model` verbs | ✅ landed |

## 6. The graphical grid-and-click authoring (future)

A grid-based GUI authoring tool — three spacing lists defining clickable grid
intersections, click-to-make-node, click-pair-to-make-member, or "generate the
full connectivity then delete" — is a **future GUI milestone**, and the current
architecture keeps the door open:

* the builder's mutators are the *only* model-construction path, so the GUI calls
  the same functions a script or a table importer calls (no private GUI path);
* the picker's world-point → node resolution already lives in
  `gui/controllers/selection.py` (`SelectionIndex`) and
  `gui/controllers/interaction.py` (`InteractionPolicy`), so "snap to grid" is a
  new resolution mode, not a rewrite;
* a grid object (pure, Qt-free, in `model/`) and a renderable grid glyph (mirroring
  the existing support-symbol / load-glyph pattern) are the only genuinely new
  pieces.

Those workflows map onto the builder directly: *click intersections → members* is
`add_node` then `add_frame` between two ids; *generate-then-delete* is an
`add_grid(...)` call followed by the Phase-C `remove_*` verbs.

