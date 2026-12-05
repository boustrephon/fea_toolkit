# Examples

Example scripts demonstrating the `fea_toolkit` workflow.
All examples accept `--sample` to use a built‑in cantilever model
(no external files needed).

## Quick start

```bash
# Built‑in sample (no .s2k file needed)
python examples/basic_usage.py --sample
python examples/static_analysis.py --sample
python examples/pushover_analysis.py --sample
python examples/modal_rs_analysis.py --sample
python examples/cft_column_pushover.py

# Or your own model
python examples/basic_usage.py /path/to/model.s2k
```

## Available examples

| Script | What it demonstrates | Input |
|---|---|---|
| `verify_openseespy.py` | **OpenSeesPy installation smoke-test** — standalone RC cantilever with Concrete01/Steel01 fiber section, dispBeamColumn, gravity analysis, and displacement-controlled pushover. No fea_toolkit imports. | None (self-contained) |
| `basic_usage.py` | **Core workflow** — parse .s2k, enrich sections, build OpenSees model, run static analysis with equilibrium checks. Start here. | `.s2k` / `--sample` |
| `static_analysis.py` | **Static analysis + force diagrams** — parse, build, run a load combination, extract element forces, plot 2D/3D moment, shear, and axial diagrams. | `.s2k` / `--sample` |
| `pushover_analysis.py` | **Non-linear pushover** — two-stage gravity + lateral push with fiber sections. Demonstrates all four lateral load patterns (`uniform`, `triangular`, `mode1`, `pattern`). Exports PNG and SVG plots. | `.s2k` / `--sample` |
| `cft_column_pushover.py` | **Concrete-filled steel pipe (CFT/CHS) pushover** — builds a programmatic fixed-base CHS cantilever (`ConcreteFilledPipeSection`: steel pipe ring + unconfined C40 fill) and runs a two-stage gravity + displacement-controlled pushover through the role-based fiber contract, then plots the capacity curve. The fill is unconfined until the CFT confinement model lands (`docs/cft_confinement_plan.md`). | None (self-contained) |
| `modal_rs_analysis.py` | **Modal + response spectrum** — seismic masses, eigenvalue analysis, CQC response spectrum (GB 50011), element-level RS forces, missing mass correction. | `.s2k` / `--sample` |
| `linear_workflow.py` | **Full linear workflow** — parse → mesh/split/constraints → floating-node cleanup → static/modal/response-spectrum analysis → summary tables and mode-shape plots/GIFs. The model path is always user-supplied (no hardcoded default); pass a `.s2k` file or `--sample`. | `.s2k` / `--sample` |
| `wall_pushover_compare.py` | **RC wall pushover comparison** — runs the converging toolkit paths (**MVLEM_3D** and **LayeredShell/ShellNLDKGQ**) on the same 4 m × 0.3 m wall at three heights (H/W = 0.5, 1.0, 2.0), unified gravity (P = 0.20·fc·Ag = 7200 kN) + displacement-controlled protocol, overlaid capacity curves (one figure, three subplots), optional Tcl + OpenSeesPy script export, optional `--fiber` opt-in flexure-only reference.  Results in `docs/mvlem_wall_analysis.md` §7.1. | None (self-contained) |
| `wall_pushover_fsam_layered.py` | **Documented-failure reproduction** — FSAM-in-LayeredShell (ShellNLDKGQ) pushover on a 4 m × 3 m × 0.3 m wall. Does **not** converge by design (near-singular stiffness: the raw FSAM nD material is fed to LayeredShell without a `PlateFromPlaneStress` wrapper — see `docs/mvlem_wall_analysis.md` §4.3); run only to reproduce the failure. Optional `--tcl` / `--py` export of the failing model for offline inspection; pass `--no-expect-failure` to validate a repaired model directly (treats convergence as the expected outcome). | None (self-contained) |
| `wall_layered_nonlinear.py` | **Non-runnable placeholder** — documents the validated non-linear layered-shell recipe (ConcreteS + J2PlateFibre in a LayeredShell/ShellMITC4 stack), the alternative to the failing FSAM path, and ships the config skeleton; `main()` prints the recipe and runs no FEA. Promotion to a working example is tracked in `docs/_pending_work.md`. | None (self-contained) |
| `view_model.py` | **Unified viewer** — view a model or a saved results archive. Given a `.s2k`, or a pre-parsed `.json` (a `SAP2000Parser.to_json()` raw-table cache or a `model_codec` snapshot), it parses/loads, builds, runs the requested analysis (`mesh`, `static`, `modal`, `rs`, `pushover`, `interactive`) and displays it; given a `.npz` it displays the archived results directly, with no solver run. (A `MeshModel` snapshot is already meshed, so it is offered with `--result mesh` only.) The `mesh` view also accepts `--zlim LO HI` (storey band), `--labels` (frame IDs), `--node-labels` (node IDs), `--highlight-section NAME...` (red vs. dimmed), `--highlight-constraint NAME...` (the joints of a SAP2000 constraint group — BODY, DIAPHRAGM, EQUAL, … — drawn red) and `--select "KEY=VALUE..."` (overdraw a `Selection` in yellow: wide lines over frames, dots over nodes; keys `type`, `section`, `material`, `group`, `constraint`, `id`, `z` — so `--select "constraint=Fix"` selects those same joints through the general Selection path). Every PyVista window it opens is titled `PyVista - <input file name>` (base name only, replaceable with `--title TITLE`) so a screen full of windows still says which model / archive each one is. | `.s2k` / `.json` / `.npz` / `--sample` |
| `build_portal_frame.py` | **Model authoring** — the *authoring* half of the two-artifact workflow: builds a planar 3D portal frame (GB hot-rolled H-beams, WX wind load) and dumps it as model-codec JSON. The *solve* half is the recipe runner (`python -m fea_toolkit run solve.json --model …`) — see `docs/recipe_cli.md`. | None (self-contained) |
| `pynite_gui.py` | **PyNite ↔ fea_toolkit bridge** — authors a portal frame in PyNite (Y-up), imports it into a `MeshModel` (`import_femodel3d`, with `section_shapes`), runs static + modal through the PyNite backend (no OpenSees), then opens **fea-gui** on the imported model to view it in 3-D. Pass `--no-gui` for headless output. Requires the `[pynite]` extra (and `[gui]` for the window). See `docs/pynite_backend.md`. | None (self-contained) |

## Recipe CLI (headless batch)

`examples/recipes/` ships preset recipe JSON files for the headless runner —
`python -m fea_toolkit run RECIPE --model model.json`:

| Preset | Steps | Stops after |
|---|---|---|
| `convert.json` | `save` | convert a text model → the toolkit's JSON snapshot |
| `solve.json` | `mesh → run_static → save_results` | write an NPZ results archive |
| `solve_report.json` | `mesh → run_static → save_results → report` | also print a plain-text report |

The full workflow — author a model, run a recipe, emit an NPZ the GUI can open —
is documented in `docs/recipe_cli.md`.



## Sample model

`examples/sample_model.py` provides three programmatic models (no `.s2k`
file needed):

- `make_sample_model()` — a simple 10 m steel cantilever column with a
  single I‑section, DEAD and WIND load patterns, and a MASS SOURCE;
  used by the `--sample` flag and suitable for all example types.
- `make_rc_frame_model()` — a single-storey, 1-bay reinforced-concrete
  moment frame (kN-m units, C30/Rebar/Q355) that yields in pushover with
  fibre sections; the representative nonlinear model for the CSM
  performance-point workflow.
- `make_rc_frame_3d()` — a genuinely **3D** single-storey, 2-bay × 2-bay
  RC moment frame (nodes with non-zero Y), exercising the full 3D
  OpenSees domain (`ndm=3`, `ndf=6`); used to validate the 3D-only
  pushover path (see `docs/deprecation_plan.md` Gap 3).

## Output directory

Generated plots (PNG, SVG) are saved to `examples/output/`, which is
gitignored.  Each script creates this directory automatically.

## Running from anywhere

All examples add `src/` to `sys.path` automatically, so they work from
any working directory:

```bash
python examples/basic_usage.py --sample
python examples/static_analysis.py --sample
python examples/pushover_analysis.py --sample
```

## See also

- `docs/pushover_analysis.md` — detailed documentation for pushover analysis
- `tests/` — unit tests for the library components
