"""PyVista render backend for ModelViewer."""

import contextlib
import logging
from typing import Any, Optional

import numpy as np

from ..restraint_glyphs import support_glyph
from .base import (
    AnnotationDef,
    FrameGeom,
    HighlightDef,
    JointGeom,
    LinkGeom,
    NodeGeom,
    RenderBackend,
    RestraintGeom,
    ShellGeom,
    SpringGeom,
    polygon_face_count,
)

logger = logging.getLogger(__name__)

#: Fraction of a glyph's size the value-label text is offset past the end of
#: the glyph it names (in model units).  The glyph's peak magnitude is drawn at
#: ``size``, so the gap scales with the glyph rather than the model.  Too small a
#: gap leaves the billboarded text clipping into — and reading as hidden behind —
#: the glyph it is attached to.
_VALUE_LABEL_GAP = 0.1


def _unit_vec(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else np.array([1.0, 0.0, 0.0])


def _polygon_cells(polygons: list[np.ndarray]) -> tuple[np.ndarray, list[int]]:
    """PyVista cell connectivity for area elements — **quads kept as quads**.

    A 4-vertex element becomes one ``[4, i, j, k, l]`` face rather than the two
    triangles a fan would produce.  Fanning a quad invents a diagonal the
    element does not have, and ``show_edges=True`` draws every cell edge, so the
    diagonal is *visible* on every slab in the viewport.

    It also matters once a shape is deformed: a displaced quad's corners are
    generally **non-coplanar**, and a non-planar quad has no unique surface —
    VTK has to split it along a diagonal, and which one is arbitrary, so
    neighbouring warped quads can crease inconsistently (``docs/dev_notes.md`` →
    *Quads stay quads*).  Triangles stay triangles; only 5+ sided polygons are
    fanned, and there the fan is deterministic.

    Args:
        polygons: Vertex arrays in element order, each of shape ``(N, 3)``.
            A polygon with fewer than three vertices is skipped.

    Returns:
        ``(faces, face_counts)`` — the flat ``[count, i0, i1, …]`` array PyVista
        expects, and how many faces each input polygon contributed (one for a
        triangle or quad, ``N - 2`` for a fanned n-gon, zero when skipped), so
        callers can map colours or scalars cell by cell.
    """
    faces: list[int] = []
    counts: list[int] = []
    offset = 0
    for poly in polygons:
        n = len(poly)
        if n == 3:
            faces.extend([3, offset, offset + 1, offset + 2])
        elif n == 4:
            faces.extend([4, offset, offset + 1, offset + 2, offset + 3])
        elif n > 4:
            for i in range(1, n - 1):
                faces.extend([3, offset, offset + i, offset + i + 1])
        counts.append(polygon_face_count(n))
        offset += n
    return np.array(faces, dtype=int), counts


def _shrunk_segment(
    start: np.ndarray, end: np.ndarray, shrink: float
) -> tuple[np.ndarray, np.ndarray]:
    """Pull a segment's endpoints toward its midpoint by *shrink*.

    The SAP2000 *shrink elements* display: at ``shrink=0.9`` every member is
    drawn at 90 % of its length, centred on its true position, so its joints read
    as gaps.  ``shrink=1.0`` (the default) is the true geometry.
    """
    a = np.asarray(start, dtype=float)
    b = np.asarray(end, dtype=float)
    if shrink >= 1.0:
        return a, b
    mid = (a + b) * 0.5
    return mid + (a - mid) * shrink, mid + (b - mid) * shrink


def _link_endpoints(link: Any, shrink: float) -> tuple[np.ndarray, np.ndarray]:
    """Drawn ``(start, end)`` for a link's centreline / rigid tie, shrunk.

    A zero-length link gets a short stub along its local-1 axis (centred on its
    node), so the centreline is non-degenerate and picks reliably.
    """
    start = np.asarray(link.start, dtype=float)
    if link.zero_length:
        half = float(link.axial_half or 0.0)
        vx = np.asarray(link.vx, dtype=float) if link.vx is not None else np.array([1.0, 0.0, 0.0])
        a = start - vx * half
        b = start + vx * half
    else:
        a = start
        b = np.asarray(link.end, dtype=float)
    return _shrunk_segment(a, b, shrink)


def _shrunk_polygon(vertices: np.ndarray, shrink: float) -> np.ndarray:
    """Scale a polygon toward its centroid by *shrink* — display only.

    The area-element counterpart of :func:`_shrunk_segment`, matching
    ``_build_deformed_mesh``'s ``shrink`` (which scales the rest positions before
    displacing them, so its point-count stays animation-invariant).
    """
    if shrink >= 1.0:
        return vertices
    centroid = vertices.mean(axis=0)
    return centroid + (vertices - centroid) * shrink


def _polygon_normal(vertices: np.ndarray) -> Optional[np.ndarray]:
    """Unit normal of a polygon, or ``None`` when it is degenerate."""
    if len(vertices) < 3:
        return None
    normal = np.cross(vertices[1] - vertices[0], vertices[2] - vertices[0])
    length = float(np.linalg.norm(normal))
    if length < 1e-12:
        return None
    return normal / length


def _selection_slab(vertices: np.ndarray, half_thickness: float) -> Any:
    """A thin slab straddling a polygon — the area-element counterpart of a tube.

    Extruded symmetrically along the polygon's normal, so it **surrounds** the
    element rather than lying on it: two faces offset to either side, joined by a
    rim the width of the frame tube's diameter.

    A coincident highlight has to win a depth test against the very surface it
    marks, and against a translucent one — the default shell opacity — a
    translucent highlight washes out entirely.  Both were tried on the real
    viewport and both failed; volume cannot, which is exactly why a selected frame
    is a tube.
    """
    import pyvista as pv

    face = np.asarray(vertices, dtype=float)
    normal = _polygon_normal(face)
    if normal is None:
        return pv.PolyData()
    n = len(face)
    points = np.vstack([face + normal * half_thickness, face - normal * half_thickness])
    cells: list[int] = [n, *range(n), n, *range(n, 2 * n)]
    for i in range(n):
        j = (i + 1) % n
        cells += [4, i, j, n + j, n + i]
    return pv.PolyData(points, faces=np.array(cells, dtype=int))


def _flag_direction(
    quantity: str,
    start: np.ndarray,
    end: np.ndarray,
    angle: float = 0.0,
) -> Optional[np.ndarray]:
    """Return the flag-diagram extrusion direction (unit normal) for a frame.

    Mirrors :func:`fea_toolkit.plotting.viz_forces._compute_flag_direction`
    so ``ModelViewer.overlay_forces`` produces the same diagram as the
    :func:`plot_force_diagram` path.  The mapping operates on the local
    force/moment quantity (``Fx``/``Fy``/``Fz``/``Mx``/``My``/``Mz``).

    Args:
        quantity: Force/moment quantity name.
        start: I-end global coordinates, shape ``(3,)``.
        end: J-end global coordinates, shape ``(3,)``.
        angle: SAP2000 section rotation (degrees) about the local x-axis.
            A nonzero value rotates the local y/z axes used to place the
            flag plane.

    Returns:
        Unit normal vector, or ``None`` for a zero-length member.
    """
    from ...model.geometry import get_local_axes

    axis = np.asarray(end, dtype=float) - np.asarray(start, dtype=float)
    norm = np.linalg.norm(axis)
    if norm < 1e-12:
        return None
    try:
        _, vy, vz = get_local_axes(axis / norm, angle)
    except Exception:
        # Mirror ``viz_forces._compute_flag_direction``: fall back to the
        # global-frame vy/vz and still apply the quantity mapping below.
        vy = np.array([0.0, 1.0, 0.0])
        vz = np.array([0.0, 0.0, 1.0])

    direction = {
        "Fx": vz,
        "Fy": vy,
        "Fz": vz,
        "Mx": vy,
        "My": -vz,
        "Mz": vy,
    }.get(quantity, vz)
    return np.array(direction, dtype=float).copy()


#: Node markers are sized in **pixels**: a model-unit radius cannot be converted
#: without the camera.  ``radius * 20`` previously drew sub-pixel markers (0.4 px
#: at the default 0.02) -- invisible, and almost impossible to click -- hence a
#: scale that keeps ``radius`` meaningful plus a floor that keeps them visible.
_NODE_POINT_SCALE = 600.0
_MIN_NODE_POINT_SIZE = 6.0

#: A selected-spring cue is drawn at least this margin over the spring's own
#: pickable marker (which is already twice the node-marker size), so the
#: selection reads as larger than the spring it selects.
_SPRING_HIGHLIGHT_MARGIN = 1.1

#: Opacity of a selection cue (a highlighted frame / node / shell).  A single
#: translucent yellow is the project's selection convention: translucent enough
#: to read the member it covers, opaque enough to read as "selected" over any
#: section colour.
_HIGHLIGHT_OPACITY = 0.5


def node_point_size(radius: float) -> float:
    """Marker size in pixels for a model-relative *radius*.

    Args:
        radius: Model-relative marker size (``ModelViewer.show_model``'s
            ``node_size``).

    Returns:
        Pixel size, floored so small markers stay visible and clickable.
    """
    return max(_MIN_NODE_POINT_SIZE, float(radius) * _NODE_POINT_SCALE)


def selection_node_point_size(radius: float) -> float:
    """Pixel size of a selection node cue — twice the normal marker's size.

    The 2× factor is applied to the **displayed** size (after the pixel
    minimum), not to the radius, so a selected node stays visibly larger than
    the marker it sits in even when :func:`node_point_size` is floored.
    """
    return 2.0 * node_point_size(radius)


def selection_spring_point_size(radius: float) -> float:
    """Pixel size of a selected-spring cue — 10 % over the spring marker.

    A spring's own pickable marker already uses :func:`selection_node_point_size`
    (twice the node size), so a selection cue drawn at that same size would be
    indistinguishable from the unselected spring.  This adds the
    :data:`_SPRING_HIGHLIGHT_MARGIN` margin on top.
    """
    return _SPRING_HIGHLIGHT_MARGIN * selection_node_point_size(radius)


def _flag_rgb(col_val: float, max_abs: float) -> tuple[float, float, float]:
    """Map a signed flag value to a diverging RGB colour in ``0..1``.

    Identical colour mapping to
    :func:`fea_toolkit.plotting.viz_forces._add_coloured_poly`: positive →
    warm (red), negative → cool (blue), saturated by ``|col_val| / max_abs``.
    """
    t = min(abs(col_val) / max(max_abs, 1e-12), 1.0)
    if col_val >= 0:
        return (0.3 + 0.7 * t, 0.3 - 0.2 * t, 0.3 - 0.3 * t)
    return (0.3 - 0.3 * t, 0.3 - 0.2 * t, 0.3 + 0.7 * t)


def _dedupe_load_vertices(vertices, length: float) -> list[np.ndarray]:
    """Drop coincident corners from a load-flag polygon (defence in depth).

    A load with one zero end intensity collapses two corners onto the same
    point; dropping the duplicate leaves a clean triangle instead of a
    degenerate quad.
    """
    out: list[np.ndarray] = []
    for raw in vertices:
        v = np.asarray(raw, dtype=float)
        dup = any(
            np.array_equal(v, w) or (length > 0.0 and float(np.linalg.norm(v - w)) <= 1e-9 * length)
            for w in out
        )
        if not dup:
            out.append(v)
    return out


def _point_in_polygon_2d(point, poly) -> bool:
    """Even-odd ray cast for a point in a 2D polygon (``poly`` shape ``(N, 2)``)."""
    x, y = point
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _points_in_polygon(vertices, n: int) -> list[np.ndarray]:
    """``n`` points spread over a planar polygon, deterministic and inside it.

    The polygon is projected onto its dominant plane, a square-ish lattice is
    laid over the bounding box, and the lattice points inside the face (even-odd
    ray cast) are kept.  When the face is too thin for the lattice to cover
    ``n`` cells, fan-triangle centroids fill the remainder.
    """
    verts = np.asarray(vertices, dtype=float)
    m = len(verts)
    if m < 3 or n <= 0:
        return []
    normal = _polygon_normal(verts)
    if normal is None:
        return [verts[i].copy() for i in range(min(n, m))]

    drop = int(np.argmax(np.abs(normal)))
    axes = [ax for ax in (0, 1, 2) if ax != drop]
    pts2d = verts[:, axes]
    minxy = pts2d.min(axis=0)
    maxxy = pts2d.max(axis=0)
    span = maxxy - minxy
    if span[0] <= 1e-12 and span[1] <= 1e-12:
        return [verts[i].copy() for i in range(min(n, m))]

    cols = max(1, int(np.ceil(np.sqrt(n * span[0] / span[1])))) if span[1] > 1e-12 else 1
    rows = max(1, int(np.ceil(n / cols)))
    xs = np.linspace(minxy[0], maxxy[0], cols + 2)[1:-1]
    ys = np.linspace(minxy[1], maxxy[1], rows + 2)[1:-1]

    inside = [q for q in ((x, y) for x in xs for y in ys) if _point_in_polygon_2d(q, pts2d)]
    if len(inside) < n:
        centroid = pts2d.mean(axis=0)
        for i in range(m):
            if len(inside) >= n:
                break
            a, b = pts2d[i], pts2d[(i + 1) % m]
            inside.append((a + b + centroid) / 3.0)

    a0, a1 = axes
    origin = verts[0]
    points = []
    for q in inside[:n]:
        p = np.zeros(3)
        p[a0], p[a1] = q
        p[drop] = (float(np.dot(normal, origin)) - normal[a0] * q[0] - normal[a1] * q[1]) / normal[
            drop
        ]
        points.append(p)
    return points


def _extrude_area_flag(vertices, direction, height):
    """A one-sided pressure prism: the face plus an offset copy and a rim.

    Returns PyVista-ready ``(points, faces)``, or ``([], [])`` for a degenerate
    face or zero height.  The base is the original face, the top is offset by
    ``direction * height``, and the rim joins the two so the prism reads as a
    3D flag whose offset side is the pressure direction.
    """
    face = np.asarray(vertices, dtype=float)
    n = len(face)
    if n < 3:
        return [], []
    d = np.asarray(direction, dtype=float)
    norm = float(np.linalg.norm(d))
    if norm < 1e-12 or abs(float(height)) < 1e-12:
        return [], []
    top = face + d * (height / norm)
    points = np.vstack([face, top])
    faces: list[int] = [n, *range(n), n, *range(n, 2 * n)]
    for i in range(n):
        j = (i + 1) % n
        faces += [4, i, j, n + j, n + i]
    return points, faces


def _add_load_colour_legend(plotter, max_abs: float, title: str = "Area load (pressure)") -> None:
    """Scalar bar mapping the diverging :func:`_flag_rgb` scale back to pressure.

    The colour-fill mesh is drawn with direct RGB (no scalar range), so this
    legend is informational: it maps ``-max_abs → 0 → +max_abs`` through the
    same diverging colours, so a colour on a face reads back to a value.
    """
    import pyvista as pv

    if max_abs <= 0.0:
        return
    lut = pv.LookupTable()
    lut.n_values = 256
    lut.scalar_range = (-max_abs, max_abs)
    colors = np.zeros((256, 4), dtype=np.uint8)
    for i in range(256):
        t = -1.0 + 2.0 * i / 255.0
        r, g, b = _flag_rgb(t * max_abs, max_abs)
        colors[i] = (int(r * 255), int(g * 255), int(b * 255), 255)
    lut.values = colors

    # A standalone scalar bar must not fall back to the last mesh's mapper, so
    # give it its own mapper carrying the lookup table and the pressure range.
    import vtk

    mapper = vtk.vtkDataSetMapper()
    mapper.SetLookupTable(lut)
    mapper.SetScalarRange(-max_abs, max_abs)
    plotter.add_scalar_bar(
        title=title,
        mapper=mapper,
        position_x=0.82,
        position_y=0.1,
        width=0.06,
        height=0.6,
        title_font_size=10,
        label_font_size=8,
        bold=False,
        italic=False,
        shadow=False,
    )


class PyVistaRenderer(RenderBackend):
    """Render backend using PyVista.

    Requires ``pyvista`` — install via ``pip install pyvista``.
    """

    def __init__(
        self,
        off_screen: bool = False,
        notebook: bool = False,
        plotter: Optional[Any] = None,
    ):
        self._plotter = None
        self._off_screen = off_screen
        self._notebook = notebook
        # Keep track of all actors so ``clear()`` can remove them
        self._actors: list = []
        # ... and of the actors of each *category* (frames, shells, nodes,
        # highlights, ...) so one overlay can be removed or hidden without
        # rebuilding the whole scene -- repeated selection highlighting and
        # the GUI's display toggles both need this.
        self._categories: dict = {}
        self._scalar_bar_title: Optional[str] = None
        if plotter is not None:
            # An injected plotter -- e.g. a ``pyvistaqt.QtInteractor`` that
            # embeds the viewport in a Qt app.  Use it directly and
            # decorate it the same way a lazily-created plotter would be.
            self._plotter = plotter
            self._decorate_plotter()

    # ── Plotter initialisation ───────────────────────────────────────

    @property
    def plotter(self):
        if self._plotter is None:
            import pyvista as pv

            # Use pyvista's global theme
            theme = pv.global_theme
            theme.font.label_size = 12
            kwargs = {"off_screen": self._off_screen, "notebook": self._notebook}
            # Only pass window_size in off_screen mode
            if self._off_screen:
                kwargs["window_size"] = [1920, 1080]
            self._plotter = pv.Plotter(**kwargs)
            self._decorate_plotter()
        return self._plotter

    def _decorate_plotter(self) -> None:
        """Add the standard axes triad and cartesian grid to the plotter."""
        self._plotter.show_axes()
        # Show a cartesian ruler grid on the back face.  ``location="outer"``
        # draws the axes along the bounding box's *outer edges*
        # (vtkCubeAxesActor ``VTK_FLY_OUTER_EDGES``), which reads as a spherical
        # "globe" cage from the isometric camera; ``"closest"`` gives the straight
        # cartesian triad (``VTK_FLY_CLOSEST_TRIAD``) instead.
        with contextlib.suppress(Exception):
            self._plotter.show_grid(
                grid="back",
                location="closest",
                ticks="both",
            )

    # ── Actor bookkeeping ────────────────────────────────────────────

    def _add_actor(self, actor: Any, category: str) -> None:
        """Track *actor* globally and under *category*.

        Args:
            actor: The actor returned by ``plotter.add_mesh``.
            category: Logical group -- ``"frames"``, ``"shells"``, ``"nodes"``,
                ``"restraints"``, ``"highlights"``, ``"annotations"``,
                ``"deformed"`` or ``"force_flags"``.
        """
        self._actors.append(actor)
        self._categories.setdefault(category, []).append(actor)

    def _add_overlay(self, actor: Any, category: str) -> None:
        """Track decoration: a highlight, label, support marker, deformed shape or
        force flag.

        Overlays are drawn *over* the elements, so they must not be pickable --
        otherwise a pickable overlay steals the click that was aimed at the
        element underneath it (``docs/dev_notes.md``, *PyVista picking
        contract*).
        """
        with contextlib.suppress(Exception):
            actor.SetPickable(False)
        self._add_actor(actor, category)

    def _add_point_labels(
        self,
        points: list,
        texts: list[str],
        category: str,
        *,
        color: tuple[float, float, float],
        font_size: int = 12,
    ) -> None:
        """Draw text labels anchored at *points*, grouped under *category*.

        The shared text path for the applied-load value labels and, later, the
        element-label category (P23) — no marker glyph, just the text, so a
        crowded glyph set stays legible.
        """
        if not texts:
            return
        p = self.plotter
        actor = p.add_point_labels(
            np.asarray(points, dtype=float),
            texts,
            font_size=font_size,
            text_color=color,
            point_color=color,
            point_size=0,
            shape=None,
            show_points=False,
        )
        self._add_overlay(actor, category)

    def clear_category(self, category: str) -> None:
        """Remove every actor of *category* from the scene.

        Used to redraw one overlay -- e.g. the selection highlight -- without
        rebuilding the rest of the scene.

        Args:
            category: Category name, as passed to :meth:`_add_actor`.
        """
        actors = self._categories.pop(category, [])
        if not actors:
            return
        p = self._plotter
        if p is not None:
            for actor in actors:
                with contextlib.suppress(Exception):
                    p.remove_actor(actor)
        for actor in actors:
            with contextlib.suppress(ValueError):
                self._actors.remove(actor)

    def set_category_visible(self, category: str, visible: bool) -> None:
        """Show or hide every actor of *category*.

        Args:
            category: Category name, as passed to :meth:`_add_actor`.
            visible: New visibility.
        """
        for actor in self._categories.get(category, []):
            with contextlib.suppress(Exception):
                actor.SetVisibility(bool(visible))
        if self._plotter is not None:
            with contextlib.suppress(Exception):
                self._plotter.render()

    def set_category_opacity(self, category: str, opacity: float) -> None:
        """Set the opacity of every actor of *category*.

        In place rather than by re-rendering: PyVista can change an actor's
        opacity directly, so a transparency control does not have to rebuild the
        mesh — which is what keeps adjusting it interactive on a large model.

        Args:
            category: Category name, as passed to :meth:`_add_actor`.
            opacity: New opacity — ``0`` invisible, ``1`` opaque.
        """
        for actor in self._categories.get(category, []):
            with contextlib.suppress(Exception):
                actor.GetProperty().SetOpacity(float(opacity))
        if self._plotter is not None:
            with contextlib.suppress(Exception):
                self._plotter.render()

    def actors(self, category: str) -> list:
        """Actors registered under *category*, in creation order.

        Args:
            category: ``"frames"``, ``"shells"``, ``"nodes"``, ``"restraints"``,
                ``"highlights"``, ``"annotations"``, ``"deformed"`` or
                ``"force_flags"``.

        Returns:
            The actors, empty when the category has none.
        """
        return list(self._categories.get(category, ()))

    def category_of_actor(self, actor: Any) -> Optional[str]:
        """Which render category *actor* belongs to, or ``None``.

        A viewport pick hands back the picked actor; this is the reverse
        lookup into the batch bookkeeping, so a pick knows whether it hit
        ``"frames"``, ``"shells"``, ``"nodes"`` (or an overlay).

        Args:
            actor: An actor previously returned by ``plotter.add_mesh``.

        Returns:
            The category name, or ``None`` when the actor is unknown.
        """
        for category, actors in self._categories.items():
            for candidate in actors:
                if candidate is actor:
                    return category
        return None

    def clear_highlights(self) -> None:
        """Remove the actors drawn by :meth:`render_highlights`."""
        self.clear_category("highlights")

    # ── Frame elements ───────────────────────────────────────────────

    def render_frames(
        self,
        frames: list[FrameGeom],
        colors: dict[str, tuple[float, float, float]],
        opacity: float = 1.0,
        shrink: float = 1.0,
        element_colors: Optional[dict[str, tuple[float, float, float]]] = None,
    ) -> None:
        if not frames:
            return
        p = self.plotter

        # Build a single pyvista PolyData with all frame lines
        n = len(frames)
        points = np.zeros((n * 2, 3))
        lines = np.zeros((n, 3), dtype=int)  # VTK: [n_pts, i, j]
        per_line_color = np.zeros((n, 3))
        for idx, f in enumerate(frames):
            points[idx * 2], points[idx * 2 + 1] = _shrunk_segment(f.start, f.end, shrink)
            lines[idx] = [2, idx * 2, idx * 2 + 1]
            if element_colors is not None:
                per_line_color[idx] = element_colors.get(f.elem_id, (0.5, 0.5, 0.5))
            else:
                per_line_color[idx] = colors.get(f.section, (0.5, 0.5, 0.5))

        import pyvista as pv

        mesh = pv.PolyData(points, lines=lines)
        mesh["rgb"] = per_line_color
        actor = p.add_mesh(
            mesh,
            scalars="rgb",
            rgb=True,
            opacity=opacity,
            line_width=2,
            show_scalar_bar=False,
        )
        self._add_actor(actor, "frames")

    def render_extruded_frames(
        self,
        frames: list[FrameGeom],
        sections: dict,
        colors: dict[str, tuple[float, float, float]],
        opacity: float = 1.0,
        shrink: float = 1.0,
        detail: str = "plates",
        materials: Optional[dict] = None,
        element_colors: Optional[dict[str, tuple[float, float, float]]] = None,
    ) -> None:
        """Draw frames as extruded solids — one batched, **non-pickable** actor.

        The line skeleton drawn by :meth:`render_frames` remains the pickable
        frame layer, so selection, highlighting and hide/isolate keep working
        exactly as they do for the line view; this actor is pure decoration.
        """
        if not frames:
            return
        from ..extruded_frames import build_extruded_frame_mesh

        mesh = build_extruded_frame_mesh(
            frames,
            sections,
            colors,
            detail=detail,
            shrink=shrink,
            materials=materials,
            element_colors=element_colors,
        )
        if mesh.points.size == 0:
            return

        import pyvista as pv

        pv_mesh = pv.PolyData(mesh.points, faces=mesh.faces)
        pv_mesh.cell_data["rgb"] = mesh.face_colors
        actor = self.plotter.add_mesh(
            pv_mesh,
            scalars="rgb",
            rgb=True,
            opacity=opacity,
            lighting=False,  # unlit: no normal/orientation ambiguity on open surfaces
            show_scalar_bar=False,
        )
        actor.SetPickable(False)
        self._add_actor(actor, "frames")

    # ── Shell elements ───────────────────────────────────────────────

    def render_shells(
        self,
        shells: list[ShellGeom],
        colors: dict[str, tuple[float, float, float]],
        opacity: float = 1.0,
        shrink: float = 1.0,
        scalar_field: Optional[dict[str, float]] = None,
        scalar_bar_title: Optional[str] = None,
        element_colors: Optional[dict[str, tuple[float, float, float]]] = None,
    ) -> None:
        if not shells:
            return
        p = self.plotter
        import pyvista as pv

        verts = np.vstack([_shrunk_polygon(s.vertices, shrink) for s in shells])
        faces, face_counts = _polygon_cells([s.vertices for s in shells])

        # One colour per *face*: a quad is a single face and takes a single
        # colour, and only a fanned n-gon contributes more than one.  A scalar
        # field (e.g. the applied-load pressure) recolours the faces on the
        # diverging scale instead of the section palette — no separate overlay.
        max_abs = (
            max((abs(v) for v in scalar_field.values() if v is not None), default=0.0)
            if scalar_field is not None
            else 0.0
        )
        cell_colors: list[tuple] = []
        for s, n_faces in zip(shells, face_counts):
            if scalar_field is not None:
                value = scalar_field.get(s.area_id)
                color = _flag_rgb(value, max_abs) if value is not None else (0.7, 0.7, 0.7)
            elif element_colors is not None:
                color = element_colors.get(s.area_id, (0.7, 0.7, 0.7))
            else:
                color = colors.get(s.section, (0.7, 0.7, 0.7))
            cell_colors.extend([color] * n_faces)
        if not cell_colors:
            return

        mesh = pv.PolyData(verts, faces=faces)
        mesh.cell_data["rgb"] = np.array(cell_colors)
        actor = p.add_mesh(
            mesh,
            scalars="rgb",
            rgb=True,
            opacity=opacity,
            show_edges=True,
            edge_color="grey",
            lighting=True,
            show_scalar_bar=False,
        )
        self._add_actor(actor, "shells")
        if scalar_bar_title and max_abs > 0.0:
            self._scalar_bar_title = scalar_bar_title
            _add_load_colour_legend(p, max_abs, title=scalar_bar_title)

    # ── Links ─────────────────────────────────────────────────────────

    def render_links(
        self,
        links: list[LinkGeom],
        colors: dict[str, tuple[float, float, float]],
        opacity: float = 1.0,
        shrink: float = 1.0,
    ) -> None:
        """Draw link elements as oriented boxes, plus a pickable centreline.

        The box — a rectangular prism swept along the link's local-1 axis and
        sized from its directional stiffnesses — is pure decoration (non-
        pickable), exactly as the extruded frame solids are; the centreline is
        the pickable layer, with **one cell per link** so ``SelectionIndex``
        maps a picked cell straight back to a link id.  A length link's
        centreline is its I→J segment; a zero-length link's is a short stub
        along its local-1 axis (centred on the node), so it is non-degenerate
        and picks reliably.
        """
        if not links:
            return
        p = self.plotter
        import pyvista as pv

        # ── Oriented boxes (non-pickable decoration, non-rigid links) ──
        from ..extruded_frames import build_link_mesh

        normal_links = [link for link in links if not link.rigid]
        mesh = build_link_mesh(normal_links, colors, shrink=shrink)
        if mesh.points.size:
            pv_mesh = pv.PolyData(mesh.points, faces=mesh.faces)
            pv_mesh.cell_data["rgb"] = mesh.face_colors
            actor = p.add_mesh(
                pv_mesh,
                scalars="rgb",
                rgb=True,
                opacity=opacity,
                lighting=False,  # unlit: no normal/orientation ambiguity
                show_scalar_bar=False,
            )
            actor.SetPickable(False)
            self._add_actor(actor, "links")

        # ── Rigid ties (non-pickable decoration, fully-Fixed links) ──
        rigid_links = [link for link in links if link.rigid]
        if rigid_links:
            n_r = len(rigid_links)
            r_pts = np.zeros((n_r * 2, 3))
            r_lines = np.zeros((n_r, 3), dtype=int)
            for idx, link in enumerate(rigid_links):
                a, b = _link_endpoints(link, shrink)
                r_pts[idx * 2] = a
                r_pts[idx * 2 + 1] = b
                r_lines[idx] = [2, idx * 2, idx * 2 + 1]
            line_mesh = pv.PolyData(r_pts, lines=r_lines)
            radius = float(rigid_links[0].depth_half or 0.02)
            tie = line_mesh.tube(radius=radius)
            tie_actor = p.add_mesh(
                tie,
                color=(0.4, 0.4, 0.45),
                opacity=opacity,
                show_scalar_bar=False,
            )
            tie_actor.SetPickable(False)
            self._add_actor(tie_actor, "links")

        # ── Pickable centreline (one cell per link) ──
        n = len(links)
        pts = np.zeros((n * 2, 3))
        lines = np.zeros((n, 3), dtype=int)
        for idx, link in enumerate(links):
            a, b = _link_endpoints(link, shrink)
            pts[idx * 2] = a
            pts[idx * 2 + 1] = b
            lines[idx] = [2, idx * 2, idx * 2 + 1]
        centre_mesh = pv.PolyData(pts, lines=lines)
        centre_actor = p.add_mesh(
            centre_mesh,
            color=(0.5, 0.5, 0.5),
            line_width=2,
            opacity=opacity,
            show_scalar_bar=False,
        )
        self._add_actor(centre_actor, "links")

    # ── RC joints ─────────────────────────────────────────────────────

    def render_joints(
        self,
        joints: list[JointGeom],
        color: tuple[float, float, float] = (0.6, 0.4, 0.7),
        opacity: float = 0.5,
        shrink: float = 1.0,
    ) -> None:
        """Draw RC beam-column joint blocks as translucent boxes (decoration).

        Each box is the joint-panel prism — ``width`` along the beam axis (X for
        the standard cruciform), ``height`` along the column axis (Z) and
        ``depth`` out-of-plane (Y) — centred on the joint ``centre``, scaled by
        ``shrink`` so a shrunken frame opens up the joint too.  Non-pickable:
        a joint is a modelling block, not an element a user selects.
        """
        if not joints:
            return
        p = self.plotter
        import pyvista as pv

        for joint in joints:
            cx, cy, cz = joint.centre
            hw = 0.5 * joint.width * shrink
            hh = 0.5 * joint.height * shrink
            hd = 0.5 * joint.depth * shrink
            box = pv.Box(bounds=(cx - hw, cx + hw, cy - hd, cy + hd, cz - hh, cz + hh))
            actor = p.add_mesh(
                box,
                color=color,
                opacity=opacity,
                lighting=False,
                show_edges=True,
                edge_color=(0.5, 0.35, 0.55),
                show_scalar_bar=False,
            )
            actor.SetPickable(False)
            self._add_actor(actor, "joints")

    # ── Springs ───────────────────────────────────────────────────────

    def render_springs(
        self,
        springs: list[SpringGeom],
        style: str = "coil",
        color: tuple[float, float, float] = (0.35, 0.6, 0.25),
        opacity: float = 1.0,
        node_size: float = 0.02,
    ) -> None:
        """Draw soil/foundation support springs as support glyphs.

        The coil / box glyph is pure decoration (non-pickable); the pickable
        layer is one point marker per spring (one cell per spring), so
        ``SelectionIndex`` maps a picked cell straight back to a spring's node
        id.  The marker is drawn at **twice** the normal node-marker size (the
        same doubling the selection node cue uses), so a spring's support point
        reads as a distinct, larger ball.
        """
        if not springs:
            return
        p = self.plotter
        import pyvista as pv

        # ── Decoration (coil or box) ──
        from ..extruded_springs import build_spring_mesh

        mesh = build_spring_mesh(springs, style, color)
        if mesh.points.size:
            if style == "box" and mesh.faces.size:
                pv_mesh = pv.PolyData(mesh.points, faces=mesh.faces)
                pv_mesh.cell_data["rgb"] = mesh.face_colors
                actor = p.add_mesh(
                    pv_mesh,
                    scalars="rgb",
                    rgb=True,
                    opacity=opacity,
                    lighting=False,
                    show_scalar_bar=False,
                )
                actor.SetPickable(False)
                self._add_actor(actor, "springs")
            elif mesh.lines.size:
                pv_mesh = pv.PolyData(mesh.points, lines=mesh.lines)
                pv_mesh.cell_data["rgb"] = mesh.line_colors
                actor = p.add_mesh(
                    pv_mesh,
                    scalars="rgb",
                    rgb=True,
                    opacity=opacity,
                    line_width=3,
                    show_scalar_bar=False,
                )
                actor.SetPickable(False)
                self._add_actor(actor, "springs")

        # ── Pickable marker (one point per spring, double the node size) ──
        pts = np.array([s.position for s in springs])
        cloud = pv.PolyData(pts)
        marker = p.add_mesh(
            cloud,
            color=color,
            point_size=selection_node_point_size(node_size),
            style="points",
            render_points_as_spheres=True,
            opacity=opacity,
            show_scalar_bar=False,
        )
        self._add_actor(marker, "springs")

    # ── Nodes ────────────────────────────────────────────────────────

    def render_nodes(
        self,
        nodes: list[NodeGeom],
        color: tuple[float, float, float] = (0.3, 0.3, 0.3),
        radius: float = 0.02,
        pickable: bool = True,
    ) -> None:
        if not nodes:
            return
        p = self.plotter
        import pyvista as pv

        pts = np.array([n.position for n in nodes])
        cloud = pv.PolyData(pts)
        actor = p.add_mesh(
            cloud,
            color=color,
            point_size=node_point_size(radius),
            style="points",
            render_points_as_spheres=True,
            show_scalar_bar=False,
        )
        if pickable:
            self._add_actor(actor, "nodes")
        else:
            self._add_overlay(actor, "nodes")

    # ── Supports ─────────────────────────────────────────────────────

    def render_restraints(
        self,
        restraints: list[RestraintGeom],
        size: float = 1.0,
        color: tuple[float, float, float] = (0.1, 0.4, 0.6),
        style: str = "block",
    ) -> None:
        if not restraints:
            return
        p = self.plotter

        # The support glyphs, merged into a single mesh — a support is
        # something the model has, not a thing to pick, so it is an overlay.
        glyphs = [
            glyph
            for glyph in (support_glyph(r.position, r.dofs, size, style=style) for r in restraints)
            if glyph is not None
        ]
        if not glyphs:
            return
        import pyvista as pv

        merged = glyphs[0] if len(glyphs) == 1 else pv.merge(glyphs)

        actor = p.add_mesh(
            merged,
            color=color,
            lighting=True,
            show_scalar_bar=False,
        )
        self._add_overlay(actor, "restraints")

    # ── Highlights ───────────────────────────────────────────────────

    def render_highlights(
        self,
        highlights: list[HighlightDef],
        shrink: float = 1.0,
    ) -> None:
        if not highlights:
            return
        p = self.plotter
        import pyvista as pv

        for h in highlights:
            # ── Highlighted frames ──
            if h.frames:
                radii = (
                    h.frame_radii
                    if h.frame_radii is not None
                    else [h.radius or 0.03] * len(h.frames)
                )
                # A tube has one radius for the whole polyline, so group members
                # by their cue radius and build one tube per distinct radius.
                groups: dict[float, list] = {}
                for f, r in zip(h.frames, radii):
                    groups.setdefault(round(float(r), 9), []).append(f)
                for r, members in groups.items():
                    n = len(members)
                    pts = np.zeros((n * 2, 3))
                    lines = np.zeros((n, 3), dtype=int)
                    for idx, f in enumerate(members):
                        pts[idx * 2], pts[idx * 2 + 1] = _shrunk_segment(f.start, f.end, shrink)
                        lines[idx] = [2, idx * 2, idx * 2 + 1]
                    mesh = pv.PolyData(pts, lines=lines)
                    tube = mesh.tube(radius=r)
                    actor = p.add_mesh(
                        tube,
                        color=h.color,
                        opacity=_HIGHLIGHT_OPACITY,
                        show_scalar_bar=False,
                    )
                    self._add_overlay(actor, "highlights")

            # ── Highlighted links ──
            if h.links:
                radii = (
                    h.link_radii if h.link_radii is not None else [h.radius or 0.03] * len(h.links)
                )
                # A tube has one radius for the whole polyline, so group links
                # by their cue radius and build one tube per distinct radius.
                groups: dict[float, list] = {}
                for link, r in zip(h.links, radii):
                    groups.setdefault(round(float(r), 9), []).append(link)
                for r, members in groups.items():
                    n = len(members)
                    pts = np.zeros((n * 2, 3))
                    lines = np.zeros((n, 3), dtype=int)
                    for idx, link in enumerate(members):
                        a, b = _link_endpoints(link, shrink)
                        pts[idx * 2] = a
                        pts[idx * 2 + 1] = b
                        lines[idx] = [2, idx * 2, idx * 2 + 1]
                    mesh = pv.PolyData(pts, lines=lines)
                    tube = mesh.tube(radius=r)
                    actor = p.add_mesh(
                        tube,
                        color=h.color,
                        opacity=_HIGHLIGHT_OPACITY,
                        show_scalar_bar=False,
                    )
                    self._add_overlay(actor, "highlights")

            # ── Highlighted nodes ──
            if h.nodes:
                pts = np.array([n.position for n in h.nodes])
                cloud = pv.PolyData(pts)
                radius = h.node_radius if h.node_radius is not None else 0.02
                actor = p.add_mesh(
                    cloud,
                    color=h.color,
                    point_size=selection_node_point_size(radius),
                    style="points",
                    render_points_as_spheres=True,
                    opacity=_HIGHLIGHT_OPACITY,
                    show_scalar_bar=False,
                )
                self._add_overlay(actor, "highlights")

            # ── Highlighted springs ──
            if h.springs:
                pts = np.array([s.position for s in h.springs])
                cloud = pv.PolyData(pts)
                radius = h.node_radius if h.node_radius is not None else 0.02
                actor = p.add_mesh(
                    cloud,
                    color=h.color,
                    point_size=selection_spring_point_size(radius),
                    style="points",
                    render_points_as_spheres=True,
                    opacity=_HIGHLIGHT_OPACITY,
                    show_scalar_bar=False,
                )
                self._add_overlay(actor, "highlights")

            # ── Highlighted shells ──
            if h.shells:
                # A slab straddling each element, so the cue is volume rather than
                # a coincident surface — see _selection_slab.  Its half-thickness
                # is 150 % of the shell's display thickness (so the slab's total
                # thickness is 1.5 × the shell thickness).
                halves = (
                    h.shell_halves
                    if h.shell_halves is not None
                    else [h.radius or 0.02] * len(h.shells)
                )
                slabs = [
                    _selection_slab(_shrunk_polygon(s.vertices, shrink), float(half))
                    for s, half in zip(h.shells, halves)
                ]
                slabs = [slab for slab in slabs if slab.n_cells]
                if slabs:
                    mesh = slabs[0]
                    for slab in slabs[1:]:
                        mesh = mesh.merge(slab)
                    actor = p.add_mesh(
                        mesh,
                        color=h.color,
                        opacity=_HIGHLIGHT_OPACITY,
                        show_scalar_bar=False,
                    )
                    self._add_overlay(actor, "highlights")

            # ── Label ──
            if h.label:
                centroid = np.zeros(3)
                count = 0
                if h.frames:
                    all_pts = np.vstack([f.start for f in h.frames] + [f.end for f in h.frames])
                    centroid += all_pts.sum(axis=0)
                    count += len(all_pts)
                if h.nodes:
                    for n in h.nodes:
                        centroid += n.position
                        count += 1
                if h.links:
                    for link in h.links:
                        centroid += link.start + link.end
                        count += 2
                if h.springs:
                    for s in h.springs:
                        centroid += s.position
                        count += 1
                if h.shells:
                    for s in h.shells:
                        for v in s.vertices:
                            centroid += v
                            count += 1
                if count > 0:
                    centroid /= count
                else:
                    continue
                lbl = p.add_point_labels(
                    [centroid],
                    [h.label],
                    font_size=16,
                    text_color=h.color,
                    point_color=h.color,
                    point_size=8,
                    shape="rounded_rect",
                )
                self._add_overlay(lbl, "highlights")

    # ── Annotations ──────────────────────────────────────────────────

    def render_annotations(
        self,
        annotations: list[AnnotationDef],
    ) -> None:
        if not annotations:
            return
        p = self.plotter
        for a in annotations:
            actor = p.add_point_labels(
                [a.position],
                [a.text],
                font_size=a.font_size,
                text_color=a.color,
                point_color=a.color,
                point_size=4,
                shape="rounded_rect",
            )
            self._add_overlay(actor, "annotations")

    # ── Deformed shape ───────────────────────────────────────────────

    def render_deformed(
        self,
        frames: list[FrameGeom],
        displacements: dict[str, np.ndarray],
        scale: float = 1.0,
        color: tuple[float, float, float] = (0.3, 0.6, 1.0),
        shells: Optional[list[ShellGeom]] = None,
    ) -> None:
        # The deformed shape is a single overlay: re-drawing it (e.g. each frame
        # of the mode-shape animation) must *replace* the previous shape, not
        # stack another actor on top of it.  Clear first so the prior amplitude
        # does not linger and draw over the new one.
        self.clear_category("deformed")
        if not frames and not shells:
            return
        p = self.plotter
        import pyvista as pv

        # ── Frame centreline ──
        n = len(frames)
        if n:
            pts = np.zeros((n * 2, 3))
            lines = np.zeros((n, 3), dtype=int)
            for idx, f in enumerate(frames):
                d_i = displacements.get(f.node_i, np.zeros(3))
                d_j = displacements.get(f.node_j, np.zeros(3))
                pts[idx * 2] = f.start + d_i * scale
                pts[idx * 2 + 1] = f.end + d_j * scale
                lines[idx] = [2, idx * 2, idx * 2 + 1]

            mesh = pv.PolyData(pts, lines=lines)
            actor = p.add_mesh(
                mesh,
                color=color,
                opacity=0.7,
                line_width=2,
                show_scalar_bar=False,
            )
            self._add_overlay(actor, "deformed")

        # ── Shell faces ──
        if shells:
            shifted: list[np.ndarray] = []
            for s in shells:
                verts = s.vertices
                if len(s.node_ids) == len(verts):
                    verts = np.asarray(
                        [
                            verts[k] + displacements.get(nid, np.zeros(3)) * scale
                            for k, nid in enumerate(s.node_ids)
                        ],
                        dtype=float,
                    )
                shifted.append(verts)
            faces, _ = _polygon_cells(shifted)
            if len(faces):
                shell_mesh = pv.PolyData(np.vstack(shifted), faces=faces)
                shell_actor = p.add_mesh(
                    shell_mesh,
                    color=color,
                    opacity=0.35,
                    show_edges=True,
                    edge_color=color,
                    lighting=False,  # warped quads have no unique normal
                    show_scalar_bar=False,
                )
                self._add_overlay(shell_actor, "deformed")

    # ── Force flags ──────────────────────────────────────────────────

    def render_force_flags(
        self,
        frames: list[FrameGeom],
        forces: dict[str, tuple[float, float]],
        quantity: str = "Mz",
        scale_factor: float = 1.0,
        interiors: Optional[dict] = None,
    ) -> None:
        """Draw force/moment flag diagrams as one merged mesh.

        Args:
            frames: Frame geometries (undeformed) providing the member axes.
            forces: ``{elem_id: (value_at_i, value_at_j)}``.  Values must be
                **local** force/moment components — the flag plane is defined
                by the element's local transverse axis.
            quantity: Local component name (``'Mz'``, ``'My'``, ``'Fx'`` …).
                Also selects the extrusion direction (see
                :func:`_flag_direction`).
            scale_factor: Display scale (length per force/moment unit).
            interiors: Optional ``{elem_id: [(t, value), ...]}`` of interior
                stations (``t`` in 0..1).  When a member has an entry, its flag
                is subdivided into the reconstructed shape instead of a single
                straight I→J triangle (P19 Option A).
        """
        if not frames or not forces:
            return
        p = self.plotter
        import pyvista as pv

        from ...utils import compute_flag_parts

        # Peak |force| for diverging colour normalisation.
        max_abs = 0.0
        for f in frames:
            fij = forces.get(f.elem_id)
            if fij is not None:
                max_abs = max(max_abs, abs(fij[0]), abs(fij[1]))
            for _, v in (interiors or {}).get(f.elem_id, []):
                max_abs = max(max_abs, abs(v))

        # ``compute_flag_parts`` yields ``(vertices, col_val)`` per polygon
        # part (3 or 4 corners), so accumulate a flat VTK face buffer and
        # one RGB colour per polygon (cell data).
        verts_acc: list[np.ndarray] = []
        faces_acc: list[int] = []
        colors_acc: list[tuple[float, float, float]] = []
        vert_offset = 0

        # ``compute_flag_parts`` negates the J-end value internally
        # (``off_j = -vn * Fj * scale``) so a sign-reversed J-end still draws a
        # constant-width flag — e.g. end forces ``(10, -10)`` yield one trapezoid
        # of width 10, not a false zero crossing.  The endpoint path below
        # therefore passes the raw end-force pair; the interior path passes
        # negated second stations (see below).
        def _emit(pt_i, pt_j, vi, vj):
            nonlocal vert_offset
            for verts, col_val in compute_flag_parts(pt_i, pt_j, vn, vi, vj, scale_factor):
                n = len(verts)
                verts_acc.append(np.asarray(verts, dtype=float))
                faces_acc.extend([n, *range(vert_offset, vert_offset + n)])
                colors_acc.append(_flag_rgb(col_val, max_abs))
                vert_offset += n

        for f in frames:
            fij = forces.get(f.elem_id)
            if fij is None:
                continue
            vn = _flag_direction(quantity, f.start, f.end, getattr(f, "angle", 0.0))
            if vn is None:
                continue
            start = np.asarray(f.start, dtype=float)
            end = np.asarray(f.end, dtype=float)
            interior = (interiors or {}).get(f.elem_id)
            if interior:
                pts = [start + (end - start) * float(t) for t, _ in interior]
                vals = [v for _, v in interior]
                for k in range(len(vals) - 1):
                    # The reconstructed stations are continuous section forces
                    # (a single sign convention), while ``compute_flag_parts``
                    # negates its J-end argument to draw a constant-width flag
                    # from a sign-reversed *end* pair.  Negate the subsegment's
                    # second station so a constant interior value (e.g. ``10``
                    # at every station) still draws a constant-width flag.
                    _emit(pts[k], pts[k + 1], vals[k], -vals[k + 1])
            else:
                vi, vj = fij
                _emit(start, end, vi, vj)

        if not verts_acc:
            return

        all_verts = np.vstack(verts_acc)
        mesh = pv.PolyData(all_verts, faces=np.asarray(faces_acc, dtype=int))
        mesh.cell_data["rgb"] = np.asarray(colors_acc, dtype=float)
        actor = p.add_mesh(
            mesh,
            scalars="rgb",
            rgb=True,
            opacity=0.85,
            lighting=False,
            show_scalar_bar=False,
        )
        self._add_overlay(actor, "force_flags")

    def render_loads(
        self,
        loads,
        size: float = 1.0,
        area_style: str = "arrows",
        arrows_per_shell: int = 9,
        show_values: bool = False,
    ) -> None:
        """Draw applied-load glyphs: flags for line loads, arrows for points.

        Args:
            loads: Load glyphs (``kind`` ``"point"`` / ``"line"`` / ``"area"``),
                as produced by
                :func:`fea_toolkit.model.load_glyphs.extract_load_glyphs`.
            size: Target glyph length in model units — the peak |value| of each
                kind is drawn at this length, so a line-load *intensity*, a
                point-load *force* and an area *pressure* (all different units)
                are each normalised to a legible size.
            area_style: How an ``"area"`` glyph is drawn — ``"arrows"`` (a grid
                of arrows over the face, the default) or ``"extrusion"`` (a
                one-sided prism along the pressure direction).
            arrows_per_shell: Number of arrows drawn over each area face when
                ``area_style == "arrows"``.
            show_values: If True, also draw each glyph's magnitude string
                (:attr:`LoadGeom.value_label`) at its anchor/peak position.
        """
        if not loads:
            return
        p = self.plotter
        import pyvista as pv

        line_peak = max(
            (max(abs(g.val_a), abs(g.val_b)) for g in loads if g.kind == "line"),
            default=0.0,
        )
        point_peak = max(
            (abs(g.magnitude) for g in loads if g.kind == "point"),
            default=0.0,
        )
        color = (0.9, 0.55, 0.1)  # amber — distinct from the red/blue force flags
        label_points: dict[str, list[np.ndarray]] = {
            "loads_nodes": [],
            "loads_frames": [],
            "loads_shells": [],
        }
        label_texts: dict[str, list[str]] = {
            "loads_nodes": [],
            "loads_frames": [],
            "loads_shells": [],
        }

        # ── Line-load flags (one filled polygon per load) ──────────────
        verts_acc: list[np.ndarray] = []
        faces_acc: list[int] = []
        vert_offset = 0
        line_scale = size / line_peak if line_peak > 0.0 else 1.0
        for g in loads:
            if g.kind != "line" or g.start is None or g.end is None:
                continue
            if g.val_a == 0.0 and g.val_b == 0.0:
                continue
            axis = np.asarray(g.end, dtype=float) - np.asarray(g.start, dtype=float)
            length = float(np.linalg.norm(axis))
            if length < 1e-12:
                continue
            ra = max(0.0, min(1.0, float(g.rdist_a)))
            rb = max(ra, min(1.0, float(g.rdist_b)))
            a = np.asarray(g.start, dtype=float) + axis * ra
            b = np.asarray(g.start, dtype=float) + axis * rb
            d = (
                np.asarray(g.direction, dtype=float)
                if g.direction is not None
                else np.array([0.0, 0.0, -1.0])
            )
            corners = _dedupe_load_vertices(
                [a, b, b + d * (g.val_b * line_scale), a + d * (g.val_a * line_scale)],
                length,
            )
            if len(corners) < 3:
                continue
            n = len(corners)
            verts_acc.append(np.vstack(corners))
            faces_acc.extend([n, *range(vert_offset, vert_offset + n)])
            vert_offset += n
            if show_values and g.value_label:
                peak = max(abs(g.val_a), abs(g.val_b))
                at_a = abs(g.val_a) >= abs(g.val_b)
                dominant = g.val_a if at_a else g.val_b
                side = 1.0 if dominant >= 0.0 else -1.0
                # Anchor the text to the flag's highest corner.  A trapezoidal
                # load's peak sits at one *end* of the span, so a label placed
                # at the midpoint would float detached above the sloped edge;
                # hugging the dominant end keeps it next to the glyph it names.
                # A uniform flag has no dominant end, so centre over its top edge.
                anchor = (a + b) / 2.0 if abs(g.val_a - g.val_b) < 1e-12 else (a if at_a else b)
                label_points["loads_frames"].append(
                    anchor + d * side * (peak * line_scale + size * _VALUE_LABEL_GAP)
                )
                label_texts["loads_frames"].append(g.value_label)

        if verts_acc:
            mesh = pv.PolyData(np.vstack(verts_acc), faces=np.asarray(faces_acc, dtype=int))
            self._add_overlay(
                p.add_mesh(mesh, color=color, opacity=0.7, lighting=False, show_scalar_bar=False),
                "loads_frames",
            )

        # ── Point-load arrows (tip at the application point) ──────────
        point_scale = size / point_peak if point_peak > 0.0 else 1.0
        node_arrows: list = []
        frame_arrows: list = []
        for g in loads:
            if g.kind != "point" or g.anchor is None or g.direction is None:
                continue
            if g.magnitude == 0.0:
                continue
            d = np.asarray(g.direction, dtype=float)
            sign = 1.0 if g.magnitude >= 0 else -1.0
            direction = d * sign
            length = abs(g.magnitude) * point_scale
            arrow = pv.Arrow(
                start=np.asarray(g.anchor, dtype=float) - direction * length,
                direction=direction,
                scale=length,
                tip_length=0.25,
                tip_radius=0.1,
                shaft_radius=0.03,
            )
            if getattr(g, "owner_kind", "") == "frame":
                frame_arrows.append(arrow)
            else:
                node_arrows.append(arrow)
            if show_values and g.value_label:
                category = (
                    "loads_frames" if getattr(g, "owner_kind", "") == "frame" else "loads_nodes"
                )
                label_points[category].append(
                    np.asarray(g.anchor, dtype=float) + direction * (size * _VALUE_LABEL_GAP)
                )
                label_texts[category].append(g.value_label)
        for category, batch in (("loads_nodes", node_arrows), ("loads_frames", frame_arrows)):
            if batch:
                merged = pv.merge(batch) if len(batch) > 1 else batch[0]
                self._add_overlay(
                    p.add_mesh(merged, color=color, lighting=False, show_scalar_bar=False),
                    category,
                )

        # ── Area-load glyphs (a grid of arrows, or a one-sided extrusion) ──
        area_peak = max(
            (abs(g.magnitude) for g in loads if g.kind == "area"),
            default=0.0,
        )
        area_scale = size / area_peak if area_peak > 0.0 else 1.0
        if area_style == "extrusion":
            area_verts: list[np.ndarray] = []
            area_faces: list[int] = []
            area_offset = 0
            for g in loads:
                if g.kind != "area" or g.vertices is None or g.direction is None:
                    continue
                if g.magnitude == 0.0:
                    continue
                points, faces = _extrude_area_flag(
                    g.vertices, g.direction, g.magnitude * area_scale
                )
                if len(points) == 0:
                    continue
                area_verts.append(points)
                area_faces.extend([c + area_offset for c in faces])
                area_offset += len(points)
                if show_values and g.value_label:
                    centroid = np.mean(np.asarray(g.vertices, dtype=float), axis=0)
                    d = np.asarray(g.direction, dtype=float)
                    sign = 1.0 if g.magnitude >= 0 else -1.0
                    label_points["loads_shells"].append(
                        centroid
                        + d * sign * (abs(g.magnitude) * area_scale + size * _VALUE_LABEL_GAP)
                    )
                    label_texts["loads_shells"].append(g.value_label)
            if area_verts:
                mesh = pv.PolyData(np.vstack(area_verts), faces=np.asarray(area_faces, dtype=int))
                self._add_overlay(
                    p.add_mesh(
                        mesh, color=color, opacity=0.7, lighting=False, show_scalar_bar=False
                    ),
                    "loads_shells",
                )
        else:
            area_points: list[np.ndarray] = []
            area_directions: list[np.ndarray] = []
            area_lengths: list[float] = []
            for g in loads:
                if g.kind != "area" or g.vertices is None or g.direction is None:
                    continue
                if g.magnitude == 0.0:
                    continue
                d = np.asarray(g.direction, dtype=float)
                sign = 1.0 if g.magnitude >= 0 else -1.0
                direction = d * sign
                length = abs(g.magnitude) * area_scale
                for pt in _points_in_polygon(g.vertices, arrows_per_shell):
                    # A glyph's tail sits on its point, so back the point off by
                    # the arrow length to keep the tip on the face.
                    area_points.append(np.asarray(pt, dtype=float) - direction * length)
                    area_directions.append(direction)
                    area_lengths.append(length)
                if show_values and g.value_label:
                    centroid = np.mean(np.asarray(g.vertices, dtype=float), axis=0)
                    label_points["loads_shells"].append(
                        centroid + direction * (size * _VALUE_LABEL_GAP)
                    )
                    label_texts["loads_shells"].append(g.value_label)
            if area_points:
                cloud = pv.PolyData(np.asarray(area_points, dtype=float))
                cloud["vectors"] = np.asarray(area_directions, dtype=float)
                cloud["lengths"] = np.asarray(area_lengths, dtype=float)
                arrows = cloud.glyph(
                    orient="vectors",
                    scale="lengths",
                    factor=1.0,
                    geom=pv.Arrow(tip_length=0.25, tip_radius=0.1, shaft_radius=0.03),
                )
                self._add_overlay(
                    p.add_mesh(arrows, color=color, lighting=False, show_scalar_bar=False),
                    "loads_shells",
                )

        if show_values:
            for category in ("loads_nodes", "loads_frames", "loads_shells"):
                self._add_point_labels(
                    label_points[category], label_texts[category], category, color=color
                )

    def render_shell_scalar_field(
        self,
        shells: list[ShellGeom],
        values: dict[str, float],
    ) -> None:
        """Draw a per-shell scalar field as a colour overlay on area elements.

        Each shell face is coloured by its value on the same diverging scale
        the force-flag diagram uses (see :func:`_flag_rgb`): positive → warm,
        negative → cool, saturated by ``|value| / max_abs``.  A shell the
        archive does not cover is left grey — the same "missing" convention the
        flag diagram's zero-skip follows.

        Args:
            shells: Shell geometries (undeformed) providing the faces to colour.
            values: ``{area_id: scalar}`` — one value per shell to colour.
        """
        # Re-drawing the shell force overlay must *replace* the previous one,
        # not stack another actor on top of it — mirror render_deformed's
        # clear-first contract for the deformed shape.
        self.clear_category("shell_forces")
        if not shells:
            return
        p = self.plotter
        import pyvista as pv

        max_abs = max((abs(value) for value in values.values()), default=0.0)

        verts = np.vstack([s.vertices for s in shells])
        faces, face_counts = _polygon_cells([s.vertices for s in shells])

        cell_colors: list[tuple[float, float, float]] = []
        for s, n_faces in zip(shells, face_counts):
            value = values.get(s.area_id)
            color = _flag_rgb(value, max_abs) if value is not None else (0.7, 0.7, 0.7)
            cell_colors.extend([color] * n_faces)

        mesh = pv.PolyData(verts, faces=faces)
        mesh.cell_data["rgb"] = np.array(cell_colors, dtype=float)
        actor = p.add_mesh(
            mesh,
            scalars="rgb",
            rgb=True,
            opacity=1.0,
            show_edges=True,
            edge_color="grey",
            lighting=False,
            show_scalar_bar=False,
        )
        self._add_overlay(actor, "shell_forces")

    # ── Scene management ─────────────────────────────────────────────

    def clear(self) -> None:
        p = self._plotter
        if p is not None:
            for actor in self._actors:
                with contextlib.suppress(Exception):
                    p.remove_actor(actor)
            if self._scalar_bar_title is not None:
                with contextlib.suppress(Exception):
                    p.remove_scalar_bar(title=self._scalar_bar_title)
        self._actors = []
        self._categories = {}
        self._scalar_bar_title = None

    def show(self) -> None:
        p = self.plotter
        p.show()

    def screenshot(self, path: str) -> None:
        p = self.plotter
        p.screenshot(path)

    def export_html(self, path: str) -> None:
        p = self.plotter
        try:
            p.export_html(path)
        except ImportError:
            logger.warning(
                "Warning: install 'nest_asyncio2' for HTML export: pip install nest_asyncio2"
            )
            raise
