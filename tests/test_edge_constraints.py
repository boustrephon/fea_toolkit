"""Tests for shell edge constraint detection and application."""

import openseespy.opensees as ops
import pytest

from fea_toolkit.model.sap_data import (
    AreaElement,
    Material,
    Node,
    SAPModelData,
    ShellSection,
)


def _build_test_model():
    """Build a SAPModelData with two adjacent shell areas.

    Coarse shell (area 1):  nodes [1, 2, 3, 4]
    Fine shell (area 2):    nodes [1, 5, 6, 2]

    Nodes 5 and 6 sit on the edge between 1 and 2 but are not
    connected to area 1 — they should be detected as unconnected.
    """
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 6.0, 0.0, 0.0),
        "3": Node("3", 3, 6.0, 4.0, 0.0),
        "4": Node("4", 4, 0.0, 4.0, 0.0),
        "5": Node("5", 5, 2.0, 0.0, 0.0),  # on edge 1-2
        "6": Node("6", 6, 4.0, 0.0, 0.0),  # on edge 1-2
    }
    mats = {"Concrete": Material("Concrete", "Concrete", E_mod=3e10)}
    shell_secs = {"Slab200": ShellSection("Slab200", "Shell", "Concrete", thickness=0.2)}
    areas = {
        "1": AreaElement("1", 1, ["1", "2", "3", "4"]),
        "2": AreaElement("2", 1, ["1", "5", "6", "2"]),
    }
    area_assignments = {"1": "Slab200", "2": "Slab200"}

    return SAPModelData(
        nodes=nodes,
        materials=mats,
        sections=shell_secs,
        area_elements=areas,
        area_assignments=area_assignments,
        # Minimal empties for the rest
        restraints={},
        frame_elements={},
        frame_assignments={},
        groups={},
        frame_auto_mesh={},
    )


# ── Tests ─────────────────────────────────────────────────────────────


class TestDetectUnconnectedEdges:
    """Tests for AnalysisBuilder.detect_unconnected_edges()."""

    def _make_builder(self):
        """Create a builder with a minimal model and OpenSees nodes."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _build_test_model()
        mm = preprocess_model(md, {"verbose": False, "create_shells": True})
        builder = AnalysisBuilder(mm, {"verbose": False})

        # Create nodes in OpenSees memory (no full build_domain needed)
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for nid, node in mm.nodes.items():
            ops.node(int(nid), node.x, node.y, node.z)

        return builder, ops

    def test_detect_finds_aligned_nodes(self):
        """Nodes 5 and 6 on edge 1-2 should be detected."""
        builder, ops = self._make_builder()
        reports = builder.detect_unconnected_edges(tolerance=1e-4)
        # Exactly 2 reports: node 5 and node 6, both on edge 1-2
        assert len(reports) == 2, f"Expected 2 reports, got {len(reports)}"
        # Build lookup by slave_node
        by_slave = {r["slave_node"]: r for r in reports}
        assert 5 in by_slave, f"Node 5 not found in {list(by_slave)}"
        assert 6 in by_slave, f"Node 6 not found in {list(by_slave)}"
        # Both should report the same master edge (1, 2) — deduped & sorted
        for r in reports:
            assert r["master_node_i"] == 1, f"Expected master_i=1, got {r['master_node_i']}"
            assert r["master_node_j"] == 2, f"Expected master_j=2, got {r['master_node_j']}"
        # Verify interpolation weights for node 5
        r5 = by_slave[5]
        assert r5["N1"] == pytest.approx(2.0 / 3.0, abs=1e-5)  # 1 - 2/6
        assert r5["N2"] == pytest.approx(1.0 / 3.0, abs=1e-5)  # 2/6
        # Verify interpolation weights for node 6
        r6 = by_slave[6]
        assert r6["N1"] == pytest.approx(1.0 / 3.0, abs=1e-5)  # 1 - 4/6
        assert r6["N2"] == pytest.approx(2.0 / 3.0, abs=1e-5)  # 4/6
        ops.wipe()

    def test_detect_returns_empty_for_no_misalignment(self):
        """Two shells sharing all edge nodes → no unconnected edges."""
        builder, ops = self._make_builder()
        # For this test we replace area 2 with one that shares nodes 1 and 2 directly
        mm = builder.mesh_model
        mm.area_elements["2"] = AreaElement("2", 1, ["1", "2", "3", "4"])
        reports = builder.detect_unconnected_edges(tolerance=1e-4)
        assert len(reports) == 0, f"Expected no reports, got {len(reports)}"
        ops.wipe()

    def test_detect_respects_tolerance(self):
        """A node just beyond tolerance should not be detected."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _build_test_model()
        mm = preprocess_model(md, {"verbose": False, "create_shells": True})
        builder = AnalysisBuilder(mm, {"verbose": False})
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        # Node 7 sits 0.5 mm off the edge 1-2 (very close but not on it)
        ops.node(1, 0.0, 0.0, 0.0)
        ops.node(2, 6.0, 0.0, 0.0)
        ops.node(7, 2.0, 0.0005, 0.0)  # 0.5 mm off
        # Add node 7 to model and area 2 so it's included in shell nodes
        mm.nodes["7"] = Node("7", 7, 2.0, 0.0005, 0.0)
        mm.area_elements["2"] = AreaElement("2", 1, ["1", "7", "2"])

        reports_tight = builder.detect_unconnected_edges(tolerance=1e-4)
        reports_loose = builder.detect_unconnected_edges(tolerance=1e-3)
        # Tight tolerance (0.1mm) should miss node 7 entirely
        assert len(reports_tight) == 0, f"Expected 0, got {len(reports_tight)}"
        # Loose tolerance (1mm) should catch exactly node 7 on edge 1-2
        assert len(reports_loose) == 1, f"Expected 1, got {len(reports_loose)}"
        r = reports_loose[0]
        assert r["slave_node"] == 7
        assert r["master_node_i"] == 1
        assert r["master_node_j"] == 2
        ops.wipe()


class TestApplyEdgeConstraints:
    """Tests for AnalysisBuilder.apply_edge_constraints()."""

    def _make_builder(self):
        """Create builder and OpenSees model with nodes."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _build_test_model()
        mm = preprocess_model(md, {"verbose": False, "create_shells": True})
        builder = AnalysisBuilder(mm, {"verbose": False})
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for nid, node in md.nodes.items():
            ops.node(int(nid), node.x, node.y, node.z)
        return builder, ops

    def test_apply_by_explicit_edges(self):
        """Explicit (coarse_edges, fine_nodes) creates MPCs."""
        builder, ops = self._make_builder()
        n = builder.apply_edge_constraints(
            coarse_edges=[(1, 2)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        # Spring method creates 2 elements per slave (one to each master),
        # so 2 slaves × 2 masters = 4 elements (vs 2 MPCs with penalty)
        assert n == 4, f"Expected 4 spring elements, got {n}"
        assert builder._edge_constraint_method == "spring"
        ops.wipe()
        ops.wipe()

    def test_apply_no_match_returns_zero(self):
        """No matching slave nodes → zero constraints applied."""
        builder, ops = self._make_builder()
        # fine_nodes that aren't on any edge
        n = builder.apply_edge_constraints(
            coarse_edges=[(3, 4)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        assert n == 0, f"Expected 0 constraints, got {n}"
        assert builder._edge_constraint_method is None
        ops.wipe()

    def test_apply_flag_persists(self):
        """_edge_constraint_method stays 'spring' after successful apply."""
        builder, ops = self._make_builder()
        assert builder._edge_constraint_method is None
        builder.apply_edge_constraints(
            coarse_edges=[(1, 2)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        assert builder._edge_constraint_method == "spring"
        # Running again should keep it 'spring'
        builder.apply_edge_constraints(
            coarse_edges=[(2, 3)],
            fine_nodes=[],
            tolerance=1e-4,
            verbose=False,
        )
        assert builder._edge_constraint_method == "spring"
        ops.wipe()

    def test_apply_with_no_edges_returns_zero(self):
        """No edges provided → 0 constraints, no crash."""
        builder, ops = self._make_builder()
        n = builder.apply_edge_constraints(
            coarse_edges=[],
            fine_nodes=[5, 6],
            verbose=False,
        )
        assert n == 0
        ops.wipe()


def _record_equation_constraints(monkeypatch):
    """Record ``ops.equationConstraint`` calls instead of emitting the real MPC.

    OpenSeesPy 3.8.0.0 leaks the equation MPC across ``ops.wipe()`` (see
    ``docs/constraint_detection.md``), which later crashes a ``Penalty`` /
    ``Lagrange`` handler — so the penalty tests pin the *emitted arguments*
    without creating the real (leaking) constraint.  ``raising=False`` lets the
    mock run on older OpenSeesPy builds that lack the command.
    """
    calls = []
    monkeypatch.setattr(ops, "equationConstraint", lambda *args: calls.append(args), raising=False)
    return calls


class TestApplyEdgeConstraintsPenalty:
    """Tests for AnalysisBuilder.apply_edge_constraints() with penalty method."""

    def _make_builder(self):
        """Create builder with penalty method and OpenSees model with nodes."""
        import openseespy.opensees as ops

        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _build_test_model()
        mm = preprocess_model(
            md, {"verbose": False, "create_shells": True, "constraint_method": "penalty"}
        )
        builder = AnalysisBuilder(mm, {"verbose": False, "constraint_method": "penalty"})
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for nid, node in md.nodes.items():
            ops.node(int(nid), node.x, node.y, node.z)
        return builder, ops

    def test_penalty_apply_by_explicit_edges(self, monkeypatch):
        """Explicit (coarse_edges, fine_nodes) emits the weighted equation MPCs."""
        calls = _record_equation_constraints(monkeypatch)
        builder, ops = self._make_builder()
        n = builder.apply_edge_constraints(
            coarse_edges=[(1, 2)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        assert n == 2, f"Expected 2 penalty constraints, got {n}"
        assert builder._edge_constraint_method == "penalty"
        # 2 slaves × 6 DOFs; each ties the slave DOF to the weighted master pair.
        # Slave 5 sits at 2/6 of the 1–2 span (N1=2/3, N2=1/3); slave 6 at 4/6
        # (N1=1/3, N2=2/3).
        assert len(calls) == 12
        for dof in range(1, 7):
            assert calls[dof - 1] == (
                5,
                dof,
                1.0,
                1,
                dof,
                pytest.approx(-2.0 / 3.0),
                2,
                dof,
                pytest.approx(-1.0 / 3.0),
            )
            assert calls[6 + (dof - 1)] == (
                6,
                dof,
                1.0,
                1,
                dof,
                pytest.approx(-1.0 / 3.0),
                2,
                dof,
                pytest.approx(-2.0 / 3.0),
            )
        ops.wipe()

    def test_penalty_no_match_returns_zero(self, monkeypatch):
        """No matching slave nodes → zero constraints applied."""
        _record_equation_constraints(monkeypatch)
        builder, ops = self._make_builder()
        n = builder.apply_edge_constraints(
            coarse_edges=[(3, 4)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        assert n == 0, f"Expected 0 constraints, got {n}"
        assert builder._edge_constraint_method is None
        ops.wipe()

    def test_penalty_flag_persists(self, monkeypatch):
        """_edge_constraint_method stays 'penalty' after successful apply."""
        _record_equation_constraints(monkeypatch)
        builder, ops = self._make_builder()
        assert builder._edge_constraint_method is None
        builder.apply_edge_constraints(
            coarse_edges=[(1, 2)],
            fine_nodes=[5, 6],
            tolerance=1e-4,
            verbose=False,
        )
        assert builder._edge_constraint_method == "penalty"
        # Second call with no matches should keep 'penalty'
        builder.apply_edge_constraints(
            coarse_edges=[(2, 3)],
            fine_nodes=[],
            tolerance=1e-4,
            verbose=False,
        )
        assert builder._edge_constraint_method == "penalty"
        ops.wipe()

    def test_penalty_with_no_edges_returns_zero(self, monkeypatch):
        """No edges provided → 0 constraints, no crash."""
        _record_equation_constraints(monkeypatch)
        builder, ops = self._make_builder()
        n = builder.apply_edge_constraints(
            coarse_edges=[],
            fine_nodes=[5, 6],
            verbose=False,
        )
        assert n == 0
        ops.wipe()


class TestAutoEdgeConstraints:
    """Tests for the declarative ``auto_edge_constraints`` build flag."""

    def _make_builder(self, auto: bool):
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _build_test_model()
        mm = preprocess_model(md, {"verbose": False, "create_shells": True})
        builder = AnalysisBuilder(mm, {"verbose": False, "auto_edge_constraints": auto})
        return builder

    def test_build_domain_auto_applies_detected_constraints(self):
        """``auto_edge_constraints=True`` detects + applies the tear on build."""
        builder = self._make_builder(True)
        try:
            builder.build_domain()
            assert builder._edge_constraint_method == "spring"
            # The fine nodes 5 and 6 on edge 1-2 are tied to the coarse edge:
            # two slaves × two masters = four twoNodeLink spring elements.  The
            # only 2-node elements in this model are those springs (the shells
            # carry 4 nodes each), so the 2-node element node-pairs are exactly
            # the four expected slave→master connections.
            spring_pairs = set()
            for tag in ops.getEleTags():
                enodes = ops.eleNodes(tag)
                if len(enodes) == 2:
                    spring_pairs.add(frozenset(enodes))
            assert spring_pairs == {
                frozenset((5, 1)),
                frozenset((5, 2)),
                frozenset((6, 1)),
                frozenset((6, 2)),
            }
        finally:
            ops.wipe()

    def test_build_domain_skips_when_flag_off(self):
        """Without the flag, build_domain leaves edge constraints unapplied."""
        builder = self._make_builder(False)
        try:
            builder.build_domain()
            assert builder._edge_constraint_method is None
        finally:
            ops.wipe()

    def test_reapply_is_a_noop_when_auto_flag_set(self):
        """``_reapply_edge_constraints`` does not double-apply under auto mode."""
        builder = self._make_builder(True)
        try:
            builder.build_domain()
            n_elems_before = len(ops.getEleTags())
            builder._reapply_edge_constraints()
            assert len(ops.getEleTags()) == n_elems_before, "constraints double-applied"
        finally:
            ops.wipe()
