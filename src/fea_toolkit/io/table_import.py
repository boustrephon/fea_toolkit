"""Import (and export) a model as plain tables of nodes, connectivity and loads.

A *table bundle* is a flat, versioned, JSON-native exchange form for a structural
model: a mapping of named tables — ``nodes``, ``frames``, ``areas``, ``materials``,
``sections``, ``restraints``, ``load_patterns``, ``frame_loads``, ``joint_loads``,
``mass_sources``, ``groups`` — each a list of row dicts.  It is the author-facing
counterpart to the CSI text parsers: the same tabular data an engineer already
keeps in a spreadsheet, mapped onto a :class:`~fea_toolkit.model.sap_data.SAPModelData`.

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
import json
from pathlib import Path
from typing import Any, Optional

from ..model.model_builder import ModelBuilder
from ..model.sap_data import SAPModelData, Section

__all__ = [
    "TABLE_IMPORT_SCHEMA_VERSION",
    "TABLE_NAMES",
    "build_model_from_tables",
    "model_tables_from_dict",
    "read_model_tables",
    "read_tables_csv",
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
        "joint_loads",
        "mass_sources",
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
                Z33=_opt_num(row, "Z33"),
                Z22=_opt_num(row, "Z22"),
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
    material_units: str = "si",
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
        material_units: ``"si"`` or ``"model"`` (falls back to the manifest).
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
        material_units = data.get("material_units", material_units)
    tables: dict[str, list[dict]] = {}
    for name in sorted(TABLE_NAMES):
        path = root / f"{name}.csv"
        if path.is_file():
            with open(path, encoding="utf-8", newline="") as handle:
                tables[name] = list(csv.DictReader(handle))
    return build_model_from_tables(
        tables, units=units, material_units=material_units, program=program
    )
