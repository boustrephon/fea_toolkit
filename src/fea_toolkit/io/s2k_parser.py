"""Parse SAP2000 .S2K text files into intermediate data model."""

import contextlib
import json
import logging
import math
import re
import warnings
from pathlib import Path
from typing import Any, Optional, Union

import numpy as np  # noqa: F401

from .._warnings import REPORT_URL, LinkCoverageReporter, NotImplementedWarning
from ..model.load_combinations import classify_combination_refs
from ..model.sap_data import (
    LINK_DOF_ORDER,
    LINK_NONLINEAR_PARAMS,
    AreaEdgeConstraint,
    AreaElement,
    AreaGravityLoad,
    AreaMesh,
    AreaUniformLoad,
    ConcreteRectangularSection,
    Constraint,
    DamperParams,
    FrameDistributedLoad,
    FrameElement,
    FrameEndOffset,
    FramePointLoad,
    FrameRelease,
    FrictionIsolatorParams,
    GapParams,
    GravityLoad,
    Group,
    HookParams,
    JointLoad,
    JointPanelZone,
    JointSpring,
    LinkElement,
    LinkProperty,
    LoadCase,
    LoadCombination,
    LoadCombinationEntry,
    LoadPattern,
    MassSource,
    Material,
    Node,
    ResponseSpectrumFunction,
    Restraint,
    RubberIsolatorParams,
    SAPModelData,
    Section,
    ShellSection,
    StressStrainCurve,
    WenParams,
    is_null_section,
    is_opening_section,
    link_type_status,
)
from ._sd_sections import apply_sd_geometry
from ._table_text import parse_table_file, read_file_with_encodings

# from ..model.geometry import get_SAP_vecxz

#: Numeric ``Dir`` codes in the frame-load tables are member-local axes
#: (1/2/3); global directions are spelled ``X``/``Y``/``Z`` (gravity is
#: ``Gravity``).  The toolkit normalises the numeric forms to its
#: ``LocalX``/``LocalY``/``LocalZ`` vocabulary at parse time so the load
#: appliers have one spelling to handle.
FRAME_LOCAL_DIR_MAP: dict[int, str] = {1: "LocalX", 2: "LocalY", 3: "LocalZ"}

#: Parametric shape ids eligible for the P59 dimension-only fallback: a
#: recognised shape whose ``Area``/``I33``/``I22``/``TorsConst`` columns are
#: *absent* from its ``FRAME SECTION PROPERTIES 01 - GENERAL`` row (not
#: present-with-zero) is recomputed from its dimensions.
_PARAMETRIC_FALLBACK_SHAPES: frozenset[str] = frozenset(
    {"R", "C", "CHS", "RHS", "I", "CH", "A", "AA", "T"}
)

#: Recomputed section-property key → the CSI source column it derives from.
#: The P59 fallback fills a property only when its source column is *absent*
#: from the ``FRAME SECTION PROPERTIES 01 - GENERAL`` row, so an explicitly
#: supplied value (including an intentional zero) is preserved.  The elastic
#: moduli ``S33``/``S22`` are **not** in this map — SAP2000 stores them as
#: ``S33Top``/``S33Bot`` and ``S22Left``/``S22Right``, which are read separately
#: into ``common["S33"]``/``common["S22"]``, and the fallback derives an absent
#: modulus from the resolved inertia (see the loop below).
_RECOMPUTED_KEY_SOURCE_COLUMN: dict[str, str] = {
    "A": "Area",
    "I33": "I33",
    "I22": "I22",
    "J": "TorsConst",
    "Z33": "Z33",
    "Z22": "Z22",
}


def _recompute_section_props(
    canonical: str,
    t3: float,
    t2: float,
    tw: float,
    tf: float,
    sec: dict[str, Any],
) -> dict[str, float]:
    """Recompute derived section properties from parametric shape dimensions.

    Mirrors the ``.e2k`` importer's dimension-only handling (the ``*_props()``
    builders in ``model/section_properties.py``).  ``S33``/``S22`` are the
    *elastic* moduli and ``Z33``/``Z22`` the *plastic* moduli (US/CSi
    convention), so the recomputed values match a real SAP2000 export.
    """
    from ..model import section_properties as sp

    if canonical == "R":
        return sp.rect_props(t3, t2)
    if canonical == "C":
        return sp.circle_props(t3)
    if canonical == "CHS":
        return sp.pipe_props(t3, tw)
    if canonical == "RHS":
        return sp.box_props(t3, t2, tf, tw)
    if canonical == "I":
        return sp.i_props(t3, t2, tf, tw)
    if canonical == "CH":
        return sp.channel_props(t3, t2, tf, tw)
    if canonical == "A":
        return sp.angle_props(t3, t2, tf, tw)
    if canonical == "AA":
        return sp.double_angle_props(t3, t2, tf, tw, float(sec.get("DIS", 0)))
    if canonical == "T":
        return sp.tee_props(t3, t2, tf, tw)
    return {}


def _elastic_modulus(sec: dict[str, Any], *cols: str) -> Optional[float]:
    """The controlling (minimum) elastic section modulus across *cols*.

    SAP2000 stores the elastic moduli as ``S33Top``/``S33Bot`` and
    ``S22Left``/``S22Right`` — the extreme fibres of an asymmetric section, so a
    doubly-symmetric section has equal values.  The controlling modulus is the
    smaller of the pair.  Returns ``None`` when none of the columns is present.
    """
    values: list[float] = []
    for col in cols:
        raw = sec.get(col)
        if raw is None:
            continue
        try:
            values.append(float(raw))
        except (ValueError, TypeError):
            continue
    return min(values) if values else None


def _read_section_modulus(
    sec: dict[str, Any],
    extreme_cols: tuple[str, ...],
    direct_col: str,
) -> Optional[float]:
    """Read an elastic section modulus: extreme fibres first, then the direct column.

    SAP2000 normally stores the elastic moduli as extreme-fibre columns
    (``S33Top``/``S33Bot``, ``S22Left``/``S22Right``); the controlling value is
    the smaller of the pair.  Some exports instead write a single directly
    supplied modulus column (``S33``/``S22``).  Read the extreme fibres first and
    fall back to the direct column only when none of them carries a usable value,
    so an explicit zero in the direct column is preserved and the
    inertia-derived fallback runs only when the direct value is ``None``.
    """
    modulus = _elastic_modulus(sec, *extreme_cols)
    if modulus is not None:
        return modulus
    raw = sec.get(direct_col)
    if raw is None:
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


#: SAP2000 area-section stiffness modifier columns — membrane (``F``), bending
#: (``M``) and transverse shear (``V``) — read from ``AREA SECTION PROPERTIES``
#: into :attr:`ShellSection.stiffness_modifiers`.
_SHELL_MODIFIER_COLS = (
    "F11Mod",
    "F22Mod",
    "F12Mod",
    "M11Mod",
    "M22Mod",
    "M12Mod",
    "V13Mod",
    "V23Mod",
)


def _read_shell_stiffness_modifiers(sec: dict[str, Any]) -> Optional[dict[str, float]]:
    """Collect the SAP2000 shell stiffness modifiers present in a table row.

    Reads the membrane (``F11Mod``/``F22Mod``/``F12Mod``), bending
    (``M11Mod``/``M22Mod``/``M12Mod``) and transverse-shear (``V13Mod``/``V23Mod``)
    modifier columns from an ``AREA SECTION PROPERTIES`` row.  Returns ``None``
    when none are present; otherwise a dict keyed by the CSI column name.
    """
    modifiers: Optional[dict[str, float]] = None
    for key in _SHELL_MODIFIER_COLS:
        raw = sec.get(key)
        if raw is None or raw == "":
            continue
        try:
            value = float(raw)
        except (ValueError, TypeError):
            continue
        if modifiers is None:
            modifiers = {}
        modifiers[key] = value
    return modifiers


def _normalise_frame_dir(direction: Any) -> str:
    """Normalise a frame-load ``Dir`` value to the toolkit vocabulary.

    Numeric local directions (1/2/3) map to ``LocalX``/``LocalY``/``LocalZ``;
    every other spelling (``X``, ``Y``, ``Z``, ``Gravity``, ``Projected``,
    ``LocalY``, …) passes through unchanged as a string.

    The CSI tokeniser coerces ``Dir=2`` to an ``int`` and ``Dir=2.0`` to a
    ``float``, so both spellings are integer-valued numerically.  Any
    integer-valued numeric spelling (``2``, ``2.0``, ``"2"``, ``"2.0"``) maps
    to the same direction as the integer form instead of falling through as an
    unsupported token.
    """
    d = str(direction).strip()
    try:
        value = float(d)
        if value.is_integer():
            return FRAME_LOCAL_DIR_MAP.get(int(value), d)
    except (ValueError, OverflowError):
        pass
    return d


def _joint_axes_rotated(rec: dict[str, Any]) -> bool:
    """Whether a joint-local-axes record carries a nonzero rotation angle.

    The angle-only ``1 - GENERAL`` / ``1 - TYPICAL`` tables express a joint's
    local orientation as three rotation angles (``AngleA`` / ``AngleB`` /
    ``AngleC`` about the Z, Y' and X'' axes).  A missing, empty or non-numeric
    cell is treated as zero, so an angle-only assignment with all-zero angles
    (the global default) stays silent.
    """
    for col in ("AngleA", "AngleB", "AngleC"):
        raw = rec.get(col)
        if raw is None:
            continue
        try:
            if float(raw) != 0.0:
                return True
        except (TypeError, ValueError):
            continue
    return False


# ═══════════════════════════════════════════════════════════════════════════
# Link/support property tables — number-independent dispatch
# ═══════════════════════════════════════════════════════════════════════════

#: Numbered ``LINK PROPERTY DEFINITIONS NN - SUFFIX`` table titles: capture the
#: descriptive suffix, because SAP2000 renumbered these tables across releases.
_LINK_TABLE_SUFFIX_RE = re.compile(r"^LINK PROPERTY DEFINITIONS\s+\d+\s*-\s*(.+)$")


def _link_table_suffix(table_name: str) -> Optional[str]:
    """Return the uppercased suffix of a numbered link table, else ``None``.

    ``"LINK PROPERTY DEFINITIONS 09 - TC SLIDING ISOLATOR"`` → ``"TC SLIDING
    ISOLATOR"``; a table without a number (``… - BRIDGE OBJECT FLAGS``) or a
    non-link table returns ``None``.
    """
    m = _LINK_TABLE_SUFFIX_RE.match(table_name)
    return m.group(1).strip().upper() if m else None


#: Descriptive suffix → canonical link type.  The number is ignored, so a table
#: renumbered across releases still dispatches correctly; where the ``.s2k``
#: table spelling and the OAPI display name differ, both are accepted
#: (``SLIDING ISOLATOR`` ↔ ``FRICTION ISOLATOR``, ``TC SLIDING ISOLATOR`` ↔
#: ``T/C FRICTION ISOLATOR``).
_LINK_TABLE_SUFFIXES: dict[str, str] = {
    "DAMPER": "Damper",
    "GAP": "Gap",
    "HOOK": "Hook",
    "RUBBER ISOLATOR": "Rubber Isolator",
    "SLIDING ISOLATOR": "Friction Isolator",
    "FRICTION ISOLATOR": "Friction Isolator",
    "TC SLIDING ISOLATOR": "T/C Friction Isolator",
    "T/C FRICTION ISOLATOR": "T/C Friction Isolator",
    "PLASTIC (WEN)": "Plastic (Wen)",
}

#: Suffixes read elsewhere or tracked as known gaps — skip silently.  The
#: uncovered link *types* these tables belong to (multilinear backbones, the
#: S2K triple-pendulum / high-damping-rubber isolator tables) are surfaced by
#: the coverage warning in ``_warn_uncovered_link_types`` (keyed on the ``01 -
#: GENERAL`` ``LinkType``), so the tables themselves need no per-row warning.
_LINK_TABLE_SKIP = frozenset(
    {
        "GENERAL",
        "LINEAR",
        "MULTILINEAR",
        "MULTILINEAR PLASTIC",
        "TRIPLE PENDULUM ISOLATOR",
        "HIGH DAMPING RUBBER ISOLATOR",
    }
)


def _is_benign_cell(value: Any) -> bool:
    """True for a cell that represents "nothing to drop" (empty/None/zero/false).

    A numeric identity ``1`` / ``1.0`` is *not* benign here: for an arbitrary
    column it is a real value (e.g. ``RotKE=1.0`` is a nonzero rotational
    stiffness that must stay unconsumed and warn).  Only the known modifier
    fields exempt ``1``, through :func:`_propmod_is_identity`.
    """
    if value is None:
        return True
    s = str(value).strip()
    if s == "":
        return True
    return s.lower() in ("none", "0", "0.0", "no", "false")


def _propmod_is_identity(value: Any) -> bool:
    """True when a ``PropMod`` cell is the identity modifier (all components 1)."""
    if value is None:
        return True
    s = str(value).strip()
    if s == "":
        return True
    parts = [p for p in re.split(r"[,\s]+", s) if p]
    if not parts:
        return True
    for p in parts:
        try:
            if float(p) != 1.0:
                return False
        except ValueError:
            return False
    return True


def _set_shared_scalar(params: Any, attr: str, value: Optional[float], idx: int) -> None:
    """Set a shared (non-per-DOF) nonlinear parameter, warning on per-DOF conflicts.

    Some nonlinear parameters (the Wen post-yield ``ratio`` and yield exponent
    ``n``, the Rubber Isolator post-yield ``ratio``) are stored as a single
    scalar rather than per-DOF.  When a numbered table carries a different
    value for two DOFs the last row would otherwise silently overwrite the
    first; this keeps the first value and logs a targeted warning instead of
    rejecting the whole model.  A ``None`` value (column absent or empty) is a
    no-op so a partial export still parses, and equal values across DOFs are
    accepted.

    Args:
        params: The nonlinear-params object being filled.
        attr: The scalar attribute name (e.g. ``"ratio"``).
        value: The parsed column value, or ``None`` when the cell is absent.
        idx: The 0-based DOF index (for the warning message only).
    """
    if value is None:
        return
    seen = getattr(params, "_shared_scalars", None)
    if seen is None:
        seen = {}
        params._shared_scalars = seen
    if attr in seen:
        if seen[attr] != value:
            logging.warning(
                "link property nonlinear parameter %r is specified per-DOF "
                "with differing values (%r at an earlier DOF and %r at DOF %d); "
                "the model stores a single shared value, so the first value is "
                "retained and the per-DOF difference is not represented",
                attr,
                seen[attr],
                value,
                idx,
            )
        return
    seen[attr] = value
    setattr(params, attr, value)


class SAP2000Parser:
    """Parse SAP2000 .S2K file and convert to SAPModelData.

    Usage:
        parser = SAP2000Parser("model.s2k")
        parser.parse()
        model_data = parser.get_model_data()

    :meth:`parse` returns ``self``, so the two calls can be chained::

        model_data = SAP2000Parser("model.s2k").parse().get_model_data()

    The raw table data can be saved to JSON for later reuse:
        parser.to_json("model.json")
        parser2 = SAP2000Parser.from_json("model.json")
    """

    def __init__(self, file_path: Union[str, Path]):
        """Initialise parser with path to .S2K file."""
        self.file_path = Path(file_path)
        # ``None`` means "not loaded yet"; an empty dict means "loaded, but the
        # file contained no tables".  The ``is None`` guard in
        # :meth:`get_model_data` relies on this distinction.
        self._raw_tables: Optional[dict[str, list[dict[str, Any]]]] = None
        # Field-level coverage reporter shared across the link extraction
        # methods, summarised once at the end of :meth:`get_model_data`.
        self._field_reporter = LinkCoverageReporter()

    @property
    def raw_tables(self) -> dict[str, list[dict[str, Any]]]:
        """Public accessor for the raw parsed table data.

        Returns a dict mapping table names (e.g. ``"JOINT COORDINATES"``,
        ``"FRAME SECTION ASSIGNMENTS"``) to lists of row dicts.  Used by
        :func:`~fea_toolkit.model.stories.identify_stories` for
        storey detection and by downstream diagnostic tools.

        Returns an empty dict when nothing has been loaded yet (the internal
        sentinel is ``None`` so :meth:`get_model_data` can tell "not loaded"
        apart from "loaded with no tables").
        """
        return self._raw_tables if self._raw_tables is not None else {}

    # -------------------------------------------------------------------------
    # Parsing (adapted from your parse_sap2000_table_file / parse_file)
    # -------------------------------------------------------------------------
    def parse(self, warn_unhandled: bool = False) -> "SAP2000Parser":
        """Parse the .S2K file and store raw tables internally.

        Args:
            warn_unhandled: When ``True``, emit a :mod:`logging` warning for
                every table in the file that the toolkit does not recognise
                (see :mod:`fea_toolkit.io.table_registry`).  Off by default,
                because a full SAP2000 export always carries design / output /
                bookkeeping tables that are deliberately ignored.

        Returns:
            ``self``, so the call can be chained — e.g.
            ``SAP2000Parser("model.s2k").parse().get_model_data()``.
        """
        content = self._read_file_with_encodings(self.file_path)
        self._raw_tables = self._parse_sap2000_table_file(content)
        if warn_unhandled:
            self._warn_unhandled_tables()
        return self

    def _warn_unhandled_tables(self) -> None:
        """Log a warning for each unrecognised table in the parsed file."""
        from .table_registry import unhandled_tables

        for name, rows in sorted(unhandled_tables(self.raw_tables).items()):
            logging.warning(
                "SAP2000 table %r (%d rows) is not recognised by fea_toolkit — "
                "it may be a table SAP2000 has newly introduced, or one the "
                "toolkit has never handled.",
                name,
                rows,
            )

    def table_coverage(self):
        """Triage the parsed tables into handled / known-gap / ignored / unhandled.

        Returns:
            A :class:`~fea_toolkit.io.table_registry.TableCoverage` result.

        Raises:
            RuntimeError: If no data has been loaded — call :meth:`parse`
                (or :meth:`from_json`) first.
        """
        from .table_registry import table_coverage

        if self._raw_tables is None:
            raise RuntimeError(
                "No model data loaded — call parse() (or from_json()) before table_coverage()."
            )
        return table_coverage(self._raw_tables)

    @staticmethod
    def _read_file_with_encodings(path: Path) -> str:
        """Try multiple encodings to read the file (shared tokeniser helper)."""
        return read_file_with_encodings(path)

    @staticmethod
    def _parse_sap2000_table_file(file_content: str) -> dict[str, list[dict[str, Any]]]:
        """Parse a CSI table file with space-separated key-value pairs.

        Thin delegate over :func:`fea_toolkit.io._table_text.parse_table_file`
        (the single shared tokeniser for the ``.s2k`` / ``.f2k`` text exports).
        """
        return parse_table_file(file_content)

    # -------------------------------------------------------------------------
    # JSON serialisation (optional)
    # -------------------------------------------------------------------------
    def to_json(self, output_path: Union[str, Path]) -> None:
        """Save raw tables to a JSON file."""
        path = Path(output_path)
        with open(path, "w") as f:
            json.dump(self._raw_tables, f, indent=2, default=str)

    @classmethod
    def from_json(cls, json_path: Union[str, Path]) -> "SAP2000Parser":
        """Create a parser instance pre‑loaded from a JSON file."""
        path = Path(json_path)
        parser = cls(path)  # temporary path, not used
        with open(path) as f:
            parser._raw_tables = json.load(f)
        return parser

    # -------------------------------------------------------------------------
    # Conversion to SAPModelData (extraction functions)
    # -------------------------------------------------------------------------
    def get_model_data(self) -> SAPModelData:
        """Convert raw parsed tables into SAPModelData.

        Raises:
            RuntimeError: If no data has been loaded — call :meth:`parse`
                (or :meth:`from_json`) first.  Without this guard an
                un-parsed parser silently yields an empty model.
        """
        if self._raw_tables is None:
            raise RuntimeError(
                "No model data loaded — call parse() (or from_json()) before get_model_data()."
            )
        # Call all extraction functions
        self._field_reporter = LinkCoverageReporter()
        nodes = self._get_all_nodes()

        restraints = self._get_all_restraints()
        materials = self._get_all_materials()
        sections = self._get_sections_with_material_properties()
        apply_sd_geometry(self._raw_tables, sections)
        frame_elements = self._get_frame_elements()
        area_elements = self._get_area_elements()
        link_connectivity = self._get_link_connectivity()
        link_assignments = self._get_link_assignments()
        link_properties = self._get_link_properties()
        joint_springs = self._get_joint_springs()
        self._field_reporter.summarise()
        frame_assignments = self._get_frame_assignments()
        area_assignments = self._get_area_assignments()
        groups = self._get_groups()
        model_units = self.get_model_units()
        frame_auto_mesh = self._get_frame_auto_mesh()
        frame_end_offsets = self._get_frame_end_offsets()
        joint_panel_zones = self._get_joint_panel_zones()
        frame_releases = self._get_frame_releases()
        area_mesh = self._get_area_mesh_assignments()
        area_edge_constraints = self._get_area_edge_constraints()
        constraints = self._get_constraints()
        constraint_assignments = self._get_constraint_assignments()
        load_patterns = self._get_load_patterns()
        mass_sources = self._get_mass_sources()
        (
            added_masses,
            added_rotational_masses,
            added_rotational_mass_coord_sys,
        ) = self._get_added_masses()
        joint_loads = self._get_joint_loads()
        frame_dist_loads = self._get_frame_distributed_loads()
        frame_gravity_loads = self._get_frame_gravity_loads()
        frame_point_loads = self._get_frame_point_loads()
        area_uniform_loads, area_gravity_loads = self._get_area_loads()
        load_cases = self.get_load_cases()
        load_combinations = self._get_load_combinations(load_cases)
        response_spectrum_functions = self._get_response_spectrum_functions()

        # ── Populate area element thickness / opening flag from sections ──
        for aid, a_elem in area_elements.items():
            sec_name = area_assignments.get(aid)
            if sec_name:
                sec = sections.get(sec_name)
                if isinstance(sec, ShellSection):
                    a_elem.thickness = sec.thickness
                if is_opening_section(sec_name):
                    a_elem.opening = True
                if is_null_section(sec_name):
                    a_elem.null = True

        # ── Populate area joint offsets (AREA OVERWRITES - JOINT OFFSETS) ──
        for aid, (offset_over, offsets) in self._get_area_joint_offsets().items():
            elem = area_elements.get(aid)
            if elem is not None:
                elem.joint_offsets = offsets
                elem.offset_over = offset_over

        # ── Apply cardinal points to frame elements ──
        frame_cardinal = self._get_frame_cardinal_points()
        for eid, fe in frame_elements.items():
            cp = frame_cardinal.get(eid)
            if cp is not None:
                fe.cardinal_point = cp

        # ── Apply insertion-point flags (mirror / transform stiffness) ──
        # Sourced from SAP2000's "FRAME INSERTION POINT ASSIGNMENTS" table.
        for eid, info in self._get_frame_insertion_points().items():
            fe = frame_elements.get(eid)
            if fe is None:
                continue
            if "mirror_2" in info:
                fe.mirror_2 = info["mirror_2"]
            if "mirror_3" in info:
                fe.mirror_3 = info["mirror_3"]
            if "transform_stiffness" in info:
                fe.transform_stiffness = info["transform_stiffness"]

        # ── Compute combined offsets (longitudinal + cardinal point) ──
        frame_end_offsets = self._merge_cardinal_into_offsets(
            frame_elements,
            sections,
            frame_assignments,
            frame_end_offsets,
        )

        # ── Build the model data ──────────────────────────────────
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=materials,
            sections=sections,
            frame_elements=frame_elements,
            area_elements=area_elements,
            link_connectivity=link_connectivity,
            link_assignments=link_assignments,
            link_properties=link_properties,
            joint_springs=joint_springs,
            frame_assignments=frame_assignments,
            area_assignments=area_assignments,
            groups=groups,
            frame_auto_mesh=frame_auto_mesh,
            frame_end_offsets=frame_end_offsets,
            joint_panel_zones=joint_panel_zones,
            frame_releases=frame_releases,
            area_mesh=area_mesh,
            area_edge_constraints=area_edge_constraints,
            constraints=constraints,
            constraint_assignments=constraint_assignments,
            load_patterns=load_patterns,
            mass_sources=mass_sources,
            joint_loads=joint_loads,
            added_masses=added_masses,
            added_rotational_masses=added_rotational_masses,
            added_rotational_mass_coord_sys=added_rotational_mass_coord_sys,
            frame_dist_loads=frame_dist_loads,
            frame_point_loads=frame_point_loads,
            frame_gravity_loads=frame_gravity_loads,
            area_uniform_loads=area_uniform_loads,
            area_gravity_loads=area_gravity_loads,
            load_cases=load_cases,
            load_combinations=load_combinations,
            response_spectrum_functions=response_spectrum_functions,
            units=model_units,
            program="SAP2000",
            source=str(self.file_path),
        )

        # ── Apply material defaults in-place ──────────────────────
        # Every material is guaranteed non-zero values for E_mod, Fy,
        # Fc, unit_weight, unit_mass etc. after this call.
        md.apply_material_defaults()

        return md

    def get_model_units(self) -> dict[str, str]:
        """Extract the units used in the SAP2000 model.

        The unit string is found in the 'PROGRAM CONTROL' table, e.g. 'N, mm, C'.
        Returns:
            'mm' or 'in' (converted from 'm', 'cm', 'ft' if necessary).
            Defaults to 'mm' if not found or unrecognised.
        """
        program_control = self._raw_tables.get("PROGRAM CONTROL", [])
        if not program_control:
            return {"F": "N", "L": "m", "T": "C"}  # default

        # Look for the CurrUnits field
        first_record = program_control[0]
        units_str = first_record.get("CurrUnits", "")
        if not units_str:
            return {"F": "N", "L": "m", "T": "C"}

        # Expected format: "Force, Length, Temperature"
        # Example: "N, mm, C" or "kN, m, C" or "kip, in, F"
        force, length, temp = [p.strip() for p in units_str.split(",")]

        return {"F": force, "L": length, "T": temp}

    # ---------- Individual extraction methods (adapted from your SAP2OPS_v4.py) ----------
    def _get_all_nodes(self) -> dict[str, Node]:
        nodes = {}
        tag = 1
        for joint in self._raw_tables.get("JOINT COORDINATES", []):
            nid = str(joint["Joint"])  # keep as string
            special = joint.get("SpecialJt", False)
            if isinstance(special, str):
                special = special.lower() == "yes"
            nodes[nid] = Node(
                node_id=nid,
                node_tag=tag,
                x=float(joint["XorR"]),
                y=float(joint["Y"]),
                z=float(joint["Z"]),
                is_special=bool(special),
            )
            tag += 1
        return nodes

    def _get_all_restraints(self) -> dict[str, Restraint]:
        restraints = {}
        for joint in self._raw_tables.get("JOINT RESTRAINT ASSIGNMENTS", []):
            nid = str(joint["Joint"])
            dofs = []
            for dof in ["U1", "U2", "U3", "R1", "R2", "R3"]:
                val = joint.get(dof, False)
                if isinstance(val, str):
                    val = val.lower() == "true"
                dofs.append(1 if val else 0)
            restraints[nid] = Restraint(dofs=dofs)
        return restraints

    def _get_all_materials(self) -> dict[str, Material]:
        """Extract all materials by merging every MATERIAL PROPERTIES table."""
        # Step 1: collect raw properties for each material from all relevant tables
        materials_data: dict[str, dict[str, Any]] = {}

        for table_name, records in self._raw_tables.items():
            if not table_name.startswith("MATERIAL PROPERTIES"):
                continue
            for rec in records:
                mat_name = rec.get("Material")
                if not mat_name:
                    continue
                if mat_name not in materials_data:
                    materials_data[mat_name] = {}
                # Merge the entire record (skip the 'Material' key itself)
                for k, v in rec.items():
                    if k == "Material":
                        continue
                    materials_data[mat_name][k] = v

        # Step 2: convert each material's property dict into a Material object
        materials = {}
        for name, props in materials_data.items():
            # Basic fields from various tables
            mat_type = props.get("Type", "")
            grade = props.get("Grade", None)

            E_mod = self._to_float(props.get("E1", 0.0))
            G_mod = self._to_float(props.get("G12", 0.0))
            nu = self._to_float(props.get("U12", 0.0))
            unit_weight = self._to_float(props.get("UnitWeight", 0.0))
            unit_mass = self._to_float(props.get("UnitMass", 0.0))

            if any(v is None for v in [E_mod, G_mod, nu, unit_weight, unit_mass]):
                prop_dict = dict(
                    zip(
                        ["E_mod", "G_mod", "nu", "unit_weight", "unit_mass"],
                        [E_mod, G_mod, nu, unit_weight, unit_mass],
                    )
                )
                raise ValueError(f"Missing material properties for material {name}\n{prop_dict}")
            else:
                # Yield / ultimate may appear in 03A, 03E, 03F, etc.
                Fy = self._to_float(props.get("Fy", None))
                Fu = self._to_float(props.get("Fu", None))

                # Concrete properties
                Fc = self._to_float(props.get("Fc", None))
                eFc = self._to_float(props.get("eFc", None))

                # Compute G if missing
                if G_mod == 0 and E_mod > 0 and nu > 0:
                    G_mod = E_mod / (2 * (1 + nu))

                # ── Interactive checks on G_mod for type narrowing ──
                # E_mod, G_mod, nu must be finite numbers at this point.
                if E_mod is None or G_mod is None or nu is None:
                    raise ValueError(
                        f"Missing elastic constants for material {name}: "
                        f"E={E_mod}, G={G_mod}, nu={nu}"
                    )
                if unit_weight is None or unit_mass is None:
                    raise ValueError(f"Missing unit weight/mass for material {name}")

                # Compute G if missing
                if G_mod == 0 and E_mod > 0 and nu > 0:
                    G_mod = E_mod / (2 * (1 + nu))

                # ── Extract effective yield / ultimate (from 03A / 03E) ──
                eff_Fy = self._to_float(props.get("EffFy", None))
                eff_Fu = self._to_float(props.get("EffFu", None))

                # ── Extract StressStrainCurve parameters (from 03A/B/E/F/G) ──
                # These keys are consumed into the structured ss_curve field
                # and removed from extra to avoid duplication.
                _curve_keys = {
                    "SSCurveOpt",
                    "SSHysType",
                    "SHard",
                    "SFc",
                    "SCap",
                    "SMax",
                    "SRup",
                    "FinalSlope",
                    "CoupModType",
                    "FAngle",
                    "DAngle",
                    "UseCTDef",
                }
                has_curve_data = bool(_curve_keys & props.keys())

                if has_curve_data:
                    ss_curve_opt = str(props.get("SSCurveOpt", "Simple"))
                    ss_hys_type = str(props.get("SSHysType", "Kinematic"))
                    s_hard = self._to_float(props.get("SHard", None))
                    s_fc = self._to_float(props.get("SFc", None))
                    s_cap = self._to_float(props.get("SCap", None))
                    s_max = self._to_float(props.get("SMax", None))
                    s_rup = self._to_float(props.get("SRup", None))
                    final_slope = self._to_float(props.get("FinalSlope", None))
                    coup_mod_type = str(props.get("CoupModType", "Von Mises"))
                    f_angle = self._to_float(props.get("FAngle", None))
                    d_angle = self._to_float(props.get("DAngle", None))
                    raw_use_ct = str(props.get("UseCTDef", "No")).lower()
                    use_ct_def = raw_use_ct in ("yes", "true")

                    ss_curve = StressStrainCurve(
                        ss_curve_opt=ss_curve_opt,
                        ss_hys_type=ss_hys_type,
                        s_hard=s_hard,
                        s_fc=s_fc,
                        s_cap=s_cap,
                        s_max=s_max,
                        s_rup=s_rup,
                        final_slope=final_slope,
                        coup_mod_type=coup_mod_type,
                        f_angle=f_angle,
                        d_angle=d_angle,
                        use_ct_def=use_ct_def,
                    )
                else:
                    ss_curve = None

                # ── Remove consumed keys from extra ──
                consumed_keys = {"EffFy", "EffFu"} | _curve_keys
                clean_extra = {k: v for k, v in props.items() if k not in consumed_keys}

                material = Material(
                    name=name,
                    type=mat_type,
                    grade=grade,
                    E_mod=E_mod,
                    G_mod=G_mod,
                    nu=nu,
                    unit_weight=unit_weight,
                    unit_mass=unit_mass,
                    Fy=Fy,
                    Fu=Fu,
                    Fc=Fc,
                    eFc=eFc,
                    eff_Fy=eff_Fy,
                    eff_Fu=eff_Fu,
                    ss_curve=ss_curve,
                    extra=clean_extra,
                )
                materials[name] = material

        return materials

    @staticmethod
    def _to_float(value: Any) -> Optional[float]:
        """Safely convert a value to float, or return None if conversion fails."""
        if value is None:
            return None
        try:
            return float(value)
        except (ValueError, TypeError):
            return None

    def _get_frame_auto_mesh(self) -> dict[str, dict[str, Any]]:
        """Parse FRAME AUTO MESH ASSIGNMENTS table."""
        auto_mesh = {}
        for rec in self._raw_tables.get("FRAME AUTO MESH ASSIGNMENTS", []):
            frame_id = str(rec.get("Frame", "0"))
            if frame_id != "0":
                auto_mesh[frame_id] = {
                    "AutoMesh": rec.get("AutoMesh", False),
                    "AtJoints": rec.get("AtJoints", False),
                    "AtFrames": rec.get("AtFrames", False),
                    "NumSegments": rec.get("NumSegments", 0),
                    "MaxLength": rec.get("MaxLength", 0),
                    "MaxDegrees": rec.get("MaxDegrees", 0),
                }
        return auto_mesh

    def _get_frame_end_offsets(self) -> dict[str, FrameEndOffset]:
        """Parse frame end-length offsets (rigid zones).

        Probes the known SAP2000 table-name variants — see
        :attr:`_END_OFFSET_TABLE_NAMES` — because the table (and its
        columns) has been renamed across versions.  The modern table is::

            TABLE: "FRAME END OFFSET ASSIGNMENTS"
               Frame=1   Type=Defined   LengthI=0.35   LengthJ=0.35   RigidFactor=1

        ``Type`` is ``Automatic`` (derived from section depth) or
        ``Defined``; ``LengthI``/``LengthJ`` are the longitudinal offset
        lengths at the I/J ends; ``RigidFactor`` is the fraction of the
        offset zone treated as fully rigid (0–1).  The alternative column
        names ``EndI``/``EndJ`` are also accepted.  When a frame appears in
        more than one variant table the first (newest) table wins.

        Returns:
            Mapping from frame ID to its I-end and J-end rigid offsets.
        """
        offsets: dict[str, FrameEndOffset] = {}
        for table_name in self._END_OFFSET_TABLE_NAMES:
            for rec in self._raw_tables.get(table_name, []):
                fid = str(rec.get("Frame", "0"))
                if fid == "0" or fid in offsets:
                    continue
                end_i = rec.get("LengthI", rec.get("EndI", 0.0))
                end_j = rec.get("LengthJ", rec.get("EndJ", 0.0))
                rigid = self._to_float(rec.get("RigidFactor"))
                offsets[fid] = FrameEndOffset(
                    end_i=self._to_float(end_i) or 0.0,
                    end_j=self._to_float(end_j) or 0.0,
                    rigid_factor=rigid if rigid is not None else 1.0,
                )
        return offsets

    def _get_joint_panel_zones(self) -> dict[str, JointPanelZone]:
        """Parse ``JOINT PANEL ZONE ASSIGNMENTS`` into per-joint panel zones.

        SAP2000 models the beam-column joint as a panel-zone *assignment* on a
        joint: the joint is split into two coincident joints (beams to one,
        everything else to the other) coupled by a rotational spring whose
        stiffness is defined three ways (``PZFrom``):

        * ``Elastic`` — derived from the column (optionally + ``DoublerPl``).
        * ``User`` — specified ``MajorStiff`` / ``MinorStiff``.
        * ``Link`` — supplied by the ``PZLink`` link property.

        Returns:
            Mapping from joint (node) ID to its :class:`JointPanelZone`.
        """
        panel_zones: dict[str, JointPanelZone] = {}
        for rec in self._raw_tables.get("JOINT PANEL ZONE ASSIGNMENTS", []):
            nid = str(rec.get("Joint", "")).strip()
            if not nid:
                continue
            pz_from = str(rec.get("PZFrom", "Elastic")).strip().lower() or "elastic"
            panel_zones[nid] = JointPanelZone(
                pz_from=pz_from,
                doubler_plate=self._to_float(rec.get("DoublerPl")) or 0.0,
                major_stiffness=self._to_float(rec.get("MajorStiff")) or 0.0,
                minor_stiffness=self._to_float(rec.get("MinorStiff")) or 0.0,
                link_name=str(rec.get("PZLink", "")).strip(),
            )
        return panel_zones

    def _get_area_mesh_assignments(self) -> dict[str, AreaMesh]:
        """Parse area auto-mesh assignments.

        Reads from either ``AREA MESH ASSIGNMENTS`` or
        ``AREA AUTO MESH ASSIGNMENTS`` (SAP2000 uses the latter).

        When an area ID appears in both tables,
        ``AREA MESH ASSIGNMENTS`` takes precedence because it is
        processed last in the loop.

        Returns:
            Mapping from area ID to its mesh control settings.
        """
        meshes: dict[str, AreaMesh] = {}
        # Try both table name variants
        for table_name in ("AREA AUTO MESH ASSIGNMENTS", "AREA MESH ASSIGNMENTS"):
            for rec in self._raw_tables.get(table_name, []):
                aid = str(rec.get("Area", "0"))
                if aid == "0":
                    continue
                # Determine auto_mesh flag: True unless MeshType is "None"
                mesh_type = str(rec.get("MeshType", "")).lower()
                use_auto = mesh_type not in ("", "none", "0", "false")
                if not use_auto:
                    use_auto = self._to_bool(rec.get("AutoMesh", False))

                # Max1/Max2 define max element size in each direction
                max_sz = max(
                    self._to_float(rec.get("Max1", 0.0)) or 0.0,
                    self._to_float(rec.get("Max2", 0.0)) or 0.0,
                    self._to_float(rec.get("MaxSize", 0.0)) or 0.0,
                )
                # Precedence: "AREA MESH ASSIGNMENTS" (second in loop)
                # overwrites "AREA AUTO MESH ASSIGNMENTS" (first) when
                # the same area ID appears in both tables.  This matches
                # SAP2000's own resolution order.
                meshes[aid] = AreaMesh(
                    auto_mesh=use_auto,
                    no_auto_mesh_at_edges=self._to_bool(rec.get("NoAutoMeshAtEdges", False)),
                    no_sub_mesh=self._to_bool(rec.get("NoSubMesh", False)),
                    min_size=self._to_float(rec.get("MinSize", 0.0)) or 0.0,
                    max_size=max_sz,
                )
        return meshes

    def _get_area_edge_constraints(self) -> dict[str, list[AreaEdgeConstraint]]:
        """Parse AREA EDGE CONSTRAINT ASSIGNMENTS table.

        Returns:
            Mapping from area ID to a list of its edge constraint
            assignments.
        """
        constraints: dict[str, list[AreaEdgeConstraint]] = {}
        for rec in self._raw_tables.get("AREA EDGE CONSTRAINT ASSIGNMENTS", []):
            aid = str(rec.get("Area", "0"))
            if aid == "0":
                continue
            c = AreaEdgeConstraint(
                area_id=aid,
                edge=int(rec.get("Edge", 0)),
                constraint=str(rec.get("Constraint", "Default")),
            )
            constraints.setdefault(aid, []).append(c)
        return constraints

    def _get_area_joint_offsets(self) -> dict[str, tuple[str, list[float]]]:
        """Parse ``AREA OVERWRITES - JOINT OFFSETS``.

        Each row carries an ``OffsetOver`` column (``"Object"`` / ``"Joint"``)
        and up to four per-corner ``Offset1..Offset4`` values (model length
        units).  Returns ``{area_id: (offset_over, [o1, o2, o3, o4])}``; a
        missing offset column reads as ``0.0`` so the list always has four
        entries.
        """
        offsets: dict[str, tuple[str, list[float]]] = {}
        for rec in self._raw_tables.get("AREA OVERWRITES - JOINT OFFSETS", []):
            aid = str(rec.get("Area", "0"))
            if aid == "0":
                continue
            vals = [self._to_float(rec.get(f"Offset{k}", 0.0)) or 0.0 for k in range(1, 5)]
            offsets[aid] = (str(rec.get("OffsetOver", "")), vals)
        return offsets

    def _get_constraints(self) -> dict[str, Constraint]:
        """Parse joint constraint definitions from ``CONSTRAINT DEFINITIONS - *``.

        Reads every ``CONSTRAINT DEFINITIONS - <TYPE>`` table (BODY,
        DIAPHRAGM, EQUAL, BEAM, ROD, PLATE, WELD, LOCAL) and stores the
        result keyed by constraint name.  The table suffix (e.g.
        ``"DIAPHRAGM"``) becomes ``Constraint.constraint_type``.

        For diaphragm constraints the ``constraint_data`` dict holds the
        axis (``{"Axis": "Z"}``) so downstream consumers (Preprocessor /
        AnalysisBuilder) can derive rigid-diaphragm storey levels.

        Returns:
            Mapping from constraint name (e.g. ``"D1"``, ``"BODY1"``) to
            its :class:`Constraint` definition.
        """
        constraints: dict[str, Constraint] = {}
        for table_name, records in self._raw_tables.items():
            if not table_name.startswith("CONSTRAINT DEFINITIONS - "):
                continue
            ctype = table_name[len("CONSTRAINT DEFINITIONS - ") :].upper()
            for rec in records:
                name = str(rec.get("Name", "")).strip()
                if not name:
                    continue
                # Keep any column other than Name/CoordSys as constraint_data
                data = {k: v for k, v in rec.items() if k not in ("Name", "CoordSys")}
                if ctype == "DIAPHRAGM":
                    # Normalise axis to uppercase string for uniform lookup
                    axis = data.get("Axis")
                    if axis is not None:
                        data["Axis"] = str(axis).upper()
                constraints[name] = Constraint(
                    name=name,
                    constraint_type=ctype,
                    coord_sys=str(rec.get("CoordSys", "GLOBAL")),
                    constraint_data=data,
                )
        return constraints

    def _get_constraint_assignments(self) -> dict[str, str]:
        """Parse ``JOINT CONSTRAINT ASSIGNMENTS`` table.

        Returns:
            Mapping from SAP joint ID (string) → constraint name.
        """
        assignments: dict[str, str] = {}
        for rec in self._raw_tables.get("JOINT CONSTRAINT ASSIGNMENTS", []):
            joint = str(rec.get("Joint", ""))
            cname = str(rec.get("Constraint", "")).strip()
            if joint and cname:
                assignments[joint] = cname
        return assignments

    def _get_link_assignments(self) -> dict[str, str]:
        """Parse ``LINK PROPERTY ASSIGNMENTS`` into ``{link_id: property_name}``."""
        assignments: dict[str, str] = {}
        for rec in self._raw_tables.get("LINK PROPERTY ASSIGNMENTS", []):
            raw_link = rec.get("Link")
            raw_prop = rec.get("LinkProp")
            if raw_link is None or raw_prop is None:
                continue
            link_id = str(raw_link).strip()
            prop = str(raw_prop).strip()
            if link_id and prop:
                assignments[link_id] = prop
            # Field-level coverage: a non-identity modifier or a
            # frequency-dependent property is recognised but not applied.
            if not _propmod_is_identity(rec.get("PropMod")):
                self._warn_link_field(
                    link_id,
                    "PropMod",
                    "LINK PROPERTY ASSIGNMENTS",
                    self._rec_to_line("LINK PROPERTY ASSIGNMENTS", rec),
                )
            fd = rec.get("LinkFDProp")
            if fd not in (None, "") and str(fd).strip().lower() != "none":
                self._warn_link_field(
                    link_id,
                    "LinkFDProp",
                    "LINK PROPERTY ASSIGNMENTS",
                    self._rec_to_line("LINK PROPERTY ASSIGNMENTS", rec),
                )
        return assignments

    def _get_link_properties(self) -> dict[str, LinkProperty]:
        """Parse ``LINK PROPERTY DEFINITIONS`` tables into link properties.

        ``01 - GENERAL`` gives the link type and the reference ``DefLength`` /
        ``DefArea`` (recorded for provenance); ``02 - LINEAR`` gives the six
        directional properties (effective stiffness ``Ke``, effective damping
        ``Ce`` and a ``Fixed`` flag) that every link type carries.  For the
        nonlinear types (Rubber/Friction Isolator, Gap, Hook, Wen, …) these
        are the *effective* (linearised) values used by elastic analyses; the
        type-specific ``03+`` tables populate ``nonlinear_params`` (see
        :meth:`_parse_nonlinear_link_tables`).  Uncovered types are warned by
        :meth:`_warn_uncovered_link_types`.
        """
        props: dict[str, LinkProperty] = {}
        types: dict[str, str] = {}
        def_lengths: dict[str, float] = {}
        def_areas: dict[str, float] = {}
        for rec in self._raw_tables.get("LINK PROPERTY DEFINITIONS 01 - GENERAL", []):
            name = str(rec.get("Link", "")).strip()
            if name:
                types[name] = str(rec.get("LinkType", "Linear")).strip()
                def_lengths[name] = self._num(rec, "DefLength", 0.0)
                def_areas[name] = self._num(rec, "DefArea", 0.0)
        for rec in self._raw_tables.get("LINK PROPERTY DEFINITIONS 02 - LINEAR", []):
            name = str(rec.get("Link", "")).strip()
            if not name:
                continue
            prop = props.get(name)
            if prop is None:
                prop = LinkProperty(
                    name=name,
                    link_type=types.get(name, "Linear"),
                    def_length=def_lengths.get(name, 0.0),
                    def_area=def_areas.get(name, 0.0),
                )
                props[name] = prop
            dof = str(rec.get("DOF", "")).strip().upper()
            if dof not in LINK_DOF_ORDER:
                continue
            idx = LINK_DOF_ORDER.index(dof)
            # SAP2000 spells the effective stiffness/damping ``Ke``/``Ce``, but
            # some exports carry the DOF-specific ``TransKE``/``TransCE`` for the
            # translational DOFs.  Read by *presence* (an explicit zero stays
            # zero), preferring the DOF-specific spelling for U1..U3.
            if dof in ("U1", "U2", "U3"):
                ke_val = self._num(rec, "TransKE", None)
                if ke_val is None:
                    ke_val = self._num(rec, "Ke", 0.0)
                ce_val = self._num(rec, "TransCE", None)
                if ce_val is None:
                    ce_val = self._num(rec, "Ce", 0.0)
            else:
                ke_val = self._num(rec, "Ke", 0.0)
                ce_val = self._num(rec, "Ce", 0.0)
            prop.ke[idx] = ke_val
            prop.ce[idx] = ce_val
            fixed = rec.get("Fixed", False)
            if isinstance(fixed, str):
                fixed = fixed.lower() in ("yes", "true")
            prop.fixed[idx] = bool(fixed)
        # A property defined in 01 - GENERAL but with no 02 - LINEAR rows (e.g.
        # an all-fixed linear link) still needs an entry.
        for name, link_type in types.items():
            if name not in props:
                props[name] = LinkProperty(
                    name=name,
                    link_type=link_type,
                    def_length=def_lengths.get(name, 0.0),
                    def_area=def_areas.get(name, 0.0),
                )
        self._parse_nonlinear_link_tables(props)
        self._warn_uncovered_link_types(props)
        self._warn_unparsed_link_fields()
        return props

    @staticmethod
    def _num(rec: dict[str, Any], key: str, default: Optional[float] = 0.0) -> float:
        """Read a numeric column, preserving explicit zeros.

        Args:
            rec: A row dict from a parsed table.
            key: The column name to read.
            default: Returned when *key* is missing (``None``) or the cell is an
                empty string.  An explicit numeric value — including ``0`` — is
                converted and returned as-is.

        Returns:
            The numeric value as a ``float``, or *default* for a missing/empty
            cell or a failed conversion.
        """
        value = rec.get(key)
        if value is None or value == "":
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _parse_nonlinear_link_tables(self, props: dict[str, LinkProperty]) -> None:
        """Parse the ``LINK PROPERTY DEFINITIONS 03+`` tables into ``nonlinear_params``.

        ``02 - LINEAR`` already holds the effective ``Ke``/``Ce`` every link
        type carries; these type-specific tables hold the *nonlinear-only*
        parameters (yield force, post-yield ratio, gap, pendulum radius,
        friction coefficient, velocity exponent).  Column names follow the
        SAP2000 database/OAPI spelling for each table; a missing column reads
        as its default, so a partial export still parses.

        Tables are dispatched by their *descriptive suffix* (e.g. ``RUBBER
        ISOLATOR``, ``TC SLIDING ISOLATOR``) rather than their number, because
        SAP2000 renumbered these tables as link types were added (``09`` was
        ``PLASTIC (WEN)`` in v8 and ``TC SLIDING ISOLATOR`` since v9).  A
        numbered table with an unsupported suffix still contributes its
        effective ``Ke``/``Ce``/``Fixed`` columns (so elastic builds work even
        when ``02 - LINEAR`` is absent), but its type-specific columns are not
        parsed — the property is surfaced as a coverage warning by
        :meth:`_warn_uncovered_link_types`.
        """
        for raw_table in list(self._raw_tables):
            suffix = _link_table_suffix(raw_table)
            if suffix is None or suffix in ("GENERAL", "LINEAR"):
                # 01 - GENERAL / 02 - LINEAR are read by _get_link_properties.
                continue
            link_type = _LINK_TABLE_SUFFIXES.get(suffix)
            if link_type is None and suffix not in _LINK_TABLE_SKIP:
                logging.warning(
                    "preliminary link/support parsing: %r has an unrecognised "
                    "suffix; if you can share a real SAP2000 export, the parser "
                    "can be updated.",
                    raw_table,
                )
            for rec in self._raw_tables.get(raw_table, []):
                name = str(rec.get("Link", "")).strip()
                dof = str(rec.get("DOF", "")).strip().upper()
                if not name or dof not in LINK_DOF_ORDER:
                    continue
                prop = props.get(name)
                if prop is None:
                    continue
                idx = LINK_DOF_ORDER.index(dof)
                # The numbered tables repeat the effective ``Ke``/``Ce``/``Fixed``
                # columns, and a model may omit the ``02 - LINEAR`` table
                # entirely.  Merge any present value into the effective
                # properties from *every* numbered table — recognised or not —
                # so elastic builds have the effective stiffness even when the
                # suffix is unsupported for nonlinear dispatch.  Only a
                # recognised suffix populates ``nonlinear_params``.
                if rec.get("Ke") not in (None, ""):
                    prop.ke[idx] = float(rec.get("Ke"))
                if rec.get("Ce") not in (None, ""):
                    prop.ce[idx] = float(rec.get("Ce"))
                if rec.get("Fixed") not in (None, ""):
                    fixed = rec.get("Fixed")
                    if isinstance(fixed, str):
                        fixed = fixed.lower() in ("yes", "true")
                    prop.fixed[idx] = bool(fixed)
                if link_type is None:
                    continue
                params = prop.nonlinear_params
                if params is None:
                    params = LINK_NONLINEAR_PARAMS[link_type]()
                    prop.nonlinear_params = params
                self._fill_nonlinear_row(params, link_type, idx, rec)

    def _fill_nonlinear_row(
        self, params: Any, link_type: str, idx: int, rec: dict[str, Any]
    ) -> None:
        """Fill one DOF of a nonlinear-params object from a table row.

        Args:
            params: The type-specific nonlinear-params object (a subclass of
                :class:`~fea_toolkit.model.sap_data.LinkNonlinearParams`).
            link_type: The canonical link type (drives the friction-isolator
                column selection for ``T/C Friction Isolator`` vs ``Friction
                Isolator``).
            idx: The 0-based local DOF index (``LINK_DOF_ORDER`` order U1..R3)
                that per-DOF columns (``Open``, ``Yield``, ``K``) write to.
            rec: The row dict from the numbered ``LINK PROPERTY DEFINITIONS``
                table.

        Per-DOF columns (``Open``, ``Yield``, ``K``) write ``params.<field>[idx]``;
        shared (non-per-DOF) columns (``Ratio``, ``YieldExp``, ``Radius``,
        ``Mu``/``Slow``, ``Cexp``) write the corresponding scalar attribute,
        rejecting conflicting per-DOF values for the Wen ``Ratio``/``YieldExp``
        (which are stored as a single scalar).
        """
        if isinstance(params, (GapParams, HookParams)):
            params.open[idx] = self._num(rec, "Open")
            params.k[idx] = self._num(rec, "K")
        elif isinstance(params, WenParams):
            params.fy[idx] = self._num(rec, "Yield")
            params.k[idx] = self._num(rec, "K")
            _set_shared_scalar(params, "ratio", self._num(rec, "Ratio", None), idx)
            _set_shared_scalar(params, "n", self._num(rec, "YieldExp", None), idx)
        elif isinstance(params, RubberIsolatorParams):
            params.k[idx] = self._num(rec, "K")
            params.fy[idx] = self._num(rec, "Yield")
            _set_shared_scalar(params, "ratio", self._num(rec, "Ratio", None), idx)
        elif isinstance(params, FrictionIsolatorParams):
            params.k[idx] = self._num(rec, "K")
            params.radius = self._num(rec, "Radius", params.radius)
            if link_type == "T/C Friction Isolator":
                params.mu = self._num(rec, "Slow", params.mu)
                params.mu_fast = self._num(rec, "Fast", params.mu_fast)
            else:
                params.mu = self._num(rec, "Mu", params.mu)
                params.mu_fast = self._num(rec, "MuFast", params.mu_fast)
            params.rate = self._num(rec, "Rate", params.rate)
        elif isinstance(params, DamperParams):
            params.cexp = self._num(rec, "Cexp", params.cexp)
            params.k[idx] = self._num(rec, "K")
            params.fy[idx] = self._num(rec, "Yield")
            params.ratio = self._num(rec, "Ratio", params.ratio)

    def _warn_uncovered_link_types(self, props: dict[str, LinkProperty]) -> None:
        """Warn for link types the importer cannot parse, with a report link.

        Runs after :meth:`_parse_nonlinear_link_tables`.  A *covered* type is
        silent; an uncovered type (multilinear backbones, the S2K
        triple-pendulum / high-damping-rubber isolator tables, unsupported
        damper subtypes, or an unknown ``LinkType``) emits a
        :class:`~fea_toolkit._warnings.NotImplementedWarning` carrying the
        offending ``Link=… LinkType=…`` line(s) reconstructed from the raw
        tables.  The full report-request message (with the GitHub issues URL)
        is printed for the first property only; the rest are one-liners and a
        single summary line reports the total.
        """
        reporter = LinkCoverageReporter()
        lines_by_name = self._link_definition_lines_by_name()
        for prop in props.values():
            reason = link_type_status(prop.link_type)
            if reason is None:
                continue
            reporter.report(
                prop.name,
                prop.link_type,
                reason,
                lines_by_name.get(prop.name, f"Link={prop.name}"),
            )
        reporter.summarise()

    def _rec_to_line(self, table: str, rec: dict[str, Any]) -> str:
        """Reconstruct one raw table row as a ``table    field=value …`` line."""
        fields = "  ".join(f"{k}={v}" for k, v in rec.items())
        return f"{table}    {fields}"

    def _warn_link_field(self, subject: str, field: str, context: str, lines: str) -> None:
        """Emit one field-level :class:`NotImplementedWarning` (deduplicated)."""
        self._field_reporter.report_field(subject, field, context, lines)

    def _warn_unconsumed_link_columns(
        self, table: str, consumed: set[str], lines_by_name: dict[str, str]
    ) -> None:
        """Warn for non-benign columns of a link table the parser does not read.

        ``consumed`` is the set of columns this table's parser reads; any other
        column whose value is non-trivial (not empty / ``None`` / zero /
        boolean-false) is a dropped field.  One warning per column, keyed on the
        first link that carries a non-benign value.
        """
        seen: dict[str, str] = {}
        for rec in self._raw_tables.get(table, []):
            for col in rec:
                if col in consumed or _is_benign_cell(rec[col]):
                    continue
                seen.setdefault(col, str(rec.get("Link", "")).strip())
        for col, link_name in seen.items():
            subject = link_name or "?"
            self._warn_link_field(
                subject, col, table, lines_by_name.get(subject, f"Link={subject}")
            )

    def _warn_unparsed_link_fields(self) -> None:
        """Warn for recognised-but-unparsed columns in the link definition tables.

        The ``02 - LINEAR`` table is scanned for any column beyond the effective
        ``Ke``/``Ce``/``Fixed`` spellings (e.g. the rotational ``RotKE``/``RotCE``
        spelling), and each damper table for any column beyond its recognised set
        (e.g. the unverified dashpot ``C`` column).  Columns whose value is empty
        or trivially identity/zero are not flagged.
        """
        lines_by_name = self._link_definition_lines_by_name()
        self._warn_unconsumed_link_columns(
            "LINK PROPERTY DEFINITIONS 02 - LINEAR",
            {"Link", "DOF", "Fixed", "Ke", "Ce", "TransKE", "TransCE"},
            lines_by_name,
        )
        for raw_table in self._raw_tables:
            if _link_table_suffix(raw_table) != "DAMPER":
                continue
            self._warn_unconsumed_link_columns(
                raw_table,
                {"Link", "DOF", "Ke", "Ce", "Fixed", "K", "Yield", "Ratio", "Cexp"},
                lines_by_name,
            )

    def _link_definition_lines_by_name(self) -> dict[str, str]:
        """Index the raw ``LINK PROPERTY DEFINITIONS`` lines by property name.

        Runs one pass over the link tables (instead of rescanning every row for
        each uncovered property), so the full warning can look up each property's
        offending line(s) without O(N²) rescans.

        Returns:
            ``{property_name: newline-joined "table    field=value" lines}`` for
            every property named in a ``LINK PROPERTY DEFINITIONS`` table.
        """
        by_name: dict[str, list[str]] = {}
        for raw_table in self._raw_tables:
            if not raw_table.startswith("LINK PROPERTY DEFINITIONS"):
                continue
            for rec in self._raw_tables.get(raw_table, []):
                name = str(rec.get("Link", "")).strip()
                if not name:
                    continue
                fields = "  ".join(f"{k}={v}" for k, v in rec.items())
                by_name.setdefault(name, []).append(f"{raw_table}    {fields}")
        return {name: "\n".join(lines) for name, lines in by_name.items()}

    def _get_link_local_axes(self) -> dict[str, dict[str, Any]]:
        """Parse ``LINK LOCAL AXES ASSIGNMENTS 1 - TYPICAL`` / ``2 - ADVANCED``.

        Returns ``{link_id: {"angle", "coord_dir1", "coord_dir2"}}``.  The
        reference-vector directions (``2 - ADVANCED``) are what orient a
        zero-length link (e.g. a base isolator whose U1 must be vertical).  The
        ``Coord Dir`` method is honoured through ``CoordDir1``/``CoordDir2``; a
        reference vector defined by a method the importer does not parse (a
        two-joint or user-vector reference, or a named coordinate system) is
        flagged rather than silently defaulted to the link's I-J geometry.
        """
        axes: dict[str, dict[str, Any]] = {}
        for rec in self._raw_tables.get("LINK LOCAL AXES ASSIGNMENTS 1 - TYPICAL", []):
            link_id = str(rec.get("Link", "")).strip()
            if link_id:
                axes.setdefault(link_id, {}).setdefault(
                    "angle", float(rec.get("Angle", 0.0) or 0.0)
                )
        for rec in self._raw_tables.get("LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED", []):
            link_id = str(rec.get("Link", "")).strip()
            if not link_id:
                continue
            entry = axes.setdefault(link_id, {})
            entry.setdefault("angle", float(rec.get("Angle", 0.0) or 0.0))
            raw_dir1 = rec.get("CoordDir1")
            raw_dir2 = rec.get("CoordDir2")
            coord_dir1 = str(raw_dir1).strip() if raw_dir1 is not None else ""
            coord_dir2 = str(raw_dir2).strip() if raw_dir2 is not None else ""
            if coord_dir1:
                entry["coord_dir1"] = coord_dir1
            if coord_dir2:
                entry["coord_dir2"] = coord_dir2
            # The advanced axes reference vector can be defined by a method the
            # importer does not parse.  Two of them are name-agnostic and so are
            # detected directly: (a) advanced axes with *no* ``CoordDir1`` — the
            # axis reference must be a two-joint or user-vector definition; and
            # (b) a named coordinate system, in which ``CoordDir1`` is relative
            # to a CSYS we cannot resolve as a global direction.  Flag rather
            # than silently defaulting the link to its I-J geometry.
            advance = str(rec.get("AdvanceAxes", "")).strip().lower()
            if advance in ("yes", "true", "1") and not coord_dir1:
                self._warn_link_field(
                    link_id,
                    "AdvanceAxes",
                    "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED",
                    self._rec_to_line("LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED", rec),
                )
            csys = rec.get("CoordSys")
            if csys not in (None, "") and str(csys).strip().upper() != "GLOBAL":
                self._warn_link_field(
                    link_id,
                    "CoordSys",
                    "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED",
                    self._rec_to_line("LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED", rec),
                )
        return axes

    def _get_link_connectivity(self) -> list[LinkElement]:
        """Parse ``CONNECTIVITY - LINK`` into link-endpoint records.

        A single-joint (grounded) link omits ``JointJ``, leaving ``node_j``
        empty.  Link *properties* are resolved separately by
        :meth:`_get_link_properties` / :meth:`_get_link_assignments`; local
        axes come from :meth:`_get_link_local_axes`.
        """
        axes = self._get_link_local_axes()
        links: list[LinkElement] = []
        for rec in self._raw_tables.get("CONNECTIVITY - LINK", []):
            link_id = str(rec.get("Link", "")).strip()
            if not link_id:
                continue
            ax = axes.get(link_id, {})
            links.append(
                LinkElement(
                    link_id=link_id,
                    node_i=str(rec.get("JointI", "")),
                    node_j=str(rec.get("JointJ", "")),
                    angle=float(ax.get("angle", 0.0) or 0.0),
                    coord_dir1=str(ax.get("coord_dir1", "")),
                    coord_dir2=str(ax.get("coord_dir2", "")),
                )
            )
        return links

    def _get_joint_springs(self) -> list[JointSpring]:
        """Parse ``JOINT SPRING ASSIGNMENTS`` into per-joint linear supports.

        ``1 - UNCOUPLED`` carries six diagonal stiffnesses (``U1..R3``);
        ``2 - COUPLED`` carries a 6×6 symmetric matrix whose diagonal terms are
        imported and whose off-diagonal terms are retained on
        :attr:`JointSpring.off_diagonal` (keyed by column name) so the
        Preprocessor can diagonalise with an honest warning naming the dropped
        magnitudes.

        A spring whose ``CoordSys`` is a named alternate coordinate system — or
        a ``Local`` spring on a joint whose local axes are actually rotated (an
        advanced assignment, or a nonzero angle-only rotation) — is flagged
        rather than silently treated as global: its stiffness would otherwise be
        mis-oriented.
        """
        dof_cols = ("U1", "U2", "U3", "R1", "R2", "R3")
        springs: dict[str, JointSpring] = {}

        def _spring(node_id: str) -> JointSpring:
            spring = springs.get(node_id)
            if spring is None:
                spring = JointSpring(node_id=node_id)
                springs[node_id] = spring
            return spring

        # Joints whose local axes are actually rotated away from global: any
        # joint in the ``2 - ADVANCED`` table (reference vectors), plus a joint
        # carrying a nonzero rotation angle in the angle-only ``1 - GENERAL`` /
        # ``1 - TYPICAL`` tables.  A ``Local`` spring on such a joint is rotated,
        # so it is flagged rather than silently treated as global.  Zero-angle
        # joints (and the global default) stay silent.
        rotated_joint_axes = {
            str(rec.get("Joint", "")).strip()
            for rec in self._raw_tables.get("JOINT LOCAL AXES ASSIGNMENTS 2 - ADVANCED", [])
            if str(rec.get("Joint", "")).strip()
        }
        for table in (
            "JOINT LOCAL AXES ASSIGNMENTS 1 - GENERAL",
            "JOINT LOCAL AXES ASSIGNMENTS 1 - TYPICAL",
        ):
            for rec in self._raw_tables.get(table, []):
                nid = str(rec.get("Joint", "")).strip()
                if nid and _joint_axes_rotated(rec):
                    rotated_joint_axes.add(nid)
        _warned_rotation: set[str] = set()

        def _flag_rotated(spring: JointSpring) -> None:
            coord = spring.coord_sys.strip()
            reason = ""
            if coord and coord.upper() not in ("GLOBAL", "LOCAL"):
                reason = f"named coordinate system {coord!r}"
            elif coord.upper() == "LOCAL" and spring.node_id in rotated_joint_axes:
                reason = "a joint with rotated local axes"
            if not reason or reason in _warned_rotation:
                return
            _warned_rotation.add(reason)
            warnings.warn(
                f"joint spring {spring.node_id!r} is specified in {reason}, which the "
                f"importer does not rotate into global axes yet; its stiffness is "
                f"treated as global. Please report this model so support can be "
                f"added: {REPORT_URL}",
                NotImplementedWarning,
                stacklevel=3,
            )

        for rec in self._raw_tables.get("JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED", []):
            node_id = str(rec.get("Joint", "")).strip()
            if not node_id:
                continue
            spring = _spring(node_id)
            spring.coord_sys = str(rec.get("CoordSys", "Local")).strip() or "Local"
            for i, col in enumerate(dof_cols):
                spring.stiffness[i] = self._num(rec, col)
            _flag_rotated(spring)

        for rec in self._raw_tables.get("JOINT SPRING ASSIGNMENTS 2 - COUPLED", []):
            node_id = str(rec.get("Joint", "")).strip()
            if not node_id:
                continue
            spring = _spring(node_id)
            spring.coord_sys = str(rec.get("CoordSys", "Local")).strip() or "Local"
            spring.coupled = True
            for i, col in enumerate(dof_cols):
                spring.stiffness[i] = self._num(rec, col)
            for col, value in rec.items():
                if col in ("Joint", "CoordSys") or col in dof_cols:
                    continue
                if _is_benign_cell(value):
                    continue
                try:
                    spring.off_diagonal[str(col)] = float(value)
                except (TypeError, ValueError):
                    continue
            _flag_rotated(spring)

        return list(springs.values())

    def _get_frame_elements(self) -> dict[str, FrameElement]:
        elements = {}
        tag = 1
        for f in self._raw_tables.get("CONNECTIVITY - FRAME", []):
            eid = str(f["Frame"])
            # Also get angle from FRAME LOCAL AXES table
            angle = 0.0
            for la in self._raw_tables.get("FRAME LOCAL AXES ASSIGNMENTS 1 - TYPICAL", []):
                if str(la.get("Frame")) == eid:
                    angle = float(la.get("Angle", 0))
                    break
            node_i = str(f["JointI"])
            node_j = str(f["JointJ"])
            # vecxz = get_SAP_vecxz(np.array([1, 0, 0]), angle)
            elements[eid] = FrameElement(
                elem_id=eid, elem_tag=tag, node_i=node_i, node_j=node_j, angle=angle
            )
            tag += 1
        return elements

    # DOF columns in SAP2000's "FRAME RELEASE ASSIGNMENTS 1 - GENERAL" table.
    _RELEASE_END_I_KEYS = ("PI", "V2I", "V3I", "TI", "M2I", "M3I")
    _RELEASE_END_J_KEYS = ("PJ", "V2J", "V3J", "TJ", "M2J", "M3J")
    # Table names that carry frame end-release data (modern + legacy).
    _RELEASE_TABLE_NAMES = (
        "FRAME RELEASE ASSIGNMENTS 1 - GENERAL",
        "FRAME RELEASES",
        "FRAME RELEASE ASSIGNMENTS",
    )
    # Companion table carrying partial-fixity spring stiffnesses.
    _PARTIAL_FIXITY_TABLE_NAMES = ("FRAME RELEASE ASSIGNMENTS 2 - PARTIAL FIXITY",)
    # ── End-offset assignment tables (modern → legacy) ─────────────
    # SAP2000 renamed this table across versions and renamed the columns
    # too (``LengthI``/``LengthJ`` vs ``EndI``/``EndJ``).  All known
    # variants are probed so a model from any version parses identically;
    # the first table that carries a given frame wins.
    _END_OFFSET_TABLE_NAMES = (
        "FRAME END OFFSET ASSIGNMENTS",  # modern SAP2000
        "FRAME END LENGTH OFFSETS",  # alternative naming
        "FRAME OFFSET ALONG LENGTH ASSIGNMENTS",  # legacy SAP2000
    )
    # ── Frame insertion-point table (modern SAP2000) ───────────────
    # Holds the cardinal point plus the mirror / transform-stiffness flags.
    _INSERTION_POINT_TABLE_NAMES = ("FRAME INSERTION POINT ASSIGNMENTS",)
    # Column names that have historically carried the cardinal point in the
    # ``FRAME SECTION ASSIGNMENTS`` table (legacy / E2K exports).
    _CARDINAL_POINT_COLUMNS = ("CardinalPoint", "Cardinal", "CARDINALPT", "InsertPoint")
    # Lateral offsets below this magnitude (model length units) are treated as
    # zero.  SAP2000 reports tiny floating-point residue for the ``CGOffset`` /
    # ``EccV`` of doubly-symmetric sections (e.g. ~1e-17 m), which would
    # otherwise create spurious near-zero offset records for cardinal point 10.
    _LATERAL_OFFSET_TOL = 1e-9
    # ── Table-name prefixes scanned by family ──────────────────────
    # Neither bare prefix is registered in :mod:`fea_toolkit.io.table_registry`
    # as a whole.  ``AREA LOADS - `` members are registered individually, so an
    # unrecognised member surfaces as ``unhandled``; ``AUTO`` is registered by
    # sub-family — ``AUTO SEISMIC - `` / ``AUTO WIND - `` as handled prefixes and
    # the non-load members individually — so a genuinely new variant is not
    # swallowed by a broad prefix.  The ``tests/test_table_registry.py`` AST
    # drift guard resolves these class constants, checks every member the suffix
    # dispatch selects, and treats the bare prefix as a family
    # (``extract_parser_family_prefixes``) rather than as a table name.
    _AREA_LOADS_PREFIX = "AREA LOADS - "
    _AUTO_PREFIX = "AUTO"

    @staticmethod
    def _coerce_release_flag(value: Any) -> int:
        """Coerce a release cell to ``1`` (released) / ``0`` (connected).

        The generic table parser already turns ``Yes``/``No`` into booleans,
        but this also tolerates numeric ``0``/``1`` and raw strings.
        """
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, (int, float)):
            return 1 if value else 0
        if isinstance(value, str):
            return 1 if value.strip().lower() in ("yes", "true", "1") else 0
        return 0

    @staticmethod
    def _coerce_release_spring(value: Any) -> Optional[float]:
        """Coerce a partial-fixity cell to a positive stiffness, else ``None``.

        SAP2000 writes ``0`` (or omits the value) for a full release; a
        positive value is the semi-rigid spring stiffness (force/length for
        translational DOFs, moment/radian for rotational DOFs) in model
        units.  Non-positive / unparsable entries return ``None`` so they
        are treated as full releases.
        """
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, str):
            text = value.strip()
            if not text or text.lower() in ("no", "none", "n.a.", "na"):
                return None
            try:
                value = float(text)
            except ValueError:
                return None
        try:
            stiffness = float(value)
        except (TypeError, ValueError):
            return None
        return stiffness if stiffness > 0 else None

    def _get_frame_releases(self) -> dict[str, FrameRelease]:
        """Extract frame end releases from the FRAME RELEASE table(s).

        Supports the modern ``"FRAME RELEASE ASSIGNMENTS 1 - GENERAL"``
        table (columns ``PI, V2I, V3I, TI, M2I, M3I`` / ``PJ, V2J, ...``)
        and the legacy ``"FRAME RELEASES"`` table.  Rows for the same frame
        are merged, so a model that lists the I-end and J-end columns in
        separate blocks is handled correctly.

        Only frames with at least one released DOF are returned.
        """
        releases: dict[str, FrameRelease] = {}
        for table_name in self._RELEASE_TABLE_NAMES:
            for rec in self._raw_tables.get(table_name, []):
                raw_id = rec.get("Frame")
                if raw_id is None:
                    continue
                fid = str(raw_id)
                rel = releases.get(fid)
                if rel is None:
                    rel = FrameRelease(frame_id=fid)
                    releases[fid] = rel
                for idx, key in enumerate(self._RELEASE_END_I_KEYS):
                    if key in rec:
                        rel.end_i[idx] = self._coerce_release_flag(rec[key])
                for idx, key in enumerate(self._RELEASE_END_J_KEYS):
                    if key in rec:
                        rel.end_j[idx] = self._coerce_release_flag(rec[key])

        # ── Partial-fixity springs (semi-rigid connections) ──────────
        # A non-zero spring value marks a released DOF as semi-rigid.  The
        # DOF is force-released so downstream consumers always see
        # "released + spring", matching SAP2000's requirement.
        for table_name in self._PARTIAL_FIXITY_TABLE_NAMES:
            for rec in self._raw_tables.get(table_name, []):
                raw_id = rec.get("Frame")
                if raw_id is None:
                    continue
                fid = str(raw_id)
                rel = releases.get(fid)
                if rel is None:
                    rel = FrameRelease(frame_id=fid)
                    releases[fid] = rel
                for idx, key in enumerate(self._RELEASE_END_I_KEYS):
                    if key in rec:
                        stiffness = self._coerce_release_spring(rec[key])
                        if stiffness is not None:
                            rel.end_i_k[idx] = stiffness
                            rel.end_i[idx] = 1
                for idx, key in enumerate(self._RELEASE_END_J_KEYS):
                    if key in rec:
                        stiffness = self._coerce_release_spring(rec[key])
                        if stiffness is not None:
                            rel.end_j_k[idx] = stiffness
                            rel.end_j[idx] = 1

        return {fid: rel for fid, rel in releases.items() if rel.has_releases}

    def _get_area_elements(self) -> dict[str, AreaElement]:
        """Extract area elements from CONNECTIVITY - AREA table.

        Handles both:
        - **Single-row format** (newer SAP2000): all joints for an area in one row.
        - **Multi-row format** (older SAP2000): one area's joints may span
          multiple rows (e.g. Joint1..Joint4 in row 1, Joint5..Joint8 in row 2).
          Joint IDs are consolidated across rows, avoiding duplicates.
        """
        # Intermediate store: area_id -> {node_ids, tag}
        _areas: dict[str, dict] = {}
        _next_tag = 1
        for a in self._raw_tables.get("CONNECTIVITY - AREA", []):
            aid = str(a.get("Area", 0))
            if not aid or aid == "0":
                continue
            # Collect joint IDs from this row
            row_nodes: list[str] = []
            i = 1
            while True:
                joint_key = f"Joint{i}"
                if joint_key in a:
                    row_nodes.append(str(a[joint_key]))
                    i += 1
                else:
                    break
            if len(row_nodes) < 3:
                continue
            # First time seeing this area_id -> initialise
            if aid not in _areas:
                _areas[aid] = {"node_ids": [], "tag": _next_tag}
                _next_tag += 1
            # Append new joint IDs, avoiding duplicates
            info = _areas[aid]
            for jid in row_nodes:
                if jid not in info["node_ids"]:
                    info["node_ids"].append(jid)

        return {
            aid: AreaElement(
                area_id=aid,
                area_tag=info["tag"],
                node_ids=info["node_ids"],
            )
            for aid, info in _areas.items()
        }

    def _get_frame_assignments(self) -> dict[str, str]:
        assign = {}
        for a in self._raw_tables.get("FRAME SECTION ASSIGNMENTS", []):
            eid = str(a.get("Frame", "0"))
            sec = a.get("AnalSect", "")
            if eid != "0" and sec and sec != "N.A.":
                assign[eid] = sec
        return assign

    @staticmethod
    def _parse_cardinal_point(value: Any) -> Optional[int]:
        """Extract the cardinal-point integer from an insertion-point cell.

        Modern SAP2000 writes the cardinal point as a labelled string —
        e.g. ``"8 (top center)"`` or ``"10 (centroid)"`` — while legacy and
        E2K exports use a bare integer.  Both forms are accepted.

        Only the real SAP2000 range (**1–11**) is accepted.  A non-integral
        number, ``0``, or any out-of-range value is not a cardinal point and
        is rejected rather than coerced (``int(8.7) == 8``; ``0`` and ``12``
        would previously have been accepted silently).

        Args:
            value: Raw cell value (``str``, ``int`` or ``float``).

        Returns:
            The cardinal point (1–11), or ``None`` when it cannot be read.
        """
        if value is None or isinstance(value, bool):
            return None
        # Bare numeric form (int / float / numeric string) takes priority so
        # that a non-integral value such as "8.7" is rejected rather than
        # truncated to its leading integer by the labelled-form regex below.
        try:
            number = float(str(value).strip())
        except (TypeError, ValueError):
            # Labelled string form: complete numeric token, e.g. "8 (top center)".
            # Capture the *whole* number — fractional part and exponent notation
            # included — then require only optional whitespace before either an
            # opening parenthesis or the end of the string.  A bare ``\b``
            # boundary is not enough: on "8.7x" the engine backtracks to the
            # leading "8" (the "8"→"." transition is a word boundary), so the
            # malformed cell would read as cardinal point 8.  Consuming the
            # whitespace *before* the lookahead is what rejects a bare trailing
            # word such as "8 invalid": the old ``(?=\s|\(|$)`` matched the
            # first space and accepted the junk that followed.
            match = re.match(r"^\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(?=\(|$)", str(value))
            if match is None:
                return None
            number = float(match.group(1))
        if not number.is_integer():
            return None
        point = int(number)
        return point if 1 <= point <= 11 else None

    def _get_frame_insertion_points(self) -> dict[str, dict[str, Any]]:
        """Parse the modern ``FRAME INSERTION POINT ASSIGNMENTS`` table.

        Each row carries the cardinal point plus the mirror / transform
        flags, e.g.::

            Frame=24   CardinalPt="8 (top center)"   Mirror2=No   Mirror3=No   Transform=Yes

        ``Transform=Yes`` is SAP2000's default and means the stiffness
        *is* transformed to account for the offset from the centroid (the
        GUI checkbox *"do not transform frame stiffness for offsets from
        centroid"* is therefore unchecked).

        Returns:
            Mapping ``{frame_id: {key: value}}`` where the inner dict may
            contain ``cardinal_point`` (int), ``mirror_2`` (bool),
            ``mirror_3`` (bool) and ``transform_stiffness`` (bool).  Only
            keys actually present in the table are included.
        """
        result: dict[str, dict[str, Any]] = {}
        for table_name in self._INSERTION_POINT_TABLE_NAMES:
            for rec in self._raw_tables.get(table_name, []):
                raw_id = rec.get("Frame")
                if raw_id is None:
                    continue
                eid = str(raw_id)
                info: dict[str, Any] = {}
                cp = self._parse_cardinal_point(
                    rec.get("CardinalPt", rec.get("CardinalPoint", rec.get("InsertPoint")))
                )
                if cp is not None:
                    info["cardinal_point"] = cp
                for key, col in (("mirror_2", "Mirror2"), ("mirror_3", "Mirror3")):
                    if col in rec:
                        info[key] = self._to_bool(rec[col])
                if "Transform" in rec:
                    info["transform_stiffness"] = self._to_bool(rec["Transform"])
                if info:
                    result[eid] = info
        return result

    def _get_frame_cardinal_points(self) -> dict[str, int]:
        """Extract the frame insertion point (cardinal point) per frame.

        Primary source is SAP2000's modern
        ``FRAME INSERTION POINT ASSIGNMENTS`` table, where the value is a
        labelled string (``CardinalPt="8 (top center)"``).  For legacy /
        E2K exports the cardinal point may instead appear as a column
        (``CardinalPoint``, ``Cardinal``, ``CARDINALPT`` or ``InsertPoint``)
        in the ``FRAME SECTION ASSIGNMENTS`` table; that form is used as a
        fallback.

        Cardinal point numbering (1–11):

        =====  ===============
        Value  Position
        =====  ===============
        1      Bottom left
        2      Bottom centre
        3      Bottom right
        4      Middle left
        5      Middle centre
        6      Middle right
        7      Top left
        8      Top centre
        9      Top right
        10     Centroid (default)
        11     Shear centre
        =====  ===============

        Returns:
            Mapping from frame ID to its cardinal point integer (1–11).
            An empty dict is returned when no cardinal point is available.
        """
        result: dict[str, int] = {}

        # 1) Modern SAP2000 insertion-point table (labelled-string form).
        for eid, info in self._get_frame_insertion_points().items():
            cp = info.get("cardinal_point")
            if cp is not None:
                result[eid] = cp

        # 2) Legacy / E2K fallback — a cardinal-point column inside
        #    FRAME SECTION ASSIGNMENTS.  Only fills frames not already
        #    covered by the insertion-point table above.
        table = self._raw_tables.get("FRAME SECTION ASSIGNMENTS", [])
        col = None
        for a in table:
            for c in self._CARDINAL_POINT_COLUMNS:
                if c in a:
                    col = c
                    break
            if col is not None:
                break
        if col is not None:
            for a in table:
                eid = str(a.get("Frame", "0"))
                if eid == "0" or eid in result:
                    continue
                cp = self._parse_cardinal_point(a.get(col))
                if cp is not None:
                    result[eid] = cp
        return result

    @staticmethod
    def _cardinal_point_offset(
        num: int,
        D: float,
        B: float,
        cg_offset_2: float = 0.0,
        cg_offset_3: float = 0.0,
        ecc_v2: float = 0.0,
        ecc_v3: float = 0.0,
    ) -> tuple[float, float]:
        """Compute (off_y, off_z) from a cardinal point and section dimensions.

        Per the SAP2000/ETABS convention (depth on local 2, width on local 3):

        =====  ===============  ==================================
        Value  Position         Offset (y, z) relative to centroid
        =====  ===============  ==================================
        1      Bottom left      (½D,  ½B)
        2      Bottom centre    (½D,     0)
        3      Bottom right     (½D, -½B)
        4      Middle left      (0,    ½B)
        5      Middle centre    (0,      0)
        6      Middle right     (0,   -½B)
        7      Top left         (-½D,  ½B)
        8      Top centre       (-½D,    0)
        9      Top right        (-½D, -½B)
        10     Centroid         (-CGOffset2, -CGOffset3)
        11     Shear centre     (-(CGOffset2+EccV2), -(CGOffset3+EccV3))
        =====  ===============  ==================================

        Offsets are relative to the section centroid in the local y-z plane.
        D = depth (local-2 direction), B = width (local-3 direction).
        For circular sections (B = 0), D is used in place of B.

        Points 1–9 sit on the section *bounding box*, which is centred on
        the profile origin, so they are simple half-dimension offsets.
        Points 10 (centroid) and 11
        (shear centre) instead sit at the section's true centroid / shear
        centre, which for asymmetric shapes (channel, angle, tee) is *not*
        the bounding-box centre.  SAP2000 reports those locations as
        ``CGOffset2``/``CGOffset3`` (centroid relative to the section
        reference point, in the local 2/3 directions) and
        ``EccV2``/``EccV3`` (shear-centre eccentricity, measured from the
        centroid).  The returned offset shifts the bounding-box-centred
        profile so the centroid / shear centre lands on the member
        reference line — hence the negation.  All four values are zero for
        doubly-symmetric shapes, so points 10/11 reduce to ``(0, 0)``
        (SAP2000's default) exactly as before.

        Args:
            num: Cardinal-point number (1–11).
            D: Section depth (local 2).
            B: Section width (local 3; ``0`` for circular → ``D`` used).
            cg_offset_2: ``CGOffset2`` — centroid offset along local 2.
            cg_offset_3: ``CGOffset3`` — centroid offset along local 3.
            ecc_v2: ``EccV2`` — shear-centre eccentricity along local 2.
            ecc_v3: ``EccV3`` — shear-centre eccentricity along local 3.
        """
        if num == 10:  # Centroid — offset the bbox-centred profile onto the CG
            return (-cg_offset_2, -cg_offset_3)
        if num == 11:  # Shear centre — centroid plus shear-centre eccentricity
            return (-(cg_offset_2 + ecc_v2), -(cg_offset_3 + ecc_v3))
        b = D if B == 0 else B  # circular sections: use D for both
        return {
            1: (0.5 * D, 0.5 * b),  # Bottom left
            2: (0.5 * D, 0.0),  # Bottom centre
            3: (0.5 * D, -0.5 * b),  # Bottom right
            4: (0.0, 0.5 * b),  # Middle left
            5: (0.0, 0.0),  # Middle centre (centroid of bbox)
            6: (0.0, -0.5 * b),  # Middle right
            7: (-0.5 * D, 0.5 * b),  # Top left
            8: (-0.5 * D, 0.0),  # Top centre
            9: (-0.5 * D, -0.5 * b),  # Top right
        }.get(num, (0.0, 0.0))

    @staticmethod
    def _get_section_depth_width(sec: "Section") -> tuple[float, float]:
        """Extract section depth D (local-2) and width B (local-3).

        Returns (0, 0) for sections with no explicit dimensions.
        """
        from ..model.sap_data import (
            AngleSection,
            BoxSection,
            ChannelSection,
            CircularSection,
            ConcreteCircularSection,
            DoubleAngleSection,
            ISection,
            PipeSection,
            RectangularSection,
            TeeSection,
        )

        if isinstance(
            sec,
            (ISection, ChannelSection, BoxSection, AngleSection, DoubleAngleSection, TeeSection),
        ):
            return sec.depth, sec.bf
        elif isinstance(sec, PipeSection):
            return sec.od, sec.od  # circular: D = B = od
        elif isinstance(sec, (RectangularSection, ConcreteRectangularSection)):
            return sec.depth, sec.bf
        elif isinstance(sec, (CircularSection, ConcreteCircularSection)):
            return sec.diameter, sec.diameter
        return 0.0, 0.0

    def _merge_cardinal_into_offsets(
        self,
        frame_elements: dict[str, "FrameElement"],
        sections: dict[str, "Section"],
        frame_assignments: dict[str, str],
        existing_offsets: dict[str, FrameEndOffset],
    ) -> dict[str, FrameEndOffset]:
        """Merge cardinal point offsets into FrameEndOffset records.

        For each frame element, computes the lateral (y, z) offset implied by
        its insertion point and stores it in the frame's end-offset record
        (creating one when absent).  The offset is derived from the section
        dimensions; for cardinal points 10 (centroid) and 11 (shear centre)
        the section's ``CGOffset2/3`` and ``EccV2/3`` (SAP2000
        ``FRAME SECTION PROPERTIES 01 - GENERAL``) locate the true centroid /
        shear centre, which is non-zero for asymmetric shapes (channel,
        angle, tee).  Symmetric shapes yield no offset for points 10/11.
        """
        merged = dict(existing_offsets)  # shallow copy
        for eid, fe in frame_elements.items():
            cp = fe.cardinal_point
            sec_name = frame_assignments.get(eid)
            if not sec_name:
                continue
            sec = sections.get(sec_name)
            if sec is None:
                continue
            D, B = self._get_section_depth_width(sec)
            # Cardinal points 10 (centroid) and 11 (shear centre) are located
            # by the section's ``CGOffset2/3`` / ``EccV2/3`` data, not by its
            # bounding-box depth/width, so a section that reports no D/B still
            # has a meaningful offset there (an asymmetric profile with no
            # depth/width is unlikely, but the guard must not silently drop it).
            if D == 0.0 and B == 0.0 and cp not in (10, 11):
                continue
            off_y, off_z = self._cardinal_point_offset(
                cp,
                D,
                B,
                getattr(sec, "cg_offset_2", 0.0),
                getattr(sec, "cg_offset_3", 0.0),
                getattr(sec, "ecc_v2", 0.0),
                getattr(sec, "ecc_v3", 0.0),
            )
            if abs(off_y) < self._LATERAL_OFFSET_TOL and abs(off_z) < self._LATERAL_OFFSET_TOL:
                continue
            # Merge into existing offset or create new (preserves any
            # longitudinal offsets and rigid-zone factor already present).
            extant = merged.get(eid, FrameEndOffset())
            extant.off_y_i = off_y
            extant.off_z_i = off_z
            extant.off_y_j = off_y
            extant.off_z_j = off_z
            merged[eid] = extant
        return merged

    def _get_area_assignments(self) -> dict[str, str]:
        assign = {}
        for a in self._raw_tables.get("AREA SECTION ASSIGNMENTS", []):
            aid = str(a.get("Area", "0"))
            sec = a.get("Section", "")
            # The raw-table parser converts the reserved ``Section="NONE"``
            # marker (a null/geometric area) to ``None``; recover it so
            # :func:`is_null_section` can still flag the area.
            if sec is None:
                sec = "NONE"
            if aid != "0" and sec:
                assign[aid] = sec
        return assign

    def _get_area_loads(self):
        """Parse all AREA LOADS - * tables by dispatching on the suffix.

        Returns:
            Tuple of (uniform_loads, gravity_loads).
        """
        uniform_loads: list[AreaUniformLoad] = []
        gravity_loads: list[AreaGravityLoad] = []

        for table_name in self._raw_tables:
            if not table_name.startswith(self._AREA_LOADS_PREFIX):
                continue
            # e.g. "UNIFORM", "GRAVITY" — the table-name suffix after the prefix.
            load_type = table_name[len(self._AREA_LOADS_PREFIX) :]

            if load_type == "UNIFORM":
                dir_map = {1: "Local1", 2: "Local2", 3: "Local3"}
                for rec in self._raw_tables[table_name]:
                    direction = str(rec.get("Dir", "Gravity")).strip()
                    if direction.isdigit():
                        direction = dir_map.get(int(direction), direction)
                    uniform_loads.append(
                        AreaUniformLoad(
                            pattern=str(rec.get("LoadPat", "")),
                            area_id=str(rec.get("Area", "")),
                            coord_sys=str(rec.get("CoordSys", "GLOBAL")),
                            direction=direction,
                            value=float(rec.get("UnifLoad", 0.0)),
                        )
                    )

            elif load_type == "UNIFORM TO FRAME":
                # SAP "AREA LOADS - UNIFORM TO FRAME" — pressure applied to
                # the frame elements along the panel edges, with an explicit
                # OneWay/TwoWay distribution flag (routed to the edge-load
                # conversion rather than the shell-object path).
                for rec in self._raw_tables[table_name]:
                    uniform_loads.append(
                        AreaUniformLoad(
                            pattern=str(rec.get("LoadPat", "")),
                            area_id=str(rec.get("Area", "")),
                            coord_sys=str(rec.get("CoordSys", "GLOBAL")),
                            direction=str(rec.get("Dir", "Gravity")),
                            value=float(rec.get("UnifLoad", 0.0)),
                            to_frame=True,
                            distribution=str(rec.get("Distribution", "TwoWay")).capitalize(),
                        )
                    )

            elif load_type == "GRAVITY":
                for rec in self._raw_tables[table_name]:
                    gravity_loads.append(
                        AreaGravityLoad(
                            pattern=str(rec.get("LoadPat", "")),
                            area_id=str(rec.get("Area", "")),
                            coord_sys=str(rec.get("CoordSys", "GLOBAL")),
                            multiplier_x=float(rec.get("MultiplierX", 0.0)),
                            multiplier_y=float(rec.get("MultiplierY", 0.0)),
                            multiplier_z=float(rec.get("MultiplierZ", 0.0)),
                        )
                    )

            else:
                # Unrecognised ``AREA LOADS - *`` variant — warn rather than
                # discard silently.  The table-coverage report
                # (:mod:`fea_toolkit.io.table_registry`) surfaces it too.
                logging.warning(
                    "Unrecognised %r table (%d row(s)) is not parsed — "
                    "register it in io/table_registry.py or extend "
                    "_get_area_loads().",
                    table_name,
                    len(self._raw_tables[table_name]),
                )

        return uniform_loads, gravity_loads

    def _get_reinf_tables(
        self,
    ) -> tuple[
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
        dict[str, Optional[str]],
        dict[str, float],
    ]:
        """Parse SAP2000 reinforcement / rebar-size tables.

        Returns:
            ``(column_reinf, beam_reinf, area_rebar_mat, rebar_diameters)``

            * ``column_reinf`` — from ``FRAME SECTION PROPERTIES 02 - CONCRETE COLUMN``:
                ``{SectionName: {rebar_mat, bar_size_along3, bar_size_along2}}``
            * ``beam_reinf`` — from ``FRAME SECTION PROPERTIES 03 - CONCRETE BEAM``:
                ``{SectionName: {rebar_mat, bar_size_top, bar_size_bot}}``
            * ``area_rebar_mat`` — from ``AREA SECTION PROPERTY DESIGN PARAMETERS``:
                ``{Section: rebar_mat_name_or_None}``
            * ``rebar_diameters`` — from ``REBAR SIZES``:
                ``{RebarID: Diameter}`` (model length units)
        """
        # ── REBAR SIZES: RebarID → Diameter (model units) ────────────
        rebar_diameters: dict[str, float] = {}
        for rec in self._raw_tables.get("REBAR SIZES", []):
            rid = str(rec.get("RebarID", "")).strip()
            dia = rec.get("Diameter")
            if rid and dia is not None:
                with contextlib.suppress(ValueError, TypeError):
                    rebar_diameters[rid] = float(dia)

        # Helper: extract a tie/bar size designation and map it to a
        # diameter in model units via the REBAR SIZES table when possible.
        def _tie_diameter(
            rec: dict[str, Any],
            size_key: str,
        ) -> Optional[float]:
            """Resolve a tie-size column to a diameter (model units)."""
            _tid = str(rec.get(size_key, "") or "").strip() or None
            if not _tid:
                return None
            return rebar_diameters.get(_tid)

        def _tie_data(rec: dict[str, Any]) -> dict[str, Any]:
            """Extract transverse-reinforcement data for Mander confinement.

            Reads the standard SAP2000 E2K concrete column/beam table
            columns:
              ``TieSizeL``      — tie bar size designation (longitudinal
                                  direction; column table).
              ``TieSizeT``      — tie bar size designation (transverse
                                  direction; beam table).
              ``TieSpacingL``   — tie centre-to-centre spacing (model
                                  length units).
              ``RebarMatT``     — tie rebar material name.

            Returns an empty dict when no tie data is present.
            """
            data: dict[str, Any] = {}
            tie_dia = (
                _tie_diameter(rec, "TieSizeL")
                or _tie_diameter(rec, "TieSizeT")
                or _tie_diameter(rec, "TieSizeM")
            )
            if tie_dia:
                data["tie_diameter"] = tie_dia
            for k in ("TieSpacingL", "TieSpacingT", "TieSpacingM"):
                v = rec.get(k)
                if v is not None:
                    try:
                        fv = float(v)
                    except (ValueError, TypeError):
                        continue
                    if fv > 0:
                        data["tie_spacing"] = fv
                        break
            tie_mat = str(rec.get("RebarMatT", "") or "").strip() or None
            if tie_mat and tie_mat != "None":
                data["tie_rebar_mat"] = tie_mat
            return data

        # ── FRAME SECTION PROPERTIES 02 - CONCRETE COLUMN ───────────
        column_reinf: dict[str, dict[str, Any]] = {}
        for rec in self._raw_tables.get("FRAME SECTION PROPERTIES 02 - CONCRETE COLUMN", []):
            name = str(rec.get("SectionName", "")).strip()
            if not name:
                continue
            rebar_mat = str(rec.get("RebarMatL", "") or "").strip() or None
            entry: dict[str, Any] = {
                "rebar_mat": rebar_mat,
                "bar_size_along3": str(rec.get("BarSizeL", "") or "").strip() or None,
                "bar_size_along2": str(rec.get("BarSizeL", "") or "").strip() or None,
            }
            # If RebarMatL absent (e.g. older S2K), fall back to RebarMatM
            if rebar_mat is None:
                m = str(rec.get("RebarMatM", "") or "").strip() or None
                entry["rebar_mat"] = m
            entry.update(_tie_data(rec))
            column_reinf[name] = entry

        # ── FRAME SECTION PROPERTIES 03 - CONCRETE BEAM ──────────────
        beam_reinf: dict[str, dict[str, Any]] = {}
        for rec in self._raw_tables.get("FRAME SECTION PROPERTIES 03 - CONCRETE BEAM", []):
            name = str(rec.get("SectionName", "")).strip()
            if not name:
                continue
            rebar_mat = str(rec.get("RebarMatL", "") or "").strip() or None
            if rebar_mat is None:
                rebar_mat = str(rec.get("RebarMatM", "") or "").strip() or None
            entry = {
                "rebar_mat": rebar_mat,
                "bar_size_top": str(rec.get("BarSizeTop", "") or "").strip() or None,
                "bar_size_bot": str(rec.get("BarSizeBot", "") or "").strip() or None,
            }
            entry.update(_tie_data(rec))
            beam_reinf[name] = entry

        # ── AREA SECTION PROPERTY DESIGN PARAMETERS ──────────────────
        area_rebar_mat: dict[str, Optional[str]] = {}
        for rec in self._raw_tables.get("AREA SECTION PROPERTY DESIGN PARAMETERS", []):
            name = str(rec.get("Section", "")).strip()
            if not name:
                continue
            rm = str(rec.get("RebarMat", "") or "").strip() or None
            if rm == "None":
                rm = None
            area_rebar_mat[name] = rm

        return column_reinf, beam_reinf, area_rebar_mat, rebar_diameters

    def _get_sections_with_material_properties(self) -> dict[str, Section]:
        """Combine section geometry from FRAME SECTION PROPERTIES with material data."""
        # Parse SAP2000 reinforcement tables (column/beam rebar material +
        # bar sizes, area-section rebar material, and rebar-size diameters).
        column_reinf, beam_reinf, area_rebar_mat, rebar_diameters = self._get_reinf_tables()
        from ..model.sap_data import (
            SHAPE_NAMES,
            AngleSection,
            BoxSection,
            ChannelSection,
            CircularSection,
            ConcreteCircularSection,
            DoubleAngleSection,
            GeneralSection,
            ISection,
            PipeSection,
            RectangularSection,
            SDSection,
            ShellSection,
            TeeSection,
        )

        sections = {}
        recomputed: list[str] = []
        for sec in self._raw_tables.get("FRAME SECTION PROPERTIES 01 - GENERAL", []):
            name = sec.get("SectionName", "Unknown")
            shape: str = sec.get("Shape", "Unknown")
            mat_name = sec.get("Material", "Unknown")

            # Common derived properties (explicit CSI columns; a *missing*
            # column reads as 0.0 — the P59 fallback below recomputes them
            # from the shape dimensions for a dimension-only section).
            common = {
                "name": name,
                "shape": shape,
                "material": mat_name,
                "A": float(sec.get("Area", 0)),
                "I33": float(sec.get("I33", 0)),
                "I22": float(sec.get("I22", 0)),
                "J": float(sec.get("TorsConst", 0)),
                "S33": _read_section_modulus(sec, ("S33Top", "S33Bot"), "S33"),
                "S22": _read_section_modulus(sec, ("S22Left", "S22Right"), "S22"),
                "Z33": sec.get("Z33", None),
                "Z22": sec.get("Z22", None),
                # AS2/AS3 go through ``_to_float`` so a quoted empty cell reads
                # as unavailable (``None`` → the ``shear_areas()`` closed-form
                # fallback), while an explicit zero is preserved verbatim.
                "AS2": self._to_float(sec.get("AS2")),
                "AS3": self._to_float(sec.get("AS3")),
            }
            for _mod in ("S33", "S22", "Z33", "Z22", "AS2", "AS3"):
                if common[_mod] is not None:
                    common[_mod] = float(common[_mod])

            # Stiffness / mass / weight modifiers from FRAME SECTION PROPERTIES
            # 01 - GENERAL (default = 1.0 meaning no modification).  AMod/JMod/
            # I2Mod/I3Mod scale the elastic section; A2Mod/A3Mod (the shear-area
            # modifiers) scale the shear areas of the shear-deformable
            # ``ElasticTimoshenkoBeam`` element (the Euler–Bernoulli
            # ``elasticBeamColumn`` / PyNite 12-DOF frame ignore them).  MMod
            # scales the member mass (modal) and WMod the member self-weight
            # (dead load), applied by the builders.
            modifiers = {}
            for mk in ("AMod", "A2Mod", "A3Mod", "JMod", "I2Mod", "I3Mod", "MMod", "WMod"):
                mv = sec.get(mk)
                if mv is not None:
                    with contextlib.suppress(ValueError, TypeError):
                        modifiers[mk] = float(mv)
            common["modifiers"] = modifiers

            # Section centroid offset + shear-centre eccentricity, in the
            # section's local 2 / 3 directions (SAP2000 ``CGOffset2`` /
            # ``CGOffset3`` / ``EccV2`` / ``EccV3``).  Zero for
            # doubly-symmetric shapes; non-zero for channel / angle / tee.
            # Used to place the true centroid / shear centre for cardinal
            # points 10 and 11.
            for _key, _col in (
                ("cg_offset_2", "CGOffset2"),
                ("cg_offset_3", "CGOffset3"),
                ("ecc_v2", "EccV2"),
                ("ecc_v3", "EccV3"),
            ):
                _val = self._to_float(sec.get(_col))
                common[_key] = _val if _val is not None else 0.0

            # Shape‑specific dimensions (SAP2000 t3 = depth, t2 = width)
            t3 = float(sec.get("t3", 0))
            t2 = float(sec.get("t2", 0))
            tw_val = float(sec.get("tw", 0))
            tf_val = float(sec.get("tf", 0))

            sec_data: Section

            # Unified dispatch via SHAPE_NAMES (single source of truth for
            # the SAP2000/ETABS shape-name -> canonical-id mapping, §4.4).
            # The concrete-vs-steel discriminator stays shape-string based
            # ("Concrete Rectangular" / "Concrete Circular" / "Concrete Circle").
            canonical = SHAPE_NAMES.get(shape)

            # ── P59 fallback: dimension-only parametric sections ──────
            # A hand-edited / ETABS-style ``.s2k`` row may carry only
            # ``Shape``/``t3``/``t2`` and omit any of the derived-property
            # columns (``Area``/``I33``/``I22``/``TorsConst``/``S33``/``S22``/
            # ``Z33``/``Z22``), so the explicit reads above default to
            # 0.0 (zero stiffness and zero self-weight).  Recompute the
            # derived properties from the dimensions and warn once.  A
            # recomputed value fills only the property whose source column is
            # absent, so an explicit value — including an intentional all-zero
            # and the S33/S22/Z33/Z22 section moduli — is preserved; a
            # dimension-only row (every column absent) receives every
            # recomputed property.  An absent elastic modulus (``S33``/``S22``)
            # is then re-derived from the resolved inertia on the symmetric
            # axes (see the loop below).  A non-parametric shape (``General``,
            # ``SD``) is left as read.
            if canonical in _PARAMETRIC_FALLBACK_SHAPES:
                # Compute the dimension-derived properties once; they fill only
                # the columns that are *absent* below, and a nonzero S33/S22 in
                # them marks the symmetric axes where 2·I/t holds.
                computed = _recompute_section_props(canonical, t3, t2, tw_val, tf_val, sec)
                if any(_col not in sec for _col in _RECOMPUTED_KEY_SOURCE_COLUMN.values()):
                    for _key, _col in _RECOMPUTED_KEY_SOURCE_COLUMN.items():
                        if _col not in sec and _key in computed:
                            common[_key] = computed[_key]
                    recomputed.append(name)
                # On the symmetric axes the elastic moduli are S33 = 2·I33/t3 and
                # S22 = 2·I22/t2.  Derive an absent modulus from the *resolved*
                # inertia (the explicit value when supplied, else the one just
                # recomputed) so a partial row that supplies I33 but omits S33
                # keeps them consistent, rather than falling back to the
                # dimension-derived inertia.  This runs independently of whether
                # any fallback column was missing: a fully-mapped row (all six
                # mapped columns present) that omits both modulus pairs still
                # gets its S33/S22 derived.  A circular section (``C`` / ``CHS``)
                # has a single diameter ``t3`` for both axes, so its weak-axis
                # modulus uses ``t3`` (not ``t2``, which is absent / meaningless
                # for a circle); every other parametric shape keeps ``t2`` for the
                # weak axis.  Asymmetric axes (extreme fibre not at t3/2 / t2/2)
                # are never invented: ``_recompute_section_props`` returns 0.0 for
                # them (and for an invalid dimension set), so a nonzero recomputed
                # modulus marks the axes where the relationship holds.
                weak_dim = t3 if canonical in ("C", "CHS") else t2
                for _mod, _inertia, _dim in (("S33", "I33", t3), ("S22", "I22", weak_dim)):
                    if common[_mod] is None and computed.get(_mod, 0.0) != 0.0 and _dim > 0.0:
                        common[_mod] = 2.0 * common[_inertia] / _dim

            if shape == "Shell":
                sec_data = ShellSection(**common, thickness=float(sec.get("thickness", 0)))
            elif canonical == "I":
                sec_data = ISection(**common, depth=t3, bf=t2, tf=tf_val, tw=tw_val)
            elif canonical == "CH":
                sec_data = ChannelSection(**common, depth=t3, bf=t2, tf=tf_val, tw=tw_val)
            elif canonical == "A":
                sec_data = AngleSection(**common, depth=t3, bf=t2, tf=tf_val, tw=tw_val)
            elif canonical == "AA":
                sec_data = DoubleAngleSection(
                    **common,
                    depth=t3,
                    bf=t2,
                    tf=tf_val,
                    tw=tw_val,
                    dis=float(sec.get("DIS", 0)),
                )
            elif canonical == "T":
                sec_data = TeeSection(**common, depth=t3, bf=t2, tf=tf_val, tw=tw_val)
            elif canonical == "CHS":
                sec_data = PipeSection(**common, od=t3, t=tw_val)
            elif canonical == "RHS":
                sec_data = BoxSection(**common, depth=t3, bf=t2, tf=tf_val, tw=tw_val)
            elif canonical == "R" and shape != "Concrete Rectangular":
                sec_data = RectangularSection(**common, depth=t3, bf=t2)
            elif canonical == "R":
                _reinf = column_reinf.get(name) or beam_reinf.get(name) or {}
                _bar_id = (
                    _reinf.get("bar_size_along3")
                    or _reinf.get("bar_size_top")
                    or _reinf.get("bar_size_bot")
                )
                _bar_dia = rebar_diameters.get(_bar_id) if _bar_id else None
                _top_dia = float(sec.get("topBarDia", 0))
                _bot_dia = float(sec.get("botBarDia", 0))
                if (not _top_dia or _top_dia <= 0) and _bar_dia:
                    _top_dia = _bar_dia
                if (not _bot_dia or _bot_dia <= 0) and _bar_dia:
                    _bot_dia = _bar_dia
                # Tie data from the column/beam tables feeds Mander
                # confinement when present (all values are model units).
                sec_data = ConcreteRectangularSection(
                    **common,
                    depth=t3,
                    bf=t2,
                    cover=float(sec.get("cover", 0)),
                    top_bars=int(sec.get("topBars", 0)),
                    bot_bars=int(sec.get("botBars", 0)),
                    top_bar_dia=_top_dia,
                    bot_bar_dia=_bot_dia,
                    rebar_material=_reinf.get("rebar_mat"),
                    tie_diameter=_reinf.get("tie_diameter"),
                    tie_spacing=_reinf.get("tie_spacing"),
                    tie_rebar_mat=_reinf.get("tie_rebar_mat"),
                )
            elif canonical == "C":
                if shape in ("Concrete Circular", "Concrete Circle"):
                    _reinf = column_reinf.get(name) or beam_reinf.get(name) or {}
                    _bar_id = (
                        _reinf.get("bar_size_along3")
                        or _reinf.get("bar_size_along2")
                        or _reinf.get("bar_size_top")
                    )
                    _bar_dia = rebar_diameters.get(_bar_id) if _bar_id else None
                    _dia = float(sec.get("barDia", 0))
                    if (not _dia or _dia <= 0) and _bar_dia:
                        _dia = _bar_dia
                    sec_data = ConcreteCircularSection(
                        **common,
                        diameter=t3,
                        cover=float(sec.get("cover", 0)),
                        bar_count=int(sec.get("barCount", 0)),
                        bar_dia=_dia,
                        rebar_material=_reinf.get("rebar_mat"),
                        tie_diameter=_reinf.get("tie_diameter"),
                        tie_spacing=_reinf.get("tie_spacing"),
                        tie_rebar_mat=_reinf.get("tie_rebar_mat"),
                    )
                else:
                    sec_data = CircularSection(**common, diameter=t3)
            elif canonical == "SD":
                sec_data = SDSection(**common)
            else:
                sec_data = GeneralSection(**common)

            sections[name] = sec_data

        # ── Post-processing: promote RC sections for fiber analysis ──────
        # SAP2000 often uses shape="Rectangular" for RC beams/columns
        # (not "Concrete Rectangular").  Detect these from the material
        # type and promote to ConcreteRectangularSection so that
        # to_fiber_patches() produces RC patches (confined core +
        # unconfined cover + rebar layers) with sensible defaults.
        # Build a lookup of material names -> type from MATERIAL PROPERTIES
        # 01 - GENERAL table (which has the Type column for each material).
        _mat_types: dict[str, str] = {}
        for rec in self._raw_tables.get("MATERIAL PROPERTIES 01 - GENERAL", []):
            mn = str(rec.get("Material", ""))
            mt = str(rec.get("Type", ""))
            if mn:
                _mat_types[mn] = mt

        # Hoist model units lookup outside the loop
        _model_units = self.get_model_units()
        from ..utils import length_scale_factor

        for sec_name, sec in list(sections.items()):
            if not isinstance(sec, RectangularSection):
                continue
            # Skip sections that are already ConcreteRectangularSection subclasses
            if isinstance(sec, ConcreteRectangularSection):
                continue
            mat_type = _mat_types.get(sec.material, "").lower()
            # Accept any material type containing "concrete"
            if "concrete" not in mat_type:
                continue
            # Sensible defaults for RC sections: 40 mm cover, 20 mm bars.
            # Convert default values from metre-based to model length units.
            lf_scale = length_scale_factor(_model_units)
            cover_val = 0.04 * lf_scale
            bar_dia_val = 0.020 * lf_scale
            # Target reinforcement ratio 0.01 (1 %) of gross area
            bar_area = math.pi * (bar_dia_val / 2.0) ** 2
            n_bars = max(4, int(sec.A * 0.01 / bar_area)) if bar_area > 0 else 4
            # Wire in SAP2000 rebar material/size for this section when
            # the concrete-column / concrete-beam table has an entry
            # (e.g. promoted "Rectangular" sections that also appear in
            # the 02 - CONCRETE COLUMN table).
            _reinf = column_reinf.get(sec_name) or beam_reinf.get(sec_name) or {}
            _bar_id = (
                _reinf.get("bar_size_along3")
                or _reinf.get("bar_size_top")
                or _reinf.get("bar_size_bot")
            )
            _bar_dia = rebar_diameters.get(_bar_id) if _bar_id else None
            sections[sec_name] = ConcreteRectangularSection(
                name=sec.name,
                shape=sec.shape,
                material=sec.material,
                A=sec.A,
                I33=sec.I33,
                I22=sec.I22,
                J=sec.J,
                S33=sec.S33,
                S22=sec.S22,
                Z33=sec.Z33,
                Z22=sec.Z22,
                AS2=sec.AS2,
                AS3=sec.AS3,
                modifiers=sec.modifiers,
                depth=sec.depth,
                bf=sec.bf,
                cover=cover_val,
                top_bars=n_bars,
                bot_bars=n_bars,
                top_bar_dia=_bar_dia or bar_dia_val,
                bot_bar_dia=_bar_dia or bar_dia_val,
                rebar_material=_reinf.get("rebar_mat"),
                tie_diameter=_reinf.get("tie_diameter"),
                tie_spacing=_reinf.get("tie_spacing"),
                tie_rebar_mat=_reinf.get("tie_rebar_mat"),
            )

        # ── AREA SECTION PROPERTIES (shell sections not in frame table) ──
        for sec in self._raw_tables.get("AREA SECTION PROPERTIES", []):
            name = sec.get("Section", "Unknown")
            if name in sections:
                continue  # already defined via frame section properties
            mat_name = sec.get("Material", "Unknown")
            thickness = float(sec.get("Thickness", 0))
            # Normalise the CSI ``Type`` column to the canonical ``shell_type``
            # string: keep ``None`` (missing) and empty strings, otherwise
            # coerce to ``str`` and strip surrounding whitespace.
            raw_type = sec.get("Type")
            shell_type = None if raw_type is None else str(raw_type).strip()
            # Bending thickness (``BendThick``) — distinct from the membrane
            # thickness when the shell is authored that way (``None`` otherwise).
            bend_thick = self._to_float(sec.get("BendThick"))
            # Drilling DOF flag (``DrillDOF=Yes``) — ``None`` when absent.
            drill_raw = sec.get("DrillDOF")
            drill_dof = None if drill_raw is None or drill_raw == "" else self._to_bool(drill_raw)

            sections[name] = ShellSection(
                name=name,
                shape="Shell",
                material=mat_name,
                A=0.0,
                I33=0.0,
                I22=0.0,
                J=0.0,
                thickness=thickness,
                shell_type=shell_type,
                rebar_material=area_rebar_mat.get(name),
                bend_thick=bend_thick,
                stiffness_modifiers=_read_shell_stiffness_modifiers(sec),
                drill_dof=drill_dof,
            )

        if recomputed:
            preview = ", ".join(str(n) for n in recomputed[:5]) + (
                "…" if len(recomputed) > 5 else ""
            )
            warnings.warn(
                f"Recomputed section properties for {len(recomputed)} dimension-only "
                f"section(s) — {preview} — from their shape dimensions.",
                UserWarning,
                stacklevel=2,
            )

        return sections

    def _get_groups(self) -> dict[str, Group]:
        groups = {}
        # Definitions
        defs = self._raw_tables.get("GROUPS 1 - DEFINITIONS", [])
        for g in defs:
            name = g.get("GroupName", "")
            if name:
                groups[name] = Group(name=name, color=g.get("Color"))
        # Assignments (simplified – you can expand)
        assigns = self._raw_tables.get("GROUPS 2 - ASSIGNMENTS", [])
        for a in assigns:
            gname = a.get("GroupName", "")
            if gname in groups:
                obj_type = a.get("ObjectType", "")
                obj_label = str(a.get("ObjectLabel", ""))
                if obj_type and obj_label:
                    groups[gname].objects.append(f"{obj_type}:{obj_label}")
        return groups

    def get_load_cases(self) -> dict[str, LoadCase]:
        """Build load cases from LOAD CASE DEFINITIONS and CASE-* tables."""
        loadcases: dict[str, LoadCase] = {}

        # ── 1. Parse LOAD CASE DEFINITIONS ──
        for rec in self._raw_tables.get("LOAD CASE DEFINITIONS", []):
            cname = rec.get("Case", "")
            if not cname:
                continue
            loadcases[cname] = LoadCase(
                case_name=cname,
                case_type=rec.get("Type", ""),
                design_type_option=rec.get("DesTypeOpt", "Prog Det"),
                design_type=rec.get("DesignType", ""),
                design_action_option=rec.get("DesActOpt", "Prog Det"),
                design_action=rec.get("DesignAct", ""),
                initial_condition=rec.get("InitialCond", "Zero"),
                modal_case=rec.get("ModalCase", ""),
                run_case=rec.get("RunCase", False) in (True, "True", "Yes", 1),
            )

        # ── 2. Parse CASE - RESPONSE SPECTRUM tables ──
        rs_general: dict[str, dict] = {}
        for rec in self._raw_tables.get("CASE - RESPONSE SPECTRUM 1 - GENERAL", []):
            cname = rec.get("Case", "")
            if cname:
                rs_general[cname] = {k: v for k, v in rec.items() if k != "Case"}

        rs_loads: dict[str, list] = {}
        for rec in self._raw_tables.get("CASE - RESPONSE SPECTRUM 2 - LOAD ASSIGNMENTS", []):
            cname = rec.get("Case", "")
            if cname:
                rs_loads.setdefault(cname, []).append({k: v for k, v in rec.items() if k != "Case"})

        # Merge response spectrum data into load cases
        for cname, general in rs_general.items():
            if cname not in loadcases:
                continue
            entry = dict(general)
            if cname in rs_loads:
                entry["LoadAssignments"] = rs_loads[cname]
            loadcases[cname].case_data["CASE - RESPONSE SPECTRUM"] = entry

        # ── 3. Parse all remaining CASE-* tables (MODAL, STATIC, etc.) ──
        handled_prefixes = ("CASE - RESPONSE SPECTRUM",)
        for table_name in self._raw_tables:
            if not table_name.startswith("CASE -"):
                continue
            # Skip tables already handled above
            if any(table_name.startswith(p) for p in handled_prefixes):
                continue
            for rec in self._raw_tables[table_name]:
                cname = rec.get("Case", "")
                if cname in loadcases:
                    # Store under the full table name, skipping the Case key
                    loadcases[cname].case_data[table_name] = {
                        k: v for k, v in rec.items() if k != "Case"
                    }

        return loadcases

    def _get_load_combinations(self, load_cases: dict[str, LoadCase]) -> dict[str, LoadCombination]:
        """Build load combinations from the COMBINATION DEFINITIONS table.

        SAP2000 writes one row per case/factor assignment, with only the first
        row of each combination carrying ``ComboType`` and the design-type
        columns::

            ComboName=COMB1  ComboType="Linear Add"  ...  CaseName=DEAD  ScaleFactor=1.3
            ComboName=COMB1                               CaseName=LIVE  ScaleFactor=1.6

        Rows are grouped by ``ComboName`` and accumulated in file order into
        :attr:`LoadCombination.entries` — order and repeats are preserved
        (SAP2000 permits the same case or combination to appear more than
        once).  Design-type overrides (``SteelDesign`` / ``ConcDesign`` /
        ``AlumDesign`` / ``ColdDesign``) are read from the first row, and only
        when set — an unset column parses as ``None`` and is omitted.

        Because the table carries no reference-type flag, each entry's
        ``kind`` is classified after parsing by resolving its name against the
        combination names and *load_cases* (SAP2000 guarantees names are
        unique across both): ``"combo"``, ``"case"``, or ``"unknown"`` for a
        dangling reference.

        Args:
            load_cases: Parsed load cases, used to classify references.

        Returns:
            Mapping of combination name to :class:`LoadCombination`.  Empty
            when the model has no ``COMBINATION DEFINITIONS`` table.
        """
        combinations: dict[str, LoadCombination] = {}
        raw = self._raw_tables.get("COMBINATION DEFINITIONS", [])
        if not raw:
            return combinations

        # Group rows by ComboName (first-seen order preserved).
        groups: dict[str, list[dict[str, Any]]] = {}
        for rec in raw:
            key = rec.get("ComboName", "")
            if not key:
                continue
            groups.setdefault(str(key), []).append(rec)

        design_columns = ("SteelDesign", "ConcDesign", "AlumDesign", "ColdDesign")
        for name, rows in groups.items():
            first = rows[0]
            combo = LoadCombination(
                name=name,
                combo_type=str(first.get("ComboType", "")),
            )
            for rec in rows:
                case = rec.get("CaseName", "")
                if not case:
                    continue
                mode = rec.get("Mode")
                combo.entries.append(
                    LoadCombinationEntry(
                        name=str(case),
                        factor=float(rec.get("ScaleFactor", 0.0)),
                        mode=int(mode) if isinstance(mode, (int, float)) else None,
                    )
                )
            for column in design_columns:
                value = first.get(column)
                if value is not None:
                    combo.design[column] = str(value)
            combinations[name] = combo

        # Classify references by name resolution.
        classify_combination_refs(combinations, load_cases)

        return combinations

    @staticmethod
    def _is_intentionally_ignored(table_name: str) -> bool:
        """Whether *table_name* is registered as deliberately not read.

        Consults :mod:`fea_toolkit.io.table_registry` so a family member the
        toolkit skips on purpose (e.g. ``AUTO WAVE 3 - ...``) is not reported
        as an oversight, while a genuinely new variant is.
        """
        from .table_registry import classify

        return classify(table_name) == "ignored"

    def _get_response_spectrum_functions(self) -> dict[str, ResponseSpectrumFunction]:
        """Parse ``FUNCTION - RESPONSE SPECTRUM - *`` tables into named spectra.

        SAP2000 writes one row per ``(function, period)`` pair, with ``FuncDamp``
        only on the first row of each function.  Rows are grouped by ``Name`` and
        kept in file order (periods ascend in SAP's output).

        Returns:
            ``{function name: ResponseSpectrumFunction}``.
        """
        periods: dict[str, list[float]] = {}
        accels: dict[str, list[float]] = {}
        damping: dict[str, float] = {}
        for table_name, records in self._raw_tables.items():
            if not table_name.startswith("FUNCTION - RESPONSE SPECTRUM - "):
                continue
            for rec in records:
                name = rec.get("Name")
                if not name:
                    continue
                name = str(name)
                period_raw = rec.get("Period")
                accel_raw = rec.get("Accel")
                if period_raw is None or accel_raw is None:
                    continue
                try:
                    period = float(period_raw)
                    accel = float(accel_raw)
                except (TypeError, ValueError):
                    continue
                periods.setdefault(name, []).append(period)
                accels.setdefault(name, []).append(accel)
                if "FuncDamp" in rec:
                    func_damp = rec["FuncDamp"]
                    if func_damp is None or func_damp == "":
                        # None / empty cell -> the documented default damping.
                        damping[name] = 0.05
                    else:
                        try:
                            damping[name] = float(func_damp)
                        except (TypeError, ValueError) as exc:
                            raise ValueError(
                                f"invalid FuncDamp {func_damp!r} for response "
                                f"spectrum function {name!r}"
                            ) from exc

        return {
            name: ResponseSpectrumFunction(
                name=name,
                periods=periods[name],
                accels=accels[name],
                damping=damping.get(name, 0.05),
            )
            for name in periods
        }

    def _get_load_patterns(self) -> dict[str, LoadPattern]:
        patterns = {}
        for rec in self._raw_tables.get("LOAD PATTERN DEFINITIONS", []):
            name = rec.get("LoadPat", "")
            if name:
                patterns[name] = LoadPattern(
                    name=str(name),
                    pattern_type=rec.get("DesignType", ""),
                    self_weight_factor=rec.get("SelfWtMult", 0),
                )
        # Augment with data from AUTO* tables (e.g. AUTO SEISMIC, AUTO WIND).
        # Only members carrying a ``LoadPat`` column act as load-pattern
        # generators; the rest (e.g. ``AUTO WAVE 3 - ...``) are skipped — but
        # never silently: an AUTO table without a ``LoadPat`` column that is
        # not registered as deliberately ignored is logged, so a new variant
        # cannot disappear without trace.
        for table_name, records in self._raw_tables.items():
            if not table_name.startswith(self._AUTO_PREFIX):
                continue
            if not records or "LoadPat" not in records[0]:
                if not self._is_intentionally_ignored(table_name):
                    logging.warning(
                        "AUTO table %r has no LoadPat column and is not "
                        "registered as deliberately ignored — not parsed.",
                        table_name,
                    )
                continue
            for rec in records:
                lp_name = rec.get("LoadPat", "")
                if lp_name in patterns:
                    # Store the whole record under the full table name
                    patterns[lp_name].auto_data[table_name] = dict(rec)
        return patterns

    def _get_mass_sources(self) -> dict[str, MassSource]:
        """Parse MASS SOURCE table — each row defines one MassSource entry.

        Two table formats are supported:

        1. **Modern** (``MASS SOURCE``) — grouped by MassSource name, each
           row has Elements/Masses/Loads flags and LoadPat + Multiplier pairs.
           Multipliers for the same LoadPat within a group are summed.

        2. **Legacy** (``MASSES 1 - MASS SOURCE``) — simple ``MassFrom``
           field with value ``'Elements'``, ``'Masses'``, or ``'Loads'``.
           This is converted to a default ``MSSSRC1`` entry.
        """
        mass_sources: dict[str, MassSource] = {}

        # --- Legacy format: "MASSES 1 - MASS SOURCE" ---
        legacy = self._raw_tables.get("MASSES 1 - MASS SOURCE", [])
        if legacy:
            ms = MassSource(name="MSSSRC1", is_default=True)
            for rec in legacy:
                val = str(rec.get("MassFrom", ""))
                if val.lower() == "elements":
                    ms.elements = True
                elif val.lower() == "masses":
                    ms.masses = True
                elif val.lower() == "loads":
                    ms.loads = True
            mass_sources["MSSSRC1"] = ms
            return mass_sources

        # --- Modern format: "MASS SOURCE" ---
        raw = self._raw_tables.get("MASS SOURCE", [])
        if not raw:
            return mass_sources

        # Group rows by MassSource name
        groups: dict[str, list] = {}
        for rec in raw:
            key = rec.get("MassSource", "")
            if not key:
                continue
            groups.setdefault(key, []).append(rec)

        for name, rows in groups.items():
            first = rows[0]
            ms = MassSource(
                name=str(name),
                elements=self._to_bool(first.get("Elements", False)),
                masses=self._to_bool(first.get("Masses", False)),
                loads=self._to_bool(first.get("Loads", False)),
                is_default=self._to_bool(first.get("IsDefault", False)),
            )
            # Collect all LoadPat + Multiplier pairs — same LoadPat
            # appearing on multiple rows has its multipliers summed.
            load_pat = {}
            for rec in rows:
                lp = rec.get("LoadPat", "")
                mult = float(rec.get("Multiplier", 0))
                if lp:
                    load_pat[lp] = load_pat.get(lp, 0.0) + mult
            ms.load_pattern = load_pat
            mass_sources[name] = ms

        return mass_sources

    def _get_added_masses(
        self,
    ) -> tuple[
        dict[str, float],
        dict[str, tuple[float, float, float]],
        dict[str, str],
    ]:
        """Parse ``JOINT ADDED MASS ASSIGNMENTS`` into translational and rotational mass.

        Each row assigns a translational mass per direction (``Mass1``/``Mass2``/
        ``Mass3``) and a rotational mass moment of inertia about each axis
        (``MMI1``/``MMI2``/``MMI3``) to one joint; SAP2000 allows several rows
        per joint, so the values are summed.  A missing moment column reads as
        zero.

        Translational mass is collapsed to a single isotropic scalar (``Mass1``,
        matching the ``{node_id: mass}`` convention and the builder's
        ``ops.mass(tag, m, m, m, 0, 0, 0)``); a warning is emitted when the
        three directional masses differ.  Rotational mass moments of inertia are
        accumulated **separately by coordinate system**.  A ``Global``
        assignment sums into the sparse per-node ``(I1, I2, I3)``
        ``added_rotational_masses`` triple, while a non-``Global`` assignment
        is recorded in ``added_rotational_mass_coord_sys`` and excluded from
        ``added_rotational_masses`` — so the builder can warn-and-drop it
        without discarding a ``Global`` contribution on the same joint.
        ``added_rotational_masses`` is consumed behind the opt-in
        ``config["rotational_mass"]`` flag and the MASS SOURCE ``Masses``
        selection (see the mass-model roadmap, Milestone 2).

        Returns:
            ``(added_masses, added_rotational_masses,
            added_rotational_mass_coord_sys)`` — translational mass in model
            mass units, mass moments of inertia in model mass·length² units,
            and the sparse non-``Global`` coordinate-system map.
        """
        added_masses: dict[str, float] = {}
        global_rot_acc: dict[str, list[float]] = {}
        non_global_rot: dict[str, str] = {}
        for rec in self._raw_tables.get("JOINT ADDED MASS ASSIGNMENTS", []):
            nid = str(rec.get("Joint", ""))
            if not nid:
                continue
            m1 = self._to_float(rec.get("Mass1", 0.0)) or 0.0
            m2 = self._to_float(rec.get("Mass2", 0.0)) or 0.0
            m3 = self._to_float(rec.get("Mass3", 0.0)) or 0.0
            mmi1 = self._to_float(rec.get("MMI1", 0.0)) or 0.0
            mmi2 = self._to_float(rec.get("MMI2", 0.0)) or 0.0
            mmi3 = self._to_float(rec.get("MMI3", 0.0)) or 0.0
            if abs(m1 - m2) > 1e-12 or abs(m1 - m3) > 1e-12 or abs(m2 - m3) > 1e-12:
                logging.warning(
                    "JOINT ADDED MASS ASSIGNMENTS: joint %r has differing "
                    "directional masses (%g, %g, %g); using Mass1",
                    nid,
                    m1,
                    m2,
                    m3,
                )
            added_masses[nid] = added_masses.get(nid, 0.0) + m1
            if mmi1 != 0.0 or mmi2 != 0.0 or mmi3 != 0.0:
                coord_sys = str(rec.get("CoordSys", "")).strip()
                if coord_sys.upper() != "GLOBAL":
                    # A non-Global assignment cannot be represented faithfully
                    # (OpenSees ``mass`` is diagonal-only); record it separately
                    # so the builder can warn-and-drop it without discarding a
                    # Global contribution on the same joint.
                    non_global_rot[nid] = coord_sys
                else:
                    acc = global_rot_acc.setdefault(nid, [0.0, 0.0, 0.0])
                    acc[0] += mmi1
                    acc[1] += mmi2
                    acc[2] += mmi3
        added_rotational_masses = {
            nid: (v[0], v[1], v[2]) for nid, v in global_rot_acc.items() if any(x != 0.0 for x in v)
        }
        added_rotational_mass_coord_sys = dict(non_global_rot)
        return added_masses, added_rotational_masses, added_rotational_mass_coord_sys

    @staticmethod
    def _to_bool(val) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.lower() in ("yes", "true", "1")
        return bool(val)

    def _get_joint_loads(self) -> list[JointLoad]:
        loads = []
        for rec in self._raw_tables.get("JOINT LOADS - FORCE", []):
            loads.append(
                JointLoad(
                    pattern=rec.get("LoadPat", ""),
                    node_id=str(rec.get("Joint", "")),
                    # node_tag = self.model.nodes[node_id].tag,
                    fx=float(rec.get("F1", 0.0)),
                    fy=float(rec.get("F2", 0.0)),
                    fz=float(rec.get("F3", 0.0)),
                    mx=float(rec.get("M1", 0.0)),
                    my=float(rec.get("M2", 0.0)),
                    mz=float(rec.get("M3", 0.0)),
                )
            )
        return loads

    def _get_frame_point_loads(self) -> list[FramePointLoad]:
        """Parse the ``FRAME LOADS - POINT`` table (concentrated loads on frames).

        A point load is a single scalar at one position along a frame, resolved
        in a direction exactly like ``FRAME LOADS - DISTRIBUTED``: ``Type``
        (Force/Moment), ``Dir`` (X/Y/Z/Gravity, or a numeric local 1/2/3) and
        ``RelDist``.  The value column is read defensively — the CSI export
        names it ``F`` (the point-load sibling of ``FOverLA``/``FOverLB``), but
        ``Value`` / ``P`` / ``M`` / ``Force`` / ``Moment`` are accepted too so a
        slightly different export still parses; a row with no recognised value
        column logs a warning instead of silently reading 0.0.
        """
        loads = []
        for rec in self._raw_tables.get("FRAME LOADS - POINT", []):
            direction = _normalise_frame_dir(rec.get("Dir", "Gravity"))
            value = 0.0
            value_key = None
            # Moment rows carry their value in a moment column (``M`` /
            # ``Moment``) and force rows in a force column (``F`` / ``Value`` /
            # ``P`` / ``Force``); prefer the columns matching the row's Type so
            # a force value is never read from a same-named moment column.
            load_type = str(rec.get("Type", "Force") or "Force").strip()
            if load_type.lower() == "moment":
                candidates = ("M", "Moment", "F", "Value", "P", "Force")
            else:
                candidates = ("F", "Value", "P", "Force", "M", "Moment")
            for key in candidates:
                raw = rec.get(key)
                if raw is not None and str(raw).strip() != "":
                    value = float(raw)
                    value_key = key
                    break
            if value_key is None:
                logging.warning(
                    "FRAME LOADS - POINT row for frame %r has no recognised "
                    "value column (expected one of F / Value / P / M / Force / "
                    "Moment); using 0.0.",
                    rec.get("Frame", ""),
                )
            loads.append(
                FramePointLoad(
                    pattern=str(rec.get("LoadPat", "")),
                    frame_id=str(rec.get("Frame", "")),
                    direction=direction,
                    load_type=str(rec.get("Type", "Force")),
                    value=value,
                    rdist=float(rec.get("RelDist", 0.0)),
                    dist=float(rec.get("AbsDist", 0.0)),
                    coord_sys=rec.get("CoordSys", "GLOBAL"),
                )
            )
        return loads

    def _get_frame_distributed_loads(self) -> list[FrameDistributedLoad]:
        loads = []
        # Standard distributed loads
        for rec in self._raw_tables.get("FRAME LOADS - DISTRIBUTED", []):
            shape = "Uniform"
            val_a = rec.get("FOverLA", 0.0)
            val_b = rec.get("FOverLB", 0.0)
            if val_a != val_b:
                shape = (
                    "Linear"
                    if (rec.get("RelDistA", 0.0) == 0.0 and rec.get("RelDistB", 0.0) == 1.0)
                    else "Trapezoidal"
                )
            loads.append(
                FrameDistributedLoad(
                    pattern=rec.get("LoadPat", ""),
                    frame_id=str(rec.get("Frame", "")),
                    direction=_normalise_frame_dir(rec.get("Dir", "Gravity")),
                    load_type=rec.get("Type", "Force"),
                    shape=shape,
                    val_a=float(val_a),
                    val_b=float(val_b),
                    rdist_a=float(rec.get("RelDistA", 0.0)),
                    rdist_b=float(rec.get("RelDistB", 0.0)),
                    dist_a=float(rec.get("AbsDistA", 0.0)),
                    dist_b=float(rec.get("AbsDistB", 0.0)),
                    coord_sys=rec.get("CoordSys", "GLOBAL"),
                )
            )

        # Open-structure wind loads (local coordinate directions)
        for rec in self._raw_tables.get("FRAME LOADS - OPEN STRUCTURE WIND", []):
            direction = _normalise_frame_dir(rec.get("Dir", 2))
            shape = "Uniform"
            val_a = rec.get("FOverLA", 0.0)
            val_b = rec.get("FOverLB", 0.0)
            if val_a != val_b:
                shape = (
                    "Linear"
                    if (rec.get("RelDistA", 0.0) == 0.0 and rec.get("RelDistB", 0.0) == 1.0)
                    else "Trapezoidal"
                )
            loads.append(
                FrameDistributedLoad(
                    pattern=rec.get("LoadCase", ""),
                    frame_id=str(rec.get("Frame", "")),
                    direction=direction,
                    load_type=rec.get("Type", "Force"),
                    shape=shape,
                    val_a=float(val_a),
                    val_b=float(val_b),
                    rdist_a=float(rec.get("RelDistA", 0.0)),
                    rdist_b=float(rec.get("RelDistB", 0.0)),
                    dist_a=float(rec.get("AbsDistA", 0.0)),
                    dist_b=float(rec.get("AbsDistB", 0.0)),
                    coord_sys="Local",
                )
            )
        return loads

    def _get_frame_gravity_loads(self) -> list[GravityLoad]:
        """Parse FRAME LOADS - GRAVITY table."""
        loads = []
        for rec in self._raw_tables.get("FRAME LOADS - GRAVITY", []):
            loads.append(
                GravityLoad(
                    pattern=str(rec.get("LoadPat", "")),
                    frame_id=str(rec.get("Frame", "")),
                    coord_sys=str(rec.get("CoordSys", "GLOBAL")),
                    multiplier_x=float(rec.get("MultiplierX", 0.0)),
                    multiplier_y=float(rec.get("MultiplierY", 0.0)),
                    multiplier_z=float(rec.get("MultiplierZ", 0.0)),
                )
            )
        return loads


# print('Loaded S2K Parser')
