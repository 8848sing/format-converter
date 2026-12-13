# -*- coding: utf-8 -*-
"""format_ext.dicom — DICOM 医学影像转 PNG / JPG。

手写 DICOM 解析：文件元信息（0002 组）、数据集（隐式 VR / 显式 VR 小端）、
未压缩像素数据（8/16 位，MONOCHROME1/2、RGB、YBR_FULL），支持窗宽窗位
（Window Center / Width）与 Rescale Slope/Intercept。JPEG / RLE 等压缩
传输语法会给出明确提示，而不是输出一张花屏图片。
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

from .common import ConvertError, decode_text, unique_out, write_text

DICOM_EXTS = (".dcm", ".dicom", ".ima")
DICOM_TARGETS = ("png", "jpg")

# 只保留对使用者有意义的标签，避免把几千个私有标签全倒出来。
_INTERESTING = {
    (0x0002, 0x0010): "传输语法",
    (0x0008, 0x0008): "图像类型",
    (0x0008, 0x0016): "SOP 类",
    (0x0008, 0x0020): "检查日期",
    (0x0008, 0x0030): "检查时间",
    (0x0008, 0x0060): "设备类型",
    (0x0008, 0x0070): "制造商",
    (0x0008, 0x0080): "机构",
    (0x0008, 0x1030): "检查描述",
    (0x0008, 0x103E): "序列描述",
    (0x0010, 0x0010): "患者姓名",
    (0x0010, 0x0020): "患者编号",
    (0x0010, 0x0030): "出生日期",
    (0x0010, 0x0040): "性别",
    (0x0018, 0x0050): "层厚",
    (0x0018, 0x0088): "层间距",
    (0x0020, 0x000D): "检查号",
    (0x0020, 0x000E): "序列号",
    (0x0020, 0x0013): "序列实例号",
    (0x0028, 0x0002): "采样数",
    (0x0028, 0x0004): "光度解释",
    (0x0028, 0x0006): "平面配置",
    (0x0028, 0x0008): "帧数",
    (0x0028, 0x0010): "行数",
    (0x0028, 0x0011): "列数",
    (0x0028, 0x0100): "位分配",
    (0x0028, 0x0101): "存储位",
    (0x0028, 0x0102): "高位",
    (0x0028, 0x0103): "像素表示",
    (0x0028, 0x1050): "窗中心",
    (0x0028, 0x1051): "窗宽",
    (0x0028, 0x1052): "截距",
    (0x0028, 0x1053): "斜率",
}

_LONG_VR = {b"OB", b"OD", b"OF", b"OL", b"OV", b"OW", b"SQ", b"UC", b"UR", b"UT", b"UN"}
_TEXT_VR = {b"AE", b"AS", b"CS", b"DA", b"DS", b"DT", b"IS", b"LO", b"LT", b"PN", b"SH", b"ST", b"TM", b"UC", b"UI", b"UR", b"UT"}


class _Reader:
    def __init__(self, data: bytes, little: bool = True):
        self.data = data
        self.little = little
        self.endian = "<" if little else ">"

    def u16(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "H", self.data, offset)[0]

    def u32(self, offset: int) -> int:
        return struct.unpack_from(self.endian + "I", self.data, offset)[0]

    def text(self, raw: bytes) -> str:
        for encoding in ("utf-8", "gb18030", "latin-1"):
            try:
                return raw.decode(encoding).strip("\x00 ").strip()
            except UnicodeDecodeError:
                continue
        return decode_text(raw)


def _is_encapsulated(transfer: str) -> bool:
    return transfer not in (
        "",
        "1.2.840.10008.1.2", "1.2.840.10008.1.2.1", "1.2.840.10008.1.2.2", "1.2.840.10008.1.2.1.99",
    )


def _parse_elements(data: bytes, offset: int, end: int, reader: _Reader, explicit: bool):
    """解析数据集，返回 (标签字典, 像素数据或 None, 是否封装压缩)。"""
    elements: dict = {}
    pixel: bytes | None = None
    encapsulated = False
    while offset + 8 <= end:
        try:
            group = reader.u16(offset)
            element = reader.u16(offset + 2)
            offset += 4
        except struct.error:
            break
        if explicit:
            vr = data[offset : offset + 2]
            offset += 2
            if vr in _LONG_VR:
                offset += 2  # 保留字节
                length = reader.u32(offset)
                offset += 4
            else:
                length = reader.u16(offset)
                offset += 2
        else:
            vr = b""
            length = reader.u32(offset)
            offset += 4
        if length == 0xFFFFFFFF:
            if (group, element) == (0x7FE0, 0x0010):
                encapsulated = True
                break
            # 未定义长度的序列：跳到序列结束标记
            offset = _skip_sequence(data, offset, end, explicit, reader)
            continue
        if length > end - offset:
            break
        raw = data[offset : offset + length]
        offset += length
        if (group, element) == (0x7FE0, 0x0010):
            pixel = raw
            break
        tag = (group, element)
        if tag in _INTERESTING:
            elements[tag] = _decode_value(raw, vr, reader)
    return elements, pixel, encapsulated


def _skip_sequence(data: bytes, offset: int, end: int, explicit: bool, reader: _Reader) -> int:
    depth = 1
    while offset + 8 <= end:
        group = reader.u16(offset)
        element = reader.u16(offset + 2)
        offset += 4
        if explicit:
            vr = data[offset : offset + 2]
            offset += 2
            if vr in _LONG_VR:
                offset += 2
                length = reader.u32(offset)
                offset += 4
            else:
                length = reader.u16(offset)
                offset += 2
        else:
            length = reader.u32(offset)
            offset += 4
        if (group, element) in ((0xFFFE, 0xE00D), (0xFFFE, 0xE0DD)):
            depth -= 1
            if depth == 0:
                return offset
            continue
        if (group, element) == (0xFFFE, 0xE000):
            depth += 1
            continue
        if length == 0xFFFFFFFF:
            depth += 1
            continue
        offset += length
    return offset


def _decode_value(raw: bytes, vr: bytes, reader: _Reader):
    if vr in _TEXT_VR:
        return reader.text(raw)
    if vr == b"US":
        count = len(raw) // 2
        values = list(struct.unpack(reader.endian + "H" * count, raw[: count * 2]))
        return values[0] if len(values) == 1 else values
    if vr == b"UL":
        count = len(raw) // 4
        values = list(struct.unpack(reader.endian + "I" * count, raw[: count * 4]))
        return values[0] if len(values) == 1 else values
    if vr == b"SS":
        values = list(struct.unpack(reader.endian + "h" * (len(raw) // 2), raw[: (len(raw) // 2) * 2]))
        return values[0] if len(values) == 1 else values
    if vr == b"FL":
        values = list(struct.unpack(reader.endian + "f" * (len(raw) // 4), raw[: (len(raw) // 4) * 4]))
        return values[0] if len(values) == 1 else values
    if vr == b"FD":
        values = list(struct.unpack(reader.endian + "d" * (len(raw) // 8), raw[: (len(raw) // 8) * 8]))
        return values[0] if len(values) == 1 else values
    if vr in (b"IS", b"DS"):
        text = reader.text(raw)
        try:
            return int(text) if vr == b"IS" and text.lstrip("+-").isdigit() else float(text)
        except ValueError:
            return text
    if vr in (b"AT",):
        return raw.hex()
    if vr in (b"OB", b"OW", b"UN", b"OD", b"OF"):
        return f"<{len(raw)} 字节二进制>"
    return reader.text(raw)


def _pick(elements: dict, tag: tuple, default=None):
    value = elements.get(tag, default)
    if isinstance(value, list):
        return value[0] if value else default
    return value


def parse_dicom(data: bytes) -> tuple[dict, bytes | None, dict]:
    """返回 (标签信息, 像素原始字节, 像素参数)。"""
    offset = 0
    if len(data) >= 132 and data[128:132] == b"DICM":
        offset = 132
    reader = _Reader(data, True)
    # 文件元信息固定小端显式 VR
    meta, _pixel, _enc = _parse_elements(data, offset, min(len(data), 132 + 4096), reader, True)
    transfer = str(meta.get((0x0002, 0x0010), "") or "")
    # 真正的数据集从 media storage 之后开始：重新按元信息长度定位。
    dataset_offset = offset
    probe = offset
    while probe + 12 <= len(data):
        group = reader.u16(probe)
        if group != 0x0002:
            break
        vr = data[probe + 4 : probe + 6]
        if vr in _LONG_VR:
            length = reader.u32(probe + 8)
            probe += 12 + length
        else:
            length = reader.u16(probe + 6)
            probe += 8 + length
        dataset_offset = probe
    little = True
    explicit = True
    if transfer in ("1.2.840.10008.1.2",):
        explicit = False
    elif transfer == "1.2.840.10008.1.2.2":
        little = False
    elif transfer == "1.2.840.10008.1.2.1.99":
        import zlib

        try:
            expanded = zlib.decompress(data[dataset_offset:])
            data = data[:dataset_offset] + expanded
        except zlib.error as exc:
            raise ConvertError(f"DICOM 解压失败：{exc}") from exc
    reader = _Reader(data, little)
    elements, pixel, encapsulated = _parse_elements(data, dataset_offset, len(data), reader, explicit)
    elements.update(meta)
    if encapsulated or _is_encapsulated(transfer):
        raise ConvertError(
            f"这份 DICOM 使用压缩传输语法（{transfer or '未知'}），暂不支持提取像素；"
            "可以先在 PACS/看图软件里导出成未压缩 DICOM。"
        )
    params = {
        "rows": int(_pick(elements, (0x0028, 0x0010), 0) or 0),
        "cols": int(_pick(elements, (0x0028, 0x0011), 0) or 0),
        "frames": int(_pick(elements, (0x0028, 0x0008), 1) or 1),
        "bits": int(_pick(elements, (0x0028, 0x0100), 8) or 8),
        "stored_bits": int(_pick(elements, (0x0028, 0x0101), 8) or 8),
        "signed": int(_pick(elements, (0x0028, 0x0103), 0) or 0),
        "samples": int(_pick(elements, (0x0028, 0x0002), 1) or 1),
        "photometric": str(_pick(elements, (0x0028, 0x0004), "MONOCHROME2") or "MONOCHROME2").strip(),
        "planar": int(_pick(elements, (0x0028, 0x0006), 0) or 0),
        "slope": float(_pick(elements, (0x0028, 0x1053), 1) or 1),
        "intercept": float(_pick(elements, (0x0028, 0x1052), 0) or 0),
        "center": _pick(elements, (0x0028, 0x1050)),
        "width": _pick(elements, (0x0028, 0x1051)),
        "little": little,
    }
    return elements, pixel, params


def _first_number(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        for item in value:
            result = _first_number(item)
            if result is not None:
                return result
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def _window(values: list[float], center, width):
    center_number = _first_number(center)
    width_number = _first_number(width)
    if center_number is None or not width_number:
        low, high = min(values), max(values)
    else:
        width_value = max(1.0, width_number)
        low = center_number - (width_value - 1) / 2
        high = center_number + (width_value - 1) / 2
    span = high - low
    if span <= 0:
        span = 1.0
    return [
        max(0, min(255, int(round((value - low) * 255.0 / span))))
        for value in values
    ]


def _extract_frames(pixel: bytes, params: dict) -> list:
    """把像素数据转成 Pillow 可写的灰度/RGB 字节串列表。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ConvertError("缺少图像库 Pillow，无法输出图片。") from exc
    rows, cols = params["rows"], params["cols"]
    if rows <= 0 or cols <= 0:
        raise ConvertError("DICOM 缺少有效的行/列数")
    samples = params["samples"]
    frames = max(1, params["frames"])
    bits = params["bits"]
    if bits not in (8, 16):
        raise ConvertError(f"暂不支持 {bits} 位 DICOM 像素")
    pixel_size = 2 if bits == 16 else 1
    frame_size = rows * cols * samples * pixel_size
    images = []
    for frame in range(frames):
        chunk = pixel[frame * frame_size : (frame + 1) * frame_size]
        if len(chunk) < frame_size:
            break
        if bits == 8:
            raw = list(chunk)
        else:
            endian = "<" if params["little"] else ">"
            code = "h" if params["signed"] else "H"
            raw = list(struct.unpack(endian + code * (len(chunk) // 2), chunk))
        if params["slope"] != 1 or params["intercept"] != 0:
            raw = [value * params["slope"] + params["intercept"] for value in raw]
        if samples == 3 and params["photometric"] in ("RGB", "YBR_FULL", "YBR_FULL_422"):
            if params["photometric"] == "YBR_FULL_422":
                raise ConvertError("暂不支持 YBR_FULL_422 子采样色度的 DICOM（请先在 PACS 里导出 RGB）")
            if params["photometric"] == "YBR_FULL":
                converted = []
                for index in range(0, len(raw) - 2, 3):
                    y, cb, cr = raw[index], raw[index + 1], raw[index + 2]
                    red = y + 1.402 * (cr - 128)
                    green = y - 0.344136 * (cb - 128) - 0.714136 * (cr - 128)
                    blue = y + 1.772 * (cb - 128)
                    converted.extend(
                        max(0, min(255, int(round(value)))) for value in (red, green, blue)
                    )
                raw = converted
            images.append(Image.frombytes("RGB", (cols, rows), bytes(max(0, min(255, int(round(v)))) for v in raw[: rows * cols * 3])))
        else:
            if params["center"] is None or params["width"] in (None, 0):
                if bits == 8:
                    windowed = [max(0, min(255, int(round(value)))) for value in raw]
                else:
                    windowed = _window(raw, params["center"], params["width"])
            else:
                windowed = _window(raw, params["center"], params["width"])
            if params["photometric"] == "MONOCHROME1":
                windowed = [255 - value for value in windowed]
            images.append(Image.frombytes("L", (cols, rows), bytes(windowed[: rows * cols])))
    if not images:
        raise ConvertError("DICOM 像素数据不完整")
    return images


def _dicom_info(elements: dict, params: dict) -> dict:
    info = {name: elements[tag] for tag, name in _INTERESTING.items() if tag in elements}
    info["像素"] = {
        "宽": params["cols"], "高": params["rows"], "帧数": params["frames"],
        "位深": params["bits"], "通道": params["samples"], "光度解释": params["photometric"],
        "窗中心": params["center"], "窗宽": params["width"],
        "斜率": params["slope"], "截距": params["intercept"],
    }
    return info


def convert_dicom(files, out_dir: Path, target: str = "png") -> list[Path]:
    target = (target or "png").lower().lstrip(".")
    if target not in DICOM_TARGETS:
        raise ConvertError("DICOM 只能转成 png 或 jpg")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            elements, pixel, params = parse_dicom(path.read_bytes())
            if pixel is None:
                raise ConvertError(f"{path.name} 里没有像素数据")
            images = _extract_frames(pixel, params)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 解析失败：{exc}") from exc
        for index, image in enumerate(images, 1):
            stem = path.stem if len(images) == 1 else f"{path.stem}_{index}"
            out = unique_out(out_dir, stem, target)
            try:
                if target == "jpg":
                    image.convert("L" if image.mode == "L" else "RGB").save(str(out), "JPEG", quality=95)
                else:
                    image.save(str(out), "PNG")
            finally:
                image.close()
            outs.append(out)
    return outs


def export_dicom_info(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target != "json":
        raise ConvertError("DICOM 信息目前只支持导出 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        elements, _pixel, params = parse_dicom(path.read_bytes())
        info = _dicom_info(elements, params)
        out = unique_out(out_dir, path.stem + "_信息", "json")
        write_text(out, json.dumps(info, ensure_ascii=False, indent=2, default=str))
        outs.append(out)
    return outs


def dicom_to_gif(files, out_dir: Path) -> list[Path]:
    """多帧 DICOM → 循环 GIF，方便快速预览动态序列。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ConvertError("缺少图像库 Pillow，无法输出 GIF。") from exc
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        elements, pixel, params = parse_dicom(path.read_bytes())
        if pixel is None:
            raise ConvertError(f"{path.name} 里没有像素数据")
        frames_total = int(params.get("frames") or 1)
        if frames_total <= 1:
            raise ConvertError(
                f"{path.name} 只有一帧，不是多帧 DICOM；请用「DICOM 转 图片」"
            )
        images = _extract_frames(pixel, params)
        frames = []
        try:
            for image in images:
                try:
                    frames.append(image.convert("P", palette=Image.Palette.ADAPTIVE, colors=256))
                finally:
                    image.close()
            out = unique_out(out_dir, path.stem, "gif")
            frames[0].save(
                str(out),
                "GIF",
                save_all=True,
                append_images=frames[1:],
                duration=200,
                loop=0,
                optimize=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 生成 GIF 失败：{exc}") from exc
        finally:
            for frame in frames:
                try:
                    frame.close()
                except Exception:  # noqa: BLE001
                    pass
        outs.append(out)
    return outs
