"""Data model — SAP2000 model data, geometry utilities, selection, and analysis helpers.

The model subpackage is **OpenSees-free** — no ``ops.*`` imports are allowed.

Modules
-------
sap_data — All dataclass types: SAPModelData, Node, FrameElement, Section, etc.
selection — Composable element filtering (:class:`Selection`).
mesh_model — Frozen topology after preprocessing (:class:`MeshModel`).
quantities — Physical takeoff (count/length/area/volume/weight) by material,
    section and group (:func:`model_quantities`).
geometry — Re-export facade for the geometry helpers:
    geometry_core — Vector/orientation math (local axes, interpolation,
        :class:`SpatialGrid`, polygon area).
    geometry_frames — Frame-element splitting, load redistribution, rigid
        end offsets.
    geometry_mesh — Area meshing, overlap/constraint-edge detection,
        wall/slab intersection.
sections — Manufacturer section library (:class:`SectionLibrary`).
stories — Storey identification and summarisation (:func:`identify_stories`).
storey_response — Storey displacements, drifts, shears, modal drifts.
system_identification — Solver-free structural-system audit
    (:func:`identify_systems`).
units — Unit-system conversion (:func:`convert_mesh_units`), kip-in enabler.
checks — Connectivity diagnostics, brace buckling check, self-weight check.
csm — Capacity Spectrum Method (ADRS conversion, performance point).
confinement — Mander confined concrete model.
tree_utils — Parent-child tree traversal for split elements.
"""

from .checks import (
    brace_buckling_check,
    check_brace_buckling,
    check_model_connectivity,
    check_self_weight_consistency,
    compute_asce41_hinge_length,
    compute_hinge_length,
    connected_components,
)
from .confinement import (
    ConfinementData,
    ConfinementResult,
    kent_park_confined,
    mander_confined,
)
from .csm import (
    BILINEARIZE_METHODS,
    bilinearize_composite,
    bilinearize_equal_energy,
    bilinearize_rc,
    bilinearize_stiffness_change,
    compute_performance_point,
    get_bilinearize_method,
    pushover_to_adrs,
    register_bilinearize_method,
)
from .geometry import (
    SpatialGrid,
    apply_frame_end_offsets,
    beam_load_to_nodal_loads,
    convert_area_loads_to_edge_loads,
    find_constraint_edges,
    find_wall_nodes_inside_slabs,
    frame_end_offsets_global,
    get_local_axes,
    get_SAP_vecxz,
    mesh_area_elements,
    polygon_area_3d,
    print_wall_inside_slab_report,
    remove_floating_nodes,
    split_areas_at_frame_edges,
    split_elements,
    split_slabs_at_wall_intersections,
    subdivide_elements,
    trapezoidal_force_split,
    warn_frame_overlaps,
)
from .load_combinations import (
    ComboTree,
    ComboTreeNode,
    CompositeLoadCase,
    apply_composite_load_case,
    as_combination_mapping,
    build_combo_tree,
    build_combo_tree_dict,
    calculate_aggregate_factors,
    classify_combination_refs,
    combination_case_meta,
    combination_pattern_factors,
    combination_set_from_dict,
    combination_set_to_dict,
    expand_linear_combination,
    generate_combination_results,
    generate_composite_results,
    merge_combination_sets,
    to_e2k_combo_dict,
)
from .load_glyphs import (
    LoadGeom,
    LoadSource,
    area_load_values,
    extract_load_glyphs,
    list_load_sources,
)
from .load_protocol import (
    AccelerationProtocol,
    CurveSegment,
    DisplacementProtocol,
    ForceProtocol,
    LoadProtocol,
    expand_curve,
    load_force_history,
)
from .load_queries import load_rows
from .mesh_model import MeshModel
from .model_builder import ModelBuilder, new_model
from .quantities import QuantitiesReport, QuantityGroup, QuantityRow, model_quantities
from .sap_data import (
    AngleSection,
    AreaEdgeConstraint,
    AreaElement,
    AreaElementProperties,
    AreaGravityLoad,
    AreaMesh,
    AreaUniformLoad,
    BoxSection,
    ChannelSection,
    CircularSection,
    ConcreteCircularSection,
    ConcreteFilledPipeSection,
    ConcreteFilledTubeSection,
    ConcreteRectangularSection,
    DoubleAngleSection,
    EncasedSection,
    FrameDistributedLoad,
    FrameElement,
    FrameElementProperties,
    FrameEndOffset,
    FramePointLoad,
    GeneralSection,
    GravityLoad,
    Group,
    ISection,
    JointLoad,
    JointPanelZone,
    LayeredShellSection,
    LoadCase,
    LoadCombination,
    LoadCombinationEntry,
    LoadPattern,
    MassSource,
    Material,
    ModellingOverride,
    NDMaterial,
    Node,
    PipeSection,
    RectangularSection,
    Restraint,
    SAPModelData,
    SDSection,
    Section,
    ShellFiberLayer,
    ShellSection,
    ShellUniformLoadSet,
    TeeSection,
)
from .sections import SectionLibrary
from .selection import Selection
from .self_weight import SelectionWeight, selection_weight, storey_gravity_loads
from .source_resolver import ResolvedSource, resolve_model_source
from .stories import (
    StoryLevel,
    identify_stories,
    plot_stories,
    stories_dataframe,
)
from .tree_utils import (
    collect_descendants,
    frame_split_summary,
    get_element_chain,
    get_root_parent,
)
from .units import (
    KIP_IN_UNITS,
    convert_mesh_units,
    unit_multipliers,
)

# ── Lazy re-exports (PEP 562) ─────────────────────────────────────
# ``storey_response`` imports pandas, which is NOT a required dependency
# (see ``pyproject.toml`` core deps) and is absent from Rhino 8's bundled
# CPython.  ``import fea_toolkit`` must work without pandas, so the
# storey-response names are resolved lazily here instead of eagerly.
# ``from fea_toolkit.model import storey_displacements`` and
# ``fea_toolkit.model.storey_displacements`` work exactly as before.
_STOREY_RESPONSE_NAMES = frozenset(
    {
        "StoreyRigidBody",
        "build_storey_table",
        "compute_linear_storey_responses",
        "group_shell_forces_by_section",
        "modal_storey_drifts",
        "peak_displacement",
        "rigid_body_fit",
        "storey_displacements",
        "storey_drifts",
        "storey_shears",
    }
)

# The ``review`` module is the ``python -m fea_toolkit.model.review`` entry
# point.  It is resolved lazily so that importing the ``model`` package never
# eagerly imports the module that runpy is about to execute as ``__main__``
# (which would emit a RuntimeWarning).
_REVIEW_NAMES = frozenset(
    {
        "format_review_markdown",
        "format_review_report",
        "print_review_report",
        "review_model",
        "review_s2k_file",
    }
)

# ``system_identification`` is likewise the ``python -m fea_toolkit.model.
# system_identification`` / ``fea-audit`` entry point, so it is resolved
# lazily for the same reason (and to keep the eager ``model`` import light).
_SYSTEM_IDENTIFICATION_NAMES = frozenset(
    {
        "GravitySystem",
        "LateralSystem",
        "LoadCaseFamily",
        "MaterialBreakdown",
        "OrientationMix",
        "OrientationTotals",
        "SystemReport",
        "format_system_report",
        "identify_systems",
    }
)


def __getattr__(name: str):
    """PEP 562 lazy resolution for the storey-response, review and audit APIs."""
    if name in _STOREY_RESPONSE_NAMES:
        from . import storey_response

        return getattr(storey_response, name)
    if name in _REVIEW_NAMES:
        from . import review

        return getattr(review, name)
    if name in _SYSTEM_IDENTIFICATION_NAMES:
        from . import system_identification

        return getattr(system_identification, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(
        set(globals())
        | set(_STOREY_RESPONSE_NAMES)
        | set(_REVIEW_NAMES)
        | set(_SYSTEM_IDENTIFICATION_NAMES)
    )


from .section_display import (
    SectionDisplayBox,
    back_calc_display_box,
    is_steel_section,
    resolve_section_display_box,
    selection_tube_diameter,
    shell_display_thickness,
)

__all__ = [
    "BILINEARIZE_METHODS",
    "KIP_IN_UNITS",
    "AccelerationProtocol",
    "AngleSection",
    "AreaEdgeConstraint",
    "AreaElement",
    "AreaElementProperties",
    "AreaGravityLoad",
    "AreaMesh",
    "AreaUniformLoad",
    "BoxSection",
    "ChannelSection",
    "CircularSection",
    "ComboTree",
    "ComboTreeNode",
    "CompositeLoadCase",
    "ConcreteCircularSection",
    "ConcreteFilledPipeSection",
    "ConcreteFilledTubeSection",
    "ConcreteRectangularSection",
    "ConfinementData",
    "ConfinementResult",
    "CurveSegment",
    "DisplacementProtocol",
    "DoubleAngleSection",
    "EncasedSection",
    "ForceProtocol",
    "FrameDistributedLoad",
    "FrameElement",
    "FrameElementProperties",
    # Element properties
    "FrameEndOffset",
    "FramePointLoad",
    "GeneralSection",
    "GravityLoad",
    # System identification & quantities (added with fea-audit)
    "GravitySystem",
    "Group",
    "ISection",
    "JointLoad",
    "JointPanelZone",
    "LateralSystem",
    "LayeredShellSection",
    # Loads
    "LoadCase",
    "LoadCaseFamily",
    "LoadCombination",
    "LoadCombinationEntry",
    "LoadGeom",
    "LoadPattern",
    "LoadProtocol",
    "LoadSource",
    "MassSource",
    # Materials & shells
    "Material",
    "MaterialBreakdown",
    # Mesh model
    "MeshModel",
    "ModelBuilder",
    "ModellingOverride",
    "NDMaterial",
    "Node",
    "OrientationMix",
    "OrientationTotals",
    "PipeSection",
    "QuantitiesReport",
    "QuantityGroup",
    "QuantityRow",
    "RectangularSection",
    # Source resolution
    "ResolvedSource",
    "Restraint",
    # Core model
    "SAPModelData",
    "SDSection",
    # Section types
    "Section",
    "SectionDisplayBox",
    # Section library
    "SectionLibrary",
    # Selection
    "Selection",
    "SelectionWeight",
    "ShellFiberLayer",
    "ShellSection",
    "ShellUniformLoadSet",
    "SpatialGrid",
    "StoreyRigidBody",
    "StoryLevel",
    "SystemReport",
    "TeeSection",
    "apply_composite_load_case",
    "apply_frame_end_offsets",
    "area_load_values",
    "as_combination_mapping",
    "back_calc_display_box",
    "beam_load_to_nodal_loads",
    "bilinearize_composite",
    "bilinearize_equal_energy",
    "bilinearize_rc",
    "bilinearize_stiffness_change",
    "brace_buckling_check",
    "build_combo_tree",
    "build_combo_tree_dict",
    "build_storey_table",
    "calculate_aggregate_factors",
    "check_brace_buckling",
    # Checks
    "check_model_connectivity",
    "check_self_weight_consistency",
    "classify_combination_refs",
    # Tree utils
    "collect_descendants",
    "combination_case_meta",
    "combination_pattern_factors",
    "combination_set_from_dict",
    "combination_set_to_dict",
    "compute_asce41_hinge_length",
    "compute_hinge_length",
    "compute_linear_storey_responses",
    "compute_performance_point",
    "connected_components",
    "convert_area_loads_to_edge_loads",
    "convert_mesh_units",
    "expand_curve",
    "expand_linear_combination",
    "extract_load_glyphs",
    "find_constraint_edges",
    "find_wall_nodes_inside_slabs",
    "format_review_markdown",
    "format_review_report",
    "format_system_report",
    "frame_end_offsets_global",
    "frame_split_summary",
    "generate_combination_results",
    "generate_composite_results",
    "get_SAP_vecxz",
    "get_bilinearize_method",
    "get_element_chain",
    "get_local_axes",
    "get_root_parent",
    "group_shell_forces_by_section",
    # Stories
    "identify_stories",
    "identify_systems",
    "is_steel_section",
    # Confinement
    "kent_park_confined",
    "list_load_sources",
    "load_force_history",
    "load_rows",
    "mander_confined",
    "merge_combination_sets",
    "mesh_area_elements",
    "modal_storey_drifts",
    "model_quantities",
    "new_model",
    "peak_displacement",
    "plot_stories",
    "polygon_area_3d",
    "print_review_report",
    "print_wall_inside_slab_report",
    # CSM
    "pushover_to_adrs",
    "register_bilinearize_method",
    "remove_floating_nodes",
    # Source resolution
    "resolve_model_source",
    "resolve_section_display_box",
    "review_model",
    "review_s2k_file",
    "rigid_body_fit",
    "selection_tube_diameter",
    "selection_weight",
    "shell_display_thickness",
    "split_areas_at_frame_edges",
    # Geometry
    "split_elements",
    "split_slabs_at_wall_intersections",
    # Storey response
    "storey_displacements",
    "storey_drifts",
    "storey_gravity_loads",
    "storey_shears",
    "stories_dataframe",
    "subdivide_elements",
    "to_e2k_combo_dict",
    "trapezoidal_force_split",
    # Units
    "unit_multipliers",
    "warn_frame_overlaps",
]
