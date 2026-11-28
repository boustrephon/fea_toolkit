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
    b.build_domain()
    b.run_static_analysis(pattern_scales={"TIP": 1.0})
    return b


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
