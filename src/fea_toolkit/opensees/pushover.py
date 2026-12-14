"""
Pushover analysis orchestration — multi-direction, multi-pattern.
"""

import logging
from typing import Optional

import numpy as np

from ..io.log import PipelineLog, coerce_log
from ..spectrum import ResponseSpectrum
from ..utils import g_from_units

logger = logging.getLogger(__name__)


def _select_control_node(mesh_model, control_node_tag=None, control_node_id=None):
    """Pick the pushover control node.

    An explicit ``control_node_tag`` (OpenSees integer tag) or
    ``control_node_id`` (SAP string label) wins when given.  Otherwise the
    default is the node nearest the plan centroid of the highest
    *significant* floor level — a naive ``max(z)`` selection can land on an
    isolated rooftop appendage (e.g. a penthouse holding < 25 % of the node
    count of the floor below), whose local flexibility distorts the
    capacity curve and the CSM/ADRS conversion.

    Returns:
        The chosen :class:`~fea_toolkit.model.sap_data.Node`.
    """
    nodes = list(mesh_model.nodes.values())
    if not nodes:
        raise ValueError("cannot select control node — model has no nodes")

    if control_node_tag is not None:
        for n in nodes:
            if n.node_tag == int(control_node_tag):
                return n
        raise ValueError(f"control_node_tag {control_node_tag} not found in the mesh model")
    if control_node_id is not None:
        n = mesh_model.nodes.get(str(control_node_id))
        if n is None:
            raise ValueError(f"control_node_id {control_node_id} not found in the mesh model")
        return n

    levels: dict[float, list] = {}
    for n in nodes:
        levels.setdefault(round(n.z, 3), []).append(n)
    ordered = sorted(levels.items(), key=lambda kv: -kv[0])
    max_count = max(len(v) for v in levels.values())
    chosen = None
    for _z, level_nodes in ordered:
        # Skip appendage levels (very few nodes relative to the busiest
        # floor).  The guard `>= max(4, ...)` keeps tiny flat models safe.
        if len(level_nodes) >= max(4, 0.25 * max_count):
            chosen = level_nodes
            break
    if chosen is None:
        chosen = ordered[0][1]
    cx = sum(n.x for n in chosen) / len(chosen)
    cy = sum(n.y for n in chosen) / len(chosen)
    return min(chosen, key=lambda n: (n.x - cx) ** 2 + (n.y - cy) ** 2)


def run_pushover_4dir(
    mesh_model,
    modal_result: Optional[dict] = None,
    gravity_patterns: Optional[dict[str, float]] = None,
    lateral_load_type: str = "uniform",
    max_disp_val: float = 0.30,
    num_steps: int = 50,
    tg: float = 0.25,
    alpha_max_rare: float = 0.50,
    zeta: float = 0.05,
    verbose: bool = False,
    brace_type: str = "truss",
    brace_sections: Optional[list] = None,
    rs_modal_base_shear: Optional[dict[str, list[float]]] = None,
    spectrum: Optional[ResponseSpectrum] = None,
    bilinearize_method: str = "composite",
    bilinearize_config: Optional[dict] = None,
    control_node_tag: Optional[int] = None,
    control_node_id: Optional[str] = None,
    config: Optional[dict] = None,
    return_builders: bool = False,
    log: Optional[PipelineLog] = None,
    *,
    lateral_pattern_name: Optional[str] = None,
    lateral_point_nodes: Optional[list[int]] = None,
    with_csm: bool = True,  # False → capacity curve only (skip ADRS / performance point)
) -> dict:
    """Run pushover in all 4 directions with CSM (two-stage path).

    The topology work (Preprocessor) is already done — each direction
    creates a lightweight ``AnalysisBuilder`` from the shared
    *mesh_model*.

    Args:
        mesh_model: Shared MeshModel from Preprocessor.
        modal_result: Dict with ``'modal'`` and ``'shapes'`` keys.
        gravity_patterns: Optional dict mapping pattern name → scale factor.
        lateral_load_type: One of ``'uniform'``, ``'triangular'``,
            ``'mode1'``.
        max_disp_val: Maximum control displacement magnitude, in the
            model's length units (``mesh_model.units["L"]``).
        num_steps: Number of push increments.
        tg: Characteristic period for GB 50011 spectrum (s).
        alpha_max_rare: Seismic influence coefficient (rare event).
        zeta: Damping ratio.
        spectrum: Optional pre-computed demand spectrum (T/Sa).  When
            ``None`` a GB 50011 rare-event spectrum is built from *tg* /
            *alpha_max_rare*.
        bilinearize_method: Bilinearisation method for the CSM performance
            point: ``'composite'`` (default), ``'stiffness_change'``,
            ``'equal_energy'``, or ``'rc'`` / ``'de_luca_10pct'`` (the
            De Luca 10 %-secant rule for curved RC backbones).
        bilinearize_config: Optional dict passed to the bilinearisation
            function.
        verbose: Print progress.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or a
            ``bool``) to collect events; ``None`` derives one from
            *verbose*.
        brace_type: ``'truss'`` (Hysteretic) or ``'beam'`` (subdivided).
        brace_sections: Section names to treat as braces.
        rs_modal_base_shear: Per-direction RS base shear for mode
            validation ``{"X": [...], "Y": [...]}``.
        control_node_tag: OpenSees node tag to use as the
            displacement-control node.  When ``None`` the node nearest the
            plan centroid of the highest significant floor level is
            selected (a naive ``max(z)`` can pick an isolated rooftop
            appendage).
        control_node_id: SAP2000 node ID (string label) for the control
            node, alternative to *control_node_tag*.
        config: Optional builder config overrides merged over the
            direction's default (e.g. ``record_pushover_steps=True`` to
            retain per-step results for
            :func:`fea_toolkit.io.stage_writer.write_model_stages`).
        return_builders: When ``True``, each direction's
            ``AnalysisBuilder`` is retained under
            ``all_out[label]["builder"]`` (needed to export per-step
            frame/shell/node results).

    Returns:
        ``{direction: {"results": ..., "adrs": ..., "pp": ...,
        "spectrum": {"T": ..., "Sa": ...}, ...}}`` dict — ``spectrum`` is
        the demand spectrum each direction's performance point was
        evaluated against, so a caller can re-plot the ADRS demand curve
        faithfully.
    """
    from fea_toolkit.model.csm import check_modal_pushover_mode
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    log = coerce_log(log) if log is not None else PipelineLog(verbose=verbose, collect=False)

    if gravity_patterns is None:
        gravity_patterns = {"DEAD": 1.0, "DEAD SDL": 1.0, "LL": 0.5}

    modal = (modal_result or {}).get("modal", {})
    shapes = (modal_result or {}).get("shapes", {})

    dirs = ["+X", "-X", "+Y", "-Y"]
    dir_cfg = {
        "+X": {"dir": "X", "disp": max_disp_val},
        "-X": {"dir": "X", "disp": -max_disp_val},
        "+Y": {"dir": "Y", "disp": max_disp_val},
        "-Y": {"dir": "Y", "disp": -max_disp_val},
    }

    # Derive gravity acceleration from the model's unit system.
    g = g_from_units(mesh_model.units)

    roof_node = _select_control_node(
        mesh_model, control_node_tag=control_node_tag, control_node_id=control_node_id
    )
    roof_tag = roof_node.node_tag

    if spectrum is None:
        spectrum = ResponseSpectrum.from_gb50011(
            alpha_max=alpha_max_rare,
            tg=tg,
            zeta=zeta,
            g=g,
            description="GB 50011 rare fallback",
        )
    T_spec = spectrum.T
    Sa_spec = spectrum.Sa

    if brace_type == "truss":
        builder_cfg = {
            "element_type": "elasticBeamColumn",
            "split_elements": True,
            "brace_truss": True,
            "verbose": False,
        }
        if brace_sections is not None:
            builder_cfg["brace_sections"] = brace_sections
    else:
        builder_cfg = {
            "element_type": "dispBeamColumn",
            "beam_integration": "Lobatto",
            "num_int_pts": 3,
            "split_elements": False,
            "subdivide_braces": True,
            "brace_n_segments": 4,
            "brace_imperfection_ratio": 0.001,
            "verbose": False,
        }

    # Builder config overrides (e.g. ``record_pushover_steps=True`` to
    # enable per-step export via :func:`write_model_stages`).
    if config:
        builder_cfg.update(config)

    all_out = {}
    for label in dirs:
        cfg = dir_cfg[label]
        log.info("pushover", f"Pushover {label} (brace_type={brace_type}) ...")

        # Determine best mode for this push direction
        best_mode_idx = 0
        # Initialise before the try block so the later mode1 validation
        # can safely reference ``ratios`` even when modal-property
        # extraction fails (mirrors pushover_rc_openseespy).
        ratios = []
        try:
            mp = modal.get("modal_props", {})
            dir_key = "partiMassRatiosMX" if cfg["dir"] == "X" else "partiMassRatiosMY"
            ratios = mp.get(dir_key, [])
            if ratios:
                best_mode_idx = int(np.argmax(np.abs(ratios)))
        except Exception:
            pass

        ab = AnalysisBuilder(mesh_model, builder_cfg, log=log)

        try:
            results = ab.run_pushover_analysis(
                gravity_patterns=gravity_patterns,
                lateral_load_type=lateral_load_type,
                lateral_direction=cfg["dir"],
                control_node_tag=roof_tag,
                max_disp=cfg["disp"],
                num_steps=num_steps,
                mode_shapes=shapes if lateral_load_type == "mode1" else None,
                mode_index=best_mode_idx,
                lateral_pattern_name=lateral_pattern_name,
                lateral_point_nodes=lateral_point_nodes,
                print_progress=verbose,
            )
        except RuntimeError as e:
            logger.warning("Pushover %s skipped — gravity analysis failed: %s", label, e)
            continue

        # A degenerate capacity curve (e.g. gravity produced too few valid
        # steps) must skip the direction, not abort the whole 4-direction
        # run — mirrors the gravity-failure skip above.
        adrs = None
        pp = None
        if with_csm:
            try:
                adrs = ab.pushover_to_adrs(results, modal, shapes, direction=cfg["dir"])
                pp = ab.compute_performance_point(
                    results,
                    modal,
                    shapes,
                    T_spec,
                    Sa_spec,
                    direction=cfg["dir"],
                    bilinearize_method=bilinearize_method,
                    bilinearize_config=bilinearize_config,
                )
            except ValueError as e:
                logger.warning("Pushover %s skipped — no valid capacity spectrum: %s", label, e)
                continue

        # Validate mode selection against RS
        rs_warning = None
        if lateral_load_type == "mode1" and rs_modal_base_shear is not None:
            rs_list = rs_modal_base_shear.get(cfg["dir"])
            if rs_list:
                _, _rs_dom, rs_warning = check_modal_pushover_mode(
                    cfg["dir"],
                    ratios or [],
                    rs_list,
                )
                if rs_warning:
                    log.warning("pushover", str(rs_warning))

        entry = {
            "results": results,
            "mode_index": best_mode_idx,
            "rs_warning": rs_warning,
        }
        if with_csm:
            entry["adrs"] = adrs
            entry["pp"] = pp
            entry["spectrum"] = {"T": T_spec, "Sa": Sa_spec}
        all_out[label] = entry
        if return_builders:
            all_out[label]["builder"] = ab

    return all_out


def pushover_rc_openseespy(
    mesh_model,
    modal_result: Optional[dict] = None,
    *,
    directions: str = "4dir",
    gravity_patterns: Optional[dict[str, float]] = None,
    lateral_load_type: str = "uniform",
    lateral_pattern_name: Optional[str] = None,
    lateral_point_nodes: Optional[list[int]] = None,
    max_disp: float = 0.30,
    num_steps: int = 50,
    tg: float = 0.25,
    alpha_max_rare: float = 0.50,
    zeta: float = 0.05,
    config: Optional[dict] = None,
    verbose: bool = False,
    rs_modal_base_shear: Optional[dict[str, list[float]]] = None,
    spectrum: Optional[ResponseSpectrum] = None,
    node_mass_overrides: Optional[dict[str, float]] = None,
    return_builders: bool = False,
    control_node_tag: Optional[int] = None,
    control_node_id: Optional[str] = None,
    with_csm: bool = True,  # False → capacity curve only (skip ADRS / performance point)
    log: Optional[PipelineLog] = None,
) -> dict:
    """Run RC pushover in one or all 4 directions (OpenSeesPy path).

    Mirrors :func:`run_pushover_4dir` but uses the reinforced-concrete
    builder defaults (``_PUSHOVER_RC_DEFAULTS``) — force-based fiber
    frame elements and optional nonlinear shell walls.  Each direction
    creates a lightweight ``AnalysisBuilder`` from the shared
    *mesh_model*.

    Args:
        mesh_model: Shared MeshModel from Preprocessor (frozen topology).
        modal_result: Dict with ``'modal'`` and ``'shapes'`` keys.
        directions: One of ``'4dir'`` (default), ``'+X'``, ``'-X'``,
            ``'+Y'``, ``'-Y'``.  ``'4dir'`` runs all four; a single label
            runs only that direction.
        gravity_patterns: Optional dict mapping pattern name → scale factor.
        lateral_load_type: One of ``'uniform'``, ``'triangular'``,
            ``'mode1'``.
        max_disp: Maximum control displacement magnitude, in the model's
            length units (``mesh_model.units["L"]``).
        num_steps: Number of push increments.
        tg: Characteristic period for GB 50011 spectrum (s).
        alpha_max_rare: Seismic influence coefficient (rare event).
        zeta: Damping ratio.
        spectrum: Optional pre-computed demand spectrum (T/Sa).  When
            ``None`` a GB 50011 rare-event spectrum is built from *tg* /
            *alpha_max_rare*.
        config: Optional RC builder config overrides merged over
            ``_PUSHOVER_RC_DEFAULTS`` — e.g. ``beam_integration``,
            ``nd_materials``, ``shell_layers``, ``rebar_Fy_override``.
            CSM-level option: ``bilinearize_method`` (default
            ``'composite'``; ``'rc'`` / ``'de_luca_10pct'`` selects the
            De Luca 10 %-secant rule for curved RC backbones) and
            ``bilinearize_config`` (dict passed to the bilinearisation
            function).
        verbose: Print progress.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or a
            ``bool``) to collect events; ``None`` derives one from
            *verbose*.
        rs_modal_base_shear: Per-direction RS base shear for mode
            validation ``{"X": [...], "Y": [...]}``.
        node_mass_overrides: Mapping of node ID (SAP string label) → mass
            scale factor.  Applied after computed seismic masses are
            assigned, allowing per-storey masonry/mass adjustments.
        return_builders: When ``True``, each per-direction output dict also
            contains a ``"builder"`` key holding the ``AnalysisBuilder``
            instance so callers can export recorded per-step results with
            ``AnalysisBuilder.export_pushover_results()``.
        control_node_tag: OpenSees node tag to use as the
            displacement-control node.  When ``None`` the node nearest the
            plan centroid of the highest significant floor level is
            selected (a naive ``max(z)`` can pick an isolated rooftop
            appendage).
        control_node_id: SAP2000 node ID (string label) for the control
            node, alternative to *control_node_tag*.

    Returns:
        ``{direction: {"results": ..., "adrs": ..., "pp": ...,
        "spectrum": {"T": ..., "Sa": ...}, ...}}`` — ``spectrum`` is the
        demand spectrum each direction's performance point was evaluated
        against, so a caller can re-plot the ADRS demand curve faithfully.
        When *return_builders* is ``True``, each value additionally
        contains ``"builder"``.
    """
    from fea_toolkit.model.csm import check_modal_pushover_mode
    from fea_toolkit.opensees.analysis_builder import AnalysisBuilder

    from ..analysis.base import _PUSHOVER_RC_DEFAULTS

    log = coerce_log(log) if log is not None else PipelineLog(verbose=verbose, collect=False)

    if gravity_patterns is None:
        gravity_patterns = {"DEAD": 1.0, "DEAD SDL": 1.0, "LL": 0.5}

    modal = (modal_result or {}).get("modal", {})
    shapes = (modal_result or {}).get("shapes", {})

    dirs = ["+X", "-X", "+Y", "-Y"]
    if directions == "4dir":
        dir_labels = dirs
    else:
        if directions not in dirs:
            raise ValueError(f"directions must be '4dir' or one of {dirs}")
        dir_labels = [directions]

    dir_cfg = {
        "+X": {"dir": "X", "disp": max_disp},
        "-X": {"dir": "X", "disp": -max_disp},
        "+Y": {"dir": "Y", "disp": max_disp},
        "-Y": {"dir": "Y", "disp": -max_disp},
    }

    # Derive gravity acceleration from the model's unit system.
    g = g_from_units(mesh_model.units)

    roof_node = _select_control_node(
        mesh_model, control_node_tag=control_node_tag, control_node_id=control_node_id
    )
    roof_tag = roof_node.node_tag

    if spectrum is None:
        spectrum = ResponseSpectrum.from_gb50011(
            alpha_max=alpha_max_rare,
            tg=tg,
            zeta=zeta,
            g=g,
            description="GB 50011 rare fallback",
        )
    T_spec = spectrum.T
    Sa_spec = spectrum.Sa

    # RC-specific builder config: framework defaults + user overrides.
    builder_cfg = dict(_PUSHOVER_RC_DEFAULTS)
    if config is not None:
        builder_cfg.update(config)

    all_out = {}
    for label in dir_labels:
        cfg = dir_cfg[label]
        log.info(
            "pushover", f"Pushover {label} (RC, element_type={builder_cfg['element_type']}) ..."
        )

        # Determine best mode for this push direction
        best_mode_idx = 0
        ratios = []
        try:
            mp = modal.get("modal_props", {})
            dir_key = "partiMassRatiosMX" if cfg["dir"] == "X" else "partiMassRatiosMY"
            ratios = mp.get(dir_key, [])
            if ratios:
                best_mode_idx = int(np.argmax(np.abs(ratios)))
        except Exception:
            pass

        ab = AnalysisBuilder(mesh_model, builder_cfg, log=log)

        try:
            results = ab.run_pushover_analysis(
                gravity_patterns=gravity_patterns,
                lateral_load_type=lateral_load_type,
                lateral_direction=cfg["dir"],
                control_node_tag=roof_tag,
                max_disp=cfg["disp"],
                num_steps=num_steps,
                mode_shapes=shapes if lateral_load_type == "mode1" else None,
                mode_index=best_mode_idx,
                lateral_pattern_name=lateral_pattern_name,
                lateral_point_nodes=lateral_point_nodes,
                print_progress=verbose,
                node_mass_overrides=node_mass_overrides,
            )
        except RuntimeError as e:
            logger.warning("Pushover %s skipped — gravity analysis failed: %s", label, e)
            continue

        # A degenerate capacity curve (e.g. gravity produced too few valid
        # steps) must skip the direction, not abort the whole 4-direction
        # run — mirrors the gravity-failure skip above.
        adrs = None
        pp = None
        if with_csm:
            try:
                adrs = ab.pushover_to_adrs(results, modal, shapes, direction=cfg["dir"])
                pp = ab.compute_performance_point(
                    results,
                    modal,
                    shapes,
                    T_spec,
                    Sa_spec,
                    direction=cfg["dir"],
                    bilinearize_method=(config or {}).get("bilinearize_method", "composite"),
                    bilinearize_config=(config or {}).get("bilinearize_config"),
                )
            except ValueError as e:
                logger.warning("Pushover %s skipped — no valid capacity spectrum: %s", label, e)
                continue

        # Validate mode selection against RS
        rs_warning = None
        if lateral_load_type == "mode1" and rs_modal_base_shear is not None:
            rs_list = rs_modal_base_shear.get(cfg["dir"])
            if rs_list:
                _, _rs_dom, rs_warning = check_modal_pushover_mode(
                    cfg["dir"],
                    ratios or [],
                    rs_list,
                )
                if rs_warning:
                    log.warning("pushover", str(rs_warning))

        entry = {
            "results": results,
            "mode_index": best_mode_idx,
            "rs_warning": rs_warning,
        }
        if with_csm:
            entry["adrs"] = adrs
            entry["pp"] = pp
            entry["spectrum"] = {"T": T_spec, "Sa": Sa_spec}
        all_out[label] = entry
        if return_builders:
            all_out[label]["builder"] = ab

    return all_out
