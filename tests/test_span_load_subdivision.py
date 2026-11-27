"""P50 Option 1: subdividing members carrying partial-span / non-uniform loads."""

from fea_toolkit.model.geometry import subdivide_members_for_span_loads
from fea_toolkit.model.sap_data import FrameDistributedLoad, FrameElement, Node


def _node(nid, tag, x):
    return Node(node_id=nid, node_tag=tag, x=x, y=0.0, z=0.0)


def _element(eid, tag, node_i, node_j):
    return FrameElement(elem_id=eid, elem_tag=tag, node_i=node_i, node_j=node_j, angle=0.0)


def _load(frame_id, val_a, val_b, rdist_a, rdist_b):
    return FrameDistributedLoad(
        pattern="DEAD",
        frame_id=frame_id,
        direction="Gravity",
        load_type="Force",
        shape="Uniform",
        val_a=val_a,
        val_b=val_b,
        rdist_a=rdist_a,
        rdist_b=rdist_b,
        dist_a=0.0,
        dist_b=4.0,
    )


def test_partial_span_load_subdivides_at_the_boundaries():
    elements = {"E1": _element("E1", 1, "1", "2")}
    assignments = {"E1": "SEC1"}
    nodes = {"1": _node("1", 1, 0.0), "2": _node("2", 2, 4.0)}
    loads = [_load("E1", 10.0, 10.0, 0.25, 0.75)]

    elements, assignments, nodes, loads, next_tag = subdivide_members_for_span_loads(
        elements, assignments, nodes, loads, next_tag=10
    )

    assert getattr(elements["E1"], "inactive", False) is True
    assert set(elements["E1"].child_ids) == {"E1_span_0", "E1_span_1", "E1_span_2"}
    # Two interior nodes at t=0.25 (x=1) and t=0.75 (x=3).
    assert nodes["E1_span_0_end"].x == 1.0
    assert nodes["E1_span_1_end"].x == 3.0
    # One full-span uniform load, on the middle child.
    assert [ld.frame_id for ld in loads] == ["E1_span_1"]
    child_load = loads[0]
    assert child_load.rdist_a == 0.0
    assert child_load.rdist_b == 1.0
    assert child_load.val_a == 10.0
    assert child_load.val_b == 10.0
    assert assignments["E1_span_1"] == "SEC1"
    assert next_tag > 10


def test_full_span_uniform_load_is_left_alone():
    elements = {"E1": _element("E1", 1, "1", "2")}
    nodes = {"1": _node("1", 1, 0.0), "2": _node("2", 2, 4.0)}
    loads = [_load("E1", 10.0, 10.0, 0.0, 1.0)]

    elements, _, nodes, loads, _ = subdivide_members_for_span_loads(
        elements, {}, nodes, loads, next_tag=10
    )
    assert not getattr(elements["E1"], "inactive", False)
    assert [ld.frame_id for ld in loads] == ["E1"]


def test_non_uniform_load_is_split_into_uniform_pieces():
    elements = {"E1": _element("E1", 1, "1", "2")}
    nodes = {"1": _node("1", 1, 0.0), "2": _node("2", 2, 4.0)}
    loads = [_load("E1", 0.0, 8.0, 0.0, 1.0)]

    elements, _, nodes, loads, _ = subdivide_members_for_span_loads(
        elements, {}, nodes, loads, next_tag=10
    )
    # Full-span non-uniform -> 4 uniform children, each full-span uniform.
    assert getattr(elements["E1"], "inactive", False) is True
    assert len(elements["E1"].child_ids) == 4
    assert len(loads) == 4
    for ld in loads:
        assert ld.rdist_a == 0.0
        assert ld.rdist_b == 1.0
        assert ld.val_a == ld.val_b
