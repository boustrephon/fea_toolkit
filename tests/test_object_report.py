"""The object-report controller: frame and node result tables, Qt-free.

Builds a results archive as a plain dict and reads it back through
:class:`~fea_toolkit.io.results_repository.NpzResultsRepository` — the same seam
the GUI dialog uses — so the report's rows are asserted without the ``[gui]``
extra.
"""

import numpy as np

from fea_toolkit.gui.controllers.object_report import (
    area_report,
    force_unit_label,
    frame_force_report,
    length_unit_label,
    node_report,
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


def test_force_unit_label_joins_the_recorded_units():
    assert force_unit_label(_repository()) == "kN \u00b7 m"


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


def test_length_unit_label_reads_the_length_unit():
    assert length_unit_label(_node_repository()) == "m"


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
