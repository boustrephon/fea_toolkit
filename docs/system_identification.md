---
title: "Structural System Identification"
description: "Solver-free classification of a parsed model's principal materials, gravity system (diaphragms: rigid constraint vs shell), and lateral system (walls / braced frames / moment frames), plus the shared material takeoff and a solver-confirmed pass."
status: "complete"
tags: [audit, system, materials, gravity, lateral, diaphragm, walls, braces, takeoff, cli]
category: [model-features]
related: [model_quantities_plan.md, model_review.md, element_classification.md, diaphragm_constraints.md]
---
# Structural System Identification

`fea_toolkit.model.system_identification` answers, **without running a solver**,
the questions a first-pass audit of a structural FEA model asks, and an
optional OpenSees pass confirms the answer with numbers.

## Status: ✅ Complete — solver-free core, CLI and solver-confirmed pass

## 1. Quick start

```bash
# Solver-free system audit (console)
python -m fea_toolkit.model.system_identification path/to/model.s2k

# Markdown report
python -m fea_toolkit.model.system_identification model.s2k --format markdown --out audit.md

# Solver-confirmed pass (OpenSees modal + gravity-static: periods,
# mass participation, seismic mass, base reactions)
python -m fea_toolkit.model.system_identification model.s2k --solver --load-verify
```

A console entry point is installed as `fea-audit` (after `pip install -e .`).

```python
from fea_toolkit.model import identify_systems, format_system_report

report = identify_systems(md)                 # solver-free SystemReport
print(format_system_report(report, fmt="markdown"))
```

## 2. What it answers

| Question | Where |
|---|---|
| Principal materials | `report.materials` (weight, volume, share) + `report.principal_material` |
| Gravity system | `report.gravity` — diaphragm present? modelled as rigid constraint or shell? beams in the diaphragm plane? |
| Lateral system | `report.lateral` — walls / braced frames / moment frames / combination, ruled out in turn |
| Vertical vs horizontal | `report.orientation` — frames and shells split by orientation, by weight |
| Load-case families | `report.load_case_families` / `report.load_pattern_types` |

## 3. Classification rules

* **Frame role** — `column` (`dz > 4·dh`), `brace` (diagonal), `beam`
  (otherwise) — the same geometric rules as
  [element classification](element_classification.md).  The stored role maps
  (`frame_element_types` / `area_element_types`) are preferred — from the
  `MeshModel` argument, or from the model itself when a `MeshModel` is passed
  directly — over the geometric fallback.
* **Brace** — section is a brace shape (`Pipe`, `Angle`, `DoubleAngle`,
  `Tee`, `Channel` via `Selection.from_brace_sections()`) **and** the
  geometric role is `brace`.
* **Wall** — a vertical (non-flat) shell; **slab** — a flat shell
  (Z-span ≤ `slab_z_tolerance`).
* **Lateral system** — ruled out in turn: walls → braces → moment frames →
  bare frame, with a combined label (`wall_and_braced_frame`, …) and the
  per-role weights/counts.  A moment frame is confirmed only when a column
  and a beam meet at a shared node with no bending (M2/M3) release on either
  end; a pinned or disconnected column/beam assembly is reported as `frame`.
* **Diaphragm** — `DIAPHRAGM` joint constraints ⇒ `rigid_constraint`;
  horizontal shells ⇒ `shell`; both ⇒ `both`.

## 4. Weights come from one takeoff

All weights flow through `fea_toolkit.model.quantities.model_quantities()`,
shared with `check_self_weight_consistency`, `selection_weight` and the
report's `material_summary` — so the audit, the self-weight check and the GUI
quantities panel can never disagree about what a member weighs
(`unit_weight` is a weight density in the model's own units; mass is
`weight / g_from_units(units)`).

## 5. Solver-confirmed pass

`--solver` delegates to the review's proven modal + static phase
(`review_model(include_analysis=True)`) and reports natural periods, the
fundamental period and mass participation, seismic mass/weight, and gravity
base reactions — no second, drifting solver path.
