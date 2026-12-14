---
title: "Element Properties Configuration"
description: "Config-driven per-element creation property system: integration rules, fiber sections, hinges, layered shells."
status: "complete"
tags: [config, element-properties, fiber, hinges, nonlinear, shell]
category: [model-features]
related: [element_classification.md, pushover_analysis.md, shell_support.md, layered_analysis_workflow.md]
---
# Element Properties Configuration

This document describes the per-element creation property system — a config-driven approach for controlling how each frame and area element is created in OpenSees, supporting mixed structural systems with different element types, materials, and integration rules per element.

## Overview

The three-level resolution system allows precise control over element creation:

1. **Level 1 — Per-ID overrides** (highest priority)
2. **Level 2 — Selection-based groups** (applies to matching elements)
3. **Level 3 — Role defaults** (based on `frame_element_types` / `area_element_types` classification)

```mermaid
flowchart LR
    A[Config Dict] --> B[Level 1: per-ID]
    A --> C[Level 2: Selection Groups]
    A --> D[Level 3: Role Defaults]
    B --> E[Resolved Properties per Element]
    C --> E
    D --> E
```

## 1. Dataclasses

### 1.1 `FrameElementProperties`

| Field | Type | Default | Description |
|---|---|---|---|
| `element_type` | `Optional[str]` | `None` | OpenSees element command: `elasticBeamColumn`, `nonlinearBeamColumn`, `dispBeamColumn`, `forceBeamColumn`, `truss`. `None` = not set for this member — the builder falls back to the global `element_type` config key |
| `material_strategy` | `Optional[str]` | `None` | Material approach: `elastic`, `fiber_steel`, `fiber_rc`, `steel02`. `None` = not set for this member |
| `integration_type` | `Optional[str]` | `None` | Integration rule: `Lobatto`, `Legendre`, `Radau`, `NewtonCotes`, `HingeRadau`, `HingeMidpoint`, `HingeRadauTwo`, `UserHinge` |
| `num_integration_points` | `int` | `0` | Number of integration points (`0` = element default) |
| `hinge_params` | `Optional[dict]` | `None` | Hinge parameters keyed by name — see [hinge_params keys & units](#hinge_params-keys-and-assumed-units) |

#### `hinge_params` keys and assumed units

`hinge_params` is a free-form dict whose entries are interpreted by their
**key name**: each supported key has an assumed unit type, and
:func:`fea_toolkit.model.units.convert_mesh_units` rescales values on unit
conversion accordingly.  Values are authored in the **model's unit system**
(e.g. for an N-m model: lengths in m, moments in N·m).

| Key | Assumed units | Meaning |
|---|---|---|
| `lpI` | length (L) | Plastic hinge length at the element I-end |
| `lpJ` | length (L) | Plastic hinge length at the element J-end |
| `My` | force · length (F·L) | Yield moment |
| `My_pos` | force · length (F·L) | Positive yield moment |
| `My_neg` | force · length (F·L) | Negative yield moment |
| `Mc` | force · length (F·L) | Capping moment |
| `Mc_pos` | force · length (F·L) | Positive capping moment |
| `Mc_neg` | force · length (F·L) | Negative capping moment |
| `Mp` | force · length (F·L) | Plastic moment |

Any other key (plastic rotations, ratios, modifiers, …) is treated as
unit-independent (dimensionless) and passes through unit conversion
unchanged.

### 1.2 `AreaElementProperties`

| Field | Type | Default | Description |
|---|---|---|---|
| `element_type` | `Optional[str]` | `"auto"` | Shell element: `"auto"` (resolve the thin/thick family from the section's `shell_type`), `ShellDKGQ`, `ShellNLDKGQ`, `ASDShellQ4`, `ShellMITC4` (legacy quad-only), or `None` for loads-only |
| `material_strategy` | `str` | `"elastic"` | `elastic`, `layered_rc`, `layered_steel` |
| `thickness` | `Optional[float]` | `None` | Thickness override (`None` = use SAP section property) |
| `nd_material_names` | `List[str]` | `[]` | References to nD materials for layered sections |
| `layer_stack` | `List[ShellFiberLayer]` | `[]` | Direct layer definitions (overrides `nd_material_names`) |

## 2. Config Schema

### 2.1 Frame and area element strategies

```python
config = {
    "element_strategies": {
        # ── Defaults per role (Level 3) — keys are the classified role names
        #    (`beam` / `column` / `brace` / `wall` / `slab`, from
        #    `Preprocessor._classify_element_type`), not uppercase labels.
        "beam":    {"element": "nonlinearBeamColumn", "material": "fiber_steel",
                    "integration": "Lobatto", "num_int_pts": 5},
        "column":  {"element": "nonlinearBeamColumn", "material": "fiber_rc",
                    "integration": "Lobatto", "num_int_pts": 5},
        "brace":   {"element": "truss", "material": "steel02"},
        "wall":    {"element": "ShellNLDKGQ", "material": "layered_rc"},
        "slab":    {"element": "auto", "material": "elastic"},
    },
    # ── Selection-based groups (Level 2) ──
    "frame_groups": {
        "coupling_beams": {
            "selector": {"sections": ["CB400", "CB500"]},
            "element": "nonlinearBeamColumn", "material": "fiber_steel",
            "integration": "HingeRadau", "num_int_pts": 4,
            "hinge_params": {"lpI": 0.15, "lpJ": 0.15},
        },
        "secondary_beams": {
            "selector": {"sections": ["W8X10", "W8X13"]},
            "element": "elasticBeamColumn", "material": "elastic",
        },
    },
    # ── Per-ID overrides (Level 1) ──
    "frame_overrides": {
        "FRAME-99": {"element": "elasticBeamColumn", "material": "elastic"},
    },
}
```

### 2.2 Area elements (shells)

```python
config = {
    "nd_materials": {
        "conc_unconfined": {"material_type": "ConcreteS", "fc": 30e6, "ft": 3e6, "E": 30e9, "nu": 0.2},
        "conc_confined":   {"material_type": "ConcreteS", "fc": 40e6, "ft": 4e6, "E": 35e9, "nu": 0.2},
        "rebar_smeared":   {"material_type": "J2PlateFibre", "fy": 400e6, "E": 200e9, "nu": 0.3},
    },
    "shell_layers": {
        # Level 1: per-area-ID
        "AREA-42": {
            "layers": [
                {"thickness": 0.05, "nd_material": "conc_unconfined", "n_ip": 4},
                {"thickness": 0.005, "nd_material": "rebar_smeared", "n_ip": 2},
                {"thickness": 0.30, "nd_material": "conc_confined", "n_ip": 8},
                {"thickness": 0.005, "nd_material": "rebar_smeared", "n_ip": 2},
                {"thickness": 0.05, "nd_material": "conc_unconfined", "n_ip": 4},
            ],
        },
        # Level 2: selection-based
        "wall_core_400": {
            "selector": {"sections": ["WALL400"]},
            "layers": [
                {"thickness": 0.04, "nd_material": "conc_unconfined", "n_ip": 3},
                {"thickness": 0.32, "nd_material": "conc_confined", "n_ip": 8},
                {"thickness": 0.04, "nd_material": "conc_unconfined", "n_ip": 3},
            ],
        },
    },
}
```

## 3. Resolution Order

For each frame element (a role default is the base, then overlays are applied
in increasing priority):

1. Start from `element_strategies` for the element's role (`beam`, `column`,
   `brace`) — the base value.
2. Compose **every** matching `frame_groups` selection (and the
   `set_element_formulation` / `set_material_model` / `set_hinge_model` verbs):
   a later group wins per field; a field a group leaves unset (`None`)
   preserves the lower-precedence value.
3. Overlay `frame_overrides` (or a subdivided child's inherited parent
   override) with only the fields the ID entry explicitly supplies.
4. Fields still `None` fall back to the builder's global `element_type` /
   `material_strategy` config keys (default `elasticBeamColumn` / `elastic`).

For each area element:
1. Check `shell_layers` for an area ID key → use that
2. Check `shell_layers` for a selection key whose `selector` matches → first match wins
3. Check `element_strategies` for the element's role (`wall`, `slab`)
4. Fall back to `"auto"` (resolve the thin/thick family from the section's `shell_type`) + `elastic`

## 4. OpenSees nD Material Types

| Type | Description |
|---|---|
| `ElasticIsotropic` | Linear elastic 2D plane-stress |
| `J2PlateFibre` | J2 plasticity with isotropic/kinematic hardening (smeared rebar) |
| `ConcreteS` | Concrete with compressive/tensile strength (fixed crack) |
| `PlateFromPlaneStress` | Wraps a plane-stress material into a plate element |

## 5. Integration Rules

| Integration | Description | Typical use |
|---|---|---|
| `Lobatto` | Gauss-Lobatto (default) | Distributed plasticity |
| `Legendre` | Gauss-Legendre | High-accuracy fiber |
| `Radau` | Gauss-Radau | Mild hinges |
| `NewtonCotes` | Newton-Cotes | Uniform sampling |
| `HingeRadau` | Plastic hinges + elastic mid | Concentrated hinge models |
| `HingeMidpoint` | Hinge + midpoint | Alternative hinge |
| `HingeRadauTwo` | Two-point Radau | Finer hinge |
| `UserHinge` | User-defined lengths | Full control |
