# -*- coding: utf-8 -*-
"""format_ext.mailfmt — 邮件、联系人、日历。

邮件（.eml / .mbox）用标准库 email 解析：可导出 TXT / HTML / JSON，
MBOX 可以按封拆成 .eml，也可以把多封 EML 合并回 .mbox。
vCard（.vcf）与 iCalendar（.ics）解析成表格/JSON，方便 Excel 查看。
"""
from __future__ import annotations

import csv
import io
import json
import mailbox
import re
import time
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.parser import BytesParser
from pathlib import Path

from .common import (
    ConvertError,
    html_to_text,
    read_text,
    safe_stem,
    sniff_delimiter,
    unique_out,
    write_bytes,
    write_text,
)

MAIL_EXTS = (".eml", ".mbox")
CONTACT_EXTS = (".vcf",)
CALENDAR_EXTS = (".ics",)

_HEADER_NAMES = (
    "From", "To", "Cc", "Bcc", "Subject", "Date", "Message-ID", "Reply-To",
    "Return-Path", "Content-Type", "User-Agent", "X-Mailer",
)


def _parse_message(path: Path):
    try:
        return BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"{path.name} 不是可读取的邮件文件：{exc}") from exc


def _part_text(part) -> str:
    try:
        value = part.get_content()
        return value if isinstance(value, str) else ""
    except Exception:  # noqa: BLE001 - 编码异常时退回原始载荷
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", errors="replace")


def _message_bodies(msg) -> tuple[str, str]:
    text_chunks: list[str] = []
    html_chunks: list[str] = []
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        if part.get_filename():
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            text_chunks.append(_part_text(part))
        elif ctype == "text/html":
            html_chunks.append(_part_text(part))
    text = "\n".join(chunk for chunk in text_chunks if chunk).strip()
    html = "\n".join(chunk for chunk in html_chunks if chunk).strip()
    if not text and html:
        text = html_to_text(html)
    return text, html


def _attachments(msg) -> list[dict]:
    result = []
    for part in msg.walk():
        filename = part.get_filename()
        if not filename:
            continue
        payload = part.get_payload(decode=True) or b""
        result.append({
            "文件名": str(filename),
            "类型": part.get_content_type(),
            "大小": len(payload),
        })
    return result


def _header_dict(msg) -> dict:
    headers = {}
    for key, value in msg.items():
        text = str(value)
        if key in headers:
            headers[key] = f"{headers[key]}\n{text}"
        else:
            headers[key] = text
    return headers


def message_to_record(msg) -> dict:
    text, html = _message_bodies(msg)
    return {
        "主题": str(msg.get("Subject", "") or ""),
        "发件人": str(msg.get("From", "") or ""),
        "收件人": str(msg.get("To", "") or ""),
        "抄送": str(msg.get("Cc", "") or ""),
        "日期": str(msg.get("Date", "") or ""),
        "Message-ID": str(msg.get("Message-ID", "") or ""),
        "正文": text,
        "HTML": html,
        "附件": _attachments(msg),
        "头部": _header_dict(msg),
    }


def _render_text(record: dict) -> str:
    lines = [
        f"主题：{record['主题']}",
        f"发件人：{record['发件人']}",
        f"收件人：{record['收件人']}",
    ]
    if record["抄送"]:
        lines.append(f"抄送：{record['抄送']}")
    lines.append(f"日期：{record['日期']}")
    if record["附件"]:
        lines.append("附件：" + "、".join(item["文件名"] for item in record["附件"]))
    lines.append("")
    lines.append(record["正文"].strip())
    return "\n".join(lines).strip() + "\n"


def _html_escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _render_html(record: dict) -> str:
    body = record["HTML"] or f"<pre style='white-space:pre-wrap'>{_html_escape(record['正文'])}</pre>"
    attachments = ""
    if record["附件"]:
        items = "".join(
            f"<li>{_html_escape(item['文件名'])}（{_html_escape(item['类型'])}，{item['大小']} 字节）</li>"
            for item in record["附件"]
        )
        attachments = f"<h3>附件</h3><ul>{items}</ul>"
    rows = "".join(
        f"<tr><th style='text-align:left;padding-right:12px'>{_html_escape(key)}</th>"
        f"<td>{_html_escape(value)}</td></tr>"
        for key, value in (
            ("主题", record["主题"]), ("发件人", record["发件人"]),
            ("收件人", record["收件人"]), ("抄送", record["抄送"]), ("日期", record["日期"]),
        )
        if value
    )
    return (
        "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
        f"<title>{_html_escape(record['主题'])}</title></head><body>"
        f"<table>{rows}</table><hr>{body}{attachments}</body></html>\n"
    )


def convert_mail(files, out_dir: Path, target: str = "txt") -> list[Path]:
    target = (target or "txt").lower().lstrip(".")
    if target not in ("txt", "html"):
        raise ConvertError("邮件目前只能转成 txt 或 html")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        record = message_to_record(_parse_message(path))
        out = unique_out(out_dir, path.stem, target)
        write_text(out, _render_html(record) if target == "html" else _render_text(record))
        outs.append(out)
    return outs


def export_mail_json(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target != "json":
        raise ConvertError("邮件结构目前只支持导出 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        record = message_to_record(_parse_message(path))
        out = unique_out(out_dir, path.stem + "_结构", "json")
        write_text(out, json.dumps(record, ensure_ascii=False, indent=2))
        outs.append(out)
    return outs


def split_mbox(files, out_dir: Path) -> list[Path]:
    """一个 .mbox 拆成每封一个 .eml。"""
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        if path.suffix.lower() in (".eml",):
            # 已经是单封邮件，原样复制一份 EML 即可。
            out = unique_out(out_dir, path.stem, "eml")
            write_bytes(out, path.read_bytes())
            outs.append(out)
            continue
        try:
            box = mailbox.mbox(str(path), create=False)
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 不是可读取的 MBOX：{exc}") from exc
        count = 0
        try:
            for index, message in enumerate(box, 1):
                subject = safe_stem(str(message.get("Subject", "") or "邮件"), "邮件", 40)
                out = unique_out(out_dir, f"{path.stem}_{index:04d}_{subject}", "eml")
                write_bytes(out, message.as_bytes(policy=policy.default))
                outs.append(out)
                count += 1
        finally:
            box.close()
        if count == 0:
            raise ConvertError(f"{path.name} 里没有邮件")
    return outs


def merge_mbox(files, out_dir: Path) -> list[Path]:
    """多封 .eml 合并成一个 .mbox。"""
    import os

    out = unique_out(out_dir, "合并邮件", "mbox")
    staging = out.with_name(out.name + ".part")
    try:
        box = mailbox.mbox(str(staging), create=True, factory=None)
        try:
            box.lock()
            for item in files:
                path = Path(item)
                box.add(message_from_bytes(path.read_bytes(), policy=policy.default))
            box.flush()
            box.unlock()
        finally:
            box.close()
        if not staging.exists() or staging.stat().st_size == 0:
            raise ConvertError("合并 MBOX 失败：没有生成文件")
        os.replace(staging, out)
    finally:
        if staging.exists():
            staging.unlink(missing_ok=True)
    return [out]


# ---------------------------------------------------------------------------
# vCard
# ---------------------------------------------------------------------------

def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _split_property(line: str) -> tuple[str, str]:
    key_part, _, value = line.partition(":")
    name = key_part.split(";")[0].upper()
    return name, value


def parse_vcards(text: str) -> list[dict]:
    cards: list[dict] = []
    current: dict | None = None
    for line in _unfold(text):
        if not line.strip():
            continue
        upper = line.strip().upper()
        if upper == "BEGIN:VCARD":
            current = {"电话": [], "邮箱": [], "网址": []}
            continue
        if upper == "END:VCARD":
            if current is not None:
                cards.append(_finish_card(current))
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name, value = _split_property(line)
        value = value.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";")
        if name == "FN":
            current["姓名"] = value
        elif name == "N":
            parts = value.split(";")
            parts += [""] * (5 - len(parts))
            current["姓"], current["名"], current["中间名"], current["前缀"], current["后缀"] = parts[:5]
        elif name == "TEL":
            if value not in current["电话"]:
                current["电话"].append(value)
        elif name == "EMAIL":
            if value not in current["邮箱"]:
                current["邮箱"].append(value)
        elif name == "ORG":
            current["单位"] = value.replace(";", " / ")
        elif name == "TITLE":
            current["职务"] = value
        elif name == "ADR":
            parts = [item for item in value.split(";") if item]
            current["地址"] = " ".join(parts)
        elif name == "BDAY":
            current["生日"] = value
        elif name == "NOTE":
            current["备注"] = value
        elif name == "URL":
            current["网址"].append(value)
        elif name == "UID":
            current["UID"] = value
    return cards


def _finish_card(card: dict) -> dict:
    card.setdefault("姓名", "")
    if not card["姓名"]:
        card["姓名"] = f"{card.get('姓', '')}{card.get('名', '')}".strip()
    card["电话"] = "; ".join(card["电话"])
    card["邮箱"] = "; ".join(card["邮箱"])
    card["网址"] = "; ".join(card["网址"])
    for key in ("姓", "名", "中间名", "前缀", "后缀", "单位", "职务", "地址", "生日", "备注", "UID"):
        card.setdefault(key, "")
    return card


_CONTACT_COLUMNS = (
    "姓名", "姓", "名", "中间名", "前缀", "后缀", "电话", "邮箱",
    "单位", "职务", "地址", "生日", "备注", "网址", "UID",
)


def convert_contacts(files, out_dir: Path, target: str = "csv") -> list[Path]:
    target = (target or "csv").lower().lstrip(".")
    if target not in ("csv", "json"):
        raise ConvertError("联系人只能导出 csv 或 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        cards = parse_vcards(read_text(path))
        if not cards:
            raise ConvertError(f"{path.name} 里没有解析到 vCard 联系人")
        out = unique_out(out_dir, path.stem, target)
        if target == "json":
            write_text(out, json.dumps(cards, ensure_ascii=False, indent=2))
        else:
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=list(_CONTACT_COLUMNS), lineterminator="\r\n")
            writer.writeheader()
            writer.writerows(
                {key: card.get(key, "") for key in _CONTACT_COLUMNS} for card in cards
            )
            write_text(out, buffer.getvalue(), encoding="utf-8-sig")
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# 表格 → vCard / iCalendar（反向）
# ---------------------------------------------------------------------------

def _rows_from_source(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv"):
        text = read_text(path)
        delimiter = "\t" if suffix == ".tsv" else sniff_delimiter(text, ",")
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        if not reader.fieldnames:
            raise ConvertError(f"{path.name} 没有表头")
        return [
            {str(key or "").strip(): value for key, value in row.items()}
            for row in reader
            if any(str(value or "").strip() for value in row.values())
        ]
    if suffix == ".xlsx":
        from .extras import read_table

        header, body = read_table(path)
        return [
            {str(key or "").strip(): value for key, value in zip(header, row)}
            for row in body
            if any(str(value or "").strip() for value in row)
        ]
    if suffix == ".json":
        try:
            data = json.loads(read_text(path))
        except json.JSONDecodeError as exc:
            raise ConvertError(f"{path.name} 不是有效的 JSON：{exc}") from exc
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not data:
            raise ConvertError(f"{path.name} 需要是对象数组")
        rows = [
            {str(key).strip(): value for key, value in item.items()}
            for item in data
            if isinstance(item, dict)
        ]
        if not rows:
            raise ConvertError(f"{path.name} 里没有对象行")
        return rows
    raise ConvertError(f"反向生成联系人需要 CSV / TSV / JSON 输入，而不是 {path.name}")


def _row_value(row: dict, *aliases: str) -> str:
    normalized = {str(key).strip().lower(): value for key, value in row.items() if key}
    for alias in aliases:
        value = normalized.get(alias.lower())
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _vcf_escape(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\n", "\\n")
    )


def data_to_contacts(files, out_dir: Path, target: str = "vcf") -> list[Path]:
    """CSV / TSV / JSON（每行一个联系人）→ vCard 3.0。"""
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        rows = _rows_from_source(path)
        cards = []
        for row in rows:
            full = _row_value(row, "姓名", "名称", "name", "fn", "fullname", "full name")
            last = _row_value(row, "姓", "last", "lastname", "family")
            first = _row_value(row, "名", "first", "firstname", "given")
            if not full:
                full = f"{last}{first}".strip() or "未命名"
            lines = [
                "BEGIN:VCARD",
                "VERSION:3.0",
                f"N:{_vcf_escape(last)};{_vcf_escape(first)};;;",
                f"FN:{_vcf_escape(full)}",
            ]
            organization = _row_value(row, "单位", "org", "company", "organization")
            if organization:
                lines.append(f"ORG:{_vcf_escape(organization)}")
            title = _row_value(row, "职务", "title", "position")
            if title:
                lines.append(f"TITLE:{_vcf_escape(title)}")
            for phone in re.split(r"[;；,，/]+", _row_value(row, "电话", "tel", "phone", "mobile")):
                if phone.strip():
                    lines.append(f"TEL;TYPE=CELL:{_vcf_escape(phone.strip())}")
            for email in re.split(r"[;；,，\s]+", _row_value(row, "邮箱", "email", "mail")):
                if email.strip():
                    lines.append(f"EMAIL:{_vcf_escape(email.strip())}")
            address = _row_value(row, "地址", "adr", "address")
            if address:
                lines.append(f"ADR;TYPE=HOME:;;{_vcf_escape(address)};;;;")
            birthday = _row_value(row, "生日", "bday", "birthday")
            if birthday:
                lines.append(f"BDAY:{_vcf_escape(birthday)}")
            note = _row_value(row, "备注", "note", "notes")
            if note:
                lines.append(f"NOTE:{_vcf_escape(note)}")
            website = _row_value(row, "网址", "url", "website")
            if website:
                lines.append(f"URL:{_vcf_escape(website)}")
            lines.append("END:VCARD")
            cards.append("\r\n".join(lines))
        if not cards:
            raise ConvertError(f"{path.name} 里没有可写入的联系人")
        out = unique_out(out_dir, path.stem, "vcf")
        write_text(out, "\r\n".join(cards) + "\r\n")
        outs.append(out)
    return outs


def _ics_escape(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\n", "\\n")
    )


def _ics_time(value: str) -> tuple[str, str] | None:
    text = str(value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{8}T\d{6}Z?", text):
        return "", text
    if re.fullmatch(r"\d{8}", text):
        return ";VALUE=DATE", text
    if len(text) == 10 and text[4] in "-/" and text[7] in "-/":
        try:
            parsed = datetime.strptime(text.replace("/", "-"), "%Y-%m-%d")
            return ";VALUE=DATE", parsed.strftime("%Y%m%d")
        except ValueError:
            return None
    cleaned = text
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    parsed = None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
        return "", parsed.strftime("%Y%m%dT%H%M%SZ")
    return "", parsed.strftime("%Y%m%dT%H%M%S")


def data_to_calendar(files, out_dir: Path, target: str = "ics") -> list[Path]:
    """CSV / TSV / JSON（每行一个日程）→ iCalendar。"""
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        rows = _rows_from_source(path)
        events = []
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        for index, row in enumerate(rows, 1):
            start_raw = _row_value(row, "开始", "start", "dtstart", "起始", "开始时间")
            start = _ics_time(start_raw)
            if start is None:
                raise ConvertError(
                    f"{path.name} 第 {index} 行没有可识别的开始时间"
                    "（列名用「开始」/ start，格式如 2024-01-01 10:00:00）"
                )
            end = _ics_time(_row_value(row, "结束", "end", "dtend", "结束时间"))
            summary = _row_value(row, "标题", "summary", "title", "主题") or "未命名日程"
            lines = [
                "BEGIN:VEVENT",
                f"UID:{int(time.time())}-{index}-{_ics_escape(path.stem)}@format-converter",
                f"DTSTAMP:{stamp}",
                f"DTSTART{start[0]}:{start[1]}",
            ]
            if end is not None:
                lines.append(f"DTEND{end[0]}:{end[1]}")
            lines.append(f"SUMMARY:{_ics_escape(summary)}")
            for key, label in (
                ("地点", "LOCATION"), ("location", "LOCATION"),
                ("描述", "DESCRIPTION"), ("description", "DESCRIPTION"),
                ("状态", "STATUS"), ("status", "STATUS"),
                ("重复", "RRULE"), ("rrule", "RRULE"),
            ):
                value = _row_value(row, key)
                if value:
                    lines.append(f"{label}:{_ics_escape(value)}")
            lines.append("END:VEVENT")
            events.append("\r\n".join(lines))
        if not events:
            raise ConvertError(f"{path.name} 里没有可写入的日程")
        payload = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//format-converter//CN",
                "CALSCALE:GREGORIAN",
                *events,
                "END:VCALENDAR",
            ]
        )
        out = unique_out(out_dir, path.stem, "ics")
        write_text(out, payload + "\r\n")
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# iCalendar
# ---------------------------------------------------------------------------

def _ics_datetime(value: str) -> str:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1]
        suffix = " (UTC)"
    else:
        suffix = ""
    if "T" in text:
        date, _, clock = text.partition("T")
        if len(clock) >= 6:
            return f"{date[:4]}-{date[4:6]}-{date[6:8]} {clock[:2]}:{clock[2:4]}:{clock[4:6]}{suffix}"
        return f"{date[:4]}-{date[4:6]}-{date[6:8]} {clock}{suffix}"
    if len(text) == 8:
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def parse_ics(text: str) -> list[dict]:
    events: list[dict] = []
    current: dict | None = None
    for line in _unfold(text):
        stripped = line.strip()
        if stripped.upper() == "BEGIN:VEVENT":
            current = {"开始": "", "结束": "", "标题": "", "地点": "", "描述": "",
                       "状态": "", "重复": "", "组织者": "", "参与人": [], "UID": ""}
            continue
        if stripped.upper() == "END:VEVENT":
            if current is not None:
                current["参与人"] = "; ".join(current["参与人"])
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name, value = _split_property(line)
        if name == "DTSTART":
            current["开始"] = _ics_datetime(value)
        elif name == "DTEND":
            current["结束"] = _ics_datetime(value)
        elif name == "SUMMARY":
            current["标题"] = value
        elif name == "LOCATION":
            current["地点"] = value
        elif name == "DESCRIPTION":
            current["描述"] = value.replace("\\n", "\n")
        elif name == "STATUS":
            current["状态"] = value
        elif name == "RRULE":
            current["重复"] = value
        elif name == "ORGANIZER":
            current["组织者"] = value.replace("mailto:", "")
        elif name == "ATTENDEE":
            person = value.replace("mailto:", "")
            if person not in current["参与人"]:
                current["参与人"].append(person)
        elif name == "UID":
            current["UID"] = value
    return events


def convert_calendar(files, out_dir: Path, target: str = "csv") -> list[Path]:
    target = (target or "csv").lower().lstrip(".")
    if target not in ("csv", "json"):
        raise ConvertError("日历只能导出 csv 或 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        events = parse_ics(read_text(path))
        if not events:
            raise ConvertError(f"{path.name} 里没有解析到 VEVENT 日程")
        out = unique_out(out_dir, path.stem, target)
        if target == "json":
            write_text(out, json.dumps(events, ensure_ascii=False, indent=2))
        else:
            columns = ["开始", "结束", "标题", "地点", "描述", "状态", "重复", "组织者", "参与人", "UID"]
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\r\n")
            writer.writeheader()
            writer.writerows(events)
            write_text(out, buffer.getvalue(), encoding="utf-8-sig")
        outs.append(out)
    return outs
