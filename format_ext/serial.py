# -*- coding: utf-8 -*-
"""format_ext.serial — 配置 / 序列化格式互转。

覆盖 JSON / YAML / TOML / INI / Properties / XML / CSV / TSV /
MessagePack / CBOR / plist。JSON、XML、CSV 用标准库；YAML 用已有的 PyYAML；
MessagePack 与 CBOR 在这里手写编解码（只覆盖常用的 definite/indefinite
数据类型），避免为了两个格式再装依赖。
"""
from __future__ import annotations

import configparser
import csv
import io
import json
import plistlib
import struct
import tomllib
from pathlib import Path

from .common import ConvertError, read_text, require, sniff_delimiter, unique_out, write_bytes

SERIAL_EXTS = (
    ".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".toml", ".ini", ".conf", ".cfg",
    ".properties", ".props", ".xml", ".csv", ".tsv", ".msgpack", ".mpk",
    ".cbor", ".plist",
)
SERIAL_TARGETS = (
    "json", "jsonl", "yaml", "toml", "ini", "properties", "xml",
    "csv", "tsv", "msgpack", "cbor", "plist",
)

_EXT = {
    "json": ".json", "jsonl": ".jsonl", "yaml": ".yaml", "toml": ".toml", "ini": ".ini",
    "properties": ".properties", "xml": ".xml", "csv": ".csv", "tsv": ".tsv",
    "msgpack": ".msgpack", "cbor": ".cbor", "plist": ".plist",
}

_FMT_BY_EXT = {
    ".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl",
    ".yaml": "yaml", ".yml": "yaml", ".toml": "toml",
    ".ini": "ini", ".conf": "ini", ".cfg": "ini",
    ".properties": "properties", ".props": "properties", ".xml": "xml",
    ".csv": "csv", ".tsv": "tsv", ".msgpack": "msgpack", ".mpk": "msgpack",
    ".cbor": "cbor", ".plist": "plist",
}


def format_of(path: Path) -> str:
    fmt = _FMT_BY_EXT.get(path.suffix.lower())
    if not fmt:
        raise ConvertError(f"不支持的配置文件格式：{path.name}")
    return fmt


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _load_json(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConvertError(f"JSON 语法错误：第 {exc.lineno} 行第 {exc.colno} 列 {exc.msg}") from exc


def _load_jsonl(text: str):
    """JSON Lines / NDJSON：一行一个 JSON，空行忽略。"""
    items = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ConvertError(f"JSON Lines 第 {number} 行语法错误：{exc.msg}") from exc
    return items


def _load_yaml(text: str):
    yaml = require("yaml", "PyYAML")
    try:
        return yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001 - PyYAML 异常类型很多
        raise ConvertError(f"YAML 语法错误：{exc}") from exc


def _load_toml(text: str):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConvertError(f"TOML 语法错误：{exc}") from exc


def _load_ini(text: str):
    parser = configparser.ConfigParser(
        interpolation=None,
        strict=False,
        delimiters=("=", ":"),
        comment_prefixes=("#", ";"),
        inline_comment_prefixes=None,
        empty_lines_in_values=False,
    )
    parser.optionxform = str
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ConvertError(f"INI 语法错误：{exc}") from exc
    data: dict = {}
    defaults = dict(parser.defaults())
    if defaults:
        data["DEFAULT"] = defaults
    for section in parser.sections():
        data[section] = dict(parser.items(section))
    return data


def _load_properties(text: str) -> dict:
    result: dict = {}
    buffer = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if not buffer and (not line or line.lstrip().startswith(("#", "!"))):
            continue
        if line.endswith("\\") and not line.endswith("\\\\"):
            buffer += line[:-1]
            continue
        line = buffer + line
        buffer = ""
        if not line.strip():
            continue
        if "=" in line:
            key, _, value = line.partition("=")
        elif ":" in line:
            key, _, value = line.partition(":")
        else:
            key, value = line, ""
        result[key.strip()] = _unescape_prop(value.strip())
    if buffer:
        result[buffer.strip()] = ""
    return result


def _unescape_prop(value: str) -> str:
    out = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            nxt = value[index + 1]
            mapping = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}
            if nxt in mapping:
                out.append(mapping[nxt])
                index += 2
                continue
            if nxt == "u" and index + 6 <= len(value):
                try:
                    out.append(chr(int(value[index + 2 : index + 6], 16)))
                    index += 6
                    continue
                except ValueError:
                    pass
            out.append(nxt)
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _load_xml(text: str):
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"XML 语法错误：{exc}") from exc
    return {root.tag.split("}")[-1]: _xml_value(root)}


def _xml_value(elem):
    tag_attrs = {f"@{key}": value for key, value in elem.attrib.items()}
    children = list(elem)
    text = (elem.text or "").strip()
    if not children:
        if tag_attrs:
            result = dict(tag_attrs)
            if text:
                result["#text"] = text
            return result
        return text
    result = dict(tag_attrs)
    for child in children:
        tag = child.tag.split("}")[-1]
        value = _xml_value(child)
        if tag in result:
            if not isinstance(result[tag], list):
                result[tag] = [result[tag]]
            result[tag].append(value)
        else:
            result[tag] = value
    if text:
        result["#text"] = text
    return result


def _load_table(text: str, delimiter: str | None):
    if delimiter is None:
        delimiter = sniff_delimiter(text, ",")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = [cell.strip() for cell in rows[0]]
    if not header or any(not cell for cell in header) or len(set(header)) != len(header):
        return rows
    body = rows[1:]
    if any(len(row) != len(header) for row in body):
        return rows
    return [dict(zip(header, row)) for row in body]


def _load_msgpack(text: str, path: Path):
    data = path.read_bytes()
    value, offset = _mp_unpack(data, 0)
    if offset != len(data):
        raise ConvertError("MessagePack 文件末尾有无法识别的内容")
    return value


def _load_cbor(text: str, path: Path):
    data = path.read_bytes()
    value, offset = _cbor_unpack(data, 0)
    if offset != len(data):
        raise ConvertError("CBOR 文件末尾有无法识别的内容")
    return value


def _load_plist(text: str, path: Path):
    try:
        return plistlib.loads(path.read_bytes())
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"plist 解析失败：{exc}") from exc


def load_document(path: Path):
    """读取一个配置文件，返回 (Python 对象, 源格式)。"""
    fmt = format_of(path)
    if fmt == "msgpack":
        return _load_msgpack("", path), fmt
    if fmt == "cbor":
        return _load_cbor("", path), fmt
    if fmt == "plist":
        return _load_plist("", path), fmt
    text = read_text(path)
    if fmt == "json":
        return _load_json(text), fmt
    if fmt == "jsonl":
        return _load_jsonl(text), fmt
    if fmt == "yaml":
        return _load_yaml(text), fmt
    if fmt == "toml":
        return _load_toml(text), fmt
    if fmt == "ini":
        return _load_ini(text), fmt
    if fmt == "properties":
        return _load_properties(text), fmt
    if fmt == "xml":
        return _load_xml(text), fmt
    if fmt == "csv":
        return _load_table(text, None), fmt
    if fmt == "tsv":
        return _load_table(text, "\t"), fmt
    raise ConvertError(f"不支持的配置文件格式：{path.name}")


# ---------------------------------------------------------------------------
# 写出
# ---------------------------------------------------------------------------

def _toml_key(key: str) -> str:
    text = str(key)
    bare = text and all(
        ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9") or ch in "_-"
        for ch in text
    )
    if bare:
        return text
    return json.dumps(text, ensure_ascii=False)


def _toml_path(parts: list[str]) -> str:
    return ".".join(_toml_key(part) for part in parts)


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if value is None:
        return '""'
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def _dump_toml(obj) -> str:
    if not isinstance(obj, dict):
        obj = {"value": obj}
    lines: list[str] = []

    def is_table_array(value) -> bool:
        return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)

    def emit(parts: list[str], table: dict, header: str = ""):
        if header:
            if lines and lines[-1] != "":
                lines.append("")
            lines.append(header)
        for key, value in table.items():
            if isinstance(value, dict) or is_table_array(value):
                continue
            lines.append(f"{_toml_key(key)} = {_toml_value(value)}")
        for key, value in table.items():
            if isinstance(value, dict):
                emit(parts + [str(key)], value, "[" + _toml_path(parts + [str(key)]) + "]")
            elif is_table_array(value):
                for item in value:
                    if lines and lines[-1] != "":
                        lines.append("")
                    lines.append("[[" + _toml_path(parts + [str(key)]) + "]]")
                    emit(parts + [str(key)], item)

    emit([], obj)
    return "\n".join(lines) + "\n"


def _ini_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def _dump_ini(obj) -> str:
    if not isinstance(obj, dict):
        raise ConvertError("INI 只支持「节 → 键值」的对象结构")
    lines: list[str] = []
    top = {key: value for key, value in obj.items() if not isinstance(value, dict)}
    if top:
        lines.append("[main]")
        lines.extend(f"{key}={_ini_value(value)}" for key, value in top.items())
    for section, values in obj.items():
        if not isinstance(values, dict):
            continue
        if lines:
            lines.append("")
        lines.append(f"[{section}]")
        for key, value in values.items():
            if isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            lines.append(f"{key}={_ini_value(value)}")
    return "\n".join(lines) + "\n"


def _dump_properties(obj) -> str:
    if not isinstance(obj, dict):
        obj = {"value": obj}

    def flatten(table: dict, prefix: str = ""):
        for key, value in table.items():
            full = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                yield from flatten(value, full)
            else:
                yield full, value

    lines = []
    for key, value in flatten(obj):
        if isinstance(value, (list, tuple)):
            value = ",".join(str(item) for item in value)
        elif value is None:
            value = ""
        elif isinstance(value, bool):
            value = "true" if value else "false"
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def _xml_tag(name: str) -> str:
    text = "".join(ch if (ch.isalnum() or ch in "_-.") else "_" for ch in str(name))
    if not text or not (text[0].isalpha() or text[0] == "_"):
        text = "item_" + text
    return text


def _dump_xml(obj, stem: str) -> str:
    import xml.etree.ElementTree as ET

    if isinstance(obj, dict) and len(obj) == 1:
        root_name, payload = next(iter(obj.items()))
    else:
        root_name, payload = _xml_tag(stem), obj
    root = ET.Element(_xml_tag(root_name))

    def fill(elem, value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "#text":
                    elem.text = str(item)
                elif str(key).startswith("@"):
                    elem.set(str(key)[1:], str(item))
                else:
                    for one in item if isinstance(item, list) else [item]:
                        child = ET.SubElement(elem, _xml_tag(key))
                        fill(child, one)
        elif isinstance(value, list):
            for item in value:
                child = ET.SubElement(elem, "item")
                fill(child, item)
        elif value is not None:
            elem.text = str(value)

    fill(root, payload)
    try:
        ET.indent(root, space="  ")
    except AttributeError:  # pragma: no cover - Python < 3.9
        pass
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def _rows_of(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        if obj and all(isinstance(value, (dict, list)) for value in obj.values()):
            return [{"key": key, "value": json.dumps(value, ensure_ascii=False)} for key, value in obj.items()]
        return [obj]
    return [{"value": obj}]


def _dump_table(obj, delimiter: str) -> str:
    rows = _rows_of(obj)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\r\n")
    if not rows:
        return ""
    if all(isinstance(row, dict) for row in rows):
        header: list[str] = []
        for row in rows:
            for key in row:
                if key not in header:
                    header.append(key)
        if not header:
            return ""
        writer.writerow(header)
        for row in rows:
            line = []
            for key in header:
                value = row.get(key, "")
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                line.append(value)
            writer.writerow(line)
    elif all(isinstance(row, (list, tuple)) for row in rows):
        for row in rows:
            writer.writerow(list(row))
    else:
        for row in rows:
            writer.writerow([row])
    return buffer.getvalue()


def _mp_pack(obj) -> bytes:
    out = bytearray()

    def pack_int(value: int):
        if 0 <= value <= 0x7F:
            out.append(value)
        elif -32 <= value < 0:
            out.append(0x100 + value)
        elif 0 <= value <= 0xFF:
            out.extend((0xCC, value))
        elif 0 <= value <= 0xFFFF:
            out.append(0xCD)
            out.extend(struct.pack(">H", value))
        elif 0 <= value <= 0xFFFFFFFF:
            out.append(0xCE)
            out.extend(struct.pack(">I", value))
        elif 0 <= value <= 0xFFFFFFFFFFFFFFFF:
            out.append(0xCF)
            out.extend(struct.pack(">Q", value))
        elif -0x80 <= value < 0:
            out.append(0xD0)
            out.extend(struct.pack(">b", value))
        elif -0x8000 <= value < 0:
            out.append(0xD1)
            out.extend(struct.pack(">h", value))
        elif -0x80000000 <= value < 0:
            out.append(0xD2)
            out.extend(struct.pack(">i", value))
        else:
            out.append(0xD3)
            out.extend(struct.pack(">q", value))

    def pack(value):
        if value is None:
            out.append(0xC0)
        elif value is True:
            out.append(0xC3)
        elif value is False:
            out.append(0xC2)
        elif isinstance(value, int):
            pack_int(value)
        elif isinstance(value, float):
            out.append(0xCB)
            out.extend(struct.pack(">d", value))
        elif isinstance(value, str):
            data = value.encode("utf-8")
            if len(data) < 32:
                out.append(0xA0 | len(data))
            elif len(data) <= 0xFF:
                out.extend((0xD9, len(data)))
            elif len(data) <= 0xFFFF:
                out.append(0xDA)
                out.extend(struct.pack(">H", len(data)))
            else:
                out.append(0xDB)
                out.extend(struct.pack(">I", len(data)))
            out.extend(data)
        elif isinstance(value, (bytes, bytearray)):
            data = bytes(value)
            if len(data) <= 0xFF:
                out.extend((0xC4, len(data)))
            elif len(data) <= 0xFFFF:
                out.append(0xC5)
                out.extend(struct.pack(">H", len(data)))
            else:
                out.append(0xC6)
                out.extend(struct.pack(">I", len(data)))
            out.extend(data)
        elif isinstance(value, (list, tuple)):
            if len(value) < 16:
                out.append(0x90 | len(value))
            elif len(value) <= 0xFFFF:
                out.append(0xDC)
                out.extend(struct.pack(">H", len(value)))
            else:
                out.append(0xDD)
                out.extend(struct.pack(">I", len(value)))
            for item in value:
                pack(item)
        elif isinstance(value, dict):
            if len(value) < 16:
                out.append(0x80 | len(value))
            elif len(value) <= 0xFFFF:
                out.append(0xDE)
                out.extend(struct.pack(">H", len(value)))
            else:
                out.append(0xDF)
                out.extend(struct.pack(">I", len(value)))
            for key, item in value.items():
                pack(str(key))
                pack(item)
        else:
            pack(str(value))

    pack(obj)
    return bytes(out)


def _mp_unpack(data: bytes, offset: int):
    if offset >= len(data):
        raise ConvertError("MessagePack 数据不完整")
    code = data[offset]
    offset += 1
    if code <= 0x7F:
        return code, offset
    if code >= 0xE0:
        return code - 0x100, offset
    if 0x80 <= code <= 0x8F:
        return _mp_map(data, offset, code & 0x0F)
    if 0x90 <= code <= 0x9F:
        return _mp_array(data, offset, code & 0x0F)
    if 0xA0 <= code <= 0xBF:
        return _mp_str(data, offset, code & 0x1F)
    if code == 0xC0:
        return None, offset
    if code == 0xC2:
        return False, offset
    if code == 0xC3:
        return True, offset
    if code in (0xC4, 0xC5, 0xC6):
        sizes = {0xC4: ("B", 1), 0xC5: (">H", 2), 0xC6: (">I", 4)}
        fmt, width = sizes[code]
        length = struct.unpack(fmt, data[offset : offset + width])[0]
        offset += width
        return data[offset : offset + length], offset + length
    if code == 0xCA:
        return struct.unpack(">f", data[offset : offset + 4])[0], offset + 4
    if code == 0xCB:
        return struct.unpack(">d", data[offset : offset + 8])[0], offset + 8
    if code in (0xCC, 0xCD, 0xCE, 0xCF):
        sizes = {0xCC: ("B", 1), 0xCD: (">H", 2), 0xCE: (">I", 4), 0xCF: (">Q", 8)}
        fmt, width = sizes[code]
        return struct.unpack(fmt, data[offset : offset + width])[0], offset + width
    if code in (0xD0, 0xD1, 0xD2, 0xD3):
        sizes = {0xD0: (">b", 1), 0xD1: (">h", 2), 0xD2: (">i", 4), 0xD3: (">q", 8)}
        fmt, width = sizes[code]
        return struct.unpack(fmt, data[offset : offset + width])[0], offset + width
    if code in (0xD9, 0xDA, 0xDB):
        sizes = {0xD9: ("B", 1), 0xDA: (">H", 2), 0xDB: (">I", 4)}
        fmt, width = sizes[code]
        length = struct.unpack(fmt, data[offset : offset + width])[0]
        return _mp_str(data, offset + width, length)
    if code in (0xDC, 0xDD):
        fmt, width = ((">H", 2) if code == 0xDC else (">I", 4))
        length = struct.unpack(fmt, data[offset : offset + width])[0]
        return _mp_array(data, offset + width, length)
    if code in (0xDE, 0xDF):
        fmt, width = ((">H", 2) if code == 0xDE else (">I", 4))
        length = struct.unpack(fmt, data[offset : offset + width])[0]
        return _mp_map(data, offset + width, length)
    raise ConvertError(f"不支持的 MessagePack 类型标记：0x{code:02X}")


def _mp_str(data: bytes, offset: int, length: int):
    raw = data[offset : offset + length]
    return raw.decode("utf-8", errors="replace"), offset + length


def _mp_array(data: bytes, offset: int, length: int):
    items = []
    for _ in range(length):
        value, offset = _mp_unpack(data, offset)
        items.append(value)
    return items, offset


def _mp_map(data: bytes, offset: int, length: int):
    result = {}
    for _ in range(length):
        key, offset = _mp_unpack(data, offset)
        value, offset = _mp_unpack(data, offset)
        result[str(key)] = value
    return result, offset


def _cbor_head(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([(major << 5) | value])
    if value < 0x100:
        return bytes([(major << 5) | 24, value])
    if value < 0x10000:
        return bytes([(major << 5) | 25]) + struct.pack(">H", value)
    if value < 0x100000000:
        return bytes([(major << 5) | 26]) + struct.pack(">I", value)
    return bytes([(major << 5) | 27]) + struct.pack(">Q", value)


def _cbor_pack(obj) -> bytes:
    if obj is None:
        return b"\xf6"
    if obj is True:
        return b"\xf5"
    if obj is False:
        return b"\xf4"
    if isinstance(obj, int):
        return _cbor_head(0, obj) if obj >= 0 else _cbor_head(1, -1 - obj)
    if isinstance(obj, float):
        return b"\xfb" + struct.pack(">d", obj)
    if isinstance(obj, str):
        data = obj.encode("utf-8")
        return _cbor_head(3, len(data)) + data
    if isinstance(obj, (bytes, bytearray)):
        data = bytes(obj)
        return _cbor_head(2, len(data)) + data
    if isinstance(obj, (list, tuple)):
        return _cbor_head(4, len(obj)) + b"".join(_cbor_pack(item) for item in obj)
    if isinstance(obj, dict):
        body = b"".join(_cbor_pack(str(key)) + _cbor_pack(value) for key, value in obj.items())
        return _cbor_head(5, len(obj)) + body
    return _cbor_pack(str(obj))


def _cbor_read_length(data: bytes, offset: int, info: int):
    if info < 24:
        return info, offset
    if info == 24:
        return data[offset], offset + 1
    if info == 25:
        return struct.unpack(">H", data[offset : offset + 2])[0], offset + 2
    if info == 26:
        return struct.unpack(">I", data[offset : offset + 4])[0], offset + 4
    if info == 27:
        return struct.unpack(">Q", data[offset : offset + 8])[0], offset + 8
    raise ConvertError("CBOR 长度字段不合法")


def _cbor_unpack(data: bytes, offset: int):
    if offset >= len(data):
        raise ConvertError("CBOR 数据不完整")
    initial = data[offset]
    offset += 1
    major, info = initial >> 5, initial & 0x1F
    if major == 7:
        if info == 20:
            return False, offset
        if info == 21:
            return True, offset
        if info in (22, 23):
            return None, offset
        if info == 25:
            return struct.unpack(">e", data[offset : offset + 2])[0], offset + 2
        if info == 26:
            return struct.unpack(">f", data[offset : offset + 4])[0], offset + 4
        if info == 27:
            return struct.unpack(">d", data[offset : offset + 8])[0], offset + 8
        raise ConvertError(f"不支持的 CBOR 简单值：{info}")
    if info == 31:  # indefinite
        if major == 4:
            items = []
            while offset < len(data) and data[offset] != 0xFF:
                value, offset = _cbor_unpack(data, offset)
                items.append(value)
            return items, offset + 1
        if major == 5:
            result = {}
            while offset < len(data) and data[offset] != 0xFF:
                key, offset = _cbor_unpack(data, offset)
                value, offset = _cbor_unpack(data, offset)
                result[str(key)] = value
            return result, offset + 1
        if major in (2, 3):
            chunks = []
            while offset < len(data) and data[offset] != 0xFF:
                head = data[offset]
                offset += 1
                length, offset = _cbor_read_length(data, offset, head & 0x1F)
                chunks.append(data[offset : offset + length])
                offset += length
            raw = b"".join(chunks)
            if major == 2:
                return raw, offset + 1
            return raw.decode("utf-8", errors="replace"), offset + 1
        raise ConvertError("不支持的 CBOR 不定长类型")
    length, offset = _cbor_read_length(data, offset, info)
    if major == 0:
        return length, offset
    if major == 1:
        return -1 - length, offset
    if major == 2:
        return data[offset : offset + length], offset + length
    if major == 3:
        return data[offset : offset + length].decode("utf-8", errors="replace"), offset + length
    if major == 4:
        items = []
        for _ in range(length):
            value, offset = _cbor_unpack(data, offset)
            items.append(value)
        return items, offset
    if major == 5:
        result = {}
        for _ in range(length):
            key, offset = _cbor_unpack(data, offset)
            value, offset = _cbor_unpack(data, offset)
            result[str(key)] = value
        return result, offset
    if major == 6:
        # 标签：读出内部值，标签本身不保留（够用且不丢数据）。
        return _cbor_unpack(data, offset)
    raise ConvertError(f"不支持的 CBOR 主类型：{major}")


def dump_document(obj, target: str, stem: str) -> tuple[bytes, str]:
    """把对象序列化成目标格式，返回 (字节内容, 扩展名)。"""
    target = (target or "json").lower().lstrip(".")
    if target == "json":
        return json.dumps(obj, ensure_ascii=False, indent=2, default=str).encode("utf-8") + b"\n", ".json"
    if target == "jsonl":
        items = obj if isinstance(obj, list) else [obj]
        lines = [json.dumps(item, ensure_ascii=False, default=str) for item in items]
        return ("\n".join(lines) + "\n").encode("utf-8"), ".jsonl"
    if target == "yaml":
        yaml = require("yaml", "PyYAML")
        text = yaml.safe_dump(
            obj, allow_unicode=True, sort_keys=False, default_flow_style=False, width=120
        )
        return text.encode("utf-8"), ".yaml"
    if target == "toml":
        return _dump_toml(obj).encode("utf-8"), ".toml"
    if target == "ini":
        return _dump_ini(obj).encode("utf-8"), ".ini"
    if target == "properties":
        return _dump_properties(obj).encode("utf-8"), ".properties"
    if target == "xml":
        return _dump_xml(obj, stem).encode("utf-8"), ".xml"
    if target == "csv":
        return _dump_table(obj, ",").encode("utf-8-sig"), ".csv"
    if target == "tsv":
        return _dump_table(obj, "\t").encode("utf-8-sig"), ".tsv"
    if target == "msgpack":
        return _mp_pack(obj), ".msgpack"
    if target == "cbor":
        return _cbor_pack(obj), ".cbor"
    if target == "plist":
        return plistlib.dumps(obj, fmt=plistlib.FMT_BINARY), ".plist"
    raise ConvertError(f"不支持的输出格式：{target}")


def convert_document(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target not in SERIAL_TARGETS:
        raise ConvertError(f"不支持的输出格式：{target}")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            obj, _source = load_document(path)
            payload, ext = dump_document(obj, target, path.stem)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 转换失败：{exc}") from exc
        out = unique_out(out_dir, path.stem, ext)
        write_bytes(out, payload)
        outs.append(out)
    return outs
