"""Tests for :func:`run_nonlinear_dynamic_analysis` (the orchestrator).

The native transient *runner* itself is covered by
``tests/test_runner_dynamic.py``; this module covers the orchestration layer
that wraps it — chiefly the failure path (``converged_steps == 0`` →
``metadata["error"]``) and the modal-period plumbing.
"""

import numpy as np
import pytest

from examples.sample_model import make_rc_frame_3d
from fea_toolkit.analysis.base import AnalysisResult
from fea_toolkit.analysis.nonlinear_dynamic import run_nonlinear_dynamic_analysis
from fea_toolkit.opensees.preprocessor import preprocess_model

_CFG = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}


def _fake_transient_result(converged_steps: int) -> dict:
    """A minimal ``run_transient_analysis`` return for the orchestrator.

    The orchestrator reads a fixed key set off this dict (``times``,
    ``displacements``, ``velocities``, ``accelerations``, ``base_shear``, the
    peak reductions, ``converged_steps`` and the two Rayleigh periods); the
    values here are inert except ``converged_steps`` and the
    ``peak_displacement`` failure sentinel.
    """
    return {
        "times": np.arange(converged_steps) * 0.005,
        "displacements": {1: np.zeros((converged_steps, 3))},
        "velocities": {},
        "accelerations": {},
        "base_shear": np.zeros(converged_steps),
        "peak_displacement": 0.0 if converged_steps == 0 else 0.1,
        "peak_base_shear": 0.0,
        "peak_plastic_rotation": 0.0,
        "max_dissipated_energy": 0.0,
        "num_yielded_hinges": 0,
        "converged_steps": converged_steps,
        "period_1": 1.0,
        "period_2": 0.5,
    }


def _modal_result() -> AnalysisResult:
    return AnalysisResult(
        name="Modal",
        analysis_type="ModalAnalysis",
        data={"periods": [1.0, 0.5]},
    )


@pytest.fixture
def mesh():
    """A preprocessed RC frame — the heavy build is monkeypatched away below."""
    from openseespy.opensees import wipe

    wipe()
    yield preprocess_model(make_rc_frame_3d(), dict(_CFG))
    wipe()


def _patch_runner(monkeypatch, converged_steps: int) -> None:
    """Script the heavy builder methods out of the orchestrator's path."""
    import fea_toolkit.opensees.analysis_builder as ab

    monkeypatch.setattr(ab.AnalysisBuilder, "rebuild_with_fiber_sections", lambda self: None)
    monkeypatch.setattr(
        ab.AnalysisBuilder,
        "run_transient_analysis",
        lambda self, *args, **kwargs: _fake_transient_result(converged_steps),
    )


def test_failure_path_records_metadata_error(monkeypatch, mesh):
    """``converged_steps == 0`` surfaces a non-``None`` ``metadata["error"]``.

    A transient that cannot take even its first step is a hard failure, not a
    collapse: consumers must check ``metadata["error"]`` before trusting the
    peaks (``peak_displacement`` is the runner-failure sentinel of 0.0).
    """
    _patch_runner(monkeypatch, 0)

    result = run_nonlinear_dynamic_analysis(
        mesh, _modal_result(), ground_motion_file="unused", accel=np.zeros(10)
    )

    assert result.data["converged_steps"] == 0
    assert result.data["peak_displacement"] == 0.0
    assert result.metadata["error"] is not None


def test_success_path_has_no_error(monkeypatch, mesh):
    """A converged run leaves ``metadata["error"]`` as ``None``."""
    _patch_runner(monkeypatch, 3)

    result = run_nonlinear_dynamic_analysis(
        mesh, _modal_result(), ground_motion_file="unused", accel=np.zeros(3)
    )

    assert result.data["converged_steps"] == 3
    assert result.metadata["error"] is None
