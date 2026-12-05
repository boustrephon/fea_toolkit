---
title: "Teaching with fea_toolkit"
description: "How to teach structural analysis and design with the toolkit: interactive GUI exploration or the recipe → command → script → animation takeaway, with videos as one of several output routes."
status: "draft"
tags: [teaching, education, gui, recipe, visualisation, videos]
category: [core-pipeline]
related: [philosophy.md, workflow_authoring.md, workflow_palette.md, gui.md, viewer.md, llm_guide.md]
---

# Teaching with fea_toolkit

This is a **usage guide, not a plan**: it documents how the toolkit can be
used to teach structural analysis and design with the features that already
exist.  It adds no aims, no verbs and no code.

Two routes run through everything below, and a lesson can use either or both:

- **Route 1 — explore.**  The desktop GUI lets a learner rotate, query and
  inspect the model and its results live: show or hide beams, shells, nodes,
  loads and restraints; read the object report for any member; step a
  nonlinear time-history frame by frame.  See `gui.md`.
- **Route 2 — take away.**  The same workflow can be expressed as a *recipe*
  and handed over as a readable command, an exportable script and (for
  analysis results) a replayable animation.  See `workflow_authoring.md`.

The rest of this page is organised around the three questions a learner asks
about a structure — **where does the force go, does it pass, and on whose
authority** — and the features that answer each.

## 1. What you can show

Each item is an existing public function, given exactly as it appears.

| To show | Call |
|---|---|
| The model (geometry) | `plot_mesh(builder)` |
| The deformed shape | `plot_deformed_displacement_3d(builder, results, scale=100)` |
| A mode shape (animated) | `plot_mode_animation(builder, shapes, mode=0)` |
| Member forces | `plot_force_diagram(builder, forces, quantity="Mz")` |
| The pushover capacity curve | `plot_pushover_curve(results)` |
| Storey profiles | `plot_storey_forces(...)` / `plot_storey_displacements(...)` |
| A still image | `ModelViewer(builder).show_model().screenshot("view.png")` |
| A shareable 3-D scene | `ModelViewer(builder).show_model().export_html("view.html")` |

## 2. The load path — where does the force go?

- Force diagrams (`plot_force_diagram`) trace axial / shear / moment along each
  member; the deformed shape shows which members move.
- `storey_shears` sums forces up the building; `load_verification` and
  `check_self_weight_consistency` compare applied against reacted loads.
- The linear first-order model is a superposition of load cases, so the path
  is *visible* rather than buried in a solve — the pedagogical point of
  `philosophy.md`'s two tiers.

## 3. The governing check — does it pass?

- `capacity_dcr(demand, capacity)` gives the demand/capacity ratio:
  **DCR ≤ 1 satisfied; DCR > 1 overstressed.**
- The specific checks — `member_shear_capacity`, `wall_shear_check`,
  `hinge_length`, `check_brace_buckling` — each name *which* check governs.

## 4. The clause — on whose authority?

- Every capacity result carries `.value`, `.units` and a `.governing_clause`
  (e.g. GB 50010-2010, ASCE 41-17 §10.8).
- The rule is **cite, don't invent** (`llm_guide.md` §3): a limit is quoted
  with its code and clause, or not quoted at all.

## 5. The recipe is the outline

A *recipe* is an ordered list of steps; its steps are the chapters of a
lesson.  Each step has a one-line `help`, linked `docs/*.md` and (for analysis
verbs) paper DOIs, from the verb manifest (`registry.py` → `STEP_SPECS`).

- The one-line spelling of any step is its **command** — `step_to_command` /
  `compile_command` (`workflow_palette.md`), e.g. `wall_shear_check
  section=Core Nxy=5000 Ny=10000`.
- The Ctrl+K palette compiles a typed command into a step, and the message log
  echoes each step's command, so a GUI session *reads back* as a sequence of
  named operations.

## 6. The script is the transcript

- `Recipe.to_python()` turns a recipe into a runnable Python script; a
  workflow assembled by clicking becomes code a student can keep, re-run and
  version.  `Recipe.from_python()` imports it back.

## 7. Worked chains

Each chain is a "do this, then this" path; the footnote on each records what is
*not* provided, so a reader is never pointed at a feature that does not exist.

- **A mode-shape animation.**  `modal` → `plot_mode_animation(builder, shapes,
  mode=…)`, or write a GIF with `save_mode_gif(builder, shapes, 0, periods,
  scale, out_dir)` from `fea_toolkit.plotting`.¹
- **A force-diagram still.**  `run_static` → `save_results` (NPZ) →
  `plot_force_diagram(npz_path, quantity="Mz", off_screen=True)` →
  `plotter.screenshot("mz.png")`.²
- **A deformed shape.**  `run_static` →
  `plot_deformed_displacement_3d(builder, results, scale=…)` →
  `ModelViewer(builder).screenshot(...)`.³
- **A narrated check.**  `wall_shear_check section=Core Nxy=… Ny=…` → read the
  step's `governing_clause` as the caption.⁴
- **Hand out a model + recipe.**  Give a student a `.s2k` (or a sample model)
  and a recipe JSON; they open it in the GUI and drive both routes.⁵

¹ `save_mode_gif` writes an animated GIF via `imageio` (the `[report]` extra);
   MP4/ffmpeg is not bundled.
² `plot_force_diagram` returns a PyVista plotter (or `None`); set
   `off_screen=True` and call `plotter.screenshot(...)`.
³ The GIF form of the deformed/mode sweep is `save_mode_gif` (see ¹); a
   generic "animate any step" helper is not provided.
⁴ The `.governing_clause` is the authority; the toolkit checks and explains,
   it does not auto-size members.
⁵ There is no bundled lesson library; this route is "provide your own model +
   recipe", documented so a course can build one.

## 8. Where videos fit

Video is one *output*, not an aim.  The same ingredients that teach on screen
can be captured: record the GUI while exploring (Route 1), or render offline
frames into a GIF with `save_mode_gif` (Route 2).  Screen capture and
`screenshot` / `export_html` need no extra dependency; GIF export needs the
`[report]` extra.  MP4/ffmpeg is not provided — the honest ceiling is
screenshots, HTML and GIF, and anything beyond that is a script the author
writes, not a toolkit feature.

## 9. A worked lesson — modal analysis

Modal analysis is the hinge between the two fidelity tiers.  In Tier-1 statics
the pedagogical virtue is that superposition makes the load path *visible*; in
modal analysis the same superposition is *why the method works at all* — an
N-degree-of-freedom structure is decomposed into N independent
single-degree-of-freedom oscillators, one per mode, and the response is their
sum.  Teach the eigenvalue problem as that idea made visible: the load path of
statics becomes the *mode shape* of dynamics — the structure's preferred way of
moving.

The lesson answers the same three questions as everything else in this guide:

1. **Where does the force go?**  → how does the structure *want* to move
   (the mode shape) and how fast (the period / frequency)?
2. **Does it pass?**  → does the first mode move the way it should, and does
   enough mass participate (the cumulative-mass rule, §9.5)?
3. **On whose authority?**  → the generalised eigenproblem K φ = ω² M φ (§9.2),
   and the code clauses that *consume* the answer: base shear as a function of
   period, the response spectrum read at T₁, and the story-stability gate θ
   (`philosophy.md` §3).

### 9.1 The lesson arc — the recipe is the outline

Each line is a recipe step; the recipe is the lesson plan, and
`Recipe.to_python()` is the handout.

1. **`open`** a model whose answer is guessable — a single-storey portal, so
   T₁ ≈ 2π√(m/k) can be checked by hand, or a benchmark from the library
   (`build_model`).
2. **`mesh`** — the learner sees, rather than skips, that topology must exist
   before a solve (the philosophy's explicitness is the point: a topology change
   is reported, never silent).
3. **`modal` (n_modes=12)** — read the table *before* the shapes: what is T₁?
   which mode carries the most Mx / My / Mz?  is the first mode translational?
4. **`chart modal`** — the mass-participation bar chart turns "does enough mass
   participate?" into a picture (`plot_modal_participation`, fed by
   `io.report.modal_participation_df`).
5. **Flip the mode views + `animate`** — confirm the guess: mode 1 sways in the
   soft direction; find the first torsional mode and see *why* it matters.  (The
   views are labelled `Mode-1`, `Mode-2`, … with no direction classification — ⁴.)
6. **Hand-check** T₁ against one of §9.4's routes; a mismatch is the lesson on
   mass source and restraints, not a bug.
7. **`Recipe.to_python()`** — end with a version-able script, not just a screen.
8. **Extend** — prepend nothing, just add `response_spectrum` with its
   `modal_case` prefilled: a single-mode response reads the spectrum at the
   first-mode period T₁, whereas a multimode response-spectrum analysis
   evaluates it at each mode's own period — closing the loop from "how does it
   move" to "how hard is it shaken".

### 9.2 The method — the generalised eigenproblem and the solvers (M6)

The eigenvalue problem is **K φ = λ M φ**, with λ = ω² and the natural period
**T = 2π/ω = 2π/√λ**.  K is the (linear) stiffness matrix and M the mass matrix
assembled from the seismic mass source, so the periods are a *property of the
mass and stiffness the model actually has* — the reason a wrong mass source or
restraint shows up as a wrong period.  (The result does not show which mass
source produced it — ⁵.)

OpenSees offers several solvers (`docs/modal_analysis.md`), and the toolkit
drives them through the builder:

| Solver | What it is | Teaching note |
|---|---|---|
| `genBandArpack` | generalised banded ARPACK (iterative Lanczos) | the recommended, fast solver |
| `default` (public API default) | generalised banded ARPACK — the same solver as `genBandArpack` | may fail with `info=-9` when all DOFs are exactly zero; the builder falls back to `fullGenLapack` |
| `fullGenLapack` | dense LAPACK, all eigenvalues | robust but impractical above ~10⁴ DOFs; the fallback |
| `gravity_prestep` (a separate **bool**, not a solver) | an intent-only flag — the runner always runs a static self-weight probe first | records that the P-Δ-softened periods are sought (no-op for `Linear`); *not* load-dependent Ritz vectors |
| `symmBandLapack` | symmetric banded LAPACK | ❌ solves only the standard form A φ = λ φ, not the generalised K φ = λ M φ a structure needs |

The point a learner should keep: the *method* solves K φ = λ M φ once, and
everything downstream (period, participation, the RS and pushover precursors)
reads that one solution.  The `gravity_prestep` caveat matters because it records
the *intent* to read the P-Δ-softened periods: the runner always runs a static
self-weight probe before the eigen solve (to fail fast on a singular stiffness)
and that probe leaves the model gravity-loaded, so every solver poses the
eigenproblem on the loaded stiffness — the flag does not select an unloaded
stiffness.  Today the `modal` verb exposes `n_modes` / `name` /
`config` but **not** `eigen_solver`, so this table is a "what is happening under
the hood" note rather than a control the learner can turn — ⁶.

### 9.3 One mode at a time — effective mass and effective stiffness (M7)

This is the reduction the whole lesson rests on, and it is worth saying in full
once.

An N-degree-of-freedom model is replaced by **N independent
single-degree-of-freedom oscillators**, one per mode.
For mode n:

- **Generalised mass**  mₙ = φₙᵀ M φₙ  — the "modal" mass; its value depends on
  how the (arbitrary-scale) eigenvector φₙ is normalised.
- **Generalised stiffness**  kₙ = φₙᵀ K φₙ  — and, because φₙ satisfies the
  eigenproblem, **kₙ = ωₙ² mₙ** exactly.
- **Participation factor**  Γₙ = (φₙᵀ M r) / (φₙᵀ M φₙ), where **r** is the
  influence vector (the rigid-body displacement in the direction of shaking).
  Γₙ scales the arbitrary eigenvector into a physical response.
- **Effective (modal) mass**  M_eff,ₙ = Γₙ² mₙ = (φₙᵀ M r)² / (φₙᵀ M φₙ)  —
  the *fraction of the building's mass that actually moves in that mode in that
  direction*.  Summed over all modes in a direction it equals the total **free**
  mass in that direction — the mass on unrestrained DOFs, excluding any mass
  attached to restrained (fixed-base) DOFs, which a modal solve never excites.
  That equality is exact only when the restraints and constraints let the
  rigid-body influence vector **r** be represented by the modes; a constraint
  (a rigid link, a partially restrained base, a master-slave tie) that blocks
  that representation makes the summed effective mass saturate *below* the free
  mass.
- **Effective stiffness**  K_eff,ₙ = ωₙ² M_eff,ₙ  — so each mode is an SDOF
  oscillator whose period is **Tₙ = 2π √(M_eff,ₙ / K_eff,ₙ)**, the same formula
  as a single mass on a spring.  That formula holds only for a mode with
  nonzero participation in the chosen direction (M_eff,ₙ > 0): a
  zero-participation mode has M_eff,ₙ = 0 in that direction, yet it still has a
  finite period Tₙ = 2π/ωₙ = 2π √(mₙ / kₙ) from its (generalised) modal mass
  mₙ and stiffness kₙ.

Two things fall out of this that the learner should be able to say in their own
words:

1. **The participation ratio is the answer to "does this mode matter?".**  It is
   M_eff / M_total as a percentage, with M_total the total **free** mass in
   that direction (the mass on unrestrained DOFs, excluding restrained-DOF
   mass) — the toolkit reports it as `partiMassRatiosMX/MY/MZ` (translational)
   and `partiMassRatiosRMX/RMY/RMZ` (rotational) per mode.
2. **The SDOF intuition survives mode-by-mode.**  "Stiffer → shorter period,
   heavier → longer period" is still true per mode *because* of
   Tₙ = 2π√(M_eff/K_eff), which is exactly why a learner can hand-check a period
   (§9.4) and spot a wrong mass or stiffness.

What the GUI shows today is only the translational participation *ratios* in the
summary table; the participation factor Γₙ and the effective mass / stiffness
themselves are computed elsewhere (the RS and CSM paths) but not surfaced in the
modal view — ⁷.  For teaching, the formula above is what the learner writes
once, and the table is what they read to *see* it.

### 9.4 Hand-checking the fundamental period (M8)

A modal result is only as convincing as the number it hands back, so the lesson
always ends with a hand check.  Three routes, in increasing order of effort:

**Route A — is it a shear building or a flexural cantilever?**  The two
governing deformation modes give different scaling with height:

- **Shear building** (moment frames deforming in shear): T₁ ≈ **0.1 N** seconds
  for N storeys — an order-of-magnitude rule of thumb.
- **Flexural cantilever** (a core or wall bending as a beam):
  T₁ ≈ **1.79 L² √(m̄ / EI)**, where m̄ is mass per length and L the height
  (ω₁ = 1.875² √(EI / m̄ L⁴) for a uniform fixed-free cantilever).

The difference is the *shape*: shear periods grow roughly linearly with storeys,
flexural periods roughly quadratically.  The mode-shape view is the tie-breaker —
a uniform shear building's first mode is sine-like (rising from the base to the
roof), a fixed-free flexural cantilever's has zero slope at the base and curves
toward the roof.  (Read the shape, don't just read the number.)

**Route B — the code's empirical fundamental period.**  Seismic codes give a
closed form for the approximate period as a function of height alone:

- ASCE 7:  Tₐ = Cₜ hₙˣ, with (Cₜ, x) ≈ (0.028, 0.8) for steel moment frames,
  (0.016, 0.9) for RC moment frames, (0.030, 0.75) for EBFs, (0.020, 0.75) for
  other systems (hₙ in ft; SI equivalents differ).
- Eurocode 8:  T₁ = Cₜ H^(3/4), with Cₜ ≈ 0.085 (steel MRF), 0.075 (RC MRF /
  steel EBF), 0.05 (other) for H in metres.

These are *empirical* screening estimates meant to bound, not to match the
eigenvalue exactly — the lesson is the contrast between "what the code assumes"
and "what the model says".  As everywhere in this project, verify the
coefficients against the code edition before quoting them (cite, don't invent).

**Route C — Rayleigh's method, from a static run.**  This is the deep one, and
the one that connects the lesson back to Tier 1.  Apply a lateral load pattern
that *resembles the first mode* — notional loads (a small fraction of gravity,
e.g. AISC 360's 0.002 α Yᵢ), a wind pattern, or a triangular / inverted-triangular
distribution — and run a **static** solve.  From the resulting displacement δᵢ at
each level,

**T₁ ≈ 2π √( Σ mᵢ δᵢ² / Σ Fᵢ δᵢ )**

(equivalently ω₁² ≈ Σ Fᵢ δᵢ / Σ mᵢ δᵢ², with mᵢ the level mass and Fᵢ the
applied level force).  Rayleigh's quotient is an **upper bound on ω₁** — so a
lower bound on T₁ — and it is *exact when the static displacement is
proportional to the first mode* (δ ∝ φ₁), i.e. when the load is
**F ∝ M φ₁** (mass times the mode, not **F ∝ φ₁** in general, since δ = K⁻¹ F),
which is the whole point: a good guess gives a good period, and the
residual error teaches how good the guess was.  It also makes the philosophy
concrete: the same "apply loads, read displacement" skill that draws the load
path in statics now *predicts the frequency*, with no eigenvalue solve at all.

Routes A and B are done by hand; Route C has a turnkey helper —
`fea_toolkit.analysis.rayleigh.rayleigh_period(masses, displacements, forces)`
(with `joint_load_force_vector` to assemble the lateral joint loads) — but note
that "Rayleigh" elsewhere in the toolkit's API means Rayleigh *damping*,
`rayleigh_coefficients`, not this frequency estimate — ⁸.

**Rotary inertia — opt-in, and usually unnecessary.**  The same hand-check
estimates the *torsional* period by applying a load pattern that resembles the
torsional mode and reading the static solution's rotations.  That pattern has
two parts, one per mass term in the quotient: forces from the **translational
masses about the centre of rotation** — a tangential force on each node
proportional to ``m·r`` (its mass times its distance from the rotation axis),
the gyratory term — and, when members carry intrinsic rotary inertia, the
**moments** ``mass_proportional_rotation_load(rotational_masses, axis=…)``
supplies (``M = I·ê_axis``, the rotational analogue of ``mass_proportional_load``).
Feed the displacements and the assembled load to
``rayleigh_period(..., masses=..., displacements=..., forces=...,
rotational_masses=...)``: the translational ``masses`` and their displacements
supply the ``Σ m·δ²`` generalized-mass term — for a rigid rotation through an
angle ``θ`` that term is ``θ²·Σ m·r²``, so the polar moment ``Σ m·r²`` is
recovered only by dividing by ``θ²`` — while ``rotational_masses`` adds
``Σ I·θ²`` from the members' intrinsic rotary inertia; the two are summed, never
swapped.  The teaching
payoff is negative: for a typical building, turning rotary inertia on changes the
torsional period almost not at all, because the torsional mode is driven by the
**distribution** of the translational mass — the polar moment ``Σ m·r²`` about
the centre of rotation — not by the members' own rotary inertia (``ρ·(I22 + I33)·L``
about the member's own axis, ``ρ·I·L`` bending, orders of magnitude smaller).  That is why SAP2000
never auto-generates rotary inertia, why the toolkit applies it only behind
``config["rotational_mass"]`` (explicit joint inertia, gated by the MASS SOURCE
``Masses`` selection) and
``config["element_rotational_inertia"]`` (member self-mass rotary inertia, gated
by the ``Elements`` selection), and
why the default is to ignore it.

### 9.5 How many modes? (M11)

The default is 12, and the honest answer is "enough — and it depends what you
are checking."

The **90 % cumulative-mass rule** is about the **overall (global) response**:
total base shear, roof displacement, storey drifts.  Solve enough modes that the
*summed* participation reaches ~90 % of the total **free** mass in each
principal direction (and, for torsion-sensitive buildings, in rotation too) —
the free mass being the mass on unrestrained DOFs, so a fixed base's restrained
mass is not part of the target.  As with the §9.3 summed-equals-free-mass
identity, this 90 % target presumes the constraints let the rigid-body influence
vector be represented by the modes; a constraint that blocks that representation
makes the summed participation saturate below the free mass, so 90 % of it may
be unattainable.  For a regular building the first eight or so modes commonly
reach it; the tail modes add little to the global quantities.

But the 90 % is a *global* sufficiency test, not a *local* one.  **Local effects
can be governed by modes that are stiffer than the ones that make up the 90 %**:
a vertical (axial) mode, a local floor / diaphragm mode, an outrigger or
transfer-beam response, or a storey that is unusually soft or stiff.  Those
higher modes carry a tiny share of the global mass — so they are invisible to
the cumulative sum — yet they can dominate the force in a particular member or
connection.  So the practical rule is:

1. Solve enough modes for 90 % cumulative mass **for the global quantities you
   are reporting**.
2. **For a local check, add modes and watch the local demand converge** — a
   member force that keeps changing as the mode count rises is one whose
   governing mode is not yet in the set, however healthy the 90 % figure looks.

In the toolkit, the summary table and the `chart modal` bar chart answer step 1;
step 2 is currently a manual iteration, and the table omits the rotational and
cumulative columns that would make both steps easier to read — ¹·²·³.

---

### Footnotes — what this lesson points at but the toolkit does not yet provide

¹ The GUI summary table shows only **translational** participation (Mx/My/Mz);
   the rotational ratios (`partiMassRatiosRMX/RMY/RMZ`) exist in the result and
   in `io.report.modal_participation_df`, but the GUI does not display them.
² The GUI table has no **cumulative / SUM** row; `modal_participation_df` does.
³ The participation chart is a separate `chart modal` step, not part of the
   `modal` preset — a learner must know to add it.
⁴ Mode views are labelled `Mode-1`, `Mode-2`, … with no **classification**
   (translational X / Y, torsional, vertical).
⁵ The modal result does not show **which mass source** produced the periods.
⁶ The `modal` verb does not expose `eigen_solver`; the §9.2 solver table is a
   "what is happening" note, not a learner-facing control.
⁷ The participation factor Γₙ and effective mass / stiffness are computed in the
   RS / CSM paths but not shown in the modal summary view.
⁸ Turnkey helper for Route C only — `rayleigh_period` + `joint_load_force_vector`
   in `fea_toolkit.analysis.rayleigh`; Routes A (shear/cantilever) and B (code
   empirical) are still done by hand or in a short script.
