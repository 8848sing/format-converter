# -*- coding: utf-8 -*-
"""format_ext.ebook — 电子书转文本 / Markdown / HTML / Word。

支持 EPUB（zip + OPF spine）与 FB2（XML）。不依赖 Calibre：
EPUB 用标准库解包，XHTML 用 lxml 解析（打包里已有）；
FB2 是普通 XML，直接按章节读取。MOBI/AZW3 的压缩格式复杂且没有稳定的
纯 Python 解码器，这里不提供（description 里会写明）。
"""
from __future__ import annotations

import posixpath
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .common import ConvertError, html_to_text, read_text, require, unique_out, write_text

EBOOK_EXTS = (".epub", ".fb2")

_BLOCK_TAGS = {
    "h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6,
    "p": 0, "li": 0, "blockquote": 0, "pre": 0, "figcaption": 0, "td": 0,
}


@dataclass
class Ebook:
    title: str = ""
    author: str = ""
    language: str = ""
    blocks: list[tuple[int, str]] = field(default_factory=list)  # (标题级别, 文本)


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _html_blocks(markup: str) -> list[tuple[int, str]]:
    blocks: list[tuple[int, str]] = []
    try:
        from lxml import html as lxml_html

        root = lxml_html.fromstring(markup)
        body = root.body if root.body is not None else root
        for node in body.iter():
            if not isinstance(node.tag, str):
                continue
            tag = node.tag.lower()
            if tag not in _BLOCK_TAGS:
                continue
            text = re.sub(r"[ \t\u00a0]+", " ", node.text_content()).strip()
            if not text:
                continue
            if tag == "li":
                text = "• " + text
            blocks.append((_BLOCK_TAGS[tag], text))
    except Exception:  # noqa: BLE001 - lxml 缺失或 HTML 损坏时退化
        text = html_to_text(markup)
        for line in text.splitlines():
            line = line.strip()
            if line:
                blocks.append((0, line))
    return blocks


def _epub(path: Path) -> Ebook:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ConvertError(f"{path.name} 不是有效的 EPUB：{exc}") from exc
    with zf:
        names = set(zf.namelist())
        container_path = "META-INF/container.xml"
        if container_path not in names:
            raise ConvertError(f"{path.name} 缺少 META-INF/container.xml")
        try:
            container = ET.fromstring(zf.read(container_path))
        except ET.ParseError as exc:
            raise ConvertError(f"{path.name} 的 container.xml 解析失败：{exc}") from exc
        rootfile = None
        for node in container.iter():
            if node.tag.split("}")[-1] == "rootfile":
                rootfile = node.get("full-path")
                break
        if not rootfile or rootfile not in names:
            raise ConvertError(f"{path.name} 里找不到 OPF 文件")
        try:
            opf = ET.fromstring(zf.read(rootfile))
        except ET.ParseError as exc:
            raise ConvertError(f"{path.name} 的 OPF 解析失败：{exc}") from exc
        book = Ebook()
        manifest: dict[str, str] = {}
        spine: list[str] = []
        for node in opf.iter():
            tag = node.tag.split("}")[-1]
            if tag == "title" and not book.title and (node.text or "").strip():
                book.title = node.text.strip()
            elif tag == "creator" and not book.author and (node.text or "").strip():
                book.author = node.text.strip()
            elif tag == "language" and not book.language and (node.text or "").strip():
                book.language = node.text.strip()
            elif tag == "item":
                item_id = node.get("id")
                href = node.get("href")
                if item_id and href:
                    manifest[item_id] = href
            elif tag == "itemref":
                ref = node.get("idref")
                if ref:
                    spine.append(ref)
        base = posixpath.dirname(rootfile)
        if book.title:
            book.blocks.append((1, book.title))
        for index, ref in enumerate(spine, 1):
            href = manifest.get(ref)
            if not href:
                continue
            href = unquote(urlsplit(href).path or href)
            internal = posixpath.normpath(posixpath.join(base, href))
            if internal not in names:
                continue
            blocks = _html_blocks(_decode(zf.read(internal)))
            if not blocks:
                continue
            first_level = blocks[0][0]
            if first_level not in (1, 2):
                book.blocks.append((2, f"第 {index} 节"))
            book.blocks.extend(blocks)
    if not book.blocks:
        raise ConvertError(f"{path.name} 里没有可提取的正文")
    return book


def _strip_ns(tag: str) -> str:
    return tag.split("}")[-1].lower()


def _inner_text(elem) -> str:
    return re.sub(r"\s+", " ", "".join(elem.itertext())).strip()


def _fb2(path: Path) -> Ebook:
    try:
        root = ET.fromstring(path.read_bytes())
    except ET.ParseError as exc:
        raise ConvertError(f"{path.name} 不是有效的 FB2：{exc}") from exc
    book = Ebook()
    for node in root.iter():
        tag = _strip_ns(node.tag)
        if tag == "book-title" and not book.title:
            book.title = _inner_text(node)
        elif tag == "lang" and not book.language:
            book.language = _inner_text(node)
        elif tag == "author" and not book.author:
            parts = [_inner_text(child) for child in node if _strip_ns(child.tag) in ("first-name", "last-name")]
            book.author = " ".join(part for part in parts if part)

    def handle(elem, depth: int):
        tag = _strip_ns(elem.tag)
        if tag == "section":
            title_node = next((sub for sub in elem if _strip_ns(sub.tag) == "title"), None)
            if title_node is not None:
                title = _inner_text(title_node)
                if title:
                    book.blocks.append((min(1 + depth, 6), title))
            for sub in elem:
                if _strip_ns(sub.tag) != "title":
                    handle(sub, depth + 1)
        elif tag in ("p", "subtitle"):
            text = _inner_text(elem)
            if text:
                book.blocks.append((0, text))
        elif tag == "body":
            for sub in elem:
                handle(sub, depth)
        elif tag in ("epigraph", "poem", "stanza", "cite", "annotation", "title"):
            if tag == "title":
                text = _inner_text(elem)
                if text:
                    book.blocks.append((min(1 + depth, 6), text))
            else:
                for sub in elem:
                    handle(sub, depth + 1)
        else:
            for sub in elem:
                handle(sub, depth)

    for body in root:
        if _strip_ns(body.tag) == "body":
            handle(body, 0)
    if not book.title:
        book.title = path.stem
    if book.blocks:
        book.blocks.insert(0, (1, book.title))
    if not book.blocks:
        raise ConvertError(f"{path.name} 里没有可提取的正文")
    return book


def load_ebook(path: Path) -> Ebook:
    suffix = path.suffix.lower()
    if suffix == ".epub":
        return _epub(path)
    if suffix == ".fb2":
        return _fb2(path)
    raise ConvertError(f"暂不支持 .{suffix.lstrip('.')} 电子书（支持 EPUB / FB2）")


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------

def _render_text(book: Ebook) -> str:
    lines: list[str] = []
    if book.author:
        lines.append(book.author)
        lines.append("")
    for level, text in book.blocks:
        if level:
            if lines:
                lines.append("")
            lines.append(text)
            lines.append("")
        else:
            lines.append(text)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def _render_markdown(book: Ebook) -> str:
    lines: list[str] = []
    if book.title and (not book.blocks or book.blocks[0][1] != book.title):
        lines.append(f"# {book.title}")
        lines.append("")
    if book.author:
        lines.append(f"> {book.author}")
        lines.append("")
    for level, text in book.blocks:
        if level == 1:
            lines.append(f"# {text}")
        elif level == 2:
            lines.append(f"## {text}")
        elif level >= 3:
            lines.append(f"### {text}")
        else:
            lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml_escape(text: str) -> str:
    return _escape(str(text)).replace('"', "&quot;")


def _render_html(book: Ebook) -> str:
    parts = [
        "<!DOCTYPE html>",
        "<html><head><meta charset='utf-8'>",
        f"<title>{_escape(book.title)}</title>",
        "<style>body{max-width:820px;margin:32px auto;font-family:'Microsoft YaHei',serif;"
        "line-height:1.75;color:#222}h1{text-align:center}</style></head><body>",
    ]
    if book.author:
        parts.append(f"<p><em>{_escape(book.author)}</em></p>")
    for level, text in book.blocks:
        if level:
            parts.append(f"<h{min(level, 3)}>{_escape(text)}</h{min(level, 3)}>")
        elif text.startswith("• "):
            parts.append(f"<li>{_escape(text[2:])}</li>")
        else:
            parts.append(f"<p>{_escape(text)}</p>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def _render_docx(book: Ebook, out: Path) -> None:
    docx = require("docx", "Word 生成库 python-docx")
    document = docx.Document()
    title_added = False
    if book.title:
        document.add_heading(book.title, level=0)
        title_added = True
    if book.author:
        document.add_paragraph(book.author)
    for level, text in book.blocks:
        if level:
            if title_added and text == book.title:
                title_added = False
                continue
            document.add_heading(text, level=min(max(level, 1), 4))
        elif text.startswith("• "):
            document.add_paragraph(text[2:], style="List Bullet")
        else:
            document.add_paragraph(text)
    document.save(str(out))


def convert_ebook(files, out_dir: Path, target: str = "txt") -> list[Path]:
    target = (target or "txt").lower().lstrip(".")
    if target not in ("txt", "md", "html"):
        raise ConvertError("电子书支持输出 txt / md / html")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        book = load_ebook(path)
        out = unique_out(out_dir, path.stem, target)
        if target == "txt":
            write_text(out, _render_text(book))
        elif target == "md":
            write_text(out, _render_markdown(book))
        else:
            write_text(out, _render_html(book))
        outs.append(out)
    return outs


def convert_ebook_docx(files, out_dir: Path, target: str = "docx") -> list[Path]:
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        book = load_ebook(path)
        out = unique_out(out_dir, path.stem, "docx")
        try:
            _render_docx(book, out)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 生成 Word 失败：{exc}") from exc
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# Markdown / HTML / TXT → EPUB（生成电子书）
# ---------------------------------------------------------------------------

def _epub_title(text: str, fallback: str) -> str:
    match = re.search(r"^\s*#\s+(.+?)\s*$", text, re.MULTILINE)
    if match:
        return re.sub(r"[*_`]", "", match.group(1)).strip()
    match = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.IGNORECASE | re.DOTALL)
    if match:
        return re.sub(r"<[^>]+>", "", match.group(1)).strip()
    return fallback


def _epub_body_html(text: str, suffix: str) -> str:
    if suffix in (".html", ".htm"):
        match = re.search(r"<body[^>]*>(.*?)</body>", text, re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1)
        return re.sub(
            r"(?is)<!DOCTYPE[^>]*>|</?html[^>]*>|<head.*?</head>", "", text
        )
    markdown = require("markdown", "Markdown 渲染库 markdown")
    return markdown.markdown(
        text,
        extensions=["extra", "tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )


def _epub_xhtml(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" lang="zh">\n'
        f"<head><meta charset=\"utf-8\"/><title>{_xml_escape(title)}</title>"
        '<link rel="stylesheet" href="style.css" type="text/css"/></head>\n'
        f"<body>{body}</body>\n</html>\n"
    )


_EPUB_CONTAINER = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_EPUB_STYLE = """body { font-family: "Microsoft YaHei", "Noto Sans CJK SC", serif;
  line-height: 1.75; margin: 1.2em; color: #222; }
h1, h2, h3 { line-height: 1.35; margin-top: 1.2em; }
p { margin: 0.55em 0; text-indent: 0; }
pre { background: #f5f6f8; padding: 0.7em; overflow: auto; }
table { border-collapse: collapse; }
td, th { border: 1px solid #ccd; padding: 0.35em 0.6em; }
blockquote { color: #555; border-left: 3px solid #ccc; margin-left: 0; padding-left: 0.8em; }
"""


def text_to_epub(files, out_dir: Path) -> list[Path]:
    """把 Markdown / HTML / TXT 打包成 EPUB 3（单章，标题取第一个一级标题）。"""
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        text = read_text(path)
        if not text.strip():
            raise ConvertError(f"{path.name} 是空文件")
        title = _epub_title(text, path.stem) or path.stem
        body = _epub_body_html(text, path.suffix.lower())
        if not body.strip():
            raise ConvertError(f"{path.name} 里没有可写入的正文")
        identifier = f"urn:uuid:{uuid.uuid4()}"
        opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{identifier}</dc:identifier>
    <dc:title>{_xml_escape(title)}</dc:title>
    <dc:language>zh</dc:language>
    <dc:creator>格式转换工具</dc:creator>
    <meta property="dcterms:modified">2024-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="chapter1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="style" href="style.css" media-type="text/css"/>
  </manifest>
  <spine>
    <itemref idref="chapter1"/>
  </spine>
</package>
"""
        nav = (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops" lang="zh">'
            "<head><title>目录</title></head><body>"
            '<nav epub:type="toc" id="toc"><h1>目录</h1><ol>'
            f'<li><a href="chapter1.xhtml">{_xml_escape(title)}</a></li>'
            "</ol></nav></body></html>\n"
        )
        out = unique_out(out_dir, path.stem, "epub")
        staging = out.with_name(out.stem + ".part.epub")
        try:
            with zipfile.ZipFile(staging, "w") as archive:
                info = zipfile.ZipInfo("mimetype")
                info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, "application/epub+zip")
                archive.writestr("META-INF/container.xml", _EPUB_CONTAINER, zipfile.ZIP_DEFLATED)
                archive.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
                archive.writestr("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
                archive.writestr("OEBPS/style.css", _EPUB_STYLE, zipfile.ZIP_DEFLATED)
                archive.writestr(
                    "OEBPS/chapter1.xhtml",
                    _epub_xhtml(title, body),
                    zipfile.ZIP_DEFLATED,
                )
            staging.replace(out)
        finally:
            if staging.exists():
                staging.unlink(missing_ok=True)
        outs.append(out)
    return outs
