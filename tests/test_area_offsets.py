"""End-to-end tests for area joint offsets (``AREA OVERWRITES - JOINT OFFSETS``).

Covers the full pipeline — Preprocessor → AnalysisBuilder — for the
uniform-offset case: offset nodes + rigid links, builder emission (stiff-beam
default and MPC opt-in), and a static solve.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.model.sap_data import (
    AreaElement,
    AreaUniformLoad,
    FrameElement,
    Material,
    Node,
    Restraint,
    SAPModelData,
    ShellSection,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import Preprocessor


def _offset_slab():
    """A 4×4 slab with a uniform -1.25 joint offset, its corners fully fixed."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 4.0, 0.0, 0.0),
        "3": Node("3", 3, 4.0, 4.0, 0.0),
        "4": Node("4", 4, 0.0, 4.0, 0.0),
    }
    area = AreaElement(area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"])
    area.joint_offsets = [-1.25, -1.25, -1.25, -1.25]
    area.offset_over = "Object"
    return SAPModelData(
        nodes=nodes,
        restraints={nid: Restraint([1, 1, 1, 1, 1, 1]) for nid in nodes},
        materials={
            "M": Material(
                name="M",
                type="Steel",
                E_mod=2.0e11,
                G_mod=7.7e10,
                nu=0.3,
                unit_weight=7.85e4,
                Fy=2.5e8,
            )
        },
        sections={"S": ShellSection(name="S", shape="Shell", material="M", thickness=0.25)},
        frame_elements={},
        area_elements={"A1": area},
        frame_assignments={},
        area_assignments={"A1": "S"},
        groups={},
        frame_auto_mesh={},
    )


class TestAreaOffsetBuilder:
    def test_beam_path_builds_and_runs_static(self):
        from openseespy.opensees import wipe

        mesh = Preprocessor({"create_shells": True}).run(_offset_slab())
        assert len(mesh.offset_rigid_links) == 4
        builder = AnalysisBuilder(mesh, {"rigid_offset_method": "beam"})
        try:
            builder.build_domain()
            # Four stiff-beam rigid links emitted; every node in the domain.
            assert len(builder._rigid_link_elems) == 4
            node_tags = set(ops.getNodeTags())
            assert all(nd.node_tag in node_tags for nd in mesh.nodes.values())
            ops.constraints("Transformation")
            ops.numberer("RCM")
            ops.system("BandGeneral")
            ops.test("NormDispIncr", 1e-8, 30)
            ops.algorithm("Newton")
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            assert ops.analyze(1) == 0
        finally:
            wipe()

    def test_mpc_path_builds(self):
        from openseespy.opensees import wipe

        mesh = Preprocessor({"create_shells": True}).run(_offset_slab())
        builder = AnalysisBuilder(mesh, {"rigid_offset_method": "mpc"})
        try:
            builder.build_domain()
            # MPC path records each rigid link (no elastic link elements).
            assert len(builder._rigid_link_elems) == 4
        finally:
            wipe()


def test_frame_tag_map_avoids_area_offset_link_tags():
    """Shell-split frame children never reuse a reserved offset-link tag."""
    import types

    from fea_toolkit.model.sap_data import FrameElement
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    # A parent split at a shell node: the parent is inactive and both children
    # carry the parent's elem_tag (resolved by ``_build_frame_tag_map``).
    frame_elements = {
        "P": FrameElement(elem_id="P", elem_tag=10, node_i="a", node_j="b", inactive=True),
        "P-0": FrameElement(elem_id="P-0", elem_tag=10, node_i="a", node_j="m", parent_id="P"),
        "P-1": FrameElement(elem_id="P-1", elem_tag=10, node_i="m", node_j="b", parent_id="P"),
    }
    offset_rigid_links = [("l1", "a", "a_off", 11), ("l2", "b", "b_off", 12)]
    fake = types.SimpleNamespace(
        mesh_model=types.SimpleNamespace(frame_elements=frame_elements),
        _offset_rigid_links=offset_rigid_links,
    )
    AnalysisBuilder._build_frame_tag_map(fake)
    link_tags = {t for *_unused, t in offset_rigid_links}
    frame_tags = set(fake.frame_tag_map.values())
    assert not (frame_tags & link_tags)
    # The two children get distinct tags (one inherits 10, the other is fresh).
    assert len(frame_tags) == 2


def test_to_frame_load_on_offset_area_transfers_to_perimeter_frames():
    """A UNIFORM TO FRAME pressure on an offset area reaches its perimeter frames."""
    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 4.0, 0.0, 0.0),
        "3": Node("3", 3, 4.0, 4.0, 0.0),
        "4": Node("4", 4, 0.0, 4.0, 0.0),
    }
    frames = {
        "f0": FrameElement("f0", 10, "1", "2"),
        "f1": FrameElement("f1", 11, "2", "3"),
        "f2": FrameElement("f2", 12, "3", "4"),
        "f3": FrameElement("f3", 13, "4", "1"),
    }
    area = AreaElement(area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"])
    area.joint_offsets = [-1.25, -1.25, -1.25, -1.25]
    area.offset_over = "Object"
    md = SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"M": Material(name="M", type="Steel", E_mod=2e11)},
        sections={"S": ShellSection(name="S", shape="Shell", material="M", thickness=0.25)},
        frame_elements=frames,
        area_elements={"A1": area},
        frame_assignments=dict.fromkeys(frames, "S"),
        area_assignments={"A1": "S"},
        groups={},
        frame_auto_mesh={},
        area_uniform_loads=[
            AreaUniformLoad(pattern="WIND", area_id="A1", direction="Z", value=1.0, to_frame=True)
        ],
    )
    mm = Preprocessor({"create_shells": True}).run(md)
    edge = [ld for ld in mm.edge_loads_from_areas if ld.pattern == "WIND"]
    assert edge, "the to_frame pressure must produce perimeter edge loads"
    # The full 4x4 panel load (16 x 1.0) is conserved across the four edges.
    assert sum(ld.val_a * ld.dist_b for ld in edge) == pytest.approx(16.0)


def test_reused_preprocessor_resets_area_offset_reverse_map():
    """A reused Preprocessor starts each run with a fresh offset reverse map."""
    preprocessor = Preprocessor({"create_shells": True})
    preprocessor.run(_offset_slab())
    assert preprocessor._area_offset_node_to_joint

    # Reuse the instance in no-shell mode, which skips _apply_area_offsets —
    # the run() reset must clear the reverse map the first run left behind.
    preprocessor.config["create_shells"] = False
    preprocessor.run(_offset_slab())
    assert preprocessor._area_offset_node_to_joint == {}
