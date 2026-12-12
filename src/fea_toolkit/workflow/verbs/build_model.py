"""The ``build_model`` verb — build a benchmark example model in memory.

Delegates to the benchmark builders (``fema355c.build_fema355c`` /
``generic_frame.build_model`` + ``enrich_imk`` / ``sac.load_model``), which
already return a :class:`~fea_toolkit.model.sap_data.SAPModelData`.  The built
model *replaces* the working document, so a following ``mesh`` / analysis step
solves the example, not whatever model the recipe started from.  The heavy
builder imports stay inside the function, so importing the manifest never loads
OpenSees (see :mod:`fea_toolkit.workflow.registry`).
"""

from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = ["BUILDER_TITLES", "BUILD_MODEL_PARAMS", "run_build_model"]

#: Human-readable titles for the GUI's example chooser.  Co-located with the
#: builder names so a name and its title cannot drift apart (one owner per
#: fact, §7.4); :data:`_BUILDERS` derives from these keys.
BUILDER_TITLES: dict[str, str] = {
    "fema355c": "FEMA 355C / SAC Phase 2 steel frame",
    "sac": "SAC steel moment frame",
    "generic_frame": "IK-2005 generic frame",
    "e_defense_lrb": "E-Defense 5-storey base-isolated frame (LRB-CLB)",
    "e_defense_tpb": "E-Defense 5-storey base-isolated frame (TPB)",
    "melo_joint": "Melo full-scale RC joint (C-noSLT)",
    "melo_slab_joint": "Melo full-scale RC joint + slab (C1/C-EC8)",
    "kim_lafave_song_joint": "Kim–LaFave–Song joint shear strength (Joint3D)",
    "lowes_altoontash": "Lowes–Altoontash beam-column joint (PR1)",
}
#: The builder names ``build_model`` delegates to.
_BUILDERS = tuple(BUILDER_TITLES)
#: FEMA 355C schedule axes — the retired picker dialog's combos, folded into the
#: step parameters so the GUI renders them as dropdowns.
_FEMA_REGIONS = ("LA", "SE", "BO")
_FEMA_STORIES = (3, 9, 20)
_FEMA_DESIGNS = ("pre", "post", "rbs", "r1", "r2", "r3")
#: SAC hinge backbones ``sac.load_model`` accepts.
_SAC_BACKBONES = (
    "bilinear",
    "trilinear",
    "trilinear_steel02",
    "trilinear_clough",
    "imk",
    "imk_peak",
)

BUILD_MODEL_PARAMS: dict[str, ParamSpec] = {
    "builder": ParamSpec(
        default="fema355c",
        type=str,
        choices=_BUILDERS,
        help=(
            "Which builder: 'fema355c', 'sac', 'generic_frame', 'e_defense_lrb', "
            "'e_defense_tpb', 'melo_joint', 'melo_slab_joint', "
            "'kim_lafave_song_joint' or 'lowes_altoontash'."
        ),
    ),
    # FEMA 355C / SAC Phase 2
    "region": ParamSpec(
        default="LA",
        type=str,
        choices=_FEMA_REGIONS,
        help="FEMA 355C region: 'LA', 'SE' or 'BO'.",
    ),
    "n_stories": ParamSpec(
        default=3,
        type=int,
        choices=_FEMA_STORIES,
        help="FEMA 355C storey count: 3, 9 or 20.",
    ),
    "design": ParamSpec(
        default="pre",
        type=str,
        choices=_FEMA_DESIGNS,
        help="FEMA 355C design: 'pre', 'post', 'rbs', or LA9 'r1'/'r2'/'r3'.",
    ),
    "direction": ParamSpec(
        default="3d",
        type=str,
        choices=("3d", "2d"),
        help="FEMA 355C direction: '3d' or '2d'.",
    ),
    "restrain_ground_laterally": ParamSpec(
        default=True,
        type=bool,
        help="FEMA 355C: laterally restrain the ground level of basement buildings.",
    ),
    # IK-2005 generic frame
    "code": ParamSpec(default="", type=str, help="Generic-frame code, e.g. '0909'."),
    # SAC
    "building": ParamSpec(
        default=3,
        type=int,
        choices=_FEMA_STORIES,
        help="SAC building: 3, 9 or 20.",
    ),
    "backbone": ParamSpec(
        default="bilinear",
        type=str,
        choices=_SAC_BACKBONES,
        help="SAC hinge backbone.",
    ),
    "nonlinear": ParamSpec(default=True, type=bool, help="SAC: enrich for nonlinear use."),
}


def run_build_model(context: StepContext, step: Step) -> list[StepResult]:
    """Build a benchmark example model as the working document.

    The built model replaces ``context.model_data``; the prepared topology,
    solved cases and named selections are cleared and the prior document's
    source path is detached, so a later step cannot read a stale payload or
    path left over from the model the recipe started from.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            built model.
        step: The step to run.  ``params`` carry ``builder`` plus the
            builder-specific parameters.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result carrying the built
        :class:`~fea_toolkit.model.sap_data.SAPModelData`.

    Raises:
        ValueError: If ``builder`` is unknown, or a required builder parameter
            (``code`` for ``generic_frame``) is missing.
    """
    params: dict[str, Any] = validate_params("build_model", BUILD_MODEL_PARAMS, step.params)
    builder = params["builder"]

    if builder == "fema355c":
        from ...benchmarks.fema355c import build_fema355c

        model = build_fema355c(
            params["region"],
            params["n_stories"],
            params["design"],
            params["direction"],
            params["restrain_ground_laterally"],
        )
    elif builder == "generic_frame":
        if not params["code"]:
            raise ValueError("build_model: 'code' is required for builder 'generic_frame'")
        from ...benchmarks.generic_frame import build_model as _build_generic
        from ...benchmarks.generic_frame import enrich_imk

        model = enrich_imk(_build_generic(params["code"]), params["code"])
    elif builder == "sac":
        from ...benchmarks.sac import load_model

        model = load_model(
            params["nonlinear"],
            building=params["building"],
            backbone=params["backbone"],
        )
    elif builder == "e_defense_lrb":
        from ...benchmarks.e_defense import build_model as _build_e_defense

        model = _build_e_defense(isolated=True)
    elif builder == "e_defense_tpb":
        from ...benchmarks.e_defense import build_model as _build_e_defense

        model = _build_e_defense(isolated=True, config="tpb")
    elif builder == "melo_joint":
        from ...benchmarks.melo_joint import build_model as _build_melo

        model = _build_melo()
    elif builder == "melo_slab_joint":
        from ...benchmarks.melo_slab_joint import build_model as _build_melo_slab

        model = _build_melo_slab()
    elif builder == "kim_lafave_song_joint":
        from ...benchmarks.kim_lafave_song_joint import build_model as _build_kls

        model = _build_kls()
    elif builder == "lowes_altoontash":
        from ...benchmarks.lowes_altoontash_cruciform import build_model as _build_pr1

        model = _build_pr1()
    else:
        raise ValueError(
            f"build_model: unknown builder {builder!r} "
            "(expected 'fema355c', 'sac', 'generic_frame', 'e_defense_lrb', "
            "'e_defense_tpb', 'melo_joint', 'melo_slab_joint', "
            "'kim_lafave_song_joint' or 'lowes_altoontash')"
        )

    context.model_data = model
    context.model = None
    context.case_results.clear()
    context.results.clear()
    # The built model replaces the working document, so detach the prior
    # document's source path and clear its named selections — mirroring ``open``
    # / ``close`` — before a later ``select`` / ``save`` step can read a stale
    # selection or path that belonged to the document being replaced.
    context.named_selections.clear()
    context.document_path = ""
    context.document_dirty = False
    context.log(f"build_model: built {builder} ({context.model_data})")
    return [StepResult(kind=MODEL, label="Built model", payload=model)]
