"""Tests for the model geometry helpers.

Covers local axes / vecxz, spatial grid and coordinate helpers, the
``split_elements_at_frames`` subdivision path, frame end-offset
application, and area-element meshing.
"""

import copy
from pathlib import Path

import numpy as np
import pytest

from fea_toolkit.model.geometry import (
    area_load_direction,
    area_local_axes,
    frame_end_offsets_global,
    get_local_axes,
    get_SAP_vecxz,
    global_to_local,
    local_to_global,
    trapezoidal_force_split,
)
from fea_toolkit.model.sap_data import (
    AreaElement,
    FrameElement,
    Node,
    SAPModelData,
    Section,
)

# ============================================================================
# Fixtures
# ============================================================================

FIXTURES_DIR = Path(__file__).parent / "fixtures"


# ============================================================================
# Dataclass construction tests
# ============================================================================


# ═══════════════════════════════════════════════════════════════════
# Geometry helpers
# ═══════════════════════════════════════════════════════════════════


class TestSectionLibrary:
    @pytest.fixture
    def db_path(self):
        p = FIXTURES_DIR.parent.parent / "data" / "section_dict.pkl"
        if not p.exists():
            pytest.skip(f"Section database not found: {p}")
        return p

    def test_load_database(self, db_path):
        from fea_toolkit.model.sections import SectionLibrary

        lib = SectionLibrary(db_path, target_units="m")
        assert len(lib.list_catalogues()) > 0

    def test_get_section_properties(self, db_path):
        from fea_toolkit.model.sections import SectionLibrary

        lib = SectionLibrary(db_path, target_units="m")
        catalogues = lib.list_catalogues()
        # Try to find a section from the first catalogue
        first_cat = catalogues[0]
        cat_data = lib._catalogues[first_cat]
        sections_dict = cat_data.get("SECTIONS", cat_data)
        if sections_dict:
            first_sec_name = next(iter(sections_dict))
            props = lib.get_section_properties(first_sec_name)
            assert props is not None
            assert "_catalogue" in props

    def test_enrich_section(self, db_path):
        from fea_toolkit.model.sections import SectionLibrary

        lib = SectionLibrary(db_path, target_units="m")
        # Create a basic section
        sec = Section(
            name="dummy",
            shape="I/Wide Flange",
            material="Steel",
            A=0.01,
            I33=1e-4,
            I22=5e-5,
            J=1e-6,
        )
        # Enrichment should not crash even if section is not in DB
        lib.enrich_section(sec)
        # Z33/Z22 may be None if not in DB
        assert hasattr(sec, "Z33")


def test_section_library_builtin_fallback_converts_m_to_mm(tmp_path):
    """The in-code AISC fallback (metre-based) converts to mm on enrichment."""
    from fea_toolkit.model.sections import SectionLibrary

    missing = tmp_path / "missing.pkl"
    assert not missing.exists()
    lib = SectionLibrary(missing, target_units="mm")
    sec = Section(
        name="W14X257",
        shape="I/Wide Flange",
        material="Steel",
        A=0.0,
        I33=0.0,
        I22=0.0,
        J=0.0,
    )
    lib.enrich_section(sec)
    # W14X257 depth/bf in the builtin table are 0.41656 m / 0.4064 m → mm.
    assert sec.depth == pytest.approx(416.56)
    assert sec.bf == pytest.approx(406.4)


def test_section_library_convert_value_mm_to_m(tmp_path):
    """Catalogue mm² shear areas (AS2/AS3) convert to m² when targeting metres."""
    from fea_toolkit.model.sections import SectionLibrary

    lib = SectionLibrary(tmp_path / "missing.pkl", target_units="m")
    # Shear areas are exponent-2 (length²) properties: mm² → m² is ÷(1000)².
    assert lib._convert_value(0.01036247, "mm", 2) == pytest.approx(0.01036247e-6)
    assert lib._convert_value(0.02020286, "mm", 2) == pytest.approx(0.02020286e-6)
    # A length (exponent 1) scales by ÷1000.
    assert lib._convert_value(337.9, "mm", 1) == pytest.approx(0.3379)
    # Same-unit conversions pass through unchanged.
    assert lib._convert_value(0.01036247, "m", 2) == pytest.approx(0.01036247)
    lib_mm = SectionLibrary(tmp_path / "missing.pkl", target_units="mm")
    assert lib_mm._convert_value(0.01036247, "mm", 2) == pytest.approx(0.01036247)


# ============================================================================
# Integration test: parser -> model data -> geometry
# ============================================================================


class TestParserModelIntegration:
    @pytest.fixture
    def parsed_model(self):
        """Parse the sample.s2k fixture and return SAPModelData."""
        s2k_file = FIXTURES_DIR / "sample.s2k"
        if not s2k_file.exists():
            pytest.skip(f"Sample file not found: {s2k_file}")
        from fea_toolkit.io.s2k_parser import SAP2000Parser

        parser = SAP2000Parser(s2k_file)
        parser.parse()
        return parser.get_model_data()

    def test_nodes_parsed(self, parsed_model):
        assert len(parsed_model.nodes) > 0
        # Verify first node
        n1 = parsed_model.nodes.get("1")
        if n1:
            assert n1.x == 0.0

    def test_frames_parsed(self, parsed_model):
        assert len(parsed_model.frame_elements) > 0

    def test_auto_mesh_parsed(self, parsed_model):
        assert len(parsed_model.frame_auto_mesh) > 0
        # Check AtJoints flag is set on some frames
        at_joints_count = sum(1 for v in parsed_model.frame_auto_mesh.values() if v.get("AtJoints"))
        assert at_joints_count > 0

    def test_units_parsed(self, parsed_model):
        units = parsed_model.units
        assert "L" in units
        assert units["L"] in ("m", "mm", "in", "ft", "cm")

    def test_sections_parsed(self, parsed_model):
        assert len(parsed_model.sections) >= 0

    def test_restraints_parsed(self, parsed_model):
        assert len(parsed_model.restraints) >= 0

    def test_split_elements(self, parsed_model):
        """Test that split_elements can run on parsed model data."""
        from fea_toolkit.model.geometry import split_elements

        result = split_elements(
            nodes=parsed_model.nodes,
            elements=parsed_model.frame_elements,
            assignments=parsed_model.frame_assignments,
            dist_loads=parsed_model.frame_dist_loads,
            auto_mesh=parsed_model.frame_auto_mesh,
            tol=1e-6,
            verbose=False,
        )
        new_elements, _new_assignments, _new_dist_loads = result
        assert len(new_elements) > 0
        # Parent elements should be marked inactive
        inactive = [e for e in new_elements.values() if e.inactive]
        assert len(inactive) > 0

    def test_split_elements_tracking(self, parsed_model):
        """Verify parent-child tracking after splitting."""
        from fea_toolkit.model.geometry import split_elements

        result = split_elements(
            nodes=parsed_model.nodes,
            elements=parsed_model.frame_elements,
            assignments=parsed_model.frame_assignments,
            dist_loads=parsed_model.frame_dist_loads,
            auto_mesh=parsed_model.frame_auto_mesh,
            tol=1e-6,
            verbose=False,
        )
        new_elements, _, _ = result
        # Check that parent elements have child_ids populated
        for eid, elem in new_elements.items():
            if elem.inactive:
                assert len(elem.child_ids) > 0, f"Inactive element {eid} should have children"


def test_split_elements_retains_authored_loads_with_parent_links():
    """A split frame keeps its authored load (inactive) + linked children."""
    from fea_toolkit.model.geometry import split_elements
    from fea_toolkit.model.sap_data import FrameDistributedLoad

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0, z=0.0),
    }
    elements = {"F1": FrameElement(elem_id="F1", elem_tag=1, node_i="1", node_j="2")}
    dist_loads = [
        FrameDistributedLoad(
            pattern="DEAD",
            frame_id="F1",
            direction="Gravity",
            load_type="Force",
            shape="Uniform",
            val_a=10.0,
            val_b=10.0,
            rdist_a=0.0,
            rdist_b=1.0,
            dist_a=0.0,
            dist_b=4.0,
        )
    ]
    new_elements, _assigns, new_loads = split_elements(
        nodes, elements, {"F1": "SEC"}, dist_loads, auto_mesh={"F1": {"AtJoints": True}}
    )
    authored = [ld for ld in new_loads if getattr(ld, "inactive", False)]
    children = [ld for ld in new_loads if not getattr(ld, "inactive", False)]
    assert len(authored) == 1
    assert authored[0].frame_id == "F1"
    assert authored[0].load_id
    assert len(children) == 2
    assert {c.frame_id for c in children} == {"F1-0", "F1-1"}
    assert all(c.parent_load_id == authored[0].load_id for c in children)
    assert "F1" in new_elements and new_elements["F1"].inactive


def test_split_elements_keeps_unassigned_children_as_empty_not_none():
    """A split child of a frame with no section assignment records ``""``.

    ``assignments.get(eid)`` without a default injected ``None`` into the
    child assignments, which later broke the section palette (``sorted``
    comparing ``None`` to ``str``).  The child must inherit the convention the
    rest of the pipeline uses for "no section": the empty string.
    """
    from fea_toolkit.model.geometry import split_elements

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0, z=0.0),
    }
    elements = {"F1": FrameElement(elem_id="F1", elem_tag=1, node_i="1", node_j="2")}
    _new_elements, new_assignments, _ = split_elements(
        nodes, elements, {}, [], auto_mesh={"F1": {"AtJoints": True}}
    )
    assert "F1-0" in new_assignments and "F1-1" in new_assignments
    assert new_assignments["F1-0"] == ""
    assert new_assignments["F1-1"] == ""
    assert None not in new_assignments.values()


def test_split_elements_splits_at_a_joint_slightly_off_the_axis():
    """A joint a fraction of a millimetre off the member axis still splits it.

    Regression for the ``1e-6`` cross-product tolerance: a joint 0.5 mm off a
    4 m member (S2K coordinate rounding) was silently dropped, leaving the
    member unsplit and the joint orphaned.  The perpendicular-distance
    tolerance (default ``1e-3``) must accept it.
    """
    from fea_toolkit.model.geometry import split_elements

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0005, z=0.0),  # 0.5 mm off
    }
    elements = {"F1": FrameElement(elem_id="F1", elem_tag=1, node_i="1", node_j="2")}
    new_elements, _assigns, _ = split_elements(
        nodes, elements, {"F1": "SEC"}, [], auto_mesh={"F1": {"AtJoints": True}}
    )
    assert new_elements["F1"].inactive
    assert set(new_elements["F1"].child_ids) == {"F1-0", "F1-1"}


def test_split_elements_keeps_two_joints_50_and_50_05_on_100_unit_member_distinct():
    """Two joints 0.05 apart on a 100-unit member are two distinct splits.

    Regression for the dimensionless dedup tolerance: the physical ``tol``
    (default ``1e-3``) must be divided by the member length before comparing
    parametric locations, so joints at t=0.5 and t=0.5005 stay two separate
    splits (3 children) rather than being merged (the old code compared them
    against the raw physical ``tol``, which is larger than ``0.05/100``).
    """
    from fea_toolkit.model.geometry import split_elements

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=100.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=50.0, y=0.0, z=0.0),
        "4": Node(node_id="4", node_tag=4, x=50.05, y=0.0, z=0.0),
    }
    elements = {"A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2")}
    auto_mesh = {"A": {"AtJoints": True, "AtFrames": False}}
    new_elems, _, _ = split_elements(
        nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
    )
    assert new_elems["A"].inactive
    assert len(new_elems["A"].child_ids) == 3, (
        f"Expected 3 children (two distinct splits), got {len(new_elems['A'].child_ids)}"
    )


def test_split_elements_omits_joint_inside_rigid_zone():
    """An interior joint inside a rigid end zone is not a split point."""
    from fea_toolkit.model.geometry import split_elements
    from fea_toolkit.model.sap_data import FrameEndOffset

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=10.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=1.0, y=0.0, z=0.0),  # inside I-end rigid zone
    }
    elements = {"F1": FrameElement(elem_id="F1", elem_tag=10, node_i="1", node_j="2")}
    offsets = {"F1": FrameEndOffset(end_i=2.0, end_j=2.0)}
    with pytest.warns(UserWarning, match="rigid end zone"):
        new_elems, _, _ = split_elements(
            nodes,
            elements,
            {"F1": "SEC"},
            [],
            {"F1": {"AtJoints": True}},
            frame_end_offsets=offsets,
        )
    # The joint at t=0.1 (inside end_i=2.0) was omitted → no split.
    assert not new_elems["F1"].inactive
    assert new_elems["F1"].child_ids == []


def test_split_elements_omits_intersection_inside_rigid_zone():
    """A frame intersection inside a rigid end zone is not a split point."""
    from fea_toolkit.model.geometry import split_elements
    from fea_toolkit.model.sap_data import FrameEndOffset

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=10.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=2.0, y=-5.0, z=0.0),
        "4": Node(node_id="4", node_tag=4, x=2.0, y=5.0, z=0.0),
    }
    elements = {
        "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
        "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
    }
    offsets = {"A": FrameEndOffset(end_i=3.0)}
    auto_mesh = {"A": {"AtFrames": True, "AtJoints": False}, "B": {"AtFrames": True}}
    with pytest.warns(UserWarning, match="rigid end zone"):
        new_elems, _, _ = split_elements(
            nodes, elements, {}, [], auto_mesh, frame_end_offsets=offsets
        )
    # A's intersection (t=0.2) lands inside A's rigid end zone → A not split.
    assert not new_elems["A"].inactive
    assert new_elems["A"].child_ids == []
    # B (no offsets) still splits at the shared intersection.
    assert new_elems["B"].inactive
    assert len(new_elems["B"].child_ids) == 2


def test_split_elements_warns_nonuniform_load_over_flexible_length():
    """A non-uniform load on an offset member warns when redistributed."""
    from fea_toolkit.model.geometry import split_elements
    from fea_toolkit.model.sap_data import FrameDistributedLoad, FrameEndOffset

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=6.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=3.0, y=0.0, z=0.0),
    }
    elements = {"F1": FrameElement(elem_id="F1", elem_tag=10, node_i="1", node_j="2")}
    dist_loads = [
        FrameDistributedLoad(
            pattern="DEAD",
            frame_id="F1",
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
    ]
    offsets = {"F1": FrameEndOffset(end_i=1.0)}
    with pytest.warns(UserWarning, match="non-uniform distributed load"):
        split_elements(
            nodes,
            elements,
            {"F1": "SEC"},
            dist_loads,
            {"F1": {"AtJoints": True}},
            frame_end_offsets=offsets,
        )


# ============================================================================
# Edge cases
# ============================================================================


class TestSplitElementsAtFrames:
    """Tests for the AtFrames frame-frame intersection splitting."""

    def test_at_frames_no_intersection_no_split(self):
        """Elements with AtFrames=True that don't intersect should not split."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=0, y=10, z=0),
            "4": Node(node_id="4", node_tag=4, x=10, y=10, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
        }
        auto_mesh = {"A": {"AtFrames": True}, "B": {"AtFrames": True}}
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        assert len(new_elems) == 2
        assert "A" in new_elems and "B" in new_elems
        assert not new_elems["A"].inactive
        assert not new_elems["B"].inactive

    def test_at_frames_crossing_split(self):
        """Two perpendicular frames crossing should split at intersection."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=5, y=-5, z=0),
            "4": Node(node_id="4", node_tag=4, x=5, y=5, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
        }
        auto_mesh = {"A": {"AtFrames": True}, "B": {"AtFrames": True}}
        # Pass nodes directly (not a copy) so we can check new nodes
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        # Both elements should be split → 2 children each + 2 inactive parents
        assert "A" in new_elems
        assert new_elems["A"].inactive
        assert len(new_elems["A"].child_ids) == 2
        assert "B" in new_elems
        assert new_elems["B"].inactive
        assert len(new_elems["B"].child_ids) == 2
        # Check a new node was created at (5, 0, 0) in the nodes dict
        split_node = None
        for nid, nd in nodes.items():
            if nid.startswith("split_n_"):
                split_node = nd
                break
        assert split_node is not None, "No split node created"
        assert abs(split_node.x - 5) < 1e-6
        assert abs(split_node.y - 0) < 1e-6
        assert abs(split_node.z - 0) < 1e-6
        assert split_node.node_tag == 5, f"Expected next tag 5, got {split_node.node_tag}"
        assert split_node.node_id == "split_n_1"

    def test_at_frames_skips_shared_joint(self):
        """Elements already sharing a joint should not be split."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=10, y=5, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="2", node_j="3"),
        }
        auto_mesh = {"A": {"AtFrames": True}, "B": {"AtFrames": True}}
        # Should not crash — they share node "2"
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        # Should not crash — they share node "2"
        assert len(new_elems) == 2
        assert not new_elems["A"].inactive
        assert not new_elems["B"].inactive

    def test_at_frames_3d_crossing(self):
        """Elements crossing at different elevations (3D) — no split."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=5, y=-5, z=5),
            "4": Node(node_id="4", node_tag=4, x=5, y=5, z=5),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
        }
        auto_mesh = {"A": {"AtFrames": True}, "B": {"AtFrames": True}}
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        # Non-coplanar → no intersection → no split
        assert not new_elems["A"].inactive
        assert not new_elems["B"].inactive

    def test_at_frames_no_joints_but_frames(self):
        """Element with AtFrames=True but AtJoints=False should still split."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=5, y=-5, z=0),
            "4": Node(node_id="4", node_tag=4, x=5, y=5, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
        }
        # Only AtFrames, no AtJoints
        auto_mesh = {
            "A": {"AtJoints": False, "AtFrames": True},
            "B": {"AtJoints": False, "AtFrames": True},
        }
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        assert new_elems["A"].inactive
        assert len(new_elems["A"].child_ids) == 2
        assert new_elems["B"].inactive
        assert len(new_elems["B"].child_ids) == 2
        # Verify split node got correct sequential tag (5 after 1..4)
        split_nid = next(nid for nid in nodes if nid.startswith("split_n_"))
        assert nodes[split_nid].node_tag == 5
        assert nodes[split_nid].node_id == "split_n_1"

    def test_at_frames_skips_existing_joint_when_no_atjoints(self):
        """An existing joint on an element should NOT split it when
        AtJoints=False, even if AtFrames is True and creates a split."""
        from fea_toolkit.model.geometry import split_elements

        # Elements A (0→10) and C (3→7) intersect at (3,0,0) — existing joint.
        # Element B crosses at (5,0,0) — AtFrames intersection.
        # With AtJoints=False, only the AtFrames intersection should split.
        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=3, y=0, z=0),
            "4": Node(node_id="4", node_tag=4, x=7, y=0, z=0),
            # Element B crosses at (5,0,0)
            "5": Node(node_id="5", node_tag=5, x=5, y=-5, z=0),
            "6": Node(node_id="6", node_tag=6, x=5, y=5, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="5", node_j="6"),
            "C": FrameElement(elem_id="C", elem_tag=12, node_i="3", node_j="4"),
        }
        auto_mesh = {
            "A": {"AtJoints": False, "AtFrames": True},
            "B": {"AtJoints": False, "AtFrames": True},
            "C": {"AtJoints": False, "AtFrames": False},
        }
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        # Element A should be split only at the AtFrames node (5,0,0),
        # NOT at the existing joint node 3 (3,0,0).
        # So it should have 2 children (split at t=0.5).
        assert new_elems["A"].inactive
        assert len(new_elems["A"].child_ids) == 2, (
            f"Expected 2 children, got {len(new_elems['A'].child_ids)}"
        )
        # The AtFrames node should get the next sequential tag (7 after 1..6)
        split_nid = next(nid for nid in nodes if nid.startswith("split_n_"))
        assert nodes[split_nid].node_tag == 7, f"Expected tag 7, got {nodes[split_nid].node_tag}"
        # Element C (no AtFrames, no AtJoints) should not be split
        assert not new_elems["C"].inactive
        # Only one new node should exist (the AtFrames intersection)
        at_frames_nodes = [nid for nid in nodes if nid.startswith("split_n_")]
        assert len(at_frames_nodes) == 1

    def test_at_frames_dedup_near_duplicate_t(self):
        """Two near-coincident intersections share one node via node-reuse.

        Elements B and C cross A at positions close enough (1e-8 m apart) that
        the coordinate-based node-reuse check — a physical distance compared
        against ``tol`` (default 1e-3), never a length-scaled distance — merges
        them into one shared ``split_n_`` node.  This exercises the
        coordinate-based node reuse path.
        """
        from fea_toolkit.model.geometry import split_elements

        # Element A: horizontal beam from (0,0,0) to (10,0,0)
        # Two other elements cross it at nearly the same point:
        #   Element B: crosses at (5,0,0) exactly
        #   Element C: crosses at (5.00000001, 0, 0) — 10 nm off
        # Distance from (5,0,0) to (5.00000001,0,0) = 1e-8 ≤ tol (default 1e-3),
        # so split_n_1 is reused by the physical-distance node-reuse check.
        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=5, y=-5, z=0),
            "4": Node(node_id="4", node_tag=4, x=5, y=5, z=0),
            "5": Node(node_id="5", node_tag=5, x=5.00000001, y=-5, z=0),
            "6": Node(node_id="6", node_tag=6, x=5.00000001, y=5, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
            "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
            "C": FrameElement(elem_id="C", elem_tag=12, node_i="5", node_j="6"),
        }
        auto_mesh = {
            "A": {"AtJoints": False, "AtFrames": True},
            "B": {"AtJoints": False, "AtFrames": True},
            "C": {"AtJoints": False, "AtFrames": True},
        }
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result
        # Element A should have 2 children (split once, not twice)
        assert new_elems["A"].inactive
        assert len(new_elems["A"].child_ids) == 2, (
            f"Expected 2 children (dedup), got {len(new_elems['A'].child_ids)}"
        )

        # Exactly one split node should exist (B and C share it)
        split_nodes = [nid for nid in nodes if nid.startswith("split_n_")]
        assert len(split_nodes) == 1, (
            f"Expected 1 split node, got {len(split_nodes)}: {split_nodes}"
        )

        # A's breakpoint metadata should also reflect the dedup: only one
        # t-location kept (0.5), not both near-identical s entries
        assert len(new_elems["A"].t_locations) == 1, (
            f"Expected 1 t-location (deduped), got {new_elems['A'].t_locations}"
        )

        # B and C's children should both reference that same shared node
        shared_nid = split_nodes[0]
        b_children = [c for cid in new_elems["B"].child_ids for c in [new_elems.get(cid)] if c]
        c_children = [c for cid in new_elems["C"].child_ids for c in [new_elems.get(cid)] if c]
        b_refs = {c.node_i for c in b_children} | {c.node_j for c in b_children}
        c_refs = {c.node_i for c in c_children} | {c.node_j for c in c_children}
        assert shared_nid in b_refs, f"Element B children don't reference {shared_nid}"
        assert shared_nid in c_refs, f"Element C children don't reference {shared_nid}"

    def test_at_frames_t_dedup_direct(self):
        """Integration test: t-based dedup via split_elements().

        Two existing model nodes at nearly the same parametric location on
        element A (AtJoints=True) produce intermediate (nid, t) pairs whose
        ``|t₁ - t₂|`` is within the dimensionless t-dedup threshold
        (``tol / length``).  The main loop's t-dedup drops the second node,
        leaving a single split → 2 children instead of 3.

        AtFrames-only splits cannot trigger this path because the coordinate-
        based node-reuse check (physical ``tol``) always catches near-coincident
        intersection points first in the AtFrames double-loop.  AtJoints nodes
        bypass that check and feed directly into the intermediate list.
        """
        from fea_toolkit.model.geometry import split_elements

        # Element A: horizontal beam from (0,0,0) to (10,0,0)
        # Node 3 lies on A at (5,0,0)          → t = 0.5
        # Node 5 lies on A at (5.000006,0,0)   → t = 0.5000006
        # |t₃ − t₅| = 6e-7 < tol (1e-6) → t-dedup merges them
        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=10, y=0, z=0),
            "3": Node(node_id="3", node_tag=3, x=5, y=0, z=0),
            "5": Node(node_id="5", node_tag=5, x=5.000006, y=0, z=0),
        }
        elements = {
            "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
        }
        auto_mesh = {"A": {"AtJoints": True, "AtFrames": False}}
        result = split_elements(
            nodes=nodes, elements=elements, assignments={}, dist_loads=[], auto_mesh=auto_mesh
        )
        new_elems, _, _ = result

        # Element A should have 2 children (one split, the second
        # candidate was deduped away)
        assert new_elems["A"].inactive
        assert len(new_elems["A"].child_ids) == 2, (
            f"Expected 2 children (t-dedup), got {len(new_elems['A'].child_ids)}"
        )

        # The intermediate children reference existing node IDs (no
        # split_n_ nodes are created for AtJoints).  Verify that node 5
        # was deduped away: children span (1→3) and (3→2).
        children = [new_elems[cid] for cid in new_elems["A"].child_ids]
        node_pairs = {(c.node_i, c.node_j) for c in children}
        assert ("1", "3") in node_pairs, f"Expected child 1→3, got {node_pairs}"
        assert ("3", "2") in node_pairs, f"Expected child 3→2, got {node_pairs}"
        child_endpoints = {nid for pair in node_pairs for nid in pair}
        assert "5" not in child_endpoints, "Node 5 should have been deduped"

        # Distinct t values → all kept (sanity: no accidental dedup)
        # Node 6 at (3,0,0) → t=0.3, Node 7 at (7,0,0) → t=0.7
        nodes2 = {
            "1": Node("1", 1, 0, 0, 0),
            "2": Node("2", 2, 10, 0, 0),
            "6": Node("6", 6, 3, 0, 0),
            "7": Node("7", 7, 7, 0, 0),
        }
        elements2 = {"B": FrameElement("B", 20, "1", "2")}
        auto_mesh2 = {"B": {"AtJoints": True, "AtFrames": False}}
        result2 = split_elements(
            nodes=nodes2, elements=elements2, assignments={}, dist_loads=[], auto_mesh=auto_mesh2
        )
        new_elems2, _, _ = result2
        assert new_elems2["B"].inactive
        assert len(new_elems2["B"].child_ids) == 3, (
            f"Expected 3 children (2 splits, no dedup), got {len(new_elems2['B'].child_ids)}"
        )


class TestEdgeCases:
    def test_empty_model(self):
        """SAPModelData with no data should not crash."""
        model = SAPModelData(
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
        assert len(model.nodes) == 0
        assert len(model.frame_elements) == 0

    def test_zero_length_element_skipped(self):
        """A zero-length element should be handled gracefully."""
        from fea_toolkit.model.geometry import split_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=0),
        }
        elements = {
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2"),
        }
        assignments = {"1": "Sec1"}
        auto_mesh = {"1": {"AtJoints": True}}
        result = split_elements(
            nodes=nodes,
            elements=elements,
            assignments=assignments,
            dist_loads=[],
            auto_mesh=auto_mesh,
            verbose=False,
        )
        new_elements, new_assignments, _ = result
        # Zero-length element should be kept as-is, not split
        assert "1" in new_elements
        assert new_assignments.get("1") == "Sec1"

    def test_trapezoidal_split_no_intermediate(self):
        """trapezoidal_force_split with empty t_values returns one segment."""
        f_data = ((0.0, 5.0), (1.0, 10.0))
        result = trapezoidal_force_split(f_data, [])
        assert len(result) == 1

    def test_get_SAP_vecxz_with_list_input(self):
        """Should accept plain Python lists as input."""
        vecxz = get_SAP_vecxz([5.0, 0.0, 0.0])
        assert np.allclose(vecxz, [0.0, -1.0, 0.0], atol=1e-6)


class TestLocalGlobalTransforms:
    """local↔global rotation helpers and the ``-jntOffset`` vector builder."""

    def test_axes_map_basis_vectors(self):
        # Member along +X: vx=+X, vy=+Z, vz=-Y (CSI default frame axes).
        axes = get_local_axes(np.array([5.0, 0.0, 0.0]), 0.0)
        vx, vy, vz = axes
        assert np.allclose(local_to_global(axes, [1.0, 0.0, 0.0]), vx)
        assert np.allclose(local_to_global(axes, [0.0, 1.0, 0.0]), vy)
        assert np.allclose(local_to_global(axes, [0.0, 0.0, 1.0]), vz)

    def test_round_trip_non_axis_aligned(self):
        axis = np.array([3.0, 4.0, 2.0])
        axes = get_local_axes(axis, 0.0)
        for v in ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.5, -0.25, 1.5]):
            back = global_to_local(axes, local_to_global(axes, v))
            assert np.allclose(back, v, atol=1e-12)

    def test_global_to_local_inverts_local_to_global(self):
        axes = get_local_axes(np.array([1.0, 2.0, 3.0]), 30.0)
        g = np.array([1.5, -2.0, 0.5])
        assert np.allclose(local_to_global(axes, global_to_local(axes, g)), g, atol=1e-12)

    def test_frame_end_offsets_axis_aligned(self):
        # Member along +X with longitudinal + lateral offsets at both ends.
        # vx=+X, vy=+Z, vz=-Y.
        off_i, off_j = frame_end_offsets_global(
            [5.0, 0.0, 0.0],
            angle=0.0,
            end_i=0.5,
            end_j=0.3,
            off_y_i=0.2,  # local 2 = +Z
            off_z_i=0.1,  # local 3 = -Y
            off_y_j=0.4,
            off_z_j=-0.2,
        )
        assert np.allclose(off_i, [0.5, -0.1, 0.2])
        assert np.allclose(off_j, [-0.3, 0.2, 0.4])

    def test_frame_end_offsets_zero(self):
        off_i, off_j = frame_end_offsets_global([1.0, 0.0, 0.0])
        assert np.allclose(off_i, [0.0, 0.0, 0.0])
        assert np.allclose(off_j, [0.0, 0.0, 0.0])


# ============================================================================
# Frame end offsets + area meshing
# ============================================================================


class TestApplyFrameEndOffsets:
    """Tests for geometry.apply_frame_end_offsets()."""

    def _make_elements(self):
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 6.0, 0.0, 0.0),
        }
        elements = {
            "1": FrameElement("1", 10, "1", "2"),
        }
        assignments = {"1": "Col600"}
        return elements, assignments, nodes

    def test_no_offsets_does_nothing(self):
        """Zero offsets → areas, nodes, assignments unchanged."""
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        elems, assign, nodes = self._make_elements()
        orig_elems = copy.deepcopy(elems)
        orig_assign = copy.deepcopy(assign)
        orig_nodes = copy.deepcopy(nodes)
        offsets = {"1": FrameEndOffset(0.0, 0.0)}
        elems, assign, nodes, ntag, links = apply_frame_end_offsets(elems, assign, nodes, offsets)
        assert len(links) == 0
        assert ntag == 1, "next_tag should not advance"
        assert elems == orig_elems, "elements dict mutated"
        assert assign == orig_assign, "assignments dict mutated"
        assert nodes == orig_nodes, "nodes dict mutated"
        assert elems["1"].node_i == "1"
        assert elems["1"].node_j == "2"

    def test_i_end_offset_creates_rigid_link(self):
        """Offset at I-end creates one rigid link and shortens element."""
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        elems, assign, nodes = self._make_elements()
        offsets = {"1": FrameEndOffset(0.3, 0.0)}
        elems, assign, nodes, _ntag, links = apply_frame_end_offsets(elems, assign, nodes, offsets)
        assert len(links) == 1
        assert "1_off_i" in nodes
        # I-end offset → element rewired to offset node
        assert elems["1"].node_i == "1_off_i"
        assert links[0][1] == "1"
        assert links[0][2] == "1_off_i"
        # J-end has no offset → keeps original node
        assert elems["1"].node_j == "2"
        # No duplicate node at J-end
        j_off_ids = [nid for nid in nodes if "_off_j" in nid]
        assert len(j_off_ids) == 0

    def test_both_ends_offset(self):
        """Both-end offsets create two rigid links."""
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        elems, assign, nodes = self._make_elements()
        offsets = {"1": FrameEndOffset(0.2, 0.4)}
        elems, assign, nodes, _ntag, links = apply_frame_end_offsets(elems, assign, nodes, offsets)
        assert len(links) == 2
        assert "1_off_i" in nodes
        assert "1_off_j" in nodes

    def test_offset_clamped_to_half_length(self):
        """Excessive offset is clamped so the elastic portion doesn't vanish."""
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        elems, assign, nodes = self._make_elements()
        offsets = {"1": FrameEndOffset(5.0, 5.0)}
        elems, assign, nodes, _ntag, links = apply_frame_end_offsets(elems, assign, nodes, offsets)
        assert len(links) == 2
        ni = nodes[elems["1"].node_i]
        nj = nodes[elems["1"].node_j]
        remaining = np.linalg.norm(np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z]))
        # 6 m element – each end clamped to 6 × 0.45 = 2.7 m → 0.6 m left
        assert remaining == pytest.approx(0.6)

    def test_split_leaf_offset_clamps_to_root_length(self):
        """A validated offset on a split leaf is not reduced to the leaf cap.

        The offset was authored against the 6 m root member.  Its first leaf
        is only 3 m, so a leaf-length clamp (0.45 x 3 = 1.35) would reduce
        ``end_i=2``; clamping against the root parent (6 m -> 2.7 cap) keeps
        the full 2 m offset.
        """
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 3.0, 0.0, 0.0),
            "3": Node("3", 3, 6.0, 0.0, 0.0),
        }
        parent = FrameElement("1", 1, "1", "3", inactive=True, child_ids=["1-0", "1-1"])
        leaf_i = FrameElement("1-0", 2, "1", "2", parent_id="1")
        leaf_j = FrameElement("1-1", 3, "2", "3", parent_id="1")
        elements = {"1": parent, "1-0": leaf_i, "1-1": leaf_j}
        offsets = {"1-0": FrameEndOffset(end_i=2.0)}
        elems, _, nodes, _, links = apply_frame_end_offsets(elements, {}, nodes, offsets)
        assert len(links) == 1
        assert elems["1-0"].node_i == "1-0_off_i"
        # The offset node sits 2 m from the I-end, not the leaf cap 1.35 m.
        assert nodes["1-0_off_i"].x == pytest.approx(2.0)

    def test_split_leaf_offset_cannot_collapse_short_leaf(self):
        """A short split leaf's elastic portion survives a root-sized offset.

        A partial-span load boundary can produce a first leaf shorter than the
        root's ``0.45`` clamp (here 1.5 m from a 4 m parent).  Clamping
        ``end_i=2`` against the root (4 m -> 1.8 cap) would consume the whole
        leaf; the guard must instead scale it down so the leaf stays nonzero.
        """
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 1.5, 0.0, 0.0),
            "3": Node("3", 3, 4.0, 0.0, 0.0),
        }
        parent = FrameElement("1", 1, "1", "3", inactive=True, child_ids=["1-0", "1-1"])
        leaf_i = FrameElement("1-0", 2, "1", "2", parent_id="1")
        leaf_j = FrameElement("1-1", 3, "2", "3", parent_id="1")
        elements = {"1": parent, "1-0": leaf_i, "1-1": leaf_j}
        offsets = {"1-0": FrameEndOffset(end_i=2.0)}
        elems, _, nodes, _, links = apply_frame_end_offsets(elements, {}, nodes, offsets)
        assert len(links) == 1
        assert elems["1-0"].node_i == "1-0_off_i"
        # The offset node is pulled back inside the 1.5 m leaf, leaving a
        # positive elastic portion (1.5 - 1.35 = 0.15 m) instead of a
        # collapsed/negative span.
        assert nodes["1-0_off_i"].x == pytest.approx(1.35)
        assert nodes["2"].x - nodes["1-0_off_i"].x > 0.0

    def test_missing_element_skipped(self):
        """Offset for a non-existent element is silently skipped."""
        from fea_toolkit.model.geometry import apply_frame_end_offsets
        from fea_toolkit.model.sap_data import FrameEndOffset

        elems, assign, nodes = self._make_elements()
        offsets = {"99": FrameEndOffset(0.3, 0.0)}
        elems, assign, nodes, _ntag, links = apply_frame_end_offsets(elems, assign, nodes, offsets)
        assert len(links) == 0


class TestMeshAreaElements:
    """Tests for geometry.mesh_area_elements()."""

    def _make_quad_model(self):
        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 12.0, 0.0, 0.0),
            "3": Node("3", 3, 12.0, 8.0, 0.0),
            "4": Node("4", 4, 0.0, 8.0, 0.0),
        }
        areas = {
            "1": AreaElement("1", 10, ["1", "2", "3", "4"]),
        }
        assignments = {"1": "Slab200"}
        return areas, assignments, nodes

    def test_no_mesh_no_change(self):
        """No mesh settings → areas, nodes, assignments are unchanged."""
        from fea_toolkit.model.geometry import mesh_area_elements

        areas, assign, nodes = self._make_quad_model()
        orig_areas = copy.deepcopy(areas)
        orig_nodes = copy.deepcopy(nodes)
        orig_assign = copy.deepcopy(assign)
        areas, assign, nodes, ntag = mesh_area_elements(areas, assign, nodes, {})
        assert areas == orig_areas, "areas dict mutated"
        assert nodes == orig_nodes, "nodes dict mutated"
        assert assign == orig_assign, "assignments dict mutated"
        assert ntag == 1, "next_tag should remain default 1"

    def test_mesh_creates_sub_areas(self):
        """2x2 subdivision produces 4 sub-quads and 1 interior node."""
        from fea_toolkit.model.geometry import mesh_area_elements
        from fea_toolkit.model.sap_data import AreaMesh

        areas, assign, nodes = self._make_quad_model()
        mesh = {"1": AreaMesh(auto_mesh=True, max_size=6.0)}
        areas, assign, nodes, _ntag = mesh_area_elements(areas, assign, nodes, mesh, next_tag=100)
        sub_ids = [aid for aid in areas if aid != "1"]
        assert len(sub_ids) == 4  # ceil(12/6)=2 × ceil(8/6)=2 = 4
        assert areas["1"].inactive is True
        assert "1_mesh_1_1" in nodes  # fully interior node

    def test_mesh_preserves_section_assignment(self):
        """Sub-areas inherit the section from the parent."""
        from fea_toolkit.model.geometry import mesh_area_elements
        from fea_toolkit.model.sap_data import AreaMesh

        areas, assign, nodes = self._make_quad_model()
        mesh = {"1": AreaMesh(auto_mesh=True, max_size=6.0)}
        areas, assign, nodes, _ntag = mesh_area_elements(areas, assign, nodes, mesh, next_tag=100)
        for aid in areas:
            if aid != "1":
                assert assign.get(aid) == "Slab200"

    def test_no_subdivision_if_max_size_too_large(self):
        """max_size > element dimension → areas, nodes, assignments unchanged."""
        from fea_toolkit.model.geometry import mesh_area_elements
        from fea_toolkit.model.sap_data import AreaMesh

        areas, assign, nodes = self._make_quad_model()
        orig_areas = copy.deepcopy(areas)
        orig_nodes = copy.deepcopy(nodes)
        orig_assign = copy.deepcopy(assign)
        mesh = {"1": AreaMesh(auto_mesh=True, max_size=100.0)}
        areas, assign, nodes, _ntag = mesh_area_elements(areas, assign, nodes, mesh, next_tag=100)
        assert areas == orig_areas, "areas dict mutated"
        assert nodes == orig_nodes, "nodes dict mutated"
        assert assign == orig_assign, "assignments dict mutated"

    def test_mesh_auto_mesh_false_skipped(self):
        """auto_mesh=False → areas, nodes, assignments unchanged."""
        from fea_toolkit.model.geometry import mesh_area_elements
        from fea_toolkit.model.sap_data import AreaMesh

        areas, assign, nodes = self._make_quad_model()
        orig_areas = copy.deepcopy(areas)
        orig_nodes = copy.deepcopy(nodes)
        orig_assign = copy.deepcopy(assign)
        mesh = {"1": AreaMesh(auto_mesh=False, max_size=1.0)}
        areas, assign, nodes, _ntag = mesh_area_elements(areas, assign, nodes, mesh, next_tag=100)
        assert areas == orig_areas, "areas dict mutated"
        assert nodes == orig_nodes, "nodes dict mutated"
        assert assign == orig_assign, "assignments dict mutated"

    def test_interior_wall_node_off_plane_reused(self):
        """Interior wall nodes slightly off the slab plane are reused, not duplicated.

        The seed-detection plane tolerance is ~1e-3
        (``max(max_size*0.001, 0.001)``), so wall bottom nodes at
        z=5e-4 are detected as interior seeds.  Their on-plane grid
        projection is ~5e-4 away — far beyond a 1e-6 rounded-coordinate
        key — so the mesh must reuse the seed node id explicitly for
        the wall and slab sub-areas to share nodes.
        """
        from fea_toolkit.model.geometry import mesh_area_elements
        from fea_toolkit.model.sap_data import AreaMesh

        nodes = {
            "1": Node("1", 1, 0.0, 0.0, 0.0),
            "2": Node("2", 2, 4.0, 0.0, 0.0),
            "3": Node("3", 3, 4.0, 4.0, 0.0),
            "4": Node("4", 4, 0.0, 4.0, 0.0),
            # Wall bottom nodes slightly ABOVE the slab plane (z=5e-4).
            "5": Node("5", 5, 1.0, 1.0, 5e-4),
            "6": Node("6", 6, 3.0, 3.0, 5e-4),
            "7": Node("7", 7, 1.0, 1.0, 3.0),
            "8": Node("8", 8, 3.0, 3.0, 3.0),
        }
        areas = {
            "Slab": AreaElement("Slab", 10, ["1", "2", "3", "4"]),
            "Wall": AreaElement("Wall", 20, ["5", "6", "8", "7"]),
        }
        assigns = {"Slab": "Slab200", "Wall": "Wall300"}
        mesh = {"Slab": AreaMesh(auto_mesh=True, max_size=1.0)}

        areas, assigns, nodes, _ntag = mesh_area_elements(areas, assigns, nodes, mesh)

        wall_ids = set(areas["Wall"].node_ids)
        slab_sub_ids = [
            aid for aid, ae in areas.items() if getattr(ae, "parent_id", None) == "Slab"
        ]
        assert slab_sub_ids, "slab was not subdivided"
        shared = [aid for aid in slab_sub_ids if set(areas[aid].node_ids) & wall_ids]
        assert shared, (
            "No slab sub-area shares the off-plane wall nodes — they were "
            "duplicated instead of reused"
        )
        used_ids = {nid for aid in slab_sub_ids for nid in areas[aid].node_ids}
        assert "5" in used_ids and "6" in used_ids, (
            "wall bottom nodes were not reused; mesh-created projection "
            f"nodes: {sorted(nid for nid in nodes if nid.startswith('Slab_mesh'))}"
        )


# ============================================================================
# Element subdivision (brace meshing)
# ============================================================================


class TestSubdivideElements:
    """Tests for :func:`fea_toolkit.model.geometry.subdivide_elements`."""

    def test_subdivide_creates_sub_elements(self):
        """4 segments → 4 child elements, parent inactive in the output dict."""
        from fea_toolkit.model.geometry import subdivide_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=10),
        }
        elem = FrameElement(elem_id="B1", elem_tag=10, node_i="1", node_j="2")
        elements = {"B1": elem}
        assignments = {"B1": "UB300"}
        result_elems, result_assign, _result_nodes, _, _ = subdivide_elements(
            elements,
            assignments,
            nodes,
            n_segments=4,
            brace_ids={"B1"},
            next_tag=100,
        )
        # The parent is marked inactive in the *output*.  The helper is
        # copy-on-write, so the caller's own object is left untouched.
        assert result_elems["B1"].inactive is True, "Parent should be inactive in the output"
        assert elem.inactive is False, "the caller's element must not be mutated"
        assert elem.child_ids == []
        assert len(result_elems["B1"].child_ids) == 4
        assert len(result_elems) == 5  # 1 original + 4 subs
        sub_ids = [eid for eid in result_elems if eid.startswith("B1_sub")]
        assert len(sub_ids) == 4
        for sid in sub_ids:
            assert sid in result_assign
            assert result_assign[sid] == "UB300"

    def test_subdivide_creates_internal_nodes(self):
        """4 segments → 3 new internal nodes."""
        from fea_toolkit.model.geometry import subdivide_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=10),
        }
        elem = FrameElement(elem_id="B1", elem_tag=10, node_i="1", node_j="2")
        elements = {"B1": elem}
        assignments = {"B1": "UB300"}
        _, _, result_nodes, _, _ = subdivide_elements(
            elements,
            assignments,
            nodes,
            n_segments=4,
            brace_ids={"B1"},
            next_tag=100,
        )
        new_nodes = [nid for nid in result_nodes if nid.startswith("B1_sub")]
        assert len(new_nodes) == 3  # 4 segments → 3 internal nodes

    def test_imperfection_offsets_mid_node(self):
        """Mid-node of subdivided brace has lateral offset ≈ L/500."""
        from fea_toolkit.model.geometry import subdivide_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=10),
        }
        elem = FrameElement(elem_id="B1", elem_tag=10, node_i="1", node_j="2")
        elements = {"B1": elem}
        _, _, result_nodes, _, _ = subdivide_elements(
            elements,
            assignments={"B1": "UB300"},
            nodes=nodes,
            n_segments=4,
            imperfection_ratio=1 / 500,
            brace_ids={"B1"},
            next_tag=100,
        )
        # The middle internal node (at z≈5) should have an x-offset
        mid_nodes = [
            n
            for nid, n in result_nodes.items()
            if nid.startswith("B1_sub") and abs(n.z - 5.0) < 0.5
        ]
        assert len(mid_nodes) > 0, "No midpoint node found — subdivision may have failed"
        # Imperfection is perpendicular to the brace axis. For a vertical brace
        # (0,0,0)→(0,0,10) the perpendicular direction is Y.
        offset = abs(mid_nodes[0].y)
        assert offset > 0.001, f"Expected imperfection offset, got {offset}"

    def test_end_offset_creates_rigid_links(self):
        """end_offset > 0 creates offset nodes and rigid link entries."""
        from fea_toolkit.model.geometry import subdivide_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=10),
        }
        elem = FrameElement(elem_id="B1", elem_tag=10, node_i="1", node_j="2")
        elements = {"B1": elem}
        _, _, result_nodes, _, rigid_links = subdivide_elements(
            elements,
            assignments={"B1": "UB300"},
            nodes=nodes,
            n_segments=4,
            brace_ids={"B1"},
            end_offset=0.5,
            next_tag=100,
        )
        # Should have two rigid links (I-end and J-end)
        assert len(rigid_links) == 2
        link_i, link_j = rigid_links
        assert link_i[1] == "1"  # I-end: original node
        assert link_j[2] == "2"  # J-end: original node
        # Should have two offset nodes
        offset_ids = [nid for nid in result_nodes if "_offset_" in nid]
        assert len(offset_ids) == 2
        # Sub-elements should connect to offset nodes, not original nodes
        sub_ids = [eid for eid in elements if "_sub_" in eid]
        first_sub = elements[sub_ids[0]]
        last_sub = elements[sub_ids[-1]]
        assert first_sub.node_i in offset_ids
        assert last_sub.node_j in offset_ids

    def test_end_offset_clamped_to_half_length(self):
        """end_offset larger than half length is clamped."""
        from fea_toolkit.model.geometry import subdivide_elements

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
            "2": Node(node_id="2", node_tag=2, x=0, y=0, z=5),
        }
        elem = FrameElement(elem_id="B1", elem_tag=10, node_i="1", node_j="2")
        elements = {"B1": elem}
        _, _, result_nodes, _, _rigid_links = subdivide_elements(
            elements,
            assignments={"B1": "UB300"},
            nodes=nodes,
            n_segments=2,
            brace_ids={"B1"},
            end_offset=3.0,
            next_tag=100,
        )
        # Brace should still have at least some length (clamped to 45%)
        offset_ids = [nid for nid in result_nodes if "_offset_" in nid]
        if offset_ids:
            # Check offset nodes are within bounds
            for nid in offset_ids:
                n = result_nodes[nid]
                assert 0.0 <= n.z <= 5.0


def test_area_local_axes_and_direction_resolution():
    """Area local axes follow the CSI convention, incl. the vertical-face fallback."""
    # Horizontal quad in the X-Y plane (CCW → normal +Z): l1=+X, l2=+Y, l3=+Z.
    horizontal = [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 4.0, 0.0), (0.0, 4.0, 0.0)]
    l1, l2, l3 = area_local_axes(horizontal)
    assert np.allclose(l1, [1.0, 0.0, 0.0])
    assert np.allclose(l2, [0.0, 1.0, 0.0])
    assert np.allclose(l3, [0.0, 0.0, 1.0])

    # Vertical face in the Y-Z plane (normal +X): global X is normal to the
    # face, so l1 falls back to the projection of global +Y.
    vertical = [(0.0, 0.0, 0.0), (0.0, 4.0, 0.0), (0.0, 4.0, 3.0), (0.0, 0.0, 3.0)]
    l1, l2, l3 = area_local_axes(vertical)
    assert np.allclose(l1, [0.0, 1.0, 0.0])
    assert np.allclose(l2, [0.0, 0.0, 1.0])
    assert np.allclose(l3, [1.0, 0.0, 0.0])

    # Inclined ramp: local 1 is horizontal (+X), local 2 follows the vertical
    # reference (its +Z component is positive), local 3 is the face normal.
    inclined = [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 1.0, 1.0), (0.0, 1.0, 1.0)]
    l1, l2, l3 = area_local_axes(inclined)
    assert abs(l1[2]) < 1e-12  # local 1 horizontal
    assert l1[0] > 0.999
    assert l2[2] > 0.0  # local 2 points "up" along the vertical reference
    assert np.allclose(l3, [0.0, -0.70710678, 0.70710678], atol=1e-6)

    # Reversed (downward-facing) horizontal face: local 2 stays +Y, local 3 = -Z.
    reversed_face = [(0.0, 0.0, 0.0), (0.0, 4.0, 0.0), (4.0, 4.0, 0.0), (4.0, 0.0, 0.0)]
    l1, l2, l3 = area_local_axes(reversed_face)
    assert np.allclose(l2, [0.0, 1.0, 0.0])
    assert np.allclose(l3, [0.0, 0.0, -1.0])

    # Direction resolution maps the local-axis spellings to those vectors.
    assert np.allclose(area_load_direction("Local3", horizontal), [0.0, 0.0, 1.0])
    assert np.allclose(area_load_direction("Local1", horizontal), [1.0, 0.0, 0.0])
    assert np.allclose(area_load_direction("2", horizontal), [0.0, 1.0, 0.0])
    assert np.allclose(area_load_direction("-Local3", horizontal), [0.0, 0.0, -1.0])
    assert np.allclose(area_load_direction("Gravity", horizontal), [0.0, 0.0, -1.0])
    assert area_load_direction("Bogus", horizontal) is None
    assert area_load_direction("Local3", [(0.0, 0.0, 0.0)]) is None
