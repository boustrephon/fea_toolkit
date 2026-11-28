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
> block (schema v7) and the 3-D flag interiors.  The interior force is
> reconstructed from statics (end force + span loads) — exact elastic *and*
> post-yield — and the section *deformation* (curvature) is the one
> material-dependent quantity left for nonlinear reporting.

## The question

An archive stores two force samples per member — the I- and J-end local
forces.  Reporting a member's **interior** force diagram, or the storey cut at
a level with no node, needs more than the two ends.  Three strategies exist:

* **A — reconstruct at display.**  Store end forces + a span-load block and
  re-expand the interior on demand (`member_force_at_t`, closed form).
* **B — store the interior at analysis time.**  Sample section forces
  (`eleResponse(tag, "section", i, "force")`) and serialize stations.
* **C — split at the wanted stations.**  Subdivide the member so the archive's
  existing per-element end-force arrays *become* the interior stations.

## The complementarity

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

## Recommendation — a per-element-type strategy

1. **Fiber → split at load boundaries (C).**  Auto-gate it on
   `element_type == "dispBeamColumn"` at the **caller** level (§3.2).
2. **Elastic / hinge → reconstruct at display (A).**  Exact and archive-cheap.
3. **Section *deformation* (curvature)** is the one genuinely post-yield
   quantity.  The pushover path already stores `[ε, κ_z, κ_y, φ]`; a static-case
   equivalent is the only real "Option B" left.  The section-*force* response is
   redundant for the force (statics is exact) and is kept only as a documented
   order (`[N, Mz, My, T]`) for cross-checking the element's discretised state or
   capturing P-Δ.

## Follow-ups — landed 2026-11-28

1. ✅ **Auto-gate the subdivision** — `span_load_subdivision_needed` +
   `subdivide_for_span_loads` default in the Preprocessor (P50).
2. ✅ **Record edge loads** — the edge-load branch records span loads (P19).
3. ✅ **Section-force archive block** — sparse `section_force_*` block (schema v7)
   reconstructed from statics + `ResultsRepository.section_force_stations` (P19).
4. ✅ **3-D flag interiors** — `overlay_forces(span_loads=…)` subdivides the flag
   into reconstructed stations (P19).

## Open

* **Point loads.**  `member_force_at_t` reconstructs *distributed* span loads
  only; a `FramePointLoad` (`-beamPoint`) produces a shear jump / moment kink
  mid-span that is not yet captured (in progress).
* **P-Δ.**  Statics on the undeformed member misses the second-order `P·Δ`
  moment; the section-force response includes it.
