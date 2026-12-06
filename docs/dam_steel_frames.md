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
| Notional loads `0.002 α Y_i` | load patterns + `FramePointLoad` at storeys; `build_gravity_patterns` / `infer_loads` in `_loads_infer.py` | 🚧 gap — no generator |
| Reduced stiffness `0.8 τ_b EI`, `0.8 EA` | `scale_material_dict` / `stress_scale_factor` (author-in-SI, scale-once) | 🚧 gap — no `τ_b` helper |
| Member design `K = 1` + H1 interaction | `member_stability` (L3) gives `P_e`/amplification; `capacity/` has GB 50010 / ASCE 41 but no AISC 360 | 🚧 gap — no `capacity/aisc360.py` |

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

1. **`capacity/aisc360.py`** — a new code module holding `tau_b(alpha_pr_py)`,
   the `0.8` stiffness factor, `B1`/`B2`, the notional-load magnitude
   `N_i = 0.002 α Y_i`, and the H1 interaction equations.  One module per code,
   per the `capacity/` contract.
2. **Notional-load generation** — emit `N_i` as lateral `FramePointLoad`s at
   each storey (and its direction set), reusing `build_gravity_patterns` /
   `infer_loads`.  This is a load-authoring step, i.e. a workflow verb /
   Preprocessor concern, not analysis logic.
3. **Reduced-stiffness application** — apply the two modifiers separately to
   the axial and flexural rigidities, not to a single shared `E`: `EA* = 0.8 EA`
   (axial modifier `0.8`) and `EI* = 0.8 τ_b EI` (flexural modifier `0.8 τ_b`).
   Because the two reductions differ, scaling one material `E` through
   `scale_material_dict` alone cannot implement both — the axial and flexural
   modifiers must be applied separately (e.g. as distinct section `A` / `I`
   modifiers), with the SI→model-unit conversion applied **exactly once** per
   quantity and never hand-converted.
4. **`K = 1` design wiring** — feed the second-order forces (rigorous) or the
   `B1`/`B2`-amplified forces (Appendix 8) into `member_stability` (`K = 1`)
   and the H1 check; surface a per-member DCR like the other `capacity/`
   checks.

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


