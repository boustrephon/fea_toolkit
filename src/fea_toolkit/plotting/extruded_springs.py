"""Vectorised spring support glyphs (no PyVista import).

Builds the decoration mesh for soil/foundation support springs — either a coiled
spring glyph or an oriented box — sized from each spring's directional
stiffnesses (already resolved into half-extents on the ``SpringGeom``).  Kept
free of PyVista so the geometry can be unit-tested and reused by any backend.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

__all__ = ["SpringMesh", "build_spring_mesh", "dominant_spring_axis"]

#: Coil turns and segments-per-turn for a spring glyph.
_COIL_TURNS = 6
_COIL_SEGMENTS = 24

#: Coil geometry, as fractions of the spring's characteristic half-extent (the
#: coil is deliberately smaller than the box glyph so it reads as a support, not
#: a member).
_COIL_HALF_LENGTH_FRACTION = 0.5
_COIL_RADIUS_FRACTION = 0.35


@dataclass
class SpringMesh:
    """The combined spring glyph mesh.

    ``"coil"`` style: ``points`` + ``lines`` hold one polyline per spring
    (``faces``/``face_colors`` empty).  ``"box"`` style: ``points`` + ``faces``
    hold the cuboid faces (``lines`` empty).  ``line_colors`` / ``face_colors``
    carry one RGB row per cell.
    """

    points: np.ndarray
    faces: np.ndarray
    lines: np.ndarray
    face_colors: np.ndarray
    line_colors: np.ndarray


def dominant_spring_axis(stiffness: tuple[float, ...]) -> np.ndarray:
    """The dominant translational axis from ``[UX, UY, UZ]`` (tie → Z, then X).

    A primarily-vertical spring (largest ``UZ``) orients its coil vertically; a
    horizontal spring orients it along X (or Y).  This is the same
    "largest-stiffness direction" rule the link box sizing uses.
    """
    ux = abs(float(stiffness[0])) if len(stiffness) > 0 else 0.0
    uy = abs(float(stiffness[1])) if len(stiffness) > 1 else 0.0
    uz = abs(float(stiffness[2])) if len(stiffness) > 2 else 0.0
    if uz >= ux and uz >= uy:
        return np.array([0.0, 0.0, 1.0])
    if ux >= uy:
        return np.array([1.0, 0.0, 0.0])
    return np.array([0.0, 1.0, 0.0])


def _perp_axes(d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two orthonormal vectors perpendicular to unit vector ``d``."""
    ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(d, ref)
    u = u / np.linalg.norm(u)
    v = np.cross(d, u)
    return u, v


def _coil_polyline(center, d, half_length, radius) -> np.ndarray:
    """Helix polyline centred on ``center``, along unit vector ``d``."""
    u, v = _perp_axes(d)
    c = np.asarray(center, dtype=float)
    steps = _COIL_TURNS * _COIL_SEGMENTS
    ts = np.linspace(0.0, 1.0, steps + 1)
    axial = (2.0 * half_length) * (ts - 0.5)
    ang = 2.0 * np.pi * _COIL_TURNS * ts
    return (
        c[None, :]
        + d[None, :] * axial[:, None]
        + u[None, :] * (radius * np.cos(ang))[:, None]
        + v[None, :] * (radius * np.sin(ang))[:, None]
    )


def _box_faces(center, hx, hy, hz) -> tuple[np.ndarray, np.ndarray]:
    """Eight cuboid corners plus six quad faces (local vertex indices)."""
    c = np.asarray(center, dtype=float)
    pts = (
        np.array(
            [
                [-hx, -hy, -hz],
                [hx, -hy, -hz],
                [hx, hy, -hz],
                [-hx, hy, -hz],
                [-hx, -hy, hz],
                [hx, -hy, hz],
                [hx, hy, hz],
                [-hx, hy, hz],
            ],
            dtype=float,
        )
        + c
    )
    faces = [
        [0, 1, 2, 3],  # -z
        [4, 7, 6, 5],  # +z
        [0, 4, 5, 1],  # -y
        [2, 6, 7, 3],  # +y
        [0, 3, 7, 4],  # -x
        [1, 5, 6, 2],  # +x
    ]
    return pts, np.array(faces, dtype=np.int64)


def build_spring_mesh(
    springs: list[Any],
    style: str,
    color: tuple[float, float, float],
) -> SpringMesh:
    """Build the combined spring glyph mesh for *springs*.

    Args:
        springs: Spring geometries (each exposes ``position``, ``axial_half``,
            ``depth_half``, ``breadth_half`` and ``stiffness``).
        style: ``"coil"`` (a helix per spring) or ``"box"`` (a cuboid per spring).
        color: ``(r, g, b)`` in 0..1, applied to every cell.

    Returns:
        A :class:`SpringMesh` whose ``faces``/``lines`` use the flat VTK cell
        format (``[n, i0, i1, …]``), matching the frame-extrusion meshes.
    """
    rgb = np.asarray(color, dtype=float)
    if style == "box":
        points_parts: list[np.ndarray] = []
        faces_flat: list[int] = []
        offset = 0
        for s in springs:
            hx = float(getattr(s, "axial_half", 0.0) or 0.0)
            hy = float(getattr(s, "depth_half", 0.0) or 0.0)
            hz = float(getattr(s, "breadth_half", 0.0) or 0.0)
            if hx <= 0.0 and hy <= 0.0 and hz <= 0.0:
                continue
            pts, faces = _box_faces(s.position, hx, hy, hz)
            points_parts.append(pts)
            for face in faces:
                faces_flat.append(len(face))
                faces_flat.extend(int(i) + offset for i in face)
            offset += len(pts)
        if not points_parts:
            return SpringMesh(
                np.zeros((0, 3)),
                np.zeros(0, np.int64),
                np.zeros(0, np.int64),
                np.zeros((0, 3)),
                np.zeros((0, 3)),
            )
        points = np.concatenate(points_parts, axis=0)
        faces = np.array(faces_flat, dtype=np.int64)
        return SpringMesh(
            points,
            faces,
            np.zeros(0, np.int64),
            np.tile(rgb, (len(faces_flat) // 5, 1)),
            np.zeros((0, 3)),
        )

    # coil style
    points_parts = []
    lines_flat: list[int] = []
    n_lines = 0
    offset = 0
    for s in springs:
        hx = float(getattr(s, "axial_half", 0.0) or 0.0)
        hy = float(getattr(s, "depth_half", 0.0) or 0.0)
        hz = float(getattr(s, "breadth_half", 0.0) or 0.0)
        size = max(hx, hy, hz)
        if size <= 0.0:
            continue
        d = dominant_spring_axis(getattr(s, "stiffness", ()))
        norm = float(np.linalg.norm(d))
        d = np.array([0.0, 0.0, 1.0]) if norm < 1e-12 else d / norm
        half_length = size * _COIL_HALF_LENGTH_FRACTION
        radius = size * _COIL_RADIUS_FRACTION
        poly = _coil_polyline(s.position, d, half_length, radius)
        n = len(poly)
        points_parts.append(poly)
        lines_flat.append(n)
        lines_flat.extend(range(offset, offset + n))
        offset += n
        n_lines += 1
    if not points_parts:
        return SpringMesh(
            np.zeros((0, 3)),
            np.zeros(0, np.int64),
            np.zeros(0, np.int64),
            np.zeros((0, 3)),
            np.zeros((0, 3)),
        )
    points = np.concatenate(points_parts, axis=0)
    lines = np.array(lines_flat, dtype=np.int64)
    return SpringMesh(
        points,
        np.zeros(0, np.int64),
        lines,
        np.zeros((0, 3)),
        np.tile(rgb, (n_lines, 1)),
    )
