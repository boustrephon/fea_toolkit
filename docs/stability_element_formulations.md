---
title: "Second-order element formulations — stability functions vs fibre/interpolation"
description: "Design note: PEFE / MASTAN2 stability functions vs OpenSees in-basic-system elements — lineage, efficiency, accuracy, parallelisation, and the modelling-simplicity-vs-accuracy trade-off."
status: "draft"
tags: [planning, stability, steel, analysis, elements, modelling]
category: [planning]
---

# Second-order element formulations

## 1. The two approaches

Any beam-column element that must carry axial force through bending has two
jobs: represent the **load/moment diagram**, and represent the **P-δ
amplification** (axial force acting through the member's own bow).  Two
formulation families split these jobs differently.

**Stability functions (MASTAN2 / Livesley).**  The stiffness coefficients are
the **closed-form solution** of the beam-column equation
`EI v'''' + P v'' = 0`, expressed through the `s`/`φ` functions of
`μ = √(P/EI)`.  P-δ is therefore baked *exactly* into the stiffness matrix.
One element per member is exact (within beam-column theory).

**PEP (Chan & Zhou).**  A polynomial-interpolation element, **not** a
closed-form stability-function element: a higher-order (fifth-order)
polynomial for the transverse displacement — whose curvature is a cubic —
with equilibrium imposed at **midspan**, so the *load/moment diagram* is
represented **pointwise** ("pointwise equilibrating").  Its one-element P-δ
response is therefore *improved* over a plain Hermitian element, not the
exact one-element response a stability-function stiffness gives.

**OpenSees in-basic-system (fibre / interpolation).**  The geometric
nonlinearity lives *inside* the element, but by numerically interpolating the
deflection rather than using a closed form: `dispBeamColumnNL` (Green–Lagrange,
moderate rotations), `forceBeamColumnCBDI` (Lagrange polynomials through the
curvature at integration points; Neuenhofer & Filippou 1998),
`mixedBeamColumn -geomNonlinear` (strong equilibrium + a displacement shape
function; Alemdar & White 2005), and `ElasticTimoshenkoBeam -geomNonlinear`.
These capture P-δ in one element per member, but approximately — converging
with integration points.  (The transformation-based `Linear`/`PDelta`/
`Corotational` family is separate: the element is geometrically linear and the
transformation adds the geometric stiffness; `PDelta` captures only the chord
P-Δ, not P-δ.)

## 2. Lineage — a common root, two branches

Neither PEFE nor MASTAN2 derives from the other; both descend from the
**classical beam-column stability-function theory**:

- **Timoshenko & Gere**, *Theory of Elastic Stability* (1961) — the exact
  solution of the beam-column equation.
- **Livesley & Chandler**, "Stability Functions for Structural Frameworks"
  (1956), and **Livesley**, *Matrix Methods of Structural Analysis* (1964/1975)
  — the `φ`/`s`/`c` auxiliary functions.
- **Horne & Merchant**, *The Stability of Frames* (1965).

From that root:

- **MASTAN2 → the American "Matrix Structural Analysis" school.**  Its own
  documentation states the routines are "based on … *Matrix Structural
  Analysis*, 2nd ed., by McGuire, Gallagher, and Ziemian."  It uses the
  Livesley stability functions essentially "straight."
- **PEFE → Chan's Hong Kong "advanced analysis" school.**  Chan & Zhou start
  from the stability functions but implement a **polynomial** element — the
  pointwise-equilibrating polynomial (equilibrium imposed at midspan) plus the
  "curved" imperfect-member element — so its one-element response is improved
  but not the exact stability-function result.

Later work has cross-pollinated (e.g. Liew et al. combine "stability functions,
Hermitian functions and PEP functions"; MASTAN2's current author list includes
Siwei Liu of HK PolyU), but the origins are independent.

## 3. Efficiency and accuracy

| | Stability functions (MASTAN2 / Livesley) — exact; PEP — improved | OpenSees in-basic-system (fibre) |
|---|---|---|
| Elastic P-δ accuracy | **Exact**, one element/member for the closed-form stability functions (PEP: polynomial, equilibrium at midspan — improved, not exact) | Approximate, converges w/ integration points |
| Inelastic accuracy | Approximate (plastic hinges) | **Better** (distributed fibre plasticity) |
| Efficiency (elastic) | **Highest** (closed form, 1 elem/member) | Lower (numerical integration, more points) |
| Efficiency (inelastic) | Good (hinge) | Heavier (fibre + many points) |

For **second-order elastic direct analysis** (DAM, HK CoP 2011 method (4)) the
stability-function approach is **both more efficient and more accurate** — which
is why NIDA is the reference tool for that job.  Its "exactness" is conditional
on a prismatic, initially-straight, elastic member under (for the amplification)
constant axial force.  OpenSees' fibre elements become the better choice for
**distributed material nonlinearity** (HK method (5), pushover/seismic), where
fibre sections are more physically faithful than lumped hinges.

## 4. Parallelisation

- **Element assembly is embarrassingly parallel in both** — each element's
  stiffness is independent.  The difference is *how much work and how much
  state* per element:
  - **Stability functions**: closed-form stiffness and **no internal state**
    (elastic), or a handful of hinge parameters (plastic-hinge).  Almost nothing
    to communicate, so the assembly parallelises trivially.
  - **Fibre (OpenSees)**: distributed state at every integration point (fibre
    stresses/strains) that must persist across load steps and be communicated in
    an MPI setting — more bookkeeping.
- **The real bottleneck is the global solve.**  For large frames the cost is the
  sparse `K x = b` factorisation, superlinear in the number of DOFs.  Here
  **system size dominates**, and stability functions win **only where** the
  alternative fibre model needs more mesh subdivisions (more nodes): with
  identical connectivity and nodal DOFs, an internally geometrically nonlinear
  element and a fibre model have the same global equation count.
- **Available parallel codes:** OpenSees ships MPI / large-sparse-solver builds
  (`OpenSeesMP` / `OpenSeesSP`, with `partition` domain decomposition) — a
  natural fit for the fibre formulation's heavy per-element work.  MASTAN2 is a
  single-process MATLAB teaching/research code; NIDA is commercial and its speed
  comes from the *small system*, not from explicit MPI.  The toolkit currently
  drives the serial `openseespy` binding, so parallelisation is a future
  concern, not a current one.

**Conclusion:** for very large elastic second-order frames the
stability-function approach scales better **only where the alternative needs
more mesh subdivisions** (a smaller system).  With identical connectivity and
nodal DOFs, the internally geometrically nonlinear and fibre models share the
same global equation count — fibre integration adds internal computation and
state, not global nodal equations — while the fibre approach parallelises the
per-element computation better but pays for it with distributed state.

## 5. Modelling simplicity vs accuracy

The pull towards simple (linear, approximated) models is real and legitimate:
**speed** (linear systems are small and solve once), **comprehensibility**
(superposition — you can "see" the load path), and
**interpolation/extrapolation** (linear response scales linearly, so parametric
studies and rules of thumb work).  The cost is accuracy for *specific* problems
— and the specific problems here are exactly the second-order/buckling ones: a
first-order model is not merely "slightly less accurate" near instability, it is
*silently and systematically wrong* (it cannot represent the `N·v`
amplification, so it understates moments by a factor that grows without bound as
the load approaches the elastic critical load).

The counter-argument — that nonlinear accuracy is hostage to input accuracy,
and small input variations produce large nonlinear swings — is true, but it cuts
differently than it appears:

1. **The sensitivity is a property of the physics, not of the model.**  Buckling,
   yielding and collapse are *near-criticality* phenomena; their sensitivity to
   imperfections is real.  A linear model is "insensitive" only because it is
   *blind to the phenomenon*, not because the structure is insensitive.  "Less
   sensitive" therefore ≠ "more trustworthy" — it is "less sensitive because it
   cannot see the instability."
2. **The codes exist precisely to bound that sensitivity.**  DAM (AISC 360)
   and HK CoP method (4) do not ask the engineer to *guess* imperfections —
   they *prescribe* them (AISC: notional loads `0.002αY_i`, `τ_b` stiffness
   reduction; HK: its notional loads §2.5.8 and imperfections §§6.4.2–6.4.3,
   with the Table 6.1 initial bow — `L/500` for a buckling-curve-a member).
   The analysis is still nonlinear, but its
   inputs are **codified,
   not free parameters**, which turns "small input variation → large output
   variation" into "a fixed, code-specified worst case."
3. **The advantage of the complex model is relocated, not eliminated.**  Its
   value is not "more accurate in general" — it is the *only* thing that can
   answer the questions a linear model cannot (collapse load, buckling mode,
   plastic redistribution).  Where those questions are asked, the simple model is
   not "less accurate," it is *silent* — and the engineer's job is to *envelope*
   the sensitivity (run lower/upper-bound inputs, report the range), not to
   retreat to a model that cannot see the effect.

So input sensitivity does **not** eliminate the advantage of nonlinear models —
it *disciplines* them.  It pushes practice towards a **two-tier, fit-for-purpose**
structure, which is exactly what the toolkit already embodies:

1. **Tier 1 — linear first-order as the workhorse.**  `member_force_at_t` (exact
   statics), the story θ and the member `B1` amplification.  Fast,
   comprehensible, interpolatable — and honest about being a first-order
   estimate.
2. **Tier 2 — nonlinear as the verification, gated by Tier 1.**  Run the P-Δ-δ
   (or advanced) analysis *only when* θ / `B1` says **second-order (geometric)
   effects** matter, with code-specified imperfections and enveloped inputs;
   **material** nonlinearity (yielding, plastic redistribution) is triggered
   independently by strength demand/capacity, deformation demands and the
   analysis objective.

This is the same philosophy the codes use (θ ≤ 0.10 negligible; P-Δ effects
considered for θ > 0.10 through θ_max; θ > θ_max requires redesign),
and it is how you keep the *comprehensibility and interpolation* benefits of
linear analysis **and** the *phenomenon-capturing* power of nonlinear analysis —
without pretending that a more complex model is automatically "more true."  A
good model is not the most complex one; it is the **simplest one that captures
the governing phenomenon, with codified (not free) inputs and enveloped (not
ignored) sensitivity.**

## References

- Timoshenko, S.P. & Gere, J.M. (1961). *Theory of Elastic Stability*. McGraw-Hill.
- Livesley, R.K. & Chandler, D.B. (1956). "Stability Functions for Structural Frameworks." *Engineering*, 181.
- Livesley, R.K. (1964/1975). *Matrix Methods of Structural Analysis*. Pergamon Press.
- Horne, M.R. & Merchant, W. (1965). *The Stability of Frames*. Pergamon Press.
- McGuire, W., Gallagher, R.H. & Ziemian, R.D. (2014). *Matrix Structural Analysis*, 2nd ed.
- Chan, S.L. & Zhou, Z.H. (1994/1995). "Pointwise equilibrating polynomial element for nonlinear analysis of frames." *J. Struct. Eng.*, ASCE.
- Neuenhofer, A. & Filippou, F.C. (1998). "Geometrically nonlinear flexibility-based frame finite element." *J. Struct. Eng.*, ASCE (the CBDI element).
- Alemdar, B.N. & White, D.W. (2005). "Displacement, flexibility, and mixed beam-column finite element formulations for distributed plasticity analysis." *J. Struct. Eng.*, ASCE.
- Denavit, M.D. & Hajjar, J.F. (2013). *Description of geometric nonlinearity for beam-column analysis in OpenSees.* Report NEU-CEE-2013-02.
- Thai, H.-T. (2012). "Advanced Analysis of Space Steel Frames." In *Nonlinearity, Bifurcation and Chaos* (IntechOpen).
- Chan, S.L. (2015). *Second-Order Direct Analysis by NIDA.* HKISC note.
- Ziemian, R.D. *MASTAN2* (mastan2.com).
- Hong Kong Buildings Department (2023). *Code of Practice for the Structural Use of Steel 2011*.


