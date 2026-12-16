---
title: "Validation Suite — P2-dyn (regression benchmarks)"
description: "Working plan and status for the P2-dyn validation suite: collecting the named OpenSees/PEER/SAC reference results (Scott & Fenves 2006, PEER 2017/03, PEER 2015/01, SAC Steel) as automated regression tests."
status: "draft"
tags: [planning, benchmark, validation, regression, force-beam-column, plastic-hinge, rc-frame, sac]
category: [planning]
related: [benchmark_register.md, benchmark_roadmap.md, report_generation.md, _pending_work.md]
---

# Validation Suite — P2-dyn

> 🚧 Draft — the working plan for [`report_generation.md`](report_generation.md) §4
> item **P2-dyn** ("Validation suite"), scoped to §3.6 *Model Validation*.  Each
> track is a **benchmark-track** effort — generator + `tests/test_*_benchmark.py`
> + `docs/<name>_benchmark.md` + a `benchmark_register.md` §3 row — following
> the conventions in [`benchmark_register.md`](benchmark_register.md) §6/§7,
> **not** a private report-side path (`.clinerules` anti-pattern 17).

## The four tracks

| # | Track | What it validates | Status |
|---|---|---|---|
| 1 | **SAC Steel** (3/9/20-story) | steel MRF modal / NLTHA / IMK collapse | ✅ Done |
| 2 | **Scott & Fenves (2006)** | `forceBeamColumn` + `HingeRadau` plastic-hinge integration | ⚠️ Partial (elastic) |
| 3 | **PEER 2017/03** | Perform3D vs OpenSees RC frames (pushover + NLTHA) | ○ Not sourced |
| 4 | **PEER 2015/01** | DRAIN-3D / Perform3D / OpenSees comparison | ○ Not sourced |

## Track 2 — Scott & Fenves (2006), `forceBeamColumn` + `HingeRadau`

**Source.** Scott, M.H. & Fenves, G.L. (2006), "Plastic Hinge Integration
Methods for Force-Based Beam-Column Elements", *ASCE J. Struct. Eng.*
132(2):244–252, DOI `10.1061/(ASCE)0733-9445(2006)132:2(244)`.  The freely
available OpenSees documentation for `HingeRadau` (which cites the paper) is
mirrored under `local/references/scott_fenves_2006/`.

**What it validates.** The modified Gauss-Radau plastic-hinge integration behind
`forceBeamColumn` (and `beamWithHinges`): material nonlinearity confined to
hinge regions of length `Lp` at each end, an elastic (or interior) section
between, and a two-point Gauss-Radau rule in each hinge with one integration
point *at* the member end.  The paper's headline properties, each a
self-contained regression target:

1. **Exact linear-elastic recovery** — a linear-elastic prismatic beam
   reproduces the closed-form stiffness *exactly* (cantilever tip
   `PL³/(3EI)`), independent of the chosen hinge length `Lp` (the rule
   represents linear curvature exactly).
2. **Plastic-hinge localisation** — once the end section yields, the
   characteristic length of the softening hinge equals the assumed `Lp`, and
   the largest moment is captured *at* the member end (the end integration
   point).
3. **Moment–rotation response** — the hinge moment–rotation matches the
   section moment–curvature response scaled by `Lp` (the Scott & Ryan 2013
   follow-on extends this to cyclic loading).

**Status.** ⚠️ Partial — the *elastic* properties (exact linear-elastic
recovery, `Lp`-independence, and the peak end moment) are validated by
`tests/test_benchmark_scott_fenves.py` (T1); the post-yield plastic-hinge
localisation (characteristic length = `Lp`, moment–rotation = section
moment–curvature × `Lp`) is the remaining T2/T3 increment.

## Tracks 3 & 4 — PEER 2017/03 and PEER 2015/01

**Source (needs fetching).** `peer.berkeley.edu` — PEER 2017/03 (direct
Perform3D vs OpenSees comparison for RC frames, pushover + ground motion) and
PEER 2015/01 (DRAIN-3D, Perform3D, and OpenSees modelling comparison).  These
are **gated on sourcing the reports** and transcribing the model inputs and
published results; not yet started.

## Conventions

- One `docs/<name>_benchmark.md` + `tests/test_*_benchmark.py` per track
  (`ops.wipe()` fixtures; synthetic builders local to the test file).
- Tick the `benchmark_register.md` §2 matrix + §3 catalogue, and flip the
  `report_generation.md` §4 P2-dyn row to ⚠️ Partial (with this breakdown) as
  each track lands.
