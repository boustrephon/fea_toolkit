"""The ``LoadProtocol`` dataclasses and the wind force-history IO reader, Qt-free.

Exercises :func:`fea_toolkit.model.load_protocol.load_force_history` — the
wind / machinery force-history source (IO, not engine) — and the codec
round-trip of the dense ``force_history`` / ``dt`` fields added to
:class:`~fea_toolkit.model.load_protocol.ForceProtocol`.
"""

import pytest

from fea_toolkit.model import ForceProtocol, load_force_history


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
