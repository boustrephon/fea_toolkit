"""Kim–LaFave–Song joint shear strength benchmark for the bidirectional ``Joint3D`` element.

The Altoontash–Deierlein ``Joint3D`` element is the *bidirectional* RC
beam-column joint: six external member-end nodes (the faces of the joint block),
one auto-generated centre node, and three rotational springs (x′, y′, z′) that
carry the joint block's three shear-deformation modes.  This benchmark validates
the element against the **Kim–LaFave–Song (KLS)** peak joint shear strength
(``capacity/kim_lafave_song.py``): it builds an isolated 3D interior joint
sub-assemblage (two columns, four orthogonal beams), seeds the three rotational
springs from the KLS peak (``τ_max · V_joint``, the element's documented
shear-equivalent-moment convention), pushes it monotonically in the two
orthogonal lateral directions, and recovers the peak spring moment.

The comparison closes against the **published KLS regression formula**
(``τ_max = 0.483 · BI^0.3 · f′c^0.75``) first.  The digitised 341-joint database
scatter is *deferred* — the NSEL Report 020 Appendix A table omits the model
inputs (``BI``/``f′c``), so digitised points cannot be recomputed from the
formula — and the **experimental** anchor is the Melo/Pohoryles C-noSLT
benchmark (``benchmarks/melo_joint.py``), which derives the joint shear stress
from the measured lateral strength.

Units: SI (m, N, Pa).  The KLS capacity module authors in SI, so this benchmark
generator does too (the ``.clinerules`` §4.6 direct-construction exception —
a self-contained 3D hand-check, never the production workflow, §3.11).

The element requires the OpenSeesPy ``OPS_Joint3D`` no-damage binding (a
one-line ``== 12`` → ``== 0`` fix, upstream OpenSees/OpenSees PR #1882 pending); the test is gated on
``_joint3d_binding_works()`` so it *xfails* on a stock wheel.
"""

from __future__ import annotations

import json
from pathlib import Path

import openseespy.opensees as ops

from ..capacity.kim_lafave_song import (
    JOINT_TYPE_FACTORS,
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

_ASSETS = Path(__file__).resolve().parents[3] / "docs" / "assets" / "kim_lafave_song"


def manifest_path() -> Path:
    """Return the committed metrics-manifest path."""
    return _ASSETS / "kim_lafave_song_metrics.json"


# ═══════════════════════════════════════════════════════════════
# Canonical specimen (SI: m, N, Pa)
# ═══════════════════════════════════════════════════════════════

COL_DEPTH = 0.40  # column in-plane depth (X)
COL_WIDTH = 0.40  # column out-of-plane width (Y)
BEAM_DEPTH = 0.40  # beam depth (Z)
BEAM_WIDTH = 0.30  # beam out-of-plane width (Y)
JOINT_VOLUME = COL_DEPTH * BEAM_DEPTH * COL_WIDTH  # m^3 (0.064)

#: SI unit system the specimen is built in (N, m, Pa).
UNITS: dict[str, str] = {"F": "N", "L": "m", "T": "C"}

# Member elastic properties (a stiff elastic stand-in; the joint is the only
# nonlinear element, so the members never govern the comparison).
E_MEMBER = 3.0e10  # Pa
G_MEMBER = 1.2e10  # Pa
MEMBER_LENGTH = 2.0  # m (beam half-span / column half-height to the far end)

# Joint rotational-spring initial stiffness (N.m/rad) — large, so the joint is
# near-rigid until it reaches the KLS peak; only the *peak* is validated.
JOINT_K = 1.0e10

# KLS inputs (Kim & LaFave 2009 simplified model).
FC_PA = 30.0e6  # concrete compressive strength (Pa)
BI = 0.15  # beam reinforcement index (dimensionless)


def kls_peak_moment(
    fc_pa: float = FC_PA,
    bi: float = BI,
    joint_type: str = "interior",
    joint_volume: float = JOINT_VOLUME,
) -> float:
    """Peak shear-equivalent moment (N.m) for one ``Joint3D`` rotational spring.

    The KLS peak joint shear stress ``τ_max`` is applied as a shear-equivalent
    moment ``τ_max · V_joint`` (the element's documented convention, Appendix B
    of the ``Joint3D`` documentation); see
    :func:`fea_toolkit.capacity.kim_lafave_song.joint_shear_equivalent_moment`.
    """
    tau = joint_shear_stress_pa(fc_pa, bi, joint_type)
    return joint_shear_equivalent_moment(tau, joint_volume)


#: The ``Joint3D`` spring (index into ``eleResponse(tag, "force")``) that each
#: lateral push direction drives.  Push +X bends the X–Z plane (spring about y′,
#: the x′z′ plane, index 1); push +Y bends the Y–Z plane (spring about x′, the
#: y′z′ plane, index 0).
_DIRECTION_SPRING_INDEX = {1: 1, 2: 0}


def build_joint(
    ops,
    m_peak: float,
    *,
    element_tag: int = 100,
    center_node_tag: int = 1000,
) -> int:
    """Build the 3D bidirectional interior-joint sub-assemblage with ``Joint3D``.

    Two columns span ±Z and four orthogonal beams span ±X / ±Y, all framing into
    the six faces of the joint block.  The three rotational springs are elastic-
    perfectly-plastic (``Steel01`` with zero hardening), each yielding at
    *m_peak* — the KLS peak shear-equivalent moment.  The column base is fixed
    and the four beam tips are pinned; the column top is pushed laterally.

    Args:
        ops: the OpenSeesPy module (``openseespy.opensees``).
        m_peak: Peak shear-equivalent moment (N.m) seeded on each rotational
            spring.
        element_tag: Tag for the ``Joint3D`` element.
        center_node_tag: Tag for the auto-generated centre node (must not
            already exist in the domain).

    Returns:
        The ``Joint3D`` element tag.
    """
    ops.model("basic", "-ndm", 3, "-ndf", 6)

    # ── Member material + elastic sections ──
    ops.uniaxialMaterial("Elastic", 10, E_MEMBER)
    # Column 0.4 × 0.4 m.
    ops.section("Elastic", 1, E_MEMBER, 0.16, 0.00213, 0.00213, G_MEMBER, 0.00427)
    # Beam 0.4 deep × 0.3 wide.
    ops.section("Elastic", 2, E_MEMBER, 0.12, 0.0016, 0.0009, G_MEMBER, 0.0010)
    ops.geomTransf("Linear", 1, 0.0, 0.0, 1.0)
    ops.geomTransf("Linear", 2, 1.0, 0.0, 0.0)

    # ── Joint rotational springs (moment-rotation, EPP) ──
    # Steel01 with b=0 is elastic-perfectly-plastic: it yields at m_peak and the
    # spring moment plateaus there, so the recovered peak is exactly m_peak.
    for tag in (20, 21, 22):
        ops.uniaxialMaterial("Steel01", tag, m_peak, JOINT_K, 0.0)

    # ── Joint face nodes + member far ends ──
    hx = COL_DEPTH / 2.0
    hy = COL_WIDTH / 2.0
    hz = BEAM_DEPTH / 2.0
    ops.node(1, -hx, 0.0, 0.0)  # −x′ beam face
    ops.node(2, hx, 0.0, 0.0)  # +x′ beam face
    ops.node(3, 0.0, -hy, 0.0)  # −y′ beam face
    ops.node(4, 0.0, hy, 0.0)  # +y′ beam face
    ops.node(5, 0.0, 0.0, -hz)  # −z′ column face
    ops.node(6, 0.0, 0.0, hz)  # +z′ column face
    L = MEMBER_LENGTH
    ops.node(7, -L, 0.0, 0.0)
    ops.node(8, L, 0.0, 0.0)
    ops.node(9, 0.0, -L, 0.0)
    ops.node(10, 0.0, L, 0.0)
    ops.node(11, 0.0, 0.0, -L)
    ops.node(12, 0.0, 0.0, L)

    # ── Members (elastic) framing into the six face nodes ──
    ops.element("elasticBeamColumn", 1, 1, 7, 2, 1)  # −x′ beam
    ops.element("elasticBeamColumn", 2, 2, 8, 2, 1)  # +x′ beam
    ops.element("elasticBeamColumn", 3, 3, 9, 2, 1)  # −y′ beam
    ops.element("elasticBeamColumn", 4, 4, 10, 2, 1)  # +y′ beam
    ops.element("elasticBeamColumn", 5, 5, 11, 1, 2)  # −z′ column
    ops.element("elasticBeamColumn", 6, 6, 12, 1, 2)  # +z′ column

    # ── The bidirectional joint element ──
    # 6 external nodes (order −x′, +x′, −y′, +y′, −z′, +z′), the centre-node
    # tag, the three rotational-spring materials, and the no-damage flag.
    ops.element("Joint3D", element_tag, 1, 2, 3, 4, 5, 6, center_node_tag, 20, 21, 22, 0)

    # ── Restraints ──
    ops.fix(11, 1, 1, 1, 1, 1, 1)  # column base fixed
    for tip in (7, 8, 9, 10):
        ops.fix(tip, 1, 1, 1, 0, 0, 0)  # beam tips pinned (free rotations)

    return element_tag


def pushover(
    ops,
    direction: int,
    *,
    element_tag: int = 100,
    n_steps: int = 30,
    dstep: float = 0.002,
):
    """Monotonic lateral push of the column top; returns the three spring moments.

    Args:
        ops: the OpenSeesPy module.
        direction: Global DOF to push (1 = X, 2 = Y).
        element_tag: The ``Joint3D`` element tag.
        n_steps: Number of displacement-control steps.
        dstep: Displacement increment per step (m).

    Returns:
        ``(spring_moments, top_disp)`` — the three spring moments ``[Mx, My,
        Mz]`` (N.m) from ``eleResponse(..., "force")`` and the column-top
        displacement (m) in the push direction.

    Raises:
        RuntimeError: If the pushover fails to converge.
    """
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ref = [0.0] * 6
    ref[direction - 1] = 1.0
    ops.load(12, *ref)

    ops.constraints("Transformation")  # required for the Joint3D MPCs
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-8, 100)
    ops.algorithm("Newton")
    ops.integrator("DisplacementControl", 12, direction, dstep)
    ops.analysis("Static")
    ok = ops.analyze(n_steps)
    if ok != 0:
        raise RuntimeError(f"Joint3D pushover (direction {direction}) failed to converge")

    moments = list(ops.eleResponse(element_tag, "force"))
    disp = ops.nodeDisp(12, direction)
    return moments, disp


def _recovered_peak_tau_mpa(m_peak: float, joint_volume: float) -> float:
    """Peak joint shear stress (MPa) the benchmark reports for a seed moment."""
    return m_peak / joint_volume / 1.0e6


# ═══════════════════════════════════════════════════════════════
# Production builder (the GUI-openable spelling of the 3D interior joint)
# ═══════════════════════════════════════════════════════════════


def build_model() -> SAPModelData:
    """Build the KLS 3D interior joint sub-assemblage as a ``SAPModelData``.

    The *production* spelling of the same study :func:`build_joint` validates:
    two columns ±Z and four orthogonal beams ±X / ±Y, all framing into the six
    faces of the joint block — a genuinely 3D interior joint (no out-of-plane
    restraint; the ±Y faces carry real beams).  Wired to the bidirectional
    ``joint3d`` tier through a ``set_joint_model`` override, so a
    ``build_model → mesh`` recipe produces the six-face topology the GUI can
    open, render and analyse.  The builder describes the study; it imports no
    OpenSees and performs no analysis.

    The beam rebar (3 top + 3 bottom Ø16 over the 0.30 × 0.40 gross section,
    ``fy = 450 MPa``, ``f′c = 30 MPa``) yields a beam reinforcement index
    ``BI ≈ 0.15`` — the benchmark's fixed KLS input — so the seeded
    ``joint3d_peak_moment`` matches the KLS peak of the manifest.

    Returns:
        The six-face joint as ``SAPModelData``, carrying one
        :class:`~fea_toolkit.model.sap_data.ModellingOverride` scoping the joint
        to the ``joint3d`` tier and reference lateral loads (``PUSHX`` / ``PUSHY``)
        at the column top.
    """
    materials = {
        "CONC": Material("CONC", "Concrete", Fc=FC_PA, E_mod=E_MEMBER, G_mod=G_MEMBER),
        "REBAR": Material("REBAR", "Rebar", Fy=450.0e6, E_mod=2.0e11),
    }
    # Elastic section properties (A, I33, I22, J) derived from the rectangle so
    # the members have stiffness — the six-face joint is genuinely 3D, so the
    # torsional constant participates and must be non-zero.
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
            top_bars=3,
            bot_bars=3,
            top_bar_dia=0.016,
            bot_bar_dia=0.016,
            rebar_material="REBAR",
        ),
    }

    # ── Nodes (the joint at the origin; members frame its far ends) ──
    nodes = {
        "joint": Node("joint", 1, 0.0, 0.0, 0.0),
        "cbase": Node("cbase", 2, 0.0, 0.0, -MEMBER_LENGTH),
        "ctop": Node("ctop", 3, 0.0, 0.0, MEMBER_LENGTH),
        "bl": Node("bl", 4, -MEMBER_LENGTH, 0.0, 0.0),
        "br": Node("br", 5, MEMBER_LENGTH, 0.0, 0.0),
        "ty-": Node("ty-", 6, 0.0, -MEMBER_LENGTH, 0.0),
        "ty+": Node("ty+", 7, 0.0, MEMBER_LENGTH, 0.0),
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

    # ── Restraints (per the benchmark: fixed base, pinned beam tips; a
    #    genuinely 3D joint, so no out-of-plane restraint on the joint node) ──
    restraints = {
        "cbase": Restraint([1, 1, 1, 1, 1, 1]),  # fixed column base
        "bl": Restraint([1, 1, 1, 0, 0, 0]),  # pinned beam tip
        "br": Restraint([1, 1, 1, 0, 0, 0]),  # pinned beam tip
        "ty-": Restraint([1, 1, 1, 0, 0, 0]),  # pinned beam tip
        "ty+": Restraint([1, 1, 1, 0, 0, 0]),  # pinned beam tip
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
        load_patterns={
            "PUSHX": LoadPattern(name="PUSHX", pattern_type="Other"),
            "PUSHY": LoadPattern(name="PUSHY", pattern_type="Other"),
        },
        joint_loads=[
            JointLoad(pattern="PUSHX", node_id="ctop", fx=1.0),
            JointLoad(pattern="PUSHY", node_id="ctop", fy=1.0),
        ],
        # Nominal seismic mass (kg) at the column top — a review aid so the
        # modal / pushover paths have a mass matrix; the exact value affects
        # only the ADRS conversion, never the backbone.
        added_masses={"ctop": 20000.0},
        units=UNITS,
        modelling_overrides=[
            ModellingOverride(kind=OVERRIDE_JOINT_MODEL, params={"tier": "joint3d"}),
        ],
    )


def write_manifest(
    fc_pa: float = FC_PA,
    bi: float = BI,
    joint_type: str = "interior",
    joint_volume: float = JOINT_VOLUME,
    *,
    n_steps: int = 30,
    dstep: float = 0.002,
) -> dict:
    """Run the two orthogonal pushovers and write the JSON metrics manifest.

    The manifest is consumed by ``papers/kim_lafave_song_joint.qmd`` (which
    renders without OpenSees); this module is the only place the analyses run.

    Args:
        fc_pa: Concrete compressive strength (SI, Pa).
        bi: Beam reinforcement index.
        joint_type: ``"interior"`` / ``"exterior"`` / ``"knee"`` (the in-plane
            geometry factor ``JP``).
        joint_volume: Joint block volume (m³).
        n_steps: Pushover steps per direction.
        dstep: Pushover step size (m).

    Returns:
        The manifest dict.
    """
    tau_pa = joint_shear_stress_pa(fc_pa, bi, joint_type)
    m_peak = kls_peak_moment(fc_pa, bi, joint_type, joint_volume)

    directions = {}
    for direction in (1, 2):
        ops.wipe()
        build_joint(ops, m_peak)
        moments, disp = pushover(ops, direction, n_steps=n_steps, dstep=dstep)
        idx = _DIRECTION_SPRING_INDEX[direction]
        peak_moment = moments[idx]
        ops.wipe()
        directions[f"direction_{direction}"] = {
            "peak_spring_moment_nm": peak_moment,
            "spring_index": idx,
            "top_disp_m": disp,
            "reached_yield": peak_moment >= m_peak * (1.0 - 1e-9),
        }

    # The recovered stress is derived from each direction's measured moment
    # magnitude, not the seed ``m_peak``: a pushover that converges below yield
    # reports the lower recovered stress instead of the seeded peak.
    recovered_peak = max(d["peak_spring_moment_nm"] for d in directions.values())
    manifest = {
        "published": {
            "tau_max_mpa": tau_pa / 1.0e6,
            "seed_moment_nm": m_peak,
            "coefficient": 0.483,
            "bi": bi,
            "fc_mpa": fc_pa / 1.0e6,
            "joint_type": joint_type,
            "joint_type_factor": JOINT_TYPE_FACTORS[joint_type],
        },
        "joint_volume_m3": joint_volume,
        "models": {
            "joint3d": {
                "peak_shear_stress_mpa": _recovered_peak_tau_mpa(recovered_peak, joint_volume),
                "directions": directions,
            }
        },
    }
    _ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path().write_text(json.dumps(manifest, indent=2))
    return manifest


__all__ = [
    "BEAM_WIDTH",
    "BI",
    "FC_PA",
    "JOINT_VOLUME",
    "build_joint",
    "build_model",
    "kls_peak_moment",
    "manifest_path",
    "pushover",
    "write_manifest",
]
