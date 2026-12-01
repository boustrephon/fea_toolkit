"""The ``import_tables`` verb — load a model from a table bundle or CSV directory.

Wraps :func:`~fea_toolkit.io.table_import.read_model_tables` (a versioned JSON
bundle) and :func:`~fea_toolkit.io.table_import.read_tables_csv` (one CSV per
table), dispatching on the path — a directory is read as CSVs, anything else as
a JSON bundle.  The imported model replaces the working document, so a following
``mesh`` / analysis step solves the imported model.
"""

from pathlib import Path
from typing import Any

from ..steps import MODEL, ParamSpec, Step, StepContext, StepResult, validate_params

__all__ = ["IMPORT_TABLES_PARAMS", "run_import_tables"]

IMPORT_TABLES_PARAMS: dict[str, ParamSpec] = {
    "path": ParamSpec(
        default="",
        type=str,
        help="Path to the JSON table bundle or the CSV directory (required).",
    ),
}


def run_import_tables(context: StepContext, step: Step) -> list[StepResult]:
    """Load a model from a table bundle / CSV directory as the working document.

    Args:
        context: The run's working state; ``model_data`` is replaced with the
            imported model and the prepared topology / results / named selections
            are cleared (a document reset).
        step: The step to run.  ``params`` carry ``path``.

    Returns:
        One :data:`~fea_toolkit.workflow.steps.MODEL` result carrying the
        imported ``SAPModelData``.

    Raises:
        ValueError: If ``path`` is empty.
        FileNotFoundError: If the path does not exist.
    """
    from ...io.table_import import read_model_tables, read_tables_csv

    params: dict[str, Any] = validate_params("import_tables", IMPORT_TABLES_PARAMS, step.params)
    path = params["path"]
    if not path:
        raise ValueError("import_tables: 'path' is required (the table bundle or CSV directory)")

    target = Path(path).expanduser()
    model = read_tables_csv(str(target)) if target.is_dir() else read_model_tables(str(target))

    context.model_data = model
    context.model = None
    context.case_results.clear()
    context.results.clear()
    context.named_selections.clear()
    context.document_path = str(target)
    context.document_dirty = False
    context.log(f"import_tables: loaded {path}")
    return [StepResult(kind=MODEL, label="Tables imported", payload=model)]
