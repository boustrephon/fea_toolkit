---
title: "RC beam-column joint modeling — production path (Levels 1–3)"
description: "Design note for the production RC joint path (P13): the tiered joint strategy (rigid default, single shear-panel spring, native 13-spring beamColumnJoint), the BeamColumnJointSpec data model, the Lowes–Altoontash calibration and its unit handling, and the implementation order that remains after the benchmark track and 3D smoke test."
status: "draft"
tags: [planning, rc, joint, beam-column-joint, opensees, calibration, bar-slip, shear-panel, workflow, selection]
category: [planning]
related: [milestones.md, benchmark_roadmap.md, lowes_altoontash_benchmark.md, vecchio_emara_benchmark.md, modeling_guidance.md, workflow_authoring.md, _pending_work.md]
---

# RC beam-column joint modeling — production path (Levels 1–3)

🚧 Draft — this note pins down the *production* RC joint path that P13's
benchmark track left open.  The benchmark (four-model cruciform, manifest,
report), the native-element pinching reconciliation, the 3D
`BeamColumnJoint3d` build-and-run smoke test, the unit-aware calibration
module, and the Level 3 plumbing (Preprocessor joint detection → four-face split
→ `AnalysisBuilder._create_rc_joints` native emission, cross-checked end-to-end
by `tests/test_rc_joint_pr1.py`) are **done** (see `lowes_altoontash_benchmark.md`);
the `set_joint_model` verb (plus the `set_material_model` /
`set_element_formulation` / `set_hinge_model` member verbs, over the
`ModellingOverride` store), the Level 2 `shear_panel` tier, and panel-zone
parser recognition (``JOINT PANEL ZONE ASSIGNMENTS`` / ``PANEL ZONE
ASSIGNMENTS`` → ``joint_panel_zones``) are landed too; the bidirectional
`Joint3D` (Altoontash–Deierlein) build-and-run validation is also landed via a
local OpenSeesPy rebuild (one-line `OPS_Joint3D` arg-count fix), and the KLS
strength benchmark (`benchmarks/kim_lafave_song_joint.py` →
`papers/kim_lafave_song_joint.qmd`) landed 2026-12-10 — its first row closes
against the published formula; the Melo/Pohoryles C-noSLT benchmark
(`melo_joint_benchmark.md`) is the experimental anchor.  The digitised
Kim–LaFave–Song 341-joint scatter cross-check is deferred — Appendix A omits the
model inputs (see `benchmark_roadmap.md` §A1 and `kim_lafave_song_benchmark.md`).

## Where this sits

The README §5 "Joint Modeling" taxonomy has three levels.  This note assigns
each a production role:

| Level | Model | Springs | Role |
|---|---|---|---|
| 1 | rigid joint end zones (`rigid_end_zones`, `rigid_link_mpc`) ✅ | 0 | **default** — design of capacity-designed frames |
| — | bidirectional `Joint3D` (Altoontash–Deierlein) ✅ | 3 | **default nonlinear** — the priority production joint (KLS-calibrated) |
| 2 | shear-panel spring (single nonlinear rotational spring) ✅ | 1 | simplified single-spring alternative |
| 3 | native `beamColumnJoint` (Lowes–Altoontash) | 13 | **opt-in validator + assessment** of existing non-ductile joints |

`joint_extents` already composes Level 1 with an explicit joint panel (it
subtracts the panel dimension from the derived rigid offset), so Levels 2/3 do
not double-count the Level-1 end zones once they land.

## Why the tiering

Commercial practice does **not** model the joint with 13 springs:

- **SAP2000** — rigid joint (rigid end offsets); RC nonlinearity carried by
  member-end plastic hinges (FEMA 356 / ASCE 41) at/near the joint faces.
- **Perform-3D** — rigid panel zone **plus a single joint-shear spring** when
  joint shear distortion matters (typically older, lightly-confined joints);
  bar-slip is folded into the member hinge or ignored.

And that is defensible because **modern capacity-designed joints are designed to
remain elastic** (ACI 318 strong-column/weak-beam + joint shear strength), so a
rigid joint is adequate for design.  The 13-spring model is a *research /
evaluation* tool for the case where the joint **does** govern — existing
non-ductile joints with little transverse reinforcement, where joint shear and
bar-slip dominate (exactly the Park–Ruitong Unit 1 specimen).

Consequence: ship **Level 1 as the design default**, the **bidirectional
`Joint3D` as the default nonlinear tier** (three KLS-calibrated rotational
springs — cheap, robust, and closed against both the KLS formula and the
Melo C-noSLT experimental anchor), the **single `shear_panel` spring** as a
simpler alternative, and **Level 3 (`beamColumnJoint`) as the opt-in validator
/ assessment tier** for existing non-ductile joints where bar-slip and joint
shear govern (exactly the Park–Ruitong Unit 1 specimen).  This keeps routine
frames cheap and robust while leaving the full model available for research —
the "opt-in features enable continued research" position.

### Joint3D springs — EPP now, Pinching4 pathway documented

The `joint3d` tier ships **elastic-perfectly-plastic** (`Steel01`, zero
hardening) springs, each seeded at the KLS peak moment `M_peak = τ_max · V_joint`
with a near-rigid initial stiffness (yield rotation `_JOINT3D_YIELD_ROTATION =
1e-5` rad — the benchmark's peak-only convention; only the peak is validated, so
the elastic branch is effectively rigid until yield).

**Pinching4 pathway (not yet implemented):** the KLS model supplies the *peak*
but not the post-peak, reload or pinching behaviour, so a full hysteresis
backbone is a later increment.  To upgrade, replace the three `Steel01` springs
in `AnalysisBuilder._emit_joint3d` with moment-rotation `Pinching4` materials
whose backbone is built from the MCFT shear-panel envelope — mirror the existing
`_emit_shear_panel_joint` / `shear_panel_pinching4_args`
(`capacity/lowes_altoontash.py`) plumbing, expressed in moment-rotation terms
(peak `M_peak`, a documented post-peak slope, and the pinching/reload
parameters) rather than stress-distortion.  The `joint_shear_panel` config
envelope (already consumed by the `shear_panel` / `lowes_altoontash` tiers) is
the natural source of those parameters once a post-peak law is calibrated.

### Joint-node load retention — a stiff link, not an MPC

A joint load (a `JOINT LOADS - FORCE`, or the `MASS SOURCE → JOINT LOADS`
seismic-mass lump) applied at the *interior joint node* J must survive the
face split.  The split re-points the members onto the face nodes, leaving J
itself with no element — so without a fix the load sits on an orphaned node and
the support reactions never balance (P66).

The fix keeps J as a **load-application node** and ties it back to the joint:

1. The Preprocessor's orphan-node pass already **retains** a joint node that
   carries a load (it is added to the `referenced` set), so J survives the
   split.  J keeps its own out-of-plane restraint; the face nodes inherit it.
2. The builder ties J to the **bottom column face** with a **stiff elastic
   `elasticBeamColumn`** (the same ≈1000×-member-stiffness section the
   `offset_rigid_links` "beam" fallback uses, oriented with `get_SAP_vecxz`).

**Why a stiff link, not a `rigidLink("beam")` MPC.**  Two concrete OpenSees
blockers ruled out the MPC, discovered empirically while implementing P66:

1. **Degenerate orientation.**  A `rigidLink("beam")` between J and the bottom
   column face is a *vertical* (Z-axis) link, and its default geometric
   transformation is colinear with the default `vecxz` — the local axes are
   undefined, the link does not transfer the load (the reaction appears at J
   itself, not at the support).
2. **MPC chain.**  The bottom face is *already* a slave of the `Joint3D`
   element's internal centre node (the element ties its six faces to a centre
   node it creates).  A second MPC also referencing the face would make it both
   a slave (of the centre) and a master (of J), which the `Transformation`
   handler does not resolve — the load again fails to transfer.

A stiff *element* avoids both: it has a proper (non-degenerate) orientation via
`get_SAP_vecxz`, and it is an ordinary element with no constraint ordering, so
the face being an MPC slave elsewhere is irrelevant.  The link transfers all six
DOFs with the correct offset (a lateral load at J produces the right moment
about the face), and J's own out-of-plane restraint closes the torsional DOF
that the link's `GJ` does not carry.

**Limitation.**  The tie is to the bottom column face, so J follows that face's
rigid motion rather than the joint block's average; for a planar interior joint
this is the natural choice (the column passes through the joint).  The
alternative — re-pointing the load onto a face — was rejected for fidelity: it
would move the load's application point off the joint centre.

## Data model — `BeamColumnJointSpec`

Follow the existing **declarative pattern**: the Preprocessor computes the spec
and stores it on the `MeshModel` (a `rc_joints: dict[str, BeamColumnJointSpec]`
field, alongside the steel `panel_zones: dict[str, PanelZoneSpec]`); the
`AnalysisBuilder` only selects and emits.  Never compute calibration in the
builder, and never mutate topology there (`.clinerules` §3.2).

Proposed shape (fields finalised at implementation):

- `node_id` — the joint node (the column passes through it).
- member-end nodes, in the native element's anticlockwise order (bottom column,
  right beam, top column, left beam) — resolved from the frame connectivity.
- geometry — `width` (column in-plane depth), `height` (beam in-plane depth),
  `depth` (column out-of-plane width).
- `fc` — concrete strength (SI, Pa).
- bar groups — one `column` group (the bars passing through the joint) plus,
  **per beam**, a `beam_bottom` / `beam_top` pair (each beam's own bars anchor
  into its face) — each group carrying `dbar`, `nbars`, `fy`, `fu`, and the
  joint development length; this mirrors the benchmark's `BarSlipSpec`, but the
  native element's per-face bar-slip springs mean a left and a right beam with
  different reinforcement each calibrate their own face.
- calibration assumptions (with documented defaults) — `bond`
  (`"strong"`/`"weak"`, the `BarSlip` flag) and `transverse_reinforcement`
  (ratio + yield strength for the MCFT shear panel).

The rebar groups are *inferred, never separately specified*: a
`ConcreteRectangularSection` already carries the per-bar data the joint needs —
`top_bars`/`bot_bars` + `top_bar_dia`/`bot_bar_dia` (parsed from `REBAR SIZES`
+ `FRAME SECTION PROPERTIES 02/03`) — so the beam-top / beam-bottom groups come
straight from the beam section, and the column group is one extreme face of the
column's bars.  The spec records the *resolved* groups (`dbar`, `nbars`, `fy`,
`fu`, `es`, `esh`, development length), not the raw section area.

✅ Landed — `BarSlipGroup` + `BeamJointBars` + `BeamColumnJointSpec` in
`model/mesh_model.py` (model units, consistent with `PanelZoneSpec`), the
`MeshModel.rc_joints` field, and `Preprocessor._prepare_rc_joints` (gated on
`joint_model="lowes_altoontash"`), cross-checked by `tests/test_rc_joints.py`.

## Surface — a `set_joint_model` verb + `Selection`

`joint_model` is the **mechanism** (the builder config key), not the surface.
The user-facing surface is a workflow **verb** — a `set_joint_model` step whose
`Selection` scopes *which* joints get the model (`steps.py` `(verb, Selection,
params)`; `.clinerules` §3.12 anti-pattern 17: a GUI action, CLI verb or report
script *presets the step* and runs the recipe, never a second path):

- `Selection` — the joints to model (by node, storey, or a frame-connectivity
  predicate).
- `params` — the tier: `"rigid"` (Level 1), `"shear_panel"` (Level 2),
  `"lowes_altoontash"` (Level 3), plus any calibration overrides — in
  particular a per-group **`bars` override** (``{"column": {"nbars": …, "dbar":
  …}, "beam_top": {…}, "beam_bottom": {…}}``) naming the bars that actually
  pass through / anchor in the joint.

The bar groups are a **default inference, not a fact of the model** — SAP2000
carries no joint-reinforcement table, and a section's `top_bars`/`bot_bars` are
its full mid-span complement, not necessarily the bars anchored in the joint
(bar cut-offs, hooks and added support bars change the count).  The inference
(all section bars assumed to pass through) is the zero-config default; the
`bars` override is how a user states the actual detailing.  `BeamColumnJointSpec`
stores only the *resolved* groups, so the builder cannot tell which came from
inference and which from override.

Member rebar itself may also be absent from the file — an `.s2k`/`.e2k` with no
`CONCRETE COLUMN/BEAM` reinforcement leaves `top_bars`/`bot_bars` at zero, and
there is no sensible geometric default (only the strength defaults
`DEFAULT_FY_REBAR_PA`/`DEFAULT_E_S_PA`).  That rebar is supplied by a
**rebar-assignment step** (`Selection` + per-face `{"top": {"nbars": …,
"dbar": …}, "bottom": {…}}`), which presets the section fields and is consumed
by the fibre sections, the capacity checks and this joint inference alike.  A
joint whose members still carry no rebar is **skipped with a warning**, never
silently zeroed.

The verb presets the `joint_model` config; the Preprocessor resolves the
selection against the frame connectivity and emits the per-joint
`BeamColumnJointSpec`s on `mesh.rc_joints`; the builder only emits.  This is the
same Selection-scoped shape the member choices now take
(`set_material_model`, `set_element_formulation`, `set_hinge_model` — landed,
each recording a `ModellingOverride` the Preprocessor resolves like a
`frame_groups` selection).  The finer-grained per-member material keys
(`concrete_material`, `fiber_element_type`, `bond_slip`, …) remain global
builder-config keys awaiting the same treatment.

## Calibration

Three components, reproduced from the benchmark's `lowes_altoontash.py`:

1. **Bar-slip** (`BarSlip` × 8) — from each group's `dbar`, `nbars`, `fy`,
   `fu`, `fc`, joint development length, and `bond`.
2. **Interface shear** (near-rigid `Elastic` × 4) — a pinned large stiffness;
   no calibration.
3. **Shear panel** (`Pinching4` × 1) — the **MCFT** envelope: four shear-stress
   points × four distortions.  The reference (`PR1.tcl`) hard-codes these — the
   example's `procUniaxialPinching.tcl` is only the `Pinching4` *material
   activation* (it takes pre-computed points); the MCFT analysis itself is done
   offline (PEER 2003/10 §4.3).  So the production path first ships with a
   **user-supplied envelope** (config `joint_shear_panel`, PR1-seeded for the
   smoke test), and a general **MCFT library** is a later increment — it would
   serve member shear too, alongside the existing `capacity/shear_capacity.py`
   simplified MCFT.

**Units** (`.clinerules` §4.6): the calibration module authors strengths/moduli
in **SI (Pa)** and the framework scales them to model units **exactly once**
via `scale_material_dict` / the Preprocessor's `nd_materials` flow — never
hand-converted, never scaled twice.  (The benchmark hard-codes N/mm under the
§4.6 direct-construction exception; the production module must not.)

**Level 2 emits the benchmark's `build_rotational_joint` structure**, not the
native element: two coincident core nodes (column core `OC`, beam core `OB`),
the four panel-face nodes rigidly linked to their core (columns to `OC`, beams
to `OB`), and one `zeroLength` coupling the cores — a near-rigid in-plane
translation tie (`ux`, `uz`) and the MCFT `Pinching4` shear-panel spring on the
in-plane rotation (`ry`).  The 12 bar-slip / interface-shear springs are
dropped.  This *is* the benchmark's `build_rotational_joint` composition, so
the production Level 2 is validated against it directly
(`test_shear_panel_emission_matches_benchmark_rotational`) rather than as a
"near-rigid bar-slip" recalibration of the native element.

## Correctness anchor

Before any builder wiring: a **PR1-reproduction test** — feed the calibration
module PR1's section inputs and assert it reproduces the committed PR1 materials
(`BarSlip` args, `Pinching4` shear-panel tuple) exactly.  This catches a 1000×
scaling bug and any MCFT transcription drift at the cheapest possible layer,
with no OpenSees model involved.

✅ Landed — :mod:`fea_toolkit.capacity.lowes_altoontash` +
`tests/test_capacity_lowes_altoontash.py` (6 tests), cross-checking the
SI-authored calibration against the committed `benchmarks.lowes_altoontash`
N/mm/MPa reference, plus a kN-m stress-scaling guard.

✅ Landed (end-to-end) — `tests/test_rc_joint_pr1.py` seeds the full
Preprocessor → Builder path with the PR1 specimen (mm/MPa/N) and asserts three
things: the inferred `BeamColumnJointSpec` reproduces the benchmark's PR1 bar
groups and joint geometry exactly; the emitted `beamColumnJoint`'s 13 materials
(8 `BarSlip` + 4 `Elastic` + 1 `Pinching4`) reproduce `build_native_joint`
exactly; and the cruciform builds and runs a monotonic pushover whose peak
approaches the benchmark's.  One divergence is recorded there, not fixed (the
column ``esh`` used to be a second — now exact via ``Material.hardening_ratio``):

* **Member response** — the peak is member-dominated.  The production now
  reproduces the benchmark's *member* model — modified Kent--Park ``Concrete01``
  (``concrete_confinement="kent_park"``, added to
  :func:`~fea_toolkit.opensees._fiber_role_materials.resolve_fiber_role_material`
  alongside Mander, driven by the section's new ``tie_length`` field +
  ``kent_park_confinement``) on a ``forceBeamColumn`` — so the peak lands at
  ~80 kN against the benchmark's ~74 kN.  The two largest knobs of the original
  residual are now landed — **per-member integration points** (P61,
  ``frame_element_properties``) and **per-material Steel02 hardening** (P62,
  ``Material.hardening_ratio``) — leaving only gravity (~3 %) and the exact
  rebar *positions* (the beam's two "mid-top" bars, ~1 %).  The joint is
  identical.
  Note the direction of the gap: the production's ~80 kN is *closer* to the
  published experimental peak (80.3 kN) than the benchmark's 74 kN — the
  benchmark's hand-tuned member model under-predicts the experiment by ~8%.

## Implementation order

1. ✅ **Calibration module + PR1-reproduction test** — the hard,
   self-validating part (`fea_toolkit.capacity.lowes_altoontash` +
   `tests/test_capacity_lowes_altoontash.py`).
2. ✅ **Level 3 plumbing** — `BeamColumnJointSpec` + `mesh.rc_joints`,
   `Preprocessor._prepare_rc_joints` (joint detection + bar-group inference),
   the four-face joint split (panel-face nodes + member re-pointing, with the
   joint node's restraint inherited onto each face node so planar models stay
   non-singular) and `AnalysisBuilder._create_rc_joints` (native-element
   emission from the four face nodes + a user-supplied `joint_shear_panel`
   envelope) are **done**, cross-checked end-to-end by
   `tests/test_rc_joint_pr1.py`.  The `set_joint_model` verb (Selection-scoped
   surface over the joint tier + `bond` / `bars` overrides) is **landed**
   (2026-12-09, `tests/test_set_model_verbs.py`).
3. ✅ **Level 2 tier** — the shear-panel-only joint (the `shear_panel` tier,
   `joint_model="shear_panel"` / `set_joint_model(tier="shear_panel")`): two
   cores + one `zeroLength` coupling them (near-rigid translation tie + the MCFT
   shear-panel spring), emitting the benchmark's `build_rotational_joint`
   structure exactly (landed 2026-12-09, `tests/test_rc_joint_pr1.py`).
4. ✅ **Parser** — ``JOINT PANEL ZONE ASSIGNMENTS`` (S2K) and ``PANEL ZONE
   ASSIGNMENTS`` (E2K) parse into ``SAPModelData.joint_panel_zones``
   (``JointPanelZone``: ``pz_from`` / ``doubler_plate`` / ``major_stiffness`` /
   ``minor_stiffness`` / ``link_name``), and a joint carrying a panel-zone
   assignment defaults to the ``shear_panel`` tier (landed 2026-12-09,
   `tests/test_parser.py` + `tests/test_e2k_parser.py` + `tests/test_rc_joints.py`).
   The explicit ``User`` stiffness and ``Link`` property are recorded but not yet
   consumed (the MCFT envelope is still supplied by `joint_shear_panel`).

## Open questions

- ~~Exact rebar-group inference rules~~ — **resolved**: each beam contributes
  its *own* bottom/top groups from its section's `top_bars`/`bot_bars` +
  `top_bar_dia`/`bot_bar_dia` (the native element has per-face springs, so a
  left and a right beam with different reinforcement each calibrate their own
  face); the column group is one extreme face — the larger of
  `top_bars`/`bot_bars`, with *both* the bar count and diameter taken from
  that same face; the
  development length is the *other* member's depth (beam bars → column depth,
  column bars → beam depth); `fy`/`es` use the three-level rebar lookup
  (override → material → defaults), `fu` falls back to 1.5×`fy`, `esh` to
  0.002×`Es`.  The "more area passes through" detailing rule is a **user
  override** (the `bars` param), never an automatic inference.  Still open: the
  circular-section face split (the four-face split assumes rectangular faces;
  the `BarSlip` `wid`/`dep` mapping — column `(depth, width)`, beam
  `(depth, height)` — is resolved in `_create_rc_joints`).
- MCFT shear-panel envelope: the production path ships with a **user-supplied**
  `joint_shear_panel` envelope (PR1-seeded); a general MCFT envelope generator
  (from transverse reinforcement + joint dimensions) is the later increment that
  would also serve member shear alongside `capacity/shear_capacity.py` (the
  simplified MCFT).  A default transverse-reinforcement ratio/yield when the
  section carries no stirrup data is still undecided.
- Interaction with the existing `bond_slip` member-end option (member bond-slip
  vs the joint's bar-slip springs) — must not double-count.
- ~~Whether Level 2's simplified calibration should be validated against the
  benchmark's `rotational` model before release~~ — **resolved**: the Level 2
  `shear_panel` tier emits the benchmark's `build_rotational_joint` structure
  directly and is cross-checked against it
  (`test_shear_panel_emission_matches_benchmark_rotational`).

