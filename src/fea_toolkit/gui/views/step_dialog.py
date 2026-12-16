"""Edit one recipe step — a modal dialog, mirroring ``AnalysisDialog``.

The Recipe panel's "Step" inspector used to live inline in the dock, which made
the dock too tall beside the Message Log.  This dialog is the same form, moved to
the foreground: it opens for a newly added step (Add) and for an existing one
(double-click / Edit), and returns the edited
:class:`~fea_toolkit.workflow.steps.Step` or ``None`` when cancelled.

It reuses the same building blocks the panel did — :class:`ConfigEditor` for a
dict parameter that declares a ``manifest``, and the same ``Selection`` grammar
(with :class:`SelectionDialog` as a composer) for the scope — so a parameter and
a selection render identically here and anywhere else they are edited.  A step's
parameters are only emitted when they differ from their declared default, the
same "defaults applied at run time, not baked in" rule the panel followed.
"""

import ast
from typing import Any, Optional

from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...model.selection import SELECT_KEYS_HELP, Selection
from ...workflow import STEP_SPECS, Step
from .config_editor import ConfigEditor
from .selection_dialog import SelectionDialog

__all__ = ["StepDialog"]

#: Parameter types edited as a literal in a single field (the panel's
#: ``_from_literal``): a dict/list is data, not prose, so it is parsed on the
#: spot rather than given a bespoke editor.
_LITERAL_TYPES = (dict, list)

#: A verb-specific note shown under the selection field, where the selection's
#: *meaning* differs from "the elements this step acts on".  Most verbs use the
#: selection generically; a handful need the reminder spelled out so a user
#: does not have to read the verb's help to know what the scope does.
_SELECTION_HINTS = {
    "mesh": (
        "Selection = areas held back as loads-only: no shell elements are "
        "created for them, and their loads become edge loads on the "
        "supporting frames.  Empty means every area is meshed."
    ),
    "scale_sections": (
        "Selection = the elements whose assigned sections are softened.  Empty "
        "means every referenced section."
    ),
}

#: Warning shown under the ``lateral_load_type`` picker of a ``pushover`` step
#: while ``mode1`` is selected: the modal result is needed only for that shape,
#: so the reminder is surfaced here rather than as a blanket ``needs`` entry.
_LATERAL_MODE1_WARNING = (
    "mode1 needs a preceding 'modal' step: the push's lateral shape and "
    "best-mode selection come from the modal result.  Add a modal step (its "
    "'Number of modes' is set there) before running — otherwise this step "
    "fails at run time."
)


class StepDialog(QDialog):
    """Edit a step's selection, parameters and optional flag.

    Args:
        step: The step to edit.  For a newly added step, pass a template
            ``Step(verb=...)`` whose parameters fall back to the verb's defaults.
        parent: Optional Qt parent widget.
        model_data: Optional parsed source model; when set, the ``run_static``
            ``cases`` parameter renders as a structured editor seeded from the
            model's own static cases.
        seismic_inputs: Optional :class:`~fea_toolkit.seismic.SeismicInputLibrary`;
            when set, the ``response_spectrum`` ``spectrum`` parameter renders as
            an editable dropdown of the library's spectrum names.
        hidden_params: Optional set of parameter names to omit from the form —
            used for parameters a preset manages itself (e.g. ``modal_case``),
            which remain editable through the Recipe panel's Add-step path.
    """

    def __init__(
        self,
        step: Step,
        parent: Optional[QWidget] = None,
        model_data: Optional[Any] = None,
        seismic_inputs: Optional[Any] = None,
        hidden_params: Optional[set] = None,
    ):
        super().__init__(parent)
        self._verb = step.verb
        self._spec = STEP_SPECS[self._verb]
        #: Parsed source model, when available — lets the ``cases`` editor seed
        #: itself from the model's own static cases.  ``None`` falls back to the
        #: literal dict editor.
        self._model_data = model_data
        #: Seismic-input library, when available — the ``spectrum`` parameter's
        #: dropdown of library spectrum names for a ``response_spectrum`` step.
        self._seismic_inputs = seismic_inputs
        #: Parameter names omitted from the form (and from the edited step).
        self._hidden_params: set = hidden_params or set()
        self._widgets: dict[str, Any] = {}
        #: The value seeded into each parameter field, before any rounding a
        #: spin box applies — returned verbatim when the user leaves it untouched.
        self._originals: dict[str, Any] = {}
        #: The value each float spin box actually holds after seeding (rounded to
        #: its display precision), used to tell an untouched field from an edit.
        self._seeded: dict[str, float] = {}
        #: Param names that must be emitted even when their value equals the
        #: declared default (the SAP2000 story-detection default-on).
        self._force_emit: set[str] = set()
        #: True once the user has *typed* into the editable source-pattern
        #: combo, so typed text matching a row's display label is returned
        #: verbatim rather than mistaken for that row's data.
        self._source_pattern_typed = False
        #: True while a genuine source-pattern commit is in flight — a popup
        #: row has been pressed, or Return pressed in the line edit — so the
        #: ``activated`` signal a real commit emits can be told apart from the
        #: automatic index re-sync the editable combo performs on focus loss
        #: (which also emits ``activated``).
        self._source_pattern_commit_pending = False
        self.setWindowTitle(f"Step — {self._verb}")

        layout = QVBoxLayout(self)
        layout.addWidget(self._build_selection_group(step))
        layout.addWidget(self._build_params_group(step))

        self._optional_box = QCheckBox("Optional — continue if this step fails", self)
        self._optional_box.setChecked(step.optional)
        layout.addWidget(self._optional_box)

        self._error = QLabel("", self)
        self._error.setStyleSheet("color: #b00020;")
        self._error.setWordWrap(True)
        layout.addWidget(self._error)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

        self._validate()

    # ── Selection ────────────────────────────────────────────────────

    def _build_selection_group(self, step: Step) -> QGroupBox:
        """The scope field, with the selection dialog as a composer."""
        group = QGroupBox("Selection", self)
        layout = QVBoxLayout(group)

        row = QHBoxLayout()
        self._selection_field = QLineEdit(self)
        self._selection_field.setText(
            step.selection.to_string() if step.selection is not None else ""
        )
        self._selection_field.setPlaceholderText("empty — the whole model")
        self._selection_field.textChanged.connect(self._validate)
        row.addWidget(self._selection_field, 1)

        compose = QPushButton("\u2026", self)
        compose.setToolTip("Compose the expression in the selection dialog")
        compose.clicked.connect(self._on_compose_selection)
        row.addWidget(compose)
        layout.addLayout(row)

        keys = QLabel(f"Keys: {SELECT_KEYS_HELP}", group)
        keys.setEnabled(False)
        layout.addWidget(keys)

        hint = _SELECTION_HINTS.get(self._verb)
        if hint:
            label = QLabel(hint, group)
            label.setWordWrap(True)
            label.setStyleSheet("color: #555555;")
            layout.addWidget(label)
        return group

    def _on_compose_selection(self) -> None:
        """Open the selection dialog, writing its result back to the field."""
        try:
            current = Selection.from_string(self._selection_field.text())
        except ValueError:
            current = None
        chosen = SelectionDialog.edit(current, self)
        if chosen is not None:
            self._selection_field.setText(chosen.to_string())

    # ── Parameters ───────────────────────────────────────────────────

    def _build_params_group(self, step: Step) -> QGroupBox:
        """One editor per declared parameter, seeded from *step* or its default."""
        group = QGroupBox("Parameters", self)
        form = QFormLayout(group)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._form = form
        for name, spec in self._spec.params.items():
            if name in self._hidden_params:
                continue
            value = step.params.get(name, spec.default)
            self._originals[name] = value
            if name == "cases" and self._verb == "run_static" and self._model_data is not None:
                editor = self._cases_editor(value)
            elif (
                name == "spectrum"
                and self._verb == "response_spectrum"
                and self._seismic_inputs is not None
            ):
                editor = self._spectrum_editor(value)
            elif (
                name == "source_pattern"
                and self._verb == "notional_loads"
                and self._model_data is not None
            ):
                editor = self._source_pattern_editor(value)
            else:
                editor = self._param_editor(spec, value)
            self._widgets[name] = editor
            if name == "detect_stories" and self._model_data is not None:
                # The storey-detection flag is format-aware: ETABS already
                # imports its story table, so the option is pointless there
                # (greyed out); SAP2000 has no table, so it defaults on; SAFE
                # is a foundation model, so it defaults off.
                program = getattr(self._model_data, "program", "SAP2000")
                if program == "ETABS":
                    editor.setChecked(False)
                    editor.setEnabled(False)
                    editor.setToolTip(
                        "Storey levels are already imported from the ETABS story table."
                    )
                elif program == "SAP2000":
                    if name not in step.params:
                        editor.setChecked(True)
                    self._force_emit.add(name)
            if spec.type is float and not spec.choices:
                self._seeded[name] = float(editor.value())
            if spec.manifest is not None:
                form.addRow(editor)  # a collapsible ConfigEditor spans the row
            else:
                form.addRow(spec.label or name, editor)
            if name == "lateral_load_type" and self._verb == "pushover":
                # ``mode1`` pulls its lateral shape (and best-mode selection)
                # from a preceding modal run, so surface that prerequisite right
                # under the distribution picker instead of failing at run time.
                self._lateral_warning = QLabel(_LATERAL_MODE1_WARNING, group)
                self._lateral_warning.setWordWrap(True)
                self._lateral_warning.setStyleSheet("color: #b06000;")
                form.addRow(self._lateral_warning)
                editor.currentTextChanged.connect(self._on_lateral_load_type_changed)
        if self._verb == "response_spectrum":
            source_widget = self._widgets.get("spectrum_source")
            if source_widget is not None:
                source_widget.currentIndexChanged.connect(self._on_spectrum_source_changed)
            self._on_spectrum_source_changed()
        elif self._verb == "pushover":
            self._on_lateral_load_type_changed()
        return group

    def _param_editor(self, spec: Any, value: Any) -> QWidget:
        """A widget for one parameter, with its help as a tooltip."""
        if spec.manifest is not None:
            return ConfigEditor(spec.manifest, value, self, title="Configuration")

        kind = spec.type
        if kind is bool:
            widget = QCheckBox(self)
            widget.setChecked(bool(value))
        elif spec.choices:
            widget = QComboBox(self)
            if spec.allow_none:
                # A None-valued choice parameter needs an explicit "no value"
                # option, else its default (None) cannot be represented and the
                # first choice is silently emitted.  The sentinel sits at index 0.
                widget.addItem("(none)")
            widget.addItems([str(choice) for choice in spec.choices])
            if value is None:
                widget.setCurrentIndex(0)
            else:
                widget.setCurrentText(str(value))
        elif kind is int:
            widget = QSpinBox(self)
            if spec.allow_none:
                widget.setRange(0, 1_000_000)
                widget.setSpecialValueText("all")
                widget.setValue(0 if value is None else int(value))
            else:
                widget.setRange(-1_000_000, 1_000_000)
                widget.setValue(int(value))
        elif kind is float:
            widget = QDoubleSpinBox(self)
            widget.setRange(-1e12, 1e12)
            # More decimals than a solver tolerance ever uses, so a value like
            # ``solver_test_tol=1e-8`` is displayed and read back unchanged
            # (QDoubleSpinBox rounds to the configured precision).
            widget.setDecimals(12)
            widget.setValue(float(value))
        else:
            widget = QLineEdit(self)
            if value is None and getattr(spec, "allow_none", False):
                # A None-valued literal parameter (e.g. the mesh ``joint_shear_panel``
                # envelope) seeds an empty field, not the string ``"None"``.
                widget.setText("")
            else:
                widget.setText(str(value))
            if kind in _LITERAL_TYPES:
                widget.editingFinished.connect(self._validate)
        if spec.help:
            widget.setToolTip(spec.help)
        return widget

    def _spectrum_editor(self, value: Any) -> QWidget:
        """An editable dropdown of the library's spectrum names.

        Editable so it serves both ``spectrum_source`` readings — a picked (or
        typed) library name, and a typed model function name — without a second
        widget that would drift from the verb's single ``spectrum`` parameter.
        """
        widget = QComboBox(self)
        widget.setEditable(True)
        for name in self._seismic_inputs.list_spectra():
            widget.addItem(name)
        if value:
            widget.setCurrentText(str(value))
        widget.setToolTip(self._spec.params["spectrum"].help)
        return widget

    def _source_pattern_editor(self, value: Any) -> QWidget:
        """An editable dropdown of the model's load patterns, annotated with self-weight.

        Index 0 is the merged default (empty ``source_pattern``); each pattern is
        listed with a ``(self-weight)`` suffix when its ``self_weight_factor`` is
        non-zero, so the DEAD/LIVE distinction a notional load cares about is
        visible.  The combo stays editable so a value authored against another
        model (or a typed name) is never silently dropped.
        """
        from ...analysis.case_listing import list_patterns

        widget = QComboBox(self)
        widget.setEditable(True)
        # Never insert a data-less entry: a typed pattern name must stay a
        # *name* (read back via the line edit), not become a dropdown item
        # without an ``itemData`` the value lookup could then misread.
        widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        widget.addItem("(merged — all patterns)", "")
        for name in list_patterns(self._model_data):
            load_pattern = self._model_data.load_patterns.get(name)
            swf = float(getattr(load_pattern, "self_weight_factor", 0.0) or 0.0)
            widget.addItem(f"{name} (self-weight)" if swf != 0.0 else name, name)
        # ``textEdited`` fires only on user keystrokes (not on ``setCurrentIndex``
        # or ``setCurrentText``), so it marks the text as typed.  A genuine
        # commit — a popup row pick, or Return after typing — clears that flag,
        # either through ``activated`` (when the choice changes the index) or,
        # for a Return that lands on the already-selected row, directly in
        # ``_on_source_pattern_return_pressed`` (no ``activated`` fires).  The
        # automatic index re-sync the editable combo performs when its line edit
        # finishes editing *also* emits ``activated``, but with neither a
        # preceding row press nor a Return, so ``_on_source_pattern_activated``
        # ignores it and a typed name survives.  ``currentIndexChanged`` is
        # deliberately not used here: the editable combo re-syncs its index to a
        # matching row as its line edit finishes editing, which would clear a
        # freshly typed name.
        widget.lineEdit().textEdited.connect(self._on_source_pattern_typed)
        widget.lineEdit().returnPressed.connect(self._on_source_pattern_return_pressed)
        widget.lineEdit().editingFinished.connect(self._on_source_pattern_editing_finished)
        widget.view().pressed.connect(self._on_source_pattern_pressed)
        widget.activated.connect(self._on_source_pattern_activated)
        if value:
            index = widget.findData(value)
            if index >= 0:
                widget.setCurrentIndex(index)
            else:
                widget.setCurrentText(str(value))
        else:
            widget.setCurrentIndex(0)
        widget.setToolTip(self._spec.params["source_pattern"].help)
        return widget

    def _on_source_pattern_typed(self, _text: str) -> None:
        """Mark the editable combo's text as typed, not a row selection."""
        self._source_pattern_typed = True
        # A fresh keystroke supersedes any earlier press/Return that never
        # actually committed (e.g. a popup row press that was cancelled).
        self._source_pattern_commit_pending = False

    def _on_source_pattern_return_pressed(self) -> None:
        """Flag a keyboard commit, committing a matching current row immediately.

        A Return that lands on the already-selected row does not change the
        editable combo's index, so no ``activated`` fires and the row's
        canonical ``itemData`` would be lost.  Commit it here: when the typed
        text equals the current row's display label, clear the typed flag so
        the value resolves to that row's data.  An unmatched literal stays
        typed.
        """
        self._source_pattern_commit_pending = True
        widget = self._widgets.get("source_pattern")
        if widget is None:
            return
        index = widget.currentIndex()
        if index >= 0 and widget.itemText(index) == widget.currentText():
            self._source_pattern_typed = False

    def _on_source_pattern_pressed(self, index: Any = None) -> None:
        """Flag a popup row press before ``activated`` fires.

        Connected to the popup view's ``pressed`` signal, which fires only on a
        real mouse press over a row — and also when the user then drags outside
        the popup and releases without selecting anything.  The flag is not
        consumed until ``activated`` fires, so a cancelled press leaves
        ``_source_pattern_typed`` intact.
        """
        if index is not None and index.isValid():
            self._source_pattern_commit_pending = True

    def _on_source_pattern_activated(self, _index: int) -> None:
        """Clear the typed flag when a genuine commit lands.

        ``activated`` is emitted both by a real commit (a picked popup row, or
        a Return that changes the index) and by the automatic index re-sync the
        editable combo performs when its line edit finishes editing.  Only the
        former is preceded by a row press or a Return — recorded in
        ``_source_pattern_commit_pending`` — so the re-sync leaves a typed name
        alone.  (A Return landing on the already-selected row emits no
        ``activated``; ``_on_source_pattern_return_pressed`` commits it
        directly.)
        """
        if self._source_pattern_commit_pending:
            self._source_pattern_commit_pending = False
            self._source_pattern_typed = False

    def _on_source_pattern_editing_finished(self) -> None:
        """Drop a pending commit once the line edit finishes editing.

        Runs after the combo's own ``editingFinished`` handling (and therefore
        after ``activated``), so it only clears a flag that no commit consumed —
        e.g. a Return that did not land on a matching row.
        """
        self._source_pattern_commit_pending = False

    def _source_pattern_value(self, widget: QComboBox) -> str:
        """The raw pattern name behind a (possibly annotated) dropdown entry.

        Reads the *selected* row's ``itemData`` rather than searching by label,
        so duplicated labels resolve to the row the user actually picked.  Text
        the user *typed* into the editable field is returned verbatim — even
        when it happens to equal a row's display label — so a name authored
        against another model is never silently dropped.  The merged default's
        empty ``itemData`` is preserved as ``""`` rather than falling back to
        its label.
        """
        if self._source_pattern_typed:
            return widget.currentText()
        index = widget.currentIndex()
        if index >= 0 and widget.itemText(index) == widget.currentText():
            data = widget.itemData(index)
            if data is not None:
                return data
        return widget.currentText()

    def _set_param_visible(self, name: str, visible: bool) -> None:
        """Show or hide a parameter row (its label and field together)."""
        widget = self._widgets.get(name)
        if widget is None:
            return
        label = self._form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)
        widget.setVisible(visible)

    def _active_param_names(self) -> set[str]:
        """Parameter names active for the selected spectrum source.

        The ``response_spectrum`` verb reads ``spectrum`` only for the
        ``"model"``/``"library"`` sources and ``T_spec``/``Sa_spec`` only for
        ``"explicit"``; every other verb keeps all of its parameters active.
        Hidden parameters (the ``modal_case`` preset) are already absent from
        :attr:`_widgets`.
        """
        if self._verb != "response_spectrum":
            return set(self._widgets)
        source_widget = self._widgets.get("spectrum_source")
        source = source_widget.currentText() if source_widget is not None else "explicit"
        # Every displayed parameter stays active except the three spectrum
        # fields that are source-specific; the selected source adds back the
        # one(s) it actually reads.  This keeps common settings (direction,
        # damping, n_modes, force recording, …) from being dropped from the
        # edited step when the source changes.
        active = set(self._widgets) - {"spectrum", "T_spec", "Sa_spec"}
        if source in ("model", "library"):
            active.add("spectrum")
        elif source == "explicit":
            active.update(("T_spec", "Sa_spec"))
        return active

    def _on_spectrum_source_changed(self, _index: int = 0) -> None:
        """Show only the fields the selected spectrum source reads."""
        source = self._widgets["spectrum_source"].currentText()
        self._set_param_visible("spectrum", source in ("model", "library"))
        self._set_param_visible("T_spec", source == "explicit")
        self._set_param_visible("Sa_spec", source == "explicit")
        # Re-gate OK: an error in a field this source just hid must not keep the
        # dialog disabled.  Skipped during construction (the button box does not
        # exist yet); the final ``_validate()`` call covers that initial state.
        if hasattr(self, "_buttons"):
            self._validate()

    def _on_lateral_load_type_changed(self, *_args: Any) -> None:
        """Show the mode1 modal-prerequisite warning only for the ``mode1`` shape."""
        widget = self._widgets.get("lateral_load_type")
        text = widget.currentText() if widget is not None else ""
        self._lateral_warning.setVisible(text == "mode1")

    def _cases_editor(self, value: Any) -> QWidget:
        """A structured cases picker seeded from the model's own static cases."""
        from ...analysis.case_listing import list_static_cases
        from .cases_editor import CasesEditor

        static_cases = list_static_cases(self._model_data)
        editor = CasesEditor(static_cases, value or None, self)
        editor.setToolTip(self._spec.params["cases"].help)
        if editor._list is not None:
            editor._list.itemChanged.connect(self._validate)
        return editor

    def _param_value(self, name: str) -> Any:
        """Read one parameter back from its widget."""
        spec = self._spec.params[name]
        if spec.manifest is not None:
            return self._widgets[name].value()
        if name == "cases" and self._verb == "run_static" and self._model_data is not None:
            return self._widgets[name].value()
        widget = self._widgets[name]
        if (
            name == "spectrum"
            and self._verb == "response_spectrum"
            and isinstance(widget, QComboBox)
        ):
            return widget.currentText()
        if (
            name == "source_pattern"
            and self._verb == "notional_loads"
            and isinstance(widget, QComboBox)
        ):
            return self._source_pattern_value(widget)
        if spec.type is bool:
            return bool(widget.isChecked())
        if spec.choices:
            if spec.allow_none:
                return (
                    None if widget.currentIndex() == 0 else spec.choices[widget.currentIndex() - 1]
                )
            return spec.choices[widget.currentIndex()]
        if spec.type is int:
            if spec.allow_none and widget.value() == 0:
                return None
            return int(widget.value())
        if spec.type is float:
            current = float(widget.value())
            # The spin box rounds a value to its display precision, so an
            # untouched field reads back as that rounded value.  Return the
            # original instead, so toggling an unrelated field (e.g. the
            # optional flag) cannot silently lose decimal places.
            if current == self._seeded[name]:
                return self._originals[name]
            return current
        if spec.type is str:
            return widget.text()
        return self._literal_value(name)

    def _literal_value(self, name: str) -> Any:
        """Parse a free-form dict/list field, refusing text that will not parse.

        An ``allow_none`` parameter left blank (or written ``None``) reads back
        as ``None`` — its declared default — rather than a parse error.
        """
        spec = self._spec.params[name]
        text = self._widgets[name].text()
        if spec.allow_none and not text.strip():
            return None
        try:
            parsed = ast.literal_eval(text)
        except (ValueError, SyntaxError) as exc:
            raise ValueError(f"expected a {spec.type.__name__} literal, got {text!r}") from exc
        if parsed is None and spec.allow_none:
            return None
        if not isinstance(parsed, spec.type):
            raise ValueError(f"expected a {spec.type.__name__}, got {type(parsed).__name__}")
        return parsed

    # ── Validation & result ──────────────────────────────────────────

    def _validate(self) -> None:
        """Gate OK on a parseable selection and parseable literal parameters."""
        errors: list[str] = []
        text = self._selection_field.text()
        if text.strip():
            try:
                Selection.from_string(text)
            except ValueError as exc:
                errors.append(f"selection: {exc}")
        active = self._active_param_names()
        for name, spec in self._spec.params.items():
            if name not in self._widgets or name not in active:
                continue
            if (
                spec.manifest is None
                and spec.type in _LITERAL_TYPES
                and isinstance(self._widgets[name], QLineEdit)
            ):
                try:
                    self._literal_value(name)
                    self._widgets[name].setStyleSheet("")
                except ValueError as exc:
                    errors.append(f"{name}: {exc}")
                    self._widgets[name].setStyleSheet("color: #b00020;")
        # A ``run_static`` cases editor with no checked case must not fall back
        # to the "solve all" sentinel — reject it before OK is enabled.
        if self._verb == "run_static" and self._model_data is not None:
            from .cases_editor import CasesEditor

            cases_widget = self._widgets.get("cases")
            if isinstance(cases_widget, CasesEditor):
                if cases_widget.has_selection():
                    cases_widget.setStyleSheet("")
                else:
                    errors.append("cases: select at least one case to solve")
                    cases_widget.setStyleSheet("color: #b00020;")
        self._error.setText("\n".join(errors))
        ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(not errors)

    def edited_step(self) -> Step:
        """The edited step, with only the parameters that differ from defaults."""
        text = self._selection_field.text()
        selection = Selection.from_string(text) if text.strip() else None
        params: dict[str, Any] = {}
        active = self._active_param_names()
        for name, spec in self._spec.params.items():
            if name not in self._widgets or name not in active:
                continue
            value = self._param_value(name)
            if value != spec.default or name in self._force_emit:
                params[name] = value
        return Step(
            verb=self._verb,
            selection=selection,
            params=params,
            optional=self._optional_box.isChecked(),
        )

    # ── Entry point ──────────────────────────────────────────────────

    @staticmethod
    def edit(
        step: Step,
        parent: Optional[Any] = None,
        model_data: Optional[Any] = None,
        seismic_inputs: Optional[Any] = None,
        hidden_params: Optional[set] = None,
    ) -> Optional[Step]:
        """Run the dialog modally and return the edited step, or ``None``.

        Args:
            step: The step to edit.
            parent: Optional Qt parent widget.
            model_data: Optional parsed source model, used to seed the
                ``run_static`` cases editor from the model's own static cases.
            seismic_inputs: Optional seismic-input library, used to populate the
                ``response_spectrum`` ``spectrum`` dropdown.
            hidden_params: Optional set of parameter names to omit from the form.

        Returns:
            The edited :class:`~fea_toolkit.workflow.steps.Step`, or ``None``
            when the dialog is cancelled.
        """
        dialog = StepDialog(step, parent, model_data, seismic_inputs, hidden_params)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.edited_step()
