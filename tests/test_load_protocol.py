"""The ``LoadProtocol`` dataclasses and the wind force-history IO reader, Qt-free.

Exercises :func:`fea_toolkit.model.load_protocol.load_force_history` — the
wind / machinery force-history source (IO, not engine) — and the codec
round-trip of the dense ``force_history`` / ``dt`` fields added to
:class:`~fea_toolkit.model.load_protocol.ForceProtocol`.
"""

import pytest

from fea_toolkit.model import CurveSegment, ForceProtocol, expand_curve, load_force_history


def _write(tmp_path, text: str):
    path = tmp_path / "wind_history.csv"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_load_force_history_reads_a_two_column_file(tmp_path):
    path = _write(
        tmp_path,
        "# wind force history (base shear, kN)\ntime,force\n0.0,0.0\n0.1,1.5\n0.2,2.5\n0.3,1.0\n",
    )
    proto = load_force_history(path)
    assert isinstance(proto, ForceProtocol)
    assert proto.name == "Wind"
    assert proto.analysis_kind == "transient"
    assert proto.kind == "force"
    assert proto.force_history == pytest.approx([0.0, 1.5, 2.5, 1.0])
    assert proto.dt == pytest.approx(0.1)


def test_load_force_history_scales_and_overrides_dt(tmp_path):
    path = _write(tmp_path, "0.0 1.0\n1.0 2.0\n2.0 3.0\n")
    proto = load_force_history(path, name="Machinery", scale=2.0, dt=0.5)
    assert proto.name == "Machinery"
    assert proto.force_history == pytest.approx([2.0, 4.0, 6.0])
    assert proto.dt == pytest.approx(0.5)


def test_load_force_history_raises_without_parseable_samples(tmp_path):
    path = _write(tmp_path, "time force\n# nothing here\n")
    with pytest.raises(ValueError, match="no parseable"):
        load_force_history(path)


def test_force_protocol_history_round_trips_through_the_codec():
    from fea_toolkit.io.model_codec import dict_to_model, model_to_dict

    proto = ForceProtocol(
        name="Wind",
        analysis_kind="transient",
        force_history=[0.0, 1.0, -1.0, 0.5],
        dt=0.05,
    )
    restored = dict_to_model(model_to_dict(proto))
    assert restored == proto


# ═══════════════════════════════════════════════════════════════
# The cyclic regression gate (OpenSees-free — deterministic)
# ═══════════════════════════════════════════════════════════════


def test_expand_curve_traces_the_ladder_peaks_with_no_unload():
    """The ``SP`` + ``Path`` ladder expansion hits each peak exactly.

    This is the fast, deterministic half of the cyclic regression gate
    (``docs/analysis_framework.md`` §4 D2): the prescribed-displacement series
    must reach each leg's terminal ``value`` with no intermediate unloading —
    the property that makes the reversing push trace the requested ladder rather
    than snapping back to an earlier integrator state.  The full solve-side
    assertion lives in ``test_melo_slab_joint.py::test_six_face_joint3d_cyclic_hysteresis``.
    """
    curve = [CurveSegment(0.005, 10), CurveSegment(-0.005, 20), CurveSegment(0.010, 20)]
    times, values = expand_curve(curve)

    assert len(times) == len(values) == 1 + 10 + 20 + 20  # 51
    assert times == list(range(51))

    # Each leg's boundary lands exactly on its requested peak.
    assert values[10] == pytest.approx(0.005)
    assert values[30] == pytest.approx(-0.005)
    assert values[50] == pytest.approx(0.010)

    # The overall envelope traces the ladder — no excursion past a peak.
    assert max(values) == pytest.approx(0.010)
    assert min(values) == pytest.approx(-0.005)
    assert values[0] == 0.0


def test_expand_curve_is_monotonic_within_each_leg():
    """Between two leg boundaries the series moves monotonically toward the peak.

    A reversing leg must not dip back toward its starting value part-way: the
    first half of the ladder climbs 0 → +0.005, the second descends +0.005 →
    −0.005 without overshooting back positive.
    """
    curve = [CurveSegment(0.005, 10), CurveSegment(-0.005, 20)]
    _, values = expand_curve(curve)

    ascent = values[0:11]
    assert ascent == sorted(ascent)  # monotonically increasing

    descent = values[10:31]
    assert descent == sorted(descent, reverse=True)  # monotonically decreasing


def test_expand_curve_defaults_a_zero_step_leg_to_one_increment():
    """A leg with ``n_steps <= 0`` still advances by exactly one increment."""
    times, values = expand_curve([CurveSegment(1.0, 0)])
    assert len(times) == len(values) == 2
    assert values[-1] == pytest.approx(1.0)
