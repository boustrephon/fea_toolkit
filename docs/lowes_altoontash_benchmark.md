---
status: partial
title: Lowes–Altoontash beam-column joint benchmark (PR1)
tags: [benchmark, rc, joint, opensees]
related: [milestones.md, benchmark_roadmap.md, capacity.md]
category: benchmark
---

# Lowes–Altoontash beam-column joint benchmark (PR1)

🚧 Partial — monotonic frame response implemented and self-consistent; cyclic
hysteresis validation against the published Park–Ruitong data is pending.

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

## Current results (monotonic pushover)

A monotonic lateral pushover at the column top (displacement control to 4 %
drift) gives, for all three joint models, a consistent peak base shear:

| Joint model | Peak base shear |
|---|---|
| rigid | ~114.7 kN |
| rotational | ~114.8 kN |
| lowes | ~114.2 kN |

The peak is beam-flexure-governed (strong-column–weak-beam), so the joint model
does not move the monotonic peak.  The monotonic strength sits ~1.4× above the
published *cyclic* peak (80.3 kN), consistent with cyclic degradation of the
joint and members.

## Status and next steps

- ✅ Cruciform builds and runs a monotonic pushover; the three joint models
  give a consistent, sane peak (asserted in
  `tests/test_lowes_altoontash_cruciform.py`).
- 🚧 **Cyclic hysteresis validation is pending**: the reversed-cyclic protocol
  (`procRC.tcl`) currently trips the force-based element's internal Newton under
  load reversal ("could not invert flexibility" / `ForceBeamColumn2d::update`
  failure).  The cyclic peak must land near 80.3 kN; the hysteresis shape and
  pinching is where the rigid / rotational / lowes models are expected to
  diverge (the rigid model has no pinching; the lowes model the most).
