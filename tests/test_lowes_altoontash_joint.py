"""Tests for the Lowes--Altoontash joint super-element composition (P13, M2 AC1).

The ``beamColumnJoint`` super-element is reproduced from primitives by
:func:`fea_toolkit.benchmarks.lowes_altoontash_joint.build_composed_joint`.  These tests
verify the sub-assemblage (a) builds the 13-spring structure and (b) transfers
load correctly from the beams, through the bar-slip springs and the rigid core,
to the fixed columns via the interface-shear springs.
"""

import math

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.lowes_altoontash import (
    PR1_JOINT_HEIGHT,
    PR1_JOINT_WIDTH,
)
from fea_toolkit.benchmarks.lowes_altoontash_joint import build_composed_joint


def _build_composed_joint():
    """Build the four external nodes + joint; return (model, a, b)."""
    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    a = PR1_JOINT_WIDTH / 2.0  # 203 mm
    b = PR1_JOINT_HEIGHT / 2.0  # 228.5 mm
    ops.node(1, 0.0, -b, 0.0)  # bottom column
    ops.node(2, a, 0.0, 0.0)  # right beam
    ops.node(3, 0.0, b, 0.0)  # top column
    ops.node(4, -a, 0.0, 0.0)  # left beam
    jm = build_composed_joint(ops, 1, 2, 3, 4)
    return jm, a, b


@pytest.fixture
def joint():
    jm, a, b = _build_composed_joint()
    yield jm, a, b
    ops.wipe()


def test_build_composed_joint_structure(joint):
    """The sub-assemblage has 2 cores, 8+4+1 springs, and the right geometry."""
    jm, a, b = joint
    assert jm.half_width == pytest.approx(a)
    assert jm.half_height == pytest.approx(b)
    assert jm.column_core != jm.beam_core
    assert len(jm.bar_slip) == 8
    assert len(jm.interface_shear) == 4
    # the two cores are distinct, coincident nodes
    c_oc = ops.nodeCoord(jm.column_core)
    c_ob = ops.nodeCoord(jm.beam_core)
    assert c_oc == pytest.approx(c_ob)
    assert c_oc[:2] == pytest.approx(jm.center)


def test_horizontal_force_path_reaches_columns(joint):
    """A horizontal beam load is carried by the column interface-shear springs."""
    jm, _, _ = joint
    ops.fix(1, 1, 1, 1, 1, 1, 1)  # bottom column fixed
    ops.fix(3, 1, 1, 1, 1, 1, 1)  # top column fixed
    ops.fix(2, 0, 1, 1, 1, 1, 1)  # beams free in x (out-of-plane fixed)
    ops.fix(4, 0, 1, 1, 1, 1, 1)

    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(2, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.load(4, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1.0e-8, 40)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    assert ops.analyze(1) == 0

    # The two column interface-shear springs (horizontal) carry the 1 N each
    # that the beams push in; the two beam interface-shear springs (vertical)
    # carry only the (small) moment-couple transverse component.
    col_iface = [jm.interface_shear[0], jm.interface_shear[2]]
    col_force = sum(abs(ops.eleResponse(e, "force")[0]) for e in col_iface)
    assert col_force == pytest.approx(2.0, rel=1.0e-6)


def test_shear_panel_not_loaded_by_collinear_beam_forces(joint):
    """Collinear horizontal beam loads apply no net moment about the joint.

    The two unit loads share the line ``y = 0`` (both beam faces sit at the
    joint's mid-height), so they form no couple about the out-of-plane axis.
    The shear panel's rotational spring therefore responds only with a
    numerical residual, not a meaningful moment.
    """
    jm, _, _ = joint
    ops.fix(1, 1, 1, 1, 1, 1, 1)
    ops.fix(3, 1, 1, 1, 1, 1, 1)
    ops.fix(2, 0, 1, 1, 1, 1, 1)
    ops.fix(4, 0, 1, 1, 1, 1, 1)

    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(2, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)  # +x at right beam
    ops.load(4, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0)  # -x at left beam (collinear — no couple)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1.0e-8, 40)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    assert ops.analyze(1) == 0

    # No net moment about the joint, so the shear panel's moment is a numerical
    # residual — nowhere near the applied unit loads.
    m = abs(ops.eleResponse(jm.shear_panel, "force")[2])
    assert math.isfinite(m)
    assert m < 1.0e-6
