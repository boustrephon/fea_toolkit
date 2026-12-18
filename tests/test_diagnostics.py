"""Tests for the static-solver failure diagnostics (``opensees/diagnostics.py``)."""

import openseespy.opensees as ops
import pytest

from fea_toolkit.model.mesh_model import MeshModel
from fea_toolkit.model.sap_data import (
    FrameElement,
    ISection,
    LoadPattern,
    Material,
    Node,
    Restraint,
    SAPModelData,
    ShellSection,
)
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.diagnostics import (
    AnalysisDiagnostic,
    Finding,
    _probe_eigenvalues,
    diagnose_static_failure,
)
from fea_toolkit.opensees.preprocessor import preprocess_model


@pytest.fixture(autouse=True)
def _clean_ops():
    """OpenSees global state must be clean so the eigen probe sees no stale domain."""
    ops.wipe()
    yield
    ops.wipe()


def _cantilever_md() -> SAPModelData:
    """A minimal 2-node elastic cantilever (properly restrained, no loads needed)."""
    nodes = {
        "1": Node(node_id="1", node_tag=1, x=0, y=0, z=0),
        "2": Node(node_id="2", node_tag=2, x=0, y=0, z=5),
    }
    return SAPModelData(
        nodes=nodes,
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        materials={"Steel": Material(name="Steel", type="Steel", E_mod=2e11, unit_weight=77000)},
        sections={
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
            )
        },
        frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
        area_elements={},
        frame_assignments={"1": "UB100"},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        load_patterns={"DEAD": LoadPattern(name="DEAD", pattern_type="DEAD")},
        frame_dist_loads=[],
    )


def test_finding_render_and_rows():
    """render() and to_table_rows() format a finding."""
    d = AnalysisDiagnostic(
        mode="failed",
        findings=[Finding("B2", "WARNING", "Thin shell", "FSP2 detail", "Confirm thickness")],
        summary="Diagnostics (failed): 1 warning",
    )
    text = d.render()
    assert "WARNING  B2: Thin shell" in text
    assert "→ Confirm thickness" in text
    rows = d.to_table_rows()
    assert rows == [
        {
            "Code": "B2",
            "Severity": "WARNING",
            "Issue": "Thin shell",
            "Detail": "FSP2 detail",
            "Recommendation": "Confirm thickness",
        }
    ]


def test_diagnose_healthy_cantilever_no_findings():
    """A well-restrained linear model with 'auto' yields no findings."""
    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "verbose": False})
    diag = diagnose_static_failure(ab, mode="failed")
    assert diag.findings == []
    assert "no issues found" in diag.summary


def test_probe_eigenvalues_works_on_massless_model():
    """The stiffness probe returns finite eigenvalues without seismic mass.

    OpenSees's ``eigen`` command only poses the generalised problem ``Kφ = λMφ``,
    so a massless domain would otherwise degrade the probe to ``(None, None)``
    and silently skip the A3/B1 checks.  The probe poses ``M = I`` (unit mass)
    and must restore the real masses afterwards.
    """
    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "verbose": False})
    ab.build_domain()
    lam_min, lam_max = _probe_eigenvalues(ab)
    # A healthy cantilever is not a mechanism, so the smallest stiffness
    # eigenvalue is positive and finite.
    assert lam_min is not None and lam_min > 0
    assert lam_max is not None and lam_max >= lam_min
    # The probe must not leave unit mass behind on the free node.
    assert list(ops.nodeMass(2)) == [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


def test_probe_eigenvalues_reports_axial_stiffness_as_lam_max():
    """λ_max is the largest genuine stiffness eigenvalue, not a sentinel.

    The probe bounds its request by the free-DOF count (six here), so a DBL_MAX
    sentinel or an over-requesting trailing zero leaking into λ_max would
    corrupt it; the largest genuine eigenvalue is the axial stiffness
    ``EA/L = 2e11·0.01/5 = 4e8``.
    """
    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "verbose": False})
    ab.build_domain()
    _, lam_max = _probe_eigenvalues(ab)
    assert lam_max is not None
    assert lam_max == pytest.approx(2e11 * 0.01 / 5, rel=1e-6)


def test_diagnose_newton_on_linear_flags_c1():
    """C1 fires when an iterative Newton is requested on a linear model."""
    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    ab = AnalysisBuilder(
        mm, {"element_type": "elasticBeamColumn", "solver_algorithm": "Newton", "verbose": False}
    )
    diag = diagnose_static_failure(ab, mode="failed")
    codes = [f.code for f in diag.findings]
    assert "C1" in codes
    c1 = next(f for f in diag.findings if f.code == "C1")
    assert "Linear" in c1.recommendation


def test_diagnose_thin_shell_flags_b2():
    """B2 fires for a shell section with a distinct bending thickness + modifier."""
    mesh = MeshModel(
        nodes={},
        frame_elements={},
        frame_assignments={},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        sections={
            "FSP2": ShellSection(
                name="FSP2",
                shape="Shell",
                material="Q355",
                thickness=0.00612,
                bend_thick=0.04714,
                stiffness_modifiers={"M22Mod": 0.001},
            )
        },
    )
    ab = AnalysisBuilder(mesh, {"element_type": "elasticBeamColumn"})
    diag = diagnose_static_failure(ab, mode="failed")
    b2 = next((f for f in diag.findings if f.code == "B2"), None)
    assert b2 is not None
    assert "FSP2" in b2.detail
    assert "7.7×" in b2.detail


def test_diagnose_link_method_element_flags_b3():
    """B3 fires when rigid links are modelled as stiff beams (link_method='element')."""
    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "link_method": "element"})
    diag = diagnose_static_failure(ab, mode="failed")
    assert any(f.code == "B3" for f in diag.findings)


def test_run_static_failure_appends_diagnostics():
    """A failing solve raises RuntimeError with the diagnostic text appended."""
    md = _cantilever_md()
    md.restraints = {}  # no support → a floating rigid-body → singular solve
    mm = preprocess_model(md, {"split_elements": False})
    ab = AnalysisBuilder(mm, {"element_type": "elasticBeamColumn", "verbose": False})
    try:
        ab.build_domain()
        with pytest.raises(RuntimeError) as excinfo:
            ab.run_static_analysis(pattern_scales={"DEAD": 1.0})
        msg = str(excinfo.value)
        assert "Static analysis failed to converge" in msg
        assert "floating component" in msg  # the A2 finding
    finally:
        ops.wipe()


def test_diagnose_verb_renders_findings_as_table():
    """The diagnose verb returns a TABLE result carrying the B2 finding."""
    from fea_toolkit.workflow.steps import TABLE, Step, StepContext
    from fea_toolkit.workflow.verbs import run_diagnose

    mesh = MeshModel(
        nodes={},
        frame_elements={},
        frame_assignments={},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        sections={
            "FSP2": ShellSection(
                name="FSP2",
                shape="Shell",
                material="Q355",
                thickness=0.00612,
                bend_thick=0.04714,
                stiffness_modifiers={"M22Mod": 0.001},
            )
        },
    )
    context = StepContext(model_data=_cantilever_md(), model=mesh)
    results = run_diagnose(context, Step(verb="diagnose", params={}))
    assert len(results) == 1
    assert results[0].kind == TABLE
    assert "B2" in str(results[0].payload.rows)
    assert "FSP2" in str(results[0].payload.rows)


def test_diagnose_verb_is_registered():
    """The diagnose verb is in the manifest with the right shape."""
    from fea_toolkit.workflow import STEP_SPECS

    spec = STEP_SPECS["diagnose"]
    assert spec.kind == "table"
    assert spec.needs == ("geometry",)
    assert "diagnostics.md" in spec.docs


def test_diagnose_build_domain_delegates_out_of_process():
    """``build_domain=True`` runs the build + eigen probe in an isolated subprocess.

    The build calls ``ops.wipe()``, so a proactive ``diagnose`` step must not run
    it in-process and wipe the caller's live domain — it delegates to the
    ``subprocess_driver`` and reads the diagnostic back from ``meta.json``.
    """
    from fea_toolkit.workflow.steps import TABLE, Step, StepContext
    from fea_toolkit.workflow.verbs import run_diagnose

    mm = preprocess_model(_cantilever_md(), {"split_elements": False})
    context = StepContext(model_data=_cantilever_md(), model=mm)
    results = run_diagnose(context, Step(verb="diagnose", params={"build_domain": True}))
    assert len(results) == 1
    assert results[0].kind == TABLE
    # A healthy cantilever has no findings, so the diagnostic reports OK.
    ok_row = ("—", "OK", "No issues found — the model should solve.", "", "")
    assert results[0].payload.rows == (ok_row,)


def test_bending_thickness_modifier():
    """EpModifier = bend_thick / thickness when a distinct BendThick exists.

    The three-knob mapping (E scaled by thickness/bend_thick, h = bend_thick,
    EpModifier = bend_thick/thickness) preserves membrane, bending and
    transverse-shear stiffness exactly; the EpModifier component is
    ``bend_thick / thickness`` (not cubed — the cubed form under-counted the
    transverse shear by ``(bend/t)²``).
    """
    from fea_toolkit.opensees.shell_families import bending_thickness_modifier

    fsp2 = ShellSection(
        name="FSP2", shape="Shell", material="Q355", thickness=0.00612, bend_thick=0.04714
    )
    assert bending_thickness_modifier(fsp2) == pytest.approx(0.04714 / 0.00612)

    # No distinct bend_thick → 1.0 (no change — the pre-fix behaviour).
    plain = ShellSection(name="Slab", shape="Shell", material="C30", thickness=0.2)
    assert bending_thickness_modifier(plain) == 1.0

    # bend_thick equal to thickness → 1.0.
    eq = ShellSection(name="Eq", shape="Shell", material="C30", thickness=0.2, bend_thick=0.2)
    assert bending_thickness_modifier(eq) == pytest.approx(1.0)

    # bend_thick <= 0 → treated as unspecified (1.0), never zeroing the bending.
    zero = ShellSection(name="Zero", shape="Shell", material="C30", thickness=0.2, bend_thick=0.0)
    assert bending_thickness_modifier(zero) == 1.0


def test_isotropic_membrane_plate_section_applies_modifiers():
    """The isotropic emitter applies F11Mod/M11Mod/BendThick, preserving stiffness."""
    from fea_toolkit.opensees.shell_families import isotropic_membrane_plate_section

    # Unity modifiers + no BendThick → (E, thickness, 1.0).
    plain = ShellSection(name="Slab", shape="Shell", material="C30", thickness=0.2)
    e_eff, h, ep = isotropic_membrane_plate_section(plain, 3.0e10, 0.2)
    assert e_eff == pytest.approx(3.0e10)
    assert h == pytest.approx(0.2)
    assert ep == pytest.approx(1.0)

    # Isotropic reduction: F11Mod=0.5, M11Mod=0.5 → E halved, EpModifier = 1.0.
    reduced = ShellSection(
        name="Red",
        shape="Shell",
        material="C30",
        thickness=0.2,
        stiffness_modifiers={"F11Mod": 0.5, "M11Mod": 0.5},
    )
    e_eff, h, ep = isotropic_membrane_plate_section(reduced, 3.0e10, 0.2)
    assert e_eff == pytest.approx(1.5e10)
    assert h == pytest.approx(0.2)
    assert ep == pytest.approx(1.0)

    # A non-unity transverse-shear modifier is not representable → rejected.
    from pytest import raises

    bad = ShellSection(
        name="Bad",
        shape="Shell",
        material="C30",
        thickness=0.2,
        stiffness_modifiers={"V13Mod": 0.5},
    )
    with raises(ValueError):
        isotropic_membrane_plate_section(bad, 3.0e10, 0.2)


def test_b2_does_not_flag_orthotropic_modifiers_when_applied():
    """B2 no longer flags orthotropic modifiers — they are honoured by the builder."""
    mesh = MeshModel(
        nodes={},
        frame_elements={},
        frame_assignments={},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        sections={
            "DECK": ShellSection(
                name="DECK",
                shape="Shell",
                material="Q355",
                thickness=0.00612,
                bend_thick=0.04714,
                stiffness_modifiers={"M11Mod": 1.0, "M22Mod": 0.001},
            )
        },
    )
    ab = AnalysisBuilder(mesh, {"element_type": "elasticBeamColumn"})
    diag = diagnose_static_failure(ab, mode="failed")
    b2 = next((f for f in diag.findings if f.code == "B2"), None)
    # B2 still fires for the distinct BendThick and the extreme M22Mod, but no
    # longer for the orthotropy itself (it is applied as an orthotropic section).
    assert b2 is not None
    assert "orthotropic" not in b2.detail
    assert "cannot reproduce" not in b2.detail
