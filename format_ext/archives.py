# -*- coding: utf-8 -*-
"""format_ext.archives — 压缩包格式互转与清单导出。

ZIP / TAR / TAR.GZ / TAR.BZ2 / TAR.XZ / 7Z 这几类按「解包 → 重新打包」处理；
.gz / .bz2 / .xz 单文件压缩流按「解压 → 重新压缩」处理。7z 依赖 py7zr
（纯 Python 实现），缺失时会给出中文提示而不是栈错误。
"""
from __future__ import annotations

import bz2
import csv
import gzip
import io
import json
import lzma
import os
import shutil
import tarfile
import time
import zipfile
from pathlib import Path, PurePosixPath

from .common import ConvertError, require, unique_out, write_text

ARCHIVE_EXTS = (
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".tbz", ".xz", ".txz", ".7z",
)
ARCHIVE_TARGETS = ("zip", "tar", "tar.gz", "7z", "tar.bz2", "tar.xz", "gz")

_EXT = {
    "zip": ".zip", "tar": ".tar", "tar.gz": ".tar.gz", "7z": ".7z",
    "tar.bz2": ".tar.bz2", "tar.xz": ".tar.xz", "gz": ".gz",
    "bz2": ".bz2", "xz": ".xz",
}

_SUFFIXES = (
    ".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2", ".tbz", ".txz",
    ".zip", ".tar", ".7z", ".gz", ".bz2", ".xz",
)

_ILLEGAL_NAME = '<>:"|?*\x00-\x1f'

# 防止误把超大压缩包/压缩炸弹解到磁盘上：条目数与解压后总量都设上限。
MAX_ENTRIES = 200_000
MAX_TOTAL_BYTES = 50 * 1024 ** 3


def _guard(entries: int, total: int) -> None:
    if entries > MAX_ENTRIES or total > MAX_TOTAL_BYTES:
        raise ConvertError(
            f"压缩包内容过大（{entries} 个文件，解压后约 {total / 1024 ** 3:.1f} GB），"
            "已停止以避免塞满磁盘"
        )


def base_stem(path: Path) -> str:
    name = path.name
    low = name.lower()
    for suffix in _SUFFIXES:
        if low.endswith(suffix):
            return name[: -len(suffix)] or name
    return path.stem


def archive_kind(path: Path) -> str:
    low = path.name.lower()
    for suffix in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if low.endswith(suffix):
            return suffix[1:]
    for suffix in (".tgz", ".tbz2", ".tbz", ".txz", ".zip", ".tar", ".7z", ".gz", ".bz2", ".xz"):
        if low.endswith(suffix):
            return suffix[1:]
    raise ConvertError(f"不是可识别的压缩包：{path.name}")


def _clean_component(name: str) -> str:
    text = "".join(ch if ch not in _ILLEGAL_NAME else "_" for ch in name).strip().strip(".")
    return text or "_"


def _safe_member(name: str) -> str | None:
    """把压缩包内路径转成安全的相对路径；越界/绝对路径返回 None。"""
    text = str(name).replace("\\", "/")
    pure = PurePosixPath(text)
    parts = [part for part in pure.parts if part not in ("", ".")]
    if not parts or pure.is_absolute() or ".." in parts:
        return None
    cleaned = [_clean_component(part) for part in parts]
    return "/".join(cleaned)


# ---------------------------------------------------------------------------
# 读取：把压缩包解到临时目录
# ---------------------------------------------------------------------------

def _extract_zip(path: Path, root: Path) -> int:
    count = 0
    total = 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            count += 1
            total += info.file_size
            _guard(count, total)
            relative = _safe_member(info.filename)
            if not relative:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink, 1024 * 1024)
    return count


def _extract_tar(path: Path, root: Path) -> int:
    count = 0
    total = 0
    with tarfile.open(path, "r:*") as tf:
        for member in tf:
            if not member.isfile():
                continue
            count += 1
            total += max(0, member.size)
            _guard(count, total)
            relative = _safe_member(member.name)
            if not relative:
                continue
            source = tf.extractfile(member)
            if source is None:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink, 1024 * 1024)
    return count


def _extract_7z(path: Path, root: Path) -> int:
    py7zr = require("py7zr", "7z 支持库 py7zr")
    try:
        with py7zr.SevenZipFile(str(path), mode="r") as zf:
            entries = zf.list()
            total = sum(max(0, int(getattr(item, "uncompressed", 0) or 0)) for item in entries)
            _guard(len(entries), total)
            zf.extractall(path=str(root))
    except ConvertError:
        raise
    except Exception as exc:  # noqa: BLE001 - 加密/损坏都由 py7zr 抛
        raise ConvertError(f"{path.name} 解包失败：{exc}") from exc
    count = 0
    for _, _, names in os.walk(root):
        count += len(names)
    return count


def _gzip_original_name(path: Path) -> str:
    """读 gzip 头里的 FNAME 字段；没有就用文件名去扩展名。"""
    try:
        with path.open("rb") as handle:
            header = handle.read(10)
            if len(header) < 10 or header[0:2] != b"\x1f\x8b":
                return ""
            flags = header[3]
            if not flags & 0x08:
                return ""
            handle.seek(10)
            if flags & 0x04:
                extra_len = int.from_bytes(handle.read(2), "little")
                handle.seek(extra_len, 1)
            raw = bytearray()
            while True:
                byte = handle.read(1)
                if not byte or byte == b"\x00":
                    break
                raw.extend(byte)
            name = raw.decode("latin-1")
            return name.replace("/", "_").replace("\\", "_")
    except OSError:
        return ""


def _extract_stream(path: Path, root: Path, kind: str) -> int:
    opener = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}[_EXT_TO_DOT[kind]]
    inner = base_stem(path) if kind != "gz" else (_gzip_original_name(path) or base_stem(path))
    inner = _clean_component(inner) or "data"
    target = root / inner
    target.parent.mkdir(parents=True, exist_ok=True)
    with opener(path, "rb") as source, target.open("wb") as sink:
        shutil.copyfileobj(source, sink, 1024 * 1024)
    _guard(1, target.stat().st_size)
    return 1


_EXT_TO_DOT = {".gz": ".gz", ".bz2": ".bz2", ".xz": ".xz", "gz": ".gz", "bz2": ".bz2", "xz": ".xz"}


def _extract_any(path: Path, root: Path) -> int:
    kind = archive_kind(path)
    if kind == "zip":
        return _extract_zip(path, root)
    if kind in ("tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tbz", "tar.xz", "txz"):
        return _extract_tar(path, root)
    if kind == "7z":
        return _extract_7z(path, root)
    if kind in ("gz", "bz2", "xz"):
        return _extract_stream(path, root, kind)
    raise ConvertError(f"暂不支持读取 .{kind} 压缩包")


# ---------------------------------------------------------------------------
# 写出：把目录重新打包
# ---------------------------------------------------------------------------

def _collect(root: Path) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for directory, _, names in os.walk(root):
        for name in names:
            full = Path(directory) / name
            relative = full.relative_to(root).as_posix()
            files.append((full, relative))
    files.sort(key=lambda item: item[1])
    return files


def _pack_zip(files, target: Path, root: Path):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for full, relative in files:
            zf.write(full, relative)


def _pack_tar(files, target: Path, root: Path, mode: str):
    with tarfile.open(target, mode) as tf:
        for full, relative in files:
            tf.add(full, arcname=relative, recursive=False)


def _pack_7z(files, target: Path, root: Path):
    py7zr = require("py7zr", "7z 支持库 py7zr")
    with py7zr.SevenZipFile(str(target), "w") as zf:
        for full, relative in files:
            zf.write(str(full), relative)


def _pack_stream(files, target: Path, root: Path, kind: str):
    if len(files) != 1:
        raise ConvertError(
            f".{kind} 是单文件压缩流，当前压缩包里有 {len(files)} 个文件；"
            "请改选 zip / tar.gz / 7z。"
        )
    full = files[0][0]
    if kind == "gz":
        with full.open("rb") as source, gzip.open(target, "wb", compresslevel=6) as sink:
            shutil.copyfileobj(source, sink, 1024 * 1024)
    elif kind == "bz2":
        with full.open("rb") as source, bz2.open(target, "wb", compresslevel=9) as sink:
            shutil.copyfileobj(source, sink, 1024 * 1024)
    else:
        with full.open("rb") as source, lzma.open(target, "wb") as sink:
            shutil.copyfileobj(source, sink, 1024 * 1024)


def _pack(files, target: Path, root: Path, kind: str):
    if kind == "zip":
        _pack_zip(files, target, root)
    elif kind == "tar":
        _pack_tar(files, target, root, "w")
    elif kind == "tar.gz":
        _pack_tar(files, target, root, "w:gz")
    elif kind == "tar.bz2":
        _pack_tar(files, target, root, "w:bz2")
    elif kind == "tar.xz":
        _pack_tar(files, target, root, "w:xz")
    elif kind == "7z":
        _pack_7z(files, target, root)
    elif kind in ("gz", "bz2", "xz"):
        _pack_stream(files, target, root, kind)
    else:
        raise ConvertError(f"暂不支持写入 .{kind} 压缩包")


def normalize_target(target: str) -> str:
    text = (target or "zip").lower().strip().lstrip(".")
    if text in ("tgz",):
        return "tar.gz"
    if text in ("tbz2", "tbz"):
        return "tar.bz2"
    if text in ("txz",):
        return "tar.xz"
    if text not in ARCHIVE_TARGETS:
        raise ConvertError(f"不支持的压缩包目标格式：{target}")
    return text


def convert_archives(files, out_dir: Path, target: str = "zip") -> list[Path]:
    import tempfile

    kind = normalize_target(target)
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            with tempfile.TemporaryDirectory(prefix="fc-arc-", ignore_cleanup_errors=True) as tmp:
                root = Path(tmp)
                count = _extract_any(path, root)
                if count == 0:
                    raise ConvertError(f"{path.name} 里没有可转换的文件")
                packed = _collect(root)
                out = unique_out(out_dir, base_stem(path), _EXT[kind])
                staging = out.with_name(out.name + ".part")
                try:
                    _pack(packed, staging, root, kind)
                    if not staging.exists() or staging.stat().st_size == 0:
                        raise ConvertError(f"{path.name} 重新打包失败：没有生成文件")
                    os.replace(staging, out)
                finally:
                    if staging.exists():
                        staging.unlink(missing_ok=True)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 压缩包转换失败：{exc}") from exc
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# 清单导出
# ---------------------------------------------------------------------------

def _list_zip(path: Path) -> list[dict]:
    rows = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            rows.append(
                {
                    "name": info.filename,
                    "size": info.file_size,
                    "compressed": info.compress_size,
                    "modified": "%04d-%02d-%02d %02d:%02d:%02d" % info.date_time,
                    "method": "store" if info.compress_type == zipfile.ZIP_STORED else "deflate",
                }
            )
    return rows


def _list_tar(path: Path) -> list[dict]:
    rows = []
    with tarfile.open(path, "r:*") as tf:
        for member in tf:
            rows.append(
                {
                    "name": member.name,
                    "size": member.size,
                    "compressed": None,
                    "modified": time.strftime(
                        "%Y-%m-%d %H:%M:%S", time.localtime(member.mtime or 0)
                    ),
                    "method": "tar",
                }
            )
    return rows


def _list_7z(path: Path) -> list[dict]:
    py7zr = require("py7zr", "7z 支持库 py7zr")
    rows = []
    with py7zr.SevenZipFile(str(path), "r") as zf:
        for info in zf.list():
            rows.append(
                {
                    "name": info.filename,
                    "size": info.uncompressed,
                    "compressed": info.compressed,
                    "modified": str(info.creationtime or ""),
                    "method": "7z",
                }
            )
    return rows


def archive_listing(path: Path) -> list[dict]:
    kind = archive_kind(path)
    if kind == "zip":
        rows = _list_zip(path)
    elif kind == "7z":
        rows = _list_7z(path)
    elif kind in ("tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tbz", "tar.xz", "txz"):
        rows = _list_tar(path)
    elif kind in ("gz", "bz2", "xz"):
        size = None
        if kind == "gz":
            # gzip 尾部 4 字节是解压后长度的低 32 位，不必为了清单把整个文件解一遍。
            try:
                with path.open("rb") as handle:
                    handle.seek(-4, os.SEEK_END)
                    size = int.from_bytes(handle.read(4), "little")
            except OSError:
                size = None
        else:
            try:
                with {".bz2": bz2.open, ".xz": lzma.open}[_EXT_TO_DOT[kind]](path, "rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
            except OSError:
                size = None
        rows = [{
            "name": base_stem(path),
            "size": size,
            "compressed": path.stat().st_size,
            "modified": "",
            "method": kind,
        }]
    else:
        raise ConvertError(f"暂不支持读取 .{kind} 压缩包")
    for row in rows:
        row["archive"] = path.name
    return rows


def export_archive_list(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target not in ("json", "csv"):
        raise ConvertError("压缩包清单只支持导出 json 或 csv")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            rows = archive_listing(path)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 读取清单失败：{exc}") from exc
        out = unique_out(out_dir, base_stem(path) + "_清单", target)
        if target == "json":
            text = json.dumps(rows, ensure_ascii=False, indent=2)
        else:
            buffer = io.StringIO()
            writer = csv.DictWriter(
                buffer, fieldnames=["archive", "name", "size", "compressed", "modified", "method"],
                lineterminator="\r\n",
            )
            writer.writeheader()
            writer.writerows(rows)
            text = buffer.getvalue()
        write_text(out, text)
        outs.append(out)
    return outs
