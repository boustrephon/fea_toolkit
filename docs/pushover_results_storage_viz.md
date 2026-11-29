---
title: "Pushover Results Storage & Nonlinear Visualization"
description: "Implementation plan and status for per-element pushover result recording (frame end forces, shell stress resultants, plasticity indicators) and nonlinear visualization."
status: "partial"
tags: [pushover, results, storage, visualization, npz, planning]
category: [planning]
related: [results_schema.md, pushover_analysis.md, viewer.md]
---
# Pushover Results Storage & Nonlinear Visualization — Implementation Plan

> **Status**: Phases 1–4 implemented; Phases 5+ pending
> **Created**: 2026-07-30
> **Related**: `docs/results_schema.md`, `docs/pushover_analysis.md`, `docs/viewer.md`

## Motivation

The current pushover analysis captures only global-level data (control displacement, base shear, step count). No per-element results are recorded at any push step — no frame end forces, no shell stress resultants, no plasticity indicators. This makes it impossible to:

- Identify which elements yield first
- Track plastic hinge formation sequence
- Visualize shell wall damage progression
- Export per-step data for Rhino or standalone plotting

This plan defines a unified approach for per-step pushover recording, NPZ storage, Selection-based filtering, and nonlinear visualization, consistent with the existing project architecture.

---

## 1. Architecture Alignment

All components follow existing project patterns:

| Component | Existing pattern | Pushover extension |
|---|---|---|
| **Schema** | `static/`, `modal/`, `rs/` namespaces in `results_schema.py` | `pushover/{direction}/{load_type}/` namespace |
| **Writer** | `_collect_static()`, `_collect_modal()`, `_collect_rs()` in `npz_writer.py` | `_collect_pushover()` |
| **Selection** | `Selection` class with `element_types`, `sections`, `materials`, `groups`, `element_ids` | Add `elevation_range`, `story` fields |
| **Engine** | `AnalysisBuilder.run_pushover_analysis()` returns global dict | Optional per-step `eleResponse()` recording |
| **Plotting** | `plot_pushover_curve()`, `plot_force_diagram()` accept Builder/dict/NPZ | New functions accept same three sources |
| **Viewer** | `ModelViewer` with `RenderBackend` abstraction (PyVista) | Animated deformation via timer callback + HTML export |

---

## 2. Phase 1 — Selection Extensibility

### 2.1 Add `elevation_range` field

```python
@dataclass
class Selection:
    # ... existing fields ...
    elevation_range: Optional[Tuple[float, float]] = None
    story: Optional[List[str]] = None
```

**Filter semantics**:
- `elevation_range` = `(z_min, z_max)` — element is included if its mid-height Z coordinate falls within `[z_min, z_max]`. For frame elements, mid-height = `(z_i + z_j) / 2`. For area elements, mid-height = centroid Z.
- `story` = `["Roof", "Level 2"]` — element is included if it belongs to one of the named storeys (resolved via `MeshModel` storey data or by Z-level matching against known floor elevations).
- Both follow the same AND/OR logic as existing fields: AND across criteria, OR within a list.

**Backward compatibility**: Both default to `None` (no filter), so existing Selection usage is unchanged. No existing method signatures change.

### 2.2 Add `resolve_to_mesh_sets()` method

```python
def resolve_to_mesh_sets(
    self, mesh_model: "MeshModel"
) -> Tuple[Set[str], Set[str]]:
    """Resolve this Selection against a MeshModel.

    Returns:
        (record_frame_ids, record_area_ids) — sets of SAP2000 IDs
        for elements matching this selection.
    """
```

This mirrors the existing `_frame_matches()` / `_area_matches()` logic but reads from `MeshModel` instead of `SAPModelData`. The `MeshModel` has identical dict structures (`frame_assignments`, `area_assignments`, `sections`, `materials`, `groups`), so the resolution logic is a near copy-paste.

---

## 3. Phase 2 — Engine Recording

### 3.1 New config keys

```python
config = {
    # ... existing keys ...

    # ── Pushover recording (opt-in) ──
    "record_pushover_steps": False,              # bool — master gate (OR of the store_* flags)
    "pushover_record_selection": None,           # Selection or None → record all
    "pushover_record_node_disp": True,           # bool — per-step node displacements (cheap)
    "pushover_record_frame_forces": False,       # bool — per-step local end forces (expensive)
    "pushover_record_shell_forces": False,       # bool — per-step shell resultants (expensive)
    "pushover_record_shell_strains": False,      # bool — also record shell layer strains
    "pushover_step_stride": 1,                   # int — record every Nth converged step

    # ── Condensed section-deformation provision (off by default) ──
    "pushover_record_section_deformations": False,  # bool — ε,κ history (the reconstruction key)

    # ── Fiber-level recording (future, deferred) ──
    "pushover_record_fiber": False,              # bool — requires Selection, no --all
}
```

### 3.2 `run_pushover_analysis()` changes

In `AnalysisBuilder.run_pushover_analysis()`:

```python
def run_pushover_analysis(self, ...):
    # ... existing setup (gravity, lateral loads, displacement control) ...

    # ── Prepare recording ──
    record = self.config.get("record_pushover_steps", False)
    record_sel = self.config.get("pushover_record_selection", None)
    record_frames: Set[str] = set()
    record_areas: Set[str] = set()
    if record:
        if record_sel is not None:
            record_frames, record_areas = record_sel.resolve_to_mesh_sets(self.mesh_model)
        else:
            # Record all active elements
            record_frames = {eid for eid, e in self.mesh_model.frame_elements.items()
                             if not getattr(e, 'inactive', False)}
            record_areas = {eid for eid, a in self.mesh_model.area_elements.items()
                            if not getattr(a, 'inactive', False)}
        # Node tags for displacement recording: derive them from the
        # selected frames/areas here, next to the other recording
        # selections, so `_record_step(..., node_tags=record_node_tags)`
        # below never references an undefined name.
        record_node_tags: Set[int] = set()
        for eid in record_frames:
            fe = self.mesh_model.frame_elements.get(eid)
            if fe is None:
                continue
            for nid in (fe.node_i, fe.node_j):
                nd = self.mesh_model.nodes.get(nid)
                if nd is not None:
                    record_node_tags.add(nd.node_tag)
        for aid in record_areas:
            ae = self.mesh_model.area_elements.get(aid)
            if ae is None:
                continue
            for nid in ae.node_ids:
                nd = self.mesh_model.nodes.get(nid)
                if nd is not None:
                    record_node_tags.add(nd.node_tag)

    # ── Per-step loop ──
    step_results = []
    for step in range(1, num_steps + 1):
        # ... existing analysis step ...
        if ok == 0 and record:
            step_data = _record_step(
                self, step, record_frames, record_areas,
                node_tags=record_node_tags,
            )
            step_results.append(step_data)

    # Store on builder for later use
    self.pushover_step_results = step_results

    return {**global_results, "step_results": step_results}
```

### 3.3 `_record_step()` helper

Implemented in `opensees/_runner_pushover.py` (part of `PushoverRunnerMixin`).
The sketch below is a simplified design-intent outline; the real helper
normalises `ops.eleResponse('localForces')` responses via
`_normalise_frame_response()` and queries shell resultants through the
section interface.

```python
def _record_step(builder, step, frame_ids, area_ids, node_tags=None):
    """Query ops.eleResponse() and ops.nodeDisp() for selected elements at current step."""
    data = {"step": step}

    # ── Frame elements ──
    frame_forces = {}  # eid -> {fx_i, fy_i, ..., mz_j}
    for eid in frame_ids:
        ops_tag = builder.frame_tag_map.get(eid)
        if ops_tag is None:
            continue
        try:
            f = ops.eleResponse(ops_tag, 'forces')  # 12 values
        except Exception:
            continue
        frame_forces[eid] = {
            'fx_i': f[0], 'fy_i': f[1], 'fz_i': f[2],
            'mx_i': f[3], 'my_i': f[4], 'mz_i': f[5],
            'fx_j': f[6], 'fy_j': f[7], 'fz_j': f[8],
            'mx_j': f[9], 'my_j': f[10], 'mz_j': f[11],
        }
    data["frame_forces"] = frame_forces

    # ── Shell elements (stress resultants) ──
    shell_forces = {}  # area_id -> {Nx, Ny, Nxy, Mx, My, Mxy}
    for aid in area_ids:
        ops_tag = builder._shell_tag_map.get(aid)
        if ops_tag is None:
            continue
        try:
            # IMPORTANT: shell resultants must be queried via the
            # section interface.  ``eleResponse(ops_tag, 'forces')`` on a
            # shell returns the raw **24-entry local nodal-force vector**
            # (6 DOF × 4 corners), NOT the per-unit-width membrane/
            # bending resultants — indexing f[0..5] would silently
            # mislabel Nx=local fx₁, Ny=local fy₁, Nxy=local fz₁ and
            # inflate wall shear DCRs computed from Nxy/t.
            f = ops.eleResponse(ops_tag, 'section', 1, 'forces')
        except Exception:
            continue
        # Section forces return [Nx, Ny, Nxy, Mx, My, Mxy, ?, ?] — the
        # per-unit-width membrane/bending stress resultants.
        if len(f) >= 6:
            shell_forces[aid] = {
                'Nx': f[0], 'Ny': f[1], 'Nxy': f[2],
                'Mx': f[3], 'My': f[4], 'Mxy': f[5],
            }
    data["shell_forces"] = shell_forces

    return data
```

### 3.4 `export_pushover_results()` convenience method

```python
def export_pushover_results(self, path: str, direction: str) -> str:
    """Export recorded pushover step results to NPZ."""
    from ..io.npz_writer import write_pushover_results_npz
    return write_pushover_results_npz(
        path, self.mesh_model, self.pushover_step_results,
        direction=direction,
    )
```

---

## 4. Phase 3 — NPZ Schema Extension

### 4.1 New arrays in `results_schema.py`

```python
PUSHOVER_GLOBAL_ARRAYS: Dict[str, Tuple] = {
    "pushover/{direction}/{load_type}/step":       ("N_step", "int"),
    "pushover/{direction}/{load_type}/control_disp": ("N_step", "float"),
    "pushover/{direction}/{load_type}/base_shear": ("N_step", "float"),
}

PUSHOVER_FRAME_ARRAYS: Dict[str, Tuple] = {
    "pushover/{direction}/{load_type}/frame_sap_id": ("N_recorded_frame", "str"),
    "pushover/{direction}/{load_type}/frame_fx_i":   ("N_step N_recorded_frame", "float"),
    # ... all 12 force components, global + local ...
    "pushover/{direction}/{load_type}/frame_mz_j":   ("N_step N_recorded_frame", "float"),
}

PUSHOVER_SHELL_ARRAYS: Dict[str, Tuple] = {
    "pushover/{direction}/{load_type}/shell_sap_id": ("N_recorded_shell", "str"),
    "pushover/{direction}/{load_type}/shell_Nx":     ("N_step N_recorded_shell", "float"),
    "pushover/{direction}/{load_type}/shell_Ny":     ("N_step N_recorded_shell", "float"),
    "pushover/{direction}/{load_type}/shell_Nxy":    ("N_step N_recorded_shell", "float"),
    "pushover/{direction}/{load_type}/shell_Mx":     ("N_step N_recorded_shell", "float"),
    "pushover/{direction}/{load_type}/shell_My":     ("N_step N_recorded_shell", "float"),
    "pushover/{direction}/{load_type}/shell_Mxy":    ("N_step N_recorded_shell", "float"),
}
```

**Sparse storage**: When a Selection is used, `N_recorded_frame` and `N_recorded_shell` are the counts of selected elements (not all elements). Each array includes an accompanying `frame_sap_id` / `shell_sap_id` index array so consumers can map back to the full model.

**Direction keying**: `+X`, `-X`, `+Y`, `-Y` — matching `run_pushover_4dir()`.

### 4.2 `write_pushover_results_npz()` in `npz_writer.py`

```python
def write_pushover_results_npz(
    path: str,
    mesh_model: "MeshModel",
    step_results: List[Dict],
    direction: str = "+X",
    force_unit: str = "kN",
    length_unit: str = "m",
) -> str:
    """Write pushover step results to NPZ.

    Args:
        path: Output .npz file path.
        mesh_model: MeshModel for geometry arrays.
        step_results: List of per-step dicts from
            AnalysisBuilder.pushover_step_results.
        direction: Push direction label (e.g. "+X").
        force_unit, length_unit: Metadata.
    """
```

### 4.3 Performance-point scalars — `static/pp/{direction}/{field}`

**Status**: ✅ Complete — `write_results_npz()` now persists scalar
entries from a static-result case (see ``npz_writer._collect_static``).

The static NPZ emitted alongside a 4-direction pushover run carries one
``pp`` static case whose keys are flattened ``{direction}/{field}``
(e.g. ``+X/D_roof``).  ``write_results_npz()`` serializes each scalar as a
shape-``(1,)`` array under:

```
static/pp/{direction}/{field}
```

Per-direction fields come from
:func:`~fea_toolkit.model.csm.compute_performance_point`:

| Field | Meaning | Units |
|---|---|---|
| `D_roof` | Roof displacement at the performance point | model length — **archive-dependent** (e.g. m for a kN-m model, mm for a kN-mm model; read `static/units` or `model` metadata) |
| `V_base` | Base shear at the performance point | model force — **archive-dependent** (e.g. kN for a kN-m model, N for a N-mm model) |
| `S_dp` | Spectral displacement at PP | model length — **archive-dependent** (same units as `D_roof`) |
| `S_ap` | Spectral acceleration at PP | **archive-dependent** (m/s² for an SI-consistent model; verify against the archive metadata / model units) |
| `S_dy`, `S_ay` | Bilinear yield point | model length / model acceleration — **archive-dependent** |
| `mu` | Ductility `S_dp / S_dy` | — |
| `T_eq` | Equivalent period at PP | s |
| `beta_eq`, `B` | Equivalent damping / reduction factor | — |
| `converged` | CSM convergence flag | bool |
| `bilinearize_method` | Yield-point detection method | str |

Example keys in a v8 Project B-building NPZ:

```
static/pp/+X/D_roof      shape (1,) float   [0.0191]
static/pp/+X/V_base      shape (1,) float   [3532.74]
static/pp/+X/S_dp        shape (1,) float   [0.0145885]
static/pp/+X/converged   shape (1,) bool    [True]
```

Authoring rule for callers of ``write_results_npz()``: put the PP
payload under a single ``"pp"`` static case with flattened
``f"{direction}/{field}"`` keys and plain scalar values.  A
``{"value": scalar}`` wrapper is also accepted for a single key, but
**nested per-direction cases (e.g. ``{"+X": {...}}``) or any other
dict with more than the ``"value"`` key raise a ``ValueError``** from
the writer rather than being silently dropped — malformed PP entries
must be fixed at the call site, not hidden:

```python
npz_static["pp"] = {
    f"{direction}/{field}": value   # +X/D_roof, -Y/mu, ...
    for direction, fields in pp_per_direction.items()
    for field, value in fields.items()
}
```

A single 4-direction pushover run produces **one archive per direction**
(`{model_stem}_pushover_{direction}.npz`), each containing the full
``pushover/{direction}/{load_type}/...`` payload (step, control_disp, base_shear,
per-element/shell forces) plus the ``static/pp/{direction}/...``
performance-point scalars for that direction.  Consumers therefore load
the per-direction archive whose ``direction`` key matches the PP
direction they want.

Consumers (e.g. the GB 50010/GB 50011 checks scripts) locate the PP step
by value, not by index: no step index is persisted in the ``"pp"`` static
case, so ``static/pp/{direction}/control_step`` is **not** part of the schema.
Find the index of ``pushover/{direction}/{load_type}/control_disp`` closest to
``D_roof`` and use the same index into
``pushover/{direction}/{load_type}/base_shear``.  Because ``D_roof`` is a
non-negative magnitude, always compare against ``abs(control_disp)`` — see the
deterministic step-selection rule in `docs/results_schema.md` §3.2.

### 4.4 File naming convention

```
{model_stem}_pushover_{direction}.npz
```

For the Project B building: `project_b_pushover_+X.npz`
(one such file per direction: `+X`, `-X`, `+Y`, `-Y`).

---

## 5. Phase 4 — Nonlinear Visualization

**Status**: ✅ Complete — all visualization functions implemented including polish items (M2 color legends, M3 `use_biaxial`, M4 `animation_interval_ms`).

### 5.1 `plot_plastic_hinge_formation()`

**Status**: ✅ Complete (M1 unified data source, M2 scalar bar legend added, M3 `use_biaxial` parameter available)

**Purpose**: Show which frame elements yield and when, as the push progresses.

**Display**: 2D map.
- **X-axis**: Push step (or roof drift %)
- **Y-axis**: Element elevation (Z coordinate, sorted)
- **Color**: Demand-relative level per element per step
  - Gray = no data (element not recorded at that step)
  - Low demand (ratio < 0.5) = sampled at cmap position 0.0
  - Moderate demand (0.5 ≤ ratio < 1.0) = sampled at cmap position 0.5
  - High demand (ratio ≥ 1.0) = sampled at cmap position 1.0
- Each horizontal slice is one element's state evolution.
- The three sampled colours come from the named matplotlib colormap
  (`colormap="plasma"` by default, see §5.5) — the same 0.5 threshold and
  palette used by the 3D hinge view.

**Yield detection**: The hinge ratio is **range-normalised**: for each
element it is `ratio = |Mz| / peak|Mz|` across all push steps (and the SRSS
biaxial variant combining `My`/`Mz` when `use_biaxial=True`), *not*
`Fy × S`.  The ratio therefore measures how far an element has progressed
toward its own peak demand, not an absolute yield-capacity check.  The
hinge classification ratios are normalised against each element's peak
recorded demand, not a physical yield capacity.  For RC and
axially-loaded members, true yielding requires the force-deformation
response from fiber-section analysis (`forceBeamColumn` + fiber sections);
hinge classification output is demand-relative, so it must not be
confused with an absolute yield-capacity check.

### 5.2 `plot_shell_damage_map()`

**Purpose**: 3D view of shell elements colored by damage index at a selected push step.

**Display**: PyVista 3D view.
- Shell faces colored by damage index (max principal strain / yield strain)
- Color map: green (elastic) → yellow (yielding) → red (crushing)
- Step slider widget for interactive exploration
- Option to overlay deformed shape

**Damage index**: For layered shells (ShellNLDKGQ), computed from nD material stress/strain at Gauss points. For elastic shells (ShellMITC4), stress resultants normalized by section capacity.

### 5.3 `plot_pushover_envelope()`

**Purpose**: 3D force envelope on model geometry.

**Display**: PyVista 3D view with force flag diagrams at the peak push step.
- Frame elements: moment flag diagram (Mz or My) using `overlay_forces()` pattern
- Shell elements: principal stress vectors or contour fill
- Shows the extreme state across all push steps

### 5.4 `animate_pushover_deformation()`

**Purpose**: Animated 3D view of the structure deforming through push steps.

**Display**: PyVista interactive or HTML export.
- Deformed shape at each step (amplified displacement)
- Frame coloring by yield state (elastic → plastic)
- Shell coloring by damage index
- Forward/backward controls (PyVista slider widget)
- HTML export for standalone sharing

**Implementation**:
```python
def animate_pushover_deformation(
    data,           # Builder, dict, or NPZ path
    step: int = None,         # static view at single step
    export_html: str = None,  # path for HTML export
    scale: float = 50.0,      # displacement amplification
):
    # ... extract per-step displacements and forces ...
    # ... build PyVista mesh ...
    # ... use plotter.add_time_set() or timer callback ...
```

### 5.5 Colour Legend Helpers

Two private helper functions generate PyVista colour legends for pushover visualizations:

**`_add_hinge_color_legend()`** — adds a scalar bar for the frame hinge
demand-relative ratio scale.  The scalar-bar title is
  ``"Relative Moment Demand (peak-normalized)"`` — the ratios plotted are the
  demand-relative hinge ratios (moment demand normalised by the element's
  peak recorded moment demand), **not** a physical yield-capacity ratio:
- **Colour 1** (ratio < 0.5) — low demand (cmap position 0.0)
- **Colour 2** (0.5 ≤ ratio < 1.0) — moderate demand (cmap position 0.5)
- **Colour 3** (ratio ≥ 1.0) — high demand (cmap position 1.0)

The three colours are sampled from the `colormap` parameter (default
`"plasma"`, a perceptually-uniform colour-blind-safe map) and interpolated
continuously between them.  The 0.5 threshold is shared with the 2D
heatmap (`plot_plastic_hinge_heatmap`) so both views always agree.
Accessible alternates: `"viridis"`, `"cividis"`, `"turbo"`.  Unknown
colormap names fall back to blue/yellow/red.

**`_add_shell_color_legend()`** — adds a scalar bar for the shell damage index scale:
- **Green** (ratio < 0.7) — elastic
- **Yellow** (0.7 ≤ ratio < 1.0) — yielding
- **Red** (ratio ≥ 1.0) — damaged / crushed
- **Gray** — no data (NaN)

Both build a ``pyvista.LookupTable`` and call ``plotter.add_scalar_bar()``.  They handle PyVista version differences with a ``TypeError`` fallback:

- ``LookupTable.n_values`` is used instead of the removed ``number_of_colors`` attribute.
- ``LookupTable.values`` is set directly (RGB ``uint8`` array) instead of the removed ``table`` attribute.
- The ``lookup_table`` keyword argument to ``add_scalar_bar()`` is provided when supported; a ``TypeError`` fallback omits it for older PyVista (< v0.44).

### 5.6 `plot_frame_force_evolution()`

**Purpose**: For selected elements, plot force component vs. roof drift.

**Display**: 2D subplot grid.
- One subplot per selected element
- X-axis: roof drift (%)
- Y-axis: force quantity (M, V, N)
- Shows full force-deformation history, not just envelope

---

## 6. Phase 5 — Fiber-Level Output (two-tier: provision now, full fibers deferred)

Fiber stress-strain is the one thing we do **not** want to store by default: it
is per-fiber, per-integration-point, per-step, and the volume is hundreds of
times the section-deformation history (gigabytes at large-model scale).  So the
output is split into a cheap *provision* we can land now and a *full* fiber dump
we defer.

### 6.1 Condensed section-deformation provision (implemented)

**Config key**: `pushover_record_section_deformations: True`.  The verb exposes
it as the ``store_section_deformations`` parameter (default ``False``); the
recorder, schema slot and writer land in this provision, and the fiber replay
tool (§6.3) that consumes these arrays is implemented.

**Data recorded** (per selected frame element, per integration point, per step):
the **section deformation vector** — axial strain and two curvatures
(ε, κ_z, κ_y), plus the elastic torsional term — via
`ops.eleResponse(tag, 'section', secNum, 'deformation')`.  This is the *minimal*
state from which every fiber strain is reconstructible.  Elastic beam-column
elements carry no sections and are skipped.

**Why this is sufficient.**  A fiber section derives each fiber's strain from the
section deformation under the *plane-sections-remain-plane* kinematic assumption
(`ε_fiber = ε + κ·position`), and `FiberSection::setTrialSectionDeformation`
feeds that vector to every fiber (see the OpenSees source).  Fiber **strain** is
therefore exactly reconstructible from a single section deformation; fiber
**stress** is path-dependent and needs the *history*, but that history is fully
determined by the recorded ε,κ sequence plus the section's fiber discretisation
and material definitions — so replaying the recorded history through a fresh copy
of the section reproduces every fiber's stress-strain.  This replay is a
**separate tool implemented in §6.3**, not part of this provision.

**NPZ namespace**: `pushover/{direction}/{load_type}/section_...` — the
``section_frame_sap_id`` / ``section_num`` index arrays plus the
``section_deformation_*`` block (see ``PUSHOVER_SECTION_ARRAYS`` in
``results_schema.py``).

**Caveats recorded with the slot**:
- Reconstruction needs the **full history**, not a snapshot.
- The fiber discretisation must be reproducible from the model — the toolkit's
  `create_fiber_sections` flow already guarantees deterministic layouts.
- The component **order** is ``[ε, κ_z, κ_y, φ]`` — the OpenSees
  ``eleResponse(tag, 'section', n, 'deformation')`` order (κ_z before κ_y, as
  in ``FiberSection3d::setTrialSectionDeformation``).  A flexure-only section
  returns only three values, so ``φ`` (torsion) is recorded as NaN.

### 6.2 Full fiber stress-strain (deferred)

**Config**: `pushover_record_fiber: True` — requires an explicit
`pushover_record_selection` (no `None` = all allowed).

**Data recorded**: per selected element, per integration point, per step:
- Fiber stress and strain at each fiber (for fiber sections)
- nD material stress/strain state at Gauss points (for layered shells)

**NPZ namespace**: `pushover/{direction}/{load_type}/fiber/...` — separate arrays due to high
data volume.

**Enforcement**:
```python
if config.get("pushover_record_fiber") and config.get("pushover_record_selection") is None:
    raise ValueError(
        "Fiber-level recording requires an explicit pushover_record_selection. "
        "No '--all' option is supported for fiber output."
    )
```

**Decision — deferred, with a preferred future route.**  The
record-during-analysis path above stays deferred.  The intended way to get
on-disk per-fiber stress/strain is **offline reconstruction** via §6.3's
`replay_fiber_section`: replay the already-recorded ε,κ history for a chosen
subset of sections and persist the result.  Two sinks are possible:

- **C — replay → NPZ.**  Write the replayed `(n_step, n_fiber)` stress/strain
  arrays under this section's `pushover/{direction}/{load_type}/fiber/...`
  namespace.
- **D — replay → H5.**  Write the same arrays into the stage H5, which already
  carries the section arrays.

Both reproduce the direct recording to numerical precision, cost nothing at
analysis time, and let the subset be chosen *after* the run instead of before
it.  The resolve-and-write wrapper C/D would use is itself deferred (see §6.3)
— this is deliberate: we will implement it if and when we want to review fiber
stresses, and until then no fiber output is persisted.

### 6.3 Fiber-stress-strain replay tool (implemented)

``fea_toolkit.opensees.fiber_replay.replay_fiber_section(patches, materials,
deform_history, J)`` rebuilds a `FiberSection` in a fresh OpenSees domain and
replays the recorded ε,κ history through it — a single-integration-point
`dispBeamColumn` driven per step, the OpenSeesPy equivalent of
`setTrialSectionDeformation` → `commit` — reading back every fiber's
stress-strain as ``(n_step, n_fiber)`` arrays.  It is validated against direct
`fiber … stressStrain` recording by ``tests/test_fiber_replay.py``, which pushes
a small RC cantilever, records the section deformation and per-fiber
stress-strain simultaneously, then replays the recorded history and asserts the
two match to numerical precision.

**Scope and deferred conveniences.**  This engine is implemented and
validated, but it is a low-level primitive: it takes explicit `patches` +
`materials` and returns in-memory arrays, persisting nothing.  The
conveniences that would drive it are **deferred by decision**:

- **A resolve wrapper** — load an NPZ, map `section_frame_sap_id` → section →
  `to_fiber_patches()` + materials (the material resolution currently lives
  inside `AnalysisBuilder._create_single_section`, not standalone), then call
  this engine.
- **C/D persistence** — write the replayed arrays to NPZ (C) or the stage H5
  (D), per §6.2.
- **Local admin regeneration (gate + diff).**  The Admin Building outputs
  (`local/…/output/*.npz`, `admin_v13.h5`) were written before the κy/κz
  component-order fix, so their `section_deformation_ky`/`..._kz` arrays are
  swapped.  Nothing reads them yet, so this is latent.  When this workstream
  starts, regenerate those outputs first: gate the run with a local
  section-orientation probe (verifies the `[ε, κ_z, κ_y, φ]` order in the
  installed code), then confirm the fix by diffing the regenerated κy/κz
  arrays against the stale ones (`new_ky ≈ old_kz`, `new_kz ≈ old_ky`).

We will implement these if and when we want to review fiber stresses from a
recorded run; until then the engine stands ready, but nothing persists fiber
output.

---

## 7. Implementation Order

| Step | Description | Files touched |
|---|---|---|
| **1a** | Add `elevation_range`, `story` fields to `Selection` | `model/selection.py` |
| **1b** | Add `resolve_to_mesh_sets()` to `Selection` | `model/selection.py` |
| **1c** | Tests for new Selection fields | `tests/test_sections_selection.py` |
| **2a** | Add `record_pushover_steps` + `pushover_record_selection` config keys | `opensees/analysis_builder.py` (`_set_defaults`) |
| **2b** | Implement `_record_step()` and per-step loop | `opensees/_runner_pushover.py` |
| **2c** | Add `export_pushover_results()` convenience method | `opensees/_runner_pushover.py` |
| **3a** | Define pushover NPZ arrays in schema | `io/results_schema.py` |
| **3b** | Implement `write_pushover_results_npz()` | `io/npz_writer.py` |
| **3c** | Test NPZ round-trip | `tests/test_io.py` |
| **4a** | `plot_plastic_hinge_formation()` | `plotting/viz_pushover.py` |
| **4b** | `plot_shell_damage_map()` (3D) | `plotting/viz_pushover.py` |
| **4c** | `plot_pushover_envelope()` (3D) | `plotting/viz_pushover.py` |
| **4d** | `animate_pushover_deformation()` (interactive + HTML) | `plotting/viz.py` |
| **4e** | `plot_frame_force_evolution()` (2D) | `plotting/viz.py` |
| **4f** | Re-export from `plotting/__init__.py` | `plotting/__init__.py` |
| **5** | Wire into `project_b_pushover_v4.py` as Phase E | `local/.../project_b_pushover_v4.py` |

---

## 8. Selection Examples

```python
# Record only base-level columns (Z 0–3m)
sel = Selection(
    element_types=["Frame"],
    elevation_range=(0.0, 3.0),
)

# Record only shear walls
sel = Selection(
    element_types=["Area"],
    sections=["Shear Wall"],
)

# Record coupling beams on a specific storey
sel = Selection(
    element_types=["Frame"],
    sections=["CB30x60", "CB40x80"],
    story=["Level 3"],
)

# Record everything (default when pushover_record_selection is None)
# → records all active elements
```

---

## 9. Notes

- **Memory**: Per-step recording of all elements for 100 steps with 500 frames + 170 shells ≈ 100 × (500 × 12 + 170 × 6) × 8 bytes ≈ 5.6 MB. Negligible for modern systems. Fiber-level output (deferred Phase 5) would be 10–100× larger and requires Selection.
- **Performance**: `ops.eleResponse()` calls per element per step add overhead proportional to selection size. For full-model recording, expect ~10–20% increase in pushover runtime.
- **Compatibility**: All additions are opt-in via config flags. Existing pushover workflows are unaffected.
- **No OpenSees `recorder` command**: We use `ops.eleResponse()` queries rather than OpenSees recorders because (a) it integrates cleanly with the per-step Python loop, (b) avoids file I/O during analysis, and (c) works with the existing Builder pattern.
