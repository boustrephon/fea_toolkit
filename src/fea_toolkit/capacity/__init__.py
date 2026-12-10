"""Code-specific member capacity modules.

One module per statutory building code.  Functions inside each code module are
named by structural action (``moment_capacity``, ``shear_capacity``, ...) and
scoped to the code by the module name, so multiple codes can coexist without
name clashes::

    from fea_toolkit.capacity.gb50010 import moment_capacity
    from fea_toolkit.capacity.asce41 import moment_capacity

Available codes
---------------
``gb50010``
    GB 50010-2010 reinforced-concrete member capacity functions
    (flexure, axial, shear, wall checks).

``asce41``
    ASCE 41-17 member capacity functions (plastic hinge length, §10.8).

``hk_concrete``
    Hong Kong concrete code (CoP 2013) N-M-M interaction surface.

``eurocode2``
    Eurocode 2 (EN 1992-1-1) N-M-M interaction surface.

Unit convention
---------------
Material strengths are authored in SI (Pa) and converted to the model's unit
system with :func:`fea_toolkit.utils.stress_scale_factor`; section dimensions
and demands are in model units.  Capacities are returned in the model's force
(or force × length) units.
"""

from ._common import (
    CapacityResult,
    capacity_dcr,
    force_length_unit_label,
    force_unit_label,
)
from ._section_nmm import NMMSurfaceResult, perimeter_rebar_from_rect_section
from .aisc360 import (
    MemberDesignResult,
    b1_moment_amplification,
    b2_moment_amplification,
    cm_factor,
    column_strength,
    flexural_buckling_stress,
    flexural_strength,
    h1_interaction,
    member_demands_from_forces,
    member_design_check,
    notional_load,
    plastic_moment,
    reduced_axial_stiffness,
    reduced_flexural_stiffness,
    tau_b,
)
from .asce41 import hinge_length
from .elwood_limit_state import (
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
from .eurocode2 import nmm_surface as ec2_nmm_surface
from .gb50010 import (
    WallShearCheckResult,
    axial_capacity,
    moment_capacity,
    shear_capacity,
    wall_shear_check,
)
from .hk_concrete import nmm_surface as hk_nmm_surface
from .kim_lafave_song import (
    joint_shear_equivalent_moment,
    joint_shear_stress_pa,
)
from .lowes_altoontash import (
    BarSlipSpec,
    bar_slip_material_args,
    interface_shear_stiffness,
    shear_panel_pinching4_args,
)
from .shear_capacity import (
    ShearCapacityResult,
    ShearFailureEntry,
    ShearFailureReport,
    member_shear_capacity,
    report_shear_failure,
    shear_backbone,
)
from .stability import (
    MemberStabilityResult,
    euler_buckling_load,
    member_stability,
    moment_amplification_factor,
    slenderness_ratio,
)

__all__ = [
    "BarSlipSpec",
    "CapacityResult",
    "ElwoodColumnGeometry",
    "ElwoodColumnParameters",
    "MemberDesignResult",
    "MemberStabilityResult",
    "NMMSurfaceResult",
    "ShearCapacityResult",
    "ShearFailureEntry",
    "ShearFailureReport",
    "WallShearCheckResult",
    "axial_capacity",
    "axial_capacity_surface",
    "b1_moment_amplification",
    "b2_moment_amplification",
    "bar_slip_material_args",
    "capacity_dcr",
    "cm_factor",
    "column_strength",
    "ec2_nmm_surface",
    "elwood_axial_deg_slope",
    "elwood_axial_drift_at_failure",
    "elwood_column_geometry",
    "elwood_column_parameters",
    "elwood_limit_state_envelope",
    "elwood_shear_drift_at_failure",
    "elwood_shear_limit_force",
    "elwood_spring_slopes",
    "euler_buckling_load",
    "flexural_buckling_stress",
    "flexural_strength",
    "force_length_unit_label",
    "force_unit_label",
    "h1_interaction",
    "hinge_length",
    "hk_nmm_surface",
    "interface_shear_stiffness",
    "joint_shear_equivalent_moment",
    "joint_shear_stress_pa",
    "member_demands_from_forces",
    "member_design_check",
    "member_shear_capacity",
    "member_stability",
    "moment_amplification_factor",
    "moment_capacity",
    "notional_load",
    "perimeter_rebar_from_rect_section",
    "plastic_moment",
    "reduced_axial_stiffness",
    "reduced_flexural_stiffness",
    "report_shear_failure",
    "shear_backbone",
    "shear_capacity",
    "shear_panel_pinching4_args",
    "slenderness_ratio",
    "tau_b",
    "three_point_axial_surface",
    "wall_shear_check",
]
