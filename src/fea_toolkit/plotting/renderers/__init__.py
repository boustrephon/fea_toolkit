"""Render backend for ModelViewer.

Each backend implements :class:`RenderBackend` — the abstract interface
that :class:`~fea_toolkit.plotting.viewer.ModelViewer` delegates to.

Available backends
------------------
* ``pyvista`` — interactive 3D via PyVista (macOS, Windows, Linux).
  (Rhino support is planned but not yet implemented.)
"""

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

__all__ = [
    "AnnotationDef",
    "FrameGeom",
    "HighlightDef",
    "JointGeom",
    "LinkGeom",
    "NodeGeom",
    "RenderBackend",
    "RestraintGeom",
    "ShellGeom",
    "SpringGeom",
    "polygon_face_count",
]
