---
title: "Shell Element Support"
description: "Shell element types, meshing strategies, and layered shell support for nonlinear wall analysis."
status: "complete"
tags: [shell, area-elements, meshing, elements]
category: [model-features]
related: [constraint_detection.md, element_classification.md, element_properties_config.md, builder_reference.md, diagnostics.md, benchmark_register.md]
---
# Shell element support

Shell elements (``ShellMITC4``) are created with
``ops.section('ElasticMembranePlateSection', tag, E, nu, thickness, rho, EpModifier)``.

> ⚠️ **Important:** ``ElasticPlateSection`` does **not** work correctly
> in OpenSeesPy 3.x — it produces a singular stiffness matrix.  Always use
> ``ElasticMembranePlateSection`` instead.  The builder handles this
> automatically.

## Shell-section stiffness — BendThick and modifiers

`ElasticMembranePlateSection` carries **one** thickness `h` that drives both
membrane (∝ `h`) and bending (∝ `h³`) stiffness, and its optional `EpModifier`
argument scales bending (and transverse shear) only:

```text
section ElasticMembranePlateSection $tag $E $nu $h $rho $EpModifier
```

A shell with a distinct bending thickness (SAP2000 `BendThick`) and/or isotropic
stiffness modifiers is honoured through `isotropic_membrane_plate_section(sec,
E, nu)` in `opensees/shell_families.py`, which returns the section's three knobs
so that membrane, bending **and** transverse-shear stiffness are all preserved
exactly:

```text
h           = bend_thick (falling back to thickness)
E_effective = E × F11Mod × (thickness / h)
EpModifier  = (h / thickness) × (M11Mod / F11Mod)
```

Equal thicknesses and unity modifiers reduce to `(E, thickness, 1.0)` — the
no-op.  The earlier `EpModifier = (bend_thick / thickness)³` mapping was exact
for thin shells (Kirchhoff has no transverse-shear deformation) but under-counted
the transverse shear by `(bend/t)²` for thick shells; the three-knob form fixes
that.  `isotropic_membrane_plate_section` **rejects** a modifier combination the
isotropic section cannot represent — a non-unity transverse-shear modifier
(`V13Mod`/`V23Mod`) or a membrane-shear / twisting modifier that differs from its
direct counterpart (`F12Mod ≠ F11Mod`, `M12Mod ≠ M11Mod`) — with a `ValueError`
directing the section to the orthotropic `PlateFiber` path.

### The stiffness modifiers: anisotropic and isotropic both applied

`ShellSection.stiffness_modifiers` (`F11/F22/F12`, `M11/M22/M12`, `V13/V23`) is
parsed.  **Anisotropic** modifiers (`M11Mod ≠ M22Mod` / `F11Mod ≠ F22Mod`) are
emitted as an orthotropic `PlateFiber` section (Tier 2, below).  **Isotropic**
modifiers — `F11Mod == F22Mod == F12Mod` and `M11Mod == M22Mod == M12Mod` with
`V13Mod`/`V23Mod` unity — are applied through `isotropic_membrane_plate_section`
(Tier 1, below) in `_create_single_shell_section` and the `recorder.py` Tcl
export.

**Tier 1 — isotropic modifiers (implemented).**  When the modifiers are
isotropic, the section's two knobs map through the three-knob form above
(`F11Mod` scales `E_effective`, `M11Mod` scales `EpModifier`, and the `÷ F11Mod`
in `EpModifier` cancels the membrane scaling leaking into bending).  A non-unity
`V13Mod`/`V23Mod` (or an `F12Mod`/`M12Mod` that differs from its direct
counterpart) cannot be represented by the isotropic section and is rejected —
route those sections through the orthotropic path.

**Tier 2 — anisotropic modifiers (implemented).**  `M11Mod ≠ M22Mod` (the FSP2
`M22Mod = 0.001` one-way deck) needs an **orthotropic** section.  This is now
implemented — see below.

### Orthotropic shell section

> ✅ **Implemented (2026-12-18).**  `is_orthotropic_section()` detects
> anisotropic modifiers and `_create_single_shell_section()` emits an
> orthotropic `PlateFiber` section; the B2 diagnostic no longer flags orthotropy.
> Tracked as `_pending_work.md` P69.

**Fit.**  This is a branch, not a subsystem:

- `ShellSection.stiffness_modifiers` is already parsed (no parser change).
- `_create_single_shell_section()` — the `EpModifier`/`BendThick` home —
  branches to `_create_orthotropic_shell_section()` for anisotropic sections;
  `_create_shell_elements` is unchanged (the linear element family is the
  default, and the "nonlinear LayeredShell" path keys off
  `mesh_model.layered_shell_sections`, which the orthotropic section is *not* in).
- `ElasticOrthotropic` is a first-class nD material (documented in the typings).

**OpenSees facts (verified 2026-12-18).**  `nDMaterial ElasticOrthotropic` works
*native* (plate-fiber), wrapped in `PlateFiber`, and wrapped in
`PlateFromPlaneStress` — all identical.  The orthotropic material shows
**one-way action** (a simply-supported square plate deflects 1.78× more when
`Ey → 0.001E`) regardless of the section wrapper.  The wrapper is a
`PlateFiber`, which integrates through the thickness **exactly** (`h³/12`); the
previous three-layer `LayeredShell` midpoint rule under-counted bending
(`Σ t·z² = h³/13.5`, ~11% soft).

**Design.**  An anisotropic section is emitted as a **`PlateFiber` of one
`ElasticOrthotropic` material** (native plate-fiber), at the section's bending
thickness (`BendThick`, falling back to `thickness`).
The material's directional moduli are driven by the **bending** modifiers
(`M11Mod`/`M22Mod`/`M12Mod`) — the dominant shell behaviour and the one-way
deck — falling back to the **membrane** modifiers (`F11Mod`/`F22Mod`/`F12Mod`)
when the bending is isotropic.  `V13Mod`/`V23Mod` scale the transverse shears
(`Gzx`/`Gyz`).

The directional **bending** stiffness is reproduced exactly: the orthotropic
plate carries a `(1 - vxy·vyx)` factor (with `vxy = ν` and `vyx = ν·Ey/Ex` by
symmetry), so `Ex`/`Ey` are corrected by `(1 - ν²·Ey/Ex)/(1 - ν²)` to recover
the isotropic `(1 - ν²)` denominator — `D_b = Ex·h³/(12(1-ν²)) =
M11Mod·E·h³/(12(1-ν²))` exactly.

> ⚠️ **Membrane-coupling limitation.**  OpenSees's stock shell sections couple
> membrane and bending stiffness through one set of material moduli, so the
> directional modifiers scale **both**.  A SAP2000 shell that authors an
> *isotropic* membrane with *directional* bending (the FSP2's `F11=F22=1` with
> `M22=0.001`) cannot be represented exactly: the membrane becomes orthotropic
> too and uses `BendThick` rather than `Thickness`.  Full SAP-style
> membrane/bending decoupling would need a custom section — no stock OpenSees
> section provides independent membrane and bending matrices.  For a one-way
> metal deck this is qualitatively defensible (a ribbed deck *is* soft across
> the ribs in plane) but it is not the SAP2000 isotropic-membrane intent.
> (`PlateRebar` only *adds* directional stiffness and cannot reproduce a
> *reduction* like `M22Mod = 0.001`.)

**The inversion (pure function).**  `orthotropic_plate_constants(E, nu,
modifiers)` in `opensees/shell_families.py` (ops-free, next to
`isotropic_membrane_plate_section`) returns the nine `ElasticOrthotropic` arguments
(`Ex, Ey, Ez, vxy, vyz, vzx, Gxy, Gyz, Gzx`); `is_orthotropic_section(sec)` is
the gate.

**Verification.**  `tests/test_orthotropic_shell.py`:

- **A — round-trip (T1):** `orthotropic_plate_constants` reproduces the
  modifier-scaled bending stiffness exactly (`Ex/(1-vxy·vyx) = M11Mod·E/(1-ν²)`
  to 1e-12), for the bending- and membrane-driven paths, and collapses to
  `Ex = Ey = E` in the isotropic limit.
- **B — one-way mechanism:** a simply-supported square plate with `M22Mod = 0.01`
  deflects > 1.3× the isotropic plate.
- **C — build:** `build_domain()` on an orthotropic quad mesh emits
  `ElasticOrthotropic` + `PlateFiber`; an isotropic section still emits
  `ElasticMembranePlateSection`.

**Phase 2 (deferred).**  Independent membrane+bending orthotropy — a custom
section, or a rib-geometry-derived effective plate.  A ribbed deck's `M22Mod`
is itself a *derived* simplification of the rib geometry, so its true
orthotropic constants come from the ribs, not the modifier.

**Touch points.**  `opensees/shell_families.py` (predicate + inversion),
`opensees/_sections.py` (`_create_single_shell_section` branch +
`_create_orthotropic_shell_section` + an inline nD-material tag counter),
`opensees/recorder.py` (the Tcl-export mirror), `opensees/diagnostics.py` (B2
no longer flags orthotropy), `typings/openseespy/opensees/__init__.pyi`
(`ElasticOrthotropic`), `tests/test_orthotropic_shell.py`.

---

## 1. Shell edge constraints

When two shell meshes of different densities meet along a common edge,
the finer mesh introduces unconnected nodes causing a singular stiffness
matrix.  See ``docs/constraint_detection.md`` for the detection algorithm.

### 1.1 Detecting unconnected edges

Call after ``builder.build()``:

```python
reports = builder.detect_unconnected_edges(tolerance=1e-3)
```

Each report contains the slave node, master edge endpoints, interpolation
weights N₁/N₂, edge length, and perpendicular distance.  Full field
descriptions are in the ``detect_unconnected_edges()`` docstring.

### 1.2 Applying edge constraints

Call **after** ``build()`` and **before** analysis:

```python
builder.apply_edge_constraints(
    coarse_edges=[(10, 11), (11, 12)],
    fine_nodes=[105, 106, 107],
)
```

Three input modes are supported — see the ``apply_edge_constraints()``
docstring for ``coarse_edges``, ``coarse_elements``, and
``detect_unconnected_edges`` output variants.

## 2. Wall‑slab intersection handling

When a wall (vertical area — Z‑span > 0.5) and a slab (horizontal area —
all Z within 0.5) intersect at the same storey level, the wall's edge
nodes land *inside* the slab's area but are not connected to the slab's
mesh.  This is a common source of singular stiffness matrices.

### 2.1 Detection

``find_wall_nodes_inside_slabs()`` identifies wall nodes that lie within each
slab's XY bounding box and at the slab's Z level:

```python
from fea_toolkit.model.geometry import find_wall_nodes_inside_slabs

findings = find_wall_nodes_inside_slabs(
    area_elements, area_assignments, nodes,
)
```

Returns a list of findings, each containing the slab ID, wall ID, the
offending nodes and their coordinates, and the slab bounding box.

### 2.2 Splitting

``split_slabs_at_wall_intersections()`` subdivides each affected slab along
the wall's intersection lines, creating new sub-areas that share nodes
with the wall:

```python
from fea_toolkit.model.geometry import split_slabs_at_wall_intersections

areas, assigns, nodes, next_tag = split_slabs_at_wall_intersections(
    area_elements, area_assignments, nodes,
    groups=groups,
)
```

The algorithm:
1. Groups findings by slab ID.
2. For each slab with wall nodes, computes parametric ``(u, v)``
   coordinates of the interior wall edge nodes.
3. Creates a bilinear grid of new sub-areas along the split lines.
4. Marks the original slab area as ``inactive`` and adds child sub-areas.
5. Propagates section assignments and group memberships to children.

### 2.3 Controlling in the builder

Both detection and automatic splitting are controlled by builder config
flags:

```python
b = AnalysisBuilder(mm, {
    ...,
    detect_wall_slab_intersections=True,   # detect & report (default True)
    split_slabs_at_walls=True,              # auto-split (default False)
})
```

### 2.4 Visualising discontinuities in Rhino

Save detection results to JSON outside Rhino, then load and render inside
Rhino using ``fea_toolkit.rhino.mark_unconnected_edges()``.
See ``docs/rhino_export.md`` for the full workflow.

### 2.5 How MPC constraints work

For each slave node on a coarse master edge, a multi‑point constraint ties
all 6 DOFs:

$$U_{\text{slave}} = N_1 \cdot U_{m1} + N_2 \cdot U_{m2}$$

where N₁, N₂ are linear interpolation weights.  This matches SAP2000's
Auto Edge Constraint approach.  The default ``"spring"`` method creates
``twoNodeLink`` elements visible to all solvers; ``"penalty"`` switches
the constraint handler to Penalty automatically.

---

## 3. Rigid diaphragms

Rigid diaphragms tie the in‑plane (X‑Y) translations of a storey's nodes to
a common plane motion via a master node.  The builder emits one
``ops.rigidDiaphragm(3, master, *slaves)`` constraint per diaphragm group.

### 3.1 Sources

The Preprocessor populates ``mesh_model.diaphragm_levels`` and
``mesh_model.diaphragm_components`` from several sources, selected by the
``rigid_diaphragms`` config value:

| Config value | Behaviour |
|---|---|
| absent / ``None`` | Apply **only** explicit S2K Z‑axis DIAPHRAGM constraint groups.  Horizontal area‑element mean‑Z levels are detected but **never** auto‑applied — shell elements already provide in‑plane stiffness (bisect ``1cf374d``) |
| ``False`` | Explicitly **disable** all rigid diaphragms, even when the model declares its own constraints |
| ``True`` | Explicitly **create** rigid diaphragms — force storey‑based detection via ``identify_stories()`` (one component per identified storey, skipping S2K constraints); falls back to per‑elevation slab levels only when no components were detected |
| ``[z1, z2, ...]`` | Legacy override — use the explicit elevations and merge all nodes within the configurable ``diaphragm_z_tolerance`` (default ``0.01``) of each level into one diaphragm |
| ``[{name, nodes\|selection}, ...]`` | **Explicit named groups** — bypass all detection; each dict is one independent diaphragm |

### 3.2 Explicit named groups

Each group dict must contain either a ``nodes`` or a ``selection`` key
(omitting both raises ``ValueError``):

```python
config = {
    "rigid_diaphragms": [
        {"name": "Tower A core", "nodes": ["101", "102", "103", "104"]},
        {"name": "Tower A slabs",
         "selection": {"element_types": ["Area"], "sections": ["Slab 200"]}},
    ],
}
```

- ``name`` — optional identifier, used only for verbose diagnostics.
- ``nodes`` — explicit SAP2000 joint ID list, filtered to nodes that survive
  preprocessing.
- ``selection`` — a selector dict with the usual
  :class:`~fea_toolkit.model.selection.Selection` keys (``element_types``,
  ``sections``, ``materials``, ``groups``, ``element_ids``) or an actual
  ``Selection`` instance:

  ```python
  from fea_toolkit.model.selection import Selection

  config = {
      "rigid_diaphragms": [
          {"name": "slabs", "selection": Selection(
              element_types=["Area"], sections=["Slab 200"])},
      ],
  }
  ```

  Matching **area** elements contribute their vertex nodes; matching
  **frame** elements contribute both end nodes.  The union (deduplicated,
  first‑seen order) becomes the group.

Each group produces **one independent ``rigidDiaphragm``**.  Groups at the
same elevation are **not** merged — this preserves separate wings or cores
separated by a seismic gap.  A group's elevation is taken as the mean Z of
its resolved nodes.

### 3.3 Grouping behaviour

- **S2K joint constraints** — each Z‑axis ``DIAPHRAGM`` constraint in
  ``CONSTRAINT DEFINITIONS - DIAPHRAGM`` + ``JOINT CONSTRAINT ASSIGNMENTS``
  becomes one component, preserving the S2K constraint grouping.
- **Area-derived levels** — when no explicit constraints exist and
  ``rigid_diaphragms`` is absent, the Preprocessor records only mean‑Z
  levels (no components) and the builder applies **no** rigid diaphragms
  (shell elements already provide in‑plane stiffness).  Slab levels are
  applied only with an explicit ``rigid_diaphragms: True`` (or a legacy
  ``[z1, z2, ...]`` list): all nodes near each level form a single
  diaphragm.
- **Storey detection (``True``)** — each ``StoryLevel`` from
  ``identify_stories()`` becomes one component.
