"""Write a :class:`~fea_toolkit.model.sap_data.SAPModelData` back to a SAP2000 ``.s2k`` text export.

This is the inverse of :mod:`fea_toolkit.io.s2k_parser`: the parser turns
``TABLE:  "…"`` text into :class:`SAPModelData`; this module turns the model
back into the same ``TABLE:  "…"`` grammar so it can be reopened in SAP2000.

Scope — the *shareable core* of a model:

* ``PROGRAM CONTROL`` (program version + units), materials (``01 - GENERAL``, ``02 - BASIC
  MECHANICAL PROPERTIES``, and ``03A - STEEL DATA`` for Fy/Fu),
* frame sections (``FRAME SECTION PROPERTIES 01 - GENERAL``) with shape
  dimensions reverse-mapped from the :class:`Section` subclasses, plus shell
  sections (``AREA SECTION PROPERTIES``),
* joints, restraints, ``BODY``/``EQUAL``/``DIAPHRAGM`` joint constraints,
* frame and area connectivity + section assignments, frame local axes
  (rotation angle), frame end offsets and insertion points,
* load patterns, load cases (``LOAD CASE DEFINITIONS`` + the ``CASE - *``
  tables), load combinations, response-spectrum functions
  (``FUNCTION - RESPONSE SPECTRUM - USER``), joint loads, distributed /
  point / gravity frame loads, and area (uniform / gravity) loads,
* mass sources.

When a model has load patterns but no load cases, one ``LinStatic`` case per
pattern is synthesized by default so the export is runnable in SAP2000 (see
:func:`model_to_s2k`, ``auto_static_cases``).

Not emitted (yet): design preferences, links, and the remaining constraint
types — a known gap, not a silent loss.  The writer emits only what a
``SAPModelData`` expresses; anything it does not write is simply absent from
the file, so SAP2000 opens a clean, complete-enough model.

Design rules:

* **One-way, deterministic** — ``SAPModelData → text``.  Values are written in
  the model's own unit system verbatim; no scaling is applied (the
  ``CurrUnits`` line is declared from :attr:`SAPModelData.units`).
* **Value grammar mirrors :mod:`fea_toolkit.io._table_text`** — ``Key=Value``
  pairs, ``Yes``/``No`` booleans, and strings quoted exactly when they contain
  characters outside the bare-token alphabet (whitespace, ``/``, ``=``, …).
* **No OpenSees** — imports nothing from ``opensees`` / ``openseespy``, so it
  is safe inside Rhino 8, like the rest of :mod:`fea_toolkit.io`.

Usage::

    from fea_toolkit.io.s2k_writer import write_s2k
    write_s2k(model_data, "shared_model.s2k")
"""

from __future__ import annotations

import logging
import math
import os
import re
from pathlib import Path
from typing import Any, Optional, Union

from ..model.sap_data import (
    AngleSection,
    BoxSection,
    ChannelSection,
    CircularSection,
    ConcreteCircularSection,
    ConcreteRectangularSection,
    DoubleAngleSection,
    ISection,
    LoadCase,
    PipeSection,
    RectangularSection,
    SAPModelData,
    ShellSection,
    TeeSection,
)

__all__ = ["model_to_s2k", "write_s2k"]

logger = logging.getLogger(__name__)

#: A value is emitted bare (unquoted) only when it matches this alphabet — the
#: same characters ``_table_text._KV_PAIR_RE`` accepts as a bare token.
_BARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+\-]+$")

#: SAP2000 joint-restraint DOF order (matches ``Restraint.dofs``).
_RESTRAINT_DOFS = ("U1", "U2", "U3", "R1", "R2", "R3")

#: BODY / EQUAL constraint DOF columns, in SAP2000 order.
_CONSTRAINT_DOFS = ("UX", "UY", "UZ", "RX", "RY", "RZ")

#: Member-local frame-load directions authored in the model map back to
#: SAP2000's numeric ``Dir`` tokens (1/2/3); global spellings (``X``/``Y``/``Z``,
#: ``Gravity``, ``Projected``) pass through unchanged.
_FRAME_LOCAL_DIR_TOKENS: dict[str, str] = {"LocalX": "1", "LocalY": "2", "LocalZ": "3"}

#: Frame-section modifier columns carried by ``Section.modifiers``.
_SECTION_MODIFIER_COLS = ("AMod", "A2Mod", "A3Mod", "JMod", "I2Mod", "I3Mod")


# ═══════════════════════════════════════════════════════════════════
# Value formatting
# ═══════════════════════════════════════════════════════════════════


def _fmt_float(value: float) -> str:
    """Format a float as a compact, round-trippable ``Key=Value`` token."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    v = float(value)
    if math.isnan(v) or math.isinf(v):
        return "0"
    if v.is_integer() and abs(v) < 1e16:
        return str(int(v))
    return repr(v)


def _fmt(value: Any) -> Optional[str]:
    """Format one value for a ``Key=Value`` pair; ``None`` means "omit".

    Booleans become ``Yes``/``No``; numbers become bare tokens; strings are
    quoted exactly when they contain characters outside the bare-token
    alphabet (so ``"KN, m, C"`` and ``"I/Wide Flange"`` round-trip while
    ``S275`` / ``GLOBAL`` stay bare).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return _fmt_float(value)
    if isinstance(value, int):
        return str(value)
    s = str(value)
    if s == "" or not _BARE_TOKEN_RE.match(s):
        return f'"{s}"'
    return s


def _frame_dir_token(direction: Any) -> Any:
    """Reverse-map a member-local frame-load direction to SAP2000's numeric token.

    ``LocalX``/``LocalY``/``LocalZ`` become ``1``/``2``/``3``; every other
    spelling (global ``X``/``Y``/``Z``, ``Gravity``, ``Projected``, …) is
    emitted unchanged.
    """
    return _FRAME_LOCAL_DIR_TOKENS.get(str(direction), direction)


def _emit_table(lines: list[str], name: str, rows: list[dict[str, Any]]) -> None:
    """Append one ``TABLE:  "…"`` block for *rows* (skipped when empty)."""
    if not rows:
        return
    lines.append(f'TABLE:  "{name}"')
    for row in rows:
        parts = []
        for key, value in row.items():
            token = _fmt(value)
            if token is None:
                continue
            parts.append(f"{key}={token}")
        lines.append("   " + "   ".join(parts))
    lines.append("")


# ═══════════════════════════════════════════════════════════════════
# Table emitters
# ═══════════════════════════════════════════════════════════════════


#: The SAP2000 program version stamped into ``PROGRAM CONTROL``.  The writer
#: targets this fixed release so every export carries an explicit ``Version``;
#: the parser does not retain the source version, so it cannot be round-tripped.
_S2K_PROGRAM_VERSION = "25.1.0"


def _program_control(model: SAPModelData) -> list[dict[str, Any]]:
    units = model.units or {}
    curr = ", ".join((units.get("F", "N"), units.get("L", "m"), units.get("T", "C")))
    return [
        {
            "ProgramName": model.program or "SAP2000",
            "Version": _S2K_PROGRAM_VERSION,
            "CurrUnits": curr,
        }
    ]


def _material_tables(model: SAPModelData) -> dict[str, list[dict[str, Any]]]:
    """Build the three material tables from ``model.materials``."""
    rows_01: list[dict[str, Any]] = []
    rows_02: list[dict[str, Any]] = []
    rows_03a: list[dict[str, Any]] = []

    for name, m in model.materials.items():
        sym_type = "Uniaxial" if (m.type or "").lower() in ("rebar", "tendon") else "Isotropic"
        row_01: dict[str, Any] = {"Material": name, "Type": m.type}
        if m.grade:
            row_01["Grade"] = m.grade
        row_01["SymType"] = sym_type
        rows_01.append(row_01)

        row_02: dict[str, Any] = {
            "Material": name,
            "UnitWeight": m.unit_weight,
            "UnitMass": m.unit_mass,
            "E1": m.E_mod,
        }
        g = m.shear_modulus()
        if g and g > 0:
            row_02["G12"] = g
        if m.nu:
            row_02["U12"] = m.nu
        rows_02.append(row_02)

        if (m.type or "").lower() == "steel" and (m.Fy is not None or m.Fu is not None):
            row_03: dict[str, Any] = {"Material": name}
            if m.Fy is not None:
                row_03["Fy"] = m.Fy
            if m.Fu is not None:
                row_03["Fu"] = m.Fu
            if m.eff_Fy is not None:
                row_03["EffFy"] = m.eff_Fy
            if m.eff_Fu is not None:
                row_03["EffFu"] = m.eff_Fu
            rows_03a.append(row_03)

    return {
        "MATERIAL PROPERTIES 01 - GENERAL": rows_01,
        "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES": rows_02,
        "MATERIAL PROPERTIES 03A - STEEL DATA": rows_03a,
    }


def _section_shape_dims(section: Any) -> tuple[str, dict[str, float]]:
    """Reverse-map a :class:`Section` subclass to ``(Shape, dims)``.

    Mirrors the parser's forward mapping: ``t3`` = depth / outer diameter,
    ``t2`` = width, ``tf`` = flange thickness, ``tw`` = web / wall thickness,
    and ``DIS`` = double-angle gap (``DoubleAngleSection`` only).
    """
    if isinstance(section, ISection):
        return "I/Wide Flange", {
            "t3": section.depth,
            "t2": section.bf,
            "tf": section.tf,
            "tw": section.tw,
        }
    if isinstance(section, ChannelSection):
        return "Channel", {
            "t3": section.depth,
            "t2": section.bf,
            "tf": section.tf,
            "tw": section.tw,
        }
    if isinstance(section, AngleSection):
        return "Angle", {"t3": section.depth, "t2": section.bf, "tf": section.tf, "tw": section.tw}
    if isinstance(section, DoubleAngleSection):
        return "Double Angle", {
            "t3": section.depth,
            "t2": section.bf,
            "tf": section.tf,
            "tw": section.tw,
            "DIS": section.dis,
        }
    if isinstance(section, TeeSection):
        return "Tee", {"t3": section.depth, "t2": section.bf, "tf": section.tf, "tw": section.tw}
    if isinstance(section, ConcreteRectangularSection):
        return "Concrete Rectangular", {"t3": section.depth, "t2": section.bf}
    if isinstance(section, RectangularSection):
        return "Rectangular", {"t3": section.depth, "t2": section.bf}
    if isinstance(section, ConcreteCircularSection):
        return "Concrete Circular", {"t3": section.diameter}
    if isinstance(section, CircularSection):
        return "Circle", {"t3": section.diameter}
    if isinstance(section, PipeSection):
        return "Pipe", {"t3": section.od, "t2": section.od, "tw": section.t}
    if isinstance(section, BoxSection):
        return "Box/Tube", {
            "t3": section.depth,
            "t2": section.bf,
            "tf": section.tf,
            "tw": section.tw,
        }
    return "General", {}


def _sections(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, section in model.sections.items():
        if isinstance(section, ShellSection):
            continue  # area (shell) sections go to AREA SECTION PROPERTIES
        shape_str, dims = _section_shape_dims(section)
        row: dict[str, Any] = {
            "SectionName": name,
            "Material": section.material,
            "Shape": shape_str,
        }
        row.update(dims)
        row["Area"] = section.A
        row["TorsConst"] = section.J
        row["I33"] = section.I33
        row["I22"] = section.I22
        if section.AS2 is not None:
            row["AS2"] = section.AS2
        if section.AS3 is not None:
            row["AS3"] = section.AS3
        for col in _SECTION_MODIFIER_COLS:
            if col in section.modifiers:
                row[col] = section.modifiers[col]
        rows.append(row)
    return rows


def _area_sections(model: SAPModelData) -> list[dict[str, Any]]:
    """Shell (area) section properties from ``model.sections``."""
    rows: list[dict[str, Any]] = []
    for name, section in model.sections.items():
        if not isinstance(section, ShellSection):
            continue
        row: dict[str, Any] = {
            "Section": name,
            "Material": section.material,
            "MatAngle": 0,
            "AreaType": "Shell",
            "Type": section.shell_type or "Shell-Thin",
            "Thickness": section.thickness,
            # Preserve a distinct bending thickness; fall back to the membrane
            # thickness when the section does not carry one.
            "BendThick": section.bend_thick
            if section.bend_thick is not None
            else section.thickness,
        }
        if section.drill_dof is not None:
            row["DrillDOF"] = "Yes" if section.drill_dof else "No"
        if section.stiffness_modifiers:
            row.update(section.stiffness_modifiers)
        rows.append(row)
    return rows


def _joint_coordinates(model: SAPModelData) -> list[dict[str, Any]]:
    return [
        {
            "Joint": node.node_id,
            "CoordSys": "GLOBAL",
            "CoordType": "Cartesian",
            "XorR": node.x,
            "Y": node.y,
            "Z": node.z,
            "SpecialJt": node.is_special,
        }
        for node in model.nodes.values()
    ]


def _restraints(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for nid, restraint in model.restraints.items():
        row: dict[str, Any] = {"Joint": nid}
        for dof, value in zip(_RESTRAINT_DOFS, restraint.dofs):
            row[dof] = bool(value)
        rows.append(row)
    return rows


#: Constraint type → (``CONSTRAINT DEFINITIONS - …`` table name, DOF columns).
_CONSTRAINT_TABLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "BODY": ("CONSTRAINT DEFINITIONS - BODY", _CONSTRAINT_DOFS),
    "EQUAL": ("CONSTRAINT DEFINITIONS - EQUAL", _CONSTRAINT_DOFS),
    "DIAPHRAGM": ("CONSTRAINT DEFINITIONS - DIAPHRAGM", ("Axis",)),
}


def _constraint_tables(model: SAPModelData) -> dict[str, list[dict[str, Any]]]:
    """Constraint definitions grouped by type, plus their joint assignments.

    Unsupported constraint types are skipped (with a warning).  The diaphragm
    ``Axis`` is preserved as its text token while the BODY/EQUAL DOF columns are
    coerced to booleans.  Joint assignments are emitted only for constraints
    actually written, so a skipped definition cannot be referenced.
    """
    defs: dict[str, list[dict[str, Any]]] = {}
    assigns: list[dict[str, Any]] = []
    written: set[str] = set()

    for cname, constraint in model.constraints.items():
        ctype = (constraint.constraint_type or "").upper()
        spec = _CONSTRAINT_TABLES.get(ctype)
        if spec is None:
            logger.warning(
                "s2k_writer: constraint %r of type %r is not supported and will be omitted",
                cname,
                ctype,
            )
            continue
        table_name, cols = spec
        row: dict[str, Any] = {"Name": cname, "CoordSys": constraint.coord_sys or "GLOBAL"}
        data = constraint.constraint_data or {}
        for col in cols:
            value = data.get(col, False)
            # The diaphragm ``Axis`` is a text token ("Z"/"X"/…); the BODY/EQUAL
            # DOF columns are Yes/No booleans.
            row[col] = value if col == "Axis" else bool(value)
        defs.setdefault(table_name, []).append(row)
        written.add(cname)

    for nid, cname in model.constraint_assignments.items():
        if cname in written:
            assigns.append({"Joint": nid, "Constraint": cname})

    tables = dict(defs)
    if assigns:
        tables["JOINT CONSTRAINT ASSIGNMENTS"] = assigns
    return tables


def _connectivity(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fe in model.frame_elements.values():
        if getattr(fe, "inactive", False):
            continue
        rows.append(
            {"Frame": fe.elem_id, "JointI": fe.node_i, "JointJ": fe.node_j, "IsCurved": "No"}
        )
    return rows


def _area_connectivity(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for ae in model.area_elements.values():
        if getattr(ae, "inactive", False):
            continue
        row: dict[str, Any] = {"Area": ae.area_id}
        for i, node_id in enumerate(ae.node_ids, start=1):
            row[f"Joint{i}"] = node_id
        rows.append(row)
    return rows


def _frame_assignments(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fid, section_name in model.frame_assignments.items():
        fe = model.frame_elements.get(fid)
        if fe is not None and getattr(fe, "inactive", False):
            continue
        section = model.sections.get(section_name)
        mat_name = section.material if section is not None else ""
        row: dict[str, Any] = {"Frame": fid, "AutoSelect": "N.A.", "AnalSect": section_name}
        if mat_name:
            row["MatProp"] = mat_name
        rows.append(row)
    return rows


def _area_assignments(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for aid, section_name in model.area_assignments.items():
        ae = model.area_elements.get(aid)
        if ae is not None and getattr(ae, "inactive", False):
            continue
        section = model.sections.get(section_name)
        mat_name = section.material if section is not None else ""
        row: dict[str, Any] = {"Area": aid, "Section": section_name}
        if mat_name:
            row["MatProp"] = mat_name
        else:
            row["MatProp"] = "Default"
        rows.append(row)
    return rows


def _frame_local_axes(model: SAPModelData) -> list[dict[str, Any]]:
    """``FRAME LOCAL AXES ASSIGNMENTS 1 - TYPICAL`` — per-member rotation angle.

    Only frames with a non-zero rotation about the local 1-axis (degrees) are
    written; angle 0 is SAP2000's default and needs no assignment.
    """
    rows: list[dict[str, Any]] = []
    for fe in model.frame_elements.values():
        if getattr(fe, "inactive", False):
            continue
        if fe.angle:
            rows.append({"Frame": fe.elem_id, "Angle": fe.angle})
    return rows


def _frame_end_offsets(model: SAPModelData) -> list[dict[str, Any]]:
    """``FRAME END OFFSET ASSIGNMENTS`` — longitudinal rigid end offsets.

    One row per frame carrying a non-zero end length or a non-default
    rigid-zone factor.  ``Type=Defined`` is always written: the model stores
    explicit offsets only, never the ``Automatic`` (section-depth) variant.
    """
    rows: list[dict[str, Any]] = []
    for fid, off in model.frame_end_offsets.items():
        fe = model.frame_elements.get(fid)
        if fe is not None and getattr(fe, "inactive", False):
            continue
        if off.end_i == 0.0 and off.end_j == 0.0 and off.rigid_factor == 1.0:
            continue
        rows.append(
            {
                "Frame": fid,
                "Type": "Defined",
                "LengthI": off.end_i,
                "LengthJ": off.end_j,
                "RigidFactor": off.rigid_factor,
            }
        )
    return rows


#: Cardinal point (insertion point) number → SAP2000's labelled-string suffix.
_CARDINAL_POINT_LABELS: dict[int, str] = {
    1: "bottom left",
    2: "bottom center",
    3: "bottom right",
    4: "middle left",
    5: "middle center",
    6: "middle right",
    7: "top left",
    8: "top center",
    9: "top right",
    10: "centroid",
    11: "shear center",
}


def _cardinal_point_label(cp: int) -> str:
    """Render a cardinal point as SAP2000's ``"8 (top center)"`` form."""
    label = _CARDINAL_POINT_LABELS.get(cp)
    return str(cp) if label is None else f"{cp} ({label})"


def _frame_insertion_points(model: SAPModelData) -> list[dict[str, Any]]:
    """``FRAME INSERTION POINT ASSIGNMENTS`` — cardinal point + mirror/transform.

    Only frames that depart from the defaults (centroid, no mirror, transform
    stiffness on) are written.  The cardinal point is emitted as SAP2000's
    labelled string (``"8 (top center)"``); the lateral offsets it implies are
    recomputed by the parser from the section dimensions.
    """
    rows: list[dict[str, Any]] = []
    for fe in model.frame_elements.values():
        if getattr(fe, "inactive", False):
            continue
        if (
            fe.cardinal_point == 10
            and not fe.mirror_2
            and not fe.mirror_3
            and fe.transform_stiffness
        ):
            continue
        rows.append(
            {
                "Frame": fe.elem_id,
                "CardinalPt": _cardinal_point_label(fe.cardinal_point),
                "Mirror2": fe.mirror_2,
                "Mirror3": fe.mirror_3,
                "Transform": fe.transform_stiffness,
            }
        )
    return rows


def _load_patterns(model: SAPModelData) -> list[dict[str, Any]]:
    return [
        {
            "LoadPat": name,
            "DesignType": lp.pattern_type or "Other",
            "SelfWtMult": lp.self_weight_factor,
        }
        for name, lp in model.load_patterns.items()
    ]


def _synthesize_static_cases(model: SAPModelData) -> dict[str, LoadCase]:
    """One ``LinStatic`` case per load pattern, so a bare model is runnable.

    Used only when the model defines no load cases of its own (see
    :func:`model_to_s2k`); a model with real ``load_cases`` is never touched.
    """
    return {
        name: LoadCase(
            case_name=name,
            case_type="LinStatic",
            design_type_option="Prog Det",
            design_type=lp.pattern_type or "Other",
            design_action_option="Prog Det",
            design_action="Non-Composite",
            initial_condition="Zero",
            run_case=True,
            case_data={
                "CASE - STATIC 1 - LOAD ASSIGNMENTS": {
                    "LoadType": "Load pattern",
                    "LoadName": name,
                    "LoadSF": 1.0,
                }
            },
        )
        for name, lp in model.load_patterns.items()
    }


def _load_case_definition_rows(cases: dict[str, LoadCase]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for lc in cases.values():
        row: dict[str, Any] = {
            "Case": lc.case_name,
            "Type": lc.case_type,
            "InitialCond": lc.initial_condition or "Zero",
            "DesTypeOpt": lc.design_type_option or "Prog Det",
            "DesActOpt": lc.design_action_option or "Prog Det",
        }
        if lc.design_type:
            row["DesignType"] = lc.design_type
        if lc.design_action:
            row["DesignAct"] = lc.design_action
        row["RunCase"] = bool(lc.run_case)
        if lc.modal_case:
            row["ModalCase"] = lc.modal_case
        rows.append(row)
    return rows


def _case_table_rows(cases: dict[str, LoadCase]) -> dict[str, list[dict[str, Any]]]:
    """Reverse the parser's ``case_data`` back into ``CASE - *`` tables."""
    tables: dict[str, list[dict[str, Any]]] = {}
    for lc in cases.values():
        for table_name, value in (lc.case_data or {}).items():
            if table_name == "CASE - RESPONSE SPECTRUM":
                general = {k: v for k, v in value.items() if k != "LoadAssignments"}
                tables.setdefault("CASE - RESPONSE SPECTRUM 1 - GENERAL", []).append(
                    {"Case": lc.case_name, **general}
                )
                for assign in value.get("LoadAssignments", []):
                    tables.setdefault("CASE - RESPONSE SPECTRUM 2 - LOAD ASSIGNMENTS", []).append(
                        {"Case": lc.case_name, **assign}
                    )
                continue
            rows = value if isinstance(value, list) else [value]
            for item in rows:
                if isinstance(item, dict):
                    tables.setdefault(table_name, []).append({"Case": lc.case_name, **item})
    return tables


def _response_spectrum_function_rows(model: SAPModelData) -> list[dict[str, Any]]:
    """``FUNCTION - RESPONSE SPECTRUM - USER`` rows from the parsed functions.

    The parser only captures USER-style ordinate spectra (``Period``/``Accel``
    rows); code-defined functions (``CHINESE 2010``, ``GB501112006``, …) carry
    other columns and are not round-trippable, so they are omitted here.
    ``FuncDamp`` is written on the first row of each function only, matching the
    parser's read-once handling.
    """
    rows: list[dict[str, Any]] = []
    for func in model.response_spectrum_functions.values():
        for index, (period, accel) in enumerate(zip(func.periods, func.accels)):
            row: dict[str, Any] = {"Name": func.name, "Period": period, "Accel": accel}
            if index == 0:
                row["FuncDamp"] = func.damping
            rows.append(row)
    return rows


def _combination_rows(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for combo in model.load_combinations.values():
        if not combo.entries:
            rows.append({"ComboName": combo.name, "ComboType": combo.combo_type})
            continue
        first = combo.entries[0]
        row: dict[str, Any] = {
            "ComboName": combo.name,
            "ComboType": combo.combo_type,
            "CaseName": first.name,
            "ScaleFactor": first.factor,
        }
        if first.mode is not None:
            row["Mode"] = first.mode
        for column in ("SteelDesign", "ConcDesign", "AlumDesign", "ColdDesign"):
            if column in combo.design:
                row[column] = combo.design[column]
        rows.append(row)
        for entry in combo.entries[1:]:
            r: dict[str, Any] = {
                "ComboName": combo.name,
                "CaseName": entry.name,
                "ScaleFactor": entry.factor,
            }
            if entry.mode is not None:
                r["Mode"] = entry.mode
            rows.append(r)
    return rows


def _joint_loads(model: SAPModelData) -> list[dict[str, Any]]:
    return [
        {
            "Joint": jl.node_id,
            "LoadPat": jl.pattern,
            "CoordSys": jl.coord_sys or "GLOBAL",
            "F1": jl.fx,
            "F2": jl.fy,
            "F3": jl.fz,
            "M1": jl.mx,
            "M2": jl.my,
            "M3": jl.mz,
        }
        for jl in model.joint_loads
    ]


def _frame_dist_loads(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dl in model.frame_dist_loads:
        if getattr(dl, "inactive", False):
            continue
        rows.append(
            {
                "Frame": dl.frame_id,
                "LoadPat": dl.pattern,
                "CoordSys": dl.coord_sys or "GLOBAL",
                "Type": dl.load_type or "Force",
                "Dir": _frame_dir_token(dl.direction),
                "DistType": "RelDist",
                "RelDistA": dl.rdist_a,
                "RelDistB": dl.rdist_b,
                "AbsDistA": dl.dist_a,
                "AbsDistB": dl.dist_b,
                "FOverLA": dl.val_a,
                "FOverLB": dl.val_b,
            }
        )
    return rows


def _frame_point_loads(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pl in model.frame_point_loads:
        if getattr(pl, "inactive", False):
            continue
        row: dict[str, Any] = {
            "Frame": pl.frame_id,
            "LoadPat": pl.pattern,
            "CoordSys": pl.coord_sys or "GLOBAL",
            "Type": pl.load_type or "Force",
            "Dir": _frame_dir_token(pl.direction),
            "DistType": "RelDist",
            "RelDist": pl.rdist,
            "AbsDist": pl.dist,
        }
        row["F" if (pl.load_type or "Force") != "Moment" else "M"] = pl.value
        rows.append(row)
    return rows


def _frame_gravity_loads(model: SAPModelData) -> list[dict[str, Any]]:
    return [
        {
            "Frame": gl.frame_id,
            "LoadPat": gl.pattern,
            "CoordSys": gl.coord_sys or "GLOBAL",
            "MultiplierX": gl.multiplier_x,
            "MultiplierY": gl.multiplier_y,
            "MultiplierZ": gl.multiplier_z,
        }
        for gl in model.frame_gravity_loads
    ]


def _area_uniform_loads(model: SAPModelData) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split area uniform loads into the plain and to-frame tables."""
    plain: list[dict[str, Any]] = []
    to_frame: list[dict[str, Any]] = []
    for al in model.area_uniform_loads:
        if al.to_frame:
            to_frame.append(
                {
                    "Area": al.area_id,
                    "LoadPat": al.pattern,
                    "CoordSys": al.coord_sys or "GLOBAL",
                    "Dir": al.direction,
                    "UnifLoad": al.value,
                    "Distribution": al.distribution,
                }
            )
        else:
            plain.append(
                {
                    "Area": al.area_id,
                    "LoadPat": al.pattern,
                    "CoordSys": al.coord_sys or "GLOBAL",
                    "Dir": al.direction,
                    "UnifLoad": al.value,
                }
            )
    return plain, to_frame


def _area_gravity_loads(model: SAPModelData) -> list[dict[str, Any]]:
    return [
        {
            "Area": gl.area_id,
            "LoadPat": gl.pattern,
            "CoordSys": gl.coord_sys or "GLOBAL",
            "MultiplierX": gl.multiplier_x,
            "MultiplierY": gl.multiplier_y,
            "MultiplierZ": gl.multiplier_z,
        }
        for gl in model.area_gravity_loads
    ]


def _mass_sources(model: SAPModelData) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, ms in model.mass_sources.items():
        pairs = list((ms.load_pattern or {}).items())
        if not pairs:
            rows.append(
                {
                    "MassSource": name,
                    "Elements": ms.elements,
                    "Masses": ms.masses,
                    "Loads": ms.loads,
                    "IsDefault": ms.is_default,
                }
            )
            continue
        first_lp, first_mult = pairs[0]
        rows.append(
            {
                "MassSource": name,
                "Elements": ms.elements,
                "Masses": ms.masses,
                "Loads": ms.loads,
                "IsDefault": ms.is_default,
                "LoadPat": first_lp,
                "Multiplier": first_mult,
            }
        )
        for lp, mult in pairs[1:]:
            rows.append({"MassSource": name, "LoadPat": lp, "Multiplier": mult})
    return rows


# ═══════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════


def model_to_s2k(
    model: SAPModelData,
    *,
    filename: str = "model.s2k",
    auto_static_cases: bool = True,
) -> str:
    """Render *model* as SAP2000 ``.s2k`` text.

    Args:
        model: The :class:`SAPModelData` to export.
        filename: Name used on the leading ``File … was saved on …`` metadata
            line (cosmetic only; SAP2000 ignores it).
        auto_static_cases: When ``True`` and the model defines no load cases of
            its own, synthesize one ``LinStatic`` case per load pattern so the
            exported model is runnable in SAP2000.  A model with real
            ``load_cases`` is never touched.

    Returns:
        The full ``.s2k`` text, terminated by a newline.
    """
    if not isinstance(model, SAPModelData):
        raise TypeError(f"model_to_s2k expects a SAPModelData, got {type(model).__name__}")

    cases = model.load_cases
    if auto_static_cases and not cases and model.load_patterns:
        cases = _synthesize_static_cases(model)

    lines: list[str] = [f"File {filename} was saved on m/d/yy at h:mm:ss", ""]

    _emit_table(lines, "PROGRAM CONTROL", _program_control(model))
    mat = _material_tables(model)
    _emit_table(lines, "MATERIAL PROPERTIES 01 - GENERAL", mat["MATERIAL PROPERTIES 01 - GENERAL"])
    _emit_table(
        lines,
        "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES",
        mat["MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"],
    )
    _emit_table(
        lines, "MATERIAL PROPERTIES 03A - STEEL DATA", mat["MATERIAL PROPERTIES 03A - STEEL DATA"]
    )
    _emit_table(lines, "FRAME SECTION PROPERTIES 01 - GENERAL", _sections(model))
    _emit_table(lines, "AREA SECTION PROPERTIES", _area_sections(model))
    _emit_table(lines, "JOINT COORDINATES", _joint_coordinates(model))
    _emit_table(lines, "JOINT RESTRAINT ASSIGNMENTS", _restraints(model))
    for table_name, rows in _constraint_tables(model).items():
        _emit_table(lines, table_name, rows)
    _emit_table(lines, "CONNECTIVITY - FRAME", _connectivity(model))
    _emit_table(lines, "CONNECTIVITY - AREA", _area_connectivity(model))
    _emit_table(lines, "FRAME SECTION ASSIGNMENTS", _frame_assignments(model))
    _emit_table(lines, "AREA SECTION ASSIGNMENTS", _area_assignments(model))
    _emit_table(lines, "FRAME LOCAL AXES ASSIGNMENTS 1 - TYPICAL", _frame_local_axes(model))
    _emit_table(lines, "FRAME END OFFSET ASSIGNMENTS", _frame_end_offsets(model))
    _emit_table(lines, "FRAME INSERTION POINT ASSIGNMENTS", _frame_insertion_points(model))
    _emit_table(lines, "LOAD PATTERN DEFINITIONS", _load_patterns(model))
    _emit_table(lines, "LOAD CASE DEFINITIONS", _load_case_definition_rows(cases))
    for table_name, rows in _case_table_rows(cases).items():
        _emit_table(lines, table_name, rows)
    _emit_table(
        lines,
        "FUNCTION - RESPONSE SPECTRUM - USER",
        _response_spectrum_function_rows(model),
    )
    _emit_table(lines, "COMBINATION DEFINITIONS", _combination_rows(model))
    _emit_table(lines, "JOINT LOADS - FORCE", _joint_loads(model))
    _emit_table(lines, "FRAME LOADS - DISTRIBUTED", _frame_dist_loads(model))
    _emit_table(lines, "FRAME LOADS - POINT", _frame_point_loads(model))
    _emit_table(lines, "FRAME LOADS - GRAVITY", _frame_gravity_loads(model))
    area_plain, area_to_frame = _area_uniform_loads(model)
    _emit_table(lines, "AREA LOADS - UNIFORM", area_plain)
    _emit_table(lines, "AREA LOADS - UNIFORM TO FRAME", area_to_frame)
    _emit_table(lines, "AREA LOADS - GRAVITY", _area_gravity_loads(model))
    _emit_table(lines, "MASS SOURCE", _mass_sources(model))

    return "\n".join(lines).rstrip("\n") + "\n"


def write_s2k(
    model: SAPModelData,
    path: Union[str, Path],
    *,
    auto_static_cases: bool = True,
) -> str:
    """Write *model* to *path* as a SAP2000 ``.s2k`` text export.

    The write is atomic (temp file + ``os.replace``) so a failed write never
    clobbers an existing file.

    Args:
        model: The :class:`SAPModelData` to export.
        path: Destination path (``.s2k`` or ``.$2k``).
        auto_static_cases: Passed through to :func:`model_to_s2k` — see there.

    Returns:
        The absolute path written.
    """
    import tempfile

    destination = Path(path)
    text = model_to_s2k(model, filename=destination.name, auto_static_cases=auto_static_cases)

    fd, tmp_path = tempfile.mkstemp(dir=str(destination.parent), suffix=".s2k.tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, destination)
    except BaseException:
        with _suppress_os():
            os.unlink(tmp_path)
        raise

    return str(destination.resolve())


def _suppress_os():
    import contextlib

    return contextlib.suppress(OSError)
