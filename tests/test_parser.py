"""Tests for the SAP2000 parser (``fea_toolkit.io.s2k_parser``).

Covers table parsing, area/frame loads, cardinal points, frame end
offsets, section geometry (depth/width) and section stiffness modifiers.
"""

import json
import warnings
from pathlib import Path

import pytest

from fea_toolkit.io.s2k_parser import SAP2000Parser
from fea_toolkit.model.sap_data import (
    AreaElement,
    AreaGravityLoad,
    AreaUniformLoad,
    BoxSection,
    ChannelSection,
    CircularSection,
    ConcreteCircularSection,
    ConcreteRectangularSection,
    FrameElement,
    FrameEndOffset,
    FramePointLoad,
    GravityLoad,
    ISection,
    Node,
    PipeSection,
    RectangularSection,
    Section,
    ShellSection,
)

# Path to test fixtures
FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_S2K = FIXTURES / "sample.s2k"
SAMPLE_AREAS_JSON = FIXTURES / "sample_areas.json"


def test_parse_sample():
    """Test parsing of a sample .s2k file."""
    parser = SAP2000Parser(SAMPLE_S2K)
    parser.parse()
    assert parser._raw_tables is not None
    assert len(parser._raw_tables) > 0


def test_get_model_data():
    """Test conversion to SAPModelData."""
    parser = SAP2000Parser(SAMPLE_S2K)
    parser.parse()
    model = parser.get_model_data()
    assert model.nodes is not None
    assert model.program == "SAP2000"
    # Add more assertions based on your sample content


def test_parse_returns_self_for_chaining():
    """``parse()`` returns the parser so the canonical one-liner works.

    Regression test: the documented pipeline
    ``SAP2000Parser(path).parse().get_model_data()`` previously raised
    ``AttributeError`` because ``parse()`` returned ``None``.
    """
    parser = SAP2000Parser(SAMPLE_S2K)
    assert parser.parse() is parser

    # The full chained form used throughout the docs must work.
    model = SAP2000Parser(SAMPLE_S2K).parse().get_model_data()
    assert model.nodes is not None


def test_get_model_data_before_parse_raises():
    """``get_model_data()`` before ``parse()`` raises a clear error.

    Regression test: an un-parsed parser silently produced an empty
    ``SAPModelData`` (0 nodes / 0 frames), a classic fail-silent trap.
    """
    parser = SAP2000Parser("does-not-need-to-exist.s2k")
    with pytest.raises(RuntimeError, match="call parse"):
        parser.get_model_data()


def test_get_model_data_accepts_empty_tables(tmp_path):
    """A loaded-but-empty table set is not treated as "not loaded".

    ``_raw_tables`` uses ``None`` as the "never loaded" sentinel, so a source
    that parses to zero tables (``{}``) must still build a model rather than
    raise the "call parse()" RuntimeError.
    """
    empty = tmp_path / "empty.s2k"
    empty.write_text("")
    parser = SAP2000Parser(empty).parse()
    assert parser.raw_tables == {}
    md = parser.get_model_data()
    assert md.nodes == {}
    assert md.frame_elements == {}


def test_parse_from_example(tmp_path):
    """Test parsing using the built-in example content."""
    from fea_toolkit.io.s2k_parser import SAP2000Parser

    example_content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "PROGRAM CONTROL"
   ProgramName=SAP2000   Version=26.2.0
TABLE:  "JOINT COORDINATES"
   Joint=1   XorR=0   Y=0   Z=0
   Joint=2   XorR=5   Y=0   Z=0
"""
    s2k_file = tmp_path / "example.s2k"
    s2k_file.write_text(example_content)

    parser = SAP2000Parser(s2k_file)
    parser.parse()
    assert "JOINT COORDINATES" in parser._raw_tables
    assert len(parser._raw_tables["JOINT COORDINATES"]) == 2

    # Verify ID (str) vs Tag (int) assignment
    model = parser.get_model_data()
    node1 = model.nodes.get("1")
    assert node1 is not None
    assert node1.node_id == "1"  # string SAP2000 label
    assert node1.node_tag == 1  # integer OpenSees tag
    node2 = model.nodes.get("2")
    assert node2 is not None
    assert node2.node_id == "2"
    assert node2.node_tag == 2


def test_parse_joint_added_mass_assignments(tmp_path):
    """``JOINT ADDED MASS ASSIGNMENTS`` populates translational + rotational mass."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=0   Z=0
TABLE:  "JOINT ADDED MASS ASSIGNMENTS"
   Joint=1   CoordSys=Global   Mass1=10   Mass2=10   Mass3=10   MMI1=1.5   MMI2=2.5   MMI3=3.5
   Joint=2   CoordSys=Global   Mass1=20   Mass2=20   Mass3=20
"""
    s2k = tmp_path / "test_added_mass.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()

    assert md.added_masses == {"1": 10.0, "2": 20.0}
    # Joint 2 has no moment columns, so it stays out of the rotational map.
    assert md.added_rotational_masses == {"1": (1.5, 2.5, 3.5)}
    # Both rows are Global, so the coord-sys map stays empty.
    assert md.added_rotational_mass_coord_sys == {}


def test_parse_joint_panel_zone_assignments(tmp_path):
    """``JOINT PANEL ZONE ASSIGNMENTS`` populates ``joint_panel_zones``."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=0   Z=0
TABLE:  "JOINT PANEL ZONE ASSIGNMENTS"
   Joint=1   PZFrom=Elastic   DoublerPl=0.01   MajorStiff=0   MinorStiff=0   PZLink=""
   Joint=2   PZFrom=User   DoublerPl=0   MajorStiff=1200   MinorStiff=800   PZLink=""
"""
    s2k = tmp_path / "panel_zones.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()

    assert set(md.joint_panel_zones) == {"1", "2"}
    assert md.joint_panel_zones["1"].pz_from == "elastic"
    assert md.joint_panel_zones["1"].doubler_plate == pytest.approx(0.01)
    assert md.joint_panel_zones["2"].pz_from == "user"
    assert md.joint_panel_zones["2"].major_stiffness == pytest.approx(1200.0)
    assert md.joint_panel_zones["2"].minor_stiffness == pytest.approx(800.0)


def test_parse_joint_added_mass_coord_sys(tmp_path):
    """A non-``Global`` rotational-mass assignment is recorded for the builder."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=0   Z=0
TABLE:  "JOINT ADDED MASS ASSIGNMENTS"
   Joint=1   CoordSys=Global   Mass1=10   Mass2=10   Mass3=10   MMI1=1.5   MMI2=2.5   MMI3=3.5
   Joint=2   CoordSys=Local   Mass1=20   Mass2=20   Mass3=20   MMI1=4   MMI2=5   MMI3=6
"""
    s2k = tmp_path / "test_added_mass_coord_sys.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert md.added_rotational_masses == {"1": (1.5, 2.5, 3.5)}
    # Node 2's inertia is non-Global, so it is dropped from the mass and its
    # coordinate system is recorded for the builder to warn about.
    assert md.added_rotational_mass_coord_sys == {"2": "Local"}


def test_parse_joint_added_mass_mixed_coord_sys(tmp_path):
    """A joint with both Global and non-Global inertia keeps only the Global part."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
TABLE:  "JOINT ADDED MASS ASSIGNMENTS"
   Joint=1   CoordSys=Global   Mass1=10   Mass2=10   Mass3=10   MMI1=1   MMI2=2   MMI3=3
   Joint=1   CoordSys=Local   Mass1=0   Mass2=0   Mass3=0   MMI1=4   MMI2=5   MMI3=6
"""
    s2k = tmp_path / "test_added_mass_mixed_coord_sys.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    # The Global contribution is preserved; the Local contribution is dropped.
    assert md.added_rotational_masses == {"1": (1.0, 2.0, 3.0)}
    assert md.added_rotational_mass_coord_sys == {"1": "Local"}


def test_joint_added_mass_differing_directional_masses_warn(tmp_path, caplog):
    """Anisotropic joint mass collapses to ``Mass1`` with a warning."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
TABLE:  "JOINT ADDED MASS ASSIGNMENTS"
   Joint=1   CoordSys=Global   Mass1=10   Mass2=12   Mass3=10
"""
    s2k = tmp_path / "test_added_mass_warn.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()

    assert md.added_masses == {"1": 10.0}
    assert "differing directional masses" in caplog.text


def test_parse_joint_added_mass_non_numeric_does_not_abort(tmp_path):
    """A non-numeric mass cell reads as 0.0 rather than aborting the parse."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=0   Z=0
TABLE:  "JOINT ADDED MASS ASSIGNMENTS"
   Joint=1   CoordSys=Global   Mass1=abc   Mass2=10   Mass3=10
   Joint=2   CoordSys=Global   Mass1=20   Mass2=20   Mass3=20
"""
    s2k = tmp_path / "test_added_mass_bad.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert md.added_masses == {"1": 0.0, "2": 20.0}


def test_parse_area_gravity_loads(tmp_path):
    """Parse AREA LOADS - GRAVITY table."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA LOADS - GRAVITY"
   Area=1   LoadPat="DEAD"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1
   Area=2   LoadPat="DEAD"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1.05
   Area=1   LoadPat="SDL"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1
"""
    s2k = tmp_path / "test_area_grav.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert len(md.area_gravity_loads) == 3
    # Check first record
    agl = md.area_gravity_loads[0]
    assert isinstance(agl, AreaGravityLoad)
    assert agl.area_id == "1"
    assert agl.pattern == "DEAD"
    assert agl.multiplier_z == -1.0
    # Check second record (non-standard multiplier)
    assert md.area_gravity_loads[1].multiplier_z == -1.05
    # Check third record (different pattern)
    assert md.area_gravity_loads[2].pattern == "SDL"
    assert md.area_gravity_loads[2].area_id == "1"


def test_parse_frame_gravity_loads(tmp_path):
    """Parse FRAME LOADS - GRAVITY table."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "FRAME LOADS - GRAVITY"
   Frame=5   LoadPat="DEAD"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0   MultiplierZ=-1.05
   Frame=10   LoadPat="DEAD"   CoordSys=GLOBAL   MultiplierX=0   MultiplierY=0.1   MultiplierZ=-1
"""
    s2k = tmp_path / "test_frame_grav.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert len(md.frame_gravity_loads) == 2
    gl = md.frame_gravity_loads[0]
    assert isinstance(gl, GravityLoad)
    assert gl.frame_id == "5"
    assert gl.pattern == "DEAD"
    assert gl.multiplier_z == -1.05
    assert gl.multiplier_x == 0.0
    # Second: has Y multiplier
    assert md.frame_gravity_loads[1].multiplier_y == 0.1


def test_parse_frame_point_loads(tmp_path):
    """Parse FRAME LOADS - POINT table (concentrated loads on frames)."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "FRAME LOADS - POINT"
   Frame=5   LoadPat="DEAD"   CoordSys=GLOBAL   Type=Force   Dir=Gravity   DistType=RelDist   RelDist=0.5   AbsDist=2.54   F=-100
   Frame=7   LoadPat="WIND"   CoordSys=GLOBAL   Type=Force   Dir=2   DistType=RelDist   RelDist=0.25   AbsDist=1.0   Value=250
"""
    s2k = tmp_path / "test_frame_point.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert len(md.frame_point_loads) == 2
    pl = md.frame_point_loads[0]
    assert isinstance(pl, FramePointLoad)
    assert pl.frame_id == "5"
    assert pl.pattern == "DEAD"
    assert pl.direction == "Gravity"
    assert pl.load_type == "Force"
    assert pl.value == -100.0
    assert pl.rdist == 0.5
    assert pl.dist == 2.54
    # A numeric local Dir=2 maps to the toolkit's "LocalY" vocabulary, and the
    # value column is read defensively (here "Value" rather than "F").
    assert md.frame_point_loads[1].direction == "LocalY"
    assert md.frame_point_loads[1].value == 250.0


def test_parse_frame_distributed_loads_normalise_direction(tmp_path):
    """Numeric local ``Dir`` in FRAME LOADS - DISTRIBUTED maps to LocalX/Y/Z."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "FRAME LOADS - DISTRIBUTED"
   Frame=1   LoadPat=Live   CoordSys=Local   Type=Force   Dir=2   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10
   Frame=2   LoadPat=Live   CoordSys=Local   Type=Force   Dir=LocalY   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10
   Frame=3   LoadPat=Live   CoordSys=Local   Type=Force   Dir=2.0   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10
"""
    s2k = tmp_path / "test_dist_dir.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert [ld.direction for ld in md.frame_dist_loads] == ["LocalY", "LocalY", "LocalY"]


def test_parse_link_connectivity(tmp_path):
    """CONNECTIVITY - LINK is parsed into SAPModelData.link_connectivity."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
   Link=ISO_2   JointI=3   JointJ=4
"""
    s2k = tmp_path / "test_link.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert [(link.link_id, link.node_i, link.node_j) for link in md.link_connectivity] == [
        ("ISO_1", "1", "2"),
        ("ISO_2", "3", "4"),
    ]


def test_parse_link_connectivity_grounded(tmp_path):
    """A single-joint (grounded) link with no ``JointJ`` is retained.

    SAP2000 omits the ``JointJ`` column for a link connected to ground, so the
    link must survive parsing with ``node_j=""``.
    """
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=GAP1   JointI=1
   Link=ISO_2   JointI=3   JointJ=4
"""
    s2k = tmp_path / "test_link_grounded.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert [(link.link_id, link.node_i, link.node_j) for link in md.link_connectivity] == [
        ("GAP1", "1", ""),
        ("ISO_2", "3", "4"),
    ]


def test_parse_link_properties_and_assignments(tmp_path):
    """LINK PROPERTY DEFINITIONS 01/02 and LINK PROPERTY ASSIGNMENTS parse."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
TABLE:  "LINK PROPERTY ASSIGNMENTS"
   Link=ISO_1   LinkProp=ISO_LIN   LinkFDProp=None   PropMod=1
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=ISO_LIN   LinkType=Linear
TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"
   Link=ISO_LIN   DOF=U1   Fixed=No   Ke=1000   Ce=0
   Link=ISO_LIN   DOF=U2   Fixed=No   Ke=2000   Ce=0
   Link=ISO_LIN   DOF=U3   Fixed=Yes   Ke=0   Ce=0
"""
    s2k = tmp_path / "test_link_props.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert md.link_assignments == {"ISO_1": "ISO_LIN"}
    prop = md.link_properties["ISO_LIN"]
    assert prop.link_type == "Linear"
    assert prop.ke[:3] == [1000.0, 2000.0, 0.0]
    assert prop.ce[:3] == [0.0, 0.0, 0.0]
    assert prop.fixed[:3] == [False, False, True]


def test_parse_joint_springs_uncoupled(tmp_path):
    """``JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED`` becomes node-level springs."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED"
   Joint=118   CoordSys=Local   U1=2675   U2=2675   U3=0   R1=0   R2=0   R3=0
   Joint=119   CoordSys=Local   U1=9630   U2=9630   U3=0   R1=0   R2=0   R3=0
"""
    s2k = tmp_path / "joint_springs.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert len(md.joint_springs) == 2
    s = md.joint_springs[0]
    assert (s.node_id, s.coord_sys, s.coupled) == ("118", "Local", False)
    assert s.stiffness == [2675.0, 2675.0, 0.0, 0.0, 0.0, 0.0]


def test_parse_joint_springs_coupled_keeps_off_diagonal(tmp_path):
    """``2 - COUPLED`` imports the diagonal and retains the off-diagonal terms."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT SPRING ASSIGNMENTS 2 - COUPLED"
   Joint=1   CoordSys=Global   U1=1000   U2=2000   U3=0   R1=0   R2=0   R3=0   U1U2=500
"""
    s2k = tmp_path / "joint_springs_coupled.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert len(md.joint_springs) == 1
    s = md.joint_springs[0]
    assert s.coupled is True
    assert s.stiffness[:2] == [1000.0, 2000.0]
    assert s.off_diagonal == {"U1U2": 500.0}


def test_parse_joint_springs_rotated_coordsys_warns(tmp_path):
    """A spring in a named coordinate system is flagged, not silently global."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "COORDINATE SYSTEMS"
   Name=CSYS1   Type=Cartesian   X=0   Y=0   Z=0   AboutZ=30   AboutY=0   AboutX=0
TABLE:  "JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED"
   Joint=1   CoordSys=CSYS1   U1=1000   U2=0   U3=0   R1=0   R2=0   R3=0
"""
    s2k = tmp_path / "joint_springs_rotated.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="named coordinate system"):
        md = SAP2000Parser(s2k).parse().get_model_data()
    assert len(md.joint_springs) == 1


def test_parse_joint_springs_angle_only_rotation_warns(tmp_path):
    """A ``Local`` spring on a joint with a nonzero angle-only rotation warns."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT LOCAL AXES ASSIGNMENTS 1 - GENERAL"
   Joint=1   AngleA=30   AngleB=0   AngleC=0
TABLE:  "JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED"
   Joint=1   CoordSys=Local   U1=1000   U2=0   U3=0   R1=0   R2=0   R3=0
"""
    s2k = tmp_path / "joint_springs_angle.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="rotated local axes"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_parse_joint_springs_zero_angle_stays_silent(tmp_path, recwarn):
    """A zero-angle (global-default) joint-local-axes assignment does not warn."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT LOCAL AXES ASSIGNMENTS 1 - TYPICAL"
   Joint=1   AngleA=0   AngleB=0   AngleC=0
TABLE:  "JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED"
   Joint=1   CoordSys=Local   U1=1000   U2=0   U3=0   R1=0   R2=0   R3=0
"""
    s2k = tmp_path / "joint_springs_zero_angle.s2k"
    s2k.write_text(content)
    SAP2000Parser(s2k).parse().get_model_data()
    assert not [w for w in recwarn if issubclass(w.category, NotImplementedWarning)]


def test_parse_nonlinear_link_property_tables(tmp_path):
    """LINK PROPERTY DEFINITIONS 04/05/06/07/08/09/10 populate nonlinear_params."""
    from fea_toolkit.model.sap_data import (
        DamperParams,
        FrictionIsolatorParams,
        GapParams,
        HookParams,
        RubberIsolatorParams,
        WenParams,
    )

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=GAP1   LinkType=Gap
   Link=HOOK1   LinkType=Hook
   Link=RUB1   LinkType="Rubber Isolator"
   Link=ISO1   LinkType="Friction Isolator"
   Link=TC1   LinkType="T/C Friction Isolator"
   Link=WEN1   LinkType="Plastic (Wen)"
   Link=DMP1   LinkType="Damper - Exponential"
TABLE:  "LINK PROPERTY DEFINITIONS 05 - GAP"
   Link=GAP1   DOF=U1   Fixed=No   Ke=5000   Open=0.002
TABLE:  "LINK PROPERTY DEFINITIONS 06 - HOOK"
   Link=HOOK1   DOF=U1   Fixed=No   Ke=5000   Open=0.001
TABLE:  "LINK PROPERTY DEFINITIONS 07 - RUBBER ISOLATOR"
   Link=RUB1   DOF=U2   Fixed=No   Ke=1000   Ce=0   K=2000   Yield=50   Ratio=0.1
TABLE:  "LINK PROPERTY DEFINITIONS 08 - SLIDING ISOLATOR"
   Link=ISO1   DOF=U2   Fixed=No   Ke=1000   Ce=0   K=5000   Radius=2.0   Mu=0.06   MuFast=0.09   Rate=0.4
TABLE:  "LINK PROPERTY DEFINITIONS 09 - TC SLIDING ISOLATOR"
   Link=TC1   DOF=U2   Fixed=No   Ke=1000   Ce=0   K=5000   Radius=2.0   Slow=0.05   Fast=0.16   Rate=0.6
TABLE:  "LINK PROPERTY DEFINITIONS 10 - PLASTIC (WEN)"
   Link=WEN1   DOF=U1   Fixed=No   Ke=1000   Ce=0   Yield=30   YieldExp=2   Ratio=0.05
TABLE:  "LINK PROPERTY DEFINITIONS 04 - DAMPER"
   Link=DMP1   DOF=U1   Fixed=No   Ke=0   Ce=50   Cexp=0.3
"""
    s2k = tmp_path / "test_link_nonlinear.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()

    gap = md.link_properties["GAP1"].nonlinear_params
    assert isinstance(gap, GapParams)
    assert gap.open[0] == pytest.approx(0.002)

    hook = md.link_properties["HOOK1"].nonlinear_params
    assert isinstance(hook, HookParams)
    assert hook.open[0] == pytest.approx(0.001)

    rub = md.link_properties["RUB1"].nonlinear_params
    assert isinstance(rub, RubberIsolatorParams)
    assert rub.k[1] == pytest.approx(2000.0)
    assert rub.fy[1] == pytest.approx(50.0)
    assert rub.ratio == pytest.approx(0.1)
    # The 03+ table repeats the effective Ke/Ce/Fixed columns; they must merge
    # into the LinkProperty even without an 02 - LINEAR table.
    rub_prop = md.link_properties["RUB1"]
    assert rub_prop.ke[1] == pytest.approx(1000.0)
    assert rub_prop.ce[1] == pytest.approx(0.0)
    assert rub_prop.fixed[1] is False

    # The multi-word ``LinkType`` values must survive parsing intact (quoted in
    # the .s2k source), not be truncated at the first space.
    assert md.link_properties["RUB1"].link_type == "Rubber Isolator"
    assert md.link_properties["ISO1"].link_type == "Friction Isolator"
    assert md.link_properties["TC1"].link_type == "T/C Friction Isolator"
    assert md.link_properties["WEN1"].link_type == "Plastic (Wen)"
    assert md.link_properties["DMP1"].link_type == "Damper - Exponential"

    iso = md.link_properties["ISO1"].nonlinear_params
    assert isinstance(iso, FrictionIsolatorParams)
    assert iso.k[1] == pytest.approx(5000.0)
    assert iso.radius == pytest.approx(2.0)
    assert iso.mu == pytest.approx(0.06)
    assert iso.mu_fast == pytest.approx(0.09)
    assert iso.rate == pytest.approx(0.4)

    tc = md.link_properties["TC1"].nonlinear_params
    assert isinstance(tc, FrictionIsolatorParams)
    assert tc.k[1] == pytest.approx(5000.0)
    assert tc.radius == pytest.approx(2.0)
    assert tc.mu == pytest.approx(0.05)
    assert tc.mu_fast == pytest.approx(0.16)
    assert tc.rate == pytest.approx(0.6)

    wen = md.link_properties["WEN1"].nonlinear_params
    assert isinstance(wen, WenParams)
    assert wen.fy[0] == pytest.approx(30.0)
    assert wen.ratio == pytest.approx(0.05)
    assert wen.n == pytest.approx(2.0)

    dmp = md.link_properties["DMP1"].nonlinear_params
    assert isinstance(dmp, DamperParams)
    assert dmp.cexp == pytest.approx(0.3)
    dmp_prop = md.link_properties["DMP1"]
    assert dmp_prop.ke[0] == pytest.approx(0.0)
    assert dmp_prop.ce[0] == pytest.approx(50.0)


def test_tc_friction_isolator_newer_spelling_parses(tmp_path):
    """The newer ``T/C FRICTION ISOLATOR`` suffix is an alias for ``TC SLIDING ISOLATOR``."""
    from fea_toolkit.model.sap_data import FrictionIsolatorParams

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=TC1   LinkType="T/C Friction Isolator"
TABLE:  "LINK PROPERTY DEFINITIONS 09 - T/C FRICTION ISOLATOR"
   Link=TC1   DOF=U2   Fixed=No   Ke=1000   Ce=0   K=5000   Radius=2.0   Slow=0.05   Fast=0.16   Rate=0.6
"""
    s2k = tmp_path / "test_tc_newer.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    params = md.link_properties["TC1"].nonlinear_params
    assert isinstance(params, FrictionIsolatorParams)
    assert params.mu == pytest.approx(0.05)
    assert params.mu_fast == pytest.approx(0.16)
    assert params.rate == pytest.approx(0.6)


def test_unparsed_isolator_table_warns_not_implemented(tmp_path):
    """An isolator table we do not parse yet warns (NotImplementedWarning)."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=TP1   LinkType="Triple Pendulum Isolator"
TABLE:  "LINK PROPERTY DEFINITIONS 12 - TRIPLE PENDULUM ISOLATOR"
   Link=TP1   DOF=U2   Fixed=No   Ke=1000   Ce=0
"""
    s2k = tmp_path / "test_triple_pendulum.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="Triple Pendulum Isolator"):
        md = SAP2000Parser(s2k).parse().get_model_data()
    assert md.link_properties["TP1"].nonlinear_params is None


def test_link_assignment_nonidentity_propmod_warns(tmp_path):
    """A non-identity ``PropMod`` is recognised but not applied — warn, don't drop."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
TABLE:  "LINK PROPERTY ASSIGNMENTS"
   Link=ISO_1   LinkProp=ISO_LIN   LinkFDProp=None   PropMod=2
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=ISO_LIN   LinkType=Linear
TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"
   Link=ISO_LIN   DOF=U1   Fixed=No   Ke=1000   Ce=0
"""
    s2k = tmp_path / "test_propmod.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'PropMod'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_linear_link_rotke_column_warns(tmp_path):
    """A rotational effective-stiffness spelling beyond Ke/Ce (``RotKE``) is flagged."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=ISO_LIN   LinkType=Linear
TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"
   Link=ISO_LIN   DOF=R1   Fixed=No   Ke=1000   Ce=0   RotKE=5000
"""
    s2k = tmp_path / "test_rotke.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'RotKE'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_linear_link_rotke_identity_value_warns(tmp_path):
    """A ``RotKE=1.0`` value is still an unconsumed stiffness, not an identity cell.

    The identity-value exemption must apply only to known modifier fields
    (``PropMod``), not to an arbitrary column: ``RotKE=1.0`` with no ``Ke`` is a
    nonzero rotational stiffness the parser does not apply, so it must warn.
    """
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=ISO_LIN   LinkType=Linear
TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"
   Link=ISO_LIN   DOF=R1   Fixed=No   Ce=0   RotKE=1.0
"""
    s2k = tmp_path / "test_rotke_identity.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'RotKE'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_damper_table_unconsumed_column_warns(tmp_path):
    """An unrecognised damper-table column (the unverified ``C``) is flagged."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=DMP1   LinkType="Damper - Exponential"
TABLE:  "LINK PROPERTY DEFINITIONS 04 - DAMPER"
   Link=DMP1   DOF=U1   Fixed=No   Ke=0   Ce=50   Cexp=0.3   C=500
"""
    s2k = tmp_path / "test_damper_c.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'C'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_link_axes_advanced_without_direction_warns(tmp_path):
    """Advanced axes with no coordinate direction (two-joint/user-vector) is flagged."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
TABLE:  "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED"
   Link=ISO_1   AdvanceAxes=Yes   CoordSys=GLOBAL
"""
    s2k = tmp_path / "test_link_axes_advanced.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'AdvanceAxes'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_link_axes_named_csys_warns(tmp_path):
    """A named coordinate system in the advanced axes is flagged."""
    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
TABLE:  "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED"
   Link=ISO_1   CoordSys=NAMED   CoordDir1=+Z
"""
    s2k = tmp_path / "test_link_axes_named_csys.s2k"
    s2k.write_text(content)
    with pytest.warns(NotImplementedWarning, match="field 'CoordSys'"):
        SAP2000Parser(s2k).parse().get_model_data()


def test_link_axes_coord_dir_not_warned(tmp_path):
    """The honoured coordinate-direction method (with GLOBAL) produces no warning."""
    import warnings as _warnings

    from fea_toolkit._warnings import NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
TABLE:  "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED"
   Link=ISO_1   AdvanceAxes=Yes   CoordSys=GLOBAL   CoordDir1=+Z   CoordDir2=+X
"""
    s2k = tmp_path / "test_link_axes_coord_dir.s2k"
    s2k.write_text(content)
    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always")
        SAP2000Parser(s2k).parse().get_model_data()
    nw = [w for w in caught if issubclass(w.category, NotImplementedWarning)]
    assert nw == []


def test_multiple_uncovered_links_warn_once_then_summarise(tmp_path):
    """The full report message is emitted once; the rest are one-liners + a summary."""
    import warnings as _warnings

    from fea_toolkit._warnings import REPORT_URL, NotImplementedWarning

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=TP1   LinkType="Triple Pendulum Isolator"
   Link=HDR1  LinkType="High Damping Rubber Isolator"
TABLE:  "LINK PROPERTY DEFINITIONS 12 - TRIPLE PENDULUM ISOLATOR"
   Link=TP1   DOF=U2   Fixed=No   Ke=1000   Ce=0
TABLE:  "LINK PROPERTY DEFINITIONS 14 - HIGH DAMPING RUBBER ISOLATOR"
   Link=HDR1  DOF=U2   Fixed=No   Ke=1000   Ce=0
"""
    s2k = tmp_path / "test_two_uncovered.s2k"
    s2k.write_text(content)
    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always")
        SAP2000Parser(s2k).parse().get_model_data()
    nw = [w for w in caught if issubclass(w.category, NotImplementedWarning)]
    messages = [str(w.message) for w in nw]
    assert len(nw) == 3  # full + terse + summary
    assert REPORT_URL in messages[0]
    assert "Offending line(s)" in messages[0]
    assert any("2 link property definitions" in m for m in messages)


def test_parse_v8_legacy_plastic_wen_table_09(tmp_path):
    """The legacy v8 ``09 - PLASTIC (WEN)`` table maps to Plastic (Wen), not T/C."""
    from fea_toolkit.model.sap_data import WenParams

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=WEN1   LinkType="Plastic (Wen)"
TABLE:  "LINK PROPERTY DEFINITIONS 09 - PLASTIC (WEN)"
   Link=WEN1   DOF=U1   Fixed=No   Ke=1000   Ce=0   Yield=30   YieldExp=2   Ratio=0.05
"""
    s2k = tmp_path / "test_v8_plastic_wen.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    wen = md.link_properties["WEN1"].nonlinear_params
    assert isinstance(wen, WenParams)
    assert wen.fy[0] == pytest.approx(30.0)
    assert wen.ratio == pytest.approx(0.05)
    assert wen.n == pytest.approx(2.0)


def test_parse_bilinear_friction_damper(tmp_path):
    """The DAMPER table's ``Ratio``/``K``/``Yield`` land on DamperParams."""
    from fea_toolkit.model.sap_data import DamperParams

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=DMP2   LinkType="Damper - Bilinear"
   Link=DMP3   LinkType="Damper - Friction"
TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"
   Link=DMP2   DOF=U1   Fixed=No   Ke=100   Ce=0
   Link=DMP3   DOF=U1   Fixed=No   Ke=100   Ce=0
TABLE:  "LINK PROPERTY DEFINITIONS 04 - DAMPER"
   Link=DMP2   DOF=U1   Fixed=No   Ke=0   Ce=0   K=1000   Yield=50   Ratio=0.1
   Link=DMP3   DOF=U1   Fixed=No   Ke=0   Ce=0   K=1000   Yield=50
"""
    s2k = tmp_path / "test_link_bilinear_friction.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()

    bilin = md.link_properties["DMP2"].nonlinear_params
    assert isinstance(bilin, DamperParams)
    assert bilin.k[0] == pytest.approx(1000.0)
    assert bilin.fy[0] == pytest.approx(50.0)
    assert bilin.ratio == pytest.approx(0.1)

    fric = md.link_properties["DMP3"].nonlinear_params
    assert isinstance(fric, DamperParams)
    assert fric.k[0] == pytest.approx(1000.0)
    assert fric.fy[0] == pytest.approx(50.0)
    assert fric.ratio == pytest.approx(0.0)


def test_parse_link_local_axes(tmp_path):
    """LINK LOCAL AXES ASSIGNMENTS 1 - TYPICAL / 2 - ADVANCED parse."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "CONNECTIVITY - LINK"
   Link=ISO_1   JointI=1   JointJ=2
   Link=ISO_2   JointI=3   JointJ=4
TABLE:  "LINK LOCAL AXES ASSIGNMENTS 1 - TYPICAL"
   Link=ISO_1   Angle=45
TABLE:  "LINK LOCAL AXES ASSIGNMENTS 2 - ADVANCED"
   Link=ISO_2   AdvanceAxes=Yes   CoordSys=GLOBAL   CoordDir1=+Z   CoordDir2=+X   Angle=0
"""
    s2k = tmp_path / "test_link_axes.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    by_id = {link.link_id: link for link in md.link_connectivity}
    assert by_id["ISO_1"].angle == 45.0
    assert by_id["ISO_1"].coord_dir1 == ""
    assert by_id["ISO_2"].angle == 0.0
    assert by_id["ISO_2"].coord_dir1 == "+Z"
    assert by_id["ISO_2"].coord_dir2 == "+X"


def test_parse_area_section_properties(tmp_path):
    """Parse AREA SECTION PROPERTIES into ShellSection objects."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA SECTION PROPERTIES"
   Section=Slab200   Material=C30/37   MatAngle=0   AreaType=Shell   Type=Shell-Thin   DrillDOF=Yes   Thickness=0.2   BendThick=0.2   F11Mod=1   F22Mod=1   M11Mod=1   M22Mod=1
   Section=Wall150   Material=C30/37   MatAngle=0   AreaType=Shell   Type=Shell-Thin   DrillDOF=No    Thickness=0.15  BendThick=0.15
   Section=FSP2      Material=Q355     MatAngle=0   AreaType=Shell   Type=Shell-Thin   DrillDOF=Yes   Thickness=0.00612  BendThick=0.04714  M22Mod=0.001
TABLE:  "AREA SECTION ASSIGNMENTS"
   Area=1   Section=Slab200
   Area=2   Section=Slab200
   Area=3   Section=Wall150
TABLE:  "CONNECTIVITY - AREA"
   Area=1   Joint1=1   Joint2=2   Joint3=3   Joint4=4
   Area=2   Joint1=5   Joint2=6   Joint3=7   Joint4=8
   Area=3   Joint1=9   Joint2=10   Joint3=11
"""
    s2k = tmp_path / "test_area_sec.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    # Check sections
    assert "Slab200" in md.sections
    assert "Wall150" in md.sections
    slab = md.sections["Slab200"]
    assert isinstance(slab, ShellSection)
    assert slab.thickness == 0.2
    assert slab.material == "C30/37"
    assert slab.shell_type == "Shell-Thin"
    assert slab.bend_thick == 0.2
    assert slab.drill_dof is True
    assert slab.stiffness_modifiers == {"F11Mod": 1.0, "F22Mod": 1.0, "M11Mod": 1.0, "M22Mod": 1.0}
    wall = md.sections["Wall150"]
    assert wall.thickness == 0.15
    assert wall.shell_type == "Shell-Thin"
    assert wall.bend_thick == 0.15
    assert wall.drill_dof is False
    assert wall.stiffness_modifiers is None
    # A shell authored with a distinct bending thickness + a bending modifier
    # (the FSP2 thin-slab pattern) keeps both.
    fsp2 = md.sections["FSP2"]
    assert isinstance(fsp2, ShellSection)
    assert fsp2.thickness == 0.00612
    assert fsp2.bend_thick == 0.04714
    assert fsp2.drill_dof is True
    assert fsp2.stiffness_modifiers == {"M22Mod": 0.001}
    # Check area element thickness populated from section
    assert md.area_elements["1"].thickness == 0.2
    assert md.area_elements["2"].thickness == 0.2
    assert md.area_elements["3"].thickness == 0.15


def test_parse_area_section_type_variants(tmp_path):
    """The AREA SECTION PROPERTIES ``Type`` is preserved on ``shell_type``."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA SECTION PROPERTIES"
   Section=SlabThin   Material=C30   Type=Shell-Thin   Thickness=0.2
   Section=MatThick   Material=C30   Type=Shell-Thick   Thickness=0.5
   Section=MemOnly    Material=C30   Type=Membrane      Thickness=0.1
   Section=PltThin    Material=C30   Type=Plate-Thin    Thickness=0.1
   Section=PltThick   Material=C30   Type=Plate-Thick   Thickness=0.1
"""
    s2k = tmp_path / "test_area_sec_type.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert md.sections["SlabThin"].shell_type == "Shell-Thin"
    assert md.sections["MatThick"].shell_type == "Shell-Thick"
    assert md.sections["MemOnly"].shell_type == "Membrane"
    assert md.sections["PltThin"].shell_type == "Plate-Thin"
    assert md.sections["PltThick"].shell_type == "Plate-Thick"


def test_parse_area_uniform_generic_dispatch(tmp_path):
    """Generic AREA LOADS - dispatch handles UNIFORM table."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA LOADS - UNIFORM"
   Area=1   LoadPat="DEAD"   CoordSys=GLOBAL   Dir=Gravity   UnifLoad=5000
   Area=2   LoadPat="LIVE"   CoordSys=LOCAL   Dir=Z   UnifLoad=3000
"""
    s2k = tmp_path / "test_unif.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert len(md.area_uniform_loads) == 2
    assert isinstance(md.area_uniform_loads[0], AreaUniformLoad)
    assert md.area_uniform_loads[0].value == 5000.0
    assert md.area_uniform_loads[0].direction == "Gravity"
    assert md.area_uniform_loads[1].value == 3000.0
    assert md.area_uniform_loads[1].coord_sys == "LOCAL"


def test_parse_area_uniform_local_direction_maps_to_local3(tmp_path):
    """Numeric local ``Dir=3`` maps to the canonical area-local ``"Local3"``."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA LOADS - UNIFORM"
   Area=1   LoadPat="WIND"   CoordSys=LOCAL   Dir=3   UnifLoad=2000
"""
    s2k = tmp_path / "test_unif_local.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert len(md.area_uniform_loads) == 1
    assert md.area_uniform_loads[0].direction == "Local3"


def test_unknown_area_load_type_skipped(tmp_path):
    """Unknown AREA LOADS - type is silently skipped."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "AREA LOADS - UNIFORM"
   Area=1   LoadPat="DEAD"   UnifLoad=1000
TABLE:  "AREA LOADS - MYSTERY"
   Area=2   LoadPat="DEAD"   SomeField=42
"""
    s2k = tmp_path / "test_mystery.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    # Uniform loads still parsed
    assert len(md.area_uniform_loads) == 1
    # Mystery table ignored, nothing in gravity loads
    assert len(md.area_gravity_loads) == 0


# ========================================================================
# JSON import tests
# ========================================================================


def test_parse_areas_from_json():
    """Import area elements and shell sections from a JSON file."""
    parser = SAP2000Parser.from_json(SAMPLE_AREAS_JSON)
    assert parser is not None
    assert "CONNECTIVITY - AREA" in parser._raw_tables

    md = parser.get_model_data()

    # ── Nodes ──
    assert len(md.nodes) == 10

    # ── Area elements ──
    assert len(md.area_elements) == 4
    for aid in ("1", "2", "3", "4"):
        assert aid in md.area_elements
        ae = md.area_elements[aid]
        assert isinstance(ae, AreaElement)
        assert len(ae.node_ids) >= 3
        assert ae.area_id == aid

    # ── Shell sections ──
    assert "Slab200" in md.sections
    assert "Wall150" in md.sections
    slab = md.sections["Slab200"]
    assert isinstance(slab, ShellSection)
    assert slab.thickness == 200.0
    assert slab.material == "C30/37"
    wall = md.sections["Wall150"]
    assert wall.thickness == 150.0

    # ── Area assignments ──
    assert md.area_assignments["1"] == "Slab200"
    assert md.area_assignments["2"] == "Slab200"
    assert md.area_assignments["3"] == "Wall150"
    assert md.area_assignments["4"] == "Wall150"

    # ── Thickness populated from section ──
    assert md.area_elements["1"].thickness == 200.0
    assert md.area_elements["3"].thickness == 150.0

    # ── Restraints ──
    assert len(md.restraints) == 4
    assert "1" in md.restraints
    assert md.restraints["1"].dofs[:3] == [1, 1, 1]  # U1, U2, U3 fixed

    # ── Frame elements also present ──
    assert len(md.frame_elements) == 1
    assert len(md.frame_assignments) == 1


def test_parse_areas_from_json_no_s2k():
    """Verify from_json() works without needing a real .s2k file path."""
    parser = SAP2000Parser.from_json(SAMPLE_AREAS_JSON)
    md = parser.get_model_data()
    assert len(md.nodes) == 10
    assert len(md.area_elements) == 4
    # Shell section properties
    slab = md.sections["Slab200"]
    assert isinstance(slab, ShellSection)
    assert slab.thickness == 200.0


def test_parse_areas_multi_row_consolidation(tmp_path):
    """Multi-row area connectivity consolidates joint IDs correctly."""
    json_data = {
        "JOINT COORDINATES": [
            {"Joint": i, "XorR": i * 1000.0, "Y": 0.0, "Z": 0.0} for i in range(1, 9)
        ],
        "CONNECTIVITY - AREA": [
            # Area 1 spans two rows: first row has Joint1..Joint4
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3},
            # Second row adds Joint4..Joint6 (Joint1 already present)
            {"Area": 1, "Joint1": 4, "Joint2": 5, "Joint3": 6},
        ],
        "AREA SECTION PROPERTIES": [
            {
                "Section": "Slab200",
                "Material": "C30/37",
                "Thickness": 200.0,
                "AreaType": "Shell",
                "Type": "Shell-Thin",
            },
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": 1, "Section": "Slab200"},
        ],
    }

    json_path = tmp_path / "multi_row.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    # Area 1 should have all 6 joint IDs consolidated
    assert "1" in md.area_elements
    ae = md.area_elements["1"]
    assert len(ae.node_ids) == 6
    assert ae.node_ids == ["1", "2", "3", "4", "5", "6"]


def test_parse_areas_multi_row_with_duplicates(tmp_path):
    """Multi-row consolidation should not produce duplicate joint IDs."""
    json_data = {
        "JOINT COORDINATES": [
            {"Joint": i, "XorR": i * 1000.0, "Y": 0.0, "Z": 0.0} for i in range(1, 5)
        ],
        "CONNECTIVITY - AREA": [
            # Row 1: Joint1..Joint4
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
            # Row 2: same joints again (duplicate)
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
        ],
        "AREA SECTION PROPERTIES": [
            {
                "Section": "Slab200",
                "Material": "C30/37",
                "Thickness": 200.0,
                "AreaType": "Shell",
                "Type": "Shell-Thin",
            },
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": 1, "Section": "Slab200"},
        ],
    }

    json_path = tmp_path / "dup.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    ae = md.area_elements["1"]
    # Should have exactly 4 unique joint IDs (no duplicates)
    assert len(ae.node_ids) == 4
    assert ae.node_ids == ["1", "2", "3", "4"]


# ========================================================================
# Shell section creation tests
# ========================================================================


def test_create_single_shell_section():
    """``_create_single_shell_section`` emits the expected OpenSees section."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import Material, SAPModelData
    from fea_toolkit.opensees import _sections as _sec
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md = SAPModelData(
        nodes={"1": Node("1", 1, 0, 0, 0)},
        restraints={},
        materials={"C": Material("C", "Concrete", E_mod=3.28e10)},
        sections={"S": Section("S", "Shell", "C", A=0, I33=0, I22=0, J=0)},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )
    mm = preprocess_model(md)
    ab = AnalysisBuilder(mm, {})
    # The section is emitted through the module global in ``_sections``.
    spy = _OpsCallSpy(_sec.ops, watched=("section",))
    real_ops = _sec.ops
    try:
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        mat = type("Mat", (), {"E_mod": 3.28e10, "nu": 0.2})()
        sec = type("Sec", (), {"thickness": 0.2, "name": "Slab200"})()
        _sec.ops = spy
        ab._create_single_shell_section(sec, mat, 100)
    finally:
        _sec.ops = real_ops
        ops.wipe()

    assert spy.calls["section"] == [
        ("ElasticMembranePlateSection", 100, 3.28e10, 0.2, 0.2, 0.0, 1.0)
    ]


# ========================================================================
# Frame end offsets, area mesh, area edge constraints
# ========================================================================


def test_frame_end_offsets_parsed(tmp_path):
    """FRAME END LENGTH OFFSETS table is parsed correctly."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 6, "Y": 0, "Z": 0},
        ],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "Section": "Col600",
                "Material": "C30/37",
                "Shape": "Rectangular",
                "t3": 0.6,
                "t2": 0.6,
                "Area": 0.36,
                "I33": 0.0108,
                "I22": 0.0108,
            },
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "Section": "Col600"},
        ],
        "FRAME END LENGTH OFFSETS": [
            {"Frame": 1, "EndI": 0.3, "EndJ": 0.3},
        ],
    }

    json_path = tmp_path / "offsets.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    assert "1" in md.frame_end_offsets
    off = md.frame_end_offsets["1"]
    assert off.end_i == 0.3
    assert off.end_j == 0.3


def test_frame_end_offsets_empty_when_missing(tmp_path):
    """No FRAME END LENGTH OFFSETS table → empty dict."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 6, "Y": 0, "Z": 0},
        ],
    }

    json_path = tmp_path / "no_offsets.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    assert md.frame_end_offsets == {}


def test_area_mesh_parsed(tmp_path):
    """AREA MESH ASSIGNMENTS table is parsed correctly."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [{"Joint": i, "XorR": 0.0, "Y": 0.0, "Z": 0.0} for i in range(1, 5)],
        "CONNECTIVITY - AREA": [
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
        ],
        "AREA SECTION PROPERTIES": [
            {
                "Section": "Slab200",
                "Material": "C30/37",
                "Thickness": 200.0,
                "AreaType": "Shell",
                "Type": "Shell-Thin",
            },
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": 1, "Section": "Slab200"},
        ],
        "AREA MESH ASSIGNMENTS": [
            {
                "Area": 1,
                "AutoMesh": "Yes",
                "NoAutoMeshAtEdges": "No",
                "NoSubMesh": "No",
                "MinSize": 0.5,
                "MaxSize": 1.0,
            },
        ],
    }

    json_path = tmp_path / "mesh.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    assert "1" in md.area_mesh
    m = md.area_mesh["1"]
    assert m.auto_mesh is True
    assert m.no_auto_mesh_at_edges is False
    assert m.min_size == 0.5
    assert m.max_size == 1.0


def test_frame_auto_mesh_at_frames_roundtrip(tmp_path):
    """``AtFrames=Yes`` in FRAME AUTO MESH ASSIGNMENTS round-trips to True.

    The ``sample.s2k`` fixture only ever carries ``AtFrames=No``, so this
    proves the text parser's Yes/No → bool conversion (``s2k_parser.py``
    ``_parse_sap2000_table_file``) and the ``_get_frame_auto_mesh()``
    extraction preserve an ``AtFrames`` flag as a boolean ``True``.
    """
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "FRAME AUTO MESH ASSIGNMENTS"
   Frame=1   AutoMesh=Yes   AtJoints=No   AtFrames=Yes   NumSegments=0   MaxLength=0   MaxDegrees=0
   Frame=2   AutoMesh=Yes   AtJoints=Yes   AtFrames=No   NumSegments=0   MaxLength=0   MaxDegrees=0
"""
    s2k = tmp_path / "test_at_frames_flag.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()
    assert md.frame_auto_mesh["1"]["AtFrames"] is True
    assert md.frame_auto_mesh["1"]["AtJoints"] is False
    assert md.frame_auto_mesh["2"]["AtFrames"] is False
    assert md.frame_auto_mesh["2"]["AtJoints"] is True


def test_at_frames_parsed_model_splits_at_intersection(tmp_path):
    """Parser → split_elements round-trip for crossing ``AtFrames`` frames.

    Builds a minimal .s2k with two perpendicular frames both flagged
    ``AtFrames=Yes``, parses it, and runs ``split_elements`` on the parsed
    model data — asserting the crossing produces inactive parents with two
    children each and a new ``split_n_*`` node at the intersection.
    """
    from fea_toolkit.model.geometry import split_elements

    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "JOINT COORDINATES"
   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0
   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=10   Y=0   Z=0
   Joint=3   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=-5   Z=0
   Joint=4   CoordSys=GLOBAL   CoordType=Cartesian   XorR=5   Y=5   Z=0
TABLE:  "CONNECTIVITY - FRAME"
   Frame=1   JointI=1   JointJ=2   IsCurved=No
   Frame=2   JointI=3   JointJ=4   IsCurved=No
TABLE:  "FRAME AUTO MESH ASSIGNMENTS"
   Frame=1   AutoMesh=Yes   AtJoints=No   AtFrames=Yes   NumSegments=0   MaxLength=0   MaxDegrees=0
   Frame=2   AutoMesh=Yes   AtJoints=No   AtFrames=Yes   NumSegments=0   MaxLength=0   MaxDegrees=0
"""
    s2k = tmp_path / "test_crossing_at_frames.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    md = parser.get_model_data()

    # The flag must round-trip through the text parser as a boolean.
    assert md.frame_auto_mesh["1"]["AtFrames"] is True
    assert md.frame_auto_mesh["2"]["AtFrames"] is True

    new_elems, _, _ = split_elements(
        nodes=md.nodes,
        elements=md.frame_elements,
        assignments=md.frame_assignments,
        dist_loads=md.frame_dist_loads,
        auto_mesh=md.frame_auto_mesh,
        tol=1e-6,
        verbose=False,
    )
    # Both crossing parents are split with two children each.
    assert new_elems["1"].inactive
    assert len(new_elems["1"].child_ids) == 2
    assert new_elems["2"].inactive
    assert len(new_elems["2"].child_ids) == 2
    # A new split node was created at the (5, 0, 0) intersection.
    split_nodes = [nd for nid, nd in md.nodes.items() if nid.startswith("split_n_")]
    assert len(split_nodes) == 1
    assert split_nodes[0].x == pytest.approx(5.0)
    assert split_nodes[0].y == pytest.approx(0.0)
    assert split_nodes[0].z == pytest.approx(0.0)


def test_area_edge_constraints_parsed(tmp_path):
    """AREA EDGE CONSTRAINT ASSIGNMENTS table is parsed correctly."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [{"Joint": i, "XorR": 0.0, "Y": 0.0, "Z": 0.0} for i in range(1, 5)],
        "CONNECTIVITY - AREA": [
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
        ],
        "AREA SECTION PROPERTIES": [
            {
                "Section": "Slab200",
                "Material": "C30/37",
                "Thickness": 200.0,
                "AreaType": "Shell",
                "Type": "Shell-Thin",
            },
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": 1, "Section": "Slab200"},
        ],
        "AREA EDGE CONSTRAINT ASSIGNMENTS": [
            {"Area": 1, "Edge": 1, "Constraint": "Default"},
            {"Area": 1, "Edge": 2, "Constraint": "Default"},
            {"Area": 1, "Edge": 3, "Constraint": "Default"},
            {"Area": 1, "Edge": 4, "Constraint": "Default"},
        ],
    }

    json_path = tmp_path / "edge_con.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    assert "1" in md.area_edge_constraints
    cons = md.area_edge_constraints["1"]
    assert len(cons) == 4
    assert cons[0].edge == 1
    assert cons[0].constraint == "Default"


def test_tolerant_float_parsing_with_empty_cells(tmp_path):
    """Empty-string float cells default to 0.0 instead of crashing."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [{"Joint": i, "XorR": 0.0, "Y": 0.0, "Z": 0.0} for i in range(1, 5)],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "Section": "Col600",
                "Material": "C30/37",
                "Shape": "Rectangular",
                "t3": 0.6,
                "t2": 0.6,
                "Area": 0.36,
                "I33": 0.0108,
                "I22": 0.0108,
            },
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "Section": "Col600"},
        ],
        # EndI and EndJ are empty strings — the parser must not crash.
        "FRAME END LENGTH OFFSETS": [
            {"Frame": 1, "EndI": "", "EndJ": ""},
        ],
        "CONNECTIVITY - AREA": [
            {"Area": 1, "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
        ],
        "AREA SECTION PROPERTIES": [
            {
                "Section": "Slab200",
                "Material": "C30/37",
                "Thickness": 200.0,
                "AreaType": "Shell",
                "Type": "Shell-Thin",
            },
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": 1, "Section": "Slab200"},
        ],
        # MinSize and MaxSize are empty strings.
        "AREA MESH ASSIGNMENTS": [
            {"Area": 1, "AutoMesh": "Yes", "MinSize": "", "MaxSize": ""},
        ],
    }

    json_path = tmp_path / "empty_cells.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    # Offsets should default to 0.0
    off = md.frame_end_offsets["1"]
    assert off.end_i == 0.0
    assert off.end_j == 0.0

    # Mesh sizes should default to 0.0
    m = md.area_mesh["1"]
    assert m.auto_mesh is True
    assert m.min_size == 0.0
    assert m.max_size == 0.0


# ============================================================================
# P59 — dimension-only parametric-section property fallback
# ============================================================================


def _parse_p59_section(tmp_path, section_row):
    """Parse a minimal single-frame model whose frame section is *section_row*."""
    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, m, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 1, "Y": 0, "Z": 0},
        ],
        "MATERIAL PROPERTIES 01 - GENERAL": [
            {"Material": "Steel", "Type": "Steel", "SymType": "Isotropic"},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [section_row],
        "CONNECTIVITY - FRAME": [{"Frame": 1, "JointI": 1, "JointJ": 2}],
        "FRAME SECTION ASSIGNMENTS": [{"Frame": 1, "AnalSect": "SEC1"}],
    }
    path = tmp_path / "p59.json"
    with open(path, "w") as f:
        json.dump(data, f)
    return SAP2000Parser.from_json(path).get_model_data()


def test_p59_dimension_only_rectangular_recomputed(tmp_path):
    """A dimension-only ``Rectangular`` section recomputes A/I/J/S/Z and warns."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
    }
    with pytest.warns(UserWarning, match="Recomputed section properties"):
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, RectangularSection)
    assert pytest.approx(0.5 * 0.3) == sec.A
    assert pytest.approx(0.3 * 0.5**3 / 12) == sec.I33
    assert pytest.approx(0.5 * 0.3**3 / 12) == sec.I22
    assert sec.J > 0  # St. Venant, not the zero default
    assert pytest.approx(0.3 * 0.5**2 / 6) == sec.S33  # elastic
    assert pytest.approx(0.3 * 0.5**2 / 4) == sec.Z33  # plastic


def test_p59_explicit_zero_row_preserved(tmp_path):
    """An explicit (all-zero) property row is preserved, not rewritten."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
        "Area": 0.0,
        "I33": 0.0,
        "I22": 0.0,
        "TorsConst": 0.0,
        "S33": 0.0,
        "S22": 0.0,
        "Z33": 0.0,
        "Z22": 0.0,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert sec.A == 0.0
    assert sec.I33 == 0.0
    assert sec.I22 == 0.0
    assert sec.J == 0.0
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]


def test_p59_explicit_section_modulus_preserved(tmp_path):
    """An explicitly supplied section modulus (S33Top/S33Bot) is preserved."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
        "S33Top": 0.123,
        "S33Bot": 0.123,
    }
    with pytest.warns(UserWarning, match="Recomputed section properties"):
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, RectangularSection)
    # Absent columns are recomputed from the dimensions.
    assert pytest.approx(0.5 * 0.3) == sec.A
    assert pytest.approx(0.3 * 0.5**3 / 12) == sec.I33
    # The explicitly supplied elastic section modulus is preserved, not overwritten.
    assert pytest.approx(0.123) == sec.S33


def test_p59_full_section_with_s33top_bot_reads_as_is(tmp_path):
    """A fully-specified section (S33Top/S33Bot/S22Left/S22Right) is read, not recomputed."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "I/Wide Flange",
        "t3": 0.3379,
        "t2": 0.3254,
        "tf": 0.0305,
        "tw": 0.0305,
        "Area": 0.02852589,
        "TorsConst": 9.062216e-6,
        "I33": 0.0005286137,
        "I22": 0.0001758866,
        "S33Top": 0.0031288,
        "S33Bot": 0.0031288,
        "S22Left": 0.001081,
        "S22Right": 0.001081,
        "Z33": 0.0036666,
        "Z22": 0.0016835,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, ISection)
    assert pytest.approx(0.02852589) == sec.A
    assert pytest.approx(0.0005286137) == sec.I33
    assert pytest.approx(0.0001758866) == sec.I22
    # Elastic moduli read from S33Top/S33Bot and S22Left/S22Right (controlling min).
    assert pytest.approx(0.0031288) == sec.S33
    assert pytest.approx(0.001081) == sec.S22
    assert pytest.approx(0.0036666) == sec.Z33
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]


def test_p59_partial_row_derives_modulus_from_resolved_inertia(tmp_path):
    """Absent elastic moduli derive from the resolved inertia, not the dims."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
        "I33": 0.002,  # explicit — differs from 0.3·0.5³/12 ≈ 0.003125
    }
    with pytest.warns(UserWarning, match="Recomputed section properties"):
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, RectangularSection)
    # Retained inertia; recomputed area and weak-axis inertia.
    assert pytest.approx(0.002) == sec.I33
    assert pytest.approx(0.5 * 0.3) == sec.A
    assert pytest.approx(0.5 * 0.3**3 / 12) == sec.I22
    # The absent strong-axis modulus derives from the resolved I33
    # (2·I33/t3 = 0.008), not the dimension-derived 0.3·0.5²/6 = 0.0125.
    assert pytest.approx(2.0 * 0.002 / 0.5) == sec.S33
    # The absent weak-axis modulus derives from the resolved I22 (2·I22/t2).
    assert pytest.approx(2.0 * (0.5 * 0.3**3 / 12) / 0.3) == sec.S22


def test_p59_circular_weak_modulus_uses_diameter(tmp_path):
    """For a circular section the weak-axis modulus uses the diameter, not t2."""
    for shape, section_type, extra in (
        ("Circle", CircularSection, {}),
        ("Pipe", PipeSection, {"tw": 0.01}),
    ):
        row = {
            "SectionName": "SEC1",
            "Material": "Steel",
            "Shape": shape,
            "t3": 0.5,
            "I22": 0.002,  # explicit — differs from the dimension-derived value
            **extra,
        }
        with pytest.warns(UserWarning, match="Recomputed section properties"):
            md = _parse_p59_section(tmp_path, row)
        sec = md.sections["SEC1"]
        assert isinstance(sec, section_type)
        # t2 is absent, so the weak axis must share the diameter t3 (2·I22/t3 = 0.008).
        assert pytest.approx(2.0 * 0.002 / 0.5) == sec.S22


def test_p59_fully_mapped_row_derives_missing_moduli(tmp_path):
    """A fully-mapped row (all six columns) with no modulus pairs still gets S33/S22.

    The elastic-modulus derivation must run even when no fallback column is
    missing: a section carrying Area/I33/I22/TorsConst/Z33/Z22 but omitting
    S33Top/S33Bot/S22Left/S22Right derives S33 = 2·I33/t3 and S22 = 2·I22/t2.
    """
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
        "Area": 0.15,
        "I33": 0.002,
        "I22": 0.001,
        "TorsConst": 0.001,
        "Z33": 0.01,
        "Z22": 0.005,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, RectangularSection)
    # No fallback column was missing, so nothing is recomputed / warned.
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]
    # The missing moduli derive from the resolved (explicit) inertia.
    assert pytest.approx(2.0 * 0.002 / 0.5) == sec.S33
    assert pytest.approx(2.0 * 0.001 / 0.3) == sec.S22
    # The explicit plastic moduli are preserved.
    assert pytest.approx(0.01) == sec.Z33
    assert pytest.approx(0.005) == sec.Z22


def test_p59_general_section_not_recomputed(tmp_path):
    """A ``General`` section with only dimensions is left as read (zeros)."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "General",
        "t3": 0.5,
        "t2": 0.3,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert sec.A == 0.0
    assert sec.I33 == 0.0
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]


def test_p59_direct_modulus_columns_read_when_no_extreme_fibre(tmp_path):
    """A directly supplied S33/S22 column is read when no extreme-fibre pair exists."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "Rectangular",
        "t3": 0.5,
        "t2": 0.3,
        "Area": 0.15,
        "I33": 0.002,
        "I22": 0.001,
        "TorsConst": 0.001,
        "Z33": 0.01,
        "Z22": 0.005,
        "S33": 0.007,
        "S22": 0.005,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert isinstance(sec, RectangularSection)
    # The directly supplied moduli are retained, not derived from the inertia.
    assert pytest.approx(0.007) == sec.S33
    assert pytest.approx(0.005) == sec.S22
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]


def test_p59_general_direct_modulus_read(tmp_path):
    """A ``General`` section with a direct S33/S22 column keeps the supplied moduli."""
    row = {
        "SectionName": "SEC1",
        "Material": "Steel",
        "Shape": "General",
        "t3": 0.5,
        "t2": 0.3,
        "S33": 0.003,
        "S22": 0.002,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        md = _parse_p59_section(tmp_path, row)
    sec = md.sections["SEC1"]
    assert sec.shape == "General"
    assert pytest.approx(0.003) == sec.S33
    assert pytest.approx(0.002) == sec.S22
    assert not [w for w in caught if "Recomputed section properties" in str(w.message)]


def test_p59_numeric_section_name_warns_once(tmp_path):
    """A numeric section name is stringified only for display; exactly one warning."""
    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, m, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 1, "Y": 0, "Z": 0},
        ],
        "MATERIAL PROPERTIES 01 - GENERAL": [
            {"Material": "Steel", "Type": "Steel", "SymType": "Isotropic"},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {"SectionName": 5, "Material": "Steel", "Shape": "Rectangular", "t3": 0.5, "t2": 0.3},
        ],
        "CONNECTIVITY - FRAME": [{"Frame": 1, "JointI": 1, "JointJ": 2}],
        "FRAME SECTION ASSIGNMENTS": [{"Frame": 1, "AnalSect": 5}],
    }
    path = tmp_path / "numeric_name.json"
    with open(path, "w") as f:
        json.dump(data, f)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        SAP2000Parser.from_json(path).get_model_data()
    recomputed = [w for w in caught if "Recomputed section properties" in str(w.message)]
    assert len(recomputed) == 1


def test_new_tables_empty_when_missing(tmp_path):
    """All new tables return empty defaults when no data exists."""
    json_data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
        ],
    }

    json_path = tmp_path / "empty.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f)

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    assert md.frame_end_offsets == {}
    assert md.area_mesh == {}
    assert md.area_edge_constraints == {}


# ============================================================================
# P0 — Cardinal point extraction from FRAME SECTION ASSIGNMENTS
# ============================================================================


def test_cardinal_points_extracted(tmp_path):
    """CardinalPoint column in FRAME SECTION ASSIGNMENTS is parsed."""

    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 4, "Y": 0, "Z": 0},
            {"Joint": 3, "XorR": 8, "Y": 0, "Z": 0},
        ],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
            {"Frame": 2, "JointI": 2, "JointJ": 3},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "SectionName": "B400",
                "Material": "CONC",
                "Shape": "Rectangular",
                "t3": 400,
                "t2": 200,
                "Area": 80000,
                "I33": 1.067e9,
                "I22": 2.667e8,
                "TorsConst": 1.0,
                "AMod": 1,
                "I3Mod": 1,
                "I2Mod": 1,
                "JMod": 1,
            }
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "AnalSect": "B400", "CardinalPoint": 8},
            {"Frame": 2, "AnalSect": "B400", "CardinalPoint": 2},
        ],
    }
    json_path = tmp_path / "cardinal.json"
    with open(json_path, "w") as f:
        json.dump(data, f)
    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    # Frame 1 should have cardinal point 8 (top centre)
    assert md.frame_elements["1"].cardinal_point == 8
    # Frame 2 should have cardinal point 2 (bottom centre)
    assert md.frame_elements["2"].cardinal_point == 2
    # Offsets should include cardinal point contribution
    off1 = md.frame_end_offsets.get("1")
    assert off1 is not None
    # B400 section: t3=400 (depth), t2=200 (width), model units = "N, mm, C"
    # Cardinal point 8 (top centre) → off_y = -0.5 × 400 = -200, off_z = 0
    assert off1.off_y_i == pytest.approx(-200.0)
    assert off1.off_z_i == pytest.approx(0.0)
    assert off1.off_y_j == pytest.approx(-200.0)
    assert off1.off_z_j == pytest.approx(0.0)

    off2 = md.frame_end_offsets.get("2")
    assert off2 is not None
    # Cardinal point 2 (bottom centre) → off_y = +0.5 × 400 = +200, off_z = 0
    assert off2.off_y_i == pytest.approx(200.0)
    assert off2.off_z_i == pytest.approx(0.0)


def test_cardinal_points_alternative_column_names(tmp_path):
    """CARDINALPT column name also works."""

    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 4, "Y": 0, "Z": 0},
        ],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "SectionName": "B400",
                "Material": "CONC",
                "Shape": "Rectangular",
                "t3": 400,
                "t2": 200,
                "Area": 80000,
                "I33": 1.067e9,
                "I22": 2.667e8,
                "TorsConst": 1.0,
                "AMod": 1,
                "I3Mod": 1,
                "I2Mod": 1,
                "JMod": 1,
            }
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "AnalSect": "B400", "CARDINALPT": 10},
        ],
    }
    json_path = tmp_path / "cardinal_alt.json"
    with open(json_path, "w") as f:
        json.dump(data, f)
    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    assert md.frame_elements["1"].cardinal_point == 10


# ============================================================================
# P0b — Frame insertion point table (modern SAP2000) + end-offset variants
# ============================================================================


def _write_minimal_frame_json(tmp_path, tables: dict, name: str = "model.json") -> Path:
    """Write a minimal single-frame model (units ``N, mm, C``) merging ``tables``."""

    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "26", "CurrUnits": "N, mm, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 6000, "Y": 0, "Z": 0},
        ],
        "CONNECTIVITY - FRAME": [{"Frame": 1, "JointI": 1, "JointJ": 2}],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "SectionName": "B400",
                "Material": "CONC",
                "Shape": "Rectangular",
                "t3": 400,
                "t2": 200,
                "Area": 80000,
                "I33": 1.067e9,
                "I22": 2.667e8,
                "TorsConst": 1.0,
            }
        ],
        "FRAME SECTION ASSIGNMENTS": [{"Frame": 1, "AnalSect": "B400"}],
    }
    data.update(tables)
    json_path = tmp_path / name
    json_path.write_text(json.dumps(data))
    return json_path


def test_insertion_point_table_parsed(tmp_path):
    """Modern FRAME INSERTION POINT ASSIGNMENTS: labelled-string cardinal pt."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {
            "FRAME INSERTION POINT ASSIGNMENTS": [
                {
                    "Frame": 1,
                    "CardinalPt": "8 (top center)",
                    "Mirror2": "No",
                    "Mirror3": "No",
                    "Transform": "Yes",
                }
            ]
        },
        name="insertion.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()

    fe = md.frame_elements["1"]
    assert fe.cardinal_point == 8  # int extracted from "8 (top center)"
    assert fe.mirror_2 is False
    assert fe.mirror_3 is False
    assert fe.transform_stiffness is True

    # Cardinal point 8 (top centre) on a 400 mm deep section → off_y = -200.
    off = md.frame_end_offsets["1"]
    assert off.off_y_i == pytest.approx(-200.0)
    assert off.off_z_i == pytest.approx(0.0)
    assert off.off_y_j == pytest.approx(-200.0)


def test_insertion_point_transform_flag_captured(tmp_path):
    """Transform=No (do-not-transform-stiffness) is captured as False."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {
            "FRAME INSERTION POINT ASSIGNMENTS": [
                {"Frame": 1, "CardinalPt": "10 (centroid)", "Transform": "No"}
            ]
        },
        name="insertion_notransform.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    assert md.frame_elements["1"].cardinal_point == 10
    assert md.frame_elements["1"].transform_stiffness is False


def test_insertion_point_table_preferred_over_section_column(tmp_path):
    """Insertion-point table wins over a legacy CardinalPoint column."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {
            "FRAME SECTION ASSIGNMENTS": [{"Frame": 1, "AnalSect": "B400", "CardinalPoint": 2}],
            "FRAME INSERTION POINT ASSIGNMENTS": [{"Frame": 1, "CardinalPt": "8 (top center)"}],
        },
        name="insertion_precedence.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    assert md.frame_elements["1"].cardinal_point == 8


def test_end_offset_assignments_table_parsed(tmp_path):
    """FRAME END OFFSET ASSIGNMENTS: LengthI/LengthJ/RigidFactor parsed."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {
            "FRAME END OFFSET ASSIGNMENTS": [
                {
                    "Frame": 1,
                    "Type": "Defined",
                    "LengthI": 0.35,
                    "LengthJ": 0.25,
                    "RigidFactor": 1,
                }
            ]
        },
        name="endoff.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    off = md.frame_end_offsets["1"]
    assert off.end_i == pytest.approx(0.35)
    assert off.end_j == pytest.approx(0.25)
    assert off.rigid_factor == pytest.approx(1.0)


def test_end_offset_assignments_partial_rigidity(tmp_path):
    """RigidFactor < 1 (partial rigidity) is captured."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {
            "FRAME END OFFSET ASSIGNMENTS": [
                {"Frame": 1, "LengthI": 0.3, "LengthJ": 0.3, "RigidFactor": 0.5}
            ]
        },
        name="endoff_partial.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    assert md.frame_end_offsets["1"].rigid_factor == pytest.approx(0.5)


def test_end_offset_missing_rigid_factor_defaults_to_rigid(tmp_path):
    """Absent RigidFactor → 1.0 (fully rigid), matching SAP2000's implicit default."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {"FRAME END LENGTH OFFSETS": [{"Frame": 1, "EndI": 0.1, "EndJ": 0.1}]},
        name="endoff_norigid.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    off = md.frame_end_offsets["1"]
    assert off.end_i == pytest.approx(0.1)
    assert off.rigid_factor == pytest.approx(1.0)


def test_end_offset_legacy_table_name(tmp_path):
    """Legacy FRAME OFFSET ALONG LENGTH ASSIGNMENTS table is accepted."""
    json_path = _write_minimal_frame_json(
        tmp_path,
        {"FRAME OFFSET ALONG LENGTH ASSIGNMENTS": [{"Frame": 1, "LengthI": 0.2, "LengthJ": 0.4}]},
        name="endoff_legacy.json",
    )
    md = SAP2000Parser.from_json(json_path).get_model_data()
    off = md.frame_end_offsets["1"]
    assert off.end_i == pytest.approx(0.2)
    assert off.end_j == pytest.approx(0.4)


# ============================================================================
# S2K diaphragm constraint tables drive the AnalysisBuilder with no config
# ============================================================================


def _diaphragm_constraint_s2k_data() -> dict:
    """Minimal frame-only S2K fixture with DIAPHRAGM constraints at
    Z = 10000 / 20000 (model units ``N, mm, C``).
    """
    return {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0.0, "Y": 0.0, "Z": 10000.0},
            {"Joint": 2, "XorR": 5000.0, "Y": 0.0, "Z": 10000.0},
            {"Joint": 3, "XorR": 0.0, "Y": 5000.0, "Z": 10000.0},
            {"Joint": 4, "XorR": 0.0, "Y": 0.0, "Z": 20000.0},
            {"Joint": 5, "XorR": 5000.0, "Y": 0.0, "Z": 20000.0},
            {"Joint": 6, "XorR": 0.0, "Y": 5000.0, "Z": 20000.0},
        ],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
            {"Frame": 2, "JointI": 4, "JointJ": 5},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "Section": "COL",
                "Material": "STEEL",
                "Shape": "Rectangular",
                "t3": 400.0,
                "t2": 400.0,
                "Area": 160000.0,
                "I33": 2.133e9,
                "I22": 2.133e9,
            },
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "Section": "COL"},
            {"Frame": 2, "Section": "COL"},
        ],
        "MATERIAL PROPERTIES 01 - GENERAL": [
            {"Material": "STEEL", "Type": "Steel"},
        ],
        "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES": [
            {"Material": "STEEL", "E1": 200000.0, "G12": 76923.0, "U12": 0.3},
        ],
        "CONSTRAINT DEFINITIONS - DIAPHRAGM": [
            {"Name": "D1", "CoordSys": "GLOBAL", "Axis": "Z"},
            {"Name": "D2", "CoordSys": "GLOBAL", "Axis": "Z"},
        ],
        "JOINT CONSTRAINT ASSIGNMENTS": [
            {"Joint": 1, "Constraint": "D1"},
            {"Joint": 2, "Constraint": "D1"},
            {"Joint": 3, "Constraint": "D1"},
            {"Joint": 4, "Constraint": "D2"},
            {"Joint": 5, "Constraint": "D2"},
            {"Joint": 6, "Constraint": "D2"},
        ],
    }


def _parse_diaphragm_s2k(tmp_path):
    """Parse the diaphragm fixture and preprocess it into a MeshModel."""

    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _diaphragm_constraint_s2k_data()
    json_path = tmp_path / "diaphragm_constraints.json"
    json_path.write_text(json.dumps(data))

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})
    return md, mm


def _body_constraint_s2k_data() -> dict:
    """Minimal frame-only S2K fixture with a BODY (rigid-body) constraint
    on joints 1–3 (model units ``N, mm, C``).

    Joint 3 is deliberately unconnected: the body constraint must keep it
    in the model even though no element references it.
    """
    data = _diaphragm_constraint_s2k_data()
    data.pop("CONSTRAINT DEFINITIONS - DIAPHRAGM")
    data["CONSTRAINT DEFINITIONS - BODY"] = [
        {
            "Name": "Fix",
            "CoordSys": "GLOBAL",
            "UX": "Yes",
            "UY": "Yes",
            "UZ": "Yes",
            "RX": "Yes",
            "RY": "Yes",
            "RZ": "Yes",
        },
    ]
    data["JOINT CONSTRAINT ASSIGNMENTS"] = [
        {"Joint": 1, "Constraint": "Fix"},
        {"Joint": 2, "Constraint": "Fix"},
        {"Joint": 3, "Constraint": "Fix"},
    ]
    return data


def _parse_body_s2k(tmp_path):
    """Parse the BODY fixture and preprocess it into a MeshModel."""

    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _body_constraint_s2k_data()
    json_path = tmp_path / "body_constraints.json"
    json_path.write_text(json.dumps(data))

    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})
    return md, mm


def _make_in_memory_domain(builder, md):
    """Create the nodes in the OpenSees domain for _apply_rigid_diaphragms.

    Nodes are created at ``node.node_tag`` (the tag the builder expects),
    NOT at ``int(node_id)`` — SAP identifiers and OpenSees tags only
    coincide for the first few sequentially-parsed nodes.  Using the
    MeshModel's tags means every node referenced by a diaphragm component
    exists in the domain, so ``_apply_rigid_diaphragms`` can verify the
    full group membership.
    """
    import openseespy.opensees as ops

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    for node in builder.mesh_model.nodes.values():
        ops.node(node.node_tag, node.x, node.y, node.z)


def test_diaphragm_constraints_drive_diaphragm_levels(tmp_path):
    """CONSTRAINT DEFINITIONS - DIAPHRAGM + JOINT CONSTRAINT ASSIGNMENTS
    populate ``MeshModel.diaphragm_levels`` and apply without a config override.
    """
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_diaphragm_s2k(tmp_path)

    # Constraint definitions are parsed (DIAPHRAGM, Z axis, GLOBAL coords)
    assert set(md.constraints) == {"D1", "D2"}
    assert md.constraints["D1"].constraint_type == "DIAPHRAGM"
    assert md.constraints["D1"].coord_sys == "GLOBAL"
    assert str(md.constraints["D1"].constraint_data.get("Axis", "")).upper() == "Z"

    # Joint assignments map SAP joint labels to constraint names
    assert md.constraint_assignments["1"] == "D1"
    assert md.constraint_assignments["6"] == "D2"

    # Preprocessing derives diaphragm levels from the S2K constraints
    assert mm.diaphragm_levels == [10000.0, 20000.0]

    # AnalysisBuilder applies rigid diaphragms with NO config override
    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 2  # one rigidDiaphragm per detected level
    finally:
        ops.wipe()


def test_rigid_diaphragms_false_disables_detected_levels(tmp_path):
    """Explicit ``rigid_diaphragms: False`` suppresses detected levels."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_diaphragm_s2k(tmp_path)
    assert mm.diaphragm_levels == [10000.0, 20000.0]

    builder = AnalysisBuilder(mm, {"verbose": False, "rigid_diaphragms": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 0  # explicit opt-out — even though levels were detected
    finally:
        ops.wipe()


def test_restrained_diaphragm_only_node_survives_orphan_filter(tmp_path):
    """A restrained node referenced only by a DIAPHRAGM constraint is kept.

    Joint 3 is a diaphragm-only node (no frame element references it) but is
    connected to the active column-top joints 1/2 through the rigidDiaphragm
    MPC.  Restraining it and then dropping it as an orphan would silently
    discard its support, so the orphan filter must retain the node and its
    restraint.
    """
    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _diaphragm_constraint_s2k_data()
    data["JOINT RESTRAINT ASSIGNMENTS"] = [
        {"Joint": 3, "U1": True, "U2": True, "U3": True, "R1": True, "R2": True, "R3": True},
    ]
    json_path = tmp_path / "diaphragm_restrained.json"
    json_path.write_text(json.dumps(data))

    md = SAP2000Parser.from_json(json_path).get_model_data()
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})

    # Joint 3 is diaphragm-only but restrained — it must survive and keep its
    # support rather than being discarded by the orphan-node pass.
    assert "3" in mm.nodes
    assert "3" in mm.restraints
    assert mm.restraints["3"].dofs[2] == 1  # vertical DOF retained


def test_unrestrained_diaphragm_only_node_is_dropped(tmp_path):
    """An element-less, unrestrained node referenced only by a DIAPHRAGM
    constraint is an orphan: ``rigidDiaphragm`` couples only the in-plane
    DOFs (ux, uy, rz), so keeping such a node would leave uz/rx/ry free and
    singular the domain."""
    _md, mm = _parse_diaphragm_s2k(tmp_path)
    # Joints 3 and 6 are diaphragm-only (no frame element) and unrestrained,
    # so the orphan-node pass drops them; the frame joints survive.
    assert "3" not in mm.nodes
    assert "6" not in mm.nodes
    assert {"1", "2", "4", "5"} <= set(mm.nodes)


def test_disabled_diaphragm_drops_restrained_diaphragm_only_node(tmp_path):
    """``rigid_diaphragms: False`` disables the diaphragm MPC, so a node kept
    only by the diaphragm has nothing to tie it to the model.  It is dropped
    (with its restraint) rather than left as a fixed but disconnected point."""
    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _diaphragm_constraint_s2k_data()
    data["JOINT RESTRAINT ASSIGNMENTS"] = [
        {"Joint": 3, "U1": True, "U2": True, "U3": True, "R1": True, "R2": True, "R3": True},
    ]
    json_path = tmp_path / "diaphragm_disabled_restrained.json"
    json_path.write_text(json.dumps(data))

    md = SAP2000Parser.from_json(json_path).get_model_data()
    mm = preprocess_model(
        md, {"split_elements": False, "verbose": False, "rigid_diaphragms": False}
    )

    assert "3" not in mm.nodes
    assert "3" not in mm.restraints


# ============================================================================
# BODY-constraint MPC emission — ops call spy
# ============================================================================


class _OpsCallSpy:
    """Proxy ``ops``, recording (and optionally forbidding) selected calls.

    The builder reaches OpenSees through its own module global (``_cm.ops``),
    so tests swap in this spy to observe the MPCs it emits without inspecting
    the real domain.  Attributes that are neither watched nor forbidden are
    proxied straight through to the real module.

    Args:
        real_ops: The real ``openseespy.opensees`` module.
        watched: Call names to record in :attr:`calls`.
        forbidden: Call names that must never be invoked (they raise
            ``AssertionError`` if they are).
    """

    def __init__(self, real_ops, watched=(), forbidden=()):
        self._real = real_ops
        self._forbidden = frozenset(forbidden)
        self.calls = {name: [] for name in watched}

    def __getattr__(self, item):
        if item in self._forbidden:

            def _must_not_be_called(*args):
                raise AssertionError(f"{item} must not be called")

            return _must_not_be_called
        if item in self.calls:

            def _record(*args):
                self.calls[item].append(args)
                return getattr(self._real, item)(*args)

            return _record
        return getattr(self._real, item)


def test_body_constraints_detected_and_applied(tmp_path):
    """``CONSTRAINT DEFINITIONS - BODY`` groups are recorded on the MeshModel
    and applied as 6-DOF ``rigidLink('beam')`` MPCs."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees import _constraints as _cm
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_body_s2k(tmp_path)

    # Parsed as a BODY constraint and assigned to joints 1-3.
    assert md.constraints["Fix"].constraint_type == "BODY"
    assert md.constraint_assignments["1"] == "Fix"

    # Recorded on the MeshModel as one rigid-body group with all six DOFs
    # enabled (the fixture sets every UX/UY/UZ/RX/RY/RZ flag to Yes).
    assert [name for name, _ids, _flags in mm.rigid_body_components] == ["Fix"]
    _name, body_ids, dof_flags = mm.rigid_body_components[0]
    assert set(body_ids) == {"1", "2", "3"}
    assert dof_flags == [True, True, True, True, True, True]
    # Orphan removal must keep every body joint, even unconnected ones.
    assert {"1", "2", "3"} <= set(mm.nodes)

    # The builder emits one rigidLink per non-master group node.
    real_ops = _cm.ops
    spy = _OpsCallSpy(real_ops, watched=("rigidLink",))

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        _cm.ops = spy
        assert builder._apply_rigid_bodies() == 1
        calls = spy.calls["rigidLink"]
        assert len(calls) == 2  # 3 joints -> 1 master + 2 slaves
        assert all(call[0] == "beam" for call in calls)
        assert len({call[1] for call in calls}) == 1  # single master
    finally:
        _cm.ops = real_ops
        ops.wipe()


def test_rigid_bodies_false_disables(tmp_path):
    """``apply_rigid_bodies: False`` suppresses BODY constraints."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_body_s2k(tmp_path)
    assert mm.rigid_body_components  # detection is unconditional

    builder = AnalysisBuilder(mm, {"verbose": False, "apply_rigid_bodies": False})
    try:
        _make_in_memory_domain(builder, md)
        assert builder._apply_rigid_bodies() == 0
    finally:
        ops.wipe()


def test_body_constraints_partial_flags_use_equal_dof(tmp_path):
    """A BODY constraint with only some DOF flags enabled ties just those DOFs.

    Full all-six-flag groups use ``ops.rigidLink('beam')`` (see
    ``test_body_constraints_detected_and_applied``); any partial combination
    must fall back to ``ops.equalDOF`` on the enabled DOFs only.
    """

    import openseespy.opensees as ops

    from fea_toolkit.opensees import _constraints as _cm
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _body_constraint_s2k_data()
    # Tie translations only; leave all three rotations free.
    data["CONSTRAINT DEFINITIONS - BODY"][0].update({"RX": "No", "RY": "No", "RZ": "No"})
    json_path = tmp_path / "body_partial.json"
    json_path.write_text(json.dumps(data))

    md = SAP2000Parser.from_json(json_path).get_model_data()
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})

    # The enabled-DOF flags survive preprocessing, in OpenSees DOF order.
    _name, _ids, dof_flags = mm.rigid_body_components[0]
    assert dof_flags == [True, True, True, False, False, False]

    real_ops = _cm.ops
    spy = _OpsCallSpy(real_ops, watched=("equalDOF",), forbidden=("rigidLink",))

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        _cm.ops = spy
        assert builder._apply_rigid_bodies() == 1
        # 3 joints -> 1 master + 2 slaves, each tied on DOFs 1, 2, 3 only.
        calls = spy.calls["equalDOF"]
        assert len(calls) == 2
        assert all(call[2:] == (1, 2, 3) for call in calls)
        assert len({call[0] for call in calls}) == 1  # single master
    finally:
        _cm.ops = real_ops
        ops.wipe()


def test_body_constraint_failure_raises(tmp_path):
    """A failed rigid MPC call aborts instead of returning a partial body.

    ``build_domain()`` must not receive a domain where some (but not all) of
    a BODY group's slaves were tied, so ``_apply_rigid_bodies`` re-raises the
    failure rather than logging it and returning.
    """
    import openseespy.opensees as ops

    from fea_toolkit.opensees import _constraints as _cm
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_body_s2k(tmp_path)
    real_ops = _cm.ops

    class _Failing:
        def __getattr__(self, item):
            return getattr(real_ops, item)

        def rigidLink(self, *args):
            raise RuntimeError("boom")

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        _cm.ops = _Failing()
        with pytest.raises(RuntimeError, match="BODY constraint 'Fix'"):
            builder._apply_rigid_bodies()
    finally:
        _cm.ops = real_ops
        ops.wipe()


def test_diaphragm_same_z_constraints_stay_separate(tmp_path):
    """Two DIAPHRAGM constraints at the same Z produce two distinct
    ``rigidDiaphragm`` calls (per-constraint grouping preserved)."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    data = _diaphragm_constraint_s2k_data()
    # Move D2's joints (4,5,6) down to Z=10000 so D1 and D2 both sit at
    # the same elevation and only the per-constraint grouping separates them.
    data["JOINT COORDINATES"] = [
        {"Joint": 1, "XorR": 0.0, "Y": 0.0, "Z": 10000.0},
        {"Joint": 2, "XorR": 5000.0, "Y": 0.0, "Z": 10000.0},
        {"Joint": 3, "XorR": 0.0, "Y": 5000.0, "Z": 10000.0},
        {"Joint": 4, "XorR": 20000.0, "Y": 0.0, "Z": 10000.0},
        {"Joint": 5, "XorR": 25000.0, "Y": 0.0, "Z": 10000.0},
        {"Joint": 6, "XorR": 20000.0, "Y": 5000.0, "Z": 10000.0},
    ]

    from fea_toolkit.opensees.preprocessor import preprocess_model

    json_path = tmp_path / "diaphragm_same_z.json"
    json_path.write_text(json.dumps(data))
    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})

    # D1 and D2 both sit at Z=10000 → 2 components at the same Z
    assert mm.diaphragm_levels == [10000.0]
    comps = mm.diaphragm_components
    assert len(comps) == 2
    assert all(abs(z - 10000.0) < 1e-6 for z, _ids in comps)
    # D1 group = joints 1,2,3 ; D2 group = joints 4,5,6 (both at Z=10000)
    group_sizes = sorted(len(ids) for _z, ids in comps)
    assert group_sizes == [3, 3]

    # Two rigidDiaphragm calls at the same elevation — one per group
    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 2  # per-constraint, not per-level
    finally:
        ops.wipe()


def test_rigid_diaphragms_explicit_node_groups(tmp_path):
    """``rigid_diaphragms: [ {name, nodes}, ... ]`` bypasses detection and
    emits one rigidDiaphragm per explicit group."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md, _mm0 = _parse_diaphragm_s2k(tmp_path)
    # Suppress all detection except the two explicit node-based groups.
    # Group A = joints 1-3 (Z=10000), Group B = joints 4-6 (Z=20000).
    config = {
        "split_elements": False,
        "verbose": False,
        "rigid_diaphragms": [
            {"name": "wing_a", "nodes": ["1", "2", "3"]},
            {"name": "wing_b", "nodes": ["4", "5", "6"]},
        ],
    }
    mm = preprocess_model(md, config)

    # Explicit groups populate components; levels are derived from them
    assert len(mm.diaphragm_components) == 2
    assert mm.diaphragm_components[0][1] == ["1", "2", "3"]
    assert mm.diaphragm_components[1][1] == ["4", "5", "6"]
    assert mm.diaphragm_levels == [10000.0, 20000.0]

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 2  # one per explicit group
    finally:
        ops.wipe()


def _make_slab_levels_model():
    """MeshModel with slab-derived levels and NO explicit constraint groups.

    Mirrors the Project B scenario that regressed in commit 1cf374d:
    ``diaphragm_levels`` populated from horizontal slab areas,
    ``diaphragm_components`` empty.
    """
    from fea_toolkit.model.mesh_model import MeshModel
    from fea_toolkit.model.sap_data import Node

    coords = [
        (0.0, 0.0, 4.0),
        (6.0, 0.0, 4.0),
        (6.0, 6.0, 4.0),
        (0.0, 6.0, 4.0),  # slab 1
        (0.0, 0.0, 8.0),
        (6.0, 0.0, 8.0),
        (6.0, 6.0, 8.0),
        (0.0, 6.0, 8.0),  # slab 2
    ]
    nodes = {str(i): Node(str(i), i, x, y, z) for i, (x, y, z) in enumerate(coords, 1)}
    return MeshModel(
        nodes=nodes,
        frame_elements={},
        frame_assignments={},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        diaphragm_levels=[4.0, 8.0],
        diaphragm_components=[],
    )


def test_rigid_diaphragms_absent_slab_levels_not_applied():
    """Absent ``rigid_diaphragms`` + slab-derived levels only ⇒ no rigid
    diaphragms.  Regression guard for commit 1cf374d, which auto-applied to
    slab levels and regressed gravity convergence on the Project B building."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    mm = _make_slab_levels_model()
    assert mm.diaphragm_levels == [4.0, 8.0]
    assert mm.diaphragm_components == []

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, mm)
        n = builder._apply_rigid_diaphragms()
        assert n == 0  # slab-derived levels must NOT be auto-applied
    finally:
        ops.wipe()


def test_rigid_diaphragms_true_creates_from_levels():
    """``rigid_diaphragms: True`` explicitly creates from slab levels."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    mm = _make_slab_levels_model()
    builder = AnalysisBuilder(mm, {"verbose": False, "rigid_diaphragms": True})
    try:
        _make_in_memory_domain(builder, mm)
        n = builder._apply_rigid_diaphragms()
        assert n == 2  # one rigidDiaphragm per slab level
    finally:
        ops.wipe()


def test_rigid_diaphragms_false_wins_over_explicit_constraints(tmp_path):
    """``rigid_diaphragms: False`` suppresses even explicit S2K constraint
    groups — the explicit opt-out always wins."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_diaphragm_s2k(tmp_path)
    assert mm.diaphragm_components  # explicit S2K groups present

    builder = AnalysisBuilder(mm, {"verbose": False, "rigid_diaphragms": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 0
    finally:
        ops.wipe()


def test_null_area_flagged_from_none_section(tmp_path):
    """An area assigned SAP2000's built-in "NONE" section is a null object."""
    data = {
        "PROGRAM CONTROL": [{"CurrUnits": "kN, m, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0.0, "Y": 0.0, "Z": 0.0},
            {"Joint": 2, "XorR": 4.0, "Y": 0.0, "Z": 0.0},
            {"Joint": 3, "XorR": 4.0, "Y": 4.0, "Z": 0.0},
            {"Joint": 4, "XorR": 0.0, "Y": 4.0, "Z": 0.0},
        ],
        "AREA SECTION ASSIGNMENTS": [
            {"Area": "A1", "Section": "SLAB"},
            {"Area": "A2", "Section": "NONE"},
        ],
        "CONNECTIVITY - AREA": [
            {"Area": "A1", "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
            {"Area": "A2", "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4},
        ],
    }
    json_path = tmp_path / "null.json"
    json_path.write_text(json.dumps(data))
    md = SAP2000Parser.from_json(json_path).get_model_data()

    assert md.area_elements["A1"].null is False
    assert md.area_elements["A1"].opening is False
    assert md.area_elements["A2"].null is True
    assert md.area_elements["A2"].opening is False
    assert md.opening_area_ids == set()
    assert md.null_area_ids == {"A2"}


def test_rigid_diaphragms_explicit_selection_groups(tmp_path):
    """``rigid_diaphragms: [ {name, selection}, ... ]`` resolves nodes from
    matching area elements and emits one rigidDiaphragm per group."""

    import openseespy.opensees as ops

    from fea_toolkit.model.selection import Selection
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _diaphragm_constraint_s2k_data()
    # Add a horizontal slab centred at Z=15000 covering joints 4-6 and 9
    data["JOINT COORDINATES"] += [
        {"Joint": 9, "XorR": 0.0, "Y": 0.0, "Z": 15000.0},
    ]
    data["AREA SECTION PROPERTIES"] = [
        {"Section": "SLAB", "Material": "CONC", "Thickness": 150.0},
    ]
    data["AREA SECTION ASSIGNMENTS"] = [{"Area": "A1", "Section": "SLAB"}]
    data["CONNECTIVITY - AREA"] = [
        {"Area": "A1", "Joint1": 4, "Joint2": 5, "Joint3": 6, "Joint4": 9},
    ]
    data["MATERIAL PROPERTIES 01 - GENERAL"] += [
        {"Material": "CONC", "Type": "Concrete"},
    ]
    data["MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"] += [
        {"Material": "CONC", "E1": 25000.0, "U12": 0.2},
    ]

    json_path = tmp_path / "diaphragm_selection.json"
    json_path.write_text(json.dumps(data))
    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()

    config = {
        "create_shells": True,
        "split_elements": False,
        "verbose": False,
        "rigid_diaphragms": [
            {
                "name": "roof_diaphragm",
                "selection": Selection(
                    element_types=["Area"],
                    sections=["SLAB"],
                ),
            }
        ],
    }
    mm = preprocess_model(md, config)

    # Selection resolves the slab's vertex nodes (4,5,6,9) into one group
    assert len(mm.diaphragm_components) == 1
    _z, node_ids = mm.diaphragm_components[0]
    assert set(node_ids) == {"4", "5", "6", "9"}

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 1  # one group from the slab selection
    finally:
        ops.wipe()


def test_rigid_diaphragms_true_forces_storey_fallback(tmp_path):
    """``rigid_diaphragms: True`` skips S2K constraints and derives one
    diaphragm per identified storey instead."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md, _mm0 = _parse_diaphragm_s2k(tmp_path)
    config = {
        "split_elements": False,
        "verbose": False,
        "rigid_diaphragms": True,
    }
    mm = preprocess_model(md, config)

    # S2K constraints are ignored; storey detection clusters Z=10000/20000.
    # identify_stories returns one storey per distinct node Z cluster.
    assert set(mm.diaphragm_levels) == {10000.0, 20000.0}
    assert len(mm.diaphragm_components) == 2

    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        n = builder._apply_rigid_diaphragms()
        assert n == 2  # one per storey
    finally:
        ops.wipe()


def test_legacy_z_list_merges_and_warns(tmp_path, caplog):
    """A legacy ``rigid_diaphragms: [z1, z2, ...]`` list logs a warning when
    the model recorded per-group components, then merges all nodes near each
    elevation into one rigidDiaphragm per elevation."""
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_diaphragm_s2k(tmp_path)
    assert len(mm.diaphragm_components) == 2  # D1, D2 recorded by S2K

    # A plain list is the legacy Z-list form — forces per-elevation merging
    builder = AnalysisBuilder(mm, {"verbose": False, "rigid_diaphragms": [10000.0, 20000.0]})
    try:
        with caplog.at_level(logging.WARNING, logger="fea_toolkit.opensees.analysis_builder"):
            _make_in_memory_domain(builder, md)
            n = builder._apply_rigid_diaphragms()
        assert n == 2  # one merged diaphragm per elevation
        assert any("legacy [z1, z2, ...] list will merge" in r.getMessage() for r in caplog.records)
    finally:
        ops.wipe()


def test_diaphragm_missing_node_raises_runtime_error(tmp_path):
    """A diaphragm component whose nodes are absent from the OpenSees domain
    raises RuntimeError instead of silently building a reduced diaphragm."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    md, mm = _parse_diaphragm_s2k(tmp_path)
    builder = AnalysisBuilder(mm, {"verbose": False})
    try:
        _make_in_memory_domain(builder, md)
        # Remove D2's two domain nodes.  D1's group (1,2,3) stays present, so
        # the first component applies and the D2 component (["4","5","6"])
        # hits node tag 4 — no longer in the domain — triggering the guard.
        # (Joint "6" is an orphan dropped by remove_floating_nodes, so it is
        # already absent from ``mesh_model.nodes`` and skipped by the builder.)
        for nid in ("4", "5"):
            ops.remove("node", mm.nodes[nid].node_tag)
        with pytest.raises(RuntimeError, match="does not exist in the OpenSees domain"):
            builder._apply_rigid_diaphragms()
    finally:
        ops.wipe()


def test_diaphragm_z_tolerance_propagates_to_mesh_model(tmp_path):
    """``diaphragm_z_tolerance`` flows from config onto MeshModel (default
    0.01), so the builder uses the same unit-consistent tolerance."""
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md, _mm0 = _parse_diaphragm_s2k(tmp_path)

    # Default
    mm = preprocess_model(md, {"split_elements": False, "verbose": False})
    assert mm.diaphragm_z_tolerance == 0.01

    # Config override
    mm2 = preprocess_model(
        md,
        {"split_elements": False, "verbose": False, "diaphragm_z_tolerance": 0.05},
    )
    assert mm2.diaphragm_z_tolerance == 0.05


def test_area_diaphragm_z_span_uses_area_diaphragm_z_tolerance(tmp_path):
    """Nearly-horizontal slabs drive Source-3 diaphragm detection; the Z-span
    threshold follows ``area_diaphragm_z_tolerance`` (default 0.5 for
    detection), independent of the builder's ``diaphragm_z_tolerance``."""

    from fea_toolkit.opensees.preprocessor import preprocess_model

    data = _diaphragm_constraint_s2k_data()
    # Drop the DIAPHRAGM constraint tables so only area elements remain
    data.pop("CONSTRAINT DEFINITIONS - DIAPHRAGM")
    data.pop("JOINT CONSTRAINT ASSIGNMENTS")
    # A1: flush slab at Z=10000.  A2: skewed slab with Z-span 0.4.
    data["JOINT COORDINATES"] += [
        {"Joint": 9, "XorR": 5000.0, "Y": 5000.0, "Z": 10000.0},
        {"Joint": 10, "XorR": 5000.0, "Y": 5000.0, "Z": 20000.4},
        {"Joint": 11, "XorR": 0.0, "Y": 5000.0, "Z": 20000.4},
    ]
    data["AREA SECTION PROPERTIES"] = [
        {"Section": "SLAB", "Material": "CONC", "Thickness": 150.0},
    ]
    data["AREA SECTION ASSIGNMENTS"] = [
        {"Area": "A1", "Section": "SLAB"},
        {"Area": "A2", "Section": "SLAB"},
    ]
    data["CONNECTIVITY - AREA"] = [
        {"Area": "A1", "Joint1": 1, "Joint2": 2, "Joint3": 9, "Joint4": 3},
        {"Area": "A2", "Joint1": 4, "Joint2": 5, "Joint3": 10, "Joint4": 11},
    ]
    data["MATERIAL PROPERTIES 01 - GENERAL"] += [
        {"Material": "CONC", "Type": "Concrete"},
    ]
    data["MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"] += [
        {"Material": "CONC", "E1": 25000.0, "U12": 0.2},
    ]

    def _levels(tol):
        cfg = {"create_shells": True, "split_elements": False, "verbose": False}
        if tol is not None:
            cfg["area_diaphragm_z_tolerance"] = tol
        json_path = tmp_path / f"slab_tol_{tol}.json"
        json_path.write_text(json.dumps(data))
        parser = SAP2000Parser.from_json(json_path)
        return preprocess_model(parser.get_model_data(), cfg).diaphragm_levels

    # Default detection tolerance 0.5: both slabs count (0.4 < 0.5)
    assert len(_levels(None)) == 2
    # Tight tolerance 0.1: the 0.4-span slab is no longer "horizontal"
    assert len(_levels(0.1)) == 1


def test_cardinal_points_default_when_missing(tmp_path):
    """No cardinal point column → defaults to 10 (centroid)."""

    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 4, "Y": 0, "Z": 0},
        ],
        "CONNECTIVITY - FRAME": [
            {"Frame": 1, "JointI": 1, "JointJ": 2},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "SectionName": "B400",
                "Material": "CONC",
                "Shape": "Rectangular",
                "t3": 400,
                "t2": 200,
                "Area": 80000,
                "I33": 1.067e9,
                "I22": 2.667e8,
                "TorsConst": 1.0,
            }
        ],
        "FRAME SECTION ASSIGNMENTS": [
            {"Frame": 1, "AnalSect": "B400"},
        ],
    }
    json_path = tmp_path / "no_cardinal.json"
    with open(json_path, "w") as f:
        json.dump(data, f)
    parser = SAP2000Parser.from_json(json_path)
    md = parser.get_model_data()
    assert md.frame_elements["1"].cardinal_point == 10


# ============================================================================
# Cardinal points, section geometry, and stiffness modifiers
# ============================================================================


class TestCardinalPointOffsets:
    """Tests for SAP2000Parser._cardinal_point_offset()."""

    def _offset(self, num, D=0.4, B=0.3):
        return SAP2000Parser._cardinal_point_offset(num, D, B)

    def test_centroid_is_zero(self):
        """Cardinal point 10 (centroid) → (0, 0)."""
        assert self._offset(10) == (0.0, 0.0)

    def test_shear_center_is_zero(self):
        """Cardinal point 11 (shear centre) → (0, 0)."""
        assert self._offset(11) == (0.0, 0.0)

    def test_bottom_left(self):
        """Cardinal point 1 (bottom left)."""
        off_y, off_z = self._offset(1, D=0.4, B=0.3)
        assert off_y == pytest.approx(0.2)  # 0.5 * 0.4 (depth on local y)
        assert off_z == pytest.approx(0.15)  # 0.5 * 0.3 (width on local z)

    def test_bottom_center(self):
        """Cardinal point 2 (bottom centre) → y=+half-depth, z=0."""
        off_y, off_z = self._offset(2, D=0.4, B=0.3)
        assert off_y == pytest.approx(0.2)
        assert off_z == pytest.approx(0.0)

    def test_bottom_right(self):
        """Cardinal point 3 (bottom right) → y=+half-depth, z=-half-width."""
        off_y, off_z = self._offset(3, D=0.4, B=0.3)
        assert off_y == pytest.approx(0.2)
        assert off_z == pytest.approx(-0.15)

    def test_middle_left(self):
        """Cardinal point 4 (middle left) → y=0, z=+half-width."""
        off_y, off_z = self._offset(4, D=0.4, B=0.3)
        assert off_y == pytest.approx(0.0)
        assert off_z == pytest.approx(0.15)

    def test_middle_center(self):
        """Cardinal point 5 (middle centre) → (0, 0)."""
        assert self._offset(5) == (0.0, 0.0)

    def test_middle_right(self):
        """Cardinal point 6 (middle right) → y=0, z=-half-width."""
        off_y, off_z = self._offset(6, D=0.4, B=0.3)
        assert off_y == pytest.approx(0.0)
        assert off_z == pytest.approx(-0.15)

    def test_top_left(self):
        """Cardinal point 7 (top left) → y=-half-depth, z=+half-width."""
        off_y, off_z = self._offset(7, D=0.4, B=0.3)
        assert off_y == pytest.approx(-0.2)
        assert off_z == pytest.approx(0.15)

    def test_top_center(self):
        """Cardinal point 8 (top centre) → y=-half-depth, z=0."""
        off_y, off_z = self._offset(8, D=0.4, B=0.3)
        assert off_y == pytest.approx(-0.2)
        assert off_z == pytest.approx(0.0)

    def test_top_right(self):
        """Cardinal point 9 (top right) → y=-half-depth, z=-half-width."""
        off_y, off_z = self._offset(9, D=0.4, B=0.3)
        assert off_y == pytest.approx(-0.2)
        assert off_z == pytest.approx(-0.15)

    def test_circular_section_uses_depth_for_both(self):
        """For circular sections, B is 0 so D is used for both axes."""
        off_y, off_z = self._offset(1, D=0.5, B=0.0)  # circular
        assert off_y == pytest.approx(0.25)  # 0.5 * 0.5
        assert off_z == pytest.approx(0.25)  # 0.5 * 0.5

    def test_invalid_cardinal_point_returns_zero(self):
        """Cardinal point outside 1–11 → (0, 0)."""
        assert self._offset(99) == (0.0, 0.0)
        assert self._offset(0) == (0.0, 0.0)

    def test_centroid_uses_cg_offset(self):
        """Point 10 shifts the bbox-centred profile onto the true centroid."""
        off_y, off_z = SAP2000Parser._cardinal_point_offset(
            10, D=0.4, B=0.3, cg_offset_2=0.02, cg_offset_3=0.05
        )
        assert off_y == pytest.approx(-0.02)
        assert off_z == pytest.approx(-0.05)

    def test_shear_centre_uses_cg_plus_eccentricity(self):
        """Point 11 = centroid offset + shear-centre eccentricity."""
        off_y, off_z = SAP2000Parser._cardinal_point_offset(
            11,
            D=0.4,
            B=0.3,
            cg_offset_2=0.02,
            cg_offset_3=0.05,
            ecc_v2=0.01,
            ecc_v3=-0.03,
        )
        assert off_y == pytest.approx(-(0.02 + 0.01))
        assert off_z == pytest.approx(-(0.05 - 0.03))

    def test_points_1_to_9_ignore_cg_offset(self):
        """Bounding-box cardinal points are unaffected by the centroid offset."""
        base = self._offset(8, D=0.4, B=0.3)
        with_cg = SAP2000Parser._cardinal_point_offset(
            8, D=0.4, B=0.3, cg_offset_2=0.02, cg_offset_3=0.05
        )
        assert base == with_cg


class TestParseCardinalPoint:
    """Tests for SAP2000Parser._parse_cardinal_point()."""

    def test_labelled_string(self):
        """Modern SAP2000 labelled form → leading integer."""
        assert SAP2000Parser._parse_cardinal_point("8 (top center)") == 8
        assert SAP2000Parser._parse_cardinal_point("10 (centroid)") == 10
        assert SAP2000Parser._parse_cardinal_point("2 (bottom center)") == 2

    def test_bare_integer(self):
        """Legacy / E2K bare-integer form is accepted."""
        assert SAP2000Parser._parse_cardinal_point(8) == 8
        assert SAP2000Parser._parse_cardinal_point("8") == 8

    def test_invalid_returns_none(self):
        """Unreadable cells → None."""
        assert SAP2000Parser._parse_cardinal_point(None) is None
        assert SAP2000Parser._parse_cardinal_point(True) is None
        assert SAP2000Parser._parse_cardinal_point("centroid") is None

    def test_fractional_labelled_rejected(self):
        """A fractional labelled value is rejected, not truncated.

        ``"8.7 (top center)"`` must not read as cardinal point 8: the
        labelled form captures the complete numeric prefix (the bare ``"8.7"``
        form already did) and the integral check then rejects it.  The
        signed prefix is captured whole too, so ``"-2.5 (bottom center)"``
        no longer resolves to cardinal point 2.
        """
        assert SAP2000Parser._parse_cardinal_point("8.7 (top center)") is None
        assert SAP2000Parser._parse_cardinal_point("8.7") is None
        assert SAP2000Parser._parse_cardinal_point("-2.5 (bottom center)") is None

    def test_exponent_notation_rejected(self):
        """Exponent notation is consumed whole, never truncated to its mantissa.

        ``"8e-1 (top center)"`` is 0.8, not cardinal point 8: the labelled-form
        regex consumes the exponent (and requires a token boundary), so the
        integral check rejects it instead of reading the mantissa.
        """
        assert SAP2000Parser._parse_cardinal_point("8e-1 (top center)") is None
        assert SAP2000Parser._parse_cardinal_point("8e-1") is None
        # An integral exponent still resolves (1e1 == 10), proving the exponent
        # is consumed rather than silently dropped.
        assert SAP2000Parser._parse_cardinal_point("1e1 (centroid)") == 10

    def test_trailing_junk_rejected(self):
        """A stray alphanumeric suffix is not a token boundary.

        ``"8.7x"`` must not read as cardinal point 8: the previous word-
        boundary anchor let the regex backtrack to the leading ``8`` (the
        ``8`` to ``.`` transition *is* a word boundary), so the malformed cell
        resolved to a valid-looking 8.  The lookahead now requires only
        optional whitespace before an opening parenthesis or the end of the
        string after the complete number, rejecting the junk-suffixed cell —
        including a bare trailing word such as ``"8 invalid"`` — outright
        while the valid labelled form still parses.
        """
        assert SAP2000Parser._parse_cardinal_point("8.7x") is None
        assert SAP2000Parser._parse_cardinal_point("8x") is None
        assert SAP2000Parser._parse_cardinal_point("8 invalid") is None
        assert SAP2000Parser._parse_cardinal_point("8.7 (top center)") is None
        assert SAP2000Parser._parse_cardinal_point("8 (top center)") == 8


class TestSectionDepthWidth:
    """Tests for SAP2000Parser._get_section_depth_width()."""

    def test_isection(self):
        sec = ISection("W360", "I/Wide Flange", "Steel", depth=0.36, bf=0.17)
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.36) == D
        assert pytest.approx(0.17) == B

    def test_pipe_section(self):
        sec = PipeSection("P200", "Pipe", "Steel", od=0.219)
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.219) == D
        assert pytest.approx(0.219) == B

    def test_box_section(self):
        sec = BoxSection("B300", "Box/Tube", "Steel", depth=0.3, bf=0.2)
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.3) == D
        assert pytest.approx(0.2) == B

    def test_rectangular_section(self):
        sec = RectangularSection("R400", "Rectangular", "Concrete", depth=0.4, bf=0.3)
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.4) == D
        assert pytest.approx(0.3) == B

    def test_circular_section(self):
        sec = CircularSection("C500", "Circle", "Steel", diameter=0.5)
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.5) == D
        assert pytest.approx(0.5) == B

    def test_concrete_rectangular_section(self):
        sec = ConcreteRectangularSection(
            "CR400",
            "Concrete Rectangular",
            "C30",
            A=0.16,
            I33=0.002133,
            I22=0.002133,
            J=0.0036,
            depth=0.4,
            bf=0.3,
            cover=0.04,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.02,
            bot_bar_dia=0.02,
        )
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.4) == D
        assert pytest.approx(0.3) == B

    def test_concrete_circular_section(self):
        sec = ConcreteCircularSection(
            "CC500",
            "Concrete Circular",
            "C30",
            A=0.196,
            I33=0.00307,
            I22=0.00307,
            J=0.00613,
            diameter=0.5,
            cover=0.04,
            bar_count=8,
            bar_dia=0.02,
        )
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert pytest.approx(0.5) == D
        assert pytest.approx(0.5) == B

    def test_general_section_returns_zero(self):
        sec = type("GenSection", (), {"depth": 0, "bf": 0})()
        D, B = SAP2000Parser._get_section_depth_width(sec)
        assert D == 0.0
        assert B == 0.0


class TestMergeCardinalIntoOffsets:
    """Tests for SAP2000Parser._merge_cardinal_into_offsets()."""

    def _make_parser(self):
        return SAP2000Parser.__new__(SAP2000Parser)

    def test_centroid_no_offset(self):
        """Cardinal point 10 (centroid) → no change to offsets."""
        parser = self._make_parser()
        elements = {"1": FrameElement("1", 1, "N1", "N2", cardinal_point=10)}
        sections = {}
        assignments = {}
        offsets = {"1": FrameEndOffset(end_i=0.1, end_j=0.1)}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, offsets)
        assert result["1"].off_y_i == 0.0
        assert result["1"].off_z_i == 0.0

    def test_top_center_adds_offset(self):
        """Cardinal point 8 (top centre) on a 0.4 m deep I-section."""
        parser = self._make_parser()
        elements = {"B1": FrameElement("B1", 10, "N1", "N2", cardinal_point=8)}
        sections = {
            "Sec1": ISection(
                "Sec1",
                "I/Wide Flange",
                "Steel",
                depth=0.4,
                bf=0.2,
                A=0.01,
                I33=1e-4,
                I22=1e-5,
                J=1e-6,
            )
        }
        assignments = {"B1": "Sec1"}
        offsets = {}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, offsets)
        assert result["B1"].off_y_i == pytest.approx(-0.2)
        assert result["B1"].off_y_j == pytest.approx(-0.2)
        assert result["B1"].off_z_i == 0.0
        assert result["B1"].off_z_j == 0.0

    def test_bottom_center_adds_offset(self):
        """Cardinal point 2 (bottom centre) on a 300 mm deep section."""
        parser = self._make_parser()
        elements = {"C1": FrameElement("C1", 5, "N1", "N2", cardinal_point=2)}
        sections = {
            "Sec2": RectangularSection(
                "Sec2",
                "Rectangular",
                "Concrete",
                depth=0.3,
                bf=0.3,
                A=0.09,
                I33=1e-3,
                I22=1e-3,
                J=1e-4,
            )
        }
        assignments = {"C1": "Sec2"}
        offsets = {"C1": FrameEndOffset(end_i=0.05, end_j=0.05)}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, offsets)
        # Longitudinal offsets preserved
        assert result["C1"].end_i == pytest.approx(0.05)
        assert result["C1"].end_j == pytest.approx(0.05)
        # Cardinal offset added
        assert result["C1"].off_y_i == pytest.approx(0.15)  # 0.5 * 0.3
        assert result["C1"].off_y_j == pytest.approx(0.15)

    def test_unknown_section_skipped(self):
        """Frame with no matching section → no offset added."""
        parser = self._make_parser()
        elements = {"X1": FrameElement("X1", 1, "N1", "N2", cardinal_point=8)}
        sections = {}
        assignments = {"X1": "MissingSec"}
        offsets = {}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, offsets)
        assert "X1" not in result

    def test_asymmetric_section_centroid_shifted(self):
        """CP 10 on a channel: profile shifted onto the true (CG-offset) centroid."""
        parser = self._make_parser()
        elements = {"CH1": FrameElement("CH1", 7, "N1", "N2", cardinal_point=10)}
        sections = {
            "Chan": ChannelSection(
                "Chan",
                "Channel",
                "Steel",
                depth=0.4,
                bf=0.1,
                tf=0.01,
                tw=0.008,
                A=0.006,
                I33=1.0e-4,
                I22=1.0e-5,
                J=1.0e-6,
                cg_offset_3=0.03,
            )
        }
        assignments = {"CH1": "Chan"}
        offsets = {}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, offsets)
        # Centroid offset along local 3 → bbox-centred profile shifted by -CGOffset3.
        assert result["CH1"].off_z_i == pytest.approx(-0.03)
        assert result["CH1"].off_z_j == pytest.approx(-0.03)
        assert result["CH1"].off_y_i == pytest.approx(0.0)
        assert result["CH1"].off_y_j == pytest.approx(0.0)

    def test_symmetric_section_centroid_no_offset(self):
        """CP 10 on a symmetric section → no offset record created (unchanged)."""
        parser = self._make_parser()
        elements = {"B1": FrameElement("B1", 1, "N1", "N2", cardinal_point=10)}
        sections = {
            "Sec": RectangularSection(
                "Sec",
                "Rectangular",
                "Concrete",
                depth=0.4,
                bf=0.3,
                A=0.12,
                I33=1.6e-3,
                I22=9.0e-4,
                J=1.0e-3,
            )
        }
        assignments = {"B1": "Sec"}
        result = parser._merge_cardinal_into_offsets(elements, sections, assignments, {})
        assert "B1" not in result


class TestStiffnessModifiers:
    """Tests for section stiffness modifier parsing and application."""

    def test_modifiers_parsed_from_section_table(self, tmp_path):
        """AMod/I3Mod/I2Mod/JMod parsed from FRAME SECTION PROPERTIES."""

        data = {
            "PROGRAM CONTROL": [
                {"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}
            ],
            "JOINT COORDINATES": [
                {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
                {"Joint": 2, "XorR": 6, "Y": 0, "Z": 0},
            ],
            "FRAME SECTION PROPERTIES 01 - GENERAL": [
                {
                    "SectionName": "CrackedBeam",
                    "Material": "CONC",
                    "Shape": "Rectangular",
                    "t3": 400,
                    "t2": 200,
                    "Area": 80000,
                    "I33": 1.067e9,
                    "I22": 2.667e8,
                    "TorsConst": 1.0,
                    "AMod": 1.0,
                    "I3Mod": 0.35,
                    "I2Mod": 0.35,
                    "JMod": 0.35,
                }
            ],
            "FRAME SECTION ASSIGNMENTS": [
                {"Frame": 1, "AnalSect": "CrackedBeam"},
            ],
            "CONNECTIVITY - FRAME": [
                {"Frame": 1, "JointI": 1, "JointJ": 2},
            ],
        }
        json_path = tmp_path / "modifiers.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        parser = SAP2000Parser.from_json(json_path)
        md = parser.get_model_data()
        sec = md.sections["CrackedBeam"]
        assert sec.modifiers.get("AMod") == 1.0
        assert sec.modifiers.get("I3Mod") == 0.35
        assert sec.modifiers.get("I2Mod") == 0.35
        assert sec.modifiers.get("JMod") == 0.35

    def test_default_modifiers_when_missing(self, tmp_path):
        """Sections without modifier columns get empty modifiers dict."""

        data = {
            "PROGRAM CONTROL": [
                {"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}
            ],
            "JOINT COORDINATES": [
                {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
                {"Joint": 2, "XorR": 6, "Y": 0, "Z": 0},
            ],
            "FRAME SECTION PROPERTIES 01 - GENERAL": [
                {
                    "SectionName": "PlainBeam",
                    "Material": "CONC",
                    "Shape": "Rectangular",
                    "t3": 400,
                    "t2": 200,
                    "Area": 80000,
                    "I33": 1.067e9,
                    "I22": 2.667e8,
                    "TorsConst": 1.0,
                    # No modifier columns
                }
            ],
            "FRAME SECTION ASSIGNMENTS": [
                {"Frame": 1, "AnalSect": "PlainBeam"},
            ],
            "CONNECTIVITY - FRAME": [
                {"Frame": 1, "JointI": 1, "JointJ": 2},
            ],
        }
        json_path = tmp_path / "no_modifiers.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        parser = SAP2000Parser.from_json(json_path)
        md = parser.get_model_data()
        assert md.sections["PlainBeam"].modifiers == {}

    def test_mass_weight_and_shear_modifiers_parsed(self, tmp_path):
        """MMod/WMod (mass/weight) and A2Mod/A3Mod (shear) are parsed too."""
        data = {
            "PROGRAM CONTROL": [
                {"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, mm, C"}
            ],
            "JOINT COORDINATES": [
                {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
                {"Joint": 2, "XorR": 6, "Y": 0, "Z": 0},
            ],
            "FRAME SECTION PROPERTIES 01 - GENERAL": [
                {
                    "SectionName": "Beam",
                    "Material": "CONC",
                    "Shape": "Rectangular",
                    "t3": 400,
                    "t2": 200,
                    "Area": 80000,
                    "I33": 1.067e9,
                    "I22": 2.667e8,
                    "TorsConst": 1.0,
                    "A2Mod": 0.6,
                    "A3Mod": 0.6,
                    "MMod": 0.5,
                    "WMod": 1.2,
                }
            ],
            "FRAME SECTION ASSIGNMENTS": [
                {"Frame": 1, "AnalSect": "Beam"},
            ],
            "CONNECTIVITY - FRAME": [
                {"Frame": 1, "JointI": 1, "JointJ": 2},
            ],
        }
        json_path = tmp_path / "mw_modifiers.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        parser = SAP2000Parser.from_json(json_path)
        md = parser.get_model_data()
        sec = md.sections["Beam"]
        assert sec.modifiers.get("A2Mod") == 0.6
        assert sec.modifiers.get("A3Mod") == 0.6
        assert sec.modifiers.get("MMod") == 0.5
        assert sec.modifiers.get("WMod") == 1.2


# ============================================================================
# Mass-source parsing
# ============================================================================


class TestMassSourceParser:
    def test_parse_from_s2k(self):
        """Verify MassSource is parsed from a sample S2K file."""
        from fea_toolkit.io.s2k_parser import SAP2000Parser

        parser = SAP2000Parser(SAMPLE_S2K)
        parser.parse()
        md = parser.get_model_data()
        assert hasattr(md, "mass_sources")
        # sample.s2k declares MSSSRC1 with Elements=Yes, Masses=Yes, Loads=No.
        assert "MSSSRC1" in md.mass_sources
        ms = md.mass_sources["MSSSRC1"]
        assert ms.elements is True
        assert ms.masses is True
        assert ms.loads is False


# ============================================================================
# Load-combination parsing
# ============================================================================


@pytest.fixture(scope="module")
def combos():
    """Parsed combinations from the ``sample_2.s2k`` fixture."""
    return SAP2000Parser(FIXTURES / "sample_2.s2k").parse().get_model_data().load_combinations


class TestLoadCombinationParser:
    """``COMBINATION DEFINITIONS`` → ``SAPModelData.load_combinations``."""

    def test_all_combinations_parsed(self, combos):
        """Every ComboName becomes one LoadCombination, keyed by name."""
        assert set(combos) == {
            "Equake_X&Wind_X",
            "Equake_X&Wind_Y",
            "COMB1_Wind-X",
            "Foundation Check",
            "Tilting Check: 1.0G+1.0EQ+0.2W",
        }
        for name, combo in combos.items():
            assert combo.name == name

    def test_combo_type_and_entries(self, combos):
        """The first row's ComboType and every case/factor row are captured."""
        combo = combos["Equake_X&Wind_X"]
        assert combo.combo_type == "Linear Add"
        assert [(e.name, e.factor) for e in combo.entries] == [
            ("DEAD_P_Delta", 1.3),
            ("SUPERDEAD", 1.3),
            ("RSX", 1.4),
            ("WIND_X", 0.3),
            ("RSZ", 0.5),
        ]
        assert all(e.kind == "case" for e in combo.entries)

    def test_negative_factor_preserved(self, combos):
        """A negative ScaleFactor (wind reversal) survives parsing."""
        factors = {e.name: e.factor for e in combos["COMB1_Wind-X"].entries}
        assert factors["WIND_X"] == -0.3

    def test_quoted_names_preserved(self, combos):
        """Combo names containing spaces / colons survive quoted cells."""
        foundation = {e.name: e.factor for e in combos["Foundation Check"].entries}
        tilting = {e.name: e.factor for e in combos["Tilting Check: 1.0G+1.0EQ+0.2W"].entries}
        assert foundation["DEAD_P_Delta"] == 1.0
        assert tilting["WIND_X"] == 0.2

    def test_design_overrides_empty_when_unset(self, combos):
        """Design columns that parse as ``None`` are omitted from ``design``."""
        assert combos["Equake_X&Wind_X"].design == {}

    def test_design_overrides_parsed(self, tmp_path):
        """A set design-type column is captured on the combination."""
        data = {
            "COMBINATION DEFINITIONS": [
                {
                    "ComboName": "COMB1",
                    "ComboType": "Linear Add",
                    "CaseName": "DEAD",
                    "ScaleFactor": 1.3,
                    "SteelDesign": "Concrete",
                },
                {"ComboName": "COMB1", "CaseName": "LIVE", "ScaleFactor": 1.6},
            ]
        }
        json_path = tmp_path / "combos.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        md = SAP2000Parser.from_json(json_path).get_model_data()
        combo = md.load_combinations["COMB1"]
        assert combo.combo_type == "Linear Add"
        assert [(e.name, e.factor) for e in combo.entries] == [("DEAD", 1.3), ("LIVE", 1.6)]
        assert combo.design == {"SteelDesign": "Concrete"}

    def test_no_table_yields_empty_dict(self, tmp_path):
        """A model without the table exposes an empty mapping."""
        json_path = tmp_path / "no_combos.json"
        with open(json_path, "w") as f:
            json.dump({}, f)
        md = SAP2000Parser.from_json(json_path).get_model_data()
        assert md.load_combinations == {}

    def test_sample_without_table(self):
        """``sample.s2k`` has no combinations — the field stays empty."""
        md = SAP2000Parser(SAMPLE_S2K).parse().get_model_data()
        assert md.load_combinations == {}

    def test_nested_combo_reference_classified(self, tmp_path):
        """A reference to another combination is captured and classified.

        SAP2000 permits a combination to contain another combination (CSI's
        ``cCombo`` API distinguishes the two reference kinds through
        ``eCNameType.LoadCombo``).  The ``COMBINATION DEFINITIONS`` rows carry
        no type flag, so the parser resolves each name against the model's
        load cases and combinations.
        """
        data = {
            "LOAD CASE DEFINITIONS": [{"Case": "DEAD", "Type": "Linear Static"}],
            "COMBINATION DEFINITIONS": [
                {
                    "ComboName": "GRAV",
                    "ComboType": "Linear Add",
                    "CaseName": "DEAD",
                    "ScaleFactor": 1.2,
                },
                {
                    "ComboName": "GRAV_SEISM",
                    "ComboType": "Linear Add",
                    "CaseName": "GRAV",
                    "ScaleFactor": 1.5,
                },
            ],
        }
        json_path = tmp_path / "nested.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        md = SAP2000Parser.from_json(json_path).get_model_data()

        nested = md.load_combinations["GRAV_SEISM"]
        assert [(e.name, e.factor, e.kind) for e in nested.entries] == [("GRAV", 1.5, "combo")]
        # A reference to a load case is classified as such.
        assert [(e.name, e.kind) for e in md.load_combinations["GRAV"].entries] == [
            ("DEAD", "case")
        ]

    def test_unknown_reference_classified(self, tmp_path):
        """A reference resolving to neither a case nor a combo is ``unknown``."""
        data = {
            "COMBINATION DEFINITIONS": [
                {
                    "ComboName": "COMB1",
                    "ComboType": "Linear Add",
                    "CaseName": "NOT_DEFINED_ANYWHERE",
                    "ScaleFactor": 1.0,
                },
            ],
        }
        json_path = tmp_path / "dangling.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        md = SAP2000Parser.from_json(json_path).get_model_data()
        assert md.load_combinations["COMB1"].entries[0].kind == "unknown"

    def test_repeated_reference_is_preserved(self, tmp_path):
        """A repeated reference is kept, in order — nothing is collapsed.

        CSI's Load Combination Data form states that "more than one instance
        of the same load case (or combination) can be used in a load
        combination"; ``entries`` is an ordered, duplicate-preserving list.
        """
        data = {
            "COMBINATION DEFINITIONS": [
                {
                    "ComboName": "ENV",
                    "ComboType": "Envelope",
                    "CaseName": "DEAD",
                    "ScaleFactor": 1.0,
                },
                {"ComboName": "ENV", "CaseName": "DEAD", "ScaleFactor": -0.9},
            ],
        }
        json_path = tmp_path / "repeated.json"
        with open(json_path, "w") as f:
            json.dump(data, f)
        md = SAP2000Parser.from_json(json_path).get_model_data()
        assert [(e.name, e.factor) for e in md.load_combinations["ENV"].entries] == [
            ("DEAD", 1.0),
            ("DEAD", -0.9),
        ]


def test_response_spectrum_functions_parsed():
    """``FUNCTION - RESPONSE SPECTRUM`` rows are grouped into named T/Sa pairs."""
    md = SAP2000Parser(SAMPLE_S2K).parse().get_model_data()

    function = md.response_spectrum_functions["UNIFRS"]
    assert function.name == "UNIFRS"
    assert function.periods == [0.0, 1.0]
    assert function.accels == [1.0, 1.0]
    assert function.damping == pytest.approx(0.05)


def test_area_joint_offsets_parsed(tmp_path):
    """``AREA OVERWRITES - JOINT OFFSETS`` lands on ``AreaElement.joint_offsets``."""
    data = {
        "PROGRAM CONTROL": [{"CurrUnits": "kN, m, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0.0, "Y": 0.0, "Z": 0.0},
            {"Joint": 2, "XorR": 4.0, "Y": 0.0, "Z": 0.0},
            {"Joint": 3, "XorR": 4.0, "Y": 4.0, "Z": 0.0},
            {"Joint": 4, "XorR": 0.0, "Y": 4.0, "Z": 0.0},
        ],
        "AREA SECTION ASSIGNMENTS": [{"Area": "A1", "Section": "SLAB"}],
        "AREA OVERWRITES - JOINT OFFSETS": [
            {
                "Area": "A1",
                "OffsetOver": "Object",
                "Offset1": -1.25,
                "Offset2": -1.25,
                "Offset3": -1.25,
                "Offset4": -1.25,
            }
        ],
        "CONNECTIVITY - AREA": [{"Area": "A1", "Joint1": 1, "Joint2": 2, "Joint3": 3, "Joint4": 4}],
    }
    json_path = tmp_path / "area_offset.json"
    json_path.write_text(json.dumps(data))
    md = SAP2000Parser.from_json(json_path).get_model_data()

    area = md.area_elements["A1"]
    assert area.joint_offsets == [-1.25, -1.25, -1.25, -1.25]
    assert area.offset_over == "Object"


def test_link_property_def_length_and_def_area_parsed(tmp_path):
    """``DefLength`` / ``DefArea`` in ``01 - GENERAL`` land on ``LinkProperty``."""
    content = """File test.s2k was saved on m/d/yy at h:mm:ss
TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"
   Link=Rigid   LinkType=Linear   DefLength=1.5   DefArea=2.5
"""
    s2k = tmp_path / "test_link_def.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    prop = md.link_properties["Rigid"]
    assert prop.def_length == 1.5
    assert prop.def_area == 2.5
