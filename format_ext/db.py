# -*- coding: utf-8 -*-
"""format_ext.db — DBF 与 SQLite 数据库互转。

* DBF（dBASE III/IV）读写全部手写，支持 C/N/F/L/D 字段，中文按 GB18030 解码；
* SQLite 用标准库 sqlite3：导出时每张表一个 CSV，或整体一个 JSON；
  导入时把 CSV / JSON / DBF 的每一行写进一张新表。
不依赖 Access 驱动，也就不需要安装 Office。
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import struct
import time
from pathlib import Path

from .common import ConvertError, read_text, unique_out, write_text

DB_EXTS = (".dbf", ".sqlite", ".sqlite3", ".db")
DATA_EXTS = (".csv", ".json", ".dbf")

_TYPE_NAMES = {
    "C": "字符", "N": "数值", "F": "浮点", "L": "逻辑", "D": "日期",
    "M": "备注", "I": "整数", "B": "双精度", "T": "时间", "Y": "货币",
}


def _dbf_text(raw: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding).strip("\x00 ").strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace").strip("\x00 ").strip()


def read_dbf(path: Path) -> tuple[list[str], list[dict]]:
    data = path.read_bytes()
    if len(data) < 32:
        raise ConvertError(f"{path.name} 不是有效的 DBF 文件")
    count = struct.unpack_from("<I", data, 4)[0]
    header_len = struct.unpack_from("<H", data, 8)[0]
    record_len = struct.unpack_from("<H", data, 10)[0]
    if header_len < 33 or record_len < 1:
        raise ConvertError(f"{path.name} 的 DBF 表头损坏")
    fields: list[tuple[str, str, int, int]] = []
    offset = 32
    while offset + 32 <= header_len and data[offset] != 0x0D:
        descriptor = data[offset : offset + 32]
        name = _dbf_text(descriptor[:11])
        field_type = chr(descriptor[11]).upper()
        length = descriptor[16]
        decimals = descriptor[17]
        if name:
            fields.append((name, field_type, length, decimals))
        offset += 32
    if not fields:
        raise ConvertError(f"{path.name} 里没有字段定义")
    rows: list[dict] = []
    position = header_len
    for _ in range(count):
        record = data[position : position + record_len]
        position += record_len
        if len(record) < record_len:
            break
        if record[0:1] == b"*":
            continue
        values: dict = {}
        cursor = 1
        for name, field_type, length, decimals in fields:
            raw = record[cursor : cursor + length]
            cursor += length
            text = _dbf_text(raw)
            if field_type in ("N", "F", "I", "B", "Y"):
                if not text:
                    values[name] = ""
                else:
                    try:
                        number = float(text)
                        values[name] = int(number) if decimals == 0 and number.is_integer() else number
                    except ValueError:
                        values[name] = text
            elif field_type == "L":
                values[name] = text.upper() in ("Y", "T", "1")
            elif field_type == "D" and len(text) == 8 and text.isdigit():
                values[name] = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
            else:
                values[name] = text
        rows.append(values)
    return [field[0] for field in fields], rows


def _dbf_field_spec(values: list, name: str) -> tuple[str, int, int]:
    sample = [value for value in values if value not in ("", None)]
    if sample and all(isinstance(value, bool) for value in sample):
        return "L", 1, 0
    if sample and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in sample):
        decimals = 0 if all(isinstance(value, int) or float(value).is_integer() for value in sample) else 2
        longest = max(len(f"{value:.{decimals}f}") for value in sample)
        return "N", max(1, min(20, longest + 1)), decimals
    if sample and all(
        isinstance(value, str) and len(value) == 10 and value[4] == "-" and value[7] == "-"
        for value in sample
    ):
        return "D", 8, 0
    # DBF 的长度按字节算，中文一个字符占 2～3 字节，用编码后的长度最稳妥。
    longest = max(
        [len(str(value).encode("gb18030", errors="replace")) for value in sample] or [1]
    )
    return "C", max(1, min(254, longest + 1)), 0


def _dbf_field_name(name: str, index: int, used: set[str]) -> str:
    """DBF 字段名只允许 ASCII；中文列名退化为 F1/F2…，避免被读成乱码。"""
    raw = str(name)
    safe = "".join(ch if (ch.isascii() and (ch.isalnum() or ch == "_")) else "_" for ch in raw)
    safe = safe.strip("_")[:10]
    if not safe or not safe[0].isalpha():
        safe = f"F{index}"
    base = safe
    counter = 1
    while safe.lower() in used:
        suffix = str(counter)
        safe = base[: 10 - len(suffix)] + suffix
        counter += 1
    used.add(safe.lower())
    return safe


def write_dbf(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    if not fieldnames:
        raise ConvertError("没有可写入 DBF 的列")
    specs = []
    used: set[str] = set()
    for index, name in enumerate(fieldnames, 1):
        values = [row.get(name, "") for row in rows]
        field_type, length, decimals = _dbf_field_spec(values, name)
        specs.append((name, _dbf_field_name(name, index, used), field_type, length, decimals))
    record_len = 1 + sum(spec[3] for spec in specs)
    header_len = 32 + 32 * len(specs) + 1
    today = time.localtime()
    header = bytearray()
    header.append(0x03)
    header.extend(bytes([today.tm_year - 1900, today.tm_mon, today.tm_mday]))
    header.extend(struct.pack("<I", len(rows)))
    header.extend(struct.pack("<HH", header_len, record_len))
    header.extend(b"\x00" * 20)
    for _source, name, field_type, length, decimals in specs:
        descriptor = bytearray(32)
        encoded = name.encode("ascii", errors="replace")[:10]
        descriptor[: len(encoded)] = encoded
        descriptor[11] = ord(field_type)
        descriptor[16] = length
        descriptor[17] = decimals
        header.extend(descriptor)
    header.append(0x0D)
    body = bytearray()
    for row in rows:
        body.append(0x20)
        for source, _name, field_type, length, decimals in specs:
            value = row.get(source, "")
            if field_type == "N":
                if isinstance(value, bool) or value in ("", None):
                    text = ""
                else:
                    try:
                        text = f"{float(value):.{decimals}f}"
                    except (TypeError, ValueError):
                        text = str(value)
                body.extend(text.encode("ascii", errors="replace")[:length].rjust(length))
            elif field_type == "L":
                body.extend(b"T" if value in (True, "1", "Y", "y", "true") else b"F")
            elif field_type == "D":
                text = str(value or "").replace("-", "")[:8]
                body.extend(text.encode("ascii", errors="replace").ljust(length))
            else:
                text = str(value if value is not None else "")
                body.extend(text.encode("gb18030", errors="replace")[:length].ljust(length))
    try:
        path.write_bytes(bytes(header) + bytes(body) + b"\x1a")
    except OSError as exc:
        raise ConvertError(f"写入 {path.name} 失败：{exc}") from exc


# ---------------------------------------------------------------------------
# SQLite
# ---------------------------------------------------------------------------

def _quote(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def read_sqlite(path: Path) -> dict[str, dict]:
    uri = "file:" + path.resolve().as_posix() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ConvertError(f"{path.name} 不是可读取的 SQLite 数据库：{exc}") from exc
    try:
        connection.row_factory = sqlite3.Row
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        if not tables:
            raise ConvertError(f"{path.name} 里没有数据表")
        result: dict[str, dict] = {}
        for table in tables:
            cursor = connection.execute(f"SELECT * FROM {_quote(table)}")
            columns = [item[0] for item in cursor.description or []]
            rows = [
                {column: row[column] for column in columns}
                for row in cursor.fetchall()
            ]
            result[table] = {"columns": columns, "rows": rows}
        return result
    except sqlite3.Error as exc:
        raise ConvertError(f"{path.name} 读取失败：{exc}") from exc
    finally:
        connection.close()


def write_sqlite(path: Path, rows: list[dict], table: str) -> None:
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    if not columns:
        raise ConvertError("没有可写入数据库的列")
    try:
        connection = sqlite3.connect(str(path))
    except sqlite3.Error as exc:
        raise ConvertError(f"创建 {path.name} 失败：{exc}") from exc
    try:
        types = {}
        for column in columns:
            sample = [row.get(column) for row in rows if row.get(column) not in (None, "")]
            if sample and all(isinstance(value, int) and not isinstance(value, bool) for value in sample):
                types[column] = "INTEGER"
            elif sample and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in sample):
                types[column] = "REAL"
            else:
                types[column] = "TEXT"
        definition = ", ".join(f"{_quote(column)} {types[column]}" for column in columns)
        connection.execute(f"CREATE TABLE {_quote(table)} ({definition})")
        placeholders = ", ".join("?" for _ in columns)
        connection.executemany(
            f"INSERT INTO {_quote(table)} VALUES ({placeholders})",
            [
                tuple(
                    json.dumps(row.get(column), ensure_ascii=False)
                    if isinstance(row.get(column), (dict, list))
                    else row.get(column)
                    for column in columns
                )
                for row in rows
            ],
        )
        connection.commit()
    except sqlite3.Error as exc:
        raise ConvertError(f"写入 {path.name} 失败：{exc}") from exc
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# 表格读写辅助
# ---------------------------------------------------------------------------

def _rows_from_csv(path: Path) -> list[dict]:
    text = read_text(path)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ConvertError(f"{path.name} 没有表头")
    return [
        {(name or "").strip(): value for name, value in row.items()}
        for row in reader
        if any((value or "").strip() for value in row.values())
    ]


def _rows_from_json(path: Path) -> list[dict]:
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConvertError(f"{path.name} 不是有效的 JSON：{exc}") from exc
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        raise ConvertError(f"{path.name} 需要是对象数组才能写入数据库")
    result = []
    for item in data:
        if not isinstance(item, dict):
            raise ConvertError(f"{path.name} 里有非对象元素，无法写入数据库")
        result.append(
            {key: value if not isinstance(value, (dict, list)) else json.dumps(value, ensure_ascii=False)
             for key, value in item.items()}
        )
    return result


def _write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    write_text(path, buffer.getvalue(), encoding="utf-8-sig")


# ---------------------------------------------------------------------------
# 注册用 handler
# ---------------------------------------------------------------------------

def db_to_data(files, out_dir: Path, target: str = "csv") -> list[Path]:
    target = (target or "csv").lower().lstrip(".")
    if target not in ("csv", "json"):
        raise ConvertError("数据库只能导出 csv 或 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        suffix = path.suffix.lower()
        if suffix == ".dbf":
            columns, rows = read_dbf(path)
            if target == "json":
                out = unique_out(out_dir, path.stem, "json")
                write_text(out, json.dumps(rows, ensure_ascii=False, indent=2))
                outs.append(out)
            else:
                out = unique_out(out_dir, path.stem, "csv")
                _write_csv(out, rows, columns)
                outs.append(out)
        elif suffix in (".sqlite", ".sqlite3", ".db"):
            tables = read_sqlite(path)
            if target == "json":
                out = unique_out(out_dir, path.stem, "json")
                write_text(out, json.dumps(tables, ensure_ascii=False, indent=2, default=str))
                outs.append(out)
            else:
                for table, payload in tables.items():
                    out = unique_out(out_dir, f"{path.stem}_{table}", "csv")
                    _write_csv(out, payload["rows"], payload["columns"])
                    outs.append(out)
        else:
            raise ConvertError(f"不支持的数据库文件：{path.name}")
    return outs


def data_to_db(files, out_dir: Path, target: str = "sqlite") -> list[Path]:
    target = (target or "sqlite").lower().lstrip(".")
    if target not in ("sqlite", "dbf"):
        raise ConvertError("表格数据只能转成 sqlite 或 dbf")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        suffix = path.suffix.lower()
        if suffix == ".csv":
            rows = _rows_from_csv(path)
        elif suffix == ".json":
            rows = _rows_from_json(path)
        elif suffix == ".dbf":
            columns, rows = read_dbf(path)
            rows = [{key: row.get(key, "") for key in columns} for row in rows]
        else:
            raise ConvertError(f"不支持导入数据库的格式：{path.name}")
        if not rows:
            raise ConvertError(f"{path.name} 里没有数据行")
        if target == "sqlite":
            out = unique_out(out_dir, path.stem, "sqlite")
            staging = out.with_name(out.name + ".part")
            try:
                write_sqlite(staging, rows, path.stem)
                staging.replace(out)
            finally:
                if staging.exists():
                    staging.unlink(missing_ok=True)
        else:
            columns = list(rows[0].keys())
            out = unique_out(out_dir, path.stem, "dbf")
            write_dbf(out, rows, columns)
        outs.append(out)
    return outs
