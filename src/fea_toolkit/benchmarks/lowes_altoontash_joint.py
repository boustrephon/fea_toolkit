"""Compose the Lowes--Altoontash beam-column joint super-element from primitives.

The OpenSees ``beamColumnJoint`` super-element (Lowes, Mitra & Altoontash 2004;
PEER Report 2003/10; Mitra & Lowes, ASCE J. Struct. Eng. 133(1) 2007) is a
four-external-node / four-internal-DOF element built from 13 one-dimensional
components -- 8 bar-slip springs, 4 interface-shear springs and 1 shear-panel
spring -- wired to a rigid joint core through rigid links.  The native
``beamColumnJoint`` element *is* wrapped in the shipped OpenSeesPy wheel
(verified 2026-12-09), but this module reproduces it as an *explicit*
sub-assemblage of nodes, ``rigidLink`` constraints and ``zeroLength`` springs --
an independent implementation that cross-checks the native element and exposes
the 13 springs directly for calibration inspection.

The reference formulation's series decomposition (``BeamColumnJoint2d::
getResponse``, case "deformation") is::

    def_total = def_barSlip + def_interfaceShear + def_shearPanel

i.e. the shear panel acts *in series* with the bar-slip / interface-shear
mechanisms.  The explicit model therefore splits the joint core into two rigid
bodies -- a **column core** ``OC`` and a **beam core** ``OB``, coincident at the
panel centre and coupled only by the rotational shear-panel spring -- so the
shear panel resists their *relative* rotation rather than acting in parallel
with the member springs.

Kinematics (matching ``BeamColumnJoint2d::setDomain`` and ``getBCJoint``):

* external nodes are the four member ends, at the panel face *centres*, in
  anticlockwise order ``iNode`` = bottom column, ``jNode`` = right beam,
  ``kNode`` = top column, ``lNode`` = left beam;
* ``elemActHeight`` = |top - bottom column| (the vertical, column-axis extent)
  and ``elemActWidth`` = |right - left beam| (the horizontal, beam-axis extent);
* each member end is a rigid cross-section: its two bar-slip springs sit at its
  extreme fibres (the panel corners) and its interface-shear spring at its face
  centre;
* bar-slip springs act along the member axis (vertical for columns, horizontal
  for beams) and interface-shear springs transverse to it; the shear panel is a
  rotational spring about the out-of-plane axis.

The sub-assemblage is **dimension-aware**: it builds in a 2D domain (``ndf=3``,
out-of-plane rotation DOF 3) or a planar-3D domain (``ndf=6``, nodes at
``z = 0``, out-of-plane rotation DOF 6, with the cores' out-of-plane DOFs
restrained).  It reproduces the *planar* (``BeamColumnJoint2d``) topology in
both cases — it is **not** a ``BeamColumnJoint3d`` reproduction, so the native
``beamColumnJoint`` element (``build_native_joint``) remains the production 3D
joint.

Units: N, mm -- the PR1 specimen is authored in mm / MPa (a benchmark generator
under direct construction, the ``.clinerules`` §4.6 exception, not a parser
path).
"""

from __future__ import annotations

from dataclasses import dataclass

from .lowes_altoontash import (
    PR1_BEAM_BOTTOM,
    PR1_BEAM_TOP,
    PR1_COLUMN,
    PR1_INTERFACE_SHEAR_E,
    BarSlipSpec,
    bar_slip_material_args,
    shear_panel_pinching4_args,
)


@dataclass
class JointModel:
    """Nodes and elements created by :func:`build_composed_joint`.

    Attributes:
        column_core: tag of the column-side core node (``OC``).
        beam_core: tag of the beam-side core node (``OB``).
        shear_panel: tag of the rotational shear-panel ``zeroLength`` element.
        bar_slip: tags of the 8 bar-slip ``zeroLength`` elements, in the
            reference order (bottom-column L/R, right-beam B/T, top-column L/R,
            left-beam B/T).
        interface_shear: tags of the 4 interface-shear ``zeroLength`` elements
            (bottom-column, right-beam, top-column, left-beam).
        center: (x, y) of the joint centre.
        half_width: half the beam-axis extent (``elemActWidth`` / 2).
        half_height: half the column-axis extent (``elemActHeight`` / 2).
    """

    column_core: int
    beam_core: int
    shear_panel: int
    bar_slip: list[int]
    interface_shear: list[int]
    center: tuple[float, float]
    half_width: float
    half_height: float


def build_composed_joint(
    ops,
    bottom_column: int,
    right_beam: int,
    top_column: int,
    left_beam: int,
    *,
    shear_panel_args=None,
    interface_shear_e: float = PR1_INTERFACE_SHEAR_E,
    column_spec: BarSlipSpec = PR1_COLUMN,
    beam_bottom_spec: BarSlipSpec = PR1_BEAM_BOTTOM,
    beam_top_spec: BarSlipSpec = PR1_BEAM_TOP,
    tag_base: int = 100000,
) -> JointModel:
    """Build the 13-spring joint sub-assemblage around four existing nodes.

    The four external nodes must be given in anticlockwise order (bottom column,
    right beam, top column, left beam), each at its member-end position on the
    panel face.  The joint is assumed axis-aligned: beams span x, columns span y.
    It builds in either a 2D (``ndf=3``) or planar-3D (``ndf=6``) domain — in 3D
    the out-of-plane rotation is DOF 6 and the cores' out-of-plane DOFs are
    restrained.

    Args:
        ops: the OpenSeesPy module (``openseespy.opensees``).
        bottom_column: node tag of the bottom-column member end.
        right_beam: node tag of the right-beam member end.
        top_column: node tag of the top-column member end.
        left_beam: node tag of the left-beam member end.
        shear_panel_args: 39-argument ``Pinching4`` tuple for the shear panel;
            defaults to the PR1 calibration.
        interface_shear_e: near-rigid interface-shear stiffness (N/mm).
        column_spec: bar-slip calibration for the 4 column springs.
        beam_bottom_spec: bar-slip calibration for the 2 beam bottom springs.
        beam_top_spec: bar-slip calibration for the 2 beam top springs.
        tag_base: first tag to allocate for internal nodes/elements/materials.

    Returns:
        A :class:`JointModel` describing the created objects.
    """
    if shear_panel_args is None:
        shear_panel_args = shear_panel_pinching4_args()

    # ── Geometry ──
    c_b = ops.nodeCoord(bottom_column)
    c_r = ops.nodeCoord(right_beam)
    c_t = ops.nodeCoord(top_column)
    c_l = ops.nodeCoord(left_beam)
    ndm = len(c_b)  # 2 → ndf=3 (rz = DOF 3); 3 → ndf=6 (rz = DOF 6)
    cx = (c_b[0] + c_t[0]) / 2.0
    cy = (c_l[1] + c_r[1]) / 2.0
    a = abs(c_r[0] - c_l[0]) / 2.0  # half beam-axis extent (half width)
    b = abs(c_t[1] - c_b[1]) / 2.0  # half column-axis extent (half height)

    # ── Tag allocation ──
    n = tag_base - 1

    def nxt():
        nonlocal n
        n += 1
        return n

    def node(x, y):
        t = nxt()
        if ndm == 3:
            ops.node(t, x, y, 0.0)  # planar 3D: nodes lie in the x-y plane
        else:
            ops.node(t, x, y)
        return t

    # ── Core nodes (coincident at the panel centre) ──
    oc = node(cx, cy)  # column core
    ob = node(cx, cy)  # beam core
    if ndm == 3:
        # Planar 3D: the cores carry no out-of-plane stiffness (the bar-slip
        # and interface-shear springs act in-plane only), so restrain the
        # out-of-plane DOFs (uz, rx, ry) — the shear-panel rotation (rz) stays
        # free.
        ops.fix(oc, 0, 0, 1, 1, 1, 0)
        ops.fix(ob, 0, 0, 1, 1, 1, 0)
    # The two cores translate together but may rotate relatively (shear panel).
    # The translation tie is a near-rigid *spring* (not an ``equalDOF`` MPC), so
    # that ``OB`` is never both a rigidLink master (to the beam bars) and an
    # equalDOF slave (to ``OC``) -- that MPC chain is mishandled by the
    # Transformation constraint handler and silently breaks force transfer.

    # ── Core-side face-centre nodes (interface-shear far side) ──
    oc_face_b = node(cx, cy - b)
    oc_face_t = node(cx, cy + b)
    ob_face_r = node(cx + a, cy)
    ob_face_l = node(cx - a, cy)

    # ── Corner bar nodes (member-side and core-side, coincident pairs) ──
    # Corners: BL=(-a,-b), BR=(+a,-b), TL=(-a,+b), TR=(+a,+b).  Each corner holds
    # four coincident nodes: [column-member, beam-member, column-core, beam-core].
    def corner_pair(x, y):
        return node(x, y), node(x, y), node(x, y), node(x, y)

    bl = corner_pair(cx - a, cy - b)
    br = corner_pair(cx + a, cy - b)
    tl = corner_pair(cx - a, cy + b)
    tr = corner_pair(cx + a, cy + b)

    # ── Rigid links: member ends -> their bar points (rigid cross-section) ──
    ops.rigidLink("beam", bottom_column, bl[0])
    ops.rigidLink("beam", bottom_column, br[0])
    ops.rigidLink("beam", top_column, tl[0])
    ops.rigidLink("beam", top_column, tr[0])
    ops.rigidLink("beam", right_beam, br[1])
    ops.rigidLink("beam", right_beam, tr[1])
    ops.rigidLink("beam", left_beam, bl[1])
    ops.rigidLink("beam", left_beam, tl[1])

    # ── Rigid links: cores -> their bar points and face centres (rigid core) ──
    for core_bar in (bl[2], br[2], tl[2], tr[2]):
        ops.rigidLink("beam", oc, core_bar)
    ops.rigidLink("beam", oc, oc_face_b)
    ops.rigidLink("beam", oc, oc_face_t)
    for core_bar in (bl[3], br[3], tl[3], tr[3]):
        ops.rigidLink("beam", ob, core_bar)
    ops.rigidLink("beam", ob, ob_face_r)
    ops.rigidLink("beam", ob, ob_face_l)

    # ── Materials ──
    mat_col = nxt()
    ops.uniaxialMaterial("BarSlip", mat_col, *bar_slip_material_args(column_spec))
    mat_bb = nxt()
    ops.uniaxialMaterial("BarSlip", mat_bb, *bar_slip_material_args(beam_bottom_spec))
    mat_bt = nxt()
    ops.uniaxialMaterial("BarSlip", mat_bt, *bar_slip_material_args(beam_top_spec))
    mat_iface = nxt()
    ops.uniaxialMaterial("Elastic", mat_iface, interface_shear_e)
    mat_tie = nxt()
    ops.uniaxialMaterial("Elastic", mat_tie, interface_shear_e)
    mat_sp = nxt()
    ops.uniaxialMaterial("Pinching4", mat_sp, *shear_panel_args)

    # ── Springs ──
    def spring(i_node, j_node, mat, direction):
        t = nxt()
        ops.element("zeroLength", t, i_node, j_node, "-mat", mat, "-dir", direction)
        return t

    bar_slip = []
    interface_shear = []

    # Bar-slip springs, in the reference order (f0..f11 interleaved).  The
    # endpoint order matches the native element's deformation sign: the bottom
    # column and left beam run member→core, while the top column and right beam
    # run core→member.
    bar_slip.append(spring(bl[0], bl[2], mat_col, 2))  # bottom column L (f0)
    bar_slip.append(spring(br[0], br[2], mat_col, 2))  # bottom column R (f1)
    bar_slip.append(spring(br[3], br[1], mat_bb, 1))  # right beam bottom (f3)
    bar_slip.append(spring(tr[3], tr[1], mat_bt, 1))  # right beam top (f4)
    bar_slip.append(spring(tl[2], tl[0], mat_col, 2))  # top column L (f6)
    bar_slip.append(spring(tr[2], tr[0], mat_col, 2))  # top column R (f7)
    bar_slip.append(spring(bl[1], bl[3], mat_bb, 1))  # left beam bottom (f9)
    bar_slip.append(spring(tl[1], tl[3], mat_bt, 1))  # left beam top (f10)

    # Interface-shear springs (transverse, at the face centres):
    interface_shear.append(spring(bottom_column, oc_face_b, mat_iface, 1))  # f2
    interface_shear.append(spring(right_beam, ob_face_r, mat_iface, 2))  # f5
    interface_shear.append(spring(top_column, oc_face_t, mat_iface, 1))  # f8
    interface_shear.append(spring(left_beam, ob_face_l, mat_iface, 2))  # f11

    # Shear panel: near-rigid translation tie (x, y) + rotational shear-panel
    # spring (rotation) about the out-of-plane axis — that rotation is DOF 3 in
    # a 2D domain (ndf=3) and DOF 6 in a planar-3D domain (ndf=6), and the
    # ``-dir`` value must not exceed the domain's DOF count, so it is 3 in 2D.
    rot_dof = 6 if ndm == 3 else 3
    shear_panel = nxt()
    ops.element(
        "zeroLength",
        shear_panel,
        oc,
        ob,
        "-mat",
        mat_tie,
        mat_tie,
        mat_sp,
        "-dir",
        1,
        2,
        rot_dof,
    )

    return JointModel(
        column_core=oc,
        beam_core=ob,
        shear_panel=shear_panel,
        bar_slip=bar_slip,
        interface_shear=interface_shear,
        center=(cx, cy),
        half_width=a,
        half_height=b,
    )


def _joint_geometry(ops, bottom_column, right_beam, top_column, left_beam):
    """Return ``(cx, cy, a, b)``: centre, half beam-extent, half column-extent."""
    c_b = ops.nodeCoord(bottom_column)
    c_r = ops.nodeCoord(right_beam)
    c_t = ops.nodeCoord(top_column)
    c_l = ops.nodeCoord(left_beam)
    cx = (c_b[0] + c_t[0]) / 2.0
    cy = (c_l[1] + c_r[1]) / 2.0
    a = abs(c_r[0] - c_l[0]) / 2.0  # half beam-axis extent (half width)
    b = abs(c_t[1] - c_b[1]) / 2.0  # half column-axis extent (half height)
    return cx, cy, a, b


def build_rigid_joint(
    ops, bottom_column, right_beam, top_column, left_beam, *, tag_base: int = 100000
) -> JointModel:
    """Rigid panel zone -- the cheapest possible joint: zero joint flexibility.

    The four member ends keep their panel-zone offsets through ``rigidLink``
    constraints to a single common centre node; no springs are created.  In a
    planar-3D domain (``ndf=6``) the centre node's out-of-plane DOFs (``uz``,
    ``rx``, ``ry``) are restrained, matching :func:`build_composed_joint`.  This
    is the baseline against which the flexible joint models are compared.
    """
    cx, cy, a, b = _joint_geometry(ops, bottom_column, right_beam, top_column, left_beam)
    ndm = len(ops.nodeCoord(bottom_column))
    center = tag_base
    if ndm == 3:
        ops.node(center, cx, cy, 0.0)
        # Planar 3D: restrain the out-of-plane DOFs (uz, rx, ry) so the rigid
        # core carries no out-of-plane stiffness (the in-plane rigid links and
        # in-plane rotation rz stay free) — matching build_composed_joint.
        ops.fix(center, 0, 0, 1, 1, 1, 0)
    else:
        ops.node(center, cx, cy)
    for face in (bottom_column, right_beam, top_column, left_beam):
        ops.rigidLink("beam", center, face)
    return JointModel(
        column_core=center,
        beam_core=center,
        shear_panel=-1,
        bar_slip=[],
        interface_shear=[],
        center=(cx, cy),
        half_width=a,
        half_height=b,
    )


def build_rotational_joint(
    ops,
    bottom_column,
    right_beam,
    top_column,
    left_beam,
    *,
    shear_panel_args=None,
    interface_shear_e: float = PR1_INTERFACE_SHEAR_E,
    tag_base: int = 100000,
) -> JointModel:
    """Shear-panel-only joint: two cores + one rotational spring, rigid members.

    The low-cost alternative that keeps the joint's shear-panel (the dominant
    inelastic mechanism) but drops the 8 bar-slip and 4 interface-shear springs:
    members connect *rigidly* to their core, and the two cores are coupled only
    through the shear-panel rotational spring.  One spring instead of 13.  In a
    planar-3D domain (``ndf=6``) each core's out-of-plane DOFs (``uz``, ``rx``,
    ``ry``) are restrained, matching :func:`build_composed_joint`.
    """
    if shear_panel_args is None:
        shear_panel_args = shear_panel_pinching4_args()
    cx, cy, a, b = _joint_geometry(ops, bottom_column, right_beam, top_column, left_beam)
    ndm = len(ops.nodeCoord(bottom_column))

    n = tag_base - 1

    def nxt():
        nonlocal n
        n += 1
        return n

    oc = nxt()
    ob = nxt()
    if ndm == 3:
        ops.node(oc, cx, cy, 0.0)  # column core
        ops.node(ob, cx, cy, 0.0)  # beam core
        # Planar 3D: restrain the out-of-plane DOFs (uz, rx, ry) at both cores
        # so only the in-plane shear-panel rotation (rz) is free — matching
        # build_composed_joint.
        ops.fix(oc, 0, 0, 1, 1, 1, 0)
        ops.fix(ob, 0, 0, 1, 1, 1, 0)
    else:
        ops.node(oc, cx, cy)  # column core
        ops.node(ob, cx, cy)  # beam core

    # Rigid member -> core links (no bar-slip / interface-shear springs).
    ops.rigidLink("beam", oc, bottom_column)
    ops.rigidLink("beam", oc, top_column)
    ops.rigidLink("beam", ob, right_beam)
    ops.rigidLink("beam", ob, left_beam)

    mat_tie = nxt()
    ops.uniaxialMaterial("Elastic", mat_tie, interface_shear_e)
    mat_sp = nxt()
    ops.uniaxialMaterial("Pinching4", mat_sp, *shear_panel_args)

    # Out-of-plane rotation: DOF 3 in a 2D domain (ndf=3), DOF 6 in a planar-3D
    # domain (ndf=6) — the ``-dir`` value must stay within the domain's DOF count.
    rot_dof = 6 if ndm == 3 else 3
    shear_panel = nxt()
    ops.element(
        "zeroLength",
        shear_panel,
        oc,
        ob,
        "-mat",
        mat_tie,
        mat_tie,
        mat_sp,
        "-dir",
        1,
        2,
        rot_dof,
    )

    return JointModel(
        column_core=oc,
        beam_core=ob,
        shear_panel=shear_panel,
        bar_slip=[],
        interface_shear=[],
        center=(cx, cy),
        half_width=a,
        half_height=b,
    )


def build_native_joint(
    ops,
    bottom_column,
    right_beam,
    top_column,
    left_beam,
    *,
    shear_panel_args=None,
    interface_shear_e: float = PR1_INTERFACE_SHEAR_E,
    column_spec: BarSlipSpec = PR1_COLUMN,
    beam_bottom_spec: BarSlipSpec = PR1_BEAM_BOTTOM,
    beam_top_spec: BarSlipSpec = PR1_BEAM_TOP,
    tag_base: int = 100000,
) -> JointModel:
    """Build the *native* ``beamColumnJoint`` element (Lowes--Altoontash).

    The OpenSees ``beamColumnJoint`` element is the native 13-spring LMA
    super-element (4 external nodes + 13 uniaxial materials).  It *is* wrapped in
    the shipped OpenSeesPy wheel (verified 2026-12-09: in a 2D domain it
    dispatches to ``BeamColumnJoint2d`` and in a 3D domain to
    ``BeamColumnJoint3d``).  This builder emits it directly with the *same* PR1
    calibration the explicit composition uses, so the two paths cross-check each
    other and the published response.

    Material order (matching the native element's per-node springs): for each of
    the four external nodes in anticlockwise order (bottom column, right beam,
    top column, left beam) two bar-slip springs then one interface-shear spring,
    and finally the shear-panel spring:

    * Mat1..3   bottom column: left bar-slip, right bar-slip, interface-shear
    * Mat4..6   right beam:    lower bar-slip, upper bar-slip, interface-shear
    * Mat7..9   top column:    left bar-slip, right bar-slip, interface-shear
    * Mat10..12 left beam:     lower bar-slip, upper bar-slip, interface-shear
    * Mat13     shear panel (``Pinching4``)

    Returns a :class:`JointModel` whose ``shear_panel`` holds the native element
    tag; ``column_core``/``beam_core`` are ``-1`` and the spring lists are empty
    because the native element encapsulates its internals (no explicit core or
    ``zeroLength`` springs exist in the domain).
    """
    if shear_panel_args is None:
        shear_panel_args = shear_panel_pinching4_args()

    cx, cy, a, b = _joint_geometry(ops, bottom_column, right_beam, top_column, left_beam)

    n = tag_base - 1

    def nxt():
        nonlocal n
        n += 1
        return n

    col_args = bar_slip_material_args(column_spec)
    beam_bot_args = bar_slip_material_args(beam_bottom_spec)
    beam_top_args = bar_slip_material_args(beam_top_spec)

    # The 13 materials in the native element's order.  Each group is the three
    # per-node springs; ``None`` marks an interface-shear (Elastic) slot.
    groups = [
        (col_args, col_args, None),  # bottom column
        (beam_bot_args, beam_top_args, None),  # right beam
        (col_args, col_args, None),  # top column
        (beam_bot_args, beam_top_args, None),  # left beam
    ]
    mats: list[int] = []
    for group in groups:
        for slot in group:
            t = nxt()
            if slot is None:
                ops.uniaxialMaterial("Elastic", t, interface_shear_e)
            else:
                ops.uniaxialMaterial("BarSlip", t, *slot)
            mats.append(t)
    mat_sp = nxt()
    ops.uniaxialMaterial("Pinching4", mat_sp, *shear_panel_args)
    mats.append(mat_sp)

    tag = nxt()
    ops.element("beamColumnJoint", tag, bottom_column, right_beam, top_column, left_beam, *mats)

    return JointModel(
        column_core=-1,
        beam_core=-1,
        shear_panel=tag,
        bar_slip=[],
        interface_shear=[],
        center=(cx, cy),
        half_width=a,
        half_height=b,
    )
