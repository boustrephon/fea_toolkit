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
"""

from __future__ import annotations

import json
from pathlib import Path

import openseespy.opensees as ops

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

# Joint rotational-spring initial stiffness (N.m/rad).
JOINT_K = 1.0e10

#: The ``Joint3D`` spring (index into ``eleResponse(tag, "force")``) driven by
#: a +X lateral push: the x′z′ plane bends about y′ (index 1).
_DIRECTION_SPRING_INDEX = 1


# ═══════════════════════════════════════════════════════════════
# Specimens (JCC 2018 Tables 1–2, §"Behaviour of control specimens")
# ═══════════════════════════════════════════════════════════════

SPECIMENS: dict[str, dict] = {
    "c1": {"label": "C1", "fc_mpa": 23.4, "fmax_kn": 63.1},
    "c_ec8": {"label": "C-EC8", "fc_mpa": 32.7, "fmax_kn": 123.9},
}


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
    "build_joint",
    "manifest_path",
    "pushover",
    "t_section_props",
    "write_manifest",
]
