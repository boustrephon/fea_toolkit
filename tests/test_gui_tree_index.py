"""Unit tests for the Qt-free model-tree index.

``model_index`` holds the tree's structure and labelling, deliberately without
Qt, so these run on a minimal install (no ``[gui]`` extra).
"""

from examples.sample_model import make_sample_model
from fea_toolkit.gui.models.model_index import build_groups, element_label, load_label
from fea_toolkit.io.model_store import InMemoryModelStore


def _by_label(model):
    return {group.label: group for group in build_groups(InMemoryModelStore(model))}


def test_sample_model_groups_and_counts():
    groups = _by_label(make_sample_model())
    assert groups["Nodes"].count == 2
    assert groups["Frame Elements"].count == 1
    assert groups["Materials"].count == 1
    assert groups["Sections"].count == 1
    assert groups["Load Patterns"].count == 2


def test_empty_groups_are_omitted():
    """A group with nothing in it never becomes a row."""
    md = make_sample_model()
    assert not md.area_elements
    labels = _by_label(md)
    assert "Area Elements" not in labels


def test_items_are_labelled_by_the_sap_key():
    groups = _by_label(make_sample_model())
    items = groups["Nodes"].load_items()
    assert [label for label, _ in items] == ["1", "2"]
    assert dict(items)["1"].node_id == "1"


def test_load_items_are_labelled_by_pattern_and_target():
    groups = _by_label(make_sample_model())
    items = groups["Frame Distributed Loads"].load_items()
    assert [label for label, _ in items] == ["WIND @ 1"]


def test_frame_point_loads_appear_as_their_own_group():
    from fea_toolkit.model.sap_data import FramePointLoad

    md = make_sample_model()
    assert not md.frame_point_loads
    md.frame_point_loads.append(
        FramePointLoad(
            pattern="POINT",
            frame_id="1",
            direction="Gravity",
            load_type="Force",
            value=10000.0,
            rdist=1.0 / 3.0,
            dist=1.0 / 3.0,
        )
    )
    group = _by_label(md)["Frame Point Loads"]
    assert group.count == 1
    assert [label for label, _ in group.load_items()] == ["POINT @ 1"]


def test_element_label_prefers_the_entity_id():
    md = make_sample_model()
    frame = next(iter(md.frame_elements.values()))
    assert element_label(frame) == "1"


def test_load_label_falls_back_to_the_class_name():
    class Opaque:
        pass

    assert load_label(Opaque()) == "Opaque"


def test_response_spectrum_functions_appear_as_a_group():
    from fea_toolkit.model.sap_data import ResponseSpectrumFunction

    md = make_sample_model()
    md.response_spectrum_functions = {
        "UNIFRS": ResponseSpectrumFunction("UNIFRS", [0.0, 1.0], [1.0, 1.0])
    }
    groups = _by_label(md)
    items = groups["Response Spectra"].load_items()
    assert [label for label, _ in items] == ["UNIFRS"]


def test_views_group_nests_children_under_their_parent():
    """A fan-out child (a mode, an RS direction) nests under its summary view."""
    from fea_toolkit.gui.controllers.view_registry import View
    from fea_toolkit.gui.models.model_index import views_group

    parent = View(key="table:modal", name="Modal", kind="table", source="test")
    mode1 = View(
        key="results:Mode-1", name="Mode 1", kind="results", source="test", parent="table:modal"
    )
    mode2 = View(
        key="results:Mode-2", name="Mode 2", kind="results", source="test", parent="table:modal"
    )
    top = View(key="unprocessed", name="Unprocessed", kind="geometry", source="test")

    group = views_group([parent, mode1, mode2, top])

    assert group.count == 4
    assert [name for name, _ in group.load_items()] == ["Modal", "Unprocessed"]
    assert [name for name, _ in group.child_items(parent)] == ["Mode 1", "Mode 2"]
    assert group.child_items(top) == []


def test_views_group_treats_an_unknown_parent_as_top_level():
    """A view whose parent is not registered is listed at the top, not lost."""
    from fea_toolkit.gui.controllers.view_registry import View
    from fea_toolkit.gui.models.model_index import views_group

    orphan = View(key="results:X", name="X", kind="results", source="test", parent="missing")
    group = views_group([orphan])
    assert [name for name, _ in group.load_items()] == ["X"]
    assert group.child_items(orphan) == []


def test_shell_uniform_load_sets_group_lists_sets_and_assigned_areas():
    from fea_toolkit.model.sap_data import ShellUniformLoadSet

    md = make_sample_model()
    md.shell_uniform_load_sets = {
        "RoofSet": ShellUniformLoadSet(name="RoofSet", load_pattern={"SDL": 1.2, "Live": 0.5}),
        "OfficeSet": ShellUniformLoadSet(name="OfficeSet", load_pattern={"SDL": 1.0}),
    }
    md.shell_uniform_load_set_assignments = {
        "A1": "RoofSet",
        "A2": "RoofSet",
        "A3": "OfficeSet",
    }

    group = _by_label(md)["Shell Uniform Load Sets"]
    assert group.count == 2
    # Rows are sorted by set name.
    assert [name for name, _ in group.load_items()] == ["OfficeSet", "RoofSet"]

    roof = group.child_items(md.shell_uniform_load_sets["RoofSet"])
    assert [label for label, _ in roof] == ["A1", "A2"]
    office = group.child_items(md.shell_uniform_load_sets["OfficeSet"])
    assert [label for label, _ in office] == ["A3"]


def test_shell_uniform_load_sets_group_omitted_when_empty():
    md = make_sample_model()
    assert not md.shell_uniform_load_sets
    assert "Shell Uniform Load Sets" not in _by_label(md)


def test_stories_group_lists_levels_lowest_first():
    from fea_toolkit.model.sap_data import StoryDefinition

    md = make_sample_model()
    md.stories = [
        StoryDefinition(name="ROOF", elevation=3.0),
        StoryDefinition(name="BASE", elevation=0.0),
    ]
    group = _by_label(md)["Stories"]
    assert group.count == 2
    # Rows are sorted lowest-first; each row's entity is the StoryDefinition.
    items = group.load_items()
    assert [name for name, _ in items] == ["BASE", "ROOF"]
    assert dict(items)["BASE"].elevation == 0.0


def test_stories_group_omitted_when_empty():
    md = make_sample_model()
    assert not md.stories
    assert "Stories" not in _by_label(md)


def test_stories_group_falls_back_to_detected_levels():
    """Detected ``story_levels`` surface when no imported story table exists."""
    from fea_toolkit.model.stories import StoryLevel

    md = make_sample_model()
    md.story_levels = [
        StoryLevel(name="Storey 1", elevation=0.0, method="node_clustering"),
        StoryLevel(name="Roof", elevation=10.0, method="node_clustering"),
    ]
    group = _by_label(md)["Stories"]
    items = group.load_items()
    assert [name for name, _ in items] == ["Storey 1", "Roof"]
    assert dict(items)["Roof"].method == "node_clustering"


def test_constraints_group_lists_definitions_by_name():
    from fea_toolkit.model.sap_data import Constraint

    md = make_sample_model()
    md.constraints = {
        "BODY1": Constraint(name="BODY1", constraint_type="BODY"),
        "D1": Constraint(name="D1", constraint_type="DIAPHRAGM"),
    }
    group = _by_label(md)["Constraints"]
    assert group.count == 2
    items = group.load_items()
    assert [label for label, _ in items] == ["BODY1", "D1"]
    assert dict(items)["BODY1"].constraint_type == "BODY"


def test_constraints_group_omitted_when_empty():
    md = make_sample_model()
    assert not md.constraints
    assert "Constraints" not in _by_label(md)


def test_links_group_lists_links_by_id():
    from fea_toolkit.model.sap_data import LinkElement

    md = make_sample_model()
    md.link_connectivity = [
        LinkElement(link_id="ISO_1", node_i="1", node_j="2"),
        LinkElement(link_id="ISO_2", node_i="1", node_j="", coord_dir1="+Z"),
    ]
    group = _by_label(md)["Links"]
    assert group.count == 2
    items = group.load_items()
    assert [label for label, _ in items] == ["ISO_1", "ISO_2"]
    assert dict(items)["ISO_1"].node_i == "1"


def test_links_group_omitted_when_empty():
    md = make_sample_model()
    assert not md.link_connectivity
    assert "Links" not in _by_label(md)


def test_springs_group_lists_joint_springs_by_node_id():
    from fea_toolkit.model.sap_data import JointSpring

    md = make_sample_model()
    md.joint_springs = [
        JointSpring(node_id="118", stiffness=[2675.0, 2675.0, 0.0, 0.0, 0.0, 0.0]),
        JointSpring(node_id="119", stiffness=[9630.0, 9630.0, 0.0, 0.0, 0.0, 0.0]),
    ]
    group = _by_label(md)["Springs"]
    assert group.count == 2
    items = group.load_items()
    assert [label for label, _ in items] == ["118", "119"]
    assert dict(items)["118"].stiffness[0] == 2675.0


def test_springs_group_omitted_when_empty():
    md = make_sample_model()
    assert not md.joint_springs
    assert "Springs" not in _by_label(md)
