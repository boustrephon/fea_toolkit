---
title: "PyNite backend"
description: "Design note for the optional PyNiteFEA backend — an independent, MIT-licensed verification solver for the linear (static/modal) tier, built over the frozen MeshModel."
status: "partial"
tags: [analysis-type, solver, pynite, verification, cross-validation, static, modal]
category: [analysis-types]
related: [modal_analysis.md, results_schema.md, workflow.md, philosophy.md]
---
# PyNite backend — design note

> **Status: ⚠️ Partial** — the `PyniteBuilder` maps frames, 4-node quads (shells)
> and nodal springs; the static/modal runners, the `run_static`/`modal` verb
> `backend` parameter and the GUI "Solver engine" selector are landed.  RS
> post-processing is still the deferred slice, and the backend refuses (and the
> GUI greys out) any model it cannot faithfully represent — see §6.

## 1. What this is, and why

[`PyNiteFEA`](https://github.com/JWock82/Pynite) (import `Pynite`) is a pure-Python,
**MIT-licensed** 3-D elastic finite-element library.  This backend maps a frozen
:class:`~fea_toolkit.model.mesh_model.MeshModel` onto a PyNite `FEModel3D` and solves it
as an **independent verification** of the OpenSees results — a second, separately-written
solver (different element formulations and model assembly) that must agree on
displacements, reactions, modal periods and (later) response-spectrum base shear.

The headline value is **cross-validation / QA**, not speed or feature breadth:

- **Independent implementation.** Agreement between OpenSees and PyNite on the same
  frozen topology is genuine evidence (the two codebases share no formulation code), and
  it catches axis-convention, unit and mass-model bugs that neither finds alone.
- **Redistributable linear tier.** PyNite is pip-installable, pure Python and MIT, so it
  removes OpenSeesPy's licence/install friction for *linear* static and modal work — a
  practical on-ramp before someone installs OpenSeesPy for the nonlinear tier.
  Response-spectrum analysis is still an OpenSees workflow: it builds an OpenSees
  domain and recomputes the modes there, accepting a PyNite modal result only as the
  period source.

PyNite is **complementary, not a replacement**: it is elastic (frames, plates/quads,
springs, shear walls) with no fiber sections, hinges, rigid links, panel zones or rigid
diaphragms.  The nonlinear tier (pushover / NLTHA / IDA) stays OpenSees-only.

## 2. The architecture seam

The integration follows the same two-stage contract as the OpenSees path (`.clinerules`
§3.1/§3.2): the **Preprocessor** (`SAPModelData → MeshModel`) stays the single meshing
stage, and the PyNite builder is a **one-way** `MeshModel → FEModel3D`, using PyNite's
*primitive* elements only.

- **Do not re-mesh.** PyNite's *parametric meshers* (`ShearWall`,
  `add_rectangle_mesh`, …) would create a second source of truth for topology, so they are
  not used.  PyNite's `add_member` does construct a `PhysMember` — the builder inserts a
  frozen `PhysMember` subclass whose `descritize()` always emits a single sub-member, so an
  intermediate node can never silently re-wire the frozen connectivity.  The frozen
  `MeshModel` is consumed as-is.
- **Primitive elements only.** Each active `FrameElement` → one `add_member`; each
  active 4-node `AreaElement` → one `add_quad`; each resolved `NodalSpring` →
  one `def_support_spring` per non-zero DOF; supports → `def_support`; releases →
  `def_releases`; loads → `add_node_load` / `add_member_dist_load` (frame self-weight is
  emitted as a full-span `self_weight=True` member dist load).
- **`[pynite]` optional extra**, guarded import (PyNite requires Python ≥ 3.11 and
  `numpy ≥ 2.4` — above the core 3.9 / 2.0 floors).
- **The reverse direction — an importer.**  `pynite/importer.py` maps a PyNite
  `FEModel3D` *back* into a `MeshModel` — reversing the mappings `PyniteBuilder`
  supports, not an exact inverse — so a PyNite user can author in PyNite and then
  view / cross-validate / analyse in fea_toolkit.  PyNite sections carry no shape
  or dimensions, so restoring the original profile requires explicit
  `section_shapes` data: `import_femodel3d(..., section_shapes={...})` supplies
  them — a `str` names the
  shape (`"I/Wide Flange"`), or a `dict` also gives the dimensions
  (`{"shape": "I/Wide Flange", "depth": 0.3, "bf": 0.2, "tf": 0.02, "tw":
  0.01}`) — so the viewer draws the true profile — and `"override": True`
  recomputes `A/I/J/S/Z` from those dimensions.  Omitted sections default to
  `"General"` (back-calculated display box).  PyNite quads and rectangular
  plates (which carry no section name, only thickness + material) are imported
  as 4-node shell areas with a synthesized `ShellSection`, its material
  recovered from the material name the builder records on the quad (see
  "Material identity" below), else matched from the element's copied `E`/`nu`.
  Because a *stock* PyNite element copies only `E`/`nu` (not the material name
  or its weight density `rho`), two materials that share `E`/`nu` but differ in
  density are ambiguous on import — pass `shell_materials` (keyed by element
  name, or by the `(E, nu)` pair to pin every shell of that stiffness) to pin
  the right one, otherwise the importer warns and assumes the first match.
- **Backend seam.**  `analysis.run_modal_analysis(..., backend="pynite")`
  dispatches to `run_modal_pynite` (lumped frame self-mass, derived from the
  authored area × MMod) with
  the same `AnalysisResult` contract, so a caller can switch solver without
  changing the result shape — but the payloads are not interchangeable: both
  backends share the outer result type, while the PyNite result omits
  `modal_props` and `nodal_masses` from `data["modal"]`.  At the workflow/GUI
  level the `modal` verb exposes
  a `backend` parameter (`"auto"` | `"opensees"` | `"pynite"`; default
  `"auto"`), resolved by `pynite.resolve_backend()` — `"auto"` prefers OpenSees
  and falls back to PyNite, so the GUI's *Analysis ▸ Modal* preset runs PyNite
  automatically when OpenSees is absent.  The `run_static` verb gained the same
  `backend` parameter (landed 2026-12): `"pynite"` / the `"auto"` fallback
  dispatch to `run_static_pynite_cases`, which solves **per case** (one combo
  per case, a single `analyze_linear`) and returns the *same* result contract as
  `run_case_set` — per-case `nodal_displacements` + `element_forces` for the
  archive, and per-case applied/summed summaries for the load/reaction table —
  so `combine` and `load_verification` work unchanged on the PyNite path.  RS
  stays a post-process over modal results (no separate RS backend).

### Material identity in PyNite — frames vs shells

PyNite stores materials as named `Material` objects (`E`, `G`, `nu`, `rho`,
`fy`) in `model.materials`, but its elements reference them inconsistently:

- **Frames** (`Member3D`) keep `self.material = model.materials[name]` — a
  reference to the shared material — so every member carries the full material
  identity, including its weight density `rho`.
- **Shells** (`Quad3D` / `Plate3D`) copy only two scalars —
  `self.E = material.E` and `self.nu = material.nu` — and drop the material name
  (and with it `rho`, `G`, `fy`).

That asymmetry has two consequences:

- **Shells are stiffness-only and massless.** PyNite's global mass matrix walks
  only `members` (consistent mass) and `nodes` (translational mass);
  `Quad3D`/`Plate3D` have no mass method and no `rho`.  PyNite likewise has no
  shell self-weight — `add_member_self_weight` handles frames only
  (`w = factor·rho·A`).  Shell weight must therefore be supplied as *nodal*
  loads: `PyniteBuilder` does exactly that for static self-weight
  (`net_area × thickness × unit_weight × factor`, split across the corner
  nodes), and for modal mass shells need lumped nodal mass (PyNite computes no
  consistent shell mass).
- **The importer cannot recover a shell's material identity from a *stock*
  PyNite model.** Because a stock shell records only `E`/`nu`,
  `import_femodel3d` matches those against `model.materials`; that match is
  ambiguous when several materials share `E`/`nu` but differ in density, which
  is what `shell_materials={...}` exists to resolve (see the importer bullet
  above).  *Our own* round-trip is lossless: `PyniteBuilder` records the
  material name on each quad it creates (`quad.material_name`), and the
  importer reads that back before falling back to `E`/`nu` matching.

## 3. Coordinate convention: PyNite is Y-up

PyNite's default is **Y-vertical**: its `Member3D.T()` treats a member with constant X/Z
as "vertical" (along Y), a member with constant Y as "horizontal", and orients the strong
axis in the global **XZ** plane with local **y** = up.  fea_toolkit (and SAP2000) is
**Z-up**.  Feeding a Z-up model in raw would mis-classify a column as horizontal and swap
the strong/weak axes.

The builder therefore applies a **rigid rotation of −90° about the global X axis**:

```
to_pynite   (x, y, z) -> (x,  z, -y)     # Z-up -> Y-up (right-handed)
from_pynite (X, Y, Z) -> (X, -Z,  Y)     # inverse
```

Applied to node coordinates and to global force/moment vectors, and reversed when reading
displacements, reactions and nodal loads back.  The transform is a **proper rotation**, so
handedness (and therefore every cross-product / roll-angle sign in both solvers) is
preserved.

Consequences that the mapping below relies on:

- Member **roll angle** (`FrameElement.angle`, degrees about the member axis) is intrinsic —
  but PyNite's *default* local basis and CSI's differ by an orientation-dependent roll
  (their vertical / horizontal / general branches are not the same), so the builder passes
  `rotation = angle + delta`, where `delta` is that roll (see §5).  After this offset the
  two local frames align.
- Member-local axes are aligned by the offset above: PyNite local `x,y,z` ↔ SAP local
  `1,2,3`, so member-local force vectors map **1:1 with no sign flip** — for exactly
  vertical, near-vertical and horizontal members alike.
- Section moments of inertia map `I22 → Iy` (weak) and `I33 → Iz` (strong) — the same
  convention as OpenSees's `elasticSection(E, A, Iz, Iy, G, J)`.
- Self-weight is applied per load pattern — frames with a per-member distributed load at
  `−factor × unit_weight × A × WMod` (the *authored* area, matching OpenSees), and shells
  by distributing `net_area × thickness × unit_weight × factor` to their corner nodes
  (PyNite's `add_member_self_weight` ignores quads).  SAP self-weight is +down = −Z, which
  is −Y in PyNite.

## 4. Mapping reference

| fea_toolkit | PyNite | Notes |
|---|---|---|
| `Node(x,y,z)` | `add_node(id, x, z, -y)` | node **id** string is the PyNite name |
| `Restraint.dofs` (U1..R3) | `def_support(..., DX,DY,DZ,RX,RY,RZ)` | DY←U3, DZ←U2, RY←R3, RZ←R2 under the transform |
| `Material.E_mod` | `add_material(E)` | already model units (`apply_material_defaults`) |
| `Material.shear_modulus()` | `add_material(G)` | derives `G = E/2(1+ν)` when unset |
| `Material.nu` | `add_material(nu)` | |
| `Material.unit_weight` | `add_material(rho)` | PyNite `rho` is **weight density**, not mass |
| `Material.Fy` | `add_material(fy=…)` | unused by elastic analysis; carried for provenance |
| `Section.A / I22 / I33 / J` | `add_section(A, Iy=I22, Iz=I33, J)` | stiffness modifiers `AMod`/`I2Mod`/`I3Mod`/`JMod` folded in (see the modifier shortcut below) |
| `FrameElement` (active) | `add_member(id, i, j, mat, sec, rotation=angle+delta)` | inactive parents skipped; `delta` aligns the local bases (see §3) |
| `FrameRelease` | `def_releases(...)` | released DOF flag → `True` |
| `JointLoad` | `add_node_load('FX'/'FY'/'FZ'/'MX'…)` | 6-vector transformed, emitted per non-zero comp |
| `FrameDistributedLoad` (Force) | `add_member_dist_load(dir, w1, w2, dist_a, dist_b, case)` | see direction table below |
| `LoadPattern.self_weight_factor` | per-member dist load `(−factor·unit_weight·A·WMod)` + per-shell corner-node loads | frames and shells |
| `LoadCombination` (Linear Add) | `add_load_combo(name, {pattern: factor})` | static-case refs expand to their patterns; non-linear combos skipped with a warning |

Distributed-load direction mapping (the +value convention is preserved):

| fea_toolkit direction | PyNite direction | intensity |
|---|---|---|
| `X` | `FX` | `w` |
| `Y` | `FZ` | `-w` |
| `Z` | `FY` | `w` |
| `Gravity` | `FY` | `-w` |
| `LocalX` / `LocalY` / `LocalZ` | `Fx` / `Fy` / `Fz` | `w` (local axes aligned by the member-rotation offset, so 1:1) |
| `Projected` | — | rejected (`NotImplementedError`) — needs horizontal projection |
| `Moment` load type | — | rejected (`NotImplementedError`) — PyNite dist loads are force-only |

**Section-modifier shortcut.**  PyNite's `add_section(name, A, Iy, Iz, J)` takes no
modifier argument, so the builder folds the four *stiffness* modifiers into the
section properties before the call — `A·AMod`, `I22·I2Mod`, `I33·I3Mod`, `J·JMod`
(the same convention as OpenSees's `Elastic` section).  The *shear-area* modifiers
`A2Mod`/`A3Mod` are parsed but not applied, because elastic frame elements carry no
shear deformation (again matching OpenSees).  The *weight* modifier `WMod` scales the
frame self-weight (`authored A × WMod`), matching OpenSees; the *mass* modifier `MMod`
scales the modal self-mass (`authored A × MMod`), which the modal runner derives as
lumped frame mass exactly as the OpenSees builder does (rather than PyNite's stored
`A·AMod`).

**Self-weight on import.**  PyNite authors member self-weight as a *flagged*
per-member distributed load — `add_member_self_weight(dir, factor, case)` emits
`add_member_dist_load(..., w=factor·ρ·A, self_weight=True)` on every member — not
as a pattern factor.  The importer keeps that shape: a flagged self-weight load
is imported as an explicit `FrameDistributedLoad` whose `self_weight` flag is
preserved, **not** collapsed into `LoadPattern.self_weight_factor`.  This keeps
the span load available for static interior-force reconstruction (both backends
then apply it as a distributed load rather than a nodal pair), preserves the
flag for PyNite's consistent-mass treatment on the modal path, and is robust to
a `section_shapes` `"override": True` recomputing `A` — an explicit load needs
no re-expansion against a possibly-changed section area.

The trade-off is provenance: imported self-weight travels as explicit flagged
loads with `self_weight_factor == 0`, whereas SAP-parsed self-weight travels as
`self_weight_factor`.  Both solvers and the load-summary / span-record accounting
handle either form identically.

*Alternative (if we ever revisit, e.g. because PyNite changes how it stores
self-weight).*  The previous importer collapsed a uniform, full-span, downward
flagged self-weight load into one `LoadPattern.self_weight_factor` per pattern
(only when every weighted member shared a single factor and no shells were
present).  Re-introducing that would recover the canonical SAP-like form, but it
must (a) promote only when the factor computed against the **imported**
section's weight-per-length still reproduces the authored load — i.e. compare
against the final section area after any `section_shapes` override, and keep the
authored load explicit when the override changed it — and (b) still preserve the
`self_weight` flag on the explicit fallback, so a modal path keeps the
consistent-mass treatment.  That is strictly more machinery for no correctness
gain, which is why the explicit-load representation is preferred.

## 5. Results seam

PyNite runs **in-process**, so results are plain Python objects; the return path is a thin
adapter, not a reimplementation:

- `AnalysisResult` (`analysis/base.py`) is a trivial dataclass with no OpenSees coupling.
- The NPZ writer already accepts dicts keyed by node **id** (string) or **tag** (int), so
  the builder keys results by `node_id` directly (`_collect_static` line 334).
- Static: `nodal_displacements` ← `node.DX/DY/DZ/RX/RY/RZ[combo]` (inverse-transformed);
  `element_forces` ← the first solved sub-member's I-end and the last's J-end (12-comp
  local, mapped 1:1 — the builder aligns the local bases via the member-rotation offset);
  `reactions` ← `node.Rxn…`.
- Modal: `frequencies` ← `model.frequencies`; shapes ← the `'Mode N'` combos,
  re-keyed to the node's integer OpenSees **tag** (see `run_modal_pynite`);
  **participation factors / effective mass must be computed** from `model.M()` + the
  eigenvectors (PyNite provides none).

The only non-mechanical piece is modal participation — small, well-understood FE math.

## 6. Deferred (documented fidelity gaps)

The PyNite backend now maps **frames, 4-node quads (shells) and nodal springs**.
Everything else it cannot model is a *silently-dropped* candidate, so the runner
refuses the model with a clear reason (and the GUI greys out the PyNite selector
with "pynite cannot solve this model") rather than returning a wrong answer:

- **Triangles** — PyNite's `Tri3D` is a stub (no `add_triangle`, no K/M assembly); a
  3-node area is flagged unsupported (fea_toolkit's own meshers are quad-oriented).
- **Member end offsets, rigid links / joint constraints, rigid diaphragms, wall
  macro-elements, panel-zone springs, link elements (isolators / connections)** — no
  PyNite primitive.  These are detected by `pynite.pynite_unsupported()` and refuse
  the run (joint constraints are read from the parsed model, independent of the mesh).
- **Membrane shells** — a Membrane (in-plane-only) *formulation* cannot be reproduced
  (PyNite quads/plates are always bending-capable); `PyniteBuilder` raises
  `NotImplementedError`.  The membrane *stiffness modifiers* themselves do round-trip:
  `kx_mod`/`ky_mod` ↔ the section's `f11`/`f22` modifiers (see §4).
- **Compression-only nodal springs and partial-fixity (semi-rigid) releases** —
  PyNite's support springs are bidirectional linear and its `def_releases` can only
  free a DOF fully, so both are rejected (`NotImplementedError`) rather than silently
  degraded to a different behaviour.
- **Distributed *Moment* loads** — PyNite distributed loads are force-only, so a
  distributed moment is rejected (`NotImplementedError`).  **`Projected` distributed
  loads** are rejected (`NotImplementedError`) rather than silently skipped, and
  **non-linear load combinations** are skipped with a warning instead.
- **Nested load-combination references** — a combination that references another
  combination (rather than load cases) is rejected (`NotImplementedError`); expand it
  to direct load cases or use OpenSees.
- **Area (shell) pressure / gravity loads, and per-frame gravity loads** —
  `area_uniform_loads` (shell pressures with `to_frame=False`), `area_gravity_loads`
  and `frame_gravity_loads` have no faithful PyNite equivalent, so `PyniteBuilder`
  raises `NotImplementedError` rather than silently dropping them.  An *inert*
  gravity assignment (every `multiplier_*` zero) is ignored rather than rejected.
  Shell *self-weight* (the load pattern's `self_weight_factor`) **is** applied — see §3.

The **importer** (`pynite/importer.py`) mirrors these guards for models authored in
PyNite: tension-only / compression-only members, unidirectional (compression/tension-
only) support springs, solved members that PyNite subdivided at intermediate nodes,
surface pressures on quads/plates, enforced (settlement) support displacements, and
un-generated (or stale) parametric meshes are all rejected (`NotImplementedError`)
rather than silently re-mapped to an equivalent the mesh cannot represent faithfully.
A rectangular `Plate3D` — like a `Quad3D`, a full shell with bending *and* in-plane
(membrane) stiffness — is imported as a generic thin shell (`shell_type=None`), never
labelled a CSI bending-only `Plate-*` modelling type.  The builder maps every shell
area onto a `Quad3D` (`add_quad`), so a build→import round-trip returns quads rather
than plates.

**Archive parity.**  PyNite and OpenSees share the per-element `span_load_*` archive
schema (element-local, case-scaled distributed-load records), so a member-force diagram
reconstructs the interior force over a PyNite archive too — but the records are not
identical: `_span_load_records` stores a linearly varying frame load as one trapezoid,
whereas the OpenSees loader records four uniform segments, so the `span_load_*` blocks
should not be assumed to match one-for-one.  The remaining gap is quad (shell) force
resultants (`shell_forces` / `shell_corner_forces`), which the PyNite path does **not**
export.

## 7. Decisions carried over from planning

- **RS seam** — first cut post-processes PyNite modal results in fea_toolkit (reuse
  `spectrum.py` + `_cqc.py`; factor the CQC core out of the OpenSees-coupled `rs.py`).
  A generic RS + participation in PyNite is an optional later upstream contribution.
- **Backend API** — separate `run_*_pynite()` functions (mirroring `pushover_tcl.py`),
  plus a thin `backend="pynite"` dispatcher on `run_modal_analysis` (landed).
  The `run_static` verb now also carries a `backend` parameter dispatching to
  `run_static_pynite_cases` (landed 2026-12) — the earlier "not planned"
  restriction on the static facade was lifted by extending the PyNite runner to
  per-case solves + element forces and reusing the shared archive/summary
  assembly.  RS still has no backend: its result shape stays an OpenSees CQC
  post-process.
- **Validation** — reuse `test_benchmark_cantilever.py` and
  `test_benchmark_shear_building.py`, plus a strong/weak-axis orientation check that
  exercises the Y↔Z transform (I33 ≠ I22).

## 8. References

- Wilson–Yuan–Dickens (1982) and the load-dependent-Ritz literature — see
  `docs/modal_analysis.md` §1.3 (the Ritz method is orthogonal; PyNite uses Lanczos).
- PyNite upstream: <https://github.com/JWock82/Pynite> (MIT).  The installed target is
  `PyNiteFEA 3.2.1`.

