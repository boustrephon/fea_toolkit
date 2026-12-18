"""The results repository: one NumPy-typed seam over whatever holds results.

Qt-free and independent of OpenSees: the archive below is written with numpy
alone, which is the point — a repository reads a *format*, not a model.
"""

import numpy as np
import pytest


@pytest.fixture()
def archive(tmp_path):
    """A minimal results archive: geometry plus two static cases."""
    path = tmp_path / "results.npz"
    np.savez_compressed(
        path,
        node_tag=np.array([1, 2, 3], dtype=int),
        node_x=np.array([0.0, 5.0, 10.0]),
        node_y=np.zeros(3),
        node_z=np.zeros(3),
        frame_eid=np.array([1, 2], dtype=int),
        frame_node_i=np.array([1, 2], dtype=int),
        frame_node_j=np.array([2, 3], dtype=int),
        static_case_labels=np.array(["DEAD", "COMB1"], dtype=str),
        static_case_group=np.array(["DEAD", "COMB1"], dtype=str),
        static_case_family=np.array(["static", "static"], dtype=str),
        static_case_coords=np.array(["0", "1"], dtype=str),
        **{
            "static/DEAD/node_dx": np.zeros(3),
            "static/DEAD/fx_i": np.array([0.0, 0.0]),
            "static/COMB1/node_dx": np.ones(3),
            "static/COMB1/fx_i": np.array([1.0, 2.0]),
        },
    )
    return path


def test_the_cases_and_their_metadata_come_from_explicit_columns(archive):
    """``group`` / ``family`` / ``coords`` are columns, not name-mangled keys."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    repo = NpzResultsRepository(archive)

    assert repo.cases() == ["DEAD", "COMB1"]
    assert repo.case_meta("DEAD")["group"] == "DEAD"
    assert repo.case_meta("COMB1")["coords"] == "1"
    assert repo.case_meta("no-such-case") == {}


def test_arrays_for_a_case_strips_the_case_prefix(archive):
    """A caller asks for a case, not for ``static/<case>/...`` keys."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    repo = NpzResultsRepository(archive)
    arrays = repo.arrays_for("COMB1")

    assert set(arrays) == {"node_dx", "fx_i"}
    assert arrays["fx_i"].tolist() == [1.0, 2.0]


def test_display_geometry_is_geometry_not_results(archive):
    """Geometry is the schema's geometry key set — never the result arrays."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    geometry = NpzResultsRepository(archive).display_geometry()

    assert {"node_tag", "node_x", "frame_node_i"} <= set(geometry)
    assert not [name for name in geometry if name.startswith("static/")]


def test_table_returns_named_columns(archive):
    """Analytics asks for columns by name; the backend decides how to get them."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    columns = NpzResultsRepository(archive).table("node_x", "frame_eid")

    assert columns["node_x"].tolist() == [0.0, 5.0, 10.0]
    assert columns["frame_eid"].tolist() == [1, 2]


def test_an_unknown_column_is_reported(archive):
    """A typo is an error, not a silently empty result."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    with pytest.raises(KeyError, match="unknown column"):
        NpzResultsRepository(archive).table("node_x", "no_such_array")


def _geometry() -> dict:
    """Geometry arrays for a split member plus a triangular panel.

    Nothing here is a model: these are the arrays an archive carries, which is
    exactly what :func:`mesh_model_from_geometry` rebuilds a display model from.
    """
    return {
        "node_tag": np.array([1, 2, 3], dtype=int),
        "node_sap_id": np.array(["1", "2", "3"], dtype=str),
        "node_x": np.zeros(3),
        "node_y": np.zeros(3),
        "node_z": np.array([0.0, 10.0, 20.0]),
        "frame_eid": np.array([1, 2, 3, 4], dtype=int),
        "frame_sap_id": np.array(["1", "1-0", "1-1", "2"], dtype=str),
        "frame_sec_name": np.array(["UB300"] * 4, dtype=str),
        "frame_parent_sap_id": np.array(["", "1", "1", ""], dtype=str),
        "frame_node_i": np.array([1, 1, 2, 2], dtype=int),
        "frame_node_j": np.array([3, 2, 3, 3], dtype=int),
        "shell_eid": np.array([11], dtype=int),
        "shell_sap_id": np.array(["A1"], dtype=str),
        "shell_sec_name": np.array(["Slab"], dtype=str),
        "shell_parent_sap_id": np.array([""], dtype=str),
        "shell_node_1": np.array([1], dtype=int),
        "shell_node_2": np.array([2], dtype=int),
        "shell_node_3": np.array([3], dtype=int),
        "shell_node_4": np.array([0], dtype=int),  # a triangle stores a blank corner
    }


class TestModelFromGeometry:
    """An archive rebuilds a *display* model, so a view needs no ``.s2k``."""

    def test_it_rebuilds_the_drawable_model(self):
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        md = mesh_model_from_geometry(_geometry())

        assert sorted(md.nodes) == ["1", "2", "3"]
        assert md.nodes["3"].z == 20.0
        assert sorted(md.frame_elements) == ["1", "1-0", "1-1", "2"]
        # Connectivity is stored as node *tags*, and comes back as SAP labels.
        assert md.frame_elements["1-0"].node_i == "1"
        assert md.frame_elements["1-0"].node_j == "2"
        assert md.frame_assignments["1-0"] == "UB300"

    def test_it_rebuilds_the_split_hierarchy(self):
        """Parents and children are recovered, so the model collapses like the real one."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        md = mesh_model_from_geometry(_geometry())

        assert md.frame_elements["1"].inactive is True
        assert md.frame_elements["1"].child_ids == ["1-0", "1-1"]
        assert md.frame_elements["1-0"].parent_id == "1"
        assert md.frame_elements["2"].inactive is False

    def test_a_triangle_stored_with_a_blank_corner_keeps_three_nodes(self):
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        md = mesh_model_from_geometry(_geometry())

        assert md.area_elements["A1"].node_ids == ["1", "2", "3"]
        assert md.area_assignments["A1"] == "Slab"

    def test_an_element_without_geometry_is_skipped(self):
        """A dangling connectivity reference is dropped, not drawn at the origin."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        geometry = _geometry()
        geometry["frame_node_j"] = np.array([3, 2, 3, 99], dtype=int)

        md = mesh_model_from_geometry(geometry)

        assert "2" not in md.frame_elements
        assert "1" in md.frame_elements

    def test_sections_can_be_attached_for_consistent_colouring(self):
        """A results view can carry the source model's section definitions."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        sentinel_sections = {"UB300": object(), "Slab": object()}
        md = mesh_model_from_geometry(_geometry(), sections=sentinel_sections)

        assert set(md.sections) == {"UB300", "Slab"}
        # Without the argument an archive carries names, not definitions.
        assert mesh_model_from_geometry(_geometry()).sections == {}

    def test_restraints_can_be_attached_for_support_symbols(self):
        """A results view can carry the source model's supports."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry

        sentinel_restraints = {"1": object()}
        md = mesh_model_from_geometry(_geometry(), restraints=sentinel_restraints)

        assert set(md.restraints) == {"1"}
        # Without the argument an archive carries no supports.
        assert mesh_model_from_geometry(_geometry()).restraints == {}

    def test_the_rebuilt_model_agrees_with_the_reported_counts(self):
        """``as_model`` and ``geometry_counts`` must not disagree about size."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        geometry = _geometry()
        repository = NpzResultsRepository(geometry)
        model = repository.as_model()
        counts = repository.geometry_counts()

        assert len(model.nodes) == counts["n_nodes"]
        assert len(model.frame_elements) == counts["n_frames"]
        assert len(model.area_elements) == counts["n_shells"]


def test_is_results_archive_recognises_the_unified_schema(archive):
    """The sniff lives in the reader, so consumers never call ``np.load``."""
    from fea_toolkit.io.npz_reader import is_results_archive

    assert is_results_archive(archive) is True


def test_is_results_archive_rejects_another_npz(tmp_path):
    """An archive of somebody else's arrays is not a results file."""
    import numpy as np

    from fea_toolkit.io.npz_reader import is_results_archive

    path = tmp_path / "other.npz"
    np.savez_compressed(path, something=np.zeros(3))

    assert is_results_archive(path) is False


def test_an_hdf5_path_is_treated_as_unified(tmp_path):
    """Stage files share the container, so the extension decides — no file read."""
    from fea_toolkit.io.npz_reader import is_results_archive

    assert is_results_archive(tmp_path / "model.h5") is True


def test_geometry_counts_come_from_the_array_shapes(archive):
    """Counts without converting anything — the same discipline as the model store."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    assert NpzResultsRepository(archive).geometry_counts() == {
        "n_nodes": 3,
        "n_frames": 2,
        "n_shells": 0,
    }


def test_geometry_counts_of_an_empty_archive_are_zero():
    """A missing block reads as zero, never an error — archives vary by analysis."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    assert NpzResultsRepository({}).geometry_counts() == {
        "n_nodes": 0,
        "n_frames": 0,
        "n_shells": 0,
    }


def test_a_repository_can_be_backed_by_a_plain_dict():
    """The seam does not require a file — a caller may already hold the arrays."""
    from fea_toolkit.io.results_repository import NpzResultsRepository, ResultsRepository

    repo = NpzResultsRepository({"node_x": np.zeros(2)})

    assert isinstance(repo, ResultsRepository)
    assert repo.path == ""
    assert len(repo) == 1
    assert repo.get("node_x").tolist() == [0.0, 0.0]
    assert repo.get("absent") is None


# ═══════════════════════════════════════════════════════════════════
# Nodal displacement — the deformed-shape input
# ═══════════════════════════════════════════════════════════════════


class TestNodalDisplacements:
    """The deformed shape's input: node-keyed, and tied to the display model."""

    def test_the_ids_match_the_display_model(self, archive):
        """Ids must be ``as_model``'s — that is what ``render_deformed`` looks up."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(str(archive))
        displacements = repository.nodal_displacements("COMB1")
        assert set(displacements) == set(repository.as_model().nodes)

    def test_the_values_come_from_the_case_arrays(self, archive):
        """``static/COMB1/node_dx`` is ones(3), so x is 1 and y/z are unset."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        displacements = NpzResultsRepository(str(archive)).nodal_displacements("COMB1")
        assert np.allclose(displacements["2"], [1.0, 0.0, 0.0])

    def test_a_component_the_archive_omits_reads_as_zero(self, archive):
        """Only ``node_dx`` was written; the shape must not be corrupted by that."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        displacements = NpzResultsRepository(str(archive)).nodal_displacements("COMB1")
        assert all(np.allclose(value, [1.0, 0.0, 0.0]) for value in displacements.values())

    def test_an_archive_without_displacement_returns_empty(self, tmp_path):
        """Displacement recording is optional: absence is a state, not an error."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        path = tmp_path / "forces_only.npz"
        np.savez_compressed(
            path,
            node_tag=np.array([1, 2], dtype=int),
            node_x=np.zeros(2),
            node_y=np.zeros(2),
            node_z=np.array([0.0, 10.0]),
            frame_eid=np.array([1], dtype=int),
            frame_node_i=np.array([1], dtype=int),
            frame_node_j=np.array([2], dtype=int),
            static_case_labels=np.array(["DEAD"], dtype=str),
            **{"static/DEAD/fx_i": np.zeros(1)},
        )
        repository = NpzResultsRepository(str(path))
        assert repository.nodal_displacements("DEAD") == {}

    def test_has_displacements_is_the_cheap_pre_check(self, archive):
        """What a caller consults before offering to draw a deformed shape."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(str(archive))
        assert repository.has_displacements("DEAD") is True
        assert repository.has_displacements("NOT_A_CASE") is False


class TestNodalDisplacements6dof:
    """The six-DOF node report's input: rotations plus translations."""

    def _repository(self, with_rotations=True):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        data = {
            "node_tag": np.array([1], dtype=int),
            "node_sap_id": np.array(["10"], dtype=str),
            "node_x": np.zeros(1),
            "node_y": np.zeros(1),
            "node_z": np.zeros(1),
            "static_case_labels": np.array(["DEAD"], dtype=str),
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

    def test_has_rotations_reports_the_full_response(self):
        repo = self._repository()
        assert repo.has_rotations("DEAD") is True
        assert repo.has_rotations("NOT_A_CASE") is False

    def test_six_dof_reads_translations_and_rotations(self):
        repo = self._repository()
        assert np.allclose(
            repo.nodal_displacements_6dof("DEAD")["10"],
            [0.01, 0.02, 0.03, 0.001, 0.002, 0.003],
        )

    def test_rotations_are_zero_when_the_case_has_none(self):
        repo = self._repository(with_rotations=False)
        assert repo.has_rotations("DEAD") is False
        assert np.allclose(repo.nodal_displacements_6dof("DEAD")["10"], [0.01, 0.02, 0.03, 0, 0, 0])


class TestShellCornerForces:
    """The area corner report's input: the 24-entry local force vector."""

    def _repository(self, with_corner_forces=True):
        from fea_toolkit.io.results_repository import NpzResultsRepository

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
        }
        if with_corner_forces:
            data["static/DEAD/shell_corner_sap_id"] = np.array(["A1"], dtype=str)
            data["static/DEAD/shell_corner_forces"] = np.array([[i + 1.0 for i in range(24)]])
        return NpzResultsRepository(data)

    def test_has_shell_corner_forces_is_the_cheap_pre_check(self):
        repo = self._repository()
        assert repo.has_shell_corner_forces("DEAD") is True
        assert repo.has_shell_corner_forces("NOT_A_CASE") is False

    def test_shell_corner_forces_returns_the_24_entry_vector(self):
        repo = self._repository()
        forces = repo.shell_corner_forces("DEAD")
        assert set(forces) == {"A1"}
        assert forces["A1"].shape == (24,)
        assert forces["A1"][0] == 1.0
        assert forces["A1"][23] == 24.0

    def test_without_corner_forces_returns_empty(self):
        repo = self._repository(with_corner_forces=False)
        assert repo.has_shell_corner_forces("DEAD") is False
        assert repo.shell_corner_forces("DEAD") == {}


class TestNodalReactions:
    """The node reaction report's input: the six restraint reactions."""

    def _repository(self, with_reactions=True):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        data = {
            "node_tag": np.array([1, 2], dtype=int),
            "node_sap_id": np.array(["10", "20"], dtype=str),
            "node_x": np.zeros(2),
            "node_y": np.zeros(2),
            "node_z": np.zeros(2),
            "static_case_labels": np.array(["DEAD"], dtype=str),
        }
        if with_reactions:
            data["static/DEAD/reaction_node_sap_id"] = np.array(["10"], dtype=str)
            data["static/DEAD/reaction_fx"] = np.array([100.0])
            data["static/DEAD/reaction_fy"] = np.array([-20.0])
            data["static/DEAD/reaction_fz"] = np.array([800.0])
            data["static/DEAD/reaction_mx"] = np.array([1.0])
            data["static/DEAD/reaction_my"] = np.array([2.0])
            data["static/DEAD/reaction_mz"] = np.array([3.0])
        return NpzResultsRepository(data)

    def test_has_reactions_is_the_cheap_pre_check(self):
        repo = self._repository()
        assert repo.has_reactions("DEAD") is True
        assert repo.has_reactions("NOT_A_CASE") is False

    def test_reactions_read_the_six_components_per_support_node(self):
        repo = self._repository()
        reactions = repo.nodal_reactions("DEAD")
        assert set(reactions) == {"10"}
        assert np.allclose(reactions["10"], [100.0, -20.0, 800.0, 1.0, 2.0, 3.0])

    def test_without_reactions_returns_empty(self):
        repo = self._repository(with_reactions=False)
        assert repo.has_reactions("DEAD") is False
        assert repo.nodal_reactions("DEAD") == {}


# ═══════════════════════════════════════════════════════════════════
# Transient (time-history) displacement — the animation input
# ═══════════════════════════════════════════════════════════════════


def _transient_archive() -> dict:
    """Geometry (with ``node_sap_id``) plus a transient ``ELC`` displacement block.

    The ``node_disp_*`` columns are ``N_t × N_rec`` over the recorded subset
    (nodes 1 and 3), so node 2 — present in the geometry but not recorded — is
    exactly the "gray for missing" case a reader must omit rather than zero-fill.
    """
    n_t = 4
    return {
        "node_tag": np.array([1, 2, 3], dtype=int),
        "node_sap_id": np.array(["1", "2", "3"], dtype=str),
        "node_x": np.zeros(3),
        "node_y": np.zeros(3),
        "node_z": np.array([0.0, 10.0, 20.0]),
        "frame_eid": np.array([1, 2], dtype=int),
        "frame_node_i": np.array([1, 2], dtype=int),
        "frame_node_j": np.array([2, 3], dtype=int),
        "transient/ELC/time": np.linspace(0.0, 0.03, n_t),
        "transient/ELC/base_shear": np.linspace(0.0, 40.0, n_t),
        "transient/ELC/node_tag": np.array([1, 3], dtype=int),
        "transient/ELC/node_disp_x": np.column_stack(
            [np.arange(n_t, dtype=float), np.full(n_t, 10.0)]
        ),
        "transient/ELC/node_disp_y": np.zeros((n_t, 2)),
        "transient/ELC/node_disp_z": np.full((n_t, 2), -0.5),
    }


class TestTransientDisplacements:
    """The NLTHA animation's input: node-keyed time series, tied to the model."""

    def test_transient_cases_are_discovered(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        assert NpzResultsRepository(_transient_archive()).transient_cases() == ["ELC"]

    def test_transient_arrays_for_strips_the_case_prefix(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = NpzResultsRepository(_transient_archive()).transient_arrays_for("ELC")

        assert set(arrays) == {
            "time",
            "base_shear",
            "node_tag",
            "node_disp_x",
            "node_disp_y",
            "node_disp_z",
        }
        assert arrays["node_disp_x"].shape == (4, 2)

    def test_has_transient_displacements_is_the_cheap_pre_check(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(_transient_archive())
        assert repository.has_transient_displacements("ELC") is True
        assert repository.has_transient_displacements("NOT_A_CASE") is False

    def test_node_histories_are_rekeyed_by_id(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        times, base_shear, displacements = NpzResultsRepository(
            _transient_archive()
        ).transient_nodal_displacements("ELC")

        assert times.shape == (4,)
        assert base_shear.shape == (4,)
        assert set(displacements) == {"1", "3"}
        assert displacements["1"].shape == (4, 3)
        assert displacements["1"][:, 0].tolist() == [0.0, 1.0, 2.0, 3.0]
        assert displacements["3"][:, 0].tolist() == [10.0, 10.0, 10.0, 10.0]
        assert np.allclose(displacements["3"][:, 2], -0.5)

    def test_unrecorded_nodes_are_omitted_not_zero_filled(self):
        """Node 2 is in the geometry but not in the transient ``node_tag``."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        _, _, displacements = NpzResultsRepository(
            _transient_archive()
        ).transient_nodal_displacements("ELC")

        assert "2" not in displacements

    def test_the_id_falls_back_to_the_node_tag_without_sap_ids(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _transient_archive()
        del arrays["node_sap_id"]

        _, _, displacements = NpzResultsRepository(arrays).transient_nodal_displacements("ELC")

        assert set(displacements) == {"1", "3"}

    def test_an_archive_without_transient_displacement_returns_empty(self):
        from fea_toolkit.io.results_repository import NpzResultsRepository

        times, base_shear, displacements = NpzResultsRepository(
            _geometry()
        ).transient_nodal_displacements("ELC")

        assert times is None and base_shear is None
        assert displacements == {}


# ═══════════════════════════════════════════════════════════════════
# Element end forces — the flag-diagram input
# ═══════════════════════════════════════════════════════════════════


def _forces_archive(*, local: bool = True, sap_ids=None) -> dict:
    """Geometry plus a static case whose force arrays cover its four frames.

    Every component carries a value that identifies it —
    ``100 * component + (50 if J-end) + frame`` — so a mis-indexed component or
    a mis-mapped element fails an equality instead of landing on a plausible
    zero.
    """
    arrays = dict(_geometry())
    if sap_ids is not None:
        arrays["frame_sap_id"] = np.array(sap_ids, dtype=str)
    arrays["static_case_labels"] = np.array(["COMB1"], dtype=str)
    for number, component in enumerate(("fx", "fy", "fz", "mx", "my", "mz")):
        for offset, end in ((0, "i"), (50, "j")):
            arrays[f"static/COMB1/{component}_{end}"] = np.array(
                [100.0 * number + offset + frame for frame in range(4)]
            )
    if local:
        arrays["forces_coordinate_system"] = np.array(["local"], dtype=str)
    return arrays


class TestElementForces:
    """The force diagram's input: frame-keyed, and read in geometry order."""

    def test_the_ids_match_the_display_model(self):
        """Ids must be ``as_model``'s — those are the frames a viewer draws."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(_forces_archive())

        assert set(repository.element_forces("COMB1")) == set(repository.as_model().frame_elements)

    def test_the_values_come_from_the_case_arrays_by_index(self):
        """``mz_i`` of the second frame is ``500 + 1``: component and frame both."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        forces = NpzResultsRepository(_forces_archive()).element_forces("COMB1")

        assert forces["1-0"]["fx_i"] == 1.0
        assert forces["1-0"]["mz_i"] == 501.0
        assert forces["1-0"]["mz_j"] == 551.0
        assert forces["2"]["my_j"] == 453.0

    def test_the_arrays_are_read_in_geometry_order_not_sorted_by_id(self):
        """The join is positional, so an unsorted id order must not be re-sorted."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(_forces_archive(sap_ids=["B", "A", "D", "C"]))
        forces = repository.element_forces("COMB1")

        assert forces["B"]["mz_i"] == 500.0  # frame 0, as the geometry orders it
        assert forces["D"]["mz_i"] == 502.0  # frame 2 — not the third row by id

    def test_a_local_archive_mirrors_its_values_under_the_local_keys(self):
        """``use_local=True`` readers take the verbatim path: nothing to rotate."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        forces = NpzResultsRepository(_forces_archive(local=True)).element_forces("COMB1")

        assert forces["1-0"]["mz_i_local"] == forces["1-0"]["mz_i"] == 501.0
        assert forces["1-0"]["mz_j_local"] == 551.0
        assert forces["2"]["fy_i_local"] == 103.0

    def test_a_global_archive_offers_no_local_keys(self):
        """Without the flag and without aliases a reader must rotate for itself."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        forces = NpzResultsRepository(_forces_archive(local=False)).element_forces("COMB1")

        assert [key for key in forces["1-0"] if key.endswith("_local")] == []
        assert forces["1-0"]["mz_i"] == 501.0

    def test_an_explicit_local_block_is_read_when_the_flag_is_absent(self):
        """A producer's own local arrays win over anything this seam would derive."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _forces_archive(local=False)
        arrays["static/COMB1/mz_i_local"] = np.array([900.0, 901.0, 902.0, 903.0])

        forces = NpzResultsRepository(arrays).element_forces("COMB1")

        assert forces["1-0"]["mz_i_local"] == 901.0  # the alias, not the bare array
        assert forces["1-0"]["mz_i"] == 501.0
        assert "my_i_local" not in forces["1-0"]  # never written — absent, not zero

    def test_a_component_the_archive_omits_is_absent_not_zero(self):
        """A missing component must not read as a zero force."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _forces_archive()
        del arrays["static/COMB1/fy_i"]

        forces = NpzResultsRepository(arrays).element_forces("COMB1")

        assert "fy_i" not in forces["1-0"]
        assert forces["1-0"]["fy_j"] == 151.0
        assert forces["1-0"]["fx_i"] == 1.0

    def test_a_short_component_array_drops_only_itself(self):
        """A truncated array covers fewer frames; every other component survives."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _forces_archive()
        arrays["static/COMB1/mz_j"] = np.array([550.0, 551.0])  # two of four frames

        forces = NpzResultsRepository(arrays).element_forces("COMB1")

        assert forces["1-0"]["mz_j"] == 551.0
        assert "mz_j" not in forces["1-1"]
        assert forces["1-1"]["mz_i"] == 502.0

    def test_an_archive_without_forces_returns_empty(self):
        """Force recording is optional: absence is a state, not an error."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        assert NpzResultsRepository(_geometry()).element_forces("COMB1") == {}
        assert NpzResultsRepository(_forces_archive()).element_forces("NOT_A_CASE") == {}

    def test_the_local_flag_is_reported(self):
        """What a caller consults before choosing ``use_local`` for the overlay."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        assert NpzResultsRepository(_forces_archive(local=True)).forces_are_local() is True
        assert NpzResultsRepository(_forces_archive(local=False)).forces_are_local() is False

    def test_has_forces_is_the_cheap_pre_check(self):
        """What a caller consults before offering to draw a flag diagram."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(_forces_archive())

        assert repository.has_forces("COMB1") is True
        assert repository.has_forces("NOT_A_CASE") is False

    def test_has_forces_sees_an_archive_that_wrote_only_the_local_block(self):
        """The optional aliases are still end forces — the check is not too narrow."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = dict(_geometry())
        arrays["static/COMB1/mz_i_local"] = np.zeros(4)

        repository = NpzResultsRepository(arrays)

        assert repository.has_forces("COMB1") is True
        assert repository.element_forces("COMB1")["1"]["mz_i_local"] == 0.0

    def test_the_id_falls_back_to_the_frame_tag_without_sap_ids(self, archive):
        """A hand-built archive may carry tags only — mirror the node accessor."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        forces = NpzResultsRepository(str(archive)).element_forces("DEAD")

        assert sorted(forces) == ["1", "2"]
        assert forces["2"] == {"fx_i": 0.0}


# ═══════════════════════════════════════════════════════════════════
# Shell (area) resultants — the shell-overlay input
# ═══════════════════════════════════════════════════════════════════


def _shell_forces_archive() -> dict:
    """Geometry plus a static case whose per-shell resultants cover two shells.

    Component values encode ``100 * component_index + shell_index`` so a
    mis-indexed component or shell is caught by the tests below.
    """
    arrays = {
        "node_tag": np.array([1, 2, 3, 4], dtype=int),
        "node_sap_id": np.array(["1", "2", "3", "4"], dtype=str),
        "node_x": np.zeros(4),
        "node_y": np.zeros(4),
        "node_z": np.zeros(4),
        "shell_eid": np.array([11, 12], dtype=int),
        "shell_sap_id": np.array(["A1", "A2"], dtype=str),
        "shell_sec_name": np.array(["Slab", "Slab"], dtype=str),
        "shell_parent_sap_id": np.array(["", ""], dtype=str),
        "shell_node_1": np.array([1, 2], dtype=int),
        "shell_node_2": np.array([2, 3], dtype=int),
        "shell_node_3": np.array([3, 4], dtype=int),
        "shell_node_4": np.array([4, 1], dtype=int),
        "static_case_labels": np.array(["DEAD"], dtype=str),
        "static/DEAD/shell_sap_id": np.array(["A1", "A2"], dtype=str),
        "static/DEAD/shell_elem_tag": np.array([11, 12], dtype=int),
        "static/DEAD/shell_sec_name": np.array(["Slab", "Slab"], dtype=str),
    }
    for index, component in enumerate(("fx", "fy", "fxy", "mx", "my", "mxy")):
        arrays[f"static/DEAD/shell_{component}"] = np.array(
            [100.0 * index + 1, 100.0 * index + 2], dtype=float
        )
    return arrays


class TestShellForces:
    """The shell-overlay input: shell-keyed, per-case, self-describing."""

    def test_has_shell_forces_is_the_cheap_pre_check(self):
        """What a caller consults before offering to draw a shell overlay."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        repository = NpzResultsRepository(_shell_forces_archive())

        assert repository.has_shell_forces("DEAD") is True
        assert repository.has_shell_forces("NOT_A_CASE") is False

    def test_shell_forces_rekeys_by_sap_id(self):
        """Ids are the geometry's ``shell_sap_id`` — what the overlay looks up."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        forces = NpzResultsRepository(_shell_forces_archive()).shell_forces("DEAD")

        assert sorted(forces) == ["A1", "A2"]
        assert forces["A1"]["fx"] == 1.0
        assert forces["A2"]["fx"] == 2.0
        assert forces["A1"]["mxy"] == 501.0
        assert forces["A2"]["mxy"] == 502.0

    def test_an_archive_without_shell_forces_returns_empty(self):
        """Shell force recording is optional: absence is a state, not an error."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _shell_forces_archive()
        for component in ("fx", "fy", "fxy", "mx", "my", "mxy"):
            del arrays[f"static/DEAD/shell_{component}"]

        assert NpzResultsRepository(arrays).shell_forces("DEAD") == {}
        assert NpzResultsRepository(_shell_forces_archive()).shell_forces("NOT_A_CASE") == {}

    def test_a_short_component_array_drops_only_itself(self):
        """A truncated array covers fewer shells; every other component survives."""
        from fea_toolkit.io.results_repository import NpzResultsRepository

        arrays = _shell_forces_archive()
        arrays["static/DEAD/shell_mxy"] = np.array([501.0])  # one of two shells

        forces = NpzResultsRepository(arrays).shell_forces("DEAD")

        assert forces["A1"]["mxy"] == 501.0
        assert "mxy" not in forces["A2"]
        assert forces["A2"]["mx"] == 302.0


def test_metadata_reads_a_file_level_array():
    """Units and the coordinate system are written once, not per case."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    repository = NpzResultsRepository(
        {"force_unit": np.array(["kN"], dtype=str), "static/DEAD/fx_i": np.zeros(1)}
    )

    assert repository.metadata("force_unit").tolist() == ["kN"]
    assert repository.metadata("no_such_meta") is None
    assert repository.metadata("no_such_meta", default="kN") == "kN"


# ── The write side of the seam ──────────────────────────────────────


def test_to_arrays_is_the_named_bundle_read(archive):
    """The full ``{name: array}`` bundle is a named method, not an escape hatch."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    arrays = NpzResultsRepository(archive).to_arrays()

    assert arrays["node_x"].tolist() == [0.0, 5.0, 10.0]
    assert arrays["static/COMB1/fx_i"].tolist() == [1.0, 2.0]


def test_to_arrays_round_trips_a_dict_backed_repository():
    """A dict-backed repository hands back the very dict it was given."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    arrays = {"node_x": np.array([0.0, 1.0])}
    assert NpzResultsRepository(arrays).to_arrays() is arrays


def test_write_produces_a_loadable_archive(archive, tmp_path):
    """``write()`` serialises through the shared writer, not an ad-hoc save."""
    from fea_toolkit.io.results_repository import NpzResultsRepository

    out = tmp_path / "copy.npz"
    written = NpzResultsRepository(archive).write(str(out))

    assert written == str(out.resolve())
    reread = NpzResultsRepository(written)
    assert reread.cases() == ["DEAD", "COMB1"]
    assert reread.arrays_for("COMB1")["fx_i"].tolist() == [1.0, 2.0]


def test_the_raw_escape_hatch_is_gone():
    """The bundle read is named ``to_arrays``; there is no ``raw`` alias."""
    from fea_toolkit.io.results_repository import NpzResultsRepository, ResultsRepository

    assert hasattr(ResultsRepository, "to_arrays")
    assert hasattr(ResultsRepository, "write")
    assert not hasattr(NpzResultsRepository, "raw")
