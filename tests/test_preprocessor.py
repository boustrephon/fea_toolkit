"""Copy-on-write contract for the Preprocessor's model handling.

:meth:`~fea_toolkit.opensees.preprocessor.Preprocessor.run` must leave the
caller's :class:`~fea_toolkit.model.sap_data.SAPModelData` untouched, and
must achieve that *without duplicating* the model: it shares the nodes and
elements it does not change, and ``dataclasses.replace``-s the objects it
does change.

The tests here pin that contract.  It replaced the previous
``copy.deepcopy(model_data)`` fence, which duplicated the whole graph — the
peak-memory spike, and the allocation burst behind the GC-on-worker-thread
crash documented in ``docs/dev_notes.md`` (*The macOS GUI segfault*).
Background: ``docs/dev_notes.md`` → *Copy-on-write replaces the model
deepcopy*.
"""

import copy

import pytest

from fea_toolkit.model.geometry import mesh_area_elements
from fea_toolkit.model.sap_data import (
    AreaElement,
    AreaMesh,
    FrameElement,
    FrameEndOffset,
    Group,
    JointSpring,
    LinkElement,
    LoadCase,
    LoadCombination,
    LoadCombinationEntry,
    Material,
    Node,
    ResponseSpectrumFunction,
    Restraint,
    SAPModelData,
    Section,
    apply_material_defaults,
)
from fea_toolkit.opensees.preprocessor import Preprocessor, _copy_for_preprocessing

# ============================================================================
# Fixtures
# ============================================================================


def _steel() -> Material:
    """A fully-populated material (so ``apply_material_defaults`` is a no-op)."""
    return Material(
        name="Steel",
        type="Steel",
        E_mod=2.0e11,
        G_mod=7.7e10,
        nu=0.3,
        unit_weight=7.85e4,
        Fy=2.5e8,
    )


def _crossing_frames_model() -> SAPModelData:
    """Two perpendicular frames crossing at (5, 0, 0), plus an offset frame.

    The crossing pair makes ``split_elements`` fire (``AtFrames`` in the
    auto-mesh table), and the end offset on ``C`` exercises
    ``apply_frame_end_offsets`` — the two paths that used to mark a parent
    inactive (and rewrite its connectivity) in place.
    """
    nodes = {
        sid: Node(node_id=sid, node_tag=i, x=xyz[0], y=xyz[1], z=xyz[2])
        for i, (sid, xyz) in enumerate(
            [
                ("1", (0.0, 0.0, 0.0)),
                ("2", (10.0, 0.0, 0.0)),
                ("3", (5.0, -5.0, 0.0)),
                ("4", (5.0, 5.0, 0.0)),
                ("5", (0.0, 0.0, -5.0)),
                ("6", (0.0, 0.0, -10.0)),
            ],
            start=1,
        )
    }
    frame_elements = {
        "A": FrameElement(elem_id="A", elem_tag=10, node_i="1", node_j="2"),
        "B": FrameElement(elem_id="B", elem_tag=11, node_i="3", node_j="4"),
        "C": FrameElement(elem_id="C", elem_tag=12, node_i="5", node_j="6"),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={"5": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": _steel()},
        sections={"S1": Section(name="S1", shape="General", material="Steel")},
        frame_elements=frame_elements,
        area_elements={},
        frame_assignments={"A": "S1", "B": "S1", "C": "S1"},
        area_assignments={},
        groups={"G": Group(name="G")},
        frame_auto_mesh={"A": {"AtFrames": True}, "B": {"AtFrames": True}},
        frame_end_offsets={"C": FrameEndOffset(end_i=0.5, end_j=0.5)},
    )


def _meshed_slab_model() -> SAPModelData:
    """A single 10x10 quad slab with an auto-mesh assignment.

    Meshing marks the parent area inactive and appends to its
    ``child_ids`` — the area-element equivalent of the frame path.
    """
    corners = [("1", (0.0, 0.0)), ("2", (10.0, 0.0)), ("3", (10.0, 10.0)), ("4", (0.0, 10.0))]
    nodes = {
        sid: Node(node_id=sid, node_tag=i, x=xy[0], y=xy[1], z=0.0)
        for i, (sid, xy) in enumerate(corners, start=1)
    }
    return SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"Concrete": Material(name="Concrete", type="Concrete", E_mod=2.5e10, nu=0.2)},
        sections={"Slab": Section(name="Slab", shape="Shell", material="Concrete")},
        frame_elements={},
        area_elements={
            "S1": AreaElement(
                area_id="S1",
                area_tag=100,
                node_ids=["1", "2", "3", "4"],
                thickness=0.2,
            )
        },
        frame_assignments={},
        area_assignments={"S1": "Slab"},
        groups={"G": Group(name="G", objects=["Area:S1"])},
        frame_auto_mesh={},
        area_mesh={"S1": AreaMesh(auto_mesh=True, max_size=5.0)},
    )


# ============================================================================
# The source model is never mutated
# ============================================================================


class TestSourceModelIsUntouched:
    """``run()`` must not write to anything reachable from the source model."""

    def test_frame_splitting_and_offsets_leave_the_source_untouched(self):
        """Frames split and offset — but only on the preprocessor's own copies."""
        model = _crossing_frames_model()
        snapshot = copy.deepcopy(model)

        mesh = Preprocessor({"split_elements": True, "rigid_offset_method": "beam"}).run(model)

        # The pipeline really did mutate something…
        assert mesh.frame_elements["A"].inactive
        assert mesh.frame_elements["A"].child_ids
        # …including rewriting connectivity for the end offset…
        assert mesh.frame_elements["C"].node_i != "5"
        # …but the source model is unchanged.
        assert model.frame_elements["A"].inactive is False
        assert model.frame_elements["A"].child_ids == []
        assert model.frame_elements["C"].node_i == "5"
        assert model == snapshot

    def test_area_meshing_leaves_the_source_untouched(self):
        """Area meshing marks the parent inactive on a copy only."""
        model = _meshed_slab_model()
        snapshot = copy.deepcopy(model)

        mesh = Preprocessor({"create_shells": True, "split_elements": False}).run(model)

        # The parent was meshed and deactivated in the output model…
        assert mesh.area_elements["S1"].inactive
        assert mesh.area_elements["S1"].child_ids
        assert len(mesh.area_elements) > 1
        # …while the source model's area is untouched.
        assert model.area_elements["S1"].inactive is False
        assert model.area_elements["S1"].child_ids == []
        assert model == snapshot

    def test_group_membership_leaves_the_source_untouched(self):
        """New sub-areas join the group without touching the source group."""
        model = _meshed_slab_model()
        snapshot = copy.deepcopy(model)

        mesh = Preprocessor({"create_shells": True, "split_elements": False}).run(model)

        # Sub-areas inherit the parent's group membership …
        assert mesh.groups["G"].objects[0] == "Area:S1"
        assert len(mesh.groups["G"].objects) > 1
        # … while the source group is untouched.
        assert model.groups["G"].objects == ["Area:S1"]
        assert model == snapshot


# ============================================================================
# The copy helper — why groups and materials are copied one level deeper
# ============================================================================


class TestCopyForPreprocessing:
    """``_copy_for_preprocessing`` owns the containers, shares the objects."""

    def test_containers_are_new_and_objects_are_shared(self):
        model = _crossing_frames_model()
        clone = _copy_for_preprocessing(model)

        assert clone is not model
        assert clone.nodes is not model.nodes
        assert clone.frame_elements is not model.frame_elements
        assert clone.materials is not model.materials
        # …but the objects inside are the very same ones — no second graph.
        assert clone.nodes["1"] is model.nodes["1"]
        assert clone.frame_elements["A"] is model.frame_elements["A"]
        assert clone.sections["S1"] is model.sections["S1"]

    def test_groups_get_their_own_objects_list(self):
        """Area meshing appends to ``Group.objects``, so groups are copied."""
        model = _meshed_slab_model()

        clone = _copy_for_preprocessing(model)
        clone.groups["G"].objects.append("Area:NEW")

        assert clone.groups["G"] is not model.groups["G"]
        assert model.groups["G"].objects == ["Area:S1"]

    def test_materials_are_copied_so_inplace_defaults_do_not_leak(self):
        """``apply_material_defaults`` writes in place — on the copy only."""
        model = _meshed_slab_model()
        model.materials["Plain"] = Material(name="Plain", type="Steel")
        before = model.materials["Plain"].E_mod

        clone = _copy_for_preprocessing(model)
        apply_material_defaults(clone.materials, clone.units)

        assert clone.materials["Plain"] is not model.materials["Plain"]
        assert clone.materials["Plain"].E_mod > 0
        assert model.materials["Plain"].E_mod == before


# ============================================================================
# Copy-on-write: share what is untouched, replace what changes
# ============================================================================


class TestObjectsAreSharedNotCopied:
    """The output model shares the source's untouched objects."""

    def test_untouched_nodes_and_elements_are_the_same_objects(self):
        """Nothing splits here, so no second copy of the graph may exist."""
        model = _crossing_frames_model()
        model.frame_end_offsets = {}

        mesh = Preprocessor({"split_elements": False}).run(model)

        assert mesh.frame_elements["A"] is model.frame_elements["A"]
        assert mesh.nodes["1"] is model.nodes["1"]
        # The MeshModel's dicts are its own, even though the objects are shared.
        assert mesh.frame_elements is not model.frame_elements
        assert mesh.nodes is not model.nodes

    def test_the_model_graph_is_never_deepcopied(self, monkeypatch):
        """Pin the copy-on-write fence.

        A ``copy.deepcopy(model_data)`` regression would put the entire model
        graph back on the worker thread (see the dev note) and double peak
        memory.  The pipeline may still deep-copy small, derived objects
        (e.g. per-group element-property dicts), so the assertion is
        narrowly about the model itself.
        """
        seen: list[str] = []
        real_deepcopy = copy.deepcopy

        def spy(obj, memo=None):
            seen.append(type(obj).__name__)
            return real_deepcopy(obj, memo)

        monkeypatch.setattr(copy, "deepcopy", spy)
        Preprocessor({"split_elements": True}).run(_crossing_frames_model())

        assert "SAPModelData" not in seen


# ============================================================================
# The geometry helpers the preprocessor relies on
# ============================================================================


class TestGeometryHelpersDoNotMutateTheirInputs:
    """The helpers may extend the dicts they are given, never the objects."""

    def test_mesh_area_elements_leaves_the_input_area_untouched(self):
        """The parent handed in must come back unmarked, as a replaced copy."""
        model = _meshed_slab_model()
        parent = model.area_elements["S1"]

        areas, _assignments, _nodes, _tag = mesh_area_elements(
            model.area_elements,
            model.area_assignments,
            model.nodes,
            {"S1": AreaMesh(auto_mesh=True, max_size=5.0)},
            next_tag=200,
        )

        assert len(areas) > 1, "the slab should have been meshed"
        assert areas["S1"] is not parent, "the parent must be a replaced copy"
        assert parent.inactive is False
        assert parent.child_ids == []
        assert areas["S1"].inactive is True
        assert areas["S1"].child_ids


def test_mesh_method_gmsh_routes_through_remesh_areas():
    """``mesh_method="gmsh"`` meshes via Gmsh with parent/child provenance."""
    pytest.importorskip("gmsh")

    model = _meshed_slab_model()
    mesh = Preprocessor(
        {"create_shells": True, "split_elements": False, "mesh_method": "gmsh"}
    ).run(model)

    parent = mesh.area_elements["S1"]
    assert parent.inactive
    assert parent.child_ids
    for cid in parent.child_ids:
        assert mesh.area_elements[cid].parent_id == "S1"
    # Group membership propagates to the Gmsh sub-areas.
    child_refs = {f"Area:{cid}" for cid in parent.child_ids}
    assert set(mesh.groups["G"].objects) == {"Area:S1", *child_refs}


def test_mesh_method_unknown_raises():
    """An unknown ``mesh_method`` is rejected with a clear error."""
    model = _meshed_slab_model()
    with pytest.raises(ValueError, match="Unknown mesh_method"):
        Preprocessor({"create_shells": True, "split_elements": False, "mesh_method": "bogus"}).run(
            model
        )


class TestLoadDefinitionsCarryThrough:
    """The MeshModel must present SAP-level load metadata for the Model Tree."""

    def _model_with_definitions(self) -> SAPModelData:
        model = _crossing_frames_model()
        model.load_cases = {
            "DEAD": LoadCase("DEAD", "LinStatic", "Prog Det", "DEAD", "Prog Det", "Non-Composite"),
        }
        model.load_combinations = {
            "COMB1": LoadCombination("COMB1", "Linear Add", [LoadCombinationEntry("DEAD", 1.0)]),
        }
        model.response_spectrum_functions = {
            "RS1": ResponseSpectrumFunction("RS1", [0.0, 1.0], [0.1, 0.2]),
        }
        return model

    def test_load_cases_combinations_and_spectra_reach_the_mesh(self):
        mesh = Preprocessor({}).run(self._model_with_definitions())

        assert set(mesh.load_cases) == {"DEAD"}
        assert mesh.load_cases["DEAD"].case_name == "DEAD"
        assert set(mesh.load_combinations) == {"COMB1"}
        assert mesh.load_combinations["COMB1"].entries[0].name == "DEAD"
        assert set(mesh.response_spectrum_functions) == {"RS1"}
        assert mesh.response_spectrum_functions["RS1"].accels == [0.1, 0.2]

    def test_detect_stories_records_levels_on_the_mesh(self):
        """``detect_stories`` runs storey detection; the default leaves it empty."""
        from examples.sample_model import make_sample_model

        model = make_sample_model()
        assert Preprocessor({}).run(model).story_levels == []

        mesh = Preprocessor({"detect_stories": True}).run(model)
        assert [(s.name, s.elevation) for s in mesh.story_levels] == [
            ("Storey 1", 0.0),
            ("Roof", 10.0),
        ]


def test_point_loads_redistribute_onto_split_children():
    """A point load on a split frame lands on its child + retained source."""
    from fea_toolkit.model.sap_data import FramePointLoad
    from fea_toolkit.opensees.preprocessor import _redistribute_frame_point_loads

    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
        "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
        "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0, z=0.0),
    }
    frames = {
        "F1": FrameElement(
            elem_id="F1",
            elem_tag=1,
            node_i="1",
            node_j="2",
            inactive=True,
            child_ids=["F1-0", "F1-1"],
        ),
        "F1-0": FrameElement(elem_id="F1-0", elem_tag=2, node_i="1", node_j="3", parent_id="F1"),
        "F1-1": FrameElement(elem_id="F1-1", elem_tag=3, node_i="3", node_j="2", parent_id="F1"),
    }
    point_loads = [
        FramePointLoad(
            pattern="DEAD",
            frame_id="F1",
            direction="Gravity",
            load_type="Force",
            value=-50.0,
            rdist=0.75,
            dist=3.0,
        )
    ]
    out = _redistribute_frame_point_loads(point_loads, frames, nodes)
    authored = [pl for pl in out if pl.inactive]
    children = [pl for pl in out if not pl.inactive]
    assert len(authored) == 1
    assert authored[0].frame_id == "F1"
    assert authored[0].load_id
    assert len(children) == 1
    child = children[0]
    assert child.frame_id == "F1-1"  # rdist 0.75 falls in the second child
    assert abs(child.rdist - 0.5) < 1e-9  # (0.75 - 0.5) / 0.5
    assert child.parent_load_id == authored[0].load_id


def test_preprocess_retains_link_endpoint_nodes():
    """Link-only nodes are retained, not orphaned, so the link can be built."""
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=10.0),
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
    )
    mesh = Preprocessor({}).run(md)
    assert "1" in mesh.nodes
    assert "2" in mesh.nodes
    assert [link.link_id for link in mesh.links] == ["ISO_1"]


def test_preprocess_drops_a_restraint_on_a_removed_node():
    """A restraint referencing a node with no element must not survive."""
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=10.0),
        },
        # Node 1 is restrained but referenced by no frame/area/joint load.
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={},
        sections={},
        frame_elements={"F": FrameElement(elem_id="F", elem_tag=10, node_i="2", node_j="3")},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
    )
    mesh = Preprocessor({}).run(md)
    assert "1" in mesh.orphan_nodes
    assert "1" not in mesh.restraints


def test_merge_coincident_nodes_remaps_joint_springs_without_mutating_source():
    """A spring on a merged-away mesh node re-points at the survivor (copy-on-write)."""
    source_spring = JointSpring(node_id="m1_mesh_", stiffness=[10.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    md = SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "m1_mesh_": Node(node_id="m1_mesh_", node_tag=2, x=0.0, y=0.0, z=0.0),
        },
        restraints={},
        materials={},
        sections={},
        frame_elements={"F": FrameElement(elem_id="F", elem_tag=1, node_i="1", node_j="1")},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        joint_springs=[source_spring],
    )
    Preprocessor({})._merge_coincident_nodes(md)
    # The surviving model points the spring at the protected survivor.
    assert md.joint_springs[0].node_id == "1"
    # The caller's JointSpring object is untouched (the copy is shallow).
    assert source_spring.node_id == "m1_mesh_"


# ============================================================================
# Area joint offsets (AREA OVERWRITES - JOINT OFFSETS)
# ============================================================================


def _area_offset_model():
    """A horizontal slab with a uniform -1.25 joint offset (top at the joints)."""
    from fea_toolkit.model.sap_data import ShellSection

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
        restraints={},
        materials={"M": _steel()},
        sections={"S": ShellSection(name="S", shape="Shell", material="M", thickness=0.25)},
        frame_elements={},
        area_elements={"A1": area},
        frame_assignments={},
        area_assignments={"A1": "S"},
        groups={},
        frame_auto_mesh={},
    )


def test_area_offset_creates_offset_nodes_links_and_metadata():
    import pytest

    md = _area_offset_model()
    source = md.area_elements["A1"]
    mm = Preprocessor({"create_shells": True}).run(md)

    # Copy-on-write: the caller's area keeps its original corners.
    assert source.node_ids == ["1", "2", "3", "4"]

    # Presentation metadata retained.
    assert set(mm.area_offsets) == {"A1"}
    assert mm.area_offsets["A1"].offset_over == "Object"
    assert mm.area_offsets["A1"].vectors == [[0.0, 0.0, -1.25]] * 4

    # Four offset nodes, one rigid link per corner.
    assert len(mm.offset_rigid_links) == 4
    ae = mm.area_elements["A1"]
    assert all(nid.endswith("_off") for nid in ae.node_ids)
    assert all(mm.nodes[nid].z == pytest.approx(-1.25) for nid in ae.node_ids)
    # The original joints survive (referenced by the rigid links).
    assert all(nid in mm.nodes for nid in ["1", "2", "3", "4"])


def test_coincident_same_offset_neighbours_share_offset_nodes():
    md = _area_offset_model()
    # A second, adjacent slab sharing the 2–3 edge (same uniform offset).
    md.nodes["5"] = Node("5", 5, 0.0, 8.0, 0.0)
    md.nodes["6"] = Node("6", 6, 4.0, 8.0, 0.0)
    area_b = AreaElement(area_id="A2", area_tag=2, node_ids=["2", "3", "6", "5"])
    area_b.joint_offsets = [-1.25, -1.25, -1.25, -1.25]
    area_b.offset_over = "Object"
    md.area_elements["A2"] = area_b
    md.area_assignments["A2"] = "S"

    mm = Preprocessor({"create_shells": True}).run(md)

    # Six unique joints → six offset nodes, six rigid links, no duplicates.
    off_ids = {nid for nid in mm.nodes if nid.endswith("_off")}
    assert len(off_ids) == 6
    assert len(mm.offset_rigid_links) == 6
    pairs = {(li, lj) for (_lid, li, lj, _tag) in mm.offset_rigid_links}
    assert len(pairs) == 6


def test_offset_nodes_from_distinct_coincident_joints_stay_separate():
    """Distinct source joints at the same coordinate keep separate offset nodes."""
    from fea_toolkit.model.sap_data import ShellSection

    nodes = {
        "1": Node("1", 1, 0.0, 0.0, 0.0),
        "2": Node("2", 2, 4.0, 0.0, 0.0),
        "3": Node("3", 3, 4.0, 4.0, 0.0),
        "4": Node("4", 4, 0.0, 4.0, 0.0),
        # Coincident with joints 1..4, but distinct node ids.
        "1b": Node("1b", 5, 0.0, 0.0, 0.0),
        "2b": Node("2b", 6, 4.0, 0.0, 0.0),
        "3b": Node("3b", 7, 4.0, 4.0, 0.0),
        "4b": Node("4b", 8, 0.0, 4.0, 0.0),
    }
    a1 = AreaElement(area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"])
    a1.joint_offsets = [-1.25, -1.25, -1.25, -1.25]
    a2 = AreaElement(area_id="A2", area_tag=2, node_ids=["1b", "2b", "3b", "4b"])
    a2.joint_offsets = [-1.25, -1.25, -1.25, -1.25]
    md = SAPModelData(
        nodes=nodes,
        restraints={},
        materials={"M": _steel()},
        sections={"S": ShellSection(name="S", shape="Shell", material="M", thickness=0.25)},
        frame_elements={},
        area_elements={"A1": a1, "A2": a2},
        frame_assignments={},
        area_assignments={"A1": "S", "A2": "S"},
        groups={},
        frame_auto_mesh={},
    )
    mm = Preprocessor({"create_shells": True}).run(md)
    off_ids = {nid for nid in mm.nodes if nid.endswith("_off")}
    assert len(off_ids) == 8
