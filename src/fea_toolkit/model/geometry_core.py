"""Core vector and orientation math.

Local axes, segment/interpolation helpers, polygon area, and
:class:`SpatialGrid` — the low-level primitives shared by the frame and
area-mesh helpers.  Re-exported by :mod:`fea_toolkit.model.geometry`."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, Optional, Union

import numpy as np


def get_SAP_vecxz(vec_x: Union[Sequence[float], np.ndarray], angle: float = 0.0) -> np.ndarray:
    """Generate the default ``vecxz`` (SAP2000 local 3‑axis) for OpenSees.

    Follows the CSI (SAP2000/ETABS) default frame local‑axis convention:

    * **non‑vertical** member — ``vecxz = normalize(local_x × global_Z)``: the
      local 1‑2 plane is vertical, so the local 3‑axis is horizontal;
    * **vertical** member — ``vecxz = normalize(local_x × global_X)``, which
      equals ``+global_Y`` for an upward member and ``-global_Y`` for a
      downward one: the local 2‑axis is horizontal along global +X and the
      local 3‑axis follows the right‑hand rule.

    The optional ``angle`` is the SAP2000 *coordinate angle*: it rotates the
    local 2 and 3 axes counter‑clockwise about the positive local 1‑axis (with
    ``+1`` pointing toward you), applied here by rotating ``vecxz`` about
    ``local_x``.  It applies in **both** the vertical and non‑vertical cases,
    so a vertical member still honours the requested rotation.

    Args:
        vec_x: Vector from node I to node J (the local 1‑axis).
        angle: Rotation (degrees) about the local 1‑axis from default.

    Returns:
        Unit vector in the local 1‑3 plane (``vecxz`` = the local 3‑axis),
        orthogonal to ``vec_x``.
    """
    if isinstance(vec_x, Sequence):
        vec_x = np.array(vec_x, dtype=float)
    v1 = vec_x
    length = np.linalg.norm(v1)
    if length < 1e-12:
        raise ValueError("Vector vec_x has zero length.")
    v1_norm = v1 / length

    globalY = np.array([0.0, 1.0, 0.0])
    globalZ = np.array([0.0, 0.0, 1.0])

    # Check if element is vertical (parallel to global Z)
    cos_sim = np.dot(v1_norm, globalZ)
    if abs(cos_sim) > 0.9999:
        # Default vecxz for a vertical member is ±global Y.  A *slightly*
        # leaning axis is not exactly perpendicular to that reference, so
        # project out the axial component: without this the returned vecxz is
        # not orthogonal to the member and get_local_axes()'s orthonormality
        # guard rejects an otherwise valid near-vertical member.
        v3_norm = globalY if cos_sim > 0 else -globalY
        v3_norm = v3_norm - np.dot(v3_norm, v1_norm) * v1_norm
        v3_norm = v3_norm / np.linalg.norm(v3_norm)
    else:
        # Default vecxz = cross(local_x, global_Z) normalized
        v3 = np.cross(v1_norm, globalZ)
        v3_norm = v3 / np.linalg.norm(v3)

    if angle == 0.0:
        return v3_norm
    theta = math.radians(angle)
    return rotate_about_axis(v3_norm, v1_norm, theta)


def get_local_axes(
    axis: np.ndarray, angle: float = 0.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute the full local coordinate system for a frame element.

    Given the element axis (I→J vector), returns the orthonormal
    ``(vx, vy, vz)`` triplet following the CSI (SAP2000/ETABS) default frame
    local‑axis convention:

    * ``vx`` = unit vector along the element axis (the local 1‑axis).
    * ``vz`` = ``vecxz`` (the local 3‑axis): ``normalize(vx × global_Z)`` for a
      non‑vertical member, or ``normalize(vx × global_X)`` (≡ ±global_Y) for a
      vertical member.
    * ``vy`` = ``vz × vx`` (the local 2‑axis), completing the right‑handed
      system.

    Args:
        axis: Element axis vector (I→J).  Does not need to be unit length.
        angle: Rotation (degrees) about the local 1‑axis — the SAP2000
            *coordinate angle* (counter‑clockwise about +1).  Defaults to 0.0.

    Returns:
        ``(vx, vy, vz)`` — each a **unit** ``np.ndarray`` of length 3 (all
        orthonormal to machine precision).
    """
    import numpy as np

    vx = np.asarray(axis, dtype=float)
    norm = np.linalg.norm(vx)
    if norm < 1e-12:
        raise ValueError("axis has zero length")
    vx = vx / norm

    vecxz = get_SAP_vecxz(vx, angle)
    vz = vecxz / np.linalg.norm(vecxz)
    vy = np.cross(vz, vx)
    if np.linalg.norm(vy) > 1e-12:
        vy = vy / np.linalg.norm(vy)
    else:
        # Fallback: vertical or near-vertical element
        vy = np.array([0.0, 1.0, 0.0])
        vz = np.cross(vx, vy)
        vz = vz / np.linalg.norm(vz)

    # Runtime sanity checks — all returned vectors must be unit length
    # (explicit checks, not assert, so they remain active under python -O)
    eps = 1e-10
    if abs(np.linalg.norm(vx) - 1.0) >= eps:
        raise ValueError(f"vx not unit: {np.linalg.norm(vx)}")
    if abs(np.linalg.norm(vy) - 1.0) >= eps:
        raise ValueError(f"vy not unit: {np.linalg.norm(vy)}")
    if abs(np.linalg.norm(vz) - 1.0) >= eps:
        raise ValueError(f"vz not unit: {np.linalg.norm(vz)}")
    if abs(np.dot(vx, vy)) >= eps:
        raise ValueError(f"vx·vy not zero: {np.dot(vx, vy)}")
    if abs(np.dot(vx, vz)) >= eps:
        raise ValueError(f"vx·vz not zero: {np.dot(vx, vz)}")
    if abs(np.dot(vy, vz)) >= eps:
        raise ValueError(f"vy·vz not zero: {np.dot(vy, vz)}")

    return vx, vy, vz


def rotate_about_axis(v: np.ndarray, axis: np.ndarray, theta_rad: float) -> np.ndarray:
    """Rotate a vector about an axis using Rodrigues' formula.

    Args:
        v: Vector to rotate.
        axis: Rotation axis (will be normalized).
        theta_rad: Rotation angle in radians.

    Returns:
        Rotated unit vector.
    """
    k = axis / np.linalg.norm(axis)
    v_rot = (
        v * math.cos(theta_rad)
        + np.cross(k, v) * math.sin(theta_rad)
        + k * np.dot(k, v) * (1 - math.cos(theta_rad))
    )
    return v_rot / np.linalg.norm(v_rot)


# ── Link local axes ──────────────────────────────────────────────────
# Link (connection / isolator / damper) orientation follows the same
# ``LINK LOCAL AXES ASSIGNMENTS`` grammar as the builder: reference vectors
# (``coord_dir1`` / ``coord_dir2``) take precedence, else the I→J geometry and
# the ``angle`` rotation.  Shared by the AnalysisBuilder and the visualiser so
# the drawn link and the emitted element agree on the local frame.

#: Global-axis direction tokens accepted by ``LINK LOCAL AXES ASSIGNMENTS
#: 2 - ADVANCED`` (``CoordDir1`` / ``CoordDir2``), mapped to unit vectors.
_LINK_DIRECTION_VECTORS: dict[str, np.ndarray] = {
    "+X": np.array([1.0, 0.0, 0.0]),
    "-X": np.array([-1.0, 0.0, 0.0]),
    "+Y": np.array([0.0, 1.0, 0.0]),
    "-Y": np.array([0.0, -1.0, 0.0]),
    "+Z": np.array([0.0, 0.0, 1.0]),
    "-Z": np.array([0.0, 0.0, -1.0]),
}


def link_direction_vector(token: str) -> Optional[np.ndarray]:
    """Parse an axis-aligned or arbitrary direction token into a unit vector.

    ``LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED`` writes ``CoordDir1`` /
    ``CoordDir2`` as global-axis tokens (``+X``, ``-Y``, …) or, for a general
    direction, as a coordinate triple (``(0.707, 0, 0.707)`` — comma- or
    whitespace-separated, optionally parenthesised).  Returns ``None`` for an
    empty or unparseable token.

    Args:
        token: The ``CoordDir`` string to parse.

    Returns:
        A unit ``(3,)`` vector, or ``None`` when the token is empty or invalid.
    """
    tok = (token or "").strip()
    if not tok:
        return None
    v = _LINK_DIRECTION_VECTORS.get(tok.upper())
    if v is not None:
        return v.copy()
    s = tok.strip("()[]{}")
    parts = s.replace(",", " ").split()
    if len(parts) != 3:
        return None
    try:
        vec = np.array([float(x) for x in parts], dtype=float)
    except ValueError:
        return None
    norm = np.linalg.norm(vec)
    if norm < 1e-12:
        return None
    return vec / norm


def link_orientation(link: Any, nodes: dict) -> Optional[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """The local ``(vx, vy, vz)`` axes of *link*, or ``None`` when unresolved.

    ``vx`` is the local-1 axis, ``vy`` the local-2 axis and ``vz`` the local-3
    axis.  Reference-vector axes (``coord_dir1`` / ``coord_dir2`` from
    ``LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED``) take precedence — they are the
    only way to orient a zero-length link (e.g. a vertical base isolator whose
    U1 must be vertical).  A ``coord_dir2`` that is not exactly perpendicular to
    ``coord_dir1`` is projected onto the plane normal to it before the ``angle``
    rotation is applied.  Otherwise the I→J geometry and the ``angle`` rotation
    (``1 - TYPICAL``, degrees about local 1) define the axes.

    Args:
        link: A :class:`~fea_toolkit.model.sap_data.LinkElement` (or any object
            carrying ``coord_dir1`` / ``coord_dir2`` / ``angle`` / ``node_i`` /
            ``node_j``).
        nodes: ``{node_id: Node}`` mapping, used to resolve the I→J axis when no
            reference vector is given.

    Returns:
        ``(vx, vy, vz)`` as unit vectors, or ``None`` when the orientation could
        not be resolved (a zero-length/coincident link with no reference
        vectors).
    """
    vx = link_direction_vector(getattr(link, "coord_dir1", "") or "")
    angle = float(getattr(link, "angle", 0.0) or 0.0)
    if vx is not None:
        vy = link_direction_vector(getattr(link, "coord_dir2", "") or "")
        if vy is not None:
            # coord_dir2 may not be exactly perpendicular to vx: project it onto
            # the plane normal to vx, then apply the TYPICAL ``angle`` about vx.
            proj = vy - np.dot(vy, vx) * vx
            norm = float(np.linalg.norm(proj))
            if norm < 1e-12:
                # coord_dir2 is (anti)parallel to vx — no usable local-2
                # reference; fall back to the CSI default axes.
                vx_o, vy_o, vz_o = get_local_axes(vx, angle)
                return vx_o, vy_o, vz_o
            vy2 = proj / norm
            if angle != 0.0:
                vy2 = rotate_about_axis(vy2, vx, math.radians(angle))
            vz2 = np.cross(vx, vy2)
            return vx, vy2, vz2
        vx_o, vy_o, vz_o = get_local_axes(vx, angle)
        return vx_o, vy_o, vz_o
    ni = nodes.get(getattr(link, "node_i", ""))
    nj = nodes.get(getattr(link, "node_j", ""))
    if ni is None or nj is None:
        return None
    axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z])
    if np.linalg.norm(axis) < 1e-12:
        return None
    return get_local_axes(axis, angle)


def local_to_global(
    axes: tuple[np.ndarray, np.ndarray, np.ndarray],
    vec: Union[Sequence[float], np.ndarray],
) -> np.ndarray:
    """Rotate a local (1, 2, 3) vector into global coordinates.

    The inverse of :func:`global_to_local`.  ``axes`` is the orthonormal
    ``(vx, vy, vz)`` triplet from :func:`get_local_axes`; the returned global
    vector is ``vx*vec[0] + vy*vec[1] + vz*vec[2]``.

    Args:
        axes: Orthonormal ``(vx, vy, vz)`` local axes (unit vectors).
        vec: 3-element vector expressed in the local frame.

    Returns:
        3-element ``np.ndarray`` in global coordinates.
    """
    vx, vy, vz = axes
    v = np.asarray(vec, dtype=float)
    return vx * v[0] + vy * v[1] + vz * v[2]


def global_to_local(
    axes: tuple[np.ndarray, np.ndarray, np.ndarray],
    vec: Union[Sequence[float], np.ndarray],
) -> np.ndarray:
    """Rotate a global vector into local (1, 2, 3) coordinates.

    The inverse of :func:`local_to_global`: because ``(vx, vy, vz)`` are
    orthonormal, the local components are the dot products with each axis.

    Args:
        axes: Orthonormal ``(vx, vy, vz)`` local axes (unit vectors).
        vec: 3-element vector expressed in global coordinates.

    Returns:
        3-element ``np.ndarray`` in local coordinates.
    """
    vx, vy, vz = axes
    v = np.asarray(vec, dtype=float)
    return np.array([np.dot(vx, v), np.dot(vy, v), np.dot(vz, v)])


def frame_end_offsets_global(
    axis: Union[Sequence[float], np.ndarray],
    angle: float = 0.0,
    end_i: float = 0.0,
    end_j: float = 0.0,
    off_y_i: float = 0.0,
    off_z_i: float = 0.0,
    off_y_j: float = 0.0,
    off_z_j: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute the global ``-jntOffset`` vectors for a frame's end offsets.

    Combines the longitudinal (``end_i``/``end_j``, along local 1) and lateral
    (``off_y_*``/``off_z_*``, along local 2/3) offsets of a
    :class:`~fea_toolkit.model.sap_data.FrameEndOffset` into the two global
    offset vectors consumed by OpenSees' ``geomTransf ... -jntOffset`` (which
    is specified in **global** coordinates).  The sign convention matches the
    centroid-line convention used by the Rhino exporter: the flexible member
    runs centroid-to-centroid, so the I-end offset is ``[end_i, off_y_i,
    off_z_i]`` in local coordinates and the J-end offset is ``[-end_j,
    off_y_j, off_z_j]``.

    Args:
        axis: Element axis vector (I→J, the reference line).
        angle: Rotation (degrees) about the local 1-axis (the SAP2000
            *coordinate angle*).
        end_i: Longitudinal offset at the I end (local 1).
        end_j: Longitudinal offset at the J end (local 1).
        off_y_i: Lateral offset at the I end (local 2).
        off_z_i: Lateral offset at the I end (local 3).
        off_y_j: Lateral offset at the J end (local 2).
        off_z_j: Lateral offset at the J end (local 3).

    Returns:
        ``(off_i, off_j)`` — the two 3-element global offset vectors.
    """
    axes = get_local_axes(np.asarray(axis, dtype=float), angle)
    off_i = local_to_global(axes, np.array([end_i, off_y_i, off_z_i]))
    off_j = local_to_global(axes, np.array([-end_j, off_y_j, off_z_j]))
    return off_i, off_j


def point_on_segment(
    p: Union[Sequence[float], np.ndarray],
    a: Union[Sequence[float], np.ndarray],
    b: Union[Sequence[float], np.ndarray],
    tol: float = 1e-6,
) -> bool:
    """Check if point *p* lies on the closed line segment from *a* to *b*.

    *tol* is a **perpendicular-distance** tolerance in the same length units as
    the coordinates: the distance from *p* to the segment's infinite line must
    not exceed it, and *p*'s projection must fall within the segment (allowing
    a small ``tol``-scaled overhang at the endpoints).  The tolerance is
    compared against the perpendicular distance ``‖ab × ap‖ / ‖ab‖`` — never
    against the cross-product magnitude directly — so it is a true distance and
    does **not** shrink for longer segments (a ``1e-6`` cross-product tolerance
    on a 5 m member admits only a 0.2 μm offset, which silently drops any joint
    a fraction of a millimetre off the member's axis).

    Args:
        p: Point coordinates.
        a: Start point of segment.
        b: End point of segment.
        tol: Perpendicular-distance tolerance (default ``1e-6``).

    Returns:
        True if *p* is within the segment (including endpoints).
    """
    p = np.asarray(p)
    a = np.asarray(a)
    b = np.asarray(b)
    ab = b - a
    ap = p - a
    length = float(np.linalg.norm(ab))
    if length < 1e-12:
        return bool(np.linalg.norm(ap) <= tol)

    # Perpendicular distance (length), not the cross-product magnitude (length²),
    # so the tolerance is independent of the segment length.
    dist = float(np.linalg.norm(np.cross(ab, ap))) / length
    if dist > tol:
        return False

    # Projection within the segment, allowing a small tol-scaled overhang so an
    # exactly-coincident endpoint is still accepted.
    t = float(np.dot(ap, ab)) / (length * length)
    t_tol = tol / length
    return -t_tol <= t <= 1.0 + t_tol


def compute_t_location(point, a, b) -> float:
    """Return parametric location t (0..1) of point on line segment a-b."""
    a = np.asarray(a)
    b = np.asarray(b)
    p = np.asarray(point)
    ab = b - a
    length = np.linalg.norm(ab)
    if length < 1e-12:
        return 0.0
    ap = p - a
    t = np.dot(ap, ab) / (length * length)
    return float(np.clip(t, 0.0, 1.0))


def interp(
    x: float, x1: float, x2: float, y1: Optional[float], y2: Optional[float]
) -> Optional[float]:
    """Returns an interpolated y-value for a line
    between two points (x1, y1) and (x2, y2)
    for a given x-value - i.e. linear interpolation
    along a line.

    Args:
        x (float): point at which interpolation is to occur
        x1 (float): start value of x
        x2 (float): end value of x
        y1 (float): start value of y
        y2 (float): end value of y

    Returns:
        float: interpolated y-value for a line at point x

    Example:
        >>> interp(1.5, 0.7, 1.9, 1.4, 2.3)
        2.0
        >>> round(interp(2.3, 0.7, 1.9, 1.4, 2.3), 6)
        2.6
        >>> interp(-0.1, 0.7, 1.9, 1.4, 2.3)
        0.8
    """
    if y1 is None or y2 is None:
        return None
    elif x1 == x2:
        return 0.5 * (y1 + y2)
    else:
        return y1 + (x - x1) / (x2 - x1) * (y2 - y1)


def list_interp(
    val: float,
    list_1: list[float],
    list_2: list[float],
    extend: bool = False,
    extrapolate: bool = False,
) -> float | None:
    """Returns interpolated values from list_2 based
    on values related to list_1, returning zero if
    `extend` is False and the values are outside the
    range of list_1 or returning the bookends
    if the provided values are outside the range of
    list_1 and if `extrapolate` is False. If any of
    the values are None, it will return `None`.

    Args:
        val (float): the lookup value
        list_1 (list[float]): the lookup list
        list_2 (list[float]): is the result list with values corresponding
                to those on list_1
        extrapolate (bool, optional): the option to extrapolate linearly
            outside the limits of list_1. Defaults to False.

    Returns:
        float: Linearly interpolated function

    Examples:
        >>> list_interp(0.5, [0.2, 0.8, 1.1], [1.1, 1.35, 1.4])
        1.225
        >>> list_interp(0.08, [0.2, 0.8], [1.1, 1.35], True, True)
        1.05
        >>> list_interp(0.08, [0.2, 0.8], [1.1, 1.35], True, False)
        1.1
    """
    i_list = [i for i, n in enumerate(list_1) if n == val]
    if i_list:
        # if lookup value matches a value in list_1
        return list_2[i_list[0]]
    elif val <= list_1[0]:
        # if lookup value is lower than all in list_1
        if not extend:
            # err_msg = f'Value ({val}) is outside range ({list_1[0]} to {list_1[-1]})'
            # raise ValueError(err_msg)
            return 0
        elif extrapolate:
            vals = list_1[:2] + list_2[:2]
            return interp(val, *vals)
        else:
            return list_2[0]
    elif val >= list_1[-1]:
        # if lookup value is higher than all in list_1
        if not extend:
            # err_msg = f'Value ({val}) is outside data range ({list_1[0]} to {list_1[-1]})'
            # raise ValueError(err_msg)
            return 0
        elif extrapolate:
            vals = list_1[-2:] + list_2[-2:]
            return interp(val, *vals)
        else:
            return list_2[-1]
    else:
        # carry out interpolation
        index_list = [
            i for i, (x1, x2) in enumerate(zip(list_1[:-1], list_1[1:])) if val >= x1 and val <= x2
        ]
        if len(index_list) == 1:
            j = index_list[0]
            vals = (list_1[j], list_1[j + 1], list_2[j], list_2[j + 1])
            if any(v is None for v in vals):
                return None
            else:
                return interp(val, *vals)
        else:
            return None


def polygon_area_3d(pts):
    """Compute the 3D area of a polygon via cross-product summation.

    Uses the vector-area formula :math:`\\mathbf{A} = \\frac12 \\sum \\mathbf{r}_i \\times \\mathbf{r}_{i+1}`
    which works for any orientation (horizontal, vertical, or inclined).

    Args:
        pts: Polygon vertices in order (at least 3), as a list of
            ``(x, y, z)`` arrays or tuples.

    Returns:
        Polygon area (always >= 0).  Returns 0.0 if fewer than 3 vertices.
    """
    if len(pts) < 3:
        return 0.0
    area_vec = np.zeros(3)
    for k in range(len(pts)):
        i1, i2 = k, (k + 1) % len(pts)
        area_vec += np.cross(np.asarray(pts[i1]), np.asarray(pts[i2]))
    return 0.5 * float(np.linalg.norm(area_vec))


# ── Area local axes and area-load direction resolution ──────────────────

# Global direction unit vectors for area uniform loads.  ``"Gravity"`` is the
# downward vertical.  The local 1/2/3 axes depend on the face geometry, so they
# are resolved by :func:`area_load_direction` rather than this table.
_AREA_GLOBAL_DIR = {
    "Gravity": np.array([0.0, 0.0, -1.0]),
    "X": np.array([1.0, 0.0, 0.0]),
    "Y": np.array([0.0, 1.0, 0.0]),
    "Z": np.array([0.0, 0.0, 1.0]),
}


def polygon_unit_normal(vertices) -> Optional[np.ndarray]:
    """Unit normal of a 3D polygon, or ``None`` when degenerate.

    Uses Newell's method so a slightly non-planar face still resolves to a
    stable normal rather than depending only on its first three corners.

    Args:
        vertices: Polygon vertices in order (at least 3), as a list of
            ``(x, y, z)`` tuples/arrays or an ``(N, 3)`` array.

    Returns:
        Unit normal ``(3,)`` array, or ``None`` for fewer than 3 vertices or a
        zero-area (degenerate) polygon.
    """
    pts = np.asarray(vertices, dtype=float)
    if pts.ndim != 2 or pts.shape[0] < 3 or pts.shape[1] < 3:
        return None
    normal = np.zeros(3, dtype=float)
    for i in range(len(pts)):
        a = pts[i]
        b = pts[(i + 1) % len(pts)]
        normal[0] += (a[1] - b[1]) * (a[2] + b[2])
        normal[1] += (a[2] - b[2]) * (a[0] + b[0])
        normal[2] += (a[0] - b[0]) * (a[1] + b[1])
    length = float(np.linalg.norm(normal))
    if not math.isfinite(length) or length < 1e-12:
        return None
    return normal / length


def area_local_axes(vertices) -> Optional[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Orthonormal area local axes ``(l1, l2, l3)`` for a polygon face.

    Follows the CSI (SAP2000/ETABS) default area local-axis convention:

    * ``l3`` is the unit normal (right-hand rule from the vertex order);
    * ``l2`` is the projection of global +Z onto the face plane (the
      "vertical" reference), falling back to global +Y for (near-)horizontal
      faces where +Z is the face normal itself;
    * ``l1`` = ``l2 × l3`` completes the right-handed frame, and is horizontal
      for any inclined face.

    Args:
        vertices: Polygon vertices in order (at least 3), as a list of
            ``(x, y, z)`` tuples/arrays or an ``(N, 3)`` array.

    Returns:
        ``(l1, l2, l3)`` unit vectors, or ``None`` when the face is degenerate.
    """
    l3 = polygon_unit_normal(vertices)
    if l3 is None:
        return None
    global_z = np.array([0.0, 0.0, 1.0])
    l2 = global_z - np.dot(global_z, l3) * l3
    norm = float(np.linalg.norm(l2))
    # Horizontal face: global +Z is the face normal, so use +Y as local 2
    # (also for downward-facing faces, whose normal is -Z).
    l2 = np.array([0.0, 1.0, 0.0]) if norm <= 1e-12 else l2 / norm
    l1 = np.cross(l2, l3)
    return l1, l2, l3


def area_load_direction(direction, vertices) -> Optional[np.ndarray]:
    """Resolve an area uniform load direction to a global unit vector.

    Handles the global axes (``"Gravity"``/``"X"``/``"Y"``/``"Z"``) and the
    area-local axes (``"1"``/``"2"``/``"3"`` or ``"Local1"``/``"Local2"``/
    ``"Local3"``, where 3 is the face normal).  A leading ``-`` negates the
    axis.  Anything else — or a degenerate face — returns ``None`` so callers
    can skip the load instead of silently substituting gravity.

    Args:
        direction: Load direction token (global or area-local).
        vertices: Polygon vertices of the loaded face (at least 3), as a list
            of ``(x, y, z)`` tuples/arrays or an ``(N, 3)`` array.

    Returns:
        Global unit vector ``(3,)``, or ``None`` when unresolvable.
    """
    key = str(direction or "").strip()
    negate = key.startswith("-")
    if negate:
        key = key[1:]
    if key in _AREA_GLOBAL_DIR:
        vec = _AREA_GLOBAL_DIR[key].copy()
        return -vec if negate else vec
    if key in ("1", "Local1", "2", "Local2", "3", "Local3"):
        axes = area_local_axes(vertices)
        if axes is None:
            return None
        l1, l2, l3 = axes
        vec = {
            "1": l1,
            "Local1": l1,
            "2": l2,
            "Local2": l2,
            "3": l3,
            "Local3": l3,
        }[key]
        return -vec if negate else vec
    return None


def _segment_intersection_3d(a, b, c, d, tol=1e-6):
    """Find intersection point of line segments AB and CD in 3D.

    Returns (intersect_point, s, t) or (None, None, None) if no intersection.
    s = parametric position along AB (0=a, 1=b)
    t = parametric position along CD (0=c, 1=d)
    """
    ab = b - a
    cd = d - c
    ac = c - a

    # Evaluate all three coordinate-pair projections and choose the one
    # with the largest absolute determinant for best numerical stability.
    best = None  # (det, i, j)
    for i, j in [(0, 1), (0, 2), (1, 2)]:
        det = ab[i] * (-cd[j]) - ab[j] * (-cd[i])
        if abs(det) > tol and (best is None or abs(det) > abs(best[0])):
            best = (det, i, j)
    if best is None:
        return None, None, None
    det, i, j = best
    s = (ac[i] * (-cd[j]) - ac[j] * (-cd[i])) / det
    t = (ab[i] * ac[j] - ab[j] * ac[i]) / det
    k = 3 - i - j
    residual = (a[k] + s * ab[k]) - (c[k] + t * cd[k])
    if abs(residual) > tol * max(1.0, abs(a[k]), abs(b[k]), abs(c[k]), abs(d[k])):
        return None, None, None
    if -tol <= s <= 1 + tol and -tol <= t <= 1 + tol:
        p = a + s * ab
        return p, s, t
    return None, None, None


class SpatialGrid:
    """Simple 3D uniform grid for spatial indexing of points.

    Partitions 3D space into cubic cells of size *cell_size*.
    Points are mapped to cells via :meth:`add_point`; later,
    :meth:`points_in_bbox` returns only points in cells that
    overlap the query bounding box.  This provides a fast
    broad-phase pre-filter for proximity and point-on-segment
    tests.

    The class has **no external dependencies** (pure Python +
    ``math``) and is used in three places:

    * ``split_elements_at_joints`` — find joints on frame segments
    * ``split_elements`` (AtFrames) — find frame-frame intersections
    * ``_split_frames_at_shell_subdiv`` — find shell mesh nodes
      on frame segments

    Args:
        cell_size: Side length of each cubic cell (default 1.0).  Should
            be roughly the same order of magnitude as typical node spacing
            or query extent.  Auto-sized to about 1 percent of model
            extent in most callers.
    """

    def __init__(self, cell_size: float = 1.0):
        self.cell_size = cell_size
        self.grid: dict[tuple[int, int, int], list[tuple[Any, tuple[float, float, float]]]] = (
            defaultdict(list)
        )

    def _cell(self, x: float, y: float, z: float) -> tuple[int, int, int]:
        """Return the (i, j, k) cell index for a given coordinate."""
        return (
            int(math.floor(x / self.cell_size)),
            int(math.floor(y / self.cell_size)),
            int(math.floor(z / self.cell_size)),
        )

    def add_point(self, point_id: Any, coords: tuple[float, float, float]) -> None:
        """Store *point_id* at *coords* in the grid.

        Args:
            point_id: Identifier for the point (e.g. node ID string).
            coords: ``(x, y, z)`` coordinate.
        """
        self.grid[self._cell(*coords)].append((point_id, coords))

    def points_in_bbox(
        self, mins: tuple[float, float, float], maxs: tuple[float, float, float]
    ) -> list[tuple[Any, tuple[float, float, float]]]:
        """Return all points whose cell overlaps the axis-aligned bounding box.

        Args:
            mins: ``(x_min, y_min, z_min)`` of the query box.
            maxs: ``(x_max, y_max, z_max)`` of the query box.

        Returns:
            List of ``(point_id, (x, y, z))`` for points in cells that
            intersect the bounding box.  The caller should filter further
            (e.g. with point-on-segment) since the grid only provides
            cell-level precision.
        """
        min_cell = self._cell(mins[0], mins[1], mins[2])
        max_cell = self._cell(maxs[0], maxs[1], maxs[2])
        result = []
        for i in range(min_cell[0], max_cell[0] + 1):
            for j in range(min_cell[1], max_cell[1] + 1):
                for k in range(min_cell[2], max_cell[2] + 1):
                    cell = self.grid.get((i, j, k))
                    if cell:
                        result.extend(cell)
        return result
