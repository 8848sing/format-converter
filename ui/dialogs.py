# -*- coding: utf-8 -*-
"""ui/dialogs.py — 设置窗口与使用说明窗口。"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import ttkbootstrap as tb

import settings_store
from .theme import (
    BG,
    BORDER,
    FONT_SECTION,
    FONT_SMALL,
    FONT_TINY,
    MUTED,
    PRIMARY,
    PRIMARY_HOVER,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    TEXT,
    TEXT_SOFT,
    UI_FONT,
    px,
)
from .widgets import PillButton


def open_settings(app) -> None:
    """设置窗口：引擎、外部程序路径、提示音、Word 转文本引擎、并发数。"""
    win = tk.Toplevel(app)
    win.title("设置 · 格式转换工具")
    win.configure(bg=BG)
    win.geometry(f"{px(700)}x{px(600)}")
    win.resizable(False, False)
    win.transient(app)
    try:
        win.iconphoto(True, app._window_icon)
    except Exception:
        pass

    wrap = tk.Frame(win, bg=BG, padx=22, pady=18)
    wrap.pack(fill="both", expand=True)
    tk.Label(wrap, text="设置", font=(UI_FONT, 16, "bold"), bg=BG, fg=TEXT).pack(anchor="w")
    tk.Label(
        wrap,
        text="修改后立即写入程序旁边的 settings.json，下一次转换生效。",
        font=FONT_SMALL, bg=BG, fg=MUTED,
    ).pack(anchor="w", pady=(4, 12))

    # 1) 引擎
    card1 = tk.Frame(wrap, bg=SURFACE, padx=14, pady=12)
    card1.pack(fill="x", pady=(0, 10))
    tk.Label(card1, text="转换引擎", font=FONT_SECTION, bg=SURFACE, fg=TEXT).pack(anchor="w")
    current = settings_store.load().get("engine", "auto")
    var_engine = tk.StringVar(value=current if current in ("auto", "cpp", "python") else "auto")
    for value, label, hint in (
        ("auto", "自动（推荐）", "有 C++ 核心就用核心，没有就回退 Python"),
        ("cpp", "只用 C++ 核心", "找不到核心时直接报错，便于排查"),
        ("python", "只用 Python 回退", "兼容模式，速度较慢、部分格式不可用"),
    ):
        row = tk.Frame(card1, bg=SURFACE)
        row.pack(fill="x", pady=(6, 0))
        tk.Radiobutton(
            row, text=label, variable=var_engine, value=value,
            bg=SURFACE, fg=TEXT_SOFT, selectcolor=SURFACE_ALT,
            activebackground=SURFACE, activeforeground=TEXT,
            font=(UI_FONT, 10), anchor="w", relief="flat",
            highlightthickness=0, bd=0,
        ).pack(side="left")
        tk.Label(row, text=hint, font=FONT_TINY, bg=SURFACE, fg=MUTED).pack(
            side="left", padx=(10, 0)
        )
    cli = app._engine.get("cli") or "未找到 fccli.exe"
    core = app._engine.get("core_version") or ""
    tk.Label(
        card1,
        text=f"核心：{cli}" + (f"  ·  {core}" if core else ""),
        font=FONT_TINY, bg=SURFACE, fg=MUTED, justify="left", wraplength=px(580),
    ).pack(anchor="w", pady=(8, 0))

    # 2) 外部程序
    card2 = tk.Frame(wrap, bg=SURFACE, padx=14, pady=12)
    card2.pack(fill="x", pady=(0, 10))
    tk.Label(card2, text="外部程序", font=FONT_SECTION, bg=SURFACE, fg=TEXT).pack(anchor="w")
    tk.Label(
        card2, text="留空则自动使用程序旁边的 tools/；换机或自定义安装时再填绝对路径。",
        font=FONT_TINY, bg=SURFACE, fg=MUTED,
    ).pack(anchor="w", pady=(2, 8))

    data = settings_store.load()
    ent_ffmpeg = _path_row(card2, "FFmpeg", data.get("ffmpeg", ""), "ffmpeg.exe")
    ent_soffice = _path_row(card2, "LibreOffice", data.get("soffice", ""), "soffice.exe")

    # 3) 其他
    card3 = tk.Frame(wrap, bg=SURFACE, padx=14, pady=12)
    card3.pack(fill="x")
    tk.Label(card3, text="其他", font=FONT_SECTION, bg=SURFACE, fg=TEXT).pack(anchor="w")
    var_beep = tk.BooleanVar(value=bool(app._prefs.get("beep", True)))
    tk.Checkbutton(
        card3, text="任务结束时播放提示音", variable=var_beep,
        bg=SURFACE, fg=TEXT_SOFT, selectcolor=SURFACE_ALT,
        activebackground=SURFACE, activeforeground=TEXT,
        font=(UI_FONT, 10), anchor="w", relief="flat", highlightthickness=0, bd=0,
    ).pack(anchor="w", pady=(6, 0))

    word_row = tk.Frame(card3, bg=SURFACE)
    word_row.pack(fill="x", pady=(8, 0))
    tk.Label(word_row, text="Word 转文本", font=FONT_TINY, bg=SURFACE, fg=MUTED,
             width=11, anchor="w").pack(side="left")
    word_modes = ["内置提取（快，推荐）", "LibreOffice（高保真）"]
    cmb_word = tb.Combobox(word_row, state="readonly", font=FONT_SMALL, width=18,
                           values=word_modes)
    saved_word = data.get("word_text_engine", "builtin")
    cmb_word.set(word_modes[1] if saved_word == "libreoffice" else word_modes[0])
    cmb_word.pack(side="left", padx=(0, 8))
    tk.Label(
        word_row,
        text=".docx 约 0.1 秒；.doc/.rtf/.odt 才需要 LibreOffice",
        font=FONT_TINY, bg=SURFACE, fg=MUTED,
    ).pack(side="left")
    worker_row = tk.Frame(card3, bg=SURFACE)
    worker_row.pack(fill="x", pady=(8, 0))
    tk.Label(worker_row, text="同时处理", font=FONT_TINY, bg=SURFACE, fg=MUTED,
             width=11, anchor="w").pack(side="left")
    worker_modes = ["自动（推荐）", "2 个", "4 个", "6 个", "8 个", "12 个", "16 个"]
    worker_values = [0, 2, 4, 6, 8, 12, 16]
    cmb_workers = tb.Combobox(worker_row, state="readonly", font=FONT_SMALL, width=12,
                              values=worker_modes)
    try:
        cmb_workers.current(worker_values.index(app._workers))
    except ValueError:
        cmb_workers.current(0)
    cmb_workers.pack(side="left", padx=(0, 8))
    tk.Label(
        worker_row,
        text="默认按 CPU 核数自动决定",
        font=FONT_TINY, bg=SURFACE, fg=MUTED,
    ).pack(side="left")

    tk.Label(
        card3,
        text="提示：转换过程中可以随时点「取消」，正在处理的文件会跑完再停，不会留下半成品。",
        font=FONT_TINY, bg=SURFACE, fg=MUTED, justify="left", wraplength=px(580),
    ).pack(anchor="w", pady=(6, 0))

    btn_row = tk.Frame(wrap, bg=BG)
    btn_row.pack(fill="x", pady=(14, 0))

    def open_settings_file():
        try:
            os.startfile(str(settings_store.settings_path()))
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc))

    PillButton(
        btn_row, text="打开配置文件", command=open_settings_file, width=120, height=36,
        fill=SURFACE_ALT, hover=SURFACE_HOVER, fg=TEXT_SOFT, outer_bg=BG,
    ).pack(side="left")

    def save():
        payload = settings_store.load()
        payload["engine"] = var_engine.get()
        payload["ffmpeg"] = ent_ffmpeg.get().strip()
        payload["soffice"] = ent_soffice.get().strip()
        payload["word_text_engine"] = (
            "libreoffice" if cmb_word.get() == word_modes[1] else "builtin"
        )
        if not settings_store.save(payload):
            messagebox.showerror("保存失败", "无法写入 settings.json，请检查程序目录权限。")
            return
        settings_store.update_ui(beep=bool(var_beep.get()))
        index = cmb_workers.current()
        selected = worker_values[index] if 0 <= index < len(worker_values) else 0
        settings_store.update_ui(workers=selected)
        app._workers = selected
        app._prefs = settings_store.ui_prefs()
        app._engine = _engine_refresh(app)
        app.engine_btn.set_text(app._engine_badge_text())
        app.engine_btn._fg = app._engine_badge_color()
        app.engine_btn._draw()
        app._log(
            f"设置已保存：引擎={payload['engine']}，"
            f"核心={'可用' if app._engine.get('available') else '不可用'}",
            "info",
        )
        win.destroy()

    PillButton(
        btn_row, text="取消", command=win.destroy, width=86, height=36,
        fill=SURFACE_ALT, hover=SURFACE_HOVER, fg=TEXT_SOFT, outer_bg=BG,
    ).pack(side="right")
    PillButton(
        btn_row, text="保存", command=save, width=96, height=36,
        fill=PRIMARY, hover=PRIMARY_HOVER, fg="#FFFFFF", outer_bg=BG,
    ).pack(side="right", padx=(0, 8))
    win.bind("<Escape>", lambda _e: win.destroy())


def _engine_refresh(app):
    from converters import engine_info

    return engine_info()


def _path_row(parent, label: str, value: str, exe_name: str):
    row = tk.Frame(parent, bg=SURFACE)
    row.pack(fill="x", pady=(2, 0))
    tk.Label(row, text=label, font=FONT_TINY, bg=SURFACE, fg=MUTED, width=11,
             anchor="w").pack(side="left")
    entry = tb.Entry(row, font=FONT_SMALL)
    entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
    if value:
        entry.insert(0, str(value))

    def browse():
        chosen = filedialog.askopenfilename(
            title=f"选择 {exe_name}",
            filetypes=[(exe_name, exe_name), ("所有文件", "*.*")],
        )
        if chosen:
            entry.delete(0, "end")
            entry.insert(0, chosen)

    PillButton(
        row, text="浏览", command=browse, width=64, height=30,
        fill=SURFACE_ALT, hover=SURFACE_HOVER, fg=TEXT_SOFT, outer_bg=SURFACE,
        font=FONT_TINY, radius=8,
    ).pack(side="right")
    return entry


HELP_SECTIONS = (
    ("1. 三步开始", (
        ("加入文件：", "点击上方蓝色的「拖入文件，立即转换」区域选择文件，或把文件 / 文件夹直接拖进去；右侧「添加文件 / 添加文件夹」同样可用。分类 chip 只切换源格式，不会弹出选文件窗口。"),
        ("确定方向：", "源格式选文件现在是什么，目标格式选想得到什么；两个都选好后，下方才会展开可用的方式、目标格式与说明。"),
        ("开始转换：", "确认输出位置后点「开始转换」，进度和每一条结果都会写入下方运行日志。"),
    )),
    ("2. 二十一类格式分别能做什么", (
        ("图片：", "HEIC / AVIF / JPG / PNG / WebP / BMP / TIFF / GIF / ICO / SVG 互转；SVG 可直接转矢量 PDF，也能当作普通图片使用；多图合成 GIF；多页 TIFF 合并或拆分；单图生成多尺寸 ICO；多图分别或合并导出 PDF。"),
        ("PDF：", "转图片 / Word / Excel / PPT / 纯文本；PDF 可直接转 Markdown / HTML；多文件合并、逐页拆分、页面旋转、内容流压缩。"),
        ("Office：", "Word / Excel / PPT 与 PDF、图片、纯文本互转；docx 可直接转 Markdown / HTML / TXT；CSV / TSV 与 XLSX 可互相直转，不必等 LibreOffice。"),
        ("音视频：", "MP4 / MKV / MOV / WebM / AVI / WMV / GIF 互转；MP3 / WAV / FLAC / M4A / AAC / OGG / OPUS / WMA；视频可提取音轨、按 1 秒 1 帧导出图片，也能提取内嵌字幕轨（SRT / VTT / ASS）。"),
        ("数据：", "JSON / JSONL / YAML / TOML / INI / Properties / XML / CSV / TSV / MessagePack / CBOR / plist 互转；结构化数据可展开为 Excel，Excel / CSV 也能反向转 JSON；CSV / JSON 还能生成 vCard 联系人和 iCalendar 日历。"),
        ("文本：", "TXT / Markdown / HTML 直接排版为 PDF 或 Word；Markdown 与 HTML 互相转换；Markdown / HTML / TXT 可打包成 EPUB。"),
        ("字幕：", "SRT / VTT / ASS / SSA / TTML / SBV / SMI / LRC 互转，保留时间轴与换行，也可以导出纯文本。"),
        ("压缩包：", "ZIP / TAR / TAR.GZ / TAR.BZ2 / TAR.XZ / 7Z 互转（解包后重新打包），还能把文件清单导出成 JSON / CSV；解包有 20 万条目 / 50 GB 的安全上限。"),
        ("字体：", "TTF / OTF / WOFF / WOFF2 互转，或把字体家族、版本、字形数等信息导出成 JSON。"),
        ("3D模型：", "OBJ / STL / PLY / glTF / GLB 互转；多对象场景会合并成一个模型，节点位置、缩放会应用到顶点。"),
        ("邮件：", "EML / MBOX 转文本 / HTML / JSON；MBOX 拆成单封 EML，多封 EML 也可合并回 MBOX。"),
        ("联系人 / 日历：", "vCard（.vcf）与 iCalendar（.ics）可以导出成 CSV / JSON，也可以从 CSV / JSON 反向生成，方便和 Excel、通讯录互导。"),
        ("电子书：", "EPUB / FB2 转纯文本、Markdown、HTML 或 Word（按章节顺序提取，不依赖 Calibre）。"),
        ("地理数据：", "GeoJSON / KML / GPX 互转；导出 CSV 时点要素展开经纬度，线/面写进 WKT 列。"),
        ("数据库：", "DBF / SQLite 导出 CSV / JSON；CSV / JSON / DBF 也能写成 SQLite 或 DBF，列类型自动推断。"),
        ("二进制分析：", "把 MP4 的 box 树、JPEG 段与 EXIF、PNG 块、FLAC 元数据、PCAP 抓包统计解析成 JSON / YAML。"),
        ("医学影像：", "未压缩 DICOM 转 PNG / JPG（应用窗宽窗位），多帧可合成为循环 GIF，也能导出患者、检查、像素参数等关键信息。"),
        ("大纲：", "OPML / FreeMind / Markdown 大纲互转，或导出带缩进的纯文本；XMind 请先导出 OPML。"),
    )),
    ("3. 输出与文件规则", (
        ("默认输出：", "第一个文件旁边的「格式转换输出」文件夹，可以随时改成其它目录；点「打开目录」可直接在资源管理器里查看结果。"),
        ("不覆盖：", "输出文件同名时自动加 _1、_2 后缀，原文件不会被修改。"),
        ("自动跳过：", "与当前方向扩展名不符的文件会跳过，并在日志里提示数量。"),
        ("批量：", "队列里有多少文件都会逐个处理；单个文件失败只影响它自己，其余继续。图片、字幕、字体、数据等纯 Python 格式会按设置里的并发数并行。"),
        ("大文件夹：", "扫描时每 200 个一批加入队列；超过 50000 个文件会自动停止，避免卡顿。"),
    )),
    ("4. 运行日志怎么用", (
        ("实时进度：", "每条日志带时间戳，成功为绿色、失败为红色，数量统计显示在标题右侧；双击队列中的文件可打开它所在的文件夹。"),
        ("一直可见：", "日志一直显示在窗口底部，不需要展开、不需要翻页；新结果会自动滚到最新一行。"),
        ("保留现场：", "想回看历史用鼠标滚轮往上翻；点「复制全部」可把完整日志发给其他人排查。"),
    )),
    ("5. 队列状态与取消", (
        ("状态列：", "每个文件一行状态：等待中 → 完成（绿色，显示输出名）/ 失败（红色，显示原因）/ 已取消。转换中可以继续拖入新文件。"),
        ("取消：", "点「取消」后，正在处理的那几个文件会跑完，其余立即停止；不会留下半成品，已完成的输出保留。"),
        ("质量 / DPI：", "图片互转时出现「输出质量」滑杆（10–100），直接决定 JPG / WebP / AVIF / HEIC 的编码质量；PDF / Office 转图片时出现「渲染 DPI」，200 适合屏幕查看，300 适合打印。两项在 Python 引擎下同样生效。"),
        ("记忆：", "上次选择的格式方向、质量、DPI 和窗口大小会自动记住，下次打开直接接着用。"),
    )),
    ("6. 设置里的三件事", (
        ("转换引擎：", "右上角徽标显示当前用的是 C++ 核心还是 Python 回退，点它打开设置。默认「自动」，有核心就用核心。"),
        ("外部程序：", "FFmpeg 与 LibreOffice 默认用程序旁边的 tools/；换机、便携盘或自定义安装时可手动指定 exe 路径。"),
        ("提示音：", "任务结束的轻提示音可以在这里关掉。"),
    )),
    ("7. 常见问题", (
        ("扫描件 PDF：", "没有文字层，转 Word / Excel / 文本会得到空内容或图片版，这是源文件限制。"),
        ("Office 转换慢：", "依赖包内 LibreOffice，首次启动会多等几秒，后续批量会明显加快。"),
        ("PDF 转 PPT：", "导出为整页图片版，文字不可编辑；需要可编辑文字请先转 Word。"),
        ("转换失败：", "日志会保留完整错误原因，优先看红色行末尾的异常信息。"),
    )),
    ("8. 快捷键", (
        ("Ctrl+O：", "添加文件。"),
        ("Ctrl+Enter：", "按当前方向开始转换。"),
        ("Ctrl+L：", "清空运行日志。"),
    )),
)


def open_help(app) -> None:
    """使用说明窗口。"""
    win = tk.Toplevel(app)
    win.title("使用说明 · 格式转换工具")
    win.configure(bg=BG)
    win.geometry(f"{px(800)}x{px(720)}")
    win.minsize(px(640), px(480))
    win.transient(app)
    try:
        win.iconphoto(True, app._window_icon)
    except Exception:
        pass

    wrap = tk.Frame(win, bg=BG, padx=22, pady=18)
    wrap.pack(fill="both", expand=True)
    tk.Label(
        wrap, text="使用说明", font=(UI_FONT, 16, "bold"), bg=BG, fg=TEXT
    ).pack(anchor="w")
    tk.Label(
        wrap,
        text="三步完成一次批量转换；下面的说明对应界面上的每一块功能。",
        font=FONT_SMALL, bg=BG, fg=MUTED,
    ).pack(anchor="w", pady=(4, 12))

    holder = tk.Frame(wrap, bg=SURFACE, highlightthickness=1,
                      highlightbackground=BORDER)
    holder.pack(fill="both", expand=True)
    txt = tk.Text(
        holder, wrap="word", relief="flat", bg=SURFACE, fg=TEXT_SOFT,
        font=(UI_FONT, 10), padx=18, pady=14, insertbackground=TEXT,
        bd=0, highlightthickness=0, spacing1=2, spacing3=5,
    )
    sb = ttk.Scrollbar(holder, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)
    txt.tag_configure("h", font=(UI_FONT, 11, "bold"), foreground=PRIMARY_HOVER,
                      spacing1=14, spacing3=6)
    txt.tag_configure("k", font=(UI_FONT, 10, "bold"), foreground=TEXT)
    txt.tag_configure("n", font=(UI_FONT, 10), foreground=TEXT_SOFT)
    txt.tag_configure("m", font=FONT_TINY, foreground=MUTED)

    for heading, items in HELP_SECTIONS:
        txt.insert("end", heading + "\n", "h")
        for key, value in items:
            txt.insert("end", "•  " + key, "k")
            txt.insert("end", value + "\n", "n")
    txt.insert("end", "\n提示：鼠标悬停在分类 chip 和按钮上，会显示对应功能的简短说明。", "m")
    txt.configure(state="disabled")

    btn_row = tk.Frame(wrap, bg=BG)
    btn_row.pack(fill="x", pady=(12, 0))
    PillButton(
        btn_row, text="知道了", command=win.destroy, width=110, height=36,
        fill=PRIMARY, hover=PRIMARY_HOVER, fg="#FFFFFF", outer_bg=BG,
    ).pack(side="right")
    win.bind("<Escape>", lambda _e: win.destroy())
    win.focus_set()