"""Self-weight of a model, or of a selection within it.

Computed purely from geometry and material properties, OpenSees-free, so it can
serve both a whole-model audit (as :func:`check_self_weight_consistency` does in
``checks.py``) and a right-click "what does this selection weigh" read-out in the
GUI.  The math matches the self-weight *application* path in ``opensees/_loads.py``:

* a frame weighs ``section.A × material.unit_weight × length``;
* an area weighs ``net_area(area) × thickness × unit_weight`` (openings
  subtracted).

The computation itself lives in :func:`fea_toolkit.model.quantities.
model_quantities`; this module delegates to it so a selection weighed here
can never disagree with ``check_self_weight_consistency`` or the report
pipeline.

``unit_weight`` is a **weight** density (force / volume) in the model's own
units, so no ``g`` conversion is involved in reporting weight.  (Mass would be
``weight / g_from_units(units)``, which callers can do if they need it.)
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Union

if TYPE_CHECKING:
    from .mesh_model import MeshModel
    from .sap_data import SAPModelData
    from .selection import Selection

__all__ = ["SelectionWeight", "selection_weight", "storey_gravity_loads"]


@dataclass
class SelectionWeight:
    """Self-weight of a set of frames and areas.

    Attributes:
        frame_weight: Total weight of the included frame elements.
        area_weight: Total weight of the included area (shell) elements.
        frame_count: Number of frame elements actually weighed.
        area_count: Number of area elements actually weighed.
        unit: Canonical force-unit label for the weights (``"kN"``, ``"kip"`` …).
    """

    frame_weight: float = 0.0
    area_weight: float = 0.0
    frame_count: int = 0
    area_count: int = 0
    unit: str = "kN"

    @property
    def total(self) -> float:
        """Frame plus area weight."""
        return self.frame_weight + self.area_weight

    @property
    def count(self) -> int:
        """Number of elements weighed (frames + areas)."""
        return self.frame_count + self.area_count


def selection_weight(
    model: Union["SAPModelData", "MeshModel"],
    selection: Optional["Selection"] = None,
) -> SelectionWeight:
    """Compute the self-weight of *selection* within *model* (the whole model
    when *selection* is ``None``).

    Elements are skipped when they are inactive (split/meshed parents), have no
    section assignment, or their material carries no ``unit_weight`` — the same
    guards ``check_self_weight_consistency`` applies, so the two sums cannot
    disagree about what a member weighs.

    Args:
        model: A ``SAPModelData`` or ``MeshModel`` (both expose ``frame_elements``,
            ``area_elements``, ``nodes``, ``sections``, ``materials`` and the
            ``frame_assignments`` / ``area_assignments`` maps).
        selection: Optional ``Selection`` narrowing the computation; ``None``
            weighs every element.

    Returns:
        A :class:`SelectionWeight` with the totals and the element counts.
    """
    # The weight computation is delegated to ``model/quantities.py`` — the
    # single shared takeoff — so a selection weighed here can never disagree
    # with ``check_self_weight_consistency`` or the report pipeline.
    from .quantities import model_quantities

    takeoff = model_quantities(model, selection=selection)
    return SelectionWeight(
        frame_weight=takeoff.frame_total.weight,
        area_weight=takeoff.area_total.weight,
        frame_count=takeoff.frame_total.count,
        area_count=takeoff.area_total.count,
        unit=takeoff.force_unit,
    )


def _pattern_carries_self_weight(model: Union["SAPModelData", "MeshModel"], pattern: str) -> bool:
    """Whether *pattern* carries frame self-weight.

    Mirrors the solver's gate in ``opensees/_loads.py``: a pattern applies
    self-weight only when its ``LoadPattern.self_weight_factor`` is non-zero.
    A pattern with no ``LoadPattern`` entry (or a model with none) carries
    none.
    """
    load_pattern = getattr(model, "load_patterns", {}).get(pattern)
    return (
        load_pattern is not None
        and float(getattr(load_pattern, "self_weight_factor", 0.0) or 0.0) != 0.0
    )


def storey_gravity_loads(
    model: Union["SAPModelData", "MeshModel"],
    z_tolerance: float = 0.5,
    *,
    frame_ids: Optional[set[str]] = None,
    node_ids: Optional[set[str]] = None,
    pattern: Optional[str] = None,
) -> list[tuple[float, float, list[str], dict[str, float]]]:
    """Per-storey gravity load ``Yᵢ`` — the Direct Analysis Method's notional-load base.

    Tallies the downward gravity acting at each storey level so a caller can emit
    AISC 360-16 §C2.2b notional loads ``Nᵢ = 0.002·α·Yᵢ``:

    * each active frame element contributes its self-weight
      ``A × unit_weight × L``, split **half to each end node**;
    * each downward joint load (``fz < 0``) contributes ``|fz|`` at its node.

    The tally is **scopable**: ``frame_ids`` (when not ``None``) restricts the
    frame self-weight to those frames, and ``node_ids`` (when not ``None``)
    restricts the storey levels, the joint-load tally and the node set a
    notional load is placed on.  ``None`` (the default) tallies the whole
    model.

    Each node's contribution is attributed to the storey level its Z coordinate
    clusters into (via
    :func:`fea_toolkit.model.storey_response.storey_levels_from_z`, the same
    greedy clustering :func:`~fea_toolkit.model.stories.identify_stories` uses).
    Area (shell) self-weight is **not** tallied — the notional load is a
    steel-frame provision and slab self-weight attribution (net area, openings)
    is a separate refinement.

    Two further limits are deliberate:

    * **Unfactored, pattern-merged.**  Self-weight and downward joint loads are
      summed as-authored — no load-pattern or load-combination factor is
      applied — so the result is the *unfactored* gravity.  The one multiplier
      the tally does apply is a pattern's *authored* ``self_weight_factor``,
      and only to frame self-weight when a single ``pattern`` is isolated (see
      the ``pattern`` argument): it is part of the source model's pattern
      definition (SAP2000's ``SelfWtMult``), not a load-combination factor.
      Contributions from
      different load patterns (e.g. ``DEAD`` and ``LIVE``) are merged into one
      total, so a single call cannot reproduce a factored combination's
      per-pattern weights (``1.2·DEAD + 1.6·LIVE``).  To keep the DEAD and LIVE
      contributions distinct, tally them **separately** by passing ``pattern`` —
      ``pattern="DEAD"`` keeps the frame self-weight and the DEAD joint loads,
      while ``pattern="LIVE"`` excludes the frame self-weight (a live pattern's
      ``self_weight_factor`` is zero) and keeps only the LIVE joint loads — then
      merge the per-pattern results under the case factors.  Factoring the
      **merged** total via the case definition is correct **only** when the
      combination's effective gravity factor is identical at every storey — the
      DEAD and LIVE storey distributions being proportional, or the DEAD and
      LIVE factors being equal (equal factors give the identical effective
      factor at every storey despite differing distributions) — a merged total
      cannot recover differing per-pattern contributions otherwise.
    * **Span loads are not tallied.**  Only member self-weight and downward
      *joint* loads contribute; a frame carrying a downward **distributed**
      (span) load — e.g. a floor load on a beam — contributes nothing here
      unless it is also modelled as joint loads.  Models whose governing
      gravity sits on frame spans must convert those span loads to equivalent
      joint loads (or extend this helper) before the notional load is computed.

    Args:
        model: A ``SAPModelData`` or ``MeshModel``.
        z_tolerance: Storey-clustering band, in model length units.
        frame_ids: Optional set of frame element ids restricting the self-weight
            tally; ``None`` (default) tallies every active frame.
        node_ids: Optional set of node ids restricting the storey levels, the
            joint-load tally and the placement node set; ``None`` (default) uses
            every node.
        pattern: Optional source load pattern.  When set, the tally is
            restricted to that pattern: only joint loads tagged *pattern*
            contribute, and frame self-weight is scaled by the pattern's
            *authored* ``self_weight_factor`` (a zero factor omits it — a LIVE
            pattern; a one factor keeps it full — a DEAD pattern; a partial
            factor such as 0.5 scales it).  Joint loads are never scaled by
            this factor.  ``None`` (default) tallies every pattern merged.

    Returns:
        ``[(elevation, gravity_force, node_ids, node_gravity), ...]`` ascending
        by elevation, where ``node_ids`` are the node ids at that level and
        ``node_gravity`` is ``{node_id: contribution}`` — the per-node share of
        the level's gravity, for proportional notional-load placement.
    """
    import math

    from .storey_response import storey_levels_from_z

    if node_ids is None:
        node_keys = list(model.nodes)
    else:
        node_keys = [nid for nid in model.nodes if nid in node_ids]
    levels = storey_levels_from_z([model.nodes[k].z for k in node_keys], z_tolerance)

    # node id → its clustered elevation
    node_elev: dict[str, float] = {}
    node_ids_at: dict[float, list[str]] = {}
    for elev, idxs in levels:
        ids = [node_keys[i] for i in idxs]
        node_ids_at[float(elev)] = ids
        for nid in ids:
            node_elev[nid] = float(elev)

    gravity: dict[float, float] = {float(elev): 0.0 for elev, _ in levels}
    node_gravity: dict[str, float] = {}
    include_self_weight = pattern is None or _pattern_carries_self_weight(model, pattern)
    # The source pattern's *authored* self-weight multiplier scales the frame
    # self-weight (a DEAD pattern with ``self_weight_factor = 0.5`` halves it);
    # joint loads are tallied as-authored below and never scaled by it.
    swf = 1.0
    if pattern is not None:
        load_pattern = model.load_patterns.get(pattern)
        if load_pattern is not None:
            swf = float(getattr(load_pattern, "self_weight_factor", 0.0) or 0.0)

    # ── Frame self-weight, half to each end node ──
    for elem in model.frame_elements.values():
        if not include_self_weight:
            continue
        if getattr(elem, "inactive", False):
            continue
        if frame_ids is not None and elem.elem_id not in frame_ids:
            continue
        sec_name = model.frame_assignments.get(elem.elem_id)
        sec = model.sections.get(sec_name) if sec_name else None
        if sec is None:
            continue
        mat = model.materials.get(sec.material)
        if mat is None:
            continue
        unit_weight = getattr(mat, "unit_weight", 0.0) or 0.0
        area = getattr(sec, "A", 0.0) or 0.0
        if unit_weight <= 0.0 or area <= 0.0:
            continue
        ni = model.nodes.get(elem.node_i)
        nj = model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        weight = area * unit_weight * length * swf
        for nid in (elem.node_i, elem.node_j):
            elev = node_elev.get(nid)
            if elev is not None:
                gravity[elev] += 0.5 * weight
                node_gravity[nid] = node_gravity.get(nid, 0.0) + 0.5 * weight

    # ── Downward joint loads ──
    for load in model.joint_loads:
        if pattern is not None and load.pattern != pattern:
            continue
        if node_ids is not None and load.node_id not in node_ids:
            continue
        if load.fz < 0.0:
            elev = node_elev.get(load.node_id)
            if elev is not None:
                gravity[elev] += -load.fz
                node_gravity[load.node_id] = node_gravity.get(load.node_id, 0.0) + (-load.fz)

    return [
        (
            elev,
            gravity[elev],
            node_ids_at.get(elev, []),
            {nid: node_gravity.get(nid, 0.0) for nid in node_ids_at.get(elev, [])},
        )
        for elev, _ in levels
    ]
