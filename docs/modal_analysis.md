---
title: "Modal Analysis Options"
description: "Modal analysis solver options, mode shape visualisation, and usage examples."
status: "complete"
tags: [analysis-type, modal, eigen, eigenvalue, solver]
category: [analysis-types]
related: [pushover_analysis.md, report_generation.md, storey_response.md]
---
# Modal Analysis Options

The method :meth:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder.run_modal_analysis`
solves the generalised eigenproblem **K φ = ω² M φ** (T = 2π/ω).  ``eigen_solver``
chooses the OpenSees eigen routine (table below).  The eigen problem is **always**
posed on the gravity-loaded tangent stiffness: the runner runs an unconditional
static self-weight probe (``_static_gravity_ok()``) before the eigen solve to fail
fast on a singular stiffness, and that probe retains the loaded state.
``gravity_prestep`` is an **intent-only** flag (§1) — it does not select between
loaded and unloaded stiffness.

| Value | Solver | Speed | Notes |
|---|---|---|---|
| ``"default"`` | ARPACK (implicitly restarted Lanczos) | Fast (~seconds) | Uses ARPACK's iterative Lanczos method. May fail with ``info=-9`` ("Starting vector is zero") when all DOFs are exactly zero. The builder automatically falls back to ``fullGenLapack``. |
| ``"genBandArpack"`` | ARPACK (generalised banded) | Fast (~seconds) | The same solver as ``"default"``: the ``"default"`` spelling omits the solver argument, which OpenSees resolves to ``-genBandArpack``. |
| ``"symmBandLapack"`` | Symmetric banded LAPACK | Fast | ❌ **Not suitable** — only solves standard eigenproblems (Aφ = λφ), not the generalised problem (Kφ = λMφ) needed for structural dynamics. Falls back to ARPACK → fullGenLapack. |
| ``"fullGenLapack"`` | LAPACK full eigenvalue solve | Very slow (~minutes–hours) | Computes **all** eigenvalues via LAPACK's dense solver. Robust but impractical for models with > 10 000 DOFs. Used as a fallback when ARPACK fails. |
``"ritz"`` is **not** an ``eigen_solver`` value, and neither is
``"gravity_prestep"`` (a former solver spelling).  "Ritz" names
**load-dependent Ritz vectors** — a separate modal basis (§1.2) that is planned
but not yet implemented (§7) — and the gravity pre-step is requested with the
``gravity_prestep=True`` argument, never by naming a solver.  Passing either
former alias now raises ``ValueError``.

## 1. The gravity pre-step, and load-dependent Ritz vectors

### 1.1 The gravity pre-step (``gravity_prestep``)

The eigen problem is posed on the **gravity-loaded** tangent stiffness: the
runner always runs a static self-weight solve first (a fail-fast singularity
probe — see below), and ``gravity_prestep`` records the *intent* to read the
P-Δ-softened periods:

- With a **``PDelta``** (or ``Corotational``) transformation, the gravity axial
  forces change the tangent stiffness, so the periods are **P-Δ-softened**
  (longer) — the meaningful use, for code-compliant modal analysis with P-Δ.
- With a **``Linear``** transformation the *geometric* stiffness is independent
  of the load, so for **elastic, load-independent** elements the step does **not**
  change the periods.  The caveat: a **nonlinear** material that yields under
  self-weight softens its tangent, and that softened tangent is what
  ``ops.eigen`` reads — so a `Linear`-transformation model with yielding members
  can still see changed periods, even without P-Δ.

For a `Linear`, **elastic** model the eigen *modes* — shapes as well as periods —
are therefore identical whether the preload runs or not: the preload only changes
the displacement state, which ``ops.eigen`` ignores, and it is **not** a
starting-vector nudge for ARPACK.  The number of genuine modes is likewise
unaffected (the stiffness is no more or less singular).

The runner *always* performs a static self-weight solve first as a fail-fast
singularity probe (a singular stiffness would make ARPACK loop forever); that
probe is what leaves the model gravity-loaded.  ``gravity_prestep`` therefore
records the *intent* rather than adding a second solve.  This step is **not**
load-dependent Ritz vectors — see §1.2.

### 1.2 Load-dependent Ritz vectors

OpenSees has **no** native Ritz solver — ``ops.eigen`` accepts only
``-genBandArpack`` / ``-symmBandLapack`` / ``-fullGenLapack``.  The former
``"ritz"`` *solver* spelling (removed) was never a Ritz method — it was a
misnomer for a gravity pre-step + ARPACK, now expressed as
``gravity_prestep=True``.  **"Ritz" is reserved for the genuine method below:**
true **load-dependent Ritz vectors** are built by repeatedly applying **K⁻¹M**
to a starting load vector (a Krylov sequence), so the basis is weighted by how
much the *load* excites each direction rather than by eigenvalue alone.

**The sequence.**  Starting from a spatial load **f = M r** (``r`` the rigid-body
influence vector — a unit translation in the shaking direction):

1. **v₁ = K⁻¹ f = K⁻¹(M r)** — the first Ritz vector: the static displacement
   under the mass-proportional load in direction ``r``.
2. Mass-orthonormalise (v₁ᵀ M v₁ = 1).
3. **v₂ = K⁻¹(M v₁)**, orthogonalised against v₁; then v₃ = K⁻¹(M v₂), …
4. Solve the small Rayleigh–Ritz eigenproblem of K restricted to the spanned
   subspace, giving Ritz periods and participation.

**The first-vector shortcut (already available).**  The first Ritz vector needs
no iteration — one static solve — and its Rayleigh quotient is the "first-Ritz"
estimate of the fundamental frequency in that direction:

- `fea_toolkit.analysis.rayleigh.mass_proportional_load(masses, direction)`
  builds **f = M r** (a unit mass-proportional load in ``direction``).
- `fea_toolkit.analysis.rayleigh.rayleigh_period(masses, displacements, forces)`
  computes **ω² = ΣF·δ / Σm δ²** from that solve.

So one static solve per direction gives f_x, f_y, f_z with no eigen solve:

```python
masses = builder.compute_seismic_masses()
for d in ("X", "Y", "Z"):
    F = mass_proportional_load(masses, d)           # f = M r
    # run a static solve under F -> displacements
    T = rayleigh_period(masses, displacements, F).period
```

The same shortcut extends to the **torsional** (rotational) mode, behind the
opt-in rotational mass — but the torsional load has **two parts**, one per mass
term in the quotient, and only the moment half is turnkey:
`mass_proportional_rotation_load(rotational_masses, axis)` builds the moment
half, a mass-proportional torque `M = I·ê_axis` from the members' intrinsic
rotary inertia — the ``element_rotational_inertia`` option (§4), which derives
each member's own rotary inertia gated by the MASS SOURCE ``Elements``
selection, unlike ``rotational_mass``, which applies authored joint inertia
from ``JOINT ADDED MASS ASSIGNMENTS`` gated by ``Masses``.  The other half is
the gyratory term, tangential forces on the translational masses about the
rotation centre (`F ∝ m·r`), which `rayleigh_period` captures through `masses`
and the tangential displacements a rigid rotation produces
(`Σ m·δ² = θ²·Σ m·r²`).  A pure torque is still a valid Rayleigh upper bound on
the **lowest** frequency — not the torsion-dominated one, since a torque *can*
couple a translational and torsional response (the rotation it induces carries
the tangential displacements of the off-axis masses) but need not — a torque can
also produce rotation without translation — and it is not the full
mass-proportional torsional load:

```python
builder.config["element_rotational_inertia"] = True   # member rotary inertia (see §4)
# (requires the MASS SOURCE to select Elements, else `rot` is {})
masses = builder.compute_seismic_masses()
rot = builder.node_rotational_masses                  # {node_id: (Ix, Iy, Iz)}
M = mass_proportional_rotation_load(rot, "RZ")        # moment half: torque ∝ I about Z

# Combine M with the gyratory half.  `mass_proportional_rotation_load` is the
# turnkey moment half only; the tangential gyratory forces (F ∝ m·r about Z,
# for a rigid rotation about the centre (cx, cy)) are built by hand and merged
# into the same six-component per-node vector.
cx = cy = 0.0
load = {}
for nid in set(masses) | set(M):
    n = builder.mesh_model.nodes[nid]
    m = masses.get(nid, 0.0)
    mx, my, mz = M.get(nid, (0.0, 0.0, 0.0, 0.0, 0.0, 0.0))[3:]
    load[nid] = (-m * (n.y - cy), m * (n.x - cx), 0.0, mx, my, mz)

# run a static solve under the assembled `load` -> displacements, then read the
# rotations (and tangential δ) it produced:
T_tors = rayleigh_period(masses, displacements, load, rotational_masses=rot).period
```

A moment force on a node with no rotational inertia still contributes its
``M·θ`` work to the numerator but adds nothing to the generalized mass, so the
estimate fails only when the generalized mass ``Σ m δ² + Σ I θ²`` over the
supplied displacement field is zero — not merely because mass or inertia exists
somewhere in the model.

**Choosing the load shape — it depends on the mode.**  The Rayleigh quotient is
**exact when the static displacement is proportional to the first mode
(δ ∝ φ₁)** — equivalently when the load is **F ∝ M φ₁** (mass times the first
mode, *not* **F ∝ φ₁** in general, since δ = K⁻¹ F):

- The first mode always grows from zero at the base to a maximum at the top, so
  the optimal load is *height-weighted* — a **triangular** (F ∝ m·h) pattern is
  a better generic guess than a **uniform** (F ∝ m) one.
- **Shear-dominated** structures have a nearly *linear* first mode, so
  triangular (F ∝ m·h) is a near-perfect match.
- **Flexural (cantilever)** structures have a more *curved* first mode (most of
  the deflection near the top), so the optimal load is *more* top-concentrated
  than triangular — F ∝ m·φ₁, roughly F ∝ m·h^p with p > 1.

The uniform (mass-proportional) load is still a valid Rayleigh upper bound and
is exactly the first-Ritz *starting vector* — but it is the **starting point** of
the Krylov sequence, not the best one-shot period estimate; the sequence
iterates precisely because F ∝ m ≠ φ₁.

### 1.3 Literature status and current standing

Load-dependent Ritz vectors are a well-established, mainstream method — an *available and,
for response-spectrum / time-history superposition, recommended* modal basis in SAP2000/ETABS,
whose automatically created modal case is the **eigenvector** solver — not a niche or
superseded one.  The algorithm is
Wilson–Yuan–Dickens (1982), *"Dynamic analysis by direct superposition of Ritz vectors"*
(doi:10.1002/eqe.4290100606): mass-orthogonal vectors generated by the K⁻¹M recurrence
of §1.2, with automatic inclusion of the static (missing-mass) response and a built-in
participation/error criterion.  It is a block-Krylov / Lanczos method in disguise —
Nour-Omid & Clough showed the Lanczos form is essentially identical with the static
displacement as the starting vector (see Gu, Ma & Hulbert 2000, *"Quasi-static Ritz vectors"*).

CSi promoted it for two reasons: fewer vectors per unit of participating mass (so a
response-spectrum / time-history run needs fewer modes) and no full eigen-solve (the
recurrence is just static solves).  The deeper reason CSi recommends it for those analyses
is that Ritz *automatically* supplies the missing-mass / static correction that eigen-analysis must add
separately.  Ritz vectors are also the reduced basis for Wilson's **Fast Nonlinear Analysis
(FNA)** — efficient for structures that are primarily linear-elastic with nonlinearity
lumped into a limited number of link/support elements; FNA does not handle geometric or
material nonlinearity in the frames, and needs Ritz vectors per load pattern *and* per link
DOF.

The method is "well-considered" in the sense that its limits are as well documented as its
strengths:

- **Load-specific and approximate.**  Ritz vectors are not eigenmodes; a mode orthogonal to
  every starting load is absent.  The canonical case is a torsional mode under X/Y/Z
  ground-acceleration vectors (see the torsional discussion in §1.2).
- **Frequencies are upper bounds** (a constrained solution): ω_Ritz ≥ ω_exact, so Ritz
  periods are *lower bounds*.  The lowest modes match the eigenmodes; higher Ritz vectors
  are load-weighted and can be less accurate (their dynamic contribution is usually small).
- **The result depends on the requested vector count** — the first *N* vectors of a short run
  need not equal the first *N* of a longer one (unlike eigenvectors).  Request a few more
  than needed.
- **Aimed at low-frequency response.**  Standard LDR degrades for high-frequency / banded and
  many-load problems; Leger's LWYD modification and Joo–Wilson–Leger (1989,
  doi:10.1002/eqe.4290180203) added cut-off / generation criteria to fix orthogonality loss,
  and Gu–Ma–Hulbert's quasi-static Ritz vectors (2000) extend the idea to higher frequencies.
- **Not for characterising the structure.**  For understanding and validating dynamic
  behaviour, eigenvectors are the right tool (CSI's own guidance draws the same split).

References: Wilson, Yuan & Dickens (1982) doi:10.1002/eqe.4290100606; Joo, Wilson & Leger
(1989) doi:10.1002/eqe.4290180203; Gu, Ma & Hulbert (2000) *"New load-dependent Ritz vector
method for structural dynamics analyses — quasi-static Ritz vectors"*; Wilson (2006) *"Load
Dependent Ritz Vector Algorithm and Error Analysis"* (edwilson.org); CSI Knowledge Base
*"Ritz vs. Eigen vectors"* and *"Fast Nonlinear Analysis (FNA)"*.

## 2. Built-in eigen solver options

OpenSees' ``eigen`` command accepts the following solver flags (per the official documentation at `<https://opensees.berkeley.edu/wiki/index.php?title=Eigen_Command>`_):

- ``-genBandArpack`` — generalised banded ARPACK (default, fast, recommended)
- ``-symmBandLapack`` — symmetric banded LAPACK (fast, but restricted to standard eigenproblems Aφ = λφ, not the generalised Kφ = λMφ needed for structural dynamics)
- ``-fullGenLapack`` — dense LAPACK (robust, very slow for large models)

No ``-load`` or Ritz-specific option exists in the standard distribution.

## 3. Usage

```python
# Standard ARPACK (default)
modal = builder.run_modal_analysis(num_modes=6, eigen_solver="default")

# Generalised banded ARPACK
modal = builder.run_modal_analysis(num_modes=6, eigen_solver="genBandArpack")

# Full LAPACK (robust, slow)
modal = builder.run_modal_analysis(num_modes=6, eigen_solver="fullGenLapack")

# ARPACK with gravity_prestep=True (intent-only; the probe already loaded the model)
modal = builder.run_modal_analysis(num_modes=6, eigen_solver="default", gravity_prestep=True)

# Symmetric banded LAPACK (standard eigenproblem only — not recommended)
modal = builder.run_modal_analysis(num_modes=6, eigen_solver="symmBandLapack")
```

## 4. Mass source and g

The modal masses come from the model's MASS SOURCE (element self-weight plus
load-pattern mass), computed by
:meth:`~fea_toolkit.opensees._runner_static.AnalysisBuilder.compute_seismic_masses`
— which derives gravitational acceleration from the model's units via
:func:`~fea_toolkit.utils.g_from_units` (never a hardcoded 9.81).
`run_modal_analysis` calls `compute_seismic_masses` automatically when no nodal
mass is present, so there is no ``g`` parameter to pass.

Rotational inertia is **opt-in**.  By default the lumped seismic mass is
translational only (``ops.mass(node, m, m, m, 0, 0, 0)``), so the three
rotational diagonal terms carry **no direct nodal rotary inertia** — a
torsional mode's inertia then comes entirely from the *gyratory* term, the
``Σ m·r²`` polar moment of the translational masses about the rotation axis,
which the off-axis translational masses already provide.  Setting
``config["rotational_mass"] = True`` applies the parsed joint mass moments of
inertia (SAP2000's ``JOINT ADDED MASS ASSIGNMENTS`` ``MMI1/2/3`` columns) as
the three rotational diagonal terms — but only when the MASS SOURCE selects
``Masses`` — and ``config["element_rotational_inertia"] = True`` derives each
member's own rotary inertia (``ρ·L·(I22 + I33, I22, I33)`` — the polar moment
about the member's own axis plus the two bending inertias — scaled by the
section's ``MMod``) from its self-mass,
gated by the ``Elements`` selection — ``ops.mass(node, m, m, m, Ix, Iy, Iz)`` —
refining the torsional period beyond the gyratory term alone.  Inertia authored
in a non-``Global`` ``CoordSys`` is skipped with a warning, and an inclined
member's off-diagonal product-of-inertia terms are dropped (a single summary
warning): OpenSees ``mass`` is diagonal-only.

## 5. Over‑requesting modes

Asking for more modes than the model has free DOFs is safe.  ``ops.eigen(N)``
pads the result with an uninitialised sentinel (``DBL_MAX``, and OpenSees
itself warns ``mode <k> is out of range``); ``run_modal_analysis()`` filters
both non‑positive eigenvalues and those sentinels, so ``periods`` /
``eigenvalues`` contain only genuine modes and their length may be **less
than** the requested ``num_modes``.

Always derive downstream mode counts from the returned lists rather than the
requested value:

```python
modal = builder.run_modal_analysis(num_modes=12)   # may converge only 3
n_modes = len(modal["periods"])                     # ← use this
```

The sentinels matter beyond bookkeeping: their derived ω (≈1e154) overflows
the CQC correlation denominator, so passing them into a response‑spectrum
combination raises ``OverflowError: (34, 'Result too large')``.


## 6. Mode shape visualisation

Mode shapes can be viewed interactively or saved as GIFs using the
``project_b_linear.py`` workflow script:

```bash
# Interactive PyVista window (runs modal analysis, fast if model cache exists)
python3 local/project_b_linear.py --cache --shapes --animate --mode-index 4

# Same, but cycle through all 32 modes (no --mode-index)
python3 local/project_b_linear.py --cache --shapes --animate

# Load from previously cached results (no analysis) — interactive window
python3 local/project_b_linear.py --from-cache --mode-index 4

# Save animated GIFs from cache (no analysis, no window)
python3 local/project_b_linear.py --from-cache --gif --mode-index 4
```

The mode index is **0‑based** (``--mode-index 4`` displays the 5th mode).

Requirements:
- ``pyvista`` — ``pip install pyvista`` (for interactive viewing)
- ``imageio`` — ``pip install imageio`` (for GIF export)

### 6.1 Usage from code

```python
# After running modal analysis with extract_shapes=True
shapes = builder.extract_mode_shapes(num_modes)

from fea_toolkit.plotting import mass_participation_ratios, plot_mode_animation

# Animate mode 4 (0‑based) interactively.  The period and the six-DOF mass
# participation are read from OpenSees's modalProperties() output.
plot_mode_animation(
    builder, shapes, mode=4,
    scale=5.0, animate=True,
    periods=modal_result["periods"],
    participation=mass_participation_ratios(modal_result["modal_props"]),
)

# Static (non‑animated) display with section‑coloured shells
plot_mode_animation(
    builder, shapes, mode=4,
    scale=5.0, animate=False, periods=modal_result["periods"],
)
```

From the command line (modes are **1‑based**, so ``--mode 1`` is the first mode):

```bash
python examples/view_model.py results.npz --result modal --mode 1
```

**Choosing the input: archive vs model file**

| Input | What happens | Participation rows shown |
|---|---|---|
| ``results.npz`` | Reads the archived ``modal/*`` block — no solver run | Whatever the archive holds.  Archives written before ``modal/{rx,ry,rz}_ratio`` existed show the **X/Y/Z row only** |
| ``model.s2k`` | Parses the SAP2000 model and runs the modal analysis **live**, so ``ops.modalProperties()`` is called in-process | **Always all six DOF** |

So to see the full six-DOF annotation for a model whose archive predates
the rotational keys, view the model file instead of the archive:

```bash
python examples/view_model.py model.s2k --result modal --mode 1
```

Add ``--num-modes N`` when the mode number you want exceeds the default of 12.
This costs one modal solve (seconds on a ~750-node model), whereas the archive
path is instant.

**On-plot annotation — period and six-DOF mass participation**

The title shows the mode number and its natural period, and a second text block
lists the six mass-participation ratios as percentages:

```
Mode 1    T = 0.3552 s                      Mass participation (%):
                                              X   0.03%    Y  25.30%    Z   0.00%
                                             RX   1.50%   RY   3.50%   RZ   5.50%
```

Both values come **straight from OpenSees**.  ``run_modal_analysis()`` stores the
``ops.modalProperties("-return", "-unorm")`` dict as ``modal_result["modal_props"]``,
and ``mass_participation_ratios()`` reads the six ``partiMassRatiosMX/MY/MZ`` and
``partiMassRatiosRMX/RMY/RMZ`` entries from it — the toolkit never recomputes
participation factors or effective modal masses.

For an NPZ source the same values are read from the archive, where
``npz_writer`` stored them verbatim as ``modal/{mx,my,mz,rx,ry,rz}_ratio`` (see
``docs/results_schema.md``).  Archives written before the rotational keys
existed omit ``modal/{rx,ry,rz}_ratio``; those DOFs are then shown as ``--``
rather than a misleading ``0.00%``.

**Amplitude and `scale`**

``scale`` is the mode-shape exaggeration expressed as a **percentage of the
model's largest bounding-box dimension** (default ``5`` = 5%).

The shape is normalised to unit peak before scaling, and that normalisation is
essential.  ``ops.nodeEigenvector`` returns *mass-normalised* eigenvectors
(:math:`\phi^T M \phi = 1`), so their components are **not displacements** —
the magnitude depends on the modal mass, and a local mode with a small modal
mass has far larger components than a global sway mode.  Scaling the raw
components by a fixed factor therefore looks reasonable for the global modes
and explodes for the local ones.  On the benchmark model, for example,
the peak component is 0.23 for modes 1–3 but 4.50 for mode 4 — a ~20× spread —
so a fixed factor of 30 displayed a **135 m** peak displacement on a 78 m
model.  After normalisation every mode shows the same peak (5% of span
= 3.9 m).

This is the same convention the Rhino deformed overlay uses — see
``fea_toolkit.rhino.results``, which auto-scales to 5% of the model span.

**Animation and rendering**

``_add_animation_timer`` registers a repeating timer and returns whether
PyVista's own timer took it.  PyVista's ``Timer`` calls ``Render()`` after
every tick, so on that path the callback must not render.  The low-level VTK
fallback observer never renders, so ``plot_mode_animation`` calls
``plotter.render()`` itself only on that path — otherwise the mesh geometry is
updated in memory but never repainted, and the animation appears frozen until
the user clicks or drags in the window.

The timer keyword is ``duration`` (not ``interval``), and the callback is
passed a single ``step`` argument — see the verified upstream contract and
the history of this bug in ``docs/dev_notes.md`` → *PyVista animation timer*.

The ``project_b_linear.py`` pipeline also supports a ``--solver`` flag for
selecting the eigenvalue solver used during modal analysis:

```bash
python3 local/project_b_linear.py --cache --shapes --animate --solver fullGenLapack
```

## 7. Implementing the full Ritz method — plan

OpenSees has no native Ritz solver, so the full Krylov sequence of §1.2 must be
built from static solves.  Most primitives already exist (the static solver, the
mass-proportional load, and the Rayleigh quotient); one small arbitrary-load
entry point is missing; the plan is:

1. **`analysis/ritz.py`** — a new `run_ritz_analysis(mesh_model, directions=("X","Y","Z"), n_vectors=…)`
   returning Ritz periods, frequencies and participation (like `run_modal_analysis`),
   delegating to the two-stage pipeline (a verb stays a thin wrapper).
2. **The K⁻¹M application** — add a small `_apply_nodal_force_pattern(forces)`
   primitive (a `Plain` pattern over a `Linear` time-series, one `ops.load` per
   node — the plumbing already used throughout `_loads.py`) that poses an
   arbitrary per-node force vector; the current static runner is driven by the
   model's load patterns and exposes no such entry point.  Apply
   `mass_proportional_load` (f = M r) for the first vector, read the
   displacements, form the next load as `M v_k`, and solve again — no
   reimplementation of the solver, only this new load entry point.
3. **Mass-orthonormalisation** — a Gram–Schmidt pass over `masses` (or NumPy).
4. **Rayleigh–Ritz reduction** — form the reduced matrices in the **raw** basis
   `V_raw = [v₁ … v_n]`, where the recurrence `K v_j = M v_{j-1}` (with `v₀ := r`) is
   valid, so the reduced stiffness needs no K assembly:
   `M_raw = V_rawᵀ M V_raw` (diagonal lumped mass) and
   `K_raw[i,j] = v_iᵀ M · pred(v_j)` — where ``pred(v_j)`` is the **same-chain**
   predecessor: the chain's own starting vector ``r_d`` for the *first* vector of each
   direction's chain, and the preceding raw vector of that same chain thereafter.  A
   global ``v_{j-1}`` is wrong when ``V_raw`` concatenates the X/Y/Z chains, because
   ``M v_{j-1} = K v_j`` holds only within a chain — the head of a chain has predecessor
   ``r_d``, not the tail of the previous chain.
   Then mass-orthonormalise with a Gram–Schmidt pass — `Ṽ = V_raw C`, with `C` the
   orthonormalisation coefficients — and **transform** both reduced matrices with the
   same coefficients: `M_r = Cᵀ M_raw C`, `K_r = Cᵀ K_raw C`.  Do not apply the
   raw-vector recurrence directly to the orthonormal basis (it does not hold there).
   Solve the small symmetric-definite generalised eigenproblem with **NumPy only** —
   Cholesky-factor `M_r = L Lᵀ`, then `numpy.linalg.eigh` on `L⁻¹ K_r L⁻ᵀ` (no
   `scipy`, which is not a dependency).
5. **A `ritz` verb + `STEP_SPECS` entry**, a GUI preset, and results fan-out
   (periods + participation, mirroring `show_modal_result`).
6. **Validation** — assert the Ritz periods converge to the `run_modal_analysis`
   eigen periods as `n_vectors` grows (benchmark shear building + a
   flexural/cantilever model), and assert the two load-dependence properties of
   §1.3: a mode orthogonal to all starting loads is absent (a torsional mode
   under X/Y/Z ground-acceleration vectors), and Ritz frequencies are upper
   bounds on the eigen frequencies.

Open items: which directions to sweep by default, whether to expose the load
shape (uniform vs triangular vs modal) as a parameter, and how the orthogonalised
vectors map to mode-shape display.
