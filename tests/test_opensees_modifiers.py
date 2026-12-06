"""Modifier handling in load and mass derivation (WMod / MMod)."""

from types import SimpleNamespace

import openseespy.opensees as ops
import pytest

from fea_toolkit.model.sap_data import LoadPattern
from fea_toolkit.opensees._loads import LoadMixin


class _LoadRunner(LoadMixin):
    pass


def _mesh(modifiers=None, unit_weight=100.0, A=2.0, length=10.0):
    sec = SimpleNamespace(material="Steel", A=A, modifiers=dict(modifiers or {}))
    return SimpleNamespace(
        frame_elements={"E1": SimpleNamespace(inactive=False, node_i="1", node_j="2")},
        frame_assignments={"E1": "S"},
        sections={"S": sec},
        materials={"Steel": SimpleNamespace(unit_weight=unit_weight)},
        nodes={
            "1": SimpleNamespace(x=0.0, y=0.0, z=0.0),
            "2": SimpleNamespace(x=0.0, y=0.0, z=length),
        },
        load_patterns={},
        frame_gravity_loads=[],
        frame_dist_loads=[],
        joint_loads=[],
    )


def test_member_self_weight_wmod_defaulting():
    """WMod defaults to 1.0 only when missing/None; an explicit zero is kept."""
    runner = _LoadRunner()

    runner.mesh_model = _mesh()  # missing WMod → 1.0
    assert runner._member_self_weight("E1") == pytest.approx(2.0 * 100.0 * 10.0)

    runner.mesh_model = _mesh(modifiers={"WMod": None})  # None → 1.0
    assert runner._member_self_weight("E1") == pytest.approx(2000.0)

    runner.mesh_model = _mesh(modifiers={"WMod": 0.0})  # explicit zero → 0.0
    assert runner._member_self_weight("E1") == 0.0

    runner.mesh_model = _mesh(modifiers={"WMod": 0.5})
    assert runner._member_self_weight("E1") == pytest.approx(1000.0)


def test_member_vertical_gravity_load_applies_wmod():
    """The tributary gravity load applies WMod to the member self-weight."""
    runner = _LoadRunner()
    mesh = _mesh(modifiers={"WMod": 0.5})
    mesh.load_patterns = {
        "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1.0)
    }
    runner.mesh_model = mesh
    # A·ρ·L·WMod·swf = 2·100·10·0.5·1 = 1000 (downward, +).
    assert runner._member_vertical_gravity_load("E1", {"DEAD"}) == pytest.approx(1000.0)


def test_mesh_model_to_gravity_loads_applies_wmod():
    """The pushover gravity-load derivation applies WMod like _member_self_weight."""
    from types import SimpleNamespace

    from fea_toolkit.opensees.builder import mesh_model_to_gravity_loads

    runner = _LoadRunner()
    for wmod, expected in ((0.0, 0.0), (0.5, 1000.0), (1.0, 2000.0)):
        mesh = SimpleNamespace(
            frame_elements={"E1": SimpleNamespace(inactive=False, node_i="1", node_j="2")},
            frame_assignments={"E1": "S"},
            sections={"S": SimpleNamespace(material="Steel", A=2.0, modifiers={"WMod": wmod})},
            materials={"Steel": SimpleNamespace(unit_weight=100.0, type="Steel")},
            nodes={
                "1": SimpleNamespace(node_tag=1, x=0.0, y=0.0, z=0.0),
                "2": SimpleNamespace(node_tag=2, x=0.0, y=0.0, z=10.0),
            },
            load_patterns={
                "DEAD": LoadPattern(name="DEAD", pattern_type="Dead", self_weight_factor=1.0)
            },
            frame_gravity_loads=[],
            area_gravity_loads=[],
            joint_loads=[],
            area_uniform_loads=[],
            area_elements={},
            area_assignments={},
            units={"F": "N", "L": "m", "T": "C"},
        )
        runner.mesh_model = mesh
        # _member_self_weight is the reference conversion (A·ρ·L·WMod).
        assert runner._member_self_weight("E1") == pytest.approx(expected)
        gravity = mesh_model_to_gravity_loads(mesh, {"DEAD": 1.0})
        total = -sum(v[2] for v in gravity.values())  # downward magnitude
        assert total == pytest.approx(expected)


def test_self_weight_reaction_applies_wmod():
    """The emitted self-weight (and hence reactions) reflect a non-identity WMod."""
    from examples.sample_model import make_sample_model
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    md = make_sample_model()
    md.sections["UB300"].modifiers["WMod"] = 0.5
    mm = preprocess_model(md, {"element_type": "elasticBeamColumn", "create_shells": False})
    ab = AnalysisBuilder(mm, {})
    try:
        ab.build_domain()
        result = ab.run_static_analysis(pattern_scales={"DEAD": 1.0}, extract_reactions=True)
    finally:
        ops.wipe()
    fz = sum(r["fz"] for r in result["reactions"].values())
    # Full self-weight ≈ 3999.06 N; WMod 0.5 halves it.
    assert fz == pytest.approx(3999.0569 * 0.5, rel=1e-3)
