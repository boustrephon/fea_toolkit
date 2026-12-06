"""Packaged toolbar icons and their lookup helpers.

One 24×24 SVG per toolbar action, authored in Inkscape and shipped as package
data (``pyproject.toml`` → ``[tool.setuptools.package-data]``).  Icons are
resolved at runtime with :func:`importlib.resources.files` so they survive a
non-editable install, and wrapped in a ``QIcon`` by :func:`icon` on demand.

The ``qtpy`` import stays *inside* :func:`icon` so importing this module never
pulls in Qt — the filename map and :func:`path` are pure stdlib.

The SVGs use dark strokes on a transparent background, i.e. they assume a light
toolbar/theme.  A dark theme would need either a second tinted icon set or
``QIcon`` mode-variant recolouring — not yet implemented.
"""

from __future__ import annotations

from importlib import resources

__all__ = ["FILES", "icon", "icon_path", "path"]

#: The package that owns the SVG files (this directory).
_PACKAGE = "fea_toolkit.gui.icons"

#: Stable key → SVG filename.  Keys match the toolbar action / control names so
#: the mapping in ``main_window`` reads one-to-one.
FILES: dict[str, str] = {
    "open": "open.svg",
    "open_project": "open_project.svg",
    "open_examples": "open_examples.svg",
    "save_project": "save_project.svg",
    "save_results": "save_results.svg",
    "visibility": "visibility.svg",
    "centreline": "centreline.svg",
    "deflected": "deflected.svg",
    "animated": "animated.svg",
    "extrusions": "extrusions.svg",
    "four_panel": "four_panel.svg",
    "single_panel": "single_panel.svg",
    "cycle": "cycle.svg",
    "reset_view": "reset_view.svg",
    "minimise": "minimise.svg",
    "maximise": "maximise.svg",
    "loads": "loads.svg",
    "forces_1d": "forces_1d.svg",
    "forces_2d": "forces_2d.svg",
    "mesh": "mesh.svg",
    "zoom_extents": "zoom_extents.svg",
    "settings": "settings.svg",
    "static": "static.svg",
    "stop": "stop.svg",
    "globe": "globe.svg",
}


def path(name: str) -> str:
    """The filesystem path to the SVG for *name* (a :data:`FILES` key).

    Raises:
        KeyError: *name* is not a known icon.
    """
    return str(resources.files(_PACKAGE).joinpath(FILES[name]))


#: Back-compatible alias — ``icon_path`` reads more naturally at call sites.
icon_path = path


def icon(name: str):
    """A :class:`~qtpy.QtGui.QIcon` for *name* (a :data:`FILES` key).

    The SVG is vector, so Qt scales it to whatever the button requests.

    Raises:
        KeyError: *name* is not a known icon.
    """
    from qtpy.QtGui import QIcon

    return QIcon(path(name))
