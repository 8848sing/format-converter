# -*- coding: utf-8 -*-
"""format_ext.extras — 原有类别里的补充转换。

* 表格：XLSX / CSV / TSV → HTML 表格 / Markdown 表格 / TSV；
* 文本：Markdown ↔ HTML；
* 图片：单图生成多尺寸 ICO、多图合成多页 TIFF；
* 音视频：视频按 1 秒 1 帧导出图片序列。
"""
from __future__ import annotations

import csv
import html
import io
import re
import subprocess
from pathlib import Path

from .common import ConvertError, read_text, require, unique_out, write_text

TABLE_EXTS = (".xlsx", ".csv", ".tsv")
TABLE_TARGETS = ("html", "md", "tsv")

TEXT_MARKUP_EXTS = (".md", ".markdown", ".html", ".htm")
TEXT_MARKUP_TARGETS = ("html", "md")

VIDEO_FRAME_EXTS = (
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv", ".flv", ".ts", ".mts", ".m2ts", ".3gp",
    ".ogv", ".mxf", ".vob",
)
TIFF_SPLIT_TARGETS = ("png", "jpg")
SUBTITLE_TARGETS = ("srt", "vtt", "ass")


# ---------------------------------------------------------------------------
# 表格
# ---------------------------------------------------------------------------

def _read_xlsx(path: Path) -> tuple[list[str], list[list]]:
    openpyxl = require("openpyxl", "Excel 读写库 openpyxl")
    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"{path.name} 读取失败：{exc}") from exc
    try:
        sheet = workbook.active
        rows = []
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if value is None else value for value in row]
            if any(str(cell).strip() for cell in cells):
                rows.append(cells)
    finally:
        workbook.close()
    if not rows:
        raise ConvertError(f"{path.name} 的工作表是空的")
    header = [str(cell) if cell != "" else f"列{index + 1}" for index, cell in enumerate(rows[0])]
    body = [list(row) + [""] * (len(header) - len(row)) for row in rows[1:]]
    return header, body


def _read_delimited(path: Path, delimiter: str) -> tuple[list[str], list[list]]:
    reader = csv.reader(io.StringIO(read_text(path)), delimiter=delimiter)
    rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not rows:
        raise ConvertError(f"{path.name} 是空表")
    header = [str(cell).strip() or f"列{index + 1}" for index, cell in enumerate(rows[0])]
    body = [list(row) + [""] * (len(header) - len(row)) for row in rows[1:]]
    return header, body


def read_table(path: Path) -> tuple[list[str], list[list]]:
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        return _read_xlsx(path)
    if suffix == ".tsv":
        return _read_delimited(path, "\t")
    if suffix == ".csv":
        return _read_delimited(path, ",")
    raise ConvertError(f"不支持的表格格式：{path.name}")


def _dump_html(header: list[str], body: list[list], title: str) -> str:
    def cell(value) -> str:
        return html.escape(str(value), quote=True)

    parts = [
        "<!DOCTYPE html>",
        "<html><head><meta charset='utf-8'>",
        f"<title>{cell(title)}</title>",
        "<style>table{border-collapse:collapse;font-family:'Microsoft YaHei',sans-serif}"
        "th,td{border:1px solid #ccd;padding:6px 10px;text-align:left}"
        "th{background:#f0f4fa}tr:nth-child(even){background:#fafbfd}</style>",
        "</head><body>",
        "<table>",
        "<thead><tr>" + "".join(f"<th>{cell(item)}</th>" for item in header) + "</tr></thead>",
        "<tbody>",
    ]
    for row in body:
        parts.append("<tr>" + "".join(f"<td>{cell(item)}</td>" for item in row) + "</tr>")
    parts.extend(["</tbody>", "</table>", "</body></html>"])
    return "\n".join(parts) + "\n"


def _dump_markdown(header: list[str], body: list[list]) -> str:
    def cell(value) -> str:
        return str(value).replace("|", "\\|").replace("\n", "<br>")

    lines = ["| " + " | ".join(cell(item) for item in header) + " |"]
    lines.append("| " + " | ".join("---" for _ in header) + " |")
    for row in body:
        lines.append("| " + " | ".join(cell(item) for item in row) + " |")
    return "\n".join(lines) + "\n"


def _dump_tsv(header: list[str], body: list[list]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="\t", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(body)
    return buffer.getvalue()


def _dump_csv(header: list[str], body: list[list]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=",", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(body)
    return buffer.getvalue()


def convert_table_text(files, out_dir: Path, target: str = "html") -> list[Path]:
    target = (target or "html").lower().lstrip(".")
    if target not in TABLE_TARGETS + ("csv",):
        raise ConvertError("表格只支持输出 html / md / tsv / csv")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        header, body = read_table(path)
        if target == "html":
            payload, extension = _dump_html(header, body, path.stem), ".html"
        elif target == "md":
            payload, extension = _dump_markdown(header, body), ".md"
        elif target == "csv":
            payload, extension = _dump_csv(header, body), ".csv"
        else:
            payload, extension = _dump_tsv(header, body), ".tsv"
        out = unique_out(out_dir, path.stem, extension)
        write_text(out, payload, encoding="utf-8-sig" if target in ("tsv", "csv") else "utf-8")
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# Markdown / HTML
# ---------------------------------------------------------------------------

def _markdown_to_html(text: str, title: str) -> str:
    markdown = require("markdown", "Markdown 渲染库 markdown")
    body = markdown.markdown(
        text,
        extensions=["extra", "tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )
    return (
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        "<style>body{max-width:860px;margin:32px auto;font-family:'Microsoft YaHei',sans-serif;"
        "line-height:1.75;color:#222}pre{background:#f5f6f8;padding:12px;overflow:auto}"
        "table{border-collapse:collapse}td,th{border:1px solid #ccd;padding:6px 10px}"
        "code{background:#f2f3f5;padding:2px 4px;border-radius:3px}</style>"
        f"</head><body>\n{body}\n</body></html>\n"
    )


def _html_to_markdown(markup: str) -> str:
    """HTML → Markdown（自带实现，避免引入 GPL 的 html2text）。

    覆盖标题、段落、列表（含嵌套）、引用、代码块、表格、链接、图片和
    粗体/斜体/行内代码。解析用 lxml，保留容错；lxml 不可用时退回纯文本。
    """
    try:
        from lxml import html as lxml_html
    except ImportError:
        from .common import html_to_text

        return html_to_text(markup).strip() + "\n"
    root = lxml_html.fromstring(markup)
    for node in root.xpath("//script|//style|//head"):
        node.drop_tree()
    text = _block_markdown(root)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def _tag_of(node) -> str:
    return node.tag.lower() if isinstance(node.tag, str) else ""


def _clean_inline(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", text or "").strip()


def _inline_markdown(node) -> str:
    parts: list[str] = []
    if node.text:
        parts.append(node.text)
    for child in node:
        tag = _tag_of(child)
        inner = _inline_markdown(child)
        stripped = inner.strip()
        if tag in ("strong", "b"):
            parts.append(f"**{stripped}**" if stripped else "")
        elif tag in ("em", "i"):
            parts.append(f"*{stripped}*" if stripped else "")
        elif tag == "code":
            parts.append(f"`{stripped}`" if stripped else "")
        elif tag == "a":
            href = (child.get("href") or "").strip()
            parts.append(f"[{stripped}]({href})" if href and stripped else inner)
        elif tag == "img":
            src = (child.get("src") or "").strip()
            alt = _clean_inline(child.get("alt") or "")
            if src:
                parts.append(f"![{alt}]({src})")
        elif tag == "br":
            parts.append("\n")
        else:
            parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def _inline_without_lists(node) -> str:
    parts: list[str] = []
    if node.text:
        parts.append(node.text)
    for child in node:
        if _tag_of(child) in ("ul", "ol"):
            continue
        parts.append(_inline_markdown(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def _list_markdown(node, ordered: bool, depth: int) -> str:
    lines: list[str] = []
    items = [child for child in node if _tag_of(child) == "li"]
    for index, item in enumerate(items, 1):
        marker = f"{index}." if ordered else "-"
        text = _clean_inline(_inline_without_lists(item)).replace("\n", " ")
        lines.append("  " * depth + f"{marker} {text}".rstrip())
        for child in item:
            tag = _tag_of(child)
            if tag in ("ul", "ol"):
                lines.append(_list_markdown(child, tag == "ol", depth + 1))
    return "\n".join(line for line in lines if line.strip())


def _table_markdown(node) -> str:
    rows = node.xpath(".//tr")
    cells: list[list[str]] = []
    for row in rows:
        values = [
            _clean_inline(_inline_markdown(cell)).replace("|", "\\|")
            for cell in row
            if _tag_of(cell) in ("td", "th")
        ]
        if values:
            cells.append(values)
    if not cells:
        return ""
    width = max(len(row) for row in cells)
    cells = [row + [""] * (width - len(row)) for row in cells]
    lines = [
        "| " + " | ".join(cells[0]) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    for row in cells[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _block_markdown(node) -> str:
    chunks: list[str] = []
    for child in node:
        tag = _tag_of(child)
        if tag in ("script", "style", "head", "nav", "footer"):
            continue
        if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
            title = _clean_inline(_inline_markdown(child))
            if title:
                chunks.append("#" * int(tag[1]) + " " + title)
        elif tag == "p":
            text = _clean_inline(_inline_markdown(child))
            if text:
                chunks.append(text)
        elif tag == "pre":
            content = (child.text_content() or "").rstrip("\n")
            if content.strip():
                chunks.append("```\n" + content + "\n```")
        elif tag in ("ul", "ol"):
            listing = _list_markdown(child, tag == "ol", 0)
            if listing.strip():
                chunks.append(listing)
        elif tag == "table":
            table = _table_markdown(child)
            if table:
                chunks.append(table)
        elif tag == "blockquote":
            inner = _block_markdown(child).strip()
            if inner:
                chunks.append("\n".join("> " + line if line else ">" for line in inner.splitlines()))
        elif tag == "hr":
            chunks.append("---")
        elif tag in ("div", "section", "article", "main", "body", "html", "figure", "header"):
            inner = _block_markdown(child).strip()
            if inner:
                chunks.append(inner)
        else:
            text = _clean_inline(_inline_markdown(child))
            if text:
                chunks.append(text)
    return "\n\n".join(chunk for chunk in chunks if chunk.strip())


def convert_markup(files, out_dir: Path, target: str = "html") -> list[Path]:
    target = (target or "html").lower().lstrip(".")
    if target not in TEXT_MARKUP_TARGETS:
        raise ConvertError("文本标记只能输出 html 或 md")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        text = read_text(path)
        suffix = path.suffix.lower()
        if target == "html":
            if suffix in (".html", ".htm"):
                raise ConvertError(f"{path.name} 已经是 HTML，不需要再转 HTML")
            payload = _markdown_to_html(text, path.stem)
        else:
            if suffix in (".md", ".markdown"):
                raise ConvertError(f"{path.name} 已经是 Markdown，不需要再转 Markdown")
            payload = _html_to_markdown(text)
        out = unique_out(out_dir, path.stem, target)
        write_text(out, payload)
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# 图片补充
# ---------------------------------------------------------------------------

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _open_pil_image(path: Path):
    """统一打开图片：SVG 先栅格化，其它交给 Pillow 并立即加载。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ConvertError("缺少图像库 Pillow。") from exc
    if path.suffix.lower() == ".svg":
        from .svg import render_svg

        return render_svg(path)
    try:
        image = Image.open(str(path))
        image.load()
        return image
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"无法读取图片 {path.name}：{exc}") from exc


def images_to_multi_ico(files, out_dir: Path) -> list[Path]:
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            image = _open_pil_image(path)
            try:
                rgb = image.convert("RGBA")
                limit = max(rgb.size)
                sizes = [(size, size) for size in ICO_SIZES if size <= max(limit, 16)]
                out = unique_out(out_dir, path.stem, "ico")
                rgb.save(str(out), format="ICO", sizes=sizes)
            finally:
                image.close()
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 生成 ICO 失败：{exc}") from exc
        outs.append(out)
    return outs


def images_to_multipage_tiff(files, out_dir: Path) -> list[Path]:
    if len(files) < 1:
        raise ConvertError("没有可合并的图片")
    out = unique_out(out_dir, "合并图片", "tiff")
    images = []
    try:
        for item in files:
            original = _open_pil_image(Path(item))
            try:
                images.append(original.convert("RGB"))
            finally:
                original.close()
        images[0].save(
            str(out), format="TIFF", save_all=True, append_images=images[1:],
            compression="tiff_deflate",
        )
    except ConvertError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"合成多页 TIFF 失败：{exc}") from exc
    finally:
        for image in images:
            try:
                image.close()
            except Exception:  # noqa: BLE001
                pass
    return [out]


def split_multipage_image(files, out_dir: Path, target: str = "png") -> list[Path]:
    """多页 TIFF / 多帧图片 → 每页一张 PNG / JPG。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ConvertError("缺少图像库 Pillow，无法拆分多页图片。") from exc
    target = (target or "png").lower().lstrip(".")
    if target not in TIFF_SPLIT_TARGETS:
        raise ConvertError("多页图片只能拆成 png 或 jpg")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            with Image.open(str(path)) as image:
                frames = int(getattr(image, "n_frames", 1) or 1)
                if frames <= 1:
                    raise ConvertError(f"{path.name} 只有一页，不需要拆分（请直接走图片格式互转）")
                for index in range(frames):
                    image.seek(index)
                    has_alpha = "A" in image.getbands()
                    frame = image.convert("RGBA" if has_alpha and target == "png" else "RGB")
                    out = unique_out(out_dir, f"{path.stem}_{index + 1:03d}", target)
                    try:
                        if target == "jpg":
                            frame.save(str(out), "JPEG", quality=95)
                        else:
                            frame.save(str(out), "PNG")
                    finally:
                        frame.close()
                    outs.append(out)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 拆分失败：{exc}") from exc
    return outs


def table_to_xlsx(files, out_dir: Path) -> list[Path]:
    """CSV / TSV → XLSX（openpyxl 直接写，不经过 LibreOffice）。"""
    openpyxl = require("openpyxl", "Excel 读写库 openpyxl")
    from openpyxl.utils import get_column_letter

    outs: list[Path] = []
    for item in files:
        path = Path(item)
        header, body = read_table(path)
        try:
            workbook = openpyxl.Workbook()
            sheet = workbook.active
            sheet.title = "数据"
            sheet.append(header)
            for row in body:
                sheet.append([_excel_value(value) for value in row])
            for column_index, title in enumerate(header, 1):
                longest = max(
                    [len(str(title))]
                    + [len(str(row[column_index - 1])) for row in body if column_index - 1 < len(row)]
                )
                letter = get_column_letter(column_index)
                sheet.column_dimensions[letter].width = min(48, max(8, longest + 2))
            sheet.freeze_panes = "A2"
            out = unique_out(out_dir, path.stem, "xlsx")
            workbook.save(str(out))
            workbook.close()
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 生成 Excel 失败：{exc}") from exc
        outs.append(out)
    return outs


def _excel_value(value):
    text = str(value)
    if re.fullmatch(r"-?\d+", text):
        try:
            return int(text)
        except ValueError:
            return text
    if re.fullmatch(r"-?\d+\.\d+", text):
        try:
            return float(text)
        except ValueError:
            return text
    return text


def extract_subtitles(files, out_dir: Path, target: str = "srt") -> list[Path]:
    """从视频容器里提取第一条内嵌字幕轨，转成 SRT / VTT / ASS。"""
    from converters_legacy import find_ffmpeg

    target = (target or "srt").lower().lstrip(".")
    if target not in SUBTITLE_TARGETS:
        raise ConvertError("提取字幕只支持 srt / vtt / ass")
    codec = {"srt": "srt", "vtt": "webvtt", "ass": "ass"}[target]
    ffmpeg = find_ffmpeg()
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        out = unique_out(out_dir, path.stem, target)
        # 临时文件必须保留目标扩展名，FFmpeg 靠扩展名推断封装格式。
        staging = out.with_name(out.stem + ".part" + out.suffix)
        command = [
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(path), "-map", "0:s:0", "-c:s", codec, str(staging),
        ]
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise ConvertError(f"{path.name} 提取字幕超时") from exc
        detail = (result.stderr or b"").decode("utf-8", errors="replace").strip()
        if result.returncode != 0:
            if "matches no streams" in detail or "Stream map" in detail:
                raise ConvertError(
                    f"{path.name} 里没有内嵌字幕轨（或者只有图形字幕，无法转成文字）"
                )
            if "Subtitle encoding" in detail or "Decoder (codec" in detail:
                raise ConvertError(
                    f"{path.name} 的字幕是图形字幕（PGS / VobSub），不能转成 SRT 文字"
                )
            lines = [line for line in detail.splitlines() if line.strip()]
            raise ConvertError(f"{path.name} 提取字幕失败：{lines[-1] if lines else result.returncode}")
        if not staging.exists() or staging.stat().st_size == 0:
            staging.unlink(missing_ok=True)
            raise ConvertError(f"{path.name} 没有提取到字幕内容")
        staging.replace(out)
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# 视频 → 图片序列
# ---------------------------------------------------------------------------

def video_to_frames(files, out_dir: Path, target: str = "jpg") -> list[Path]:
    from converters_legacy import find_ffmpeg

    target = (target or "jpg").lower().lstrip(".")
    if target not in ("jpg", "png"):
        raise ConvertError("视频抽帧只支持 jpg / png")
    ffmpeg = find_ffmpeg()
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        if path.suffix.lower() not in VIDEO_FRAME_EXTS:
            raise ConvertError(f"{path.name} 不是可抽帧的视频格式")
        prefix = path.stem
        counter = 0
        while (Path(out_dir) / f"{prefix}_0001.{target}").exists():
            counter += 1
            prefix = f"{path.stem}_{counter}"
        pattern = Path(out_dir) / f"{prefix}_%04d.{target}"
        command = [
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(path),
            "-vf", "fps=1",
            "-frames:v", "300",
        ]
        if target == "jpg":
            command += ["-q:v", "3"]
        command.append(str(pattern))
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=3600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise ConvertError(f"{path.name} 抽帧超时（>1 小时）") from exc
        if result.returncode != 0:
            detail = (result.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()
            raise ConvertError(f"{path.name} 抽帧失败：{detail[-1] if detail else result.returncode}")
        produced = sorted(Path(out_dir).glob(f"{prefix}_[0-9][0-9][0-9][0-9].{target}"))
        if not produced:
            raise ConvertError(f"{path.name} 没有生成任何帧（视频可能过短）")
        outs.extend(produced)
    return outs
