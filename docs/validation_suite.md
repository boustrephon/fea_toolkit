---
title: "Validation Suite — P2-dyn (regression benchmarks)"
description: "Working plan and status for the P2-dyn validation suite: collecting the named OpenSees/PEER/SAC reference results (Scott & Fenves 2006, PEER 2015/01, SAC Steel) as automated regression tests."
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

## The three tracks

| # | Track | What it validates | Status |
|---|---|---|---|
| 1 | **SAC Steel** (3/9/20-story) | steel MRF modal / NLTHA / IMK collapse | ✅ Done |
| 2 | **Scott & Fenves (2006)** | `forceBeamColumn` + `HingeRadau` plastic-hinge integration | ⚠️ Partial (elastic + hardening) |
| 3 | **PEER 2015/01** (Terzic et al.) | Concrete Column Blind Prediction Contest 2010 — RC column validation | ⚠️ Partial (EQ1–EQ6 drift) |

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
recovery, `Lp`-independence, peak end moment, geometric-`I` fiber stiffness)
and the post-yield *hardening* plastic-hinge behaviour (softening past yield,
and HingeRadau's 6 points matching the fine-Lobatto response) are validated by
`tests/test_benchmark_scott_fenves.py` (T1/T2); the *softening* (post-peak)
characteristic-length check (moment–rotation = section moment–curvature × `Lp`,
the paper's Figure 8) is the remaining T3 increment.

## Track 3 — PEER 2015/01 (Concrete Column Blind Prediction Contest 2010)

**Source.** Terzic, V., Schoettler, M.J., Restrepo, J.I. & Mahin, S.A. (2015),
"Concrete Column Blind Prediction Contest 2010: Outcomes and Observations",
PEER Report 2015/01.  Downloaded to `local/references/peer_2015_01/`.

**What it validates.** RC column cyclic/transient response — the contest's
cantilever RC columns (geometry, materials, reinforcement, and measured
force–displacement histories) are a component-level T3 anchor for the fiber
section + `forceBeamColumn` path.  The report publishes the test results and the
blind-prediction observations, so the measured column responses are the
regression targets.

**Status.** ⚠️ Partial — the specimen is transcribed and the column builds
(`benchmarks/peer2015_01_column.py`, circular fiber section + Mander core +
18-bar layer); the six ground motions are sourced into the local mirror (see
`data/ground_motion/local/PEER2015_01_RECORDS.md`); and `run_transient()` /
`run_sequence()` (with base shear/moment extraction) are wired.  The
damage-accumulating sequence reproduces the measured peak drift for all six
records within ~8 % (EQ4 +2 %, EQ3 −5 %, EQ6 +4 %).  EQ6's **base shear and
moment** (−44 % / −33 %) are **accepted as a documented limitation**: the
post-EQ5 strength loss needs the `ReinforcingSteel` rebar bar-buckling material,
which is absent from the shipped OpenSeesPy wheel (verified) — see
`papers/peer2015_01_column.qmd`.  Track **closed** on drift (6-of-6); EQ6's base
shear/moment remain open.

> **Note — the original P2-dyn list was misattributed.**  The earlier
> `report_generation.md` §3.6 named "PEER 2017/03" as a *Perform3D vs OpenSees
> RC-frame comparison* and "PEER 2015/01" as a *DRAIN-3D/Perform3D/OpenSees
> comparison*.  The actual PEER 2017/03 is the *NGA-East ground-motion models*
> report (Goulet et al.), which is out of scope for a structural validation
> suite; the actual PEER 2015/01 is the concrete-column blind-prediction
> contest above.  The Perform3D vs OpenSees RC-frame cross-code anchor is
> instead Haselton & Deierlein (2007), PEER Report 2007/03 (already listed in
> `report_generation.md` §3.6).

## Conventions

- One `docs/<name>_benchmark.md` + `tests/test_*_benchmark.py` per track
  (`ops.wipe()` fixtures; synthetic builders local to the test file).
- Tick the `benchmark_register.md` §2 matrix + §3 catalogue, and flip the
  `report_generation.md` §4 P2-dyn row to ⚠️ Partial (with this breakdown) as
  each track lands.
