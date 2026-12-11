---
status: partial
title: Lowes–Altoontash beam-column joint benchmark (PR1)
tags: [benchmark, rc, joint, opensees]
related: [milestones.md, benchmark_roadmap.md, capacity.md]
category: benchmark
---

# Lowes–Altoontash beam-column joint benchmark (PR1)

⚠️ Partial — peak strength validated against the published Park–Ruitong peak
(within ~8 %) and hysteresis-shape metrics (pinching ratio, energy dissipation)
computed for the four joint models (rigid, rotational, composed Lowes, native
`beamColumnJoint` element).  The native element reproduces the digitised pinching
ratio (~0.48) almost exactly (0.47); the composed model over-pinches (0.36).

## Scope

This benchmark reproduces the Park & Ruitong (1988) **Unit 1** interior
beam-column joint sub-assemblage as modelled by the OpenSees `beamColumnJoint`
example (`PR1.tcl`, N. Mitra, 2003; PEER Report 2003/10).  It is the anchor for
P13 (M2) — the RC beam-column joint — and exists to answer one question: *does
the 13-spring Lowes–Altoontash joint, composed from primitives, reproduce the
published response, and how well do cheaper joint models match it?*

## Specimen and reference targets

| Quantity | Published value | Source |
|---|---|---|
| Peak lateral load (experimental, cyclic) | **80.3 kN** | Park & Ruitong 1988 |
| Initial stiffness (experimental) | 2.33 kN/mm | Mitra & Lowes |
| Nominal strength (experimental) | 70.0 kN | Mitra & Lowes |
| Unloading stiffness @ max load (experimental) | 1.15 kN/mm (sim 0.95) | Mitra & Lowes |
| Lowes–Altoontash model max strength | ~71–79 kN (0.98·exp) | Mitra & Lowes |
| Pinching ratio (sim/obs, 57 specimens) | mean 1.04 | PEER 2003/10 |

The column axial load was zero in the test; the model applies 55 kN beam gravity
at each beam inner node (PR1.tcl), giving ~110 kN column axial load — a ~2%
axial stress ratio, negligible for strength.

## Joint models compared

Four joint realisations are wired into the same cruciform
(`src/fea_toolkit/benchmarks/lowes_altoontash_cruciform.py`), in increasing
cost order:

1. **`rigid`** — a rigid panel zone (four member ends rigid-linked to a centre
   node).  Zero joint flexibility; the cheapest possible joint.
2. **`rotational`** — a shear-panel-only model: two cores coupled by one
   `Pinching4` rotational spring, members rigidly linked to their core.  One
   spring instead of 13; captures joint *shear* but not bar-slip or
   interface-shear.
3. **`lowes`** — the full 13-spring Lowes–Altoontash composition (8 `BarSlip` +
   4 interface-shear + 1 shear-panel), reproduced from primitives in
   `lowes_altoontash_joint.py`.
4. **`native`** — the same 13-spring model emitted as the native OpenSees
   `beamColumnJoint` element (`build_native_joint`, wrapped in the shipped wheel),
   an independent implementation that cross-checks the composition.

## Implementation notes

- **Frames**: 2D (`ndm=2`, `ndf=3`); two `nonlinearBeamColumn` columns and four
  beams (fiber sections: `Concrete01` confined/unconfined via the modified
  Kent–Park model of `procMKPC.tcl`, `Steel02` reinforcement), joint at the
  crossing.
- **Joint node order** (anticlockwise): bottom column, right beam, top column,
  left beam.  `elemActHeight` = 457 mm (column-axis extent), `elemActWidth` =
  406 mm (beam-axis extent).
- **Gotcha found and fixed**: OpenSeesPy's `patch('rect', …)` takes **two
  diagonal corners** (4 coords), not the four vertices (8 coords) of the old Tcl
  `patch rect`; the 8-coord form silently produced empty sections (force-based
  element "could not invert flexibility").
- **Gotcha found and fixed**: `OB` must not be both a `rigidLink` master and an
  `equalDOF` slave — that MPC chain silently breaks force transfer; the
  translation tie is a near-rigid spring instead.
- **Gotcha found and fixed**: the column's own reported shear (`eleResponse` on
  the bottom column) is *corrupted* by the joint's rigid-link MPCs (it read
  111 kN where the true base shear is 74 kN).  The base shear is recovered from
  global equilibrium instead: `V = (R3 − R8) · L_beam / H_col`, where `R3`/`R8`
  are the beam-tip roller reactions.

## Current results

| Joint model | Monotonic peak | Cyclic peak |
|---|---|---|
| rigid | 74.2 kN | 72.4 kN |
| rotational | 73.7 kN | 72.0 kN |
| lowes | 73.6 kN | 72.9 kN |
| native | 74.1 kN | 72.3 kN |

All four joint models reach a consistent peak of **~74 kN**, within **~8 %**
of the published experimental maximum (80.3 kN) and the Lowes-model value
(71–79 kN).  The peak is beam-flexure-governed (strong-column–weak-beam), so
the joint model does not move the strength — the differences are in the
hysteresis shape, not the envelope peak.

The reversed-cyclic protocol (`run_cyclic`, a `procRC.tcl`-style push/pull at
increasing amplitude) converges with a fine step (`dstep = 0.1 mm`) and a
step-halving fallback — the force-based members fail their internal state
determination at coarser steps under load reversal.

## Hysteresis-shape comparison

`hysteresis_metrics()` computes the PEER 2003/10 hysteresis-shape quantities
from a reversed-cyclic run, at the maximum-load cycle:

- **pinching ratio** — strength at zero drift during reloading ÷ peak strength;
- **unloading stiffness** — slope from the peak to zero force;
- **energy per cycle** — enclosed loop area (shoelace);
- **equivalent viscous damping** — `E_D / (4π E_So)`.

| Joint model | Pinching ratio | Energy/cycle | ξ_eq | Unloading K |
|---|---|---|---|---|
| rigid | 0.48 | 8304 kN·mm | 0.30 | 4.45 kN/mm |
| rotational | 0.46 | 7128 kN·mm | 0.26 | 3.12 kN/mm |
| lowes | 0.36 | 6288 kN·mm | 0.23 | 3.81 kN/mm |
| native | 0.47 | 7938 kN·mm | 0.29 | 3.95 kN/mm |

The ordering is as expected: the **rigid** joint has the fullest hysteresis
(highest pinching ratio, most energy — it cannot shed load through joint
deformation), while the **composed Lowes** model is the most pinched (bar-slip +
interface-shear + shear-panel all contribute pinching).  The **native** element
sits near the digitised value (0.47 vs 0.48), between the composed model and the
rigid joint.  The cheap rigid model **over-estimates energy dissipation by
~32 %** (8304 vs 6288 kN·mm) and under-estimates pinching (0.48 vs 0.36)
relative to the composed Lowes model — this is the quantitative cost of omitting
the joint.

Two caveats against the published values:

- **Initial stiffness is deliberately scoped out** (initial ~6.6 vs 2.33 kN/mm;
  unloading ~4.0 vs 1.15 kN/mm).  The members reproduce the OpenSees `PR1.tcl`
  example verbatim — full-length fibre `nonlinearBeamColumn` (uncracked
  `Concrete01`, gross `E_c I_g`) — whereas the published model uses force-based
  *lumped-plasticity* members with an elastic mid-span at the *cracked* EI
  (ACI 318 §9.5.2.3).  The ~3× gap does not touch any validated quantity (peak
  strength is yield-governed, pinching is measured at zero drift, and the
  joint-vs-joint comparison cancels the members).  Applying the ACI beam
  cracked-section factor (0.35) recovers the published value almost exactly
  (6.6 × 0.35 ≈ 2.33 kN/mm), so the gap is a member-modelling *choice*, not a
  joint-model discrepancy; the natural period is likewise under-estimated by
  √0.35 ≈ 0.59× (cracked EI is available in production as `stiffness_factors`).

## Digitised published response (Fig. 16a)

The observed Unit 1 hysteresis was digitised from Park & Ruitong (1988),
Fig. 16a (the `references/` copy: `Park_Ruitong_1988_NZSEE_21-4.pdf`), by
rendering the scan, masking the OCR text layer, thresholding the curve, and
calibrating against the figure's own axes (drift % and the 72.6 kN load tick):

| Quantity | Digitised | native | lowes (composed) |
|---|---|---|---|
| Peak load | **82.3 kN** (cf. 80.3 published) | 74.1 kN | 73.6 kN |
| Pinching ratio | **~0.48** | 0.47 | 0.36 |

The digitised peak (82.3 kN) agrees with the tabulated 80.3 kN within 2.5 %,
which validates the calibration.  The pinching-ratio comparison is the decisive
one: the native `beamColumnJoint` element reproduces the digitised ratio (0.47
vs 0.48) almost exactly, while the composed model over-pinches by ~25 % (0.36).
The over-pinching is therefore an artefact of the composition's explicit
rigid-link / series wiring, not of the shared `BarSlip` / shear-panel `Pinching4`
calibration.

## Production cross-check (P13) — findings

The production RC-joint path (`tests/test_rc_joint_pr1.py`) was seeded with the PR1
specimen (mm/MPa/N) and driven through the full Preprocessor → Builder pipeline.  The
**joint is reproduced exactly** — the inferred `BeamColumnJointSpec` and the emitted
13-material `beamColumnJoint` element match `build_native_joint` to the last digit —
but the **monotonic peak is member-governed**, so reproducing the benchmark's peak is a
*member-model* question, not a joint one.  The empirical decomposition (each knob added
one at a time to the production's standard RC member):

| Knob | Peak shift | Note |
|---|---|---|
| production default (`dispBeamColumn`, 1.25× heuristic core, `rebar_b=0.01`) | ~95 kN | baseline |
| modified **Kent–Park** confinement (`concrete_confinement="kent_park"`) | → ~83 kN | the dominant factor |
| **`forceBeamColumn`** (= the benchmark's `nonlinearBeamColumn`) | — | *requires non-zero `J`* |
| Steel hardening `rebar_b` 0.01 → 0.002322 (the beam's value) | ~−7 % | part of the ~83 kN |
| **Gravity** (55 kN at the beam inner nodes) | ~−3 % | held before the push |
| **Per-member integration points** (5 col / 2–3 beam vs uniform) | ~−6 % | the dominant *residual* |
| exact **bar positions** (the beam's two "mid-top" bars) | ~−1 % | lever-arm shortening |

No effect on the monotonic peak (ruled out explicitly): Steel02 `a1–a4`, `R0`, the
element spelling (`nonlinearBeamColumn` vs `forceBeamColumn`), and the base-shear
recovery method.

**The direction of the gap matters.**  The benchmark's ~74 kN is an **8 % under-prediction**
of the published experimental peak (80.3 kN).  The production — with just Kent–Park +
`forceBeamColumn` + `rebar_b=0.002322` — gives ~80 kN, *closer to the experiment than the
benchmark is*.  So "match 74 exactly" means reproducing the benchmark's two
simplifications (coarse per-member beam integration, a single global hardening ratio),
not getting closer to the truth.  These two are tracked as **P61** and **P62** in
`docs/_pending_work.md`; both have since landed — **P61** (per-member integration
points) and **P62** (per-material Steel02 hardening via ``Material.hardening_ratio``)
— so the production path can now reproduce the benchmark's 5-vs-2/3 point split and
its per-material hardening.  A third finding — a directly-constructed section with `J=0`
makes `forceBeamColumn` fail opaquely — is now guarded with a builder warning
(`AnalysisBuilder` flags zero torsional rigidity in the fiber path).

## Status and next steps

- ✅ Cruciform builds and runs monotonic and reversed-cyclic pushovers; peak
  within ~8 % of the published value; hysteresis-shape ordering (pinching /
  energy) asserted in `tests/test_lowes_altoontash_cruciform.py`.
- ✅ The published Unit 1 hysteresis (Park & Ruitong 1988 Fig. 16a) is
  digitised and its peak (82.3 kN) matches the tabulated 80.3 kN.
- ✅ The native `beamColumnJoint` element is cross-checked against the
  composition (`test_native_element_matches_composition`): the two agree to
  within ~1 % on the monotonic peak, and the native element's pinching ratio
  (0.47) matches the digitised value (0.48) — resolving the earlier ~25 %
  over-pinching of the composed model.
- ✅ The 3D `BeamColumnJoint3d` build-and-run smoke test landed
  (`pushover_backbone_3d` in `lowes_altoontash_cruciform.py` +
  `test_native_element_builds_and_runs_in_3d`): the planar-3D cruciform
  (`ndm=3`/`ndf=6`) reproduces the 2D native peak exactly (74.05 kN),
  confirming the 3D dispatch and unchanged in-plane physics.
- ✅ The native element is wired into the production `AnalysisBuilder`
  (`_create_rc_joints`, driven by the Preprocessor's `rc_joints` specs); the PR1
  end-to-end cross-check (`tests/test_rc_joint_pr1.py`) reproduces the benchmark's
  joint exactly — see `rc_joint_model.md`.
- ✅ The `set_joint_model` verb (Selection-scoped tier + `bond`/`bars` overrides),
  the Level 2 `shear_panel` tier (two cores + one `zeroLength` — the benchmark's
  `build_rotational_joint` structure, cross-checked by
  `test_shear_panel_emission_matches_benchmark_rotational`), and panel-zone
  parser recognition (`JOINT PANEL ZONE ASSIGNMENTS` / `PANEL ZONE
  ASSIGNMENTS` → `joint_panel_zones`) landed — see `rc_joint_model.md`.
- ⚠️ **In progress** — the bidirectional `Joint3D` validation
  (Kim–LaFave–Song).  The KLS strength benchmark (`benchmarks/kim_lafave_song_joint.py`
  → `papers/kim_lafave_song_joint.qmd`, `tests/test_kim_lafave_song_joint.py`)
  landed 2026-12-10: its first row closes against the published formula
  (`τ_max = 0.483·BI^0.3·f′c^0.75`), the element reaching the peak independently
  in both shear planes (needed a local OpenSeesPy rebuild — one-line `OPS_Joint3D`
  arg-count fix, upstream OpenSees/OpenSees PR #1882 pending).  The **Melo/Pohoryles C-noSLT** benchmark
  (`melo_joint_benchmark.md`) landed next as the experimental anchor (joint shear
  stress derived from `Fmax = 45.2 kN`); the digitised 341-joint database scatter
  is deferred (Appendix A omits the model inputs — see `kim_lafave_song_benchmark.md`).
