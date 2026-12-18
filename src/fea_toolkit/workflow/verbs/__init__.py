"""One module per verb — the implementation half of the workflow vocabulary.

Each module owns both its implementation (``run_*``) and its parameter set
(``*_PARAMS``), so the two cannot drift apart: a parameter the implementation
reads but does not declare does not exist as far as a recipe is concerned.
:mod:`fea_toolkit.workflow.registry` aggregates them into ``STEP_SPECS`` — the
single manifest a caller (the GUI's recipe panel, a validator, the verb
listing) needs to read.

Every module keeps its heavy imports inside the function body, so importing
this package — and therefore the manifest — does not load OpenSees.  That is
what lets the GUI render a verb's parameter form before a model is open.
"""

from .build_model import BUILD_MODEL_PARAMS, BUILDER_TITLES, run_build_model
from .chart import CHART_PARAMS, run_chart
from .check_hysteretic import HYSTERETIC_CHECK_PARAMS, run_check_hysteretic_backbone
from .checks import (
    BRACE_BUCKLING_PARAMS,
    CONNECTIVITY_PARAMS,
    HINGE_LENGTH_PARAMS,
    MEMBER_DESIGN_CHECK_PARAMS,
    MEMBER_SHEAR_CAPACITY_PARAMS,
    MESH_CHECKS_PARAMS,
    MESH_CONNECTIVITY_PARAMS,
    SELF_WEIGHT_PARAMS,
    WALL_SHEAR_CHECK_PARAMS,
    run_check_brace_buckling,
    run_check_connectivity,
    run_check_mesh_connectivity,
    run_check_self_weight,
    run_hinge_length,
    run_member_design_check,
    run_member_shear_capacity,
    run_mesh_checks,
    run_wall_shear_check,
)
from .close import CLOSE_PARAMS, run_close
from .combine import COMBINE_PARAMS, run_combine
from .cyclic_push import CYCLIC_PUSH_PARAMS, run_cyclic_push
from .dam_reduced_stiffness import DAM_REDUCED_STIFFNESS_PARAMS, run_dam_reduced_stiffness
from .diagnose import DIAGNOSE_PARAMS, run_diagnose
from .fix_shell_only_base import FIX_SHELL_ONLY_BASE_PARAMS, run_fix_shell_only_base
from .ida import IDA_PARAMS, run_ida
from .import_tables import IMPORT_TABLES_PARAMS, run_import_tables
from .isolate_base import ISOLATE_BASE_PARAMS, run_isolate_base
from .load_verification import LOAD_VERIFICATION_PARAMS, run_load_verification
from .mesh import MESH_PARAMS, run_mesh
from .modal import MODAL_PARAMS, run_modal
from .model_edits import (
    ADD_AREAS_PARAMS,
    ADD_FRAMES_PARAMS,
    ADD_LOADS_PARAMS,
    ADD_NODES_PARAMS,
    ASSIGN_SECTION_PARAMS,
    REMOVE_FRAMES_PARAMS,
    run_add_areas,
    run_add_frames,
    run_add_loads,
    run_add_nodes,
    run_assign_section,
    run_remove_frames,
)
from .new_model import NEW_MODEL_PARAMS, run_new_model
from .nonlinear_dynamic import NLD_PARAMS, run_nonlinear_dynamic
from .notional_loads import NOTIONAL_LOADS_PARAMS, run_notional_loads
from .open import OPEN_PARAMS, run_open
from .open_results import OPEN_RESULTS_PARAMS, run_open_results
from .performance_point import PERFORMANCE_POINT_PARAMS, run_performance_point
from .pushover import PUSHOVER_PARAMS, run_pushover
from .report import REPORT_PARAMS, run_report
from .response_spectrum import RS_PARAMS, run_response_spectrum
from .run_static import RUN_STATIC_PARAMS, run_static
from .save import SAVE_PARAMS, run_save
from .save_model import SAVE_MODEL_PARAMS, run_save_model
from .save_results import SAVE_RESULTS_PARAMS, run_save_results
from .scale_sections import SCALE_SECTIONS_PARAMS, run_scale_sections
from .select import SELECT_PARAMS, run_select
from .set_models import (
    SET_ELEMENT_FORMULATION_PARAMS,
    SET_HINGE_MODEL_PARAMS,
    SET_JOINT_MODEL_PARAMS,
    SET_MATERIAL_MODEL_PARAMS,
    run_set_element_formulation,
    run_set_hinge_model,
    run_set_joint_model,
    run_set_material_model,
)

__all__ = [
    "ADD_AREAS_PARAMS",
    "ADD_FRAMES_PARAMS",
    "ADD_LOADS_PARAMS",
    "ADD_NODES_PARAMS",
    "ASSIGN_SECTION_PARAMS",
    "BRACE_BUCKLING_PARAMS",
    "BUILDER_TITLES",
    "BUILD_MODEL_PARAMS",
    "CHART_PARAMS",
    "CLOSE_PARAMS",
    "COMBINE_PARAMS",
    "CONNECTIVITY_PARAMS",
    "CYCLIC_PUSH_PARAMS",
    "DAM_REDUCED_STIFFNESS_PARAMS",
    "DIAGNOSE_PARAMS",
    "FIX_SHELL_ONLY_BASE_PARAMS",
    "HINGE_LENGTH_PARAMS",
    "HYSTERETIC_CHECK_PARAMS",
    "IDA_PARAMS",
    "IMPORT_TABLES_PARAMS",
    "ISOLATE_BASE_PARAMS",
    "LOAD_VERIFICATION_PARAMS",
    "MEMBER_DESIGN_CHECK_PARAMS",
    "MEMBER_SHEAR_CAPACITY_PARAMS",
    "MESH_CHECKS_PARAMS",
    "MESH_CONNECTIVITY_PARAMS",
    "MESH_PARAMS",
    "MODAL_PARAMS",
    "NEW_MODEL_PARAMS",
    "NLD_PARAMS",
    "NOTIONAL_LOADS_PARAMS",
    "OPEN_PARAMS",
    "OPEN_RESULTS_PARAMS",
    "PERFORMANCE_POINT_PARAMS",
    "PUSHOVER_PARAMS",
    "REMOVE_FRAMES_PARAMS",
    "REPORT_PARAMS",
    "RS_PARAMS",
    "RUN_STATIC_PARAMS",
    "SAVE_MODEL_PARAMS",
    "SAVE_PARAMS",
    "SAVE_RESULTS_PARAMS",
    "SCALE_SECTIONS_PARAMS",
    "SELECT_PARAMS",
    "SELF_WEIGHT_PARAMS",
    "SET_ELEMENT_FORMULATION_PARAMS",
    "SET_HINGE_MODEL_PARAMS",
    "SET_JOINT_MODEL_PARAMS",
    "SET_MATERIAL_MODEL_PARAMS",
    "WALL_SHEAR_CHECK_PARAMS",
    "run_add_areas",
    "run_add_frames",
    "run_add_loads",
    "run_add_nodes",
    "run_assign_section",
    "run_build_model",
    "run_chart",
    "run_check_brace_buckling",
    "run_check_connectivity",
    "run_check_hysteretic_backbone",
    "run_check_mesh_connectivity",
    "run_check_self_weight",
    "run_close",
    "run_combine",
    "run_cyclic_push",
    "run_dam_reduced_stiffness",
    "run_diagnose",
    "run_fix_shell_only_base",
    "run_hinge_length",
    "run_ida",
    "run_import_tables",
    "run_isolate_base",
    "run_load_verification",
    "run_member_design_check",
    "run_member_shear_capacity",
    "run_mesh",
    "run_mesh_checks",
    "run_modal",
    "run_new_model",
    "run_nonlinear_dynamic",
    "run_notional_loads",
    "run_open",
    "run_open_results",
    "run_performance_point",
    "run_pushover",
    "run_remove_frames",
    "run_report",
    "run_response_spectrum",
    "run_save",
    "run_save_model",
    "run_save_results",
    "run_scale_sections",
    "run_select",
    "run_set_element_formulation",
    "run_set_hinge_model",
    "run_set_joint_model",
    "run_set_material_model",
    "run_static",
    "run_wall_shear_check",
]
