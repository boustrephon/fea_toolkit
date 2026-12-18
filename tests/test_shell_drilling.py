"""Tests for the thin-only, orientation-aware shell drilling fix (#7/#8).

The Phase-1 probe (``docs/dev_notes.md`` §36) showed that only the **thin**
(DKT-based) shell family has a null drilling rotation — the thick family
(``ShellMITC4``/``ASDShellQ4``) carries Hughes–Brezzi drilling — and that the
rotation is about the shell's **local normal**, not a blanket global R3.
"""

import openseespy.opensees as ops

from fea_toolkit.model.mesh_model import MeshModel
from fea_toolkit.model.sap_data import AreaElement, Material, Node, Restraint, ShellSection
from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

# A horizontal slab lies in the X–Y plane (normal = Z); a vertical wall in X–Z
# (normal = Y).
_HORIZONTAL = {"n1": (0, 0, 0), "n2": (1, 0, 0), "n3": (1, 1, 0), "n4": (0, 1, 0)}
_VERTICAL = {"n1": (0, 0, 0), "n2": (1, 0, 0), "n3": (1, 0, 1), "n4": (0, 0, 1)}


def _one_quad_mesh(shell_type, coords):
    """A one-quad shell mesh whose four corners are shell-only (no frame)."""
    return MeshModel(
        nodes={
            nid: Node(node_id=nid, node_tag=tag, x=x, y=y, z=z)
            for tag, (nid, (x, y, z)) in enumerate(coords.items(), start=101)
        },
        materials={"M": Material(name="M", type="Steel", E_mod=2.0e11, nu=0.3)},
        sections={
            "S": ShellSection(
                name="S", shape="Shell", material="M", thickness=0.2, shell_type=shell_type
            ),
        },
        frame_elements={},
        frame_assignments={},
        area_elements={
            "A1": AreaElement(area_id="A1", area_tag=201, node_ids=list(coords), thickness=0.2),
        },
        area_assignments={"A1": "S"},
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


def _drilling_dof(shell_type, coords):
    builder = AnalysisBuilder(_one_quad_mesh(shell_type, coords), {"verbose": False})
    return builder._shell_drilling_dof("n1")


def test_thin_horizontal_drilling_is_rz():
    """A thin horizontal slab's drilling rotation is about Z → global RZ (DOF 6)."""
    assert _drilling_dof("Shell-Thin", _HORIZONTAL) == 6


def test_thick_shell_has_no_drilling_mechanism():
    """A thick shell carries Hughes–Brezzi drilling, so there is nothing to fix."""
    assert _drilling_dof("Shell-Thick", _HORIZONTAL) is None


def test_thin_vertical_drilling_is_ry():
    """A thin vertical wall's normal is horizontal (Y) → drilling is RY (DOF 5)."""
    assert _drilling_dof("Shell-Thin", _VERTICAL) == 5


def test_build_domain_fixes_thin_drilling_rotation():
    """``fix_shell_drilling=True`` constrains the thin slab's drilling rotation."""
    mesh = _one_quad_mesh("Shell-Thin", _HORIZONTAL)
    # Pin translations only, leaving all three rotations free, so the rigid
    # drilling rotation about Z is a zero-energy mode until the fix removes it.
    mesh.restraints = {nid: Restraint([1, 1, 1, 0, 0, 0]) for nid in mesh.nodes}

    def smallest_eigenvalue(fix):
        ops.wipe()
        builder = AnalysisBuilder(
            mesh, {"create_shells": True, "fix_shell_drilling": fix, "verbose": False}
        )
        builder.build_domain()
        for tag in ops.getNodeTags():
            ops.mass(tag, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)  # M = I
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGen")
        ev = ops.eigen("-fullGenLapack", len(mesh.nodes) * 6)
        return ev[0]

    try:
        # Without the fix the rigid drilling rotation is a zero-energy mode; with
        # it the RZ DOFs are constrained and the smallest eigenvalue is a finite
        # bending rotation.
        assert abs(smallest_eigenvalue(False)) < 1e-6
        assert smallest_eigenvalue(True) > 1e-6
    finally:
        ops.wipe()
