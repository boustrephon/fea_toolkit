"""The workflow layer's vocabulary — steps, their results and specifications.

A *step* is one operation applied to a selection: mesh the areas, soften a
section, solve the static cases.  A *recipe* (:mod:`fea_toolkit.workflow.recipe`)
is an ordered list of them.  This module holds only that vocabulary — the
dataclasses and the error type — so it imports without OpenSees and without Qt.

A verb's two halves live apart, deliberately:

* its **implementation** — the function that does the work — sits in
  :mod:`fea_toolkit.workflow.verbs`, one module per verb;
* its **specification** — the name, the parameters it accepts and which input
  it needs — sits in :mod:`fea_toolkit.workflow.registry`, as pure data.

Keeping the specification pure data is what lets a caller list the available
verbs and render their parameter forms without importing a single
implementation — and therefore without loading OpenSees.
"""

import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Optional

from ..model.sap_data import SAPModelData
from ..model.selection import Selection

if TYPE_CHECKING:
    from ..io.log import PipelineLog

__all__ = [
    "CASES",
    "FIGURE",
    "GEOMETRY",
    "MODAL",
    "MODEL",
    "NLD",
    "PERFORMANCE_POINT",
    "PUSHOVER",
    "RS",
    "TABLE",
    "DocumentState",
    "ParamSpec",
    "Step",
    "StepContext",
    "StepError",
    "StepResult",
    "StepSpec",
    "Table",
    "validate_params",
]

#: A step's output is prepared topology (a ``MeshModel``).
GEOMETRY = "geometry"
#: A step's output is a prepared ``SAPModelData`` — properties edited,
#: topology untouched.
MODEL = "model"
#: A step's output is solved case results (``{case: result}``).
CASES = "cases"
#: A step's output is a modal (eigenvalue) result.
MODAL = "modal"
#: A step's output is a response-spectrum (CQC) result, stored on the context
#: under ``"rs"`` rather than as solved cases.
RS = "response_spectrum"
#: A step's output is a pushover (nonlinear static) result, stored on the
#: context under ``"pushover"`` rather than as solved cases.
PUSHOVER = "pushover"
#: A step's output is a CSM/ADRS performance point computed from a capacity
#: result, stored on the context under ``"performance_point"``.
PERFORMANCE_POINT = "performance_point"
#: A step's output is a nonlinear-dynamic (time-history) result, stored on the
#: context under ``"nonlinear_dynamic"``.
NLD = "nonlinear_dynamic"
#: A step's output is an incremental-dynamic-analysis result (a collapse
#: intensity over a record ladder), stored on the context under ``"ida"``.
IDA = "ida"
#: A step's output is a table of findings — a check's result, rendered as a grid.
TABLE = "table"
#: A step's output is a figure — a chart, rendered as an image.
FIGURE = "figure"
#: A step's output is a document-lifecycle change (``open`` / ``close`` /
#: ``save``) or a document replacement (``build_model``) — the working
#: document itself changed.  ``open`` / ``close`` / ``save`` render nothing;
#: ``build_model`` additionally emits a :data:`MODEL` result for the model it
#: built.
SESSION = "session"


@dataclass(frozen=True)
class Table:
    """A step's tabular result — what a :data:`TABLE` view renders.

    Cells are **pre-formatted by the verb** that produced them, so a view is a
    renderer and never a formatter: the verb knows what its numbers mean, and a
    view that reformatted them would have to know too.

    Attributes:
        title: What the table is, e.g. ``"Connectivity"``.
        columns: The column headings.
        rows: One tuple of cell strings per row.
        accumulate: When ``True``, a presenter registering this table merges its
            rows into an existing table of the same key rather than replacing it
            — rows are upserted on the first column, so re-running one analysis
            refreshes its row while a new analysis adds one.  The load/reaction
            summary sets this so successive static solves accumulate instead of
            overwriting each other.
    """

    title: str
    columns: tuple
    rows: tuple
    accumulate: bool = False


def _never_cancel() -> bool:
    """Default cancellation predicate — a run is not cancelled."""
    return False


def _discard(message: str) -> None:
    """Default log sink — a run without a message log."""
    return None


@dataclass(frozen=True)
class ParamSpec:
    """One parameter a verb accepts — its default, type and help text.

    The GUI renders a parameter form straight from these, so this is the only
    description of a verb's parameters: an implementation must not read a
    parameter its verb has not declared here.

    Attributes:
        default: The value used when a step does not supply one.
        type: The required Python type — ``bool``, ``int``, ``float``, ``str``,
            ``dict`` or ``list``.  A ``dict`` or ``list`` default is copied per
            step, so editing one step's parameters cannot reach another's.
        help: One-line description, shown beside the field.
        label: Optional human-readable field label; the GUI falls back to the
            parameter name when it is empty.
        choices: Accepted values when the parameter is an enumeration;
            ``None`` means any value of :attr:`type`.
        manifest: For a ``dict``-typed parameter, an optional mapping of
            ``{key: ParamSpec}`` describing the keys that dict may hold.  The GUI
            renders a structured editor from it instead of a raw literal, so the
            parameter's sub-options are discoverable and type-checked.  ``None``
            means the dict is edited as a free-form literal.
        allow_none: When ``True``, ``None`` is an accepted value in addition to
            :attr:`type` — used for an optional limit whose absence means "no
            limit" (e.g. ``n_modes`` = use every available mode).
    """

    default: Any
    type: type
    help: str = ""
    label: str = ""
    choices: Optional[tuple] = None
    manifest: Optional[dict] = None
    allow_none: bool = False

    def coerce(self, value: Any, *, verb: str, name: str) -> Any:
        """Return *value* as :attr:`type`, rejecting a wrong value.

        Args:
            value: The value supplied by a step or read from a recipe file.
            verb: The verb name, for the error message.
            name: The parameter name, for the error message.

        Returns:
            The value, converted where a faithful conversion exists.

        Raises:
            ValueError: If *value* has the wrong type, or is not one of
                :attr:`choices`.
        """
        if value is None and self.allow_none:
            return None
        if self.choices is not None and isinstance(value, str):
            # A choice parameter's value may arrive as its displayed text — a
            # recipe authored by hand, or a value that round-tripped through a
            # text form — so map it back to the matching choice before the type
            # check, keeping an int-typed choice like ``n_stories`` an int.
            for choice in self.choices:
                if value == str(choice):
                    value = choice
                    break
        expected = self.type
        if expected is bool:
            if not isinstance(value, bool):
                raise ValueError(f"step {verb!r}: {name} must be a bool, got {value!r}")
        elif expected is float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"step {verb!r}: {name} must be a number, got {value!r}")
            value = float(value)
        elif expected is int:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"step {verb!r}: {name} must be an int, got {value!r}")
        elif expected is str:
            if not isinstance(value, str):
                raise ValueError(f"step {verb!r}: {name} must be a string, got {value!r}")
        elif expected is dict:
            if not isinstance(value, dict):
                raise ValueError(f"step {verb!r}: {name} must be a mapping, got {value!r}")
            value = copy.deepcopy(value)
        elif expected is list:
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"step {verb!r}: {name} must be a list, got {value!r}")
            value = list(value)
        if self.choices is not None and value not in self.choices:
            raise ValueError(f"step {verb!r}: {name} must be one of {self.choices}, got {value!r}")
        return value


@dataclass(frozen=True)
class Step:
    """One operation applied to a selection.

    Attributes:
        verb: Which operation — a key of
            :data:`fea_toolkit.workflow.registry.STEP_SPECS`.
        selection: The elements the step acts on; ``None`` means the whole
            model.  It is resolved against the model the step operates on: a
            preparation step reads the working ``SAPModelData``, an analysis
            step reads the topology the previous step produced.
        params: Verb-specific parameters.  Every key must be declared by the
            verb's :class:`StepSpec`; an undeclared key is rejected rather than
            ignored, so a typo cannot silently change a model.
        optional: When ``True``, a failure is logged and the recipe continues at
            the next step.  The default (``False``) stops the run — a
            silently-skipped step is a silently-different model.
        enabled: Whether the step should run.  ``False`` is the user's "skip this
            step" intent: :func:`~fea_toolkit.workflow.recipe.run_recipe` skips a
            disabled step without validating its ``needs`` or running it.  This is
            *run state*, distinct from ``optional`` (which is about how a failure
            is handled once a step runs).
        status: The step's last run outcome — ``""`` (pending), ``"ok"``,
            ``"failed"``, ``"cancelled"`` or ``"skipped"``.  Persisted so a
            recipe saved after a run still shows which steps succeeded.
    """

    verb: str
    selection: Optional[Selection] = None
    params: dict[str, Any] = field(default_factory=dict)
    optional: bool = False
    enabled: bool = True
    status: str = ""


@dataclass(frozen=True)
class StepResult:
    """What one step produced, for display and for a later step to consume.

    Attributes:
        kind: :data:`GEOMETRY`, :data:`MODEL`, :data:`CASES`, :data:`MODAL`,
            :data:`RS`, :data:`PUSHOVER`, :data:`NLD`, :data:`IDA`,
            :data:`TABLE`, :data:`FIGURE` or :data:`SESSION`.
        label: Display name for the output, e.g. ``"Meshed"``.
        payload: The output itself — a ``MeshModel``, a ``SAPModelData``,
            ``{case_name: result_dict}``, a :class:`Table`, or a matplotlib
            ``Figure``.
        model_independent: ``True`` when the result records *declared intent*
            rather than a computation over the model — it stays valid after a
            :data:`MODEL` step replaces the working model.  Only the ``select``
            verb sets it; a check or analysis result is derived from the model
            and must be dropped on a model edit.
    """

    kind: str
    label: str
    payload: Any
    model_independent: bool = False


def validate_params(
    verb: str, declared: dict[str, ParamSpec], params: dict[str, Any]
) -> dict[str, Any]:
    """Fill *params* with defaults, rejecting an undeclared key.

    Kept as a module function rather than a method so a verb's implementation
    can validate its own parameters without importing the registry — which
    imports the implementation, and so would be circular.

    Args:
        verb: The verb name, for error messages.
        declared: The verb's ``{name: ParamSpec}`` set.
        params: The parameters supplied.  A subset is normal — the rest take
            their defaults.

    Returns:
        The complete parameter set, each value type-checked.

    Raises:
        ValueError: If a key is not declared, or a value has the wrong type.
    """
    unknown = sorted(set(params) - set(declared))
    if unknown:
        raise ValueError(
            f"step {verb!r}: unknown parameter(s) {unknown}; expected {sorted(declared)}"
        )
    filled = {name: copy.deepcopy(spec.default) for name, spec in declared.items()}
    for name, value in params.items():
        filled[name] = declared[name].coerce(value, verb=verb, name=name)
    return filled


@dataclass
class StepContext:
    """The working state a recipe is run against.

    Attributes:
        model_data: The parsed model the recipe prepares.  A step that edits
            properties replaces this with a copy, so the caller's own model is
            never mutated.  ``None`` until a model is provided or an
            ``open_results`` step rebuilds it from the archive — an archive-only
            recipe runs with no source model.
        model: The prepared topology, once a meshing step has produced one.
        case_results: ``{case name: payload}`` solved so far — the raw results a
            :mod:`fea_toolkit.workflow.verbs.combine` step reduces.  Analysis
            steps merge new cases in without replacing existing ones, so several
            can contribute; an ``open_results`` step replaces the whole mapping
            with the opened archive's cases.
        results: Non-static analysis results keyed by a stable name — the modal
            result under ``"modal"``, the response-spectrum result under
            ``"rs"``, and so on.  This is the hand-off between an analysis verb
            and the verb that consumes it; the *ordering* is the declared
            ``needs`` chain, not this mapping.
        cancel: Zero-argument predicate — ``True`` asks the run to stop at the
            next step boundary.  Wired to the GUI worker's flag.
        log: One-line sink for progress, wired to the GUI message log.
        progress: Optional fine-grained progress callback
            ``(index, name, total)`` — a solve verb reports each case *before*
            it solves, so a GUI can drive a determinate bar.  ``None`` when no
            listener is attached.
        pipeline_log: Optional structured
            :class:`~fea_toolkit.io.log.PipelineLog` for analysis events —
            distinct from *log* (the one-line progress sink).
        opensees_python: Optional path to the interpreter that should run
            analysis out-of-process when this process cannot import
            ``openseespy`` (the "separate" build).  ``None`` lets a solve verb
            fall back to :func:`fea_toolkit.opensees.runtime.resolve_opensees_python`
            (environment variable, then auto-detection).
        cancelled: Set by a step that observed its **own** cooperative
            cancellation (e.g. a solve stopped between cases).  ``run_recipe``
            reads it after each step, so a cancellation inside the *last* step
            still marks the run cancelled.
    """

    model_data: SAPModelData
    model: Optional[Any] = None
    case_results: dict = field(default_factory=dict)
    results: dict = field(default_factory=dict)
    cancel: Callable[[], bool] = _never_cancel
    log: Callable[[str], None] = _discard
    progress: Optional[Callable[[int, str, int], None]] = None
    pipeline_log: Optional["PipelineLog"] = None
    opensees_python: Optional[str] = None
    cancelled: bool = False
    #: The open document's path (``""`` until an ``open`` step runs) and whether
    #: it has unsaved edits — cleared by ``open`` / ``close`` / ``save`` /
    #: ``build_model``, set by any verb that mutates the document (e.g.
    #: ``select``).
    document_path: str = ""
    document_dirty: bool = False
    #: The named-selections store — ``{name: NamedSelection}``, written by the
    #: ``select`` verb and referenced by a step's ``Selection.selections`` field.
    named_selections: dict = field(default_factory=dict)
    #: The seismic-input library — named response spectra and ground-motion
    #: records imported/generated in the GUI — referenced by a
    #: ``response_spectrum`` step whose ``spectrum_source`` is ``"library"``.
    #: ``None`` (the default) means no library is attached, so a library-backed
    #: step fails with a clear error rather than silently resolving nothing.
    seismic_inputs: Optional[Any] = None


@dataclass(frozen=True)
class DocumentState:
    """The working document's state at the end of a recipe run.

    A snapshot of the :class:`StepContext` document fields, for a caller that
    must adopt the document the run ended with (the GUI).  ``model_data`` is
    the document's parsed model — the opened document after an ``open`` step,
    or the caller's own model when no document-lifecycle step ran.  ``model``
    is the prepared topology a completed meshing step produced (``None`` when
    none ran), carried so a failure can hand the mesh back for a retry of a
    later analysis step.  The ``named_selections`` mapping is copied out, so
    mutating the context afterwards cannot change the snapshot.
    """

    model_data: Any
    document_path: str = ""
    named_selections: dict = field(default_factory=dict)
    model: Optional[Any] = None


@dataclass(frozen=True)
class StepSpec:
    """The declarative description of a verb — everything except the work.

    Attributes:
        verb: The verb's name; also its key in ``STEP_SPECS``.
        run: The implementation, called as ``run(context, step)``.
        params: ``{parameter name: ParamSpec}`` — the complete parameter set.
        kind: The :class:`StepResult` kind this verb produces.
        help: One-line description, for menus and the verb listing.
        needs: Input prerequisites — the kinds a previous step must have
            produced, e.g. ``("geometry",)`` for a verb that needs a prepared
            topology.  ``run_recipe`` validates the chain in order; a caller may
            read the same field to grey out a step that cannot run yet.
        resets_document: Whether this :data:`SESSION` step replaces or closes
            the working document (``open`` / ``close`` / ``build_model``),
            invalidating the prior document's prepared topology, results and
            satisfied prerequisite kinds.  ``False`` for a ``save`` step, which
            preserves them.
        docs: The project documentation pages that describe or validate this
            verb — ``docs/*.md`` filenames (with extension), e.g.
            ``("pushover_analysis.md",)``.  Rendered as clickable links by the
            GUI's help dialog.
        citations: The paper DOIs this verb's method is sourced from, e.g.
            ``("10.1002/eqe.495",)``.  Standards (ASCE 41, GB 50010, FEMA 355C)
            have no DOI and stay named in :attr:`help`.
    """

    verb: str
    run: Callable[[StepContext, Step], list[StepResult]]
    params: dict[str, ParamSpec]
    kind: str
    help: str = ""
    needs: tuple = ()
    resets_document: bool = False
    docs: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()

    def defaults(self) -> dict[str, Any]:
        """Every parameter's default — the form of a freshly added step.

        Each default is **deep-copied**, so a mutable default (a ``dict`` or a
        ``list``) is independent for every step — the same guarantee
        :func:`validate_params` gives a run.
        """
        return {name: copy.deepcopy(spec.default) for name, spec in self.params.items()}

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        """Fill *params* with defaults, rejecting an undeclared key.

        Args:
            params: The parameters a step supplies.  A subset of the declared
                set is normal — the rest take their defaults.

        Returns:
            The complete parameter set, each value type-checked.

        Raises:
            ValueError: If a key is not declared by this verb, or a value has
                the wrong type.
        """
        return validate_params(self.verb, self.params, params)


class StepError(RuntimeError):
    """A non-optional step failed, so the recipe stopped at it.

    Attributes:
        index: Zero-based position of the failing step in the recipe.
        verb: The failing step's verb.
        cause: The exception the implementation raised.
        step_status: The partial ``(index, verb, status)`` run state recorded
            before the failure — the steps that completed (and the failing one,
            as ``"failed"``) — so a caller can persist them instead of re-running
            the work that already succeeded.  ``None`` when not provided.
        document: The working document's state at the point of failure, carried
            so a caller (the GUI) can adopt a document a completed ``open`` /
            ``close`` / ``build_model`` step had replaced before the failing
            step.  ``None`` when not provided.
        document_reset: Whether a document-lifecycle step (``open`` / ``close``
            / ``build_model``) replaced or closed the document before the
            failure, so the caller must adopt ``document``.
    """

    def __init__(
        self,
        index: int,
        verb: str,
        cause: BaseException,
        step_status: Optional[list] = None,
        document: Optional[Any] = None,
        document_reset: bool = False,
    ) -> None:
        super().__init__(f"step {index} ({verb}) failed: {type(cause).__name__}: {cause}")
        self.index = index
        self.verb = verb
        self.cause = cause
        self.step_status = step_status
        self.document = document
        self.document_reset = document_reset
