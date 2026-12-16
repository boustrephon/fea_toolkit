"""Span-load storage and interior-force reconstruction (P19 Option A).

Covers the projection helper, the shared sampler, the per-case ``span_load_*``
NPZ block round-trip, and the object-report force diagram drawing the
reconstructed interior instead of a straight I→J line.
"""

import numpy as np
import pytest

from fea_toolkit.gui.controllers.object_report import frame_diagram_figure
from fea_toolkit.io.results_repository import NpzResultsRepository
from fea_toolkit.io.unified_writer import collect_static_arrays
from fea_toolkit.model.geometry import sample_member_forces, span_load_local_intensities
from fea_toolkit.model.sap_data import FrameDistributedLoad

# Local axes of a horizontal member along global X.
_X = np.array([1.0, 0.0, 0.0])
_Y = np.array([0.0, 1.0, 0.0])
_Z = np.array([0.0, 0.0, 1.0])


def _load(direction="Gravity", val_a=0.0, val_b=None, rdist_a=0.0, rdist_b=1.0):
    """A ``FrameDistributedLoad`` with the caller's direction/span/values."""
    return FrameDistributedLoad(
        pattern="DEAD",
        frame_id="F1",
        direction=direction,
        load_type="Force",
        shape="Uniform",
        val_a=val_a,
        val_b=val_a if val_b is None else val_b,
        rdist_a=rdist_a,
        rdist_b=rdist_b,
        dist_a=0.0,
        dist_b=1.0,
    )


def _span_load(wz_a=0.0, wz_b=None, a=0.0, b=1.0):
    """A span-loads entry (as ``member_force_at_t`` consumes it)."""
    return {
        "a": a,
        "b": b,
        "wx_a": 0.0,
        "wy_a": 0.0,
        "wz_a": wz_a,
        "wx_b": 0.0,
        "wy_b": 0.0,
        "wz_b": wz_a if wz_b is None else wz_b,
    }


# ── Projection helper ────────────────────────────────────────────────


def test_projection_maps_gravity_to_negative_local_z():
    sl = span_load_local_intensities(_load(direction="Gravity", val_a=10000.0), _X, _Y, _Z)
    assert sl["wz_a"] == pytest.approx(-10000.0)
    assert sl["wx_a"] == pytest.approx(0.0)
    assert sl["wy_a"] == pytest.approx(0.0)
    assert sl["a"] == 0.0
    assert sl["b"] == 1.0


def test_projection_keeps_local_directions_as_is():
    sl = span_load_local_intensities(_load(direction="LocalZ", val_a=5.0), _X, _Y, _Z)
    assert sl["wz_a"] == pytest.approx(5.0)
    assert sl["wx_a"] == pytest.approx(0.0)
    assert sl["wy_a"] == pytest.approx(0.0)


def test_projection_clamps_the_partial_span():
    sl = span_load_local_intensities(
        _load(direction="Gravity", val_a=10.0, rdist_a=-0.5, rdist_b=1.5), _X, _Y, _Z
    )
    assert sl["a"] == 0.0
    assert sl["b"] == 1.0


# ── Sampler ──────────────────────────────────────────────────────────


def test_sampler_recovers_the_simply_supported_midspan_moment():
    w, length = 10.0, 4.0
    end_i = (0.0, 0.0, w * length / 2.0, 0.0, 0.0, 0.0)  # Vz_i = +wL/2
    ts, values = sample_member_forces(end_i, [_span_load(wz_a=-w)], length, "my", n_samples=5)

    assert ts[0] == 0.0 and ts[-1] == 1.0
    assert values[2] == pytest.approx(w * length * length / 8.0)  # midspan
    assert values[0] == pytest.approx(0.0)
    assert values[-1] == pytest.approx(0.0)


def test_sampler_rejects_an_unknown_component():
    with pytest.raises(KeyError):
        sample_member_forces((0, 0, 0, 0, 0, 0), [], 1.0, "not_a_component")


def test_sampler_inserts_point_load_stations():
    """A point load's position (and a point just past it) land on the sample grid."""
    ts, _ = sample_member_forces(
        (0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        [],
        5.0,
        "mz",
        n_samples=5,
        point_loads=[{"a": 0.3, "px": 0.0, "py": -10.0, "pz": 0.0}],
    )
    assert 0.3 in ts
    # A point just past the load captures the right limit of the jump.
    assert any(0.0 < t - 0.3 < 1e-5 for t in ts)


def test_sampler_inserts_span_load_boundaries():
    """A partial-span load's start and end land on the sample grid."""
    ts, _ = sample_member_forces(
        (0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        [
            {
                "a": 0.2,
                "b": 0.7,
                "wx_a": 0.0,
                "wy_a": 0.0,
                "wz_a": -10.0,
                "wx_b": 0.0,
                "wy_b": 0.0,
                "wz_b": -10.0,
            }
        ],
        5.0,
        "my",
        n_samples=5,
    )
    assert 0.2 in ts
    assert 0.7 in ts


def test_sampler_captures_a_point_moment_jump_sharply():
    """The two stations bracketing a point moment differ by the moment magnitude."""
    L, M = 5.0, 10.0
    end_i = (0.0, -0.5 * M / L, 0.0, 0.0, 0.0, -0.25 * M)
    record = {
        "a": 0.5,
        "px": 0.0,
        "py": 0.0,
        "pz": 0.0,
        "mx": 0.0,
        "my": 0.0,
        "mz": M,
        "fe_fy": -1.5 * M / L,
        "fe_mz": -0.25 * M,
    }
    ts, values = sample_member_forces(end_i, [], L, "mz", n_samples=5, point_loads=[record])
    left = values[np.argmin(np.abs(ts - 0.5))]
    right = values[ts > 0.5][0]
    assert left == pytest.approx(-0.5 * M)
    assert right - left == pytest.approx(M, rel=1e-3)


# ── NPZ span-load block round-trip ───────────────────────────────────


def _span_load_record():
    return {
        "frame_id": "F1",
        "a": 0.0,
        "b": 1.0,
        "wx_a": 0.0,
        "wy_a": 0.0,
        "wz_a": -10.0,
        "wx_b": 0.0,
        "wy_b": 0.0,
        "wz_b": -10.0,
    }


def test_collect_static_arrays_round_trips_span_loads():
    arrays = collect_static_arrays(
        {"DEAD": {"element_forces": {}, "span_loads": [_span_load_record()]}}
    )
    assert NpzResultsRepository(arrays).span_loads("DEAD") == {
        "F1": [
            {
                "a": 0.0,
                "b": 1.0,
                "wx_a": 0.0,
                "wy_a": 0.0,
                "wz_a": -10.0,
                "wx_b": 0.0,
                "wy_b": 0.0,
                "wz_b": -10.0,
            }
        ]
    }


def test_span_load_round_trip_carries_the_consistent_load_vector():
    record = _span_load_record()
    record.update({"fe_fy": -25.0, "fe_mz": -20.8333})
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}, "span_loads": [record]}})
    out = NpzResultsRepository(arrays).span_loads("DEAD")
    assert out["F1"][0]["fe_fy"] == pytest.approx(-25.0)
    assert out["F1"][0]["fe_mz"] == pytest.approx(-20.8333)
    # Zero components are omitted on read (the "absent = zero" convention).
    assert "fe_fx" not in out["F1"][0]


def test_span_loads_returns_empty_without_a_block():
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}}})
    assert NpzResultsRepository(arrays).span_loads("DEAD") == {}


def test_section_force_stations_round_trip():
    section_forces = {
        "F1": np.array(
            [
                [1.0, np.nan, np.nan, 4.0, 5.0, 6.0],
                [7.0, np.nan, np.nan, 10.0, 11.0, 12.0],
                [13.0, np.nan, np.nan, 16.0, 17.0, 18.0],
            ]
        ),
    }
    arrays = collect_static_arrays(
        {"DEAD": {"element_forces": {}, "section_forces": section_forces}}
    )
    out = NpzResultsRepository(arrays).section_force_stations("DEAD")
    assert out["F1"].shape == (3, 6)
    assert out["F1"][1][4] == pytest.approx(11.0)
    assert np.isnan(out["F1"][1][1])


def test_section_force_stations_returns_empty_without_a_block():
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}}})
    assert NpzResultsRepository(arrays).section_force_stations("DEAD") == {}


def test_point_loads_round_trip_through_the_static_collector():
    record = {"frame_id": "F1", "a": 0.5, "px": 0.0, "py": 0.0, "pz": -10.0}
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}, "point_loads": [record]}})
    assert NpzResultsRepository(arrays).point_loads("DEAD") == {
        "F1": [{"a": 0.5, "px": 0.0, "py": 0.0, "pz": -10.0}]
    }


def test_point_load_round_trip_carries_the_consistent_load_vector():
    record = {"frame_id": "F1", "a": 0.5, "px": 0.0, "py": 0.0, "pz": -10.0}
    record.update({"fe_fy": -5.0, "fe_mz": -6.25})
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}, "point_loads": [record]}})
    out = NpzResultsRepository(arrays).point_loads("DEAD")
    assert out["F1"][0]["fe_fy"] == pytest.approx(-5.0)
    assert out["F1"][0]["fe_mz"] == pytest.approx(-6.25)
    # Zero components are omitted on read (the "absent = zero" convention).
    assert "fe_fx" not in out["F1"][0]


def test_point_load_round_trip_carries_the_moment_components():
    record = {"frame_id": "F1", "a": 0.5, "px": 0.0, "py": 0.0, "pz": 0.0}
    record.update({"mx": 5.0, "fe_mx": 2.5})
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}, "point_loads": [record]}})
    out = NpzResultsRepository(arrays).point_loads("DEAD")
    assert out["F1"][0]["mx"] == pytest.approx(5.0)
    assert out["F1"][0]["fe_mx"] == pytest.approx(2.5)
    # Zero moment components are omitted on read.
    assert "my" not in out["F1"][0]
    assert "mz" not in out["F1"][0]


def test_point_loads_returns_empty_without_a_block():
    arrays = collect_static_arrays({"DEAD": {"element_forces": {}}})
    assert NpzResultsRepository(arrays).point_loads("DEAD") == {}


def test_point_loads_are_recorded_in_the_block():
    """A ``-beamPoint`` point load reaches the point-load block."""
    import openseespy.opensees as ops

    from examples.sample_model import make_sample_model
    from fea_toolkit.model.sap_data import FramePointLoad
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md = make_sample_model()
    mesh = preprocess_model(md, {"element_type": "elasticBeamColumn", "create_shells": False})
    eid = next(iter(mesh.frame_elements))
    mesh.frame_point_loads = [
        FramePointLoad(
            pattern="PT",
            frame_id=eid,
            direction="X",
            load_type="Force",
            value=100.0,
            rdist=0.5,
            dist=5.0,
        )
    ]
    b = AnalysisBuilder(mesh, {"element_type": "elasticBeamColumn"})
    try:
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"PT": 1.0})
        recorded = {r["frame_id"] for r in result["point_loads"]}
        assert eid in recorded
    finally:
        ops.wipe()


# ── Object-report force diagram ──────────────────────────────────────


def _loaded_beam_repository():
    """A simply-supported beam ``F1`` (nodes 10→20, length 3) under a uniform load.

    The I-end local force is the reaction ``Vz = wL/2`` (no end moment), and the
    span load is the downward uniform ``wz = -w`` over the full span.
    """
    w, length = 10.0, 3.0
    data = {
        "node_tag": np.array([1, 2], dtype=int),
        "node_sap_id": np.array(["10", "20"], dtype=str),
        "node_x": np.array([0.0, 3.0]),
        "node_y": np.zeros(2),
        "node_z": np.zeros(2),
        "frame_eid": np.array([11], dtype=int),
        "frame_sap_id": np.array(["F1"], dtype=str),
        "frame_sec_name": np.array(["UB300"], dtype=str),
        "frame_parent_sap_id": np.array([""], dtype=str),
        "frame_node_i": np.array([1], dtype=int),
        "frame_node_j": np.array([2], dtype=int),
        "static_case_labels": np.array(["DEAD"], dtype=str),
        "forces_coordinate_system": np.array(["local"], dtype=str),
    }
    for key, value in {
        "fx_i": 0.0,
        "fy_i": 0.0,
        "fz_i": w * length / 2.0,
        "mx_i": 0.0,
        "my_i": 0.0,
        "mz_i": 0.0,
        "fx_j": 0.0,
        "fy_j": 0.0,
        "fz_j": -w * length / 2.0,
        "mx_j": 0.0,
        "my_j": 0.0,
        "mz_j": 0.0,
    }.items():
        data[f"static/DEAD/{key}"] = np.array([value])
    data.update(
        {
            "static/DEAD/span_load_frame_sap_id": np.array(["F1"], dtype=str),
            "static/DEAD/span_load_a": np.array([0.0]),
            "static/DEAD/span_load_b": np.array([1.0]),
            "static/DEAD/span_load_wx_a": np.array([0.0]),
            "static/DEAD/span_load_wy_a": np.array([0.0]),
            "static/DEAD/span_load_wz_a": np.array([-w]),
            "static/DEAD/span_load_wx_b": np.array([0.0]),
            "static/DEAD/span_load_wy_b": np.array([0.0]),
            "static/DEAD/span_load_wz_b": np.array([-w]),
        }
    )
    return NpzResultsRepository(data)


def test_frame_diagram_figure_reconstructs_the_interior_stations():
    figure = frame_diagram_figure(_loaded_beam_repository(), "DEAD", "F1", quantity="my")

    assert figure is not None
    lines = figure.axes[0].get_lines()
    ydata = list(lines[0].get_ydata())
    # Sampled at 5 interior stations, not the 2 end points.
    assert len(ydata) == 5
    assert ydata[2] == pytest.approx(10.0 * 3.0**2 / 8.0)  # wL²/8 at midspan
    assert ydata[0] == pytest.approx(0.0)
    assert ydata[-1] == pytest.approx(0.0)


def test_frame_diagram_figure_falls_back_to_the_straight_line_without_span_loads():
    # The same archive minus its span-load block draws the 2 end points.
    repo = _loaded_beam_repository()
    repo._data.pop("static/DEAD/span_load_frame_sap_id")
    figure = frame_diagram_figure(repo, "DEAD", "F1", quantity="my")

    assert figure is not None
    lines = figure.axes[0].get_lines()
    assert list(lines[0].get_ydata()) == [0.0, 0.0]


def test_edge_loads_are_recorded_in_the_span_load_block():
    """Area→frame edge loads reach the span-load block (P19 follow-up)."""
    import openseespy.opensees as ops

    from examples.sample_model import make_sample_model
    from fea_toolkit.model.sap_data import FrameDistributedLoad
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md = make_sample_model()
    mesh = preprocess_model(md, {"element_type": "elasticBeamColumn", "create_shells": False})
    eid = next(iter(mesh.frame_elements))
    mesh.edge_loads_from_areas.append(
        FrameDistributedLoad(
            pattern="EDGE_TEST",
            frame_id=eid,
            direction="Gravity",
            load_type="Force",
            shape="Uniform",
            val_a=5.0,
            val_b=5.0,
            rdist_a=0.0,
            rdist_b=1.0,
            dist_a=0.0,
            dist_b=10.0,
        )
    )
    b = AnalysisBuilder(mesh, {"element_type": "elasticBeamColumn"})
    try:
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"EDGE_TEST": 1.0})
        recorded = {r["frame_id"] for r in result["span_loads"]}
        assert eid in recorded
    finally:
        ops.wipe()


# ── Nodal-fallback recording (Corotational / dispBeamColumn partial-span) ──


def _simply_supported_beam(length=5.0, w=10.0):
    """A simply-supported beam along +X under a downward uniform load ``w``.

    A horizontal +X beam's local y is +Z (and local z is −Y), so a ``Gravity``
    load projects to a local-y load ``wy = -w`` and the bending is about local z
    (``Mz``), sagging magnitude ``wL²/8``.
    """
    from fea_toolkit.model.model_builder import ModelBuilder
    from fea_toolkit.model.sap_data import Section

    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", length, 0.0, 0.0)
    # Pin at 1 (U1,U2,U3), roller at 2 (U2,U3); restrain torsion (R1) and the
    # out-of-plane rotation (R3) so the 3D beam is a planar vertical-load beam.
    b.add_restraint("1", [1, 1, 1, 1, 0, 1])
    b.add_restraint("2", [0, 1, 1, 1, 0, 1])
    b.add_material(
        "Steel",
        "Steel",
        E_mod=2.0e11,
        G_mod=7.7e10,
        nu=0.3,
        unit_weight=0.0,
        Fy=2.5e8,
    )
    b.add_section(
        Section(
            name="S",
            shape="I/Wide Flange",
            material="Steel",
            A=0.005,
            I33=8.4e-5,
            I22=7.7e-6,
            J=2.0e-6,
        )
    )
    b.add_frame("1", "1", "2", section="S")
    b.add_load_pattern("DEAD", "Dead", self_weight_factor=0)
    b.add_distributed_load(
        "DEAD",
        "1",
        "Gravity",
        load_type="Force",
        shape="Uniform",
        val_a=w,
        val_b=w,
        rdist_a=0.0,
        rdist_b=1.0,
        dist_a=0.0,
        dist_b=length,
    )
    return b.build()


def test_eleload_uniform_load_reconstructs_the_midspan_moment():
    """The eleLoad path reconstructs |wL²/8| from the solved end force + span load."""
    import openseespy.opensees as ops

    from fea_toolkit.model.geometry import member_force_at_t
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    length, w = 5.0, 10.0
    md = _simply_supported_beam(length, w)
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        b = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"DEAD": 1.0})
        loads = [r for r in result["span_loads"] if r["frame_id"] == "1"]
        assert len(loads) == 1
        tag = b.frame_tag_map["1"]
        end_i = [float(v) for v in ops.eleResponse(tag, "localForces")[:6]]
        _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, loads, 0.5, length)
        assert abs(Mz) == pytest.approx(w * length * length / 8.0)
    finally:
        ops.wipe()


def test_corotational_distributed_load_is_recorded_with_its_consistent_load_vector():
    """A nodalised distributed load is recorded with its consistent-load correction."""
    import openseespy.opensees as ops

    from examples.sample_model import make_sample_model
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md = make_sample_model()
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        b = AnalysisBuilder(
            mm, {"element_type": "elasticBeamColumn", "geom_transf_type": "Corotational"}
        )
        b.build_domain()
        b.create_loads({"WIND": 1.0})
        records = [r for r in b._case_span_loads if r["frame_id"] == "1"]
        assert len(records) == 1
        # The consistent load vector (fe) is recorded so the reconstruction can
        # subtract it; the WIND load is a transverse load on a vertical column,
        # so at least one fe component is non-zero.
        assert any(
            records[0].get(key) for key in ("fe_fx", "fe_fy", "fe_fz", "fe_mx", "fe_my", "fe_mz")
        )
    finally:
        ops.wipe()


def test_corotational_uniform_load_reconstructs_the_midspan_moment():
    """A Corotational-nodalised uniform load reconstructs |wL²/8| via the fe correction."""
    import openseespy.opensees as ops

    from fea_toolkit.model.geometry import member_force_at_t
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    length, w = 5.0, 10.0
    md = _simply_supported_beam(length, w)
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        b = AnalysisBuilder(
            mm, {"element_type": "elasticBeamColumn", "geom_transf_type": "Corotational"}
        )
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"DEAD": 1.0})
        loads = [r for r in result["span_loads"] if r["frame_id"] == "1"]
        assert len(loads) == 1
        assert "fe_fy" in loads[0]  # the consistent load vector is recorded
        tag = b.frame_tag_map["1"]
        end_i = [float(v) for v in ops.eleResponse(tag, "localForces")[:6]]
        _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, loads, 0.5, length)
        assert abs(Mz) == pytest.approx(w * length * length / 8.0)
    finally:
        ops.wipe()


def _simply_supported_beam_point(length=5.0, P=10.0):
    """A simply-supported beam along +X under a downward mid-span point load ``P``.

    A horizontal +X beam's local y is +Z (and local z is −Y), so a ``Gravity``
    point load projects to a local-y load ``py = -P`` and the bending is about
    local z (``Mz``), sagging magnitude ``PL/4`` at mid-span.
    """
    from fea_toolkit.model.model_builder import ModelBuilder
    from fea_toolkit.model.sap_data import Section

    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", length, 0.0, 0.0)
    b.add_restraint("1", [1, 1, 1, 1, 0, 1])
    b.add_restraint("2", [0, 1, 1, 1, 0, 1])
    b.add_material("Steel", "Steel", E_mod=2.0e11, G_mod=7.7e10, nu=0.3, unit_weight=0.0, Fy=2.5e8)
    b.add_section(
        Section(
            name="S",
            shape="I/Wide Flange",
            material="Steel",
            A=0.005,
            I33=8.4e-5,
            I22=7.7e-6,
            J=2.0e-6,
        )
    )
    b.add_frame("1", "1", "2", section="S")
    b.add_load_pattern("DEAD", "Dead", self_weight_factor=0)
    b.add_point_load(
        "DEAD", "1", "Gravity", load_type="Force", value=P, rdist=0.5, dist=length / 2.0
    )
    return b.build()


def test_corotational_point_load_reconstructs_the_interior():
    """A Corotational-nodalised point load reconstructs |PL/4| at mid-span."""
    import openseespy.opensees as ops

    from fea_toolkit.model.geometry import member_force_at_t
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    length, P = 5.0, 10.0
    md = _simply_supported_beam_point(length, P)
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        b = AnalysisBuilder(
            mm, {"element_type": "elasticBeamColumn", "geom_transf_type": "Corotational"}
        )
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"DEAD": 1.0})
        loads = [r for r in result["point_loads"] if r["frame_id"] == "1"]
        assert len(loads) == 1
        assert "fe_fy" in loads[0]  # the consistent load vector is recorded
        tag = b.frame_tag_map["1"]
        end_i = [float(v) for v in ops.eleResponse(tag, "localForces")[:6]]
        _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, [], 0.5, length, loads)
        assert abs(Mz) == pytest.approx(P * length / 4.0)
    finally:
        ops.wipe()


def _simply_supported_beam_moment(length=5.0, M=10.0):
    """A simply-supported beam along +X under a mid-span moment ``M`` (about local z)."""
    from fea_toolkit.model.model_builder import ModelBuilder
    from fea_toolkit.model.sap_data import Section

    b = ModelBuilder()
    b.add_node("1", 0.0, 0.0, 0.0)
    b.add_node("2", length, 0.0, 0.0)
    b.add_restraint("1", [1, 1, 1, 1, 0, 1])
    b.add_restraint("2", [0, 1, 1, 1, 0, 1])
    b.add_material("Steel", "Steel", E_mod=2.0e11, G_mod=7.7e10, nu=0.3, unit_weight=0.0, Fy=2.5e8)
    b.add_section(
        Section(
            name="S",
            shape="I/Wide Flange",
            material="Steel",
            A=0.005,
            I33=8.4e-5,
            I22=7.7e-6,
            J=2.0e-6,
        )
    )
    b.add_frame("1", "1", "2", section="S")
    b.add_load_pattern("DEAD", "Dead", self_weight_factor=0)
    b.add_point_load(
        "DEAD", "1", "LocalZ", load_type="Moment", value=M, rdist=0.5, dist=length / 2.0
    )
    return b.build()


def test_point_moment_reconstructs_the_interior_moment_step():
    """A point moment reconstructs its Mz jump (no shear change) via the step model."""
    import openseespy.opensees as ops

    from fea_toolkit.model.geometry import member_force_at_t
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    length, M = 5.0, 10.0
    md = _simply_supported_beam_moment(length, M)
    try:
        mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "split_elements": False})
        b = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn"})
        b.build_domain()
        result = b.run_static_analysis(pattern_scales={"DEAD": 1.0})
        loads = [r for r in result["point_loads"] if r["frame_id"] == "1"]
        assert len(loads) == 1
        assert "mz" in loads[0]  # the local bending moment is recorded
        tag = b.frame_tag_map["1"]
        end_i = [float(v) for v in ops.eleResponse(tag, "localForces")[:6]]
        _, _, _, _, _, mz_left = member_force_at_t(end_i, [], 0.25, length, loads)
        _, _, _, _, _, mz_right = member_force_at_t(end_i, [], 0.75, length, loads)
        assert mz_left == pytest.approx(-0.25 * M)
        assert mz_right == pytest.approx(0.25 * M)
    finally:
        ops.wipe()
