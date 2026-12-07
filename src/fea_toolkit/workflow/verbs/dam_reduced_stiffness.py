"""The ``dam_reduced_stiffness`` verb — AISC 360-16 §C2.3 reduced stiffness.

The Direct Analysis Method (DAM) requires the analysis stiffnesses to be reduced
for residual stress and out-of-straightness **before** the second-order analysis:

* axial — ``EA* = 0.8·EA`` (the §C2.3(a) base factor, on the area), and
* flexural — ``EI* = 0.8·τ_b·EI`` (the §C2.3(b) additional factor, on the inertias).

The two reductions **differ**, so they cannot be expressed by scaling one shared
material ``E``: this verb applies them as separate **stiffness modifiers** —
``AMod → 0.8·AMod`` and ``I2Mod/I3Mod → 0.8·τ_b·I2Mod/I3Mod`` — using
:func:`fea_toolkit.capacity.aisc360.reduced_axial_stiffness` /
:func:`fea_toolkit.capacity.aisc360.reduced_flexural_stiffness`, so the AISC
factors live in exactly one place.  The gross section properties (``A``,
``I33``, ``I22``) are **preserved** — only the ``modifiers`` the builder folds
into the analysis stiffness change, so gravity self-weight (area-derived) and
member-capacity calculations keep using the gross section.  ``τ_b`` is
§C2.3(b)'s flexural factor (``1.0`` when ``α·Pr/Pns ≤ 0.5``); it depends on the
factored axial demand, so a rigorous run supplies the value after a first pass.

The verb is **opt-in and AISC-specific**: a recipe that does not include this
step is untouched, so Eurocode 3 / GB 50017 / HK (effective-length and
buckling-curve methods) and AISC ELM runs are unaffected.  It targets **frame**
sections only (the members that contribute to stability); shell sections are not
reduced, because the DAM is a steel-frame provision.

Like :mod:`fea_toolkit.workflow.verbs.scale_sections`, the parsed model is
**copied before it is edited** (``_copy_for_preprocessing`` + ``dataclasses.replace``),
so a recipe never mutates the caller's model, and the Preprocessor import is
kept inside the function so importing this module does not load OpenSees.
"""

from dataclasses import replace
from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = ["DAM_REDUCED_STIFFNESS_PARAMS", "run_dam_reduced_stiffness"]

DAM_REDUCED_STIFFNESS_PARAMS: dict[str, ParamSpec] = {
    "tau_b": ParamSpec(
        default=1.0,
        type=float,
        help=(
            "AISC 360-16 §C2.3(b) flexural-stiffness reduction factor τ_b.  The "
            "area is scaled by the base 0.8 and the inertias by 0.8·τ_b, so τ_b "
            "= 1.0 (the default) when α·Pr/Pns ≤ 0.5."
        ),
    ),
}


def _selected_frame_sections(model: Any, selection: Any) -> list[str]:
    """The frame section names the selection's frame elements are assigned to.

    Args:
        model: The ``SAPModelData`` to resolve against.
        selection: The step's selection, or ``None`` for every referenced frame
            section.

    Returns:
        Sorted frame section names (shell sections are never included).
    """
    if selection is None:
        return sorted({name for name in model.frame_assignments.values() if name})
    names = set()
    for eid in selection.get_frame_ids(model):
        section = model.frame_assignments.get(eid)
        if section:
            names.add(section)
    return sorted(names)


def run_dam_reduced_stiffness(context: StepContext, step: Step) -> list[StepResult]:
    """Apply the AISC 360-16 §C2.3 reduced stiffness to the matched frame sections.

    Stores the reduction as the section's stiffness **modifiers** — ``AMod →
    0.8·AMod`` and ``I2Mod/I3Mod → 0.8·τ_b·I2Mod/I3Mod`` — rather than replacing
    the gross ``A`` / ``I33`` / ``I22``, so gravity self-weight and member
    capacity keep the gross section while the analysis stiffness is reduced.

    Args:
        context: The run's working state.  Its ``model_data`` is replaced with a
            reduced copy; the caller's own model is left untouched.
        step: The step to run.  ``selection`` picks the frame elements whose
            sections are reduced (``None`` = every referenced frame section);
            ``params`` is ``tau_b``.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result whose payload is the
        reduced ``SAPModelData``.

    Raises:
        ValueError: If a parameter is not declared by this verb.
    """
    params: dict[str, Any] = validate_params(
        "dam_reduced_stiffness", DAM_REDUCED_STIFFNESS_PARAMS, step.params
    )
    tau_b = params["tau_b"]

    from ...capacity.aisc360 import reduced_axial_stiffness, reduced_flexural_stiffness
    from ...opensees.preprocessor import _copy_for_preprocessing

    model = _copy_for_preprocessing(context.model_data)
    amod = reduced_axial_stiffness(1.0)  # the §C2.3(a) base factor (0.8)
    imod = reduced_flexural_stiffness(1.0, tau_b)  # the §C2.3(b) factor (0.8·τ_b)
    changed: dict[str, list[str]] = {}
    for name in _selected_frame_sections(model, step.selection):
        section = model.sections.get(name)
        if section is None:
            context.log(f"dam_reduced_stiffness: section {name!r} is not defined — skipped")
            continue
        mods = dict(section.modifiers or {})
        mods["AMod"] = mods.get("AMod", 1.0) * amod
        mods["I3Mod"] = mods.get("I3Mod", 1.0) * imod
        mods["I2Mod"] = mods.get("I2Mod", 1.0) * imod
        model.sections[name] = replace(section, modifiers=mods)
        changed[name] = ["AMod", "I2Mod", "I3Mod"]

    context.model_data = model
    context.log(
        f"dam_reduced_stiffness: AMod ×{amod:.4g}, I2Mod/I3Mod ×{imod:.4g} on "
        f"{len(changed)} frame section(s) (gross A/I33/I22 preserved)"
    )
    for name, touched in sorted(changed.items()):
        context.log(f"    {name}: {', '.join(touched)}")
    return [StepResult(kind=MODEL, label="DAM stiffness reduced", payload=model)]
