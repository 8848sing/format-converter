# -*- coding: utf-8 -*-
"""format_ext.subtitles — 字幕格式互转。

支持 SRT / WebVTT / ASS-SSA / TTML(DFXP) / SBV / MicroDVD(.sub) / LRC 读取，
输出 SRT / VTT / ASS / TTML / LRC / 纯文本。全部用标准库实现，
不依赖 pysubs2，避免再往安装包里塞一份大依赖。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .common import ConvertError, read_text, unique_out, write_text

SUB_EXTS = (".srt", ".vtt", ".ass", ".ssa", ".ttml", ".dfxp", ".sbv", ".sub", ".lrc", ".smi", ".sami")
SUB_TARGETS = ("srt", "vtt", "ass", "ttml", "lrc")

_TIME_RE = re.compile(
    r"^(?:(?P<h>\d+):)?(?P<m>\d{1,2}):(?P<s>\d{1,2})(?:[.,](?P<frac>\d{1,3}))?$"
)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class Cue:
    start: float
    end: float
    text: str


# ---------------------------------------------------------------------------
# 时间解析 / 格式化
# ---------------------------------------------------------------------------

def parse_time(value: str, fps: float = 23.976) -> float:
    """解析常见字幕时间表达式，返回秒。"""
    if value is None:
        return 0.0
    text = str(value).strip().replace(",", ".")
    if not text:
        return 0.0
    match = _TIME_RE.match(text)
    if match:
        frac = match.group("frac") or "0"
        millis = int(frac.ljust(3, "0")[:3])
        return (
            int(match.group("h") or 0) * 3600
            + int(match.group("m")) * 60
            + int(match.group("s"))
            + millis / 1000.0
        )
    # TTML 的时间表达式：1.5s / 900ms / 30f / 2t
    low = text.lower()
    try:
        if low.endswith("ms"):
            return float(low[:-2]) / 1000.0
        if low.endswith("s"):
            return float(low[:-1])
        if low.endswith("f"):
            return float(low[:-1]) / max(1.0, fps)
        if low.endswith("t"):
            return float(low[:-1]) / max(1.0, fps) / 1.0
        return float(low)
    except ValueError:
        return 0.0


def _fmt_srt(seconds: float) -> str:
    total = max(0, int(round(float(seconds) * 1000)))
    h, rem = divmod(total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_vtt(seconds: float) -> str:
    return _fmt_srt(seconds).replace(",", ".")


def _fmt_ass(seconds: float) -> str:
    total = max(0, int(round(float(seconds) * 100)))
    h, rem = divmod(total, 360_000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _fmt_lrc(seconds: float) -> str:
    total = max(0, int(round(float(seconds) * 100)))
    m, rem = divmod(total, 6000)
    s, cs = divmod(rem, 100)
    return f"[{m:02d}:{s:02d}.{cs:02d}]"


def _plain(text: str) -> str:
    """去掉字幕里的样式标签，供纯文本/ASS 文本字段使用。"""
    text = _TAG_RE.sub("", text or "")
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = re.sub(r"\{[^}]*\}", "", text)
    return text.strip()


def _split_timing(line: str) -> tuple[str, str]:
    left, _, right = line.partition("-->")
    return left.strip().split(" ")[0], right.strip().split(" ")[0]


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _parse_srt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", text.strip("\ufeff \r\n\t"))
    for block in blocks:
        lines = block.split("\n")
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        try:
            begin, finish = _split_timing(lines[timing])
        except IndexError:
            continue
        body = "\n".join(lines[timing + 1 :]).strip("\n")
        cues.append(Cue(parse_time(begin), parse_time(finish), body))
    return cues


def _parse_vtt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text.strip("\ufeff \n\t"))
    for block in blocks:
        lines = block.split("\n")
        if not lines or lines[0].strip().upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None:
            continue
        begin, finish = _split_timing(lines[timing])
        body = "\n".join(lines[timing + 1 :]).strip("\n")
        cues.append(Cue(parse_time(begin), parse_time(finish), body))
    return cues


def _parse_ass(text: str) -> list[Cue]:
    cues: list[Cue] = []
    fields: list[str] = []
    in_events = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_events = line.lower().startswith("[events")
            continue
        if not in_events:
            continue
        low = line.lower()
        if low.startswith("format:"):
            fields = [item.strip().lower() for item in line.split(":", 1)[1].split(",")]
        elif low.startswith("dialogue:"):
            parts = line.split(":", 1)[1].split(",", max(0, len(fields) - 1))
            if len(parts) < 3:
                continue
            data = dict(zip(fields, parts)) if fields else {}
            start = parse_time(data.get("start", parts[1] if len(parts) > 1 else "0"))
            end = parse_time(data.get("end", parts[2] if len(parts) > 2 else "0"))
            body = data.get("text", parts[-1])
            cues.append(Cue(start, end, _plain(body)))
    return cues


def _parse_ttml(text: str) -> list[Cue]:
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"TTML 解析失败：{exc}") from exc
    cues: list[Cue] = []
    for node in root.iter():
        if node.tag.split("}")[-1].lower() != "p":
            continue
        begin = node.get("begin") or node.get("t") or "0"
        end = node.get("end")
        if end is None and node.get("dur"):
            end = str(parse_time(begin) + parse_time(node.get("dur")))
        lines: list[str] = []
        current: list[str] = []

        def walk(elem):
            if elem.text:
                current.append(elem.text)
            for child in elem:
                tag = child.tag.split("}")[-1].lower()
                if tag == "br":
                    lines.append("".join(current).strip())
                    current.clear()
                else:
                    walk(child)
                if child.tail:
                    current.append(child.tail)

        walk(node)
        lines.append("".join(current).strip())
        body = "\n".join(line for line in lines if line)
        cues.append(Cue(parse_time(begin), parse_time(end or "0"), body))
    return cues


def _parse_sbv(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        if not lines or "," not in lines[0]:
            continue
        left, _, right = lines[0].partition(",")
        try:
            start, end = parse_time(left), parse_time(right)
        except ValueError:
            continue
        cues.append(Cue(start, end, "\n".join(lines[1:])))
    return cues


def _parse_microdvd(text: str) -> list[Cue]:
    fps = 23.976
    cues: list[Cue] = []
    first = True
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^\{(\d+)\}\{(\d+)\}(.*)$", line)
        if not match:
            continue
        if first and re.fullmatch(r"\d+(\.\d+)?", match.group(3).strip()):
            try:
                fps = float(match.group(3).strip()) or fps
            except ValueError:
                pass
            first = False
            continue
        first = False
        start = int(match.group(1)) / fps
        end = int(match.group(2)) / fps
        cues.append(Cue(start, end, match.group(3).replace("|", "\n")))
    return cues


def _parse_lrc(text: str) -> list[Cue]:
    entries: list[tuple[float, str]] = []
    for line in text.splitlines():
        stamps = re.findall(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]", line)
        body = re.sub(r"\[[^\]]*\]", "", line).strip()
        for minute, second, frac in stamps:
            total = int(minute) * 60 + int(second) + int((frac or "0").ljust(3, "0")[:3]) / 1000.0
            entries.append((total, body))
    entries.sort(key=lambda item: item[0])
    cues: list[Cue] = []
    for index, (start, body) in enumerate(entries):
        end = entries[index + 1][0] if index + 1 < len(entries) else start + 4.0
        cues.append(Cue(start, max(end, start + 0.5), body))
    return cues


_SMI_SYNC = re.compile(r"(?is)<sync\b[^>]*?start\s*=\s*[\"']?(\d+)[^>]*>")


def _parse_smi(text: str) -> list[Cue]:
    """SAMI（.smi）：按 <SYNC Start=毫秒> 分段，文本里可能混排多语言。"""
    matches = list(_SMI_SYNC.finditer(text))
    cues: list[Cue] = []
    for index, match in enumerate(matches):
        start = int(match.group(1)) / 1000.0
        end = (
            int(matches[index + 1].group(1)) / 1000.0
            if index + 1 < len(matches)
            else start + 3.0
        )
        segment = text[match.end() : matches[index + 1].start() if index + 1 < len(matches) else len(text)]
        segment = re.split(r"(?is)</body>", segment)[0]
        segment = re.sub(r"(?i)<br\s*/?>", "\n", segment)
        segment = re.sub(r"<[^>]+>", "", segment)
        segment = (
            segment.replace("&nbsp;", " ")
            .replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"')
        )
        lines = [line.strip() for line in segment.splitlines()]
        body = "\n".join(line for line in lines if line).strip()
        if body:
            cues.append(Cue(start, max(end, start + 0.2), body))
    return cues


def load_cues(path: Path) -> list[Cue]:
    text = read_text(path)
    suffix = path.suffix.lower()
    if suffix == ".srt":
        cues = _parse_srt(text)
    elif suffix == ".vtt":
        cues = _parse_vtt(text)
    elif suffix in (".ass", ".ssa"):
        cues = _parse_ass(text)
    elif suffix in (".ttml", ".dfxp", ".xml"):
        cues = _parse_ttml(text)
    elif suffix == ".sbv":
        cues = _parse_sbv(text)
    elif suffix == ".sub":
        cues = _parse_microdvd(text)
    elif suffix == ".lrc":
        cues = _parse_lrc(text)
    elif suffix in (".smi", ".sami"):
        cues = _parse_smi(text)
    else:
        cues = _parse_srt(text)
    cues = [cue for cue in cues if cue.text.strip()]
    if not cues:
        raise ConvertError(f"{path.name} 里没有解析到字幕条目（格式可能不受支持）")
    cues.sort(key=lambda cue: cue.start)
    return cues


# ---------------------------------------------------------------------------
# 写出
# ---------------------------------------------------------------------------

_ASS_HEADER = """[Script Info]
; Converted by 格式转换工具
ScriptType: v4.00+
WrapStyle: 0
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,64,&H00FFFFFF,&H000000FF,&H00202020,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _serialize(cues: list[Cue], target: str) -> str:
    target = target.lower().lstrip(".")
    if target == "srt":
        parts = []
        for index, cue in enumerate(cues, 1):
            parts.append(
                f"{index}\n{_fmt_srt(cue.start)} --> {_fmt_srt(cue.end)}\n{cue.text.strip()}\n"
            )
        return "\n".join(parts)
    if target == "vtt":
        parts = ["WEBVTT", ""]
        for cue in cues:
            parts.append(f"{_fmt_vtt(cue.start)} --> {_fmt_vtt(cue.end)}")
            parts.append(cue.text.strip())
            parts.append("")
        return "\n".join(parts)
    if target == "ass":
        lines = [_ASS_HEADER.rstrip("\n")]
        for cue in cues:
            body = cue.text.replace("\r", "").replace("\n", "\\N")
            lines.append(
                f"Dialogue: 0,{_fmt_ass(cue.start)},{_fmt_ass(cue.end)},Default,,0,0,0,,{body}"
            )
        return "\n".join(lines) + "\n"
    if target == "ttml":
        body = []
        for cue in cues:
            lines = "<br/>".join(_xml_escape(line) for line in cue.text.splitlines() or [""])
            body.append(
                f'      <p begin="{_fmt_vtt(cue.start)}" end="{_fmt_vtt(cue.end)}">{lines}</p>'
            )
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="zh">\n'
            "  <head></head>\n"
            "  <body>\n    <div>\n" + "\n".join(body) + "\n    </div>\n  </body>\n</tt>\n"
        )
    if target == "lrc":
        return "\n".join(_fmt_lrc(cue.start) + cue.text.replace("\n", " ") for cue in cues) + "\n"
    if target == "txt":
        blocks = ["\n".join(line.strip() for line in _plain(cue.text).splitlines() if line.strip()) for cue in cues]
        return "\n\n".join(block for block in blocks if block) + "\n"
    raise ConvertError(f"不支持的字幕目标格式：{target}")


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# 注册用 handler
# ---------------------------------------------------------------------------

def convert_subtitles(files, out_dir: Path, target: str = "srt") -> list[Path]:
    target = (target or "srt").lower().lstrip(".")
    if target not in SUB_TARGETS + ("txt",):
        raise ConvertError(f"不支持的字幕目标格式：{target}")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            cues = load_cues(path)
            text = _serialize(cues, target)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 字幕解析失败：{exc}") from exc
        out = unique_out(out_dir, path.stem, target)
        write_text(out, text, newline="\r\n" if target in ("srt", "vtt") else "")
        outs.append(out)
    return outs


def convert_subtitle_to_text(files, out_dir: Path) -> list[Path]:
    return convert_subtitles(files, out_dir, "txt")
