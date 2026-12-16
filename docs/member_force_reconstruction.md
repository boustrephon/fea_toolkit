---
title: "Member-Interior Force Reconstruction"
description: "Design note: a per-element-type strategy for reporting interior member forces (reconstruct vs split vs store)."
status: "complete"
tags: [planning, results, plotting, member-forces]
category: [planning]
---

# Member-interior force reconstruction

> **Status (2026-11-28): ✅ Complete.**  The per-element-type strategy is
> implemented end-to-end: the elastic/hinge reconstruction path (Option A), the
> fiber subdivision path (Option C, auto-gated), the sparse section-force archive
> block (schema v7), the point-load block (schema v8) and the 3-D flag
> interiors.  The interior force is reconstructed from statics (end force +
> span/point loads) — exact elastic *and* post-yield — and the section
> *deformation* (curvature) is the one material-dependent quantity left for
> nonlinear reporting.  Second-order (P-Δ/P-δ) effects are a screening concern,
> not a reconstruction one — see *Second-order effects* below.

## 1. The question

An archive stores two force samples per member — the I- and J-end local
forces.  Reporting a member's **interior** force diagram, or the storey cut at
a level with no node, needs more than the two ends.  Three strategies exist:

* **A — reconstruct at display.**  Store end forces + a span-load block and
  re-expand the interior on demand (`member_force_at_t`, closed form).
* **B — store the interior at analysis time.**  Sample section forces
  (`eleResponse(tag, "section", i, "force")`) and serialize stations.
* **C — split at the wanted stations.**  Subdivide the member so the archive's
  existing per-element end-force arrays *become* the interior stations.

## 2. The complementarity

The interior **force** resultants (`N, Vy, Vz, T, My, Mz`) are set by **statics**
— `dV/dx = −w`, `dM/dx = V` — so, given the true end force (`localForces`) and
the span loads, `member_force_at_t` reconstructs them **exactly**, elastic or
yielded.  The material response changes the *deformation* (curvature), not the
force resultants.  The per-element-type question is therefore about getting the
end force right and sampling the interior, not about elasticity:

* **Elastic / hinge** (`elasticBeamColumn` + `zeroLength` springs): the interior
  is elastic, so A is exact and C adds nodes/elements for no accuracy gain.
* **Fiber** (`dispBeamColumn` / `forceBeamColumn` / `nonlinearBeamColumn`): the
  interior can yield, but the force resultants are still statics — subdivision
  (C) matters for *demand* correctness (so the fiber actually receives the span
  load) and denser stations, not because the reconstruction is wrong.

## 3. Recommendation — a per-element-type strategy

1. **Fiber → split at load boundaries (C).**  Auto-gate it on
   `element_type == "dispBeamColumn"` at the **caller** level (§3.2).
2. **Elastic / hinge → reconstruct at display (A).**  Exact and archive-cheap.
3. **Section *deformation* (curvature)** is the one genuinely post-yield
   quantity.  The pushover path already stores `[ε, κ_z, κ_y, φ]`; a static-case
   equivalent is the only real "Option B" left.  The section-*force* response is
   redundant for the force (statics is exact) and is kept only as a documented
   order (`[N, Mz, My, T]`) for cross-checking the element's discretised state or
   capturing P-Δ.

### Recording boundary

Span loads are recorded whenever they are **reconstructable** — whether emitted
as ``eleLoad`` or collapsed to a statically-equivalent nodal pair
(`Corotational` in 3D, or `dispBeamColumn`/`mixedBeamColumn`/
`ElasticTimoshenkoBeam` partial-span).  A nodalised load records, alongside the
span-load trapezoid, the element-local **consistent load vector** at the I-end
(the ``fe_*`` fields, schema v9): `beam_load_to_nodal_loads` applied that
vector, so the solved end force is the true end force *plus* it, and
`member_force_at_t` subtracts its transport before re-adding the span-load
resultants — recovering the true interior exactly for a conforming linear
element (`elasticBeamColumn`) and as a first-order approximation for a fibre
element.  A no-section frame (never built) remains unrecorded.

Point loads are recorded for the ``-beamPoint`` path (schema v8) only.  A point
load collapsed to a consistent nodal pair under ``Corotational`` is **not** yet
recorded — the ``fe`` correction above is wired for span loads, not point loads
(see *§6 Open*).  A concentrated **moment** has no ``-beamPoint`` form and no
step model in `member_force_at_t`, so it is never recorded.  The reconstruction
stays **first-order** unless a `displaced_shape` bow is supplied — see
*Second-order effects*.

## 4. Follow-ups — landed 2026-11-28

1. ✅ **Auto-gate the subdivision** — `span_load_subdivision_needed` +
   `subdivide_for_span_loads` default in the Preprocessor (P50).
2. ✅ **Record edge loads** — the edge-load branch records span loads (P19).
3. ✅ **Section-force archive block** — sparse `section_force_*` block (schema v7)
   reconstructed from statics + `ResultsRepository.section_force_stations` (P19).
4. ✅ **3-D flag interiors** — `overlay_forces(span_loads=…)` subdivides the flag
   into reconstructed stations (P19).
5. ✅ **Point loads** — `member_force_at_t` / `sample_member_forces` take an
   optional `point_loads` iterable (shear step, moment kink); the `-beamPoint`
   branch records into the `point_load_*` block (schema v8), read via
   `ResultsRepository.point_loads()`.
6. ✅ **Story stability coefficient θ** — `storey_stability_coefficient` /
   `storey_stability_coefficients` in `model/storey_response.py` screen the
   P-Δ sensitivity of the system (a first-order flag, not a solver change).

## 5. Second-order effects (P-Δ and P-δ)

`member_force_at_t` is **first-order** — statics on the undeformed member.  The
second-order moment `N·v` (P-Δ sway, P-δ member bowing) is omitted, and this is
**deliberate**: a second-order result is a property of the *analysis*, not a
post-hoc derivation.  P-Δ is a feedback loop (the amplification changes the
displacement, which changes the amplification), so a derived second-order
result is at best a *first-order estimate of a second-order effect* — a
screening flag, not a truth.  The strategy:

1. **A — first-order reconstruction (default).**  `member_force_at_t` reports
   the first-order force exactly (elastic and post-yield).  This is the honest
   base, and the elastic/hinge path rarely runs P-Δ.
2. **D — story stability coefficient θ.**  `θ = P·Δ/(V·h)` (P = cumulative
   gravity above the storey, Δ = storey drift, V = storey shear, h = storey
   height) screens the *system*: `θ ≤ 0.10` negligible, `0.10 < θ ≤ 0.25`
   amplify, `0.25 < θ ≤ 0.33` rigorous second-order required (the `0.25`
   threshold is **project policy**, not a FEMA 356 requirement), `θ > 0.33`
   potentially unstable (FEMA 356's linear-procedure `θ_max`).  FEMA 356 §3.2.5.1.1
   requires the P-Δ amplification across the `0.1–0.33` range.  Implemented as
   `storey_stability_coefficient` / `storey_stability_coefficients` in
   `model/storey_response.py` — a first-order screening flag, not a solver
   change.  The solver-level manifestation (negative stiffness / eigenvalues)
   remains the analysis's own convergence diagnostic.
3. **L3 — member P-δ / buckling (landed).**  The member-scale counterpart,
   in `capacity/stability.py`: `euler_buckling_load` (`P_e = π²EI/(kL)²`),
   `slenderness_ratio` (`kL/r`), `moment_amplification_factor`
   (`B1 = Cm/(1 − P/P_e)`) and `member_stability`, which resolves each member
   to its **root parent** (subdivided children collapse to the parent's
   unsupported length) and reports `P_e`, slenderness, `N/P_e` and the P-δ
   amplification — consuming the L1 reconstruction's `N` plus `E`/`I`/`A`.
   Chain/effective-length identification (a string of members between lateral
   restraints) remains deferred until a "what is a lateral restraint" rule is
   benchmark-validated.
4. **B/C — deferred (not yet implemented).**  Faithful reporting of an
   *already* second-order (P-Δ) analysis (section-response vs explicit `N·v`
   correction, gated on the `PDelta`/`Corotational` transformation) is parked
   until a P-Δ analysis is genuinely part of a workflow.  Until it is built,
   the reconstruction **stays first-order even under a P-Δ run** — it will not
   auto-switch; see `docs/dam_steel_frames.md` → *The missing N·v term*.

## 6. Open

The original two items are resolved: point loads landed (schema v8), and P-Δ is
now a documented screening concern rather than a reconstruction gap (see
*Second-order effects* above).  The member P-δ/buckling check (L3,
`capacity/stability.py` `member_stability`) has landed.  Remaining open items:

1. **Point-load nodal-fallback reconstruction.**  A point load collapsed to a
   consistent nodal pair under ``Corotational`` is not yet recorded; extending
   the ``fe`` correction to point loads (and adding a step model so a
   concentrated **moment** is reconstructable too) is the outstanding gap.
2. **Faithful P-Δ reporting** (B/C, deferred), scoped in *Second-order effects*.
