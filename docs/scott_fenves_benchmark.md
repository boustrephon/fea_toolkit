---
status: partial
title: Scott & Fenves (2006) forceBeamColumn + HingeRadau benchmark
tags: [benchmark, validation, force-beam-column, plastic-hinge, hingeradau, element-formulation, steel]
related: [benchmark_register.md, validation_suite.md, report_generation.md, cantilever_benchmark.md]
category: benchmark
---

# Scott & Fenves (2006) — `forceBeamColumn` + `HingeRadau`

> ⚠️ Partial — the *elastic* properties are validated (T1); the post-yield
> plastic-hinge localisation (T2/T3) is the remaining increment, tracked in
> [`validation_suite.md`](validation_suite.md).

**Reference.** Scott, M.H. & Fenves, G.L. (2006), "Plastic Hinge Integration
Methods for Force-Based Beam-Column Elements", *ASCE J. Struct. Eng.*
132(2):244–252, DOI `10.1061/(ASCE)0733-9445(2006)132:2(244)`.  The freely
available OpenSees documentation for `HingeRadau` (which cites the paper) is
mirrored under `local/references/scott_fenves_2006/`.

## What is validated

The `HingeRadau` integration behind `forceBeamColumn` (emitted by the toolkit
for `element_type='forceBeamColumn'` + `beam_integration='HingeRadau'`, hinge
length `Lp = 0.5·depth` via `compute_hinge_length`) confines material
nonlinearity to hinge regions of length `Lp` at each end, with a two-point
Gauss-Radau rule in each hinge (one integration point *at* the member end) and
two-point Gauss-Legendre on the elastic interior.  The paper's headline
*elastic* properties, each a self-contained regression target in
`tests/test_benchmark_scott_fenves.py`:

1. **Exact linear-elastic recovery** — the rule represents linear curvature
   exactly, so a linear-elastic prismatic cantilever reproduces the
   Euler–Bernoulli tip deflection `PL³/(3EI)`.
2. **Lp-independence** — that exact result holds for *any* hinge length (two
   cantilevers differ only in `depth` → `Lp`, not in `I33`).
3. **Peak end moment** — the end integration point captures the full fixed-end
   moment `PL` (the base reaction moment), so the largest moment is never
   missed.

## Acceptance band

±0.1 % (T1 closed form).

## Units

SI (N, m); materials authored in SI (Pa) and used as-is (`E = 200 GPa`).

## Limitations / remaining

- **Post-yield plastic-hinge localisation (T2/T3)** — not yet validated: the
  characteristic length of the softening hinge (equal to the assumed `Lp`) and
  the moment–rotation response (section moment–curvature × `Lp`) need a fiber
  (`Steel02`) section pushover past yield.  This is the paper's core
  contribution and the remaining increment (see `validation_suite.md` track 2).
- The elastic check uses an `ISection` with `I33 == I22` (isotropic bending) so
  the lateral stiffness is orientation-independent — the anisotropic `I33 ≠ I22`
  case is not exercised.
