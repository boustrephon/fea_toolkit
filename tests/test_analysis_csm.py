"""Tests for analysis wiring: pushover, CQC, and RS base reactions.

Builder / preprocessor integration tests.  Pure-model unit tests live in
their mirror files (``test_csm.py``, ``test_buckling.py``,
``test_sap_data.py``, ``test_parser.py``, ``test_geometry_core_frames.py``).
"""

import math

import pytest

from fea_toolkit.model.sap_data import (
    AreaElement,
    AreaMesh,
    FrameDistributedLoad,
    FrameElement,
    FrameEndOffset,
    ISection,
    LoadPattern,
    Material,
    Node,
    PipeSection,
    Restraint,
    SAPModelData,
    Section,
    ShellSection,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

# ============================================================================
# Pushover analysis tests
# ============================================================================


def _make_pushover_ab(md):
    """Create a pre-built AnalysisBuilder for pushover tests."""
    cfg = {"element_type": "elasticBeamColumn", "split_elements": False, "verbose": False}
    mesh_model = preprocess_model(md, cfg)
    ab = AnalysisBuilder(mesh_model, cfg)
    ab.build_domain()
    return ab


class TestPushoverBuild:
    """Tests for pushover analysis via AnalysisBuilder."""

    @pytest.fixture
    def cantilever_model(self):
        """A simple 2‑node cantilever for fast pushover testing."""
        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=5),
        }
        restraints = {"1": Restraint([1, 1, 1, 1, 1, 1])}
        materials = {
            "Steel": Material(name="Steel", type="Steel", E_mod=2e11, unit_weight=77000),
        }
        sections = {
            "UB100": ISection(
                name="UB100",
                shape="I/Wide Flange",
                material="Steel",
                A=0.01,
                I33=1e-4,
                I22=1e-5,
                J=1e-6,
                depth=0.1,
                bf=0.06,
                tf=0.008,
                tw=0.005,
            ),
        }
        frames = {
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2"),
        }
        load_patterns = {
            "DEAD": LoadPattern(name="DEAD", pattern_type="DEAD", self_weight_factor=1),
            "WIND": LoadPattern(name="WIND", pattern_type="WIND", self_weight_factor=0),
        }
        frame_dist_loads = [
            FrameDistributedLoad(
                pattern="WIND",
                frame_id="1",
                direction="X",
                load_type="Force",
                shape="Uniform",
                val_a=1000,
                val_b=1000,
                rdist_a=0,
                rdist_b=1,
                dist_a=0,
                dist_b=5,
            ),
        ]
        return SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=materials,
            sections=sections,
            frame_elements=frames,
            area_elements={},
            frame_assignments={"1": "UB100"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            load_patterns=load_patterns,
            frame_dist_loads=frame_dist_loads,
        )

    def test_returns_expected_keys(self, cantilever_model):
        """Result dict has all required keys (pattern type)."""
        b = _make_pushover_ab(cantilever_model)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="pattern",
            lateral_pattern_name="WIND",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        for key in (
            "step",
            "control_disp",
            "base_shear",
            "status",
            "control_node",
            "dof",
            "lateral_load_type",
        ):
            assert key in results
        assert results["lateral_load_type"] == "pattern"

    def test_gravity_base_shear_zero(self, cantilever_model):
        """After gravity alone, lateral base shear ≈ 0."""
        b = _make_pushover_ab(cantilever_model)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="pattern",
            lateral_pattern_name="WIND",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        # Note: initial base_shear includes gravity reaction
        assert abs(results["base_shear"][0]) < 3000.0

    def test_cantilever_pushover_pattern_monotonic(self, cantilever_model):
        """Cantilever with fiber sections: monotonic base shear (pattern)."""
        b = _make_pushover_ab(cantilever_model)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="pattern",
            lateral_pattern_name="WIND",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=10,
            print_progress=False,
        )
        assert len(results["control_disp"]) == 11
        assert results["status"][-1] == 0, "Last step failed"
        shears = [abs(v) for v in results["base_shear"]]
        assert all(shears[i] <= shears[i + 1] for i in range(len(shears) - 1)), "Not monotonic"
        assert abs(results["control_disp"][-1] - 0.1) < 0.01

    def test_uniform_pattern_returns_keys(self, cantilever_model):
        """Uniform pattern returns expected keys."""
        b = _make_pushover_ab(cantilever_model)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        for key in ("step", "control_disp", "base_shear", "status", "control_node", "dof"):
            assert key in results
        assert results["lateral_load_type"] == "uniform"

    def test_triangular_pattern_returns_keys(self, cantilever_model):
        """Triangular pattern returns expected keys."""
        b = _make_pushover_ab(cantilever_model)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="triangular",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        for key in ("step", "control_disp", "base_shear", "status", "control_node", "dof"):
            assert key in results

    def test_invalid_lateral_load_type_raises(self, cantilever_model):
        """Invalid lateral_load_type raises ValueError."""
        b = _make_pushover_ab(cantilever_model)
        import pytest

        with pytest.raises(ValueError, match="Unknown lateral_load_type"):
            b.run_pushover_analysis(
                gravity_patterns={"DEAD": 1.0},
                lateral_load_type="wind",
                lateral_direction="X",
                control_node_tag=2,
                max_disp=0.1,
                num_steps=5,
                print_progress=False,
            )

    def test_pattern_requires_name(self, cantilever_model):
        """pattern type without lateral_pattern_name raises ValueError."""
        b = _make_pushover_ab(cantilever_model)
        import pytest

        with pytest.raises(ValueError, match="lateral_pattern_name is required"):
            b.run_pushover_analysis(
                gravity_patterns={"DEAD": 1.0},
                lateral_load_type="pattern",
                lateral_direction="X",
                control_node_tag=2,
                max_disp=0.1,
                num_steps=5,
                print_progress=False,
            )

    def test_pushover_via_two_stage_path(self, cantilever_model):
        """Pushover returns correct keys through the two-stage path."""
        b = _make_pushover_ab(cantilever_model)
        b.compute_seismic_masses()
        b.run_modal_analysis(num_modes=1, print_results=False)
        b.extract_mode_shapes(1)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.3,
            num_steps=5,
            print_progress=False,
        )
        for key in (
            "step",
            "control_disp",
            "base_shear",
            "status",
            "gravity_displacements",
            "control_node",
            "dof",
            "lateral_load_type",
        ):
            assert key in results, f"Missing key: {key}"
        assert (
            len(results["step"])
            == len(results["control_disp"])
            == len(results["base_shear"])
            == len(results["status"])
        )
        assert results["step"][0] == 0  # gravity step recorded
        assert results["control_node"] == 2
        assert results["dof"] == 1  # X direction

    def test_pushover_uniform_via_two_stage(self, cantilever_model):
        """Uniform pushover produces non-zero base shear through two-stage."""
        b = _make_pushover_ab(cantilever_model)
        b.compute_seismic_masses()
        b.run_modal_analysis(num_modes=1, print_results=False)
        b.extract_mode_shapes(1)
        results = b.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.3,
            num_steps=5,
            print_progress=False,
        )
        # Base shears should be non-zero (cantilever fixed at base, push at top)
        assert any(abs(v) > 0 for v in results["base_shear"]), (
            "Expected non-zero base shear in at least one step"
        )
        # Displacement should increase monotonically
        assert all(
            results["control_disp"][i] <= results["control_disp"][i + 1]
            for i in range(len(results["control_disp"]) - 1)
        ), "Control displacement should be monotonic"


# ============================================================================
# HingeRadau beam integration tests
# ============================================================================


class TestHingeRadauIntegration:
    """Tests for :func:`compute_hinge_length`."""

    def test_hinge_length_i_section(self):
        """ISection depth → Lp = 0.5 * depth."""
        from fea_toolkit.model.checks import compute_hinge_length

        md = SAPModelData(
            nodes={},
            restraints={},
            materials={},
            sections={},
            frame_elements={},
            area_elements={},
            frame_assignments={},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
        )
        md.sections["UB300"] = ISection(
            name="UB300",
            shape="I/Wide Flange",
            material="Steel",
            depth=0.3,
            bf=0.15,
            tf=0.01,
            tw=0.006,
            A=8e-3,
            I33=1.2e-4,
            I22=4e-5,
            J=2e-6,
        )
        Lp = compute_hinge_length(md.sections["UB300"], 10.0)
        assert abs(Lp - 0.15) < 0.01  # 0.5 * 0.3

    def test_hinge_length_pipe_section(self):
        """Pipe OD → Lp = 0.5 * OD."""
        from fea_toolkit.model.checks import compute_hinge_length

        md = SAPModelData(
            nodes={},
            restraints={},
            materials={},
            sections={},
            frame_elements={},
            area_elements={},
            frame_assignments={},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
        )
        md.sections["PIP4"] = PipeSection(
            name="PIP4",
            shape="Pipe",
            material="Steel",
            od=0.1143,
            t=0.006,
            A=2e-3,
            I33=3e-6,
            I22=3e-6,
            J=1e-6,
        )
        Lp = compute_hinge_length(md.sections["PIP4"], 10.0)
        assert abs(Lp - 0.05715) < 0.001  # 0.5 * 0.1143

    def test_hinge_length_fallback(self):
        """Unknown section → Lp = 0.1 * L."""
        from fea_toolkit.model.checks import compute_hinge_length

        md = SAPModelData(
            nodes={},
            restraints={},
            materials={},
            sections={},
            frame_elements={},
            area_elements={},
            frame_assignments={},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
        )
        md.sections["GENERIC"] = Section(
            name="GENERIC",
            shape="NA",
            material="Steel",
            A=1e-2,
            I33=1e-4,
            I22=1e-4,
            J=1e-6,
        )
        Lp = compute_hinge_length(md.sections["GENERIC"], 8.0)
        assert abs(Lp - 0.8) < 0.01  # 0.1 * 8.0


# ============================================================================
# Builder integration tests: frame end offsets + area meshing
# ============================================================================


class TestBuilderFrameEndOffsets:
    """Verify frame end offsets are applied during build()."""

    @pytest.fixture
    def offset_model(self):
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 6.0, 0.0, 0.0),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2e11)}
        secs = {
            "UB300": Section("UB300", "I/Wide Flange", "Steel", A=0.01, I33=1e-4, I22=1e-5, J=1e-6),
        }
        frames = {"1": FrameElement("1", 10, "1", "2")}
        return SAPModelData(
            nodes=nodes,
            restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
            materials=mats,
            sections=secs,
            frame_elements=frames,
            area_elements={},
            frame_assignments={"1": "UB300"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            frame_end_offsets={"1": FrameEndOffset(0.3, 0.4)},
        )

    def test_offset_nodes_created_in_opensees(self, offset_model):
        """Offset nodes are created at correct positions."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "use_elastic_sections": True, "rigid_offset_method": "beam"}
        mm = preprocess_model(offset_model, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            # Offset nodes: I-end offset=0.3, J-end offset=0.4
            # Element from (0,0,0) → (6,0,0), length 6
            # I-end offset node at: (0 + 0.3, 0, 0) = (0.3, 0, 0)
            # J-end offset node at: (6 - 0.4, 0, 0) = (5.6, 0, 0)
            assert "1_off_i" in mm.nodes, "I-end offset node missing"
            assert "1_off_j" in mm.nodes, "J-end offset node missing"
            for nid, nd in mm.nodes.items():
                if "_off_i" in nid:
                    coords = list(ops.nodeCoord(nd.node_tag))
                    assert coords == pytest.approx([0.3, 0.0, 0.0], abs=1e-9)
                elif "_off_j" in nid:
                    coords = list(ops.nodeCoord(nd.node_tag))
                    assert coords == pytest.approx([5.6, 0.0, 0.0], abs=1e-9)
        finally:
            ops.wipe()

    def test_rigid_links_recorded(self, offset_model):
        """_offset_rigid_links contains entries after build() (beam fallback)."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "use_elastic_sections": True, "rigid_offset_method": "beam"}
        mm = preprocess_model(offset_model, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            assert len(b._offset_rigid_links) == 2
        finally:
            ops.wipe()

    def test_no_offsets_no_links(self):
        """Zero offsets produce no rigid links."""
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 6.0, 0.0, 0.0),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2e11)}
        secs = {
            "UB300": Section("UB300", "I/Wide Flange", "Steel", A=0.01, I33=1e-4, I22=1e-5, J=1e-6),
        }
        frames = {"1": FrameElement("1", 10, "1", "2")}
        md = SAPModelData(
            nodes=nodes,
            restraints={},
            materials=mats,
            sections=secs,
            frame_elements=frames,
            area_elements={},
            frame_assignments={"1": "UB300"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            frame_end_offsets={"1": FrameEndOffset(0.0, 0.0)},
        )
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "use_elastic_sections": True}
        mm = preprocess_model(md, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            assert len(b._offset_rigid_links) == 0
        finally:
            import openseespy.opensees as ops

            ops.wipe()

    def test_jnt_offset_default_carries_offsets_without_nodes(self, offset_model):
        """Default ``-jntOffset``: offsets carried, no offset nodes / rigid links."""
        import openseespy.opensees as ops

        cfg = {"verbose": False, "use_elastic_sections": True}
        mm = preprocess_model(offset_model, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            # The members keep their reference-line connectivity; the builder
            # emits -jntOffset instead of creating offset nodes / stiff links.
            assert "1_off_i" not in mm.nodes
            assert "1_off_j" not in mm.nodes
            assert len(b._offset_rigid_links) == 0
            assert mm.frame_end_offsets["1"].end_i == pytest.approx(0.3)
            assert mm.frame_end_offsets["1"].end_j == pytest.approx(0.4)
        finally:
            ops.wipe()

    def test_jnt_offset_emitted_in_geom_transf(self, offset_model):
        """``-jntOffset`` is appended to the geomTransf call (global coords)."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees import _elements
        from fea_toolkit.opensees.recorder import RecordingOpenSees

        cfg = {"verbose": False, "use_elastic_sections": True}
        mm = preprocess_model(offset_model, cfg)
        b = AnalysisBuilder(mm, cfg)
        rec = RecordingOpenSees(ops)
        _elements.ops = rec
        try:
            b.build_domain()
        finally:
            _elements.ops = ops
            ops.wipe()

        geom = [a for name, a, _kw in rec.commands if name == "geomTransf"]
        jnt = [a for a in geom if "-jntOffset" in a]
        assert jnt, "no -jntOffset geomTransf recorded"
        call = jnt[0]
        idx = call.index("-jntOffset")
        vals = [float(v) for v in call[idx + 1 : idx + 7]]
        # Member along +X (0 → 6): vx=+X, vy=+Z, vz=-Y.
        # off_i = [+0.3, 0, 0]; off_j = [-0.4, 0, 0].
        assert vals == pytest.approx([0.3, 0.0, 0.0, -0.4, 0.0, 0.0])

    def test_jnt_offset_eleload_over_flexible_length(self):
        """eleLoad spans the shortened flexible length, not the reference line."""
        import openseespy.opensees as ops

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 10.0, 0.0, 0.0),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2e11)}
        secs = {
            "UB300": Section("UB300", "I/Wide Flange", "Steel", A=0.01, I33=1e-4, I22=1e-5, J=1e-6),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
            materials=mats,
            sections=secs,
            frame_elements={"1": FrameElement("1", 10, "1", "2")},
            area_elements={},
            frame_assignments={"1": "UB300"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            # end_i=1 shortens the flexible cantilever to 9 m.
            frame_end_offsets={"1": FrameEndOffset(end_i=1.0, end_j=0.0)},
        )
        cfg = {"verbose": False, "use_elastic_sections": True}
        mm = preprocess_model(md, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            # w = 10 (force/length) in global -Z → local y = -10.
            ops.eleLoad("-ele", 10, "-type", "-beamUniform", -10.0, 0.0, 0.0)
            ops.constraints("Transformation")
            ops.numberer("RCM")
            ops.system("BandGeneral")
            ops.test("NormDispIncr", 1e-8, 30)
            ops.algorithm("Newton")
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            assert ops.analyze(1) == 0
            ops.reactions()
            # Total vertical load = w * flexible length = 10 * 9 = 90.
            # Over the reference line (10 m) it would be 100.
            assert abs(abs(ops.nodeReaction(1, 3)) - 90.0) < 1e-3
        finally:
            ops.wipe()


class TestDistributedMomentLoads:
    """Uniform distributed moments (``UNIFM``) become statically-equivalent end moments."""

    def test_uniform_torsion_moment_lands_as_end_moments(self):
        import openseespy.opensees as ops

        md = SAPModelData(
            nodes={
                "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
                "2": Node(node_id="2", node_tag=2, x=5, y=0, z=0),
            },
            restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
            materials={"Steel": Material(name="Steel", type="Steel", E_mod=2e11, G_mod=8e10)},
            sections={
                "UB100": Section(
                    name="UB100",
                    shape="I/Wide Flange",
                    material="Steel",
                    A=0.01,
                    I33=1e-4,
                    I22=1e-5,
                    J=1e-5,
                )
            },
            frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
            area_elements={},
            frame_assignments={"1": "UB100"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            frame_dist_loads=[
                FrameDistributedLoad(
                    pattern="DEAD",
                    frame_id="1",
                    direction="LocalX",
                    load_type="Moment",
                    shape="Uniform",
                    val_a=100.0,
                    val_b=100.0,
                    rdist_a=0.0,
                    rdist_b=1.0,
                    dist_a=0.0,
                    dist_b=5.0,
                )
            ],
        )
        cfg = {"verbose": False, "use_elastic_sections": True, "split_elements": False}
        mm = preprocess_model(md, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            b.create_loads({"DEAD": 1.0})
            # The Moment branch records the applied nodal-moment total: two
            # equal end moments m·L/2 = 100·5/2 = 250 each → m·L = 500 about X.
            assert b._dist_load_totals["DEAD"]["mx"] == pytest.approx(500.0)
            assert b._dist_load_totals["DEAD"]["fz"] == pytest.approx(0.0)
            assert b._dist_load_totals["DEAD"]["my"] == pytest.approx(0.0)
            assert b._dist_load_totals["DEAD"]["mz"] == pytest.approx(0.0)

            # End-to-end: solve and confirm the fixed-end reaction balances the
            # total applied torque m·L = 500 about X (DOF 4).
            ops.constraints("Transformation")
            ops.numberer("RCM")
            ops.system("BandGeneral")
            ops.test("NormDispIncr", 1e-8, 30)
            ops.algorithm("Newton")
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            assert ops.analyze(1) == 0
            ops.reactions()
            assert abs(ops.nodeReaction(1, 4) + 500.0) < 1e-3
        finally:
            ops.wipe()


class TestBuilderAreaMeshing:
    """Verify area elements are meshed during build()."""

    @pytest.fixture
    def mesh_model(self):
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 12.0, 0.0, 0.0),
            "3": Node("3", 3, 12.0, 8.0, 0.0),
            "4": Node("4", 4, 0.0, 8.0, 0.0),
        }
        mats = {"Concrete": Material("Concrete", "Concrete", E_mod=3e10)}
        secs = {
            "Slab200": ShellSection("Slab200", "Shell", "Concrete", thickness=0.2),
        }
        areas = {"1": AreaElement("1", 10, ["1", "2", "3", "4"])}
        return SAPModelData(
            nodes=nodes,
            restraints={},
            materials=mats,
            sections=secs,
            frame_elements={},
            area_elements=areas,
            frame_assignments={},
            area_assignments={"1": "Slab200"},
            groups={},
            frame_auto_mesh={},
            area_mesh={"1": AreaMesh(auto_mesh=True, max_size=6.0)},
        )

    def test_mesh_creates_sub_areas(self, mesh_model):
        """Preprocessor meshing creates exactly 4 sub-quads (2×2 grid)."""
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "create_shells": True}
        mm = preprocess_model(mesh_model, cfg)
        # Original area should be inactive in the mesh model
        assert mm.area_elements["1"].inactive is True
        # 12×8 quad with max_size=6.0 → ceil(12/6)=2 × ceil(8/6)=2 = 4
        sub_ids = sorted(aid for aid in mm.area_elements if "_sub_" in aid)
        assert len(sub_ids) == 4
        # Sub-areas should all be active
        for sid in sub_ids:
            assert mm.area_elements[sid].inactive is False
        # Section assignment inherited
        for sid in sub_ids:
            assert mm.area_assignments.get(sid) == "Slab200"

    def test_mesh_creates_opensees_nodes(self, mesh_model):
        """Mesh nodes are created at correct grid positions."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "create_shells": True}
        mm = preprocess_model(mesh_model, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            # 2×2 grid → 5 mesh nodes (4 edge midpoints + 1 interior)
            mesh_nodes = {nid: nd for nid, nd in mm.nodes.items() if "_mesh_" in nid}
            assert len(mesh_nodes) == 5
            # Expected coordinates (12×8 rectangle, bilinear grid)
            expected = {
                "1_mesh_0_1": (6.0, 0.0, 0.0),  # edge midpoint
                "1_mesh_1_0": (0.0, 4.0, 0.0),
                "1_mesh_1_1": (6.0, 4.0, 0.0),  # fully interior
                "1_mesh_1_2": (12.0, 4.0, 0.0),
                "1_mesh_2_1": (6.0, 8.0, 0.0),
            }
            for nid, nd in mesh_nodes.items():
                coords = list(ops.nodeCoord(nd.node_tag))
                assert coords == pytest.approx(expected[nid], abs=1e-9), (
                    f"{nid}: expected {expected[nid]}, got {coords}"
                )
        finally:
            ops.wipe()

    def test_no_mesh_no_change(self):
        """Without mesh settings, area elements are unchanged."""
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 12.0, 0.0, 0.0),
            "3": Node("3", 3, 12.0, 8.0, 0.0),
            "4": Node("4", 4, 0.0, 8.0, 0.0),
        }
        mats = {"Concrete": Material("Concrete", "Concrete", E_mod=3e10)}
        secs = {
            "Slab200": ShellSection("Slab200", "Shell", "Concrete", thickness=0.2),
        }
        areas = {"1": AreaElement("1", 10, ["1", "2", "3", "4"])}
        md = SAPModelData(
            nodes=nodes,
            restraints={},
            materials=mats,
            sections=secs,
            frame_elements={},
            area_elements=areas,
            frame_assignments={},
            area_assignments={"1": "Slab200"},
            groups={},
            frame_auto_mesh={},
        )
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"verbose": False, "create_shells": True}
        mm = preprocess_model(md, cfg)
        # No area_mesh config → no subdivision
        assert mm.area_elements["1"].inactive is False
        # No sub-area or mesh node artifacts
        assert not any("_sub_" in aid for aid in mm.area_elements)
        assert not any("_mesh_" in nid for nid in mm.nodes)

    def test_mesh_propagates_edge_restraints(self):
        """Mesh nodes on edges between restrained corners inherit AND of DOFs."""
        from fea_toolkit.model.sap_data import Restraint
        from fea_toolkit.opensees.preprocessor import preprocess_model

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 12.0, 0.0, 0.0),
            "3": Node("3", 3, 12.0, 8.0, 0.0),
            "4": Node("4", 4, 0.0, 8.0, 0.0),
        }
        # Restrain bottom edge (nodes 1,2) — both fully fixed
        # Restrain left edge (nodes 1,4) — one fixed [1,1,1,1,1,1],
        #   the other pinned [1,1,1,0,0,0] → AND should be [1,1,1,0,0,0]
        restraints = {
            "1": Restraint([1, 1, 1, 1, 1, 1]),  # fully fixed
            "2": Restraint([1, 1, 1, 1, 1, 1]),  # fully fixed
            "4": Restraint([1, 1, 1, 0, 0, 0]),  # pinned
        }
        mats = {"Concrete": Material("Concrete", "Concrete", E_mod=3e10)}
        secs = {
            "Slab200": ShellSection("Slab200", "Shell", "Concrete", thickness=0.2),
        }
        areas = {"1": AreaElement("1", 10, ["1", "2", "3", "4"])}
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=mats,
            sections=secs,
            frame_elements={},
            area_elements=areas,
            frame_assignments={},
            area_assignments={"1": "Slab200"},
            groups={},
            frame_auto_mesh={},
            area_mesh={"1": AreaMesh(auto_mesh=True, max_size=6.0)},
        )
        cfg = {"verbose": False, "create_shells": True}
        mm = preprocess_model(md, cfg)
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()

            # Mesh node should exist in MeshModel
            n1 = mm.nodes.get("1_mesh_0_1")  # (6, 0, 0)
            assert n1 is not None, "bottom-edge mesh node missing"

            # Mesh nodes SHOULD appear in MeshModel restraints — the Preprocessor
            # propagates edge restraints into mm.restraints via
            # geometry._propagate_edge_restraints (single source of truth for
            # Tcl export / recorder.py).  The AnalysisBuilder applies them once.
            mesh_ids = {nid for nid in mm.nodes if "_mesh_" in nid}
            restrained_mesh = mesh_ids & set(mm.restraints.keys())
            assert len(restrained_mesh) >= 2, (
                f"expected propagated mesh restraints, got {restrained_mesh}"
            )
            # Bottom edge (1→2): AND of two fully-fixed corners.
            assert mm.restraints["1_mesh_0_1"].dofs == [1, 1, 1, 1, 1, 1]
            # Left edge (1→4): AND of fully-fixed and pinned corners.
            assert mm.restraints["1_mesh_1_0"].dofs == [1, 1, 1, 0, 0, 0]

            # Check the mesh node at (6,0,0) is fixed in OpenSees
            mesh_tag = b._node_tag_from_id("1_mesh_0_1")
            assert mesh_tag is not None
            fixed = ops.getFixedDOFs(int(mesh_tag))
            assert len(fixed) == 6, f"mesh node {mesh_tag} should have 6 fixed DOFs, got {fixed}"

            assert mm.area_elements["1"].inactive, "original area should be inactive after meshing"

        finally:
            ops.wipe()


# ============================================================================
# Mander confinement wiring tests
# ============================================================================


class TestManderConfinementWiring:
    """Mander confinement wiring on concrete section dataclasses.

    Verifies that:
    * ``fiber_confinement()`` returns Mander results when tie data is
      complete and geometrically valid.
    * ``fiber_confinement()`` returns ``None`` (backward compatible) when
      any required tie data is missing, so builders fall back to the
      conventional 1.25–1.3 × f'c heuristic.
    * The computed confined strength is strictly higher than f'c and the
      confined strain higher than the unconfined 0.002.
    """

    def test_rectangular_confined(self):
        from fea_toolkit.model.sap_data import ConcreteRectangularSection

        sec = ConcreteRectangularSection(
            name="CR400",
            shape="Concrete Rectangular",
            material="Concrete",
            A=0.16,
            I33=0.00213,
            I22=0.00213,
            J=0,
            depth=0.4,
            bf=0.4,
            cover=0.04,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.02,
            bot_bar_dia=0.02,
            tie_diameter=0.01,
            tie_spacing=0.1,
            tie_fy=420e6,
        )
        res = sec.fiber_confinement(fc=30e6, tie_fy=420e6)
        assert res is not None
        assert res["fcc"] > 30e6
        assert res["ecc"] > 0.002
        assert res["ecu"] > res["ecc"]

    def test_rectangular_missing_tie_returns_none(self):
        from fea_toolkit.model.sap_data import ConcreteRectangularSection

        sec = ConcreteRectangularSection(
            name="CR400",
            shape="Concrete Rectangular",
            material="Concrete",
            A=0.16,
            I33=0.00213,
            I22=0.00213,
            J=0,
            depth=0.4,
            bf=0.4,
            cover=0.04,
            top_bars=4,
            bot_bars=4,
            top_bar_dia=0.02,
            bot_bar_dia=0.02,
        )
        # No tie data → None (builders use the conventional heuristic)
        assert sec.fiber_confinement(fc=30e6, tie_fy=420e6) is None
        # Partial tie data (no spacing) → None
        sec.tie_diameter = 0.01
        assert sec.fiber_confinement(fc=30e6, tie_fy=420e6) is None

    def test_circular_confined_spiral(self):
        from fea_toolkit.model.sap_data import ConcreteCircularSection

        sec = ConcreteCircularSection(
            name="CC400",
            shape="Concrete Circular",
            material="Concrete",
            A=0.1256,
            I33=0.00126,
            I22=0.00126,
            J=0,
            diameter=0.4,
            cover=0.04,
            bar_count=8,
            bar_dia=0.02,
            tie_diameter=0.01,
            tie_spacing=0.08,
            tie_fy=420e6,
        )
        res = sec.fiber_confinement(fc=30e6, tie_fy=420e6)
        assert res is not None
        assert res["fcc"] > 30e6
        assert res["ecc"] > 0.002

    def test_circular_missing_tie_returns_none(self):
        from fea_toolkit.model.sap_data import ConcreteCircularSection

        sec = ConcreteCircularSection(
            name="CC400",
            shape="Concrete Circular",
            material="Concrete",
            A=0.1256,
            I33=0.00126,
            I22=0.00126,
            J=0,
            diameter=0.4,
            cover=0.04,
            bar_count=8,
            bar_dia=0.02,
        )
        assert sec.fiber_confinement(fc=30e6, tie_fy=420e6) is None


# ============================================================================
# Builder hinge type tests
# ============================================================================


class TestBuilderHingeModel:
    """Lumped plasticity (hinge_model='lumped') integration."""

    def test_default_hinge_model_is_fiber(self):
        """Default config uses fiber (distributed plasticity)."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

        b = AnalysisBuilder.__new__(AnalysisBuilder)
        b.config = {}
        b._set_defaults()
        assert b.config["hinge_model"] == "fiber"

    def test_asce41_hinge_length_steel_beam(self):
        """Steel I-section with depth uses d_b = depth per ASCE 41-17 Eq 10-1.

        An ISection with depth=0.3 m (UB300) gives:
          Lp = 0.08·6.0 + 0.022·300·250/1000 = 2.13 → capped at 0.33·6.0 = 1.98
        """
        from fea_toolkit.model.checks import compute_asce41_hinge_length
        from fea_toolkit.model.sap_data import (
            ISection,
            Material,
            Node,
            SAPModelData,
        )

        nodes = {"1": Node("1", 1, 0, 0, 0), "2": Node("2", 2, 6, 0, 0)}
        mats = {"Steel": Material("Steel", "Steel", E_mod=2e11, Fy=2.5e8)}
        secs = {
            "UB300": ISection(
                name="UB300",
                shape="I/Wide Flange",
                material="Steel",
                depth=0.3,
                bf=0.15,
                tf=0.01,
                tw=0.006,
                A=8e-3,
                I33=1.2e-4,
                I22=4e-5,
                J=2e-6,
            ),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints={},
            materials=mats,
            sections=secs,
            frame_elements={},
            area_elements={},
            frame_assignments={},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
        )
        Lp = compute_asce41_hinge_length(md, "UB300", 6.0)
        # Capped at 0.33 * L = 1.98
        assert Lp == pytest.approx(1.98, abs=0.01)

    def test_lumped_hinge_build_invokes_create_lumped_hinges(self):
        """build_domain() with hinge_model='lumped' exercises _create_lumped_hinges."""
        import openseespy.opensees as ops

        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = make_sample_model()
        mm = preprocess_model(md, {"split_elements": False})
        b = AnalysisBuilder(
            mm,
            {
                "element_type": "elasticBeamColumn",
                "hinge_model": "lumped",
                "verbose": False,
            },
        )
        try:
            b.build_domain()
            node_tags = ops.getNodeTags()
            ele_tags = ops.getEleTags()
            # Original model has 2 nodes + 1 element.
            # Lumped hinges add 2 hinge nodes + 2 zero-length elements.
            assert len(node_tags) >= 4, f"Expected ≥4 nodes, got {node_tags}"
            assert len(ele_tags) >= 3, f"Expected ≥3 elements, got {ele_tags}"
            # equalDOF constraints tie translation DOFs
            # (just verify the model is consistent)
            coords = [ops.nodeCoord(t) for t in (1, 2)]
            assert len(coords) == 2
        finally:
            ops.wipe()

    def test_bilinear_hinge_defaults(self):
        """hinge_backbone defaults to 'asce41'; hardening_ratio to 0.02."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

        b = AnalysisBuilder.__new__(AnalysisBuilder)
        b.config = {}
        b._set_defaults()
        assert b.config["hinge_backbone"] == "asce41"
        assert b.config["hardening_ratio"] == 0.02

    def test_bilinear_hinge_yields_past_my(self):
        """A sway column with hinge_backbone='bilinear' yields past 2·My/L.

        A fixed-fixed sway column (tip translation free, rotation fixed) forms
        plastic hinges at both ends, so its collapse load is ``2·My/L``.  The
        test measures the tip displacement below and above yield and asserts a
        super-linear (post-yield) increase rather than comparing against
        elastic theory.
        """
        import openseespy.opensees as ops

        from fea_toolkit.model.sap_data import (
            FrameElement,
            ISection,
            JointLoad,
            LoadPattern,
            Material,
            Node,
            Restraint,
            SAPModelData,
        )
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        L = 3.0
        Fy = 2.5e8
        Z33 = 1.0e-3
        My = Fy * Z33  # 2.5e5 N·m
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, L),
        }
        restraints = {"1": Restraint([1, 1, 1, 1, 1, 1]), "2": Restraint([0, 1, 1, 1, 1, 1])}
        mats = {"Steel": Material("Steel", "Steel", E_mod=2.0e11, Fy=Fy)}
        secs = {
            "COL": ISection(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                depth=0.3,
                bf=0.15,
                tf=0.01,
                tw=0.006,
                A=8e-3,
                I33=1.2e-4,
                I22=4e-5,
                J=2e-6,
                Z33=Z33,
                Z22=Z33,
            ),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=mats,
            sections=secs,
            frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
            area_elements={},
            frame_assignments={"1": "COL"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
            frame_dist_loads=[],
            joint_loads=[JointLoad(pattern="P1", node_id="2", fx=1.0)],
            units={"F": "N", "L": "m", "T": "C"},
        )
        try:
            mm = preprocess_model(md, {"split_elements": False})
            b = AnalysisBuilder(
                mm,
                {
                    "element_type": "elasticBeamColumn",
                    "hinge_model": "lumped",
                    "hinge_backbone": "bilinear",
                    "verbose": False,
                },
            )
            b.build_domain()
            p_yield = 2.0 * My / L  # fixed-fixed sway collapse load

            # Below yield (0.5·p_yield = My/L): elastic response.
            result_low = b.run_static_analysis(pattern_scales={"P1": 0.5 * p_yield})
            disp_low = result_low["nodal_displacements"]["2"][0]

            # Above yield (1.5·p_yield): run_static_analysis must rebuild the
            # domain by default (rebuild=True) so the high-load run starts from
            # a fresh hinge state rather than a pre-yielded one.
            import inspect

            assert inspect.signature(b.run_static_analysis).parameters["rebuild"].default is True, (
                "run_static_analysis must default to rebuild=True for a fresh domain"
            )
            result_high = b.run_static_analysis(pattern_scales={"P1": 1.5 * p_yield})
            disp_high = result_high["nodal_displacements"]["2"][0]

            # 1.5 / 0.5 = 3× the load.  A yielding response must exceed the
            # elastic 3× prediction by a clear margin (post-yield stiffness
            # falls off), so require at least a 20 % excess over linear scaling.
            assert disp_high > 1.2 * 3.0 * disp_low, (
                f"expected post-yield increase: disp_high={disp_high:.5f} "
                f"vs 3×disp_low={3.0 * disp_low:.5f}"
            )
        finally:
            ops.wipe()


class TestPanelZone:
    """Krawinkler & Gupta panel-zone springs (register §5 Track 1)."""

    def _subassemblage(self, panel_zone):
        from fea_toolkit.model.sap_data import (
            FrameElement,
            ISection,
            JointLoad,
            LoadPattern,
            Material,
            Node,
            Restraint,
            SAPModelData,
        )
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),  # column base
            "2": Node("2", 2, 0.0, 0.0, 3.0),  # joint
            "3": Node("3", 3, 0.0, 0.0, 6.0),  # column top
            "4": Node("4", 4, 4.0, 0.0, 3.0),  # beam tip
        }
        restraints = {
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "2": Restraint([0, 1, 0, 1, 0, 1]),
            "3": Restraint([1, 1, 1, 1, 1, 1]),
            "4": Restraint([1, 1, 1, 1, 1, 1]),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8)}
        sec = {
            "COL": ISection(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                depth=0.3,
                bf=0.15,
                tf=0.01,
                tw=0.006,
                A=8e-3,
                I33=1.2e-4,
                I22=4e-5,
                J=2e-6,
            ),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=mats,
            sections=sec,
            frame_elements={
                "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
                "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
                "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="2", node_j="4"),
            },
            area_elements={},
            frame_assignments={"c1": "COL", "c2": "COL", "b1": "COL"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
            frame_dist_loads=[],
            joint_loads=[JointLoad(pattern="P1", node_id="2", my=1.0)],
            units={"F": "N", "L": "m", "T": "C"},
        )
        pre_cfg = {"split_elements": False}
        if panel_zone:
            pre_cfg["panel_zone_model"] = "krawinkler_gupta"
        mm = preprocess_model(md, pre_cfg)
        cfg = {"element_type": "elasticBeamColumn", "verbose": False}
        return AnalysisBuilder(mm, cfg)

    def test_panel_zone_softens_joint(self):
        """The K&G panel-zone spring adds rotational flexibility at the joint.

        A unit moment applied at the joint rotates it; the panel-zone spring is
        in series with the beam's flexural stiffness, so the joint rotation is
        larger with the panel zone than with a rigid centreline joint.
        """
        from openseespy.opensees import wipe

        wipe()
        try:
            b_ref = self._subassemblage(panel_zone=False)
            b_ref.build_domain()
            ry_ref = b_ref.run_static_analysis(pattern_scales={"P1": 1.0})["nodal_displacements"][
                "2"
            ][4]
        finally:
            wipe()
        wipe()
        try:
            b_pz = self._subassemblage(panel_zone=True)
            b_pz.build_domain()
            ry_pz = b_pz.run_static_analysis(pattern_scales={"P1": 1.0})["nodal_displacements"][
                "2"
            ][4]
        finally:
            wipe()
        assert ry_pz > ry_ref, f"expected softer panel zone: {ry_pz:.6e} vs {ry_ref:.6e}"

    def test_panel_zone_rebuild_is_deterministic(self):
        """Two ``build_domain()`` calls emit identical panel-zone spring tags.

        The panel-zone topology (``*_pz`` nodes and re-pointed beams) is frozen
        on the ``MeshModel`` by the Preprocessor, so rebuilding the same builder
        reproduces the same ``*_pz`` node tags and the same zero-length spring
        element tags — no restore bookkeeping is involved.
        """
        import openseespy.opensees as ops
        from openseespy.opensees import wipe

        wipe()
        try:
            b = self._subassemblage(panel_zone=True)
            b.build_domain()
            pz_nodes_1 = [nid for nid in b.mesh_model.nodes if nid.endswith("_pz")]
            assert pz_nodes_1, "expected at least one *_pz node"

            # The panel-zone zero-length spring couples the joint node and its
            # *_pz node; record its OpenSees element tag before rebuilding.
            joint_tag = b.mesh_model.nodes["2"].node_tag
            pz_tag = b.mesh_model.nodes[pz_nodes_1[0]].node_tag
            spring_1 = [t for t in ops.getEleTags() if set(ops.eleNodes(t)) == {joint_tag, pz_tag}]
            assert spring_1, "panel-zone zero-length spring missing after first build"

            # Rebuild on the same (frozen) MeshModel.
            b.build_domain()
            pz_nodes_2 = [nid for nid in b.mesh_model.nodes if nid.endswith("_pz")]
            assert pz_nodes_2 == pz_nodes_1, (
                f"panel-zone nodes changed across rebuilds: {pz_nodes_1} vs {pz_nodes_2}"
            )
            # The beam still points at its panel-zone node (frozen on the mesh).
            beam = b.mesh_model.frame_elements["b1"]
            assert beam.node_i.endswith("_pz") or beam.node_j.endswith("_pz")

            # The zero-length spring is recreated with the same tag.
            spring_2 = [t for t in ops.getEleTags() if set(ops.eleNodes(t)) == {joint_tag, pz_tag}]
            assert spring_2, "panel-zone zero-length spring missing after rebuild"
            assert spring_2 == spring_1, (
                f"panel-zone spring tags changed across rebuilds: {spring_1} vs {spring_2}"
            )
        finally:
            wipe()

    def test_panel_zone_node_id_does_not_clobber_existing(self):
        """A source node already named ``*_pz`` gets a non-clobbering beam-node ID."""
        from fea_toolkit.model.sap_data import (
            FrameElement,
            ISection,
            JointLoad,
            LoadPattern,
            Material,
            Node,
            Restraint,
            SAPModelData,
        )
        from fea_toolkit.opensees.preprocessor import preprocess_model

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 0.0, 0.0, 6.0),
            "4": Node("4", 4, 4.0, 0.0, 3.0),
            "2_pz": Node("2_pz", 99, 9.0, 9.0, 9.0),  # pre-existing clashing node
        }
        restraints = {
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "2": Restraint([0, 1, 0, 1, 0, 1]),
            "3": Restraint([1, 1, 1, 1, 1, 1]),
            "4": Restraint([1, 1, 1, 1, 1, 1]),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8)}
        sec = {
            "COL": ISection(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                depth=0.3,
                bf=0.15,
                tf=0.01,
                tw=0.006,
                A=8e-3,
                I33=1.2e-4,
                I22=4e-5,
                J=2e-6,
            ),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=mats,
            sections=sec,
            frame_elements={
                "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
                "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
                "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="2", node_j="4"),
            },
            area_elements={},
            frame_assignments={"c1": "COL", "c2": "COL", "b1": "COL"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
            frame_dist_loads=[],
            joint_loads=[JointLoad(pattern="P1", node_id="2", my=1.0)],
            units={"F": "N", "L": "m", "T": "C"},
        )
        mm = preprocess_model(md, {"split_elements": False, "panel_zone_model": "krawinkler_gupta"})

        # The split appends an ordinal rather than clobbering the existing node.
        spec = mm.panel_zones["2"]
        assert spec.beam_node_id == "2_pz_1"
        assert "2_pz_1" in mm.nodes
        assert mm.frame_elements["b1"].node_i == "2_pz_1"
        # The pre-existing "2_pz" node is not overwritten — it was orphaned
        # (unreferenced) but its tag is intact.
        orphan = mm.orphan_nodes.get("2_pz")
        assert orphan is not None and orphan.node_tag == 99

    def test_panel_zone_repoints_beams_without_mutating_source(self):
        """Copy-on-write re-pointing leaves the source ``b1`` beam endpoint intact."""
        from fea_toolkit.model.sap_data import (
            FrameElement,
            ISection,
            JointLoad,
            LoadPattern,
            Material,
            Node,
            Restraint,
            SAPModelData,
        )
        from fea_toolkit.opensees.preprocessor import preprocess_model

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 0.0, 0.0, 3.0),
            "3": Node("3", 3, 0.0, 0.0, 6.0),
            "4": Node("4", 4, 4.0, 0.0, 3.0),
        }
        restraints = {
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "2": Restraint([0, 1, 0, 1, 0, 1]),
            "3": Restraint([1, 1, 1, 1, 1, 1]),
            "4": Restraint([1, 1, 1, 1, 1, 1]),
        }
        mats = {"Steel": Material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8)}
        sec = {
            "COL": ISection(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                depth=0.3,
                bf=0.15,
                tf=0.01,
                tw=0.006,
                A=8e-3,
                I33=1.2e-4,
                I22=4e-5,
                J=2e-6,
            ),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints=restraints,
            materials=mats,
            sections=sec,
            frame_elements={
                "c1": FrameElement(elem_id="c1", elem_tag=1, node_i="1", node_j="2"),
                "c2": FrameElement(elem_id="c2", elem_tag=2, node_i="2", node_j="3"),
                "b1": FrameElement(elem_id="b1", elem_tag=3, node_i="2", node_j="4"),
            },
            area_elements={},
            frame_assignments={"c1": "COL", "c2": "COL", "b1": "COL"},
            area_assignments={},
            groups={},
            frame_auto_mesh={},
            load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
            frame_dist_loads=[],
            joint_loads=[JointLoad(pattern="P1", node_id="2", my=1.0)],
            units={"F": "N", "L": "m", "T": "C"},
        )
        mm = preprocess_model(md, {"split_elements": False, "panel_zone_model": "krawinkler_gupta"})

        # The prepared mesh re-points the beam onto the new *_pz node…
        assert mm.frame_elements["b1"].node_i == "2_pz"
        # …while the source frame element is untouched (copy-on-write).
        assert md.frame_elements["b1"].node_i == "2"
        assert md.frame_elements["b1"].node_j == "4"


# ═══════════════════════════════════════════════════════════════════
# CQC combination engine
# ═══════════════════════════════════════════════════════════════════


class TestSpectrumCqcCombine:
    """Tests for :func:`fea_toolkit.spectrum.cqc_base_shear` (legacy alias
    :func:`fea_toolkit.spectrum.cqc_combine`)."""

    def test_single_mode(self):
        """Single mode → CQC == SRSS == modal_shear."""
        from fea_toolkit.spectrum import cqc_combine

        def _sa(T):
            return 9.81  # constant 1g

        result = cqc_combine(
            eff_masses=[100.0],
            periods=[1.0],
            spectrum_fn=_sa,
            damping=0.05,
        )
        assert result is not None
        assert abs(result["base_shear_cqc"] - 981.0) < 1e-6
        assert abs(result["base_shear_srss"] - 981.0) < 1e-6

    def test_two_modes_srss(self):
        """Two uncorrelated modes → SRSS equals CQC (rho ≈ 0)."""
        from fea_toolkit.spectrum import cqc_combine

        def _sa(T):
            return 9.81

        result = cqc_combine(
            eff_masses=[100.0, 60.0],
            periods=[1.0, 0.01],  # very separated → rho ≈ 0
            spectrum_fn=_sa,
            damping=0.05,
        )
        expected_srss = math.sqrt((100 * 9.81) ** 2 + (60 * 9.81) ** 2)
        assert abs(result["base_shear_srss"] - expected_srss) < 1e-6

    def test_total_mass_missing(self):
        """Missing-mass correction is proportional to residual mass × Sa(0)."""
        from fea_toolkit.spectrum import cqc_combine

        calls = []

        def _sa(T):
            calls.append(T)
            return 9.81

        result = cqc_combine(
            eff_masses=[100.0],
            periods=[1.0],
            spectrum_fn=_sa,
            total_mass=150.0,
        )
        assert result["residual_mass"] == 50.0  # 150 - 100
        assert abs(result["base_shear_missing_mass"] - 50.0 * 9.81) < 1e-6

    def test_rigid_cutoff(self):
        """Modes below T_rigid are treated as rigid (Sa(0) scaling)."""
        from fea_toolkit.spectrum import cqc_combine

        def _sa(T):
            return 9.81 if T < 0.05 else 9.81 * 2.0  # 1g rigid, 2g flexible

        result = cqc_combine(
            eff_masses=[100.0, 60.0],
            periods=[0.02, 1.0],  # first mode is rigid
            spectrum_fn=_sa,
            T_rigid=0.05,
        )
        assert result["n_modes_rigid"] == 1
        assert result["n_modes_flexible"] == 1

    def test_empty_input(self):
        """Empty inputs return empty dict."""
        from fea_toolkit.spectrum import cqc_combine

        result = cqc_combine(eff_masses=[], periods=[], spectrum_fn=lambda T: 0)
        assert result == {}

    def test_canonical_name_and_legacy_alias_match(self):
        """``cqc_base_shear`` is the canonical name; ``cqc_combine`` delegates."""
        from fea_toolkit.spectrum import cqc_base_shear, cqc_combine

        def _sa(T):
            return 9.81

        kwargs = {
            "eff_masses": [100.0],
            "periods": [1.0],
            "spectrum_fn": _sa,
            "damping": 0.05,
        }
        canonical = cqc_base_shear(**kwargs)
        legacy = cqc_combine(**kwargs)
        assert canonical == legacy
        assert canonical["base_shear_total"] == legacy["base_shear_total"]
        # Sanity: same result as the established single-mode expectation.
        assert abs(canonical["base_shear_cqc"] - 981.0) < 1e-6


# ═══════════════════════════════════════════════════════════════════
# Modal participation DataFrame
# ═══════════════════════════════════════════════════════════════════


class TestModalParticipationDf:
    """Tests for :func:`fea_toolkit.io.report.modal_participation_df`."""

    def test_basic(self):
        from fea_toolkit.io.report import modal_participation_df

        modal_result = {
            "periods": [0.5, 0.2],
            "modal_props": {
                "partiMassRatiosMX": [60.0, 30.0],
                "partiMassRatiosMY": [5.0, 40.0],
                "partiMassRatiosMZ": [0.0, 0.0],
                "partiMassRatiosRMX": [0.0, 0.0],
                "partiMassRatiosRMY": [0.0, 0.0],
                "partiMassRatiosRMZ": [10.0, 20.0],
            },
        }
        df = modal_participation_df(modal_result)
        assert df is not None
        assert len(df) == 3  # 2 modes + SUM
        assert float(df.iloc[2]["Mx (%)"]) == 90.0  # 60 + 30

    def test_empty(self):
        from fea_toolkit.io.report import modal_participation_df

        assert modal_participation_df({"periods": [], "modal_props": {}}) is None


# ═══════════════════════════════════════════════════════════════════
# Two-stage build (Preprocessor + AnalysisBuilder)
# ═══════════════════════════════════════════════════════════════════
class TestSumReactionsWithOverturning:
    """Test the centralized overturning-moment utility."""

    def test_single_node_no_overturning(self):
        """Single node at centroid → forces pass through directly."""
        from fea_toolkit.model.sap_data import Node
        from fea_toolkit.utils import sum_reactions_with_overturning

        nodes = {"B1": Node(node_id="B1", node_tag=1, x=5, y=5, z=0)}
        reactions = {1: {"fx": 100.0, "fy": 0.0, "fz": 0.0, "mx": 0.0, "my": 0.0, "mz": 0.0}}
        result = sum_reactions_with_overturning(reactions, nodes)
        assert result["fx"] == 100.0
        assert result["mx"] == 0.0  # at centroid → no lever arm

    def test_two_node_overturning(self):
        """Two base nodes with vertical reactions → My from Fz·dx."""
        from fea_toolkit.model.sap_data import Node
        from fea_toolkit.utils import sum_reactions_with_overturning

        nodes = {
            "A": Node(node_id="A", node_tag=10, x=0, y=0, z=0),
            "B": Node(node_id="B", node_tag=20, x=10, y=0, z=0),
        }
        reactions = {
            10: {"fx": 0.0, "fy": 0.0, "fz": 100.0, "mx": 0.0, "my": 0.0, "mz": 0.0},
            20: {"fx": 0.0, "fy": 0.0, "fz": -100.0, "mx": 0.0, "my": 0.0, "mz": 0.0},
        }
        result = sum_reactions_with_overturning(reactions, nodes)
        assert abs(result["fz"]) < 1e-10  # equal and opposite
        # My = Fz_A * (0-5) + Fz_B * (10-5) = 100*(-5) + (-100)*5 = -1000
        assert abs(result["my"] - 1000.0) < 1e-10

    def test_empty_reactions(self):
        """Empty reactions → all zero."""
        from fea_toolkit.utils import sum_reactions_with_overturning

        result = sum_reactions_with_overturning(
            {}, {"N1": type("N", (), {"x": 0, "y": 0, "z": 0})()}
        )
        for k in ["fx", "fy", "fz", "mx", "my", "mz"]:
            assert result[k] == 0.0

    def test_empty_nodes(self):
        """Empty nodes → all zero."""
        from fea_toolkit.utils import sum_reactions_with_overturning

        result = sum_reactions_with_overturning(
            {1: {"fx": 1.0, "fy": 0, "fz": 0, "mx": 0, "my": 0, "mz": 0}}, {}
        )
        for k in ["fx", "fy", "fz", "mx", "my", "mz"]:
            assert result[k] == 0.0


# ═════════════════════════════════════════════════════════════════════════════
# RS base_reactions_cqc (two-stage path)
# ═════════════════════════════════════════════════════════════════════════════


class TestRSBaseReactionsTwoStage:
    """Test that RS analysis returns full 6-DoF base reactions."""

    def test_base_reactions_cqc_keys(self):
        """run_response_spectrum_analysis returns base_reactions_cqc."""
        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import Preprocessor

        md = make_sample_model()
        pp = Preprocessor({"split_elements": True, "create_shells": False, "verbose": False})
        mesh = pp.run(md)
        ab = AnalysisBuilder(mesh, {"verbose": False, "element_type": "elasticBeamColumn"})
        ab.build_domain()
        ab.compute_seismic_masses()

        spec_cfg = {
            "code": "GB50011",
            "intensity": 7,
            "acceleration": 0.10,
            "site_class": "I1",
            "design_group": 1,
            "level": "rare",
            "damping": 0.05,
        }
        from fea_toolkit.spectrum import _build_spectrum

        T_spec, Sa_spec, _, _, _, _ = _build_spectrum(spec_cfg)

        modal = ab.run_modal_analysis(num_modes=2, print_results=False)
        rs = ab.run_response_spectrum_analysis(
            num_modes=min(2, modal["num_modes"]),
            modal_periods=modal["periods"],
            spectrum_periods=T_spec,
            spectrum_accels=Sa_spec,
            direction="X",
            damping_ratio=0.05,
            print_results=False,
        )

        # New full 6-DoF results
        assert "base_reactions_cqc" in rs
        r = rs["base_reactions_cqc"]
        for comp in ["fx", "fy", "fz", "mx", "my", "mz"]:
            assert comp in r, f"Missing {comp} in base_reactions_cqc"
        # X-direction excitation should produce non-zero Fx and My
        assert abs(r["fx"]) > 0, "Expected non-zero base shear in X"
        assert abs(r["my"]) > 0, "Expected non-zero overturning moment My"

        # modal_base_reactions should have one entry per mode
        assert len(rs["modal_base_reactions"]) == modal["num_modes"]

    def test_check_load_equilibrium_has_correct_units(self):
        """check_load_equilibrium uses mesh_model.units, not '?'."""
        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import Preprocessor

        md = make_sample_model()
        pp = Preprocessor({"split_elements": True, "verbose": False})
        mesh = pp.run(md)
        ab = AnalysisBuilder(mesh, {"verbose": False})
        df = ab.check_load_equilibrium()
        assert not df.empty
        # Column headers should contain the force unit, not '?'
        for col in df.columns:
            assert "?" not in col, f"Column '{col}' contains '?'"


def test_local_direction_distributed_load_is_applied():
    """A LocalY distributed load is projected onto the element, not zeroed."""
    import openseespy.opensees as ops

    from examples.sample_model import make_sample_model

    md = make_sample_model()
    md.frame_dist_loads[0].direction = "LocalY"
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        ab.build_domain()
        ab.create_loads({"WIND": 1.0})
        totals = ab._dist_load_totals["WIND"]
        mag = math.hypot(totals["fx"], totals["fy"], totals["fz"])
        # 1e4 N/m over a 10 m member — the load must not be silently dropped.
        assert mag == pytest.approx(1.0e5)
    finally:
        ops.wipe()


def test_build_once_manual_recipe_does_not_accumulate():
    """remove_load_patterns/create_loads + rebuild=False stays at 1x per case."""
    import openseespy.opensees as ops

    from examples.sample_model import make_sample_model

    md = make_sample_model()
    mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
    b = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
    try:
        b.build_domain()
        fx_totals = []
        for _ in range(2):
            b.remove_load_patterns()
            b.create_loads({"WIND": 1.0})
            res = b.run_static_analysis(rebuild=False)
            fx_totals.append(sum(r["fx"] for r in res["reactions"].values()))
        # Equal across cases (not k× the k-th case) and equal to the applied
        # 1e5 N lateral load (not 2e5).
        assert fx_totals[0] == pytest.approx(fx_totals[1])
        assert abs(fx_totals[0]) == pytest.approx(1.0e5)
    finally:
        ops.wipe()


def _cantilever_s2k(extra_tables: str) -> str:
    """The issue-repro scaffold: a fixed-base 1000 mm +Z steel cantilever (N/mm/C)."""
    return (
        "File repro.s2k was saved on m/d/yy at h:mm:ss\n"
        'TABLE:  "PROGRAM CONTROL"\n'
        '   ProgramName=SAP2000   Version=26   CurrUnits="N, mm, C"\n'
        'TABLE:  "MATERIAL PROPERTIES 01 - GENERAL"\n'
        "   Material=STEEL   Type=Steel   SymType=Isotropic\n"
        'TABLE:  "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"\n'
        "   Material=STEEL   UnitWeight=0.0   UnitMass=0.0   E1=2.0E+05   G12=7.7E+04   U12=0.3\n"
        'TABLE:  "FRAME SECTION PROPERTIES 01 - GENERAL"\n'
        '   SectionName=SEC1   Shape="I/Wide Flange"   Material=STEEL   t3=200   t2=100   tf=10   tw=8   Area=3080   I33=1.5E+07   I22=2.0E+06   TorsConst=1.0E+06\n'
        'TABLE:  "JOINT COORDINATES"\n'
        "   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=1000\n"
        'TABLE:  "JOINT RESTRAINT ASSIGNMENTS"\n'
        "   Joint=1   U1=Yes   U2=Yes   U3=Yes   R1=Yes   R2=Yes   R3=Yes\n"
        'TABLE:  "CONNECTIVITY - FRAME"\n'
        "   Frame=1   JointI=1   JointJ=2   IsCurved=No\n"
        'TABLE:  "FRAME SECTION ASSIGNMENTS"\n'
        "   Frame=1   AnalSect=SEC1\n" + extra_tables
    )


@pytest.mark.parametrize("direction", ["2", "LocalY"])
def test_issue1_local_distributed_load_applies_full_magnitude(tmp_path, direction):
    """GitHub issue #1: a numeric/local Dir distributed load must not be zeroed."""
    import openseespy.opensees as ops

    from fea_toolkit.io.s2k_parser import SAP2000Parser

    content = _cantilever_s2k(
        'TABLE:  "LOAD PATTERN DEFINITIONS"\n'
        "   LoadPat=Live   DesignType=Live   SelfWtMult=0\n"
        'TABLE:  "LOAD CASE DEFINITIONS"\n'
        "   Case=Live   Type=LinStatic   InitialCond=Zero\n"
        'TABLE:  "CASE - STATIC 1 - LOAD ASSIGNMENTS"\n'
        "   Case=Live   LoadType=LoadPattern   LoadName=Live   ScaleFactor=1\n"
        'TABLE:  "FRAME LOADS - DISTRIBUTED"\n'
        f"   Frame=1   LoadPat=Live   CoordSys=Local   Type=Force   Dir={direction}   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10\n"
    )
    s2k = tmp_path / "issue1.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert md.frame_dist_loads[0].direction == "LocalY"
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        ab.build_domain()
        res = ab.run_static_analysis(pattern_scales={"Live": 1.0})
        fx = sum(r["fx"] for r in res["reactions"].values())
        assert fx == pytest.approx(10000.0)
    finally:
        ops.wipe()


def test_dispbeamcolumn_partial_span_load_not_dropped(tmp_path):
    """A non-uniform load on a fiber ``dispBeamColumn`` is not silently dropped.

    ``dispBeamColumn`` rejects partial-span ``-beamUniform`` loads (emitting
    ``DispBeamColumn3d::addLoad() -- load type unknown`` and applying nothing),
    so a triangular 0→10 ``LocalY`` load on a 1000 mm cantilever must fall back
    to statically-equivalent nodal loads.  The base reaction must be the full
    5000 N resultant (not 0), validated against support reactions.
    """
    import openseespy.opensees as ops

    from fea_toolkit.io.s2k_parser import SAP2000Parser

    content = _cantilever_s2k(
        'TABLE:  "LOAD PATTERN DEFINITIONS"\n'
        "   LoadPat=Live   DesignType=Live   SelfWtMult=0\n"
        'TABLE:  "LOAD CASE DEFINITIONS"\n'
        "   Case=Live   Type=LinStatic   InitialCond=Zero\n"
        'TABLE:  "CASE - STATIC 1 - LOAD ASSIGNMENTS"\n'
        "   Case=Live   LoadType=LoadPattern   LoadName=Live   ScaleFactor=1\n"
        'TABLE:  "FRAME LOADS - DISTRIBUTED"\n'
        "   Frame=1   LoadPat=Live   CoordSys=Local   Type=Force   Dir=LocalY   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=0   FOverLB=10\n"
    )
    s2k = tmp_path / "disp_partial.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    try:
        mm = preprocess_model(md, {"element_type": "dispBeamColumn"})
        ab = AnalysisBuilder(
            mm,
            {
                "element_type": "dispBeamColumn",
                "create_fiber_sections": True,
                "use_elastic_sections": False,
            },
        )
        ab.build_domain()
        res = ab.run_static_analysis(pattern_scales={"Live": 1.0})
        fx = sum(r["fx"] for r in res["reactions"].values())
        # Triangular 0→10 N/mm over 1000 mm in LocalY (+X for a +Z column) is a
        # 5000 N total lateral resultant; the fixed base reacts with -5000 N.
        assert fx == pytest.approx(-5000.0)
    finally:
        ops.wipe()


def test_issue2_build_once_manual_recipe_does_not_accumulate(tmp_path):
    """GitHub issue #2: manual remove_load_patterns/create_loads stays at 1x."""
    import openseespy.opensees as ops

    from fea_toolkit.io.s2k_parser import SAP2000Parser

    content = _cantilever_s2k(
        'TABLE:  "LOAD PATTERN DEFINITIONS"\n'
        "   LoadPat=P1   DesignType=Live   SelfWtMult=0\n"
        "   LoadPat=P2   DesignType=Live   SelfWtMult=0\n"
        "   LoadPat=P3   DesignType=Live   SelfWtMult=0\n"
        'TABLE:  "LOAD CASE DEFINITIONS"\n'
        "   Case=P1   Type=LinStatic   InitialCond=Zero\n"
        "   Case=P2   Type=LinStatic   InitialCond=Zero\n"
        "   Case=P3   Type=LinStatic   InitialCond=Zero\n"
        'TABLE:  "CASE - STATIC 1 - LOAD ASSIGNMENTS"\n'
        "   Case=P1   LoadType=LoadPattern   LoadName=P1   ScaleFactor=1\n"
        "   Case=P2   LoadType=LoadPattern   LoadName=P2   ScaleFactor=1\n"
        "   Case=P3   LoadType=LoadPattern   LoadName=P3   ScaleFactor=1\n"
        'TABLE:  "FRAME LOADS - DISTRIBUTED"\n'
        "   Frame=1   LoadPat=P1   CoordSys=Global   Type=Force   Dir=Z   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10\n"
        "   Frame=1   LoadPat=P2   CoordSys=Global   Type=Force   Dir=Z   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10\n"
        "   Frame=1   LoadPat=P3   CoordSys=Global   Type=Force   Dir=Z   DistType=RelDist   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=1000   FOverLA=-10   FOverLB=-10\n"
    )
    s2k = tmp_path / "issue2.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
    try:
        # Three equal cases pin the full "k× on the k-th case" progression:
        # a missing pseudo-time reset would give [10000, 20000, 30000] here.
        fresh = []
        for pat in ("P1", "P2", "P3"):
            ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
            ab.build_domain()
            res = ab.run_static_analysis(pattern_scales={pat: 1.0})
            fresh.append(sum(r["fz"] for r in res["reactions"].values()))
            ops.wipe()
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        ab.build_domain()
        manual = []
        for pat in ("P1", "P2", "P3"):
            ab.remove_load_patterns()
            ab.create_loads({pat: 1.0})
            res = ab.run_static_analysis(rebuild=False)
            manual.append(sum(r["fz"] for r in res["reactions"].values()))
        assert fresh == pytest.approx([10000.0, 10000.0, 10000.0])
        assert manual == pytest.approx([10000.0, 10000.0, 10000.0])
    finally:
        ops.wipe()


def test_issue3_linear_link_parses_and_retains(tmp_path):
    """GitHub issue #3: a link-only node is parsed and retained, not dropped."""
    from fea_toolkit.io.s2k_parser import SAP2000Parser

    content = (
        "File repro_link.s2k was saved on m/d/yy at h:mm:ss\n"
        'TABLE:  "PROGRAM CONTROL"\n'
        '   ProgramName=SAP2000   Version=26   CurrUnits="N, mm, C"\n'
        'TABLE:  "JOINT COORDINATES"\n'
        "   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=3   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=1000\n"
        'TABLE:  "JOINT RESTRAINT ASSIGNMENTS"\n'
        "   Joint=1   U1=Yes   U2=Yes   U3=Yes   R1=Yes   R2=Yes   R3=Yes\n"
        'TABLE:  "CONNECTIVITY - FRAME"\n'
        "   Frame=1   JointI=2   JointJ=3\n"
        'TABLE:  "CONNECTIVITY - LINK"\n'
        "   Link=ISO_1   JointI=1   JointJ=2\n"
        'TABLE:  "LINK PROPERTY ASSIGNMENTS"\n'
        "   Link=ISO_1   LinkProp=ISO_LIN   LinkFDProp=None   PropMod=1\n"
        'TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"\n'
        "   Link=ISO_LIN   LinkType=Linear\n"
        'TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"\n'
        "   Link=ISO_LIN   DOF=U1   Fixed=No   Ke=1000   Ce=0\n"
        "   Link=ISO_LIN   DOF=U2   Fixed=No   Ke=1000   Ce=0\n"
        "   Link=ISO_LIN   DOF=U3   Fixed=No   Ke=1000   Ce=0\n"
        "   Link=ISO_LIN   DOF=R1   Fixed=No   Ke=1000   Ce=0\n"
        "   Link=ISO_LIN   DOF=R2   Fixed=No   Ke=1000   Ce=0\n"
        "   Link=ISO_LIN   DOF=R3   Fixed=No   Ke=1000   Ce=0\n"
    )
    s2k = tmp_path / "issue3.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    assert [(link.link_id, link.node_i, link.node_j) for link in md.link_connectivity] == [
        ("ISO_1", "1", "2")
    ]
    assert md.link_assignments == {"ISO_1": "ISO_LIN"}
    assert md.link_properties["ISO_LIN"].link_type == "Linear"
    assert md.link_properties["ISO_LIN"].ke == pytest.approx([1000.0] * 6)

    mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
    assert "1" in mm.nodes  # link-only node retained, no longer dropped
    assert [link.link_id for link in mm.links] == ["ISO_1"]


def test_linear_link_builds_and_supports():
    """A linear link emits a twoNodeLink and keeps a link-only node supported."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=1000.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="ISO_1", node_i="1", node_j="2")],
        link_assignments={"ISO_1": "ISO_LIN"},
        link_properties={
            "ISO_LIN": LinkProperty(name="ISO_LIN", link_type="Linear", ke=[1000.0] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        ab.build_domain()
        assert len(ops.getEleTags()) == 1  # just the twoNodeLink
        # Apply a vertical load at node 2 and verify F/k displacement and the
        # matching support reaction (the twoNodeLink's U3 spring, ke = 1000).
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 0.0, 0.0, -5000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
        ops.reactions()
        assert ops.nodeDisp(2, 3) == pytest.approx(-5000.0 / 1000.0)
        assert ops.nodeReaction(1, 3) == pytest.approx(5000.0)
    finally:
        ops.wipe()


def test_pin_link_release_warns_at_build(caplog):
    """A pin link (translations Fixed, rotations Free) at a link-only node warns at build time."""
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=-1000.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="10", node_i="1", node_j="2")],
        link_assignments={"10": "PIN"},
        link_properties={
            "PIN": LinkProperty(
                name="PIN",
                link_type="Linear",
                ke=[0.0] * 6,
                fixed=[True, True, True, False, False, False],
            )
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        with caplog.at_level(logging.WARNING):
            ab.build_domain()
        assert "link element(s) release DOFs" in caplog.text
        assert "Nodes: 2" in caplog.text
    finally:
        ops.wipe()


def test_fully_rigid_link_beam_is_stiff_relative_to_sibling_spring():
    """A separated fully-rigid link becomes a stiff beam, far stiffer than its sibling."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    # A 10 m rigid link (node 1 → 2) in parallel with a 1 m sibling spring
    # (node 2 → 3).  The rigid link carries no effective stiffness of its own,
    # so its rigid section is scaled off the sibling's translational spring
    # (k_t = 1000).  Its flexural rigidity must include the translationally
    # derived k_t·L³ term — not just the (zero) rotational term — or the beam
    # collapses to a soft placeholder.
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=10.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=11.0, y=0.0, z=0.0),
        },
        restraints={
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "3": Restraint([1, 1, 1, 1, 1, 1]),
        },
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="RIGID", node_i="1", node_j="2"),
            LinkElement(link_id="SPRING", node_i="2", node_j="3"),
        ],
        link_assignments={"RIGID": "RIG", "SPRING": "LIN"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6),
            "LIN": LinkProperty(
                name="LIN", link_type="Linear", ke=[1000.0, 1000.0, 1000.0, 0.0, 0.0, 0.0]
            ),
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        # ``link_method="element"`` is explicit: the default ("mpc") would emit a
        # real rigidLink MPC, not a stiff beam.
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "link_method": "element"})
        ab.build_domain()
        # The rigid link used the beam path (a real scaled section exists).
        assert getattr(ab, "_rigid_section_tag", None) is not None
        assert len(ops.getEleTags()) == 2  # rigid beam + sibling twoNodeLink

        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
        # The rigid beam's far end barely moves (≈3.3e-4 m), while the sibling
        # spring alone would allow ~1 m under this load.
        assert abs(ops.nodeDisp(2, 3)) < 0.005
    finally:
        ops.wipe()


def test_mixed_model_rigid_link_stays_stiff_relative_to_sibling_spring():
    """A rigid beam scales off the stiffer of the sections and its sibling spring."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty, RectangularSection

    # A 10 m rigid link (node 1 → 2) in parallel with a 1 m sibling spring
    # (node 2 → 3), plus a deliberately soft frame member (node 4 → 5) so the
    # model has *some* section stiffness.  The sibling spring's translational
    # stiffness (k_t = 1000) is far stiffer than the soft member's rigidity, so
    # the rigid beam's flexural rigidity must come from the maximum of the two —
    # the link-derived k_t·L³ term — not from the section alone, or the beam
    # collapses to a soft placeholder and the spring carries the whole load.
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=10.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=11.0, y=0.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=0.0, y=20.0, z=0.0),
            "5": Node(node_id="5", node_tag=5, x=1.0, y=20.0, z=0.0),
        },
        restraints={
            "1": Restraint([1, 1, 1, 1, 1, 1]),
            "3": Restraint([1, 1, 1, 1, 1, 1]),
            "4": Restraint([1, 1, 1, 1, 1, 1]),
            "5": Restraint([1, 1, 1, 1, 1, 1]),
        },
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "SOFT": RectangularSection(
                name="SOFT",
                shape="Rectangular",
                material="M",
                A=1e-12,
                I33=1e-12,
                I22=1e-12,
                J=1e-12,
            )
        },
        frame_elements={"MEMB": FrameElement("MEMB", 50, "4", "5")},
        area_elements={},
        frame_assignments={"MEMB": "SOFT"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="RIGID", node_i="1", node_j="2"),
            LinkElement(link_id="SPRING", node_i="2", node_j="3"),
        ],
        link_assignments={"RIGID": "RIG", "SPRING": "LIN"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6),
            "LIN": LinkProperty(
                name="LIN", link_type="Linear", ke=[1000.0, 1000.0, 1000.0, 0.0, 0.0, 0.0]
            ),
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "link_method": "element"})
        ab.build_domain()
        # The rigid link used the beam path (a real scaled section exists) and
        # the soft frame member built alongside the rigid beam + sibling spring.
        assert getattr(ab, "_rigid_section_tag", None) is not None
        assert len(ops.getEleTags()) == 3

        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
        # The rigid beam carries the load to node 1, so node 2 barely moves;
        # scaled off the soft section alone it would deflect ~1 m via the
        # sibling spring instead.
        assert abs(ops.nodeDisp(2, 3)) < 0.005
    finally:
        ops.wipe()


def test_fully_rigid_zero_ke_link_falls_back_to_penalty_springs():
    """A fully-rigid link with no stiffness scale uses penalty springs, not a placeholder beam."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    # A single fully-rigid link with zero effective stiffness and no other
    # stiffness anywhere in the model.  There is no usable rigidity scale, so
    # the E=A=I=1 placeholder must NOT be emitted as the "rigid" beam — the
    # penalty-spring twoNodeLink (which carries rotational dirs 4–6) is used.
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="RIGID", node_i="1", node_j="2")],
        link_assignments={"RIGID": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        # ``link_method="element"`` keeps the no-scale fallback on the
        # penalty-spring path; the default ("mpc") would tie node 2 to the fixed
        # node 1 with a rigidLink MPC instead.
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "link_method": "element"})
        ab.build_domain()
        # No beam was created — the penalty-spring path ran instead.
        assert getattr(ab, "_rigid_section_tag", None) is None
        assert len(ops.getEleTags()) == 1  # a single twoNodeLink

        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
        # A penalty-spring displacement (~1e-3), not the near-mechanism
        # displacement the E=A=I=1 placeholder beam would produce (~333 m).
        assert abs(ops.nodeDisp(2, 3)) < 0.01
    finally:
        ops.wipe()


def test_fully_rigid_link_defaults_to_rigid_link_mpc():
    """A separated fully-rigid link defaults to a real rigidLink('beam') MPC."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty, RectangularSection

    # Node 1 is fixed; node 2 is tied to it by a fully-rigid link; node 3 is a
    # cantilever off node 2.  With the default ``link_method="mpc"`` the link is
    # a rigidLink MPC, so no link element (and no stiff-beam stiffness) is
    # created — only the frame member survives.
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=1.0, y=0.0, z=2.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "S": RectangularSection(
                name="S",
                shape="Rectangular",
                material="M",
                A=0.01,
                I33=1e-4,
                I22=1e-4,
                J=1e-4,
            )
        },
        frame_elements={"F": FrameElement("F", 50, "2", "3")},
        area_elements={},
        frame_assignments={"F": "S"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="RIGID", node_i="1", node_j="2")],
        link_assignments={"RIGID": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})  # default link_method="mpc"
        ab.build_domain()
        # The rigid link is a rigidLink("beam") MPC: no link element, no rigid
        # beam section — only the frame member was created.
        assert getattr(ab, "_rigid_section_tag", None) is None
        assert len(ops.getEleTags()) == 1  # just the frame member
    finally:
        ops.wipe()


def test_separated_rigid_link_mpc_does_not_warn_penalty_fallback(caplog):
    """A separated fully-rigid link (MPC path) never triggers the penalty warning.

    ``_link_spring_mats`` used to run *before* the fully-rigid branch, so a
    separated rigid link that took the ``rigidLink`` MPC (or stiff-beam) path
    still computed the spring materials and emitted the "no effective stiffness"
    penalty-fallback warning.  The springs are now computed only for links that
    actually use the spring representation, so the warning must not appear for
    an MPC rigid link.
    """
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty, RectangularSection

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=1.0, y=0.0, z=2.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "S": RectangularSection(
                name="S", shape="Rectangular", material="M", A=0.01, I33=1e-4, I22=1e-4, J=1e-4
            )
        },
        frame_elements={"F": FrameElement("F", 50, "2", "3")},
        area_elements={},
        frame_assignments={"F": "S"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="RIGID", node_i="1", node_j="2")],
        link_assignments={"RIGID": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})  # default link_method="mpc"
        with caplog.at_level(logging.WARNING):
            ab.build_domain()
        assert "no effective stiffness" not in caplog.text
    finally:
        ops.wipe()


def test_grounded_rigid_link_penalty_fallback_warns_once_per_property(caplog):
    """Two grounded fully-rigid links sharing a property warn once, not per link."""
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={"1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0)},
        restraints={},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="R1", node_i="1", node_j=None),
            LinkElement(link_id="R2", node_i="1", node_j=None),
        ],
        link_assignments={"R1": "RIG", "R2": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        with caplog.at_level(logging.WARNING):
            ab.build_domain()
        assert caplog.text.count("no effective stiffness") == 1
    finally:
        ops.wipe()


def test_rigid_link_chain_does_not_reuse_constrained_node_as_mpc_master():
    """A fully-rigid 1→2→3 chain never makes node 2 a second rigidLink master.

    The first link (1→2) is a ``rigidLink('beam')`` MPC that eliminates node 2;
    the second link (2→3) must therefore fall back to the stiff-element
    representation rather than re-using the now-constrained node 2 as a
    rigidLink master (a chained MPC the Transformation handler cannot process).
    """
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty, RectangularSection

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=2.0, y=0.0, z=2.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "S": RectangularSection(
                name="S",
                shape="Rectangular",
                material="M",
                A=0.01,
                I33=1e-4,
                I22=1e-4,
                J=1e-4,
            )
        },
        frame_elements={"F": FrameElement("F", 50, "3", "4")},
        area_elements={},
        frame_assignments={"F": "S"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="R1", node_i="1", node_j="2"),
            LinkElement(link_id="R2", node_i="2", node_j="3"),
        ],
        link_assignments={"R1": "RIG", "R2": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})  # link_method="mpc"
        ab.build_domain()
        # R1 is the rigidLink MPC; R2 fell back to the stiff beam, so the rigid
        # section was created and exactly two elements exist (frame F + rigid
        # beam for R2) — not a second, conflicting rigidLink MPC.
        assert getattr(ab, "_rigid_section_tag", None) is not None
        assert len(ops.getEleTags()) == 2

        # Solve-level: the chain must solve (no broken MPC chain / singularity).
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(4, 0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Linear")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        assert ops.analyze(1) == 0
    finally:
        ops.wipe()


def test_link_mpc_conflict_nodes_reports_mpc_tied_nodes():
    """A rigid link endpoint tied by a BODY/diaphragm/offset MPC is reported."""
    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="RIGID", node_i="1", node_j="2")],
        link_assignments={"RIGID": "RIG"},
        link_properties={
            "RIG": LinkProperty(name="RIG", link_type="Linear", ke=[0.0] * 6, fixed=[True] * 6)
        },
    )
    mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
    mm.rigid_body_components = [("BODY1", ["2"], [True] * 6)]
    mm.diaphragm_components = [(0.0, ["2"])]
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
    conflict = ab._link_mpc_conflict_nodes()
    assert "2" in conflict


def test_issue3_transke_fixed_coincident_link_builds_and_solves(tmp_path):
    """GitHub issue #3 exact input: a coincident Linear link (``TransKE`` on
    U2/U3, ``Fixed=Yes`` on U1/R1–R3, ``PropMod=1``) must build a non-singular
    domain and solve — not emit a degenerate ``twoNodeLink`` with no orientation."""
    import openseespy.opensees as ops

    from fea_toolkit.io.s2k_parser import SAP2000Parser

    content = (
        "File repro_link.s2k was saved on m/d/yy at h:mm:ss\n"
        'TABLE:  "PROGRAM CONTROL"\n'
        '   CurrUnits="N, mm, C"\n'
        'TABLE:  "MATERIAL PROPERTIES 01 - GENERAL"\n'
        "   Material=STEEL   Type=Steel   SymType=Isotropic\n"
        'TABLE:  "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"\n'
        "   Material=STEEL   UnitWeight=7.85E-05   UnitMass=8.0E-09   E1=2.0E+05   G12=7.7E+04   U12=0.3\n"
        'TABLE:  "FRAME SECTION PROPERTIES 01 - GENERAL"\n'
        '   SectionName=SEC1   Shape="I/Wide Flange"   Material=STEEL   t3=200   t2=100   tf=10   tw=8   Area=3080   I33=1.5E+07   I22=2.0E+06   TorsConst=1.0E+06\n'
        'TABLE:  "JOINT COORDINATES"\n'
        "   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=3   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=1000\n"
        'TABLE:  "JOINT RESTRAINT ASSIGNMENTS"\n'
        "   Joint=1   U1=Yes   U2=Yes   U3=Yes   R1=Yes   R2=Yes   R3=Yes\n"
        'TABLE:  "CONNECTIVITY - FRAME"\n'
        "   Frame=1   JointI=2   JointJ=3   IsCurved=No\n"
        'TABLE:  "FRAME SECTION ASSIGNMENTS"\n'
        "   Frame=1   AnalSect=SEC1\n"
        'TABLE:  "CONNECTIVITY - LINK"\n'
        "   Link=ISO_1   JointI=1   JointJ=2\n"
        'TABLE:  "LINK PROPERTY ASSIGNMENTS"\n'
        "   Link=ISO_1   LinkProp=ISO_LIN   LinkFDProp=None   PropMod=1\n"
        'TABLE:  "LINK PROPERTY DEFINITIONS 01 - GENERAL"\n'
        "   Link=ISO_LIN   LinkType=Linear\n"
        'TABLE:  "LINK PROPERTY DEFINITIONS 02 - LINEAR"\n'
        "   Link=ISO_LIN   DOF=U1   Fixed=Yes   TransKE=0   TransCE=0\n"
        "   Link=ISO_LIN   DOF=U2   Fixed=No   TransKE=5000   TransCE=0\n"
        "   Link=ISO_LIN   DOF=U3   Fixed=No   TransKE=5000   TransCE=0\n"
        "   Link=ISO_LIN   DOF=R1   Fixed=Yes   Ke=0   Ce=0\n"
        "   Link=ISO_LIN   DOF=R2   Fixed=Yes   Ke=0   Ce=0\n"
        "   Link=ISO_LIN   DOF=R3   Fixed=Yes   Ke=0   Ce=0\n"
    )
    s2k = tmp_path / "issue3.s2k"
    s2k.write_text(content)
    md = SAP2000Parser(s2k).parse().get_model_data()
    prop = md.link_properties["ISO_LIN"]
    # The DOF-specific ``TransKE`` spelling and the ``Fixed=Yes`` flags parse.
    assert prop.ke == pytest.approx([0.0, 5000.0, 5000.0, 0.0, 0.0, 0.0])
    assert prop.fixed == [True, False, False, True, True, True]

    mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
    assert "1" in mm.nodes  # link-only node retained, not dropped
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
    try:
        ab.build_domain()
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(3, 0.0, 1000.0, 0.0, 0.0, 0.0, 0.0)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-8, 30)
        ops.algorithm("Newton")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        # Non-singular: the coincident link carries an explicit global-axis
        # orientation rather than a degenerate (zero-length) local frame.
        assert ops.analyze(1) == 0
    finally:
        ops.wipe()


def test_coincident_link_without_axes_warns_global_fallback(caplog):
    """A coincident link with no reference-vector axes warns it is assuming
    global axes (its I→J direction is undefined)."""
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=0.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="ISO_1", node_i="1", node_j="2")],
        link_assignments={"ISO_1": "ISO_LIN"},
        link_properties={
            "ISO_LIN": LinkProperty(name="ISO_LIN", link_type="Linear", ke=[1000.0] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        with caplog.at_level(logging.WARNING):
            ab.build_domain()
        assert any("assuming global axes" in r.getMessage() for r in caplog.records)
    finally:
        ops.wipe()


def test_unsupported_link_warns_and_linearises():
    """An unsupported (multilinear) link warns and linearises; no stiffness errors."""
    import openseespy.opensees as ops

    from fea_toolkit._warnings import NotImplementedWarning
    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=1000.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="ISO_1", node_i="1", node_j="2")],
        link_assignments={"ISO_1": "RUB"},
        link_properties={
            "RUB": LinkProperty(name="RUB", link_type="Multilinear Elastic", ke=[1000.0] * 6)
        },
    )
    try:
        mm = preprocess_model(md, {})
        ab = AnalysisBuilder(mm, {"link_model": "nonlinear"})
        with pytest.warns(NotImplementedWarning, match="Multilinear Elastic"):
            ab.build_domain()
        assert len(ops.getEleTags()) == 1
        ops.wipe()

        # With no effective stiffness (and nothing fixed) there is nothing to
        # linearise onto — the one genuinely unbuildable case errors.
        md.link_properties["RUB"].ke = [0.0] * 6
        mm2 = preprocess_model(md, {})
        ab2 = AnalysisBuilder(mm2, {"link_model": "nonlinear"})
        with pytest.raises(NotImplementedError, match="Multilinear Elastic"):
            ab2.build_domain()
    finally:
        ops.wipe()


def test_tc_friction_isolator_builds_single_fp_bearing(caplog):
    """A T/C Friction Isolator emits singleFPBearing and warns about tension friction."""
    import logging

    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import FrictionIsolatorParams, LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=1000.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[LinkElement(link_id="ISO_1", node_i="1", node_j="2")],
        link_assignments={"ISO_1": "RUB"},
        link_properties={
            "RUB": LinkProperty(
                name="RUB",
                link_type="T/C Friction Isolator",
                ke=[1000.0] * 6,
                nonlinear_params=FrictionIsolatorParams(
                    k=[0.0, 5000.0, 5000.0, 0.0, 0.0, 0.0],
                    radius=2.0,
                    mu=0.05,
                    mu_fast=0.16,
                    rate=0.6,
                ),
            )
        },
    )
    try:
        mm = preprocess_model(md, {})
        ab = AnalysisBuilder(mm, {"link_model": "nonlinear"})
        import fea_toolkit.opensees._links as links_mod
        from fea_toolkit.opensees.recorder import RecordingOpenSees

        rec = RecordingOpenSees(ops)
        links_mod.ops = rec
        try:
            with caplog.at_level(logging.WARNING):
                ab.build_domain()
        finally:
            links_mod.ops = ops
        assert len(ops.getEleTags()) == 1
        element_types = [args[0] for name, args, _kw in rec.commands if name == "element"]
        assert element_types == ["singleFPBearing"]
        assert any("T/C Friction Isolator" in r.message for r in caplog.records)
    finally:
        ops.wipe()


def test_bearing_links_build():
    """Rubber/Friction Isolator links emit bearing elements (no raise)."""
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import (
        FrictionIsolatorParams,
        LinkElement,
        LinkProperty,
        RubberIsolatorParams,
    )

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=1000.0),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="B1", node_i="1", node_j="2"),
            LinkElement(link_id="B2", node_i="1", node_j="2"),
        ],
        link_assignments={"B1": "RUB", "B2": "FP"},
        link_properties={
            "RUB": LinkProperty(
                name="RUB",
                link_type="Rubber Isolator",
                ke=[1.0e6, 5000.0, 5000.0, 0.0, 0.0, 0.0],
                nonlinear_params=RubberIsolatorParams(
                    k=[0.0, 5000.0, 5000.0, 0.0, 0.0, 0.0],
                    fy=[0.0, 50.0, 50.0, 0.0, 0.0, 0.0],
                    ratio=0.1,
                ),
            ),
            "FP": LinkProperty(
                name="FP",
                link_type="Friction Isolator",
                ke=[1.0e6, 5000.0, 5000.0, 0.0, 0.0, 0.0],
                nonlinear_params=FrictionIsolatorParams(
                    k=[0.0, 5000.0, 5000.0, 0.0, 0.0, 0.0], radius=2.0, mu=0.06
                ),
            ),
        },
    )
    try:
        mm = preprocess_model(md, {})
        ab = AnalysisBuilder(mm, {"link_model": "nonlinear"})
        import fea_toolkit.opensees._links as links_mod
        from fea_toolkit.opensees.recorder import RecordingOpenSees

        rec = RecordingOpenSees(ops)
        links_mod.ops = rec
        try:
            ab.build_domain()
        finally:
            links_mod.ops = ops
        assert len(ops.getEleTags()) == 2  # one bearing element per link
        element_types = sorted(args[0] for name, args, _kw in rec.commands if name == "element")
        assert element_types == ["elastomericBearingPlasticity", "singleFPBearing"]
    finally:
        ops.wipe()


def test_link_orient_uses_reference_vectors_for_zero_length():
    """A zero-length link with CoordDir1=+Z is oriented vertically."""
    from fea_toolkit.model.sap_data import LinkElement, LinkProperty

    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=0.0),  # coincident
        },
        restraints={},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        link_connectivity=[
            LinkElement(link_id="ISO_1", node_i="1", node_j="2", coord_dir1="+Z", coord_dir2="+X")
        ],
        link_assignments={"ISO_1": "ISO_LIN"},
        link_properties={
            "ISO_LIN": LinkProperty(name="ISO_LIN", link_type="Linear", ke=[1000.0] * 6)
        },
    )
    mm = preprocess_model(md, {})
    ab = AnalysisBuilder(mm, {})
    vx, vy = ab._link_orient(mm.links[0])
    assert vx[2] == pytest.approx(1.0)  # U1 (axial) vertical
    assert vy[0] == pytest.approx(1.0)  # local 2 = +X
