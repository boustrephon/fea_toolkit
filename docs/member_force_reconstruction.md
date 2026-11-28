---
title: "Member-Interior Force Reconstruction"
description: "Design note: a per-element-type strategy for reporting interior member forces (reconstruct vs split vs store)."
status: "partial"
tags: [planning, results, plotting, member-forces]
category: [planning]
---

# Member-interior force reconstruction

> **Status (2026-11-28): ⚠️ Partial.**  The elastic/hinge reconstruction path
> (Option A) and the fiber subdivision path (Option C) are implemented and
> tested; the auto-gating, edge-load recording, Option B archive block and the
> 3-D flag interiors remain (see `docs/_pending_work.md` P19 / P50).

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

## Open follow-ups (priority order)

1. **Auto-gate the subdivision** — apply `subdivide_for_span_loads` whenever the
   builder resolves to `dispBeamColumn` (P50).
2. **Record edge loads** — include area→frame edge loads in the span-load block
   (P19).
3. **Option B archive block** — store sparse section-force stations behind a
   schema bump, only for nonlinear reporting (P19).
4. **3-D flag interiors** — subdivide the 3-D flag/tube geometry per station
   (display polish; lowest priority).
