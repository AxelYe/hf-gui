"""Tests for the built-in documentation loader, Markdown renderer and page."""
from __future__ import annotations

import pytest

from hf_model_manager.docs import (
    current_markdown, heading_anchors, load_documents, parse_document, render_markdown,
)


def test_parse_document_builds_chapters_and_subsections_ignoring_code_fences():
    text = """# Title

Intro paragraph.

```bash
# not a heading
## also not a heading
```

## First Chapter

Body text.

### Sub One

More.

### Sub Two

End.

## Second Chapter

Done.
"""
    doc = parse_document("demo", text)
    assert doc.title == "Title"
    assert doc.intro.startswith("Intro paragraph.")
    assert "## also not a heading" in doc.intro
    assert [c.title for c in doc.chapters] == ["First Chapter", "Second Chapter"]
    assert doc.chapters[0].anchor == "demo-s1"
    assert [s.title for s in doc.chapters[0].subsections] == ["Sub One", "Sub Two"]
    assert doc.chapters[0].subsections[1].anchor == "demo-s1-2"
    assert doc.chapters[1].markdown.endswith("Done.")


def test_load_documents_includes_guide_and_llama_api_in_both_languages():
    zh = load_documents("zh_CN")
    assert [d.doc_id for d in zh] == ["guide", "llama-api"]
    assert "使用文档" in zh[0].title
    api_text = "".join(c.markdown for c in zh[1].chapters)
    assert "语音合成" in api_text and "语音识别" in api_text
    en = load_documents("en_US")
    assert [d.doc_id for d in en] == ["guide", "llama-api"]
    assert en[0].title == "User Guide"


def test_render_markdown_renders_tables_code_lists_and_escapes_html():
    doc = parse_document("demo", """# Demo

## API

| Name | Value |
| --- | --- |
| a | `x | y` |

```json
{"ok": true}
```

- one
  - nested
- two

> quote

<script>alert(1)</script>
""")
    markdown = current_markdown(doc, 0)
    html = render_markdown(markdown, heading_anchors(doc, 0))
    assert "demo-s1" in html
    assert "<table" in html and "Name" in html
    assert "x | y" in html
    assert '&quot;ok&quot;: true' in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "quote" in html


def test_docs_page_lists_documents_and_shows_selected_chapter(qt_app):
    from hf_model_manager.i18n import Translator
    from hf_model_manager.ui.context import AppContext
    from hf_model_manager.ui.pages.docs import DocsPage

    ctx = AppContext(hub=None, manager=None, store=None, i18n=Translator("zh_CN"))  # type: ignore[arg-type]
    page = DocsPage(ctx)
    assert page.tree.topLevelItemCount() == 2
    first = page.tree.topLevelItem(0)
    assert first.childCount() > 0
    page.tree.setCurrentItem(first.child(0))
    assert "快速开始" in page.viewer.toPlainText()
    api = page.tree.topLevelItem(1)
    page.tree.setCurrentItem(api.child(0))
    assert "基本约定" in page.viewer.toPlainText() or "基本" in page.viewer.toPlainText()
    page.retranslate()
    assert page.toc_label.text() == "文档目录"
    page.deleteLater()


@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])