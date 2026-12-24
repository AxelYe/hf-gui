from __future__ import annotations

import json
import string
from pathlib import Path

import pytest

import hf_model_manager.i18n as i18n_module
from hf_model_manager.config import SUPPORTED_LANGUAGES
from hf_model_manager.i18n import Translator, ensure_locale_files

PROJECT_LOCALE = Path(__file__).resolve().parents[1] / "locale"


def _load(code: str) -> dict[str, str]:
    return json.loads((PROJECT_LOCALE / f"{code}.json").read_text(encoding="utf-8"))


def _fields(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def test_locale_files_have_matching_keys_and_placeholders():
    zh = _load("zh_CN")
    en = _load("en_US")
    assert zh and en
    assert set(zh) == set(en), f"keys differ: {set(zh) ^ set(en)}"
    for key, value in zh.items():
        assert isinstance(value, str) and value.strip(), f"empty zh_CN value for {key}"
        assert isinstance(en[key], str) and en[key].strip(), f"empty en_US value for {key}"
        assert _fields(value) == _fields(en[key]), f"placeholders differ for {key}"
    # the bundled copies must stay in sync with the project-root copies
    bundled = Path(i18n_module.__file__).resolve().parent / "resources" / "locale"
    for code in SUPPORTED_LANGUAGES:
        assert (bundled / f"{code}.json").read_text(encoding="utf-8") == (PROJECT_LOCALE / f"{code}.json").read_text(encoding="utf-8")


def test_ensure_locale_files_copies_missing_only(tmp_path):
    target = tmp_path / "locale"
    ensure_locale_files(target)
    for code in SUPPORTED_LANGUAGES:
        assert (target / f"{code}.json").is_file()

    # user edits are preserved
    custom = target / "zh_CN.json"
    custom.write_text('{"hello": "自定义"}', encoding="utf-8")
    ensure_locale_files(target)
    assert json.loads(custom.read_text(encoding="utf-8")) == {"hello": "自定义"}


def test_translator_lookup_format_and_fallback(tmp_path, monkeypatch):
    (tmp_path / "zh_CN.json").write_text(
        json.dumps({"_comment": "ignored", "greet": "你好 {name}", "only_zh": "只有中文", "bad": "坏 {name}", "num": 3}),
        encoding="utf-8",
    )
    (tmp_path / "en_US.json").write_text(
        json.dumps({"greet": "Hello {name}", "only_en": "English only", "bad": "bad {name}"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(i18n_module, "locale_dir", lambda: tmp_path)
    monkeypatch.setattr(i18n_module, "bundled_locale_dir", lambda: tmp_path)

    t = Translator("zh_CN")
    assert t.language == "zh_CN"
    assert t.tr("greet", name="小明") == "你好 小明"
    assert t.tr("only_en") == "English only"  # falls back to en_US
    assert t.tr("missing.key") == "missing.key"
    assert t.tr("bad") == "坏 {name}"  # bad placeholder is returned as-is
    assert t.tr("greet", other="x") == "你好 {name}"
    assert t("greet", name="A") == "你好 A"
    assert t.tr("num") == "3"
    assert t.available_languages() == [("zh_CN", "简体中文"), ("en_US", "English")]

    seen = []
    t.languageChanged.connect(seen.append)
    t.set_language("en_US")
    assert seen == ["en_US"]
    assert t.tr("greet", name="Bob") == "Hello Bob"
    t.set_language("en_US")
    assert seen == ["en_US"]  # no signal when unchanged
    t.set_language("fr_FR")
    assert t.language == "zh_CN"
    assert seen == ["en_US", "zh_CN"]

    # reload picks up edited files
    (tmp_path / "zh_CN.json").write_text(json.dumps({"greet": "嗨 {name}"}), encoding="utf-8")
    t.reload()
    assert t.tr("greet", name="X") == "嗨 X"
    assert seen[-1] == "zh_CN"


def test_translator_bundled_fallback_when_files_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n_module, "locale_dir", lambda: tmp_path / "does-not-exist")
    bundled = Path(i18n_module.__file__).resolve().parent / "resources" / "locale"
    monkeypatch.setattr(i18n_module, "bundled_locale_dir", lambda: bundled)
    t = Translator("zh_CN")
    assert t.tr("app.title") != "app.title"
    assert t.tr("this.key.does.not.exist") == "this.key.does.not.exist"


def test_translator_fills_keys_missing_from_old_external_file(tmp_path, monkeypatch):
    (tmp_path / "zh_CN.json").write_text(json.dumps({"app.title": "我的标题"}), encoding="utf-8")
    (tmp_path / "en_US.json").write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setattr(i18n_module, "locale_dir", lambda: tmp_path)
    t = Translator("zh_CN")
    # User edits win, missing keys come from the built-in copy of the same language.
    assert t.tr("app.title") == "我的标题"
    assert t.tr("nav.settings") != "nav.settings"
    # The external file itself is not rewritten.
    assert json.loads((tmp_path / "zh_CN.json").read_text(encoding="utf-8")) == {"app.title": "我的标题"}
