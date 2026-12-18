---
title: "Done Work Log (archive)"
description: "Archived completed-work entries, relocated from _pending_work.md to keep the live plan short (newest first)."
status: "historical"
category: [archive]
---
# Done work — archive

> Historical record of completed fea_toolkit work items, relocated from
> [`_pending_work.md`](../_pending_work.md) on 2026-10-27.  Nothing here is
> open work; the live plan lives in `_pending_work.md`.

## DONE (2026-12-18 — orthotropic shell stiffness P69)

#### Orthotropic shell stiffness — P69 (2026-12-18)

Anisotropic `ShellSection.stiffness_modifiers` (`M11Mod ≠ M22Mod` / `F11Mod ≠
F22Mod`) are now honoured rather than flagged.  `opensees/shell_families.py`
gained `is_orthotropic_section()` (the predicate) and
`orthotropic_plate_constants(E, nu, modifiers)` (the modifier → nine
`ElasticOrthotropic` constants mapping, with the `(1-vxy·vyx)` → `(1-ν²)`
correction so the directional bending stiffness is exact); `_create_single_shell_section()`
branches to a new `_create_orthotropic_shell_section()` that emits a
three-layer `LayeredShell` of one `ElasticOrthotropic` material at the bending
thickness; `recorder.py` mirrors the branch in the Tcl export;
`diagnostics.py` B2 no longer flags orthotropy; and the typings stub documents
`ElasticOrthotropic`.  Tests: `tests/test_orthotropic_shell.py` (round-trip,
one-way mechanism, build path) and `tests/test_diagnostics.py` (B2 no longer
flags orthotropy).

**Known limitation (documented in `shell_support.md` → *Orthotropic shell
section*).**  OpenSees's stock shell sections couple membrane and bending
stiffness through one set of material moduli, so the directional modifiers
scale both — the membrane becomes orthotropic too.  A SAP2000 shell with an
isotropic membrane and directional bending (the FSP2 `M22Mod = 0.001` one-way
deck) is therefore reproduced exactly in bending but only approximately in
membrane; full SAP-style decoupling needs a custom section (Phase 2, deferred).

Also fixed a stale assertion in `tests/test_parser.py::test_create_single_shell_section`
(the `EpModifier` argument had been added to the emitted `ElasticMembranePlateSection`
call but the spy assertion still expected the old 4-arg form).

## DONE (2026-12-17 — planning-spine refresh: landed P-items relocated + the 12-15→12-17 tranche)

Relocated from `_pending_work.md` on 2026-12-17.  The near-term physics/feature
queue cleared; the fully-landed items below are archived in one pass, together
with the 12-15 → 12-17 close-out work.

#### Force reconstruction closed out — P19 / P50 / P68 (schema v9 → v10)

The member-interior force-reconstruction line is complete.  P19 Option A (the
reporting reconstruction from end-forces + span loads) landed 2026-11-28 with
its four follow-ups (edge loads, the sparse Option-B section-force block
schema v7, the 3-D flag/tube interiors, and point loads schema v8); P50's two
halves landed (element subdivision for demand correctness; the P19 Option-A
reconstruction for reporting); and P68 closed the point-load gap — the
element-local consistent-load-vector (`fe_*`) transport for a nodal-fallback
point **force** (Part 1) and the concentrated-**moment** step model (Part 2),
both under **schema v10** (2026-12-16).  The nodal-fallback span-load interiors
landed as **schema v9** (2026-12-16).  P68 keeps its PyNite-parity follow-up in
`_pending_work.md`.

#### Joint path — P13 cyclic-3D validation (2026-12-16)

The PR1 cruciform's cyclic driver was extracted to a shared helper and run
through the native 3D joint with per-frame element overrides, closing the joint
path's cyclic dimension (`test_benchmark_lowes_altoontash.py` cyclic-3D rows);
the pre-filled mesh step was enabled in the lowes recipe tests.

#### Load protocol — P67 cyclic refinement (2026-12-15)

`cyclic_push` gained curve-refinement step-halving and benchmark-matching
example curves; the GUI gained cyclic deformed-shape and force/displacement
history views; `Plain` was rejected as a constraint handler for cyclic push and
the damping ratio is passed to CSM.

#### Rigid links — P58 item 1 resolved (2026-12-16 → 12-17)

A fully-`Fixed` rigid link is now emitted as a stiff `elasticBeamColumn`
(section scaled off the link stiffness; link-derived rigidity merged into the
rigid-link section scale); coincident rigid links route through springs; and
fully-rigid links with a missing node record are skipped.  Soil-spring and
spring-anchored ground reactions are folded into static reaction sums.

#### Point loads surfaced in the GUI — P14 (2026-12-16)

Frame point loads gained their own Model Tree group; POINT/JOINT/UDL demo load
cases were added to the startup frame; point-load and frame-gravity-load cases
are recognised; and the load source defaults to the first case, mirrored with
the Model Tree.

#### Fully-landed items relocated (no stub left in `_pending_work.md`)

- **P61 / P62** — per-member integration points and per-material Steel02
  hardening (`b`/`esh`), landed 2026-12-09.
- **P63 / P64 / P65 / P66** — the four RC-joint production-path correctness
  gaps (shear-panel envelope gating; rigid-tier end zones; panel extent applied
  exactly once; joint-load retention), landed 2026-12-12.
- **P59** — S2K parametric-section property fallback + the Z/S modulus
  convention (plastic `Z`, elastic `S`), landed 2026-12-05.
- **P54** — model authoring (ModelBuilder + tabular import + editing verbs),
  landed 2026-11-30.
- **P25** — classic support symbols (fixed/pin/roller/block), landed 2026-11-28.
- **P7** — Python-native nonlinear dynamic (time-history) integration, landed
  2026-12-08.
- **P31 / P35 / P46** — the workflow front (command palette + script interop;
  named selections + document-lifecycle verbs; benchmark library panel), landed
  2026-11-14 → 11-16.

## DONE (2026-12-12 — P13: joint benchmarks GUI-reviewable — builders + analysis path)

All four joint benchmarks are now reviewable in the GUI end-to-end.  Each
exposes a production `build_model()` builder (catalogue `builder` /
`builder_params` / `builder_mesh_params` → `benchmark_recipe`), listed in the
Open example… chooser and preset as a `build_model → mesh` recipe.

- `benchmarks/melo_joint.py`, `melo_slab_joint.py`, `kim_lafave_song_joint.py` —
  the members' elastic section properties (`A`/`I33`/`I22`/`J`) are now derived
  from the rectangle via `model/section_properties.rect_props()`; they were left
  at the dataclass defaults (0.0), which made the stiffness matrix singular and
  blocked modal / pushover ("mechanism").  All four builders carry a nominal
  seismic mass (`added_masses`) at the column top so the modal → pushover path
  has a mass matrix (the value affects only the ADRS conversion, never the
  backbone).
- `model/mesh_model.py` — `BeamColumnJointSpec` gained a `joint_shear_panel`
  field; `opensees/preprocessor.py` stores the validated envelope on the frozen
  spec, and `opensees/_elements.py::_create_rc_joints` reads it back, so an
  analysis step no longer re-supplies the builder config key (this is what
  skipped the native `beamColumnJoint` and left the PR1 joint a mechanism).
- `opensees/preprocessor.py` — the `joint3d` tier resolves and re-points the ±Y
  transverse beams onto the ±Y faces (was planar-only), so the six-face
  `melo_slab_joint` / `kim_lafave_song_joint` specimens build.
- Verified `build_model → mesh → modal → pushover` completes on **all four**
  benchmarks (melo / melo-slab / KLS `joint3d`; PR1 `lowes_altoontash`), and the
  GUI presenter renders the deformed shape, summary table and ADRS.
- Tests: `test_build_model_runs_modal_analysis` + `test_full_recipe_runs_modal_and_pushover`
  in the four joint test files; `TestExampleChooser` GUI preset + run-through
  tests in `tests/test_gui_recipe.py`.

## DONE (2026-12-11 — P13: Melo C-noSLT fixed-wheel run — manifest + base-shear convention)

The Melo benchmark's element-mechanics rows ran on the locally-fixed wheel
(OpenSeesPy 3.8.0.5 + the `OPS_Joint3D` `== 12 → == 0` rebuild, activated in
`venv_opensees` by swapping `OpenSeesPy.dylib` over `openseespymac/opensees.so`).
`write_manifest()` → `docs/assets/melo_joint/melo_joint_metrics.json`.

- `benchmarks/melo_joint.py` — fixed a latent restraint bug the stock wheel's
  *xfail* had masked: `build_joint` re-`fix`ed already-constrained DOFs on the
  column base and beam tips (OpenSeesPy 3.8 raises on a second SP constraint);
  those nodes now carry their full fixity in one `fix()` each.
- Base-shear convention **validated**: the beam-tip couple recovers the applied
  lateral load exactly, and the cruciform's lateral capacity is
  `V = M_joint/(H_col − h_b) = 57.6 kN` for `M = τ_jh,exp·V_joint = 146.9 kN·m`.
- **Finding quantified:** the element's `τ·V_joint` shear-equivalent-moment lever
  (`h_b`) maps to a lateral-force lever of `H_col − h_b = 2.55 m`, vs the
  MethodsX equilibrium's `2·L_b − h_c − h_b = 3.25 m` — so `Joint3D`
  over-predicts `Fmax` by **1.275×** (57.6 vs 45.2 kN).  The provisional 25 %
  tolerance was resolved to this documented factor rather than tightened.
- `tests/test_melo_joint.py` — `test_joint3d_base_shear_matches_experiment`
  replaced by `test_joint3d_base_shear_recovers_moment_over_clear_height`
  (asserts the exact lever relation); 7/7 pass on the fixed wheel.

## DONE (2026-12-11 — P13: Melo C-noSLT experimental anchor for the Joint3D element)

The first **experimental** anchor for the bidirectional `Joint3D` element landed:
the **C-noSLT** joint-shear-failing cruciform (Pohoryles et al. 2021, *Eng.
Struct.* 234:111991; Melo et al. 2021, *MethodsX* 8:101409).  Unlike the KLS
benchmark's seed-and-read, this closes against a measured lateral strength
(`Fmax = 45.2 kN`).

- `benchmarks/melo_joint.py` — the C-noSLT cruciform (two elastic columns ±Z,
  two elastic beams ±X, empty ±Y faces) with `Joint3D`'s three springs seeded
  from the geometry-derived shear strength; `beam_reinforcement_index` (NSEL
  Report 020 §4.3.1.3 `ρ_b = A_s/(b·h)`), `kls_tau_max_pa`, and
  `experimental_joint_shear_stress_pa` (MethodsX Eqs. 8–11) are OpenSees-free.
- `tests/test_melo_joint.py` — the strength inputs are unit-tested without
  OpenSees; the two build rows (recover the seed moment; recover `Fmax ≈ 45.2
  kN`) are gated on `_joint3d_binding_works()` and *xfail* on a stock wheel.
- `docs/melo_joint_benchmark.md` + register §3 + `catalogue.py` entry.
- ✅ Strength comparison quantified: `τ_jh,exp = 3.63 MPa` (from 45.2 kN) vs the
  KLS simplified peak `τ_max = 2.97 MPa` — ratio **0.82**, the expected
  under-prediction for an out-of-range (`BI ≈ 0.089`) unconfined joint, which
  motivates the full NSEL Report 020 model (Eq. 5.21, virtual `JI = 0.0139`).
- 🚧 The element-mechanics rows (and the provisional 25 % `Fmax` tolerance) await
  the upstream `OPS_Joint3D` no-damage binding fix (now OpenSees/OpenSees PR
  #1882, the OpenSeesPy PR #178 closed as superseded); the joint + slab
  specimens (C1, C-EC8) are the follow-on.

## DONE (2026-12-10 — P13: KLS joint shear strength benchmark for the bidirectional Joint3D)

The Kim–LaFave–Song **strength benchmark** for the bidirectional `Joint3D`
element landed — its first row closes against the published regression formula;
the digitised 341-joint scatter is the remaining step (see
`kim_lafave_song_benchmark.md`).

- `benchmarks/kim_lafave_song_joint.py` — the 3D bidirectional interior-joint
  sub-assemblage (two columns, four orthogonal beams) with `Joint3D`'s three
  rotational springs seeded from the KLS peak (`τ_max · V_joint`), pushed in the
  two orthogonal directions; `write_manifest()` →
  `docs/assets/kim_lafave_song/kim_lafave_song_metrics.json`.
- `tests/test_kim_lafave_song_joint.py` — gated on `_joint3d_binding_works()`
  (the `OPS_Joint3D` no-damage binding is broken on a stock wheel; a one-line
  `== 12 → == 0` rebuild fixes it, upstream OpenSees/OpenSees PR #1882 pending): the element reaches the
  KLS peak independently in both X and Y.
- `papers/kim_lafave_song_joint.qmd` + the `altoontash2004` reference (the
  Joint3D dissertation) added to `papers/references.bib`.
- ✅ First row — the element reaches `τ_max = 3.50 MPa` (f′c = 30 MPa,
  `BI = 0.15`) in both shear planes, confirming it transmits the seeded KLS
  strength and responds bidirectionally.  The recovered peak equals `τ_max` by
  construction (the springs are seeded from KLS), so the *experimental*
  question is answered by the digitised 341-joint scatter — the remaining step.

## DONE (2026-12-09 — P13 benchmark track: Lowes–Altoontash joint + RC reports)

The Lowes–Altoontash beam-column joint **benchmark track** landed (the
*production* `beamColumnJoint` element remains open — see P13 in
`_pending_work.md`), and the four RC material/element reports were made
executable from committed manifests.

#### P13 benchmark track — Lowes–Altoontash joint (PR1)

- `benchmarks/lowes_altoontash_joint.py` — the full 13-spring Lowes–Altoontash
  composition (8 `BarSlip` + 4 interface-shear + 1 shear-panel) reproduced from
  primitives with raw `ops` calls (no builder element yet).
- `benchmarks/lowes_altoontash_cruciform.py` — the four-model cruciform
  (rigid / rotational / composed / native), monotonic + reversed-cyclic pushovers,
  and the PEER 2003/10 `hysteresis_metrics` (pinching ratio, unloading stiffness,
  energy/cycle, ξ_eq).
- `benchmarks/lowes_altoontash_run.py` — manifest generator →
  `docs/assets/lowes_altoontash/lowes_altoontash_metrics.json` + the digitised
  Park–Ruitong Unit 1 hysteresis (`pr1_unit1_digitised.npz`, scan underlay +
  digitised metrics) and the full-amplitude cyclic overlay (`pr1_full_cyclic.json`).
- `tests/test_lowes_altoontash_joint.py`, `test_lowes_altoontash_cruciform.py`,
  `test_benchmark_lowes_altoontash.py`.
- ✅ **Validated (M2 AC1, T3 single specimen)** — peak strength within ~8 % of
  the published 80.3 kN *and* pinching ratio 0.47 vs the digitised 0.48, both
  inside the ±10–15 % band.  The native `beamColumnJoint` element cross-checks the
  composition (0.6 % peak) and resolves the earlier ~25 % over-pinching of the
  hand-built composition (0.36); initial stiffness is scoped out as a
  member-modelling choice.  The *production* `beamColumnJoint`/`Joint3D` element
  emission remains open (see P13 in `_pending_work.md`).

#### RC material & element reports — manifest-driven (P13 / M6)

The four RC notes now read committed manifests rather than hard-coded numbers
(commit policy: *sources + manifest, not rendered output* — `benchmark_roadmap.md`
§8): `lowes_altoontash_joint.qmd`, `rc_section_nmm.qmd`,
`vecchio_emara_pushover.qmd` (regenerated by `vecchio_emara_run.py` →
`docs/assets/vecchio_emara/vecchio_emara_metrics.json`) and
`duong_shear_critical.qmd` (regenerated by `duong_shear_run.py` →
`docs/assets/duong_shear/duong_shear_metrics.json`).  The reusable frame
builders were extracted to `benchmarks/rc_frames.py`
(`make_vecchio_emara_frame` / `make_duong_frame`).

## DONE (2026-12-08 — capacity: HK + EC2 N-M-M interaction surfaces)

Added slice/strip N-M-M capacity to `fea_toolkit.capacity`, porting the
independently-tested `rc_section` engine (GPL-3 → GPL-3) into the toolkit's
unit-aware, module-per-code conventions.

#### capacity — Hong Kong CoP 2013 + Eurocode 2 N-M-M surfaces

- `capacity/_nmm/` — vendored slice/strip engine (`vec2d`/`vec3d`/`geom`/
  `section_analysis`), copied verbatim from `rc_section` and excluded from
  `ruff` to preserve the validated algorithm.
- `capacity/_section_nmm.py` — `NMMSurfaceResult` dataclass, the shared
  `make_strain_func` (μ-parameterised strain profile), and the duck-typed
  `perimeter_rebar_from_rect_section` adapter.
- `capacity/hk_concrete.py` / `capacity/eurocode2.py` — unit-agnostic
  `nmm_surface(...)` entry points (SI-Pa strengths → model stress), with the
  four EC2 stress-strain fixes folded in (`conc_stress` parabola, `n_coeff`
  branch inversion, `e_c2`/`e_cu2` per-mille units, `alpha_cc` consistency).
- `capacity/__init__.py` — `hk_nmm_surface` / `ec2_nmm_surface` /
  `NMMSurfaceResult` / `perimeter_rebar_from_rect_section` registered.
- `tests/test_section_nmm.py` (7 tests) — axial capacities cross-checked
  against `rc_section`, surface structure/symmetry, unit consistency
  (N-mm ≡ N-m), and the section adapter.

## DONE (2026-12-07 — M1c: the DAM code module `capacity/aisc360.py`)

M1 (steel design close-out) tranche 1c landed: the AISC 360-16 Direct Analysis
Method formulas now live in a dedicated `capacity/` module.  Relocated from
`docs/dam_steel_frames.md` §4 gap item 1; the notional-load *generation*,
reduced-stiffness *application* and `K = 1` *wiring* follow in the M1d–M1f
entries below (gap items 2–4).

#### M1c — AISC 360-16 DAM formulas (pure code, no OpenSees)

- `capacity/aisc360.py` — `tau_b` (Eq. C2-2a/b), `notional_load`
  (`N_i = 0.002·α·Y_i`, Eq. C2-1), `cm_factor` (Eq. A-8-4),
  `b1_moment_amplification` (Eq. A-8-3), `b2_moment_amplification` (Eq. A-8-6),
  `reduced_axial_stiffness` / `reduced_flexural_stiffness` (`EA* = 0.8·EA`,
  `EI* = 0.8·τ_b·EI`, §C2.3), and `h1_interaction` (Eqs. H1-1a/b) — the last
  returning a `CapacityResult` with `clause_key = "AISC360:H1.1"`.
- `capacity/__init__.py` — the eight names registered in the facade + `__all__`.
- `i18n.py` — `AISC360:H1.1` added to `CLAUSE_DISPLAYS`.
- `tests/test_capacity_aisc360.py` (18 tests) — the τ_b piecewise, the notional
  load (LRFD/ASD), Cm single/reverse curvature, B1/B2 amplification + the
  buckling divergence, the reduced stiffnesses, and the H1 axial-/bending-
  dominant branches incl. the degenerate-capacity → `inf` path.

`B1`/`B2` here are the *factored* (`α`) Appendix-8 forms — distinct from
`capacity/stability.py`'s `moment_amplification_factor` (`1/(1−P/P_e)`, the
member P-δ screen) — so both coexist without a name clash.  `B2` (the sway
factor) is new; `stability.py` is member-level only.

## DONE (2026-12-07 — M1d: DAM reduced-stiffness application)

Gap item 2 of `docs/dam_steel_frames.md` §4 landed: the `dam_reduced_stiffness`
workflow verb applies the AISC 360-16 §C2.3 reduced stiffness as **separate**
stiffness modifiers — `AMod → 0.8·AMod` and `I2Mod/I3Mod → 0.8·τ_b·I2Mod/I3Mod` —
rather than a single shared material `E` (which cannot express two different
factors), preserving the gross `A`/`I33`/`I22` for gravity self-weight and
member capacity.  It
delegates to `capacity/aisc360`'s `reduced_axial_stiffness` /
`reduced_flexural_stiffness` (one owner per fact), targets **frame** sections
only, and is **opt-in** — a recipe without the step is untouched, so EC3 /
GB 50017 / HK and AISC ELM runs are unaffected.  Copy-on-write via
`_copy_for_preprocessing` + `dataclasses.replace`; the Preprocessor/capacity
imports stay inside the function so the manifest loads OpenSees-free.  Registered
in `workflow/registry.py`; `tests/test_dam_reduced_stiffness.py` (5 tests).

## DONE (2026-12-07 — M1e: DAM notional-load generation)

Gap item 2 of `docs/dam_steel_frames.md` §4 landed: the `notional_loads` workflow
verb emits AISC 360-16 §C2.2b notional loads `Nᵢ = 0.002·α·Yᵢ` laterally at each
storey (one step per direction; the restrained base is skipped), with the storey
gravity `Yᵢ` tallied by the new `model.self_weight.storey_gravity_loads` — frame
self-weight (`A·unit_weight·L`) split half to each end node, plus downward joint
loads, attributed to storey levels via `storey_levels_from_z`.  Delegates to
`capacity/aisc360.notional_load` (the 0.002·α factor lives in one place).  Opt-in,
copy-on-write, OpenSees-free manifest.  Registered in `workflow/registry.py`;
`tests/test_notional_loads.py` (5 tests).

## DONE (2026-12-07 — M1f: the `K = 1` design wiring)

Gap item 4 of `docs/dam_steel_frames.md` §4 landed: `capacity/aisc360.py` gained
the §E3 column strength (`flexural_buckling_stress` → `Fcr`,
`column_strength` → `Pn = Fcr·Ag`), the §F2 plastic moment
(`plastic_moment` → `Mp = Fy·Z`, compact/fully-supported only), and
`member_design_check`, which feeds second-order (or B1/B2-amplified) demands
into a per-member §H1.1 `MemberDesignResult` at `K = 1` — `Pc = φc·Pn`,
`Mcx = φb·Fy·Z33`, `Mcy = φb·Fy·Z22`.  Shares `euler_buckling_load` with
`member_stability` (the P-δ screen) and resolves members to their root parent.
`flexural_buckling_stress`/`column_strength`/`plastic_moment`/`member_design_check`
registered in `capacity/__init__.py`; `AISC360:E3` / `AISC360:F2` added to
`i18n.CLAUSE_DISPLAYS`; `tests/test_aisc360_member_design.py` (7 tests, incl. a
real W14×48 from the in-code AISC table) plus
`tests/test_aisc360_design_examples.py` — regression tests reproducing published
AISC *Design Examples* results (E.1D: `Fcr=38.9 ksi`/`Pn=1030 kip`; E.1A:
`φcPn=893 kip`; H.1A: interaction 0.929 LRFD / 0.933 ASD).

## DONE (2026-12-07 — M1g: §F2 lateral-torsional buckling)

The §F2 flexural strength grew its LTB reduction: `capacity/aisc360.py` gained
`flexural_strength` (the three-regime `Mn` — plastic below `Lp`, inelastic
`Cb`-interpolated between `Lp`/`Lr`, elastic `Fcr·Sx` beyond `Lr`), with `rts`
from the I-shape warping approximation `Cw ≈ Iy·h0²/4`.  `member_design_check`
takes an optional `Lb` map: when an unbraced length and an I-section are
available, the major-axis capacity is LTB-reduced (`_i_section_flexure` derives
`Sx`/`h0` from `depth`/`tf`); otherwise it stays the plastic moment, and the
minor axis is always plastic (LTB never governs minor-axis bending).  Validated
against H.1A's published `φbMnx = 642 kip-ft` (W14×99, `Lb = 14 ft`), reproduced
within 0.1 %.  `tests/test_aisc360_member_design.py` (5 new tests) +
`tests/test_aisc360_design_examples.py` (`test_example_h1a_w14x99_flexural_strength_with_ltb`).

## DONE (2026-12-07 — M1h: the `member_design_check` report verb)

The `K = 1` design check is now surfaceable from a recipe: a new
`member_design_check` `TABLE` verb (in `workflow/verbs/checks.py`, beside the
other capacity checks) wraps `capacity.aisc360.member_design_check` and reports
one row per member — `Pr`/`Pc`, `Mrx`/`Mcx`, `Mry`/`Mcy` and the §H1.1 `DCR`
(plus an `ok` verdict).  The demands are the step's `axial` / `moment_major` /
`moment_minor` / `Lb` dicts (the second-order, or B1/B2-amplified, forces).  The
auto-read of solved element forces from the archive stays the deferred
end-to-end consumer wiring.  Registered in `registry.py`;
`tests/test_recipe.py::TestCapacityAndMeshCheckVerbs::test_member_design_check_reports_the_h1_dcr`.

## DONE (2026-12-07 — M1i: `member_design_check` end-to-end consumer wiring)

The deferred end-to-end wiring (noted in M1h) landed: the `member_design_check`
verb now reads a solved case's element forces straight from the archive.  Its
`case` parameter selects a solved case (or combination) in
`context.case_results`; the verb assembles the in-memory archive
(`results_arrays` + `NpzResultsRepository`, the same seam `chart` uses) and
reduces the case's local end forces to the three demand dicts with a new pure
helper, `capacity.aisc360.member_demands_from_forces`:

- `Pr` (compression) = `max(0, fx_i, −fx_j)` — the local `fx` is
  **compression-positive** at the I-end (verified against `eleResponse("localForces")`:
  a compressed column yields `fx_i = +P`); the negated J-end force is also
  admitted for archives whose I-end value is absent or not the compression sample.
- `Mrx` (major) = `max(|mz_i|, |mz_j|)`, `Mry` (minor) = `max(|my_i|, |my_j|)`.

The check resolves each id to its **root parent** and envelops the leaf forces
onto it, so a member subdivided by `mesh` is one row, not one row per
sub-element; a new **`leaves` column** lists the sub-elements whose forces were
enveloped, making the member → elements mapping reviewable.  `Lb` stays a
user-supplied modelling input.  `capacity/__init__.py` exports
`member_demands_from_forces`; `docs/dam_steel_frames.md` §4.1 documents the
workflow; `tests/test_aisc360_member_design.py` (2 tests) +
`tests/test_recipe.py::TestEndToEnd::test_member_design_check_reads_forces_from_a_solved_case`.

## DONE (2026-12-07 — M1j: `member_groups` — combining a chain of roots)

The design member need not be a single root parent: a physical member is often
authored as a *string* of collinear frames (a column broken per floor, a beam
split at a load point), so no one parent spans the member between lateral
restraints.  `member_design_check` gained a `member_groups` parameter —
``{label: [element ids]}`` — that combines such a string into one design member:

- Each group resolves its ids to roots and is checked **once** under the label;
  its demands (`Pr`/`Mrx`/`Mry`) are enveloped over every listed element, its
  §E3 length is the *sum* of their spans (the end-to-end length), and its section
  is the first element's (a stepped member is out of scope).
- `MemberDesignResult` gained a `leaves` field (the enveloped leaf ids), so the
  verb's `leaves` column lists a grouped member's full chain.
- Elements not in any group are still checked individually (or scoped by the
  selection).

The `member_groups` param is exposed on the verb; `tests/test_aisc360_member_design.py`
(`test_member_groups_combine_a_chain_of_collinear_roots`) and
`tests/test_recipe.py::TestCapacityAndMeshCheckVerbs::test_member_design_check_combines_a_member_group`;
`docs/dam_steel_frames.md` §4.1.

## DONE (2026-12-06 — M1a: the four in-basic-system P-δ elements)

M1 (steel design close-out) tranche 1a landed: the four in-basic-system
geometrically-nonlinear (P-δ) frame elements are now selectable and
build-and-run tested.  Relocated from `_pending_work.md` P52's "expose the
in-basic-system P-δ elements" follow-up; P52 keeps its "Deferred — B/C" (the
`N·v` reporting) and the M1b/M1c work open.

#### M1a — expose dispBeamColumnNL / forceBeamColumnCBDI / mixedBeamColumn / ElasticTimoshenkoBeam

- `opensees/_elements.py` — the four names dispatch through `element_type` /
  `fiber_element_type`; the fiber NL elements use Legendre integration with ≥5
  points; `mixedBeamColumn` appends `-geomNonlinear`; `ElasticTimoshenkoBeam`
  is emitted in its explicit 3D form with closed-form shear areas.
- `model/sap_data.py` — `Section.shear_areas()` returns the parsed SAP2000
  `AS2`/`AS3` columns when present, else a closed form (solid rectangle `5/6·A`,
  solid circle `9/10·A`, I-section web/flange), else `None` (warn).
- `io/s2k_parser.py` / `io/e2k_parser.py` / `io/table_import.py` /
  `io/s2k_writer.py` / `model/units.py` / `model/sections.py` — `AS2`/`AS3`
  parsed, round-tripped, unit-scaled and catalogue-enriched like the other
  section properties.
- `opensees/_loads.py` + `opensees/preprocessor.py` — `dispBeamColumnNL` joins
  `dispBeamColumn` in the partial-span eleLoad drop / subdivision gate.
- `workflow/config_keys.py` — the four names + a `fiber_element_type` ParamSpec.
- `typings/openseespy/opensees/__init__.pyi` — the four element signatures.
- `opensees/recorder.py` — Tcl export emits the actual element type (no more
  hardcoded `forceBeamColumn`/`elasticBeamColumn`), Legendre for the NL family,
  `-geomNonlinear` for mixed, and the section-tag form for ElasticTimoshenkoBeam.

Two lessons (`.clinerules` §12): `ElasticTimoshenkoBeam`'s local axes are rotated
90° vs the standard elements (its local-y bending reads the *second* inertia
slot), so the explicit form swaps `I33`/`I22` — verified against the installed
wheel; and Timoshenko beam theory *includes* shear (Euler–Bernoulli does not).
The SAP2000 shear-area columns are `AS2` (strong-axis web) / `AS3` (weak-axis
flanges), so `Avy ← AS2` (×`A2Mod`) and `Avz ← AS3` (×`A3Mod`) — the initial
`A2Mod`/`A3Mod` mapping was inverted and was corrected from the user's `305x305x223`
row (its `AS2`/`AS3` match `depth·tw` / `2·bf·tf`).

Tests: `tests/test_second_order_elements.py` (5 tests).

## DONE (2026-12-06 — M1b: the second-order `N·v` reconstruction)

M1 (steel design close-out) tranche 1b landed: the missing `N·v` term.  Relocated
from `_pending_work.md` P52's "Deferred — B/C"; the end-to-end consumer wiring and
Option B (section-force response) remain, tracked in the P52 entry.

#### M1b — second-order (N·v) member-force reconstruction

- `model/geometry_frames.py` — `member_force_at_t` / `sample_member_forces` accept
  an optional `displaced_shape` bow callable and add `N·v` to `My`/`Mz` and
  `N·dv/dx` to `Vy`/`Vz`; `bow_shape_from_displacements` builds the bow from
  per-node displacements (relative to the chord).
- `analysis/static.py` — `second_order_from_config()` and the `second_order`
  result-metadata flag.
- `model/storey_response.py` — `sum_storey_forces(mode="cut")` threads a per-member
  `displaced_shape` through its interior-force reconstruction.
- `tests/test_second_order_reconstruction.py` (11 tests) — the pure `N·v`/`N·dv/dx`
  mechanics, a subdivided `PDelta` cantilever inequality check
  (`M_bowed > M_straight`), a `B1` amplification check whose amplification is
  embedded in its bow input, and the AC1 AISC Benchmark Case 2 (fixed-base
  W14×48 column: published base moments 469/598/848 kip·in reproduced within
  5 % by a subdivided `PDelta` run).  AC3 — a solved reconstruction matching the
  cantilever numerical reference `tan(u)/u` — remains open (see `milestones.md`).

Note: the exact cantilever beam-column amplification is `tan(u)/u` (with
`u = L·√(P/EI)`), not the Euler `B1 ≈ 1/(1−P/P_e)` approximation — the two diverge
noticeably once `P/P_e` exceeds ~0.3.

## DONE (2026-11-26 — IK-2005 collapse closed + the P43 transient block archived)

P42b (IK-2005 generic-frame collapse) was brought to a close and P43 (the
transient time-history results block) is fully landed.  Relocated from
`_pending_work.md`; P42b keeps a thin "collapse-capacity calibration remains
open" stub there, P43 keeps none.

#### P42b (completed part) — IK-2005 generic-frame collapse (Medina frames, Fig 5.16)

Source: [`ik2005_generic_frame_benchmark.md`](../ik2005_generic_frame_benchmark.md); `docs/benchmark_roadmap.md` §3.

The full root-cause analysis and the study conclusions live in
[`ik2005_generic_frame_benchmark.md`](../ik2005_generic_frame_benchmark.md) →
"Collapse criterion — root-cause analysis" and "Study summary and conclusions".

**Status (2026-11-02 → closed 2026-11-26).**  The like-for-like IK-2005 match —
the 12 Medina (2002) generic single-bay frames (`generic_frame_data.py`), the
`IMKPeakOriented` hinge, the `generic_frame` generator (spring placement: 18 beam
+ 2 column-base, no elastic column springs) and the IDA runner (P-Δ + held
`1.4 × seismic mass`, Rayleigh on T1+T95).  Record-free checks green: modal
T1 ≤ 0.5 %, pushover `γ = 1.0` ≤ 2 %, MK-2003 modal tables (A.1–A.6) ≤ 0.002,
the IK-2003 drift anchor `θr,max/[Sd/H] ≈ PF1`.  The root cause of the
33-record `0909` overshoot (`(Sa,c/g)/γ ≈ 7.9` vs ≈ 3.4) was narrowed through the
"Collapse criterion" analysis (see the benchmark doc): the collapse detector, the
integrator, P-Δ magnitude and the hinge material were each exonerated; the `αc`
post-capping slope is the dominant model lever (αc −0.1→−0.3 → 2.4× lower
collapse) and a ~5× **damping cliff** between ξ ≈ 1 % and 2.5 % makes the result
ill-conditioned to higher-mode damping; the mass-proportional hypothesis was
refuted (median 4.67 vs 7.94), the missing-record bound [4.27, 5.61] cannot
explain the gap, and the record set is essentially correct.

**Close-out (2026-11-26).**  The 40-record × 12-frame re-run under the correct
`(T1, T95)` Rayleigh anchor is complete (`output/ik2005_40record/`).  Only the
two 3-storey frames pin a median (`0303` 4.396, `0306` 6.628); every frame with
N ≥ 6 is *censored* (fewer than half its records collapse, and the survivors'
unknown positions in the capacity ordering — each bounded only by its own
`max_scale = 128` ladder limit — leave the middle order statistic unpinned).
A Rayleigh-anchor probe confirmed the correct T95 anchor is one lever
(`IV79cal` 62.25 → 72.75, +17 %) but not the whole story.  **Conclusion:** the
IK-2005 collapse curve is **not reproducible from the OpenSees side** — a genuine
cross-code (DRAIN-2DX vs OpenSees) discrepancy, not a fixable error here;
reproducing it would need the modified DRAIN-2DX source.  The modal / pushover /
drift-demand checks all pass (see the benchmark doc's "Study summary and
conclusions"), so the tools are validated for linear and moderate-nonlinear use;
collapse-capacity calibration remains open (kept as the P42b stub in
`_pending_work.md`).

**Where.** `benchmarks/generic_frame*.py`; `benchmarks/ik2005_records.py`;
`opensees/_elements.py` (`hinge_backbone="imk_peak"`);
`tests/test_generic_frame*.py`.

#### P43 — Transient (time-history) results block in the unified NPZ schema

Source: [`results_schema.md`](../results_schema.md); `docs/dev_notes.md` →
*Results repository and the NumPy-typed seam*; `docs/nonlinear_dynamic_analysis.md`; P7.

**Status: ✅ Landed (2026-11-23).**  `AnalysisBuilder.run_transient_analysis()`
(and `analysis/nonlinear_dynamic.py`) return an in-process time-history result —
`times`, per-node `displacements` / `velocities` / `accelerations`
(`{node_tag: (n, 3)}`), `base_shear`, the peak reductions and the Rayleigh
`period_1` / `period_2` — that previously had no unified writer (the schema's
`analysis_types` covered only `static` / `modal` / `rs` / `pushover`).  Schema v4
gave it a first-class `transient/<case>/...` block.  Items 1–4 (the discriminator
bump 3 → 4, the block definition, the `TRANSIENT_*_ARRAYS` declaration +
validation, and `collect_transient_arrays` wired into `write_results` /
`write_results_npz`) landed 2026-10-28; items 5–6 (2026-11-23) added the
repository accessors (`transient_cases` / `transient_arrays_for` /
`transient_nodal_displacements` / `has_transient_displacements`),
`plot_transient_animation`, the report + Rhino consumers (`transient_history_df`
/ `plot_transient_history` / `transient_nodal_magnitudes` /
`colour_nodes_from_npz`), and the project-bundle persistence.  **Follow-up
(2026-11-26):** `base_shear` was made **optional** in the transient block (the
required global arrays are now just `time` / `direction`; `base_shear` is
validated separately when present).

**Where.** `io/results_schema.py`, `io/npz_writer.py`, `io/unified_writer.py`,
`io/stage_writer.py`, `io/npz_reader.py`, `io/results_repository.py`,
`opensees/_runner_dynamic.py`, `analysis/nonlinear_dynamic.py`,
`benchmarks/sac_run.py` (stop-gap only).  Tests: `tests/test_storage_seam.py`,
`tests/test_stage_file.py`, `tests/test_runner_dynamic.py`,
`tests/test_results_repository.py`, `tests/test_transient_schema.py`.

## DONE (2026-11-23 — planning-spine refresh: P41/P42/P48/P49 landed parts archived)

Relocated from `_pending_work.md` on 2026-11-23.  The workflow/GUI front is
complete (P31 / P35 / P46 — summarised in place there), and P49 (link elements)
landed 2026-11-22.  P41 and P48 are fully relocated here; P42 and P49 keep slim
"remaining" stubs in `_pending_work.md`.

#### P48 — Recipe-panel ownership: A′ (panel-as-view)

Source: the Session refactor (R1, 2026-11-17); `docs/_pending_work.md` (P48).

**Status (2026-11-18).** ✅ Done — option **A′ (panel-as-view)** landed in R6:
`RecipePanel.set_session()` binds the panel to the session, `panel.recipe`
returns `session.recipe`, and `_sync_recipe_to_session` plus its `changed`
connect are deleted.  The window rebinds the panel wherever it reassigns the
session (`_build_recipe_dock`, `open_project_path`).  This upgrades Option B's
convention-held invariant (in-place edits share the object; only rebinds needed
the signal) to one held by construction — the panel can no longer diverge from
`to_bundle()`.

#### P42 (completed part) — IMK calibration + collapse: A0/A1/A2/A3

Source: `docs/benchmark_roadmap.md` §3; `docs/imk_deterioration_model.md` §5;
`docs/_pending_work.md` (P42).  (The A3 IDA-driver sub-item was archived
2026-10-30; this records the full A0–A3 landing.)

**Status (2026-10-30).** ✅ Landed — A0 (Lignos–Krawinkler 2011 beam and Lignos
et al. 2019 column calibration equations), A1 (the `hinge_backbone="imk"`
`IMKBilin` material in `opensees/_elements.py`), A2 (single-member cyclic M-θ
checks, `tests/test_benchmark_sac_imk_cyclic.py`), and A3 (collapse detection
`collapse_intensity`, the `run_ida` driver, bisection to 1 %, and
`sdof_spectral_acceleration` + `collapse_capacity_sa` in `Sa(T1)` terms).  The
beam-unbraced-length and Λ-validation questions were resolved 2026-10-30 (keep
`Lb = L`; Eq. 13 transcription + cap unit-tested), and the residual-stiffness
floor was dropped in favour of the benchmark's non-convergence criterion.
**Remaining** (kept in `_pending_work.md`): the `enrich_hinge` build-time route.

#### P49 (completed part) — Link element support: Phases 1 + 2a–2e

Source: GitHub issue #3; `docs/nonlinear_link_plan.md`;
`docs/_pending_work.md` (P49).

**Status (2026-11-22).** ✅ Landed — linear link emission (Phase 1); nonlinear
parsing + per-DOF emitters (Gap/Hook, Plastic-Wen, viscous/parallel dampers,
bilinear/friction dampers) and bearing elements (rubber, single-FP, T/C FP,
Triple Friction Pendulum) (Phase 2a/2b); dispatch + warnings + runner defaults
(2c); the `check_hysteretic_backbone` and `isolate_base` workflow verbs (2d);
and the reference benchmarks — E-Defense 5-storey LRB-CLB, E-Defense TPB,
Morgan & Mahin FP, a viscous damper and gap/pounding (P49 §10) — plus the
full-model E-Defense LRB-CLB shake-table check and the TPB configuration.
Uncovered link types (multilinear, damper directional/orthotropic, unknown)
warn + linearise on `Ke`.  **Remaining** (kept in `_pending_work.md`): the
deferred-limitations list (multilinear backbones, exponential-damper fidelity,
named CSYS), the interim CSI-column import policy, and the Iwanuma K-NET
follow-up.


## DONE (2026-10-30 — P41 damage normalisation + the A3 IDA collapse driver)

#### P41 — A4 damage normalisation (φj = θ/θ_y, dEj = E/(My·θ_y))

Source: `docs/sac_nonlinear_benchmark.md`; `docs/_pending_work.md` (P41).

**Status (2026-10-30).** ✅ Landed.  The transient runner
(`opensees/_runner_dynamic.py`) now reads the already-instrumented
`_hinge_yield_moments` list and returns two dimensionless damage indices beside
the raw peak reductions: `peak_damage_rotation` (max hinge `θ/θ_y`) and
`max_damage_energy` (max hinge `E/(My·θ_y)`), normalised per hinge from the
trapezoidal dissipated energy and the per-hinge yield rotation/moment.  Guarded
against a zero yield rotation/moment.  The `Returns` docstring lists both keys.

**Where.** `opensees/_runner_dynamic.py`; asserted in
`tests/test_benchmark_sac3_nltha.py` (`test_transient_recorders_hinge_damage`).

#### P42 (part) — A3 IDA driver + collapse detection

Source: `docs/benchmark_roadmap.md` §3; `docs/imk_deterioration_model.md` §5;
`docs/_pending_work.md` (P42 item 2).

**Status (2026-10-30).** ✅ Landed (the IDA/collapse-detection sub-item, plus
bisection and the `Sa(T1)` collapse capacity; the four-record median `Sa(T1)`
comparison vs Ibarra–Krawinkler (2005) and the `enrich_hinge` build-time route
remain open — the residual-stiffness floor was dropped 2026-10-30 in favour of
the benchmark's non-convergence criterion, and the beam-unbraced-length sweep /
Λ validation were resolved 2026-10-30 as documented notes).  `benchmarks/sac_run.py` gained:

- `collapse_intensity(intensities, drifts, converged, collapse_drift=0.10)` —
  the pure predicate: the first intensity at which a run either fails to
  converge to the end of the record (the Ibarra–Krawinkler non-convergence
  criterion) or exceeds the peak-interstorey-drift threshold (the FEMA P-695
  sidesway proxy);
- `_ida_run(building, record_id, accel_base, dt, intensities, …,
  tolerance=None)` — a single-builder IM ladder over a base record (each
  `run_transient_analysis` call rebuilds the domain), returning the IDA curve
  (drift vs intensity), the per-rung convergence flags, the collapse intensity
  and (when `tolerance` is given) the bisection bracket;
- `run_ida(building, record_id, intensities, …, tolerance=0.01)` — the
  record-based wrapper (loads the ground-motion mirror and delegates to
  `_ida_run`), bisecting the first collapse intensity to a 1 % relative
  tolerance (first collapse only, per the 2005 algorithm);
- `sdof_spectral_acceleration(accel, dt, T, zeta=0.05)` — the 5 %-damped
  Newmark SDOF spectral acceleration `Sa(T)`;
- `collapse_capacity_sa(building, record_ids, intensities, …)` — per-record
  collapse capacity in `Sa(T1)` terms + the median (the IK-2005 MDOF IM
  `{[Sa(T1)/g]/γ}c`; the `/γ` strength normalisation is a per-building
  constant).

**Where.** `benchmarks/sac_run.py`; tests `tests/test_benchmark_sac_ida.py`
(`test_collapse_intensity_criteria` always-on;
`test_ida_synthetic_ladder_collapses_at_top` always-on;
`test_ida_bisection_refines_collapse` always-on;
`test_sdof_spectral_acceleration_stiff_tracks_pga` /
`test_sdof_spectral_acceleration_linear_in_amplitude` always-on;
`test_ida_elcentro_ladder` gated on `ELCENTRO`).

## DONE (2026-10-29 — member-end releases honoured under `hinge_model='lumped'`)

Relocated from `_pending_work.md` (P44 fully).

#### P44 — honour member-end releases under `hinge_model='lumped'`

Source: `docs/imk_member_classification.md` §(d); `docs/benchmark_roadmap.md` A2/A3.

**Status (2026-10-29).** ✅ Landed.  `_create_member_releases` no longer
early-returns under `hinge_model='lumped'`, so an M3-released member end (the
9-story gravity-bay pin, `element_tbl` type 5) now gets its pin in the lumped
NLTHA path — the last "not-quite-the-reference" choice for the 9-story A3/A4
comparison.  The `hinge_model == "lumped"` guards were removed from
`plan_releases` / `_create_member_releases`, the release instrumentation was
migrated to builder-local state (`_release_nodes` / `_release_repoints`,
mirroring the hinge extraction), `_restore_release_canonical_state` was
dropped, and `_resolve_frame_endpoints` now composes release + hinge
re-pointing.  A released end gets the release `zeroLength`; the hinge loop
already skips it, so the two routes are complementary.  `plan_releases` gained
an optional `node_tag_base` so the builder rebases release-node tags above the
builder-local hinge nodes (the Tcl exporters use the mesh-derived default).

**Where.**  `opensees/releases.py`; `opensees/_elements.py`
(`_create_member_releases`, `_resolve_frame_endpoints`, `_create_lumped_hinges`);
`opensees/analysis_builder.py`.  Tests: `tests/test_member_releases.py`
(`test_release_under_lumped_models_the_pin`, builder-local assertions),
`tests/test_benchmark_sac920.py` (`test_9story_gravity_bay_pin_modeled_under_lumped`).

## DONE (2026-10-26 — SAC A4 comparison: trilinear hinge + transient peak extraction)

Relocated from `_pending_work.md` (P40 fully; P41's done part — the damage
normalization remains tracked as P41 there).

#### P40 — trilinear hinge backbone option (`hinge_backbone="trilinear"`)

Source: `docs/benchmark_roadmap.md` §2 A1 (canonical);
`src/fea_toolkit/benchmarks/sac_member_data.py`;
`src/fea_toolkit/opensees/_elements.py`.

**Status (2026-10-25).** The backbone *machinery* is landed: `sac.enrich_trilinear()`
stamps the transcribed `MAT_TBL_3/9/20` backbones (`EI1/EI2/EI3`, `d1/d2`) onto
the SAC sections, and `opensees/_elements.py` gained a `hinge_backbone="trilinear"`
lumped-hinge `Hysteretic` branch (6EI/L κ→θ) beside `asce41`/`bilinear`
(`tests/test_benchmark_sac_trilinear.py`).  **Resolved:** the benchmark member is
a concentrated-plasticity *one-component* model (Giberson 1967; Clough & Johnston
1966) — elastic interior + end hinges — and publishes **no plastic-hinge length
(`Lp`) and no yield-index (α) law** (both live in the compiled S-function).

**Done (2026-10-26).**  The A4 comparison itself has landed, alongside the
wiring: `builder_config()` / `build_builder()` / `load_model()` all accept
`backbone="bilinear"|"trilinear"|"trilinear_steel02"|"trilinear_clough"` (and
`hinge_model="lumped"|"beam_with_hinges"`), and the four hinge formulations —
lumped `Hysteretic`, `beamWithHinges` + `Hysteretic`, + two-`Steel02`-in-parallel,
and + Clough — share the one transcribed backbone (see
`docs/sac_trilinear_hinge_approaches.md`).  The `beamWithHinges` one-component
mapping (elastic interior `EI1` + trilinear M–κ end hinges, κ→θ done by the
element, `Lp = L/6`) is the **preferred** A4 hinge, not a deferred fallback.

**Where.**  `opensees/_elements.py` (the `hinge_backbone` dispatch);
`benchmarks/sac.py` (`enrich_trilinear` / `builder_config`).

#### P41 — transient-runner peak extraction (velocity / acceleration / base shear / hinge damage)

Source: `docs/sac_nonlinear_benchmark.md`;
`src/fea_toolkit/opensees/_runner_dynamic.py`.

**Status (2026-10-25).** Landed.  `run_transient_analysis` now records per-step
`nodeVel` / `nodeAccel` histories, the base-shear history (global equilibrium
`Σ m·(a_rel + ag)` — exact for the base-excited, no-gravity benchmark), and the
lumped-hinge damage quantities
(`peak_plastic_rotation` φmax, `max_dissipated_energy` Emax as the net work
`∫M·dθ`, `num_yielded_hinges` Nd).  The lumped-hinge bending response is the
`zeroLength` element's `deformation` / `force` index 4 (dir 5, the strong-axis
in-plane hinge); the `beamWithHinges` path records the end-section
`deformation` / `force` index 0 for sections 1 and 6.  `_create_lumped_hinges`
stores the hinge tags + strong-axis yield rotation/moment for the damage
post-pass.  The
benchmark applies **no P-Δ** (linear stiffness, `geomTransf Linear`), and its
Rayleigh ζ=2 % at mode 1 + `nCutOff` matches the runner's two-period formula —
the 20-story needs `period_2 = T5` passed explicitly.

**Done (2026-10-26).**  The `.mat` comparison itself has landed — the runner's
raw quantities feed the committed `docs/assets/sac_nltha/sac_nltha_metrics.json`
peak comparison (see the nonlinear paper).

**What remains.**  The A4 damage normalization (φj = θ/θ_y, dEj = E/(My·θ_y)) —
the runner still returns the *raw* quantities.

**Where.**  `opensees/_runner_dynamic.py`; `opensees/_elements.py`
(`_create_lumped_hinges` hinge instrumentation); tests
`tests/test_benchmark_sac3_nltha.py` (`test_transient_recorders_*`).

## DONE (2026-10-14 — bookkeeping sweep: closed P-items relocated from PENDING)

> Relocated from the PENDING section — each was already marked done /
> closed / landed in its body; moving them here keeps the active list honest.

#### P5 — Post-peak / shear-failure modelling (Vecchio & Emara follow-up) — CLOSED
Source: 2026-08-16 rigid-end-zone batch (DONE, below);
`docs/vecchio_emara_benchmark.md`; `docs/shear_failure_modelling.md`.

**Status: ✅ CLOSED — documented, not reproduced — the nonlinear-shear mechanism is
validated (Duong); the fiber-concrete softening (Phase A) and `Bond_SP01`
slip springs (Phase B) are implemented (both default-off) but cannot
produce the sustained ≥ 10 % post-peak descent; P5 closes per the
documented-partial fallback.**

**What.** The flexure-only forceBeamColumn + rigid-end-zone model lands
inside the ±10–15 % acceptance band (peak ≈ 353 kN = 1.07 × experimental;
secant @ 50 mm ≈ 6.3 kN/mm = 1.03 ×) but the curve **keeps rising after
≈ 50 mm** while the experiment softens — the post-peak *shape* is not
reproduced.

**2026-08-24 empirical findings (P3/P4/P5 batch):**
1. The nonlinear cracked-shear law for `SectionAggregator`
   (`aggregate_shear = "nonlinear"`, simplified-MCFT trilinear backbone) is
   **implemented and validated** on the shear-critical Duong frame (≥ 15 %
   post-peak drop — `tests/test_duong_benchmark.py`).
2. Applied to the V&E frame it is **inert for the post-peak shape** — peak
   348 kN (1.05×) vs 353 kN (1.07×) with elastic shear, curve still rising
   at 155 mm — because the V&E frame is **shear-strong (flexure-critical)**:
   member shear never reaches the backbone's degrading branch.
3. A centreline (no-rigid-zones) nonlinear-shear variant does not converge
   at the gravity stage (ill-conditioned first gravity increment); the
   rigid-end-zone configuration converges cleanly.
4. Conclusion: the V&E descent is a **flexure-softening** phenomenon
   (concrete crushing / bond-slip), not shear.  The remaining increment is
   strain-softening concrete (e.g. a `Concrete02` crushing branch for the
   fiber cover/core) and/or zero-length bond-slip springs at member ends.

**Outline steps (remaining).**
1. ~~Trial a strain-softening concrete option and zero-length bond-slip
   springs at member ends, config-gated off by default~~ — **DONE**: both
   are implemented — `Concrete02` + `core_residual_factor` (Phase A) and
   the `Bond_SP01` end springs via `config["bond_slip"]` (Phase B) — with
   the empirical results in the Phase A/B status blocks below.
2. ~~Re-run the V&E benchmark targeting the experimental post-peak
   branch~~ — **DONE**: the full knob sweep is recorded in the Phase A/B
   status blocks below; the ≥ 10 % sustained-descent gate is not met and
   P5 closes as "documented, not reproduced".
3. ~~**P4 re-check**~~ — **DEFERRED (2026-08-25, with the P5 closure)**:
   re-validating `bilinearize_rc()` against a *real peak* requires a
   post-peak peak on the V&E curve, which the fibre + `Bond_SP01`
   mechanism set could not produce (the peak stays stuck near the push
   end).  Re-run once the recommended degrading mechanism (a lumped hinge
   with a descending post-cap branch, or a shear-flexible element with
   degrading shear) gives the curve a real peak.
4. ~~Re-run the V&B (1990) cut-back-top-reinforcement variant~~ —
   **DEFERRED (2026-08-25, with the P5 closure)**: the variant is
   transcribed (Guner & Vecchio 2010b — near-identical frame to V&E with
   the first-story top bars cut back over the central 500 mm and a
   midspan vertical-load protocol); it needs the same degrading mechanism
   before a re-run adds signal.
5. ~~Update `docs/shear_failure_modelling.md` + the benchmark doc~~ —
   **DONE (2026-08-25)**: the closure and both deferrals are recorded in
   `docs/shear_failure_modelling.md` (Phase-2 scope note) and
   `docs/vecchio_emara_benchmark.md` (known limitation #5).

**Completion requirements (definition of done).**  P5 is complete when a
config-gated post-peak mechanism reproduces the experimental V&E
post-peak *shape* without regressing the in-band strength/stiffness:

1. **Mechanism** — strain-softening concrete (e.g. a `Concrete02` crushing
   branch for the fiber cover/core, with the confined-core hardening
   capped) and/or zero-length bond-slip springs at member ends
   (`Bond_SP01` Zhao–Sritharan slip-rotation springs — OpenSeesPy
   registers the material as `Bond_SP01`, not the Tcl `bond_sp01`),
   config-gated off by default so existing fibre models are unchanged.
   Already ruled out (documented): elastic `GA_v` shear (inert) and the
   nonlinear MCFT shear backbone (inert on this shear-strong frame;
   validated on the Duong frame).  Fiber-concrete softening alone
   (Concrete02 + core-residual reduction) trims the peak but cannot
   sustain the ≥ 10 % descent (see Phase A status below).  `Bond_SP01`
   slip springs soften the response and move the peak off the push end
   but plateau at their ultimate moment (the material has no degrading
   branch), so they cannot produce the descent either (see Phase B
   status below).
2. **Peak location** — the peak base shear moves off the 155 mm push end to
   the experimental peak band (≈ 40–70 mm), instead of the current
   monotonic rise to 155 mm.
3. **Strength & stiffness** — peak stays in 0.85–1.15 × 330 kN and the
   secant @ 50 mm stays in 0.9–1.15 × 6.1 kN/mm (no regression vs the
   accepted rigid-end-zone model).
4. **Post-peak descent** — a monotonic descent after the peak with ≥ 10 %
   peak-to-end drop by 155 mm (first target for this flexure-critical
   frame; trending toward the experimental softening branch).
5. **Convergence** — the full 155 mm push converges (no non-converged
   steps) under the default solver.
6. **P4 re-check** — with a real peak, `bilinearize_rc()` yield moves into
   the ~0.5–1 % roof-drift band (≈ 20–40 mm), still not at the cracking
   transition and equal-area exact.
7. **V&B (1990) variant** — re-run the cut-back-top-reinforcement variant
   and document its peak + descent (numeric gate deferred until the data
   is transcribed).

   **Transcription (2026-08-24), from
   `local/references/JP2_Guner_Vecchio_2010b.pdf` (Guner & Vecchio 2010,
   §"third frame", Fig. 12 + Table 2):** the V&B (1990) frame is
   **almost identical to the V&E (1992) frame** (same geometry: 3.5 m
   span, 2 m storeys, 300 × 400 mm members, 4 No. 20M top/bottom).  The
   only significant difference is that the **top reinforcement is cut
   back to two No. 20 bars over the central 500 mm of the first-story
   beam**, and the loading is a **monotonically increasing concentrated
   vertical load at the first-story beam midspan** (not a lateral
   pushover); the reported response is the first-story **midspan
   load-deflection** curve, terminated before failure for equipment
   safety.  JP2's model: half-frame by symmetry, member lengths ≈ half
   the section depth (200 mm) at member ends, four member types + three
   stiffened-end-zone types, shrinkage −0.5×10⁻³, ~40 concrete layers.
   A first-order three-hinge estimate gives **Pu = 380 kN (≈ 30 % below
   the actual failure load ≈ 543 kN)**; the JP2 nonlinear model matched
   the experimental curve.  Modelling implication: the variant needs a
   **midspan-load analysis on the first-story beam** (a different
   protocol from the lateral pushover runner) and a **section
   subdivision** so the beam's top bars drop from 4 to 2 over the
   central 500 mm — both non-trivial; the model itself is deferred, the
   transcription is recorded here and in the V&B pending item.
8. **Regression + docs** — existing V&E band tests, the Duong shear test
   and `test_bilinearize_rc_real_curve` stay green; add a dedicated
   post-peak test; update `docs/shear_failure_modelling.md` and
   `docs/vecchio_emara_benchmark.md`.

**Documented-partial fallback.**  This is a research-grade physics item; if
the two mechanisms are trialled and the ≥ 10 % descent is still not
reached, P5 closes as "documented, not reproduced" — recording the
best-achieved curve, the specific residual gap, and a recommendation for
the next increment.

**Phase A status (2026-08-24):** the fiber-concrete softening lever is
implemented, config-gated **off by default** (existing models unchanged):

- **New config keys** (defaults in brackets): `concrete_material`
  (`"Concrete01"` / opt-in `"Concrete02"`), `core_residual_factor`
  (crushing residual as a fraction of f′c, `0.2`),
  `concrete02_lambda` (`0.1`), `concrete02_ft_override` /
  `concrete02_Ets_override` (tension branch, SI Pa; `None` → 3 MPa and
  ft/0.001).  Hook: `SectionMixin._emit_fiber_concrete()` in
  `_sections.py` — both the cover and the confined core go through it.
- **Sweep** on the accepted rigid-end-zone config (`forceBeamColumn` +
  `rigid_end_zones` + `rigid_link_mpc`, 62-step push to 155 mm):

  | concrete / knobs | peak kN (×330) | @disp | secant@50 (×6.1) | end-drop |
  |---|---|---|---|---|
  | Concrete01 rf=0.2 (baseline) | 353 (1.07) | 155 mm | 6.29 (1.03) | 0 % |
  | Concrete02 rf=0.2 | 354 (1.07) | 155 mm | 6.31 (1.03) | 0 % |
  | Concrete02 rf=0.02, ecu=0.010 | **321 (0.97)** | **132 mm** | 5.89 (0.97) | **6.9 %** |
  | Concrete02 rf=0.02, ecu=0.008 | 308 (0.93) | 108 mm | 5.71 (0.94) | 1.9 % (11 % windowed) |
  | Concrete02 rf=0.02, ecu=0.006 | 308 (0.93) | 25 mm | 5.67 (0.93) | 0.3 % (17 % windowed, re-hardens) |

- **Achieved:** the residual-reduction lever trims the 1.07× peak into the
  strength band, keeps the secant in band, and moves the peak off the push
  end with a genuine ~7 % descent — locked in by
  `test_concrete02_strain_softening_trims_peak_with_descent`.
- **Not achieved (completion gate):** a monotonic ≥ 10 % descent from the
  40–70 mm band.  Aggressive `core_residual_factor` / `confined_ecu_max`
  pulls the peak earlier, but the response **re-hardens** toward the end
  (steel strain-hardening + P-Δ stabilisation).  The experimental
  post-peak branch is dominated by **bond-slip** (~20 % shear share + bar
  slip), which a fiber section cannot represent — the next increment is
  **P5 Phase B: zero-length `Bond_SP01` slip springs** at member ends
  (implemented — see the Phase B status below; precedents: the
  lumped-hinge `zeroLengthSection` and the Elwood limit-state `zeroLength`
  springs).

**Phase B status (2026-08-24):** the `Bond_SP01` slip-spring mechanism is
implemented, config-gated **off by default** (existing models unchanged):

- **Key facts found during implementation:** OpenSeesPy 3.8.0.0 registers
  the material under its C++ class name **`Bond_SP01`** (the Tcl command
  `bond_sp01` is not exported), and the input values are used directly —
  the backbone is fed in the model's own moment/rotation units (the
  "ksi and in" warning is informational).
- **New config keys** (defaults in brackets): `bond_slip` (`False`),
  `bond_slip_sy_m` (0.000254 m — Zhao-Sritharan 0.01 in, scaled via
  `length_scale_factor`), `bond_slip_su_factor` (35), `bond_slip_mu_factor`
  (1.4), `bond_slip_b` (0.5), `bond_slip_R` (0.7), `bond_slip_backbone`
  (`None` — optional explicit backbone in model units).
- **Hook:** `ElementMixin._create_bond_slip_springs()` in `_elements.py`
  inserts plain `zeroLength` elements at every fibre member end (dirs 1–4
  rigid, dir 5 = weak-axis slip, dir 6 = strong-axis slip) and shortens the
  fibre element to span the new bond nodes.  Uses the limit-state's
  `zeroLength -mat/-dir` pattern (no `equalDOF`) so the Transformation
  constraint handler stays compatible with `rigidLink` MPC joint offsets —
  the naive `zeroLengthSection` + `equalDOF` version was singular with the
  MPC links (DOF 48) and only converged under the Penalty handler.
  Backbone: `My = A_s·f_y·jd`, `θ_y = sy/jd`, `Mu = 1.4·My`, `θ_u = su/jd`
  (COL: My=149 kN·m, θy=0.00085; BEAM: My=159 kN·m, θy=0.00080).
- **Empirical result** (accepted rigid-end-zone config + `bond_slip=True`):
  peak **300.8 kN (0.91×)** @ 117.5 mm, secant @ 50 mm **5.76 (0.94×)**,
  full convergence, small real descent (V_end < peak, ~1.4 %).
- **Limitation (why the gate is not met):** `Bond_SP01` **plateaus at its
  ultimate moment** past `θ_u` — it never degrades (verified by probing the
  material envelope).  So the slip springs cap/soften the member but cannot
  produce a sustained ≥ 10 % post-peak descent; combined with Concrete02
  (Phase A) the response flattens near 300 kN instead of descending.
- **Best documented curve after both phases** (Phase A only, no bond-slip):
  `concrete_material="Concrete02"`, `core_residual_factor=0.02`,
  `confined_ecu_max=0.012` → peak **331.7 kN (1.005×)** @ 152.5 mm, secant
  **5.92 (0.97×)**, **9.9 % end drop** — the peak magnitude is essentially
  exact and the drop nearly meets the 10 % gate, but the peak sits at the
  push end (the sustained post-peak branch from 40–70 mm is not
  reproduced).
- **Conclusion:** with the fibre + `Bond_SP01` mechanism set, the V&E
  post-peak descent is **not reproducible** — the experimental softening is
  driven by member-level **degradation** (cracked-shear / bond degradation)
  that a forceBeamColumn fibre section cannot represent.  P5 closes as
  **"documented, not reproduced"** per the fallback: the best-achieved
  curves, the residual gap (peak location stuck near the push end; max
  ~10 % drop), and the recommendation (a degrading lumped hinge — Hysteretic
  with a descending post-cap branch — or a flexibility-based shear-flexible
  element with degrading shear) are recorded here and in
  `docs/vecchio_emara_benchmark.md`.

#### P38 — Member end offsets & cardinal points: `-jntOffset` in the builder
Source: `docs/member_offsets.md` (the strategy record).

**What.** The parser already folds the SAP2000 cardinal point (insertion point)
and section centroid offset into lateral `FrameEndOffset.off_y_i/z_i/j/z_j`
values, but those lateral offsets reach **only** the Rhino export
(`rhino/geometry.py`) — the analysis builder consumes only the longitudinal
`end_i`/`end_j` (via stiff elastic links / `rigid_link_mpc`).  A frame drawn on
a non-centroid cardinal point (e.g. a top-of-slab beam) is therefore extruded at
the offset but **modelled at the reference line** in OpenSees: the drawn model
and the analysis model disagree, and the offset stiffness is missing.

**Decision.** Default the rigid offset to the native `-jntOffset` argument of
`geomTransf` — exact, no extra nodes/MPC/stiff beams, and verified against the
current OpenSees source as supported by `Linear`, `PDelta` **and**
`Corotational` in 2D and 3D (the old wiki's omission of 3D Corotational is
stale).  Keep the stiff-beam path as an opt-in fallback and guard
`rigid_link_mpc` (which silently breaks with diaphragms).  `-jntOffset` offsets
are **global**, so the lateral local offsets need a local→global rotation —
generalised as `local_to_global` / `global_to_local` in `model/geometry_core.py`
(a single spelling, with `_constraints._global_to_local` delegating to it).

**Outline steps.** 1) ✅ add `local_to_global` / `global_to_local` + a shared
`frame_end_offsets_global()` and unit-test the rotation; 2) ✅ emit
`-jntOffset` in `ElementMixin._add_beam_column` (default), verifying `eleLoad`
over the shortened flexible length `L` (pinned by
`test_jnt_offset_eleload_over_flexible_length`); 3) ✅ keep the offset-node
exclusion from diaphragm/BODY sweeps (storey-detection components and the
per-elevation fallback both skip `_off_i`/`_off_j` nodes); 4) ✅ guard
`rigid_link_mpc` to the `"mpc"` option (single spelling through
`_rigid_offset_method()`) and warn when it coexists with diaphragms/BODY; 5) ✅
extend the
`typings/openseespy` `geomTransf` stub for PDelta/Corotational; 6) ✅ thread the
same offsets through the GUI frame mesh and Rhino export; 7) ✅ scale the
`"beam"` fallback stiffness ≈1000× member stiffness (no hardcoded `2.0e14`);
8) ✅ close out the consumer register in `docs/parser_coverage.md`.

**Status.** ✅ complete — `-jntOffset` is the default (exact, no extra
nodes/MPC/stiff beams), with `"beam"` / `"mpc"` as guarded opt-in fallbacks, and
the drawn / analysed / exported geometry now agree.

#### P21 — Persist the fork pairing on the package combination path (P20 follow-up)

**DONE (2026-09-20)** — see *DONE (2026-09-20 — external combination sets +
typed variant metadata)* below.  All three outline steps landed:
`combination_case_meta()` is the single sense-rule owner,
`build_combination_results(..., return_meta=True)` returns the mapping,
`export_results()` hands it to `write_results(..., case_meta=...)`, and the
metadata grew `family` / `coords` so a 2ⁿ fork or an envelope pair is described
as precisely as a ± pair (a `+QE` / `-QE` marker cannot express either).

#### P27 — Analysis ▸ Run (GUI milestone 5 slice): agreed scope, and two refinements
Source: the 2026-09-28 planning session; `docs/load_cases_and_combinations.md`
(the specification); `docs/gui_roadmap.md` §9.6 (milestone 5).

**Agreed scope — four increments, each landing with its own tests.**

1. **I1 — a public in-memory archive assembler.**  `io.npz_writer.results_arrays()`
   returns the archive as a `{name: ndarray}` dict and `write_results_npz()` is now
   *that plus a save*, so a result can be viewed without being written.
   **Landed 2026-09-28** — see the DONE register.
2. **I2 — a Qt-free listing helper**: the model's analysable cases with their
   `{pattern: factor}` maps, the combinations with the cases they need, and the
   custom-case dict form (`{"ULT": {"Dead": 1.4, "Live": 1.6}}`).
   **Landed 2026-09-28** (`analysis/case_listing.py`) — see the DONE register.
3. **I3 — the dialog + worker + a result registered as a case view** through
   `ResultsRepository` (never a file path), with progress, cancel and log.
   **Landed 2026-09-28** — see the DONE register.  The dialog gained a
   **per-option load multiplier** (default `1.0` = the case as defined) as the
   refinement: ticking several cases runs several solves, each at its own factor.
4. **I4 — `File ▸ Save results`**, writing the currently displayed result.
   **Landed 2026-09-28** — see the DONE register.

**Static-linear only in this slice.**  Modal / spectrum / pushover stay greyed,
each naming its milestone: pushover is minutes-long and would make the slice
untestable in CI.

**Refinement 1 — preprocessing is a prerequisite for the moment.**
`run_linear_cases()` needs a preprocessed `MeshModel` *besides* the parsed
`SAPModelData`, so `Analysis ▸ Run` uses the store's preprocessed model when one
exists, and is otherwise greyed with a log line naming `Model ▸ Split` / `Mesh
areas`.  **Deferred:** auto-preprocessing on Run — running the default
Preprocessor when none exists, so the first analysis is one click rather than two
menu steps.  Deliberately not done now because a Run that silently preprocessed
would hide a topology change the user should see reported.

> **Resolved by P29 (2026-09-29).** The deferral is no longer live, and the
> tension it names is gone: with the workflow layer, preprocessing is an
> *explicit step in a recipe*, so a run cannot silently change topology — the
> topology change **is** a visible, editable step.  *Run* need not grow an
> auto-preprocess path; a recipe that wants one writes `mesh` as its first step.
> The `Analysis ▸ Run…` dialog remains for the single-shot case-set path.

**Refinement 2 — a run replaces, but every run stays writable.**
Re-running a case **replaces** the previous result in the view (the
preprocessing-view pattern: keyed by kind, so views never pile up).  The results
must nevertheless be writable to a **chosen** NPZ after each run — a path prompt
with a suggested file name, not one fixed output — so variants differing by a
small change can be kept side by side as documentation.

#### P29 — Workflow authoring (Phases A–B): steps, recipes, and the GUI Recipe panel
Source: `docs/workflow_authoring.md` (the design record); the 2026-09-29
planning session; `docs/gui_roadmap.md` §6 (the architecture it modifies).

**Status: ⚠️ Partial — Phases A and B landed 2026-09-29. Phases C and D are
planned.** See the phase table in `docs/workflow_authoring.md`.

**What.** The toolkit's analysis primitives are composed by the caller, and a
*script* composes them with Python control flow. That is code: it cannot be
inspected as a workflow, edited in a GUI, or diffed as a document — which is why
`local/…/admin_linear_v3.py` has to be read to be understood. P29 adds the
**declarative counterpart**: a *step* is a verb applied to a `Selection` with
parameters, and a *recipe* is an ordered list of them, saved as data.

**Landed (A).** The `fea_toolkit.workflow` package — `Step`, `Recipe`,
`StepSpec`/`ParamSpec`, the `STEP_SPECS` manifest, and four verbs (`mesh`,
`scale_sections`, `run_static`, `combine`). Recipes round-trip through dict and
JSON, and `to_python()` exports a runnable script. Two properties are asserted
by test rather than assumed: importing the manifest does **not** load OpenSees,
and a spec's parameters are the only ones its implementation may read.

**Landed (B).** The GUI Recipe panel (a view over a `Recipe`, its forms built
from `ParamSpec`), the `&Recipe` menu (Run / Open / Save / Export as Python /
Clear), and the **Model-menu presets** — *Split elements* and *Mesh areas* now
write the step they stand for and run the recipe, so one click still does what
it always did while the work became visible and editable. This **resolves P27's
refinement 1**: preprocessing is an explicit step in a recipe rather than
something *Run* might silently do.

**The two non-structural strategies (both wanted, deliberately independent).**
To make masonry non-structural while retaining its weight there are two routes:
`scale_sections` reduces the element's stiffness **in place** (the element stays,
so its loads and mass stay with it), and `mesh` with a `selection` leaves the
elements **out** entirely (their loads become edge loads on the supports, and
their mass must be injected explicitly). `scale_sections`' default
`attributes="auto"` scales the property each element kind actually uses —
`A/I33/I22/J` for a frame, `thickness` for a shell — because a shell wall in a
real SAP model usually has `A/I/J` left at zero, where a frame-shaped attribute
list silently changes nothing.

**Remaining — split into their own register items.**  Phases C, D and E are
tracked **separately**, because they are independent: each can be scheduled,
reviewed and delivered without the others.  **P30** covers the result verbs and
their views, **P31** covers authoring ergonomics, and **P32** reconciles
`generate_report` with `Recipe` (which needs the analysis verbs the report uses,
and is why it is not part of P30).

**Supersedes.** The `actions/` directory sketched in `docs/gui_roadmap.md` §6 —
one `QAction` handler per operation, which grows a menu per feature — is
replaced by a step registry and a pipeline panel. The "derived views (parent
reference plus a `Selection`)" follow-on recorded in `docs/gui_roadmap.md` §6.1
rule 11 is **this item**: a selection-scoped step is exactly that mechanism.

**Non-breaking by construction.** The layer is additive — no existing module's
behaviour changes, so `admin_linear_v3.py` runs unchanged. The only edits outside
the new package are in `gui/` (the panel, the menu, the preset wiring) and the
GUI tests that document the menu bar and a view's provenance.

#### P30 — Workflow Phase C: result verbs, and their views
Source: `docs/workflow_authoring.md` § *Roadmap* and § *Resolving the
`generate_report` duality*.

**Status: ✅ Complete** — the three model-check verbs (`check_connectivity`,
`check_self_weight`, `check_brace_buckling`) landed as `table` steps, a recipe's
solved cases and combinations now **register as result views** (both `cases`
verbs return the same in-memory archive, so one registration path serves a solve
and a reduction alike), and the `chart` verb plus the GUI's **first figure
view** and a **check-table view** landed.  The **capacity checks**
(`member_shear_capacity`, `wall_shear_check`, `hinge_length`) and the
**`mesh_checks` verb** landed, completing the check half of Phase C.  The four
remaining `plotting.report.*` charts — `storey_forces`, `pushover`, `modal`,
`csm` — landed 2026-10-11, each reading a preceding step's results (never
re-solving): `storey_forces` sums a case's frame end forces into global
per-level shear/moment via `sum_storey_forces` (`cut` mode), `modal` reuses
`io.report.modal_participation_df`, and `pushover` / `csm` plot the pushover
step's `all_out` dict.  Phase C is complete.

**What.** Phase A/B made the *model preparation* workflow explicit; Phase C makes
the **computed results** visible in the same way.  Three things:

1. **Result verbs.**  `check` — wrapping `capacity.*` (`wall_shear_check`,
   `member_shear_capacity`, `hinge_length`), `model.checks`
   (`check_model_connectivity`, `check_brace_buckling`,
   `check_self_weight_consistency`) and `mesh.checks` — and `chart` — wrapping
   `plotting.report.*` (`plot_storey_forces`, `plot_storey_displacements`,
   `plot_pushover_curves`, `plot_modal_participation`, `plot_csm_4panel`).  Each
   declares a `kind` the run loop already understands, plus two new ones:
   `table` and `figure`.  ✅ Landed so far: the three `model.checks` verbs, the
   `capacity.*` checks (`member_shear_capacity`, `wall_shear_check`,
   `hinge_length`), the `mesh_checks` verb (a `metric` choice over the
   `mesh.checks` trio), and all five `chart` kinds — `storey_displacements`,
   `storey_forces`, `pushover`, `modal` (via `io.report.modal_participation_df`)
   and `csm`.
2. **The views those need.**  ✅ The GUI's **first figure view** (an embedded
   Matplotlib canvas) and a **check-table view** (a read-only grid) both landed,
   as lazy pages of the central stacked area beside the 3-D viewport.
3. **Closing the two gaps Phase B left.**  ✅ `combine` gains a view, and a
   recipe's solved *cases* register as result views rather than only being
   reported in the log (`docs/gui.md` records the limitation).  Both fall out of
   one change: `combine` now returns the same in-memory archive `run_static`
   does, so the GUI's single registration path serves a solve and a reduction
   alike.  With the review's fix to `run_case_set`, the semantics honoured are:
   a **cancelled** case is neither a result nor a failure; a **failed** case is
   one that was attempted and did not solve.

**Not in this item.** Reconciling `generate_report(config)` with `Recipe` is
**P32**, not P30 — the overlap turns out to be the *analysis* verbs (modal,
response spectrum, pushover) that the report uses and P30 does not add; see
`docs/workflow_authoring.md` → *Resolving the `generate_report` duality*.

**Why it is separate from P29.**  P29 delivered the authoring surface for
operations whose output the GUI already knew how to draw (a model, a case view).
P30 is what makes *new kinds* of output drawable, and is independently
reviewable.

**Check-verb granularity (✅ landed as planned).**  The `capacity.*` checks
(`wall_shear_check`, `member_shear_capacity`, `hinge_length`) stay **one verb
each**: they take different arguments, so a single `check` verb with a `choices`
selector would lie about its parameter surface — the exact case
`workflow/verbs/checks.py` argues.  The `mesh.checks` trio (`aspect_ratios`,
`flatness`, `skew`) is the opposite case — identical input (`area_elements`,
`nodes`), differing only in the metric — so they became **one `mesh_checks`
verb** with a `metric` choice defaulting to `report`, wrapping
`mesh.checks.report` (all three metrics, their warnings and a `passed` verdict in
one `table`).  All four landed as `table` steps: `wall_shear_check` reports the
step's `Nxy` / `Ny` membrane resultants against the GB 50010 limits (a demand-free
"what-if" check), and `mesh_checks` declares `needs=("geometry",)`.

**Touches (anticipated).** `workflow/verbs/{check,chart}.py`,
`workflow/steps.py` (the new `TABLE`/`FIGURE` kinds),
`workflow/registry.py`, `gui/views/` (a figure panel and a table panel),
`report.py` and `tests/test_recipe.py` / `tests/test_gui_recipe.py`.

#### P32 — The report pipeline joins the vocabulary (modal / RS / pushover verbs)
Source: `docs/workflow_authoring.md` → *Resolving the `generate_report`
duality*; `docs/report_generation.md`.

**Status: ✅ Landed (2026-10-02)** — the three analysis verbs (`modal`,
`response_spectrum`, `pushover`), the precursor validation (Decision 0),
`generate_report` composing the registry, and the greyed GUI analysis actions
becoming presets all landed.

**What.** `generate_report(config)` is already a fixed, declarative pipeline, and
a `Recipe` is the same idea made editable.  They currently coexist, deliberately.
Reconciling them needs the verbs the report actually uses but the workflow layer
does not yet have:

1. **`modal`, `response_spectrum`, `pushover` verbs** — thin wrappers over
   `analysis.modal.run_modal_analysis`, `analysis.rs.run_response_spectrum_analysis`
   and `analysis.pushover.run_pushover_analysis`.  These also close a live gap in
   the GUI, where `Analysis ▸ Modal / Response spectrum / Pushover` are still
   greyed (milestone 5's remainder).
2. **`generate_report` composing the registry** rather than calling the analysis
   functions directly — so the report script and the GUI run the same verbs —
   while it keeps its own **storage** (the NPZ/HDF5 write) and **presentation**
   (the HTML/Quarto report) stages, which are *not* model operations and must not
   become verbs.
3. **`generate_report`'s public signature stays unchanged throughout.**
4. **The precursor chain is a `kind`/`needs` chain (Decision 0).**  `modal`
   produces the new `modal` kind; `response_spectrum` and `pushover` declare
   `needs=("model", "modal")` — so the report's modal → RS → pushover order is
   expressed as declared data, not as ad-hoc `StepContext` slots.  `run_recipe`
   validates the chain in order (see `docs/workflow_authoring.md` →
   *Precursors*).
5. **The greyed menu entries become presets (Decision 3).**  Each `Analysis ▸
   Modal / Response spectrum / Pushover` entry opens a small parameter dialog,
   writes the matching verb's step and runs the recipe — the `_add_preset`
   pattern Split/Mesh already use — so an analysis is a visible, editable,
   exportable step like any other.

**Why it is its own item, not part of P30.**  The report overlaps the recipe in
the *analysis* verbs, not in P30's `check`/`chart`.  It also changes a stable
public entry point, which is a different risk profile from "draw a result".

**Why the recipe alone is not the answer.**  The report's last three stages —
combination reduction, archive write, HTML render — are not model operations. An
adapter that forced them into step form would be a category error, which is why
the survey in `docs/workflow_authoring.md` points at a *blend*: verbs for the
analysis, report-only code for the storage and presentation.

**Touches (anticipated).** `workflow/verbs/{modal,response_spectrum,pushover}.py`,
`workflow/registry.py` and `workflow/steps.py` (the `modal` kind),
`workflow/recipe.py` (`run_recipe`'s precursor validation), `report.py`, and the
GUI's greyed analysis actions (now presets) once the verbs exist.

#### P33 — GUI ergonomics: the Step dialog, one Mesh entry, Show beams

Source: a review of the desktop GUI (2026-09-30); pairs with the workflow
layer's Phase D (P31) and Phase E (P32).

**Status: ✅ Landed** (2026-09-30).

**What.** Four connected ergonomics changes, all in the desktop GUI:

1. **The Recipe panel's "Step" inspector became a modal `StepDialog`**
   (`gui/views/step_dialog.py`), mirroring **Analysis ▸ Run…**: a `Selection`
   group (inline field + a `…` composer that opens `SelectionDialog`) and a
   `Parameters` group built from the verb's `StepSpec` (reusing `ConfigEditor`
   for a manifest-dict parameter).  The dock now holds only the step list and a
   one-line summary; double-click or **Edit step…** opens the dialog, and **Add**
   opens it pre-filled for the chosen verb.  A step's parameters are emitted
   only when they differ from their declared default.
2. **One `Model ▸ Mesh…` entry** replaced *Split elements* and *Mesh areas*: the
   dialog composes the `mesh` verb (split / create shells / split slabs at
   walls / scope) and OK appends and runs the recipe.  The non-interactive
   preset path survives as `MainWindow._mesh_preset` (tests, and the pattern
   P32's analysis presets will reuse).
3. **Toolbar reorganisation** — the top toolbar is *do* (`Open · Save results ·
   Run · Stop · Mesh…`); the right View toolbar is *see* (camera, display
   toggles, and the results controls `Deformed shape` + **Deform %**, `Force
   diagrams` + **Flags %** + `Force`, `Shells` opacity, `Shrink`).
4. **Show beams** — a `view.show_frames` toggle joins *Show nodes* and *Show
   shells*, hiding or showing the frame elements.

**Touches.** `gui/views/step_dialog.py`, `gui/views/recipe_panel.py`,
`gui/main_window.py`, and the GUI tests (`test_gui_recipe.py`,
`test_gui_preprocess.py`, `test_gui_views.py`, `test_gui_analysis.py`,
`test_gui_results.py`).

**Follow-up (2026-09-30).** Float-precision preservation — see the DONE
register ("StepDialog float precision").

#### P34 — Selection-scoped hide / isolate (dig into a model)

**Status: ✅ Landed** (routes A and B) — Hide selected / Isolate selected and the
node-scoped-view warnings all landed (commits `1b4a5e9`, `6581017`, `7b75540`).
**Deferred:** explicit node-hide (a lone joint) and per-view hide (decision (b)).

**What.** Select elements in the viewport and hide them — or isolate them (hide
everything else) — so a crowded model can be examined layer by layer, then
restored.  The natural pairing with the multi-selection work that just landed:
the selection is already a ``Selection`` (``MainWindow.current_selection()``),
so hide/show is a render-scope operation, not a new data model.

**Groundwork (already done).**  The machinery this item once assumed it would
have to build is in place: ``Selection`` carries ``exclude_element_ids`` (and
the other ``exclude_*`` fields), and ``Selection.resolve_connected()`` — the
**display** resolution that ``ModelViewer(selection=...)`` calls — honours them.
So "hide" is a selection *lens with exclusions*, resolved into ``(frames,
areas, nodes)`` before geometry is extracted.  No new renderer concept, and no
batched-visibility work in ``plotting/renderers/pyvista.py``.  Covered by
``tests/test_view_selection.py`` and ``tests/test_sections_selection.py``.

**Routes (A then B).**

1. **Hide / show selected (quick win).**  ``View ▸ Display ▸ Hide selected`` and
   ``Show all``.  Planned steps:
   - a ``_hidden_elem_ids`` set on ``MainWindow``, folded into the render
     selection by a ``_merge_hidden(view_selection)`` helper
     (``dataclasses.replace`` layers ``exclude_element_ids`` over any view
     lens), applied inside ``show_model`` so every render path honours it;
   - ``Hide selected`` folds ``current_selection()`` into the set and calls
     ``_refresh_display()`` — which already re-renders keeping the camera and the
     tree selection; ``Show all`` clears the set and re-renders;
   - the set resets when a new model is opened (``open_path`` /
     ``open_results``) or the topology is rebuilt (a ``mesh``/``split`` result),
     not on a view switch or a shrink/opacity refresh.

   Because the re-render goes through the existing selection lens, a deformed or
   force overlay drawn for the same view is already narrowed to the visible
   geometry — no per-overlay hide plumbing.
2. **Isolate selected (inverse) — done.**  ``View ▸ Display ▸ Isolate selected``
   (the "Hide unselected" inverse) *replaces* the hidden set with every drawable
   element id except the current selection, so only the selection (and its
   shared joints) remains.  ``Show all`` restores the full model.  The same
   ``_merge_hidden`` lens, node-orphaning and mesh/``open`` resets as route A
   apply.  ``MainWindow._all_element_ids`` enumerates the drawable ids from the
   displayed model, skipping inactive split/meshed parents so an id that is
   never drawn cannot leak into the hidden set.

**Decisions taken for route A.**
(a) Hide is element-scoped, and node-orphaning is automatic.  Hiding folds the
selected frame/area ids into ``exclude_element_ids`` only — never
``exclude_node_ids``.  ``Selection.resolve_connected()`` already returns the
drawn node set as the joints of the elements shown, so a node referenced only
by hidden elements drops out, while a shared node (a column base on a hidden
slab's corner) stays.  ``exclude_node_ids`` is deliberately unused: setting it
flips ``resolve_connected`` into joint-expansion mode and would reintroduce a
hidden element through any shared end/corner node.  Explicit node-hide (a lone
joint) is deferred — a v1 no-op when the selection has no frame/area ids — and
a node-scoped derived view's expansion does not consult ``exclude_element_ids``,
so hiding a member inside one is a known, pre-existing limitation.
(b) The hidden set is **global per model** — it survives Unprocessed/Processed
view switches and shrink/opacity refreshes, and resets when a new file is
opened (``open_path`` / ``open_results``) or the topology is rebuilt (a
``mesh``/``split`` result), because re-id'd sub-elements would otherwise
partially reappear.  Per-view hide is a later option.
(c) Overlay respect is **free**: deformed/force overlays and the highlight all
read the lens-filtered ``_frames``/``_shells``/``_nodes``, so a hidden element
cannot be drawn in them — P30 is no longer a gate.  Caveat: re-rendering resets
an active results overlay (``show_model`` → ``_reset_results_overlay``), so hide
drops the deformed/force view and it is re-applied afterward.
(d) Frame/area ids can collide, so hide is **type-qualified**.  SAP2000 reuses
object labels across element types — the Admin Building has 320 areas whose id
collides with a frame — so a bare ``exclude_element_ids`` entry would hide (or
fail to hide) *both*.  ``Selection._match_id`` now accepts a type-qualified id
(``"Frame:1"`` / ``"Area:2"``) alongside the bare form, and the GUI stores the
hidden set as qualified refs (``_all_element_ids`` / ``_selected_element_refs``)
so a frame and an area that share a label are hidden and isolated independently.

**Touches.** `gui/main_window.py` (the hide set + three menu actions) and
`model/selection.py` (`_match_id` gains a type-qualified id form).  No change
to `plotting/renderers/pyvista.py` or `plotting/viewer.py` for routes A/B;
`gui/views/selection_dialog.py` only if hide is ever exposed as a step.

#### P36 — Shell (area) result display in the GUI

Source: the 2026-10-02 planning session (post-review); completes milestone 5's
static-linear slice and pairs with the NPZ shell-force storage already landed.

**Status: ✅ Landed (2026-10-12)** — the four seams below are in place:
per-case ``shell_*`` schema arrays, the repository accessor pair, the in-memory
collection, and the renderer + GUI overlay.

**What.** Draw per-shell scalar fields (stress/force resultants — ``Nx``, ``Ny``,
``Nxy``, ``Mx``, ``My``, ``Mxy``) as a colour overlay on area elements, the
shell counterpart of the frame force-flag diagram.  The heavy lifting is already
done: ``opensees/_runner_static.py::extract_static_shell_forces`` extracts the
resultants, ``io/npz_writer.py`` persists them, and ``plotting`` has shell
stress/damage-map precedent to reuse.  What is missing:

1. **Repository seam.** ``ResultsRepository.shell_forces(case)`` +
   ``has_shell_forces(case)``, mirroring ``element_forces`` / ``has_forces``.
2. **Per-case collection.** ``analysis/linear.py::run_static_cases`` /
   ``run_case_set`` collect only ``nodal_displacements`` and ``element_forces``;
   shell forces are not on the in-memory path.  Thread
   ``extract_static_shell_forces`` through per case, and grow the static schema
   with per-case ``shell_*`` arrays (today shell forces are one global
   ``shell_forces/*`` block, not per case).
3. **Renderer.** A per-shell scalar-field overlay in
   ``plotting/renderers/pyvista.py``, reusing the existing shell result-math; no
   new dependencies.
4. **GUI.** A shell-result quantity selector and a "Show shell results" toggle
   beside the Deform / Flags controls.

**Touches (anticipated).** ``io/results_repository.py``,
``io/results_schema.py``, ``io/npz_writer.py``, ``analysis/linear.py``,
``plotting/renderers/pyvista.py``, ``plotting/viewer.py``,
``gui/main_window.py`` and their tests.

**Landed.** `ResultsRepository.shell_forces(case)` / `has_shell_forces(case)`
mirror `element_forces` / `has_forces`; `STATIC_SHELL_ARRAYS` /
`STATIC_SHELL_COMPONENT_ARRAYS` grow the static schema with the per-case
`shell_*` block; `analysis/linear.run_static_cases` threads
`extract_static_shell_forces` through per case and `npz_writer._collect_static`
writes it; `ModelViewer.overlay_shell_forces` +
`PyVistaRenderer.render_shell_scalar_field` draw the diverging colour overlay
(reusing `_flag_rgb`), and `gui/main_window.py` adds the **Shell results**
toggle + ``SHELL_FORCE_QUANTITY_LABELS`` selector (display setting
``shell_quantity``).  Covered by `tests/test_results_repository.py`,
`tests/test_npz_writer.py`, `tests/test_workflows.py::TestShellSubdivision`,
`tests/test_renderers_pyvista.py::TestRenderShellScalarField`,
`tests/test_gui_results.py::TestShellResults` and `tests/test_gui_settings.py`.

#### P37 — Wire the missing-mass correction into the response-spectrum path

Source: the 2026-10-02 review (README §4 "Advanced Analyses"); pairs with P32's
`response_spectrum` verb.

**Status: ✅ Landed (2026-10-02)** — `config["missing_mass"]` (opt-in) adds the
`spectrum.cqc_base_shear` rigid / missing-mass correction to the RS result,
without changing the default output.

**What.** `opensees/_runner_rs.py::AnalysisBuilder.run_response_spectrum_analysis`
now appends a ``missing_mass`` block (``base_shear_missing_mass``,
``base_shear_rigid_cutoff``, ``base_shear_total``, ``participation_ratio``,
``residual_mass``, ``captured_mass``, ``total_mass``) computed by
``spectrum.cqc_base_shear`` from the effective modal masses, when
``config["missing_mass"]`` is set.  It is additive — the per-element CQC keys
are untouched — and gated off by default so existing outputs are unchanged.
Covered by ``tests/test_workflows.py::TestResponseSpectrumWorkflow``.

**Touches.** `opensees/_runner_rs.py`, `tests/test_workflows.py`.

#### P9 — Linting Phase 3 triage
Source: `docs/archive/linting_fix_plan.md` (status updates 2026-08-21 / 2026-09-17).

**Status: ✅ Resolved 2026-10-11.**  Fresh `npx pyright src/` baseline
(308 errors / 890 warnings / 157 files) recorded in `docs/archive/linting_fix_plan.md`;
no new real bugs (the one `reportUndefinedVariable` is a `chart.py` false
positive, the `reportMissingImports` are the C-extension / optional-GUI deps),
and the remainder accepted as known-benign (`.clinerules` §11).  Only the
`pd.Series.to_numpy()` convention remains tracked (step 3 below).

**What.** Phase 1 real bugs are fixed.  **The Phase 2 `pyrightconfig.json` is
committed** (added 2026-08-02 in `2a0063d`, refined the same day in `8754551`);
this register's earlier "was never committed" note was incorrect and is
superseded — see the 2026-09-17 status update in `docs/archive/linting_fix_plan.md`.
The committed rule set is exactly the Phase 2 strategy
(`src/fea_toolkit/rhino` excluded; `reportOptional*` /
`reportAttributeAccessIssue` → `warning`), so **Phase 2 is complete** and the
item reduces to the Phase 3 triage.  The ~219 errors / 109 warnings are
overwhelmingly Phase 3 typing noise (pandas/pyvista overloads,
`Optional`-access) — the benign categories in `.clinerules` §11 — and are a
**stale baseline** (2026-08-21, pre-dating the post-P2 / runner splits), so
re-run `python -m pyright src/` before triaging.

**Outline steps.**
1. ~~Optionally commit `pyrightconfig.json` (exclude Rhino host-only modules;
   relax `reportOptional*` rules)~~ — **DONE (2026-08-02)**: committed with
   exactly that content.
2. Fresh per-file triage of the Phase 3 count, starting with the top-3 files
   by error count post-P2-split (the original top-3 `model/geometry.py` →
   `plotting/viz.py` → `opensees/analysis_builder.py` are now thin facades —
   ≈80/136/≈480 lines — and the errors now live in
   `geometry_core/frames/mesh`, `viz_*`, and the `_runner_*` modules).
3. Prefer a project-wide `pd.Series.to_numpy()` convention over scattered
   casts (§11.2).

## DONE (2026-10-14 — Quick Win #2: decide-and-close items)

> Decisions recorded 2026-10-14; no code changes.

#### P17 — Bilinearizer negative-ordinate contract (revisit)

**Decided 2026-10-14 — option (a).**  The non-negative input stays a
documented caller obligation (the current state); `docs/csm_bilinearization.md`
and the test already describe it.  No code change.

Source: `docs/csm_bilinearization.md` § *Edge Cases*;
`tests/test_csm.py::TestBilinearization::test_noisy_curve_with_negative_sa`.

**What.** The four bilinearizers document `S_a_arr` as **non-negative**
(`Args` in `model/csm.py`) and do not screen negatives themselves.  The only
production caller, `compute_performance_point()`, folds a -X/-Y push with
`np.abs()` and masks ordinates below `-1e-12` before dispatch, so **live CSM
results are unaffected** — the open question is whether the *methods* should
tolerate negative ordinates, or whether the non-negative input stays a
documented caller obligation.

**Evidence (measured 2026-09-17).** Bilinear+hardening curve
(`S_d = linspace(0, 0.08, 41)`, knee at 0.02) carrying one sentinel negative
ordinate `S_a[3] = -5.0` at `S_d = 0.006`, passed **raw**:
1. `bilinearize_stiffness_change` → `(0.006, -5.0)`: the negative sample wins
   criterion A (secant `-833 < 0.5 * K_init`) and is adopted **verbatim as the
   yield point**, i.e. a negative yield acceleration.
2. `bilinearize_composite` → `(0.008, 40.0)` — positive only because the 10 %
   clamp re-interpolates just past the negative sample.
3. `bilinearize_equal_energy` → `(0.08, 130.0)` and `bilinearize_rc` →
   `(0.0195, 97.4)` — positive, but their area integrals silently include the
   negative ordinate (slightly biased `A_cap`).

So a raw negative ordinate yields *inconsistent* results across the four
methods rather than a clean error.

**Options.** (a) **Keep the contract caller-side** (current state): the `Args`
precondition stands and docs/test describe it — wording already updated in
`docs/csm_bilinearization.md` and the test docstring.  (b) **Make the methods
negative-tolerant**: skip `S_a <= 0` samples in the stiffness-change
criterion A/B scan and mask negatives before the area integrals, which makes
the former docs claim ("negative values skipped") true and lets the test feed
`S_a` unfiltered.

**Next step.** None — resolved as option (a): the non-negative input stays a
documented caller obligation (no code change).  Option (b) — add the
skip/mask in `src/fea_toolkit/model/csm.py`, flip
`test_noisy_curve_with_negative_sa` to pass raw `S_a` and drop its
out-of-contract guard, then re-run the CSM suite — remains the fallback if
the caller-side contract is ever abandoned.


#### P15 — Docs toolchain: MkDocs 2.0 / ProperDocs decision

**Decided 2026-10-14 — stay pinned on MkDocs 1.x.**  The advisory notices are
already suppressed in CI and documented for local builds; revisit only when a
docs-package bump is forced or MkDocs 1.x becomes unmaintained.

Source: `mkdocs.yml` header comment; `.github/workflows/docs.yml`.

**What.** The docs site builds from a pinned MkDocs 1.x toolchain
(`mkdocs==1.6.1`, `mkdocs-material==9.7.7`, `mkdocstrings[python]==1.0.7`,
`mkdocstrings-python==2.0.9`, `mkdocs-gen-files==0.6.1`,
`pymdown-extensions==12.2`).  Two independent
packages now print advisory "MkDocs 2.0" notices at build start (neither is
strict-failing):
- `mkdocs-gen-files` via its `properdocs` dependency → silenced with
  `DISABLE_MKDOCS_2_WARNING=true`.
- the `mkdocs-material` theme → silenced with `NO_MKDOCS_2_WARNING=true`.
Both are suppressed in CI and documented for local builds; the exact pins keep
the build reproducible, so no action is needed today.

**Decision (2026-10-14) — stay pinned on MkDocs 1.x.**  Revisit only when a
docs-package bump is forced or MkDocs 1.x becomes unmaintained.  At that point
the fallback options are: (a) stay pinned on 1.x; (b) migrate to *ProperDocs*
(`properdocs build` — a drop-in 1.x continuation that `mkdocs-gen-files`
already depends on); (c) follow `mkdocs-material`'s 2.0 guidance
(https://squidfunk.github.io/mkdocs-material/blog/2026/02/18/mkdocs-2.0/).


#### P26 — OpenSees recorder-based result ingest (the escape hatch for large / time-history runs)

**Closed 2026-10-14 — contingency, no action now.**  Revisit only when a run is
dominated by extraction rather than solving, or a time-history model's per-step
results no longer fit comfortably in memory.

Source: `docs/dev_notes.md` → *Reading results out of OpenSees — the query API,
and the recorder escape hatch*; `docs/load_cases_and_combinations.md` → *Results:
in memory first*.

**What.** Results are read through OpenSees' query API (`nodeDisp`,
`nodeReaction`, `eleResponse`, `nodeEigenvector`) and the toolkit writes them
itself.  Exactly one file-recorder use exists — the RS element-force path
(`extraction="recorder"`) — and there it was *measured* to lose on wall time
(0.72 s vs 0.09–0.47 s for 1263 elements × 20 modes) while winning on call count.
So the query API is the default everywhere, and a recorder path is a
**contingency, not an upgrade**.

**Why the door stays open.** Extraction is linear in elements × steps, and its
results accumulate in Python containers before the toolkit writes them, so
per-step element forces are O(steps × elements) resident.  An OpenSees recorder
writes incrementally *during* the analysis and keeps nothing resident — which is
what matters for (a) very large element counts once the solver is fast, and (b)
time-history with many steps.

**Constraint (decided 2026-09-28 — applies to work that starts before this).**
A recorder-based ingest must be a second **producer** for the existing seam, never
a second seam: it normalises into the same per-case payload dict, reaches
consumers only through `ResultsRepository` (or the writers), and lives in
`opensees/` — no recorder-file parsing in `io/`, `plotting/` or `gui/`.  In
particular, build the GUI's result views against `ResultsRepository` so this stays
an implementation detail.

**Trigger.** Revisit when a run is dominated by extraction rather than solving, or
when a time-history model's per-step results no longer fit comfortably in memory.


## DONE (2026-09-30 — Inspector shows an element's section, material and groups)

The Inspector described only the selected entity's *own* fields — a frame's
connectivity and flags — with nothing about its assignment.  Clicking an element
now also reports, in `gui/views/property_inspector.py`:

* **Section** — the assigned section as ``name (shape)`` (``UB300 (I/Wide Flange)``).
* **Material** — that section's material as ``name (type)`` (``Steel``), the type
  dropped when it merely repeats the name.
* **Groups** — the groups the element belongs to, comma-joined (nodes too).

The lookup lives in `model/element_context.py` (Qt-free, mirroring
`model/supports.py`), keyed through `frame_assignments` / `area_assignments` →
`sections` → `materials`, with a **parent-id fallback** so a split child still
resolves its parent's section.  Rows with nothing to say are omitted, and a
results archive adds none.

**Group lookup decision — scan, not a reverse index.**  `groups_of()` does a
linear scan of the forward `Group.objects` list (O(total group-object
references)).  We deliberately did **not** build a reverse (member → groups)
index at parse time, because `Group.objects` is **mutated after parsing** (area
meshing appends child references — `tests/test_rhino.py` pins that), so a cached
index would silently go stale.  For a once-per-click inspector the scan is a few
milliseconds even at hundreds of thousands of members — not a hot path.  If it
ever matters, the intended future shape is a reverse index built in
`PropertyInspector.set_source_model()` (which receives the stable raw source),
not in the parser.

**Validation.** `tests/test_element_context.py` (Qt-free) covers the resolution,
the parent fallback, the reference space and the empty/archive cases;
`tests/test_gui_views.py::TestElementContext` wires it through the real
Inspector table (CI `gui-test` job).

## DONE (2026-09-30 — Multi-selection: modifier clicks, a rubber-band marquee, and Select mode)

The viewport selected **one** entity per click, with no way to accumulate a
selection, rubber-band a region, or hand the result to a workflow step.  This
lands the whole multi-selection story — the modeless modifier route and the
explicit Select / Orbit mode, the two approaches the interaction discussion
sketched — plus the bridge from a visual selection back to a ``Selection``:

* `model/selection.py` — a dedicated ``node_ids`` / ``exclude_node_ids`` field
  (grammar key ``node``), decoupled from ``element_ids`` so a joint can be named
  without colliding with a frame/area id.  ``to_string`` / ``from_string``
  round-trip it; ``filter_model`` and the display resolution honour it.
* `gui/controllers/interaction.py` — the ``InteractionPolicy`` grows
  ``add_modifier`` / ``toggle_modifier`` / ``marquee_modifier`` / ``select_mode``
  (plus a ``select_orbit`` preset); ``ClickGesture`` records the modifiers held
  and answers ``marquee_wanted``.
* `gui/controllers/marquee.py` — Qt/VTK-free screen-space geometry predicates
  (``point_in_rect`` / ``segment_hits_rect`` / ``polygon_hits_rect``) that turn a
  drag rectangle into the entities it touches.
* `gui/views/interactor.py` / `gui/views/qt_mouse.py` — ``PickResult`` carries
  the click's modifiers; a marquee drag fires ``on_marquee``, and the Qt filter
  **consumes** a marquee-owned gesture so the camera cannot orbit while the
  rubber band runs.
* `gui/main_window.py` — the tree is ``ExtendedSelection``; Shift/Ctrl-click add
  / toggle rows; a marquee (Alt/Opt-drag, or any drag in Select mode) selects many
  by projecting geometry to screen space (left-to-right = window, right-to-left =
  crossing); ``current_selection()`` collapses the
  visual selection into a ``Selection``.  ``View ▸ Select mode`` swaps the
  interactor style (`render_backend.make_select_style`).

**Validation.** Qt-free unit tests cover the policy / gesture / marquee
predicates and the ``node_ids`` semantics; a pyvista test pins the marquee
projection against a real off-screen render; the GUI bridge tests run on the CI
``gui-test`` job.  ``ruff`` and ``py_compile`` clean.

**Known limits.** A marquee replaces the selection (add/toggle are click-level),
and no rubber-band rectangle is drawn during the drag yet.  The ``Selection``
collapse is best-effort where a frame id collides with an area id (the same
ambiguity the expression grammar has).

## DONE (2026-09-30 — StepDialog float precision: high-precision parameters survive an unrelated edit)

The Step dialog's float editor rounded a parameter to six decimals, so opening
and accepting a step (e.g. toggling only the **Optional** flag) silently rewrote
a high-precision value such as `factor=0.123456789012345` to `0.123457`.  The
`ConfigEditor` already avoided this with `setDecimals(12)`; `StepDialog` now
matches it, and preserves the original value for the lossless round-trip recipes
promise (`docs/workflow_authoring.md`):

* `gui/views/step_dialog.py` — the float `QDoubleSpinBox` uses `setDecimals(12)`;
  `_build_params_group` records each parameter's seeded value (`_originals`) and
  what the spin box holds after its display rounding (`_seeded`), and
  `_param_value` returns the original value verbatim when the field is untouched,
  so an unrelated edit cannot drop decimal places.
* `tests/test_gui_recipe.py` — `TestStepDialog::test_float_precision_survives_an_unrelated_edit`
  opens a `scale_sections` step at `factor=0.123456789012345`, toggles only the
  optional flag, and asserts the factor round-trips exactly.

**Validation.** `py_compile` and `ruff check` clean; the new test is collected
under `needs_gui` (skipped locally where no Qt binding is installed — it runs on
the CI `gui-test` job).

## DONE (2026-09-29 — Eurocode 8 spectra: EN 1998-1 acceleration and displacement)

`ResponseSpectrum` gains the project's third code path for seismic demand,
alongside GB 50011 and IEC 62271-207:

* **`from_eurocode8()`** — the EC8 acceleration spectrum from a reference peak
  ground acceleration `a_gR` and a ground type (`a_g = γ_I · a_gR`, EN 1998-1
  §2.1(4)).  It returns the **design** spectrum by default (§3.2.2.5, Eqs
  3.13–3.16, with the behaviour factor `q`) and the **elastic** spectrum with
  `elastic=True` (§3.2.2.2 horizontal, §3.2.2.3 vertical); Type 1 or Type 2,
  damping correction `η`, and the vertical component.
* **`from_eurocode8_displacement()`** — the elastic displacement spectrum
  `S_De(T) = S_e(T)·(T/2π)²` (§3.2.2.4, Eq. 3.6), in which `q` does not enter.
  Its ordinates are displacements, kept on the `Sa` field with a `code` ending
  `-Displacement`, so unit consistency remains the caller's responsibility
  (`.clinerules` §4.6).

The parameter sets (`_ec8_params`) carry both spectrum types plus the vertical
set, and `_ec8_sample_grid` places a sample at each branch period (`T_B`, `T_C`,
`T_D`) so a sampled spectrum reproduces the code's breakpoints rather than
straddling them.

README §6 is now **Seismic Spectra** and names all four builders (`from_gb50011`,
`from_eurocode8`, `from_eurocode8_displacement`, `from_iec62271`) plus
`from_arrays` for a user-supplied table.

**Tests.** 19 new cases in `TestEurocode8` — both spectrum types, the ground-type
parameter tables and the vertical set, each branch, the 2/3 intercept and β's
lower bound, γ_I / q / η scaling, the vertical component's
average-parameters-plus-3.0 rule and its independence from `ground_type`, the
factories' sampling and code labels, and invalid-input rejection.
`tests/test_spectrum.py`: 66 passed.

## DONE (2026-09-28 — P28: the self-weight audit counts vertical shells)

`model/checks.py::check_self_weight_consistency()` computed the *expected* shell
self-weight with a **shoelace area on x/y only**, so a **vertical** panel
projected to approximately nothing and every wall dropped out of the total.  A
correct model therefore reported a false self-weight inconsistency.

**Found from the model, not the code.**  Running `model.review --self-weight` on
the Admin Building printed `Shear Wall 0.0` and `brick wall 0.0` while
`concrete slabs` showed exactly the XY-projected figure — and the "expected"
total was 21.7 % below the base reaction the solve actually produced.

**The application path was right, which proved the audit was wrong.**
`opensees/_loads.py` uses `polygon_area_3d(pts) × thickness × unit_weight`,
which is orientation-independent.  An independent sum — frames `Σ A·ρ·L =
21 339.7` + shells `Σ polygon_area_3d·t·ρ = 30 478.8` = **51 818.459** — matched
the solve's summed base reaction **to the digit**.

**Fix.**  `check_self_weight_consistency` now uses the same `polygon_area_3d`
helper (function-local import, alongside the existing `ShellSection` one), so
the audit and the load application cannot disagree about what a panel weighs.
On the Admin Building the reported expected weight moves

| section | before | after |
|---|---|---|
| `Shear Wall` | 0.0 | 5 033.1 |
| `brick wall` | 0.0 | 5 906.0 |
| `concrete slabs` | 19 229.1 | 19 229.1 (unchanged) |
| **Total** | **40 568.8** | **51 507.8** |

and on the `… unfixed` variant the total is exactly **51 818.5** — the value the
solve's reaction confirms.  (The two differ because they are different models;
the "fixed" one adds `engbrick` and different sections.)

**Test.**  `tests/test_review.py::TestSelfWeight::test_a_vertical_panel_weighs_its_full_area`
adds a hand-computed vertical wall (2 m × 3 m × 0.2 m × 25 kN/m³ = 30 kN) beside
a horizontal slab (4 m² × 0.1 × 25 = 10 kN): the wall would have weighed 0
before, the slab is unchanged.

## DONE (2026-09-28 — Analysis ▸ Run lands in the GUI: solve, view, save; no archive needed)

P27 increments **I2–I4** — the static-linear slice of GUI milestone 5 — with the
real acceptance target met: run a case on the Admin Building and see it, without
ever writing an NPZ.

**I2 — a Qt-free listing helper.**  New `analysis/case_listing.py`: the model's
analysable static cases as `{case: {pattern: factor}}` (`list_static_cases`), the
combinations with the load cases each needs (`list_combinations`, expanded
through `build_combo_tree`), and the pattern names a hand-authored case may name
(`list_patterns`).  The auto-detect and zero-load filter **moved here** from
`run_linear_cases`, which now calls `list_static_cases` — so the dialog offers
exactly what the runner would solve, with no second, drifting copy.

**The static half of `run_linear_cases` is now its own function.**
`run_static_cases(mesh, cases, *, config, raw_out, should_cancel, on_progress)`
runs *only* static cases — no response-spectrum or modal pass — with cooperative
cancellation polled between cases and a per-case progress hook.
`run_linear_cases` delegates to it and keeps the RS/modal work.

**I3 — the dialog + worker + an in-memory case view.**  `analysis.run_case_set()`
is the whole run Qt-free: solve with `run_static_cases`, reduce the requested
combinations with `build_combination_results`, assemble with `results_arrays`,
and report `{arrays, cases, failed, unreduced, cancelled}`.  **Nothing is
written** — the dict goes straight to `NpzResultsRepository`, so the result is
viewable with no file.  A combination whose leaf cases did not all solve is
*not* reduced (an envelope over a missing case would be quietly wrong); it is
reported in `unreduced` instead.

`gui/views/analysis_dialog.py` is the thin view over that listing: the model's
static cases and combinations, a **per-option load multiplier** (default `1.0` =
the case as defined — the user's refinement), and a custom-case author (`name` +
per-pattern factors, i.e. the `{"ULT": {"Dead": 1.4, "Live": 1.6}}` form).  A
combination needing a case this slice cannot run is greyed with the reason.
`MainWindow.run_analysis()` is the dialog-free entry point; the worker carries a
new `TaskWorker.progress` signal, and each solved case is registered as a
`results:<case>` view — re-running a case replaces it, a new one is added beside
it (refinement 2).

**Refinement 1 — preprocessing is a prerequisite, never silent.**  `ModelStore`
gained `preprocessed()` / `set_preprocessed()`; the GUI records the mesh a
`Model ▸ Split` / `Mesh areas` run produced, and `Analysis ▸ Run` is greyed with
a tooltip naming that step until one exists.  Auto-preprocessing on Run stays
deferred, deliberately.

**I4 — `File ▸ Save results…`.**  `io.npz_writer.save_results_arrays(path,
arrays)` is the write half of the in-memory seam, and `write_results_npz` now
ends in it, so both paths share one save implementation.  The action prompts for
a path with a suggested name, so variants that differ by a small change can be
kept side by side.

**Two latent bugs the acceptance run found — both now fixed, both pre-existing.**
The Admin Building run is what the plan asked for, and it failed twice before it
worked; both failures were real, and neither was in the new code:

1. **The builder did not follow the mesh.**  `AnalysisBuilder` builds shell
   elements only when its own config says `create_shells` — it does not infer
   them from the `MeshModel` — so a run over a preprocessed shell model was
   built **with every wall and slab missing**: a mechanism, and the
   ``matrix singular U(i,i) = 0`` failure the first attempt hit.
   `run_static_cases` now derives it: ``create_shells`` is set from
   `MeshModel.area_element_types`, which the Preprocessor populates only when it
   creates shells.  `loads_only_area_ids` cannot determine this — it is empty
   for a plain ``create_shells=False`` run even though every area is then
   loads-only, so reading it made a split-only mesh look meshed (a caller's
   explicit setting still wins).
2. **`int(node_id)` on a meshed model.**  `io/npz_writer._collect_static` wrote
   the nodal-displacement arrays by sorting the displacement dict
   numerically — so a meshed model, whose derived node ids are labels like
   ``"5_af_0_1"``, raised ``ValueError: invalid literal for int()``.  The
   arrays must be written in the **geometry's** node order (they are read
   index-wise against ``node_tag`` / ``node_sap_id``), and a producer may key
   displacement by node **id** (``run_static_analysis``) or by integer **tag**
   (hand-built payloads), so both now resolve.

**Acceptance.**  `Admin_0.7E_short term unfixed.s2k` → `preprocess_model`
(`split_elements` + `create_shells`) → `run_case_set` on the model's own
**`Self weight`** case: it converges with **no base-restraint patching** — the
`.s2k` already pins all 90 base nodes as `(1,1,1,0,0,0)` — with real
displacements (max |dz| ≈ 6.3 mm over 1028 nodes), 849 frames and 1009 shells in
the archive, served through `NpzResultsRepository` — and **no NPZ written**.

Three corrections to the first write-up of this entry, kept visible because each
was easy to get wrong:

* **The local `admin_report.py` applies `fix_base_restraints(md)` before
  preprocessing — it is not needed.**  It adds no restraint; it only upgrades 17
  *shell-only* base nodes from pinned `(1,1,1,0,0,0)` to rotationally fixed
  `(1,1,1,1,1,1)`.  The run converges with them pinned.  The GUI deliberately
  does **not** mutate the model this way, and does not need to.
* **`admin_report.py` runs `pattern_scales={"DEAD": 1.0}`, but in *this* model
  `DEAD` is an empty pattern.**  The raw table is
  `LoadPat=DEAD … SelfWtMult=0` with no loads assigned to it; the gravity load
  lives in the pattern named `Self weight` (`SelfWtMult=1`).  The intent was
  `Self weight` = member self-weight and `DEAD` = **superimposed** dead load —
  but the file contains **no frame or joint load table at all** (69 tables; the
  only load table is `AREA LOADS - UNIFORM`, carrying the `LL` panel loads), so
  the SDL loads are absent from the export, not dropped by the parser.  A `DEAD`
  run therefore converges on **zero** load (summed base reaction `Fz = 0.000`,
  max |dz| = 0) — a trivial solve, not the gravity case.  The figures above come
  from a real `Self weight` run.
* **Self-weight is applied per pattern from its own `SelfWtMult`, as
  volume × unit weight — verified numerically.**  An independent sum over the
  model gives frames `Σ A·ρ·L = 21 339.7` + shells `Σ polygon_area_3d·t·ρ =
  30 478.8` = **51 818.459**, which is *exactly* the `Self weight` base reaction
  the solve reports.  `_loads.py` gates it on `abs(self_weight_factor) > 1e-12`
  (line ~533), with no name-based fallback — a pattern called `DEAD` gets no
  self-weight unless its `SelfWtMult` is non-zero, which is what SAP2000 does
  and what this model's raw table says.
* **"Unfixed" in the file names refers to the `brick` material, not to
  restraints** — `Admin_0.7E_short term unfixed.s2k` has `brick`
  (`Type=Other`); the "fixed" variant adds `engbrick`.  Nothing to do with base
  constraints.

**A separate defect found while verifying the above (not fixed here).**
`model/checks.py::check_self_weight_consistency` computes the *expected* shell
self-weight with an **XY shoelace** area, so a vertical wall projects to
approximately nothing: it reports `40 568.8` for this model where the correct
total is `51 818.5` — a **−21.7 % false "inconsistency"** on a model that is
actually consistent.  The *application* path (`_loads.py`) uses
`polygon_area_3d` and is right, as the exact match above shows.  The check was
fixed with that same helper — **P28**, see the DONE register above.

**Tests.**  Qt-free: `tests/test_case_listing.py` (listing + `run_static_cases`)
and `tests/test_run_case_set.py` (the in-memory archive, combination reduction,
cancellation), plus two `save_results_arrays` round-trips in
`tests/test_npz_writer.py`.  Qt (`needs_gui`): `tests/test_gui_analysis.py` — the
enablement gate, a run registering a case view **with no NPZ anywhere**, a
combination's own view, the save round-trip, and the dialog's factor semantics.
`tests/test_gui_app.py` moved its placeholder assertion to a still-greyed
action.  Full suite green in `venv_opensees` (3.12): 167 GUI tests, and the rest
of the suite alongside.

**Docs.**  `docs/gui.md` (*Running an analysis*, menu/toolbar tables, what is
still missing), `docs/gui_roadmap.md` §9.6 (milestone 5 → ⚠️ partial, static
slice landed), `docs/load_cases_and_combinations.md` (*The GUI is the consumer*).

No work is planned before then.

## DONE (2026-09-28 — docs: the pattern → case → combination chain as an analysis input)

New page `docs/load_cases_and_combinations.md` (categories `model-features` +
`core-pipeline`) fills the gap between `docs/load_combinations.md` — the
combination *engine* — and the analysis layer: **which** tier of SAP2000's load
model actually drives a solve, and the two routes to combined results.  Writing
it down first was the point: it is the specification for the Analysis-menu slice
that comes next, and it settles a design question that would otherwise be
decided implicitly by the first UI that ships.

Three things it records:

- **A case drives one solve.**  `run_static_analysis(pattern_scales=…)` rebuilds
  the domain with *only* those patterns active, each factored per load family —
  so `{"Dead": 1.4, "Live": 1.6}` is a single factored *ultimate* case, not two
  runs combined afterwards.  The pattern map comes from the model
  (`patterns_from_case()`, which reads the case's `LOAD ASSIGNMENTS` block), from
  code (`linear_cfg={"cases": [{"ULT": {…}}]}`), or as one pattern on its own.
- **Two routes to combined results — and only one survives nonlinearity.**  For a
  linear analysis a factored case and a post-hoc reduction are numerically
  identical (superposition), which is exactly what makes route B cheap: one set
  of case results feeds any number of combinations.  Once the analysis is
  nonlinear (P-Delta, nonlinear materials, staged construction) route B is
  **invalid** and the factored patterns must be applied together.  That asymmetry
  is why SAP separates a load case from a load combination, and the same
  three-tier split appears across FEA (NASTRAN `LOAD`/`SUBCASE`, Abaqus step,
  ANSYS load step `FACT`, OpenSees `pattern` + constant time series).
- **Results are in-memory first.**  A case payload is a plain dict and
  `NpzResultsRepository(dict)` serves a view from it, so no archive is needed to
  *look* at a result — the archive is its serialization.  The page names the one
  seam still internal: the writer assembles the archive dict in
  `_collect_geometry()` / `_collect_static()` and saves it in the same step, so
  exposing that assembly is the small library addition the GUI work needs.

CSI's own documentation is **linked, not reproduced** (licence §5.8), and the
page says so.  `docs/load_combinations.md` gained the reciprocal link and now
states plainly that a combination never drives an analysis itself.  Registered
in the auto-generated docs index (60 docs, 191 tags).

Next: the Analysis-menu slice — list load cases and combinations, run one on a
worker, register the result as a case view (milestone 5 in `docs/gui_roadmap.md`
§9.6).  This page is its specification.

## DONE (2026-09-28 — GUI M7 part 2: force diagrams, and the SAP force vocabulary)

`Results ▸ Force diagrams` is real (it was a Milestone-7 placeholder): the active
case's member end forces drawn as flag diagrams, in whichever component a new
**Force** selector on the main toolbar names, at the **Scale** factor the
deformed shape already uses.  The action is enabled only for a case view whose
archive carries end forces (`ResultsRepository.has_forces()`), with the selector
greyed alongside it; switching views or `Results ▸ Clear results` drops it, and
the two overlays are independent of each other.

**The vocabulary decision.**  The selector offers SAP2000's six local DOFs —
`P`, `V2`, `V3`, `T`, `M2`, `M3` — and opens on `M3`, because those names read
better than the schema's `Fx … Mz`.  It is not a new vocabulary: it is
`FRAME_RELEASE_DOF_LABELS`, the same six DOFs a member-end release frees, and the
mapping onto the result keys is `FORCE_QUANTITY_LABELS` in `model/sap_data.py`.
It is also *established* rather than assumed — a frame's local axes come from
`get_local_axes` via `get_SAP_vecxz`, so local z **is** axis 3 and local y **is**
axis 2, which is why `V2`/`M2` mean what they appear to.  The labels name the
**axis** only: the values stay OpenSees `localForces` and do not adopt SAP2000's
output sign convention (recorded in `docs/results_schema.md` and `docs/gui.md`).

`plot_force_diagram` deliberately keeps the x/y/z grammar.  Switching it later is
one line at its single funnel, `_normalise_quantity`, because everything
downstream (array-key derivation, flag direction) only ever sees the canonical
key; the GUI is a thin adapter over the same constant, so the labels are not
re-typed anywhere.

Also in this change: `ModelViewer.clear_forces()` (whose sibling `clear_results()`
now simply calls the two), and `ResultsRepository.forces_are_local()` made
public — a flag diagram has to know how the archive records its forces *before*
reading them, so a legacy archive without the `forces_coordinate_system` flag is
read as global (and warns, as `overlay_forces` does) instead of silently drawing
nothing while its button sits pressed.

Tests: 13 in `tests/test_gui_results.py` — greyed without forces and with the
selector, enabled with them, the selector opening on M3, the diagram at the
toolbar scale, the scale redrawing it, neither control ever *starting* a draw, the
label → key mapping for `P` and `V2` proven by the drawn flag's size against
distinct archive values, a legacy no-flag archive read as global, switching cases,
clear-results, and the shape and the diagram coexisting.  One in
`tests/test_sap_data.py` pins the label order against `FRAME_RELEASE_DOF_LABELS`,
and one in `tests/test_results_repository.py` covers the new public flag — 15 new
tests, full suite **2203 passed / 1 skipped / 2 xfailed**.

Still to come in M7: storey response, pushover curve and `write_results_npz`.
The greyed `View ▸ Display ▸ Show force diagrams` is still a placeholder: it is a
*visibility* toggle for the `force_flags` category (``set_category_visible``
already handles it), separate from the results action, and not part of this
increment.

## DONE (2026-09-28 — the results repository's force accessor: one join, at the seam)

Force diagrams had every piece except the one that reads a case's end forces:
`ModelViewer.overlay_forces()` (the in-viewport flags), `plot_force_diagram()`
(the standalone plotter) and the schema's `fx_i … mz_j` arrays all existed — but
nothing turned those arrays into the `{elem_id: {key: value}}` dict the overlay
takes, so each consumer was left to re-derive the join.

`ResultsRepository` now carries `has_forces(case)` — the cheap pre-check that
decides whether to offer the action at all, the counterpart of
`has_displacements` — and `element_forces(case)`.  Both are concrete on the ABC,
so the GUI, the plotters and the Rhino export get the same answer from one
implementation.

Three things it decides once:

- **The ids are the display model's** — `frame_sap_id`, falling back to the
  frame's `frame_eid` label, exactly as `mesh_model_from_geometry()` builds them,
  so what a results view draws and what the forces are keyed by cannot drift.
- **The join is positional.**  `static/<case>/mz_i[i]` belongs to frame `i` of
  the geometry — never joined on a tag, never sorted by id.  Both existing
  readers in `plotting/viz_forces.py` already assumed this; the accessor makes it
  a tested contract instead of a shared assumption.
- **Absent stays absent.**  A component the archive omits, or writes for fewer
  elements than it draws, is left out rather than read as `0.0` — a fabricated
  zero draws a plausible-looking zero-force diagram, the failure nobody notices.

The local/global question is settled at the seam as well, from the file-level
`forces_coordinate_system` metadata: a local archive's bare arrays *are* the
local values, so they are mirrored under the `*_local` keys that
`overlay_forces(use_local=True)` reads first — drawn verbatim rather than rotated
a second time.  Reaching that metadata needed a small addition to the interface,
`ResultsRepository.metadata(name, default)`: the file-level arrays (unit labels,
coordinate system, schema version) are written once per archive and are not
case-namespaced, so `arrays_for()` cannot see them.

Tests: 13 in `tests/test_results_repository.py` — the ids against `as_model()`,
values from the case arrays by index, a deliberately unsorted id order that a
sort would fail, the local mirroring, a global archive offering no local keys, an
explicit local block read when the flag is absent, an omitted component staying
absent (and a *truncated* array dropping only itself), the empty case, both
`has_forces` paths, the tag fallback, and `metadata()` against the root.  Plus one
cross-layer test in `tests/test_renderers_pyvista.py`: an accessor entry must read
back through `_end_force_values(…, use_local=True)` — the agreement
`overlay_forces` depends on, which neither side's own tests would catch, because a
key mismatch there only prints a warning before returning.

One of those tests earned its keep immediately: the explicit-`*_local`-only case
failed against the first implementation, whose bare-array `continue` also skipped
the alias read, so an archive carrying only the optional local block produced an
empty dict.

Still to come in M7: the GUI wiring (`Results ▸ Force diagrams` is still a
placeholder, and the quantity selector is not written), storey response, pushover
curve and `write_results_npz`.  Separately, `viz_forces.py`'s two
alias-synthesising readers now duplicate what the accessor does and can be
migrated onto it rather than extended.

## DONE (2026-09-24 — selecting an area element: the cue, and the mapping bug behind it)

Reported as "shell selection does not seem to be working — I can't see anything".
It was two faults at once, and the second is the one that mattered.

**The mapping bug (a regression from the quads change).**
`SelectionIndex._shell_label` walked the renderer's cells assuming the old *fan*
rule — `len(vertices) - 2` triangles per element — while `render_shells` had begun
drawing quads as **single quad faces**.  Every cell index mapped one element too
far, so a click on a slab resolved to the wrong element or to none at all — which
is indistinguishable from a click that does nothing.

Both rules now come from **one function**, `polygon_face_count` in
`plotting/renderers/base.py`, used by the renderer *and* the index, and three tests
are tied to it rather than restating it (all three verified to fail against the old
rule):

- the renderer must build exactly the faces the rule predicts;
- the index must walk those same faces;
- a real pick on the *second* of two elements must resolve to the second.

The last two use two elements deliberately: with a single quad, every cell maps to
the same element and a wrong rule hides.  There was no shell-pick test at all
before this — the coverage gap is what let it through.

**The cue.**  `render_highlights` drew a selected shell as a translucent fill
coincident with the model's own shell with grey edges; against 70 % shells it
washed out, and an outline drawn on the same coincident surface did not survive
either.  A selected area element is now a **thin slab straddling it**
(`_selection_slab`: two faces offset along the normal, joined by a rim) at **85 %
opacity**, at the same model-scaled half-thickness the frame tube uses — volume
instead of a coincident surface, which is exactly why the frame cue is a tube.

Full write-up: `docs/dev_notes.md` → *Selection feedback*.  Verified by rendering a
2 × 2 slab at 70 % opacity with one element selected: a solid orange panel against
the grey remainder.

## DONE (2026-09-24 — support restraints: per-DOF glyphs, and support rows in the Inspector)

Two halves of one fact — a node's boundary conditions — now visible.

**Viewport.**  `View ▸ Display ▸ Show restraints` (on by default, also on the View
toolbar) draws a support symbol at every restrained node: **one glyph per
restrained DOF** — an arrow pointing at the joint per translation, a curl per
rotation.  Per-DOF is what makes it right for **any** six-flag set rather than
only the textbook patterns: a fixed base is arrows plus curls, a pin is three
arrows, a roller along Z is a single arrow.  The classic-symbol refinement is
registered as **P25**.

- New **Qt-free** geometry module `plotting/restraint_glyphs.py` (numpy plus
  `pv.Arrow`/`pv.Cone`), so the shapes are measurable without a render window.
- `RenderBackend.render_restraints(restraints, size, color)` and
  `RestraintGeom`; `ModelViewer` extracts them from the model (`restraints`, keyed
  by node id) and sizes the glyphs at **6 % of the bounding-box diagonal** —
  self-scaling like the highlight radius, but generous, because a support must
  read at whole-model zoom (3 % measured barely a few pixels, checked by
  rendering and corrected).
- Drawn as a **non-pickable overlay**: a support is not a thing to pick, and the
  click belongs to the node behind it.

**Inspector.**  Selecting a node now reports its support conditions, from the new
Qt-free `model/supports.py` — shared by both halves precisely so the naming
cannot drift between the picture and the table:

| Property | Value |
|---|---|
| Restraints | `Fixed (U1 U2 U3 R1 R2 R3)`, `Pinned (U1 U2 U3)`, or just `U2 U3` for an unconventional set |
| Constraint | `D1 (DIAPHRAGM)` — the joint assignment plus its type |

Only rows with something to say are added, so ordinary nodes gain no clutter and
an archive (no restraints, no assignments) adds none at all.  Support conditions
live on the **model** while the Inspector describes one **object**, so
`PropertyInspector.set_source_model()` is fed the parsed source from
`MainWindow.show_model` — which keeps them visible from the Processed and Meshed
views too, not only Unprocessed.

29 new tests: `tests/test_supports.py` (13, Qt-free labels and rows),
`TestRestraintGlyphs` in `tests/test_renderers_pyvista.py` (11: per-axis geometry,
a free node drawing nothing, the non-pickable overlay, the category toggle, and an
end-to-end `ModelViewer` run), `TestSupportDisplay` in `tests/test_gui_views.py`
(5: Inspector rows for a restrained and an unrestrained node, the drawn symbols,
and their toggle).

## DONE (2026-09-24 — shell opacity and shrunken elements)

Two display-quality controls, on the **View toolbar**:

- **Shells** — opacity of area elements, default **0.70**, adjustable 0.05–1.00.
  `ModelViewer.show_model(shell_opacity=…)` and `set_shell_opacity()` back it.
  Deliberately separate from the pre-existing `opacity`: `None` inherits it, so
  old callers are unchanged, while the GUI passes a value so slabs go translucent
  and the frame lines stay crisp.
- **Shrink** — draw every element at a fraction of its true size, centred:
  SAP2000's *shrink elements*, which opens up the joints.  `render_frames`,
  `render_shells` and `render_highlights` take `shrink`, defaulting to `1.0`
  (true geometry).  Off by default, like SAP's display option.

Design points worth keeping (full version: `docs/dev_notes.md` → *Display
transforms*): both transform **at draw time**, so `ModelViewer._frames`/`_shells`
keep true coordinates and the deformed overlay never inherits a shrink;
highlights share the shrink or they would stick out past the element they mark;
opacity updates **in place** (`set_category_opacity`, an actor property) while
shrink re-renders in place via `MainWindow._refresh_display`, keeping the camera
and tree selection.

Verified visually as well as by test: two stacked slabs rendered with
`shell_opacity=0.7, shrink=0.9` show the lower slab through the upper one and a
clean gap at every joint.  15 new tests —
`tests/test_renderers_pyvista.py::TestShrinkAndOpacity` (10) and
`tests/test_gui_views.py::TestDisplayQuality` (5).

## DONE (2026-09-24 — area elements draw as quads, not fan triangles)

Reported from the GUI: slabs showed a diagonal, i.e. every quad was drawn as two
triangles.  The cause was two shell-mesh builders disagreeing — the standalone
viewers emit true `[4, i, j, k, l]` faces, while the GUI backend
(`render_shells`, and the shell branch of `render_highlights`) fan-split every
polygon, and `show_edges=True` draws every cell edge, so the invented diagonal
was drawn across every slab.

Both GUI sites now share `_polygon_cells`: triangles stay triangles, quads become
**one** quad face, and only 5+ sided polygons are fanned (deterministically, from
vertex 0).  The colour arrays follow the returned face counts, so a quad
contributes one entry instead of two.

The deformed case is the reason to prefer quads rather than fan consistently: a
displaced quad's corners are generally **non-coplanar**, a non-planar quad has no
unique surface, so VTK's choice of diagonal is arbitrary — and the deformed-shape
scale amplifies the warp along with the displacements.  Quads do not remove a
warp, but they stop the renderer inventing a diagonal of its own.

Note that the GUI's deformed overlay still draws **frames only**: deforming area
elements in the GUI remains open (M7).  Full rationale: `docs/dev_notes.md` →
*Quads stay quads*.  Seven new tests in
`tests/test_renderers_pyvista.py::TestShellFaces`.

## DONE (2026-09-24 — GUI M7 part 1: a results case's deformed shape)

Milestone 7 is under way; the first increment draws one thing well per case.

- **Package layer** (`io/results_repository.py`): `has_displacements(case)` — the
  cheap pre-check that decides whether to *offer* a deformed shape — and
  `nodal_displacements(case)`, `{node_id: (dx, dy, dz)}`.  Both are concrete on
  the ABC, built from `display_geometry` + `arrays_for`, so every backend has
  them, and the ids are exactly the ones `as_model()` names its nodes with —
  which is what the viewers are keyed by.  A component the archive omits reads as
  zero; an archive with no displacement returns `{}`, a *state* rather than an
  error, because displacement recording is optional.
- **Viewer** (`plotting/viewer.py`): `clear_deformed()` and `clear_results()`, so
  the GUI never reaches into `_backend` for a category name.
- **GUI**: `Results ▸ Deformed shape` is real (it was a Milestone-7 placeholder) —
  a checkable action **enabled only for a case view whose archive carries
  displacement**, drawn at the new **Scale** spin box on the main toolbar
  (1–10000, default 50×).  Amplification is display-only; the displacements are
  read in model units and never modified.  Switching views clears the overlay and
  unchecks the action, because a shape belongs to **one** case's geometry.
  `Results ▸ Clear results` is real too.

Tests: 5 in `tests/test_results_repository.py` (ids match the display model,
values from the case arrays, an omitted component reading as zero, the
no-displacement archive, the cheap pre-check) and 7 in `tests/test_gui_results.py`
(disabled/enabled by the data, the drawn vertices at the toolbar scale, redraw on
a scale change, the scale never *starting* a draw, the overlay dropped on a case
switch, clear-results).

Still to come in M7: force diagrams, storey response, pushover curve and
`write_results_npz`.

## DONE (2026-09-24 — the worker-thread GC crash: mechanism fixed, not mitigated)

The M7 overlay work made the macOS segfault reproducible again, which allowed a
clean attribution on one eleven-file GUI set:

| state | runs | exit codes |
|---|---|---|
| `HEAD`, before M7 | 3 | 0, 0, 0 |
| M7 overlay, no worker fix | 2 | **139, 139** |
| M7 + the worker fix | 4 | 0, 0, 0, 0 |

`TaskWorker.run()` now holds the **cyclic collector off for the task's duration**
(`gc.disable()` … `finally: gc.enable()`), and `MainWindow._preprocess_ended` —
wired to the worker's `finished`, which fires on both outcomes — collects on the
GUI thread once it has stopped.

That is the mechanism rather than another mitigation: the crash needs a
collection to run *on the worker thread* while shiboken objects are alive.
`gc.freeze()` protected what existed at the freeze; every window and actor
created afterwards stayed collectable, so more GUI churn meant more chances for a
worker-thread collection to walk one.  Disabling the collector removes the
collection, not the object — reference counting still frees as usual, only cycles
wait, and they are reclaimed where traversal is safe.

Pinned by two tests in `tests/test_gui_worker.py`, including the error path (a
worker that left the collector off would be a silent leak).  `gc.freeze()` stays:
the freeze covers the objects that predate the first task, the disable covers
each task's window.  Rationale and the residual risk: `docs/dev_notes.md` →
*The macOS GUI segfault*.

## DONE (2026-09-24 — copy-on-write replaces the Preprocessor's model deepcopy)

`Preprocessor.run()` promised not to mutate the caller's `SAPModelData` and
delivered that with `copy.deepcopy(model_data)` — duplicating the entire
node/element graph in order to change a handful of objects.  It is now
`_copy_for_preprocessing()`: the **containers** are copied (new dicts holding
the *same* object references) and every mutation site *replaces* the object it
changes (`dataclasses.replace`) instead of writing to it.

**Measured** on a synthetic 20 000-frame model, comparing the two copy steps on
the identical input (peak from `tracemalloc`; time best-of-3 *without*
`tracemalloc`, which inflates the allocation-heavy side):

| copy step | peak | time |
|---|---|---|
| `copy.deepcopy(model_data)` | 56.4 MB | 2724 ms |
| `_copy_for_preprocessing()` | 1.8 MB | 3.2 ms |

That is **96.9 % less peak allocation and ~850x faster** for the copy step —
and note the deepcopy was also *seconds of the GUI worker thread* per
preprocessing run, not merely memory.  Untouched objects are now shared with
the source model (`mesh.nodes["1"] is source.nodes["1"]`).

### The mutation sites converted

- **FrameElement** (`geometry_frames.py`, `preprocessor.py`): `t_locations`
  (×2, AtFrames accumulation), the split parent's
  `inactive`/`t_locations`/`child_ids`, the `child_ids` append, brace
  subdivision (`inactive`, `child_ids`), end offsets (`node_i`/`node_j`), and
  the shell-node split (`child_ids`, `inactive`).
- **AreaElement** (`geometry_mesh.py`, `preprocessor.py`): `node_ids` (node
  merge), `inactive` + `child_ids` (area mesh, subdivide, split-at-frame-edges,
  split-at-walls), `inactive` (wall elements).
- **Material**: `apply_material_defaults` writes scalar fields in place, so
  `materials` is copied per object.
- **Group**: meshing appends to `Group.objects`, so `groups` gets its own
  object lists.

Two subtleties that will bite anyone extending this:

* `dataclasses.replace` is **shallow** — a list field that is later appended to
  must be passed fresh (`child_ids=[]`), or the copy aliases the caller's list.
* The helpers may still **add entries to the dicts** they are handed; the rule
  is only that they must never mutate the objects inside those dicts.

### Consequence — a new invariant

The `MeshModel` now **shares element objects** with the source `SAPModelData`.
That is safe because both are read-only to their consumers (the
`AnalysisBuilder` never mutates the `MeshModel`; views are lenses), and the one
builder path that does mutate (`subdivide_elements` for brace buckling) already
deep-copies into `_brace_canonical`.  Documented in `docs/dev_notes.md` →
*Copy-on-write replaces the model deepcopy*.

`gc.freeze()` (`main_window._freeze_gc_once()`) is **not** retired: it and the
worker-side collector hold added later (see the *worker-thread GC crash* entry
above) are complementary — this change removed the largest allocation burst, that
one removed the collection the burst could trigger.

Tests: `tests/test_preprocessor.py` (new) — source-model snapshot equality,
object-identity sharing, and a `copy.deepcopy` spy pinning that the model is
never deep-copied again.  The `subdivide_elements` test in
`tests/test_geometry_core_frames.py` now asserts on the returned dict, since the
in-place behaviour it used to assert is exactly what this change removes.

## DONE (2026-09-24 — the macOS GUI segfault: pyvistaqt threads every render)

Intermittent segfaults (exit 139, no test summary) in the GUI suite were traced
to `pyvistaqt`, which **on macOS only** wraps `QtInteractor.render` in a
`threading.Thread` — a thread per render whose only job is to `emit()` the render
signal, the render itself already running on the Qt thread from that signal.
Creating a thread while the cyclic collector runs segfaults the process:
shiboken/VTK objects are not safe to traverse from another thread.

- `gui/render_backend.py::MainThreadQtInteractor` emits the signal on the calling
  thread — pyvistaqt's own Linux path, `_closed` guard included — so no thread is
  created, and `_create_viewport` builds it.  Rendering here is only ever driven
  from the GUI thread in response to user actions, so the deferred emit is not
  needed.
- `tests/test_gui_app.py` pins the contract: ours is not the wrapper, and on
  Darwin the stock pyvistaqt one still is — so the test tells us when upstream
  drops the workaround and the subclass can be deleted rather than kept on faith.
- Evidence and reasoning: `docs/dev_notes.md` → *The macOS GUI segfault*.
  Measured: three consecutive pre-fix GUI-suite runs aborted with exit 139 and no
  summary; eight of eight post-fix iterations ran clean, and the full suite passes
  (2088, in 61 s — the per-render thread was real cost).

**CI cannot catch this**: every job, the GUI one included, runs `ubuntu-latest`,
where the decorator is never applied.

Separate but related: the Preprocessor's `copy.deepcopy` ran on the GUI's worker
thread and hit the same race.  It has since been replaced by copy-on-write (see
the next entry); `main_window._freeze_gc_once()` **stays**, because the worker
still allocates new child elements and mesh nodes.

## DONE (2026-09-24 — GUI Slice C: results archives open as views)

**File ▸ Open results…** reads an `.npz` / `.h5` results archive and adds a view
per load case, and the views **draw** — with no model open at all:

- `mesh_model_from_geometry(arrays)` rebuilds a **display model** from the
  archive's own geometry (node coordinates, connectivity, section names, and the
  parent/child links, which are recovered rather than trusted so the model
  collapses the way the analysed one did).  `ResultsRepository.as_model()` is the
  seam method; a dangling connectivity reference is dropped rather than drawn at
  the origin, and a triangle stored with a blank fourth corner still has three
  nodes.
- `ViewRegistry.add_results(..., model=...)` makes a results view drawable by
  sharing one display model across every case view — a lens, not a copy.
- `MainWindow.open_results_path(path)` (dialog-free, so tests drive it) registers
  the views, activates the first and reports what happened; a file that is not a
  results archive, or is missing, is logged and refused.  Because an archive has
  no materials, loads, restraints or unit system, the Model-menu actions stay
  disabled while its views are displayed — it is display-only.

Still to come: drawing the **results themselves** (deformed shapes, force
diagrams per case) onto that geometry — milestones 6–7 of the roadmap.

## DONE (2026-09-24 — GUI Slice C, part 1: the results foundation)

The first half of the results views, with nothing half-wired in the interface:

- **`npz_reader.is_results_archive(path)`** — the format decision moved out of
  `rhino/colour_from_npz.py` and into the reader, as a *header* test (the key
  list, never an array).  That **retires the storage seam's one recorded
  exception**: the `np.load` allow-list in `tests/test_storage_seam.py` is now
  the two readers and nothing else.
- **`ResultsRepository.geometry_counts()`** — `n_nodes` / `n_frames` /
  `n_shells` from the archive's array shapes, so a results view can report what
  an archive holds without converting a thing.
- **`ViewRegistry.add_results(key, name, repository, source)`** — registers a
  `kind="results"` view with those counts, needing neither a `ModelStore` nor an
  open model; the repository is kept as the view's payload (`registry.results(key)`)
  for the renderer that follows.

Still to come in Slice C: the `File ▸ Open results…` action, one view per case,
and drawing from the archive's own geometry (mapped onto the open model by tag,
or self-contained) — the deformed-shape and force overlays that milestones 6–7
schedule.

## DONE (2026-09-24 — GUI Slice B: derived views and a node selection that means something)

A view could be switched but not narrowed.  Now the active view can be
**duplicated and filtered**, and the filter is the toolkit's own `Selection`:

- **Edit ▸ Duplicate view** registers a *lens on a lens*: it shares the parent's
  geometry object (no second model) and adds a `Selection`, whose expression the
  dialog collects straight away.  **Edit ▸ Edit view selection…** re-filters the
  same view; the Inspector shows its `parent` and `selection` for free, and its
  counts are the **filtered** ones — what the view actually shows.
- `gui/views/selection_dialog.py` — one field, validated as you type against
  `Selection.from_string`, OK gated on the parse, pre-filled from the current
  selection via the new `Selection.to_string()` (its exact inverse; `story=` was
  added to the expression grammar so every field round-trips).
- `Selection.resolve_connected(model)` — a **display** resolution, deliberately
  different from the exact-match one the analysis callers use: a criterion that
  opts into nodes expands **one hop** (a joint brings the members framing into
  it, plus their far ends so they draw complete), and the node set is otherwise
  the joints of the shown elements rather than every node the element criteria
  ignore.  The expansion tests against a frozen seed set, so it cannot walk the
  chain order-dependently.  Rationale: `docs/dev_notes.md` → *Selection: two
  resolutions*.
- `ModelViewer(selection=...)` applies the lens during geometry extraction, so
  the model is never copied — and picking follows the displayed cells.

Tests: `tests/test_view_selection.py` (Qt-free: expression round-trip, one-hop
expansion, element filters, the viewer's filtered geometry, derived-view
registry) and `tests/test_gui_view_selection.py` (dialog validation; duplicate /
edit / cancel, with the dialog stubbed so nothing blocks).

## DONE (2026-09-24 — GUI Views: named geometry views, and the storage seam)

The GUI showed one scene at a time, chosen by a hidden default plus a toggle: a
preprocessed model drew its active sub-elements, and `View ▸ Display ▸ Show
original members` reached the drawn members.  That is now an explicit, extensible
concept:

- **The Model Tree leads with a *Views* group** — `Unprocessed` (added when a
  file is opened), `Processed` (`Model ▸ Split elements`) and `Meshed`
  (`Model ▸ Mesh areas`).  Selecting a view redraws the scene from that view's
  geometry, keeps the camera, and does **not** rebuild the tree (a rebuild would
  invalidate the very row being handled and clear the Inspector).
- **A view is a lens, not a copy.**  `gui/controllers/view_registry.py` holds the
  geometry once, keyed by view; the `View` dataclass carries only display-safe
  metadata (name, kind, provenance, counts).  Re-running `Split` refreshes the
  `Processed` view rather than piling up duplicates, and several views of one
  model cost no extra model memory.
- **The Inspector reports a view's counts** (nodes, frames total vs
  analysis-ready, shells, materials, sections, units, provenance) — computed by
  `io/model_store.py::model_header` from dictionary sizes, so nothing walks or
  copies a graph.  `_source_model` became `_store` (a `ModelStore` handle), and
  the two Model-menu actions now call `store.mesh(...)` inside the worker.
- The P24 toggle is **folded in**: `collapse_to_parents` stays on `ModelViewer`
  for direct callers, but the GUI reaches the drawn members through the
  `Unprocessed` view.

**The storage seam** (as agreed, to keep a columnar future open):

- `io/model_store.py` — `ModelHeader` / `model_header()` / `ModelStore` /
  `InMemoryModelStore`; the HDF5 backend is the recorded Slice D drop-in.
- `io/results_repository.py` — `ResultsRepository` / `NpzResultsRepository`
  (cases, per-case metadata, per-case arrays, display geometry, named columns),
  the drafted interface for the GUI's future results views.
- **Four rules, documented and enforced**: results read only through the seam;
  one dtype policy for dense blocks (`float64` today — moving to `float32` is a
  schema-version decision, *not* a local optimisation); case metadata as explicit
  columns (`CASE_META_KEYS`); backends optional and lazily imported.  Written up
  in `docs/dev_notes.md` → *Results repository and the NumPy-typed seam*, with
  `tests/test_storage_seam.py` parsing `src/` to hold them.  One recorded
  exception: `rhino/colour_from_npz.py` sniffs an archive before delegating.

Tests: `tests/test_model_store.py`, `tests/test_view_registry.py`,
`tests/test_results_repository.py`, `tests/test_storage_seam.py` (all Qt-free),
plus `tests/test_gui_views.py` (Views group, scene swap, counts, camera and
selection preservation).

## DONE (2026-09-24 — GUI P24: the Model menu runs the Preprocessor (split / mesh))

The GUI rendered only the *parsed* `SAPModelData`, so the Model Tree listed the
members as drawn and the Inspector had no `parent_id` / `child_ids` / `inactive`
to show — the two Model-menu items were greyed placeholders.  Now:

- **`Model ▸ Split elements`** runs `preprocess_model(md, {"split_elements":
  True})`; **`Model ▸ Mesh areas`** adds `create_shells: True` for area meshing.
  Both run on a `QThread` — `gui/controllers/worker.py::TaskWorker`, the first
  piece of the roadmap's threading model, reused by milestone 5.
- The display is swapped for the resulting `MeshModel`, so the tree, Inspector
  and `SelectionIndex` pick up split children and superseded parents for free,
  and the camera is preserved.
- **`View ▸ Display ▸ Show original members`** mapped to
  `ModelViewer(collapse_to_parents=...)`, so unsplit members and split
  sub-elements were both viewable without reloading.  *(Superseded the same day
  by the **Views** group above — the toggle became the `Unprocessed` view.)*
- The actions are enabled only with a **parsed** model loaded (`_source_model`):
  the Preprocessor consumes a `SAPModelData` and returns a `MeshModel`, so
  re-running from the file's own model is always safe.
- Splitting is **opt-in per element** in the model (SAP2000 auto-mesh flags
  `AtJoints` / `AtFrames`), so a model that requests nothing is unchanged and the
  log says *"no element requested splitting"* rather than looking broken —
  discovered while writing the tests, and now stated in `docs/gui.md`.

Tests: `tests/test_gui_worker.py` (worker contract: result, failure, cooperative
cancellation) and `tests/test_gui_preprocess.py` (a T-junction model: split
counts, log summary, tree rows, inspector parent/child fields, display toggle,
camera preservation).

## DONE (2026-09-23 — GUI Milestone 4, part 1: tree→viewport selection, display toggles, app identity)

**What.** Three pieces landed together:

1. **Actor categories in the renderer.**  `PyVistaRenderer` registers every
   actor under a category (`frames` / `shells` / `nodes` / `highlights` /
   `annotations` / `deformed` / `force_flags`) via `_add_actor()`, and gains
   `clear_category()` / `set_category_visible()` to drop or hide one overlay
   without rebuilding the scene.  `_actors` stays the complete ledger, so
   `clear()` still removes everything.
2. **Selection sync, tree → viewport.**  `RenderBackend.clear_highlights()`
   (concrete no-op default, overridden by `PyVistaRenderer`),
   `ModelViewer.clear_highlights()` and `MainWindow._highlight_entity()` wire
   tree clicks to a highlight that *replaces* the previous one; entities with
   no geometry of their own (materials, sections, loads) simply clear it.
   The View menu gains "Clear highlights", and "Show nodes" / "Show shells"
   became live checkable toggles (re-checked whenever a model is displayed).
   The reverse direction, viewport→tree, needs the forward cell-id map and
   is registered as P23.
3. **App identity.**  `gui/app.py` owns `APP_NAME = "FEA Toolkit"` and
   `ORG_NAME`, applied by `configure_application()` *before* `QApplication`
   exists; the window title and the About box follow it.  The macOS
   **menu-bar** label proved unbudgeable at runtime — probed across five Qt
   variants, `NSProcessInfo.processName` and a symlinked interpreter, then
   written up in `docs/dev_notes.md` (a `.app` bundle is the only fix).

**Also fixed.**  `MainWindow.show_model()` now clears the backend first: the
renderer *appends* actors, so opening a second model previously drew it on
top of the first.

**Tests.**  New `tests/test_gui_selection.py` (8 tests): highlight per entity
type, replacement rather than accumulation, geometry-less entities, the clear
action, the `_actors`-ledger invariant, the node display toggle, and scene
replacement.  `tests/test_gui_app.py` gains the window-title and
`configure_application()` assertions.  GUI suite: 33 passed; renderer suite:
18 passed; plotting/viz suites: 91 passed.

## DONE (2026-09-23 — results schema version 3: the case metadata is identity, not label)

**What.** `results_schema.SCHEMA_VERSION` is bumped **2 → 3**, and the version
history is recorded on the constant itself so a consumer can see what it has to
cope with (the docstring previously said only "bump on a backward-incompatible
change").

**Why.** P18 set the rule — *bump only on a backward-incompatible array-layout
change* — and the 2026-09-23 variant-identity work is the first results-archive
change since the marker was introduced that is **not** additive:

1. `static_case_kind` is no longer written.  It restated `family` plus one
   signed coordinate, and existed only to feed the `"+QE"` / `"-QE"` label.
2. Case names are display labels derived from `coords` (`"<combo> [+RSX]"`),
   replacing the positional `"<combo> #1"` / `"<combo> #2"` convention.
3. The reader groups from metadata only: an archive carrying no
   `static_case_*` arrays — a v2 archive written before the metadata existed —
   now reads as **one group per case** instead of being paired by the `#1` /
   `#2` label convention.

Item 3 is the incompatibility the version marks.  A v2 archive *with* the
metadata arrays still groups correctly (its stored `#n` names are simply not
used — the label is derived from `coords`); only the label-based fallback is
gone.

**Scope.** The marker is deliberately shared by the model-stage file and the
plain results archives (P18), so `write_model_stages()` stamps 3 as well even
though the stage-file array layout is unchanged — stated in
`docs/model_stage_file.md` and in the constant's docstring.  Nothing in `src/`
branches on the value yet, so the bump has no behavioural effect in-repo: it is
the forward-facing signal for an external consumer.

**Files.** `src/fea_toolkit/io/results_schema.py` (constant + history),
`docs/results_schema.md` (the `schema_version` row, plus a version-3 note under
the metadata table), `docs/model_stage_file.md` (the `get_schema_version` row),
and the 2026-09-20 metadata entry below, whose "no bump needed / pair by label"
rationale had become stale.

**Validation.** Full suite 1869 passed / 2 skipped / 2 xfailed — the write/read
tests assert against the constant, so they follow it without edits (the literal
`2` in `tests/test_rhino_results.py` is an *input* fixture standing in for an
existing archive, not an assertion).  `ruff check` + `ruff format --check`
clean, `mkdocs build --strict` exit 0.

## DONE (2026-09-23 — variant identity by cause, names derived from it, metadata-only reader)

**What.** The P20/P21 design (*metadata is the single source of truth*; the
variant identity is assigned where the variants are produced) is now true end to
end, and the pieces that existed only to guess around it are gone.

1. **`family` is decided by cause, not by count.** `_generate_linear()` stamped
   `family = "single" if len(variants) == 1 else "fork"`, so a Linear Add whose
   multiplicity came from a **referenced** Envelope (`DEAD + ENV`) was labelled
   `fork` although its coordinates were `max` / `min` — a documented field that
   lied.  The fork points now record what they produce (`_entry_variants` /
   `_tag_coord` / `_scaled`), and `_linear_family()` propagates it: `DEAD + ENV`
   is an `envelope` pair, a genuine ± fork alongside an inherited family still
   reports `"fork"` (`RSX + ENV` → four corners), and `_scaled()` no longer drops
   a referenced term's family when it wraps it.
2. **Names are derived from the identity.** `_name_variants()` is the single
   namer for every generator (linear, envelope max-min, `per_path`, SRSS) and
   builds each name as `"<combo> [<coords>]"` — `SEISM [+RSX]`, `ENV [max]`,
   `OUTER [SUB, DEAD]`, `FLAT4 [+RSX, -RSY]` — with the plain combination name
   for a single-member family.  The positional `#1` / `#2` convention is gone,
   and with it the possibility of a name disagreeing with `coords`.
3. **`kind` is dropped.** The `"+QE"` / `"-QE"` marker was a one-to-one
   projection of `family == "fork"` + a single signed coordinate, used only for
   that label and for reading pre-`coords` archives.  `CASE_META_KEYS` is now
   `group` / `family` / `coords`, and `static_case_kind` is neither written nor
   read.  `coords` is also empty for a **single-member** family (`single`,
   `srss`): there is no axis position to record.
4. **One read-side resolution, from metadata only.** `_resolve_case_info()`
   resolves `{case: {group, coords}}` once per archive — the `combinations=`
   definition (which supplies names, groups and coordinates for an archive
   without metadata) else `static_case_group` / `static_case_coords` — and
   `_group_members()` / `_fork_legend()` consume that record.  The `#1` / `#2`
   label fallback, `_case_pairs()` and `_companion_case()` are **deleted**: a
   case with no metadata is its own group, so nothing is ever parsed out of a
   name.

**Also fixed.** A `per_path` Envelope referencing the same branch twice gave both
variants one name, so the name-keyed `combination_case_meta()` map silently
dropped one; names are now deduplicated (`DUP [DEAD]`, `DUP [GRAV]`,
`DUP [DEAD] #2`).

**Docs.** `docs/load_combinations.md` → *Variant metadata* (the table, the
empty-coords rule, name-from-identity); `docs/results_schema.md` → the
`static_case_labels` / `group` / `family` / `coords` rows and the *why the
identity is recorded* note (`static_case_kind` removed);
`docs/force_diagram_unification.md` → the grouping priority (metadata only) and
the naming rule.

**Validation.** 1869 passed, 2 skipped, 2 xfailed; `ruff check` /
`ruff format --check` clean; `mkdocs build --strict` exit 0.  New coverage:
`test_names_derive_from_coordinates_without_load_cases` (every family named from
a `magnitude`-hint definition with `load_cases={}`),
`test_linear_add_over_an_envelope_keeps_the_envelope_family`,
`test_per_path_duplicate_branch_names_stay_unique` (load combinations);
`TestLinearAddOverEnvelopeRoundTrip::test_archive_reads_back_as_an_envelope_pair`,
`TestForkPairing::test_metadata_groups_variants_whose_names_say_nothing`,
`test_no_metadata_means_no_pairing`,
`TestForkMetadataRoundTrip::test_archive_without_metadata_carries_no_grouping`
and the `info=`-record helper test (force diagram).

## DONE (2026-09-20 — external combination sets + typed variant metadata)

**What.** Two related deliverables, one architecture: **the combination
definition is now the single source of truth both combination tools consume**,
and the variant identity it implies is persisted with the results.

1. **Typed external definition sets.** `model/load_combinations` gained
   `combination_set_from_dict()` / `combination_set_to_dict()` (canonical
   `{name: {"type", "entries", "design"?}}` ↔ `LoadCombination`),
   `merge_combination_sets()` (layer left-to-right, later wins, re-resolve every
   reference `kind`) and `as_combination_mapping()` (normalise any accepted
   input).  `io/combination_set.read_combination_set()` /
   `write_combination_set()` add the JSON file layer.  The gap this closes: the
   only prior external shape was `to_e2k_combo_dict()`, a *projection* — it
   carries `TYPE` but is not an input, so a hand-authored set collapsed to
   Linear Add.  `"type"` is now first-class, and an entry may carry
   `"magnitude": true` to declare a response-spectrum reference — the one thing
   a definition cannot infer without the model's `load_cases`, and what decides
   the ± fork.

2. **P21 — variant metadata is produced, returned and written.**
   `CompositeLoadCase` gained `family` / `coords`, populated **at the fork
   point** (`_entry_variants` / `_tag_coord`) rather than re-derived from the
   signed factors — a re-derivation cannot see an external definition's
   magnitude hint.  `combination_case_meta()` is the single owner of the sign
   rule; `build_combination_results(..., definitions=..., return_meta=True)`
   accepts an external set and returns `{case: {group, kind, family, coords}}`;
   `export_results(..., combinations=..., expand_combinations=True)` hands it to
   `write_results(..., case_meta=...)`.  `case_meta_arrays()` generalised to
   `CASE_META_KEYS` = `group` / `kind` / `family` / `coords` and now writes
   **only the fields a caller supplies**, so an archive annotating just
   `group` / `kind` stays byte-identical.

3. **Both tools, symmetric.** `build_combination_results(definitions=)` and
   `export_results(combinations=)` generate the NPZ;
   `plot_force_diagram(..., combinations=, load_cases=)` renders it.  On the
   read side `_definition_pairs()` resolves grouping — and each variant's own
   coordinates — from the definition (filtered to the names the archive
   actually holds), so it is a first-priority source for an archive that carries
   no metadata at all.  `_group_members()` replaced the
   single-companion rule, so the 2D storey profile draws **every** group member
   (`storey_extras`; blue circles then an orange-square / green-triangle cycle)
   instead of refusing a group with more than two members.

**Validation.** 1855 passed, 2 skipped, 2 xfailed; `ruff check` / `ruff format`
clean.  New coverage: `tests/test_combination_set.py` (JSON round-trip, and both
tools driven from one file), the definition/family/coords tests in
`tests/test_load_combinations.py`, `definitions=` without a model plus the
`case_meta` hand-off in `tests/test_analysis_combinations.py`, and
`TestMultiMemberGrouping` in `tests/test_force_diagram.py` (4-corner grouping,
coordinate legends, one curve per member).

**Note.** `plot_force_diagram(..., combinations=)` needs `load_cases=` (or a
`"magnitude": true` hint) to reproduce fork *names*; grouping, family and labels
come from the definition either way.  An archive whose variants were renamed
still relies on the persisted metadata — which is why the metadata exists.

**Docs.** `docs/load_combinations.md` → *External definition sets* (format,
`magnitude` hint, API, variant-metadata table);
`docs/results_schema.md` → the two new optional arrays.

## DONE (2026-09-20 — P20: the spectrum fork pairing is persisted, not inferred)

**What.** `case_meta` (`{case: {"group": str, "kind": str}}`) is now accepted by
`unified_writer.write_results()`, `npz_writer.write_results_npz()` and their
collectors (`collect_static_arrays()` / `_collect_static()`), and written as the
optional `static_case_group` / `static_case_family` / `static_case_coords` arrays aligned to
`static_case_labels`.  Both writers call one shared implementation,
`results_schema.case_meta_arrays()`, so they cannot drift — the failure mode
that once silently dropped the rotational participating-mass ratios from one
path (`docs/dev_notes.md`, "*one constraint resolution path*").

`extract_member_forces.py` builds `case_meta` from each composite's
`CompositeLoadCase.source` (the combination both variants came from) plus the
existing `_qe_sign()` sense, and passes it to both the master and the
per-combination writes; pure load cases are annotated with their own name and an
empty `kind`.

**Read side** (landed with the two-sided 2D overlay): the *original* helper was
`plotting/force_diagram._companion_case()` — it preferred the metadata, fell back
to the `"... #1"` / `"... #2"` label convention, and refused to pair a group with
more than one candidate for the opposite sense.  **Superseded** by
`_group_members()` (see *DONE (2026-09-20 — external combination sets + typed
variant metadata)*), which groups every member of a 2ⁿ fork or an envelope pair,
and later **deleted** with the label fallback itself — see *DONE (2026-09-23 —
variant identity by cause …)*.

**Validation.**
1. `TestForkMetadataRoundTrip` (6 tests in `tests/test_force_diagram.py`):
   array alignment and `""` defaults, nested and flat collection, a real
   `np.savez` → `read_results` round-trip, the no-metadata path still pairing by
   label, and `npz_writer` sharing the same collection.
2. End-to-end on the benchmark archive (regenerated): the arrays are present, and
   — the decisive check — renaming the forks to `ZZZ alpha` / `ZZZ omega`
   (names the label convention cannot pair) still gives
   `companion(ZZZ alpha) == ZZZ omega`, so the archive is genuinely
   self-describing rather than label-dependent.
3. The two-sided identity `profile([+RSX]) - profile([-RSX]) == 2 × 1.4 × profile(RS)`
   still holds on the regenerated archive for `Fx` / `My` / `Mz` in both the X
   and Y directions (residual ≤ 1.5e-11).

**Design notes.** Optional arrays only, so every archive written *before* the
metadata existed still reads.  At the time the reader fell back to pairing by
the `#1` / `#2` label convention, which is what made a schema-version bump
unnecessary — **that fallback was deleted on 2026-09-23** (see *DONE (2026-09-23
— variant identity by cause, names derived from it, metadata-only reader)*), so
an archive with no `static_case_*` arrays now reads as one group per case and
`SCHEMA_VERSION` was bumped 2 → 3 for it (see the *results schema version 3*
entry).  The sense is never re-derived from the `#n` suffix at write time; it
comes from the composite's sign.

## DONE (2026-09-17 — docs: enable strikethrough so `~~done~~` markers render)

**What.** This register and three other docs mark superseded items with
`~~…~~`, but `mkdocs.yml` never enabled a strikethrough extension, so those
markers rendered as literal tildes on the built site.

- **`mkdocs.yml`**: added `pymdownx.tilde` to `markdown_extensions` with
  `subscript: false` (`~~…~~` → `<del>`; subscript off so the pervasive `~NNN`
  approximation tildes — `~342`, `~5,000`, `~100 s` — can never render as
  `<sub>`).  `smart_delete` stays at its default (`true`).
- **Compatibility**: `pymdownx.tilde` ships with the already-pinned
  `pymdown-extensions` 11.0.1 (the project already uses `pymdownx.details` /
  `superfences` / `tabbed` / `highlight` / `inlinehilite` / `snippets`), and the
  installed `markdown` 3.10.2 satisfies its `markdown>=3.6` requirement.  No new
  dependency and no MkDocs-specific interaction — MkDocs passes
  `markdown_extensions` straight through to Python-Markdown.
- **Pre-checked before enabling** (read-only render of every `docs/*.md`): 19
  prose `~~…~~` pairs → `<del>`, **zero** `<sub>` introduced, every `~NNN`
  approximation preserved, and the lone `~~~~~~~` tilde code fence left intact.
- **`docs/archive/linting_fix_plan.md`**: the two spots written without `~~` during the
  P9 correction now use the `~~superseded~~` convention, consistent with this
  register.

**Validation.** `python -m mkdocs build --strict` green (58.58 s); built HTML
spot-checked — `<del>` in `_pending_work` (7), `archive/deprecation_plan` (9),
`pushover_analysis` (3), `archive/linting_fix_plan` (2); **no `<sub>` anywhere**; the
`~NNN` approximations intact.

## DONE (2026-09-17 — P9/P16 re-check: the "pyrightconfig.json not committed" claim was wrong)

**What.** Re-checking the two open items (P9, P16) against the repo found one
factual error and one bookkeeping gap.

- **P9 (linting).** `docs/_pending_work.md` and `docs/archive/linting_fix_plan.md`
  both claimed Phase 2 `pyrightconfig.json` "was never committed".  It **is**
  tracked — added 2026-08-02 in `2a0063d`, refined the same day in `8754551`
  — and its rule set is exactly the Phase 2 strategy (`src/fea_toolkit/rhino`
  excluded; `reportOptional*` / `reportAttributeAccessIssue` → `warning`).
  Both registers corrected: Phase 2 is marked complete/committed, and the
  `219 / 109` counts are flagged as a stale pre-split baseline needing a fresh
  `python -m pyright src/`.
- **P16 (parser coverage).** All six fields remain unconsumed in the semantic
  sense.  One nuance recorded: `area_edge_constraints` gained a subset
  round-trip reference in `model/selection.py` (`filter_model`, from the
  constraint-selection work), which is not a geometry/meshing consumer, so the
  item stands.

**Docs only** — no code change and no tests affected.  `pyrightconfig.json`
verified tracked via `git ls-files` and byte-identical to `HEAD`.

## DONE (2026-09-17 — `view_model`: stamp the input file name on every PyVista window)

**What.** A screen with several PyVista windows open gave no clue which model or
archive each one belonged to — every window carried PyVista's default `PyVista`
title, so a `--highlight-constraint` view of one benchmark `.s2k` was
indistinguishable from another's.

- **CLI.** `examples/view_model.py`: new `window_title(path, override)` →
  `PyVista - <base name>` (base name only, extension kept; `--sample` →
  `PyVista - sample`).  `main()` computes it and threads it through `run_s2k` /
  `show_static` / `show_modal` / `show_rs` / `show_interactive`; `show_npz`
  derives it from the archive path.  Every PyVista window the script opens is
  titled.  New `--title TITLE` replaces the caption outright — the override is
  applied **verbatim** (`is not None`, not truthiness, so `--title ""` clears
  it rather than silently falling back to the file name), and it is resolved in
  the single `window_title()` helper so the default and the override cannot
  drift.
- **Plotting.** `plotting/force_diagram.py`: `plot_force_diagram()` (and
  `_render_static_3d`) gain `window_title` — the **render-window** caption,
  distinct from its existing `title`, which is drawn *inside* the plot
  (`ax.set_title` / `add_text(position="upper_edge")`).  It is forwarded as
  `pv.Plotter(title=...)`; `None` (default) keeps PyVista's own title.  The
  other viewers (`plot_mesh`, `plot_deformed_displacement_3d`,
  `plot_mode_animation`, `plot_interactive_viewer`) already forward `**kwargs`
  to `pv.Plotter()`, so there the CLI passes `title=` directly — no library
  change needed.
- **Checked against the PyVista source, not guessed** (§12):
  `Plotter.__init__` takes `title: str | None`, stores `self.title`, and
  `show()` calls `render_window.SetWindowName(title)`; the theme default is the
  literal string `'PyVista'` (`themes.py`) — hence the `PyVista - <file>`
  prefix.

**Validation.** `tests/test_view_model_cli.py` gains `TestViewModelWindowTitle`
(base name only / directory stripped / `--sample` fallback / the mesh branch
really forwards the title to `plot_mesh` / the override wins and `--title ""`
is honoured / `main()` wiring for both a model file and `--sample` via
`sys.argv` / the NPZ path honours it and defaults to the archive name);
`tests/test_force_diagram.py` gains two tests spying on `pv.Plotter.__init__`
to assert *which* keyword is passed (`window_title` → `title=`, `title` stays
in-plot) and that the default is `None`.  End-to-end with a benchmark
`.s2k` named `benchmark_model.s2k`, the captured
`pv.Plotter` title is exactly
`PyVista - benchmark_model.s2k`,
and the mesh view still reports `Fix (BODY): 65 of 65 assigned joint(s)`.

## DONE (2026-09-17 — results NPZ schema-version marker (P18))

**What.** The **stage file** stamped itself with a top-level
`schema_version` array, and the model-codec payload carried
`__schema_version__` — but a **plain `.npz` results archive** was
unversioned, so a consumer had to infer the layout from the presence of
optional arrays.

- **Writers.** `write_results_npz()` and `write_pushover_results_npz()`
  (`npz_writer.py`) plus `write_results()` (`unified_writer.py`) now write
  `arrays["schema_version"] = np.array([SCHEMA_VERSION], dtype=int)` — the
  same key/dtype the stage file already used.  All three plain-results
  writers are stamped, so the marker is uniform across writers.
- **Reader.** `get_schema_version(data)` moved from `stage_reader.py` to
  `npz_reader.py` (its natural home — it reads a `schema_version` array
  from any flat results dict) and is still exported from `fea_toolkit.io`;
  `stage_reader` no longer owns it.  Files with no marker still read as
  `SCHEMA_VERSION_LEGACY` (1).
- **Distinction kept.** The *model-object* marker
  (`model_codec.MODEL_SCHEMA_VERSION` / `__schema_version__`) stays distinct
  from the *file-level* marker (`results_schema.SCHEMA_VERSION` /
  `schema_version`).  `SCHEMA_VERSION` was **not** bumped — the change is
  additive; bump only on a backward-incompatible array-layout change.  (It was
  bumped to 3 later, by the 2026-09-23 variant-identity change, which *was*
  non-additive — see the *results schema version 3* entry above.)

**Tests.** `tests/test_stage_file.py::TestUnifiedWriterSchemaCoverage`:
the marker is stamped and read back for all three writers, `validate_npz`
stays clean, and the legacy / empty / unreadable-marker defaults.

**Validation.** `tests/test_stage_file.py` 34 passed;
`tests/test_stage_file.py tests/test_rhino_results.py` 79 passed; ruff clean.

## DONE (2026-09-17 — split the `examples/view_model.py` tests into their own file)

**What.** `tests/test_viz_model.py` had grown past 1700 lines and hosted tests
for `examples/view_model.py` (mode index, constraint highlighting, `--select`
warnings, input policy) alongside tests for `plotting/viz_model.py` — the test
file no longer mirrored the source it was named after (`.clinerules` §1.4).

- `TestViewModelModeIndex`, `TestViewModelConstraintHighlight`,
  `TestViewModelSelectionExpression` and `TestViewModelInputPolicy` moved to
  the new `tests/test_view_model_cli.py`, which mirrors
  `examples/view_model.py`.  `tests/test_viz_model.py` again covers only the
  plotting layer.  Both files' docstrings now state the split and cross-
  reference `tests/test_model_loader.py` for model-file dispatch.
- The moved file carries its own local `_selection_model()` scenario builder
  (scenario data stays with the test that owns it) and drops the `pathlib`
  import the pre-split file needed only for its fixtures path.

**Validation.** `tests/test_view_model_cli.py` 19 passed and
`tests/test_viz_model.py` 61 passed; full suite 1707 passed, 2 skipped,
2 xfailed; ruff clean.  Pure move — no behaviour change.

## DONE (2026-09-17 — one constraint resolution path + the source-coverage policy)

**What.** Two follow-ups from the architecture review of the constraint work.

- **One resolution path.** `--highlight-constraint` (red) and `--select
  "constraint=..."` (yellow) resolved constraint names to joints independently.
  `constraint_node_colors` now resolves the highlighted set through
  `Selection(constraints=[...]).get_node_ids(md)`, so the two paths cannot
  drift; its per-name report still reads `constraint_assignments` directly,
  because it counts *assigned* joints (including any the model dropped), not
  selected ones.  The `--highlight-constraint` help points at the Selection
  equivalent.
- **Policy documented.** The `Selection` docstring gains a *Source coverage*
  table (which criteria resolve against which representations — `constraints`
  is `SAPModelData` / `ResolvedSource` only, `story` needs `storey_data`,
  sections / materials / elevation work on `MeshModel`) and a *Failure policy*
  paragraph making the permissive-vs-strict split explicit: the query layer
  matches nothing for a criterion the source cannot resolve, while consumers
  that *act* on the result (the viewer) raise.

**Tests.** `TestViewModelConstraintHighlight::test_red_and_yellow_paths_agree`
pins the two paths together.

**Validation.** Full suite 1707 passed, 2 skipped, 2 xfailed; ruff clean.
CLI on the benchmark model: `--highlight-constraint Fix` still reports
`65 of 65 assigned joint(s) present in the model`.

## DONE (2026-09-17 — promote the reusable viewer pieces into the package)

**What.** Reviewing the constraint-selection work flagged that reusable logic
had accumulated in `examples/view_model.py` (an 878-line script), where no
other entry point could use it — `model/review.py` still accepted only `.s2k`.

- **`io/model_loader.py`** (new): `load_model_data(path)` dispatches
  `.s2k` / `.$2k` text, raw-table JSON (`SAP2000Parser.to_json`) and
  model-codec JSON (`model_codec.model_to_json`).  It *raises*
  (`ValueError` / `FileNotFoundError`) instead of exiting, and rejects an
  unsupported suffix rather than falling through to a text parse that would
  silently yield an empty model.  Exported from `fea_toolkit.io`.
- **`Selection.from_string(expr)`** (new classmethod): the `KEY=VALUE`
  grammar (clauses separated by `;` or whitespace, values by commas; `type`
  values case-insensitive; `z=LO:HI`) now lives with the class it builds,
  along with `SELECT_KEYS` / `SELECT_KEYS_HELP`.  An unknown `type=` value is
  now an error instead of a warning plus a selection that matches nothing.
- **`examples/view_model.py`** shrank accordingly: `parse_selection`,
  `_canonical_element_type`, the key tables and the JSON dispatch are gone;
  `load_model` is a thin wrapper turning loader exceptions into `sys.exit`.
  Its only remaining policy helper is `check_result_supported`.

**Tests.** New `tests/test_model_loader.py` (text, raw-table JSON, codec
`SAPModelData` / `MeshModel`, newer schema, malformed / unrecognised JSON,
unsupported suffix, missing file) mirrors the new module;
`TestSelectionFromString` in `tests/test_sections_selection.py` takes over the
grammar tests, leaving `TestViewModelSelectionExpression` with the CLI
warnings / exit behaviour only.

**Validation.** Full suite 1706 passed, 2 skipped, 2 xfailed; ruff clean.
CLI verified on the benchmark
model: `.s2k`, raw-table JSON and codec JSON all resolve
`--select "constraint=Fix"` to 65 joints; `--select "type=bogus"` and an
unsupported suffix both exit with a clear message.

## DONE (2026-09-17 — `Selection.filter_model`: node-scoped subsets + constraint data)

**What.** Reviewing the constraint-selection work surfaced two gaps in
`filter_model`:

1. **Node-only selections returned an empty model** (a documented
   limitation).  Because `constraints` is inherently joint-only, that
   limitation became a silent trap: `Selection(constraints=['Fix'])`
   `.get_node_ids(md)` returned the joints while `.filter_model(md)`
   returned nothing.
2. **Constraint data was dropped from the subset**, so the "self-contained
   subset" was not self-contained: a subset exported to Rhino lost its
   `SAP_Constraint` user strings, and re-selecting by constraint on the
   subset found nothing.

- **Node-scoped selections.** `filter_model` now includes the joints the
  selection names in its own right — `element_types` naming `Node`, or a
  joint-only criterion (`constraints`).  Nodes merely *eligible*
  (`element_types is None` with only element criteria) still enter as the
  endpoints of the selected frames / areas, so a section filter cannot drag
  in every node (`_selects_nodes_explicitly()`).
- **Constraint data carried.** The subset keeps `constraint_assignments`
  pruned to the selected joints, the `constraints` definitions they
  reference, and `area_edge_constraints` for the selected areas.
- **Workflow.** `plot_mesh(subset, highlight_selection=Selection(
  constraints=[...]))` now highlights the same joints inside a subset —
  verified on the benchmark model: a 12-frame subset around the `Fix` group
  highlights 11 of its joints, and the node-only subset (65 joints, 0
  frames) round-trips.

**Tests.** `TestConstraintSelection`: joint-only subset, restraints /
joint loads carried, constraint data pruned, re-selection on the subset,
node-scoping by element type.  `TestSelectionFilterModel`: element criteria
do not drag in every node.  Full suite 1700 passed, 2 skipped, 2 xfailed.

## DONE (2026-09-17 — codec payload is stamped with a schema-version marker)

**What.** The model-codec JSON was identifiable only by its `__type__` key and
carried no version, so a future layout change could be silently mis-decoded —
and the `MODEL_SCHEMA_VERSION` docstring claimed a version that was never
actually embedded.  This stamps the codec payload and validates it on read.

- **`io/model_codec.py`**: new `SCHEMA_KEY = "__schema_version__"`;
  `model_to_dict()` adds it (top level only, so nested dataclasses stay
  clean), and `dict_to_model()` / `json_to_model()` validate it via
  `_check_schema_version()` — absent → treated as v1 (layout unchanged);
  invalid (non-int / < 1) or newer than `MODEL_SCHEMA_VERSION` → `ValueError`
  naming the newer version.  The key is dunder-prefixed so it can never
  collide with a real model field in the flat payload.
- **Layering**: the codec `__schema_version__` versions the *model-object*
  layout; the stage/results `schema_version` array versions the *file*
  layout.  Documented in `docs/json_serialization.md` and
  `docs/model_stage_file.md` (and the codec module docstring).
- **`view_model.load_model()`** now routes to the codec on
  `__schema_version__` **or** `__type__` (legacy codec files keep working).
- **Follow-up flagged as P18** (resolved 2026-09-17 — see the *results NPZ
  schema-version marker* DONE entry): the plain `.npz` results archive carried
  no version marker (the stage file did).

**Tests.** `tests/test_model_codec.py::TestSchemaVersioning` (marker present,
absent on nested dataclasses, legacy decodes, newer + invalid rejected);
`tests/test_viz_model.py` (header in a codec JSON, newer snapshot refused by
`load_model`).

**Validation.** Full suite 1694 passed, 2 skipped, 2 xfailed; ruff clean.

**What.** The viewer ingested only `.s2k` (text) and `.npz` (archived results),
so the two JSON model representations the toolkit already produces were
unreachable from the CLI.  Handing one to `view_model` was worse than a
refusal: it fell through the text path, found no `TABLE:` lines and produced an
**empty model silently** — the trap `docs/json_serialization.md` warns about.

- **`examples/view_model.py`**: new `load_model(path)` recognises
  - `.s2k` / `.$2k` — parsed as before;
  - **raw-table JSON** (`SAP2000Parser.to_json()`), whose tables are restored
    and the model rebuilt exactly as from text, so constraints, sections,
    loads and every viewer option behave identically;
  - **model-codec JSON** (`model_codec.model_to_json()`), decoded with
    `json_to_model()`, which selects `SAPModelData` or `MeshModel` from the
    payload's top-level `__type__` key (no `cls=` needed).
  The payload shape is validated before dispatch: a dict that is neither a
  `__type__` snapshot nor a `{table: [rows]}` cache exits with a message
  naming both writers, instead of silently loading nothing.
- **`check_result_supported()`**: a `MeshModel` snapshot is already meshed, so
  it is accepted for `--result mesh` and refused (with an explanatory message)
  for the analyses, which need SAP2000 input to build from.
- CLI help, the module docstring and `examples/README.md` document the three
  model inputs; `docs/json_serialization.md` gains the viewer row.

**Tests.** `tests/test_viz_model.py::TestViewModelJsonInput`: raw-table cache
(loads the `sample.json` fixture), codec round-trip of an `SAPModelData`
(loads back `==`), codec `MeshModel` snapshot, unrecognised JSON, malformed
JSON, and the mesh-only restriction.

**Validation.** Full suite 1687 passed, 2 skipped, 2 xfailed; ruff clean.
End-to-end off-screen on the benchmark model: the raw-table JSON, the
`SAPModelData` snapshot and the `.s2k` all report
`Selection overlay (yellow): 0 frame(s), 65 node(s), 0 area(s).` for
`--select "constraint=Fix"`; the `MeshModel` snapshot renders the 1261-element
mesh and refuses `--result static`.

**What.** Constraint groups were viewable only through the bespoke
`--highlight-constraint` (red), not through the toolkit's general query
language — so a constraint could not be *selected* the way sections, materials,
groups and elevation bands can.  This adds `constraints` to
:class:`~fea_toolkit.model.selection.Selection`, which makes constraint
membership a first-class criterion for the viewer **and** for every other
`Selection` consumer (analysis filtering, reporting).

- **Query.** `model/selection.py`: new `constraints: Optional[list[str]]`
  field, matched by `_match_constraints()` against
  `model.constraint_assignments` (joint id → constraint name), so `BODY`
  rigid bodies, `DIAPHRAGM`, `EQUAL` and `WELD` groups all resolve through
  the same table and the constraint type never needs to be known.
- **Semantics.** A *joint* constraint is a Node-only attribute, so setting
  the criterion **excludes every frame and area** (`_frame_matches` /
  `_area_matches` return `False`).  This matters: ignoring it for
  elements — the treatment `section` / `material` get on nodes — would make
  `Selection(constraints=['Fix'])` select the *whole* model whenever the
  constraint set was the only criterion.  AND/OR composition is unchanged
  (multiple names are alternatives; other criteria narrow further).
- **Source dependence.** Resolution needs `constraint_assignments`, which
  `SAPModelData` (and `ResolvedSource`) carries but `MeshModel`, a builder
  and NPZ archives do not.  `get_node_ids()` on such a source simply matches
  nothing, while the viewer's `_selection_id_sets()` **raises** a clear
  `ValueError` rather than overlaying nothing — the same contract the
  `story` criterion already uses.  All three input forms that build an
  `SAPModelData` (`.s2k`, raw-table JSON via `from_json()`, model-codec JSON
  via `json_to_model()`) therefore support it unchanged.
- **CLI.** `examples/view_model.py`: `--select` gains the `constraint` /
  `constraints` keys, e.g. `--select "constraint=Fix"`.  Two honesty
  warnings: `constraint=` combined with `type=` excluding `Node` ("matches
  nothing"), and `constraint=` combined with `section` / `material` / `z`
  (ignored for a node-only selection).  `--highlight-constraint` is
  unchanged and remains the red-ink convenience for the same joints.

**Tests.** `tests/test_sections_selection.py::TestConstraintSelection`
(resolution by name, type-agnostic DIAPHRAGM, OR across names, AND with
element ids / groups, unassigned + unknown names, frames/areas excluded,
MeshModel matches no joints, `filter_nodes`).  `tests/test_viz_model.py`:
overlay of the assigned joints as yellow dots, the resolver `ValueError` on a
MeshModel source, and the CLI key / alias / warnings.

**Validation.** `tests/test_sections_selection.py` 77 passed;
`tests/test_viz_model.py` 87 passed; ruff clean.  End-to-end off-screen render
of the benchmark `.s2k`:
`--result mesh --select "constraint=Fix" --node-labels` →
`Selection overlay (yellow): 0 frame(s), 65 node(s), 0 area(s).` — the same 65
joints `--highlight-constraint Fix` reports, now through the general
Selection path.

**What.** ``examples/view_model.py`` could highlight *sections* and *constraint
groups*, but there was no way to pick elements/nodes with the toolkit's own
:class:`~fea_toolkit.model.selection.Selection` criteria (sections, materials,
groups, IDs, elevation band) and see them in the 3D view.

- **Plotting.** ``plot_mesh()`` (and ``compare_meshes()``, per source) gains
  ``highlight_selection`` — a ``Selection``, a sequence of them, or an explicit
  ``{"frames": [...], "nodes": [...], "areas": [...]}`` mapping for a
  model-less NPZ dict.  Matches are **overdrawn**, never removed: wide
  (``line_width=10``) half-opaque (``0.5``) lines over frame elements, large
  (``point_size=18``) translucent dots over nodes, translucent faces over
  areas — so frame-only, node-only and combined selections all work.  Colour is
  overridable via ``selection_color`` (default ``"yellow"``).
  ``plotting/viz_model.py``: new ``_selection_id_sets`` (resolve, model-backed
  or explicit IDs), ``_draw_selection_overlay``, ``_unique_nodes`` (extracted
  tag-dedup, shared with the ``node_colors`` path), ``_source_model`` and
  ``_expand_split_frames``.
- **Split-element IDs.** A parent ID reaches its children and a child ID its
  parent + siblings, so an ID selection works whichever space it names — and
  keeps working under ``collapse_to_parents=True``, where the children the
  selection resolves to are drawn as their parent.
- **Failure modes are loud.** A ``Selection`` on a data-dict source raises
  ``ValueError`` ("pass explicit IDs instead"); a non-``Selection`` entry raises
  ``TypeError``; the ``story`` criterion raises (it needs storey data this
  resolver is not given — use ``elevation_range``); a selection that matches
  nothing *rendered* warns instead of silently doing nothing.  Node matching
  uses the mapping key only — no OpenSees-tag fallback, since tags and SAP
  joint labels are different numbering spaces (a tag fallback would colour a
  wrong joint).
- **CLI.** ``examples/view_model.py``: new repeatable
  ``--select "KEY=VALUE[,VALUE ...][; KEY=VALUE ...]"`` (mesh view) with keys
  ``type`` / ``section`` / ``material`` / ``group`` / ``id`` / ``z``.
  ``type`` values are canonicalised (``frame`` → ``Frame``); clauses may be
  space- or semicolon-separated and values may contain spaces
  (``section=Slab 200mm``); bad keys/values exit with the list of valid keys.
  A Node-only selection with ``section`` / ``material`` / ``z`` warns that
  those criteria are ignored (``Selection`` matches nodes on type/id/group
  only).  NPZ archives say that ``--select`` needs a ``.s2k``.

**Tests.** ``tests/test_viz_model.py``: ``TestSelectionOverlay`` (frame lines,
node dots, combined, group-based node selection, area faces, colour override,
empty-selection warning, NPZ raises, explicit IDs, ``story`` rejected,
non-``Selection`` rejected), ``TestSplitElementSelectionExpansion``
(parent↔child expansion, resolved ID sets) and
``TestViewModelSelectionExpression`` (grammar, aliases, case-insensitivity,
space-separated clauses, error messages, node-only criterion warning).

**Validation.** Full suite ``1662 passed, 2 skipped, 2 xfailed``; ruff clean.
End-to-end off-screen render of the benchmark `.s2k`:
`--select "type=Frame; section=2xR3"` → ``Selection overlay (yellow): 40 frame(s),
0 node(s), 0 area(s).``; `--select "id=298"` → ``40 frame(s), 1 node(s)``
(frame 298 is 2xR3; joint 298 is a separate label space).

## DONE (2026-09-17 — `view_model`: highlight the joints of a SAP2000 constraint group)

**What.** `examples/view_model.py` could highlight *sections*
(`--highlight-section`), but had no way to show which joints belong to a
SAP2000 constraint group — the gap that made the benchmark `Fix` BODY
constraint (65 upper-deck joints tied as one rigid body) invisible in the
toolkit's own viewer.

- **Plotting.** `plotting/viz_model.py`: `plot_mesh()` /
  `_render_scene()` gain `node_colors` — an optional ``{node_id: color}``
  mapping drawn as a second, larger point cloud on top of the plain black
  markers.  It mirrors the existing `section_colors` API, but matches the
  **mapping key** (SAP joint label for an `SAPModelData` / NPZ source)
  rather than a tag, so no informal numeric fallback can colour the wrong
  node.  With `show_node_labels`, a highlighted node is labelled with that
  key and the others keep their OpenSees tag — the tag is a different
  number from the joint label a `.s2k` constraint table lists.  The
  tag-deduplication loop now keeps the mapping key alongside each unique
  node (`unique_keys`) to make the match possible.
- **CLI.** `examples/view_model.py`: new `--highlight-constraint NAME [NAME
  ...]` (mesh view) resolves each name against `md.constraints` and paints
  every joint in `md.constraint_assignments` for it red, reporting
  `Name (TYPE): n of m assigned joint(s) present in the model`.  The
  resolution is deliberately **type-agnostic** — `BODY`, `DIAPHRAGM`,
  `EQUAL`, `WELD`, … all read the same assignment table.  `--node-labels`
  was added at the same time (there was previously no way to label nodes
  from the CLI).  NPZ archives carry no constraint tables, so the option
  says so instead of silently doing nothing.

**Tests.** `tests/test_viz_model.py`: `TestNodeHighlighting` (spy on
`pv.Plotter.add_mesh` / `add_point_labels` — asserts the plain/coloured
split, that keys are node IDs not tags, and that a highlighted node is
labelled with its key) and `TestViewModelConstraintHighlight` (unused
option, BODY group resolution, multi-group union, unknown name, joints
absent from the model).

**Validation.** `tests/test_viz_model.py` 53 passed;
`tests/test_plotting.py` + `tests/test_main.py` +
`tests/test_renderers_pyvista.py` 52 passed.  End-to-end off-screen render
of `benchmark_model.s2k` with
`--result mesh --highlight-constraint Fix --node-labels`:
`Highlighting constraint 'Fix' (BODY): 65 of 65 assigned joint(s) present
in the model.`

## DONE (2026-09-17 — `model`: `remove_floating_nodes` drops the removed joints' own loads)

Review of `tests/test_sap_data.py` (the three floating-node tests) surfaced a
producer leak, not a test-only problem:

- **Bug.** `remove_floating_nodes()` appended the transferred `JointLoad`
  copies on the nearest connected node but left the floating node's *own*
  entries in `md.joint_loads` after deleting the node.  Load **application**
  skips unknown node ids (`opensees/_loads.py` → `if node is None: continue`),
  so the domain was correct, but `_mass_from_joint_loads()` keys by node id,
  so the same physical load was counted twice — once on the neighbour and once
  on the phantom id — inflating the reported seismic mass.  Measured with one
  -100 kN `DEAD` joint load on a floating node and `g = 9.81`: total
  20.39 → 10.19 model mass units after the fix.
- **Fix.** `model/geometry_mesh.py`: filter `md.joint_loads` for the removed
  node ids after the removal loop; docstring step 5 + `Modifies` line updated.
- **Tests.** `test_remove_floating_nodes_transfers_joint_loads_per_pattern`
  now asserts the exact final load list (nothing references the removed node)
  instead of filtering the stale entries out of the assertion; the same test's
  docstring records the deletion contract.  Opportunistic weakenings fixed
  alongside: `TestTrapezoidalForceSplit.test_split_at_midpoint` dropped a
  vacuous `or` (both segment ends are 10, so the OR was always true), and
  `test_concrete_rect_no_rebar` now asserts the exact patch count (5) rather
  than `>= 3`.
- **Validation.** `tests/test_sap_data.py` 109 passed; full suite 1626 passed,
  2 skipped, 2 xfailed.

## DONE (2026-09-16 — SAP2000 table-coverage detection: registry + drift guards)

**What.** The parser reads *every* table in a ``.s2k`` / ``.json`` into
``raw_tables`` and silently ignored anything it did not know — so a table
SAP2000 newly introduces (or one the toolkit has never handled) left no trace.
There was also no registry of which tables are deliberately skipped versus
genuinely missing.

**Delivered.**

1. **`io/table_registry.py`** — the registry and triage engine.  Every table is
   classified ``handled`` / ``known-gap`` / ``ignored`` / ``unhandled``;
   ``table_coverage()`` and ``unhandled_tables()`` expose it, and
   ``format_table_coverage()`` renders it.
2. **Three surfaces** (per the "Option 3" decision):
   - **parser warning** — ``SAP2000Parser.parse(warn_unhandled=True)`` logs
     each unrecognised table (off by default);
   - **review report** — a ``Table coverage`` section in both the text and
     Markdown reports, expanded with ``fea-review model.s2k --tables``;
   - **standalone command** — ``python -m fea_toolkit.io.table_registry
     model.s2k`` (console script ``fea-tables``); exits ``1`` when
     unrecognised tables are present, so it works as a CI gate.
3. **Drift guards** (`tests/test_table_registry.py`, 35 tests):
   - every table name the parser reads — extracted from `s2k_parser.py` by AST,
     covering exact reads, variant tuples, prefix families and inline tuples —
     must be registered.  *This is the same class of bug that let the parser
     read the cardinal point from the wrong table for several releases*;
   - every table in the committed fixtures must be known to the registry;
   - the generated registry block in `docs/parser_coverage.md` must match the
     code (`docs/_generate_parser_tables.py --check`).
4. **Docs** — `docs/parser_coverage.md` gained the table-coverage half
   (bucket definitions, the three surfaces, the drift guards) alongside the
   existing keyword register; its registry block is generated from the module.

**Found immediately.** Running it on the local models surfaced
`AREA SECTION PROPERTY - TIME DEPENDENT` as unhandled on the first pass — now
triaged as *ignored* (creep / shrinkage), which is exactly the intended
workflow: run the tool, triage the surprise, registry stays current.

**Verification.** All committed ``.s2k`` / ``.json`` fixtures are CLEAN
(``sample.split.json`` excluded — it is a toolkit-internal split dump, not an
SAP table export).  Full suite 1577 passed / 2 skipped / 4 xfailed.

## DONE (2026-09-15 — RS element-force extraction: the bulk recorder alternative, measured)

**Question asked.** Is there a bulk alternative to the per-mode extraction loop
(``n_modes × n_elements`` ``eleResponse`` calls), and what does the current one
actually cost?

**Answer — it exists, and it is slower.**  ``ops.responseSpectrumAnalysis``
processes **all** modes when ``-mode`` is omitted, and invokes every previously
defined recorder after each mode step, so one ``Element`` recorder captures the
whole ``mode × element × component`` block in a single pass.  That is the
documented path (OpenSees manual, "Example 3", first variant: *"called for all
modes.  Results are obtained from a recorder after the analysis."*).

Implemented as ``extract_element_rs_forces(..., extraction="per_mode"|"recorder")``,
also selectable through the builder config key ``element_extraction`` and the CLI
flag ``--rs-element-extraction``.  **``per_mode`` remains the default.**

**Measured** (benchmark model, 1263 active frame elements × 20 modes):

| Strategy | Time | Notes |
|---|---|---|
| ``per_mode`` | **0.09 – 0.47 s** | 25 260 ``eleResponse`` calls at ~7 µs each |
| ``recorder`` (text) | 0.72 s | 0.57 s writing 6.9 MB of 17-digit ASCII, 0.15 s parsing |

**Bit-identical.**  Parity is asserted by
``tests/test_workflows.py::TestElementRsForceExtraction`` (exact equality, both
``elasticBeamColumn`` and ``forceBeamColumn``), and the block-expansion rules are
pinned against ``_normalise_frame_response`` for 1/6/12/14-value responses so
truss models are handled too.

**The earlier "the per-mode extraction loop is the dominant cost" note was
wrong** — it had never been measured.  At ~0.1–0.5 s the extraction is not a
bottleneck on these models; the modal (eigen) pass dominates.  The recorder's
advantage is *call count*, not wall time, so it only pays off if per-call
overhead grows.

**The ``-binary`` recorder is broken — do not use it.**  20× faster to write
(0.029 s) but mode 1 is bit-exact while modes 2+ return **uninitialized
memory** (``-1.3e-152``, diffs to ``1.8e+308``).  Full contract and evidence:
``docs/dev_notes.md``.

Output is unchanged (same ``rs/elem_*`` block), so no archive re-export is
needed; the option only changes how the numbers are obtained.

## DONE (2026-09-14 — modal annotation: period + six-DOF participation, 1-based `--mode`)

**On-plot annotation.**  `plot_mode_animation` now draws the mode period and the
six-DOF mass-participation ratios as percentages, alongside the existing
`Mode N  T = … s` title:

```
Mass participation (%):
  X   0.03%    Y  25.30%    Z   0.00%
 RX   1.50%   RY   3.50%   RZ   5.50%
```

**Source of the numbers — OpenSees, never recomputed.**  `run_modal_analysis()`
stores `ops.modalProperties("-return", "-unorm")` as
`modal_result["modal_props"]`; the new public
`plotting.mass_participation_ratios()` reads the six `partiMassRatiosMX/MY/MZ`
and `partiMassRatiosRMX/RMY/RMZ` entries straight out of it.  No participation
factor, effective modal mass or `phiᵀMι` is computed anywhere in the display
path, and a test pins verbatim pass-through — a wrong reading here would be a
physics bug, not a cosmetic one.

**NPZ archives now carry all six ratios — but the mapping was duplicated.**
The `modal/*` block was produced by **two near-verbatim copies** of the same
collector: `unified_writer.collect_modal_arrays` (reached by `write_results`,
i.e. the model-review export that wrote the benchmark archive) and
`npz_writer._collect_modal` (reached by `write_results_npz` and
`stage_writer`).  Both mapped only `partiMassRatiosMX/MY/MZ`.  OpenSees had
always returned the rotational trio as well, so the omission was in the
extraction map, not the data.  Fixing only `npz_writer` left the review path
writing three columns, which is how the duplication was found; the two are now
one — `npz_writer._collect_modal` delegates to
`unified_writer.collect_modal_arrays`, and a test pins them in step.
`results_schema.MODAL_ARRAYS` lists the new keys.
**Archives written before this change omit `modal/{rx,ry,rz}_ratio`** — the
annotation then shows only X/Y/Z (absent DOFs render `--`, never a misleading
`0.00%`).  Re-export through the review path to get all six in the archive;
viewing a `.s2k` directly reads live `modalProperties()` and always shows six.

**1-based `--mode`.**  `examples/view_model.py` now presents modes 1-based
(`--mode 1` = first mode, and the default), matching the `Mode N` label and the
1-based `mode` field of the mass-participation records.  `mode_index()` converts
at the CLI boundary and rejects `--mode 0`; the Python API stays 0-based.

**Validation.**  Full suite `1519 passed, 1 skipped, 4 xfailed`; `ruff check` +
`ruff format --check` clean; `mkdocs build --strict` exit 0.  Verified against
the real benchmark archive: `--mode 1` → `Mode 1  T = 0.3552 s` with
`X 0.03% / Y 25.30% / Z 0.00%`; `--mode 5` → `T = 0.2272 s`.

## DONE (2026-09-14 — mode-shape amplitude + frozen animation fix, PyVista API audit)

**Two viewer bugs reported together.**  The `84d747b` mode-shape normalisation
left the exaggeration too large, and the mode-shape animation only repainted
when the user clicked or dragged.

**Amplitude** (`f1f092f`).  `plot_mode_animation`'s `scale` is a percentage of
the model's largest bounding-box dimension; the default moves **10 → 5 %**
(3.9 m peak on the 78 m benchmark model, previously 7.8 m).  `--mode-scale`,
`show_modal` and `show_rs` follow.  Verified exactly: the default gives a
0.200 peak on the 4-unit test span (5.00 %) versus 0.400 (10.00 %) before.

**Frozen animation** (`f1f092f`).  `_add_animation_timer` called
`plotter.add_timer_event(max_steps=..., interval=..., callback=...)`.  No
PyVista release ever accepted `interval` — the keyword has been `duration`
since `add_timer_event` was introduced in 0.43 (PR #4839) — so the call raised
`TypeError` on every version, the fallback chain swallowed it, and the helper
silently landed on the low-level VTK `AddObserver("TimerEvent")` path.
PyVista's own `Timer.execute` calls `iren.GetRenderWindow().Render()` after
each tick (PR #5618); the raw VTK observer does not, so mesh geometry was
updated in memory but never repainted — hence "redraws only on click".

Fix: call the documented `duration=` keyword, and return whether PyVista's
timer took over (`True`) or the non-rendering VTK path was used (`False`) so
`plot_mode_animation` renders explicitly only in the latter case — no
redundant render at 60 Hz on the happy path.  Verified against the installed
PyVista 0.48.1: a single `add_timer_event` call with kwargs
`['callback', 'duration', 'max_steps']` succeeds and the helper returns `True`.

**Upstream API audit (this is the second time this API bit us).**  Read the
real source rather than inferring: the callback receives **exactly one**
argument, `step`, in 0.43, 0.44 and `main` — the `(step, plotter)` claim in
`viz_common.py` and `TestAnimationTimerCallbackArity` was **never true**, and
the two phantom strategies (`interval`, and "no duration kwarg") defended
against APIs that do not exist.  Both are removed; the verified contract,
with citations, is now recorded in `docs/dev_notes.md`.  The arity adapter is
kept but re-documented honestly — its only load-bearing rule is truncating
the `step` PyVista always supplies so `animate_pushover_deformation`'s
zero-argument `_timer_callback` does not raise `TypeError`.

**Prevention (round 2).**  The fix was only half the job — the contract also
had to land where contributors and agents actually look.  `docs/dev_notes.md`
holds the evidence table and the two lessons; `.clinerules` gains anti-pattern
13 (*never guess a keyword to satisfy a `TypeError`*) plus a new §12
*Third-Party API Assumptions*, whose §12.1 pins the timer contract; and
`docs/llm_guide.md` gains the same summary under Visualisation plus a
Quick-Debugging entry for "animation only redraws on click".  Two tests now
exercise the contract on the **installed PyVista** rather than a fake
(`test_real_pyvista_native_timer_is_used`,
`test_real_pyvista_timer_passes_step_and_renders_each_frame`): they register the
adapter on a real `pv.Plotter`, fire a real `TimerEvent`, and assert that the
callback receives the step count and that a frame was rendered per step — so a
renamed `duration` keyword or a dropped `Render()` fails loudly instead of
silently degrading onto the VTK path.

**Validation.**  Full suite `1508 passed, 1 skipped, 4 xfailed`;
`mkdocs build --strict` exit 0; ruff clean.  New tests assert *which keyword*
is passed (`test_modern_pyvista_uses_duration_kwarg`,
`test_pyvista_signature_mismatch_falls_back_to_vtk`) — the gap that let the
original bug through, since the old fakes accepted any keyword.

## DONE (2026-09-13 — CLI API listing, rhino/io/plotting hardening)

**CLI (`python -m fea_toolkit`).** Added a lazy API listing that enumerates
`__all__` across the package and subpackages without importing the optional
backends (`8131293`, `ca2fb82`); alias re-exports are resolved by their
original imported name (`5637ac5`), filtered `--details` listings stay
lazily loaded (`7a326e4`, `0094683`), and a failed `--details` import is
reported inline and skipped rather than aborting the run (`ed25e90`).

**Rhino export.** Added swept-Brep handling, docstrings and ETABS guards
(`c785738`) and corrected the model-import data flow (`be0dbaa`).

**I/O.** File choosers now offer the accepted model formats and no longer
clobber the JSON cache (`2750dac`); docs/CLI help aligned with the accepted
formats (`533e253`) and covered by tests (`34b623b`).

**Plotting.** `view_model()` gained mesh-view options and a
`section_colors` passthrough (`15afbd8`); mesh-only options now warn when
ignored for static/modal NPZ inputs (`aa7df29`).

**Docs.** Silenced both MkDocs 2.0 notices and fixed a broken
`rhino_export` anchor (`e0acae0`); recorded the pinned docs toolchain and
the MkDocs 2.0 / ProperDocs decision as P15 (`5df3144`).

## DONE (2026-08-26 — area-load distribution fix + load-verification restore)

**Project A v3 report / static-load verification.** The two-stage
migration broke `load_pattern_totals()`/`static_load_verification()`:
`load_totals` became a scalar magnitude populated only by
`create_loads()`, which was never called → the verification always raised
`KeyError: 'Load Pattern'` and the self-weight check passed vacuously
(0/0).  Restored v1 semantics (per-pattern per-component applied totals
= self-weight + gravity + joint + distributed) and re-verified against
the legacy builder's formula.  Also fixed a stale-`ni`/`nj` bug that
made the distributed-load applied totals omit the element-length factor.

**Area-load distribution (nearest-supported-edge partition).**
`convert_area_loads_to_edge_loads()` used a centroid rule that produced
exactly **2×** the panel load on fully-supported panels and silently
dropped load on panels with unmatched edges (Project A Wind +X was
carried at +78 %).  Replaced with a Voronoi / nearest-supported-edge
partition that reproduces the standard 45° yield-line pattern for
rectangles (long edges 75 % / short edges 25 % on a 2:1 panel), reduces
to the one-way rule for two opposite edges, honours SAP's `OneWay` flag,
conserves the total exactly (Σ tributary areas ≡ panel area) for any
combination of supported edges, and warns when a panel has no supported
edge.  Area gravity loads are now accumulated into the applied-load
totals (they were applied via `ops.load` but never recorded → spurious
2.1 % / 19.7 % gravity "mismatch" warnings); DEAD/DEAD SDL/LL now show
Δ = 0.0 and the Project A wind loads are exact `P × A`
(2953 kN = 3.04 kN/m² × 971 m²).  SAP "AREA LOADS - UNIFORM TO FRAME"
(OneWay/TwoWay) is now parsed and routed to the edge partition;
plain "AREA LOADS - UNIFORM" on shell elements goes to the panel's own
nodes (create_shells=True), matching SAP's Uniform-(Shell) semantics.

**Impact on published results:** Project A Wind ±X 5265 → 2953 kN,
Wind ±Y 587 → 395 kN; Project B LL (all 124 loads are area-uniform
`Gravity`) reduces accordingly.  `project_a_v3.h5` and `project_b_v13.h5`
re-exported.  Tests: `tests/test_area_load_distribution.py`
(conservation for 4/3/2/1 supported edges, 45° split, OneWay flag,
no-edge warning, shell nodal-pressure path).

## DONE (2026-08-24 — Tier 2 batch: pushover solver tuning P3, CSM bilinearisation P4)

- **P3 — pushover solver tuning (empirical pass).**  Empirically
  re-validated the pushover primary solver settings against both Gap-4
  benchmarks.  Findings: (1) the documented `1e-4 / 20` contract was
  **never actually effective** — `PUSHOVER_SOLVER_DEFAULTS` (1e-6/10)
  pre-fills the config, so the `.get(key, 1e-4)` fallback could not fire;
  (2) making `1e-4/20` effective **breaks the Duong flexure-only
  forceBeamColumn pushover** (element state-determination divergence),
  while `1e-6/10` converges every validated benchmark (V&E, Duong,
  RC/steel/LayeredShell).  **Conclusion:** the validated pushover default
  is the general `NormDispIncr 1e-6 / 10 / Newton`; looser tolerances
  (e.g. 2e-4/1000) remain an explicit per-model opt-in.  The stale
  `1e-12` fallback-tolerance guard was audited (clean — only benign
  geometry guards).  The `_PUSHOVER_RC_DEFAULTS` (analysis/base.py) RC
  preset now carries an empirical caveat.  Docs corrected in
  `docs/archive/deprecation_plan.md` §5 and the `run_pushover_analysis` comment.
- **P4 — CSM bilinearisation real-benchmark validation.**  Applied
  `bilinearize_rc()` to the real V&E capacity curve: **S_dy ≈ 14 mm
  (spectral displacement, model length units), equal-area exact**, and — the
  key claim — the yield does **not** snap to the cracking transition (~2 mm
  spectral displacement).  The 0.5–1 % rebar-yield band is a roof-drift
  threshold, so it is not compared directly against spectral `S_dy`; the
  yield sits below it because the current model
  curve keeps hardening to 155 mm (no peak; conservative direction).  The
  band re-check is folded into P5 (once the post-peak descent gives the
  curve a real peak).  Regression test
  `tests/test_rc_benchmark.py::test_bilinearize_rc_real_curve`.  Recorded
  in `docs/archive/deprecation_plan.md` §6 and `docs/csm_bilinearization.md`.
- **P5 partial — nonlinear-shear mechanism validated; V&E descent open.**
  Empirically confirmed `aggregate_shear = "nonlinear"` is inert on the
  shear-strong (flexure-critical) V&E frame (peak 348 vs 353 kN, curve
  still rising), while the same mechanism reproduces ≥ 15 % post-peak drop
  on the shear-critical Duong frame.  The V&E descent is a flexure-
  softening (concrete crushing / bond-slip) phenomenon — documented as the
  remaining P5 increment.  New test
  `tests/test_rc_benchmark.py::test_nonlinear_shear_variant_stays_in_band`
  locks in the in-band, converged nonlinear-shear result (with the
  documented centreline-variant gravity fragility).

## DONE (2026-08-24 — review round 2: runner split, solver-test restore, material-key docs)

Second code-review round (remaining findings M1/M3/M4/L1–L6) — commit `4b53a0f`.

- **M4 — `_runners.py` split (2,645 → 27-line facade).**  Runner logic is
  split into per-analysis-type mixins: `_runner_static.py` (885 lines —
  static analysis, seismic masses, extraction), `_runner_modal.py` (236),
  `_runner_rs.py` (505), `_runner_pushover.py` (1,074); `_runners.py` is now
  a facade combining `RunnerMixin(Static, Modal, Rs, Pushover)`.  All 28
  methods extracted byte-identically (verified via AST diff; only the M3
  edit differs).
- **M3 — pushover honours a configured `solver_test_type`.**  The primary
  setup and the post-fallback restore in `run_pushover_analysis()` now use
  `_test_type` (from config, default `NormDispIncr`) instead of hardcoding.
- **M1 — material key convention documented.**  `scale_material_dict()`
  docstring now spells out the SI-lowercase key style vs the camelCase
  `Material` dataclass trap and the SI(Pa)→model-units value convention.
- **L1 — `_mass_g` initialised to `None`** (was hardcoded `9.81`; overwritten
  by `compute_seismic_masses()` via `g_from_units`).
- **L2 — stale README typings prose removed** (Approach A section).
- **L3 — `readme = "README.md"` restored** in `pyproject.toml`.
- **L4 — nested `src/fea_toolkit/fea_toolkit.egg-info` removed.**
- **L5 — `examples/`, `docs/_*.py`, `docs/references/` ruff-formatted.**
- **L6 — empty `tests/data/` directory removed.**
- Validation: full suite `1096 passed, 4 xfailed`; ruff clean; mkdocs strict green.

## DONE (2026-08-24 — review-driven fixes: ground-motion units, model-layer ops)

Code-review round (findings H1/H2/M2) — commit `f1c278f`.

- **H1 — `io/ground_motion.py` canonical SI units.**  PEER
  `read_peer_record()` converts g → m/s² at read (`DEFAULT_GRAVITY_MS2`);
  `record_summary()` Arias intensity uses the SI constant instead of a
  hardcoded `9.81`.  All record readers/processors now share one unit
  system (m/s²).  New `tests/test_ground_motion.py` (5 tests) locks in the
  conversion and the Arias/PGV magnitudes.
- **H2 — model subpackage restored to OpenSees-free.**  `model/stories.py`
  no longer imports `ops` at module level (`plot_stories()` uses a
  function-local import for its `ops.wipe()`); the dead-but-exported
  `global_to_local_distributed_load` moved from `model/geometry_core.py` to
  `opensees/_loads.py` and is re-exported from `fea_toolkit.opensees`.
- **M2 — `numpy>=2.0`** declared in `pyproject.toml` (the codebase uses the
  NumPy 2.0 `np.trapezoid` API).
- Sequencing update: the Gap 4 Vecchio & Emara benchmark is complete, so
  P3/P4 are unblocked (their wording above is updated).
- Validation: full suite `1096 passed, 4 xfailed`; ruff clean.

## DONE (2026-08-24 — P1 force-diagram unification, Phase B)

Milestones 1–4 of `docs/force_diagram_unification.md` landed; milestone 4
(wrapper removal) was completed on 2026-08-24 (the four legacy wrappers were
removed in the deprecation cleanup).

- New `plotting/force_diagram.py` (642 lines): `ForceDiagramData` canonical
  intermediate, `_resolve_source()` input normaliser, unit resolution
  (explicit args → builder/model units → in-memory `"units"` → NPZ
  metadata), and the unified `plot_force_diagram()` dispatcher — infers
  `kind` (`"rs"` via the `z_mid` marker) and 2D-vs-3D from the input shape,
  with manual overrides; normalises `quantity` key styles (`'My_i'`/`'My'`).
- Naming decision (resolves `docs/archive/deprecation_plan.md` Phase B):
  **`plot_force_diagram`** is the unified dispatcher; `plot_force_diagram_3d`,
  `plot_rs_force_diagram`, `plot_npz_force_diagram`, `plot_npz_moment_3d`
  were thin signature-preserving wrappers over it and were **removed
  2026-08-24** (deprecation cleanup — `docs/archive/deprecation_plan.md` Phase B).
- The hardcoded `kN`/`m` axis fallbacks in the 2D/3D paths are gone — units
  always derive from the source; the 2D matplotlib path imports no PyVista.
- Tests: 11 `TestForceDiagramUnified` cases (input equivalence Builder/dict/
  NPZ, RS list-vs-dict, unit propagation incl. explicit override, dispatcher
  classification, wrapper call patterns) in `tests/test_force_diagram.py`.
- Docs: `docs/force_diagram_unification.md` status → implemented; the NPZ
  force-array orientation contract (component-keyed arrays vs the
  element-keyed `extract_static_element_forces()` dict, key-rename table,
  transpose recipe) documented in the doc + the `plot_force_diagram` module
  docstring.
- Validation: full suite `1090 passed, 4 xfailed`; `mkdocs build --strict`
  green; ruff clean.

## DONE (2026-08-24 — P2 large-file splits)

The three largest modules were split behaviour-preservingly — pure
move-refactor, one commit per split, full suite green after each, no
public-name churn (facade modules re-export every moved name).

- **`plotting/viz.py` (5.4k → 139-line facade)** — commits `4fb28b4`:
  - `viz_common.py` — shared low-level helpers (isometric view, colour
    mapping/legends, animation timers, `_NPZ_TYPES`/`_DEFAULT_HINGE_CMAP`).
  - `viz_model.py` — model / mesh / deformed / modal / building /
    comparison viewers (`plot_mesh`, `plot_deformed_displacement_3d`,
    `plot_mode_animation`, `plot_model_comparison`, …).
  - `viz_pushover.py` — hinge / shell-damage / envelope / animation /
    capacity-curve plots.
  - `viz_forces.py` — 3D force-diagram renderer + legacy 3D entry points.
  - `force_diagram.py` keeps the unified 2D/RS dispatcher; its lazy imports
    now target the new modules (both sides function-local → no cycle).
- **`model/geometry.py` (3.9k → 83-line facade)** — commit `e5b0382`:
  - `geometry_core.py` — vector/orientation math (local axes, interp,
    `SpatialGrid`, polygon area).
  - `geometry_frames.py` — frame-element splitting, load redistribution,
    rigid end offsets.
  - `geometry_mesh.py` — area meshing, overlap/constraint-edge detection,
    wall/slab intersection.
- **`opensees/analysis_builder.py` (7.4k → 2.6k facade)** — commit
  `a4ff43f`: `AnalysisBuilder` is now a facade class with mixin bases:
  - `_materials.py` — `MaterialMixin` (uniaxial + nD materials).
  - `_sections.py` — `SectionMixin` (frame/shell sections, layered shell).
  - `_elements.py` — `ElementMixin` (frame/wall/shell elements, braces,
    lumped hinges).
  - `_runners.py` — `RunnerMixin` (analysis execution, mass computation,
    result extraction/serialization) + `_normalise_frame_response` /
    `_record_step`.
  - Follow-up (commit `2dc86b4`): the facade was further slimmed to a
    476-line facade class — `_constraints.py` (`ConstraintMixin`),
    `_loads.py` (`LoadMixin`) and `_limit_state.py` (`LimitStateMixin`)
    now host edge constraints/nodes/restraints, load creation/gravity
    axial derivation/rigid diaphragms, and the Elwood limit-state columns
    respectively.  Final bases: `AnalysisBuilder(RunnerMixin, ElementMixin,
    SectionMixin, MaterialMixin, LoadMixin, LimitStateMixin,
    ConstraintMixin)`.
- Tests: `tests/test_element_properties.py` patches `_materials.ops` (the
  `RecordingOpenSees` capture target moved with the code).
- Validation: full suite `1091 passed, 4 xfailed` after each split; ruff
  clean.

## DONE (2026-08-24 — docs build repair + site restructure)

- **Strict docs build green again** (`mkdocs build --strict`): the
  `check_brace_buckling()` `Warns:` docstring had its continuation lines at
  the same indent as the `UserWarning:` entry, so griffe parsed each line as
  a new `'warning: description'` item and failed the CI gate.  Re-indented
  them, plus four more latent "Confusing indentation" docstring sections
  (`s2k_parser.SAP2000Parser` reinf tables, `csm.check_modal_pushover_mode`,
  `analysis_builder._normalise_frame_response` / `_record_step`,
  `viz._resolve_pushover_data`).
- **CI**: Actions bumped to node24 (checkout@v7, setup-python@v7,
  upload-pages-artifact@v5, deploy-pages@v5) + `actions: read` permission.
- **Site restructure**: `docs/_link_mapper.py` hook now renders the
  repo-root `README.md` as the site home (repo-root-relative links remapped
  for the built site); the auto-generated docs index was renamed
  `docs/README.md` → `docs/documentation_index.md`; `docs/index.md` added;
  helper scripts (`_*.py`) excluded from the rendered site.
- **Register note**: `docs/_pending_work.md` remains an internal (non-nav)
  doc excluded from the auto-generated index; `README.md` filename
  references in P6/P7 now mean the **repo-root** README.

## DONE (2026-08-21 — analysis-manager simplification)

- Removed the `Analysis` ABC + `AnalysisManager` (incl. `analysis/manager.py`).
- Converted the five wrapper classes to module-level functions
  (`run_modal_analysis`, `run_static_analysis`, `run_response_spectrum_analysis`,
  `run_pushover_analysis`, `run_nonlinear_dynamic_analysis`).
- Collapsed the triplicated linear-elastic default dicts into
  `_LINEAR_ELASTIC_DEFAULTS`.
- Relocated capacity code: `shear_capacity.py` + `elwood_limit_state.py`
  moved into `capacity/`; `brace_buckling_check()` moved to `model/checks.py`
  (now delegates to `check_brace_buckling()`).
- Moved the analysis runners out of `io/report.py` into
  `analysis/linear.py` (`run_linear_cases`, `static_load_verification`,
  `wind_sanity_check`).
- Consolidated `io/analysis_log.py::AnalysisLog` into `io/log.py`.
- Rewrote `generate_report()` as an explicit pipeline sequence.
- Full suite: 1038 passed, 4 xfailed.

## DONE (deprecation-programme Phase 3 — removal PR, 2026-08-21)
- Removed the 9 deprecated plotting functions from `plotting/viz.py`
  (`plot_model_3d`, `plot_deformed_3d`, `plot_rs_deformed_3d`,
  `plot_mode_3d`, `plot_static_moment_3d`, `plot_static_shear_3d`,
  `plot_static_axial_3d`, `plot_static_force_diagram`, `plot_force_diagram`)
  and the private helpers used only by them (`_get_local_end_forces`,
  `_plot_moment_flags`, `_plot_moment_tubes`, `_add_reaction_arrows`,
  `_build_shell_geometry`).  `_build_deformed_mesh` kept (used by
  `plot_mode_animation`).
- Renamed `plot_force_diagram` → `plot_rs_force_diagram` (multi-format
  input — list or full `extract_element_rs_forces()` dict; unit-aware
  `force_unit` / `length_unit`; optional `both_ends`).
- Cleaned exports: `plotting/__init__.py` + root `__init__.py` no longer
  expose deprecated names; quick-start uses `plot_mesh` /
  `plot_deformed_displacement_3d`.
- Removed the 4 deprecated unit aliases from `model/sap_data.py`.
- Fixed stale `OpenSeesBuilder` docstring refs in `io/report.py`,
  `analysis_builder.py`, `viz.py`.
- RC pushover Tcl path reorganised: new `analysis/pushover_tcl.py`
  (`run_rc_pushover_tcl`); `analysis/pushover.py` is a thin dispatcher;
  `use_tcl_fallback` kept as an alternate backend (DeprecationWarning
  removed); shared `_build_rc_config` / `_resolve_modal_data` helpers.
- Restored `mkdocs build --strict` gate in `.github/workflows/docs.yml`.
- Updated `docs/archive/deprecation_plan.md` → complete (records Phase B:
  unify `plot_rs_force_diagram` + `plot_force_diagram_3d` +
  `plot_npz_force_diagram` into one unit-aware entry point).
- Validation: full suite `1010 passed, 4 xfailed`.

## DONE (documentation findings 1–10)
- archive/analysis_builder_migration_plan.md: rows 92 & 94 updated (UserWarning fallback; Mander ✅ Done).
- csm_bilinearization.md: S_dp print now "model length units".
- archive/csm_test_model_plan.md: 4-node single-storey geometry, beam "3", 20 kN/m DEAD load, control_node_tag=4; date 2026-08-01.
- mander_confinement_validation.md: NZSEE C5 row εsu = tie-steel ultimate strain.

## DONE (viz colormap + threshold unification — Findings 5&6)
src/fea_toolkit/plotting/viz.py:
- `_DEFAULT_HINGE_CMAP = "plasma"`.
- `_sample_cmap(points, cmap_name)` samples matplotlib colormap at [0,0.5,1.0]; fallback blue/yellow/red.
- `_rgb_to_hex(rgb)` helper added.
- `_ratio_to_color(ratio, max_r, cmap_name="plasma")` — 0.5 threshold, interpolated from cmap.
- `_add_hinge_color_legend(..., cmap_name="plasma")` — LUT built from sampled cmap.
- `plot_plastic_hinge_formation(..., colormap="plasma")` — docstring 0.7→0.5; colormap threaded to `_ratio_to_color` (3 call sites) and `_add_hinge_color_legend`.
- `plot_plastic_hinge_heatmap(..., colormap="plasma")` — docstring 0.7→0.5; colormap wired into `ListedColormap` via `_sample_cmap`/`_rgb_to_hex`; `bounds=[-0.5,0.0,0.5,1.0,2.0]`.
- `_sample_cmap` unused `import math` removed.
- **NOTE**: `_add_shell_color_legend`/`_ratio_to_shell_color`/shell docstrings still use 0.7 (intended: shells keep 0.7; frames unified to 0.5).

## DONE (remainder of batch — items 1–7 below)
1. **tests/test_viz_new_features.py** — smoke tests added for `_ratio_to_color`/heatmap:
   - `_ratio_to_color(0.0, 1.0) == _sample_cmap([0.0],"plasma")[0]`
   - `_ratio_to_color(0.5, 1.0) == _sample_cmap([0.5],"plasma")[0]` (boundary → yellow)
   - `_ratio_to_color(1.0, 1.0) == _sample_cmap([1.0],"plasma")[0]`
   - custom cmap e.g. "viridis" sampled same way; invalid name falls back.
2. **docs/pushover_results_storage_viz.md** — updated:
   - §4.1 heatmap color description: 0.7 → 0.5.
   - §4.1 "Yield detection": clarified ratio = |Mz|/peak|Mz| range-normalised (NOT Fy×S); relies on fiber force-deformation for RC/axial.
   - §4.5 `_add_hinge_color_legend`: documented `colormap` param (default "plasma"), 0.5 threshold shared with heatmap, alternates (viridis, cividis, turbo).
3. **Finding 7** — rc_rectangular_section_workflow.md unifies no-tie confinement fallback:
   - Shared constants `RC_NO_TIE_CONFINEMENT_FACTOR = 1.25`, `RC_NO_TIE_EPSC_FACTOR = 2.0` in utils.py.
   - builder.py (Tcl export) and analysis_builder.py now reference the same constants (no literal 1.3×).
   - Parity test `test_no_tie_confinement_fallback_parity` added in test_rc_pushover.py.
4. **Finding 8** — report_generation.md nonlinear_dynamic row verified: `analysis/nonlinear_dynamic.py` is fully implemented (NOT a stub) — row left accurate.
5. **Finding 9** — report_generation.md εc=0.006 note added (prose-only; code already used 0.006).
6. **Finding 10** — examples/sample_model.py UB300 → real UB305×165×40:
   - A = 2*bf*tf + (depth-2*tf)*tw = 0.00509434 m²
   - I33 = (bf·depth³ − (bf−tw)·(depth−2tf)³)/12 = 8.3935e-5 m⁴
   - I22 = (2·tf·bf³ + (depth−2tf)·tw³)/12 = 7.6559e-6 m⁴
   - Applied to both `make_sample_model()` and `make_nonlinear_sample_model()`.

## DONE (validation — all green)
- `python -m pytest tests/test_confinement.py -v --tb=short` → 35 passed
- `python -m pytest tests/test_model.py -k "pushover_to_adrs or bilinear or equal_energy or hardening" -v --tb=short` → 27 passed
- `python -m pytest tests/test_plotting.py tests/test_viz_new_features.py -v --tb=short` → 78 passed
- `python -m pytest tests/test_rc_pushover.py tests/test_workflows.py -v --tb=short` → 20 + 60 passed
- `python -m pytest tests/test_layered_shell.py tests/test_units.py -v --tb=short` → 112 passed
- `python -c "import fea_toolkit"` → OK

### Collateral test fixes
- `tests/test_workflows.py::test_static_self_weight_consistency`: expected self-weight 6280.0 → 3999.0569 N (UB300 area change: 0.00509434 × 78500 × 10).
- `tests/test_model.py`: removed two stale CSM tests (`test_pushover_to_adrs_missing_control_node`, `test_equal_energy_hardening_converges`) that asserted WIP-diff behavior from an uncommitted csm.py diff; no value retained.

## DONE (deprecation-programme Phase 2 — Gap 6, 2026-08-16)
- `model/csm.py`: new `bilinearize_rc()` — De Luca/Vamvatsikos 10 %-secant
  rule (elastic secant at 10 % of peak strength + closed-form equal-area
  yield).  Registered in `compute_performance_point(..., bilinearize_method=...)`
  under `"rc"` and `"de_luca_10pct"`; config key `elastic_fraction` (0.10).
- Exported via `fea_toolkit.model.__all__`.
- Tests (`tests/test_model.py`): `test_de_luca_recovers_exact_bilinear_knee`,
  `test_de_luca_rc_curve_yield_not_at_cracking` (tanh RC backbone — yield in
  rebar-yield band, equal-area exact), `test_compute_performance_point_accepts_de_luca_method`
  (dispatch), plus `bilinearize_rc` added to the shared empty/noisy/elastic/
  yield-before-peak loops.  Full suite: **878 passed, 4 xfailed**.
- Docs: `csm_bilinearization.md` §4, `archive/deprecation_plan.md` Gap 6 status,
  `archive/analysis_builder_migration_plan.md` RC-solver row, `llm_guide.md` /
  `README.md` / `viewer.md` deprecated-plot examples → replacements.

## DONE (deprecation-programme Phase 2 — Gap 4, 2026-08-16)
- **Joint-load application bug FIXED** — SAP2000 "JOINT LOADS - FORCE"
  were parsed and carried through the Preprocessor but `create_loads()`
  never emitted them to the OpenSees domain (silently dropped loads).
  Now applied; the gravity load/reaction sanity check includes joint
  loads + self-weight.  Regression test in `tests/test_rc_benchmark.py`.
- **Vecchio & Emara (1992) benchmark implemented** —
  `tests/test_rc_benchmark.py` `make_vecchio_emara_frame()` (one-bay,
  two-storey; 3500 mm span; 2000 mm storeys; 300×400 mm members; 4 No.20M
  top/bottom; No.10M @ 125 mm ties; f'c 30 MPa / fy 418 MPa; 700 kN/col).
  5 tests: joint-load regression, 155 mm protocol convergence, peak
  brackets experiment (ratio ≈ 1.5 documented), stiffness band
  (≈ 8.6 vs 6.1 kN/mm @ 50 mm), BEAM M-φ ≈ 195 kN·m vs Response-2000 206.
- **Flexure-only bias documented, not ±10%** — the fiber pushover
  overestimates peak (~1.5×) and stiffness (~1.4×) because it has no
  bond-slip / shear (~20% share) / distributed-cracking stiffness
  reduction; the frame-action axial (P ≈ −750 kN in beams) inflates the
  confined/hardening section capacity.  Elastic-to-first-yield range and
  section capacity are correct.  `archive/deprecation_plan.md` Gap 4 → 🟡 with
  the measured numbers.
- **Second pass (2026-08-16): element formulation was part of the bias.**
  Re-running the fibre rebuild on `forceBeamColumn` instead of
  `dispBeamColumn` drops the peak to ≈ 291 kN (0.88 × experimental) and
  the secant @ 50 mm to ≈ 5.6 kN/mm (0.93 × experimental) — inside the
  original ±10–15 % band with no calibration.  Added `aggregate_shear` /
  `shear_area_factor` / `fiber_element_type` config keys
  (`AnalysisBuilder`): `SectionAggregator` + elastic `GA_v` on Vy/Vz.
  Discovery: `dispBeamColumn` (Euler-Bernoulli) never engages section
  shear DOFs, so aggregation is inert for it (builder now warns);
  `forceBeamColumn` (flexibility-based) engages them.  The elastic shear
  term contributes only ≈ 0.2 % for these members — the experimental
  ~20 % shear share is a *cracked*-shear phenomenon.  New tests:
  `TestVecchioEmaraShearFlexibleVariant` (peak ratio [0.75, 1.15],
  secant [0.8, 1.2] × experimental, inert-with-warning regression).
- **Third pass (2026-08-16): rigid joint end zones close the strength/
  stiffness gap.**  Added preprocessor options `rigid_end_zones` /
  `rigid_offset_factor` / `rigid_offset_absolute` / `joint_extents`
  (auto-derive offset = 0.5 × intersecting member's depth) and builder
  option `rigid_link_mpc` (`ops.rigidLink` MPCs instead of stiff elastic
  links, which ill-condition under PDelta).  Fixed a latent bug: the
  orphan-node step dropped the joint nodes that only the rigid links
  reference.  The V&E benchmark (forceBeamColumn + rigid zones) now peaks
  at ≈ 353 kN (1.07 × experimental) with secant @ 50 mm ≈ 6.3 kN/mm
  (1.03 ×) — inside the ±10–15 % band.  Tests:
  `tests/test_rigid_end_zones.py` (14) +
  `test_rigid_end_zones_lands_in_acceptance_band`.
- **Follow-up (deferred):** nonlinear cracked-shear degradation / bond-slip
  springs to reproduce the experimental *post-peak descent* (the
  forceBeamColumn model plateaus ≈ 290 kN while the experiment softened
  after ≈ 50 mm); Vecchio & Balopoulou (1990) variant re-run once the
  shear model lands.
- Full suite: **905 passed, 4 xfailed** (882 + 8 benchmark + 14 rigid-end-zone + 1 rigid-benchmark tests).

## DONE (deprecation-programme Phase 2 — Gap 3, 2026-08-16)
- **3D-only policy documented** — `.clinerules` §3.11 (analysis is
  `ndm=3`/`ndf=6` by design; no `ndm`/`ndf` dispatch in the main workflow;
  2D OpenSees is test-only), `docs/llm_guide.md` §2 note + §6 rule,
  `README.md` overview bullet.  `archive/deprecation_plan.md` Gap 3 corrected
  (was wrongly marked "code complete" — the 2D/3D dispatch never existed).
- **3D RC validation** — `make_rc_frame_3d()` (single-storey 2-bay × 2-bay
  RC moment frame, genuine Y extent) + `tests/test_rc_3d.py`: geometry,
  symmetric X/Y modal periods, and 3D pushover convergence with yielding.
- **2D hand-check (tests-only)** — `tests/test_rc_2d_cantilever.py`:
  standalone `ndm=2` `forceBeamColumn` + `Lobatto` RC cantilever reusing
  `ConcreteRectangularSection.to_fiber_patches()` + C30/Rebar values;
  peak base shear within ±15 % of the ACI rectangular-block plastic moment.
- Full suite: **882 passed, 4 xfailed** (878 + 3 3D tests + 1 2D test).
- ~~The uncommitted `src/fea_toolkit/model/csm.py` WIP diff (63 lines: `_modal_participation` helper, peak_idx clamping, performance-point fallback period, control-node warning) remains uncommitted.~~ **RESOLVED (2026-08-16)** — the WIP was subsequently committed
  (`b29505d` CSM sign folding + performance-point robustness, `18caea7` effective-modal-mass terminology + all-rejected-modes ValueError, `f4a8c3b` require `nodal_masses`, `453ea90` mode-selection docs). The working tree is clean; the ~27 CSM/bilinearization tests in `tests/test_model.py` pass against the committed state. The `_modal_participation` helper, `peak_idx` clamping (`csm.py` `bilinearize_composite`), performance-point fallback period, and control-node warning are all present in `src/fea_toolkit/model/csm.py`.

## CURRENT CONCLUSIONS — 2026-08-04 (recorded, then confirmed against online docs)

### A. RC pushover convergence — tolerance sensitivity is real and expected
- v4/v5 hand-rolled push loop for the Project B stalls at ~0.006 m control
  displacement under the strict RC defaults (`NormDispIncr 1e-6`, 10 iter,
  `NewtonLineSearch`).  Relaxing to `NormDispIncr 1e-4` / 20 iter / `Newton`
  (as used by v4/v5/v6) converges reliably.
- **Online confirmation**: OpenSees manual (RC Frame Pushover Example, Berkeley
  Wiki) documents the same behaviour — forceBeamColumn + fiber models "do not
  always converge for the analysis options of choice", and the canonical
  pattern is a failure-fallback chain: `Newton` → `ModifiedNewton -initial` with
  a much larger iteration budget (1000) on failure, then resume `Newton`.
  The forceBeamColumn docs also note the element performs its *own* internal
  state-determination iteration (`-iter $maxIter $tol`, defaults 10 / 1e-12)
  *on top of* the global solver — so per-step cost and convergence sensitivity
  are intrinsically higher than for displacement-based elements.
- **Conclusion**: the relaxed solver settings in v6's `rc_config`
  (`solver_test_tol=1e-4`, `solver_test_max_iter=20`, `solver_algorithm="Newton"`)
  are the correct engineering choice for this model class, not a hack.

### B. CSM sign folding for -X / -Y pushes
- The uncommitted csm.py diff folds negative-direction pushes into the positive
  (S_d, S_a) quadrant via `np.abs`, because the pushover_to_adrs flow filters on
  non-negativity; a -X/-Y push previously produced an entirely filtered curve
  → "Too few valid data points in capacity spectrum".  The physical sign is
  recovered from the final control displacement and re-applied to
  `V_base`/`D_roof`; `plot_csm_4panel` also plots `abs()` ADRS arrays.
- **Conclusion**: correct and self-consistent — direction sign lives in the
  caller's label (-X/-Y), CSM iteration operates on magnitudes.

### C. `node_mass_overrides` for masonry mass
- `AnalysisBuilder.run_pushover_analysis(..., node_mass_overrides=...)` applies
  per-node mass scale factors (node-ID → multiplier) after
  `compute_seismic_masses()`, re-issuing `ops.mass()` so the OpenSees domain
  stays consistent.  This enables per-storey masonry mass corrections
  (`factor = 1.0 + m_storey_extra/m_seismic`) that a single global scale cannot
  express.  v6 computes these factors via `build_node_mass_overrides()`.
- **Conclusion**: approach is sound; note the override changes the *lateral load
  shape* under mass-proportional patterns as well as the dynamic properties —
  intentional for masonry.

### D. `ResponseSpectrum` — canonical demand-spectrum carrier
- New dataclass (`T`, `Sa`, `code`, `description`) with `from_gb50011()` and
  `from_arrays()` factories plus `interpolate()`.  `from_gb50011()` reproduces
  the existing `_gb50011_spectrum()` formulas (damping-corrected ascending
  branch, γ/η₁/η₂ from GB 50011 §5.1.5).  `pushover_rc_openseespy()` /
  `run_pushover_4dir()` / `PushoverAnalysis` now accept an injected spectrum
  instead of hard-wiring GB 50011.
- **Conclusion**: the pushover path is no longer code-locked to one design code
  (ASCE 7 / site-specific spectra can be injected via `from_arrays`).

### E. Mander confinement engine — validated, matches published Eq. 29
- `docs/mander_confinement_validation.md` documents formula-by-formula
  conformance to Mander, Priestley & Park (1988): closed-form confined strength
  Eq. 29 (`f'cc = f'c(2.254√(1+7.94 f'l/f'c) − 2 f'l/f'c − 1.254)`), ke for
  circular (Eq. 14) and rectangular (Eq. 22) sections, εcc (Eq. 4), ρx/ρy/ρs,
  cross-tie contributions.
- **Online confirmation**: Mander 1988 PDF (via itu.edu.tr mirror) reproduces
  Eq. 29 verbatim (the "[-1.254 + 2.254√(1 + 7.94f'l/f'c) − 2f'l/f'c]" form),
  and OpenSees Concrete01 docs confirm it is a Kent-Scott-Park model with
  exactly the four parameters the toolkit emits (fpc, epsc0, fpcu, epsU),
  i.e. the Mander f'cc / εcc feed the peak and the crushing point is the
  spalling endpoint — matching the toolkit's `ecu_max` cap (default 0.025;
  NZSEE C5 uses 0.05, configurable via `confined_ecu_max`).
- **Conclusion**: no code changes required; validation doc is accurate.

### F. v5 material-tag bug — fixed upstream
- `local/check_v5_bug.py` shows the old v5 material-tag bug is fixed:
  `run_pushover_analysis()` now works with the v5-style config
  (forceBeamColumn + HingeRadau + fiber sections + PDelta).

### G. Working-tree status (uncommitted, coherent feature batch)
- 8 modified files: `__init__.py`, `analysis/pushover.py`, `model/csm.py`,
  `opensees/analysis_builder.py`, `opensees/pushover.py`, `plotting/report.py`,
  `spectrum.py`, `tests/test_extracted.py` — ResponseSpectrum + node mass
  overrides + CSM sign handling + RC-path dispatch simplification.  Tests added
  for ResponseSpectrum (6 cases).  Remaining green suite documented above.
- **Conclusion**: this batch is ready to commit once the full suite is
  re-run and the csm.py WIP diff is folded in deliberately.

## CURRENT CONCLUSIONS — 2026-05-08 (Session G)

### H. Wall tau/tau_cap DCR outliers = genuine demand (extraction verified)
- Both extract paths query `ops.eleResponse(tag, "section", 1, "forces")` — true
  per-unit-width resultants for ShellNLDKGQ + LayeredShell.
- Controlled probe (`local/probe_layered_shear_correct.py`), exact Project B
  5-layer stack, clean pure shear (ux=g0, uy=0): Nxy = sum(Gi*ti)*g0 exactly
  (ratio 1.000000); elastic-section reference also 1.000000.  Early "2.000x"
  was a probe artifact (prescribing ux=gy AND uy=gx doubles engineering shear).
- tau/tau_cap up to 2.517 reflect real computed in-plane shear demand at PP;
  follow-up is engineering action (capacity/layout/material), not a code fix.
- New regression: `test_record_step_layered_shell_shear_resultant` in
  tests/test_layered_shell.py locks the 5-layer composite-shear resultant.

- **Sectional-average note (addendum)**: local max Nxy exceeds same-row section
  avg 1.32-2.64x (pX 3838 vs 1457, nX 3826 vs 2781, pY 3814 vs 2724,
  nY 3828 vs 2900 kN/m).  GB 50010 tau_cap is calibrated on sectional-average
  shear V/(b*h0); a design-grade wall check should average Nxy per storey
  section before /t.  Element-peak basis is conservative by ~this factor.

### I. Parent-row sectional-average wall DCR — implemented (Phase A, local)
- `project_b_pushover_checks_v8.py` now supports the sectional-average wall basis:
  `WALL_AVERAGE_BY_PARENT_ROW = True` groups all ``{parent}_sub_{row}_{col}``
  sub-elements and averages Nxy/Ny over each ``(parent, row)`` band before
  computing tau/sigma (see `group_shell_by_parent_row()`).  Non-matching
  elements fall back to being checked alone under ``(id, "?")``.
- CSV output: ``*_walls_by_section.csv`` with ``{parent}_section_{row}`` IDs
  and an `n_subs` column.  Element-peak mode (original) preserved via the
  toggle.
- Cross-checked against raw NPZ at the PP step (pX D_roof → step 5):
  `1_section_2` avg_Nxy = 921.552 kN/m → tau = 6143.68 kPa, avg_Ny =
  -306.532 → sigma = 2043.545 kPa — exact match to CSV output.
- Direction summary at PP (sectional-average, tau_cap = 4231.17 kPa):
  - pX: worst 1_section_2 τ/τcap = 1.452; element-peak worst was 1.673
  - pY: worst 4_section_0 τ/τcap = 1.417
  - nY: worst 2_section_0 τ/τcap = 1.677
  - nX: (from script run) several sections still fail
- Even on the sectional-average basis the lowest storey bands fail
  (τ/τcap ≈ 1.3-1.7) — the demand is genuine, concentrated at the wall
  base.  Engineering actions: wall-section thickening / increased web
  shear reinforcement (rho_sh) / alternative layout.
- **Phase B (toolkit) — done**: the grouping is generalised in
  `src/fea_toolkit/model/storey_response.py` as
  `group_shell_forces_by_section(shell_sap_ids, shell_parent_sap_id,
  shell_Nxy, shell_Ny, step_idx)`, using the NPZ `shell_parent_sap_id`
  array (not naming-convention parsing), with unit tests in
  `tests/test_storey_response.py` on a fabricated 2x2 quad mesh.
  Remaining gaps: none known for the grouping helper itself — the
  sectional-average demand ratios above still need engineering action
  (wall thickening / rho_sh / alternative layout).

## CURRENT CONCLUSIONS — 2026-08-08 (Alternative shear-wall model probe)

### J. OpenSeesPy 3.8.0.0 — no working explicit shear-yield RC shell concrete
- **RESOLVED (2026-08-08) — MVLEM / SFI-MVLEM are usable in the shipped wheel.** Re-probing against the real build with ConcreteCM resolved the earlier "Invalid c" problem. Verified signatures (extracted from `openseespymac/opensees.so` strings + runtime):
  - **MVLEM (2D)** — `element MVLEM eleTag Dens iNode jNode m c -thick {*bList} -width {*hList} -rho {*rhoList} -matConcrete {*conc} -matSteel {*steel} -matShear {shear}`. `c` is **positional** (6th arg, after `m`) and `Dens` is 2nd; ALL list args must be **expanded as individual scalars** in OpenSeesPy (not passed as a Python list). `Dens`/`-rho` must be non-zero — `Dens=0` leaves the internal node singular (`matrix singular U(i,i)=0`). With `Dens=2.4`, `-rho=2400`, uniaxial ConcreteCM + Steel02 + ElasticPP shear spring, a 4×3 m wall pushover **converges** (ok=0) with exact base-shear equilibrium. ✅
  - **SFI-MVLEM (2D)** — **BROKEN in this wheel.** The parser accepts the MVLEM-style keywords (`-matConcrete/-matSteel/-matShear`) but the constructor still performs nD-material lookups, aborting with `SFI_MVLEM::SFI_MVLEM() - Null ND material pointer passed` for every tag combination tried (uniaxial tags, FSAM in matShear, FSAM in matConcrete). This is a parser/constructor mismatch in the wheel build. ❌ (Do **not** use the 2D variant; use SFI_MVLEM_3D or MVLEM.)
  - **SFI_MVLEM_3D** — ✅ **fully works** with the documented nD form: `element SFI_MVLEM_3D eleTag iNode jNode kNode lNode m -thick {*T} -width {*W} -mat {*Mat_tags} <-CoR c>`, where `-mat` holds **FSAM nD material tags** (FSAM needs a uniaxial concrete implementing `getCrackingStrain()`; ConcreteCM works, ConcreteS/D/04/02 do not). A 4×3 m wall pushover converges (ok=0) with exact base-shear equilibrium (162 mm drift @ 100 kN with 2.5%/0.4% rho boundary/interior FSAM — plausible).
  - `E_SFI_MVLEM` / `MVLEM_3D` / `E_SFI_MVLEM_3D` also ship; the 2D `E_SFI_MVLEM` uses the `-thick -width -mat` (nD) form.
  - **PSUMAT stays unavailable** even with a rebuild — the stub is in the upstream OpenSees source (`PSUMAT - NOT DEFINED IN THIS VERSION, SOURCE CODE RESTRICTED`). CSMM (`ReinforcedConcretePlaneStress`) still fails to construct. Options C/D1 remain blocked.
  - Working probe: `local/probe_mvlem_sfi.py` (MVLEM 2D + SFI_MVLEM_3D pushover, kN-m units). Local-build extension recipe: `docs/openseespy_local_build.md`.
  - So Option B (SFI-MVLEM/MVLEM macro-element wall) is **achievable on the shipped wheel** — earlier "needs custom element" statement was wrong. Remaining caveats: 2D SFI_MVLEM broken (use 3D-in-2D-plane or MVLEM); FSAM/concrete require ConcreteCM; verify against Kolozvari reference results before production use.
- (Import chain confirmed by inspection: `openseespy.opensees/__init__.py` ->
  **`openseespymac.opensees`** on Darwin arm64 (installed 3.8.0.0 wheel). The
  `openseespy/opensees/opensees.so` + `OpenSeesPy.dylib` in site-packages are
  unmanaged local-build artifacts not in `openseespy-3.8.0.0.dist-info/RECORD`
  and are never imported. Probes ran against `openseespymac/opensees.so`.)
- **Smeared-plane-stress shell concretes remain unavailable on this wheel**
  (probed directly on a 4-node `ShellNLDKGQ` + `LayeredShell` RC wall):
  | Material path | Registers? | `analyze()` converges? |
  |---|---|---|
  | `ConcreteS` (current v5–v8 path) | ✅ | ✅ `ok=0` — working nonlinear RC shell concrete |
  | `PlaneStressUserMaterial` (PSUMAT) | ⚠️ stub | ❌ no object created — "PSUMAT - NOT DEFINED IN THIS VERSION, SOURCE CODE RESTRICTED" |
  | `ReinforcedConcretePlaneStress` (CSMM) + `PlateFromPlaneStress` | ❌ | ❌ constructor fails even with documented signature — "failed to set appropriate materials tag" with both `Concrete04` and `Concrete02`+`Steel02` |
  | `ElasticIsotropic` + `PlateFromPlaneStress` | ✅ | ❌ `ok=-3` — wrapper-in-shell combination not viable in this binary |
  Options C / D1 from `docs/shell_support.md` still need a full
  (non-restricted) OpenSees build; the working nonlinear shear paths on this
  wheel are now **MVLEM / SFI_MVLEM_3D** (Option B) plus D2 (calibrated shear
  layer) and D3 (post-process shear DCR).
- **Package support added anyway (correct standard OpenSees API, activates
  on a non-restricted build)**:
  - `model/sap_data.NDMaterial` gained `PlaneStressUserMaterial` +
    `PlateFromPlaneStress` fields: `fcu`, `epsc0`, `epscu`, `epstu`, `stc`,
    `nstatevs`, `nprops`, `Eout`; `to_tcl()` emits the two-call sequence.
  - `utils.scale_material_dict` classifies the new fields (`Eout` stress;
    strains/`stc`/counts non-stress).
  - `analysis_builder._create_nd_materials()` dispatches the
    `PlaneStressUserMaterial` + `PlateFromPlaneStress` pair.
- **`local/<private_project>/<driver>.py`** is
  the v8 clone; it retains the verified-working `ConcreteS` smeared-crack
  wall concrete and documents the PSUMAT restriction in its module
  docstring.  Outputs renamed `*_v9.*`.
- Validation: `tests/test_layered_shell.py` + `test_units.py` +
  `test_model.py` → 359 passed.
