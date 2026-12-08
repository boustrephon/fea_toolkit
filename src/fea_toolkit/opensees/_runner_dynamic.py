"""Analysis-builder mixin: native Newmark transient (time-history) analysis."""

import contextlib
import logging
import math
from typing import Any, Optional

import numpy as np
import openseespy.opensees as ops

logger = logging.getLogger(__name__)


def rayleigh_coefficients(
    damping_ratio: float,
    period_1: float,
    period_2: Optional[float] = None,
    damping_type: str = "rayleigh",
) -> tuple[float, float]:
    """Compute the ``(a0, a1)`` damping coefficients for ``C = a0·M + a1·K``.

    Args:
        damping_ratio: Damping ratio ξ.
        period_1: First retained period (s) — the anchor for mass-proportional
            damping.
        period_2: Second retained period (s) for two-period Rayleigh; ``None``
            falls back to ``period_1 * 0.5`` (the single-mode convention).
        damping_type: ``"rayleigh"`` (default, mass + initial-stiffness
            proportional), ``"rayleigh_tangent"`` (mass + tangent-stiffness
            proportional — the same ``(a0, a1)``, applied to the current
            stiffness) or ``"mass_proportional"`` (``a1 = 0``,
            ``a0 = 4πξ/T1`` — the IK-2005 §4.3 convention: damping proportional
            to mass only).

    Returns:
        ``(a0, a1)`` — mass- and initial-stiffness-proportional coefficients.

    Raises:
        ValueError: For an unknown *damping_type*.
    """
    if damping_type == "mass_proportional":
        return 4.0 * math.pi * damping_ratio / period_1, 0.0
    if damping_type in ("rayleigh", "rayleigh_tangent"):
        if period_2 is None:
            period_2 = period_1 * 0.5
        a0 = 4.0 * math.pi * damping_ratio / (period_1 + period_2)
        a1 = damping_ratio * period_1 * period_2 / (math.pi * (period_1 + period_2))
        return a0, a1
    raise ValueError(
        f"unknown damping_type {damping_type!r} "
        "(expected 'rayleigh', 'rayleigh_tangent' or 'mass_proportional')"
    )


def _free_dof_node_tags(mesh_model: Any, dof: int, ground_exclusion: bool = False) -> set[int]:
    """Node tags whose mass contributes to the lateral base shear.

    Nodes whose excitation ``dof`` is fixed (a lateral ground tie) are always
    excluded — their mass is anchored to the support, which carries ``m·ag``
    directly.

    When ``ground_exclusion`` is enabled (an opt-in, benchmark-specific
    behaviour), nodes at or below the *ground* elevation — the highest elevation
    at which the excitation DOF is restrained — are excluded as well, i.e. the
    below-ground substructure (basements between the pinned base and the ground
    tie) whose inertia is carried by the foundation rather than the lateral load
    path.  This matters for buildings with more than one basement: the 20-story
    SAC frame has a **free** B-1 level below its ground tie, and its ``m·ag``
    rigid-body term must not enter the benchmark base-shear sum
    (``Σ m·(a_rel + ag)`` starts at the first floor above the ground tie).

    Models with no restraint table (or no restraint on a node) treat that node
    as free; models with no excitation-fixed node apply no ground exclusion.
    """
    restraints = getattr(mesh_model, "restraints", None) or {}
    free: list[tuple[int, float]] = []
    fixed_z: list[float] = []
    for nd in mesh_model.nodes.values():
        z = float(getattr(nd, "z", 0.0))
        r = restraints.get(nd.node_id)
        if r is None or int(r.dofs[dof - 1]) == 0:
            free.append((int(nd.node_tag), z))
        else:
            fixed_z.append(z)
    if not ground_exclusion or not fixed_z:
        return {tag for tag, _ in free}
    ground_z = max(fixed_z)
    return {tag for tag, z in free if z > ground_z}


class TransientRunnerMixin:
    """Native Newmark transient analysis (ground-motion time history).

    Runs a time-history analysis in-process (no Tcl/Xara export): a gravity
    hand-off via ``loadConst``, Rayleigh damping from two modal periods, a
    uniform ground excitation, and a Newmark average-acceleration integrator
    (gamma=0.5, beta=0.25).  Unlike the (now-deprecated) Tcl export
    :func:`fea_toolkit.opensees.builder.dynamic_time_history_tcl`, it applies
    seismic mass — the Tcl path never did, which is why it is not a correctness
    reference (see ``docs/milestones.md`` M2 AC2).
    """

    def run_transient_analysis(
        self,
        accel: np.ndarray,
        dt: float,
        direction: str = "X",
        damping_ratio: float = 0.05,
        damping_type: str = "rayleigh",
        period_1: Optional[float] = None,
        period_2: Optional[float] = None,
        gravity_patterns: Optional[dict[str, float]] = None,
        num_steps: Optional[int] = None,
    ) -> dict[str, Any]:
        """Run a native Newmark time-history analysis.

        Args:
            accel: Ground acceleration samples, one per time step, in the
                model's acceleration units (length / s²).
            dt: Time step (s).
            direction: Excitation direction — ``"X"``, ``"Y"`` or ``"Z"``.
            damping_ratio: Damping ratio ξ (Rayleigh or mass-proportional).
            damping_type: ``"rayleigh"`` (default, initial-stiffness βK₀),
                ``"rayleigh_tangent"`` (tangent-stiffness βK) or
                ``"mass_proportional"`` (``a1 = 0``, ``a0 = 4πξ/T1`` — the
                IK-2005 §4.3 convention).
            period_1: First Rayleigh period (s); ``None`` → from a 2-mode
                modal solve.
            period_2: Second Rayleigh period (s); ``None`` → from a 2-mode
                modal solve (a single-mode model falls back to
                ``period_1 * 0.5``).
            gravity_patterns: Load-pattern scale dict for the gravity stage
                (e.g. ``{"DEAD": 1.0}``).  ``None`` skips the gravity hand-off.
            num_steps: Number of integration steps (default ``len(accel)``).

        Returns:
            Dict with ``times`` (s), the excitation ``direction`` and the
            integration ``dt`` (s), per-node ``displacements``
            (``{node_tag: (converged_steps, 3) ndarray}``) and, only when
            ``transient_record_kinematics`` is enabled, ``velocities`` /
            ``accelerations`` (same shape, else empty dicts), ``base_shear``
            (per-step total base shear via global equilibrium
            ``Σ m·(a_rel + ag)`` over the nodes with a free excitation DOF),
            ``peak_displacement``
            (m), ``peak_base_shear`` (N), ``peak_plastic_rotation`` (the
            maximum total hinge deformation — rad for lumped hinges, 1/m for
            ``beamWithHinges`` end-section curvature), ``max_dissipated_energy``
            (N·m), ``peak_damage_rotation`` (the maximum hinge rotation
            normalised by its yield rotation, ``φj = θ/θ_y`` — dimensionless),
            ``max_damage_energy`` (the maximum hinge dissipated energy
            normalised by ``My·θ_y`` — dimensionless), ``num_yielded_hinges``,
            ``converged_steps`` and the two Rayleigh ``period_1`` /
            ``period_2``.

        The builder ``config`` may set ``transient_algorithm`` (the solver
        algorithm; default ``"Newton"``), ``transient_record_node_tags`` (an
        iterable of node tags whose histories are recorded; default ``None`` =
        every node), ``transient_record_kinematics`` (a bool enabling
        velocity/acceleration recording for the selected nodes; default
        ``False`` — only displacements are recorded) and
        ``transient_exclude_below_ground`` (a bool that additionally excludes
        below-ground free nodes from the base-shear sum; default ``False``).
        """
        # Nonlinear links (isolators, dampers) are the point of a transient
        # analysis; default them on, but let an explicit link_model="elastic"
        # override.  Resolve it *locally* — never write it into ``self.config``,
        # so a later ordinary build keeps its own default.
        link_model = self.config.get("link_model", "nonlinear")

        accel = np.asarray(accel, dtype=float)
        if num_steps is None:
            num_steps = len(accel)
        # Normalise once so the DOF lookup and the returned ``direction`` field
        # agree (downstream collection writes the schema-consistent uppercase
        # value the DOF resolution already used).
        direction = direction.upper()
        dof = {"X": 1, "Y": 2, "Z": 3}[direction]

        # ── Rebuild for an independent record ──
        # Each ground-motion record must start from a fresh domain: a previous
        # record leaves committed material/response state and its excitation
        # pattern behind, so reusing the domain would make the new record depend
        # on the old one.  Rebuild — reproducing the last build's config
        # overrides (e.g. the fiber sections from ``rebuild_with_fiber_sections``)
        # rather than the elastic defaults — re-apply any saved edge constraints,
        # and re-apply masses (``build_domain`` does not apply them).  Force the
        # resolved ``link_model`` so a prior per-build elastic override cannot
        # mask the transient nonlinear default.
        overrides = dict(self._last_build_overrides)
        overrides["link_model"] = link_model
        self.build_domain(config_overrides=overrides)
        self._reapply_edge_constraints()
        self.compute_seismic_masses()

        # ── Rayleigh periods (from a modal solve when not supplied) ──
        if period_1 is None or period_2 is None:
            modal = self.run_modal_analysis(
                num_modes=2, print_results=False, eigen_solver="fullGenLapack"
            )
            periods = list(modal.get("periods", []))
            if period_1 is None:
                period_1 = float(periods[0]) if periods else 0.2
            if period_2 is None:
                period_2 = float(periods[1]) if len(periods) > 1 else period_1 * 0.5

        # Damping matrix — C = a0 * M + a1 * K.
        a0, a1 = rayleigh_coefficients(damping_ratio, period_1, period_2, damping_type)

        # ── Gravity hand-off ──
        if gravity_patterns:
            self.create_loads(pattern_scales=gravity_patterns)
            self.run_static_analysis()
        # Reset pseudo-time to zero (the modal solve's static gravity probe, and
        # any gravity solve above, advance it) and lock applied loads so the
        # ground-motion Path series starts from t = 0.
        ops.loadConst("-time", 0.0)

        # ── Damping + uniform ground excitation ──
        # Use high, unique tags so they never collide with the load patterns
        # `create_loads()` / `_static_gravity_ok()` leave in the domain (those
        # use low sequential tags).
        ts_tag = 900001
        pattern_tag = 900002
        # Repeated runs on the same domain reuse these high tags; remove any
        # previous pattern / series first so a new record or dt does not
        # collide with (and fail to recreate over) the old objects.
        with contextlib.suppress(Exception):
            ops.remove("loadPattern", pattern_tag)
        with contextlib.suppress(Exception):
            ops.remove("timeSeries", ts_tag)
        # ── Damping: C = a0·M + a1·K ──
        # ``rayleigh`` (default) uses the *initial*-stiffness βK₀ (IK-2005
        # Appendix B.4 Eq B.8); ``rayleigh_tangent`` uses the *tangent*-stiffness
        # βK (C = a0·M + a1·K_t), whose stiffness-proportional leg decays as the
        # structure softens (P-Δ geometric stiffness).  The lumped-hinge
        # zeroLength springs carry no βK in either case: OpenSees ZeroLength
        # elements ignore stiffness-proportional Rayleigh damping by default
        # (``doRayleighDamping = 0``), so βK lands on the elastic members only —
        # the IK-2005 Appendix B.4 / MK-2003 Appendix A.4 zero-βK-on-springs rule
        # (DRAIN-2DX needs it manually; OpenSees gives it for free).
        if damping_type == "rayleigh_tangent":
            ops.rayleigh(a0, a1, 0.0, 0.0)
        else:
            ops.rayleigh(a0, 0.0, a1, 0.0)
        ops.timeSeries("Path", ts_tag, "-dt", dt, "-values", *accel)
        ops.pattern("UniformExcitation", pattern_tag, dof, "-accel", ts_tag)

        # ── Transient solver ──
        ops.wipeAnalysis()
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("EnergyIncr", 1.0e-6, 200, 0)
        # Algorithm is configurable.  Plain Newton is the default; the SAC
        # trilinear Hysteretic hinge has two sharp yield corners where plain
        # Newton fails to converge (the 3-story El Centro run died at t≈10.4 s),
        # so that model opts in to ``transient_algorithm='NewtonLineSearch'``.
        # The line search walks the Newton step back when a full step overshoots
        # a corner.
        ops.algorithm(self.config.get("transient_algorithm", "Newton"))
        ops.integrator("Newmark", 0.5, 0.25)
        ops.analysis("Transient")

        # ── Integrate and record ──
        all_node_tags = list(ops.getNodeTags())
        # Optional config subset of node tags whose histories are recorded
        # (default: every node).  Base shear still needs the *full* node set, so
        # ``all_node_tags`` is kept separately below.
        record_cfg = self.config.get("transient_record_node_tags")
        if record_cfg:
            wanted = {int(t) for t in record_cfg}
            record_node_tags = [t for t in all_node_tags if t in wanted]
        else:
            record_node_tags = all_node_tags

        # Velocity/acceleration recording is opt-in (default off): displacement
        # histories are always recorded for the selected nodes; the full
        # kinematic triplet is allocated and queried only when enabled.
        record_kinematics = bool(self.config.get("transient_record_kinematics", False))

        # Preallocate per-node kinematic histories (num_steps, 3); the returned
        # dicts are sliced to the converged step count at the end.
        disp_history: dict[int, np.ndarray] = {
            t: np.zeros((num_steps, 3)) for t in record_node_tags
        }
        vel_history: dict[int, np.ndarray] = (
            {t: np.zeros((num_steps, 3)) for t in record_node_tags} if record_kinematics else {}
        )
        accel_history: dict[int, np.ndarray] = (
            {t: np.zeros((num_steps, 3)) for t in record_node_tags} if record_kinematics else {}
        )

        # Cache each node's mass once before the time loop.
        node_mass = {t: float(ops.nodeMass(t, dof)) for t in all_node_tags}
        # Nodes whose excitation DOF is fixed carry their mass on the support
        # (a lateral ground tie), so exclude them from the base-shear sum; also
        # drop any massless free node (it contributes nothing).  The below-ground
        # basement exclusion is opt-in via ``transient_exclude_below_ground``.
        free_nodes = {
            t
            for t in _free_dof_node_tags(
                self.mesh_model,
                dof,
                ground_exclusion=bool(self.config.get("transient_exclude_below_ground", False)),
            )
            & set(all_node_tags)
            if node_mass[t] != 0.0
        }

        # Base shear via global equilibrium — the total nodal inertial force
        # Σ m·(a_rel + ag).  This is exact for a base-excited structure with no
        # applied loads (the benchmark convention) and is independent of how the
        # constraint handler resolves the base-node reaction.

        # Hinge damage tracking (φmax / Emax / Nd).  Two hinge topologies:
        # * a lumped zero-length hinge (``_hinge_sections[i] is None``) — a
        #   `zeroLength` element whose in-plane deformation is index 4 (dir 5,
        #   the strong-axis hinge);
        # * a beamWithHinges end section (``_hinge_sections[i]`` is 1 or 6) —
        #   the member-end curvature, read via ``section``.
        # Dissipated energy is the net work ∫M·dθ (trapezoidal), summed per
        # hinge.
        hinge_tags = list(getattr(self, "_hinge_tags", None) or [])
        hinge_theta_y = list(getattr(self, "_hinge_yield_rotations", None) or [])
        hinge_my = list(getattr(self, "_hinge_yield_moments", None) or [])
        hinge_sections = list(getattr(self, "_hinge_sections", None) or [])
        n_hinges = len(hinge_tags)
        hinge_prev_theta = [0.0] * n_hinges
        hinge_prev_moment = [0.0] * n_hinges
        hinge_energy = [0.0] * n_hinges
        hinge_peak_rotation = [0.0] * n_hinges
        hinge_yielded = [False] * n_hinges
        peak_plastic_rotation = 0.0
        # Opt-in full M-θ trace (deformation + basicForce per hinge per step),
        # for backbone-path diagnostics.  Off by default: it costs n_hinges ×
        # num_steps × 2 floats and is only wanted for hinge-behaviour studies.
        record_hinge_trace = bool(self.config.get("transient_record_hinge_trace", False))
        hinge_deform_trace: list[list[float]] = (
            [[] for _ in range(n_hinges)] if record_hinge_trace else []
        )
        hinge_moment_trace: list[list[float]] = (
            [[] for _ in range(n_hinges)] if record_hinge_trace else []
        )

        base_shear_steps: list[float] = []
        converged_steps = 0
        for _ in range(num_steps):
            if ops.analyze(1, dt) != 0:
                break
            step = converged_steps
            for t in record_node_tags:
                disp_history[t][step] = [float(ops.nodeDisp(t, d)) for d in (1, 2, 3)]
                if record_kinematics:
                    vel_history[t][step] = [float(ops.nodeVel(t, d)) for d in (1, 2, 3)]
                    accel_history[t][step] = [float(ops.nodeAccel(t, d)) for d in (1, 2, 3)]
            # Ground acceleration at the integrator's *current* pseudo-time after
            # this step (sample index ``step + 1`` — ``accel[0]`` is t=0),
            # zero once that time is beyond the acceleration series.
            ag = float(accel[step + 1]) if step + 1 < len(accel) else 0.0
            # Base shear via global equilibrium over the free-DOF nodes, reusing
            # the recorded acceleration where available (no duplicate nodeAccel
            # call for the recorded subset).
            shear = 0.0
            for t in free_nodes:
                if record_kinematics and t in accel_history:
                    a_rel = float(accel_history[t][step][dof - 1])
                else:
                    a_rel = float(ops.nodeAccel(t, dof))
                shear += node_mass[t] * (a_rel + ag)
            base_shear_steps.append(shear)
            for i, tag in enumerate(hinge_tags):
                sec_num = hinge_sections[i] if hinge_sections else None
                if sec_num is None:
                    deform = float(ops.eleResponse(tag, "deformation")[4])
                    # ``basicForce`` is the zeroLength element's local/basic
                    # force, so its dir-5 component shares the frame and sign
                    # of the dir-5 ``deformation`` — no orientation sign fix is
                    # needed (unlike the global ``force`` response).
                    moment = float(ops.eleResponse(tag, "basicForce")[4])
                else:
                    deform = float(ops.eleResponse(tag, "section", sec_num, "deformation")[0])
                    moment = float(ops.eleResponse(tag, "section", sec_num, "force")[0])
                peak_plastic_rotation = max(peak_plastic_rotation, abs(deform))
                hinge_peak_rotation[i] = max(hinge_peak_rotation[i], abs(deform))
                hinge_energy[i] += (
                    0.5 * (hinge_prev_moment[i] + moment) * (deform - hinge_prev_theta[i])
                )
                if hinge_theta_y and abs(deform) > hinge_theta_y[i]:
                    hinge_yielded[i] = True
                if record_hinge_trace:
                    hinge_deform_trace[i].append(deform)
                    hinge_moment_trace[i].append(moment)
                hinge_prev_theta[i] = deform
                hinge_prev_moment[i] = moment
            converged_steps += 1

        times = np.arange(converged_steps) * dt
        displacements = {t: v[:converged_steps] for t, v in disp_history.items()}
        velocities = {t: v[:converged_steps] for t, v in vel_history.items()}
        accelerations = {t: v[:converged_steps] for t, v in accel_history.items()}
        peak = 0.0
        for v in displacements.values():
            if v.size:
                peak = max(peak, float(np.max(np.abs(v))))

        # ── Damage normalisation (φj = θ/θ_y, dEj = E/(My·θ_y)) ──
        # The raw ``peak_plastic_rotation`` / ``max_dissipated_energy`` are the
        # benchmark's absolute damage measures; the normalised forms divide each
        # hinge's peak rotation by its yield rotation and its dissipated energy
        # by the elastic energy ``My·θ_y``, so the damage indices are comparable
        # across members (and match the Ibarra–Krawinkler φj / dEj definitions).
        peak_damage_rotation = 0.0
        max_damage_energy = 0.0
        for i in range(n_hinges):
            ty = hinge_theta_y[i] if i < len(hinge_theta_y) else 0.0
            if ty > 0.0:
                peak_damage_rotation = max(peak_damage_rotation, hinge_peak_rotation[i] / ty)
            my = hinge_my[i] if i < len(hinge_my) else 0.0
            denom = my * ty
            if denom > 0.0:
                max_damage_energy = max(max_damage_energy, hinge_energy[i] / denom)

        result = {
            "times": times,
            "direction": direction,
            "dt": dt,
            "displacements": displacements,
            "velocities": velocities,
            "accelerations": accelerations,
            "base_shear": np.asarray(base_shear_steps),
            "peak_displacement": peak,
            "peak_base_shear": float(np.max(np.abs(base_shear_steps))) if base_shear_steps else 0.0,
            "peak_plastic_rotation": peak_plastic_rotation,
            "max_dissipated_energy": float(max(hinge_energy)) if hinge_energy else 0.0,
            "peak_damage_rotation": peak_damage_rotation,
            "max_damage_energy": max_damage_energy,
            "num_yielded_hinges": int(sum(hinge_yielded)),
            "converged_steps": converged_steps,
            "period_1": period_1,
            "period_2": period_2,
            # Per-hinge diagnostics (backbone-path studies).  ``hinge_tags``
            # aligns element tag i with ``hinge_yield_rotations[i]`` (θy),
            # ``hinge_yield_moments[i]`` (My), ``hinge_peak_rotations[i]``
            # (peak |θ|) and ``hinge_damage_rotations[i]`` (peak θ/θy).
            "hinge_tags": list(hinge_tags),
            "hinge_yield_rotations": list(hinge_theta_y),
            "hinge_yield_moments": list(hinge_my),
            "hinge_peak_rotations": list(hinge_peak_rotation),
            "hinge_damage_rotations": [
                hinge_peak_rotation[i] / hinge_theta_y[i]
                if i < len(hinge_theta_y) and hinge_theta_y[i] > 0.0
                else 0.0
                for i in range(n_hinges)
            ],
        }
        if record_hinge_trace:
            result["hinge_traces"] = {
                "deformation": hinge_deform_trace,
                "moment": hinge_moment_trace,
            }
        return result
