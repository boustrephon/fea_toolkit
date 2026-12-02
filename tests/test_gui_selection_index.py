"""Forward selection index: ``(render category, cell) -> SAP label``.

Qt-free, so this module carries **no** marker -- the viewport->tree counterpart
of ``test_gui_tree_index.py``.  The order the index assumes is the order the
backends batch geometry in, which ``test_gui_pick.py`` checks against a real
pick.
"""

import numpy as np

from fea_toolkit.gui.controllers.selection import (
    CATEGORY_GROUPS,
    CATEGORY_NOUNS,
    SelectionIndex,
    selection_set_op,
)
from fea_toolkit.plotting.renderers.base import (
    FrameGeom,
    LinkGeom,
    NodeGeom,
    ShellGeom,
    SpringGeom,
    polygon_face_count,
)


def _frame(elem_id: str) -> FrameGeom:
    return FrameGeom(
        elem_id=elem_id,
        section="S",
        node_i="1",
        node_j="2",
        start=np.zeros(3),
        end=np.array([1.0, 0.0, 0.0]),
    )


def _link(link_id: str) -> LinkGeom:
    return LinkGeom(
        link_id=link_id,
        property="ISO",
        node_i="1",
        node_j="2",
        start=np.zeros(3),
        end=np.array([1.0, 0.0, 0.0]),
        zero_length=False,
    )


def _spring(node_id: str) -> SpringGeom:
    return SpringGeom(node_id=node_id, position=np.array([1.0, 2.0, 3.0]))


def _shell(area_id: str, n_vertices: int) -> ShellGeom:
    vertices = np.array([[float(i), 0.0, 0.0] for i in range(n_vertices)])
    return ShellGeom(area_id=area_id, section="S", vertices=vertices)


def _node(node_id: str) -> NodeGeom:
    return NodeGeom(node_id=node_id, position=np.array([1.0, 2.0, 3.0]))


def test_frames_resolve_by_cell_order():
    index = SelectionIndex(frames=[_frame("7"), _frame("9")])
    assert index.label("frames", 0) == "7"
    assert index.label("frames", 1) == "9"


def test_nodes_resolve_by_cell_order():
    index = SelectionIndex(nodes=[_node("3"), _node("4")])
    assert index.label("nodes", 0) == "3"
    assert index.label("nodes", 1) == "4"


def test_links_resolve_by_cell_order():
    """A link centreline has one cell per link, so the index is a plain list."""
    index = SelectionIndex(links=[_link("L1"), _link("L2")])
    assert index.label("links", 0) == "L1"
    assert index.label("links", 1) == "L2"
    assert index.label("links", 2) is None


def test_springs_resolve_by_cell_order():
    """A spring marker has one point per spring, so the index is a plain list."""
    index = SelectionIndex(springs=[_spring("118"), _spring("119")])
    assert index.label("springs", 0) == "118"
    assert index.label("springs", 1) == "119"
    assert index.label("springs", 2) is None


def test_every_render_category_has_a_group_and_a_noun():
    """The category maps must cover the same keys.

    A category missing from ``CATEGORY_GROUPS`` selects nothing when clicked; one
    missing from ``CATEGORY_NOUNS`` logs a bare id with no kind.  Both are silent,
    so the maps are pinned against each other here rather than by a third
    click-through test — the log line is one dict lookup, not a code path.
    """
    assert set(CATEGORY_GROUPS) == set(CATEGORY_NOUNS)
    # Singular, lower-case, ready to drop into a sentence.
    assert CATEGORY_NOUNS["frames"] == "frame element"
    assert CATEGORY_NOUNS["shells"] == "area element"
    assert CATEGORY_NOUNS["nodes"] == "node"
    assert CATEGORY_NOUNS["links"] == "link"
    assert CATEGORY_NOUNS["springs"] == "spring"


def test_shell_cells_follow_the_renderers_own_faces():
    """The index must walk the faces ``render_shells`` really builds.

    This test previously restated the old fan rule — "a quad is 2 cells" — and so
    kept passing after ``render_shells`` began drawing quads *as quads*, while a
    click on a slab silently resolved to the wrong element.  It now asks the
    renderer's own :func:`polygon_face_count`, so the two cannot drift apart
    again, and pins the concrete sequence so a change to the rule is visible here.
    """
    shells = [_shell("A", 3), _shell("B", 4), _shell("C", 6)]
    index = SelectionIndex(shells=shells)

    expected = []
    for shell in shells:
        expected += [shell.area_id] * polygon_face_count(len(shell.vertices))

    assert expected == ["A", "B", "C", "C", "C", "C"]  # triangle, quad, 4-cell hexagon
    assert [index.label("shells", cell) for cell in range(len(expected))] == expected
    assert index.label("shells", len(expected)) is None


def test_out_of_range_and_unknown_categories_return_none():
    index = SelectionIndex(frames=[_frame("7")], nodes=[_node("1")])
    assert index.label("frames", 1) is None
    assert index.label("frames", -1) is None
    assert index.label("nodes", 5) is None
    assert index.label("deformed", 0) is None  # not a selectable batch
    assert index.label("shells", 0) is None  # no shells were rendered


def test_blank_labels_are_not_selectable():
    index = SelectionIndex(frames=[_frame("")])
    assert index.label("frames", 0) is None


def test_group_keys_are_the_model_tree_group_names():
    index = SelectionIndex()
    assert index.group_key("frames") == "frame_elements"
    assert index.group_key("shells") == "area_elements"
    assert index.group_key("nodes") == "nodes"
    assert index.group_key("links") == "links"
    assert index.group_key("springs") == "springs"
    assert index.group_key("force_flags") is None
    assert set(CATEGORY_GROUPS.values()) == {
        "frame_elements",
        "area_elements",
        "nodes",
        "links",
        "springs",
    }


def _quad(frames="", areas="", nodes="", links=""):
    return set(frames), set(areas), set(nodes), set(links)


def test_selection_set_op_replace():
    current = _quad("1", "2", "3", "9")
    incoming = _quad("4", "5", "6", "7")
    assert selection_set_op(current, incoming, "replace") == _quad("4", "5", "6", "7")


def test_selection_set_op_union():
    current = _quad("1", "2", "3", "9")
    incoming = _quad("1", "4", "3", "7")
    assert selection_set_op(current, incoming, "union") == _quad("1", "24", "3", "79")


def test_selection_set_op_difference():
    current = _quad("12", "23", "34", "89")
    incoming = _quad("2", "3", "4", "9")
    assert selection_set_op(current, incoming, "difference") == _quad("1", "2", "3", "8")


def test_selection_set_op_toggle_is_symmetric_difference():
    current = _quad("12", "23", "34", "89")
    incoming = _quad("2", "3", "4", "9")
    assert selection_set_op(current, incoming, "toggle") == _quad("1", "2", "3", "8")
