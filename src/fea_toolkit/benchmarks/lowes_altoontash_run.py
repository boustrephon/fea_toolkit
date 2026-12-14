"""Manifest generator for the Lowes--Altoontash joint report.

Computes the monotonic pushover backbones, the reversed-cyclic hysteresis and
the PEER 2003/10 hysteresis-shape metrics for the four joint models (rigid,
rotational, composed, native), and writes a JSON manifest consumed by
``papers/lowes_altoontash_joint.qmd``.  The report reads the manifest, so it
renders without OpenSees; this module is the only place the analyses run.

Run::

    python -m fea_toolkit.benchmarks.lowes_altoontash_run
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import openseespy.opensees as ops

from .lowes_altoontash_cruciform import (
    BASE_SHEAR_H_COL,
    hysteresis_metrics,
    pushover_backbone,
    run_cyclic,
)

# ── Output paths ──
_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "lowes_altoontash"
_DIGITISED_NPZ = _ASSETS / "pr1_unit1_digitised.npz"

JOINT_TYPES = ("rigid", "rotational", "composed", "native")

# Published Park--Ruitong Unit 1 targets (Mitra & Lowes 2004, Table 2).
PUBLISHED = {
    "max_strength_kN": 80.3,
    "initial_stiffness_kN_per_mm": 2.33,
    "unloading_stiffness_kN_per_mm": 1.15,
    "nominal_strength_kN": 70.0,
}


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "lowes_altoontash_metrics.json"


def _downsample(xs, ys, step):
    return xs[::step], ys[::step]


def _digitised_metrics() -> dict[str, float]:
    """Peak and pinching ratio from the committed digitised Unit 1 points.

    The pinching ratio uses the same rule as :func:`hysteresis_metrics`: the
    strength at the reloading zero-drift crossing of the *maximum-amplitude*
    cycle, interpolated between the two samples that bracket zero (or the exact
    zero-drift sample when one exists) — not the smallest near-zero force across
    the full history.
    """
    arr = np.load(_DIGITISED_NPZ)
    drift, load = arr["drift"], arr["load"]
    peak = float(np.abs(load).max())

    n = len(drift)
    max_amp = float(np.abs(drift).max())
    last_pos = max(i for i in range(n) if drift[i] > 0.98 * max_amp)
    neg = max(i for i in range(last_pos) if drift[i] < -0.98 * max_amp)

    pinch_force = 0.0
    for i in range(neg, last_pos):
        if drift[i] == 0.0:
            pinch_force = abs(load[i])
            break
        if drift[i - 1] < 0 < drift[i]:
            t = -drift[i - 1] / (drift[i] - drift[i - 1])
            pinch_force = abs(load[i - 1] + t * (load[i] - load[i - 1]))
            break
    pinching = float(pinch_force / peak) if peak else float("nan")
    return {"peak_kN": peak, "pinching_ratio": pinching}


def write_manifest() -> dict:
    """Compute the three joint models' response and write the JSON manifest."""
    models = {}
    for joint_type in JOINT_TYPES:
        ops.wipe()
        drifts, shears, peak = pushover_backbone(ops, joint_type, dmax=60.0, dstep=0.5)
        ops.wipe()
        d_c, s_c, peak_c = run_cyclic(ops, joint_type, peaks=(10.0, 30.0, 60.0), dstep=0.1)
        ops.wipe()
        m = hysteresis_metrics(d_c, s_c)
        md, ms = _downsample([d * 100.0 for d in d_c], list(s_c), 3)
        models[joint_type] = {
            "monotonic_peak_kN": peak,
            "cyclic_peak_kN": peak_c,
            "initial_stiffness_kN_per_mm": m["initial_stiffness"],
            "unloading_stiffness_kN_per_mm": m["unloading_stiffness"],
            "pinching_ratio": m["pinching_ratio"],
            "energy_per_cycle_kNmm": m["energy_per_cycle"],
            "equivalent_damping": m["equivalent_damping"],
            "monotonic": {
                "drift_pct": [d * 100.0 for d in drifts],
                "base_shear_kN": list(shears),
            },
            "hysteresis": {"drift_pct": md, "base_shear_kN": ms},
        }

    manifest = {
        "published": PUBLISHED,
        "digitised": _digitised_metrics(),
        "h_col_mm": BASE_SHEAR_H_COL,
        "models": models,
    }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


# ── Full-amplitude cyclic (Fig 16a overlay) ──
# The Park--Ruitong Unit 1 test was driven to ~5.5 % drift (~135 mm column-top
# displacement); the metric cycles in the manifest stop at 60 mm for speed.
# This separate run extends the reversed-cyclic protocol out to the experiment's
# amplitude for the two joint models overlaid on the published figure.
FULL_CYCLIC_PEAKS = (10.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0, 105.0, 120.0, 135.0)
_FULL_CYCLIC_JSON = _ASSETS / "pr1_full_cyclic.json"


def full_cyclic_path() -> Path:
    """Return the committed full-amplitude cyclic response path."""
    return _FULL_CYCLIC_JSON


def write_full_cyclic(
    joint_types: tuple[str, ...] = ("composed", "native"),
    peaks: tuple[float, ...] = FULL_CYCLIC_PEAKS,
) -> dict:
    """Run the reversed-cyclic protocol out to the experiment's amplitude.

    Computes the signed hysteresis (drift % and reaction base shear, kN) for the
    given joint models and writes a JSON asset consumed by ``fig-digitised`` in
    the report.  Kept separate from :func:`write_manifest` so the metric cycles
    stay fast.
    """
    out = {}
    for joint_type in joint_types:
        ops.wipe()
        drifts, shears, _peak = run_cyclic(ops, joint_type, peaks=peaks, dstep=0.1)
        ops.wipe()
        md, ms = _downsample([d * 100.0 for d in drifts], list(shears), 5)
        out[joint_type] = {"drift_pct": md, "base_shear_kN": ms}
    _ASSETS.mkdir(parents=True, exist_ok=True)
    _FULL_CYCLIC_JSON.write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    write_manifest()
    print(f"wrote {manifest_path()}")
    write_full_cyclic()
    print(f"wrote {full_cyclic_path()}")
