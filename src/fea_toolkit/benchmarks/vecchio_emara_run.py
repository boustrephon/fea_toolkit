"""Manifest generator for the Vecchio & Emara pushover report.

Runs the three model-fidelity passes of the Vecchio & Emara (1992) frame
(flexure-only ``dispBeamColumn`` → ``forceBeamColumn`` → ``forceBeamColumn`` +
rigid joint end zones) and writes the committed metrics manifest consumed by
``papers/vecchio_emara_pushover.qmd``.  The report reads the manifest, so it
renders without OpenSees; this module is the only place the analyses run.

Run::

    python -m fea_toolkit.benchmarks.vecchio_emara_run
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import openseespy.opensees as ops

from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

from .rc_frames import (
    VECCHIO_EMARA_BENCH_CONFIG,
    VECCHIO_EMARA_EXP_PEAK_SHEAR,
    VECCHIO_EMARA_EXP_SECANT_AT_YIELD,
    VECCHIO_EMARA_HAND_FIRST_YIELD,
    make_vecchio_emara_frame,
)

_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "vecchio_emara"

# The three model-fidelity passes, keyed by a stable report identifier.
PASSES = {
    "pass1_disp": {"label": "Pass 1 — dispBeamColumn (centreline)", "overrides": {}},
    "pass2_force": {
        "label": "Pass 2 — forceBeamColumn",
        "overrides": {"fiber_element_type": "forceBeamColumn", "aggregate_shear": True},
    },
    "pass3_rigid": {
        "label": "Pass 3 — forceBeamColumn + rigid end zones",
        "overrides": {
            "fiber_element_type": "forceBeamColumn",
            "rigid_end_zones": True,
            "rigid_link_mpc": True,
        },
    },
}

# Independent published analysis of the same specimen (Kotsovos & Zygouris 2019).
KOTSOVOS_PEAK = 300.0  # kN


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "vecchio_emara_metrics.json"


def _check_pushover(results: dict, max_disp: float) -> None:
    """Raise if a pushover did not converge and reach ``max_disp``.

    A non-converged or truncated push must not feed its partial curve into the
    metrics or the committed manifest.
    """
    if any(s != 0 for s in results["status"]):
        raise RuntimeError("pushover failed to converge at every step")
    d = np.asarray(results["control_disp"], dtype=float)
    if d.size == 0 or abs(float(d[-1]) - max_disp) > 1e-6:
        raise RuntimeError(f"pushover stopped at {float(d[-1]):.4f} m, expected {max_disp} m")


def _run_pushover(overrides: dict) -> dict:
    """Run the 62-step push to 155 mm at Level 2 and return the result dict.

    Raises :class:`RuntimeError` if the push fails to converge or reach the
    155 mm endpoint, so :func:`write_manifest` never publishes a partial result.
    """
    cfg = dict(VECCHIO_EMARA_BENCH_CONFIG)
    cfg.update(overrides)
    mesh = preprocess_model(make_vecchio_emara_frame(), cfg)
    builder = AnalysisBuilder(mesh, cfg)
    try:
        res = builder.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=5,
            max_disp=0.155,
            num_steps=62,
            print_progress=False,
        )
        _check_pushover(res, max_disp=0.155)
        return res
    finally:
        ops.wipe()


def write_manifest() -> dict:
    """Run the three passes and write the JSON manifest."""
    models = {}
    for key, spec in PASSES.items():
        ops.wipe()
        res = _run_pushover(spec["overrides"])
        d = np.asarray(res["control_disp"], dtype=float)
        v = np.asarray(res["base_shear"], dtype=float)
        peak = float(np.max(v))
        v50 = float(np.interp(0.050, d, v))
        k50 = v50 / 0.050  # kN/m
        models[key] = {
            "label": spec["label"],
            "peak_kN": peak,
            "peak_ratio": peak / VECCHIO_EMARA_EXP_PEAK_SHEAR,
            "secant_kN_per_m": k50,
            "secant_ratio": k50 / VECCHIO_EMARA_EXP_SECANT_AT_YIELD,
            "curve": {
                "disp_mm": [x * 1000.0 for x in d],
                "base_shear_kN": list(v),
            },
        }

    manifest = {
        "experimental": {
            "peak_kN": VECCHIO_EMARA_EXP_PEAK_SHEAR,
            "secant_kN_per_m": VECCHIO_EMARA_EXP_SECANT_AT_YIELD,
            "first_yield_kN": VECCHIO_EMARA_HAND_FIRST_YIELD,
        },
        "kotsovos": {
            "peak_kN": KOTSOVOS_PEAK,
            "peak_ratio": KOTSOVOS_PEAK / VECCHIO_EMARA_EXP_PEAK_SHEAR,
        },
        "models": models,
    }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


if __name__ == "__main__":
    write_manifest()
    print(f"wrote {manifest_path()}")
