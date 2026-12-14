"""Analysis helpers — module-level functions returning typed results.

Each analysis type is a module-level function that owns its configuration
arguments and returns a typed :class:`AnalysisResult`.  Results are
composed explicitly by the caller (e.g. :func:`fea_toolkit.report.generate_report`)
in a readable order — no dependency-graph machinery.
"""

from ..capacity.elwood_limit_state import (
    ElwoodColumnGeometry,
    ElwoodColumnParameters,
    axial_capacity_surface,
    elwood_axial_deg_slope,
    elwood_axial_drift_at_failure,
    elwood_column_geometry,
    elwood_column_parameters,
    elwood_limit_state_envelope,
    elwood_shear_drift_at_failure,
    elwood_shear_limit_force,
    elwood_spring_slopes,
    three_point_axial_surface,
)
from ..capacity.shear_capacity import (
    ShearCapacityResult,
    ShearFailureReport,
    member_shear_capacity,
    report_shear_failure,
    shear_backbone,
)
from .base import (
    AnalysisCaseSpec,
    AnalysisResult,
    CapacityCurveResult,
    PerformancePointResult,
)
from .case_listing import (
    CombinationSpec,
    list_combinations,
    list_patterns,
    list_static_cases,
)
from .combinations import build_combination_results
from .ida import collapse_criterion, collapse_intensity, run_ida
from .linear import (
    analysis_load_reaction_summary,
    render_load_reaction_rows,
    run_case_set,
    run_linear_cases,
    run_static_cases,
    static_load_verification,
    wind_sanity_check,
    wind_sanity_data,
)
from .modal import run_modal_analysis
from .nonlinear_dynamic import run_nonlinear_dynamic_analysis
from .pushover import (
    run_cyclic_analysis,
    run_performance_point_analysis,
    run_pushover_analysis,
    run_pushover_capacity,
)
from .rayleigh import (
    RayleighResult,
    joint_load_force_vector,
    mass_proportional_load,
    mass_proportional_rotation_load,
    rayleigh_period,
)
from .rs import run_response_spectrum_analysis
from .static import run_static_analysis

# ── Deprecated compatibility exports ──


def __getattr__(name):
    if name == "AnalysisDefaults":
        raise AttributeError(
            "AnalysisDefaults has been removed. Use AnalysisCaseSpec instead. "
            "Accessing via from fea_toolkit.analysis import AnalysisDefaults "
            "will fail with this error."
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AnalysisCaseSpec",
    "AnalysisResult",
    "CapacityCurveResult",
    "CombinationSpec",
    "ElwoodColumnGeometry",
    "ElwoodColumnParameters",
    "PerformancePointResult",
    "RayleighResult",
    "ShearCapacityResult",
    "ShearFailureReport",
    "analysis_load_reaction_summary",
    "axial_capacity_surface",
    "build_combination_results",
    "collapse_criterion",
    "collapse_intensity",
    "elwood_axial_deg_slope",
    "elwood_axial_drift_at_failure",
    "elwood_column_geometry",
    "elwood_column_parameters",
    "elwood_limit_state_envelope",
    "elwood_shear_drift_at_failure",
    "elwood_shear_limit_force",
    "elwood_spring_slopes",
    "joint_load_force_vector",
    "list_combinations",
    "list_patterns",
    "list_static_cases",
    "mass_proportional_load",
    "mass_proportional_rotation_load",
    "member_shear_capacity",
    "rayleigh_period",
    "render_load_reaction_rows",
    "report_shear_failure",
    "run_case_set",
    "run_cyclic_analysis",
    "run_ida",
    "run_linear_cases",
    "run_modal_analysis",
    "run_nonlinear_dynamic_analysis",
    "run_performance_point_analysis",
    "run_pushover_analysis",
    "run_pushover_capacity",
    "run_response_spectrum_analysis",
    "run_static_analysis",
    "run_static_cases",
    "shear_backbone",
    "static_load_verification",
    "three_point_axial_surface",
    "wind_sanity_check",
    "wind_sanity_data",
]
