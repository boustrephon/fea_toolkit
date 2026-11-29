"""Ground motion record I/O and processing.

Provides readers for common ground motion formats (PEER NGA, simple
time-history CSV) and utility functions for scaling, baseline
correction, and spectral matching.

All record functions use the **canonical SI system** — acceleration in
m/s².  PEER ``.AT2`` files store acceleration in g; the values are
converted to m/s² at read time (see :func:`read_peer_record`).
"""

import pathlib
import re
import urllib.parse
import warnings
from dataclasses import dataclass, fields
from typing import Any, Optional

import numpy as np

from ..utils import DEFAULT_GRAVITY_MS2

# ── Ground-motion manifest ───────────────────────────────────────


@dataclass
class GroundMotionManifest:
    """Provenance and fetch metadata for a single ground-motion record.

    A manifest is the repository-safe representation of a record: it records
    *where* a record came from, how to fetch it, and how it should be
    processed, without carrying the waveform itself.  Waveforms are fetched
    into a local ``data/`` mirror by the fetch helpers under ``scripts/`` and
    are never stored in the repository (see the *Ground-Motion Data & Sources*
    document).

    All fields are plain, JSON-friendly values, so a manifest list round-trips
    through :meth:`to_dict` / :meth:`from_dict`.
    """

    record_id: str
    provider: str
    event: str
    station: str
    component: str
    source_url: str
    licence: str = ""
    redistributable: bool = False
    scale_factor: float = 1.0
    rotation: str = "as_recorded"
    note: str = ""

    def to_dict(self) -> dict:
        """Return the manifest as a plain ``dict`` (JSON-serialisable).

        Returns:
            A ``dict`` mapping each field name to its value, suitable for
            ``json.dump`` and for :meth:`from_dict`.
        """
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, payload: dict) -> "GroundMotionManifest":
        """Rebuild a manifest from a :meth:`to_dict` payload.

        Args:
            payload: A ``dict`` whose keys are the manifest's field names,
                as produced by :meth:`to_dict`.

        Returns:
            A new :class:`GroundMotionManifest` carrying the values from
            *payload*.
        """
        return cls(**payload)


def load_manifest_registry(path: str) -> list[GroundMotionManifest]:
    """Load a JSON manifest registry into :class:`GroundMotionManifest` objects.

    The registry is a JSON array of :meth:`GroundMotionManifest.to_dict`
    payloads, written by :func:`save_manifest_registry`.

    Args:
        path: Path to the JSON registry file.

    Returns:
        List of manifests in file order.

    Raises:
        ValueError: If the file is not a JSON array.
    """
    import json

    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    if not isinstance(payload, list):
        raise ValueError(f"Manifest registry must be a JSON array: {path}")
    return [GroundMotionManifest.from_dict(item) for item in payload]


def save_manifest_registry(path: str, manifests: list[GroundMotionManifest]) -> None:
    """Write a list of manifests to a JSON registry file.

    Args:
        path: Destination path.
        manifests: Manifests to serialise, in order.
    """
    import contextlib
    import json
    import os
    import secrets

    dest = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(dest)) or "."

    # Read the destination's existing mode *before* creating or writing the
    # temp file, so a re-save never loosens or tightens an admin-set mode.  A
    # fresh destination (no existing file) keeps the umask-governed mode the
    # temp file is created with below.
    dest_mode = None
    with contextlib.suppress(OSError):
        dest_mode = os.stat(dest).st_mode & 0o777

    # Create the temp file with a requested mode of 0o666 so the process umask
    # restricts it (e.g. 0o644 under umask 0o022) instead of ``mkstemp``'s
    # hardcoded owner-only 0o600.  The unique name plus O_CREAT | O_EXCL keeps
    # exclusive creation without a process-wide ``os.umask`` round-trip.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    tmp = None
    fd = None
    try:
        for _ in range(100):
            candidate = os.path.join(directory, f".manifests-{secrets.token_hex(6)}.json")
            try:
                fd = os.open(candidate, flags, 0o666)
            except FileExistsError:
                continue
            tmp = candidate
            break
        if tmp is None:
            raise OSError("Could not create a unique temporary registry file in " + directory)

        if dest_mode is not None:
            # Apply the destination's mode to the open descriptor *before* any
            # content is written, so the file never briefly exists with a
            # looser mode.  ``os.fchmod`` is unavailable on Windows — fall back
            # to a path-based chmod there.
            if hasattr(os, "fchmod"):
                os.fchmod(fd, dest_mode)
            else:
                os.chmod(tmp, dest_mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = None  # the file object now owns (and will close) the descriptor
            json.dump([m.to_dict() for m in manifests], f, indent=2)
            f.write("\n")
        os.replace(tmp, dest)
    except BaseException:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        raise


# ── Fetch URL helpers ───────────────────────────────────────────

_DIRECT_SUFFIXES = (".at2", ".txt", ".csv")


def source_extension(url: str) -> str:
    """Return the destination file extension for a record's source URL.

    A URL whose path ends in a supported waveform suffix (``.at2``,
    ``.txt``, ``.csv``) keeps that suffix; any other URL — a portal page,
    a query-only link, or a path with no extension — falls back to ``.at2``
    so the fetched file always has a stable extension.

    Args:
        url: The record's source URL.

    Returns:
        The destination file extension (``".at2"``, ``".txt"``,
        ``".csv"``, or ``".at2"`` as the fallback).
    """
    path = urllib.parse.urlparse(url).path
    suffix = pathlib.PurePosixPath(path).suffix.lower()
    return suffix if path.lower().endswith(_DIRECT_SUFFIXES) else ".at2"


def is_direct_url(url: str) -> bool:
    """Whether *url* points directly at a supported waveform file.

    The decision is made on the URL **path** only, so query parameters
    (e.g. ``?download=1``) do not defeat direct-download detection.

    Args:
        url: The record's source URL.

    Returns:
        ``True`` if the URL path ends in a supported waveform suffix,
        ``False`` otherwise.
    """
    path = urllib.parse.urlparse(url).path
    return path.lower().endswith(_DIRECT_SUFFIXES)


# ── PEER NGA record reader ───────────────────────────────────────


#: A signed floating-point value, including scientific notation (``5.0E-03``),
#: a leading-dot form (``.005``) and a trailing-dot form (``5.``, as in
#: ``DT=5.E-03``) — the ways NGA-West2 writes ``DT``.
_FLOAT_VALUE_RE = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"

#: ``DT = <value>`` on a header line (whitespace around ``=`` tolerated, and a
#: comma before ``DT`` — NGA-West2's ``NPTS=  5, DT=  0.005`` header form).
_DT_RE = re.compile(rf"(?:^|[\s,])DT\s*=\s*({_FLOAT_VALUE_RE})", re.IGNORECASE)

#: ``NPTS = <int>`` on a header line.
_NPTS_RE = re.compile(r"(?:^|\s)NPTS\s*=\s*(\d+)", re.IGNORECASE)

#: Positional header form ``<NPTS> <DT> NPTS, DT`` — an older PEER header where
#: the two values precede their labels (e.g. ``18000 0.0050 NPTS, DT``).
_POSITIONAL_NPTS_DT_RE = re.compile(
    rf"^\s*(\d+)\s+({_FLOAT_VALUE_RE})\s*[,]?\s*NPTS\s*[,]?\s*DT\b",
    re.IGNORECASE,
)


def read_peer_record(path: str) -> tuple[np.ndarray, np.ndarray]:
    """Read a PEER NGA strong motion record.

    PEER NGA format (``.AT2``) has a header with metadata followed by
    acceleration values in g, one per line.  ``DT`` (time step) and
    ``NPTS`` (sample count) are read from the header; ``DT`` tolerates
    scientific notation, a leading-dot form and a trailing-dot form (as in
    ``DT=5.E-03``), and the older positional ``<NPTS> <DT> NPTS, DT`` form
    (e.g. ``18000 0.0050 NPTS, DT``) is also recognised.  ``NPTS`` is
    checked against the number of values parsed so a truncated record warns.

    Args:
        path: Path to the ``.AT2`` file.

    Returns:
        ``(times, accel)`` tuple — time points (s) and acceleration values
        in **m/s²**.  PEER ``.AT2`` files store acceleration in g; values
        are converted to the module's canonical SI system at read time
        using :data:`fea_toolkit.utils.DEFAULT_GRAVITY_MS2` (9.80665).

    Raises:
        ValueError: If the file cannot be parsed.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    data_lines: list[str] = []
    dt = 0.005  # default time step (fallback if no DT header)
    npts: Optional[int] = None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "npts" in low or "dt" in low:
            # Parse DT and NPTS from the header (possibly on the same line),
            # tolerating scientific notation, leading-dot and trailing-dot DT
            # values (e.g. ``5.0E-03``, ``.005``, ``5.E-03``).
            m_dt = _DT_RE.search(stripped)
            if m_dt:
                dt = float(m_dt.group(1))
            m_npts = _NPTS_RE.search(stripped)
            if m_npts:
                npts = int(m_npts.group(1))
            # Positional header form: ``<NPTS> <DT> NPTS, DT`` (an older PEER
            # header where the values precede their labels).  Fill in only the
            # values the key=value forms did not already set.
            m_pos = _POSITIONAL_NPTS_DT_RE.search(stripped)
            if m_pos:
                if m_npts is None:
                    npts = int(m_pos.group(1))
                if m_dt is None:
                    dt = float(m_pos.group(2))
            continue  # skip recognized header metadata
        try:
            float(stripped.split()[0])
            data_lines.extend(stripped.split())
        except (ValueError, IndexError):
            pass  # non-header, non-numeric — ignore
    # If DT was not found in the header, the 0.005 fallback remains in effect.
    # This matches the PEER NGA database convention where a missing DT header
    # typically implies a 0.005 s time step.

    if not data_lines:
        raise ValueError(f"No numeric data found in PEER record: {path}")

    accel = np.array([float(v) for v in data_lines], dtype=np.float64)
    if npts is not None and npts != len(accel):
        warnings.warn(
            f"PEER record {path}: header NPTS={npts} but {len(accel)} values "
            "were parsed — the record may be truncated.",
            stacklevel=2,
        )
    times = np.arange(len(accel), dtype=np.float64) * dt
    # PEER NGA .AT2 stores acceleration in g — convert to the module's
    # canonical SI system (m/s²) so every reader/processor shares one unit.
    accel = accel * DEFAULT_GRAVITY_MS2
    return times, accel


def read_peer_spectrum(path: str) -> tuple[np.ndarray, np.ndarray, float]:
    """Read a PEER NGA response-spectrum file (``.000`` / ``.020`` / ``.050`` / …).

    The PEER spectrum format is a 4-line header (the fourth line carries the
    column labels and ``DAMP``) followed by rows of 9 space-separated values in
    the order ``FREQ NO, FREQ, RD, RV, PRV, AA, PAA, MAG RAT, PER``.  The period
    (s) is column 9 (``PER``) and the absolute spectral acceleration in **g** is
    column 6 (``AA``).  The file lists periods **descending** (by increasing
    frequency), so the returned arrays are re-ordered ascending.

    Args:
        path: Path to the ``.050``-style spectrum file.

    Returns:
        ``(T, Sa, damping)`` — period (s) ascending, spectral acceleration in
        **g** (the ``AA`` column), and the damping ratio read from the header's
        ``DAMP`` (default 0.05).

    Raises:
        ValueError: If the file contains no spectrum rows.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    damping = 0.05
    aa_idx = per_idx = None
    rows: list = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if "DAMP" in upper and "PER" in upper and "AA" in upper:
            # Header line, e.g. ``NO FREQ=112,DAMP=.050: FREQ NO,FREQ,RD,RV,PRV,AA,PAA,MAG RAT,PER``.
            m = re.search(r"DAMP\s*=\s*([0-9.eE+-]+)", stripped, re.IGNORECASE)
            if m:
                damping = float(m.group(1))
            names = [name.strip().upper() for name in stripped.split(":")[-1].split(",")]
            if len(names) >= 9:
                aa_idx = names.index("AA")
                per_idx = names.index("PER")
            continue
        tokens = stripped.split()
        if len(tokens) != 9:
            continue
        try:
            values = [float(t) for t in tokens]
        except ValueError:
            continue
        rows.append(values)

    if not rows:
        raise ValueError(f"No spectrum data found in PEER spectrum file: {path}")
    if aa_idx is None:
        aa_idx, per_idx = 5, 8
    T = np.array([r[per_idx] for r in rows], dtype=float)
    Sa = np.array([r[aa_idx] for r in rows], dtype=float)
    order = np.argsort(T)
    return T[order], Sa[order], damping


def read_time_history_csv(
    path: str, col_time: int = 0, col_accel: int = 1, skip_header: int = 1
) -> tuple[np.ndarray, np.ndarray]:
    """Read a simple CSV time history.

    Args:
        path: CSV file path.
        col_time: Zero-indexed column for time (s).
        col_accel: Zero-indexed column for acceleration (m/s²).
        skip_header: Number of header rows to skip.

    Returns:
        ``(times, accel)`` — time points (s) and acceleration values
        (m/s²).
    """
    data = np.loadtxt(path, delimiter=",", skiprows=skip_header, ndmin=2)
    return data[:, col_time], data[:, col_accel]


def parse_smc(text: str) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Parse a USGS NSMP SMC-format (corrected accelerogram) text.

    The SMC ("Strong Motion Coordinate") format is the USGS National
    Strong-Motion Project's ASCII strong-motion format: 11 fixed text-header
    lines, 6 lines of 8 integer-header values (``8I10``), 10 lines of 5
    real-header values (``5E15.7``), a variable number of comment lines (given
    by integer-header cell 16), then the time series — 8 fixed-width values of
    10 characters per line (``8E10.4``).

    Args:
        text: Raw text of an SMC-format file.

    Returns:
        ``(times, accel, meta)`` — time (s), acceleration (m/s², converted from
        the file's cm/s²), and a metadata dict (``station``, ``component``
        azimuth, ``orientation`` degrees, ``npts``, ``dt``, ``sample_rate``).

    Raises:
        ValueError: If the header or time series cannot be parsed.
    """
    lines = text.replace("\r", "").split("\n")
    if len(lines) < 27:
        raise ValueError("SMC file too short to contain the 27 header lines")
    ints = [int(tok) for ln in lines[11:17] for tok in ln.split()]
    reals = [float(tok) for ln in lines[17:27] for tok in ln.split()]
    if len(ints) < 17 or len(reals) < 2:
        raise ValueError("SMC header is missing the integer/real header values")
    npts = ints[16]  # number of time-series values (integer cell 17)
    num_comments = ints[15]  # number of comment lines (integer cell 16)
    sample_rate = reals[1]  # Hz (real cell 2)
    if npts <= 0 or sample_rate <= 0:
        raise ValueError(f"bad SMC header: npts={npts}, sample_rate={sample_rate}")
    dt = 1.0 / sample_rate

    # Station / component metadata (text-header line 6).
    st_line = lines[5]
    if "component=" in st_line:
        station = st_line.split("component=")[0].replace("station =", "").strip()
        component = st_line.split("component=")[1].strip()
    else:
        station, component = st_line.strip(), ""
    orientation = ints[13] if len(ints) > 13 else None  # degrees east of north

    # Time series: 8 fixed-width values of 10 characters per line.
    data_start = 27 + num_comments
    values: list[float] = []
    for raw in lines[data_start:]:
        stripped = raw.rstrip()
        for i in range(0, len(stripped), 10):
            chunk = stripped[i : i + 10].strip()
            if chunk:
                values.append(float(chunk))
                if len(values) >= npts:
                    break
        if len(values) >= npts:
            break
    if len(values) < npts:
        raise ValueError(f"SMC data has {len(values)} values, expected {npts}")
    accel_cms2 = np.asarray(values[:npts], dtype=float)
    times = np.arange(npts, dtype=float) * dt
    accel = accel_cms2 / 100.0  # cm/s² → m/s²
    meta = {
        "station": station,
        "component": component,
        "orientation": orientation,
        "npts": npts,
        "dt": dt,
        "sample_rate": sample_rate,
    }
    return times, accel, meta


def read_smc_record(path: str) -> tuple[np.ndarray, np.ndarray]:
    """Read a USGS NSMP SMC-format accelerogram, returning ``(times, accel)``.

    Args:
        path: Path to the ``.smc`` file.

    Returns:
        ``(times, accel)`` — time points (s) and acceleration (m/s²).

    Raises:
        ValueError: If the file cannot be parsed.
    """
    with open(path, encoding="utf-8", errors="replace") as fh:
        times, accel, _ = parse_smc(fh.read())
    return times, accel


# ── Scaling ───────────────────────────────────────────────────────


def scale_to_pga(times: np.ndarray, accel: np.ndarray, target_pga: float) -> np.ndarray:
    """Scale accelerations to a target peak ground acceleration.

    Args:
        times: Time points (s) — accepted for API symmetry with other
            scaling helpers but not used in the computation.
        accel: Acceleration values (same units as *target_pga*).
        target_pga: Desired peak ground acceleration (same units as
            *accel*).

    Returns:
        Scaled acceleration record.
    """
    current_pga = np.max(np.abs(accel))
    if current_pga < 1e-12:
        return accel
    scale_factor = target_pga / current_pga
    return accel * scale_factor


def scale_to_target_sa(
    times: np.ndarray,
    accel: np.ndarray,
    target_sa: float,
    period: float,
    damping: float = 0.05,
) -> np.ndarray:
    """Scale accelerations so the spectral acceleration at *period*
    matches *target_sa* (approximate single-point matching).

    Args:
        times: Time points (s).
        accel: Acceleration values (m/s²).
        target_sa: Desired spectral acceleration at *period* (m/s²).
        period: Period (s).
        damping: Damping ratio for spectral acceleration.

    Returns:
        Scaled acceleration record.
    """
    # Compute response spectrum via Newmark-beta linear acceleration integration
    dt = times[1] - times[0] if len(times) > 1 else 0.005
    w = 2.0 * np.pi / period

    # Newmark linear acceleration coefficients (gamma=0.5, beta=1/6)
    gamma = 0.5
    beta = 1.0 / 6.0

    npts = len(accel)
    u = np.zeros(npts)
    v = np.zeros(npts)
    a = np.zeros(npts)
    # Initial acceleration from SDOF equation: m*a[0] + c*v[0] + k*u[0] = -m*accel[0]
    # with u[0]=v[0]=0 → a[0] = -accel[0]
    a[0] = -accel[0]

    # Effective stiffness: k_eff = k + gamma*c/(beta*dt) + 1/(beta*dt^2)  (per unit mass)
    # c = 2*damping*w, k = w^2
    c = 2.0 * damping * w
    k_eff = w**2 + (gamma * c) / (beta * dt) + 1.0 / (beta * dt**2)

    for i in range(1, npts):
        # Effective load per unit mass (standard Newmark formulation):
        # p_eff = -accel[i] + a_bar*u[i-1] + b_bar*v[i-1] + c_bar*a[i-1]
        # where a_bar = 1/(beta*dt^2), b_bar = gamma/(beta*dt), c_bar = 1/(beta*dt) - 1/(2*beta)
        # (consistent with k_eff = k + gamma*c/(beta*dt) + 1/(beta*dt^2))
        p_eff = (
            -accel[i]
            + (1.0 / (beta * dt**2)) * u[i - 1]
            + (gamma / (beta * dt)) * v[i - 1]
            + (1.0 / (beta * dt) - 1.0 / (2.0 * beta)) * a[i - 1]
        )
        u[i] = p_eff / k_eff
        # Newmark state update (gamma=0.5, beta=1/6 linear acceleration)
        # Standard formulas: v[i] = v[i-1] + dt*((1-gamma)*a[i-1] + gamma*a[i])
        #                    a[i] = (u[i]-u[i-1])/(beta*dt^2) - v[i-1]/(beta*dt) - (1/(2*beta)-1)*a[i-1]
        v[i] = v[i - 1] + dt * ((1.0 - gamma) * a[i - 1] + gamma * a[i])
        a[i] = (
            (u[i] - u[i - 1]) / (beta * dt**2)
            - v[i - 1] / (beta * dt)
            - (1.0 / (2.0 * beta) - 1.0) * a[i - 1]
        )

    current_sa = np.max(np.abs(u)) * w**2
    if current_sa < 1e-12:
        return accel
    return accel * (target_sa / current_sa)


# ── Baseline correction ───────────────────────────────────────────


def baseline_correct(times: np.ndarray, accel: np.ndarray, order: int = 3) -> np.ndarray:
    """Remove polynomial baseline drift from an acceleration record.

    Args:
        times: Time points (s).
        accel: Acceleration values.
        order: Polynomial order for baseline fit (default 3).

    Returns:
        Baseline-corrected acceleration.
    """
    coeffs = np.polyfit(times, accel, order)
    baseline = np.polyval(coeffs, times)
    return accel - baseline


# ── Record metadata ───────────────────────────────────────────────


def record_summary(times: np.ndarray, accel: np.ndarray) -> dict:
    """Return summary statistics for a ground motion record.

    ``accel`` must be in m/s² — the canonical unit of this module (see
    :func:`read_peer_record` / :func:`read_time_history_csv`).

    Returns:
        Dict with keys ``"duration"``, ``"npts"``, ``"dt"``, ``"pga"``,
        ``"pgv"`` (approximate), ``"ai"`` (Arias intensity), ``"cav"``
        (cumulative absolute velocity).
    """
    dt = times[1] - times[0] if len(times) > 1 else 0.005
    duration = times[-1] - times[0]
    pga = np.max(np.abs(accel))

    # Approximate PGV from cumulative trapezoidal integration
    vel = np.cumsum(accel) * dt
    pgv = np.max(np.abs(vel))

    # Arias intensity (integral of a² dt) — accel is in m/s², so the SI
    # gravitational constant normalises the squared-m/s² integrand.
    ai = (np.pi / (2.0 * DEFAULT_GRAVITY_MS2)) * np.trapezoid(accel**2, times)

    # Cumulative absolute velocity
    cav = np.trapezoid(np.abs(accel), times)

    return {
        "duration": float(duration),
        "npts": len(times),
        "dt": float(dt),
        "pga": float(pga),
        "pgv": float(pgv),
        "ai": float(ai),
        "cav": float(cav),
    }


def select_component_by_pga(
    candidates: dict[str, tuple[np.ndarray, np.ndarray]],
    target_pga_g: float,
) -> Optional[str]:
    """Return the component whose PGA (in g) is closest to *target_pga_g*.

    Used to pick the horizontal component of a station whose recorded peak
    ground acceleration matches a published value (e.g. IK-2005 Table 4.2),
    since a paper often reports one component without its azimuth.

    Args:
        candidates: Mapping of component label → ``(times, accel)`` with
            ``accel`` in m/s² (the module's canonical unit).
        target_pga_g: Target peak ground acceleration in g.

    Returns:
        The label of the closest component, or ``None`` when *candidates*
        is empty.
    """
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda label: abs(
            record_summary(*candidates[label])["pga"] / DEFAULT_GRAVITY_MS2 - target_pga_g
        ),
    )
