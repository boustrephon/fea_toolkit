---
status: in_progress
title: DesignSafe RC frame benchmark (Bhat & Singh 2024)
tags: [benchmark, validation, rc, frame, infill, masonry, strut, imk, fiber, nltha]
related: [benchmark_register.md, benchmark_roadmap.md, validation_suite.md, milestones.md]
category: benchmark
---

# DesignSafe RC frame benchmark (Bhat & Singh 2024)

> 🚧 In progress — the G+4 bare-frame transcription is committed and pair 0 is
> validated end-to-end (DISPX/DISPY peaks within ~1 %, DriftX exact, full
> 6 598-step record converges with fixed dt).  The `Pinching4` diagonal-strut
> transcription (M2 AC4) is committed and builds cleanly.  Remaining: the
> 40-pair matrix, pushover overlay, and the infilled-model response validation.

**Reference.** Bhat, Z.M. & Singh, Y. (2024), "Fly ash brick and AAC block
masonry infilled RC frame buildings: OpenSees models and responses",
DesignSafe-CI, DOI `10.17603/ds2-4acg-tt80`.  Diagonal-strut companion: Bhat,
Singh & Agarwal (2024), *Eng. Struct.* 317:118695, DOI
`10.1016/j.engstruct.2024.118695`.

## Scope — transcription reference, not the pipeline

This benchmark is a **reference transcription**, not a `Preprocessor` →
`AnalysisBuilder` pipeline benchmark.  The published models are STKO-generated
Tcl exports (not SAP2000 `.s2k`/`.e2k`), and they use components the SAP-based
pipeline does not model — the `RCJointModel3D` rigid panel-zone procedure, the
deprecated `ModIMKPeakOriented` 24-argument hinge, and the `Pinching4` masonry
struts.  So `build_frame` / `modal_periods` / `run_nltha` / `run_pushover`
replay the Tcl directly through `ops` and serve as the *reference* for a future
toolkit RC-frame driver; the pipeline itself is exercised by the SAC / IK-2005 /
Scott–Fenves benchmarks.

## The dataset — ten archetypes

G+4 and G+7 RC frames × {**bare**, fully-infilled, open-ground "Pilotis"} ×
{fly-ash brick, AAC block} = **10 STKO-generated OpenSees Tcl models**, in
**N / mm / MPa** units, with 40 pairs of MCE ground motions and the committed
per-record responses (`DISPX/Y`, `DriftX/Y` time histories under
`Output--responses-at-maximum-considered-earthquake`).

## The model (G+4 bare frame)

A concentrated-plasticity 3-D RC frame (`-ndm 3 -ndf 6`):

- **120 `forceBeamColumn`** fiber sections — `Concrete02` cover (fc 30 MPa) +
  `Concrete02` Mander-confined core + `Steel02` rebar (fy 500 MPa, Es 210 000
  MPa, b = 0.1 %).
- **380 `zeroLength`** concentrated hinges — **`ModIMKPeakOriented`** (the
  modified Ibarra–Medina–Krawinkler peak-oriented backbone, 24 arguments).
- **190 `elasticBeamColumn`** (elastic interiors, `section Elastic`).
- **`RCJointModel3D`** — rigid panel zones: each member end tied to a
  joint-centre node via a rigid 6-DOF `zeroLength` (`Elastic` E = 1e13).
- Gravity (`Linear` time series) + a transient with adaptive time stepping
  (KrylovNewton, Newmark γ=½ β=¼, UmfPack, Penalty constraints).

`ModIMKPeakOriented` is already supported by the toolkit (the SAC/IK-2005
collapse work); `Concrete02`/`Steel02` are standard.  The genuinely new pieces
are the `Pinching4` diagonal struts (M2 AC4) and the `RCJointModel3D` rigid
panel-zone procedure.

## Plan

1. ~~**Transcribe the bare frame**~~ — done: a line-based Tcl→OpenSeesPy replayer
   (`build_bare_frame`) that replays the model files in `main.tcl` order
   (materials, fiber sections, nodes/masses, `forceBeamColumn` + `zeroLength`
   hinges, the rigid joints) and the constraints/gravity pattern/Rayleigh
   damping from `analysis_steps.tcl`.  The build smoke test asserts the exact
   element census (190 elastic + 120 fiber + 500 zeroLength + 596 rigid links),
   and the modal check gives T1 ≈ 3.97 s.
2. **Validate modal + gravity + pushover + NLTHA** against the committed
   responses — pair 0 is validated end-to-end on the full 6 598-step record
   (fixed `dt`, ~18 min).  Peak comparison (all magnitudes, not sign checks):

   | Output | Mine | Committed | Error |
   |---|---|---|---|
   | DISPX roof | 289.4 mm | 291 mm | 0.6 % |
   | DISPY roof | 287.6 mm | 283 mm | 1.6 % |
   | DriftX L1–L5 (peak) | 0.89–2.37 % | 0.91–2.38 % | 0.3–1.8 % |

   A load-controlled inverted-triangular **pushover** gives a peak base shear
   of ~3 740 kN at ~1.9 % roof drift (base-shear coefficient ~0.19) — to be
   overlaid on the paper's curve.  Remaining: the 40-pair matrix (see
   `run_matrix`, parallelised — ~18 min/pair).  `run_nltha` now uses the
   dataset's **adaptive time-stepping loop by default** (`_run_adaptive` —
   shrink `dt` on slow/failed steps; the factor is capped at 1 so it never
   exceeds the GM's native `dt`); `adaptive=False` restores fixed `dt`.
3. ~~**Add the `Pinching4` struts** for the infilled models (M2 AC4)~~ — done:
   the replayer now handles `uniaxialMaterial Pinching4 … cycle` (string
   `dmgType`) and `element truss` (unit-area masonry diagonals).  The AAC model
   builds with **380 `truss` struts + 12 `Pinching4`** materials (one per strut
   aspect-ratio group: tags 70/72/76/79/82/85/87/91/95/98/100/103 ×
   80/80/32/16/64/32/20/20/8/4/16/8), the frame census unchanged.  The infilled
   models are *separate renumbered* STKO exports (the node/section/joint tags
   differ from the bare frame), so each is built from its own directory via
   `build_frame` (renamed from `build_bare_frame`).
4. **Validate the infilled models** against the committed responses (AAC + fly
   ash, Full + Pilotis) — in progress.  The **AAC Full** model now validates
   end-to-end: pair 1 (200 steps) matches the committed `DISPX` / `DriftX` to
   within **0.3 %** (the Rayleigh coefficients and the Drift-recorder node
   chain are parsed from each model's `analysis_steps.tcl`, since both differ
   across archetypes).  The Pilotis models (AAC + fly ash) build and are next;
   the Fly Ash Full model is blocked by its missing `materials.tcl` (below).

## Notes

- The current wheel deprecates `ModIMKPeakOriented` ("use `IMKPeakOriented`"),
  but still honours the 23-argument dataset signature; the transcription keeps
  the dataset's exact material name for fidelity.
- `eleLoad -beamUniform $Wy $Wz <$Wx>`: the third argument is the axial
  (member-longitudinal) load, used here for column self-weight.
- The `UniformExcitation` direction is the DOF (1 = X, 2 = Y), not the
  time-series tag — a transcription gotcha that cost a debugging round.
- The OpenSeesPy `recorder('Drift', …)` command has a broken `-jNode` parser
  (it indexes `jNodes` with `iNodes`' size), so interstory drift is computed
  in post-processing from the six column-node displacements instead.
- The three G+4 `2475` ground-motion folders hold **different records under the
  same file names** (e.g. `2.txt` is 6 598 pts in the bare folder but 5 366 pts
  in the Full folder), so each model's committed response corresponds to *its
  own* folder's ground motions.  A component file missing from a folder cannot
  be reconstructed by copying from another folder — the matrix runner skips
  such pairs instead (bare is missing 30/39/41/60/67/70 → pairs 14/19/20/29/33/
  34; Full is missing 1/26/48/68/77/79 → pairs 0/12/23/33/38/39; Pilotis is
  missing 3/53/63 → pairs 1/26/31).
- **`G+4 Infilled Frame/Fly Ash Brick Infill/Full` is missing `materials.tcl`**
  (the other three infilled dirs — AAC Full, AAC Pilotis, Fly Ash Pilotis — all
  have it).  The Fly Ash `Pinching4` strut strengths differ from AAC's (e.g.
  tag 70 backbone `-381 000 N` vs AAC `-309 000 N`).  The Fly Ash **Pilotis**
  file carries only **six** of the twelve strut materials (the upper-floor
  tags 70/72/76/79/82/85); the Full model additionally needs the six
  ground-floor materials (87/91/95/98/100/103), which are absent from the whole
  dataset — so the Fly Ash Full model stays **blocked**.
- The peak comparison aligns the committed response to the simulated run's
  physical time window (the simulated `t_end`), slicing the reference on its own
  time column for `DISPX`/`DISPY` and, for the timestamp-less `DriftX`/`DriftY`
  files, on the companion `DISPX`/`DISPY` reference time grid — so a short
  simulated slice is compared against the same physical window, not the same row
  count.

## Published-dataset gaps

The published DesignSafe archive (DOI `10.17603/ds2-4acg-tt80`) is **incomplete**.
The download carries a `manifest-sha512.txt` (2 000 entries); every one of those
files is present and hash-verified (2 000/2 000 SHA-512 OK, 0 corrupt), and the
files listed below are **not in the manifest** — so they were never part of the
published archive, and re-downloading will not help.

**Model files** (each blocks a whole archetype):

- `data/G+4 Infilled Frame/Fly Ash Brick Infill/Full/materials.tcl` — the 12
  fly-ash `Pinching4` strut materials (the Pilotis copy has only 6 of 12).
- `data/G+7 Infilled Frame/AAC Block/Full/RCJointModel3D.tcl` — the rigid
  panel-zone model (the AAC Pilotis copy exists, 725 lines).

**Ground-motion component files** (`…/Ground Motions at MCE/<folder>/histories/<n>.txt`):

| Folder | Missing records (1–80) |
|---|---|
| `G+4 Bare Frame/2475` | 30, 39, 41, 60, 67, 70 |
| `G+4 Infilled Frame/Full/2475` | 1, 26, 48, 68, 77, 79 |
| `G+4 Infilled Frame/Pilotis/2475` | 3, 53, 63 |
| `G+7 Infilled Frame/Fully Infilled/2475` | 17, 28, 35, 48, 64 |

**Committed response files** (`…/Responsse at MCE/<folder>/2475/`, missing pair
indices 0–39 per output type; "—" = complete):

| Folder | DISPX | DISPY | DriftX | DriftY |
|---|---|---|---|---|
| `G +4 Bare Frame` | 3, 8, 33, 37 | 10, 33, 38 | 14 | — |
| `G +4 AAC Fully Infilled` | 24, 34, 36 | 3, 6, 22 | 8, 13 | 24, 32 |
| `G +4 AAC Pilotis` | 1, 3, 4, 9 | 9, 13, 20, 23, 34 | 5, 12, 13, 17, 21, 32 | 19, 32, 34 |
| `G +4 Fly Ash Fully Infilled` | 9, 14, 15, 18, 30 | 19 | 11, 19, 24 | 11, 34 |
| `G +4 Fly Ash Pilotis` | 14, 17, 18, 38 | 19, 20, 35 | 24, 39 | 3, 32 |
| `G +7 Bare Frame` | — | 3 | — | — |
| `G +7 AAC Pilotis` | 36 | 16, 22, 29 | 18, 33, 37 | 31–39 |
| `G +7 Fly ash Fully Infilled` | 4 | 17 | — | 7 |
| `G +7 Fly ash Pilotis` | 4, 13, 22, 34 | — | 33 | 20 |
| `G +7 AAC Fully Infilled` | *folder absent* | | | |

Impact: the four transcribed G+4 archetypes (bare, AAC full, AAC Pilotis,
fly-ash Pilotis) are unaffected; the fly-ash Full and G+7 AAC Full models are
blocked, and a handful of pairs per folder have no ground-motion input and/or no
committed reference.  The author (Z. M. Bhat, `zbhat@eq.iitr.ac.in`) is the only
source for the missing files.

## Where

- Generator: `src/fea_toolkit/benchmarks/designsafe_rc_frame.py` —
  `build_frame` (the Tcl replayer, works for bare + infilled; `build_bare_frame`
  kept as a legacy alias), `modal_periods`, `run_nltha`, `run_pushover`, and
  `run_matrix` (the parallel pair runner; skips pairs whose ground-motion
  component files are absent, runs each pair in its own process, and writes
  `designsafe_matrix.json`), and `write_manifest` (the short-slice validation →
  `docs/assets/designsafe_g4_bare/designsafe_metrics.json`).
- Tests: `tests/test_benchmark_designsafe_rc_frame.py` (skips without the
  dataset).  The dataset root is resolved by, in order: the `DESIGNSAFE_DS_ROOT`
  environment variable (point it at the download folder), a glob under
  `~/Downloads`, `~/data` and `local/`, then a conventional `~/Downloads`
  fallback.
- Report: `papers/designsafe_rc_frame.qmd` — reads the metrics manifest above.
