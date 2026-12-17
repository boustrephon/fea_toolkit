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

## Where

- Generator: `src/fea_toolkit/benchmarks/designsafe_rc_frame.py` —
  `build_frame` (the Tcl replayer, works for bare + infilled; `build_bare_frame`
  kept as a legacy alias), `modal_periods`, `run_nltha`, `run_pushover`, and
  `run_matrix` (the parallel pair runner; skips pairs whose ground-motion
  component files are absent, runs each pair in its own process, and writes
  `designsafe_matrix.json`), and `write_manifest` (the short-slice validation →
  `docs/assets/designsafe_g4_bare/designsafe_metrics.json`).
- Tests: `tests/test_benchmark_designsafe_rc_frame.py` (skips without the
  dataset).
- Report: `papers/designsafe_rc_frame.qmd` — reads the metrics manifest above.
