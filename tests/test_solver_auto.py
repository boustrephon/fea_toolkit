"""Tests for the static solver's auto-selection of ``Linear`` vs ``Newton``.

Covers :func:`_resolve_algorithm`, :meth:`AnalysisBuilder._model_is_linear`, and
the end-to-end recording of ``result["solver_algorithm_used"]`` by
:meth:`AnalysisBuilder.run_static_analysis`.
"""

import openseespy.opensees as ops

from fea_toolkit.model.sap_data import (
    FrameElement,
    ISection,
    JointLoad,
    LoadPattern,
    Material,
    Node,
    Restraint,
    SAPModelData,
)
from fea_toolkit.opensees._runner_static import _resolve_algorithm
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model


def _cantilever_md() -> SAPModelData:
    """A minimal 2-node elastic cantilever with a single horizontal tip load."""
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
        "2": Node(node_id="2", node_tag=2, x=0, y=0, z=5),
    }
    restraints = {"1": Restraint([1, 1, 1, 1, 1, 1])}
    materials = {"Steel": Material(name="Steel", type="Steel", E_mod=2e11, unit_weight=77000)}
    sections = {
        "UB100": ISection(
            name="UB100",
            shape="I/Wide Flange",
            material="Steel",
            A=0.01,
            I33=1e-4,
            I22=1e-5,
            J=1e-6,
            depth=0.1,
            bf=0.06,
            tf=0.008,
            tw=0.005,
        ),
    }
    return SAPModelData(
        nodes=nodes,
        restraints=restraints,
        materials=materials,
        sections=sections,
        frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
        area_elements={},
        frame_assignments={"1": "UB100"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other")},
        frame_dist_loads=[],
        joint_loads=[JointLoad(pattern="P1", node_id="2", fx=1000.0)],
        units={"F": "N", "L": "m", "T": "C"},
    )


def _builder(md: SAPModelData, cfg: dict) -> AnalysisBuilder:
    """Preprocess and wrap *md* in a (not yet built) AnalysisBuilder."""
    mm = preprocess_model(md, {"split_elements": False})
    return AnalysisBuilder(mm, {"verbose": False, **cfg})


def test_resolve_algorithm():
    """``auto`` resolves to ``Linear`` only for a provably-linear model."""
    assert _resolve_algorithm("auto", True) == "Linear"
    assert _resolve_algorithm("auto", False) == "Newton"
    # Explicit names pass through unchanged.
    assert _resolve_algorithm("Newton", True) == "Newton"
    assert _resolve_algorithm("Linear", False) == "Linear"
    assert _resolve_algorithm("NewtonLineSearch", True) == "NewtonLineSearch"


def test_model_is_linear_defaults():
    """The elastic, linear-transformation default config is linear."""
    ab = _builder(_cantilever_md(), {"element_type": "elasticBeamColumn"})
    assert ab._model_is_linear() is True


def test_model_is_linear_rejects_fiber():
    ab = _builder(
        _cantilever_md(),
        {"element_type": "forceBeamColumn", "create_fiber_sections": True},
    )
    assert ab._model_is_linear() is False


def test_model_is_linear_rejects_pdelta():
    ab = _builder(
        _cantilever_md(), {"element_type": "elasticBeamColumn", "geom_transf_type": "PDelta"}
    )
    assert ab._model_is_linear() is False


def test_model_is_linear_rejects_lumped_hinges():
    ab = _builder(_cantilever_md(), {"element_type": "elasticBeamColumn", "hinge_model": "lumped"})
    assert ab._model_is_linear() is False


def test_model_is_linear_rejects_wall_macro_element():
    """A wall macro-element (SFI_MVLEM_3D / MVLEM_3D) makes the model nonlinear.

    The wall fibre materials (ConcreteCM / Steel02) have load-dependent
    tangents, so ``auto`` must not select ``Linear`` for a wall-only model even
    when no frame-section or layered-shell nonlinearity is present.
    """
    md = _cantilever_md()
    mm = preprocess_model(md, {"split_elements": False})
    # A wall-only model: drop the frames and attach one wall macro-element.
    mm.frame_elements = {}
    mm.wall_elements = {"W1": object()}
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "verbose": False})
    assert ab._model_is_linear() is False


def test_run_static_uses_linear_for_linear_model():
    """A linear-elastic model solves with a direct ``Linear`` solve under ``auto``."""
    ab = _builder(_cantilever_md(), {"element_type": "elasticBeamColumn"})
    try:
        ab.build_domain()
        result = ab.run_static_analysis(pattern_scales={"P1": 1.0})
        assert result["solver_algorithm_used"] == "Linear"
    finally:
        ops.wipe()


def test_run_static_uses_newton_for_nonlinear_model():
    """A P-Delta model is nonlinear, so ``auto`` resolves to ``Newton``."""
    ab = _builder(
        _cantilever_md(), {"element_type": "elasticBeamColumn", "geom_transf_type": "PDelta"}
    )
    try:
        ab.build_domain()
        result = ab.run_static_analysis(pattern_scales={"P1": 1.0})
        assert result["solver_algorithm_used"] == "Newton"
    finally:
        ops.wipe()
