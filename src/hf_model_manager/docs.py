"""Built-in user documentation: resource loading, TOC parsing and Markdown rendering."""
from __future__ import annotations

import html
import re
import sys
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Sequence

from .paths import app_dir

DOCUMENT_SPECS: tuple[tuple[str, str], ...] = (
    ("guide", "guide.md"),
    ("llama-api", "llama-cpp-serve-api.md"),
)
_LANGUAGES = ("zh_CN", "en_US")
_FALLBACK_LANGUAGE = "zh_CN"

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_LIST_RE = re.compile(r"^(\s*)([-+*]|\d+[.)])[ \t]+(.*)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_TABLE_SEP_RE = re.compile(r"^:?-{2,}:?$")
_CODE_SPAN_RE = re.compile(r"\x60([^\x60]+)\x60")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


@dataclass(frozen=True)
class DocHeading:
    title: str
    anchor: str


@dataclass(frozen=True)
class DocChapter:
    title: str
    anchor: str
    markdown: str
    subsections: tuple[DocHeading, ...] = ()


@dataclass(frozen=True)
class DocDocument:
    doc_id: str
    title: str
    anchor: str
    intro: str
    chapters: tuple[DocChapter, ...] = ()


def _clean_title(text: str) -> str:
    text = text.strip().replace("\x60", "").replace("**", "")
    return re.sub(r"\s+", " ", text).strip()


def _fence_opener(line: str) -> str | None:
    stripped = line.lstrip()
    for marker in ("\x60\x60\x60", "~~~"):
        if stripped.startswith(marker):
            return marker
    return None


def parse_document(doc_id: str, text: str) -> DocDocument:
    """Split a Markdown document into intro, chapters and subsections."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = doc_id
    title_index = -1
    fence: str | None = None
    for index, line in enumerate(lines):
        opener = _fence_opener(line)
        if opener is not None:
            if fence is None:
                fence = opener
            elif opener == fence:
                fence = None
            continue
        if fence is not None:
            continue
        match = _HEADING_RE.match(line)
        if match and len(match.group(1)) == 1:
            title = _clean_title(match.group(2)) or doc_id
            title_index = index
            break
    body_start = title_index + 1 if title_index >= 0 else 0

    chapter_starts: list[tuple[int, str]] = []
    fence = None
    for index in range(body_start, len(lines)):
        line = lines[index]
        opener = _fence_opener(line)
        if opener is not None:
            if fence is None:
                fence = opener
            elif opener == fence:
                fence = None
            continue
        if fence is not None:
            continue
        match = _HEADING_RE.match(line)
        if match and len(match.group(1)) == 2:
            chapter_starts.append((index, _clean_title(match.group(2))))

    first_chapter = chapter_starts[0][0] if chapter_starts else len(lines)
    intro = "\n".join(lines[body_start:first_chapter]).strip()
    chapters: list[DocChapter] = []
    for chapter_number, (start, chapter_title) in enumerate(chapter_starts, start=1):
        end = chapter_starts[chapter_number][0] if chapter_number < len(chapter_starts) else len(lines)
        anchor = f"{doc_id}-s{chapter_number}"
        chapter_lines = lines[start:end]
        sub_titles: list[str] = []
        fence = None
        for line in chapter_lines[1:]:
            opener = _fence_opener(line)
            if opener is not None:
                if fence is None:
                    fence = opener
                elif opener == fence:
                    fence = None
                continue
            if fence is not None:
                continue
            match = _HEADING_RE.match(line)
            if match and len(match.group(1)) == 3:
                sub_titles.append(_clean_title(match.group(2)))
        subsections = tuple(
            DocHeading(title=sub_title, anchor=f"{anchor}-{sub_number}")
            for sub_number, sub_title in enumerate(sub_titles, start=1)
        )
        chapters.append(DocChapter(
            title=chapter_title,
            anchor=anchor,
            markdown="\n".join(chapter_lines).strip(),
            subsections=subsections,
        ))
    return DocDocument(
        doc_id=doc_id,
        title=title,
        anchor=f"{doc_id}-intro",
        intro=intro,
        chapters=tuple(chapters),
    )


def _docs_candidates() -> list[Path]:
    candidates: list[Path] = []
    try:
        root = resources.files("hf_model_manager").joinpath("resources/docs")
        with resources.as_file(root) as path:
            candidates.append(Path(path))
    except Exception:  # noqa: BLE001 - compiled/frozen loaders may not support resources
        pass
    compiled = globals().get("__compiled__")
    runtime = getattr(compiled, "python_runtime_dir", None) if compiled is not None else None
    if runtime:
        candidates.append(Path(str(runtime)) / "docs")
        candidates.append(Path(str(runtime)) / "hf_model_manager" / "resources" / "docs")
    if sys.executable:
        candidates.append(Path(sys.executable).resolve().parent / "docs")
    main_file = getattr(sys.modules.get("__main__"), "__file__", "") or ""
    if main_file:
        candidates.append(Path(main_file).resolve().parent / "docs")
    candidates.append(app_dir() / "docs")
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _read_doc(filename: str, language: str, root: Path | None = None) -> str:
    roots = [root] if root is not None else _docs_candidates()
    languages = [language] if language in _LANGUAGES else []
    if _FALLBACK_LANGUAGE not in languages:
        languages.append(_FALLBACK_LANGUAGE)
    if "en_US" not in languages:
        languages.append("en_US")
    for candidate in roots:
        if candidate is None:
            continue
        for code in languages:
            try:
                path = candidate / code / filename
                if path.is_file():
                    return path.read_text(encoding="utf-8")
            except (OSError, ValueError):
                continue
    return ""


def load_documents(language: str, root: Path | None = None) -> list[DocDocument]:
    """Load all built-in documents for *language*, falling back to zh_CN."""
    docs: list[DocDocument] = []
    for doc_id, filename in DOCUMENT_SPECS:
        text = _read_doc(filename, language, root)
        if text:
            docs.append(parse_document(doc_id, text))
    return docs


def heading_anchors(doc: DocDocument, chapter_index: int) -> list[tuple[int, str, str]]:
    """Anchors for the Markdown fragment shown for *chapter_index* (-1 is intro)."""
    if chapter_index < 0:
        return [(1, doc.title, doc.anchor)]
    chapter = doc.chapters[chapter_index]
    anchors = [(2, chapter.title, chapter.anchor)]
    anchors.extend((3, sub.title, sub.anchor) for sub in chapter.subsections)
    return anchors


def current_markdown(doc: DocDocument, chapter_index: int) -> str:
    if chapter_index < 0:
        if doc.intro:
            return f"# {doc.title}\n\n{doc.intro}"
        return f"# {doc.title}"
    return doc.chapters[chapter_index].markdown


def _default_colors() -> dict[str, str]:
    return {
        "text": "#1A2233",
        "muted": "#5C6880",
        "faint": "#8994A9",
        "border": "#D9E0EC",
        "border_light": "#B9C4D8",
        "surface": "#FFFFFF",
        "surface2": "#F2F5FB",
        "surface3": "#E5EAF4",
        "accent": "#4F6EF7",
        "code_bg": "#EEF2F9",
        "head_bg": "#E8EDFA",
        "quote_bg": "#F4F6FC",
    }


def _inline(text: str, colors: dict[str, str]) -> str:
    tokens: list[str] = []

    def _hide_code(match: re.Match[str]) -> str:
        code = html.escape(match.group(1))
        code_html = (
            f'<span style="font-family:Consolas,Menlo,monospace; font-size:9.5pt; '
            f'background-color:{colors["code_bg"]}; color:{colors["text"]};">&nbsp;{code}&nbsp;</span>'
        )
        tokens.append(code_html)
        return f"\x00C{len(tokens) - 1}\x00"

    text = _CODE_SPAN_RE.sub(_hide_code, text)
    text = html.escape(text)
    text = _LINK_RE.sub(
        lambda m: (
            f'<a href="{m.group(2)}" style="color:{colors["accent"]}; text-decoration:none;">'
            f"{m.group(1)}</a>"
        ),
        text,
    )
    text = _BOLD_RE.sub(
        lambda m: f'<span style="font-weight:700; color:{colors["text"]};">{m.group(1)}</span>',
        text,
    )
    for index, token in enumerate(tokens):
        text = text.replace(f"\x00C{index}\x00", token)
    return text


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    in_code = False
    index = 0
    while index < len(stripped):
        char = stripped[index]
        if char == "\\" and index + 1 < len(stripped) and stripped[index + 1] == "|":
            current.append("|")
            index += 2
            continue
        if char == "\x60":
            in_code = not in_code
        if char == "|" and not in_code:
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return cells


def _is_table_separator(line: str) -> bool:
    if "-" not in line or "|" not in line:
        return False
    cells = _split_table_row(line)
    return bool(cells) and all(_TABLE_SEP_RE.match(cell.strip()) for cell in cells)


def _table_alignments(line: str) -> list[str]:
    alignments: list[str] = []
    for cell in _split_table_row(line):
        cell = cell.strip()
        if cell.startswith(":") and cell.endswith(":"):
            alignments.append("center")
        elif cell.endswith(":"):
            alignments.append("right")
        else:
            alignments.append("left")
    return alignments


def _render_code(code: str, colors: dict[str, str]) -> str:
    escaped = html.escape(code)
    return (
        f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{colors["code_bg"]}" '
        f'style="margin-top:8px; margin-bottom:12px; border-collapse:collapse;"><tr><td>'
        f'<pre style="margin:0; font-family:Consolas,Menlo,monospace; font-size:9.5pt; '
        f'color:{colors["text"]};">{escaped}</pre></td></tr></table>'
    )


def _render_table(header: list[str], alignments: list[str], rows: list[list[str]],
                  colors: dict[str, str]) -> str:
    def cell_html(tag: str, text: str, align: str, head: bool) -> str:
        bg = f' bgcolor="{colors["head_bg"]}"' if head else f' bgcolor="{colors["surface"]}"'
        weight = "font-weight:600; " if head else ""
        return (
            f'<{tag} align="{align}"{bg} style="padding:6px 8px; {weight}'
            f'color:{colors["text"]}; font-size:9.5pt;">'
            f'<p style="margin:2px 0; line-height:140%;">{_inline(text, colors)}</p></{tag}>'
        )

    parts = [
        f'<table width="100%" cellspacing="0" cellpadding="0" border="1" '
        f'style="margin-top:8px; margin-bottom:12px; border-collapse:collapse; '
        f'border-color:{colors["border"]};">'
    ]
    parts.append("<tr>")
    for index, text in enumerate(header):
        align = alignments[index] if index < len(alignments) else "left"
        parts.append(cell_html("th", text, align, True))
    parts.append("</tr>")
    for row in rows:
        parts.append("<tr>")
        for index in range(len(header)):
            text = row[index] if index < len(row) else ""
            align = alignments[index] if index < len(alignments) else "left"
            parts.append(cell_html("td", text, align, False))
        parts.append("</tr>")
    parts.append("</table>")
    return "".join(parts)


@dataclass
class _ListNode:
    ordered: bool
    text: str
    children: list["_ListNode"]


def _render_list_nodes(nodes: Sequence[_ListNode], colors: dict[str, str]) -> str:
    parts: list[str] = []
    index = 0
    while index < len(nodes):
        ordered = nodes[index].ordered
        group: list[_ListNode] = []
        while index < len(nodes) and nodes[index].ordered == ordered:
            group.append(nodes[index])
            index += 1
        tag = "ol" if ordered else "ul"
        parts.append(f'<{tag} style="margin-top:4px; margin-bottom:8px; margin-left:20px;">')
        for node in group:
            parts.append(
                f'<li style="margin-bottom:4px; line-height:150%; color:{colors["text"]};">'
                f'{_inline(node.text, colors)}'
            )
            if node.children:
                parts.append(_render_list_nodes(node.children, colors))
            parts.append("</li>")
        parts.append(f"</{tag}>")
    return "".join(parts)


def _read_list(lines: list[str], start: int, colors: dict[str, str]) -> tuple[str, int]:
    roots: list[_ListNode] = []
    stack: list[tuple[int, _ListNode]] = []
    index = start
    while index < len(lines):
        line = lines[index]
        match = _LIST_RE.match(line)
        if match:
            indent = len(match.group(1).expandtabs(4))
            marker = match.group(2)
            node = _ListNode(ordered=marker[0].isdigit(), text=match.group(3).strip(), children=[])
            while stack and indent <= stack[-1][0]:
                stack.pop()
            if stack:
                stack[-1][1].children.append(node)
            else:
                roots.append(node)
            stack.append((indent, node))
            index += 1
            continue
        if line.strip() and line[:1].isspace() and stack:
            stack[-1][1].text = f"{stack[-1][1].text} {line.strip()}"
            index += 1
            continue
        break
    return _render_list_nodes(roots, colors), index


def _starts_block(lines: list[str], index: int) -> bool:
    line = lines[index]
    if not line.strip():
        return True
    if _fence_opener(line) is not None or _HEADING_RE.match(line):
        return True
    if line.lstrip().startswith(">") or _LIST_RE.match(line) or _HR_RE.match(line):
        return True
    if "|" in line and index + 1 < len(lines) and _is_table_separator(lines[index + 1]):
        return True
    return False


def render_markdown(text: str, anchors: Sequence[tuple[int, str, str]] = (),
                    colors: dict[str, str] | None = None) -> str:
    """Render the Markdown subset used by the built-in docs into Qt rich-text HTML."""
    palette = dict(_default_colors())
    if colors:
        palette.update(colors)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    anchor_list = list(anchors)
    anchor_pos = 0
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        opener = _fence_opener(line)
        if opener is not None:
            index += 1
            code_lines: list[str] = []
            while index < len(lines):
                current = lines[index]
                if _fence_opener(current) == opener:
                    index += 1
                    break
                code_lines.append(current)
                index += 1
            out.append(_render_code("\n".join(code_lines), palette))
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            raw_title = heading.group(2).strip()
            clean = _clean_title(raw_title)
            anchor = ""
            if anchor_pos < len(anchor_list):
                want_level, want_title, want_anchor = anchor_list[anchor_pos]
                if want_level == level and want_title == clean:
                    anchor = want_anchor
                    anchor_pos += 1
            size = {1: "18pt", 2: "14pt", 3: "11.5pt", 4: "10.5pt"}.get(level, "10pt")
            top = {1: "2px", 2: "4px", 3: "6px", 4: "4px"}.get(level, "4px")
            bottom = {1: "10px", 2: "8px", 3: "6px", 4: "4px"}.get(level, "4px")
            anchor_html = f'<a name="{anchor}"></a>' if anchor else ""
            out.append(
                f'{anchor_html}<p style="font-size:{size}; font-weight:700; '
                f'color:{palette["text"]}; margin-top:{top}; margin-bottom:{bottom};">'
                f"{_inline(raw_title, palette)}</p>"
            )
            index += 1
            continue
        if line.lstrip().startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].lstrip().startswith(">"):
                content = lines[index].lstrip()[1:]
                if content.startswith(" "):
                    content = content[1:]
                quote_lines.append(content)
                index += 1
            paragraphs: list[str] = []
            current: list[str] = []
            for qline in quote_lines:
                if qline.strip():
                    current.append(qline.strip())
                elif current:
                    paragraphs.append(" ".join(current))
                    current = []
            if current:
                paragraphs.append(" ".join(current))
            out.append(
                f'<blockquote style="margin-left:10px; margin-right:0px; margin-top:6px; '
                f'margin-bottom:10px;">'
            )
            for paragraph in paragraphs:
                out.append(
                    f'<p style="margin-top:3px; margin-bottom:6px; line-height:150%; '
                    f'color:{palette["muted"]};">{_inline(paragraph, palette)}</p>'
                )
            out.append("</blockquote>")
            continue
        if _HR_RE.match(line):
            out.append(f'<hr style="color:{palette["border"]};" />')
            index += 1
            continue
        if "|" in line and index + 1 < len(lines) and _is_table_separator(lines[index + 1]):
            header = _split_table_row(line)
            alignments = _table_alignments(lines[index + 1])
            index += 2
            rows: list[list[str]] = []
            while index < len(lines):
                row_line = lines[index]
                if not row_line.strip() or "|" not in row_line:
                    break
                if _fence_opener(row_line) is not None or _HEADING_RE.match(row_line):
                    break
                rows.append(_split_table_row(row_line))
                index += 1
            out.append(_render_table(header, alignments, rows, palette))
            continue
        if _LIST_RE.match(line):
            rendered, index = _read_list(lines, index, palette)
            out.append(rendered)
            continue
        paragraph_lines = [line.strip()]
        index += 1
        while index < len(lines) and not _starts_block(lines, index):
            paragraph_lines.append(lines[index].strip())
            index += 1
        out.append(
            f'<p style="margin-top:4px; margin-bottom:10px; line-height:150%; '
            f'color:{palette["text"]};">{_inline(" ".join(paragraph_lines), palette)}</p>'
        )
    return "".join(out)
