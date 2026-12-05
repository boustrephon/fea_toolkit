"""Runtime helpers for the PyNite backend.

* :func:`pynite_available` — can *this* interpreter import ``Pynite``?
* :func:`resolve_backend` — resolve an ``"auto"`` / ``"opensees"`` / ``"pynite"``
  request to the engine that will actually run, falling back when the preferred
  engine is absent.
"""

from __future__ import annotations

__all__ = ["pynite_available", "resolve_backend"]

_BACKENDS = ("auto", "opensees", "pynite")


def pynite_available() -> bool:
    """Return True when PyNiteFEA (``import Pynite``) is available here."""
    try:
        import Pynite  # noqa: F401

        return True
    except Exception:
        return False


def resolve_backend(requested: str = "auto") -> str:
    """Resolve an analysis-backend request to ``"opensees"`` or ``"pynite"``.

    * ``"auto"`` prefers OpenSees (in-process); it falls back to PyNite when
      PyNite is importable but OpenSees is not.  When neither is importable it
      still resolves to ``"opensees"`` — the OpenSees verb may then run
      out-of-process via its configured delegate interpreter.
    * ``"opensees"`` always resolves to ``"opensees"`` (its in-process /
      out-of-process split is the verb's own concern).
    * ``"pynite"`` raises :class:`RuntimeError` when PyNiteFEA is not installed.

    Args:
        requested: ``"auto"``, ``"opensees"`` or ``"pynite"``.

    Returns:
        ``"opensees"`` or ``"pynite"``.

    Raises:
        ValueError: If *requested* is not a known backend.
        RuntimeError: If *requested* is ``"pynite"`` and PyNiteFEA is absent.
    """
    if requested not in _BACKENDS:
        raise ValueError(f"backend must be one of {_BACKENDS} (got {requested!r})")
    if requested == "pynite":
        if not pynite_available():
            raise RuntimeError(
                "backend 'pynite' requested but PyNiteFEA is not installed — "
                "pip install -e '.[pynite]'"
            )
        return "pynite"
    if requested == "auto":
        from ..opensees.runtime import opensees_available

        if not opensees_available() and pynite_available():
            return "pynite"
    return "opensees"
