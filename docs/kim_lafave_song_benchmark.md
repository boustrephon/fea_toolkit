---
status: partial
title: Kim–LaFave–Song joint shear strength benchmark (Joint3D)
tags: [benchmark, rc, joint, opensees, capacity]
related: [lowes_altoontash_benchmark.md, benchmark_roadmap.md, capacity.md, rc_joint_model.md]
category: benchmark
---

# Kim–LaFave–Song joint shear strength benchmark (Joint3D)

⚠️ Partial — the first row closes against the published Kim–LaFave–Song
regression formula (`τ_max = 0.483·BI^0.3·f′c^0.75`); the *experimental* anchor
is the Melo/Pohoryles C-noSLT benchmark (`melo_joint_benchmark.md`), while the
digitised 341-joint database scatter is deferred (see "Status and next steps").

## Scope

This benchmark validates the **bidirectional `Joint3D`** element (Altoontash &
Deierlein 2004) — the only OpenSees joint element that can represent a
genuinely three-dimensional beam-column joint (six member faces + one central
node + three rotational springs) — against the **Kim–LaFave–Song (KLS)** peak
joint shear strength (Kim, LaFave & Song 2009; Kim & LaFave 2008; Kim 2007).
It is the 3D companion to `lowes_altoontash_benchmark.md`, which validates the
planar `beamColumnJoint` element on the Park–Ruitong Unit 1 cruciform.

The `beamColumnJoint` element — even its `BeamColumnJoint3d` form — is a
four-external-node element whose members all lie in one plane, so it cannot
connect four orthogonal beams. `Joint3D` is the bidirectional generalisation: a
shear block whose six faces are tied to one central node through three
rotational springs (x′, y′, z′) carrying the three shear-deformation modes,
rigid in the axial and flexural modes. It is therefore the element the
production 3D model needs, and the one whose peak joint shear strength must be
trusted.

## The element

`Joint3D` is 3D-only (`ndm=3`, `ndf=6`): six external nodes (the six faces of
the joint block), an auto-generated central node, and three rotational springs —
`MatX` in the y′z′ plane, `MatY` in the x′z′ plane, `MatZ` in the x′y′ plane.
Each spring's strain is the central node's rotation about its axis, and its
force is a **shear-equivalent moment** `M = τ · V_joint` (joint shear stress ×
joint block volume — the element's documented Appendix B convention,
`capacity/kim_lafave_song.py:joint_shear_equivalent_moment`). The element builds
six `MP_Joint3D` constraints and requires the `Transformation` (or `Penalty`)
handler.

The benchmark builds a symmetric interior sub-assemblage (two columns ±Z, four
beams ±X / ±Y; 0.40 m joint block, `V_joint = 0.064 m³`). Members are elastic
(`E = 30 GPa`), so the joint is the only nonlinear element; the three springs
are elastic-perfectly-plastic, each yielding at the KLS peak shear-equivalent
moment.

## The KLS strength model

The simplified two-parameter model of Kim & LaFave (2009) predicts the peak
joint shear stress

```
τ_max = 0.483 · BI^0.3 · f′c^0.75   (MPa)
```

where `BI = (ρ_b · f_yb) / f′c` is the beam reinforcement index, and the
in-plane geometry factor `JP` (1.0 interior / 0.75 exterior / 0.5 knee) is taken
from Kim & LaFave (2008). Only the peak is implemented (see `capacity.md`);
the post-peak envelope needs the digitised database.

## Comparison — first row (published formula)

For the default specimen (f′c = 30 MPa, `BI = 0.15`, interior), `τ_max = 3.50
MPa` and `M_peak = τ_max · V_joint = 224.3 kN·m`. A monotonic push in each
orthogonal direction drives one shear plane (push +X → the x′z′ spring; push +Y
→ the y′z′ spring), and each dominant spring plateaus at `M_peak`, so the
recovered peak shear stress equals `τ_max` in both directions.

| direction | driven spring | peak spring moment (kN·m) | peak shear stress (MPa) | KLS τ_max (MPa) |
|---|---|---|---|---|
| +X | 1 (x′z′ plane) | 224.3 | 3.50 | 3.50 |
| +Y | 0 (y′z′ plane) | 224.3 | 3.50 | 3.50 |

Two caveats bound this first row:

1. **It validates the element, not the formula.** The springs are seeded *from*
   KLS and yield exactly at `τ_max · V_joint`, so the recovered peak equals
   `τ_max` by construction. What is exercised is the element's build-and-run
   behaviour (previously blocked by an upstream `OPS_Joint3D` binding bug — a
   one-line `== 12 → == 0` fix, OpenSees/OpenSees PR #1882 pending), the shear-equivalent-moment
   mapping, and the independent bidirectional response.
2. **Peak only.** The elastic-perfectly-plastic spring captures the peak KLS
   predicts, but no post-peak degradation.

## Status and next steps

- ✅ The `Joint3D` element builds and runs (local OpenSeesPy rebuild; upstream
  OpenSees/OpenSees PR #1882 pending), responding independently in the two shear planes —
  `tests/test_joint3d_bidirectional.py`, `tests/test_kim_lafave_song_joint.py`.
- ✅ The KLS peak-strength anchor landed (`capacity/kim_lafave_song.py`).
- ✅ First row closes against the published formula (`τ_max = 3.50 MPa`, both
  directions) — `benchmarks/kim_lafave_song_joint.py` →
  `docs/assets/kim_lafave_song/kim_lafave_song_metrics.json`, reported by
  `papers/kim_lafave_song_joint.qmd`.
- 🚧 **Deferred** — the digitised 341-joint database scatter.  The NSEL Report
  020 Appendix A table lists each subassemblage's *experimental* shear
  stress/strain and a few joint parameters (`Ash` ratio, transverse-beam count,
  eccentricity), but **not** the model inputs (`BI`/`f′c`), so a digitised point
  cannot be recomputed from the formula — the cross-check would be circular.
  The prepared image and its axis scaling remain under
  `docs/assets/kim_lafave_song/`.
- ✅ **Experimental anchor landed** — the Melo/Pohoryles C-noSLT benchmark
  (`melo_joint_benchmark.md`) compares `Joint3D` against the measured lateral
  strength: the element predicts 57.6 kN versus the measured `Fmax = 45.2 kN`,
  an overprediction of 27.5 %.  This is an experimental *comparison*, not a
  validation — the measured strength is not closed against or reproduced, so
  the deferred database scatter remains the validation target.
