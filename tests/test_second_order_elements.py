"""In-basic-system geometrically-nonlinear (P-δ) elements — M1a.

Covers the four exposed elements (``dispBeamColumnNL``, ``forceBeamColumnCBDI``,
``mixedBeamColumn -geomNonlinear``, ``ElasticTimoshenkoBeam -geomNonlinear``):
each builds **and runs** a one-member cantilever, plus the closed-form shear
areas behind ``ElasticTimoshenkoBeam`` and the load-boundary subdivision gate.
"""

import math

import pytest

from fea_toolkit.model.sap_data import (
    CircularSection,
    ConcreteRectangularSection,
    FrameElement,
    GeneralSection,
    ISection,
    JointLoad,
    LoadPattern,
    Material,
    Node,
    PipeSection,
    RectangularSection,
    Restraint,
    SAPModelData,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.preprocessor import preprocess_model, span_load_subdivision_needed

_L = 3.0
_P = 1000.0
_E = 2.0e11
_G = 8.0e10
_I = 8.0e-5  # I33 (strong axis)


def _i_section() -> ISection:
    return ISection(
        name="SEC",
        shape="I/Wide Flange",
        material="Steel",
        depth=0.3,
        bf=0.15,
        tf=0.012,
        tw=0.008,
        A=5.0e-3,
        I33=_I,
        I22=7.0e-6,
        J=2.0e-7,
    )


def _cantilever(section) -> SAPModelData:
    """A one-member vertical cantilever (fixed base, free tip, lateral tip load)."""
    return SAPModelData(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=_L),
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={
            "Steel": Material(name="Steel", type="Steel", E_mod=_E, G_mod=_G, unit_weight=0.0)
        },
        sections={"SEC": section},
        frame_elements={"B1": FrameElement(elem_id="B1", elem_tag=1, node_i="1", node_j="2")},
        frame_assignments={"B1": "SEC"},
        area_elements={},
        area_assignments={},
        load_patterns={"P1": LoadPattern(name="P1", pattern_type="Other", self_weight_factor=0)},
        frame_dist_loads=[],
        joint_loads=[JointLoad(pattern="P1", node_id="2", fy=_P)],
        mass_sources={},
        groups={},
        frame_auto_mesh={},
        units={"F": "N", "L": "m", "T": "C"},
    )


def _run(md, config):
    """Preprocess, build and run one static case; return the result dict."""
    import openseespy.opensees as ops

    ops.wipe()
    try:
        mm = preprocess_model(md, {"element_type": config["element_type"]})
        builder = AnalysisBuilder(mm, config)
        builder.build_domain()
        return builder.run_static_analysis(pattern_scales={"P1": 1.0})
    finally:
        ops.wipe()


def test_fiber_geometric_nonlinear_elements_build_and_run():
    """Each of the three fiber in-basic-system P-δ elements builds and runs."""
    disps = {}
    for element_type in ("dispBeamColumnNL", "forceBeamColumnCBDI", "mixedBeamColumn"):
        res = _run(
            _cantilever(_i_section()),
            {
                "element_type": element_type,
                "create_fiber_sections": True,
                "use_elastic_sections": False,
            },
        )
        disps[element_type] = res["nodal_displacements"]["2"][1]
        assert disps[element_type] > 0.0
        assert math.isfinite(disps[element_type])
    # The three formulations agree on the elastic tip displacement.
    assert disps["forceBeamColumnCBDI"] == pytest.approx(disps["dispBeamColumnNL"], rel=0.05)
    assert disps["mixedBeamColumn"] == pytest.approx(disps["dispBeamColumnNL"], rel=0.05)


def test_elastic_timoshenko_carries_more_flexibility_than_euler_bernoulli():
    """ElasticTimoshenkoBeam adds the shear term elasticBeamColumn omits."""
    euler = _run(_cantilever(_i_section()), {"element_type": "elasticBeamColumn"})
    timoshenko = _run(_cantilever(_i_section()), {"element_type": "ElasticTimoshenkoBeam"})
    d_euler = euler["nodal_displacements"]["2"][1]
    d_tim = timoshenko["nodal_displacements"]["2"][1]
    # Shear deformation adds flexibility: strictly larger, and bounded (the
    # member is slender, so the shear term is a small fraction of the flexure).
    assert d_tim > d_euler
    assert d_tim < d_euler * 1.10


def test_elastic_timoshenko_no_shear_area_warns_and_falls_back():
    """A pipe has no closed-form shear area: warn + gross-area shear + P-δ.

    The section-tag fallback lets OpenSees substitute the gross area for the
    missing shear areas (``Avy = Avz = A``), so the tip displacement is the
    Timoshenko flexure plus shear ``P·L/(G·A)`` — not Euler-Bernoulli alone.
    """
    pipe = PipeSection(
        name="SEC",
        shape="Pipe",
        material="Steel",
        od=0.2,
        t=0.01,
        A=6.0e-3,
        I33=3.0e-5,
        I22=3.0e-5,
        J=6.0e-5,
    )
    with pytest.warns(UserWarning, match="closed-form shear area"):
        res = _run(_cantilever(pipe), {"element_type": "ElasticTimoshenkoBeam"})
    disp = res["nodal_displacements"]["2"][1]
    flex = _P * _L**3 / (3.0 * _E * 3.0e-5)
    shear = _P * _L / (_G * 6.0e-3)  # gross-area shear, Avy = Avz = A
    assert disp == pytest.approx(flex + shear, rel=1e-6)
    # The gross-area shear term is present — strictly more flexible than
    # Euler-Bernoulli — so the fallback is *not* shear-free.
    assert disp > flex


def test_elastic_timoshenko_rejects_native_jnt_offset():
    """A native ``-jntOffset`` is rejected for Timoshenko; the zero-offset path runs.

    ``ElasticTimoshenkoBeam`` reads its length from the CrdTransf, which does not
    correctly apply a native ``-jntOffset``, so the combination is rejected until
    explicit rigid arms (``rigid_offset_method='beam'``/``'mpc'``) are prepared.
    """
    import openseespy.opensees as ops

    from fea_toolkit.model.sap_data import FrameEndOffset

    md = _cantilever(_i_section())
    md.frame_end_offsets = {"B1": FrameEndOffset(end_i=0.5)}

    ops.wipe()
    try:
        mm = preprocess_model(md, {"element_type": "ElasticTimoshenkoBeam"})
        builder = AnalysisBuilder(mm, {"element_type": "ElasticTimoshenkoBeam"})
        with pytest.raises(ValueError, match="jntOffset"):
            builder.build_domain()
    finally:
        ops.wipe()

    # The zero-offset path still builds and runs.
    res = _run(_cantilever(_i_section()), {"element_type": "ElasticTimoshenkoBeam"})
    assert res["nodal_displacements"]["2"][1] > 0.0


def test_fiber_sections_reject_reduced_stiffness_modifiers():
    """A reduced-stiffness section (AMod/I2Mod/I3Mod) is rejected, not silently
    dropped, when fiber sections are requested."""
    import openseespy.opensees as ops

    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
    from fea_toolkit.opensees.preprocessor import preprocess_model

    sec = _i_section()
    sec.modifiers = {"AMod": 0.8, "I2Mod": 0.72, "I3Mod": 0.72}
    md = _cantilever(sec)
    ops.wipe()
    try:
        mm = preprocess_model(
            md, {"element_type": "forceBeamColumn", "create_fiber_sections": True}
        )
        builder = AnalysisBuilder(mm, {"create_fiber_sections": True})
        with pytest.raises(ValueError, match="cannot apply stiffness modifiers"):
            builder.build_domain()
    finally:
        ops.wipe()


def test_shear_areas_closed_forms():
    """Closed-form shear areas for rectangle / circle / I; None for the rest."""
    i = _i_section()
    assert i.shear_areas() == pytest.approx((0.3 * 0.008, 2.0 * 0.15 * 0.012))

    rect = RectangularSection(
        name="R", shape="Rectangular", material="S", depth=0.3, bf=0.2, A=0.06
    )
    assert rect.shear_areas() == pytest.approx((0.05, 0.05))  # 5/6 · 0.06

    circ = CircularSection(name="C", shape="Circle", material="S", diameter=0.2, A=0.0314)
    assert circ.shear_areas() == pytest.approx((0.02826, 0.02826), rel=1e-3)  # 9/10 · A

    rc = ConcreteRectangularSection(
        name="RC", shape="Concrete Rectangular", material="C", depth=0.3, bf=0.2, A=0.06
    )
    assert rc.shear_areas() == pytest.approx((0.05, 0.05))

    pipe = PipeSection(name="P", shape="Pipe", material="S", od=0.2, t=0.01, A=6.0e-3)
    assert pipe.shear_areas() is None
    gen = GeneralSection(name="G", shape="General", material="S", A=0.01)
    assert gen.shear_areas() is None


def test_span_load_subdivision_needed_dispbeamcolumnnl():
    # Disp-based elements drop partial-span eleLoad; mixedBeamColumn and
    # ElasticTimoshenkoBeam ignore the partial-span bounds — all four need
    # load-boundary subdivision.  forceBeamColumnCBDI applies it correctly.
    assert span_load_subdivision_needed({"element_type": "dispBeamColumnNL"}) is True
    assert span_load_subdivision_needed({"element_type": "forceBeamColumnCBDI"}) is False
    assert span_load_subdivision_needed({"element_type": "mixedBeamColumn"}) is True
    assert span_load_subdivision_needed({"element_type": "ElasticTimoshenkoBeam"}) is True
    assert span_load_subdivision_needed({"fiber_element_type": "dispBeamColumnNL"}) is True
    # Both domains are considered: an initial dropper + a non-dropper fiber
    # type still needs subdivision (and vice versa); two non-droppers do not.
    assert (
        span_load_subdivision_needed(
            {"element_type": "ElasticTimoshenkoBeam", "fiber_element_type": "forceBeamColumn"}
        )
        is True
    )
    assert (
        span_load_subdivision_needed(
            {"element_type": "forceBeamColumn", "fiber_element_type": "ElasticTimoshenkoBeam"}
        )
        is True
    )
    assert (
        span_load_subdivision_needed(
            {"element_type": "elasticBeamColumn", "fiber_element_type": "forceBeamColumn"}
        )
        is False
    )


def test_shear_areas_prefer_parsed_values():
    """Parsed AS2/AS3 win over the closed form when both are present."""
    i = _i_section()
    # Closed form: web = depth·tw, flanges = 2·bf·tf.
    assert i.shear_areas() == pytest.approx((0.3 * 0.008, 2.0 * 0.15 * 0.012))
    i.AS2 = 0.0105
    i.AS3 = 0.0203
    assert i.shear_areas() == pytest.approx((0.0105, 0.0203))
    # A single missing value falls back to the closed form.
    i.AS2 = None
    assert i.shear_areas() == pytest.approx((0.3 * 0.008, 2.0 * 0.15 * 0.012))


def test_parser_reads_as2_as3(tmp_path):
    """SAP2000 AS2/AS3 shear-area columns are parsed and preferred."""
    import json

    from fea_toolkit.io.s2k_parser import SAP2000Parser

    data = {
        "PROGRAM CONTROL": [{"ProgramName": "SAP2000", "Version": "25", "CurrUnits": "N, m, C"}],
        "JOINT COORDINATES": [
            {"Joint": 1, "XorR": 0, "Y": 0, "Z": 0},
            {"Joint": 2, "XorR": 0, "Y": 0, "Z": 3.0},
        ],
        "FRAME SECTION PROPERTIES 01 - GENERAL": [
            {
                "SectionName": "305x305x223",
                "Material": "S450",
                "Shape": "I/Wide Flange",
                "t3": 0.3379,
                "t2": 0.3254,
                "tf": 0.0305,
                "tw": 0.0305,
                "Area": 0.02852589,
                "TorsConst": 9.0622e-6,
                "I33": 0.00052861,
                "I22": 0.00017589,
                "AS2": 0.01036247,
                "AS3": 0.02020286,
            }
        ],
        "FRAME SECTION ASSIGNMENTS": [{"Frame": 1, "AnalSect": "305x305x223"}],
        "CONNECTIVITY - FRAME": [{"Frame": 1, "JointI": 1, "JointJ": 2}],
    }
    path = tmp_path / "as23.json"
    path.write_text(json.dumps(data))
    sec = SAP2000Parser.from_json(path).get_model_data().sections["305x305x223"]
    assert pytest.approx(0.01036247) == sec.AS2
    assert pytest.approx(0.02020286) == sec.AS3
    # Parsed values win over the closed form (web ≈ depth·tw ≈ 0.0103).
    assert sec.shear_areas() == pytest.approx((0.01036247, 0.02020286))
