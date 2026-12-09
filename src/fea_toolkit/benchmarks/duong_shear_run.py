"""Manifest generator for the Duong shear-critical frame report.

Computes the simplified-MCFT member capacity, runs the mode-of-failure
reporter, and runs three pushovers (flexure-only, auto MCFT backbone, explicit
empirical backbone) of the Duong, Sheikh & Vecchio (2007) frame, writing the
committed metrics manifest consumed by ``papers/duong_shear_critical.qmd``.
The report reads the manifest, so it renders without OpenSees.

Run::

    python -m fea_toolkit.benchmarks.duong_shear_run
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import openseespy.opensees as ops

from fea_toolkit.capacity.shear_capacity import (
    member_shear_capacity,
    report_shear_failure,
    shear_backbone,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

from .rc_frames import DUONG_BENCH_CONFIG, DUONG_EXP_PEAK, make_duong_frame

_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "duong_shear"


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "duong_shear_metrics.json"


def _empirical_backbone(v_n: float = 200.0) -> dict:
    """Explicit trilinear backbone with peak ``v_n`` (kN).

    The default peak (200 kN) is the effective shear capacity implied by the
    experimental stage-1 failure (≈ 220 kN lateral load on the first-storey
    beam) — a Kotsovos-type capacity, deliberately lower than the
    simplified-MCFT value (≈ 295 kN) so the beam's shear failure engages
    during the push.  See ``docs/shear_failure_modelling.md``.
    """
    gav = 13.069e6 * (5.0 / 6.0) * 0.12
    v_cr, v_r = 150.0, 40.0
    g_cr = v_cr / gav
    g_n = g_cr + (v_n - v_cr) / (0.03 * gav)
    g_r = g_n + (v_n - v_r) / (0.05 * gav)
    return {"v_cr": v_cr, "g_cr": g_cr, "v_n": v_n, "g_n": g_n, "v_r": v_r, "g_r": g_r}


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


def _run_pushover(
    cfg: dict, max_disp: float = 0.08, num_steps: int = 40, record_forces: bool = False
):
    """Build + pushover; returns ``(builder, results)``.

    Raises :class:`RuntimeError` if the push fails to converge or reach
    ``max_disp``, so :func:`write_manifest` never publishes a partial result.
    """
    mesh = preprocess_model(make_duong_frame(), cfg)
    builder = AnalysisBuilder(mesh, cfg)
    try:
        builder.build_domain()
        tip = mesh.nodes["5"].node_tag
        results = builder.run_pushover_analysis(
            {"DEAD": 1.0},
            lateral_load_type="point",
            lateral_point_nodes=[tip],
            lateral_direction="X",
            control_node_tag=tip,
            max_disp=max_disp,
            num_steps=num_steps,
            print_progress=False,
            record_element_forces=record_forces,
        )
        _check_pushover(results, max_disp)
        return builder, results
    finally:
        ops.wipe()


def _curve(results: dict) -> dict:
    d = np.asarray(results["control_disp"], dtype=float)
    v = np.asarray(results["base_shear"], dtype=float)
    return {"disp_mm": [x * 1000.0 for x in d], "base_shear_kN": list(v)}


def _mcfT_capacity() -> dict:
    """Simplified-MCFT capacity of the first-storey beam (pure Python)."""
    md = make_duong_frame()
    sec = md.sections["BEAM"]
    concrete = md.materials["C43"]
    rebar = md.materials["RebarL"]
    tie = md.materials["RebarT"]
    bb = shear_backbone(sec, concrete, rebar=rebar, tie=tie, units=md.units)
    # The backbone's peak (``v_n``) is evaluated at the longitudinal steel's
    # first-yield strain (flexure-shear interaction, no demand forces).  Report
    # the concrete and steel contributions at that same strain state, so the
    # displayed V_c + V_s is consistent with the backbone capacity rather than
    # mixing in values from a different demand input.
    fy = float(getattr(rebar, "Fy", 0.0) or 0.0)
    es = float(getattr(rebar, "E_mod", 0.0) or 0.0)
    eps_y = fy / es if fy > 0.0 and es > 0.0 else None
    cap = member_shear_capacity(
        sec, concrete, rebar=rebar, tie=tie, units=md.units, epsilon_x=eps_y
    )
    return {
        "backbone_vn_kN": bb["v_n"],
        "v_cr_kN": bb["v_cr"],
        "v_r_kN": bb["v_r"],
        "vc_kN": cap.vc,
        "vs_kN": cap.vs,
    }


def write_manifest() -> dict:
    """Run the capacity model, the reporter and the three pushovers."""
    ops.wipe()
    # ── Failure-mode reporter (needs per-step element forces) ──────
    builder, results = _run_pushover(
        dict(DUONG_BENCH_CONFIG), max_disp=0.08, num_steps=30, record_forces=True
    )
    report = report_shear_failure(builder, results)
    ops.wipe()

    # ── Three pushovers: flexure-only, auto MCFT, explicit backbone ──
    flex_cfg = dict(DUONG_BENCH_CONFIG)
    auto_cfg = dict(DUONG_BENCH_CONFIG, aggregate_shear="nonlinear")
    explicit_cfg = dict(
        DUONG_BENCH_CONFIG,
        aggregate_shear="nonlinear",
        shear_backbone=_empirical_backbone(200.0),
    )

    peaks = {}
    curves = {}
    for key, cfg in (
        ("flexure_only", flex_cfg),
        ("auto_mcft", auto_cfg),
        ("explicit_backbone", explicit_cfg),
    ):
        ops.wipe()
        _b, res = _run_pushover(cfg, max_disp=0.08, num_steps=40)
        curves[key] = _curve(res)
        v = np.asarray(res["base_shear"], dtype=float)
        peaks[key] = float(np.max(v))

    # Post-peak drop of the explicit backbone (shear failure).
    v = np.asarray(curves["explicit_backbone"]["base_shear_kN"], dtype=float)
    peak_i = int(np.argmax(v))
    tail = v[peak_i + 3 :]
    drop = float((v[peak_i] - min(tail)) / v[peak_i]) if len(tail) else 0.0

    models = {
        "flexure_only": {"peak_kN": peaks["flexure_only"], "curve": curves["flexure_only"]},
        "auto_mcft": {"peak_kN": peaks["auto_mcft"], "curve": curves["auto_mcft"]},
        "explicit_backbone": {
            "peak_kN": peaks["explicit_backbone"],
            "peak_ratio": peaks["explicit_backbone"] / DUONG_EXP_PEAK,
            "post_peak_drop_pct": drop * 100.0,
            "curve": curves["explicit_backbone"],
        },
    }

    manifest = {
        "experimental": {"peak_kN": DUONG_EXP_PEAK},
        "mcfT_capacity": _mcfT_capacity(),
        "reporter": {
            "governing_elem": report.governing_elem,
            "governing_dcr": report.governing_dcr,
        },
        "models": models,
    }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


if __name__ == "__main__":
    write_manifest()
    print(f"wrote {manifest_path()}")
