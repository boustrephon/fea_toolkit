"""Orthotropic shell-section stiffness (P69) — ``ElasticOrthotropic`` + ``PlateFiber``.

Verifies the mapping from SAP2000 anisotropic ``stiffness_modifiers`` to the
``nDMaterial ElasticOrthotropic`` constants, and that the builder emits an
orthotropic ``PlateFiber`` section for such sections (rather than silently
dropping the directional modifiers).
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.model.mesh_model import MeshModel
from fea_toolkit.model.sap_data import AreaElement, Material, Node, ShellSection
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
from fea_toolkit.opensees.shell_families import (
    is_orthotropic_section,
    orthotropic_plate_constants,
)

# ── Predicate ──────────────────────────────────────────────────────────


def test_is_orthotropic_section():
    fsp2 = ShellSection(
        name="FSP2",
        shape="Shell",
        material="Q355",
        thickness=0.00612,
        bend_thick=0.04714,
        stiffness_modifiers={"M11Mod": 1.0, "M22Mod": 0.001},
    )
    assert is_orthotropic_section(fsp2)

    membrane = ShellSection(
        name="M",
        shape="Shell",
        material="Q355",
        thickness=0.1,
        stiffness_modifiers={"F11Mod": 1.0, "F22Mod": 0.8},
    )
    assert is_orthotropic_section(membrane)

    iso = ShellSection(
        name="Iso",
        shape="Shell",
        material="C30",
        thickness=0.2,
        stiffness_modifiers={"F11Mod": 1.0, "F22Mod": 1.0, "M11Mod": 1.0, "M22Mod": 1.0},
    )
    assert not is_orthotropic_section(iso)

    none = ShellSection(name="None", shape="Shell", material="C30", thickness=0.2)
    assert not is_orthotropic_section(none)


# ── The modifier → orthotropic-constant inversion ───────────────────────


def _bending_stiffness_per_h3(consts):
    """``Ex/(1 - vxy·vyx)`` — the orthotropic plate bending stiffness ÷ h³/12."""
    vyx = consts["vxy"] * consts["Ey"] / consts["Ex"]
    denom = 1.0 - consts["vxy"] * vyx
    return consts["Ex"] / denom, consts["Ey"] / denom


def test_orthotropic_plate_constants_bending_roundtrip():
    """The orthotropic bending stiffness equals M11Mod·E/(1-ν²) and M22Mod·E/(1-ν²)."""
    E, nu = 2.0e9, 0.25
    mods = {"M11Mod": 1.0, "M22Mod": 0.5, "M12Mod": 0.9}
    c = orthotropic_plate_constants(E, nu, mods)
    dxx, dyy = _bending_stiffness_per_h3(c)
    assert dxx == pytest.approx(mods["M11Mod"] * E / (1 - nu * nu), rel=1e-12)
    assert dyy == pytest.approx(mods["M22Mod"] * E / (1 - nu * nu), rel=1e-12)
    assert c["Gxy"] == pytest.approx(mods["M12Mod"] * E / (2 * (1 + nu)))


def test_orthotropic_plate_constants_membrane_fallback():
    """When bending is isotropic, the membrane modifiers drive the orthotropy."""
    E, nu = 2.0e9, 0.2
    mods = {"M11Mod": 1.0, "M22Mod": 1.0, "F11Mod": 1.0, "F22Mod": 0.7, "F12Mod": 0.8}
    c = orthotropic_plate_constants(E, nu, mods)
    dxx, dyy = _bending_stiffness_per_h3(c)
    assert dxx == pytest.approx(mods["F11Mod"] * E / (1 - nu * nu), rel=1e-12)
    assert dyy == pytest.approx(mods["F22Mod"] * E / (1 - nu * nu), rel=1e-12)
    assert c["Gxy"] == pytest.approx(mods["F12Mod"] * E / (2 * (1 + nu)))


def test_orthotropic_plate_constants_isotropic_limit():
    """Isotropic modifiers give Ex = Ey = E (no correction, no directionality)."""
    E, nu = 2.0e9, 0.25
    c = orthotropic_plate_constants(E, nu, {"M11Mod": 1.0, "M22Mod": 1.0})
    assert c["Ex"] == pytest.approx(E)
    assert c["Ey"] == pytest.approx(E)
    assert c["vxy"] == pytest.approx(nu)


# ── Builder integration — the orthotropic branch ────────────────────────


def _orthotropic_quad_mesh(mods):
    return MeshModel(
        nodes={
            "n1": Node(node_id="n1", node_tag=101, x=0.0, y=0.0, z=0.0),
            "n2": Node(node_id="n2", node_tag=102, x=1.0, y=0.0, z=0.0),
            "n3": Node(node_id="n3", node_tag=103, x=1.0, y=1.0, z=0.0),
            "n4": Node(node_id="n4", node_tag=104, x=0.0, y=1.0, z=0.0),
        },
        materials={
            "steel": Material(
                name="steel",
                type="Steel",
                E_mod=2.0e11,
                nu=0.3,
                unit_weight=0.0,
                unit_mass=0.0,
            ),
        },
        sections={
            "DECK": ShellSection(
                name="DECK",
                shape="Shell",
                material="steel",
                thickness=0.00612,
                bend_thick=0.04714,
                stiffness_modifiers=mods,
            ),
        },
        frame_elements={},
        frame_assignments={},
        area_elements={
            "A1": AreaElement(
                area_id="A1",
                area_tag=201,
                node_ids=["n1", "n2", "n3", "n4"],
                thickness=0.00612,
            ),
        },
        area_assignments={"A1": "DECK"},
        frame_dist_loads=[],
        material_tags={},
        section_tags={},
        shell_sec_tags={},
        shell_sec_variants={},
        frame_element_types={},
        area_element_types={},
        offset_rigid_links=[],
        edge_constraint_args=[],
        edge_loads_from_areas=[],
        loads_only_area_ids=set(),
        base_z=0.0,
        units={"F": "N", "L": "m", "T": "C"},
    )


class TestOrthotropicShellBuild:
    def teardown_method(self):
        ops.wipe()

    def test_build_emits_orthotropic_plate_fiber(self):
        """An anisotropic section builds an ElasticOrthotropic + PlateFiber section."""
        mesh = _orthotropic_quad_mesh({"M11Mod": 1.0, "M22Mod": 0.001})
        builder = AnalysisBuilder(mesh, {"create_shells": True, "verbose": False})
        builder.build_domain()
        assert "DECK" in builder._shell_sec_tags
        assert hasattr(builder, "_next_ortho_mat_tag")
        assert builder._next_ortho_mat_tag > 2000000

    def test_isotropic_section_still_uses_membrane_plate(self):
        mesh = _orthotropic_quad_mesh({"F11Mod": 1.0, "F22Mod": 1.0, "M11Mod": 1.0, "M22Mod": 1.0})
        builder = AnalysisBuilder(mesh, {"create_shells": True, "verbose": False})
        builder.build_domain()
        assert "DECK" in builder._shell_sec_tags
        assert not hasattr(builder, "_next_ortho_mat_tag")


# ── Closed-form / mechanism — one-way bending ───────────────────────────


def _solve_simply_supported_square(constants, h, section="platefiber"):
    """Build and solve a simply-supported square plate of the orthotropic material.

    ``section`` selects the OpenSees wrapper around the material: ``"platefiber"``
    (default, exact ``h³/12`` through-thickness integration) or ``"layered"``
    (the old three-layer ``LayeredShell`` midpoint rule, ``h³/13.5``).
    """
    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    n = 4
    nodes = {}
    t = 1
    for j in range(n + 1):
        for i in range(n + 1):
            ops.node(t, i / n, j / n, 0.0)
            nodes[(i, j)] = t
            t += 1
    ops.nDMaterial(
        "ElasticOrthotropic",
        10,
        constants["Ex"],
        constants["Ey"],
        constants["Ez"],
        constants["vxy"],
        constants["vyz"],
        constants["vzx"],
        constants["Gxy"],
        constants["Gyz"],
        constants["Gzx"],
    )
    if section == "layered":
        ops.section("LayeredShell", 1, 3, 10, h)
    else:
        ops.section("PlateFiber", 1, 10, h)
    et = 100
    for j in range(n):
        for i in range(n):
            ops.element(
                "ShellDKGQ",
                et,
                nodes[(i, j)],
                nodes[(i + 1, j)],
                nodes[(i + 1, j + 1)],
                nodes[(i, j + 1)],
                1,
            )
            et += 1
    for (i, j), nd in nodes.items():
        if (i in (0, n)) or (j in (0, n)):
            ops.fix(nd, 0, 0, 1, 0, 0, 1)
        else:
            ops.fix(nd, 0, 0, 0, 0, 0, 1)
    ops.fix(nodes[(0, 0)], 1, 1, 0, 0, 0, 0)
    ops.fix(nodes[(n, 0)], 0, 1, 0, 0, 0, 0)
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    q = 1.0e3
    da = 1.0 / n
    for (i, j), nd in nodes.items():
        ax = 0.5 if i in (0, n) else 1.0
        ay = 0.5 if j in (0, n) else 1.0
        ops.load(nd, 0, 0, -q * da * da * ax * ay, 0, 0, 0)
    ops.constraints("Plain")
    ops.numberer("RCM")
    ops.system("BandGen")
    ops.test("NormDispIncr", 1e-8, 30, 1)
    ops.algorithm("Linear")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    ops.analyze(1)
    return ops.nodeDisp(nodes[(n // 2, n // 2)])[2]


def test_one_way_bending_deflects_more():
    """A one-way deck (M22Mod ≪ 1) deflects more than the isotropic plate."""
    E, nu, h = 2.0e9, 0.25, 0.01
    iso = orthotropic_plate_constants(E, nu, {"M11Mod": 1.0, "M22Mod": 1.0})
    oneway = orthotropic_plate_constants(E, nu, {"M11Mod": 1.0, "M22Mod": 0.01})
    try:
        d_iso = _solve_simply_supported_square(iso, h)
        d_oneway = _solve_simply_supported_square(oneway, h)
    finally:
        ops.wipe()
    # One-way (soft in the 2-direction) spans only one way, so it deflects more
    # than the two-way isotropic plate.
    assert abs(d_oneway) > 1.3 * abs(d_iso)


def test_plate_fiber_gives_exact_h3_12_not_layered_midpoint():
    """PlateFiber integrates h³/12 exactly; the 3-layer LayeredShell is 12.5 % soft."""
    E, nu, h = 2.0e9, 0.25, 0.01
    iso = orthotropic_plate_constants(E, nu, {"M11Mod": 1.0, "M22Mod": 1.0})
    try:
        d_pf = _solve_simply_supported_square(iso, h, section="platefiber")
        d_ls = _solve_simply_supported_square(iso, h, section="layered")
    finally:
        ops.wipe()
    # The 3-layer midpoint rule under-counts Σ t·z² = h³/13.5 vs the exact h³/12,
    # so the LayeredShell deflects 13.5/12 ≈ 1.125× more than PlateFiber.
    assert abs(d_ls) / abs(d_pf) == pytest.approx(13.5 / 12.0, rel=1e-2)


def test_tcl_export_emits_plate_fiber_not_layered(tmp_path):
    """The Tcl-export mirror of the orthotropic section emits ``PlateFiber``.

    ``_sections.py`` and ``recorder.py`` are two spellings of the same section;
    this test keeps the Tcl mirror from drifting back to the old 3-layer
    ``LayeredShell`` (which was ~12.5 % soft in bending).
    """
    from fea_toolkit.opensees.recorder import export_mesh_model_to_tcl

    mesh = _orthotropic_quad_mesh({"M11Mod": 1.0, "M22Mod": 0.001})
    tcl_path = str(tmp_path / "ortho.tcl")
    export_mesh_model_to_tcl(mesh, tcl_path)
    with open(tcl_path) as f:
        content = f.read()
    assert "nDMaterial ElasticOrthotropic" in content
    assert "section PlateFiber" in content
    assert "section LayeredShell" not in content
