---
status: in_progress
title: DesignSafe RC frame benchmark (Bhat & Singh 2024)
tags: [benchmark, validation, rc, frame, infill, masonry, strut, imk, fiber, nltha]
related: [benchmark_register.md, benchmark_roadmap.md, validation_suite.md, milestones.md]
category: benchmark
---

# DesignSafe RC frame benchmark (Bhat & Singh 2024)

> 🚧 In progress — the G+4 bare-frame transcription is committed (build + modal
> passing); gravity, pushover and NLTHA validation are the next increments.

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
   responses — the gravity (static) step currently stalls on the fiber/IMK
   nonlinearity and needs the same KrylovNewton/adaptive treatment as the
   transient driver.
3. **Add the `Pinching4` struts** for the infilled models (M2 AC4).

## Notes

- The current wheel deprecates `ModIMKPeakOriented` ("use `IMKPeakOriented`"),
  but still honours the 23-argument dataset signature; the transcription keeps
  the dataset's exact material name for fidelity.
- `eleLoad -beamUniform $Wy $Wz <$Wx>`: the third argument is the axial
  (member-longitudinal) load, used here for column self-weight.

## Where

- Generator: `src/fea_toolkit/benchmarks/designsafe_rc_frame.py`.
- Tests: `tests/test_benchmark_designsafe_rc_frame.py` (skips without the
  dataset).
