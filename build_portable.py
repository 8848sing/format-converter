# -*- coding: utf-8 -*-
"""build_portable.py — 把主程序 + FFmpeg + LibreOffice 打成单文件 exe。

用法：

    python build_portable.py [--tools PATH] [--core PATH] [--out PATH]

产物：dist/format-converter-portable.exe
结构：[C# 启动器][payload.zip][footer]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOOTER = struct.Struct("<8sQQ32s")
MAGIC = b"FCPORT1\0"


def human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def build_payload(core: Path, tools: Path, docs: list[Path], target: Path, version: str) -> None:
    started = time.time()
    files = 0
    total = 0
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True
    ) as archive:
        archive.writestr("version.txt", version)
        if core.is_dir():
            for folder, _dirs, names in os.walk(core):
                for name in names:
                    full = Path(folder) / name
                    relative = full.relative_to(core).as_posix()
                    archive.write(full, f"app/{relative}")
                    files += 1
                    total += full.stat().st_size
                    if files % 2000 == 0:
                        print(f"  已打包 {files} 个文件 / {human(total)}", flush=True)
        else:
            archive.write(core, "app/format-converter.exe")
            files += 1
            total += core.stat().st_size
        for doc in docs:
            if doc.exists():
                archive.write(doc, f"docs/{doc.name}")
                files += 1
                total += doc.stat().st_size
        for folder, _dirs, names in os.walk(tools):
            for name in names:
                full = Path(folder) / name
                relative = full.relative_to(tools).as_posix()
                archive.write(full, f"tools/{relative}")
                files += 1
                total += full.stat().st_size
                if files % 2000 == 0:
                    print(f"  已打包 {files} 个文件 / {human(total)}", flush=True)
    elapsed = time.time() - started
    print(
        f"  payload: {files} 个文件，原始 {human(total)}，压缩后 {human(target.stat().st_size)}，"
        f"耗时 {elapsed:.1f}s"
    )


def digest_of(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(8 * 1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def assemble(launcher: Path, payload: Path, out: Path, digest: str) -> None:
    launcher_size = launcher.stat().st_size
    payload_size = payload.stat().st_size
    with out.open("wb") as sink:
        with launcher.open("rb") as source:
            while True:
                chunk = source.read(8 * 1024 * 1024)
                if not chunk:
                    break
                sink.write(chunk)
        with payload.open("rb") as source:
            while True:
                chunk = source.read(8 * 1024 * 1024)
                if not chunk:
                    break
                sink.write(chunk)
        sink.write(
            FOOTER.pack(MAGIC, launcher_size, payload_size, digest[:32].encode("ascii"))
        )
    print(
        f"  单文件: {out}  {human(out.stat().st_size)}  "
        f"(启动器 {human(launcher_size)} + 数据 {human(payload_size)})"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--core", default=str(ROOT / "dist" / "app"))
    parser.add_argument("--tools", default=str(ROOT / "tools"))
    parser.add_argument("--launcher", default=str(ROOT / "build" / "portable" / "launcher.exe"))
    parser.add_argument("--out", default=str(ROOT / "dist" / "format-converter-portable.exe"))
    parser.add_argument("--version", default="1.9.0")
    args = parser.parse_args()

    core = Path(args.core)
    tools = Path(args.tools)
    launcher = Path(args.launcher)
    out = Path(args.out)
    for path, label in ((core, "主程序"), (tools, "tools 目录"), (launcher, "启动器")):
        if not path.exists():
            print(f"缺少{label}：{path}")
            return 1

    out.parent.mkdir(parents=True, exist_ok=True)
    payload = out.with_suffix(".payload.zip")
    print("1/3 打包 payload…")
    build_payload(
        core,
        tools,
        [ROOT / "使用说明.txt", ROOT / "第三方组件说明.md", ROOT / "LICENSE"],
        payload,
        args.version,
    )
    print("2/3 计算校验值…")
    digest = digest_of(payload)
    print(f"  sha256: {digest}")
    print("3/3 合并单文件…")
    assemble(launcher, payload, out, digest)
    payload.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
