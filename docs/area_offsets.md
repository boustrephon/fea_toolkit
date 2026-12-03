---
title: "Area Joint Offsets (Shell Insertion Point)"
description: "How SAP2000 AREA OVERWRITES - JOINT OFFSETS are carried onto the OpenSees shell — offset nodes + rigid links (no native shell offset), the shared area_offset_vectors helper, and the non-uniform/OffsetOver caveat."
status: "complete"
tags: [offsets, shells, areas, rigid-links, sap2000]
category: [model-features]
related: [member_offsets.md, parser_coverage.md, builder_reference.md, shell_openings.md]
---
# Area Joint Offsets (Shell Insertion Point)

> **Status: ✅ Complete.**  Each corner is offset by its own `Offset1..4`
> value along the face normal (the common case is uniform, all four equal);
> the `OffsetOver` distinction is parsed but deferred.

An SAP2000 area object can carry an *area joint offset*
(`AREA OVERWRITES - JOINT OFFSETS`): a per-corner translation of the shell's
reference surface along the area's local 3 axis (the face normal).  It is the
**shell's cardinal point (insertion point)** — the 2-D analogue of a frame's
insertion point, where the reference surface through the corner joints is
offset from the shell mid-surface that carries the stiffness.

For a pile cap drawn with its **top at the joints** (Z = 5.0) and thickness 2.5,
`Offset1..4 = -1.25` moves the mid-surface to Z = 3.75 so the physical slab
spans [2.5, 5.0].  CSI models that offset as a **rigid** connection: the shell
flexes about its mid-surface while the corner joints stay at the reference
surface.

## 1. Data model

- `AreaElement.joint_offsets: Optional[list[float]]` — `Offset1..Offset4`, and
  `AreaElement.offset_over: str` — the `OffsetOver` column (parsed, retained).
- `MeshModel.area_offsets: dict[str, AreaOffset]` — presentation metadata: the
  resolved per-corner global offset vectors plus `offset_over`, so a viewer can
  draw the reference surface at the joints distinct from the offset mid-surface.

## 2. Resolution — the Preprocessor, not the builder

There is **no native shell offset** in OpenSees (`ShellDKGQ` / `ASDShellQ4` /
`ShellNLDKGQ` take only `(tag, nodes…, secTag)`), unlike a frame's `-jntOffset`.
The offset is therefore a **topology mutation** and belongs in the Preprocessor
(`.clinerules` §3.2), applied **before** area splitting and meshing:

1. `Preprocessor._apply_area_offsets()` runs for each active, non-null,
   non-opening, non-loads-only area carrying `joint_offsets`:
   - creates offset corner nodes at `joint + offset · local3` (deduplicated by
     coordinate, so co-planar same-offset neighbours share them),
   - rewires the area's corner `node_ids` to the offset nodes (copy-on-write),
   - appends one rigid link per corner — `(link_id, joint, offset_node, tag)` —
     to the shared `MeshModel.offset_rigid_links` list (deduplicated by node pair).
2. The split/mesh passes then operate on the offset surface, so the whole shell
   mesh is generated on the mid-surface for the cost of four corner links.

The shared helper is
:func:`fea_toolkit.model.geometry.area_offset_vectors` (face normal from the
**raw** corner order — SAP2000's right-hand-rule local 3, not the mesh's CCW
shell normal).

## 3. Emission — one spelling with frame offsets

The builder's existing `offset_rigid_links` loop emits the area-offset links
identically to frame end offsets:

| `rigid_offset_method` | Mechanism | Notes |
|---|---|---|
| `"beam"` (and the `"jntOffset"` default) | stiff `elasticBeamColumn` (`-mass 0`) | no MPC; ill-conditions under PDelta; rigid-zone mass dropped |
| `"mpc"` | `rigidLink("beam")` | exact, but conflicts with `rigidDiaphragm` / BODY on the same joints |

The link tuple is always ordered `(joint, offset node)`, which the builder's MPC
branch reads as `(master, slave)`.

## 4. Caveats

- **Per-corner.** Each corner is offset by its own `Offset1..4` value along the
  face normal (the common case is a uniform offset, all four equal).  A zero
  offset keeps the original joint — no offset node or zero-length rigid link.
- **`OffsetOver` not distinguished.** `"Object"` and `"Joint"` both collapse to
  a per-corner normal translation.
- **Mass.** The stiff-link route drops the rigid-zone mass (as it does for
  frame offsets — `member_offsets.md` §9).

## 5. Consumers

- **Builder** — emits the frozen offset nodes + rigid links + shells on the
  mid-surface.
- **Viewer / Rhino** — shells render at the offset surface automatically;
  `MeshModel.area_offsets` is retained for a future "reference surface vs solid"
  presentation.
- **Review** — `unconnected_plane_nodes` projects onto the offset mid-surface.
