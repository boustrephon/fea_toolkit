---
title: "Modelling & Analysis Philosophy"
description: "The project's guiding philosophy: a threefold platform — training/education, analysis/design, and LLM assistance — founded on research and benchmarks, run on a fit-for-purpose modelling workflow."
status: "guidance"
tags: [philosophy, guidance, modelling, analysis, fidelity, linear, nonlinear, stability, second-order, education, training, research, benchmarks, purpose, steel, concrete, masonry, timber, llm]
category: [core-pipeline]
related: [modeling_guidance.md, stability_element_formulations.md, dam_steel_frames.md, capacity.md, llm_guide.md, workflow_authoring.md, analysis.md, units_conversion.md, benchmark_register.md, benchmark_roadmap.md]
---

# Modelling & Analysis Philosophy

> **What this is.** The single entry point to *why* the toolkit is shaped the
> way it is — the modelling-and-analysis philosophy that sits above the code
> rules (`.clinerules`), the element/cyclic/hinge guidance
> (`modeling_guidance.md`) and the individual design records.  Read it before
> deciding *which* analysis to run for a question.  **Guidance, not rules** —
> the same status as `modeling_guidance.md`; revise it as benchmark evidence
> accumulates.

## 1. Purpose — one platform, three jobs, one foundation

The toolkit is a single platform with three jobs, resting on one foundation:

- **Training and education.**  It is meant to be *read and taught from*, not
  just run: self-contained, runnable `examples/`; a transparent two-stage
  pipeline (Preprocessor → frozen `MeshModel` → builder); and linear
  first-order analysis as the entry point.  The "comprehensibility" advantage
  of a simple model (§ below) is a *pedagogical* virtue as much as an
  engineering one — a model a learner can see through is a model a learner can
  question.
- **Analysis and design work.**  The same pipeline is production-grade:
  SAP/ETABS/SAFE ingestion, the recipe/workflow layer, the desktop GUI,
  reporting, NPZ exchange and Rhino/Grasshopper export.
- **LLM assistance.**  The library is designed to be used *by and through
  language-model assistants*: a compact, discoverable API with a one-to-one
  "task → function" mapping (`llm_guide.md`), declarative recipes that export
  runnable scripts (`Recipe.to_python()`), and backend-agnostic plotting that
  renders from a builder, a results dict, or an NPZ file — so an assistant can
  generate both the analysis script and the visualisation along a single,
  clear path.

All three rest on **research and benchmarks**, not assertion:

- The benchmark spine — `benchmark_register.md` (index/status),
  `benchmark_roadmap.md` (plan) and the individual benchmark evidence records —
  is the evidence behind every modelling recommendation.
- Guidance is **evidence-based, not asserted**: `modeling_guidance.md` frames its
  recommendations as "what has been considered to work, not proof of optimality",
  and the consultative role (`llm_guide.md` §3) requires every quoted limit to
  come from a named code/clause or a computed `governing_clause` — never from
  memory.

A claim that cannot be traced to a benchmark or a code is, in this project, not
yet a recommendation — it is work in progress.  That is the research stance:
the benchmarks are *evidence of what has been considered to work*, and this
philosophy (and the guidance beneath it) is revised as that evidence
accumulates.

## 2. The one-line principle

> **Build the simplest model that captures the governing phenomenon — with
> codified (not free) inputs and enveloped (not ignored) sensitivity.**

Every strand below is an elaboration of that sentence.  The full element-level
comparison behind it is `stability_element_formulations.md`.

## 3. Fit-for-purpose fidelity — the two tiers

A model is not "more accurate" because it is more complex; it is accurate to
the extent that it captures the *phenomenon the question is about*.  The
toolkit therefore runs a two-tier, screening-gated workflow:

1. **Tier 1 — linear first-order as the workhorse.**  Exact statics
   (`member_force_at_t`), the story stability coefficient θ and the member
   amplification `B1`.  Cheap, comprehensible, interpolatable — and honest
   about being first-order.
2. **Tier 2 — nonlinear as the verification, gated by Tier 1.**  P-Δ-δ (or
   advanced) analysis runs *only when* θ / `B1` say **second-order (geometric)
   effects** matter, with code-specified imperfections and enveloped inputs;
   **material** nonlinearity (yielding, plastic redistribution) is triggered
   independently by strength demand/capacity, deformation demands and the
   analysis objective — a case can need it even when θ and `B1` are low.  The
   gate is a screening default, not a code exemption: ASCE 41 and FEMA 356's
   nonlinear procedures require P-Δ in the mathematical model *regardless of
   θ*, so a θ = 0.05, low-`B1` story must still include them — the θ / `B1`
   gate applies only where no such requirement exists (e.g. ASCE 7's
   equivalent lateral-force procedure, θ ≤ 0.10); a linear response-history
   analysis still requires P-Δ in the mathematical model even when θ ≤ 0.10.

This mirrors the codes themselves — the seismic P-Δ provisions key on the
stability coefficient, the story-level ratio of the P·Δ overturning moment to
the V·h restoring moment, but each standard spells it differently.  For linear
procedures FEMA 356 (§3.2.5) takes θ = P_i·δ_i/(V_i·h_i), with δ_i the total
design story drift and no C_d or importance factor: θ ≤ 0.10 is negligible,
0.10 < θ ≤ 0.33 is amplified by 1/(1−θ), and θ > 0.33 requires redesign; its
nonlinear procedures instead incorporate static P-Δ effects directly in the
mathematical model, regardless of θ.  ASCE 41-17 (§7.2.6), FEMA 356's
successor, drops the θ threshold and instead requires P-Δ effects in both
linear and nonlinear procedures — incorporated directly in the mathematical
model for the nonlinear procedures.
ASCE 7-22
§12.8.7 spells the coefficient θ = P_x·Δ_xe/(V_x·h_sx), using the elastic
(unamplified) story drift Δ_xe with no C_d or importance factor; θ ≤ 0.10 is
negligible, 0.10 < θ ≤ θ_max is handled by rational analysis (or the 1/(1−θ)
multiplier), and θ > θ_max requires redesign, with θ_max = 0.5/(β·C_d) floored
at 0.10 and capped at 0.25, where β is the story shear demand-to-capacity
ratio, taken as not less than 1.25/Ω0 — so β = 1 and C_d = 5.5 give θ_max =
0.10, while Ω0 = 2.5 floors β at 0.5 and, with C_d = 5.5, yields θ_max =
0.5/(0.5·5.5) ≈ 0.182, and a θ of 0.095 falls in the θ ≤ 0.10 negligible
band rather than above θ_max.
Where P-Δ is included in an automated analysis, the θ computed from it may be
divided by (1+θ) before the θ_max check, so a second-order analysis does not
make an over-limit case acceptable.  EN 1993-1-1
keys instead on the elastic critical load factor α_cr (first-order analysis
suffices for α_cr ≥ 10 with elastic analysis and α_cr ≥ 15 with plastic
analysis, second-order analysis required for α_cr < 3).  This is how the
project keeps the
advantages of a simple model *and* the power of a faithful one.  θ and `B1`
are the *steel* screening quantities; the same two-tier shape carries over to
every material (see "One principle, several materials" below).

## 4. Simplicity is a real advantage — use it where it is adequate

The pull towards simple (linear, approximated) models is legitimate, not lazy:

- **Speed** — linear systems are small and solve once; nonlinear needs iteration.
- **Comprehensibility** — linear response is a superposition of load cases; the
  load path is visible.
- **Interpolation / extrapolation** — linear response scales linearly, so
  parametric studies and rules of thumb work.

The cost is accuracy for *specific* problems — and those specific problems are
exactly the second-order / buckling ones: a first-order model near instability
is not "slightly off" but *systematically wrong in one direction* (it
understates moments by the `N·v` factor, which grows without bound toward the
elastic critical load).

## 5. Accuracy is hostage to input — bound the sensitivity, don't abandon the model

The objection that nonlinear accuracy depends on input accuracy (small input
changes → large nonlinear swings) is true, but it cuts the other way from how
it first appears:

1. **The sensitivity is in the physics, not the model.**  Buckling, yielding
   and collapse are *near-criticality* phenomena, inherently sensitive to
   imperfection.  A linear model is "insensitive" only because it is *blind* to
   the phenomenon — "less sensitive" ≠ "more trustworthy".
2. **The codes bound it for you.**  Every material's code *prescribes* the
   imperfections and stiffness reductions rather than leaving them to be
   guessed.  For steel second-order design these are the direct-analysis
   provisions — AISC 360 Ch. C (notional loads `0.002αY_i`, `0.8 τ_b`
   reduced stiffness, `K = 1`) and HK CoP 2011
   method (4) (its notional loads §2.5.8 and imperfections §§6.4.2–6.4.3),
   GB 50017-2017 §5.5 (直接分析法: a `0.8` flexural-stiffness reduction, a
   `L/1000` member imperfection, no effective-length check), the AIJ
   *Recommendations for Stability Design of Steel Structures*, and EN 1993-1-1
   (global sway imperfection `φ = φ₀·α_h·α_m`, `φ₀ = 1/200`).  That turns
   "small input variation → large output variation" into "a fixed,
   code-specified worst case."
3. **The complex model's advantage is relocated, not eliminated.**  Its value is
   not "more accurate in general" — it is the *only* thing that can answer the
   questions a linear model cannot (collapse load, buckling mode, plastic
   redistribution).  Where those questions are asked, the simple model is not
   "less accurate", it is *silent* — and the engineer's job is to *envelope* the
   sensitivity (run lower/upper-bound inputs, report the range), not to retreat
   to a model that cannot see the effect.

## 6. One principle, several materials

The two tiers are **not steel-specific** — they are the general shape of a
code-faithful analysis for any material.  What changes from material to
material is *which phenomenon governs* and *which codified inputs bound its
sensitivity*; θ / `B1` above are simply the steel spelling of that principle.

| Material | Governing phenomenon | Codified bounding inputs | Tier 1 (linear workhorse) | Tier 2 (gated nonlinear) |
|---|---|---|---|---|
| **Steel** | P-Δ / P-δ, flexural & lateral-torsional buckling | notional loads `0.002αY_i`, `0.8 τ_b` stiffness, `K = 1` | first-order + θ / `B1` amplification | DAM second-order (P-Δ-δ) / advanced |
| **Reinforced concrete** | cracking & tension stiffening, slenderness (second-order), rebar yielding | cracked-stiffness factors (`0.35 I_g` beams, `0.70 I_g` columns), geometric imperfection `θ_i`, slenderness limit `λ_lim` | elastic with cracked stiffness + moment magnification | fibre frame / pushover |
| **Masonry (incl. infill)** | brittle failure, frame–infill interaction | slenderness & eccentricity limits, equivalent diagonal-strut width | elastic frame + diagonal struts | nonlinear strut / micro-model |
| **Timber** | anisotropy, creep & load duration, connection ductility | `k_mod` / `k_def` (duration/creep), member straightness, buckling length | elastic `E0`/`E90` + amplification | nonlinear connection / brace model |

The code families are: **steel** — AISC 360, HK CoP 2011, GB 50017-2017, AIJ,
EN 1993-1-1; **reinforced concrete** — ACI 318, EN 1992-1-1, GB 50010, the AIJ
RC standard; **masonry** — TMS 402/602, EN 1996-1-1, GB 50003; **timber** —
NDS (AWC), EN 1995-1-1, GB 50005.  As everywhere in this project, clause
numbers must be verified before relying on them (cite, don't invent).

Of these, the toolkit has implemented the **steel** screening and analysis
primitives (θ / `B1`, `PDelta` second-order analysis) but the complete DAM /
steel design workflow remains incomplete — see `dam_steel_frames.md` — and
**reinforced concrete** partly (GB 50010 / ACI 318 / ASCE 41 in `capacity/`,
plus the RC-wall work).  Masonry — including infill — and timber are
**principle-covered but not yet implemented**: the per-material depth that a
DAM-equivalent document would provide is open work.

## 7. The strands this philosophy draws together

The principle above is the modelling-and-analysis strand.  It sits beside the
project's other, already-documented commitments, each owned by one place:

| Strand | Statement | Owner |
|---|---|---|
| **Fit-for-purpose fidelity** | simplest model that captures the governing phenomenon | `philosophy.md`, `stability_element_formulations.md` |
| **Element / hinge / cyclic choice** | which formulation, hinge model, cyclic law | `modeling_guidance.md` |
| **Unit-agnostic** | model built in the input's own units; nothing hardcoded | `.clinerules` §4.6, `units_conversion.md` |
| **Two-stage pipeline** | Preprocessor mutates topology → frozen `MeshModel` → builder emits | `.clinerules` §3.1, `analysis.md` |
| **Declarative workflows** | configuration-as-data, one operation one spelling | `workflow_authoring.md` |
| **Consultative interpretation** | review → analyse → interpret; cite, don't invent; consistency ≠ compliance | `llm_guide.md` §3 |
| **LLM assistance** | clear paths to generate analysis scripts and visualisations | `llm_guide.md`, `workflow_authoring.md` |
| **Benchmark / evidence foundation** | a recommendation traces to a benchmark or a code; guidance is evidence, not assertion | `benchmark_register.md`, `benchmark_roadmap.md` |

The code rules are `.clinerules`; the domain guidance is `modeling_guidance.md`;
this document is the *fidelity* layer between them.

