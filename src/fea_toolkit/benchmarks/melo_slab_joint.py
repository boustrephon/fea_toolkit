"""Melo / Pohoryles full-scale interior RC joint with slab and transverse beams.

The **C1 / C-EC8** follow-on to the C-noSLT benchmark: it exercises the two ±Y
(transverse-beam) faces that C-noSLT leaves empty, and models the slab as a
T-beam effective flange on the main ±X beams.  Both specimens fail in the
*members* (column hinging for C1, beam hinging for C-EC8), so this benchmark
validates the six-face ``Joint3D`` topology — and, in a later increment, the
member-flexure strength — rather than the joint shear strength again.

Geometry and reinforcement from Pohoryles et al. 2018 (*J. Compos. Constr.*
22:04018027), Tables 1–2 and §"Behaviour of control specimens": slab 1.95 m ×
150 mm; transverse beams 825 mm long × 450×300 mm (same as the main beams);
main beams 450×300 mm, 2.05 m half-span; columns 300×300 mm, 1.50 m
half-storey.  Peak lateral forces: C1 ``Fmax = 63.1 kN`` (column hinging),
C-EC8 ``Fmax = 123.9 kN`` (beam hinging).

Units: SI (m, N, Pa).  A benchmark generator under direct construction (the
``.clinerules`` §4.6 exception); the element requires the ``OPS_Joint3D``
no-damage binding fix (upstream OpenSees/OpenSees PR #1882), so the build
tests are gated on ``_joint3d_binding_works()`` and *xfail* on a stock wheel.

The nonlinear fibre-section pushover (``pushover_peak``) builds but does not
converge on the lateral step: the ``Joint3D`` rigid links + fibre-section
members make the lateral tangent near-singular (§3.13), so the member-flexure
``Fmax`` match (C1 = 63.1 kN, C-EC8 = 123.9 kN) is pending a section-level
moment-capacity check.  The elastic ``Joint3D`` model *does* run cyclically
(``cyclic``): an ``sp`` + ``Path`` prescribed-displacement ladder at the column
top, recovered through the ±X beam-tip couple as the base shear — plain Newton
diverges at the EPP spring's reversal corner, so ``cyclic`` uses ``KrylovNewton``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import openseespy.opensees as ops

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

# ═══════════════════════════════════════════════════════════════
# Output paths
# ═══════════════════════════════════════════════════════════════

_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "melo_slab_joint"


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "melo_slab_joint_metrics.json"


# ═══════════════════════════════════════════════════════════════
# Geometry (JCC 2018 §"Specimen details") — SI (m)
# ═══════════════════════════════════════════════════════════════

COL_DEPTH = 0.30  # column in-plane depth (X), 300 mm
COL_WIDTH = 0.30  # column out-of-plane width (Y), 300 mm
BEAM_DEPTH = 0.45  # beam depth (Z), 450 mm
BEAM_WIDTH = 0.30  # beam web width (Y), 300 mm
SLAB_DEPTH = 0.150  # slab thickness, 150 mm
SLAB_WIDTH = 1.95  # slab total width (Y), 1.95 m
TRANS_BEAM_LENGTH = 0.825  # transverse beam length (Y), 825 mm
COLUMN_HALF_HEIGHT = 1.50  # half-storey above/below the joint (m)
BEAM_HALF_SPAN = 2.05  # joint centre to beam-tip roller (m), 2.05 m
JOINT_VOLUME = COL_DEPTH * BEAM_DEPTH * COL_WIDTH  # m^3 (0.0405)

# Member elastic stand-ins (the joint is the only nonlinear element, so the
# members never govern the comparison in this first increment).
E_MEMBER = 3.0e10  # Pa
G_MEMBER = 1.2e10  # Pa

#: SI unit system the specimen is built in (N, m, Pa).
UNITS: dict[str, str] = {"F": "N", "L": "m", "T": "C"}

# Joint rotational-spring initial stiffness (N.m/rad).
JOINT_K = 1.0e10

#: The ``Joint3D`` spring (index into ``eleResponse(tag, "force")``) driven by
#: a +X lateral push: the x′z′ plane bends about y′ (index 1).
_DIRECTION_SPRING_INDEX = 1


# ═══════════════════════════════════════════════════════════════
# Specimens (JCC 2018 Tables 1–2, §"Behaviour of control specimens")
# ═══════════════════════════════════════════════════════════════

SPECIMENS: dict[str, dict] = {
    "c1": {
        "label": "C1",
        "fc_mpa": 23.4,
        "fmax_kn": 63.1,
        "beam_dbl_m": 12e-3,
        "beam_top_n": 4,
        "beam_bot_n": 3,
        "beam_fy_pa": 450e6,
        "beam_ts_d_m": 8e-3,
        "beam_ts_space_m": 0.200,
        "beam_ts_fy_pa": 540e6,
        "col_dbl_m": 12e-3,
        "col_n": 8,
        "col_fy_pa": 450e6,
        "col_ts_d_m": 6e-3,
        "col_ts_space_m": 0.150,
        "col_ts_fy_pa": 538e6,
    },
    "c_ec8": {
        "label": "C-EC8",
        "fc_mpa": 32.7,
        "fmax_kn": 123.9,
        "beam_dbl_m": 16e-3,
        "beam_top_n": 2,
        "beam_bot_n": 2,
        "beam_fy_pa": 585e6,
        "beam_ts_d_m": 6e-3,
        "beam_ts_space_m": 0.100,
        "beam_ts_fy_pa": 538e6,
        "col_dbl_m": 25e-3,
        "col_n": 8,
        "col_fy_pa": 595e6,
        "col_ts_d_m": 8e-3,
        "col_ts_space_m": 0.080,
        "col_ts_fy_pa": 540e6,
    },
}

#: Clear cover to the longitudinal bar centreline (m) — a documented assumption
#: (the JCC 2018 Fig. 1 detailing is not machine-readable; 30 mm is a typical
#: value for these members, and it is a sensitivity for the Fmax match).
_COVER = 0.030

#: Column axial load N1 (N) — JCC 2018 §"Test set-up" (425 kN; the additional
#: N2 = 25 kN inferior-column gravity term is already carried by the MethodsX
#: equilibrium in the C-noSLT benchmark).
AXIAL_N = 425e3


# ═══════════════════════════════════════════════════════════════
# Section helpers (OpenSees-free, unit-testable)
# ═══════════════════════════════════════════════════════════════


def t_section_props(b_eff: float) -> tuple[float, float, float]:
    """Return ``(A, Iz, Iy)`` of the T-beam section (web 0.30×0.45 + flange).

    The flange is the slab, ``b_eff`` wide × 150 mm deep, sitting on top of the
    rectangular web (300×450 mm).  OpenSees ``section("Elastic", …)`` takes
    ``(A, Iz, Iy)``: ``Iy`` is bending about the horizontal local y (the strong
    axis, in the X–Z loading plane) and ``Iz`` about the vertical local z (the
    weak, out-of-plane axis).

    Args:
        b_eff: Effective flange width (m).  The full slab width (1.95 m) is the
            monolithic upper bound; the EC2/EC8 §5.3.2.1 limit (~0.88 m) is the
            lower bound.  Documented sensitivity for the Fmax match.
    """
    bw, hw = BEAM_WIDTH, BEAM_DEPTH
    tf = SLAB_DEPTH
    a_w = bw * hw  # web area
    a_f = b_eff * tf  # flange area
    area = a_w + a_f
    # Centroid measured from the web bottom (z = 0).
    z_w = hw / 2.0
    z_f = hw + tf / 2.0
    zbar = (a_w * z_w + a_f * z_f) / area
    # Strong-axis inertia (bending about local y, vertical-plane bending).
    iy = (bw * hw**3 / 12.0 + a_w * (z_w - zbar) ** 2) + (
        b_eff * tf**3 / 12.0 + a_f * (z_f - zbar) ** 2
    )
    # Weak-axis inertia (bending about local z, out-of-plane).
    iz = hw * bw**3 / 12.0 + tf * b_eff**3 / 12.0
    return area, iz, iy


#: Lateral-force lever arm (m) from a member's joint-face moment capacity to the
#: applied lateral force.  Joint equilibrium gives M_member = V·L with
#: L = COLUMN_HALF_HEIGHT − BEAM_DEPTH/2 = 1.275 m (each column/beam carries half
#: the joint's total moment V·(H_col − h_b); validated in the C-noSLT benchmark's
#: base-shear convention, V = M_joint/(H_col − h_b) with M_joint = 2·M_member).
_LEVER_M = COLUMN_HALF_HEIGHT - BEAM_DEPTH / 2.0

#: Beam-face lever (m) for the beam-hinging check, distinct from the column's
#: :data:`_LEVER_M`.  The beam moment is recovered from the ±X beam-tip roller
#: couple (the benchmark's :func:`_base_shear` convention): each roller reaction
#: is ``M_beam / (BEAM_HALF_SPAN − COL_DEPTH/2)`` (the clear span from the beam
#: face to the roller), so ``V = 2·M_beam/(BEAM_HALF_SPAN − COL_DEPTH/2) ·
#: BEAM_HALF_SPAN / (2·COLUMN_HALF_HEIGHT)`` — a lever of ~1.390 m.
_BEAM_LEVER_M = (BEAM_HALF_SPAN - COL_DEPTH / 2.0) * COLUMN_HALF_HEIGHT / BEAM_HALF_SPAN

# Equivalent-stress-block constants (ACI-style, mean values — no safety factors,
# since the comparison is against the experimental peak, not a design capacity).
_ALPHA1 = 0.85
_BETA1 = 0.8
_ECU = 0.0035  # ultimate concrete compressive strain


def _rect_moment_capacity_nm(
    b: float,
    h: float,
    bars: list[tuple[float, float]],
    fc_pa: float,
    fy_pa: float,
    n_ax_n: float,
) -> float:
    """Mean moment capacity (N·m) of a rectangular section at axial load ``n_ax_n``.

    A single neutral-axis **sweep** (bisection over the compression-zone depth
    ``c``) — the quick equivalent-stress-block path, in place of a full N-M-M
    surface.  Concrete is ``α1·fc`` over ``β1·c``; reinforcement is
    elasto-plastic at ``fy``.

    Args:
        b: Section width (m).
        h: Section depth (m), compression face at ``y=0``.
        bars: ``(area_m², y_m)`` point-areas, ``y`` from the compression face.
        fc_pa: Concrete strength (Pa).
        fy_pa: Reinforcement yield (Pa).
        n_ax_n: Axial force (N), compression positive.

    Returns:
        The moment capacity (N·m) about the section centroid.
    """
    es = _ES_STEEL

    def axial(c: float) -> float:
        a = min(_BETA1 * c, h)
        conc = _ALPHA1 * fc_pa * b * a
        steel = 0.0
        for area, y in bars:
            e = _ECU * (c - y) / c
            steel += area * max(-fy_pa, min(fy_pa, es * e))
        return conc + steel

    # Bisect c in (0, 4h) to satisfy axial equilibrium.
    lo, hi = 0.0, 4.0 * h
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if axial(mid) > n_ax_n:
            hi = mid
        else:
            lo = mid
    c = 0.5 * (lo + hi)

    # Moment about the centroid (h/2), compression positive.
    a = min(_BETA1 * c, h)
    m = _ALPHA1 * fc_pa * b * a * (h / 2.0 - a / 2.0)
    for area, y in bars:
        e = _ECU * (c - y) / c
        m += area * max(-fy_pa, min(fy_pa, es * e)) * (h / 2.0 - y)
    return abs(m)


def _column_bars(sp: dict) -> list[tuple[float, float]]:
    """Column 8-bar layout (3+2+3): ``(area, y_from_compression_face)``."""
    area = _bar_area(sp["col_dbl_m"])
    d = COL_DEPTH  # 0.30 m, square
    return [
        (area, _COVER),  # 3 top bars (compression face)
        (area, _COVER),
        (area, _COVER),
        (area, d / 2.0),  # 2 middle bars
        (area, d / 2.0),
        (area, d - _COVER),  # 3 bottom bars (tension face)
        (area, d - _COVER),
        (area, d - _COVER),
    ]


def _beam_bars(sp: dict) -> list[tuple[float, float]]:
    """Beam bars (top compression + bottom tension): ``(area, y)`` for the T-beam.

    The T-beam is treated as a rectangle of width ``b_eff`` and total depth
    ``BEAM_DEPTH + SLAB_DEPTH`` (the neutral axis is within the 150 mm flange for
    these lightly-reinforced beams, so the rectangular approximation is exact).
    ``y`` is measured from the compression face (the slab top, ``y = 0``): the
    beam's top bars sit ``_COVER`` below the web top — ``SLAB_DEPTH`` below the
    slab top — matching the fiber model's measurement from the slab top.  The
    slab *reinforcement* is not tabulated in Table 1, so it is omitted.
    """
    area = _bar_area(sp["beam_dbl_m"])
    h = BEAM_DEPTH + SLAB_DEPTH  # 0.60 m
    top = [(area, SLAB_DEPTH + _COVER) for _ in range(sp["beam_top_n"])]
    bot = [(area, h - _COVER) for _ in range(sp["beam_bot_n"])]
    return top + bot


def column_fmax_kn(sp: dict) -> float:
    """C1 column-hinging ``Fmax`` (kN): column moment capacity at N1 ÷ lever.

    The column's moment capacity is the P-M point at the 425 kN axial load
    (the pre-stress ``N1``), converted to a lateral force by the lever arm
    ``_LEVER_M`` (joint equilibrium, validated in the C-noSLT benchmark).
    """
    fc = sp["fc_mpa"] * 1e6
    m_col = _rect_moment_capacity_nm(
        COL_DEPTH, COL_DEPTH, _column_bars(sp), fc, sp["col_fy_pa"], AXIAL_N
    )
    return m_col / _LEVER_M / 1000.0


def beam_fmax_kn(sp: dict, *, b_eff: float = SLAB_WIDTH) -> float:
    """C-EC8 beam-hinging ``Fmax`` (kN): T-beam moment capacity ÷ lever.

    The T-beam is treated as a rectangle of width ``b_eff`` and total depth
    ``BEAM_DEPTH + SLAB_DEPTH`` (neutral axis within the flange); the slab
    reinforcement is not tabulated in Table 1, so the result is a lower bound.
    """
    fc = sp["fc_mpa"] * 1e6
    h = BEAM_DEPTH + SLAB_DEPTH
    m_beam = _rect_moment_capacity_nm(b_eff, h, _beam_bars(sp), fc, sp["beam_fy_pa"], 0.0)
    return m_beam / _BEAM_LEVER_M / 1000.0


def section_fmax_kn(sp: dict, *, b_eff: float = SLAB_WIDTH) -> float:
    """Member-flexure ``Fmax`` (kN) for a specimen — column (C1) or beam (C-EC8).

    C1 fails by column hinging, C-EC8 by beam hinging, so the governing member
    differs; both convert to a lateral force through ``_LEVER_M``.
    """
    if sp["label"] == "C1":
        return column_fmax_kn(sp)
    return beam_fmax_kn(sp, b_eff=b_eff)


def section_manifest_path() -> Path:
    """Return the committed section-level metrics-manifest path."""
    return _ASSETS / "melo_slab_joint_section_metrics.json"


def write_section_manifest(*, b_eff: float = SLAB_WIDTH) -> dict:
    """Compute and write the section-level ``Fmax`` manifest (pure Python, no OpenSees).

    For each specimen, sweeps the governing member's neutral axis (column P-M at
    ``N1`` for C1, T-beam flexure for C-EC8) and compares the resulting lateral
    force to the experimental peak.  This is the committed metrics manifest
    consumed by ``papers/melo_slab_joint.qmd`` — it does not require the
    ``Joint3D`` binding fix (unlike the build-and-run ``write_manifest``).

    Returns:
        The manifest dict.
    """
    manifest = {
        "lever_m": _LEVER_M,
        "cover_m": _COVER,
        "effective_flange_m": b_eff,
        "equivalent_stress_block": {"alpha1": _ALPHA1, "beta1": _BETA1, "ecu": _ECU},
        "axial_n": AXIAL_N,
        "specimens": {},
    }
    for key, sp in SPECIMENS.items():
        col = column_fmax_kn(sp)
        beam = beam_fmax_kn(sp, b_eff=b_eff)
        governing = "column" if col < beam else "beam"
        sec = col if governing == "column" else beam
        manifest["specimens"][key] = {
            "label": sp["label"],
            "fmax_exp_kn": sp["fmax_kn"],
            "column_fmax_kn": col,
            "beam_fmax_kn": beam,
            "section_fmax_kn": sec,
            "governing_member": governing,
            "ratio_to_experiment": sec / sp["fmax_kn"],
        }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    section_manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


# ═══════════════════════════════════════════════════════════════
# Model construction
# ═══════════════════════════════════════════════════════════════


def build_joint(
    ops,
    m_peak: float,
    *,
    b_eff: float = SLAB_WIDTH,
    element_tag: int = 100,
    center_node_tag: int = 1000,
) -> int:
    """Build the C1/C-EC8 six-face sub-assemblage with the ``Joint3D`` element.

    Two columns span ±Z, two T-beams span ±X, and two transverse beams span ±Y —
    all framing into the joint block, so all six faces are active (C-noSLT left
    the ±Y faces empty).  The slab is the T-beam flange (``b_eff``).  The three
    rotational springs are elastic-perfectly-plastic (``Steel01``), each
    yielding at *m_peak*.  The column base is pinned, the beam tips rollered,
    and the transverse-beam tips are free (matching the reported rig); the
    column top is pushed laterally.

    Args:
        ops: the OpenSeesPy module (``openseespy.opensees``).
        m_peak: Peak shear-equivalent moment (N.m) seeded on each spring.
        b_eff: Effective flange width (m) for the T-beam section.
        element_tag: Tag for the ``Joint3D`` element.
        center_node_tag: Tag for the auto-generated centre node (must not
            already exist in the domain).

    Returns:
        The ``Joint3D`` element tag.
    """
    ops.model("basic", "-ndm", 3, "-ndf", 6)

    # ── Member materials + elastic sections ──
    ops.uniaxialMaterial("Elastic", 10, E_MEMBER)
    # Column 0.30 × 0.30 m (A = 0.09, I = 0.3⁴/12); square, so axes are moot.
    ops.section("Elastic", 1, E_MEMBER, 0.09, 6.75e-4, 6.75e-4, G_MEMBER, 1.35e-3)
    # T-beam (web + slab flange); strong axis about the horizontal local y.
    area, iz, iy = t_section_props(b_eff)
    ops.section("Elastic", 2, E_MEMBER, area, iz, iy, G_MEMBER, 2.0e-3)
    # Transverse beam 0.45 deep × 0.30 wide (rectangular, same as C-noSLT beam).
    ops.section("Elastic", 3, E_MEMBER, 0.135, 1.0125e-3, 2.278e-3, G_MEMBER, 2.0e-3)
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)  # beams + transverse beams (vecxz vertical)
    ops.geomTransf("Linear", 2, 1.0, 0.0, 0.0)  # columns (vecxz horizontal X)

    # ── Joint rotational springs (moment-rotation, EPP) ──
    for tag in (20, 21, 22):
        ops.uniaxialMaterial("Steel01", tag, m_peak, JOINT_K, 0.0)

    # ── Joint face nodes + member far ends ──
    hx = COL_DEPTH / 2.0  # beam face offset (X)
    hy = COL_WIDTH / 2.0  # transverse-beam face offset (Y)
    hz = BEAM_DEPTH / 2.0  # column face offset (Z)
    ops.node(1, -hx, 0.0, 0.0)  # −x′ beam face
    ops.node(2, hx, 0.0, 0.0)  # +x′ beam face
    ops.node(3, 0.0, -hy, 0.0)  # −y′ transverse-beam face
    ops.node(4, 0.0, hy, 0.0)  # +y′ transverse-beam face
    ops.node(5, 0.0, 0.0, -hz)  # −z′ column face
    ops.node(6, 0.0, 0.0, hz)  # +z′ column face
    lb = BEAM_HALF_SPAN
    lc = COLUMN_HALF_HEIGHT
    lt = TRANS_BEAM_LENGTH
    ops.node(7, -lb, 0.0, 0.0)  # −x′ beam tip (roller)
    ops.node(8, lb, 0.0, 0.0)  # +x′ beam tip (roller)
    ops.node(9, 0.0, -hy - lt, 0.0)  # −y′ transverse-beam tip (free)
    ops.node(10, 0.0, hy + lt, 0.0)  # +y′ transverse-beam tip (free)
    ops.node(11, 0.0, 0.0, -lc)  # column base (pinned)
    ops.node(12, 0.0, 0.0, lc)  # column top (lateral load)

    # ── Members (elastic) framing into all six faces ──
    ops.element("elasticBeamColumn", 1, 1, 7, 2, 1)  # −x′ T-beam
    ops.element("elasticBeamColumn", 2, 2, 8, 2, 1)  # +x′ T-beam
    ops.element("elasticBeamColumn", 3, 3, 9, 3, 1)  # −y′ transverse beam
    ops.element("elasticBeamColumn", 4, 4, 10, 3, 1)  # +y′ transverse beam
    ops.element("elasticBeamColumn", 5, 5, 11, 1, 2)  # −z′ column
    ops.element("elasticBeamColumn", 6, 6, 12, 1, 2)  # +z′ column

    # ── The bidirectional joint element (all six faces active) ──
    ops.element("Joint3D", element_tag, 1, 2, 3, 4, 5, 6, center_node_tag, 20, 21, 22, 0)

    # ── Restraints (planar 3D: XZ in-plane, Y out-of-plane) ──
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

    Mirrors ``melo_joint.pushover``; the base shear is recovered from the ±X
    beam-tip roller couple (global overturning equilibrium), which the
    transverse beams do not participate in.

    Returns:
        ``(spring_moments, top_disp, base_shear)`` — the three spring moments
        ``[Mx, My, Mz]`` (N.m), the column-top displacement (m), and the base
        shear (N).
    """
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(12, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-8, 100)
    ops.algorithm("Newton")
    ops.integrator("DisplacementControl", 12, 1, dstep)
    ops.analysis("Static")
    ok = ops.analyze(n_steps)
    if ok != 0:
        raise RuntimeError("melo C1/C-EC8 six-face Joint3D pushover failed to converge")

    moments = list(ops.eleResponse(element_tag, "force"))
    disp = ops.nodeDisp(12, 1)
    base_shear = _base_shear(ops)
    return moments, disp, base_shear


def _base_shear(ops) -> float:
    """Base shear (N), signed, from the ±X beam-tip roller reactions.

    Same convention as ``melo_joint._base_shear``: the lateral load's overturning
    moment is balanced by the ±X beam-tip vertical-reaction couple over the
    one-sided lever arm ``L_beam``; the transverse beams do not participate.
    """
    r7 = ops.eleResponse(1, "force")[8]  # −x beam tip (node 7, j-node) vertical Vz
    r8 = ops.eleResponse(2, "force")[8]  # +x beam tip (node 8, j-node) vertical Vz
    l_beam = BEAM_HALF_SPAN
    h_col = 2.0 * COLUMN_HALF_HEIGHT
    return (r7 - r8) * l_beam / h_col


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling of the six-face sub-assemblage)
# ═══════════════════════════════════════════════════════════════


def build_model() -> SAPModelData:
    """Build the C1 six-face joint + slab sub-assemblage as a ``SAPModelData``.

    The *production* spelling of the same study :func:`build_joint` validates:
    two columns ±Z, two main beams ±X and two transverse beams ±Y, all framing
    into one joint block — the six faces C-noSLT leaves half-empty.  Wired to
    the bidirectional ``joint3d`` tier through a ``set_joint_model`` override,
    so a ``build_model → mesh`` recipe produces the six-face topology the GUI
    can open, render and analyse.  The builder describes the study; it imports
    no OpenSees and performs no analysis.

    The slab is the **T-beam effective flange** (``SLAB_WIDTH`` ×
    ``SLAB_DEPTH``): it is folded into the main beams' section in the
    section-level capacity check (:func:`section_fmax_kn` /
    :func:`t_section_props`), while the frame sections here carry the *web*
    (0.30 × 0.45 m) so the joint ``height`` — and therefore the column face
    positions — stays the beam depth.  The C1 specimen's reinforcement
    (``SPECIMENS["c1"]``) is the default; C-EC8 differs only in rebar and
    ``f′c`` (a later increment).

    Returns:
        The six-face joint as ``SAPModelData``, carrying one
        :class:`~fea_toolkit.model.sap_data.ModellingOverride` scoping the joint
        to the ``joint3d`` tier and a reference lateral load (``PUSH``, +X at the
        column top).
    """
    sp = SPECIMENS["c1"]

    # Concrete + rebar (SI: Pa); members are concrete so the joint is RC.
    materials = {
        "CONC": Material("CONC", "Concrete", Fc=sp["fc_mpa"] * 1e6, E_mod=E_MEMBER, G_mod=G_MEMBER),
        "REBAR": Material("REBAR", "Rebar", Fy=sp["beam_fy_pa"], E_mod=2.0e11),
    }
    # Column 0.30 × 0.30 m (8 Ø12 bars); main and transverse beams share the
    # 0.45 deep × 0.30 wide web section (the slab flange is the T-beam flange
    # captured by ``section_fmax_kn``, not the frame section).  The elastic
    # section properties (A, I33, I22, J) are derived from the rectangle so the
    # members have stiffness (the modal / pushover paths need a non-singular
    # stiffness matrix).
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
            cover=_COVER,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=sp["col_dbl_m"],
            bot_bar_dia=sp["col_dbl_m"],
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
            cover=_COVER,
            top_bars=sp["beam_top_n"],
            bot_bars=sp["beam_bot_n"],
            top_bar_dia=sp["beam_dbl_m"],
            bot_bar_dia=sp["beam_dbl_m"],
            rebar_material="REBAR",
        ),
    }

    # ── Nodes (the joint at the origin; members frame its far ends) ──
    hy = COL_WIDTH / 2.0  # transverse-beam face offset (Y), from the joint centre
    nodes = {
        "joint": Node("joint", 1, 0.0, 0.0, 0.0),
        "cbase": Node("cbase", 2, 0.0, 0.0, -COLUMN_HALF_HEIGHT),
        "ctop": Node("ctop", 3, 0.0, 0.0, COLUMN_HALF_HEIGHT),
        "bl": Node("bl", 4, -BEAM_HALF_SPAN, 0.0, 0.0),
        "br": Node("br", 5, BEAM_HALF_SPAN, 0.0, 0.0),
        "ty-": Node("ty-", 6, 0.0, -hy - TRANS_BEAM_LENGTH, 0.0),
        "ty+": Node("ty+", 7, 0.0, hy + TRANS_BEAM_LENGTH, 0.0),
    }

    # ── Frame elements (one member per side; the joint split re-points them) ──
    frame_elements = {
        "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="cbase", node_j="joint"),
        "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="joint", node_j="ctop"),
        "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="bl", node_j="joint"),
        "b2": FrameElement(elem_id="b2", elem_tag=4, node_i="joint", node_j="br"),
        "t1": FrameElement(elem_id="t1", elem_tag=5, node_i="ty-", node_j="joint"),
        "t2": FrameElement(elem_id="t2", elem_tag=6, node_i="joint", node_j="ty+"),
    }

    # ── Restraints (per the rig: the joint and column top out-of-plane fixed,
    #    the base pinned, the ±X beam tips on rollers, the ±Y transverse-beam
    #    tips free) ──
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
        frame_assignments={
            "c1": "COL",
            "c2": "COL",
            "b1": "BM",
            "b2": "BM",
            "t1": "BM",
            "t2": "BM",
        },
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
# Nonlinear member fibre sections (Kent–Park concrete + Steel02)
# ═══════════════════════════════════════════════════════════════

# Steel02 (Menegotto–Pinto) parameters — the standard OpenSees defaults, as
# used by ``lowes_altoontash_cruciform`` (R0=18.5, cR1=0.925, cR2=0.15).
_STEEL_B = 18.5  # R0
_STEEL_R0 = 0.925  # cR1
_STEEL_CR1 = 0.15  # cR2
_STEEL_CR2 = 0.0  # a1
_STEEL_A1 = 0.4  # a2
_STEEL_A2 = 0.0  # a3
_STEEL_A3 = 0.5  # a4
_STEEL_HARDENING = 0.01  # b
_ES_STEEL = 200e9  # steel modulus (Pa)
_EC_UNCONF = 0.002  # strain at unconfined peak
# Nominal torsional rigidity (N.m²) — torsion is fully restrained in the planar
# 3D model, so this never participates in the in-plane response.
_NOMINAL_GJ = 1.0e10


def _bar_area(dbl_m: float) -> float:
    """Cross-sectional area (m²) of a bar of diameter ``dbl_m``."""
    return math.pi / 4.0 * dbl_m**2


def _create_materials(ops, sp: dict) -> None:
    """Concrete01 (unconf/conf) + Steel02 materials for one specimen's members.

    Column and beam confinement are computed with the modified Kent–Park model
    (``kent_park_confined``, ``stress_to_psi`` for a Pa model).  Material tags
    mirror ``lowes_altoontash_cruciform``: Concrete01 40/50 (column unconf/conf),
    10/20 (beam unconf/conf); Steel02 60 (column bars), 30 (beam bars).
    """
    fc = -sp["fc_mpa"] * 1e6  # compression negative, Pa
    col = kent_park_confined(
        fc,
        -_EC_UNCONF,
        COL_DEPTH,
        COL_WIDTH,
        _COVER,
        sp["col_ts_space_m"],
        2.0 * (COL_DEPTH - 2.0 * _COVER) + 2.0 * (COL_WIDTH - 2.0 * _COVER),
        sp["col_ts_fy_pa"],
        _bar_area(sp["col_ts_d_m"]),
        stress_to_psi=145.0e-6,
    )
    bm = kent_park_confined(
        fc,
        -_EC_UNCONF,
        BEAM_DEPTH,
        BEAM_WIDTH,
        _COVER,
        sp["beam_ts_space_m"],
        2.0 * (BEAM_DEPTH - 2.0 * _COVER) + 2.0 * (BEAM_WIDTH - 2.0 * _COVER),
        sp["beam_ts_fy_pa"],
        _bar_area(sp["beam_ts_d_m"]),
        stress_to_psi=145.0e-6,
    )
    ops.uniaxialMaterial("Concrete01", 40, fc, -_EC_UNCONF, col["unconf_fcu"], col["unconf_ecu"])
    ops.uniaxialMaterial(
        "Concrete01", 50, col["conf_fc"], col["conf_ec"], col["conf_fcu"], col["conf_ecu"]
    )
    ops.uniaxialMaterial("Concrete01", 10, fc, -_EC_UNCONF, bm["unconf_fcu"], bm["unconf_ecu"])
    ops.uniaxialMaterial(
        "Concrete01", 20, bm["conf_fc"], bm["conf_ec"], bm["conf_fcu"], bm["conf_ecu"]
    )
    ops.uniaxialMaterial(
        "Steel02",
        60,
        sp["col_fy_pa"],
        _ES_STEEL,
        _STEEL_HARDENING,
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
        sp["beam_fy_pa"],
        _ES_STEEL,
        _STEEL_HARDENING,
        _STEEL_B,
        _STEEL_R0,
        _STEEL_CR1,
        _STEEL_CR2,
        _STEEL_A1,
        _STEEL_A2,
        _STEEL_A3,
    )


def _column_fiber_section(ops, sp: dict, tag: int = 1) -> None:
    """Fiber section ``tag``: square column (300×300) with 8 bars (3+2+3).

    ``y`` is the in-plane depth, ``z`` the out-of-plane width (both 0.30 m).
    """
    y = COL_DEPTH / 2.0
    z = COL_WIDTH / 2.0
    ops.section("Fiber", tag, "-GJ", _NOMINAL_GJ)
    # Confined core.
    ops.patch("rect", 50, 8, 8, _COVER - y, _COVER - z, y - _COVER, z - _COVER)
    # Unconfined cover (four strips).
    ops.patch("rect", 40, 2, 8, -y, _COVER - z, _COVER - y, z - _COVER)
    ops.patch("rect", 40, 2, 8, y - _COVER, _COVER - z, y, z - _COVER)
    ops.patch("rect", 40, 8, 2, -y, -z, y, _COVER - z)
    ops.patch("rect", 40, 8, 2, -y, z - _COVER, y, z)
    # 8 longitudinal bars: 3 on each in-plane face, 2 middle.
    as_col = _bar_area(sp["col_dbl_m"])
    ops.layer("straight", 60, 3, as_col, y - _COVER, _COVER - z, y - _COVER, z - _COVER)
    ops.layer("straight", 60, 2, as_col, 0.0, _COVER - z, 0.0, z - _COVER)
    ops.layer("straight", 60, 3, as_col, _COVER - y, _COVER - z, _COVER - y, z - _COVER)


def _tbeam_fiber_section(ops, sp: dict, b_eff: float, tag: int = 2) -> None:
    """Fiber section ``tag``: T-beam (web 300×450 + unconfined slab flange).

    The section uses **local z for depth** and **local y for width**, matching
    the beam's geometric transformation (``vecxz`` vertical → local z is global
    Z, the beam's depth axis; local y is the out-of-plane width axis).  The web
    spans ``±BEAM_DEPTH/2`` in z and ``±BEAM_WIDTH/2`` in y; the slab flange is
    an unconfined-concrete patch ``b_eff`` wide × 150 mm deep on top of the web
    (``+z``).  The slab *reinforcement* is not tabulated in Table 1, so it is
    omitted here — a documented under-estimate of the beam capacity (noted for
    the Fmax match).
    """
    yw = BEAM_WIDTH / 2.0  # half web width (local y)
    zw = BEAM_DEPTH / 2.0  # half web depth (local z)
    yf = b_eff / 2.0  # half flange width (local y)
    tf = SLAB_DEPTH
    ops.section("Fiber", tag, "-GJ", _NOMINAL_GJ)
    # Web confined core.
    ops.patch("rect", 20, 8, 8, _COVER - yw, _COVER - zw, yw - _COVER, zw - _COVER)
    # Web unconfined cover (four strips).
    ops.patch("rect", 10, 2, 8, -yw, _COVER - zw, _COVER - yw, zw - _COVER)
    ops.patch("rect", 10, 2, 8, yw - _COVER, _COVER - zw, yw, zw - _COVER)
    ops.patch("rect", 10, 8, 2, -yw, -zw, yw, _COVER - zw)
    ops.patch("rect", 10, 8, 2, -yw, zw - _COVER, yw, zw)
    # Slab flange (unconfined) on top of the web — spans the flange thickness
    # above the web top (``zw → zw + tf``) across the full width (``−yf → yf``).
    ops.patch("rect", 10, 8, 4, -yf, zw, yf, zw + tf)
    # Longitudinal bars: top (compression) near the web top (+z), bottom
    # (tension) near the web bottom (−z), spanning the web width.
    as_bm = _bar_area(sp["beam_dbl_m"])
    ops.layer(
        "straight", 30, sp["beam_top_n"], as_bm, _COVER - yw, zw - _COVER, yw - _COVER, zw - _COVER
    )
    ops.layer(
        "straight", 30, sp["beam_bot_n"], as_bm, _COVER - yw, _COVER - zw, yw - _COVER, _COVER - zw
    )


# ═══════════════════════════════════════════════════════════════
# Nonlinear build + pushover (member-flexure Fmax match)
# ═══════════════════════════════════════════════════════════════


def build_nonlinear_joint(
    ops,
    sp: dict,
    *,
    b_eff: float = SLAB_WIDTH,
    element_tag: int = 100,
    center_node_tag: int = 1000,
) -> int:
    """Six-face ``Joint3D`` with nonlinear fibre-section columns and T-beams.

    The governing members (columns ±Z, T-beams ±X) are ``dispBeamColumn``
    (displacement-based fibre sections — the force-based ``nonlinearBeamColumn``
    fails its section state determination here, §3.13); the transverse beams
    (±Y) stay elastic (they are short stubs that do not carry the lateral
    load).  The
    joint springs are stiff (``Steel01``, ``m_peak = 1e9`` N.m) so the members —
    not the joint — govern the peak lateral force, matching the observed C1 /
    C-EC8 failure modes.

    Returns:
        The ``Joint3D`` element tag.
    """
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    _create_materials(ops, sp)
    _column_fiber_section(ops, sp, tag=1)
    _tbeam_fiber_section(ops, sp, b_eff, tag=2)
    # Elastic transverse-beam section (450×300 rectangle; not load-bearing).
    ops.uniaxialMaterial("Elastic", 70, E_MEMBER)
    ops.section("Elastic", 3, E_MEMBER, 0.135, 1.0125e-3, 2.278e-3, G_MEMBER, 2.0e-3)
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)  # beams + transverse beams (vecxz vertical)
    ops.geomTransf("Linear", 2, 1.0, 0.0, 0.0)  # columns (vecxz horizontal X)
    # Beam integration (dispBeamColumn takes an integration tag, not npts).
    ops.beamIntegration("Lobatto", 1, 2, 5)  # T-beam section 2, 5 Lobatto points
    ops.beamIntegration("Lobatto", 2, 1, 5)  # column section 1, 5 Lobatto points

    # Joint rotational springs — stiff so the members govern.
    for tag in (80, 81, 82):
        ops.uniaxialMaterial("Steel01", tag, 1.0e9, JOINT_K, 0.0)

    # ── Joint face nodes + member far ends (identical to build_joint) ──
    hx = COL_DEPTH / 2.0
    hy = COL_WIDTH / 2.0
    hz = BEAM_DEPTH / 2.0
    ops.node(1, -hx, 0.0, 0.0)  # −x′ beam face
    ops.node(2, hx, 0.0, 0.0)  # +x′ beam face
    ops.node(3, 0.0, -hy, 0.0)  # −y′ transverse-beam face
    ops.node(4, 0.0, hy, 0.0)  # +y′ transverse-beam face
    ops.node(5, 0.0, 0.0, -hz)  # −z′ column face
    ops.node(6, 0.0, 0.0, hz)  # +z′ column face
    lb = BEAM_HALF_SPAN
    lc = COLUMN_HALF_HEIGHT
    lt = TRANS_BEAM_LENGTH
    ops.node(7, -lb, 0.0, 0.0)  # −x′ beam tip (roller)
    ops.node(8, lb, 0.0, 0.0)  # +x′ beam tip (roller)
    ops.node(9, 0.0, -hy - lt, 0.0)  # −y′ transverse-beam tip (free)
    ops.node(10, 0.0, hy + lt, 0.0)  # +y′ transverse-beam tip (free)
    ops.node(11, 0.0, 0.0, -lc)  # column base (pinned)
    ops.node(12, 0.0, 0.0, lc)  # column top (lateral load)

    # ── Members: displacement-based columns + T-beams, elastic transverse beams ──
    ops.element("dispBeamColumn", 1, 1, 7, 1, 1)  # −x′ T-beam (transf 1, int 1)
    ops.element("dispBeamColumn", 2, 2, 8, 1, 1)  # +x′ T-beam (transf 1, int 1)
    ops.element("elasticBeamColumn", 3, 3, 9, 3, 1)  # −y′ transverse beam
    ops.element("elasticBeamColumn", 4, 4, 10, 3, 1)  # +y′ transverse beam
    ops.element("dispBeamColumn", 5, 5, 11, 2, 2)  # −z′ column (transf 2, int 2)
    ops.element("dispBeamColumn", 6, 6, 12, 2, 2)  # +z′ column (transf 2, int 2)

    ops.element("Joint3D", element_tag, 1, 2, 3, 4, 5, 6, center_node_tag, 80, 81, 82, 0)

    # ── Restraints (planar 3D: XZ in-plane, Y out-of-plane) ──
    for tag in (1, 2, 3, 4, 5, 6, 12):
        ops.fix(tag, 0, 1, 0, 1, 0, 1)  # uy, rx, rz fixed (out-of-plane)
    ops.fix(11, 1, 1, 1, 1, 0, 1)  # column base pinned (ux, uz fixed, ry free)
    for tip in (7, 8):
        ops.fix(tip, 0, 1, 1, 1, 0, 1)  # beam-tip rollers (uz fixed, ux free)

    return element_tag


def _apply_axial(ops) -> None:
    """Apply and hold the column axial load N1 (425 kN) at the column top."""
    ops.timeSeries("Linear", 2)
    ops.pattern("Plain", 2, 2)
    ops.load(12, 0.0, 0.0, -AXIAL_N, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1.0e3, 200)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 0.1)
    ops.analysis("Static")
    if ops.analyze(10) != 0:
        raise RuntimeError("axial-load analysis failed to converge")
    ops.loadConst("-time", 0.0)


def _base_shear_reactions(ops) -> float:
    """Base shear (N) from the ±X beam-tip vertical *reactions* (``nodeReaction``).

    ``nodeReaction`` works for both elastic and ``nonlinearBeamColumn`` members
    (the element-force vector format differs between the two), so this is used
    for the nonlinear model in place of ``_base_shear``.
    """
    ops.reactions()  # refresh reactions to the current converged state
    r7 = ops.nodeReaction(7)[2]  # −x beam tip vertical reaction (Fz)
    r8 = ops.nodeReaction(8)[2]  # +x beam tip vertical reaction (Fz)
    return (r7 - r8) * BEAM_HALF_SPAN / (2.0 * COLUMN_HALF_HEIGHT)


def pushover_peak(
    ops,
    sp: dict,
    *,
    b_eff: float = SLAB_WIDTH,
    n_steps: int = 200,
    dstep: float = 0.0005,
) -> float:
    """Nonlinear pushover to the member-flexure peak; return the peak base shear (kN).

    Builds the nonlinear six-face model, holds the axial load, and pushes the
    column top +X in displacement control (small steps, relative force
    tolerance), tracking the peak base shear.

    Raises:
        RuntimeError: If a lateral step fails to converge — the documented
            nonlinear convergence limitation is surfaced, never presented as a
            completed peak.
    """
    build_nonlinear_joint(ops, sp, b_eff=b_eff)
    _apply_axial(ops)

    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(12, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ops.test("NormDispIncr", 1.0e-4, 200)
    ops.algorithm("Newton")
    ops.integrator("DisplacementControl", 12, 1, dstep)
    ops.analysis("Static")

    peak = 0.0
    for step in range(n_steps):
        if ops.analyze(1) != 0:
            raise RuntimeError(
                f"pushover_peak ({sp['label']}) stalled at lateral step {step + 1}: "
                f"last converged displacement = {ops.nodeDisp(12, 1)}"
            )
        peak = max(peak, abs(_base_shear_reactions(ops)) / 1000.0)
    return peak


def cyclic(
    ops,
    m_peak: float,
    *,
    b_eff: float = SLAB_WIDTH,
    curve: tuple[tuple[float, int], ...] = ((0.005, 10), (-0.005, 20), (0.010, 20)),
) -> tuple[list[float], list[float]]:
    """Cyclic lateral push of the column top; return ``(disp, base_shear)``.

    Prescribes the column-top X displacement through an ``sp`` + ``Path``
    series — the prescribed-displacement mechanism, which avoids the
    ``DisplacementControl`` re-creation unload hazard — and measures the ±X
    beam-tip roller couple as the base shear (via :func:`_base_shear`).  The
    ``Joint3D`` rotational springs are elastic-perfectly-plastic, so the
    history is the seed→yield→reverse hysteresis loop.

    Args:
        ops: the OpenSeesPy module.
        m_peak: Peak shear-equivalent moment (N.m) seeded on each spring.
        b_eff: Effective flange width (m).
        curve: ``((target, n_steps), ...)`` displacement ladder (m).

    Returns:
        ``(control_disp, base_shear)`` — per-step histories (m) and (N).

    Raises:
        RuntimeError: If a step fails to converge — a stalled run never returns
            a partial history as a completed result.
    """
    build_joint(ops, m_peak, b_eff=b_eff)

    # Expand the (target, n_steps) ladder to a Path series.
    times: list[float] = [0.0]
    values: list[float] = [0.0]
    current = 0.0
    for target, n in curve:
        for i in range(1, int(n) + 1):
            frac = i / max(int(n), 1)
            times.append(float(len(times)))
            values.append(current + (float(target) - current) * frac)
        current = float(target)

    ops.timeSeries("Path", 1, "-time", *times, "-values", *values)
    ops.pattern("Plain", 1, 1)
    ops.sp(12, 1, 1.0, 1)

    ops.constraints("Transformation")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    # A force-based convergence test: the SP constraint pins the control DOF
    # exactly, so the meaningful residual is the out-of-balance force, not the
    # displacement increment (which the EPP spring's zero post-yield tangent
    # makes near-singular at reversal — the same tangent the monotonic
    # NormDispIncr pushover sidesteps only by not reversing).
    ops.test("NormUnbalance", 1.0e3, 200)
    # KrylovNewton — plain Newton diverges at the EPP spring's reversal corner
    # (its zero post-yield tangent makes the elastic/plastic branch ambiguous);
    # the Krylov accelerator damps that corner and converges the full ladder.
    ops.algorithm("KrylovNewton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")

    disp: list[float] = []
    shear: list[float] = []
    for step in range(len(times) - 1):
        if ops.analyze(1) != 0:
            raise RuntimeError(
                f"cyclic stalled at step {step + 1}: "
                f"last converged displacement = {disp[-1] if disp else 0.0}"
            )
        disp.append(float(ops.nodeDisp(12, 1)))
        shear.append(_base_shear(ops))
    return disp, shear


# ═══════════════════════════════════════════════════════════════
# Manifest
# ═══════════════════════════════════════════════════════════════


def write_manifest(
    *,
    b_eff: float = SLAB_WIDTH,
    n_steps: int = 60,
    dstep: float = 0.002,
) -> dict:
    """Run the lateral pushover and write the JSON metrics manifest.

    Seeds each spring with the same peak moment (element-mechanics round-trip
    for the six-face topology) and pushes +X.  Consumed by
    ``papers/melo_slab_joint.qmd`` (rendered without OpenSees); this module is
    the only place the analyses run.

    Returns:
        The manifest dict.
    """
    m_peak = 146900.0  # reuse the C-noSLT experimental peak (a placeholder seed)
    ops.wipe()
    build_joint(ops, m_peak, b_eff=b_eff)
    moments, disp, base_shear = pushover(ops, n_steps=n_steps, dstep=dstep)
    idx = _DIRECTION_SPRING_INDEX
    manifest = {
        "specimens": {k: dict(v) for k, v in SPECIMENS.items()},
        "effective_flange_m": b_eff,
        "seed_moment_nm": m_peak,
        "recovered_spring_moment_nm": moments[idx],
        "top_disp_m": disp,
        "base_shear_kn": abs(base_shear) / 1000.0,
    }
    ops.wipe()
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


__all__ = [
    "AXIAL_N",
    "BEAM_DEPTH",
    "BEAM_HALF_SPAN",
    "BEAM_WIDTH",
    "COLUMN_HALF_HEIGHT",
    "COL_DEPTH",
    "COL_WIDTH",
    "JOINT_VOLUME",
    "SLAB_DEPTH",
    "SLAB_WIDTH",
    "SPECIMENS",
    "TRANS_BEAM_LENGTH",
    "beam_fmax_kn",
    "build_joint",
    "build_model",
    "build_nonlinear_joint",
    "column_fmax_kn",
    "manifest_path",
    "pushover",
    "pushover_peak",
    "section_fmax_kn",
    "section_manifest_path",
    "t_section_props",
    "write_manifest",
    "write_section_manifest",
]
