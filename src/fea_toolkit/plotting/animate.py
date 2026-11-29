"""Offline animation export — mode-shape GIFs.

Promoted from ``examples/linear_workflow.py`` so a teaching script or any
other entry point can write a mode-shape animation to a GIF without
re-implementing the render loop (.clinerules anti-pattern 14 — reusable logic
lives in the package, not in ``examples/``).

The writer renders PyVista frames **off-screen** and stitches them with
``imageio`` (the ``[report]`` extra), so it needs neither a display nor a GUI.
On Linux, ``off_screen=True`` does not remove the need for a working off-screen
rendering backend: an X-only VTK build still requires a virtual display (e.g.
``xvfb-run``) when ``DISPLAY`` is unavailable.
Both heavy imports are function-local, matching the subpackage's lazy-import
convention: importing this module does not load PyVista, ``imageio``, OpenSees
or Qt.
"""

from pathlib import Path
from typing import Any

import numpy as np

from .viz_common import _set_isometric_view
from .viz_model import _build_deformed_mesh

__all__ = ["save_mode_gif"]


def _collect_mode_geometry(builder: Any, mode_shapes: dict, mode_idx: int) -> tuple[list, list]:
    """Extract ``(segments, shell_quads)`` from *builder* for one mode.

    Frames and shell quads are gathered exactly as the interactive
    :func:`~fea_toolkit.plotting.plot_mode_animation` gathers them, so a GIF
    shows the same geometry the viewer does.  Inactive elements are skipped.

    Args:
        builder: An ``AnalysisBuilder`` whose ``mesh_model`` provides the frozen
            topology.
        mode_shapes: ``{mode_index: {node_tag: (dx, dy, dz)}}``.
        mode_idx: Zero-based mode index to collect.

    Returns:
        ``(segments, shell_quads)`` — ``segments`` is a list of
        ``(p1, p2, d1, d2)`` endpoint/displacement tuples; ``shell_quads`` is a
        list of ``[p1, p2, p3, p4, d1, d2, d3, d4]`` corner/displacement lists.
    """
    disp = mode_shapes[mode_idx]

    shell_quads: list = []
    for area in builder.mesh_model.area_elements.values():
        if getattr(area, "inactive", False):
            continue
        if len(area.node_ids) < 3:
            continue
        pts: list = []
        ds: list = []
        for nid in area.node_ids[:4]:  # at most 4 for a quad
            node = builder.mesh_model.nodes.get(nid)
            if node is None:
                break
            pts.append(np.array([node.x, node.y, node.z]))
            ds.append(np.array(disp.get(node.node_tag, (0, 0, 0))))
        if len(pts) == 4:
            shell_quads.append(pts + ds)

    segments: list = []
    for elem in builder.mesh_model.frame_elements.values():
        if getattr(elem, "inactive", False):
            continue
        ni = builder.mesh_model.nodes.get(elem.node_i)
        nj = builder.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        segments.append(
            (
                np.array([ni.x, ni.y, ni.z]),
                np.array([nj.x, nj.y, nj.z]),
                np.array(disp.get(ni.node_tag, (0, 0, 0))),
                np.array(disp.get(nj.node_tag, (0, 0, 0))),
            )
        )
    return segments, shell_quads


def _write_mode_gif(
    segments: list,
    shell_quads: list,
    *,
    scale: float,
    title: str,
    gif_path: Path,
    n_frames: int = 60,
    fps: int = 15,
) -> Path:
    """Render *segments*/*shell_quads* oscillating through one cycle to a GIF.

    Shared by :func:`save_mode_gif` (builder-sourced geometry) and any caller
    that has already extracted its own geometry (e.g. a results-cache replay),
    so the render loop has one spelling.

    Args:
        segments: ``(p1, p2, d1, d2)`` endpoint/displacement tuples.
        shell_quads: ``[p1, p2, p3, p4, d1, d2, d3, d4]`` corner/displacement
            lists.
        scale: Displacement magnification applied to the eigenvector.
        title: Text drawn at the top edge (e.g. ``"Mode 1  T = 0.4123 s"``).
        gif_path: Output file (``.gif``).
        n_frames: Frames per full sine cycle.
        fps: Frame rate used for the GIF's per-frame duration.

    Returns:
        The written ``gif_path``.

    Raises:
        RuntimeError: If ``imageio`` is not installed (the ``[report]`` extra).
        ValueError: If there are no active drawable elements (``segments`` and
            ``shell_quads`` are both empty).
    """
    import math as _math

    try:
        import imageio
    except ImportError as exc:
        raise RuntimeError(
            "imageio is required for GIF export — install with: pip install 'fea_toolkit[report]'"
        ) from exc
    import pyvista as pv

    if not segments and not shell_quads:
        raise ValueError(
            f"Cannot write {gif_path}: the mode has no active drawable elements "
            "(no frame segments and no shell quads)."
        )

    # Pre-compute the fixed per-segment point count and the fixed quad/triangle
    # face layout, so the mesh point count is invariant across frames (only the
    # displaced positions change).  A frame is a straight two-point line, so two
    # points per segment is exact and independent of model units.
    seg_npoints = [2] * len(segments)
    shell_tris = [([3, 0, 1, 2], [3, 0, 2, 3]) for _ in shell_quads]
    shell_sec_idxs = [0] * len(shell_quads)  # uniform — no section colouring

    def _deformed(amp: float):
        return _build_deformed_mesh(
            segments, seg_npoints, shell_quads, shell_tris, shell_sec_idxs, scale, amp
        )

    # A DocumentTheme instance (not the global theme) keeps the caller's
    # PyVista defaults untouched while the GIF renders with document styling.
    plotter = pv.Plotter(off_screen=True, window_size=[1200, 800], theme=pv.themes.DocumentTheme())
    try:
        # Undeformed shells (light grey, translucent).
        if shell_quads:
            _, undeformed_shells = _deformed(0.0)
            if undeformed_shells is not None and undeformed_shells.n_points:
                plotter.add_mesh(
                    undeformed_shells, color="lightgrey", opacity=0.3, show_edges=True, line_width=1
                )

        # Undeformed frames (grey lines) — two endpoints per segment.
        for p1, p2, _, _ in segments:
            plotter.add_mesh(
                pv.lines_from_points(np.linspace(p1, p2, 2)),
                color="#999999",
                line_width=1,
                opacity=0.5,
            )

        # Deformed shell (red, translucent).
        shell_mesh = pv.PolyData()
        if shell_quads:
            _, shell_mesh = _deformed(0.0)
            if shell_mesh.n_points:
                plotter.add_mesh(
                    shell_mesh, color="#c44e52", opacity=0.5, show_edges=True, line_width=1
                )

        # Deformed frames (red lines).
        frame_mesh, _ = _deformed(0.0)
        if frame_mesh.n_points:
            plotter.add_mesh(frame_mesh, color="#c44e52", line_width=2)

        plotter.add_text(title, position="upper_edge", font_size=16)
        plotter.show_grid()
        _set_isometric_view(plotter)
        plotter.render()

        with imageio.get_writer(gif_path, mode="I", duration=1000 / fps, loop=0) as writer:
            for i in range(n_frames):
                amp = _math.sin(2.0 * _math.pi * i / n_frames)
                nfm, nsm = _deformed(amp)
                if nfm is not None and nfm.n_points:
                    frame_mesh.points = nfm.points
                if shell_quads and nsm is not None and nsm.n_points:
                    shell_mesh.points = nsm.points
                plotter.render()
                writer.append_data(plotter.screenshot(return_img=True))
    finally:
        plotter.close()
    print(f"  Saved {gif_path}")
    return gif_path


def save_mode_gif(
    builder: Any,
    mode_shapes: dict,
    mode_idx: int,
    periods: list,
    scale: float,
    out_dir: Any,
) -> Path:
    """Write one mode's oscillating animation to a GIF file.

    Collects the mode's geometry from *builder* and writes
    ``mode_<mode_idx + 1>.gif`` into *out_dir* (created if missing).  This is
    the offline counterpart to the interactive
    :func:`~fea_toolkit.plotting.plot_mode_animation` — the same geometry and
    scale, rendered off-screen so it can run headless.

    Args:
        builder: An ``AnalysisBuilder`` whose ``mesh_model`` provides the frozen
            topology.
        mode_shapes: ``{mode_index: {node_tag: (dx, dy, dz)}}``.
        mode_idx: Zero-based mode index to render.
        periods: Modal periods, for the title; an out-of-range index just omits
            the ``T = …`` suffix.
        scale: Displacement magnification factor.
        out_dir: Output directory (path-like); created if absent.

    Returns:
        The written ``.gif`` path.

    Raises:
        RuntimeError: If ``imageio`` is not installed (the ``[report]`` extra).
        ValueError: If the mode has no active drawable elements.
    """
    segments, shell_quads = _collect_mode_geometry(builder, mode_shapes, mode_idx)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    period_str = f"T = {periods[mode_idx]:.4f} s" if mode_idx < len(periods) else ""
    return _write_mode_gif(
        segments,
        shell_quads,
        scale=scale,
        title=f"Mode {mode_idx + 1}  {period_str}",
        gif_path=out / f"mode_{mode_idx + 1}.gif",
    )
