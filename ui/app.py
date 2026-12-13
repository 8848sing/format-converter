# -*- coding: utf-8 -*-
"""ui/app.py — 主窗口。

窄版单屏布局，不用滚动、不用翻页：

* 左栏：① 拖放区 + ② 转换方向（分类 chip、源/目标格式、方式与说明）；
* 右栏：文件队列 + ③ 输出与转换（输出目录、质量/DPI、开始/取消、进度）；
* 底部：常驻运行日志，结果直接看得见，不需要展开或翻页。
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import ttkbootstrap as tb
from tkinterdnd2 import DND_FILES, TkinterDnD

from . import dialogs, theme
from .theme import (
    BG,
    BORDER,
    DROP_BG,
    DROP_EDGE,
    DROP_TEXT_SOFT,
    ERROR,
    FILTER_PLACEHOLDER,
    FONT,
    FONT_SECTION,
    FONT_SMALL,
    FONT_TINY,
    FONT_TITLE,
    LOG_BG,
    MUTED,
    PICK_HINT,
    PRIMARY,
    PRIMARY_DARK,
    PRIMARY_HOVER,
    SUCCESS,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    TEXT,
    TEXT_SOFT,
    UI_FONT,
    WARNING,
    px,
)
from .widgets import CategoryChip, IconCircle, PillButton, RoundedCard, Tooltip

from converters import (
    CATEGORY_EXTS,
    ConvertError,
    categories_src,
    convs_for,
    dsts_for,
    engine_info,
    pair_exists,
)
import settings_store
from version import version_text

EXT_KIND = {}
for _cat, _exts in CATEGORY_EXTS.items():
    for _ext in _exts:
        EXT_KIND[_ext] = _cat


def _short_size(n: int) -> str:
    units = ("B", "KB", "MB", "GB")
    value = float(n)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{n} B"


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        try:
            theme.set_scale(self.winfo_fpixels("1i") / 96.0)
        except Exception:
            theme.set_scale(1.0)
        try:
            self.tk.call('tk', 'scaling', max(1.0, self.winfo_fpixels('1i') / 72.0))
        except Exception:
            pass
        self._set_window_icon()
        self.title(version_text())
        self.geometry(f"{px(980)}x{px(720)}")
        self.minsize(px(860), px(600))
        self.configure(bg=BG)

        self.files: list[Path] = []
        self.out_dir: Path | None = None
        self.msg_q: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self._cancel = threading.Event()
        self._total = 0
        self._done = 0
        self._scan_q: queue.Queue = queue.Queue()
        self._scan_thread: threading.Thread | None = None
        self._scan_stop = threading.Event()
        self._auto_out = True
        self._chips: list[CategoryChip] = []
        self._chip_groups: list[list[str]] = []
        self._autoscroll = True
        self._log_ok = 0
        self._log_err = 0
        self._prefs = settings_store.ui_prefs()
        self._row_state: dict[str, str] = {}
        self._batch_files: list[Path] = []
        self._started_at = 0.0
        self._engine = engine_info()
        self._quality = int(self._prefs.get("quality", 92) or 92)
        self._dpi = int(self._prefs.get("dpi", 200) or 200)
        self._workers = int(self._prefs.get("workers", 0) or 0)
        self._failed_files: list[Path] = []
        self._filter_text = ""
        self._row_states: dict[int, tuple[str, str]] = {}
        self._filter_job = None

        self._setup_styles()
        self._build()
        self._init_direction()
        self._center()
        self._register_drop()
        self.bind("<Control-o>", lambda _e: self.add_files())
        self.bind("<Control-O>", lambda _e: self.add_files())
        self.bind("<Control-l>", lambda _e: self._clear_log())
        self.bind("<Control-L>", lambda _e: self._clear_log())
        self.bind("<Control-Return>", lambda _e: self.start_convert())
        self.bind("<Control-KP_Enter>", lambda _e: self.start_convert())
        self.after(50, self._poll_queue)
        self.after(100, self._poll_scan)
        self.after(200, self._restore_prefs)
        self.after(240, self._refresh_run_state)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _set_window_icon(self):
        """生成与界面一致的蓝色双向转换窗口图标。"""
        try:
            from PIL import Image, ImageDraw, ImageTk

            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle(
                (2, 2, 62, 62), radius=15, fill="#18233C",
                outline=PRIMARY, width=3,
            )
            draw.ellipse((16, 16, 48, 48), fill=PRIMARY)
            draw.line((23, 29, 41, 29), fill="#FFFFFF", width=4)
            draw.polygon([(39, 22), (49, 29), (39, 36)], fill="#FFFFFF")
            draw.line((41, 39, 23, 39), fill="#FFFFFF", width=4)
            draw.polygon([(25, 32), (15, 39), (25, 46)], fill="#FFFFFF")
            self._window_icon = ImageTk.PhotoImage(img)
            self.iconphoto(True, self._window_icon)
        except Exception:
            pass

    # ------------------------------------------------------------ 窗口尺寸
    def _work_area(self):
        """屏幕可用区域（物理像素）：已扣掉任务栏，窗口不会压到任务栏底下。"""
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                width = int(rect.right - rect.left)
                height = int(rect.bottom - rect.top)
                if width > 400 and height > 300:
                    return width, height
        except Exception:
            pass
        return self.winfo_screenwidth(), self.winfo_screenheight()

    def _frame_padding(self):
        """窗口外框比客户区多出来的部分（标题栏 + 边框），物理像素。"""
        try:
            import ctypes

            user32 = ctypes.windll.user32
            caption = int(user32.GetSystemMetrics(4))      # SM_CYCAPTION
            frame_x = int(user32.GetSystemMetrics(32))     # SM_CXSIZEFRAME
            frame_y = int(user32.GetSystemMetrics(33))     # SM_CYSIZEFRAME
            return max(16, frame_x * 2), max(16, caption + frame_y * 2)
        except Exception:
            return px(16), px(40)

    def _default_size(self):
        """按工作区算一个「能放下、又不压到任务栏」的窗口尺寸。

        新版刻意收窄：默认 980x720，一屏看完整个流程，不再铺满宽屏。
        """
        work_w, work_h = self._work_area()
        pad_w, pad_h = self._frame_padding()
        pad_w = max(pad_w, px(24))
        pad_h = max(pad_h, px(56))
        width = min(px(980), max(1, work_w - pad_w))
        height = min(px(720), max(1, work_h - pad_h))
        return (
            work_w,
            work_h,
            max(width, min(px(860), work_w)),
            max(height, min(px(600), work_h)),
            pad_w,
            pad_h,
        )

    def _center(self):
        self.update_idletasks()
        work_w, work_h, width, height, _pad_w, _pad_h = self._default_size()
        self.minsize(min(px(860), work_w), min(px(600), work_h))
        x = max(0, (work_w - width) // 2)
        y = max(0, (work_h - height) // 3)
        self.geometry(f'{width}x{height}+{x}+{y}')

    def _clamp_geometry(self, geo: str) -> str:
        """把上次保存的窗口位置/大小收回到当前屏幕工作区内。"""
        match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", str(geo).strip())
        if not match:
            return geo
        width, height = int(match.group(1)), int(match.group(2))
        x, y = int(match.group(3)), int(match.group(4))
        work_w, work_h, default_w, default_h, pad_w, pad_h = self._default_size()
        min_w, min_h = min(px(860), work_w), min(px(600), work_h)
        if width <= min_w and height <= min_h:
            width, height = default_w, default_h
            x = max(0, (work_w - width - pad_w) // 2)
            y = max(0, (work_h - height - pad_h) // 3)
        # 旧版本存过很宽的窗口尺寸，恢复时最多给到 1200 宽，新版保持窄界面。
        width = max(min(width, px(1200), work_w - pad_w), min_w)
        height = max(min(height, px(900), work_h - pad_h), min_h)
        x = min(max(0, x), max(0, work_w - width - pad_w))
        y = min(max(0, y), max(0, work_h - height - pad_h))
        return f"{width}x{height}+{x}+{y}"

    # ------------------------------------------------------------ 样式
    def _setup_styles(self):
        s = tb.Style(theme="darkly")
        self.style = s
        s.configure(".", font=FONT)
        s.configure("TCombobox", fieldbackground=SURFACE_ALT,
                    background=SURFACE_ALT, foreground=TEXT,
                    arrowcolor=TEXT_SOFT, bordercolor=BORDER,
                    lightcolor=SURFACE_ALT, darkcolor=SURFACE_ALT,
                    padding=7)
        s.map("TCombobox",
              fieldbackground=[("readonly", SURFACE_ALT)],
              background=[("readonly", SURFACE_ALT)],
              foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", SURFACE_ALT)],
              selectforeground=[("readonly", TEXT)],
              bordercolor=[("focus", PRIMARY)])
        s.configure("TEntry", fieldbackground=SURFACE_ALT,
                    background=SURFACE_ALT, foreground=TEXT,
                    bordercolor=BORDER, lightcolor=SURFACE_ALT,
                    darkcolor=SURFACE_ALT, insertcolor=TEXT, padding=8)
        s.map("TEntry", bordercolor=[("focus", PRIMARY)])
        s.configure("Modern.Treeview",
                    background=SURFACE,
                    fieldbackground=SURFACE,
                    foreground=TEXT_SOFT,
                    bordercolor=SURFACE,
                    lightcolor=SURFACE,
                    darkcolor=SURFACE,
                    rowheight=px(34),
                    borderwidth=0,
                    relief="flat")
        s.configure("Modern.Treeview.Heading",
                    background=SURFACE_ALT,
                    foreground=MUTED,
                    bordercolor=SURFACE_ALT,
                    lightcolor=SURFACE_ALT,
                    darkcolor=SURFACE_ALT,
                    relief="flat",
                    font=(UI_FONT, 9, "bold"),
                    padding=(px(8), px(8)))
        s.map("Modern.Treeview",
              background=[("selected", "#2C4270")],
              foreground=[("selected", "#FFFFFF")])
        s.map("Modern.Treeview.Heading", background=[("active", SURFACE_HOVER)])
        s.configure("Modern.Horizontal.TProgressbar",
                    troughcolor=SURFACE_ALT,
                    background=PRIMARY,
                    bordercolor=SURFACE_ALT,
                    lightcolor=PRIMARY,
                    darkcolor=PRIMARY,
                    thickness=px(9))
        s.configure("Vertical.TScrollbar",
                    background=SURFACE_ALT,
                    troughcolor=SURFACE,
                    bordercolor=SURFACE,
                    arrowcolor=MUTED,
                    lightcolor=SURFACE_ALT,
                    darkcolor=SURFACE_ALT)

    # ---------------------------------------------------------------- UI
    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()

        body = tk.Frame(self, bg=BG)
        body.grid(row=1, column=0, sticky="nsew", padx=px(18), pady=(0, px(10)))
        body.grid_columnconfigure(0, weight=0, minsize=px(340))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(12)))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=1)

        self._build_drop_zone(left)
        self._build_direction(left)
        self._build_queue(right)
        self._build_action(right)

        # 日志常驻在窗口底部，不需要展开、不需要翻页，结果直接看得见。
        log_holder = tk.Frame(self, bg=BG)
        log_holder.grid(row=2, column=0, sticky="ew", padx=px(18), pady=(0, px(14)))
        log_holder.grid_columnconfigure(0, weight=1)
        self._build_log(log_holder)

    def _build_header(self):
        header = tk.Frame(self, bg=BG, height=px(64))
        header.grid(row=0, column=0, sticky="ew", padx=px(22), pady=(px(10), px(8)))
        header.grid_columnconfigure(1, weight=1)
        header.grid_propagate(False)

        logo = IconCircle(
            header,
            size=40,
            fill=PRIMARY_DARK,
            text="⇄",
            fg="#FFFFFF",
            outer_bg=BG,
            font=(UI_FONT, 15, "bold"),
        )
        logo.grid(row=0, column=0, rowspan=2, padx=(0, 12))
        tk.Label(
            header,
            text="格式转换工具",
            font=FONT_TITLE,
            bg=BG,
            fg=TEXT,
        ).grid(row=0, column=1, sticky="sw")
        tk.Label(
            header,
            text="图片 · PDF · Office · 音视频 · 数据 · 字幕 · 压缩包 · 3D · 更多，拖入即转",
            font=FONT_SMALL,
            bg=BG,
            fg=MUTED,
        ).grid(row=1, column=1, sticky="nw", pady=(1, 0))

        self.header_status = tk.Label(
            header,
            text="● 就绪",
            font=(UI_FONT, 9, "bold"),
            bg=SURFACE_ALT,
            fg=SUCCESS,
            padx=12,
            pady=7,
        )
        self.header_status.grid(row=0, column=2, rowspan=2, padx=(10, 8))
        self.engine_btn = PillButton(
            header,
            text=self._engine_badge_text(),
            command=self._show_settings,
            width=108,
            height=32,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=self._engine_badge_color(),
            outer_bg=BG,
            font=(UI_FONT, 9, "bold"),
            radius=10,
        )
        self.engine_btn.grid(row=0, column=3, rowspan=2, padx=(0, 8))
        Tooltip(self.engine_btn, self._engine_tooltip(), wraplength=360)
        help_btn = PillButton(
            header,
            text="使用说明",
            command=self._show_help,
            width=88,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=BG,
            font=(UI_FONT, 9, "bold"),
        )
        help_btn.grid(row=0, column=4, rowspan=2)

    def _engine_badge_text(self) -> str:
        info = getattr(self, "_engine", {}) or {}
        if info.get("available"):
            return "⚡ C++ 核心"
        mode = info.get("mode", "auto")
        if mode == "cpp":
            # 用户明确选了 C++ 核心却找不到，才是真问题。
            return "⚠ 核心缺失"
        return "🐍 Python 引擎"

    def _engine_badge_color(self) -> str:
        info = getattr(self, "_engine", {}) or {}
        if info.get("available"):
            return PRIMARY
        return WARNING if info.get("mode") == "cpp" else TEXT_SOFT

    def _engine_tooltip(self) -> str:
        info = getattr(self, "_engine", {}) or {}
        if info.get("available"):
            lines = ["当前由 C++ 核心执行转换（速度更快、支持取消）。"]
            cli = info.get("cli", "")
            if cli:
                lines.append(f"核心路径：{cli}")
            core = info.get("core_version", "")
            if core:
                lines.append(f"核心版本：{core}")
            lines.append("点击打开设置：切换引擎、指定 LibreOffice / FFmpeg、调整默认参数。")
            return "\n".join(lines)
        lines = ["没有找到 bin/fccli.exe，将使用内置 Python 引擎（较慢，部分格式不支持）。"]
        lines.append("点击打开设置，可查看原因与手动指定核心位置。")
        return "\n".join(lines)

    # ------------------------------------------------------------ 左栏
    def _build_drop_zone(self, parent):
        card = RoundedCard(
            parent, fill=DROP_BG, outline=DROP_EDGE, radius=16, padding=12, height=88
        )
        card.grid(row=0, column=0, sticky="ew")
        self.drop_card = card
        box = card.inner
        row = tk.Frame(box, bg=DROP_BG)
        row.pack(fill="x")
        icon = IconCircle(
            row, size=36, fill="#315A91", text="↓", fg="#E6EFFF",
            outer_bg=DROP_BG, font=(UI_FONT, 15, "bold"),
        )
        icon.pack(side="left", padx=(2, 12))
        texts = tk.Frame(row, bg=DROP_BG)
        texts.pack(side="left", fill="x", expand=True)
        tk.Label(
            texts, text="第一步 · 把文件放进来", font=(UI_FONT, 13, "bold"),
            bg=DROP_BG, fg="#FFFFFF", anchor="w",
        ).pack(fill="x")
        tk.Label(
            texts, text="点击选择文件，或直接拖入文件 / 文件夹",
            font=FONT_TINY, bg=DROP_BG, fg=DROP_TEXT_SOFT, anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # 整个蓝色区域都可以点击选文件；拖放仍然有效。
        for widget in [card, box, row, icon, texts, *texts.winfo_children()]:
            widget.bind("<Button-1>", lambda _e: self.add_files())
            try:
                widget.configure(cursor="hand2")
            except Exception:
                pass

    def _build_direction(self, parent):
        card = RoundedCard(parent, fill=SURFACE, outline=BORDER, radius=16, padding=14)
        card.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        box = card.inner

        head = tk.Frame(box, bg=SURFACE)
        head.pack(fill="x")
        tk.Label(
            head, text="第二步 · 选择转成什么", font=FONT_SECTION, bg=SURFACE, fg=TEXT,
        ).pack(side="left")
        tk.Label(
            head, text="源格式 → 目标格式", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(side="right")

        # 分类 chip：点一下只切换源格式，不弹选文件窗口。
        chips = tk.Frame(box, bg=SURFACE)
        chips.pack(fill="x", pady=(10, 0))
        for col in range(3):
            chips.grid_columnconfigure(col, weight=1, uniform="chip")
        self._chips = []
        self._chip_groups = []
        for index, (label, groups, dot) in enumerate(theme.CHIP_DEFS):
            row_i, col_i = divmod(index, 3)
            chip = CategoryChip(
                chips, text=label, dot=dot,
                command=lambda g=groups: self._quick_pick(g),
            )
            chip.grid(row=row_i, column=col_i, sticky="ew", padx=3, pady=3)
            Tooltip(chip, f"把源格式切换为「{label}」，不会弹出选文件窗口")
            self._chips.append(chip)
            self._chip_groups.append(list(groups))

        controls = tk.Frame(box, bg=SURFACE)
        controls.pack(fill="x", pady=(8, 0))
        controls.grid_columnconfigure(0, weight=1)
        controls.grid_columnconfigure(2, weight=1)

        src_wrap = tk.Frame(controls, bg=SURFACE)
        src_wrap.grid(row=0, column=0, sticky="ew")
        tk.Label(
            src_wrap, text="源格式", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(anchor="w")
        self.cmb_src = tb.Combobox(src_wrap, state="readonly", font=FONT, width=11)
        self.cmb_src.pack(fill="x", pady=(3, 0))

        self.swap_btn = PillButton(
            controls,
            text="⇄",
            command=self.swap_direction,
            width=40,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=PRIMARY,
            outer_bg=SURFACE,
            font=(UI_FONT, 14, "bold"),
            radius=9,
        )
        self.swap_btn.grid(row=0, column=1, padx=8, sticky="s", pady=(18, 0))
        Tooltip(self.swap_btn, "一键互换源格式与目标格式")

        dst_wrap = tk.Frame(controls, bg=SURFACE)
        dst_wrap.grid(row=0, column=2, sticky="ew")
        tk.Label(
            dst_wrap, text="目标格式", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(anchor="w")
        self.cmb_dst = tb.Combobox(dst_wrap, state="readonly", font=FONT, width=11)
        self.cmb_dst.pack(fill="x", pady=(3, 0))

        # 方式 / 参数 / 说明：两个格式都选好后才展开。
        self.detail = tk.Frame(box, bg=SURFACE)

        self.options_row = tk.Frame(self.detail, bg=SURFACE)
        self.options_row.pack(fill="x", pady=(8, 0))
        self.options_row.grid_columnconfigure(0, weight=1)
        self.options_row.grid_columnconfigure(1, weight=0)

        self.frm_mode = tk.Frame(self.options_row, bg=SURFACE)
        tk.Label(
            self.frm_mode, text="方式", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(side="left", padx=(0, 6))
        self.cmb_mode = tb.Combobox(
            self.frm_mode, state="readonly", font=FONT, width=10
        )
        self.cmb_mode.pack(side="left", fill="x", expand=True)

        self.frm_opt = tk.Frame(self.options_row, bg=SURFACE)
        self.lbl_opt = tk.Label(
            self.frm_opt, text="", font=FONT_TINY, bg=SURFACE, fg=MUTED
        )
        self.lbl_opt.pack(side="left", padx=(0, 6))
        self.cmb_opt = tb.Combobox(
            self.frm_opt, state="readonly", font=FONT, width=8
        )
        self.cmb_opt.pack(side="left")
        self.frm_opt.grid(row=0, column=1, sticky="e", padx=(10, 0))
        self.frm_opt.grid_remove()

        self.desc_box = tk.Frame(self.detail, bg=SURFACE_ALT)
        self.desc_box.pack(fill="x", pady=(6, 0))
        self.lbl_desc = tk.Label(
            self.desc_box,
            text="",
            font=FONT_TINY,
            bg=SURFACE_ALT,
            fg=TEXT_SOFT,
            justify="left",
            anchor="w",
            padx=10,
            pady=6,
            wraplength=330,
        )
        self.lbl_desc.pack(fill="x")

        self.cmb_src.bind("<<ComboboxSelected>>", self._on_src_change)
        self.cmb_dst.bind("<<ComboboxSelected>>", self._on_dst_change)
        self.cmb_mode.bind("<<ComboboxSelected>>", self._on_mode_change)

        self.direction_hint = tk.Label(
            box,
            text="请先选择源格式和目标格式；选好后这里才会出现可用的转换方式。",
            font=FONT_TINY,
            bg=SURFACE_ALT,
            fg=MUTED,
            anchor="w",
            justify="left",
            padx=10,
            pady=8,
            wraplength=330,
        )
        self.direction_hint.pack(fill="x", pady=(8, 0))

        # 卡片底部留两行常驻提示，填住左栏空白，也告诉新人还有什么快捷键。
        tips = tk.Frame(box, bg=SURFACE)
        tips.pack(side="bottom", fill="x", pady=(12, 0))
        tk.Frame(tips, bg=BORDER, height=1).pack(fill="x", pady=(0, 8))
        tk.Label(
            tips, text="Ctrl+O 添加文件 · Ctrl+Enter 开始转换 · 双击队列行可打开所在文件夹",
            font=FONT_TINY, bg=SURFACE, fg=MUTED, anchor="w",
        ).pack(fill="x")

        box.bind(
            "<Configure>",
            lambda e: (
                self.lbl_desc.configure(wraplength=max(240, e.width - 46)),
                self.direction_hint.configure(wraplength=max(240, e.width - 46)),
            ),
        )

    # ------------------------------------------------------------ 右栏
    def _build_queue(self, parent):
        card = RoundedCard(
            parent, fill=SURFACE, outline=BORDER, radius=16, padding=12, height=160
        )
        card.grid(row=0, column=0, sticky="nsew")
        box = card.inner
        box.grid_rowconfigure(2, weight=1)
        box.grid_columnconfigure(0, weight=1)

        head = tk.Frame(box, bg=SURFACE)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(
            head, text="文件队列", font=FONT_SECTION, bg=SURFACE, fg=TEXT,
        ).pack(side="left")
        self.lbl_file_count = tk.Label(
            head,
            text="0 个文件",
            font=(UI_FONT, 9, "bold"),
            bg=SURFACE_ALT,
            fg=PRIMARY,
            padx=10,
            pady=4,
        )
        self.lbl_file_count.pack(side="left", padx=(9, 0))
        # 队列一大就难找文件，这里给一个即时筛选框（只影响显示，不影响转换范围）。
        self.search_entry = tb.Entry(head, font=FONT_TINY, width=14, foreground=MUTED)
        self.search_entry.insert(0, FILTER_PLACEHOLDER)
        self.search_entry.pack(side="right", padx=(6, 0))
        self.search_entry.bind("<KeyRelease>", lambda _e: self._schedule_filter())
        self.search_entry.bind("<FocusIn>", self._on_filter_focus_in)
        self.search_entry.bind("<FocusOut>", self._on_filter_focus_out)

        toolbar = tk.Frame(box, bg=SURFACE)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(10, 9))
        self.add_file_btn = PillButton(
            toolbar,
            text="＋ 添加文件",
            command=self.add_files,
            width=104,
            height=34,
            fill=PRIMARY,
            hover=PRIMARY_HOVER,
            fg="#FFFFFF",
            outer_bg=SURFACE,
        )
        self.add_file_btn.pack(side="left", padx=(0, 7))
        Tooltip(self.add_file_btn, "一次可以选择多个文件（Ctrl+O 也可以）")
        self.add_folder_btn = PillButton(
            toolbar,
            text="＋ 添加文件夹",
            command=self.add_folder,
            width=112,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=SURFACE,
        )
        self.add_folder_btn.pack(side="left", padx=(0, 7))
        Tooltip(self.add_folder_btn, "递归扫描文件夹内所有支持的格式，每 200 个一批加入队列")
        self.btn_scan_stop = PillButton(
            toolbar,
            text="停止扫描",
            command=lambda: self._scan_stop.set(),
            width=86,
            height=34,
            fill=WARNING,
            hover="#FFC87A",
            fg="#1A1208",
            outer_bg=SURFACE,
        )
        self.remove_btn = PillButton(
            toolbar,
            text="移除选中",
            command=self.remove_selected,
            width=86,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=SURFACE,
        )
        self.remove_btn.pack(side="left", padx=(0, 7))
        self.clear_btn = PillButton(
            toolbar,
            text="清空",
            command=self.clear_files,
            width=62,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=MUTED,
            outer_bg=SURFACE,
        )
        self.clear_btn.pack(side="left")

        tree_wrap = tk.Frame(box, bg=SURFACE)
        tree_wrap.grid(row=2, column=0, sticky="nsew")
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tree_wrap,
            columns=("name", "state", "kind", "size"),
            show="headings",
            selectmode="extended",
            style="Modern.Treeview",
        )
        self.tree.heading("name", text="文件名")
        self.tree.heading("state", text="状态")
        self.tree.heading("kind", text="类型")
        self.tree.heading("size", text="大小")
        self.tree.column("name", width=px(220), minwidth=px(120), stretch=True)
        self.tree.column("state", width=px(96), minwidth=px(72), stretch=False)
        self.tree.column("kind", width=px(110), minwidth=px(72), stretch=False)
        self.tree.column("size", width=px(72), minwidth=px(56), stretch=False)
        self.tree.tag_configure("ok", foreground=SUCCESS)
        self.tree.tag_configure("err", foreground=ERROR)
        self.tree.tag_configure("running", foreground=WARNING)
        self.tree.tag_configure("skip", foreground=MUTED)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", self._open_selected_location)
        sb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)

        self.empty_hint = tk.Label(
            tree_wrap,
            text="还没有添加文件\n拖进来，或者点击「添加文件」",
            font=FONT_SMALL,
            bg=SURFACE,
            fg=MUTED,
            justify="center",
        )
        self.empty_hint.place(relx=0.5, rely=0.52, anchor="center")
        self._update_empty_state()

    def _build_action(self, parent):
        """输出位置 + 质量/DPI + 开始/取消 + 进度，合成一张「输出与转换」卡片。"""
        card = RoundedCard(
            parent, fill=SURFACE, outline=BORDER, radius=16, padding=14, height=205
        )
        card.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        box = card.inner

        head = tk.Frame(box, bg=SURFACE)
        head.pack(fill="x")
        tk.Label(
            head, text="第三步 · 开始转换", font=FONT_SECTION, bg=SURFACE, fg=TEXT,
        ).pack(side="left")
        out_row = tk.Frame(box, bg=SURFACE)
        out_row.pack(fill="x", pady=(6, 0))
        tk.Label(
            out_row, text="输出到", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(side="left", padx=(0, 8))
        self.ent_out = tb.Entry(out_row, font=FONT)
        self.ent_out.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.ent_out.bind("<KeyRelease>", self._mark_output_manual)
        Tooltip(self.ent_out, "默认放在首个文件旁的「格式转换输出」；同名自动编号，不覆盖原文件")
        self.out_btn = PillButton(
            out_row,
            text="浏览",
            command=self.pick_out_dir,
            width=64,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=SURFACE,
            font=(UI_FONT, 9, "bold"),
        )
        self.out_btn.pack(side="right")
        Tooltip(self.out_btn, "选择一个文件夹作为输出目录；修改后本批次将改用新目录")
        self.open_out_btn = PillButton(
            out_row,
            text="打开目录",
            command=self.open_out_dir,
            width=84,
            height=34,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=SURFACE,
            font=(UI_FONT, 9, "bold"),
        )
        self.open_out_btn.pack(side="right", padx=(0, 7))
        Tooltip(self.open_out_btn, "在资源管理器中打开当前输出文件夹；不存在时会自动创建")

        # 输出质量 / 渲染 DPI：只在对应转换方式下出现。
        self.frm_tuning = tk.Frame(box, bg=SURFACE)
        self.frm_tuning.pack(fill="x", pady=(8, 0))

        self.row_quality = tk.Frame(self.frm_tuning, bg=SURFACE)
        tk.Label(
            self.row_quality, text="输出质量", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(side="left", padx=(0, 8))
        self.scale_quality = tk.Scale(
            self.row_quality,
            from_=10,
            to=100,
            orient="horizontal",
            bg=SURFACE,
            fg=TEXT_SOFT,
            troughcolor=SURFACE_ALT,
            activebackground=PRIMARY,
            highlightthickness=0,
            bd=0,
            width=px(12),
            sliderrelief="flat",
            sliderlength=px(14),
            showvalue=False,
            length=px(180),
            command=self._on_quality_change,
        )
        self.scale_quality.set(self._quality)
        self.scale_quality.pack(side="left", padx=(0, 6))
        self.lbl_quality = tk.Label(
            self.row_quality, text=f"{self._quality}",
            font=(UI_FONT, 9, "bold"), bg=SURFACE, fg=PRIMARY_HOVER, width=4,
        )
        self.lbl_quality.pack(side="left")
        Tooltip(
            self.scale_quality,
            "仅影响 JPG / WebP 等有损格式：数值越高越清晰、体积越大。\n默认 92，通常 80~95 足够。",
            wraplength=320,
        )

        self.row_dpi = tk.Frame(self.frm_tuning, bg=SURFACE)
        tk.Label(
            self.row_dpi, text="渲染 DPI", font=FONT_TINY, bg=SURFACE, fg=MUTED,
        ).pack(side="left", padx=(0, 8))
        self.cmb_dpi = tb.Combobox(
            self.row_dpi, state="readonly", font=FONT_SMALL, width=6,
            values=["100", "150", "200", "300", "450"],
        )
        self.cmb_dpi.set(str(self._dpi))
        self.cmb_dpi.pack(side="left", padx=(0, 10))
        self.cmb_dpi.bind("<<ComboboxSelected>>", self._on_dpi_change)
        tk.Label(
            self.row_dpi, text="屏幕看 200，打印用 300", font=FONT_TINY,
            bg=SURFACE, fg=MUTED,
        ).pack(side="left")
        Tooltip(
            self.cmb_dpi,
            "PDF / Office 转图片时的渲染精度。\n200 适合屏幕查看，300 适合打印。",
            wraplength=320,
        )
        self.row_quality.pack_forget()
        self.row_dpi.pack_forget()

        toolbar = tk.Frame(box, bg=SURFACE)
        toolbar.pack(fill="x", pady=(10, 0))
        self.btn_run = PillButton(
            toolbar,
            text="▶  开始转换",
            command=self.start_convert,
            width=150,
            height=44,
            fill=PRIMARY,
            hover=PRIMARY_HOVER,
            fg="#FFFFFF",
            outer_bg=SURFACE,
            font=(UI_FONT, 11, "bold"),
            radius=13,
        )
        self.btn_run.pack(side="left", padx=(0, 10))
        Tooltip(self.btn_run, "按当前的方向和输出位置开始转换；转换中不能重复点击")
        self.btn_cancel = PillButton(
            toolbar,
            text="取消",
            command=self.cancel_convert,
            width=76,
            height=44,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            disabled_fill="#1A2130",
            disabled_fg="#4E5A70",
            outer_bg=SURFACE,
            font=(UI_FONT, 10, "bold"),
            radius=13,
        )
        self.btn_cancel.pack(side="left")
        self.btn_cancel.set_enabled(False)
        Tooltip(self.btn_cancel, "停止后续文件；正在转换的那一个会先完成")
        progress_wrap = tk.Frame(toolbar, bg=SURFACE)
        progress_wrap.pack(side="left", fill="x", expand=True, padx=(14, 0))
        self.pbar = ttk.Progressbar(
            progress_wrap,
            mode="determinate",
            style="Modern.Horizontal.TProgressbar",
        )
        self.pbar.pack(fill="x")
        self.lbl_progress_text = tk.Label(
            progress_wrap,
            text="0 / 0",
            font=(UI_FONT, 9, "bold"),
            bg=SURFACE,
            fg=TEXT_SOFT,
        )
        self.lbl_progress_text.pack(anchor="e", pady=(4, 0))

        status_row = tk.Frame(box, bg=SURFACE)
        status_row.pack(fill="x", pady=(8, 0))
        self.lbl_status = tk.Label(
            status_row,
            text="等待添加文件",
            font=FONT_TINY,
            bg=SURFACE,
            fg=MUTED,
            anchor="w",
        )
        self.lbl_status.pack(side="left")
        self.lbl_hint = tk.Label(
            status_row,
            text="确认方向与输出位置后，点左侧按钮开始",
            font=FONT_TINY,
            bg=SURFACE,
            fg=MUTED,
            anchor="e",
        )
        self.lbl_hint.pack(side="right")

    # ------------------------------------------------------------ 日志
    def _build_log(self, parent):
        card = RoundedCard(
            parent, fill=SURFACE, outline=BORDER, radius=16, padding=10, height=160
        )
        card.grid(row=0, column=0, sticky="nsew")
        box = card.inner
        box.grid_rowconfigure(1, weight=1)
        box.grid_columnconfigure(0, weight=1)

        head = tk.Frame(box, bg=SURFACE)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(
            head, text="转换日志", font=FONT_SECTION, bg=SURFACE, fg=TEXT,
        ).pack(side="left")

        self.lbl_log_ok = tk.Label(
            head, text="成功 0", font=FONT_TINY, bg=SURFACE_ALT, fg=SUCCESS,
            padx=8, pady=3,
        )
        self.lbl_log_ok.pack(side="left", padx=(10, 0))
        self.lbl_log_err = tk.Label(
            head, text="失败 0", font=FONT_TINY, bg=SURFACE_ALT, fg=MUTED,
            padx=8, pady=3,
        )
        self.lbl_log_err.pack(side="left", padx=(6, 0))
        self.lbl_log_hint = tk.Label(
            head, text="一直显示在这里，结果直接看得见", font=FONT_TINY,
            bg=SURFACE, fg=MUTED, anchor="w",
        )
        self.lbl_log_hint.pack(side="left", padx=(12, 0))

        self.copy_log_btn = PillButton(
            head,
            text="复制全部",
            command=self._copy_log,
            width=82,
            height=28,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=TEXT_SOFT,
            outer_bg=SURFACE,
            font=FONT_TINY,
            radius=9,
        )
        self.copy_log_btn.pack(side="right", padx=(0, 6))
        self.clear_log_btn = PillButton(
            head,
            text="清空日志",
            command=self._clear_log,
            width=82,
            height=28,
            fill=SURFACE_ALT,
            hover=SURFACE_HOVER,
            fg=MUTED,
            outer_bg=SURFACE,
            font=FONT_TINY,
            radius=9,
        )
        self.clear_log_btn.pack(side="right", padx=(0, 6))

        log_wrap = tk.Frame(box, bg=SURFACE)
        log_wrap.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        log_wrap.grid_rowconfigure(0, weight=1)
        log_wrap.grid_columnconfigure(0, weight=1)

        self.txt_log = tk.Text(
            log_wrap,
            height=5,
            state="disabled",
            wrap="word",
            relief="flat",
            font=(UI_FONT, 10),
            bg=LOG_BG,
            fg=TEXT_SOFT,
            insertbackground=TEXT,
            padx=12,
            pady=9,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=PRIMARY,
            borderwidth=0,
            spacing1=1,
            spacing3=2,
        )
        self.txt_log.grid(row=0, column=0, sticky="nsew")
        log_sb = ttk.Scrollbar(log_wrap, orient="vertical",
                               command=self.txt_log.yview)
        log_sb.grid(row=0, column=1, sticky="ns")
        self.txt_log.configure(yscrollcommand=log_sb.set)
        self.txt_log.tag_configure("ok", foreground=SUCCESS)
        self.txt_log.tag_configure("err", foreground=ERROR)
        self.txt_log.tag_configure("warn", foreground=WARNING)
        self.txt_log.tag_configure("info", foreground=TEXT_SOFT)
        self.txt_log.tag_configure("muted", foreground=MUTED)
        self.txt_log.tag_configure("time", foreground="#5C6B84", font=(UI_FONT, 9))

        self.log_empty = tk.Label(
            log_wrap,
            text="暂无日志\n转换开始后，这里的每一行都会说明做了什么、成功还是失败",
            font=FONT_SMALL,
            bg=LOG_BG,
            fg=MUTED,
            justify="center",
        )
        self.log_empty.place(relx=0.5, rely=0.5, anchor="center")

    # ------------------------------------------------------ 拖放与快捷选择
    def _register_drop(self):
        widgets = [self, self.drop_card, self.drop_card.inner]
        try:
            for widget in widgets:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
        except tk.TclError:
            pass

    def _on_drop(self, event):
        raw = event.data or ""
        try:
            parts = self.tk.splitlist(raw)
        except tk.TclError:
            parts = [raw]
        files: list[Path] = []
        dirs: list[Path] = []
        for part in parts:
            p = Path(str(part).strip("{}"))
            if p.is_dir():
                dirs.append(p)
            elif p.is_file():
                files.append(p)
        if files:
            self._add_paths(files)
        if dirs:
            self._start_scan(dirs)
        return "break"

    def _quick_pick(self, categories: list[str]):
        """分类 chip 只切换源格式，不再弹出文件选择框。"""
        if self._src() in categories:
            return
        primary = categories[0]
        if primary not in self.cmb_src["values"]:
            return
        self.cmb_src.set(primary)
        self._on_src_change()
        self._log(f"源格式已切换为「{primary}」，请选择目标格式", "muted")

    # ------------------------------------------------------ 转换方向联动
    def _init_direction(self):
        self.cmb_src["values"] = categories_src()
        self.cmb_src.set(PICK_HINT)
        self.cmb_dst["values"] = ()
        self.cmb_dst.set(PICK_HINT)
        self.cmb_dst.configure(state="disabled")
        self._rebuild_modes()

    def _src(self) -> str:
        value = self.cmb_src.get()
        return "" if value == PICK_HINT else value

    def _dst(self) -> str:
        value = self.cmb_dst.get()
        return "" if value == PICK_HINT else value

    def _on_src_change(self, _event=None):
        src = self._src()
        if not src:
            self.cmb_dst["values"] = ()
            self.cmb_dst.set(PICK_HINT)
            self.cmb_dst.configure(state="disabled")
            self._rebuild_modes()
            self._sync_chips()
            return
        self.cmb_dst["values"] = dsts_for(src)
        self.cmb_dst.configure(state="readonly")
        if self.cmb_dst.get() not in self.cmb_dst["values"]:
            self.cmb_dst.set(PICK_HINT)
        self._rebuild_modes()
        self._sync_chips()

    def _on_dst_change(self, _event=None):
        self._rebuild_modes()

    def _show_direction_detail(self, show: bool):
        """两个格式都选好后，才展开方式/参数/说明区域。"""
        if show:
            self.direction_hint.pack_forget()
            self.detail.pack(fill="x")
        else:
            self.detail.pack_forget()
            self.direction_hint.pack(fill="x", pady=(8, 0))

    def _rebuild_modes(self):
        src, dst = self._src(), self._dst()
        if not src or not dst:
            self.frm_mode.grid_remove()
            self.direction_hint.config(
                text="请先在上方选择源格式和目标格式；选好后这里才会出现可用的转换方式。"
            )
            self._show_direction_detail(False)
            return
        convs = convs_for(src, dst)
        if not convs:
            self.frm_mode.grid_remove()
            self.direction_hint.config(
                text=f"暂无「{src} → {dst}」的转换实现，可以换一个目标格式，或点中间 ⇄ 试试反方向。"
            )
            self._show_direction_detail(False)
            return
        self._show_direction_detail(True)
        if len(convs) > 1:
            self.cmb_mode["values"] = [c.label for c in convs]
            self.cmb_mode.current(0)
            self.frm_mode.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        else:
            self.frm_mode.grid_remove()
        self._on_mode_change()

    def _on_mode_change(self, _event=None):
        conv = self._current_conv()
        if conv is None:
            return
        self.lbl_desc.config(text=conv.description or "")
        if conv.accepts:
            self.lbl_opt.config(text=conv.accepts_label)
            self.cmb_opt["values"] = list(conv.accepts)
            self.cmb_opt.current(0)
            self.frm_opt.grid(row=0, column=1, sticky="e", padx=(10, 0))
        else:
            self.frm_opt.grid_remove()
        self._sync_tuning(conv)

    # 支持输出质量与渲染 DPI 的转换方式
    QUALITY_OPS = {"image_convert"}
    DPI_OPS = {"pdf_to_image", "word_to_image", "excel_to_image", "ppt_to_image"}

    def _sync_tuning(self, conv):
        op = getattr(conv, "op", "")
        show_quality = op in self.QUALITY_OPS
        show_dpi = op in self.DPI_OPS
        if show_quality:
            self.row_quality.pack(fill="x")
        else:
            self.row_quality.pack_forget()
        if show_dpi:
            self.row_dpi.pack(fill="x")
        else:
            self.row_dpi.pack_forget()

    def _on_quality_change(self, value):
        try:
            self._quality = max(10, min(100, int(float(value))))
        except (TypeError, ValueError):
            return
        self.lbl_quality.config(text=str(self._quality))

    def _on_dpi_change(self, _event=None):
        try:
            self._dpi = int(self.cmb_dpi.get())
        except (TypeError, ValueError):
            self._dpi = 200
        settings_store.update_ui(dpi=self._dpi)

    def _current_options(self, conv) -> dict:
        """把界面上的质量 / DPI / 并发转成 C++ 核心认识的 options。"""
        op = getattr(conv, "op", "")
        options: dict = {}
        if op in self.QUALITY_OPS:
            options["quality"] = self._quality
        if op in self.DPI_OPS:
            options["dpi"] = self._dpi
        if self._workers:
            options["workers"] = self._workers
        return options

    def _current_conv(self):
        src, dst = self._src(), self._dst()
        convs = convs_for(src, dst)
        if not convs:
            return None
        if len(convs) == 1:
            return convs[0]
        i = self.cmb_mode.current()
        if i < 0:
            i = 0
        return convs[i]

    def swap_direction(self):
        src, dst = self._src(), self._dst()
        if not src or not dst:
            messagebox.showinfo("提示", "请先选择源格式和目标格式，再使用互换。")
            return
        if not pair_exists(dst, src):
            messagebox.showinfo(
                "不支持的反方向",
                f"暂无「{dst} → {src}」的转换实现，可先从下拉框选择其他目标格式。",
            )
            return
        self.cmb_src.set(dst)
        self.cmb_dst.set(src)
        self._rebuild_modes()
        self._sync_chips()

    def _auto_detect_src(self):
        exts = {f.suffix.lower() for f in self.files}
        if not exts:
            return
        cats = [
            cat for cat, cat_exts in CATEGORY_EXTS.items()
            if exts <= set(cat_exts)
        ]
        if len(cats) == 1 and not self._src():
            if cats[0] in self.cmb_src["values"]:
                self.cmb_src.set(cats[0])
                self._on_src_change()
                self._log(f"已根据文件自动选择源格式：{cats[0]}，请选择目标格式", "info")

    # ------------------------------------------------------------- 输入操作
    def add_files(self):
        picked = filedialog.askopenfilenames(
            title="选择输入文件",
            filetypes=[("所有文件", "*.*")],
        )
        if picked:
            self._add_paths([Path(p) for p in picked])

    def _add_paths(self, paths):
        existing = set(self.files)
        added_paths: list[Path] = []
        for path in paths:
            if path.is_file() and path not in existing:
                existing.add(path)
                added_paths.append(path)
        if not added_paths:
            return
        # 只追加新增行，避免大批量拖入时反复重建整个列表。
        start = len(self.files)
        self.files.extend(added_paths)
        if self._filter_text:
            # 正在筛选时新增文件也要走一次过滤，避免出现不符合条件的行。
            self._apply_filter()
        else:
            for i, path in enumerate(added_paths, start=start):
                self._insert_tree_row(i, path)
        self._update_file_count()
        self._auto_detect_src()
        self._set_default_output()
        self._log(f"已添加 {len(added_paths)} 个文件", "info")

    def add_folder(self):
        if self._scan_thread and self._scan_thread.is_alive():
            return
        d = filedialog.askdirectory(title="选择输入文件夹")
        if d:
            self._start_scan([Path(d)])

    def _start_scan(self, roots: list[Path]):
        if self._scan_thread and self._scan_thread.is_alive():
            return
        all_exts = set()
        for exts in CATEGORY_EXTS.values():
            all_exts.update(exts)
        self._scan_stop.clear()
        self.btn_scan_stop.pack(side="left", padx=(0, 7))
        self.lbl_file_count.config(text="扫描中…")
        self._scan_thread = threading.Thread(
            target=self._scan_folder,
            args=(roots, all_exts),
            daemon=True,
        )
        self._scan_thread.start()

    def _scan_folder(self, roots: list[Path], exts: set):
        added = scanned = 0
        batch: list[Path] = []
        try:
            for root in roots:
                if self._scan_stop.is_set():
                    break
                for f in root.rglob("*"):
                    if self._scan_stop.is_set():
                        break
                    scanned += 1
                    if f.is_file() and f.suffix.lower() in exts:
                        batch.append(f)
                        added += 1
                    if len(batch) >= 200:
                        self._scan_q.put(("batch", batch))
                        batch = []
                    if scanned % 2000 == 0:
                        self._scan_q.put(("progress", scanned))
                    if scanned > 50000:
                        self._scan_q.put(("log", "扫描文件数超过 50000，已停止。请缩小文件夹范围。"))
                        break
                if scanned > 50000:
                    break
        except OSError as e:
            self._scan_q.put(("log", f"扫描文件夹出错（已加入 {added} 个）：{e}"))
        if batch:
            self._scan_q.put(("batch", batch))
        self._scan_q.put(("scan_done", added))

    def _poll_scan(self):
        batches: list[Path] = []
        progress = 0
        done = None
        logs: list[str] = []
        try:
            while True:
                kind, payload = self._scan_q.get_nowait()
                if kind == "batch":
                    batches.extend(payload)
                elif kind == "progress":
                    progress = payload
                elif kind == "log":
                    logs.append(payload)
                elif kind == "scan_done":
                    done = payload
        except queue.Empty:
            pass
        for msg in logs:
            self._log(msg, "err")
        if batches:
            new = [f for f in batches if f not in self.files]
            start = len(self.files)
            self.files.extend(new)
            for i, path in enumerate(new, start=start):
                self._insert_tree_row(i, path)
            self._update_file_count()
            if new:
                self._auto_detect_src()
                self._set_default_output()
        if progress:
            self.lbl_file_count.config(text=f"扫描中 {progress} · 匹配 {len(self.files)}")
        if done is not None:
            self.btn_scan_stop.pack_forget()
            self._update_file_count()
            self._log(f"文件夹扫描完成：当前队列共 {len(self.files)} 个文件", "info")
        busy = bool(self._scan_thread and self._scan_thread.is_alive())
        self.after(120 if busy else 400, self._poll_scan)

    def clear_files(self):
        self.files.clear()
        self._row_states.clear()
        self._filter_text = ""
        self._reset_filter_entry()
        self._refresh_list()
        self._log("已清空文件队列", "muted")

    def remove_selected(self):
        selected = {int(iid) for iid in self.tree.selection()}
        if not selected:
            return
        self.files = [f for i, f in enumerate(self.files) if i not in selected]
        self._refresh_list()
        self._log(f"已移除 {len(selected)} 个文件", "info")

    def _insert_tree_row(self, index: int, path: Path):
        ext = path.suffix.lower()
        kind = EXT_KIND.get(ext, "其他")
        type_text = f"{kind} · {ext.lstrip('.').upper()}" if ext else kind
        try:
            size = _short_size(path.stat().st_size)
        except OSError:
            size = "—"
        state, tag = self._row_states.get(index, ("等待中", ""))
        self.tree.insert(
            "",
            "end",
            iid=str(index),
            values=(path.name, state, type_text, size),
            tags=(tag,) if tag else ("",),
        )

    def _set_row_state(self, index: int, text: str, tag: str = ""):
        """更新队列中某一行的状态文字与颜色。"""
        iid = str(index)
        if not self.tree.exists(iid):
            return
        values = list(self.tree.item(iid, "values"))
        if len(values) < 4:
            return
        values[1] = text
        self.tree.item(iid, values=values, tags=(tag,) if tag else ())
        self._row_states[index] = (text, tag)

    def _on_filter_focus_in(self, _event=None):
        try:
            if self.search_entry.get() == FILTER_PLACEHOLDER:
                self.search_entry.delete(0, "end")
            self.search_entry.configure(foreground=TEXT)
        except Exception:
            pass

    def _on_filter_focus_out(self, _event=None):
        try:
            if not self.search_entry.get().strip():
                self.search_entry.delete(0, "end")
                self.search_entry.insert(0, FILTER_PLACEHOLDER)
                self.search_entry.configure(foreground=MUTED)
        except Exception:
            pass

    def _reset_filter_entry(self):
        try:
            self.search_entry.delete(0, "end")
            if self.focus_get() is not self.search_entry:
                self.search_entry.insert(0, FILTER_PLACEHOLDER)
                self.search_entry.configure(foreground=MUTED)
            else:
                self.search_entry.configure(foreground=TEXT)
        except Exception:
            pass

    def _schedule_filter(self):
        """输入筛选词时防抖，避免每敲一个字符就重建整张表。"""
        if self._filter_job:
            try:
                self.after_cancel(self._filter_job)
            except Exception:
                pass
        self._filter_job = self.after(220, self._apply_filter)

    def _apply_filter(self):
        self._filter_job = None
        try:
            keyword = self.search_entry.get().strip().lower()
        except Exception:
            keyword = ""
        if keyword == FILTER_PLACEHOLDER.lower():
            keyword = ""
        self._filter_text = keyword
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for index, path in enumerate(self.files):
            if keyword and keyword not in path.name.lower():
                continue
            self._insert_tree_row(index, path)
            shown += 1
        if keyword:
            self.lbl_file_count.config(text=f"{shown} / {len(self.files)} 个文件")
        else:
            self.lbl_file_count.config(text=f"{len(self.files)} 个文件")

    def _refresh_list(self):
        self.tree.delete(*self.tree.get_children())
        self._row_states.clear()
        for i, path in enumerate(self.files):
            self._insert_tree_row(i, path)
        self._update_file_count()
        self._auto_detect_src()
        self._set_default_output()

    def _update_file_count(self):
        count = len(self.files)
        if self._filter_text:
            shown = len(self.tree.get_children())
            self.lbl_file_count.config(text=f"{shown} / {count} 个文件")
        else:
            self.lbl_file_count.config(text=f"{count} 个文件")
        self._update_empty_state()
        self._refresh_run_state()

    def _refresh_run_state(self):
        """队列为空时把「开始转换」按下去变灰，别让人点了才发现没文件。"""
        button = getattr(self, "btn_run", None)
        if button is None:
            return
        if self.worker and self.worker.is_alive():
            button.set_enabled(False)
            return
        button.set_enabled(bool(self.files))

    def _update_empty_state(self):
        if self.files:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.52, anchor="center")
            self.empty_hint.lift()

    def _set_default_output(self):
        if not self._auto_out or not self.files:
            return
        current = self.ent_out.get().strip()
        if current:
            return
        try:
            out = self.files[0].parent / "格式转换输出"
        except Exception:
            return
        self.ent_out.delete(0, "end")
        self.ent_out.insert(0, str(out))

    def _mark_output_manual(self, _event=None):
        self._auto_out = False

    def open_out_dir(self):
        text = self.ent_out.get().strip()
        if not text:
            messagebox.showinfo("提示", "请先选择输出文件夹")
            return
        folder = Path(text)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as e:
            messagebox.showerror("无法打开输出目录", str(e))

    def _open_selected_location(self, _event=None):
        selected = self.tree.selection()
        if not selected:
            return
        try:
            index = int(selected[0])
        except ValueError:
            return
        if 0 <= index < len(self.files):
            try:
                os.startfile(str(self.files[index].parent))
            except OSError:
                pass

    def pick_out_dir(self):
        d = filedialog.askdirectory(title="选择输出文件夹")
        if d:
            self._auto_out = False
            self.ent_out.delete(0, "end")
            self.ent_out.insert(0, d)

    # ------------------------------------------------------------- 转换执行
    def start_convert(self, only_files: list[Path] | None = None):
        if self.worker and self.worker.is_alive():
            messagebox.showwarning("请稍候", "当前批次还在运行中")
            return
        pool = list(only_files) if only_files is not None else list(self.files)
        if not pool:
            messagebox.showinfo("提示", "请先添加输入文件")
            return
        if not self._src() or not self._dst():
            messagebox.showinfo("提示", "请先在上方选择源格式和目标格式")
            return
        conv = self._current_conv()
        if conv is None:
            messagebox.showinfo("提示", "当前方向暂无可用的转换方式，请换一个目标格式")
            return
        out_text = self.ent_out.get().strip()
        if not out_text:
            messagebox.showinfo("提示", "请选择输出文件夹")
            return
        out = Path(out_text)
        try:
            out.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror("输出目录无效", str(e))
            return
        try:
            probe = out / ".~write_test"
            probe.write_bytes(b"")
            probe.unlink(missing_ok=True)
        except OSError as e:
            messagebox.showerror("输出目录不可写", f"无法写入 {out}：\n{e}")
            return

        target = self.cmb_opt.get() if conv.accepts else ""
        files = [
            f for f in pool
            if f.exists() and f.suffix.lower() in conv.extensions
        ]
        skipped = len(pool) - len(files)
        if skipped:
            self._log(f"注意：{skipped} 个文件与所选方向的扩展名不符，已自动跳过", "err")
        if not files:
            messagebox.showinfo(
                "提示",
                f"没有可作为「{conv.src} → {conv.dst}」输入的文件",
            )
            return

        self._failed_files = []
        self._total, self._done = 0, 0
        self.pbar["value"] = 0
        self.lbl_progress_text.config(text=f"0 / {len(files)}")
        self.lbl_status.config(text="正在转换…", fg=PRIMARY)
        self.lbl_hint.config(text=f"{conv.label} · {len(files)} 个任务", fg=MUTED, cursor="")
        self._set_header_status("● 转换中", PRIMARY)
        self.btn_run.set_enabled(False)
        self.btn_cancel.set_enabled(True)
        self.remove_btn.set_enabled(False)
        self.clear_btn.set_enabled(False)
        self._cancel.clear()
        self._batch_files = list(files)
        self._prepare_rows(files)
        options = self._current_options(conv)
        detail = conv.label
        if "quality" in options:
            detail += f" · 质量 {options['quality']}"
        if "dpi" in options:
            detail += f" · {options['dpi']} DPI"
        if options.get("workers"):
            detail += f" · 并发 {options['workers']}"
        self._log(f"开始转换：{detail}（{len(files)} 个输入）→ {out}", "info")
        if options:
            settings_store.update_ui(quality=self._quality)
        self._remember_direction()
        self._started_at = time.perf_counter()

        self.worker = threading.Thread(
            target=self._worker_run,
            args=(conv, files, out, target, options),
            daemon=True,
        )
        self.worker.start()

    def _prepare_rows(self, chosen: list[Path]):
        """把本批要转换的行标成等待中，其余标成跳过。"""
        selected = set(chosen)
        for index, path in enumerate(self.files):
            if path in selected:
                self._set_row_state(index, "等待中", "running")
            else:
                self._set_row_state(index, "已跳过", "skip")

    def _worker_run(self, conv, files, out, target, options):
        # iid 始终是文件在 self.files 里的下标：重试失败项时本批只是子集，
        # 直接用 batch 下标会和界面行错位。
        position = {path: i for i, path in enumerate(self.files)}
        index_of: dict[str, int] = {}
        for path in files:
            idx = position.get(path)
            if idx is None:
                continue
            try:
                index_of[os.path.normcase(str(path.resolve()))] = idx
            except OSError:
                index_of[os.path.normcase(str(path))] = idx

        def on_file(kind: str, message: str, path):
            idx = None
            if path is not None:
                try:
                    key = os.path.normcase(str(Path(path).resolve()))
                except OSError:
                    key = os.path.normcase(str(path))
                idx = index_of.get(key)
            if kind != "ok" and idx is not None and 0 <= idx < len(self.files):
                self.msg_q.put(("failed_path", self.files[idx]))
            self.msg_q.put(("file_ok" if kind == "ok" else "file_err", (idx, message)))

        elapsed = 0.0
        try:
            self.msg_q.put(("total", len(files)))
            started = time.perf_counter()
            result = conv.run_batch(
                files,
                out,
                target,
                options=options,
                on_file=on_file,
                cancel=self._cancel,
            )
            elapsed = time.perf_counter() - started
            ok, fail = result.ok, result.failed
            cancelled = result.cancelled
            if fail and result.errors:
                self.msg_q.put(("err", f"{fail} 个文件失败，首个原因：{result.errors[0]}"))
            self.msg_q.put(("done", (ok, fail, cancelled, elapsed)))
        except ConvertError as exc:
            self.msg_q.put(("err", str(exc)))
            self.msg_q.put(("done", (0, len(files), False, elapsed)))
        except Exception as exc:  # noqa: BLE001 - 兜底，避免线程静默死掉
            self.msg_q.put(("err", f"转换异常: {exc}"))
            self.msg_q.put(("done", (0, len(files), False, elapsed)))

    def cancel_convert(self):
        """停止后续文件；正在处理的文件会先完成，避免产生半成品。"""
        if not (self.worker and self.worker.is_alive()):
            return
        self._cancel.set()
        self.btn_cancel.set_enabled(False)
        self.lbl_status.config(text="正在取消…", fg=WARNING)
        self._log("已请求取消：正在处理的文件会跑完，其余停止", "warn")

    def _advance_progress(self):
        self._done += 1
        self.pbar["value"] = self._done
        self.lbl_progress_text.config(text=f"{self._done} / {max(1, self._total)}")

    def _finish_rows(self, cancelled: bool):
        """把仍处于「等待中」的行标成取消 / 未完成。"""
        text = "已取消" if cancelled else "未完成"
        for iid in self.tree.get_children():
            values = list(self.tree.item(iid, "values"))
            if len(values) >= 4 and values[1] == "等待中":
                values[1] = text
                self.tree.item(iid, values=values, tags=("skip",))

    def _poll_queue(self):
        processed = 0
        try:
            # 单次最多处理 600 条消息，避免几万条日志把界面卡住。
            while processed < 600:
                kind, text = self.msg_q.get_nowait()
                processed += 1
                if kind == "total":
                    self._total = int(text or 0)
                    self.pbar["maximum"] = max(1, self._total)
                    self.lbl_progress_text.config(text=f"0 / {self._total}")
                elif kind == "tick":
                    self._advance_progress()
                elif kind == "failed_path":
                    if text not in self._failed_files:
                        self._failed_files.append(text)
                elif kind == "file_ok":
                    index, message = text
                    if index is not None:
                        self._set_row_state(index, "✔ 完成", "ok")
                    self.lbl_status.config(text=message[:46], fg=SUCCESS)
                    self._log(message, "ok")
                    self._advance_progress()
                elif kind == "file_err":
                    index, message = text
                    if index is not None:
                        self._set_row_state(index, "✘ 失败", "err")
                    self.lbl_status.config(text="有文件失败，见日志", fg=ERROR)
                    self._log(message, "err")
                    self._advance_progress()
                    self._auto_expand_log()
                elif kind == "ok":
                    self.lbl_status.config(text=text[:46], fg=SUCCESS)
                    self._log(text, "ok")
                elif kind == "err":
                    self.lbl_status.config(text="有文件失败，见日志", fg=ERROR)
                    self._log(text, "err")
                    self._auto_expand_log()
                elif kind == "done":
                    self._on_batch_done(text)
        except queue.Empty:
            pass
        # 还有积压时快速继续；空闲时降低轮询频率，避免后台常驻占用 CPU。
        backlog = not self.msg_q.empty()
        busy = bool(self.worker and self.worker.is_alive())
        self.after(30 if backlog else (80 if busy else 300), self._poll_queue)

    def _on_batch_done(self, payload):
        if isinstance(payload, tuple) and len(payload) == 4:
            ok, fail, cancelled, elapsed = payload
        else:  # 兼容旧格式（纯文本）
            ok, fail, cancelled, elapsed = 0, 0, False, 0.0
            self.lbl_status.config(text=str(payload))
        if not cancelled:
            self._done = self._total
        self.pbar["value"] = self._done
        self.lbl_progress_text.config(text=f"{self._done} / {max(1, self._total)}")
        self._finish_rows(cancelled)

        if cancelled:
            summary = f"已取消：成功 {ok} 项，失败 {fail} 项"
            color = WARNING
        elif fail == 0:
            summary = f"完成：成功 {ok} 项，失败 0 项"
            color = SUCCESS
        else:
            summary = f"完成：成功 {ok} 项，失败 {fail} 项"
            color = WARNING
        if elapsed:
            summary += f" · 用时 {elapsed:.1f} 秒"
        self.lbl_status.config(text=summary, fg=color)
        if fail > 0 and self._failed_files and not cancelled:
            self.lbl_hint.config(
                text=f"{len(self._failed_files)} 个文件失败 · 点这里重试这些文件",
                fg=PRIMARY_HOVER,
                cursor="hand2",
            )
            self.lbl_hint.bind("<Button-1>", lambda _e: self._retry_failed())
        else:
            self.lbl_hint.config(text="任务结束，可继续添加下一批文件", fg=MUTED, cursor="")
        self._log("—— " + summary + " ——", "info")
        self._set_header_status("● 就绪" if not cancelled else "● 已取消",
                                SUCCESS if not cancelled else WARNING)
        self._refresh_run_state()
        self.btn_cancel.set_enabled(False)
        self.remove_btn.set_enabled(True)
        self.clear_btn.set_enabled(True)
        self._beep(cancelled or fail > 0)

    def _beep(self, has_problem: bool):
        """任务结束时给一个很轻的提示音（可在设置里关掉）。"""
        if not self._prefs.get("beep", True):
            return
        try:
            import winsound

            winsound.MessageBeep(
                winsound.MB_ICONHAND if has_problem else winsound.MB_ICONASTERISK
            )
        except Exception:
            pass

    # ---------------------------------------------------------------- 杂项
    def _set_header_status(self, text: str, color: str):
        self.header_status.config(text=text, fg=color)

    def _sync_chips(self):
        src = self._src()
        for chip, groups in zip(self._chips, self._chip_groups):
            chip.set_active(src in groups)

    def _auto_expand_log(self):
        """日志常驻底部，出错时只需一句提示指向红色行，不需要展开。"""
        try:
            self.lbl_log_hint.config(text="有失败，看下面的红色行", fg=ERROR)
        except Exception:
            pass

    def _retry_failed(self):
        """只重跑上一批失败的文件。"""
        files = [f for f in self._failed_files if f.exists()]
        if not files:
            self.lbl_hint.config(text="失败的文件已不在原位置，无法重试", fg=MUTED, cursor="")
            return
        self._log(f"重试 {len(files)} 个失败文件", "info")
        self.start_convert(only_files=files)

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(
                "仍有任务在运行",
                "转换还没有结束。现在退出会中断当前文件，确定要退出吗？",
            ):
                return
            self._cancel.set()
            self.worker.join(timeout=2.0)
        try:
            settings_store.update_ui(geometry=self.geometry())
            self._remember_direction()
        except Exception:
            pass
        self.destroy()

    def _restore_prefs(self):
        """恢复上次的方向、质量与窗口大小。"""
        prefs = self._prefs or {}
        geo = prefs.get("geometry")
        if isinstance(geo, str) and geo:
            try:
                self.geometry(self._clamp_geometry(geo))
            except tk.TclError:
                pass
        src = prefs.get("last_src")
        if src in self.cmb_src["values"]:
            self.cmb_src.set(src)
            self._on_src_change()
            dst = prefs.get("last_dst")
            if dst in self.cmb_dst["values"]:
                self.cmb_dst.set(dst)
                self._on_dst_change()
                mode = prefs.get("last_mode")
                if mode in list(self.cmb_mode["values"]):
                    self.cmb_mode.set(mode)
                    self._on_mode_change()

    def _remember_direction(self):
        settings_store.update_ui(
            last_src=self._src(),
            last_dst=self._dst(),
            last_mode=self.cmb_mode.get() if self.cmb_mode["values"] else "",
        )

    # ---------------------------------------------------------------- 设置
    def _show_settings(self):
        dialogs.open_settings(self)

    def _show_help(self):
        dialogs.open_help(self)

    # ---------------------------------------------------------------- 日志
    def _clear_log(self):
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")
        self._log_ok = 0
        self._log_err = 0
        self._update_log_stats()
        self.log_empty.place(relx=0.5, rely=0.5, anchor="center")
        self.log_empty.lift()
        self.lbl_log_hint.config(
            text="日志已清空。继续转换时，新的进度与错误会重新记录在这里。"
        )

    def _copy_log(self):
        content = self.txt_log.get("1.0", "end-1c").strip()
        if not content:
            self.lbl_log_hint.config(text="目前没有可复制的日志内容。")
            return
        self.clipboard_clear()
        self.clipboard_append(content)
        self.lbl_log_hint.config(text=f"已复制 {len(content.splitlines())} 行日志到剪贴板。")

    def _update_log_stats(self):
        self.lbl_log_ok.config(text=f"成功 {self._log_ok}")
        self.lbl_log_err.config(
            text=f"失败 {self._log_err}",
            fg=ERROR if self._log_err else MUTED,
        )

    def _log(self, msg: str, tag: str = "info"):
        t = self.txt_log
        try:
            at_bottom = t.yview()[1] >= 0.98
        except Exception:
            at_bottom = True
        if tag == "ok":
            self._log_ok += 1
        elif tag == "err":
            self._log_err += 1
        self._update_log_stats()
        try:
            self.log_empty.place_forget()
        except Exception:
            pass
        prefix = {"ok": "✔  ", "err": "✘  ", "warn": "⚠  ",
                  "info": "·  ", "muted": "·  "}.get(tag, "·  ")
        if tag not in ("ok", "err", "warn", "info", "muted"):
            tag = "info"
        t.configure(state="normal")
        t.insert("end", time.strftime("%H:%M:%S") + "    ", "time")
        t.insert("end", prefix + msg + "\n", tag)
        lines = int(t.index("end-1c").split(".")[0])
        if lines > 1500:
            t.delete("1.0", f"{lines - 1200}.0")
        if self._autoscroll and at_bottom:
            t.see("end")
        t.configure(state="disabled")


def main():
    app = App()
    app.mainloop()