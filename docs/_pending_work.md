---
title: "Pending Work Log"
description: "Internal log of *pending* work items across the fea_toolkit (refactors, physics, features, housekeeping); completed work is archived in history/_done_log.md."
status: "draft"
tags: [planning, work-log, internal]
category: [planning]
---
# Pending work — fea_toolkit (2026-12-06)

## Strategy — the next steps

> This log is the single source of truth for pending work; this section is the
> *sequencing layer* over it (maintained 2026-12-14).  The standalone plan
> documents are historical records — `archive/analysis_builder_migration_plan.md`,
> `archive/csm_test_model_plan.md`, `archive/deprecation_plan.md` and `archive/linting_fix_plan.md`
> are ✅ complete and tagged `category: [archive]` (P9's Phase 3 triage resolved 2026-10-11 — baseline renewed,
> the remaining diagnostics accepted as known-benign per `.clinerules` §11).
> The workflow/GUI front (P31, P35, P46) is complete; P49 (link elements)
> landed 2026-11-22.

**Near term — finish the workflow layer.**

1. ~~**P32** — `generate_report` composes the registry (keeping its NPZ/HDF5
   storage and HTML-rendering stages, which are *not* verbs) and the greyed
   `Analysis ▸ Modal / Response spectrum / Pushover` entries become
   presets~~ ✅ **Landed 2026-10-02** — the `pushover` verb declares
   `gravity_patterns`, `brace_type`, `brace_sections` and `return_builders`;
   `generate_report` composes the modal / RS / pushover verbs (its storage and
   rendering stages stay report-only); and the `Analysis ▸ Modal / Response
   spectrum / Pushover` entries are recipe presets.
2. ~~**P30 charts** — the remaining `chart` plots (`storey_forces`, pushover,
   modal, CSM), consuming P32's results~~ ✅ **Landed 2026-10-11.**  All four
   `chart` kinds now draw from a preceding step's results: `storey_forces`
   (sums a case's frame end forces into global per-level shear/moment via
   `sum_storey_forces`), `pushover`, `modal` (reusing
   `io.report.modal_participation_df`) and `csm`.  The earlier P19 flag proved
   non-blocking — `sum_storey_forces`' `cut` mode already provided the member
   force transport.
3. ~~**P36** — shell (area) result display (repository seam → per-case
   collection → renderer → GUI toggle)~~ ✅ **Landed 2026-10-12** — see the
   P36 entry below.
4. ~~**P35** — named selections first, then the `open`/`close`/`save`/`select`
   document verbs.~~ ✅ **Landed 2026-11-14** — `NamedSelection` +
   `Selection.selections` (round-trips through `to_string`/`from_string`), the
   `select` / `open` / `close` / `save` verbs (``SESSION`` kind + ``StepContext``
   document state + ``next_version_path``), the **Selections** tree group and
   the `Model ▸ Name selection…` action (see the P35 entry below).
   ~~**P31** (command palette) is independent input ergonomics
   and can run in parallel with any of the above.~~ ✅ **Landed 2026-11-14** —
   the command grammar (`compile_command` / `step_to_command`), `satisfied_kinds`,
   the `Ctrl+K` palette, the command echo and `Recipe.from_python` (see the P31
   entry below).

**Next — physics / feature gaps (re-ranked 2026-11-28).**  The workflow/GUI
front is complete: the near-term workflow-layer items, the six-item GUI
follow-up batch and **P31 / P35 / P46** all landed, and **P49 — link-element
support — landed 2026-11-22** ahead of the physics tranche (GitHub issue #3:
parsing, per-DOF emitters, bearing elements, the `check_hysteretic_backbone` +
`isolate_base` verbs, and the E-Defense LRB-CLB / TPB + Morgan & Mahin FP
benchmarks — only its *deferred limitations* remain, see the P49 entry).  The
remaining physics/feature tranche, in order: **P19** (member-interior force
stations — Option A's reporting reconstruction + storey-cut wiring + Option B's
sparse archive block + point loads, all landed 2026-11-28), **P52** (the story
stability coefficient θ — a first-order P-Δ screening flag, landed 2026-11-28;
and the member P-δ / buckling check **L3**, landed 2026-11-28), **P6b / P39**
(SD-section fidelity), then **P23** (GUI polish; the
classic support symbols — **P25** — landed 2026-11-28).  **P43** (the
schema-v4 transient block) and **P42b** (the IK-2005 collapse investigation)
are now closed out — P42b leaves *collapse-capacity calibration* as the open
research question.  **P50** is decided (subdivision for demand correctness;
reconstruction via P19 Option A for reporting) — both halves are landed
(Option 1 subdivision + P19 Option A reporting).

**M1a (landed 2026-12-06)** — the four in-basic-system P-δ elements
(`dispBeamColumnNL` / `forceBeamColumnCBDI` / `mixedBeamColumn -geomNonlinear` /
`ElasticTimoshenkoBeam -geomNonlinear`) are now selectable and build-and-run
tested, with SAP2000 `AS2`/`AS3` shear areas parsed and preferred — see the P52
follow-up entry and `docs/milestones.md` AC2.  **M1b** (the `N·v` term in
`member_force_at_t` — landed 2026-12-06), **M1c** (the DAM note /
`capacity/aisc360.py` — landed 2026-12-07), **M1d** (the `dam_reduced_stiffness`
verb — landed 2026-12-07), **M1e** (the `notional_loads` verb — landed
2026-12-07) and **M1f** (the `K = 1` design wiring — landed 2026-12-07) close
out **M1** — the DAM mechanics, code module, reduced-stiffness application,
notional-load generation and member design are all landed.
`docs/dam_steel_frames.md` §4 items 1–4 are complete.  The follow-on tranches
are landed too: **M1g** (§F2 lateral-torsional buckling), **M1h** (the
`member_design_check` `TABLE` verb), **M1i** (the end-to-end consumer wiring
— the verb's `case` parameter reads a solved case's element forces into the
check, enveloped per design member and surfaced with a `leaves` column) and
**M1j** (the `member_groups` parameter — combine a string of collinear roots
into one design member), so M1 is fully closed out.  One item is deliberately
deferred: **non-uniform (stepped/tapered) member chains** — `member_groups`
assumes a uniform section today; the §E6 built-up/tapered treatment is future
work (see `docs/dam_steel_frames.md` §4.1).

**M2 — RC joint track (P13).**  The joint row of the coverage matrix is now
anchored: the Lowes–Altoontash benchmark track (2026-12-09) closed M2 AC1, and
the Kim–LaFave–Song strength benchmark (formula-first, 2026-12-10) plus the
**Melo C-noSLT experimental anchor** (2026-12-11) landed for the bidirectional
`Joint3D` (`τ_jh,exp = 3.63 MPa` from `Fmax = 45.2 kN` vs the KLS `τ_max = 2.97
MPa`, ratio 0.82).  The fixed-wheel run landed 2026-12-11: the manifest is
committed and the base-shear convention validated, quantifying the element's
`τ·V_joint` lever as a **1.275×** over-prediction of `Fmax`.  The bidirectional
`Joint3D` production tier (`joint_model="joint3d"`) landed 2026-12-12 — six
panel faces + KLS-calibrated EPP springs, the Pinching4 pathway documented.
The remaining work,
in priority order: the joint + slab specimens (C1, C-EC8) closed 2026-12-12 —
the six-face build-and-run and the nonlinear fibre-section model
(`benchmarks/melo_slab_joint.py`) landed, the pushover is §3.13-blocked
(near-singular tangent), and the section-level moment-capacity check
(`section_fmax_kn`) lands C1 = 70.9 kN (1.12×) and C-EC8 = 109.1 kN (0.88×)
against the measured 63.1 / 123.9 kN.  The standalone
`papers/melo_joint.qmd` + `references.bib` entries for Pohoryles 2021 / Melo 2021
landed 2026-12-12.  All four production-path correctness gaps — P63 (reject a
Pinching4-tier joint with no `joint_shear_panel` envelope), P64 (`tier="rigid"`
rigid end zones), P65 (panel extent + carried end offsets exactly once) and P66
(joint-load retention) — landed 2026-12-12, closing the joint path before the
DesignSafe RC-frame anchors (AC3) build on it.  The **GUI review** landed
2026-12-12: all four joint benchmarks (`melo_joint`, `melo_slab_joint`,
`kim_lafave_song_joint`, `lowes_altoontash_joint`) expose production
`build_model()` builders in the Open example… chooser (each presets a
`build_model → mesh` recipe; the PR1 recipe bakes in the `joint_shear_panel`
envelope as a mesh param), and the analysis path is wired end-to-end — the
builders derive the members' elastic section properties (A/I33/I22/J) from the
rectangle (previously 0.0 → a mechanism) and carry a nominal seismic mass, so
`build_model → mesh → modal → pushover` completes on all four and the viewer
renders the deformed shape, summary table and ADRS.  The
`joint_shear_panel` envelope now flows on the frozen `BeamColumnJointSpec`, so
an analysis step no longer re-supplies the builder config key.

**Opportunistic — Tier 4.**  ~~P9 (linting Phase 3 triage)~~ ✅ **resolved
2026-10-11** — fresh `npx pyright src/` baseline recorded, no new real bugs,
the remainder accepted as known-benign; only the `pd.Series.to_numpy()`
convention is left tracked (non-blocking).

**Guardrails that shape the work.**  Every verb delegates to the two-stage
pipeline (a thin wrapper, never a reimplementation); `Selection` stays the
scoping primitive (P35's `selections` field must round-trip through
`to_string()`/`from_string()`); `generate_report`'s public signature stays
unchanged through P32; heavy imports stay inside the verb functions so
`import fea_toolkit.workflow` never loads OpenSees.

### IDA promotion — follow-ups (2026-11-14)

The generic `analysis/ida.py` driver (promoted from `benchmarks/`, the
"IDA before P31/P35" tranche) carried two known follow-ups; both landed
2026-11-14:

1. ~~**Roof-drift proxy vs per-storey `d_max`.**~~ ✅ **Landed** — `run_ida`
   now takes a `stories` list (resolved by the `ida` verb via
   `identify_stories(model_data)`); with ≥ 2 levels the drift is the peak
   interstorey-drift ratio (`model/storey_response.peak_interstorey_drift`),
   otherwise the roof proxy, and the result records `drift_measure` /
   `storey_method` / `storey_confidence` / `n_storeys`.
2. ~~**NPZ serialisation of the generic IDA result.**~~ ✅ **Landed** —
   `npz_writer.collect_single_ida_arrays` writes a single-record result under
   the schema-v5 `ida/<record>/…` block, dispatched from `write_results_npz` /
   `write_results` / `AnalysisBuilder.export_results`, and the `ida` verb gains
   an `export_path` param.
3. ~~**Record ``Sa(T1)/g`` intensity measure.**~~ ✅ **Landed (2026-11-14)** —
   `run_ida` now computes the record's 5 %-damped ``Sa(T1)/g`` once from the
   unscaled record at the modal ``T1`` (the SDOF integrator promoted from the
   benchmark to ``fea_toolkit.spectrum.sdof_spectral_acceleration``), reports
   ``T1`` / ``Sa_T1`` / ``Sa_T1_g`` / ``collapse_Sa_T1_g`` / ``sa_method``
   (scale-as-IM fallback when no period), and ``plot_ida_curve`` / the
   ``chart`` verb's ``ida`` choice draw the curve on the physical ``Sa(T1)/g``
   axis — the GUI displays it through the existing figure view.
4. ~~**Collapse-rung transient block (full standalone plotting).**~~ ✅
   **Landed (2026-11-14)** — `run_ida` retains the full time-history response
   of the first rung that collapsed (or the highest rung when nothing
   collapsed) as its ``transient`` / ``transient_scale`` fields, and
   ``npz_writer.collect_ida_transient_arrays`` writes it under a
   ``transient/ida_<record>/…`` block (``analysis_types`` then carries both
   ``"ida"`` and ``"transient"``), so a standalone plotter can render the
   response at the extreme intensity — beyond the scalar drift ladder.

**Known limitation (multi-tower ETABS).**  A multi-tower ETABS model shares one
flat `STORY DATA` table whose levels sit at independent per-tower elevations;
`identify_stories` cannot associate a level with its tower, so levels from
different towers are merged and per-tower drift is not computed.  The detector
now warns on duplicate story names/elevations, and the guidance is documented
in `docs/modeling_guidance.md` §9 — split the towers into separate models for
per-tower results (see also the CSI *Edit > Towers, Stories and Grid Systems*
help and the ETABS Modelling FAQ).

**Not yet done (follow-up).**  When `identify_stories` resolved per-storey
`StoryLevel.node_ids` (the `area_elements` / `node_clustering` strategies),
`run_ida` could map those node IDs to node tags and use that membership for the
interstorey-drift reduction instead of re-clustering nodes by the default
elevation band in `peak_interstorey_drift` — today only the `.elevation` is
read, so a detected membership is discarded.

### GUI/workflow follow-ups — the nine-item batch (2026-10-12)

A review of the workflow/GUI layer produced a nine-item follow-up list.
Status as of 2026-10-12:

| # | Item | Status |
|---|---|---|
| 1 | RS frame + shell forces (record flags, recorder extraction, `rs/shell_*` block) | ✅ Landed 2026-10-12 |
| 2 | Load/reaction summary table (static sums, RS base shear, summed reactions) | ✅ Landed 2026-10-12 |
| 3 | Shell deformation — static / RS / modal (pushover shell animation deferred) | ✅ Landed 2026-10-12 |
| 4 | `results.animate` toggle on the view toolbar | ✅ Landed 2026-10-12 |
| 5 | Pushover profiling (part a) | ✅ Landed 2026-10-12 (measured — no change warranted) |
| 6 + 7 | Recipe run-state markers (`Step.enabled` / `Step.status`) | ✅ Landed 2026-10-12 |
| 8 | Document benign GUI console warnings (VTK / macOS) | ✅ Landed 2026-10-12 |
| 9 | Named modal analyses + RS/pushover `modal_case` auto-resolution | ✅ Landed 2026-10-12 |

**Item 1 detail (RS forces).**  The `response_spectrum` verb gained
`record_frame_forces` / `record_shell_forces` (default `True`);
`analysis/rs.py` wires `extract_element_rs_forces(extraction="recorder")` and
the new `AnalysisBuilder.extract_rs_shell_forces()` into the result's `data`
(`element_forces` / `shell_forces`), each best-effort; and the `rs/shell_*`
block (self-indexed by `rs/shell_sap_id`, combined with the rule named by
`rs/shell_combination`) joins `RS_ARRAYS` and the `write_results` /
`write_model_stages` writers via `collect_rs_shell_force_arrays`.  The GUI
project bundle threads both blocks through `collect_project_results`.

**Upcoming items — detailed plan (2026-10-12).**

**Item 2 detail (load/reaction summary).**  The table is driven from the solve
itself: `run_static_cases` gained a `summaries_out` side-channel capturing one
`{analysis, applied, summed}` entry per solved case (`applied` = the case's
factored applied-load totals summed over its patterns; `summed` = its summed
base reactions with overturning via `sum_reactions_with_overturning`), and
`run_case_set` threads those entries through its `"summaries"` return.
`analysis_load_reaction_summary` was split into the pure
`render_load_reaction_rows(md, static_summaries, rs_results, total_weight,
seismic_coefficient)` formatter plus the existing re-solving wrapper (which
delegates to it), and the `load_verification` verb now reads the solved
summaries from `context.results["static_summaries"]` plus
`context.results["rs"]` and emits the `Table`, falling back to the re-solving
wrapper only when no preceding `run_static` result exists.  The GUI's
`Analysis ▸ Run` path registers the same table by running a
`[run_static, load_verification]` recipe — one spelling, per anti-pattern 17
(the old `_show_load_reaction_summary` duplicate was removed).

**Item 3 — shell deformation (static / RS / modal).**  Modal shell deformation
already worked (`npz_to_pyvista_modal_mesh` / `plot_mode_animation`), and the NPZ
static path already supported `npz_to_pyvista_shell_mesh(deformed_case=…)`; the
gap was the **interactive `ModelViewer` overlay** the GUI drives, which drew
displaced frame centrelines only.  Landed 2026-10-12:
`ShellGeom` carries the SAP node IDs of its vertices (`node_ids`), populated by
`ModelViewer._extract_geometry` from `AreaElement.node_ids`; the
`RenderBackend.render_deformed` contract and its PyVista implementation take an
optional `shells` list and displace each shell face by the displacement of the
nodes it sits on (same `_polygon_cells` face-building as `render_shells`, so a
warped quad stays a quad); and `ModelViewer.overlay_deformed` passes the
extracted shells through — so static, RS and modal steps deform shells alongside
frames, and the `animate` toggle (which re-calls `overlay_deformed` each tick)
oscillates them too.  `_auto_amplification` now measures a shell-only model from
its own vertices instead of falling back to 1:1.  Tests:
`tests/test_renderers_pyvista.py::TestRenderDeformedShells` (per-vertex shift,
no-node-id fallback, replace-not-stack) and
`tests/test_gui_results.py::TestShellDeformation` (a slab with no frames deforms
its shell through the real action, auto-scaled).  Pushover shell animation is
**deferred**.

**Item 5(a) — pushover profiling.**  Measured 2026-10-12, no runner change.  A
mid-size elastic model (84 frames + 16 shells, 45 nodes, 30 steps) was profiled
with `cProfile` plus a wall-clock A/B (recording off / node-disp-only /
everything-on).  The hypothesis — that `_record_step`'s `ops.eleResponse` /
`ops.nodeDisp` is the hotspot — is **refuted**: `ops.analyze` (the solver) is
~54 % of the profile; `_record_step` is ~9 % (and `eleResponse`/`nodeDisp`
individually ~1.6 µs / ~0.7 µs).  Turning the force blocks on costs ~20 ms
(~25 %) at this size; node-disp-only (the verb default) is within noise of off.
Full write-up and the 5(b) conclusion (parallelization/thinning **not**
warranted — `pushover_step_stride` and the per-block flags are the answer):
`docs/dev_notes.md` → *Pushover profiling*.

## Milestone sequence

> The phased sequence — with owners and acceptance criteria — lives in
> [`docs/milestones.md`](milestones.md), and this register points at it.  That
> document owns exactly one fact: **the sequence, its owners and its acceptance
> criteria**; this log keeps the item-level status (one owner per fact —
> `.clinerules` §7.4).

| # | Milestone | Closes (aims) | Primary P-items / clusters |
|---|---|---|---|
| M1 | Steel design close-out (DAM + P-δ in the analysis) | flagship material's *design* story; the second-order core | `dam_steel_frames.md`, P52 deferred |
| M2 | RC frame fidelity — joints + native time-history | empty joint row; RC NLTHA/IDA; drops the Tcl/Xara dependency | P13, P7, roadmap §4 |
| M3 | RC shear-wall workstream | wall row modal/RS/NLTHA/IDA | roadmap §5 + §1 |
| M4 | Masonry/infill + timber | the material-coverage aim (P53) | P53, roadmap §6 |
| M5 | Collapse-capacity calibration | the benchmark *foundation* | P42b |
| M6 | RC design round-out + SD-section fidelity | complete the RC design path | P53 item 3, P6b, P39 |
| M7 | Reporting capstone + i18n foundation | the three-jobs capstone; keeps the language path open | `report_generation.md`, `milestones.md` §5 |

`milestones.md` §5 splits "language" into two independent axes: the
**design-code axis** (which codes are implemented — English-source
ASCE/ACI/EuroCode roots and their national derivatives, then the non-English
majors GB / TBDY / AIJ / 2800) and the **interface-language axis** (English
base, then Chinese — population + OpenSees adoption — then Spanish, then
Bahasa / Turkish / Farsi, then Japanese).  The single seam between them is the
stable clause *key* vs its localized *display*.  Nothing in M1–M7 blocks either
axis: keep code identifiers/clause keys English and stable, route new
user-facing strings through a catalog, and localize only the presentation layer.

## PENDING (active — not yet done)

> Priority-ordered register of **open** work (maintained 2026-12-11).  Every
> item is cross-referenced to its source document.  Completed work — the
> Tier 1–2 physics items, the Tier 3 workflow/GUI batch (P20–P38), and the
> deferred-housekeeping closures — is recorded in the
> [`history/_done_log.md`](history/_done_log.md) archive, so
> this list shows only what remains.  **P41** and **P48** landed and are fully
> relocated to the archive; **P42** and **P49** landed and keep only their
> *remaining* stubs below (P42's `enrich_hinge` route; P49's deferred
> limitations + Iwanuma follow-up) — their completed parts are archived too.

### Tier 3 — Feature gaps (placeholders / partial)

#### P61 — Per-member integration points (force-based columns vs beams)

Source: `docs/rc_joint_model.md` + `docs/lowes_altoontash_benchmark.md` — the PR1
production cross-check (2026-12-09).

**Status: ✅ Landed (2026-12-09).**  The builder now honours the per-element
``num_integration_points`` / ``integration_type`` that the Preprocessor resolves
into ``frame_element_properties`` (from ``frame_overrides`` / ``frame_groups`` /
``element_strategies``), falling back to the global ``num_int_pts`` /
``beam_integration`` — so the benchmark's hand-specification (5 Lobatto IPs on the
columns, only 2–3 on its gravity-split beams) is now reproducible in the
production path.  Test: ``test_per_member_integration_points_override_global``.

**What (landed 2026-12-09).**  The `Selection`-scoped `set_element_formulation`
verb (`.clinerules` §3.12) records a `ModellingOverride` the Preprocessor resolves
into the same `frame_groups` (Selection → `element_type` / `material_strategy` /
`integration` / `num_int_pts`).  Test: `test_set_element_formulation_scopes_members`.

**Where.** `opensees/_elements.py` (`_add_beam_column`); config `num_int_pts` /
`beam_integration`; `workflow/verbs/`.

#### P62 — Per-material Steel02 hardening (``b`` / ``esh`` ratio)

Source: `docs/rc_joint_model.md` + `docs/lowes_altoontash_benchmark.md` — the PR1
production cross-check (2026-12-09).

**Status: ✅ Landed (2026-12-09).**  ``Material.hardening_ratio`` (a dimensionless
Esh/Es ratio) is now read by both the member Steel02 (``b`` in
``resolve_fiber_role_material``) and the joint BarSlip (``esh = ratio × Es`` in
``_rebar_strengths``), falling back to the global ``rebar_b`` / ``rebar_esh_ratio``
when the material carries no value.  The PR1 cross-check now asserts the column
group's ``esh`` exactly (0.004216·196600) instead of skipping it.  Test:
``test_member_steel02_b_reads_per_material_hardening_ratio`` + the updated
``test_rc_joint_pr1.py``.

**What (landed 2026-12-09).**  The `Selection`-scoped `set_material_model` verb
records a `ModellingOverride` (material strategy: `elastic` / `fiber_steel` /
`fiber_rc` / `steel02`), resolved like `frame_groups`.  The fine-grained
*per-member concrete law* (`concrete_material` / `concrete_confinement`) still
needs per-member fiber sections — a later increment.

**Where.** `model/sap_data.py` (`Material.hardening_ratio`);
`opensees/_fiber_role_materials.py` (`resolve_fiber_role_material` rebar role);
`opensees/preprocessor.py` (`_rebar_strengths`).

#### P63 — RC joint: gate the joint split on a resolved shear-panel envelope

Source: review finding (2026-12-11) — `docs/rc_joint_model.md` + `tests/test_rc_joint_pr1.py`.

**Status: ✅ Landed (2026-12-12).**  The envelope is resolved in the Preprocessor
*after* the joint is confirmed RC (a non-concrete / rebar-less joint is skipped
first) and *before* the split: a **missing** `joint_shear_panel` envelope for a
`lowes_altoontash` / `shear_panel` joint raises an actionable ``ValueError``, and
a malformed one still raises.  The ``joint3d`` tier needs no envelope (it
calibrates from the KLS peak).  The override fallback tier is now ``joint3d``.
Tests: ``test_missing_envelope_rejects_lowes_altoontash`` /
``test_missing_envelope_rejects_shear_panel``; the existing RC-joint tests carry
a minimal envelope.

**What.**  Resolve the envelope in the Preprocessor and gate the split on it: when the
tier is `lowes_altoontash` / `shear_panel` and `joint_shear_panel` is absent, either
reject with an actionable error or preserve the original connected joint (skip the
split).  This moves the envelope from a builder-only config into the preprocess
config, and updates `test_rc_joints.py` / `test_set_model_verbs.py` /
`test_rc_joint_pr1.py`, which today preprocess without the envelope and assert the split.

**Where.** `opensees/preprocessor.py` (`_prepare_rc_joints`); `opensees/_elements.py`
(`_create_rc_joints`); the three RC-joint test files.

#### P64 — RC joint: `tier="rigid"` applies rigid end zones at the selected joints

Source: review finding (2026-12-11) — `docs/rc_joint_model.md` (Level 1) + the
`set_joint_model` verb.

**Status: ✅ Landed (2026-12-12).**  `run()` step 3 now resolves the rigid-tier
joints (``set_joint_model(tier="rigid")``) via ``_rigid_tier_joint_nodes`` *before*
offset generation, derives their end zones (a ``derive_rigid_end_offsets`` result
filtered to the joint ends) and merges them into ``effective_offsets`` so the
members shorten at only the selected joints, even when ``rigid_end_zones=False``;
unselected ends and explicit offsets stay unchanged.  Tests:
``test_rigid_tier_applies_end_zones_at_selected_joint`` /
``test_set_joint_model_rigid_tier_applies_end_zones``.

**What.**  Resolve rigid-tier joints *before* offset generation (step 3 of `run()`), then
generate offsets for only those joints' member ends (a targeted variant of
`derive_rigid_end_offsets`) and merge them into `effective_offsets` so
`apply_frame_end_offsets` shortens only those members; unselected ends stay unchanged.

**Where.** `opensees/preprocessor.py` (`run()` step 3, `_prepare_rc_joints`);
`model/geometry.py` (`derive_rigid_end_offsets`); `tests/test_set_model_verbs.py` +
`tests/test_rigid_end_zones.py`.

#### P65 — RC joint: apply panel extent and carried end offsets exactly once

Source: review finding (2026-12-11) — `opensees/preprocessor.py` `_split_rc_joint` /
`add_face`.

**Status: ✅ Landed (2026-12-12).**  `_split_rc_joint` now threads the carried
offsets through and reduces each member's longitudinal end offset at the joint by
the panel extent (clamped at zero) so the panel and the rigid zone each apply once.
The far end's offset and the transverse (`off_y`/`off_z`) offsets are untouched; the
"beam"/"mpc" offset methods are a no-op (their offsets are already baked into the
topology).  Tests: `test_joint_split_folds_carried_end_offset` /
`test_joint_split_subsumes_small_carried_offset`.

**What.**  Pass the carried/effective offsets into `_split_rc_joint` and compute each face
position from `joint.x/y/z` + the member unit `ux/uy/uz`, offsetting by the member's
resolved end offset so the face sits at the true joint face.

**Where.** `opensees/preprocessor.py` (`_split_rc_joint`, `add_face`); a test with an
offset member at a joint.

#### P66 — RC joint: keep a joint load on the split joint connected to the frame

Source: review finding (2026-12-11) — `opensees/preprocessor.py` `_split_rc_joint`
(the four `repoint` calls).

**Status: ✅ Landed (2026-12-12).**  A joint load retains the joint node J through the
orphan pass, and the builder ties J to the bottom column face via a **stiff elastic
link** (not a rigidLink MPC — a Z-axis ``rigidLink("beam")`` has a degenerate geometric
transformation, and the face is already a slave of the ``Joint3D`` centre node).  The
joint node keeps its own out-of-plane restraint (the link supplies the in-plane tie),
and a loaded joint's reactions now balance the applied load.

**What.**  Either provide a connected load-transfer point for J (keep J as a master node
tied to the face nodes, or re-point the joint load onto a face node) or reject joints with
unsupported centre attachments.  Add a test with a loaded joint asserting reactions
balance the applied load.

**Where.** `opensees/preprocessor.py` (`_split_rc_joint`, joint-load redistribution);
`tests/test_rc_joints.py`.

#### P67 — Unified load-protocol analysis framework (split pushover + static cyclic)

Source: `docs/analysis_framework.md` (2026-12-14) — the melo_slab_joint benchmark's
cyclic path, separate from the building-oriented modal pushover + CSM workflow.

**Status: ✅ Landed — Phases 0–5 (P0–P5).**  Phase 0 (schema freeze,
2026-12-14): the `LoadProtocol` dataclass hierarchy (`ForceProtocol` /
`DisplacementProtocol` / `AccelerationProtocol`) plus `CurveSegment`, the
`analysis_kind` axis, and the split result types (`CapacityCurveResult` /
`PerformancePointResult`) are added and codec-round-trip tested;
`SAPModelData.load_protocols` / `MeshModel.load_protocols` carry them through
the pipeline.  Phase 1 (driver split): `analysis/pushover.py` now exposes
`run_pushover_capacity` / `run_performance_point_analysis` and keeps
`run_pushover_analysis` as the backward-compatible wrapper.  Phase 2a (verbs):
`pushover` is capacity-only (modal only for `mode1`; `point`/`pattern`/
`control_node` params), a new `performance_point` verb, and the `chart` rewire.
Phase 2b (cyclic runner): `run_cyclic_analysis` (`SP` + `Path` prescribed
displacement) + the `cyclic_push` verb — the Joint3D hysteresis path,
smoke-tested to trace the cyclic ladder with no unload.  The melo_slab_joint
benchmark's `cyclic()` (elastic `Joint3D`, column-top `sp`+`Path`, ±X beam-tip
couple as base shear, `KrylovNewton` for the EPP reversal corner) is wired and
tested.  The GUI presenter split (P3), right-click member/node history
charts (P3b) and the wind force-history IO (P4) are landed.  P5 closes the
plan: `expand_curve` (curve → `(times, values)` Path series) extracted to
`model/load_protocol.py` and reused by the cyclic runner — an OpenSees-free
regression gate beside the solve-side `test_six_face_joint3d_cyclic_hysteresis`
— plus `cyclic_push` / `performance_point` verb tests in `tests/test_recipe.py`.
All six phases are complete.

**What.**  Split "pushover" into (A) a capacity analysis (backbone + hysteresis) and
(B) a CSM/ADRS performance-point post-processing, and generalise the capacity side
into a single static runner + dynamic runner parameterised by a `LoadProtocol`
(reference vector × curve = OpenSees's `P(t) = λ(t)·P_ref`).  This unifies monotonic
pushover, static cyclic loading, dynamic force/displacement (wind, machinery) and
ground-motion time-history under one abstraction.  Passive dampers are model content
(`twoNodeLink` + damper materials); active/closed-loop control is explicitly deferred
(`GenericClient` / a Python `analyze(1)` feedback loop).

**Where.** `model/load_protocol.py` (landed); `analysis/pushover.py` +
`opensees/_runner_pushover.py` (runner split, P1); `workflow/verbs/`
(`pushover` capacity-only, new `cyclic_push` + `performance_point`, P2);
`gui/` + `plotting/` (P3); `docs/analysis_framework.md`.

#### P60 — Load-dependent Ritz vector analysis (CSi parity / GB-checklist method)

Source: `docs/modal_analysis.md` §1.2–§1.3 and §7; `.clinerules` §3.12 (a `ritz` verb
must stay a thin wrapper over the two-stage pipeline, never a second path).

**Status: 🚧 Aim — not started.**  OpenSees has no native Ritz solver, so the full Krylov
sequence of `docs/modal_analysis.md` §1.2 is built from static solves.  The first-vector
half is already available (`mass_proportional_load` = f = M·r, `rayleigh_period` = the
Rayleigh quotient); the full load-dependent basis is planned but unimplemented.

**What.**  SAP2000/ETABS automatically create an **eigenvector** modal case for a new model
and offer **load-dependent Ritz vectors** as an available — and, for response-spectrum /
time-history superposition, recommended — method; the GB 50011 checklist (cl. 5.2) asks the
engineer to confirm the Ritz load vectors cover the relevant acceleration directions.
A native `ritz` step lets fea_toolkit reproduce the
CSi Ritz basis for cross-checking response-spectrum results rather than silently differ from
them — a *parity/verification* feature, not a speed win (OpenSees' ARPACK already returns
all modes fast).  Ritz is load-specific and approximate (§1.3): a mode orthogonal to every
starting load (canonically, torsion under X/Y/Z ground-acceleration vectors) is absent, and
Ritz frequencies are upper bounds (periods lower bounds).

**Outline steps** (the full plan lives in `docs/modal_analysis.md` §7):

1. Add a small `_apply_nodal_force_pattern(forces)` primitive (a `Plain` pattern over a
   `Linear` time-series, one `ops.load` per node — the plumbing already in
   `opensees/_loads.py`) so the K⁻¹M application can pose an arbitrary per-node force
   vector; the current static runner is model-load-pattern driven and exposes no such
   entry point.
2. `analysis/ritz.py` — `run_ritz_analysis(mesh_model, directions=("X","Y","Z"),
   n_vectors=…)` returning Ritz periods, frequencies and participation (like
   `run_modal_analysis`), delegating to the two-stage pipeline.
3. Reduce with **NumPy only** (no `scipy`, which is not a dependency).  The recurrence
   `K v_j = M v_{j-1}` (with `v₀ := r`) holds only for the **raw** vectors, so form the
   reduced matrices in the raw basis first — `M_raw = V_rawᵀ M V_raw` from the diagonal
   lumped mass, and `K_raw[i,j] = v_iᵀ M · pred(v_j)` (no explicit K assembly) — where
   ``pred(v_j)`` is the same-chain predecessor: the chain's own ``r_d`` at the head of each
   direction's chain, the preceding raw vector of that chain thereafter (a global
   ``v_{j-1}`` crosses chain boundaries) — then
   mass-orthonormalise (`Ṽ = V_raw C`, with `C` the orthonormalisation coefficients) and
   **transform** both reduced matrices with those same coefficients: `M_r = Cᵀ M_raw C`,
   `K_r = Cᵀ K_raw C`.  Do **not** apply the raw-vector recurrence directly to the
   orthonormal basis (it does not hold there).  Cholesky `M_r = L Lᵀ` +
   `numpy.linalg.eigh` on L⁻¹ K_r L⁻ᵀ.
4. A `ritz` verb + `STEP_SPECS` entry and a GUI preset (mirroring the `modal` verb and
   `show_modal_result`), with results fan-out.
5. **Validation** — assert Ritz periods converge to the `run_modal_analysis` eigen periods
   as `n_vectors` grows (shear building + flexural/cantilever benchmarks), and assert the
   two load-dependence properties from §1.3.

**Where.** `analysis/ritz.py`; `opensees/_loads.py` (the nodal-force primitive);
`workflow/verbs/ritz.py` + `workflow/registry.py`; `tests/test_ritz.py`;
`tests/test_benchmark_shear_building.py` / `test_benchmark_cantilever.py` (validation).

#### P59 — S2K parametric-section property fallback (recompute A/I/J from dims)

Source: this register — user report 2026-12-03 (a hand-edited `.s2k` section that
kept `Shape`/`t3`/`t2` but dropped `Area`/`I33`/`I22`/`TorsConst` parsed to zero
stiffness and zero self-weight); `.clinerules` §9 anti-pattern 18 (a silent no-op
must not be believed to work).

**Status: ✅ Landed (2026-12-05).**  Both halves are in — the US sign
convention (`Z` = plastic, `S` = elastic) and the dimension-only `.s2k`
fallback.  `section_properties` now returns *plastic* `Z33`/`Z22` plus new
*elastic* `S33`/`S22`; the `Section` dataclass gained `S33`/`S22` (scaled in
`units.py`, mapped in `sections.py`, read/written in `table_import.py` and the
`.s2k` importer); and `s2k_parser._get_frame_sections` recomputes
`A`/`I33`/`I22`/`J`/`S33`/`S22`/`Z33`/`Z22` from the shape dimensions (with a
single consolidated summary warning naming the affected sections) when a
recognised parametric shape omits the property
columns — an explicit value (including all-zero) and `General`/`SD` are left
as read.  An absent elastic modulus (`S33`/`S22`) is then derived from the
*resolved* inertia on the symmetric axes (`2·I33/t3`, and `2·I22/t2` — or
`2·I22/t3` for a circular `C`/`CHS` section, whose single diameter `t3` spans
both axes), so a partial row that supplies `I33` but omits `S33` stays
consistent.
`capacity/gb50010.py`'s "elastic fallback" now uses `S33` (with a
`2·I33/depth` derivation when `S33` is unset).

**What.**  The two importers disagree on where section properties come from.  The
`.e2k` importer treats parametric `FRAMESECTION` records as dimension-only and
recomputes `A`/`I33`/`I22`/`J`/`Z33`/`Z22` from `D`/`B`/`TF`/`TW`/`T` via
`model/section_properties.py` (`rect_props` / `circle_props` / `pipe_props` /
`i_props` / `box_props` / `channel_props` / `angle_props` / `double_angle_props` /
`tee_props`).  The `.s2k` importer instead reads the explicit
`Area`/`I33`/`I22`/`TorsConst` columns of `FRAME SECTION PROPERTIES 01 - GENERAL`
and **defaults a missing column to `0.0`** (`s2k_parser.py` `_get_frame_sections`),
and never calls `*_props()`.  A hand-edited `.s2k` line carrying only
`Shape`/`t3`/`t2` — exactly the information ETABS provides — therefore builds
`A = I33 = I22 = J = 0`, i.e. zero stiffness (singular matrix) and zero
self-weight (`A × unit_weight × L`), while the viewer still draws the right
shape (geometry uses `depth`/`bf`).  Fix: a section is a **fallback candidate**
only when it is a recognised parametric shape (`R`/`C`/`CHS`/`RHS`/`I`/`CH`/`A`/
`AA`/`T`) **and** its `Area`/`I33`/`I22`/`TorsConst` columns are *missing*
(absent from the row, not an explicit value) — then recompute them from `t3`/
`t2`/`tw`/`tf` via the matching `*_props()` and emit a warning.  An explicit
column value (including an intentional all-zero) and every non-parametric
shape (`General`, `SD`) is preserved as written, so the fallback never rewrites
an intentional-zero section.

**Z/S modulus convention — resolved (option (a)).**  `Section.Z33`/`Z22` are
documented as *plastic* moduli (`sap_data.py`), and the `.s2k` importer reads
CSi's plastic `Z33`/`Z22` (`b·d²/4` for a rectangle) correctly.  But
`section_properties.rect_props` returned the *elastic* modulus under `Z33`/`Z22`
(`b·d²/6`) — the UK convention, the opposite of CSi.  That was reconciled on
2026-12-05 by adopting the **US convention** (the user's direction: only Hong
Kong still follows the reverse UK sign): `Z33`/`Z22` are now **plastic**
everywhere, and new `S33`/`S22` fields carry the **elastic** moduli
(`I33/(D/2)` / `I22/(B/2)`).  `section_properties` returns both, the `.e2k`
importer inherits them via `**props`, the `.s2k` importer reads the CSI
`S33`/`S22`/`Z33`/`Z22` columns, and `capacity/gb50010.py`'s `fy·Z33` fallback
became `fy·S33` so a first-yield estimate no longer varies 1.5× by source
format.

**Outline steps.**
1. Reconcile the Z/S convention (above) — one meaning for `Z33`/`Z22`, and
   `section_properties` + both importers agree.
2. Add the fallback in `s2k_parser.py`: a fallback candidate is a recognised
   parametric shape whose `Area`/`I33`/`I22`/`TorsConst` columns are missing
   (check `"Area" in row`, not `== 0.0`); dispatch to `*_props()` (for `R`
   also set `depth=t3`/`bf=t2`) and warn once.  An explicit value — including
   an explicit zero — is left as read.
3. Tests: a minimal `.s2k` with only `Shape=Rectangular t3 t2` (mirroring the
   report — the `Area`/`I33`/`I22`/`TorsConst` columns are absent) parses to
   `A=t3·t2`, `I33=t2·t3³/12`, `I22=t3·t2³/12`, St. Venant `J` and warns; an
   explicit `Area`/`I33`/`I22`/`TorsConst` row is left untouched and does not
   warn; a `General` section and a parametric shape with an explicit all-zero
   `Area=I33=I22=TorsConst=0` are preserved (not rewritten, no warning) — the
   fallback applies only to the missing-column case; an `.e2k` rectangular
   section still matches.

**Where.** `io/s2k_parser.py`; `model/section_properties.py`;
`tests/test_parser.py` (+ a shared `section_properties` test if the Z/S split
lands).

#### P54 — Model authoring (ModelBuilder + tabular import + editing verbs)

Source: `docs/model_authoring.md` (new); `.clinerules` §9 anti-pattern 14 (examples
must not accumulate reusable logic).

**Status: ✅ Landed (2026-11-30).**  All three phases are in: the
`model/model_builder.py` authoring surface (A), `io/table_import.py` (B), and the
editing verbs (`add_nodes` / `add_frames` / `add_areas` / `assign_section` /
`add_loads` / `remove_frames`) plus the `new_model` / `import_tables` `SESSION`
verbs in `workflow/` (C), all covered by `tests/test_model_builder.py`,
`tests/test_table_import.py` and `tests/test_model_edit_verbs.py`.
The **grid-and-click GUI authoring** (§6 of `docs/model_authoring.md`) is a
separate, unscheduled future milestone.

**Where.** `model/model_builder.py`; `io/table_import.py`; `workflow/verbs/*.py`
+ `workflow/registry.py`; `docs/model_authoring.md`.

#### P53 — Material coverage beyond steel: masonry (incl. infill) and timber analysis + capacity

Source: `docs/philosophy.md` → "One principle, several materials";
`docs/benchmark_roadmap.md` §6 (masonry/URM workstream).

**Status: 🚧 Aim — not started.**  The philosophy is material-agnostic but the
implementation is not: **steel** second-order design is done end-to-end
(`docs/dam_steel_frames.md`), **RC** is partial (GB 50010 / ACI 318 / ASCE 41
in `capacity/` + the RC-wall work), and **masonry (incl. infill)** and
**timber** are principle-covered only.  This item is the aim to close that gap,
in philosophy order:

1. **Masonry (incl. infill).**  Equivalent diagonal-strut modelling for the
   Tier-1 workhorse and a nonlinear strut / macro-model for Tier 2; a
   `capacity/masonry.py` (TMS 402/602, EN 1996-1-1, GB 50003); a
   `docs/masonry_design.md` DAM-equivalent design note.  The benchmark side is
   already queued — `benchmark_roadmap.md` §6 (URM Benchmark Project BS1–BS6)
   and §4 (the DesignSafe infilled-RC diagonal-strut work).
2. **Timber.**  Elastic `E0`/`E90` first-order + amplification (Tier 1) and
   nonlinear connection/brace models (Tier 2); a `capacity/timber.py`
   (NDS (AWC), EN 1995-1-1, GB 50005); a `docs/timber_design.md` design note.
3. **Round out RC.**  Close the "partial" caveat — a complete RC design path
   (cracked-stiffness defaults, slenderness/`λ_lim` screening, moment
   magnification) beyond the current `capacity/` + wall coverage.

**Where.** TBD — one new `capacity/` module + one design note per material.

#### P42 — IMK calibration equations + A2/A3 (Krawinkler collapse)

Source: `docs/benchmark_roadmap.md` §3 (canonical); `docs/imk_deterioration_model.md`.

> **Status: ✅ Landed (2026-10-30)** — A0 (the Lignos–Krawinkler 2011 beam and
> Lignos et al. 2019 column calibration equations), A1 (the
> `hinge_backbone="imk"` `IMKBilin` material), A2 (single-member cyclic M-θ
> checks) and A3 (the IDA driver + collapse detection + bisection + the
> `Sa(T1)` collapse capacity) all landed and are archived in
> [`history/_done_log.md`](history/_done_log.md).  The **only remaining item**
> is the `enrich_hinge` build-time route (named at the end of this entry).

**Status (2026-10-27).** A1 machinery landed — `hinge_backbone="imk"` builds an
`IMKBilin` steel hinge (energy-based cyclic deterioration) in `opensees/_elements.py`.
A0 landed — beams (Lignos–Krawinkler 2011 θp/θpc/Λ) and columns (Lignos et al.
2019 — the monotonic-backbone parameters `My*`, `a`, `θp`, `θpc`, `Mr` +
cyclic-deterioration `Λ` Eq. 13, 2026-10-28).
**Remaining:**
1. ✅ Column cyclic-deterioration Λ — landed (2026-10-28): transcribed Lignos
   et al. (2019) Eq. 13 (`Λs` basic-strength deterioration, split at
   `Pg/Pye = 0.35`, capped at 3.0 rad; `Λc = Λk = 0.9·Λs`).  (Previously
   mis-attributed to Lignos & Krawinkler 2011 Table 3, which is beams-only.)
2. A3 frame collapse (SAC 3/9/20 with IMK; IDA vs Ibarra–Krawinkler 2005) —
   first increment landed (`enrich_imk` + 3-story `backbone="imk"`); the
   column axial ratio, NLTHA convergence, the 9/20-story matrices, the member
   role/type reconcile and the per-member axial ratio all landed 2026-10-28.
   ~~Remaining sub-items (beam unbraced length, IDA) tracked in
   `docs/imk_deterioration_model.md` §5 / `docs/imk_member_classification.md`.~~
   **IDA driver + collapse detection landed 2026-10-30** —
   `benchmarks/sac_run.py` gained `collapse_intensity` (the pure
   non-convergence / drift-threshold predicate), `_ida_run` (a single-builder
   IM ladder) and `run_ida` (record-based), tested by
   `tests/test_benchmark_sac_ida.py`.  **Bisection + `Sa(T1)` collapse
   capacity landed 2026-10-30** — `run_ida(..., tolerance=0.01)` bisects the
   first collapse intensity to a 1 % relative tolerance, and
   `sdof_spectral_acceleration` / `collapse_capacity_sa` report the median
   collapse capacity in `Sa(T1)` terms.  **Resolved 2026-10-30:** beam
   unbraced length (keep `Lb = L`, the bare-steel default) and Λ validation
   (Eq. 13 transcription + cap already unit-tested).  **Remaining:** the
   `enrich_hinge` build-time route (see
   `docs/imk_deterioration_model.md` §5 / `docs/imk_member_classification.md`).
   The residual-stiffness floor was **dropped 2026-10-30** — non-convergence is
   the canonical collapse criterion.

**Where.** `benchmarks/imk_calibration.py`; `opensees/_elements.py`
(`hinge_backbone="imk"`); `tests/test_benchmark_sac_imk.py`.

#### P42b — IK-2005 generic-frame collapse: collapse-capacity calibration (open)

Source: `docs/ik2005_generic_frame_benchmark.md`; `docs/benchmark_roadmap.md` §3.

**Status: ⚠️ Partial — investigation closed 2026-11-26.**  The 40-record ×
12-frame re-run is complete and the paper's median collapse curve is **not
reproducible from the OpenSees side** (a genuine DRAIN-2DX vs OpenSees
discrepancy).  The completed investigation — root-cause analysis, the close-out,
and the modal / pushover / drift-demand validation — is archived in
[`history/_done_log.md`](history/_done_log.md).  **Remaining:** the broader
*collapse-capacity calibration* question (a reliable collapse-capacity model
calibrated against benchmark data) stays open.

#### P25 — classic support symbols as a third ``"standard"`` style

Source: this register, *DONE — support restraints*; `docs/dev_notes.md` →
*Support symbols*.

**Status: ✅ Landed (2026-11-28).**  The textbook symbols landed as a third,
opt-in ``restraint_style`` beside ``"block"`` (still the default) and
``"arrow"``, in `plotting/restraint_glyphs.py`:

- a hatched "ground" band for a fully **fixed** base;
- a **pin** triangle for `[1,1,1,0,0,0]`;
- a **roller** (triangle on two circles) for the single-translation sets;
- the **block** glyphs as the fallback for everything else, so no restraint set
  is ever left undrawn.

The two decisions were settled: **fixed/pin draw in the global X-Z plane** (a
vertical elevation) and **the roller in the plane normal to its restrained
axis**; and **the rotation glyphs fold into the fixed base** (one hatch, not
three squares + three circles — the per-DOF detail lives in the Inspector row).
`model/supports.py` names the three single-translation sets **"Roller"**, so the
glyph and the Inspector label agree.  The style is selectable from the View
toolbar's **Support** selector and persisted under ``display.restraint_style``.

Deferred: a rotation-only symbol (some codes draw a single roller for an
R-restraint) is **not** part of the standard set — those fall back to the block
discs.

#### P23 — GUI Milestone 4 remainder: interaction modes, element labels, macOS name, Property Tree
Source: `docs/gui_roadmap.md` milestone rows 3–4 and design rule 7;
`docs/dev_notes.md` ("macOS application-menu label", "PyVista picking contract",
"Mouse interaction: one policy, many mouse habits").

**What.** ✅ **Milestone 4 landed in both directions** — tree→viewport highlight,
viewport→tree select-and-scroll (`SelectionIndex` + the cell index) — and mouse
interaction became configurable: an `InteractionPolicy` (presets over knobs), the
click-versus-drag gesture, a tighter picking region, node priority and the
settings file.  The explicit Select / Orbit modes and modeless multi-select
(Shift/Ctrl-click add/toggle, a marquee drag) landed 2026-09-30 with the
multi-selection work (see [`history/_done_log.md`](history/_done_log.md)).  Three follow-ups remain:

1. **element-label display toggle** — `view.show_labels` is still greyed
   because nothing renders node/element labels; it needs a `labels` category
   in `PyVistaRenderer` before the toggle can exist.
2. **macOS application name** — the Application menu's `About` / `Hide` /
   `Quit` *items* are retitled at launch through AppKit
   (`app.rename_macos_application_menu`, now a declared macOS dependency), but
   the **bold menu-bar / Dock name stays `Python`**: it comes from the
   framework bundle the interpreter is built into, and survives Qt's names,
   AppKit retitles, `NSProcessInfo.processName` and two flavours of generated
   `.app` bundle (probes in `docs/dev_notes.md`).  A self-contained bundle that
   ships no OpenSees code is the route — recorded as the future option in
   **P22** — and `python -m fea_toolkit.gui` was added as the script-friendly
   entry point in the meantime.
3. **Property Tree** — the tab is still a greyed placeholder, but its original
   "list Sections / Materials / Loads / Cases" spec is **subsumed by the Model
   Tree**, which already lists every definition group (`models/model_index.py`'s
   `_DICT_GROUPS` / `_LIST_GROUPS`).  It is therefore **repurposed as a
   Quantities / Takeoff panel** — aggregated totals (length, volume, weight,
   with a grand-total weight row) per material, per section and per group — the
   "Bill of Materials" feature MIDAS / SACS / SCIA / CYPE all ship.  Qt-free
   aggregation landed 2026-12-02 as `model/quantities.py` (`model_quantities()`
   → `QuantitiesReport`), and `check_self_weight_consistency`,
   `selection_weight` and `io.report.material_summary` now share it — one
   weight computation.  Remaining: the GUI view (`gui/views/quantities_panel.py`)
   and tab wiring; weight = Σ volume × material `unit_weight`
   (force per volume, model units — no `g_from_units`, matching
   `check_self_weight_consistency`); a `unit_mass` (mass density) material
   would instead need `g_from_units(units)` (see §4.6 — no hardcoded
   densities).  Supersedes the §1.1 "object-kind groups" sketch.  Full plan:
   `docs/model_quantities_plan.md`.

#### P6 — Section fiber patches (P6a done — Channel/Angle/DoubleAngle/Tee; P6b deferred)
Source: repo-root `README.md` §5 "Section Types and Properties" table.

**What.** `to_fiber_patches()` is implemented for `ChannelSection`,
`AngleSection`, `DoubleAngleSection`, and `TeeSection` (P6a, 2026-08-25 -
centroid-shifted `patch('rect')` decompositions + per-shape tests); still
`🚧 Placeholder` for `SDSection` (needs polygon meshing); `EncasedSection`
(embedded section + concrete encasement) is implemented via the role-based
fiber contract - see P6b below.
"Frame Member Types (RC)" is `⚠️ Partial` in the README - materials, RC
section shapes, rebar auto-placement and Mander confinement are wired; the
remaining gaps are the P6b shape patches plus benchmark validation (see P5).

**Done (P6a, 2026-08-25).**
1. Channel / Angle / DoubleAngle / Tee decomposed into disjoint
   `patch('rect')` sub-regions mirroring the `ISection` (3-rect) /
   `BoxSection` (4-rect) pattern, re-centred on the elastic centroid via
   the shared `_rect_patches_from_regions()` helper so the fibre section
   has vanishing first moments (sum A*ybar = sum A*zbar = 0).
2. Per-shape tests in `tests/test_model.py`
   (`TestChannelSectionFiberPatches`, `TestAngleSectionFiberPatches`,
   `TestDoubleAngleSectionFiberPatches`, `TestTeeSectionFiberPatches`):
   patch count/type, `mat_tag` + `nfy`/`nfz` propagation, total area ≈
   section `A`, first moments ≈ 0.
3. README §5 table status flipped 🚧 → ✅ for the four shapes.

**Deferred (P6b).**
1. `SDSection`: mesh the multi-material `polygons` into fibre patches
   (arbitrary-polygon meshing).  No longer blocked on parsing — the
   SAP2000/ETABS/SAFE `SECTION DESIGNER PROPERTIES` shape tables are now read
   into `SDSection.polygons` (see `docs/sd_sections.md`); the remaining work is
   the polygon meshing / triangulation itself.
2. `EncasedSection`: `to_fiber_patches()` is **implemented** via the
   role-based fiber contract (encasement rectangle + overlaid embedded-steel
   patches, steel counted twice — a documented simplification).  Remaining:
   no parser path populates the encasement dimensions (`encasement_depth` /
   `encasement_bf`), so it is inert on real files; see
   `docs/e2k_import_plan.md` §7.
3. `ConcreteFilledTubeSection` / `ConcreteFilledPipeSection` (CFT) fibre cores
   are modelled **unconfined**; the CFT confinement model is deferred — the
   decision and researched recommendation are recorded in
   `docs/cft_confinement_plan.md`.

**Constraints.** Section geometric properties stay as-authored (from the
S2K text); patches must integrate with both `AnalysisBuilder` fiber sections
and Tcl export (`export_model_to_tcl`).

#### P39 — Section tools: St. Venant J for arbitrary polygons (SD-section fidelity)

Source: `docs/sd_sections.md` (import and roadmap); placeholder in
`src/fea_toolkit/model/section_tools.py`.

**What.**  SD sections now import with gross elastic `A`/`I33`/`I22` from
`polygon_props()`, but `J` is the **polar second moment** `I33 + I22` — exact
for a circle, only an upper bound for an arbitrary solid section (it over-counts
the warping restraint of a non-circular cross-section).  The true St. Venant
torsional constant needs a section-tools computation.  A `st_venant_j()`
placeholder module (`section_tools.py`) marks the home for this work and raises
`NotImplementedError` so no caller can silently get the polar-moment value from
it.

**Planned toolkit** (each is an independent follow-up):
1. **`st_venant_j(vertices, thickness=…)`** — thin-wall `Σ b·t³/3` / Bredt
   `4·Am² / ∮ ds/t` for thin-walled shapes; a Prandtl / finite-difference /
   boundary-element solve for solid sections, generalising `rect_props()`'s
   rectangular-bar series.  Then wire `polygon_props()` to call it (replacing
   the `J = I33 + I22` line).
2. **Section moduli `Z33`/`Z22`** from extreme fibres, once the SD local-axis
   orientation is pinned down.
3. **`SDSection.to_fiber_patches()`** — triangulate the polygon into concrete
   patches plus rebar from the `REF LINE`/reinforcement records (unblocks P6b
   item 1; the SD polygon parsing that P6b flagged as missing is now
   implemented).
4. **Centroid/shear-centre offsets** (`cg_offset_2/3`, `ecc_v2/v3`) once the
   reference-point convention is confirmed.

**Resolved / remaining (same doc).**  The SD frame-section axis mapping
(`X` → local 2, `Y` → local 3) is now applied and confirmed against a real
ETABS export, so `I33`/`I22` are no longer swapped.  Still open: the
wall-pier (vs frame) local-axis default, and whether a non-90 `ANGLE` is
already baked into the exported `POLYCORNER` coordinates.  Each follow-up
above should be validated against such an export (a small model with
hand-computable SD sections, at `ANGLE 0` and a known rotation).

**Where.**  `src/fea_toolkit/model/section_tools.py` (pure geometry, no
OpenSees); wire `st_venant_j` into `polygon_props()` once item 1 lands.

#### P7 — Python-native nonlinear dynamic (time-history) integration
Source: `docs/nonlinear_dynamic_analysis.md`; repo-root `README.md`.

**Status: ✅ Landed (2026-12-08).**  `run_nonlinear_dynamic_analysis()` runs
in-process through the **native Newmark runner**
(`opensees/_runner_dynamic.py` → `AnalysisBuilder.run_transient_analysis`), so
nonlinear time-history no longer depends on Tcl/Xara.  The native path itself
landed 2026-11-23 (recorded under P43 in `history/_done_log.md`); the two
remaining close-out items landed 2026-12-08:

1. **Failure path.**  `run_nonlinear_dynamic_analysis` now sets
   `metadata["error"]` when `converged_steps == 0` (partial non-convergence
   stays unmarked — a legitimate dynamic-instability / collapse, not an error);
   `tests/test_nonlinear_dynamic.py`.
2. **Tcl/Xara comparison re-scoped.**  The original "native matches the
   Tcl/Xara path" check is dropped (`milestones.md` M2 AC2): the Tcl export
   never applied seismic mass (a `UniformExcitation` with no mass produces
   zero response), and a native-vs-Tcl match would only compare two OpenSees
   front-ends, not independent physics.  The native runner is instead anchored
   to the SDOF resonance closed form, the published SAC El Centro / LA21
   response and the base-shear equilibrium identity
   (`tests/test_runner_dynamic.py`, `tests/test_benchmark_sac3_nltha.py`).

**Deferred.**  `HHT` (α=−0.1) as an alternative integrator — Newmark β=¼ γ=½
is the working default; HHT remains a future option, not an AC item.

**Where.** `opensees/_runner_dynamic.py`, `analysis/nonlinear_dynamic.py`;
`tests/test_runner_dynamic.py`, `tests/test_nonlinear_dynamic.py`.

#### P19 — Member-interior force stations (storey profiles are end-force only)

Source: `docs/force_diagram_unification.md` → *Storey profile (2D default)*;
internal benchmark notes.

**Landed (2026-11-28) — Option A's reporting reconstruction.**  The per-case
span-load block is stored (schema v6: ``static/<case>/span_load_*``), projected
to element-local intensities via ``span_load_local_intensities`` and read back
through ``ResultsRepository.span_loads()``; ``member_force_at_t`` +
``sample_member_forces`` re-expand the I-end force + span loads; and the
per-member 2-D diagram / object report reconstruct the interior instead of a
straight I→J line, degrading gracefully when the block is absent.  The
`sum_storey_forces(mode="cut")` wiring and Option B's ``eleResponse``
section-force sampler (``AnalysisBuilder.extract_section_force_stations``) are
in.  The per-element-type strategy (reconstruct where linear, split where
nonlinear, store true section forces only sparsely) is recorded in
`docs/member_force_reconstruction.md`; the remaining follow-ups are below.

**What.** Every element-force archive stores **two samples per member** — the
I- and J-end local forces (`eleResponse(tag, "localForces")`, 12 components) —
and **no span-load arrays**.  Two consequences, both measured on the benchmark
model:

1. The 2D storey profile's cut transport assumes force constant / moment linear
   along the member.  For the **2832 frame distributed loads** in that model
   (pipe dead/live, wind, pipe lateral) the internal force varies *between* the
   ends, so the reconstructed interior value is wrong mid-span.
2. "Where does the vertical load enter the structure" is not answerable at all:
   the load is distributed along members, so it has no level of entry — only the
   two integrated end values are visible.  (The `"end"` storey mode's base value
   is the support *reaction*, not arriving load; see the design note.)

The interpolation is exact for an unloaded member and approximate for a loaded
one, with the largest error exactly where the model is most interesting — the
long-span beams carrying pipe load.

**Outline steps.**

1. **Option A (recommended first) — exact reconstruction from end forces +
   span loads.**
   * Store the per-element span loads in the NPZ.  They exist as
     `FrameDistributedLoad` on the mesh model; the archive currently omits them,
     so this is a schema addition + version bump (P18's marker).
   * Add `member_force_at_t(end_forces, span_loads, t)` in `model/` — the
     closed-form internal force/moment at parametric `t` (constant shear + linear
     moment with no load; linear shear + parabolic moment for a uniform load).
     This is the same superposition the element performs internally, so it is
     exact for linear-static and needs no extra OpenSees calls.
   * Point `sum_storey_forces(mode="cut")` and the 2D per-member diagram at it,
     replacing the "force constant, moment linear" transport.
2. **Option B (later, for nonlinear runs) — sample section forces in OpenSees.**
   `eleResponse(tag, "section", secNum, "force")` at `K` Gauss–Lobatto stations
   (``secNum`` is the **integration-point number**, ``1 … numSections``, not a
   section tag), stored as `force_stations (n_elements, K, 12)`.  Works for
   *any* analysis (including post-yield), but bloats the archive and is still
   only as fine as `K`.

**Validation.** Simply-supported beam under a uniform load → midspan
`M = wL²/8`; cantilever with a tip load → linear moment; a column under
self-weight → linear axial.  Benchmark re-check: the `DEAD` cut profile must stay
monotonic to 0 at the roof (the current invariant), and `COMB1` interior values
must move toward the beam's true mid-span moment.

**Constraints.** Keep the archive standalone (plotting must not require a model
object); a missing span-load array must degrade to today's
constant-force/linear-moment behaviour rather than raise.

**Follow-ups (re-ranked 2026-11-28) — landed 2026-11-28.**

1. ✅ **Record edge loads.**  Area→frame edge loads (`edge_loads_from_areas`) are
   recorded in the span-load block by the builder's edge-load branch.
2. ✅ **Option B archive block (sparse).**  Stored as the sparse per-case
   `section_force_*` block (schema v7), read via
   `ResultsRepository.section_force_stations`, gated by the opt-in
   `record_section_forces` builder flag.  The interior force is reconstructed
   from statics (end force + span loads) — exact elastic and post-yield; the raw
   section-response order (`[N, Mz, My, T]`) is kept only for cross-checking.
3. ✅ **3-D flag/tube interiors.**  `overlay_forces(span_loads=…)` subdivides the
   flag into reconstructed interior stations.
4. ✅ **Point loads.**  `member_force_at_t` / `sample_member_forces` take an
   optional `point_loads` iterable (shear step, moment kink); the `-beamPoint`
   branch records into the `point_load_*` block (schema v8), read via
   `ResultsRepository.point_loads()`.
5. ✅ **Story stability coefficient θ.**  `storey_stability_coefficient` /
   `storey_stability_coefficients` in `model/storey_response.py` screen the
   P-Δ sensitivity of the system — see **P52**.

#### P22 — Desktop GUI (Qt/PySide6) design & roadmap
Source: `docs/gui_roadmap.md`.

**Status: ⚠️ Partial — Milestones 1–7 and 10 landed (viewport spike, chrome, tree
inspector, bidirectional selection, static run, load rendering, deformed/force
diagrams, quad view); Milestone 8 (persistence) and the Property Tree (P23)
remain open.  Workflow authoring landed in full (P29–P36): the Recipe panel and
Model-menu presets, the modal / spectrum / pushover / NLD / IDA recipe verbs, the
command palette (P31), named selections + the document-lifecycle verbs (P35), and
the benchmark library panel (P46).  A post-review reorganisation extracted the
window's document state into `gui/session.py` (`Session`), split the orchestration
into four Qt-free controllers (`results_presenter.py`, `project_controller.py`,
`analysis_controller.py`, `recipe_controller.py`), promoted the document envelope
to `io/document.py`, and closed the results write seam with
`ResultsRepository.write()` — see `docs/gui_roadmap.md` §9 (post-R6) and
`docs/dev_notes.md` §21.**

**DONE (2026-10-02) — File ▸ Save model…** writes the preprocessed ``MeshModel``
to a JSON (codec) / NPZ / HDF5 (stage) file, gated on a preprocessed model
existing, and the same operation is available as the **`save_model`** recipe
verb (``path`` + ``fmt``) — both delegate to
``io.stage_writer.write_model_file``, so the menu and a recipe save identically.

**What.** A native, document-centric desktop application wrapping the
package's existing workflow (import `*.s2k` → display geometry and loading →
query objects → run analyses → view results), built around a central 3-D
visualisation screen with the classic CAE chrome — menubar, top toolbar,
right-edge view toolbar, Model Tree, Property Tree, Property Inspector, a
bottom Message Log dock, and a status bar (ASCII layout in
`docs/gui_roadmap.md` §1.1).

**Decision.** Build on **Qt for Python** — **PySide6** as the binding
(accessed via `qtpy`) plus **`pyvistaqt`** to embed the existing PyVista
renderer as a `QtInteractor` central widget, shipped as a new optional
`[gui]` extra (Python 3.10+, driven by `pyvistaqt`; the core stays at 3.9).
PySide6 is the application shell and `pyvistaqt` is the viewport bridge —
complementary layers, not alternatives.  Qt is the only candidate giving
native docking, tree/property widgets and PyVista's official Qt integration;
Tkinter, wxPython, Dear PyGui and PyVista's in-window widgets were rejected
(see `docs/gui_roadmap.md` §3).

**Scope note.** All five workflow steps already have package entry points
(`SAP2000Parser`, `ModelViewer`, the `plot_interactive_viewer` pick callback,
`AnalysisBuilder.run_*()`, the unified `plot_*` / `write_results_npz`).
The **only net-new visualisation capability** was **load rendering** — since
landed as `render_loads()` on `RenderBackend` fed by the model-layer glyph
extractor, plus the **Show load values** toggle (`docs/gui_roadmap.md` §4.1).
Three first-class UX requirements are designed
in from the start rather than retrofitted: **lazy tree population**
(`QTreeView` + `QAbstractItemModel`, never `QTreeWidget`), **bidirectional
tree ↔ viewport selection sync**, and **persistent dock layout** (`QSettings`).
Two stack caveats are recorded in `docs/gui_roadmap.md`: the
`PySide6` × `pyvistaqt` version pair, validated in Milestone 1 (§3.3), and batching
viewport geometry into a `MultiBlock` with render-once (§3.4).

**Outline steps.**
1. ✅ Scaffold the `[gui]` extra (`PySide6`, `pyvistaqt`, `qtpy`), verify the
   version pair, + lazy-import stub `src/fea_toolkit/gui/__init__.py`.
2. ✅ Viewport spike: refactor `PyVistaRenderer` to accept an injected plotter,
   add `QtRenderBackend`, give `setCentralWidget` a `QWidget` container
   (quad-view ready), embed `ModelViewer` in a bare `QMainWindow` (batched
   `MultiBlock` render-once deferred to the chrome milestone).
3. ✅ Main-window chrome: menubar, top toolbar, right-edge vertical view toolbar,
   the dock layout (left: tabbed trees over inspector; bottom: message log),
   status bar, axes triad + view cube.  Domain actions are greyed placeholders
   naming their milestone; ``Open`` is wired.
4. ✅ Model Tree (lazy) + Property Inspector driven from `SAPModelData`;
   the inspector populates from the selection's dataclass.  (The Property Tree
   tab is repurposed as a Quantities/Takeoff panel — see P23 — and the original
   `AppController` sketch is superseded by the four post-R6 controllers.)
5. ✅ Bidirectional tree ↔ viewport selection sync (`controllers/selection.py`),
   reusing the existing pick data.
6. ✅ Import + analysis `QAction`s on a worker thread (`QThread`), with progress
   and results marshalled to the status bar and message log — the analysis
   actions now compose recipe verbs (`[run_static, combine, load_verification]`)
   via `controllers/analysis_controller.py`.
7. ✅ `render_loads()` on `RenderBackend` + model-layer glyph extractor (and the load-value labels).
8. ✅ Results + export menus reusing the `plot_*` / `write_results_npz` surface —
   writes go through `ResultsRepository.write()`.
9. Persistence (`QSettings` geometry + dock state) — Milestone 8, still open.
10. ✅ Headless tests (`QT_QPA_PLATFORM=offscreen`, `ops.wipe()` hygiene, a
    `needs_gui` marker alongside `needs_pyvista`) — the marker, conftest
    probe and a Milestone-1 smoke test landed with steps 1-2.

**Open decisions.** All resolved — native Qt, PySide6 (via `qtpy`), all three
left-dock panels (Option A), the message log included, the 3.10+ GUI floor,
the `PySide6` × `pyvistaqt` version pin (validated: `PySide6 6.11.2` ×
`pyvistaqt 0.13.1` × `qtpy 2.4.3`) and the first-milestone scope — see
`docs/gui_roadmap.md` §3.3 and §8.

**Future option (unscheduled) — a self-contained bundle that drives OpenSees
externally.**  The caveat in `docs/gui_roadmap.md` §5 — a *distributed*
application that imports OpenSeesPy needs OSU's commercial licence — applies
to **shipping** the software, not to invoking a copy the user installed.  A
py2app / PyInstaller bundle containing **no OpenSees code**, calling a
separately-installed OpenSees interpreter as an external program, is therefore
a viable route; it is also the only way to fix the macOS application name
(`docs/dev_notes.md` → *macOS application-menu label*).  Sketch:

1. an analysis-case Tcl writer for static / modal / spectrum / pushover --
   today `opensees/builder.py` exports the model deck and pushover only;
2. a subprocess runner that locates the external `OpenSees` executable,
   streams its stdout to the message log and the progress bar, and cancels by
   stopping the child process;
3. a recorder-output → NPZ importer, so the viewers, reports and
   `write_results_npz` consumers work unchanged (the GUI already reads NPZ);
4. a capability matrix: model features the Tcl deck cannot express need an
   explicit list, with the existing Tcl material/section export as the parity
   baseline;
5. packaging compliance for what *is* bundled -- Qt's LGPL-3.0 notices and the
   relink obligation, plus signing / notarisation for distribution.

The GUI's analysis actions would pick the external runner when OpenSeesPy is
absent, or by user choice.  Deferred until a packaged app is actually wanted;
the licensing position is recorded in `docs/licence.md`.

#### P31 — Workflow Phase D: the command palette and script interop
Source: `docs/workflow_authoring.md` § *Roadmap*.

**Status: ✅ Landed 2026-11-14** — design in [docs/workflow_palette.md](workflow_palette.md).
The command grammar (`compile_command` / `step_to_command` in
`workflow/command.py`, reusing `Selection.scan_clauses`), `satisfied_kinds` in
`workflow/recipe.py`, the `Ctrl+K` palette (`gui/views/command_palette.py`),
the command echo (presets and the palette log their `step_to_command` form),
and `Recipe.from_python` (the `RECIPE = {…}` literal, no `exec`).

**What.** Authoring ergonomics, independent of P30:

1. **A command palette** (`Ctrl+K`): a command string compiles into a `Step` —
   reusing the existing `Selection.from_string` grammar for the scope, so there
   is **no second selection language** — and is inserted into the recipe.
2. **A command echo.**  Every mouse action appends its equivalent step (the
   Model-menu presets already do this), and the log shows the recipe's JSON
   form, so a session is always replayable and a workflow built by clicking can
   be handed on as data.
3. **Importing a Python script back into a recipe**, where the script's steps are
   expressible as verbs — the inverse of `Recipe.to_python()`.
4. **Precursor-aware completion.**  The palette reads the same `kind` / `needs`
   metadata the recipe panel and the validator use (Decision 0, in
   `docs/workflow_authoring.md` → *Precursors*), so it can grey a step whose
   precursor is missing or offer to insert it — one ordering vocabulary, never a
   second one.

**Why it is separate from P30.** P30 is about *output*; P31 is about *input*.
Neither blocks the other, and a user gains from either alone.

#### P35 — Named selections, and the document-lifecycle verbs (open / close / save)

Source: the 2026-10-02 planning session (post-review); pairs with workflow
Phase E (P32) and the GUI model tree.

**Status: ✅ Landed 2026-11-14.**  `NamedSelection` +
`Selection.selections` / `exclude_selections` (round-tripping through
`to_string` / `from_string`), `resolve_named_selections`, the `select` / `open`
/ `close` / `save` verbs (``SESSION`` kind + ``StepContext`` document state +
``next_version_path``), the **Selections** tree group and `Model ▸ Name
selection…`.  The two follow-ups landed too: (1) **graphical-pick authoring** —
`Name selection…` now offers to save the current viewport / tree selection (a
pick) as the named selection's ids, falling back to the expression prompt when
there is no pick; (2) `resolve_named_selections` is wired into the verb layer
(`run_recipe` resolves a step's `selections` / `exclude_selections` against the
document's store before the verb runs), so a `mesh` / `scale_sections` / check
step that references a named selection now sees concrete ids.

**What.** Two related additions, both agreed:

1. **Named selections.**  Define a selection **by text** (the existing
   ``Selection.from_string`` grammar) or **by graphical pick** (the viewport /
   tree selection), save it under a name, and show it in the Model Tree under a
   dedicated **Selections** node.  A named selection is a saved ``Selection`` —
   the workflow layer's scoping primitive — so it is **not** folded into SAP
   ``Groups`` (file-derived, already the ``Selection(groups=...)`` filter);
   instead it follows the synthetic-``DataViews``-group precedent
   (``gui/models/model_index.py`` ``views_group``).  **Middle path (agreed):** a
   step may also *reference* a named selection as its scope — a new
   ``Selection.selections=[...]`` field, serialised through
   ``to_string()``/``from_string()`` — so it composes with the existing grammar
   without conflating storage.

2. **Document-lifecycle verbs.**  ``open`` / ``close`` / ``save`` as *recipe*
   verbs that mutate the working document (agreed), with default versioned
   filenames — a ``next_version_path(path)`` helper inserts ``_v1``/``_v2``…
   before the extension.  ``close`` takes ``save`` (bool) and ``versioned``
   (bool); ``save`` takes ``path``/``versioned``; ``open`` takes ``path`` (format
   auto-detected via ``io.model_loader.load_model_data``).  A ``select`` verb
   makes (or applies) a named selection (``name`` + ``expression`` or ``ids``).

**Design decisions (settled 2026-10-02).**
- ``open``/``close``/``save`` are recipe verbs that mutate document state:
  extend ``StepContext`` with a document handle (current path + dirty flag +
  named-selections store) and a new ``SESSION`` result kind; ``open``/``close``
  replace/clear ``model_data``/``model``.  A recipe beginning with ``open`` is a
  *document recipe* — the honest generalisation of ``run_recipe``.
- Named selections render under a dedicated **Selections** node (not SAP
  Groups), with the middle-path step-scope reference provided as well.

**Sequencing.** Foundation first (``NamedSelection`` + the Selections node +
text/graphical authoring), then the document verbs once the ``StepContext``
extension is decided.

**Touches (anticipated).** ``model/selection.py`` (``selections`` field),
``model/named_selection.py`` (new), ``gui/models/model_index.py`` (Selections
group), ``workflow/steps.py`` (``SESSION`` kind + ``StepContext`` document
state), ``workflow/verbs/{open,close,save,select}.py``, ``io/`` (versioned-path
helper), and the GUI's tree + selection-authoring surface.

**Follow-up (document-recipe GUI completion).** ✅ **Landed 2026-11-16** —
`run_recipe` records the final document state on `RecipeRun` (`document` +
`document_reset`), and `RecipeController._finished` adopts it (via
`RecipeController._adopt_document`) *before* registering results — so a recipe beginning with
`open` replaces the window's `_store` and its results attach to the document
the user is now looking at, instead of the stale one.

#### P46 — Benchmark library panel (validated example models)

Source: `docs/benchmark_register.md` (index/status) and
`docs/benchmark_roadmap.md` (plan); the existing
`gui/views/benchmark_dialog.py` / `generic_frame_dialog.py` entry points
(`MainWindow._on_open_benchmark` / `_on_open_generic_frame`).

**What.**  The benchmark models in `fea_toolkit.benchmarks` (SAC / FEMA 355C,
the 12 Medina generic frames) are validated in headless scripts
(`scripts/run_*.py` → `run_matrix` / `collapse_capacity_sa`); that harness
stays **outside the GUI**.  This item gives the GUI a **library of example
models**: a dock/tab listing the benchmark studies (tier, coverage, status)
that lets a user open one to *follow* the documented research process, compare
against the paper if they want, or just use it as a trusted reference model.

**Status: ✅ Landed 2026-11-16.**  The `build_model` verb, the structured
catalogue + sync test, the builder mapping (`builder` / `builder_params`) and
`benchmark_recipe(id)`, and the **Open example…** chooser (the example builders
then the catalogue listed with tier/status badges; "Open" presets a
`build_model` + `mesh` recipe) are
all in — the built model displays through the existing `document_reset` →
`RecipeController._adopt_document` path, so no `MODEL`-result branch is needed.  The two legacy dialogs
(`benchmark_dialog.py` / `generic_frame_dialog.py`) are retired: their
region/stories/design/direction and frame-code pickers folded into the
`build_model` step's `choices` (rendered as dropdowns), the IK-2005 frame is
opened from the chooser, and FEMA 355C (supporting code, not a §3 row) is
offered as a builder in the same *File ▸ Open example…* chooser.

**Two decisions (settled 2026-11-16).**

1. **Benchmarks enter as recipes, not a harness.**  "Open a benchmark" presets
   a `Recipe` into the Recipe dock — a new `build_model` verb (delegating to
   `build_fema355c` / `generic_frame.build_model` / `sac.load_model`, which
   already return `SAPModelData`) followed by the existing single-run verbs
   (`run_static` / `modal` / `pushover` / `ida`) and `chart`.  One spelling
   (anti-pattern 17: the panel *presets* a recipe and runs it); follow /
   modify / discard comes free from the Recipe dock.  The batch validation
   sweep is **out of scope** and stays in `scripts/`.
2. **Structured catalogue + hand-edited register, guarded by a sync test.**  A
   thin `BenchmarkEntry` dataclass catalogue (`benchmarks/catalogue.py`,
   OpenSees-free so the panel renders before any model is open) holds
   `id / title / type / tier / status / doc / test / recipe` plus optional
   `paper_reference` + `expected` scalars.  The register's §3 table stays
   **hand-authored** and gains a Status + Notes column; a sync test parses §3
   and fails CI when `title / tier / status` disagree with the catalogue.  One
   owner per fact (§7.4): the register owns the documentation facts, the
   catalogue owns the code facts (the recipe reference, which no Markdown
   table can hold).

**Status is a badge, not a filter.**  Every benchmark is listed, validated or
not: in-progress studies (e.g. the IK-2005 generic-frame collapse, P42b) appear
with a ⚠️/🚧 badge and a
Notes pointer to the per-benchmark doc, never hidden.

**Deferred (future consideration).**  A ground-motion *suite* / repeated NLTHA
step is not in the recipe now, but it is the natural extension — seismic
validation of a design runs one model over a suite of records — so record it
as a future *analysis* step, not a sweep verb today.

**Where.**  `benchmarks/catalogue.py` (new, OpenSees-free), a `build_model`
verb in `workflow/verbs/`, per-benchmark recipes, a
`gui/views/benchmark_library_panel.py` replacing the two dialogs (their
region/n_stories/design and frame-code pickers fold into the `build_model`
step's parameters), a sync test, and the register §3 Status/Notes columns.
`benchmark_register.md` §3 stays hand-edited.

### Tier 4 — Deferred / low-priority

#### P8 — Tcl-exporter merge (deferred)
`export_model_to_tcl()` (`opensees/builder.py`, SAPModelData-based) vs
`export_mesh_model_to_tcl()` (`opensees/recorder.py`, MeshModel-aware).
**Verification (2026-08-21):** independent implementations, no trivial
delegation.  If merged: one `isinstance` dispatcher + deduplicated shared
preamble/recorder emission.  Larger dedicated refactor — intentionally
deferred; keep the cross-references between `docs/tcl_export.md` and the
recorder doc current in the meantime.

#### P10 — Pushover fiber-level output (Phase 5, future/deferred)
Source: `docs/pushover_results_storage_viz.md` §Phase 5.

**What.** Per-element, per-integration-point, per-step fiber stress/strain
output via `pushover_record_fiber: True` (requires an explicit
`pushover_record_selection`).  Deferred until the envelope/step-recorder
layers (Phases 1–4) are stable.

#### P11 — Misc documented follow-ups
- ~~`asce41.hinge_length()` signature~~ ✅ **done 2026-10-14** — aligned to the
  unit-aware `(section, concrete, steel, units, *, elem_length)` form
  (strengths in SI Pa, consistent with `capacity.gb50010`); the legacy
  `(md, sec_name, elem_length)` entry point survives as
  `model.checks.compute_asce41_hinge_length`, which resolves the
  section/material and converts model → Pa before delegating.  Source:
  `docs/capacity.md`.
- **PSUMAT / CSMM smeared-plane-stress shell concretes** — ✅ **closed
  2026-10-14 (blocked).**  Package support (`PlaneStressUserMaterial` +
  `PlateFromPlaneStress` fields, `_create_nd_materials()` dispatch, `to_tcl()`
  emission) is in place and activates on a non-restricted build; the shipped
  wheel's PSUMAT is a stub and CSMM construction fails, so it stays inert
  until a full (non-restricted) build is available.  See
  `docs/shell_support.md` Options C/D1.
- **Archive / retire the historical plan documents (2026-10-14).**  ✅ **Done
  2026-10-27** — the four complete plan docs (`archive/analysis_builder_migration_plan.md`,
  `archive/deprecation_plan.md`, `archive/csm_test_model_plan.md`, `archive/linting_fix_plan.md`) are
  tagged `category: [archive]`, moved to a dedicated "Archive (completed plans)"
  nav section, and the "DONE" register was split out of this log into
  [`history/_done_log.md`](history/_done_log.md).  The docs' unique tables are
  preserved whole in the archived pages, so no further folding is required.

#### P12 — LoadCombination table parsing (README §3 reconciliation)
Source: repo-root `README.md` §3 "Load Combinations and Analysis Types";
`LoadCombination` dataclass + `TestLoadCombination` in `model/sap_data.py` /
`tests/test_sap_data.py`.

**What.** Steps 1–2 are **done**, and the model is now lossless and
tree-driven:

- `io/s2k_parser.py::_get_load_combinations()` parses the
  `COMBINATION DEFINITIONS` table into `LoadCombination` instances —
  `combo_type` and design overrides from the first row, plus an ordered,
  **duplicate-preserving** `entries` list of `LoadCombinationEntry`
  (name, factor, `kind`, optional `Mode`).  Exposed as
  `SAPModelData.load_combinations`; the table is registered as *handled* in
  `io/table_registry.py`.
- Because the `.s2k` rows carry no reference-type flag,
  `model.load_combinations.classify_combination_refs()` resolves each
  reference name against the load cases and combinations, labelling it
  `"case" | "combo" | "unknown"`.
- `model/load_combinations.py` adds the tree layer (`build_combo_tree` /
  `build_combo_tree_dict` / `calculate_aggregate_factors`), the linear
  aggregator (`expand_linear_combination`) and composite generation
  (`generate_combination_results`).  A response-spectrum case — or an SRSS
  result — mixed with gravity forks into `+`/`−` composites (2ⁿ for n
  independent spectrum terms); an `Envelope` yields a max/min pair
  (`envelope_mode="maxmin"`) or one composite per branch *variant*
  (`"per_path"` — a branch that itself forks contributes one per variant), with
  the max envelope using the `+` magnitude and the min the `−`.
  `apply_composite_load_case()` / `generate_composite_results()` evaluate
  composites into NPZ-ready `static/{composite}/...` arrays, so a combination
  visualises exactly like a load case.
- `to_e2k_combo_dict()` projects the flat mapping onto the ETABS `E2K`
  dictionary shape (`TYPE` / `LOADCOMBO` / `LOADCASE` / `OTHER`) for parity
  with `E2K_utilities`.

**Step 3 — done.**  `analysis.combinations.build_combination_results()` expands
the model's combinations against the per-case result payloads and returns
composite payloads in the same shape, and
`AnalysisBuilder.export_results(..., model=md, expand_combinations=True)`
merges them into ``static_results`` in one call, so the composites land in the
NPZ as ordinary ``static/{composite}/...`` cases.  Only the load cases the
combinations reference need to have been run; a missing case raises a clear
``KeyError``.  `Envelope` handling is selected by ``envelope_mode``.  See
`docs/load_combinations.md` for the full operator reference and the sign-fork
rules.

**Step 4 — done (Absolute Add).**  `_generate_absolute()` expands an
`Absolute Add` into a single `operator="absolute"` magnitude composite
(`max = Σ|factorᵢ·xᵢ|`, `min = −max`), and `apply_composite_load_case()` reduces
it as an element-wise sum of absolute values.  A reference that itself expands
to several variants is first grouped into one `operator="abs_max"` child, so its
alternatives contribute a single element-wise maximum absolute value rather than
one term each.  Like SRSS it forks `±` when a Linear-Add parent mixes it with
signed terms, and its per-case metadata carries `family="absolute"` with no
coordinate.

**Remaining.**

- **Bulk run driver** — run exactly the load cases a requested set of
  combinations references (ergonomic, not structural).
- **`Range Add` operator** — per quantity ``max = Σ max(0, xᵢ⁺)``,
  ``min = Σ min(0, xᵢ⁻)``; emits **two** composites like `Envelope`.  **Not
  implemented.**  Its CSI definition assumes each contributing case carries its
  own maximum and minimum (a range — what a moving-load / pattern-load case
  produces), which the single-valued result model does not yet represent, so a
  per-case min/max range concept is needed first.  See
  `docs/load_combinations.md`.

**Nested combinations — verified, not hypothetical (checked 2026-09-18).**  A
combination may itself contain other combinations.  CSI's `cCombo` interface
documents this explicitly: `SetCaseList` / `GetCaseList` / `DeleteCase` each
take an `eCNameType` argument (`LoadCase = 0`, `LoadCombo = 1`) which
"indicates whether the `CName` item is an analysis case (LoadCase) or a load
combination (LoadCombo)"; the Load Combination Data form adds "more than one
instance of the same load case (or combination) can be used in a load
combination".  (Retrieved from CSI's API help files, which are published for
ETABS 2015/2016; SAP2000 exposes the same `cCombo` class through
`SapModel.RespCombo`.  A SAP2000-specific page was not retrieved, so treat the
SAP2000 *wording* as strongly indicated rather than directly quoted.  The
SAP2000 *Input File Format Manual* also documents a separate `COMBO` data
block, which has not been inspected.)

Consequences — all now handled:

- Reference kind is resolved **by name** (`classify_combination_refs`)
  rather than from a column, since names are unique across load cases and
  combinations.
- Both tree building and generation carry a **cycle guard** (`ValueError`).
- Linear factor expansion is offered only where the result really is linear
  (`expand_linear_combination` raises otherwise); `Envelope` and `SRSS` are
  handled as operators by `generate_combination_results`, while
  `Range Add` raises as unsupported (a future extension; `Absolute Add` is
  handled by `_generate_absolute` — see Step 4).
- `entries` is an ordered list, so repeated references — legal per the quote
  above — are preserved; the ETABS-side `combo_func` stores the same
  `(name, factor)` shape.

#### P13 — Joint Level 3 elements (Joint2D / beamColumnJoint)
Source: repo-root `README.md` §5 "Joint Modeling";
`docs/vecchio_emara_benchmark.md` §6.6; `docs/lowes_altoontash_benchmark.md`;
`docs/rc_joint_model.md` (production-path design note).

**Status: ⚠️ Partial — benchmark track + production emission + `set_*` verb
cluster + Level 2 `shear_panel` tier + panel-zone parser recognition landed
(2026-12-09); the bidirectional `Joint3D` build-and-run validation landed
(2026-12-10) via a local OpenSeesPy rebuild (one-line `OPS_Joint3D` arg-count
fix — see `benchmark_roadmap.md` §A1); the KLS strength benchmark (formula
first) landed 2026-12-10 and the Melo C-noSLT experimental anchor landed
2026-12-11, with the digitised 341-joint scatter deferred (Appendix A omits the
model inputs).**  Level 1 rigid end zones are implemented (`rigid_end_zones` /
`rigid_link_mpc`); Level 2 (a single shear-panel rotational spring) is landed
(the `shear_panel` tier, `joint_model="shear_panel"`).  The Lowes–Altoontash **benchmark track** is
built: the full 13-spring composition (8 `BarSlip` + 4 interface-shear + 1
shear-panel) reproduced from primitives in `benchmarks/lowes_altoontash_joint.py`,
plus the native `beamColumnJoint` element (`build_native_joint`, same 13-material
calibration), on the four-model cruciform (`lowes_altoontash_cruciform.py`: rigid
/ rotational / composed / native), with the manifest generator
(`lowes_altoontash_run.py` → `docs/assets/lowes_altoontash/lowes_altoontash_metrics.json`),
the digitised Park–Ruitong Unit 1 hysteresis (scan underlay + digitised metrics),
three test files and the `papers/lowes_altoontash_joint.qmd` report.  Peak strength
lands within ~8 % of the published 80.3 kN, and the **pinching ratio is resolved**:
the native element matches the digitised 0.48 almost exactly (0.47), while the
hand-built composition over-pinches (0.36) — so M2 AC1 (±10–15 %) is **met** for
the single specimen (stiffness scoped out as a member choice).  The *production*
path is now wired: `AnalysisBuilder._create_rc_joints` emits the native
`beamColumnJoint` / `BeamColumnJoint3d` element from the Preprocessor's
four-face `mesh.rc_joints` specs (joint detection + bar-group inference + the
four-face split with restraint inheritance), cross-checked end-to-end by
`tests/test_rc_joint_pr1.py`; `joint_extents` composes with Level 1 without
double-counting.  Landed 2026-12-09: the `set_joint_model` verb (Selection-scoped
tier + `bond` / `bars` overrides) and the `set_material_model` /
`set_element_formulation` / `set_hinge_model` member verbs, over the shared
`ModellingOverride` store (`model/sap_data.py`) resolved by the Preprocessor, and
the Level 2 `shear_panel` tier (two cores + one `zeroLength`, the benchmark's
`build_rotational_joint` structure — validated by
`test_shear_panel_emission_matches_benchmark_rotational`), and panel-zone parser
recognition: ``JOINT PANEL ZONE ASSIGNMENTS`` (S2K) / ``PANEL ZONE ASSIGNMENTS``
(E2K) parse into ``SAPModelData.joint_panel_zones`` (``JointPanelZone``), and a
joint carrying a panel-zone assignment defaults to the ``shear_panel`` tier
(global ``joint_model`` / a ``set_joint_model`` override still win).
Remaining (deferred — the NSEL Report 020 Appendix A omits the model inputs
``BI``/``f′c``, so a digitised point cannot be recomputed from the formula): the
digitised Kim–LaFave–Song 341-joint scatter cross-check.  The
KLS strength benchmark (`benchmarks/kim_lafave_song_joint.py` →
`papers/kim_lafave_song_joint.qmd`, `tests/test_kim_lafave_song_joint.py`)
landed 2026-12-10 — its first row closes against the published formula
(`τ_max = 0.483·BI^0.3·f′c^0.75`), the `Joint3D` element reaching it
independently in both shear planes (the element's no-damage binding needed a
local OpenSeesPy rebuild — one-line `OPS_Joint3D` arg-count fix, upstream
OpenSees/OpenSees PR #1882 pending — see `docs/benchmark_roadmap.md` §A1 and
`kim_lafave_song_benchmark.md`).  The first **experimental** anchor landed next:
the **Melo C-noSLT** benchmark (`benchmarks/melo_joint.py` →
`docs/melo_joint_benchmark.md`, `tests/test_melo_joint.py`) closes `Joint3D`
against the joint-shear-failing C-noSLT cruciform (Pohoryles et al. 2021 /
Melo et al. 2021): `τ_jh,exp = 3.63 MPa` derived from the measured
`Fmax = 45.2 kN` vs the KLS simplified peak `τ_max = 2.97 MPa` (ratio 0.82 —
the expected under-prediction for an out-of-range, unconfined joint), with the
element-mechanics recovery rows gated on the same upstream binding fix.

**Remaining (Melo anchor).** 1) ✅ Run `write_manifest()` on the fixed wheel →
commit the manifest, validate the base-shear convention — landed 2026-12-11: the
provisional 25 % `Fmax` tolerance resolved to a documented **1.275×** factor
(`V = M_joint/(H_col − h_b)` vs the MethodsX lever `2·L_b − h_c − h_b`);
2) ✅ the standalone `papers/melo_joint.qmd` + `references.bib` entries for
Pohoryles 2021 / Melo 2021 — landed 2026-12-12; 3) ✅ the joint + slab specimens
(C1, C-EC8) — the six-face build-and-run and the nonlinear fibre-section model
(`benchmarks/melo_slab_joint.py`) landed 2026-12-12, the pushover is
§3.13-blocked (near-singular tangent), and the section-level moment-capacity
check (`section_fmax_kn`) closes the member-flexure `Fmax` match: C1 = 70.9 kN
(1.12× 63.1) and C-EC8 = 109.1 kN (0.88× 123.9).

**Remaining (production path).**  A 2026-12-11 review of the four-face split and
joint preprocessing found four open correctness gaps, recorded as **P63** (gate
the split on a resolved shear-panel envelope), **P64** (`tier="rigid"` rigid end
zones), **P65** (apply panel extent + carried end offsets exactly once) and
**P66** (keep a joint load connected through the split) — **all landed
2026-12-12**.  The **GUI review** landed the same day: all four joint benchmarks
expose production `build_model()` builders (catalogue `builder` / `builder_params`
/ `builder_mesh_params` → `benchmark_recipe`), listed in the Open example…
chooser; the builders derive the members' elastic `A`/`I33`/`I22`/`J` from the
rectangle (previously 0.0, which made the model a mechanism) and carry a nominal
seismic mass, so `build_model → mesh → modal → pushover` completes on all four
and the viewer renders the deformed shape / summary table / ADRS.  The
`joint_shear_panel` envelope now flows on the frozen `BeamColumnJointSpec`
(`joint_shear_panel` field) so an analysis step need not re-supply the builder
config key.

**Outline steps.** 1) ✅ benchmark track — cruciform + 13-spring composition +
manifest + report (peak ~8 %); 2) ✅ pinching reconciled — the native
`beamColumnJoint` element matches the digitised ratio (0.47 vs 0.48), closing
AC1; the composed model's over-pinching (0.36) is traced to its explicit wiring,
not the calibration; 3) ✅ 3D build-and-run verified (`pushover_backbone_3d`
smoke test: the planar-3D cruciform reproduces the 2D native peak exactly) +
production wiring (`_create_rc_joints` native emission from `mesh.rc_joints`,
PR1 end-to-end cross-check); 4) ⚠️ the KLS strength benchmark landed (formula
first, 2026-12-10) with the digitised 341-joint scatter deferred; 5) ⚠️ the Melo
C-noSLT experimental anchor landed (2026-12-11); the `set_*`
verb cluster
(`set_joint_model` + `set_material_model` / `set_element_formulation` /
`set_hinge_model`), the Level 2 `shear_panel` tier and the panel-zone parser
recognition (`JOINT PANEL ZONE ASSIGNMENTS` / `PANEL ZONE ASSIGNMENTS`) landed
2026-12-09; 6) ✅ the joint + slab specimens (C1, C-EC8) and the **GUI review**
landed 2026-12-12 — four production `build_model()` builders (catalogue +
`benchmark_recipe` + Open example… presets), the members' elastic
`A`/`I33`/`I22`/`J` derived (was a mechanism), a nominal seismic mass, the
envelope carried on the frozen spec, and `build_model → mesh → modal → pushover`
running on all four benchmarks.

#### P14 — FRAME LOADS - POINT point loads + temperature loads
Source: repo-root `README.md` §7 (Medium) "Improved Load Handling".

**What.** `FRAME LOADS - POINT` (point loads on frames) is now **parsed**
into ``frame_point_loads``, carried through the Preprocessor, visualised by
``extract_load_glyphs``, and **applied** to OpenSees (transverse *and* axial
forces via ``eleLoad -beamPoint`` — the ``Py Pz xL Px`` form; point moments via
their consistent nodal loads — bending through the cubic-Hermite shape-function
derivatives, torsion via a linear ``rdist`` split — warned; under
``Corotational`` the forces fall back to the same consistent nodal loads,
warned).
Temperature loads are closed (no current demand).
Note: the pushover `lateral_load_type='point'` is a synthetic unit point
load for benchmark pushes — distinct from parsing user-supplied
`FRAME LOADS - POINT` data.
Note: point-load redistribution onto split children is by the relative
``rdist`` station only — it does not yet re-project a load onto a member whose
rigid end zones trim the flexible span, nor flag a station that falls inside a
removed panel (see ``_redistribute_frame_point_loads``).

**Outline steps.** 1) ✅ **done 2026-10-16** — `FRAME LOADS - POINT` parsing into
a new `frame_point_loads` field (carried through the Preprocessor and
visualised by ``extract_load_glyphs``); 2) ✅ **done 2026-11-23** — propagate
to OpenSees: transverse + axial forces via `eleLoad -beamPoint` (``Py Pz xL
Px``), point moments via consistent nodal loads (bending via shape-function
derivatives, torsion via a linear ``rdist`` split), and a `Corotational`
fallback to consistent nodal loads (warned once per member+type);
3) ~~temperature loads~~ ✅ **closed 2026-10-14 — no current demand**
(do not implement until a model actually needs them).


#### P16 — Parsed-but-unconsumed parser keywords
Source: `docs/parser_coverage.md` (register + reproducible audit method;
re-checked 2026-09-17).

**What.** Several `.s2k` values are parsed and stored on the model but reach
no consumer, so they look implemented while being inert.  The full register,
with the method to re-derive it, is `docs/parser_coverage.md`.

**Open items.**
1. `FrameElement.mirror_2` / `mirror_3` — mirror the drawn extrusion (and
   fibre mesh) for mirrored asymmetric sections.
2. `FrameElement.transform_stiffness` — apply, or explicitly refuse,
   SAP2000's stiffness transformation for the centroid offset in the builder.
3. `FrameEndOffset.rigid_factor` — support partial rigid-zone rigidity
   (`0 < RigidFactor < 1`) instead of always fully rigid.
4. ~~`SAPModelData.area_edge_constraints`~~ ✅ **closed 2026-10-14 — accepted as
   inert.**  The field round-trips through `Selection.filter_model` but no
   geometry/meshing consumer reads it; `find_constraint_edges()` stays the
   single derivation path.
5. ~~`AreaMesh.no_auto_mesh_at_edges` / `no_sub_mesh` / `min_size`~~ ✅ **closed
   2026-10-14 — accepted as inert.**  Parsed but deliberately not honoured by
   the area-meshing path; not on any roadmap.
6. Encased / circular-concrete / double-angle section fields — consume once
   those section types are implemented (overlaps P6b).

**Outline steps.** The items are independent; take them opportunistically.
When one is wired up, delete its row from `docs/parser_coverage.md` and record
the change in [`history/_done_log.md`](history/_done_log.md).

**Tooling.** The *table*-level companion to this register is
`docs/parser_coverage.md` § *Table coverage* +
`src/fea_toolkit/io/table_registry.py`: `fea-tables model.s2k` (or
`python -m fea_toolkit.io.table_registry model.s2k`) reports tables the toolkit
does not consume, and the review report includes the same section.


#### P44 — Profile the full B3 SAFE preprocess

Source: `docs/safe_import.md` § Performance.

**What.** Floor meshing itself is fast (~5 s on B3), but a *full*
`Preprocessor.run()` on the B3 `.$sf` model (> 5000 nodes, 324 areas) took
**> 2 min** — the cost is in the rest of the pipeline (frame splitting,
wall-slab intersection detection, coincident-node merging, edge detection),
not the new floor meshing.  Profile the run end-to-end, identify the hot
stages, and apply targeted fixes (spatial-index reuse, removing O(n²) scans)
before SAFE models become a first-class workflow.

**Where.** `src/fea_toolkit/opensees/preprocessor.py` (`run()`),
`src/fea_toolkit/model/geometry*.py`, `src/fea_toolkit/mesh/floors.py`.

**Outline steps.** 1) time each `run()` stage on B3 with `cProfile`; 2) rank by
cumulative cost; 3) fix the top offenders without changing the frozen-topology
contract (§3.2); 4) re-measure and record the numbers in
`docs/safe_import.md` § Performance.


#### P45 — Structured (rectangular) meshing for SAFE walls

Source: `docs/safe_import.md` § Floor meshing; raised 2026-03-11 (Trial v1.0.f2k).

**What.** SAFE's "Auto Rectangular" wall meshing is a *structured* grid — walls
are meant to stay rectangles.  The `.f2k` export normally bakes that grid in
(small ≈0.23 m² quads), but a few large wall objects (e.g. areas 49 / 62, 46 /
40 m² in Trial v1.0) are exported *unmeshed*, and `mesh_floors` deliberately
skips walls (`area_roles == "wall"`), so those parents reach the builder as a
single oversized shell.  Floors, by contrast, are arbitrary `n`-gons that must
go through gmsh's general mesher.

**Plan.** Keep the two meshing paths separate and role-gated:

* **walls → structured subdivision, never gmsh**: for each wall area whose edge
  length exceeds `floor_mesh_options["wall_max_size"]`, synthesize an
  `AreaMesh(auto_mesh=True, max_size=wall_max_size)` and run the existing
  `mesh_area_elements` (u×v rectangular grid, already honours openings and
  edge-restraint propagation).  Walls already ≤ `wall_max_size` (SAFE's baked
  sub-elements) are left as-is.
* **floors → gmsh `mesh_floors`** at `floor_mesh_options["max_size"]`
  (unchanged).

The Inspector now surfaces the inputs (`Role`, `Mesh Option`, `Mesh Size`,
`Auto Edge Constraint`, frame `Auto Mesh …`, node `Include In Mesh`) so the two
target sizes can be checked against the produced mesh before the build.

**Where.** `src/fea_toolkit/opensees/preprocessor.py` (`_mesh_areas` /
`_mesh_floors`), `src/fea_toolkit/model/geometry_mesh.py`
(`mesh_area_elements`), `src/fea_toolkit/mesh/floors.py`.

**Outline steps.** 1) after the gmsh pass in `_mesh_floors`, collect wall areas
with an edge length > `wall_max_size`; 2) build `AreaMesh` stubs and call
`mesh_area_elements` (or add a thin `mesh_walls` wrapper that reuses it); 3)
mark the parent walls `inactive` and merge the new wall sub-elements + nodes
into `md`; 4) re-run the SAFE integration test and inspect a large wall in the
GUI — it should subdivide into ≈0.25 m rectangles.



#### P47 — Pickable extruded frame skeleton (optional, future)

Source: quad-view selection fix (2026-11-16); `render_extruded_frames`
docstring and `docs/dev_notes.md` → *PyVista picking contract*.

**What.** The extruded frame solids drawn by `render_extruded_frames` are
deliberately **non-pickable** decoration: the line skeleton (`render_frames`)
is the pickable layer because it has exactly **one cell per frame**, so
`vtkCellPicker.GetCellId()` *is* the frame index.  The extruded mesh instead
has several faces per frame (~3 for `plates` detail, more for `solid`), so its
cell ids do not map 1:1 to frames.  This is exactly the bug class the
quad-view selection fix closed — the mirror path silently re-armed the
non-pickable extruded actor and picks began returning *face* ids that resolved
to the wrong element or to none.

**Why it might be worth doing.** A larger, "click-what-you-see" target.  The
cell picker tolerates ~13 px around the member *centreline*; for deep beams /
columns the visible solid surface is further than that, so clicking the edge
of a flange can miss even though it is clearly on the member.  A pickable
extruded skeleton would make the click target match the drawn volume.

**Design (if ever pursued).**

1. Make the extruded actor pickable again (drop the `SetPickable(False)` in
   `render_extruded_frames`; the mirror path's pickable-flag preservation is
   already in place).
2. Extend `SelectionIndex` with a face-count walk for the extruded mesh —
   mirroring `_shell_label` — so a face index maps back to its frame.  The
   face-per-frame count varies by section shape and `extruded_detail`, so it
   must come from the renderer (or a shared helper), never be hard-coded.
3. The solid surface sits in front of the centreline, so the extruded actor
   would win most ray-casts; decide whether the line skeleton stays pickable
   as a fallback or is demoted to decoration too.

**Constraints / risk.** A pickable extruded actor with a stale face→frame map
silently selects the wrong element — the very failure mode already fixed.
Never flip the flag without the mapping step, plus a regression test that picks
a frame *through the extruded surface* and asserts the correct label (the
real-backend probe pattern in `local/gui_pick_probe.py`).

**Where.** `plotting/renderers/pyvista.py` (`render_extruded_frames`),
`gui/controllers/selection.py` (`SelectionIndex`).

**Status.** **Optional** — no demand yet.  Do not schedule until click-target
accuracy on large sections is reported as a real problem.

#### P49 — Link (connection / isolator / damper) element support
Source: GitHub issue #3 — "Link objects are ignored: link-only nodes are dropped
while their restraints are kept, producing an unsupported (singular) model".

> **Status: ✅ Landed 2026-11-22** — Phases 1 and 2a–2e (parsing, per-DOF
> emitters, bearing elements, dispatch/warnings/runner defaults, the
> `check_hysteretic_backbone` + `isolate_base` verbs, and the E-Defense
> LRB-CLB / TPB + Morgan & Mahin FP benchmarks) are complete and archived in
> [`history/_done_log.md`](history/_done_log.md).  The **active** remainder is
> the *Deferred — known limitations* list, the *Interim import policy*, and the
> *Follow-up (pending external access)* below.

**What.** Link objects are parsed and, since **Phase 1**, **emitted** as
OpenSees elements.  `LINK PROPERTY DEFINITIONS 01 - GENERAL` / `02 - LINEAR`
and `LINK PROPERTY ASSIGNMENTS` parse into `SAPModelData.link_properties` /
`link_assignments`; the Preprocessor retains link-endpoint nodes; and
`AnalysisBuilder._create_link_elements` (`opensees/_links.py`) emits a
`twoNodeLink` with one `Elastic` uniaxial material per active DOF (a grounded
link becomes a `zeroLength` to a coincident fixed ground node).  ``Fixed``
DOFs get a near-rigid spring; `link_model: "elastic"` (default) uses the
effective stiffness for *all* link types, so elastic static / modal / RS
analyses work for linear and isolator links alike.

**Remaining (Phase 2).** The plan lives in
[`docs/nonlinear_link_plan.md`](nonlinear_link_plan.md).  **P2a (parse), P2b(i)
(per-DOF emitters) and P2b(ii) (bearing elements) are done**: `link_model:
"nonlinear"` now emits Gap/Hook (one-sided `Hysteretic`), Plastic (Wen)
(`Steel02` by default, `Hysteretic` via `wen_model`), the damper subtypes with a
clean 1:1 (`Viscous`/`Parallel`), the bilinear/friction dampers (`Hysteretic`,
post-yield ratio parsed), Rubber Isolator (`elastomericBearing*`) and
Friction Isolator (`singleFPBearing` + `Coulomb`/`VelDependent`), T/C Friction
Isolator (`singleFPBearing` + `VelDependent`, compression friction; the
tension-friction half is dropped with a warning) and Triple Friction Pendulum
(`TripleFrictionPendulum`).  Uncovered link types (multilinear, the S2K
triple-pendulum / high-damping-rubber isolator tables, the damper friction
directional/orthotropic subtypes, and unknown types) now **warn** at import
time (``NotImplementedWarning`` — see ``src/fea_toolkit/_warnings.py``) with a
request to report them, and are linearised on their effective stiffness; they
raise ``NotImplementedError`` only when there is nothing to linearise onto.
**Decisions (recorded in the plan):** D1–D3 the one-sided / backbone family
(Gap, Hook, bilinear, friction dampers) uses a single `Hysteretic`
backbone with neutral pinch/damage — not `ENT`/`ElasticPPGap`/`ElasticPP`;
**D10** Plastic (Wen) defaults to `Steel02` (smooth, explicit `Fy`, `R0`↔`n`),
with `Hysteretic` as the opt-in sharp-bilinear alternative and `BoucWen`
rejected (no explicit `Fy`); D4 friction isolator starts `Coulomb`,
`VelDependent` when `mu_fast`/`rate` present; D6 scope items 1–4,
benchmarks/stretch as follow-up.  The `Hysteretic` neutral defaults carry a
**one-time cyclic check**, to be exposed as a **workflow verb** so a generated
model's script re-runs it (plan §7, D7/D8).  `tests/test_link_nonlinear.py`
pins the compression-only backbone to `ENT`, the tension-only backbone to
`ElasticPP` (monotonic, D9), the `Steel02` smooth yield, the neutral-defaults
cyclic check, and the bearing/friction-model emitter args.  Link *local axes*
are parsed, including an arbitrary (non-axis-aligned) `CoordDir2`.

**Outline steps.** 1) ✅ parse connectivity (incl. grounded links).  2) ✅
`LinkProperty` + `link_assignments` + parse `LINK PROPERTY ASSIGNMENTS` /
`01 - GENERAL` / `02 - LINEAR`.  3) ✅ retain link nodes + emit
`twoNodeLink`/`zeroLength` in `AnalysisBuilder`.  4) ✅ P2a parse the `03+`
tables + E2K tokens into `nonlinear_params` sub-dataclasses.  5) ✅ P2b(i) emit
per-DOF nonlinear materials (Gap/Hook/Wen/dampers).  6) ✅ P2b(ii) emit bearing
elements (rubber/FP isolators).  7) ✅ P2c dispatch/warnings/runner-defaults +
registry (`_LINK_EMISSION_FAMILY`).  8) ✅ P2d check verb (`check_hysteretic_
backbone`) + base-isolation verb (`isolate_base`).  9) ✅ P2d benchmarks (§10) —
all four in `tests/test_link_benchmarks.py` (E-Defense LRB, Morgan & Mahin FP,
viscous damper (Pekcan/Mander/Chen), gap/pounding (Anagnostopoulos)); + ✅
`modeling_guidance.md` §10 (gravity-before-dynamic, bearing/material choices,
base isolation).  10) ✅ P2e bilinear/friction damper
family (`Hysteretic`, `Ratio` parsed) + non-axis-aligned `CoordDir2`; 11) ✅
full-model shake-table check (Phase A) — `benchmarks/e_defense.py` +
`tests/test_e_defense_lrb.py` reproduce the E-Defense 5-storey LRB-CLB building
(fixed-base 0.70 s, isolated ~2.9 s, JMA-Kobe NLTHA, drift < 1/200).  This
surfaced and fixed an emitter bug: `elastomericBearingPlasticity` was emitted
with `mu = 0.0` (NaN under static gravity); it now emits `mu = 1.0` (the
repo's LRB backbone benchmark value).  12) ✅ TPB configuration (Phase B) —
`TripleFrictionPendulum` (Dao et al. 2013) emitter in `opensees/_links.py` +
`benchmarks/e_defense.py` `config="tpb"` + `tests/test_e_defense_tpb.py`
(backbone 0.275 W at 1.13 m, first-slope period ~1.96 s, Kobe NLTHA).  The
element is `TripleFrictionPendulum` — `tripleFPBearing` is an unknown element
type in OpenSeesPy (verified against the installed library).
13) ✅ T/C Friction Isolator (singleFPBearing + VelDependent) — parse the
``09 - TC SLIDING ISOLATOR`` table (``Slow``/``Fast``/``Rate``) and the E2K
``ISOLATOR3`` tokens into ``FrictionIsolatorParams``; emit with a warning that
the tension-friction half (``SlowT``/``FastT``/``RateT``) is dropped.
☐ multilinear, damper directional/orthotropic.

**Deferred — known limitations (P49), recorded 2026-11-22 so they read as
tracked follow-ups, not fresh bugs:**

* **Multilinear Elastic/Plastic backbones** — the `03`/`11` force-deformation
  tables are *recognised but not imported*: the backbone points are dropped and
  the link linearises on its effective `Ke` (warned).  No OpenSees uniaxial
  material reproduces an arbitrary piecewise-linear backbone cleanly, so this
  stays a warn-and-linearise path (plan §4, §9).
* **Damper friction directional/orthotropic subtypes** — no clean 1:1 per-DOF
  uniaxial emitter; linearised on `Ke` (warned).
* ~~**Nonlinear `K` for Gap / Hook / Wen**~~ ✅ resolved 2026-11-22 —
  `GapParams`/`HookParams`/`WenParams` now carry a per-DOF nonlinear ``k``
  (distinct from the effective ``Ke``), populated by both parsers and used as the
  backbone slope by the emitters (falling back to ``Ke`` only when no nonlinear
  ``K`` was stored).
* **Named coordinate systems in `CoordDir1`/`CoordDir2`** — `_direction_vector`
  resolves global-axis tokens (`+X`, `-Y`, …) and coordinate triples only; a
  *named* CSYS (or any unparseable token) returns `None` and the link falls
  back to its I→J geometry axes (pinned by `test_direction_vector_parsing`).
  Resolving SAP2000 named CSYS would need a `COORDINATE SYSTEMS`-table parser.
* **Grounded links / bearings emitted in the builder, not the Preprocessor** —
  the coincident fixed ground node and the `zeroLength`/bearing element are
  created at emission time (`AnalysisBuilder._create_link_elements`), not as a
  topology mutation; that is deliberate (the builder owns the OpenSees domain),
  so "move grounded links into preprocessing" would only make sense if the
  ground node had to participate in topology (it does not).
* **Exponential damper → `Viscous` (approximation, not a Maxwell `ViscousDamper`)**
  — the emitted `Viscous(C, α)` is a pure dashpot, which *omits the source
  model's series flexibility*: CSI's exponential damper couples the dashpot
  with a series elastic spring, so its force-relaxation transient is not
  reproduced.  Recorded in plan §4 as a fidelity limitation.
* ~~**Damper `C` vs `Ce` conflation (units bug)**~~ ✅ resolved 2026-11-22 —
  `DamperParams` now carries a per-DOF nonlinear dashpot coefficient ``c``
  distinct from the effective ``Ce``; `_scale_link_properties` scales ``ce``
  linearly (F/L) and ``c`` by ``F/L^cexp`` (previously ``ce`` was scaled by
  ``F/L^cexp`` — a units error for the *effective* coefficient), and
  `_damper_dof_mat` uses ``c`` (falling back to ``ce`` with exponent ``1.0``
  when ``c`` is unset — only a supplied nonlinear ``c`` uses ``cexp``).  The
  parser does not yet populate ``c`` from the damper
  table's ``C`` column — blocked on a real export (interim note below).
* ~~**`nonlinear_params` codec round-trip**~~ ✅ resolved 2026-11-22 —
  `io/model_codec` now decodes the ``__type__`` discriminator to the concrete
  `LinkNonlinearParams` subclass; previously a saved/reloaded model degraded
  `nonlinear_params` to a plain dict.  Test:
  `tests/test_model_codec.py::test_nonlinear_link_params_round_trip`.
* ~~**Fixed-DOF penalty fallback**~~ ✅ resolved 2026-11-22 —
  `_link_fixed_stiffness` scales a fully-rigid link's penalty off the stiffest
  effective stiffness across *all* link properties (warning + dimensionless
  `1.0` only when the model has none), instead of a bare `1.0e6` magic number.
* **`check_hysteretic_backbone` runs a 1-DOF truss rig** — the cyclic check
  drives the *material* through a cycle in a 1-DOF domain (mirroring the
  component test) rather than re-building the full 3D `AnalysisBuilder` domain;
  that keeps the check cheap and material-focused, at the cost of not
  exercising the assembled element.
* **Bearing/spring orientation & validation gaps** — the TPB
  (`TripleFrictionPendulum`) and single-FP shear orientation, coincident-node
  default axes, and the rubber shear-law / nonlinear-params validation are
  exercised by the benchmark tests (`test_e_defense_tpb.py`,
  `test_bearing_behavior.py`, `test_link_benchmarks.py`) rather than by
  dedicated emitter-arg assertions; adding those, plus bearing/spring
  docstrings, is a documentation/validation polish item, not a correctness gap.

**Interim import policy for unverified CSI columns (2026-11-22).**  Until a real
SAP2000/ETABS export confirms the remaining token/column names (Wen ``ratio``/``n``,
the damper ``C``/``Cexp`` columns, E2K per-DOF ``NONLIN``, E2K link axes, S2K
``PropMod`` modifiers, the link-axis ``Plane``/``Axis`` columns), the parser must
keep working on what it *does* know and degrade honestly on what it does not:
parse the columns whose names are already confirmed, and when a source carries a
field the importer does not yet interpret, emit a targeted
``NotImplementedWarning`` ("…is not parsed yet; please send this export to …")
and continue on the effective-stiffness linearisation — never raise for a
recognised-but-unparsed column, and never invent a column name (`.clinerules`
§12).  This keeps import usable for isolation-bearing models *today* while the
fidelity gaps remain tracked here.

**Follow-up (pending external access).**  The Phase-A NLTHA currently drives
the model with a JMA-Kobe stand-in; the measured LRB-CLB targets are the
**100 % Iwanuma** (2011 Tohoku, K-NET station MYG015) record — peak isolator
displacement **347 mm** and base shear **1187 kN = 0.224 W** (Ryan et al.
2012, WCEE paper 2054).  Waiting on K-NET user-registration confirmation
(`kyoshin.bosai.go.jp`) to download the `.NS`/`.EW`/`.UD` waveforms.  Once
available: add a K-NET ASCII reader to `io/ground_motion.py`, add bidirectional
(two-component `UniformExcitation`) support to `run_transient_analysis`, and
replace the stand-in with the real Iwanuma case pinned to the published
347 mm / 0.224 W targets.

#### P57 — Rhino link (connection / isolator / damper) export

Source: `src/fea_toolkit/model/link_display.py` module docstring (corrected
2026-12-02 to drop a false claim that the Rhino export shared the link-sizing
spelling); `.clinerules` §1.2 (`rhino/` — geometry export, layers, colouring).

**What.** The Rhino export (`rhino/geometry.py`) writes joints
(`create_joint_points`), frames (lines + extrusions) and shells (breps +
extrusions), and attaches springs / loads as user-string metadata
(`joint_spring_user_strings`, `joint_load_user_strings`, …), but **links are
never exported** — a link (connection / isolator / damper) disappears from the
Rhino model.  `link_display_box()` already computes the display dimensions
(`axial_half` / `depth_half` / `breadth_half`) that the PyVista viewer and the
GUI selection cue share, so Rhino should reuse that same spelling rather than
grow a second one.

**Design (when pursued).** Mirror the frame path: read the link records
(`SAPModelData.link_connectivity` / a `MeshModel`'s `links`), resolve the
endpoint nodes and the assigned `LinkProperty`, size each link with
`link_display_box` (a length link's box caps at `LINK_LENGTH_FRACTION` of its
span; a zero-length link uses the node-size floor; a fully-rigid link draws as
a thin tie), and emit an oriented box/tube on a link layer (naming/colouring in
`rhino/layers.py` / `rhino/colors.py`) with per-link user strings (property
name, per-DOF `ke`/`ce`/`fixed`), matching the spring/load user-string
precedent.

**Where.** `rhino/geometry.py` (a `create_link_*` function), `rhino/layers.py`
+ `rhino/colors.py`, and `tests/test_rhino_links.py` (mirroring
`tests/test_rhino_springs_loads.py`).

**Status.** 🚧 Planned — no demand yet.  Tracked so the viewport / GUI / Rhino
parity gap for links is not mistaken for an oversight.

#### P56 — Soil / foundation support springs (import, analysis, visualisation)

Source: Dolphin_2 mooring-dolphin `.$2k` review (2026-12-02); `docs/soil_springs.md`.

**Done.**  SAP2000 **joint springs** (`JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED` /
`2 - COUPLED`) are now parsed (`s2k_parser._get_joint_springs` →
`SAPModelData.joint_springs`), folded into the existing `NodalSpring` →
`MeshModel.point_springs` path (`preprocessor._resolve_springs`), emitted as
`zeroLength` ground springs, and drawn as support glyphs (`SpringGeom` +
`render_springs`, `spring_style` = `coil` / `box`, `show_springs` toggle).
Fully-rigid links (all six DOFs `Fixed`) now draw as a thin "rigid tie"
(`link_is_rigid` / `RIGID_TIE_FRACTION`) rather than a stiffness box.  See
`docs/soil_springs.md` for the Links-vs-Springs distinction and the
`CoordSys=Local` semantics.

**Phase 2 (representation parity) ✅ done.**  Links and springs are now
first-class in selection: `Selection` gained `link_ids` / `type=Link` /
`type=Spring` and the unified `Type:Label` reference spelling (`link=`,
`id=Link:L1`, `node=Node:3`, `Spring:<node_id>` exclusions); `resolve_connected`
returns `(frames, areas, nodes, links)` and the GUI's selection triple became a
4-tuple through marquee, tree↔viewport sync, hide/isolate + select-all-visible
(`Link:<id>` / `Spring:<node_id>` in `_drawable_element_ids`), and highlight
(links as a centreline tube, springs as a node-sized marker).  The Inspector
reports a link's assigned property (name, type, per-DOF `ke`/`ce`/`fixed`).
See `docs/soil_springs.md` §5 and `tests/test_selection_links_springs.py`.

**Decision — elements and joints remain distinct kinds.**  `element_ids`,
`node_ids` and `link_ids` are kept as separate `Selection` fields (not merged
into one id list) — the split is load-bearing for the type-specific criteria
(`section=` / `material=` / `constraint=`).  Merging them was considered and
rejected; do not re-litigate without a concrete bug.

**Future follow-ups (open):**

* **Colour-by for links** — deferred from Phase 2.  `_COLOURABLE_GROUPS` /
  `colour_by_field` still return only `(frame_colors, shell_colors)`; colouring
  links by their assigned property needs a `render_links(element_colors=…)`
  path mirroring `render_frames`/`render_shells`.


* **Coupled 6×6 → `zeroLengthND`** — the toolkit diagonalises coupled joint
  springs with a `NotImplementedWarning` (relative threshold ε = 1e-3, dropped
  terms named).  OpenSees has no arbitrary 6×6 spring element; preserving the
  3×3 *translational* block via `zeroLengthND` + a 3D `NDMaterial` is the
  natural next step (still excludes lateral-rocking translation↔rotation
  coupling).
* **Rotated `CoordSys` → `-orient`** — springs authored in a named coordinate
  system (or `Local` on a joint with advanced local axes) are warned and
  treated as global.  The correct fix is to keep the diagonal stiffness in the
  spring's own axes and orient the `zeroLength` element with `-orient`, rather
  than rotating into global (which manufactures off-diagonal coupling).

#### P58 — Rigid-link softening, and the shell-vs-rigid-body overlap

Source: Dolphin_2 mooring-dolphin `Dolphin_r2.s2k` review (2026-12-03);
`docs/area_meshing_strategy.md` §4.

**Observation (not a blocker).**  The pile cap (AREA 6) transfers its loads
through the constraint graph — `BODY2` (rigid body) → five `Rigid` links down
the 2.5 m cap thickness → `BODY1` (rigid body) → piles → soil springs — so the
single-quad shell is **inert** (its corner nodes are rigid-body slaves) and
`mesh_method` correctly no-ops.  Two things surfaced worth tracking:

1. **A `Rigid` link property (all six DOFs `Fixed`) is a kinematic tie, emitted
   as a stiff `elasticBeamColumn` with a scaled rigid section** (the same
   stiff-beam representation the frame-end offsets and RC-joint ties use), not
   as a true `rigidLink('beam')` MPC.  Only a *coincident* rigid link (no I→J
   axis) — or a link-only model with no effective stiffness to scale off —
   falls back to a `twoNodeLink` of `Elastic` penalty springs
   (`_link_fixed_stiffness` ≈ 1e6 × the model's stiffest link stiffness).  The
   cap-to-pile connection is therefore only *approximately* rigid — a fidelity
   mismatch with the source model's intent, and the one place a "conflict of
   constraints" (two rigid bodies joined by rigid links) is avoided by softening
   rather than by the constraint handler.  Consider emitting a fully-`Fixed`
   linear link as a true `rigidLink('beam')` when it is not already redundant
   with a `BODY` constraint.

2. **Rigid body + shell overlap.**  `BODY2` ties the shell's corner nodes, so
   the shell cannot bend and contributes no stiffness — the cap is rigid by
   construction.  This is the modeller's own redundancy, not a toolkit bug, but
   it is *why meshing the cap is pointless*: a "1 quad" result must not be read
   as a missing mesh.

**Separate (still open).**  A shell with interior joints and *no* such tie would
still need snapping-to-joints before meshing — that remains unimplemented and is
the general form of this item.  The review's `floating_load_nodes` check
false-positived on the Dolphin interior joints until it learned about
constraint / link / spring membership (fixed 2026-12-03).

#### P50 — Recover member-force / fiber demands for the dispBeamColumn distributed-load fallback
Source: review of `opensees/_loads.py` / `opensees/_runner_pushover.py`
(2026-11-20).

**What.** `dispBeamColumn` (the default fiber pushover element) silently drops
partial-span `-beamUniform` loads, so both load paths fall back to the
statically-equivalent nodal pair (`beam_load_to_nodal_loads`).  That recovers
the correct resultant (support reactions) but **not** the member's interior
force diagram: the span is left unloaded, so mid-span moment and fiber demands
are approximate.  The nodal pair is the equivalent load of a *fixed-end* beam,
so it is only exact when the member ends are actually fixed.

**Decision (2026-11-28).**
1. **Demand correctness — element subdivision (Option 1).**  Subdivide a member
   that carries a partial-span / non-uniform distributed load (Preprocessor,
   frozen topology) so each child carries a full-span uniform `-beamUniform`,
   which `dispBeamColumn` accepts — the material then sees the correct loading.
2. **Reporting correctness — the general reconstruction in P19 Option A** (not a
   one-off).  `member_force_at_t(end_forces, span_loads, t)` in `model/`, fed by
   the span loads stored in the NPZ, re-expands the nodal end-forces + span
   loads back into the interior distribution — the inverse of the in-element →
   nodal conversion.  Exact for the force resultants of elastic **and**
   post-yield members alike — statics sets the resultants, so they do not
   depend on the material response (the section *deformation*/curvature is the
   one post-yield quantity P19 Option B adds).  The reconstruction is
   **first-order** (statics on the undeformed member); the missing second-order
   ``N·v`` term is a separate concern documented in **P52**.  Consumers:
   `sum_storey_forces(mode="cut")`, the per-member force diagram, the object
   report, and this fallback.
3. **Rejected** — `forceBeamColumn` as the default (conditioning risk, §3.13;
   keep it opt-in via `fiber_element_type`); post-processing reconstruction
   alone (does not fix nonlinear fiber demands); scope-and-warn alone (already
   the interim state).

**Landed (2026-11-28) — reporting half (P19 Option A) + Option 1.**  Span-load
storage (schema v6), ``member_force_at_t`` / ``sample_member_forces``, the
per-member diagram / object-report wiring, the `sum_storey_forces(mode="cut")`
consumer, and Option 1's ``subdivide_members_for_span_loads`` (gated by
``subdivide_for_span_loads``) are in.

**Follow-up (2026-11-28) — ✅ landed.**  `span_load_subdivision_needed` derives
the need from the element-type signals, and the Preprocessor defaults
`subdivide_for_span_loads` to it (with an explicit override).  An
end-to-end regression covers the derivation, and the edge-load recording is
covered by a live round-trip.

**Follow-up (2026-12-16) — ✅ landed — nodal-fallback reconstruction (schema v9).**
A nodalised distributed load now records the element-local **consistent load
vector** at the I-end (the six ``span_load_fe_*`` columns) alongside the span
load; `member_force_at_t` subtracts its transport before re-adding the span-load
resultants, so the interior force diagram of a nodal-fallback member is
reconstructed exactly.  Validated end-to-end: a simply-supported beam under a
uniform load reconstructs ``wL²/8`` at mid-span under `Corotational`.  A
no-section frame (never built) remains unrecorded — see
`docs/member_force_reconstruction.md` → *Recording boundary*.  Point forces under
`Corotational` and point moments are now recorded too (P68).

#### P68 — Point-load nodal-fallback reconstruction + a concentrated-moment step model

Source: `docs/member_force_reconstruction.md` → *Recording boundary* and *§6 Open*
(the point-load gap), P14 (point-load application) and the P50 nodal-fallback work.

**Status: ⚠️ Partial — Parts 1 & 2 landed; PyNite parity (item 8) open as a follow-up.**

**What.**  A point **force** under ``Corotational`` (and a point **moment**, which
has no ``eleLoad -beamPoint`` form) is collapsed to consistent nodal loads in
`_apply_point_loads` and was *unrecorded*, so its interior shear step / moment
kink was not reconstructed.  The span-load work (P50, schema v9) solved the
identical problem for distributed loads by recording the element-local
**consistent load vector** at the I-end (``fe_*``) and subtracting its transport
in `member_force_at_t`.  This item extends that machinery to point loads (Part 1)
and adds a **step model** so a concentrated moment's ``M``-jump is reconstructable
too (Part 2).

The I-end local consistent load vector is already computed in `_apply_point_loads`:

* force  (`_beam_point_force_consistent`):  ``fe_i = (lx(1−r), ly·n1, lz·n1, 0, −lz·n2, ly·n2)``
* moment (`_beam_point_moment_consistent`): ``fe_i = (0, m_bz·dn1, −m_by·dn1, m_t(1−r), m_by·dn2, m_bz·dn2)``

**Part 1 (point-force ``fe`` correction) — ✅ landed.**

1. `_record_point_load` gained an optional ``fe`` (6-tuple), recorded as
   ``fe_fx…fe_mz`` when non-zero (mirroring `_record_span_load`).
2. `_apply_point_loads`'s ``Corotational`` branch records the point force with
   ``fe=fe_i`` — the already-scaled local I-end consistent pair.
3. `member_force_at_t`'s ``point_loads`` loop subtracts ``transport(fe)`` (the
   same six-line subtraction used for span loads) before re-adding the step/kink.
4. Schema v10: six ``point_load_fe_*`` columns in ``STATIC_POINT_LOAD_ARRAYS``,
   written by `_collect_case_point_loads`, read by `ResultsRepository.point_loads()`
   (zero omitted on read).

**Part 2 (moment step model) — ✅ landed.**

5. `member_force_at_t`'s point-load loop gained optional ``mx``/``my``/``mz``:
   for ``t > a`` it adds ``T += mx; My += my; Mz += mz`` (a pure moment step, no
   shear change) — verified sign-positive against a closed-form mid-span moment.
6. `_apply_point_loads`'s ``Moment`` branch records the moment with its ``fe`` and
   the local components ``(m_t, m_by, m_bz)`` (a unified record, ``load_type``-driven).
7. Schema v10 (same bump): added ``point_load_mx/my/mz`` columns, written by
   `_collect_case_point_loads`, read by `ResultsRepository.point_loads()` (zero
   omitted on read).
8. **PyNite parity — open follow-up.**  `pynite/runner.py::_span_point_records`
   records forces only and skips moments entirely (``load_type != "force"``), and
   the PyNite builder does not yet apply point moments, so there is nothing to
   record until it does.

**Validation.**  Pure-function (a nodalised point force with ``fe`` reproduces the
exact step/kink; a moment record reproduces the ``M``-jump with no shear change);
NPZ round-trip of the new columns; live OpenSees checks (`Corotational` off-centre
force → closed-form interior ``PL/4``; mid-span moment → ``Mz`` jumps by ``M`` at
the load, reaction shear constant); existing `test_loads_point.py` /
`test_member_force_at_t.py` regressions.

**Edge cases.**  Unsectioned frames stay force-only (out of scope); degenerate
zero-length elements keep the existing ``else`` branches; the correction is
first-order (the P-δ ``displaced_shape`` lever-arm loop already iterates point
loads, and the second-order interaction stays deferred, as for span loads).


#### P51 — 40-record LMSR-N acquisition + collapse re-run (IK-2005 / MK-2003)

Source: `docs/nga_west2_download_guidance.md`;
`docs/ik2005_generic_frame_benchmark.md` §"Acquisition status".

**What.**  **S1 (this item) — ✅ complete (2026-11-26).**  All 40 LMSR-N records
are fetched (19 CESMD + 14 USGS NSMP + 7 PEER NGA-West2), the two wrong-component
records (`NR94far`, `NR94stn`) were corrected, and the 40-record × 12-frame
IK-2005 / MK-2003 collapse re-run is complete (see
`docs/ik2005_generic_frame_benchmark.md` → "Study summary and conclusions", and
`docs/history/_done_log.md`).  **S2 (staged, open)** replaces all 40 with
NGA-West2 originals for full provenance.

**Landed (2026-11-26).**  The 7 PEER-only records were fetched (search by
event+station, not the hand-guessed RSNs) and the offline core is in place and
tested: `read_peer_record` hardened (scientific-notation / leading-dot `DT`,
`NPTS` truncation warning), `io.ground_motion.select_component_by_pga`, the
`scripts/fetch_peer_records.py` manifest + vertical filter + RSN grouping +
PGA-based component selection, and the `[nga-download]` extra.  The 40-record ×
12-frame re-run is archived under `output/ik2005_40record/`.

**Where.** `scripts/fetch_peer_records.py`;
`src/fea_toolkit/io/ground_motion.py`; `tests/test_fetch_peer_records.py`,
`tests/test_ground_motion.py`.

**S2 follow-up (staged, open).**  A full-40 provenance upgrade needs (a) a
validated 40-record RSN/station mapping (the hand-guessed RSNs are unreliable),
(b) a decision on how the 14 USGS multi-component records are stored —
`_load_record` appends the channel suffix, so a single `<record_id>.AT2` is
ignored for those (store `<record_id>_<channel>.AT2` or drop them from
`USGS_CHANNELS`).

#### P52 — Story stability coefficient (θ) — P-Δ second-order screening

Source: `docs/member_force_reconstruction.md` → *Second-order effects*;
`docs/checklist/ETABS_checklist_gb.md` §5.4 (the θ check).

**What.**  The member-force reconstruction (`member_force_at_t`, P19 Option A)
is **first-order** — statics on the undeformed member omits the second-order
`N·v` moment.  A second-order result is a property of the *analysis* (P-Δ is a
feedback loop), not a post-hoc derivation, so a derived second-order quantity
is a **screening flag**, not a truth.  The story stability coefficient
`θ = P·Δ/(V·h)` (P = cumulative gravity above the storey, Δ = storey drift,
V = storey shear, h = storey height) is that flag for the *system*:
`θ ≤ 0.10` negligible, `0.10 < θ ≤ 0.25` amplify, `0.25 < θ ≤ 0.33` rigorous
second-order required (the `0.25` threshold is **project policy**, not a
FEMA 356 requirement), `θ > 0.33` potentially unstable (FEMA 356's linear-
procedure `θ_max`); FEMA 356 §3.2.5.1.1 requires the P-Δ amplification across the
`0.1–0.33` range.

**Landed (2026-11-28).**  `storey_stability_coefficient` (the pure θ),
`stability_verdict` (the threshold classification),
`storey_stability_coefficients` (the per-storey assembler over drift ratios +
shears + heights + cumulative gravity) and the `StoreyStability` dataclass, in
`model/storey_response.py` (pandas-free, beside `sum_storey_forces`), with the
threshold constants `STABILITY_COEFF_NEGLIGIBLE` / `_AMPLIFY` / `_UNSTABLE`.

**Landed (2026-11-28) — L3 (member P-δ / buckling).**  The member-scale
counterpart in `capacity/stability.py`: `euler_buckling_load` (``P_e =
π²EI/(kL)²``), `slenderness_ratio` (``kL/r``), `moment_amplification_factor`
(``B1 = Cm/(1 − P/P_e)``) and the `member_stability` check, which resolves each
member to its **root parent** (subdivided children collapse to the parent's
unsupported length) and returns `P_e`, slenderness, ``N/P_e`` and the P-δ
amplification — consuming the L1 reconstruction's ``N`` plus ``E``/``I``/``A``.
`tests/test_buckling.py::TestMemberStability` covers the pure mechanics and the
parent scoping.  Still open: the **chain/effective-length identification** (a
string of members between lateral restraints, 2–3 members) — deferred until a
"what is a lateral restraint" rule is benchmark-validated.

**Deferred — B/C.** ✅ **Landed 2026-12-06 (M1b).**  The `N·v` second-order
correction is in: `member_force_at_t` / `sample_member_forces` accept an optional
`displaced_shape` bow callable and add `N·v` to `My`/`Mz` and `N·dv/dx` to
`Vy`/`Vz`; `bow_shape_from_displacements` builds the bow from per-node
displacements; `analysis/static.py` flags `second_order` in the result metadata;
and `sum_storey_forces(mode="cut")` threads a per-member `displaced_shape`
through its reconstruction.  `tests/test_second_order_reconstruction.py` covers
the pure mechanics, a `B1` amplification check whose amplification is embedded
in its bow input (≈ `1/(1−P/P_e)`), and the AC1 AISC
Benchmark Case 2 (fixed-base W14×48, published base moments within 5 %).
AC3 — a solved reconstruction matching the cantilever numerical reference
`tan(u)/u` — remains open (see `docs/history/_done_log.md`).
**Remaining:** the end-to-end consumer wiring — the report / storey-profile
caller still has to build the bow from the archive's node displacements and pass
it to `sum_storey_forces` / the per-member force diagram — and Option B
(section-force response, force-based elements only) for single-element members
stays deferred.  The plan was written in `docs/dam_steel_frames.md` →
*The missing N·v term*.

**Follow-up — expose the in-basic-system P-δ elements.** ✅ **Landed 2026-12-06**
(M1a — `docs/milestones.md` AC2).  All four names — `dispBeamColumnNL`,
`forceBeamColumnCBDI`, `mixedBeamColumn -geomNonlinear` and
`ElasticTimoshenkoBeam -geomNonlinear` — are now selectable via `element_type` /
`fiber_element_type` and covered by a build-and-run test
(`tests/test_second_order_elements.py`): (1) the non-elastic dispatch emits their
`(transfTag, beamIntTag)` signature with Legendre integration and ≥5 points,
appending `-geomNonlinear` for `mixedBeamColumn`; (2) `ElasticTimoshenkoBeam` is
emitted in its explicit 3D form with shear areas from `Section.shear_areas()` —
the parsed SAP2000 `AS2`/`AS3` columns win, else a closed form (solid rectangle
`5/6·A`, solid circle `9/10·A`, I-section web/flange), else a warn + section-tag
fallback; (3) the names are in the `typings/openseespy` stubs and
`workflow/config_keys.py`.  Two lessons recorded (`.clinerules` §12):
`ElasticTimoshenkoBeam`'s local axes are rotated 90° vs the standard beam-column
elements (its local-y bending reads the *second* inertia slot), so the explicit
form swaps `I33`/`I22`; and `dispBeamColumnNL` drops partial-span `eleLoad` like
`dispBeamColumn`, so the subdivision gate covers it.  A bespoke
stability-function (PEFE) element in OpenSees C++ is **not warranted**.

**Where.** `src/fea_toolkit/model/storey_response.py`,
`src/fea_toolkit/capacity/stability.py`;
`tests/test_storey_response.py::TestStoreyStability`,
`tests/test_buckling.py::TestMemberStability`.
`tests/test_storey_response.py::TestStoreyStability`.

#### P55 — Pushover adaptive fallback chain (algorithm switching + step-halving)

Source: this finding (2026-12-01); `docs/llm_guide.md` §5.9; `.clinerules` §3.13
(force-based elements); `docs/xara_gravity_and_solver.md` §9.2.

**Status: 🚧 Not scheduled — possible future development.**  The pushover
runner's fallback algorithm chain fires via `setAlgorithm()` (the `ops.algorithm`
command): after the primary Newton fails, the loop selects `NewtonLineSearch`
before the next `analyze(1)`, then `ModifiedNewton -initial`, then
`KrylovNewton`.  Two observations (both from the Duong flexure-shear benchmark,
2026-12-01) still bound what an adaptive pushover can do:

1. **Quasi-Newton / line-search algorithms diverge force-based elements.**
   `KrylovNewton` / `NewtonLineSearch` break `forceBeamColumn` (and
   `nonlinearBeamColumn` / `beamWithHinges`) internal state determination
   (`ForceBeamColumn3d::update - failed to get compatible element forces`).
   The *static* runner's chain is already restricted to **Newton-only** for
   force-based elements (`_uses_force_based_elements()` in `_runner_static.py`).
2. **Adaptive step-halving (re-creating the `DisplacementControl` integrator
   mid-push) was observed to unload the structure** — the load factor dropped
   345 → 18 → −279.  That is a benchmark observation, not an OpenSees API
   contract; it does not by itself establish that the displacement target was
   reset.  Switching the algorithm does *not* require re-creating the analysis
   (`setAlgorithm()` installs a new algorithm for the next `analyze(1)`), but
   step-halving requires re-creating the integrator, which is the part that
   unloaded.  The *static* runner's `LoadControl` load factor lives on the
   domain instead, so its substep-halving resumes monotonically.

**What a rework would need.**  A `while control_disp < max_disp` push loop that
re-creates the integrator each iteration with explicit monotonic displacement
tracking (no unloading) — so a failed step halves the increment without the
unloading observed above.  This is what the local Tcl scripts
(`run_admin_po.py`, `dU *= 0.1`) half-attempt.

**Validation gate.**  `tests/test_duong_benchmark.py` (the model whose
force-based elements diverge under the quasi-Newton chain) + the full pushover
suite.

**Where.** `src/fea_toolkit/opensees/_runner_pushover.py` (push loop ~line 734);
`_runner_static.py` (`_uses_force_based_elements`).

#### Closed items (README reconciliation, 2026-08-25)
- **Deeper opstool result-post-processing integration** — closed as **no
  current demand** (`docs/report_generation.md`); NPZ ↔ opstool ODB
  converter deferred until demand exists.

## DONE — archived

> Completed-work entries (the "DONE" register) have moved to
> [`history/_done_log.md`](history/_done_log.md) to keep this live plan short.
