"""Physical quantities (takeoff) of a model, OpenSees-free.

Aggregates **count, length, area, volume and weight** by material, section
and group — the "Bill of Materials" summary that the GUI quantities panel,
the report pipeline and the self-weight check all share, so the three can
never disagree about what a member weighs.

The weight convention matches :mod:`fea_toolkit.model.self_weight` and
:func:`fea_toolkit.model.checks.check_self_weight_consistency`:

* a frame weighs ``section.A × material.unit_weight × length``;
* an area weighs ``net_area(area) × section.thickness × unit_weight``
  (true 3-D polygon area, openings subtracted).

``Material.unit_weight`` is a **weight density** (force / volume) already in
the model's own units, so no ``g`` conversion is involved.  Mass, if a caller
needs it, is ``weight / g_from_units(units)``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional, Union

from .._unit_scaling import force_unit_label, length_unit_label
from .openings import collect_opening_areas, net_area
from .sap_data import ShellSection

if TYPE_CHECKING:
    from .mesh_model import MeshModel
    from .sap_data import SAPModelData
    from .selection import Selection

__all__ = [
    "QuantitiesReport",
    "QuantityGroup",
    "QuantityRow",
    "model_quantities",
]


@dataclass
class QuantityRow:
    """Physical quantities of a single element.

    Attributes:
        element_id: SAP element label (frame or area).
        kind: ``"frame"`` or ``"area"``.
        section: Assigned section name (``""`` when unassigned).
        material: Resolved material name (``""`` when unresolvable).
        length: Frame chord length in model length units (``0`` for areas).
        area: Cross-section area (frames) or net surface area (areas), in
            model length² units.
        volume: ``area × length`` (frames) or ``area × thickness`` (areas),
            in model length³ units.
        weight: Volume × material weight density, in model force units.
    """

    element_id: str
    kind: str
    section: str
    material: str
    length: float = 0.0
    area: float = 0.0
    volume: float = 0.0
    weight: float = 0.0


@dataclass
class QuantityGroup:
    """Aggregated totals for one material / section / group cut."""

    count: int = 0
    length: float = 0.0
    area: float = 0.0
    volume: float = 0.0
    weight: float = 0.0

    def add(self, row: QuantityRow) -> None:
        """Accumulate one row into this group."""
        self.count += 1
        self.length += row.length
        self.area += row.area
        self.volume += row.volume
        self.weight += row.weight


@dataclass
class QuantitiesReport:
    """Per-element rows plus the aggregated totals.

    Attributes:
        rows: One :class:`QuantityRow` per weighed element, in model order.
        by_material: Totals grouped by material name.  Unlike the other
            aggregates, this includes elements whose material carries a zero
            ``unit_weight`` (their geometry is recorded, their weight is 0).
        by_section: Totals grouped by section name.
        by_group: Totals grouped by group name (an element in several groups
            is counted under each).
        total: Grand totals across all weighed elements.
        frame_total: The frame subset of :attr:`total`.
        area_total: The area subset of :attr:`total`.
        force_unit: Display label for the reported force unit.
        length_unit: Display label for the reported length unit.
    """

    rows: list[QuantityRow] = field(default_factory=list)
    by_material: dict[str, QuantityGroup] = field(default_factory=dict)
    by_section: dict[str, QuantityGroup] = field(default_factory=dict)
    by_group: dict[str, QuantityGroup] = field(default_factory=dict)
    total: QuantityGroup = field(default_factory=QuantityGroup)
    frame_total: QuantityGroup = field(default_factory=QuantityGroup)
    area_total: QuantityGroup = field(default_factory=QuantityGroup)
    force_unit: str = "kN"
    length_unit: str = "m"


def _accumulate(report: QuantitiesReport, row: QuantityRow, group_names: list[str]) -> None:
    """Add *row* to every aggregation of *report*."""
    report.rows.append(row)
    report.total.add(row)
    if row.kind == "frame":
        report.frame_total.add(row)
    else:
        report.area_total.add(row)
    report.by_material.setdefault(row.material, QuantityGroup()).add(row)
    report.by_section.setdefault(row.section, QuantityGroup()).add(row)
    for name in group_names:
        report.by_group.setdefault(name, QuantityGroup()).add(row)


def model_quantities(
    model: Union[SAPModelData, MeshModel],
    selection: Optional[Selection] = None,
) -> QuantitiesReport:
    """Compute the physical takeoff of *model* (or a *selection* within it).

    Accepts a ``SAPModelData`` or a ``MeshModel`` (both expose the same
    collections).  An element is weighed only when it is active, has a
    section assignment, and its material carries a non-zero ``unit_weight`` —
    the same guards
    :func:`fea_toolkit.model.checks.check_self_weight_consistency` and
    :func:`fea_toolkit.model.self_weight.selection_weight` apply, so the
    three computations cannot disagree.  An element whose material carries a
    zero ``unit_weight`` is not weighed (its weight is zero) but still
    contributes its geometric quantities (count, length, area and volume) to
    ``by_material``, so a material summary can report a material's geometry
    even when it weighs nothing.

    Args:
        model: A ``SAPModelData`` or ``MeshModel``.
        selection: Optional ``Selection`` narrowing the takeoff; ``None``
            takes every element.

    Returns:
        A :class:`QuantitiesReport` with per-element rows and the grouped
        totals.
    """
    from .element_context import groups_of

    if selection is not None:
        frame_ids = selection.get_frame_ids(model)
        area_ids = selection.get_area_ids(model)
    else:
        frame_ids = list(model.frame_elements)
        area_ids = list(model.area_elements)

    report = QuantitiesReport(
        force_unit=force_unit_label(getattr(model, "units", {}) or {}),
        length_unit=length_unit_label(getattr(model, "units", {}) or {}),
    )
    openings = collect_opening_areas(model.area_elements)

    # ── Frames ─────────────────────────────────────────────────────
    for eid in frame_ids:
        elem = model.frame_elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            continue
        sec_name = model.frame_assignments.get(eid)
        sec = model.sections.get(sec_name) if sec_name else None
        if sec is None or isinstance(sec, ShellSection):
            continue
        mat = model.materials.get(sec.material)
        if mat is None:
            continue
        ni = model.nodes.get(elem.node_i)
        nj = model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        area = sec.A or 0.0
        volume = area * length
        unit_weight = mat.unit_weight
        row = QuantityRow(
            element_id=eid,
            kind="frame",
            section=sec_name,
            material=sec.material,
            length=length,
            area=area,
            volume=volume,
            weight=volume * unit_weight,
        )
        if abs(unit_weight) < 1e-12:
            # Zero unit weight: keep the geometric quantities (count, volume)
            # for the material summary without weighing the element.
            row.weight = 0.0
            report.by_material.setdefault(sec.material, QuantityGroup()).add(row)
            continue
        _accumulate(report, row, groups_of(model, "Frame", eid))

    # ── Areas ──────────────────────────────────────────────────────
    for aid in area_ids:
        area_elem = model.area_elements.get(aid)
        if area_elem is None or getattr(area_elem, "inactive", False):
            continue
        sec_name = model.area_assignments.get(aid)
        sec = model.sections.get(sec_name) if sec_name else None
        if not isinstance(sec, ShellSection):
            continue
        mat = model.materials.get(sec.material)
        if mat is None:
            continue
        thickness = sec.thickness
        if thickness < 1e-12:
            continue
        verts = [
            (model.nodes[nid].x, model.nodes[nid].y, model.nodes[nid].z)
            for nid in area_elem.node_ids
            if nid in model.nodes
        ]
        if len(verts) < 3:
            continue
        area = net_area(model, area_elem, openings=openings)
        volume = area * thickness
        unit_weight = mat.unit_weight
        row = QuantityRow(
            element_id=aid,
            kind="area",
            section=sec_name,
            material=sec.material,
            length=0.0,
            area=area,
            volume=volume,
            weight=volume * unit_weight,
        )
        if abs(unit_weight) < 1e-12:
            # Zero unit weight: keep the geometric quantities (count, volume)
            # for the material summary without weighing the element.
            row.weight = 0.0
            report.by_material.setdefault(sec.material, QuantityGroup()).add(row)
            continue
        _accumulate(report, row, groups_of(model, "Area", aid))

    return report
