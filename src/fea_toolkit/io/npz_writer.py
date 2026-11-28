"""
Unified NPZ writer — assembles model geometry + analysis results into a
single ``.npz`` file following the schema in ``results_schema.py``.

Usage::

    from fea_toolkit.io.npz_writer import write_results_npz

    write_results_npz(
        "results.npz",
        md=model_data,
        static_results={"DEAD": {...}, "SL_X": {...}},
        modal_result={"periods": [...], "mode_shapes": {...}, ...},
        rs_results={"rs_x": {...}, "rs_y": {...}},
    )
"""

import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np

from ..model.sap_data import SAPModelData
from ..model.tree_utils import get_root_parent
from ..utils import force_unit_label, length_unit_label
from .results_schema import (
    SCHEMA_VERSION,
    case_meta_arrays,
    make_ida_key,
    make_pushover_key,
    make_static_key,
    make_transient_key,
    nodal_displacements_have_rotations,
)

if TYPE_CHECKING:
    from ..model.mesh_model import MeshModel


def _collect_geometry(
    md: SAPModelData,
    mesh_model: Optional["MeshModel"] = None,
) -> dict[str, np.ndarray]:
    """Extract model geometry arrays from SAPModelData.

    When *mesh_model* is provided, its post-processing node tags
    and shell element connectivity are used instead of the raw
    ``SAPModelData`` — this gives correct (split/meshed) shell
    geometry for NPZ files written after the preprocessor has run.

    Args:
        md: Parsed SAP2000 model data.
        mesh_model: Optional MeshModel with post-processed topology.
            When provided, uses ``mesh_model.nodes``,
            ``mesh_model.frame_elements``,
            ``mesh_model.area_elements``,
            ``mesh_model.frame_assignments``, and
            ``mesh_model.area_assignments`` for all geometry
            extraction (frames *and* shells).
    """
    arrays: dict[str, np.ndarray] = {}

    # ── Resolve source dicts ──────────────────────────────────────
    # Use MeshModel when available (post-split/mesh topology).
    _nodes = mesh_model.nodes if mesh_model is not None else md.nodes
    _frame_elements = mesh_model.frame_elements if mesh_model is not None else md.frame_elements
    _area_elements = mesh_model.area_elements if mesh_model is not None else md.area_elements
    _frame_assignments = (
        mesh_model.frame_assignments if mesh_model is not None else md.frame_assignments
    )
    _area_assignments = (
        mesh_model.area_assignments if mesh_model is not None else md.area_assignments
    )

    # Nodes
    node_tags = []
    node_sap_ids = []
    node_x, node_y, node_z = [], [], []
    for nid, nd in _nodes.items():
        node_tags.append(nd.node_tag)
        node_sap_ids.append(str(nid))
        node_x.append(nd.x)
        node_y.append(nd.y)
        node_z.append(nd.z)
    arrays["node_tag"] = np.array(node_tags, dtype=int)
    arrays["node_sap_id"] = np.array(node_sap_ids, dtype=str)
    arrays["node_x"] = np.array(node_x, dtype=float)
    arrays["node_y"] = np.array(node_y, dtype=float)
    arrays["node_z"] = np.array(node_z, dtype=float)

    # Frame elements — active only (skip inactive parents)
    frame_eid, frame_sap_id, frame_parent_sap_id, frame_root_sap_id, frame_sec_name = (
        [],
        [],
        [],
        [],
        [],
    )
    frame_ni, frame_nj = [], []
    frame_parent_ni, frame_parent_nj = [], []
    frame_root_ni, frame_root_nj = [], []
    frame_t_start, frame_t_end = [], []

    # Build parent-index lookup for t_start/t_end computation and parent endpoints.
    # Include inactive parents so split children reference the actual interval.
    parent_lookup: dict[str, tuple] = {}  # parent_id -> (t_locations, child_ids)
    parent_endpoints: dict[str, tuple] = {}  # parent_id -> (parent_node_i_tag, parent_node_j_tag)
    for eid, elem in _frame_elements.items():
        if elem.t_locations and elem.child_ids:
            parent_lookup[eid] = (elem.t_locations, elem.child_ids)
        if getattr(elem, "inactive", False):
            # Record parent endpoints for collapse_to_parents visualisation
            p_ni = _nodes.get(elem.node_i)
            p_nj = _nodes.get(elem.node_j)
            if p_ni and p_nj:
                parent_endpoints[eid] = (p_ni.node_tag, p_nj.node_tag)

    for eid, elem in _frame_elements.items():
        if getattr(elem, "inactive", False):
            continue
        ni = _nodes.get(elem.node_i)
        nj = _nodes.get(elem.node_j)
        if ni is None or nj is None:
            continue
        frame_eid.append(len(frame_eid))
        frame_sap_id.append(str(eid))
        frame_parent_sap_id.append(str(elem.parent_id) if elem.parent_id else "")
        root = get_root_parent(eid, _frame_elements)
        frame_root_sap_id.append(str(root) if root and root != eid else "")
        sec = _frame_assignments.get(eid, "")
        frame_sec_name.append(sec)
        frame_ni.append(ni.node_tag)
        frame_nj.append(nj.node_tag)

        # Record parent endpoints for collapse_to_parents visualisation
        pid = elem.parent_id
        if pid and pid in parent_endpoints:
            p_ni_tag, p_nj_tag = parent_endpoints[pid]
            frame_parent_ni.append(p_ni_tag)
            frame_parent_nj.append(p_nj_tag)
        else:
            frame_parent_ni.append(0)
            frame_parent_nj.append(0)

        # Root endpoints for collapse_to_parents visualisation — the ultimate
        # root's node tags (not the immediate parent's), so grandchildren
        # collapse in root-axis order.
        root = get_root_parent(eid, _frame_elements)
        if root and root != eid:
            root_elem = _frame_elements.get(root)
            r_ni = _nodes.get(root_elem.node_i) if root_elem is not None else None
            r_nj = _nodes.get(root_elem.node_j) if root_elem is not None else None
            frame_root_ni.append(r_ni.node_tag if r_ni is not None else 0)
            frame_root_nj.append(r_nj.node_tag if r_nj is not None else 0)
        else:
            frame_root_ni.append(0)
            frame_root_nj.append(0)

        # Compute parametric position along parent
        if pid and pid in parent_lookup:
            t_locs, children = parent_lookup[pid]
            try:
                idx = children.index(eid)
                ts = t_locs[idx - 1] if idx > 0 else 0.0
                te = t_locs[idx] if idx < len(t_locs) else 1.0
                frame_t_start.append(ts)
                frame_t_end.append(te)
            except ValueError:
                frame_t_start.append(0.0)
                frame_t_end.append(1.0)
        else:
            frame_t_start.append(0.0)
            frame_t_end.append(1.0)

    arrays["frame_eid"] = np.array(frame_eid, dtype=int)
    arrays["frame_sap_id"] = np.array(frame_sap_id, dtype=str)
    arrays["frame_parent_sap_id"] = np.array(frame_parent_sap_id, dtype=str)
    arrays["frame_root_sap_id"] = np.array(frame_root_sap_id, dtype=str)
    arrays["frame_sec_name"] = np.array(frame_sec_name, dtype=str)
    arrays["frame_node_i"] = np.array(frame_ni, dtype=int)
    arrays["frame_node_j"] = np.array(frame_nj, dtype=int)
    arrays["frame_parent_node_i"] = np.array(frame_parent_ni, dtype=int)
    arrays["frame_parent_node_j"] = np.array(frame_parent_nj, dtype=int)
    arrays["frame_root_node_i"] = np.array(frame_root_ni, dtype=int)
    arrays["frame_root_node_j"] = np.array(frame_root_nj, dtype=int)
    arrays["frame_t_start"] = np.array(frame_t_start, dtype=float)
    arrays["frame_t_end"] = np.array(frame_t_end, dtype=float)

    # Shell elements (quad only)
    shell_eid, shell_sap_id, shell_sec_name, shell_parent_sap_id, shell_root_sap_id = (
        [],
        [],
        [],
        [],
        [],
    )
    s1, s2, s3, s4 = [], [], [], []
    sr1, sr2, sr3, sr4 = [], [], [], []
    for aid, area in _area_elements.items():
        if getattr(area, "inactive", False):
            continue
        if len(area.node_ids) < 3:
            continue
        nids = area.node_ids[:4]
        tags = []
        for nid in nids:
            nd = _nodes.get(nid)
            if nd is None:
                break
            tags.append(nd.node_tag)
        if len(tags) < 3:
            continue
        # Pad to 4 (repeat last for triangles)
        while len(tags) < 4:
            tags.append(tags[-1])
        shell_eid.append(len(shell_eid))
        shell_sap_id.append(str(aid))
        sec2 = _area_assignments.get(aid, "")
        shell_sec_name.append(sec2)
        s1.append(tags[0])
        s2.append(tags[1])
        s3.append(tags[2])
        s4.append(tags[3])
        # Record parent SAP ID for collapse_to_parents visualisation
        pid = getattr(area, "parent_id", None)
        shell_parent_sap_id.append(str(pid) if pid else "")
        root = get_root_parent(aid, _area_elements)
        shell_root_sap_id.append(str(root) if root and root != aid else "")
        # Root corner connectivity for collapse_to_parents visualisation.
        if root and root != aid:
            root_area = _area_elements.get(root)
            rtags = []
            if root_area is not None:
                for nid in root_area.node_ids[:4]:
                    nd = _nodes.get(nid)
                    if nd is None:
                        # Missing-node marker preserves the corner position so
                        # later root corners are still collected (no fabricated
                        # corner tag is substituted for the gap).
                        rtags.append(0)
                        continue
                    rtags.append(nd.node_tag)
            while len(rtags) < 4:
                rtags.append(rtags[-1] if rtags else 0)
            sr1.append(rtags[0])
            sr2.append(rtags[1])
            sr3.append(rtags[2])
            sr4.append(rtags[3])
        else:
            sr1.append(0)
            sr2.append(0)
            sr3.append(0)
            sr4.append(0)

    arrays["shell_eid"] = np.array(shell_eid, dtype=int)
    arrays["shell_sap_id"] = np.array(shell_sap_id, dtype=str)
    arrays["shell_sec_name"] = np.array(shell_sec_name, dtype=str)
    arrays["shell_node_1"] = np.array(s1, dtype=int)
    arrays["shell_node_2"] = np.array(s2, dtype=int)
    arrays["shell_node_3"] = np.array(s3, dtype=int)
    arrays["shell_node_4"] = np.array(s4, dtype=int)
    arrays["shell_parent_sap_id"] = np.array(shell_parent_sap_id, dtype=str)
    arrays["shell_root_sap_id"] = np.array(shell_root_sap_id, dtype=str)
    arrays["shell_root_node_1"] = np.array(sr1, dtype=int)
    arrays["shell_root_node_2"] = np.array(sr2, dtype=int)
    arrays["shell_root_node_3"] = np.array(sr3, dtype=int)
    arrays["shell_root_node_4"] = np.array(sr4, dtype=int)

    return arrays


def _displacement_order(disp: dict, node_ids: Optional[list], node_tags: Optional[list]) -> list:
    """``[(node_id, node_tag), ...]`` in geometry order for a displacement dict.

    The displacement arrays are read **index-wise** against the geometry
    (``node_tag`` / ``node_sap_id``), so they have to be written in the
    geometry's own order.  Sorting the keys cannot do that once a model has been
    split or meshed: the derived node ids are not numbers at all, which is how
    ``int("5_af_0_1")`` used to reach a caller as a ``ValueError``.

    Without a geometry (a standalone call) the producer's order is kept as-is,
    which is all a caller can mean in that case.
    """
    if node_ids is not None or node_tags is not None:
        return list(zip(node_ids or [], node_tags or []))
    return [(key, key) for key in disp]


def _displacement_component(disp: dict, node_id: Any, node_tag: Any, component: int) -> float:
    """One displacement component for a node, whichever key the producer used.

    Producers differ: :meth:`AnalysisBuilder.run_static_analysis` keys by node
    **id** (the SAP label — a derived string such as ``"5_af_0_1"`` once the
    model has been split or meshed), while hand-built payloads key by integer
    **tag**.  Resolve both, and treat a node the producer did not cover as zero —
    the same rule the repository's readers apply.
    """
    for key in (node_id, node_tag):
        if key is None:
            continue
        value = disp.get(key)
        if value is None:
            continue
        try:
            return float(value[component])
        except (IndexError, TypeError, ValueError):
            return 0.0
    return 0.0


_SHELL_FORCE_COMPONENTS = ("fx", "fy", "fxy", "mx", "my", "mxy")


def _collect_case_shell_forces(
    arrays: dict[str, np.ndarray], case: str, shell_forces: dict[str, dict[str, Any]]
) -> None:
    """Collect one case's per-shell resultants into ``static/<case>/shell_*``.

    The per-case block mirrors the legacy global ``shell_forces/*`` block
    (see :func:`_collect_shell_forces`) but is namespaced under the case so a
    repository can serve shell forces per case — the shell counterpart of the
    per-case ``fx_i`` … ``mz_j`` frame arrays.  The block is self-describing:
    ``shell_sap_id`` indexes the component arrays against the geometry's own
    ``shell_sap_id`` (a case may record fewer shells than the geometry draws).

    Args:
        arrays: The archive dict being assembled (mutated in place).
        case: Static case label.
        shell_forces: Dict from
            :meth:`~fea_toolkit.opensees._runner_static.AnalysisBuilder.extract_static_shell_forces`
            — ``{area_sap_id: {fx, fy, fxy, mx, my, mxy, elem_tag, sec_name}}``.
    """
    aids = list(shell_forces.keys())
    arrays[make_static_key(case, "shell_sap_id")] = np.array(aids, dtype=str)
    for component in _SHELL_FORCE_COMPONENTS:
        arrays[make_static_key(case, f"shell_{component}")] = np.array(
            [shell_forces[aid].get(component, 0.0) for aid in aids], dtype=float
        )
    arrays[make_static_key(case, "shell_elem_tag")] = np.array(
        [shell_forces[aid].get("elem_tag", 0) for aid in aids], dtype=int
    )
    arrays[make_static_key(case, "shell_sec_name")] = np.array(
        [shell_forces[aid].get("sec_name", "") for aid in aids], dtype=str
    )


def _collect_case_shell_corner_forces(
    arrays: dict[str, np.ndarray], case: str, shell_corner_forces: dict[str, dict[str, Any]]
) -> None:
    """Collect one case's per-shell corner forces into ``static/<case>/shell_corner_*``.

    The per-case block mirrors the shell-resultant block but stores the raw
    local nodal-force vector (four corners × six DOF = 24 entries) per shell,
    self-indexed by ``shell_corner_sap_id`` so a reader can re-key it against
    the geometry's own ``shell_sap_id``.  The corner node ids are in the
    geometry (``shell_node_1..4``), so only the forces and the id index are
    written here.

    Args:
        arrays: The archive dict being assembled (mutated in place).
        case: Static case label.
        shell_corner_forces: Dict from
            :meth:`~fea_toolkit.opensees._runner_static.AnalysisBuilder.extract_static_shell_corner_forces`
            — ``{area_sap_id: {'forces': [24 floats]}}``.
    """
    aids = list(shell_corner_forces.keys())
    arrays[make_static_key(case, "shell_corner_sap_id")] = np.array(aids, dtype=str)
    arrays[make_static_key(case, "shell_corner_forces")] = np.array(
        [shell_corner_forces[aid].get("forces", [0.0] * 24) for aid in aids], dtype=float
    )


def _collect_static(
    static_results: dict[str, Any],
    case_meta: Optional[dict[str, dict[str, str]]] = None,
    node_ids: Optional[list] = None,
    node_tags: Optional[list] = None,
) -> dict[str, np.ndarray]:
    """Extract static analysis arrays.

    Each static case is a dict whose entries are serialized as flat
    ``static/{case}/{key}`` NPZ arrays:

    * The standard 12 frame force keys (``fx_i`` … ``mz_j``) are written as
      per-element arrays (shape ``(n_elem,)``, empty when no element forces
      are recorded).
    * ``nodal_displacements`` — a dict keyed by node **id** or integer **tag** —
      is written as ``node_dx`` / ``node_dy`` / ``node_dz`` arrays (and, when the
      producer records the full 6-DOF response, ``node_rx`` / ``node_ry`` /
      ``node_rz``) in the **geometry's** node order, which is the index the
      readers zip against.
    * **Scalar entries** — any remaining key whose value is a JSON-scalar
      (``int`` / ``float`` / ``str`` / ``bool`` / ``np.bool_`` / ``np.number``)
      or a ``{"value": scalar}`` dict — are persisted as shape-``(1,)``
      arrays.  This is how performance-point scalars (e.g.
      ``static/pp/+X/D_roof`` and the numpy ``converged`` flag) survive
      serialization; without it they are silently dropped.

    Args:
        static_results: Case-keyed static results.
        case_meta: Optional ``{case: {"group": str, "family": str, "coords": str}}`` per-case
            metadata, written as the optional ``static_case_group`` /
            ``static_case_family`` / ``static_case_coords`` arrays so a
            two-sided response-spectrum combination can be grouped and labelled
            from data rather than from its case names.  ``None`` omits them —
            see :func:`fea_toolkit.io.results_schema.case_meta_arrays`.
    """
    arrays: dict[str, np.ndarray] = {}
    case_labels = list(static_results.keys())
    arrays["static_case_labels"] = np.array(case_labels, dtype=str)

    force_keys = [
        "fx_i",
        "fy_i",
        "fz_i",
        "mx_i",
        "my_i",
        "mz_i",
        "fx_j",
        "fy_j",
        "fz_j",
        "mx_j",
        "my_j",
        "mz_j",
    ]
    for case in case_labels:
        data = static_results[case]
        for key in force_keys:
            vals = data.get(key, data.get("element_forces", {}).get(key, []))
            arrays[make_static_key(case, key)] = np.asarray(vals, dtype=float)

        # Nodal displacements, in the geometry's node order so they line up
        # with ``node_tag`` / ``node_sap_id`` on read.
        disp = data.get("nodal_displacements", {})
        if disp:
            order = _displacement_order(disp, node_ids, node_tags)
            for index, dof in enumerate(("dx", "dy", "dz")):
                arrays[make_static_key(case, f"node_{dof}")] = np.array(
                    [
                        _displacement_component(disp, node_id, node_tag, index)
                        for node_id, node_tag in order
                    ],
                    dtype=float,
                )
            if nodal_displacements_have_rotations(disp):
                for index, dof in enumerate(("rx", "ry", "rz"), start=3):
                    arrays[make_static_key(case, f"node_{dof}")] = np.array(
                        [
                            _displacement_component(disp, node_id, node_tag, index)
                            for node_id, node_tag in order
                        ],
                        dtype=float,
                    )

        # Shell (area) resultants — a per-case ``shell_*`` block, self-indexed
        # by its own ``shell_sap_id`` (see :func:`_collect_case_shell_forces`).
        shell_forces = data.get("shell_forces")
        if shell_forces:
            _collect_case_shell_forces(arrays, case, shell_forces)

        # Shell (area) corner forces — a per-case ``shell_corner_*`` block,
        # self-indexed by its own ``shell_corner_sap_id`` (see
        # :func:`_collect_case_shell_corner_forces`).
        shell_corner_forces = data.get("shell_corner_forces")
        if shell_corner_forces:
            _collect_case_shell_corner_forces(arrays, case, shell_corner_forces)

        # Span loads (P19 Option A) — the element-local, case-scaled trapezoids
        # recorded by the builder.  Lazy import shares the model-review writer's
        # collector so the block cannot drift between the two write paths.
        from .unified_writer import _collect_case_span_loads

        _collect_case_span_loads(arrays, case, data)

        # Section forces (P19 Option B) — same shared-collector pattern.
        from .unified_writer import _collect_case_section_forces

        _collect_case_section_forces(arrays, case, data)

        # Point loads (schema v8) — same shared-collector pattern.
        from .unified_writer import _collect_case_point_loads

        _collect_case_point_loads(arrays, case, data)

        # Scalar entries (including ``{"value": scalar}`` wrappers).
        # Keys already consumed above are skipped.
        consumed = set(force_keys) | {"nodal_displacements", "shell_forces", "shell_corner_forces"}
        for key, raw_val in data.items():
            if key in consumed:
                continue
            # Unwrap a single-key ``{"value": scalar}`` wrapper.
            if isinstance(raw_val, dict):
                if set(raw_val) <= {"value"}:
                    val = raw_val.get("value")
                elif case == "pp":
                    # PP payloads must be flat ``f"{direction}/{field}"``
                    # keys with plain scalar values.  Nested per-direction
                    # cases (e.g. ``{"+X": {...}}``) or any other dict with
                    # more than the "value" key are malformed and must be
                    # fixed at the call site rather than silently dropped.
                    raise ValueError(
                        f"static case {case!r} key {key!r} is a nested dict — "
                        "only flat scalar values or {'value': scalar} wrappers "
                        f"are allowed (e.g. static/pp/+X/D_roof)."
                    )
                else:
                    # Non-PP nested data (e.g. ``reactions``) is not a
                    # serializable scalar — skip it as before.
                    continue
            else:
                val = raw_val
            if isinstance(val, (int, float, str, bool, np.bool_, np.number)):
                arrays[make_static_key(case, key)] = np.array([val])
            elif case == "pp":
                raise ValueError(
                    f"static case {case!r} key {key!r} has unsupported value "
                    f"type {type(val).__name__} — expected a JSON scalar "
                    "(int, float, str, bool) or a {'value': scalar} wrapper."
                )

    arrays.update(case_meta_arrays(case_labels, case_meta))
    return arrays


def _collect_modal(
    modal_result: dict[str, Any], mode_shapes: Optional[dict] = None
) -> dict[str, np.ndarray]:
    """Extract modal analysis arrays.

    Thin delegate to
    :func:`fea_toolkit.io.unified_writer.collect_modal_arrays`, which owns the
    ``modal/*`` mapping.  This function used to be a verbatim copy of it, and
    the two drifted: the rotational participating-mass ratios were added to one
    and not the other, so archives written through the model-review path
    (``unified_writer.write_results``) silently lacked them.  Keeping a single
    implementation is what makes that class of bug impossible.

    Args:
        modal_result: Output of ``run_modal_analysis()``.
        mode_shapes: Optional ``{mode_idx: {node_tag: (dx, dy, dz)}}``.

    Returns:
        The ``modal/*`` arrays, as documented in ``docs/results_schema.md``.
    """
    # Function-local import: avoids any module-level cycle between the two
    # writers, matching the lazy-import convention used elsewhere in ``io``.
    from .unified_writer import collect_modal_arrays

    return collect_modal_arrays(modal_result, mode_shapes=mode_shapes)


def _collect_rs(rs_x: Optional[dict] = None, rs_y: Optional[dict] = None) -> dict[str, np.ndarray]:
    """Extract response-spectrum arrays with directional keys.

    Thin delegate to
    :func:`fea_toolkit.io.unified_writer.collect_rs_arrays`, which owns the
    ``rs/*`` mapping.  This function used to be a second, divergent copy: it
    wrote the per-mode ``rs/sa_*`` / ``rs/eff_mass_*`` / ``rs/v_total_*`` keys
    but neither ``rs/period`` nor the combined ``rs/v_srss_*`` / ``rs/m_*`` /
    ``rs/roof_disp_*`` scalars, so an archive from this writer carried a
    different RS block from the model-review path and failed
    ``results_schema.validate_arrays``.  Keeping a single implementation is
    what makes that class of bug impossible.

    Args:
        rs_x: ``rs_x`` entry of an ``rs_results`` payload.
        rs_y: ``rs_y`` entry of an ``rs_results`` payload.

    Returns:
        The ``rs/*`` arrays, as documented in ``docs/results_schema.md``.
    """
    # Function-local import: avoids any module-level cycle between the two
    # writers, matching the lazy-import convention used elsewhere in ``io``.
    from .unified_writer import collect_rs_arrays

    return collect_rs_arrays(rs_x=rs_x, rs_y=rs_y)


def _collect_shell_forces(shell_forces: dict[str, dict[str, Any]]) -> dict[str, np.ndarray]:
    """Extract shell element force arrays from ``extract_static_shell_forces()``.

    Returns flat arrays keyed by ``shell_*`` for NPZ serialization.
    """
    arrays: dict[str, np.ndarray] = {}
    aids = list(shell_forces.keys())
    len(aids)
    arrays["shell_forces/sap_id"] = np.array(aids, dtype=str)
    for key in ("fx", "fy", "fxy", "mx", "my", "mxy"):
        arrays[f"shell_forces/{key}"] = np.array(
            [shell_forces[aid].get(key, 0.0) for aid in aids], dtype=float
        )
    arrays["shell_forces/elem_tag"] = np.array(
        [shell_forces[aid].get("elem_tag", 0) for aid in aids], dtype=int
    )
    arrays["shell_forces/sec_name"] = np.array(
        [shell_forces[aid].get("sec_name", "") for aid in aids], dtype=str
    )
    return arrays


def results_arrays(
    md: SAPModelData,
    static_results: Optional[dict[str, Any]] = None,
    modal_result: Optional[dict[str, Any]] = None,
    mode_shapes: Optional[dict] = None,
    rs_results: Optional[dict[str, Any]] = None,
    shell_forces: Optional[dict[str, dict[str, Any]]] = None,
    force_unit: Optional[str] = None,
    length_unit: Optional[str] = None,
    forces_coordinate_system: str = "local",
    mesh_model: Optional["MeshModel"] = None,
    case_meta: Optional[dict[str, dict[str, str]]] = None,
    transient_results: Optional[dict[str, Any]] = None,
    ida_results: Optional[dict[str, Any]] = None,
) -> dict[str, np.ndarray]:
    """Assemble a results archive **in memory** — ``{array_name: np.ndarray}``.

    The one place a results archive is assembled:
    :func:`write_results_npz` saves exactly this dict, and
    :func:`~fea_toolkit.io.npz_reader.read_results` reads exactly it back.  A
    caller that wants to *view* results without persisting them — the GUI, a
    notebook — hands the dict straight to
    :class:`~fea_toolkit.io.results_repository.NpzResultsRepository`, which
    serves cases, per-case arrays and the display geometry from it, so nothing
    downstream needs to know whether an archive was ever written.

    Args:
        md: Parsed ``SAPModelData``.
        static_results: Dict from ``run_static_analysis()`` keyed by case.
        modal_result: Dict from ``run_modal_analysis()``.
        mode_shapes: Dict from ``extract_mode_shapes()``.
        rs_results: Dict with keys ``'rs_x'``, ``'rs_y'`` from ``run_rs()``.
        shell_forces: Dict from ``extract_static_shell_forces()``.
        force_unit: Force-unit label for metadata.  ``None`` derives it
            from ``md.units`` via :func:`fea_toolkit.utils.force_unit_label`.
        length_unit: Length-unit label for metadata.  ``None`` derives it
            from ``md.units`` via :func:`fea_toolkit.utils.length_unit_label`.
        forces_coordinate_system: Coordinate system of the recorded frame
            end-force arrays.  Defaults to ``"local"`` — frame end-forces
            (``static/*/fx_i``, ...) are recorded in the element LOCAL
            coordinate system via the OpenSees "localForces" query.  If a
            caller passes a different value, the forces must already be in
            that coordinate system before collection.
        mesh_model: Optional post-processed ``MeshModel``. When provided,
            geometry arrays (nodes, frame elements, shell elements) are
            extracted from ``mesh_model`` instead of ``md``, giving
            correct split/meshed topology for visualisation.
            Pass the same ``MeshModel`` that was passed to the
            ``AnalysisBuilder``.
        case_meta: Optional ``{case: {"group": str, "family": str, "coords": str}}`` per-case
            metadata.  ``group`` names the load combination each case came from
            and ``kind`` its magnitude sense (``"+QE"`` / ``"-QE"``) where the
            combination forks — written as the optional
            ``static_case_group`` / ``static_case_family`` / ``static_case_coords`` arrays so a plotter can
            pair a two-sided response-spectrum combination from data instead of
            from the ``"#1"`` / ``"#2"`` label convention.  ``None`` omits them.
        transient_results: Optional ``{case: result}`` mapping of time-history
            runs — the dict returned by
            :meth:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder.run_transient_analysis`
            (or the enriched ``data`` of
            :func:`~fea_toolkit.analysis.nonlinear_dynamic.run_nonlinear_dynamic_analysis`).
            Written under the ``transient/<case>/...`` block via
            :func:`collect_transient_arrays` and listed in ``analysis_types``.
        ida_results: Optional IDA dict — either the multi-record
            :func:`~fea_toolkit.benchmarks.generic_frame_run.collapse_ida_curves`
            output (the IK-2005 collapse run, via :func:`collect_ida_arrays`) or
            a single-record :func:`~fea_toolkit.analysis.ida.run_ida` result
            (via :func:`collect_single_ida_arrays`).  Written under the
            ``ida/<record>/...`` block and listed in ``analysis_types``.

    Returns:
        The archive's arrays, ready to be saved or served to a repository.

    Raises:
        ValueError: If *forces_coordinate_system* is not ``"local"``.
    """
    if forces_coordinate_system != "local":
        raise ValueError(
            f"forces_coordinate_system must be 'local', got {forces_coordinate_system!r}"
        )

    arrays: dict[str, np.ndarray] = {}

    # Geometry
    geometry = _collect_geometry(md, mesh_model)
    arrays.update(geometry)

    # Derive unit labels from the model when not explicitly overridden
    force_unit = force_unit or force_unit_label(getattr(md, "units", {}))
    length_unit = length_unit or length_unit_label(getattr(md, "units", {}))

    # Analysis types present
    analysis_types = []
    if static_results:
        analysis_types.append("static")
        # Displacement arrays are read index-wise against the geometry, so the
        # geometry's node order is handed down — see :func:`_displacement_order`.
        arrays.update(
            _collect_static(
                static_results,
                case_meta,
                node_ids=[str(value) for value in geometry.get("node_sap_id", [])],
                node_tags=[int(value) for value in geometry.get("node_tag", [])],
            )
        )
    if modal_result:
        analysis_types.append("modal")
        arrays.update(_collect_modal(modal_result, mode_shapes))
    if rs_results:
        analysis_types.append("rs")
        if rs_results.get("rs_x") or rs_results.get("rs_y"):
            arrays.update(_collect_rs(rs_results.get("rs_x"), rs_results.get("rs_y")))
    if shell_forces:
        analysis_types.append("shell_forces")
        arrays.update(_collect_shell_forces(shell_forces))
    if transient_results:
        analysis_types.append("transient")
        arrays.update(collect_transient_arrays(transient_results))
    if ida_results:
        analysis_types.append("ida")
        if "records" in ida_results:
            arrays.update(collect_ida_arrays(ida_results))
        else:
            arrays.update(collect_single_ida_arrays(ida_results))
            ida_transient = collect_ida_transient_arrays(ida_results)
            if ida_transient:
                analysis_types.append("transient")
                _merge_ida_transient(arrays, ida_transient)
    # NOTE: Legacy flat aliases (shell_fx, shell_fy, ...) were previously
    # written here for backward compatibility.  As of 2026-07 all consumers
    # use the namespaced ``shell_forces/*`` keys or the geometry-native
    # ``shell_sap_id`` / ``shell_sec_name`` arrays.  No flat aliases are
    # emitted.
    arrays["analysis_types"] = np.array(analysis_types, dtype=str)
    arrays["force_unit"] = np.array([force_unit], dtype=str)
    arrays["length_unit"] = np.array([length_unit], dtype=str)
    arrays["created"] = np.array([datetime.datetime.now().isoformat()], dtype=str)
    arrays["forces_coordinate_system"] = np.array([forces_coordinate_system], dtype=str)
    # File-level schema marker — mirrors the stage file so a standalone
    # results archive is self-describing.  Read back by
    # :func:`fea_toolkit.io.npz_reader.get_schema_version`.
    arrays["schema_version"] = np.array([SCHEMA_VERSION], dtype=int)

    return arrays


def write_results_npz(
    path: str,
    md: SAPModelData,
    static_results: Optional[dict[str, Any]] = None,
    modal_result: Optional[dict[str, Any]] = None,
    mode_shapes: Optional[dict] = None,
    rs_results: Optional[dict[str, Any]] = None,
    shell_forces: Optional[dict[str, dict[str, Any]]] = None,
    force_unit: Optional[str] = None,
    length_unit: Optional[str] = None,
    forces_coordinate_system: str = "local",
    mesh_model: Optional["MeshModel"] = None,
    case_meta: Optional[dict[str, dict[str, str]]] = None,
    transient_results: Optional[dict[str, Any]] = None,
    ida_results: Optional[dict[str, Any]] = None,
) -> str:
    """Write a unified NPZ file with model geometry + analysis results.

    :func:`results_arrays` assembles the arrays; this saves them.  Splitting the
    two is what lets a caller hold the same archive **in memory** — see
    :class:`~fea_toolkit.io.results_repository.NpzResultsRepository` — instead of
    writing a file only to read it straight back.

    Args:
        path: Output ``.npz`` file path.
        md: Parsed ``SAPModelData``.
        static_results: Dict from ``run_static_analysis()`` keyed by case.
        modal_result: Dict from ``run_modal_analysis()``.
        mode_shapes: Dict from ``extract_mode_shapes()``.
        rs_results: Dict with keys ``'rs_x'``, ``'rs_y'`` from ``run_rs()``.
        shell_forces: Dict from ``extract_static_shell_forces()``.
        force_unit: Force-unit label for metadata (``None`` derives it).
        length_unit: Length-unit label for metadata (``None`` derives it).
        forces_coordinate_system: Coordinate system of the recorded frame
            end-force arrays; ``"local"`` — see :func:`results_arrays`.
        mesh_model: Optional post-processed ``MeshModel`` supplying the geometry.
        case_meta: Optional ``{case: {"group", "kind", "family", "coords"}}``.
        transient_results: Optional ``{case: result}`` mapping of time-history
            runs — written under the ``transient/<case>/...`` block (see
            :func:`collect_transient_arrays`).
        ida_results: Optional IDA dict — the multi-record
            :func:`~fea_toolkit.benchmarks.generic_frame_run.collapse_ida_curves`
            output (see :func:`collect_ida_arrays`) or a single-record
            :func:`~fea_toolkit.analysis.ida.run_ida` result (see
            :func:`collect_single_ida_arrays`) — written under the
            ``ida/<record>/...`` block.

    Returns:
        Absolute path to the saved file.

    Examples:
        >>> from fea_toolkit.io import write_results_npz
        >>> out = write_results_npz("results.npz", md, static_results=static)
        >>> print(out)
        /absolute/path/to/results.npz
    """
    arrays = results_arrays(
        md,
        static_results=static_results,
        modal_result=modal_result,
        mode_shapes=mode_shapes,
        rs_results=rs_results,
        shell_forces=shell_forces,
        force_unit=force_unit,
        length_unit=length_unit,
        forces_coordinate_system=forces_coordinate_system,
        mesh_model=mesh_model,
        transient_results=transient_results,
        ida_results=ida_results,
        case_meta=case_meta,
    )
    return save_results_arrays(path, arrays)


def save_results_arrays(path: str, arrays: dict[str, np.ndarray]) -> str:
    """Save an already-assembled archive dict to *path*.

    The write half of the in-memory seam.  :func:`write_results_npz` assembles
    with :func:`results_arrays` and saves in one step; a caller that already
    holds the arrays — the GUI's ``Analysis ▸ Run``, which registers them as
    views without writing anything — saves them through here when persistence is
    wanted (P27 / I4), so both paths share one save implementation.
    ``ResultsRepository.write()`` is the repository-level convenience over this
    function.

    Args:
        path: Output ``.npz`` file path.
        arrays: ``{name: ndarray}``, as :func:`results_arrays` returns it (or as
            a :class:`~fea_toolkit.io.results_repository.NpzResultsRepository`
            serves it back through ``to_arrays()``).

    Returns:
        Absolute path to the saved file.
    """
    path = str(Path(path).resolve())
    # Pyright's numpy stub declares ``allow_pickle`` before ``**kwds``;
    # ``**dict[str, ndarray]`` expansion triggers a false-positive overlap
    # diagnostic on ``savez_compressed``.  Unpack via an ``Any`` reference —
    # runtime behaviour is unchanged.
    _arrays: Any = arrays
    np.savez_compressed(path, **_arrays)
    return path


def _collect_pushover(
    mesh_model: "MeshModel",
    step_results: list[dict[str, Any]],
    direction: str = "+X",
    load_type: str = "uniform",
) -> dict[str, np.ndarray]:
    """Collect pushover per-step results into NPZ arrays.

    Args:
        mesh_model: MeshModel for geometry arrays.
        step_results: List of per-step dicts from
            ``AnalysisBuilder.pushover_step_results``.
        direction: Push direction label (e.g. ``"+X"``).
        load_type: Lateral load distribution (e.g. ``"uniform"``,
            ``"triangular"``, ``"mode1"``).

    Returns:
        Dict of ``{array_name: np.ndarray}`` keyed per the
        ``PUSHOVER_GLOBAL_ARRAYS``, ``PUSHOVER_FRAME_ARRAYS``,
        ``PUSHOVER_SHELL_ARRAYS``, and ``PUSHOVER_NODE_DISP_ARRAYS`` schema.
    """
    arrays: dict[str, np.ndarray] = {}
    n_step = len(step_results)
    if n_step == 0:
        return arrays

    # ── Global arrays ─────────────────────────────────────────
    steps_arr = np.array([sd.get("step", 0) for sd in step_results], dtype=int)
    arrays[make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/step")] = (
        steps_arr
    )
    # control_disp and base_shear are NOT stored in step_results
    # (they come from the pushover result dict).  The caller must
    # add them separately if needed.

    # ── Frame arrays ──────────────────────────────────────────
    # Collect all recorded frame IDs in order of first appearance
    frame_ids: list[str] = []
    seen_frames: set[str] = set()
    for sd in step_results:
        for eid in sd.get("frame_forces", {}):
            if eid not in seen_frames:
                seen_frames.add(eid)
                frame_ids.append(eid)
    n_frame = len(frame_ids)

    if n_frame > 0:
        arrays[
            make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/frame_sap_id")
        ] = np.array(frame_ids, dtype=str)

        # Pre-allocate 2D arrays: (n_step, n_frame)
        comp_keys = [
            "fx_i",
            "fy_i",
            "fz_i",
            "mx_i",
            "my_i",
            "mz_i",
            "fx_j",
            "fy_j",
            "fz_j",
            "mx_j",
            "my_j",
            "mz_j",
        ]
        comp_map = {
            f"frame_{k}": np.full((n_step, n_frame), np.nan, dtype=float) for k in comp_keys
        }
        frame_id_to_idx = {eid: i for i, eid in enumerate(frame_ids)}
        for si, sd in enumerate(step_results):
            for eid, forces in sd.get("frame_forces", {}).items():
                if eid not in frame_id_to_idx:
                    continue
                j = frame_id_to_idx[eid]
                for key in comp_keys:
                    comp_map[f"frame_{key}"][si, j] = forces.get(key, np.nan)

        for key, arr in comp_map.items():
            arrays[
                make_pushover_key(
                    direction, load_type, f"pushover/{{direction}}/{{load_type}}/{key}"
                )
            ] = arr

    # ── Shell arrays ──────────────────────────────────────────
    shell_ids: list[str] = []
    seen_shells: set[str] = set()
    for sd in step_results:
        for aid in sd.get("shell_forces", {}):
            if aid not in seen_shells:
                seen_shells.add(aid)
                shell_ids.append(aid)
    n_shell = len(shell_ids)

    if n_shell > 0:
        arrays[
            make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/shell_sap_id")
        ] = np.array(shell_ids, dtype=str)

        shell_comp_keys = ["Nx", "Ny", "Nxy", "Mx", "My", "Mxy"]
        shell_comp_map = {
            f"shell_{k}": np.full((n_step, n_shell), np.nan, dtype=float) for k in shell_comp_keys
        }
        shell_id_to_idx = {aid: i for i, aid in enumerate(shell_ids)}
        for si, sd in enumerate(step_results):
            for aid, forces in sd.get("shell_forces", {}).items():
                if aid not in shell_id_to_idx:
                    continue
                j = shell_id_to_idx[aid]
                for key in shell_comp_keys:
                    shell_comp_map[f"shell_{key}"][si, j] = forces.get(key, np.nan)

        for key, arr in shell_comp_map.items():
            arrays[
                make_pushover_key(
                    direction, load_type, f"pushover/{{direction}}/{{load_type}}/{key}"
                )
            ] = arr

    # ── Section deformation arrays (condensed ε,κ history) ─────
    # Collected per recorded frame element per integration point.  The section
    # index is 1-based (matching ``eleResponse(tag, 'section', n, ...)``), and
    # the deformation vector is stored in the OpenSees order ``[ε, κ_z, κ_y, φ]``
    # (torsion is NaN when the section is flexure-only and returns three values).
    sec_entries: list[tuple[str, int]] = []
    seen_secs: set[tuple[str, int]] = set()
    for sd in step_results:
        for eid, sdef in sd.get("section_deformations", {}).items():
            for num in sdef.get("nums", []):
                entry = (eid, int(num))
                if entry not in seen_secs:
                    seen_secs.add(entry)
                    sec_entries.append(entry)
    n_sec = len(sec_entries)

    if n_sec > 0:
        arrays[
            make_pushover_key(
                direction, load_type, "pushover/{direction}/{load_type}/section_frame_sap_id"
            )
        ] = np.array([e for e, _ in sec_entries], dtype=str)
        arrays[
            make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/section_num")
        ] = np.array([n for _, n in sec_entries], dtype=int)

        sec_comp_keys = ["axial", "ky", "kz", "torsion"]
        sec_comp_map = {
            f"section_deformation_{k}": np.full((n_step, n_sec), np.nan, dtype=float)
            for k in sec_comp_keys
        }
        sec_to_idx = {entry: i for i, entry in enumerate(sec_entries)}
        for si, sd in enumerate(step_results):
            for eid, sdef in sd.get("section_deformations", {}).items():
                nums = sdef.get("nums", [])
                for j, num in enumerate(nums):
                    idx = sec_to_idx.get((eid, int(num)))
                    if idx is None:
                        continue
                    for k in sec_comp_keys:
                        vals = sdef.get(k)
                        if vals is not None and j < len(vals):
                            sec_comp_map[f"section_deformation_{k}"][si, idx] = vals[j]

        for key, arr in sec_comp_map.items():
            arrays[
                make_pushover_key(
                    direction, load_type, f"pushover/{{direction}}/{{load_type}}/{key}"
                )
            ] = arr

    # ── Node displacement arrays ──────────────────────────────
    # Use all geometry nodes so ``node_tag`` matches the ``N_node``
    # dimension declared by PUSHOVER_NODE_DISP_ARRAYS (which mirrors the
    # geometry ``N_node`` dim from ``_collect_geometry``).  Steps that did
    # not record a particular node are filled with NaN below; never emit a
    # subset of recorded node tags under the N_node schema.
    node_tags = sorted(nd.node_tag for nd in mesh_model.nodes.values())
    n_node = len(node_tags)

    if n_node > 0 and n_step > 0:
        # Check if we have displacement data
        has_disp = any(
            "node_displacements" in sd and sd["node_displacements"] for sd in step_results
        )
        if has_disp:
            arrays[
                make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/node_tag")
            ] = np.array(node_tags, dtype=int)

            dx_arr = np.full((n_step, n_node), np.nan, dtype=float)
            dy_arr = np.full((n_step, n_node), np.nan, dtype=float)
            dz_arr = np.full((n_step, n_node), np.nan, dtype=float)

            for si, sd in enumerate(step_results):
                nd = sd.get("node_displacements", {})
                for j, tag in enumerate(node_tags):
                    disp = nd.get(tag)
                    if disp is not None:
                        dx_arr[si, j] = disp[0]
                        dy_arr[si, j] = disp[1]
                        dz_arr[si, j] = disp[2]

            arrays[
                make_pushover_key(
                    direction, load_type, "pushover/{direction}/{load_type}/node_disp_x"
                )
            ] = dx_arr
            arrays[
                make_pushover_key(
                    direction, load_type, "pushover/{direction}/{load_type}/node_disp_y"
                )
            ] = dy_arr
            arrays[
                make_pushover_key(
                    direction, load_type, "pushover/{direction}/{load_type}/node_disp_z"
                )
            ] = dz_arr

    return arrays


def collect_pushover_arrays(
    mesh_model: "MeshModel",
    step_results: list[dict[str, Any]],
    direction: str = "+X",
    load_type: Optional[str] = None,
    pushover_results: Optional[dict[str, Any]] = None,
) -> dict[str, np.ndarray]:
    """Collect per-step pushover arrays for one direction + load type.

    Wraps :func:`_collect_pushover` and adds the aligned global arrays
    (``step`` / ``control_disp`` / ``base_shear``) from *pushover_results*
    when provided.  Shared by :func:`write_pushover_results_npz` and the
    stage writer (:func:`fea_toolkit.io.stage_writer.write_model_stages`)
    so multi-direction stage files and per-direction NPZs agree exactly
    on the converged-step alignment.

    Args:
        mesh_model: MeshModel the pushover ran on (geometry arrays).
        step_results: List of per-step dicts from
            ``AnalysisBuilder.pushover_step_results`` (converged steps only).
        direction: Push direction label (e.g. ``"+X"``).
        load_type: Lateral load distribution (``"uniform"`` / ``"triangular"``
            / ``"mode1"``).  When ``None``, it is read from
            *pushover_results* ``["lateral_load_type"]``, falling back to
            ``"uniform"``.
        pushover_results: Optional full result dict from
            ``AnalysisBuilder.run_pushover_analysis()`` — contributes the
            global ``step`` / ``control_disp`` / ``base_shear`` arrays.

    Returns:
        Dict of ``{array_name: np.ndarray}`` keyed per the
        ``PUSHOVER_*_ARRAYS`` schema.
    """
    if load_type is None:
        load_type = (
            pushover_results.get("lateral_load_type", "uniform")
            if isinstance(pushover_results, dict)
            else "uniform"
        )
    po_arrays = _collect_pushover(
        mesh_model, step_results, direction=direction, load_type=load_type
    )

    # Add global arrays from pushover_results if provided
    if pushover_results is not None:
        steps_full = pushover_results.get("step", [])
        n_full = len(steps_full)
        if n_full > 0:
            # Align global arrays with recorded step_results.
            # step_results only contains entries for converged steps
            # (ok == 0), while the global arrays (step, control_disp,
            # base_shear) may contain entries for every iteration.  The
            # per-element force arrays in po_arrays are indexed by the
            # recorded steps, so the global arrays must always have
            # exactly ``n_aligned`` entries — trim to the recorded-step
            # ordering and NaN-pad any recorded step missing from the
            # full arrays.
            recorded_steps = [int(sd.get("step", 0)) for sd in step_results]
            step_to_idx_full = {int(s): i for i, s in enumerate(steps_full)}
            full_disp = pushover_results.get("control_disp", [0.0] * n_full)
            full_shear = pushover_results.get("base_shear", [0.0] * n_full)

            aligned_steps = []
            aligned_disp = []
            aligned_shear = []
            for rs in recorded_steps:
                idx = step_to_idx_full.get(rs)
                if idx is not None:
                    aligned_steps.append(int(steps_full[idx]))
                    aligned_disp.append(float(full_disp[idx]))
                    aligned_shear.append(float(full_shear[idx]))
                else:
                    # Recorded step missing from the full arrays — pad
                    # with NaN to preserve the aligned length.
                    aligned_steps.append(rs)
                    aligned_disp.append(float("nan"))
                    aligned_shear.append(float("nan"))

            # Write aligned arrays directly into po_arrays so the
            # aligned values are actually used rather than being
            # shadowed by the step array from ``_collect_pushover``.
            po_arrays[
                make_pushover_key(direction, load_type, "pushover/{direction}/{load_type}/step")
            ] = np.array(aligned_steps, dtype=int)
            po_arrays[
                make_pushover_key(
                    direction, load_type, "pushover/{direction}/{load_type}/control_disp"
                )
            ] = np.array(aligned_disp, dtype=float)
            po_arrays[
                make_pushover_key(
                    direction, load_type, "pushover/{direction}/{load_type}/base_shear"
                )
            ] = np.array(aligned_shear, dtype=float)

    return po_arrays


def _transient_component_grid(
    histories: dict, node_tags: list[int], n_t: int, n_rec: int, component: int
) -> np.ndarray:
    """Dense ``(n_t, n_rec)`` grid of one kinematic component over *node_tags*.

    Every supplied history must be an ``(n_t, 3)`` array; a mismatch is rejected
    rather than silently truncated or NaN-padded.  Only nodes absent from
    *histories* are NaN-filled, so a reader can distinguish "not recorded" from
    a genuine zero.
    """
    grid = np.full((n_t, n_rec), np.nan, dtype=float)
    for j, tag in enumerate(node_tags):
        hist = histories.get(tag)
        if hist is None:
            continue
        vals = np.asarray(hist, dtype=float)
        if vals.ndim != 2 or vals.shape[0] != n_t or vals.shape[1] != 3:
            raise ValueError(
                f"transient node history for node {tag!r} must be an "
                f"(n_t={n_t}, 3) array, got shape {vals.shape}"
            )
        grid[:, j] = vals[:, component]
    return grid


def collect_transient_arrays(transient_results: dict[str, Any]) -> dict[str, np.ndarray]:
    """Collect a ``transient/<case>/...`` block for each named time-history run.

    Consumes the in-process result of
    :meth:`fea_toolkit.opensees.analysis_builder.AnalysisBuilder.run_transient_analysis`
    (or the enriched ``data`` of
    :func:`fea_toolkit.analysis.nonlinear_dynamic.run_nonlinear_dynamic_analysis`) —
    ``times``, per-node ``displacements`` / ``velocities`` / ``accelerations``
    (``{node_tag: (n, 3)}``), the optional ``base_shear``, the peak reductions and
    the Rayleigh ``period_1`` / ``period_2`` — and emits the arrays declared by
    :data:`~fea_toolkit.io.results_schema.TRANSIENT_GLOBAL_ARRAYS` /
    ``TRANSIENT_SCALAR_ARRAYS`` / ``TRANSIENT_NODE_ARRAYS``, plus ``base_shear``
    when present (``TRANSIENT_BASE_SHEAR_ARRAY``).

    The recorded-node subset is the sorted union of the keys of
    ``displacements`` (the runner records exactly those nodes); unrecorded
    velocity / acceleration components are omitted entirely rather than
    NaN-filled, so a reader can detect which kinematics were recorded.

    Args:
        transient_results: ``{case: result}`` mapping each ground-motion run's
            label to its result dict.  ``None`` produces no transient arrays.

    Returns:
        Dict of ``{array_name: np.ndarray}`` keyed per the ``TRANSIENT_*_ARRAYS``
        schema (empty when *transient_results* is ``None``).
    """
    arrays: dict[str, np.ndarray] = {}
    if not transient_results:
        return arrays

    for case, res in transient_results.items():
        # A case label becomes one segment of the flat NPZ key
        # ``transient/<case>/...``, so a ``/`` would silently create a nested
        # key.  Reject it up front so ``transient_case_names()`` and the
        # validator resolve exactly the labels written here.
        if "/" in str(case):
            raise ValueError(
                f"transient case label {case!r} must not contain '/': "
                "case names become flat NPZ key segments"
            )

        if "times" not in res:
            raise ValueError(f"transient case {case!r} is missing the required 'times' history")
        times = np.asarray(res["times"], dtype=float)
        n_t = int(times.size)

        if "direction" not in res:
            raise ValueError(f"transient case {case!r} is missing the required 'direction'")

        arrays[make_transient_key(case, "transient/{case}/time")] = times
        # ``base_shear`` is optional: the reader already treats it as optional
        # (``transient_nodal_displacements`` returns ``None`` when absent), so
        # the writer must not hard-require it — a transient that records only
        # displacements could otherwise be read but never written.  Emitting it
        # only when present also lets a re-run that omits it drop a
        # previously-saved base_shear via the caller's whole-block merge.
        if res.get("base_shear") is not None:
            arrays[make_transient_key(case, "transient/{case}/base_shear")] = np.asarray(
                res["base_shear"], dtype=float
            )
        arrays[make_transient_key(case, "transient/{case}/direction")] = np.asarray(
            str(res["direction"]), dtype=str
        )

        # ── Optional scalar / provenance fields (emitted only when present) ──
        scalar_dtypes = {
            "dt": "float",
            "gm_file": "str",
            "peak_displacement": "float",
            "peak_base_shear": "float",
            "peak_plastic_rotation": "float",
            "max_dissipated_energy": "float",
            "num_yielded_hinges": "int",
            "converged_steps": "int",
            "period_1": "float",
            "period_2": "float",
            "transient_scale": "float",
        }
        for field, dtype in scalar_dtypes.items():
            if field in res:
                arrays[make_transient_key(case, f"transient/{{case}}/{field}")] = np.asarray(
                    res[field], dtype=dtype
                )

        # ── Node kinematics (dense N_t × N_rec over the recorded subset) ──
        disp = res.get("displacements") or {}
        node_tags = sorted(int(t) for t in disp)
        if not node_tags:
            continue
        n_rec = len(node_tags)
        arrays[make_transient_key(case, "transient/{case}/node_tag")] = np.array(
            node_tags, dtype=int
        )

        for comp, key in enumerate(("node_disp_x", "node_disp_y", "node_disp_z")):
            arrays[make_transient_key(case, f"transient/{{case}}/{key}")] = (
                _transient_component_grid(disp, node_tags, n_t, n_rec, comp)
            )

        for prefix, kin in (
            ("node_vel", res.get("velocities")),
            ("node_accel", res.get("accelerations")),
        ):
            if not kin:
                continue
            for comp, key in enumerate((f"{prefix}_x", f"{prefix}_y", f"{prefix}_z")):
                arrays[make_transient_key(case, f"transient/{{case}}/{key}")] = (
                    _transient_component_grid(kin, node_tags, n_t, n_rec, comp)
                )

    return arrays


def collect_ida_arrays(ida_result: dict[str, Any]) -> dict[str, np.ndarray]:
    """Collect an ``ida/<record>/...`` block from a :func:`collapse_ida_curves` result.

    Consumes the rich dict returned by
    :func:`~fea_toolkit.benchmarks.generic_frame_run.collapse_ida_curves` and
    emits the arrays declared by
    :data:`~fea_toolkit.io.results_schema.IDA_PER_RECORD_ARRAYS` /
    ``IDA_GLOBAL_ARRAYS`` / ``IDA_SCALAR_ARRAYS``.

    Args:
        ida_result: The ``collapse_ida_curves`` result dict.

    Returns:
        Dict of ``{array_name: np.ndarray}`` keyed per the ``IDA_*_ARRAYS``
        schema (empty when *ida_result* is empty).
    """
    arrays: dict[str, np.ndarray] = {}
    if not ida_result:
        return arrays

    records = [str(rid) for rid in ida_result["records"]]
    for rid in records:
        if "/" in rid:
            raise ValueError(
                f"IDA record id {rid!r} must not contain '/': "
                "record ids become flat NPZ key segments"
            )
    detail = ida_result["records_detail"]
    collapse_sa_g = ida_result.get("collapse_Sa_T1_g", {})

    arrays["ida/record_id"] = np.array(records, dtype=str)
    arrays["ida/collapse_Sa_T1_g"] = np.array(
        [
            collapse_sa_g.get(rid) if collapse_sa_g.get(rid) is not None else np.nan
            for rid in records
        ],
        dtype=float,
    )
    gamma = float(ida_result.get("gamma", 1.0))
    arrays["ida/collapse_Sa_T1_gamma"] = arrays["ida/collapse_Sa_T1_g"] / gamma

    # ── Summary scalars / provenance (emitted only when present) ──
    scalar_specs: dict[str, tuple[str, str]] = {
        "code": ("code", "str"),
        "T1": ("T1", "float"),
        "gamma": ("gamma", "float"),
        "max_scale": ("max_scale", "float"),
        "tolerance": ("tolerance", "float"),
        "collapse_drift": ("collapse_drift", "float"),
        "median_collapse_sa_gamma": ("median_collapse_Sa_T1_gamma", "float"),
        "sigma_ln": ("sigma_ln", "float"),
    }
    for field, (key_name, dtype) in scalar_specs.items():
        value = ida_result.get(field)
        if value is None:
            continue
        arrays[f"ida/{key_name}"] = np.asarray(value, dtype=dtype)

    # ── Per-record ladder ──
    for rid in records:
        det = detail[rid]
        res = det["ida"]
        arrays[make_ida_key(rid, "ida/{record}/scale")] = np.asarray(
            res["intensities"], dtype=float
        )
        arrays[make_ida_key(rid, "ida/{record}/drift")] = np.asarray(res["drifts"], dtype=float)
        arrays[make_ida_key(rid, "ida/{record}/converged")] = np.asarray(
            res["converged"], dtype=bool
        )
        ci = res.get("collapse_intensity")
        arrays[make_ida_key(rid, "ida/{record}/collapse_scale")] = np.asarray(
            ci if ci is not None else np.nan, dtype=float
        )
        arrays[make_ida_key(rid, "ida/{record}/collapse_criterion")] = np.asarray(
            str(res.get("collapse_criterion") or "none"), dtype=str
        )
        arrays[make_ida_key(rid, "ida/{record}/Sa_T1_g")] = np.asarray(det["Sa_T1_g"], dtype=float)
        arrays[make_ida_key(rid, "ida/{record}/source")] = np.asarray(det["source"], dtype=str)

    return arrays


def collect_single_ida_arrays(
    ida_result: dict[str, Any], record_id: Optional[str] = None
) -> dict[str, np.ndarray]:
    """Collect a single-record ``ida/<record>/...`` block from a generic ``run_ida`` result.

    The generic :func:`~fea_toolkit.analysis.ida.run_ida` driver returns one
    record's ladder (``intensities`` / ``drifts`` / ``converged`` /
    ``collapse_intensity`` / ``collapse_criterion``), not the multi-record
    :func:`~fea_toolkit.benchmarks.generic_frame_run.collapse_ida_curves` shape
    :func:`collect_ida_arrays` consumes.  This wraps it into the same schema-v5
    per-record arrays so a standalone IDA run can be persisted and read back by
    :func:`~fea_toolkit.io.npz_reader.read_results_npz` / ``plot_ida_curve``.

    The generic driver's intensity measure is the record's **``Sa(T1, 5 %)/g``**
    (computed by :func:`~fea_toolkit.spectrum.sdof_spectral_acceleration` at the
    first-mode period and reported as ``Sa_T1_g``), so the per-record
    ``Sa_T1_g`` is a real spectral ordinate; the ladder's physical IM at any
    rung is ``scale × Sa_T1_g`` and the collapse capacity is
    ``collapse_scale × Sa_T1_g``.  When the result predates the computation
    (or its modal run carried no period), ``Sa_T1_g`` defaults to ``1.0``
    (scale-as-IM).  Because a real ordinate can also read ``1.0``, the per-record
    ``sa_method`` provenance (``"sdof_newmark"`` vs ``"scale_as_im"``)
    discriminates the two; ``source`` carries the record path, and the per-record
    ``drift_measure`` provenance records whether ``drift`` is the interstorey
    ``d_max`` or the roof-drift proxy.

    Args:
        ida_result: The :func:`~fea_toolkit.analysis.ida.run_ida` result dict.
        record_id: The record id (its flat-NPZ key segment).  Defaults to the
            record file's stem, sanitised of path separators.

    Returns:
        ``{array_name: np.ndarray}`` keyed per the ``IDA_*_ARRAYS`` schema
        (empty when *ida_result* is empty).
    """
    arrays: dict[str, np.ndarray] = {}
    if not ida_result:
        return arrays

    if record_id is None:
        record_id = Path(str(ida_result.get("record", "record"))).stem
    record_id = record_id.replace("/", "_").replace("\\", "_")

    arrays["ida/record_id"] = np.array([record_id], dtype=str)
    ci = ida_result.get("collapse_intensity")
    sa_t1_g = float(ida_result.get("Sa_T1_g", 1.0))
    gamma = float(ida_result.get("gamma", 1.0)) or 1.0
    collapse_sa_g = (ci * sa_t1_g) if ci is not None else np.nan
    # The collapse IM in physical units: ``collapse_scale × Sa(T1)/g``, and its
    # strength-normalised form ``(Sa,c/g)/γ`` (γ = Vy/W, unavailable for the
    # generic driver — 1.0).
    arrays["ida/collapse_Sa_T1_g"] = np.array([collapse_sa_g], dtype=float)
    arrays["ida/collapse_Sa_T1_gamma"] = np.array([collapse_sa_g / gamma], dtype=float)
    arrays[make_ida_key(record_id, "ida/{record}/scale")] = np.asarray(
        ida_result.get("intensities", []), dtype=float
    )
    arrays[make_ida_key(record_id, "ida/{record}/drift")] = np.asarray(
        ida_result.get("drifts", []), dtype=float
    )
    arrays[make_ida_key(record_id, "ida/{record}/converged")] = np.asarray(
        ida_result.get("converged", []), dtype=bool
    )
    arrays[make_ida_key(record_id, "ida/{record}/collapse_scale")] = np.asarray(
        ci if ci is not None else np.nan, dtype=float
    )
    arrays[make_ida_key(record_id, "ida/{record}/collapse_criterion")] = np.asarray(
        str(ida_result.get("collapse_criterion") or "none"), dtype=str
    )
    arrays[make_ida_key(record_id, "ida/{record}/Sa_T1_g")] = np.asarray(sa_t1_g, dtype=float)
    arrays[make_ida_key(record_id, "ida/{record}/source")] = np.asarray(
        str(ida_result.get("record", "")), dtype=str
    )
    measure = ida_result.get("drift_measure")
    if measure:
        arrays[make_ida_key(record_id, "ida/{record}/drift_measure")] = np.asarray(
            str(measure), dtype=str
        )
    sa_method = ida_result.get("sa_method")
    if sa_method:
        arrays[make_ida_key(record_id, "ida/{record}/sa_method")] = np.asarray(
            str(sa_method), dtype=str
        )

    scalar_specs: dict[str, tuple[str, str]] = {
        "collapse_drift": ("collapse_drift", "float"),
        "tolerance": ("tolerance", "float"),
        "max_scale": ("max_scale", "float"),
        "T1": ("T1", "float"),
    }
    for field, (key_name, dtype) in scalar_specs.items():
        value = ida_result.get(field)
        if value is None:
            continue
        arrays[f"ida/{key_name}"] = np.asarray(value, dtype=dtype)

    return arrays


def _merge_ida_transient(arrays: dict[str, Any], ida_transient: dict[str, Any]) -> None:
    """Merge an IDA history's transient block, rejecting a case-name collision.

    :func:`collect_ida_transient_arrays` names its case ``ida_<record>``; if the
    caller also supplied a transient run under that exact case name, an
    ``arrays.update`` would silently combine two unrelated histories.  Reject
    the overlap instead of merging them.
    """
    overlap = set(arrays) & set(ida_transient)
    if overlap:
        raise ValueError(
            "IDA transient history collides with an existing transient case "
            f"({sorted(overlap)[:5]} ...); give the IDA record a unique name so "
            "separate histories cannot be combined"
        )
    arrays.update(ida_transient)


def collect_ida_transient_arrays(ida_result: dict[str, Any]) -> dict[str, np.ndarray]:
    """Collect the collapse-rung transient block from a generic ``run_ida`` result.

    The generic :func:`~fea_toolkit.analysis.ida.run_ida` driver retains the
    full time-history response of the first rung that collapsed (its
    ``transient`` field) so a standalone plotter can render the response at the
    extreme intensity, beyond the scalar drift ladder.  This wraps that history
    under a ``transient/ida_<record>/...`` block via
    :func:`collect_transient_arrays`.

    Args:
        ida_result: The :func:`~fea_toolkit.analysis.ida.run_ida` result dict.

    Returns:
        ``{array_name: np.ndarray}`` (empty when the result carries no transient
        history).
    """
    transient = ida_result.get("transient")
    if not transient or "times" not in transient:
        return {}
    record_id = Path(str(ida_result.get("record", "record"))).stem
    record_id = record_id.replace("/", "_").replace("\\", "_")
    case = dict(transient)
    # The scale that produced the retained history is distinct from the reported
    # collapse intensity (``ida/{record}/collapse_scale``): persist it alongside
    # the block so a reader can tell the two apart.
    transient_scale = ida_result.get("transient_scale")
    if transient_scale is not None:
        case["transient_scale"] = float(transient_scale)
    return collect_transient_arrays({f"ida_{record_id}": case})


def write_pushover_results_npz(
    path: str,
    mesh_model: "MeshModel",
    step_results: list[dict[str, Any]],
    direction: str = "+X",
    load_type: Optional[str] = None,
    pushover_results: Optional[dict[str, Any]] = None,
    force_unit: Optional[str] = None,
    length_unit: Optional[str] = None,
    forces_coordinate_system: str = "local",
) -> str:
    """Write pushover step results to NPZ.

    Writes geometry arrays (from the MeshModel) plus pushover-specific
    per-step frame and shell forces.

    Args:
        path: Output ``.npz`` file path.
        mesh_model: MeshModel for geometry arrays.
        step_results: List of per-step dicts from
            ``AnalysisBuilder.pushover_step_results``.
        direction: Push direction label (e.g. ``"+X"``).
        load_type: Lateral load distribution (``"uniform"`` / ``"triangular"``
            / ``"mode1"``).  ``None`` reads it from *pushover_results*.
        pushover_results: Optional full result dict from
            ``AnalysisBuilder.run_pushover_analysis()``.  When provided,
            global arrays (step, control_disp, base_shear) are included.
        force_unit: Force-unit label for metadata.  ``None`` derives it
            from ``mesh_model.units`` via
            :func:`fea_toolkit.utils.force_unit_label`.
        length_unit: Length-unit label for metadata.  ``None`` derives it
            from ``mesh_model.units`` via
            :func:`fea_toolkit.utils.length_unit_label`.
        forces_coordinate_system: Coordinate system of the recorded frame
            end-force arrays.  Defaults to ``"local"`` — frame end-forces
            (``pushover/{direction}/{load_type}/frame_fx_i``, ...) are recorded in the
            element LOCAL coordinate system via the OpenSees "localForces"
            query.  If a caller passes a different value, the forces must
            already be in that coordinate system before collection.

    Returns:
        Absolute path to the saved file.
    """
    if forces_coordinate_system != "local":
        raise ValueError(
            f"forces_coordinate_system must be 'local', got {forces_coordinate_system!r}"
        )

    arrays: dict[str, np.ndarray] = {}

    # ── Geometry (from MeshModel) ─────────────────────────────
    # Build geometry from mesh_model using a minimal SAPModelData stub
    # that ``_collect_geometry`` can read.  Since MeshModel and SAPModelData
    # share the same field names for nodes/frames/areas, we can pass the
    # mesh_model directly via the mesh_model parameter.
    # We need an SAPModelData stub for the ``md`` parameter.
    from ..model.sap_data import SAPModelData

    stub_md = SAPModelData(
        nodes=mesh_model.nodes,
        restraints={},
        materials=mesh_model.materials,
        sections=mesh_model.sections,
        frame_elements=mesh_model.frame_elements,
        area_elements=mesh_model.area_elements,
        frame_assignments=mesh_model.frame_assignments,
        area_assignments=mesh_model.area_assignments,
        groups=mesh_model.groups,
        frame_auto_mesh={},
    )
    arrays.update(_collect_geometry(stub_md, mesh_model=mesh_model))

    # ── Pushover arrays ───────────────────────────────────────
    analysis_types: list[str] = ["pushover"]
    arrays.update(
        collect_pushover_arrays(
            mesh_model,
            step_results,
            direction=direction,
            load_type=load_type,
            pushover_results=pushover_results,
        )
    )

    # Derive unit labels from the model when not explicitly overridden
    force_unit = force_unit or force_unit_label(getattr(mesh_model, "units", {}))
    length_unit = length_unit or length_unit_label(getattr(mesh_model, "units", {}))

    # ── Metadata ──────────────────────────────────────────────
    arrays["analysis_types"] = np.array(analysis_types, dtype=str)
    arrays["force_unit"] = np.array([force_unit], dtype=str)
    arrays["length_unit"] = np.array([length_unit], dtype=str)
    arrays["created"] = np.array([datetime.datetime.now().isoformat()], dtype=str)
    arrays["forces_coordinate_system"] = np.array([forces_coordinate_system], dtype=str)
    # File-level schema marker — same key as ``write_results_npz``.
    arrays["schema_version"] = np.array([SCHEMA_VERSION], dtype=int)

    path = str(Path(path).resolve())
    # Pyright's numpy stub declares ``allow_pickle`` before ``**kwds``;
    # ``**dict[str, ndarray]`` expansion triggers a false-positive overlap
    # diagnostic on ``savez_compressed``.  Unpack via an ``Any`` reference —
    # runtime behaviour is unchanged.
    _arrays: Any = arrays
    np.savez_compressed(path, **_arrays)
    return path
