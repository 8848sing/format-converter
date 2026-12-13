# -*- coding: utf-8 -*-
"""format_ext.common — 新增格式转换共用的读写、命名与依赖工具。"""
from __future__ import annotations

import html
import importlib
import json
import os
import re
import tempfile
from pathlib import Path

from converters_legacy import ConvertError, unique_path

TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "utf-16", "utf-16-le", "utf-16-be", "latin-1")


def require(module: str, label: str = "", hint: str = ""):
    """导入可选依赖；失败时抛中文 ConvertError，而不是 ImportError。"""
    try:
        return importlib.import_module(module)
    except Exception as exc:  # noqa: BLE001 - 任何导入问题都转成可读错误
        name = label or module
        tail = f"（{hint}）" if hint else ""
        raise ConvertError(f"缺少 {name} 组件，无法完成该转换{tail}。") from exc


def decode_text(data: bytes) -> str:
    """尽量识别文本编码：优先 UTF-8（含 BOM），其次 GB18030，最后兜底替换。"""
    if not data:
        return ""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in TEXT_ENCODINGS:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def read_text(path) -> str:
    try:
        return decode_text(Path(path).read_bytes())
    except OSError as exc:
        raise ConvertError(f"无法读取 {Path(path).name}：{exc}") from exc


def _atomic_write(path: Path, data: bytes) -> Path:
    """先写 .part 再原子改名，避免中途失败留下半个文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        raise ConvertError(f"无法写入 {path.name}：{exc}") from exc
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return path


def write_text(path, text: str, encoding: str = "utf-8", newline: str = "") -> Path:
    if newline:
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
    return _atomic_write(Path(path), text.encode(encoding, errors="replace"))


def write_bytes(path, data: bytes) -> Path:
    return _atomic_write(Path(path), bytes(data))


def unique_out(out_dir, stem: str, ext: str) -> Path:
    """按「主名 + 目标扩展名」申请不冲突的输出路径。

    与 legacy 的 unique_path 共用占位表，并发转换时不会互相覆盖；
    这里额外支持 `.tar.gz` 这类复合扩展名（不会被插到中间去）。
    """
    ext = "." + str(ext).lstrip(".")
    base = Path(out_dir)
    base.mkdir(parents=True, exist_ok=True)
    index = 0
    while True:
        name = f"{stem}{ext}" if index == 0 else f"{stem}_{index}{ext}"
        candidate = base / name
        claimed = unique_path(candidate)
        if os.path.normcase(str(claimed)) == os.path.normcase(str(candidate)):
            return claimed
        index += 1


_ILLEGAL = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def safe_stem(value: str, fallback: str = "output", limit: int = 80) -> str:
    text = _ILLEGAL.sub("_", str(value or "")).strip().strip(".")
    text = re.sub(r"\s+", " ", text)
    if not text:
        text = fallback
    return text[:limit]


def html_to_text(markup: str) -> str:
    """把 HTML 片段转成纯文本；优先 lxml（容错好），没有就退化成正则。"""
    if not markup:
        return ""
    try:
        from lxml import html as lxml_html

        root = lxml_html.fromstring(markup)
        for node in root.xpath("//script|//style"):
            node.drop_tree()
        text = root.text_content()
        return re.sub(r"\n{3,}", "\n\n", text).strip()
    except Exception:
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", markup)
        text = re.sub(r"(?i)<br\s*/?>", "\n", text)
        text = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def as_json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def sniff_delimiter(text: str, default: str = ",") -> str:
    """从表格前几行猜分隔符：兼容欧洲常见的分号 CSV 与竖线分隔。"""
    lines = [line for line in text.splitlines() if line.strip()][:5]
    if not lines:
        return default
    best, best_score = default, -1
    for candidate in (",", ";", "\t", "|"):
        counts = [line.count(candidate) for line in lines]
        if counts and all(count > 0 for count in counts) and len(set(counts)) == 1:
            if counts[0] > best_score:
                best, best_score = candidate, counts[0]
    return best


def iter_existing(files):
    for item in files:
        path = Path(item)
        if path.is_file():
            yield path
        else:
            raise ConvertError(f"输入文件不存在：{path}")


def tmpdir(prefix: str = "fc-ext-"):
    """临时目录上下文：with tmpdir() as root: ..."""
    return tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)
