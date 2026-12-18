"""Tests for preprocessor-level rigid end zones (Level 1 joint modelling).

Covers :func:`fea_toolkit.model.geometry.derive_rigid_end_offsets` and its
wiring through :func:`fea_toolkit.opensees.preprocessor.preprocess_model`
via the ``rigid_end_zones`` / ``rigid_offset_factor`` /
``rigid_offset_absolute`` / ``joint_extents`` config options.
"""

import pytest

from fea_toolkit.model.geometry import derive_rigid_end_offsets
from fea_toolkit.model.sap_data import (
    AreaElement,
    FrameDistributedLoad,
    FrameElement,
    FrameEndOffset,
    Material,
    Node,
    RectangularSection,
    Restraint,
    SAPModelData,
    ShellSection,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import _redistribute_span_load_to_children, preprocess_model


def _l_frame() -> SAPModelData:
    """Minimal one-bay L-frame: a column (along Z) + a beam (along X)."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 0.0, 0.0, 2.0),
        "3": Node("3", 3, 3.5, 0.0, 2.0),
    }
    # Planar X-Z model in the 3D engine: the out-of-plane DOFs (UY, RX,
    # RZ) at the in-plane nodes are restrained.  Sections carry explicit
    # A/I/J (400 x 300) so the elastic builder produces non-degenerate
    # stiffness (bare Section subclasses default A/I to 0).
    restraints = {
        "1": Restraint([1, 1, 1, 1, 1, 1]),
        "2": Restraint([0, 1, 0, 0, 0, 1]),
        "3": Restraint([0, 1, 0, 0, 0, 1]),
    }
    materials = {"M": Material(name="M", type="Steel", E_mod=200e6)}
    sections = {
        "COL": RectangularSection(
            name="COL",
            shape="Rectangular",
            material="M",
            depth=0.4,
            bf=0.3,
            A=0.12,
            I33=1.6e-3,
            I22=9.0e-4,
            J=2.0e-3,
        ),
        "BEAM": RectangularSection(
            name="BEAM",
            shape="Rectangular",
            material="M",
            depth=0.4,
            bf=0.3,
            A=0.12,
            I33=1.6e-3,
            I22=9.0e-4,
            J=2.0e-3,
        ),
    }
    frame_elements = {
        "1": FrameElement("1", 1, "1", "2"),  # column, node 1 -> 2 (Z)
        "2": FrameElement("2", 2, "2", "3"),  # beam, node 2 -> 3 (X)
    }
    frame_assignments = {"1": "COL", "2": "BEAM"}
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
    )


class TestDeriveRigidEndOffsets:
    def test_orthogonal_beam_column_half_depth(self):
        """Each member end at the joint gets 0.5 x the intersecting depth."""
        md = _l_frame()
        offs = derive_rigid_end_offsets(
            md.frame_elements, md.frame_assignments, md.nodes, md.sections
        )
        # Column end_j at node 2 -> 0.5 x beam depth 0.4 = 0.2; base -> 0.
        assert offs["1"].end_i == 0.0
        assert offs["1"].end_j == pytest.approx(0.2)
        # Beam end_i at node 2 -> 0.2; free end_j -> 0.
        assert offs["2"].end_i == pytest.approx(0.2)
        assert offs["2"].end_j == 0.0

    def test_collinear_connector_ignored(self):
        """Two collinear beams meeting at a node produce no offset."""
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 3.0, 0.0, 0.0),
            "3": Node("3", 3, 6.0, 0.0, 0.0),
        }
        sections = {
            "B": RectangularSection(name="B", shape="Rectangular", material="M", depth=0.4, bf=0.3)
        }
        elements = {
            "1": FrameElement("1", 1, "1", "2"),
            "2": FrameElement("2", 2, "2", "3"),
        }
        assignments = {"1": "B", "2": "B"}
        assert derive_rigid_end_offsets(elements, assignments, nodes, sections) == {}

    def test_absolute_override(self):
        md = _l_frame()
        offs = derive_rigid_end_offsets(
            md.frame_elements,
            md.frame_assignments,
            md.nodes,
            md.sections,
            absolute=0.25,
        )
        assert offs["1"].end_j == pytest.approx(0.25)
        assert offs["2"].end_i == pytest.approx(0.25)

    def test_factor_scaling(self):
        md = _l_frame()
        offs = derive_rigid_end_offsets(
            md.frame_elements,
            md.frame_assignments,
            md.nodes,
            md.sections,
            factor=1.0,
        )
        assert offs["1"].end_j == pytest.approx(0.4)  # full intersecting depth

    def test_joint_extents_subtracted_and_clamped(self):
        md = _l_frame()
        # Joint panel larger than the derived offset -> fully cancelled.
        offs = derive_rigid_end_offsets(
            md.frame_elements,
            md.frame_assignments,
            md.nodes,
            md.sections,
            joint_extents={"2": 0.3},
        )
        assert offs == {}
        # Smaller joint panel -> partial offset remains.
        offs2 = derive_rigid_end_offsets(
            md.frame_elements,
            md.frame_assignments,
            md.nodes,
            md.sections,
            joint_extents={"2": 0.1},
        )
        assert offs2["1"].end_j == pytest.approx(0.1)
        assert offs2["2"].end_i == pytest.approx(0.1)


class TestPreprocessorRigidEndZones:
    def test_default_off_no_links(self):
        """``rigid_end_zones`` defaults to off -> no rigid links emitted."""
        mesh = preprocess_model(_l_frame(), {})
        assert mesh.offset_rigid_links == []

    def test_enabled_creates_links(self):
        """``rigid_end_zones=True`` (beam fallback) -> one rigid link per member end."""
        mesh = preprocess_model(
            _l_frame(), {"rigid_end_zones": True, "rigid_offset_method": "beam"}
        )
        assert len(mesh.offset_rigid_links) == 2
        link_ids = {link[0] for link in mesh.offset_rigid_links}
        assert "1_rigid_j" in link_ids
        assert "2_rigid_i" in link_ids

    def test_explicit_offsets_win(self):
        """Explicit ``frame_end_offsets`` replace auto-derived values."""
        md = _l_frame()
        md.frame_end_offsets = {"1": FrameEndOffset(end_j=0.3)}
        mesh = preprocess_model(md, {"rigid_end_zones": True, "rigid_offset_method": "beam"})
        link_ids = {link[0] for link in mesh.offset_rigid_links}
        assert "1_rigid_j" in link_ids
        assert "2_rigid_i" in link_ids
        # Column top offset node at z = 2.0 - 0.3 = 1.7 (explicit end_j wins
        # over the auto-derived 0.2).
        assert mesh.nodes["1_off_j"].z == pytest.approx(1.7)

    def test_orphan_joint_node_retained(self):
        """The joint node survives the orphan-node step (singularity fix).

        After ``apply_frame_end_offsets`` rewires the members to offset
        nodes, the original joint node ("2") is referenced only by the
        rigid-link bookkeeping.  Dropping it would leave the links
        unconnected -> singular stiffness matrix (previously observed as
        ``BandGenLinLapackSolver ... matrix singular U(i,i)=0``).
        """
        mesh = preprocess_model(
            _l_frame(), {"rigid_end_zones": True, "rigid_offset_method": "beam"}
        )
        assert "2" in mesh.nodes
        assert len(mesh.offset_rigid_links) == 2

    def test_absolute_config(self):
        """``rigid_offset_absolute`` overrides the derived ``factor x D``."""
        mesh = preprocess_model(
            _l_frame(),
            {
                "rigid_end_zones": True,
                "rigid_offset_absolute": 0.25,
                "rigid_offset_method": "beam",
            },
        )
        # Column top offset node at z = 2.0 - 0.25 = 1.75.
        assert mesh.nodes["1_off_j"].z == pytest.approx(1.75)
        # Beam left offset node at x = 0.0 + 0.25 = 0.25.
        assert mesh.nodes["2_off_i"].x == pytest.approx(0.25)

    def test_joint_extents_config(self):
        """``joint_extents`` consumes the derived offset -> no rigid links."""
        mesh = preprocess_model(
            _l_frame(),
            {
                "rigid_end_zones": True,
                "joint_extents": {"2": 0.3},
                "rigid_offset_method": "beam",
            },
        )
        assert mesh.offset_rigid_links == []

    def test_offset_nodes_excluded_from_storey_diaphragms(self):
        """Offset nodes are not swept into storey-detected diaphragm groups.

        ``rigid_diaphragms: True`` forces storey-based detection (Path B),
        which clusters nodes by Z.  The column's offset node (z = 2 − 0.2 =
        1.8) and the beam's offset node (z = 2.0) sit inside the top storey's
        clustering band and would otherwise be swept into the diaphragm —
        double-constraining rigid-link slaves.  They must be excluded.
        """
        mesh = preprocess_model(
            _l_frame(),
            {
                "rigid_end_zones": True,
                "rigid_offset_method": "beam",
                "rigid_diaphragms": True,
            },
        )
        all_ids = [nid for _z, ids in mesh.diaphragm_components for nid in ids]
        # The real joints remain in the diaphragm groups…
        assert "2" in all_ids
        assert "3" in all_ids
        # …but no internal offset node is swept in.
        assert not any(nid.endswith(("_off_i", "_off_j")) for nid in all_ids)


class TestBuilderRigidEndZones:
    """Analysis-level behaviour of the frame member rigid end zones."""

    def test_mpc_links_build_and_run_static(self):
        """``rigid_link_mpc=True`` emits MPC rigid links; a static step runs.

        Regression for the two failure modes the MPC path fixed: (a) the
        orphan-node step dropped the joint nodes that only the rigid links
        reference (singular matrix), and (b) very stiff elastic links
        ill-condition the system under the solver.
        """
        import openseespy.opensees as ops
        from openseespy.opensees import wipe

        cfg = {"rigid_end_zones": True, "rigid_link_mpc": True}
        mesh = preprocess_model(_l_frame(), cfg)
        assert len(mesh.offset_rigid_links) == 2
        builder = AnalysisBuilder(mesh, cfg)
        try:
            builder.build_domain()
            # The joint node the orphan-node fix protects is in the domain.
            assert mesh.nodes["2"].node_tag in ops.getNodeTags()
            tip = mesh.nodes["3"].node_tag
            base = mesh.nodes["1"].node_tag
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            ops.load(tip, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0)
            ops.constraints("Transformation")
            ops.numberer("RCM")
            ops.system("BandGeneral")
            ops.test("NormDispIncr", 1e-8, 30)
            ops.algorithm("Newton")
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            assert ops.analyze(1) == 0
            # Load path through the MPCs: tip load equilibrated at the base.
            ops.reactions()
            assert abs(ops.nodeReaction(base, 1) + 100.0) < 1e-4
        finally:
            wipe()

    def test_beam_fallback_creates_elastic_links(self):
        """``rigid_offset_method="beam"`` emits stiff elastic rigid links."""
        import openseespy.opensees as ops
        from openseespy.opensees import wipe

        cfg = {"rigid_end_zones": True, "rigid_offset_method": "beam"}
        mesh = preprocess_model(_l_frame(), cfg)
        builder = AnalysisBuilder(mesh, cfg)
        try:
            builder.build_domain()
            # 2 frame elements + 2 elastic rigid links.
            assert len(ops.getEleTags()) == 4
            assert builder._rigid_section_tag is not None
        finally:
            wipe()

    def test_mpc_method_key_emits_mpc(self):
        """``rigid_offset_method="mpc"`` emits MPCs, not elastic rigid links.

        Pins the single-spelling fix: before it, the builder read the legacy
        ``rigid_link_mpc`` boolean directly, so the new ``"mpc"`` key silently
        degraded to stiff elastic links (2 frame + 2 link elements = 4).
        MPCs add no elements, so the domain holds only the 2 frame elements.
        """
        import openseespy.opensees as ops
        from openseespy.opensees import wipe

        cfg = {"rigid_end_zones": True, "rigid_offset_method": "mpc"}
        mesh = preprocess_model(_l_frame(), cfg)
        assert len(mesh.offset_rigid_links) == 2
        builder = AnalysisBuilder(mesh, cfg)
        try:
            builder.build_domain()
            assert len(ops.getEleTags()) == 2
        finally:
            wipe()

    def test_mpc_with_diaphragms_warns(self):
        """MPC end offsets coexisting with diaphragms emit a conflict warning."""
        import warnings

        with pytest.warns(UserWarning, match="coexists with diaphragm/BODY"):
            preprocess_model(
                _l_frame(),
                {
                    "rigid_end_zones": True,
                    "rigid_link_mpc": True,
                    "rigid_diaphragms": True,
                },
            )
        # Without diaphragms the same MPC offsets are legitimate — no warning.
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            preprocess_model(_l_frame(), {"rigid_end_zones": True, "rigid_link_mpc": True})

    def test_rigid_zones_stiffen_lateral_response(self):
        """Rigid end zones shorten the members -> smaller lateral drift."""
        import openseespy.opensees as ops
        from openseespy.opensees import wipe

        def drift(rigid):
            cfg = {"rigid_end_zones": rigid, "rigid_link_mpc": rigid}
            mesh = preprocess_model(_l_frame(), cfg)
            builder = AnalysisBuilder(mesh, cfg)
            try:
                builder.build_domain()
                tip = mesh.nodes["3"].node_tag
                ops.timeSeries("Linear", 1)
                ops.pattern("Plain", 1, 1)
                ops.load(tip, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0)
                ops.constraints("Transformation")
                ops.numberer("RCM")
                ops.system("BandGeneral")
                ops.test("NormDispIncr", 1e-8, 30)
                ops.algorithm("Newton")
                ops.integrator("LoadControl", 1.0)
                ops.analysis("Static")
                assert ops.analyze(1) == 0
                return float(abs(ops.nodeDisp(tip, 1)))
            finally:
                wipe()

        assert drift(True) < drift(False)


def test_rigid_section_scales_to_member_stiffness():
    """The ``"beam"`` fallback stiffens ≈1000× the member, in model units."""
    from types import SimpleNamespace

    from fea_toolkit.opensees._elements import ElementMixin

    md = _l_frame()
    E, A, sec_I, G, J = ElementMixin._rigid_section_properties(SimpleNamespace(mesh_model=md))
    # Both sections carry A = 0.12, I33 = 1.6e-3 on the E = 200e6 Pa material.
    assert pytest.approx(200e6) == E
    assert pytest.approx(1000.0 * 200e6 * 0.12) == E * A
    assert pytest.approx(1000.0 * 200e6 * 1.6e-3) == E * sec_I
    assert pytest.approx(E / 2.6) == G
    assert pytest.approx(sec_I) == J


def test_rigid_section_placeholder_without_material_stiffness():
    """No usable E in the model → a dimensionless 1.0 placeholder, not 2e14."""
    from types import SimpleNamespace

    from fea_toolkit.model.sap_data import RectangularSection
    from fea_toolkit.opensees._elements import ElementMixin

    # A section whose material reference is missing, so E is unknown.
    mesh = SimpleNamespace(
        sections={
            "S": RectangularSection(
                name="S", shape="Rectangular", material="NOPE", A=0.1, I33=1e-3, I22=1e-3
            )
        },
        materials={},
    )
    E, A, sec_I, G, J = ElementMixin._rigid_section_properties(SimpleNamespace(mesh_model=mesh))
    assert (E, A, sec_I, G, J) == (1.0, 1.0, 1.0, 1.0 / 2.6, 1.0)


def test_rigid_section_link_stiffness_is_unit_consistent():
    """The same physical link yields the same rigidity in N-m and N-mm models."""
    from types import SimpleNamespace

    from fea_toolkit.model.sap_data import LinkElement, LinkProperty
    from fea_toolkit.opensees._elements import ElementMixin

    def _mesh(k_t, k_r, span):
        return SimpleNamespace(
            sections={},
            materials={},
            link_properties={
                "L": LinkProperty(name="L", link_type="Linear", ke=[k_t, k_t, k_t, k_r, k_r, k_r])
            },
            links=[LinkElement(link_id="L1", node_i="1", node_j="2")],
            nodes={
                "1": Node("1", 1, 0.0, 0.0, 0.0),
                "2": Node("2", 2, span, 0.0, 0.0),
            },
        )

    def _check(k_t_si, k_r_si, k_t_mm, k_r_mm):
        em, am, im, _gm, _jm = ElementMixin._rigid_section_properties(
            SimpleNamespace(mesh_model=_mesh(k_t_si, k_r_si, 1.0))
        )
        emm, amm, imm, _gmm, _jmm = ElementMixin._rigid_section_properties(
            SimpleNamespace(mesh_model=_mesh(k_t_mm, k_r_mm, 1000.0))
        )
        # Axial rigidity E·A is a force — identical in both unit systems.
        assert pytest.approx(em * am) == emm * amm
        # Flexural rigidity E·I is a force·length² — 1 m² = 1e6 mm².
        assert pytest.approx(em * im * 1.0e6) == emm * imm

    # Both families populated: 5000 N/mm = 5e6 N/m translational, and
    # 5000 N·mm/rad = 5 N·m/rad rotational, over a 1000 mm = 1 m span.
    _check(5.0e6, 5.0, 5000.0, 5000.0)
    # Rotational-only (k_t = 0): E·A is derived from E·I / L².
    _check(0.0, 5.0, 0.0, 5000.0)
    # Translational-only (k_r = 0): E·I is derived from E·A · L² (and the
    # translationally derived k_t·L³ term drives the flexural scale).
    _check(5.0e6, 0.0, 5000.0, 0.0)


def test_rigid_section_scales_shell_by_physical_width():
    """A shell's per-unit-width E·t / E·t³/12 are scaled by the area's width."""
    from types import SimpleNamespace

    from fea_toolkit.opensees._elements import ElementMixin

    # A 2 m × 2 m square slab, 0.2 m thick on E = 200e6: width = sqrt(4 m²) = 2 m.
    mesh = SimpleNamespace(
        sections={"SLAB": ShellSection(name="SLAB", shape="Shell", material="M", thickness=0.2)},
        materials={"M": Material(name="M", type="Concrete", E_mod=200e6)},
        area_elements={
            "A1": AreaElement(
                area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"], thickness=0.2
            )
        },
        area_assignments={"A1": "SLAB"},
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 2.0, 0.0, 0.0),
            "3": Node("3", 3, 2.0, 2.0, 0.0),
            "4": Node("4", 4, 0.0, 2.0, 0.0),
        },
    )
    E, A, sec_I, G, J = ElementMixin._rigid_section_properties(SimpleNamespace(mesh_model=mesh))
    width = 2.0  # sqrt(2 m × 2 m) — the characteristic in-plane width
    assert pytest.approx(200e6) == E
    assert pytest.approx(1000.0 * 200e6 * 0.2 * width) == E * A
    assert pytest.approx(1000.0 * 200e6 * (0.2**3) / 12.0 * width) == E * sec_I
    assert pytest.approx(E / 2.6) == G
    assert pytest.approx(sec_I) == J


def test_shell_section_widths_rejects_area_with_missing_node():
    """A quad missing a corner is dropped, not accepted as a partial triangle."""
    from types import SimpleNamespace

    from fea_toolkit.opensees._elements import _shell_section_widths

    # "Q" is a quad whose 4th corner node is absent — it must contribute nothing.
    # "T" is a complete triangle (area 0.5·3·4 = 6) that must still count.
    mesh = SimpleNamespace(
        area_elements={
            "Q": AreaElement(area_id="Q", area_tag=1, node_ids=["1", "2", "3", "4"]),
            "T": AreaElement(area_id="T", area_tag=2, node_ids=["5", "6", "7"]),
        },
        area_assignments={"Q": "QUAD", "T": "TRI"},
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 100.0, 0.0, 0.0),
            "3": Node("3", 3, 0.0, 100.0, 0.0),
            # "4" intentionally missing
            "5": Node("5", 5, 0.0, 0.0, 0.0),
            "6": Node("6", 6, 3.0, 0.0, 0.0),
            "7": Node("7", 7, 0.0, 4.0, 0.0),
        },
    )
    widths = _shell_section_widths(mesh)
    assert set(widths) == {"TRI"}
    assert pytest.approx(6.0**0.5) == widths["TRI"]


def test_shell_section_widths_excludes_loads_only_area():
    """A loads-only area sharing a section must not inflate the shell's width."""
    from types import SimpleNamespace

    from fea_toolkit.opensees._elements import _shell_section_widths

    # A 2 m × 2 m shell and a 100 m × 100 m loads-only area share "SLAB"; the
    # loads-only area must not push the characteristic width up to 100.
    mesh = SimpleNamespace(
        area_elements={
            "A1": AreaElement(area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"]),
            "A2": AreaElement(area_id="A2", area_tag=2, node_ids=["5", "6", "7", "8"]),
        },
        area_assignments={"A1": "SLAB", "A2": "SLAB"},
        loads_only_area_ids={"A2"},
        nodes={
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 2.0, 0.0, 0.0),
            "3": Node("3", 3, 2.0, 2.0, 0.0),
            "4": Node("4", 4, 0.0, 2.0, 0.0),
            "5": Node("5", 5, 0.0, 0.0, 0.0),
            "6": Node("6", 6, 100.0, 0.0, 0.0),
            "7": Node("7", 7, 100.0, 100.0, 0.0),
            "8": Node("8", 8, 0.0, 100.0, 0.0),
        },
    )
    widths = _shell_section_widths(mesh)
    assert set(widths) == {"SLAB"}
    assert pytest.approx(2.0) == widths["SLAB"]


def test_unknown_offset_method_raises():
    """An unrecognised ``rigid_offset_method`` fails loudly before any path."""
    from fea_toolkit.opensees.preprocessor import _resolve_rigid_offset_method

    with pytest.raises(ValueError):
        _resolve_rigid_offset_method({"rigid_offset_method": "warp"})


def test_beam_method_offsets_survive_splitting():
    """A split frame keeps its end offsets under ``rigid_offset_method='beam'``."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 3.0, 0.0, 0.0),  # interior joint on frame "1"
        "3": Node("3", 3, 6.0, 0.0, 0.0),
    }
    md = SAPModelData(
        nodes=nodes,
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "BEAM": RectangularSection(
                name="BEAM",
                shape="Rectangular",
                material="M",
                depth=0.4,
                bf=0.3,
                A=0.12,
                I33=1.6e-3,
                I22=9.0e-4,
                J=2.0e-3,
            )
        },
        frame_elements={"1": FrameElement("1", 10, "1", "3")},
        area_elements={},
        frame_assignments={"1": "BEAM"},
        area_assignments={},
        groups={},
        frame_auto_mesh={"1": {"AtJoints": True, "AtFrames": False}},
        frame_end_offsets={"1": FrameEndOffset(end_i=1.0, end_j=1.0)},
    )
    mesh = preprocess_model(md, {"split_elements": True, "rigid_offset_method": "beam"})
    # One rigid link per end of the split chain (previously dropped silently).
    assert len(mesh.offset_rigid_links) == 2


def test_shell_subdiv_skips_offset_exclusion_for_beam_method():
    """``beam``-shortened frames are not reduced by the offset a second time.

    Under ``rigid_offset_method='beam'`` the leaf has already been shortened
    to its elastic span (``apply_frame_end_offsets`` rewires ``node_i`` to the
    offset node).  ``_split_frames_at_shell_subdiv`` must therefore not
    subtract the authored ``end_i`` again from that already-elastic geometry,
    or a shell node just past the offset (here z=3, inside the 2 m band the
    stale exclusion would re-apply) would be wrongly dropped.
    """
    import warnings

    from fea_toolkit.model.sap_data import AreaElement
    from fea_toolkit.opensees.preprocessor import Preprocessor

    nodes = {
        "off_i": Node("off_i", 1, 0.0, 0.0, 2.0),  # already-shortened I-end
        "J": Node("J", 2, 0.0, 0.0, 6.0),
        "S": Node("S", 3, 0.0, 0.0, 3.0),  # shell node on the elastic span
        "a": Node("a", 4, -1.0, 0.0, 2.0),
        "b": Node("b", 5, 1.0, 0.0, 2.0),
        "c": Node("c", 6, 1.0, 0.0, 6.0),
        "d": Node("d", 7, -1.0, 0.0, 6.0),
    }
    md = SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "BEAM": RectangularSection(
                name="BEAM",
                shape="Rectangular",
                material="M",
                depth=0.4,
                bf=0.3,
                A=0.12,
                I33=1.6e-3,
                I22=9.0e-4,
                J=2.0e-3,
            )
        },
        frame_elements={"1": FrameElement("1", 10, "off_i", "J")},
        area_elements={"S1": AreaElement("S1", 20, ["a", "b", "c", "d", "S"], thickness=0.2)},
        frame_assignments={"1": "BEAM"},
        area_assignments={"S1": "BEAM"},
        groups={},
        frame_auto_mesh={"1": {"AtJoints": True}},
        frame_end_offsets={"1": FrameEndOffset(end_i=2.0)},
    )
    pre = Preprocessor({"rigid_offset_method": "beam"})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        new_frames, _, _, _, _, _ = pre._split_frames_at_shell_subdiv(
            md, dict(md.frame_elements), dict(md.frame_assignments), [], {}
        )

    # The shell node at z=3 (inside the stale re-subtracted band) still splits
    # the frame — the already-shortened geometry is not reduced again.
    assert new_frames["1"].inactive is True
    child_j_nodes = {c.node_j for c in new_frames.values() if getattr(c, "parent_id", None) == "1"}
    assert "S" in child_j_nodes
    assert not any("rigid end zone" in str(w.message) for w in caught)


def test_shell_node_coincident_with_frame_end_is_tied_not_split():
    """A shell node on top of a frame end is tied via an equalDOF, not split.

    ``split_areas_at_frame_edges`` can create an ``*_af_*`` corner node exactly
    on top of an existing frame joint (the shell mesh rounds coordinates, so the
    pair is coincident only within a small epsilon).  Splitting the frame there
    produced a degenerate zero-length child, and the epsilon made it happen on
    one half of a symmetric model but not the mirror.  The pair is now recorded
    as a coincident tie and no zero-length child is emitted.
    """
    import math

    from fea_toolkit.opensees.preprocessor import Preprocessor

    nodes = {
        "I": Node("I", 1, 0.0, 0.0, 0.0),
        "J": Node("J", 2, 0.0, 0.0, 4.0),
        # Coincident with J to within the mesh rounding epsilon.
        "S": Node("S", 3, 0.0, 0.0, 4.000000000000001),
        "a": Node("a", 4, -1.0, 0.0, 0.0),
        "b": Node("b", 5, 1.0, 0.0, 0.0),
        "c": Node("c", 6, 1.0, 0.0, 4.0),
        "d": Node("d", 7, -1.0, 0.0, 4.0),
    }
    md = SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"M": Material(name="M", type="Steel", E_mod=200e6)},
        sections={
            "BEAM": RectangularSection(
                name="BEAM",
                shape="Rectangular",
                material="M",
                depth=0.4,
                bf=0.3,
                A=0.12,
                I33=1.6e-3,
                I22=9.0e-4,
                J=2.0e-3,
            )
        },
        frame_elements={"1": FrameElement("1", 10, "I", "J")},
        area_elements={"S1": AreaElement("S1", 20, ["a", "b", "c", "d", "S"], thickness=0.2)},
        frame_assignments={"1": "BEAM"},
        area_assignments={"S1": "BEAM"},
        groups={},
        frame_auto_mesh={"1": {"AtJoints": True}},
    )
    pre = Preprocessor({})
    new_frames, _, _, _, _, ties = pre._split_frames_at_shell_subdiv(
        md, dict(md.frame_elements), dict(md.frame_assignments), [], {}
    )

    # The coincident shell node is tied to the frame's J end, not split into a
    # zero-length child.
    assert ("J", "S") in ties or ("I", "S") in ties
    active = {eid: e for eid, e in new_frames.items() if not getattr(e, "inactive", False)}
    for eid, elem in active.items():
        ni = nodes[elem.node_i]
        nj = nodes[elem.node_j]
        assert math.dist((ni.x, ni.y, ni.z), (nj.x, nj.y, nj.z)) > 1e-9, (
            f"zero-length child {eid!r} was emitted for a coincident shell node"
        )


def test_span_load_redistribution_maps_full_span_to_children():
    """A full-span uniform load maps to ``[0, 1]`` on every split child."""
    ld = FrameDistributedLoad(
        pattern="DEAD",
        frame_id="1",
        direction="Gravity",
        load_type="Force",
        shape="Uniform",
        val_a=10.0,
        val_b=10.0,
        rdist_a=0.0,
        rdist_b=1.0,
        dist_a=0.0,
        dist_b=6.0,
    )
    children = _redistribute_span_load_to_children(
        ld, child_ids=["1-0", "1-1"], boundaries=[0.0, 0.5, 1.0], load_id="1:0"
    )
    assert [c.frame_id for c in children] == ["1-0", "1-1"]
    for c in children:
        assert (c.rdist_a, c.rdist_b) == (0.0, 1.0)
        assert (c.val_a, c.val_b) == (10.0, 10.0)


def test_span_load_redistribution_intersects_partial_span():
    """A partial-span load is intersected and normalised per child."""
    ld = FrameDistributedLoad(
        pattern="DEAD",
        frame_id="1",
        direction="Gravity",
        load_type="Force",
        shape="Uniform",
        val_a=10.0,
        val_b=10.0,
        rdist_a=0.25,
        rdist_b=0.75,
        dist_a=0.0,
        dist_b=6.0,
    )
    children = _redistribute_span_load_to_children(
        ld, child_ids=["1-0", "1-1"], boundaries=[0.0, 0.5, 1.0], load_id="1:0"
    )
    assert [c.frame_id for c in children] == ["1-0", "1-1"]
    # child 0 covers parent [0, 0.5] ∩ [0.25, 0.75] = [0.25, 0.5] -> local [0.5, 1]
    assert (children[0].rdist_a, children[0].rdist_b) == (0.5, 1.0)
    # child 1 covers parent [0.5, 1] ∩ [0.25, 0.75] = [0.5, 0.75] -> local [0, 0.5]
    assert (children[1].rdist_a, children[1].rdist_b) == (0.0, 0.5)


def test_span_load_redistribution_interpolates_non_uniform_intensities():
    """A non-uniform load's intensities are interpolated at child endpoints."""
    ld = FrameDistributedLoad(
        pattern="DEAD",
        frame_id="1",
        direction="Gravity",
        load_type="Force",
        shape="Linear",
        val_a=0.0,
        val_b=10.0,
        rdist_a=0.0,
        rdist_b=1.0,
        dist_a=0.0,
        dist_b=6.0,
    )
    children = _redistribute_span_load_to_children(
        ld, child_ids=["1-0", "1-1"], boundaries=[0.0, 0.5, 1.0], load_id="1:0"
    )
    # child 0: [0, 0.5] -> 0 -> 5 ; child 1: [0.5, 1] -> 5 -> 10
    assert (children[0].val_a, children[0].val_b) == (0.0, 5.0)
    assert (children[1].val_a, children[1].val_b) == (5.0, 10.0)
