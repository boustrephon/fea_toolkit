---
status: partial
title: Melo full-scale RC joint benchmark (C-noSLT, Joint3D)
tags: [benchmark, rc, joint, opensees, capacity]
related: [kim_lafave_song_benchmark.md, lowes_altoontash_benchmark.md, benchmark_roadmap.md, capacity.md, rc_joint_model.md]
category: benchmark
---

# Melo full-scale RC joint benchmark (C-noSLT, Joint3D)

⚠️ Partial — the strength inputs (BI, τ_jh,exp, the KLS peak) close against the
published specimen; the `Joint3D` build-and-run rows are gated on the upstream
`OPS_Joint3D` no-damage binding fix, so their experimental comparison is
provisional until the fixed wheel is available.

## Scope

This benchmark validates the **bidirectional `Joint3D`** element
(Altoontash & Deierlein 2004) against a **real joint-shear-failing experiment**:
the **C-noSLT** control specimen of the Melo / Pohoryles full-scale interior RC
beam-column joint campaign (Pohoryles et al. 2018, *J. Compos. Constr.*
22:04018027; Pohoryles et al. 2021, *Eng. Struct.* 234:111991; Melo et al. 2021,
*MethodsX* 8:101409).  It is the first benchmark to close `Joint3D` against an
**experimental lateral strength** (`Fmax = 45.2 kN`) rather than the circular
seed-and-read used in `kim_lafave_song_benchmark.md`.

C-noSLT is the ideal first experimental anchor for the element:

- **planar cruciform** (two beams, two columns, no slab, no transverse beam) — a
  `Joint3D` with the two ±Y faces empty is exactly its topology;
- **joint-shear governed** — it carries the pre-1970 REBA deficiency (no joint
  transverse reinforcement, light beam steel), so it fails in *joint shear*
  rather than in the beams or columns;
- **fully documented** geometry, reinforcement and material strengths.

## The specimen

| quantity | value |
|---|---|
| column | 300 × 300 mm |
| beam | 300 × 450 mm |
| joint block volume `V_joint = b_c·h_b·h_c` | 0.0405 m³ |
| column half-height / beam half-span | 1.50 m / 2.00 m |
| concrete `f′c` | 29.6 MPa |
| beam longitudinal steel | 7 Ø12, `f_yb = 450 MPa` |
| axial load `N1` | 425 kN |
| measured peak lateral force `Fmax` | 45.2 kN |

## The comparison — two levels

The benchmark separates the element's mechanics from the strength model, so a
mismatch is attributed to the right layer.

### 1. Element mechanics

The spring is seeded with the **experimental** peak shear-equivalent moment
`M_peak = τ_jh,exp · V_joint`, and the model must recover `Fmax ≈ 45.2 kN`.  The
experimental joint shear stress is derived from the measured lateral force via
the reported MethodsX equilibrium (Eqs. 8–11): beam reactions
`R_br = ¾F_l − N2/2`, `R_bl = −¾F_l − N2/2` (with `N2 = 25 kN`), the joint shear
force `V_jh = (M_b1 + M_b2)/jd − V_col` with `jd = 0.75·h_b`, and
`τ_jh = V_jh/(b_c·h_c)`:

```
τ_jh,exp = 3.63 MPa   (from Fmax = 45.2 kN)
M_peak    = τ_jh,exp · V_joint = 146.9 kN·m
```

Seeding the element with 146.9 kN·m and recovering 45.2 kN exercises the
element's kinematics and force transfer — the joint block's strength correctly
becoming the frame's lateral strength.

### 2. Strength model

The Kim–LaFave–Song simplified peak (`capacity/kim_lafave_song.py`,
`τ_max = 0.483·BI^0.3·f′c^0.75`) is compared against `τ_jh,exp`.  The beam
reinforcement index uses the NSEL Report 020 §4.3.1.3 definition — `ρ_b` is the
*total* beam bar area over the **gross** beam section, `BI = ρ_b·f_yb/f′c`:

```
ρ_b    = 7 · 113.1 mm² / (300 · 450 mm²) = 0.00586
BI     = 0.00586 · 450 / 29.6 = 0.089
τ_max  = 0.483 · 0.089^0.3 · 29.6^0.75 = 2.97 MPa
τ_max / τ_jh,exp = 0.82
```

C-noSLT sits **below** the KLS calibration range (database `BI` 0.17–1.08) and
carries **no** joint transverse reinforcement, so the simplified model is
expected to under-predict (~18 %).  The full NSEL Report 020 model (Eq. 5.21),
which adds the joint-transverse-reinforcement term and the "virtual"
`JI = 0.0139` for unconfined joints, is the documented refinement — see
`benchmark_roadmap.md`.

## The model

The cruciform is built in `benchmarks/melo_joint.py` as a planar 3D model
(`ndm=3`, `ndf=6`): two elastic columns ±Z and two elastic beams ±X framing into
a 6-face `Joint3D`; the ±Y faces (where transverse beams would sit) are empty and
carry only the out-of-plane restraint.  The three rotational springs are
elastic-perfectly-plastic, each yielding at the seeded `M_peak`.  The column base
is pinned and the beam tips rollered; the column top is pushed laterally.

The model's base shear is recovered from the beam-tip roller reactions (the
column's own reported shear is corrupted by the joint's rigid-link MPCs — the
same convention as `lowes_altoontash_cruciform.py`).

## Status and next steps

- ✅ Strength inputs land and are unit-tested without OpenSees
  (`beam_reinforcement_index`, `kls_tau_max_pa`,
  `experimental_joint_shear_stress_pa`) — `tests/test_melo_joint.py`.
- ✅ `τ_jh,exp = 3.63 MPa` vs `τ_max = 2.97 MPa` (ratio 0.82) — the KLS
  under-prediction for an out-of-range, unconfined joint is quantified.
- 🚧 The two `Joint3D` build rows (recover the seed moment; recover
  `Fmax ≈ 45.2 kN`) *xfail* on a stock wheel pending the upstream `OPS_Joint3D`
  no-damage binding fix (PR #178), exactly as in `kim_lafave_song_benchmark.md`.
- 🚧 On the fixed wheel: validate the base-shear sign/lever-arm convention and
  tighten the provisional 25 % tolerance on the `Fmax` comparison.
- 🚧 The **joint + slab** specimens (C1, C-EC8) are the follow-on, exercising the
  slab/transverse-beam faces that C-noSLT leaves empty.
