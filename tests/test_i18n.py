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


def test_languages_registry_and_chinese_catalogs():
    from fea_toolkit.i18n import LANGUAGES

    assert [code for code, _name in LANGUAGES] == [
        "en",
        "es",
        "ar",
        "zh-Hant-HK",
        "zh-Hans-CN",
    ]
    # Traditional (HK) and Simplified (Mainland) are distinct scripts.
    assert translate("Open", "zh-Hant-HK") == "開啟"
    assert translate("Open", "zh-Hans-CN") == "打开"
    assert translate("base shear", "zh-Hant-HK") == "底部剪力"
    assert translate("base shear", "zh-Hans-CN") == "基底剪力"
    assert translate("Loads", "zh-Hant-HK") == "荷載"
    assert translate("Loads", "zh-Hans-CN") == "荷载"


def test_is_rtl_flags_right_to_left_scripts():
    from fea_toolkit.i18n import RTL_LANGUAGES, is_rtl

    assert is_rtl("ar") is True
    assert is_rtl("he") is True
    assert is_rtl("fa") is True
    assert is_rtl("ur") is True
    assert is_rtl("en") is False
    assert is_rtl("es") is False
    assert is_rtl("zh-Hans-CN") is False
    # Arabic is a stub catalog but still flips the layout.
    assert "ar" in RTL_LANGUAGES


def test_every_registered_language_has_a_catalog():
    from fea_toolkit.i18n import CATALOGS, LANGUAGES

    for code, _name in LANGUAGES:
        if code == "en":
            continue  # English is the msgid, not a catalog entry
        assert code in CATALOGS, f"missing catalog for {code!r}"
        assert CATALOGS[code], f"empty catalog for {code!r}"


def test_tooltips_and_config_labels_translate():
    assert translate("Display settings: scales, quantities, load source, styles", "es") == (
        "Ajustes de visualización: escalas, cantidades, origen de carga, estilos"
    )
    assert translate("Draw the deformed shape", "zh-Hant-HK") == "繪製變形形狀"
    assert translate("Draw the deformed shape", "zh-Hans-CN") == "绘制变形形状"
    assert translate("Reset to defaults", "es") == "Restablecer valores predeterminados"
    assert translate("Reset to defaults", "zh-Hans-CN") == "重置为默认值"
    assert translate("Deform %", "zh-Hant-HK") == "變形 %"
    assert translate("Deform %", "zh-Hans-CN") == "变形 %"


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
