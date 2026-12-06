"""PyNite importer tests — skipped when PyNiteFEA is unavailable.

The importer is the inverse of ``PyniteBuilder``; ``test_round_trip_through_builder``
verifies the fields that pair actually round-trips — node coordinates, section
``A/I22/I33/J``, material ``E/G/nu/unit_weight``, member connectivity and roll
angle, support restraints, and the single nodal force vector.  It does not claim
a lossless conversion or exercise member loads such as ``Mz``.
"""

import pytest

Pynite = pytest.importorskip("Pynite")

from fea_toolkit.model.mesh_model import MeshModel
from fea_toolkit.model.sap_data import (
    FrameElement,
    JointLoad,
    LoadPattern,
    Material,
    Node,
    Restraint,
    Section,
)
from fea_toolkit.pynite import PyniteBuilder, import_femodel3d


def _mesh():
    return MeshModel(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=0.0, y=0.0, z=10.0),
        },
        frame_elements={
            "1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2", angle=30.0)
        },
        frame_assignments={"1": "COL"},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        materials={
            "Steel": Material(
                name="Steel",
                type="Steel",
                E_mod=2.0e11,
                G_mod=7.7e10,
                nu=0.3,
                unit_weight=78500.0,
                Fy=2.5e8,
            )
        },
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                A=0.1,
                I22=1.0e-3,
                I33=2.0e-3,
                J=1.0e-5,
            )
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        joint_loads=[JointLoad(pattern="LAT", node_id="2", fx=1.0e4, fy=-2.0e3, fz=-3.0e3)],
        load_patterns={"LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0)},
        units={"F": "N", "L": "m", "T": "C"},
    )


def test_round_trip_through_builder():
    mesh = _mesh()
    py_model = PyniteBuilder(mesh).build()
    mesh2 = import_femodel3d(py_model, units=mesh.units)

    # Nodes: coordinates round-trip through the Z↔Y transform.
    for nid in mesh.nodes:
        assert mesh2.nodes[nid].x == pytest.approx(mesh.nodes[nid].x)
        assert mesh2.nodes[nid].y == pytest.approx(mesh.nodes[nid].y)
        assert mesh2.nodes[nid].z == pytest.approx(mesh.nodes[nid].z)

    # Sections: A/I22/I33/J round-trip (Iy↔I22, Iz↔I33).
    sec, sec2 = mesh.sections["COL"], mesh2.sections["COL"]
    assert pytest.approx(sec.A) == sec2.A
    assert pytest.approx(sec.I22) == sec2.I22
    assert pytest.approx(sec.I33) == sec2.I33
    assert pytest.approx(sec.J) == sec2.J
    assert sec2.material == "Steel"

    # Materials: E/G/nu/unit_weight round-trip (rho = unit_weight).
    mat, mat2 = mesh.materials["Steel"], mesh2.materials["Steel"]
    assert mat2.E_mod == pytest.approx(mat.E_mod)
    assert mat2.G_mod == pytest.approx(mat.G_mod)
    assert mat2.nu == pytest.approx(mat.nu)
    assert mat2.unit_weight == pytest.approx(mat.unit_weight)

    # Members: connectivity + roll angle round-trip.
    e, e2 = mesh.frame_elements["1"], mesh2.frame_elements["1"]
    assert e2.node_i == e.node_i and e2.node_j == e.node_j
    assert e2.angle == pytest.approx(e.angle)

    # Supports: restraint DOFs round-trip.
    assert mesh2.restraints["1"].dofs == mesh.restraints["1"].dofs

    # Joint loads: the 6-vector round-trips through the inverse transform.
    jl, jl2 = mesh.joint_loads[0], mesh2.joint_loads[0]
    assert jl2.fx == pytest.approx(jl.fx)
    assert jl2.fy == pytest.approx(jl.fy)
    assert jl2.fz == pytest.approx(jl.fz)


def test_section_shape_defaults_to_general_and_override():
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("W12x26", 0.1, 1.0e-3, 2.0e-3, 1.0e-5)
    py_model.add_member("M1", "1", "2", "Steel", "W12x26")

    # Default: shape is "General".
    mesh = import_femodel3d(py_model)
    assert mesh.sections["W12x26"].shape == "General"

    # Override via section_shapes.
    mesh = import_femodel3d(py_model, section_shapes={"W12x26": "I/Wide Flange"})
    assert mesh.sections["W12x26"].shape == "I/Wide Flange"


def test_section_dict_spec_dimensions_and_override():
    from fea_toolkit.model.sap_data import ISection

    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")

    spec = {"shape": "I/Wide Flange", "depth": 0.3, "bf": 0.2, "tf": 0.02, "tw": 0.01}

    # override=True: dims + recomputed A/I/J.
    mesh = import_femodel3d(py_model, section_shapes={"SEC1": {**spec, "override": True}})
    sec = mesh.sections["SEC1"]
    assert isinstance(sec, ISection)
    assert sec.depth == pytest.approx(0.3)
    assert sec.bf == pytest.approx(0.2)
    assert pytest.approx(0.0106) == sec.A  # recomputed from the dims

    # override=False (default): dims kept for display, PyNite's A/I/J preserved.
    mesh = import_femodel3d(py_model, section_shapes={"SEC1": spec})
    sec = mesh.sections["SEC1"]
    assert isinstance(sec, ISection)
    assert sec.depth == pytest.approx(0.3)
    assert pytest.approx(0.005) == sec.A  # PyNite's A preserved
    assert pytest.approx(8.0e-5) == sec.I33


def test_section_dict_spec_extra_shapes():
    from fea_toolkit.model.sap_data import (
        AngleSection,
        ConcreteCircularSection,
        ConcreteRectangularSection,
        DoubleAngleSection,
        TeeSection,
    )

    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    specs = {
        "A": {"shape": "Angle", "depth": 0.1, "bf": 0.1, "tf": 0.01, "tw": 0.01},
        "AA": {
            "shape": "Double Angle",
            "depth": 0.1,
            "bf": 0.1,
            "tf": 0.01,
            "tw": 0.01,
            "dis": 0.01,
        },
        "T": {"shape": "Tee", "depth": 0.1, "bf": 0.1, "tf": 0.01, "tw": 0.01},
        "CR": {"shape": "Concrete Rectangular", "depth": 0.3, "bf": 0.2},
        "CC": {"shape": "Concrete Circular", "diameter": 0.4},
    }
    for name in specs:
        py_model.add_section(name, 0.01, 1.0e-5, 1.0e-5, 1.0e-6)
        py_model.add_member(f"M{name}", "1", "2", "Steel", name)

    mesh = import_femodel3d(py_model, section_shapes=specs)
    assert isinstance(mesh.sections["A"], AngleSection)
    assert isinstance(mesh.sections["AA"], DoubleAngleSection)
    assert isinstance(mesh.sections["T"], TeeSection)
    assert isinstance(mesh.sections["CR"], ConcreteRectangularSection)
    assert isinstance(mesh.sections["CC"], ConcreteCircularSection)


def test_resolve_backend():
    from fea_toolkit.pynite import resolve_backend

    assert resolve_backend("opensees") == "opensees"
    assert resolve_backend("pynite") == "pynite"  # PyNite present (file importorskip'd)
    assert resolve_backend("auto") in ("opensees", "pynite")
    with pytest.raises(ValueError):
        resolve_backend("bogus")


def test_modal_analysis_backend_dispatch():
    from fea_toolkit.analysis import run_modal_analysis

    mesh = _mesh()
    # Give it a self-weight pattern so the PyNite backend has member mass.
    mesh.load_patterns["DEAD"] = LoadPattern(
        name="DEAD", pattern_type="Dead", self_weight_factor=1.0
    )
    result = run_modal_analysis(mesh, n_modes=3, backend="pynite")
    assert result.analysis_type == "ModalAnalysis"
    assert result.metadata["backend"] == "pynite"
    assert len(result.data["modal"]["periods"]) == 3

    with pytest.raises(ValueError):
        run_modal_analysis(mesh, n_modes=3, backend="bogus")


def test_import_moment_point_load_direction():
    """PyNite moments map to the fea_toolkit axes consistently with nodal moments."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_member_pt_load("M1", "MY", 100.0, 5.0, "LAT")  # about PyNite Y
    py_model.add_member_pt_load("M1", "MZ", 200.0, 5.0, "LAT")  # about PyNite Z

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    point_loads = sorted(mesh.frame_point_loads, key=lambda p: p.direction)
    # MY → Z with +1; MZ → Y with −1 (aligning member moments with the nodal
    # moment transform ``from_pynite_vec6``).
    assert [(p.direction, p.load_type, round(p.value, 6)) for p in point_loads] == [
        ("Y", "Moment", -200.0),
        ("Z", "Moment", 100.0),
    ]


def test_import_preserves_tagged_static_combos():
    """Only modal-tagged combos are skipped; tagged static combos are kept."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_load_combo("DEAD", {"DEAD": 1.2}, ["static"])
    py_model.add_load_combo("Mode 1", {}, ["modal"])

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    assert "DEAD" in mesh.load_combinations
    assert mesh.load_combinations["DEAD"].entries[0].factor == pytest.approx(1.2)
    assert "Mode 1" not in mesh.load_combinations


def test_import_sums_repeated_self_weight_factors():
    """Repeated self-weight applications on one member stay explicit flagged loads."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_member_self_weight("FY", -1.0, "DEAD")
    py_model.add_member_self_weight("FY", -0.5, "DEAD")

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    # The two full-span FY self-weights are kept as explicit flagged dist loads
    # (summing to −1.5·rho·A, downward), not collapsed into a pattern factor.
    assert mesh.load_patterns["DEAD"].self_weight_factor == 0.0
    dist = [d for d in mesh.frame_dist_loads if d.pattern == "DEAD"]
    assert len(dist) == 2
    assert all(d.self_weight for d in dist)
    assert all(d.direction == "Z" for d in dist)
    rho_a = 78500.0 * 0.005  # rho × A
    assert sum(d.val_a for d in dist) == pytest.approx(-1.5 * rho_a)


def test_import_preserves_nonvertical_self_weight_as_dist_load():
    """Self-weight authored in a non-downward axis stays an explicit dist load."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_member_dist_load("M1", "FX", 10.0, 10.0, case="DEAD", self_weight=True)

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    # It is not collapsed into a self-weight factor...
    assert mesh.load_patterns["DEAD"].self_weight_factor == 0.0
    # ...but kept as an explicit distributed load in direction X.
    dist = [d for d in mesh.frame_dist_loads if d.pattern == "DEAD"]
    assert len(dist) == 1
    assert dist[0].direction == "X"
    assert dist[0].val_a == pytest.approx(10.0)


def test_split_section_names_do_not_collide():
    """A split section never overwrites an authored name or another allocation."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_node("3", 0.0, 0.0, 5.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_material("Alum", 7.0e10, 2.7e10, 0.33, 27000.0, 2.5e8)
    py_model.add_section("SEC", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    # An authored name that the "SEC" split would otherwise collide with.
    py_model.add_section("SEC [Steel]", 0.006, 8.0e-6, 9.0e-5, 3.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC")
    py_model.add_member("M2", "1", "3", "Alum", "SEC")
    py_model.add_member("M3", "1", "2", "Steel", "SEC [Steel]")

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    assert "SEC [Steel]" in mesh.sections  # the authored section is preserved
    split_names = [n for n in mesh.sections if n.startswith("SEC [Steel] #")]
    assert len(split_names) == 1
    # Frame assignments resolve to the final allocated names.
    assert mesh.frame_assignments["M1"] == split_names[0]
    assert mesh.frame_assignments["M3"] == "SEC [Steel]"


def test_import_quads_as_shell_areas():
    """A PyNite quad imports as an ``AreaElement`` with a synthesized shell."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 1.0, 0.0, 0.0)
    py_model.add_node("3", 1.0, 1.0, 0.0)
    py_model.add_node("4", 0.0, 1.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_quad("Q1", "1", "2", "3", "4", 0.1, "Steel")

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})

    assert "Q1" in mesh.area_elements
    area = mesh.area_elements["Q1"]
    assert area.node_ids == ["1", "2", "3", "4"]
    assert area.thickness == pytest.approx(0.1)

    sec = mesh.sections[mesh.area_assignments["Q1"]]
    assert sec.material == "Steel"
    assert sec.thickness == pytest.approx(0.1)

    # Round-trip: the builder reproduces the same quad from the imported mesh.
    rebuilt = PyniteBuilder(mesh).build()
    assert "Q1" in rebuilt.quads
    quad = rebuilt.quads["Q1"]
    assert [quad.i_node.name, quad.j_node.name, quad.m_node.name, quad.n_node.name] == [
        "1",
        "2",
        "3",
        "4",
    ]
    assert quad.t == pytest.approx(0.1)


def test_import_plates_as_shell_areas():
    """A PyNite rectangular plate imports as a shell area too."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 2.0, 0.0, 0.0)
    py_model.add_node("3", 2.0, 1.0, 0.0)
    py_model.add_node("4", 0.0, 1.0, 0.0)
    py_model.add_material("Conc", 3.0e10, 1.25e10, 0.2, 24000.0, 0.0)
    py_model.add_plate("P1", "1", "2", "3", "4", 0.2, "Conc")

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})

    assert "P1" in mesh.area_elements
    assert mesh.area_elements["P1"].node_ids == ["1", "2", "3", "4"]
    sec = mesh.sections[mesh.area_assignments["P1"]]
    assert sec.material == "Conc"


def test_import_quad_material_ambiguity_is_warned_and_overridable():
    """A quad whose E/nu match two materials of differing density is warned,
    and ``shell_materials`` pins the correct one."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 1.0, 0.0, 0.0)
    py_model.add_node("3", 1.0, 1.0, 0.0)
    py_model.add_node("4", 0.0, 1.0, 0.0)
    # Same E and nu, different weight density (rho).
    py_model.add_material("Light", 2.0e11, 7.7e10, 0.3, 10.0, 2.5e8)
    py_model.add_material("Heavy", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_quad("Q1", "1", "2", "3", "4", 0.1, "Heavy")

    # Without an override the importer warns and assumes the first match.
    with pytest.warns(UserWarning, match="shell_materials"):
        mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    assert mesh.sections[mesh.area_assignments["Q1"]].material == "Light"

    # The override pins the correct (dense) material.
    mesh = import_femodel3d(
        py_model,
        units={"F": "N", "L": "m", "T": "C"},
        shell_materials={"Q1": "Heavy"},
    )
    assert mesh.sections[mesh.area_assignments["Q1"]].material == "Heavy"


def test_import_quad_material_override_by_stiffness_pair():
    """An ``(E, nu)`` key in ``shell_materials`` pins shells by stiffness pair."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 1.0, 0.0, 0.0)
    py_model.add_node("3", 1.0, 1.0, 0.0)
    py_model.add_node("4", 0.0, 1.0, 0.0)
    py_model.add_material("Light", 2.0e11, 7.7e10, 0.3, 10.0, 2.5e8)
    py_model.add_material("Heavy", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_quad("Q1", "1", "2", "3", "4", 0.1, "Heavy")

    mesh = import_femodel3d(
        py_model,
        units={"F": "N", "L": "m", "T": "C"},
        shell_materials={(2.0e11, 0.3): "Heavy"},
    )
    assert mesh.sections[mesh.area_assignments["Q1"]].material == "Heavy"


def test_builder_import_round_trip_preserves_shell_material():
    """Our own build→import round-trip is lossless for shells (material + rho).

    Two materials share ``E``/``nu`` but differ in density — exactly the case
    where ``E``/``nu`` matching alone is ambiguous.  The builder records the
    material name on the quad, so the importer recovers the correct (dense)
    one instead of warning and assuming the first match.
    """
    from fea_toolkit.model.sap_data import AreaElement, ShellSection

    mesh = MeshModel(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=1.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=1.0, y=1.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=0.0, y=1.0, z=0.0),
        },
        frame_elements={},
        frame_assignments={},
        area_elements={
            "A1": AreaElement(
                area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"], thickness=0.2
            )
        },
        area_assignments={"A1": "SLAB"},
        frame_dist_loads=[],
        materials={
            "LightConc": Material(
                name="LightConc",
                type="Concrete",
                E_mod=3.0e10,
                G_mod=1.25e10,
                nu=0.2,
                unit_weight=10.0,
                Fy=0.0,
            ),
            "HeavyConc": Material(
                name="HeavyConc",
                type="Concrete",
                E_mod=3.0e10,
                G_mod=1.25e10,
                nu=0.2,
                unit_weight=24000.0,
                Fy=0.0,
            ),
        },
        sections={
            "SLAB": ShellSection(shape="Shell", name="SLAB", material="HeavyConc", thickness=0.2)
        },
        restraints={},
        load_patterns={},
        units={"F": "N", "L": "m", "T": "C"},
    )

    py_model = PyniteBuilder(mesh).build()
    mesh2 = import_femodel3d(py_model, units=mesh.units)

    assert "A1" in mesh2.area_elements
    assert mesh2.area_elements["A1"].thickness == pytest.approx(0.2)
    sec = mesh2.sections[mesh2.area_assignments["A1"]]
    assert sec.material == "HeavyConc"
    # Density round-trips: the material carries unit_weight = rho.
    assert mesh2.materials["HeavyConc"].unit_weight == pytest.approx(24000.0)


def test_import_preserves_partial_span_self_weight_as_dist_load():
    """A partial-span self-weight is preserved, not collapsed into a factor."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_member_dist_load("M1", "FY", -10.0, -10.0, 2.0, 8.0, "DEAD", self_weight=True)

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    # Not collapsed into a self-weight factor...
    assert mesh.load_patterns["DEAD"].self_weight_factor == 0.0
    # ...but kept as an explicit distributed load in the FY→Z direction, with its
    # downward (−) Z sign and its partial span intact (0.2–0.8, not widened).
    dist = [d for d in mesh.frame_dist_loads if d.pattern == "DEAD"]
    assert len(dist) == 1
    assert dist[0].direction == "Z"
    assert dist[0].val_a == pytest.approx(-10.0)
    assert dist[0].val_b == pytest.approx(-10.0)
    assert dist[0].rdist_a == pytest.approx(0.2)
    assert dist[0].rdist_b == pytest.approx(0.8)


def test_import_lowercase_member_local_moments():
    """Member-local PyNite moments (Mx/My/Mz) map to LocalX/LocalY/LocalZ.

    The importer reverses the builder's orientation offset (``rotation = angle +
    delta``), so a member-local moment maps 1:1 with no sign flip.  Rebuilding
    the member restores the original signs.
    """
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.add_member_pt_load("M1", "Mx", 10.0, 5.0, "LAT")
    py_model.add_member_pt_load("M1", "My", 20.0, 5.0, "LAT")
    py_model.add_member_pt_load("M1", "Mz", 30.0, 5.0, "LAT")

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    point_loads = sorted(mesh.frame_point_loads, key=lambda p: p.direction)
    assert [(p.direction, p.load_type, round(p.value, 6)) for p in point_loads] == [
        ("LocalX", "Moment", 10.0),
        ("LocalY", "Moment", 20.0),
        ("LocalZ", "Moment", 30.0),
    ]

    # Rebuilding the PyNite member restores the original positive My/Mz.
    rebuilt = PyniteBuilder(mesh).build()
    loads = {load[0]: load[1] for load in rebuilt.members["M1"].PtLoads}
    assert loads["Mx"] == pytest.approx(10.0)
    assert loads["My"] == pytest.approx(20.0)
    assert loads["Mz"] == pytest.approx(30.0)


def test_import_preserves_bidirectional_support_springs():
    """Bidirectional PyNite support springs map to point_springs."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.def_support_spring("2", "DX", 100.0)  # → fea_toolkit UX
    py_model.def_support_spring("2", "DY", 200.0)  # → fea_toolkit UZ

    mesh = import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
    springs = {s.node_id: s.stiffness for s in mesh.point_springs}
    assert "2" in springs
    assert springs["2"][0] == pytest.approx(100.0)  # UX ← DX
    assert springs["2"][2] == pytest.approx(200.0)  # UZ ← DY


def test_import_rejects_unidirectional_support_springs():
    """A compression/tension-only PyNite spring is rejected, not dropped."""
    py_model = Pynite.FEModel3D()
    py_model.add_node("1", 0.0, 0.0, 0.0)
    py_model.add_node("2", 0.0, 10.0, 0.0)
    py_model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 78500.0, 2.5e8)
    py_model.add_section("SEC1", 0.005, 7.0e-6, 8.0e-5, 2.0e-6)
    py_model.add_member("M1", "1", "2", "Steel", "SEC1")
    py_model.def_support_spring("2", "DX", 100.0, "+")
    with pytest.raises(NotImplementedError, match="unidirectional"):
        import_femodel3d(py_model, units={"F": "N", "L": "m", "T": "C"})
