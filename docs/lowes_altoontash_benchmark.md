---
status: partial
title: Lowes–Altoontash beam-column joint benchmark (PR1)
tags: [benchmark, rc, joint, opensees]
related: [milestones.md, benchmark_roadmap.md, capacity.md]
category: benchmark
---

# Lowes–Altoontash beam-column joint benchmark (PR1)

⚠️ Partial — monotonic and reversed-cyclic peak strengths implemented and
validated against the published Park–Ruitong peak (within ~8 %); full
hysteresis-shape (pinching / energy) comparison is still pending.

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
| Lowes–Altoontash model max strength | ~71–79 kN (0.98·exp) | Mitra & Lowes |

The column axial load was zero in the test; the model applies 55 kN beam gravity
at each beam inner node (PR1.tcl), giving ~110 kN column axial load — a ~2%
axial stress ratio, negligible for strength.

## Joint models compared

Three joint realisations are wired into the same cruciform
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
| rigid | 74.2 kN | — |
| rotational | 73.7 kN | — |
| lowes | 73.6 kN | 72.9 kN |

All three joint models reach a consistent peak of **~74 kN**, within **~8 %**
of the published experimental maximum (80.3 kN) and the Lowes-model value
(71–79 kN).  The peak is beam-flexure-governed (strong-column–weak-beam), so
the joint model does not move the strength — the differences are in the
hysteresis shape, not the envelope peak.

The reversed-cyclic protocol (`run_cyclic`, a `procRC.tcl`-style push/pull at
increasing amplitude) converges with a fine step (`dstep = 0.1 mm`) and a
step-halving fallback — the force-based members fail their internal state
determination at coarser steps under load reversal.

## Status and next steps

- ✅ Cruciform builds and runs monotonic and reversed-cyclic pushovers; the
  three joint models give a consistent peak within ~8 % of the published value
  (asserted in `tests/test_lowes_altoontash_cruciform.py`).
- 🚧 **Hysteresis-shape comparison is pending**: the pinching and energy
  dissipation of the rigid / rotational / lowes models is where they are
  expected to diverge (the rigid model has no pinching; the lowes model the
  most).  Quantifying that needs the published PR1 hysteresis digitised, or a
  cyclic energy/pinching metric agreed as the comparison quantity.
