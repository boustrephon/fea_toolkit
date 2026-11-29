"""Tests for the additional strong-motion file-format readers.

Each reader is exercised against a synthetic file written in the format's own
layout (from ``docs/ground_motion_formats.md``), checking the header parse and
the unit conversion to the canonical SI system (m/s²).
"""

import numpy as np
import pytest

from fea_toolkit.io.ground_motion_formats import (
    read_cosmos_v2c_record,
    read_cosmos_v3c_spectrum,
    read_csmip_v2_record,
    read_csmip_v3_spectrum,
    read_dyna12_record,
    read_knet_record,
    read_nbcc_record,
    read_rspmatch2_record,
    read_sac_record,
)
from fea_toolkit.utils import DEFAULT_GRAVITY_MS2


def test_read_sac_record(tmp_path):
    path = tmp_path / "kobe.acc"
    path.write_text(
        "tato        p   Kobe, 17 Jan 96\n"
        "    4    1.00000E-02  0  0  0.  0.  0.  0.  0.\n"
        " -1.0  2.0 3.0 4.0\n"
    )
    times, accel = read_sac_record(str(path))
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02, 0.03])
    np.testing.assert_allclose(accel, [-0.01, 0.02, 0.03, 0.04])  # cm/s² → m/s²


def test_read_dyna12_record(tmp_path):
    lines = [f"KEY_{i}: value_{i}\n" for i in range(64)]
    lines[0] = "SAMPLING_INTERVAL_S: 0.01\n"
    lines[1] = "NDATA: 3\n"
    lines[2] = "UNITS: cm/s^2\n"
    path = tmp_path / "gm.asc"
    path.write_text("".join(lines) + "10.0\n20.0\n30.0\n")
    times, accel = read_dyna12_record(str(path))
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02])
    np.testing.assert_allclose(accel, [0.1, 0.2, 0.3])  # cm/s² → m/s²


def test_read_rspmatch2_record(tmp_path):
    path = tmp_path / "matched.acc"
    path.write_text(
        "Time history matched to spectrum: target.tgt\n"
        "#Misfit: 0.138563\n"
        "File Type: Accelerations (g)\n"
        "#Indentifier: Final (Baseline Corrected)\n"
        "NPTS= 3 , DT= 0.01 SEC\n"
        "8.1058e-005\n7.9357e-005\n7.7046e-005\n"
    )
    times, accel = read_rspmatch2_record(str(path))
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02])
    np.testing.assert_allclose(accel[0], 8.1058e-5 * DEFAULT_GRAVITY_MS2)


def test_read_knet_record(tmp_path):
    header = ["Origin Time        2011/03/11 14:46:00\n"] * 17
    header[10] = "Sampling Freq(Hz) 100Hz\n"
    header[13] = "Scale Factor      3920(gal)/6182761\n"
    path = tmp_path / "IBR011.NS"
    path.write_text(
        "".join(header) + "   1000     1000     1000     1000     1000     1000     1000     1000\n"
    )
    times, accel = read_knet_record(str(path))
    # 3920 / 6182761 gal per count; ×1000 counts = 0.634 gal = 0.00634 m/s².
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07])
    np.testing.assert_allclose(accel, 1000.0 * (3920.0 / 6182761.0) * 0.01)


def test_read_nbcc_record(tmp_path):
    path = tmp_path / "m6.txt"
    path.write_text(
        "Mag.          =      6.50\n"
        "sitepar1       =     12.00\n"
        "sitepar2       =    999.00\n"
        "R             =     12.00\n"
        "Input Parameters file =  M6wnaC1.PAR\n"
        "Fdist(km)             8.8            8.8\n"
        "Azimuth              64.2           64.2\n"
        "Time(s)                 1              2\n"
        "     0.000    0.00000E+00    0.00000E+00\n"
        "     0.002    4.23333E-04    2.44898E-03\n"
    )
    times, accel = read_nbcc_record(str(path), column=2)
    np.testing.assert_allclose(times, [0.0, 0.002])
    # channel 2, cm/s² → m/s²: 2.44898E-03 → 2.44898e-5
    np.testing.assert_allclose(accel, [0.0, 2.44898e-3 / 100.0])


def test_read_csmip_v2_record(tmp_path):
    # Fixed-width data line: 10-char fields; note the run-together
    # "0.00020-123.45678" that whitespace splitting would break.
    data_line = (
        "".join(
            [
                "   0.00010",  # 0.00010
                "   0.00020",  # 0.00020
                "-123.45678",  # -123.45678 (exactly 10 chars)
                "  -0.00040",  # -0.00040
            ]
        )
        + "\n"
    )
    lines = [
        "Corrected accelerogram 89486-N2628-22354.08 Chan 1: 180 Deg\n",
        "Uncorrected Accelerogram Data Processed: 12/20/22, CGS\n",
        "Rcrd of Tue Dec 20, 2022 02:34:01.0 PST (Avol1 v2.0, 4/18 CSMIP)\n",
        "CSMIP Preliminary Processing (Origin: To be determined)\n",
        "89486-N2628-22354.08 Start time: 12/20/22, 10:34: 1.0 UTC (GPS)\n",
        "Station No. 89486 40.585N, 124.146W Etna2 s/n 2628 (3 Chns of 3 at Sta)\n",
        "Fortuna - 701 S. Fortuna Blvd. CGS Data: Acceleration\n",
        "Chan 1: 180 Deg\n",
        "Rcrd of Tue Dec 20, 2022 02:34:01.0 PST\n",
        "Hypocenter: To be determined.\n",
        "Instr Period = .0049 sec, Damping = .700, Sensitivity = .63 v/g\n",
        "Record Length =101.000 sec.\n",
        "Uncor Max = -.402 g, at 35.015 sec.\n",
        "RMS accel of (uncor) record =\n",
        "Accelerogram bandpass filtered with 3 dB pts at 0.07 and 40.00 cyc/sec\n",
        " 4 points of instrument- and baseline-corrected accel, veloc and displ data\n",
        "At equally-spaced intervals of 0.010 sec.\n",
        "Peak acceleration = -388.166 cm/sec/sec at 35.020 sec.\n",
        " 4 points of accel data equally spaced at 0.010 sec, in cm/sec2. (8f10.5)\n",
        data_line,
        " 4 points of veloc data equally spaced at 0.010 sec, in cm/sec. (8f10.6)\n",
        "   0.10000   0.20000   0.30000   0.40000\n",
        " 4 points of displ data equally spaced at 0.010 sec, in cm. (8f10.7)\n",
        "   0.10000   0.20000   0.30000   0.40000\n",
        " 4 points of accel data equally spaced at 0.010 sec, in cm/sec2. (8f10.5)\n",
        "   0.10000   0.20000   0.30000   0.40000\n",
        " 4 points of veloc data equally spaced at 0.010 sec, in cm/sec. (8f10.6)\n",
        "   0.10000   0.20000   0.30000   0.40000\n",
        " 4 points of displ data equally spaced at 0.010 sec, in cm. (8f10.7)\n",
        "   0.10000   0.20000   0.30000   0.40000\n",
    ]
    path = tmp_path / "sample.v2"
    path.write_text("".join(lines))

    times, accel = read_csmip_v2_record(str(path), channel=1)
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02, 0.03])
    # cm/s² → m/s²
    np.testing.assert_allclose(accel, [1e-6, 2e-6, -1.2345678, -4e-6], rtol=1e-6)

    _, accel2 = read_csmip_v2_record(str(path), channel=2)
    np.testing.assert_allclose(accel2, [0.001, 0.002, 0.003, 0.004])

    # velocity and displacement blocks, cm/s and cm → m/s and m
    _, vel = read_csmip_v2_record(str(path), channel=1, kind="vel")
    np.testing.assert_allclose(vel, [0.001, 0.002, 0.003, 0.004])
    _, displ = read_csmip_v2_record(str(path), channel=1, kind="displ")
    np.testing.assert_allclose(displ, [0.001, 0.002, 0.003, 0.004])

    with pytest.raises(ValueError):
        read_csmip_v2_record(str(path), channel=3)


def test_read_cosmos_v2c_record(tmp_path):
    text = [
        "Corrected acceleration (Format v01.20 with 13 text lines) Src: test.evt",
        "Northridge Earthquake January 17, 1994 04:31 PST",
        "Hypocenter: 34.215 -118.531 H= 28km ML=6.6",
        "Origin: 01/17/1994, 12:30:55.4 UTC (SCSN)",
        "Statn No: 01-24236 Code: CE-J236 Test Station",
        "Coords: 24.0900 -118.3390 Site geology: Shallow alluvium",
        "Recorder: SSA-2 s/n 908 (3 Chns of 12 at Sta) Sensor: FBA-11",
        "Rcrd start time: 01/17/1994, 12:30:52.900 UTC (Q=2) RcrdId: test",
        "Sta Chan 1: 360 deg (Rcrdr Chan 1) Location: Ground level",
        "Raw record length = 110.000 sec, Uncor max = -.057 g",
        "Processed: 01/25/1994, USGS. Max = -55.639 cm/sec2 at 9.640 sec",
        "Record filtered below 0.05 Hz and above 23.1 Hz",
        "Values used when parameter or data value is unknown: -999, -999.0",
    ]
    int_header = "    8 Integer-header values follow on  1 lines, Format = (8I8)"
    int_vals = "".join(f"{v:>8d}" for v in range(1, 9))
    real_vals = [-999.0] * 62
    real_vals[61] = 10.0  # Rhdr(62) = sample interval, in msec -> 0.01 s
    real_header = "  62 Real-header values follow on 11 lines, Format = (6F13.6)"
    real_lines = ["".join(f"{v:>13.6f}" for v in real_vals[i : i + 6]) for i in range(0, 62, 6)]
    data_header = "    4 acceleration data, approx length 0.04 secs, in cm/sec2 9 (8F10.5)"
    data = "".join(f"{v:>10.5f}" for v in [0.00010, 0.00020, -0.00030, -0.00040])
    path = tmp_path / "sample.v2c"
    path.write_text(
        "\n".join(
            [
                *text,
                int_header,
                int_vals,
                real_header,
                *real_lines,
                "   0 comment line(s) follow, each starting with |",
                data_header,
                data,
                "End-of-data for Chan 1 acceleration",
            ]
        )
        + "\n"
    )

    times, accel = read_cosmos_v2c_record(str(path))
    np.testing.assert_allclose(times, [0.0, 0.01, 0.02, 0.03])
    # cm/sec2 → m/s²
    np.testing.assert_allclose(accel, [1e-6, 2e-6, -3e-6, -4e-6], rtol=1e-6)


def test_read_cosmos_v2c_velocity_displacement(tmp_path):
    def build(kind_word, units, values):
        text = ["Corrected " + kind_word + " (Format v01.20 with 13 text lines)"] + ["header"] * 12
        real_vals = [-999.0] * 62
        real_vals[61] = 10.0  # Rhdr(62) = dt in msec → 0.01 s
        real_lines = ["".join(f"{v:>15.6f}" for v in real_vals[i : i + 5]) for i in range(0, 62, 5)]
        lines = [
            *text,
            "  8 Integer-header values follow on  1 lines, Format= (8I8)",
            "".join(f"{v:>8d}" for v in range(1, 9)),
            " 62 Real-header values follow on 13 lines, Format= (5F15.6)",
            *real_lines,
            '   0 Comment line(s) follow, each starting with a "|":',
            f"    3 {kind_word} pts, approx  0 secs, units= {units}(00),Format=(1E15.6)",
            *[f"{v:>15.6e}" for v in values],
            "End-of-data for Chan " + kind_word,
        ]
        return "\n".join(lines) + "\n"

    vel_path = tmp_path / "sample_vel.v2c"
    vel_path.write_text(build("velocity", "cm/sec", [0.1, 0.2, 0.3]))
    _t, vel = read_cosmos_v2c_record(str(vel_path))
    np.testing.assert_allclose(vel, [0.001, 0.002, 0.003])  # cm/s → m/s

    dis_path = tmp_path / "sample_dis.v2c"
    dis_path.write_text(build("displacement", "cm", [0.1, 0.2, 0.3]))
    _t, displ = read_cosmos_v2c_record(str(dis_path))
    np.testing.assert_allclose(displ, [0.001, 0.002, 0.003])  # cm → m


def test_read_cosmos_v3c_spectrum(tmp_path):
    lines = [
        "Response spectra (Format v01.20 with 13 text lines)",
        "Record of Silale Earthquake of Thu Jul 29, 2021 06:15 UTC",
        "Hypocenter: 55.45160 -157.96400 H= 28km Mw=8.2",
        "Origin: 2021/07/29 06:15:48 UTC",
        "Statn No: 02-008051 Code:NP-8051 USGS Test",
        "Coords: 57.7372 -152.5038 Site geology:",
        "Recorder: (see cmnt) ( 3 Chns of 3 at Sta) Sensor: Episensor",
        "Rcrd start time: 2021/07/29 06:16:24.000 UTC (Q=5) RcrdId: test",
        "Sta Chan 3: 90 Deg (Rcrdr Chan ?) Location:Ground",
        "Raw record length = 236.810 sec, Uncor max = 47854",
        "Processed:2021-07-29 19:20:57 GMT,USGS, SaMax=0.137g at 0.55 sec 5%damping",
        "Record filtered below 0.10 Hz and above 40.0 Hz",
        "Values used when parameter or data value is unknown/unspecified: -999, -999.00",
        " 100 Integer-header values follow on 10 lines, Format= (10I8)",
        "".join(f"{v:>8d}" for v in range(1, 11)),
        " 100 Real-header values follow on 20 lines, Format= (5F15.6)",
    ]
    real_vals = [-999.0] * 100
    lines += ["".join(f"{v:>15.6f}" for v in real_vals[i : i + 5]) for i in range(0, 100, 5)]
    lines += [
        '   1 Comment line(s) follow, each starting with a "|":',
        "| test comment",
        "   2 damping values for which spectra are computed:0.02,0.05",
        "   3 periods at which spectra computed,      units=    sec(01),Format=(1F15.6)",
        f"{0.1:>15.6f}",
        f"{0.5:>15.6f}",
        f"{1.0:>15.6f}",
        "   3 values of approx Fourier spectrum,      units= cm/sec(05),Format=(1E15.6)",
        f"{1.0:>15.6e}",
        f"{2.0:>15.6e}",
        f"{3.0:>15.6e}",
        "   3 values of Sd for Damping =0.02,         units=     cm(06),Format=(1E15.6)",
        f"{1.0:>15.6e}",
        f"{2.0:>15.6e}",
        f"{3.0:>15.6e}",
        "   3 values of Sv for Damping =0.02,         units= cm/sec(05),Format=(1E15.6)",
        f"{1.0:>15.6e}",
        f"{2.0:>15.6e}",
        f"{3.0:>15.6e}",
        "   3 values of Sa for Damping =0.02,         units=cm/sec2(04),Format=(1E15.6)",
        f"{98.0665:>15.6e}",
        f"{196.133:>15.6e}",
        f"{294.1995:>15.6e}",
        "   3 values of Sd for Damping =0.05,         units=     cm(06),Format=(1E15.6)",
        f"{1.0:>15.6e}",
        f"{2.0:>15.6e}",
        f"{3.0:>15.6e}",
        "   3 values of Sv for Damping =0.05,         units= cm/sec(05),Format=(1E15.6)",
        f"{1.0:>15.6e}",
        f"{2.0:>15.6e}",
        f"{3.0:>15.6e}",
        "   3 values of Sa for Damping =0.05,         units=cm/sec2(04),Format=(1E15.6)",
        f"{980.665:>15.6e}",
        f"{1961.33:>15.6e}",
        f"{2941.995:>15.6e}",
        "End-of-data for ChanHNE response spectra",
    ]
    path = tmp_path / "sample.v3c"
    path.write_text("\n".join(lines) + "\n")

    T, damping, sa = read_cosmos_v3c_spectrum(str(path))
    np.testing.assert_allclose(T, [0.1, 0.5, 1.0])
    np.testing.assert_allclose(damping, [0.02, 0.05])
    assert sa.shape == (2, 3)
    # cm/s² → g (g = 980.665 cm/s²)
    np.testing.assert_allclose(sa[0], [0.1, 0.2, 0.3], rtol=1e-3)
    np.testing.assert_allclose(sa[1], [1.0, 2.0, 3.0], rtol=1e-3)


def test_read_csmip_v3_spectrum(tmp_path):
    def block(values):
        vals = list(values) + [0.0] * (100 - len(values))
        return ["".join(f"{v:>10.3f}" for v in vals[i : i + 8]) for i in range(0, 100, 8)]

    lines = [
        "Response and Fourier amplitude spectra (3 periods, .1 - 1.0 sec) for",
        *block([0.1, 0.5, 1.0]),  # periods
        "Fourier amplitude spectra in in/sec.",
        *block([]),  # Fourier block (zeros)
        "Damping = .05. Data of Sd,Sv,Sa,Pssv,ttSd,ttSv,ttSa :",
        *block([]),  # Sd
        *block([]),  # Sv
        *block([0.1, 0.2, 0.3]),  # Sa (already a fraction of g)
    ]
    path = tmp_path / "sample.v3"
    path.write_text("\n".join(lines) + "\n")

    T, damping, sa = read_csmip_v3_spectrum(str(path))
    np.testing.assert_allclose(T, [0.1, 0.5, 1.0])
    assert damping == 0.05
    np.testing.assert_allclose(sa, [0.1, 0.2, 0.3], rtol=1e-3)
