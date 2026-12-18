---
title: "Analysis Failure Diagnostics"
description: "Read-only failure diagnostics for the static solver: why a solve failed or is ill-conditioned, and what to change — null DOFs, floating components, mechanisms, stiffness contrast, thin shells, link representation and solver configuration, exposed as a library function, an automatic solve-failure hook and a workflow verb."
status: "complete"
tags: [diagnostics, analysis, solver, connectivity, stiffness, shell, workflow, verb]
category: [model-features]
related: [model_review.md, workflow.md, analysis.md, shell_support.md, element_properties_config.md]
---
# Analysis Failure Diagnostics

✅ Complete

`fea_toolkit.opensees.diagnostics` answers the two questions a failed static
solve raises — *why did it fail?* and *what should I change?* — as a
**read-only** assessment.  It never re-solves and never mutates the model; it
inspects the prepared topology and (optionally) the built OpenSees domain, and
returns a severity-ordered list of findings, each with a code, a headline, the
offending node/section ids and a concrete recommendation.

The feature grew out of a steel-frame model whose SAP2000 `Rigid LINK` elements
and thin shell slab made the OpenSees static analysis diverge.  The root cause
was **not** singularity (the model solved fine with a direct `Linear` solve) but
**ill-conditioning** — a condition number κ ≈ 3×10⁹ from a thin slab's bending
stiffness (λ_min ≈ 5.28) against very stiff links (λ_max ≈ 1.65×10¹⁰).  The
diagnostics codify that diagnosis, and the checks below, so the next model
reports the same insight instead of just "failed to converge".

## Two entry points

| Surface | Where | Trigger |
|---|---|---|
| **Automatic hook** | `AnalysisBuilder.run_static_analysis()` | appended to the `RuntimeError` when the solve fails (wrapped defensively, so a diagnostic failure can never mask the original error) |
| **`diagnose` verb** | `fea_toolkit.workflow` | on demand, before solving — the proactive spelling of the same assessment |

Both delegate to the single `diagnose_static_failure()` function (§3.12 — one
operation, one spelling).

## The checks

`diagnose_static_failure(builder, *, mode, last_error)` runs these independent
checks; `mode="failed"` runs all of them, `mode="ill_conditioned"` runs only
the stiffness and solver checks (the model solved).

| Code | Check | Signal |
|---|---|---|
| **A1** | Null (stiffness-free) DOF | a node DOF no element/restraint/link/spring supplies — the direct cause of a singular matrix |
| **A2** | Floating components | a structural component not connected to a support (rigid-body) |
| **A3** | Rigid-body mechanism | lowest eigenvalue λ_min ≤ 0 |
| **A4** | Rigid-link MPC conflicts | a rigid-link endpoint already tied by a BODY/diaphragm/offset MPC |
| **B1** | Stiffness contrast | κ = λ_max/λ_min ≳ 1e8 (the thin-slab + stiff-link case) |
| **B2** | Thin/incorrect shell section | `BendThick` ≠ `Thickness`, or an extreme bending modifier (`M11Mod`/`M22Mod`/`M12Mod`) |
| **B3** | Stiff-beam link representation | `link_method="element"` instead of the MPC default |
| **C1** | Iterative Newton on a linear model | `solver_algorithm="Newton"` where `auto` would pick `Linear` |
| **C2** | `Linear` on a nonlinear model | a direct solve that would linearise the response |
| **C3** | `BandGen` on a large model | the banded solver above ~600 nodes |

A1/A2 reuse `model.checks` (`null_dof_nodes`, `check_mesh_connectivity`); A4
reuses the builder's `_link_mpc_conflict_nodes`; A3/B1 use a defensive,
capped eigenvalue probe; B2/C1/C2/C3 read config + mesh directly.

### The eigenvalue probe degrades gracefully

`_probe_eigenvalues` runs only when the domain is built and only for small
models (≤ 1200 free DOF) — a full `fullGenLapack` eigen is O(n³), so above that
it returns `(None, None)` and the static A1/A2 checks still carry mechanism
detection.  It poses the *standard* eigenproblem `Kφ = λφ` by temporarily giving
every free DOF a unit mass (`M = I`) and restoring the real masses afterwards,
so it works on a massless model and reports the true zero eigenvalue of a
rigid-body mechanism (ARPACK returns a spurious value on a singular matrix).

## The shell-section fields B2 audits

B2 depends on three `ShellSection` fields the `.s2k` parser now reads from
`AREA SECTION PROPERTIES` (previously dropped):

| Field | Column | Meaning |
|---|---|---|
| `bend_thick` | `BendThick` | distinct bending (out-of-plane) thickness |
| `stiffness_modifiers` | `F11/F22/F12`, `M11/M22/M12`, `V13/V23` | membrane/bending/shear modifiers |
| `drill_dof` | `DrillDOF` | drilling DOF retained |

`bend_thick` is **honoured** — the elastic shell section applies it through the
three-knob ``isotropic_membrane_plate_section`` mapping (see
``shell_support.md`` → *Shell-section stiffness*).
`stiffness_modifiers` is **honoured**: anisotropic modifiers (`M11Mod ≠ M22Mod`
or `F11Mod ≠ F22Mod`) are emitted as an orthotropic ``PlateFiber`` section (see
``shell_support.md`` → *Orthotropic shell section*), so B2 no longer flags
orthotropy — it still flags a *distinct ``BendThick``* and an *extreme*
modifier (below 0.5 or above 2.0), to confirm the reduction.

## Usage

```python
from fea_toolkit.opensees.diagnostics import diagnose_static_failure

diag = diagnose_static_failure(builder, mode="failed")
print(diag.render())        # plain-text report
rows = diag.to_table_rows() # list[dict] for a Table verb
```

As a recipe step:

```json
{"verb": "diagnose", "params": {"mode": "failed", "build_domain": true}}
```

The `diagnose` verb is a `TABLE` step requiring a prepared `geometry` (a prior
`mesh` step).  `build_domain: true` opts into the eigenvalue checks — the build
and probe run in an **isolated subprocess** so they never wipe the caller's
live OpenSees domain (and so the verb works in the "separate" build without
openseespy); `false` (the default) keeps the verb read-only over the mesh.
