---
status: partial
title: Melo full-scale RC joint + slab benchmark (C1/C-EC8, Joint3D)
tags: [benchmark, rc, joint, opensees, capacity]
related: [melo_joint_benchmark.md, kim_lafave_song_benchmark.md, lowes_altoontash_benchmark.md, benchmark_roadmap.md, rc_joint_model.md]
category: benchmark
---

# Melo full-scale RC joint + slab benchmark (C1/C-EC8, Joint3D)

⚠️ Partial — the six-face `Joint3D` builds and runs, and a section-level
moment-capacity check (`section_fmax_kn`) compares the measured lateral
strength to 1.12× / 0.88×, but the full nonlinear fibre-section pushover is
§3.13-blocked (near-singular lateral tangent), so the member-flexure `Fmax`
comparison is recovered from the section check rather than the pushover.

## Scope

This benchmark is the **follow-on** to `melo_joint_benchmark.md`: it exercises
the two ±Y (transverse-beam) faces that the C-noSLT cruciform leaves empty, and
models the slab as a T-beam effective flange on the main ±X beams.  It
checks that the **six-face `Joint3D` topology** builds and runs against the
**C1** (pre-1970 REBA deficiency) and **C-EC8** (Eurocode 8 capacity-designed)
joint + slab specimens of the Melo / Pohoryles full-scale interior RC
beam-column joint campaign (Pohoryles et al. 2018, *J. Compos. Constr.*
22:04018027) — a build-and-run check, not a validation against them.  Both
specimens fail
in the *members* — C1 by column hinging, C-EC8 by beam hinging — so this is a
member-flexure strength comparison, not a repeat of the C-noSLT joint-shear one.

## The specimens

| quantity | C1 / C-EC8 |
|---|---|
| column | 300 × 300 mm |
| main beam | 300 × 450 mm, 2.05 m half-span |
| transverse beam | 300 × 450 mm, 825 mm long (±Y) |
| slab | 1.95 m wide × 150 mm (T-beam effective flange) |
| column half-height | 1.50 m |
| measured peak `Fmax` | C1 = 63.1 kN (column hinging), C-EC8 = 123.9 kN (beam hinging) |

## The model

`benchmarks/melo_slab_joint.py` builds the six-face `Joint3D` directly: two
elastic columns ±Z, two T-beams ±X, two transverse beams ±Y, the slab a T-beam
effective flange, and three elastic-perfectly-plastic rotational springs seeded
at the Kim–LaFave–Song peak.  A nonlinear fibre-section rebuild
(`build_nonlinear_joint`) builds, but its pushover does not converge on the
lateral step — the joint's rigid links + fibre-section members make the lateral
tangent near-singular (§3.13).

## The comparison

The peak lateral force is recovered from a **section-level moment-capacity
check** (`section_fmax_kn` — a single neutral-axis sweep of the governing
member), not the pushover:

| specimen | governed by | predicted | measured | ratio |
|---|---|---|---|---|
| C1 | column hinging | 70.9 kN | 63.1 kN | 1.12× |
| C-EC8 | beam hinging | 109.1 kN | 123.9 kN | 0.88× |

The C-EC8 gap is the untabulated slab reinforcement: the slab's contribution
to the beam's effective flange is not fully specified in the published tables,
so the beam-side capacity is under-predicted.

## Running it from the GUI

**File ▸ Open example…** → *Melo full-scale RC joint + slab (C1/C-EC8,
Joint3D)* presets a **pre-filled recipe** — `build_model`, `mesh` and
`cyclic_push` — and runs only `build_model`, so the cruciform appears
immediately and the recipe is ready to edit or run:

1. **`build_model`** — pre-run; it un-ticks itself after running, so a later
   Run logs it `skipped (disabled)` (expected, not a fault).
2. **`mesh`** — present but not run; tick it to prepare the six-face topology.
3. **`cyclic_push`** — present but not run, already filled in with
   **`control_node_id` = `ctop`**, **`material_type` = `rc`** and
   **`curve` = `[[0.01, 4], [-0.01, 8]]`** (metres, the model is N·m·Pa; there
   is no default, so this is the study ladder to edit).

Tick `mesh` and press **Run** (or **Recipe ▸ Run recipe**, `Ctrl+Shift+R`).
`cyclic_push` is the production-pipeline spelling of the `cyclic()` study; it
needs OpenSeesPy **in-process** and — not being an Analysis-menu preset — is
reached through the Recipe dock (the pre-filled step above, or the **Add**
menu).

The run first shows a one-row **summary table** (**Control node / DOF /
Steps** — e.g. `3, 1, 13`), which is *not* the plot.  Under it, in the Model
Tree's **DataViews** group, two **nested views** are added: **Cyclic-X** (the
final converged deformed shape — the queryable frame, shown by default) and
**Cyclic push — hysteresis** (the `control_disp` vs `base_shear` loop).  Expand
the *Cyclic push* row and click either to show it in the central area.

On the **Cyclic-X** frame, right-click a **node** → **Chart displacement
history…** and a **member** → **Chart force history…** to read the recorded
per-step history (the member end-force and node-displacement time series).

`cyclic_push` needs OpenSeesPy **in-process** (the separate-build out-of-process
runner does not support it).

> ⚠️ **Convergence.**  The `Joint3D` joints (`melo_slab_joint`, `melo_joint`,
> `kim_lafave_song_joint`) run the cyclic `SP` + `Path` push with `rc` — both
> `rc` and `steel` converge (the two build the same fibre sections through the
> cyclic runner).  The **Lowes–Altoontash joint** (native `beamColumnJoint`)
> runs the benchmark's three-amplitude protocol (10/30/60 mm
> push–reverse–reload) at **0.1 mm** steps (the paper's `dstep`): the element
> fails its internal state determination at coarser steps under load reversal,
> and the cyclic runner refines the curve on non-convergence (see
> `lowes_altoontash_benchmark.md` §reversed-cyclic).

## Status and next steps

- ✅ Six-face build-and-run lands (2026-12-12) — gated on
  `_joint3d_binding_works()`; *xfails* on a stock wheel pending upstream
  OpenSees/OpenSees PR #1882.
- ✅ Section-level `section_fmax_kn` check lands (pure Python, no OpenSees):
  **C1 = 70.9 kN** (1.12×) and **C-EC8 = 109.1 kN** (0.88×) — committed to
  `docs/assets/melo_slab_joint/melo_slab_joint_section_metrics.json`
  (regenerated by `write_section_manifest()`).
- ✅ `papers/melo_slab_joint.qmd` documents the comparison.
- 🚧 The full nonlinear fibre-section pushover remains §3.13-blocked; the
  member-flexure `Fmax` match is recovered from the section check rather than
  the pushover.
