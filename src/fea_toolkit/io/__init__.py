"""File I/O: SAP2000 parsing, NPZ serialisation, and report utilities.

The canonical serialised exchange format is NPZ (see :mod:`fea_toolkit.io.npz_writer`
and :mod:`fea_toolkit.io.results_schema`).

Modules
-------
s2k_parser — Parse SAP2000 .S2K / .$2K text files into SAPModelData.
s2k_writer — Write a SAPModelData back to a SAP2000 .S2K / .$2K text export.
e2k_parser — Parse ETABS .E2K / .$ET text files into SAPModelData.
f2k_parser — Parse SAFE .f2k text files into SAPModelData.
safe_db_parser — Parse SAFE .$sf native-database files into SAPModelData.
table_registry — SAP2000 table-coverage registry + unhandled-table detection.
safe_table_registry — SAFE (.f2k / .$sf) table-coverage registry + triage.
npz_writer — Serialise analysis results to NPZ archives.
npz_reader — Deserialise NPZ archives and convert to PyVista meshes.
results_schema — NPZ key layout and validation.
model_store — Metadata-only model headers and the model-store seam.
results_repository — One NumPy-typed read seam for results archives.
document — The model + named-selections document envelope (load_document / write_document).
unified_writer — Combined NPZ/HDF5 writer with geometry + results.
report — pandas-based summary tables (modal, section, load, etc.).
ground_motion — PEER record reading, scaling, baseline correction.
helper — File-chooser dialogs (tkinter / macOS native).
"""

from ._serial import collect_geometry_arrays
from .combination_set import read_combination_set, write_combination_set
from .document import DOCUMENT_KEY, load_document, write_document
from .e2k_parser import ETABSParser
from .f2k_parser import SAFEF2KParser
from .ground_motion import (
    GroundMotionManifest,
    baseline_correct,
    load_manifest_registry,
    read_peer_record,
    read_time_history_csv,
    record_summary,
    save_manifest_registry,
    scale_to_pga,
    scale_to_target_sa,
    select_component_by_pga,
)
from .ground_motion_formats import (
    read_cosmos_v2c_record,
    read_cosmos_v3c_spectrum,
    read_csmip_v2_record,
    read_csmip_v3_spectrum,
    read_dyna12_record,
    read_knet_record,
    read_nbcc_record,
    read_rspmatch2_record,
    read_sac_record,
)
from .model_loader import load_model_data
from .model_store import InMemoryModelStore, ModelHeader, ModelStore, model_header
from .msh_parser import MSHElement, MSHMesh, parse_msh_text, read_msh
from .npz_reader import (
    GEOMETRY_ARRAY_KEYS,
    describe_results_npz,
    get_schema_version,
    npz_build_child_map,
    npz_build_id_tag_map,
    npz_build_parent_map,
    npz_to_pyvista_frame_mesh,
    npz_to_pyvista_modal_mesh,
    npz_to_pyvista_shell_mesh,
    npz_to_rhino_colour_data,
    read_results,
    read_results_npz,
)
from .npz_writer import (
    collect_transient_arrays,
    results_arrays,
    save_results_arrays,
    write_results_npz,
)
from .results_repository import NpzResultsRepository, ResultsRepository
from .results_schema import (
    SCHEMA_VERSION,
    SCHEMA_VERSION_LEGACY,
    make_static_key,
    make_transient_key,
    transient_case_names,
    validate_npz,
)
from .s2k_parser import SAP2000Parser
from .s2k_writer import model_to_s2k, write_s2k
from .safe_db_parser import SAFEDBParser
from .stage_reader import (
    flatten_stage,
    read_dictionary_arrays,
    read_metadata,
    read_model_stages,
    read_stage_arrays,
)
from .stage_writer import write_model_stages
from .table_import import (
    build_model_from_tables,
    model_tables_from_dict,
    model_tables_to_dict,
    read_model_tables,
    read_tables_csv,
    write_model_tables,
)
from .tcl_importer import parse_tcl_model
from .unified_writer import (
    collect_modal_arrays,
    collect_rs_arrays,
    collect_static_arrays,
    write_results,
)

# ── Lazy re-exports (PEP 562) ─────────────────────────────────────
# ``report`` imports pandas, which is NOT a required dependency (see
# ``pyproject.toml`` core deps) and is absent from Rhino 8's bundled
# CPython.  ``import fea_toolkit.io`` must work without pandas, so the
# report helper names are resolved lazily here instead of eagerly.
# ``from fea_toolkit.io import bounding_box`` and
# ``fea_toolkit.io.bounding_box`` work exactly as before.
#
# ``table_registry`` is lazy for a different reason: eagerly importing the
# submodule here would place it in ``sys.modules`` before
# ``python -m fea_toolkit.io.table_registry`` runs, which makes runpy emit a
# RuntimeWarning.  Lazy resolution keeps the ``-m`` entry point clean while
# still exposing ``from fea_toolkit.io import table_coverage``.
_REPORT_NAMES = frozenset(
    {
        "area_section_summary",
        "bounding_box",
        "format_linear_table",
        "load_pattern_totals",
        "material_summary",
        "modal_participation_df",
        "modal_table",
        "modal_table_enhanced",
        "section_summary",
        "summarise_load_cases",
        "summarise_load_patterns",
        "summarise_mass_sources",
    }
)

# Public names resolved from ``io.table_registry`` (SAP2000 table coverage).
_TABLE_REGISTRY_NAMES = frozenset(
    {
        "TableCoverage",
        "table_coverage",
        "unhandled_tables",
    }
)


def __getattr__(name: str):
    """PEP 562 lazy resolution for the report API and the table registry."""
    if name in _REPORT_NAMES:
        from . import report

        return getattr(report, name)
    if name in _TABLE_REGISTRY_NAMES:
        from . import table_registry

        return getattr(table_registry, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_REPORT_NAMES) | set(_TABLE_REGISTRY_NAMES))


__all__ = [
    "DOCUMENT_KEY",
    "GEOMETRY_ARRAY_KEYS",
    "SCHEMA_VERSION",
    "SCHEMA_VERSION_LEGACY",
    "ETABSParser",
    "GroundMotionManifest",
    "InMemoryModelStore",
    "MSHElement",
    "MSHMesh",
    "ModelHeader",
    "ModelStore",
    "NpzResultsRepository",
    "ResultsRepository",
    "SAFEDBParser",
    "SAFEF2KParser",
    "SAP2000Parser",
    "TableCoverage",
    "area_section_summary",
    "baseline_correct",
    "bounding_box",
    "build_model_from_tables",
    "collect_geometry_arrays",
    "collect_modal_arrays",
    "collect_rs_arrays",
    "collect_static_arrays",
    "collect_transient_arrays",
    "describe_results_npz",
    "flatten_stage",
    "format_linear_table",
    "get_schema_version",
    "load_document",
    "load_manifest_registry",
    "load_model_data",
    "load_pattern_totals",
    "make_static_key",
    "make_transient_key",
    "material_summary",
    "modal_participation_df",
    "modal_table",
    "modal_table_enhanced",
    "model_header",
    "model_tables_from_dict",
    "model_tables_to_dict",
    "model_to_s2k",
    "npz_build_child_map",
    "npz_build_id_tag_map",
    "npz_build_parent_map",
    "npz_to_pyvista_frame_mesh",
    "npz_to_pyvista_modal_mesh",
    "npz_to_pyvista_shell_mesh",
    "npz_to_rhino_colour_data",
    "parse_msh_text",
    "parse_tcl_model",
    "read_combination_set",
    "read_cosmos_v2c_record",
    "read_cosmos_v3c_spectrum",
    "read_csmip_v2_record",
    "read_csmip_v3_spectrum",
    "read_dictionary_arrays",
    "read_dyna12_record",
    "read_knet_record",
    "read_metadata",
    "read_model_stages",
    "read_model_tables",
    "read_msh",
    "read_nbcc_record",
    "read_peer_record",
    "read_results",
    "read_results_npz",
    "read_rspmatch2_record",
    "read_sac_record",
    "read_stage_arrays",
    "read_tables_csv",
    "read_time_history_csv",
    "record_summary",
    "results_arrays",
    "save_manifest_registry",
    "save_results_arrays",
    "scale_to_pga",
    "scale_to_target_sa",
    "section_summary",
    "select_component_by_pga",
    "summarise_load_cases",
    "summarise_load_patterns",
    "summarise_mass_sources",
    "table_coverage",
    "transient_case_names",
    "unhandled_tables",
    "validate_npz",
    "write_combination_set",
    "write_document",
    "write_model_stages",
    "write_model_tables",
    "write_results",
    "write_results_npz",
    "write_s2k",
]
