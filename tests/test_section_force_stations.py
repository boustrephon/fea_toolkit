"""P19 Option B: sampling true (possibly post-yield) section forces."""

import numpy as np
import openseespy.opensees as ops
import pytest

from examples.sample_model import make_nonlinear_sample_model
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model

_NL_CONFIG = {
    "element_type": "dispBeamColumn",
    "create_fiber_sections": True,
    "use_elastic_sections": False,
    "verbose": False,
    "create_shells": False,
}


@pytest.fixture
def nl_builder():
    md = make_nonlinear_sample_model()
    mesh_model = preprocess_model(md, _NL_CONFIG)
    b = AnalysisBuilder(mesh_model, _NL_CONFIG)
    yield b
    ops.wipe()


def test_section_force_stations_sample_the_interior_force(nl_builder):
    b = nl_builder
    b.build_domain()
    b.run_static_analysis(pattern_scales={"DEAD": 1.0})

    eid = next(iter(b.mesh_model.frame_elements))
    stations = b.extract_section_force_stations(eid, n_stations=3)

    assert stations is not None
    assert stations.shape == (3, 6)
    # All six components are finite: the shears are derived from the moment
    # gradient (Lobatto), so they are populated, not NaN.
    assert np.all(np.isfinite(stations))


def test_section_force_stations_return_none_for_an_unknown_element(nl_builder):
    b = nl_builder
    b.build_domain()
    assert b.extract_section_force_stations("missing") is None


def _controlled_cantilever(tip_load: dict):
    """A dispBeamColumn fiber cantilever under one controlled tip joint load."""
    from fea_toolkit.model.sap_data import JointLoad

    md = make_nonlinear_sample_model()
    md.joint_loads = [JointLoad(pattern="TIP", node_id="2", **tip_load)]
    mesh_model = preprocess_model(md, _NL_CONFIG)
    b = AnalysisBuilder(mesh_model, _NL_CONFIG)
    try:
        b.build_domain()
        b.run_static_analysis(pattern_scales={"TIP": 1.0})
        return b
    except Exception:
        # Keep ``ops.wipe()`` in the cleanup scope even when the domain build or
        # the static solve raises, so a failed setup cannot leak OpenSees state.
        ops.wipe()
        raise


def test_section_force_order_is_pinned_strong_axis():
    # Tip +X (transverse to the vertical column) → base bending Mz = −F·L.
    b = _controlled_cantilever({"fx": 100.0})
    try:
        stations = b.extract_section_force_stations("1", n_stations=3)
    finally:
        ops.wipe()
    assert stations is not None
    assert stations.shape == (3, 6)
    assert stations[0, 0] == pytest.approx(0.0)  # N
    assert stations[0, 1] == pytest.approx(-100.0)  # Vy = −dMz/dx (derived)
    assert stations[0, 2] == pytest.approx(0.0)  # Vz
    assert stations[0, 3] == pytest.approx(0.0)  # T
    assert stations[0, 4] == pytest.approx(0.0)  # My
    assert stations[0, 5] == pytest.approx(-1000.0)  # Mz = −100·10


def test_section_force_order_is_pinned_weak_axis_torsion_axial():
    b = _controlled_cantilever({"fy": 100.0})  # tip +Y → My = +F·L, Vz = −F
    try:
        stations = b.extract_section_force_stations("1", n_stations=3)
    finally:
        ops.wipe()
    assert stations[0, 4] == pytest.approx(1000.0)  # My
    assert stations[0, 5] == pytest.approx(0.0)  # Mz
    assert stations[0, 2] == pytest.approx(-100.0)  # Vz = dMy/dx (derived)

    b = _controlled_cantilever({"mz": 100.0})  # torsion → T = −M
    try:
        stations = b.extract_section_force_stations("1", n_stations=3)
    finally:
        ops.wipe()
    assert stations[0, 3] == pytest.approx(-100.0)  # T

    b = _controlled_cantilever({"fz": 1000.0})  # axial → N = −F
    try:
        stations = b.extract_section_force_stations("1", n_stations=3)
    finally:
        ops.wipe()
    assert stations[0, 0] == pytest.approx(-1000.0)  # N


def test_section_shear_derivation_adapts_to_more_integration_points():
    """A 5-point Lobatto member still derives a constant shear for a tip load."""
    from fea_toolkit.model.sap_data import JointLoad

    cfg = dict(_NL_CONFIG)
    cfg["num_int_pts"] = 5
    md = make_nonlinear_sample_model()
    md.joint_loads = [JointLoad(pattern="TIP", node_id="2", fx=100.0)]
    mesh_model = preprocess_model(md, cfg)
    b = AnalysisBuilder(mesh_model, cfg)
    try:
        b.build_domain()
        b.run_static_analysis(pattern_scales={"TIP": 1.0})
        stations = b.extract_section_force_stations("1")
    finally:
        ops.wipe()
    assert stations is not None
    assert stations.shape == (5, 6)
    # Constant shear Vy = −100 at every station (exact for a linear moment).
    assert stations[:, 1] == pytest.approx(-100.0)
    # Moments at the Gauss-Lobatto stations, linear from −1000 (base) to 0 (tip).
    assert stations[0, 5] == pytest.approx(-1000.0)
    assert stations[-1, 5] == pytest.approx(0.0)


def test_section_shear_is_linear_under_a_uniform_span_load():
    """A uniform span load gives a linear shear (statics), not a constant one."""
    cfg = dict(_NL_CONFIG)
    cfg["num_int_pts"] = 5
    md = make_nonlinear_sample_model()
    md.frame_dist_loads[0].val_a = 100.0
    md.frame_dist_loads[0].val_b = 100.0
    mesh_model = preprocess_model(md, cfg)
    b = AnalysisBuilder(mesh_model, cfg)
    try:
        b.build_domain()
        b.run_static_analysis(pattern_scales={"WIND": 1.0})
        stations = b.extract_section_force_stations("1")
    finally:
        ops.wipe()
    assert stations is not None
    assert stations.shape == (5, 6)
    # Linear shear from −1000 (base) to 0 (tip).
    assert stations[0, 1] == pytest.approx(-1000.0)
    assert stations[-1, 1] == pytest.approx(0.0)
    # Quadratic moment from −5000 (base) to 0 (tip).
    assert stations[0, 5] == pytest.approx(-5000.0)
    assert stations[-1, 5] == pytest.approx(0.0)
