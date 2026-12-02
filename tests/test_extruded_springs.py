"""Spring glyph geometry — pure, unit-tested (no PyVista)."""

import numpy as np

from fea_toolkit.plotting.extruded_springs import build_spring_mesh, dominant_spring_axis
from fea_toolkit.plotting.renderers.base import SpringGeom


def _spring(stiffness, pos=(0.0, 0.0, 0.0)):
    return SpringGeom(
        node_id="1",
        position=np.array(pos, dtype=float),
        stiffness=stiffness,
        axial_half=0.1,
        depth_half=0.1,
        breadth_half=0.1,
    )


def test_dominant_axis_is_vertical_for_a_vertical_spring():
    assert np.allclose(dominant_spring_axis((0.0, 0.0, 1e6, 0.0, 0.0, 0.0)), [0.0, 0.0, 1.0])


def test_dominant_axis_is_horizontal_for_a_horizontal_spring():
    # Tied U1/U2 (a horizontal P-Y spring) → X; a lone U2 → Y.
    assert np.allclose(dominant_spring_axis((2e5, 2e5, 0.0, 0.0, 0.0, 0.0)), [1.0, 0.0, 0.0])
    assert np.allclose(dominant_spring_axis((0.0, 2e5, 0.0, 0.0, 0.0, 0.0)), [0.0, 1.0, 0.0])


def test_coil_extents_along_the_dominant_axis():
    """A vertical spring's coil spreads along Z, not across X/Y."""
    mesh = build_spring_mesh([_spring((0.0, 0.0, 1e6, 0.0, 0.0, 0.0))], "coil", (0.0, 1.0, 0.0))
    assert mesh.lines.size > 0
    z_span = mesh.points[:, 2].max() - mesh.points[:, 2].min()
    xy_span = max(
        mesh.points[:, 0].max() - mesh.points[:, 0].min(),
        mesh.points[:, 1].max() - mesh.points[:, 1].min(),
    )
    assert z_span > xy_span


def test_box_style_builds_six_faces_per_spring():
    mesh = build_spring_mesh([_spring((1e5, 1e5, 1e5, 0.0, 0.0, 0.0))], "box", (0.0, 1.0, 0.0))
    # One cuboid → 6 quad faces → 6 * 5 flat entries.
    assert mesh.faces.size == 30
    assert mesh.face_colors.shape == (6, 3)
