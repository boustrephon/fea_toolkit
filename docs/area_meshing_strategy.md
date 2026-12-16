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
| **0 — no meshing** | a shell whose loads reach the structure without a finer mesh (already-meshed export, or interior joints tied by rigid links / `BODY` constraints), or no `AREA AUTO MESH` and no interior joints | none | the area is built as-is; nothing to decide |
| **1 — structured** | multiple rectilinear shells, frame edges on areas, the wall/slab interface | `mesh_area_elements` (regular grid) + `split_areas_at_frame_edges` + either `split_slabs_at_walls` or `auto_edge_constraints` | the default; see §3 |
| **2 — Gmsh conforming** | warped quads, `n`-gon floors, complex boundaries where a grid is poor | `remesh_areas` (SAP2000 quad areas) or `mesh_floors` (SAFE floors) | opt-in via `mesh_method="gmsh"`; `mesh_floors` runs automatically when a SAFE `floor_mesh_options` is present |

> **Tier 0 is about load transfer, not joint count.**  An area without an
> auto-mesh assignment is "nothing to mesh" as long as every joint on its
> surface reaches the structure some other way — rigid links, a `BODY`
> (rigid-body) constraint, or a frame.  The Dolphin pile cap (§4) carries
> eight joints *inside* its footprint yet needs no mesh: they are tied by a
> `BODY2` rigid body and five rigid links down to the pile heads, so the
> single-quad shell is inert and `mesh_method` correctly no-ops.  A shell with
> interior joints and **no** such tie would need meshing to snap to them; that
> snapping remains unimplemented (P58), but it is a *connectivity* gap, not a
> mesh-quality one.

The switch is a flat Preprocessor/builder config key:

* **`mesh_method: "structured" | "gmsh"`** — how *SAP2000* areas are meshed
  (default `"structured"`, no behaviour change).  SAFE models always use
  `mesh_floors` regardless of this key.
* **`auto_edge_constraints: bool`** — after the domain is built, run
  `find_constraint_edges` and tie the detected coarse-fine tears with
  `apply_edge_constraints` (springs by default, `equationConstraint` MPCs when
  `constraint_method="penalty"`).  Default `False`.

``auto_edge_constraints`` is declared in ``workflow/config_keys.py``
(``BUILDER_CONFIG_KEYS``), so the GUI config editor exposes it.  ``mesh_method``
is declared in the ``mesh`` verb's ``MESH_PARAMS`` (``workflow/verbs/mesh.py``),
not in the config registry — the ``mesh`` verb exposes it directly.

## 2. Parent / child — the one convention every mesher shares

All three meshers follow the same "**create children, keep the parent**"
contract (mirroring frame splitting):

* the parent area is deactivated **copy-on-write**
  (`dataclasses.replace(..., inactive=True, child_ids=...)`), never mutated in
  place, so a caller's `SAPModelData` is untouched;
* each sub-element carries `parent_id`; the parent's `child_ids` lists every
  child carved from it;
* children inherit the parent's **section assignment and thickness** from every
  mesher; **group membership** (`Group.objects` gains `"Area:<child>"`) is
  propagated by `mesh_area_elements` and `remesh_areas` (both accept a
  `groups` argument), but **not** by `mesh_floors` (which has no `groups`
  parameter);
* build-time and downstream code skip `inactive` parents.

`mesh_area_elements` set this pattern first; `remesh_areas` and `mesh_floors`
now match it for the parent↔child provenance and the section/thickness
inheritance — group propagation is `mesh_area_elements` / `remesh_areas` only.
This is what lets `MeshModel.area_offsets` (see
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

**Dolphin (Tier 0, through constraints not mesh)** —
`…/Dolphin_2_01-12-2026/Dolphin_r2.s2k` (2 areas — a pile-cap shell + a null
"NONE" wave-load patch, 189 frames, 206 nodes, **no `AREA AUTO MESH`**).  The
pile cap (AREA 6, corners `3001`–`3004` at `Z=5.0`, 2.5 m thick, offset −1.25 →
mid-surface `Z=3.75`) carries 8 joints inside its footprint that are not its
corners — `100/200/300/400/500` (the five pile-location points) and
`3005/3006/3007` (bollard / dead / wind / live load points) — but they are
connected **through the constraint graph, not the shell**:

* `BODY2` rigidly ties the 12 cap-top joints (4 corners + 8 interior);
* five **rigid links** (`Rigid` property, all six DOFs) run `100↔101 … 500↔501`
  down the 2.5 m cap thickness to the pile heads;
* `BODY1` rigidly ties the 9 pile-head joints (5 heads + 4 null-patch corners).

The load path is loads → `BODY2` → rigid links → `BODY1` → piles → soil
springs → restraints, and the single-quad shell is **inert** (its corner nodes
are rigid-body slaves, so it cannot bend).  `mesh_method` therefore correctly
no-ops — there is nothing a finer mesh would do, because the cap's stiffness
comes from the rigid bodies and links, not the shell.  This is the case that
exercises the area-offset → shell path *and* the constraint graph together;
the review must not mis-flag the constrained interior joints as floating (it
did, before `floating_load_nodes` learned about constraint membership).  Note
the "Rigid" links are emitted as stiff `elasticBeamColumn` members (a scaled
rigid section, the same stiff-beam representation the frame-end offsets use),
not true rigid MPCs — a fidelity gap tracked in P58.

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

