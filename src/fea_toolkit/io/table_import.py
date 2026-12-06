"""Import (and export) a model as plain tables of nodes, connectivity and loads.

A *table bundle* is a flat, versioned, JSON-native exchange form for a structural
model: a mapping of named tables — ``nodes``, ``frames``, ``areas``, ``materials``,
``sections``, ``restraints``, ``load_patterns``, ``frame_loads``, ``point_loads``,
``joint_loads``, ``area_loads``, ``mass_sources``, ``load_cases``,
``load_combinations``, ``load_combination_entries``, ``groups`` — each a list of
row dicts.  It is the author-facing counterpart to the CSI text parsers: the same
tabular data an engineer already keeps in a spreadsheet, mapped onto a
:class:`~fea_toolkit.model.sap_data.SAPModelData`.

The importer is a thin mapping onto :class:`~fea_toolkit.model.model_builder.ModelBuilder`,
so every id-stability and unit rule the builder enforces applies here too (a
duplicate id raises, tags are allocated per object kind from 1, materials scale
exactly once).  It imports nothing from the ``opensees`` package, so it is safe
inside Rhino 8.

Design rules (see ``docs/model_authoring.md``):

* **Versioned** — a bundle carries :data:`TABLE_IMPORT_SCHEMA_VERSION`; a newer
  payload is rejected rather than silently mis-read.
* **Explicit units** — a bundle declares the model unit system (``units``) and the
  material-authoring convention (``material_units``: ``"si"`` for Pa / N/m³ /
  kg/m³ scaled once, or ``"model"`` for values already in model units).
* **Reference-integrity validated** — a frame referencing an unknown node, or a
  section referencing an unknown material, fails with the offending row named,
  so a typo cannot produce a silently-incomplete model.

Two on-disk forms are recognised:

* **JSON bundle** (``read_model_tables`` / ``write_model_tables``) — the canonical
  round-trippable form.
* **CSV directory** (``read_tables_csv``) — one ``<table>.csv`` file per table,
  read with :mod:`csv` (stdlib, no pandas), with an optional ``manifest.json``
  for ``units`` / ``material_units``.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import warnings
from pathlib import Path
from typing import Any, Optional

from ..model.model_builder import ModelBuilder
from ..model.sap_data import (
    LoadCombination,
    LoadCombinationEntry,
    SAPModelData,
    Section,
    patterns_from_case,
)

__all__ = [
    "TABLE_IMPORT_SCHEMA_VERSION",
    "TABLE_NAMES",
    "build_model_from_tables",
    "model_tables_from_dict",
    "model_tables_to_dict",
    "read_model_tables",
    "read_tables_csv",
    "write_model_tables",
]

#: Version of the table-bundle layout.  Bump on a backward-incompatible change.
TABLE_IMPORT_SCHEMA_VERSION = 1

#: Recognised table names (the keys under ``tables``).
TABLE_NAMES: frozenset[str] = frozenset(
    {
        "nodes",
        "restraints",
        "materials",
        "sections",
        "frames",
        "areas",
        "load_patterns",
        "frame_loads",
        "point_loads",
        "joint_loads",
        "area_loads",
        "mass_sources",
        "load_cases",
        "load_combinations",
        "load_combination_entries",
        "groups",
    }
)


# ── Row access helpers (forgiving of empty/None cells, strict on required) ──


def _rows(tables: dict, name: str) -> list:
    rows = tables.get(name) or []
    if not isinstance(rows, (list, tuple)):
        raise ValueError(f"table {name!r} must be a list of rows")
    return list(rows)


def _require(row: dict, key: str, table: str) -> Any:
    value = row.get(key)
    if value is None or value == "":
        raise ValueError(f"{table}: row {row!r} is missing required column {key!r}")
    return value


def _num(row: dict, key: str, default: float = 0.0) -> float:
    value = row.get(key)
    if value is None or value == "":
        return default
    return float(value)


def _opt_num(row: dict, key: str) -> Optional[float]:
    value = row.get(key)
    if value is None or value == "":
        return None
    return float(value)


def _req_num(row: dict, key: str, table: str) -> float:
    """A required numeric column."""
    return float(_require(row, key, table))


def _txt(row: dict, key: str, default: Optional[str] = None) -> Optional[str]:
    value = row.get(key)
    if value is None or value == "":
        return default
    return str(value)


def _flag(row: dict, key: str, default: bool = False) -> bool:
    value = row.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "on")
    return bool(value)


def _id_list(value: Any) -> list[str]:
    """A list of ids, from a JSON list or a comma/whitespace-separated string."""
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value]
    return [token for token in str(value).replace(",", " ").split() if token]


def _int_list(value: Any) -> list[int]:
    return [int(x) for x in _id_list(value)]


def _factor_map(row: dict, key: str) -> Optional[dict[str, float]]:
    """A ``{name: factor}`` mapping, from a JSON object or ``"k:v,k:v"`` text."""
    value = row.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        return {str(k): float(v) for k, v in value.items()}
    out: dict[str, float] = {}
    for item in str(value).replace(";", ",").split(","):
        token = item.strip()
        if not token:
            continue
        name, _, factor = token.partition(":")
        out[name.strip()] = float(factor.strip())
    return out or None


def _ref(value: str, known: set, table: str, row: dict, key: str, kind: str) -> None:
    if value not in known:
        raise ValueError(f"{table}: row {row!r} references unknown {kind} {value!r} in {key!r}")


def build_model_from_tables(
    tables: dict[str, list[dict]],
    *,
    units: Optional[dict[str, str]] = None,
    material_units: str = "si",
    program: str = "SAP2000",
    apply_material_defaults: bool = True,
) -> SAPModelData:
    """Build a :class:`~fea_toolkit.model.sap_data.SAPModelData` from named tables.

    ``tables`` maps a recognised table name (:data:`TABLE_NAMES`) to a list of
    row dicts; each column is the lowercase name in the table's convention (see
    :func:`read_model_tables` for the bundle form, and the module docstring for
    the per-table columns).  A table may be omitted;
    a row missing a required column, or referencing an id not present earlier
    (a frame's ``node_i``, a section's ``material``, …) raises ``ValueError``
    naming the offending row.

    Load cases and combinations are represented too: a ``load_cases`` row carries
    ``case_name`` / ``case_type`` and an optional ``assignments`` mapping
    (``{pattern: factor}``); a ``load_combinations`` row is ``name`` +
    ``combo_type``, whose references live in the flat ``load_combination_entries``
    table (``combination``, ``ref``, ``factor``, optional ``mode`` / ``magnitude``).
    Entry ``kind`` is resolved on import by
    :func:`~fea_toolkit.model.load_combinations.classify_combination_refs`, exactly
    as the parser does.

    Args:
        tables: ``{table name: [row, ...]}``.
        units: Model unit dict; defaults to SI (``{"F": "N", "L": "m", "T": "C"}``).
        material_units: ``"si"`` (material strengths/moduli/densities in Pa /
            N/m³ / kg/m³, scaled once) or ``"model"`` (already in model units).
        program: Source program tag stored on the model.
        apply_material_defaults: Call ``apply_material_defaults()`` after loading.

    Returns:
        The built ``SAPModelData``.

    Raises:
        ValueError: If a required column is missing, a value cannot be parsed, or
            a reference is dangling.
    """
    if material_units not in ("si", "model"):
        raise ValueError(f"material_units must be 'si' or 'model', got {material_units!r}")
    units = dict(units) if units else {"F": "N", "L": "m", "T": "C"}
    b = ModelBuilder(units=units, program=program)
    _load_geometry(b, tables, material_units)
    _load_loads(b, tables)
    if apply_material_defaults:
        b.model.apply_material_defaults()
    return b.build()


def _load_geometry(b: ModelBuilder, tables: dict, material_units: str) -> None:
    """Nodes, materials, sections, restraints, frames and areas."""
    node_ids: set[str] = set()
    for row in _rows(tables, "nodes"):
        node = b.add_node(
            str(_require(row, "id", "nodes")),
            _req_num(row, "x", "nodes"),
            _req_num(row, "y", "nodes"),
            _req_num(row, "z", "nodes"),
            is_special=_flag(row, "is_special"),
        )
        node_ids.add(node.node_id)

    material_names: set[str] = set()
    for row in _rows(tables, "materials"):
        name = str(_require(row, "name", "materials"))
        b.add_material(
            name,
            str(_require(row, "type", "materials")),
            grade=_txt(row, "grade"),
            E_mod=_num(row, "E_mod"),
            G_mod=_num(row, "G_mod"),
            nu=_num(row, "nu"),
            unit_weight=_num(row, "unit_weight"),
            unit_mass=_num(row, "unit_mass"),
            Fy=_opt_num(row, "Fy"),
            Fu=_opt_num(row, "Fu"),
            Fc=_opt_num(row, "Fc"),
            eFc=_opt_num(row, "eFc"),
            si=(material_units == "si"),
        )
        material_names.add(name)

    section_names: set[str] = set()
    for row in _rows(tables, "sections"):
        name = str(_require(row, "name", "sections"))
        material = str(_require(row, "material", "sections"))
        _ref(material, material_names, "sections", row, "material", "material")
        b.add_section(
            Section(
                name=name,
                shape=str(_txt(row, "shape", "General")),
                material=material,
                A=_num(row, "A"),
                I33=_num(row, "I33"),
                I22=_num(row, "I22"),
                J=_num(row, "J"),
                S33=_opt_num(row, "S33"),
                S22=_opt_num(row, "S22"),
                Z33=_opt_num(row, "Z33"),
                Z22=_opt_num(row, "Z22"),
                AS2=_opt_num(row, "AS2"),
                AS3=_opt_num(row, "AS3"),
            )
        )
        section_names.add(name)

    for row in _rows(tables, "restraints"):
        node = str(_require(row, "node", "restraints"))
        _ref(node, node_ids, "restraints", row, "node", "node")
        b.add_restraint(node, _int_list(_require(row, "dofs", "restraints")))

    for row in _rows(tables, "frames"):
        eid = str(_require(row, "id", "frames"))
        node_i = str(_require(row, "node_i", "frames"))
        node_j = str(_require(row, "node_j", "frames"))
        _ref(node_i, node_ids, "frames", row, "node_i", "node")
        _ref(node_j, node_ids, "frames", row, "node_j", "node")
        section = _txt(row, "section")
        if section is not None:
            _ref(section, section_names, "frames", row, "section", "section")
        b.add_frame(eid, node_i, node_j, section=section, angle=_num(row, "angle"))

    for row in _rows(tables, "areas"):
        aid = str(_require(row, "id", "areas"))
        corners = _id_list(_require(row, "nodes", "areas"))
        for node in corners:
            _ref(node, node_ids, "areas", row, "nodes", "node")
        section = _txt(row, "section")
        if section is not None:
            _ref(section, section_names, "areas", row, "section", "section")
        b.add_area(aid, corners, thickness=_num(row, "thickness"), section=section)


def _load_loads(b: ModelBuilder, tables: dict) -> None:
    """Load patterns, frame/joint loads, mass sources and groups."""
    for row in _rows(tables, "load_patterns"):
        b.add_load_pattern(
            str(_require(row, "name", "load_patterns")),
            str(_require(row, "pattern_type", "load_patterns")),
            self_weight_factor=_num(row, "self_weight_factor"),
        )

    frame_ids = set(b.model.frame_elements)
    pattern_names = set(b.model.load_patterns)
    for row in _rows(tables, "frame_loads"):
        pattern = str(_require(row, "pattern", "frame_loads"))
        frame = str(_require(row, "frame", "frame_loads"))
        _ref(pattern, pattern_names, "frame_loads", row, "pattern", "load pattern")
        _ref(frame, frame_ids, "frame_loads", row, "frame", "frame")
        b.add_distributed_load(
            pattern,
            frame,
            str(_require(row, "direction", "frame_loads")),
            load_type=str(_txt(row, "load_type", "Force")),
            shape=str(_txt(row, "shape", "Uniform")),
            val_a=_num(row, "val_a"),
            val_b=_num(row, "val_b"),
            rdist_a=_num(row, "rdist_a"),
            rdist_b=_num(row, "rdist_b", 1.0),
            dist_a=_num(row, "dist_a"),
            dist_b=_num(row, "dist_b"),
        )

    for row in _rows(tables, "point_loads"):
        pattern = str(_require(row, "pattern", "point_loads"))
        frame = str(_require(row, "frame", "point_loads"))
        _ref(pattern, pattern_names, "point_loads", row, "pattern", "load pattern")
        _ref(frame, frame_ids, "point_loads", row, "frame", "frame")
        b.add_point_load(
            pattern,
            frame,
            str(_require(row, "direction", "point_loads")),
            str(_require(row, "load_type", "point_loads")),
            _req_num(row, "value", "point_loads"),
            _req_num(row, "rdist", "point_loads"),
            _req_num(row, "dist", "point_loads"),
            coord_sys=str(_txt(row, "coord_sys", "GLOBAL")),
        )

    node_ids = set(b.model.nodes)
    for row in _rows(tables, "joint_loads"):
        pattern = str(_require(row, "pattern", "joint_loads"))
        node = str(_require(row, "node", "joint_loads"))
        _ref(pattern, pattern_names, "joint_loads", row, "pattern", "load pattern")
        _ref(node, node_ids, "joint_loads", row, "node", "node")
        b.add_joint_load(
            pattern,
            node,
            fx=_num(row, "fx"),
            fy=_num(row, "fy"),
            fz=_num(row, "fz"),
            mx=_num(row, "mx"),
            my=_num(row, "my"),
            mz=_num(row, "mz"),
        )

    area_ids = set(b.model.area_elements)
    for row in _rows(tables, "area_loads"):
        pattern = str(_require(row, "pattern", "area_loads"))
        area = str(_require(row, "area", "area_loads"))
        _ref(pattern, pattern_names, "area_loads", row, "pattern", "load pattern")
        _ref(area, area_ids, "area_loads", row, "area", "area")
        b.add_area_uniform_load(
            pattern,
            area,
            direction=str(_txt(row, "direction", "Gravity")),
            value=_req_num(row, "value", "area_loads"),
            coord_sys=str(_txt(row, "coord_sys", "GLOBAL")),
            to_frame=_flag(row, "to_frame"),
            distribution=str(_txt(row, "distribution", "TwoWay")),
        )

    for row in _rows(tables, "mass_sources"):
        b.add_mass_source(
            str(_require(row, "name", "mass_sources")),
            elements=_flag(row, "elements"),
            masses=_flag(row, "masses"),
            loads=_flag(row, "loads"),
            is_default=_flag(row, "is_default"),
            load_pattern=_factor_map(row, "load_pattern"),
        )

    for row in _rows(tables, "groups"):
        b.add_group(
            str(_require(row, "name", "groups")),
            color=_txt(row, "color"),
            objects=_id_list(row.get("objects") or []),
        )

    _load_cases_and_combinations(b, tables)


def _load_cases_and_combinations(b: ModelBuilder, tables: dict) -> None:
    """Load cases and load combinations (the reduction layer).

    A case is a row with an optional ``assignments`` mapping (``{pattern:
    factor}``) that becomes its ``CASE - STATIC 1 - LOAD ASSIGNMENTS`` block.  A
    combination is a row (``name`` + ``combo_type``) whose entries live in the
    flat ``load_combination_entries`` table — one row per ``(combination, ref,
    factor, mode, magnitude)`` — so a spreadsheet can edit each line of a
    combination directly.  Entry ``kind`` is not authored: it is resolved by
    :func:`~fea_toolkit.model.load_combinations.classify_combination_refs` after
    loading, exactly as the parser does.
    """
    pattern_names = set(b.model.load_patterns)

    for row in _rows(tables, "load_cases"):
        name = str(_require(row, "case_name", "load_cases"))
        case = b.add_load_case(
            name,
            str(_require(row, "case_type", "load_cases")),
            design_type_option=str(_txt(row, "design_type_option", "")),
            design_type=str(_txt(row, "design_type", "")),
            design_action_option=str(_txt(row, "design_action_option", "")),
            design_action=str(_txt(row, "design_action", "Non-Composite")),
            initial_condition=str(_txt(row, "initial_condition", "Zero")),
            modal_case=str(_txt(row, "modal_case", "")),
            run_case=_flag(row, "run_case"),
        )
        assignments = _factor_map(row, "assignments")
        for pattern in assignments or {}:
            _ref(pattern, pattern_names, "load_cases", row, "assignments", "load pattern")
        if assignments:
            case.case_data["CASE - STATIC 1 - LOAD ASSIGNMENTS"] = [
                {"LoadName": pattern, "LoadSF": factor} for pattern, factor in assignments.items()
            ]

    for row in _rows(tables, "load_combinations"):
        name = str(_require(row, "name", "load_combinations"))
        if name in b.model.load_combinations:
            raise ValueError(f"load_combinations: combination {name!r} already exists")
        b.model.load_combinations[name] = LoadCombination(
            name=name,
            combo_type=str(_txt(row, "combo_type", "Linear Add")),
        )

    case_names = set(b.model.load_cases)
    combo_names = set(b.model.load_combinations)
    for row in _rows(tables, "load_combination_entries"):
        combo_name = str(_require(row, "combination", "load_combination_entries"))
        ref = str(_require(row, "ref", "load_combination_entries"))
        _ref(combo_name, combo_names, "load_combination_entries", row, "combination", "combination")
        _ref(
            ref,
            case_names | combo_names,
            "load_combination_entries",
            row,
            "ref",
            "case or combination",
        )
        mode_value = row.get("mode")
        mode = int(mode_value) if mode_value not in (None, "") else None
        b.model.load_combinations[combo_name].entries.append(
            LoadCombinationEntry(
                name=ref,
                factor=float(_require(row, "factor", "load_combination_entries")),
                mode=mode,
                magnitude=_flag(row, "magnitude"),
            )
        )

    from ..model.load_combinations import classify_combination_refs

    classify_combination_refs(b.model.load_combinations, b.model.load_cases)


def model_tables_from_dict(payload: dict) -> SAPModelData:
    """Build a model from a JSON-native table bundle.

    The bundle is ``{"schema_version": N, "units": {...}, "material_units": ...,
    "tables": {name: [rows]}}`` — the on-disk form :func:`read_model_tables`
    reads.  A missing or newer ``schema_version`` is rejected rather than
    silently mis-read, and an unrecognised table name raises.

    Args:
        payload: The decoded bundle.

    Returns:
        The built ``SAPModelData``.

    Raises:
        ValueError: If the payload is not a mapping, the schema version is
            unsupported, or a table name is unrecognised.
    """
    if not isinstance(payload, dict):
        raise ValueError(f"a table bundle must be a mapping, got {type(payload).__name__}")
    version = payload.get("schema_version")
    if version != TABLE_IMPORT_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported table-bundle schema_version {version!r}; "
            f"expected {TABLE_IMPORT_SCHEMA_VERSION}"
        )
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("a table bundle must carry a 'tables' mapping")
    unknown = sorted(set(tables) - TABLE_NAMES)
    if unknown:
        raise ValueError(f"unknown table(s) {unknown}; recognised: {sorted(TABLE_NAMES)}")
    return build_model_from_tables(
        tables,
        units=payload.get("units"),
        material_units=payload.get("material_units", "si"),
        program=str(payload.get("program", "SAP2000")),
    )


def read_model_tables(path: str) -> SAPModelData:
    """Read a JSON table bundle from *path*.

    Args:
        path: Path to the bundle (see :func:`model_tables_from_dict` for its
            layout).

    Returns:
        The built ``SAPModelData``.
    """
    with open(Path(path), encoding="utf-8") as handle:
        return model_tables_from_dict(json.load(handle))


def read_tables_csv(
    directory: str,
    *,
    units: Optional[dict[str, str]] = None,
    material_units: Optional[str] = None,
    program: str = "SAP2000",
) -> SAPModelData:
    """Read one ``<table>.csv`` per recognised table from a directory.

    A table is a CSV file named after it (``nodes.csv``, ``frames.csv``, …)
    with a header row of column names; empty cells read as the column default.
    An optional ``manifest.json`` in the directory supplies ``units`` and
    ``material_units`` (command arguments win over the manifest).  Tables with
    no matching file are simply absent.

    Args:
        directory: Directory holding the ``*.csv`` files.
        units: Model unit dict; falls back to ``manifest.json``, then SI.
        material_units: ``"si"`` or ``"model"``; ``None`` (default) falls back
            to ``manifest.json``, then ``"si"``.
        program: Source program tag stored on the model.

    Returns:
        The built ``SAPModelData``.
    """
    root = Path(directory)
    manifest = root / "manifest.json"
    if manifest.is_file():
        with open(manifest, encoding="utf-8") as handle:
            data = json.load(handle)
        if units is None:
            units = data.get("units")
        if material_units is None:
            material_units = data.get("material_units")
    if material_units is None:
        material_units = "si"
    tables: dict[str, list[dict]] = {}
    for name in sorted(TABLE_NAMES):
        path = root / f"{name}.csv"
        if path.is_file():
            with open(path, encoding="utf-8-sig", newline="") as handle:
                tables[name] = list(csv.DictReader(handle))
    return build_model_from_tables(
        tables, units=units, material_units=material_units, program=program
    )


# ── Export (model → tables) ──────────────────────────────────────────

#: ``SAPModelData`` fields the table bundle represents.  Any *other* non-empty
#: field is outside the editable minimum and is reported by
#: :func:`_warn_unrepresented` rather than silently dropped.
_REPRESENTED_FIELDS: frozenset[str] = frozenset(
    {
        "nodes",
        "restraints",
        "materials",
        "sections",
        "frame_elements",
        "area_elements",
        "frame_assignments",
        "area_assignments",
        "groups",
        "load_patterns",
        "joint_loads",
        "frame_dist_loads",
        "frame_point_loads",
        "area_uniform_loads",
        "mass_sources",
        "load_cases",
        "load_combinations",
        "units",
        "program",
    }
)


def _warn_unrepresented(md: SAPModelData) -> None:
    """Warn about model data the table form cannot express.

    The table bundle is the *editable minimum* — geometry, properties, loads and
    the case/combination reduction — not the lossless form (that is
    ``io/model_codec.py``).  Anything outside it (constraints, links, end
    offsets/releases, ``NDMaterial``/layered shells, …) is reported here so a
    ``write → read`` round-trip is *faithful or loud*, never silently different.
    """
    for field in dataclasses.fields(md):
        name = field.name
        if name in _REPRESENTED_FIELDS:
            continue
        value = getattr(md, name)
        if not value:  # absent — None, empty string/container, zero
            continue
        warnings.warn(
            f"table bundle does not represent {name!r}; it is omitted from the export",
            UserWarning,
            stacklevel=2,
        )


def model_tables_to_dict(md: SAPModelData, *, material_units: str = "model") -> dict:
    """The table bundle for *md* — the inverse of :func:`build_model_from_tables`.

    Emits one table per represented field (geometry, properties, loads and the
    case/combination reduction) and warns for anything outside that minimum
    (:func:`_warn_unrepresented`).  Section subclasses are flattened to their
    sectional properties, with a warning, so a nonlinear (fiber/layered) section
    does not silently round-trip to an elastic one.

    Args:
        md: The model to encode.
        material_units: The bundle's ``material_units`` tag.  The material
            values are always written in *model* units (``md.materials`` is
            already scaled); the tag records how to read them back.

    Returns:
        The bundle dict ``{"schema_version", "units", "material_units",
        "program", "tables"}``.

    Examples:
        >>> payload = model_tables_to_dict(md)
        >>> md2 = model_tables_from_dict(payload)
    """
    _warn_unrepresented(md)
    tables: dict[str, list[dict]] = {}

    if md.nodes:
        tables["nodes"] = [
            {
                "id": n.node_id,
                "x": n.x,
                "y": n.y,
                "z": n.z,
                **({"is_special": True} if n.is_special else {}),
            }
            for n in md.nodes.values()
        ]

    if md.restraints:
        tables["restraints"] = [
            {"node": nid, "dofs": list(r.dofs)} for nid, r in md.restraints.items()
        ]

    if md.materials:
        tables["materials"] = []
        for m in md.materials.values():
            if m.ss_curve or m.extra or m.eff_Fy is not None or m.eff_Fu is not None:
                warnings.warn(
                    f"material {m.name!r} carries stress-strain / extra / effective-"
                    "strength data not represented in the table form",
                    UserWarning,
                    stacklevel=2,
                )
            tables["materials"].append(
                {
                    "name": m.name,
                    "type": m.type,
                    **({"grade": m.grade} if m.grade else {}),
                    "E_mod": m.E_mod,
                    "G_mod": m.G_mod,
                    "nu": m.nu,
                    "unit_weight": m.unit_weight,
                    "unit_mass": m.unit_mass,
                    **({"Fy": m.Fy} if m.Fy is not None else {}),
                    **({"Fu": m.Fu} if m.Fu is not None else {}),
                    **({"Fc": m.Fc} if m.Fc is not None else {}),
                    **({"eFc": m.eFc} if m.eFc is not None else {}),
                }
            )

    if md.sections:
        tables["sections"] = []
        for s in md.sections.values():
            if type(s) is not Section:
                warnings.warn(
                    f"section {s.name!r} ({type(s).__name__}) is flattened to sectional "
                    "properties; shape dimensions / rebar / layers are not represented",
                    UserWarning,
                    stacklevel=2,
                )
            tables["sections"].append(
                {
                    "name": s.name,
                    "shape": s.shape,
                    "material": s.material,
                    "A": s.A,
                    "I33": s.I33,
                    "I22": s.I22,
                    "J": s.J,
                    **({"S33": s.S33} if s.S33 is not None else {}),
                    **({"S22": s.S22} if s.S22 is not None else {}),
                    **({"Z33": s.Z33} if s.Z33 is not None else {}),
                    **({"Z22": s.Z22} if s.Z22 is not None else {}),
                    **({"AS2": s.AS2} if s.AS2 is not None else {}),
                    **({"AS3": s.AS3} if s.AS3 is not None else {}),
                }
            )

    if md.frame_elements:
        tables["frames"] = [
            {
                "id": f.elem_id,
                "node_i": f.node_i,
                "node_j": f.node_j,
                **(
                    {"section": md.frame_assignments.get(f.elem_id)}
                    if md.frame_assignments.get(f.elem_id)
                    else {}
                ),
                **({"angle": f.angle} if f.angle else {}),
            }
            for f in md.frame_elements.values()
        ]

    if md.area_elements:
        tables["areas"] = [
            {
                "id": a.area_id,
                "nodes": list(a.node_ids),
                **({"thickness": a.thickness} if a.thickness else {}),
                **(
                    {"section": md.area_assignments.get(a.area_id)}
                    if md.area_assignments.get(a.area_id)
                    else {}
                ),
            }
            for a in md.area_elements.values()
        ]

    if md.load_patterns:
        tables["load_patterns"] = [
            {
                "name": p.name,
                "pattern_type": p.pattern_type,
                "self_weight_factor": p.self_weight_factor,
            }
            for p in md.load_patterns.values()
        ]

    if md.frame_dist_loads:
        tables["frame_loads"] = [
            {
                "pattern": load.pattern,
                "frame": load.frame_id,
                "direction": load.direction,
                "load_type": load.load_type,
                "shape": load.shape,
                "val_a": load.val_a,
                "val_b": load.val_b,
                "rdist_a": load.rdist_a,
                "rdist_b": load.rdist_b,
                "dist_a": load.dist_a,
                "dist_b": load.dist_b,
            }
            for load in md.frame_dist_loads
        ]

    if md.frame_point_loads:
        tables["point_loads"] = [
            {
                "pattern": load.pattern,
                "frame": load.frame_id,
                "direction": load.direction,
                "load_type": load.load_type,
                "value": load.value,
                "rdist": load.rdist,
                "dist": load.dist,
                **(
                    {"coord_sys": load.coord_sys}
                    if load.coord_sys and load.coord_sys != "GLOBAL"
                    else {}
                ),
            }
            for load in md.frame_point_loads
        ]

    if md.joint_loads:
        tables["joint_loads"] = [
            {
                "pattern": load.pattern,
                "node": load.node_id,
                "fx": load.fx,
                "fy": load.fy,
                "fz": load.fz,
                "mx": load.mx,
                "my": load.my,
                "mz": load.mz,
            }
            for load in md.joint_loads
        ]

    if md.area_uniform_loads:
        tables["area_loads"] = [
            {
                "pattern": load.pattern,
                "area": load.area_id,
                "direction": load.direction,
                "value": load.value,
                **(
                    {"coord_sys": load.coord_sys}
                    if load.coord_sys and load.coord_sys != "GLOBAL"
                    else {}
                ),
                **({"to_frame": True} if load.to_frame else {}),
                **(
                    {"distribution": load.distribution}
                    if load.distribution and load.distribution != "TwoWay"
                    else {}
                ),
            }
            for load in md.area_uniform_loads
        ]

    if md.mass_sources:
        tables["mass_sources"] = [
            {
                "name": m.name,
                "elements": m.elements,
                "masses": m.masses,
                "loads": m.loads,
                **({"is_default": True} if m.is_default else {}),
                **({"load_pattern": m.load_pattern} if m.load_pattern else {}),
            }
            for m in md.mass_sources.values()
        ]

    if md.groups:
        tables["groups"] = [
            {
                "name": g.name,
                **({"color": g.color} if g.color else {}),
                **({"objects": g.objects} if g.objects else {}),
            }
            for g in md.groups.values()
        ]

    if md.load_cases:
        tables["load_cases"] = []
        for c in md.load_cases.values():
            extra = set(c.case_data) - {"CASE - STATIC 1 - LOAD ASSIGNMENTS"}
            if extra:
                warnings.warn(
                    f"load case {c.case_name!r} has case_data block(s) "
                    f"{sorted(extra)} not represented in the table form",
                    UserWarning,
                    stacklevel=2,
                )
            assignments = patterns_from_case(c)
            tables["load_cases"].append(
                {
                    "case_name": c.case_name,
                    "case_type": c.case_type,
                    **(
                        {"design_type_option": c.design_type_option} if c.design_type_option else {}
                    ),
                    **({"design_type": c.design_type} if c.design_type else {}),
                    **(
                        {"design_action_option": c.design_action_option}
                        if c.design_action_option
                        else {}
                    ),
                    **({"design_action": c.design_action} if c.design_action else {}),
                    **(
                        {"initial_condition": c.initial_condition}
                        if c.initial_condition and c.initial_condition != "Zero"
                        else {}
                    ),
                    **({"modal_case": c.modal_case} if c.modal_case else {}),
                    **({"run_case": True} if c.run_case else {}),
                    **({"assignments": assignments} if assignments else {}),
                }
            )

    if md.load_combinations:
        tables["load_combinations"] = []
        tables["load_combination_entries"] = []
        for combo in md.load_combinations.values():
            if combo.design:
                warnings.warn(
                    f"combination {combo.name!r} has design overrides not "
                    "represented in the table form",
                    UserWarning,
                    stacklevel=2,
                )
            tables["load_combinations"].append({"name": combo.name, "combo_type": combo.combo_type})
            for e in combo.entries:
                tables["load_combination_entries"].append(
                    {
                        "combination": combo.name,
                        "ref": e.name,
                        "factor": e.factor,
                        **({"mode": e.mode} if e.mode is not None else {}),
                        **({"magnitude": True} if e.magnitude else {}),
                    }
                )

    return {
        "schema_version": TABLE_IMPORT_SCHEMA_VERSION,
        "units": dict(md.units),
        "material_units": material_units,
        "program": md.program,
        "tables": tables,
    }


def write_model_tables(path: str, md: SAPModelData, *, material_units: str = "model") -> None:
    """Write *md* as a JSON table bundle to *path*.

    This is the inverse of :func:`read_model_tables` for the *minimum* surface
    (geometry, properties and loads).  Data outside that minimum is warned about
    (see :func:`model_tables_to_dict`) and omitted.

    Args:
        path: Where to write the bundle.
        md: The model to encode.
        material_units: The bundle's ``material_units`` tag (``"model"`` — the
            written values are already in model units).
    """
    payload = model_tables_to_dict(md, material_units=material_units)
    Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
