"""Pre-build connectivity and model checks on parsed SAP2000 data.

These functions work on ``SAPModelData`` directly and do NOT require
an OpenSees domain or builder.  They are used by the report pipeline
to detect model issues before running any analysis.
"""

import math
import warnings
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Optional

import numpy as np

if TYPE_CHECKING:
    # Only referenced in the ``"DataFrame"`` string annotation below;
    # pandas stays a lazy (function-local) runtime import.
    import pandas as pd

    DataFrame = pd.DataFrame
else:  # pragma: no cover - runtime branch
    # Runtime-resolvable alias so ``typing.get_type_hints(brace_buckling_check)``
    # succeeds without importing pandas at module load time.
    DataFrame = Any

from .geometry_core import link_orientation, polygon_unit_normal
from .sap_data import (
    LINK_DOF_ORDER,
    SAPModelData,
    ShellSection,
)

# ═══════════════════════════════════════════════════════════════════
# Disjoint-set union (union-find) for connectivity analysis
# ═══════════════════════════════════════════════════════════════════


class _DisjointSet:
    """Minimal union-find with path compression (iterative)."""

    def __init__(self, items):
        self._parent: dict[Any, Any] = {item: item for item in items}

    def find(self, item: Any) -> Any:
        """Return the representative (root) of *item*'s set."""
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[item] != root:
            self._parent[item], item = root, self._parent[item]
        return root

    def union(self, a: Any, b: Any) -> None:
        """Merge the sets containing *a* and *b*."""
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self._parent[root_b] = root_a


def _component_kind(n_frames: int, n_areas: int) -> str:
    """Label a connected component by the element types it spans."""
    if n_frames and n_areas:
        return "mixed"
    if n_frames:
        return "frame"
    if n_areas:
        return "shell"
    return "nodes"  # joints tied only by links/constraints, or isolated


def _constraint_is_supported(con) -> bool:
    """Whether a joint constraint definition is supported by the toolkit.

    ``BODY`` groups are supported only when authored in the **global**
    coordinate system — a non-global BODY definition is rejected by the
    Preprocessor (its ``rigidLink`` / ``equalDOF`` MPCs are written in global
    DOFs and are not transformed), so it must not exempt its members from
    connectivity or plane-node findings.  ``DIAPHRAGM`` groups are supported
    only for a Z-axis — or unspecified-axis — diaphragm, the only orientation
    the toolkit models (``ops.rigidDiaphragm`` couples the in-plane DOFs of a
    horizontal diaphragm).  X- and Y-axis diaphragms are not supported, and
    every other type (``EQUAL``, ``WELD``, ``BEAM``, ``ROD``, ``PLATE``,
    ``LOCAL``) is unsupported too.

    Args:
        con: A :class:`~fea_toolkit.model.sap_data.Constraint` instance.

    Returns:
        ``True`` when the toolkit can reproduce the constraint.
    """
    ctype = str(getattr(con, "constraint_type", "") or "").upper() or "UNKNOWN"
    if ctype == "BODY":
        coord_sys = str(getattr(con, "coord_sys", "GLOBAL") or "GLOBAL").strip().upper()
        return coord_sys in ("", "GLOBAL")
    if ctype == "DIAPHRAGM":
        data = getattr(con, "constraint_data", None) or {}
        axis = str(data.get("Axis", "") or "").upper()
        return axis in ("", "Z")
    return False


#: BODY-constraint DOF flags, in OpenSees DOF order (1..6).
_BODY_DOF_KEYS = ("UX", "UY", "UZ", "RX", "RY", "RZ")


def _constraint_flag(value) -> bool:
    """Decode one authored constraint flag (``bool`` / ``int`` / Yes-No string).

    A missing value defaults to enabled — the historic all-enabled behaviour.
    """
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("yes", "true", "1")


def _body_dof_flags(con: Any) -> list[bool]:
    """Six enabled-DOF flags of a ``BODY`` constraint (missing → enabled)."""
    data = getattr(con, "constraint_data", None) or {}
    return [_constraint_flag(data.get(key)) for key in _BODY_DOF_KEYS]


def _constraint_ties_translations(con) -> bool:
    """Whether a supported constraint couples all three translational DOFs.

    A ``BODY`` group whose ``UX``/``UY``/``UZ`` flags are all enabled ties its
    members' translations (a full rigid body qualifies).  A Z-axis
    ``DIAPHRAGM`` couples only the in-plane DOFs (``UX``/``UY``/``RZ``) and
    leaves vertical displacement untied, so it returns ``False`` — a node tied
    to a shell only through a diaphragm is still a plane-node gap for the
    review.

    Args:
        con: A :class:`~fea_toolkit.model.sap_data.Constraint` instance (or
            ``None``).

    Returns:
        ``True`` when the constraint couples ``UX``, ``UY`` and ``UZ``.
    """
    if con is None or str(getattr(con, "constraint_type", "") or "").upper() != "BODY":
        return False
    data = getattr(con, "constraint_data", None) or {}

    return (
        _constraint_flag(data.get("UX"))
        and _constraint_flag(data.get("UY"))
        and _constraint_flag(data.get("UZ"))
    )


def _supported_constraint_groups(md: Any) -> dict[str, list[str]]:
    """Supported constraint definitions → their assigned member node ids.

    Only definitions accepted by :func:`_constraint_is_supported` (a
    global-coordinate ``BODY``, a Z-axis ``DIAPHRAGM``) are returned.  An
    unsupported ``EQUAL`` / ``WELD`` / non-global ``BODY`` / X- or Y-axis
    diaphragm assignment is ignored, because the toolkit does not apply it and
    it must not exempt a node from connectivity or plane-node findings.

    Args:
        md: Parsed model data.

    Returns:
        ``{constraint_name: [node_id, ...]}`` for supported definitions only.
    """
    assignments = getattr(md, "constraint_assignments", None) or {}
    if not assignments:
        return {}
    constraints = getattr(md, "constraints", None) or {}
    groups: dict[str, list[str]] = defaultdict(list)
    for nid, cname in assignments.items():
        con = constraints.get(cname)
        if con is not None and _constraint_is_supported(con):
            groups[cname].append(nid)
    return groups


def _constraint_nodes_connected(md: Any) -> set[str]:
    """Constraint-assigned nodes whose supported group reaches a structural node or support.

    A node tied only into an *isolated* constraint group — one containing no
    active frame/area node, no restrained (supported) node and no member that
    itself reaches either (transitively, through links or other constraints) —
    is not thereby connected, so it must stay detectable as an orphan /
    floating node.  Only definitions the toolkit actually reproduces are
    considered (see :func:`_constraint_is_supported`): an unsupported
    ``EQUAL`` / ``WELD`` / X- or Y-axis ``DIAPHRAGM`` assignment never exempts
    its members, because the toolkit does not apply that constraint.  A
    supported ``BODY`` / Z-axis diaphragm member whose group ties a structural
    node, a support, or a node that reaches one through links is exempt: the
    rigid tie carries its load into the structure.
    """
    assignments = getattr(md, "constraint_assignments", None) or {}
    if not assignments:
        return set()

    # Transitive connectivity: a constraint member is "supported" when it lies
    # in a connected component that reaches a structural element or a support
    # (``connected_components`` unions frames, areas, links and constraints).
    supported_nodes: set[str] = set()
    for comp in connected_components(md):
        if (comp["n_frames"] + comp["n_areas"]) > 0 or comp["is_supported"]:
            supported_nodes.update(comp["nodes"])

    connected: set[str] = set()
    for members in _supported_constraint_groups(md).values():
        if any(nid in supported_nodes for nid in members):
            connected.update(members)
    return connected


def connected_components(md: Any) -> list[dict[str, Any]]:
    """Group the model's nodes into connected components and characterise each.

    Nodes are connected through (i) active **structural** frame and area
    elements, (ii) two-joint link elements and (iii) *supported* joint
    constraints (a global-coordinate rigid body or a Z-axis diaphragm ties its
    joints together; an unsupported ``EQUAL`` / ``WELD`` / non-global
    definition never merges nodes).  Null (``"NONE"``) and
    opening (void) areas carry no stiffness, so they never merge their nodes —
    they are not structural.  Each returned component records its node and
    element counts, a ``kind`` label and whether it reaches a support
    (``is_supported`` — at least one restrained node).

    Args:
        md: Parsed model data (a ``SAPModelData``, or a processed
            ``MeshModel``-like object exposing ``nodes``, ``frame_elements``,
            ``area_elements`` and ``restraints``).

    Returns:
        Component dicts sorted largest-first, each with keys ``kind``,
        ``n_nodes``, ``n_frames``, ``n_areas``, ``n_restrained_nodes``,
        ``is_supported``, ``nodes`` and ``frames``.
    """
    node_ids = list(md.nodes.keys())
    dsu = _DisjointSet(node_ids)

    for elem in md.frame_elements.values():
        if getattr(elem, "inactive", False):
            continue
        if elem.node_i in dsu._parent and elem.node_j in dsu._parent:
            dsu.union(elem.node_i, elem.node_j)

    for area in md.area_elements.values():
        if getattr(area, "inactive", False):
            continue
        # Null ("NONE") and opening (void) areas carry no stiffness, so they
        # never tie their nodes into a structural component.
        if getattr(area, "null", False) or getattr(area, "opening", False):
            continue
        present = [nid for nid in area.node_ids if nid in dsu._parent]
        for nid in present[1:]:
            dsu.union(present[0], nid)

    # Only supported constraint definitions (a global-coordinate BODY,
    # Z-axis diaphragms) tie their joints together — an unsupported EQUAL /
    # WELD / X- or Y-axis diaphragm assignment is not applied, so it must not
    # merge components.
    for tie_nodes, _dofs in _constraint_ties(md):
        present = [nid for nid in tie_nodes if nid in dsu._parent]
        for nid in present[1:]:
            dsu.union(present[0], nid)

    # A two-joint link ties its end I to its end J (a grounded link has an
    # empty ``node_j`` and is skipped by the ``in dsu._parent`` guard).
    # Normalise both spellings: the raw SAPModelData stores
    # ``link_connectivity``, a processed MeshModel stores ``links``.
    link_elements = list(getattr(md, "link_connectivity", None) or [])
    link_elements.extend(getattr(md, "links", None) or [])
    for link in link_elements:
        if link.node_i in dsu._parent and link.node_j in dsu._parent:
            dsu.union(link.node_i, link.node_j)

    buckets: dict[Any, list[str]] = defaultdict(list)
    for nid in node_ids:
        buckets[dsu.find(nid)].append(nid)

    components: list[dict[str, Any]] = []
    for nids in buckets.values():
        nset = set(nids)
        frames = [
            eid
            for eid, elem in md.frame_elements.items()
            if not getattr(elem, "inactive", False) and elem.node_i in nset
        ]
        areas = [
            aid
            for aid, area in md.area_elements.items()
            if not getattr(area, "inactive", False)
            and not getattr(area, "null", False)
            and not getattr(area, "opening", False)
            and all(n in nset for n in area.node_ids)
        ]
        restrained = [nid for nid in nids if nid in (getattr(md, "restraints", None) or {})]
        components.append(
            {
                "kind": _component_kind(len(frames), len(areas)),
                "n_nodes": len(nids),
                "n_frames": len(frames),
                "n_areas": len(areas),
                "n_restrained_nodes": len(restrained),
                "is_supported": bool(restrained),
                "nodes": nids,
                "frames": frames,
            }
        )

    components.sort(key=lambda c: (c["n_nodes"], c["n_frames"]), reverse=True)
    return components


def _constraint_dofs(con: Any) -> list[bool]:
    """Which of the six global DOFs a *supported* constraint couples (``True`` = tied).

    A global-coordinate ``BODY`` ties all six DOFs (a rigid body).  A Z-axis
    ``DIAPHRAGM`` couples the in-plane DOFs (UX, UY, RZ) and leaves the
    remaining DOFs free.  Any other definition — including an unsupported one
    the toolkit does not apply — ties nothing, because the builder never
    reproduces it.
    """
    if con is None or not _constraint_is_supported(con):
        return [False] * 6
    ctype = str(getattr(con, "constraint_type", "") or "").upper()
    if ctype == "BODY":
        return _body_dof_flags(con)
    if ctype == "DIAPHRAGM":
        return [True, True, False, False, False, True]
    return [False] * 6


def _constraint_ties(md: Any) -> list[tuple[list[str], list[bool]]]:
    """``(node_ids, dof_flags)`` for every supported joint-constraint tie.

    The single spelling both :func:`connected_components` (which unions the
    member nodes) and :func:`_node_dof_stiffness` (which ties the DOFs)
    consume, so a raw definition and its resolved mesh form can never drift
    apart.  A raw ``SAPModelData`` carries ``constraints`` +
    ``constraint_assignments`` (a global-coordinate ``BODY`` ties all six DOFs,
    a Z-axis ``DIAPHRAGM`` the in-plane UX/UY/RZ); a processed ``MeshModel``
    carries the Preprocessor's resolved ``rigid_body_components`` (with their
    per-constraint enabled-DOF list) and ``diaphragm_components`` (in-plane
    UX/UY/RZ).  Unsupported definitions are dropped by
    :func:`_constraint_is_supported` and never appear in the resolved lists.

    Args:
        md: Parsed model data (``SAPModelData`` or ``MeshModel``).

    Returns:
        ``(node_ids, dof_flags)`` per tie, ``dof_flags`` the six ``[UX, UY, UZ,
        RX, RY, RZ]`` enabled flags.
    """
    ties: list[tuple[list[str], list[bool]]] = []
    constraints = getattr(md, "constraints", None) or {}
    by_group: dict[str, list[str]] = defaultdict(list)
    for nid, cname in (getattr(md, "constraint_assignments", None) or {}).items():
        con = constraints.get(cname)
        if con is not None and _constraint_is_supported(con):
            by_group[cname].append(nid)
    for cname, node_ids in by_group.items():
        ties.append((node_ids, _constraint_dofs(constraints[cname])))
    for _name, node_ids, dofs in getattr(md, "rigid_body_components", None) or []:
        ties.append((list(node_ids), [bool(d) for d in dofs]))
    for _z, node_ids in getattr(md, "diaphragm_components", None) or []:
        ties.append((list(node_ids), [True, True, False, False, False, True]))
    return ties


# ── Shell / link local-to-global mapping helpers for the DOF census ──

#: Thick shell elements (MITC) that carry Hughes–Brezzi drilling rotation.
_THICK_SHELL_ELEMENTS = frozenset({"ShellMITC4", "ASDShellQ4", "ASDShellT3"})
#: Thin shell elements (DKT) whose drilling rotation is a null DOF.
_THIN_SHELL_ELEMENTS = frozenset({"ShellDKGQ", "ShellDKGT", "ShellNLDKGQ", "ShellNLDKGT"})


def _area_shell_supplies_drilling(sec, props, is_layered: bool) -> Optional[bool]:
    """Whether an area's resolved shell element carries drilling rotation.

    Returns ``True`` for a thick (MITC) shell, ``False`` for a thin (DKT)
    shell, and ``None`` for a loads-only area (no shell element, hence no shell
    stiffness).  Mirrors ``shell_families.resolved_shell_element`` /
    ``shell_family`` without a cross-subpackage import — this module stays
    OpenSees-free.
    """
    if sec is None:
        return None
    explicit = getattr(props, "element_type", None) if props is not None else "auto"
    if explicit is None:
        return None  # loads-only area
    if explicit in _THICK_SHELL_ELEMENTS:
        return True
    if explicit in _THIN_SHELL_ELEMENTS:
        return False
    if is_layered:
        return False  # the nonlinear DKT family is thin
    st = (getattr(sec, "shell_type", None) or "").lower()
    return "thick" in st


def _area_normal(area, nodes) -> Optional[Any]:
    """Unit normal of an area's corners, or ``None`` when unresolved."""
    pts = []
    for nid in getattr(area, "node_ids", None) or []:
        nd = nodes.get(nid)
        if nd is None:
            return None
        pts.append((nd.x, nd.y, nd.z))
    return polygon_unit_normal(pts)


def _link_dof_to_global(link, nodes) -> Optional[list[list[int]]]:
    """Map a link's six local DOFs to the global DOF indices each supplies.

    Local DOFs 1–3 are translations along the link's ``(vx, vy, vz)`` axes and
    DOFs 4–6 the rotations about them; each maps to the global translation /
    rotation DOFs whose corresponding axis has a nonzero component.  Returns
    ``None`` when the orientation is unresolved — the caller then falls back to
    the identity mapping, which preserves the axis-aligned behaviour (an
    X-aligned axial link supplies global X stiffness).
    """
    orient = link_orientation(link, nodes)
    if orient is None:
        return None
    vx, vy, vz = orient
    mapping: list[list[int]] = []
    for axis in (vx, vy, vz):
        mapping.append([j for j in range(3) if abs(axis[j]) > 1e-9])
    for axis in (vx, vy, vz):
        mapping.append([j + 3 for j in range(3) if abs(axis[j]) > 1e-9])
    return mapping


def _node_dof_stiffness(md: Any) -> dict[str, list[bool]]:
    """Per-node six-DOF stiffness census (``True`` = some source supplies stiffness).

    DOF order is ``U1..R3`` (indices 0..5).  A frame element supplies all six
    DOFs; a shell supplies the three translations and the two bending rotations
    — a **thick** MITC shell also carries its Hughes–Brezzi drilling rotation,
    while a **thin** DKT shell leaves the drilling (about the area's local
    normal) null; a link supplies the global DOFs its local ``fixed``/``ke``
    directions map onto (an X-aligned axial link supplies global X); a joint
    spring supplies its nonzero stiffness components; a supported ``BODY``
    constraint ties its authored DOFs, a Z-axis ``DIAPHRAGM`` the in-plane
    DOFs.  Member-end *frame releases* are not subtracted — they are authored
    in member-local axes, which a static census cannot map to global DOFs
    without the element orientation — so a node whose only rotational stiffness
    comes from a released member end is *under*-reported (a missed mechanism),
    never over-reported.

    Mirrors SAP2000's "active vs null degree-of-freedom" classification: a DOF
    with no contributor here is a null DOF the OpenSees domain leaves free.
    """
    nodes = getattr(md, "nodes", None) or {}
    stiff: dict[str, list[bool]] = {nid: [False] * 6 for nid in nodes}

    for nid, r in (getattr(md, "restraints", None) or {}).items():
        if nid not in stiff:
            continue
        for i, flag in enumerate((getattr(r, "dofs", None) or [])[:6]):
            if flag:
                stiff[nid][i] = True

    for elem in (getattr(md, "frame_elements", None) or {}).values():
        if getattr(elem, "inactive", False):
            continue
        for nid in (getattr(elem, "node_i", None), getattr(elem, "node_j", None)):
            if nid in stiff:
                stiff[nid] = [True] * 6

    area_assignments = getattr(md, "area_assignments", None) or {}
    area_props = getattr(md, "area_element_properties", None) or {}
    layered = getattr(md, "layered_shell_sections", None) or {}
    sections = getattr(md, "sections", None) or {}
    for aid, area in (getattr(md, "area_elements", None) or {}).items():
        if getattr(area, "inactive", False):
            continue
        if getattr(area, "null", False) or getattr(area, "opening", False):
            continue
        sec_name = area_assignments.get(aid, "")
        sec = sections.get(sec_name)
        if sec is None:
            continue  # no section → no shell stiffness (mirrors the builder)
        drilling = _area_shell_supplies_drilling(sec, area_props.get(aid), sec_name in layered)
        if drilling is None:
            continue  # loads-only area (mass but no shell stiffness)
        for nid in getattr(area, "node_ids", None) or []:
            if nid not in stiff:
                continue
            for i in (0, 1, 2):
                stiff[nid][i] = True
            if drilling:
                # Thick (MITC) shells carry Hughes–Brezzi drilling, so all
                # three rotations are supplied — index 5 is not automatically
                # null.
                for i in (3, 4, 5):
                    stiff[nid][i] = True
            else:
                # Thin (DKT) shells leave the drilling rotation (about the
                # local normal) null.  Mark the two bending rotations only;
                # when the normal cannot be resolved, conservatively fall back
                # to the legacy horizontal-shell assumption (R3 = index 5).
                drill_idx = 5
                normal = _area_normal(area, nodes)
                if normal is not None:
                    drill_idx = int(np.argmax(np.abs(normal))) + 3
                for i in (3, 4, 5):
                    if i != drill_idx:
                        stiff[nid][i] = True

    link_props = getattr(md, "link_properties", None) or {}
    link_assigns = getattr(md, "link_assignments", None) or {}
    link_elements = list(getattr(md, "link_connectivity", None) or [])
    link_elements.extend(getattr(md, "links", None) or [])
    for link in link_elements:
        prop = link_props.get(link_assigns.get(getattr(link, "link_id", "")))
        if prop is None:
            continue
        fixed = getattr(prop, "fixed", None) or [False] * 6
        ke = getattr(prop, "ke", None) or [0.0] * 6
        # Link DOFs are authored in the link's local axes (1..3 translations,
        # 4..6 rotations); map each to the global DOFs it supplies so a
        # non-axis-aligned link's axial (local-1) stiffness lands on the right
        # global translation rather than always global X.  An unresolved
        # orientation falls back to the identity (axis-aligned) mapping.
        dof_map = _link_dof_to_global(link, nodes)
        for nid in (getattr(link, "node_i", None), getattr(link, "node_j", None)):
            if not nid or nid not in stiff:
                continue
            for i in range(6):
                if fixed[i] or (ke[i] or 0.0) > 0.0:
                    targets = dof_map[i] if dof_map is not None else [i]
                    for g in targets:
                        stiff[nid][g] = True

    for js in getattr(md, "joint_springs", None) or []:
        nid = getattr(js, "node_id", None)
        if nid not in stiff:
            continue
        for i, k in enumerate((getattr(js, "stiffness", None) or [])[:6]):
            if k:
                stiff[nid][i] = True

    # Resolved nodal springs (``MeshModel.point_springs`` — SAFE soil supports
    # folded into one ``NodalSpring`` per node).  A SAFE ``SAPModelData`` stores
    # ``point_springs`` as a *name → PointSpring* dict instead, whose keys have
    # no ``node_id`` and are skipped here (the ``point_spring_assignments``
    # mapping is not resolved in this static census).
    for ps in getattr(md, "point_springs", None) or []:
        nid = getattr(ps, "node_id", None)
        if nid not in stiff:
            continue
        for i, k in enumerate((getattr(ps, "stiffness", None) or [])[:6]):
            if k:
                stiff[nid][i] = True

    for tie_nodes, dofs in _constraint_ties(md):
        for nid in tie_nodes:
            if nid in stiff:
                for i, tied in enumerate(dofs):
                    if tied:
                        stiff[nid][i] = True

    return stiff


def link_release_mechanisms(md: Any) -> list[dict[str, Any]]:
    """Nodes left with a free DOF because a link *releases* it — a mechanism.

    A SAP2000 "rigid" link is often authored with its translations ``Fixed`` and
    its rotations ``Free`` (``RotKE=0``) — a pin.  The builder emits such a link
    as a ``twoNodeLink`` with translational springs only, so a node connected to
    the structure **only** through that link has its rotational DOFs with no
    stiffness anywhere: a mechanism that makes the stiffness matrix singular
    (the ``matrix singular U(i,i)=0`` / diverging-residual failure).  This is the
    link analogue of the shell-only-base drilling mechanism, and of SAP2000's
    "null degree of freedom" concept.

    A released DOF is only reported when **neither** endpoint node has any other
    stiffness in that DOF (a frame member, another link, a spring, a restraint
    or a constraint) — a node whose rotation is supplied elsewhere is fine.

    Args:
        md: Parsed model data (``SAPModelData`` or ``MeshModel``).

    Returns:
        One dict per offending node: ``node_id``, ``coord``, ``dofs`` (labels),
        ``links`` (the link ids releasing them) and ``link_prop`` (the property
        name), sorted by node id.
    """
    stiff = _node_dof_stiffness(md)
    nodes = getattr(md, "nodes", None) or {}
    link_props = getattr(md, "link_properties", None) or {}
    link_assigns = getattr(md, "link_assignments", None) or {}
    link_elements = list(getattr(md, "link_connectivity", None) or [])
    link_elements.extend(getattr(md, "links", None) or [])

    released_by: dict[tuple[str, int], set[str]] = {}
    prop_names: dict[tuple[str, int], str] = {}
    for link in link_elements:
        prop = link_props.get(link_assigns.get(getattr(link, "link_id", "")))
        if prop is None:
            continue
        fixed = getattr(prop, "fixed", None) or [False] * 6
        ke = getattr(prop, "ke", None) or [0.0] * 6
        # ``released`` holds *local* DOF indices; map them to the global DOFs
        # the stiffness census covers so a released local DOF is matched
        # against the right global free-DOF mask.
        released = [i for i in range(6) if not fixed[i] and (ke[i] or 0.0) <= 0.0]
        if not released:
            continue
        dof_map = _link_dof_to_global(link, nodes)
        for nid in (getattr(link, "node_i", None), getattr(link, "node_j", None)):
            if not nid or nid not in stiff:
                continue
            for i in released:
                targets = dof_map[i] if dof_map is not None else [i]
                for g in targets:
                    if not stiff[nid][g]:
                        key = (nid, g)
                        released_by.setdefault(key, set()).add(getattr(link, "link_id", "?"))
                        prop_names.setdefault(key, getattr(prop, "name", "?"))

    by_node: dict[str, set[int]] = {}
    for nid, dof in released_by:
        by_node.setdefault(nid, set()).add(dof)

    findings: list[dict[str, Any]] = []
    for nid in sorted(by_node):
        dofs = sorted(by_node[nid])
        links = sorted({lid for i in dofs for lid in released_by.get((nid, i), set())})
        nd = nodes.get(nid)
        findings.append(
            {
                "node_id": nid,
                "coord": (nd.x, nd.y, nd.z) if nd is not None else None,
                "dofs": [LINK_DOF_ORDER[i] for i in dofs],
                "links": links,
                "link_prop": prop_names.get((nid, dofs[0]), "?"),
            }
        )
    return findings


def check_model_connectivity(
    md: SAPModelData,
    tol: float = 1e-6,
) -> dict[str, Any]:
    """Pre-build connectivity check on parsed SAP2000 data.

    Call **before** creating a builder to detect model issues that
    will cause a singular stiffness matrix.

    Args:
        md: Parsed model data from ``parser.get_model_data()``.
        tol: Coordinate tolerance for duplicate-node detection.

    Returns:
        Dict with keys ``orphan_nodes``, ``shell_only_base_nodes``,
        ``duplicate_coords``, ``zero_area_sections``, ``n_components``,
        ``components``, ``floating_components``, ``n_structural_components``,
        ``structural_components``, ``link_release_mechanisms`` and ``summary``.
    """
    report: dict[str, Any] = {}

    # ── Orphan nodes ───────────────────────────────────────────────
    frame_nodes: set = set()
    area_nodes: set = set()
    for e in md.frame_elements.values():
        frame_nodes.add(e.node_i)
        frame_nodes.add(e.node_j)
    for a in md.area_elements.values():
        area_nodes.update(a.node_ids)
    all_connected = frame_nodes | area_nodes
    # A node is *not* an orphan when it reaches the structure through a
    # constraint, a link or a joint spring — a load on a ``BODY`` / diaphragm
    # member, a link endpoint or a spring node is connected even though no
    # frame or area references it (the Dolphin mooring-dolphin's bollard /
    # deck points are tied into ``BODY2`` this way).  A *supported* constraint
    # (see :func:`_constraint_is_supported`) exempts its members only when the
    # group reaches a structural node or a support — directly, or transitively
    # through links / other constraints — so an isolated constraint-only group
    # and any unsupported assignment must remain detectable.
    all_connected.update(_constraint_nodes_connected(md))
    for link in getattr(md, "link_connectivity", None) or []:
        all_connected.add(getattr(link, "node_i", ""))
        all_connected.add(getattr(link, "node_j", ""))
    for spring in getattr(md, "joint_springs", None) or []:
        all_connected.add(getattr(spring, "node_id", ""))
    orphans = [
        {"node_id": nid, "coord": (nd.x, nd.y, nd.z)}
        for nid, nd in md.nodes.items()
        if nid not in all_connected
    ]
    report["orphan_nodes"] = orphans

    # ── Shell-only base nodes ─────────────────────────────────────
    shell_only: list = []
    if md.nodes:
        min_z = min(nd.z for nd in md.nodes.values())
        base_ids = {nid for nid, nd in md.nodes.items() if abs(nd.z - min_z) < 0.01}
        base_frame_conn = set()
        for e in md.frame_elements.values():
            if e.node_i in base_ids:
                base_frame_conn.add(e.node_i)
            if e.node_j in base_ids:
                base_frame_conn.add(e.node_j)
        shell_only = [
            {
                "node_id": nid,
                "restraint": str(md.restraints.get(nid, "none")),
                "coord": (md.nodes[nid].x, md.nodes[nid].y, md.nodes[nid].z),
            }
            for nid in sorted(base_ids - base_frame_conn)
            if nid in area_nodes and nid not in base_frame_conn
        ]
        report["shell_only_base_nodes"] = shell_only
    else:
        report["shell_only_base_nodes"] = []

    # ── Duplicate coordinate nodes ─────────────────────────────────
    coord_map: dict[tuple, list] = defaultdict(list)
    for nid, nd in md.nodes.items():
        key = (round(nd.x / tol), round(nd.y / tol), round(nd.z / tol))
        coord_map[key].append(nid)
    dupes = [
        {"coord": (k[0] * tol, k[1] * tol, k[2] * tol), "node_ids": v}
        for k, v in coord_map.items()
        if len(v) > 1
    ]
    report["duplicate_coords"] = dupes

    # ── Zero-area sections ─────────────────────────────────────────
    zero_secs = []
    for sn, s in md.sections.items():
        if isinstance(s, ShellSection):
            if s.thickness <= 0:
                zero_secs.append(
                    {
                        "name": sn,
                        "type": "ShellSection",
                        "thickness": s.thickness,
                    }
                )
        elif (getattr(s, "A", None) or 0) == 0.0:
            zero_secs.append(
                {
                    "name": sn,
                    "type": type(s).__name__,
                    "thickness": getattr(s, "thickness", 0),
                }
            )
    report["zero_area_sections"] = zero_secs

    # ── Connected components / floating sub-structures ─────────────
    components = connected_components(md)
    floating = [
        comp
        for comp in components
        if not comp["is_supported"] and (comp["n_frames"] + comp["n_areas"]) > 0
    ]
    structural = [comp for comp in components if comp["n_frames"] + comp["n_areas"] > 0]
    report["n_components"] = len(components)
    report["components"] = components
    report["floating_components"] = floating
    report["n_structural_components"] = len(structural)
    report["structural_components"] = structural

    # ── Link-released DOF mechanisms ────────────────────────────────
    link_mech = link_release_mechanisms(md)
    report["link_release_mechanisms"] = link_mech

    # ── Summary ────────────────────────────────────────────────────
    report["summary"] = (
        f"Nodes: {len(md.nodes)} | Frames: {len(md.frame_elements)} | "
        f"Areas: {len(md.area_elements)} | "
        f"Orphans: {len(orphans)} | "
        f"Shell-only base: {len(shell_only)} | "
        f"Duplicate coords: {len(dupes)} | "
        f"Zero-area sections: {len(zero_secs)} | "
        f"Link-released DOFs: {len(link_mech)} | "
        f"Components: {len(components)} | "
        f"Floating components: {len(floating)}"
    )
    return report


# ═══════════════════════════════════════════════════════════════════
# Post-mesh connectivity check (the processed MeshModel)
# ═══════════════════════════════════════════════════════════════════


def null_dof_nodes(md: Any) -> list[dict[str, Any]]:
    """Nodes with a DOF no element / restraint / link / spring / constraint supplies.

    The generalisation of :func:`link_release_mechanisms`: instead of only the
    DOFs a *link* releases, report every node DOF with no stiffness contributor
    — a thin shell's drilling rotation (about the area's local normal, which
    ``ShellDKGQ``/``ShellDKGT`` do not carry — ``ShellMITC4``/``ASDShellQ4``
    do), a member-end release, a missing support, a link-only pin.  Each is a
    null DOF that makes the stiffness matrix singular (or near-singular,
    surfacing as a diverging solver).

    Args:
        md: Parsed model data (``SAPModelData`` or ``MeshModel``).

    Returns:
        One dict per offending node — ``node_id``, ``coord``, ``dofs`` (labels)
        — sorted by node id.
    """
    stiff = _node_dof_stiffness(md)
    nodes = getattr(md, "nodes", None) or {}
    findings: list[dict[str, Any]] = []
    for nid in sorted(stiff):
        free = [LINK_DOF_ORDER[i] for i, flag in enumerate(stiff[nid]) if not flag]
        if not free:
            continue
        nd = nodes.get(nid)
        findings.append(
            {
                "node_id": nid,
                "coord": (nd.x, nd.y, nd.z) if nd is not None else None,
                "dofs": free,
            }
        )
    return findings


def check_mesh_connectivity(mesh: Any) -> dict[str, Any]:
    """Post-mesh connectivity check on the processed ``MeshModel``.

    The mesh-stage analogue of :func:`check_model_connectivity`: after the
    Preprocessor has split / meshed the model, the raw-model findings have
    changed shape — orphan nodes are *removed* into ``MeshModel.orphan_nodes``,
    and meshing can merge previously-floating sub-structures.  This check
    reports the findings that survive onto the topology the solver actually
    analyses, plus the one capability the raw check cannot offer — a
    **null-DOF census** (:func:`null_dof_nodes`) — which names the free DOFs
    that make the stiffness matrix singular.

    Args:
        mesh: The processed :class:`~fea_toolkit.model.mesh_model.MeshModel`.

    Returns:
        Dict with keys ``orphan_nodes``, ``components``, ``n_components``,
        ``floating_components``, ``link_release_mechanisms``,
        ``null_dof_nodes`` and ``summary``.
    """
    report: dict[str, Any] = {}

    # Orphan nodes the Preprocessor removed (kept for display only, never
    # emitted into the OpenSees domain).
    orphans = [
        {"node_id": nid, "coord": (nd.x, nd.y, nd.z)}
        for nid, nd in (getattr(mesh, "orphan_nodes", None) or {}).items()
    ]
    report["orphan_nodes"] = orphans

    components = connected_components(mesh)
    floating = [
        comp
        for comp in components
        if not comp["is_supported"] and (comp["n_frames"] + comp["n_areas"]) > 0
    ]
    report["components"] = components
    report["n_components"] = len(components)
    report["floating_components"] = floating

    link_mech = link_release_mechanisms(mesh)
    report["link_release_mechanisms"] = link_mech

    null_dofs = null_dof_nodes(mesh)
    report["null_dof_nodes"] = null_dofs

    report["summary"] = (
        f"Nodes: {len(mesh.nodes)} | Frames: {len(mesh.frame_elements)} | "
        f"Areas: {len(mesh.area_elements)} | "
        f"Orphans (removed): {len(orphans)} | "
        f"Components: {len(components)} | "
        f"Floating components: {len(floating)} | "
        f"Link-released DOFs: {len(link_mech)} | "
        f"Null-DOF nodes: {len(null_dofs)}"
    )
    return report


# ═══════════════════════════════════════════════════════════════════
# Brace buckling check
# ═══════════════════════════════════════════════════════════════════


def check_brace_buckling(
    md: "SAPModelData",
    brace_ids: Optional[set] = None,
    K: float = 1.0,
    axial_demand: Optional[dict[str, float]] = None,
    print_results: bool = True,
) -> dict[str, dict[str, float]]:
    """Check selected braces against Euler buckling.

    Computes P_cr = π²EI₂₂/(KL)² for each brace and optionally
    compares against provided axial demand.

    Args:
        md: The parsed model data.
        brace_ids: Set of element IDs to check.  Defaults to empty set.
        K: Effective length factor (default 1.0 — pinned-pinned).
        axial_demand: ``{elem_id: axial_force_N}`` dict with estimated
            compressive demand (e.g. from a prior linear static analysis).
            If provided, the demand/capacity ratio is reported.
        print_results: If True, print a summary table.

    Returns:
        ``{elem_id: {'P_cr': ..., 'P_demand': ..., 'ratio': ...,
        'slenderness': ..., 'length': ..., 'section': ...,
        'A': ..., 'I22': ...}}`` dict.

        ``A`` and ``I22`` are the *effective* values used in the
        ``P_cr``/``Slenderness`` computations (``I33`` used as the
        minor-axis fallback when ``I22`` is non-positive, ``A`` clamped
        to ``1e-4``).  Report consumers should use these returned values
        rather than re-deriving fallbacks from the section.

    Warns:
        UserWarning: If any checked section has no positive cross-sectional
                area (``A``).  The fabricated ``A``/``Slenderness`` values are
                flagged because they are not physical and could be misread
                downstream (e.g. as a real stocky-member slenderness).
    """
    if not brace_ids:
        if print_results:
            print("No brace IDs provided.")
        return {}

    elements = md.frame_elements
    assignments = md.frame_assignments

    results: dict[str, dict[str, float]] = {}
    missing_a_sections: dict[str, list] = {}  # sec_name -> [elem_id, ...]
    for eid in brace_ids:
        elem = elements.get(eid)
        if elem is None:
            continue
        sec_name = assignments.get(eid) if assignments else None
        if not sec_name or sec_name not in md.sections:
            continue
        sec = md.sections[sec_name]
        mat = md.materials.get(sec.material)
        if mat is None:
            continue

        ni = md.nodes.get(elem.node_i)
        nj = md.nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
        if L < 1e-12:
            continue

        # E_mod is guaranteed non-None by SAPModelData.apply_material_defaults(),
        # but manually-constructed fixtures may still have it as None.
        from ..utils import DEFAULT_E_S_PA

        E = mat.E_mod if (mat.E_mod or 0) > 0 else DEFAULT_E_S_PA
        I22 = (sec.I22 or 0) if (sec.I22 or 0) > 0 else (sec.I33 or 0)
        A = (sec.A or 0) if (sec.A or 0) > 0 else 1e-4
        a_missing = (sec.A or 0) <= 0

        # Skip elements with no positive moment of inertia — fabricating
        # a zero-based buckling result is misleading (division by zero
        # later in slenderness and ratio).  A is clamped to 1e-4 above,
        # so we only need to guard I22.
        if I22 <= 0:
            continue

        P_cr = (math.pi**2 * E * I22) / ((K * L) ** 2)
        r = math.sqrt(I22 / A)
        slenderness = (K * L) / r if r > 0 else float("inf")

        demand = axial_demand.get(eid, 0.0) if axial_demand else 0.0
        ratio = demand / P_cr if P_cr > 0 else float("inf")

        results[eid] = {
            "P_cr": P_cr,
            "P_demand": demand,
            "ratio": ratio,
            "slenderness": slenderness,
            "length": L,
            "section": sec_name,
            "A": A,
            "I22": I22,
        }
        # Only braces that actually produced a result row can leak a
        # fabricated A/slenderness into the report, so track those.
        if a_missing:
            missing_a_sections.setdefault(sec_name, []).append(eid)

    if missing_a_sections:
        affected = ", ".join(
            f"'{s}' (elements: {', '.join(sorted(ids))})"
            for s, ids in sorted(missing_a_sections.items())
        )
        warnings.warn(
            f"Brace buckling: {len(missing_a_sections)} section(s) have no positive "
            f"cross-sectional area: {affected}. The reported A and Slenderness for "
            "these braces are fabricated (A clamped to 1e-4) and are NOT physical; "
            "P_cr is unaffected, but check the section data before relying on the "
            "slenderness/area columns.",
            UserWarning,
        )

    if print_results and results:
        force_unit = md.units.get("F", "N")
        print(f"\n── Euler buckling check (K={K}) ──")
        header = (
            f"  {'ID':>12} {'Section':>20} {'L (m)':>8} {'λ':>8} {'P_cr (' + force_unit + ')':>14}"
        )
        if axial_demand:
            header += f" {'P_dem (' + force_unit + ')':>14} {'Ratio':>8}"
        print(header)
        print("  " + "-" * len(header))
        for eid, r in sorted(results.items()):
            line = (
                f"  {eid:>12} {r['section']:>20} {r['length']:8.3f} "
                f"{r['slenderness']:8.1f} {r['P_cr']:10.1f}"
            )
            if axial_demand:
                line += f" {r['P_demand']:10.1f} {r['ratio']:8.3f}"
            print(line)
        if axial_demand:
            n_critical = sum(1 for r in results.values() if r["ratio"] > 0.5)
            if n_critical:
                print(f"\n  ⚠ {n_critical} brace(s) with demand > 50% of P_cr")
            else:
                print("\n  ✅ All braces with demand < 50% of P_cr")
    return results


# ═══════════════════════════════════════════════════════════════════
# Brace buckling table (auto-detect + report)
# ═══════════════════════════════════════════════════════════════════


def brace_buckling_check(md: "SAPModelData", n_longest: int = 2, K: float = 1.0) -> "DataFrame":
    """Identify the longest braces and compute their Euler buckling capacity.

    Braces are identified by their section shape (Pipe, Angle, Double Angle,
    Tee, or Channel).  For each brace, the Euler buckling load is:

        P_cr = π² E I_22 / (K L)²

    where I_22 is the minor-axis moment of inertia, L is the element length,
    and K is the effective length factor.

    This is the DataFrame variant of :func:`check_brace_buckling` (which
    takes explicit brace IDs and returns a dict).  It auto-detects braces by
    section shape, delegates the P_cr computation to the shared engine, and
    reports the *n_longest* members.

    Args:
        md: The parsed SAPModelData.
        n_longest: Number of longest braces to report (default 2).
        K: Effective length factor (default 1.0 — pinned-pinned).

    Returns:
        DataFrame with columns: ``Element`` (SAP2000 frame ID),
        ``Section``, ``Shape``, ``Material``,
        ``Length ({lu})`` (with the model's length unit),
        ``A ({lu}²)`` (cross-section area),
        ``I22 ({lu}⁴)`` (minor-axis second moment),
        ``Slenderness`` (λ = KL/r), and
        ``P_cr ({fu})`` (Euler buckling load, in force units).

        When no brace sections are found in the model, returns a
        single-column DataFrame containing only ``Note``.
    """
    import pandas as pd

    from fea_toolkit.model.sap_data import (
        AngleSection,
        ChannelSection,
        DoubleAngleSection,
        PipeSection,
        TeeSection,
    )

    brace_shape_types = (
        PipeSection,
        AngleSection,
        DoubleAngleSection,
        TeeSection,
        ChannelSection,
    )
    fu = md.units.get("F", "N")
    lu = md.units.get("L", "m")

    # Auto-identify brace frame IDs by section shape
    brace_ids: set = set()
    for eid, elem in md.frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        sec_name = md.frame_assignments.get(eid)
        if not sec_name or sec_name not in md.sections:
            continue
        if isinstance(md.sections[sec_name], brace_shape_types):
            brace_ids.add(eid)

    # Delegate the Euler computation to the shared engine
    engine = check_brace_buckling(md, brace_ids=brace_ids, K=K, print_results=False)

    rows = []
    for eid in sorted(engine):
        r = engine[eid]
        sec = md.sections[r["section"]]
        rows.append(
            {
                "Element": eid,
                "Section": r["section"],
                "Shape": type(sec).__name__.replace("Section", ""),
                "Material": sec.material,
                f"Length ({lu})": round(r["length"], 3),
                # Effective values returned by the engine — identical to the
                # A/I22 used in the P_cr and Slenderness columns above.
                f"A ({lu}²)": round(r["A"], 6),
                f"I22 ({lu}⁴)": round(r["I22"], 8),
                "Slenderness": round(r["slenderness"], 1),
                f"P_cr ({fu})": round(r["P_cr"], 0),
            }
        )

    if not rows:
        return pd.DataFrame({"Note": ["No brace sections found in model."]})

    df = pd.DataFrame(rows)
    df = df.sort_values(f"Length ({lu})", ascending=False).head(n_longest).reset_index(drop=True)
    return df


# ═══════════════════════════════════════════════════════════════════
# Self-weight consistency check
# ═══════════════════════════════════════════════════════════════════


def _frame_wmod(md: "SAPModelData", sec_name: str) -> float:
    """A frame section's ``WMod`` modifier (default 1.0; explicit 0.0 kept)."""
    sec = md.sections.get(sec_name)
    if sec is None:
        return 1.0
    wmod = (getattr(sec, "modifiers", {}) or {}).get("WMod")
    return 1.0 if wmod is None else float(wmod)


def _analysis_self_weight(md: "SAPModelData", takeoff) -> float:
    """Expected *analysis* self-weight: frame weight × ``WMod`` + area weight.

    The shared takeoff (:func:`~fea_toolkit.model.quantities.model_quantities`)
    computes the geometric weight (``A·unit_weight·L`` per frame) for the BOM /
    report pipeline, which must stay unmodified.  The builders' *applied*
    self-weight scales each frame by its section's ``WMod`` modifier, so the
    consistency check's *expected* side applies the same scaling (default 1.0,
    an explicit 0.0 preserved); area self-weight carries no ``WMod`` and is
    taken as-is.
    """
    total = 0.0
    for row in takeoff.rows:
        weight = row.weight
        if row.kind == "frame":
            weight *= _frame_wmod(md, row.section)
        total += weight
    return total


def check_self_weight_consistency(
    md: "SAPModelData",
    load_totals: Optional[dict[str, dict[str, float]]] = None,
    atol: Optional[float] = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Compare applied self-weight loads against expected values.

    Args:
        md: The parsed model data (used for frame/area geometry).
        load_totals: Dict of ``{pattern_name: {fx, fy, fz, mx, my, mz}}``
            from a builder's ``load_totals`` attribute.  If None, only the
            geometry-based expected total is computed.
        atol: Absolute tolerance for the check.  Defaults to 1% of
            expected.
        verbose: If True, print a summary.

    Returns:
        Dict with keys ``expected``, ``applied``, ``discrepancy``,
        ``passed``, ``tolerance``, ``by_section`` (expected weight per
        section) and ``by_material`` (the same weight grouped by each
        section's material).
    """
    # ── Compute expected self-weight from geometry ──
    # Derived from the shared takeoff aggregator (``model/quantities.py``),
    # which uses the same weight convention as ``self_weight.py`` and the
    # report pipeline — a frame weighs ``A·unit_weight·L``, an area weighs
    # ``net_area·thickness·unit_weight`` (true 3-D polygon area, so a
    # vertical wall is not silently dropped as a ~0 x/y projection).
    from .quantities import model_quantities

    takeoff = model_quantities(md)
    # The geometric takeoff (by_section / by_material) is the BOM/report figure
    # and stays unmodified; the analysis-consistent expected weight applies the
    # frame sections' WMod (matching the applied self-weight the builders emit).
    expected = _analysis_self_weight(md, takeoff)
    by_section = {name: group.weight for name, group in takeoff.by_section.items()}
    by_material = {name: group.weight for name, group in takeoff.by_material.items()}

    # ── Applied load from load_totals ──
    applied = 0.0
    if load_totals:
        lt_fz = sum(abs(v.get("fz", 0)) for v in load_totals.values())
        applied = lt_fz

    if atol is None:
        atol = 0.01 * max(expected, 1.0)

    discrepancy = abs(expected - applied)
    passed = discrepancy < atol

    if verbose:
        fu = md.units.get("F", "N")
        print(f"  Expected self-weight: {expected:.0f} {fu}")
        print(f"  Applied self-weight:  {applied:.0f} {fu}")
        print(f"  Discrepancy:          {discrepancy:.0f} {fu} (tol={atol:.0f})")
        print(f"  Status:               {'✓ PASS' if passed else '✗ FAIL'}")

    return {
        "expected": expected,
        "applied": applied,
        "discrepancy": discrepancy,
        "passed": passed,
        "tolerance": atol,
        "by_section": by_section,
        "by_material": by_material,
    }


# ═══════════════════════════════════════════════════════════════════
# Plastic hinge length calculations
# ═══════════════════════════════════════════════════════════════════


def compute_hinge_length(
    section: Any,
    elem_length: float,
) -> float:
    """Compute plastic hinge length *Lp* based on section type.

    Follows the same rules as AnalysisBuilder._compute_hinge_length:

    - I/Wide Flange (ISection): Lp = 0.5 * depth
    - Pipe: Lp = 0.5 * outer_diameter
    - Other / unknown: Lp = 0.1 * L

    Args:
        section: The section object (must have ``shape`` attribute).
        elem_length: Element length in consistent units.

    Returns:
        Plastic hinge length.
    """
    from fea_toolkit.model.sap_data import ISection, PipeSection

    if isinstance(section, ISection):
        return 0.5 * section.depth
    elif isinstance(section, PipeSection):
        return 0.5 * section.od
    else:
        return 0.1 * elem_length


def compute_asce41_hinge_length(
    md: "SAPModelData",
    sec_name: str,
    elem_length: float,
) -> float:
    """Plastic hinge length ``L_p`` per ASCE 41-17 §10.8 (model length units).

    Legacy adapter — the canonical unit-aware implementation now lives in
    :func:`fea_toolkit.capacity.asce41.hinge_length`.  This resolves the
    section and its material from the model, converts the material's
    strengths from model units to SI (Pa), and delegates, preserving the
    original ``(md, sec_name, elem_length)`` behaviour for existing callers.
    """
    from types import SimpleNamespace

    from ..capacity.asce41 import hinge_length
    from ..utils import stress_to_si_factor
    from .sap_data import ConcreteRectangularSection

    sec = md.sections.get(sec_name)
    if sec is None:
        return max(0.05, elem_length * 0.1)

    mat = md.materials.get(sec.material)
    if mat is None:
        return max(0.05, elem_length * 0.1)

    units = getattr(md, "units", {}) or {}
    sf = stress_to_si_factor(units)

    def _to_pa(value: float) -> float:
        return (value or 0.0) * sf

    if isinstance(sec, ConcreteRectangularSection):
        concrete = SimpleNamespace(Fc=_to_pa(getattr(mat, "Fc", 0.0)))
        steel = None
    else:
        concrete = None
        steel = SimpleNamespace(Fy=_to_pa(getattr(mat, "Fy", 0.0)))

    return hinge_length(sec, concrete, steel, units, elem_length=elem_length)
