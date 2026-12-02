"""Structural-system identification over a parsed model, OpenSees-free.

Answers, without running a solver, the questions a first-pass *audit* of a
structural FEA model asks:

* **What are the principal materials?** — the dominant material families by
  weight (from the shared takeoff in :mod:`~fea_toolkit.model.quantities`).
* **What is the gravity system?** — whether floor diaphragms exist, whether
  they are modelled as rigid constraints or as shells, and whether there are
  beams in the diaphragm plane.
* **What is the lateral system?** — whether lateral stiffness is provided by
  walls, braced frames, moment frames, or a combination, by ruling the
  candidate systems out in turn (walls → braces → moment frames).

The classification reuses the element roles stored on the ``MeshModel``
(``frame_element_types`` / ``area_element_types``) when one is supplied — or,
for a ``MeshModel`` passed directly as *model*, the roles stored on the model
itself — and falls back to the same geometric rules otherwise.  No ``ops``
and no Qt are imported — the solver-confirmed counterpart (base-shear
tributary partition, rigid-vs-flexible diaphragm fit) lives in
``fea-audit --solver`` / the report pipeline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from .sap_data import LoadCase

if TYPE_CHECKING:
    from .mesh_model import MeshModel

__all__ = [
    "GravitySystem",
    "LateralSystem",
    "LoadCaseFamily",
    "MaterialBreakdown",
    "OrientationMix",
    "OrientationTotals",
    "SystemReport",
    "identify_systems",
]


@dataclass
class MaterialBreakdown:
    """One material family with its physical totals.

    Attributes:
        name: Material name.
        type: Material type (``"Steel"``, ``"Concrete"`` …).
        weight: Total weight in model force units.
        volume: Total volume in model length³ units.
        count: Number of elements using this material (zero-``unit_weight``
            materials are included, with zero weight).
        share: Fraction of the model's total weight (0..1).
    """

    name: str
    type: str
    weight: float
    volume: float
    count: int
    share: float


@dataclass
class OrientationTotals:
    """Counts and weights of one orientation bucket."""

    count: int = 0
    weight: float = 0.0
    length: float = 0.0  # frames only
    area: float = 0.0  # areas only


@dataclass
class OrientationMix:
    """Vertical / horizontal / inclined split of frames and areas."""

    frames: dict[str, OrientationTotals] = field(default_factory=dict)
    areas: dict[str, OrientationTotals] = field(default_factory=dict)


@dataclass
class GravitySystem:
    """The vertical-load-resisting system and its floor diaphragms.

    Attributes:
        has_diaphragm: Whether any rigid-diaphragm constraint or horizontal
            shell (slab) exists.
        diaphragm_kind: ``"rigid_constraint"`` | ``"shell"`` | ``"both"`` |
            ``"none"``.
        rigid_constraint_count: Number of ``DIAPHRAGM`` joint-constraint
            definitions.
        rigid_levels: Representative Z of each rigid diaphragm (ascending).
        slab_count: Number of horizontal (slab) shell elements.
        slab_levels: Representative Z of each slab level (ascending, rounded).
        diaphragm_beam_count: Number of beams lying in a diaphragm plane.
        description: One-line human summary.
    """

    has_diaphragm: bool
    diaphragm_kind: str
    rigid_constraint_count: int
    rigid_levels: list[float]
    slab_count: int
    slab_levels: list[float]
    diaphragm_beam_count: int
    description: str


@dataclass
class LateralSystem:
    """The lateral-load-resisting system and its constituent parts.

    Attributes:
        kind: Dominant system — ``"wall"`` | ``"braced_frame"`` |
            ``"moment_frame"`` | ``"wall_and_braced_frame"`` |
            ``"wall_and_moment_frame"`` | ``"frame"`` | ``"none"``.
        has_walls / has_braces / has_moment_frames: Presence flags.
            ``has_moment_frames`` is true only when a column and a beam are
            connected at a shared node with no bending (M2/M3) release on
            either end; otherwise the column/beam assembly is reported as
            ``"frame"``.
        wall_count / brace_count / column_count / beam_count: Element counts
            by role.
        wall_weight / brace_weight / column_weight / beam_weight: Element
            weights by role (model force units).
        description: One-line human summary.
    """

    kind: str
    has_walls: bool
    has_braces: bool
    has_moment_frames: bool
    wall_count: int
    brace_count: int
    column_count: int
    beam_count: int
    wall_weight: float
    brace_weight: float
    column_weight: float
    beam_weight: float
    description: str


@dataclass
class LoadCaseFamily:
    """Load cases grouped by analysis/load family."""

    family: str
    count: int
    case_names: list[str]


@dataclass
class SystemReport:
    """The full solver-free system identification of a model."""

    program: str
    units: dict[str, str]
    force_unit: str
    length_unit: str
    bounds: dict[str, float]
    total_weight: float
    materials: list[MaterialBreakdown]
    principal_material: str
    gravity: GravitySystem
    lateral: LateralSystem
    orientation: OrientationMix
    frame_roles: dict[str, str]
    area_roles: dict[str, str]
    load_case_families: list[LoadCaseFamily]
    load_pattern_types: dict[str, int]


def _bounds(model) -> dict[str, float]:
    """Node bounding box of *model* (``x_min`` … ``z_span``)."""
    if not model.nodes:
        return {
            "x_min": 0.0,
            "x_max": 0.0,
            "x_span": 0.0,
            "y_min": 0.0,
            "y_max": 0.0,
            "y_span": 0.0,
            "z_min": 0.0,
            "z_max": 0.0,
            "z_span": 0.0,
            "n_nodes": 0,
        }
    xs = [n.x for n in model.nodes.values()]
    ys = [n.y for n in model.nodes.values()]
    zs = [n.z for n in model.nodes.values()]
    return {
        "x_min": min(xs),
        "x_max": max(xs),
        "x_span": max(xs) - min(xs),
        "y_min": min(ys),
        "y_max": max(ys),
        "y_span": max(ys) - min(ys),
        "z_min": min(zs),
        "z_max": max(zs),
        "z_span": max(zs) - min(zs),
        "n_nodes": len(model.nodes),
    }


def _geometric_frame_role(
    dz: float,
    dh: float,
    column_vertical_ratio: float,
    classification_span_floor: float,
) -> str:
    """Geometric role of a frame element (see ``docs/element_classification.md``)."""
    az = abs(dz)
    if az > column_vertical_ratio * max(dh, classification_span_floor):
        return "column"
    if dh > classification_span_floor and az > classification_span_floor:
        return "brace"
    return "beam"


def _geometric_area_role(zs: list[float], slab_z_tolerance: float) -> str:
    """``"slab"`` for a flat (horizontal) panel, else ``"wall"``."""
    if not zs:
        return "unknown"
    return "slab" if (max(zs) - min(zs)) <= slab_z_tolerance else "wall"


def _element_roles(
    model,
    mesh_model,
    column_vertical_ratio: float,
    classification_span_floor: float,
    slab_z_tolerance: float,
) -> tuple[dict[str, str], dict[str, str]]:
    """Frame and area role maps, preferring the stored role maps.

    The Preprocessor's always-on classification (``frame_element_types`` /
    ``area_element_types``) wins when a ``MeshModel`` is supplied.  A
    ``MeshModel`` passed directly as *model* contributes the same maps, so its
    stored roles are reused rather than recomputed from geometry.  When
    neither is available the same geometric rules are applied directly to the
    parsed model.
    """
    mesh_frame = (
        getattr(mesh_model, "frame_element_types", None)
        or getattr(model, "frame_element_types", None)
        or {}
    )
    mesh_area = (
        getattr(mesh_model, "area_element_types", None)
        or getattr(model, "area_element_types", None)
        or {}
    )

    frame_roles: dict[str, str] = {}
    for eid, elem in model.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        role = mesh_frame.get(eid)
        if not role:
            ni = model.nodes.get(elem.node_i)
            nj = model.nodes.get(elem.node_j)
            if ni is not None and nj is not None:
                role = _geometric_frame_role(
                    nj.z - ni.z,
                    math.hypot(nj.x - ni.x, nj.y - ni.y),
                    column_vertical_ratio,
                    classification_span_floor,
                )
        frame_roles[eid] = role or "unknown"

    area_roles: dict[str, str] = {}
    for aid, area in model.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        role = mesh_area.get(aid)
        if not role:
            zs = [model.nodes[n].z for n in area.node_ids if n in model.nodes]
            role = _geometric_area_role(zs, slab_z_tolerance)
        area_roles[aid] = role or "unknown"
    return frame_roles, area_roles


def _material_breakdown(model, takeoff) -> list[MaterialBreakdown]:
    """Per-material totals, heaviest first, with the weight share."""
    total = takeoff.total.weight
    out = []
    for name, group in takeoff.by_material.items():
        mat = model.materials.get(name)
        share = group.weight / total if total > 0.0 else 0.0
        out.append(
            MaterialBreakdown(
                name=name,
                type=(mat.type if mat is not None else ""),
                weight=group.weight,
                volume=group.volume,
                count=group.count,
                share=share,
            )
        )
    out.sort(key=lambda m: m.weight, reverse=True)
    return out


def _orientation_mix(
    model,
    takeoff,
    column_vertical_ratio: float,
    slab_z_tolerance: float,
) -> OrientationMix:
    """Vertical / horizontal / inclined split of frames and areas, by weight."""
    frame_weight = {r.element_id: r.weight for r in takeoff.rows if r.kind == "frame"}
    area_weight = {r.element_id: r.weight for r in takeoff.rows if r.kind == "area"}
    area_surface = {r.element_id: r.area for r in takeoff.rows if r.kind == "area"}

    mix = OrientationMix()
    for key in ("vertical", "horizontal", "inclined"):
        mix.frames[key] = OrientationTotals()
    for key in ("vertical", "horizontal"):
        mix.areas[key] = OrientationTotals()

    for eid, elem in model.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        ni = model.nodes.get(elem.node_i)
        nj = model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        dx = nj.x - ni.x
        dy = nj.y - ni.y
        dz = abs(nj.z - ni.z)
        dh = math.hypot(dx, dy)
        length = math.hypot(dx, dy, nj.z - ni.z)
        if dz >= column_vertical_ratio * dh or (dh < 1e-12 and dz > 1e-12):
            orient = "vertical"
        elif dh >= column_vertical_ratio * dz or dz < 1e-12:
            orient = "horizontal"
        else:
            orient = "inclined"
        totals = mix.frames[orient]
        totals.count += 1
        totals.length += length
        totals.weight += frame_weight.get(eid, 0.0)

    for aid, area in model.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        zs = [model.nodes[n].z for n in area.node_ids if n in model.nodes]
        if not zs:
            continue
        orient = "horizontal" if (max(zs) - min(zs)) <= slab_z_tolerance else "vertical"
        totals = mix.areas[orient]
        totals.count += 1
        totals.area += area_surface.get(aid, 0.0)
        totals.weight += area_weight.get(aid, 0.0)

    return mix


def _gravity_system(
    model,
    area_roles: dict[str, str],
    frame_roles: dict[str, str],
    slab_z_tolerance: float,
    z_tolerance: float,
) -> GravitySystem:
    """Detect floor diaphragms and whether they are constraints or shells."""
    constraints = getattr(model, "constraints", None) or {}
    assignments = getattr(model, "constraint_assignments", None) or {}

    n_rigid = 0
    rigid_levels: list[float] = []
    for cname, constraint in constraints.items():
        if (getattr(constraint, "constraint_type", "") or "").upper() != "DIAPHRAGM":
            continue
        n_rigid += 1
        zs = [
            model.nodes[jid].z
            for jid, assigned in assignments.items()
            if assigned == cname and jid in model.nodes
        ]
        if zs:
            rigid_levels.append(round(sum(zs) / len(zs), 6))
    rigid_levels = sorted(set(rigid_levels))

    slab_count = 0
    slab_levels: list[float] = []
    for aid, area in model.area_elements.items():
        if getattr(area, "inactive", False):
            continue
        zs = [model.nodes[n].z for n in area.node_ids if n in model.nodes]
        if not zs:
            continue
        role = area_roles.get(aid)
        if role == "slab" or (max(zs) - min(zs)) <= slab_z_tolerance:
            slab_count += 1
            slab_levels.append(round(sum(zs) / len(zs), 6))
    slab_levels = sorted(set(slab_levels))

    levels = set(rigid_levels) | set(slab_levels)
    beam_count = 0
    for eid, elem in model.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        if frame_roles.get(eid) != "beam":
            continue
        ni = model.nodes.get(elem.node_i)
        nj = model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        mid = (ni.z + nj.z) / 2.0
        if any(abs(mid - level) <= z_tolerance for level in levels):
            beam_count += 1

    if n_rigid and slab_count:
        kind = "both"
    elif n_rigid:
        kind = "rigid_constraint"
    elif slab_count:
        kind = "shell"
    else:
        kind = "none"

    description = (
        f"{n_rigid} rigid-diaphragm constraint(s), {slab_count} slab shell(s), "
        f"{beam_count} beam(s) in a diaphragm plane"
    )
    return GravitySystem(
        has_diaphragm=kind != "none",
        diaphragm_kind=kind,
        rigid_constraint_count=n_rigid,
        rigid_levels=rigid_levels,
        slab_count=slab_count,
        slab_levels=slab_levels,
        diaphragm_beam_count=beam_count,
        description=description,
    )


def _moment_released_at_end(release, end: str) -> bool:
    """True when *release* frees a bending DOF (M2/M3) at *end*."""
    flags = release.end_i if end.upper() == "I" else release.end_j
    return bool(flags[4]) or bool(flags[5])


def _has_moment_frame(model, column_ids, beam_ids) -> bool:
    """True when a beam-column joint transfers bending moment.

    A moment frame needs at least one column and one beam connected at a
    shared node, with neither member releasing a bending DOF (M2/M3) at that
    end.  Columns and beams that merely coexist — or that meet only through a
    released (pinned) end — do not form a moment-resisting lateral path.
    """
    if not column_ids or not beam_ids:
        return False
    releases = getattr(model, "frame_releases", None) or {}
    elements = model.frame_elements

    node_columns: dict[str, list[str]] = {}
    node_beams: dict[str, list[str]] = {}
    for eid in column_ids:
        elem = elements.get(eid)
        if elem is None:
            continue
        node_columns.setdefault(elem.node_i, []).append(eid)
        node_columns.setdefault(elem.node_j, []).append(eid)
    for eid in beam_ids:
        elem = elements.get(eid)
        if elem is None:
            continue
        node_beams.setdefault(elem.node_i, []).append(eid)
        node_beams.setdefault(elem.node_j, []).append(eid)

    def _bending_released(eid: str, node: str) -> bool:
        rel = releases.get(eid)
        elem = elements.get(eid)
        if rel is None or elem is None:
            return False
        end = "I" if elem.node_i == node else "J"
        return _moment_released_at_end(rel, end)

    for node in set(node_columns) & set(node_beams):
        for cid in node_columns[node]:
            for bid in node_beams[node]:
                if not _bending_released(cid, node) and not _bending_released(bid, node):
                    return True
    return False


def _lateral_system(
    model,
    takeoff,
    frame_roles: dict[str, str],
    area_roles: dict[str, str],
) -> LateralSystem:
    """Rule the lateral system out: walls → braces → moment frames.

    A moment frame is confirmed only when at least one column-beam joint
    transfers bending moment (see :func:`_has_moment_frame`); a column/beam
    assembly without that continuity is reported as ``"frame"``.
    """
    from .selection import Selection

    brace_section_ids = set(Selection.from_brace_sections(model).get_frame_ids(model))
    authored_roles = getattr(model, "area_roles", None) or {}

    wall_ids: set[str] = set()
    brace_ids: set[str] = set()
    column_ids: set[str] = set()
    beam_ids: set[str] = set()
    for eid, role in frame_roles.items():
        if role == "brace" and eid in brace_section_ids:
            brace_ids.add(eid)
        elif role == "column":
            column_ids.add(eid)
        elif role == "beam":
            beam_ids.add(eid)
    for aid, role in area_roles.items():
        if role == "wall" or authored_roles.get(aid) == "wall":
            wall_ids.add(aid)

    frame_weight = {r.element_id: r.weight for r in takeoff.rows if r.kind == "frame"}
    area_weight = {r.element_id: r.weight for r in takeoff.rows if r.kind == "area"}

    wall_weight = sum(area_weight.get(aid, 0.0) for aid in wall_ids)
    brace_weight = sum(frame_weight.get(eid, 0.0) for eid in brace_ids)
    column_weight = sum(frame_weight.get(eid, 0.0) for eid in column_ids)
    beam_weight = sum(frame_weight.get(eid, 0.0) for eid in beam_ids)

    has_walls = bool(wall_ids)
    has_braces = bool(brace_ids)
    has_moment_frames = _has_moment_frame(model, column_ids, beam_ids)

    if has_walls and has_braces:
        kind = "wall_and_braced_frame"
    elif has_walls and has_moment_frames:
        kind = "wall_and_moment_frame"
    elif has_walls:
        kind = "wall"
    elif has_braces:
        kind = "braced_frame"
    elif has_moment_frames:
        kind = "moment_frame"
    elif column_ids or beam_ids:
        kind = "frame"
    else:
        kind = "none"

    parts = []
    if has_walls:
        parts.append(f"{len(wall_ids)} wall(s)")
    if has_braces:
        parts.append(f"{len(brace_ids)} brace(s)")
    if has_moment_frames:
        parts.append(f"{len(column_ids)} column(s) / {len(beam_ids)} beam(s)")
    if not parts and (column_ids or beam_ids):
        parts.append(
            f"{len(column_ids)} column(s), {len(beam_ids)} beam(s) "
            "(no walls, braces or moment frame)"
        )
    description = "; ".join(parts) if parts else "no structural elements"

    return LateralSystem(
        kind=kind,
        has_walls=has_walls,
        has_braces=has_braces,
        has_moment_frames=has_moment_frames,
        wall_count=len(wall_ids),
        brace_count=len(brace_ids),
        column_count=len(column_ids),
        beam_count=len(beam_ids),
        wall_weight=wall_weight,
        brace_weight=brace_weight,
        column_weight=column_weight,
        beam_weight=beam_weight,
        description=description,
    )


#: ``design_type`` values treated as lateral vs gravity for a static case.
_LATERAL_DESIGN_TYPES = frozenset({"WIND", "QUAKE", "EARTHQUAKE", "SEISMIC", "EQ"})
_GRAVITY_DESIGN_TYPES = frozenset(
    {"DEAD", "LIVE", "SUPERDEAD", "SNOW", "ROOF", "GRAVITY", "LL", "SDL", "LLR"}
)


def _case_family(lc: LoadCase) -> str:
    """Map a load case to a broad analysis/load family."""
    ctype = (getattr(lc, "case_type", "") or "").lower()
    dtyp = (getattr(lc, "design_type", "") or "").upper()
    if "modal" in ctype:
        return "modal"
    if "respspec" in ctype or "spectrum" in ctype:
        return "response_spectrum"
    if "history" in ctype or "hist" in ctype:
        return "time_history"
    if "buckle" in ctype or "buckling" in ctype:
        return "buckling"
    if "static" in ctype:
        if dtyp in _LATERAL_DESIGN_TYPES:
            return "lateral"
        if dtyp in _GRAVITY_DESIGN_TYPES:
            return "gravity"
        return "static"
    if "nonlinear" in ctype:
        return "nonlinear"
    return "other"


def _load_case_families(model) -> tuple[list[LoadCaseFamily], dict[str, int]]:
    """Load cases grouped into families, and load-pattern type counts."""
    buckets: dict[str, list[str]] = {}
    for name, lc in model.load_cases.items():
        buckets.setdefault(_case_family(lc), []).append(name)

    families = [
        LoadCaseFamily(family=family, count=len(names), case_names=names)
        for family, names in sorted(buckets.items())
    ]

    pattern_types: dict[str, int] = {}
    for lp in model.load_patterns.values():
        ptype = getattr(lp, "pattern_type", "") or "?"
        pattern_types[ptype] = pattern_types.get(ptype, 0) + 1
    return families, pattern_types


def identify_systems(
    model,
    mesh_model: Optional[MeshModel] = None,
    *,
    slab_z_tolerance: float = 0.02,
    column_vertical_ratio: float = 4.0,
    classification_span_floor: float = 0.01,
    z_tolerance: float = 0.5,
) -> SystemReport:
    """Identify the model's materials and gravity / lateral systems.

    A solver-free read over a parsed ``SAPModelData`` (or a ``MeshModel``),
    reusing the shared takeoff for weights and the element-role rules from
    ``docs/element_classification.md``.  A moment frame is confirmed only when
    a column and a beam are connected at a shared node with no bending (M2/M3)
    release on either end.

    Args:
        model: A parsed ``SAPModelData`` (or ``MeshModel``).
        mesh_model: Optional preprocessed ``MeshModel`` whose
            ``frame_element_types`` / ``area_element_types`` are preferred over
            the geometric fallback.  When *model* itself is a ``MeshModel``,
            its own role maps are used even when *mesh_model* is ``None``.
        slab_z_tolerance: Area horizontality tolerance (slab vs wall).
        column_vertical_ratio: ``dz > ratio × dh`` ⇒ column.
        classification_span_floor: Span floor for the column / brace rules.
        z_tolerance: Tolerance for matching a beam's mid-Z to a diaphragm level.

    Returns:
        A :class:`SystemReport` (see its attribute docs).
    """
    from .quantities import model_quantities

    takeoff = model_quantities(model)
    frame_roles, area_roles = _element_roles(
        model,
        mesh_model,
        column_vertical_ratio,
        classification_span_floor,
        slab_z_tolerance,
    )
    materials = _material_breakdown(model, takeoff)
    families, pattern_types = _load_case_families(model)
    return SystemReport(
        program=getattr(model, "program", "") or "",
        units=dict(getattr(model, "units", {}) or {}),
        force_unit=takeoff.force_unit,
        length_unit=takeoff.length_unit,
        bounds=_bounds(model),
        total_weight=takeoff.total.weight,
        materials=materials,
        principal_material=materials[0].name if materials else "",
        gravity=_gravity_system(model, area_roles, frame_roles, slab_z_tolerance, z_tolerance),
        lateral=_lateral_system(model, takeoff, frame_roles, area_roles),
        orientation=_orientation_mix(model, takeoff, column_vertical_ratio, slab_z_tolerance),
        frame_roles=frame_roles,
        area_roles=area_roles,
        load_case_families=families,
        load_pattern_types=pattern_types,
    )


def format_system_report(report: SystemReport, fmt: str = "text") -> str:
    """Render a :class:`SystemReport` as ``"text"`` or ``"markdown"``."""
    fu = report.force_unit
    lu = report.length_unit
    md = fmt == "markdown"
    lines: list[str] = []

    def heading(s: str) -> None:
        lines.append(f"\n## {s}" if md else f"\n── {s} ──")

    heading("Structural system identification")
    lines.append(f"Program: {report.program or 'unknown'}")
    lines.append(f"Units: {report.units}")
    b = report.bounds
    lines.append(
        f"Extents: X {b['x_span']:.2f} × Y {b['y_span']:.2f} × Z {b['z_span']:.2f} {lu} "
        f"({b['n_nodes']} nodes)"
    )
    lines.append(f"Total self-weight: {report.total_weight:.1f} {fu}")

    heading("Principal materials")
    if report.materials:
        if md:
            lines.append("| Material | Type | Weight | Volume | Count | Share |")
            lines.append("|---|---|---:|---:|---:|---:|")
        for m in report.materials:
            if md:
                lines.append(
                    f"| {m.name} | {m.type} | {m.weight:.1f} {fu} | {m.volume:.2f} | "
                    f"{m.count} | {m.share * 100:.1f}% |"
                )
            else:
                lines.append(f"  {m.name} ({m.type}): {m.weight:.1f} {fu} ({m.share * 100:.1f}%)")
    else:
        lines.append("  (no weighed elements)")

    heading("Gravity system")
    g = report.gravity
    lines.append(f"  Diaphragm: {g.diaphragm_kind.replace('_', ' ')}")
    lines.append(f"  {g.description}")
    if g.rigid_levels:
        lines.append(f"  Rigid levels: {', '.join(f'{z:.2f}' for z in g.rigid_levels)}")
    if g.slab_levels:
        lines.append(f"  Slab levels: {', '.join(f'{z:.2f}' for z in g.slab_levels)}")

    heading("Lateral system")
    lat = report.lateral
    lines.append(f"  System: {lat.kind.replace('_', ' ')}")
    lines.append(f"  {lat.description}")
    if md:
        lines.append("| Role | Count | Weight |")
        lines.append("|---|---:|---:|")
        for role, count, weight in (
            ("wall", lat.wall_count, lat.wall_weight),
            ("brace", lat.brace_count, lat.brace_weight),
            ("column", lat.column_count, lat.column_weight),
            ("beam", lat.beam_count, lat.beam_weight),
        ):
            lines.append(f"| {role} | {count} | {weight:.1f} {fu} |")
    else:
        lines.append(f"    wall:   {lat.wall_count:>6}  {lat.wall_weight:>12.1f} {fu}")
        lines.append(f"    brace:  {lat.brace_count:>6}  {lat.brace_weight:>12.1f} {fu}")
        lines.append(f"    column: {lat.column_count:>6}  {lat.column_weight:>12.1f} {fu}")
        lines.append(f"    beam:   {lat.beam_count:>6}  {lat.beam_weight:>12.1f} {fu}")

    heading("Orientation (frames)")
    o = report.orientation
    if md:
        lines.append("| Orientation | Count | Length | Weight |")
        lines.append("|---|---:|---:|---:|")
        for key in ("vertical", "horizontal", "inclined"):
            t = o.frames[key]
            lines.append(f"| {key} | {t.count} | {t.length:.1f} {lu} | {t.weight:.1f} {fu} |")
    else:
        for key in ("vertical", "horizontal", "inclined"):
            t = o.frames[key]
            lines.append(f"    {key:<12} {t.count:>6}  {t.weight:>12.1f} {fu}")

    heading("Orientation (shells)")
    if md:
        lines.append("| Orientation | Count | Area | Weight |")
        lines.append("|---|---:|---:|---:|")
        for key in ("vertical", "horizontal"):
            t = o.areas[key]
            lines.append(f"| {key} | {t.count} | {t.area:.1f} {lu}² | {t.weight:.1f} {fu} |")
    else:
        for key in ("vertical", "horizontal"):
            t = o.areas[key]
            lines.append(f"    {key:<12} {t.count:>6}  {t.weight:>12.1f} {fu}")

    heading("Load cases")
    if report.load_case_families:
        for fam in report.load_case_families:
            names = ", ".join(fam.case_names)
            lines.append(f"  {fam.family} ({fam.count}): {names}")
    else:
        lines.append("  (none)")

    heading("Load pattern types")
    if report.load_pattern_types:
        for ptype, count in sorted(report.load_pattern_types.items()):
            lines.append(f"  {ptype}: {count}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    """Command-line entry point for the ``fea-audit`` system identification.

    Usage::

        python -m fea_toolkit.model.system_identification path/to/model.s2k
        python -m fea_toolkit.model.system_identification model.s2k --format markdown --out audit.md

    Returns:
        Process exit code: ``0`` when a system was identified, ``1`` when the
        model has no structural elements to classify, ``2`` on a usage/file
        error.
    """
    import argparse
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(
        prog="fea-audit",
        description="Identify the structural systems of a SAP2000 / ETABS model.",
    )
    parser.add_argument(
        "path",
        help="Path to the .s2k / .$2k / .e2k / .$et file to audit.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "markdown"),
        default="text",
        help="Report format (default: text).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Write the report to this file instead of stdout.",
    )
    parser.add_argument(
        "--z-tolerance",
        type=float,
        default=0.5,
        metavar="Z",
        help="Tolerance (model length units) for matching beams to a diaphragm level.",
    )
    parser.add_argument(
        "--solver",
        action="store_true",
        help=(
            "Run the solver-confirmed pass: an OpenSees modal + gravity-static "
            "run reporting natural periods, mass participation, seismic mass and "
            "base reactions (reuses the review's analysis phase)."
        ),
    )
    parser.add_argument(
        "--num-modes",
        type=int,
        default=12,
        help="Number of modes to compute in the solver-confirmed pass (default: 12).",
    )
    parser.add_argument(
        "--load-verify",
        action="store_true",
        help="Also run applied-vs-reaction load verification (implies --solver).",
    )

    args = parser.parse_args(argv)
    source = Path(args.path).expanduser()
    if not source.exists():
        print(f"error: file not found: {source}", file=sys.stderr)
        return 2

    try:
        if source.suffix.lower() in (".e2k", ".$et"):
            from ..io.e2k_parser import ETABSParser

            parser_obj = ETABSParser(source)
        else:
            from ..io.s2k_parser import SAP2000Parser

            parser_obj = SAP2000Parser(source)
        parser_obj.parse()
        model = parser_obj.get_model_data()
    except Exception as exc:  # pragma: no cover - file errors are environment-specific
        print(f"error: could not parse {source}: {exc}", file=sys.stderr)
        return 2

    report = identify_systems(model, z_tolerance=args.z_tolerance)
    text = format_system_report(report, fmt=args.format)

    if args.solver or args.load_verify:
        from .review import review_model

        analysis = review_model(
            model,
            include_analysis=True,
            analysis_config={"num_modes": args.num_modes, "load_verify": args.load_verify},
        ).get("analysis")
        confirmation = format_solver_confirmation(analysis, report.force_unit, report.units)
        if confirmation:
            text = text + "\n" + confirmation

    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text)

    has_elements = bool(report.frame_roles) or bool(report.area_roles)
    return 0 if has_elements else 1


def format_solver_confirmation(analysis, force_unit: str, units: Optional[dict] = None) -> str:
    """Render a compact solver-confirmed summary from a review analysis dict.

    The analysis dict is produced by
    :func:`fea_toolkit.model.review.review_model` (``include_analysis=True``),
    so the numbers reuse the review's proven modal + static pass rather than a
    second, drifting solver path.

    Args:
        analysis: The ``result["analysis"]`` dict (or ``None``).
        force_unit: Display label for the reported force unit.
        units: Optional model units dict (``{"F": ..., "L": ...}``).  When
            given, the seismic mass is converted to tonnes for display
            (``mass_source.total_mass`` is in the model's consistent mass
            unit — kg for N·m, tonnes for kN·m).  ``None`` preserves the
            raw value for callers that pre-scaled it.

    Returns:
        A short human-readable block, or ``""`` when *analysis* is ``None``.
    """
    if analysis is None:
        return ""
    lines = ["\n── Solver-confirmed (OpenSees) ──"]
    if analysis.get("error"):
        lines.append(f"  analysis failed: {analysis['error']}")
        return "\n".join(lines)

    periods = analysis.get("periods") or []
    if periods:
        shown = ", ".join(f"{p:.3f}" for p in periods[:5])
        lines.append(f"  Natural periods (s): {shown}")

    participation = analysis.get("mass_participation") or []
    if participation:
        first = participation[0]
        lines.append(
            f"  Fundamental: T1 = {first.get('period', 0.0):.3f} s "
            f"(Mx {first.get('mx', 0.0):.1f}, My {first.get('my', 0.0):.1f})"
        )
        mx = sum(m.get("mx", 0.0) for m in participation)
        my = sum(m.get("my", 0.0) for m in participation)
        lines.append(f"  Cumulative participation: Mx {mx:.1f}, My {my:.1f}")

    mass = analysis.get("mass_source") or {}
    if mass:
        total_mass = mass.get("total_mass", 0.0) or 0.0
        if units:
            from .._unit_scaling import mass_to_si_factor

            # ``mass_source.total_mass`` is in the model's consistent mass
            # unit (kg for N·m, tonnes for kN·m).  Report tonnes: convert
            # SI-mass (kg) → tonnes — a no-op when the payload is already
            # in tonnes.
            total_mass = total_mass * mass_to_si_factor(units) / 1000.0
        lines.append(
            f"  Seismic mass {total_mass:.1f} t "
            f"(weight {mass.get('total_weight', 0.0):.1f} {force_unit})"
        )

    static = analysis.get("static") or {}
    rxns = static.get("summed_reactions") or {}
    if rxns:
        lines.append(
            f"  Base reactions (gravity): "
            f"Fx {rxns.get('fx', 0.0):.1f}, Fy {rxns.get('fy', 0.0):.1f}, "
            f"Fz {rxns.get('fz', 0.0):.1f} {force_unit}"
        )

    verification = analysis.get("load_verification") or []
    if verification:
        lines.append(f"  Load verification: {len(verification)} pattern(s) checked")

    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
