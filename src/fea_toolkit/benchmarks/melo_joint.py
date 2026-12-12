"""Melo / Pohoryles full-scale interior beam-column joint (C-noSLT) benchmark.

Validates the bidirectional ``Joint3D`` element (Altoontash–Deierlein) against
the **C-noSLT** cruciform specimen of the Melo / Pohoryles full-scale interior
RC beam-column joint campaign (Pohoryles et al. 2018, *J. Compos. Constr.*
22:04018027; Pohoryles et al. 2021, *Eng. Struct.* 234:111991; Melo et al. 2021,
*MethodsX* 8:101409).  C-noSLT is the joint-shear-governed control: a planar
interior joint with **no slab, no transverse beam, and no joint transverse
reinforcement** (the pre-1970 REBA deficiency), which fails in **joint shear**
at a measured peak lateral force ``Fmax = 45.2 kN``.

The comparison closes at two levels:

1. **Element mechanics** — seed the three ``Joint3D`` rotational springs with
   the *experimental* peak shear-equivalent moment (``τ_jh,exp · V_joint``,
   derived from ``Fmax = 45.2 kN`` via the reported equilibrium) and assert the
   model recovers that same lateral force: the element's kinematics and force
   transfer are what turn the joint block's strength into the frame's lateral
   strength.

2. **Strength model** — the Kim–LaFave–Song simplified peak
   (``capacity/kim_lafave_song.py``, ``τ_max = 0.483·BI^0.3·f′c^0.75``) is
   compared against ``τ_jh,exp``.  C-noSLT sits *below* the KLS calibration
   range (``BI ≈ 0.089`` vs. the database's 0.17–1.08) and has no joint
   transverse reinforcement, so the simplified model is expected to
   under-predict; the full NSEL Report 020 model (Eq. 5.21, with the
   "virtual" ``JI = 0.0139`` for unconfined joints) is the documented
   refinement (``docs/melo_joint_benchmark.md``).

Units: SI (m, N, Pa).  A benchmark generator under direct construction — the
``.clinerules`` §4.6 exception; the element requires the ``OPS_Joint3D``
no-damage binding fix (upstream OpenSees/OpenSees PR #1882), so the build tests are gated on
``_joint3d_binding_works()`` and *xfail* on a stock wheel (see
``tests/test_melo_joint.py``).
"""

from __future__ import annotations

import json
from pathlib import Path

import openseespy.opensees as ops

from ..capacity.kim_lafave_song import (
    joint_shear_equivalent_moment,
    joint_shear_stress_pa,
)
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

# ═══════════════════════════════════════════════════════════════
# Output paths
# ═══════════════════════════════════════════════════════════════

_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "melo_joint"


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "melo_joint_metrics.json"


# ═══════════════════════════════════════════════════════════════
# C-noSLT specimen (SI: m, N, Pa)
# ═══════════════════════════════════════════════════════════════

COL_DEPTH = 0.30  # column in-plane depth (X), 300 mm
COL_WIDTH = 0.30  # column out-of-plane width (Y), 300 mm
BEAM_DEPTH = 0.45  # beam depth (Z), 450 mm
BEAM_WIDTH = 0.30  # beam width (X direction breadth), 300 mm
JOINT_VOLUME = COL_DEPTH * BEAM_DEPTH * COL_WIDTH  # m^3 (0.0405)

COLUMN_HALF_HEIGHT = 1.50  # half-storey above/below the joint (m)
BEAM_HALF_SPAN = 2.00  # joint centre to beam-tip roller (m)

# Concrete and reinforcement (Pohoryles et al. 2021, Tables 1 & 3).
FC_PA = 29.6e6  # C-noSLT mean cylinder strength (MPa -> Pa)
FY_BEAM_PA = 450.0e6  # Ø12 beam longitudinal bar yield (MPa -> Pa)
N_BEAM_BARS = 7  # total longitudinal Ø12 bars in the beam
BAR_DIAMETER = 0.012  # m (Ø12)

# Experimental peak lateral force (Pohoryles et al. 2021, Table 4).
FMAX_EXP_KN = 45.2

# Member elastic stand-ins (the joint is the only nonlinear element, so the
# members never govern the comparison).
E_MEMBER = 3.0e10  # Pa
G_MEMBER = 1.2e10  # Pa

#: SI unit system the specimen is built in (N, m, Pa).
UNITS: dict[str, str] = {"F": "N", "L": "m", "T": "C"}

# Joint rotational-spring initial stiffness (N.m/rad) — near-rigid until the
# seeded peak is reached; only the peak is validated.
JOINT_K = 1.0e10

#: The ``Joint3D`` spring (index into ``eleResponse(tag, "force")``) driven by
#: a +X lateral push: the x′z′ plane bends about y′ (index 1).
_DIRECTION_SPRING_INDEX = 1


# ═══════════════════════════════════════════════════════════════
# Strength inputs (OpenSees-free, unit-testable)
# ═══════════════════════════════════════════════════════════════


def beam_reinforcement_index(
    n_bars: int = N_BEAM_BARS,
    bar_diameter: float = BAR_DIAMETER,
    beam_width: float = BEAM_WIDTH,
    beam_depth: float = BEAM_DEPTH,
    fy_pa: float = FY_BEAM_PA,
    fc_pa: float = FC_PA,
) -> float:
    """Beam reinforcement index ``BI = ρ_b·f_yb/f′c`` (NSEL Report 020 §4.3.1.3).

    The beam reinforcement ratio ``ρ_b`` is the *total* longitudinal beam bar
    area divided by the gross beam cross-section (width × depth), exactly as
    defined in the NSEL Report 020 — not the effective-depth tension ratio.
    """
    import math

    area = n_bars * math.pi / 4.0 * bar_diameter**2
    rho = area / (beam_width * beam_depth)
    return rho * fy_pa / fc_pa


def kls_tau_max_pa(fc_pa: float = FC_PA) -> float:
    """Kim–LaFave–Song simplified peak joint shear stress (Pa) for C-noSLT."""
    bi = beam_reinforcement_index(fc_pa=fc_pa)
    return joint_shear_stress_pa(fc_pa, bi, "interior")


def experimental_joint_shear_stress_pa(
    fmax_kn: float = FMAX_EXP_KN,
    *,
    n2_kn: float = 25.0,
    lb_m: float = BEAM_HALF_SPAN,
    hc_m: float = COL_DEPTH,
    hb_m: float = BEAM_DEPTH,
) -> float:
    """Experimental horizontal joint shear stress (Pa) from the peak lateral force.

    Reproduces Melo et al. (2021) MethodsX Eqs. (8)–(11): beam reactions from
    global equilibrium, the joint shear force ``V_jh = (M_b1 + M_b2)/jd − V_col``
    with ``jd = 0.75·h_b``, and ``τ_jh = V_jh/(b_c·h_c)``.  The +N2 gravity term
    (25 kN) is retained through the ``n2_kn`` offset.
    """
    # Beam reactions (kN) — MethodsX Eq. (8)/(9): R_br = ¾F_l − N2/2.
    r_br = 0.75 * fmax_kn - n2_kn / 2.0
    r_bl = -0.75 * fmax_kn - n2_kn / 2.0
    # Beam moments at the joint face (kN·m), lever arm L_b − h_c/2.
    lever = lb_m - hc_m / 2.0
    m_sum = (abs(r_bl) + abs(r_br)) * lever
    # Horizontal joint shear force (kN).
    jd = 0.75 * hb_m
    v_jh = m_sum / jd - fmax_kn
    # Horizontal joint shear stress (Pa) over the joint's shear area b_c·h_c.
    return v_jh * 1.0e3 / (COL_DEPTH * COL_WIDTH)


def experimental_peak_moment(fmax_kn: float = FMAX_EXP_KN) -> float:
    """Experimental peak shear-equivalent moment (N·m) for one ``Joint3D`` spring."""
    tau = experimental_joint_shear_stress_pa(fmax_kn)
    return joint_shear_equivalent_moment(tau, JOINT_VOLUME)


# ═══════════════════════════════════════════════════════════════
# Model construction
# ═══════════════════════════════════════════════════════════════


def build_joint(
    ops,
    m_peak: float,
    *,
    element_tag: int = 100,
    center_node_tag: int = 1000,
) -> int:
    """Build the C-noSLT cruciform sub-assemblage with the ``Joint3D`` element.

    Two columns span ±Z and two beams span ±X, all framing into the joint block;
    the two ±Y faces (where transverse beams would sit in the 3D specimens) are
    empty but still participate through the element's rigid links.  The three
    rotational springs are elastic-perfectly-plastic (``Steel01``, zero
    hardening), each yielding at *m_peak*.  The column base is pinned and the
    beam tips are rollers (vertical only), matching the reported test rig; the
    column top is pushed laterally.

    Args:
        ops: the OpenSeesPy module (``openseespy.opensees``).
        m_peak: Peak shear-equivalent moment (N.m) seeded on each spring.
        element_tag: Tag for the ``Joint3D`` element.
        center_node_tag: Tag for the auto-generated centre node (must not
            already exist in the domain).

    Returns:
        The ``Joint3D`` element tag.
    """
    ops.model("basic", "-ndm", 3, "-ndf", 6)

    # ── Member material + elastic sections ──
    ops.uniaxialMaterial("Elastic", 10, E_MEMBER)
    # Column 0.30 × 0.30 m (A = 0.09, I = 0.3⁴/12); square, so axes are moot.
    ops.section("Elastic", 1, E_MEMBER, 0.09, 6.75e-4, 6.75e-4, G_MEMBER, 1.35e-3)
    # Beam 0.45 deep × 0.30 wide.  With vecxz=(0,0,1) the beam local z is
    # vertical, so Iy (bending about the horizontal local y) is the strong axis.
    ops.section("Elastic", 2, E_MEMBER, 0.135, 1.0125e-3, 2.278e-3, G_MEMBER, 2.0e-3)
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)  # beams (vecxz vertical Z)
    ops.geomTransf("Linear", 2, 1.0, 0.0, 0.0)  # columns (vecxz horizontal X)

    # ── Joint rotational springs (moment-rotation, EPP) ──
    for tag in (20, 21, 22):
        ops.uniaxialMaterial("Steel01", tag, m_peak, JOINT_K, 0.0)

    # ── Joint face nodes + member far ends ──
    hx = COL_DEPTH / 2.0  # beam face offset (X)
    hy = COL_WIDTH / 2.0  # empty ±Y face offset
    hz = BEAM_DEPTH / 2.0  # column face offset (Z)
    ops.node(1, -hx, 0.0, 0.0)  # −x′ beam face
    ops.node(2, hx, 0.0, 0.0)  # +x′ beam face
    ops.node(3, 0.0, -hy, 0.0)  # −y′ empty face
    ops.node(4, 0.0, hy, 0.0)  # +y′ empty face
    ops.node(5, 0.0, 0.0, -hz)  # −z′ column face
    ops.node(6, 0.0, 0.0, hz)  # +z′ column face
    lb = BEAM_HALF_SPAN
    lc = COLUMN_HALF_HEIGHT
    ops.node(7, -lb, 0.0, 0.0)  # −x′ beam tip (roller)
    ops.node(8, lb, 0.0, 0.0)  # +x′ beam tip (roller)
    ops.node(11, 0.0, 0.0, -lc)  # column base (pinned)
    ops.node(12, 0.0, 0.0, lc)  # column top (lateral load)

    # ── Members (elastic) framing into the four active faces ──
    ops.element("elasticBeamColumn", 1, 1, 7, 2, 1)  # −x′ beam
    ops.element("elasticBeamColumn", 2, 2, 8, 2, 1)  # +x′ beam
    ops.element("elasticBeamColumn", 5, 5, 11, 1, 2)  # −z′ column
    ops.element("elasticBeamColumn", 6, 6, 12, 1, 2)  # +z′ column

    # ── The bidirectional joint element ──
    # 6 external nodes (order −x′, +x′, −y′, +y′, −z′, +z′), the centre-node tag,
    # the three rotational-spring materials, and the no-damage flag.
    ops.element("Joint3D", element_tag, 1, 2, 3, 4, 5, 6, center_node_tag, 20, 21, 22, 0)

    # ── Restraints (planar 3D: XZ in-plane, Y out-of-plane) ──
    # Out-of-plane (uy, rx, rz) fixed on the face nodes and the column top; the
    # column base and the beam tips each carry their full fixity in a single
    # fix() call (re-fixing an already-constrained DOF raises in OpenSeesPy 3.8).
    for tag in (1, 2, 3, 4, 5, 6, 12):
        ops.fix(tag, 0, 1, 0, 1, 0, 1)  # uy, rx, rz fixed (out-of-plane)
    ops.fix(11, 1, 1, 1, 1, 0, 1)  # column base pinned (ux, uz fixed, ry free)
    for tip in (7, 8):
        ops.fix(tip, 0, 1, 1, 1, 0, 1)  # beam-tip rollers (uz fixed, ux free)

    return element_tag


def pushover(
    ops,
    *,
    element_tag: int = 100,
    n_steps: int = 60,
    dstep: float = 0.002,
) -> tuple[list[float], float, float]:
    """Monotonic lateral push of the column top; return spring moments and forces.

    Args:
        ops: the OpenSeesPy module.
        element_tag: The ``Joint3D`` element tag.
        n_steps: Number of displacement-control steps.
        dstep: Displacement increment per step (m).

    Returns:
        ``(spring_moments, top_disp, base_shear)`` — the three spring moments
        ``[Mx, My, Mz]`` (N.m) from ``eleResponse(..., "force")``, the column-top
        displacement (m), and the base shear (N) recovered from the beam-tip
        roller reactions (the column's own reported shear is corrupted by the
        joint's rigid-link MPCs — see ``lowes_altoontash_cruciform._base_shear``).

    Raises:
        RuntimeError: If the pushover fails to converge.
    """
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(12, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    ops.constraints("Transformation")  # required for the Joint3D MPCs
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-8, 100)
    ops.algorithm("Newton")
    ops.integrator("DisplacementControl", 12, 1, dstep)
    ops.analysis("Static")
    ok = ops.analyze(n_steps)
    if ok != 0:
        raise RuntimeError("melo C-noSLT Joint3D pushover failed to converge")

    moments = list(ops.eleResponse(element_tag, "force"))
    disp = ops.nodeDisp(12, 1)
    base_shear = _base_shear(ops)
    return moments, disp, base_shear


def _base_shear(ops) -> float:
    """Base shear (N), signed, from the beam-tip roller reactions.

    The column's own reported shear is corrupted by the joint's rigid-link
    MPCs, so the base shear is recovered from global equilibrium: the lateral
    load's overturning moment ``V·H_col`` is balanced by the couple of the
    beam-tip vertical reactions ``R7``/``R8`` over the one-sided lever arm
    ``L_beam`` (joint centre to tip).  A +x drift gives a negative (resisting)
    base shear.  With ``vecxz=(0,0,1)`` the beam local z is vertical, so the
    vertical shear is the local ``Vz`` — index 8 of the 12-long end-force
    vector at the j-node tip (mirrors ``lowes_altoontash_cruciform._base_shear_3d``).

    Validated on the fixed wheel (2026-12-11): the recovered base shear equals
    the applied lateral load exactly, so the sign/lever-arm convention is
    correct.  The cruciform's lateral capacity is ``V = M_joint/(H_col − h_b)``
    (the clear column height ``2·L_c − h_b``), which is ``1.275×`` the
    MethodsX-equivalent lever (``2·L_b − h_c − h_b``) — see
    ``docs/melo_joint_benchmark.md``.
    """
    r7 = ops.eleResponse(1, "force")[8]  # −x beam tip (node 7, j-node) vertical Vz
    r8 = ops.eleResponse(2, "force")[8]  # +x beam tip (node 8, j-node) vertical Vz
    l_beam = BEAM_HALF_SPAN  # one-sided lever arm (joint centre to beam tip)
    h_col = 2.0 * COLUMN_HALF_HEIGHT  # total column height (base to top)
    return (r7 - r8) * l_beam / h_col


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling of the C-noSLT cruciform)
# ═══════════════════════════════════════════════════════════════


def build_model() -> SAPModelData:
    """Build the C-noSLT cruciform as a :class:`SAPModelData` for the GUI.

    The *production* spelling of the same study :func:`build_joint` validates:
    a planar interior beam-column joint — two columns spanning ±Z and two beams
    spanning ±X, all framing into a single joint block — wired to the
    bidirectional ``joint3d`` tier through a ``set_joint_model`` override, so a
    ``build_model → mesh`` recipe produces the same geometry the test script
    builds directly and the GUI can open, render and analyse it.  The builder
    describes the study; it imports no OpenSees and performs no analysis.

    Geometry (SI: m) matches the reported rig: a 300 × 300 mm column (half
    height 1.5 m either side of the joint), a 300 × 450 mm beam (half span
    2.0 m), the column base pinned and the beam tips on rollers.  The members
    are concrete sections (the joint's rebar is inferred from them); the beam's
    7 Ø12 longitudinal bars yield the beam reinforcement index
    ``BI ≈ 0.089`` that seeds the Kim–LaFave–Song peak
    (``joint3d_peak_moment = 120.2 kN·m`` — the manifest's KLS row).

    Returns:
        The cruciform as ``SAPModelData``, carrying one
        :class:`~fea_toolkit.model.sap_data.ModellingOverride` that scopes the
        joint to the ``joint3d`` tier and a reference lateral load (``PUSH``,
        +X at the column top).
    """
    # Concrete + rebar (SI: Pa); members are concrete so the joint is RC.
    materials = {
        "CONC": Material("CONC", "Concrete", Fc=FC_PA, E_mod=E_MEMBER, G_mod=G_MEMBER),
        "REBAR": Material("REBAR", "Rebar", Fy=FY_BEAM_PA, E_mod=2.0e11),
    }
    # Column 0.30 × 0.30 m (square); beam 0.45 deep × 0.30 wide carrying the
    # 7 Ø12 longitudinal bars (4 top + 3 bottom) — the total area whose ratio
    # to the gross section defines BI.  The elastic section properties (A, I33,
    # I22, J) are derived from the rectangle so the members have stiffness (the
    # modal / pushover paths need a non-singular stiffness matrix).
    col_props = rect_props(COL_DEPTH, COL_WIDTH)
    bm_props = rect_props(BEAM_DEPTH, BEAM_WIDTH)
    sections = {
        "COL": ConcreteRectangularSection(
            name="COL",
            shape="Rectangular",
            material="CONC",
            A=col_props["A"],
            I33=col_props["I33"],
            I22=col_props["I22"],
            J=col_props["J"],
            depth=COL_DEPTH,
            bf=COL_WIDTH,
            cover=0.03,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.016,
            bot_bar_dia=0.016,
            rebar_material="REBAR",
        ),
        "BM": ConcreteRectangularSection(
            name="BM",
            shape="Rectangular",
            material="CONC",
            A=bm_props["A"],
            I33=bm_props["I33"],
            I22=bm_props["I22"],
            J=bm_props["J"],
            depth=BEAM_DEPTH,
            bf=BEAM_WIDTH,
            cover=0.03,
            top_bars=4,
            bot_bars=3,
            top_bar_dia=BAR_DIAMETER,
            bot_bar_dia=BAR_DIAMETER,
            rebar_material="REBAR",
        ),
    }

    # ── Nodes (the joint at the origin; members frame its far ends) ──
    nodes = {
        "joint": Node("joint", 1, 0.0, 0.0, 0.0),
        "cbase": Node("cbase", 2, 0.0, 0.0, -COLUMN_HALF_HEIGHT),
        "ctop": Node("ctop", 3, 0.0, 0.0, COLUMN_HALF_HEIGHT),
        "bl": Node("bl", 4, -BEAM_HALF_SPAN, 0.0, 0.0),
        "br": Node("br", 5, BEAM_HALF_SPAN, 0.0, 0.0),
    }

    # ── Frame elements (single member per side; the joint split re-points them) ──
    frame_elements = {
        "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="cbase", node_j="joint"),
        "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="joint", node_j="ctop"),
        "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="bl", node_j="joint"),
        "b2": FrameElement(elem_id="b2", elem_tag=4, node_i="joint", node_j="br"),
    }

    # ── Restraints (planar X-Z: the joint and column top are out-of-plane
    #    fixed; the base pinned and the beam tips on rollers, per the rig) ──
    restraints = {
        "joint": Restraint([0, 1, 0, 1, 0, 1]),  # uy, rx, rz fixed
        "cbase": Restraint([1, 1, 1, 1, 0, 1]),  # pinned base
        "ctop": Restraint([0, 1, 0, 1, 0, 1]),  # out-of-plane; lateral load point
        "bl": Restraint([0, 1, 1, 1, 0, 1]),  # roller (vertical)
        "br": Restraint([0, 1, 1, 1, 0, 1]),  # roller (vertical)
    }

    return SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments={"c1": "COL", "c2": "COL", "b1": "BM", "b2": "BM"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"PUSH": LoadPattern(name="PUSH", pattern_type="Other")},
        joint_loads=[JointLoad(pattern="PUSH", node_id="ctop", fx=1.0)],
        # Nominal seismic mass (kg) of the half-storey tributary above the joint
        # — a review aid so the modal / pushover paths have a mass matrix; the
        # exact value affects only the ADRS conversion, never the backbone.
        added_masses={"ctop": 20000.0},
        units=UNITS,
        modelling_overrides=[
            ModellingOverride(kind=OVERRIDE_JOINT_MODEL, params={"tier": "joint3d"}),
        ],
    )


# ═══════════════════════════════════════════════════════════════
# Manifest
# ═══════════════════════════════════════════════════════════════


def write_manifest(
    *,
    n_steps: int = 60,
    dstep: float = 0.002,
) -> dict:
    """Run the lateral pushovers and write the JSON metrics manifest.

    Seeds the springs with the *experimental* peak moment (element-mechanics
    row) and the *KLS* peak moment (strength-model row), pushes +X, and writes
    the recovered spring moment and base shear of each.  Consumed by
    ``papers/melo_joint.qmd`` (rendered without OpenSees); this module is the
    only place the analyses run.

    Returns:
        The manifest dict.
    """
    bi = beam_reinforcement_index()
    tau_kls = kls_tau_max_pa()
    tau_exp = experimental_joint_shear_stress_pa()
    m_exp = experimental_peak_moment()
    m_kls = joint_shear_equivalent_moment(tau_kls, JOINT_VOLUME)

    rows = {}
    for label, m_peak in (("experimental", m_exp), ("kls", m_kls)):
        ops.wipe()
        build_joint(ops, m_peak)
        moments, disp, base_shear = pushover(ops, n_steps=n_steps, dstep=dstep)
        idx = _DIRECTION_SPRING_INDEX
        rows[label] = {
            "seed_moment_nm": m_peak,
            "recovered_spring_moment_nm": moments[idx],
            "top_disp_m": disp,
            "base_shear_n": abs(base_shear),
            "base_shear_kn": abs(base_shear) / 1000.0,
        }
        ops.wipe()

    manifest = {
        "specimen": "C-noSLT",
        "reference": (
            "Pohoryles et al. 2021 (Eng. Struct. 234:111991); Melo et al. 2021 (MethodsX 8:101409)"
        ),
        "experimental": {
            "fmax_kn": FMAX_EXP_KN,
            "tau_jh_mpa": tau_exp / 1.0e6,
            "fc_mpa": FC_PA / 1.0e6,
            "fy_beam_mpa": FY_BEAM_PA / 1.0e6,
        },
        "strength_model": {
            "model": "Kim–LaFave–Song simplified (capacity/kim_lafave_song.py)",
            "bi": bi,
            "tau_max_mpa": tau_kls / 1.0e6,
            "ratio_to_experiment": tau_kls / tau_exp,
        },
        "joint_volume_m3": JOINT_VOLUME,
        "models": rows,
    }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


__all__ = [
    "BEAM_HALF_SPAN",
    "BEAM_WIDTH",
    "COLUMN_HALF_HEIGHT",
    "COL_DEPTH",
    "COL_WIDTH",
    "FC_PA",
    "FMAX_EXP_KN",
    "FY_BEAM_PA",
    "JOINT_VOLUME",
    "N_BEAM_BARS",
    "beam_reinforcement_index",
    "build_joint",
    "build_model",
    "experimental_joint_shear_stress_pa",
    "experimental_peak_moment",
    "kls_tau_max_pa",
    "manifest_path",
    "pushover",
    "write_manifest",
]
