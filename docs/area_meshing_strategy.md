---
title: "Area Meshing Strategy"
description: "How shell areas are meshed for OpenSees — the three-tier strategy (no mesh / structured grid / Gmsh conforming), the two wall-slab connection mechanisms (post-process ties vs conforming split), the parent-child + property-inheritance convention shared by every mesher, and the measured results on the Admin building that justify the defaults."
status: "complete"
tags: [meshing, shells, areas, gmsh, wall-slab, edge-constraints, structured, strategy]
category: [model-features]
related: [workflow.md, builder_reference.md, shell_openings.md, area_offsets.md, constraint_detection.md]
---
# Area Meshing Strategy

> **Status: ✅ Complete** — the three meshing paths, the declarative
> `mesh_method` / `auto_edge_constraints` switches, and the parent-child
> convention below are all implemented and tested.  The strategy is
> *advisory* (like `docs/modeling_guidance.md`): the tiers are what has been
> observed to work, not a binding specification.

## 1. The three tiers, keyed on complexity

Meshing requirements should scale with the geometry, not force one mesher on
every model.  There are three tiers:

| Tier | Trigger | Path | Notes |
|---|---|---|---|
| **0 — no meshing** | a single shell, an already-meshed export, or no `AREA AUTO MESH` assignment | none | the area is built as-is; nothing to decide |
| **1 — structured** | multiple rectilinear shells, frame edges on areas, the wall/slab interface | `mesh_area_elements` (regular grid) + `split_areas_at_frame_edges` + either `split_slabs_at_walls` or `auto_edge_constraints` | the default; see §3 |
| **2 — Gmsh conforming** | warped quads, `n`-gon floors, complex boundaries where a grid is poor | `remesh_areas` (SAP2000 quad areas) or `mesh_floors` (SAFE floors) | opt-in via `mesh_method="gmsh"`; `mesh_floors` runs automatically when a SAFE `floor_mesh_options` is present |

The switch is a flat Preprocessor/builder config key:

* **`mesh_method: "structured" | "gmsh"`** — how *SAP2000* areas are meshed
  (default `"structured"`, no behaviour change).  SAFE models always use
  `mesh_floors` regardless of this key.
* **`auto_edge_constraints: bool`** — after the domain is built, run
  `find_constraint_edges` and tie the detected coarse-fine tears with
  `apply_edge_constraints` (springs by default, `equationConstraint` MPCs when
  `constraint_method="penalty"`).  Default `False`.

Both keys are declared in `workflow/config_keys.py`, so recipes and the GUI
config editor expose them; the `mesh` verb exposes `mesh_method` directly.

## 2. Parent / child — the one convention every mesher shares

All three meshers follow the same "**create children, keep the parent**"
contract (mirroring frame splitting):

* the parent area is deactivated **copy-on-write**
  (`dataclasses.replace(..., inactive=True, child_ids=...)`), never mutated in
  place, so a caller's `SAPModelData` is untouched;
* each sub-element carries `parent_id`; the parent's `child_ids` lists every
  child carved from it;
* children inherit the parent's **section assignment, thickness, and group
  membership** (`Group.objects` gains `"Area:<child>"`);
* build-time and downstream code skip `inactive` parents.

`mesh_area_elements` set this pattern first; `remesh_areas` and `mesh_floors`
now match it.  This is what lets `MeshModel.area_offsets` (see
`docs/area_offsets.md`) stay keyed to the *parent* — children are already on
the offset surface, so they must **not** re-apply the offset, and the
parent↔child link is the only record that survives subdivision.

## 3. The wall-slab interface — two ways to connect, not one

ETABS exports the wall meshed more finely than the slab, so the two meshes do
not share nodes along the interface.  There are two complementary ways to
close that gap, and a model needs at least one of them:

1. **Conforming split (preferred when topology may change).**
   `split_slabs_at_walls: True` (structured) cuts the slab along the wall
   lines before meshing, so the wall and slab meshes share the interface
   nodes.  In the Gmsh world the same idea is `mesh_floors`' embedded
   beam/column constraints and `split_areas_at_frame_edges`.

2. **Post-process tie (preferred when you must not re-mesh).**
   `find_constraint_edges` detects the coarse-fine tears and
   `apply_edge_constraints` ties each fine node to its coarse edge — springs
   (`twoNodeLink`) by default, or `equationConstraint` MPCs with
   `constraint_method="penalty"` (needs OpenSeesPy ≥ 3.8 / Python ≥ 3.12).
   `auto_edge_constraints: True` runs this automatically at build time; it is
   the declarative equivalent of the hand-rolled block that the Admin-building
   script (`local/admin_linear.py`) used to do after `build_domain()`.

**Known limitation of `remesh_areas`.**  Its OCC `add_surface_filling` can
embed a line constraint only when both endpoints are **corner** vertices of
the area; a mid-edge endpoint (the interior wall-line case) is skipped.  To
preserve an interior frame/wall line, split the area at that line first
(`split_areas_at_frame_edges` / `split_slabs_at_walls`) or use the GEO-based
`mesh_floors`, which embeds interior lines and support points correctly.

## 4. What the models measured

**Dolphin (Tier 0)** — `…/Dolphin_2_01-12-2026/Dolphin_r2.s2k` (2 areas — a
pile-cap shell + a null "NONE" load patch, 189 frames, 206 nodes, **no
`AREA AUTO MESH`**).  There is nothing to mesh: `mesh_method` is a no-op and
both paths leave the pile cap as a single quad, resolved onto its −1.25 Z
offset surface (`Z=3.75`, 4 rigid links, `MeshModel.area_offsets` retained) —
1 active shell, 0 quality warnings.  This is the case to sanity-check the
area-offset → mesh interaction (§2): the offset corner nodes *are* the
shell's corners, so no per-child offset is needed.

**Admin building (Tier 1)** — `local/CLP_BSDG_Latest_Models/Admin_Building/Admin_building.s2k`
(323 areas, 72 auto-meshed, 516 frames, 443 nodes):

| Metric | structured (default) | gmsh (`remesh_areas`) |
|---|---|---|
| Active quads | 1002 | 377 (5-area subset) |
| Quality warnings | **0** | 33 (skew up to **52°** vs the 30° limit) |
| Aspect ratio (min/med/max) | 1.00 / 1.36 / 4.00 | 1.00 / 1.36 / 3.00 |
| Skew (max) | **0°** | 52.1° |
| Flatness | 0 | 0 |
| Wall-slab tears (`find_constraint_edges`) | **161** | — |
| Preprocess time | **0.5 s** | 80 s+ end-to-end |

And the `auto_edge_constraints` validation on the same model:

* 161 tears detected → **1100 springs** applied;
* modal first four modes **without** ties: 1.78 / 1.86 / 1.94 / 2.01 Hz;
  **with** ties: 3.36 / 5.14 / 5.14 / 5.83 Hz — the ties restore wall-slab
  compatibility and stiffen the first mode ~2× (the model is *softened*, not
  singular, by the un-tied tears, because the walls still reach the slabs
  through the frame beams).

## 5. Guidance

1. **Start with the default** (`mesh_method="structured"`).  Rectilinear
   floors are its home turf: a regular grid is optimal (zero skew/flatness)
   and fast.
2. **Reach for Gmsh only when the geometry needs it** — warped quads,
   `n`-gon floors, curved or irregular boundaries.  For SAFE floor models
   `mesh_floors` runs automatically and is the scalable Gmsh path (it batches
   a whole level in one Gmsh session); the per-area OCC `remesh_areas` path is
   correct but slow for large area counts, so prefer it for a few, awkwardly
   shaped quads.
3. **Always close the wall-slab interface.**  Choose *one*: `split_slabs_at_walls`
   (conforming) for accuracy, or `auto_edge_constraints` (post-process tie)
   when you must not re-mesh.  Do not leave the interface un-tied — it makes
   the model artificially soft.
4. **Trust the parent-child contract.**  Because every mesher now keeps the
   parent and records its children, provenance (sections, groups, area
   offsets) survives subdivision without re-derivation.

