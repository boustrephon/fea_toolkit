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
    assert stations.shape[0] == 3
    assert stations.shape[1] >= 4  # version-dependent width (4 in OpenSeesPy 3.8.0.0)
    assert np.all(np.isfinite(stations))


def test_section_force_stations_return_none_for_an_unknown_element(nl_builder):
    b = nl_builder
    b.build_domain()
    assert b.extract_section_force_stations("missing") is None
