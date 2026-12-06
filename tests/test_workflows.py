"""End-to-end workflow tests using the built-in cantilever sample model.

Each test exercises a complete workflow from model data through analysis,
verifying that the pipeline runs without errors.  Assertions are kept
minimal (the workflow completed, returned a dict with expected keys, etc.)
so they don't break when new features are added.
"""

import warnings

import numpy as np
import openseespy.opensees as ops
import pytest

from examples.sample_model import (
    make_nonlinear_sample_model,
    make_rc_frame_model,
    make_sample_model,
)
from fea_toolkit.io.s2k_parser import SAP2000Parser
from fea_toolkit.model.sap_data import (
    AngleSection,
    ChannelSection,
    DoubleAngleSection,
    TeeSection,
)

# ============================================================================
# Constants
# ============================================================================

_AB_CONFIG = {
    "element_type": "elasticBeamColumn",
    "verbose": False,
    "create_shells": False,
}


# ============================================================================
# Constants for nonlinear / fiber-based analysis
# ============================================================================

_NL_CONFIG = {
    "element_type": "dispBeamColumn",
    "create_fiber_sections": True,
    "use_elastic_sections": False,
    "verbose": False,
    "create_shells": False,
}


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def sample_md():
    """Built-in 10 m steel cantilever model (no external files needed)."""
    return make_sample_model()


@pytest.fixture
def sample_ab(sample_md):
    """AnalysisBuilder pre-configured with elastic sections (no shells).

    Uses the two-stage pipeline (Preprocessor + AnalysisBuilder).
    Tears down OpenSees global state after each test.
    """
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mesh_model = preprocess_model(sample_md, _AB_CONFIG)
    b = AnalysisBuilder(mesh_model, _AB_CONFIG)
    yield b
    ops.wipe()


@pytest.fixture
def sample_nl_md():
    """Built-in 10 m steel cantilever with an ISection (fiber-based).

    ``ISection.to_fiber_patches()`` succeeds, so
    :meth:`AnalysisBuilder.run_pushover_analysis` automatically rebuilds
    the domain with ``dispBeamColumn`` + fiber sections and produces a
    genuinely nonlinear (yielding) pushover curve.
    """
    return make_nonlinear_sample_model()


@pytest.fixture
def sample_nl_ab(sample_nl_md):
    """AnalysisBuilder for the nonlinear ISection cantilever.

    The initial domain is built with elastic sections (used for the
    modal analysis); the pushover step rebuilds with fiber sections
    internally via ``rebuild_with_fiber_sections()``.
    """
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mesh_model = preprocess_model(sample_nl_md, _AB_CONFIG)
    b = AnalysisBuilder(mesh_model, _AB_CONFIG)
    yield b
    ops.wipe()


@pytest.fixture
def sample_rc_md():
    """Built-in single-storey RC moment frame with fiber-capable sections.

    ``ConcreteRectangularSection`` (columns) and ``RectangularSection``
    (beams) both override ``to_fiber_patches()``, so
    :meth:`AnalysisBuilder.run_pushover_analysis` rebuilds the domain
    with ``dispBeamColumn`` + fiber sections and produces a genuinely
    nonlinear (yielding) pushover curve with meaningful ductility.
    """
    return make_rc_frame_model()


@pytest.fixture
def sample_rc_ab(sample_rc_md):
    """AnalysisBuilder for the single-storey RC moment frame.

    The initial domain is built with elastic sections (used for the
    modal analysis); the pushover step rebuilds with fiber sections
    internally via ``rebuild_with_fiber_sections()``.
    """
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    mesh_model = preprocess_model(sample_rc_md, _AB_CONFIG)
    b = AnalysisBuilder(mesh_model, _AB_CONFIG)
    yield b
    ops.wipe()


# ============================================================================
# Workflow: Build model
# ============================================================================


class TestBuildWorkflow:
    """Verify model building completes and produces expected structure."""

    def test_build_domain_returns_self(self, sample_ab):
        """``build_domain()`` returns the builder for fluent chaining.

        Regression test: the documented canonical one-liner
        ``AnalysisBuilder(mesh, {}).build_domain()`` previously yielded
        ``None`` (the method returned nothing), so the chained form broke
        at the next call.
        """
        assert sample_ab.build_domain() is sample_ab

    def test_build_creates_frame_tag_map(self, sample_ab):
        """Build produces an element-tag mapping for load application."""
        sample_ab.build_domain()
        assert "1" in sample_ab.frame_tag_map
        assert sample_ab.frame_tag_map["1"] == 1

    def test_build_sets_load_totals(self, sample_ab):
        """Build accumulates applied load totals per pattern."""
        sample_ab.build_domain()
        assert hasattr(sample_ab, "load_totals")
        # Note: load_totals may be empty after build_domain() alone;
        # they are populated during run_static_analysis().
        # This test just verifies the attribute exists.

    def test_build_with_split_elements(self):
        """A split parent is excluded and its children reach the domain."""
        from fea_toolkit.model.sap_data import (
            FrameElement,
            Material,
            Node,
            RectangularSection,
            Restraint,
            SAPModelData,
        )
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        # One 10 m member with a collinear mid-span joint.  Splitting only
        # happens for elements flagged ``AtJoints``
        # (see ``geometry.split_elements_at_joints``); the demo sample model is
        # a single element with nothing on it, so it cannot exercise this path.
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 5.0, 0.0, 0.0),
            "3": Node("3", 3, 10.0, 0.0, 0.0),
        }
        md = SAPModelData(
            nodes=nodes,
            restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
            materials={"S": Material("S", "Steel", E_mod=200e9, nu=0.3)},
            sections={
                "R": RectangularSection(
                    "R",
                    "Rectangular",
                    "S",
                    A=0.01,
                    I33=1e-4,
                    I22=1e-4,
                    J=1e-4,
                    depth=0.3,
                    bf=0.2,
                )
            },
            frame_elements={"1": FrameElement("1", 1, "1", "3")},
            area_elements={},
            frame_assignments={"1": "R"},
            area_assignments={},
            groups={},
            frame_auto_mesh={"1": {"AtJoints": True}},
        )
        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": True,
            "verbose": False,
            "create_shells": False,
        }
        mm = preprocess_model(md, cfg)

        parent = mm.frame_elements["1"]
        assert parent.inactive, "the mid-span joint should have split the element"
        children = [mm.frame_elements[cid] for cid in parent.child_ids]
        assert len(children) == 2

        ab = AnalysisBuilder(mm, cfg)
        try:
            ab.build_domain()
            tags = set(ops.getEleTags())
            # The inactive parent is not built; both children are.
            assert parent.elem_tag not in tags
            assert {c.elem_tag for c in children} == tags
        finally:
            ops.wipe()

    def test_rebuild_preserves_geometry(self, sample_md):
        """Rebuilding with different pattern scales does not corrupt the model.

        Captures node coordinates and element tags after the first
        rebuild, then asserts they are unchanged after the second rebuild.
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}
        mm = preprocess_model(sample_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            r1 = b.run_static_analysis(pattern_scales={"DEAD": 1.0})
            # Capture geometry after first rebuild
            node_tags_1 = sorted(ops.getNodeTags())
            coords_1 = {t: tuple(ops.nodeCoord(t)) for t in node_tags_1}
            ele_tags_1 = sorted(ops.getEleTags())

            r2 = b.run_static_analysis(pattern_scales={"DEAD": 1.0, "WIND": 0.5})
            # Capture geometry after second rebuild
            node_tags_2 = sorted(ops.getNodeTags())
            coords_2 = {t: tuple(ops.nodeCoord(t)) for t in node_tags_2}
            ele_tags_2 = sorted(ops.getEleTags())

            assert r1 is not None
            assert r2 is not None
            assert node_tags_1 == node_tags_2, "Node tags changed on rebuild"
            assert coords_1 == coords_2, "Node coordinates changed on rebuild"
            assert ele_tags_1 == ele_tags_2, "Element tags changed on rebuild"
        finally:
            ops.wipe()


# ============================================================================
# Workflow: Static analysis
# ============================================================================


class TestStaticAnalysisWorkflow:
    """End-to-end linear static analysis via AnalysisBuilder."""

    @pytest.fixture
    def static_ab(self, sample_md):
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}
        mm = preprocess_model(sample_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        yield b
        ops.wipe()

    def test_static_analysis_returns_dict(self, sample_ab):
        """Static analysis produces a result dict with nodal data and reactions."""
        sample_ab.build_domain()
        results = sample_ab.run_static_analysis(extract_reactions=True)
        assert isinstance(results, dict)
        assert "nodal_displacements" in results

    def test_static_analysis_displacements(self, static_ab):
        """Cantilever tip displaces under lateral wind load."""
        static_ab.build_domain()
        results = static_ab.run_static_analysis(
            pattern_scales={"WIND": 1.0},
            extract_reactions=True,
        )
        # AnalysisBuilder keys nodal displacements by node_id (string)
        disp = results.get("nodal_displacements", {})
        assert "2" in disp, f"node '2' not in displacements: {list(disp.keys())}"
        dx, _dy, _dz = disp["2"][:3]
        assert abs(dx) > 1e-6, f"top node X displacement is zero under wind (dx={dx})"

    def test_static_element_forces(self, sample_ab):
        """Element end-forces can be extracted after static analysis."""
        sample_ab.build_domain()
        sample_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        forces = sample_ab.extract_static_element_forces()
        assert isinstance(forces, dict)
        assert len(forces) > 0, "extract_static_element_forces() returned empty dict"
        tag = next(iter(forces.keys()))
        f = forces[tag]
        assert "Fx" in f
        assert "Mz" in f

    def test_static_gravity_vs_pattern(self, static_ab):
        """Multiple static analyses can be run sequentially with different load sets."""
        static_ab.build_domain()
        r1 = static_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        r2 = static_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0, "WIND": 1.0},
        )
        assert isinstance(r1, dict)
        assert isinstance(r2, dict)
        assert "nodal_displacements" in r1
        assert "nodal_displacements" in r2
        # AnalysisBuilder keys by node_id (string)
        assert "2" in r1["nodal_displacements"]
        assert "2" in r2["nodal_displacements"]
        d1 = r1["nodal_displacements"]["2"]
        d2 = r2["nodal_displacements"]["2"]
        assert abs(d2[0]) >= abs(d1[0]) - 1e-12, (
            f"X displacement did not increase with wind ({d1[0]} → {d2[0]})"
        )

    def test_static_reactions_equilibrium(self, static_ab):
        """Reactions at restrained nodes balance applied gravity loads.

        Compares summed vertical reactions against the applied load totals
        from builder.load_totals, verifying equilibrium: ΣFz_reactions ≈
        -ΣFz_applied.
        """
        static_ab.build_domain()
        results = static_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
            extract_reactions=True,
        )
        # AnalysisBuilder returns 'reactions' keyed by node_id, not summed
        reactions = results.get("reactions", {})
        assert reactions, "reactions missing or empty"
        summed_fz = sum(r.get("fz", 0) for r in reactions.values())
        assert abs(summed_fz) > 1e-6, f"vertical reaction Fz sum is near zero: {summed_fz}"

        # ── Verify equilibrium against applied load totals ─────────
        # load_totals maps pattern_name -> total vector magnitude in
        # opensees coordinate system (positive = upward at nodes).
        # Reactions are also in the opensees system (positive = upward).
        # For a DEAD load (gravity), applied_Fz_total should be negative
        # (downward), whereas reactions sum to positive (upward).
        load_totals = getattr(static_ab, "load_totals", {})
        if "DEAD" in load_totals:
            applied_fz = load_totals["DEAD"]
            # Equilibrium: ΣFz_reaction ≈ ΣFz_applied (both store
            # positive magnitudes in their respective sign conventions).
            # The scalar load_totals is the magnitude of applied loads,
            # while summed_fz is the reaction resultant — they should
            # be equal in magnitude.
            ratio = abs(summed_fz - applied_fz) / max(abs(applied_fz), 1.0)
            assert ratio < 0.10, (
                f"Equilibrium check failed: applied Fz = {applied_fz:.2f}, "
                f"reaction Fz = {summed_fz:.2f}, ratio = {ratio:.4f} (> 0.10)"
            )

    def test_static_self_weight_consistency(self, static_ab, sample_md):
        """Applied self-weight loads match expected values from geometry."""
        from fea_toolkit.model.checks import check_self_weight_consistency

        static_ab.build_domain()
        # Create DEAD loads to populate _sw_load_totals (build_domain alone
        # does not create loads — that happens in create_loads).
        static_ab.create_loads(pattern_scales={"DEAD": 1.0})
        report = check_self_weight_consistency(
            sample_md,
            load_totals=static_ab._sw_load_totals,
            verbose=False,
        )
        assert report["passed"], (
            f"Self-weight mismatch: expected {report['expected']}, "
            f"applied {report['applied']} "
            f"(disc. {report['discrepancy']} > tol. {report['tolerance']})"
        )
        # 10 m cantilever with real UB305×165×40 section (A = 0.00509434 m²,
        # steel unit_weight 78500 N/m³): 0.00509434 × 78500 × 10 ≈ 3999.06 N.
        assert abs(report["expected"] - 3999.0569) < 1.0
        # Weight is grouped by section and by material — both conserve the
        # total expected weight.
        assert report["by_material"]
        assert sum(report["by_section"].values()) == pytest.approx(report["expected"])
        assert sum(report["by_material"].values()) == pytest.approx(report["expected"])


# ============================================================================
# Workflow: Modal analysis
# ============================================================================


class TestSeismicMassComponents:
    """Load-pattern mass obeys SAP2000's global-Z (downward-positive) rule."""

    def test_vertical_load_factor(self):
        """Gravity-family directions are +1, Global Z is -1, others None."""
        from fea_toolkit.opensees._runner_static import _vertical_load_factor

        assert _vertical_load_factor("Gravity") == 1.0
        assert _vertical_load_factor("gravity") == 1.0
        assert _vertical_load_factor("Projected") == 1.0
        assert _vertical_load_factor("Z") == -1.0
        for no_vertical in ("X", "Y", "LocalX", "LocalY", "LocalZ", "", None):
            assert _vertical_load_factor(no_vertical) is None

    def test_horizontal_loads_excluded_and_z_sign_flipped(self):
        """Only global-Z frame loads contribute; Z loads are sign-flipped."""
        from fea_toolkit.model.sap_data import FrameDistributedLoad
        from fea_toolkit.opensees._runner_static import StaticRunnerMixin

        class _Node:
            def __init__(self, x, y, z):
                self.x, self.y, self.z = x, y, z

        class _Elem:
            inactive = False
            node_i = "1"
            node_j = "2"

        class _Mesh:
            def __init__(self):
                self.nodes = {"1": _Node(0.0, 0.0, 0.0), "2": _Node(0.0, 0.0, 1.0)}

        class _Runner(StaticRunnerMixin):
            pass

        def _load(direction, val, load_type="Force"):
            return FrameDistributedLoad(
                pattern="DEAD",
                frame_id="F1",
                direction=direction,
                load_type=load_type,
                shape="Uniform",
                val_a=val,
                val_b=val,
                rdist_a=0.0,
                rdist_b=1.0,
                dist_a=0.0,
                dist_b=1.0,
            )

        runner = _Runner()
        elements = {"F1": _Elem()}
        g = 10.0  # simple round number so the expected mass is obvious

        def _mass(load):
            return runner._mass_from_dist_loads(_Mesh(), elements, [load], {}, g, ["DEAD"])

        assert _mass(_load("Gravity", 20.0)) == pytest.approx(2.0)
        assert _mass(_load("Z", 20.0)) == pytest.approx(-2.0)  # +Z is up
        assert _mass(_load("Z", -20.0)) == pytest.approx(2.0)  # downward
        assert _mass(_load("X", 20.0)) == pytest.approx(0.0)
        assert _mass(_load("Y", 20.0)) == pytest.approx(0.0)
        assert _mass(_load("Gravity", 20.0, load_type="Moment")) == pytest.approx(0.0)

    def test_mass_components_populated(self, sample_ab):
        """compute_seismic_masses() records a per-source breakdown."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        components = sample_ab.mass_components
        assert set(components) == {"elements", "masses", "loads"}
        # The sample model's MASS SOURCE draws on element self-weight.
        assert components["elements"] > 0.0
        # The component totals must add up to the lumped nodal mass.
        total = sum(sample_ab.node_masses.values())
        assert sum(components.values()) == pytest.approx(total, rel=1e-9)

    def test_mass_source_fallback_draws_added_masses(self, sample_ab, monkeypatch):
        """No MASS SOURCE: the fallback still applies joint added masses."""
        mm = sample_ab.mesh_model
        mm.mass_sources = {}
        mm.added_masses = {"2": 50.0}
        mm.added_rotational_masses = {"2": (1.0, 2.0, 3.0)}
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        assert sample_ab.mass_components["masses"] == pytest.approx(50.0)
        assert sample_ab.node_masses["2"] > 50.0
        assert sample_ab.node_rotational_masses["2"] == pytest.approx((1.0, 2.0, 3.0))

    def test_rotational_mass_off_by_default(self, sample_ab):
        """Joint mass moments of inertia are ignored unless opted in."""
        mm = sample_ab.mesh_model
        mm.added_rotational_masses = {"2": (1.0, 2.0, 3.0)}
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_rotational_masses == {}
        tag = mm.nodes["2"].node_tag
        assert list(ops.nodeMass(tag))[3:] == pytest.approx([0.0, 0.0, 0.0])

    def test_rotational_mass_applied_when_enabled(self, sample_ab, monkeypatch):
        """``config["rotational_mass"]`` applies inertia to the rotational DOFs."""
        mm = sample_ab.mesh_model
        mm.added_rotational_masses = {"2": (1.0, 2.0, 3.0)}
        # MASS SOURCE must select ``Masses`` for joint inertia to apply.
        next(iter(mm.mass_sources.values())).masses = True
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_rotational_masses == {"2": (1.0, 2.0, 3.0)}
        m = sample_ab.node_masses["2"]
        assert m > 0.0
        tag = mm.nodes["2"].node_tag
        assert list(ops.nodeMass(tag)) == pytest.approx([m, m, m, 1.0, 2.0, 3.0])

    def test_rotational_mass_non_global_skipped(self, sample_ab, monkeypatch, caplog):
        """Non-``Global`` inertia cannot be represented and is skipped with a warning."""
        import logging

        mm = sample_ab.mesh_model
        mm.added_rotational_masses = {}
        mm.added_rotational_mass_coord_sys = {"2": "Local"}
        next(iter(mm.mass_sources.values())).masses = True
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        sample_ab.build_domain()
        with caplog.at_level(logging.WARNING):
            sample_ab.compute_seismic_masses()
        assert sample_ab.node_rotational_masses == {}
        assert any("skipped" in r.message for r in caplog.records)
        tag = mm.nodes["2"].node_tag
        assert list(ops.nodeMass(tag))[3:] == pytest.approx([0.0, 0.0, 0.0])

    def test_element_rotational_inertia_axis_aligned(self, sample_ab, monkeypatch):
        """A vertical member's self-mass rotary inertia lands on the global axes."""
        from fea_toolkit.utils import g_from_units

        mm = sample_ab.mesh_model
        monkeypatch.setitem(sample_ab.config, "element_rotational_inertia", True)
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()

        g = g_from_units(mm.units)
        rho = mm.materials["Steel"].unit_weight / g
        sec = mm.sections["UB300"]
        length = 10.0
        # Vertical column: local 1 → Z, local 2 → X, local 3 → Y, half per node.
        expected = (
            rho * length * sec.I22 / 2,
            rho * length * sec.I33 / 2,
            rho * length * (sec.I22 + sec.I33) / 2,
        )
        assert sample_ab.node_rotational_masses["1"] == pytest.approx(expected, rel=1e-9)
        assert sample_ab.node_rotational_masses["2"] == pytest.approx(expected, rel=1e-9)

    def test_element_rotational_inertia_applies_mmod(self, sample_ab, monkeypatch):
        """Member rotary inertia is scaled by the same MMod as translational mass."""
        from fea_toolkit.utils import g_from_units

        mm = sample_ab.mesh_model
        mm.sections["UB300"].modifiers["MMod"] = 0.5
        monkeypatch.setitem(sample_ab.config, "element_rotational_inertia", True)
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()

        g = g_from_units(mm.units)
        rho = mm.materials["Steel"].unit_weight / g
        sec = mm.sections["UB300"]
        length = 10.0
        expected = (
            rho * length * sec.I22 * 0.5 / 2,
            rho * length * sec.I33 * 0.5 / 2,
            rho * length * (sec.I22 + sec.I33) * 0.5 / 2,
        )
        assert sample_ab.node_rotational_masses["1"] == pytest.approx(expected, rel=1e-9)
        assert sample_ab.node_rotational_masses["2"] == pytest.approx(expected, rel=1e-9)

    def test_mmod_zero_suppresses_member_mass(self, sample_ab):
        """An explicit zero MMod suppresses a member's mass contribution."""
        mm = sample_ab.mesh_model
        mm.sections["UB300"].modifiers["MMod"] = 0.0
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        assert sample_ab.mass_components["elements"] == pytest.approx(0.0)
        assert sum(sample_ab.node_masses.values()) == pytest.approx(0.0)
        tag = mm.nodes["2"].node_tag
        assert list(ops.nodeMass(tag)) == pytest.approx([0.0, 0.0, 0.0, 0.0, 0.0, 0.0])

    def test_mmod_positive_scales_member_mass(self, sample_ab):
        """A positive MMod scales the translational member mass."""
        mm = sample_ab.mesh_model
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        baseline = sample_ab.mass_components["elements"]

        mm.sections["UB300"].modifiers["MMod"] = 0.5
        sample_ab.compute_seismic_masses()
        assert sample_ab.mass_components["elements"] == pytest.approx(baseline * 0.5)

    def test_element_rotational_inertia_inclined_warns(self, caplog):
        """An inclined member drops off-diagonal terms and warns once."""
        import logging
        from types import SimpleNamespace

        from fea_toolkit.opensees._runner_static import StaticRunnerMixin

        class _Runner(StaticRunnerMixin):
            pass

        runner = _Runner()
        runner.config = {"element_rotational_inertia": True}
        runner.mesh_model = SimpleNamespace(
            nodes={
                "1": SimpleNamespace(x=0.0, y=0.0, z=0.0),
                "2": SimpleNamespace(x=3.0, y=0.0, z=4.0),
            },
            frame_elements={"E1": SimpleNamespace(inactive=False, node_i="1", node_j="2")},
            frame_assignments={"E1": "S"},
            sections={"S": SimpleNamespace(material="Steel", A=0.01, I33=3e-4, I22=2e-4, J=1e-5)},
            materials={"Steel": SimpleNamespace(unit_weight=78500.0)},
        )
        with caplog.at_level(logging.WARNING):
            out = runner._element_rotational_inertia(runner.mesh_model, g=10.0)

        # The trace of the inertia tensor is preserved under rotation, so the
        # kept diagonal sums to ρ·L·2·(I22 + I33), halved per node.
        rho = 78500.0 / 10.0
        trace = rho * 5.0 * 2 * (2e-4 + 3e-4)
        for nid in ("1", "2"):
            ixx, iyy, izz = out[nid]
            assert ixx + iyy + izz == pytest.approx(trace / 2)
        warnings = [r for r in caplog.records if "diagonalized" in r.message]
        assert len(warnings) == 1

    def test_element_and_joint_rotational_mass_merge(self, sample_ab, monkeypatch):
        """Joint inertia and element-derived rotary inertia sum per node."""
        mm = sample_ab.mesh_model
        mm.added_rotational_masses = {"2": (1.0, 2.0, 3.0)}
        next(iter(mm.mass_sources.values())).masses = True
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        monkeypatch.setitem(sample_ab.config, "element_rotational_inertia", True)
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        base = sample_ab.node_rotational_masses["1"]  # element-derived only
        top = sample_ab.node_rotational_masses["2"]  # element-derived + joint
        assert base[0] > 0.0
        assert (top[0] - base[0], top[1] - base[1], top[2] - base[2]) == pytest.approx(
            (1.0, 2.0, 3.0)
        )

    def test_mass_enable_disable_enable_on_same_domain(self, sample_ab, monkeypatch):
        """Enable→disable→enable the rotational-mass flag on one domain.

        The reset path must re-assign stale nodes with exact zeros (no 1e-6
        regularization), keeping the OpenSees domain consistent with
        ``node_masses`` / ``_total_seismic_mass``.
        """
        mm = sample_ab.mesh_model
        mm.added_rotational_masses = {"2": (1.0, 2.0, 3.0)}
        next(iter(mm.mass_sources.values())).masses = True
        tag = mm.nodes["2"].node_tag

        sample_ab.build_domain()

        # Enable.
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        sample_ab.compute_seismic_masses()
        assert list(ops.nodeMass(tag))[3:] == pytest.approx([1.0, 2.0, 3.0])

        # Disable on the same domain (no rebuild) — exact zeros.
        monkeypatch.setitem(sample_ab.config, "rotational_mass", False)
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_rotational_masses == {}
        assert list(ops.nodeMass(tag))[3:] == pytest.approx([0.0, 0.0, 0.0])

        # Re-enable on the same domain.
        monkeypatch.setitem(sample_ab.config, "rotational_mass", True)
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_rotational_masses == {"2": (1.0, 2.0, 3.0)}
        assert list(ops.nodeMass(tag))[3:] == pytest.approx([1.0, 2.0, 3.0])

    def test_removed_translational_mass_resets_to_exact_zero(self, sample_ab):
        """A node that loses its translational mass is re-assigned exact zero."""
        mm = sample_ab.mesh_model
        source = next(iter(mm.mass_sources.values()))
        tag = mm.nodes["2"].node_tag

        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_masses["2"] > 0.0

        # Disable the only mass source (element self-weight) on the same domain.
        source.elements = False
        sample_ab.compute_seismic_masses()
        assert sample_ab.node_masses == {}
        assert sample_ab._total_seismic_mass == 0.0
        # The domain must show exact zero, matching node_masses (not 1e-6).
        assert list(ops.nodeMass(tag))[:3] == pytest.approx([0.0, 0.0, 0.0])

    def test_net_negative_mass_excluded_from_solver(self, sample_ab):
        """A node whose loads net to negative mass is excluded from the solver."""
        from fea_toolkit.model.sap_data import JointLoad, MassSource

        mm = sample_ab.mesh_model
        # Isolate mass to the joint-loads source only (no self-weight / added mass).
        mm.mass_sources = {"MS": MassSource(name="MS", loads=True, load_pattern={"UP": 1.0})}
        mm.joint_loads = [JointLoad(pattern="UP", node_id="2", fz=+20.0)]  # upward → negative mass
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        tag = mm.nodes["2"].node_tag
        # The signed (net-negative) value is kept for net accounting ...
        assert sample_ab.node_masses["2"] < 0.0
        # ... but the solver sees exact zero, never a negative mass.
        assert list(ops.nodeMass(tag))[:3] == pytest.approx([0.0, 0.0, 0.0])

    def test_negative_mass_canceled_by_positive(self, sample_ab):
        """Equal downward and upward joint loads cancel to zero, not negative."""
        from fea_toolkit.model.sap_data import JointLoad, MassSource

        mm = sample_ab.mesh_model
        mm.mass_sources = {"MS": MassSource(name="MS", loads=True, load_pattern={"PAT": 1.0})}
        mm.joint_loads = [
            JointLoad(pattern="PAT", node_id="2", fz=-20.0),  # downward → +mass
            JointLoad(pattern="PAT", node_id="2", fz=+20.0),  # upward → -mass
        ]
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        tag = mm.nodes["2"].node_tag
        assert sample_ab.node_masses["2"] == pytest.approx(0.0, abs=1e-12)
        assert list(ops.nodeMass(tag))[:3] == pytest.approx([0.0, 0.0, 0.0])


class TestModalAnalysisWorkflow:
    """End-to-end eigenvalue / modal analysis."""

    def test_modal_analysis_returns_keys(self, sample_ab):
        """Modal analysis returns periods, eigenvalues, and frequencies."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        assert isinstance(modal, dict)
        assert "periods" in modal
        assert "eigenvalues" in modal
        assert "frequencies" in modal
        assert len(modal["periods"]) == 3
        assert len(modal["eigenvalues"]) == 3
        assert len(modal["frequencies"]) == 3

    def test_modal_first_period_positive(self, sample_ab):
        """Fundamental period of a 10 m steel cantilever is in a reasonable range."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        T1 = modal["periods"][0]
        assert 0.01 < T1 < 10.0, f"T1={T1} outside plausible range"

    def test_eigen_solver_rejects_ritz_and_gravity_prestep(self, sample_ab):
        """``ritz`` and ``gravity_prestep`` are not eigen solvers — they fail fast.

        "Ritz" names load-dependent Ritz vectors (a separate, not-yet-implemented
        method), and the gravity pre-step is the ``gravity_prestep`` flag — neither
        is a solver name, so the former solver spellings must raise rather than be
        silently remapped to ARPACK.
        """
        for bad in ("ritz", "gravity_prestep"):
            with pytest.raises(ValueError, match="eigen_solver"):
                sample_ab.run_modal_analysis(eigen_solver=bad)

    def test_extract_mode_shapes(self, sample_ab):
        """Mode shapes can be extracted after eigenvalue analysis."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        sample_ab.run_modal_analysis(num_modes=2)
        shapes = sample_ab.extract_mode_shapes(num_modes=2)
        assert isinstance(shapes, dict)
        assert 0 in shapes, "mode 0 missing from shapes"
        assert 1 in shapes, "mode 1 missing from shapes"
        assert len(shapes) == 2, f"expected 2 modes, got {len(shapes)}"


# ============================================================================
# Workflow: Pushover analysis
# ============================================================================


class TestPushoverWorkflow:
    """End-to-end non-linear pushover analysis (truss-brace approach)."""

    def test_pushover_uniform_returns_keys(self, sample_nl_ab):
        """Uniform-mass-proportional pushover produces a capacity curve."""
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        assert isinstance(results, dict)
        assert "control_disp" in results
        assert "base_shear" in results
        assert "step" in results
        assert len(results["control_disp"]) > 1, "uniform: control_disp empty"
        assert len(results["base_shear"]) > 1, "uniform: base_shear empty"
        assert len(results["step"]) > 1, "uniform: step empty"
        assert abs(results["base_shear"][-1]) > 1e-6, "uniform: final base_shear zero"

    def test_pushover_triangular_returns_keys(self, sample_nl_ab):
        """Triangular (ELF) pushover produces a valid capacity curve."""
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="triangular",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        assert isinstance(results, dict)
        assert "control_disp" in results
        assert "base_shear" in results
        assert "step" in results
        assert len(results["control_disp"]) > 1, "triangular: control_disp empty"
        assert len(results["base_shear"]) > 1, "triangular: base_shear empty"
        assert abs(results["base_shear"][-1]) > 1e-6, "triangular: final base_shear zero"

    def test_pushover_pattern_returns_keys(self, sample_nl_ab):
        """SAP2000-pattern-based pushover uses existing distributed loads."""
        sample_nl_ab.build_domain()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="pattern",
            lateral_pattern_name="WIND",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        assert isinstance(results, dict)
        assert "control_disp" in results
        assert "base_shear" in results
        assert "step" in results
        assert len(results["control_disp"]) > 1, "pattern: control_disp empty"
        assert len(results["base_shear"]) > 1, "pattern: base_shear empty"
        assert abs(results["base_shear"][-1]) > 1e-6, "pattern: final base_shear near zero"

    def test_recording_honours_per_block_flags_and_stride(self, sample_nl_ab):
        """Per-block flags record only the requested blocks, and stride subsamples."""
        sample_nl_ab.config.update(
            {
                "record_pushover_steps": True,
                "pushover_record_node_disp": True,
                "pushover_record_frame_forces": False,
                "pushover_record_shell_forces": False,
                "pushover_step_stride": 2,
            }
        )
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )

        step_results = results.get("step_results")
        assert step_results, "recording produced no step results"
        # Stride 2 over 5 steps records steps 2 and 4 (converged ones).
        assert [sd["step"] for sd in step_results] == [2, 4]
        for sd in step_results:
            assert sd["node_displacements"], "node displacements should be recorded"
            assert sd["frame_forces"] == {}, "frame forces were disabled"
            assert sd["shell_forces"] == {}, "shell forces were disabled"

    def test_recording_section_deformations(self, sample_nl_ab):
        """Section deformations are recorded for fiber frames when requested."""
        sample_nl_ab.config.update(
            {
                "record_pushover_steps": True,
                "pushover_record_section_deformations": True,
                "pushover_record_node_disp": False,
                "pushover_record_frame_forces": False,
                "pushover_record_shell_forces": False,
            }
        )
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )

        step_results = results.get("step_results")
        assert step_results, "recording produced no step results"
        recorded = [sd.get("section_deformations") or {} for sd in step_results]
        assert any(recorded), "section deformations should be recorded"

        _eid, sdef = next(iter(recorded[-1].items()))
        assert set(sdef) == {"nums", "axial", "ky", "kz", "torsion"}
        assert sdef["nums"], "expected at least one integration point"
        assert (
            len(sdef["nums"])
            == len(sdef["axial"])
            == len(sdef["ky"])
            == len(sdef["kz"])
            == len(sdef["torsion"])
        )

    def test_pushover_raises_on_non_fiber_section(self, sample_ab):
        """Pushover on an elastic-only (base Section) model raises, not falls back."""
        sample_ab.build_domain()
        with pytest.raises(ValueError, match="fiber-capable frame sections"):
            sample_ab.run_pushover_analysis(
                gravity_patterns={"DEAD": 1.0},
                lateral_load_type="uniform",
                lateral_direction="X",
                control_node_tag=2,
                max_disp=0.1,
                num_steps=5,
                print_progress=False,
            )

    def test_pushover_ignores_unused_section_definition(self, sample_nl_ab):
        """An unused non-fiber section definition must not block a fiber pushover."""
        from fea_toolkit.model.sap_data import GeneralSection

        sample_nl_ab.mesh_model.sections["UNUSED_GEN"] = GeneralSection(
            name="UNUSED_GEN", shape="General", material="Steel"
        )
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.05,
            num_steps=3,
            print_progress=False,
        )
        assert "control_disp" in results

    def test_pushover_raises_without_yielding_mechanism(self):
        """A model with no active nonlinear mechanism raises, not silently degrades."""
        from fea_toolkit.model.mesh_model import MeshModel
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

        mm = MeshModel(
            nodes={},
            frame_elements={},
            frame_assignments={},
            area_elements={},
            area_assignments={},
            frame_dist_loads=[],
        )
        ab = AnalysisBuilder(mm, {"verbose": False})
        with pytest.raises(ValueError, match="active nonlinear yielding mechanism"):
            ab.run_pushover_analysis(
                gravity_patterns={"DEAD": 1.0},
                lateral_load_type="uniform",
                lateral_direction="X",
                max_disp=0.05,
                num_steps=3,
                print_progress=False,
            )


# ============================================================================
# Workflow: P6a steel-shape fiber sections end-to-end (parser → builder)
# ============================================================================
#
# The four `to_fiber_patches()` implementations added 2026-08-25
# (Channel / Angle / DoubleAngle / Tee) are unit-tested in
# tests/test_model.py; this class proves they flow through the real `.s2k`
# parser (shape dispatch + dimension extraction), the Preprocessor, and the
# AnalysisBuilder fiber-section rebuild without tripping the
# NotImplementedError → elastic-fallback warning.

# (shape, Section class, FRAME SECTION PROPERTIES 01 - GENERAL row columns)
_STEEL_SHAPE_SECTIONS = [
    (
        "Channel",
        ChannelSection,
        "SectionName=SEC1   Shape=Channel   Material=Steel   t3=0.2   t2=0.1   tf=0.01   tw=0.008   Area=0.00264   I33=1.19E-05   I22=4.53E-07   TorsConst=1.0E-06",
    ),
    (
        "Angle",
        AngleSection,
        "SectionName=SEC1   Shape=Angle   Material=Steel   t3=0.1   t2=0.1   tf=0.01   tw=0.01   Area=0.0019   I33=2.4E-06   I22=2.4E-06   TorsConst=1.0E-06",
    ),
    (
        "Double Angle",
        DoubleAngleSection,
        'SectionName=SEC1   Shape="Double Angle"   Material=Steel   t3=0.1   t2=0.1   tf=0.01   tw=0.01   DIS=0.01   Area=0.004   I33=4.8E-06   I22=4.8E-06   TorsConst=1.0E-06',
    ),
    (
        "Tee",
        TeeSection,
        "SectionName=SEC1   Shape=Tee   Material=Steel   t3=0.2   t2=0.1   tf=0.01   tw=0.008   Area=0.00308   I33=1.5E-05   I22=2.0E-06   TorsConst=1.0E-06",
    ),
]


def _parse_steel_shape_cantilever(tmp_path, section_row):
    """Parse a minimal 10 m steel cantilever whose frame section is the given row.

    The row carries the ``FRAME SECTION PROPERTIES 01 - GENERAL`` columns
    for the shape under test; the rest of the model mirrors
    ``make_sample_model()`` — a single fixed-base 10 m column with DEAD
    gravity and a uniform WIND lateral load (the pattern pushover source).
    """
    content = (
        "File steel_shape.s2k was saved on m/d/yy at h:mm:ss\n"
        'TABLE:  "JOINT COORDINATES"\n'
        "   Joint=1   CoordSys=GLOBAL   CoordType=Cartesian   XorR=0   Y=0   Z=0\n"
        "   Joint=2   CoordSys=GLOBAL   CoordType=Cartesian   XorR=10   Y=0   Z=0\n"
        'TABLE:  "JOINT RESTRAINT ASSIGNMENTS"\n'
        "   Joint=1   U1=Yes   U2=Yes   U3=Yes   R1=Yes   R2=Yes   R3=Yes\n"
        'TABLE:  "MATERIAL PROPERTIES 01 - GENERAL"\n'
        "   Material=Steel   Type=Steel   SymType=Isotropic\n"
        'TABLE:  "MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES"\n'
        "   Material=Steel   UnitWeight=78500   UnitMass=8000   E1=2.0E+11   G12=7.7E+10   U12=0.3\n"
        'TABLE:  "FRAME SECTION PROPERTIES 01 - GENERAL"\n'
        f"   {section_row}\n"
        'TABLE:  "CONNECTIVITY - FRAME"\n'
        "   Frame=1   JointI=1   JointJ=2   IsCurved=No\n"
        'TABLE:  "FRAME SECTION ASSIGNMENTS"\n'
        "   Frame=1   AnalSect=SEC1\n"
        'TABLE:  "LOAD PATTERN DEFINITIONS"\n'
        "   LoadPat=DEAD   DesignType=Dead   SelfWtMult=1\n"
        "   LoadPat=WIND   DesignType=Wind   SelfWtMult=0\n"
        'TABLE:  "FRAME LOADS - DISTRIBUTED"\n'
        "   Frame=1   LoadPat=WIND   Type=Force   Dir=X   DistType=Uniform   RelDistA=0   RelDistB=1   AbsDistA=0   AbsDistB=10   FOverLA=1.0E+04   FOverLB=1.0E+04\n"
    )
    s2k = tmp_path / "steel_shape.s2k"
    s2k.write_text(content)
    parser = SAP2000Parser(s2k)
    parser.parse()
    return parser.get_model_data()


class TestSteelShapeFiberSectionsEndToEnd:
    """P6a shapes through the full parser → Preprocessor → builder path.

    Each case parses a real ``.s2k`` file whose frame section is one of the
    four shapes implemented 2026-08-25, asserts the parser dispatched to the
    right subclass, then runs a fiber-section pushover asserting no
    ``NotImplementedError`` → elastic-fallback warning was emitted and the
    capacity curve is non-trivial.
    """

    @pytest.mark.parametrize(
        "shape,sec_class,section_row",
        _STEEL_SHAPE_SECTIONS,
        ids=["channel", "angle", "double-angle", "tee"],
    )
    def test_parsed_shape_pushover_uses_fiber_sections(
        self, tmp_path, shape, sec_class, section_row
    ):
        """Parsed shape builds a domain and pushes over without a fallback warning."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = _parse_steel_shape_cantilever(tmp_path, section_row)
        assert isinstance(md.sections["SEC1"], sec_class), (
            f"Parser dispatched Shape={shape!r} to {type(md.sections['SEC1']).__name__}, "
            f"expected {sec_class.__name__}"
        )

        mm = preprocess_model(
            md, {"split_elements": False, "create_shells": False, "verbose": False}
        )
        b = AnalysisBuilder(
            mm,
            {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False},
        )
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                results = b.run_pushover_analysis(
                    gravity_patterns={"DEAD": 1.0},
                    lateral_load_type="pattern",
                    lateral_pattern_name="WIND",
                    lateral_direction="X",
                    control_node_tag=2,
                    max_disp=0.05,
                    num_steps=5,
                    print_progress=False,
                )
            fallback = [
                str(w.message)
                for w in caught
                if "fiber" in str(w.message).lower() and "not support" in str(w.message).lower()
            ]
            assert not fallback, f"{shape}: elastic-fallback warning was emitted — {fallback}"
            assert len(results["control_disp"]) > 1, f"{shape}: control_disp empty"
            assert len(results["base_shear"]) > 1, f"{shape}: base_shear empty"
            assert abs(results["base_shear"][-1]) > 1e-6, f"{shape}: final base_shear zero"
        finally:
            ops.wipe()


# ============================================================================
# Workflow: Response spectrum analysis
# ============================================================================


class TestResponseSpectrumWorkflow:
    """End-to-end response spectrum analysis with GB 50011 spectrum."""

    @pytest.fixture
    def spectrum(self):
        """Simple elastic design spectrum (generic, not code-specific)."""
        periods = [0.0, 0.1, 0.2, 0.5, 1.0, 2.0, 3.0, 6.0]
        # Moderate acceleration values (m/s²)
        accels = [0.5, 1.5, 1.5, 1.5, 0.75, 0.375, 0.25, 0.125]
        return periods, accels

    def test_rs_analysis_returns_dict(self, sample_ab, spectrum):
        """CQC response-spectrum analysis computes combined base shear."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        periods, accels = spectrum
        results = sample_ab.run_response_spectrum_analysis(
            num_modes=3,
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
            damping_ratio=0.05,
        )
        assert isinstance(results, dict)
        assert "base_shear_cqc" in results, "base_shear_cqc missing from RS results"
        assert "missing_mass" not in results, "missing-mass correction should be opt-in"
        assert abs(results["base_shear_cqc"]) > 1e-6, (
            f"base_shear_cqc is near zero ({results['base_shear_cqc']})"
        )

    def test_rs_missing_mass_correction_when_enabled(self, sample_ab, spectrum, monkeypatch):
        """``config["missing_mass"]`` adds the code-spectrum correction.

        The per-element CQC combines only the extracted modes; the residual
        (missing) mass is dropped.  Enabling the gate augments the result with
        the rigid cut-off / missing-mass contribution from
        :func:`fea_toolkit.spectrum.cqc_base_shear`.
        """
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        periods, accels = spectrum
        monkeypatch.setitem(sample_ab.config, "missing_mass", True)
        results = sample_ab.run_response_spectrum_analysis(
            num_modes=3,
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
            damping_ratio=0.05,
        )
        mm = results["missing_mass"]
        assert mm["base_shear_missing_mass"] >= 0.0
        assert mm["base_shear_total"] >= mm["base_shear_missing_mass"] - 1e-12
        assert mm["participation_ratio"] >= 0.0

    def test_local_forces_component_order(self):
        """``localForces`` is [Fx, Fy, Fz, Mx, My, Mz] per end — Fy/Fz are shears.

        Pins the assumption behind ``extract_element_rs_forces`` (and the static
        recorder): indices 1 and 2 hold the member shears along the local y and
        z axes, not bending moments.  A vertical cantilever with a tip load in
        global Y develops a base shear of magnitude ``P`` and a base moment of
        magnitude ``P·L``; under the alternative *interleaved* layout
        ``[Fx, Fy, Mz, Fz, My, Mx]`` that moment would land at index 5 (torsion)
        with index 2 zero — physically impossible for a planar bend.
        """
        L, P = 4.0, 10.0
        ops.wipe()
        try:
            ops.model("basic", "-ndm", 3, "-ndf", 6)
            ops.node(1, 0.0, 0.0, 0.0)
            ops.fix(1, 1, 1, 1, 1, 1, 1)
            ops.node(2, 0.0, 0.0, L)
            # vecxz = global X → local x = +Z (member), local y = −Y, local z = +X
            ops.geomTransf("Linear", 1, 1.0, 0.0, 0.0)
            ops.element("elasticBeamColumn", 1, 1, 2, 0.01, 2.0e8, 7.7e7, 1e-6, 1e-5, 2e-5, 1)
            ops.timeSeries("Constant", 1)
            ops.pattern("Plain", 1, 1)
            ops.load(2, 0.0, P, 0.0, 0.0, 0.0, 0.0)
            ops.system("FullGeneral")
            ops.numberer("RCM")
            ops.constraints("Transformation")
            ops.integrator("LoadControl", 1.0)
            ops.algorithm("Linear")
            ops.analysis("Static")
            assert ops.analyze(1) == 0
            loc = [float(v) for v in ops.eleResponse(1, "localForces")]
        finally:
            ops.wipe()

        i_end = loc[:6]
        # Index 1 = Fy (shear along local y); index 5 = Mz (moment about local z).
        assert abs(abs(i_end[1]) - P) < 1e-6, f"expected shear P at index 1, got {i_end}"
        assert abs(abs(i_end[5]) - P * L) < 1e-6, f"expected moment P·L at index 5, got {i_end}"
        # Torsion (index 3) and the moment about local y (index 4) remain zero.
        assert abs(i_end[3]) < 1e-9
        assert abs(i_end[4]) < 1e-9

    def test_element_rs_forces(self, sample_ab, spectrum):
        """Element-level RS forces are available after spectrum analysis."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        periods, accels = spectrum
        sample_ab.run_response_spectrum_analysis(
            num_modes=3,
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
            damping_ratio=0.05,
        )
        rs_forces = sample_ab.extract_element_rs_forces(
            num_modes=3,
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
        )
        assert isinstance(rs_forces, dict)
        assert "element_results" in rs_forces, "element_results missing from RS element forces"
        er = rs_forces["element_results"]
        assert len(er) > 0, "element_results is empty"
        assert rs_forces["combination"] == "cqc", "default combination should be CQC"
        first = er[0]
        # Full local end-force set, canonical names (matches static fx_i … mz_j).
        for key in (
            "Fx_i",
            "Fy_i",
            "Fz_i",
            "Mx_i",
            "My_i",
            "Mz_i",
            "Fx_j",
            "Fy_j",
            "Fz_j",
            "Mx_j",
            "My_j",
            "Mz_j",
        ):
            assert key in first, f"{key} missing from RS element result"
        # Deprecated aliases mirror the local shears (Vy == local Fy).
        assert first["Vy_i"] == first["Fy_i"]
        assert first["Vz_i"] == first["Fz_i"]
        # The cantilever bends about its local z axis, so the lateral shear
        # appears as local Fy and the bending moment as local Mz.
        assert abs(first["Mz_i"]) > 1e-6, "Mz_i is zero in RS element result"
        assert abs(first["Fy_i"]) > 1e-6, "Fy_i is zero in RS element result"

    def test_element_rs_forces_srss(self, sample_ab, spectrum):
        """``combination='srss'`` is selectable and reported in the result."""
        sample_ab.build_domain()
        sample_ab.compute_seismic_masses()
        modal = sample_ab.run_modal_analysis(num_modes=3)
        periods, accels = spectrum
        rs_forces = sample_ab.extract_element_rs_forces(
            num_modes=3,
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
            combination="srss",
        )
        assert rs_forces["combination"] == "srss"
        first = rs_forces["element_results"][0]
        # SRSS is the root-sum-square of the per-mode values, so it is
        # finite, real and non-negative.
        assert first["Mz_i"] > 0.0
        assert np.isfinite(first["Mz_i"])

    def test_element_rs_forces_rejects_unknown_combination(self, sample_ab, spectrum):
        """An unsupported combination rule fails loudly rather than silently."""
        periods, accels = spectrum
        with pytest.raises(ValueError, match="combination must be"):
            sample_ab.extract_element_rs_forces(
                num_modes=3,
                modal_periods=[1.0, 0.5, 0.25],
                spectrum_periods=periods,
                spectrum_accels=accels,
                direction="X",
                combination="abssum",
            )


class TestElementRsForceExtraction:
    """The bulk ``recorder`` extraction must match the ``per_mode`` loop exactly.

    Both strategies fill the same ``(n_elements, 12, n_modes)`` array; the only
    difference is who does the looping (Python vs OpenSees) and how the forces
    come back (one ``eleResponse`` per element per mode vs one recorded file).
    They are interchangeable, so a divergence is a bug in whichever was changed.
    """

    @pytest.fixture
    def spectrum(self):
        """Simple elastic design spectrum (generic, not code-specific)."""
        periods = [0.0, 0.1, 0.2, 0.5, 1.0, 2.0, 3.0, 6.0]
        accels = [0.5, 1.5, 1.5, 1.5, 0.75, 0.375, 0.25, 0.125]
        return periods, accels

    @staticmethod
    def _prepare(ab, spectrum):
        """Build the domain, assign masses and run the modal pass."""
        ab.build_domain()
        ab.compute_seismic_masses()
        modal = ab.run_modal_analysis(num_modes=3, print_results=False)
        periods, accels = spectrum
        return modal, periods, accels

    @staticmethod
    def _run(ab, modal, periods, accels, **kwargs):
        """Call ``extract_element_rs_forces`` with the shared RS arguments."""
        return ab.extract_element_rs_forces(
            num_modes=len(modal["periods"]),
            modal_periods=modal["periods"],
            spectrum_periods=periods,
            spectrum_accels=accels,
            direction="X",
            print_results=False,
            **kwargs,
        )

    @staticmethod
    def _records(result):
        """``{elem_id: record}`` for an extraction result."""
        return {r["elem_id"]: r for r in result["element_results"]}

    def test_recorder_matches_per_mode(self, sample_ab, spectrum):
        """Every element and component agrees bit-for-bit between the paths.

        Exact equality is asserted deliberately: the recorder is written at
        ``_RS_RECORDER_PRECISION`` and then read back, and 17 significant
        digits round-trip a float64 exactly.  Anything less would hide a
        change in the recorder's column layout or output precision.
        """
        modal, periods, accels = self._prepare(sample_ab, spectrum)
        per_mode = self._run(sample_ab, modal, periods, accels, extraction="per_mode")
        recorder = self._run(sample_ab, modal, periods, accels, extraction="recorder")

        ref = self._records(per_mode)
        got = self._records(recorder)
        assert ref.keys() == got.keys(), "recorder changed the element set"
        assert ref, "no element records to compare"
        for eid, record in ref.items():
            for key, value in record.items():
                if isinstance(value, float):
                    assert got[eid][key] == value, f"{eid}.{key}: {got[eid][key]} != {value}"

    def test_element_extraction_read_from_config(self, sample_ab, spectrum):
        """``element_extraction`` in the builder config selects the strategy.

        An invalid value is asserted to raise, which proves the config key is
        actually read — a test that only compared outputs would pass even if
        the key were ignored, because both strategies agree by design.
        """
        modal, periods, accels = self._prepare(sample_ab, spectrum)
        sample_ab.config["element_extraction"] = "bogus"
        try:
            with pytest.raises(ValueError, match="extraction must be"):
                self._run(sample_ab, modal, periods, accels)
        finally:
            sample_ab.config.pop("element_extraction", None)

        sample_ab.config["element_extraction"] = "recorder"
        try:
            from_config = self._run(sample_ab, modal, periods, accels)
        finally:
            sample_ab.config.pop("element_extraction", None)
        per_mode = self._run(sample_ab, modal, periods, accels, extraction="per_mode")
        assert self._records(from_config) == self._records(per_mode)

    def test_element_extraction_rejects_unknown_value(self, sample_ab, spectrum):
        """An unknown strategy fails loudly rather than defaulting silently."""
        periods, accels = spectrum
        with pytest.raises(ValueError, match="extraction must be"):
            sample_ab.extract_element_rs_forces(
                num_modes=3,
                modal_periods=[1.0, 0.5, 0.25],
                spectrum_periods=periods,
                spectrum_accels=accels,
                direction="X",
                extraction="bulk",
            )


class TestRsRecorderBlockExpansion:
    """``_store_rs_element_block`` reproduces ``_normalise_frame_response``.

    The recorder writes each element's ``setResponse`` vector verbatim, so a
    mixed model yields mixed widths (12 values for a beam-column, 6 for a 3D
    truss, 1 for an axial truss).  The expansion of each recorded block must
    therefore match ``_normalise_frame_response`` exactly for every length —
    that equivalence is what lets ``extraction='recorder'`` be a drop-in for
    the per-mode loop rather than a separate interpretation of the data.
    """

    @pytest.mark.parametrize("length", [12, 14, 6, 1, 3])
    def test_matches_normalise_frame_response(self, length):
        import numpy as np

        from fea_toolkit.opensees._runner_rs import _store_rs_element_block
        from fea_toolkit.opensees._runner_static import _normalise_frame_response

        n_modes = 3
        raw = np.arange(1.0, length * n_modes + 1.0).reshape(n_modes, length)
        forces = np.zeros((1, 12, n_modes))
        _store_rs_element_block(forces, 0, length, raw)

        for m in range(n_modes):
            expected = _normalise_frame_response(list(raw[m]))
            if expected is None:
                # Unsupported width (e.g. 3 values) stays zero, matching the
                # per-mode loop's "skip the element" behaviour.
                assert not forces[0, :, m].any()
            else:
                assert list(forces[0, :, m]) == expected


# ============================================================================
# Workflow: Results export
# ============================================================================


class TestExportWorkflow:
    """End-to-end NPZ export."""

    def test_export_to_npz(self, sample_ab, tmp_path):
        """Static results can be exported to compressed NumPy archive."""
        sample_ab.build_domain()
        results = sample_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0, "WIND": 1.0},
        )
        npz_path = str(tmp_path / "test_results.npz")
        sample_ab.export_results(filepath=npz_path, static_results=results)
        import numpy as np

        with np.load(npz_path, allow_pickle=True) as data:
            # AnalysisBuilder.export_results uses frame_sap_id not sub_elem_tags
            assert "frame_sap_id" in data
            assert "node_tag" in data

    def test_export_static_results_with_forces(self, sample_ab, tmp_path):
        """``export_static_results`` writes a force-bearing NPZ in one call.

        Regression test for the element-keyed -> component-keyed force
        transpose that callers previously had to hand-write (the arrays must
        stay aligned with ``frame_sap_id`` / ``frame_node_i``).
        """
        import numpy as np

        sample_ab.build_domain()
        results = sample_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0, "WIND": 1.0},
        )

        # run_static_analysis returns global/nodal results only.
        assert "element_forces" not in results

        arrays = sample_ab.static_element_force_arrays()
        assert set(arrays) == {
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
        }

        npz_path = str(tmp_path / "static_export.npz")
        sample_ab.export_static_results(npz_path, results, case_name="DEAD+WIND")

        with np.load(npz_path, allow_pickle=True) as data:
            n_frames = len(data["frame_sap_id"])
            assert n_frames > 0
            # Every component array is present and length-matched to geometry.
            for key in arrays:
                assert len(data[f"static/DEAD+WIND/{key}"]) == n_frames
            # Non-zero forces survived the export, and match the in-memory
            # transpose exactly.
            assert np.any(data["static/DEAD+WIND/mz_i"] != 0.0)
            np.testing.assert_allclose(data["static/DEAD+WIND/mz_i"], np.array(arrays["mz_i"]))

    def test_export_with_section_responses(self, sample_ab, tmp_path):
        """NPZ export includes geometry arrays when requested."""
        sample_ab.build_domain()
        results = sample_ab.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        npz_path = str(tmp_path / "test_results_sec.npz")
        sample_ab.export_results(filepath=npz_path, static_results=results)
        import numpy as np

        with np.load(npz_path, allow_pickle=True) as data:
            assert "frame_sap_id" in data
            assert "node_tag" in data


# ============================================================================
# Workflow: Unified NPZ pipeline (write → read → adapters)
# ============================================================================


class TestUnifiedNpzPipeline:
    """End-to-end unified NPZ pipeline: analyse → write → read → visualise.

    Exercises the full data path that users would follow when saving results
    to a NPZ archive and then loading them for plotting or colouring.

    Pipeline::

        AnalysisBuilder.run_static_analysis()
        AnalysisBuilder.run_modal_analysis()
        AnalysisBuilder.extract_mode_shapes()
            │
            ▼
        write_results_npz()  ──→  results.npz
            │
            ▼
        read_results_npz()   ──→  data dict
            │
            ├── npz_to_pyvista_frame_mesh()   → PyVista lines
            ├── npz_to_pyvista_shell_mesh()   → PyVista quads
            ├── npz_to_pyvista_modal_mesh()   → mode shape mesh
            ├── npz_to_rhino_colour_data()   → {sap_id: value}
            ├── npz_build_id_tag_map()        → {sap_id: tag}
            ├── npz_build_child_map()         → {parent: [children]}
            └── npz_build_parent_map()        → {child: parent}
    """

    @pytest.fixture
    def analysed_builder(self, sample_md):
        """AnalysisBuilder pre-built with static + modal analysis."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        mesh_model = preprocess_model(sample_md, _AB_CONFIG)
        b = AnalysisBuilder(mesh_model, _AB_CONFIG)
        b.build_domain()
        b.compute_seismic_masses()
        # Stash the original SAPModelData for NPZ writer functions
        b.sap_model_data = sample_md
        yield b
        ops.wipe()

    def test_write_and_read_static(self, analysed_builder, tmp_path):
        """Static analysis results can be written to NPZ and read back.

        Exercises:
            run_static_analysis() →
            write_results_npz() →
            read_results_npz() →
            npz_to_pyvista_frame_mesh()
        """
        md = analysed_builder.sap_model_data
        # Run static
        static_result = analysed_builder.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        # Convert element_forces from per-element dict to per-array format
        # that _collect_static() expects: {"fx_i": [...], "fy_i": [...], ...}
        ef_by_tag = analysed_builder.extract_static_element_forces()
        if ef_by_tag:
            elem_forces_arr: dict = {}
            force_keys_lower = [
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
            ]
            upper_to_lower = {
                "Fx": "fx_i",
                "Fy": "fy_i",
                "Fz": "fz_i",
                "Mx": "mx_i",
                "My": "my_i",
                "Mz": "mz_i",
                "Fx_j": "fx_j",
                "Fy_j": "fy_j",
                "Fz_j": "fz_j",
                "Mx_j": "mx_j",
                "My_j": "my_j",
                "Mz_j": "mz_j",
            }
            for key in force_keys_lower:
                elem_forces_arr[key] = []
            for tag, fdict in ef_by_tag.items():
                for upper_key, lower_key in upper_to_lower.items():
                    elem_forces_arr[lower_key].append(fdict.get(upper_key, 0.0))
            static_result["element_forces"] = elem_forces_arr
        # Package as {case_name: result_dict}
        static_results = {"DEAD": static_result}

        from fea_toolkit.io.npz_reader import (
            _get_static_cases,
            npz_to_pyvista_frame_mesh,
            read_results_npz,
        )
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_unified_static.npz")
        write_results_npz(npz_path, md, static_results=static_results)

        # Read back
        data = read_results_npz(npz_path)
        assert "node_tag" in data
        assert "frame_sap_id" in data
        assert "static_case_labels" in data

        cases = _get_static_cases(data)
        assert "DEAD" in cases

        # Verify geometry arrays
        n_node = len(data["node_tag"])
        assert n_node > 0
        assert len(data["node_x"]) == n_node
        assert len(data["node_y"]) == n_node
        assert len(data["node_z"]) == n_node

        # Verify static force arrays exist
        assert "static/DEAD/fx_i" in data
        assert "static/DEAD/fy_i" in data
        assert "static/DEAD/fz_i" in data
        assert "static/DEAD/mz_i" in data

        # Verify nodal displacement arrays
        assert "static/DEAD/node_dx" in data
        assert "static/DEAD/node_dy" in data
        assert "static/DEAD/node_dz" in data

        # --- Adapter: PyVista frame mesh ---
        points, lines, disp, sap_ids = npz_to_pyvista_frame_mesh(
            data,
            deformed_case="DEAD",
            scale=10.0,
        )
        assert points.shape[0] > 0
        assert lines.shape[0] > 0
        assert points.shape == disp.shape
        assert len(sap_ids) == lines.shape[0]
        # Displacements should be non-zero under DEAD load
        assert np.any(np.abs(disp) > 1e-12)

    def test_static_pp_numpy_bool_scalar(self, analysed_builder, tmp_path):
        """A numpy ``np.bool_`` scalar in a ``pp`` static case is persisted.

        ``compute_performance_point()`` returns the ``converged`` flag as a
        numpy scalar (``np.bool_``), which is *not* an instance of Python
        ``bool``.  ``_collect_static()`` must accept it as a JSON-scalar so
        ``static/pp/+X/converged`` survives serialization instead of raising
        ``ValueError``.
        """
        import numpy as np

        from fea_toolkit.io.npz_writer import _collect_static

        static_results = {
            "pp": {
                "+X/D_roof": 0.0191,
                "+X/V_base": 3532.74,
                "+X/converged": np.bool_(True),
            }
        }
        arrays = _collect_static(static_results)

        # Numpy bool must be treated as a serializable scalar, not rejected.
        assert "static/pp/+X/converged" in arrays
        assert arrays["static/pp/+X/converged"].shape == (1,)
        assert bool(arrays["static/pp/+X/converged"][0]) is True
        assert "static/pp/+X/D_roof" in arrays
        assert "static/pp/+X/V_base" in arrays

        # A nested dict within a pp case is malformed — must raise.
        with pytest.raises(ValueError, match="nested dict"):
            _collect_static({"pp": {"+X": {"D_roof": 0.0191}}})

        # An unsupported scalar type within a pp case must raise.
        with pytest.raises(ValueError, match="unsupported"):
            _collect_static({"pp": {"+X/bad": [1, 2, 3]}})

        # Full write → read round-trip preserves the flag.
        md = analysed_builder.sap_model_data
        from fea_toolkit.io.npz_reader import read_results_npz
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_pp_numpy_bool.npz")
        write_results_npz(npz_path, md, static_results=static_results)
        data = read_results_npz(npz_path)
        assert "static/pp/+X/converged" in data
        assert bool(data["static/pp/+X/converged"][0]) is True

    def test_describe_results_npz_manifest(self, sample_md, tmp_path):
        """``describe_results_npz()`` summarises geometry + analysis results.

        Reads the archive cheaply and reports what it holds — geometry
        counts, static case labels and the number of stored modes — so the
        review can list the NPZ contents without loading the bulk arrays.
        """
        from fea_toolkit.io.npz_reader import describe_results_npz
        from fea_toolkit.io.npz_writer import write_results_npz

        # Geometry-only archive
        geom_path = str(tmp_path / "geom.npz")
        write_results_npz(geom_path, sample_md)
        geom = describe_results_npz(geom_path)
        assert geom["geometry"]["present"] is True
        assert geom["geometry"]["n_nodes"] > 0
        assert geom["geometry"]["n_frames"] > 0
        assert geom["analysis_types"] == []
        assert geom["static_cases"] == []
        assert geom["n_modes"] == 0
        assert geom["n_arrays"] > 0
        assert geom["units"]["force"]
        assert geom["created"]

        # Static + modal archive
        res_path = str(tmp_path / "res.npz")
        write_results_npz(
            res_path,
            sample_md,
            static_results={"DEAD": {"nodal_displacements": {}}},
            modal_result={"periods": [1.0, 0.5], "modal_props": {}},
        )
        res = describe_results_npz(res_path)
        assert {"static", "modal"} <= set(res["analysis_types"])
        assert res["static_cases"] == ["DEAD"]
        assert res["n_modes"] == 2

    def test_write_and_read_modal(self, analysed_builder, tmp_path):
        """Modal results can be written to NPZ, read back, and used for
        mode-shape visualisation.

        Exercises:
            run_modal_analysis() →
            extract_mode_shapes() →
            write_results_npz() →
            read_results_npz() →
            npz_to_pyvista_modal_mesh()
        """
        md = analysed_builder.sap_model_data
        modal_result = analysed_builder.run_modal_analysis(num_modes=3)
        mode_shapes = analysed_builder.extract_mode_shapes(num_modes=3)

        from fea_toolkit.io.npz_reader import (
            npz_to_pyvista_modal_mesh,
            read_results_npz,
        )
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_unified_modal.npz")
        write_results_npz(npz_path, md, modal_result=modal_result, mode_shapes=mode_shapes)

        data = read_results_npz(npz_path)
        assert "modal/period" in data
        assert len(data["modal/period"]) == 3
        assert "modal/mode_dx" in data
        assert "modal/mode_dy" in data
        assert "modal/mode_dz" in data
        assert "modal/mx_ratio" in data
        assert "modal/my_ratio" in data
        assert "modal/mz_ratio" in data
        # Rotational ratios travel with the archive so the six-DOF annotation
        # still works when viewing an NPZ rather than a live builder.
        assert "modal/rx_ratio" in data
        assert "modal/ry_ratio" in data
        assert "modal/rz_ratio" in data

        # --- Adapter: PyVista modal mesh ---
        f_pts, f_lines, _s_pts, _s_faces = npz_to_pyvista_modal_mesh(
            data,
            mode_idx=0,
            scale=10.0,
        )
        assert f_pts.shape[0] > 0
        assert f_lines.shape[0] > 0

    def test_write_and_read_static_with_split(self, sample_md, tmp_path):
        """Unified NPZ pipeline works with split_elements=True.

        The built-in cantilever has no intermediate joints so no child
        elements are produced, but the NPZ round-trip still preserves
        frame_parent_sap_id metadata (all entries are None for the
        simple model).

        Exercises:
            Preprocessor.run() →
            AnalysisBuilder.build_domain() →
            write_results_npz() →
            read_results_npz() →
            npz_build_child_map() / npz_build_parent_map()
        """
        from fea_toolkit.io.npz_reader import (
            npz_build_child_map,
            npz_build_parent_map,
            read_results_npz,
        )
        from fea_toolkit.io.npz_writer import write_results_npz
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {"element_type": "elasticBeamColumn", "split_elements": True, "verbose": False}
        mm = preprocess_model(sample_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        try:
            b.build_domain()
            b.create_loads()
            static_result = b.run_static_analysis()
        finally:
            ops.wipe()

        npz_path = str(tmp_path / "test_unified_split.npz")
        write_results_npz(npz_path, sample_md, static_results={"Static": static_result})

        data = read_results_npz(npz_path)
        assert "frame_parent_sap_id" in data
        assert len(data["frame_parent_sap_id"]) == len(data["frame_sap_id"])

        child_map = npz_build_child_map(data)
        parent_map = npz_build_parent_map(data)
        assert isinstance(child_map, dict)
        assert isinstance(parent_map, dict)

    def test_read_rhino_colour_adapter(self, analysed_builder, tmp_path):
        """Rhino colour data adapter works from unified NPZ.

        Exercises:
            write_results_npz() →
            read_results_npz() →
            npz_to_rhino_colour_data()
        """
        md = analysed_builder.sap_model_data
        static_result = analysed_builder.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        # Convert element_forces from per-element dict to per-array format
        # that _collect_static() expects: {"fx_i": [...], "fy_i": [...], ...}
        ef_by_tag = analysed_builder.extract_static_element_forces()
        if ef_by_tag:
            elem_forces_arr: dict = {}
            force_keys_lower = [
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
            ]
            upper_to_lower = {
                "Fx": "fx_i",
                "Fy": "fy_i",
                "Fz": "fz_i",
                "Mx": "mx_i",
                "My": "my_i",
                "Mz": "mz_i",
                "Fx_j": "fx_j",
                "Fy_j": "fy_j",
                "Fz_j": "fz_j",
                "Mx_j": "mx_j",
                "My_j": "my_j",
                "Mz_j": "mz_j",
            }
            for key in force_keys_lower:
                elem_forces_arr[key] = []
            for tag, fdict in ef_by_tag.items():
                for upper_key, lower_key in upper_to_lower.items():
                    elem_forces_arr[lower_key].append(fdict.get(upper_key, 0.0))
            static_result["element_forces"] = elem_forces_arr
        from fea_toolkit.io.npz_reader import (
            npz_to_rhino_colour_data,
            read_results_npz,
        )
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_rhino_colour.npz")
        write_results_npz(npz_path, md, static_results={"DEAD": static_result})

        data = read_results_npz(npz_path)
        colour_data = npz_to_rhino_colour_data(data, quantity="fx_i", case="DEAD")
        assert isinstance(colour_data, dict)
        assert len(colour_data) > 0
        # Values should be floats
        for sap_id, val in colour_data.items():
            assert isinstance(sap_id, str)
            assert isinstance(val, float)

    def test_read_id_tag_map(self, analysed_builder, tmp_path):
        """ID-to-tag mapping adapter works from unified NPZ."""
        md = analysed_builder.sap_model_data
        from fea_toolkit.io.npz_reader import (
            npz_build_id_tag_map,
            read_results_npz,
        )
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_id_map.npz")
        write_results_npz(npz_path, md)
        data = read_results_npz(npz_path)
        id_map = npz_build_id_tag_map(data)
        assert isinstance(id_map, dict)
        assert len(id_map) > 0
        # Keys are strings, values are ints
        for sid, tag in id_map.items():
            assert isinstance(sid, str)
            assert isinstance(tag, int)

    def test_metadata_arrays(self, analysed_builder, tmp_path):
        """Metadata (analysis_types, force_unit, length_unit, created)
        are present in the NPZ archive.
        """
        md = analysed_builder.sap_model_data
        static_result = analysed_builder.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        from fea_toolkit.io.npz_reader import read_results_npz
        from fea_toolkit.io.npz_writer import write_results_npz

        npz_path = str(tmp_path / "test_meta.npz")
        write_results_npz(npz_path, md, static_results={"DEAD": static_result})

        data = read_results_npz(npz_path)
        assert "analysis_types" in data
        assert "static" in [str(t) for t in data["analysis_types"]]
        assert "force_unit" in data
        assert "length_unit" in data
        assert "created" in data
        assert len(str(data["created"])) > 0
        # Unit labels derive from the model's unit system (N-m sample model)
        assert str(data["force_unit"][0]) == "N"
        assert str(data["length_unit"][0]) == "m"
        assert str(data["forces_coordinate_system"][0]) == "local"

    def test_unified_writer_emits_canonical_units(self, tmp_path):
        """unified_writer output carries canonical top-level unit keys."""
        from fea_toolkit.io.npz_reader import read_results_npz
        from fea_toolkit.io.unified_writer import write_results
        from fea_toolkit.model.sap_data import SAPModelData

        # Explicit kN-m model so the assertions are deterministic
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
            units={"F": "KN", "L": "m", "T": "C"},
        )
        npz_path = str(tmp_path / "test_units.npz")
        write_results(npz_path, model=md)

        data = read_results_npz(npz_path)
        assert str(data["force_unit"][0]) == "kN"
        assert str(data["length_unit"][0]) == "m"
        assert str(data["forces_coordinate_system"][0]) == "local"

        # Explicit force_unit/length_unit overrides take precedence over the
        # model-derived units and must be reflected consistently in both the
        # top-level unit arrays and metadata_json.
        npz_override = str(tmp_path / "test_units_override.npz")
        write_results(npz_override, model=md, force_unit="MN", length_unit="mm")
        data2 = read_results_npz(npz_override)
        assert str(data2["force_unit"][0]) == "MN"
        assert str(data2["length_unit"][0]) == "mm"
        import json as _json

        meta2 = _json.loads(str(data2["metadata_json"][0]))
        assert meta2["force_unit"] == "MN"
        assert meta2["length_unit"] == "mm"

    def test_hdf5_units(self, tmp_path):
        """HDF5 output carries the same canonical unit keys as NPZ."""
        pytest.importorskip("h5py")
        from fea_toolkit.io.npz_reader import read_results_hdf5
        from fea_toolkit.io.unified_writer import write_results
        from fea_toolkit.model.sap_data import SAPModelData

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
            units={"F": "kip", "L": "in", "T": "C"},
        )
        h5_path = str(tmp_path / "test_units.h5")
        write_results(h5_path, model=md, fmt="h5")

        data = read_results_hdf5(h5_path)
        assert str(data["force_unit"][0]) == "kip"
        assert str(data["length_unit"][0]) == "in"
        assert str(data["forces_coordinate_system"][0]) == "local"

    def test_export_results_units_plotting(self, sample_ab, tmp_path):
        """Builder export_results is unit-aware for the unified plotting path."""
        from fea_toolkit.plotting.viz import _load_npz_for_plotting

        npz_path = str(tmp_path / "test_export.npz")
        sample_ab.export_results(npz_path)

        info = _load_npz_for_plotting(npz_path)
        # Sample model is N-m (SI default)
        assert info["force_unit"] == "N"
        assert info["length_unit"] == "m"


# ============================================================================
# Workflow: CSM (Capacity Spectrum Method)
# ============================================================================


class TestCSMWorkflow:
    """End-to-end capacity spectrum method (pushover + ADRS + performance point)."""

    @pytest.fixture
    def spectrum(self):
        """Simple elastic design spectrum."""
        periods = [0.0, 0.1, 0.2, 0.5, 1.0, 2.0, 3.0, 6.0]
        accels = [0.5, 1.5, 1.5, 1.5, 0.75, 0.375, 0.25, 0.125]
        return periods, accels

    def test_pushover_to_adrs(self, sample_nl_ab):
        """Pushover curve can be converted to ADRS format."""
        sample_nl_ab.build_domain()
        sample_nl_ab.compute_seismic_masses()
        modal = sample_nl_ab.run_modal_analysis(num_modes=3)
        shapes = sample_nl_ab.extract_mode_shapes(3)
        results = sample_nl_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=2,
            max_disp=0.1,
            num_steps=5,
            print_progress=False,
        )
        adrs = sample_nl_ab.pushover_to_adrs(
            results,
            modal,
            shapes,
            direction="X",
        )
        assert isinstance(adrs, dict)
        assert "S_a" in adrs
        assert "S_d" in adrs
        assert "Gamma" in adrs
        assert "M_eff" in adrs
        assert "phi_control" in adrs
        assert len(adrs["S_a"]) > 0
        assert len(adrs["S_d"]) > 0
        assert adrs["Gamma"] > 1e-6
        assert adrs["M_eff"] > 1e-6

    def test_compute_performance_point(self, sample_rc_ab, spectrum):
        """CSM performance point can be computed from a nonlinear pushover.

        Uses the built-in single-storey RC moment frame
        (:func:`make_rc_frame_model`), so the pushover response
        actually yields — giving a proper bilinear capacity curve and a
        converged ATC-40 performance point with meaningful ductility.

        The demand spectrum is scaled by a factor derived from the
        frame's own bilinear capacity: ``S_ay * MARGIN / max(accels)``.
        This ensures the elastic demand plateau exceeds the frame's
        yield acceleration by a fixed 20 % margin, while remaining
        robust to model changes (the hard-coded 13.0 multiplier would
        silently break if the frame's S_ay changed).  With the base
        1.0× spectrum the performance point sits below yield (mu = 1.0),
        which would not exercise the inelastic branch of the CSM.
        """
        sample_rc_ab.build_domain()
        sample_rc_ab.compute_seismic_masses()
        modal = sample_rc_ab.run_modal_analysis(num_modes=3)
        shapes = sample_rc_ab.extract_mode_shapes(3)
        results = sample_rc_ab.run_pushover_analysis(
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            lateral_direction="X",
            control_node_tag=4,
            max_disp=0.3,
            num_steps=50,
            print_progress=False,
        )
        periods, accels = spectrum

        # ── Derive the yield capacity (S_ay) from the pushover curve ──
        # Convert the capacity curve to ADRS and bilinearize with the
        # same composite method used inside the performance-point
        # solver, so the scale factor tracks the actual frame capacity.
        from fea_toolkit.model.csm import bilinearize_composite

        adrs = sample_rc_ab.pushover_to_adrs(
            results,
            modal,
            shapes,
            direction="X",
        )
        _S_dy, S_ay, _ = bilinearize_composite(
            np.asarray(adrs["S_d"], dtype=float),
            np.asarray(adrs["S_a"], dtype=float),
        )
        assert S_ay > 1e-6, (
            f"Degenerate yield acceleration S_ay={S_ay:.3g} — "
            "the capacity curve did not bilinearize properly"
        )

        # Scale demand spectrum so the frame yields: the elastic
        # plateau must exceed S_ay by a fixed 20 % margin.
        MARGIN = 1.2
        scale = (S_ay * MARGIN) / max(accels)
        accels = [a * scale for a in accels]
        # Use CSM defaults (max_iter=50, tol=0.01) — do not loosen.
        pp = sample_rc_ab.compute_performance_point(
            results,
            modal,
            shapes,
            periods,
            accels,
            direction="X",
            damping_ratio=0.05,
        )
        # ── Unit system propagated through the pipeline ────────────
        assert results["units"] == {"F": "KN", "L": "m", "T": "C"}, (
            f"Pushover units not kN-m: {results['units']}"
        )

        # ── Non-trivial performance point ──────────────────────────
        assert pp["S_dp"] > 1e-6, f"S_dp degenerate: {pp['S_dp']}"
        assert pp["S_ap"] > 1e-6, f"S_ap degenerate: {pp['S_ap']}"

        # ── RC frame must yield — elastic response is a test failure ──
        assert pp["mu"] > 1.05, (
            f"RC frame did not yield in CSM (mu={pp['mu']:.3f}) — "
            "the capacity curve or ADRS conversion is degenerate"
        )

        # ── CSM iteration must converge with default tolerances ────
        # --- Hysteretic damping must be exercised (mu > 1) ---
        assert pp["beta_eq"] > 0.05, f"beta_eq not elevated by hysteresis: {pp['beta_eq']}"
        assert pp["B"] > 1.0, f"damping reduction factor B not > 1: {pp['B']}"

        assert pp["converged"] is True, f"CSM did not converge (iterations={pp['iterations']})"

        # ── Effective modal mass must be a plausible fraction of the
        #    physical frame mass (~11.06 t) — not the old degenerate
        #    value of 1.0 nor a bloated value from SI-unit leakage. ──
        assert pp["M_eff"] > 1.0, f"M_eff degenerate ({pp['M_eff']}) — ADRS missed nodal masses"
        assert pp["M_eff"] < 50.0, f"M_eff implausibly large ({pp['M_eff']} t) for a 1-bay frame"

        # ── Base shear sanity: kN range (not mega-Newtons from the
        #    old SI-unit ISection model which gave ~4917 t mass). ──
        first_nz = next(
            (abs(s) for s in results["base_shear"] if abs(s) > 1e-9),
            0.0,
        )
        assert 0.0 < first_nz < 1000.0, (
            f"First non-zero base shear out of kN range: {first_nz:.2f} kN"
        )

        # ── bilinearize_method forwarding (P4-follow-up) ─────────────
        # Default stays on the composite path (guard against an
        # accidental default change).
        assert "composite" in str(pp["bilinearize_method"]), (
            f"Default bilinearize_method changed: {pp['bilinearize_method']}"
        )
        # Requesting 'rc' must forward through the AnalysisBuilder wrapper
        # to the De Luca 10 %-secant rule and report the method actually
        # used ('de_luca_10pct' / 'de_luca_10pct_elastic').
        pp_rc = sample_rc_ab.compute_performance_point(
            results,
            modal,
            shapes,
            periods,
            accels,
            direction="X",
            damping_ratio=0.05,
            bilinearize_method="rc",
        )
        assert str(pp_rc["bilinearize_method"]).startswith("de_luca_10pct"), (
            f"bilinearize_method='rc' not forwarded: {pp_rc['bilinearize_method']}"
        )

    def test_pushover_rc_openseespy_single_direction(self, sample_rc_md):
        """RC fiber pushover orchestration runs in a single direction.

        Exercises :func:`fea_toolkit.opensees.pushover.pushover_rc_openseespy`
        end-to-end: modal analysis on an elastic builder, then a
        forceBeamColumn + fiber pushover in ``+X`` only, verifying the
        return shape matches the steel four-direction convention.
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model
        from fea_toolkit.opensees.pushover import pushover_rc_openseespy

        topo_cfg = {
            "split_elements": True,
            "verbose": False,
            "create_shells": False,
        }
        elastic_cfg = {
            "element_type": "elasticBeamColumn",
            "create_fiber_sections": False,
            "use_elastic_sections": True,
            "verbose": False,
            "create_shells": False,
        }

        mm = preprocess_model(sample_rc_md, topo_cfg)

        # Modal on an elastic builder sharing the same frozen MeshModel.
        ab = AnalysisBuilder(mm, elastic_cfg)
        ab.build_domain()
        ab.compute_seismic_masses()
        modal = ab.run_modal_analysis(num_modes=3)
        shapes = ab.extract_mode_shapes(3)
        ops.wipe()  # clean between modal and pushover builders

        out = pushover_rc_openseespy(
            mm,
            {"modal": modal, "shapes": shapes},
            directions="+X",
            gravity_patterns={"DEAD": 1.0},
            lateral_load_type="uniform",
            max_disp=0.3,
            num_steps=15,
            config={
                "beam_integration": "HingeRadau",
                "bilinearize_method": "rc",
            },
            verbose=False,
        )

        # Single-direction call returns exactly that key.
        assert set(out.keys()) == {"+X"}
        entry = out["+X"]
        assert "results" in entry
        assert "adrs" in entry
        assert "pp" in entry
        assert "mode_index" in entry
        assert "rs_warning" in entry

        # Pushover curve ran at least 2 steps with positive base shear.
        assert len(entry["results"]["step"]) >= 2
        assert entry["results"]["base_shear"][-1] > 0.0

        # ADRS conversion produced meaningful capacity data.
        # (index 0 is the unloaded step — zero shear; check the final
        # pushed point for a physically meaningful value.)
        assert entry["adrs"]["S_a"][-1] > 0.0
        assert entry["adrs"]["S_d"][-1] >= 0.0

        # Performance point keys are present (values may be elastic).
        for key in ("S_dp", "S_ap", "mu"):
            assert key in entry["pp"]

        # ── config->bilinearize_method threading (P4-follow-up) ──────
        # 'rc' in the config dict must reach the CSM performance point and
        # be reported as the method actually used.
        assert str(entry["pp"]["bilinearize_method"]).startswith("de_luca_10pct"), (
            f"config['bilinearize_method']='rc' not threaded: {entry['pp']['bilinearize_method']}"
        )


# ============================================================================
# Workflow: Euler buckling check
# ============================================================================


class TestBucklingCheckWorkflow:
    """End-to-end Euler buckling check (analytical, no OpenSees needed)."""

    def test_check_brace_buckling_no_braces(self, sample_md):
        """Buckling check with no brace selection returns empty."""
        from fea_toolkit.model.checks import check_brace_buckling

        result = check_brace_buckling(
            sample_md,
            brace_ids=set(),
            print_results=False,
        )
        assert isinstance(result, dict)
        assert len(result) == 0, f"expected empty dict, got {len(result)} entries"

    def test_check_brace_buckling_with_ids(self, sample_md):
        """Euler buckling load is computed for a given frame element."""
        from fea_toolkit.model.checks import check_brace_buckling

        result = check_brace_buckling(
            sample_md,
            brace_ids={"1"},
            print_results=False,
        )
        assert isinstance(result, dict)
        assert "1" in result, "brace '1' missing from results"
        r = result["1"]
        assert "P_cr" in r
        assert r["P_cr"] > 1e-6


# ============================================================================
# Workflow: Shell subdivision
# ============================================================================


class TestShellSubdivision:
    """Shell subdivision at the model-data level (N×N refinement)."""

    @pytest.fixture
    def sample_shell_md(self):
        """Model with a simple 4-node slab/area element plus frame support.

        The slab is a 4×4 m quad at z=0 with a column at each corner
        supporting it.  This exercises the full shell subdivision → frame
        splitting → analysis pipeline.
        """
        from fea_toolkit.model.sap_data import (
            AreaElement,
            FrameElement,
            LoadPattern,
            MassSource,
            Material,
            Node,
            Restraint,
            SAPModelData,
            Section,
        )

        n = {
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=4.0, y=4.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=0.0, y=4.0, z=0.0),
            "5": Node(node_id="5", node_tag=5, x=0.0, y=0.0, z=3.0),
            "6": Node(node_id="6", node_tag=6, x=4.0, y=0.0, z=3.0),
            "7": Node(node_id="7", node_tag=7, x=4.0, y=4.0, z=3.0),
            "8": Node(node_id="8", node_tag=8, x=0.0, y=4.0, z=3.0),
        }
        r = {nid: Restraint([1, 1, 1, 1, 1, 1]) for nid in ["1", "2", "3", "4"]}
        m = {
            "Concrete": Material(
                name="Concrete",
                type="Concrete",
                E_mod=2.5e10,
                G_mod=1.0e10,
                nu=0.2,
                unit_weight=2.4e4,
            )
        }
        s = {
            "Column": Section(
                name="Column",
                shape="Rectangular",
                material="Concrete",
                A=0.25,
                I33=0.005208,
                I22=0.005208,
                J=0.001,
            ),
            "Slab": Section(
                name="Slab",
                shape="Shell",
                material="Concrete",
                A=0.0,
                I33=0.0,
                I22=0.0,
                J=0.0,
            ),
        }
        fe = {
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="5"),
            "2": FrameElement(elem_id="2", elem_tag=2, node_i="2", node_j="6"),
            "3": FrameElement(elem_id="3", elem_tag=3, node_i="3", node_j="7"),
            "4": FrameElement(elem_id="4", elem_tag=4, node_i="4", node_j="8"),
        }
        fa = dict.fromkeys(fe, "Column")

        ae = {
            "S1": AreaElement(
                area_id="S1",
                area_tag=10,
                node_ids=["5", "6", "7", "8"],
                thickness=0.2,
            ),
        }
        aa = {"S1": "Slab"}

        lp = {
            "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1),
        }

        ms = {"MSSSRC1": MassSource(name="MSSSRC1", elements=True, masses=False, loads=False)}

        return SAPModelData(
            nodes=n,
            restraints=r,
            materials=m,
            sections=s,
            frame_elements=fe,
            area_elements=ae,
            frame_assignments=fa,
            area_assignments=aa,
            groups={},
            frame_auto_mesh={},
            load_patterns=lp,
            mass_sources=ms,
        )

    def test_subdivide_area_mesh_function(self):
        """subdivide_area_mesh() creates N² sub-elements in model data."""
        from fea_toolkit.model.geometry import subdivide_area_mesh
        from fea_toolkit.model.sap_data import (
            AreaElement as _AreaElement,
        )
        from fea_toolkit.model.sap_data import (
            Node as _Node,
        )

        # Create a simple quad
        nodes = {
            "n1": _Node(node_id="n1", node_tag=1, x=0, y=0, z=0),
            "n2": _Node(node_id="n2", node_tag=2, x=4, y=0, z=0),
            "n3": _Node(node_id="n3", node_tag=3, x=4, y=4, z=0),
            "n4": _Node(node_id="n4", node_tag=4, x=0, y=4, z=0),
        }
        areas = {
            "A1": _AreaElement(
                area_id="A1", area_tag=10, node_ids=["n1", "n2", "n3", "n4"], thickness=0.2
            ),
        }
        assignments = {"A1": "Slab"}

        # Snapshot node keys before calling (function modifies in-place)
        pre_keys = set(nodes.keys())

        result_areas, _result_assign, result_nodes, _ = subdivide_area_mesh(
            areas,
            assignments,
            nodes,
            n=2,
        )

        # Parent should be inactive with 4 children
        assert result_areas["A1"].inactive is True
        assert len(result_areas["A1"].child_ids) == 4  # 2×2 = 4

        # Sub-elements should exist
        for j in range(2):
            for i in range(2):
                sub_id = f"A1_sub_{j}_{i}"
                assert sub_id in result_areas
                assert not result_areas[sub_id].inactive
                assert result_areas[sub_id].parent_id == "A1"
                assert len(result_areas[sub_id].node_ids) == 4
                # All referenced nodes should exist
                for nid in result_areas[sub_id].node_ids:
                    assert nid in result_nodes

        # New interior nodes created (function modifies dict in-place)
        new_nodes = {k: v for k, v in result_nodes.items() if k not in pre_keys}
        assert len(new_nodes) == 5  # 3×3 grid - 4 corners = 5 interior nodes

    def test_subdivide_3x3(self):
        """3×3 subdivision creates 9 sub-elements."""
        from fea_toolkit.model.geometry import subdivide_area_mesh
        from fea_toolkit.model.sap_data import (
            AreaElement as _AreaElement,
        )
        from fea_toolkit.model.sap_data import (
            Node as _Node,
        )

        nodes = {
            "n1": _Node(node_id="n1", node_tag=1, x=0, y=0, z=0),
            "n2": _Node(node_id="n2", node_tag=2, x=6, y=0, z=0),
            "n3": _Node(node_id="n3", node_tag=3, x=6, y=6, z=0),
            "n4": _Node(node_id="n4", node_tag=4, x=0, y=6, z=0),
        }
        areas = {
            "A1": _AreaElement(
                area_id="A1", area_tag=10, node_ids=["n1", "n2", "n3", "n4"], thickness=0.2
            ),
        }
        assignments = {"A1": "Slab"}

        pre_keys = set(nodes.keys())
        result_areas, _, result_nodes, _ = subdivide_area_mesh(
            areas,
            assignments,
            nodes,
            n=3,
        )

        assert len(result_areas["A1"].child_ids) == 9  # 3×3 = 9
        new_nodes = {k: v for k, v in result_nodes.items() if k not in pre_keys}
        # 4×4 grid - 4 corners = 12 interior nodes
        assert len(new_nodes) == 12

    def test_subdivide_with_selection(self):
        """Selection limits which areas are subdivided."""
        from fea_toolkit.model.geometry import subdivide_area_mesh
        from fea_toolkit.model.sap_data import (
            AreaElement as _AreaElement,
        )
        from fea_toolkit.model.sap_data import (
            Node as _Node,
        )

        nodes = {
            "n1": _Node(node_id="n1", node_tag=1, x=0, y=0, z=0),
            "n2": _Node(node_id="n2", node_tag=2, x=4, y=0, z=0),
            "n3": _Node(node_id="n3", node_tag=3, x=4, y=4, z=0),
            "n4": _Node(node_id="n4", node_tag=4, x=0, y=4, z=0),
            "n5": _Node(node_id="n5", node_tag=5, x=0, y=0, z=4),
            "n6": _Node(node_id="n6", node_tag=6, x=4, y=0, z=4),
            "n7": _Node(node_id="n7", node_tag=7, x=4, y=4, z=4),
            "n8": _Node(node_id="n8", node_tag=8, x=0, y=4, z=4),
        }
        areas = {
            "A1": _AreaElement(
                area_id="A1", area_tag=10, node_ids=["n1", "n2", "n3", "n4"], thickness=0.2
            ),
            "A2": _AreaElement(
                area_id="A2", area_tag=11, node_ids=["n5", "n6", "n7", "n8"], thickness=0.2
            ),
        }
        assignments = {"A1": "Slab", "A2": "Slab"}

        # Only subdivide A1
        result_areas, _, _, _ = subdivide_area_mesh(
            areas,
            assignments,
            nodes,
            n=2,
            selection={"A1"},
        )

        assert result_areas["A1"].inactive is True
        assert len(result_areas["A1"].child_ids) == 4
        # A2 should be unchanged
        assert result_areas["A2"].inactive is False
        assert len(result_areas["A2"].child_ids) == 0

    def test_shell_subdivision_in_builder(self, sample_shell_md):
        """Shell subdivision via Preprocessor creates sub-elements
        and the build/analysis completes successfully.
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
            "subdivide_shells": 2,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        b.build_domain()

        # Parent area should be inactive with children
        parent = mm.area_elements.get("S1")
        assert parent is not None
        assert parent.inactive is True
        assert len(parent.child_ids) == 4

        # Sub-elements should exist and be active
        for j in range(2):
            for i in range(2):
                sub_id = f"S1_sub_{j}_{i}"
                sub = mm.area_elements.get(sub_id)
                assert sub is not None, f"Missing sub-element {sub_id}"
                assert not sub.inactive
                assert sub.parent_id == "S1"

        # Frame elements (stored in MeshModel)
        total_frames = len(mm.frame_elements)
        # Original 4 columns → should now have more after subdivision splitting
        assert total_frames >= 4

        # Build should have completed — try static analysis
        b.compute_seismic_masses()
        results = b.run_static_analysis(
            pattern_scales={"DEAD": 1.0},
        )
        assert "nodal_displacements" in results

        # For a slab under self-weight, some nodes should displace
        max_disp = max(
            sum(abs(d) for d in disp) for disp in results["nodal_displacements"].values()
        )
        assert max_disp > 1e-8, "Slab shows no displacement under self-weight"

        # Verify export includes the frame elements (4 columns).
        # In this test model columns meet the slab only at endpoints,
        # so no frame splitting at sub-nodes occurs.
        import tempfile

        npz_path = str(tempfile.mkstemp(suffix=".npz")[1])
        try:
            b.export_results(npz_path, static_results={"DEAD": results})
            import numpy as np

            with np.load(npz_path, allow_pickle=True) as data:
                # Unified export uses frame_sap_id
                assert "frame_sap_id" in data, f"Keys: {list(data.keys())}"
                sap_ids = list(data["frame_sap_id"])
                # All 4 original columns should be present
                assert len(sap_ids) >= 4, f"Expected ≥4 frame elements in NPZ, got {len(sap_ids)}"
        finally:
            import os

            if os.path.exists(npz_path):
                os.remove(npz_path)

        ops.wipe()

    def test_subdivision_npz_export(self, sample_shell_md, tmp_path):
        """Shell subdivision is visible via export (model-data level)."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
            "subdivide_shells": 2,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        b.build_domain()
        try:
            results = b.run_static_analysis(
                pattern_scales={"DEAD": 1.0},
            )
            npz_path = str(tmp_path / "test_subdiv.npz")
            b.export_results(npz_path, static_results={"DEAD": results})

            data = dict(np.load(npz_path, allow_pickle=True))
            # Unified export uses frame_sap_id / shell_* arrays
            assert "frame_sap_id" in data, f"Expected frame_sap_id, got keys: {list(data.keys())}"
            assert "shell_sap_id" in data or "shell_eid" in data, (
                f"Missing shell arrays. Keys: {list(data.keys())}"
            )
            # At least the original 4 frame elements exist
            assert len(data["frame_sap_id"]) >= 4
        finally:
            ops.wipe()

    def test_unified_npz_includes_subdivided_shells(self, sample_shell_md, tmp_path):
        """Unified NPZ export includes subdivided shells as shell_* arrays."""
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
            "subdivide_shells": 2,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        b.build_domain()
        try:
            results = b.run_static_analysis(
                pattern_scales={"DEAD": 1.0},
            )
            npz_path = str(tmp_path / "test_unified_subdiv.npz")
            b.export_results(npz_path, static_results={"DEAD": results})

            import numpy as np

            data = dict(np.load(npz_path, allow_pickle=True))
            # Unified format: shell_eid should contain sub-elements
            assert "shell_eid" in data, f"shell_eid missing. Keys: {list(data.keys())}"
            assert len(data["shell_eid"]) > 0, "shell_eid is empty"

            # shell_sap_id should contain the sub-element IDs
            assert "shell_sap_id" in data
            shell_ids = list(data["shell_sap_id"])
            sub_ids = [sid for sid in shell_ids if "_sub_" in str(sid)]
            assert len(sub_ids) == 4, (
                f"Expected 4 subdivided shells in NPZ, got {len(sub_ids)}: {sub_ids}"
            )
            # Original parent should not appear as active shell
            assert "S1" not in shell_ids, "Inactive parent area should not appear in shell_sap_id"
        finally:
            ops.wipe()

    def test_extract_static_shell_forces(self, sample_shell_md):
        """extract_static_shell_forces() returns local stress resultants.

        After running a static analysis on a model with shell elements,
        the method returns per-element membrane forces (fx, fy, fxy)
        and bending moments (mx, my, mxy).
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        b.build_domain()
        try:
            results = b.run_static_analysis(
                pattern_scales={"DEAD": 1.0},
            )
            # Run BEFORE building and analysis (no analysis yet)
            # Actually need to run after analysis — the results dict
            # confirms the analysis completed.
            assert results is not None

            shell_forces = b.extract_static_shell_forces()
            # With a single slab area (S1) that is active, we expect
            # at least one shell element whose parent is S1
            assert isinstance(shell_forces, dict)
            assert len(shell_forces) > 0, (
                f"Expected shell forces, got empty dict. shell_tag_map={b._shell_tag_map}"
            )

            for aid, f in shell_forces.items():
                assert isinstance(aid, str)
                assert f["elem_tag"] > 0
                assert isinstance(f["fx"], float)
                assert isinstance(f["fy"], float)
                assert isinstance(f["fxy"], float)
                assert isinstance(f["mx"], float)
                assert isinstance(f["my"], float)
                assert isinstance(f["mxy"], float)
                # Node tags should be present
                assert len(f["node_tags"]) >= 3
                # Sec name should be non-empty
                assert isinstance(f["sec_name"], str)

            # Verify the shell_tag_map has the expected area ID
            assert "S1" in b._shell_tag_map or any("_sub_" in k for k in b._shell_tag_map), (
                "No S1 or subdivided shell tag in _shell_tag_map"
            )
        finally:
            ops.wipe()

    def test_shell_forces_reach_the_in_memory_case_archive(self, sample_shell_md):
        """``run_case_set`` threads shell resultants through to the repository.

        The shell overlay reads ``ResultsRepository.shell_forces(case)``, so
        the in-memory run path must carry per-case shell resultants the same
        way it carries frame end forces — no export, no file.
        """
        from fea_toolkit.analysis.linear import run_case_set
        from fea_toolkit.io.results_repository import NpzResultsRepository
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        try:
            result = run_case_set(
                sample_shell_md,
                mm,
                {"DEAD": {"DEAD": 1.0}},
                config={
                    "element_type": "elasticBeamColumn",
                    "verbose": False,
                    "create_shells": True,
                },
            )
            repository = NpzResultsRepository(result["arrays"])
            assert repository.has_shell_forces("DEAD") is True
            shell_forces = repository.shell_forces("DEAD")
            assert shell_forces, "expected per-case shell forces through the in-memory path"
            for aid, f in shell_forces.items():
                assert {"fx", "fy", "fxy", "mx", "my", "mxy"} <= set(f), (
                    f"shell {aid!r} missing resultants: {sorted(f)}"
                )
        finally:
            ops.wipe()

    def test_extract_rs_shell_forces(self, sample_shell_md):
        """``extract_rs_shell_forces`` returns CQC-combined shell resultants.

        Runs a modal + response-spectrum pass on the slab model and checks the
        per-mode CQC combination yields one record per active shell, carrying
        the six membrane/bending resultants.
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        b = AnalysisBuilder(mm, cfg)
        b.build_domain()
        try:
            b.compute_seismic_masses()
            modal = b.run_modal_analysis(num_modes=3, print_results=False)
            periods = modal["periods"]
            assert periods, "modal analysis returned no periods"
            T = [0.0, 0.1, 0.5, 1.0, 3.0]
            Sa = [0.5, 1.0, 1.0, 0.5, 0.2]
            result = b.extract_rs_shell_forces(
                num_modes=len(periods),
                modal_periods=periods,
                spectrum_periods=T,
                spectrum_accels=Sa,
                direction="X",
                damping_ratio=0.05,
                print_results=False,
            )
            shell_results = result["shell_results"]
            assert shell_results, "expected at least one shell resultant record"
            assert result["combination"] == "cqc"
            for r in shell_results:
                assert r["shell_id"], "shell record missing its SAP id"
                assert {"fx", "fy", "fxy", "mx", "my", "mxy"} <= set(r), (
                    f"shell {r['shell_id']!r} missing resultants: {sorted(r)}"
                )
        finally:
            ops.wipe()

    def test_rs_facade_records_forces_by_default(self, sample_shell_md):
        """The RS facade stores combined frame + shell forces on the result.

        ``run_response_spectrum_analysis`` wires ``extract_element_rs_forces``
        (recorder path) and ``extract_rs_shell_forces`` into ``data``, so the
        recipe verb carries them without a second solve.
        """
        from fea_toolkit.analysis.modal import run_modal_analysis
        from fea_toolkit.analysis.rs import run_response_spectrum_analysis
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        try:
            modal = run_modal_analysis(mm, n_modes=3, config={"create_shells": True})
            T = [0.0, 0.1, 0.5, 1.0, 3.0]
            Sa = [0.5, 1.0, 1.0, 0.5, 0.2]
            rs = run_response_spectrum_analysis(
                mm,
                modal,
                "X",
                T,
                Sa,
                n_modes=3,
                config={"create_shells": True},
            )
            element_forces = rs.data["element_forces"]
            assert element_forces.get("element_results"), (
                "expected frame element forces through the recorder path"
            )
            shell_forces = rs.data["shell_forces"]
            assert shell_forces.get("shell_results"), "expected shell resultants through the facade"
        finally:
            ops.wipe()

    def test_rs_facade_skips_forces_when_disabled(self, sample_shell_md):
        """``record_*_forces=False`` drops the force blocks but keeps the rest.

        Force extraction is opt-out: a run that only needs base shear and the
        deformed shape sets both flags off and the result carries empty force
        blocks rather than raising.
        """
        from fea_toolkit.analysis.modal import run_modal_analysis
        from fea_toolkit.analysis.rs import run_response_spectrum_analysis
        from fea_toolkit.opensees.preprocessor import preprocess_model

        cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": False,
            "verbose": False,
            "create_shells": True,
        }
        mm = preprocess_model(sample_shell_md, cfg)
        try:
            modal = run_modal_analysis(mm, n_modes=3, config={"create_shells": True})
            T = [0.0, 0.1, 0.5, 1.0, 3.0]
            Sa = [0.5, 1.0, 1.0, 0.5, 0.2]
            rs = run_response_spectrum_analysis(
                mm,
                modal,
                "X",
                T,
                Sa,
                n_modes=3,
                config={"create_shells": True},
                record_frame_forces=False,
                record_shell_forces=False,
            )
            assert rs.data["element_forces"] == {}
            assert rs.data["shell_forces"] == {}
            assert "base_shear_cqc" in rs.data["rs_result"]
        finally:
            ops.wipe()


# ============================================================================
# HDF5 reader round-trip
# ============================================================================


class TestHdf5RoundTrip:
    """Verify HDF5 write → read produces the same data as NPZ."""

    def setup_method(self):
        pytest.importorskip("h5py")

    def test_write_hdf5_and_read_back(self, tmp_path):
        """Write a minimal schema dict to HDF5 and read it back.

        Exercises:
            unified_writer._write_h5() →
            npz_reader.read_results_hdf5()
        """
        from fea_toolkit.io.npz_reader import read_results_hdf5
        from fea_toolkit.io.unified_writer import _write_h5

        # Minimal dict matching the NPZ schema
        arrays = {
            "node_tag": np.array([1, 2, 3], dtype=int),
            "node_sap_id": np.array(["1", "2", "3"]),
            "node_x": np.array([0.0, 4.0, 4.0]),
            "node_y": np.array([0.0, 0.0, 0.0]),
            "node_z": np.array([0.0, 0.0, 3.0]),
            "frame_eid": np.array([0, 1], dtype=int),
            "frame_sap_id": np.array(["1", "2"]),
            "frame_parent_sap_id": np.array(["", ""]),
            "frame_sec_name": np.array(["COL", "BEAM"]),
            "frame_node_i": np.array([1, 2], dtype=int),
            "frame_node_j": np.array([2, 3], dtype=int),
            "frame_t_start": np.array([0.0, 0.0]),
            "frame_t_end": np.array([1.0, 1.0]),
            "static_case_labels": np.array(["DEAD"]),
            "static/DEAD/fx_i": np.array([0.0, 0.0]),
            "static/DEAD/node_dx": np.array([0.0, 0.05, 0.08]),
            "static/DEAD/node_dy": np.array([0.0, 0.0, 0.02]),
            "static/DEAD/node_dz": np.array([0.0, 0.0, 0.0]),
        }

        h5_path = str(tmp_path / "test_roundtrip.h5")
        _write_h5(h5_path, arrays)

        # Read back
        data = read_results_hdf5(h5_path)

        # Every key should be present
        for key, expected in arrays.items():
            assert key in data, f"Missing key: {key}"
            actual = data[key]
            assert np.array_equal(actual, expected), (
                f"Mismatch for {key}: expected {expected}, got {actual}"
            )

        # String arrays should read back as numpy arrays
        assert isinstance(data["frame_sec_name"], np.ndarray)
        assert list(data["frame_sec_name"]) == ["COL", "BEAM"]

    def test_read_results_dispatcher(self, tmp_path):
        """The read_results() dispatcher auto-detects NPZ vs HDF5."""
        from fea_toolkit.io.npz_reader import read_results
        from fea_toolkit.io.unified_writer import _write_h5

        arrays = {
            "node_tag": np.array([1, 2], dtype=int),
            "node_sap_id": np.array(["1", "2"]),
            "node_x": np.array([0.0, 4.0]),
            "node_y": np.array([0.0, 0.0]),
            "node_z": np.array([0.0, 0.0]),
        }

        # Write HDF5
        h5_path = str(tmp_path / "test_dispatch.h5")
        _write_h5(h5_path, arrays)
        data_h5 = read_results(h5_path)
        assert "node_tag" in data_h5
        assert list(data_h5["node_tag"]) == [1, 2]

        # Write NPZ
        npz_path = str(tmp_path / "test_dispatch.npz")
        np.savez_compressed(npz_path, **arrays)
        data_npz = read_results(npz_path)
        assert "node_tag" in data_npz
        assert list(data_npz["node_tag"]) == [1, 2]

    def test_read_results_hdf5_dict_compatible(self, tmp_path):
        """Dict from read_results_hdf5 can be used by _resolve_mesh_data."""
        from fea_toolkit.io.npz_reader import read_results_hdf5
        from fea_toolkit.io.unified_writer import _write_h5
        from fea_toolkit.plotting.viz import _resolve_mesh_data

        arrays = {
            "node_tag": np.array([1, 2, 3], dtype=int),
            "node_sap_id": np.array(["1", "2", "3"]),
            "node_x": np.array([0.0, 4.0, 4.0]),
            "node_y": np.array([0.0, 0.0, 0.0]),
            "node_z": np.array([0.0, 0.0, 3.0]),
            "frame_eid": np.array([0, 1], dtype=int),
            "frame_sap_id": np.array(["1", "2"]),
            "frame_parent_sap_id": np.array(["", ""]),
            "frame_sec_name": np.array(["COL", "BEAM"]),
            "frame_node_i": np.array([1, 2], dtype=int),
            "frame_node_j": np.array([2, 3], dtype=int),
            "frame_t_start": np.array([0.0, 0.0]),
            "frame_t_end": np.array([1.0, 1.0]),
        }

        h5_path = str(tmp_path / "test_compat.h5")
        _write_h5(h5_path, arrays)
        data = read_results_hdf5(h5_path)

        # _resolve_mesh_data should accept it
        # Note: _resolve_mesh_data stores each node under two keys
        # (SAP ID string + node tag int) for fast lookup, so 3 nodes
        # produce 6 dict entries.
        resolved = _resolve_mesh_data(data)
        assert len(resolved["nodes"]) == 6
        # Verify dual-key contract: each node is addressable by both
        # its SAP-ID string and its integer tag to the same entry.
        for i in range(len(arrays["node_tag"])):
            tag = int(arrays["node_tag"][i])
            sid = str(arrays["node_sap_id"][i])
            assert tag in resolved["nodes"], f"node tag {tag} not in resolved nodes"
            assert sid in resolved["nodes"], f"node sap_id {sid} not in resolved nodes"
            assert resolved["nodes"][sid] is resolved["nodes"][tag], (
                f"entries for {sid} and {tag} are not the same object"
            )
        assert len(resolved["frames"]) == 2


# ============================================================================
# run_linear_cases — response-spectrum block
# ============================================================================


class TestLinearCasesResponseSpectrum:
    """``run_linear_cases``' internal RS pass must survive degenerate models.

    ``make_sample_model()`` is a single 10 m column, so it converges far fewer
    modes than the requested ``n_modes``.  The RS block previously indexed past
    the end of the (shorter) period/eigenvalue lists, raising
    ``IndexError: list index out of range`` — which was swallowed by the
    warn-and-zero ``except``, silently producing empty RS rows.
    """

    def test_rs_block_clamps_to_available_modes(self, sample_md, capsys):
        from fea_toolkit.analysis.linear import run_linear_cases
        from fea_toolkit.opensees.preprocessor import preprocess_model

        mesh = preprocess_model(sample_md, _AB_CONFIG)
        try:
            df = run_linear_cases(
                sample_md,
                mesh,
                spec_cfg={"intensity": 8, "site_class": "II", "damping": 0.05},
                linear_cfg={"n_modes": 12},
            )
        finally:
            ops.wipe()

        out = capsys.readouterr().out
        # The degenerate path must not surface as a failure.
        assert "list index out of range" not in out
        assert "RS-X failed" not in out
        assert "RS-Y failed" not in out

        rs_rows = df[df["Case"].isin(["RS-X", "RS-Y"])]
        assert len(rs_rows) == 2
        # Real results, not the zeroed fallback.
        assert (rs_rows["Roof disp"] > 0).all()

    def test_modal_filters_over_requested_sentinels(self, sample_md):
        """Over-requesting modes must not yield DBL_MAX sentinel "modes".

        ``ops.eigen(12)`` on this 3-dynamic-DOF column pads the result with
        DBL_MAX; those passed the old ``ev > 1e-12`` filter and produced
        ω ≈ 1e154, which overflowed the CQC denominator downstream.
        """
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        mesh = preprocess_model(sample_md, _AB_CONFIG)
        ab = AnalysisBuilder(mesh, _AB_CONFIG)
        try:
            ab.build_domain()
            ab.compute_seismic_masses()
            modal = ab.run_modal_analysis(num_modes=12, print_results=False)
        finally:
            ops.wipe()

        assert 0 < len(modal["periods"]) < 12
        assert all(np.isfinite(modal["periods"]))
        assert all(ev < 1e30 for ev in modal["eigenvalues"])

    def test_rs_block_handles_single_mode_requests(self, sample_md, capsys):
        """A one-mode RS request still produces a usable row.

        The first mode of this cantilever is weak-axis (Y) bending, so requesting
        a single mode legitimately yields ~zero X roof displacement — the point
        here is that the request completes instead of indexing past the modal
        arrays or overflowing CQC.
        """
        from fea_toolkit.analysis.linear import run_linear_cases
        from fea_toolkit.opensees.preprocessor import preprocess_model

        mesh = preprocess_model(sample_md, _AB_CONFIG)
        try:
            df = run_linear_cases(
                sample_md,
                mesh,
                spec_cfg={"intensity": 8, "site_class": "II", "damping": 0.05},
                linear_cfg={"n_modes": 1},
            )
        finally:
            ops.wipe()

        out = capsys.readouterr().out
        assert "list index out of range" not in out
        assert "RS-X failed" not in out

        rs_rows = df[df["Case"] == "RS-X"]
        assert len(rs_rows) == 1
        assert rs_rows["Roof disp"].iloc[0] >= 0.0
