---
status: partial
title: Scott & Fenves (2006) forceBeamColumn + HingeRadau benchmark
tags: [benchmark, validation, force-beam-column, plastic-hinge, hingeradau, element-formulation, steel]
related: [benchmark_register.md, validation_suite.md, report_generation.md, cantilever_benchmark.md]
category: benchmark
---

# Scott & Fenves (2006) — `forceBeamColumn` + `HingeRadau`

> ⚠️ Partial — the *elastic* properties (T1) and the post-yield *hardening*
> plastic-hinge behaviour (T2) are validated; the *softening* (post-peak)
> characteristic-length check (T3) is the remaining increment, tracked in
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
properties, each a self-contained regression target in
`tests/test_benchmark_scott_fenves.py`:

1. **Exact linear-elastic recovery** — the rule represents linear curvature
   exactly, so a linear-elastic prismatic cantilever reproduces the
   Euler–Bernoulli tip deflection `PL³/(3EI)`.
2. **Lp-independence** — that exact result holds for *any* hinge length (two
   cantilevers differ only in `depth` → `Lp`, not in `I33`).
3. **Peak end moment** — the end integration point captures the full fixed-end
   moment `PL` (the base reaction moment), so the largest moment is never
   missed.
4. **Geometric-`I` fiber stiffness** — the fiber section (rebuilt from the
   I-shape `depth`/`bf`/`tf`/`tw`) reproduces `PL³/(3EI)` with the geometric
   `I33`, not the stored `I33` field.
5. **Plastic-hinge softening** — a yielding fiber section softens past yield:
   the hinge localises at the member end and the tip displacement exceeds the
   elastic baseline.
6. **Integration accuracy** — HingeRadau's 6 points reproduce the fine-Lobatto
   (8-point) cantilever response in the elastic and deep post-yield regimes
   (the end integration point of weight `Lp` captures the hinge).

## Acceptance band

±0.1 % (T1 closed form).

## Units

SI (N, m); materials authored in SI (Pa) and used as-is (`E = 200 GPa`).

## Limitations / remaining

- **Softening (post-peak) characteristic length (T3)** — the *hardening*
  plastic-hinge behaviour is validated (tests 5–6), but the exact characteristic
  length for a *strain-softening* section (moment–rotation = section
  moment–curvature × `Lp`, the paper's Figure 8 — errata: `lpI = lpJ = 0.3L`) is
  not yet checked against the published curve.  This is the remaining increment
  (see `validation_suite.md` track 2).
- The elastic check uses an `ISection` with `I33 == I22` (isotropic bending) so
  the lateral stiffness is orientation-independent — the anisotropic `I33 ≠ I22`
  case is not exercised.
