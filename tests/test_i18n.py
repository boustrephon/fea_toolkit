"""Tests for the i18n shim and the clause key/display split."""

import pytest

from fea_toolkit.capacity import CapacityResult
from fea_toolkit.i18n import (
    clause_display,
    get_language,
    set_language,
    set_language_from_config,
    tr,
    translate,
)


@pytest.fixture(autouse=True)
def _reset_language():
    """Keep the process-global language clean between tests."""
    set_language("en")
    yield
    set_language("en")


def test_translate_and_fallback():
    set_language("en")
    assert translate("base shear") == "base shear"
    assert translate("base shear", "es") == "cortante basal"
    # Untranslated strings fall back to English verbatim.
    assert translate("not in the catalog") == "not in the catalog"


def test_tr_is_translate_alias():
    assert tr is translate


def test_set_get_language():
    set_language("es")
    assert get_language() == "es"
    set_language("en")
    assert get_language() == "en"


def test_unknown_language_renders_english():
    set_language("xx")
    assert get_language() == "xx"
    assert translate("base shear") == "base shear"


def test_clause_display():
    assert clause_display("GB50010:6.2.10") == "GB 50010 §6.2.10"
    assert clause_display("GB50010:6.2.10", "es") == "GB 50010 §6.2.10"
    # Unknown keys render as-is — never a machine-translated substitution.
    assert clause_display("UNKNOWN:9.9") == "UNKNOWN:9.9"


def test_set_language_from_config():
    assert set_language_from_config({"language": "es"}) == "es"
    assert set_language_from_config({"display": {"language": "en"}}) == "en"
    assert set_language_from_config() == "en"
    assert set_language_from_config({}) == "en"


def test_capacity_result_clause_key_split():
    # Backward compatible: positional construction, English display, empty key.
    r = CapacityResult(100.0, "kN", "GB 50010 §6.2.10")
    assert r.governing_clause == "GB 50010 §6.2.10"
    assert r.clause_key == ""

    # With a stable key, the display is derived from the catalog.
    r = CapacityResult(100.0, "kN", "GB 50010 §6.2.10", clause_key="GB50010:6.2.10")
    assert r.clause_key == "GB50010:6.2.10"
    assert r.governing_clause_display() == "GB 50010 §6.2.10"
    assert r.governing_clause_display("es") == "GB 50010 §6.2.10"

    # No key → the display falls back to the English governing_clause.
    r = CapacityResult(100.0, "kN", "GB 50010 §6.2")
    assert r.governing_clause_display("es") == "GB 50010 §6.2"


def test_capacity_result_six_positional_args_keep_original_mapping():
    """The original six positional args map to value/units/clause/demand/dcr/extra.

    ``clause_key`` was appended after ``extra`` so existing positional
    constructions do not shift ``demand`` / ``dcr`` / ``extra``.
    """
    r = CapacityResult(100.0, "kN", "GB 50010 §6.2.10", 80.0, 0.8, {"h0": 0.5})
    assert r.value == 100.0
    assert r.units == "kN"
    assert r.governing_clause == "GB 50010 §6.2.10"
    assert r.demand == 80.0
    assert r.dcr == 0.8
    assert r.extra == {"h0": 0.5}
    assert r.clause_key == ""
