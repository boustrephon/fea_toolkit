"""PyNite builder tests — skipped when PyNiteFEA is unavailable.

Run in an env with PyNiteFEA (Python ≥ 3.11), e.g.::

    source "$VENV/bin/activate" && python -m pytest tests/test_pynite_builder.py -q

The cantilever test is orientation-independent (``I33 == I22``), so it exercises
the basic node/section/material/load/support mapping and the Z-up→Y-up transform.
The horizontal-beam tests use ``I33 != I22`` and pin the **section orientation**:
vertical bending must use the strong axis (``I33``), horizontal bending the weak
axis (``I22``) — the exact thing the Y↔Z transform must get right.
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
from fea_toolkit.pynite import PyniteBuilder, from_pynite_point

E = 2.0e11
A = 0.1
L = 10.0
P = 1.0e4


def _cantilever_mesh(i_node_xyz, j_node_xyz, i33, i22, load):
    """Build a fixed-free two-node MeshModel under one joint load (Z-up).

    ``load`` is ``(fx, fy, fz)`` at the free (j) node in the ``LAT`` pattern.
    """
    i = Node(node_id="1", node_tag=1, x=i_node_xyz[0], y=i_node_xyz[1], z=i_node_xyz[2])
    j = Node(node_id="2", node_tag=2, x=j_node_xyz[0], y=j_node_xyz[1], z=j_node_xyz[2])
    return MeshModel(
        nodes={"1": i, "2": j},
        frame_elements={"1": FrameElement(elem_id="1", elem_tag=1, node_i="1", node_j="2")},
        frame_assignments={"1": "COL"},
        area_elements={},
        area_assignments={},
        frame_dist_loads=[],
        materials={
            "Steel": Material(
                name="Steel",
                type="Steel",
                E_mod=E,
                G_mod=E / 2.6,
                nu=0.3,
                unit_weight=0.0,
                Fy=2.5e8,
            )
        },
        sections={
            "COL": Section(
                name="COL",
                shape="I/Wide Flange",
                material="Steel",
                A=A,
                I33=i33,
                I22=i22,
                J=1.0e-5,
            )
        },
        restraints={"1": Restraint([1, 1, 1, 1, 1, 1])},
        load_patterns={"LAT": LoadPattern(name="LAT", pattern_type="Other", self_weight_factor=0)},
        joint_loads=[JointLoad(pattern="LAT", node_id="2", fx=load[0], fy=load[1], fz=load[2])],
        units={"F": "N", "L": "m", "T": "C"},
    )


def _tip_disp(mesh):
    """Build + solve ``LAT`` and return the free-node displacement in Z-up coords."""
    model = PyniteBuilder(mesh).build()
    model.add_load_combo("LAT", {"LAT": 1.0})
    model.analyze_linear()
    node = model.nodes["2"]
    return from_pynite_point(node.DX["LAT"], node.DY["LAT"], node.DZ["LAT"])


def test_vertical_cantilever_tip_deflection():
    # Vertical column (along Z), isotropic section, tip load +X.
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (P, 0.0, 0.0))
    dx, dy, dz = _tip_disp(mesh)
    expected = P * L**3 / (3.0 * E * 1.0e-3)
    assert dx == pytest.approx(expected, rel=1e-4)
    assert dy == pytest.approx(0.0, abs=1e-10)
    assert dz == pytest.approx(0.0, abs=1e-8)


def test_horizontal_beam_strong_axis_uses_i33():
    # Horizontal beam (along X), vertical tip load (our -Z) bends about the
    # strong axis → governed by I33.
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 2.0e-3, 1.0e-3, (0.0, 0.0, -P))
    dx, dy, dz = _tip_disp(mesh)
    assert dz == pytest.approx(-P * L**3 / (3.0 * E * 2.0e-3), rel=1e-4)
    assert dx == pytest.approx(0.0, abs=1e-8)
    assert dy == pytest.approx(0.0, abs=1e-8)


def test_horizontal_beam_weak_axis_uses_i22():
    # Same beam, horizontal tip load (our +Y) bends about the weak axis → I22.
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 2.0e-3, 1.0e-3, (0.0, P, 0.0))
    dx, dy, dz = _tip_disp(mesh)
    assert dy == pytest.approx(P * L**3 / (3.0 * E * 1.0e-3), rel=1e-4)
    assert dx == pytest.approx(0.0, abs=1e-8)
    assert dz == pytest.approx(0.0, abs=1e-8)


def test_build_does_not_mutate_input_materials():
    """``build()`` defaults builder-owned copies, not the caller's materials."""
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (P, 0.0, 0.0))
    mesh.materials["Steel"].E_mod = 0.0  # would be filled by apply_material_defaults

    model = PyniteBuilder(mesh).build()

    # The builder-owned copy got the default modulus; the source is untouched.
    assert model.materials["Steel"].E > 0.0
    assert mesh.materials["Steel"].E_mod == 0.0

    # The model still solves.
    model.add_load_combo("LAT", {"LAT": 1.0})
    model.analyze_linear()


def test_failed_build_preserves_input_materials():
    """A build that raises still leaves the caller's materials unchanged."""
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (P, 0.0, 0.0))
    mesh.materials["Steel"].E_mod = 0.0
    mesh.frame_elements["1"].node_j = "missing"  # _add_members raises KeyError

    with pytest.raises(KeyError):
        PyniteBuilder(mesh).build()
    assert mesh.materials["Steel"].E_mod == 0.0


def test_point_moment_direction_z_maps_to_my():
    """A point moment about global Z maps to PyNite MY (not a force direction)."""
    from fea_toolkit.model.sap_data import FramePointLoad

    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    mesh.frame_point_loads = [
        FramePointLoad(
            pattern="LAT",
            frame_id="1",
            direction="Z",
            load_type="Moment",
            value=100.0,
            rdist=1.0,
            dist=L,
        ),
        FramePointLoad(
            pattern="LAT",
            frame_id="1",
            direction="LocalZ",
            load_type="Moment",
            value=50.0,
            rdist=1.0,
            dist=L,
        ),
    ]
    model = PyniteBuilder(mesh).build()
    loads = model.members["1"].PtLoads
    by_direction = {load[0]: load[1] for load in loads}
    assert by_direction["MY"] == pytest.approx(100.0)  # global Z → MY, sign +1
    # Local Z maps 1:1 — the builder offsets the member rotation so PyNite's
    # local basis aligns with the toolkit's, so no sign flip is applied.
    assert by_direction["Mz"] == pytest.approx(50.0)


def test_release_on_member_skipped_for_missing_assignment_is_ignored():
    """A release on a member absent from the PyNite model is skipped, not applied."""
    from fea_toolkit.model.sap_data import FrameRelease

    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (P, 0.0, 0.0))
    mesh.frame_assignments["1"] = ""  # missing assignment → _add_members skips it
    mesh.frame_releases = {
        "1": FrameRelease(frame_id="1", end_i=[0, 1, 0, 0, 0, 0], end_j=[0, 0, 0, 0, 0, 0])
    }
    model = PyniteBuilder(mesh).build()  # must not raise NameError
    assert "1" not in model.members


def test_collinear_midpoint_node_does_not_subdivide_member():
    """An unrelated collinear (fixed) node does not become a support."""
    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (P, 0.0, 0.0))
    mesh.nodes["3"] = Node(node_id="3", node_tag=3, x=0.0, y=0.0, z=L / 2)
    mesh.restraints["3"] = Restraint([1, 1, 1, 1, 1, 1])

    model = PyniteBuilder(mesh).build()
    model.add_load_combo("LAT", {"LAT": 1.0})
    model.analyze_linear()

    # The member still spans 1→2 only; the fixed midpoint is not connected, so
    # the tip deflection matches the plain cantilever.
    node = model.nodes["2"]
    dx, dy, dz = from_pynite_point(node.DX["LAT"], node.DY["LAT"], node.DZ["LAT"])
    expected = P * L**3 / (3.0 * E * 1.0e-3)
    assert dx == pytest.approx(expected, rel=1e-4)
    assert dy == pytest.approx(0.0, abs=1e-10)
    assert dz == pytest.approx(0.0, abs=1e-8)


def test_edge_loads_from_areas_are_converted():
    """Preprocessed edge loads from areas are converted alongside frame loads."""
    from fea_toolkit.model.sap_data import FrameDistributedLoad

    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    mesh.frame_dist_loads = []
    mesh.edge_loads_from_areas = [
        FrameDistributedLoad(
            pattern="LAT",
            frame_id="1",
            direction="Z",
            load_type="Force",
            shape="Uniform",
            val_a=5.0,
            val_b=5.0,
            rdist_a=0.0,
            rdist_b=1.0,
            dist_a=0.0,
            dist_b=L,
        )
    ]
    model = PyniteBuilder(mesh).build()
    loads = model.members["1"].DistLoads
    assert len(loads) == 1
    assert loads[0][0] == "FY"  # global Z → FY
    assert loads[0][1] == pytest.approx(5.0)


def test_local_transverse_load_maps_1to1_for_vertical_member():
    """LocalY/LocalZ loads map 1:1 for vertical and horizontal members."""
    from fea_toolkit.model.sap_data import FramePointLoad

    # Upward-vertical member: the builder offsets the rotation so the local bases
    # align, so a local transverse load maps 1:1 with no sign flip.
    vmesh = _cantilever_mesh((0.0, 0.0, 0.0), (0.0, 0.0, L), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    vmesh.frame_point_loads = [
        FramePointLoad(
            pattern="LAT",
            frame_id="1",
            direction="LocalY",
            load_type="Force",
            value=10.0,
            rdist=0.5,
            dist=L / 2,
        )
    ]
    vmodel = PyniteBuilder(vmesh).build()
    vloads = vmodel.members["1"].PtLoads
    assert vloads[0][0] == "Fy"
    assert vloads[0][1] == pytest.approx(10.0)

    # Horizontal member: no flip.
    hmesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    hmesh.frame_point_loads = [
        FramePointLoad(
            pattern="LAT",
            frame_id="1",
            direction="LocalY",
            load_type="Force",
            value=10.0,
            rdist=0.5,
            dist=L / 2,
        )
    ]
    hmodel = PyniteBuilder(hmesh).build()
    hloads = hmodel.members["1"].PtLoads
    assert hloads[0][0] == "Fy"
    assert hloads[0][1] == pytest.approx(10.0)


def test_diagonal_member_local_load_uses_roll_delta():
    """A diagonal member (nonzero roll) maps a local transverse load to the CSI
    local axis in the solved reaction, not only in stored load data."""
    import numpy as np

    from fea_toolkit.model.geometry import get_local_axes
    from fea_toolkit.model.sap_data import FramePointLoad
    from fea_toolkit.pynite import from_pynite_vec6

    # A near-vertical member (a slight +Y lean) requires a nonzero
    # ``_member_roll_delta`` (90° here); I33 != I22 keeps it orientation-sensitive.
    i_xyz = (0.0, 0.0, 0.0)
    j_xyz = (0.0, 0.1, L)
    mesh = _cantilever_mesh(i_xyz, j_xyz, 2.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    mesh.frame_point_loads = [
        FramePointLoad(
            pattern="LAT",
            frame_id="1",
            direction="LocalY",
            load_type="Force",
            value=P,
            rdist=1.0,
            dist=(0.1**2 + L**2) ** 0.5,
        )
    ]

    model = PyniteBuilder(mesh).build()
    # The stored load data maps LocalY 1:1 (local axes aligned by the roll).
    assert model.members["1"].PtLoads[0][0] == "Fy"
    assert model.members["1"].PtLoads[0][1] == pytest.approx(P)
    # The member orientation requires a nonzero roll offset.
    assert model.members["1"].rotation != pytest.approx(0.0)

    model.add_load_combo("LAT", {"LAT": 1.0})
    model.analyze_linear()

    # The support reaction force must equal −P along the CSI local-y axis.
    axis = np.array(j_xyz, dtype=float)
    _vx, vy, _vz = get_local_axes(axis, 0.0)
    node = model.nodes["1"]
    fx, fy, fz = from_pynite_vec6(
        node.RxnFX["LAT"],
        node.RxnFY["LAT"],
        node.RxnFZ["LAT"],
        node.RxnMX["LAT"],
        node.RxnMY["LAT"],
        node.RxnMZ["LAT"],
    )[:3]
    expected = -P * vy
    assert fx == pytest.approx(expected[0], rel=1e-4, abs=1e-6)
    assert fy == pytest.approx(expected[1], rel=1e-4, abs=1e-6)
    assert fz == pytest.approx(expected[2], rel=1e-4, abs=1e-6)


def test_rejects_unsupported_frame_gravity_loads():
    """Frame gravity loads raise instead of being silently dropped."""
    from fea_toolkit.model.sap_data import GravityLoad

    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    mesh.frame_gravity_loads = [GravityLoad(pattern="DEAD", frame_id="1", multiplier_z=-1.0)]
    with pytest.raises(NotImplementedError, match="frame gravity loads"):
        PyniteBuilder(mesh).build()


def test_zero_valued_gravity_loads_are_ignored():
    """Inert (all-zero) gravity-load assignments do not reject the build."""
    from fea_toolkit.model.sap_data import AreaGravityLoad, GravityLoad

    mesh = _cantilever_mesh((0.0, 0.0, 0.0), (L, 0.0, 0.0), 1.0e-3, 1.0e-3, (0.0, 0.0, 0.0))
    mesh.frame_gravity_loads = [
        GravityLoad(
            pattern="DEAD", frame_id="1", multiplier_x=0.0, multiplier_y=0.0, multiplier_z=0.0
        )
    ]
    mesh.area_gravity_loads = [
        AreaGravityLoad(
            pattern="DEAD", area_id="A1", multiplier_x=0.0, multiplier_y=0.0, multiplier_z=0.0
        )
    ]
    model = PyniteBuilder(mesh).build()  # must not raise NotImplementedError
    assert "1" in model.members


def test_shell_self_weight_distributed_to_nodes():
    """A shell-only model's self-weight is distributed to its corner nodes."""
    from fea_toolkit.model.sap_data import AreaElement, ShellSection

    # A horizontal 5×3 m slab, 0.3 m thick, steel (rho = 78500 N/m³).
    mesh = MeshModel(
        nodes={
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=5.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=5.0, y=3.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=0.0, y=3.0, z=0.0),
        },
        frame_elements={},
        frame_assignments={},
        area_elements={
            "A1": AreaElement(
                area_id="A1", area_tag=1, node_ids=["1", "2", "3", "4"], thickness=0.3
            )
        },
        area_assignments={"A1": "SLAB"},
        frame_dist_loads=[],
        materials={
            "Steel": Material(
                name="Steel",
                type="Steel",
                E_mod=E,
                G_mod=E / 2.6,
                nu=0.3,
                unit_weight=78500.0,
                Fy=2.5e8,
            )
        },
        sections={
            "SLAB": ShellSection(shape="Shell", name="SLAB", material="Steel", thickness=0.3)
        },
        restraints={},
        load_patterns={
            "DEAD": LoadPattern(name="DEAD", pattern_type="DEAD", self_weight_factor=1.0)
        },
        joint_loads=[],
        units={"F": "N", "L": "m", "T": "C"},
    )
    model = PyniteBuilder(mesh).build()
    # Weight = area(15) × thickness(0.3) × rho(78500) = 353 250 N, split equally
    # across the four corners, downward (−FY).
    expected = -353250.0 / 4
    for nid in ("1", "2", "3", "4"):
        loads = [entry for entry in model.nodes[nid].NodeLoads if entry[0] == "FY"]
        assert len(loads) == 1
        assert loads[0][1] == pytest.approx(expected)
