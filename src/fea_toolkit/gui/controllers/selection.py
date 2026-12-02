"""Map a viewport pick back to the model entity behind it.

The *forward* half of selection sync (``docs/gui_roadmap.md`` design rule 7): a
click in the 3-D view identifies a *rendered* cell, and this module turns that
into the SAP label of the entity -- ``("frame_elements", "12")`` -- which the
tree can then select and scroll to.

Qt-free on purpose, like :mod:`fea_toolkit.gui.models.model_index`: the mapping
is pure data logic, so it is unit-tested without Qt
(``tests/test_gui_selection_index.py``).

**Why the cell id, and where it comes from.**  PyVista's
``enable_mesh_picking`` hands its callback the picked *actor* (``use_actor=True``)
and nothing else -- verified against pyvista 0.48.1; the cell index lives on the
scene picker (``plotter.iren.picker.GetCellId()``), which ``enable_mesh_picking``
assigns itself.  The actor identifies the *batch* (which category was hit) and
the cell index identifies the element *within* it; because every backend builds
its meshes in geometry order, the lookup is a plain list index.  See
``docs/dev_notes.md`` -> *PyVista picking contract*.
"""

from dataclasses import dataclass, field
from typing import Any, Optional

# The face-counting rule is a fact about the *renderer* — how many faces it builds
# per element — so it is imported rather than restated here, where a stale copy is
# invisible until a click selects the wrong element.
from ...plotting.renderers.base import polygon_face_count

__all__ = ["CATEGORY_GROUPS", "CATEGORY_NOUNS", "SelectionIndex", "selection_set_op"]

#: Render category -> the model tree group key holding its entities
#: (keys as defined by ``models/model_index.py``).
CATEGORY_GROUPS = {
    "frames": "frame_elements",
    "shells": "area_elements",
    "nodes": "nodes",
    "links": "links",
    "springs": "springs",
}

#: Render category -> the singular noun the message log uses for it.
#:
#: Kept alongside :data:`CATEGORY_GROUPS` and matching the tree's own group labels
#: ("Frame Elements", "Area Elements") so a message names an entity in the same
#: vocabulary as the row it selected — "Selected node 146 …" rather than a bare
#: number whose kind the reader has to infer.
CATEGORY_NOUNS = {
    "frames": "frame element",
    "shells": "area element",
    "nodes": "node",
    "links": "link",
    "springs": "spring",
}

#: Render category -> the identity attribute its entities carry.
_LABEL_ATTRS = {
    "frames": "elem_id",
    "shells": "area_id",
    "nodes": "node_id",
    "links": "link_id",
    "springs": "node_id",
}


@dataclass
class SelectionIndex:
    """Forward map: ``(render category, cell index) -> SAP label``.

    Attributes:
        frames: Frame geometries **in render order**.
        shells: Shell geometries in render order.
        nodes: Node geometries in render order.
    """

    frames: list = field(default_factory=list)
    shells: list = field(default_factory=list)
    nodes: list = field(default_factory=list)
    links: list = field(default_factory=list)
    springs: list = field(default_factory=list)

    @classmethod
    def from_viewer(cls, viewer: Any) -> "SelectionIndex":
        """Build the index from a displayed ``ModelViewer``.

        Args:
            viewer: A ``ModelViewer``; its geometry is extracted if needed.

        Returns:
            An index matching the batches the backend rendered.
        """
        frames, shells, nodes = viewer.geometry()
        links = viewer.link_geometry()
        springs = viewer.spring_geometry()
        return cls(
            frames=list(frames),
            shells=list(shells),
            nodes=list(nodes),
            links=list(links),
            springs=list(springs),
        )

    # ── Lookup ──────────────────────────────────────────────────────

    def group_key(self, category: str) -> Optional[str]:
        """Tree group key that holds *category*'s entities, or ``None``."""
        return CATEGORY_GROUPS.get(category)

    def label(self, category: str, cell_id: int) -> Optional[str]:
        """SAP label of the entity that was rendered as *cell_id*.

        Args:
            category: ``"frames"``, ``"shells"`` or ``"nodes"``.
            cell_id: Cell index reported by the scene picker.

        Returns:
            The SAP label, or ``None`` when the category is unknown or the
            index falls outside the batch.
        """
        if cell_id is None or cell_id < 0:
            return None
        if category == "shells":
            return self._shell_label(cell_id)
        geometries = {
            "frames": self.frames,
            "nodes": self.nodes,
            "links": self.links,
            "springs": self.springs,
        }.get(category)
        if geometries is None or cell_id >= len(geometries):
            return None
        return self._identify(geometries[cell_id], category)

    # ── Helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _identify(entity: Any, category: str) -> Optional[str]:
        """Read *entity*'s SAP label for *category* (``None`` when blank)."""
        attr = _LABEL_ATTRS.get(category)
        if attr is None:
            return None
        return str(getattr(entity, attr, "") or "") or None

    def _shell_label(self, cell_id: int) -> Optional[str]:
        """Resolve a rendered *cell* index to its area element.

        ``PyVistaRenderer.render_shells`` draws each element as its own polygon —
        one face for a triangle or a quad, and a fan of ``n - 2`` for a 5+ sided
        element — so a cell index has to be walked down that cumulative count.
        The count comes from :func:`~fea_toolkit.plotting.renderers.base.polygon_face_count`
        rather than being recomputed here: when the renderer emitted fan triangles
        and this assumed one face per quad, a click on a slab resolved to the wrong
        element (or to none), which looks exactly like the click doing nothing.
        """
        offset = 0
        for shell in self.shells:
            faces = polygon_face_count(len(shell.vertices))
            if cell_id < offset + faces:
                return self._identify(shell, "shells")
            offset += faces
        return None


def selection_set_op(
    current: tuple[set, set, set, set],
    incoming: tuple[set, set, set, set],
    op: str,
) -> tuple[set, set, set, set]:
    """Combine ``(frames, areas, nodes, links)`` set quadruples under *op*.

    The set-arithmetic core shared by the marquee modifiers and the tree's
    right-click **Add / Remove / Invert in selection** — one spelling, so the
    viewport and the tree can never disagree on what "add" means.

    Args:
        current: ``(frame_ids, area_ids, node_ids, link_ids)`` already selected.
        incoming: ``(frame_ids, area_ids, node_ids, link_ids)`` the operation
            names.
        op: ``"replace"``, ``"union"``, ``"difference"`` or ``"toggle"``
            (toggle = symmetric difference, i.e. invert membership).

    Returns:
        The new ``(frame_ids, area_ids, node_ids, link_ids)`` quadruple.
    """
    cf, ca, cn, cl = current
    nf, na, nn, nl = incoming
    if op == "union":
        return cf | nf, ca | na, cn | nn, cl | nl
    if op == "difference":
        return cf - nf, ca - na, cn - nn, cl - nl
    if op == "toggle":
        return cf ^ nf, ca ^ na, cn ^ nn, cl ^ nl
    return nf, na, nn, nl  # replace
