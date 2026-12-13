# -*- coding: utf-8 -*-
"""format_ext.fonts — 字体格式互转与信息导出。

TTF / OTF / WOFF / WOFF2 / TTC 读取，输出 TTF / OTF / WOFF / WOFF2，
使用 fontTools 直接读写字体表；WOFF2 需要 brotli。TTF 与 OTF 之间只改变
容器封装，不做 CFF ↔ TrueType 轮廓互转（这一步需要逐字形重算贝塞尔曲线，
本工具不冒充能做到）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .common import ConvertError, require, unique_out, write_text

FONT_EXTS = (".ttf", ".otf", ".woff", ".woff2", ".ttc")
FONT_TARGETS = ("ttf", "otf", "woff", "woff2")

_NAME_IDS = {
    0: "版权",
    1: "字体家族",
    2: "子家族",
    3: "唯一标识",
    4: "全名",
    5: "版本",
    6: "PostScript 名",
    7: "商标",
    8: "制造商",
    9: "设计者",
    10: "描述",
    11: "厂商主页",
    13: "许可",
    14: "许可链接",
    16: "排版家族",
    17: "排版子家族",
}


def _load_font(path: Path):
    ttLib = require("fontTools.ttLib", "字体处理库 fontTools")
    kwargs = {}
    if path.suffix.lower() == ".ttc":
        kwargs["fontNumber"] = 0
    try:
        return ttLib.TTFont(str(path), **kwargs)
    except Exception as exc:  # noqa: BLE001 - 损坏字体/不支持的压缩
        raise ConvertError(f"{path.name} 不是可读取的字体文件：{exc}") from exc


def font_kind(font) -> str:
    if "CFF " in font:
        return "OpenType (CFF)"
    if "glyf" in font:
        return "TrueType (glyf)"
    return "未知"


def convert_fonts(files, out_dir: Path, target: str = "ttf") -> list[Path]:
    target = (target or "ttf").lower().lstrip(".")
    if target not in FONT_TARGETS:
        raise ConvertError(f"不支持的字体目标格式：{target}")
    if target == "woff2":
        require("brotli", "WOFF2 压缩库 brotli")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        font = _load_font(path)
        try:
            font.flavor = {"woff": "woff", "woff2": "woff2"}.get(target)
            out = unique_out(out_dir, path.stem, target)
            staging = out.with_name(out.name + ".part")
            try:
                font.save(str(staging))
                if not staging.exists() or staging.stat().st_size == 0:
                    raise ConvertError(f"{path.name} 写入 {target} 失败")
                os.replace(staging, out)
            finally:
                if staging.exists():
                    staging.unlink(missing_ok=True)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 转 {target} 失败：{exc}") from exc
        finally:
            try:
                font.close()
            except Exception:  # noqa: BLE001
                pass
        outs.append(out)
    return outs


def _best_name(name_table, name_id: int) -> str:
    if name_table is None:
        return ""
    best = ""
    best_score = -1
    for record in name_table.names:
        if record.nameID != name_id:
            continue
        try:
            text = str(record.toUnicode()).strip()
        except Exception:  # noqa: BLE001
            continue
        if not text:
            continue
        score = 0
        if record.platformID == 3:
            score += 4
        if record.langID in (0x804, 0x409):
            score += 2
        if record.langID == 0x804:
            score += 1
        if score > best_score:
            best, best_score = text, score
    if not best and name_table.names:
        try:
            best = str(name_table.getDebugName(name_id) or "")
        except Exception:  # noqa: BLE001
            best = ""
    return best


def font_info(path: Path) -> dict:
    font = _load_font(path)
    try:
        name_table = font["name"] if "name" in font else None
        names = {}
        for name_id in sorted(_NAME_IDS):
            value = _best_name(name_table, name_id)
            if value:
                names[_NAME_IDS[name_id]] = value
        info = {
            "文件": path.name,
            "容器格式": {
                "ttf": "TrueType", "otf": "OpenType", "woff": "WOFF",
                "woff2": "WOFF2", "ttc": "TrueType Collection",
            }.get(path.suffix.lower().lstrip("."), path.suffix.lstrip(".")),
            "轮廓类型": font_kind(font),
            "字形数量": len(font.getGlyphOrder()),
            "表数量": len(font.keys()),
            "表列表": sorted(font.keys()),
            "名称": names,
        }
        if "head" in font:
            head = font["head"]
            info["head"] = {
                "unitsPerEm": head.unitsPerEm,
                "xMin": head.xMin, "yMin": head.yMin,
                "xMax": head.xMax, "yMax": head.yMax,
                "macStyle": head.macStyle,
                "created": str(head.created) if getattr(head, "created", None) else "",
            }
        if "hhea" in font:
            hhea = font["hhea"]
            info["行高"] = {
                "ascender": hhea.ascent,
                "descender": hhea.descent,
                "lineGap": hhea.lineGap,
            }
        if "OS/2" in font:
            os2 = font["OS/2"]
            panose = getattr(os2, "panose", None)
            panose_info = {}
            for field_name in (
                "bFamilyType", "bSerifStyle", "bWeight", "bProportion", "bContrast",
                "bStrokeVariation", "bArmStyle", "bLetterForm", "bMidline", "bXHeight",
            ):
                value = getattr(panose, field_name, None)
                if isinstance(value, int):
                    panose_info[field_name] = value
            info["OS/2"] = {
                "weightClass": os2.usWeightClass,
                "widthClass": os2.usWidthClass,
                "fsSelection": os2.fsSelection,
                "fsType": os2.fsType,
                "vendor": str(getattr(os2, "achVendID", "")).strip(),
                "panose": panose_info,
            }
        if "post" in font:
            post = font["post"]
            info["post"] = {"italicAngle": post.italicAngle, "isFixedPitch": post.isFixedPitch}
        cmap = font.getBestCmap() if hasattr(font, "getBestCmap") else {}
        info["字符映射"] = {
            "字符数量": len(cmap or {}),
            "示例码点": [f"U+{code:04X}" for code in sorted(cmap or {})[:20]],
        }
        return info
    finally:
        try:
            font.close()
        except Exception:  # noqa: BLE001
            pass


def export_font_info(files, out_dir: Path, target: str = "json") -> list[Path]:
    target = (target or "json").lower().lstrip(".")
    if target != "json":
        raise ConvertError("字体信息目前只支持导出 json")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        info = font_info(path)
        out = unique_out(out_dir, path.stem + "_信息", "json")
        write_text(out, json.dumps(info, ensure_ascii=False, indent=2))
        outs.append(out)
    return outs
