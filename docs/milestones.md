---
title: "Development Milestones — phase sequence, owners & acceptance criteria"
description: "The strategic development sequence for closing the gap between the project's material-agnostic philosophy and its current steel-first implementation, with owners and testable acceptance criteria, plus the non-blocking path to multi-language (seismic-region) availability."
status: "draft"
tags: [planning, milestones, roadmap, sequencing, strategy, materials, masonry, timber, rc, steel, benchmark, collapse, i18n, internationalization, localization, accessibility, seismic-regions]
category: [planning]
related: [_pending_work.md, benchmark_roadmap.md, benchmark_register.md, philosophy.md, dam_steel_frames.md, modeling_guidance.md, llm_guide.md, report_generation.md]
---

# Development Milestones — phase sequence, owners & acceptance criteria

> 🚧 Draft — a living sequence.  Item-level status lives in
> [`_pending_work.md`](_pending_work.md); benchmark candidates and build order in
> [`benchmark_roadmap.md`](benchmark_roadmap.md); the coverage matrix and
> implemented catalogue in [`benchmark_register.md`](benchmark_register.md).
> This document owns exactly one fact: **the phased sequence, its owners and its
> acceptance criteria** (one owner per fact — `.clinerules` §7.4).  It does not
> restate the P-item detail or the benchmark DOI inventory.

## 0. Purpose

The project's philosophy (`philosophy.md`) is **material-agnostic** — one
two-tier workflow (Tier 1 linear first-order; Tier 2 gated nonlinear) carried
across steel, reinforced concrete, masonry/infill and timber — resting on
**research and benchmarks, not assertion**.  The implementation is not yet
there: steel is done end-to-end (analysis), RC is partial, and masonry and
timber are principle-covered only.  The milestones below are the sequence that
closes that gap, ordered so that each step *validates the philosophy claim it
needs before the next step leans on it*.

## 1. Ownership model

The repository has one accountable maintainer; **"Owner" below names the primary
responsible area** (and its subpackage) for review and sign-off, so the work can
be split if other hands appear without ambiguity.

| Owner | Areas |
|---|---|
| **Core engine** | `opensees/`, `model/`, `analysis/` (Preprocessor, AnalysisBuilder, runners, storey/stability) |
| **Capacity** | `capacity/` (one module per code, `CapacityResult` with `governing_clause` + `clause_key`) |
| **Benchmarks** | `benchmarks/`, `tests/*_benchmark.py`, ground-motion provenance |
| **I/O & report** | `io/`, `report.py`, NPZ/HDF5 schema |
| **GUI** | `gui/` (PySide6 via `qtpy`) |
| **Docs** | `docs/`, `examples/` |

## 2. The sequence at a glance

| # | Milestone | Closes (aims) | Primary P-items / benchmark clusters |
|---|---|---|---|
| **M1** | Steel design close-out (DAM + P-δ in the analysis) | flagship material's *design* story; the second-order core | `dam_steel_frames.md`, P52 deferred |
| **M2** | RC frame fidelity — beam-column joints + native time-history | empty joint row; RC NLTHA/IDA; drops the Tcl/Xara dependency | P13, P7, roadmap §4 (Cluster 2) |
| **M3** | RC shear-wall workstream | wall row modal/RS/NLTHA/IDA | roadmap §5 + §1 (Cluster 3) |
| **M4** | Masonry/infill + timber | the material-coverage aim (P53) | P53, roadmap §6 (Cluster 4) |
| **M5** | Collapse-capacity calibration | the benchmark *foundation* | P42b |
| **M6** | RC design round-out + SD-section fidelity | complete the RC design path | N-M-M capacity (✅), P53 item 3, P6b, P39 |
| **M7** | Reporting capstone + internationalization foundation | the three-jobs capstone; keeps the language path open | `report_generation.md`, §5 below |

M5 runs largely in parallel with M2–M4 (it is research, not new physics).

## 3. Milestones in detail

### M1 — Steel design close-out (DAM + second-order P-δ in the analysis)

**Why.** Steel is the one material that is analysis-complete, but `dam_steel_frames.md`
is still a draft: notional loads, reduced stiffness and `K = 1` interaction
design are unimplemented, and member-level P-δ is currently *screened* (`B1`)
but never *carried* in the solve.  Closing this makes the flagship material's
"analysis **and** design" story honest, and lands the second-order machinery
(`capacity/stability.py`, the in-basic-system P-δ elements) that M2/M4 will
reuse for moment magnification.

**Status.** ⚠️ Substantially landed (M1a–M1j, 2026-12-06 → 12-07): the DAM code
module (`capacity/aisc360.py`), reduced-stiffness application, notional-load
generation, `K = 1` member design, the four in-basic-system P-δ elements, the
second-order `N·v` reconstruction, and the §F2 LTB / `member_design_check`
wiring are all in.  The one tracked residual is **AC3** (below) — a solved
reconstruction matching the cantilever numerical reference `tan(u)/u`.

**Scope.**
- Finish the DAM design note: notional loads `0.002 α Y_i`, reduced stiffness
  `0.8 τ_b EI` / `0.8 EA`, `K = 1.0` interaction (§C of AISC 360-16; the
  equivalent HK CoP 2011 / GB 50017 direct-analysis inputs are recorded in
  `dam_steel_frames.md`).
- Expose the in-basic-system P-δ elements (P52 follow-up): `dispBeamColumnNL`,
  `forceBeamColumnCBDI`, `mixedBeamColumn -geomNonlinear`,
  `ElasticTimoshenkoBeam -geomNonlinear` — a config-surface change, not a new element.
- Thread the second-order `N·v` term into `member_force_at_t` (P52 Option C) so
  a P-Δ analysis reports its *true* interior moment.
- Chain / effective-length identification (P52) only if a "what is a lateral
  restraint" rule gets benchmark-validated.

**Owner.** Core engine (`opensees/`, `capacity/stability.py`, `model/storey_response.py`).

**Acceptance criteria.**
1. A published second-order case (a known `α_cr` / `B2` amplification problem)
   is reproduced within ±5 % by the `PDelta` path. — ✅ landed 2026-12-06
   (AISC Benchmark Case 2, fixed-base W14×48, published base moments within 5 %)
2. Each of the four P-δ element names is selectable via `element_type` /
   `fiber_element_type` and covered by a build-and-run test (not build-only). —
   ✅ landed 2026-12-06 (`tests/test_second_order_elements.py`)
3. A cantilever test asserts `member_force_at_t` returns the amplified interior
   moment `≈ 1/(1 − P/P_e)` under `PDelta`. — 🚧 open (no test yet compares the
   solved reconstruction against the cantilever numerical reference `tan(u)/u`;
   the existing tests are an inequality check `M_bowed > M_straight` and a `B1`
   check whose amplification is embedded in its bow input)
4. First-order defaults are unchanged: the θ / `B1` screening verdicts and the
   existing first-order reconstruction are bit-identical to today. — ✅ verified
   by the existing suite (the new elements only activate when selected)

### M2 — RC frame fidelity: beam-column joints + native time-history

**Why.** The beam-column-joint row of the coverage matrix is entirely empty, and
RC has a pushover anchor but **no dynamic or collapse validation**.  Native NLD
(P7) also removes the Tcl/Xara/OpenSeesRT dependency, which sits awkwardly with
the portability and LLM-assistance aims.

**Status.** ⚠️ AC1 (joint) + AC2 (native NLD) landed; **AC3** (DesignSafe bare
frame + strut) and **AC4** (RC NLTHA/IDA matrix cells) remain — the active next
benchmark tranche.

**Scope.**
- P13 (joint Level 3): rigid panel zones (the half-specified SAC track) plus the
  Lowes–Altoontash `beamColumnJoint` RC joint element.
- P7: a Python-native transient runner (Newmark `β=1/4 γ=1/2` or HHT `α=−0.1`,
  Rayleigh damping from the modal result, `Path` + `UniformExcitation`,
  `loadConst('-time', 0.0)` gravity hand-off, node/element recorders) beside the
  Tcl path with the same result keys.
- Roadmap Cluster 2: DesignSafe infilled-RC frames **bare first** (modal +
  pushover + NLTHA — no new physics), then the diagonal-strut infill; the
  E-Defense 10-storey frame+wall dual system as the follow-on.

**Owner.** Core engine (`opensees/`) + Benchmarks.

**Recommended execution order.**  Engine work first, then the one new element,
then the Cluster 2 anchors bare-to-strut — each step unblocks the next:

1. **P7 (native NLD)** — pure engine work (no new physics); removes the
   Tcl/Xara dependency and unblocks every RC NLTHA/IDA benchmark.  Closes AC2
   on its own (the SDOF closed form, SAC El Centro / LA21, and base-shear
   equilibrium anchors).
2. **P13 (joint Level 3)** — the one new element; closes AC1 by validating the
   Lowes–Altoontash subassemblage in isolation before it touches a frame.
3. **DesignSafe bare frame** — the first real RC NLTHA anchor (AC3 first half),
   built on 1 + 2.
4. **Diagonal-strut infill** — the new physics (AC3 second half), gated on a
   working RC frame path so any residual is attributable to the strut alone.
5. **E-Defense 10-storey** (frame, then wall direction) + SP3/Haselton–Deierlein
   / SPEAR — the cross-code follow-ons that tick the matrix cells (AC4).

**Acceptance criteria.**
1. A Lowes & Altoontash (2003) joint subassemblage benchmark reproduces the
   published hysteretic response within the T3 band (±10–15 %). — ✅ (single
   specimen, 2D): peak within ~8 % of the published 80.3 kN *and* pinching ratio
   0.47 vs the digitised 0.48 (0.4 % off) are both inside the band, so the band
   is closed.  Initial stiffness is scoped out — a member-modelling choice
   (gross `E_c I_g` vs the published cracked EI, ~3× = the ACI 0.35 beam factor),
   not a joint discrepancy.  The bidirectional `Joint3D` and multi-specimen
   validation has **also landed**: the Kim–LaFave–Song strength benchmark
   (formula-first, 2026-12-10), the Melo/Pohoryles C-noSLT experimental anchor
   (2026-12-11 — element-mechanics rows run on the locally-fixed wheel with the
   base-shear convention validated, pending the upstream `OPS_Joint3D` fix,
   OpenSees/OpenSees PR #1882), the joint + slab specimens (C1, C-EC8,
   2026-12-12), and the cyclic-3D native-joint validation with per-frame element
   overrides (2026-12-16).  The 3D `BeamColumnJoint3d` path has landed
   (2026-12-09 — the planar-3D smoke test reproduces the 2D peak exactly, and
   `_create_rc_joints` dispatches to it), though it sits outside AC1's
   acceptance, which is the single 2D specimen.  The digitised 341-joint scatter
   remains the one deferred cross-check (its Appendix A omits the model inputs).
2. The native NLD runner is validated against independent anchors — the SDOF
   resonance closed form `a/(ωₙ²·2ζ)`, the published SAC El Centro / LA21
   response, and the base-shear equilibrium identity `Σ m·(a_rel + ag)` — and
   the `converged_steps = 0` + `metadata["error"]` failure path is covered. —
   ✅ landed 2026-12-08 (the Tcl/Xara export is *not* a correctness gate: it
   never applied seismic mass, and matching it would only compare two OpenSees
   front-ends, not independent physics).
3. The DesignSafe bare-frame modal+pushover+NLTHA anchors land (T4 cross-code);
   the diagonal strut is validated against Bhat, Singh & Agarwal (2024).
4. `beam-column joint` and `RC moment frame → NLTHA/IDA` matrix cells are ticked
   in `benchmark_register.md` §2.

### M3 — RC shear-wall workstream

**Why.** Fills the wall row's modal/RS/NLTHA/IDA cells.  MVLEM/fiber wall
machinery already landed, so this is *data + generator* work with no new physics.

**Scope.** Roadmap §5 + §1: the UCSD 7-storey wall slice (Panagiotou et al.),
the Marafi/FEMA P-695 archetypes, SAFE/CASH squat walls (aspect < 2), and the
Hidalgo 50-building table as the building-level anchor.

**Owner.** Benchmarks (+ Core engine for the MVLEM shear-spring path).

**Acceptance criteria.**
1. The UCSD 7-storey modal + NLTHA anchors reproduce published response within
   the T4 band (±5–10 % / NLTHA scatter).
2. A squat-wall shear envelope (aspect < 2) is within the benchmark band.
3. The shear-wall row's modal / RS / NLTHA / IDA cells are ticked.

### M4 — Masonry/infill + timber (material coverage, P53)

**Why.** This is the single largest divergence between the philosophy (four
materials) and the code (steel + partial RC).  The diagonal-strut physics is
already being built in M2, so masonry/infill is *partially unblocked* by it.

**Scope.**
- Tier 1: equivalent diagonal-strut modelling for masonry/infill; elastic
  `E0`/`E90` + amplification for timber.
- Tier 2: nonlinear strut / macro-model (masonry) and connection/brace models
  (timber).
- `capacity/masonry.py` (TMS 402/602, EN 1996-1-1, GB 50003) and
  `capacity/timber.py` (NDS/AWC, EN 1995-1-1, GB 50005).
- DAM-equivalent design notes: `docs/masonry_design.md`, `docs/timber_design.md`.
- Roadmap Cluster 4: URM Benchmark Project BS1–BS6; the URM shake-table database.

**Owner.** Capacity + Benchmarks.

**Acceptance criteria.**
1. Each new capacity module returns a `CapacityResult` with a `governing_clause`
   (stable key + display form — see §5 rule 1).
2. The URM BS1–BS6 nonlinear-static benchmark validates within its band (T3/T4).
3. The masonry/URM and timber rows of the coverage matrix are opened (≥ one
   anchored cell each).

### M5 — Collapse-capacity calibration (P42b) — the research track

**Why.** The one recorded *genuine discrepancy with a published result*: the
IK-2005 median collapse curve was not reproducible from the OpenSees side.  This
is not a defect to close quietly — it is the highest-value *research* the
"benchmarks, not assertion" foundation can produce.

**Status.** ⚠️ AC1 closed (2026-11-26) — the IK-2005 median collapse curve is
**bounded, not reproduced** (a DRAIN-2DX vs OpenSees cross-code discrepancy, not
a fixable error here; documented in `ik2005_generic_frame_benchmark.md`).  AC2
(a calibrated collapse-capacity model with a stated uncertainty band) remains
open.

**Scope.** A named, bounded track: record → model → compare → write-up, resolving
or bounding the DRAIN-2DX vs OpenSees discrepancy, and a collapse-capacity model
with a stated uncertainty band.  Runs in parallel with M2–M4.

**Owner.** Benchmarks (research).

**Acceptance criteria.**
1. A written comparison against IK-2005 / MK-2003 with a documented conclusion
   (reproduced, or bounded with the cause named).
2. A collapse-capacity model whose calibration and uncertainty band are
   documented and covered by a benchmark test.
3. The `sac_imk_collapse_benchmark.md` / `ik2005_generic_frame_benchmark.md`
   statuses move from ⚠️ to ✅ (or explicitly "bounded, not reproduced").

### M6 — RC design round-out + SD-section fidelity

**Why.** Moves RC from "partial" to "complete design path", and closes the
real-file fidelity gaps for arbitrary/composite sections.

**Status.** 🚧 Partially started — the N-M-M capacity surface (the first
increment) landed 2026-12-08; the design round-out and SD-section items below
remain open.

**Scope.**
- **N-M-M capacity surfaces** — ✅ landed 2026-12-08 (engine polygon-general;
  rect adapter only).  The vendored `rc_section` slice/strip engine
  (`capacity/_nmm/`) plus the `hk_concrete` / `eurocode2` adapters build the
  (N, My, Mz) capacity surface and DCR from a `(perimeter, rebar)` polygon,
  but the only section-dataclass adapter today is
  `perimeter_rebar_from_rect_section` (rectangular).  Follow-on: circular /
  SD-polygon / CFT adapters, GB 50010 / ACI 318 wiring, and a PEER SPD column
  validation.
- P53 item 3: RC slenderness `λ_lim` screening, moment magnification, and
  cracked-stiffness *defaults* (ACI 318 6.6.3.1.1(a)) as a documented path.
- P39: `st_venant_j()` (thin-wall Σb·t³/3 / Bredt, and a Prandtl/BDM solve for
  solids), wired into `polygon_props()` so `J` stops being the polar upper bound.
- P6b: `SDSection.to_fiber_patches()` (polygon meshing); CFT/Encased confinement
  (`docs/cft_confinement_plan.md`); the `EncasedSection` parser path.

**Owner.** Capacity + Core engine (`model/section_tools.py`).

**Acceptance criteria.**
1. `moment_magnification` / slenderness functions return a `CapacityResult` with
   `governing_clause` and are unit-tested.
2. `st_venant_j()` matches the closed form for a rectangle and a thin-walled box,
   and `polygon_props()` uses it (a regression test asserts `J` is no longer
   `I33 + I22` for a non-circular section).
3. An SD-section and a CFT section both build fiber sections and run a pushover
   smoke test on a real-file fixture.

### M7 — Reporting capstone + internationalization foundation

**Why.** The "analysis and design" job currently ends at figures + NPZ; the
human-facing report document is the capstone, and it is also the first
user-facing surface that must be born localizable rather than retrofitted.

**Status.** 🚧 Not started — i18n rule 1 (the clause-key / display split) is
landed; the report renderer, the catalog rollout, and the pilot translation
remain open.

**Scope.**
- The self-contained HTML/PDF report renderer (`docs/report_generation.md`).
- The user-facing message catalog — the `fea_toolkit/i18n.py` shim and the
  clause key/display split (§5 rule 1) are already seeded; M7 applies them to
  the report renderer and grows the catalogs.
- GUI groundwork: new GUI strings routed through `fea_toolkit.i18n.translate()`
  from day one (the shared toolkit catalog, not a separate Qt `tr()` catalog).

**Owner.** I/O & report + GUI + Docs.

**Acceptance criteria.**
1. `generate_report` emits a self-contained HTML/PDF from a run.
2. New report/GUI/error strings are catalog-backed (no hardcoded English); an
   extraction check (e.g. `xgettext`/a lint) is in place.
3. `CapacityResult.clause_key` stores the language-independent clause
   identifier, `governing_clause` retains the English display, and
   `governing_clause_display()` renders the localized display — the display
   string is never the sole identifier (✅ already landed — rule 1) — and one
   pilot translation (one seismic-region language) demonstrates the catalog
   end-to-end.

## 4. Ordering and dependencies

- **M1 before M2/M4** — the second-order stability machinery and P-δ elements are
  reused by RC (moment magnification, M6) and masonry/timber (Tier-1
  amplification, M4).
- **M2 before M4** — masonry infill shares the diagonal-strut physics built in M2,
  and RC dynamics (M2) is the test surface masonry dynamics will reuse.
- **M3 is independent** of M2 and may run in parallel once MVLEM wall validation
  is wanted.
- **M5 is parallel** with M2–M4 (research, not new physics).
- **M6 after M1** (uses the stability machinery) and **before/with M4** (so new
  capacity modules are born with the stable-clause-key shape, §5 rule 1).

## 5. Two axes — design codes and interface language

> The toolkit is **based in English**, and English is the language of the
> *source codes* it implements.  "Language" therefore splits into two
> independent axes that must not be conflated: the **design-code axis** (which
> *codes* are implemented — a physics / coverage concern) and the
> **interface-language axis** (which *language* the user sees — a presentation
> concern).  Nothing below requires a commitment now; the only obligation on
> M1–M7 is to **not foreclose** either axis.

### 5.1 Design-code axis (the design process)

Which codes the toolkit implements.  It is organised by **family / lineage**,
not by language, and it is *already* owned elsewhere — `capacity/` (one module
per code), `spectrum.py` (per-code builders), `docs/checklist/` (per-
jurisdiction), and `benchmark_roadmap.md` (code-coverage clusters).  M4 / M6 add
the new modules.

| Tier | Family | Examples |
|---|---|---|
| A1 | English-source roots | ASCE 7 / ACI 318 / AISC 360 (+ ASCE 41, FEMA 356); EuroCode EN 1990–1998 |
| A2 | National derivatives — English-source + local coefficients | NSCP (PH), SNI (ID), NSR-10 / NTE E.030 / NCh433 / NTC (LatAm), BNBC (BD), BCP (PK), TCVN (VN), IS (IN) |
| A3 | Non-English-source majors | GB (CN), TBDY / TS (TR), AIJ (JP), Standard 2800 (IR) |

A2 is **cheap** — the physics is English-source (ASCE/ACI/UBC/EuroCode-derived),
so only local coefficients and clause numbering differ.  A3 is the genuinely new
code work.

### 5.2 Interface-language axis (the interface)

Which language the UI, reports, docs and clause *display* are rendered in.
Ordered by **population × OpenSees adoption × resource constraint**, minus
already-English:

| Priority | Language | Notes |
|---|---|---|
| B0 | English | base — already the interface language |
| B1 | Chinese | population + extensive OpenSees adoption + non-English (A3) codes |
| B2 | Spanish | largest second-language seismic population; codes already A2 |
| B3 | Bahasa Indonesia, Turkish, Farsi | lower-resource, high-seismic, non-English codes |
| B4 | Japanese | own ecosystem — world-leading earthquake engineering that uses OpenSees in research, but high-resource with its own tools |

**Why Chinese is B1.**  OpenSees was created at UC Berkeley (PEER) — see
`opensees.berkeley.edu` — and is now adopted *very widely* in China: the
Eurasian OpenSees Days ran through Beijing in 2024, with a large Chinese-language
community, textbooks and training.  Combined with population and the fact that
the GB codes are non-English (A3), Chinese is the first new interface language.

### 5.3 The seam between the axes — non-blocking rules

The two axes touch at exactly one point: a capacity result carries a **stable
clause key** (Axis A) that is rendered as a **localized display string**
(Axis B).  That single seam is rule 1; the remaining rules keep both axes open.

1. **Stable clause key vs display string.** ✅ **Landed.**  `CapacityResult`
   now carries a language-independent `clause_key` (`"GB50010:6.2.10"`, the
   `<CODE>:<clause>` convention) beside the English `governing_clause` display,
   with `governing_clause_display()` rendering the localized form from
   `fea_toolkit.i18n.CLAUSE_DISPLAYS` (English fallback, no machine
   translation).  `capacity/gb50010.py` is retrofitted; M4/M6 modules are born
   with the key.  **Do not let the display string be the only identifier.**
2. **No hardcoded English in new user-facing output.**  Route new report / GUI /
   error strings through `fea_toolkit.i18n.translate()` (the single catalog).
   Code identifiers, config keys, enum values, developer log text and
   tracebacks stay English.
3. **Keep the API contract in English.**  Function names, config keys, dataclass
   field names, NPZ schema keys, the `Selection` string grammar, and recipe verb
   names are the *API* — never localize them (doing so breaks serialization,
   recipes, and the LLM one-to-one "task → function" mapping).  Only
   *presentation* strings localize.
4. **The GUI is the natural first surface.**  It already uses `qtpy`/PySide6,
   but new GUI strings go through `fea_toolkit.i18n.translate()` like every
   other surface — the shared toolkit catalog, not a separate Qt `tr()` /
   `QTranslator` catalog (an adapter, if ever added, must read the shared
   `CATALOGS`).  The expensive part is retrofitting, not wrapping.
5. **Docs localize through mkdocs.**  The site already sets `lang: ["en"]`;
   multi-language docs go through the mkdocs i18n plugin (`mkdocs-static-i18n`)
   or per-language builds — a docs-only concern with no code implication.
6. **Symbols live in the catalog, not inline.**  `§`, `·`, `×`, `θ`, `Δ` already
   appear in labels/clauses (and ruff already tolerates them, RUF001–003); keep
   them in the catalog so a translation can re-render them.

The checklist system is the concrete instance of both axes: it is currently
*program × jurisdiction* (Axis A, English-only) and generalises to *program ×
jurisdiction × language* (Axis A × Axis B).  `docs/checklist/checklist_es.md` is
the first B2 artefact.

**What M1–M7 require of i18n.**  Nothing blocks.  Only rules 1 and 2 must be
observed in M4/M6 (new capacity modules) and M7 (report renderer).  The
localization *rollout* itself is a future track — deliberately **not** one of
M1–M7 — to be picked up once the material coverage lands and there is a
complete, code-faithful surface worth translating.

## 6. Relationship to the P-item tiers

`_pending_work.md` keeps its tier structure (Tier 3 feature gaps, Tier 4
deferred) as the item-level register.  This document is the *strategic sequence*
over it: it re-ranks a subset of those items into milestones with owners and
acceptance criteria, measured against the aims.  When a milestone lands, update
**all of** `_pending_work.md`, `benchmark_register.md` (matrix + catalogue),
`benchmark_roadmap.md` (workstream tick) and `history/_done_log.md` in one pass
(`.clinerules` §7.4), and re-run `python docs/_generate_index.py` after any
frontmatter change.

