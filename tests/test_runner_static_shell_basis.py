"""Unit tests for the ShellMITC4 local-basis helpers in ``_runner_static``.

``ops.eleResponse(tag, 'forces')`` on a shell returns **global** nodal forces;
the archive's shell-corner block is documented as local, so
``extract_static_shell_corner_forces`` rotates each corner's force/moment triple
into the element's local basis before storing it.  These tests exercise the
pure helpers behind that rotation without running an OpenSees domain.
"""

import numpy as np

from fea_toolkit.opensees._runner_static import (
    _shell_corner_forces_local,
    _shell_mitc4_axes,
)


def _horizontal_quad():
    """A CCW horizontal quad (normal +Z): ShellMITC4 basis == global basis."""
    return [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 4.0, 0.0), (0.0, 4.0, 0.0)]


def test_shell_mitc4_axes_horizontal_quad_is_global_basis():
    v1, v2, v3 = _shell_mitc4_axes(_horizontal_quad())
    assert np.allclose(v1, [1.0, 0.0, 0.0])
    assert np.allclose(v2, [0.0, 1.0, 0.0])
    assert np.allclose(v3, [0.0, 0.0, 1.0])


def test_shell_corner_forces_preserved_when_basis_is_global():
    forces = [float(i) for i in range(1, 25)]
    assert _shell_corner_forces_local(_horizontal_quad(), forces) == forces


def test_shell_corner_forces_rotated_into_the_local_basis():
    # A vertical wall in the X-Z plane: v1 = +Z, v2 = +X, v3 = +Y.
    vertices = [(0.0, 0.0, 0.0), (0.0, 0.0, 4.0), (4.0, 0.0, 4.0), (4.0, 0.0, 0.0)]
    forces = [
        1.0,
        2.0,
        3.0,
        4.0,
        5.0,
        6.0,
        7.0,
        8.0,
        9.0,
        10.0,
        11.0,
        12.0,
        13.0,
        14.0,
        15.0,
        16.0,
        17.0,
        18.0,
        19.0,
        20.0,
        21.0,
        22.0,
        23.0,
        24.0,
    ]
    # local [f·v1, f·v2, f·v3] = [Fz, Fx, Fy]; moments rotate identically.
    expected = [
        3.0,
        1.0,
        2.0,
        6.0,
        4.0,
        5.0,
        9.0,
        7.0,
        8.0,
        12.0,
        10.0,
        11.0,
        15.0,
        13.0,
        14.0,
        18.0,
        16.0,
        17.0,
        21.0,
        19.0,
        20.0,
        24.0,
        22.0,
        23.0,
    ]
    assert _shell_corner_forces_local(vertices, forces) == expected


def test_shell_corner_forces_unchanged_for_a_degenerate_face():
    forces = [float(i) for i in range(1, 25)]
    assert _shell_corner_forces_local([(0.0, 0.0, 0.0)], forces) == forces
