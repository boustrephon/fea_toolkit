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

__all__ = ["SelectionWeight", "selection_weight"]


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
