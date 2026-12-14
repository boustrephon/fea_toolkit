---
status: partial
title: Melo full-scale RC joint benchmark (C-noSLT, Joint3D)
tags: [benchmark, rc, joint, opensees, capacity]
related: [kim_lafave_song_benchmark.md, lowes_altoontash_benchmark.md, benchmark_roadmap.md, capacity.md, rc_joint_model.md]
category: benchmark
---

# Melo full-scale RC joint benchmark (C-noSLT, Joint3D)

⚠️ Partial — the strength inputs (BI, τ_jh,exp, the KLS peak) close against the
published specimen, and the `Joint3D` build-and-run rows now run on the
locally-fixed wheel (upstream OpenSees/OpenSees PR #1882 pending): the element recovers the seeded
shear-equivalent moment exactly but over-predicts `Fmax` by 27.5 % (the
`τ·V_joint` lever vs the MethodsX lever).

## Scope

This benchmark compares the **bidirectional `Joint3D`** element
(Altoontash & Deierlein 2004) against a **real joint-shear-failing experiment**:
the **C-noSLT** control specimen of the Melo / Pohoryles full-scale interior RC
beam-column joint campaign (Pohoryles et al. 2018, *J. Compos. Constr.*
22:04018027; Pohoryles et al. 2021, *Eng. Struct.* 234:111991; Melo et al. 2021,
*MethodsX* 8:101409).  It is the first benchmark to compare `Joint3D` against an
**experimental lateral strength** (`Fmax = 45.2 kN`) rather than the circular
seed-and-read used in `kim_lafave_song_benchmark.md`: the element predicts
57.6 kN versus the measured 45.2 kN, an overprediction of 27.5 %, so this is an
experimental *comparison*, not a validation of the measured strength.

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
`M_peak = τ_jh,exp · V_joint`.  The model recovers the seeded spring moment
exactly (the element's seed→recover property) but produces a lateral force
`F = M_peak/(H_col − h_b) = 57.6 kN`, which is **1.275×** the measured
`Fmax = 45.2 kN`.  The experimental joint shear stress is derived from the
measured lateral force via the reported MethodsX equilibrium (Eqs. 8–11): beam
reactions `R_br = ¾F_l − N2/2`, `R_bl = −¾F_l − N2/2` (with `N2 = 25 kN`), the
joint shear force `V_jh = (M_b1 + M_b2)/jd − V_col` with `jd = 0.75·h_b`, and
`τ_jh = V_jh/(b_c·h_c)`:

```
τ_jh,exp = 3.63 MPa   (from Fmax = 45.2 kN)
M_peak    = τ_jh,exp · V_joint = 146.9 kN·m
```

The 27.5 % over-prediction is the element's shear-equivalent-moment lever arm:
`M = τ·V_joint` carries the joint-depth lever `h_b`, which in this cruciform maps
to a lateral-force lever of `H_col − h_b = 2.55 m`, whereas the MethodsX
equilibrium's effective lever is `2·L_b − h_c − h_b = 3.25 m` (ratio 1.275).  The
`Joint3D` element's `τ·V_joint` convention therefore over-predicts the cruciform's
lateral strength, motivating the full NSEL Report 020 model (Eq. 5.21)
refinement (see "Status and next steps").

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
- ✅ Fixed-wheel run (2026-12-11) — `write_manifest()` →
  `docs/assets/melo_joint/melo_joint_metrics.json`; the two `Joint3D` build
  rows now run on the locally-fixed wheel: the seeded spring moment is recovered
  exactly (146.9 kN·m), and the base shear recovers `M_joint/(H_col − h_b) =
  57.6 kN` — **1.275×** `Fmax = 45.2 kN`.  The base-shear sign/lever-arm
  convention is validated.  The rows still *xfail* on a stock wheel pending
  upstream OpenSees/OpenSees PR #1882.

**Remaining.**

1. ✅ ~~Run `write_manifest()` on the fixed wheel → commit the manifest, tighten
   the `Fmax` tolerance, validate the base-shear convention~~ — landed
   2026-12-11: the provisional 25 % tolerance resolved to a documented **1.275×**
   factor rather than a tighter band.
2. ✅ Standalone `papers/melo_joint.qmd` + `references.bib` entries for
   Pohoryles 2021 (*Eng. Struct.* 234:111991) / Melo 2021 (*MethodsX* 8:101409) —
   landed 2026-12-12.
3. ✅ The **joint + slab** specimens (C1, C-EC8) — exercising the slab/transverse-beam
   faces that C-noSLT leaves empty.  The six-face build-and-run landed 2026-12-12;
   the nonlinear fibre-section model (`build_nonlinear_joint`) builds but its
   pushover is §3.13-blocked (near-singular tangent).  The section-level
   moment-capacity check (`section_fmax_kn`, the quick neutral-axis sweep) landed
   2026-12-12: **C1 = 70.9 kN** (column-hinging, 1.12× the measured 63.1 kN) and
   **C-EC8 = 109.1 kN** (beam-hinging, 0.88× the measured 123.9 kN — the gap is
   the untabulated slab reinforcement).  Documented by `papers/melo_slab_joint.qmd`
   and the committed section manifest `docs/assets/melo_slab_joint/melo_slab_joint_section_metrics.json`
   (regenerated by `write_section_manifest()`, pure Python — no OpenSees).
