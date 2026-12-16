"""Display dimensions for link (connection / isolator) elements — pure, no backend.

Mirrors :mod:`fea_toolkit.model.section_display`: a frame section with only
derived properties (``A`` / ``I33`` / ``I22``) is drawn as a representative
rectangle whose two transverse dimensions come from the two inertias.  A link
has no geometric cross-section, so its box is *sized from stiffness* instead:
the two transverse translational stiffnesses (``ke[U2]`` / ``ke[U3]``) play the
role I33 / I22 do for a frame — **depth on local-2 (major), breadth on local-3
(minor)** — while the axial stiffness (``ke[U1]``) sets the local-1 extent of a
zero-length link's box.  Stiffnesses span many decades and cannot be inverted
geometrically, so each direction is compressed with ``log1p`` before the
relative and absolute floors are applied.  A length link's box is additionally
capped at :data:`LINK_LENGTH_FRACTION` of the link's own span, so the size
tracks the element rather than the whole model.

Everything here is pure geometry (no OpenSees, no Qt, no backend), so the
PyVista viewer and the GUI selection cue share one spelling, and it is
unit-tested on its own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Optional

__all__ = [
    "LINK_LENGTH_FRACTION",
    "LINK_MIN_ABS",
    "LINK_MIN_FRACTION",
    "LINK_SIZE_FRACTION",
    "RELATIVE_FLOOR",
    "RIGID_TIE_FRACTION",
    "LinkDisplayBox",
    "link_display_box",
    "link_is_rigid",
    "max_link_rotational_stiffness",
    "max_link_translational_stiffness",
    "spring_display_box",
]

#: The largest link half-extent draws at this fraction of the model diagonal —
#: the same self-scaling precedent as the viewer's restraint glyphs.
LINK_SIZE_FRACTION = 0.04

#: Absolute floor on a link box's per-direction half-extent, as a fraction of
#: the model diagonal — a tiny model still shows its links.
LINK_MIN_FRACTION = 0.005

#: Backstop half-extent (model units) when the model diagonal is zero/unknown.
LINK_MIN_ABS = 0.02

#: Upper cap on a *length* link's per-direction half-extent, as a fraction of
#: the link's own span.  The model-diagonal self-scaling
#: (:data:`LINK_SIZE_FRACTION`) would otherwise grow every link in step with the
#: whole building, so a very tall model (e.g. a 725 m spire) would draw a 20 mm
#: rod as a tens-of-metres box.  This cap anchors the box to the *element*
#: instead: a length link never draws larger than this fraction of its own
#: length (its full cross-section is twice this half-extent).  Zero-length
#: links have no span and keep the model-diagonal behaviour.
LINK_LENGTH_FRACTION = 0.05

#: Relative floor: every direction is at least this fraction of the largest
#: transverse direction's compressed feature, so a near-zero stiffness still
#: shows a visible side rather than collapsing to a sliver.
RELATIVE_FLOOR = 0.25

#: A fully-rigid link (all six DOFs ``Fixed``) has no stiffness magnitude to
#: scale a box by, so it is drawn as a thin "rigid tie" of this half-extent
#: (fraction of the model diagonal) instead of a stiffness box.
RIGID_TIE_FRACTION = 0.01


@dataclass(frozen=True)
class LinkDisplayBox:
    """Display box for a link, in model length units, half-extents in local axes.

    Attributes:
        axial_half: local-1 half-extent — used by a zero-length link's box
            (for a length link the member length is the geometry, so this is
            ignored).
        depth_half: local-2 (major) half-extent, from ``ke[U2]``.
        breadth_half: local-3 (minor) half-extent, from ``ke[U3]``.
        source: How the dimensions were derived — ``"stiffness"`` or
            ``"minimal"`` (a degenerate link with no translational stiffness).
    """

    axial_half: float
    depth_half: float
    breadth_half: float
    source: str = "stiffness"


def link_is_rigid(prop: Optional[Any]) -> bool:
    """Whether *prop* is a fully-rigid link (all six DOFs ``Fixed``).

    A rigid link is a kinematic tie, not a stiffness-scaled element, so the
    viewer draws it as a thin rod rather than a stiffness box.
    """
    fixed = getattr(prop, "fixed", None) or []
    return len(fixed) >= 6 and all(bool(f) for f in fixed[:6])


def max_link_translational_stiffness(properties: Optional[dict]) -> float:
    """Largest translational effective stiffness (U1/U2/U3) across all properties.

    The display reference ``k_ref``: ``log1p(k / k_ref)`` then spans ``0 … ln 2``
    over the model's links, so the stiffest direction maps to a known value no
    matter the unit system.

    Args:
        properties: ``{name: LinkProperty}`` (or ``None``).

    Returns:
        The largest ``ke[U1..U3]`` value, or ``0.0`` when there are none.
    """
    best = 0.0
    for prop in (properties or {}).values():
        ke = getattr(prop, "ke", None) or []
        for i in range(min(3, len(ke))):
            k = float(ke[i] or 0.0)
            best = max(best, k)
    return best


def max_link_rotational_stiffness(properties: Optional[dict]) -> float:
    """Largest rotational effective stiffness (R1/R2/R3) across all properties.

    The flexural counterpart to :func:`max_link_translational_stiffness`: a
    rotational spring stiffness carries moment-per-rotation (``F·L``) units,
    so it cannot be merged with the translational scale (``F/L``) when sizing
    a beam's flexural rigidity (``E·I``, ``F·L²``).

    Args:
        properties: ``{name: LinkProperty}`` (or ``None``).

    Returns:
        The largest ``ke[R1..R3]`` value, or ``0.0`` when there are none.
    """
    best = 0.0
    for prop in (properties or {}).values():
        ke = getattr(prop, "ke", None) or []
        for i in range(3, len(ke)):
            k = float(ke[i] or 0.0)
            best = max(best, k)
    return best


def _absolute_floor(node_size: float, model_diag: float) -> float:
    """The per-direction floor: ``≈ 2×`` the node size, scaled to the model.

    ``LINK_MIN_ABS`` backs the floor so a zero node size and zero model
    diagonal still yield positive half-extents — an empty / rotational-only
    link on a degenerate model must still read as present.
    """
    return max(2.0 * float(node_size), LINK_MIN_FRACTION * float(model_diag), LINK_MIN_ABS)


def link_display_box(
    prop: Optional[Any],
    *,
    node_size: float,
    model_diag: float,
    k_ref: float = 0.0,
    max_half: Optional[float] = None,
) -> LinkDisplayBox:
    """The display box for *prop*, sized from its directional elastic stiffnesses.

    Args:
        prop: A :class:`~fea_toolkit.model.sap_data.LinkProperty`, or ``None``
            for an unassigned link (which renders as a minimum cube).
        node_size: The model-relative node-marker radius.  The absolute floor is
            ``max(2×`` this, ``LINK_MIN_FRACTION×`` the model diagonal,
            ``LINK_MIN_ABS`` ``)``, so a link box is unambiguously bigger than a
            node — and stays positive on a degenerate (zero-size) model.
        model_diag: The model's bounding-box diagonal (model length units).
        k_ref: The reference translational stiffness
            (:func:`max_link_translational_stiffness`); ``0.0`` falls back to a
            dimensionless ``1.0``.
        max_half: Optional per-direction upper bound (model units), e.g.
            :data:`LINK_LENGTH_FRACTION` × a length link's span.  When positive it
            caps both the ceiling (:data:`LINK_SIZE_FRACTION` × the model
            diagonal) and the absolute floor, so a very tall model cannot blow a
            link up past its own length.  ``None`` / ``0`` keeps the uncapped,
            model-diagonal behaviour (zero-length links have no span).

    Returns:
        A :class:`LinkDisplayBox` with positive half-extents.
    """
    ke = getattr(prop, "ke", None) or getattr(prop, "stiffness", None) or [0.0] * 6
    fixed = getattr(prop, "fixed", None) or [False] * 6
    ref = float(k_ref) if k_ref > 0.0 else 1.0

    def _k(i: int) -> float:
        k = float(ke[i]) if i < len(ke) else 0.0
        k = max(k, 0.0)
        # A fixed DOF is rigid — display it at the model's stiffest reference.
        if i < len(fixed) and bool(fixed[i]):
            return ref
        return k

    k1, k2, k3 = _k(0), _k(1), _k(2)  # U1 (axial), U2 (depth), U3 (breadth)
    f1 = math.log1p(k1 / ref)
    f2 = math.log1p(k2 / ref)
    f3 = math.log1p(k3 / ref)

    f_sect_max = max(f2, f3)
    if max(f1, f2, f3) <= 0.0:
        # No translational stiffness at all (a rotational-only / empty link):
        # a minimum cube so the link still reads as present.
        h = _absolute_floor(node_size, model_diag)
        if max_half is not None and max_half > 0.0:
            h = min(h, max_half)
        return LinkDisplayBox(h, h, h, source="minimal")

    f_floor = f_sect_max * RELATIVE_FLOOR
    f1 = max(f1, f_floor)
    f2 = max(f2, f_floor)
    f3 = max(f3, f_floor)

    h_ref = max(LINK_SIZE_FRACTION * float(model_diag), LINK_MIN_ABS)
    if max_half is not None and max_half > 0.0:
        h_ref = min(h_ref, max_half)
    scale = h_ref / max(f1, f2, f3)
    h_min = _absolute_floor(node_size, model_diag)
    if max_half is not None and max_half > 0.0:
        h_min = min(h_min, max_half)

    return LinkDisplayBox(
        axial_half=max(f1 * scale, h_min),
        depth_half=max(f2 * scale, h_min),
        breadth_half=max(f3 * scale, h_min),
        source="stiffness",
    )


def spring_display_box(
    stiffness: Any,
    *,
    node_size: float,
    model_diag: float,
    k_ref: float = 0.0,
) -> LinkDisplayBox:
    """Display box for a spring's 6-DOF stiffness vector (``[UX, UY, UZ, RX, RY, RZ]``).

    A soil/foundation support spring has no ``Fixed`` DOFs and no length, so it
    is sized exactly like a grounded link from its three translational
    stiffnesses: ``axial_half`` from ``UX``, ``depth_half`` from ``UY``,
    ``breadth_half`` from ``UZ``.

    Args:
        stiffness: Six-element ``[UX, UY, UZ, RX, RY, RZ]`` iterable.

    Returns:
        A :class:`LinkDisplayBox` with positive half-extents.
    """
    vec = list(stiffness) if stiffness is not None else []
    vec = (vec + [0.0] * 6)[:6]
    return link_display_box(
        SimpleNamespace(stiffness=vec),
        node_size=node_size,
        model_diag=model_diag,
        k_ref=k_ref,
    )
