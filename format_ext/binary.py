# -*- coding: utf-8 -*-
"""format_ext.binary — 二进制文件结构解析（导出 JSON / YAML）。

把 MP4/MOV 的 box 树、JPEG 的段与 EXIF、PNG 的块、FLAC 的元数据块、
PCAP/PCAPNG 的抓包统计解析成结构化数据，适合排查文件损坏、看编码参数，
也是「二进制 → 结构化文本」这一类的入口。
"""
from __future__ import annotations

import struct
from pathlib import Path

from .common import ConvertError, unique_out, write_bytes
from .serial import dump_document

BINARY_EXTS = (".mp4", ".m4v", ".mov", ".m4a", ".jpg", ".jpeg", ".png", ".flac", ".pcap", ".pcapng")
BINARY_TARGETS = ("json", "yaml")


def _detect(data: bytes, suffix: str) -> str:
    if data[:4] == b"fLaC":
        return "flac"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"PK\x03\x04":
        return "zip"
    if len(data) > 12 and data[4:8] == b"ftyp":
        return "mp4"
    if data[:2] == b"\xff\xd8":
        return "jpeg"
    if data[:4] in (b"\xa1\xb2\xc3\xd4", b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\x3c\x4d", b"\x4d\x3c\xb2\xa1"):
        return "pcap"
    if data[:4] == b"\x0a\x0d\x0d\x0a":
        return "pcapng"
    return {
        ".mp4": "mp4", ".m4v": "mp4", ".mov": "mp4", ".m4a": "mp4",
        ".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".flac": "flac",
        ".pcap": "pcap", ".pcapng": "pcapng",
    }.get(suffix, "")


# ---------------------------------------------------------------------------
# MP4 / ISO BMFF
# ---------------------------------------------------------------------------

_MP4_CONTAINERS = {
    "moov", "trak", "mdia", "minf", "stbl", "edts", "dinf", "udta", "mvex",
    "moof", "traf", "mfra", "tref", "ipro", "sinf", "schi", "wave",
}


def _u32be(data: bytes, offset: int) -> int:
    if offset + 4 > len(data):
        return 0
    return struct.unpack_from(">I", data, offset)[0]


def _fourcc(data: bytes, offset: int) -> str:
    return data[offset : offset + 4].decode("latin-1", errors="replace")


def _mp4_box(data: bytes, start: int, end: int, depth: int = 0) -> list[dict]:
    boxes: list[dict] = []
    position = start
    while position + 8 <= end and depth < 12:
        size = _u32be(data, position)
        kind = _fourcc(data, position + 4)
        header = 8
        if size == 1:
            if position + 16 > end:
                break
            size = struct.unpack_from(">Q", data, position + 8)[0]
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            boxes.append({"type": kind, "offset": position, "size": size, "note": "长度异常"})
            break
        box = {"type": kind, "offset": position, "size": size}
        payload = position + header
        if kind in _MP4_CONTAINERS:
            box["children"] = _mp4_box(data, payload, position + size, depth + 1)
        elif kind == "meta":
            box["children"] = _mp4_box(data, payload + 4, position + size, depth + 1)
        elif kind == "stsd":
            box.update(_mp4_stsd(data, payload, position + size))
        elif kind in ("mvhd", "mdhd"):
            box.update(_mp4_mvhd(data, payload))
        elif kind == "ftyp":
            box.update(_mp4_ftyp(data, payload, position + size))
        elif kind == "hdlr":
            box["handler"] = _fourcc(data, payload + 8) if payload + 12 <= position + size else ""
        boxes.append(box)
        position += size
    return boxes


def _mp4_ftyp(data: bytes, payload: int, end: int) -> dict:
    return {
        "major_brand": _fourcc(data, payload) if payload + 4 <= end else "",
        "minor_version": _u32be(data, payload + 4),
        "compatible": [
            _fourcc(data, offset)
            for offset in range(payload + 8, end - 3, 4)
        ],
    }


def _mp4_mvhd(data: bytes, payload: int) -> dict:
    if payload + 20 > len(data):
        return {}
    version = data[payload]
    if version == 1:
        timescale = _u32be(data, payload + 20)
        duration = struct.unpack_from(">Q", data, payload + 24)[0] if payload + 32 <= len(data) else 0
    else:
        timescale = _u32be(data, payload + 12)
        duration = _u32be(data, payload + 16)
    return {
        "version": version,
        "timescale": timescale,
        "duration": duration,
        "duration_seconds": round(duration / timescale, 3) if timescale else None,
    }


def _mp4_stsd(data: bytes, payload: int, end: int) -> dict:
    entries = []
    if payload + 8 <= end:
        count = _u32be(data, payload + 4)
        offset = payload + 8
        for _ in range(min(count, 32)):
            if offset + 8 > end:
                break
            size = _u32be(data, offset)
            kind = _fourcc(data, offset + 4)
            entries.append({"format": kind, "size": size})
            if size < 8:
                break
            offset += size
    return {"entries": entries}


def parse_mp4(data: bytes) -> dict:
    boxes = _mp4_box(data, 0, len(data))

    def find_name(nodes, name):
        for node in nodes:
            if node.get("type") == name:
                return node
            for child in node.get("children") or []:
                hit = find_name([child], name)
                if hit:
                    return hit
        return None

    tracks = []
    moov = find_name(boxes, "moov")
    for trak in (moov or {}).get("children", []) if moov else []:
        if trak.get("type") != "trak":
            continue
        mdia = next((item for item in trak.get("children", []) if item.get("type") == "mdia"), {})
        mdhd = find_name(mdia.get("children", []), "mdhd") or {}
        hdlr = find_name(mdia.get("children", []), "hdlr") or {}
        stsd = find_name(mdia.get("children", []), "stsd") or {}
        tracks.append({
            "timescale": mdhd.get("timescale"),
            "duration_seconds": mdhd.get("duration_seconds"),
            "handler": hdlr.get("handler", ""),
            "codecs": [entry["format"] for entry in stsd.get("entries", [])],
        })
    return {
        "格式": "MP4 / ISO Base Media",
        "大小": len(data),
        "box 树": boxes,
        "轨道": tracks,
    }


# ---------------------------------------------------------------------------
# JPEG + EXIF
# ---------------------------------------------------------------------------

_JPEG_MARKERS = {
    0xC0: "SOF0 基线", 0xC1: "SOF1", 0xC2: "SOF2 渐进", 0xC3: "SOF3",
    0xC4: "DHT 哈夫曼表", 0xC8: "JPG", 0xC9: "SOF9", 0xCA: "SOF10",
    0xDB: "DQT 量化表", 0xDD: "DRI 重启间隔", 0xDA: "SOS 扫描",
    0xD9: "EOI 结束", 0xFE: "COM 注释",
    0xE0: "APP0 JFIF", 0xE1: "APP1 EXIF", 0xE2: "APP2 ICC",
    0xE3: "APP3", 0xE4: "APP4", 0xE5: "APP5", 0xE6: "APP6",
    0xE7: "APP7", 0xE8: "APP8", 0xE9: "APP9", 0xEA: "APP10",
    0xEB: "APP11", 0xEC: "APP12", 0xED: "APP13", 0xEE: "APP14",
    0xEF: "APP15",
}

_EXIF_TAGS = {
    0x0100: "图像宽度", 0x0101: "图像高度", 0x0102: "位深度",
    0x010E: "图像描述", 0x010F: "制造商", 0x0110: "机型", 0x0112: "方向",
    0x011A: "X 分辨率", 0x011B: "Y 分辨率", 0x011C: "分辨率单位",
    0x0131: "软件", 0x0132: "修改时间", 0x013B: "作者", 0x8298: "版权",
    0x829A: "曝光时间", 0x829D: "光圈 F 值", 0x8822: "曝光程序",
    0x8827: "ISO", 0x9000: "EXIF 版本", 0x9003: "拍摄时间",
    0x9004: "数字化时间", 0x9201: "快门速度", 0x9202: "光圈",
    0x9204: "曝光补偿", 0x9207: "测光模式", 0x9209: "闪光灯",
    0x920A: "焦距", 0xA001: "色彩空间", 0xA002: "像素宽度",
    0xA003: "像素高度", 0xA405: "等效焦距", 0x0106: "色彩模式",
    0xA430: "拍摄设备", 0xA431: "机身序列号", 0xA434: "镜头型号",
    0x8825: "GPS 信息", 0x8769: "EXIF 子目录",
}

_EXIF_TYPES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


def _exif_value(data: bytes, endian: str, field_type: int, count: int, raw: bytes):
    size = _EXIF_TYPES.get(field_type, 1) * count
    if len(raw) < size:
        return None
    if field_type == 2:
        return raw[:size].split(b"\x00")[0].decode("utf-8", errors="replace")
    try:
        if field_type in (1, 6, 7):
            return list(raw[:size])
        if field_type == 3:
            values = list(struct.unpack(endian + "H" * count, raw[:size]))
        elif field_type == 4:
            values = list(struct.unpack(endian + "I" * count, raw[:size]))
        elif field_type == 9:
            values = list(struct.unpack(endian + "i" * count, raw[:size]))
        elif field_type in (5, 10):
            numbers = struct.unpack(endian + ("I" if field_type == 5 else "i") * (count * 2), raw[:size])
            values = [round(numbers[i] / numbers[i + 1], 4) if numbers[i + 1] else 0 for i in range(0, len(numbers), 2)]
        else:
            return None
    except struct.error:
        return None
    if len(values) == 1:
        return values[0]
    return values[:32]


def parse_exif(tiff: bytes) -> dict:
    if len(tiff) < 8:
        return {}
    endian = "<" if tiff[:2] == b"II" else ">"
    ifd_offset = struct.unpack_from(endian + "I", tiff, 4)[0]
    result: dict = {}
    visited: set[int] = set()

    def read_ifd(offset: int, prefix: str = ""):
        if offset in visited or offset + 2 > len(tiff) or len(visited) > 8:
            return
        visited.add(offset)
        count = struct.unpack_from(endian + "H", tiff, offset)[0]
        for index in range(min(count, 256)):
            entry = offset + 2 + index * 12
            if entry + 12 > len(tiff):
                break
            tag, field_type, value_count = struct.unpack_from(endian + "HHI", tiff, entry)
            size = _EXIF_TYPES.get(field_type, 1) * value_count
            if size <= 4:
                raw = tiff[entry + 8 : entry + 8 + size]
            else:
                value_offset = struct.unpack_from(endian + "I", tiff, entry + 8)[0]
                raw = tiff[value_offset : value_offset + size]
            name = _EXIF_TAGS.get(tag, f"0x{tag:04X}")
            if tag == 0x8769 or tag == 0x8825:
                pointer = struct.unpack_from(endian + "I", tiff, entry + 8)[0]
                read_ifd(pointer, "EXIF." if tag == 0x8769 else "GPS.")
                continue
            value = _exif_value(tiff, endian, field_type, value_count, raw)
            if value is not None:
                result[prefix + name] = value

    read_ifd(ifd_offset)
    return result


def parse_jpeg(data: bytes) -> dict:
    segments = []
    exif: dict = {}
    offset = 2
    width = height = None
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            offset += 1
            continue
        marker = data[offset + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        length = struct.unpack_from(">H", data, offset + 2)[0]
        payload = offset + 4
        end = offset + 2 + length
        name = _JPEG_MARKERS.get(marker, f"0x{marker:02X}")
        segment = {"标记": name, "偏移": offset, "长度": length}
        if marker in (0xC0, 0xC1, 0xC2):
            if payload + 5 <= len(data):
                height, width = struct.unpack_from(">HH", data, payload + 1)
                segment.update({"宽度": width, "高度": height, "通道": data[payload + 5]})
        elif marker == 0xE1 and data[payload : payload + 6] == b"Exif\x00\x00":
            try:
                exif = parse_exif(data[payload + 6 : end])
            except Exception:  # noqa: BLE001 - 损坏 EXIF 不影响整份报告
                exif = {"错误": "EXIF 解析失败"}
            segment["EXIF 标签数"] = len(exif)
        elif marker == 0xDB:
            segment["量化表"] = "包含" if length > 4 else "空"
        segments.append(segment)
        if marker == 0xDA:
            # 扫描数据没有长度字段，后面的字节是压缩图像；直接结束。
            segments.append({"标记": "压缩图像数据", "偏移": end, "长度": len(data) - end})
            break
        offset = end
        if offset <= payload:
            break
    return {
        "格式": "JPEG",
        "大小": len(data),
        "宽度": width,
        "高度": height,
        "段": segments,
        "EXIF": exif,
    }


# ---------------------------------------------------------------------------
# PNG
# ---------------------------------------------------------------------------

_PNG_CHUNKS = {
    "IHDR": "文件头", "PLTE": "调色板", "IDAT": "图像数据", "IEND": "结束",
    "tEXt": "文本", "zTXt": "压缩文本", "iTXt": "国际化文本", "tIME": "修改时间",
    "pHYs": "像素密度", "gAMA": "伽马", "cHRM": "色度", "sRGB": "sRGB",
    "iCCP": "ICC 配置文件", "bKGD": "背景色", "tRNS": "透明度",
}


def parse_png(data: bytes) -> dict:
    chunks = []
    offset = 8
    info: dict = {}
    idat_total = 0
    while offset + 12 <= len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4 : offset + 8].decode("latin-1")
        payload = data[offset + 8 : offset + 8 + length]
        crc = struct.unpack_from(">I", data, offset + 8 + length)[0] if offset + 12 + length <= len(data) else None
        entry = {"类型": kind, "名称": _PNG_CHUNKS.get(kind, kind), "长度": length}
        if crc is not None:
            entry["CRC"] = f"{crc:08X}"
        if kind == "IHDR" and length >= 13:
            width, height, depth, color, compression, filter_method, interlace = struct.unpack_from(
                ">IIBBBBB", payload
            )
            info.update({
                "宽度": width, "高度": height, "位深度": depth,
                "颜色类型": {0: "灰度", 2: "RGB", 3: "索引", 4: "灰度+Alpha", 6: "RGBA"}.get(color, color),
                "压缩方式": compression, "滤波方式": filter_method, "隔行": interlace,
            })
            entry.update(info)
        elif kind == "IDAT":
            idat_total += length
            entry["累计"] = idat_total
        elif kind in ("tEXt", "iTXt", "zTXt") and length > 0:
            text = payload.decode("utf-8", errors="replace")
            entry["内容"] = text[:200]
        chunks.append(entry)
        offset += 12 + length
        if kind == "IEND":
            break
    return {"格式": "PNG", "大小": len(data), **info, "块": chunks}


# ---------------------------------------------------------------------------
# FLAC
# ---------------------------------------------------------------------------

_FLAC_BLOCKS = {
    0: "STREAMINFO", 1: "PADDING", 2: "APPLICATION", 3: "SEEKTABLE",
    4: "VORBIS_COMMENT", 5: "CUESHEET", 6: "PICTURE",
}


def parse_flac(data: bytes) -> dict:
    if data[:4] != b"fLaC":
        raise ConvertError("不是 FLAC 文件")
    offset = 4
    blocks = []
    info: dict = {}
    while offset + 4 <= len(data):
        header = data[offset]
        last = bool(header & 0x80)
        kind = header & 0x7F
        length = int.from_bytes(data[offset + 1 : offset + 4], "big")
        payload = data[offset + 4 : offset + 4 + length]
        entry = {"类型": _FLAC_BLOCKS.get(kind, kind), "长度": length}
        if kind == 0 and len(payload) >= 34:
            bits = int.from_bytes(payload[10:18], "big")
            sample_rate = bits >> 44
            channels = ((bits >> 41) & 0x7) + 1
            bits_per_sample = ((bits >> 36) & 0x1F) + 1
            total_samples = bits & 0xFFFFFFFFF
            info.update({
                "采样率": sample_rate,
                "声道数": channels,
                "位深度": bits_per_sample,
                "总采样数": total_samples,
                "时长秒": round(total_samples / sample_rate, 3) if sample_rate else None,
            })
            entry.update(info)
        elif kind == 4:
            pos = 0
            vendor_len = int.from_bytes(payload[pos : pos + 4], "little")
            vendor = payload[pos + 4 : pos + 4 + vendor_len].decode("utf-8", errors="replace")
            pos += 4 + vendor_len
            count = int.from_bytes(payload[pos : pos + 4], "little") if pos + 4 <= len(payload) else 0
            pos += 4
            comments = []
            for _ in range(min(count, 64)):
                if pos + 4 > len(payload):
                    break
                item_len = int.from_bytes(payload[pos : pos + 4], "little")
                comments.append(payload[pos + 4 : pos + 4 + item_len].decode("utf-8", errors="replace"))
                pos += 4 + item_len
            entry.update({"编码器": vendor, "标签": comments})
        blocks.append(entry)
        offset += 4 + length
        if last:
            break
    return {"格式": "FLAC", "大小": len(data), **info, "元数据块": blocks}


# ---------------------------------------------------------------------------
# PCAP / PCAPNG
# ---------------------------------------------------------------------------

_LINK_TYPES = {0: "BSD loopback", 1: "Ethernet", 101: "Raw IP", 105: "IEEE 802.11", 113: "Linux SLL", 276: "Linux SLL2"}


def parse_pcap(data: bytes) -> dict:
    magic = data[:4]
    if magic == b"\xd4\xc3\xb2\xa1":
        endian, nano = "<", False
    elif magic == b"\xa1\xb2\xc3\xd4":
        endian, nano = ">", False
    elif magic == b"\x4d\x3c\xb2\xa1":
        endian, nano = "<", True
    elif magic == b"\xa1\xb2\x3c\x4d":
        endian, nano = ">", True
    else:
        raise ConvertError("不是有效的 PCAP 文件")
    major, minor, _zone, _sigfigs, snaplen, linktype = struct.unpack_from(endian + "HHIIII", data, 4)
    packets = []
    offset = 24
    total = 0
    bytes_total = 0
    first_ts = last_ts = None
    while offset + 16 <= len(data):
        seconds, fraction, included, original = struct.unpack_from(endian + "IIII", data, offset)
        offset += 16
        if offset + included > len(data):
            break
        timestamp = seconds + fraction / (1_000_000_000 if nano else 1_000_000)
        first_ts = timestamp if first_ts is None else first_ts
        last_ts = timestamp
        total += 1
        bytes_total += original
        if len(packets) < 200:
            packets.append({
                "序号": total,
                "时间": round(timestamp, 6),
                "长度": original,
                "抓取长度": included,
                "头部": data[offset : offset + min(included, 64)].hex(),
            })
        offset += included
    return {
        "格式": "PCAP",
        "版本": f"{major}.{minor}",
        "链路类型": _LINK_TYPES.get(linktype, linktype),
        "抓包上限": snaplen,
        "数据包总数": total,
        "总字节": bytes_total,
        "起始时间": first_ts,
        "结束时间": last_ts,
        "抓包时长秒": round(last_ts - first_ts, 6) if first_ts is not None and last_ts is not None else None,
        "数据包": packets,
        "说明": "只展开前 200 个包，其余仅统计。" if total > 200 else "",
    }


_PCAPNG_BLOCKS = {
    1: "接口描述", 2: "数据包（旧版）", 3: "简单数据包", 6: "增强数据包",
    4: "名称解析", 5: "接口统计", 0x0A0D0D0A: "段头",
}


def parse_pcapng(data: bytes) -> dict:
    offset = 0
    blocks: dict[int, int] = {}
    interfaces = 0
    packets = 0
    first = last = None
    details = []
    while offset + 12 <= len(data):
        kind, length = struct.unpack_from("<II", data, offset)
        if length < 12 or offset + length > len(data):
            break
        name = _PCAPNG_BLOCKS.get(kind, f"0x{kind:08X}")
        blocks[kind] = blocks.get(kind, 0) + 1
        if kind == 1:
            interfaces += 1
        elif kind == 6:
            packets += 1
            if length >= 32:
                _interface, ts_high, ts_low = struct.unpack_from("<III", data, offset + 12)
                timestamp = ((ts_high << 32) | ts_low) / 1_000_000
                first = timestamp if first is None else first
                last = timestamp
        if len(details) < 200:
            details.append({"序号": len(details) + 1, "块类型": name, "长度": length, "偏移": offset})
        offset += length
    return {
        "格式": "PCAPNG",
        "大小": len(data),
        "接口数": interfaces,
        "数据包数": packets,
        "各块数量": {_PCAPNG_BLOCKS.get(key, f"0x{key:08X}"): value for key, value in blocks.items()},
        "起始时间": first,
        "结束时间": last,
        "块列表": details,
    }


def inspect(path: Path) -> dict:
    data = path.read_bytes()
    kind = _detect(data, path.suffix.lower())
    if kind == "mp4":
        return parse_mp4(data)
    if kind == "jpeg":
        return parse_jpeg(data)
    if kind == "png":
        return parse_png(data)
    if kind == "flac":
        return parse_flac(data)
    if kind == "pcap":
        return parse_pcap(data)
    if kind == "pcapng":
        return parse_pcapng(data)
    raise ConvertError(
        f"{path.name} 不是支持的结构解析格式（支持 MP4/MOV、JPEG、PNG、FLAC、PCAP/PCAPNG）"
    )


def inspect_binary(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target not in BINARY_TARGETS:
        raise ConvertError("结构解析结果只支持 json / yaml")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            report = inspect(path)
            payload, extension = dump_document(report, target, path.stem + "_结构")
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 结构解析失败：{exc}") from exc
        out = unique_out(out_dir, path.stem + "_结构", extension)
        write_bytes(out, payload)
        outs.append(out)
    return outs
