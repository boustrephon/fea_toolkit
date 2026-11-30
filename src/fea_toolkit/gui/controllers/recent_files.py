"""Recently-opened file paths for ``File ▸ Open Recent``, persisted in ``gui.json``.

The interaction policy (:mod:`fea_toolkit.gui.controllers.interaction`) owns the
flat top level of ``~/.config/fea_toolkit/gui.json``; :mod:`fea_toolkit.gui.
controllers.settings` owns the ``display`` section.  This module owns a small
``recent`` section in the **same file**, so one settings file holds everything::

    {"recent": {"count": 8, "paths": ["/path/model.s2k", "/path/results.npz"]}}

``count`` is how many paths to retain (user-configurable — a plain integer, since
the Preferences dialog is still a placeholder); ``paths`` is the most-recent-first
list, deduplicated and capped at ``count``.

Qt-free by design, so it is unit-tested without the ``[gui]`` extra, mirroring
the other settings resolvers.
"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional, Union

from ._atomic import atomic_write_text
from .interaction import default_config_path

__all__ = [
    "DEFAULT_RECENT_COUNT",
    "RECENT_FIELDS",
    "RecentFiles",
    "load_recent_files",
    "remember_path",
    "resolve_recent",
    "save_recent_files",
]

#: Default number of recently-opened paths to retain.
DEFAULT_RECENT_COUNT = 8

#: The inclusive window :func:`resolve_recent` clamps ``count`` into.
_COUNT_RANGE = (1, 50)

#: JSON keys a ``recent`` section may carry.
RECENT_FIELDS = frozenset({"count", "paths"})


@dataclass(frozen=True)
class RecentFiles:
    """The resolved recent-files state.

    Attributes:
        count: How many paths to retain (the cap).
        paths: Most-recent-first list of file paths.
    """

    count: int = DEFAULT_RECENT_COUNT
    paths: list = field(default_factory=list)


def remember_path(recent: RecentFiles, path: str) -> RecentFiles:
    """Return *recent* with *path* at the front, deduplicated and capped.

    *path* is promoted to the front, any duplicates of it (or of one another)
    are collapsed to their first occurrence, and the result is trimmed to
    :attr:`RecentFiles.count` entries.  Pure — it never writes to disk, so the
    caller controls persistence.
    """
    cleaned = str(path).strip()
    if not cleaned:
        return recent
    paths = [cleaned]
    for existing in recent.paths:
        if existing not in paths and len(paths) < recent.count:
            paths.append(existing)
    return replace(recent, paths=paths)


def resolve_recent(config: Any = None) -> "tuple[RecentFiles, list[str]]":
    """Resolve a ``recent`` section into a :class:`RecentFiles`.

    A missing section yields the defaults.  A non-object section, a non-integer
    ``count`` or a non-list ``paths`` yields the defaults with a note, so a typo
    shows up in the message log rather than silently doing nothing; an
    out-of-range ``count`` is clamped to :data:`_COUNT_RANGE`.  ``paths`` is
    deduplicated (first occurrence wins) before it is trimmed to ``count``.
    """
    notes: list[str] = []
    if config is None:
        return RecentFiles(), notes
    if not isinstance(config, dict):
        return RecentFiles(), ["recent section must be a JSON object"]
    settings = dict(config)
    for key in sorted(set(settings) - RECENT_FIELDS):
        notes.append(f"ignoring unknown recent setting {key!r}")

    count = DEFAULT_RECENT_COUNT
    if "count" in settings:
        value = settings["count"]
        if isinstance(value, bool) or not isinstance(value, int):
            notes.append(f"recent setting 'count' {value!r} is not an integer; using {count!r}")
        else:
            count = max(_COUNT_RANGE[0], min(value, _COUNT_RANGE[1]))

    paths: list = []
    if "paths" in settings:
        value = settings["paths"]
        if not isinstance(value, list):
            notes.append(f"recent setting 'paths' {value!r} is not a list; using []")
        else:
            paths = [str(p) for p in value if isinstance(p, str) and p.strip()]
    # Deduplicate while preserving first occurrence, before the count cap.
    paths = list(dict.fromkeys(paths))
    return RecentFiles(count=count, paths=paths[:count]), notes


def load_recent_files(
    path: Optional[Union[str, Path]] = None,
) -> "tuple[RecentFiles, list[str]]":
    """Read the ``recent`` section from the settings file.

    A missing file yields the defaults with no note (the normal first-run case);
    an unreadable or malformed file yields the defaults with a note, exactly
    like :func:`fea_toolkit.gui.controllers.settings.load_gui_settings`.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    if not target.is_file():
        return RecentFiles(), []
    try:
        data: Any = json.loads(target.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return RecentFiles(), [f"could not read {target}: {exc}"]
    if not isinstance(data, dict):
        return RecentFiles(), [f"{target} must contain a JSON object"]
    recent, notes = resolve_recent(data.get("recent"))
    return recent, [f"{target}: {note}" for note in notes]


def save_recent_files(recent: RecentFiles, path: Optional[Union[str, Path]] = None) -> list[str]:
    """Persist *recent* into the file's ``recent`` section, preserving the rest.

    Reads the existing file (if any), replaces only the ``recent`` object, and
    writes it back — so the interaction keys, the ``display`` section and any
    other keys survive unchanged.  A missing file is created.
    """
    target = Path(path).expanduser() if path is not None else default_config_path()
    data: dict = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text())
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            return [f"could not read {target}: {exc}; recent files not saved"]
        if not isinstance(loaded, dict):
            return [f"{target} must contain a JSON object; recent files not saved"]
        data = loaded
    data["recent"] = {"count": recent.count, "paths": list(recent.paths)}
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_text(target, payload)
    except OSError as exc:
        return [f"could not write {target}: {exc}; recent files not saved"]
    return []
