---
title: "Direct Analysis Method (DAM) — steel-frame second-order analysis and design"
description: "Design note: how the fea_toolkit maps onto AISC 360-16 Chapter C (the Direct Analysis Method) and what remains to close the gap."
status: "draft"
tags: [planning, stability, steel, analysis, design]
category: [planning]
---

# Direct Analysis Method (DAM) — steel frames

## The code requirement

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

Notional loads are added to all **gravity** load combinations; they need not be
added to combinations that already include seismic or wind lateral loads.

## What the toolkit already has

| DAM ingredient | fea_toolkit | Status |
|---|---|---|
| Second-order (P-Δ) analysis | `AnalysisBuilder` config `geom_transf_type="PDelta"` (or `"Corotational"`); the pushover path already defaults subdivided elements to `PDelta` | ✅ available |
| P-δ (member bowing) capture | member subdivision (`subdivide_members_for_span_loads`, P50) gives intermediate nodes the bow can act through; or the `B1` amplification | ⚠️ partial (see below) |
| Story P-Δ screening (`B2`) | `storey_stability_coefficient` (θ) — `B2 = 1/(1 − θ)` | ✅ landed (D) |
| Member P-δ screening (`B1`) | `moment_amplification_factor` / `member_stability` in `capacity/stability.py` (L3) | ✅ landed (L3) |
| Notional loads `0.002 α Y_i` | load patterns + `FramePointLoad` at storeys; `build_gravity_patterns` / `infer_loads` in `_loads_infer.py` | 🚧 gap — no generator |
| Reduced stiffness `0.8 τ_b EI`, `0.8 EA` | `scale_material_dict` / `stress_scale_factor` (author-in-SI, scale-once) | 🚧 gap — no `τ_b` helper |
| Member design `K = 1` + H1 interaction | `member_stability` (L3) gives `P_e`/amplification; `capacity/` has GB 50010 / ASCE 41 but no AISC 360 | 🚧 gap — no `capacity/aisc360.py` |

## The one thing to get right — P-δ is not P-Δ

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
2. **Use a force-based element** (`forceBeamColumn`/`nonlinearBeamColumn`),
   which satisfies equilibrium on the deformed shape — opt-in via
   `fiber_element_type`, but mind the conditioning caveat in §3.13.
3. **Apply the analytical `B1`** from `moment_amplification_factor` — the
   amplified-first-order route, exact in the elastic range and the intended
   use of L3.

So the two DAM routes map cleanly: **rigorous** = `PDelta` + subdivision (and
notional loads + reduced stiffness), and **amplified** = first-order analysis +
`B1` (L3) + `B2` (θ) + notional loads.  The `B/C` deferral is precisely the
"report the rigorous second-order forces faithfully" half of the rigorous
route.

## What remains (the gap list)

1. **`capacity/aisc360.py`** — a new code module holding `tau_b(alpha_pr_py)`,
   the `0.8` stiffness factor, `B1`/`B2`, the notional-load magnitude
   `N_i = 0.002 α Y_i`, and the H1 interaction equations.  One module per code,
   per the `capacity/` contract.
2. **Notional-load generation** — emit `N_i` as lateral `FramePointLoad`s at
   each storey (and its direction set), reusing `build_gravity_patterns` /
   `infer_loads`.  This is a load-authoring step, i.e. a workflow verb /
   Preprocessor concern, not analysis logic.
3. **Reduced-stiffness application** — scale `E` by `0.8 τ_b` (and `0.8` for
   axial) in the DAM case, through the existing material-scaling path
   (`scale_material_dict`), applied **once**, never hand-converted.
4. **`K = 1` design wiring** — feed the second-order forces (rigorous) or the
   `B1`/`B2`-amplified forces (Appendix 8) into `member_stability` (`K = 1`)
   and the H1 check; surface a per-member DCR like the other `capacity/`
   checks.

## Verdict

**Yes — the toolkit can get there.**  The two hard parts (second-order analysis
via `PDelta`, and the member/story second-order screening via L3/D) are already
in place; DAM adds a *loads* step (notional loads), a *stiffness* step
(`τ_b`), and a *design* step (H1 with `K = 1`).  Those three are all
"one module + one generator + one scale step", not new analysis machinery —
they slot into the existing `capacity/` / `_loads_infer.py` / workflow-verb
architecture.

## Relationship to the second-order work

- **A** (first-order reconstruction, default) is the base the amplified route
  starts from.
- **D** (θ) and **L3** (`member_stability`) are the *screening* layer — they
  decide whether DAM is even needed, and they are the `B2`/`B1` factors of the
  Appendix 8 route.
- **B/C** (faithful reporting of an already-second-order run) becomes live the
  moment a DAM case runs with `geom_transf_type="PDelta"` — at which point the
  member forces should be reported from the second-order solution, not
  re-reconstructed first-order.

