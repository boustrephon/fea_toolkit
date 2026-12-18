"""``io/npz_writer`` — assembling a results archive, with or without a file.

The seam this pins: :func:`results_arrays` returns the archive as a plain
``{name: ndarray}`` dict, so results can be **viewed without being written**.
``write_results_npz`` is the same dict plus a save, which is what keeps the two
from drifting into two different archive layouts.
"""

import numpy as np
import pytest

from examples.sample_model import make_sample_model
from fea_toolkit.io.results_repository import NpzResultsRepository

_FORCE_COMPONENTS = ("fx", "fy", "fz", "mx", "my", "mz")


def _static_results(md) -> dict:
    """A one-case static payload in the shape the collectors expect.

    Values are distinguishable (100·component + end offset + element index) so a
    mis-mapped array would fail an equality rather than land on a plausible
    zero, and the force arrays are component-keyed — the shape
    ``AnalysisBuilder.static_element_force_arrays()`` produces.
    """
    tags = sorted(node.node_tag for node in md.nodes.values())
    n_frames = len(md.frame_elements)
    forces = {}
    for number, component in enumerate(_FORCE_COMPONENTS):
        for offset, end in ((0, "i"), (50, "j")):
            forces[f"{component}_{end}"] = [
                100.0 * number + offset + index for index in range(n_frames)
            ]
    return {
        "DEAD": {
            "nodal_displacements": dict.fromkeys(tags, (0.001, 0.0, 0.0, 0.0, 0.0, 0.0)),
            "element_forces": forces,
        }
    }


def test_the_assembled_arrays_serve_a_repository_with_no_file():
    """The point of the seam: a view needs the dict, not an archive.

    Every accessor a results view uses must work off the in-memory arrays —
    cases, their metadata, the display geometry, displacements and end forces —
    because that is what lets the GUI show a result it never wrote.
    """
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    arrays = results_arrays(md, static_results=_static_results(md))
    repository = NpzResultsRepository(arrays)

    assert repository.cases() == ["DEAD"]
    assert repository.geometry_counts()["n_nodes"] == len(md.nodes)
    model = repository.as_model()
    assert len(model.nodes) == len(md.nodes)
    assert len(model.frame_elements) == len(md.frame_elements)

    assert repository.has_displacements("DEAD") is True
    assert repository.has_forces("DEAD") is True
    displacements = repository.nodal_displacements("DEAD")
    assert set(displacements) == set(model.nodes)
    assert displacements["1"][0] == pytest.approx(0.001)
    assert set(repository.element_forces("DEAD")) == set(model.frame_elements)


def test_case_metadata_travels_with_the_in_memory_arrays():
    """``group`` / ``family`` / ``coords`` are part of the same dict, not the file."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    arrays = results_arrays(
        md,
        static_results=_static_results(md),
        case_meta={"DEAD": {"group": "DEAD", "family": "single", "coords": ""}},
    )

    assert NpzResultsRepository(arrays).case_meta("DEAD")["group"] == "DEAD"


def test_writing_is_the_same_arrays_plus_a_save(tmp_path):
    """``write_results_npz`` must not assemble its own archive.

    Compared array by array, so a future edit that adds a key (or changes one)
    on only one of the two paths fails here rather than in a consumer.
    """
    from fea_toolkit.io.npz_reader import read_results
    from fea_toolkit.io.npz_writer import results_arrays, write_results_npz

    md = make_sample_model()
    static = _static_results(md)
    path = write_results_npz(str(tmp_path / "results.npz"), md, static_results=static)

    written = read_results(path)
    assembled = results_arrays(md, static_results=static)

    assert set(written) == set(assembled)
    for name, value in assembled.items():
        if name == "created":  # a timestamp, by definition different
            continue
        assert np.array_equal(written[name], value), name


def test_a_non_local_coordinate_system_is_refused():
    """The archive records element-local forces; anything else must not be claimed."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    with pytest.raises(ValueError, match="forces_coordinate_system"):
        results_arrays(md, static_results=_static_results(md), forces_coordinate_system="global")


def test_saving_an_assembled_dict_round_trips_it(tmp_path):
    """``save_results_arrays`` writes the dict it is handed — the P27/I4 seam.

    A caller that already holds the arrays (the GUI's ``Analysis ▸ Run``)
    persists through the same function ``write_results_npz`` ends in, so the two
    can never write two different layouts.
    """
    from fea_toolkit.io.npz_reader import read_results
    from fea_toolkit.io.npz_writer import results_arrays, save_results_arrays

    md = make_sample_model()
    arrays = results_arrays(md, static_results=_static_results(md))

    path = save_results_arrays(str(tmp_path / "saved.npz"), arrays)
    written = read_results(path)

    assert set(written) == set(arrays)
    for name, value in arrays.items():
        if name == "created":  # a timestamp, by definition different
            continue
        assert np.array_equal(written[name], value), name


def test_saving_what_a_repository_serves_round_trips_a_case(tmp_path):
    """A repository's bundle, written back out, has to read back as a case."""
    from fea_toolkit.io.npz_writer import results_arrays, save_results_arrays

    md = make_sample_model()
    repository = NpzResultsRepository(results_arrays(md, static_results=_static_results(md)))

    path = save_results_arrays(str(tmp_path / "again.npz"), repository.to_arrays())

    assert NpzResultsRepository(path).cases() == ["DEAD"]


# ── Node keying: the mesh's derived ids are labels, not numbers ─────────


def _model_with_a_derived_node():
    """The sample model plus one node whose id a meshed model would produce.

    A split/meshed model's derived node ids are strings like ``"5_af_0_1"``,
    which is what ``int(key)`` choked on when displacements were sorted.
    """
    from fea_toolkit.model.sap_data import Node

    md = make_sample_model()
    md.nodes["5_af_0_1"] = Node(node_id="5_af_0_1", node_tag=999, x=1.0, y=0.0, z=5.0)
    return md


def test_a_derived_node_id_does_not_break_the_displacement_arrays():
    """Displacement keyed by node **id** (what the runner produces) aligns.

    The arrays are written in the geometry's node order and read index-wise, so
    they must never be ordered by parsing the key as a number.
    """
    from fea_toolkit.io.npz_writer import results_arrays

    md = _model_with_a_derived_node()
    order = list(md.nodes)
    disp = {nid: (0.1 * (index + 1), 0.0, 0.0) for index, nid in enumerate(order)}

    arrays = results_arrays(md, static_results={"DEAD": {"nodal_displacements": disp}})

    assert arrays["static/DEAD/node_dx"].tolist() == [0.1 * (i + 1) for i in range(len(order))]


def test_tag_keyed_displacement_still_resolves():
    """Hand-built payloads key by tag — both keyings have to work."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = _model_with_a_derived_node()
    disp = {nd.node_tag: (float(nd.node_tag), 0.0, 0.0) for nd in md.nodes.values()}

    arrays = results_arrays(md, static_results={"DEAD": {"nodal_displacements": disp}})

    assert arrays["static/DEAD/node_dx"].tolist() == [
        float(nd.node_tag) for nd in md.nodes.values()
    ]


def test_six_dof_displacements_write_the_rotational_arrays():
    """A 6-DOF displacement dict writes ``node_rx``/``ry``/``rz`` in node order."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    order = list(md.nodes)
    disp = {
        nid: (0.0, 0.0, 0.0, 0.1 * (index + 1), 0.2 * (index + 1), 0.3 * (index + 1))
        for index, nid in enumerate(order)
    }

    arrays = results_arrays(md, static_results={"DEAD": {"nodal_displacements": disp}})

    assert arrays["static/DEAD/node_rx"].tolist() == [0.1 * (i + 1) for i in range(len(order))]
    assert arrays["static/DEAD/node_ry"].tolist() == [0.2 * (i + 1) for i in range(len(order))]
    assert arrays["static/DEAD/node_rz"].tolist() == [0.3 * (i + 1) for i in range(len(order))]

    # A translations-only dict omits the rotational arrays.
    translations_only = dict.fromkeys(order, (0.0, 0.0, 0.0))
    arrays2 = results_arrays(
        md, static_results={"DEAD": {"nodal_displacements": translations_only}}
    )
    assert "static/DEAD/node_rx" not in arrays2


def test_per_case_shell_corner_forces_flow_through_the_in_memory_arrays():
    """A case's corner forces become ``static/<case>/shell_corner_*`` arrays."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    corner = {"A1": {"forces": [float(i + 1) for i in range(24)]}}
    arrays = results_arrays(md, static_results={"DEAD": {"shell_corner_forces": corner}})

    assert arrays["static/DEAD/shell_corner_sap_id"].tolist() == ["A1"]
    assert arrays["static/DEAD/shell_corner_forces"].shape == (1, 24)
    assert arrays["static/DEAD/shell_corner_forces"][0, 0] == 1.0
    assert arrays["static/DEAD/shell_corner_forces"][0, 23] == 24.0


def test_per_case_reactions_flow_through_the_in_memory_arrays():
    """A case's node reactions become ``static/<case>/reaction_*`` arrays."""
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    reactions = {"24": {"fx": 1.0, "fy": 2.0, "fz": 3.0, "mx": 4.0, "my": 5.0, "mz": 6.0}}
    arrays = results_arrays(md, static_results={"DEAD": {"reactions": reactions}})

    assert arrays["static/DEAD/reaction_node_sap_id"].tolist() == ["24"]
    assert arrays["static/DEAD/reaction_fx"].tolist() == [1.0]
    assert arrays["static/DEAD/reaction_fy"].tolist() == [2.0]
    assert arrays["static/DEAD/reaction_fz"].tolist() == [3.0]
    assert arrays["static/DEAD/reaction_mx"].tolist() == [4.0]
    assert arrays["static/DEAD/reaction_my"].tolist() == [5.0]
    assert arrays["static/DEAD/reaction_mz"].tolist() == [6.0]


def test_per_case_shell_forces_flow_through_the_in_memory_arrays():
    """A case's shell resultants become ``static/<case>/shell_*`` arrays.

    The shell overlay reads them through the repository's ``shell_forces``, so
    the in-memory seam must carry them the same way it carries frame end
    forces — no file, no ``AnalysisBuilder``.
    """
    from fea_toolkit.io.npz_writer import results_arrays

    md = make_sample_model()
    shell_forces = {
        "A1": {
            "elem_tag": 11,
            "sec_name": "Slab",
            "fx": 1.0,
            "fy": 2.0,
            "fxy": 3.0,
            "mx": 4.0,
            "my": 5.0,
            "mxy": 6.0,
        },
        "A2": {
            "elem_tag": 12,
            "sec_name": "Slab",
            "fx": 7.0,
            "fy": 8.0,
            "fxy": 9.0,
            "mx": 10.0,
            "my": 11.0,
            "mxy": 12.0,
        },
    }
    arrays = results_arrays(md, static_results={"DEAD": {"shell_forces": shell_forces}})

    assert arrays["static/DEAD/shell_sap_id"].tolist() == ["A1", "A2"]
    assert arrays["static/DEAD/shell_fx"].tolist() == [1.0, 7.0]
    assert arrays["static/DEAD/shell_mxy"].tolist() == [6.0, 12.0]

    repository = NpzResultsRepository(arrays)
    assert repository.has_shell_forces("DEAD") is True
    assert repository.shell_forces("DEAD")["A2"]["mxy"] == 12.0


def test_rs_shell_forces_write_and_validate(tmp_path):
    """``rs_shell_forces`` writes the optional ``rs/shell_*`` block and validates.

    The RS shell block is self-indexed by ``rs/shell_sap_id`` and combined with
    the rule named by ``rs/shell_combination``; ``validate_arrays`` treats it as
    an optional sub-block of the ``rs`` stage (it requires ``rs_results``).
    """
    from fea_toolkit.io.results_schema import validate_arrays
    from fea_toolkit.io.unified_writer import collect_rs_shell_force_arrays, write_results

    md = make_sample_model()
    rs_shell = {
        "shell_results": [
            {"shell_id": "A1", "fx": 1.0, "fy": 2.0, "fxy": 3.0, "mx": 4.0, "my": 5.0, "mxy": 6.0},
            {
                "shell_id": "A2",
                "fx": 7.0,
                "fy": 8.0,
                "fxy": 9.0,
                "mx": 10.0,
                "my": 11.0,
                "mxy": 12.0,
            },
        ],
        "combination": "cqc",
        "direction": "X",
    }
    arrays = collect_rs_shell_force_arrays(rs_shell)
    assert arrays["rs/shell_sap_id"].tolist() == ["A1", "A2"]
    assert arrays["rs/shell_fx"].tolist() == [1.0, 7.0]
    assert arrays["rs/shell_mxy"].tolist() == [6.0, 12.0]
    assert arrays["rs/shell_combination"].tolist() == ["cqc"]
    assert arrays["rs/shell_direction"].tolist() == ["X"]

    def _rs(direction_label):
        return {
            "modal_periods": [1.0, 0.5, 0.25],
            "spectral_accels": [0.4, 0.3, 0.2],
            "effective_masses": [10.0, 5.0, 2.0],
            "modal_base_shear": [4.0, 3.0, 2.0],
            "base_shear_cqc": 5.0,
            "base_shear_srss": 5.4,
            "base_shear_total": 5.0,
            "base_moment_cqc": 20.0,
            "base_moment_srss": 21.0,
            "roof_disp_cqc": 0.02,
            "roof_disp_srss": 0.021,
        }

    node_tags = sorted(node.node_tag for node in md.nodes.values())
    mode_shapes = {0: dict.fromkeys(node_tags, (0.001, 0.0, 0.0))}

    path = write_results(
        str(tmp_path / "rs_shell.npz"),
        model=md,
        modal_result={"periods": [1.0, 0.5, 0.25]},
        mode_shapes=mode_shapes,
        rs_results={"rs_x": _rs("x"), "rs_y": _rs("y")},
        rs_shell_forces=rs_shell,
    )
    with np.load(path, allow_pickle=False) as data:
        messages = validate_arrays(dict(data))
    errors = [m for m in messages if not m.startswith("[WARN]")]
    assert not errors, f"validation errors: {errors}"


def test_single_record_ida_round_trips(tmp_path):
    """A generic ``run_ida`` result persists and re-reads under the v5 ida block."""
    from fea_toolkit.io.npz_reader import read_results_npz
    from fea_toolkit.io.npz_writer import collect_single_ida_arrays, write_results_npz
    from fea_toolkit.io.results_schema import ida_record_names, validate_arrays

    result = {
        "record": "gm/record.txt",
        "intensities": [0.5, 1.0, 2.0],
        "drifts": [0.01, 0.02, 0.05],
        "converged": [True, True, False],
        "collapse_intensity": 2.0,
        "collapse_criterion": "nonconvergence",
        "collapse_drift": 0.10,
        "drift_measure": "interstorey_d_max",
        "T1": 1.0,
        "Sa_T1_g": 0.4,
    }
    arrays = collect_single_ida_arrays(result)
    # The record id is the file stem, sanitised of the path.
    assert arrays["ida/record_id"].tolist() == ["record"]
    assert arrays["ida/record/scale"].tolist() == [0.5, 1.0, 2.0]
    assert arrays["ida/record/drift_measure"].item() == "interstorey_d_max"
    assert arrays["ida/record/Sa_T1_g"].item() == 0.4
    assert arrays["ida/record/source"].item() == "gm/record.txt"
    # collapse capacity = collapse_scale × Sa_T1_g = 2.0 × 0.4.
    assert arrays["ida/collapse_Sa_T1_g"].tolist() == [0.8]
    assert arrays["ida/collapse_Sa_T1_gamma"].tolist() == [0.8]
    assert arrays["ida/T1"].item() == 1.0

    md = make_sample_model()
    path = write_results_npz(str(tmp_path / "ida.npz"), md, ida_results=result)
    data = read_results_npz(path)
    assert ida_record_names(data) == ["record"]
    messages = validate_arrays(data)
    errors = [m for m in messages if not m.startswith("[WARN]")]
    assert not errors, f"validation errors: {errors}"


def test_single_record_ida_collects_the_collapse_transient_block():
    """The retained collapse-rung history is written under ``transient/ida_<record>/``."""
    from fea_toolkit.io.npz_writer import collect_ida_transient_arrays

    result = {
        "record": "gm/record.txt",
        "transient": {
            "times": np.linspace(0.0, 1.0, 11),
            "base_shear": np.zeros(11),
            "direction": "X",
            "displacements": {1: np.zeros((11, 3)), 2: np.zeros((11, 3))},
            "converged_steps": 9,
        },
    }
    arrays = collect_ida_transient_arrays(result)
    assert "transient/ida_record/time" in arrays
    assert arrays["transient/ida_record/node_tag"].tolist() == [1, 2]
    assert arrays["transient/ida_record/converged_steps"].item() == 9


def test_single_record_ida_archive_stamps_both_ida_and_transient(tmp_path):
    """An IDA archive with a retained transient carries both analysis kinds."""
    from fea_toolkit.io.npz_writer import write_results_npz

    result = {
        "record": "gm/record.txt",
        "intensities": [0.5, 1.0, 2.0],
        "drifts": [0.01, 0.02, 0.05],
        "converged": [True, True, False],
        "collapse_intensity": 2.0,
        "collapse_criterion": "nonconvergence",
        "drift_measure": "interstorey_d_max",
        "transient": {
            "times": np.linspace(0.0, 1.0, 11),
            "base_shear": np.zeros(11),
            "direction": "X",
            "displacements": {1: np.zeros((11, 3))},
        },
    }
    path = write_results_npz(str(tmp_path / "ida.npz"), make_sample_model(), ida_results=result)
    with np.load(path, allow_pickle=False) as z:
        types = [str(t) for t in z["analysis_types"]]
        assert "ida" in types
        assert "transient" in types
        assert "transient/ida_record/time" in z.files
