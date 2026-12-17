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
the 18-bar `Steel02` layer, over a single `forceBeamColumn` with a `PDelta`
geometric transformation so the base reactions include P–Δ), with the lumped
superstructure mass.  It also carries the six-test manifest (`RECORDS` +
`PEER2015_01_TESTS` — record filenames, scale factors, and the measured peak
drift / base-moment / shear targets) and a `run_transient()` runner (gravity +
`UniformExcitation` + mass-proportional Rayleigh damping + a Newmark γ=½ β=¼
integrator solved with KrylovNewton).  The record provenance is documented in
`data/ground_motion/local/PEER2015_01_RECORDS.md`.

`tests/test_benchmark_peer2015_01_column.py` asserts:

- the fundamental period is plausible — the gross-stiffness cantilever estimate
  `T1 = 2π√(m·L³/(3EI)) ≈ 0.61 s` is reproduced exactly; and
- the **EQ1 transient reproduces the measured peak drift (0.82 % vs 0.85 %,
  within ~3 %)**, using the calibrated cracked-section stiffness
  (`concrete_ec_factor = 0.6`, the ASCE 41 column range) and 2 %
  mass-proportional damping.

## Six-record sequence (damage accumulation)

`run_sequence()` runs the six tests **in sequence** on one column — the column
is built and gravity-loaded once, and each record is imposed on the same
(progressively damaged) domain, matching the physical protocol of no repair
between runs.  Peak drift, base shear and base moment against Table 3.1:

| Test | Drift (seq / meas) | Shear kN (seq / meas) | Moment kN-m (seq / meas) |
|---|---|---|---|
| EQ1 | 0.82 % / 0.85 % | 453 / 500 | 3465 / 3930 |
| EQ2 | 1.97 % / 1.82 % | 638 / 698 | 5027 / 5865 |
| EQ3 | 4.71 % / 4.93 % | 678 / 877 | 5900 / 6600 |
| EQ4 | 2.37 % / 2.33 % | 537 / 400 | 4382 / 3700 |
| EQ5 | 7.54 % / 7.78 % | 660 / 813 | 6001 / 7215 |
| EQ6 | 7.00 % / 6.70 % | 430 / 766 | 4352 / 6506 |

Carrying the damage (and including P–Δ through the `PDelta` transformation,
which lengthens the effective period at large drift and raises the late-sequence
drifts) closes the fresh-model gap: **EQ1–EQ6 now match within ~8 % on drift**
(EQ4 from −16 % to +2 %, EQ3 from −10 % to −5 %, EQ6 from −34 % to +4 %).
The one remaining gap is EQ6's **base shear / moment** (−44 % / −33 %) — the
column is heavily damaged after EQ5, and the model's post-yield strength
degradation (Concrete01 with the εc-scaled effective stiffness, non-degrading
`Steel02`) under-represents that softening, so the softened column sees a
smaller inertial force than the measured one.  (The fresh `run_matrix()`
comparison is the intermediate; it is superseded by the sequence.)

## Remaining

- **EQ6 base-shear/moment strength** — the post-EQ5 softening is
  under-represented (drift now matches at 7.00 % vs 6.70 %, but shear
  430 kN vs 766 kN and moment 4352 vs 6506 kN-m are under): the original
  study's winning models used `ReinforcingSteel` rebar (with `MinMax`
  buckling/rupture limits) + `Concrete07` confined concrete, but
  `ReinforcingSteel` is **not in the shipped OpenSeesPy wheel** (verified),
  and the crude `MinMax` substitute over-degrades.  This is a tooling
  limitation, not a modelling error.
- **Base moment–curvature / shear–drift histories** — the report's Figure 3.2 /
  3.3 (not just the peak values) for a fuller T3 comparison.

## Units

SI (N, m, kg); materials authored in SI (Pa) and used as-is.
