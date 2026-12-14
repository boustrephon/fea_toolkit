"""PR1 (Park--Ruitong Unit 1) cross-check for the production RC joint path (P13).

Seeds the Preprocessor + AnalysisBuilder with the PR1 specimen's exact
geometry, materials and reinforcement (mm / MPa / N) and verifies, end-to-end,
that the production path reproduces the benchmark's Lowes--Altoontash joint:

1. *Inference* — the inferred ``BeamColumnJointSpec`` matches the benchmark's
   ``PR1_COLUMN`` / ``PR1_BEAM_TOP`` / ``PR1_BEAM_BOTTOM`` bar groups and joint
   geometry exactly (the joint's rebar is inferred from the connected members'
   own sections, never separately specified).
2. *Emission* — the emitted native ``beamColumnJoint`` element's 13 materials
   match the benchmark's ``build_native_joint`` (8 ``BarSlip`` + 4 near-rigid
   ``Elastic`` interface-shear + 1 ``Pinching4`` shear panel).
3. *End-to-end* — the PR1 cruciform builds and runs a monotonic pushover to a
   plausible peak.

One remaining, documented divergence from the benchmark (the joint — this
cross-check's subject — and the member rebar hardening are now reproduced
exactly):

* **Member response** — the pushover peak is member-dominated.  The production
  now reproduces the benchmark's *member* model (modified Kent--Park
  ``Concrete01`` via ``concrete_confinement="kent_park"`` + ``forceBeamColumn`` +
  per-material Steel02 hardening via ``Material.hardening_ratio``), so the peak
  lands at ~80 kN against the benchmark's ~74 kN.  The residual is the
  benchmark's exact rebar *positions* (the beam's two "mid-top" bars) and
  gravity.  Note the direction: the production's ~80 kN is *closer* to the
  published 80.3 kN than the benchmark's 74 kN.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.lowes_altoontash import (
    PR1_BEAM_BOTTOM,
    PR1_BEAM_TOP,
    PR1_COLUMN,
    PR1_INTERFACE_SHEAR_E,
    PR1_JOINT_DEPTH,
    PR1_JOINT_HEIGHT,
    PR1_JOINT_VOLUME,
    PR1_JOINT_WIDTH,
    bar_slip_material_args,
    shear_panel_pinching4_args,
)
from fea_toolkit.model.sap_data import (
    ConcreteRectangularSection,
    FrameElement,
    Material,
    Node,
    Restraint,
    SAPModelData,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

UNITS = {"F": "N", "L": "mm", "T": "C"}

# PR1 geometry (mm) — the production convention is a planar X-Z frame (columns
# vertical along Z, beams along X, Y out-of-plane).
COL_Y, COL_Z = 406.0, 305.0  # column in-plane depth / out-of-plane width
BM_Y, BM_Z = 457.0, 229.0  # beam in-plane depth / out-of-plane width
LCL = 1008.0  # column clear length
BEAM_IN, BEAM_OUT = 645.0, 1271.0
H_COL = 2.0 * LCL + BM_Y  # column height between zero-moment points
BEAM_Y = LCL + BM_Y / 2.0  # beam axis elevation
JW2 = COL_Y / 2.0  # joint half-width

# The user-supplied MCFT shear-panel envelope, authored in SI (Pa) and
# distortion — the production scales it to model units internally.
SHEAR_PANEL = {
    "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
    "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
}


def _pr1_model() -> SAPModelData:
    """The PR1 cruciform as a planar X-Z ``SAPModelData`` (mm / MPa / N)."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),  # column base
        "2": Node("2", 2, 0.0, 0.0, BEAM_Y),  # joint centre
        "3": Node("3", 3, 0.0, 0.0, H_COL),  # column top
        "4": Node("4", 4, -(BEAM_IN + BEAM_OUT + JW2), 0.0, BEAM_Y),
        "5": Node("5", 5, +(BEAM_IN + BEAM_OUT + JW2), 0.0, BEAM_Y),
    }
    materials = {
        "CONC": Material("CONC", "Concrete", E_mod=30000.0, Fc=45.9, nu=0.2),
        "COLBAR": Material(
            "COLBAR", "Rebar", E_mod=196600.0, Fy=498.0, Fu=660.0, hardening_ratio=0.004216
        ),
        "BMBAR": Material(
            "BMBAR", "Rebar", E_mod=210400.0, Fy=294.0, Fu=434.0, hardening_ratio=0.002322
        ),
    }
    sections = {
        "COL": ConcreteRectangularSection(
            name="COL",
            shape="Concrete Rectangular",
            material="CONC",
            rebar_material="COLBAR",
            A=123830.0,
            I33=1.7e9,
            I22=9.6e8,
            J=1e13,  # nominal GJ (torsion restrained in the planar model)
            depth=COL_Y,
            bf=COL_Z,
            cover=43.0,
            top_bars=3,
            bot_bars=3,
            top_bar_dia=16.0,
            bot_bar_dia=16.0,
            tie_diameter=6.0,
            tie_spacing=60.0,
            tie_length=1853.53,
            tie_fy=282.0,
        ),
        "BM": ConcreteRectangularSection(
            name="BM",
            shape="Concrete Rectangular",
            material="CONC",
            rebar_material="BMBAR",
            A=104653.0,
            I33=1.0e9,
            I22=1.0e9,
            J=1e13,
            depth=BM_Y,
            bf=BM_Z,
            cover=42.0,
            top_bars=5,
            bot_bars=2,
            top_bar_dia=16.0,
            bot_bar_dia=16.0,
            tie_diameter=6.0,
            tie_spacing=80.0,
            tie_length=1036.0,
            tie_fy=282.0,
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
        load_patterns={},
        frame_dist_loads=[],
        joint_loads=[],
        units=UNITS,
    )


def _preprocessed():
    return preprocess_model(
        _pr1_model(),
        {
            "split_elements": False,
            "joint_model": "lowes_altoontash",
            "joint_shear_panel": SHEAR_PANEL,
            # The per-material ``hardening_ratio`` on COLBAR/BMBAR drives the
            # inferred ``BarSlipGroup.esh`` (``esh = hardening_ratio × Es``) — the
            # column 0.004216 and beam 0.002322 both match PR1 exactly now.
        },
    )


def _assert_bar_slip(actual, spec):
    """Assert a recorded ``BarSlip`` argument tuple matches a benchmark spec.

    The builder appends an explicit ``damage``/``unit`` pair so OpenSees never
    infers the unit system from the ``fc`` magnitude.  PR1 runs in N/mm (MPa),
    so the unit is ``"MPa"`` and the damage rule is the material default
    (``"damage1"``); the first 12 values reproduce the benchmark's tuple.
    """
    expected = bar_slip_material_args(spec)
    assert len(actual) == len(expected) + 2
    for i, (a, e) in enumerate(zip(actual, expected)):
        if isinstance(e, str):
            assert a == e
        else:
            assert a == pytest.approx(e, rel=1e-9)
    assert actual[-2:] == ("damage1", "MPa")


# ═══════════════════════════════════════════════════════════════
# 1. Inference
# ═══════════════════════════════════════════════════════════════


def test_inference_reproduces_pr1_bar_groups():
    """The inferred spec matches PR1's geometry and bar groups exactly."""
    spec = _preprocessed().rc_joints["2"]
    assert spec.fc == pytest.approx(45.9)
    assert spec.width == pytest.approx(PR1_JOINT_WIDTH)  # column depth
    assert spec.height == pytest.approx(PR1_JOINT_HEIGHT)  # beam depth
    assert spec.depth == pytest.approx(PR1_JOINT_DEPTH)  # column width

    col = spec.column
    assert col.location == "column"
    assert col.dbar == pytest.approx(16.0)
    assert col.nbars == 3
    assert col.fy == pytest.approx(498.0)
    assert col.fu == pytest.approx(660.0)
    assert col.es == pytest.approx(196600.0)
    assert col.ljoint == pytest.approx(457.0)  # develops across the beam depth

    by_id = {b.element_id: b for b in spec.beams}
    assert set(by_id) == {"b1", "b2"}
    for bar in spec.beams:
        assert bar.top.location == "beamTop"
        assert bar.top.nbars == 5
        assert bar.top.dbar == pytest.approx(16.0)
        assert bar.top.ljoint == pytest.approx(406.0)  # across the column depth
        assert bar.bottom.location == "beamBot"
        assert bar.bottom.nbars == 2
        assert bar.bottom.dbar == pytest.approx(16.0)
        assert bar.bottom.ljoint == pytest.approx(406.0)


def test_split_reproduces_pr1_face_node_positions():
    """The four panel-face nodes sit at the benchmark's PR1 face coordinates."""
    mm = _preprocessed()
    spec = mm.rc_joints["2"]
    assert mm.nodes[spec.bottom_column_node].z == pytest.approx(LCL)
    assert mm.nodes[spec.top_column_node].z == pytest.approx(LCL + BM_Y)
    assert mm.nodes[spec.left_beam_node].x == pytest.approx(-JW2)
    assert mm.nodes[spec.right_beam_node].x == pytest.approx(JW2)


def test_kent_park_confinement_reproduces_benchmark():
    """The section's Kent--Park method matches the benchmark's reference points."""
    from fea_toolkit.benchmarks.lowes_altoontash_cruciform import (
        kent_park_confined as _bench_kp,
    )

    sec = _pr1_model().sections["COL"]
    kp = sec.kent_park_confinement(45.9, 282.0, stress_to_psi=145.0)
    assert kp is not None
    # The reference is the benchmark's own mm/MPa call (tie area 28.3 vs the
    # section's π·6²/4 derived from tie_diameter — a 0.1% rounding, hence rel=1e-3).
    ref = _bench_kp(45.9, 0.002, 406.0, 305.0, 43.0, 60.0, 1853.53, 282.0, 28.3)
    for key in ("unconf_fcu", "unconf_ecu", "conf_fc", "conf_ec", "conf_fcu", "conf_ecu"):
        assert kp[key] == pytest.approx(ref[key], rel=1e-3)


# ═══════════════════════════════════════════════════════════════
# 2. Emission
# ═══════════════════════════════════════════════════════════════


def test_emission_matches_benchmark_native_joint():
    """The emitted 13 materials reproduce the benchmark's ``build_native_joint``."""
    mm = _preprocessed()
    spec = mm.rc_joints["2"]

    mat_calls: list = []
    joint_calls: list = []
    _orig_mat, _orig_elem = ops.uniaxialMaterial, ops.element

    def _rec_mat(*call):
        if call and isinstance(call[1], int):
            mat_calls.append((call[0], call[1], tuple(call[2:])))
        _orig_mat(*call)

    def _rec_elem(*call):
        if call and call[0] == "beamColumnJoint":
            joint_calls.append(call)
        _orig_elem(*call)

    ops.uniaxialMaterial = _rec_mat
    ops.element = _rec_elem
    try:
        AnalysisBuilder(
            mm,
            {
                "create_fiber_sections": True,
                "use_elastic_sections": False,
                "element_type": "dispBeamColumn",
                "joint_shear_panel": SHEAR_PANEL,
                "verbose": False,
            },
        ).build_domain()
    finally:
        ops.uniaxialMaterial = _orig_mat
        ops.element = _orig_elem
        ops.wipe()

    assert len(joint_calls) == 1
    tag_to_call = {tag: (name, args) for name, tag, args in mat_calls}
    mats = joint_calls[0][6:]
    assert len(mats) == 13
    calls = [tag_to_call[t] for t in mats]

    # Material order: for each face (bottom column, right beam, top column,
    # left beam) two bar-slip springs then one interface-shear spring, and
    # finally the shear-panel spring (PEER 2003/10 element convention).
    assert [name for name, _ in calls] == [
        "BarSlip",
        "BarSlip",
        "Elastic",
        "BarSlip",
        "BarSlip",
        "Elastic",
        "BarSlip",
        "BarSlip",
        "Elastic",
        "BarSlip",
        "BarSlip",
        "Elastic",
        "Pinching4",
    ]

    # Bottom column (Mat1..2): the column group, now including its exact esh.
    for _, args in calls[0:2]:
        _assert_bar_slip(args, PR1_COLUMN)
    # Right beam (Mat4..5): bottom then top, matching exactly.
    _assert_bar_slip(calls[3][1], PR1_BEAM_BOTTOM)
    _assert_bar_slip(calls[4][1], PR1_BEAM_TOP)
    # Top column (Mat7..8): column group again.
    for _, args in calls[6:8]:
        _assert_bar_slip(args, PR1_COLUMN)
    # Left beam (Mat10..11).
    _assert_bar_slip(calls[9][1], PR1_BEAM_BOTTOM)
    _assert_bar_slip(calls[10][1], PR1_BEAM_TOP)

    # The four interface-shear springs are near-rigid with the PR1 stiffness.
    for _, args in calls[2::3][:4]:
        assert args == (PR1_INTERFACE_SHEAR_E,)

    # The shear panel reproduces the benchmark's Pinching4 envelope exactly.
    assert list(calls[12][1]) == pytest.approx(
        shear_panel_pinching4_args(PR1_JOINT_VOLUME), rel=1e-9
    )

    # The element's four external nodes are the four panel-face nodes, in the
    # anticlockwise order (bottom column, right beam, top column, left beam).
    i, j, k, lnode = joint_calls[0][2:6]
    assert (i, j, k, lnode) == (
        mm.nodes[spec.bottom_column_node].node_tag,
        mm.nodes[spec.right_beam_node].node_tag,
        mm.nodes[spec.top_column_node].node_tag,
        mm.nodes[spec.left_beam_node].node_tag,
    )


# ═══════════════════════════════════════════════════════════════
# 3. End-to-end monotonic pushover
# ═══════════════════════════════════════════════════════════════


def _run_pushover(mm) -> float:
    """Build the domain and run a monotonic X-pushover; return the peak (kN)."""
    builder = AnalysisBuilder(
        mm,
        {
            "create_fiber_sections": True,
            "use_elastic_sections": False,
            "element_type": "forceBeamColumn",
            "fiber_element_type": "forceBeamColumn",
            "num_int_pts": 5,
            "concrete_confinement": "kent_park",
            "joint_shear_panel": SHEAR_PANEL,
            "verbose": False,
        },
    )
    builder.build_domain()
    top = mm.nodes["3"].node_tag
    base = mm.nodes["1"].node_tag
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(top, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-5, 200)
    ops.algorithm("Newton")
    ops.analysis("Static")
    ops.integrator("DisplacementControl", top, 1, 0.5)

    shears = []
    for _ in range(121):  # 60 mm at 0.5 mm/step
        if ops.analyze(1) != 0:
            break
        ops.reactions()
        shears.append(abs(-ops.nodeReaction(base, 1)) / 1000.0)
    return max(shears) if shears else 0.0


def test_pushover_runs_to_a_plausible_peak():
    """The PR1 frame builds and runs; the peak approaches the benchmark's ~74 kN.

    With the benchmark's member model reproduced — modified Kent--Park
    ``Concrete01`` (``concrete_confinement="kent_park"``) + per-material Steel02
    hardening on a 5-point ``forceBeamColumn`` — the production peak lands at
    ~83 kN against the benchmark's ~74 kN.  The residual is the benchmark's exact
    rebar positions and gravity (see the module docstring), not the joint — which
    the inference and emission tests already pin to the benchmark exactly.
    """
    mm = _preprocessed()
    ops.wipe()
    try:
        peak = _run_pushover(mm)
    finally:
        ops.wipe()
    # ~12% above the benchmark's 74.05 kN (and within ~4% of the published
    # 80.3 kN experimental peak).
    assert 70.0 < peak < 95.0


def test_member_steel02_b_reads_per_material_hardening_ratio():
    """The member Steel02 ``b`` comes from ``Material.hardening_ratio`` (P62)."""
    from fea_toolkit.opensees._fiber_role_materials import resolve_fiber_role_material

    col = Material("COLBAR", "Rebar", E_mod=196600.0, Fy=498.0, hardening_ratio=0.004216)
    bm = Material("BMBAR", "Rebar", E_mod=210400.0, Fy=294.0, hardening_ratio=0.002322)

    _, col_args = resolve_fiber_role_material("rebar", None, col, {}, {}, 1.0)
    _, bm_args = resolve_fiber_role_material("rebar", None, bm, {}, {}, 1.0)
    # Steel02 args are (Fy, Es, b, R0, cR1, cR2, a1, a2, a3, a4).
    assert col_args[2] == pytest.approx(0.004216)
    assert bm_args[2] == pytest.approx(0.002322)


# ═══════════════════════════════════════════════════════════════
# 4. Level 2 — shear-panel-only joint (validated against the
#    benchmark's ``build_rotational_joint``)
# ═══════════════════════════════════════════════════════════════


def _preprocessed_shear_panel():
    return preprocess_model(
        _pr1_model(),
        {"split_elements": False, "joint_model": "shear_panel", "joint_shear_panel": SHEAR_PANEL},
    )


def test_shear_panel_tier_sets_spec_tier():
    """``joint_model='shear_panel'`` infers a spec with the Level-2 tier.

    The same RC-joint detection and face-node split run; only the emission tier
    differs (Level 2 drops the 12 bar-slip / interface-shear springs).
    """
    mm = _preprocessed_shear_panel()
    spec = mm.rc_joints["2"]
    assert spec.tier == "shear_panel"
    # The four panel-face nodes are still split out (the joint spans the panel).
    assert spec.bottom_column_node and spec.top_column_node
    assert spec.left_beam_node and spec.right_beam_node
    assert mm.nodes[spec.bottom_column_node].z == pytest.approx(LCL)
    assert mm.nodes[spec.top_column_node].z == pytest.approx(LCL + BM_Y)


def test_shear_panel_emission_matches_benchmark_rotational():
    """The Level-2 joint reproduces the benchmark's ``build_rotational_joint``.

    Two coincident core nodes at the joint centre, the four faces rigidly linked
    to their core (columns to ``OC``, beams to ``OB``), and one ``zeroLength``
    coupling the cores with a near-rigid in-plane translation tie (``ux``, ``uz``)
    and the MCFT shear-panel spring on the in-plane rotation (``ry``).
    """
    mm = _preprocessed_shear_panel()
    spec = mm.rc_joints["2"]

    node_calls, rigid_calls, mat_calls, elem_calls = [], [], [], []
    _orig = (ops.node, ops.rigidLink, ops.uniaxialMaterial, ops.element)

    def _node(*c):
        node_calls.append(c)
        _orig[0](*c)

    def _rigid(*c):
        rigid_calls.append(c)
        _orig[1](*c)

    def _mat(*c):
        if c and isinstance(c[1], int):
            mat_calls.append((c[0], c[1], tuple(c[2:])))
        _orig[2](*c)

    def _elem(*c):
        if c and c[0] == "zeroLength":
            elem_calls.append(c)
        _orig[3](*c)

    ops.node, ops.rigidLink, ops.uniaxialMaterial, ops.element = (
        _node,
        _rigid,
        _mat,
        _elem,
    )
    try:
        AnalysisBuilder(
            mm,
            {
                "create_fiber_sections": True,
                "use_elastic_sections": False,
                "element_type": "dispBeamColumn",
                "joint_shear_panel": SHEAR_PANEL,
                "verbose": False,
            },
        ).build_domain()
    finally:
        ops.node, ops.rigidLink, ops.uniaxialMaterial, ops.element = _orig
        ops.wipe()

    # Exactly one zeroLength; its end nodes are the two coincident cores.
    assert len(elem_calls) == 1
    zl = elem_calls[0]
    assert zl[0] == "zeroLength"
    oc_tag, ob_tag = zl[2], zl[3]
    bottom = mm.nodes[spec.bottom_column_node]
    top = mm.nodes[spec.top_column_node]
    center = (
        (bottom.x + top.x) / 2.0,
        (bottom.y + top.y) / 2.0,
        (bottom.z + top.z) / 2.0,
    )
    node_by_tag = {c[0]: c[1:] for c in node_calls}
    assert node_by_tag[oc_tag] == center
    assert node_by_tag[ob_tag] == center

    # Rigid member→core links: columns to OC, beams to OB.
    i = mm.nodes[spec.bottom_column_node].node_tag
    j = mm.nodes[spec.right_beam_node].node_tag
    k = mm.nodes[spec.top_column_node].node_tag
    lnode = mm.nodes[spec.left_beam_node].node_tag
    assert ("beam", oc_tag, i) in rigid_calls
    assert ("beam", oc_tag, k) in rigid_calls
    assert ("beam", ob_tag, j) in rigid_calls
    assert ("beam", ob_tag, lnode) in rigid_calls

    # -mat [Elastic tie, Elastic tie, Pinching4] on -dir [1, 3, 5] (ux, uz, ry).
    i_mat = zl.index("-mat")
    i_dir = zl.index("-dir")
    mats = zl[i_mat + 1 : i_dir]
    dirs = zl[i_dir + 1 :]
    assert tuple(dirs) == (1, 3, 5)
    tag_to_call = {t: (n, a) for n, t, a in mat_calls}
    assert [tag_to_call[t][0] for t in mats] == ["Elastic", "Elastic", "Pinching4"]
    assert mats[0] == mats[1]
    assert tag_to_call[mats[0]][1] == (PR1_INTERFACE_SHEAR_E,)
    assert list(tag_to_call[mats[2]][1]) == pytest.approx(
        shear_panel_pinching4_args(PR1_JOINT_VOLUME), rel=1e-9
    )


def test_shear_panel_pushover_runs_to_a_plausible_peak():
    """The Level-2 joint builds and runs; the peak lands near the published 80.3 kN."""
    mm = _preprocessed_shear_panel()
    ops.wipe()
    try:
        peak = _run_pushover(mm)
    finally:
        ops.wipe()
    assert 70.0 < peak < 95.0
