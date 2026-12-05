"""Cross-validation: OpenSees vs PyNite on the *same* frozen MeshModel.

Run in an env with both openseespy and PyNiteFEA (Python ≥ 3.11), e.g.::

    /Users/andrew/Projects/OpenSeesPy/venv_opensees/bin/python -m pytest tests/test_pynite_cross_validation.py -q

This is the QA payoff of the PyNite backend: two independently-written solvers
must agree on static displacements and reactions for an identical topology.
"""

import pytest

opensees = pytest.importorskip("openseespy")
Pynite = pytest.importorskip("Pynite")

from fea_toolkit.model.sap_data import (
    FrameElement,
    JointLoad,
    LoadPattern,
    Material,
    Node,
    Restraint,
    SAPModelData,
    Section,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model
from fea_toolkit.pynite.runner import run_modal_pynite, run_static_pynite

E = 2.0e11
A = 0.1
P = 1.0e4


def _steel():
    return Material(
        name="Steel", type="Steel", E_mod=E, G_mod=E / 2.6, nu=0.3, unit_weight=0.0, Fy=2.5e8
    )


def _section(i33, i22):
    return Section(
        name="COL", shape="I/Wide Flange", material="Steel", A=A, I33=i33, I22=i22, J=1.0e-5
    )


def _frame(i, j, tag):
    return FrameElement(elem_id=str(tag), elem_tag=tag, node_i=i, node_j=j)


def _run_both(sap):
    """Run one load pattern through OpenSees and PyNite; return both result dicts."""
    import openseespy.opensees as ops

    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    # OpenSees
    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    ab.build_domain()
    os_result = ab.run_static_analysis(pattern_scales={"LAT": 1.0})

    # PyNite
    pn_result = run_static_pynite(mesh, {"LAT": 1.0})

    ops.wipe()
    return os_result, pn_result


def _assert_displacements_agree(os_disp, pn_disp):
    assert set(os_disp) == set(pn_disp)
    for nid in os_disp:
        for i in range(6):
            assert pn_disp[nid][i] == pytest.approx(os_disp[nid][i], rel=1e-4, abs=1e-9)


def _assert_reactions_agree(os_rxn, pn_rxn):
    assert set(os_rxn) == set(pn_rxn)
    for nid in os_rxn:
        for comp in ("fx", "fy", "fz", "mx", "my", "mz"):
            assert pn_rxn[nid][comp] == pytest.approx(os_rxn[nid][comp], rel=1e-4, abs=1e-9)


def _assert_spectra_agree(os_periods, pn_periods, rel=1e-5):
    """Compare the full sorted period spectra (degenerate modes are order-independent)."""
    os_sorted = sorted(os_periods)
    pn_sorted = sorted(pn_periods)
    assert len(os_sorted) == len(pn_sorted), (
        f"mode count differs: OpenSees {len(os_sorted)} vs PyNite {len(pn_sorted)}"
    )
    for i, (o, p) in enumerate(zip(os_sorted, pn_sorted)):
        assert p == pytest.approx(o, rel=rel), f"mode {i}: PyNite {p} vs OpenSees {o}"


def test_cantilever_static_agrees_with_opensees():
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=10.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": _steel()},
        sections={"COL": _section(2.0e-3, 1.0e-3)},
        frame_elements={"1": _frame("1", "2", 1)},
        area_elements={},
        frame_assignments={"1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0)},
        frame_dist_loads=[],
        joint_loads=[JointLoad(pattern="LAT", node_id="2", fx=P)],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )
    os_result, pn_result = _run_both(sap)
    _assert_displacements_agree(os_result["nodal_displacements"], pn_result["nodal_displacements"])
    _assert_reactions_agree(os_result["reactions"], pn_result["reactions"])


def test_two_story_column_static_agrees_with_opensees():
    # Two members in series (intermediate node) under two lateral loads.
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=5.0),
            "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=10.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": _steel()},
        sections={"COL": _section(2.0e-3, 1.0e-3)},
        frame_elements={"1": _frame("1", "2", 1), "2": _frame("2", "3", 2)},
        area_elements={},
        frame_assignments={"1": "COL", "2": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0)},
        frame_dist_loads=[],
        joint_loads=[
            JointLoad(pattern="LAT", node_id="2", fx=P),
            JointLoad(pattern="LAT", node_id="3", fx=P),
        ],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )
    os_result, pn_result = _run_both(sap)
    _assert_displacements_agree(os_result["nodal_displacements"], pn_result["nodal_displacements"])
    _assert_reactions_agree(os_result["reactions"], pn_result["reactions"])


def test_cantilever_modal_period_agrees_with_opensees():
    # Massless column (unit_weight negligible) + a tip point mass → a true SDOF,
    # so the fundamental sway period is exact and identical for lumped (OpenSees)
    # and load-derived lumped (PyNite) mass.
    import math

    import openseespy.opensees as ops

    m = 1.0e5  # tip mass (kg)
    I_sec = 1.0e-3
    L = 10.0
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=L),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={
            "Steel": Material(
                name="Steel",
                type="Steel",
                E_mod=E,
                G_mod=E / 2.6,
                nu=0.3,
                unit_weight=1e-9,
                Fy=2.5e8,
            )
        },
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                A=A,
                I33=I_sec,
                I22=I_sec,
                J=1e-5,
            )
        },
        frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
        area_elements={},
        frame_assignments={"1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={},
        frame_dist_loads=[],
        joint_loads=[],
        mass_sources={},
        added_masses={"2": m},
        units={"F": "N", "L": "m", "T": "C"},
    )
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    ab.build_domain()
    os_modal = ab.run_modal_analysis(num_modes=2, print_results=False)
    pn_modal = run_modal_pynite(mesh, num_modes=2, masses={"2": m}, mass_direction="X")
    ops.wipe()

    T_expected = 2.0 * math.pi * math.sqrt(m * L**3 / (3.0 * E * I_sec))
    assert os_modal["periods"][0] == pytest.approx(T_expected, rel=1e-4)
    assert pn_modal["periods"][0] == pytest.approx(T_expected, rel=1e-4)
    assert pn_modal["periods"][0] == pytest.approx(os_modal["periods"][0], rel=1e-4)


def test_distributed_mass_modal_agrees_with_opensees_lumped():
    # A realistic two-story column whose mass comes from member self-weight.
    # OpenSees lumps it to the nodes (compute_seismic_masses); PyNite is fed the
    # *same* lumped masses as nodal loads with its own self-mass zeroed, so the
    # two diagonal mass matrices are identical and the first sway period matches.
    import openseespy.opensees as ops

    L = 5.0
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=L),
            "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=2.0 * L),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={
            "Steel": Material(
                name="Steel",
                type="Steel",
                E_mod=E,
                G_mod=E / 2.6,
                nu=0.3,
                unit_weight=77000.0,
                Fy=2.5e8,  # steel weight density (N/m³)
            )
        },
        sections={
            "COL": Section(
                name="COL", shape="I/Wide Flange", material="Steel", A=A, I33=1e-3, I22=1e-3, J=1e-5
            )
        },
        frame_elements={
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2"),
            "2": FrameElement(elem_id="2", elem_tag=2, node_i="2", node_j="3"),
        },
        area_elements={},
        frame_assignments={"1": "COL", "2": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={},
        frame_dist_loads=[],
        joint_loads=[],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    ab.build_domain()
    masses = ab.compute_seismic_masses()  # {node_id: lumped translational mass}
    os_modal = ab.run_modal_analysis(num_modes=6, print_results=False)
    pn_modal = run_modal_pynite(mesh, num_modes=6, masses=masses, mass_direction="X")
    ops.wipe()

    # Identical lumped mass + identical stiffness → the whole spectrum matches
    # (two degenerate sway modes, their second pair, and the two axial modes).
    _assert_spectra_agree(os_modal["periods"], pn_modal["periods"])
