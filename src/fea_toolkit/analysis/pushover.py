"""Pushover (nonlinear static) analysis — capacity solve split from CSM.

The pushover solve is separated from the CSM/ADRS post-processing:

* :func:`run_pushover_capacity` — the capacity curve only (no ADRS / pp).
* :func:`run_performance_point_analysis` — CSM/ADRS post-processing.
* :func:`run_pushover_analysis` — the backward-compatible wrapper composing
  both into the historical per-direction result.

Supports steel (OpenSeesPy) and RC (OpenSeesPy or Tcl/Xara export)
nonlinear pushover.

Steel path
    Wraps :func:`~fea_toolkit.opensees.pushover.run_pushover_4dir`.
    Uses :class:`~fea_toolkit.opensees.analysis_builder.AnalysisBuilder`
    with steel fiber sections, Hysteretic brace trusses, and CSM.

RC path (OpenSeesPy, preferred)
    Wraps :func:`~fea_toolkit.opensees.pushover.pushover_rc_openseespy`.
    Uses ``forceBeamColumn`` fiber sections (Concrete01, Steel02) and
    optional nonlinear shell walls.  Supports single-direction or
    four-direction push with CSM post-processing.  Dispatched from
    :func:`run_pushover_analysis` when ``material_type="rc"`` (unless
    ``config["use_tcl_fallback"]`` is set).

RC path (Tcl/Xara export, alternate backend)
    Exports the model to Tcl via
    :func:`~fea_toolkit.opensees.recorder.export_mesh_model_to_tcl`,
    appends ``pushover_tcl()`` commands, and runs via
    :class:`~fea_toolkit.opensees.recorder.XaraTclRunner`.
    Orchestrated in :mod:`fea_toolkit.analysis.pushover_tcl`.
"""

import logging
from typing import TYPE_CHECKING, Any, Optional

from ..spectrum import ResponseSpectrum
from .base import (
    _PUSHOVER_RC_DEFAULTS,
    AnalysisResult,
)

if TYPE_CHECKING:
    from fea_toolkit.io.log import PipelineLog
    from fea_toolkit.model.mesh_model import MeshModel

logger = logging.getLogger(__name__)


# ── Shared RC-config / modal-data helpers ─────────────────────────


def _build_rc_config(config: Optional[dict]) -> dict:
    """Merge user config over the RC defaults with fiber sections forced on."""
    rc_config = dict(_PUSHOVER_RC_DEFAULTS)
    rc_config.update(config or {})
    rc_config["create_fiber_sections"] = True
    return rc_config


def _resolve_modal_data(modal_result: AnalysisResult) -> dict:
    """Return the modal result data as a dict (unwrapping a bare value)."""
    modal_data = modal_result.data
    if not isinstance(modal_data, dict):
        modal_data = {"modal": modal_data}
    return modal_data


def run_pushover_capacity(
    mesh_model: "MeshModel",
    modal_result: Optional[AnalysisResult] = None,
    material_type: str = "steel",
    gravity_patterns: Optional[dict[str, float]] = None,
    lateral_load_type: str = "mode1",
    lateral_pattern_name: Optional[str] = None,
    lateral_point_nodes: Optional[list[int]] = None,
    max_disp_val: float = 0.30,
    num_steps: int = 50,
    brace_type: str = "truss",
    brace_sections: Optional[list] = None,
    rs_modal_base_shear: Optional[dict[str, list[float]]] = None,
    control_node_tag: Optional[int] = None,
    control_node_id: Optional[str] = None,
    directions: str = "4dir",
    name: str = "Pushover",
    config: Optional[dict] = None,
    return_builders: bool = False,
    log: Optional["PipelineLog"] = None,
) -> AnalysisResult:
    """Run the pushover solve and return the **capacity curve only**.

    No spectrum, ADRS or performance point is computed — that is
    :func:`run_performance_point_analysis`.  The returned ``data`` maps each
    direction label (``"+X"`` …) to ``{"results": …, "mode_index": …,
    "rs_warning": …, ("builder": …)}``, where ``results`` is the capacity
    curve (``control_disp`` / ``base_shear`` …).

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        modal_result: Result from a preceding :func:`run_modal_analysis` —
            required for ``mode1`` (mode shapes + best-mode selection), not
            for the CSM.
        material_type: ``"steel"`` (default) or ``"rc"``.
        gravity_patterns: Dict mapping pattern name → scale factor.
        lateral_load_type: One of ``"uniform"``, ``"triangular"``,
            ``"mode1"`` (default).
        max_disp_val: Maximum control displacement (model length units).
        num_steps: Number of push increments (default 50).
        brace_type: ``"truss"`` for steel braces, ``"beam"`` for elastic.
        brace_sections: Section names to treat as braces.
        rs_modal_base_shear: Per-mode RS base shear ``{"X": [...],
            "Y": [...]}`` for mode1 pattern validation (diagnostic only).
        directions: ``"4dir"`` (default) or a single label ``"+X"``,
            ``"-X"``, ``"+Y"``, ``"-Y"``.
        name: Result label (default ``"Pushover"``).
        config: Builder config overrides (merged over the material-type
            defaults).
        return_builders: When ``True``, each direction's ``AnalysisBuilder``
            is retained under ``data[label]["builder"]``.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        :class:`AnalysisResult` (``analysis_type="PushoverCapacity"``).
    """
    config = config or {}

    # ── RC paths ────────────────────────────────────────────────────
    if material_type == "rc":
        if config.get("use_tcl_fallback", False):
            from fea_toolkit.analysis.pushover_tcl import run_rc_pushover_tcl

            data, metadata = run_rc_pushover_tcl(
                mesh_model,
                _resolve_modal_data(modal_result) if modal_result is not None else {},
                _build_rc_config(config),
                lateral_load_type=lateral_load_type,
                max_disp_val=max_disp_val,
                num_steps=num_steps,
            )
            metadata = dict(metadata or {})
            metadata["units"] = getattr(mesh_model, "units", {})
            return AnalysisResult(
                name=name, analysis_type="PushoverCapacity", data=data, metadata=metadata
            )

        from fea_toolkit.opensees.pushover import pushover_rc_openseespy

        modal_data = _resolve_modal_data(modal_result) if modal_result is not None else None
        rc_config = _build_rc_config(config)
        # The explicit *directions* argument takes precedence over any
        # ``directions`` value inside *config*; fall back to config (then
        # ``"4dir"``) only when the argument is left at its default.
        dirs = directions if directions != "4dir" else rc_config.get("directions", "4dir")

        result = pushover_rc_openseespy(
            mesh_model,
            modal_result=modal_data,
            directions=dirs,
            gravity_patterns=gravity_patterns,
            lateral_load_type=lateral_load_type,
            lateral_pattern_name=lateral_pattern_name,
            lateral_point_nodes=lateral_point_nodes,
            max_disp=max_disp_val,
            num_steps=num_steps,
            config=rc_config,
            rs_modal_base_shear=rs_modal_base_shear,
            control_node_tag=control_node_tag,
            control_node_id=control_node_id,
            verbose=rc_config.get("verbose", False),
            node_mass_overrides=rc_config.get("node_mass_overrides"),
            return_builders=return_builders,
            with_csm=False,
            log=log,
        )
        return AnalysisResult(
            name=name,
            analysis_type="PushoverCapacity",
            data=result,
            metadata={
                "material_type": "rc",
                "path": "openseespy",
                "directions": dirs,
                "lateral_load_type": lateral_load_type,
                "max_disp_val": max_disp_val,
                "num_steps": num_steps,
                "config": config,
                "units": getattr(mesh_model, "units", {}),
            },
        )

    # ── Steel path (OpenSeesPy) ─────────────────────────────────────
    from fea_toolkit.opensees.pushover import run_pushover_4dir

    modal_data = _resolve_modal_data(modal_result) if modal_result is not None else None

    result = run_pushover_4dir(
        mesh_model,
        modal_result=modal_data,
        gravity_patterns=gravity_patterns,
        lateral_load_type=lateral_load_type,
        lateral_pattern_name=lateral_pattern_name,
        lateral_point_nodes=lateral_point_nodes,
        max_disp_val=max_disp_val,
        num_steps=num_steps,
        brace_type=brace_type,
        brace_sections=brace_sections,
        rs_modal_base_shear=rs_modal_base_shear,
        control_node_tag=control_node_tag,
        control_node_id=control_node_id,
        verbose=config.get("verbose", False),
        config=config,
        return_builders=return_builders,
        with_csm=False,
        log=log,
    )

    return AnalysisResult(
        name=name,
        analysis_type="PushoverCapacity",
        data=result,
        metadata={
            "material_type": "steel",
            "lateral_load_type": lateral_load_type,
            "max_disp_val": max_disp_val,
            "num_steps": num_steps,
            "brace_type": brace_type,
            "config": config,
            "units": getattr(mesh_model, "units", {}),
        },
    )


def run_performance_point_analysis(
    capacity_result: AnalysisResult,
    modal_result: AnalysisResult,
    spectrum: Optional[ResponseSpectrum] = None,
    tg: float = 0.25,
    alpha_max_rare: float = 0.50,
    zeta: float = 0.05,
    directions: str = "4dir",
    name: str = "Performance Point",
    bilinearize_method: str = "composite",
    bilinearize_config: Optional[dict] = None,
    units: Optional[dict[str, str]] = None,
) -> AnalysisResult:
    """Compute CSM/ADRS performance points from a capacity result.

    Pure post-processing over the :func:`run_pushover_capacity` output and a
    modal result — no OpenSees solve.  ``data`` maps each direction label to
    ``{"adrs": …, "pp": …, "spectrum": {"T": …, "Sa": …}}``.

    Args:
        capacity_result: ``AnalysisResult`` from :func:`run_pushover_capacity`
            whose ``data`` maps each direction to a dict with a ``results``
            key (the capacity curve).
        modal_result: Result from :func:`run_modal_analysis` carrying the
            ``modal`` and ``shapes`` blocks.
        spectrum: Optional demand spectrum.  ``None`` → a GB 50011 rare-event
            fallback built from *tg* / *alpha_max_rare* / *zeta* and *units*.
        tg: GB 50011 characteristic period (s).
        alpha_max_rare: Seismic influence coefficient (rare event).
        zeta: Damping ratio.
        directions: Which directions to process (``"4dir"`` or a single label).
        name: Result label.
        bilinearize_method: CSM bilinearisation method (default ``"composite"``).
        bilinearize_config: Optional dict passed to the bilinearisation.
        units: Model unit dict for the spectrum fallback; defaults to
            ``capacity_result.metadata["units"]``.

    Returns:
        :class:`AnalysisResult` (``analysis_type="PerformancePoint"``).
    """
    from ..model.csm import compute_performance_point, pushover_to_adrs
    from ..utils import g_from_units

    modal_data = _resolve_modal_data(modal_result)
    modal = modal_data.get("modal", modal_data)
    shapes = modal_data.get("shapes", {}) if isinstance(modal_data, dict) else {}

    if units is None:
        units = (capacity_result.metadata or {}).get("units") or {
            "F": "N",
            "L": "m",
            "T": "C",
        }
    if spectrum is None:
        spectrum = ResponseSpectrum.from_gb50011(
            alpha_max=alpha_max_rare,
            tg=tg,
            zeta=zeta,
            g=g_from_units(units),
            description="GB 50011 rare fallback",
        )
    T_spec = spectrum.T
    Sa_spec = spectrum.Sa

    out: dict[str, Any] = {}
    for label, cap in capacity_result.data.items():
        if not isinstance(cap, dict):
            continue
        results = cap.get("results")
        if not isinstance(results, dict):
            continue
        direction = label[-1]  # "X" / "Y" from "+X" / "-X" / "+Y" / "-Y"
        try:
            adrs = pushover_to_adrs(results, modal, shapes, direction=direction)
            pp = compute_performance_point(
                results,
                modal,
                shapes,
                T_spec,
                Sa_spec,
                direction=direction,
                damping_ratio=zeta,
                bilinearize_method=bilinearize_method,
                bilinearize_config=bilinearize_config,
            )
        except ValueError as e:
            logger.warning("Performance point %s skipped — %s", label, e)
            continue
        out[label] = {"adrs": adrs, "pp": pp, "spectrum": {"T": T_spec, "Sa": Sa_spec}}

    return AnalysisResult(
        name=name,
        analysis_type="PerformancePoint",
        data=out,
        metadata={
            "directions": directions,
            "bilinearize_method": bilinearize_method,
            "units": units,
        },
    )


def run_pushover_analysis(
    mesh_model: "MeshModel",
    modal_result: AnalysisResult,
    material_type: str = "steel",
    gravity_patterns: Optional[dict[str, float]] = None,
    lateral_load_type: str = "mode1",
    max_disp_val: float = 0.30,
    num_steps: int = 50,
    brace_type: str = "truss",
    brace_sections: Optional[list] = None,
    rs_modal_base_shear: Optional[dict[str, list[float]]] = None,
    spectrum: Optional[ResponseSpectrum] = None,
    directions: str = "4dir",
    name: str = "Pushover",
    config: Optional[dict] = None,
    return_builders: bool = False,
    log: Optional["PipelineLog"] = None,
    *,
    lateral_pattern_name: Optional[str] = None,
    lateral_point_nodes: Optional[list[int]] = None,
    control_node_tag: Optional[int] = None,
    control_node_id: Optional[str] = None,
) -> AnalysisResult:
    """Run pushover with CSM evaluation (capacity + performance point).

    Thin backward-compatible wrapper composing :func:`run_pushover_capacity`
    (the solve) and :func:`run_performance_point_analysis` (the CSM
    post-processing) into the historical per-direction result
    ``{direction: {"results": …, "adrs": …, "pp": …, "mode_index": …,
    "rs_warning": …, "spectrum": …}}``.

    The positional parameters through ``log`` retain the historical pre-split
    order; ``lateral_pattern_name``, ``lateral_point_nodes``,
    ``control_node_tag`` and ``control_node_id`` were added after the split and
    are **keyword-only**, so existing positional calls keep their original
    meaning.  Use :func:`run_pushover_capacity` for the capacity curve alone.
    """
    config = config or {}

    # The RC Tcl fallback performs no ADRS conversion — its result is already
    # capacity-only, so there is no performance-point step to compose.
    if material_type == "rc" and config.get("use_tcl_fallback", False):
        capacity = run_pushover_capacity(
            mesh_model,
            modal_result,
            material_type=material_type,
            gravity_patterns=gravity_patterns,
            lateral_load_type=lateral_load_type,
            lateral_pattern_name=lateral_pattern_name,
            lateral_point_nodes=lateral_point_nodes,
            max_disp_val=max_disp_val,
            num_steps=num_steps,
            brace_type=brace_type,
            brace_sections=brace_sections,
            rs_modal_base_shear=rs_modal_base_shear,
            control_node_tag=control_node_tag,
            control_node_id=control_node_id,
            directions=directions,
            name=name,
            config=config,
            return_builders=return_builders,
            log=log,
        )
        return AnalysisResult(
            name=name,
            analysis_type="PushoverAnalysis",
            data=capacity.data,
            metadata=capacity.metadata,
        )

    capacity = run_pushover_capacity(
        mesh_model,
        modal_result,
        material_type=material_type,
        gravity_patterns=gravity_patterns,
        lateral_load_type=lateral_load_type,
        lateral_pattern_name=lateral_pattern_name,
        lateral_point_nodes=lateral_point_nodes,
        max_disp_val=max_disp_val,
        num_steps=num_steps,
        brace_type=brace_type,
        brace_sections=brace_sections,
        rs_modal_base_shear=rs_modal_base_shear,
        control_node_tag=control_node_tag,
        control_node_id=control_node_id,
        directions=directions,
        name=name,
        config=config,
        return_builders=return_builders,
        log=log,
    )

    pp = run_performance_point_analysis(
        capacity,
        modal_result,
        spectrum=spectrum,
        directions=directions,
        name=name,
        bilinearize_method=(config or {}).get("bilinearize_method", "composite"),
        bilinearize_config=(config or {}).get("bilinearize_config"),
    )

    combined: dict[str, Any] = {}
    for direction, cap in capacity.data.items():
        entry = dict(cap) if isinstance(cap, dict) else {"results": cap}
        entry.update(pp.data.get(direction, {}))
        combined[direction] = entry

    return AnalysisResult(
        name=name,
        analysis_type="PushoverAnalysis",
        data=combined,
        metadata=capacity.metadata,
    )


def run_cyclic_analysis(
    mesh_model: "MeshModel",
    protocol,
    gravity_patterns: Optional[dict[str, float]] = None,
    direction: Optional[str] = None,
    control_node_id: Optional[str] = None,
    control_node_tag: Optional[int] = None,
    material_type: str = "steel",
    name: str = "Cyclic",
    config: Optional[dict] = None,
    record_element_forces: bool = False,
    log: Optional["PipelineLog"] = None,
) -> AnalysisResult:
    """Run a static cyclic analysis from a displacement protocol.

    Thin facade over :meth:`AnalysisBuilder.run_cyclic_analysis` — the
    ``SP`` + ``Path`` prescribed-displacement runner.  Returns the per-step
    hysteresis (``control_disp`` vs ``base_shear``) as an ``AnalysisResult``.

    On non-convergence the facade re-runs the push with each curve leg's step
    count doubled (a curve-level ``dstep / 2`` fallback): the runner cannot
    step-halve *in place* — re-creating its ``LoadControl`` integrator resets
    the pseudo-time and snaps the prescribed displacement back to the curve
    origin (the unload hazard the ``sp`` constraint otherwise avoids).
    ``config["cyclic_max_refinements"]`` caps the refinements (default 6, i.e.
    up to 64× the authored step count).

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        protocol: A :class:`~fea_toolkit.model.load_protocol.DisplacementProtocol`.
        gravity_patterns: Dict mapping pattern name → scale factor.  ``None``
            applies the default gravity combination (``DEAD`` / ``DEAD SDL`` /
            ``LL``); an explicitly empty mapping disables gravity preload.
        direction: Control DOF direction (``"X"`` / ``"Y"`` / ``"Z"``).
            ``None`` uses the protocol's authored ``dof``.
        control_node_id: SAP node id of the control node.
        control_node_tag: OpenSees node tag of the control node (alternative).
        material_type: ``"steel"`` or ``"rc"``.
        name: Result label.
        config: Builder config overrides.
        record_element_forces: Retain per-step frame end forces.
        log: Optional pipeline log.

    Returns:
        :class:`AnalysisResult` (``analysis_type="CyclicAnalysis"``).
    """
    from dataclasses import replace

    from fea_toolkit.model.load_protocol import CurveSegment
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    config = config or {}
    builder_cfg = _build_rc_config(config) if material_type == "rc" else dict(config)

    # ── Curve-refinement (step-halving) fallback ──
    # Each attempt rebuilds a fresh OpenSees domain (build_domain wipes), so
    # retrying with a finer curve is a clean re-run, never an in-place
    # integrator re-creation.  Refinement stops when the finer curve either
    # converges or stalls at the same displacement (a material/element limit —
    # e.g. the native beamColumnJoint's reversal — rather than a step-size
    # issue), so a curve that cannot be helped is not re-run to exhaustion.
    curve = list(protocol.curve)
    max_refinements = int(builder_cfg.get("cyclic_max_refinements", 6))
    result: dict = {}
    prev_progress: Optional[float] = None
    for _refinement in range(max_refinements + 1):
        proto = replace(protocol, curve=curve)
        ab = AnalysisBuilder(mesh_model, builder_cfg, log=log)
        result = ab.run_cyclic_analysis(
            proto,
            gravity_patterns=(
                {"DEAD": 1.0, "DEAD SDL": 1.0, "LL": 0.5}
                if gravity_patterns is None
                else gravity_patterns
            ),
            direction=direction,
            control_node_tag=control_node_tag,
            control_node_id=control_node_id,
            print_progress=builder_cfg.get("verbose", False),
            record_element_forces=record_element_forces,
        )
        statuses = result.get("status") or []
        if statuses and all(int(s) == 0 for s in statuses):
            break
        # Progress = the fraction of the curve the push traversed before
        # stalling.  It is step-size-invariant, so it distinguishes a step-size
        # failure (coarse curve, progress grows as the curve is refined) from a
        # material/element limit (the native beamColumnJoint's reversal, which
        # stalls at the same fraction however fine the curve).
        ctrl = result.get("control_disp") or []
        total_steps = sum(seg.n_steps for seg in curve)
        progress = (len(ctrl) - 1) / total_steps if total_steps else 1.0
        if prev_progress is not None and progress <= prev_progress + 0.01:
            break
        prev_progress = progress
        curve = [CurveSegment(seg.value, seg.n_steps * 2) for seg in curve]

    return AnalysisResult(
        name=name,
        analysis_type="CyclicAnalysis",
        data=result,
        metadata={
            "material_type": material_type,
            "protocol": getattr(protocol, "name", ""),
            "direction": direction,
            "config": config,
            "units": getattr(mesh_model, "units", {}),
        },
    )
