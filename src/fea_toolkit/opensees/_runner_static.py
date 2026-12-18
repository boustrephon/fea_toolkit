"""Analysis-builder mixin: static analysis, seismic masses, and result extraction."""

import logging
import math
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
import openseespy.opensees as ops

from ..model.geometry import global_to_local, polygon_area_3d
from ..model.sap_data import FrameElement, SAPModelData
from ..model.tree_utils import collect_descendants
from ..utils import g_from_units

if TYPE_CHECKING:
    # pandas is not a required dependency — imported only at runtime
    # inside check_load_equilibrium().
    import pandas as pd

logger = logging.getLogger(__name__)


#: Force-based frame element types whose internal state determination diverges
#: under quasi-Newton (KrylovNewton) and line-search algorithms — the solver
#: fallback chain must stay Newton-only for these.
_FORCE_BASED_ELEMENTS = ("forcebeamcolumn", "nonlinearbeamcolumn", "beamwithhinges")


def _uses_force_based_elements(config: dict[str, Any]) -> bool:
    """Return True when *config* requests force-based fiber frame elements.

    ``forceBeamColumn`` / ``nonlinearBeamColumn`` / ``beamWithHinges`` invert the
    element flexibility matrix; KrylovNewton / NewtonLineSearch diverge their
    internal state determination (verified on the Duong flexure-shear benchmark,
    -2), so the solver fallback chain is restricted to Newton for these.
    """
    return (
        config.get("fiber_element_type", "dispBeamColumn") or ""
    ).lower() in _FORCE_BASED_ELEMENTS


def _resolve_algorithm(algo: str, is_linear: bool) -> str:
    """Resolve a ``solver_algorithm`` config value to a concrete OpenSees algorithm.

    ``"auto"`` (the default) selects a single direct solve (``"Linear"``) when the
    model is provably linear — mirroring SAP2000's linear static run — and the
    iterative ``"Newton"`` chain otherwise.  Any explicit algorithm name passes
    through unchanged.
    """
    if algo == "auto":
        return "Linear" if is_linear else "Newton"
    return algo


# ── Mass-source load direction → global-Z (downward-positive) factor ──
# SAP2000 defines the ``Gravity`` load direction as the negative global Z
# ("down"), whereas a Global-``Z`` direction load is positive-up.  The MASS
# SOURCE rule is to use the *net downward* load (downward → positive mass,
# upward → negative mass), so gravity-family loads are already
# downward-positive while Global-Z loads must be sign-flipped.  Directions
# with no global-Z component (horizontal or member-local) contribute no
# seismic mass.
_GRAVITY_DIRECTIONS = frozenset({"gravity", "projected"})
_GLOBAL_Z_DIRECTIONS = frozenset({"z"})

#: Component order of OpenSees ``eleResponse(tag, "section", i, "force")`` for a
#: 3-D fiber beam-column section, verified 2026-11-28 against ``localForces``
#: with controlled tip loads: ``[N, Mz, My, T]`` — axial, strong-axis bending,
#: weak-axis bending, torsion.  The transverse shears ``Vy`` / ``Vz`` are **not**
#: returned.  ``extract_section_force_stations`` no longer reads this response
#: for the interior force (statics via ``member_force_at_t`` is exact); the order
#: is kept for anyone cross-checking the element's own discretised state.
_SECTION_FORCE_ORDER = ("N", "Mz", "My", "T")


def _lobatto_points(n: int) -> np.ndarray:
    """Gauss-Lobatto quadrature points in ``[0, 1]`` for *n* points.

    OpenSees's ``beamIntegration("Lobatto", …)`` places the integration points
    at the Gauss-Lobatto locations — the two endpoints plus the roots of the
    derivative of ``P_{n-1}`` — which are **only equally spaced for n ≤ 3** (for
    ``n = 5`` the interior points sit at ``0.1727`` / ``0.8273``, not ``0.25`` /
    ``0.75``).  Deriving the section shears from the moment gradient therefore
    needs these exact positions, not a uniform ``L/(n−1)`` spacing.
    """
    if n < 2:
        return np.array([0.0])
    interior = np.sort(np.real(np.polynomial.legendre.Legendre.basis(n - 1).deriv().roots()))
    pts = np.concatenate(([-1.0], interior, [1.0]))
    return (pts + 1.0) / 2.0


def _vertical_load_factor(direction: Optional[str]) -> Optional[float]:
    """Return the global-Z (downward-positive) factor for a load direction.

    SAP2000's MASS SOURCE derives mass from the **global-Z** component of a
    load pattern, with *downward loads generating positive mass and upward
    loads generating negative mass*.  Its ``Gravity`` direction is the
    negative global Z (a positive value is downward), whereas a Global
    ``Z`` direction load is positive-up — so the two must be combined with
    opposite signs.

    Args:
        direction: The load direction string (e.g. ``"Gravity"``, ``"Z"``,
            ``"X"``, ``"LocalY"``).

    Returns:
        ``+1.0`` for gravity-family directions (``Gravity`` / ``Projected``),
        ``-1.0`` for global ``Z`` loads, or ``None`` when the direction has
        no global-Z component (horizontal ``X`` / ``Y`` or member-local
        directions) and therefore contributes no seismic mass.
    """
    key = str(direction or "").strip().lower()
    if key in _GRAVITY_DIRECTIONS:
        return 1.0
    if key in _GLOBAL_Z_DIRECTIONS:
        return -1.0
    return None


def _mass_source_selection(mm) -> tuple[bool, bool]:
    """Return ``(elements_selected, masses_selected)`` for a model's MASS SOURCE.

    Defines the source selection shared by
    :meth:`StaticRunnerMixin.compute_seismic_masses` and
    :meth:`StaticRunnerMixin._rotational_mass_by_node`: with one or more
    ``MASS SOURCE`` definitions a source is selected when any definition
    enables it (resolved once, so several definitions selecting the same
    source never double-count it); with none, the fallback selects element
    self-weight **and** joint added masses (SAP2000's default mass source), so
    parsed ``added_masses`` / ``added_rotational_masses`` are not silently
    dropped.

    Args:
        mm: A :class:`~fea_toolkit.model.mesh_model.MeshModel` (or any object
            exposing ``mass_sources``).

    Returns:
        ``(elements_selected, masses_selected)`` booleans.
    """
    mass_sources = getattr(mm, "mass_sources", {})
    if mass_sources:
        return (
            any(ms.elements for ms in mass_sources.values()),
            any(ms.masses for ms in mass_sources.values()),
        )
    return True, True


class StaticRunnerMixin:
    """Static analysis execution, seismic mass derivation, and result extraction."""

    def _model_is_linear(self) -> bool:
        """Return True when the model is provably linear (constant stiffness matrix).

        A linear model has a load-independent tangent stiffness ``K``, so a single
        direct solve (``algorithm("Linear")``) is exact — the same thing SAP2000
        does for a linear static run.  The check is deliberately conservative: it
        returns False at the first hint of nonlinearity, because a false *linear*
        verdict silently linearises a nonlinear model (wrong results), whereas a
        false *nonlinear* verdict merely falls back to the iterative Newton chain
        (safe, just slower — no worse than the pre-``Linear`` behaviour).
        """
        # The domain may have been built with temporary overrides (a pushover
        # fiber rebuild sets ``element_type`` / ``create_fiber_sections`` and
        # then restores ``self.config``).  The classification must reflect the
        # *built* domain, so merge the most recent build overrides into the
        # config read here (mirroring ``_rejects_partial_span_eleload``).
        cfg = dict(self.config)
        cfg.update(getattr(self, "_last_build_overrides", None) or {})
        # Fiber sections introduce yielding stress-strain materials.
        if cfg.get("create_fiber_sections", False):
            return False
        # Only the elastic beam-column has a constant (linear) stiffness; the
        # fiber / force-based element types are nonlinear.
        if (cfg.get("element_type", "elasticBeamColumn") or "").lower() != "elasticbeamcolumn":
            return False
        # Geometric nonlinearity (P-Delta / corotational) makes K
        # configuration-dependent.
        if cfg.get("geom_transf_type", "Linear") != "Linear":
            return False
        # Lumped / beam-with-hinges hinge springs use nonlinear backbone
        # materials; the default "fiber" hinge model is elastic when the
        # sections are elastic.
        if cfg.get("hinge_model", "fiber") not in ("fiber", None):
            return False
        # Nonlinear link behaviour (isolators, friction, gaps, dampers).
        if cfg.get("link_model", "elastic") != "elastic":
            return False
        # Layered (fiber-through-thickness) shell sections.
        if getattr(self.mesh_model, "layered_shell_sections", None):
            return False
        # Wall macro-elements (SFI_MVLEM_3D / E_SFI_MVLEM_3D / MVLEM_3D) carry
        # nonlinear fibre materials (ConcreteCM / Steel02) with load-dependent
        # tangents — never a constant stiffness matrix.
        if getattr(self.mesh_model, "wall_elements", None):
            return False
        # Nonlinear shear aggregation along the section (elastic aggregation is
        # still linear, but it also requires force-based elements which already
        # fail the element_type check above).
        if cfg.get("aggregate_shear", False) == "nonlinear":
            return False
        # Rebar bond-slip springs at member ends.
        if cfg.get("bond_slip", False):
            return False
        # Elwood-Moehle limit-state springs (axial + shear, in series).
        if cfg.get("limit_state_columns"):
            return False
        # Compression-only (elastic-no-tension) soil springs.
        if cfg.get("soil_spring_compression_only", False):
            return False
        # RC joint shear-panel springs.  This is the last nonlinearity trigger,
        # so the model is linear only when it is absent.
        return not cfg.get("joint_shear_panel")

    def _failure_diagnostics_text(self) -> str:
        """Render the read-only failure diagnostics for a failed static solve.

        Imported lazily and wrapped so a failure in the diagnostic itself can
        never mask or compound the original convergence failure — the solve still
        raises its ``RuntimeError`` with the plain message.
        """
        try:
            from .diagnostics import diagnose_static_failure

            return "\n\n" + diagnose_static_failure(self, mode="failed").render()
        except Exception as exc:  # pragma: no cover — defensive
            logger.warning("Failure diagnostics unavailable: %s", exc)
            return ""

    def run_static_analysis(
        self,
        extract_reactions: bool = True,
        pattern_scales: Optional[dict[str, float]] = None,
        rebuild: bool = True,
    ) -> dict[str, Any]:
        """Run static analysis on the current OpenSees domain.

        When *pattern_scales* is provided, the domain is rebuilt with
        only those load patterns active (matching the facade's behaviour).
        When *pattern_scales* is ``None`` (default), the existing domain
        is analysed as-is.

        When *rebuild* is ``False``, the domain is **not** rebuilt — the
        caller has already built it and applied its diaphragms / edge
        constraints, and is re-using it for multiple **linear** cases.  When
        *pattern_scales* is provided, only this case's loads are created (via
        ``_create_loads``, which skips the diaphragm re-application); when it
        is ``None``, the loads were supplied out-of-band (e.g. via
        ``create_loads`` after ``remove_load_patterns``).  In both cases the
        pseudo-time is reset and the analysis objects are wiped so the next
        solve starts from a clean state (without the reset a ``Linear``
        time-series accumulates the previous case's load factor).

        Returns:
            Dict with ``"nodal_displacements"`` (``{node_id: [dx,dy,dz,rx,ry,rz]}``)
            and - when *extract_reactions* is true - ``"reactions"``
            (``{node_id: {fx, fy, fz, mx, my, mz}}``) plus
            ``"load_reaction_check"``.  Soil/foundation point-spring ground-node
            reactions are folded into the model node each spring anchors, so the
            summed reactions include the spring forces.

        Note:
            Element end forces are **not** returned here.  Call
            :meth:`extract_static_element_forces` afterwards, or
            :meth:`export_static_results` to write a force-bearing archive in
            one step.

            The returned dict is also cached on ``self._last_static_results``
            so result-aware viewers (e.g.
            :meth:`ModelViewer.overlay_deformed`) can read it without the
            caller re-running the extraction.
        """
        # Invalidate any previously cached result up-front: a failed run must
        # not leave stale displacements readable via
        # ``ModelViewer.overlay_deformed``.  The cache is only re-populated
        # after a successful extraction below.
        self._last_static_results = None

        # Rebuild domain with new pattern scales if requested
        if pattern_scales is not None:
            if rebuild:
                self.build_domain()
                self._reapply_edge_constraints()
                self.create_loads(pattern_scales=pattern_scales)
            else:
                # Build-once path (linear cases): the domain already exists, so
                # swap in only this case's loads.  ``_create_loads`` skips the
                # diaphragm re-application ``create_loads`` performs.
                self._create_loads(pattern_scales=pattern_scales)

        if not rebuild:
            # Build-once path (linear cases), whether the loads were supplied
            # here or out-of-band: ``setTime(0)`` resets the pseudo-time so the
            # Linear time-series does not accumulate the previous case's load
            # factor; ``wipeAnalysis`` clears the analysis objects so the
            # solver below can be re-created.
            ops.setTime(0.0)
            ops.wipeAnalysis()

        sol_cfg = self.config
        sd = self.PUSHOVER_SOLVER_DEFAULTS
        test_type = sol_cfg.get("solver_test_type", sd["solver_test_type"])
        test_tol = sol_cfg.get("solver_test_tol", sd["solver_test_tol"])
        test_iter = sol_cfg.get("solver_test_max_iter", sd["solver_test_max_iter"])
        requested_algo = sol_cfg.get("solver_algorithm", sd["solver_algorithm"])
        _is_linear = self._model_is_linear()
        algo = _resolve_algorithm(requested_algo, _is_linear)
        if algo == "Linear" and not _is_linear:
            # Explicit "Linear" on a nonlinear model (auto would have picked
            # Newton) — warn that the direct solve will linearise the response.
            logger.warning(
                "solver_algorithm='Linear' was requested for a nonlinear model "
                "(fiber sections, P-Delta, nonlinear links/hinges or layered "
                "shells); the direct solve will linearise the response.  Use "
                "'auto' or 'Newton' for the nonlinear result."
            )
        n_sub = sol_cfg.get("gravity_num_substeps", sd["gravity_num_substeps"])

        cs = sol_cfg.get("solver_constraints", sd["solver_constraints"])
        if self._edge_constraint_method == "penalty":
            cs = "Penalty"
            ops.constraints("Penalty", 1.0e12, 1.0e12)
        else:
            ops.constraints(cs)
        ops.numberer("RCM")
        ops.system(sol_cfg.get("solver_system", sd["solver_system"]))
        if test_type == "FixedNumIter":
            # FixedNumIter takes a max-iteration count only — no tolerance.
            ops.test("FixedNumIter", test_iter)
        else:
            ops.test(test_type, test_tol, test_iter)

        # KrylovNewton is tried second — it is the fastest quasi-Newton and
        # recovers the residual flip-flop where Newton stalls (Michael Scott,
        # "Ways to Analyze This", 2025) — while ModifiedNewton(-initial) is the
        # robust-but-slow last resort.  Force-based fiber elements skip the
        # quasi-Newton / line-search algorithms entirely: they invert the
        # element flexibility matrix, and those algorithms diverge their internal
        # state determination (Duong flexure-shear benchmark, -2).
        _force_based = _uses_force_based_elements(sol_cfg)
        _algo_chain = [algo]
        # A direct "Linear" solve has no iterative fallbacks: for a linear model
        # it is exact, and for a singular model every iterative algorithm fails
        # on the same singular matrix anyway.  The chain is left at ["Linear"].
        if algo != "Linear" and not _force_based:
            if algo != "KrylovNewton":
                _algo_chain.append("KrylovNewton")
            if algo != "NewtonLineSearch":
                _algo_chain.append("NewtonLineSearch")
            if algo != "ModifiedNewton":
                _algo_chain.append(("ModifiedNewton", "-initial"))

        # ── Fallback settings (Gap 5) ────────────────────────────
        # If the primary chain fails (e.g. the fiber-rebuild gravity
        # solve returning NaN), retry the remaining substeps with
        # NormUnbalance + relaxed tolerance + ModifiedNewton(-initial).
        _fallback = sol_cfg.get("pushover_fallback_defaults", self.PUSHOVER_FALLBACK_DEFAULTS)
        fb_test_type = _fallback.get("solver_test_type", "NormUnbalance")
        # Units-aware fallback tolerance: scale off the model's
        # characteristic weight (total mass × g via g_from_units), which
        # has consistent force units.  An absolute unscaled tolerance
        # (e.g. 1e-12) is unattainable for full-building residuals.
        _g = g_from_units(self.units)
        # Retained characteristic mass (set by compute_seismic_masses and kept
        # across build_domain() rebuilds), so the weight-scaled tolerance does
        # not silently collapse to test_tol × 10 after a rebuild cleared
        # self.node_masses.  Static analysis applies no per-node mass
        # overrides, so the retained scalar is the correct value here; the
        # pushover fallback instead prefers node_masses (to reflect
        # node_mass_overrides) via _fallback_total_mass().
        _fb_total_mass = getattr(self, "_total_seismic_mass", 0.0)
        if _fb_total_mass > 0:
            # 1e-4 of the total weight — a relative NormUnbalance budget
            # that large shell-meshed buildings can actually satisfy.  The
            # previous 1e-6 factor produced ~0.06 kN on a ~51,500 kN model,
            # which the fallback could never reach (it burned its whole
            # iteration budget on every failed step).
            fb_test_tol = max(_fb_total_mass * _g * 1e-4, test_tol * 10.0)
        else:
            fb_test_tol = test_tol * 10.0
        fb_test_iter = max(_fallback.get("solver_test_max_iter", 1000), test_iter * 10)
        fb_algo = "Newton" if _force_based else _fallback.get("solver_algorithm", "ModifiedNewton")

        # ── Algorithm fallback chain ──────────────────────────────
        # Each attempt sets its algorithm before (re-)constructing the analysis.
        # OpenSees also lets the algorithm be changed during an analysis via
        # setAlgorithm() (the ``ops.algorithm`` command), which applies to the
        # next ``analyze(1)`` — re-creating ``analysis("Static")`` is *not*
        # required to switch algorithms.  Re-creating it here is safe for
        # LoadControl: the load factor / pseudo-time lives on the Domain (not the
        # StaticAnalysis object), so the integrator keeps its state and the next
        # attempt resumes monotonically from the last converged substep rather
        # than unloading (verified 2026-12-01).
        ops.integrator("LoadControl", 1.0 / n_sub)

        converged = 0
        ok = -1
        for attempt in _algo_chain:
            if isinstance(attempt, tuple):
                ops.algorithm(*attempt)
            elif attempt == "ModifiedNewton":
                ops.algorithm("ModifiedNewton", "-initial")
            else:
                ops.algorithm(attempt)
            ops.analysis("Static")
            ok = 0
            for s in range(converged, n_sub):
                ok = ops.analyze(1)
                if ok != 0:
                    break
                converged = s + 1
            if ok == 0:
                break

        if ok != 0:
            # Relaxed NormUnbalance + ModifiedNewton(-initial) fallback
            # pass, resuming from the last converged substep.  The algorithm
            # is set before re-creating the analysis so the switch takes effect
            # (see the algorithm-chain comment above).
            ops.test(fb_test_type, fb_test_tol, fb_test_iter)
            if fb_algo == "ModifiedNewton":
                ops.algorithm("ModifiedNewton", "-initial")
            else:
                ops.algorithm(fb_algo)
            ops.analysis("Static")
            ok = 0
            for s in range(converged, n_sub):
                ok = ops.analyze(1)
                if ok != 0:
                    break
                converged = s + 1

        if ok != 0:
            # Adaptive substepping (Gap 5): the RC fiber model can
            # still fail a fixed LoadControl step (e.g. 30% of gravity)
            # when a column softens between two converged states.  Halve
            # the load increment and continue monotonically from the last
            # converged state.  The analysis object stays alive — only
            # the integrator is swapped — so the load factor continues
            # 0.2 → 0.225 → 0.25 ... instead of unloading back toward 0
            # (which produced the original NaN).
            # Track the applied load factor as a float (each successful
            # ops.analyze(1) advances it by the current increment) rather
            # than remapping the integer converged step count.  Retry
            # passes derive their start index from this load factor, so
            # they never issue increments beyond gravity load factor 1.0.
            applied_load_factor = float(converged) / float(n_sub)
            half_n_sub = n_sub * 2
            half_inc = 1.0 / half_n_sub
            done_half = int(round(applied_load_factor * half_n_sub))
            done_half = min(max(done_half, 0), half_n_sub)
            ops.integrator("LoadControl", half_inc)
            ok = 0
            for s in range(done_half, half_n_sub):
                ok = ops.analyze(1)
                if ok != 0:
                    break
                applied_load_factor += half_inc
            if ok != 0:
                # Final fallback: quarter inc (only used when the model is
                # extremely soft near the target gravity combination).
                quad_n_sub = n_sub * 4
                quad_inc = 1.0 / quad_n_sub
                done_quad = int(round(applied_load_factor * quad_n_sub))
                done_quad = min(max(done_quad, 0), quad_n_sub)
                ops.integrator("LoadControl", quad_inc)
                ok = 0
                for s in range(done_quad, quad_n_sub):
                    ok = ops.analyze(1)
                    if ok != 0:
                        break
                    applied_load_factor += quad_inc

        if ok != 0:
            _diag = self._failure_diagnostics_text()
            raise RuntimeError(
                f"Static analysis failed to converge after trying algorithms: {_algo_chain}{_diag}"
            )

        # Extract results
        result: dict[str, Any] = {}
        result["solver_algorithm_used"] = algo

        # Nodal displacements
        result["nodal_displacements"] = {}
        for nd in self.mesh_model.nodes.values():
            try:
                disp = ops.nodeDisp(nd.node_tag)
                result["nodal_displacements"][nd.node_id] = list(disp)
            except Exception:
                continue

        # Span loads applied to this case (recorded by ``_create_loads`` as the
        # element-local, case-scaled trapezoids) — the ``member_force_at_t``
        # input for interior-force reconstruction (P19 Option A).
        result["span_loads"] = list(getattr(self, "_case_span_loads", []) or [])

        # Point loads applied via ``eleLoad -beamPoint`` this case (element-local,
        # case-scaled) — the shear-step / moment-kink reconstruction input.
        result["point_loads"] = list(getattr(self, "_case_point_loads", []) or [])

        # True section forces sampled at the integration points (P19 Option B) —
        # opt-in via ``record_section_forces`` (sparse: only recorded frames).
        if self.config.get("record_section_forces"):
            n_stations = int(
                self.config.get("section_force_n_stations", self.config.get("num_int_pts", 3))
            )
            section_forces: dict[str, Any] = {}
            for eid, elem in self.mesh_model.frame_elements.items():
                if getattr(elem, "inactive", False):
                    continue
                stations = self.extract_section_force_stations(eid, n_stations=n_stations)
                if stations is not None:
                    section_forces[eid] = stations
            if section_forces:
                result["section_forces"] = section_forces

        # Reactions
        if extract_reactions:
            ops.reactions()
            result["reactions"] = {}
            for nid, restraint in self.mesh_model.restraints.items():
                nd = self.mesh_model.nodes.get(nid)
                if nd is None:
                    continue
                try:
                    rxn = ops.nodeReaction(nd.node_tag)
                    result["reactions"][nid] = {
                        "fx": rxn[0],
                        "fy": rxn[1],
                        "fz": rxn[2],
                        "mx": rxn[3],
                        "my": rxn[4],
                        "mz": rxn[5],
                    }
                except Exception:
                    continue

            # Soil/foundation point springs (``zeroLength`` springs to a fixed
            # ground node) are supports too.  Their ground-node reactions must be
            # folded into the model node they anchor, otherwise the reaction sum
            # omits the bulk of the lateral resistance and the load/reaction
            # summary reports a spurious imbalance (and a phantom X resultant).
            for node_id, ground_tag in getattr(self, "_spring_ground_tags", []):
                try:
                    rxn = ops.nodeReaction(ground_tag)
                except Exception:
                    continue
                entry = result["reactions"].setdefault(
                    node_id,
                    {"fx": 0.0, "fy": 0.0, "fz": 0.0, "mx": 0.0, "my": 0.0, "mz": 0.0},
                )
                for i, key in enumerate(("fx", "fy", "fz", "mx", "my", "mz")):
                    entry[key] += rxn[i]

        # ── Gravity load/reaction sanity check ──────────────────
        if extract_reactions and (
            self._gravity_load_totals or self._joint_load_totals or self._sw_load_totals
        ):
            total_applied_fz = 0.0
            for totals in self._gravity_load_totals.values():
                total_applied_fz += totals.get("fz", 0.0)
            for totals in self._joint_load_totals.values():
                total_applied_fz += totals.get("fz", 0.0)
            for totals in self._sw_load_totals.values():
                total_applied_fz += totals.get("fz", 0.0)
            for totals in getattr(self, "_dist_load_totals", {}).values():
                total_applied_fz += totals.get("fz", 0.0)

            total_reaction_fz = 0.0
            counted_nodes: set[str] = set()
            for nid, restraint in self.mesh_model.restraints.items():
                # Vertical equilibrium is checked against every node that
                # restrains the vertical DOF (index 2 = Fz).  Requiring full
                # six-DOF fixity undercounts gravity reactions on models
                # whose bases are pinned rather than fixed (e.g. the Project B
                # Building's 90 pinned column bases, of which only the 17
                # shell-only nodes carry rotational fixity) and raises a
                # spurious "load/reaction mismatch" warning on an
                # equilibrated model.
                if len(restraint.dofs) < 3 or not restraint.dofs[2]:
                    continue
                rxn = result.get("reactions", {}).get(nid, {})
                total_reaction_fz += rxn.get("fz", 0.0)
                counted_nodes.add(nid)

            # Soil/foundation point-spring ground nodes are supports too, but
            # they are not in ``mesh_model.restraints``.  Their ground-node fz
            # reactions were folded into ``result["reactions"][node_id]`` above,
            # so add them here for any spring-anchored node the restraint loop
            # did not already count (a spring-anchored node absent from
            # restraints, or present but not fz-restrained).  Tracking the
            # counted node ids keeps a node that is both restrained and spring-
            # anchored from being counted twice.
            for node_id, _ground_tag in getattr(self, "_spring_ground_tags", []):
                if node_id in counted_nodes:
                    continue
                rxn = result.get("reactions", {}).get(node_id, {})
                total_reaction_fz += rxn.get("fz", 0.0)
                counted_nodes.add(node_id)

            # Compare magnitudes using the established opposite-sign
            # convention: gravity loads are downward (negative Fz) while
            # reactions are upward (positive Fz).  The equilibrium delta
            # is the difference of the magnitudes, not the direct
            # subtraction of signed values (which double-counts).
            abs_applied = abs(total_applied_fz)
            abs_reaction = abs(total_reaction_fz)
            delta = abs(abs_applied - abs_reaction)
            tol = max(abs_applied * 0.01, 1e-6)

            if delta > tol and abs_applied > 1e-12:
                pct = (delta / abs_applied * 100) if abs_applied > 1e-12 else 0.0
                logger.warning(
                    "Gravity load/reaction mismatch: "
                    "applied fz=%.6e, "
                    "reaction fz=%.6e, "
                    "Δ=%.6e (%.1f%%) — a large imbalance points to "
                    "ill-conditioning (a wide stiffness contrast, e.g. a thin "
                    "slab beside stiff links) or an unbalanced/missing restraint",
                    total_applied_fz,
                    total_reaction_fz,
                    delta,
                    pct,
                )

            result["load_reaction_check"] = {
                "applied_fz": total_applied_fz,
                "reaction_fz": total_reaction_fz,
                "delta": delta,
            }

        # Cache the latest results so result-aware viewers
        # (``ModelViewer.overlay_deformed``) can read them without the
        # caller re-running the extraction.
        self._last_static_results = result
        return result

    def compute_seismic_masses(self) -> dict[str, float]:
        """Compute lumped nodal masses from the model's MASS SOURCE entries.

        Gravitational acceleration is derived from the model's units via
        :func:`~fea_toolkit.utils.g_from_units` — the model unit system is
        the single source of truth (never a hardcoded 9.81).

        Mass is drawn from up to three sources, mirroring SAP2000's MASS
        SOURCE definition:

        * **elements** — element self-weight from material density
          (``Elements=True``), for frame and area elements.
        * **masses** — masses assigned directly to joints
          (``Masses=True``), parsed from ``JOINT ADDED MASS ASSIGNMENTS``.
        * **loads** — mass derived from the specified load patterns
          (``Loads=True`` + ``LoadPat`` / ``Multiplier``).  Only the
          **global-Z** component of each load contributes, per SAP2000's
          rule: downward loads give positive mass, upward loads negative
          mass, and horizontal loads none.

        With no ``MASS SOURCE`` definition, the fallback selects element
        self-weight, joint added masses, and the ``DEAD`` load pattern (see
        :func:`_mass_source_selection`).

        The per-source totals are stored on ``self.mass_components`` (in the
        model's consistent mass unit), so callers such as the model review
        can break the seismic mass down into its components.

        All translational mass contributions are lumped to nodes and assigned
        via ``ops.mass(node, m, m, m, 0, 0, 0)``, so torsional modes carry
        only the gyratory inertia of the off-axis translational masses.  A node
        whose contributions net to a **negative** mass (upward loads
        outnumbering downward ones) is excluded from the solver — its
        translational DOFs are written as exact zero — while the signed value is
        retained in ``node_masses`` for net accounting.  Two
        opt-in flags add **direct** rotational inertia to the three diagonal
        terms, each gated in addition by the MASS SOURCE selection — ``Masses``
        for joint inertia and ``Elements`` for member inertia (see
        :meth:`_rotational_mass_by_node`): ``config["rotational_mass"]`` applies
        the parsed joint mass moments of inertia (``added_rotational_masses``),
        and ``config["element_rotational_inertia"]`` derives each member's own
        rotary inertia from its self-mass (the polar moment ``ρ·L·(I22 + I33)``
        about the member's own axis plus the two bending inertias, each scaled
        by the section's ``MMod``), refining the torsional period beyond the
        gyratory term.

        Returns:
            Dictionary mapping node ID → total lumped mass (tonnes).
        """
        g = g_from_units(self.mesh_model.units)

        mm = self.mesh_model
        elements = mm.frame_elements
        assignments = mm.frame_assignments
        dist_loads = mm.frame_dist_loads

        node_mass: dict[str, float] = {}
        components: dict[str, float] = {"elements": 0.0, "masses": 0.0, "loads": 0.0}

        mass_sources = getattr(mm, "mass_sources", {})
        if not mass_sources:
            # No MASS SOURCE definitions — fallback: element self-weight, joint
            # added masses and DEAD loads (SAP2000's default mass source).  The
            # rotational twin shares this selection via _mass_source_selection(),
            # so added masses are never dropped here.
            components["elements"] += self._mass_from_elements(
                mm, elements, assignments, node_mass, g
            )
            components["masses"] += self._mass_from_added_masses(mm, node_mass)
            components["loads"] += self._mass_from_dist_loads(
                mm, elements, dist_loads, node_mass, g, ["DEAD"]
            )
        else:
            # Resolve the Elements / Masses selection once (any source enables
            # each) rather than per source, so several MASS SOURCE entries that
            # all select Elements do not double-count the element self-weight.
            # The rotational twin reads the same selection via
            # _mass_source_selection(), keeping both mass components in step.
            elements_selected, masses_selected = _mass_source_selection(mm)
            if elements_selected:
                components["elements"] += self._mass_from_elements(
                    mm, elements, assignments, node_mass, g
                )
            if masses_selected:
                components["masses"] += self._mass_from_added_masses(mm, node_mass)
            for ms in mass_sources.values():
                if ms.loads and ms.load_pattern:
                    for lp_name, mult in ms.load_pattern.items():
                        if abs(mult) < 1e-12:
                            continue
                        components["loads"] += self._mass_from_dist_loads(
                            mm, elements, dist_loads, node_mass, g, [lp_name], mult
                        )
                        components["loads"] += self._mass_from_joint_loads(
                            mm, node_mass, g, lp_name, mult
                        )
                        components["loads"] += self._mass_from_area_gravity(
                            mm, node_mass, g, lp_name, mult
                        )
                        components["loads"] += self._mass_from_area_uniform(
                            mm, node_mass, g, lp_name, mult
                        )

        # Assign masses to OpenSees nodes
        rotational_mass = self._rotational_mass_by_node(mm, g)
        # Nodes that carried translational mass or rotational inertia on a
        # previous call but no longer do (config / source selection changed)
        # must still be re-assigned so OpenSees replaces their stale terms with
        # exact zeros — a removed translational mass is written as 0.0 (not a
        # small regularization), keeping the domain consistent with
        # ``node_masses`` and ``_total_seismic_mass``; joints that still
        # contribute keep their normal assignments.
        prev_translational = getattr(self, "node_masses", None) or {}
        prev_rotational = getattr(self, "node_rotational_masses", None) or {}
        for nid in (
            set(node_mass) | set(rotational_mass) | set(prev_translational) | set(prev_rotational)
        ):
            nd = mm.nodes.get(nid)
            if nd is None:
                continue
            tag = nd.node_tag
            m = node_mass.get(nid, 0.0)
            rx, ry, rz = rotational_mass.get(nid, (0.0, 0.0, 0.0))
            # A net-negative translational mass (upward loads outnumbering the
            # downward ones) is excluded from the solver — OpenSees cannot pose a
            # meaningful eigenproblem on a negative mass — by writing exact zero to
            # the translational DOFs.  The signed value in ``node_masses`` is kept
            # (never floored to zero) so a later positive contribution can still
            # offset a negative one, and ``_total_seismic_mass`` reflects the net.
            solver_m = max(m, 0.0)
            ops.mass(tag, solver_m, solver_m, solver_m, rx, ry, rz)

        self.node_masses = node_mass
        self.node_rotational_masses = rotational_mass
        self.mass_components = components
        self._mass_g = g

        total = sum(node_mass.values())
        self._total_seismic_mass = total
        self._log.info(
            "static",
            f"Total seismic mass: {total:.2f} tonnes; "
            f"total seismic weight: {total * g / 1000:.2f} MN",
        )

        return node_mass

    def _query_nodal_masses(self) -> dict[int, float]:
        """Query lumped translational masses from the active OpenSees domain.

        Reads ``ops.nodeMass()`` directly so the returned dict is keyed by
        numeric OpenSees node tag — the same key space used by
        :meth:`extract_mode_shapes`.  This is the dict consumed by
        :func:`~fea_toolkit.model.csm.pushover_to_adrs` via the
        ``modal_results['nodal_masses']`` key; without it the ADRS
        conversion degenerates to ``Gamma = M_eff = 1.0``.

        Returns:
            ``{node_tag: mass}`` for every node in the active domain.
            Nodes with no applicable mass are included with ``0.0`` so
            the ADRS conversion sees the full node set.
        """
        masses: dict[int, float] = {}
        for tag in ops.getNodeTags():
            try:
                m = ops.nodeMass(int(tag))
                masses[int(tag)] = float(m[0]) if m else 0.0
            except Exception:
                masses[int(tag)] = 0.0
        return masses

    def _mass_from_elements(self, mm, elements, assignments, node_mass, g):
        """Add mass from element self-weight (material density × volume × MMod).

        Returns:
            Total mass added (model mass units).
        """
        total_mass = 0.0
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            sec_name = assignments.get(eid, "")
            if not sec_name:
                continue
            sec = mm.sections.get(sec_name)
            if sec is None:
                continue
            mat = mm.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            ni = mm.nodes.get(elem.node_i)
            nj = mm.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
            if L < 1e-12:
                continue
            weight = getattr(sec, "A", 0.0) * mat.unit_weight * L
            # Default to 1.0 only when the modifier is missing or None — an
            # explicit zero suppresses this member's mass contribution.
            mmod = (getattr(sec, "modifiers", {}) or {}).get("MMod")
            mmod = 1.0 if mmod is None else float(mmod)
            mass = weight / g * mmod
            node_mass[elem.node_i] = node_mass.get(elem.node_i, 0.0) + mass * 0.5
            node_mass[elem.node_j] = node_mass.get(elem.node_j, 0.0) + mass * 0.5
            total_mass += mass

        # Area elements
        for aid, ae in mm.area_elements.items():
            if getattr(ae, "inactive", False):
                continue
            sec_name = mm.area_assignments.get(aid, "")
            if not sec_name:
                continue
            sec = mm.sections.get(sec_name)
            if sec is None:
                continue
            mat = mm.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            thickness = getattr(ae, "thickness", 0.0) or 0.0
            if thickness < 1e-12:
                continue
            corner_pts = []
            for nid in ae.node_ids:
                nd = mm.nodes.get(nid)
                if nd is None:
                    break
                corner_pts.append((nd.x, nd.y, nd.z))
            if len(corner_pts) < 3:
                continue
            area_mag = polygon_area_3d(corner_pts)
            if area_mag < 1e-12:
                continue
            weight = area_mag * thickness * mat.unit_weight
            mass = weight / g
            n_c = len(ae.node_ids)
            for nid in ae.node_ids:
                node_mass[nid] = node_mass.get(nid, 0.0) + mass / n_c
            total_mass += mass

        return total_mass

    def _mass_from_dist_loads(
        self, mm, elements, dist_loads, node_mass, g, pattern_names, mult=1.0
    ):
        """Add mass from frame distributed loads in the given patterns.

        Per SAP2000's mass-source rule only the **global-Z** component of a
        load contributes: ``Gravity`` / ``Projected`` loads are already
        downward-positive, a Global ``Z`` load is sign-flipped, and
        horizontal (``X`` / ``Y`` / member-local) directions contribute
        nothing.  Moment-type loads never contribute to mass.

        Returns:
            Total mass added (model mass units).
        """
        total_mass = 0.0
        for ld in dist_loads or []:
            if ld.pattern not in pattern_names:
                continue
            if str(getattr(ld, "load_type", "Force")).strip().lower() != "force":
                continue  # moments carry no mass
            sign = _vertical_load_factor(getattr(ld, "direction", "Gravity"))
            if sign is None:
                continue  # no global-Z component
            elem = elements.get(ld.frame_id)
            if elem is None or getattr(elem, "inactive", False):
                continue
            ni = mm.nodes.get(elem.node_i)
            nj = mm.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
            if L < 1e-12:
                continue
            load_len = ld.dist_b - ld.dist_a
            if str(getattr(ld, "direction", "")).strip().lower() == "projected":
                # Projected loads are specified per unit *horizontal*
                # projected length — scale by the member's horizontal extent.
                load_len *= math.hypot(nj.x - ni.x, nj.y - ni.y) / L
            avg = (ld.val_a + ld.val_b) * 0.5
            total_force = avg * load_len * mult * sign
            mass = total_force / g
            node_mass[elem.node_i] = node_mass.get(elem.node_i, 0.0) + mass * 0.5
            node_mass[elem.node_j] = node_mass.get(elem.node_j, 0.0) + mass * 0.5
            total_mass += mass
        return total_mass

    def _mass_from_joint_loads(self, mm, node_mass, g, lp_name, mult):
        """Add mass from joint loads in the given pattern.

        Only the global-Z force component contributes, sign-preserved: a
        downward joint load (``fz`` negative, SAP2000's convention) gives
        positive mass and an upward load negative mass, matching the
        mass-source rule.

        Returns:
            Total mass added (model mass units).
        """
        total_mass = 0.0
        for jl in getattr(mm, "joint_loads", []):
            if jl.pattern != lp_name:
                continue
            mass = -jl.fz * mult / g
            node_mass[jl.node_id] = node_mass.get(jl.node_id, 0.0) + mass
            total_mass += mass
        return total_mass

    def _mass_from_added_masses(self, mm, node_mass):
        """Add masses assigned directly to joints (the ``Masses`` flag).

        Consumes the parsed ``mm.added_masses`` (an optional ``{node_id:
        mass}`` mapping populated from SAP2000's ``JOINT ADDED MASS
        ASSIGNMENTS`` table).  The rotational mass moments of inertia
        (``mm.added_rotational_masses``) are handled separately by
        :meth:`_rotational_mass_by_node`, behind the opt-in
        ``config["rotational_mass"]`` flag **and** the MASS SOURCE
        ``Masses`` selection that gates this method.

        Returns:
            Total mass added (model mass units); ``0.0`` when no joint
            masses are assigned.
        """
        added = getattr(mm, "added_masses", None) or {}
        total_mass = 0.0
        for nid, m in added.items():
            value = float(m)
            node_mass[nid] = node_mass.get(nid, 0.0) + value
            total_mass += value
        return total_mass

    def _rotational_mass_by_node(
        self,
        mm,
        g: float,
    ) -> dict[str, tuple[float, float, float]]:
        """Return per-node rotational mass to apply, or ``{}`` when disabled.

        Accumulates two sources into ``{node_id: (Ix, Iy, Iz)}`` (global
        diagonal rotational mass, model mass·length² units).  Each source is
        gated by **both** its opt-in flag and the model's MASS SOURCE
        selection — the same ``Elements`` / ``Masses`` selection that
        :meth:`compute_seismic_masses` applies to the translational mass:

        * **explicit joint inertia** — ``config["rotational_mass"]`` gates
          ``mm.added_rotational_masses`` (parsed from ``JOINT ADDED MASS
          ASSIGNMENTS``), applied only when a MASS SOURCE selects ``Masses``.
          Only the ``Global`` (representable) inertia is stored here; a
          non-``Global`` assignment is recorded separately in
          ``mm.added_rotational_mass_coord_sys`` and dropped with a warning
          (``ops.mass`` is diagonal-only).
        * **member rotary inertia** — ``config["element_rotational_inertia"]``
          gates :meth:`_element_rotational_inertia`, which derives each frame
          member's own rotary inertia from its self-mass, applied only when a
          MASS SOURCE selects ``Elements``.  An absent MASS SOURCE definition
          falls back to element self-weight **and** joint added masses, matching
          :meth:`compute_seismic_masses` via :func:`_mass_source_selection`.

        Returns:
            ``{node_id: (Ix, Iy, Iz)}``; empty when neither gated source
            produces rotational mass.
        """
        out: dict[str, list[float]] = {}

        # MASS SOURCE selection — shared with compute_seismic_masses().
        elements_selected, masses_selected = _mass_source_selection(mm)

        if self.config.get("rotational_mass") and masses_selected:
            rot = getattr(mm, "added_rotational_masses", None) or {}
            non_global = getattr(mm, "added_rotational_mass_coord_sys", None) or {}
            # Global (representable) inertia is applied directly; a joint may
            # also carry a dropped non-Global contribution recorded separately.
            for nid, (i1, i2, i3) in rot.items():
                acc = out.setdefault(nid, [0.0, 0.0, 0.0])
                acc[0] += i1
                acc[1] += i2
                acc[2] += i3
            for nid, coord_sys in non_global.items():
                logger.warning(
                    "Rotational mass on joint %r authored in the %r "
                    "coordinate system is skipped: OpenSees 'mass' is "
                    "diagonal-only and cannot represent a rotated inertia "
                    "tensor.",
                    nid,
                    coord_sys,
                )

        if self.config.get("element_rotational_inertia") and elements_selected:
            for nid, (i1, i2, i3) in self._element_rotational_inertia(mm, g).items():
                acc = out.setdefault(nid, [0.0, 0.0, 0.0])
                acc[0] += i1
                acc[1] += i2
                acc[2] += i3

        return {nid: (a[0], a[1], a[2]) for nid, a in out.items()}

    def _element_rotational_inertia(
        self,
        mm,
        g: float,
    ) -> dict[str, tuple[float, float, float]]:
        """Derive per-node rotary inertia from frame element self-mass.

        For each frame element the member's own rotary inertia about its local
        axes is ``ρ·L·MMod·(I22 + I33, I22, I33)`` — the polar moment of area
        ``I22 + I33`` about local 1 (the member's own axis, which equals the
        torsional constant ``J`` only for circular sections), minor bending
        about local 2, major bending about local 3 — with ``ρ = unit_weight /
        g`` the mass density and ``MMod`` the section's mass modifier (the same
        value :meth:`_mass_from_elements` applies to the translational member
        mass; an explicit zero suppresses the inertia).  Half is lumped to each
        end node (matching
        :meth:`_mass_from_elements`), rotated local → global, and only the
        global diagonal is kept: ``ops.mass`` is diagonal-only, so the
        off-diagonal product-of-inertia terms are dropped.  Axis-aligned
        members rotate exactly (a permutation); inclined members are
        approximated and reported in a single summary warning.

        Returns:
            ``{node_id: (Ix, Iy, Iz)}`` in model mass·length² units.
        """
        acc: dict[str, list[float]] = {}
        inclined = 0
        dropped = 0.0
        kept = 0.0
        for eid, elem in mm.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            sec_name = mm.frame_assignments.get(eid, "")
            if not sec_name:
                continue
            sec = mm.sections.get(sec_name)
            if sec is None:
                continue
            mat = mm.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            ni = mm.nodes.get(elem.node_i)
            nj = mm.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            length = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
            if length < 1e-12:
                continue

            rho = mat.unit_weight / g
            # MMod scales the member's own rotary inertia exactly as it scales
            # the translational member mass in ``_mass_from_elements`` (an
            # explicit zero suppresses it); independently authored joint
            # inertia is left unscaled.
            mmod = (getattr(sec, "modifiers", {}) or {}).get("MMod")
            mmod = 1.0 if mmod is None else float(mmod)
            i1 = rho * (sec.I22 + sec.I33) * length * mmod
            i2 = rho * sec.I22 * length * mmod
            i3 = rho * sec.I33 * length * mmod

            vx, vy, vz = self.get_local_axes(elem)
            ixx = vx[0] ** 2 * i1 + vy[0] ** 2 * i2 + vz[0] ** 2 * i3
            iyy = vx[1] ** 2 * i1 + vy[1] ** 2 * i2 + vz[1] ** 2 * i3
            izz = vx[2] ** 2 * i1 + vy[2] ** 2 * i2 + vz[2] ** 2 * i3

            # Off-diagonal (product-of-inertia) magnitude that is dropped.
            off = 0.0
            for a in range(3):
                for b in range(a + 1, 3):
                    t = vx[a] * i1 * vx[b] + vy[a] * i2 * vy[b] + vz[a] * i3 * vz[b]
                    off += abs(t)
            diag = ixx + iyy + izz
            if diag > 0.0 and off > 1e-9 * diag:
                inclined += 1
                dropped += off
                kept += diag

            for nid in (elem.node_i, elem.node_j):
                a = acc.setdefault(nid, [0.0, 0.0, 0.0])
                a[0] += float(ixx * 0.5)
                a[1] += float(iyy * 0.5)
                a[2] += float(izz * 0.5)

        if inclined:
            frac = dropped / kept if kept > 0.0 else 0.0
            logger.warning(
                "element rotational inertia: diagonalized %d inclined "
                "member(s), dropping off-diagonal product-of-inertia terms "
                "totalling %.3g%% of the kept diagonal (ops.mass is "
                "diagonal-only)",
                inclined,
                100.0 * frac,
            )
        return {nid: (a[0], a[1], a[2]) for nid, a in acc.items()}

    def _mass_from_area_gravity(self, mm, node_mass, g, lp_name, mult):
        """Add mass from area gravity loads in the given pattern.

        Uses only the ``MultiplierZ`` component (gravity is global-Z); the
        ``MultiplierX`` / ``MultiplierY`` plane components carry no seismic
        mass.

        Returns:
            Total mass added (model mass units).
        """
        total_mass = 0.0
        for agl in getattr(mm, "area_gravity_loads", []):
            if agl.pattern != lp_name:
                continue
            ae = mm.area_elements.get(agl.area_id)
            if ae is None:
                continue
            if getattr(ae, "inactive", False):
                sub_ids = collect_descendants(agl.area_id, mm.area_elements)
                if not sub_ids:
                    continue
                for sub_id in sub_ids:
                    sub_elem = mm.area_elements.get(sub_id)
                    if sub_elem is None:
                        continue
                    sec_name = mm.area_assignments.get(sub_id, "")
                    if not sec_name:
                        continue
                    sec = mm.sections.get(sec_name)
                    if sec is None:
                        continue
                    mat = mm.materials.get(sec.material)
                    if mat is None or abs(mat.unit_weight) < 1e-12:
                        continue
                    thickness = getattr(sub_elem, "thickness", 0.0) or 0.0
                    if thickness < 1e-12:
                        continue
                    corner_pts = []
                    for nid in sub_elem.node_ids:
                        nd = mm.nodes.get(nid)
                        if nd is None:
                            break
                        corner_pts.append((nd.x, nd.y, nd.z))
                    if len(corner_pts) < 3:
                        continue
                    area_mag = polygon_area_3d(corner_pts)
                    if area_mag < 1e-12:
                        continue
                    sw_per_area = thickness * mat.unit_weight
                    total_fz = sw_per_area * area_mag * abs(agl.multiplier_z) * mult
                    mass = total_fz / g
                    n_c = len(sub_elem.node_ids)
                    for nid in sub_elem.node_ids:
                        node_mass[nid] = node_mass.get(nid, 0.0) + mass / n_c
                    total_mass += mass
                continue
            sec_name = mm.area_assignments.get(agl.area_id, "")
            if not sec_name:
                continue
            sec = mm.sections.get(sec_name)
            if sec is None:
                continue
            mat = mm.materials.get(sec.material)
            if mat is None or abs(mat.unit_weight) < 1e-12:
                continue
            thickness = getattr(ae, "thickness", 0.0) or 0.0
            if thickness < 1e-12:
                continue
            corner_pts = []
            for nid in ae.node_ids:
                nd = mm.nodes.get(nid)
                if nd is None:
                    break
                corner_pts.append((nd.x, nd.y, nd.z))
            if len(corner_pts) < 3:
                continue
            area_mag = polygon_area_3d(corner_pts)
            if area_mag < 1e-12:
                continue
            sw_per_area = thickness * mat.unit_weight
            total_fz = sw_per_area * area_mag * abs(agl.multiplier_z) * mult
            mass = total_fz / g
            n_c = len(ae.node_ids)
            for nid in ae.node_ids:
                node_mass[nid] = node_mass.get(nid, 0.0) + mass / n_c
            total_mass += mass

        return total_mass

    def _mass_from_area_uniform(self, mm, node_mass, g, lp_name, mult):
        """Add mass from area uniform (pressure) loads in the given pattern.

        Only the **global-Z** component contributes, sign-aware: a
        ``Gravity``-direction pressure is downward-positive, a Global ``Z``
        pressure is sign-flipped, and horizontal (``X`` / ``Y``) pressures
        carry no seismic mass.

        Returns:
            Total mass added (model mass units).
        """
        total_mass = 0.0
        for aul in getattr(mm, "area_uniform_loads", []):
            if aul.pattern != lp_name:
                continue
            sign = _vertical_load_factor(getattr(aul, "direction", "Gravity"))
            if sign is None:
                continue  # no global-Z component
            ae = mm.area_elements.get(aul.area_id)
            if ae is None:
                continue
            if getattr(ae, "inactive", False):
                sub_ids = collect_descendants(aul.area_id, mm.area_elements)
                if not sub_ids:
                    continue
                for sub_id in sub_ids:
                    sub_elem = mm.area_elements.get(sub_id)
                    if sub_elem is None:
                        continue
                    corner_pts = []
                    for nid in sub_elem.node_ids:
                        nd = mm.nodes.get(nid)
                        if nd is None:
                            break
                        corner_pts.append((nd.x, nd.y, nd.z))
                    if len(corner_pts) < 3:
                        continue
                    area_mag = polygon_area_3d(corner_pts)
                    if area_mag < 1e-12:
                        continue
                    pressure = aul.value * sign
                    total_force = pressure * area_mag * mult
                    mass = total_force / g
                    n_c = len(sub_elem.node_ids)
                    for nid in sub_elem.node_ids:
                        node_mass[nid] = node_mass.get(nid, 0.0) + mass / n_c
                    total_mass += mass
                continue
            corner_pts = []
            for nid in ae.node_ids:
                nd = mm.nodes.get(nid)
                if nd is None:
                    break
                corner_pts.append((nd.x, nd.y, nd.z))
            if len(corner_pts) < 3:
                continue
            area_mag = polygon_area_3d(corner_pts)
            if area_mag < 1e-12:
                continue
            pressure = aul.value * sign
            total_force = pressure * area_mag * mult
            mass = total_force / g
            n_c = len(ae.node_ids)
            for nid in ae.node_ids:
                node_mass[nid] = node_mass.get(nid, 0.0) + mass / n_c
            total_mass += mass

        return total_mass

    def extract_static_element_forces(self) -> dict[int, dict[str, float]]:
        """Extract element end forces in the **local** coordinate system.

        Must be called **after** :meth:`run_static_analysis`.

        Returns:
            Dict mapping ``elem_tag`` → dict with keys ``'Fx'``, ``'Fy'``,
            ``'Fz'``, ``'Mx'``, ``'My'``, ``'Mz'`` (local forces at the
            I‑end of the element) and ``'Fx_j'``, ``'Fy_j'``, ``'Fz_j'``,
            ``'Mx_j'``, ``'My_j'``, ``'Mz_j'`` (local forces at the J‑end).
        """
        elements = self.mesh_model.frame_elements
        results = {}
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            # Resolve the OpenSees element tag — may differ from elem.elem_tag
            # when the Preprocessor creates frame elements with deterministic
            # tags stored in frame_tag_map.
            tag = self.frame_tag_map.get(eid, elem.elem_tag)
            try:
                f = ops.eleResponse(tag, "localForces")
            except Exception:
                continue
            f = _normalise_frame_response(f)
            if f is None:
                # Empty or short unsupported response — skip this element
                # without aborting the extraction.
                continue
            f_i_local = np.array([f[0], f[1], f[2]])
            m_i_local = np.array([f[3], f[4], f[5]])
            f_j_local = np.array([f[6], f[7], f[8]])
            m_j_local = np.array([f[9], f[10], f[11]])

            results[tag] = {
                "Fx": f_i_local[0],
                "Fy": f_i_local[1],
                "Fz": f_i_local[2],
                "Mx": m_i_local[0],
                "My": m_i_local[1],
                "Mz": m_i_local[2],
                "Fx_j": f_j_local[0],
                "Fy_j": f_j_local[1],
                "Fz_j": f_j_local[2],
                "Mx_j": m_j_local[0],
                "My_j": m_j_local[1],
                "Mz_j": m_j_local[2],
            }
        return results

    def extract_section_force_stations(self, eid: str, n_stations: Optional[int] = None):
        """Reconstruct the interior force at ``n_stations`` stations along a member.

        The member's interior force resultants are set by **statics**: given the
        true end force (``localForces``) plus the case's span loads and point
        loads, the shear and moment at any position follow from ``dV/dx = −w`` /
        ``dM/dx = V`` (a point load adds a shear step and a moment kink),
        independent of the material response.  This samples
        :func:`~fea_toolkit.model.geometry_frames.member_force_at_t` at the
        member's Gauss-Lobatto stations (the integration points under the default
        Lobatto scheme) — exact for linear *and* post-yield members, and it gives
        the true continuous shear/moment variation that the element's own
        (approximate) section-force field does not.  A P-Δ second-order term is
        the one thing pure statics does not capture.

        Args:
            eid: The frame's SAP id.
            n_stations: Number of stations (defaults to the builder's
                ``num_int_pts``).

        Returns:
            A ``(n_stations, 6)`` float array in ``(N, Vy, Vz, T, My, Mz)``
            order, or ``None`` for a missing / inactive / zero-length member.
        """
        if n_stations is None:
            n_stations = int(self.config.get("num_int_pts", 3))
        elem = self.mesh_model.frame_elements.get(eid)
        if elem is None or getattr(elem, "inactive", False):
            return None
        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            return None
        length = float(np.linalg.norm([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z]))
        if length <= 0.0:
            return None
        tag = self.frame_tag_map.get(eid, elem.elem_tag)
        try:
            resp = _normalise_frame_response(ops.eleResponse(tag, "localForces"))
        except Exception:
            return None
        if resp is None or len(resp) < 6:
            return None
        end_i = [float(v) for v in resp[:6]]

        from ..model.geometry import member_force_at_t

        span_loads = [
            r for r in getattr(self, "_case_span_loads", []) or [] if r.get("frame_id") == eid
        ]
        point_loads = [
            r for r in getattr(self, "_case_point_loads", []) or [] if r.get("frame_id") == eid
        ]
        ts = _lobatto_points(n_stations)
        return np.array(
            [member_force_at_t(end_i, span_loads, float(t), length, point_loads) for t in ts],
            dtype=float,
        )

    def static_element_force_arrays(self) -> dict[str, list[float]]:
        """Transpose element-keyed static forces into component-keyed arrays.

        Converts the element-keyed output of
        :meth:`extract_static_element_forces` into the component-keyed arrays
        (``fx_i`` ... ``mz_j``) that the unified NPZ/H5 schema stores, ordered
        to match the exported geometry (active ``mesh_model.frame_elements``,
        skipping inactive parents) so the force series line up with
        ``frame_sap_id`` / ``frame_node_i``.

        Must be called after :meth:`run_static_analysis`.

        Returns:
            Dict mapping NPZ array keys (``"fx_i"`` ... ``"mz_j"``) to
            per-active-element lists of floats.

        Raises:
            ValueError: If an active frame element has no force data, which
                would silently misalign the component arrays with the
                geometry arrays.
        """
        # (element-keyed key, component-keyed NPZ array key)
        pairs = (
            ("Fx", "fx_i"),
            ("Fy", "fy_i"),
            ("Fz", "fz_i"),
            ("Mx", "mx_i"),
            ("My", "my_i"),
            ("Mz", "mz_i"),
            ("Fx_j", "fx_j"),
            ("Fy_j", "fy_j"),
            ("Fz_j", "fz_j"),
            ("Mx_j", "mx_j"),
            ("My_j", "my_j"),
            ("Mz_j", "mz_j"),
        )
        elem_forces = self.extract_static_element_forces()
        arrays: dict[str, list[float]] = {out_key: [] for _, out_key in pairs}
        for eid, elem in self.mesh_model.frame_elements.items():
            if getattr(elem, "inactive", False):
                continue
            tag = self.frame_tag_map.get(eid, elem.elem_tag)
            fe = elem_forces.get(tag)
            if fe is None:
                raise ValueError(
                    f"Active frame element {eid} (tag {tag}) has no static force "
                    "data - every active element must be present so the NPZ "
                    "component arrays stay aligned with frame_sap_id / "
                    "frame_node_i."
                )
            for in_key, out_key in pairs:
                arrays[out_key].append(float(fe[in_key]))
        return arrays

    def extract_static_shell_forces(self) -> dict[str, dict[str, Any]]:
        """Extract shell element forces after a static analysis.

        For each active (non-inactive, non-loads-only) area element,
        queries ``ops.eleResponse(tag, 'forces')`` and returns the
        local stress resultants (membrane + bending per unit width).

        ShellMITC4 returns 8 floats per element::

            [fx, fy, fxy, mx, my, mxy, ?, ?]

        The first six are the local force and moment resultants (per
        unit width).  The last two are element volume and thickness
        (not force resultants).

        Must be called **after** :meth:`run_static_analysis`.

        Returns:
            ``{area_sap_id: {
                'elem_tag': int,
                'node_tags': list[int],
                'sec_name': str,
                'fx': float,   # membrane direct (force/width)
                'fy': float,   # membrane direct (force/width)
                'fxy': float,  # membrane shear (force/width)
                'mx': float,   # bending moment (moment/width)
                'my': float,   # bending moment (moment/width)
                'mxy': float,  # twisting moment (moment/width)
            }}``
        """
        results: dict[str, dict[str, Any]] = {}
        areas = self.mesh_model.area_elements
        loads_only = self.mesh_model.loads_only_area_ids
        for aid, area in areas.items():
            if aid in loads_only:
                continue
            if getattr(area, "inactive", False):
                continue
            elem_tag = self._shell_tag_map.get(aid)
            if elem_tag is None:
                continue
            try:
                f = ops.eleResponse(elem_tag, "section", 1, "forces")
            except Exception:
                continue
            if not f or len(f) < 6:
                # Missing/short response — skip this element before indexing f[0..5].
                continue
            # Shell section forces: [Nx, Ny, Nxy, Mx, My, Mxy, ?, ?]
            # (per-unit-width resultants — "forces" alone returns the raw
            # 24-entry local nodal-force vector for shells, not resultants.)
            results[aid] = {
                "elem_tag": elem_tag,
                "node_tags": [
                    nd.node_tag
                    for nd_id in area.node_ids
                    if (nd := self.mesh_model.nodes.get(nd_id)) is not None
                ],
                "sec_name": self.mesh_model.area_assignments.get(aid, ""),
                "fx": f[0],
                "fy": f[1],
                "fxy": f[2],
                "mx": f[3],
                "my": f[4],
                "mxy": f[5],
            }
        return results

    def extract_static_shell_corner_forces(self) -> dict[str, dict[str, Any]]:
        """Extract the per-corner local nodal forces of each shell element.

        For each active (non-inactive, non-loads-only) area element, queries
        ``ops.eleResponse(tag, 'forces')`` — the raw **global** nodal-force
        vector — and rotates each corner's force and moment triples into the
        ShellMITC4 element's local basis, returning its 24 entries (four
        corners × six DOF, in the order
        ``[n1: fx, fy, fz, mx, my, mz, n2: …, n3: …, n4: …]``).  The corner
        node ids are already in the archive's geometry (``shell_node_1..4``), so
        they are not duplicated here.

        This is the *corner* counterpart of :meth:`extract_static_shell_forces`,
        which returns the per-element section *resultants*; the two query
        different ``eleResponse`` requests.

        Must be called **after** :meth:`run_static_analysis`.

        Returns:
            ``{area_sap_id: {'forces': list[float]}}`` — ``forces`` has 24
            entries (four corners × six local DOF).  Empty for a frame-only
            model.
        """
        results: dict[str, dict[str, Any]] = {}
        areas = self.mesh_model.area_elements
        loads_only = self.mesh_model.loads_only_area_ids
        for aid, area in areas.items():
            if aid in loads_only:
                continue
            if getattr(area, "inactive", False):
                continue
            elem_tag = self._shell_tag_map.get(aid)
            if elem_tag is None:
                continue
            try:
                f = ops.eleResponse(elem_tag, "forces")
            except Exception:
                continue
            if not f or len(f) < 24:
                # Missing/short response — skip this element before slicing.
                continue
            corners = [
                (nd.x, nd.y, nd.z)
                for nid in area.node_ids[:4]
                if (nd := self.mesh_model.nodes.get(nid)) is not None
            ]
            results[aid] = {"forces": _shell_corner_forces_local(corners, f[:24])}
        return results

    def get_local_axes(self, elem: FrameElement) -> tuple[np.ndarray, ...]:
        """Compute local x, y, z unit vectors for a frame element.

        Uses ``get_SAP_vecxz`` from the geometry module (which handles
        the SAP2000 vecxz convention) combined with the element's
        section rotation angle.

        Args:
            elem: Frame element with ``node_i``, ``node_j``, and
                ``angle`` attributes.

        Returns:
            ``(vx, vy, vz)`` tuple of three unit vectors forming a
            right‑handed local coordinate system.

        Raises:
            ValueError: If either node cannot be resolved, or the
                element has zero length.
        """
        from ..model.geometry import get_local_axes

        ni = self.mesh_model.nodes.get(elem.node_i)
        nj = self.mesh_model.nodes.get(elem.node_j)
        if ni is None or nj is None:
            raise ValueError(f"Cannot resolve nodes for {elem.elem_id}")
        vx = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z])
        return get_local_axes(vx, getattr(elem, "angle", 0.0))

    def check_load_equilibrium(self) -> "pd.DataFrame":
        """Check equilibrium between applied loads and reactions.

        For each load pattern in the model, runs a static analysis with
        that pattern alone and reports the summed reaction forces.

        Returns:
            A ``pandas.DataFrame`` with one row per load pattern and the
            columns ``Load Pattern`` plus the summed reaction forces
            ``Reaction Fx/Fy/Fz (<force unit>)``.  Applied-load totals and
            the applied-vs-reaction imbalance are not returned by this
            method (see :attr:`load_totals` and the
            ``load_reaction_check`` result key of
            :meth:`run_static_analysis` for those).
        """
        # TODO: Move `import pandas as pd` to module-level when the
        # optional dependency is declared in pyproject.toml (currently `pandas`
        # is not listed as a dependency, so the lazy import avoids breakage).
        import pandas as pd

        rows: list = []
        fu = self.mesh_model.units.get("F", "?")
        # Collect pattern names from the MeshModel's load_patterns dict
        # (matching the legacy Builder which iterates self.model.load_patterns).
        # Skip patterns with zero applied loads (e.g. SLX, SLY).
        _patterns = set()
        for pname, lp in self.mesh_model.load_patterns.items():
            # Check for any loads associated with this pattern
            has_loads = (
                lp.self_weight_factor > 0
                or any(
                    ld.pattern == pname and not getattr(ld, "inactive", False)
                    for ld in self.mesh_model.frame_dist_loads
                )
                or any(ld.pattern == pname for ld in self.mesh_model.joint_loads)
                or any(ld.pattern == pname for ld in self.mesh_model.area_gravity_loads)
                or any(
                    ld.pattern == pname and not getattr(ld, "inactive", False)
                    for ld in self.mesh_model.edge_loads_from_areas
                )
            )
            if has_loads:
                _patterns.add(pname)
        for pname in sorted(_patterns, key=str.casefold):
            result = self.run_static_analysis(
                extract_reactions=True,
                pattern_scales={pname: 1.0},
            )
            rxn = result.get("reactions", {})
            rx = sum(v["fx"] for v in rxn.values())
            ry = sum(v["fy"] for v in rxn.values())
            rz = sum(v["fz"] for v in rxn.values())

            rows.append(
                {
                    "Load Pattern": pname,
                    f"Reaction Fx ({fu})": round(rx, 1),
                    f"Reaction Fy ({fu})": round(ry, 1),
                    f"Reaction Fz ({fu})": round(rz, 1),
                }
            )

        return pd.DataFrame(rows)

    def export_results(
        self,
        filepath: str,
        static_results: Optional[dict[str, Any]] = None,
        modal_result: Optional[dict[str, Any]] = None,
        mode_shapes: Optional[dict] = None,
        rs_results: Optional[dict[str, dict]] = None,
        rs_element_forces: Optional[dict[str, Any]] = None,
        rs_nodal_displacements: Optional[dict[int, tuple]] = None,
        fmt: str = "npz",
        model: Optional[SAPModelData] = None,
        expand_combinations: bool = False,
        combinations=None,
        envelope_mode: str = "maxmin",
        transient_results: Optional[dict[str, Any]] = None,
        ida_results: Optional[dict[str, Any]] = None,
    ) -> str:
        """Export model geometry and analysis results to a unified file.

        Delegates to :func:`~fea_toolkit.io.unified_writer.write_results`
        using the builder's ``mesh_model`` and the provided results.

        Args:
            filepath: Output file path (``.npz`` or ``.h5``).
            static_results: Dict from :meth:`run_static_analysis`.
            modal_result: Dict from :meth:`run_modal_analysis`.
            mode_shapes: Mode shape eigenvectors ``{mode_idx: {tag: (dx,dy,dz)}}``.
            rs_results: Response-spectrum results dict.
            rs_element_forces: Dict from :meth:`extract_element_rs_forces`.
            rs_nodal_displacements: Dict from
                :meth:`compute_rs_nodal_displacements`.
            fmt: ``"npz"`` (default) or ``"h5"``.
            model: Parsed ``SAPModelData`` — required when
                *expand_combinations* is set, because the load combinations
                live on the model, not on the ``MeshModel`` the builder holds.
            expand_combinations: When ``True``, expand *model*'s load
                combinations into composite result sets (via
                :func:`~fea_toolkit.analysis.combinations.build_combination_results`)
                and add them to *static_results* alongside the load cases.
                Only the load cases the combinations reference need to be
                present.
            combinations: An **external** combination set to expand instead of
                (or on top of) the model's own — a canonical
                ``{name: {"type", "entries", ...}}`` dict or a ready
                ``{name: LoadCombination}`` mapping.  Merged over
                ``model.load_combinations``, so it may add combinations,
                redefine one by name, or stand alone.  Supplying it satisfies
                the *model* requirement of *expand_combinations*.
            envelope_mode: Envelope strategy used when expanding —
                ``"maxmin"`` or ``"per_path"``.
            transient_results: Optional ``{case: result}`` mapping of
                time-history runs (see
                :meth:`run_transient_analysis`), written under the
                ``transient/<case>/...`` block.
            ida_results: Optional IDA dict — the multi-record
                :func:`~fea_toolkit.benchmarks.generic_frame_run.collapse_ida_curves`
                output or a single-record
                :func:`~fea_toolkit.analysis.ida.run_ida` result — written under
                the ``ida/<record>/...`` block.

        Returns:
            Absolute path to the written file.

        Raises:
            ValueError: If *expand_combinations* is set without *model* or
                *combinations*.
        """
        from ..io.unified_writer import write_results

        case_meta = None
        if expand_combinations:
            if model is None and combinations is None:
                raise ValueError(
                    "expand_combinations=True requires model=SAPModelData or "
                    "combinations=<external definition set> — the load combinations "
                    "live on the model, not on the MeshModel."
                )
            from ..analysis.combinations import build_combination_results

            combined, case_meta = build_combination_results(
                static_results or {},
                model=model,
                definitions=combinations,
                envelope_mode=envelope_mode,
                return_meta=True,
            )
            static_results = {**(static_results or {}), **combined}

        return write_results(
            path=filepath,
            mesh_model=self.mesh_model,
            static_results=static_results,
            modal_result=modal_result,
            mode_shapes=mode_shapes,
            rs_results=rs_results,
            rs_element_forces=rs_element_forces,
            rs_nodal_displacements=rs_nodal_displacements,
            transient_results=transient_results,
            ida_results=ida_results,
            fmt=fmt,
            config=self.config,
            case_meta=case_meta,
        )

    def export_static_results(
        self,
        filepath: str,
        results: dict[str, Any],
        case_name: str = "Static",
        shell_forces: Optional[dict[str, Any]] = None,
        fmt: str = "npz",
        *,
        shell_corner_forces: Optional[dict[str, Any]] = None,
    ) -> str:
        """Export a static case together with its element forces.

        Convenience wrapper over :meth:`export_results` that packages the
        element-keyed :meth:`extract_static_element_forces` output into the
        component-keyed arrays the writer expects, so a single call produces a
        force-bearing NPZ/H5 archive that
        :func:`~fea_toolkit.plotting.plot_force_diagram` can read directly.

        .. warning::
            Call this **immediately** after the
            :meth:`run_static_analysis` invocation that produced *results*,
            and before any other analysis runs on the same builder.  Element
            forces are read from the **current** OpenSees domain state (via
            :meth:`static_element_force_arrays` / ``ops.eleResponse``), so a
            subsequent static, modal, or pushover run would overwrite the
            domain and corrupt the exported forces.

        Args:
            filepath: Output file path (``.npz`` or ``.h5``).
            results: Dict from :meth:`run_static_analysis`.
            case_name: Static case name recorded in the archive.
            shell_forces: Optional dict from
                :meth:`extract_static_shell_forces`.
            fmt: ``"npz"`` (default) or ``"h5"``.
            shell_corner_forces: Optional keyword-only dict from
                :meth:`extract_static_shell_corner_forces`.

        Returns:
            Absolute path to the written file.
        """
        case = dict(results)
        case["element_forces"] = self.static_element_force_arrays()
        if shell_forces is not None:
            case["shell_forces"] = shell_forces
        if shell_corner_forces is not None:
            case["shell_corner_forces"] = shell_corner_forces
        return self.export_results(filepath, static_results={case_name: case}, fmt=fmt)


# ── Module-level helper: response normalisation ────────────────


def _normalise_frame_response(f) -> Optional[list[float]]:
    """Normalise an ``ops.eleResponse(tag, 'localForces')`` response.

    Handles the variable-length responses returned by OpenSees element
    types:

    * **1 value** — ``Truss`` local axial force (tension-positive).
      Expanded to the standard 12-component row as
      ``[-P, 0, 0, 0, 0, 0, P, 0, 0, 0, 0, 0]`` — ``fx_i = -P``,
      ``fx_j = +P`` keeps the array dense and satisfies force
      equilibrium.
    * **6 values** — 3D ``Truss`` local end forces
      ``[fx_i, fy_i, fz_i, fx_j, fy_j, fz_j]`` with no moment
      components.  Expanded to the standard 12-component row with zero
      moments so the response is preserved rather than skipped.
    * **< 12 values (other than 1 or 6)** — unsupported; ``None`` is
      returned and the caller skips the element.
    * **>= 12 values** — the first 12 values are returned.

    This single helper replaces the ad-hoc inline normalisation that was
    previously duplicated in
    :meth:`AnalysisBuilder.extract_static_element_forces` and
    :func:`fea_toolkit.opensees._runner_pushover._record_step` — the two
    call sites disagreed on whether a 6-value (3D truss) response was
    recordable, which silently dropped truss members from per-step pushover
    recording.

    Args:
        f: Raw response from ``ops.eleResponse`` (list or array-like).
            May be ``None`` when OpenSees fails to produce a response.

    Returns:
        List of 12 values, or ``None`` when the response length is not
        supported.
    """
    if f is None:
        # ``ops.eleResponse`` returns None on some failed queries —
        # treat identically to an unsupported-length response so the
        # caller's existing ``if f is None: continue`` paths skip the
        # element instead of crashing on ``len(None)``.
        return None
    if len(f) == 1:
        axial = float(f[0])
        return [-axial, 0.0, 0.0, 0.0, 0.0, 0.0, axial, 0.0, 0.0, 0.0, 0.0, 0.0]
    if len(f) == 6:
        return [f[0], f[1], f[2], 0.0, 0.0, 0.0, f[3], f[4], f[5], 0.0, 0.0, 0.0]
    if len(f) < 12:
        return None
    return list(f[:12])


# ── Module-level helper: shell corner-force basis ────────────────


def _shell_mitc4_axes(
    vertices: list[tuple[float, float, float]],
) -> Optional[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """The ShellMITC4 local basis ``(v1, v2, v3)`` for a four-corner face.

    Mirrors ``ShellMITC4::computeBasis``: ``v1`` and ``v2`` are the averaged
    mid-edge vectors, Gram-Schmidt-orthogonalised, and ``v3 = v1 × v2``
    completes the right-handed frame.  The basis depends on the element's
    corner ordering, so *vertices* must be the corners in the same order they
    were passed to ``ops.element``.

    Args:
        vertices: The four corner coordinates ``(x, y, z)`` in element order.

    Returns:
        ``(v1, v2, v3)`` unit vectors, or ``None`` for fewer than four corners
        or a degenerate face.
    """
    if len(vertices) < 4:
        return None
    c0, c1, c2, c3 = (np.asarray(v, dtype=float) for v in vertices[:4])
    v1 = 0.5 * (c1 + c2 - c3 - c0)
    v2 = 0.5 * (c2 + c3 - c1 - c0)
    n1 = float(np.linalg.norm(v1))
    if not math.isfinite(n1) or n1 < 1e-12:
        return None
    v1 = v1 / n1
    v2 = v2 - np.dot(v2, v1) * v1
    n2 = float(np.linalg.norm(v2))
    if not math.isfinite(n2) or n2 < 1e-12:
        return None
    v2 = v2 / n2
    return v1, v2, np.cross(v1, v2)


def _shell_corner_forces_local(
    vertices: list[tuple[float, float, float]],
    forces: Any,
) -> list[float]:
    """Rotate a 24-entry global corner-force vector into the shell local basis.

    ``ops.eleResponse(tag, 'forces')`` on a shell returns **global** nodal
    forces (four corners × ``[Fx, Fy, Fz, Mx, My, Mz]``); the archive's corner
    block is documented as local, so each corner's force and moment triple is
    rotated into the ShellMITC4 basis before storage.  When the basis is the
    global basis — or cannot be computed — the values are returned unchanged.

    Args:
        vertices: The four corner coordinates ``(x, y, z)`` in element order.
        forces: The 24-entry global force vector.

    Returns:
        The 24 entries expressed in the shell's local basis (a plain ``list``
        of floats).
    """
    axes = _shell_mitc4_axes(vertices)
    if axes is None or all(np.allclose(axis, eye) for axis, eye in zip(axes, np.eye(3))):
        return [float(value) for value in forces]
    local: list[float] = []
    for corner in range(4):
        base = corner * 6
        local.extend(global_to_local(axes, forces[base : base + 3]).tolist())
        local.extend(global_to_local(axes, forces[base + 3 : base + 6]).tolist())
    return local
