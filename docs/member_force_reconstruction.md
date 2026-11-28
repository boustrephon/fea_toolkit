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
> block (Option B) and the 3-D flag interiors.  One caveat remains: Option B's
> `eleResponse("section", i, "force")` component order is OpenSees-version
> dependent and is documented rather than pinned against `localForces` in a test.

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

The closed-form reconstruction (A) is **exact** exactly for the element types
where splitting is *unnecessary*, and only an **elastic reference** exactly
where splitting (or sampling) is *needed*:

* **Elastic / hinge** (`elasticBeamColumn` + `zeroLength` springs): the
  interior is elastic by construction, so A is exact and C adds nodes/elements
  for no accuracy gain.
* **Fiber** (`dispBeamColumn` / `forceBeamColumn` / `nonlinearBeamColumn`):
  plasticity is distributed, so A is wrong post-yield; C (or B) is required.

## Recommendation — a per-element-type strategy

1. **Fiber → split at load boundaries (C).**  Auto-gate it on
   `element_type == "dispBeamColumn"` at the **caller** level (where the
   element type is chosen), not in the Preprocessor, so the frozen-topology
   stage stays element-agnostic (§3.2).
2. **Elastic / hinge → reconstruct at display (A).**  Exact and archive-cheap;
   the only liability is the completeness of the span-load block (edge loads).
3. **Option B** only when post-yield interior force is needed at stations the
   split points do not cover, and store it **sparsely** (recorded frames or
   peak-station only), after pinning the `eleResponse(tag, "section", i,
   "force")` component order against `localForces`.

## Follow-ups — landed 2026-11-28

1. ✅ **Auto-gate the subdivision** — `span_load_subdivision_needed` +
   `subdivide_for_span_loads` default in the Preprocessor (P50).
2. ✅ **Record edge loads** — the edge-load branch records span loads (P19).
3. ✅ **Option B archive block** — sparse `section_force_*` block (schema v7) +
   `ResultsRepository.section_force_stations` + opt-in `record_section_forces` (P19).
4. ✅ **3-D flag interiors** — `overlay_forces(span_loads=…)` subdivides the flag
   into reconstructed stations (P19).
