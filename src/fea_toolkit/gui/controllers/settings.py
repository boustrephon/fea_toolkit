"""Display settings for the desktop GUI, persisted beside the interaction policy.

The interaction policy (:mod:`fea_toolkit.gui.controllers.interaction`) owns the
top-level keys of ``~/.config/fea_toolkit/gui.json``.  This module extends that
**same file** with a ``display`` section for the viewport's quality knobs --
shell opacity, element shrink, and the deformed-shape / force-diagram scales --
so a user's preferred look survives a restart.  Other sections sit beside it,
each with its own owner: ``recent`` (``controllers.recent_files``), ``opensees``
(:func:`load_opensees_setting`), ``theme`` (:func:`load_theme_settings`), and
``analysis`` (:func:`load_analysis_config`).

The file stays flat: the interaction keys live at the top level (exactly as
``docs/gui.md`` documents them) and the display knobs live under one ``display``
object::

    {"preset": "click_drag", "display": {"shrink": 0.9, "shell_opacity": 0.7},
     "recent": {"count": 8, "paths": []}}

A pre-existing settings file keeps working because :func:`load_policy` is never
asked to parse the ``display`` (or any other owned) key -- :func:`load_gui_settings`
strips them before delegating.  Anything not understood is reported back for the
message log rather than silently dropped, the same contract ``resolve_policy``
keeps.
"""

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional, Union

from ._atomic import atomic_write_text
from .interaction import (
    default_config_path,
    resolve_policy,
)

if TYPE_CHECKING:
    from .interaction import InteractionPolicy

__all__ = [
    "DISPLAY_DEFAULTS",
    "DISPLAY_FIELDS",
    "RESTRAINT_STYLES",
    "THEME_DEFAULTS",
    "THEME_FIELDS",
    "TOOLBAR_STYLES",
    "DisplaySettings",
    "ThemeSettings",
    "load_analysis_config",
    "load_gui_settings",
    "load_opensees_setting",
    "load_report_geometry",
    "load_report_quantity",
    "load_theme_settings",
    "load_window_state",
    "resolve_display",
    "resolve_theme",
    "save_analysis_config",
    "save_display_settings",
    "save_report_geometry",
    "save_report_quantity",
    "save_window_state",
    "theme_stylesheet",
]

#: JSON keys a ``display`` section may carry, mirroring the toolbar knobs.
_DISPLAY_NUMERIC_FIELDS = ("shell_opacity", "shrink", "deformed_scale", "force_scale", "load_scale")

#: Inclusive range each numeric knob may take, mirroring the toolbar spin boxes
#: in ``main_window`` (kept here, Qt-free, so :func:`resolve_display` can reject
#: out-of-range values without importing the widget).
_DISPLAY_RANGES = {
    "shell_opacity": (0.05, 1.0),
    "shrink": (0.5, 1.0),
    "deformed_scale": (0.1, 1000.0),
    "force_scale": (0.1, 1000.0),
    "load_scale": (0.1, 1000.0),
}

#: Support-symbol styles ``restraint_style`` may name.
RESTRAINT_STYLES = ("block", "arrow", "standard")

#: Spring-glyph styles ``spring_style`` may name (``"coil"`` is the default).
SPRING_STYLES = ("coil", "box")

#: Extruded-frame detail levels ``extruded_detail`` may name.
EXTRUDED_DETAILS = ("plates", "solid")

#: Area-load glyph styles ``load_area_style`` may name.
AREA_LOAD_STYLES = ("arrows", "extrusion")

#: Toolbar button styles ``toolbar_style`` may name — icons (the default) or
#: language-specific text labels (the alternative).  Applied to the Main and
#: View toolbars by ``main_window._apply_toolbar_style``.
TOOLBAR_STYLES = ("icons", "text")

#: Every field a ``theme`` section may name.
THEME_FIELDS = frozenset({"panel_colour"})

#: Every field a ``display`` section may name (the numeric knobs, the
#: force/shell quantity labels, the restraint style, the extruded-frame
#: toggle / detail, the element-visibility toggles, and the single/quad
#: layout toggle).
DISPLAY_FIELDS = frozenset(
    (
        *_DISPLAY_NUMERIC_FIELDS,
        "force_quantity",
        "shell_quantity",
        "restraint_style",
        "spring_style",
        "show_extruded",
        "extruded_detail",
        "show_nodes",
        "show_frames",
        "show_shells",
        "show_links",
        "show_springs",
        "show_restraints",
        "show_loads",
        "load_source",
        "load_area_style",
        "show_load_colours",
        "show_load_values",
        "single_view",
        "toolbar_style",
        "language",
    )
)

#: Boolean display toggles (geometry defaults on; load overlays default off).
_DISPLAY_BOOL_FIELDS = (
    "show_nodes",
    "show_frames",
    "show_shells",
    "show_links",
    "show_springs",
    "show_restraints",
    "show_loads",
    "show_load_colours",
    "show_load_values",
    "single_view",
)


@dataclass(frozen=True)
class DisplaySettings:
    """The resolved viewport display knobs.

    Defaults match the GUI's out-of-the-box toolbar values (``main_window``).

    Attributes:
        shell_opacity: Opacity of area elements, 0.05–1.0.
        shrink: Fraction of full size elements are drawn at, 0.5–1.0.
        deformed_scale: Deformed-shape size as % of the model diagonal, 0.1–1000.0.
        force_scale: Force-diagram size as % of the model diagonal, 0.1–1000.0.
        load_scale: Applied-load glyph size as % of the model diagonal, 0.1–1000.0.
        force_quantity: SAP local-DOF label for the drawn end-force component
            (a key of :data:`fea_toolkit.model.sap_data.FORCE_QUANTITY_LABELS`).
        shell_quantity: Shell resultant label for the drawn area overlay (a key
            of :data:`fea_toolkit.model.sap_data.SHELL_FORCE_QUANTITY_LABELS`).
        restraint_style: Support-symbol style — ``"block"`` (plates and discs,
            the default), ``"arrow"`` (arrows and curls), or ``"standard"`` (the
            textbook fixed/pin/roller symbols).
        show_extruded: Draw each frame as an extruded solid (its cross-section
            swept along the member) in addition to the line skeleton.
        extruded_detail: How an extruded frame is drawn — ``"plates"`` (the
            efficient open-surface representation) or ``"solid"`` (the closed
            perimeter with end caps).
        show_nodes: Draw node markers.
        show_frames: Draw the frame line skeleton.
        show_shells: Draw area elements.
        show_links: Draw link (connection / isolator) elements as oriented
            boxes sized from their directional stiffnesses.
        show_springs: Draw soil/foundation support springs as support glyphs
            sized from their directional stiffnesses.
        spring_style: Spring glyph — ``"coil"`` (the default) or ``"box"``.
        show_restraints: Draw support symbols.
        show_loads: Draw applied-load glyphs (flags and arrows).
        load_source: Name of the load source drawn when ``show_loads`` is on —
            a pattern, static case or combination name, or ``""`` for the
            default (the first case).
        load_area_style: How an area pressure is drawn — ``"arrows"`` (a grid
            of arrows over the face) or ``"extrusion"`` (a one-sided prism).
        show_load_colours: Colour each area element by its shell-face pressure.
        show_load_values: Annotate each applied-load glyph with its magnitude
            and unit (only while ``show_loads`` is on).
        single_view: Show one viewport (the active view) rather than the
            2×2 grid of four — the desktop app's single/quad layout.
        toolbar_style: How toolbar buttons are drawn — ``"icons"`` (icon-only,
            the default, with the label as hover text) or ``"text"`` (the
            language-specific text label).
        language: Interface language code (a key of
            :data:`fea_toolkit.i18n.LANGUAGES`), e.g. ``"en"``, ``"es"``,
            ``"zh-Hant-HK"`` or ``"zh-Hans-CN"``.
    """

    shell_opacity: float = 0.7
    shrink: float = 1.0
    deformed_scale: float = 10.0
    force_scale: float = 10.0
    load_scale: float = 10.0
    force_quantity: str = "M3"
    shell_quantity: str = "Nxy"
    restraint_style: str = "block"
    spring_style: str = "coil"
    show_extruded: bool = False
    extruded_detail: str = "plates"
    show_nodes: bool = True
    show_frames: bool = True
    show_shells: bool = True
    show_links: bool = True
    show_springs: bool = True
    show_restraints: bool = True
    show_loads: bool = False
    load_source: str = ""
    load_area_style: str = "arrows"
    show_load_colours: bool = False
    show_load_values: bool = False
    single_view: bool = True
    toolbar_style: str = "icons"
    language: str = "en"


#: The defaults, as a reusable constant (callers may ``replace`` over it).
DISPLAY_DEFAULTS = DisplaySettings()


@dataclass(frozen=True)
class ThemeSettings:
    """The resolved window-theme knobs (the ``theme`` section).

    Attributes:
        panel_colour: A Qt-recognisable colour name or ``#rrggbb`` string used
            to tint the dock panels' title bars, or ``""`` for the platform
            default.  Not a colour whitelist here: Qt resolves the string, and
            an invalid colour is reported and ignored at apply time.
    """

    panel_colour: str = ""


#: The theme defaults, as a reusable constant.
THEME_DEFAULTS = ThemeSettings()


def resolve_display(config: Any = None) -> "tuple[DisplaySettings, list[str]]":
    """Resolve a ``display`` mapping into a :class:`DisplaySettings`.

    Args:
        config: The ``display`` section of the settings file, e.g.
            ``{"shrink": 0.9, "shell_opacity": 0.7}``.

    Returns:
        ``(settings, notes)``.  *notes* explains anything ignored or rejected,
        for the message log; it is empty when the section was fully understood.
    """
    if config is not None and not isinstance(config, dict):
        return DISPLAY_DEFAULTS, [
            f"display section must be a JSON object, not {type(config).__name__}"
        ]
    settings = dict(config or {})
    notes: list[str] = []

    for key in sorted(set(settings) - DISPLAY_FIELDS):
        notes.append(f"ignoring unknown display setting {key!r}")

    overrides: dict[str, Any] = {}
    for key in _DISPLAY_NUMERIC_FIELDS:
        if key in settings:
            try:
                value = float(settings[key])
                if not math.isfinite(value):
                    raise ValueError(f"{value!r} is not finite")
                low, high = _DISPLAY_RANGES[key]
                if not low <= value <= high:
                    raise ValueError(f"{value!r} is outside {low}\u2013{high}")
                overrides[key] = value
            except (TypeError, ValueError) as exc:
                notes.append(f"display setting {key!r} rejected ({exc}); using default")

    if "force_quantity" in settings:
        label = str(settings["force_quantity"])
        from ...model.sap_data import FORCE_QUANTITY_LABELS

        if label not in FORCE_QUANTITY_LABELS:
            notes.append(
                f"display setting 'force_quantity' {label!r} is not a known force "
                f"component; using {DISPLAY_DEFAULTS.force_quantity!r}"
            )
        else:
            overrides["force_quantity"] = label

    if "shell_quantity" in settings:
        label = str(settings["shell_quantity"])
        from ...model.sap_data import SHELL_FORCE_QUANTITY_LABELS

        if label not in SHELL_FORCE_QUANTITY_LABELS:
            notes.append(
                f"display setting 'shell_quantity' {label!r} is not a known shell "
                f"resultant; using {DISPLAY_DEFAULTS.shell_quantity!r}"
            )
        else:
            overrides["shell_quantity"] = label

    if "restraint_style" in settings:
        style = str(settings["restraint_style"])
        if style not in RESTRAINT_STYLES:
            notes.append(
                f"display setting 'restraint_style' {style!r} is not one of "
                f"{RESTRAINT_STYLES}; using {DISPLAY_DEFAULTS.restraint_style!r}"
            )
        else:
            overrides["restraint_style"] = style

    if "spring_style" in settings:
        style = str(settings["spring_style"])
        if style not in SPRING_STYLES:
            notes.append(
                f"display setting 'spring_style' {style!r} is not one of "
                f"{SPRING_STYLES}; using {DISPLAY_DEFAULTS.spring_style!r}"
            )
        else:
            overrides["spring_style"] = style

    if "toolbar_style" in settings:
        style = str(settings["toolbar_style"])
        if style not in TOOLBAR_STYLES:
            notes.append(
                f"display setting 'toolbar_style' {style!r} is not one of "
                f"{TOOLBAR_STYLES}; using {DISPLAY_DEFAULTS.toolbar_style!r}"
            )
        else:
            overrides["toolbar_style"] = style

    if "language" in settings:
        from ...i18n import LANGUAGES

        lang = str(settings["language"])
        codes = {code for code, _name in LANGUAGES}
        if lang not in codes:
            notes.append(
                f"display setting 'language' {lang!r} is not one of "
                f"{sorted(codes)}; using {DISPLAY_DEFAULTS.language!r}"
            )
        else:
            overrides["language"] = lang

    if "show_extruded" in settings:
        value = settings["show_extruded"]
        if not isinstance(value, bool):
            notes.append(
                f"display setting 'show_extruded' {value!r} is not a boolean; "
                f"using {DISPLAY_DEFAULTS.show_extruded!r}"
            )
        else:
            overrides["show_extruded"] = value

    if "extruded_detail" in settings:
        detail = str(settings["extruded_detail"])
        if detail not in EXTRUDED_DETAILS:
            notes.append(
                f"display setting 'extruded_detail' {detail!r} is not one of "
                f"{EXTRUDED_DETAILS}; using {DISPLAY_DEFAULTS.extruded_detail!r}"
            )
        else:
            overrides["extruded_detail"] = detail

    if "load_area_style" in settings:
        style = str(settings["load_area_style"])
        if style not in AREA_LOAD_STYLES:
            notes.append(
                f"display setting 'load_area_style' {style!r} is not one of "
                f"{AREA_LOAD_STYLES}; using {DISPLAY_DEFAULTS.load_area_style!r}"
            )
        else:
            overrides["load_area_style"] = style

    if "load_source" in settings:
        # A free-form name (pattern / case / combination); the valid set depends
        # on the model, so it is validated against the model at display time, not
        # here.
        overrides["load_source"] = str(settings["load_source"])

    for key in _DISPLAY_BOOL_FIELDS:
        if key in settings:
            value = settings[key]
            if not isinstance(value, bool):
                notes.append(
                    f"display setting {key!r} {value!r} is not a boolean; "
                    f"using {getattr(DISPLAY_DEFAULTS, key)!r}"
                )
            else:
                overrides[key] = value

    if not overrides:
        return DISPLAY_DEFAULTS, notes
    try:
        return replace(DISPLAY_DEFAULTS, **overrides), notes
    except (TypeError, ValueError) as exc:
        notes.append(f"display settings rejected ({exc}); using defaults")
        return DISPLAY_DEFAULTS, notes


def load_gui_settings(
    path: Optional[Union[str, Path]] = None,
) -> "tuple[InteractionPolicy, DisplaySettings, list[str]]":
    """Load both the interaction policy and the display settings from one file.

    A missing file yields the defaults for both.  A file that cannot be read,
    parsed or contains unrecognised keys yields the defaults *with* a note, so a
    typo shows up in the message log instead of silently doing nothing.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        ``(policy, display, notes)``.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        policy, _notes = resolve_policy(None)
        return policy, DISPLAY_DEFAULTS, []

    try:
        data: Any = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        policy, notes = resolve_policy(None)
        return policy, DISPLAY_DEFAULTS, [f"could not read {target}: {exc}", *notes]

    if not isinstance(data, dict):
        policy, notes = resolve_policy(None)
        return policy, DISPLAY_DEFAULTS, [f"{target} must contain a JSON object", *notes]

    # Every non-interaction section is stripped before the interaction resolver
    # sees the file, so an owned key never surfaces as "ignoring unknown
    # interaction setting '<section>'" — each section has its own reader.
    # ``display`` belongs to :func:`resolve_display`, ``opensees`` to
    # :func:`load_opensees_setting`, ``theme`` to :func:`load_theme_settings`,
    # ``report`` to :func:`load_report_geometry`, and ``recent`` to
    # :mod:`fea_toolkit.gui.controllers.recent_files`.
    interaction_data = {
        key: value
        for key, value in data.items()
        if key not in ("display", "opensees", "theme", "report", "recent", "analysis", "window")
    }
    policy, policy_notes = resolve_policy(interaction_data)
    policy_notes = [f"{target}: {note}" for note in policy_notes]
    display, display_notes = resolve_display(data.get("display"))
    display_notes = [f"{target}: {note}" for note in display_notes]

    return policy, display, [*policy_notes, *display_notes]


def load_opensees_setting(path: Optional[Union[str, Path]] = None) -> Optional[str]:
    """Read the configured OpenSees interpreter from the settings file.

    The ``opensees`` section names the Python interpreter that runs analysis
    out-of-process in the "separate" build — e.g.
    ``{"opensees": {"python": "/path/to/venv/bin/python"}}``.  ``None`` means
    "not configured": the solver then falls back to the
    ``FEA_TOOLKIT_OPENSEES_PYTHON`` environment variable and auto-detection
    (see :mod:`fea_toolkit.opensees.runtime`).

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        The configured interpreter path, or ``None`` when the file is missing,
        malformed, or carries no ``opensees.python`` string.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    section = data.get("opensees")
    if not isinstance(section, dict):
        return None
    value = section.get("python")
    return value if isinstance(value, str) and value else None


def resolve_theme(config: Any = None) -> "tuple[ThemeSettings, list[str]]":
    """Resolve a ``theme`` mapping into a :class:`ThemeSettings`.

    Args:
        config: The ``theme`` section of the settings file, e.g.
            ``{"panel_colour": "#3a3f44"}``.

    Returns:
        ``(settings, notes)``.  *notes* explains anything ignored or rejected,
        for the message log; empty when the section was fully understood.
    """
    if config is not None and not isinstance(config, dict):
        return THEME_DEFAULTS, [f"theme section must be a JSON object, not {type(config).__name__}"]
    settings = dict(config or {})
    notes: list[str] = []
    for key in sorted(set(settings) - THEME_FIELDS):
        notes.append(f"ignoring unknown theme setting {key!r}")

    colour = settings.get("panel_colour", "")
    if not isinstance(colour, str):
        notes.append(f"theme setting 'panel_colour' {colour!r} is not a string; using default")
        colour = ""
    else:
        colour = colour.strip()

    return ThemeSettings(panel_colour=colour), notes


def theme_stylesheet(theme: ThemeSettings) -> str:
    """Return the QSS applied for *theme*, or ``""`` for the platform default.

    One style-sheet string, so the panel colour is a single setting with a
    single application point.  The colour is emitted verbatim: Qt resolves it,
    and an invalid value (rejected at apply time) yields no styling.
    """
    if not theme.panel_colour:
        return ""
    return f"QDockWidget::title {{ background: {theme.panel_colour}; padding: 3px 6px;}}"


def load_theme_settings(
    path: Optional[Union[str, Path]] = None,
) -> "tuple[ThemeSettings, list[str]]":
    """Read the ``theme`` section from the settings file.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        ``(theme, notes)``; defaults when the file is missing or malformed.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return THEME_DEFAULTS, []
    try:
        data: Any = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return THEME_DEFAULTS, [f"could not read {target}: {exc}"]
    if not isinstance(data, dict):
        return THEME_DEFAULTS, [f"{target} must contain a JSON object"]
    theme, notes = resolve_theme(data.get("theme"))
    return theme, [f"{target}: {note}" for note in notes]


def _load_report_value(path: Optional[Union[str, Path]], key: str) -> str:
    """The string stored under ``report.<key>``, or ``""`` when absent.

    Shared by :func:`load_report_geometry` and :func:`load_report_quantity`.
    A missing file, malformed JSON, a non-object ``report`` section, or a
    non-string value all read as ``""`` (the dialog's "no saved value" signal).
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return ""
    try:
        data = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    section = data.get("report")
    if not isinstance(section, dict):
        return ""
    value = section.get(key)
    return value if isinstance(value, str) else ""


def _save_report_value(
    path: Optional[Union[str, Path]],
    key: str,
    value: str,
    what: str,
) -> list[str]:
    """Write *value* under ``report.<key>``, preserving every other key/section.

    *what* names the setting in any error note (``"report geometry"`` /
    ``"report quantity"``).  Reads the existing file (if any), replaces only
    ``report.<key>``, and writes it back — so interaction keys and every other
    owned section survive unchanged.  A missing file is created.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    data: dict = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            return [f"could not read {target}: {exc}; {what} not saved"]
        if not isinstance(loaded, dict):
            return [f"{target} must contain a JSON object; {what} not saved"]
        data = loaded

    report = data.get("report")
    if not isinstance(report, dict):
        report = {}
    report[key] = value
    data["report"] = report
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_text(target, payload)
    except OSError as exc:
        return [f"could not write {target}: {exc}; {what} not saved"]
    return []


def load_report_geometry(path: Optional[Union[str, Path]] = None) -> str:
    """The saved object-report dialog geometry (hex-encoded ``QByteArray``), or ``""``.

    The dialog's ``saveGeometry()`` hex lives under the ``report`` section's
    ``geometry`` key, mirroring how ``display`` / ``theme`` / ``recent`` own
    their sections.  An empty string means "no saved geometry" — the dialog
    falls back to its default size and lets the window manager place it.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        The hex geometry string, or ``""`` when the file is missing, malformed,
        or carries no ``report.geometry`` string.
    """
    return _load_report_value(path, "geometry")


def load_report_quantity(path: Optional[Union[str, Path]] = None) -> str:
    """The saved object-report diagram quantity key (e.g. ``"my"``), or ``""``.

    The selected diagram component's schema key lives under the ``report``
    section's ``quantity`` key, beside ``geometry``.  An empty string means
    "no saved quantity" — the dialog falls back to its ``"mz"`` default.  The
    dialog validates the returned key against its quantity options; this reader
    only guarantees a string.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        The saved quantity key, or ``""`` when the file is missing, malformed,
        or carries no ``report.quantity`` string.
    """
    return _load_report_value(path, "quantity")


def save_report_geometry(
    path: Optional[Union[str, Path]] = None,
    geometry_hex: str = "",
) -> list[str]:
    """Persist the object-report dialog's geometry hex into the ``report`` section.

    Reads the existing file (if any), replaces only ``report.geometry`` with
    *geometry_hex*, and writes it back — so interaction keys, the saved
    ``report.quantity`` and every other owned section survive unchanged.  A
    missing file is created.

    Args:
        path: Settings file to write; defaults to :func:`default_config_path`.
        geometry_hex: The dialog's ``saveGeometry()`` hex, as a string.

    Returns:
        Notes to log, or ``[]`` when the write succeeded silently.
    """
    return _save_report_value(path, "geometry", geometry_hex, "report geometry")


def save_report_quantity(
    path: Optional[Union[str, Path]] = None,
    quantity: str = "",
) -> list[str]:
    """Persist the object-report dialog's diagram quantity into the ``report`` section.

    Reads the existing file (if any), replaces only ``report.quantity`` with
    *quantity*, and writes it back — so interaction keys, the saved
    ``report.geometry`` and every other owned section survive unchanged.  A
    missing file is created.

    Args:
        path: Settings file to write; defaults to :func:`default_config_path`.
        quantity: The selected component's schema key (e.g. ``"my"``).

    Returns:
        Notes to log, or ``[]`` when the write succeeded silently.
    """
    return _save_report_value(path, "quantity", quantity, "report quantity")


def save_display_settings(
    path: Union[str, Path],
    values: dict,
) -> list[str]:
    """Persist *values* into the file's ``display`` section, preserving the rest.

    Reads the existing file (if any), replaces only the ``display`` object with
    *values*, and writes it back -- so interaction keys and any keys this module
    does not own survive unchanged.  A missing file is created.

    Args:
        path: Settings file to write; typically :func:`default_config_path`.
        values: The display knobs to store, e.g.
            ``{"shrink": 0.9, "shell_opacity": 0.7}``.

    Returns:
        Notes to log, or ``[]`` when the write succeeded silently.
    """
    target = Path(path).expanduser()
    data: dict = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            # A malformed file is left untouched rather than overwritten, and the
            # note tells the user their display settings were not saved.
            return [f"could not read {target}: {exc}; display settings not saved"]
        if not isinstance(loaded, dict):
            # A valid-but-non-object file is likewise left untouched: silently
            # clobbering it would destroy whatever (broken) content it holds.
            return [f"{target} must contain a JSON object; display settings not saved"]
        data = loaded

    data["display"] = {name: _jsonable(value) for name, value in values.items()}
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_text(target, payload)
    except OSError as exc:
        return [f"could not write {target}: {exc}; display settings not saved"]
    return []


def _jsonable(value: Any) -> Any:
    """Coerce a widget value to something ``json.dumps`` accepts."""
    if value is None or isinstance(value, (int, float, str)):
        return value
    return str(value)


def load_window_state(path: Optional[Union[str, Path]] = None) -> dict:
    """Read the persisted ``window`` section (dock/toolbar state + geometry).

    The ``window`` section holds ``QMainWindow.saveState()`` / ``saveGeometry()``
    hex (see :func:`save_window_state`); this reader returns ``{"state": …,
    "geometry": …}`` with any missing/empty entries dropped.  A missing file,
    malformed JSON, or absent section reads as ``{}``.

    The layout lives in ``gui.json`` rather than ``QSettings`` (the roadmap's
    original plan, ``docs/gui_roadmap.md`` §9 item 9) so that the same
    ``FEA_TOOLKIT_GUI_CONFIG`` environment variable the tests already use to
    pin the settings file also isolates window state — ``QSettings`` has no
    equivalent per-test redirection.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        The saved hex strings keyed by ``"state"`` and ``"geometry"``.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return {}
    try:
        data: Any = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    section = data.get("window")
    if not isinstance(section, dict):
        return {}
    result: dict[str, Any] = {}
    for key in ("geometry", "state"):
        value = section.get(key)
        if isinstance(value, str) and value:
            result[key] = value
    panels = section.get("panels_visible_before")
    if isinstance(panels, list):
        result["panels_visible_before"] = [str(p) for p in panels]
    return result


def save_window_state(
    path: Union[str, Path],
    geometry_hex: str,
    state_hex: str,
    panels_visible_before: Optional[list[str]] = None,
) -> list[str]:
    """Persist the ``window`` section (``saveGeometry`` / ``saveState`` hex).

    Reads the existing file (if any), replaces only the ``window`` object, and
    writes it back — so every other owned section survives unchanged.  A missing
    file is created.

    Args:
        path: Settings file to write; typically :func:`default_config_path`.
        geometry_hex: ``bytes(window.saveGeometry().toHex())`` as ASCII.
        state_hex: ``bytes(window.saveState().toHex())`` as ASCII.
        panels_visible_before: Optional list of panel ``objectName`` values that
            were visible before the last "maximise view", persisted so a
            maximised window can restore its pre-maximise layout on reopen.

    Returns:
        Notes to log, or ``[]`` when the write succeeded silently.
    """
    target = Path(path).expanduser()
    data: dict = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text())
        except (OSError, json.JSONDecodeError, UnicodeError) as exc:
            return [f"could not read {target}: {exc}; window state not saved"]
        if not isinstance(loaded, dict):
            return [f"{target} must contain a JSON object; window state not saved"]
        data = loaded

    window: dict = {"geometry": geometry_hex, "state": state_hex}
    if panels_visible_before:
        window["panels_visible_before"] = list(panels_visible_before)
    data["window"] = window
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_text(target, payload)
    except OSError as exc:
        return [f"could not write {target}: {exc}; window state not saved"]
    return []


def load_analysis_config(path: Optional[Union[str, Path]] = None) -> dict:
    """The saved ``analysis`` builder overrides, or ``{}`` when none are saved.

    The ``analysis`` section is a partial ``AnalysisBuilder`` config dict — the
    same shape the ``run_static`` verb's ``config`` parameter takes (element
    type, releases, solver tolerance/algorithm, …).  The Run dialog prefills its
    :class:`~fea_toolkit.gui.views.config_editor.ConfigEditor` from it and saves
    it back on acceptance, so a preferred solver tolerance survives a restart.
    Keys are validated against
    :data:`~fea_toolkit.workflow.config_keys.BUILDER_CONFIG_KEYS` at edit time;
    this reader only guarantees a JSON object.

    Args:
        path: Settings file to read; defaults to :func:`default_config_path`.

    Returns:
        The saved config dict (a shallow copy), or ``{}`` when the file is
        missing, malformed, or carries no ``analysis`` object.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return {}
    try:
        data: Any = json.loads(target.read_text())
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    section = data.get("analysis")
    return dict(section) if isinstance(section, dict) else {}


def save_analysis_config(
    path: Optional[Union[str, Path]] = None,
    config: Optional[dict] = None,
) -> list[str]:
    """Persist *config* into the file's ``analysis`` section, preserving the rest.

    Reads the existing file (if any), replaces only the ``analysis`` object with
    *config*, and writes it back — so interaction keys, the ``display`` / ``theme``
    / ``report`` / ``opensees`` / ``recent`` sections and every other owned key
    survive unchanged.  A missing file is created.

    Args:
        path: Settings file to write; defaults to :func:`default_config_path`.
        config: The builder overrides to store, e.g.
            ``{"solver_test_tol": 1e-8, "solver_algorithm": "Newton"}``.

    Returns:
        Notes to log, or ``[]`` when the write succeeded silently.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    data: dict = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text())
        except (OSError, json.JSONDecodeError, UnicodeError) as exc:
            return [f"could not read {target}: {exc}; analysis config not saved"]
        if not isinstance(loaded, dict):
            return [f"{target} must contain a JSON object; analysis config not saved"]
        data = loaded

    data["analysis"] = {name: _jsonable(value) for name, value in (config or {}).items()}
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_text(target, payload)
    except OSError as exc:
        return [f"could not write {target}: {exc}; analysis config not saved"]
    return []
