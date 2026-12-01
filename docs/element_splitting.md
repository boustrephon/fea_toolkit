---
title: "Element Splitting"
description: "Splitting frame elements at joints and intersections with parent-child tracking and load redistribution."
status: "complete"
tags: [elements, splitting, meshing, load-redistribution]
category: [model-features]
related: [element_classification.md, builder_reference.md, workflow.md, member_offsets.md]
---
# Element splitting

The ``geometry.split_elements()`` function supports two independent
auto-mesh flags:

| ``AtJoints`` | ``AtFrames`` | Splits at |
|:----------:|:----------:|-----------|
| ``True`` | ``False`` | Existing joint nodes on the element |
| ``False`` | ``True`` | Frame-frame intersections (new nodes created) |
| ``True`` | ``True`` | Both |
| ``False`` | ``False`` | No splitting |

A third mode — **storey-level splitting** — is logically independent
and would use a separate config option.

---

## 1. ``AtJoints`` — split at existing nodes

Elements are split wherever an existing node lies on the element line
segment.  A spatial grid finds intermediate nodes.  No new nodes are
created — only existing joint nodes are used.

## 2. ``AtFrames`` — split at frame-frame intersections

Elements with ``AtFrames=True`` are tested pairwise for 3D line-segment
intersection.  A new ``Node`` (ID ``split_n_*``) is created at each
interior intersection point.  Both crossing elements share the same node.

**Pairing rule**: both elements must have ``AtFrames=True`` — if only
one does, the pair is skipped.

**Node reuse**: if an intersection coincides with an existing joint node
(within tolerance), that node is reused rather than duplicated.

**Limitations**:
- Only coplanar line segments can intersect in 3D — skew lines are
  correctly ignored.
- Elements sharing a node are skipped (already connected).
- Split is performed once (not recursively) — all intersection points
  collected before splitting.
- ``AtFrames`` does not trigger ``AtJoints``, and vice versa.
- Near-identical ``t`` values from different sources are merged.

## 3. Builder integration

``Preprocessor.run()`` calls ``geometry.split_elements()``
and stores the resulting topology in ``self.split_elements`` /
``self.split_assignments`` / ``self.split_dist_loads``.
OpenSees domain creation (nodes, elements) is handled separately
by ``AnalysisBuilder.build_domain()``.

## 4. Interaction with frame end offsets

``split_elements()`` accepts an optional ``frame_end_offsets`` map.  A frame's
longitudinal end offsets (``end_i`` / ``end_j``) shorten its *flexible* span to
``[end_i/L, 1 − end_j/L]`` along the reference line, so:

- A split point (joint or frame intersection) that falls **inside a rigid end
  zone** is **omitted**, and a ``UserWarning`` is broadcast — the rigid offset
  already bridges that region, and splitting it would produce a child spanning
  only the rigid zone (which would then receive a ``-jntOffset`` longer than
  itself).
- A **non-uniform** distributed load (linear/trapezoidal) on an offset member
  is still redistributed relative to the *full* reference length, while
  OpenSees applies ``eleLoad`` over the *flexible* length; the child load
  intensities may be mis-scaled, so a ``UserWarning`` is emitted.  Uniform
  loads (constant intensity) are unaffected.

The Preprocessor and the Rhino importer both pass ``frame_end_offsets``
through, so the analysis model and the meshed Rhino view omit the same
rigid-zone splits.
