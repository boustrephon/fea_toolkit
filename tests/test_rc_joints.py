"""Tests for the RC beam-column joint inference (P13 item 2).

Verifies that ``Preprocessor._prepare_rc_joints`` (gated on
``config['joint_model'] = 'lowes_altoontash'``) detects RC beam-column joints
and infers each joint's three bar groups (column / beam-top / beam-bottom)
from the *connected members' own sections* — the joint's rebar is never
separately specified.  Pure preprocessing; no OpenSees model involved.
"""

import pytest

from fea_toolkit.model.sap_data import (
    ConcreteRectangularSection,
    FrameElement,
    FrameEndOffset,
    ISection,
    JointLoad,
    JointPanelZone,
    LoadPattern,
    Material,
    Node,
    Restraint,
    SAPModelData,
)
from fea_toolkit.opensees.preprocessor import preprocess_model

# ── Joint3D binding probe ─────────────────────────────────────────
# The stock OpenSeesPy 3.8.0 wheel routes the ``Joint3D`` element's 12-arg
# no-damage form to the unimplemented ``-damage`` branch ("damage not
# implemented in this version"); a locally rebuilt wheel (one-line ``== 12`` →
# ``== 0`` fix in ``SRC/element/joint/Joint3D.cpp``) constructs it.  Probed once
# at import so the ``joint3d``-tier build tests *xfail* on the stock wheel while
# *passing* on the rebuilt one (see ``docs/benchmark_roadmap.md`` §A1; the same
# probe lives in ``test_joint3d_bidirectional.py``).


def _joint3d_binding_works() -> bool:
    import openseespy.opensees as ops

    try:
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i, (x, y, z) in enumerate(
            [
                (-1.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (0.0, -1.0, 0.0),
                (0.0, 1.0, 0.0),
                (0.0, 0.0, -1.0),
                (0.0, 0.0, 1.0),
            ]
        ):
            ops.node(i + 1, x, y, z)
        for tag in (20, 21, 22):
            ops.uniaxialMaterial("Elastic", tag, 1.0e9)
        ops.element("Joint3D", 100, 1, 2, 3, 4, 5, 6, 1000, 20, 21, 22, 0)
        return True
    except Exception:
        return False
    finally:
        ops.wipe()


_JOINT3D_BINDING_REASON = (
    "OpenSeesPy element('Joint3D') no-damage form is broken (routes to the "
    "unimplemented -damage branch); fixed by a local rebuild, upstream "
    "OpenSees/OpenSees PR #1882 pending"
)

joint3d_build = pytest.mark.xfail(
    not _joint3d_binding_works(), reason=_JOINT3D_BINDING_REASON, strict=True
)


UNITS = {"F": "N", "L": "m", "T": "C"}

#: A minimal MCFT shear-panel envelope (SI Pa / distortion) for the Pinching4
#: tiers — the production scales it to model units internally.
_SHEAR_PANEL = {
    "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
    "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
}


def _rc_frame(beam_material="REBAR", rebar_fu=660.0e6) -> SAPModelData:
    """A one-joint RC frame: two columns and two beams meeting at node 2."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 0.0, 0.0, 3.0),  # joint
        "3": Node("3", 3, 0.0, 0.0, 6.0),
        "4": Node("4", 4, -3.0, 0.0, 3.0),
        "5": Node("5", 5, 3.0, 0.0, 3.0),
    }
    materials = {
        "CONC": Material("CONC", "Concrete", Fc=30.0e6, E_mod=3.0e10),
        "REBAR": Material("REBAR", "Rebar", Fy=500.0e6, Fu=rebar_fu, E_mod=200.0e9),
    }
    sections = {
        "RC_COL": ConcreteRectangularSection(
            name="RC_COL",
            shape="Rectangular",
            material="CONC",
            depth=0.4,
            bf=0.4,
            cover=0.04,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.02,
            bot_bar_dia=0.02,
            rebar_material="REBAR",
        ),
        "RC_BM": ConcreteRectangularSection(
            name="RC_BM",
            shape="Rectangular",
            material="CONC",
            depth=0.5,
            bf=0.3,
            cover=0.04,
            top_bars=3,
            bot_bars=2,
            top_bar_dia=0.016,
            bot_bar_dia=0.016,
            rebar_material=beam_material,
        ),
    }
    frame_elements = {
        "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
        "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
        "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="4", node_j="2"),
        "b2": FrameElement(elem_id="b2", elem_tag=4, node_i="2", node_j="5"),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={},
        materials=materials,
        sections=sections,
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments={"c1": "RC_COL", "c2": "RC_COL", "b1": "RC_BM", "b2": "RC_BM"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
        frame_dist_loads=[],
        joint_loads=[],
        units=UNITS,
    )


def _spec(md: SAPModelData, **cfg):
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
            **cfg,
        },
    )
    return mm.rc_joints.get("2")


def test_rc_joint_inferred_when_enabled():
    """The joint is detected and carries the connected members + geometry."""
    spec = _spec(_rc_frame())
    assert spec is not None
    assert spec.node_id == "2"
    assert spec.column_element_id in ("c1", "c2")
    assert {b.element_id for b in spec.beams} == {"b1", "b2"}
    # Joint geometry from the connected sections.
    assert spec.fc == pytest.approx(30.0e6)
    assert spec.width == pytest.approx(0.4)  # column depth (beam-axis extent)
    assert spec.height == pytest.approx(0.5)  # beam depth (column-axis extent)
    assert spec.depth == pytest.approx(0.4)  # column width (out-of-plane)
    # The joint split resolved the four panel-face nodes.
    assert spec.bottom_column_node
    assert spec.top_column_node
    assert spec.left_beam_node
    assert spec.right_beam_node


def test_joint_split_creates_four_face_nodes():
    """The joint node is split into four panel-face nodes and members re-pointed.

    The native ``beamColumnJoint`` element needs four distinct external nodes
    (bottom column, right beam, top column, left beam) at the panel faces, each
    offset from the joint centre by half the panel dimension.
    """
    mm = preprocess_model(
        _rc_frame(),
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    spec = mm.rc_joints["2"]

    # The four face nodes exist, at the expected panel-face coordinates.
    bc = mm.nodes[spec.bottom_column_node]
    tc = mm.nodes[spec.top_column_node]
    lb = mm.nodes[spec.left_beam_node]
    rb = mm.nodes[spec.right_beam_node]
    assert (bc.x, bc.y, bc.z) == pytest.approx((0.0, 0.0, 2.75))  # -height/2
    assert (tc.x, tc.y, tc.z) == pytest.approx((0.0, 0.0, 3.25))  # +height/2
    assert (lb.x, lb.y, lb.z) == pytest.approx((-0.2, 0.0, 3.0))  # -width/2
    assert (rb.x, rb.y, rb.z) == pytest.approx((0.2, 0.0, 3.0))  # +width/2

    # Members are re-pointed onto their face nodes.
    assert mm.frame_elements["c1"].node_j == spec.bottom_column_node
    assert mm.frame_elements["c2"].node_i == spec.top_column_node
    assert mm.frame_elements["b1"].node_j == spec.left_beam_node
    assert mm.frame_elements["b2"].node_i == spec.right_beam_node

    # Each beam records its side of the column.
    by_id = {b.element_id: b for b in spec.beams}
    assert by_id["b1"].side == "left"
    assert by_id["b2"].side == "right"


def test_bar_groups_inferred_from_sections():
    """The three bar groups mirror the connected members' own rebar."""
    spec = _spec(_rc_frame())
    col = spec.column
    assert col.location == "column"
    assert col.nbars == 4  # one extreme face of the column
    assert col.dbar == pytest.approx(0.02)
    assert col.ljoint == pytest.approx(0.5)  # develops across the beam depth
    assert col.fy == pytest.approx(500.0e6)
    assert col.fu == pytest.approx(660.0e6)
    assert col.es == pytest.approx(200.0e9)

    # Both beams (symmetric here) carry the same bottom/top groups.
    for bar in spec.beams:
        top, bot = bar.top, bar.bottom
        assert top.location == "beamTop"
        assert top.nbars == 3
        assert top.dbar == pytest.approx(0.016)
        assert top.ljoint == pytest.approx(0.4)  # develops across the column depth
        assert bot.location == "beamBot"
        assert bot.nbars == 2
        assert bot.dbar == pytest.approx(0.016)
        assert bot.ljoint == pytest.approx(0.4)


def test_asymmetric_beams_use_their_own_bars():
    """Left and right beams with different reinforcement calibrate their own faces.

    The native element has per-face bar-slip springs, so a heavier right beam
    (5 top / 3 bottom @ 20 mm) and a lighter left beam (3 top / 2 bottom @
    16 mm) each contribute their own groups — no single "beam" population is
    assumed (the "more area passes through" rule is a detailing override, not
    an automatic inference).
    """
    md = _rc_frame()
    md.sections["RC_BM2"] = ConcreteRectangularSection(
        name="RC_BM2",
        shape="Rectangular",
        material="CONC",
        depth=0.5,
        bf=0.3,
        cover=0.04,
        top_bars=5,
        bot_bars=3,
        top_bar_dia=0.02,
        bot_bar_dia=0.02,
        rebar_material="REBAR",
    )
    md.frame_assignments["b2"] = "RC_BM2"
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    spec = mm.rc_joints["2"]
    by_id = {b.element_id: b for b in spec.beams}
    left, right = by_id["b1"], by_id["b2"]
    assert left.side == "left"
    assert right.side == "right"
    # b1 (left) keeps the original 3 top / 2 bottom @ 16 mm.
    assert left.top.nbars == 3
    assert left.top.dbar == pytest.approx(0.016)
    assert left.bottom.nbars == 2
    # b2 (right) uses its own 5 top / 3 bottom @ 20 mm.
    assert right.top.nbars == 5
    assert right.top.dbar == pytest.approx(0.02)
    assert right.bottom.nbars == 3
    # Both still develop across the shared column depth.
    assert left.top.ljoint == pytest.approx(0.4)
    assert right.top.ljoint == pytest.approx(0.4)


def test_rc_joints_default_off():
    """Without the config gate, no joint specs are produced."""
    mm = preprocess_model(_rc_frame(), {"split_elements": False})
    assert mm.rc_joints == {}


def test_joint_panel_zone_defaults_to_shear_panel_tier():
    """A parsed panel-zone assignment defaults the joint to the Level 2 tier.

    ``joint_panel_zones`` (from ``JOINT PANEL ZONE ASSIGNMENTS``) activates the
    joint *without* the global ``joint_model`` config, at the ``shear_panel``
    tier — the imported file's panel-zone is a Level 2 signal.
    """
    md = _rc_frame()
    md.joint_panel_zones = {"2": JointPanelZone(pz_from="elastic")}
    mm = preprocess_model(md, {"split_elements": False, "joint_shear_panel": _SHEAR_PANEL})
    spec = mm.rc_joints["2"]
    assert spec.tier == "shear_panel"


def test_joint_panel_zone_overridden_by_global_config():
    """The global ``joint_model`` config wins over the parsed panel-zone signal."""
    md = _rc_frame()
    md.joint_panel_zones = {"2": JointPanelZone(pz_from="elastic")}
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    assert mm.rc_joints["2"].tier == "lowes_altoontash"


def test_fu_and_esh_fallbacks():
    """Missing ``Fu`` falls back to ``rebar_fu_factor`` × ``fy``; ``esh`` to ratio × ``es``."""
    spec = _spec(_rc_frame(rebar_fu=0.0))
    assert spec.column.fu == pytest.approx(1.5 * 500.0e6)
    assert spec.column.esh == pytest.approx(0.002 * 200.0e9)


def test_rebar_fy_override_precedes_material():
    """``rebar_Fy_override`` (SI Pa) wins over the section's rebar material."""
    spec = _spec(_rc_frame(), rebar_Fy_override=600.0e6)
    assert spec.column.fy == pytest.approx(600.0e6)
    assert spec.beams[0].top.fy == pytest.approx(600.0e6)


def test_non_rc_beam_skips_joint():
    """A steel beam on an RC column is not an RC joint — it is skipped."""
    md = _rc_frame()
    md.sections["RC_BM"] = ISection(
        name="RC_BM",
        shape="I/Wide Flange",
        material="CONC",
        depth=0.5,
        bf=0.3,
        tf=0.02,
        tw=0.01,
        A=1.2e-2,
        I33=5.0e-4,
        I22=9.0e-5,
        J=2.0e-6,
    )
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "lowes_altoontash"})
    assert mm.rc_joints == {}


def test_missing_rebar_skips_joint():
    """A joint whose column carries no rebar is skipped, not silently zeroed.

    An `.s2k`/`.e2k` without `CONCRETE COLUMN/BEAM` reinforcement leaves
    `top_bars`/`bot_bars` at zero; there is no geometric default (only the
    strength defaults), so the joint is skipped with a warning until rebar is
    assigned (a rebar-assignment step).
    """
    md = _rc_frame()
    sec = md.sections["RC_COL"]
    sec.top_bars = 0
    sec.bot_bars = 0
    sec.top_bar_dia = 0.0
    sec.bot_bar_dia = 0.0
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "lowes_altoontash"})
    assert mm.rc_joints == {}


def test_builder_emits_native_joint():
    """The builder emits the native ``beamColumnJoint`` from the spec (8+4+1 springs)."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md = _rc_frame()
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    spec = mm.rc_joints["2"]

    tag_to_name = {}
    joint_calls = []
    _orig_mat = ops.uniaxialMaterial
    _orig_elem = ops.element

    def _rec_mat(*args):
        if args and isinstance(args[1], int):
            tag_to_name[args[1]] = args[0]
        _orig_mat(*args)

    def _rec_elem(*args):
        if args and args[0] == "beamColumnJoint":
            joint_calls.append(args)
        _orig_elem(*args)

    ops.uniaxialMaterial = _rec_mat
    ops.element = _rec_elem
    try:
        # The envelope lives only in the preprocess config; the builder reads it
        # off the frozen spec (mesh-only envelope handoff).
        AnalysisBuilder(
            mm,
            {"create_fiber_sections": True, "verbose": False},
        ).build_domain()
    finally:
        ops.uniaxialMaterial = _orig_mat
        ops.element = _orig_elem
        ops.wipe()

    assert len(joint_calls) == 1
    i, j, k, lnode = joint_calls[0][2:6]
    mats = list(joint_calls[0][6:])
    assert len(mats) == 13
    assert (i, j, k, lnode) == (
        mm.nodes[spec.bottom_column_node].node_tag,
        mm.nodes[spec.right_beam_node].node_tag,
        mm.nodes[spec.top_column_node].node_tag,
        mm.nodes[spec.left_beam_node].node_tag,
    )
    names = [tag_to_name[t] for t in mats]
    assert names.count("BarSlip") == 8
    assert names.count("Elastic") == 4
    assert names.count("Pinching4") == 1


def test_joint3d_tier_creates_six_faces_and_peak_moment():
    """The ``joint3d`` tier splits the joint into six faces and resolves the KLS peak.

    The bidirectional ``Joint3D`` element needs the four in-plane face nodes plus
    the two empty ±Y (out-of-plane) faces, and carries a positive Kim–LaFave–Song
    peak moment (no ``joint_shear_panel`` envelope is required).
    """
    mm = preprocess_model(_rc_frame(), {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]
    assert spec.tier == "joint3d"

    # The two ±Y faces sit at ±depth/2 (0.4/2 = 0.2) along the out-of-plane axis.
    assert spec.neg_y_face_node and spec.pos_y_face_node
    ny = mm.nodes[spec.neg_y_face_node]
    py = mm.nodes[spec.pos_y_face_node]
    assert (ny.x, ny.y, ny.z) == pytest.approx((0.0, -0.2, 3.0))
    assert (py.x, py.y, py.z) == pytest.approx((0.0, 0.2, 3.0))

    # The KLS peak moment is positive (beam rebar → BI → τ_max → M_peak).
    assert spec.joint3d_peak_moment > 0


def _six_face_frame() -> SAPModelData:
    """The one-joint :func:`_rc_frame` with two ±Y transverse beams added (six faces)."""
    md = _rc_frame()
    md.nodes["6"] = Node("6", 6, 0.0, -1.0, 3.0)
    md.nodes["7"] = Node("7", 7, 0.0, 1.0, 3.0)
    md.frame_elements["t1"] = FrameElement(elem_id="t1", elem_tag=5, node_i="6", node_j="2")
    md.frame_elements["t2"] = FrameElement(elem_id="t2", elem_tag=6, node_i="2", node_j="7")
    md.frame_assignments["t1"] = "RC_BM"
    md.frame_assignments["t2"] = "RC_BM"
    return md


def test_joint3d_tier_repoints_transverse_beams_onto_the_y_faces():
    """A six-face cruciform (2 columns + 2 beams + 2 transverse beams) re-points the ±Y members."""
    mm = preprocess_model(_six_face_frame(), {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]
    assert spec.tier == "joint3d"
    # The ±Y faces exist and the transverse members frame into them.
    assert spec.neg_y_face_node and spec.pos_y_face_node
    assert mm.frame_elements["t1"].node_j == spec.neg_y_face_node
    assert mm.frame_elements["t2"].node_i == spec.pos_y_face_node
    # The in-plane members are untouched (still the left/right beam faces).
    assert mm.frame_elements["b1"].node_j == spec.left_beam_node
    assert mm.frame_elements["b2"].node_i == spec.right_beam_node


def test_joint3d_peak_moment_matches_kls():
    """The KLS peak moment is τ_max · V_joint for the inferred beam BI."""
    import math

    from fea_toolkit.capacity.kim_lafave_song import (
        joint_shear_equivalent_moment,
        joint_shear_stress_pa,
    )

    spec = _spec(_rc_frame(), joint_model="joint3d")

    # Beam: 5 Ø16 (3 top + 2 bottom), gross 0.3 × 0.5, fy 500 MPa, fc 30 MPa.
    a_s = 5 * math.pi / 4.0 * 0.016**2
    bi = (a_s / (0.3 * 0.5)) * (500.0e6 / 30.0e6)
    tau = joint_shear_stress_pa(30.0e6, bi, "interior")
    expected = joint_shear_equivalent_moment(tau, 0.4 * 0.5 * 0.4)
    assert spec.joint3d_peak_moment == pytest.approx(expected, rel=1e-9)


def test_builder_emits_joint3d():
    """The builder emits the bidirectional ``Joint3D`` from the spec (3 EPP springs)."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md = _rc_frame()
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]

    joint3d_calls = []
    mat_calls = []
    _orig_elem = ops.element
    _orig_mat = ops.uniaxialMaterial

    def _rec_mat(*args):
        if args and isinstance(args[1], int):
            mat_calls.append(args)
        _orig_mat(*args)

    def _rec_elem(*args):
        if args and args[0] == "Joint3D":
            # Record only — construction is gated on the upstream binding fix.
            joint3d_calls.append(args)
        else:
            _orig_elem(*args)

    ops.element = _rec_elem
    ops.uniaxialMaterial = _rec_mat
    try:
        AnalysisBuilder(mm, {"create_fiber_sections": True, "verbose": False}).build_domain()
    finally:
        ops.element = _orig_elem
        ops.uniaxialMaterial = _orig_mat
        ops.wipe()

    assert len(joint3d_calls) == 1
    args = joint3d_calls[0]
    # element("Joint3D", tag, n1..n6, centre_tag, mat1, mat2, mat3, LrgDsp)
    assert args[2:8] == (
        mm.nodes[spec.left_beam_node].node_tag,
        mm.nodes[spec.right_beam_node].node_tag,
        mm.nodes[spec.neg_y_face_node].node_tag,
        mm.nodes[spec.pos_y_face_node].node_tag,
        mm.nodes[spec.bottom_column_node].node_tag,
        mm.nodes[spec.top_column_node].node_tag,
    )
    assert args[12] == 0  # no-damage flag
    spring_mats = list(args[9:12])
    assert len(spring_mats) == 3
    steel01 = [m for m in mat_calls if m[0] == "Steel01" and m[1] in spring_mats]
    assert len(steel01) == 3
    # Each spring is EPP (b = 0), seeded at the KLS peak moment.
    for _name, _tag, fy, _e0, b in steel01:
        assert fy == pytest.approx(spec.joint3d_peak_moment)
        assert b == 0.0


def test_face_nodes_inherit_joint_restraint():
    """The four panel-face nodes inherit the joint node's restraint.

    A planar RC frame restrains the out-of-plane DOFs (UY/RX/RZ) at every node,
    including the joint.  The joint split's four face nodes are *new* nodes, so
    without inheritance they would be un-restrained and the stiffness matrix
    singular (the pushover would never converge).
    """
    md = _rc_frame()
    md.restraints = {"2": Restraint([0, 1, 0, 1, 0, 1])}
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    spec = mm.rc_joints["2"]
    for nid in (
        spec.bottom_column_node,
        spec.top_column_node,
        spec.left_beam_node,
        spec.right_beam_node,
    ):
        assert mm.restraints[nid].dofs == [0, 1, 0, 1, 0, 1]


def test_missing_envelope_rejects_lowes_altoontash():
    """A Pinching4-tier joint without a ``joint_shear_panel`` envelope is rejected.

    Splitting the joint without an envelope would re-point the members onto face
    nodes that no joint element then connects (a singular matrix), so the
    Preprocessor rejects it with an actionable error instead.
    """
    with pytest.raises(ValueError, match="joint_shear_panel envelope"):
        preprocess_model(_rc_frame(), {"split_elements": False, "joint_model": "lowes_altoontash"})


def test_missing_envelope_rejects_shear_panel():
    """A panel-zone-assigned (``shear_panel``) joint without an envelope is rejected too."""
    md = _rc_frame()
    md.joint_panel_zones = {"2": JointPanelZone(pz_from="elastic")}
    with pytest.raises(ValueError, match="joint_shear_panel envelope"):
        preprocess_model(md, {"split_elements": False})


def test_joint_with_load_keeps_joint_node():
    """A joint node carrying a load survives the split (it is not orphaned)."""
    md = _rc_frame()
    md.joint_loads = [JointLoad(pattern="P1", node_id="2", fx=1000.0)]
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    # Retained by the joint-load retention in the orphan-node pass.
    assert "2" in mm.nodes


@joint3d_build
def test_builder_ties_joint_node_to_bottom_face():
    """A retained joint node is tied to the bottom column face via a stiff link."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md = _rc_frame()
    md.joint_loads = [JointLoad(pattern="P1", node_id="2", fx=1000.0)]
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]

    elem_calls = []
    _orig = ops.element

    def _rec(*args):
        if args and args[0] == "elasticBeamColumn":
            elem_calls.append(args)
        _orig(*args)

    ops.element = _rec
    try:
        AnalysisBuilder(mm, {"create_fiber_sections": False, "verbose": False}).build_domain()
    finally:
        ops.element = _orig
        ops.wipe()

    j_tag = mm.nodes["2"].node_tag
    face_tag = mm.nodes[spec.bottom_column_node].node_tag
    # One elasticBeamColumn tie links the joint node to the bottom face.
    tie = [c for c in elem_calls if (c[2], c[3]) == (j_tag, face_tag)]
    assert len(tie) == 1


@joint3d_build
def test_joint_load_reaches_frame_reactions_balance():
    """A joint load applied at the split joint reaches the frame (reactions balance)."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md = _rc_frame()
    # Planar X-Z frame: out-of-plane (uy, rx, rz) fixed everywhere; base pinned;
    # beam tips roller (uz + out-of-plane).
    for nid in ("1", "2", "3", "4", "5"):
        md.restraints[nid] = Restraint(dofs=[0, 1, 0, 1, 0, 1])
    md.restraints["1"] = Restraint(dofs=[1, 1, 1, 1, 0, 1])
    md.restraints["4"] = Restraint(dofs=[0, 1, 1, 1, 0, 1])
    md.restraints["5"] = Restraint(dofs=[0, 1, 1, 1, 0, 1])
    # The joint load also *retains* the joint node through the orphan pass.
    md.joint_loads = [JointLoad(pattern="P1", node_id="2", fz=-1000.0)]

    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    # Fiber sections (not elastic): the elastic GJ=0 members are singular in 3D.
    ops.wipe()
    AnalysisBuilder(mm, {"create_fiber_sections": True, "verbose": False}).build_domain()
    try:
        j_tag = mm.nodes["2"].node_tag
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(j_tag, 0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("Plain")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-6, 50)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
        ops.reactions()
        total_fz = sum(ops.nodeReaction(t, 3) for t in ops.getNodeTags())
        assert total_fz == pytest.approx(1000.0, rel=1e-5)
    finally:
        ops.wipe()


def test_joint_split_folds_carried_end_offset():
    """A carried member end offset is reduced by the panel extent (P65)."""
    md = _rc_frame()
    # The bottom column's J-end (at the joint) carries a 0.3 rigid end offset.
    md.frame_end_offsets = {"c1": FrameEndOffset(end_j=0.3)}
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]
    # The face still sits half the panel (0.25) from the joint centre.
    assert mm.nodes[spec.bottom_column_node].z == pytest.approx(2.75)
    # The carried offset is reduced by the panel extent (0.3 - 0.25 = 0.05),
    # so the panel and the rigid zone each apply once.  The far end is untouched.
    off = mm.frame_end_offsets["c1"]
    assert off.end_j == pytest.approx(0.05)
    assert off.end_i == 0.0


def test_joint_split_subsumes_small_carried_offset():
    """A carried offset smaller than the panel is subsumed (reduced to zero)."""
    md = _rc_frame()
    md.frame_end_offsets = {"c1": FrameEndOffset(end_j=0.1)}
    mm = preprocess_model(md, {"split_elements": False, "joint_model": "joint3d"})
    spec = mm.rc_joints["2"]
    assert mm.nodes[spec.bottom_column_node].z == pytest.approx(2.75)
    assert mm.frame_end_offsets["c1"].end_j == pytest.approx(0.0)


def test_rigid_tier_applies_end_zones_at_selected_joint():
    """``set_joint_model(tier="rigid")`` applies Level-1 end zones at the joint (P64)."""
    from fea_toolkit.model.sap_data import OVERRIDE_JOINT_MODEL, ModellingOverride

    md = _rc_frame()
    md.modelling_overrides = [
        ModellingOverride(
            kind=OVERRIDE_JOINT_MODEL,
            params={"tier": "rigid", "bond": "strong", "bars": {}},
            selection="node=2",
        )
    ]
    mm = preprocess_model(md, {"split_elements": False})
    # The rigid tier emits no joint element, but the joint's members carry
    # rigid end zones (0.5 factor × the intersecting member's depth).
    assert mm.rc_joints == {}
    col = mm.frame_end_offsets["c1"]
    assert col.end_j == pytest.approx(0.5 * 0.5)  # 0.25 (beam depth)
    assert col.end_i == 0.0  # far (base) end untouched
    beam = mm.frame_end_offsets["b1"]
    assert beam.end_j == pytest.approx(0.5 * 0.4)  # 0.2 (column depth)


# ── Cruciform → four tiers (end-to-end) ────────────────────────────────

#: The four joint tiers one cruciform can be modelled with, and the joint
#: element each emits (``None`` = no joint element — rigid end zones only).
_JOINT_TIERS = [
    ("rigid", None),
    pytest.param("joint3d", "Joint3D", marks=joint3d_build),
    ("shear_panel", "zeroLength"),
    ("lowes_altoontash", "beamColumnJoint"),
]


def _tier_model(tier: str) -> SAPModelData:
    """The one-joint cruciform scoped to one tier (rigid needs an override)."""
    md = _rc_frame()
    if tier == "rigid":
        from fea_toolkit.model.sap_data import OVERRIDE_JOINT_MODEL, ModellingOverride

        md.modelling_overrides = [
            ModellingOverride(
                kind=OVERRIDE_JOINT_MODEL,
                params={"tier": "rigid", "bond": "strong", "bars": {}},
                selection="node=2",
            )
        ]
    return md


def _tier_config(tier: str) -> dict:
    cfg: dict = {"split_elements": False}
    if tier != "rigid":
        cfg["joint_model"] = tier
    if tier in ("shear_panel", "lowes_altoontash"):
        cfg["joint_shear_panel"] = _SHEAR_PANEL
    return cfg


@pytest.mark.parametrize("tier, joint_elem", _JOINT_TIERS)
def test_cruciform_to_joint_tier(tier, joint_elem):
    """One cruciform preprocesses and builds to each joint tier's OpenSees model."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    mm = preprocess_model(_tier_model(tier), _tier_config(tier))

    # Preprocess: the tier's spec (or the rigid end zones for the rigid tier).
    if tier == "rigid":
        assert mm.rc_joints == {}
        assert mm.frame_end_offsets  # Level-1 end zones applied
    else:
        spec = mm.rc_joints["2"]
        assert spec.tier == tier
        assert spec.bottom_column_node and spec.top_column_node
        assert spec.left_beam_node and spec.right_beam_node

    # Build: the tier's joint element (or none for the rigid tier).
    joint_calls = []
    _orig = ops.element

    def _rec(*args):
        if args and args[0] in ("Joint3D", "zeroLength", "beamColumnJoint"):
            joint_calls.append(args[0])
        _orig(*args)

    ops.element = _rec
    ops.wipe()
    try:
        # The envelope lives only in the preprocess config; the builder reads it
        # off the frozen spec (mesh-only envelope handoff).
        AnalysisBuilder(mm, {"create_fiber_sections": True, "verbose": False}).build_domain()
    finally:
        ops.element = _orig
        ops.wipe()

    assert joint_calls == ([] if joint_elem is None else [joint_elem])


def test_fiber_section_zero_torsion_warns():
    """A fiber section without a torsion constant warns instead of failing opaquely.

    A directly-constructed section that leaves ``J`` at zero is emitted with
    ``-GJ 0.0``, which makes force-based elements fail ("could not invert
    flexibility") and leaves the torsion DOF singular in 3D.  The builder should
    surface this as a warning rather than let OpenSees fail silently.
    """
    import openseespy.opensees as ops

    from fea_toolkit.io.log import PipelineLog
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    mm = preprocess_model(_rc_frame(), {"split_elements": False})
    log = PipelineLog(collect=True, _stdout=False)
    ops.wipe()
    try:
        AnalysisBuilder(
            mm,
            {"create_fiber_sections": True, "use_elastic_sections": False, "verbose": False},
            log=log,
        ).build_domain()
    finally:
        ops.wipe()
    warnings = [e["msg"] for e in log._entries if e["level"] == "WARN"]
    assert any("torsion" in w for w in warnings)


# ── Clear-span guard on the joint-face split ───────────────────────────


def _two_joint_frame(delta: float) -> SAPModelData:
    """Two stacked RC joints sharing one column, *delta* apart along z.

    Joint ``"2"`` (lower) and joint ``"B"`` (upper) are separated by *delta*;
    column ``c2`` spans between them and is trimmed by half the beam depth
    (0.25) at **both** ends, so a *delta* below 0.5 leaves it no clear span.
    Each joint also carries two columns and two in-plane beams, so both resolve
    as interior cruciforms.
    """
    md = _rc_frame()
    zb = 3.0 + delta
    md.nodes["B"] = Node("B", 6, 0.0, 0.0, zb)
    md.nodes["3"] = Node("3", 3, 0.0, 0.0, zb + 3.0)  # top column tip
    md.nodes["6"] = Node("6", 7, -3.0, 0.0, zb)  # left beam of joint B
    md.nodes["7"] = Node("7", 8, 3.0, 0.0, zb)  # right beam of joint B
    md.frame_elements["c2"] = FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="B")
    md.frame_elements["c3"] = FrameElement(elem_id="c3", elem_tag=3, node_i="B", node_j="3")
    md.frame_elements["bB1"] = FrameElement(elem_id="bB1", elem_tag=6, node_i="6", node_j="B")
    md.frame_elements["bB2"] = FrameElement(elem_id="bB2", elem_tag=7, node_i="B", node_j="7")
    md.frame_assignments["c3"] = "RC_COL"
    md.frame_assignments["bB1"] = "RC_BM"
    md.frame_assignments["bB2"] = "RC_BM"
    return md


def test_joint_split_rejects_short_beam_no_clear_span():
    """A beam shorter than the panel half-width is rejected before re-pointing.

    The joint-face split trims half the column depth (0.2) from each in-plane
    beam; a left beam only 0.15 long would re-point onto a face node *past* its
    far endpoint, leaving a zero/negative clear span.  The Preprocessor rejects
    the whole joint rather than emit a degenerate member.
    """
    md = _rc_frame()
    md.nodes["4"] = Node("4", 4, -0.15, 0.0, 3.0)  # b1 far end, 0.15 from joint
    with pytest.raises(ValueError, match=r"member 'b1'.*no clear span"):
        preprocess_model(
            md,
            {
                "split_elements": False,
                "joint_model": "lowes_altoontash",
                "joint_shear_panel": _SHEAR_PANEL,
            },
        )


def test_joint_split_preserves_valid_single_end_trim():
    """A beam longer than its single-end trim keeps its positive clear span."""
    md = _rc_frame()
    md.nodes["4"] = Node("4", 4, -0.25, 0.0, 3.0)  # b1 far end, 0.25 from joint
    mm = preprocess_model(
        md,
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    spec = mm.rc_joints["2"]
    face = mm.nodes[spec.left_beam_node]
    assert face.x == pytest.approx(-0.2)
    # The re-pointed beam still spans a positive 0.05 clear span to its far end.
    assert mm.frame_elements["b1"].node_j == spec.left_beam_node
    assert face.x - mm.nodes["4"].x == pytest.approx(0.05)


def test_joint_split_rejects_shared_member_consumed_by_two_joints():
    """A member trimmed at *both* ends by two joints is rejected when it collapses.

    The shared column ``c2`` is re-pointed at its lower end by joint ``"2"`` and
    at its upper end by joint ``"B"`` — two face nodes with **distinct** IDs that
    would land at the same coordinate when ``delta`` (0.4) is below the sum of the
    two 0.25 trims.  The clear-span guard is coordinate-based, so it rejects the
    collapse even though the two rewritten endpoints never share an ID.
    """
    with pytest.raises(ValueError, match=r"member 'c2'.*no clear span"):
        preprocess_model(
            _two_joint_frame(0.4),
            {
                "split_elements": False,
                "joint_model": "lowes_altoontash",
                "joint_shear_panel": _SHEAR_PANEL,
            },
        )


def test_two_joint_split_preserves_valid_shared_clear_span():
    """A shared column longer than the two trims keeps a positive clear span."""
    mm = preprocess_model(
        _two_joint_frame(0.6),
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": _SHEAR_PANEL,
        },
    )
    assert set(mm.rc_joints) == {"2", "B"}
    c2 = mm.frame_elements["c2"]
    a_top = mm.rc_joints["2"].top_column_node
    b_bot = mm.rc_joints["B"].bottom_column_node
    assert c2.node_i == a_top
    assert c2.node_j == b_bot
    # The shared column spans 0.1 between the two joints' face nodes (0.6 − 0.5).
    assert mm.nodes[b_bot].z - mm.nodes[a_top].z == pytest.approx(0.1)
