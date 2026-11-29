"""Unit tests for :class:`ResultsPresenter` — the Qt-free results fan-out.

The presenter writes to a :class:`ViewRegistry` and reports side effects (log
lines, view switches, animation state) through injected callbacks, so it is
testable without a running GUI — or the ``[gui]`` extra, which the module never
imports.
"""

from types import SimpleNamespace

from fea_toolkit.gui.controllers.results_presenter import ResultsPresenter
from fea_toolkit.gui.controllers.view_registry import (
    TABLE,
    View,
    ViewRegistry,
    _case_of,
    _case_view_name,
    _table_key,
)


class _FakeTable:
    def __init__(self, title: str):
        self.title = title


class _Log:
    def __init__(self):
        self.lines = []

    def __call__(self, message: str, level: str = "info") -> None:
        self.lines.append((level, message))


def _presenter(session, log, shown):
    return ResultsPresenter(
        session=session,
        log=log,
        show_view=shown.append,
        show_model=lambda model, **kw: None,
        nld_step_frames=lambda payload: ({}, []),
        frames={},
        times={},
        on_animatability_changed=lambda: None,
    )


# ── View-key helpers ────────────────────────────────────────────


def test_table_key():
    assert _table_key("Modal") == "table:modal"
    assert _table_key("Response Spectrum") == "table:response-spectrum"


def test_case_view_name_qualifies_combination():
    assert _case_view_name("DEAD", {"group": "DEAD"}) == "DEAD"
    assert _case_view_name("DEAD", {"group": "Comb1"}) == "DEAD (Comb1)"
    assert _case_view_name("DEAD", None) == "DEAD"


def test_case_of_reads_the_view_case_field():
    results = View(
        key="results:results.npz:DEAD", name="DEAD", kind="results", source="", case="DEAD"
    )
    table = View(key="table:modal", name="Modal", kind="table", source="")
    assert _case_of(results) == "DEAD"
    assert _case_of(table) == ""
    assert _case_of(None) == ""


# ── Tables and figures ──────────────────────────────────────────


def test_show_table_result_registers_and_shows():
    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    presenter.show_table_result("Checks", _FakeTable("Check findings"))

    view = session.views.get(_table_key("Checks"))
    assert view is not None
    assert view.kind == TABLE
    assert view.name == "Check findings"
    assert shown == [view]
    assert ("info", "Added table view: Check findings.") in log.lines


def test_show_table_result_none_is_a_warning():
    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    presenter.show_table_result("Checks", None)

    assert shown == []
    assert ("warn", "Checks: nothing to show.") in log.lines


def test_a_repeat_non_accumulating_table_replaces():
    """A table that does not opt into ``accumulate`` still replaces by key."""
    from fea_toolkit.workflow.steps import Table

    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    presenter.show_table_result("Checks", Table(title="Checks", columns=("a",), rows=(("1",),)))
    presenter.show_table_result("Checks", Table(title="Checks", columns=("a",), rows=(("2",),)))

    assert session.views.table(_table_key("Checks")).rows == (("2",),)


def test_an_accumulating_table_upserts_rows_by_first_column():
    """A second run's rows join the existing summary instead of overwriting it."""
    from fea_toolkit.workflow.steps import Table

    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    def summary(*analyses):
        return Table(
            title="Load/reaction summary",
            columns=("Analysis", "Type"),
            rows=tuple((analysis, "Static") for analysis in analyses),
            accumulate=True,
        )

    presenter.show_table_result("Load/reaction summary", summary("DEAD"))
    presenter.show_table_result("Load/reaction summary", summary("WIND"))

    table = session.views.table(_table_key("Load/reaction summary"))
    assert table.rows == (("DEAD", "Static"), ("WIND", "Static"))
    assert ("info", "Updated table view: Load/reaction summary (2 row(s)).") in log.lines

    # A re-run of an analysis already present refreshes its row in place, so the
    # table never carries a duplicate ``DEAD``.
    presenter.show_table_result("Load/reaction summary", summary("DEAD"))
    table = session.views.table(_table_key("Load/reaction summary"))
    assert table.rows == (("DEAD", "Static"), ("WIND", "Static"))
    assert len(table.rows) == 2


def test_an_accumulating_table_with_mismatched_columns_replaces():
    """A schema change is a fresh table, not a merge of incompatible columns."""
    from fea_toolkit.workflow.steps import Table

    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    presenter.show_table_result(
        "Load/reaction summary",
        Table(
            title="Load/reaction summary", columns=("Analysis",), rows=(("DEAD",),), accumulate=True
        ),
    )
    presenter.show_table_result(
        "Load/reaction summary",
        Table(
            title="Load/reaction summary",
            columns=("Analysis", "Type"),
            rows=(("WIND", "Static"),),
            accumulate=True,
        ),
    )

    table = session.views.table(_table_key("Load/reaction summary"))
    assert table.columns == ("Analysis", "Type")
    assert table.rows == (("WIND", "Static"),)


def test_show_figure_result_registers_and_shows():
    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)
    figure = object()

    presenter.show_figure_result("IDA curve", figure)

    view = session.views.get("figure:ida-curve")
    assert view is not None
    assert shown == [view]
    assert ("info", "Added figure view: IDA curve.") in log.lines


def test_show_results_archive_empty_returns_no_cases():
    session = SimpleNamespace(views=ViewRegistry(), store=None)
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)

    assert presenter.show_results_archive("Static", {}) == []
    assert shown == []


def test_open_results_namespaces_keys_by_archive():
    session = SimpleNamespace(views=ViewRegistry(), store=None, hidden_elem_ids=set())
    log = _Log()
    shown = []
    presenter = _presenter(session, log, shown)
    archive = {"static_case_labels": ["DEAD"]}

    presenter.open_results("a.npz", archive)
    presenter.open_results("b.npz", archive)

    assert session.views.get("results:a.npz:DEAD") is not None
    assert session.views.get("results:b.npz:DEAD") is not None
    assert _case_of(session.views.get("results:a.npz:DEAD")) == "DEAD"
