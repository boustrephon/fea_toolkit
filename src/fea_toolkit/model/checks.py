"""Pre-build connectivity and model checks on parsed SAP2000 data.

These functions work on ``SAPModelData`` directly and do NOT require
an OpenSees domain or builder.  They are used by the report pipeline
to detect model issues before running any analysis.
"""

import math
import warnings
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    # Only referenced in the ``"DataFrame"`` string annotation below;
    # pandas stays a lazy (function-local) runtime import.
    import pandas as pd

    DataFrame = pd.DataFrame
else:  # pragma: no cover - runtime branch
    # Runtime-resolvable alias so ``typing.get_type_hints(brace_buckling_check)``
    # succeeds without importing pandas at module load time.
    DataFrame = Any

from .sap_data import (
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

    def _flag(key: str) -> bool:
        value = data.get(key)
        if value is None:
            return True
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value).strip().lower() in ("yes", "true", "1")

    return _flag("UX") and _flag("UY") and _flag("UZ")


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
    for group in _supported_constraint_groups(md).values():
        present = [nid for nid in group if nid in dsu._parent]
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
        ``structural_components`` and ``summary``.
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

    # ── Summary ────────────────────────────────────────────────────
    report["summary"] = (
        f"Nodes: {len(md.nodes)} | Frames: {len(md.frame_elements)} | "
        f"Areas: {len(md.area_elements)} | "
        f"Orphans: {len(orphans)} | "
        f"Shell-only base: {len(shell_only)} | "
        f"Duplicate coords: {len(dupes)} | "
        f"Zero-area sections: {len(zero_secs)} | "
        f"Components: {len(components)} | "
        f"Floating components: {len(floating)}"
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
