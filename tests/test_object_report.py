"""The object-report controller: frame and node result tables, Qt-free.

Builds a results archive as a plain dict and reads it back through
:class:`~fea_toolkit.io.results_repository.NpzResultsRepository` — the same seam
the GUI dialog uses — so the report's rows are asserted without the ``[gui]``
extra.
"""

import numpy as np
import pytest

from fea_toolkit.gui.controllers.object_report import (
    area_report,
    force_unit_label,
    frame_diagram_figure,
    frame_force_report,
    frame_hysteresis_figure,
    frame_member_elements,
    frame_member_root,
    frame_report_scopes,
    has_pushover_displacements,
    has_pushover_forces,
    length_unit_label,
    node_history_figure,
    node_reaction_report,
    node_report,
    node_units_label,
    pushover_case_segment,
)
from fea_toolkit.io.results_repository import NpzResultsRepository


def _repository(*, with_forces=True):
    """A one-member archive whose frame ``F1`` runs nodes 10 → 20.

    The end forces are ``{1..6}`` at the I-end and their negatives at the J-end,
    so each row's sign identifies which end it was read from.
    """
    geometry = {
        "node_tag": np.array([1, 2], dtype=int),
        "node_sap_id": np.array(["10", "20"], dtype=str),
        "node_x": np.zeros(2),
        "node_y": np.zeros(2),
        "node_z": np.array([0.0, 3.0]),
        "frame_eid": np.array([11], dtype=int),
        "frame_sap_id": np.array(["F1"], dtype=str),
        "frame_sec_name": np.array(["UB300"], dtype=str),
        "frame_parent_sap_id": np.array([""], dtype=str),
        "frame_node_i": np.array([1], dtype=int),
        "frame_node_j": np.array([2], dtype=int),
        "static_case_labels": np.array(["DEAD"], dtype=str),
    }
    data = dict(geometry)
    if with_forces:
        forces = {}
        for end, sign in (("i", 1), ("j", -1)):
            for component, value in (
                ("fx", 1.0),
                ("fy", 2.0),
                ("fz", 3.0),
                ("mx", 4.0),
                ("my", 5.0),
                ("mz", 6.0),
            ):
                forces[f"static/DEAD/{component}_{end}"] = np.array([sign * value])
        data.update(
            {
                "forces_coordinate_system": np.array(["local"], dtype=str),
                "force_unit": np.array(["kN"], dtype=str),
                "length_unit": np.array(["m"], dtype=str),
                **forces,
            }
        )
    return NpzResultsRepository(data)


def test_frame_force_report_builds_two_end_rows():
    table = frame_force_report(_repository(), "DEAD", "F1")

    assert table is not None
    assert table.title == "Frame F1 \u00b7 DEAD"
    assert table.columns == ("End", "Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows[0] == ("I (node 10)", "1", "2", "3", "4", "5", "6")
    assert table.rows[1] == ("J (node 20)", "-1", "-2", "-3", "-4", "-5", "-6")


def test_frame_force_report_returns_none_for_an_unrecorded_element():
    # "missing" is not in the archive's frame list at all.
    assert frame_force_report(_repository(), "DEAD", "missing") is None
    # A frame the archive draws but records no force for is also not an error.
    assert frame_force_report(_repository(with_forces=False), "DEAD", "F1") is None


def _pushover_repository():
    """A two-step pushover archive: frame ``F1`` (nodes 10→20) + control node 10.

    The per-step arrays live under ``pushover/+X/uniform/`` — the same namespace
    the pushover result view threads through — so the history charts are read
    the way the GUI reads them.
    """
    geometry = {
        "node_tag": np.array([1, 2], dtype=int),
        "node_sap_id": np.array(["10", "20"], dtype=str),
        "node_x": np.zeros(2),
        "node_y": np.zeros(2),
        "node_z": np.array([0.0, 3.0]),
        "frame_eid": np.array([11], dtype=int),
        "frame_sap_id": np.array(["F1"], dtype=str),
        "frame_sec_name": np.array(["UB300"], dtype=str),
        "frame_parent_sap_id": np.array([""], dtype=str),
        "frame_node_i": np.array([1], dtype=int),
        "frame_node_j": np.array([2], dtype=int),
        "static_case_labels": np.array(["Pushover+X-uniform"], dtype=str),
    }
    prefix = "pushover/+X/uniform/"
    data = {
        **geometry,
        prefix + "step": np.array([0, 1], dtype=int),
        prefix + "control_disp": np.array([0.0, 0.1]),
        prefix + "base_shear": np.array([0.0, 5.0]),
        prefix + "frame_sap_id": np.array(["F1"], dtype=str),
        prefix + "frame_mz_i": np.array([[1.0], [2.0]]),
        prefix + "frame_mz_j": np.array([[-1.0], [-2.0]]),
        prefix + "frame_my_i": np.array([[1.5], [3.0]]),
        prefix + "frame_my_j": np.array([[-1.5], [-3.0]]),
        prefix + "node_tag": np.array([1, 2], dtype=int),
        prefix + "node_disp_x": np.array([[0.0, 0.0], [0.1, 0.08]]),
        prefix + "node_disp_y": np.zeros((2, 2)),
        prefix + "node_disp_z": np.zeros((2, 2)),
        "force_unit": np.array(["kN"], dtype=str),
        "length_unit": np.array(["m"], dtype=str),
    }
    return NpzResultsRepository(data)


def test_has_pushover_forces_is_the_cheap_pre_check():
    repo = _pushover_repository()
    assert has_pushover_forces(repo, "Pushover+X-uniform") is True
    assert has_pushover_forces(repo, "DEAD") is False
    assert has_pushover_displacements(repo, "Pushover+X-uniform") is True
    assert has_pushover_displacements(repo, "DEAD") is False


def _cyclic_repository():
    """A two-step cyclic archive under ``pushover/X/cyclic/`` (the cyclic view)."""
    geometry = {
        "node_tag": np.array([1, 2], dtype=int),
        "node_sap_id": np.array(["10", "20"], dtype=str),
        "node_x": np.zeros(2),
        "node_y": np.zeros(2),
        "node_z": np.array([0.0, 3.0]),
        "frame_eid": np.array([11], dtype=int),
        "frame_sap_id": np.array(["F1"], dtype=str),
        "frame_sec_name": np.array(["UB300"], dtype=str),
        "frame_parent_sap_id": np.array([""], dtype=str),
        "frame_node_i": np.array([1], dtype=int),
        "frame_node_j": np.array([2], dtype=int),
        "static_case_labels": np.array(["Cyclic-X"], dtype=str),
    }
    prefix = "pushover/X/cyclic/"
    data = {
        **geometry,
        prefix + "step": np.array([0, 1], dtype=int),
        prefix + "control_disp": np.array([0.0, 0.1]),
        prefix + "frame_sap_id": np.array(["F1"], dtype=str),
        prefix + "frame_mz_i": np.array([[1.0], [2.0]]),
        prefix + "frame_mz_j": np.array([[-1.0], [-2.0]]),
        prefix + "node_tag": np.array([1, 2], dtype=int),
        prefix + "node_disp_x": np.array([[0.0, 0.0], [0.1, 0.08]]),
        prefix + "node_disp_y": np.zeros((2, 2)),
        prefix + "node_disp_z": np.zeros((2, 2)),
    }
    return NpzResultsRepository(data)


def test_pushover_case_segment_parses_pushover_and_cyclic():
    assert pushover_case_segment("Pushover+X-uniform") == ("+X", "uniform")
    assert pushover_case_segment("Pushover-Y-mode1") == ("-Y", "mode1")
    assert pushover_case_segment("Cyclic-X") == ("X", "cyclic")
    assert pushover_case_segment("DEAD") is None
    assert pushover_case_segment("Cyclic-") is None


def test_cyclic_case_offers_history_and_hysteresis_charts():
    repo = _cyclic_repository()
    assert has_pushover_forces(repo, "Cyclic-X") is True
    assert has_pushover_displacements(repo, "Cyclic-X") is True
    assert frame_hysteresis_figure(repo, "Cyclic-X", "F1") is not None
    assert node_history_figure(repo, "Cyclic-X", "10") is not None


def test_frame_hysteresis_figure_draws_both_ends():
    figure = frame_hysteresis_figure(_pushover_repository(), "Pushover+X-uniform", "F1")
    assert figure is not None
    ax = figure.axes[0]
    assert ax.get_xlabel() == "Step"
    labels = [t.get_text() for t in ax.get_legend().get_texts()]
    assert labels == ["MZ I-end", "MZ J-end"]


def test_frame_hysteresis_figure_draws_multiple_quantities():
    figure = frame_hysteresis_figure(
        _pushover_repository(), "Pushover+X-uniform", "F1", quantities=("my", "mz")
    )
    assert figure is not None
    labels = [t.get_text() for t in figure.axes[0].get_legend().get_texts()]
    assert labels == ["MY I-end", "MY J-end", "MZ I-end", "MZ J-end"]


def test_frame_hysteresis_figure_returns_none_for_an_unrecorded_member():
    assert frame_hysteresis_figure(_pushover_repository(), "Pushover+X-uniform", "missing") is None
    assert frame_hysteresis_figure(_pushover_repository(), "DEAD", "F1") is None


def test_node_history_figure_draws_one_component():
    figure = node_history_figure(_pushover_repository(), "Pushover+X-uniform", "10")
    assert figure is not None
    assert len(figure.axes[0].lines) == 2  # one data line + the zero axis
    assert figure.axes[0].get_xlabel() == "Step"
    assert node_history_figure(_pushover_repository(), "Pushover+X-uniform", "missing") is None


def _split_repository(*, with_root=True, roots=None):
    """A split member ``1`` with two children ``1-0`` / ``1-1`` (nodes 10→20→30).

    ``fx`` steps ``1 → 2 → 3`` along the member and ``mz`` steps ``4 → 5 → 6``,
    so each child's I- and J-end values identify their position in the chain.
    The J-end values are stored in the action-reaction convention OpenSees
    ``localForces`` uses (``F_j = -F_i`` for a load-free member) — the I-end of
    one child reads as the reaction of the previous one.
    """
    geometry = {
        "node_tag": np.array([1, 2, 3], dtype=int),
        "node_sap_id": np.array(["10", "20", "30"], dtype=str),
        "node_x": np.zeros(3),
        "node_y": np.zeros(3),
        "node_z": np.array([0.0, 1.5, 3.0]),
        "frame_eid": np.array([11, 12], dtype=int),
        "frame_sap_id": np.array(["1-0", "1-1"], dtype=str),
        "frame_sec_name": np.array(["UB300", "UB300"], dtype=str),
        "frame_parent_sap_id": np.array(["1", "1"], dtype=str),
        "frame_node_i": np.array([1, 2], dtype=int),
        "frame_node_j": np.array([2, 3], dtype=int),
        "static_case_labels": np.array(["DEAD"], dtype=str),
    }
    if with_root:
        geometry["frame_root_sap_id"] = np.array(
            roots if roots is not None else ["1", "1"], dtype=str
        )
    data = dict(geometry)
    data.update(
        {
            "forces_coordinate_system": np.array(["local"], dtype=str),
            "force_unit": np.array(["kN"], dtype=str),
            "length_unit": np.array(["m"], dtype=str),
            "static/DEAD/fx_i": np.array([1.0, 2.0]),
            "static/DEAD/fx_j": np.array([-2.0, -3.0]),
            "static/DEAD/mz_i": np.array([4.0, 5.0]),
            "static/DEAD/mz_j": np.array([-5.0, -6.0]),
        }
    )
    return NpzResultsRepository(data)


def test_frame_member_root_names_the_split_root():
    assert frame_member_root(_split_repository(), "1-0") == "1"
    assert frame_member_root(_split_repository(), "1-1") == "1"
    # An unsplit element is its own member.
    assert frame_member_root(_repository(), "F1") == "F1"
    assert frame_member_root(_repository(), "missing") == "missing"


def test_frame_member_elements_walks_the_split_children():
    assert frame_member_elements(_split_repository(), "1-0") == ["1-0", "1-1"]
    assert frame_member_elements(_split_repository(), "1-1") == ["1-0", "1-1"]
    assert frame_member_elements(_repository(), "F1") == ["F1"]


def test_frame_member_elements_falls_back_to_parent_without_root_column():
    # An archive that predates ``frame_root_sap_id`` still groups by parent.
    assert frame_member_elements(_split_repository(with_root=False), "1-0") == ["1-0", "1-1"]


def test_frame_member_elements_resolves_each_empty_root_via_parent():
    # The second child records no root (e.g. an older archive), so its parent
    # must be used instead of dropping it from the whole-member grouping.
    assert frame_member_elements(_split_repository(roots=["1", ""]), "1-0") == ["1-0", "1-1"]


def test_frame_force_report_aggregates_a_whole_member():
    table = frame_force_report(_split_repository(), "DEAD", "1-0", scope="member")

    assert table is not None
    assert table.title == "Member 1 \u00b7 DEAD"
    assert table.rows[0] == ("1-0 I (node 10)", "1", "\u2014", "\u2014", "\u2014", "\u2014", "4")
    assert table.rows[1] == ("1-0 J (node 20)", "-2", "\u2014", "\u2014", "\u2014", "\u2014", "-5")
    assert table.rows[2] == ("1-1 I (node 20)", "2", "\u2014", "\u2014", "\u2014", "\u2014", "5")
    assert table.rows[3] == ("1-1 J (node 30)", "-3", "\u2014", "\u2014", "\u2014", "\u2014", "-6")


def test_frame_report_scopes_offers_the_toggle_only_when_split():
    scopes = frame_report_scopes(_split_repository(), "DEAD", "1-0")
    assert set(scopes) == {"This element", "Whole member"}
    assert scopes["Whole member"].rows[0][0] == "1-0 I (node 10)"

    single = frame_report_scopes(_repository(), "DEAD", "F1")
    assert set(single) == {"This element"}


def test_frame_diagram_figure_draws_the_member_stations():
    figure = frame_diagram_figure(_split_repository(), "DEAD", "1-0", scope="member", quantity="mz")

    assert figure is not None
    assert len(figure.axes) == 1
    lines = figure.axes[0].get_lines()
    # The data line is drawn first, the zero axis second.
    assert list(lines[0].get_ydata()) == [4.0, 5.0, 5.0, 6.0]
    assert list(lines[0].get_xdata()) == [0.0, 1.5, 1.5, 3.0]


def test_frame_diagram_figure_draws_flags() -> None:
    figure = frame_diagram_figure(_split_repository(), "DEAD", "1-0", scope="member", quantity="mz")

    assert figure is not None
    ax = figure.axes[0]
    # Two filled regions — positive (red) and negative (blue) — between the
    # member axis and the section-force curve, plus the dark outline.
    assert len(ax.collections) == 2
    assert list(ax.get_lines()[0].get_ydata()) == [4.0, 5.0, 5.0, 6.0]


def test_frame_diagram_figure_negates_the_j_end_for_all_components() -> None:
    # A load-free member stores its J-end as the reaction pair (``F_j = -F_i``)
    # for every component; the diagram negates it so a constant section force
    # reads as a constant flag, not a false zero crossing.
    repo = _repository()  # F1: fx_i..mz_i = 1..6, fx_j..mz_j = -1..-6
    figure = frame_diagram_figure(repo, "DEAD", "F1", quantity="mz")

    assert figure is not None
    lines = figure.axes[0].get_lines()
    # mz_i = 6, mz_j = -6 → negated J-end reads 6, so the flag is constant.
    assert list(lines[0].get_ydata()) == [6.0, 6.0]


def test_frame_diagram_figure_returns_none_for_an_unrecorded_quantity():
    # "F1" carries no forces when ``with_forces=False``.
    assert frame_diagram_figure(_repository(with_forces=False), "DEAD", "F1") is None


def test_the_frame_table_gates_sub_cutoff_residuals() -> None:
    # The frame end-force table (the "Report end forces…" dialog) zeroes a
    # sub-cutoff residual; a real value passes through unchanged.
    repo = _repository()
    repo._data["static/DEAD/mz_i"] = np.array([1e-9])
    repo._data["static/DEAD/mz_j"] = np.array([-1e-9])

    table = frame_force_report(repo, "DEAD", "F1")

    assert table.rows[0][6] == "0"  # mz I-end gated
    assert table.rows[1][6] == "0"  # mz J-end gated
    assert table.rows[0][1] == "1"  # fx = 1 kN is above the cutoff


def test_node_and_area_tables_are_not_gated() -> None:
    # The cutoff is scoped to the frame end-force tables; the node and area
    # reports still show their recorded values verbatim.
    node_repo = _node_repository()
    node_repo._data["static/DEAD/node_dx"] = np.array([1e-12])
    node = node_report(node_repo, "DEAD", "10")
    assert node.rows[0][0] == "1e-12"  # dx, uncut

    area_repo = _area_repository()
    values = [1.0] * 24
    values[0] = 1e-9  # corner 1 Fx
    area_repo._data["static/DEAD/shell_corner_forces"] = np.array([values])
    area = area_report(area_repo, "DEAD", "A1")
    assert area.rows[0][1] == "1e-09"  # corner 1 Fx, uncut


def test_the_diagram_snaps_sub_cutoff_residuals_to_zero() -> None:
    repo = _repository()
    repo._data["static/DEAD/mz_i"] = np.array([1e-9])
    repo._data["static/DEAD/mz_j"] = np.array([-1e-9])

    figure = frame_diagram_figure(repo, "DEAD", "F1", quantity="mz")

    assert figure is not None
    assert list(figure.axes[0].get_lines()[0].get_ydata()) == [0.0, 0.0]


def test_component_cutoffs_scale_with_the_model_units() -> None:
    from fea_toolkit.gui.controllers.object_report import (
        _component_cutoff,
        _force_cutoff,
        _moment_cutoff,
    )

    # kN-m model: 1 mN → 1e-6 kN, 1 mN·m → 1e-6 kN·m.
    assert _force_cutoff(_repository()) == pytest.approx(1e-6)
    assert _moment_cutoff(_repository()) == pytest.approx(1e-6)
    # Force vs moment components route to the right cutoff.
    assert _component_cutoff(_repository(), "fx") == pytest.approx(1e-6)
    assert _component_cutoff(_repository(), "mz") == pytest.approx(1e-6)

    # N-mm model: the same SI magnitudes, in their own units.
    n_mm = NpzResultsRepository(
        {
            "force_unit": np.array(["N"], dtype=str),
            "length_unit": np.array(["mm"], dtype=str),
        }
    )
    assert _force_cutoff(n_mm) == pytest.approx(1e-3)  # 1 mN in N
    assert _moment_cutoff(n_mm) == pytest.approx(1.0)  # 1 mN·m in N·mm


def test_force_unit_label_joins_the_recorded_units():
    assert force_unit_label(_repository()) == "F: kN · M: kN·m"


def test_force_unit_label_is_empty_when_units_are_unrecorded():
    repo = NpzResultsRepository({"node_tag": np.array([1], dtype=int)})
    assert force_unit_label(repo) == ""


def _node_repository(*, with_rotations=True):
    """A one-node archive whose node ``10`` carries a six-DOF displacement.

    Rotations ``{0.001, 0.002, 0.003}`` distinguish the rotational columns from
    the translational ones, so a mis-mapped component fails an equality rather
    than landing on a plausible zero.
    """
    data = {
        "node_tag": np.array([1], dtype=int),
        "node_sap_id": np.array(["10"], dtype=str),
        "node_x": np.zeros(1),
        "node_y": np.zeros(1),
        "node_z": np.zeros(1),
        "static_case_labels": np.array(["DEAD"], dtype=str),
        "length_unit": np.array(["m"], dtype=str),
        "static/DEAD/node_dx": np.array([0.01]),
        "static/DEAD/node_dy": np.array([0.02]),
        "static/DEAD/node_dz": np.array([0.03]),
    }
    if with_rotations:
        data.update(
            {
                "static/DEAD/node_rx": np.array([0.001]),
                "static/DEAD/node_ry": np.array([0.002]),
                "static/DEAD/node_rz": np.array([0.003]),
            }
        )
    return NpzResultsRepository(data)


def test_node_report_builds_six_displacements():
    table = node_report(_node_repository(), "DEAD", "10")

    assert table is not None
    assert table.title == "Node 10 \u00b7 DEAD"
    assert table.columns == ("Dx", "Dy", "Dz", "Rx", "Ry", "Rz")
    assert table.rows == (("0.01", "0.02", "0.03", "0.001", "0.002", "0.003"),)


def test_node_report_returns_none_without_rotations():
    # A translations-only case (e.g. a mode shape) has no six-DOF report.
    assert node_report(_node_repository(with_rotations=False), "DEAD", "10") is None
    # An unrecorded node reports nothing rather than fabricating zeros.
    assert node_report(_node_repository(), "DEAD", "missing") is None


def _reaction_repository(*, with_reactions=True):
    """A two-node archive whose support node ``10`` carries six reactions.

    Node ``20`` has no reaction, so a report for it returns ``None`` — the
    "not a support" case that keeps the menu action off non-support nodes.
    """
    data = {
        "node_tag": np.array([1, 2], dtype=int),
        "node_sap_id": np.array(["10", "20"], dtype=str),
        "node_x": np.zeros(2),
        "node_y": np.zeros(2),
        "node_z": np.zeros(2),
        "static_case_labels": np.array(["DEAD"], dtype=str),
        "force_unit": np.array(["kN"], dtype=str),
        "length_unit": np.array(["m"], dtype=str),
    }
    if with_reactions:
        data.update(
            {
                "static/DEAD/reaction_node_sap_id": np.array(["10"], dtype=str),
                "static/DEAD/reaction_fx": np.array([100.0]),
                "static/DEAD/reaction_fy": np.array([-20.0]),
                "static/DEAD/reaction_fz": np.array([800.0]),
                "static/DEAD/reaction_mx": np.array([1.0]),
                "static/DEAD/reaction_my": np.array([2.0]),
                "static/DEAD/reaction_mz": np.array([3.0]),
            }
        )
    return NpzResultsRepository(data)


def test_node_reaction_report_builds_six_components():
    table = node_reaction_report(_reaction_repository(), "DEAD", "10")

    assert table is not None
    assert table.title == "Node 10 \u00b7 DEAD"
    assert table.columns == ("Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows == (("100", "-20", "800", "1", "2", "3"),)


def test_node_reaction_report_returns_none_for_a_non_support_node():
    # Node 20 has no recorded reaction — the menu omits the action.
    assert node_reaction_report(_reaction_repository(), "DEAD", "20") is None
    # A case with no reactions at all reports nothing either.
    assert node_reaction_report(_reaction_repository(with_reactions=False), "DEAD", "10") is None


def test_length_unit_label_reads_the_length_unit():
    assert length_unit_label(_node_repository()) == "m"


def test_node_units_label_distinguishes_translations_and_rotations():
    assert node_units_label(_node_repository()) == "D: m · R: rad"


def test_node_units_label_falls_back_to_radians_without_a_length_unit():
    repo = NpzResultsRepository({"node_tag": np.array([1], dtype=int)})
    assert node_units_label(repo) == "R: rad"


def _area_repository(*, with_corner_forces=True):
    """A one-quad archive whose area ``A1`` has corner nodes 10/20/30/40.

    The 24-entry corner-force vector is ``corner*100 + component + 1``, so each
    corner's row is distinguishable by its hundreds digit.
    """
    data = {
        "node_tag": np.array([1, 2, 3, 4], dtype=int),
        "node_sap_id": np.array(["10", "20", "30", "40"], dtype=str),
        "node_x": np.array([0.0, 4.0, 4.0, 0.0]),
        "node_y": np.array([0.0, 0.0, 4.0, 4.0]),
        "node_z": np.zeros(4),
        "shell_eid": np.array([11], dtype=int),
        "shell_sap_id": np.array(["A1"], dtype=str),
        "shell_node_1": np.array([1], dtype=int),
        "shell_node_2": np.array([2], dtype=int),
        "shell_node_3": np.array([3], dtype=int),
        "shell_node_4": np.array([4], dtype=int),
        "static_case_labels": np.array(["DEAD"], dtype=str),
        "force_unit": np.array(["kN"], dtype=str),
        "length_unit": np.array(["m"], dtype=str),
    }
    if with_corner_forces:
        values = [corner * 100.0 + component + 1 for corner in range(4) for component in range(6)]
        data["static/DEAD/shell_corner_sap_id"] = np.array(["A1"], dtype=str)
        data["static/DEAD/shell_corner_forces"] = np.array([values])
    return NpzResultsRepository(data)


def test_area_report_builds_four_corner_rows():
    table = area_report(_area_repository(), "DEAD", "A1")

    assert table is not None
    assert table.title == "Area A1 \u00b7 DEAD"
    assert table.columns == ("Corner", "Fx", "Fy", "Fz", "Mx", "My", "Mz")
    assert table.rows[0] == ("Corner 1 (node 10)", "1", "2", "3", "4", "5", "6")
    assert table.rows[3] == ("Corner 4 (node 40)", "301", "302", "303", "304", "305", "306")


def test_area_report_returns_none_without_corner_forces():
    # A frame-only (or loads-only) case records no corner forces.
    assert area_report(_area_repository(with_corner_forces=False), "DEAD", "A1") is None
    # An unrecorded area reports nothing rather than fabricating zeros.
    assert area_report(_area_repository(), "DEAD", "missing") is None
