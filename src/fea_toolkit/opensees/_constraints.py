"""Analysis-builder mixin: edge constraints, nodes, and restraints."""

import logging
from typing import Any, Optional

import numpy as np
import openseespy.opensees as ops

from ..model.geometry import find_constraint_edges, get_local_axes
from ..model.sap_data import FrameElement

logger = logging.getLogger(__name__)

#: Base tag for soil/foundation-spring uniaxial materials — a dedicated band
#: clear of the other material blocks (panel zones 900001, merged
#: hinge+release 500000, brace-truss Hysteretic 100000, fiber 1000001, and the
#: standalone release block ``max(material_tags) + 1000``).
_SOIL_SPRING_MAT_BASE = 600000


class ConstraintMixin:
    """Edge-constraint application, node/restraint creation, and connectivity diagnostics."""

    def _reapply_edge_constraints(self, scale: float = 1.0) -> None:
        """Re-apply saved edge constraints after a domain rebuild.

        Iterates ``self._saved_edge_constraints`` (populated when
        :meth:`apply_edge_constraints` was first called) and re-applies
        each saved batch.  Used after ``build_domain()`` wipes the
        OpenSees domain (e.g. during pushover fiber-section rebuild).

        A no-op when ``auto_edge_constraints`` is enabled: ``build_domain()``
        already re-detected and applied the constraints for this cycle, so
        re-applying the saved batch here would double them up.
        """
        if self.config.get("auto_edge_constraints", False):
            return
        if not self._saved_edge_constraints:
            return
        for args in self._saved_edge_constraints:
            coarse_edges, fine_nodes, coarse_elems, tolerance, k, verbose = args
            if scale != 1.0 and k is not None:
                k = k * scale
            self.apply_edge_constraints(
                coarse_edges=coarse_edges,
                fine_nodes=fine_nodes,
                coarse_elements=coarse_elems,
                tolerance=tolerance,
                penalty_stiffness=k,
                verbose=verbose or self.config.get("verbose", False),
            )

    def _apply_rigid_bodies(self) -> int:
        """Apply SAP2000 ``BODY`` constraints as rigid MPCs.

        Each ``CONSTRAINT DEFINITIONS - BODY`` group ties its joints into a
        rigid body.  When all six constraint DOF flags (``UX``, ``UY``,
        ``UZ``, ``RX``, ``RY``, ``RZ``) are enabled, the group is reproduced
        with one ``ops.rigidLink('beam', master, slave)`` MPC per slave node
        — the same 6-DOF rigid-link mechanism used for frame end offsets.
        A partial flag set containing only translational DOFs (``UX`` /
        ``UY`` / ``UZ``) is tied with ``ops.equalDOF(master, slave,
        *enabled_dofs)``, which is exact for separated joints because no
        rotation is involved; a group with no enabled DOFs is skipped.  A
        partial set that enables any rotational DOF is **rejected** (see
        *Raises*): the rigid-body offset couples the slave's motion to the
        master's rotation, which ``ops.equalDOF`` ignores and only
        coordinate-dependent ``ops.equationConstraint`` MPCs can express —
        and those are incompatible with the active ``Transformation``
        handler.  Omitting the tie leaves the previously coupled joints free
        to move independently, which makes the model softer (most visibly in
        torsion and transverse sway).

        The group's master is the node nearest its 3-D centroid, so the
        retained DOFs sit inside the body.  Groups with fewer than two
        surviving nodes are skipped, as are nodes missing from the domain.

        A failed ``ops.rigidLink`` / ``ops.equalDOF`` call is logged and
        re-raised, so
        :meth:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder.build_domain`
        cannot return a domain with a partially applied body.

        Disabled with ``apply_rigid_bodies: False`` in the config.

        Returns:
            Number of rigid bodies applied.

        Raises:
            RuntimeError: If a partial ``BODY`` group enables a rotational
                DOF (its rigid-body offset cannot be represented by
                ``ops.equalDOF``), or if an ``ops.rigidLink`` /
                ``ops.equalDOF`` call fails — an incomplete domain must never
                reach analysis.
        """
        if not self.config.get("apply_rigid_bodies", True):
            return 0
        components = getattr(self.mesh_model, "rigid_body_components", None) or []
        applied = 0
        for name, node_ids, dof_flags in components:
            tags: list[int] = []
            for nid in node_ids:
                nd = self.mesh_model.nodes.get(nid)
                if nd is None:
                    continue
                try:
                    ops.nodeCoord(nd.node_tag)
                except Exception:
                    continue
                tags.append(nd.node_tag)
            if len(tags) < 2:
                continue
            master = self._select_rigid_body_master(tags)
            # All six flags → full rigid body; a translation-only partial set
            # is tied with equalDOF (a rotational partial set is rejected
            # below).  ``enumerate(..., start=1)`` maps the flag order
            # [UX, UY, UZ, RX, RY, RZ] onto OpenSees DOF numbers 1..6.
            full_rigid = all(dof_flags)
            enabled_dofs = [dof for dof, enabled in enumerate(dof_flags, start=1) if enabled]
            if not full_rigid and not enabled_dofs:
                continue
            # A partial set that enables any rotational DOF (4-6) cannot be
            # represented between separated joints: the rigid-body offset
            # (θ_m × r) couples the slave's motion to the master's rotation,
            # which ``ops.equalDOF`` ignores and only coordinate-dependent
            # ``ops.equationConstraint`` MPCs can express — and those are
            # incompatible with the active ``Transformation`` handler.  Reject
            # rather than silently changing the tie semantics.
            rotational = [dof for dof in enabled_dofs if dof >= 4]
            if not full_rigid and rotational:
                raise RuntimeError(
                    f"Partial BODY constraint '{name}' enables rotational DOF(s) "
                    f"{rotational}, which cannot be represented between separated "
                    "joints: the rigid-body offset requires coordinate-dependent "
                    "equationConstraint MPCs that the Transformation constraint "
                    "handler cannot process (and equalDOF would silently change "
                    "the tie semantics).  Disable it with apply_rigid_bodies: False "
                    "or remove the rotational flags."
                )
            for slave in tags:
                if slave == master:
                    continue
                try:
                    if full_rigid:
                        ops.rigidLink("beam", master, slave)
                    else:
                        ops.equalDOF(master, slave, *enabled_dofs)
                except Exception as exc:
                    logger.warning(
                        "BODY constraint '%s' failed (master=%d, slave=%d, "
                        "full_rigid=%s, dofs=%s): %s",
                        name,
                        master,
                        slave,
                        full_rigid,
                        enabled_dofs,
                        exc,
                    )
                    raise RuntimeError(
                        f"Failed to apply BODY constraint '{name}' "
                        f"(master={master}, slave={slave}): {exc}"
                    ) from exc
            applied += 1
        if applied:
            self._log.info("constraints", f"Applied {applied} rigid-body constraint(s) (BODY).")
        return applied

    @staticmethod
    def _select_rigid_body_master(tags):
        """Select the node tag nearest the 3-D centroid of the group.

        Args:
            tags: Sequence of OpenSees node tags in the body group.

        Returns:
            The tag whose coordinates are nearest the group centroid.
        """
        coords = {t: tuple(ops.nodeCoord(t)[:3]) for t in tags}
        n = len(coords)
        cx = sum(c[0] for c in coords.values()) / n
        cy = sum(c[1] for c in coords.values()) / n
        cz = sum(c[2] for c in coords.values()) / n
        return min(
            tags,
            key=lambda t: (
                (coords[t][0] - cx) ** 2 + (coords[t][1] - cy) ** 2 + (coords[t][2] - cz) ** 2
            ),
        )

    def _node_tag_from_id(self, node_id: str) -> Optional[int]:
        """Return numeric tag for a node, or None if not found."""
        node = self.mesh_model.nodes.get(node_id)
        if node:
            return node.node_tag
        return None

    def _get_shell_area_ids(self) -> set:
        """Return the set of area element IDs that became actual shell elements.

        When ``create_shells`` is ``False`` (no shells built), all areas
        are still returned to support diagnostic detection of unconnected
        edges before deciding whether to create shells.
        """
        return {
            aid
            for aid in self.mesh_model.area_elements
            if not getattr(self.mesh_model.area_elements[aid], "inactive", False)
        }

    def _get_local_axes(self, elem: FrameElement):
        """Return local (vx, vy, vz) unit vectors for a frame element.

        Args:
            elem: Frame element from the MeshModel.

        Returns:
            Local x, y, z unit vectors (3-element each).
        """
        node_i = self.mesh_model.nodes[elem.node_i]
        node_j = self.mesh_model.nodes[elem.node_j]
        coords_i = ops.nodeCoord(node_i.node_tag)
        coords_j = ops.nodeCoord(node_j.node_tag)
        vec_x = np.array(coords_j) - np.array(coords_i)
        return get_local_axes(vec_x, getattr(elem, "angle", 0.0))

    def _global_to_local(self, elem: FrameElement, vec: np.ndarray) -> np.ndarray:
        """Transform a vector from global to local coordinates.

        Args:
            elem: Frame element defining the local coordinate system.
            vec: 3-element vector in global coordinates.

        Returns:
            3-element vector in local coordinates.
        """
        vx, vy, vz = self._get_local_axes(elem)
        T = np.vstack([vx, vy, vz])
        return T @ vec

    def apply_edge_constraints(
        self,
        coarse_edges: Optional[list[tuple[int, int]]] = None,
        fine_nodes: Optional[list[int]] = None,
        coarse_elements: Optional[list[int]] = None,
        tolerance: float = 1e-4,
        penalty_stiffness: Optional[float] = None,
        verbose: bool = True,
        spring_scale: float = 1.0,
    ) -> int:
        """Apply edge constraints using the configured ``constraint_method``.

        Delegates to :meth:`apply_spring_edge_constraints` or
        :meth:`_apply_penalty_edge_constraints` based on
        ``self.config['constraint_method']``.

        * ``"spring"`` (default) — creates ``twoNodeLink`` spring elements.
        * ``"penalty"`` — uses ``equationConstraint`` MPCs + Penalty handler.

        Args:
            spring_scale: Scale factor applied to the spring stiffness on the
                ``"spring"`` path (ignored by the ``"penalty"`` path).  Used to
                honour ``pushover_spring_scale`` when the automatic-mode path
                creates the springs during ``build_domain``.

        See :meth:`apply_spring_edge_constraints` and
        :meth:`_apply_penalty_edge_constraints` for full parameter docs.
        """
        method = self.config.get("constraint_method", "spring")
        if method == "spring":
            return self.apply_spring_edge_constraints(
                coarse_edges=coarse_edges,
                fine_nodes=fine_nodes,
                coarse_elements=coarse_elements,
                tolerance=tolerance,
                penalty_stiffness=penalty_stiffness,
                verbose=verbose,
                spring_scale=spring_scale,
            )
        if method == "penalty":
            return self._apply_penalty_edge_constraints(
                coarse_edges=coarse_edges,
                fine_nodes=fine_nodes,
                coarse_elements=coarse_elements,
                tolerance=tolerance,
                verbose=verbose,
            )
        raise ValueError(f"Unknown constraint_method '{method}'. Choose 'spring' or 'penalty'.")

    def apply_detected_edge_constraints(self, spring_scale: float = 1.0) -> int:
        """Detect coarse-fine shell-mesh tears and tie them with edge constraints.

        Runs :func:`~fea_toolkit.model.geometry.find_constraint_edges` on the
        frozen :class:`~fea_toolkit.model.mesh_model.MeshModel`, converts each
        detected tear into the ``(coarse_edge, fine_nodes)`` form
        :meth:`apply_edge_constraints` expects, and applies it.  ``fine_nodes``
        and ``coarse_edges`` are deduplicated first — a reversed edge endpoint
        pair counts as the same edge — so a tear node reported by several
        overlapping detection results never produces duplicate springs.  This
        is the declarative equivalent of the hand-rolled detect-then-apply
        block in the Admin-building scripts, gated by the
        ``auto_edge_constraints`` config flag in
        :meth:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder.build_domain`.

        Args:
            spring_scale: Scale factor applied to the spring stiffness when the
                constraints are created here (the automatic-mode path).  Used
                by :meth:`rebuild_with_fiber_sections` to honour
                ``pushover_spring_scale`` without a duplicate re-apply.

        Returns:
            Number of constraints applied (springs or MPCs, per
            ``constraint_method``).  ``0`` when no tear is detected.
        """
        raw_edges = find_constraint_edges(
            self.mesh_model.area_elements,
            self.mesh_model.area_assignments,
            self.mesh_model.nodes,
            frame_elements=self.mesh_model.frame_elements,
            frame_assignments=self.mesh_model.frame_assignments,
        )
        if not raw_edges:
            return 0

        coarse_pair_set: set[tuple[int, int]] = set()
        fine_node_set: set[int] = set()
        for _merged, master_chain, slave_nodes, *_type_labels in raw_edges:
            # A master chain of 3+ nodes spans adjacent coarse segments; emit
            # one edge per segment so each slave ties to the two master nodes
            # that surround it — collapsing the chain to its two endpoints
            # would drop the intermediate coarse master.
            master_tags: list[int] = []
            for nid, _t in master_chain:
                tag = self.mesh_model.nodes[nid].node_tag
                if tag is not None:
                    master_tags.append(tag)
            for i in range(len(master_tags) - 1):
                a, b = master_tags[i], master_tags[i + 1]
                if a != b:
                    # Normalise the endpoints so a reversed pair counts as the
                    # same edge (dedup), and never emit a duplicate spring.
                    coarse_pair_set.add((min(a, b), max(a, b)))
            for nid, _t in slave_nodes:
                tag = self.mesh_model.nodes[nid].node_tag
                if tag is not None:
                    fine_node_set.add(tag)

        coarse_pairs = sorted(coarse_pair_set)
        fine_nodes = sorted(fine_node_set)

        return self.apply_edge_constraints(
            coarse_edges=coarse_pairs,
            fine_nodes=fine_nodes or None,
            spring_scale=spring_scale,
        )

    def apply_spring_edge_constraints(
        self,
        coarse_edges: Optional[list[tuple[int, int]]] = None,
        fine_nodes: Optional[list[int]] = None,
        coarse_elements: Optional[list[int]] = None,
        tolerance: float = 1e-4,
        penalty_stiffness: Optional[float] = None,
        verbose: bool = True,
        spring_scale: float = 1.0,
    ) -> int:
        """Tie slave nodes to master edges using stiff zero-length spring
        elements (``twoNodeLink``) instead of ``equationConstraint`` MPCs.

        Spring elements create a **flexible** connection whose stiffness
        is controlled by *penalty_stiffness*.  The auto-computed default
        targets ~100× the shell in-plane stiffness (E·t).

        Each slave node is tied to both ends of its nearest master edge
        via two spring elements with stiffness weighted by interpolation
        factors N₁, N₂ (proximity along the edge).

        Args:
            coarse_edges: Explicit master edge node pairs ``(n1, n2)``.
            fine_nodes: Slave node candidates.  ``None`` = auto-detect.
            coarse_elements: Auto-extract master edges from element tags.
            tolerance: Max perpendicular distance for slave detection.
            penalty_stiffness: Spring stiffness per DOF.  ``None`` = auto.
            verbose: Deprecated; verbosity is now controlled by the builder's log.
            spring_scale: Multiplier applied to the (auto or explicit) spring
                stiffness, used to honour ``pushover_spring_scale`` when the
                springs are created during ``build_domain``.

        Returns:
            Number of ``twoNodeLink`` elements created (2 per slave-edge pair).
        """
        # ── Resolve master edges ──────────────────────────────────
        edge_set: set = set()
        if coarse_elements is not None:
            for etag in coarse_elements:
                try:
                    nodes = ops.eleNodes(int(etag))
                except Exception:
                    continue
                for j in range(len(nodes)):
                    n1, n2 = nodes[j], nodes[(j + 1) % len(nodes)]
                    edge_set.add((min(n1, n2), max(n1, n2)))
        if coarse_edges is not None:
            for n1, n2 in coarse_edges:
                t1 = self._node_tag_from_id(str(n1)) if not isinstance(n1, int) else n1
                t2 = self._node_tag_from_id(str(n2)) if not isinstance(n2, int) else n2
                if t1 is None:
                    t1 = int(n1)
                if t2 is None:
                    t2 = int(n2)
                edge_set.add((min(t1, t2), max(t1, t2)))
        if not edge_set:
            self._log.debug("constraints", "No master edges — nothing to constrain.")
            return 0

        # ── Resolve slave nodes ───────────────────────────────────
        if fine_nodes is not None:
            slave_candidates = []
            for n in fine_nodes:
                tag = self._node_tag_from_id(str(n)) if not isinstance(n, int) else n
                slave_candidates.append(tag if tag is not None else int(n))
        else:
            shell_ids = self._get_shell_area_ids()
            all_nodes: set = set()
            for eid in shell_ids:
                for n_id in self.mesh_model.area_elements[eid].node_ids:
                    tag = self._node_tag_from_id(n_id)
                    if tag is not None:
                        all_nodes.add(tag)
            slave_candidates = sorted(all_nodes)

        # ── Auto stiffness ────────────────────────────────────────
        if penalty_stiffness is None:
            avg_Et = 0.0
            _count = 0
            for _aid in self.mesh_model.area_elements:
                if getattr(self.mesh_model.area_elements[_aid], "inactive", False):
                    continue
                _sec_name = self.mesh_model.area_assignments.get(_aid)
                if _sec_name:
                    _sec = self.mesh_model.sections.get(_sec_name)
                    if _sec and hasattr(_sec, "thickness") and _sec.thickness > 0:
                        _mat = self.mesh_model.materials.get(_sec.material)
                        if _mat and _mat.E_mod > 0:
                            avg_Et += _mat.E_mod * _sec.thickness
                            _count += 1
            if _count > 0:
                avg_Et /= _count
                penalty_stiffness = 100.0 * avg_Et
                self._log.debug(
                    "constraints",
                    f"Spring stiffness auto: E·t_avg = {avg_Et:.3e}, "
                    f"k = {penalty_stiffness:.3e}  "
                    f"(scanned {_count} shell element(s))",
                )
            else:
                _E = 2e8  # KN/m² (200 GPa steel)
                _t = 0.15  # m (typical slab)
                penalty_stiffness = 100.0 * _E * _t
                self._log.debug(
                    "constraints",
                    f"Spring stiffness auto: using fallback k = {penalty_stiffness:.3e}",
                )

        # Apply the requested scale (e.g. ``pushover_spring_scale``) once, at
        # creation time — the automatic-mode path re-creates the springs on
        # every build, so the scale must land here rather than on a re-apply.
        if spring_scale != 1.0:
            penalty_stiffness = penalty_stiffness * spring_scale

        # ── Find tags ─────────────────────────────────────────────
        max_elem = max(
            (
                e.elem_tag
                for e in self.mesh_model.frame_elements.values()
                if hasattr(e, "elem_tag") and e.elem_tag is not None
            ),
            default=0,
        )
        try:
            active = ops.getEleTags()
            if active:
                max_elem = max(max_elem, *active)
        except Exception:
            pass
        ele_tag = max_elem + 100_000
        mat_tag = ele_tag + 50_000

        # ── Apply springs ─────────────────────────────────────────
        count = 0
        for m1_id, m2_id in edge_set:
            try:
                c1 = np.array(ops.nodeCoord(m1_id))
                c2 = np.array(ops.nodeCoord(m2_id))
            except Exception:
                continue
            edge_vec = c2 - c1
            edge_len = float(np.linalg.norm(edge_vec))
            if edge_len < 1e-12:
                continue

            for s_id in slave_candidates:
                if s_id in (m1_id, m2_id):
                    continue
                try:
                    cs = np.array(ops.nodeCoord(s_id))
                except Exception:
                    continue
                cross = float(np.linalg.norm(np.cross(cs - c1, cs - c2)))
                if cross / max(edge_len, 1e-12) > tolerance:
                    continue
                proj = float(np.dot(cs - c1, edge_vec)) / edge_len
                if proj <= 0.0 or proj >= edge_len:
                    continue
                N2 = proj / edge_len
                N1 = 1.0 - N2

                for master, weight in ((m1_id, N1), (m2_id, N2)):
                    if weight < 1e-12:
                        continue
                    k = penalty_stiffness * weight
                    ops.uniaxialMaterial("Elastic", mat_tag, k)
                    ops.element(
                        "twoNodeLink",
                        ele_tag,
                        int(s_id),
                        int(master),
                        "-mat",
                        mat_tag,
                        mat_tag,
                        mat_tag,
                        mat_tag,
                        mat_tag,
                        mat_tag,
                        "-dir",
                        1,
                        2,
                        3,
                        4,
                        5,
                        6,
                    )
                    self._log.debug(
                        "constraints",
                        f"Spring constraint: node {s_id} → master {master}  "
                        f"(k={k:.2e}, w={weight:.3f})",
                    )
                    ele_tag += 1
                    mat_tag += 1
                    count += 1

        if count:
            self._edge_constraint_method = "spring"
            if coarse_edges is not None or coarse_elements is not None:
                # Save arguments so they can be re-applied after a
                # domain rebuild (pushover switches to fiber sections).
                # Single-entry list: edge constraints are applied as one
                # batch per analysis cycle.
                self._saved_edge_constraints = [
                    (
                        coarse_edges,
                        fine_nodes,
                        coarse_elements,
                        tolerance,
                        penalty_stiffness,
                        verbose,
                    )
                ]
            self._log.info("constraints", f"Applied {count} spring element(s).")

        return count

    def _apply_penalty_edge_constraints(
        self,
        coarse_edges: Optional[list[tuple[int, int]]] = None,
        fine_nodes: Optional[list[int]] = None,
        coarse_elements: Optional[list[int]] = None,
        tolerance: float = 1e-4,
        verbose: bool = True,
    ) -> int:
        """Apply edge constraints using ``equationConstraint`` MPCs with
        the Penalty constraint handler.

        Unaligned slave nodes that lie on coarse-mesh edges are tied via
        ``ops.equationConstraint()`` with interpolation weights based on
        their position along the edge.  All six DOFs are constrained.

        The Penalty handler is required — ``Transformation`` cannot
        process ``equationConstraint`` MPCs.

        Note:
            ``ops.equationConstraint`` requires OpenSeesPy >= 3.8.0.0.
            On Linux that build (``openseespylinux`` 3.8.0.0) is only
            published for Python >= 3.12, so Python 3.9-3.11 resolves
            OpenSeesPy 3.7.1.2, which does not provide the command.
            Use ``constraint_method="spring"`` in that case.

        Args:
            coarse_edges: Explicit master edge node pairs.
            fine_nodes: Slave node IDs.  ``None`` = all shell nodes.
            coarse_elements: Auto-extract master edges from element tags.
            tolerance: Max perpendicular distance to consider a slave
                node "on the edge".
            verbose: Deprecated; verbosity is now controlled by the builder's log.

        Returns:
            Number of multi-point constraints applied.

        Raises:
            RuntimeError: If the installed OpenSeesPy does not provide
                ``ops.equationConstraint``.
        """
        if not hasattr(ops, "equationConstraint"):
            raise RuntimeError(
                "constraint_method='penalty' requires ops.equationConstraint(), which the "
                "installed OpenSeesPy does not provide.  That command needs OpenSeesPy "
                ">= 3.8.0.0; on Linux the 3.8.0.0 build (openseespylinux) requires "
                "Python >= 3.12, so Python 3.9-3.11 resolves OpenSeesPy 3.7.1.2 without "
                "it.  Use constraint_method='spring', or run on Python >= 3.12."
            )

        # ── Resolve master edges ────────────────────────────────────
        edge_set: set = set()
        if coarse_elements is not None:
            for etag in coarse_elements:
                try:
                    nodes = ops.eleNodes(int(etag))
                except Exception:
                    continue
                for j in range(len(nodes)):
                    n1 = nodes[j]
                    n2 = nodes[(j + 1) % len(nodes)]
                    edge_set.add((min(n1, n2), max(n1, n2)))
        if coarse_edges is not None:
            for n1, n2 in coarse_edges:
                t1 = self._node_tag_from_id(str(n1)) if not isinstance(n1, int) else n1
                t2 = self._node_tag_from_id(str(n2)) if not isinstance(n2, int) else n2
                if t1 is None:
                    t1 = int(n1)
                if t2 is None:
                    t2 = int(n2)
                edge_set.add((min(t1, t2), max(t1, t2)))
        if not edge_set:
            self._log.debug("constraints", "No master edges provided — nothing to constrain.")
            return 0

        # ── Resolve slave nodes ─────────────────────────────────────
        if fine_nodes is not None:
            slave_candidates = []
            for n in fine_nodes:
                tag = self._node_tag_from_id(str(n)) if not isinstance(n, int) else n
                if tag is None:
                    tag = int(n)
                slave_candidates.append(tag)
        else:
            shell_area_ids = self._get_shell_area_ids()
            all_nodes: set = set()
            for eid in shell_area_ids:
                elem = self.mesh_model.area_elements[eid]
                for n_id in elem.node_ids:
                    tag = self._node_tag_from_id(n_id)
                    if tag is not None:
                        all_nodes.add(tag)
            slave_candidates = sorted(all_nodes)

        # ── Apply constraints ───────────────────────────────────────
        count = 0
        for m1_id, m2_id in edge_set:
            try:
                c1 = np.array(ops.nodeCoord(m1_id))
                c2 = np.array(ops.nodeCoord(m2_id))
            except Exception:
                continue
            edge_vec = c2 - c1
            edge_len = np.linalg.norm(edge_vec)
            if edge_len < 1e-12:
                continue

            for s_id in slave_candidates:
                if s_id in (m1_id, m2_id):
                    continue
                try:
                    cs = np.array(ops.nodeCoord(s_id))
                except Exception:
                    continue

                cross_prod = np.cross(cs - c1, cs - c2)
                distance = np.linalg.norm(cross_prod) / edge_len
                if distance > tolerance:
                    continue

                proj = np.dot(cs - c1, edge_vec) / edge_len
                if 0.0 < proj < edge_len:
                    N2 = proj / edge_len
                    N1 = 1.0 - N2
                    for dof in range(1, 7):
                        ops.equationConstraint(
                            int(s_id),
                            dof,
                            1.0,
                            int(m1_id),
                            dof,
                            -N1,
                            int(m2_id),
                            dof,
                            -N2,
                        )
                    count += 1
                    self._log.debug(
                        "constraints",
                        f"Edge constraint: node {s_id} → edge ({m1_id}–{m2_id})  "
                        f"(N1={N1:.3f}, N2={N2:.3f})",
                    )

        if count:
            self._edge_constraint_method = "penalty"
            if coarse_edges is not None or coarse_elements is not None:
                self._saved_edge_constraints = [
                    (
                        coarse_edges,
                        fine_nodes,
                        coarse_elements,
                        tolerance,
                        None,
                        verbose,
                    )
                ]
            self._log.info(
                "constraints",
                f"Applied {count} edge constraint(s). Solver will use Penalty handler.",
            )

        return count

    def detect_unconnected_edges(
        self,
        tolerance: float = 1e-4,
        include_frame_connections: bool = False,
    ) -> list[dict[str, Any]]:
        """Scan shell elements and report fine-mesh nodes that sit on
        coarse-mesh edges without being directly connected.

        This is a **diagnostic** tool — it identifies locations where
        SAP2000 would apply Auto Edge Constraints.  Use its output to
        build the mapping for :meth:`apply_edge_constraints`.

        Args:
            tolerance: Maximum perpendicular distance from a node to a
                line segment for it to be considered "on the edge".
            include_frame_connections: Also check whether frame element
                nodes align with shell edges.

        Returns:
            List of dicts with keys ``slave_node``, ``master_node_i``,
            ``master_node_j``, ``coords``, ``N1``, ``N2``, ``edge_length``,
            ``distance``.
        """
        reports: list[dict[str, Any]] = []

        shell_area_ids = self._get_shell_area_ids()
        if not shell_area_ids:
            return reports

        edge_set: set = set()
        for eid in shell_area_ids:
            elem = self.mesh_model.area_elements[eid]
            nodes = elem.node_ids
            for j in range(len(nodes)):
                t1 = self._node_tag_from_id(nodes[j])
                t2 = self._node_tag_from_id(nodes[(j + 1) % len(nodes)])
                if t1 is None or t2 is None:
                    continue
                edge_set.add((min(t1, t2), max(t1, t2)))
        all_edges = list(edge_set)

        if not all_edges:
            return reports

        shell_node_set: set = set()
        for eid in shell_area_ids:
            elem = self.mesh_model.area_elements[eid]
            for n_id in elem.node_ids:
                tag = self._node_tag_from_id(n_id)
                if tag is not None:
                    shell_node_set.add(tag)

        if include_frame_connections:
            for eid, elem in self.mesh_model.frame_elements.items():
                for n_id in (elem.node_i, elem.node_j):
                    tag = self._node_tag_from_id(n_id)
                    if tag is not None:
                        shell_node_set.add(tag)

        all_slave_nodes = sorted(shell_node_set)

        for m1_tag, m2_tag in all_edges:
            try:
                c1 = np.array(ops.nodeCoord(m1_tag))
                c2 = np.array(ops.nodeCoord(m2_tag))
            except Exception:
                continue

            edge_vec = c2 - c1
            edge_len = np.linalg.norm(edge_vec)
            if edge_len < 1e-12:
                continue

            for s_tag in all_slave_nodes:
                if s_tag in (m1_tag, m2_tag):
                    continue
                try:
                    cs = np.array(ops.nodeCoord(s_tag))
                except Exception:
                    continue

                cross_prod = np.cross(cs - c1, cs - c2)
                distance = np.linalg.norm(cross_prod) / edge_len

                if distance > tolerance:
                    continue

                proj = np.dot(cs - c1, edge_vec) / edge_len
                if 0.0 < proj < edge_len:
                    N2 = proj / edge_len
                    N1 = 1.0 - N2
                    reports.append(
                        {
                            "slave_node": s_tag,
                            "master_node_i": m1_tag,
                            "master_node_j": m2_tag,
                            "coords": tuple(cs),
                            "master_coords_i": tuple(c1),
                            "master_coords_j": tuple(c2),
                            "N1": round(N1, 6),
                            "N2": round(N2, 6),
                            "edge_length": round(edge_len, 6),
                            "distance": round(distance, 8),
                        }
                    )

        return reports

    def _create_nodes(self) -> None:
        """Create OpenSees nodes from MeshModel nodes.

        Unconnected opening (void) corner nodes now live in ``orphan_nodes``
        (not ``nodes``), so they are never created here.  The
        ``opening_node_ids`` skip is retained defensively for any opening
        corner that is also referenced by a real element.
        """
        self._created_node_tags = set()
        skip = getattr(self.mesh_model, "opening_node_ids", set()) or set()
        for node_id, node in self.mesh_model.nodes.items():
            if node_id in skip:
                continue
            tag = node.node_tag
            ops.node(tag, node.x, node.y, node.z)
            self._created_node_tags.add(tag)

    def _create_point_springs(self) -> None:
        """Emit SAFE soil/foundation point supports as ``zeroLength`` elements.

        Each resolved :class:`~fea_toolkit.model.mesh_model.NodalSpring`
        anchors a coincident, fully-fixed ground node to its model node via a
        ``zeroLength`` carrying one uniaxial material per enabled DOF, with the
        ground node as node i and the model node as node j.  Linear DOFs use
        ``Elastic``; DOFs flagged ``compression_only`` use the elastic-no-tension
        ``ENT`` material when ``soil_spring_compression_only`` is enabled
        (otherwise they stay linear, so the domain still solves under a linear
        static analysis).  A spring whose stiffness vector is all zeros is
        skipped before any ground node is created.  Runs last in ``build_domain``
        so its tag allocation sees every element already created.
        """
        springs = getattr(self.mesh_model, "point_springs", None) or []
        if not springs or not self.config.get("build_soil_springs", True):
            return

        use_ent = bool(self.config.get("soil_spring_compression_only", False))

        # Fresh node tags above everything created so far (model + hinge /
        # release / bond-slip nodes all recorded in _created_node_tags).
        next_node_tag = max(self._created_node_tags, default=0) + 1

        # Element tags must clear every tag already in the OpenSees domain plus
        # reserved rigid-offset-link tags (cf. _create_member_releases).
        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max((r[3] for r in self._offset_rigid_links), default=0)
        next_tag = (
            max(
                max(
                    (e.elem_tag for e in self.mesh_model.frame_elements.values() if not e.inactive),
                    default=0,
                ),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )

        next_mat_tag = _SOIL_SPRING_MAT_BASE
        mat_cache: dict[tuple, int] = {}

        # Ground-node tags, keyed by the model node they anchor — the static
        # reaction extraction folds these back in so the reaction sum includes
        # the soil-spring forces (see ``_runner_static.run_static_analysis``).
        self._spring_ground_tags: list[tuple[str, int]] = []

        for spring in springs:
            nd = self.mesh_model.nodes.get(spring.node_id)
            if nd is None or not any(spring.stiffness):
                continue

            ground_tag = next_node_tag
            next_node_tag += 1
            ops.node(ground_tag, nd.x, nd.y, nd.z)
            ops.fix(ground_tag, 1, 1, 1, 1, 1, 1)
            self._created_node_tags.add(ground_tag)
            self._spring_ground_tags.append((spring.node_id, ground_tag))

            dirs: list[int] = []
            mats: list[int] = []
            for dof in range(1, 7):
                k = spring.stiffness[dof - 1]
                if k == 0.0:
                    continue
                compression = use_ent and dof in spring.compression_only
                key = (round(k, 6), compression)
                mat_tag = mat_cache.get(key)
                if mat_tag is None:
                    mat_tag = next_mat_tag
                    next_mat_tag += 1
                    if compression:
                        ops.uniaxialMaterial("ENT", mat_tag, k)
                    else:
                        ops.uniaxialMaterial("Elastic", mat_tag, k)
                    mat_cache[key] = mat_tag
                dirs.append(dof)
                mats.append(mat_tag)

            # Ground node is node i, model node is node j: a zeroLength's
            # direction-3 (axial) deformation is then (disp_j - disp_i), so a
            # downward (-Z) model displacement is *compression* — exactly what
            # ``ENT`` resists — while uplift is tension, which ``ENT`` releases.
            ops.element(
                "zeroLength", next_tag, ground_tag, nd.node_tag, "-mat", *mats, "-dir", *dirs
            )
            next_tag += 1

        self._log.info("constraints", f"Created {len(springs)} soil/foundation point spring(s)")

    def _apply_restraints(self) -> None:
        """Apply boundary conditions from MeshModel restraints.

        Also propagates restraints from area corner nodes to intermediate
        mesh-created nodes along each edge of subdivided shell areas.
        Without this, ``ShellMITC4`` elements at restrained edges would
        have unrestrained intermediate nodes, creating a rotational
        mechanism (singular stiffness matrix).
        """
        import numpy as np

        # ``(node_tag, dof)`` pairs already constrained by an explicit restraint,
        # an edge-propagated restraint, or ``fix_shell_only_base`` — the
        # ``fix_shell_drilling`` pass below skips them to avoid a duplicate SP
        # constraint (OpenSees rejects re-fixing a constrained DOF).
        constrained_dofs: set[tuple[int, int]] = set()

        for node_id, restraint in self.mesh_model.restraints.items():
            nd = self.mesh_model.nodes.get(node_id)
            if nd is None:
                continue
            ops.fix(nd.node_tag, *restraint.dofs[:6])
            for dof, flag in enumerate(restraint.dofs[:6], start=1):
                if flag:
                    constrained_dofs.add((nd.node_tag, dof))

        # ── Propagate edge restraints to mesh nodes ──────────────
        # For each subdivided area parent, check if both corner nodes
        # along an edge have restraints.  If so, intermediate mesh
        # nodes inherit the AND (more-restrictive) combination.
        for aid, elem in self.mesh_model.area_elements.items():
            if not getattr(elem, "inactive", False):
                continue  # only look at subdivided parents
            if len(elem.node_ids) != 4:
                continue
            corners = list(elem.node_ids)  # 4 corner SAP node IDs
            edges = [(0, 1), (1, 2), (3, 2), (0, 3)]
            for ci, cj in edges:
                nid_i = corners[ci]
                nid_j = corners[cj]
                ri = self.mesh_model.restraints.get(nid_i)
                rj = self.mesh_model.restraints.get(nid_j)
                if ri is None or rj is None:
                    continue
                # AND of restraint DOFs (more restricted wins)
                combined = [min(ri.dofs[d], rj.dofs[d]) for d in range(6)]
                if sum(combined) == 0:
                    continue
                nd_i = self.mesh_model.nodes.get(nid_i)
                nd_j = self.mesh_model.nodes.get(nid_j)
                if nd_i is None or nd_j is None:
                    continue
                p_i = np.array([nd_i.x, nd_i.y, nd_i.z])
                p_j = np.array([nd_j.x, nd_j.y, nd_j.z])
                edge_vec = p_j - p_i
                edge_len_sq = np.dot(edge_vec, edge_vec)
                if edge_len_sq < 1e-12:
                    continue

                mesh_prefix = f"{aid}_mesh_"
                for nd in list(self.mesh_model.nodes.values()):
                    if not nd.node_id.startswith(mesh_prefix):
                        continue
                    if nd.node_id in self.mesh_model.restraints:
                        # Already fixed by the explicit-restraint loop above.
                        # The Preprocessor propagates edge restraints into
                        # ``mesh_model.restraints`` (geometry's
                        # ``_propagate_edge_restraints``), so re-applying the
                        # AND combination here would double-constrain the DOF
                        # and make OpenSees reject the duplicate SP_Constraint.
                        continue
                    p = np.array([nd.x, nd.y, nd.z])
                    t = np.dot(p - p_i, edge_vec) / edge_len_sq
                    if t < 1e-6 or t > 1 - 1e-6:
                        continue
                    proj = p_i + t * edge_vec
                    if np.linalg.norm(p - proj) > 0.01:
                        continue
                    ops.fix(nd.node_tag, *combined)
                    for dof, flag in enumerate(combined, start=1):
                        if flag:
                            constrained_dofs.add((nd.node_tag, dof))

        # ── Shell-only base drilling fix (build-time, opt-in) ──────
        # ``fix_shell_only_base`` upgrades shell-only base nodes to full fixity
        # *here, in the OpenSees domain*, so the MeshModel (and every other
        # analysis built from it) keeps the original pinned restraints.  Only
        # the currently-free DOFs are constrained, so a pinned node gains its
        # rotations without re-constraining its translations (which OpenSees
        # would reject as a duplicate SP constraint).
        if self.config.get("fix_shell_only_base"):
            from ..model.supports import shell_only_base_node_ids

            for node_id in sorted(shell_only_base_node_ids(self.mesh_model)):
                nd = self.mesh_model.nodes.get(node_id)
                if nd is None:
                    continue
                current = self.mesh_model.restraints.get(node_id)
                dofs = list(current.dofs[:6]) if current is not None else [0, 0, 0, 0, 0, 0]
                additions = [1 if flag == 0 else 0 for flag in dofs]
                if any(additions):
                    ops.fix(nd.node_tag, *additions)
                    for dof, flag in enumerate(additions, start=1):
                        if flag:
                            constrained_dofs.add((nd.node_tag, dof))

        # ── Shell drilling stabilisation (build-time, opt-in) ──────
        # ``fix_shell_drilling`` constrains the drilling rotation of every
        # shell-only node (an area node with no frame) to zero *here, in the
        # OpenSees domain only*.  Only the THIN family (DKT-based) has a null
        # drilling rotation; the THICK family carries Hughes–Brezzi drilling and
        # is left alone.  The rotation fixed is about the area's local normal
        # (mapped to the dominant global axis 4/5/6), not a blanket global R3 —
        # for a vertical wall the normal is horizontal, so R3 would be a bending
        # rotation.  See docs/dev_notes.md §36.
        if self.config.get("fix_shell_drilling"):
            from ..model.supports import shell_only_node_ids

            for node_id in sorted(shell_only_node_ids(self.mesh_model)):
                nd = self.mesh_model.nodes.get(node_id)
                if nd is None:
                    continue
                dof = self._shell_drilling_dof(node_id)
                if dof is None or (nd.node_tag, dof) in constrained_dofs:
                    continue
                flags = [0, 0, 0, 0, 0, 0]
                flags[dof - 1] = 1
                ops.fix(nd.node_tag, *flags)
                constrained_dofs.add((nd.node_tag, dof))

    def _shell_drilling_dof(self, node_id: str) -> Optional[int]:
        """Return the global rotation DOF of a thin shell-only node's drilling.

        Collects the areas referencing *node_id*; if any is thick
        (``ShellMITC4``/``ASDShellQ4`` — Hughes–Brezzi drilling) the node already
        has drilling stiffness and ``None`` is returned.  Otherwise the drilling
        rotation is about the area's local normal, mapped to the dominant global
        axis (``4`` = RX, ``5`` = RY, ``6`` = RZ); it is returned only when every
        thin area's normal is (near-)parallel **and axis-aligned**, because a
        mixed orientation makes the rotation axis ambiguous and a
        non-axis-aligned normal would need a local-basis restraint that is not
        yet supported (constraining its largest Cartesian component would
        wrongly impose a bending restraint).

        Args:
            node_id: The SAP node id of the shell-only node.
        """
        from .shell_families import resolved_shell_element, shell_family, shell_normal

        normals: list = []
        for aid, area in self.mesh_model.area_elements.items():
            if getattr(area, "inactive", False):
                continue  # an inactive (subdivided) parent is not emitted
            if node_id not in (getattr(area, "node_ids", None) or []):
                continue
            sec_name = self.mesh_model.area_assignments.get(aid, "")
            sec = self.mesh_model.sections.get(sec_name)
            props = self.mesh_model.area_element_properties.get(aid)
            is_layered = sec_name in self.mesh_model.layered_shell_sections
            quad = resolved_shell_element(sec, props, is_layered)
            if quad is None:
                continue  # loads-only area (no shell element)
            if shell_family(quad) == "thick":
                return None  # Hughes–Brezzi drilling already stabilises the node
            normal = shell_normal(area, self.mesh_model.nodes)
            if normal is not None:
                normals.append(normal)
        if not normals:
            return None
        ref = normals[0]
        if not all(abs(float(np.dot(ref, n))) > 0.99 for n in normals[1:]):
            self._log.warning(
                "constraints",
                f"shell-only node {node_id} spans areas with mixed normals — "
                "skipping the drilling fix (ambiguous rotation axis)",
            )
            return None
        dominant = int(np.argmax(np.abs(ref)))
        # Only an axis-aligned normal has a drilling rotation that coincides
        # with a single global rotation DOF.  A non-axis-aligned normal's
        # drilling would need a local-basis restraint (not yet supported), so
        # constraining its largest Cartesian component would wrongly impose a
        # bending restraint.  Reject it instead.
        if abs(abs(ref[dominant]) - 1.0) > 1e-6 or any(
            abs(ref[i]) > 1e-6 for i in range(3) if i != dominant
        ):
            self._log.warning(
                "constraints",
                f"shell-only node {node_id} has a non-axis-aligned normal — "
                "skipping the drilling fix (local-basis restraint unsupported)",
            )
            return None
        return dominant + 4
