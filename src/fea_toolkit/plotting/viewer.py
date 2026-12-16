"""Backend-agnostic 3D model viewer for structural models and results.

Usage::

    from fea_toolkit.plotting.viewer import ModelViewer

    # From an AnalysisBuilder
    viewer = ModelViewer(builder)
    viewer.show_model(show_nodes=True, color_by_section=True)
    viewer.show()

    # From a MeshModel directly (no builder needed)
    viewer = ModelViewer(mesh_model=mm)
    viewer.show_model(show_nodes=True, color_by_section=True)
    viewer.show()

    # From a MeshModel with collapsed parents (unsplit geometry)
    viewer = ModelViewer(mesh_model=mm, collapse_to_parents=True)

    # With results (requires builder or explicit data)
    viewer.overlay_deformed(scale=50)
    viewer.highlight_elements(frame_ids=["1", "5"], label="Check")
    viewer.export_html("report.html")
"""

import logging
import warnings
from collections.abc import Iterable
from typing import Any, Optional, Union

import numpy as np

from ..model.geometry import frame_end_offsets_global, link_orientation
from ..model.link_display import (
    LINK_LENGTH_FRACTION,
    RIGID_TIE_FRACTION,
    LinkDisplayBox,
    link_display_box,
    link_is_rigid,
    max_link_translational_stiffness,
    spring_display_box,
)
from ..model.load_glyphs import area_load_values, extract_load_glyphs
from .renderers import (
    AnnotationDef,
    FrameGeom,
    HighlightDef,
    JointGeom,
    LinkGeom,
    NodeGeom,
    RenderBackend,
    ShellGeom,
    SpringGeom,
)
from .renderers.base import RestraintGeom
from .viz_common import categorical_palette

logger = logging.getLogger(__name__)


def _resolve_backend(backend: str, **kwargs) -> RenderBackend:
    """Import and instantiate a render backend by name."""
    if backend == "pyvista":
        from .renderers.pyvista import PyVistaRenderer

        return PyVistaRenderer(**kwargs)
    elif backend == "rhino":
        raise ImportError("Rhino backend requires Rhino 8 and is not yet implemented.")
    else:
        raise ValueError(f"Unknown render backend: {backend!r}. Choices: 'pyvista', 'rhino'.")


def _section_names(model: Any) -> set[str]:
    """Every section name *model* references — definitions plus assignments.

    A results archive's display model carries section *names* on its element
    assignments but no section *definitions* (``sections`` is empty), so the
    palette must be built from the union or such a model renders grey.
    """
    names = set(getattr(model, "sections", {}) or {})
    names.update((getattr(model, "frame_assignments", {}) or {}).values())
    names.update((getattr(model, "area_assignments", {}) or {}).values())
    names.discard("")
    names.discard(None)
    return names


def _section_palette(
    names: Iterable[str],
) -> dict[str, tuple[float, float, float]]:
    """Build a deterministic colour map from section names.

    Thin wrapper over :func:`fea_toolkit.plotting.viz_common.categorical_palette`
    — one spelling of the palette, shared with the GUI's colour-by resolver.
    """
    return categorical_palette(names)


def _link_property_names(model: Any) -> set[str]:
    """Every link property name *model* references — definitions plus assignments.

    A link is coloured by its assigned property rather than by section, so the
    palette must cover the properties actually assigned (and any defined but
    unassigned ones, so a definition still has a stable colour).
    """
    names = set(getattr(model, "link_properties", {}) or {})
    names.update((getattr(model, "link_assignments", {}) or {}).values())
    names.discard("")
    return names


def _end_force_values(entry: dict, quantity: str, use_local: bool) -> Optional[tuple[float, float]]:
    """Extract ``(value_at_i, value_at_j)`` for *quantity* from one element entry.

    Tolerates the key conventions used across the toolkit:

    * ``{q}_i`` / ``{q}_j`` keys (with a ``_local`` suffix when *use_local*),
      e.g. ``mz_i_local`` / ``Mz_j`` — lower- and upper-case spellings;
    * the bare ``{quantity}`` (I-end) + ``{quantity}_j`` (J-end) form produced
      by :meth:`AnalysisBuilder.extract_static_element_forces`, which is
      always in local coordinates.

    Returns:
        ``(value_i, value_j)``, or ``None`` when no matching key is present.
    """
    q_low = quantity.lower()
    if use_local:
        # Local values only: an explicit ``_local`` suffix, or the bare
        # ``{quantity}`` / ``{quantity}_j`` form produced by
        # :meth:`AnalysisBuilder.extract_static_element_forces` (always local).
        # The bare ``{q}_i`` / ``{q}_j`` keys are documented **global** results
        # and must not be read as local values.
        pairs = (
            (f"{q_low}_i_local", f"{q_low}_j_local"),
            (f"{quantity}_i_local", f"{quantity}_j_local"),
            (quantity, f"{quantity}_j"),
        )
    else:
        # Global values only: ``{q}_i`` / ``{q}_j`` (lower- and upper-case
        # spellings).  The bare local form must not be read as a global value.
        pairs = (
            (f"{q_low}_i", f"{q_low}_j"),
            (f"{quantity}_i", f"{quantity}_j"),
        )
    for i_key, j_key in pairs:
        # Match on the I-end key: it identifies the key convention, and in
        # the builder form the I-end key is the bare quantity (``"Mz"``) whose
        # J-end partner is ``"Mz_j"``.
        if i_key in entry:
            return float(entry[i_key]), float(entry.get(j_key, 0.0))
    return None


def _local_end_tuple(entry: dict) -> Optional[tuple]:
    """The I-end local force 6-tuple ``(N, Vy, Vz, T, My, Mz)`` from a force entry.

    Reads only the **local** spellings — the lower-case ``*_i_local`` aliases,
    the capitalized ``*_i_local`` spellings, and the builder's bare upper-case
    local form (``Fx``, ``Fy``, ``Mz``, …).  The bare ``{q}_i`` / ``{q}_j``
    keys are **global** results and are deliberately not read here:
    :func:`~fea_toolkit.model.geometry_frames.sample_member_forces`
    reconstructs in the element-local frame, so feeding it global values would
    draw a bogus interior.  Returns ``None`` when any component is missing (the
    caller then falls back to the straight I→J flag).  Used by
    :meth:`ModelViewer.overlay_forces` to reconstruct the interior via
    :func:`~fea_toolkit.model.geometry_frames.sample_member_forces`.
    """
    values = []
    for key in ("fx", "fy", "fz", "mx", "my", "mz"):
        upper = key[0].upper() + key[1]
        value = entry.get(
            f"{key}_i_local",
            entry.get(f"{upper}_i_local", entry.get(upper)),
        )
        if value is None:
            return None
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            return None
    return tuple(values)


#: Element highlights are drawn as tubes whose radius is a fraction of the
#: geometry's bounding-box diagonal (floored, so tiny models still show one).
#: A single fraction then works for a metre-scale building and a
#: millimetre-scale detail alike.  Tuned by eye: 1.5 % read as an oversized
#: sleeve, so the default is now 0.75 %.
_HIGHLIGHT_RADIUS_FRACTION = 0.0075
_HIGHLIGHT_RADIUS_MIN = 0.01

#: A link's selection cue is a tube along its centreline that must read as
#: *larger* than the link's own box, or the selection disappears inside it.
#: The tube radius is therefore at least this margin over the link's larger
#: cross-section half-extent (``max(depth_half, breadth_half)``).
_LINK_HIGHLIGHT_MARGIN = 1.1

#: Support-glyph length, as a fraction of the model's bounding-box diagonal and
#: floored in model units — the same self-scaling approach as the highlight, but
#: generous: a support symbol is meant to be read at whole-model zoom, where the
#: highlight's 0.75 % would be a pixel or two.
_RESTRAINT_SIZE_FRACTION = 0.04
_RESTRAINT_SIZE_MIN = 0.08

#: Applied-load glyphs — the fraction of the model diagonal a peak load value is
#: drawn at.  A line-load *intensity* and a point-load *force* are different
#: units, so the renderer normalises each kind to its own peak at this length
#: (see ``render_loads``).
_LOAD_SIZE_FRACTION = 0.05
_LOAD_SIZE_MIN = 0.05

#: Node markers.  A restrained node is drawn a little larger, in green, so a
#: model's supports read at a glance.  Both values stay **under** the selection
#: overlay (a translucent yellow sphere at twice the marker size) and use a
#: colour it never uses, so "restrained" and "selected" can never be mistaken
#: for each other.
_NODE_COLOR = (0.3, 0.3, 0.3)
_CONSTRAINED_NODE_COLOR = (0.15, 0.65, 0.25)
_CONSTRAINED_NODE_SIZE_FACTOR = 1.2


def _offset_frame_endpoints(
    md: Any, elem: Any, ni: Any, nj: Any
) -> "tuple[np.ndarray, np.ndarray]":
    """Drawn ``(start, end)`` for a frame with rigid end offsets applied.

    Mirrors the AnalysisBuilder's ``-jntOffset`` lookup — ``get(frame_end_offsets,
    elem.elem_id)`` — so the flexible member is drawn centroid-to-centroid
    (``p_i + off_i`` → ``p_j + off_j``) and the drawn, analysed and exported
    geometry agree.  A frame without an offset record stays on the reference
    line unchanged.
    """
    start = np.array([ni.x, ni.y, ni.z], dtype=float)
    end = np.array([nj.x, nj.y, nj.z], dtype=float)
    offset = getattr(md, "frame_end_offsets", {}).get(elem.elem_id)
    if offset is None:
        return start, end
    end_i = offset.end_i
    end_j = offset.end_j
    # Clamp the combined longitudinal offsets to 0.99 times the member length,
    # exactly as the Rhino export does, so offsets that exceed the member
    # length cannot fold the drawn flexible span back on itself.
    length = float(np.linalg.norm(end - start))
    total_offset = end_i + end_j
    if total_offset > length * 0.99:
        scale = length * 0.99 / max(total_offset, 1e-12)
        end_i *= scale
        end_j *= scale
    off_i, off_j = frame_end_offsets_global(
        end - start,
        float(getattr(elem, "angle", 0.0)),
        end_i,
        end_j,
        offset.off_y_i,
        offset.off_z_i,
        offset.off_y_j,
        offset.off_z_j,
    )
    return start + off_i, end + off_j


class ModelViewer:
    """Backend-agnostic 3D viewer for structural models and results.

    Extracts geometry from a builder or model data, then delegates
    rendering to a pluggable backend (PyVista, Rhino, etc.).

    When ``collapse_to_parents=True`` (default ``False``), inactive parent
    elements are used instead of their active child sub-elements, showing
    the model as drawn in SAP2000 (unsplit geometry).

    A *selection* narrows what is drawn without copying the model: only the
    matching elements (and the joints they touch) reach the backend, and a
    joint-only selection brings the members framing into it along with it
    (:meth:`fea_toolkit.model.selection.Selection.resolve_connected`).

    Args:
        builder: An ``AnalysisBuilder`` instance that has been built.
            If ``None``, provide *model_data* or *mesh_model* instead.
        model_data: A ``SAPModelData`` instance.  Ignored if *builder*
            is provided.
        mesh_model: A ``MeshModel`` instance.  Ignored if *builder* or
            *model_data* is provided.  This is the post-split topology
            and is sufficient for ``show_model()`` — no builder needed.
        collapse_to_parents: Show unsplit parent elements (default ``False``).
        selection: Optional ``Selection`` narrowing the drawn geometry
            (default ``None`` draws the whole model).
        backend: Render backend name — ``'pyvista'`` (default) or
            ``'rhino'``.
        **kwargs: Passed to the backend constructor.
    """

    def __init__(
        self,
        builder: Any = None,
        model_data: Any = None,
        mesh_model: Any = None,
        collapse_to_parents: bool = False,
        selection: Any = None,
        backend: Union[str, RenderBackend] = "pyvista",
        **kwargs,
    ):
        if builder is not None:
            self._model = builder.model
            self._builder = builder
        elif model_data is not None:
            self._model = model_data
            self._builder = None
        elif mesh_model is not None:
            self._model = mesh_model
            self._builder = None
        else:
            raise ValueError("Provide one of 'builder', 'model_data', or 'mesh_model'.")

        self._collapse_to_parents = collapse_to_parents
        self._selection = selection
        if isinstance(backend, RenderBackend):
            # An explicit backend instance was injected -- e.g. the Qt GUI's
            # QtRenderBackend wrapping an embedded QtInteractor.
            self._backend: RenderBackend = backend
        else:
            self._backend = _resolve_backend(backend, **kwargs)

        # Extracted geometry (populated lazily)
        self._frames: list[FrameGeom] = []
        self._shells: list[ShellGeom] = []
        self._nodes: list[NodeGeom] = []
        self._links: list[LinkGeom] = []
        self._springs: list[SpringGeom] = []
        self._joints: list[JointGeom] = []
        self._restraints: list[RestraintGeom] = []
        self._loads: list = []
        self._section_colors: dict[str, tuple[float, float, float]] = {}
        self._link_colors: dict[str, tuple[float, float, float]] = {}
        # Display transforms — applied when drawing, never to the geometry above,
        # so the model itself stays the source of truth for results and selection.
        self._shrink: float = 1.0
        self._shell_opacity: float = 1.0
        self._load_scale_fraction: float = _LOAD_SIZE_FRACTION
        self._geom_extracted = False
        #: The ``node_size`` the extracted geometry was sized with, so a later
        #: ``show_model(node_size=…)`` can refresh the size-dependent link/spring
        #: boxes without re-running the append-based extraction.
        self._geom_node_size: Optional[float] = None
        self._model_diag: Optional[float] = None
        self._node_size: float = 0.02

    # ── Geometry extraction ──────────────────────────────────────────

    def _extract_geometry(self) -> None:
        """Extract frame, shell, and node geometry from the model.

        When ``collapse_to_parents=True``, inactive parent elements are
        included instead of their active child sub-elements, showing the
        model as drawn in SAP2000.

        When a ``selection`` was given, only the elements and joints it
        resolves to are extracted; the model itself is untouched.
        """
        if self._geom_extracted:
            if self._geom_node_size == self._node_size:
                return
            # The node size changed after extraction — refresh the size-dependent
            # link/spring boxes in place rather than re-running the append-based
            # extraction (which would duplicate every geometry list).
            self._refresh_link_spring_sizes()
            self._geom_node_size = self._node_size
            return

        md = self._model
        self._section_colors = _section_palette(_section_names(md))
        self._link_colors = _section_palette(_link_property_names(md))

        # Collapse-to-parents: include inactive parents and unsplit
        # elements (those without a parent); skip active children.
        # Otherwise: active elements only.
        collapse = self._collapse_to_parents

        # A selection is a filter over the *same* model: resolve it once to
        # (frames, areas, nodes, links) and keep only those.
        # ``resolve_connected`` brings the members framing into a selected joint
        # with it (and a link incident on a selected joint).
        frame_sel = area_sel = node_sel = link_sel = None
        if self._selection is not None:
            # Collapsed mode draws the parents, so it must resolve with them.
            (
                selected_frames,
                selected_areas,
                selected_nodes,
                selected_links,
            ) = self._selection.resolve_connected(md, include_parents=collapse)
            frame_sel, area_sel, node_sel, link_sel = (
                set(selected_frames),
                set(selected_areas),
                set(selected_nodes),
                set(selected_links),
            )
        # A spring is node-scoped, so hide/isolate spells its exclusion as a
        # ``Spring:<node_id>`` reference; the node itself stays visible.
        excluded_springs = (
            self._selection.get_excluded_spring_node_ids() if self._selection is not None else set()
        )

        def include(_eid, elem) -> bool:
            inactive = getattr(elem, "inactive", False)
            has_parent = getattr(elem, "parent_id", None) is not None
            if collapse:
                # Collapsed view: the original unsplit members (roots) only.
                # An intermediate level from a *second* split pass is inactive
                # but still has a parent, so it must not be drawn over its root.
                return not has_parent
            # Default view: every active element, including split children.
            return not inactive

        # ``self._model`` is the frozen ``MeshModel`` when a builder is
        # supplied (``builder.model is builder.mesh_model``) and the
        # ``SAPModelData`` otherwise.  Both expose ``frame_elements`` /
        # ``frame_assignments`` directly, so no legacy ``split_elements``
        # attributes are needed.
        elements = md.frame_elements
        assignments = md.frame_assignments

        for eid, elem in elements.items():
            if not include(eid, elem):
                continue
            if frame_sel is not None and eid not in frame_sel:
                continue
            sec = assignments.get(eid, "")
            ni = md.nodes.get(elem.node_i)
            nj = md.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            start, end = _offset_frame_endpoints(md, elem, ni, nj)
            self._frames.append(
                FrameGeom(
                    elem_id=eid,
                    section=sec,
                    node_i=elem.node_i,
                    node_j=elem.node_j,
                    start=start,
                    end=end,
                    angle=float(getattr(elem, "angle", 0.0)),
                )
            )

        for aid, ae in md.area_elements.items():
            if not include(aid, ae):
                continue
            if area_sel is not None and aid not in area_sel:
                continue
            sec = md.area_assignments.get(aid, "")
            verts = []
            node_ids = []
            for nid in ae.node_ids:
                nd = md.nodes.get(nid)
                if nd is None:
                    break
                verts.append([nd.x, nd.y, nd.z])
                node_ids.append(nid)
            if len(verts) < 3:
                continue
            self._shells.append(
                ShellGeom(
                    area_id=aid,
                    section=sec,
                    vertices=np.array(verts, dtype=float),
                    node_ids=tuple(node_ids),
                )
            )

        # Nodes
        for nid, nd in md.nodes.items():
            if node_sel is not None and nid not in node_sel:
                continue
            self._nodes.append(
                NodeGeom(
                    node_id=nid,
                    position=np.array([nd.x, nd.y, nd.z], dtype=float),
                )
            )

        # Supports — only the nodes that actually restrain something, so the
        # renderer never has to decide whether an entry means anything.  An
        # archive has no restraints at all (``mesh_model_from_geometry`` leaves
        # them empty), which is why this reads defensively.
        for nid, restraint in (getattr(md, "restraints", None) or {}).items():
            dofs = tuple(int(flag) for flag in getattr(restraint, "dofs", ()))
            nd = md.nodes.get(nid)
            if nd is None or not any(dofs):
                continue
            self._restraints.append(
                RestraintGeom(
                    node_id=nid,
                    position=np.array([nd.x, nd.y, nd.z], dtype=float),
                    dofs=dofs,
                )
            )

        # RC joint blocks — the panel prism each joint spec describes, so a split
        # joint reads as a block in the gap the members were re-pointed around
        # (the native element is emitted in place, so no line skeleton covers it).
        for joint_id, spec in (getattr(md, "rc_joints", None) or {}).items():
            width = float(getattr(spec, "width", 0.0))
            height = float(getattr(spec, "height", 0.0))
            depth = float(getattr(spec, "depth", 0.0))
            if width <= 0.0 or height <= 0.0 or depth <= 0.0:
                continue
            centre = getattr(spec, "centre", None) or (0.0, 0.0, 0.0)
            self._joints.append(
                JointGeom(
                    joint_id=joint_id,
                    centre=np.asarray(centre, dtype=float),
                    width=width,
                    height=height,
                    depth=depth,
                    tier=str(getattr(spec, "tier", "joint3d")),
                )
            )

        # The model diagonal, from the geometry already extracted.  The cached
        # ``_model_diagonal()`` path re-enters this method (it calls
        # ``_extract_geometry``), so compute it inline instead.
        diag_pts = [f.start for f in self._frames] + [f.end for f in self._frames]
        diag_pts += [n.position for n in self._nodes]
        for shell in self._shells:
            diag_pts.extend(shell.vertices)
        diag = (
            float(np.linalg.norm(np.ptp(np.asarray(diag_pts, dtype=float), axis=0)))
            if diag_pts
            else 0.0
        )

        # Links — read from the parsed model's ``link_connectivity`` or the
        # preprocessed mesh's ``links`` (two spellings of the same list).  Each
        # link becomes a :class:`LinkGeom` whose box is sized from its assigned
        # property's directional stiffnesses.
        link_records = getattr(md, "links", None) or getattr(md, "link_connectivity", None) or []
        link_assignments = getattr(md, "link_assignments", None) or {}
        link_properties = getattr(md, "link_properties", None) or {}
        if link_records:
            k_ref = max_link_translational_stiffness(link_properties)
            for link in link_records:
                ni = md.nodes.get(getattr(link, "node_i", ""))
                if ni is None:
                    continue
                node_j = getattr(link, "node_j", "") or ""
                nj = md.nodes.get(node_j) if node_j else None
                start = np.array([ni.x, ni.y, ni.z], dtype=float)
                if nj is None:
                    end = start
                    zero_length = True
                else:
                    end = np.array([nj.x, nj.y, nj.z], dtype=float)
                    zero_length = bool(float(np.linalg.norm(end - start)) < 1e-12)
                axes = link_orientation(link, md.nodes)
                vx = vy = vz = None
                if axes is not None:
                    vx, vy, vz = axes
                link_id = getattr(link, "link_id", "") or ""
                if link_sel is not None and link_id not in link_sel:
                    continue
                prop_name = link_assignments.get(link_id, "") or ""
                prop = link_properties.get(prop_name)
                rigid = link_is_rigid(prop)
                if rigid:
                    half = max(RIGID_TIE_FRACTION * diag, 0.02)
                    box = LinkDisplayBox(half, half, half, source="rigid")
                else:
                    max_half = None
                    if not zero_length:
                        max_half = LINK_LENGTH_FRACTION * float(np.linalg.norm(end - start))
                    box = link_display_box(
                        prop,
                        node_size=self._node_size,
                        model_diag=diag,
                        k_ref=k_ref,
                        max_half=max_half,
                    )
                self._links.append(
                    LinkGeom(
                        link_id=link_id,
                        property=prop_name,
                        node_i=getattr(link, "node_i", ""),
                        node_j=node_j,
                        start=start,
                        end=end,
                        zero_length=zero_length,
                        vx=vx,
                        vy=vy,
                        vz=vz,
                        axial_half=box.axial_half,
                        depth_half=box.depth_half,
                        breadth_half=box.breadth_half,
                        rigid=rigid,
                    )
                )

        # Springs — soil/foundation support springs: either the preprocessor's
        # resolved ``point_springs`` list (a ``MeshModel``) or the raw model's
        # joint/point springs (an ``SAPModelData``).  Each becomes a
        # :class:`SpringGeom` sized from its translational stiffnesses.
        spring_records: list[tuple[str, list[float]]] = []
        resolved_springs = getattr(md, "point_springs", None)
        if isinstance(resolved_springs, list):
            for s in resolved_springs:
                spring_records.append((s.node_id, list(s.stiffness)))
        else:
            for js in getattr(md, "joint_springs", []):
                spring_records.append((js.node_id, list(js.stiffness)))
            point_defs = getattr(md, "point_springs", None) or {}
            for nid, name in (getattr(md, "point_spring_assignments", None) or {}).items():
                sp = point_defs.get(name)
                if sp is None:
                    continue
                vec = [
                    float(sp.stiffness.get(k, 0.0)) for k in ("UX", "UY", "UZ", "RX", "RY", "RZ")
                ]
                spring_records.append((nid, vec))
        if spring_records:
            spring_k_ref = max(
                (k for _nid, vec in spring_records for k in vec[:3] if k > 0.0), default=0.0
            )
            for node_id, vec in spring_records:
                if node_sel is not None and node_id not in node_sel:
                    continue
                if node_id in excluded_springs:
                    continue
                nd = md.nodes.get(node_id)
                if nd is None:
                    continue
                box = spring_display_box(
                    vec, node_size=self._node_size, model_diag=diag, k_ref=spring_k_ref
                )
                self._springs.append(
                    SpringGeom(
                        node_id=node_id,
                        position=np.array([nd.x, nd.y, nd.z], dtype=float),
                        stiffness=tuple(vec),
                        axial_half=box.axial_half,
                        depth_half=box.depth_half,
                        breadth_half=box.breadth_half,
                    )
                )

        self._geom_extracted = True
        self._geom_node_size = self._node_size

    def _refresh_link_spring_sizes(self) -> None:
        """Re-size link boxes and spring glyphs for the current ``_node_size``.

        The link/spring half-extents are the only extracted geometry that depends
        on ``node_size`` (their absolute floor is ``2×`` it).  The extraction
        *appends*, so it cannot simply re-run; a node-size change on cached
        geometry re-sizes these fields in place instead, exactly as the initial
        extraction did.
        """
        md = self._model
        diag_pts = [f.start for f in self._frames] + [f.end for f in self._frames]
        diag_pts += [n.position for n in self._nodes]
        for shell in self._shells:
            diag_pts.extend(shell.vertices)
        diag = (
            float(np.linalg.norm(np.ptp(np.asarray(diag_pts, dtype=float), axis=0)))
            if diag_pts
            else 0.0
        )

        link_assignments = getattr(md, "link_assignments", None) or {}
        link_properties = getattr(md, "link_properties", None) or {}
        k_ref = max_link_translational_stiffness(link_properties)
        for link in self._links:
            if link.rigid:
                # A rigid tie's size is stiffness-independent — nothing to update.
                continue
            prop_name = link_assignments.get(link.link_id, "") or ""
            max_half = None
            if not link.zero_length:
                max_half = LINK_LENGTH_FRACTION * float(np.linalg.norm(link.end - link.start))
            box = link_display_box(
                link_properties.get(prop_name),
                node_size=self._node_size,
                model_diag=diag,
                k_ref=k_ref,
                max_half=max_half,
            )
            link.axial_half = box.axial_half
            link.depth_half = box.depth_half
            link.breadth_half = box.breadth_half

        spring_k_ref = max(
            (k for s in self._springs for k in s.stiffness[:3] if k > 0.0), default=0.0
        )
        for spring in self._springs:
            box = spring_display_box(
                spring.stiffness,
                node_size=self._node_size,
                model_diag=diag,
                k_ref=spring_k_ref,
            )
            spring.axial_half = box.axial_half
            spring.depth_half = box.depth_half
            spring.breadth_half = box.breadth_half

    # ── Model display ────────────────────────────────────────────────

    def show_model(
        self,
        show_nodes: bool = True,
        show_frames: bool = True,
        show_shells: bool = True,
        color_by_section: bool = True,
        opacity: float = 1.0,
        node_size: float = 0.02,
        shrink: float = 1.0,
        shell_opacity: Optional[float] = None,
        show_restraints: bool = True,
        restraint_style: str = "block",
        show_loads: bool = False,
        load_factors: Optional[dict[str, float]] = None,
        load_scale: float = _LOAD_SIZE_FRACTION,
        load_area_style: str = "arrows",
        load_arrows_per_shell: int = 9,
        show_load_colours: bool = False,
        show_extruded: bool = False,
        extruded_detail: str = "plates",
        *,
        show_links: bool = True,
        show_springs: bool = True,
        show_joints: bool = True,
        spring_style: str = "coil",
        show_load_values: bool = False,
        frame_colors: Optional[dict[str, tuple[float, float, float]]] = None,
        shell_colors: Optional[dict[str, tuple[float, float, float]]] = None,
    ) -> "ModelViewer":
        """Display the structural model.

        Args:
            show_nodes: If True, draw node markers.
            show_frames: If True, draw the frame line skeleton.
            show_shells: If True, draw shell elements.
            color_by_section: If True, colour elements by section name.
            opacity: Element opacity.
            node_size: Node marker size.
            shrink: Draw every element at this fraction of its true size,
                centred on its true position — SAP2000's *shrink elements*, which
                opens up the joints so they can be seen and clicked.  ``1.0``
                (the default) is the true geometry.
            shell_opacity: Opacity for area elements **alone**.  ``None`` (the
                default) uses *opacity*, keeping the single-knob behaviour;
                passing a value lets a slab be made translucent while the frame
                lines stay crisp.
            show_restraints: If True, draw a support symbol at each restrained
                node — one glyph per restrained DOF (see
                :mod:`fea_toolkit.plotting.restraint_glyphs`).  Models without
                restraints, and results archives (which carry none), simply draw
                nothing.
            restraint_style: Support-symbol style — ``"block"`` (plates and
                discs, the default), ``"arrow"`` (arrows and curls), or
                ``"standard"`` (the textbook fixed/pin/roller symbols).
            show_loads: If True, draw applied-load glyphs — rectangular /
                trapezoidal flags for distributed loads, arrows for point loads,
                and a grid of arrows (or a one-sided extrusion) for area
                pressures (see :mod:`fea_toolkit.model.load_glyphs`).  Off by
                default: glyphs are dense and overlap the structure.
            load_factors: Optional ``{pattern: factor}`` narrowing and scaling
                which loads are drawn — pass a
                :class:`~fea_toolkit.model.load_glyphs.LoadSource`'s
                ``patterns`` to draw one source (a pattern, case or
                combination).  ``None`` draws every load at factor 1.0.
            load_scale: Fraction of the model diagonal a peak load value is
                drawn at (default :data:`_LOAD_SIZE_FRACTION`).
            load_area_style: How an area pressure is drawn — ``"arrows"`` (a
                grid of arrows over the face, the default) or ``"extrusion"``
                (a one-sided prism along the pressure direction).
            load_arrows_per_shell: Number of arrows drawn over each area face
                when ``load_area_style == "arrows"``.
            show_load_colours: If True, recolour the area elements by their
                shell-face pressure (a diverging warm/cool scale with a scalar
                bar) instead of by section.  This recolours the shells in
                place, so it only shows while shells are drawn.
            show_load_values: If True, annotate each applied-load glyph with
                its magnitude and unit (only while ``show_loads`` is on).
                Keyword-only.
            show_extruded: When True, draw each frame as an extruded solid
                (its cross-section swept along the member) *in addition to* the
                line skeleton, which remains the pickable layer.
            extruded_detail: ``"plates"`` (the efficient open-surface
                representation) or ``"solid"`` (the closed perimeter with caps).
            show_links: If True, draw link (connection / isolator) elements as
                oriented boxes sized from their directional stiffnesses.
                Keyword-only.
            show_springs: If True, draw soil/foundation support springs as
                support glyphs sized from their directional stiffnesses.
                Keyword-only.
            show_joints: If True, draw RC beam-column joint blocks as
                translucent panel prisms.  Keyword-only.
            spring_style: Spring glyph — ``"coil"`` (default) or ``"box"``.
                Keyword-only.
            frame_colors: Optional ``{frame_elem_id: (r, g, b)}`` recolouring
                each frame by its own id instead of by section — the GUI's
                colour-by-material / -story path.  ``None`` uses the section
                palette.  Keyword-only.
            shell_colors: Optional ``{area_elem_id: (r, g, b)}``, the shell
                counterpart of *frame_colors*.  Keyword-only.

        Returns:
            ``self`` for chaining.
        """
        # ``node_size`` must be set *before* extraction so the link-box and
        # spring-glyph sizing use the requested value (and the cached geometry is
        # refreshed when it differs — see :meth:`_extract_geometry`).
        self._node_size = node_size
        self._extract_geometry()

        if color_by_section:
            colors = self._section_colors
        else:
            colors = dict.fromkeys(self._section_colors, (0.5, 0.5, 0.5))

        self._shrink = shrink
        self._shell_opacity = opacity if shell_opacity is None else shell_opacity
        self._restraint_style = restraint_style
        self._load_scale_fraction = load_scale

        if show_extruded:
            # The extruded solids are pure decoration (non-pickable); the line
            # skeleton below stays the pickable frame layer, so selection and
            # highlighting work exactly as they do for the line view.
            self._backend.render_extruded_frames(
                self._frames,
                getattr(self._model, "sections", {}) or {},
                colors,
                opacity=opacity,
                shrink=shrink,
                detail=extruded_detail,
                materials=getattr(self._model, "materials", {}) or {},
                element_colors=frame_colors,
            )
        if show_frames:
            self._backend.render_frames(
                self._frames, colors, opacity=opacity, shrink=shrink, element_colors=frame_colors
            )

        # Applied-load colour-fill recolours the shells themselves — no separate
        # overlay — so it is a colouring mode of the shell elements: it only
        # shows when shells are drawn, and it hides/shows with them.
        load_values = (
            area_load_values(self._model, pattern_factors=load_factors)
            if show_load_colours
            else None
        )
        if show_shells:
            self._backend.render_shells(
                self._shells,
                colors,
                opacity=self._shell_opacity,
                shrink=shrink,
                scalar_field=load_values or None,
                scalar_bar_title="Area load (pressure)" if load_values else None,
                element_colors=shell_colors,
            )

        if show_links:
            self._backend.render_links(
                self._links, self._link_colors, opacity=opacity, shrink=shrink
            )

        if show_springs:
            self._backend.render_springs(
                self._springs, style=spring_style, opacity=opacity, node_size=node_size
            )

        if show_joints and self._joints:
            self._backend.render_joints(self._joints, opacity=0.5, shrink=shrink)

        if show_nodes:
            # The full cloud first — it is the *pickable* one, and a pick reports
            # an index into the actor it hit, which is how a click on a marker maps
            # back to a node id.
            self._backend.render_nodes(self._nodes, color=_NODE_COLOR, radius=node_size)

            # A restrained node is then marked *over* that cloud: larger, green, and
            # **non-pickable**.  Splitting the cloud in two instead would shift the
            # pick index away from the one the selection index is built from, so the
            # marker is drawn as decoration rather than as its own node layer.
            supported = {r.node_id for r in self._restraints}
            if supported:
                self._backend.render_nodes(
                    [n for n in self._nodes if n.node_id in supported],
                    color=_CONSTRAINED_NODE_COLOR,
                    radius=node_size * _CONSTRAINED_NODE_SIZE_FACTOR,
                    pickable=False,
                )

        if show_restraints and self._restraints:
            self._backend.render_restraints(
                self._restraints, size=self.restraint_size(), style=self._restraint_style
            )

        if show_loads:
            # A load glyph only draws when its host element is drawn: filter the
            # extracted glyphs to the visible frames/shells/nodes so hide /
            # isolate / selection keep their loads with them.
            visible_frames = {f.elem_id for f in self._frames} if show_frames else set()
            visible_areas = {s.area_id for s in self._shells} if show_shells else set()
            visible_nodes = {n.node_id for n in self._nodes} if show_nodes else set()

            def _glyph_visible(g) -> bool:
                if g.owner_kind == "frame":
                    return g.owner_id in visible_frames
                if g.owner_kind == "area":
                    return g.owner_id in visible_areas
                if g.owner_kind == "node":
                    return g.owner_id in visible_nodes
                return True  # no owner — keep (defensive)

            self._loads = [
                g
                for g in extract_load_glyphs(
                    self._model,
                    pattern_factors=load_factors,
                    collapse=self._collapse_to_parents,
                )
                if _glyph_visible(g)
            ]
            if self._loads:
                self._backend.render_loads(
                    self._loads,
                    size=self.load_size(),
                    area_style=load_area_style,
                    arrows_per_shell=load_arrows_per_shell,
                    show_values=show_load_values,
                )

        return self

    def set_shell_opacity(self, opacity: float) -> "ModelViewer":
        """Re-apply an opacity to the drawn area elements, in place.

        The live counterpart of ``show_model(shell_opacity=…)``: an actor's
        opacity is a render property, so changing it does not have to rebuild the
        mesh — which is what lets a transparency control stay interactive on a
        large model.  The value is remembered, so it also applies to whatever
        this viewer draws next.

        Args:
            opacity: New opacity — ``0`` invisible, ``1`` opaque.

        Returns:
            ``self`` for chaining.
        """
        self._shell_opacity = float(opacity)
        self._backend.set_category_opacity("shells", opacity)
        return self

    # ── Results overlay ──────────────────────────────────────────────

    def overlay_deformed(
        self,
        displacements: Optional[dict[str, np.ndarray]] = None,
        scale: Optional[float] = None,
        auto_fraction: float = 0.1,
        color: tuple[float, float, float] = (0.3, 0.6, 1.0),
    ) -> "ModelViewer":
        """Overlay deformed shape on the model.

        Args:
            displacements: ``{node_id: (dx, dy, dz)}``.  If ``None``,
                reads from the builder's last static results.
            scale: Amplification factor.  ``None`` (default) auto-scales so the
                largest displacement is ``auto_fraction`` of the model diagonal.
            auto_fraction: Target shape size as a fraction of the model diagonal,
                used only when *scale* is ``None``.
            color: Deformed shape colour (RGB 0..1).

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()
        if displacements is None and self._builder is not None:
            # ``run_static_analysis()`` caches its result dict on the
            # builder; ``nodal_displacements`` is keyed by node id.
            results = getattr(self._builder, "_last_static_results", None)
            if results is not None:
                raw = results.get("nodal_displacements", {})
                displacements = {}
                for nid, nd in self._model.nodes.items():
                    raw_d = raw.get(nid)
                    if raw_d is None:
                        # Tolerate a tag-keyed dict as well.
                        raw_d = raw.get(str(nd.node_tag))
                    if raw_d is not None:
                        displacements[nid] = np.array(raw_d[:3], dtype=float)
        if displacements is None:
            logger.warning("Warning: no displacement data available for deformed overlay.")
            return self

        if scale is None:
            scale = self._auto_amplification(displacements, auto_fraction)

        self._backend.render_deformed(
            self._frames,
            displacements,
            scale=scale,
            color=color,
            shells=self._shells,
        )
        return self

    def _auto_amplification(self, displacements: dict[str, np.ndarray], fraction: float) -> float:
        """Amplification making the largest displacement ``fraction`` of the model.

        A displacement is a small fraction of the model's size, so it is
        invisible 1:1 — the same reason SAP2000 offers a scale box.  The
        amplification is unit-agnostic: it targets a fraction of the model
        diagonal, so a millimetre model and a metre model both read the same
        way.
        """
        if self._frames:
            all_pts = np.vstack([f.start for f in self._frames] + [f.end for f in self._frames])
        elif self._shells:
            # A shell-only model (a slab with no frames) still deserves the same
            # auto-scale: measure its size from the shell vertices, not 1:1.
            all_pts = np.vstack([s.vertices for s in self._shells])
        else:
            return 1.0
        model_size = max(float(np.linalg.norm(np.ptp(all_pts, axis=0))), 1.0)
        max_disp = max(
            (float(np.linalg.norm(np.asarray(d, dtype=float)[:3])) for d in displacements.values()),
            default=0.0,
        )
        if max_disp < 1e-12:
            return 1.0
        return fraction * model_size / max_disp

    def deformed_amplification(
        self, displacements: dict[str, np.ndarray], fraction: float
    ) -> float:
        """The amplification :meth:`overlay_deformed` would use for *displacements*.

        Exposes :meth:`_auto_amplification` to a caller that needs the base scale
        once (e.g. to oscillate it for an animation) rather than letting
        :meth:`overlay_deformed` recompute it on every redraw.

        Args:
            displacements: ``{node_id: (dx, dy, dz)}``.
            fraction: Target shape size as a fraction of the model diagonal.

        Returns:
            The amplification factor, or ``1.0`` when there is nothing to scale.
        """
        self._extract_geometry()
        return self._auto_amplification(displacements, fraction)

    def node_ids_by_tag(self) -> dict:
        """``{OpenSees node tag: node id}`` for the displayed model.

        The drawn geometry and the deformed overlay are keyed by node id, while
        transient results (nonlinear-dynamic histories) are keyed by the OpenSees
        node tag the solver assigned.  This mapping re-keys a per-step
        displacement field so it matches the frame endpoints.

        Returns:
            ``{node_tag: node_id}``; nodes without a tag are omitted.
        """
        nodes = getattr(self._model, "nodes", {}) or {}
        return {
            node.node_tag: node_id
            for node_id, node in nodes.items()
            if getattr(node, "node_tag", None) is not None
        }

    def overlay_forces(
        self,
        elem_forces: Optional[dict[str, dict]] = None,
        quantity: str = "Mz",
        use_local: bool = True,
        scale_factor: Optional[float] = None,
        auto_fraction: float = 0.1,
        span_loads: Optional[dict] = None,
        point_loads: Optional[dict] = None,
        n_samples: int = 5,
    ) -> "ModelViewer":
        """Overlay force/moment flag diagram.

        The flag diagram is a **local-quantity** visualisation — its geometry
        is extruded in the member's local transverse direction — so local
        components should drive it (see *use_local*).

        Args:
            elem_forces: Element force data.  Two shapes are accepted:

                * ``{elem_id: {component_key: value}}`` — keyed by SAP element
                  id or OpenSees tag, with ``{q}_i`` / ``{q}_j`` keys (the
                  ``_local`` suffix is read when ``use_local=True``);
                * the tag-keyed, upper-case ``{"Mz", "Mz_j", ...}`` dict from
                  :meth:`~fea_toolkit.opensees.AnalysisBuilder.extract_static_element_forces`.

                If ``None`` (and a builder is available), the builder is
                queried via ``extract_static_element_forces()``.
            quantity: Force/moment quantity (e.g. ``'Mz'``, ``'Fx'``).
            use_local: Read local-coordinate values (default ``True``).  The
                flag plane is local, so ``False`` (global components) is only
                geometrically consistent when the global and local axes
                coincide (e.g. planar frames); a warning is emitted.
            scale_factor: Flag size scaling — length per force/moment unit.
                ``None`` (default) auto-scales so the largest flag is
                ``auto_fraction`` of the model diagonal.
            auto_fraction: Target flag size as a fraction of the model diagonal,
                used only when *scale_factor* is ``None``.

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()

        # Resolve the builder's element forces on demand: element forces are
        # not cached on ``_last_static_results`` (which holds nodal
        # displacements and reactions only), so extract them via the
        # two-stage API.
        if elem_forces is None and self._builder is not None:
            try:
                elem_forces = self._builder.extract_static_element_forces()
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("Warning: could not read element forces from builder: %s", exc)
                elem_forces = None

        if not elem_forces:
            logger.warning("Warning: no element force data available.")
            return self

        tag_map = getattr(self._builder, "frame_tag_map", {}) if self._builder else {}

        forces: dict[str, tuple[float, float]] = {}
        full_entries: dict[str, dict] = {}
        vals = []
        for f in self._frames:
            ef = elem_forces.get(f.elem_id)
            if ef is None and tag_map:
                ops_tag = tag_map.get(f.elem_id)
                if ops_tag is not None:
                    ef = elem_forces.get(ops_tag)
                    if ef is None:
                        ef = elem_forces.get(str(ops_tag))
            if ef is None:
                continue
            values = _end_force_values(ef, quantity, use_local)
            if values is None:
                continue
            vi, vj = values
            forces[f.elem_id] = (vi, vj)
            vals.extend([abs(vi), abs(vj)])
            full_entries[f.elem_id] = ef

        if not forces:
            logger.warning("Warning: no %s data found.", quantity)
            return self

        if not use_local:
            warnings.warn(
                "overlay_forces(use_local=False): the flag diagram is a "
                "local-quantity visualisation — global components are only "
                "consistent when the global and local axes coincide (e.g. "
                "planar frames).",
                UserWarning,
                stacklevel=2,
            )

        # Reconstruct the interior distribution when span loads are supplied, so
        # a loaded member's flag is subdivided into its true shape rather than a
        # straight I→J triangle (P19 Option A).  The sampled interior magnitudes
        # are collected *before* the auto-scale so the peak flag height is not
        # chosen from the end values alone.
        interiors: dict[str, list] = {}
        if (span_loads or point_loads) and use_local:
            from ..model.geometry import sample_member_forces

            for f in self._frames:
                loads = span_loads.get(f.elem_id) if span_loads else []
                pls = point_loads.get(f.elem_id, []) if point_loads else []
                ef = full_entries.get(f.elem_id)
                if (not loads and not pls) or ef is None:
                    continue
                end_i = _local_end_tuple(ef)
                if end_i is None:
                    continue
                length = float(
                    np.linalg.norm(
                        np.asarray(f.end, dtype=float) - np.asarray(f.start, dtype=float)
                    )
                )
                if length <= 0.0:
                    continue
                ts, values = sample_member_forces(
                    end_i, loads, length, quantity.lower(), n_samples, point_loads=pls
                )
                vals.extend(abs(v) for v in values)
                interiors[f.elem_id] = list(zip(ts, values))

        # Auto-scale: target flag height ≈ auto_fraction of the model diagonal.
        if scale_factor is None:
            max_val = max(vals) if vals else 1.0
            if max_val < 1e-12:
                max_val = 1.0
            all_pts = np.vstack([f.start for f in self._frames] + [f.end for f in self._frames])
            diag = np.ptp(all_pts, axis=0)
            model_size = max(np.linalg.norm(diag), 1.0)
            scale_factor = auto_fraction * model_size / max_val

        self._backend.render_force_flags(
            self._frames,
            forces,
            quantity=quantity,
            scale_factor=scale_factor,
            interiors=interiors or None,
        )
        return self

    def overlay_shell_forces(
        self,
        shell_forces: Optional[dict[str, dict]] = None,
        quantity: str = "Nxy",
    ) -> "ModelViewer":
        """Overlay a per-shell scalar field (stress/force resultants) on areas.

        The shell counterpart of :meth:`overlay_forces`: each area element is
        coloured by the chosen resultant on the same diverging scale the flag
        diagram uses.

        Args:
            shell_forces: ``{shell_id: {component: value}}`` — the shape
                :meth:`~fea_toolkit.io.results_repository.ResultsRepository.shell_forces`
                returns (keys ``fx``/``fy``/``fxy``/``mx``/``my``/``mxy``).
            quantity: Resultant to colour by — a display label (``Nx``, ``Ny``,
                ``Nxy``, ``Mx``, ``My``, ``Mxy``) or the array key underneath.

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()

        if not shell_forces:
            logger.warning("Warning: no shell force data available.")
            return self

        from ..model.sap_data import SHELL_FORCE_QUANTITY_LABELS

        key = SHELL_FORCE_QUANTITY_LABELS.get(quantity, quantity)
        values: dict[str, float] = {}
        for shell_id, entry in shell_forces.items():
            if key in entry:
                values[shell_id] = float(entry[key])

        if not values:
            logger.warning("Warning: no %s data found.", quantity)
            return self

        self._backend.render_shell_scalar_field(self._shells, values)
        return self

    # ── Highlighting ─────────────────────────────────────────────────

    def _model_diagonal(self) -> float:
        """Bounding-box diagonal of the extracted geometry (``0.0`` when empty).

        Cached: the geometry only changes when a new model is displayed.
        """
        if self._model_diag is None:
            self._extract_geometry()
            pts: list = [f.start for f in self._frames] + [f.end for f in self._frames]
            pts += [n.position for n in self._nodes]
            for shell in self._shells:
                pts.extend(shell.vertices)
            if not pts:
                self._model_diag = 0.0
            else:
                spread = np.ptp(np.asarray(pts, dtype=float), axis=0)
                self._model_diag = float(np.linalg.norm(spread))
        return self._model_diag

    def geometry(self) -> "tuple[list[FrameGeom], list[ShellGeom], list[NodeGeom]]":
        """The extracted geometry that is actually being rendered.

        Returned **in render order**: a backend batches these lists into meshes
        in this order, so an index into a rendered cell maps straight back to
        an entity (see :class:`fea_toolkit.gui.controllers.selection.SelectionIndex`).

        Returns:
            ``(frames, shells, nodes)``, extracting them on first call.
        """
        self._extract_geometry()
        return self._frames, self._shells, self._nodes

    def link_geometry(self) -> list[LinkGeom]:
        """The extracted link geometry, in render order.

        The pickable link centreline has **one cell per link** in this order, so
        an index into a rendered link cell maps straight back to a link id (see
        :class:`fea_toolkit.gui.controllers.selection.SelectionIndex`).
        """
        self._extract_geometry()
        return self._links

    def spring_geometry(self) -> list[SpringGeom]:
        """The extracted spring geometry, in render order.

        The pickable spring marker has **one point per spring** in this order, so
        an index into a rendered spring cell maps straight back to a node id.
        """
        self._extract_geometry()
        return self._springs

    def highlight_radius(self) -> float:
        """Tube radius used for element highlights on this model.

        A fixed radius cannot suit every unit system -- ``0.03`` is a hairline
        on a metre-scale building and a fat tube on a millimetre-scale detail --
        so the default scales with the geometry.

        Returns:
            ``_HIGHLIGHT_RADIUS_FRACTION`` of the model's bounding-box diagonal,
            floored at ``_HIGHLIGHT_RADIUS_MIN``.
        """
        return max(_HIGHLIGHT_RADIUS_FRACTION * self._model_diagonal(), _HIGHLIGHT_RADIUS_MIN)

    def restraint_size(self) -> float:
        """Glyph length for support symbols, in model units.

        Scaled to the model exactly as :meth:`highlight_radius` is: a fixed length
        would be invisible on a bridge and swamp a small frame.  Capped at
        :meth:`_restraint_size_cap` (500 mm in the model's length unit), so a
        support symbol never grows past a legible real-world size.
        """
        scaled = max(_RESTRAINT_SIZE_FRACTION * self._model_diagonal(), _RESTRAINT_SIZE_MIN)
        return min(scaled, self._restraint_size_cap())

    def load_size(self) -> float:
        """Target glyph length for applied loads, in model units.

        The peak value of each load kind is drawn at this length (see
        :meth:`fea_toolkit.plotting.renderers.RenderBackend.render_loads`).
        Scaled to the model diagonal exactly like :meth:`restraint_size` — a
        fixed length would be invisible on a bridge and swamp a small frame.
        """
        return max(self._load_scale_fraction * self._model_diagonal(), _LOAD_SIZE_MIN)

    def _restraint_size_cap(self) -> float:
        """The support-glyph maximum size: 500 mm in the model's length unit."""
        from .._unit_scaling import length_scale_factor

        units = getattr(self._model, "units", None) or {}
        return 0.5 * length_scale_factor(units)

    def highlight_elements(
        self,
        frame_ids: Optional[list[str]] = None,
        area_ids: Optional[list[str]] = None,
        color: tuple[float, float, float] = (1.0, 0.0, 0.0),
        label: Optional[str] = None,
        radius: Optional[float] = None,
        *,
        link_ids: Optional[list[str]] = None,
    ) -> "ModelViewer":
        """Highlight specific elements.

        Each member's selection tube is sized from its own section (the section
        envelope's diagonal, or the section's outer diameter); a member whose
        section has no display dimensions falls back to *radius*.  A link is
        highlighted as a tube along its drawn centreline (or a marker for a
        zero-length link).

        Args:
            frame_ids: Frame element IDs to highlight.
            area_ids: Area element IDs to highlight.
            color: Highlight colour (RGB 0..1).
            label: Optional text label near the highlighted group.
            radius: Fallback tube radius.  Defaults to :meth:`highlight_radius`
                — a model-scaled width.
            link_ids: Link element IDs to highlight.  Keyword-only.

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()

        if radius is None:
            radius = self.highlight_radius()
        id_set = set(frame_ids or [])
        matched_frames = [f for f in self._frames if f.elem_id in id_set]
        matched_shells = [s for s in self._shells if s.area_id in (area_ids or [])]
        link_set = set(link_ids or [])
        matched_links = [lk for lk in self._links if lk.link_id in link_set]

        h = HighlightDef(
            frame_ids=frame_ids or [],
            area_ids=area_ids or [],
            link_ids=link_ids or [],
            color=color,
            label=label,
            radius=radius,
            frame_radii=self._frame_highlight_radii(matched_frames, radius),
            shell_halves=self._shell_highlight_halves(matched_shells),
            link_radii=self._link_highlight_radii(matched_links, radius),
            frames=matched_frames,
            shells=matched_shells,
            links=matched_links,
        )

        self._backend.render_highlights([h], shrink=self._shrink)
        return self

    def highlight_nodes(
        self,
        node_ids: list[str],
        color: tuple[float, float, float] = (0.0, 1.0, 0.0),
        label: Optional[str] = None,
    ) -> "ModelViewer":
        """Highlight specific nodes.

        The node cue is a sphere of **twice** the node marker's *displayed*
        size — the doubling is applied by the render backend after the pixel
        minimum, so a selected node stays visibly larger than the markers it
        sits among even when the marker size is floored.

        Args:
            node_ids: Node IDs to highlight.
            color: Highlight colour (RGB 0..1).
            label: Optional text label.

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()

        id_set = set(node_ids)
        matched_nodes = [n for n in self._nodes if n.node_id in id_set]
        h = HighlightDef(
            node_ids=node_ids,
            color=color,
            label=label,
            node_radius=self._node_size,
            nodes=matched_nodes,
        )
        self._backend.render_highlights([h], shrink=self._shrink)
        return self

    def highlight_springs(
        self,
        spring_node_ids: list[str],
        color: tuple[float, float, float] = (0.0, 1.0, 0.0),
        label: Optional[str] = None,
    ) -> "ModelViewer":
        """Highlight specific support springs, named by their node id.

        A spring is a node-scoped condition, so it is keyed by the joint it
        attaches to rather than an id of its own.

        Args:
            spring_node_ids: Node ids of the springs to highlight.
            color: Highlight colour (RGB 0..1).
            label: Optional text label.

        Returns:
            ``self`` for chaining.
        """
        self._extract_geometry()

        id_set = set(spring_node_ids)
        matched_springs = [s for s in self._springs if s.node_id in id_set]
        h = HighlightDef(
            spring_ids=spring_node_ids,
            color=color,
            label=label,
            node_radius=self._node_size,
            springs=matched_springs,
        )
        self._backend.render_highlights([h], shrink=self._shrink)
        return self

    # ── Selection-cue sizing ──────────────────────────────────────────

    def _section_lookup(self) -> "tuple[dict, dict, dict]":
        """The model's ``(sections, materials, units)`` for cue sizing."""
        model = self._model
        sections = getattr(model, "sections", {}) or {}
        materials = getattr(model, "materials", {}) or {}
        units = getattr(model, "units", None) or {}
        return sections, materials, units

    def _frame_highlight_radii(
        self, frames: list["FrameGeom"], fallback: float
    ) -> Optional[list[float]]:
        """Per-frame selection-tube radii (half the section envelope diagonal)."""
        from ..model.section_display import selection_tube_diameter

        sections, materials, _ = self._section_lookup()
        radii: list[float] = []
        for frame in frames:
            section = sections.get(frame.section)
            diameter = selection_tube_diameter(section, materials) if section is not None else None
            radii.append(diameter / 2.0 if diameter else fallback)
        return radii

    def _shell_highlight_halves(self, shells: list["ShellGeom"]) -> Optional[list[float]]:
        """Per-shell slab half-thicknesses (150 % of the shell's display thickness)."""
        from ..model.section_display import shell_display_thickness

        sections, _, units = self._section_lookup()
        halves: list[float] = []
        for shell in shells:
            # ``shell_display_thickness`` accepts a missing section (``None`` →
            # the 200 mm default), so no explicit None-guard is needed here —
            # unlike ``_frame_highlight_radii``, where ``selection_tube_diameter``
            # requires a real section and the guard selects the fallback radius.
            section = sections.get(shell.section)
            thickness = shell_display_thickness(section, units)
            halves.append(0.75 * thickness)
        return halves

    @staticmethod
    def _link_highlight_radii(links: list["LinkGeom"], fallback: float) -> Optional[list[float]]:
        """Per-link selection-tube radii, at least a 10 % margin over the box.

        A link's box cross-section is sized from its directional stiffnesses, so
        the model-scaled fallback tube can be *thinner* than the box and the
        selection cue would hide inside it.  Each link therefore gets
        ``max(fallback, _LINK_HIGHLIGHT_MARGIN × half)``, where ``half`` is the
        larger cross-section half-extent (``max(depth_half, breadth_half)``).
        """
        radii: list[float] = []
        for link in links:
            half = max(float(link.depth_half or 0.0), float(link.breadth_half or 0.0))
            radii.append(max(fallback, _LINK_HIGHLIGHT_MARGIN * half))
        return radii

    def clear_highlights(self) -> "ModelViewer":
        """Remove highlights added by :meth:`highlight_elements` /
        :meth:`highlight_nodes` / :meth:`highlight_springs`.

        Selection highlighting is re-issued on every change, so this is what
        keeps successive selections from stacking up in the scene.

        Returns:
            ``self`` for chaining.
        """
        self._backend.clear_highlights()
        return self

    # ── Annotation ───────────────────────────────────────────────────

    def clear_deformed(self) -> "ModelViewer":
        """Remove the deformed-shape overlay, leaving the model itself drawn.

        Returns:
            ``self`` for chaining.
        """
        self._backend.clear_category("deformed")
        return self

    def clear_forces(self) -> "ModelViewer":
        """Remove the force-flag overlay, leaving the model itself drawn.

        The sibling of :meth:`clear_deformed`: a flag diagram and a deformed
        shape are independent overlays, so toggling one off must not disturb
        the other.

        Returns:
            ``self`` for chaining.
        """
        self._backend.clear_category("force_flags")
        return self

    def clear_shell_forces(self) -> "ModelViewer":
        """Remove the shell scalar-field overlay, leaving the model itself drawn.

        The sibling of :meth:`clear_forces`: a shell overlay, a flag diagram and
        a deformed shape are independent, so toggling one off must not disturb
        the others.

        Returns:
            ``self`` for chaining.
        """
        self._backend.clear_category("shell_forces")
        return self

    def clear_results(self) -> "ModelViewer":
        """Remove every results overlay — the deformed shape, force flags and shells.

        The model, the node cloud and the annotations are untouched: this clears
        what a *results* action put there, which is what a "clear results"
        command should undo.

        Returns:
            ``self`` for chaining.
        """
        self.clear_deformed()
        self.clear_forces()
        self.clear_shell_forces()
        return self

    def annotate(
        self,
        text: str,
        node_id: Optional[str] = None,
        position: Optional[np.ndarray] = None,
        color: tuple[float, float, float] = (1.0, 1.0, 0.0),
        font_size: int = 14,
    ) -> "ModelViewer":
        """Add a text annotation in 3D space.

        Args:
            text: Annotation text.
            node_id: Attach to this node's position.
            position: Explicit 3D position.  Ignored if *node_id* given.
            color: Text colour (RGB 0..1).
            font_size: Font size in points.

        Returns:
            ``self`` for chaining.
        """
        if node_id is not None:
            nd = self._model.nodes.get(node_id)
            if nd is None:
                logger.warning("Warning: node %s not found.", node_id)
                return self
            position = np.array([nd.x, nd.y, nd.z], dtype=float)
        elif position is None:
            raise ValueError("Provide either 'node_id' or 'position'.")

        ann = AnnotationDef(
            text=text,
            position=position,
            color=color,
            font_size=font_size,
        )
        self._backend.render_annotations([ann])
        return self

    # ── Display & export ─────────────────────────────────────────────

    def show(self) -> None:
        """Display the interactive view."""
        self._backend.show()

    def screenshot(self, path: str) -> None:
        """Save a screenshot.

        Args:
            path: Output path (e.g. ``'view.png'``).
        """
        self._backend.screenshot(path)

    def export_html(self, path: str) -> None:
        """Export to standalone interactive HTML.

        Args:
            path: Output path (e.g. ``'view.html'``).
        """
        self._backend.export_html(path)

    def clear(self) -> None:
        """Remove all actors from the scene."""
        self._backend.clear()
