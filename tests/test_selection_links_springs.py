"""Selection scoping for link and spring entities.

Links are first-class elements (their own ``link_ids`` field and ``type=Link``
kind); springs are node-scoped conditions (``type=Spring`` selects the nodes
carrying one, and exclusion is spelled ``Spring:<node_id>``).  These tests pin
the selection-language spelling and the display/analysis resolution.
"""

from examples.sample_model import make_sample_model
from fea_toolkit.model.sap_data import JointSpring, LinkElement, LinkProperty, PointSpring
from fea_toolkit.model.selection import Selection


def _model_with_links_springs():
    md = make_sample_model()
    md.link_connectivity = [
        LinkElement(link_id="L1", node_i="1", node_j="2"),
        LinkElement(link_id="L2", node_i="2", node_j=""),  # grounded
        LinkElement(link_id="L3", node_i="3", node_j="4"),
    ]
    md.link_assignments = {"L1": "ISO", "L2": "ISO", "L3": "ISO"}
    md.link_properties = {
        "ISO": LinkProperty(name="ISO", link_type="Rubber Isolator", ke=[1.0] * 6, ce=[0.5] * 6),
    }
    md.joint_springs = [
        JointSpring(node_id="2", stiffness=[2675.0, 2675.0, 0.0, 0.0, 0.0, 0.0]),
    ]
    return md


def test_link_and_spring_keys_round_trip_through_the_expression_language():
    assert Selection.from_string("type=Link").element_types == ["Link"]
    assert Selection.from_string("type=Spring").element_types == ["Spring"]
    assert Selection.from_string("link=L1,L2").link_ids == ["L1", "L2"]
    assert Selection.from_string("NOT link=L1").exclude_link_ids == ["L1"]
    assert Selection(link_ids=["L1"]).to_string() == "link=L1"


def test_get_link_ids_matches_by_kind_and_id():
    md = _model_with_links_springs()
    assert set(Selection(element_types=["Link"]).get_link_ids(md)) == {"L1", "L2", "L3"}
    assert Selection(link_ids=["L1", "L2"]).get_link_ids(md) == ["L1", "L2"]
    # ``get_link_ids`` is permissive like ``get_node_ids``: a section criterion
    # names no link, so it narrows nothing here — the *display* resolution gates
    # links separately (see test_resolve_connected_does_not_drag_links_in).
    assert Selection(sections=["No-such-section"]).get_link_ids(md) == ["L1", "L2", "L3"]


def test_link_named_via_unified_id_spelling():
    md = _model_with_links_springs()
    # ``id=Link:L1`` — the unified ``Type:Label`` form — names the link.
    assert Selection(element_ids=["Link:L1"]).get_link_ids(md) == ["L1"]
    # A bare ``id=L1`` names a frame/area, not a link: the display resolution
    # does not drag links in for it, while the qualified form does.
    _frames, _areas, _nodes, links = Selection(element_ids=["L1"]).resolve_connected(md)
    assert links == set()
    _frames, _areas, _nodes, links = Selection(element_ids=["Link:L1"]).resolve_connected(md)
    assert links == {"L1"}


def test_resolve_connected_expands_links_one_hop_onto_a_selected_joint():
    md = _model_with_links_springs()
    _frames, _areas, nodes, links = Selection(node_ids=["1"]).resolve_connected(md)
    assert "L1" in links  # incident on joint 1
    assert "L2" not in links  # incident on joint 2, one hop further
    assert "1" in nodes and "2" in nodes  # the link's endpoints


def test_resolve_connected_does_not_drag_links_in_for_an_element_filter():
    md = _model_with_links_springs()
    _frames, _areas, _nodes, links = Selection(element_types=["Frame"]).resolve_connected(md)
    assert links == set()  # a frame filter names no link


def test_type_spring_selects_the_nodes_carrying_a_spring():
    md = _model_with_links_springs()
    assert Selection(element_types=["Spring"]).get_node_ids(md) == ["2"]
    assert Selection(element_types=["Spring"], node_ids=["1"]).get_node_ids(md) == []


def test_get_excluded_spring_node_ids_reads_qualified_refs():
    sel = Selection(exclude_element_ids=["Spring:118", "Frame:5", "Area:7"])
    assert sel.get_excluded_spring_node_ids() == {"118"}


def test_filter_model_carries_links_and_their_properties():
    md = _model_with_links_springs()
    subset = Selection(link_ids=["L1"]).filter_model(md)
    assert [lk.link_id for lk in subset.link_connectivity] == ["L1"]
    assert subset.link_assignments == {"L1": "ISO"}
    assert set(subset.link_properties) == {"ISO"}
    assert "1" in subset.nodes and "2" in subset.nodes


def test_spring_qualified_node_id_names_a_joint():
    md = _model_with_links_springs()
    # ``Spring:2`` scopes the node by the spring it carries, alongside the bare
    # and ``Node:`` / ``Joint:`` spellings.
    assert Selection(node_ids=["Spring:2"]).get_node_ids(md) == ["2"]
    assert Selection(node_ids=["Node:2"]).get_node_ids(md) == ["2"]
    assert Selection(node_ids=["2"]).get_node_ids(md) == ["2"]


def test_link_elevation_filter_uses_mid_height():
    md = make_sample_model()  # nodes: 1 → z=0, 2 → z=10
    md.link_connectivity = [
        LinkElement(link_id="L1", node_i="1", node_j="2"),  # mid z = 5
        LinkElement(link_id="L2", node_i="2", node_j=""),  # grounded at z=10
    ]
    md.link_assignments = {"L1": "ISO", "L2": "ISO"}
    md.link_properties = {"ISO": LinkProperty(name="ISO", link_type="Linear", ke=[1.0] * 6)}

    assert Selection(element_types=["Link"], elevation_range=(4.0, 6.0)).get_link_ids(md) == ["L1"]
    assert Selection(element_types=["Link"], elevation_range=(0.0, 3.0)).get_link_ids(md) == []
    assert Selection(element_types=["Link"], exclude_elevation_range=(4.0, 6.0)).get_link_ids(
        md
    ) == ["L2"]


def test_filter_model_retains_safe_point_springs():
    md = make_sample_model()
    md.point_springs = {"PS": PointSpring(name="PS", stiffness={"UZ": 100.0})}
    md.point_spring_assignments = {"1": "PS"}
    subset = Selection(element_types=["Spring"]).filter_model(md)
    assert subset.point_spring_assignments == {"1": "PS"}
    assert set(subset.point_springs) == {"PS"}
    # ``type=Spring`` still resolves on the subset (a SAFE model has no
    # ``joint_springs`` — the point-spring path is the only signal).
    assert Selection(element_types=["Spring"]).get_node_ids(subset) == ["1"]
