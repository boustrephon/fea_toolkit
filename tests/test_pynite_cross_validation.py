"""Cross-validation: OpenSees vs PyNite on the *same* frozen MeshModel.

Run in an env with both openseespy and PyNiteFEA (Python ≥ 3.11), e.g.::

    source "$VENV/bin/activate" && python -m pytest tests/test_pynite_cross_validation.py -q

This is the QA payoff of the PyNite backend: two independently-written solvers
must agree on static displacements and reactions for an identical topology.
"""

import pytest

opensees = pytest.importorskip("openseespy")
Pynite = pytest.importorskip("Pynite")

import openseespy.opensees as ops


@pytest.fixture(autouse=True)
def _wipe_opensees():
    """Guarantee a clean OpenSees domain after every test, even on failure.

    Several tests drive OpenSees in-process; without a teardown wipe a failing
    assertion (or solver raise) would leak OpenSees global state into the next
    test.
    """
    yield
    ops.wipe()


from fea_toolkit.model.sap_data import (
    FrameDistributedLoad,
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
    ab.compute_seismic_masses()  # include the configured tip mass in the modal solve
    os_modal = ab.run_modal_analysis(num_modes=2, print_results=False)
    pn_modal = run_modal_pynite(mesh, num_modes=2, masses={"2": m}, mass_direction="X")
    ops.wipe()

    T_expected = 2.0 * math.pi * math.sqrt(m * L**3 / (3.0 * E * I_sec))
    assert os_modal["periods"][0] == pytest.approx(T_expected, rel=1e-4)
    assert pn_modal["periods"][0] == pytest.approx(T_expected, rel=1e-4)
    assert pn_modal["periods"][0] == pytest.approx(os_modal["periods"][0], rel=1e-4)


def test_modal_four_mode_request_ignores_stabilization_mass():
    """A four-mode tip-mass request reports only physical translational modes.

    The tip mass populates the three translational DOFs only; the three
    rotational DOFs carry PyNite's tiny stabilization mass, whose modes must not
    be reported when more modes are requested than physical mass DOFs exist.
    """
    import openseespy.opensees as ops

    from fea_toolkit.opensees.preprocessor import preprocess_model

    m = 1.0e5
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
                name="COL", shape="I/Wide Flange", material="Steel", A=A, I33=1e-3, I22=1e-3, J=1e-5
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
    pn = run_modal_pynite(mesh, num_modes=4, masses={"2": m}, mass_direction="X")
    ops.wipe()
    # Only the 3 physical translational DOFs carry mass; the rotational DOFs'
    # stabilization-mass modes are not reported.
    assert len(pn["periods"]) == 3
    assert pn["num_modes"] == 3


def test_member_roll_delta_matches_pynite_basis_at_origin_and_translated():
    """The roll offset tracks PyNite's translation-dependent near-vertical basis.

    PyNite's ``Member3D.T()`` classifies a near-vertical member against absolute
    coordinates, so the same leaning member uses a different branch at the origin
    than far away; ``_member_roll_delta`` must reproduce that so a positive
    LocalZ load points the same way in both cases.
    """
    import numpy as np
    from Pynite import FEModel3D

    from fea_toolkit.model.geometry import get_local_axes
    from fea_toolkit.pynite.builder import _member_roll_delta, to_pynite_point

    for offset in (0.0, 1e6):
        i_xyz = (offset, 0.0, 0.0)
        j_xyz = (offset + 1e-3, 0.0, 10.0)
        axis = np.array(
            [j_xyz[0] - i_xyz[0], j_xyz[1] - i_xyz[1], j_xyz[2] - i_xyz[2]], dtype=float
        )
        _vx, _vy, vz = get_local_axes(axis, 0.0)  # CSI local-3 (Z-up)
        delta = _member_roll_delta(i_xyz, j_xyz)
        model = FEModel3D()
        model.add_node("1", *to_pynite_point(*i_xyz))
        model.add_node("2", *to_pynite_point(*j_xyz))
        model.add_material("Steel", 2e11, 7.7e10, 0.3, 0.0, 2.5e8)
        model.add_section("S", 0.1, 1e-3, 2e-3, 1e-5)
        model.add_member("M1", "1", "2", "Steel", "S", rotation=delta)
        pn_z = np.array(model.members["M1"].T()[2, 0:3])  # PyNite local-3 (Y-up)
        pn_z_fea = np.array([pn_z[0], -pn_z[2], pn_z[1]])  # back to Z-up
        assert float(np.dot(pn_z_fea, vz)) == pytest.approx(1.0, abs=1e-9)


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
    assert len(os_modal["periods"]) == 6
    assert len(pn_modal["periods"]) == 6
    _assert_spectra_agree(os_modal["periods"], pn_modal["periods"])


_FORCE_KEYS = (
    "fx_i",
    "fy_i",
    "fz_i",
    "mx_i",
    "my_i",
    "mz_i",
    "fx_j",
    "fy_j",
    "fz_j",
    "mx_j",
    "my_j",
    "mz_j",
)


def _element_forces_both(sap):
    """OpenSees and PyNite element forces for one lateral-load pattern."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.preprocessor import preprocess_model

    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})
    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    ab.build_domain()
    ab.run_static_analysis(pattern_scales={"LAT": 1.0})
    os_ef = ab.static_element_force_arrays()
    ops.wipe()
    pn_ef = run_static_pynite(mesh, {"LAT": 1.0})["element_forces"]
    return os_ef, pn_ef


def _assert_element_forces_agree(os_ef, pn_ef):
    for key in _FORCE_KEYS:
        assert pn_ef[key] == pytest.approx(os_ef[key], rel=1e-4, abs=1e-9), key


def test_vertical_column_element_forces_agree_with_opensees():
    # An upward-vertical cantilever exercises the orientation offset between
    # PyNite's and CSI's vertical-member local-axis conventions (the builder
    # passes rotation = angle + delta so the two local bases align).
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
    _assert_element_forces_agree(*_element_forces_both(sap))


def test_horizontal_beam_element_forces_agree_with_opensees():
    # A horizontal beam (no vertical-member special case) must map 1:1.
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=10.0, y=0.0, z=0.0),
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
        joint_loads=[JointLoad(pattern="LAT", node_id="2", fz=P)],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )
    _assert_element_forces_agree(*_element_forces_both(sap))


_SUMMARY_KEYS = ("fx", "fy", "fz", "mx", "my", "mz")


def _self_weight_and_lateral_model():
    """A vertical column with self-weight (DEAD) and a lateral joint load (LAT)."""
    return SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=10.0),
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
                Fy=2.5e8,
            )
        },
        sections={"COL": _section(2.0e-3, 1.0e-3)},
        frame_elements={"1": _frame("1", "2", 1)},
        area_elements={},
        frame_assignments={"1": "COL"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={
            "DEAD": LoadPattern(name="DEAD", pattern_type="DEAD", self_weight_factor=1.0),
            "LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0.0),
        },
        frame_dist_loads=[],
        joint_loads=[JointLoad(pattern="LAT", node_id="2", fx=P)],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )


def test_applied_load_totals_match_opensees():
    """The PyNite applied-load account matches the OpenSees builder's."""
    import openseespy.opensees as ops

    from fea_toolkit.analysis.linear import _applied_load_totals
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import applied_load_totals

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    ab.build_domain()
    ab.create_loads()
    os_totals = _applied_load_totals(ab)
    ops.wipe()

    pn = applied_load_totals(mesh)
    assert set(pn) == set(os_totals)
    for pname in pn:
        for comp in _SUMMARY_KEYS:
            assert pn[pname][comp] == pytest.approx(os_totals[pname][comp], rel=1e-6, abs=1e-9), (
                pname,
                comp,
            )


def test_run_static_pynite_cases_solves_and_summarizes():
    """The per-case PyNite solver returns the ``run_case_set`` result shape."""
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite_cases

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    result = run_static_pynite_cases(sap, mesh, {"DEAD": {"DEAD": 1.0}, "LAT": {"LAT": 1.0}})
    assert result["cases"] == ["DEAD", "LAT"]
    assert result["failed"] == []
    assert result["cancelled"] is False
    assert result["unreduced"] == []

    # Per-case summaries: applied force balances the summed base reaction.
    assert [s["analysis"] for s in result["summaries"]] == ["DEAD", "LAT"]
    for summary in result["summaries"]:
        for comp in ("fx", "fy", "fz"):
            assert summary["applied"][comp] == pytest.approx(
                -summary["summed"][comp], rel=1e-4, abs=1e-9
            ), (summary["analysis"], comp)

    # Archive carries per-case displacements and frame forces.
    assert "static/DEAD/node_dx" in result["arrays"]
    assert "static/DEAD/fx_i" in result["arrays"]
    assert "static/LAT/node_dx" in result["arrays"]
    assert "static/LAT/mz_i" in result["arrays"]


def test_span_loads_agree_with_opensees():
    """The PyNite archive records the same span-load block as OpenSees."""
    import openseespy.opensees as ops

    from fea_toolkit.io.results_repository import NpzResultsRepository
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite_cases

    # A weightless horizontal beam under a full-span uniform gravity load.
    sap = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=5.0, y=0.0, z=0.0),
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
        load_patterns={
            "DEAD": LoadPattern(name="DEAD", pattern_type="Other", self_weight_factor=0)
        },
        frame_dist_loads=[
            FrameDistributedLoad(
                pattern="DEAD",
                frame_id="1",
                direction="Gravity",
                load_type="Force",
                shape="Uniform",
                val_a=1000.0,
                val_b=1000.0,
                rdist_a=0.0,
                rdist_b=1.0,
                dist_a=0.0,
                dist_b=5.0,
            )
        ],
        joint_loads=[],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    # OpenSees records the element-local, case-scaled trapezoid.
    ops.wipe()
    ab = AnalysisBuilder(mesh, {})
    os_result = ab.run_static_analysis(pattern_scales={"DEAD": 1.0})
    ops.wipe()

    # The PyNite archive records the same block.
    pn = run_static_pynite_cases(sap, mesh, {"DEAD": {"DEAD": 1.0}})
    assert "static/DEAD/span_load_frame_sap_id" in pn["arrays"]

    os_records = os_result["span_loads"]
    pn_records = NpzResultsRepository(pn["arrays"]).span_loads("DEAD")
    os_by_frame: dict = {}
    for rec in os_records:
        os_by_frame.setdefault(rec["frame_id"], []).append(rec)
    assert set(os_by_frame) == set(pn_records)
    for frame_id, os_list in os_by_frame.items():
        # The uniform full-span load records exactly one span-load block per
        # backend — a duplicate (or a four-segment decomposition) would otherwise
        # collapse silently under ``[0]`` indexing.
        assert len(os_list) == 1, (
            f"OpenSees recorded {len(os_list)} span-load records for {frame_id}"
        )
        pn_list = pn_records[frame_id]
        assert len(pn_list) == 1, f"PyNite recorded {len(pn_list)} span-load records for {frame_id}"
        os_rec = os_list[0]
        pn_rec = pn_list[0]
        for key in ("a", "b", "wx_a", "wy_a", "wz_a", "wx_b", "wy_b", "wz_b"):
            assert pn_rec[key] == pytest.approx(os_rec[key], rel=1e-6, abs=1e-9), (frame_id, key)


def test_pynite_unsupported_lists_unmodellable_specs():
    """Shells/quads and springs are now supported; the remaining gaps are flagged."""
    from types import SimpleNamespace

    from fea_toolkit.pynite.runtime import pynite_unsupported

    mesh = SimpleNamespace(
        offset_rigid_links=[("r1", "n1", "n2", 1)],
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[3.0],
        area_elements={},
    )
    reasons = pynite_unsupported(mesh, None)
    assert "member end offsets" in reasons
    assert "rigid diaphragms" in reasons

    # A 3-node (triangular) area is flagged — PyNite's Tri3D is a stub.
    tri = SimpleNamespace(
        offset_rigid_links=[],
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[],
        area_elements={
            "T1": SimpleNamespace(
                node_ids=["1", "2", "3"], inactive=False, opening=False, null=False
            )
        },
    )
    assert "triangular area elements" in pynite_unsupported(tri, None)

    # A mesh carrying offsets only in the ``frame_end_offsets`` (jntOffset)
    # representation is flagged too — PyniteBuilder applies neither form.  An
    # all-zero frame-end-offset record is inert and does not flag the backend.
    from fea_toolkit.model.sap_data import FrameEndOffset

    end_offsets = SimpleNamespace(
        offset_rigid_links=[],
        frame_end_offsets={"1": FrameEndOffset(end_i=1.0)},
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[],
        area_elements={},
    )
    assert "member end offsets" in pynite_unsupported(end_offsets, None)

    zero_offsets = SimpleNamespace(
        offset_rigid_links=[],
        frame_end_offsets={"1": FrameEndOffset()},
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[],
        area_elements={},
    )
    assert pynite_unsupported(zero_offsets, None) == []

    # A bare frame-only mesh is fully supported (no reasons).
    ok = SimpleNamespace(
        offset_rigid_links=[],
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[],
        area_elements={},
    )
    assert pynite_unsupported(ok, None) == []


def test_run_static_pynite_refuses_member_end_offsets():
    """An unmodellable spec must fail fast with a clear reason, not silently drop."""
    from types import SimpleNamespace

    from fea_toolkit.pynite.runner import run_static_pynite_cases

    mesh = SimpleNamespace(offset_rigid_links=[("r1", "n1", "n2", 1)])
    with pytest.raises(RuntimeError, match="member end offsets"):
        run_static_pynite_cases(None, mesh, {"DEAD": {"DEAD": 1.0}})


def _shell_wall_model():
    """A vertical 4-node wall (a quad shell), fixed at its two base nodes."""
    from fea_toolkit.model.sap_data import AreaElement, ShellSection

    return SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=5.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=5.0, y=0.0, z=3.0),
            "4": Node(node_id="4", node_tag=4, x=0.0, y=0.0, z=3.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1]), "2": Restraint([1, 1, 1, 1, 1, 1])},
        materials={
            "Conc": Material(
                name="Conc",
                type="Concrete",
                E_mod=3e10,
                G_mod=1.25e10,
                nu=0.2,
                unit_weight=0.0,
                Fy=0.0,
            )
        },
        sections={"SLAB": ShellSection(shape="Shell", name="SLAB", material="Conc", thickness=0.3)},
        frame_elements={},
        area_elements={
            "A1": AreaElement(
                area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"], thickness=0.3
            )
        },
        area_assignments={"A1": "SLAB"},
        frame_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0)},
        frame_dist_loads=[],
        joint_loads=[JointLoad(pattern="LAT", node_id="4", fy=P)],
        mass_sources={},
        units={"F": "N", "L": "m", "T": "C"},
    )


def test_shell_wall_solves_via_pynite():
    """A 4-node shell is mapped to a PyNite quad and solves (no refusal)."""
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite_cases

    sap = _shell_wall_model()
    mesh = preprocess_model(sap, {"create_shells": True, "element_type": "elasticBeamColumn"})

    result = run_static_pynite_cases(sap, mesh, {"LAT": {"LAT": 1.0}})
    assert result["cases"] == ["LAT"]
    assert result["failed"] == []
    # Applied +Y load balances the summed base reaction.
    summary = result["summaries"][0]
    assert summary["applied"]["fy"] == pytest.approx(-summary["summed"]["fy"], rel=1e-4)


def test_nodal_spring_stiffens_the_tip():
    """A nodal (soil) spring is mapped to a PyNite support spring."""
    from fea_toolkit.model.mesh_model import NodalSpring
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    free = run_static_pynite(mesh, {"LAT": 1.0})["nodal_displacements"]["2"][0]

    mesh.point_springs = [NodalSpring(node_id="2", stiffness=[5.0e6, 0, 0, 0, 0, 0])]
    sprung = run_static_pynite(mesh, {"LAT": 1.0})["nodal_displacements"]["2"][0]

    assert sprung < free  # the spring resists the lateral load


def test_run_static_verb_announces_the_solver():
    """The ``run_static`` verb logs which engine the backend resolution picked."""
    from fea_toolkit.io.log import PipelineLog
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.workflow import Recipe, run_recipe
    from fea_toolkit.workflow.steps import Step

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    log = PipelineLog(collect=True, _stdout=False)
    recipe = Recipe(
        steps=[
            Step(verb="run_static", params={"backend": "pynite", "cases": {"LAT": {"LAT": 1.0}}})
        ]
    )
    run_recipe(recipe, sap, model=mesh, pipeline_log=log)

    solver_msgs = [e["msg"] for e in log._entries if e["msg"].startswith("Solver:")]
    assert solver_msgs == ["Solver: PyNiteFEA"]


def test_spring_supported_node_reaction_is_extracted():
    """A node supported only by a nodal spring contributes a reaction."""
    from fea_toolkit.model.mesh_model import NodalSpring
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})
    mesh.point_springs = [NodalSpring(node_id="2", stiffness=[5.0e6, 0, 0, 0, 0, 0])]

    result = run_static_pynite(mesh, {"LAT": 1.0})
    # Node 2 carries a spring reaction even though it is not in ``restraints``.
    assert "2" in result["reactions"]
    assert abs(result["reactions"]["2"]["fx"]) > 0.0


def test_run_static_pynite_cases_cancels_before_solve(monkeypatch):
    """Cancellation after registration skips the solver and reports cancelled."""
    from Pynite import FEModel3D

    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_static_pynite_cases

    sap = _self_weight_and_lateral_model()
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    # Spy on the built model's solver so we can prove the solve was skipped.
    solves = []
    real_analyze = FEModel3D.analyze_linear

    def spy_analyze(self):
        solves.append(1)
        return real_analyze(self)

    monkeypatch.setattr(FEModel3D, "analyze_linear", spy_analyze)

    calls = []

    def should_cancel():
        calls.append(1)
        return len(calls) > 2  # False during the two registrations, True before solve

    result = run_static_pynite_cases(
        sap,
        mesh,
        {"DEAD": {"DEAD": 1.0}, "LAT": {"LAT": 1.0}},
        should_cancel=should_cancel,
    )
    assert result["cancelled"] is True
    assert result["cases"] == []  # no extraction happened → the solve was skipped
    assert result["failed"] == []
    assert solves == []  # analyze_linear was never called


def test_modal_empty_masses_dict_selects_lumped_path():
    """An empty masses dict is a supplied source, not a self-mass fallback."""
    from fea_toolkit.opensees.preprocessor import preprocess_model
    from fea_toolkit.pynite.runner import run_modal_pynite

    sap = _self_weight_and_lateral_model()  # has a DEAD self-weight pattern
    mesh = preprocess_model(sap, {"element_type": "elasticBeamColumn"})

    # ``masses={}`` selects the lumped path (no member self-mass), so PyNite
    # finds no mass terms and raises rather than silently using self-mass.
    with pytest.raises(Exception, match=r"[Mm]assless"):
        run_modal_pynite(mesh, num_modes=2, masses={}, mass_direction="X")


def test_pynite_unsupported_skips_loads_only_areas():
    """Loads-only panels are never mapped to quads, so they are not flagged."""
    from types import SimpleNamespace

    from fea_toolkit.pynite.runtime import pynite_unsupported

    mesh = SimpleNamespace(
        offset_rigid_links=[],
        wall_elements={},
        panel_zones={},
        diaphragm_levels=[],
        area_elements={
            "T1": SimpleNamespace(
                node_ids=["1", "2", "3"], inactive=False, opening=False, null=False
            )
        },
        loads_only_area_ids={"T1"},
    )
    assert pynite_unsupported(mesh, None) == []
