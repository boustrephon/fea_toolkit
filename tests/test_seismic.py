"""Tests for fea_toolkit.seismic — the seismic-input library.

Covers the declarative :class:`~fea_toolkit.seismic.SpectrumEntry` /
:class:`~fea_toolkit.seismic.GroundMotionEntry` entries, the
:class:`~fea_toolkit.seismic.SeismicInputLibrary` resolver (code-, record- and
array-derived spectra, unit scaling, record reading) and the JSON round-trip.
"""

import json
import math

import numpy as np
import pytest

from fea_toolkit.seismic import GroundMotionEntry, SeismicInputLibrary, SpectrumEntry
from fea_toolkit.utils import DEFAULT_GRAVITY_MS2

UNITS_SI = {"F": "N", "L": "m", "T": "C"}
UNITS_MM = {"F": "N", "L": "mm", "T": "C"}


class TestSpectrumEntry:
    def test_to_dict_and_from_dict_round_trip(self):
        entry = SpectrumEntry(
            name="Rare",
            kind="code",
            code="GB50011",
            params={"alpha_max": 0.5, "tg": 0.35},
            description="rare II",
        )
        assert SpectrumEntry.from_dict(entry.to_dict()) == entry

    def test_from_dict_ignores_unknown_keys(self):
        payload = SpectrumEntry(name="Rare", kind="code").to_dict()
        payload["future_field"] = 42
        rebuilt = SpectrumEntry.from_dict(payload)
        assert not hasattr(rebuilt, "future_field")

    def test_invalid_kind_rejected(self):
        with pytest.raises(ValueError):
            SpectrumEntry(name="x", kind="nonsense")


class TestGroundMotionEntry:
    def test_to_dict_and_from_dict_round_trip(self):
        entry = GroundMotionEntry(name="gm", path="/tmp/x.at2", scale=1.5)
        assert GroundMotionEntry.from_dict(entry.to_dict()) == entry


class TestEntryFactories:
    def test_spectrum_from_code(self):
        entry = SpectrumEntry.from_code("rare", "GB50011", {"alpha_max": 0.5, "tg": 0.35})
        assert entry.kind == "code"
        assert entry.code == "GB50011"
        assert entry.params == {"alpha_max": 0.5, "tg": 0.35}

    def test_spectrum_from_arrays_data(self):
        entry = SpectrumEntry.from_arrays_data("imp", [0.0, 1.0], [1.0, 2.0], unit="si")
        assert entry.kind == "arrays"
        assert entry.unit == "si"
        assert entry.T == [0.0, 1.0]

    def test_spectrum_from_record(self):
        entry = SpectrumEntry.from_record("from_gm", "gm", periods=[0.1, 1.0], zeta=0.02)
        assert entry.kind == "record"
        assert entry.record == "gm"
        assert entry.periods == [0.1, 1.0]
        assert entry.zeta == 0.02

    def test_record_from_file_detects_format(self):
        entry = GroundMotionEntry.from_file("gm", "/tmp/rec.AT2")
        assert entry.kind == "file"
        assert entry.format == ".at2"


class TestSeismicInputLibrary:
    def test_add_get_remove_list(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry(name="s", kind="arrays"))
        lib.add_record(GroundMotionEntry(name="r", path="x.at2"))
        assert lib.list_spectra() == ["s"]
        assert lib.list_records() == ["r"]
        assert lib.get_spectrum("s").name == "s"
        assert lib.get_record("r").name == "r"
        assert lib.remove_spectrum("s") is not None
        assert lib.list_spectra() == []

    def test_resolve_code_gb50011_scales_to_model_units(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(
            SpectrumEntry(
                name="rare",
                kind="code",
                code="GB50011",
                params={"alpha_max": 0.5, "tg": 0.35},
            )
        )
        spec_si = lib.resolve_spectrum("rare")
        spec_mm = lib.resolve_spectrum("rare", units=UNITS_MM)
        # T = 0 → Sa = 0.45 · α_max · g, scaled by the length unit.
        assert spec_si.Sa[0] == pytest.approx(0.45 * 0.5 * DEFAULT_GRAVITY_MS2)
        assert spec_mm.Sa[0] == pytest.approx(spec_si.Sa[0] * 1000.0)

    def test_resolve_code_ec8_and_iec(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry(name="ec8", kind="code", code="EC8", params={"ag_r": 1.0}))
        lib.add_spectrum(
            SpectrumEntry(name="iec", kind="code", code="IEC62271-207", params={"pga": 1.0})
        )
        assert lib.resolve_spectrum("ec8").code == "EC8-Type1"
        assert lib.resolve_spectrum("iec").code == "IEC62271-207"

    def test_resolve_arrays_model_and_m_s2(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry(name="m", kind="arrays", T=[0.0, 1.0], Sa=[1.0, 2.0]))
        lib.add_spectrum(
            SpectrumEntry(name="si", kind="arrays", T=[0.0, 1.0], Sa=[1.0, 2.0], unit="m/s2")
        )
        assert lib.resolve_spectrum("m").Sa == [1.0, 2.0]
        spec = lib.resolve_spectrum("si", units=UNITS_MM)
        assert spec.Sa[0] == pytest.approx(1000.0)

    def test_resolve_arrays_converts_to_si_without_units(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry.from_arrays_data("s", [0.0, 1.0], [1.0, 0.5], unit="g"))
        spec = lib.resolve_spectrum("s")  # units omitted → SI (m/s²)
        assert spec.Sa[0] == pytest.approx(DEFAULT_GRAVITY_MS2)
        assert spec.Sa[1] == pytest.approx(0.5 * DEFAULT_GRAVITY_MS2)

    def test_resolve_arrays_si_alias_scales_like_m_s2(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry.from_arrays_data("s", [0.0, 1.0], [1.0, 2.0], unit="si"))
        spec = lib.resolve_spectrum("s", units=UNITS_MM)
        assert spec.Sa[0] == pytest.approx(1000.0)
        assert spec.Sa[1] == pytest.approx(2000.0)

    def test_resolve_record_reads_csv(self, tmp_path):
        path = tmp_path / "gm.csv"
        path.write_text("t,a\n0.0,0.0\n0.5,1.0\n1.0,0.0\n")
        lib = SeismicInputLibrary()
        lib.add_record(GroundMotionEntry(name="gm", path=str(path)))
        times, accel = lib.resolve_record("gm")
        np.testing.assert_allclose(times, [0.0, 0.5, 1.0])
        np.testing.assert_allclose(accel, [0.0, 1.0, 0.0])

    def test_resolve_record_applies_scale(self, tmp_path):
        path = tmp_path / "gm.csv"
        path.write_text("t,a\n0.0,0.0\n0.5,1.0\n1.0,0.0\n")
        lib = SeismicInputLibrary()
        lib.add_record(GroundMotionEntry(name="gm", path=str(path), scale=2.0))
        _, accel = lib.resolve_record("gm")
        np.testing.assert_allclose(accel, [0.0, 2.0, 0.0])

    def test_resolve_record_spectrum(self, tmp_path):
        path = tmp_path / "gm.csv"
        rows = ["t,a"]
        for i in range(200):
            t = i * 0.005
            rows.append(f"{t},{math.sin(2.0 * math.pi * 1.0 * t)}")
        path.write_text("\n".join(rows) + "\n")
        lib = SeismicInputLibrary()
        lib.add_record(GroundMotionEntry(name="gm", path=str(path)))
        lib.add_spectrum(SpectrumEntry(name="from_gm", kind="record", record="gm"))
        spec = lib.resolve_spectrum("from_gm", units=UNITS_SI)
        assert spec.T[0] == 0.0
        assert spec.Sa[0] == pytest.approx(1.0, rel=1e-6)
        assert len(spec.T) == len(spec.Sa)

    def test_unknown_spectrum_raises(self):
        lib = SeismicInputLibrary()
        with pytest.raises(ValueError):
            lib.resolve_spectrum("missing")

    def test_json_round_trip(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(
            SpectrumEntry(
                name="rare", kind="code", code="GB50011", params={"alpha_max": 0.5, "tg": 0.35}
            )
        )
        lib.add_record(GroundMotionEntry(name="gm", path="/tmp/x.at2"))
        payload = json.loads(json.dumps(lib.to_dict()))
        rebuilt = SeismicInputLibrary.from_dict(payload)
        assert rebuilt.list_spectra() == ["rare"]
        assert rebuilt.list_records() == ["gm"]
        assert rebuilt.get_spectrum("rare").code == "GB50011"
        assert rebuilt.get_record("gm").path == "/tmp/x.at2"


class TestSpectrumImport:
    """Unit handling for imported (arrays) spectra and the file readers."""

    def test_resolve_arrays_g_uses_model_gravity(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry.from_arrays_data("s", [0.0, 1.0], [1.0, 0.5], unit="g"))
        spec = lib.resolve_spectrum("s", units=UNITS_MM)
        # 1 g = 9.80665 m/s² = 9806.65 mm/s².
        assert spec.Sa[0] == pytest.approx(DEFAULT_GRAVITY_MS2 * 1000.0)
        assert spec.Sa[1] == pytest.approx(0.5 * DEFAULT_GRAVITY_MS2 * 1000.0)

    def test_resolve_arrays_cm_s2_scales(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry.from_arrays_data("s", [0.0, 1.0], [1.0, 2.0], unit="cm/s2"))
        spec = lib.resolve_spectrum("s", units=UNITS_MM)
        # 1 cm/s² = 0.01 m/s² = 10 mm/s².
        assert spec.Sa[0] == pytest.approx(10.0)

    def test_resolve_arrays_model_is_verbatim(self):
        lib = SeismicInputLibrary()
        lib.add_spectrum(SpectrumEntry.from_arrays_data("s", [0.0, 1.0], [1.0, 2.0]))
        spec = lib.resolve_spectrum("s", units=UNITS_MM)
        assert spec.Sa == [1.0, 2.0]

    def test_read_spectrum_csv_defaults_to_g(self, tmp_path):
        from fea_toolkit.seismic import read_spectrum_csv

        path = tmp_path / "spec.csv"
        path.write_text("some header text\n0.0, 0.353\n1.0, 0.220\n2.0, 0.110\n")
        T, Sa, unit = read_spectrum_csv(str(path))
        np.testing.assert_allclose(T, [0.0, 1.0, 2.0])
        np.testing.assert_allclose(Sa, [0.353, 0.220, 0.110])
        assert unit == "g"

    def test_read_spectrum_csv_detects_units_line(self, tmp_path):
        from fea_toolkit.seismic import read_spectrum_csv

        path = tmp_path / "spec.txt"
        path.write_text("ACCELERATION DATA IN UNITS OF (CM/S/S)\n0.0, 0.353\n1.0, 0.220\n")
        _T, _Sa, unit = read_spectrum_csv(str(path))
        assert unit == "cm/s2"

    def test_from_file_peer_spectrum(self, tmp_path):
        from fea_toolkit.seismic import SpectrumEntry

        peer = (
            "PEER STRONG MOTION DATABASE SPECTRUM. PROCESSING BY PACIFIC ENGINEERING.\n"
            "ANZA 02/25/80 1047, ANZA FIRE STATION, UP (USGS STATION 5160)\n"
            "FILTER POINTS: HP=0.5 Hz LP=30.0 Hz\n"
            "NO FREQ=3,DAMP=.050: FREQ NO,FREQ,RD,RV,PRV,AA,PAA,MAG RAT,PER\n"
            "    1     0.0500    0.3420E+00    0.1080E+00    0.1074E+00"
            "    0.3450E-04    0.3442E-04    0.0005    20.0000\n"
            "    2     1.0000    0.1582E+00    0.1012E+01    0.9940E+00"
            "    0.6380E-02    0.6368E-02    0.0952     1.0000\n"
            "    3   100.0000    0.1680E-04    0.1058E-02    0.1056E-01"
            "    0.6690E-01    0.6689E-01    1.0000     0.0100\n"
        )
        path = tmp_path / "anza.050"
        path.write_text(peer)
        entry = SpectrumEntry.from_file("anza", str(path))
        assert entry.kind == "arrays"
        assert entry.unit == "g"
        assert entry.zeta == pytest.approx(0.05)
        # The file lists periods descending; they come back ascending.
        np.testing.assert_allclose(entry.T, [0.01, 1.0, 20.0])
        np.testing.assert_allclose(entry.Sa, [0.0669, 0.00638, 0.0000345])

    def test_from_file_csv_detects_unit(self, tmp_path):
        from fea_toolkit.seismic import SpectrumEntry

        path = tmp_path / "spec.txt"
        path.write_text("ACCELERATION DATA IN UNITS OF (FT/S2)\n0.0, 0.3\n1.0, 0.2\n")
        entry = SpectrumEntry.from_file("spec", str(path))
        assert entry.kind == "arrays"
        assert entry.unit == "ft/s2"
        np.testing.assert_allclose(entry.Sa, [0.3, 0.2])

    def test_read_spectrum_csv_column_selection(self, tmp_path):
        from fea_toolkit.seismic import read_spectrum_csv

        path = tmp_path / "spec.csv"
        path.write_text("0.0, 0.1, 0.2\n1.0, 0.3, 0.4\n")
        _T, Sa_default, _unit = read_spectrum_csv(str(path))
        np.testing.assert_allclose(Sa_default, [0.1, 0.3])
        _T, Sa_col2, _unit = read_spectrum_csv(str(path), column=2)
        np.testing.assert_allclose(Sa_col2, [0.2, 0.4])

    def test_from_file_sniffs_peer_spectrum_whatever_the_extension(self, tmp_path):
        from fea_toolkit.seismic import SpectrumEntry, read_spectrum_csv

        peer = (
            "PEER STRONG MOTION DATABASE SPECTRUM.\n"
            "ANZA TEST\n"
            "FILTER POINTS: HP=0.5 Hz LP=30.0 Hz\n"
            "NO FREQ=2,DAMP=.050: FREQ NO,FREQ,RD,RV,PRV,AA,PAA,MAG RAT,PER\n"
            "    1     1.0000    0.1582E+00    0.1012E+01    0.9940E+00"
            "    0.6380E-02    0.6368E-02    0.0952     1.0000\n"
            "    2   100.0000    0.1680E-04    0.1058E-02    0.1056E-01"
            "    0.6690E-01    0.6689E-01    1.0000     0.0100\n"
        )
        path = tmp_path / "anza.txt"  # wrong extension — must still route to the PEER reader
        path.write_text(peer)
        entry = SpectrumEntry.from_file("anza", str(path))
        assert entry.unit == "g"
        assert entry.zeta == pytest.approx(0.05)
        np.testing.assert_allclose(entry.T, [0.01, 1.0])

        # And the generic CSV reader refuses it rather than misreading columns.
        with pytest.raises(ValueError):
            read_spectrum_csv(str(path))
