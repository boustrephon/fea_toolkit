"""Modal analysis — eigenvalue solution.

Wraps :func:`~fea_toolkit.opensees.analysis_builder.run_modal`.
"""

from typing import TYPE_CHECKING, Optional

from .base import AnalysisResult

if TYPE_CHECKING:
    from fea_toolkit.io.log import PipelineLog
    from fea_toolkit.model.mesh_model import MeshModel


def run_modal_analysis(
    mesh_model: "MeshModel",
    n_modes: int = 12,
    name: str = "ModalAnalysis",
    config: Optional[dict] = None,
    log: Optional["PipelineLog"] = None,
    backend: str = "opensees",
) -> AnalysisResult:
    """Run an eigenvalue (modal) analysis.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        n_modes: Number of modes to extract (default 12).
        name: Result label (default ``"ModalAnalysis"``).
        config: Optional builder config dict, forwarded to the modal builder
            and recorded in the result metadata.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog` (or a ``bool``)
            forwarded to the modal builder.
        backend: Which solver to use — ``"opensees"`` (default) or ``"pynite"``.
            The ``"pynite"`` backend runs
            :func:`~fea_toolkit.pynite.runner.run_modal_pynite` (lumped frame
            self-mass, derived from the authored area × MMod), so it needs no
            OpenSees — see ``docs/pynite_backend.md``.

    Returns:
        :class:`AnalysisResult` whose ``data`` holds ``{"modal": …, "shapes":
        …}``.  The OpenSees backend fills the ``modal`` dict with ``periods``,
        ``frequencies``, ``eigenvalues``, mode shapes, mass-participation
        (``modal_props``) and the ``nodal_masses`` map; the PyNite backend
        (:func:`~fea_toolkit.pynite.runner.run_modal_pynite`) fills ``periods``,
        ``frequencies``, ``eigenvalues``, ``num_modes`` and ``shapes`` only — it
        does **not** provide participation factors (``modal_props``) or the
        ``nodal_masses`` map, so a consumer that needs them (response-spectrum
        participation reporting, or a pushover whose ADRS conversion reads the
        nodal mass map) must run the OpenSees backend or recompute them, rather
        than assuming they are present.

    Examples:
        >>> from fea_toolkit import SAP2000Parser, preprocess_model
        >>> from fea_toolkit.analysis import run_modal_analysis
        >>> md = SAP2000Parser("model.s2k").parse().get_model_data()
        >>> mesh = preprocess_model(md, {"element_type": "elasticBeamColumn"})
        >>> result = run_modal_analysis(mesh, n_modes=12)
        >>> result.data["modal"]["periods"][:3]  # first three natural periods

        Without OpenSees — the PyNite backend needs no OpenSees install:

        >>> result = run_modal_analysis(mesh, n_modes=12, backend="pynite")
    """
    if backend == "opensees":
        from ..opensees.analysis_builder import run_modal

        result = run_modal(mesh_model, n_modes=n_modes, config=config, log=log)
        metadata = {"n_modes": n_modes, "config": config or {}, "backend": "opensees"}
    elif backend == "pynite":
        from ..pynite.runner import run_modal_pynite

        pn = run_modal_pynite(mesh_model, num_modes=n_modes, config=config, log=log)
        result = {"modal": pn, "shapes": pn.get("shapes", {})}
        metadata = {"n_modes": n_modes, "config": config or {}, "backend": "pynite"}
    else:
        raise ValueError(f"backend must be 'opensees' or 'pynite' (got {backend!r})")
    return AnalysisResult(
        name=name,
        analysis_type="ModalAnalysis",
        data=result,
        metadata=metadata,
    )
