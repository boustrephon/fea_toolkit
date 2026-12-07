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

The reduction stays **scoped to the selection**: when every member using a
section is selected the shared section is reduced in place, but when only some
of a section's users are selected the verb creates a ``<name>__dam_reduced``
section variant and reassigns just the selected members — so an unselected
member sharing the section keeps its unreduced stiffness.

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
            sections are reduced (``None`` = every referenced frame section).
            When only some of a section's users are selected, a
            ``<name>__dam_reduced`` variant is created and reassigned to just
            the selected members (the shared section is left unreduced); when
            all users are selected the shared section is reduced in place.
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

    # Resolve the selection to the frame elements it names (None → every member).
    if step.selection is None:
        selected_ids = set(model.frame_elements)
    else:
        selected_ids = set(step.selection.get_frame_ids(model))

    # Section name → the frame elements assigned to it, so a section shared by
    # selected and unselected members is reduced only for the selected ones.
    section_users: dict[str, set[str]] = {}
    for eid, sec_name in model.frame_assignments.items():
        if eid in model.frame_elements:
            section_users.setdefault(sec_name, set()).add(eid)

    changed: dict[str, list[str]] = {}
    for name in sorted(section_users):
        users = section_users[name]
        selected_users = users & selected_ids
        if not selected_users:
            continue
        section = model.sections.get(name)
        if section is None:
            context.log(f"dam_reduced_stiffness: section {name!r} is not defined — skipped")
            continue
        mods = dict(section.modifiers or {})
        mods["AMod"] = mods.get("AMod", 1.0) * amod
        mods["I3Mod"] = mods.get("I3Mod", 1.0) * imod
        mods["I2Mod"] = mods.get("I2Mod", 1.0) * imod
        if selected_users == users:
            # Every member using this section is selected — reduce the shared
            # section in place (no other member is affected).
            model.sections[name] = replace(section, modifiers=mods)
            changed[name] = ["AMod", "I2Mod", "I3Mod"]
        else:
            # Only some members are selected — reduce a *variant* section and
            # reassign just the selected members, leaving the shared section
            # (and its unselected members) untouched.
            variant_name = f"{name}__dam_reduced"
            while variant_name in model.sections:
                variant_name += "_"
            model.sections[variant_name] = replace(section, name=variant_name, modifiers=mods)
            for eid in sorted(selected_users):
                model.frame_assignments[eid] = variant_name
            changed[variant_name] = ["AMod", "I2Mod", "I3Mod"]

    context.model_data = model
    context.log(
        f"dam_reduced_stiffness: AMod ×{amod:.4g}, I2Mod/I3Mod ×{imod:.4g} on "
        f"{len(changed)} frame section(s) (gross A/I33/I22 preserved)"
    )
    for name, touched in sorted(changed.items()):
        context.log(f"    {name}: {', '.join(touched)}")
    return [StepResult(kind=MODEL, label="DAM stiffness reduced", payload=model)]
