#!/usr/bin/env python3
"""Vent ladder frame — OpenSees modal + static analysis via fea_toolkit.

A parallel check of hand/FE reference results:

* two RHS 160x80x4 posts (4 m tall, 0.8 m apart),
* four SHS 50x50x4 rungs (split at mid-span for the pipe stubs),
* two 38 mm vent pipes in the YZ plane at (x=0.4, y=+-0.2) m, each fixed at
  its own base (z = 0, incl. torsion about Z) and laterally guided (X & Y
  only) by the rung centres via SHS stubs (same section as the rungs),
* a 50 mm DIN vent stub on top of each pipe.

Produces:
* ``examples/output/vent_ladder_model.json``   — model snapshot (open in fea-gui),
* ``examples/output/vent_ladder_results.npz``  — modal + static results archive
  (open in fea-gui, or ``python examples/view_model.py <npz>``).

Run (requires an OpenSees-enabled Python environment)::

    source <path-to-opensees-venv>/bin/activate
    python examples/vent_ladder_frame.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from fea_toolkit.io import write_results_npz
from fea_toolkit.io.model_codec import model_to_json
from fea_toolkit.model.sap_data import (
    BoxSection,
    Constraint,
    FrameDistributedLoad,
    FrameElement,
    JointLoad,
    LoadPattern,
    MassSource,
    Material,
    Node,
    PipeSection,
    Restraint,
    SAPModelData,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

# ── Geometry / material (kN, m) ─────────────────────────────────────────────
H = 4.0  # m  post height
B_SPAN = 0.8  # m  post centreline spacing
N_BARS = 4
VENT_TOP = 4.46  # m  top of the DIN vent (4.0 m post + 0.46 m vent)
RUNG_LEVELS = [1.0, 2.0, 3.0, 4.0]
PIPE_X = 0.4  # m  pipe x (mid-span = rung centreline)
PIPE_Y = 0.2  # m  pipe y offset (out-of-plane, in the YZ plane)

E_STEEL = 2.05e8  # kPa (205 GPa)
G_STEEL = 7.885e7  # kPa
FY = 3.55e5  # kPa (S355)
UNIT_W = 77.0  # kN/m3


def box_props(D_mm, B_mm, t_mm):
    """(A, I33, I22, J) in m-units for an RHS/SHS of D x B x t (mm)."""
    D, B, t = D_mm / 1000.0, B_mm / 1000.0, t_mm / 1000.0
    A = 2 * t * (D + B - 2 * t)
    I33 = (B * D**3 - (B - 2 * t) * (D - 2 * t) ** 3) / 12.0
    I22 = (D * B**3 - (D - 2 * t) * (B - 2 * t) ** 3) / 12.0
    J = 2 * t * (D - t) ** 2 * (B - t) ** 2 / (D + B - 2 * t)
    return A, I33, I22, J


def pipe_props(od_mm, t_mm):
    """(A, I33, I22, J) in m-units for a CHS of OD x t (mm)."""
    od, t = od_mm / 1000.0, t_mm / 1000.0
    id_ = od - 2 * t
    A = math.pi / 4 * (od**2 - id_**2)
    Ix = math.pi / 64 * (od**4 - id_**4)
    return A, Ix, Ix, 2 * Ix


def build_model() -> SAPModelData:
    nodes: dict[str, Node] = {}
    restraints: dict[str, Restraint] = {}
    frames: dict[str, FrameElement] = {}
    assigns: dict[str, str] = {}

    tag = [1]

    def add_node(nid: str, x: float, y: float, z: float) -> str:
        nodes[nid] = Node(node_id=nid, node_tag=tag[0], x=x, y=y, z=z)
        tag[0] += 1
        return nid

    LEVELS = [0.0, 1.0, 2.0, 3.0, 4.0]
    post_nodes: dict[tuple, str] = {}
    for post in ("A", "B"):
        x = 0.0 if post == "A" else B_SPAN
        for i, z in enumerate(LEVELS):
            post_nodes[(post, i)] = add_node(f"P{post}{i}", x, 0.0, z)

    # Vent pipes in the YZ plane (x = PIPE_X, y = +-PIPE_Y), each fixed at its
    # own base (z = 0) including torsion about Z, and laterally guided by the
    # rung centres via stubs (see the equalDOF ties below).
    pipe_nodes: dict[tuple, str] = {}
    pipe_tops: dict[str, str] = {}
    for side, y in (("n", -PIPE_Y), ("p", PIPE_Y)):
        for i, z in enumerate(LEVELS):
            pipe_nodes[(side, i)] = add_node(f"Q{side}{i}", PIPE_X, y, z)
        pipe_tops[side] = add_node(f"Q{side}T", PIPE_X, y, VENT_TOP)
        restraints[pipe_nodes[(side, 0)]] = Restraint([1, 1, 1, 1, 1, 1])

    # Coincident stub-side nodes: one per stub-pipe connection, tied to the
    # pipe in X & Y only (the stubs give lateral restraint; the pipe stays
    # free to move vertically and rotate independently of the stub).
    stub_ties: dict[tuple, str] = {}
    for side in ("n", "p"):
        for i in range(1, 5):
            pn = nodes[pipe_nodes[(side, i)]]
            stub_ties[(side, i)] = add_node(f"T{side}{i}", PIPE_X, pn.y, pn.z)

    # Rung centre nodes (the stubs tie into the middle of each rung).
    rung_centres: dict[int, str] = {}
    for i in range(1, 5):
        rung_centres[i] = add_node(f"RC{i}", PIPE_X, 0.0, LEVELS[i])

    for post in ("A", "B"):
        restraints[post_nodes[(post, 0)]] = Restraint([1, 1, 1, 1, 1, 1])

    materials = {
        "S355": Material(
            name="S355",
            type="Steel",
            E_mod=E_STEEL,
            G_mod=G_STEEL,
            nu=0.3,
            Fy=FY,
            unit_weight=UNIT_W,
        ),
    }

    def box_sec(name, D, B, t):
        A, I33, I22, J = box_props(D, B, t)
        return BoxSection(
            name=name,
            shape="Box/Tube",
            material="S355",
            A=A,
            I33=I33,
            I22=I22,
            J=J,
            depth=D / 1000.0,
            bf=B / 1000.0,
            tf=t / 1000.0,
            tw=t / 1000.0,
        )

    def pipe_sec(name, od, t):
        A, I33, I22, J = pipe_props(od, t)
        return PipeSection(
            name=name,
            shape="Pipe",
            material="S355",
            A=A,
            I33=I33,
            I22=I22,
            J=J,
            od=od / 1000.0,
            t=t / 1000.0,
        )

    sections = {
        "POST": box_sec("POST", 160, 80, 4),
        "RUNG": box_sec("RUNG", 50, 50, 4),
        "PIPE": pipe_sec("PIPE", 38, 2.5),
        "VENT": pipe_sec("VENT", 50, 2.5),
    }

    etag = [1]

    def add_elem(eid: str, sec: str, ni: str, nj: str, angle: float = 0.0) -> None:
        frames[eid] = FrameElement(elem_id=eid, elem_tag=etag[0], node_i=ni, node_j=nj, angle=angle)
        assigns[eid] = sec
        etag[0] += 1

    for post in ("A", "B"):
        for i in range(4):
            ni = post_nodes[(post, i)]
            nj = post_nodes[(post, i + 1)]
            # angle=90 rotates the RHS so its strong axis (160 mm) is out-of-plane (Y),
            # matching the hand calc where the cantilever direction is the stiff one.
            add_elem(f"C{post}{i}", "POST", ni, nj, angle=90.0)

    # Rungs split at mid-span, with SHS stubs tying each rung centre to the
    # two vent pipes (stubs use the same RUNG section).  The stubs attach to
    # the coincident stub-side nodes, not directly to the pipes, so the pipe
    # connection can be released vertically / rotationally via equalDOF.
    for i in range(1, 5):
        add_elem(f"R{i}a", "RUNG", post_nodes[("A", i)], rung_centres[i])
        add_elem(f"R{i}b", "RUNG", rung_centres[i], post_nodes[("B", i)])
        for side in ("n", "p"):
            add_elem(f"S{side}{i}", "RUNG", rung_centres[i], stub_ties[(side, i)])

    # Vent pipes (vertical, fixed at z = 0) + DIN vent stubs on top of the pipes.
    for side in ("n", "p"):
        for i in range(4):
            add_elem(f"PIPE{side}{i}", "PIPE", pipe_nodes[(side, i)], pipe_nodes[(side, i + 1)])
        add_elem(f"VENT{side}", "VENT", pipe_nodes[(side, 4)], pipe_tops[side])

    # Lateral-only (X & Y) ties between each pipe node and its coincident
    # stub-side node, expressed as SAP2000-style BODY constraints so the
    # builder emits ops.equalDOF(pipe, stub, 1, 2).  The pipe is free to move
    # in Z and rotate independently of the stubs (it stands on its own base).
    constraints: dict[str, Constraint] = {}
    constraint_assignments: dict[str, str] = {}
    for side in ("n", "p"):
        for i in range(1, 5):
            name = f"TIE_{side}{i}"
            constraints[name] = Constraint(
                name=name,
                constraint_type="BODY",
                coord_sys="GLOBAL",
                constraint_data={
                    "UX": True,
                    "UY": True,
                    "UZ": False,
                    "RX": False,
                    "RY": False,
                    "RZ": False,
                },
            )
            constraint_assignments[pipe_nodes[(side, i)]] = name
            constraint_assignments[stub_ties[(side, i)]] = name

    # Mass source: element self-weight (posts + pipes + rungs + vents) plus the
    # vent hood/fixings lumped as a loads-based 'MASS' pattern (mass = |Fz| / g).
    mass_sources = {
        "MSRC1": MassSource(
            name="MSRC1", elements=True, loads=True, load_pattern={"MASS": 1.0}, is_default=True
        )
    }

    # Wind load patterns (characteristic values, kN)
    load_patterns = {
        "WX": LoadPattern(name="WX", pattern_type="Wind", self_weight_factor=0.0),
        "WY": LoadPattern(name="WY", pattern_type="Wind", self_weight_factor=0.0),
        # 'MASS' is a mass-source-only pattern (never applied as a load case):
        # a downward Z load of m*g adds mass m to the node.
        "MASS": LoadPattern(name="MASS", pattern_type="Other", self_weight_factor=0.0),
    }

    # Wind loads (characteristic, kN), split to match the hand calc:
    #   the flat-framework (post + rung) wind is a uniform line load on each
    #   post (0.292 kN/m in x, 0.453 kN/m in y — the per-level joint-load
    #   values divided by the 1 m bay height, matching ladder_sizing.py's
    #   `w_post = Qz·Cf·HT`); the 38 mm pipe wind stays at the pipe nodes
    #   (transferred to the posts via the stubs and rungs); the vent wind acts
    #   at the pipe tops.
    #   x-wind: post+rung 0.292, pipe 0.081, vent 0.115 kN per metre/member.
    #   y-wind: post 0.453, pipe 0.081, vent 0.115 kN per metre/member.
    frame_dist_loads: list[FrameDistributedLoad] = []
    for post in ("A", "B"):
        for i in range(4):
            frame_dist_loads.append(
                FrameDistributedLoad(
                    pattern="WX",
                    frame_id=f"C{post}{i}",
                    direction="X",
                    load_type="Force",
                    shape="Uniform",
                    val_a=0.292,
                    val_b=0.292,
                    rdist_a=0.0,
                    rdist_b=1.0,
                    dist_a=0.0,
                    dist_b=1.0,
                    coord_sys="GLOBAL",
                )
            )
            frame_dist_loads.append(
                FrameDistributedLoad(
                    pattern="WY",
                    frame_id=f"C{post}{i}",
                    direction="Y",
                    load_type="Force",
                    shape="Uniform",
                    val_a=0.453,
                    val_b=0.453,
                    rdist_a=0.0,
                    rdist_b=1.0,
                    dist_a=0.0,
                    dist_b=1.0,
                    coord_sys="GLOBAL",
                )
            )

    joint_loads: list[JointLoad] = []
    for side in ("n", "p"):
        for i in range(1, 5):
            pid = pipe_nodes[(side, i)]
            joint_loads.append(JointLoad(pattern="WX", node_id=pid, fx=0.081, fy=0.0, fz=0.0))
            joint_loads.append(JointLoad(pattern="WY", node_id=pid, fx=0.0, fy=0.081, fz=0.0))
        top = pipe_tops[side]
        joint_loads.append(JointLoad(pattern="WX", node_id=top, fx=0.115, fy=0.0, fz=0.0))
        joint_loads.append(JointLoad(pattern="WY", node_id=top, fx=0.0, fy=0.115, fz=0.0))

    # Extra vent hood/fixings mass: the modelled 50x2.5 stub is ~1.35 kg; the
    # hand calc used ~8 kg per vent, so add the difference as a downward
    # 'MASS' load (mass = |Fz| / g). Now lumped at the pipe tops.
    EXTRA_VENT_MASS = 0.00665  # tonnes (6.65 kg) per vent
    for side in ("n", "p"):
        top = pipe_tops[side]
        joint_loads.append(
            JointLoad(pattern="MASS", node_id=top, fx=0.0, fy=0.0, fz=-EXTRA_VENT_MASS * 9.81)
        )

    md = SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements=frames,
        area_elements={},
        frame_assignments=assigns,
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns=load_patterns,
        joint_loads=joint_loads,
        frame_dist_loads=frame_dist_loads,
        mass_sources=mass_sources,
        constraints=constraints,
        constraint_assignments=constraint_assignments,
        units={"F": "KN", "L": "m", "T": "C"},
    )
    md.apply_material_defaults()
    return md


def main() -> int:
    md = build_model()

    config = {"element_type": "elasticBeamColumn", "split_elements": True, "verbose": False}
    mesh_model = preprocess_model(md, config)
    builder = AnalysisBuilder(mesh_model, config)
    builder.build_domain()

    # ── Modal ────────────────────────────────────────────────────────────────
    builder.compute_seismic_masses()
    modal = builder.run_modal_analysis(num_modes=10, print_results=True)
    n_modes = modal.get("num_modes", 0)
    shapes = builder.extract_mode_shapes(n_modes) if n_modes else {}

    print("\n── Modal summary (fea_toolkit / OpenSees) ──")
    for i in range(min(6, n_modes)):
        T = modal["periods"][i]
        f = modal["frequencies"][i]
        print(f"  mode {i + 1}: T = {T:.4f} s   f = {f:.3f} Hz")

    # ── Static (wind) ────────────────────────────────────────────────────────
    # ``run_static_analysis(..., pattern_scales={case: 1.0})`` rebuilds the
    # OpenSees domain from scratch for each case (``build_domain`` → ``ops.wipe``),
    # so a failed WX run cannot leak its partially-committed domain state into WY.
    static_results: dict = {}
    failed_cases: list[str] = []
    for case in ("WX", "WY"):
        try:
            res = builder.run_static_analysis(extract_reactions=False, pattern_scales={case: 1.0})
            # Package the element end forces (local coords) into the archive
            # so force results are viewable downstream (fea-gui, plotters).
            res["element_forces"] = builder.static_element_force_arrays()
            static_results[case] = res
            disp = res.get("nodal_displacements", {})
            if disp:
                dx = max(abs(v[0]) for v in disp.values())
                dy = max(abs(v[1]) for v in disp.values())
                dz = max(abs(v[2]) for v in disp.values())
                print(f"  {case}: max |disp| = (dx {dx:.4f}, dy {dy:.4f}, dz {dz:.4f}) m")
        except Exception as e:
            failed_cases.append(case)
            print(f"  {case} static failed: {e}")

    # ── Write NPZ + model JSON ───────────────────────────────────────────────
    out = Path(__file__).parent / "output"
    out.mkdir(exist_ok=True)
    npz = write_results_npz(
        str(out / "vent_ladder_results.npz"),
        md,
        static_results=static_results or None,
        modal_result=modal,
        mode_shapes=shapes or None,
        mesh_model=mesh_model,
    )
    (out / "vent_ladder_model.json").write_text(model_to_json(md), encoding="utf-8")
    print(f"\nWrote {npz}")
    print(f"Wrote {out / 'vent_ladder_model.json'}")
    print(
        "View: fea-gui examples/output/vent_ladder_model.json  "
        "(or python examples/view_model.py examples/output/vent_ladder_results.npz)"
    )
    if failed_cases:
        print(f"\n⚠ Partial archive — static cases failed: {', '.join(failed_cases)}")
        return 1
    return 0


if __name__ == "__main__":
    # ``raise SystemExit(main())`` (the project's entrypoint idiom, shared with
    # ``docs/checklist/build.py`` and ``scripts/run_ik2005_all_frames.py``)
    # propagates main()'s return value — 1 on a partial archive, else 0 — out
    # as the process exit status, exactly as ``sys.exit(main())`` would.
    raise SystemExit(main())
