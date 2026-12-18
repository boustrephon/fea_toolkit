"""The verb manifest — every verb the workflow layer offers, as pure data.

This module is the **single manifest** of what a recipe can do.  A caller that
wants to know the vocabulary — the GUI's recipe panel building its "add step"
menu and parameter forms, a validator, the CLI's help listing — imports this and
nothing else.  Because every implementation keeps its heavy imports inside the
function (see :mod:`fea_toolkit.workflow.verbs`), reading the manifest does not
load OpenSees, so a form can be rendered before a model is even open.

The registration order below is the order the verbs make sense in —
prepare properties, prepare topology, solve, reduce, emit — and is the order a
menu should offer them.
"""

from typing import Any

from .steps import (
    CASES,
    FIGURE,
    GEOMETRY,
    IDA,
    MODAL,
    MODEL,
    NLD,
    PERFORMANCE_POINT,
    PUSHOVER,
    RS,
    SESSION,
    TABLE,
    StepSpec,
)
from .verbs import (
    ADD_AREAS_PARAMS,
    ADD_FRAMES_PARAMS,
    ADD_LOADS_PARAMS,
    ADD_NODES_PARAMS,
    ASSIGN_SECTION_PARAMS,
    BRACE_BUCKLING_PARAMS,
    BUILD_MODEL_PARAMS,
    CHART_PARAMS,
    CLOSE_PARAMS,
    COMBINE_PARAMS,
    CONNECTIVITY_PARAMS,
    CYCLIC_PUSH_PARAMS,
    DAM_REDUCED_STIFFNESS_PARAMS,
    DIAGNOSE_PARAMS,
    FIX_SHELL_ONLY_BASE_PARAMS,
    HINGE_LENGTH_PARAMS,
    HYSTERETIC_CHECK_PARAMS,
    IDA_PARAMS,
    IMPORT_TABLES_PARAMS,
    ISOLATE_BASE_PARAMS,
    LOAD_VERIFICATION_PARAMS,
    MEMBER_DESIGN_CHECK_PARAMS,
    MEMBER_SHEAR_CAPACITY_PARAMS,
    MESH_CHECKS_PARAMS,
    MESH_CONNECTIVITY_PARAMS,
    MESH_PARAMS,
    MODAL_PARAMS,
    NEW_MODEL_PARAMS,
    NLD_PARAMS,
    NOTIONAL_LOADS_PARAMS,
    OPEN_PARAMS,
    OPEN_RESULTS_PARAMS,
    PERFORMANCE_POINT_PARAMS,
    PUSHOVER_PARAMS,
    REMOVE_FRAMES_PARAMS,
    REPORT_PARAMS,
    RS_PARAMS,
    RUN_STATIC_PARAMS,
    SAVE_MODEL_PARAMS,
    SAVE_PARAMS,
    SAVE_RESULTS_PARAMS,
    SCALE_SECTIONS_PARAMS,
    SELECT_PARAMS,
    SELF_WEIGHT_PARAMS,
    SET_ELEMENT_FORMULATION_PARAMS,
    SET_HINGE_MODEL_PARAMS,
    SET_JOINT_MODEL_PARAMS,
    SET_MATERIAL_MODEL_PARAMS,
    WALL_SHEAR_CHECK_PARAMS,
    run_add_areas,
    run_add_frames,
    run_add_loads,
    run_add_nodes,
    run_assign_section,
    run_build_model,
    run_chart,
    run_check_brace_buckling,
    run_check_connectivity,
    run_check_hysteretic_backbone,
    run_check_mesh_connectivity,
    run_check_self_weight,
    run_close,
    run_combine,
    run_cyclic_push,
    run_dam_reduced_stiffness,
    run_diagnose,
    run_fix_shell_only_base,
    run_hinge_length,
    run_ida,
    run_import_tables,
    run_isolate_base,
    run_load_verification,
    run_member_design_check,
    run_member_shear_capacity,
    run_mesh,
    run_mesh_checks,
    run_modal,
    run_new_model,
    run_nonlinear_dynamic,
    run_notional_loads,
    run_open,
    run_open_results,
    run_performance_point,
    run_pushover,
    run_remove_frames,
    run_report,
    run_response_spectrum,
    run_save,
    run_save_model,
    run_save_results,
    run_scale_sections,
    run_select,
    run_set_element_formulation,
    run_set_hinge_model,
    run_set_joint_model,
    run_set_material_model,
    run_static,
    run_wall_shear_check,
)

__all__ = ["ANALYSIS_CHAIN", "STEP_SPECS", "analysis_chain_rows", "list_verbs"]

#: The modal-dependent analysis verbs in dependency order — the chain the
#: Analysis wizard offers.  ``run_static`` is deliberately not listed: it is a
#: linear solve with no precursor beyond the geometry, and already has a
#: first-class menu entry of its own.
ANALYSIS_CHAIN = ("modal", "response_spectrum", "pushover", "nonlinear_dynamic", "ida")

#: Every verb, keyed by name.  Each entry pairs an implementation with the
#: parameters that implementation is allowed to read — a verb's parameter
#: surface is exactly what is declared here, so a recipe cannot reach an
#: undocumented option.
STEP_SPECS: dict[str, StepSpec] = {
    "open": StepSpec(
        verb="open",
        run=run_open,
        params=OPEN_PARAMS,
        kind=SESSION,
        needs=(),
        resets_document=True,
        help="Load a model file into the working document.",
        docs=("parser_coverage.md", "safe_import.md", "tcl_import.md"),
    ),
    "open_results": StepSpec(
        verb="open_results",
        run=run_open_results,
        params=OPEN_RESULTS_PARAMS,
        kind=CASES,
        needs=(),
        help="Load a results archive's cases (needs no model).",
        docs=("results_schema.md",),
    ),
    "save": StepSpec(
        verb="save",
        run=run_save,
        params=SAVE_PARAMS,
        kind=SESSION,
        needs=(),
        help="Write the working document to a (versioned) file.",
        docs=("json_serialization.md",),
    ),
    "close": StepSpec(
        verb="close",
        run=run_close,
        params=CLOSE_PARAMS,
        kind=SESSION,
        needs=(),
        resets_document=True,
        help="Close the working document (optionally saving it).",
    ),
    "select": StepSpec(
        verb="select",
        run=run_select,
        params=SELECT_PARAMS,
        kind=TABLE,
        needs=(),
        help="Make (or replace) a named selection.",
        docs=("workflow_authoring.md",),
    ),
    "check_connectivity": StepSpec(
        verb="check_connectivity",
        run=run_check_connectivity,
        params=CONNECTIVITY_PARAMS,
        kind=TABLE,
        help="Check for orphan nodes, duplicated coordinates and zero-area sections.",
        docs=("model_review.md",),
    ),
    "check_self_weight": StepSpec(
        verb="check_self_weight",
        run=run_check_self_weight,
        params=SELF_WEIGHT_PARAMS,
        kind=TABLE,
        help="Compare the model's self-weight against the weight its geometry implies.",
        docs=("model_review.md",),
    ),
    "check_brace_buckling": StepSpec(
        verb="check_brace_buckling",
        run=run_check_brace_buckling,
        params=BRACE_BUCKLING_PARAMS,
        kind=TABLE,
        help="Check the selected braces against Euler buckling.",
        docs=("model_review.md",),
    ),
    "mesh_checks": StepSpec(
        verb="mesh_checks",
        run=run_mesh_checks,
        params=MESH_CHECKS_PARAMS,
        kind=TABLE,
        needs=("geometry",),
        help="Report mesh quality — aspect ratios, flatness and skew.",
    ),
    "check_mesh_connectivity": StepSpec(
        verb="check_mesh_connectivity",
        run=run_check_mesh_connectivity,
        params=MESH_CONNECTIVITY_PARAMS,
        kind=TABLE,
        needs=("geometry",),
        help=(
            "Check the meshed topology for null DOFs (free degrees of freedom), "
            "floating structures and orphaned nodes."
        ),
        docs=("model_review.md",),
    ),
    "diagnose": StepSpec(
        verb="diagnose",
        run=run_diagnose,
        params=DIAGNOSE_PARAMS,
        kind=TABLE,
        needs=("geometry",),
        help=(
            "Assess why a static solve would fail or be ill-conditioned — "
            "null DOFs, floating components, mechanisms, stiffness contrast, "
            "thin shells, link representation and solver configuration."
        ),
        docs=("diagnostics.md", "model_review.md"),
    ),
    "hinge_length": StepSpec(
        verb="hinge_length",
        run=run_hinge_length,
        params=HINGE_LENGTH_PARAMS,
        kind=TABLE,
        help="Plastic hinge length per ASCE 41-17 §10.8 for the selected members.",
        docs=("capacity.md",),
    ),
    "member_design_check": StepSpec(
        verb="member_design_check",
        run=run_member_design_check,
        params=MEMBER_DESIGN_CHECK_PARAMS,
        kind=TABLE,
        help=(
            "AISC 360-16 §H1 interaction DCR (K = 1) per member — read a solved "
            "case's element forces (``case``) or feed explicit second-order (or "
            "B1/B2-amplified) demand dicts; optionally combine collinear elements "
            "into one member (``member_groups``)."
        ),
        docs=("dam_steel_frames.md", "capacity.md"),
    ),
    "member_shear_capacity": StepSpec(
        verb="member_shear_capacity",
        run=run_member_shear_capacity,
        params=MEMBER_SHEAR_CAPACITY_PARAMS,
        kind=TABLE,
        help="Nominal RC shear capacity (simplified MCFT) for the selected frame sections.",
        docs=("shear_failure_modelling.md", "capacity.md"),
    ),
    "wall_shear_check": StepSpec(
        verb="wall_shear_check",
        run=run_wall_shear_check,
        params=WALL_SHEAR_CHECK_PARAMS,
        kind=TABLE,
        help="In-plane shear / normal stress check (GB 50010) for the selected walls.",
        docs=("capacity.md",),
    ),
    "check_hysteretic_backbone": StepSpec(
        verb="check_hysteretic_backbone",
        run=run_check_hysteretic_backbone,
        params=HYSTERETIC_CHECK_PARAMS,
        kind=TABLE,
        help=(
            "Re-run the cyclic check on the Hysteretic-backbone links (no pinching / "
            "strength degradation)."
        ),
        docs=("nonlinear_link_plan.md",),
    ),
    "new_model": StepSpec(
        verb="new_model",
        run=run_new_model,
        params=NEW_MODEL_PARAMS,
        kind=SESSION,
        resets_document=True,
        help="Start a new, empty model as the working document.",
        docs=("model_authoring.md",),
    ),
    "import_tables": StepSpec(
        verb="import_tables",
        run=run_import_tables,
        params=IMPORT_TABLES_PARAMS,
        kind=SESSION,
        resets_document=True,
        help="Load a model from a table bundle (JSON) or CSV directory.",
        docs=("model_authoring.md",),
    ),
    "build_model": StepSpec(
        verb="build_model",
        run=run_build_model,
        params=BUILD_MODEL_PARAMS,
        kind=SESSION,
        resets_document=True,
        help="Build a benchmark example model (FEMA 355C / SAC / generic frame).",
        docs=("benchmark_register.md", "fema355c_schedules.md"),
    ),
    "add_nodes": StepSpec(
        verb="add_nodes",
        run=run_add_nodes,
        params=ADD_NODES_PARAMS,
        kind=MODEL,
        help="Add nodes to the model.",
        docs=("model_authoring.md",),
    ),
    "add_frames": StepSpec(
        verb="add_frames",
        run=run_add_frames,
        params=ADD_FRAMES_PARAMS,
        kind=MODEL,
        help="Add frame elements (optionally assigning a section).",
        docs=("model_authoring.md",),
    ),
    "add_areas": StepSpec(
        verb="add_areas",
        run=run_add_areas,
        params=ADD_AREAS_PARAMS,
        kind=MODEL,
        help="Add area (shell) elements.",
        docs=("model_authoring.md",),
    ),
    "assign_section": StepSpec(
        verb="assign_section",
        run=run_assign_section,
        params=ASSIGN_SECTION_PARAMS,
        kind=MODEL,
        help="Assign a section to the selected frames/areas.",
        docs=("model_authoring.md",),
    ),
    "add_loads": StepSpec(
        verb="add_loads",
        run=run_add_loads,
        params=ADD_LOADS_PARAMS,
        kind=MODEL,
        help="Add distributed and joint loads.",
        docs=("model_authoring.md",),
    ),
    "remove_frames": StepSpec(
        verb="remove_frames",
        run=run_remove_frames,
        params=REMOVE_FRAMES_PARAMS,
        kind=MODEL,
        help="Remove the selected frame elements and their loads.",
        docs=("model_authoring.md",),
    ),
    "scale_sections": StepSpec(
        verb="scale_sections",
        run=run_scale_sections,
        params=SCALE_SECTIONS_PARAMS,
        kind=MODEL,
        help=(
            "Reduce a selection's section stiffness in place — the masonry "
            "'soften the wall' option, keeping its elements, loads and mass."
        ),
        docs=("stiffness_factors.md",),
    ),
    "dam_reduced_stiffness": StepSpec(
        verb="dam_reduced_stiffness",
        run=run_dam_reduced_stiffness,
        params=DAM_REDUCED_STIFFNESS_PARAMS,
        kind=MODEL,
        help=(
            "Apply the AISC 360-16 §C2.3 reduced stiffness (A×0.8, I×0.8·τ_b) "
            "to the selected frame sections — the Direct Analysis Method step."
        ),
        docs=("dam_steel_frames.md",),
    ),
    "notional_loads": StepSpec(
        verb="notional_loads",
        run=run_notional_loads,
        params=NOTIONAL_LOADS_PARAMS,
        kind=MODEL,
        help=(
            "Emit AISC 360-16 §C2.2b notional loads (Nᵢ = 0.002·α·Yᵢ) laterally "
            "at each storey — the Direct Analysis Method's out-of-plumbness step."
        ),
        docs=("dam_steel_frames.md",),
    ),
    "fix_shell_only_base": StepSpec(
        verb="fix_shell_only_base",
        run=run_fix_shell_only_base,
        params=FIX_SHELL_ONLY_BASE_PARAMS,
        kind=MODEL,
        help=(
            "Upgrade the model's shell-only base nodes to full fixity before "
            "meshing (pinned → fixed rotations)."
        ),
        docs=("shell_support.md",),
    ),
    "isolate_base": StepSpec(
        verb="isolate_base",
        run=run_isolate_base,
        params=ISOLATE_BASE_PARAMS,
        kind=MODEL,
        help=(
            "Replace the model's fully-restrained base supports with grounded "
            "isolator links before meshing."
        ),
        docs=("nonlinear_link_plan.md",),
    ),
    "set_element_formulation": StepSpec(
        verb="set_element_formulation",
        run=run_set_element_formulation,
        params=SET_ELEMENT_FORMULATION_PARAMS,
        kind=MODEL,
        help="Scope a frame element formulation (type, integration) to a Selection.",
        docs=("rc_joint_model.md", "element_properties_config.md"),
    ),
    "set_material_model": StepSpec(
        verb="set_material_model",
        run=run_set_material_model,
        params=SET_MATERIAL_MODEL_PARAMS,
        kind=MODEL,
        help="Scope a member material strategy to a Selection.",
        docs=("rc_joint_model.md", "element_properties_config.md"),
    ),
    "set_hinge_model": StepSpec(
        verb="set_hinge_model",
        run=run_set_hinge_model,
        params=SET_HINGE_MODEL_PARAMS,
        kind=MODEL,
        help="Scope lumped-hinge parameters to a Selection.",
        docs=("rc_joint_model.md", "element_properties_config.md"),
    ),
    "set_joint_model": StepSpec(
        verb="set_joint_model",
        run=run_set_joint_model,
        params=SET_JOINT_MODEL_PARAMS,
        kind=MODEL,
        help="Scope a beam-column joint tier (rigid / Lowes–Altoontash) to a Selection.",
        docs=("rc_joint_model.md", "lowes_altoontash_benchmark.md"),
    ),
    "mesh": StepSpec(
        verb="mesh",
        run=run_mesh,
        params=MESH_PARAMS,
        kind=GEOMETRY,
        help="Split frames, mesh areas into shells, and hold a selection back as loads-only.",
        docs=(
            "element_splitting.md",
            "shell_support.md",
            "member_offsets.md",
            "member_releases.md",
        ),
    ),
    "save_model": StepSpec(
        verb="save_model",
        run=run_save_model,
        params=SAVE_MODEL_PARAMS,
        kind=TABLE,
        needs=("geometry",),
        help="Write the prepared model to a JSON, NPZ or HDF5 file.",
        docs=("results_schema.md", "json_serialization.md"),
    ),
    "run_static": StepSpec(
        verb="run_static",
        run=run_static,
        params=RUN_STATIC_PARAMS,
        kind=CASES,
        needs=("geometry",),
        help="Solve the model's static load cases.",
        docs=("analysis.md",),
    ),
    "load_verification": StepSpec(
        verb="load_verification",
        run=run_load_verification,
        params=LOAD_VERIFICATION_PARAMS,
        kind=TABLE,
        needs=("geometry",),
        help="Load/reaction summary — applied loads vs summed reactions per static case, plus RS base shear/moment.",
        docs=("load_cases_and_combinations.md", "model_review.md"),
    ),
    "modal": StepSpec(
        verb="modal",
        run=run_modal,
        params=MODAL_PARAMS,
        kind=MODAL,
        needs=("geometry",),
        help="Solve the eigenvalue (modal) problem against the prepared topology.",
        docs=("modal_analysis.md", "shear_building_benchmark.md"),
    ),
    "response_spectrum": StepSpec(
        verb="response_spectrum",
        run=run_response_spectrum,
        params=RS_PARAMS,
        kind=RS,
        needs=("geometry", "modal"),
        help="CQC response-spectrum combination for one spectrum direction.",
        docs=("modal_analysis.md", "shear_building_benchmark.md"),
    ),
    "pushover": StepSpec(
        verb="pushover",
        run=run_pushover,
        params=PUSHOVER_PARAMS,
        kind=PUSHOVER,
        needs=("geometry",),
        help="Nonlinear static (pushover) capacity analysis (no CSM — use 'performance_point').",
        docs=("pushover_analysis.md", "vecchio_emara_benchmark.md", "duong_benchmark.md"),
        citations=("10.14359/1283",),
    ),
    "cyclic_push": StepSpec(
        verb="cyclic_push",
        run=run_cyclic_push,
        params=CYCLIC_PUSH_PARAMS,
        kind=PUSHOVER,
        needs=("geometry",),
        help="Static cyclic (reversing) displacement analysis — the RC-joint hysteresis.",
        docs=("analysis_framework.md", "melo_slab_joint_benchmark.md"),
    ),
    "performance_point": StepSpec(
        verb="performance_point",
        run=run_performance_point,
        params=PERFORMANCE_POINT_PARAMS,
        kind=PERFORMANCE_POINT,
        needs=("geometry", "pushover", "modal"),
        help="CSM/ADRS performance point from a pushover capacity curve.",
        docs=("pushover_analysis.md", "analysis_framework.md"),
    ),
    "nonlinear_dynamic": StepSpec(
        verb="nonlinear_dynamic",
        run=run_nonlinear_dynamic,
        params=NLD_PARAMS,
        kind=NLD,
        needs=("geometry", "modal"),
        help="Nonlinear dynamic (time-history) analysis of a ground-motion record.",
        docs=("nonlinear_dynamic_analysis.md", "sac_nonlinear_benchmark.md"),
    ),
    "ida": StepSpec(
        verb="ida",
        run=run_ida,
        params=IDA_PARAMS,
        kind=IDA,
        needs=("geometry", "modal"),
        help="Incremental dynamic analysis — collapse intensity over a record ladder.",
        docs=(
            "sac_imk_collapse_benchmark.md",
            "ik2005_generic_frame_benchmark.md",
            "imk_deterioration_model.md",
        ),
        citations=("10.1002/eqe.495", "10.1061/(ASCE)ST.1943-541X.0000376"),
    ),
    "combine": StepSpec(
        verb="combine",
        run=run_combine,
        params=COMBINE_PARAMS,
        kind=CASES,
        needs=("cases",),
        help="Reduce the solved cases into load combinations.",
        docs=("load_combinations.md", "load_cases_and_combinations.md"),
    ),
    "save_results": StepSpec(
        verb="save_results",
        run=run_save_results,
        params=SAVE_RESULTS_PARAMS,
        kind=SESSION,
        needs=("cases",),
        help="Write the solved cases to a .npz results archive.",
        docs=("results_schema.md", "load_cases_and_combinations.md"),
    ),
    "report": StepSpec(
        verb="report",
        run=run_report,
        params=REPORT_PARAMS,
        kind=SESSION,
        needs=("cases",),
        help="Render the solved static cases as a plain-text report.",
        docs=("recipe_cli.md",),
    ),
    "chart": StepSpec(
        verb="chart",
        run=run_chart,
        params=CHART_PARAMS,
        kind=FIGURE,
        needs=(),
        help=(
            "Plot a figure — 'storey_displacements' / 'storey_forces' profile a "
            "solved case; 'response_spectra' plots the model's parsed spectra; "
            "'pushover' / 'modal' / 'csm' / 'ida' plot the analysis results."
        ),
        docs=("storey_response.md", "force_diagram_unification.md"),
    ),
}


def list_verbs() -> list[str]:
    """Verb names in registration order — preparation, topology, solve, reduce.

    Returns:
        The verb names, in the order a menu should offer them.
    """
    return list(STEP_SPECS)


def analysis_chain_rows(
    produced: Any = (),
    wanted: Any = (),
) -> list[tuple[str, str, bool]]:
    """``(verb, help, runnable)`` rows for the Analysis wizard, in chain order.

    A verb is *runnable* when its declared ``needs`` are satisfied by
    *produced* (the kinds already available — e.g. ``{"geometry"}`` for a
    preprocessed model) or by the kinds a *wanted* verb earlier in the chain
    produces.  This is the same vocabulary
    :func:`fea_toolkit.workflow.recipe.satisfied_kinds` uses, so the wizard
    cannot drift from the recipe validator's idea of what may run.

    Args:
        produced: Kinds satisfied before the chain begins.
        wanted: The verbs the user has selected (a subset of
            :data:`ANALYSIS_CHAIN`).

    Returns:
        ``(verb, help, runnable)`` triples, in :data:`ANALYSIS_CHAIN` order.
    """
    rows: list[tuple[str, str, bool]] = []
    have = set(produced)
    wanted_set = set(wanted)
    for verb in ANALYSIS_CHAIN:
        spec = STEP_SPECS[verb]
        missing = [kind for kind in spec.needs if kind not in have]
        rows.append((verb, spec.help, not missing))
        if verb in wanted_set:
            have.add(spec.kind)
    return rows
