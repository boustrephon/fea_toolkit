"""Seismic-input library — named response spectra and ground-motion records.

This module is the session-scoped store for the seismic inputs a user imports or
generates in the GUI, and the resolver that turns them into the concrete
``(T, Sa)`` ordinates a response-spectrum analysis consumes.  It is Qt-free and
OpenSees-free, so it is reusable from scripts and recipes — not just the GUI —
and importing it never loads the solver.

Two kinds of entry live here:

* :class:`SpectrumEntry` — a **declarative** spectrum: generated from a design
  code, derived from a named ground-motion record, or imported as explicit
  ``(T, Sa)`` arrays.  It stores the *definition* (code + parameters, record
  name + grid, or arrays), not a resolved snapshot, so the library round-trips
  through JSON losslessly and re-resolves deterministically in the model's own
  unit system.
* :class:`GroundMotionEntry` — a named record: the path to a waveform file
  (PEER ``.AT2``, USGS ``.smc``, or a two-column CSV) plus optional processing
  (baseline correction, PGA scaling, an amplitude factor).  The waveform itself
  is never inlined — matching the :class:`~fea_toolkit.io.ground_motion.GroundMotionManifest`
  philosophy that waveforms live on disk, not in the document.

:class:`SeismicInputLibrary` holds both collections and resolves them.

Unit contract
-------------
* :meth:`SeismicInputLibrary.resolve_spectrum` returns ordinates in the
  **model's** acceleration units when *units* is supplied (SI m/s² otherwise).
* :meth:`SeismicInputLibrary.resolve_record` always returns the waveform in
  **SI** (m/s²) — the canonical unit of :mod:`fea_toolkit.io.ground_motion`.

Code-spectrum accelerations (an EC8 ``ag_r`` or an IEC ``pga``) are authored
**in SI (m/s²)** and scaled to model units exactly once at resolution, in line
with the project's unit-handling convention.
"""

import pathlib
import re
from dataclasses import dataclass, field, fields
from typing import Optional

from .utils import DEFAULT_GRAVITY_MS2, acceleration_scale_factor, length_scale_factor

__all__ = ["GroundMotionEntry", "SeismicInputLibrary", "SpectrumEntry"]

#: The spectrum-entry kinds :meth:`SeismicInputLibrary.resolve_spectrum` reads.
_SPECTRUM_KINDS = ("code", "arrays", "record")

#: The acceleration units an imported spectrum ordinate may be authored in,
#: mapped to the factor that converts one ordinate to m/s².  ``"si"`` (and its
#: spelled-out ``"m/s2"``) is the SI base.  ``"model"`` is special-cased:
#: ordinates are already in the model's own units.
_ACCEL_UNITS_TO_M_S2: dict[str, float] = {
    "g": DEFAULT_GRAVITY_MS2,
    "si": 1.0,
    "m/s2": 1.0,
    "cm/s2": 0.01,
    "in/s2": 0.0254,
    "ft/s2": 0.3048,
}

#: PEER response-spectrum files use the damping ratio (as a decimal fraction)
#: as their extension — e.g. ``.050`` for 5 % damping.
_PEER_SPECTRUM_EXTENSIONS = (".000", ".020", ".050", ".100", ".150", ".200")

#: File-spelled acceleration units → the canonical ``unit`` token, matching the
#: spellings the QuakeManager generic text format documents (``G``, ``IN/S/S``,
#: ``IN/S2``, ``FT/S/S``, ``FT/S2``, ``CM/S/S``, ``CM/S2``, ``M/S/S``, ``M/S2``).
_UNIT_SPELLING_MAP = {
    "G": "g",
    "M/S/S": "m/s2",
    "M/S2": "m/s2",
    "M/SEC/SEC": "m/s2",
    "CM/S/S": "cm/s2",
    "CM/S2": "cm/s2",
    "IN/S/S": "in/s2",
    "IN/S2": "in/s2",
    "FT/S/S": "ft/s2",
    "FT/S2": "ft/s2",
}


def _known_field_names(cls: type) -> set:
    """The dataclass field names, used to ignore unknown keys on ``from_dict``."""
    return {f.name for f in fields(cls)}


@dataclass
class SpectrumEntry:
    """A declarative response-spectrum definition held in the library.

    Exactly one of the three ``kind`` branches is populated:

    * ``"code"`` — a design-code spectrum, built from :attr:`code` + :attr:`params`
      via the :class:`~fea_toolkit.spectrum.ResponseSpectrum` factories.
    * ``"arrays"`` — imported ``(T, Sa)`` ordinates in :attr:`T` / :attr:`Sa`.
    * ``"record"`` — derived from a named ground-motion record in the same
      library, sampled over :attr:`periods` at damping :attr:`zeta`.

    Attributes:
        name: Library key and display name.
        kind: ``"code"``, ``"arrays"`` or ``"record"``.
        code: Design-code label for ``kind="code"`` — ``"GB50011"``, ``"EC8"``
            or ``"IEC62271-207"``.
        params: Factory keyword arguments for ``kind="code"``.  Acceleration
            values (``ag_r``, ``pga``) are authored in SI (m/s²).
        T: Period ordinates (s) for ``kind="arrays"``.
        Sa: Spectral accelerations for ``kind="arrays"``.
        unit: Unit of :attr:`Sa` for ``kind="arrays"`` — ``"model"`` (returned
            as-is) or an acceleration unit converted to SI and scaled to model
            units at resolution: ``"si"`` / ``"m/s2"`` (SI), ``"g"``,
            ``"cm/s2"``, ``"in/s2"`` or ``"ft/s2"``.
        record: Name of the :class:`GroundMotionEntry` for ``kind="record"``.
        periods: Optional explicit period grid (s) for ``kind="record"``; an
            empty list selects the default grid.
        zeta: Damping ratio for ``kind="record"``.
        description: Optional free-text note.
    """

    name: str
    kind: str
    code: str = ""
    params: dict = field(default_factory=dict)
    T: list = field(default_factory=list)
    Sa: list = field(default_factory=list)
    unit: str = "model"
    record: str = ""
    periods: list = field(default_factory=list)
    zeta: float = 0.05
    description: str = ""

    def __post_init__(self) -> None:
        if self.kind not in _SPECTRUM_KINDS:
            raise ValueError(
                f"SpectrumEntry kind must be one of {_SPECTRUM_KINDS}, got {self.kind!r}"
            )

    def to_dict(self) -> dict:
        """Return the entry as a plain ``dict`` (JSON-serialisable)."""
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, payload: dict) -> "SpectrumEntry":
        """Rebuild an entry from a :meth:`to_dict` payload.

        Unknown keys (from a newer schema) are ignored.
        """
        known = _known_field_names(cls)
        return cls(**{k: v for k, v in payload.items() if k in known})

    # ── Factories ─────────────────────────────────────────────────────

    @classmethod
    def from_code(
        cls, name: str, code: str, params: Optional[dict] = None, *, description: str = ""
    ) -> "SpectrumEntry":
        """A design-code spectrum entry (``kind="code"``).

        Args:
            name: Library key and display name.
            code: ``"GB50011"``, ``"EC8"`` or ``"IEC62271-207"``.
            params: Factory keyword arguments (accelerations in SI m/s²).
            description: Optional free-text note.
        """
        return cls(
            name=name, kind="code", code=code, params=dict(params or {}), description=description
        )

    @classmethod
    def from_arrays_data(
        cls, name: str, T: list, Sa: list, *, unit: str = "model", description: str = ""
    ) -> "SpectrumEntry":
        """An imported ``(T, Sa)`` spectrum entry (``kind="arrays"``).

        Args:
            name: Library key and display name.
            T: Period ordinates (s).
            Sa: Spectral accelerations.
            unit: ``"model"`` (as-is) or an acceleration unit — ``"si"`` /
            ``"m/s2"`` (SI), ``"g"``, ``"cm/s2"``, ``"in/s2"``, ``"ft/s2"`` —
            converted to SI and then to model units at resolution.
            description: Optional free-text note.
        """
        return cls(
            name=name, kind="arrays", T=list(T), Sa=list(Sa), unit=unit, description=description
        )

    @classmethod
    def from_record(
        cls,
        name: str,
        record: str,
        *,
        periods: Optional[list] = None,
        zeta: float = 0.05,
        description: str = "",
    ) -> "SpectrumEntry":
        """A record-derived spectrum entry (``kind="record"``).

        Args:
            name: Library key and display name.
            record: Name of a :class:`GroundMotionEntry` in the same library.
            periods: Optional explicit period grid (s); ``None`` uses the default.
            zeta: Damping ratio.
            description: Optional free-text note.
        """
        return cls(
            name=name,
            kind="record",
            record=record,
            periods=list(periods or []),
            zeta=zeta,
            description=description,
        )

    @classmethod
    def from_file(
        cls,
        name: str,
        path: str,
        *,
        unit: Optional[str] = None,
        column: int = 1,
        description: str = "",
    ) -> "SpectrumEntry":
        """An imported spectrum from a file (PEER or generic text/CSV).

        The unit is auto-detected when *unit* is ``None``: a PEER spectrum file
        (extension ``.050`` etc., or a header carrying ``NO FREQ … DAMP``)
        carries ``AA`` in g, and a generic CSV may carry a ``… UNITS OF (…)``
        line (otherwise the documented default, g).
        Pass an explicit *unit* to override — ``"g"``, ``"m/s2"``, ``"cm/s2"``,
        ``"in/s2"``, ``"ft/s2"`` or ``"model"``.

        Args:
            name: Library key and display name.
            path: Path to the spectrum file.
            unit: Optional unit override; ``None`` auto-detects.
            column: For a CSV, the 1-based spectral-acceleration column to read
                (default 1 — the first value after the period).  Ignored for a
                PEER spectrum file.
            description: Optional free-text note.

        Returns:
            An ``"arrays"`` entry holding the parsed ``(T, Sa)`` ordinates.
        """
        ext = pathlib.Path(path).suffix.lower()
        if ext in _PEER_SPECTRUM_EXTENSIONS or _sniff_peer_spectrum(path):
            from .io.ground_motion import read_peer_spectrum

            T, Sa, damping = read_peer_spectrum(path)
            resolved_unit = "g" if unit is None else unit
            return cls(
                name=name,
                kind="arrays",
                T=[float(t) for t in T],
                Sa=[float(s) for s in Sa],
                unit=resolved_unit,
                zeta=damping,
                description=description or f"PEER spectrum, {damping * 100.0:.1f}% damping",
            )
        T, Sa, detected_unit = read_spectrum_csv(path, column=column)
        return cls(
            name=name,
            kind="arrays",
            T=[float(t) for t in T],
            Sa=[float(s) for s in Sa],
            unit=detected_unit if unit is None else unit,
            description=description,
        )


@dataclass
class GroundMotionEntry:
    """A named ground-motion record held in the library.

    The waveform is read from :attr:`path` on demand; the file is never inlined.
    Processing is applied in this order at resolution: baseline correction,
    then PGA scaling, then the amplitude :attr:`scale` factor.

    Attributes:
        name: Library key and display name.
        kind: ``"file"`` — the only supported source today.
        path: Path to the waveform file (PEER ``.AT2``, USGS ``.smc``, or a
            two-column CSV).
        format: File format override — ``""`` auto-detects from the extension;
            otherwise one of ``".at2"``, ``".smc"``, ``".csv"``.
        baseline: Apply :func:`~fea_toolkit.io.ground_motion.baseline_correct`.
        scale: Amplitude factor applied after baseline/PGA processing.
        target_pga: Optional target peak ground acceleration (SI m/s²) applied
            via :func:`~fea_toolkit.io.ground_motion.scale_to_pga`.
        description: Optional free-text note.
    """

    name: str
    kind: str = "file"
    path: str = ""
    format: str = ""
    baseline: bool = False
    scale: float = 1.0
    target_pga: Optional[float] = None
    description: str = ""

    def to_dict(self) -> dict:
        """Return the entry as a plain ``dict`` (JSON-serialisable)."""
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, payload: dict) -> "GroundMotionEntry":
        """Rebuild an entry from a :meth:`to_dict` payload.

        Unknown keys (from a newer schema) are ignored.
        """
        known = _known_field_names(cls)
        return cls(**{k: v for k, v in payload.items() if k in known})

    # ── Factory ───────────────────────────────────────────────────────

    @classmethod
    def from_file(
        cls,
        name: str,
        path: str,
        *,
        format: str = "",
        baseline: bool = False,
        scale: float = 1.0,
        target_pga: Optional[float] = None,
        description: str = "",
    ) -> "GroundMotionEntry":
        """A file-backed record entry, auto-detecting the format from the extension.

        Args:
            name: Library key and display name.
            path: Path to the waveform file (PEER ``.AT2``, USGS ``.smc``, or CSV).
            format: File format override (``""`` auto-detects from the extension).
            baseline: Apply baseline correction on read.
            scale: Amplitude factor applied after baseline/PGA processing.
            target_pga: Optional target peak ground acceleration (SI m/s²).
            description: Optional free-text note.
        """
        return cls(
            name=name,
            kind="file",
            path=path,
            format=format or pathlib.Path(path).suffix.lower(),
            baseline=baseline,
            scale=scale,
            target_pga=target_pga,
            description=description,
        )


#: The library document's schema version, written into
#: :meth:`SeismicInputLibrary.to_dict`.
_SCHEMA_VERSION = 1


@dataclass
class SeismicInputLibrary:
    """A named collection of response spectra and ground-motion records.

    Entries are declarative (see :class:`SpectrumEntry` /
    :class:`GroundMotionEntry`), so the library serialises losslessly to JSON
    and re-resolves deterministically.  Resolution is unit-aware: spectra come
    back in model units when *units* is supplied, records always in SI (m/s²).
    """

    spectra: dict = field(default_factory=dict)
    records: dict = field(default_factory=dict)

    # ── Collection management ─────────────────────────────────────────

    def add_spectrum(self, entry: SpectrumEntry) -> None:
        """Insert or replace the named spectrum entry."""
        self.spectra[entry.name] = entry

    def add_record(self, entry: GroundMotionEntry) -> None:
        """Insert or replace the named record entry."""
        self.records[entry.name] = entry

    def get_spectrum(self, name: str) -> SpectrumEntry:
        """Return the named spectrum entry."""
        return self.spectra[name]

    def get_record(self, name: str) -> GroundMotionEntry:
        """Return the named record entry."""
        return self.records[name]

    def remove_spectrum(self, name: str) -> Optional[SpectrumEntry]:
        """Remove and return the named spectrum entry, or ``None``."""
        return self.spectra.pop(name, None)

    def remove_record(self, name: str) -> Optional[GroundMotionEntry]:
        """Remove and return the named record entry, or ``None``."""
        return self.records.pop(name, None)

    def list_spectra(self) -> list:
        """The spectrum names, in insertion order."""
        return list(self.spectra)

    def list_records(self) -> list:
        """The record names, in insertion order."""
        return list(self.records)

    # ── Resolution ─────────────────────────────────────────────────────

    def resolve_spectrum(self, name: str, *, units: Optional[dict] = None):
        """Resolve the named spectrum to a :class:`~fea_toolkit.spectrum.ResponseSpectrum`.

        Args:
            name: The spectrum entry's name.
            units: Optional model units dict.  When given, code- and
                record-derived ordinates are scaled SI → model units; imported
                ``"arrays"`` entries are converted to SI (always) and likewise
                scaled to model units.

        Returns:
            A :class:`~fea_toolkit.spectrum.ResponseSpectrum` whose ``Sa``
            ordinates are in model units when *units* was supplied, and SI
            (m/s²) otherwise.

        Raises:
            ValueError: If the name is unknown or the entry cannot be resolved.
        """
        entry = self.spectra.get(name)
        if entry is None:
            raise ValueError(
                f"seismic library: no spectrum named {name!r}; known: {sorted(self.spectra)}"
            )

        if entry.kind == "code":
            return self._resolve_code(entry, units)
        if entry.kind == "record":
            return self._resolve_record_spectrum(entry, units)
        return self._resolve_arrays(entry, units)

    def resolve_record(self, name: str):
        """Read the named record, applying its declared processing.

        Args:
            name: The record entry's name.

        Returns:
            ``(times, accel)`` — time points (s) and acceleration in **SI**
            (m/s²), the canonical unit of :mod:`fea_toolkit.io.ground_motion`.

        Raises:
            ValueError: If the name is unknown or the file cannot be read.
        """
        from .io.ground_motion import baseline_correct, scale_to_pga

        entry = self.records.get(name)
        if entry is None:
            raise ValueError(
                f"seismic library: no record named {name!r}; known: {sorted(self.records)}"
            )
        if entry.kind != "file":
            raise ValueError(f"seismic library: unsupported record kind {entry.kind!r}")
        if not entry.path:
            raise ValueError(f"seismic library: record {name!r} has no path")

        times, accel = _read_record(entry.path, entry.format)
        if entry.baseline:
            accel = baseline_correct(times, accel)
        if entry.target_pga is not None:
            accel = scale_to_pga(times, accel, entry.target_pga)
        if entry.scale != 1.0:
            accel = accel * entry.scale
        return times, accel

    # ── Spectrum kind resolvers ───────────────────────────────────────

    def _resolve_code(self, entry: SpectrumEntry, units: Optional[dict]):
        from .spectrum import ResponseSpectrum

        code = entry.code
        params = dict(entry.params)
        if code == "GB50011":
            spec = ResponseSpectrum.from_gb50011(**params)
        elif code == "EC8":
            spec = ResponseSpectrum.from_eurocode8(**params)
        elif code == "IEC62271-207":
            spec = ResponseSpectrum.from_iec62271(**params)
        else:
            raise ValueError(f"seismic library: unknown spectrum code {code!r}")

        if units is not None:
            factor = acceleration_scale_factor(units)
            spec = ResponseSpectrum(
                T=spec.T,
                Sa=[s * factor for s in spec.Sa],
                code=spec.code,
                description=entry.description or spec.description,
            )
        return spec

    def _resolve_record_spectrum(self, entry: SpectrumEntry, units: Optional[dict]):
        from .spectrum import response_spectrum_from_record

        times, accel = self.resolve_record(entry.record)
        return response_spectrum_from_record(
            times,
            accel,
            periods=entry.periods or None,
            zeta=entry.zeta,
            units=units,
            description=entry.description,
        )

    def _resolve_arrays(self, entry: SpectrumEntry, units: Optional[dict]):
        from .spectrum import ResponseSpectrum

        T = list(entry.T)
        Sa = list(entry.Sa)
        unit = entry.unit or "model"
        if unit != "model":
            factor = _ACCEL_UNITS_TO_M_S2.get(unit)
            if factor is None:
                raise ValueError(f"seismic library: unknown spectrum unit {unit!r}")
            Sa = [s * factor for s in Sa]  # always convert to SI (m/s²)
            if units is not None:
                Sa = [s * length_scale_factor(units) for s in Sa]  # SI → model units
        return ResponseSpectrum.from_arrays(T, Sa, code="Imported", description=entry.description)

    # ── Serialisation ─────────────────────────────────────────────────

    def to_dict(self) -> dict:
        """Return the library as a plain ``dict`` (JSON-serialisable)."""
        return {
            "__schema_version__": _SCHEMA_VERSION,
            "spectra": {name: entry.to_dict() for name, entry in self.spectra.items()},
            "records": {name: entry.to_dict() for name, entry in self.records.items()},
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "SeismicInputLibrary":
        """Rebuild a library from a :meth:`to_dict` payload."""
        library = cls()
        for _name, item in (payload.get("spectra") or {}).items():
            library.add_spectrum(SpectrumEntry.from_dict(item))
        for _name, item in (payload.get("records") or {}).items():
            library.add_record(GroundMotionEntry.from_dict(item))
        return library


def _read_record(path: str, fmt: str):
    """Read a waveform file, dispatching on its format.

    Args:
        path: Path to the waveform file.
        fmt: Format override (``""`` auto-detects from the extension).

    Returns:
        ``(times, accel)`` in SI (m/s²).

    Raises:
        ValueError: If the file cannot be parsed.
    """
    from .io.ground_motion import read_peer_record, read_smc_record, read_time_history_csv

    ext = (fmt or pathlib.Path(path).suffix).lower()
    if ext in (".at2", "at2", "peer"):
        return read_peer_record(path)
    if ext in (".smc", "smc"):
        return read_smc_record(path)
    if ext in (".csv", "csv"):
        return read_time_history_csv(path)
    return read_peer_record(path)


def _normalise_accel_unit(text: str) -> Optional[str]:
    """Map a file-spelled acceleration unit to a canonical ``unit`` token.

    Accepts the spellings the QuakeManager generic text format documents —
    ``G``, ``IN/S/S``, ``IN/S2``, ``FT/S/S``, ``FT/S2``, ``CM/S/S``, ``CM/S2``,
    ``M/S/S``, ``M/S2`` (plus a few equivalents) — and returns the canonical
    token ``"g"``, ``"in/s2"``, ``"ft/s2"``, ``"cm/s2"`` or ``"m/s2"``.
    Returns ``None`` when *text* does not name a recognised unit.
    """
    token = text.strip().upper().replace("²", "2").replace("³", "3")
    token = re.sub(r"\s+", " ", token)
    return _UNIT_SPELLING_MAP.get(token)


def _sniff_peer_spectrum(path: str) -> bool:
    """Whether *path* looks like a PEER 9-column spectrum file, whatever its extension.

    The PEER spectrum header's fourth line carries ``NO FREQ=…,DAMP=…`` followed
    by the column labels ``FREQ NO,FREQ,RD,RV,PRV,AA,PAA,MAG RAT,PER``.  A file
    that has been renamed (or lost its ``.050`` extension) is still routed to
    :func:`~fea_toolkit.io.ground_motion.read_peer_spectrum` by this sniff, so
    the period-vs-acceleration CSV reader never misreads ``FREQ NO`` as a period.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                upper = line.upper()
                if "NO FREQ" in upper and "DAMP" in upper:
                    return True
    except OSError:
        return False
    return False


def detect_spectrum_unit(path: str) -> str:
    """The acceleration unit a spectrum file declares, or ``"g"`` by default.

    A PEER spectrum file (extension ``.050`` etc., or a header carrying
    ``NO FREQ … DAMP``) carries ``AA`` in g.  A generic text/CSV file may carry
    a ``… UNITS OF (CM/S/S)`` line; when it
    does, that unit is used.  Otherwise the documented default — ``"g"`` —
    applies.

    Args:
        path: Path to the spectrum file.

    Returns:
        A canonical unit token: ``"g"``, ``"m/s2"``, ``"cm/s2"``, ``"in/s2"``
        or ``"ft/s2"``.
    """
    ext = pathlib.Path(path).suffix.lower()
    if ext in _PEER_SPECTRUM_EXTENSIONS or _sniff_peer_spectrum(path):
        return "g"
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "UNITS" not in line.upper():
                continue
            m = re.search(r"UNITS\s+OF\s*\(([^)]*)\)", line, re.IGNORECASE)
            token = m.group(1) if m else None
            if token is None:
                after = line.upper().split("UNITS OF", 1)[-1]
                token = after.strip().split()[0] if after.strip() else None
            unit = _normalise_accel_unit(token) if token else None
            if unit is not None:
                return unit
    return "g"


def read_spectrum_csv(path: str, column: int = 1):
    """Read a generic period-vs-acceleration spectrum text/CSV file.

    Text lines (headers, a ``… UNITS OF (…)`` line, etc.) are ignored; a numeric
    line is parsed as ``period, Sa, …`` (comma- or whitespace-separated).  The
    first value is the period (s); the spectral acceleration is taken from
    *column* (1-based), so a file with one Sa column per direction — e.g. a
    NGA-West2 report's ``H1 pSa, H2 pSa, V pSa`` — can yield any one of them.
    The unit is taken from a ``UNITS OF`` line when present, otherwise the
    documented default ``"g"``.

    Args:
        path: Path to the spectrum file.
        column: 1-based index of the spectral-acceleration column (default 1,
            the first value after the period).

    Returns:
        ``(T, Sa, unit)`` — period (s) ascending, spectral acceleration in the
        detected unit, and the canonical unit token.

    Raises:
        ValueError: If no numeric rows with a *column* value are found, or if
            the file looks like a PEER spectrum (header ``NO FREQ … DAMP``) —
            use :func:`~fea_toolkit.io.ground_motion.read_peer_spectrum` instead.
    """
    import numpy as np

    if column < 1:
        raise ValueError(f"column must be >= 1, got {column!r}")
    if _sniff_peer_spectrum(path):
        raise ValueError(
            f"{path} looks like a PEER 9-column spectrum file (header 'NO FREQ … DAMP'); "
            "read it with read_peer_spectrum instead"
        )
    unit = detect_spectrum_unit(path)
    rows: list = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "UNITS" in line.upper():
                continue
            tokens = line.split(",") if "," in line else line.split()
            if len(tokens) <= column:
                continue
            try:
                period = float(tokens[0])
                sa = float(tokens[column])
            except ValueError:
                continue
            rows.append((period, sa))
    if not rows:
        raise ValueError(f"no numeric spectrum data found in {path}")
    rows.sort(key=lambda r: r[0])
    T = np.array([r[0] for r in rows], dtype=float)
    Sa = np.array([r[1] for r in rows], dtype=float)
    return T, Sa, unit
