---
title: "Model Quantities (Takeoff) Panel"
description: "Design for the repurposed Property Tree: a Quantities/Takeoff panel aggregating count, length, area, volume and weight by material, section and group, with unit handling."
status: "partial"
tags: [gui, quantities, takeoff, materials, sections, groups, weight, planning]
category: [planning]
related: [gui_roadmap.md, gui.md, _pending_work.md, system_identification.md]
---
# Model Quantities (Takeoff) Panel

## Status: ⚠️ Partial — Qt-free aggregator implemented; GUI panel not yet wired

Tracked as follow-up item 3 of **P23** in `docs/_pending_work.md`.  The
Qt-free aggregator (`model/quantities.py`, `model_quantities()` →
`QuantitiesReport`) and the shared-weight refactor of
`check_self_weight_consistency` / `selection_weight` /
`io.report.material_summary` landed 2026-12-02; the GUI view
(`gui/views/quantities_panel.py`) and tab wiring remain.

## 1. Goal

Repurpose the GUI's greyed **Property Tree** tab into a **Quantities /
Takeoff** panel: a read-only summary of the model's physical quantities —
**count, length, area, volume and weight** — aggregated by **material**,
**section** and **group**, with a grand-total weight row.  This is the
"Bill of Materials" feature MIDAS, SACS, SCIA and CYPE all ship, and it
serves design-stage weight checks, scheme comparison and self-weight review.

## 2. What it shows

| Column | Frames (1D) | Shells (2D) |
|---|---|---|
| Count | members | panels |
| Length / Area | Σ node-to-node length | Σ polygon area (net of openings) |
| Volume | Σ `A`·L | Σ area·thickness |
| Weight | volume × unit weight | volume × unit weight |

Grouping levels: **material → section** (drill-down), with **group** as a
parallel cut.  A **totals** row sums weight (and optionally mass).

## 3. Data sources (all already present)

* `Material.unit_weight` (force/volume) and `Material.unit_mass` (mass/volume) —
  `model/sap_data.py`.
* `Section.A` (frame cross-section area) and `Section.material` (name).
* `ShellSection.thickness` (and `AreaElement.thickness`).
* `FrameElement.node_i` / `node_j` → length via node `x/y/z`.
* `AreaElement.node_ids` → polygon area via `net_area` (which wraps
  `polygon_area_3d` and subtracts openings) — the same helpers
  `check_self_weight_consistency` uses.
* Assignments: `frame_assignments` / `area_assignments` (element id → section name).
* Groups: `md.groups` — `Group` objects hold member references
  (`"Frame:123"`, `"Area:456"`, `"Joint:1"`); resolve via
  `model/element_context.groups_of`.

## 4. Unit handling (the critical part)

**Resolved (2026-12-02):** `Material.unit_weight` is a **weight density
(force / volume) in the model's own units** — the parser and
`apply_material_defaults` scale SI-authored values exactly once, so the
takeoff consumes it directly against model-unit `A`/`L`/`thickness`.  The
takeoff reports **model units** (labelled via `force_unit_label(units)` /
`length_unit_label(units)`) and scales **exactly once** — never hardcode a
density (see the unit-handling guardrails).

Mass (if shown) = weight / `g_from_units(units)`.

## 5. Implementation shape

1. ~~**Qt-free aggregator** `model/quantities.py` — `model_quantities(model) ->
   QuantitiesReport` (a small dataclass of grouped rows plus a totals row).~~
   ✅ **Done** — `model_quantities()` landed, and `check_self_weight_consistency`,
   `selection_weight` and `io.report.material_summary` now delegate to it (one
   weight computation).  Accepts `SAPModelData` or `MeshModel` (same
   collections); skips `inactive` elements.
2. **GUI view** `gui/views/quantities_panel.py` — a read-only `QTableWidget`
   (like `PropertyInspector`); **not** lazy, because the aggregation is small.
   Populated from the same `ModelStore` seam the Model Tree uses.
3. **Wire the tab** — replace the `_placeholder_panel(...)` at
   `main_window.py` (~line 2027) with the quantities panel.

## 6. Tests

* `tests/test_quantities.py` (Qt-free): a hand-built model with known
  `A`/`L`/`thickness`/`unit_weight` → assert per-material / per-section /
  per-group totals, the grand-total row, opening net-out, and agreement with
  `check_self_weight_consistency`'s expected weight.
* A `needs_gui` test that the tab hosts the panel (once wired).

## 7. Out of scope (later)

Cost / price estimation (SCIA), paint/weld surface (SACS), live recompute on
selection, and non-structural (misc. steel) allowances.
