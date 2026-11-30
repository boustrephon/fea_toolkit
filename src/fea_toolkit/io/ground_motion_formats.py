"""Readers for additional strong-motion file formats.

Complements :mod:`fea_toolkit.io.ground_motion` (PEER ``.AT2``, USGS ``.smc``,
two-column CSV) with the formats catalogued in
``docs/ground_motion_formats.md``.  Time-history readers return ``(times, values)``
in the canonical **SI** system (m/s² for acceleration, m/s for velocity, m for
displacement); response-spectrum readers return ``(periods, …)`` with their
spectral-acceleration ordinates (``Sa``) in **g**.
"""

import re

import numpy as np

from ..utils import DEFAULT_GRAVITY_MS2

__all__ = [
    "read_cosmos_v2c_record",
    "read_cosmos_v3c_spectrum",
    "read_csmip_v2_record",
    "read_csmip_v3_spectrum",
    "read_dyna12_record",
    "read_knet_record",
    "read_nbcc_record",
    "read_rspmatch2_record",
    "read_sac_record",
]

#: Unit spellings found in a file's ``UNITS`` / ``File Type`` header, mapped to
#: the factor that converts one sample to m/s².
_UNIT_TO_M_S2 = {
    "g": DEFAULT_GRAVITY_MS2,
    "m/s2": 1.0,
    "m/s/s": 1.0,
    "m/s^2": 1.0,
    "m/sec2": 1.0,
    "cm/s2": 0.01,
    "cm/s/s": 0.01,
    "cm/s^2": 0.01,
    "cm/sec2": 0.01,
    "gal": 0.01,
}

#: Unit spellings → (kind, factor converting one sample to SI: m/s², m/s, or m).
_UNIT_TO_SI = {
    "g": ("accel", DEFAULT_GRAVITY_MS2),
    "m/s2": ("accel", 1.0),
    "m/s/s": ("accel", 1.0),
    "m/s^2": ("accel", 1.0),
    "m/sec2": ("accel", 1.0),
    "cm/s2": ("accel", 0.01),
    "cm/s/s": ("accel", 0.01),
    "cm/s^2": ("accel", 0.01),
    "cm/sec2": ("accel", 0.01),
    "gal": ("accel", 0.01),
    "m/s": ("vel", 1.0),
    "m/sec": ("vel", 1.0),
    "cm/s": ("vel", 0.01),
    "cm/sec": ("vel", 0.01),
    "m": ("displ", 1.0),
    "cm": ("displ", 0.01),
}


def _split_floats(lines: list) -> list:
    """Every numeric token in *lines*, in order."""
    values: list = []
    for line in lines:
        for token in line.split():
            try:
                values.append(float(token))
            except ValueError:
                continue
    return values


def read_sac_record(path: str):
    """Read a SAC Steel record (2 header lines, data read horizontally).

    Header line 2 is ``NPTS DT <filter values…>``.  The format defaults to
    acceleration in cm/s² and a time step in seconds; the acceleration is
    converted to m/s² at read.

    Args:
        path: Path to the record file.

    Returns:
        ``(times, accel)`` — time (s) and acceleration (m/s²).

    Raises:
        ValueError: If the file has no numeric data.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    if len(lines) < 2:
        raise ValueError(f"SAC record too short: {path}")
    parts = lines[1].split()
    npts = int(parts[0])
    dt = float(parts[1])
    values = _split_floats(lines[2:])
    if not values:
        raise ValueError(f"No numeric data found in SAC record: {path}")
    if len(values) < npts:
        raise ValueError(
            f"SAC record truncated: declared {npts} samples, found {len(values)} in {path}"
        )
    accel = np.array(values[:npts], dtype=float) / 100.0  # cm/s² → m/s²
    return np.arange(len(accel), dtype=float) * dt, accel


def read_dyna12_record(path: str):
    """Read a DYNA 1.2 record (``.asc``): 64 ``KEY: value`` lines, then one value per line.

    ``SAMPLING_INTERVAL_S``, ``NDATA`` and ``UNITS`` are read from the metadata
    block; the acceleration unit is mapped to m/s² (``cm/s2``, ``m/s2``, ``g``,
    ``gal``).

    Args:
        path: Path to the ``.asc`` file.

    Returns:
        ``(times, accel)`` — time (s) and acceleration (m/s²).

    Raises:
        ValueError: If the unit is unrecognised or no data is present.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    meta: dict = {}
    for line in lines[:64]:
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip().upper()] = value.strip()
    dt = float(meta.get("SAMPLING_INTERVAL_S") or 0.0)
    npts = int(meta.get("NDATA") or 0)
    unit_token = (meta.get("UNITS") or "").lower()
    factor = _UNIT_TO_M_S2.get(unit_token)
    if factor is None:
        raise ValueError(f"read_dyna12_record: unknown UNITS {unit_token!r} in {path}")
    values = _split_floats(lines[64:])
    if npts <= 0 or not values:
        raise ValueError(f"read_dyna12_record: no data in {path}")
    if len(values) < npts:
        raise ValueError(
            f"read_dyna12_record: truncated record — declared {npts} samples, "
            f"found {len(values)} in {path}"
        )
    accel = np.array(values[:npts], dtype=float) * factor
    return np.arange(len(accel), dtype=float) * dt, accel


def read_rspmatch2_record(path: str):
    """Read an RSP-MATCH type-2 record (5 header lines, one value per line).

    Header line 5 is ``NPTS= … , DT= … SEC``; acceleration is in g (declared by
    the ``File Type: Accelerations (g)`` line) and converted to m/s².

    Args:
        path: Path to the record file.

    Returns:
        ``(times, accel)`` — time (s) and acceleration (m/s²).

    Raises:
        ValueError: If the file is too short or ``NPTS``/``DT`` cannot be parsed.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    if len(lines) < 5:
        raise ValueError(f"RSP-MATCH type-2 file too short: {path}")
    m_n = re.search(r"NPTS\s*=\s*(\d+)", lines[4], re.IGNORECASE)
    m_dt = re.search(r"DT\s*=\s*([\d.eE+-]+)", lines[4], re.IGNORECASE)
    if not m_n or not m_dt:
        raise ValueError(f"read_rspmatch2_record: could not parse NPTS/DT in {path}")
    npts = int(m_n.group(1))
    dt = float(m_dt.group(1))
    values = _split_floats(lines[5:])
    if len(values) < npts:
        raise ValueError(
            f"read_rspmatch2_record: truncated record — declared {npts} samples, "
            f"found {len(values)} in {path}"
        )
    accel = np.array(values[:npts], dtype=float) * DEFAULT_GRAVITY_MS2  # g → m/s²
    return np.arange(len(accel), dtype=float) * dt, accel


def read_knet_record(path: str):
    """Read a K-NET / KiK-net ASCII record (17 header lines, 8 integers per line).

    Samples are raw counts; the scale factor on header line 14 (``Scale Factor
    N(gal)/M``) converts them to gal, then to m/s².  The sampling frequency on
    line 11 (``Sampling Freq(Hz) …``) gives the time step.

    Args:
        path: Path to the record file.

    Returns:
        ``(times, accel)`` — time (s) and acceleration (m/s²).

    Raises:
        ValueError: If the file is too short or the scale/frequency is missing.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    if len(lines) < 18:
        raise ValueError(f"K-NET file too short: {path}")
    freq = None
    scale = None
    for line in lines[:17]:
        lower = line.lower()
        if lower.startswith("sampling freq"):
            m = re.search(r"([\d.]+)", line)
            if m:
                freq = float(m.group(1))
        elif lower.startswith("scale factor"):
            m = re.search(r"([\d.]+)\s*\(gal\)\s*/\s*(\d+)", line, re.IGNORECASE)
            if m:
                scale = float(m.group(1)) / float(m.group(2))
    if freq is None or scale is None:
        raise ValueError(f"read_knet_record: missing sampling freq or scale factor in {path}")
    values = _split_floats(lines[17:])
    accel_gal = np.array(values, dtype=float) * scale
    dt = 1.0 / freq
    return np.arange(len(accel_gal), dtype=float) * dt, accel_gal * 0.01  # gal → m/s²


def read_nbcc_record(path: str, column: int = 1):
    """Read an NBCC (Canada) column-format record.

    Seven header lines are followed by a ``Time(unit) 1 2 3 …`` column-counter
    line, then columns of data — column 0 is time and each later column is a
    channel.  *column* (1-based) selects the channel; acceleration is in cm/s².

    Args:
        path: Path to the record file.
        column: 1-based channel column to read (default 1, the first channel).

    Returns:
        ``(times, accel)`` — time (s) and acceleration (m/s²).

    Raises:
        ValueError: If *column* is invalid or no data is found.
    """
    if column < 1:
        raise ValueError(f"column must be >= 1, got {column!r}")
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    start = None
    for i, line in enumerate(lines):
        if line.strip().lower().startswith("time"):
            start = i + 1
            break
    if start is None:
        raise ValueError(f"read_nbcc_record: no 'Time' column-counter line in {path}")
    rows: list = []
    for lineno, line in enumerate(lines[start:], start=start + 1):
        tokens = line.split()
        if len(tokens) <= column:
            continue
        try:
            rows.append([float(t) for t in tokens])
        except ValueError as exc:
            raise ValueError(
                f"read_nbcc_record: malformed data row {lineno} in {path}: {line.strip()!r}"
            ) from exc
    if not rows:
        raise ValueError(f"read_nbcc_record: no data in {path}")
    times = np.array([r[0] for r in rows], dtype=float)
    accel = np.array([r[column] for r in rows], dtype=float) / 100.0  # cm/s² → m/s²
    return times, accel


#: Data-start line for a CSMIP Volume 2 block, e.g.
#: `` 10100 points of accel data equally spaced at 0.010 sec, in cm/sec2. (8f10.5)``.
#: Deliberately does *not* match the text-header summary line
#: ``… points of instrument- and baseline-corrected accel, veloc and displ data``.
_CSMIP_DATA_START_RE = re.compile(
    r"(?P<npts>\d+)\s+points\s+of\s+(?P<kind>accel|veloc|displ)\s+data"
    r"\s+equally\s+spaced\s+at\s+(?P<dt>[\d.]+)\s+sec,\s+in\s+(?P<units>[A-Za-z0-9/]+)"
    r"\.?\s*\(\d+[fF](?P<width>\d+)\.\d+\)"
)


_CSMIP_KIND_MAP = {"accel": "accel", "vel": "veloc", "displ": "displ"}


def _read_fixed_width(lines, width, npts):
    """First *npts* numbers from *lines*, reading *width*-char fixed-width fields."""
    values = []
    for line in lines:
        for i in range(0, len(line), width):
            token = line[i : i + width].strip()
            if not token:
                continue
            try:
                values.append(float(token.replace("D", "E").replace("d", "e")))
            except ValueError:
                continue
            if len(values) >= npts:
                return values
    return values


def read_csmip_v2_record(path: str, channel: int = 1, kind: str = "accel"):
    """Read a CSMIP (CGS) Volume 2 corrected record (``.v2``).

    The file bundles one or more channels, each with acceleration, velocity and
    displacement blocks back-to-back.  Each block is introduced by a line such
    as ``10100 points of accel data equally spaced at 0.010 sec, in cm/sec2.
    (8f10.5)``, followed by fixed-width values (8 per line).  *channel*
    (1-based) selects the channel; *kind* selects which series to return.

    Args:
        path: Path to the ``.v2`` file.
        channel: 1-based channel to read (default 1).
        kind: One of ``"accel"``, ``"vel"`` or ``"displ"`` (default ``"accel"``).

    Returns:
        ``(times, values)`` — time (s) and the selected series in SI units
        (m/s² for acceleration, m/s for velocity, m for displacement).

    Raises:
        ValueError: If *channel* or *kind* is invalid, or the unit is unknown.
    """
    key = kind.lower()
    if key not in _CSMIP_KIND_MAP:
        raise ValueError(f"kind must be one of 'accel','vel','displ', got {kind!r}")
    data_kind = _CSMIP_KIND_MAP[key]

    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [line.rstrip("\r\n") for line in f]

    starts = [(i, m) for i, line in enumerate(lines) if (m := _CSMIP_DATA_START_RE.search(line))]
    kind_starts = [(i, m) for i, m in starts if m.group("kind") == data_kind]
    if channel < 1 or channel > len(kind_starts):
        raise ValueError(
            f"read_csmip_v2_record: channel must be 1..{len(kind_starts)}, got {channel!r}"
        )
    i_start, m = kind_starts[channel - 1]

    npts = int(m.group("npts"))
    dt = float(m.group("dt"))
    width = int(m.group("width"))
    entry = _UNIT_TO_SI.get(m.group("units").lower())
    if entry is None:
        raise ValueError(f"read_csmip_v2_record: unknown units {m.group('units')!r} in {path}")
    _, factor = entry

    # Bound the block at the next recognised block header of *any* kind, so a
    # truncated block cannot consume values from a later acceleration (or any
    # following) block to satisfy its declared sample count.
    i_end = len(lines)
    for j, _sm in starts:
        if j > i_start:
            i_end = j
            break

    values = _read_fixed_width(lines[i_start + 1 : i_end], width, npts)
    if len(values) < npts:
        raise ValueError(
            f"read_csmip_v2_record: truncated {data_kind} block — declared {npts} "
            f"samples, found {len(values)} in {path}"
        )
    out = np.array(values, dtype=float) * factor
    return np.arange(npts, dtype=float) * dt, out


# ── COSMOS Volume 2 (self-describing) ──

_FORTRAN_FMT_RE = re.compile(
    r"(?P<repeat>\d*)(?P<type>[iIfFeEdD])(?P<width>\d+)(?:\.(?P<dec>\d+))?"
)

_REAL_HEADER_DECL_RE = re.compile(r"real[- ]header\s+values\s+follow", re.IGNORECASE)

_COSMOS_DATA_HEADER_RE = re.compile(
    r"^\s*(?P<npts>\d+)\s+"
    r".*?\b(?P<units>cm/sec2|m/sec2|cm/s2|m/s2|gal|g|cm/sec|m/sec|cm/s|m/s|cm|m)"
    r"\b.*?\(\s*(?P<fmt>\d*[iIfFeEdD]\d+\.?\d*)\s*\)",
    re.IGNORECASE,
)


def _parse_fortran_format(fmt: str):
    """Parse a simple Fortran format like ``8f10.5`` into ``(repeat, width)``."""
    m = _FORTRAN_FMT_RE.search(fmt)
    if not m:
        raise ValueError(f"unparseable Fortran format {fmt!r}")
    repeat = int(m.group("repeat")) if m.group("repeat") else 1
    return repeat, int(m.group("width"))


def _cosmos_dt(real_values):
    """Sample interval (s) from a COSMOS real-header value list."""
    # Rhdr(62) "Sample interval of time series in file (dt, in msec)";
    # Rhdr(34) "Data sample interval (sec) in original (v0) record" as fallback.
    for idx, is_msec in ((61, True), (33, False)):
        if idx < len(real_values) and real_values[idx] > 0:
            return real_values[idx] / 1000.0 if is_msec else real_values[idx]
    raise ValueError("read_cosmos_v2c_record: no sample interval in real header")


def read_cosmos_v2c_record(path: str):
    """Read a COSMOS Volume 2 corrected record (``.v2c``).

    The COSMOS format (v1.20) is self-describing: a 13-line text header, an
    integer header and a real header, each introduced by a
    ``N …-header values follow on L lines, Format = (FMT)`` line, then optional
    comment lines, a data-section header line (``N … data …, in <units>
    (FMT)``) and fixed-width data ending at an ``End-of-data`` flag.  The data
    type (acceleration, velocity or displacement) is detected from the declared
    unit; the sample interval (``dt``) is read from the real header.

    Args:
        path: Path to the ``.v2c`` file.

    Returns:
        ``(times, values)`` — time (s) and the series in SI units (m/s² for
        acceleration, m/s for velocity, m for displacement), auto-detected.

    Raises:
        ValueError: If the header/units cannot be parsed or the unit is unknown.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [line.rstrip("\r\n") for line in f]

    i_real = next((i for i, ln in enumerate(lines) if _REAL_HEADER_DECL_RE.search(ln)), None)
    if i_real is None:
        raise ValueError(f"read_cosmos_v2c_record: no real-header declaration in {path}")
    m_count = re.match(r"\s*(\d+)", lines[i_real])
    if m_count is None:
        raise ValueError(f"read_cosmos_v2c_record: bad real-header declaration in {path}")
    real_count = int(m_count.group(1))
    _, real_width = _parse_fortran_format(lines[i_real])
    real_values = _read_fixed_width(lines[i_real + 1 :], real_width, real_count)
    dt = _cosmos_dt(real_values)

    i_data = None
    data_m = None
    for i in range(i_real + 1, len(lines)):
        m = _COSMOS_DATA_HEADER_RE.match(lines[i])
        if m:
            i_data, data_m = i, m
            break
    if data_m is None:
        raise ValueError(f"read_cosmos_v2c_record: no data header line in {path}")

    npts = int(data_m.group("npts"))
    units = data_m.group("units").lower()
    entry = _UNIT_TO_SI.get(units)
    if entry is None:
        raise ValueError(f"read_cosmos_v2c_record: unknown units {units!r} in {path}")
    _, factor = entry
    width = _parse_fortran_format(data_m.group("fmt"))[1]

    body = []
    for line in lines[i_data + 1 :]:
        if line.lower().startswith("end-of-data"):
            break
        body.append(line)

    values = _read_fixed_width(body, width, npts)
    if len(values) < npts:
        raise ValueError(
            f"read_cosmos_v2c_record: truncated record — declared {npts} samples, "
            f"found {len(values)} in {path}"
        )
    out = np.array(values, dtype=float) * factor
    return np.arange(npts, dtype=float) * dt, out


# ── COSMOS Volume 3 (response spectra) ──

_PERIODS_LINE_RE = re.compile(
    r"(?P<n>\d+)\s+periods\s+at\s+which\s+spectra\s+(?:are\s+)?computed", re.IGNORECASE
)

_DAMPING_LINE_RE = re.compile(
    r"(?P<n>\d+)\s+damping\s+values\s+for\s+which\s+spectra\s+are\s+computed\s*:\s*(?P<values>[\d.,\s]+)",
    re.IGNORECASE,
)

_SA_BLOCK_RE = re.compile(
    r"(?P<n>\d+)\s+values\s+of\s+Sa\s+for\s+Damping\s*=\s*(?P<damping>[\d.]+)"
    r".*?units=\s*(?P<units>[A-Za-z0-9/]+).*?\(\s*(?P<fmt>\d*[iIfFeEdD]\d+\.?\d*)\s*\)",
    re.IGNORECASE,
)

#: A generic COSMOS Volume 3 section-header line (``N values of …``, ``N periods
#: …`` or ``N damping values …``) — used to bound each fixed-width block at the
#: next section, so a truncated block cannot pull values from the following
#: block to satisfy its declared count.
_V3C_SECTION_HEADER_RE = re.compile(
    r"\b\d+\s+(?:values\s+of|periods|damping\s+values)\b", re.IGNORECASE
)


def read_cosmos_v3c_spectrum(path: str):
    """Read a COSMOS Volume 3 response-spectrum file (``.v3c``).

    Returns the undamped periods, the damping ratios, and the spectral
    acceleration (``Sa`` — absolute acceleration) at each damping, converted
    from the declared unit to **g**.

    Args:
        path: Path to the ``.v3c`` file.

    Returns:
        ``(periods, damping, sa_g)`` — periods (s, ascending), damping ratios,
        and a ``(n_damping, n_periods)`` array of ``Sa`` in g.

    Raises:
        ValueError: If the file cannot be parsed, or an ``Sa`` block declares
            an unknown unit.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [line.rstrip("\r\n") for line in f]

    def _find(regex):
        for i, ln in enumerate(lines):
            m = regex.search(ln)
            if m:
                return i, m
        raise ValueError(f"read_cosmos_v3c_spectrum: missing section in {path}")

    def _section_end(start: int) -> int:
        """Index of the next section-header line at/after *start*, else ``len(lines)``."""
        for i in range(start, len(lines)):
            if _V3C_SECTION_HEADER_RE.search(lines[i]):
                return i
        return len(lines)

    i_period, m_period = _find(_PERIODS_LINE_RE)
    n_periods = int(m_period.group("n"))
    _, period_width = _parse_fortran_format(lines[i_period])
    period_vals = _read_fixed_width(
        lines[i_period + 1 : _section_end(i_period + 1)], period_width, n_periods
    )
    if len(period_vals) < n_periods:
        raise ValueError(
            f"read_cosmos_v3c_spectrum: truncated period block — declared {n_periods} "
            f"periods, found {len(period_vals)} in {path}"
        )
    periods = np.array(period_vals)

    _i_damp, m_damp = _find(_DAMPING_LINE_RE)
    damping = [float(v) for v in m_damp.group("values").split(",") if v.strip()]

    sa_g = []
    for i, ln in enumerate(lines):
        m = _SA_BLOCK_RE.search(ln)
        if not m:
            continue
        n = int(m.group("n"))
        width = _parse_fortran_format(m.group("fmt"))[1]
        units = m.group("units").lower()
        factor = _UNIT_TO_M_S2.get(units)
        if factor is None:
            raise ValueError(f"read_cosmos_v3c_spectrum: unknown Sa units {units!r} in {path}")
        sa_vals = _read_fixed_width(lines[i + 1 : _section_end(i + 1)], width, n)
        if len(sa_vals) < n:
            raise ValueError(
                f"read_cosmos_v3c_spectrum: truncated Sa block — declared {n} values, "
                f"found {len(sa_vals)} in {path}"
            )
        sa_values = np.array(sa_vals, dtype=float)
        sa_g.append(sa_values * factor / DEFAULT_GRAVITY_MS2)

    return periods, np.array(damping), np.array(sa_g)


# ── CSMIP Volume 3 (response spectra) ──

_CSMIP_V3_BLOCK = 100  # period/spectrum arrays are stored in fixed 100-value blocks
_CSMIP_V3_BLOCK_LINES = 13  # 100 values at 8 per line (last line holds 4)
_CSMIP_V3_WIDTH = 10  # data fields are 8F10.x

_CSMIP_V3_DAMPING_RE = re.compile(r"Damping\s*=\s*(\d*\.?\d+).*Data\s+of", re.IGNORECASE)


def read_csmip_v3_spectrum(path: str):
    """Read a CSMIP (CGS) Volume 3 response-spectrum file (``.v3``).

    Returns the periods, the damping ratio and the spectral acceleration
    (``Sa``), which the format already stores as a fraction of **g**.

    Args:
        path: Path to the ``.v3`` file.

    Returns:
        ``(periods, damping, sa_g)`` — periods (s, ascending), the damping ratio
        (float), and the ``Sa`` ordinates (in g).

    Raises:
        ValueError: If the file cannot be parsed.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [ln.rstrip("\r\n") for ln in f]

    n_periods = None
    for ln in lines:
        m = re.search(r"(\d+)\s+periods", ln, re.IGNORECASE)
        if m:
            n_periods = int(m.group(1))
            break
    if n_periods is None:
        raise ValueError(f"read_csmip_v3_spectrum: no period count in {path}")

    damping = None
    i_damp = None
    for i, ln in enumerate(lines):
        m = _CSMIP_V3_DAMPING_RE.search(ln)
        if m:
            damping = float(m.group(1))
            i_damp = i
            break
    if damping is None:
        raise ValueError(f"read_csmip_v3_spectrum: no damping value in {path}")

    i_fourier = next(
        (i for i, ln in enumerate(lines) if ln.strip().lower().startswith("fourier")), None
    )
    if i_fourier is None:
        raise ValueError(f"read_csmip_v3_spectrum: no Fourier block in {path}")

    # Periods are the 100-value block immediately before the Fourier title line.
    period_lines = lines[i_fourier - _CSMIP_V3_BLOCK_LINES : i_fourier]
    period_vals = _read_fixed_width(period_lines, _CSMIP_V3_WIDTH, _CSMIP_V3_BLOCK)
    if len(period_vals) < n_periods:
        raise ValueError(
            f"read_csmip_v3_spectrum: truncated period block — declared {n_periods} "
            f"periods, found {len(period_vals)} in {path}"
        )
    periods = np.array(period_vals[:n_periods])

    # After the "Damping = … Data of Sd,Sv,Sa,…" title, Sa is the 3rd block.
    sa_start = i_damp + 1 + 2 * _CSMIP_V3_BLOCK_LINES
    sa_lines = lines[sa_start : sa_start + _CSMIP_V3_BLOCK_LINES]
    sa_vals = _read_fixed_width(sa_lines, _CSMIP_V3_WIDTH, _CSMIP_V3_BLOCK)
    if len(sa_vals) < n_periods:
        raise ValueError(
            f"read_csmip_v3_spectrum: truncated Sa block — declared {n_periods} values, "
            f"found {len(sa_vals)} in {path}"
        )
    sa_g = np.array(sa_vals[:n_periods])  # already a fraction of g

    return periods, damping, sa_g
