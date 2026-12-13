# -*- coding: utf-8 -*-
"""ui/theme.py — 界面统一的配色、字体与高分屏缩放工具。

所有模块只从这里取颜色和 px()，改主题只需要改这一个文件。
"""
from __future__ import annotations

UI_FONT = "Microsoft YaHei UI"

# ---------------------------------------------------------------------------
# 深色配色
# ---------------------------------------------------------------------------
BG = "#0B101A"           # 窗口背景
SURFACE = "#141A26"      # 卡片
SURFACE_ALT = "#1B2333"  # 输入框 / 次级按钮
SURFACE_HOVER = "#243047"
BORDER = "#28344A"
TEXT = "#F3F6FC"
TEXT_SOFT = "#C7D0E0"
MUTED = "#8491A8"
PRIMARY = "#6D8DFF"
PRIMARY_HOVER = "#82A0FF"
PRIMARY_DARK = "#304A9A"
SUCCESS = "#3DD9A4"
WARNING = "#FFB454"
ERROR = "#FF6B7A"
DROP_BG = "#1C2E4A"      # 拖放区
DROP_EDGE = "#3E639F"
DROP_TEXT_SOFT = "#D3DFF1"
LOG_BG = "#0D121B"       # 日志文本区

FONT = (UI_FONT, 11)
FONT_SMALL = (UI_FONT, 10)
FONT_TINY = (UI_FONT, 9)
FONT_SECTION = (UI_FONT, 12, "bold")
FONT_TITLE = (UI_FONT, 17, "bold")

# 源格式快捷 chip：(标签, 对应的源格式集合, 主题色)
CHIP_DEFS = (
    ("图片", ("图片",), "#5FB7DD"),
    ("Office", ("Word", "Excel", "PPT"), "#E18A72"),
    ("PDF", ("PDF",), "#55C8B5"),
    ("音视频", ("音视频",), "#B18CFF"),
    ("数据", ("数据",), "#55C7E8"),
    ("文本", ("文本",), "#A9B8CE"),
    ("字幕", ("字幕",), "#F0A65C"),
    ("压缩包", ("压缩包",), "#C9A227"),
    ("字体", ("字体",), "#7FD1A8"),
)

PICK_HINT = "请选择…"
FILTER_PLACEHOLDER = "搜索文件名…"

# ---------------------------------------------------------------------------
# 高分屏适配：字号以 pt 跟随系统缩放，固定像素尺寸统一用 px() 换算，
# 避免 125% / 150% 缩放下控件高度不够导致文字被裁切。
# ---------------------------------------------------------------------------
UI_SCALE = 1.0


def set_scale(scale: float) -> None:
    """App 初始化时按系统 DPI 设置一次缩放系数。"""
    global UI_SCALE
    UI_SCALE = min(1.6, max(1.0, float(scale)))


def px(value: float) -> int:
    return int(round(value * UI_SCALE))