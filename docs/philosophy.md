---
title: "Modelling & Analysis Philosophy"
description: "The project's guiding philosophy: a dual-purpose platform — training/education and analysis/design — founded on research and benchmarks, run on a fit-for-purpose modelling workflow."
status: "guidance"
tags: [philosophy, guidance, modelling, analysis, fidelity, linear, nonlinear, stability, second-order, education, training, research, benchmarks, purpose]
category: [core-pipeline]
related: [modeling_guidance.md, stability_element_formulations.md, dam_steel_frames.md, llm_guide.md, workflow_authoring.md, analysis.md, units_conversion.md, benchmark_register.md, benchmark_roadmap.md]
---

# Modelling & Analysis Philosophy

> **What this is.** The single entry point to *why* the toolkit is shaped the
> way it is — the modelling-and-analysis philosophy that sits above the code
> rules (`.clinerules`), the element/cyclic/hinge guidance
> (`modeling_guidance.md`) and the individual design records.  Read it before
> deciding *which* analysis to run for a question.  **Guidance, not rules** —
> the same status as `modeling_guidance.md`; revise it as benchmark evidence
> accumulates.

## Purpose — one platform, two jobs, one foundation

The toolkit is a single platform for two audiences, resting on one foundation:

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

Both rest on **research and benchmarks**, not assertion:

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

## The one-line principle

> **Build the simplest model that captures the governing phenomenon — with
> codified (not free) inputs and enveloped (not ignored) sensitivity.**

Every strand below is an elaboration of that sentence.  The full element-level
comparison behind it is `stability_element_formulations.md`.

## Fit-for-purpose fidelity — the two tiers

A model is not "more accurate" because it is more complex; it is accurate to
the extent that it captures the *phenomenon the question is about*.  The
toolkit therefore runs a two-tier, screening-gated workflow:

1. **Tier 1 — linear first-order as the workhorse.**  Exact statics
   (`member_force_at_t`), the story stability coefficient θ and the member
   amplification `B1`.  Cheap, comprehensible, interpolatable — and honest
   about being first-order.
2. **Tier 2 — nonlinear as the verification, gated by Tier 1.**  P-Δ-δ (or
   advanced) analysis runs *only when* θ / `B1` say second-order effects
   matter, with code-specified imperfections and enveloped inputs.

This mirrors the codes themselves (θ ≤ 0.10 ignore second-order effects;
θ > 0.25 they are required) and is how the project keeps the advantages of a
simple model *and* the power of a faithful one.

## Simplicity is a real advantage — use it where it is adequate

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

## Accuracy is hostage to input — bound the sensitivity, don't abandon the model

The objection that nonlinear accuracy depends on input accuracy (small input
changes → large nonlinear swings) is true, but it cuts the other way from how
it first appears:

1. **The sensitivity is in the physics, not the model.**  Buckling, yielding
   and collapse are *near-criticality* phenomena, inherently sensitive to
   imperfection.  A linear model is "insensitive" only because it is *blind* to
   the phenomenon — "less sensitive" ≠ "more trustworthy".
2. **The codes bound it for you.**  DAM and HK CoP method (4) do not ask for a
   *guessed* imperfection — they *prescribe* it (notional loads `0.002αY_i`,
   `τ_b` stiffness reduction, member camber `L/1000`).  That turns "small input
   variation → large output variation" into "a fixed, code-specified worst
   case."
3. **The complex model's advantage is relocated, not eliminated.**  Its value is
   not "more accurate in general" — it is the *only* thing that can answer the
   questions a linear model cannot (collapse load, buckling mode, plastic
   redistribution).  Where those questions are asked, the simple model is not
   "less accurate", it is *silent* — and the engineer's job is to *envelope* the
   sensitivity (run lower/upper-bound inputs, report the range), not to retreat
   to a model that cannot see the effect.

## The strands this philosophy draws together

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
| **Benchmark / evidence foundation** | a recommendation traces to a benchmark or a code; guidance is evidence, not assertion | `benchmark_register.md`, `benchmark_roadmap.md` |

The code rules are `.clinerules`; the domain guidance is `modeling_guidance.md`;
this document is the *fidelity* layer between them.

