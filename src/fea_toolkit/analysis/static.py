"""Static (linear) analysis — auto-detected load cases.

Wraps :func:`~fea_toolkit.analysis.linear.run_linear_cases`.
"""

from typing import TYPE_CHECKING, Optional

from .base import AnalysisResult

if TYPE_CHECKING:
    from fea_toolkit.io.log import PipelineLog
    from fea_toolkit.model.mesh_model import MeshModel
    from fea_toolkit.model.sap_data import SAPModelData


def second_order_from_config(config: Optional[dict]) -> bool:
    """Whether *config* runs a second-order (geometric-nonlinear) analysis.

    ``geom_transf_type`` of ``"PDelta"`` (chord P-Δ) or ``"Corotational"``
    (large displacement) makes the analysis second-order; ``"Linear"`` (the
    builder default) does not.  Used to flag a result so consumers can apply
    the ``N·v`` second-order reconstruction to the member interior forces.
    """
    return bool((config or {}).get("geom_transf_type") in ("PDelta", "Corotational"))


def run_static_analysis(
    mesh_model: "MeshModel",
    md: "SAPModelData",
    spec_cfg: Optional[dict] = None,
    linear_cfg: Optional[dict] = None,
    name: str = "StaticAnalysis",
    config: Optional[dict] = None,
    collect_raw: bool = False,
    log: Optional["PipelineLog"] = None,
) -> AnalysisResult:
    """Run static linear analysis cases.

    Auto-detects static load cases from the SAP2000 model, or uses the
    *linear_cfg* ``cases`` parameter to specify which to run.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`.
        spec_cfg: Spectrum config passed through to ``run_linear_cases()``
            for response-spectrum-related static verification.
        linear_cfg: Linear analysis config (e.g. ``{"cases": [...]}``).
        name: Result label (default ``"StaticAnalysis"``).
        config: Optional config dict, passed through to ``run_linear_cases()``
            for the solve (and to derive the ``second_order`` metadata flag).
        collect_raw: When ``True``, also retain the raw per-case results
            (nodal displacements, local element forces, and — for a shell
            model — the per-area resultants and corner forces) under
            ``data["static_raw"]`` — the shape accepted by the unified
            writers.  ``False`` (default) keeps the existing behaviour.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or a ``bool``)
            forwarded to the linear runner.

    Returns:
        :class:`AnalysisResult` whose ``data`` holds ``df_linear``.

    Examples:
        >>> from fea_toolkit import SAP2000Parser, preprocess_model
        >>> from fea_toolkit.analysis import run_static_analysis
        >>> md = SAP2000Parser("model.s2k").parse().get_model_data()
        >>> mesh = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        >>> result = run_static_analysis(mesh, md)
        >>> result.data["df_linear"]  # case → per-node displacement table
    """
    from fea_toolkit.analysis.linear import run_linear_cases

    raw_out: Optional[dict] = {} if collect_raw else None
    df_linear = run_linear_cases(
        md,
        mesh_model,
        spec_cfg=spec_cfg,
        linear_cfg=linear_cfg,
        raw_out=raw_out,
        log=log,
        config=config,
    )
    data: dict = {
        "df_linear": df_linear,
    }
    if raw_out:
        data["static_raw"] = raw_out
    return AnalysisResult(
        name=name,
        analysis_type="StaticAnalysis",
        data=data,
        metadata={
            "spec_cfg": spec_cfg,
            "linear_cfg": linear_cfg,
            "config": config or {},
            "second_order": second_order_from_config(config),
        },
    )
