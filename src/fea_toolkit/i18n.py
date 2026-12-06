"""Minimal internationalization shim — the mechanism, not the translations.

The **interface-language axis** lives here (``docs/milestones.md`` §5.2): a
process-wide current language, a ``msgid → msgstr`` catalog per language, and
:func:`translate` with an English fallback.  The **design-code axis** keeps its
clause *keys* language-independent and renders their *display* through
:func:`clause_display` (``docs/milestones.md`` §5.3, rule 1).

Pure stdlib — this module never imports ``openseespy`` / ``pyvista``, so it is
safe to import anywhere (including Rhino 8's embedded interpreter).

The current language is process-global, mirroring gettext / Qt ``tr()``.  The
GUI reads/writes it as the ``display.language`` setting and calls
:func:`set_language`; :func:`set_language_from_config` is the library-side
convenience for the same key.  English is the implicit msgid and the fallback
for every untranslated string, so a missing translation is never an error.
"""

from typing import Optional

# ── Current language ──
DEFAULT_LANGUAGE = "en"
_state: dict[str, str] = {"language": DEFAULT_LANGUAGE}

# ── Message catalogs ──
# ``msgid`` is the English source string; ``msgstr`` is the translated form.
# Seed strings only — the catalog grows per language as the interface does.
CATALOGS: dict[str, dict[str, str]] = {
    "es": {
        "base shear": "cortante basal",
        "story drift": "deriva de entrepiso",
        "overturning moment": "momento de volteo",
        "mass participation": "participación de masa",
        "soft storey": "piso blando",
        "weak storey": "piso débil",
        "reinforced concrete": "concreto armado",
    },
}

# ── Clause display catalog ──
# A clause *key* is a language-independent identifier (``"GB50010:6.2.10"``)
# that must never be machine-translated; only its *display* — a code id +
# section number, usually identical across languages — is rendered here.
CLAUSE_DISPLAYS: dict[str, dict[str, str]] = {
    "GB50010:6.2": {"en": "GB 50010 §6.2"},
    "GB50010:6.2.10": {"en": "GB 50010 §6.2.10"},
    "GB50010:6.2.15": {"en": "GB 50010 §6.2.15"},
    "GB50010:6.3.4": {"en": "GB 50010 §6.3.4"},
    "ASCE41:10.8": {"en": "ASCE 41-17 §10.8"},
    "AISC360:E3": {"en": "AISC 360-16 §E3"},
    "AISC360:F2": {"en": "AISC 360-16 §F2"},
    "AISC360:H1.1": {"en": "AISC 360-16 §H1.1"},
}


def get_language() -> str:
    """Return the current interface language (default ``"en"``)."""
    return _state["language"]


def set_language(language: str) -> None:
    """Set the current interface language.

    No validation: an unknown language simply renders English via
    :func:`translate`'s fallback.
    """
    _state["language"] = language or DEFAULT_LANGUAGE


def translate(msgid: str, language: Optional[str] = None) -> str:
    """Return *msgid* in *language* (or the current language), else *msgid*.

    English is the msgid, so an untranslated string falls back to English
    verbatim — a missing translation is never an error.

    Args:
        msgid: English source string (the lookup key).
        language: Target language code (defaults to the current language).

    Returns:
        The translated string, or *msgid* unchanged when untranslated.
    """
    lang = language or _state["language"]
    if lang == DEFAULT_LANGUAGE:
        return msgid
    return CATALOGS.get(lang, {}).get(msgid, msgid)


def clause_display(clause_key: str, language: Optional[str] = None) -> str:
    """Return the localized display of a clause *key*, else the key itself.

    The *key* is a stable, language-independent identifier
    (``"GB50010:6.2.10"``); the display is a code id + section number that is
    usually identical across languages but can carry regional wording.  Unknown
    keys render as-is, so a machine translation is never silently substituted
    for a citation.

    Args:
        clause_key: Language-independent clause identifier.
        language: Target language code (defaults to the current language).

    Returns:
        The localized display, or *clause_key* unchanged when unknown.
    """
    lang = language or _state["language"]
    displays = CLAUSE_DISPLAYS.get(clause_key)
    if displays is None:
        return clause_key
    return displays.get(lang, displays.get("en", clause_key))


def set_language_from_config(config: Optional[dict] = None) -> str:
    """Apply a language from a config dict; return the language in effect.

    Accepts the flat ``{"language": "es"}`` or the report-scoped nesting
    ``{"display": {"language": "es"}}``.  A missing/empty value leaves the
    current language unchanged.

    Args:
        config: Optional config dict.

    Returns:
        The language now in effect.
    """
    if not config:
        return _state["language"]
    lang = config.get("language")
    if lang is None and isinstance(config.get("display"), dict):
        lang = config["display"].get("language")
    if lang:
        set_language(str(lang))
    return _state["language"]


# gettext / Qt-style short alias.
tr = translate

__all__ = [
    "CATALOGS",
    "CLAUSE_DISPLAYS",
    "DEFAULT_LANGUAGE",
    "clause_display",
    "get_language",
    "set_language",
    "set_language_from_config",
    "tr",
    "translate",
]
