---
title: "Nonlinear Dynamic (Time-History) Analysis"
description: "Ground-motion-driven transient analysis through the native Newmark runner (opensees/_runner_dynamic.py), with Rayleigh damping from a preceding modal analysis; the Tcl/Xara export remains available for standalone Tcl execution."
status: "complete"
tags: [analysis-type, nonlinear, dynamic, time-history, ground-motion, tcl, xara]
category: [analysis-types]
related: [modal_analysis.md, tcl_export.md, xara_tcl_runtime_guide.md, analysis.md]
---

# Nonlinear Dynamic (Time-History) Analysis

The :func:`~fea_toolkit.analysis.nonlinear_dynamic.run_nonlinear_dynamic_analysis`
function runs a ground-motion-driven transient analysis **in-process through the
native Newmark runner**
(:meth:`fea_toolkit.opensees.analysis_builder.AnalysisBuilder.run_transient_analysis`,
`opensees/_runner_dynamic.py`) — no Tcl/Xara dependency.  It requires the result
of a preceding :func:`~fea_toolkit.analysis.modal.run_modal_analysis` to supply
periods for Rayleigh damping.

## 1. Usage

```python
from fea_toolkit.analysis import run_modal_analysis, run_nonlinear_dynamic_analysis

modal = run_modal_analysis(mesh_model, n_modes=6)
result = run_nonlinear_dynamic_analysis(
    mesh_model,
    modal_result=modal,
    ground_motion_file="gm_accel.txt",
    dt=0.005,
    num_steps=1000,
    direction="X",
    damping_ratio=0.05,
)
```

## 2. Parameters

| Parameter | Default | Description |
|---|---|---|
| `ground_motion_file` | required | Path to acceleration record - one value per line, no header. Values must be authored in **model acceleration units** (length-unit per s²) and applied with **no g-division**. For metre models, SI m/s² values are used directly (×1.0); for millimetre models (e.g. kN-mm), multiply SI m/s² values by 1000 to obtain mm/s². |
| `dt` | `0.005` | Time step of the record (s) |
| `num_steps` | `1000` | Number of analysis steps |
| `direction` | `"X"` | Excitation direction (`"X"`, `"Y"`, `"Z"`) |
| `damping_ratio` | `0.05` | Rayleigh damping ratio |
| `modal_result` | required | Result of a preceding `run_modal_analysis()` (supplies periods for Rayleigh damping) |

## 3. Result keys

All result keys below live under `result.data` (the `AnalysisResult`
contract; see `docs/analysis.md` for the typed container):

| Key | Type | Description |
|---|---|---|
| `times` | `ndarray` | Time vector (length `converged_steps`) |
| `displacements` | `dict` | Per-node displacement time histories `{node_tag: (n_steps, 3) ndarray}` |
| `velocities` | `dict` | Per-node velocity histories (empty unless `transient_record_kinematics`) |
| `accelerations` | `dict` | Per-node acceleration histories (same opt-in) |
| `base_shear` | `ndarray` | Per-step total base shear via global equilibrium `Σ m·(a_rel + ag)` |
| `peak_displacement` | `float` | Max absolute nodal displacement across nodes (not inter-storey drift) |
| `peak_base_shear` | `float` | Peak absolute base shear |
| `converged_steps` | `int` | Steps converged by the solver |
| `gm_file` | `str` | Original ground motion path |
| `direction` | `str` | Excitation direction |

On a non-zero runner exit status the result is returned with `converged_steps=0`,
`times=np.array([])` (an empty `ndarray`, preserving the container type declared
above), and an **`error`** entry under `result.metadata` (not `result.data`).
In this failure path `peak_displacement` is set to `0.0` as a **runner-failure
sentinel** — it is **not** a measured value.  Consumers must check
`result.metadata["error"]` before interpreting `peak_displacement`.  On a
successful run `peak_displacement` represents the **maximum absolute nodal
displacement**, not inter-storey drift.

## 4. How it works

1. The OpenSees domain is rebuilt with fiber sections (`rebuild_with_fiber_sections()`)
   so member yielding is preserved, exactly as `run_pushover_analysis` does.
2. Rayleigh damping periods come from the preceding modal analysis (first and last
   mode; single-mode and fallback cases are handled).
3. The native Newmark runner integrates in-process: a `loadConst('-time', 0.0)`
   gravity hand-off, `ops.rayleigh` damping, a `Path` time-series +
   `UniformExcitation` base excitation, and a Newmark β=¼ γ=½ integrator
   (`ops.analyze` per step).
4. Per-step node displacements (and, opt-in, velocities/accelerations) are recorded
   in memory; base shear is recovered from global equilibrium over the free-DOF nodes.

## 5. Notes

- Runs **in-process** (no Tcl/Xara/OpenSeesRT dependency).  The Tcl/Xara export path
  (`export_mesh_model_to_tcl` + `dynamic_time_history_tcl`) remains available for
  standalone Tcl execution — see [Xara/OpenSeesRT Tcl Runtime Guide](xara_tcl_runtime_guide.md) —
  but it is not part of the analysis path and does not apply seismic mass.
- On a first-step non-convergence the result carries `converged_steps = 0` and a
  non-`None` `metadata["error"]`; `peak_displacement` is then the runner-failure
  sentinel `0.0` — consumers must check `metadata["error"]` before interpreting it.
- `config` overrides are applied on top of class defaults, with `create_fiber_sections=True` forced for nonlinear material response.
