---
title: "Direct Analysis Method (DAM) — steel-frame second-order analysis and design"
description: "Design note: how the fea_toolkit maps onto AISC 360-16 Chapter C (the Direct Analysis Method) and what remains to close the gap."
status: "draft"
tags: [planning, stability, steel, analysis, design]
category: [planning]
---

# Direct Analysis Method (DAM) — steel frames

## 1. The code requirement

AISC 360-16 **Chapter C** (the Direct Analysis Method, DAM) is the modern way
to do second-order stability analysis and design of steel frames.  It replaces
the old effective-length-factor (`K`) alignment charts with four explicit
requirements that are applied *in the analysis itself*, so members can be
designed with `K = 1.0`:

1. **A second-order analysis** that captures both **P-Δ** (storey sway) and
   **P-δ** (member bowing) effects — either a rigorous second-order elastic
   analysis, or a first-order analysis amplified by the moment-magnification
   factors `B1` (no-sway, P-δ) and `B2` (sway, P-Δ) of Appendix 8.
2. **Initial imperfections**, represented as **notional loads**
   `N_i = 0.002 α Y_i` applied laterally at each storey (the frame
   out-of-plumbness), with `α = 1.0` (LRFD) / `1.6` (ASD).
3. **Reduced stiffness** to account for residual stresses and member
   out-of-straightness: `EA* = 0.8 EA` and `EI* = 0.8 τ_b EI`, where
   `τ_b = 1.0` when `α P_r/P_y ≤ 0.5` and
   `τ_b = 4 (α P_r/P_y) [1 − (α P_r/P_y)]` otherwise (`P_y = A_g F_y`).
4. **Member design with `K = 1.0`**, using the second-order forces in the
   interaction equations (Chapter H1) — the out-of-straightness is already
   handled by the notional loads + stiffness reduction, so no effective-length
   factor is used.

Notional loads are added to all **gravity** load combinations; they may be
omitted from combinations that already include seismic or wind lateral loads
only when the specified second-order-to-first-order drift ratio is at most 1.7
in every story — otherwise include notional loads in those combinations too.

## 2. What the toolkit already has

| DAM ingredient | fea_toolkit | Status |
|---|---|---|
| Second-order (P-Δ) analysis | `AnalysisBuilder` config `geom_transf_type="PDelta"` (or `"Corotational"`); the pushover path already defaults subdivided elements to `PDelta` | ✅ available |
| P-δ (member bowing) capture | member subdivision (`subdivide_members_for_span_loads`, P50) gives intermediate nodes the bow can act through; or the `B1` amplification | ⚠️ partial (see below) |
| Story P-Δ screening (`B2`) | `storey_stability_coefficient` (θ) — the generic `1/(1 − θ)` amplifier; AISC `B2 = 1/(1 − α·P_story/P_e,story)` with `P_e,story = R_M·Σ(HL/Δ_H)` and `α = 1.0` (LRFD) / `1.6` (ASD) | ✅ landed (D) |
| Member P-δ screening (`B1`) | `moment_amplification_factor` / `member_stability` in `capacity/stability.py` (L3) | ✅ landed (L3) |
| Notional loads `0.002 α Y_i` | the `notional_loads` verb → lateral `JointLoad`s at each storey (gravity `Yᵢ` from `storey_gravity_loads`) | ✅ landed |
| Reduced stiffness `0.8 τ_b EI`, `0.8 EA` | the `dam_reduced_stiffness` verb → `AMod`/`I2Mod`/`I3Mod` modifiers via `tau_b` / `reduced_axial_stiffness` / `reduced_flexural_stiffness` | ✅ landed |
| Member design `K = 1` + H1 interaction | `capacity/aisc360.py` (`member_design_check` + §E3/§F2) and the `member_design_check` verb | ✅ landed |

## 3. The one thing to get right — P-δ is not P-Δ

OpenSees' `PDelta` transformation applies the geometric-stiffness effect of the
axial force to the **nodal (chord)** displacements — that is **P-Δ** (storey
sway).  It does **not** capture the member's *own* bow between its ends (P-δ)
for a single-span displacement-based element (`elasticBeamColumn`,
`dispBeamColumn`), because the element's internal-force interpolation acts on
the straight chord.

Three ways to capture P-δ, all already expressible in the toolkit:

1. **Subdivide the member** (P50's `subdivide_members_for_span_loads`) so the
   intermediate nodes can displace — `PDelta` then picks up the bow.  This is
   the rigorous route and reuses machinery that already exists.
2. **Use an internally geometrically nonlinear element** — the
   `dispBeamColumnNL` / `forceBeamColumnCBDI` / `mixedBeamColumn
   -geomNonlinear` / `ElasticTimoshenkoBeam -geomNonlinear` family, which carry
   P-δ in the basic system (see below).  A standard `forceBeamColumn` alone
   does **not** provide internal geometric nonlinearity; mind the conditioning
   caveat in §3.13.
3. **Apply the analytical `B1`** from `moment_amplification_factor` — the
   amplified-first-order route, exact in the elastic range and the intended
   use of L3.

So the two DAM routes map cleanly: **rigorous** = `PDelta` + subdivision (and
notional loads + reduced stiffness), and **amplified** = first-order analysis +
`B1` (L3) + `B2` (θ) + notional loads.  The `B/C` deferral is precisely the
"report the rigorous second-order forces faithfully" half of the rigorous
route.

## 4. What remains (the gap list)

1. ~~**`capacity/aisc360.py`**~~ ✅ **Landed 2026-12-07** — the DAM code module
   now holds `tau_b`, the `0.8` stiffness factors (`reduced_axial_stiffness` /
   `reduced_flexural_stiffness`), `cm_factor`, `b1_moment_amplification` /
   `b2_moment_amplification`, `notional_load` (`N_i = 0.002·α·Y_i`), and the H1
   interaction (`h1_interaction`), each with a stable `clause_key`.  Registered
   in `capacity/__init__.py`; `tests/test_capacity_aisc360.py`.  Items 2–4 below
   (the notional-load *generation* verb, reduced-stiffness *application* and
   `K = 1` design *wiring*) landed the same day — see each entry below.
2. ~~**Notional-load generation**~~ ✅ **Landed 2026-12-07** — the
   `notional_loads` verb emits `Nᵢ = 0.002·α·Yᵢ` as lateral `JointLoad`s at each
   storey (the direction set is one step per direction), with the storey gravity
   `Yᵢ` tallied by `model.self_weight.storey_gravity_loads` (frame self-weight +
   downward joint loads, attributed to storey levels via
   `storey_levels_from_z`), placed in proportion to each node's gravity
   contribution.  The tally is **unfactored and pattern-merged** — the verb
   sums gravity as-authored and leaves per-pattern combination factoring to the
   case definitions.  Its ``pattern`` parameter names the **output** pattern the
   emitted loads are written under (one step per lateral direction), **not** a
   source-pattern filter.  Authoring **unfiltered** notional steps — separate
   steps that differ only in their output ``pattern``, each still tallying the
   *merged* gravity — cannot reproduce a factored combination's
   `1.2·DEAD + 1.6·LIVE` split.  To keep the DEAD and LIVE contributions
   distinct, author **source-filtered** notional steps — one per source
   pattern, passing it as ``source_pattern`` so each pattern's gravity is
   tallied before it is merged.  Factoring the merged
   total at the case level is correct **only** when the combination's effective
   gravity factor is identical at every storey — the DEAD and LIVE storey
   distributions being proportional, or the DEAD and LIVE factors being equal
   (equal factors give the identical effective factor at every storey despite
   differing distributions) — a merged total cannot recover differing
   per-pattern contributions; see ``storey_gravity_loads``'s note.
   `tests/test_notional_loads.py`.
3. ~~**Reduced-stiffness application**~~ ✅ **Landed 2026-12-07** — the
   `dam_reduced_stiffness` workflow verb applies the two reductions **separately**
   as the section's stiffness **modifiers** (`AMod → 0.8·AMod`,
   `I2Mod/I3Mod → 0.8·τ_b·I2Mod/I3Mod`), never a single shared `E`; the gross
   `A`/`I33`/`I22` are **preserved** so gravity self-weight and member capacity
   keep the gross section while only the analysis stiffness is reduced.  It
   delegates to `capacity/aisc360.reduced_axial_stiffness` /
   `reduced_flexural_stiffness` (the SI→model-unit conversion stays on the
   existing `scale_material_dict` path, applied exactly once).  It is **opt-in
   and AISC-scoped** — a recipe that omits the step (EC3 / GB 50017 / HK, or
   AISC ELM) is untouched.  `tests/test_dam_reduced_stiffness.py`.
4. ~~**`K = 1` design wiring**~~ ✅ **Landed 2026-12-07** — `capacity/aisc360.py`
   now holds the §E3 column strength (`flexural_buckling_stress` /
   `column_strength`), the §F2 flexural strength (`plastic_moment` plus
   `flexural_strength` — the lateral-torsional-buckling reduction over the three
   `Lb` regimes), and `member_design_check`, which feeds the second-order (or
   B1/B2-amplified) demands into a per-member §H1.1 DCR (`MemberDesignResult`)
   at `K = 1`.  It shares `euler_buckling_load` with `member_stability` (the P-δ
   screen) and resolves each member to its root parent; several collinear roots
   can be combined into one member via the verb's `member_groups` map, and an
   optional `Lb` map switches the major-axis capacity from plastic to
   LTB-reduced.
   `tests/test_aisc360_member_design.py` (a synthetic column plus a real W14×48
   from the in-code AISC table) and `tests/test_aisc360_design_examples.py`
   (regression against published AISC *Design Examples* E.1D / E.1A / H.1A —
   `Fcr`, `Pn`, `φcPn`, the H1-1a interaction ratio and the LTB-reduced `φbMnx`
   all reproduced).  A `member_design_check` `TABLE` verb (see §4.1) surfaces the
   per-member DCR — either from a recipe's supplied demand dicts, or end-to-end
   from a solved case's element forces (its ``case`` parameter).

### 4.1 `member_design_check` — end-to-end consumer wiring

The design step reads its demands from one of two places (the verb's ``case``
parameter selects):

* **a solved case** (``case="DEAD"``, …) — the verb assembles the in-memory
  archive from ``context.case_results`` (the same ``results_arrays`` +
  ``NpzResultsRepository`` seam :mod:`fea_toolkit.workflow.verbs.chart` uses),
  reads the case's element end forces with
  ``ResultsRepository.element_forces(case)``, and reduces them to the three
  demand dicts with :func:`fea_toolkit.capacity.aisc360.member_demands_from_forces`.
* **explicit demand dicts** (``case`` empty) — the step's ``axial`` /
  ``moment_major`` / ``moment_minor`` dicts, for a hand-fed second-order (or
  B1/B2-amplified) demand.

The recipe is the ordinary prepare-then-solve chain:

```python
Recipe(steps=[
    Step("mesh"),
    Step("run_static", params={"cases": {"DEAD": {"DEAD": 1.0}}}),
    Step("member_design_check", params={"case": "DEAD", "Lb": {"1": 3.0}}),
])
```

**Member identification — the design member is the root, not the element.**  A
SAP2000 frame authored between connections (or lateral restraint points) is the
*design member*; the ``mesh`` step may subdivide it into several FEA leaf
sub-elements (``parent_id`` / ``child_ids``, the inactive parent retained).  The
check therefore resolves each id to its **root parent** and *envelopes* the leaf
forces onto it — the most compressive axial and the largest-magnitude moments
across the sub-elements.  So the check is one row per member, never one row per
sub-element.  Each row's **``leaves`` column** lists the sub-elements whose
forces were enveloped, making the member → elements mapping explicit and
reviewable.

**Grouping collinear roots.**  A physical member is sometimes authored as a
*string* of collinear frames — a column broken at every floor, or a beam split
at an intermediate load point — so no single parent spans the full member.  The
``member_groups`` parameter combines such a string into one design member:

```python
Step("member_design_check", params={
    "case": "DEAD",
    "member_groups": {"C1": ["101", "102", "103"]},  # three floor segments
})
```

Each group is checked **once** under its label: its demands are enveloped over
all the listed elements, its §E3 length is the *sum* of their spans (the
end-to-end length), and the ``leaves`` column then lists every element in the
chain.

**Uniform-section chains only.**  ``member_groups`` assumes every element in a
group shares *one* cross-section — it takes the first element's section and
checks the whole chain against it.  That is the right model for a member whose
segments were introduced only by framing (floor breaks, load points) but are
physically the same shape.  It is **not** a substitute for a genuinely *stepped*
or *tapered* member — a fabricated plate girder with a variable flange, or a
column with a reduced section over part of its height — whose strength must be
assessed segment-by-segment.

*Future development (not needed now):* non-uniform-section chains.  A proper
treatment would give the group a **list of section names (one per segment)** or
a step/taper definition, evaluate each segment's §E3 / §F2 capacity against its
own section and unbraced length, and take the worst DCR along the member
(AISC 360 **§E6 built-up / tapered members** and the **§F flexural provisions for
tapered members** are the governing clauses).  Until then, a stepped member must
be authored as separate ``member_groups`` labels (or checked element-by-element)
so no segment is checked against a neighbouring segment's section.

**Force reduction** (:func:`~fea_toolkit.capacity.aisc360.member_demands_from_forces`),
from the local end forces (``localForces`` 12-component order
``(N, Vy, Vz, T, My, Mz)`` per end):

* ``Pr`` (compression) = ``max(0, fx_i, −fx_j)`` — the local ``fx`` is
  **compression-positive** at the I-end (a compressed column yields ``fx_i = +P``);
  the negated J-end force is also admitted for archives whose I-end value is
  absent or not the compression sample.  A member in tension clamps to ``0``
  (§H1 is the compression + bending check).
* ``Mrx`` (major, local 3-3) = ``max(|mz_i|, |mz_j|)``.
* ``Mry`` (minor, local 2-2) = ``max(|my_i|, |my_j|)``.

``Lb`` (the unbraced length for §F2 lateral-torsional buckling) stays a
user-supplied modelling input — it is a property of the lateral restraint, not
something the solve can derive.  Members whose section, material or ``Fy`` is
missing are skipped, not given fabricated capacities — as are, on the
solved-case path, members whose governing moment is **interior**: one carrying
a span (distributed) load or an interior point load, or one under compression
with equal single-curvature end moments, whose P-δ interior moment the
end-forces envelope understates.


## 5. Verdict

**Yes — the toolkit can get there.**  The two hard parts (second-order analysis
via `PDelta`, and the member/story second-order screening via L3/D) are already
in place; DAM adds a *loads* step (notional loads), a *stiffness* step
(`τ_b`), and a *design* step (H1 with `K = 1`).  Those three are all
"one module + one generator + one scale step", not new analysis machinery —
they slot into the existing `capacity/` / `_loads_infer.py` / workflow-verb
architecture.

## 6. Relationship to the second-order work

- **A** (first-order reconstruction, default) is the base the amplified route
  starts from.
- **D** (θ) and **L3** (`member_stability`) are the *screening* layer — they
  decide whether DAM is even needed, and they are the `B2`/`B1` factors of the
  Appendix 8 route.
- **B/C** (faithful reporting of an already-second-order run) becomes
  **necessary** — but is *not yet implemented* — the moment a DAM case runs with
  `geom_transf_type="PDelta"`: at that point the member forces should be
  reported from the second-order solution, but today the reconstruction stays
  first-order, so it understates the interior moment by the `N·v` term (see
  *The missing N·v term* below).

## 7. The missing N·v term (B/C)

> ✅ **Landed 2026-12-06 (M1b).**  Option C is implemented — the `N·v`
> correction in `member_force_at_t` / `sample_member_forces` (via the optional
> `displaced_shape` bow), `bow_shape_from_displacements`, the `second_order`
> result flag, and the `sum_storey_forces(mode="cut")` wiring.  The end-to-end
> consumer wiring (building the bow from archive node displacements) and Option B
> (section-force response) remain.

**Finding (verified against the OpenSees formulation).**  A member under
`PDelta` carries the **same six force resultants** (`N, Vy, Vz, T, My, Mz`) as
a `Linear` member — the geometric nonlinearity lives *entirely in the
transformation*, not the element (Denavit & Hajjar 2013: "the elements have no
internal geometric nonlinearity … the difference lies in the geometric
transformation alone").  So there is no *different schema* of internal forces
to store; the P-Δ/P-δ effect appears **in the values** of `My`/`Mz` — and,
crucially, a single-span `dispBeamColumn`/`elasticBeamColumn` captures **no
P-δ** ("the lack of a critical load when only one element is used confirms no
P-δ geometric nonlinearity is implemented within the element").

`member_force_at_t` is therefore not missing a *new quantity* — it is missing
the **interior variation** of the second-order moment: it reconstructs
`M(x) = M_end + V_end·x + …` on the *undeformed* member, so feeding it a
second-order I-end force still omits `N·v(x)` along the span.  The end values
are right; the mid-span moment is first-order.

**Plan to close it (B/C).**

1. **Detect the transformation** — thread `geom_transf_type` (or a
   `second_order: bool` result flag) into the result schema / case metadata, so
   a consumer knows whether the case was second-order.
2. **Option C (recommended) — explicit `N·v`.**  In `member_force_at_t` /
   `sample_member_forces`, accept an optional displaced shape (the two end
   transverse displacements, or per-station `v` from stored `node_dx/dy/dz`)
   and add `N(x)·v(x)` to `My`/`Mz` (and the `N·dv/dx` shear).  Continuous and
   cheap, using displacements already in the archive.
3. **Option B (fallback) — section-force response.**  For force-based
   (`forceBeamColumn`/`nonlinearBeamColumn`) elements the section response is
   the true second-order interior force; for `dispBeamColumn` it is
   discretisation-approximate, so it is the fallback, not the default.
4. **P-δ capture at the element level** — see the next section: **subdivision**
   of the member, or an **internally geometrically nonlinear element** (the
   `-geomNonlinear` / `NL` / `CBDI` family), so the *analysis* itself carries
   P-δ and the reconstruction has a true second-order end state to work from.

### 7.1 End-to-end consumer wiring (how the bow reaches the report)

The plumbing is in place — `member_force_at_t` / `sample_member_forces` accept the
`displaced_shape` bow, `bow_shape_from_displacements` builds it, `analysis/static.py`
flags `second_order` in the result metadata, and `sum_storey_forces(mode="cut")`
threads a per-member `displaced_shape` key.  The one remaining step is the
**caller-side assembly** — the report's storey-force plot (`plotting/force_diagram.py`
`_build_storey_series`) and the per-member force diagram (`plotting/viewer.py`
`overlay_forces`) must build the bow and hand it in.  The flow, per case and per
member:

1. **Resolve the member's node sequence.**  Walk the parent→child hierarchy
   (`parent_id` / `child_ids` / `t_locations`) to get the ordered node tags from
   one end to the other, including the interior nodes a subdivided member gained
   (P50).  A **two-node** member has no interior nodes, so its bow is zero — the
   reconstruction is the straight-chord transport (today's behaviour).
2. **Read the node displacements** for the case — the archive's `node_dx/dy/dz`
   (or `ResultsRepository.nodal_displacements(case)`, `{node_id: (dx, dy, dz)}`).
3. **Compute the local axes** with `get_local_axes(axis, angle)` (the member's
   `angle` and its chord vector).
4. **Build the bow callable:**
   `bow_shape_from_displacements(node_tags, node_xyz, node_disp, vx, vy, vz, length)`.
5. **Pass it in** — as `member["displaced_shape"]` for `sum_storey_forces`, or as
   the `displaced_shape=` kwarg to `sample_member_forces` for the per-member
   diagram.

Gate on the result's `second_order` flag (`metadata["second_order"]`, or
`config["geom_transf_type"] in ("PDelta", "Corotational")`): a **first-order** case
has no bow to add, so pass `None` (the reconstruction is bit-identical to today).
A subdivided member whose interior node displacements are missing in the archive
degrades to the zero bow — never an error.

**Granularity.**  The archive stores forces **per child element** (two nodes each),
so a child's own bow is zero — the straight-chord transport is already exact for
it.  The `N·v` correction is a **parent-level** quantity: it applies when a
consumer *groups* a subdivided member's children back into the parent (via
`parent_id` / `child_ids`) and reconstructs the **parent's** interior force from the
parent's end force plus the interior (child-boundary) node displacements.  A
consumer that only walks the archive's per-child records needs no bow — each child
is straight, so `member_force_at_t` on it is already exact.  That per-child
exactness is **formulation-dependent**: it holds for a straight-chord element
(`elasticBeamColumn`, `dispBeamColumn`), whose two-node record carries no
internal bow, but **not** for an internally geometrically nonlinear child such as
`forceBeamColumnCBDI`, which can carry P-δ *within* a single two-node element.
Consumers must therefore not omit bow or section-response handling solely
because a record has two nodes; the parent-level `N·v` guidance above applies
whenever the formulation itself does not already carry the internal P-δ.

```python
import numpy as np
from typing import Callable, Optional

from fea_toolkit.model.geometry import get_local_axes
from fea_toolkit.model.geometry_frames import bow_shape_from_displacements


def ordered_node_sequence(elem, geometry) -> list[str]:
    """Ordered node ids from the member's I-end to its J-end.

    Walks the ``parent_id`` / ``child_ids`` hierarchy so a subdivided member's
    interior (split) nodes are included in geometric order.
    """
    elements = geometry.frame_elements

    def walk(eid: str) -> list[str]:
        e = elements.get(eid)
        if e is None:
            return []
        kids = [k for k in getattr(e, "child_ids", ()) or ()]
        if not kids:
            return [e.node_i, e.node_j]
        seq = [e.node_i]
        for k in kids:
            seq.extend(walk(k)[1:])  # drop each child's shared leading node
        return seq

    return walk(elem.elem_id)


def chord_vector(node_xyz, a, b) -> np.ndarray:
    """The member's chord vector from end *a* to end *b*."""
    return np.asarray(node_xyz[b], dtype=float) - np.asarray(node_xyz[a], dtype=float)


def chord_length(node_xyz, a, b) -> float:
    """The member's chord length."""
    return float(np.linalg.norm(chord_vector(node_xyz, a, b)))


def member_bow(elem, node_xyz, node_disp, geometry) -> Optional[Callable]:
    """Build the N·v bow for one (possibly subdivided) member, or None."""
    tags = ordered_node_sequence(elem, geometry)      # parent + interior children
    if len(tags) < 3:                                 # two-node member → no bow
        return None
    axis = chord_vector(node_xyz, tags[0], tags[-1])
    vx, vy, vz = get_local_axes(axis, elem.angle)
    length = chord_length(node_xyz, tags[0], tags[-1])
    return bow_shape_from_displacements(tags, node_xyz, node_disp, vx, vy, vz, length)
```

### 7.2 Section-force response (Option B) — what it means and what it affects

The current `AnalysisBuilder.extract_section_force_stations` is the **statics**
reconstruction (`member_force_at_t`) — exact for elastic and post-yield members,
but **first-order** (it omits the `N·v` term).  **Option B** is the element's *own*
**section-force response** — `eleResponse(tag, "section", secNum, "force")` at the
integration points — which is the raw section force field the element computed
internally, *including* the geometric-stiffness term.  ``secNum`` is the
**integration-point number** (1-based, in the range ``1 … numSections``), not a
section tag:

| Element family | Section response (`eleResponse("section")`) |
|---|---|
| **Force-based (conventional)** — `forceBeamColumn`, `nonlinearBeamColumn` under `PDelta` | The section forces reflect the chord P-Δ, **not** the internal member-bow P-δ: these flexibility elements carry no in-basic-system geometric nonlinearity, so a single element has no internal P-δ for the section query to report.  Subdivide the member when its interior P-δ must be represented. |
| **Force-based (geometrically nonlinear)** — `forceBeamColumnCBDI`, `mixedBeamColumn -geomNonlinear` | The **true** second-order interior force: the formulation carries P-δ in the basic system and enforces equilibrium at each section, so the section forces reflect the internal P-δ geometric stiffness. |
| **Displacement-based** — `dispBeamColumn`, `elasticBeamColumn` | **Discretisation-approximate**: interpolated from the nodal displacements through the shape functions, so it is *not* a reliable second-order interior force. |

**What it affects** — only the *reported interior force of a **single-element
member** run second-order without subdivision*.  For a subdivided member whose
children are **straight-chord** elements (`elasticBeamColumn`, `dispBeamColumn`)
the intermediate node displacements give an exact bow (Option C) with no extra
OpenSees calls, so Option B is unnecessary there.  That shortcut does **not**
apply to internally geometrically nonlinear children (`forceBeamColumnCBDI`,
etc.), which carry P-δ *within* a single element that the node-displacement bow
cannot recover — such children still need the section-response handling.  For a
single displacement-based element, Option B is approximate and adds nothing.
So Option B is the narrow, opt-in fallback for a **single force-based element**
— e.g. `fiber_element_type = "forceBeamColumnCBDI"` (M1a) with no subdivision —
where the archive has no interior nodes and the statics reconstruction would
understate the mid-span moment by the `N·v` term.  It is a documented path,
**not** the default; the rigorous DAM route remains `PDelta` + subdivision +
Option C.

## 8. OpenSees second-order / warping element options

Beyond `PDelta` (chord P-Δ only), OpenSees offers member-level capabilities
the DAM/HK route should use:

- **`Corotational` transformation** — a large-displacement member formulation
  (rigid-body motion + small-strain superelement).  A single conventional
  `elasticBeamColumn` under `Corotational` still does **not** capture internal
  member bowing (P-δ) or a finite pin-ended buckling load — the element is
  geometrically linear in the corotational frame, so only the chord rotation is
  captured.  P-δ within one member requires **suitable subdivision** or an
  **internally geometrically nonlinear element** (the `-geomNonlinear` / `NL` /
  `CBDI` family below).  Caveat (project §5.7): it does **not** support
  `eleLoad` in 3D, so the builder converts span loads to their
  statically-equivalent nodal pair at emission (`_create_loads` →
  `beam_load_to_nodal_loads`); subdivision for load fidelity is supported
  through that conversion — the subdivided children's loads are nodalised too,
  never emitted as `eleLoad`.
- **Geometric nonlinearity inside the element ("one element per member").**
  `dispBeamColumnNL` (Green–Lagrange strain, moderate rotations),
  `forceBeamColumnCBDI` (Lagrange interpolation of curvature; Neuenhofer &
  Filippou 1998) and `mixedBeamColumn -geomNonlinear` (Alemdar & White 2005)
  carry P-δ in the **basic system**, so a single element captures the flexural
  buckling load — the OpenSees analogue of NIDA's PEFE, *without* its
  closed-form stability functions.  All three are fiber-based and take the
  `(transfTag, beamIntTag)` form, so they slot into the toolkit's existing
  `forceBeamColumn`/`dispBeamColumn` dispatch; they need several integration
  points (≈5–6).  `ElasticTimoshenkoBeam -geomNonlinear` is the elastic
  (non-fiber) counterpart, taking `(secTag, transfTag, "-geomNonlinear")`.
  All four are **already merged in OpenSees**; wiring them into the toolkit is a
  config-surface change, ✅ landed 2026-12-06 (see `_pending_work.md` P52).
- **Stability-function codes (not OpenSees).**  NIDA's PEFE and MASTAN2
  (Ziemian & McGuire, free MATLAB, based on *Matrix Structural Analysis*) use
  closed-form stability functions — the stiffness coefficients are functions of
  `μ = √(P/EI)` — giving *exact* single-element P-δ; OpenSees' in-basic-system
  elements interpolate the deflection instead and are approximate per element.
  A bespoke stability-function (PEFE) element in OpenSees C++ is **not
  warranted** — the in-basic-system elements already give single-element P-δ.
- **Warping elements** — `elasticBeamColumnWarping` / `dispBeamColumnWarping`
  (and force-based variants) add a **7th DOF per node (warping)** and require
  `ndf=7` + `Corotational`.  They capture **non-uniform (warping) torsion** of
  thin-walled open sections, which HK CoP 2011 requires for
  flexural-torsional / torsional buckling of monosymmetric and channel/angle
  sections.  Not in the toolkit's `ndf=6` path today — a future opt-in.

Full lineage, efficiency/accuracy, parallelisation, and the
modelling-simplicity-vs-accuracy discussion: see
`docs/stability_element_formulations.md`.

## 9. Hong Kong CoP 2011 (§6.1) — analysis methods

The HK Code of Practice for the Structural Use of Steel 2011 (2023 ed.) §6.1
names five analysis methods; P-Δ **and** P-δ must be allowed for "either in
the analysis or in the design stage":

| CoP 2011 method | Meaning | OpenSees / toolkit route |
|---|---|---|
| (2) First-order linear | undeformed geometry (§6.6) | `geom_transf_type="Linear"` + `B1`/`B2` (θ + L3) at design |
| (3) Second-order P-Δ-only | structure deformation, no member bow (§6.7) | `geom_transf_type="PDelta"` |
| (4) Second-order P-Δ-δ | deformation **and** member bow (§6.8) | `Corotational` + subdivision (or `PDelta` + subdivision) + notional loads |
| (5) Advanced analysis | deformation + member + yielding (§6.9) | `PDelta`/`Corotational` + fiber/IMK hinges + material yielding |

Method (4) is the DAM-equivalent — "effective length is not required" — and is
the target route: **`Corotational` **or** `PDelta` with the members subdivided
to capture P-δ, the HK CoP's notional loads (§2.5.8) and its imperfection
requirements (§§6.4.2–6.4.3), and the section-capacity checks of equations
6.12–6.14** — so the §8.9.2 member-buckling check is not required here.  The
AISC DAM parameters (`0.002 α Y_i` notional loads, `τ_b`-reduced stiffness)
are AISC 360's spelling of that route — not the HK CoP's — and are covered by
the "What remains" gap list above.
Member flexural-torsional / torsional buckling (CoP §6.2) is checked separately
on a member basis — which is where the warping elements (and a `Cw`-aware
buckling check) enter.  `Cw` is already a section property in the toolkit, so a
`capacity/aisc360.py`-style HK module can consume it directly.


