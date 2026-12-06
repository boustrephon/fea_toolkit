"""Tests for the out-of-process OpenSees runtime resolver and exchange codec."""

from __future__ import annotations

import json

import numpy as np
import pytest

from fea_toolkit.opensees import runtime
from fea_toolkit.opensees._exchange import nested_from_jsonable, nested_to_jsonable


class TestOpenseesAvailable:
    def test_false_when_import_raises(self, monkeypatch):
        import importlib

        real_import = importlib.import_module

        def _raising(name, *args, **kwargs):
            if name == "openseespy.opensees":
                raise ImportError("excluded")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(importlib, "import_module", _raising)
        assert runtime.opensees_available() is False

    def test_true_when_import_succeeds(self, monkeypatch):
        import importlib

        monkeypatch.setattr(importlib, "import_module", lambda name: object())
        assert runtime.opensees_available() is True


class TestResolveOpenseesPython:
    def test_explicit_value_wins(self, monkeypatch):
        monkeypatch.setenv(runtime.ENV_VAR, "/env/python")
        assert runtime.resolve_opensees_python("/explicit/python") == "/explicit/python"

    def test_env_var_wins_over_autodetect(self, monkeypatch):
        monkeypatch.setenv(runtime.ENV_VAR, "/env/python")
        monkeypatch.setattr(runtime, "opensees_available", lambda: True)
        assert runtime.resolve_opensees_python(None) == "/env/python"

    def test_autodetect_uses_this_interpreter_when_opensees_present(self, monkeypatch):
        monkeypatch.delenv(runtime.ENV_VAR, raising=False)
        monkeypatch.setattr(runtime, "opensees_available", lambda: True)
        monkeypatch.setattr(runtime.sys, "executable", "/this/python")
        assert runtime.resolve_opensees_python(None) == "/this/python"

    def test_autodetect_falls_back_to_python3_when_absent(self, monkeypatch):
        monkeypatch.delenv(runtime.ENV_VAR, raising=False)
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(
            runtime.shutil,
            "which",
            lambda name: "/usr/bin/python3" if name == "python3" else None,
        )
        assert runtime.resolve_opensees_python(None) == "/usr/bin/python3"

    def test_a_virtualenv_directory_is_resolved_to_its_interpreter(self, tmp_path):
        venv_bin = tmp_path / "venv" / "bin"
        venv_bin.mkdir(parents=True)
        interpreter = venv_bin / "python"
        interpreter.write_text("")
        interpreter.chmod(0o755)

        resolved = runtime.resolve_opensees_python(str(tmp_path / "venv"))
        assert resolved == str(interpreter)

    def test_a_non_directory_value_passes_through_unchanged(self):
        assert runtime.resolve_opensees_python("python3") == "python3"


class TestShouldDelegate:
    def test_delegates_only_when_opensees_absent(self, monkeypatch):
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        assert runtime.should_delegate() is True
        monkeypatch.setattr(runtime, "opensees_available", lambda: True)
        assert runtime.should_delegate() is False


class TestRunPython:
    def test_streams_stdout_and_stderr_lines_to_the_log(self):
        seen: list = []
        code, out = runtime.run_python(
            runtime.sys.executable,
            ["-c", "print('one'); import sys; print('two', file=sys.stderr)"],
            log=seen.append,
        )
        assert code == 0
        assert "one" in seen
        assert "two" in seen  # stderr is merged into stdout
        assert "one" in out and "two" in out

    def test_nonzero_exit_is_reported(self):
        code, _out = runtime.run_python(runtime.sys.executable, ["-c", "import sys; sys.exit(3)"])
        assert code == 3


class TestExchangeCodec:
    def test_round_trips_nested_numpy_payloads(self):
        payload = {
            "DEAD": {
                "nodal_displacements": {"1": np.array([1.5, 2.5, 3.5])},
                "element_forces": {"E1": {"fx_i": np.array([1.0, -1.0])}},
                "count": np.int64(3),
            },
            "applied": [1.0, 2.0],
            "name": "DEAD",
            "flag": True,
            "none": None,
        }
        encoded = json.loads(json.dumps(nested_to_jsonable(payload)))
        decoded = nested_from_jsonable(encoded)

        np.testing.assert_allclose(decoded["DEAD"]["nodal_displacements"]["1"], [1.5, 2.5, 3.5])
        np.testing.assert_allclose(decoded["DEAD"]["element_forces"]["E1"]["fx_i"], [1.0, -1.0])
        assert decoded["DEAD"]["count"] == 3
        assert decoded["applied"] == [1.0, 2.0]
        assert decoded["name"] == "DEAD"
        assert decoded["flag"] is True
        assert decoded["none"] is None

    def test_rejects_unrecognised_types(self):
        class _Weird:
            pass

        with pytest.raises(TypeError):
            nested_to_jsonable({"x": _Weird()})

    def test_round_trips_integer_keys_and_tuples(self):
        payload = {0: {5: (1.0, 2.0, 3.0), 6: (0.0, -1.0, 0.5)}, "meta": (1, 2)}
        encoded = json.loads(json.dumps(nested_to_jsonable(payload)))
        decoded = nested_from_jsonable(encoded)

        assert set(decoded.keys()) == {0, "meta"}
        assert isinstance(decoded[0][5], tuple)
        assert decoded[0][5] == (1.0, 2.0, 3.0)
        assert decoded[0][6] == (0.0, -1.0, 0.5)
        assert isinstance(decoded["meta"], tuple)
        assert decoded["meta"] == (1, 2)

    def test_round_trips_an_analysis_result(self):
        from fea_toolkit.analysis.base import AnalysisResult
        from fea_toolkit.opensees._exchange import (
            analysis_result_from_jsonable,
            analysis_result_to_jsonable,
        )

        result = AnalysisResult(
            name="M",
            analysis_type="ModalAnalysis",
            data={
                "modal": {
                    "periods": np.array([1.0, 0.4]),
                    "eigenvalues": np.array([22.0, 246.0]),
                },
                "shapes": {0: {1: (0.1, 0.2, 0.3)}},
            },
            metadata={"n_modes": 2, "config": {"element_type": "elasticBeamColumn"}},
        )
        encoded = json.loads(json.dumps(analysis_result_to_jsonable(result)))
        decoded = analysis_result_from_jsonable(encoded)

        assert isinstance(decoded, AnalysisResult)
        assert decoded.name == "M"
        assert decoded.analysis_type == "ModalAnalysis"
        np.testing.assert_allclose(decoded.data["modal"]["periods"], [1.0, 0.4])
        np.testing.assert_allclose(decoded.data["modal"]["eigenvalues"], [22.0, 246.0])
        assert decoded.data["shapes"][0][1] == (0.1, 0.2, 0.3)
        assert decoded.metadata["config"]["element_type"] == "elasticBeamColumn"


class TestDescribeOpenseesRuntime:
    def test_in_process_reports_the_version(self, monkeypatch):
        monkeypatch.setattr(runtime, "opensees_available", lambda: True)
        monkeypatch.setattr(runtime, "opensees_version", lambda: "3.8.0.0")
        assert runtime.describe_opensees_runtime() == "OpenSeesPy 3.8.0.0 available in-process."

    def test_out_of_process_reports_the_interpreter_and_version(self, monkeypatch):
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(runtime, "resolve_opensees_python", lambda explicit: "/venv/bin/python")
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", lambda python: (True, "3.8.0"))
        message = runtime.describe_opensees_runtime("/venv")
        assert "delegate to /venv/bin/python" in message
        assert "OpenSeesPy 3.8.0" in message

    def test_out_of_process_omits_the_version_when_runnable_without_metadata(self, monkeypatch):
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(runtime, "resolve_opensees_python", lambda explicit: "/venv/bin/python")
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", lambda python: (True, ""))
        message = runtime.describe_opensees_runtime(None)
        assert message == "OpenSeesPy not bundled — analyses delegate to /venv/bin/python."

    def test_out_of_process_reports_unavailable_delegate(self, monkeypatch):
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(runtime, "resolve_opensees_python", lambda explicit: "/venv/bin/python")
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", lambda python: (False, ""))
        message = runtime.describe_opensees_runtime(None)
        assert message == (
            "OpenSeesPy not bundled — configured delegate /venv/bin/python cannot run OpenSees."
        )

    def test_version_of_probes_a_real_interpreter(self):
        # This test interpreter carries OpenSeesPy (see the module docstring).
        version = runtime.opensees_version_of(runtime.sys.executable)
        assert version  # a non-empty version string, e.g. "3.8.0"

    def test_version_of_returns_empty_for_a_missing_interpreter(self):
        assert runtime.opensees_version_of("/nonexistent/python/interpreter") == ""

    def test_probe_delegate_executes_the_solver_import_script(self, monkeypatch):
        """The delegate probe script imports the solver first, then prints a marker."""
        import contextlib
        import io
        import sys
        from types import ModuleType

        captured: dict = {}

        class _Completed:
            returncode = 0
            stdout = ""

        def _run(cmd, **kwargs):
            captured["script"] = cmd[-1]
            return _Completed()

        monkeypatch.setattr(runtime.subprocess, "run", _run)
        runtime._probe_opensees_delegate("/venv/bin/python")
        script = captured["script"]
        assert "import openseespy.opensees" in script

        # Success: a stub solver (and its parent package) on ``sys.modules`` makes
        # the import succeed, and the script must print the success marker.
        monkeypatch.setitem(sys.modules, "openseespy", ModuleType("openseespy"))
        monkeypatch.setitem(sys.modules, "openseespy.opensees", ModuleType("openseespy.opensees"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(script, {})
        assert buf.getvalue().strip().startswith("FEA_TOOLKIT_OPENSEES")

        # Failure: an empty-path package makes the solver import raise, and the
        # script must fail *without* printing the marker.
        monkeypatch.delitem(sys.modules, "openseespy.opensees", raising=False)
        pkg = ModuleType("openseespy")
        pkg.__path__ = []
        monkeypatch.setitem(sys.modules, "openseespy", pkg)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), pytest.raises(ImportError):
            exec(script, {})
        assert not buf.getvalue().strip().startswith("FEA_TOOLKIT_OPENSEES")

    def test_probe_delegate_reports_success_without_metadata(self, monkeypatch):
        """A successful solver import is runnable even when metadata is missing."""

        class _Completed:
            returncode = 0
            stdout = "FEA_TOOLKIT_OPENSEES \n"

        monkeypatch.setattr(runtime.subprocess, "run", lambda cmd, **kwargs: _Completed())
        runnable, version = runtime._probe_opensees_delegate("/venv/bin/python")
        assert runnable is True
        assert version == ""

    def test_version_of_empty_when_the_solver_cannot_import(self, monkeypatch):
        """A solver import that fails makes the delegate unavailable."""

        class _Failed:
            returncode = 1
            stdout = "ImportError: actively excluded from Nuitka"

        monkeypatch.setattr(runtime.subprocess, "run", lambda cmd, **kwargs: _Failed())
        assert runtime.opensees_version_of("/venv/bin/python") == ""
        runnable, version = runtime._probe_opensees_delegate("/venv/bin/python")
        assert runnable is False
        assert version == ""


class TestOpenseesRunnable:
    def test_true_in_process(self, monkeypatch):
        monkeypatch.setattr(runtime, "opensees_available", lambda: True)
        assert runtime.opensees_runnable() is True

    def test_true_when_the_delegate_has_openseespy(self, monkeypatch):
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(runtime, "resolve_opensees_python", lambda explicit: "/venv/bin/python")
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", lambda python: (True, "3.8.0"))
        assert runtime.opensees_runnable() is True

    def test_false_when_no_usable_delegate(self, monkeypatch):
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)
        monkeypatch.setattr(runtime, "resolve_opensees_python", lambda explicit: "/venv/bin/python")
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", lambda python: (False, ""))
        assert runtime.opensees_runnable() is False

    def test_probe_cache_uses_the_resolved_interpreter(self, monkeypatch):
        """Repeated probes of one interpreter reuse the cache; a change re-probes."""
        monkeypatch.setattr(runtime, "_opensees_probe_cache", {})
        # Freeze the clock so the cache TTL cannot expire mid-test (a slow CI run
        # would otherwise re-probe and break the cache-reuse assertions).
        monkeypatch.setattr(runtime.time, "monotonic", lambda: 0.0)
        monkeypatch.setattr(runtime, "opensees_available", lambda: False)

        current = {"python": "/first/python"}
        probes = []

        def _resolve(explicit):
            return current["python"]

        def _probe(python):
            probes.append(python)
            version = {"/first/python": "3.8.0", "/second/python": "3.8.1"}.get(python, "")
            return bool(version), version

        monkeypatch.setattr(runtime, "resolve_opensees_python", _resolve)
        monkeypatch.setattr(runtime, "_probe_opensees_delegate", _probe)

        assert runtime.opensees_runnable() is True
        assert runtime.opensees_runnable() is True
        assert probes == ["/first/python"]  # cached — no re-probe

        current["python"] = "/second/python"  # env var changed → fresh probe
        assert runtime.opensees_runnable() is True
        assert probes == ["/first/python", "/second/python"]
