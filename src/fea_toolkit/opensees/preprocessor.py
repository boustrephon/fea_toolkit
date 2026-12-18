"""Model preprocessor — topology mutations producing a ``MeshModel``.

The :class:`Preprocessor` consumes a ``SAPModelData`` instance and produces a
:class:`~fea_toolkit.model.mesh_model.MeshModel` — a frozen, serialisable
topology with all splitting, meshing, subdividing, constraint detection and
panel-zone splitting already applied.  No OpenSees domain objects are created.

The Preprocessor is the only place that mutates topology: the ``MeshModel`` it
returns is frozen and carries the declarative modelling specs the builder
consumes (element roles, wall elements, panel-zone springs).
"""

import copy
import math
import re
import warnings
from dataclasses import fields, replace
from typing import Any, Optional

from .._warnings import REPORT_URL, NotImplementedWarning
from ..capacity.kim_lafave_song import (
    joint_shear_equivalent_moment,
    joint_shear_stress_pa,
)
from ..io.log import PipelineLog, coerce_log
from ..model.frame_segments import segment_members
from ..model.geometry import (
    apply_frame_end_offsets,
    area_offset_vectors,
    compute_t_location,
    convert_area_loads_to_edge_loads,
    derive_rigid_end_offsets,
    find_constraint_edges,
    find_wall_nodes_inside_slabs,
    mesh_area_elements,
    polygon_area_3d,
    print_wall_inside_slab_report,
    split_elements,
    split_slabs_at_wall_intersections,
    subdivide_area_mesh,
    subdivide_members_for_span_loads,
    transfer_null_area_loads,
)
from ..model.geometry_frames import (
    _flexible_interval,
    _slab_sub_elements_under,
    _warn_split_in_rigid_zone,
)
from ..model.gravity_axial import fill_column_gravity_axial
from ..model.mesh_model import (
    AreaOffset,
    BarSlipGroup,
    BeamColumnJointSpec,
    BeamJointBars,
    MeshModel,
    NodalSpring,
    PanelZoneSpec,
    WallElement,
)
from ..model.openings import collect_opening_areas
from ..model.sap_data import (
    OVERRIDE_ELEMENT_FORMULATION,
    OVERRIDE_HINGE_MODEL,
    OVERRIDE_JOINT_MODEL,
    OVERRIDE_MATERIAL_MODEL,
    AreaElementProperties,
    ConcreteCircularSection,
    ConcreteRectangularSection,
    FrameDistributedLoad,
    FrameElement,
    FrameElementProperties,
    FrameEndOffset,
    FramePointLoad,
    FrameRelease,
    LayeredShellSection,
    NDMaterial,
    Node,
    Restraint,
    SAPModelData,
    ShellFiberLayer,
    ShellSection,
    apply_material_defaults,
)
from ..model.selection import Selection
from ..utils import (
    DEFAULT_E_S_PA,
    DEFAULT_FC_PA,
    DEFAULT_FY_REBAR_PA,
    g_from_units,
    scale_material_dict,
    stress_scale_factor,
    stress_to_si_factor,
)
from .shell_families import SHELL_FAMILY_AUTO


def _remap_frame_releases(
    releases: dict[str, FrameRelease],
    elements: dict[str, FrameElement],
) -> dict[str, FrameRelease]:
    """Re-key frame releases onto the active leaf element at each end.

    A release is an **end** property of the original member, so after the
    Preprocessor splits frames at interior joints it belongs to the first
    leaf (I-end) and/or the last leaf (J-end) of the split chain.  Releases
    on unsplit (active) frames are passed through unchanged.

    Args:
        releases: Releases keyed by the original (pre-split) frame id.
        elements: Post-split frame elements (may contain inactive parents).

    Returns:
        Releases re-keyed by active leaf frame ids.
    """
    if not releases:
        return {}
    from ..model.tree_utils import collect_descendants

    remapped: dict[str, FrameRelease] = {}
    for frame_id, release in releases.items():
        parent = elements.get(frame_id)
        if parent is not None and not getattr(parent, "inactive", False):
            remapped[frame_id] = release
            continue

        leaves = collect_descendants(frame_id, elements)
        if not leaves:
            continue

        i_leaf: Optional[str] = None
        j_leaf: Optional[str] = None
        if parent is not None:
            for leaf_id in leaves:
                leaf = elements[leaf_id]
                if i_leaf is None and leaf.node_i == parent.node_i:
                    i_leaf = leaf_id
                if j_leaf is None and leaf.node_j == parent.node_j:
                    j_leaf = leaf_id
        # ``collect_descendants()`` walks ``child_ids`` depth-first in order,
        # so the leaf list runs I→J along the split chain: ``leaves[0]`` is
        # the first leaf and ``leaves[-1]`` the last.  The coordinate match
        # above is the primary path; these are the fallback for a parent
        # whose coordinates are unavailable.
        if i_leaf is None:
            i_leaf = leaves[0]
        if j_leaf is None:
            j_leaf = leaves[-1]

        if any(release.end_i):
            entry = remapped.get(i_leaf)
            if entry is None:
                entry = FrameRelease(frame_id=i_leaf)
                remapped[i_leaf] = entry
            entry.end_i = list(release.end_i)
            entry.end_i_k = list(release.end_i_k)

        if any(release.end_j):
            entry = remapped.get(j_leaf)
            if entry is None:
                entry = FrameRelease(frame_id=j_leaf)
                remapped[j_leaf] = entry
            entry.end_j = list(release.end_j)
            entry.end_j_k = list(release.end_j_k)

    return remapped


def _remap_frame_end_offsets(
    offsets: dict[str, FrameEndOffset],
    elements: dict[str, FrameElement],
) -> dict[str, FrameEndOffset]:
    """Re-key frame end offsets onto the active leaves of a split frame.

    The two offset families re-map differently because they mean different
    things:

    * **Longitudinal** (``end_i`` / ``end_j``) — the rigid end-zone length at
      each working point — is an *end* property, so it lands on the first leaf
      (I-end) and the last leaf (J-end) of the split chain.
    * **Transverse** (``off_y_i`` / ``off_z_i`` / ``off_y_j`` / ``off_z_j``) —
      the cardinal-point / insertion-point lateral shift of the whole centroid
      line — is a *member* property, so it must reach **every** active leaf:
      an internal child sits on the same laterally offset centroid line as the
      member ends.  Both parsers author the lateral offsets uniformly
      (``off_y_i == off_y_j``, ``off_z_i == off_z_j``), so each leaf copies the
      same pair to both of its ends.

    Offsets on unsplit (active) frames are passed through unchanged.

    Args:
        offsets: Offsets keyed by the original (pre-split) frame id.
        elements: Post-split frame elements (may contain inactive parents).

    Returns:
        Offsets re-keyed by active leaf frame ids: every leaf carries the
        transverse offsets, while only the first and last leaves carry
        ``end_i`` / ``end_j`` respectively.  The ``"jntOffset"`` path hands
        these to :meth:`ElementMixin._add_beam_column`; the ``"beam"`` /
        ``"mpc"`` paths hand them to
        :func:`~fea_toolkit.model.geometry.apply_frame_end_offsets`.  The
        longitudinal values are copied through **unclamped** — any clamping
        against a vanished elastic span belongs to
        :func:`~fea_toolkit.model.geometry.apply_frame_end_offsets`, which
        clamps against the *root* member's length (so a validated offset like
        ``end_i=2`` on a 3-unit first leaf is kept in full) and then guards
        against consuming the leaf's own span when that root-length clamp
        would otherwise collapse it.
    """
    if not offsets:
        return {}
    from ..model.tree_utils import collect_descendants

    remapped: dict[str, FrameEndOffset] = {}
    for frame_id, offset in offsets.items():
        parent = elements.get(frame_id)
        if parent is not None and not getattr(parent, "inactive", False):
            remapped[frame_id] = offset
            continue

        leaves = collect_descendants(frame_id, elements)
        if not leaves:
            continue

        i_leaf: Optional[str] = None
        j_leaf: Optional[str] = None
        if parent is not None:
            for leaf_id in leaves:
                leaf = elements[leaf_id]
                if i_leaf is None and leaf.node_i == parent.node_i:
                    i_leaf = leaf_id
                if j_leaf is None and leaf.node_j == parent.node_j:
                    j_leaf = leaf_id
        # ``collect_descendants()`` walks ``child_ids`` depth-first in order,
        # so the leaf list runs I-end to J-end along the split chain:
        # ``leaves[0]`` is the first leaf and ``leaves[-1]`` the last.  The
        # coordinate match above is the primary path; these are the fallback
        # (mirrors :func:`_remap_frame_releases`).
        if i_leaf is None:
            i_leaf = leaves[0]
        if j_leaf is None:
            j_leaf = leaves[-1]

        # Transverse (lateral) offsets are a *member*-level property — the
        # constant cardinal-point / insertion-point shift of the whole centroid
        # line — so they must reach every active leaf, not just the two ends.
        # An internal child sits on the same laterally offset centroid line as
        # the member ends.  Both parsers author the lateral offsets uniformly
        # (``off_y_i == off_y_j``, ``off_z_i == off_z_j``), so each leaf copies
        # the same pair to both of its ends.
        for leaf_id in leaves:
            entry = remapped.get(leaf_id)
            if entry is None:
                entry = FrameEndOffset()
                remapped[leaf_id] = entry
            entry.off_y_i = offset.off_y_i
            entry.off_z_i = offset.off_z_i
            entry.off_y_j = offset.off_y_j
            entry.off_z_j = offset.off_z_j
            entry.rigid_factor = offset.rigid_factor

        # Longitudinal offsets are *end* properties (rigid end zones) and stay
        # on the first and last leaves only.
        remapped[i_leaf].end_i = offset.end_i
        remapped[j_leaf].end_j = offset.end_j

    return remapped


def _leaf_longitudinal_offsets(
    elem: FrameElement,
    elements: dict[str, FrameElement],
    offsets: dict[str, FrameEndOffset],
) -> tuple[float, float]:
    """Return the effective ``(end_i, end_j)`` longitudinal offsets for a leaf.

    Offsets are keyed by the original (pre-split) frame id, so a leaf produced
    by an earlier split resolves through its root parent and carries ``end_i``
    only on the first leaf and ``end_j`` only on the last leaf — mirroring
    :func:`_remap_frame_end_offsets`.
    """
    off = offsets.get(elem.elem_id)
    if off is not None:
        return off.end_i, off.end_j
    from ..model.tree_utils import get_root_parent

    root_id = get_root_parent(elem.elem_id, elements)
    off = offsets.get(root_id)
    if off is None:
        return 0.0, 0.0
    root = elements.get(root_id)
    end_i = off.end_i if root is not None and elem.node_i == root.node_i else 0.0
    end_j = off.end_j if root is not None and elem.node_j == root.node_j else 0.0
    return end_i, end_j


def _nodes_coincident(a: Any, b: Any, tol: float = 1e-4) -> bool:
    """Whether two nodes share a location within *tol* in every axis.

    Used to recognise an area-mesh corner node created exactly on top of an
    existing frame joint, so the pair can be tied with an ``equalDOF`` instead
    of a degenerate zero-length beam child.
    """
    if a is None or b is None:
        return False
    return abs(a.x - b.x) <= tol and abs(a.y - b.y) <= tol and abs(a.z - b.z) <= tol


#: BODY-constraint DOF flags, in OpenSees DOF order (1..6).
_BODY_DOF_KEYS = ("UX", "UY", "UZ", "RX", "RY", "RZ")


def _body_dof_flags(con) -> list[bool]:
    """Return the six enabled-DOF flags of a ``BODY`` constraint.

    SAP2000's ``CONSTRAINT DEFINITIONS - BODY`` table carries one Yes/No
    column per DOF (``UX``, ``UY``, ``UZ``, ``RX``, ``RY``, ``RZ``), stored
    on the :class:`~fea_toolkit.model.sap_data.Constraint` as
    ``constraint_data`` entries.  Values may already have been coerced to
    ``bool`` during a raw ``.s2k`` parse, or left as the literal
    ``"Yes"``/``"No"`` strings when the model was loaded from JSON, so both
    forms are accepted.  A missing flag defaults to enabled — the historic
    all-six-DOF behaviour.

    Args:
        con: A :class:`~fea_toolkit.model.sap_data.Constraint` instance.

    Returns:
        ``[ux, uy, uz, rx, ry, rz]`` booleans, in OpenSees DOF order 1..6.
    """
    data = getattr(con, "constraint_data", None) or {}

    def _flag(key: str) -> bool:
        value = data.get(key)
        if value is None:
            return True
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value).strip().lower() in ("yes", "true", "1")

    return [_flag(key) for key in _BODY_DOF_KEYS]


def _copy_for_preprocessing(md: SAPModelData) -> SAPModelData:
    """Shallow-copy *md* for preprocessing, sharing its element objects.

    :meth:`Preprocessor.run` must leave the caller's ``SAPModelData``
    untouched.  It used to guarantee that with ``copy.deepcopy`` of the whole
    model, which duplicated the entire node/element graph — a large peak
    memory spike, and the allocation burst behind the GC-on-worker-thread
    crash described in ``docs/dev_notes.md`` (*The macOS GUI segfault*) —
    only to change a handful of objects.

    Instead this copies the **containers** (new dicts/lists holding the
    *same* object references) and relies on the geometry helpers being
    copy-on-write: a helper that marks a split parent inactive *replaces*
    that element (``dataclasses.replace``) rather than writing to it, so the
    caller's object is never touched.  Untouched nodes and elements are
    therefore shared with the source model instead of being duplicated.

    Three collections are copied a level deeper, because something mutates
    the *objects* they hold rather than the container:

    * ``materials`` — :func:`~fea_toolkit.model.sap_data.apply_material_defaults`
      fills missing properties in place.  It only assigns scalar fields, so
      a shallow per-material :func:`~dataclasses.replace` is sufficient.
    * ``groups`` — area meshing appends the new ``"Area:<child>"`` references
      to ``Group.objects``, so each group needs its own object list.
    * ``restraints``, ``sections`` and the load collections need only the
      container copy: the pipeline adds new entries
      (``restraints[nid] = Restraint(...)``, per-type section variants) but
      never mutates an existing restraint, section or load object.

    Args:
        md: The caller's model data.

    Returns:
        A copy that owns all of *md*'s containers while sharing every node,
        element, section, restraint and load object with it.
    """
    clone = copy.copy(md)
    for f in fields(md):
        value = getattr(md, f.name)
        if f.name == "materials":
            setattr(clone, f.name, {k: replace(mat) for k, mat in value.items()})
        elif f.name == "groups":
            setattr(
                clone,
                f.name,
                {k: replace(g, objects=list(g.objects)) for k, g in value.items()},
            )
        elif isinstance(value, dict):
            setattr(clone, f.name, dict(value))
        elif isinstance(value, list):
            setattr(clone, f.name, list(value))
    return clone


#: Accepted ``rigid_offset_method`` values -- the single resolver raises
#: ``ValueError`` for anything else before an implementation path is chosen.
_RIGID_OFFSET_METHODS = ("jntOffset", "beam", "mpc")


def _resolve_rigid_offset_method(config: dict[str, Any]) -> str:
    """Resolve how frame end offsets are carried onto the OpenSees model.

    The primary key is ``rigid_offset_method`` (one of ``"jntOffset"``,
    ``"beam"``, ``"mpc"``; default ``"jntOffset"``).  The legacy
    ``rigid_link_mpc`` boolean maps onto it for back-compatibility
    (``True`` -> ``"mpc"``, ``False`` -> ``"jntOffset"``).  An unrecognised
    value raises ``ValueError`` **before** an implementation path is selected,
    so a typo fails loudly instead of silently degrading to the default.

    Args:
        config: Flat builder/preprocessor-scoped configuration dict.

    Returns:
        One of ``{"jntOffset", "beam", "mpc"}``.

    Raises:
        ValueError: If ``rigid_offset_method`` is not an accepted value.
    """
    method = config.get("rigid_offset_method")
    if method is None:
        method = "mpc" if config.get("rigid_link_mpc", False) else "jntOffset"
    if method not in _RIGID_OFFSET_METHODS:
        raise ValueError(
            f"Unknown rigid_offset_method {method!r}; expected one of {_RIGID_OFFSET_METHODS}."
        )
    return method


def _redistribute_frame_point_loads(
    point_loads: list[FramePointLoad],
    frame_elements: dict[str, FrameElement],
    nodes: dict[str, Node],
) -> list[FramePointLoad]:
    """Move point loads off split (inactive) parents onto their active leaf.

    A point load authored on a frame that later splits stays keyed to the
    (now-inactive) parent — which the AnalysisBuilder skips, silently dropping
    the load.  This normalises it: the authored source is retained
    (``inactive``) for audit and collapse, and a copy is re-keyed to the active
    child that contains its ``rdist`` position, recomputed relative to that
    child.  Point loads on unsplit frames are returned untouched.

    Redistribution is by the *relative* station ``rdist`` only — a known
    limitation (P14).  The re-keyed copy zeroes ``dist``, so the authored
    *absolute* station is not preserved, and the walk does **not** re-project a
    load onto a member whose rigid end zones trim the flexible span, nor does it
    flag a load whose station falls inside a removed rigid end-zone panel — such
    a load is relocated onto the remaining span.  A member with rigid end
    offsets therefore needs the caller to account for the trim separately; the
    distributed-load path has the same gap.
    """
    out: list[FramePointLoad] = []
    for idx, pl in enumerate(point_loads):
        eid = pl.frame_id
        elem = frame_elements.get(eid)
        if elem is None or not getattr(elem, "inactive", False):
            out.append(pl)
            continue
        lid = f"{eid}:{idx}"
        out.append(replace(pl, load_id=lid, inactive=True))
        r = max(0.0, min(1.0, float(pl.rdist)))
        cur_eid = eid
        cur_r = r
        while True:
            cur = frame_elements.get(cur_eid)
            cids = list(getattr(cur, "child_ids", None) or [])
            if not cids or not getattr(cur, "inactive", False):
                break
            ni = nodes.get(cur.node_i)
            nj = nodes.get(cur.node_j)
            if ni is None or nj is None:
                break
            p1 = (ni.x, ni.y, ni.z)
            p2 = (nj.x, nj.y, nj.z)
            bounds = [0.0]
            for cid in cids:
                child = frame_elements.get(cid)
                cnj = nodes.get(child.node_j) if child is not None else None
                if cnj is None:
                    bounds.append(1.0)
                else:
                    bounds.append(compute_t_location((cnj.x, cnj.y, cnj.z), p1, p2))
            bounds[-1] = 1.0
            k = len(cids) - 1
            for i in range(len(cids)):
                if bounds[i] - 1e-9 <= cur_r <= bounds[i + 1] + 1e-9:
                    k = i
                    break
            span = bounds[k + 1] - bounds[k]
            cur_r = (cur_r - bounds[k]) / span if span > 1e-12 else 0.0
            cur_eid = cids[k]
        final = frame_elements.get(cur_eid)
        if cur_eid != eid and final is not None and not getattr(final, "inactive", False):
            out.append(replace(pl, frame_id=cur_eid, rdist=cur_r, dist=0.0, parent_load_id=lid))
        elif final is None:
            warnings.warn(
                f"Frame point load {eid!r} at rdist={pl.rdist} could not be "
                "redistributed: the walk resolved to a missing frame; it will "
                "not be applied by the AnalysisBuilder.",
                UserWarning,
                stacklevel=2,
            )
        elif cur_eid == eid:
            warnings.warn(
                f"Frame point load {eid!r} at rdist={pl.rdist} could not be "
                "redistributed: it remained on the original (inactive) frame; "
                "it will not be applied by the AnalysisBuilder.",
                UserWarning,
                stacklevel=2,
            )
        else:
            warnings.warn(
                f"Frame point load {eid!r} at rdist={pl.rdist} could not be "
                f"redistributed: it resolved to inactive frame {cur_eid!r}; it "
                "will not be applied by the AnalysisBuilder.",
                UserWarning,
                stacklevel=2,
            )
    return out


def _redistribute_frame_gravity_loads(
    gravity_loads: list,
    elements: dict[str, FrameElement],
) -> list:
    """Re-key frame gravity loads onto the active leaves of a subdivided frame.

    A gravity-load multiplier authored on a frame that later subdivides stays
    keyed to the (now-inactive) parent, which the AnalysisBuilder skips and so
    drops the load.  The multiplier scales per-unit-length self-weight, so
    copying it to each active leaf preserves the original total (each child's
    self-weight is already proportional to its own length).  Gravity loads on
    unsplit frames are returned untouched.
    """
    from ..model.tree_utils import collect_descendants

    out: list = []
    for gl in gravity_loads:
        elem = elements.get(gl.frame_id)
        if elem is None or not getattr(elem, "inactive", False):
            out.append(gl)
            continue
        leaves = collect_descendants(gl.frame_id, elements)
        if not leaves:
            out.append(gl)
            continue
        for child_id in leaves:
            out.append(replace(gl, frame_id=child_id))
    return out


def _redistribute_span_load_to_children(
    ld: FrameDistributedLoad,
    child_ids: list[str],
    boundaries: list[float],
    load_id: str,
) -> list[FrameDistributedLoad]:
    """Redistribute one parent distributed load onto its split children.

    Intersects the parent load interval ``[rdist_a, rdist_b]`` with each
    child's parent-space span ``[boundaries[i], boundaries[i + 1]]``, then
    normalises the intersection to the child's local ``[0, 1]`` coordinates.
    A full-span load therefore maps to ``[0, 1]`` on every child, preserving
    the full resultant.  Intensities are interpolated at the intersection
    endpoints along the parent's linear ``val_a → val_b`` profile, so
    non-uniform loads are scaled correctly (uniform loads pass through).
    """
    out: list[FrameDistributedLoad] = []
    load_span = ld.rdist_b - ld.rdist_a
    for i, cid in enumerate(child_ids):
        a_local = boundaries[i]
        b_local = boundaries[i + 1]
        lo = max(ld.rdist_a, a_local)
        hi = min(ld.rdist_b, b_local)
        if hi <= lo:
            continue  # no overlap with this child
        span = b_local - a_local
        rdist_a = (lo - a_local) / span if span > 0.0 else 0.0
        rdist_b = (hi - a_local) / span if span > 0.0 else 1.0
        if load_span > 0.0:
            t_a = (lo - ld.rdist_a) / load_span
            t_b = (hi - ld.rdist_a) / load_span
            val_a = ld.val_a + (ld.val_b - ld.val_a) * t_a
            val_b = ld.val_a + (ld.val_b - ld.val_a) * t_b
        else:
            val_a = ld.val_a
            val_b = ld.val_b
        out.append(
            FrameDistributedLoad(
                frame_id=cid,
                pattern=ld.pattern,
                direction=ld.direction,
                load_type=ld.load_type,
                shape=ld.shape,
                val_a=val_a,
                val_b=val_b,
                rdist_a=rdist_a,
                rdist_b=rdist_b,
                dist_a=0.0,
                dist_b=0.0,
                coord_sys=ld.coord_sys,
                parent_load_id=load_id,
            )
        )
    return out


# ── SAFE spring DOF maps (SAFE label → OpenSees local DOF 1..6) ──
_POINT_SPRING_DOF = {"UX": 1, "UY": 2, "UZ": 3, "RX": 4, "RY": 5, "RZ": 6}
_AREA_SPRING_DOF = {"U1": 1, "U2": 2, "U3": 3}

#: SAP2000 joint-spring DOF tokens → OpenSees local DOF 1..6 (``U1..R3``).
_JOINT_SPRING_DOF = {"U1": 1, "U2": 2, "U3": 3, "R1": 4, "R2": 5, "R3": 6}

#: Relative threshold below which a coupled joint spring's off-diagonal term is
#: dropped silently (and above which it is named in the diagonalisation
#: warning): ``|K_ij| > ε·√(K_ii·K_jj)``.  Scale-invariant, so one value serves
#: any unit system.
_COUPLED_SPRING_DIAG_RATIO = 1e-3


def _offdiag_spring_dofs(col: str) -> Optional[tuple[int, int]]:
    """Map a coupled-spring off-diagonal column name to ``(dof_i, dof_j)``.

    The coupled 6×6 table names each off-diagonal term by its two DOF tokens
    (e.g. ``U1U2``, ``U1R2``).  Returns ``None`` when the name does not carry
    exactly two recognisable DOF tokens, so the caller falls back to reporting
    the raw value without a ratio.
    """
    tokens = re.findall(r"[UR]\d", (col or "").upper())
    if len(tokens) != 2:
        return None
    i = _JOINT_SPRING_DOF.get(tokens[0])
    j = _JOINT_SPRING_DOF.get(tokens[1])
    if i is None or j is None:
        return None
    return i, j


def _line_rot_dof(a: "Node", b: "Node") -> int:
    """Rotational DOF about a line's longitudinal (dominant) axis: 4/5/6."""
    dx = abs(b.x - a.x)
    dy = abs(b.y - a.y)
    dz = abs(b.z - a.z)
    if dx >= dy and dx >= dz:
        return 4  # line along X → torsion about X
    if dy >= dz:
        return 5  # line along Y → torsion about Y
    return 6  # vertical line → torsion about Z


def _merge_frame_properties(
    base: "FrameElementProperties", override: "FrameElementProperties"
) -> None:
    """Merge *override* onto *base* per field; unset (``None``/``0``) fields are skipped.

    A later group's explicitly-set fields win over an earlier group's; a field
    the later group leaves unset preserves the earlier value, so independent
    verbs on the same scope compose.
    """
    if override.element_type is not None:
        base.element_type = override.element_type
    if override.material_strategy is not None:
        base.material_strategy = override.material_strategy
    if override.integration_type is not None:
        base.integration_type = override.integration_type
    if override.num_integration_points:
        base.num_integration_points = override.num_integration_points
    if override.hinge_params is not None:
        base.hinge_params = override.hinge_params


def _selection_matches_frame_or_ancestor(
    sel: "Selection",
    model_data: "SAPModelData",
    mesh_model: "MeshModel",
    eid: str,
) -> bool:
    """Whether *sel* matches *eid* or any of its split ancestors.

    A Selection names *source* members (e.g. ``id=5``); after subdivision the
    mesh carries active children (``"5:1"``, …) whose IDs the source model does
    not know.  Walk ``parent_id`` up to the root so a selected source member's
    active children receive the override.
    """
    current: Optional[str] = eid
    seen: set = set()
    while current is not None and current not in seen:
        seen.add(current)
        if sel._frame_matches(model_data, current):
            return True
        parent = mesh_model.frame_elements.get(current)
        current = getattr(parent, "parent_id", None) if parent is not None else None
    return False


class Preprocessor:
    """Prepare model topology for OpenSees analysis.

    Performs all geometry mutations (splitting, meshing, subdividing,
    constraint detection) as pure data operations.  The output is a
    ``MeshModel`` that can be consumed by the
    :class:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder`
    or by the Tcl export path.

    Args:
        config: Configuration dict.  Shares a subset of keys with
            :class:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder`
            (runtime solver settings, element types), but also accepts
            preprocessing‑specific options that must be supplied **before**
            constructing the ``AnalysisBuilder``:
            ``detect_wall_slab_intersections`` (default ``True``),
            ``split_slabs_at_walls`` (default ``False``),
            ``rigid_end_zones`` (default ``False``) to auto-generate rigid
            joint-zone offsets (``rigid_offset_factor`` x the intersecting
            member's depth, default 0.5), ``rigid_offset_absolute`` for a
            fixed-length override, ``joint_extents`` to subtract explicit
            joint-element panel dimensions, and the two
            independent Z tolerances (in model length units):
            ``area_diaphragm_z_tolerance`` (default ``0.5``) for treating
            an area element as horizontal during storey-level detection,
            and ``diaphragm_z_tolerance`` (default ``0.01``) for matching
            nodes to a detected diaphragm elevation in the AnalysisBuilder.
            The latter is stored on the ``MeshModel`` as
            ``diaphragm_z_tolerance`` for the builder to consume.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or a ``bool``)
            for narrative progress; ``None`` follows the ``verbose`` config key.
    """

    def __init__(
        self,
        config: Optional[dict[str, Any]] = None,
        *,
        log: Optional[PipelineLog] = None,
    ):
        self.config = config or {}
        self._log = (
            coerce_log(log)
            if log is not None
            else PipelineLog(verbose=bool(self.config.get("verbose", False)), collect=False)
        )

    # ── Public API ────────────────────────────────────────────────

    def _rigid_offset_method(self) -> str:
        """Resolve how frame end offsets are carried onto the OpenSees model.

        Delegates to the shared :func:`_resolve_rigid_offset_method` so the
        Preprocessor and the builder use one spelling.
        """
        return _resolve_rigid_offset_method(self.config)

    def run(
        self,
        model_data: SAPModelData,
        load_shell_selection: Optional[Selection] = None,
    ) -> MeshModel:
        """Run the full topology preparation pipeline.

        Operates on a **copy** of *model_data* so the original is untouched.

        Args:
            model_data: Parsed SAP2000 model data.
            load_shell_selection: Optional :class:`Selection` designating loads‑only
                areas (no shell elements created for them).  Nodes
                referenced only by such areas are moved to
                ``MeshModel.orphan_nodes`` — they are kept for
                visualisation but not created in OpenSees.

        Returns:
            A fully prepared :class:`~fea_toolkit.model.mesh_model.MeshModel`.
        """
        # Reset the per-run reverse map so a reused Preprocessor never applies
        # the previous model's area-offset reverse map to this run's
        # ``convert_area_loads_to_edge_loads`` (see :meth:`_convert_area_loads`).
        self._area_offset_node_to_joint: dict[str, str] = {}

        # Work on a copy that *shares* its node/element objects: every
        # mutation site below replaces the object it changes instead of
        # writing to it, so the original SAPModelData is never touched while
        # the untouched graph is not duplicated (see the helper).
        md = _copy_for_preprocessing(model_data)

        # Apply material defaults (SI → model units) so the MeshModel always
        # carries fully-populated materials.  Idempotent — the parser may
        # already have applied them.  Single source of truth:
        # sap_data.apply_material_defaults.
        apply_material_defaults(md.materials, md.units)

        # ── 0. Storey detection (opt-in) ──────────────────────────
        # Reads the *raw* model before any topology mutation; the result is
        # stored on the MeshModel so the Model Tree can present detected
        # levels for SAP2000 / SAFE models that export no story table.
        story_levels: list = []
        if self.config.get("detect_stories", False):
            from ..model.stories import identify_stories

            story_levels = identify_stories(model_data)

        # ── 1. Frame element classification (pre-split) ──────────
        # Always-on geometric classification: every non-inactive frame gets
        # a role (beam/column/brace) regardless of whether stiffness_factors
        # or element_strategies are configured.  The roles are stored on the
        # MeshModel and consumed by the builder (stiffness-factor section
        # variants, element-property role defaults, future design-role
        # detection).
        frame_element_types: dict[str, str] = {}
        for eid, elem in md.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            frame_element_types[eid] = self._classify_element_type(
                elem, is_area=False, nodes=md.nodes
            )

        # ── 2. Element splitting ─────────────────────────────────
        split_dist_loads: list[FrameDistributedLoad] = []
        if self.config.get("split_elements", True):
            new_elems, new_assigns, split_dist_loads = split_elements(
                md.nodes,
                md.frame_elements,
                md.frame_assignments,
                getattr(md, "frame_dist_loads", []),
                getattr(md, "frame_auto_mesh", {}),
                frame_end_offsets=getattr(md, "frame_end_offsets", None) or None,
                tol=self.config.get("split_tolerance", 1e-3),
                verbose=self.config.get("verbose", False),
            )
        else:
            new_elems = md.frame_elements
            new_assigns = md.frame_assignments
            split_dist_loads = getattr(md, "frame_dist_loads", [])

        # Propagate element types to split children
        for child_id, child_elem in new_elems.items():
            parent_id = getattr(child_elem, "parent_id", None)
            if parent_id and parent_id in frame_element_types:
                frame_element_types[child_id] = frame_element_types[parent_id]

        # ── 2a. Subdivide members carrying partial-span / non-uniform loads ──
        # (P50 Option 1) so each child carries a full-span uniform ``eleLoad``,
        # which ``dispBeamColumn`` applies natively (it drops partial-span
        # ``-beamUniform``).  Opt-in: the subdivision is only needed when the
        # builder will emit ``dispBeamColumn`` (the default fiber pushover
        # element), so the other element types keep their coarser topology.
        subdivide = self.config.get("subdivide_for_span_loads")
        if subdivide is None:
            subdivide = span_load_subdivision_needed(self.config)
        if subdivide:
            max_tag = max(
                (e.elem_tag for e in new_elems.values() if not getattr(e, "inactive", False)),
                default=0,
            )
            max_ntag = max((n.node_tag for n in md.nodes.values()), default=0)
            new_elems, new_assigns, md.nodes, split_dist_loads, _next_tag = (
                subdivide_members_for_span_loads(
                    new_elems,
                    new_assigns,
                    md.nodes,
                    split_dist_loads,
                    next_tag=max(max_tag, max_ntag) + 1,
                    n_uniform_segments=int(self.config.get("span_load_subdivision_segments", 4)),
                )
            )
            # Propagate element types to the new span children.
            for child_id, child_elem in new_elems.items():
                parent_id = getattr(child_elem, "parent_id", None)
                if parent_id and parent_id in frame_element_types:
                    frame_element_types[child_id] = frame_element_types[parent_id]
        # ── 2b. Frame end releases ────────────────────────────────
        # NOTE: releases are re-mapped onto the final active leaves *after*
        # every frame-splitting pass (interior joints, frame end offsets and
        # shell-node subdivision) — see step 7b below — so a release keyed to
        # an inactive parent ends up on the correct ultimate leaf before
        # ``plan_releases`` consumes it.

        # ── 3. Frame end offsets ─────────────────────────────────
        offset_rigid_links: list[tuple] = []
        carried_offsets: dict[str, FrameEndOffset] = {}
        effective_offsets: dict[str, FrameEndOffset] = dict(
            getattr(md, "frame_end_offsets", {}) or {}
        )
        if self.config.get("rigid_end_zones", False):
            auto = derive_rigid_end_offsets(
                new_elems,
                new_assigns,
                md.nodes,
                md.sections,
                factor=float(self.config.get("rigid_offset_factor", 0.5)),
                absolute=self.config.get("rigid_offset_absolute"),
                joint_extents=self.config.get("joint_extents"),
                verbose=self.config.get("verbose", False),
            )
            # Explicit S2K offsets win over auto-derived values.
            auto.update(effective_offsets)
            effective_offsets = auto

        # P64: rigid-tier joints (``set_joint_model(tier="rigid")``) apply
        # Level-1 end zones at only those joints' member ends, even when
        # ``rigid_end_zones`` is off.  The full auto derivation is filtered to
        # the rigid-tier joints; explicit offsets still win per end.
        rigid_joints = self._rigid_tier_joint_nodes(md, new_elems, new_assigns)
        if rigid_joints:
            # Resolve the authored offsets onto the active leaves before merging
            # the derived rigid end zones: authored offsets are keyed by the
            # original frame id, but ``split_elements`` (step 2) produced active
            # children.  Resolving first preserves an authored end value and
            # transverse offset on a split member — a derived rigid end never
            # overwrites them.
            effective_offsets = _remap_frame_end_offsets(effective_offsets, new_elems)
            auto = derive_rigid_end_offsets(
                new_elems,
                new_assigns,
                md.nodes,
                md.sections,
                factor=float(self.config.get("rigid_offset_factor", 0.5)),
                absolute=self.config.get("rigid_offset_absolute"),
                joint_extents=self.config.get("joint_extents"),
                verbose=self.config.get("verbose", False),
            )
            for eid, elem in new_elems.items():
                if getattr(elem, "inactive", False):
                    continue
                off = auto.get(eid)
                if off is None:
                    continue
                ni_in = elem.node_i in rigid_joints
                nj_in = elem.node_j in rigid_joints
                if not ni_in and not nj_in:
                    continue
                rigid_off = FrameEndOffset(
                    end_i=off.end_i if ni_in else 0.0,
                    end_j=off.end_j if nj_in else 0.0,
                )
                existing = effective_offsets.get(eid)
                if existing is None:
                    effective_offsets[eid] = rigid_off
                else:
                    effective_offsets[eid] = replace(
                        existing,
                        end_i=existing.end_i or rigid_off.end_i,
                        end_j=existing.end_j or rigid_off.end_j,
                    )

        if effective_offsets:
            method = self._rigid_offset_method()
            if method == "jntOffset":
                # Native ``-jntOffset``: carry the offsets through to the
                # builder untouched — no offset nodes / rigid links here, and
                # the members keep their reference-line connectivity.
                carried_offsets = effective_offsets
            else:
                # Re-map onto the step-2 leaves first: offsets are keyed by
                # the original frame id, but ``split_elements`` (step 2) marked
                # the parent inactive and produced active children, which
                # ``apply_frame_end_offsets`` would otherwise skip — silently
                # dropping the end offsets on any split frame.
                remapped = _remap_frame_end_offsets(effective_offsets, new_elems)
                max_node_tag = max((n.node_tag for n in md.nodes.values()), default=0)
                new_elems, new_assigns, md.nodes, _next_tag, offset_rigid_links = (
                    apply_frame_end_offsets(
                        new_elems,
                        new_assigns,
                        md.nodes,
                        remapped,
                        next_tag=max_node_tag + 1,
                    )
                )

        # ── 3b. Split areas at frame edges ────────────────────────
        # Ensures slab mesh nodes coincide with frame split points.
        # Only needed when shells are created — when create_shells=False
        # the areas are loads-only and their loads are converted to frame
        # edge loads in step 4.  Unconditional splitting would create
        # orphan _af_ nodes with no element connectivity → singular matrix.
        create_shells = self.config.get("create_shells", False)
        # ── 3a. Resolve area joint offsets before any area split/mesh ──
        # Rewires area corners to offset nodes and records one rigid link per
        # corner, so the split/mesh passes below operate on the true offset
        # surface.  Gated on create_shells: loads-only areas never become shells.
        area_offsets: dict[str, AreaOffset] = {}
        if create_shells:
            max_frame_tag = max(
                (fe.elem_tag for fe in new_elems.values() if not getattr(fe, "inactive", False)),
                default=0,
            )
            area_offsets = self._apply_area_offsets(
                md, offset_rigid_links, load_shell_selection, max_frame_tag=max_frame_tag
            )
        if create_shells and self.config.get("split_areas_at_frame_edges", True):
            from ..model.geometry import split_areas_at_frame_edges

            max_tag = max((ae.area_tag for ae in md.area_elements.values()), default=0)
            max_ntag = max((nd.node_tag for nd in md.nodes.values()), default=0)
            md.area_elements, md.area_assignments, md.nodes, _ = split_areas_at_frame_edges(
                md.area_elements,
                md.area_assignments,
                md.nodes,
                new_elems,
                next_tag=max(max_tag, max_ntag) + 1,
                groups=getattr(md, "groups", None),
            )

        # ── 4. Convert area loads to frame edge loads ────────────
        edge_loads_from_areas: list = []
        loads_only_area_ids: set[str] = set()
        # create_shells already fetched at step 3b, reuse
        if load_shell_selection is not None:
            edge_loads_from_areas = self._convert_area_loads(
                md,
                load_shell_selection,
                new_elems,
            )
            loads_only_area_ids = set(load_shell_selection.get_area_ids(md))
        elif not create_shells:
            # No shell mode + no selection → convert all area loads
            # (areas are loads-only; loads reach the frames via their edges).
            edge_loads_from_areas = self._convert_area_loads(
                md,
                load_shell_selection,
                new_elems,
            )
        else:
            # create_shells=True + selection=None → all areas become shells,
            # which carry their area-uniform pressure directly (applied to
            # panel nodes by the builder).  Only explicit SAP "UNIFORM TO
            # FRAME" assignments still need the perimeter edge-load conversion.
            edge_loads_from_areas = self._convert_area_loads(
                md,
                load_shell_selection,
                new_elems,
                only_to_frame=True,
            )

        # Opening (void) areas are never shells: union them into the loads-only
        # set so the existing exclusion machinery skips their nodes and edges
        # when building the OpenSees domain.
        loads_only_area_ids = loads_only_area_ids | {
            aid for aid, a in md.area_elements.items() if getattr(a, "opening", False)
        }

        # ── 5. Mesh area elements ─────────────────────────────────
        coincident_shell_ties: list[tuple[str, str]] = []
        if create_shells:
            self._mesh_areas(
                md,
                selection=load_shell_selection,
                frame_elements=new_elems,
                frame_assignments=new_assigns,
            )
            self._merge_coincident_nodes(md)

            # Split frames at shell mesh nodes.
            # Only splits frames whose root parent has AtJoints=True
            # in the original SAP2000 auto-mesh data.
            if self.config.get("split_frames_at_shell_nodes", True):
                _before = len(new_elems)
                (
                    new_elems,
                    new_assigns,
                    split_dist_loads,
                    frame_element_types,
                    edge_loads_from_areas,
                    _ties,
                ) = self._split_frames_at_shell_subdiv(
                    md,
                    new_elems,
                    new_assigns,
                    split_dist_loads,
                    frame_element_types,
                    edge_loads=edge_loads_from_areas,
                    exclude_area_ids=loads_only_area_ids,
                )
                coincident_shell_ties.extend(_ties)
                _after = len(new_elems)
                if _after > _before:
                    self._log.debug(
                        "preprocessor",
                        f"_split_frames_at_shell_subdiv: split {_after - _before} "
                        f"new frame(s) ({_before} → {_after})",
                    )
                self._merge_coincident_nodes(md)

            # N×N shell subdivision (opt-in, additional refinement)
            self._subdivide_shells_in_model_data(md)

            if self.config.get("subdivide_shells", 0):
                # Second round of frame splitting for sub-division nodes
                (
                    new_elems,
                    new_assigns,
                    split_dist_loads,
                    frame_element_types,
                    edge_loads_from_areas,
                    _ties,
                ) = self._split_frames_at_shell_subdiv(
                    md,
                    new_elems,
                    new_assigns,
                    split_dist_loads,
                    frame_element_types,
                    edge_loads=edge_loads_from_areas,
                    exclude_area_ids=loads_only_area_ids,
                )
                coincident_shell_ties.extend(_ties)
                self._merge_coincident_nodes(md)

            # Classify areas after meshing (always-on geometric role)
            area_element_types: dict[str, str] = {}
            for aid, area in md.area_elements.items():
                if getattr(area, "inactive", False):
                    continue
                if getattr(area, "opening", False) or getattr(area, "null", False):
                    continue  # voids / load patches never become shells
                area_element_types[aid] = self._classify_element_type(
                    area, is_area=True, nodes=md.nodes
                )
        else:
            area_element_types = {}

        # ── 5b. Transfer null-area (load-patch) uniform loads onto the slab ──
        # A null area is a load patch, not a shell: its uniform pressure must
        # reach the enclosing slab, not the patch's own corners.  Re-parent
        # after meshing so the slab sub-elements under each patch carry it.
        md.area_uniform_loads = transfer_null_area_loads(
            md.area_elements,
            md.area_assignments,
            md.nodes,
            getattr(md, "area_uniform_loads", []),
        )

        # ── 6. Detect constraint edges (opt-in diagnostic) ──────
        raw_edges = []
        if self.config.get("detect_constraint_edges", False):
            raw_edges = self._detect_constraint_edges(md, new_elems, new_assigns)

        # ── 7. Detect diaphragm levels ───────────────────────────
        # Returns (sorted Z elevations, per-constraint node groups).
        # The per-group components preserve S2K constraint identity so
        # independent diaphragms at the same elevation stay separate.
        diaphragm_levels, diaphragm_components = self._detect_diaphragm_levels(md)
        # SAP2000 BODY constraints (6-DOF rigid bodies) are applied by the
        # AnalysisBuilder as `rigidLink('beam')` MPCs — recorded here.
        rigid_body_components = self._detect_rigid_body_constraints(md)

        # ── 7a. MPC guard: rigidLink MPC end offsets vs diaphragm/BODY MPCs ──
        # ``rigid_offset_method="mpc"`` ties each joint node (as the rigidLink
        # master) to its offset node; diaphragm / BODY constraints then make
        # those same joints slaves of another MPC.  The Transformation handler
        # cannot chain a node that is a master in one constraint and a slave
        # in another, so the domain silently degrades (wrong results or a
        # singular system).  Warn rather than raise: the conflict is only
        # real when a joint actually belongs to both, but the cost of a false
        # negative is silent corruption.
        if self._rigid_offset_method() == "mpc" and offset_rigid_links:
            config_diaphragms = self.config.get("rigid_diaphragms", None)
            diaphragms_active = config_diaphragms is not False and (
                bool(diaphragm_components) or config_diaphragms is not None
            )
            bodies_active = bool(rigid_body_components)
            if diaphragms_active or bodies_active:
                warnings.warn(
                    "rigid_offset_method='mpc' (rigidLink MPC end offsets) "
                    "coexists with diaphragm/BODY multipoint constraints; the "
                    "same joint nodes become rigidLink masters and "
                    "diaphragm/BODY slaves, which the Transformation handler "
                    "cannot chain — results are silently corrupted. Use "
                    "rigid_offset_method='jntOffset' (default) or 'beam'.",
                    stacklevel=2,
                )

        # ── 7b. Re-map frame end releases onto final active leaves ──
        # A release is an end property of the original member; after all
        # splitting it belongs to the first/last leaf of the chain.  This
        # runs on the final ``new_elems`` (post shell-node split) so releases
        # keyed to parents deactivated by any splitting pass are transferred
        # to the correct ultimate leaves before ``plan_releases`` consumes
        # them.
        frame_releases = _remap_frame_releases(getattr(md, "frame_releases", {}) or {}, new_elems)

        # ── 7c. Re-map frame end offsets onto final active leaves ──
        # ``carried_offsets`` (the ``"jntOffset"`` path) is keyed by the
        # original (pre-split) frame id, but ``_add_beam_column`` looks the
        # offsets up by the *child* ``elem_id``.  Re-key them after every
        # splitting pass (interior joints and shell-node subdivision) so the
        # I-end lands on the first active leaf and the J-end on the last,
        # mirroring ``_remap_frame_releases``.
        carried_offsets = _remap_frame_end_offsets(carried_offsets, new_elems)

        # ── 7d. Re-key frame gravity loads onto the final active leaves ──
        # Gravity-load multipliers are a *member* property, so after every
        # frame-splitting pass (interior joints, span-load subdivision and
        # shell-node subdivision) they must land on the ultimate active leaves —
        # a multiplier left on an inactive parent is dropped by the builder.
        # Runs after ``_split_frames_at_shell_subdiv`` (step 5), so an unsplit
        # leaf's multiplier is applied exactly once.
        md.frame_gravity_loads = _redistribute_frame_gravity_loads(
            getattr(md, "frame_gravity_loads", []), new_elems
        )

        # ── 8. Build MeshModel ───────────────────────────────────
        base_z = min((nd.z for nd in md.nodes.values()), default=None)

        # Pre-assign material and section tags so AnalysisBuilder
        # does not need to auto-assign them (deterministic recreation).
        material_tags: dict[str, int] = {}
        for i, mat_name in enumerate(md.materials.keys(), start=1):
            material_tags[mat_name] = i

        section_tags: dict[str, int] = {}
        for i, sec_name in enumerate(md.sections.keys(), start=len(material_tags) + 1):
            section_tags[sec_name] = i

        # ── 8b. Create type-specific section variants (stiffness factors) ──
        # For each (section, element_type) pair where the type factor != 1.0,
        # create a variant section in md.sections with a modified material E_mod.
        # The AnalysisBuilder._add_beam_column looks for variant_key in section_tags.
        _sf = self.config.get("stiffness_factors")
        if _sf and frame_element_types:
            # Determine which types have non-unity factors
            variant_types = {
                etype
                for etype in ("beam", "column", "brace", "wall", "slab")
                if _sf.get(etype, 1.0) != 1.0
            }
            # Collect which sections need which variant
            _needed: dict[str, set] = {}  # sec_name → set of etypes
            for eid, etype in frame_element_types.items():
                if etype in variant_types:
                    sec_name = new_assigns.get(eid, "")
                    if sec_name and sec_name in md.sections:
                        _needed.setdefault(sec_name, set()).add(etype)
            next_mat_tag = max(material_tags.values(), default=0) + 1
            next_sec_tag = max(section_tags.values(), default=0) + 1
            for sec_name, etypes in _needed.items():
                base_sec = md.sections[sec_name]
                for etype in sorted(etypes):
                    variant_sec_name = f"{sec_name}__{etype}"
                    if variant_sec_name in section_tags:
                        continue
                    # Clone the material with scaled E_mod
                    # Per ACI 318, cracked-section stiffness factors only
                    # apply to concrete materials.  Composite/steel sections
                    # are left at full gross stiffness.
                    base_mat_name = base_sec.material
                    base_mat = md.materials.get(base_mat_name)
                    if base_mat is None or base_mat.type.lower() != "concrete":
                        self._log.warning(
                            "preprocessor",
                            f"Section '{sec_name}' material '{base_mat_name}' is not concrete — "
                            f"skipping stiffness factor for {etype}",
                        )
                        continue
                    variant_mat_name = f"{base_mat_name}__{etype}"
                    if variant_mat_name not in material_tags:
                        factor = _sf.get(etype, 1.0)
                        from copy import deepcopy

                        var_mat = deepcopy(base_mat)
                        if var_mat.E_mod:
                            var_mat.E_mod *= factor
                        if var_mat.G_mod:
                            var_mat.G_mod *= factor
                        md.materials[variant_mat_name] = var_mat
                        material_tags[variant_mat_name] = next_mat_tag
                        next_mat_tag += 1
                    # Clone the section pointing to the modified material
                    var_sec = deepcopy(base_sec)
                    var_sec.material = variant_mat_name
                    var_sec.name = variant_sec_name
                    md.sections[variant_sec_name] = var_sec
                    section_tags[variant_sec_name] = next_sec_tag
                    next_sec_tag += 1

        # ── 8b. Panel zones (Krawinkler & Gupta joint springs) ──────
        # Splits each beam-column joint into a column node (pass-through) and a
        # coincident ``*_pz`` beam node, re-points the beams, and records the
        # spring parameters for the builder.  Runs after every frame-splitting
        # pass and after material defaults, but before orphan removal so the
        # ``*_pz`` nodes are retained as element-referenced.
        panel_zones: dict[str, PanelZoneSpec] = self._prepare_panel_zones(
            md, new_elems, new_assigns
        )

        # ── 8c. RC beam-column joints (Lowes--Altoontash) ──────────────
        # Infers the 13-spring joint specs from the connected members' sections
        # (no topology split — the native ``beamColumnJoint`` element is
        # emitted in place by the builder).
        rc_joints: dict[str, BeamColumnJointSpec] = self._prepare_rc_joints(
            md, new_elems, new_assigns, carried_offsets
        )

        # A split RC joint re-points its members onto panel-face nodes, so the
        # original joint node is no longer element-referenced and would be
        # orphaned below.  When the joint was a diaphragm participant, re-point
        # the diaphragm onto the in-plane face nodes (the ±X beam faces and,
        # for the ``Joint3D`` tier, the ±Y faces) so the ``rigidDiaphragm`` MPC
        # still ties the actual structural nodes — and orphan removal can never
        # leave a stale joint id in ``diaphragm_components``.
        if rc_joints:
            for _z, _diaph_ids in diaphragm_components:
                _replaced = []
                for _nid in _diaph_ids:
                    _spec = rc_joints.get(_nid)
                    if _spec is None:
                        _replaced.append(_nid)
                        continue
                    _replaced.append(_spec.left_beam_node)
                    _replaced.append(_spec.right_beam_node)
                    if _spec.neg_y_face_node:
                        _replaced.append(_spec.neg_y_face_node)
                    if _spec.pos_y_face_node:
                        _replaced.append(_spec.pos_y_face_node)
                _diaph_ids[:] = _replaced

        # ── 9. Remove orphan nodes (not referenced by any element) ──
        # Nodes that carry joint loads are retained even when they are not
        # referenced by any frame/area element — the MASS SOURCE → JOINT
        # LOADS flow lumps mass onto those nodes, so dropping them would
        # silently discard all seismic mass (and the eigen problem would
        # have no mass).
        referenced: set[str] = set()
        for fe in new_elems.values():
            if not getattr(fe, "inactive", False):
                referenced.add(fe.node_i)
                referenced.add(fe.node_j)
        # RC joint face nodes — the empty ±Y faces of a ``Joint3D`` are not
        # referenced by any frame element, but the joint element the builder
        # emits consumes them, so they must be retained through orphan removal.
        for _spec in rc_joints.values():
            referenced.add(_spec.bottom_column_node)
            referenced.add(_spec.top_column_node)
            referenced.add(_spec.left_beam_node)
            referenced.add(_spec.right_beam_node)
            if _spec.neg_y_face_node:
                referenced.add(_spec.neg_y_face_node)
            if _spec.pos_y_face_node:
                referenced.add(_spec.pos_y_face_node)
        for aid, ae in md.area_elements.items():
            if getattr(ae, "inactive", False):
                continue
            if aid in loads_only_area_ids:
                continue  # these areas have no shells, skip their nodes
            referenced.update(ae.node_ids)
        for jl in getattr(md, "joint_loads", []):
            referenced.add(str(jl.node_id))
        # Point-spring nodes are supports — retain them even when no frame or
        # area element references them (a standalone soil point support).
        referenced.update(getattr(md, "point_spring_assignments", {}).keys())
        # Joint springs (SAP2000 ``JOINT SPRING ASSIGNMENTS``) are node-scoped
        # supports too — retain their nodes even when no frame/area element
        # references them (e.g. an element-less spring node in a diaphragm).
        referenced.update(js.node_id for js in getattr(md, "joint_springs", []))
        # Joint nodes referenced only by the rigid links (from frame end
        # offsets) must be retained — the links connect the shortened
        # member ends back to the original joint node, so dropping them
        # would leave those nodes (and their slaves) unconnected.
        for _lid, _n_i, _n_j, _tag in offset_rigid_links:
            referenced.add(_n_i)
            referenced.add(_n_j)
        # Joint nodes referenced only by a BODY constraint (no element of
        # their own) must be retained — the rigidLink MPCs tie them to the
        # group master, and dropping them would silently drop the body.
        for _name, _body_ids, _dof_flags in rigid_body_components:
            referenced.update(_body_ids)
        # Joint nodes referenced only by a DIAPHRAGM constraint (no element of
        # their own) are retained **only when the diaphragm will actually be
        # applied and the node carries a restraint**.  The rigidDiaphragm MPC
        # couples the in-plane DOFs (ux, uy, rz), leaving uz/rx/ry free, so an
        # unrestrained, element-less node would be singular — drop it with the
        # other orphans.  A *restrained* one must be kept so its support is
        # not silently discarded (the orphan-node pass below would otherwise
        # remove the node and the restraint filter would follow with a
        # warning).  Mirrors the BODY-constraint retention above (a BODY tie
        # is full-DOF, so its nodes are always retained).
        if self.config.get("rigid_diaphragms", None) is not False:
            for _z, _diaph_ids in diaphragm_components:
                for _nid in _diaph_ids:
                    if _nid in md.restraints:
                        referenced.add(_nid)
        # Link-endpoint nodes must be retained — the link element connects them
        # (a grounded link connects node_i to a fixed ground node instead), so
        # dropping a link-only node would leave the link dangling.
        for link in getattr(md, "link_connectivity", []):
            if link.node_i:
                referenced.add(link.node_i)
            if link.node_j:
                referenced.add(link.node_j)
        # Coincident shell↔frame tie endpoints must be retained too.  The
        # builder emits an equalDOF between each pair, and RC joint splitting
        # re-points a frame off its joint node J — so J (the tie's frame
        # endpoint) can end up with no other retaining reference and would
        # otherwise be orphaned, leaving the published tie pair with a stale
        # endpoint the retained-joint connector can no longer reach.
        for _frame_id, _shell_id in coincident_shell_ties:
            referenced.add(_frame_id)
            referenced.add(_shell_id)
        # Opening (void) corner nodes are moved to ``orphan_nodes`` rather than
        # kept in ``nodes``, so no OpenSees-domain consumer can accidentally
        # create them; ``net_area`` resolves opening vertices from both
        # collections.  ``opening_node_ids`` records which orphans are opening
        # corners for tracing.
        opening_node_ids: set[str] = set()
        for aid, ae in md.area_elements.items():
            if not getattr(ae, "opening", False):
                continue
            for nid in ae.node_ids:
                if nid in md.nodes and nid not in referenced:
                    opening_node_ids.add(nid)
        orphan_nodes: dict[str, Node] = {}
        for nid in list(md.nodes.keys()):
            if nid not in referenced:
                orphan_nodes[nid] = md.nodes.pop(nid)
        if orphan_nodes:
            pass  # kept for visualisation

        # A restraint referencing a node that was just removed would otherwise
        # survive into the MeshModel and, later, the OpenSees domain as a fix
        # on a non-existent node — the structure would solve as if unsupported.
        # Filter it out and warn: a support node that is being dropped is always
        # a modelling error, never a silent no-op.
        for nid in [nid for nid in md.restraints if nid not in md.nodes]:
            self._log.warning(
                "preprocessor",
                f"restraint on removed node {nid!r} was dropped — the node is "
                "referenced by no surviving element (see the orphan-node pass)",
            )
            del md.restraints[nid]

        # ── 9b. Hinge-eligible segmentation (route-agnostic topology) ──
        # One ordered segment list per member, cut at hinge-eligible points
        # (member ends + framing points, minus braces / released ends).  Stored
        # frozen on the MeshModel; the builder consumes it only on the
        # lumped-hinge route (see docs/imk_member_classification.md (c)/(e)).
        frame_segments = segment_members(
            new_elems,
            md.nodes,
            frame_element_types=frame_element_types,
            frame_releases=frame_releases,
        )

        # ── 9c. Per-column gravity axial (raw P_g, tributary) ─────
        # Fills ``FrameSegment.axial`` for column segments from the seismic
        # weight (``added_masses``) and warns on transfer columns — a column
        # bottom on a beam, no column below — where the closed-form stack is
        # unreliable (docs/imk_member_classification.md (b)).
        if getattr(md, "added_masses", None):
            frame_segments, transfer_ids = fill_column_gravity_axial(
                frame_segments,
                new_elems,
                md.nodes,
                frame_element_types,
                added_masses=md.added_masses,
                restraints=md.restraints,
                g=g_from_units(md.units),
            )
            if transfer_ids:
                warnings.warn(
                    "transfer column(s) detected: "
                    + ", ".join(sorted(transfer_ids))
                    + " — the tributary gravity axial is unreliable there; "
                    "run a static analysis to override P_g "
                    "(docs/imk_member_classification.md (b)).",
                    stacklevel=2,
                )

        # ── 10. Resolve per-element creation properties ────────────
        # Build the MeshModel first, then resolve properties directly
        # onto it using the mutated model_data (md) which contains
        # derived elements (split/meshed children).
        # Point-load redistribution walks a split parent's node coordinates to
        # locate the child that carries each load.  A member ending at a split
        # RC joint has its parent's far endpoint on the (now-orphaned) joint
        # node, so the redistribution needs those pre-orphan coordinates — but
        # must not re-add the orphaned node to the analysis domain.
        redistribution_nodes = dict(md.nodes)
        redistribution_nodes.update(orphan_nodes)
        redistributed_point_loads = _redistribute_frame_point_loads(
            getattr(md, "frame_point_loads", []), new_elems, redistribution_nodes
        )
        # Resolve SAFE soil/foundation springs to node-level supports (point
        # springs 1:1; line/area springs distributed to their nodes).
        point_springs = self._resolve_springs(md, new_elems)
        mesh_model = MeshModel(
            nodes=md.nodes,
            frame_elements=new_elems,
            frame_assignments=new_assigns,
            frame_releases=frame_releases,
            area_elements=md.area_elements,
            area_assignments=md.area_assignments,
            area_offsets=area_offsets,
            links=getattr(md, "link_connectivity", []),
            link_assignments=getattr(md, "link_assignments", {}),
            link_properties=getattr(md, "link_properties", {}),
            frame_dist_loads=split_dist_loads,
            edge_loads_from_areas=edge_loads_from_areas,
            detected_edge_pairs=raw_edges,
            diaphragm_levels=diaphragm_levels,
            diaphragm_components=diaphragm_components,
            rigid_body_components=rigid_body_components,
            offset_rigid_links=offset_rigid_links,
            coincident_shell_ties=coincident_shell_ties,
            frame_end_offsets=carried_offsets,
            frame_element_types=frame_element_types,
            frame_segments=frame_segments,
            area_element_types=area_element_types,
            panel_zones=panel_zones,
            rc_joints=rc_joints,
            diaphragm_z_tolerance=float(self.config.get("diaphragm_z_tolerance", 0.01)),
            materials=md.materials,
            sections=md.sections,
            groups=getattr(md, "groups", {}),
            restraints=md.restraints,
            point_springs=point_springs,
            base_z=base_z,
            units=md.units,
            model_name=getattr(md, "name", ""),
            material_tags=material_tags,
            section_tags=section_tags,
            loads_only_area_ids=loads_only_area_ids,
            orphan_nodes=orphan_nodes,
            opening_node_ids=opening_node_ids,
            # Pass through load collections for AnalysisBuilder consumption
            joint_loads=getattr(md, "joint_loads", []),
            added_masses=getattr(md, "added_masses", {}),
            added_rotational_masses=getattr(md, "added_rotational_masses", {}),
            added_rotational_mass_coord_sys=getattr(md, "added_rotational_mass_coord_sys", {}),
            frame_point_loads=redistributed_point_loads,
            frame_gravity_loads=getattr(md, "frame_gravity_loads", []),
            area_gravity_loads=getattr(md, "area_gravity_loads", []),
            area_uniform_loads=getattr(md, "area_uniform_loads", []),
            load_patterns=getattr(md, "load_patterns", {}),
            load_protocols=getattr(md, "load_protocols", []),
            mass_sources=getattr(md, "mass_sources", {}),
            load_cases=getattr(md, "load_cases", {}),
            load_combinations=getattr(md, "load_combinations", {}),
            response_spectrum_functions=getattr(md, "response_spectrum_functions", {}),
            shell_uniform_load_sets=getattr(md, "shell_uniform_load_sets", {}),
            shell_uniform_load_set_assignments=getattr(
                md, "shell_uniform_load_set_assignments", {}
            ),
            stories=getattr(md, "stories", []),
            story_levels=story_levels,
        )
        # Resolve against the mutated md so derived-element IDs
        # (from splitting/meshing) can be matched by selections.
        self._resolve_element_properties(mesh_model, md)

        return mesh_model

    # ── Internal helpers ──────────────────────────────────────────

    def _prepare_panel_zones(
        self,
        md: SAPModelData,
        frame_elements: dict[str, FrameElement],
        frame_assignments: dict[str, str],
    ) -> dict[str, PanelZoneSpec]:
        """Split beam-column joints into Krawinkler & Gupta panel-zone springs.

        Activated via ``config['panel_zone_model'] = 'krawinkler_gupta'``.  Each
        node shared by at least one column (vertical) and one beam is kept as
        the column node; a coincident ``*_pz`` beam node is added and the beams
        are re-pointed to it.  The spring parameters (``my``, ``k_theta``,
        ``b``) are computed from the column/beam section and material
        properties already normalised into model units, and returned keyed by
        the column node ID for the builder to emit.

        This replicates the joint-classification logic of the former
        ``AnalysisBuilder._create_panel_zones`` verbatim (vertical columns vs.
        beams at a shared end node), so the set of joints that get a panel zone
        is unchanged by the move from build time to preprocessing.

        Args:
            md: The (copied) model data; ``md.nodes`` is mutated in place to add
                the ``*_pz`` nodes.
            frame_elements: The final split-frame elements; beams at panel-zone
                joints are re-pointed via copy-on-write (``dataclasses.replace``),
                leaving the source frame objects untouched.
            frame_assignments: elem_id → section name.

        Returns:
            A ``{column_node_id: PanelZoneSpec}`` mapping (empty when the
            panel-zone model is off or no joints qualify).
        """
        if self.config.get("panel_zone_model") != "krawinkler_gupta":
            return {}

        nodes = md.nodes
        sections = md.sections
        materials = md.materials
        elements = frame_elements
        assignments = frame_assignments

        # ── Classify each active element as column (vertical) or beam ──
        is_vertical: dict[str, bool] = {}
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            ni = nodes.get(elem.node_i)
            nj = nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            dx, dy, dz = nj.x - ni.x, nj.y - ni.y, nj.z - ni.z
            is_vertical[eid] = abs(dz) >= abs(dx) and abs(dz) >= abs(dy)

        # ── Joints: nodes shared by ≥1 column and ≥1 beam ──
        cols_at: dict[str, list[str]] = {}
        beams_at: dict[str, list[str]] = {}
        for eid, vert in is_vertical.items():
            elem = elements[eid]
            for nid in (elem.node_i, elem.node_j):
                (cols_at if vert else beams_at).setdefault(nid, []).append(eid)
        joints = sorted(set(cols_at) & set(beams_at))
        if not joints:
            return {}

        next_node_tag = max((nd.node_tag for nd in nodes.values()), default=0) + 1
        hardening = float(self.config.get("panel_zone_hardening", 0.03))

        panel_zones: dict[str, PanelZoneSpec] = {}
        for nid in joints:
            col_eid = cols_at[nid][0]
            beam_eid = beams_at[nid][0]
            col_sec = sections.get(assignments.get(col_eid))
            beam_sec = sections.get(assignments.get(beam_eid))
            if col_sec is None or beam_sec is None:
                continue
            mat = materials.get(col_sec.material)
            if mat is None:
                continue
            Fy = getattr(mat, "Fy", 0.0) or 0.0
            E = getattr(mat, "E_mod", 0.0) or 0.0
            if Fy <= 0.0 or E <= 0.0:
                self._log.warning(
                    "elements",
                    f"  ⚠ Panel-zone joint '{nid}': column material "
                    f"'{col_sec.material}' is missing or has non-positive "
                    "Fy/E_mod — skipping joint.",
                )
                continue
            # Shear modulus falls back to 0.4·E (≈ ν=0.25 steel) when the
            # material carries no explicit G_mod — never a hardcoded SI literal.
            G = getattr(mat, "G_mod", 0.0) or 0.0
            if G <= 0.0:
                G = 0.4 * E
            A_c = getattr(col_sec, "A", 0.0) or 0.0
            I_c = getattr(col_sec, "I33", 0.0) or 0.0
            I_b = getattr(beam_sec, "I33", 0.0) or 0.0
            A_b = getattr(beam_sec, "A", 0.0) or 0.0
            d_c = getattr(col_sec, "depth", None) or 2.0 * math.sqrt(I_c / max(A_c, 1e-12))
            d_b = getattr(beam_sec, "depth", None) or 2.0 * math.sqrt(I_b / max(A_b, 1e-12))
            t_p = getattr(col_sec, "tw", None) or (A_c / max(d_c, 1e-12))

            my = 0.55 * Fy * d_c * t_p * d_b
            k_theta = 0.95 * G * t_p * d_c * d_b

            # ── Split the joint: a coincident beam node + re-point beams ──
            beam_node_id = self._next_panel_zone_node_id(nid, nodes)
            joint = nodes[nid]
            nodes[beam_node_id] = Node(
                node_id=beam_node_id,
                node_tag=next_node_tag,
                x=joint.x,
                y=joint.y,
                z=joint.z,
            )
            next_node_tag += 1
            for eid in beams_at[nid]:
                elem = elements[eid]
                # Copy-on-write: replace the element only when an endpoint
                # changes, so the source FrameElement object is never mutated.
                new_node_i = beam_node_id if elem.node_i == nid else elem.node_i
                new_node_j = beam_node_id if elem.node_j == nid else elem.node_j
                if new_node_i != elem.node_i or new_node_j != elem.node_j:
                    elements[eid] = replace(elem, node_i=new_node_i, node_j=new_node_j)

            panel_zones[nid] = PanelZoneSpec(
                column_node_id=nid,
                beam_node_id=beam_node_id,
                my=my,
                k_theta=k_theta,
                b=hardening,
            )

        return panel_zones

    @staticmethod
    def _next_panel_zone_node_id(column_node_id: str, nodes: dict[str, Node]) -> str:
        """Return a non-clobbering ``*_pz`` node ID for a column node.

        Prefers ``f"{column_node_id}_pz"``; if that name is already taken (e.g.
        a source node happens to end in ``_pz``), appends an ordinal
        (``_pz_1``, ``_pz_2``, …) until a free ID is found.

        Args:
            column_node_id: The original joint node ID.
            nodes: The node dict to check against.

        Returns:
            A node ID that is not already a key of *nodes*.
        """
        base = f"{column_node_id}_pz"
        if base not in nodes:
            return base
        ordinal = 1
        while f"{column_node_id}_pz_{ordinal}" in nodes:
            ordinal += 1
        return f"{column_node_id}_pz_{ordinal}"

    # ── RC beam-column joints (Lowes--Altoontash) ──────────────────

    def _resolve_joint_model_overrides(self, md: SAPModelData) -> dict[str, dict]:
        """Resolve ``set_joint_model`` overrides to ``{node_id: params}``.

        Each ``set_joint_model`` step recorded a :class:`ModellingOverride`
        whose ``selection`` expression scopes which joint *nodes* get the tier.
        A node selected by several records takes the **last** one (records are
        authored in order).  Returns ``{}`` when no override is present.
        """
        resolved: dict[str, dict] = {}
        for ov in getattr(md, "modelling_overrides", ()) or ():
            if ov.kind != OVERRIDE_JOINT_MODEL:
                continue
            sel = Selection.from_string(ov.selection) if ov.selection else Selection()
            for nid in sel.get_node_ids(md):
                resolved[nid] = dict(ov.params or {})
        return resolved

    def _apply_joint_bars_override(self, spec: BeamColumnJointSpec, bars: dict) -> None:
        """Apply a per-group ``bars`` override to one joint spec.

        The ``bars`` param names the bars that actually pass through / anchor in
        the joint — ``{"column": {"nbars": …, "dbar": …}, "beam_top": {…},
        "beam_bottom": {…}}`` — overriding the zero-config inference (all section
        bars assumed to pass through).  Only ``nbars`` / ``dbar`` are overridable;
        a group's strengths and development length are unchanged.
        """

        def _apply(group: BarSlipGroup, override: dict) -> None:
            if not override:
                return
            if override.get("nbars") is not None:
                group.nbars = int(override["nbars"])
            if override.get("dbar") is not None:
                group.dbar = float(override["dbar"])

        _apply(spec.column, bars.get("column") or {})
        for beam in spec.beams:
            _apply(beam.top, bars.get("beam_top") or {})
            _apply(beam.bottom, bars.get("beam_bottom") or {})

    def _rigid_tier_joint_nodes(
        self,
        md: SAPModelData,
        elements: dict[str, FrameElement],
        assignments: dict[str, str],
    ) -> set[str]:
        """Return the RC beam-column joint nodes scoped to the rigid tier.

        ``set_joint_model(tier="rigid")`` selects Level-1 rigid end zones at the
        selected joints (no joint element).  This resolves those overrides to the
        nodes that are actually RC beam-column joints (shared by ≥1 column and
        ≥1 beam) so ``run()`` step 3 can generate their end zones before the
        offset application.

        ``assignments`` is the post-split frame→section map (``run()``'s
        ``new_assigns``), not ``md.frame_assignments`` — the latter is keyed by
        the original frame ids and would not resolve a split beam's active
        children, so a concrete member whose parent split would be mis-read as
        non-RC and excluded from the rigid-tier override.
        """
        overrides = self._resolve_joint_model_overrides(md)
        rigid = {nid for nid, p in overrides.items() if p.get("tier") == "rigid"}
        if not rigid:
            return set()
        nodes = md.nodes
        sections = md.sections
        concrete = (ConcreteRectangularSection, ConcreteCircularSection)
        cols: set[str] = set()
        beams: set[str] = set()
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            # Only RC members participate in the RC rigid-tier override: a
            # steel frame's vertical + horizontal members must not be mistaken
            # for an RC joint (the separate global ``rigid_end_zones`` option
            # serves steel frames).
            sec = sections.get(assignments.get(eid)) if assignments.get(eid) else None
            if not isinstance(sec, concrete):
                continue
            ni = nodes.get(elem.node_i)
            nj = nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            dx, dy, dz = nj.x - ni.x, nj.y - ni.y, nj.z - ni.z
            vert = abs(dz) >= abs(dx) and abs(dz) >= abs(dy)
            (cols if vert else beams).add(elem.node_i)
            (cols if vert else beams).add(elem.node_j)
        return rigid & cols & beams

    def _prepare_rc_joints(
        self,
        md: SAPModelData,
        frame_elements: dict[str, FrameElement],
        frame_assignments: dict[str, str],
        carried_offsets: dict[str, FrameEndOffset],
    ) -> dict[str, BeamColumnJointSpec]:
        """Infer RC beam-column joint specs at RC beam-column joints.

        Three activation signals gate a joint, in decreasing precedence:

        1. a ``set_joint_model`` :class:`ModellingOverride` (Selection-scoped),
        2. ``config['joint_model']`` (``"lowes_altoontash"`` | ``"shear_panel"``),
        3. a panel-zone assignment on the joint (``SAPModelData.joint_panel_zones``,
           parsed from ``JOINT PANEL ZONE ASSIGNMENTS`` / ``PANEL ZONE
           ASSIGNMENTS``) — which defaults the joint to the ``shear_panel`` tier.

        Each node shared by at least one column (vertical) and at least one beam
        is turned into a :class:`BeamColumnJointSpec` whose three bar groups
        (column / beam-top / beam-bottom) are *inferred* from the connected
        members' own sections — the joint's rebar is the same rebar as the
        members, never separately specified.  The spec's ``tier`` selects the
        emission (Level 2 ``shear_panel`` or Level 3 ``lowes_altoontash``).
        Unlike ``_prepare_panel_zones``, no topology is mutated beyond the
        four-face split: the builder emits the joint element in place.

        Returns:
            A ``{joint_node_id: BeamColumnJointSpec}`` mapping (empty when the
            joint model is off, no joints qualify, or no joint is RC).
        """
        joint_overrides = self._resolve_joint_model_overrides(md)
        global_tier = self.config.get("joint_model")
        global_model = global_tier in ("lowes_altoontash", "shear_panel", "joint3d")
        panel_zones = getattr(md, "joint_panel_zones", {}) or {}
        if not joint_overrides and not global_model and not panel_zones:
            return {}

        nodes = md.nodes
        sections = md.sections
        materials = md.materials
        elements = frame_elements
        assignments = frame_assignments
        units = md.units
        restraints = md.restraints

        # ── Classify each active element as column (vertical) or beam ──
        is_vertical: dict[str, bool] = {}
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            ni = nodes.get(elem.node_i)
            nj = nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            dx, dy, dz = nj.x - ni.x, nj.y - ni.y, nj.z - ni.z
            is_vertical[eid] = abs(dz) >= abs(dx) and abs(dz) >= abs(dy)

        # ── Joints: nodes shared by ≥1 column and ≥1 beam ──
        cols_at: dict[str, list[str]] = {}
        beams_at: dict[str, list[str]] = {}
        for eid, vert in is_vertical.items():
            elem = elements[eid]
            for nid in (elem.node_i, elem.node_j):
                (cols_at if vert else beams_at).setdefault(nid, []).append(eid)
        joints = sorted(set(cols_at) & set(beams_at))
        if not joints:
            return {}

        next_node_tag = max((nd.node_tag for nd in nodes.values()), default=0) + 1

        rc_joints: dict[str, BeamColumnJointSpec] = {}
        for nid in joints:
            override = joint_overrides.get(nid)
            if override is not None:
                tier = override.get("tier", "joint3d")
            elif global_model:
                tier = global_tier
            elif nid in panel_zones:
                # A panel-zone assignment in the source (``JOINT PANEL ZONE
                # ASSIGNMENTS`` / ``PANEL ZONE ASSIGNMENTS``) defaults the joint
                # to the Level 2 shear-panel tier.
                tier = "shear_panel"
            else:
                continue
            if tier == "rigid":
                # Level 1 — rigid end zones already model the joint.
                continue
            if tier not in ("lowes_altoontash", "shear_panel", "joint3d"):
                self._log.warning(
                    "elements",
                    f"  ⚠ RC joint '{nid}': unknown tier '{tier}' — skipping.",
                )
                continue
            col_eids = cols_at[nid]
            beam_eids = beams_at[nid]
            # Resolve the cruciform members first: two columns, two in-plane
            # (±X) beams, and — for the six-face ``joint3d`` specimens — the two
            # out-of-plane (±Y) transverse beams.  Only the in-plane beams feed
            # the joint spec (they drive the joint shear); the transverse beams
            # are re-pointed onto the ±Y faces by the split.
            members = self._resolve_rc_joint_members(nid, col_eids, beam_eids, nodes, elements)
            if members is None:
                self._log.warning(
                    "elements",
                    f"  ⚠ RC joint '{nid}': not a two-column/two-beam interior "
                    "joint — skipping the joint split.",
                )
                continue
            bottom_eid, top_eid, left_eid, right_eid, neg_y_eid, pos_y_eid = members
            if (neg_y_eid or pos_y_eid) and tier != "joint3d":
                self._log.warning(
                    "elements",
                    f"  ⚠ RC joint '{nid}': transverse (±Y) beams require the "
                    "joint3d tier — skipping the joint split.",
                )
                continue
            col_eids = [bottom_eid, top_eid]
            col_secs = [sections.get(assignments.get(e)) for e in col_eids]
            beam_secs = [sections.get(assignments.get(e)) for e in (left_eid, right_eid)]
            spec = self._build_rc_joint_spec(
                nid, col_eids, [left_eid, right_eid], beam_secs, col_secs, materials, units
            )
            if spec is None:
                continue
            # Resolve and validate the shear-panel envelope *after* the joint is
            # confirmed RC (a non-concrete / rebar-less joint is skipped above),
            # and before the split re-points the members: a missing or malformed
            # envelope would otherwise leave the face nodes disconnected.  The
            # Pinching4-based tiers consume it; the ``joint3d`` tier calibrates
            # from the Kim–LaFave–Song peak instead, so it needs no envelope.
            if tier in ("lowes_altoontash", "shear_panel"):
                env = self.config.get("joint_shear_panel")
                if not env:
                    raise ValueError(
                        f"RC joint '{nid}': tier '{tier}' requires the "
                        "joint_shear_panel envelope — supply "
                        "config['joint_shear_panel'] = {'stress': [...], "
                        "'distortion': [...]}."
                    )
                _stress = env.get("stress")
                _distortion = env.get("distortion")
                if not _stress or not _distortion:
                    raise ValueError(
                        "joint_shear_panel envelope is malformed: 'stress' and "
                        "'distortion' must both be present "
                        f"(got {_stress!r} / {_distortion!r})."
                    )
                if len(_stress) != 4 or len(_distortion) != 4:
                    raise ValueError(
                        "joint_shear_panel envelope must carry exactly four "
                        "stresses and four distortions "
                        f"(got {len(_stress)} / {len(_distortion)})."
                    )
                if not all(
                    isinstance(v, (int, float)) and math.isfinite(v) and v > 0.0 for v in _stress
                ):
                    raise ValueError(
                        f"joint_shear_panel stresses must be finite and positive (got {_stress!r})."
                    )
                if not all(
                    isinstance(v, (int, float)) and math.isfinite(v) and v > 0.0
                    for v in _distortion
                ):
                    raise ValueError(
                        "joint_shear_panel distortions must be finite and positive "
                        f"(got {_distortion!r})."
                    )
                if not all(a < b for a, b in zip(_distortion, _distortion[1:])):
                    raise ValueError(
                        "joint_shear_panel distortions must be strictly increasing "
                        f"(got {_distortion!r})."
                    )
                # Carry the validated envelope on the frozen spec, so the
                # AnalysisBuilder can emit the native joint from the mesh alone
                # (an analysis step must not re-supply the builder config key).
                spec.joint_shear_panel = dict(env)
            spec.tier = tier
            if override:
                if override.get("bond"):
                    spec.bond = str(override["bond"])
                self._apply_joint_bars_override(spec, override.get("bars") or {})
            # Re-validate the bar groups the tier consumes now that the ``bars``
            # override has been applied: an override can zero a count or set a
            # non-finite diameter that passed the inferred-section validation in
            # ``_build_rc_joint_spec``.  A group with bars (``nbars > 0``) must
            # carry a finite, positive diameter; a zero-count group is a
            # distinct state (only the Lowes–Altoontash tier needs every group —
            # the ``joint3d`` peak uses the beam groups only).  The shear-panel
            # tier drops the bar groups, so it is exempt.
            if tier in ("lowes_altoontash", "joint3d"):
                if tier == "lowes_altoontash":
                    groups = (
                        [spec.column] + [b.bottom for b in spec.beams] + [b.top for b in spec.beams]
                    )
                else:
                    groups = [b.bottom for b in spec.beams] + [b.top for b in spec.beams]
                missing = [g.location for g in groups if g.nbars <= 0]
                if tier == "lowes_altoontash" and missing:
                    self._log.warning(
                        "elements",
                        f"  ⚠ RC joint '{nid}': bars override left group(s) "
                        f"{missing} with no bars (nbars<=0) — skipping the "
                        "native joint.",
                    )
                    continue
                bad_dbar = [
                    g.location
                    for g in groups
                    if g.nbars > 0 and not (math.isfinite(g.dbar) and g.dbar > 0.0)
                ]
                if bad_dbar:
                    self._log.warning(
                        "elements",
                        f"  ⚠ RC joint '{nid}': bars override left group(s) "
                        f"{bad_dbar} with a non-finite/non-positive diameter "
                        "(nbars>0) — skipping the joint.",
                    )
                    continue
            if tier == "joint3d":
                # Recompute the peak moment from the final (post-override) bar
                # groups, so a ``bars`` override that changes the bar counts is
                # reflected in ``joint3d_peak_moment``.  With no override the
                # inferred groups are unchanged and the peak is the inferred one.
                spec.joint3d_peak_moment = self._joint3d_peak_moment(
                    spec.width,
                    spec.height,
                    spec.depth,
                    spec.fc,
                    spec.beams,
                    beam_secs,
                    units,
                )
            for beam in spec.beams:
                beam.side = "left" if beam.element_id == left_eid else "right"
            next_node_tag = self._split_rc_joint(
                nid,
                spec,
                bottom_eid,
                top_eid,
                left_eid,
                right_eid,
                nodes,
                elements,
                restraints,
                next_node_tag,
                carried_offsets,
                neg_y_eid,
                pos_y_eid,
            )
            rc_joints[nid] = spec
        return rc_joints

    def _build_rc_joint_spec(
        self,
        nid: str,
        col_eids: list[str],
        beam_eids: list[str],
        beam_secs: list,
        col_secs: list,
        materials: dict,
        units: dict,
    ) -> Optional[BeamColumnJointSpec]:
        """Build one :class:`BeamColumnJointSpec` from the connected sections.

        Returns ``None`` when either column or any beam is not a concrete
        section, or the joint geometry is degenerate (the joint is skipped with
        a warning).  Each beam contributes its *own* bottom/top groups — the
        native element has per-face bar-slip springs, so a left and a right
        beam with different reinforcement each calibrate their own face.

        Both columns are checked (RC eligibility does not depend on input
        order); when the two columns have different sections the **deeper**
        column governs the panel width / depth and the column bar group — an
        explicit, order-independent rule.
        """
        concrete = (ConcreteRectangularSection, ConcreteCircularSection)
        if not all(isinstance(s, concrete) for s in col_secs) or not all(
            isinstance(s, concrete) for s in beam_secs
        ):
            self._log.warning(
                "elements",
                f"  ⚠ RC joint '{nid}': column/beam sections are not concrete "
                "(Concrete Rectangular/Circular) — skipping joint.",
            )
            return None

        # Governing column: the deeper one, so panel dimensions never depend on
        # the order the two columns were listed in.
        col_eid, col_sec = max(
            zip(col_eids, col_secs),
            key=lambda pair: getattr(pair[1], "depth", 0.0) or getattr(pair[1], "diameter", 0.0),
        )

        # Joint extent: width = column in-plane depth (beam axis), height =
        # beam in-plane depth (column axis; deepest beam), depth = column
        # out-of-plane width.
        width = getattr(col_sec, "depth", 0.0) or getattr(col_sec, "diameter", 0.0)
        depth = getattr(col_sec, "bf", 0.0) or getattr(col_sec, "diameter", 0.0)
        height = max((getattr(s, "depth", 0.0) or getattr(s, "diameter", 0.0)) for s in beam_secs)
        if not all(math.isfinite(v) and v > 0.0 for v in (width, height, depth)):
            self._log.warning(
                "elements",
                f"  ⚠ RC joint '{nid}': non-positive/non-finite joint dimensions "
                f"(width={width}, height={height}, depth={depth}) — skipping joint.",
            )
            return None

        fc = self._concrete_fc(col_sec, materials, units)
        col_fy, col_es, col_fu, col_esh = self._rebar_strengths(col_sec, materials, units)
        col_n, col_d = self._section_bar_face(col_sec, "column")
        if col_n <= 0 or col_d <= 0.0:
            self._log.warning(
                "elements",
                f"  ⚠ RC joint '{nid}': column section has no longitudinal rebar "
                "— skipping joint (assign rebar first).",
            )
            return None

        beams = []
        for eid, beam_sec in zip(beam_eids, beam_secs):
            bm_fy, bm_es, bm_fu, bm_esh = self._rebar_strengths(beam_sec, materials, units)
            top_n, top_d = self._section_bar_face(beam_sec, "beamTop")
            bot_n, bot_d = self._section_bar_face(beam_sec, "beamBot")
            if (top_n <= 0 or top_d <= 0.0) and (bot_n <= 0 or bot_d <= 0.0):
                self._log.warning(
                    "elements",
                    f"  ⚠ RC joint '{nid}': beam '{eid}' has no longitudinal "
                    "rebar — skipping joint (assign rebar first).",
                )
                return None
            beams.append(
                BeamJointBars(
                    element_id=eid,
                    side="",  # resolved by the joint split (left/right)
                    bottom=BarSlipGroup(
                        "beamBot", bot_d, bot_n, bm_fy, bm_fu, bm_es, bm_esh, width
                    ),
                    top=BarSlipGroup("beamTop", top_d, top_n, bm_fy, bm_fu, bm_es, bm_esh, width),
                )
            )

        # The ``joint3d_peak_moment`` is recomputed by :meth:`_prepare_rc_joints`
        # *after* any ``bars`` override, so the peak reflects the final bar
        # groups; the placeholder here is overwritten there.
        return BeamColumnJointSpec(
            node_id=nid,
            column_element_id=col_eid,
            fc=fc,
            width=width,
            height=height,
            depth=depth,
            column=BarSlipGroup("column", col_d, col_n, col_fy, col_fu, col_es, col_esh, height),
            beams=beams,
            joint3d_peak_moment=0.0,
            bond=str(self.config.get("joint_bond", "strong")),
        )

    def _rebar_strengths(self, sec, materials: dict, units: dict) -> tuple:
        """Resolve ``(fy, es, fu, esh)`` for a section's rebar (model units).

        Mirrors the fiber-section resolution (``_fiber_role_materials.py``):
        config override (SI Pa, scaled once) → the section's ``rebar_material``
        (model units) → framework defaults (SI Pa, scaled).  ``fu`` falls back
        to ``rebar_fu_factor`` × ``fy``; the hardening ratio ``esh/Es`` is the
        material's ``hardening_ratio`` when set, else ``rebar_esh_ratio``.
        """
        ssf = stress_scale_factor(units)
        fy = self.config.get("rebar_Fy_override")
        es = self.config.get("rebar_Es_override")
        if fy is not None:
            fy = fy * ssf
        if es is not None:
            es = es * ssf
        mat = materials.get(getattr(sec, "rebar_material", "")) or None
        if (fy is None or es is None) and mat is not None:
            rm_fy = getattr(mat, "Fy", 0.0) or 0.0
            rm_es = getattr(mat, "E_mod", 0.0) or 0.0
            if fy is None and rm_fy > 0.0:
                fy = rm_fy
            if es is None and rm_es > 0.0:
                es = rm_es
        if not fy:
            fy = DEFAULT_FY_REBAR_PA * ssf
        if not es:
            es = DEFAULT_E_S_PA * ssf
        fu = getattr(mat, "Fu", 0.0) if mat is not None else 0.0
        if not fu or fu <= 0.0:
            fu = float(self.config.get("rebar_fu_factor", 1.5)) * fy
        esh_ratio = self.config.get("rebar_esh_ratio", 0.002)
        if mat is not None and mat.hardening_ratio is not None:
            esh_ratio = mat.hardening_ratio
        esh = float(esh_ratio) * es
        return fy, es, fu, esh

    def _concrete_fc(self, sec, materials: dict, units: dict) -> float:
        """Return a section's concrete strength (model stress units)."""
        mat = materials.get(getattr(sec, "material", ""))
        fc = getattr(mat, "Fc", 0.0) if mat is not None else 0.0
        if not fc or fc <= 0.0:
            fc = DEFAULT_FC_PA * stress_scale_factor(units)
        return fc

    def _joint3d_peak_moment(
        self,
        width: float,
        height: float,
        depth: float,
        fc_model: float,
        beams: list[BeamJointBars],
        beam_secs: list,
        units: dict,
    ) -> float:
        """Kim–LaFave–Song peak shear-equivalent moment for the ``Joint3D`` springs.

        ``BI = (ρ_b · f_yb) / f′c`` per beam, with ``ρ_b`` the beam's total
        longitudinal bar area over its gross section (``bf × depth``); the
        joint's ``BI`` is the largest across the framing beams (conservative).
        The peak moment is ``τ_max · V_joint``
        (``capacity/kim_lafave_song.py``) with ``V_joint = width·height·depth``,
        returned in model moment units.  ``0.0`` when the beams carry no usable
        reinforcement.
        """
        import math

        bis: list[float] = []
        for beam, sec in zip(beams, beam_secs):
            a_s = (
                beam.bottom.nbars * math.pi / 4.0 * beam.bottom.dbar**2
                + beam.top.nbars * math.pi / 4.0 * beam.top.dbar**2
            )
            if isinstance(sec, ConcreteCircularSection):
                a_g = math.pi / 4.0 * (getattr(sec, "diameter", 0.0) or 0.0) ** 2
            else:
                b = getattr(sec, "bf", 0.0) or 0.0
                d = getattr(sec, "depth", 0.0) or 0.0
                a_g = b * d
            fy = beam.bottom.fy or beam.top.fy
            if a_s <= 0.0 or a_g <= 0.0 or fc_model <= 0.0 or fy <= 0.0:
                continue
            bis.append((a_s / a_g) * (fy / fc_model))
        if not bis:
            return 0.0
        bi = max(bis)
        tau_max_si = joint_shear_stress_pa(fc_model * stress_to_si_factor(units), bi, "interior")
        tau_max_model = tau_max_si * stress_scale_factor(units)
        return joint_shear_equivalent_moment(tau_max_model, width * height * depth)

    @staticmethod
    def _section_bar_face(sec, location: str) -> tuple:
        """Return ``(nbars, dbar)`` for one bar face of an RC section.

        Rectangular sections carry ``top_bars``/``bot_bars`` and
        ``top_bar_dia``/``bot_bar_dia``; circular sections carry a single
        ``bar_count``/``bar_dia`` split evenly between the two faces.  The
        column group takes the larger rectangular face (the extreme tension /
        compression face of the bars passing through the joint).
        """
        if isinstance(sec, ConcreteCircularSection):
            n = max(0, int(sec.bar_count or 0))
            n = (n + 1) // 2 if location in ("beamTop", "column") else n // 2
            return n, sec.bar_dia or 0.0
        if location == "beamTop":
            return sec.top_bars or 0, sec.top_bar_dia or 0.0
        if location == "beamBot":
            return sec.bot_bars or 0, sec.bot_bar_dia or 0.0
        # column: one extreme face — take *both* the bar count and diameter
        # from the same (larger) face, so a mismatched section never pairs a
        # top-face count with a bottom-face diameter.
        if (sec.top_bars or 0) >= (sec.bot_bars or 0):
            return sec.top_bars or 0, sec.top_bar_dia or 0.0
        return sec.bot_bars or 0, sec.bot_bar_dia or 0.0

    def _resolve_rc_joint_members(
        self,
        nid: str,
        col_eids: list[str],
        beam_eids: list[str],
        nodes: dict[str, Node],
        elements: dict[str, FrameElement],
    ) -> Optional[tuple]:
        """Resolve the members of an interior (cruciform) RC joint.

        Columns are ordered by the z of their far endpoint (bottom → top) and
        the in-plane beams by their x (left → right) — the planar X-Z frame
        convention.  The two out-of-plane (±Y) transverse beams of the six-face
        ``joint3d`` specimens (C1/C-EC8) are resolved as well: a joint may carry
        zero or two of them.  An arbitrary-3D orientation (beams at an angle to
        the global axes) is a documented first-cut limitation.

        Returns ``(bottom_eid, top_eid, left_eid, right_eid, neg_y_eid,
        pos_y_eid)`` — the last two are ``""`` for a planar joint — or ``None``
        when the joint is not a two-column / two-in-plane-beam interior joint
        (or carries an asymmetric transverse-beam layout).
        """
        if len(col_eids) != 2:
            return None

        def far_coord(eid, axis):
            elem = elements[eid]
            other = elem.node_j if elem.node_i == nid else elem.node_i
            return (nodes[other].x, nodes[other].y, nodes[other].z)[axis]

        cols = sorted(col_eids, key=lambda e: far_coord(e, 2))  # z

        # Split the beams into the in-plane (±X) flexural members and the
        # out-of-plane (±Y) transverse members.  The former drive the joint
        # shear; only the six-face ``joint3d`` tier connects the latter.
        jx, jy, jz = nodes[nid].x, nodes[nid].y, nodes[nid].z
        in_plane: list[str] = []
        transverse: list[str] = []
        for eid in beam_eids:
            dx = far_coord(eid, 0) - jx
            dy = far_coord(eid, 1) - jy
            (in_plane if abs(dx) >= abs(dy) else transverse).append(eid)
        if len(in_plane) != 2:
            return None
        if transverse and len(transverse) != 2:
            return None

        beams = sorted(in_plane, key=lambda e: far_coord(e, 0))  # x
        # Reject same-side members: a valid interior cruciform has the two
        # columns on opposite sides of the joint (z) and the two in-plane beams
        # on opposite sides (x).  Without this, two columns both below the
        # joint (or two beams both on one side) would sort into a bogus
        # bottom/top or left/right pairing.
        if not (far_coord(cols[0], 2) < jz < far_coord(cols[1], 2)):
            return None
        if not (far_coord(beams[0], 0) < jx < far_coord(beams[1], 0)):
            return None

        neg_y_eid = pos_y_eid = ""
        if transverse:
            tbeams = sorted(transverse, key=lambda e: far_coord(e, 1))  # y
            if not (far_coord(tbeams[0], 1) < jy < far_coord(tbeams[1], 1)):
                return None
            neg_y_eid, pos_y_eid = tbeams[0], tbeams[1]

        return cols[0], cols[1], beams[0], beams[1], neg_y_eid, pos_y_eid

    def _split_rc_joint(
        self,
        nid: str,
        spec: BeamColumnJointSpec,
        bottom_eid: str,
        top_eid: str,
        left_eid: str,
        right_eid: str,
        nodes: dict[str, Node],
        elements: dict[str, FrameElement],
        restraints: dict[str, Restraint],
        next_node_tag: int,
        carried_offsets: dict[str, FrameEndOffset],
        neg_y_eid: str = "",
        pos_y_eid: str = "",
    ) -> int:
        """Create the panel-face nodes and re-point the members onto them.

        Each face node sits half a panel dimension from the joint centre along
        its member's axis, so the native ``beamColumnJoint`` element (which the
        builder emits from the four faces) spans exactly the panel.  For the
        bidirectional ``Joint3D`` tier the two ±Y (out-of-plane) faces are
        created as well — empty for a planar joint, or carrying the transverse
        beams (``neg_y_eid`` / ``pos_y_eid``) for a six-face specimen.  Each
        face node inherits the joint node's restraint (a planar model's
        out-of-plane fixity, for instance) so the split never leaves the face
        nodes un-restrained and the stiffness matrix singular.  Returns the
        next free node tag.
        """
        joint = nodes[nid]
        half_h = spec.height / 2.0
        half_w = spec.width / 2.0
        half_d = spec.depth / 2.0 if spec.tier == "joint3d" else 0.0

        # Validate each member's remaining clear span before committing the
        # rewires.  The trim is half the panel dimension along the member's
        # axis; if it equals or exceeds the member's current length the
        # re-pointed member collapses to zero length.  When the far endpoint
        # was already re-pointed by an earlier joint split its current
        # coordinates already carry that trim, so both end trims are checked
        # together; a single-end trim leaves the (positive) remaining span
        # intact.  The two ±Y transverse-beam faces are validated too (empty
        # faces are skipped), so a generated face can never coincide with a
        # transverse beam's far end.
        for _eid, _half in (
            (bottom_eid, half_h),
            (top_eid, half_h),
            (left_eid, half_w),
            (right_eid, half_w),
            (neg_y_eid, half_d),
            (pos_y_eid, half_d),
        ):
            if not _eid:
                continue
            _elem = elements[_eid]
            _other = _elem.node_j if _elem.node_i == nid else _elem.node_i
            _o = nodes[_other]
            _clear = (
                math.sqrt((_o.x - joint.x) ** 2 + (_o.y - joint.y) ** 2 + (_o.z - joint.z) ** 2)
                - _half
            )
            if _clear <= 0.0:
                raise ValueError(
                    f"RC joint '{nid}': member '{_eid}' has no clear span after "
                    "the joint-face split (the end trim leaves zero length)."
                )

        def unit(eid: str) -> tuple[float, float, float]:
            elem = elements[eid]
            other = elem.node_j if elem.node_i == nid else elem.node_i
            o = nodes[other]
            dx, dy, dz = o.x - joint.x, o.y - joint.y, o.z - joint.z
            norm = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
            return dx / norm, dy / norm, dz / norm

        def add_face(suffix: str, eid: str, half: float) -> str:
            nonlocal next_node_tag
            ux, uy, uz = unit(eid)
            node_id = self._next_rc_face_node_id(nid, suffix, nodes)
            nodes[node_id] = Node(
                node_id=node_id,
                node_tag=next_node_tag,
                x=joint.x + ux * half,
                y=joint.y + uy * half,
                z=joint.z + uz * half,
            )
            joint_restraint = restraints.get(nid)
            if joint_restraint is not None:
                restraints[node_id] = Restraint(dofs=list(joint_restraint.dofs))
            # Fold the member's carried longitudinal end offset into the panel
            # extent: the face already sits half a panel from the centre, so
            # reduce the carried offset by that half (never below zero) so the
            # panel and the rigid zone each apply once, not twice (P65).  The
            # far end's offset and the transverse (off_y/off_z) offsets are
            # left untouched.  No-op for the "beam"/"mpc" offset methods (their
            # offsets are already baked into the topology).
            off = carried_offsets.get(eid)
            if off is not None:
                elem = elements[eid]
                if elem.node_i == nid:
                    off = replace(off, end_i=max(off.end_i - half, 0.0))
                else:
                    off = replace(off, end_j=max(off.end_j - half, 0.0))
                carried_offsets[eid] = off
            next_node_tag += 1
            return node_id

        bottom_node = add_face("jbc", bottom_eid, half_h)
        top_node = add_face("jtc", top_eid, half_h)
        left_node = add_face("jlb", left_eid, half_w)
        right_node = add_face("jrb", right_eid, half_w)

        # The bidirectional ``Joint3D`` element needs the two ±Y (out-of-plane)
        # faces too; they are empty (no transverse member) but inherit the
        # joint's out-of-plane restraint so the split stays non-singular.
        neg_y_node = ""
        pos_y_node = ""
        if spec.tier == "joint3d":
            for suffix, dy in (("jny", -half_d), ("jpy", half_d)):
                node_id = self._next_rc_face_node_id(nid, suffix, nodes)
                nodes[node_id] = Node(
                    node_id=node_id,
                    node_tag=next_node_tag,
                    x=joint.x,
                    y=joint.y + dy,
                    z=joint.z,
                )
                joint_restraint = restraints.get(nid)
                if joint_restraint is not None:
                    restraints[node_id] = Restraint(dofs=list(joint_restraint.dofs))
                if suffix == "jny":
                    neg_y_node = node_id
                else:
                    pos_y_node = node_id
                next_node_tag += 1

            # Fold each occupied (±Y) transverse member's carried longitudinal
            # end offset into the panel extent, exactly as ``add_face`` does for
            # the four in-plane faces (P65): the ±Y face sits half the panel
            # depth from the centre, so the carried offset is reduced by that
            # half (never below zero).  The far end and the transverse
            # (off_y/off_z) offsets are left untouched.
            for _eid in (neg_y_eid, pos_y_eid):
                if not _eid:
                    continue
                _off = carried_offsets.get(_eid)
                if _off is None:
                    continue
                _elem = elements[_eid]
                if _elem.node_i == nid:
                    carried_offsets[_eid] = replace(_off, end_i=max(_off.end_i - half_d, 0.0))
                else:
                    carried_offsets[_eid] = replace(_off, end_j=max(_off.end_j - half_d, 0.0))

        def repoint(eid: str, node_id: str) -> None:
            elem = elements[eid]
            new_i = node_id if elem.node_i == nid else elem.node_i
            new_j = node_id if elem.node_j == nid else elem.node_j
            if new_i != elem.node_i or new_j != elem.node_j:
                elements[eid] = replace(elem, node_i=new_i, node_j=new_j)

        repoint(bottom_eid, bottom_node)
        repoint(top_eid, top_node)
        repoint(left_eid, left_node)
        repoint(right_eid, right_node)
        if neg_y_eid and neg_y_node:
            repoint(neg_y_eid, neg_y_node)
        if pos_y_eid and pos_y_node:
            repoint(pos_y_eid, pos_y_node)

        spec.bottom_column_node = bottom_node
        spec.top_column_node = top_node
        spec.left_beam_node = left_node
        spec.right_beam_node = right_node
        spec.neg_y_face_node = neg_y_node
        spec.pos_y_face_node = pos_y_node
        spec.centre = (joint.x, joint.y, joint.z)
        return next_node_tag

    @staticmethod
    def _next_rc_face_node_id(joint_node_id: str, suffix: str, nodes: dict[str, Node]) -> str:
        """Return a non-clobbering face-node ID ``{joint}_{suffix}``."""
        base = f"{joint_node_id}_{suffix}"
        if base not in nodes:
            return base
        ordinal = 1
        while f"{joint_node_id}_{suffix}_{ordinal}" in nodes:
            ordinal += 1
        return f"{joint_node_id}_{suffix}_{ordinal}"

    def _classify_element_type(
        self, elem, is_area: bool = False, nodes: Optional[dict[str, Node]] = None
    ) -> str:
        """Classify a frame or area element into a structural type.

        This is the **geometry signal** for element classification.  The
        companion **section-type signal** is
        ``Selection.from_brace_sections()``.  Both are documented in
        ``docs/element_classification.md``.

        Classification is **always-on**: it runs for every non-inactive
        element at preprocess time (not only when ``stiffness_factors`` is
        configured) and the result is stored on the ``MeshModel`` as
        ``frame_element_types`` / ``area_element_types``.

        The thresholds are configurable via the flat ``config`` dict
        (defaults below preserve the historical behaviour):

        * ``column_vertical_ratio`` (default ``4.0``) — column iff the
          vertical span ``dz`` exceeds ``ratio`` times the horizontal span
          ``dh``.  Equivalent to ``atan(1/4) ≈ 14°`` from vertical.
        * ``classification_span_floor`` (default ``0.01``) — length-unit
          floor applied to ``dh`` in the column rule and to both spans in
          the brace rule (guards zero-length spans).
        * ``slab_z_tolerance`` (default ``0.02``) — area horizontality
          tolerance for the slab-vs-wall decision.

        Classification rules
        --------------------
        **Area elements:**
          ``'slab'`` if all corner Z-coordinates are within
          ``slab_z_tolerance`` length units of each other (horizontal);
          ``'wall'`` otherwise.

        **Frame elements (geometry-based):**
          * ``'column'`` if the vertical span (dz) exceeds
            ``column_vertical_ratio`` times the horizontal span
            (√(dx² + dy²)).  Near-vertical.
          * ``'brace'`` if BOTH horizontal span and vertical span exceed
            ``classification_span_floor`` length units (diagonal).
          * ``'beam'`` otherwise (horizontal or near-horizontal).

        The geometry-only ``'brace'`` label is a **hint** — the final
        brace decision for pushover also requires the section to be a
        recognised brace shape (Pipe, Angle, etc.).  This two-signal
        approach avoids false positives (e.g. a horizontal pipe handrail
        classified as a brace).  The explicit, overridable **design role**
        that ultimately drives modelling is Phase 2 (see
        ``docs/element_classification.md``).

        Args:
            elem: A ``FrameElement`` or ``AreaElement``.
            is_area: ``True`` for area elements, ``False`` for frames.
            nodes: Node dict (required for frame elements to resolve
                element node IDs to coordinates).

        Returns:
            One of ``'beam'``, ``'column'``, ``'brace'``, ``'slab'``,
            ``'wall'``, or ``'unknown'``.
        """
        if nodes is None:
            nodes = {}

        column_ratio = float(self.config.get("column_vertical_ratio", 4.0))
        span_floor = float(self.config.get("classification_span_floor", 0.01))
        slab_tol = float(self.config.get("slab_z_tolerance", 0.02))

        if is_area:
            zs = []
            for nid in elem.node_ids:
                nd = nodes.get(nid)
                if nd is None:
                    return "unknown"
                zs.append(nd.z)
            return "slab" if max(zs) - min(zs) < slab_tol else "wall"

        ni = nodes.get(elem.node_i)
        nj = nodes.get(elem.node_j)
        if ni is None or nj is None:
            return "unknown"

        dz = abs(ni.z - nj.z)
        dx = abs(ni.x - nj.x)
        dy = abs(ni.y - nj.y)
        dh = (dx**2 + dy**2) ** 0.5

        if dz > column_ratio * max(dh, span_floor):
            return "column"
        if dh > span_floor and dz > span_floor:
            return "brace"
        return "beam"

    def _convert_area_loads(
        self, md, selection, frame_elements, only_to_frame: bool = False
    ) -> list:
        """Convert area uniform loads to frame edge loads.

        When ``selection`` is provided, only areas matching the selection
        (loads-only panels) are converted.  When ``only_to_frame`` is set,
        only explicit SAP ``UNIFORM TO FRAME`` loads are converted — the
        plain ``AREA LOADS - UNIFORM`` loads are carried by shell elements.
        Otherwise all area uniform loads are converted (no shell mode: the
        panels are loads-only and their loads reach the frames via the
        edges).  Offset-area corners are reverse-mapped back to their source
        joints before edge matching, so a ``to_frame`` pressure on an offset
        area still lands on the perimeter frames at the joints (not on the
        offset nodes).
        """
        sel_area_ids: set[str] = set()
        if selection is not None:
            sel_area_ids = set(selection.get_area_ids(md))

        area_loads = getattr(md, "area_uniform_loads", [])
        if selection is not None:
            area_loads = [ld for ld in area_loads if ld.area_id in sel_area_ids]
        elif only_to_frame:
            area_loads = [ld for ld in area_loads if getattr(ld, "to_frame", False)]
        if not area_loads:
            return []

        # When selection is provided, only include matching areas;
        # otherwise include all area elements referenced by the loads.
        load_area_ids = {ld.area_id for ld in area_loads}
        if selection is not None:
            area_filter = {aid: ae for aid, ae in md.area_elements.items() if aid in sel_area_ids}
        else:
            area_filter = {aid: ae for aid, ae in md.area_elements.items() if aid in load_area_ids}

        # Reverse-map area-offset corners back to their source joints so the
        # perimeter-edge matching finds the frames at the joints — the area's
        # corner node_ids were rewired to offset nodes by _apply_area_offsets,
        # but a ``to_frame`` pressure transfers to the perimeter frames at the
        # original joints.
        off_to_joint = getattr(self, "_area_offset_node_to_joint", None)
        if off_to_joint:
            area_filter = {
                aid: replace(ae, node_ids=[off_to_joint.get(nid, nid) for nid in ae.node_ids])
                for aid, ae in area_filter.items()
            }

        return convert_area_loads_to_edge_loads(
            md.nodes,
            area_filter,
            frame_elements,
            area_loads,
        )

    def _apply_area_offsets(
        self, md, offset_rigid_links, load_shell_selection=None, max_frame_tag=0
    ):
        """Resolve ``AREA OVERWRITES - JOINT OFFSETS`` into offset nodes + rigid links.

        For each active, non-null, non-opening area carrying joint offsets,
        create offset corner nodes at ``joint + offset·local3`` — each corner
        offset by its own ``Offset1..Offset4`` value (the common case is a
        uniform offset, all four equal), deduplicated by (source joint, offset
        coordinate) so co-planar same-offset neighbours sharing a joint reuse
        the same offset node while distinct joints at the same coordinate stay
        separate — rewire the area's corner ``node_ids`` to them, and record
        one rigid link per corner (``joint →
        offset node``, deduplicated by node pair).  A zero offset keeps the
        original joint (no offset node or rigid link).  The links are appended
        to *offset_rigid_links* and emitted by the builder's existing
        offset-link loop (stiff ``elasticBeamColumn`` by default; ``rigidLink``
        MPC under ``rigid_offset_method="mpc"``).  The link order is always
        ``(joint, offset node)``, which the builder's MPC branch reads as
        ``(master, slave)``.

        Pure data operation — no OpenSees calls.  Copy-on-write: areas are
        replaced, never mutated in place.  Runs before area splitting/meshing
        so both operate on the true offset surface.

        Args:
            md: The working model — ``area_elements`` / ``nodes`` are updated.
            offset_rigid_links: The running ``(link_id, node_i, node_j, tag)``
                list, appended to in place.
            load_shell_selection: Optional :class:`Selection` whose areas are
                loads-only (no shell, hence no offset).
            max_frame_tag: Highest active frame element tag.  The offset-link
                tags are element tags (shared node/element namespace), so they
                must clear every frame tag, not just the existing link tags.

        Returns:
            ``{area_id: AreaOffset}`` presentation metadata for the offset areas.
        """
        loads_only = (
            set(load_shell_selection.get_area_ids(md))
            if load_shell_selection is not None
            else set()
        )

        # Dedicated offset-node registry: dedups the *offset* nodes among
        # themselves (co-planar same-offset neighbours share an edge) without
        # reusing an arbitrary pre-existing node at the same coordinate.
        coord_to_off: dict[tuple, str] = {}
        # Reverse map offset node → source joint, so ``_convert_area_loads``
        # can match an offset area's perimeter back to the frames at the joints.
        self._area_offset_node_to_joint: dict[str, str] = {}
        seen_links: set[tuple[str, str]] = {(li, lj) for (_lid, li, lj, _tag) in offset_rigid_links}
        max_ntag = max((nd.node_tag for nd in md.nodes.values()), default=0)
        next_ntag = max_ntag + 1
        max_ltag = max((r[3] for r in offset_rigid_links), default=0)
        # The link tags are element tags (shared node/element namespace), so
        # they must clear every active frame element tag, not just the tags of
        # previously-allocated offset links.  Shell element tags are allocated
        # later by the builder's ``_create_shell_elements``, which clears these
        # link tags in turn — so no shell element ever collides with an offset
        # link.
        next_ltag = max(max_ltag, max_frame_tag) + 1

        area_offsets: dict[str, AreaOffset] = {}
        for aid, area in list(md.area_elements.items()):
            if getattr(area, "inactive", False):
                continue
            if getattr(area, "null", False) or getattr(area, "opening", False):
                continue
            if aid in loads_only:
                continue
            vectors = area_offset_vectors(area, md.nodes)
            if not vectors:
                continue
            if all(all(abs(v) < 1e-12 for v in vec) for vec in vectors):
                continue  # zero offset — nothing to do
            mags = {tuple(round(v, 6) for v in vec) for vec in vectors}
            if len(mags) > 1:
                warnings.warn(
                    f"Area {aid}: non-uniform joint offsets {area.joint_offsets} — "
                    "each corner is offset by its own per-corner offset along the "
                    "face normal; the ``OffsetOver`` distinction is not modelled.",
                    NotImplementedWarning,
                    stacklevel=2,
                )
            new_corners: list[str] = []
            for k, nid in enumerate(area.node_ids):
                nd = md.nodes.get(nid)
                if nd is None:
                    new_corners.append(nid)
                    continue
                vec = vectors[k]
                if all(abs(v) < 1e-12 for v in vec):
                    # Zero offset — this corner stays on the joint, so no offset
                    # node or zero-length rigid link is needed.
                    new_corners.append(nid)
                    continue
                key = (
                    nid,
                    round(nd.x + vec[0], 6),
                    round(nd.y + vec[1], 6),
                    round(nd.z + vec[2], 6),
                )
                off_id = coord_to_off.get(key)
                if off_id is None:
                    base = f"{nid}_off"
                    off_id = base
                    n = 1
                    while off_id in md.nodes:
                        off_id = f"{base}_{n}"
                        n += 1
                    md.nodes[off_id] = Node(
                        node_id=off_id,
                        node_tag=next_ntag,
                        x=float(nd.x + vec[0]),
                        y=float(nd.y + vec[1]),
                        z=float(nd.z + vec[2]),
                    )
                    next_ntag += 1
                    coord_to_off[key] = off_id
                self._area_offset_node_to_joint[off_id] = nid
                new_corners.append(off_id)
                pair = (nid, off_id)
                if pair not in seen_links:
                    offset_rigid_links.append((f"{aid}_off_{k}", nid, off_id, next_ltag))
                    seen_links.add(pair)
                    next_ltag += 1
            md.area_elements[aid] = replace(area, node_ids=new_corners)
            area_offsets[aid] = AreaOffset(
                offset_over=getattr(area, "offset_over", ""),
                vectors=[list(map(float, v)) for v in vectors],
            )
        return area_offsets

    def _mesh_areas(self, md, selection=None, frame_elements=None, frame_assignments=None):
        """Subdivide area elements for shell creation.

        Handles three meshing paths:

        * **SAFE** — when ``md.floor_mesh_options`` is present, the floor
          areas are meshed with gmsh
          (:func:`~fea_toolkit.mesh.floors.mesh_floors`).
        * **SAP2000 ``mesh_method="structured"``** (default) — areas are
          subdivided per AREA MESH ASSIGNMENTS (``md.area_mesh``) via
          :func:`~fea_toolkit.model.geometry_mesh.mesh_area_elements`.
        * **SAP2000 ``mesh_method="gmsh"``** — areas are remeshed via
          :func:`~fea_toolkit.mesh.remesh.remesh_areas`, embedding frame
          edges on area boundaries (*frame_elements*) as line constraints
          and restrained nodes as support points.

        Also handles wall-slab intersection detection and optional
        splitting (mirrors the legacy builder's behaviour).
        """
        # ── Wall-slab intersection detection ─────────────────────
        if self.config.get("detect_wall_slab_intersections", True):
            ws_findings = find_wall_nodes_inside_slabs(
                md.area_elements,
                md.area_assignments,
                md.nodes,
            )
            if ws_findings:
                print_wall_inside_slab_report(ws_findings)

                # Optional auto-split
                if self.config.get("split_slabs_at_walls", False):
                    max_tag = max(
                        (ae.area_tag for ae in md.area_elements.values()),
                        default=0,
                    )
                    max_ntag = max(
                        (nd.node_tag for nd in md.nodes.values()),
                        default=0,
                    )
                    next_tag = max(max_tag, max_ntag) + 1
                    areas_ws, assign_ws, nodes_ws, _ = split_slabs_at_wall_intersections(
                        md.area_elements,
                        md.area_assignments,
                        md.nodes,
                        next_tag=next_tag,
                        groups=getattr(md, "groups", None),
                    )
                    md.area_elements = areas_ws
                    md.area_assignments = assign_ws
                    md.nodes = nodes_ws
                    self._log.info(
                        "preprocessor", f"Split at {len(ws_findings)} wall intersection(s)"
                    )

        # ── SAFE floor meshing (gmsh) ────────────────────────────
        # SAFE carries a global automatic-mesh intent (floor_mesh_options)
        # rather than SAP2000's per-area AREA MESH ASSIGNMENTS; its n-gon floor
        # objects must be meshed before any shell can be built.
        floor_opts = getattr(md, "floor_mesh_options", {}) or {}
        if floor_opts:
            self._mesh_floors(md, selection=selection)
            md.floor_mesh_options = {}
            return

        # ── Area meshing ─────────────────────────────────────────
        area_mesh = getattr(md, "area_mesh", {})
        if not area_mesh:
            return

        # Exclude loads-only areas, opening (void) areas and null (geometric) areas.
        excluded_ids = {
            aid
            for aid, a in md.area_elements.items()
            if getattr(a, "opening", False) or getattr(a, "null", False)
        }
        if selection is not None:
            loads_only = set(selection.get_area_ids(md)) | excluded_ids
            mesh_filtered = {aid: m for aid, m in area_mesh.items() if aid not in loads_only}
        else:
            mesh_filtered = {aid: m for aid, m in area_mesh.items() if aid not in excluded_ids}

        if not mesh_filtered:
            return

        max_elem_tag = max((ae.area_tag for ae in md.area_elements.values()), default=0)
        max_node_tag = max((nd.node_tag for nd in md.nodes.values()), default=0)
        next_tag = max(max_elem_tag, max_node_tag) + 1

        mesh_method = self.config.get("mesh_method", "structured")
        if mesh_method == "gmsh":
            from ..mesh.remesh import constrain_line, remesh_areas

            # Frame edges lying on an area boundary are preserved as embedded
            # line constraints (after ``split_areas_at_frame_edges`` a boundary
            # frame edge's endpoints are area corner nodes).
            line_constraints: dict[str, list[tuple[str, str, str]]] = {}
            if frame_elements:
                node_areas: dict[str, set[str]] = {}
                for aid, a in md.area_elements.items():
                    if (
                        getattr(a, "inactive", False)
                        or getattr(a, "opening", False)
                        or getattr(a, "null", False)
                    ):
                        continue
                    for nid in a.node_ids:
                        node_areas.setdefault(nid, set()).add(aid)
                for fid, fe in frame_elements.items():
                    if getattr(fe, "inactive", False):
                        continue
                    if frame_assignments is not None and not frame_assignments.get(fid):
                        continue  # unassigned (construction) frames carry no constraint
                    common = node_areas.get(fe.node_i, set()) & node_areas.get(fe.node_j, set())
                    for aid in common:
                        constrain_line(aid, fid, fe.node_i, fe.node_j, md.nodes, line_constraints)

            areas, assignments, nodes, _ = remesh_areas(
                md.area_elements,
                md.area_assignments,
                md.nodes,
                mesh_filtered,
                line_constraints=line_constraints or None,
                groups=getattr(md, "groups", None),
                restraints=getattr(md, "restraints", None),
                next_tag=next_tag,
            )
        elif mesh_method == "structured":
            areas, assignments, nodes, _ = mesh_area_elements(
                md.area_elements,
                md.area_assignments,
                md.nodes,
                mesh_filtered,
                next_tag=next_tag,
                groups=getattr(md, "groups", None),
                restraints=getattr(md, "restraints", None),
            )
        else:
            raise ValueError(f"Unknown mesh_method '{mesh_method}'. Choose 'structured' or 'gmsh'.")
        md.area_elements = areas
        md.area_assignments = assignments
        md.nodes = nodes
        # Clear so builder's _mesh_areas doesn't re-mesh
        md.area_mesh = {}

    def _mesh_floors(self, md, selection=None):
        """Mesh SAFE floor areas into shells via gmsh (``floor_mesh_options``)."""
        from ..mesh.floors import mesh_floors

        max_elem_tag = max((ae.area_tag for ae in md.area_elements.values()), default=0)
        max_node_tag = max((nd.node_tag for nd in md.nodes.values()), default=0)
        next_tag = max(max_elem_tag, max_node_tag) + 1

        # Loads-only areas (from the shell selection) are never floor-meshed
        # into shells — pass them through as an explicit exclusion rather than
        # disguising them with a fabricated area role.
        loads_only = set(selection.get_area_ids(md)) if selection is not None else set()

        areas, assignments, nodes, _, skipped = mesh_floors(
            md.area_elements,
            md.area_assignments,
            md.nodes,
            floor_mesh_options=md.floor_mesh_options,
            area_roles=getattr(md, "area_roles", None),
            frame_elements=getattr(md, "frame_elements", None),
            frame_assignments=getattr(md, "frame_assignments", None),
            restraints=getattr(md, "restraints", None),
            sections=getattr(md, "sections", None),
            excluded_area_ids=loads_only,
            next_tag=next_tag,
            verbose=self.config.get("verbose", False),
        )
        md.area_elements = areas
        md.area_assignments = assignments
        md.nodes = nodes
        if skipped:
            self._log.warning(
                "preprocessor",
                f"Floor meshing skipped {len(skipped)} non-horizontal area(s): {skipped}",
            )

        # SAFE beams were embedded as mesh constraint lines — mark them
        # AtJoints so the frame-splitting pass connects them to every shell
        # node along their length.  Each frame's ``frame_auto_mesh`` entry is
        # *replaced* (not mutated) so a per-frame dict shared with the caller's
        # ``SAPModelData`` is never written through.
        for fid in getattr(md, "frame_assignments", {}) or {}:
            md.frame_auto_mesh[fid] = {**md.frame_auto_mesh.get(fid, {}), "AtJoints": True}

    def _resolve_springs(
        self, md: SAPModelData, frame_elements: dict[str, "FrameElement"]
    ) -> list[NodalSpring]:
        """Collapse SAFE point/line/area springs into node-level supports.

        Point springs map 1:1 onto their assigned node.  Line springs are
        distributed to the endpoints of every active frame leaf assigned the
        spring (vertical → UZ, rotational → torsion about the line axis) per
        tributary half-length.  Area springs are distributed evenly over the
        corners of the area per tributary area (U1/U2/U3 → DOF 1/2/3); a spring
        on a meshed (inactive) parent is distributed over the active slab
        sub-elements under its footprint instead of being dropped.

        Stiffnesses targeting the same node accumulate, and a DOF is marked
        ``compression_only`` when any contributing SAFE spring is flagged
        "Compression Only" for that direction.  Returns a ``NodalSpring`` per
        resolved node, sorted by node id for deterministic output.
        """
        from collections import defaultdict

        from ..model.tree_utils import get_root_parent

        acc: dict[str, list[float]] = defaultdict(lambda: [0.0] * 6)
        comp_only: dict[str, set[int]] = defaultdict(set)
        nodes = md.nodes

        def _add(node_id: str, dof: int, k: float, compression: bool) -> None:
            if k is None or k == 0.0 or node_id not in nodes:
                return
            acc[node_id][dof - 1] += k
            if compression:
                comp_only[node_id].add(dof)

        # ── Point springs ──────────────────────────────────────────
        for pid, name in getattr(md, "point_spring_assignments", {}).items():
            sp = getattr(md, "point_springs", {}).get(name)
            if sp is None:
                continue
            # SAFE "Compression Only" applies to the vertical (UZ) bearing
            # direction; horizontal and rotational DOFs stay linear.
            compression = "compression" in sp.nonlinear_option.lower()
            for label, k in sp.stiffness.items():
                dof = _POINT_SPRING_DOF.get(label.upper())
                if dof is not None:
                    _add(pid, dof, k, compression and dof == 3)

        # ── Line springs ───────────────────────────────────────────
        for lid, name in getattr(md, "line_spring_assignments", {}).items():
            sp = getattr(md, "line_springs", {}).get(name)
            if sp is None:
                continue
            compression = "compression" in sp.nonlinear_option.lower()
            for eid, elem in frame_elements.items():
                if getattr(elem, "inactive", False):
                    continue
                # Resolve the original ancestor ID rather than relying on a
                # ``-`` suffix convention, so a child named by an earlier pass
                # (e.g. span-load subdivision's ``{eid}_span_0``) still keeps
                # its parent's line-spring assignment.
                if get_root_parent(eid, frame_elements) != lid:
                    continue
                a, b = nodes.get(elem.node_i), nodes.get(elem.node_j)
                if a is None or b is None:
                    continue
                length = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
                half = length / 2.0
                if sp.vertical_stiffness:
                    k = sp.vertical_stiffness * half
                    _add(elem.node_i, 3, k, compression)
                    _add(elem.node_j, 3, k, compression)
                if sp.rotational_stiffness:
                    k = sp.rotational_stiffness * half
                    dof = _line_rot_dof(a, b)
                    _add(elem.node_i, dof, k, False)
                    _add(elem.node_j, dof, k, False)

        # ── Area springs ───────────────────────────────────────────
        for aid, name in getattr(md, "area_spring_assignments", {}).items():
            sp = getattr(md, "area_springs", {}).get(name)
            if sp is None:
                continue
            area = md.area_elements.get(aid)
            if area is None:
                continue
            # A spring assigned to a meshed (inactive) parent must reach the
            # active slab pieces that tiled its footprint, not vanish with the
            # parent.  Resolve those pieces with the same centroid test as
            # ``transfer_null_area_loads`` (``_slab_sub_elements_under``).
            if getattr(area, "inactive", False):
                slabs = [
                    (a2id, a2)
                    for a2id, a2 in md.area_elements.items()
                    if not getattr(a2, "inactive", False)
                    and not getattr(a2, "null", False)
                    and not getattr(a2, "opening", False)
                    and md.area_assignments.get(a2id)
                ]
                sub_ids = _slab_sub_elements_under(area, slabs, nodes)
                targets = [md.area_elements[sid] for sid in sub_ids if sid in md.area_elements]
            else:
                targets = [area]

            for target in targets:
                nids = [n for n in target.node_ids if n in nodes]
                if not nids:
                    continue
                area_val = polygon_area_3d([(nodes[n].x, nodes[n].y, nodes[n].z) for n in nids])
                per_node = area_val / len(nids)
                for label, k in sp.stiffness.items():
                    dof = _AREA_SPRING_DOF.get(label.upper())
                    if dof is None:
                        continue
                    compression = "compression" in sp.nonlinear_options.get(label, "").lower()
                    for nid in nids:
                        _add(nid, dof, k * per_node, compression)

        # ── SAP2000 joint springs (uncoupled / coupled → diagonalised) ──
        # Uncoupled springs map 1:1 onto their node.  A coupled 6×6 spring is
        # reduced to its diagonal here — OpenSees has no native element for an
        # arbitrary 6×6 stiffness matrix — with an honest warning naming the
        # dropped off-diagonal terms (see ``docs/soil_springs.md``).
        for js in getattr(md, "joint_springs", []):
            for dof in range(1, 7):
                k = js.stiffness[dof - 1] if dof - 1 < len(js.stiffness) else 0.0
                if k:
                    _add(js.node_id, dof, k, False)
            if js.coupled and js.off_diagonal:
                self._warn_coupled_spring_diagonalised(js)

        return [
            NodalSpring(node_id=nid, stiffness=vec, compression_only=comp_only.get(nid, set()))
            for nid, vec in sorted(acc.items())
        ]

    def _warn_coupled_spring_diagonalised(self, spring: Any) -> None:
        """Warn that a coupled 6×6 joint spring was reduced to its diagonal.

        Each off-diagonal term whose magnitude exceeds the relative threshold
        ``ε·√(K_ii·K_jj)`` (``ε = _COUPLED_SPRING_DIAG_RATIO``) is named with
        its ratio; a sub-threshold term is dropped silently (it is retained on
        the raw :class:`~fea_toolkit.model.sap_data.JointSpring` record, so
        nothing is irrecoverably lost).
        """
        diag = spring.stiffness
        significant: list[tuple[str, float, Optional[float]]] = []
        for col, value in spring.off_diagonal.items():
            pair = _offdiag_spring_dofs(col)
            if pair is None:
                significant.append((col, float(value), None))
                continue
            i, j = pair
            kii = diag[i - 1] if i - 1 < len(diag) else 0.0
            kjj = diag[j - 1] if j - 1 < len(diag) else 0.0
            denom = math.sqrt(abs(kii * kjj))
            ratio = abs(float(value)) / denom if denom > 0.0 else float("inf")
            if ratio >= _COUPLED_SPRING_DIAG_RATIO:
                significant.append((col, float(value), ratio))
        if not significant:
            return
        detail = "; ".join(
            (f"{col}={value:g} (ratio {ratio:.3g})" if ratio is not None else f"{col}={value:g}")
            for col, value, ratio in significant
        )
        warnings.warn(
            f"joint spring {spring.node_id!r} is a coupled 6×6 spring; its "
            f"off-diagonal coupling was diagonalised away (dropped): {detail}. "
            f"See docs/soil_springs.md ({REPORT_URL}).",
            NotImplementedWarning,
            stacklevel=2,
        )

    def _merge_coincident_nodes(self, md):
        """Merge mesh-created nodes at the same coordinates.

        Pure data operation — no OpenSees calls.

        Merges mesh nodes into existing protected (original SAP / frame)
        nodes at the same coordinates, as well as deduplicating mesh
        nodes among themselves.
        """
        from collections import defaultdict

        mesh_nodes = {nid: nd for nid, nd in md.nodes.items() if "_mesh_" in nid}
        if not mesh_nodes:
            return

        # Protected nodes: original SAP nodes + frame element nodes
        protected: set = set()
        for fid, fe in md.frame_elements.items():
            if not getattr(fe, "inactive", False):
                protected.add(fe.node_i)
                protected.add(fe.node_j)
        for ae in md.area_elements.values():
            for nid in ae.node_ids:
                if "_mesh_" not in nid:
                    protected.add(nid)
        for eid, offset in getattr(md, "frame_end_offsets", {}).items():
            if hasattr(offset, "node_i") and offset.node_i:
                protected.add(offset.node_i)
            if hasattr(offset, "node_j") and offset.node_j:
                protected.add(offset.node_j)

        # Group ALL nodes by rounded coordinates (not just mesh nodes)
        coord_map: dict[str, list[str]] = defaultdict(list)
        for nid, nd in md.nodes.items():
            key = f"{nd.x:.4f}_{nd.y:.4f}_{nd.z:.4f}"
            coord_map[key].append(nid)

        remap: dict[str, str] = {}
        for key, ids in coord_map.items():
            if len(ids) < 2:
                continue
            # Prefer a protected node as survivor so mesh nodes
            # merge into original SAP / frame element nodes.
            survivor = None
            for nid in ids:
                if nid in protected:
                    survivor = nid
                    break
            if survivor is None:
                # No protected node — pick first unprotected
                for nid in ids:
                    if nid not in protected:
                        survivor = nid
                        break
            if survivor is None:
                survivor = ids[0]
            for dup in ids:
                if dup == survivor:
                    continue
                if dup in protected:
                    continue  # never remap a protected node
                remap[dup] = survivor

        if not remap:
            return

        # Remap area element node references.  ``replace`` rather than
        # ``ae.node_ids = ...`` keeps this copy-on-write: the area object
        # may be shared with the caller's SAPModelData.
        for ae_id, ae in md.area_elements.items():
            md.area_elements[ae_id] = replace(
                ae, node_ids=[remap.get(nid, nid) for nid in ae.node_ids]
            )

        # Remap joint-spring references from a removed node to its survivor
        # before the node is deleted.  The spring objects are shared with the
        # caller's model (the copy is shallow), so a remapped spring is a
        # ``replace``d record, never a mutation.  Keeping the survivor's own
        # spring *and* the remapped duplicate's spring lets ``_resolve_springs``
        # accumulate (sum) their stiffnesses — e.g. supports originating from a
        # full BODY constraint on coincident nodes.
        joint_springs = getattr(md, "joint_springs", None) or []
        if joint_springs:
            md.joint_springs = [
                replace(js, node_id=remap[js.node_id]) if js.node_id in remap else js
                for js in joint_springs
            ]

        # Remove duplicate nodes
        for dup in remap:
            md.nodes.pop(dup, None)

        # A merged-away mesh node may carry a propagated restraint (see
        # ``model.geometry_mesh._propagate_edge_restraints``) that its surviving
        # protected node does not.  Transfer it so a supported mesh node
        # coincident with an unrestrained frame/area node does not silently lose
        # its support (the orphan-node restraint filter below would otherwise
        # drop the dangling restraint with a warning and the structure would
        # solve as if unsupported).
        for dup, survivor in remap.items():
            dup_restraint = md.restraints.pop(dup, None)
            if dup_restraint is None:
                continue
            sur_restraint = md.restraints.get(survivor)
            if sur_restraint is None:
                md.restraints[survivor] = Restraint(dofs=list(dup_restraint.dofs))
                continue
            # Coincident nodes are the same physical point: fix any DOF either
            # side fixes, so no merged-away support is lost.
            merged = [a | b for a, b in zip(sur_restraint.dofs, dup_restraint.dofs)]
            md.restraints[survivor] = Restraint(dofs=merged)

    def _subdivide_shells_in_model_data(self, md):
        """N×N subdivision of shell elements at the model-data level."""
        subdivide_cfg = self.config.get("subdivide_shells", 0)
        if not subdivide_cfg:
            return

        n = subdivide_cfg if isinstance(subdivide_cfg, int) else subdivide_cfg.get("n", 2)
        if n < 2:
            return

        # Determine which areas to subdivide
        area_ids = set(md.area_elements.keys())
        if isinstance(subdivide_cfg, dict) and "selection" in subdivide_cfg:
            sel = subdivide_cfg["selection"]
            if sel is not None:
                area_ids = set(sel.get_area_ids(md))

        # Collect the opening (void) areas once, before any subdivision appends
        # child areas, so the scan runs a single time and never re-scans the
        # child areas later iterations add to ``md.area_elements``.
        openings = collect_opening_areas(md.area_elements)

        for sid in sorted(area_ids, key=lambda x: (0, int(x)) if x.isdigit() else (1, x)):
            ae = md.area_elements.get(sid)
            if ae is None or getattr(ae, "inactive", False):
                continue
            if len(ae.node_ids) < 4:
                continue

            max_tag = max((nd.node_tag for nd in md.nodes.values()), default=0)
            next_tag = max_tag + 1

            sub_areas, sub_assigns, sub_nodes, _ = subdivide_area_mesh(
                {sid: ae},
                {sid: md.area_assignments.get(sid, "")},
                md.nodes,
                n=n,
                next_tag=next_tag,
                groups=md.groups if hasattr(md, "groups") else {},
                restraints=getattr(md, "restraints", None),
                openings=openings,
            )
            md.area_elements.update(sub_areas)
            md.area_assignments.update(sub_assigns)
            md.nodes.update(sub_nodes)

    def _split_frames_at_shell_subdiv(
        self,
        md,
        frame_elements,
        frame_assignments,
        dist_loads,
        frame_element_types,
        edge_loads=None,
        exclude_area_ids=None,
    ):
        """Split frame elements at shell subdivision edge nodes.
        For each frame element whose root parent has ``AtJoints=True``
        in the original SAP2000 ``frame_auto_mesh`` data, checks whether
        any shell mesh node lies on the frame segment.  If so, the frame
        is split into sub-segments.

        Uses a :class:`~fea_toolkit.model.geometry.SpatialGrid` (cell
        size auto-sized to about 1 percent of model extent) for fast broad-phase
        pre-filtering — only candidates whose cell overlaps the frame's
        bounding box are passed to the ``point_on_segment`` check.

        A shell node that falls inside the frame's longitudinal rigid end zone
        (from ``frame_end_offsets``) is omitted — the rigid offset already
        bridges that region, so a split there would create a child spanning
        only the rigid zone — and a :class:`UserWarning` is emitted.  This
        exclusion applies only under the ``"jntOffset"`` method, whose
        reference-line endpoints still contain the rigid zones; the ``"beam"``
        / ``"mpc"`` fallbacks have already shortened the member to its elastic
        span, so their geometry must not be reduced again.

        Args:
            md: Model data container with ``area_elements``, ``nodes``.
            frame_elements: ``{elem_id: FrameElement}`` — may be extended
                with new child elements.
            frame_assignments: ``{elem_id: section_name}``.
            dist_loads: Distributed loads to redistribute.
            frame_element_types: ``{elem_id: element_type_str}``.
            edge_loads: Edge loads (from area-to-frame conversion) to
                redistribute to split children.  If ``None``, treated as
                empty list.
            exclude_area_ids: Set of area IDs whose nodes should be
                excluded from frame-splitting consideration.  Typically
                loads-only areas (e.g. brick walls) that won't produce
                shell elements in OpenSees — splitting frames at their
                sub-nodes would create unnecessary intermediate nodes
                with no shell connection.

        Returns:
            ``(new_elements, new_assignments, new_dist_loads,
            frame_element_types, new_edge_loads, coincident_ties)`` tuple —
            ``coincident_ties`` is a list of ``(frame_node_id, shell_node_id)``
            pairs for shell nodes found on top of a frame end node (emitted as
            ``equalDOF`` by the builder instead of a zero-length child).
        """

        from ..model.geometry import SpatialGrid, compute_t_location, point_on_segment
        from ..model.tree_utils import get_root_parent

        # Build a lookup of root parent → AtJoints flag
        auto_mesh = getattr(md, "frame_auto_mesh", {})
        offsets = getattr(md, "frame_end_offsets", {}) or {}
        _at_joints: dict[str, bool] = {}
        for eid in frame_elements:
            # Resolve the original ancestor ID (not a ``-`` suffix convention)
            # so a child named by an earlier pass still keeps its parent's
            # AtJoints setting.
            root_id = get_root_parent(eid, frame_elements)
            if root_id not in _at_joints:
                am = auto_mesh.get(root_id, {})
                _at_joints[root_id] = am.get("AtJoints", False) if isinstance(am, dict) else False

        # Collect all sub-node coordinates from active area elements,
        # excluding loads-only areas that won't produce shells.
        exclude_ids = exclude_area_ids or set()
        sub_nodes: dict[str, Node] = {}
        for ae in md.area_elements.values():
            if getattr(ae, "inactive", False):
                continue
            if ae.area_id in exclude_ids:
                continue
            for nid in ae.node_ids:
                nd = md.nodes.get(nid)
                if nd is not None:
                    sub_nodes[nid] = nd

        if not sub_nodes:
            # Match the documented six-value unpacking contract of both callers
            # (the trailing ``coincident_ties`` list is empty when there are no
            # shell nodes to split against — including the all-excluded case).
            return (
                frame_elements,
                frame_assignments,
                dist_loads,
                frame_element_types,
                (edge_loads or []),
                [],
            )

        # Build spatial grid of sub-nodes
        sub_coords: dict[str, tuple] = {nid: (nd.x, nd.y, nd.z) for nid, nd in sub_nodes.items()}
        # Estimate grid cell size as 1% of model extent
        xs = [c[0] for c in sub_coords.values()]
        ys = [c[1] for c in sub_coords.values()]
        zs = [c[2] for c in sub_coords.values()]
        extent_x = max(xs) - min(xs)
        extent_y = max(ys) - min(ys)
        extent_z = max(zs) - min(zs)
        cell_size = max(1.0, (extent_x + extent_y + extent_z) / 300.0)
        grid = SpatialGrid(cell_size)
        for snid, scoord in sub_coords.items():
            grid.add_point(snid, scoord)

        new_frames: dict[str, FrameElement] = {}
        new_assigns: dict[str, str] = {}
        new_loads: list = []
        new_edge_loads: list = []
        _edge_loads_in = edge_loads or []
        # Track which frame IDs were split (to exclude original loads)
        _split_frame_ids: set = set()
        # Track new child types
        updated_types: dict[str, str] = dict(frame_element_types)

        # Coincident shell↔frame node pairs discovered while splitting: a shell
        # node that sits on top of the frame's own end node is tied via an
        # equalDOF by the builder rather than split into a zero-length child.
        coincident_ties: list[tuple[str, str]] = []

        _split_count = 0
        _at_joints_count = sum(1 for v in _at_joints.values() if v)

        for eid, elem in frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            # Skip frames whose root parent doesn't have AtJoints=True
            root_id = get_root_parent(eid, frame_elements)
            if not _at_joints.get(root_id, False):
                new_frames[eid] = elem
                new_assigns[eid] = frame_assignments.get(eid, "")
                continue

            ni = md.nodes.get(elem.node_i)
            nj = md.nodes.get(elem.node_j)
            if ni is None or nj is None:
                new_frames[eid] = elem
                new_assigns[eid] = frame_assignments.get(eid, "")
                continue

            p1 = (ni.x, ni.y, ni.z)
            p2 = (nj.x, nj.y, nj.z)

            # Longitudinal offsets shorten the flexible span; omit shell nodes
            # that land inside a rigid end zone (mirrors ``split_elements``).
            # Only the ``"jntOffset"`` path keeps the reference-line endpoints,
            # so its rigid zones are still part of this frame's geometry.  The
            # ``"beam"`` / ``"mpc"`` fallbacks already shortened the leaves via
            # ``apply_frame_end_offsets`` (turning the rigid zones into rigid
            # links), so subtracting the authored offset again would wrongly
            # exclude shell nodes from the already-elastic geometry.
            end_i = end_j = 0.0
            if self._rigid_offset_method() == "jntOffset":
                end_i, end_j = _leaf_longitudinal_offsets(elem, frame_elements, offsets)
            has_rigid_zone = end_i > 0.0 or end_j > 0.0
            t_i, t_j = _flexible_interval(p1, p2, end_i, end_j)

            # Find sub-nodes on this segment using spatial grid pre-filter
            tol = 1e-4
            mins = (min(p1[0], p2[0]) - tol, min(p1[1], p2[1]) - tol, min(p1[2], p2[2]) - tol)
            maxs = (max(p1[0], p2[0]) + tol, max(p1[1], p2[1]) + tol, max(p1[2], p2[2]) + tol)
            candidates = grid.points_in_bbox(mins, maxs)

            t_values: list[float] = []
            for snid, scoord in candidates:
                if snid in (elem.node_i, elem.node_j):
                    continue
                if not point_on_segment(scoord, p1, p2, tol=tol):
                    continue
                t = compute_t_location(scoord, p1, p2)
                # A shell node coincident with the frame's own end node is tied
                # via an equalDOF rather than split into a zero-length child.
                # The distance test (not the ``0 < t < 1`` boundary) is the
                # robust one: the shell mesh rounds coordinates, so a coincident
                # node can sit a hair off the segment and its ``t`` may be
                # exactly 0.0 or ~1e-16 — which previously split one half of a
                # symmetric model and skipped the mirror, decoupling one side.
                shell_nd = sub_nodes.get(snid)
                if _nodes_coincident(ni, shell_nd, tol):
                    coincident_ties.append((elem.node_i, snid))
                    continue
                if _nodes_coincident(nj, shell_nd, tol):
                    coincident_ties.append((elem.node_j, snid))
                    continue
                if 0 < t < 1:
                    if has_rigid_zone and not (t_i + 1e-6 < t < t_j - 1e-6):
                        _warn_split_in_rigid_zone(eid, t, end_i, end_j, f"shell node {snid!r}")
                        continue
                    t_values.append((t, snid))

            if not t_values:
                new_frames[eid] = elem
                new_assigns[eid] = frame_assignments.get(eid, "")
                continue

            _split_count += 1

            t_values.sort(key=lambda x: x[0])

            # Collect child element IDs (sequential numbering)
            child_ids: list[str] = []
            prev_nid = elem.node_i
            seg_idx = 0
            for t, snid in t_values:
                child_id = f"{eid}-{seg_idx}"
                seg_idx += 1
                child_ids.append(child_id)
                new_frames[child_id] = FrameElement(
                    elem_id=child_id,
                    elem_tag=elem.elem_tag,  # will be assigned by tag map
                    node_i=prev_nid,
                    node_j=snid,
                    angle=elem.angle,
                    inactive=False,
                    parent_id=eid,
                )
                new_assigns[child_id] = frame_assignments.get(eid, "")
                if eid in updated_types:
                    updated_types[child_id] = updated_types[eid]
                prev_nid = snid

            # Last segment → original end node
            child_id = f"{eid}-{seg_idx}"
            child_ids.append(child_id)
            new_frames[child_id] = FrameElement(
                elem_id=child_id,
                elem_tag=elem.elem_tag,
                node_i=prev_nid,
                node_j=elem.node_j,
                angle=elem.angle,
                inactive=False,
                parent_id=eid,
            )
            new_assigns[child_id] = frame_assignments.get(eid, "")
            if eid in updated_types:
                updated_types[child_id] = updated_types[eid]

            # Record the immediate children on the parent so tree traversal
            # (``collect_descendants()``) can reach the active leaves after
            # the parent is marked inactive below.  ``replace`` keeps the
            # original element (which may be shared with the caller's model)
            # untouched; writing it back keeps the dict coherent.
            parent = replace(elem, child_ids=child_ids)
            frame_elements[eid] = parent

            # Compute per-child parametric boundaries from split-node positions
            boundaries = [0.0] + [t for t, _ in t_values] + [1.0]

            # Redistribute distributed loads — retaining the authored source
            # (inactive) alongside the children for audit and collapse.
            elem_loads = [ld for ld in dist_loads if ld.frame_id == eid]
            for idx, ld in enumerate(elem_loads):
                lid = f"{eid}:{idx}"
                new_loads.append(replace(ld, load_id=lid, inactive=True))
                new_loads.extend(
                    _redistribute_span_load_to_children(ld, child_ids, boundaries, lid)
                )

            # Redistribute edge loads (from area-to-frame conversion) — same
            # retain-authored + child-back-link convention.
            elem_edge_loads = [ld for ld in _edge_loads_in if ld.frame_id == eid]
            for idx, ld in enumerate(elem_edge_loads):
                lid = f"{eid}:edge:{idx}"
                new_edge_loads.append(replace(ld, load_id=lid, inactive=True))
                new_edge_loads.extend(
                    _redistribute_span_load_to_children(ld, child_ids, boundaries, lid)
                )

            # Mark original as inactive (copy-on-write — see above).
            parent = replace(parent, inactive=True)
            frame_elements[eid] = parent
            _split_frame_ids.add(eid)

        # Include every frame — active elements, parents newly deactivated by
        # this pass, and inactive parents from earlier splitting passes.
        # Retaining inactive parents keeps the parent→child tree intact so
        # ``collect_descendants()`` (release re-mapping, NPZ parent lookup)
        # can still reach the ultimate active leaves; the AnalysisBuilder
        # skips inactive elements.
        for eid, elem in frame_elements.items():
            new_frames[eid] = elem
            new_assigns[eid] = frame_assignments.get(eid, "")
        # Append every source load whose frame was not split.  Multiple
        # load records for the same unsplit frame (different patterns,
        # directions, or spans) are all preserved — no frame_id-based
        # deduplication.
        for ld in dist_loads:
            if ld.frame_id in _split_frame_ids:
                continue  # already redistributed to children
            new_loads.append(ld)
        for ld in _edge_loads_in:
            if ld.frame_id in _split_frame_ids:
                continue  # already redistributed to children
            new_edge_loads.append(ld)

        _mesh_ids = len([n for n in sub_nodes if "_mesh_" in n])
        self._log.debug(
            "preprocessor",
            f"[_split_frames_at_shell_subdiv] {len(sub_nodes)} total sub-nodes "
            f"({_mesh_ids} mesh-created), {_at_joints_count} frames with AtJoints=True, "
            f"{_split_count} frames split into children, "
            f"{len(coincident_ties)} coincident shell↔frame tie(s)",
        )
        # Deduplicate coincident ties (a shell node shared by two frames is
        # discovered once per frame), preserving discovery order.
        seen: set[tuple[str, str]] = set()
        unique_ties: list[tuple[str, str]] = []
        for tie in coincident_ties:
            if tie in seen:
                continue
            seen.add(tie)
            unique_ties.append(tie)
        return (
            new_frames,
            new_assigns,
            new_loads,
            updated_types,
            new_edge_loads,
            unique_ties,
        )

    def _detect_constraint_edges(self, md, frame_elements, frame_assignments) -> list:
        """Detect constraint edges where coarse and fine meshes meet."""
        verbose = self.config.get("verbose", False)
        exclude_types = self.config.get("exclude_types", frozenset({"brick"}))
        raw_edges = find_constraint_edges(
            md.area_elements,
            md.area_assignments,
            md.nodes,
            frame_elements=frame_elements,
            frame_assignments=frame_assignments,
            exclude_types=exclude_types,
            verbose=verbose,
        )
        return raw_edges

    def _detect_diaphragm_levels(self, md) -> tuple[list[float], list[tuple[float, list[str]]]]:
        """Detect storey levels and per-group diaphragm components.

        Four sources feed this method, selected by the ``rigid_diaphragms``
        config value (see :meth:`_apply_rigid_diaphragms` in the
        AnalysisBuilder for the full decision tree):

        1. **Explicit groups** (``rigid_diaphragms: [ {name, nodes|selection},
           ... ]``) — each dict defines one named diaphragm group.  A
           ``nodes`` list is used verbatim; a ``selection`` key is resolved
           against the model data — matching **area** elements contribute
           their vertex nodes, matching **frame** elements contribute their
           two end nodes, and the union becomes the group.  This bypasses
           all detection.
        2. **Joint constraints** — Z-axis DIAPHRAGM constraints parsed from
           the ``.s2k`` file (``CONSTRAINT DEFINITIONS - DIAPHRAGM`` +
           ``JOINT CONSTRAINT ASSIGNMENTS``).  For each Z-axis diaphragm,
           the storey elevation is the rounded mean Z of its assigned
           joints.  This is the canonical source for frame-only models
           that carry explicit diaphragm definitions (e.g. the
           SeismoStruct Ex12 verification model).
        3. **Horizontal area elements** — each nearly-horizontal shell's
           mean Z, recorded as slab-derived levels (slab-only models).
           These levels are detected but never auto-applied — the
           builder uses them only when explicitly requested
           (``rigid_diaphragms: True`` fallback or a legacy Z-list).
        4. **Storey detection** (``rigid_diaphragms: True``) — force
           :func:`fea_toolkit.model.stories.identify_stories` even when the
           model carries explicit S2K diaphragm constraints.  The storey
           node clusters become the diaphragm components.

        Returns:
            ``(levels, components)`` where *levels* is the sorted list of
            Z elevations with horizontal diaphragm behaviour, and
            *components* is a list of ``(mean_z, [joint_id, ...])`` tuples
            — one per explicit Z-axis DIAPHRAGM constraint, preserving the
            S2K constraint grouping so independent diaphragms at the same
            elevation are not merged.  *components* is empty when no
            explicit constraints are present (area-only fallback).
        """
        levels: set[float] = set()
        z_tol = float(self.config.get("area_diaphragm_z_tolerance", 0.5))
        components: list[tuple[float, list[str]]] = []

        config_val = self.config.get("rigid_diaphragms", None)

        # ── Source 1: explicit named groups from config ────────────
        # A list-of-dicts means the user bypasses all detection and
        # supplies the exact diaphragm groups they want.
        explicit_groups = self._resolve_explicit_diaphragm_groups(md)
        if explicit_groups is not None:
            for z, node_ids in explicit_groups:
                if not node_ids:
                    continue
                levels.add(round(z, 4))
                components.append((round(z, 4), node_ids))
            components.sort(key=lambda item: item[0])
            return sorted(levels), components

        # ── Source 2: explicit Z-axis diaphragm constraints ────────
        # Skip Path A when `rigid_diaphragms: True` forces storey-based
        # detection (Path B) instead.
        constraints = getattr(md, "constraints", {})
        assignments = getattr(md, "constraint_assignments", {})
        if config_val is not True:
            for cname, con in constraints.items():
                if con.constraint_type != "DIAPHRAGM":
                    continue
                axis = str(con.constraint_data.get("Axis", "")).upper()
                if axis and axis != "Z":
                    continue
                # Group assigned joints for this constraint
                joint_ids = [jid for jid, c in assignments.items() if c == cname]
                zs = []
                for jid in joint_ids:
                    nd = md.nodes.get(jid)
                    if nd is not None:
                        zs.append(nd.z)
                if not zs:
                    continue
                z_mean = round(sum(zs) / len(zs), 4)
                # Keep only joints that survive topology preprocessing.
                surviving = [jid for jid in joint_ids if jid in md.nodes]
                components.append((z_mean, surviving))
                if len(surviving) >= 2:
                    levels.add(z_mean)
                else:
                    # A diaphragm needs at least two surviving joints; if the
                    # topology pass removed too many, drop the component so the
                    # horizontal-area fallback (Source 3 below) can still run.
                    components.pop()
                    levels.discard(z_mean)

        # ── Source 3: horizontal area elements ────────────────────
        if not components:
            for ae in md.area_elements.values():
                if getattr(ae, "inactive", False):
                    continue
                zs = []
                for nid in ae.node_ids:
                    nd = md.nodes.get(nid)
                    if nd is not None:
                        zs.append(nd.z)
                if not zs:
                    continue
                z_span = max(zs) - min(zs)
                if z_span <= z_tol:
                    levels.add(round(sum(zs) / len(zs), 4))

        # ── Source 4: forced storey-based detection (Path B) ──────
        # `rigid_diaphragms: True` skips S2K constraints and instead
        # derives one diaphragm component per identified storey.
        if config_val is True and not components:
            components = self._storey_diaphragm_components(md)
            for z, _ids in components:
                levels.add(round(z, 4))

        # Deterministic ordering: sort components by elevation.
        components.sort(key=lambda item: item[0])
        return sorted(levels), components

    def _detect_rigid_body_constraints(self, md) -> list[tuple[str, list[str], list[bool]]]:
        """Detect SAP2000 ``BODY`` (rigid-body) constraint groups.

        A ``CONSTRAINT DEFINITIONS - BODY`` entry ties its assigned joints
        into a rigid body, optionally on a subset of the six DOFs (the
        table's ``UX``/``UY``/``UZ``/``RX``/``RY``/``RZ`` Yes/No columns).
        The enabled flags are recorded alongside the group so the
        AnalysisBuilder can emit a full ``ops.rigidLink('beam', master,
        slave)`` MPC per slave node when all six are enabled, or a
        translation-only ``ops.equalDOF`` tie for a partial set (a partial
        set that enables a rotational DOF is rejected by the builder).
        Unlike a ``DIAPHRAGM`` constraint (which couples only the in-plane
        DOFs), a full ``BODY`` constraint also ties the out-of-plane
        translation and both out-of-plane rotations — omitting it makes the
        model softer in torsion and transverse sway.

        Only global-coordinate-system ``BODY`` definitions are supported.  A
        non-global definition is rejected (with a warning) rather than
        silently reproduced in global DOFs, because the generated
        ``rigidLink`` / ``equalDOF`` MPCs are written in global DOFs and the
        toolkit does not transform them.

        Only ``BODY`` constraints are handled here; every other
        non-diaphragm type (``EQUAL``, ``WELD``, ``BEAM``, ``ROD``,
        ``PLATE``, ``LOCAL``) is left to the model review, which flags it as
        parsed-but-not-applied.

        Joints removed by the topology passes are dropped; a group needs at
        least two surviving joints to be meaningful.

        Returns:
            ``[(constraint_name, [joint_id, ...], [dof_flag, ...]), ...]`` —
            one entry per BODY constraint, sorted by constraint name for
            deterministic output.  ``dof_flag`` is the six-element
            ``[UX, UY, UZ, RX, RY, RZ]`` enabled-DOF list (OpenSees DOF
            order 1..6).
        """
        constraints = getattr(md, "constraints", {}) or {}
        assignments = getattr(md, "constraint_assignments", {}) or {}
        if not constraints or not assignments:
            return []

        body_defs = {
            name: con
            for name, con in constraints.items()
            if str(getattr(con, "constraint_type", "") or "").upper() == "BODY"
        }
        if not body_defs:
            return []

        groups: dict[str, list[str]] = {name: [] for name in body_defs}
        for jid, cname in assignments.items():
            bucket = groups.get(cname)
            if bucket is not None:
                bucket.append(jid)

        components: list[tuple[str, list[str], list[bool]]] = []
        for name in sorted(groups):
            con = body_defs[name]
            coord_sys = str(getattr(con, "coord_sys", "GLOBAL") or "GLOBAL").strip().upper()
            if coord_sys not in ("", "GLOBAL"):
                # A non-global BODY definition cannot be reproduced: the
                # generated rigidLink / equalDOF MPCs are written in global
                # DOFs and are not transformed.  Reject the definition rather
                # than silently applying it with global semantics; GLOBAL
                # bodies are unaffected.
                warnings.warn(
                    f"BODY constraint '{name}' uses a non-global coordinate "
                    f"system ({con.coord_sys!r}) — not applied; only GLOBAL "
                    "BODY constraints are supported.",
                    stacklevel=2,
                )
                continue
            surviving = [jid for jid in groups[name] if jid in md.nodes]
            if len(surviving) >= 2:
                components.append((name, surviving, _body_dof_flags(con)))
        return components

    def _resolve_explicit_diaphragm_groups(self, md) -> Optional[list[tuple[float, list[str]]]]:
        """Resolve the ``rigid_diaphragms: [ {name, nodes|selection}, ... ]``
        config form into ``(mean_z, node_ids)`` components.

        Returns ``None`` when the config value is not a list-of-dicts (so
        the caller falls through to normal detection).  Node-based groups
        use the supplied ID list verbatim (filtered to nodes that survive
        preprocessing).  Selection-based groups collect the vertex nodes of
        every matching **area** element and both end nodes of every
        matching **frame** element; the union is the group.

        The group's elevation is the mean Z of its resolved nodes, since
        the builder emits a single ``rigidDiaphragm`` per component and
        needs a representative Z for sorting / diagnostics.
        """
        config_val = self.config.get("rigid_diaphragms", None)
        if not isinstance(config_val, list) or not config_val:
            return None
        if not all(isinstance(item, dict) for item in config_val):
            return None  # legacy [z1, z2, ...] float list

        components: list[tuple[float, list[str]]] = []
        for group_dict in config_val:
            if not isinstance(group_dict, dict):
                continue
            name = group_dict.get("name", "")
            if "nodes" in group_dict:
                node_ids = [str(nid) for nid in group_dict["nodes"]]
                node_ids = [nid for nid in node_ids if nid in md.nodes]
            elif "selection" in group_dict:
                sel = group_dict["selection"]
                node_ids = self._nodes_from_selection(md, sel)
            else:
                raise ValueError(
                    "rigid_diaphragms explicit group must contain either "
                    f"'nodes' or 'selection' keys — got: {sorted(group_dict)}"
                )
            node_ids = list(dict.fromkeys(node_ids))  # dedupe, keep order
            zs = []
            for nid in node_ids:
                nd = md.nodes.get(nid)
                if nd is not None:
                    zs.append(nd.z)
            z_mean = round(sum(zs) / len(zs), 4) if zs else 0.0
            self._log.info(
                "preprocessor",
                f"[diaphragm] explicit group '{name}': {len(node_ids)} node(s) @ z={z_mean}",
            )
            components.append((z_mean, node_ids))
        return components

    def _nodes_from_selection(self, md, sel) -> list[str]:
        """Collect node IDs from frame/area elements matching a Selection.

        Matching **frame** elements contribute ``node_i`` and ``node_j``;
        matching **area** elements contribute all vertex ``node_ids``.  The
        union (in first-seen order) is returned.  The selection is resolved
        against ``md`` — the (mutated) model data used for preprocessing —
        so freshly-split/meshed elements are included.
        """
        if not isinstance(sel, Selection):
            # Accept raw dict selectors too — mirror frame_groups config.
            sel = Selection(
                element_types=sel.get("element_types"),
                sections=sel.get("sections") or sel.get("section_name"),
                materials=sel.get("materials"),
                groups=sel.get("groups"),
                element_ids=sel.get("element_ids"),
            )
        node_ids: list[str] = []
        for fid in sel.get_frame_ids(md):
            fe = md.frame_elements.get(fid)
            if fe is None or getattr(fe, "inactive", False):
                continue
            node_ids.append(fe.node_i)
            node_ids.append(fe.node_j)
        for aid in sel.get_area_ids(md):
            ae = md.area_elements.get(aid)
            if ae is None or getattr(ae, "inactive", False):
                continue
            node_ids.extend(ae.node_ids)
        return list(dict.fromkeys(node_ids))

    def _storey_diaphragm_components(self, md) -> list[tuple[float, list[str]]]:
        """Derive diaphragm components from storey-level detection (Path B).

        Uses :func:`fea_toolkit.model.stories.identify_stories` to cluster
        nodes into storey levels; each storey becomes one
        ``(elevation, node_ids)`` component.  Imported lazily because
        ``model.stories`` imports ``openseespy`` at module level.
        """
        from ..model.stories import identify_stories

        story_levels = identify_stories(md)
        components: list[tuple[float, list[str]]] = []
        for story in story_levels:
            node_ids = [nid for nid in (story.node_ids or []) if nid in md.nodes]
            # Exclude internal frame-end-offset nodes — rigid-link slaves of
            # the real joint that must not be swept into a diaphragm (they
            # would be constrained twice: once by the rigid link, once by the
            # ``rigidDiaphragm`` MPC).
            node_ids = [nid for nid in node_ids if not nid.endswith(("_off_i", "_off_j"))]
            if not node_ids:
                continue
            z_mean = round(story.elevation, 4)
            components.append((z_mean, node_ids))
        return components

    _WALL_ELEMENT_TYPES = ("SFI_MVLEM_3D", "E_SFI_MVLEM_3D", "MVLEM_3D")

    def _resolve_wall_elements(
        self,
        mesh_model: MeshModel,
    ) -> None:
        """Generate wall macro-elements from wall-classified areas.

        When ``element_strategies.wall.element_type`` is one of
        ``SFI_MVLEM_3D`` / ``E_SFI_MVLEM_3D`` / ``MVLEM_3D``, each
        wall-classified area (corners span more than the configured
        ``slab_z_tolerance`` length units in Z) is converted into a single
        :class:`~fea_toolkit.model.mesh_model.WallElement` macro-element.
        The area is marked inactive so the AnalysisBuilder skips shell
        creation for it (the macro-element replaces the shell).

        Two material families are supported, selected by
        ``material_type``:

        * ``"FSAM"`` (default) — SFI_MVLEM_3D / E_SFI_MVLEM_3D per-fibre
          FSAM nD materials (``fsam_material_names``).
        * ``"uniaxial"`` — MVLEM_3D per-fibre uniaxial concrete + steel
          tags plus a single horizontal shear spring
          (``concrete_names`` / ``steel_names`` / ``shear_name``) and a
          per-fibre density (``rho``).

        Fiber discretisation:
          * ``n_fibers`` (default 5) controls the number of macro-fibers
            ``m``.
          * Total wall width is split into ``m`` equal-width strips.
          * Fiber thickness comes from the wall's assigned shell section
            ``thickness`` (fallback 0.3 length units).
          * FSAM: each fiber references one FSAM nD material.  The config
            may list explicit names under ``fsam_materials``; otherwise
            all FSAM-type ``nd_materials`` (in insertion order) are
            reused, cycling to fill ``m`` fibers.
          * Uniaxial: every fiber references the configured
            ``concrete_material``; ``steel_material`` is assigned to the
            outermost ``boundary_fibers`` fibers (mirroring the
            boundary-enriched layout of the converged MVLEM probe) and
            ``dummy_material`` fills the interior.  ``shear_material`` is
            the single horizontal shear spring; ``density`` feeds the
            per-fiber ``-rho`` list.

        The corner nodes are sorted into OpenSees quad order: bottom
        pair (lowest Z) then top pair, each ordered left→right by X.

        Args:
            mesh_model: Prepared MeshModel (mutated in place).
        """
        wall_strategy = (self.config.get("element_strategies") or {}).get("wall", {})
        elem_type = wall_strategy.get("element_type")
        if elem_type not in self._WALL_ELEMENT_TYPES:
            return

        n_fibers = int(wall_strategy.get("n_fibers", 5))
        cor = float(wall_strategy.get("CoR", 0.4))
        material_type = wall_strategy.get("material_type", "FSAM")

        # ── Resolve per-fiber material names ──────────────────────
        if material_type == "uniaxial":
            # MVLEM_3D: uniaxial concrete + steel + shear spring.
            concrete_name = wall_strategy.get("concrete_material", "concrete")
            steel_name = wall_strategy.get("steel_material", "steel")
            dummy_name = wall_strategy.get("dummy_material", "dummy")
            shear_name = wall_strategy.get("shear_material", "shear")
            density = float(wall_strategy.get("density", 2400.0))
            n_bdry = int(wall_strategy.get("boundary_fibers", 1))
            concrete_names = [concrete_name] * n_fibers
            steel_names = [dummy_name] * n_fibers
            for i in range(min(n_bdry, n_fibers)):
                steel_names[i] = steel_name
                steel_names[-(i + 1)] = steel_name
            rho = [density] * n_fibers
            if not all(
                n in mesh_model.materials
                for n in (concrete_name, steel_name, dummy_name, shear_name)
            ):
                self._log.warning(
                    "preprocessor",
                    "[wall_elements] MVLEM_3D requested but one of "
                    f"concrete/steel/dummy/shear materials ({concrete_name}, {steel_name}, "
                    f"{dummy_name}, {shear_name}) is missing from the model materials — "
                    "skipping wall element generation",
                )
                return
        else:
            # FSAM family: resolve explicit or cycled FSAM nD names.
            explicit_mats = wall_strategy.get("fsam_materials") or []
            fsam_names_in_order = [
                name for name, nd in mesh_model.nd_materials.items() if nd.material_type == "FSAM"
            ]
            if not fsam_names_in_order and not explicit_mats:
                self._log.warning(
                    "preprocessor",
                    f"[wall_elements] {elem_type} requested but no FSAM nD materials "
                    "configured — skipping wall element generation",
                )
                return
            if explicit_mats:
                fiber_mats = [explicit_mats[i % len(explicit_mats)] for i in range(n_fibers)]
            else:
                fiber_mats = [
                    fsam_names_in_order[i % len(fsam_names_in_order)] for i in range(n_fibers)
                ]

        # Wall elements are tagged past the maximum *node* tag (with a
        # 1000 offset) and past every existing element tag: the generated
        # elem_tags must not collide with any node or element tag in the
        # OpenSees domain (nodes and elements share the tag namespace).
        max_node_tag = max(
            (nd.node_tag for nd in mesh_model.nodes.values()),
            default=0,
        )
        max_frame_tag = max(
            (fe.elem_tag for fe in mesh_model.frame_elements.values()),
            default=0,
        )
        max_area_tag = max(
            (ae.area_tag for ae in mesh_model.area_elements.values()),
            default=0,
        )
        next_tag = max(10000, max_node_tag + 1000, max_frame_tag + 1, max_area_tag + 1)

        # Wall-vs-slab horizontality tolerance — same config key and default
        # as Preprocessor._classify_element_type so wall-element generation
        # agrees with the area_element_types role stored on the MeshModel.
        slab_z_tol = float(self.config.get("slab_z_tolerance", 0.02))

        wall_idx = 0
        for aid, area in mesh_model.area_elements.items():
            if getattr(area, "inactive", False):
                continue
            if aid in mesh_model.loads_only_area_ids:
                continue
            nids = list(area.node_ids)
            if len(nids) < 4:
                continue

            nodes = mesh_model.nodes
            missing = [nid for nid in nids if nid not in nodes]
            if missing:
                continue

            # Classify geometry: slab when the corner Z-span is below
            # slab_z_tolerance — strict '<' mirrors _classify_element_type,
            # keeping wall-element generation consistent with the
            # area_element_types role computed for the same areas.
            zs = [nodes[nid].z for nid in nids]
            if max(zs) - min(zs) < slab_z_tol:
                continue  # horizontal → slab

            # Resolve section thickness
            sec_name = mesh_model.area_assignments.get(aid, "")
            sec = mesh_model.sections.get(sec_name) if sec_name else None
            if isinstance(sec, ShellSection):
                thickness = sec.thickness if sec.thickness and sec.thickness > 0 else 0.3
            else:
                thickness = float(wall_strategy.get("thickness", 0.3))
            # Per-fibre thickness list — deliberately rebuilt on every loop
            # iteration so each WallElement owns an independent list (no
            # aliasing across walls; same for per_fiber_width below).
            per_fiber_thick = [thickness] * n_fibers

            # Sort corners into OpenSees quad order [i, j, k, l]:
            # bottom pair (lowest Z) then top pair, each ordered L→R along
            # the wall's dominant horizontal axis.  The wall width direction
            # is the axis with the larger horizontal spread — X if the
            # x-range exceeds the y-range, else Y (e.g. a YZ-plane wall has
            # x-span 0 so Y is used).  An X-only sort would tie for YZ walls
            # whose corners share x and z.
            _xs = [nodes[nid].x for nid in nids]
            _ys = [nodes[nid].y for nid in nids]
            _width_axis = "x" if (max(_xs) - min(_xs)) >= (max(_ys) - min(_ys)) else "y"
            sorted_nodes = sorted(nids, key=lambda nid: (nodes[nid].z, nodes[nid].x, nodes[nid].y))
            bottom = sorted_nodes[:2]
            top = sorted_nodes[2:4]
            bottom.sort(key=lambda nid: getattr(nodes[nid], _width_axis))
            top.sort(key=lambda nid: getattr(nodes[nid], _width_axis))
            quad = [bottom[0], bottom[1], top[0], top[1]]

            # Total wall width = bottom edge length (full 3D length, so
            # the width is correct even for walls not aligned to a
            # global axis)
            bi, bj = nodes[quad[0]], nodes[quad[1]]
            wall_width = ((bj.x - bi.x) ** 2 + (bj.y - bi.y) ** 2 + (bj.z - bi.z) ** 2) ** 0.5
            if wall_width <= 0.0:
                continue
            per_fiber_width = [wall_width / n_fibers] * n_fibers

            elem_id = f"W{wall_idx + 1}"
            if material_type == "uniaxial":
                mesh_model.wall_elements[elem_id] = WallElement(
                    elem_id=elem_id,
                    elem_tag=next_tag,
                    node_ids=quad,
                    m=n_fibers,
                    thick=per_fiber_thick,
                    width=per_fiber_width,
                    fsam_material_names=[],
                    # Independent per-fibre copies per element (mirrors the
                    # FSAM branch's ``list(fiber_mats)``) — the shared
                    # template lists must not be aliased across walls.
                    concrete_names=list(concrete_names),
                    steel_names=list(steel_names),
                    shear_name=shear_name,
                    rho=list(rho),
                    material_type="uniaxial",
                    element_type=elem_type,
                    CoR=cor,
                )
            else:
                mesh_model.wall_elements[elem_id] = WallElement(
                    elem_id=elem_id,
                    elem_tag=next_tag,
                    node_ids=quad,
                    m=n_fibers,
                    thick=per_fiber_thick,
                    width=per_fiber_width,
                    fsam_material_names=list(fiber_mats),
                    material_type="FSAM",
                    element_type=elem_type,
                    CoR=cor,
                )
            next_tag += 1
            wall_idx += 1

            # Mark the area inactive so shell creation skips it — on a copy,
            # because ``mesh_model.area_elements`` shares its AreaElement
            # objects with the caller's SAPModelData.
            mesh_model.area_elements[aid] = replace(area, inactive=True)

            self._log.debug(
                "preprocessor",
                f"[wall_elements] {elem_id}: {elem_type} from area '{aid}' "
                f"(W={wall_width:.4g}, t={thickness:.4g}, m={n_fibers}, "
                f"material={material_type})",
            )

    def _resolve_element_properties(
        self,
        mesh_model: MeshModel,
        model_data: SAPModelData,
    ) -> None:
        """Resolve per-element creation properties from config.

        Three-level resolution (highest priority first):
        1. per-ID overrides (``frame_overrides`` / area ID keys in
           ``shell_layers``)
        2. selection-based groups (``frame_groups`` / ``shell_layers``
           with ``selector`` dicts) — every matching group is **composed**
           (a later group wins per field; a field a group leaves unset,
           ``None``, preserves the lower-precedence value)
        3. role defaults (``element_strategies``) — the base value, filled in
           for any field the groups above left unset (the builder then falls
           back to the global ``element_type`` / ``material_strategy`` config
           keys for fields still ``None``)

        Populates ``mesh_model.frame_element_properties``,
        ``mesh_model.area_element_properties``,
        ``mesh_model.nd_materials``, and
        ``mesh_model.layered_shell_sections``.
        """
        config = self.config

        # ── Default element strategies per role ──────────────────
        role_defaults = config.get("element_strategies", {})

        # ── Resolve nD materials from config dicts ───────────────
        nd_mat_config = config.get("nd_materials", {})
        _nd_field_names = {f.name for f in fields(NDMaterial)}
        # Scale stress-valued fields from SI Pa to model units
        ssf = stress_scale_factor(model_data.units)
        for mat_name, mat_dict in nd_mat_config.items():
            invalid_keys = [k for k in mat_dict if k not in _nd_field_names]
            if invalid_keys:
                raise ValueError(
                    f"Invalid key(s) in nd_materials['{mat_name}']: "
                    f"{invalid_keys}.  Accepted fields: {sorted(_nd_field_names)}"
                )
            kwargs = {k: v for k, v in mat_dict.items() if k in _nd_field_names}
            # Scale stress-valued fields (SI Pa → model stress units)
            kwargs = scale_material_dict(kwargs, model_data.units, stress_scale=ssf)
            kwargs.setdefault("name", mat_name)
            mesh_model.nd_materials[mat_name] = NDMaterial(**kwargs)

        # ── Resolve SFI_MVLEM_3D wall elements from config ───────
        self._resolve_wall_elements(mesh_model)

        # ── Resolve layered shell sections from config dicts ─────
        shell_layers_config = config.get("shell_layers", {})
        # Build {group_key: [ShellFiberLayer, ...]} lookups
        _layer_stacks: dict[str, list[ShellFiberLayer]] = {}
        for group_key, group_dict in shell_layers_config.items():
            raw_layers = group_dict.get("layers", [])
            layers = []
            for raw in raw_layers:
                layers.append(
                    ShellFiberLayer(
                        thickness=raw.get("thickness", 0.1),
                        nd_material=raw.get("nd_material", ""),
                        n_ip=raw.get("n_ip", 4),
                    )
                )
            _layer_stacks[group_key] = layers
            if layers:
                mesh_model.layered_shell_sections[group_key] = LayeredShellSection(
                    name=group_key,
                    layers=layers,
                )
                # Also register under selector-matched SAP2000 section names
                # so the AnalysisBuilder can find them by sec_name at element
                # creation time.  Without this, all shell areas end up using
                # elastic ShellMITC4 because sec_name ("Shear Wall") never
                # matches the config group_key ("shear_walls").
                sel_dict = group_dict.get("selector", {})
                for sap_sec_name in sel_dict.get("sections") or []:
                    if sap_sec_name in mesh_model.layered_shell_sections:
                        warnings.warn(
                            f"Shell layer group '{group_key}': SAP section name "
                            f"'{sap_sec_name}' is already registered in "
                            f"layered_shell_sections (from group "
                            f"'{mesh_model.layered_shell_sections[sap_sec_name].name}'). "
                            f"Skipping duplicate — the first layer stack will be used."
                        )
                        continue
                    mesh_model.layered_shell_sections[sap_sec_name] = LayeredShellSection(
                        name=sap_sec_name,
                        layers=layers,
                    )

        # ── Pre-build Selection objects for frame groups ─────────
        frame_groups_config = config.get("frame_groups", {})
        frame_groups: list[tuple] = []  # [(Selection, FrameElementProperties), ...]
        for group_name, group_dict in frame_groups_config.items():
            sel_dict = group_dict.get("selector")
            if not sel_dict or not isinstance(sel_dict, dict):
                continue
            sel = Selection(
                element_types=sel_dict.get("element_types"),
                sections=sel_dict.get("sections") or sel_dict.get("section_name"),
                materials=sel_dict.get("materials"),
                groups=sel_dict.get("groups"),
                element_ids=sel_dict.get("element_ids"),
            )
            props = FrameElementProperties(
                element_type=group_dict.get("element"),
                material_strategy=group_dict.get("material"),
                integration_type=group_dict.get("integration"),
                num_integration_points=group_dict.get("num_int_pts", 0),
                hinge_params=group_dict.get("hinge_params"),
            )
            frame_groups.append((sel, props))

        # ── ``set_*`` verb overrides → additional frame groups ──────
        # The ``set_element_formulation`` / ``set_material_model`` /
        # ``set_hinge_model`` verbs record Selection-scoped modelling intent on
        # the model (``ModellingOverride``).  Resolve them into the same
        # ``(Selection, FrameElementProperties)`` pairs the config
        # ``frame_groups`` uses, so the verb is resolved by the same composition
        # below and is the one spelling of the choice (§3.12 anti-pattern 17).
        for ov in getattr(model_data, "modelling_overrides", ()) or ():
            if ov.kind not in (
                OVERRIDE_ELEMENT_FORMULATION,
                OVERRIDE_MATERIAL_MODEL,
                OVERRIDE_HINGE_MODEL,
            ):
                continue
            sel = Selection.from_string(ov.selection) if ov.selection else Selection()
            p = ov.params or {}
            if ov.kind == OVERRIDE_ELEMENT_FORMULATION:
                props = FrameElementProperties(
                    element_type=p.get("element_type") or None,
                    material_strategy=p.get("material_strategy") or None,
                    integration_type=p.get("integration") or None,
                    num_integration_points=int(p.get("num_int_pts", 0) or 0),
                )
            elif ov.kind == OVERRIDE_MATERIAL_MODEL:
                props = FrameElementProperties(material_strategy=p.get("material_strategy") or None)
            else:  # OVERRIDE_HINGE_MODEL
                props = FrameElementProperties(hinge_params=p.get("hinge_params") or None)
            frame_groups.append((sel, props))

        # ── Resolve per-frame properties ─────────────────────────
        frame_overrides = config.get("frame_overrides", {})
        _frame_group_matched_ids: set = set()

        for eid, elem in mesh_model.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue

            # Level 3 (base): the role default — the member's element type /
            # material role, which any matching selection group and any
            # explicit per-ID override overlay below.
            etype = mesh_model.frame_element_types.get(eid, "")
            resolved: Optional[FrameElementProperties] = None
            if etype in role_defaults:
                rd = role_defaults[etype]
                resolved = FrameElementProperties(
                    element_type=rd.get("element"),
                    material_strategy=rd.get("material"),
                    integration_type=rd.get("integration"),
                    num_integration_points=rd.get("num_int_pts", 0),
                    hinge_params=rd.get("hinge_params"),
                )

            # Level 2: selection-based groups — every matching group is
            # composed (independent verbs on the same scope take effect
            # together), a later group winning on a per-field conflict and a
            # ``None`` field preserving the lower-precedence value (the role
            # default above, or the global ``element_type`` at build time).  A
            # group names source members, so a selected parent's active children
            # are matched through the descendant mapping.
            for sel, sel_props in frame_groups:
                if _selection_matches_frame_or_ancestor(sel, model_data, mesh_model, eid):
                    _frame_group_matched_ids.add(eid)
                    if resolved is None:
                        resolved = copy.deepcopy(sel_props)
                    else:
                        _merge_frame_properties(resolved, sel_props)

            # Level 1: per-ID override — overlay only the fields the ID entry
            # explicitly supplies, preserving the role/group value for every
            # omitted field (formulation, material strategy, …).
            od = None
            if eid in frame_overrides:
                od = frame_overrides[eid]
            else:
                # Level 1.5: a subdivided child inherits its parent's per-ID
                # override when it has no override of its own (an explicit child
                # override already won above).
                parent_id = getattr(elem, "parent_id", None)
                if parent_id and parent_id in frame_overrides:
                    od = frame_overrides[parent_id]
            if od is not None:
                _frame_group_matched_ids.add(eid)
                override_props = FrameElementProperties(
                    element_type=od.get("element"),
                    material_strategy=od.get("material"),
                    integration_type=od.get("integration"),
                    num_integration_points=od.get("num_int_pts", 0),
                    hinge_params=od.get("hinge_params"),
                )
                if resolved is None:
                    resolved = override_props
                else:
                    _merge_frame_properties(resolved, override_props)

            mesh_model.frame_element_properties[eid] = (
                resolved if resolved is not None else FrameElementProperties()
            )

        # ── Pre-build Selection objects for area groups ──────────
        area_groups: list[tuple] = []  # [(group_key, Selection, AreaElementProperties), ...]
        area_overrides: dict = {}
        for group_key, group_dict in shell_layers_config.items():
            if group_key in mesh_model.area_elements:
                # Level 1: area ID as key in shell_layers
                area_overrides[group_key] = group_dict
            elif "selector" in group_dict:
                sel_dict = group_dict["selector"]
                sel = Selection(
                    element_types=sel_dict.get("element_types"),
                    sections=sel_dict.get("sections") or sel_dict.get("section_name"),
                    materials=sel_dict.get("materials"),
                    groups=sel_dict.get("groups"),
                    element_ids=sel_dict.get("element_ids"),
                )
                layer_stack = _layer_stacks.get(group_key, [])
                elem_type = group_dict.get("element", SHELL_FAMILY_AUTO)
                props = AreaElementProperties(
                    element_type=elem_type if elem_type != "None" else None,
                    material_strategy=group_dict.get(
                        "material", "layered_rc" if layer_stack else "elastic"
                    ),
                    thickness=group_dict.get("thickness"),
                    layer_stack=layer_stack,
                    layered_section_group_key=group_key,
                )
                area_groups.append((group_key, sel, props))
            else:
                warnings.warn(
                    f"shell_layers key '{group_key}' is neither a valid area ID "
                    f"nor contains a 'selector' key — skipping"
                )

        # ── Resolve per-area properties ──────────────────────────
        _area_group_matched_ids: set = set()

        for aid, area in mesh_model.area_elements.items():
            if getattr(area, "inactive", False):
                continue
            if getattr(area, "opening", False) or getattr(area, "null", False):
                continue  # voids / load patches — never resolved to a shell element

            # Level 1: per-ID override
            if aid in area_overrides:
                od = area_overrides[aid]
                layer_stack = _layer_stacks.get(aid, [])
                elem_type = od.get("element", SHELL_FAMILY_AUTO)
                props = AreaElementProperties(
                    element_type=elem_type if elem_type != "None" else None,
                    material_strategy=od.get(
                        "material", "layered_rc" if layer_stack else "elastic"
                    ),
                    thickness=od.get("thickness"),
                    layer_stack=layer_stack,
                    layered_section_group_key=aid,
                )
                mesh_model.area_element_properties[aid] = props
                _area_group_matched_ids.add(aid)
                continue

            # Level 2: selection-based groups
            for _group_name, sel, sel_props in area_groups:
                if sel._area_matches(model_data, aid):
                    mesh_model.area_element_properties[aid] = sel_props
                    _area_group_matched_ids.add(aid)
                    break

            if aid not in _area_group_matched_ids:
                # Level 3: role default
                etype = mesh_model.area_element_types.get(aid, "")
                if etype in role_defaults:
                    rd = role_defaults[etype]
                    elem_type = rd.get("element", SHELL_FAMILY_AUTO)
                    props = AreaElementProperties(
                        element_type=elem_type if elem_type != "None" else None,
                        material_strategy=rd.get("material", "elastic"),
                        thickness=rd.get("thickness"),
                    )
                    mesh_model.area_element_properties[aid] = props
                else:
                    mesh_model.area_element_properties[aid] = AreaElementProperties()

        self._log.info(
            "preprocessor",
            f"Resolved element properties: {len(mesh_model.frame_element_properties)} frames, "
            f"{len(mesh_model.area_element_properties)} areas",
        )


#: Beam-column elements that mishandle partial-span ``-beamUniform`` loads:
#: ``dispBeamColumn`` / ``dispBeamColumnNL`` drop them outright, while
#: ``mixedBeamColumn`` / ``ElasticTimoshenkoBeam`` ignore the partial-span
#: bounds and apply the load as if full-span.  Models built with any of them
#: need load-boundary subdivision (P50 Option 1).
_PARTIAL_SPAN_ELELOAD_DROPPERS = (
    "dispBeamColumn",
    "dispBeamColumnNL",
    "mixedBeamColumn",
    "ElasticTimoshenkoBeam",
)


def span_load_subdivision_needed(config: dict) -> bool:
    """Whether *config*'s element choice mishandles partial-span eleLoad.

    ``dispBeamColumn`` / ``dispBeamColumnNL`` silently drop partial-span
    ``-beamUniform`` loads, while ``mixedBeamColumn`` and
    ``ElasticTimoshenkoBeam`` ignore the partial-span bounds — so a model built
    with any of them needs members carrying partial-span / non-uniform loads
    subdivided at the load boundaries (P50 Option 1).  This derives that need
    from the element-type signals a caller puts in its config: an explicit
    ``fiber_element_type`` / ``element_type`` of a dropper, or a fiber rebuild
    (``create_fiber_sections``) that defaults to one.  ``forceBeamColumn`` and
    ``elasticBeamColumn`` apply partial-span eleLoad, so they do not need it.
    When both an initial ``element_type`` and a ``fiber_element_type`` are
    present, **either** domain may be built (a fiber rebuild re-runs the
    builder with ``element_type = fiber_element_type``), so subdivision is
    requested when *either* formulation drops the loads.
    """
    element_type = str(config.get("element_type", "") or "")
    fiber = str(config.get("fiber_element_type", "") or "")
    if fiber:
        return (
            fiber in _PARTIAL_SPAN_ELELOAD_DROPPERS
            or element_type in _PARTIAL_SPAN_ELELOAD_DROPPERS
        )
    if config.get("create_fiber_sections"):
        return element_type != "forceBeamColumn"
    return element_type in _PARTIAL_SPAN_ELELOAD_DROPPERS


def preprocess_model(md, config: dict = None, selection: Optional["Selection"] = None):
    """Run the Preprocessor once and return the prepared MeshModel.

    This is the expensive topology step (frame splitting, area meshing,
    node merging, edge detection).  Call once, then use the returned
    ``MeshModel`` for all analysis cases.

    Args:
        md: The parsed ``SAPModelData`` to preprocess.
        config: Configuration dict passed to the ``Preprocessor``.
        selection: Optional :class:`Selection` designating loads‑only
            areas (no shell elements created for them).  Nodes
            referenced only by such areas are moved to
            ``MeshModel.orphan_nodes`` — they are kept for
            visualisation but not created in OpenSees.
    """
    from .preprocessor import Preprocessor

    if config is None:
        config = {}
    preprocessor = Preprocessor(config)
    return preprocessor.run(md, load_shell_selection=selection)
