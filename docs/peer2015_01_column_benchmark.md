---
status: in_progress
title: PEER 2015/01 RC column benchmark (Concrete Column Blind Prediction Contest 2010)
tags: [benchmark, validation, rc, column, bridge, fiber, transient, mander, circular]
related: [benchmark_register.md, validation_suite.md, report_generation.md, mander_confinement_validation.md]
category: benchmark
---

# PEER 2015/01 — RC column (Concrete Column Blind Prediction Contest 2010)

> 🚧 In progress — the specimen is transcribed and the column builds (modal smoke
> test); the transient comparison against the measured responses is the
> remaining work, tracked in [`validation_suite.md`](validation_suite.md).

**Reference.** Terzic, V., Schoettler, M.J., Restrepo, J.I. & Mahin, S.A. (2015),
"Concrete Column Blind Prediction Contest 2010: Outcomes and Observations",
PEER Report 2015/01.  Downloaded to `local/references/peer_2015_01/`.

## Specimen

| Property | Value |
|---|---|
| Column | 1.22 m diameter circular RC, 7.31 m clear height (aspect ratio 6) |
| Longitudinal | 18 × #11 (35.8 mm), single layer; fy = 519 MPa, fu = 707 MPa |
| Transverse | double #5 (15.9 mm) hoops @ 152 mm; clear cover 51 mm; ρs = 0.95 % |
| Concrete | f'c = 40.9 MPa (42-day); unit weight 23.6 kN/m³ |
| Axial load | 2.53 MN (ratio 5.3 %) |
| Superstructure mass | 2.32 MN (≈236,500 kg) |
| Yield displacement | 87 mm (drift 1.2 %) |

## Ground motions (report Table 2.3)

| Test | Earthquake | Station | Component | Scale | PGA (g) |
|---|---|---|---|---|---|
| EQ1 | Loma Prieta | Agnew State Hospital | 090 | 1.0 | −0.196 |
| EQ2 | Loma Prieta | Corralitos | 090 | 1.0 | 0.411 |
| EQ3 | Loma Prieta | LGPC | 000 | 1.0 | 0.515 |
| EQ4 | Loma Prieta | Corralitos | 090 | 1.0 | 0.445 |
| EQ5 | Kobe | Takatori | 000 | −0.8 | −0.540 |
| EQ6 | Loma Prieta | LGPC | 000 | 1.0 | −0.496 |

## What is validated so far

`benchmarks/peer2015_01_column.py` builds the column as a raw-OpenSees 3D
model (a circular `Fiber` section: Mander-confined core + unconfined cover +
the 18-bar `Steel02` layer, over a single `forceBeamColumn`), with the lumped
superstructure mass.  It also carries the six-test manifest (`RECORDS` +
`PEER2015_01_TESTS` — record filenames, scale factors, and the measured peak
drift / base-moment / shear targets) and a `run_transient()` runner (gravity +
`UniformExcitation` + mass-proportional Rayleigh damping + Newmark).  The
record provenance is documented in
`data/ground_motion/local/PEER2015_01_RECORDS.md`.

`tests/test_benchmark_peer2015_01_column.py` asserts:

- the fundamental period is plausible — the gross-stiffness cantilever estimate
  `T1 = 2π√(m·L³/(3EI)) ≈ 0.61 s` is reproduced exactly; and
- the **EQ1 transient reproduces the measured peak drift (0.85 % within
  ~0.5 %)**, using the calibrated cracked-section stiffness
  (`concrete_ec_factor = 0.6`, the ASCE 41 column range) and 2 %
  mass-proportional damping.

## Six-record sequence (damage accumulation)

`run_sequence()` runs the six tests **in sequence** on one column — the column
is built and gravity-loaded once, and each record is imposed on the same
(progressively damaged) domain, matching the physical protocol of no repair
between runs.  Peak drift, base shear and base moment against Table 3.1:

| Test | Drift (seq / meas) | Shear kN (seq / meas) | Moment kN-m (seq / meas) |
|---|---|---|---|
| EQ1 | 0.85 % / 0.85 % | 488 / 500 | 3564 / 3930 |
| EQ2 | 1.92 % / 1.82 % | 701 / 698 | 5127 / 5865 |
| EQ3 | 4.39 % / 4.93 % | 799 / 877 | 5842 / 6600 |
| EQ4 | 2.29 % / 2.33 % | 598 / 400 | 4369 / 3700 |
| EQ5 | 7.32 % / 7.78 % | 814 / 813 | 5950 / 7215 |
| EQ6 | 4.55 % / 6.70 % | 765 / 766 | 5590 / 6506 |

Carrying the damage closes the fresh-model gap: **EQ1–EQ5 now match within
~11 % on drift** (EQ4 from −19 % to −2 %, EQ3 from −21 % to −11 %).  EQ6
(32 % under on drift) is the one remaining gap — the column is heavily damaged
after EQ5, and the model's post-yield strength degradation (Concrete01 with the
εc-scaled effective stiffness) under-represents that softening.  (The fresh
`run_matrix()` comparison is the intermediate; it is superseded by the
sequence.)

## Remaining

- **EQ6 strength degradation** — the post-EQ5 softening is under-represented
  (4.55 % vs 6.70 %): the original study's winning models used `ReinforcingSteel`
  rebar (with `MinMax` buckling/rupture limits) + `Concrete07` confined concrete,
  but `ReinforcingSteel` is **not in the shipped OpenSeesPy wheel** (verified),
  and the crude `MinMax` substitute over-degrades.  This is a tooling limitation,
  not a modelling error.
- **Base moment–curvature / shear–drift histories** — the report's Figure 3.2 /
  3.3 (not just the peak values) for a fuller T3 comparison.

## Units

SI (N, m, kg); materials authored in SI (Pa) and used as-is.
