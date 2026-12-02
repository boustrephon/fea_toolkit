"""End-to-end tests for area joint offsets (``AREA OVERWRITES - JOINT OFFSETS``).

Covers the full pipeline — Preprocessor → AnalysisBuilder — for the
uniform-offset case: offset nodes + rigid links, builder emission (stiff-beam
default and MPC opt-in), and a static solve.
"""

import openseespy.opensees as ops

from fea_toolkit.model.sap_data import (
    AreaElement,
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
