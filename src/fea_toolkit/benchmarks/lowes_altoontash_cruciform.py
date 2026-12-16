"""Park--Ruitong Unit 1 cruciform sub-assemblage (PR1) benchmark frame.

Builds the OpenSees ``beamColumnJoint`` example (``PR1.tcl``, N. Mitra, 2003;
PEER Report 2003/10) as an OpenSeesPy model: two ``nonlinearBeamColumn``
columns, four ``nonlinearBeamColumn`` beams, and a beam-column joint at the
crossing.  The joint is supplied by one of the builders in
:mod:`fea_toolkit.benchmarks.lowes_altoontash_joint` (the full 13-spring
Lowes--Altoontash composition, or a low-cost rigid / rotational-spring
alternative).

Units: N, mm, MPa (the PR1 specimen is authored in mm / MPa; a benchmark
generator under direct construction -- the ``.clinerules`` §4.6 exception).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..model.confinement import kent_park_confined
from ..model.sap_data import (
    OVERRIDE_JOINT_MODEL,
    ConcreteRectangularSection,
    FrameElement,
    JointLoad,
    LoadPattern,
    Material,
    ModellingOverride,
    Node,
    Restraint,
    SAPModelData,
)
from ..model.section_properties import rect_props
from .lowes_altoontash_joint import (
    JointModel,
    build_composed_joint,
    build_native_joint,
    build_rigid_joint,
    build_rotational_joint,
)


@dataclass
class FrameModel:
    """The built PR1 cruciform and the joint model used at its centre."""

    joint_type: str
    joint: JointModel
    # node tags: bottom/top column faces, left/right beam faces, column ends
    column_bottom: int  # node 1
    column_top: int  # node 10
    beam_outer_left: int  # node 3
    beam_outer_right: int  # node 8
    # joint face nodes (element order: bottom column, right beam, top column, left beam)
    face_bottom_column: int  # node 2
    face_right_beam: int  # node 6
    face_top_column: int  # node 9
    face_left_beam: int  # node 5


# ── Modified Kent--Park confined concrete (procMKPC.tcl) ──
# Re-exported from ``fea_toolkit.model.confinement`` (unit-agnostic, defaulting
# to the benchmark's MPa→psi conversion) so the benchmark callers and
# ``tests/test_lowes_altoontash_cruciform.py`` keep importing it from here.


# ── PR1 specimen geometry and material properties (mm / MPa, PR1.tcl) ──
COL_Y = 406.0  # column in-plane depth
COL_Z = 305.0  # column out-of-plane width
BM_Y = 457.0  # beam in-plane depth
BM_Z = 229.0  # beam out-of-plane width
COL_COV = 43.0
BM_COV1 = 42.0
BM_COV2 = 33.0
COLUMN_LENGTH_CLEAR = 1008.0
BEAM_LENGTH_IN = 645.0
BEAM_LENGTH_OUT = 1271.0

COL_UNCONF_FC = -45.9
COL_UNCONF_EC = -0.002
COL_TS_SPACE = 60.0
COL_TS_LENGTH = 1853.53
COL_TS_FY = 282.0
COL_TS_AREA = 28.3
COL_FY = 498.0
COL_ES = 196600.0
COL_SH_RATIO = 0.004216
COL_AS = 201.06

BM_UNCONF_FC = -45.9
BM_UNCONF_EC = -0.002
BM_TS_SPACE = 80.0
BM_TS_LENGTH = 1036.0
BM_TS_FY = 282.0
BM_TS_AREA = 28.3
BM_FY = 294.0
BM_ES = 210400.0
BM_SH_RATIO = 0.002322
BM_AS = 201.06

# Steel02 hardening parameters (identical for beam and column, PR1.tcl).
_STEEL_B = 18.5
_STEEL_R0 = 0.925
_STEEL_CR1 = 0.15
_STEEL_CR2 = 0.0
_STEEL_A1 = 0.4
_STEEL_A2 = 0.0
_STEEL_A3 = 0.5

# Gravity load at each beam inner node (N), PR1.tcl ``load 4/7 0 -55000 0``.
GRAVITY_LOAD = 55000.0

# Base-shear recovery geometry (mm): the distance from the column centre to the
# beam-tip rollers, and the total column height between the zero-moment points.
BASE_SHEAR_L_BEAM = BEAM_LENGTH_IN + BEAM_LENGTH_OUT + COL_Y / 2.0  # 2119 mm
BASE_SHEAR_H_COL = 2.0 * COLUMN_LENGTH_CLEAR + BM_Y  # 2473 mm

# Nominal torsional rigidity (N.mm²) for the 3D fiber sections.  Torsion is
# fully restrained in the planar 3D model, so this value never participates in
# the in-plane response; it only satisfies the FiberSection3d requirement that a
# torsional stiffness be present.
_NOMINAL_GJ = 1.0e13

#: SI-equivalent unit system the PR1 specimen is authored in (N, mm, MPa).
UNITS: dict[str, str] = {"F": "N", "L": "mm", "T": "C"}


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling of the PR1 cruciform)
# ═══════════════════════════════════════════════════════════════


def build_model() -> SAPModelData:
    """Build the PR1 cruciform as a planar X-Z ``SAPModelData`` (mm / MPa / N).

    The *production* spelling of the same cruciform :func:`build_frame` builds
    directly: two columns and two beams framing into one beam-column joint,
    wired to the **Level 3** ``lowes_altoontash`` tier (the native 13-spring
    ``beamColumnJoint`` element) through a ``set_joint_model`` override, so a
    ``build_model → mesh`` recipe reproduces the benchmark's joint.  The builder
    describes the study; it imports no OpenSees and performs no analysis.

    The MCFT shear-panel envelope the Level 3 joint consumes is **not** part of
    the model — it is the ``joint_shear_panel`` *mesh config* (a fixed PR1 fact,
    ``PR1_SHEAR_PANEL_STRESS`` / ``PR1_SHEAR_PANEL_DISTORTION``), baked into the
    ``mesh`` step by the catalogue's ``builder_mesh_params``.  Units stay
    mm / MPa / N (the benchmark's direct-construction convention, §4.6); the
    production scales the SI-Pa envelope to these units internally.

    Returns:
        The PR1 cruciform as ``SAPModelData``, carrying one
        :class:`~fea_toolkit.model.sap_data.ModellingOverride` scoping the joint
        to the ``lowes_altoontash`` tier and a reference lateral load (``PUSH``,
        +X at the column top).
    """
    beam_y = COLUMN_LENGTH_CLEAR + BM_Y / 2.0  # beam axis elevation
    h_col = 2.0 * COLUMN_LENGTH_CLEAR + BM_Y  # column top
    jw2 = COL_Y / 2.0  # joint half-width

    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),  # column base
        "2": Node("2", 2, 0.0, 0.0, beam_y),  # joint centre
        "3": Node("3", 3, 0.0, 0.0, h_col),  # column top
        "4": Node("4", 4, -(BEAM_LENGTH_IN + BEAM_LENGTH_OUT + jw2), 0.0, beam_y),
        "5": Node("5", 5, BEAM_LENGTH_IN + BEAM_LENGTH_OUT + jw2, 0.0, beam_y),
    }
    materials = {
        "CONC": Material("CONC", "Concrete", E_mod=30000.0, Fc=45.9, nu=0.2),
        "COLBAR": Material(
            "COLBAR", "Rebar", E_mod=COL_ES, Fy=COL_FY, Fu=660.0, hardening_ratio=COL_SH_RATIO
        ),
        "BMBAR": Material(
            "BMBAR", "Rebar", E_mod=BM_ES, Fy=BM_FY, Fu=434.0, hardening_ratio=BM_SH_RATIO
        ),
    }
    col_props = rect_props(COL_Y, COL_Z)
    bm_props = rect_props(BM_Y, BM_Z)
    sections = {
        "COL": ConcreteRectangularSection(
            name="COL",
            shape="Concrete Rectangular",
            material="CONC",
            rebar_material="COLBAR",
            A=col_props["A"],
            I33=col_props["I33"],
            I22=col_props["I22"],
            J=col_props["J"],
            depth=COL_Y,
            bf=COL_Z,
            cover=COL_COV,
            top_bars=3,
            bot_bars=3,
            top_bar_dia=16.0,
            bot_bar_dia=16.0,
            tie_diameter=6.0,
            tie_spacing=COL_TS_SPACE,
            tie_length=COL_TS_LENGTH,
            tie_fy=COL_TS_FY,
        ),
        "BM": ConcreteRectangularSection(
            name="BM",
            shape="Concrete Rectangular",
            material="CONC",
            rebar_material="BMBAR",
            A=bm_props["A"],
            I33=bm_props["I33"],
            I22=bm_props["I22"],
            J=bm_props["J"],
            depth=BM_Y,
            bf=BM_Z,
            cover=BM_COV1,
            top_bars=5,
            bot_bars=2,
            top_bar_dia=16.0,
            bot_bar_dia=16.0,
            tie_diameter=6.0,
            tie_spacing=BM_TS_SPACE,
            tie_length=BM_TS_LENGTH,
            tie_fy=BM_TS_FY,
        ),
    }
    elements = {
        "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
        "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
        "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="4", node_j="2"),
        "b2": FrameElement(elem_id="b2", elem_tag=4, node_i="2", node_j="5"),
    }
    restraints = {
        "1": Restraint([1, 1, 1, 1, 0, 1]),  # pinned base (RY free)
        "2": Restraint([0, 1, 0, 1, 0, 1]),  # joint: out-of-plane only
        "3": Restraint([0, 1, 0, 1, 0, 1]),  # top: out-of-plane only
        "4": Restraint([0, 1, 1, 1, 0, 1]),  # left beam-tip roller
        "5": Restraint([0, 1, 1, 1, 0, 1]),  # right beam-tip roller
    }
    return SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements=elements,
        area_elements={},
        frame_assignments={"c1": "COL", "c2": "COL", "b1": "BM", "b2": "BM"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"PUSH": LoadPattern(name="PUSH", pattern_type="Other")},
        joint_loads=[JointLoad(pattern="PUSH", node_id="3", fx=1.0)],
        # Nominal seismic mass at the column top — the PR1 model is in N·mm, so
        # the mass unit is the tonne; 20 t is a review aid so the modal /
        # pushover paths have a mass matrix (the exact value affects only the
        # ADRS conversion, never the backbone).
        added_masses={"3": 20.0},
        units=UNITS,
        modelling_overrides=[
            ModellingOverride(kind=OVERRIDE_JOINT_MODEL, params={"tier": "lowes_altoontash"}),
        ],
    )


def _begin_fiber_section(ops, tag, ndm):
    """Open a fiber section, adding a torsional rigidity in 3D.

    ``FiberSection3d`` requires a torsional stiffness, but the planar 3D model
    restrains torsion entirely, so a nominal ``-GJ`` is supplied and never
    participates in the in-plane response.
    """
    if ndm == 3:
        ops.section("Fiber", tag, "-GJ", _NOMINAL_GJ)
    else:
        ops.section("Fiber", tag)


def _column_fiber_section(ops, ndm: int = 2):
    """Fiber section 1 (column): Concrete01 40/50, Steel02 60 (8 bars)."""
    y = COL_Y / 2.0
    z = COL_Z / 2.0
    _begin_fiber_section(ops, 1, ndm)
    # confined core (patch('rect') takes two opposite corners: lower-left, upper-right)
    ops.patch("rect", 50, 8, 1, COL_COV - y, COL_COV - z, y - COL_COV, z - COL_COV)
    # unconfined cover (four strips)
    ops.patch("rect", 40, 2, 1, -y, COL_COV - z, COL_COV - y, z - COL_COV)
    ops.patch("rect", 40, 2, 1, y - COL_COV, COL_COV - z, y, z - COL_COV)
    ops.patch("rect", 40, 8, 1, -y, -z, y, COL_COV - z)
    ops.patch("rect", 40, 8, 1, -y, z - COL_COV, y, z)
    # longitudinal bars: 3 right, 2 middle, 3 left
    ops.layer("straight", 60, 3, COL_AS, y - COL_COV, COL_COV - z, y - COL_COV, z - COL_COV)
    ops.layer("straight", 60, 2, COL_AS, 0.0, COL_COV - z, 0.0, z - COL_COV)
    ops.layer("straight", 60, 3, COL_AS, COL_COV - y, COL_COV - z, COL_COV - y, z - COL_COV)


def _beam_fiber_section(ops, ndm: int = 2):
    """Fiber section 2 (beam): Concrete01 10/20, Steel02 30 (7 bars)."""
    y = BM_Y / 2.0
    z = BM_Z / 2.0
    _begin_fiber_section(ops, 2, ndm)
    # confined core
    ops.patch("rect", 20, 8, 1, BM_COV1 - y, BM_COV1 - z, y - BM_COV1, z - BM_COV1)
    # unconfined cover (four strips)
    ops.patch("rect", 10, 2, 1, -y, BM_COV1 - z, BM_COV1 - y, z - BM_COV1)
    ops.patch("rect", 10, 2, 1, y - BM_COV1, BM_COV1 - z, y, z - BM_COV1)
    ops.patch("rect", 10, 8, 1, -y, -z, y, BM_COV1 - z)
    ops.patch("rect", 10, 8, 1, -y, z - BM_COV1, y, z)
    # longitudinal bars: 3 top, 2 mid-top, 2 bottom
    ops.layer("straight", 30, 3, BM_AS, y - BM_COV1, BM_COV1 - z, y - BM_COV1, z - BM_COV1)
    ops.layer(
        "straight",
        30,
        2,
        BM_AS,
        y - BM_COV1 - BM_COV2,
        BM_COV1 - z,
        y - BM_COV1 - BM_COV2,
        z - BM_COV1,
    )
    ops.layer("straight", 30, 2, BM_AS, BM_COV1 - y, BM_COV1 - z, BM_COV1 - y, z - BM_COV1)


def _create_materials(ops):
    """Create the six PR1 member uniaxial materials (Concrete01 / Steel02)."""
    col = kent_park_confined(
        COL_UNCONF_FC,
        COL_UNCONF_EC,
        COL_Y,
        COL_Z,
        COL_COV,
        COL_TS_SPACE,
        COL_TS_LENGTH,
        COL_TS_FY,
        COL_TS_AREA,
    )
    bm = kent_park_confined(
        BM_UNCONF_FC,
        BM_UNCONF_EC,
        BM_Y,
        BM_Z,
        BM_COV1,
        BM_TS_SPACE,
        BM_TS_LENGTH,
        BM_TS_FY,
        BM_TS_AREA,
    )
    ops.uniaxialMaterial(
        "Concrete01", 40, COL_UNCONF_FC, COL_UNCONF_EC, col["unconf_fcu"], col["unconf_ecu"]
    )
    ops.uniaxialMaterial(
        "Concrete01", 50, col["conf_fc"], col["conf_ec"], col["conf_fcu"], col["conf_ecu"]
    )
    ops.uniaxialMaterial(
        "Concrete01", 10, BM_UNCONF_FC, BM_UNCONF_EC, bm["unconf_fcu"], bm["unconf_ecu"]
    )
    ops.uniaxialMaterial(
        "Concrete01", 20, bm["conf_fc"], bm["conf_ec"], bm["conf_fcu"], bm["conf_ecu"]
    )
    ops.uniaxialMaterial(
        "Steel02",
        60,
        COL_FY,
        COL_ES,
        COL_SH_RATIO,
        _STEEL_B,
        _STEEL_R0,
        _STEEL_CR1,
        _STEEL_CR2,
        _STEEL_A1,
        _STEEL_A2,
        _STEEL_A3,
    )
    ops.uniaxialMaterial(
        "Steel02",
        30,
        BM_FY,
        BM_ES,
        BM_SH_RATIO,
        _STEEL_B,
        _STEEL_R0,
        _STEEL_CR1,
        _STEEL_CR2,
        _STEEL_A1,
        _STEEL_A2,
        _STEEL_A3,
    )


def build_frame(ops, joint_type: str = "composed") -> FrameModel:
    """Build the PR1 cruciform; returns a :class:`FrameModel`.

    Args:
        ops: the OpenSeesPy module.
        joint_type: one of ``"composed"`` (full 13-spring composition),
            ``"rigid"`` (rigid panel zone), ``"rotational"`` (shear-panel-only
            rotational spring), or ``"native"`` (the native ``beamColumnJoint``
            element with the same 13-spring calibration).

    The model is a 2D frame (``ndm=2``, ``ndf=3``).  Node 1 is the pinned column
    base, nodes 3 and 8 the roller-supported beam tips, and node 10 the column
    top where lateral displacement is applied.  The joint connects nodes 2, 6,
    9, 5 (bottom column, right beam, top column, left beam).
    """
    ops.model("basic", "-ndm", 2, "-ndf", 3)

    # ── Materials, sections and transformations ──
    _create_materials(ops)
    _column_fiber_section(ops)
    _beam_fiber_section(ops)
    ops.geomTransf("Linear", 1)
    ops.geomTransf("Linear", 2)

    # ── Nodes ──
    jw2 = COL_Y / 2.0  # joint half-width (column depth / 2)
    jh2 = BM_Y / 2.0  # joint half-height (beam depth / 2)
    beam_y = COLUMN_LENGTH_CLEAR + jh2
    ops.node(1, 0.0, 0.0)
    ops.node(2, 0.0, COLUMN_LENGTH_CLEAR)
    ops.node(3, -BEAM_LENGTH_OUT - BEAM_LENGTH_IN - jw2, beam_y)
    ops.node(4, -BEAM_LENGTH_IN - jw2, beam_y)
    ops.node(5, -jw2, beam_y)
    ops.node(6, jw2, beam_y)
    ops.node(7, BEAM_LENGTH_IN + jw2, beam_y)
    ops.node(8, BEAM_LENGTH_OUT + BEAM_LENGTH_IN + jw2, beam_y)
    ops.node(9, 0.0, COLUMN_LENGTH_CLEAR + BM_Y)
    ops.node(10, 0.0, 2.0 * COLUMN_LENGTH_CLEAR + BM_Y)

    # ── Members ──
    ops.element("nonlinearBeamColumn", 1, 1, 2, 5, 1, 2)  # bottom column
    ops.element("nonlinearBeamColumn", 2, 9, 10, 5, 1, 2)  # top column
    ops.element("nonlinearBeamColumn", 3, 3, 4, 3, 2, 1)  # left beam outer
    ops.element("nonlinearBeamColumn", 4, 4, 5, 2, 2, 1)  # left beam inner
    ops.element("nonlinearBeamColumn", 5, 6, 7, 2, 2, 1)  # right beam inner
    ops.element("nonlinearBeamColumn", 6, 7, 8, 3, 2, 1)  # right beam outer

    # ── Joint (element order: bottom column, right beam, top column, left beam) ──
    if joint_type == "composed":
        joint = build_composed_joint(ops, 2, 6, 9, 5)
    elif joint_type == "rigid":
        joint = build_rigid_joint(ops, 2, 6, 9, 5)
    elif joint_type == "rotational":
        joint = build_rotational_joint(ops, 2, 6, 9, 5)
    elif joint_type == "native":
        joint = build_native_joint(ops, 2, 6, 9, 5)
    else:
        raise ValueError(f"unknown joint_type {joint_type!r}")

    return FrameModel(
        joint_type=joint_type,
        joint=joint,
        column_bottom=1,
        column_top=10,
        beam_outer_left=3,
        beam_outer_right=8,
        face_bottom_column=2,
        face_right_beam=6,
        face_top_column=9,
        face_left_beam=5,
    )


def _apply_gravity(ops):
    """Apply and hold the beam gravity load (PR1.tcl pattern 2)."""
    ops.timeSeries("Linear", 2)
    ops.pattern("Plain", 2, 2)
    ops.load(4, 0.0, -GRAVITY_LOAD, 0.0)
    ops.load(7, 0.0, -GRAVITY_LOAD, 0.0)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1.0e-5, 100)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise RuntimeError("gravity analysis failed to converge")
    ops.loadConst("-time", 0.0)


def _base_shear(ops):
    """Base shear (N), signed, from the beam-tip roller reactions.

    The column's own reported shear is corrupted by the joint's rigid-link MPCs,
    so the base shear is recovered from global equilibrium: the lateral load's
    overturning moment ``V * H_col`` is balanced by the couple of the beam-tip
    vertical reactions ``R3``/``R8`` over ``L_beam``.  A +x drift gives a
    negative (resisting) base shear.
    """
    r3 = ops.eleResponse(3, "force")[1]  # left beam tip (node 3) shear
    r8 = ops.eleResponse(6, "force")[4]  # right beam tip (node 8) shear
    return (r3 - r8) * BASE_SHEAR_L_BEAM / BASE_SHEAR_H_COL


def _setup_lateral(ops):
    """Add the lateral reference load and displacement-controlled analysis."""
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(10, 1.0, 0.0, 0.0)
    ops.test("NormDispIncr", 1.0e-5, 200)
    ops.algorithm("Newton")
    ops.analysis("Static")


def pushover_backbone(ops, joint_type: str = "composed", dmax: float = 100.0, dstep: float = 0.5):
    """Build the frame and run a monotonic lateral pushover.

    Returns ``(drifts, base_shears_kN, peak_kN)`` where ``drifts`` is the column
    top displacement normalised by the total column height and ``base_shears_kN``
    the matching base-shear magnitude.

    Raises:
        RuntimeError: If a push step fails to converge — a stalled run never
            returns the already-completed prefix as a normal result.
    """
    build_frame(ops, joint_type)
    _fix_planar(ops)
    _apply_gravity(ops)
    _setup_lateral(ops)
    ops.integrator("DisplacementControl", 10, 1, dstep)

    drifts = []
    shears = []
    for step in range(int(dmax / dstep) + 1):
        if ops.analyze(1) != 0:
            raise RuntimeError(
                f"pushover_backbone ({joint_type}) stalled at step {step + 1}: "
                f"last converged drift = {drifts[-1] if drifts else 0.0}"
            )
        drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
        shears.append(abs(_base_shear(ops)) / 1000.0)
    peak = max(shears) if shears else 0.0
    return drifts, shears, peak


def _fix_planar(ops):
    """Restrain the column base and beam-tip rollers (2D, ``ndf=3``)."""
    ops.fix(1, 1, 1, 0)  # pinned column base
    ops.fix(3, 0, 1, 0)  # beam tip rollers
    ops.fix(8, 0, 1, 0)


def _run_cyclic_driver(
    ops,
    name,
    build,
    fix,
    gravity,
    lateral_setup,
    base_shear,
    joint_type,
    peaks,
    dstep,
    budget,
):
    """Shared reversed-cyclic driver for the 2D and planar-3D cruciforms.

    Builds the frame, applies its fixities and gravity, then drives one full
    push-reverse-reload cycle at each amplitude with a displacement-controlled
    step-halving fallback (down to ``dstep/16``) and a per-target step budget.
    ``build`` / ``fix`` / ``gravity`` / ``lateral_setup`` / ``base_shear`` are
    the domain-specific helpers (2D vs 3D); ``name`` labels the stall messages.
    ``drifts`` and ``base_shears_kN`` are signed.
    """
    build(ops, joint_type)
    fix(ops)
    gravity(ops)
    lateral_setup(ops)

    drifts = []
    shears = []

    def take_step(direction):
        step = dstep
        while True:
            ops.integrator("DisplacementControl", 10, 1, direction * step)
            if ops.analyze(1) == 0:
                drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
                shears.append(base_shear(ops) / 1000.0)
                return True
            if step <= dstep / 16:
                return False
            step /= 2.0

    for amp in peaks:
        for target in (amp, -amp, amp):
            used = 0
            while abs(target - ops.nodeDisp(10, 1)) > dstep * 0.5:
                direction = 1.0 if target > ops.nodeDisp(10, 1) else -1.0
                if not take_step(direction):
                    raise RuntimeError(
                        f"{name} stalled: cannot reach target {target} mm at "
                        f"amplitude {amp} mm (take_step exhausted the step-halving fallback)"
                    )
                used += 1
                if used > budget:
                    raise RuntimeError(
                        f"{name} stalled: exceeded the {budget}-step budget "
                        f"reaching target {target} mm at amplitude {amp} mm"
                    )

    peak = max(abs(v) for v in shears) if shears else 0.0
    return drifts, shears, peak


def run_cyclic(
    ops,
    joint_type: str = "composed",
    peaks=(10.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0),
    dstep: float = 0.1,
    budget: int = 8000,
):
    """Run a reversed-cyclic pushover; return ``(drifts, base_shears_kN, peak_kN)``.

    One full cycle (push to +peak, reverse to -peak, reload to +peak) is driven
    at each amplitude.  ``dstep`` must be small (0.1 mm) -- the force-based
    members fail their internal state determination under load reversal at
    coarser steps; a step-halving fallback (down to ``dstep/16``) absorbs the
    remaining stalls.  ``drifts`` and ``base_shears_kN`` are signed.

    Raises:
        RuntimeError: If a step cannot converge even after the step-halving
            fallback, or the per-target step budget is exhausted -- a stalled
            run never silently returns partial data.
    """
    return _run_cyclic_driver(
        ops,
        name="run_cyclic",
        build=build_frame,
        fix=_fix_planar,
        gravity=_apply_gravity,
        lateral_setup=_setup_lateral,
        base_shear=_base_shear,
        joint_type=joint_type,
        peaks=peaks,
        dstep=dstep,
        budget=budget,
    )


def hysteresis_metrics(drifts, shears):
    """Hysteresis-shape metrics from a reversed-cyclic ``(drifts, shears)``.

    ``drifts`` is signed column-top drift (disp / H_col) and ``shears`` signed
    base shear in kN.  The metrics follow the PEER 2003/10 definitions: the
    *pinching ratio* is the strength at zero drift during reloading of the
    maximum-load cycle, normalised by the peak strength; the *unloading
    stiffness* is the slope from the peak to zero force on that cycle.

    Returns a dict with keys ``peak`` (kN), ``initial_stiffness`` (kN/mm),
    ``unloading_stiffness`` (kN/mm), ``pinching_ratio`` (dimensionless),
    ``energy_per_cycle`` (kN.mm) and ``equivalent_damping`` (dimensionless).
    """
    disp = [d * BASE_SHEAR_H_COL for d in drifts]
    v = list(shears)
    n = len(v)
    if n < 3:
        return {}

    peak = max(abs(x) for x in v)

    # Initial (elastic) stiffness: tangent over the first two recorded steps.
    k_init = abs((v[1] - v[0]) / (disp[1] - disp[0]))

    # ── Maximum-load cycle: the last time the response sweeps +A -> -A -> +A ──
    max_amp = max(abs(d) for d in drifts)
    last_pos = max(i for i in range(n) if drifts[i] > 0.98 * max_amp)
    neg = max(i for i in range(last_pos) if drifts[i] < -0.98 * max_amp)
    prev_pos = max(i for i in range(neg) if drifts[i] > 0.98 * max_amp)

    # Unloading stiffness: +peak -> zero-force crossing.
    i = prev_pos
    while i + 1 < n and v[i] * v[i + 1] > 0:
        i += 1
    k_unload = abs((v[prev_pos] - v[i]) / (disp[prev_pos] - disp[i])) if i > prev_pos else 0.0

    # Pinching ratio: strength at the reloading zero-drift crossing.
    pinch_force = 0.0
    for i in range(neg, last_pos):
        if drifts[i] == 0.0:
            # An exact zero-drift sample: use its recorded force directly, rather
            # than interpolating (zero is not strictly between two samples).
            pinch_force = abs(v[i])
            break
        if drifts[i - 1] < 0 < drifts[i]:
            t = -drifts[i - 1] / (drifts[i] - drifts[i - 1])
            pinch_force = abs(v[i - 1] + t * (v[i] - v[i - 1]))
            break
    pinching = pinch_force / peak if peak else float("nan")

    # Energy dissipated in the maximum-load cycle (shoelace area).
    area = 0.0
    for i in range(prev_pos + 1, last_pos + 1):
        area += disp[i - 1] * v[i] - disp[i] * v[i - 1]
    energy = abs(area) / 2.0

    # Equivalent viscous damping: E_D / (4 pi E_So), E_So = 1/2 peak * amp.
    amp = max_amp * BASE_SHEAR_H_COL
    damping = energy / (4.0 * 3.141592653589793 * 0.5 * peak * amp) if peak * amp else 0.0

    return {
        "peak": peak,
        "initial_stiffness": k_init,
        "unloading_stiffness": k_unload,
        "pinching_ratio": pinching,
        "energy_per_cycle": energy,
        "equivalent_damping": damping,
    }


# ═══════════════════════════════════════════════════════════════
# 3D planar harness — the production-domain validation of the joint
# ═══════════════════════════════════════════════════════════════


def build_frame_3d(ops, joint_type: str = "native") -> FrameModel:
    """Build the PR1 cruciform as a planar 3D model (``ndm=3``, ``ndf=6``).

    Identical geometry to :func:`build_frame`, but every node carries ``z = 0``
    and the geometric transforms use the out-of-plane ``vecxz = (0, 0, 1)``.
    The joint is selected by ``joint_type`` exactly as in :func:`build_frame`;
    the ``"native"`` choice emits the native ``beamColumnJoint`` element, which
    dispatches to ``BeamColumnJoint3d`` in the 3D domain and reproduces the 2D
    ``BeamColumnJoint2d`` response to the last digit.  The composed / rigid /
    rotational builders *build* dimension-aware, but their ``rigidLink`` MPCs do
    not converge in 3D with the force-based ``nonlinearBeamColumn`` members (the
    ``ForceBeamColumn3d`` state determination fails on the first lateral step,
    and a stiff-``elasticBeamColumn`` fallback is itself ill-conditioned at the
    gravity stage — the same trade-off the production ``_create_rc_joints``
    documents), so only ``"native"`` currently *runs* in 3D.  The out-of-plane
    DOFs (``uz``, ``rx``, ``ry``) are restrained by :func:`_fix_planar_3d`
    before analysis — this is the toolkit's "planar 3D model" pattern
    (`.clinerules` §3.11).

    Args:
        ops: the OpenSeesPy module.
        joint_type: one of ``"composed"``, ``"rigid"``, ``"rotational"`` or
            ``"native"`` (the default — ``BeamColumnJoint3d``).
    """
    ops.model("basic", "-ndm", 3, "-ndf", 6)

    _create_materials(ops)
    _column_fiber_section(ops, ndm=3)
    _beam_fiber_section(ops, ndm=3)
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)
    ops.geomTransf("Linear", 2, 0.0, 0.0, 1.0)

    jw2 = COL_Y / 2.0
    jh2 = BM_Y / 2.0
    beam_y = COLUMN_LENGTH_CLEAR + jh2
    ops.node(1, 0.0, 0.0, 0.0)
    ops.node(2, 0.0, COLUMN_LENGTH_CLEAR, 0.0)
    ops.node(3, -BEAM_LENGTH_OUT - BEAM_LENGTH_IN - jw2, beam_y, 0.0)
    ops.node(4, -BEAM_LENGTH_IN - jw2, beam_y, 0.0)
    ops.node(5, -jw2, beam_y, 0.0)
    ops.node(6, jw2, beam_y, 0.0)
    ops.node(7, BEAM_LENGTH_IN + jw2, beam_y, 0.0)
    ops.node(8, BEAM_LENGTH_OUT + BEAM_LENGTH_IN + jw2, beam_y, 0.0)
    ops.node(9, 0.0, COLUMN_LENGTH_CLEAR + BM_Y, 0.0)
    ops.node(10, 0.0, 2.0 * COLUMN_LENGTH_CLEAR + BM_Y, 0.0)

    ops.element("nonlinearBeamColumn", 1, 1, 2, 5, 1, 2)
    ops.element("nonlinearBeamColumn", 2, 9, 10, 5, 1, 2)
    ops.element("nonlinearBeamColumn", 3, 3, 4, 3, 2, 1)
    ops.element("nonlinearBeamColumn", 4, 4, 5, 2, 2, 1)
    ops.element("nonlinearBeamColumn", 5, 6, 7, 2, 2, 1)
    ops.element("nonlinearBeamColumn", 6, 7, 8, 3, 2, 1)

    if joint_type == "composed":
        joint = build_composed_joint(ops, 2, 6, 9, 5)
    elif joint_type == "rigid":
        joint = build_rigid_joint(ops, 2, 6, 9, 5)
    elif joint_type == "rotational":
        joint = build_rotational_joint(ops, 2, 6, 9, 5)
    elif joint_type == "native":
        joint = build_native_joint(ops, 2, 6, 9, 5)
    else:
        raise ValueError(f"unknown joint_type {joint_type!r}")

    return FrameModel(
        joint_type=joint_type,
        joint=joint,
        column_bottom=1,
        column_top=10,
        beam_outer_left=3,
        beam_outer_right=8,
        face_bottom_column=2,
        face_right_beam=6,
        face_top_column=9,
        face_left_beam=5,
    )


def _fix_planar_3d(ops):
    """Restrain out-of-plane DOFs (``uz``, ``rx``, ``ry``) at every node.

    The column base (node 1) is pinned and the beam tips (nodes 3, 8) rollered;
    each node's full 6-DOF constraint is applied in a single ``fix`` call.
    """
    for tag in range(1, 11):
        if tag == 1:
            ops.fix(tag, 1, 1, 1, 1, 1, 0)  # pinned column base (rz free)
        elif tag in (3, 8):
            ops.fix(tag, 0, 1, 1, 1, 1, 0)  # beam-tip rollers
        else:
            ops.fix(tag, 0, 0, 1, 1, 1, 0)  # out-of-plane only


def _base_shear_3d(ops):
    """Base shear (N), signed, from the beam-tip roller reactions (3D).

    The ``nonlinearBeamColumn`` end-force vector is 12 long (6 per node); the
    beam-tip vertical (local ``uy``) reaction is index 1 for the i-node and
    index 7 for the j-node.
    """
    r3 = ops.eleResponse(3, "force")[1]  # node 3 (i-node) vertical shear
    r8 = ops.eleResponse(6, "force")[7]  # node 8 (j-node) vertical shear
    return (r3 - r8) * BASE_SHEAR_L_BEAM / BASE_SHEAR_H_COL


def _apply_gravity_3d(ops):
    """Apply and hold the beam gravity load in the planar 3D domain.

    The 3D mirror of :func:`_apply_gravity`: the same two 55 kN beam loads at
    nodes 4 and 7, written with six DOFs so the load vector matches the
    ``ndf=6`` domain.
    """
    ops.timeSeries("Linear", 2)
    ops.pattern("Plain", 2, 2)
    ops.load(4, 0.0, -GRAVITY_LOAD, 0.0, 0.0, 0.0, 0.0)
    ops.load(7, 0.0, -GRAVITY_LOAD, 0.0, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1.0e-5, 100)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise RuntimeError("gravity analysis failed to converge")
    ops.loadConst("-time", 0.0)


def _setup_lateral_3d(ops):
    """Add the lateral reference load and the displacement-controlled analysis.

    The 3D mirror of :func:`_setup_lateral`: a +x unit load at the column top
    (node 10, six DOFs) followed by the displacement-controlled static analysis.
    The integrator itself is set by the caller — ``pushover_backbone_3d`` uses a
    fixed ``dstep``, while ``run_cyclic_3d`` sets it per step through the shared
    :func:`_run_cyclic_driver` (for its step-halving fallback).
    """
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(10, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.test("NormDispIncr", 1.0e-5, 200)
    ops.algorithm("Newton")
    ops.analysis("Static")


def pushover_backbone_3d(ops, joint_type: str = "native", dmax: float = 100.0, dstep: float = 0.5):
    """Build the planar 3D frame and run a monotonic lateral pushover.

    Returns ``(drifts, base_shears_kN, peak_kN)`` exactly like
    :func:`pushover_backbone`.  With the default ``joint_type="native"`` the
    joint is the native ``beamColumnJoint`` element, which dispatches to
    ``BeamColumnJoint3d`` in the 3D domain; the composed / rigid / rotational
    builders reproduce their planar mechanism in the same domain.

    Raises:
        RuntimeError: If a push step fails to converge — a stalled run never
            returns the already-completed prefix as a normal result.
    """
    build_frame_3d(ops, joint_type)
    _fix_planar_3d(ops)
    _apply_gravity_3d(ops)
    _setup_lateral_3d(ops)
    ops.integrator("DisplacementControl", 10, 1, dstep)

    drifts = []
    shears = []
    for step in range(int(dmax / dstep) + 1):
        if ops.analyze(1) != 0:
            raise RuntimeError(
                f"pushover_backbone_3d ({joint_type}) stalled at step {step + 1}: "
                f"last converged drift = {drifts[-1] if drifts else 0.0}"
            )
        drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
        shears.append(abs(_base_shear_3d(ops)) / 1000.0)
    peak = max(shears) if shears else 0.0
    return drifts, shears, peak


def run_cyclic_3d(
    ops,
    joint_type: str = "native",
    peaks=(10.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0),
    dstep: float = 0.1,
    budget: int = 8000,
):
    """Run a reversed-cyclic pushover in the planar 3D domain (``ndm=3``/``ndf=6``).

    The 3D mirror of :func:`run_cyclic`: the cruciform is built with
    :func:`build_frame_3d`, every node's out-of-plane DOFs (``uz``, ``rx``,
    ``ry``) are restrained, and the same PR1 protocol is driven with the same
    ``DisplacementControl`` + step-halving regime.  With the default
    ``joint_type="native"`` the joint is the native ``beamColumnJoint`` element,
    which dispatches to ``BeamColumnJoint3d`` — the production-domain validation
    of the native element under reversed cyclic loading.

    Args:
        ops: the OpenSeesPy module.
        joint_type: the joint representation.  ``"native"`` (the default —
            ``BeamColumnJoint3d``) is the only one that currently converges in
            the 3D domain; the composed / rigid / rotational builders' 3D
            ``rigidLink`` MPCs are singular (see :func:`build_frame_3d`).
        peaks: the reversed-cyclic amplitudes (mm); one full push-reverse-reload
            cycle is driven at each.
        dstep: base displacement increment (mm); halved on non-convergence down
            to ``dstep/16``.
        budget: per-target step budget.

    Returns:
        ``(drifts, base_shears_kN, peak_kN)`` — signed drift and base shear, and
        the peak base-shear magnitude in kN.

    Raises:
        RuntimeError: If a step cannot converge even after the step-halving
            fallback, or the per-target step budget is exhausted.
    """
    return _run_cyclic_driver(
        ops,
        name="run_cyclic_3d",
        build=build_frame_3d,
        fix=_fix_planar_3d,
        gravity=_apply_gravity_3d,
        lateral_setup=_setup_lateral_3d,
        base_shear=_base_shear_3d,
        joint_type=joint_type,
        peaks=peaks,
        dstep=dstep,
        budget=budget,
    )
