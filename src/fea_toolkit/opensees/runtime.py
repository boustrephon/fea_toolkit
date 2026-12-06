"""Locate an OpenSees interpreter for out-of-process analysis.

The "separate" Nuitka build excludes ``openseespy`` (``--nofollow-import-to``),
so the solve verbs cannot run analysis in-process.  They instead delegate to a
Python interpreter that *does* have OpenSeesPy installed — a "runtime
environment".  This module answers two questions for them:

* :func:`opensees_available` — can *this* interpreter import ``openseespy``?
* :func:`resolve_opensees_python` — which interpreter should run analysis
  out-of-process?
* :func:`describe_opensees_runtime` — a one-line summary of where OpenSeesPy
  will run and its version, for the GUI message log.

Resolution order (highest precedence first):

1. an explicit path handed in by the caller (the GUI's configured
   ``opensees.python`` setting),
2. the ``FEA_TOOLKIT_OPENSEES_PYTHON`` environment variable,
3. auto-detection — ``sys.executable`` when *this* interpreter can import
   ``openseespy`` (the source install and the licensed ``--with-opensees``
   build), else the first ``python3`` on ``PATH``, else ``sys.executable``.

The module imports only the standard library, so it is importable in the
"separate" build (which substitutes an :class:`ImportError` stub for
``openseespy``) without pulling in OpenSees or Qt.
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from typing import Callable, Optional

__all__ = [
    "ENV_VAR",
    "describe_opensees_runtime",
    "opensees_available",
    "opensees_runnable",
    "opensees_version",
    "opensees_version_of",
    "resolve_opensees_python",
    "run_python",
    "should_delegate",
]

#: Environment variable overriding the configured OpenSees interpreter.
ENV_VAR = "FEA_TOOLKIT_OPENSEES_PYTHON"

#: Wall-clock limit for the one-shot version probe in :func:`opensees_version_of`.
_VERSION_TIMEOUT = 20.0

#: How long a cached delegate probe stays valid before it is re-run.  A user
#: who installs OpenSeesPy into the same interpreter path mid-session sees the
#: GUI recognise it after this many seconds, without a process restart.
_PROBE_CACHE_TTL = 30.0

#: The one-shot probe script the delegate interpreter runs.  It imports the
#: solver extension first — that import alone decides availability — and only
#: then reads the version from distribution metadata as an optional extra, so a
#: metadata gap cannot make a working solver look unavailable.
_PROBE_SNIPPET = (
    "import openseespy.opensees\n"
    "import importlib.metadata as _m\n"
    "try:\n"
    "    _v = _m.version('openseespy')\n"
    "except Exception:\n"
    "    _v = ''\n"
    "print('FEA_TOOLKIT_OPENSEES ' + _v)\n"
)


def opensees_available() -> bool:
    """Return True when the ``openseespy.opensees`` solver extension imports here.

    ``find_spec`` is **not** enough, and neither is importing the parent
    ``openseespy`` package: the "separate" Nuitka build embeds an ``openseespy``
    stub (``--nofollow-import-to``) whose spec resolves but whose solver import
    raises :class:`ImportError` ("Module … actively excluded from Nuitka
    compilation"), and the platform loader raises :class:`RuntimeError` on an
    unsupported platform / architecture (e.g. "64 bit system is required",
    "openseespymac requires arm64 …").  Only a successful import of the solver
    extension (``openseespy.opensees``) proves analyses can run in-process; an
    excluded stub, an unsupported platform, a metadata-only install or an
    absent package means "not here".
    """
    try:
        importlib.import_module("openseespy.opensees")
    except (ImportError, RuntimeError):
        return False
    return True


def _normalise_python(path: str) -> str:
    """Resolve a virtualenv *directory* to the interpreter inside it.

    A user may point the setting at the environment itself (``.../venv``) rather
    than its interpreter; this resolves it to ``.../venv/bin/python`` (or
    ``.../venv/Scripts/python.exe`` on Windows).  Non-directory values — a bare
    command name (``python3``) or a full executable path — pass through
    unchanged.
    """
    if os.path.isdir(path):
        for candidate in (
            os.path.join(path, "bin", "python"),
            os.path.join(path, "Scripts", "python.exe"),
        ):
            if os.path.isfile(candidate):
                return candidate
    return path


def _resolve_executable(command: str) -> str:
    """Resolve a bare command name to its PATH executable, preserving symlinks.

    A value that already contains a path separator (or points at an existing
    file) is made absolute — a relative path becomes an absolute one, so the
    probe cache keys on a stable path and the subprocess launches from any
    working directory — without resolving symlinks.  A bare name is looked up on
    ``PATH`` via
    :func:`shutil.which`, which returns the PATH entry *without* resolving
    symlinks — so a virtualenv's ``python`` symlink stays intact and the probe
    cache keys on the path the interpreter is actually launched from.
    """
    if os.sep in command or (os.altsep and os.altsep in command):
        return os.path.abspath(command)
    if os.path.isfile(command):
        return os.path.abspath(command)
    return shutil.which(command) or command


def resolve_opensees_python(explicit: Optional[str] = None) -> str:
    """Resolve the interpreter that should run analysis out-of-process.

    Args:
        explicit: A caller-supplied path (e.g. the GUI's configured
            ``opensees.python`` setting) — an interpreter path or a virtualenv
            directory.  ``None`` or ``""`` falls through to the environment
            variable, then auto-detection.

    Returns:
        A path (or bare command name) usable as ``argv[0]`` for a subprocess.
    """
    if explicit:
        return _normalise_python(explicit)
    env = os.environ.get(ENV_VAR)
    if env:
        return _normalise_python(env)
    if opensees_available():
        return sys.executable
    for candidate in ("python3", "python"):
        found = shutil.which(candidate)
        if found:
            return found
    # Last resort: fall back to this interpreter and let the driver fail loudly
    # with an informative traceback rather than a bare FileNotFoundError.
    return sys.executable


def should_delegate() -> bool:
    """Return True when analysis must run out-of-process."""
    return not opensees_available()


#: Cache of the delegate probe, keyed by the *resolved* interpreter path.  The
#: subprocess probe is re-run after :data:`_PROBE_CACHE_TTL` seconds, and its
#: (runnable, version, probed-at) result is shared by :func:`opensees_runnable`
#: and :func:`describe_opensees_runtime`.  Keying on the resolved interpreter
#: (rather than the raw ``explicit`` argument) means a changed
#: ``FEA_TOOLKIT_OPENSEES_PYTHON`` re-probes, while repeated probes of the same
#: interpreter reuse the cache until it expires.
_opensees_probe_cache: dict[str, tuple[bool, str, float]] = {}


def _probe_opensees(explicit: Optional[str] = None) -> tuple[bool, str]:
    """Probe OpenSeesPy availability, cached: ``(runnable, version_or_empty)``.

    In-process availability short-circuits without a subprocess; otherwise the
    resolved delegate interpreter is probed for an ``openseespy.opensees``
    solver install.  The cached result expires after :data:`_PROBE_CACHE_TTL`
    seconds, so installing OpenSeesPy into the same interpreter path is picked
    up without a process restart.
    """
    if opensees_available():
        return True, opensees_version()
    python = _resolve_executable(resolve_opensees_python(explicit))
    cached = _opensees_probe_cache.get(python)
    now = time.monotonic()
    if cached is not None and now - cached[2] < _PROBE_CACHE_TTL:
        return cached[0], cached[1]
    runnable, version = _probe_opensees_delegate(python)
    _opensees_probe_cache[python] = (runnable, version, now)
    return runnable, version


def opensees_runnable(explicit: Optional[str] = None) -> bool:
    """Return True when an OpenSeesPy interpreter can actually run analyses.

    True when ``opensees_available()`` (in-process) or when the resolved delegate
    interpreter has an ``openseespy`` install (probed once, cached).  A
    "separate" build with no usable delegate therefore returns ``False`` — the
    signal the GUI uses to grey out the OpenSees backend and warn at start-up.

    Never raises: a missing or unusable interpreter path makes the subprocess
    probe report ``False`` (the probe catches :class:`OSError` and
    :class:`subprocess.TimeoutExpired`), so callers need no guard around this.
    """
    return _probe_opensees(explicit)[0]


def run_python(
    python: str,
    args: Sequence[str],
    *,
    log: Optional[Callable[[str], None]] = None,
    timeout: Optional[float] = None,
) -> tuple[int, str]:
    """Run ``python args`` as a subprocess, streaming stdout line-by-line.

    stdout and stderr are merged so the child cannot deadlock on a full stderr
    pipe, and so ordering is preserved.  Each line is handed to *log* (when
    given) and accumulated into the returned output.

    Cancellation is **not** wired here: a solve subprocess runs to completion
    and a caller's stop flag cannot interrupt it mid-case.  (Line-streaming
    cannot poll a flag while the child is silent, and the cooperative
    cancellation contract of the recipe loop does not extend across a process
    boundary.)

    Args:
        python: The interpreter path (as resolved by
            :func:`resolve_opensees_python`).
        args: The argument vector after the interpreter (e.g. ``["-m",
            "fea_toolkit.opensees.subprocess_driver", ...]``).
        log: Optional one-line sink; each output line is forwarded to it.
        timeout: Optional wall-clock timeout in seconds; on expiry the child is
            killed and :class:`subprocess.TimeoutExpired` is raised.

    Returns:
        ``(returncode, combined_output)``.

    Raises:
        subprocess.TimeoutExpired: If the child exceeds *timeout*.
    """
    cmd = [python, *args]
    lines: list[str] = []
    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    ) as proc:
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                lines.append(line)
                if log is not None:
                    log(line)
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
    return proc.returncode, "\n".join(lines)


def opensees_version() -> str:
    """Return the installed ``openseespy`` package version, or ``""`` when absent.

    Read from distribution metadata (``importlib.metadata``), which needs no
    ``openseespy`` import — so this is cheap and safe in the "separate" build
    (where the package is absent) and in the source install alike.
    """
    import importlib.metadata

    try:
        return importlib.metadata.version("openseespy")
    except importlib.metadata.PackageNotFoundError:
        return ""


def _probe_opensees_delegate(python: str) -> tuple[bool, str]:
    """Probe *python* for a working ``openseespy.opensees``: ``(runnable, version)``.

    Uses a one-shot :func:`subprocess.run` whose *timeout* covers both output
    collection and process exit — a streaming read loop has no timeout until its
    own ``wait``, so a blocked import could otherwise wait forever for EOF.
    The solver import alone decides availability; the version is optional.
    """
    try:
        proc = subprocess.run(
            [python, "-c", _PROBE_SNIPPET],
            capture_output=True,
            text=True,
            timeout=_VERSION_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    if proc.returncode != 0:
        return False, ""
    for raw_line in reversed(proc.stdout.splitlines()):
        stripped = raw_line.strip()
        if stripped.startswith("FEA_TOOLKIT_OPENSEES"):
            return True, stripped.partition(" ")[2]
    return False, ""


def opensees_version_of(python: str) -> str:
    """Return the OpenSeesPy package version of the *python* interpreter, or ``""``.

    The probe actually imports ``openseespy.opensees`` (the solver extension):
    distribution metadata alone is not enough, because the "separate" Nuitka
    build (``--nofollow-import-to``) keeps the ``openseespy`` metadata but
    excludes the solver, and a metadata-only install cannot run analyses.  The
    version is read from package metadata as an *optional* extra, so a missing
    metadata read does not hide a working solver.  A missing interpreter, a
    solver import failure, a non-zero exit or a timeout all yield ``""``.
    """
    return _probe_opensees_delegate(python)[1]


def describe_opensees_runtime(explicit: Optional[str] = None) -> str:
    """Return a one-line summary of where OpenSeesPy will run, for a message log.

    Args:
        explicit: The configured interpreter (the GUI's ``opensees.python``
            setting); ``None``/``""`` falls through to the environment variable
            then auto-detection.

    Returns:
        A single sentence — "OpenSeesPy <version> available in-process." when
        bundled; otherwise "OpenSeesPy not bundled — analyses delegate to
        <interpreter> (OpenSeesPy <version>)." (the version is omitted when the
        delegate runs OpenSees but reports no version; when the delegate cannot
        run OpenSees at all the message says so instead).
    """
    if opensees_available():
        version = opensees_version()
        if version:
            return f"OpenSeesPy {version} available in-process."
        return "OpenSeesPy available in-process."
    python = resolve_opensees_python(explicit)
    runnable, version = _probe_opensees(explicit)
    if not runnable:
        return f"OpenSeesPy not bundled — configured delegate {python} cannot run OpenSees."
    if version:
        return f"OpenSeesPy not bundled — analyses delegate to {python} (OpenSeesPy {version})."
    return f"OpenSeesPy not bundled — analyses delegate to {python}."
