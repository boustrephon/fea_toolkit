---
title: "Analysis framework — load protocols and the split pushover"
description: "Design record for the unified P(t)=λ(t)·P_ref load-protocol analysis framework: the capacity/performance-point split, the static & transient runners, the LoadProtocol dataclass, and the damper/control boundary."
status: "draft"
tags: [analysis, pushover, cyclic, load-protocol, csm, design-record]
category: [planning]
related: [analysis.md, pushover_analysis.md, workflow_authoring.md, melo_slab_joint_benchmark.md]
---
# Analysis framework — load protocols and the split pushover

> **Status: 🚧 Draft / in progress.**  Phase 0 (the schema freeze) landed
> 2026-12-14 — the `LoadProtocol` dataclass hierarchy, the `analysis_kind` axis,
> and the split result types are in place and codec-round-trip tested.  Phases
> 1–5 (runner split, verbs, GUI/presenter, damper mapping, tests/docs) are
> sequenced below.

## 1. The one abstraction

OpenSees's own load model (Michael Scott, *Load Patterns and Time Series*,
2021) expresses every applied action as

$$P(t) = \sum_i \lambda_i(t)\,\mathbf{P}_{ref,i}$$

— a **time-varying scalar** times a **reference load vector**.  The toolkit
mirrors that with a `LoadProtocol`: a subclass chooses how `P_ref` is built
(nodal/member forces, a prescribed displacement, or mass-proportional
acceleration), its `curve` is `λ(t)`, and `analysis_kind` is the
governing-equation axis.  The three "kinds" are just three ways to build the
reference vector.

Two axes are **orthogonal**:

| protocol kind (how `P_ref` is built) | `analysis_kind="static"` | `analysis_kind="transient"` |
|---|---|---|
| **force** (nodal/member loads) | monotonic pushover, quasi-static cyclic force | **dynamic wind / machinery / impact** |
| **displacement** (`sp` history) | static cyclic (the RC joint) | imposed-displacement history with inertia |
| **acceleration** (mass-proportional `-m·ι`) | — (meaningless) | ground motion |

Governing equations: static `R(U) = λ·P_ref`; transient
`M·Ü + C·U̇ + R(U) = -M·ι·ü_g(t)`.

## 2. `LoadProtocol` dataclass (Phase 0 — landed)

`model/load_protocol.py` holds the frozen schema:

* `CurveSegment(value, n_steps)` — one leg of a piecewise-linear `λ(t)`: ramp
  from the previous leg's terminal value to `value` over `n_steps` increments.
* `LoadProtocol(name, curve, analysis_kind)` — the base; `kind` is a property.
* `ForceProtocol(pattern_name, load_case_name, force_history, dt)` — `P_ref` from
  authored loads; `force_history` / `dt` carry a dense transient force series
  (wind / machinery) populated by `load_force_history` (IO, not engine).
* `DisplacementProtocol(control_node_id, dof)` — `P_ref` via an `sp` at a node.
* `AccelerationProtocol(direction, gm_file)` — `P_ref = -m·ι` (UniformExcitation).

`SAPModelData.load_protocols` and `MeshModel.load_protocols` carry them through
the pipeline; the Preprocessor forwards them unchanged (two-stage pipeline
preserved).  Serialisation is via the existing `io.model_codec`
(`model_to_dict` / `dict_to_model`), which registers the subclasses through its
`_walk_subclasses(LoadProtocol)` hook so the `__type__` discriminator round-trips
the concrete subclass — asserted in `tests/test_model_codec.py`.

## 3. Result schema split

| result | produced by | contents |
|---|---|---|
| `CapacityCurveResult` | the static runner | backbone (`control_disp` vs `base_shear`) + optional hysteresis / per-step forces / node histories |
| `PerformancePointResult` | CSM post-processing | `S_dp` / `S_ap` / `V_base` / `D_roof` / `T_eq` / `mu` / `converged` / `capacity_adrs` |

`CapacityCurveResult` carries **no** spectrum, ADRS or performance point — it is
pure capacity.  `PerformancePointResult` carries a `method` discriminator
(`"csm"` now; `"n2"` / `"madrs"` / `"coefficient"` declared-but-pending).  Both
are in `analysis/base.py` next to `AnalysisResult` (kept for the other verbs).

## 4. Runners and solver decisions

* **Static runner** = domain + gravity + `LoadProtocol` + `LoadControl` /
  `DisplacementControl`; **dynamic runner** = same + mass/damping +
  `Newmark`/`HHT` + `UniformExcitation`/`Plain`+`Path`.
* **Control type is `LoadProtocol.kind`** — `force`→`LoadControl`,
  `displacement`→`DisplacementControl`/`sp`, `acceleration`→`UniformExcitation`.
  Default **displacement-control for the cyclic verb** (hysteresis requires
  post-peak tracing); **force-control available for the monotonic `Fmax` push**.
* **Reversal mechanism** — `SP` + `Path` prescribed-displacement history is the
  **default** (avoids the documented `DisplacementControl` re-creation unload,
  `_runner_pushover.py`); re-created `DisplacementControl` per leg is retained
  behind a flag.  **Regression gate**: assert the imposed-displacement vs
  base-shear history traces the requested peaks with no unloading before the
  cyclic verb ships.

## 5. Verbs

| verb | runner | protocol | output |
|---|---|---|---|
| `pushover` | static | monotonic force/displacement | `CapacityCurveResult` |
| `cyclic_push` (new) | static | cyclic displacement (or force) | `CapacityCurveResult` + hysteresis |
| `nonlinear_dynamic` | dynamic | acceleration | (unchanged) transient result |
| `performance_point` (new) | post-process | — | `PerformancePointResult` |

The `pushover` verb becomes capacity-only and drops the hard modal requirement
except when the lateral load type is `mode1`; it gains the previously-missing
`point`/`pattern` lateral-load types and the `control_node_id` /
`record_element_forces` params already supported by
`AnalysisBuilder.run_pushover_analysis`.

## 6. Damper / control boundary

* **Passive dampers** (viscous, viscoelastic, friction, TMD/TID/inerters) are
  **model content**, not a verb: the builder's existing `link_properties` /
  `link_assignments` / `point_springs` / `joint_springs` path maps to
  `twoNodeLink`/`zeroLength` + `Viscous`/`BoucWen` materials and
  `Inerter`/`InertiaTruss` elements.
* **Semi-active, open-loop** is a state-dependent *material* whose control
  parameter is driven by a `Path` series — a small material-mapping extension.
* **Active / closed-loop control** is **deferred** (see §7).

## 7. Deferred: active control (co-simulation, not a `LoadProtocol`)

Active control is **out of scope** for the load-protocol framework because the
applied force depends on the *current state* (feedback), not a predefined
`λ(t)`.  Two routes are recorded for when it is pursued — both belong to a
distinct "controller / co-simulation" subsystem, not a verb or a `LoadProtocol`:

1. **`GenericClient` element** — OpenSees's interface element for real-time
   hybrid simulation / co-simulation, connecting the integrator to an external
   controller (e.g. MATLAB/Simulink via OpenFresco).
2. **Python control loop** — drive OpenSees step-by-step and inject the control
   force each step:

   ```python
   for step in range(n_steps):
       ops.analyze(1, dt)
       state = (ops.nodeDisp(node, dof), ops.nodeVel(node, dof))  # read state
       force = controller(state)                                  # control law
       ops.load(actuator_node, force, 0.0, 0.0, 0.0, 0.0, 0.0)   # apply feedback
   ```

   (The "read state → control law → force apply" loop needs careful handling of
   load-pattern tags and `setTime` so the feedback force is not scaled by the
   gravity `Linear` series.)  Semi-active closed-loop sits on the same boundary.

## 8. Phasing

1. **P0 — schema freeze** ✅ landed: `LoadProtocol` + `analysis_kind` +
   `CapacityCurveResult`/`PerformancePointResult` + `MeshModel`/codec plumbing.
2. **P1 — split the driver** ✅ landed: `analysis/pushover.py` now exposes
   `run_pushover_capacity` (capacity only), `run_performance_point_analysis`
   (CSM/ADRS post-processing) and keeps `run_pushover_analysis` as the thin
   backward-compatible wrapper; `run_pushover_4dir` / `pushover_rc_openseespy`
   gained a `with_csm` flag.
3. **P2 — verbs + registry** ✅ landed (P2a + P2b): `pushover` is capacity-only
   (`run_pushover_capacity`, modal only for `mode1`, new `point`/`pattern`/
   `control_node` params), a new `performance_point` verb (CSM/ADRS), the
   `chart` rewire, and a `cyclic_push` verb over the new `run_cyclic_analysis`
   runner (`SP` + `Path` prescribed-displacement — the Joint3D hysteresis path,
   smoke-tested to trace the ladder with no unload).
4. **P3 — GUI/presenter + right-click charts** ✅:
   `show_pushover_result` (capacity, with cyclic delegation to
   `show_cyclic_result`'s hysteresis figure) + `show_performance_point_result`
   (pp table + ADRS figures), wired into the recipe dispatch.  Right-click
   member/node history charts (`frame_hysteresis_figure` /
   `node_history_figure`) are wired into the viewport context menu, read from
   the per-step `pushover/<direction>/<load_type>/…` arrays.
5. **P4 — wind force-history IO + damper mapping** ✅: `load_force_history`
   (plain-text time/force → transient `ForceProtocol` with `force_history` +
   `dt`); the passive-damper material mapping is already satisfied by the P49
   link path (`Viscous`/`Parallel`/Wen/`Hysteretic`/`BoucWen`/bearing
   elements), with TMD/TID inerters (`Inerter`/`InertiaTruss`) the noted
   remaining stretch.
6. **P5 — tests + docs** ✅: `expand_curve` (curve → `(times, values)` Path
   series) extracted to `model/load_protocol.py` and reused by the cyclic
   runner, giving a **deterministic OpenSees-free regression gate**
   (`test_expand_curve_traces_the_ladder_peaks_with_no_unload` — each leg's
   boundary lands exactly on its requested peak) beside the solve-side gate
   (`test_melo_slab_joint.py::test_six_face_joint3d_cyclic_hysteresis` — the
   imposed displacement traces the ladder and base shear reverses).  `cyclic_push`
   and `performance_point` verb tests (`tests/test_recipe.py`) pin the
   parameter surface and the capacity↔CSM merge.  The §7 note stands: active /
   closed-loop control is a deferred co-simulation subsystem, not a verb.

## 9. Decisions settled

* **D1** protocol authoring → hybrid C (dataclass + verb override); schema →
  new result wrappers.
* **D2** reversal → `SP`/`Path` default, `DisplacementControl` opt-in,
  regression-gated.
* **D3** control type → `LoadProtocol.kind`; displacement default for cyclic,
  force available for monotonic `Fmax`.
* **D4** `analysis_kind` is an explicit orthogonal axis (static vs transient).
* **D5** passive dampers = model content; active/closed-loop = deferred
  (GenericClient / Python loop, §7).

