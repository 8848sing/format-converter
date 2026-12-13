# -*- coding: utf-8 -*-
"""format_ext.svg — SVG 渲染。

把 SVG 先交给 svglib 转成矢量 PDF（reportlab），再用 pypdfium2 栅格化，
因此不需要 cairo / Inkscape / rsvg 之类的原生依赖。所有图片类转换都会
自动支持 .svg 输入（见 converters_legacy._open_image）。

中文文字：svglib 默认字体没有中文字形，这里在检测到 CJK 字符时把
font-family 统一映射到系统里的黑体（simhei.ttf），避免中文变成空白。
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from .common import ConvertError, read_text, require, unique_out

SVG_EXTS = (".svg",)

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_FONT_FAMILY_ATTR = re.compile(r"""font-family\s*=\s*(["']).*?\1""", re.IGNORECASE)
_FONT_FAMILY_CSS = re.compile(r"font-family\s*:\s*[^;\"'}]+", re.IGNORECASE)

_FONT_NAME = "SVGCJK"
_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\Deng.ttf"),
    Path(r"C:\Windows\Fonts\simkai.ttf"),
)
_font_ready = False


def _ensure_cjk_font() -> None:
    """首次渲染中文 SVG 时注册一次中文字体。"""
    global _font_ready
    if _font_ready:
        return
    _font_ready = True
    path = next((candidate for candidate in _FONT_CANDIDATES if candidate.exists()), None)
    if path is None:
        return
    try:
        from svglib import fonts

        fonts.register_font_family(_FONT_NAME, str(path), str(path))
    except Exception:  # noqa: BLE001 - 字体注册失败时退回默认字体
        pass


def _prepare_svg(path: Path) -> Path:
    """返回可交给 svglib 的文件；中文 SVG 会把字体统一改成内置中文字体。"""
    text = read_text(path)
    if not _CJK_RE.search(text):
        return path
    _ensure_cjk_font()
    text = _FONT_FAMILY_ATTR.sub(f'font-family="{_FONT_NAME}"', text)
    text = _FONT_FAMILY_CSS.sub(f"font-family:{_FONT_NAME}", text)
    handle = tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False, encoding="utf-8")
    try:
        handle.write(text)
    finally:
        handle.close()
    return Path(handle.name)


def _load_drawing(path: Path):
    svg2rlg = require("svglib.svglib", "SVG 渲染库 svglib").svg2rlg
    temporary = None
    try:
        prepared = _prepare_svg(path)
        if prepared != path:
            temporary = prepared
        drawing = svg2rlg(str(prepared))
    except ConvertError:
        raise
    except Exception as exc:  # noqa: BLE001 - svglib 对不支持的 SVG 特性会抛各种异常
        raise ConvertError(f"{path.name} 不是可渲染的 SVG：{exc}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    if drawing is None or not getattr(drawing, "width", 0) or not getattr(drawing, "height", 0):
        raise ConvertError(f"{path.name} 没有可渲染的尺寸信息")
    return drawing


def render_svg(path: Path, max_dimension: int = 1800):
    """把 SVG 渲染为 PIL 图像（白底 RGB），供图片转换流程使用。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ConvertError("缺少图像库 Pillow，无法渲染 SVG。") from exc
    drawing = _load_drawing(path)
    pdfium = require("pypdfium2", "PDF 渲染库 pypdfium2")
    render_pdf = require("reportlab.graphics.renderPDF", "PDF 生成库 reportlab")
    with tempfile.TemporaryDirectory(prefix="fc-svg-") as folder:
        vector = Path(folder) / "vector.pdf"
        try:
            render_pdf.drawToFile(drawing, str(vector))
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 生成矢量 PDF 失败：{exc}") from exc
        document = pdfium.PdfDocument(str(vector))
        try:
            if len(document) == 0:
                raise ConvertError(f"{path.name} 渲染结果为空")
            page = document[0]
            try:
                scale = max(0.25, min(6.0, max_dimension / max(drawing.width, drawing.height)))
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil()
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            document.close()
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGBA", image.size, (255, 255, 255, 255))
        background.alpha_composite(image)
        image = background.convert("RGB")
    else:
        image = image.convert("RGB")
    return image


def svg_to_pdf(files, out_dir: Path) -> list[Path]:
    """SVG → 矢量 PDF（不栅格化，适合 logo、图表、打印）。"""
    render_pdf = require("reportlab.graphics.renderPDF", "PDF 生成库 reportlab")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        drawing = _load_drawing(path)
        out = unique_out(out_dir, path.stem, "pdf")
        staging = out.with_name(out.stem + ".part.pdf")
        try:
            render_pdf.drawToFile(drawing, str(staging))
            if not staging.exists() or staging.stat().st_size == 0:
                raise ConvertError(f"{path.name} 生成 PDF 失败")
            staging.replace(out)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 转 PDF 失败：{exc}") from exc
        finally:
            staging.unlink(missing_ok=True)
        outs.append(out)
    return outs
