"""Programmatic ``SAPModelData`` builders for the published RC frame benchmarks.

Two planar X–Z frames in kN-m units (per the 3D-only policy — the base nodes
are fully fixed, out-of-plane DOFs unrestrained):

* :func:`make_vecchio_emara_frame` — the Vecchio & Emara (1992) two-storey
  frame (flexure-governed), transcribed from Guner (2008) §2.3.5/§4.7 and the
  PEER Report 2006/04 (Lee & Mosalam) §4.5.1/§5.3.
* :func:`make_duong_frame` — the Duong, Sheikh & Vecchio (2007) two-storey
  shear-critical frame, transcribed from Guner (2008) §2.3.6/§4.8 and
  Kotsovos & Zygouris (2019).

Both are shared by the benchmark manifests (:mod:`fea_toolkit.benchmarks.
vecchio_emara_run`, :mod:`fea_toolkit.benchmarks.duong_shear_run`) and the
acceptance tests, so the reports and the tests use one model definition.
"""

from __future__ import annotations

import numpy as np

from fea_toolkit.model.sap_data import (
    ConcreteRectangularSection,
    FrameElement,
    JointLoad,
    LoadPattern,
    MassSource,
    Material,
    Node,
    Restraint,
    SAPModelData,
    StressStrainCurve,
)

# ── Published experimental anchor values (kN, m) ────────────────────
VECCHIO_EMARA_EXP_PEAK_SHEAR = 330.0  # kN (net lateral load; calc/obs = 0.98 @ 324 kN)
VECCHIO_EMARA_EXP_SECANT_AT_YIELD = 6.1e3  # kN/m (≈ 6.1 kN/mm at complete yielding)
VECCHIO_EMARA_HAND_FIRST_YIELD = 312.0  # kN (Guner 2008 §2.3.5.1, first hinge B1R)
DUONG_EXP_PEAK = 220.0  # kN (Kotsovos & Zygouris 2019, stage 1)


# ── Builder configurations ──────────────────────────────────────────
VECCHIO_EMARA_BENCH_CONFIG = {
    "element_type": "elasticBeamColumn",
    "verbose": False,
    "create_shells": False,
    "geom_transf_type": "PDelta",  # P-Δ drives the post-peak descent
    "num_int_pts": 5,
    "rebar_b": 3100.0 / 192500.0,  # Esh/Es = 0.0161 (published steel)
}

DUONG_BENCH_CONFIG = {
    "element_type": "elasticBeamColumn",
    "verbose": False,
    "create_shells": False,
    "geom_transf_type": "PDelta",
    "num_int_pts": 5,
    # Flexure-shear interaction needs a flexibility-based fibre element.
    "fiber_element_type": "forceBeamColumn",
    # Rigid joint end zones with MPC links (Level 1), as validated on the
    # Vecchio & Emara benchmark.
    "rigid_end_zones": True,
    "rigid_link_mpc": True,
}


def make_vecchio_emara_frame() -> SAPModelData:
    """Build the Vecchio & Emara (1992) frame as programmatic SAPModelData.

    Planar X–Z frame in kN-m units (per the 3D-only policy, out-of-plane DOFs
    are unrestrained-elsewhere; the two base nodes are fully fixed).  Members
    carry the published 4 No. 20M top/bottom bars; the Mander confinement path
    is fed the published No. 10M @ 125 mm tie data.
    """
    units = {"F": "KN", "L": "m", "T": "C"}
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=3.5, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=2.0),
        "4": Node(node_id="4", node_tag=4, x=3.5, y=0.0, z=2.0),
        "5": Node(node_id="5", node_tag=5, x=0.0, y=0.0, z=4.0),
        "6": Node(node_id="6", node_tag=6, x=3.5, y=0.0, z=4.0),
    }
    restraints = {"1": Restraint([1, 1, 1, 1, 1, 1]), "2": Restraint([1, 1, 1, 1, 1, 1])}

    materials = {
        "C30": Material(
            name="C30",
            type="Concrete",
            E_mod=23.674e6,  # kPa
            G_mod=9.864e6,
            nu=0.2,
            unit_weight=24.0,
            Fc=30.0e3,  # kPa (30 MPa)
            # Peak strain lives on the stress-strain curve (``s_fc``), not on
            # ``eFc`` (which is the confined *strength* in Pa, not a strain).
            ss_curve=StressStrainCurve(s_fc=1.85e-3),  # strain at peak stress
        ),
        "RebarL": Material(
            name="RebarL",
            type="Rebar",
            E_mod=192.5e6,  # kPa
            Fy=418.0e3,  # kPa
            unit_weight=77.0,
        ),
        "RebarT": Material(
            name="RebarT",
            type="Rebar",
            E_mod=200.0e6,
            Fy=454.0e3,
            unit_weight=77.0,
        ),
    }

    def _section(cover: float, name: str) -> ConcreteRectangularSection:
        return ConcreteRectangularSection(
            name=name,
            shape="Concrete Rectangular",
            material="C30",
            rebar_material="RebarL",
            A=0.12,
            I33=1.6e-3,
            I22=9.0e-4,
            J=2.0e-3,
            depth=0.4,
            bf=0.3,
            cover=cover,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.0195,
            bot_bar_dia=0.0195,
            tie_diameter=0.0113,
            tie_spacing=0.125,
            tie_fy=454.0e3,
            tie_rebar_mat="RebarT",
        )

    sections = {"COL": _section(0.051, "COL"), "BEAM": _section(0.041, "BEAM")}

    frame_elements = {
        "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="3"),
        "2": FrameElement(elem_id="2", elem_tag=2, node_i="2", node_j="4"),
        "3": FrameElement(elem_id="3", elem_tag=3, node_i="3", node_j="5"),
        "4": FrameElement(elem_id="4", elem_tag=4, node_i="4", node_j="6"),
        "5": FrameElement(elem_id="5", elem_tag=5, node_i="3", node_j="4"),
        "6": FrameElement(elem_id="6", elem_tag=6, node_i="5", node_j="6"),
    }
    frame_assignments = {
        "1": "COL",
        "2": "COL",
        "3": "COL",
        "4": "COL",
        "5": "BEAM",
        "6": "BEAM",
    }

    load_patterns = {
        "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1),
        "WIND": LoadPattern(name="WIND", pattern_type="Wind", self_weight_factor=0),
    }
    # 700 kN constant axial per column, applied at the column tops.
    joint_loads = [
        JointLoad(pattern="DEAD", node_id="5", fz=-700.0),
        JointLoad(pattern="DEAD", node_id="6", fz=-700.0),
    ]
    mass_sources = {
        "MSSSRC1": MassSource(
            name="MSSSRC1",
            elements=True,
            masses=False,
            loads=True,
            load_pattern={"DEAD": 1.0},
        ),
    }

    md = SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments=frame_assignments,
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns=load_patterns,
        frame_dist_loads=[],
        joint_loads=joint_loads,
        mass_sources=mass_sources,
        units=units,
    )
    md.apply_material_defaults()
    return md


def make_duong_frame() -> SAPModelData:
    """Build the Duong et al. (2007) frame as programmatic SAPModelData.

    Planar X–Z frame in kN-m units (per the 3D-only policy; the two base nodes
    are fully fixed).  The first-storey beam is the shear-critical member
    (elements ``"5"`` and ``"6"``).
    """
    units = {"F": "KN", "L": "m", "T": "C"}
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=1.9, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=2.1),
        "4": Node(node_id="4", node_tag=4, x=1.9, y=0.0, z=2.1),
        "5": Node(node_id="5", node_tag=5, x=0.0, y=0.0, z=4.2),
        "6": Node(node_id="6", node_tag=6, x=1.9, y=0.0, z=4.2),
    }
    restraints = {
        "1": Restraint([1, 1, 1, 1, 1, 1]),
        "2": Restraint([1, 1, 1, 1, 1, 1]),
    }

    materials = {
        "C43": Material(
            name="C43",
            type="Concrete",
            E_mod=30.058e6,  # kPa
            G_mod=13.069e6,
            nu=0.2,
            unit_weight=24.0,
            Fc=42.9e3,  # kPa (42.9 MPa)
            # Peak strain lives on the stress-strain curve (``s_fc``), not on
            # ``eFc`` (which is the confined *strength* in Pa, not a strain) —
            # matching the Vecchio–Emara factory.
            ss_curve=StressStrainCurve(s_fc=2.31e-3),
        ),
        "RebarL": Material(
            name="RebarL",
            type="Rebar",
            E_mod=198.4e6,  # kPa
            Fy=447.0e3,  # kPa
            unit_weight=77.0,
        ),
        "RebarT": Material(
            name="RebarT",
            type="Rebar",
            E_mod=192.4e6,
            Fy=455.0e3,
            unit_weight=77.0,
        ),
    }

    def _section(name: str) -> ConcreteRectangularSection:
        return ConcreteRectangularSection(
            name=name,
            shape="Concrete Rectangular",
            material="C43",
            rebar_material="RebarL",
            A=0.12,
            I33=1.6e-3,
            I22=9.0e-4,
            J=2.0e-3,
            depth=0.4,
            bf=0.3,
            cover=0.05,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.0195,
            bot_bar_dia=0.0195,
            tie_diameter=0.0113,
            tie_spacing=0.125,
            tie_fy=455.0e3,
            tie_rebar_mat="RebarT",
        )

    sections = {"COL": _section("COL"), "BEAM": _section("BEAM")}

    frame_elements = {
        "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="3"),
        "2": FrameElement(elem_id="2", elem_tag=2, node_i="2", node_j="4"),
        "3": FrameElement(elem_id="3", elem_tag=3, node_i="3", node_j="5"),
        "4": FrameElement(elem_id="4", elem_tag=4, node_i="4", node_j="6"),
        "5": FrameElement(elem_id="5", elem_tag=5, node_i="3", node_j="4"),
        "6": FrameElement(elem_id="6", elem_tag=6, node_i="5", node_j="6"),
    }
    frame_assignments = {
        "1": "COL",
        "2": "COL",
        "3": "COL",
        "4": "COL",
        "5": "BEAM",
        "6": "BEAM",
    }

    load_patterns = {
        "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1),
    }
    # 420 kN constant axial per column, applied at the column tops.
    joint_loads = [
        JointLoad(pattern="DEAD", node_id="5", fz=-420.0),
        JointLoad(pattern="DEAD", node_id="6", fz=-420.0),
    ]

    return SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments=frame_assignments,
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns=load_patterns,
        joint_loads=joint_loads,
        units=units,
    )


def duong_empirical_backbone(v_n: float = 200.0) -> dict:
    """Explicit trilinear backbone with peak ``v_n`` (kN) for the Duong frame.

    The default peak (200 kN) is the effective shear capacity implied by the
    experimental stage-1 failure (≈ 220 kN lateral load on the first-storey
    beam) — a Kotsovos-type capacity, deliberately lower than the
    simplified-MCFT value (≈ 295 kN) so the beam's shear failure engages
    during the push.  See ``docs/shear_failure_modelling.md``.
    """
    gav = 13.069e6 * (5.0 / 6.0) * 0.12
    v_cr, v_r = 150.0, 40.0
    g_cr = v_cr / gav
    g_n = g_cr + (v_n - v_cr) / (0.03 * gav)
    g_r = g_n + (v_n - v_r) / (0.05 * gav)
    return {"v_cr": v_cr, "g_cr": g_cr, "v_n": v_n, "g_n": g_n, "v_r": v_r, "g_r": g_r}


def check_pushover(results: dict, max_disp: float) -> None:
    """Raise if a pushover did not converge and reach ``max_disp``.

    A non-converged or truncated push must not feed its partial curve into the
    metrics or the committed manifest.
    """
    if any(s != 0 for s in results["status"]):
        raise RuntimeError("pushover failed to converge at every step")
    d = np.asarray(results["control_disp"], dtype=float)
    if d.size == 0 or abs(float(d[-1]) - max_disp) > 1e-6:
        raise RuntimeError(f"pushover stopped at {float(d[-1]):.4f} m, expected {max_disp} m")
