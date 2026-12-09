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
def kent_park_confined(
    fc_unconf: float,
    ec_unconf: float,
    y: float,
    z: float,
    cov: float,
    ts_space: float,
    ts_length: float,
    ts_fy: float,
    ts_area: float,
) -> dict[str, float]:
    """Reproduce ``procMKPC.tcl`` (modified Kent--Park) confined-concrete points.

    Inputs are in mm / MPa (the empirical Kent--Park formulae run in psi/inch
    internally via ``Strfactor=145`` / ``Lenfactor=1/25.4``, exactly as the
    reference).  Returns the Concrete01 envelope values keyed by
    ``unconf_fcu``, ``unconf_ecu``, ``conf_fc``, ``conf_ec``, ``conf_fcu``,
    ``conf_ecu``.
    """
    strfactor = 145.0
    lenfactor = 1.0 / 25.4
    ec_unconf_ult = -0.004

    sec_wid = lenfactor * z
    sec_dep = lenfactor * y
    cover = lenfactor * cov
    u_fc = -strfactor * fc_unconf  # psi, positive
    u_e0 = -ec_unconf
    u_ecu = -ec_unconf_ult

    hoop_spc = lenfactor * ts_space
    hoop_lngth = lenfactor * ts_length
    hoop_fy = strfactor * ts_fy
    hoop_area = ts_area * lenfactor * lenfactor

    rho_s = (hoop_lngth * hoop_area) / ((sec_wid - 2 * cover) * (sec_dep - 2 * cover) * hoop_spc)
    b = sec_wid - 2 * cover
    temp = b / hoop_spc
    e50u = (3 + 0.002 * u_fc) / (u_fc - 1000)
    e50h = 3 * rho_s * temp**0.5 / 4
    zm = 0.5 * (u_fc - 1000) / (3 + 0.002 * u_fc)
    z_kp = 0.5 / (e50u + e50h - u_e0)
    k = 1 + rho_s * hoop_fy / u_fc

    unconf_fcu = -u_fc * (1 - zm * (u_ecu - u_e0)) / strfactor
    conf_ec = -k * u_e0
    conf_fc = -k * u_fc / strfactor
    conf_fcu = 0.2 * conf_fc
    conf_ecu = -(0.8 / z_kp - conf_ec)

    return {
        "unconf_fcu": unconf_fcu,
        "unconf_ecu": ec_unconf_ult,
        "conf_fc": conf_fc,
        "conf_ec": conf_ec,
        "conf_fcu": conf_fcu,
        "conf_ecu": conf_ecu,
    }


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
    """
    build_frame(ops, joint_type)
    ops.fix(1, 1, 1, 0)  # pinned column base
    ops.fix(3, 0, 1, 0)  # beam tip rollers
    ops.fix(8, 0, 1, 0)
    _apply_gravity(ops)
    _setup_lateral(ops)
    ops.integrator("DisplacementControl", 10, 1, dstep)

    drifts = []
    shears = []
    for _ in range(int(dmax / dstep) + 1):
        if ops.analyze(1) != 0:
            break
        drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
        shears.append(abs(_base_shear(ops)) / 1000.0)
    peak = max(shears) if shears else 0.0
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
    build_frame(ops, joint_type)
    ops.fix(1, 1, 1, 0)
    ops.fix(3, 0, 1, 0)
    ops.fix(8, 0, 1, 0)
    _apply_gravity(ops)
    _setup_lateral(ops)

    drifts = []
    shears = []

    def take_step(direction):
        step = dstep
        while True:
            ops.integrator("DisplacementControl", 10, 1, direction * step)
            if ops.analyze(1) == 0:
                drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
                shears.append(_base_shear(ops) / 1000.0)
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
                        f"run_cyclic stalled: cannot reach target {target} mm at "
                        f"amplitude {amp} mm (take_step exhausted the step-halving fallback)"
                    )
                used += 1
                if used > budget:
                    raise RuntimeError(
                        f"run_cyclic stalled: exceeded the {budget}-step budget "
                        f"reaching target {target} mm at amplitude {amp} mm"
                    )

    peak = max(abs(v) for v in shears) if shears else 0.0
    return drifts, shears, peak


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
# 3D planar smoke test — native beamColumnJoint → BeamColumnJoint3d
# ═══════════════════════════════════════════════════════════════


def build_frame_3d(ops) -> FrameModel:
    """Build the PR1 cruciform as a planar 3D model (``ndm=3``, ``ndf=6``).

    Identical geometry to :func:`build_frame`, but every node carries ``z = 0``,
    the geometric transforms use the out-of-plane ``vecxz = (0, 0, 1)``, and the
    joint is the *native* ``beamColumnJoint`` element, which dispatches to
    ``BeamColumnJoint3d`` in the 3D domain.  The out-of-plane DOFs (``uz``,
    ``rx``, ``ry``) are restrained by :func:`_fix_planar_3d` before analysis —
    this is the toolkit's "planar 3D model" pattern (`.clinerules` §3.11).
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

    joint = build_native_joint(ops, 2, 6, 9, 5)

    return FrameModel(
        joint_type="native",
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


def pushover_backbone_3d(ops, dmax: float = 100.0, dstep: float = 0.5):
    """Build the planar 3D frame and run a monotonic lateral pushover.

    Returns ``(drifts, base_shears_kN, peak_kN)`` exactly like
    :func:`pushover_backbone`, for the native ``BeamColumnJoint3d`` joint.
    """
    build_frame_3d(ops)
    _fix_planar_3d(ops)

    # ── Gravity (held) ──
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

    # ── Lateral displacement-controlled push ──
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(10, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.test("NormDispIncr", 1.0e-5, 200)
    ops.algorithm("Newton")
    ops.analysis("Static")
    ops.integrator("DisplacementControl", 10, 1, dstep)

    drifts = []
    shears = []
    for _ in range(int(dmax / dstep) + 1):
        if ops.analyze(1) != 0:
            break
        drifts.append(ops.nodeDisp(10, 1) / BASE_SHEAR_H_COL)
        shears.append(abs(_base_shear_3d(ops)) / 1000.0)
    peak = max(shears) if shears else 0.0
    return drifts, shears, peak
