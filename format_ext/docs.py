# -*- coding: utf-8 -*-
"""format_ext.docs — PDF / DOCX 的「文本化」直转。

* PDF → Markdown / HTML / TXT：pdfplumber 取文字层与表格，按段落和页组织；
* DOCX → Markdown / HTML / TXT：python-docx 按文档顺序读标题、列表、表格。

这两条路径都不经过 LibreOffice，速度快、对纯文本内容稳定；扫描件 PDF 没有
文字层，输出会是空的（和 PDF 转纯文本的既有行为一致）。
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import ConvertError, require, unique_out, write_text

DOC_PDF_EXTS = (".pdf",)
DOC_WORD_EXTS = (".docx",)
DOC_TARGETS = ("md", "html", "txt")

_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_SENTENCE_END = "。！？；：.!?;:"


def _needs_space(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if _CJK.match(left) or _CJK.match(right):
        return False
    return True


def _join_lines(lines: list[str]) -> list[str]:
    """把 PDF 的短行合并成段落：中文直接相连，英文之间补空格。"""
    blocks: list[str] = []
    buffer: list[str] = []

    def flush():
        if not buffer:
            return
        text = buffer[0]
        for line in buffer[1:]:
            text += (" " if _needs_space(text[-1], line[0]) else "") + line
        blocks.append(text)
        buffer.clear()

    for raw in lines:
        line = raw.strip()
        if not line:
            flush()
            continue
        buffer.append(line)
        if line[-1] in _SENTENCE_END:
            flush()
    flush()
    return blocks


def _escape_html(text: str) -> str:
    return (
        str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _table_markdown(rows: list[list]) -> str:
    cleaned = [
        ["" if cell is None else str(cell).replace("\n", " ").replace("|", "\\|") for cell in row]
        for row in rows
        if any(cell not in (None, "") for cell in row)
    ]
    if not cleaned:
        return ""
    width = max(len(row) for row in cleaned)
    cleaned = [row + [""] * (width - len(row)) for row in cleaned]
    lines = ["| " + " | ".join(cleaned[0]) + " |", "| " + " | ".join("---" for _ in range(width)) + " |"]
    for row in cleaned[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 统一的内容模型：blocks = [("h", 级别, 文本) | ("p", 0, 文本) | ("li", 0, 文本) | ("table", 0, rows)]
# ---------------------------------------------------------------------------

def _render(blocks: list[tuple], target: str, title: str) -> str:
    target = target.lower()
    if target == "md":
        parts = [f"# {title}", ""]
        for kind, level, payload in blocks:
            if kind == "h":
                parts.extend(["#" * min(max(level, 1), 6) + f" {payload}", ""])
            elif kind == "li":
                parts.extend([f"- {payload}", ""])
            elif kind == "table":
                table = _table_markdown(payload)
                if table:
                    parts.extend([table, ""])
            else:
                parts.extend([str(payload), ""])
        return "\n".join(parts).strip() + "\n"
    if target == "html":
        parts = [
            "<!DOCTYPE html>",
            "<html><head><meta charset='utf-8'>",
            f"<title>{_escape_html(title)}</title>",
            "<style>body{max-width:860px;margin:32px auto;font-family:'Microsoft YaHei',sans-serif;"
            "line-height:1.75;color:#222}table{border-collapse:collapse}"
            "td,th{border:1px solid #ccd;padding:6px 10px}th{background:#f0f4fa}</style>",
            "</head><body>",
            f"<h1>{_escape_html(title)}</h1>",
        ]
        for kind, level, payload in blocks:
            if kind == "h":
                tag = f"h{min(max(level, 1), 6)}"
                parts.append(f"<{tag}>{_escape_html(payload)}</{tag}>")
            elif kind == "li":
                parts.append(f"<li>{_escape_html(payload)}</li>")
            elif kind == "table":
                rows = [
                    ["" if cell is None else str(cell) for cell in row]
                    for row in payload
                    if any(cell not in (None, "") for cell in row)
                ]
                if not rows:
                    continue
                parts.append("<table>")
                parts.append("<thead><tr>" + "".join(f"<th>{_escape_html(cell)}</th>" for cell in rows[0]) + "</tr></thead>")
                parts.append("<tbody>")
                for row in rows[1:]:
                    parts.append("<tr>" + "".join(f"<td>{_escape_html(cell)}</td>" for cell in row) + "</tr>")
                parts.extend(["</tbody>", "</table>"])
            else:
                parts.append(f"<p>{_escape_html(payload)}</p>")
        parts.append("</body></html>")
        return "\n".join(parts) + "\n"
    # txt
    parts = [title, ""]
    for kind, _level, payload in blocks:
        if kind == "table":
            for row in payload:
                cells = ["" if cell is None else str(cell).replace("\n", " ") for cell in row]
                if any(cells):
                    parts.append("\t".join(cells))
            parts.append("")
        else:
            parts.extend([str(payload), ""])
    return "\n".join(parts).strip() + "\n"


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def pdf_blocks(path: Path) -> list[tuple]:
    pdfplumber = require("pdfplumber", "PDF 解析库 pdfplumber")
    blocks: list[tuple] = []
    try:
        with pdfplumber.open(str(path)) as pdf:
            if not pdf.pages:
                raise ConvertError(f"{path.name} 是空 PDF")
            for number, page in enumerate(pdf.pages, 1):
                blocks.append(("h", 2, f"第 {number} 页"))
                try:
                    text = page.extract_text() or ""
                except Exception:  # noqa: BLE001 - 单页异常不影响其它页
                    text = ""
                for paragraph in _join_lines(text.splitlines()):
                    blocks.append(("p", 0, paragraph))
                try:
                    tables = page.extract_tables() or []
                except Exception:  # noqa: BLE001
                    tables = []
                for table in tables:
                    if table and any(any(cell for cell in row) for row in table):
                        blocks.append(("table", 0, table))
    except ConvertError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"{path.name} 读取 PDF 失败：{exc}") from exc
    return blocks


def convert_pdf_text(files, out_dir: Path, target: str = "md") -> list[Path]:
    target = (target or "md").lower().lstrip(".")
    if target not in DOC_TARGETS:
        raise ConvertError("PDF 文本化只支持 md / html / txt")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        blocks = pdf_blocks(path)
        payload = _render(blocks, target, path.stem)
        out = unique_out(out_dir, path.stem, target)
        write_text(out, payload)
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

def _docx_inline(paragraph) -> str:
    parts: list[str] = []
    for run in paragraph.runs:
        text = run.text or ""
        if not text:
            continue
        if run.bold and text.strip():
            stripped = text.strip()
            leading = text[: len(text) - len(text.lstrip())]
            trailing = text[len(text.rstrip()) :]
            text = f"{leading}**{stripped}**{trailing}"
        if run.italic and text.strip():
            stripped = text.strip()
            leading = text[: len(text) - len(text.lstrip())]
            trailing = text[len(text.rstrip()) :]
            text = f"{leading}*{stripped}*{trailing}"
        parts.append(text)
    return "".join(parts).strip()


def _docx_style(paragraph) -> tuple[str, int, str]:
    try:
        style = (paragraph.style.name or "").strip()
    except Exception:  # noqa: BLE001
        style = ""
    low = style.lower()
    match = re.search(r"heading\s*(\d+)", low)
    if match:
        return "h", int(match.group(1)), ""
    if low in ("title", "subtitle"):
        return "h", 1, ""
    if low.startswith("list bullet") or low.startswith("list paragraph"):
        return "li", 0, "- "
    if low.startswith("list number"):
        return "li", 0, "1. "
    return "p", 0, ""


def docx_blocks(path: Path) -> list[tuple]:
    docx = require("docx", "Word 读写库 python-docx")
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"{path.name} 读取失败：{exc}") from exc
    blocks: list[tuple] = []
    body = document.element.body
    for child in body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            text = _docx_inline(paragraph)
            if not text:
                continue
            kind, level, prefix = _docx_style(paragraph)
            if kind == "li":
                blocks.append(("li", 0, text))
            elif kind == "h":
                blocks.append(("h", level, text))
            else:
                blocks.append(("p", 0, text))
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            rows = []
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    cells.append(" ".join(part.strip() for part in cell.text.splitlines() if part.strip()))
                rows.append(cells)
            if rows:
                blocks.append(("table", 0, rows))
    return blocks


def convert_docx(files, out_dir: Path, target: str = "md") -> list[Path]:
    target = (target or "md").lower().lstrip(".")
    if target not in DOC_TARGETS:
        raise ConvertError("Word 文本化只支持 md / html / txt")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        blocks = docx_blocks(path)
        if not blocks:
            raise ConvertError(f"{path.name} 里没有可提取的文字")
        title = path.stem
        if blocks[0][0] == "h" and blocks[0][1] <= 2:
            title = blocks[0][2]
            blocks = blocks[1:]
        payload = _render(blocks, target, title)
        out = unique_out(out_dir, path.stem, target)
        write_text(out, payload)
        outs.append(out)
    return outs
