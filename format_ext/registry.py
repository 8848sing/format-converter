# -*- coding: utf-8 -*-
"""format_ext.registry — 把扩展格式追加进转换注册表。

`converters_legacy` 在模块末尾调用 `register()`；新增条目没有对应的
C++ op id，因此桌面端会直接用 Python 实现（C++ 核心可用时只影响原有条目）。
"""
from __future__ import annotations

from . import archives, binary, db, dicom, docs, ebook, extras, fonts, geo, mailfmt, mesh, outline, serial, subtitles, svg

CAT_SUB = "字幕"
CAT_ARCHIVE = "压缩包"
CAT_FONT = "字体"
CAT_MESH = "3D模型"
CAT_MAIL = "邮件"
CAT_CONTACT = "联系人"
CAT_CALENDAR = "日历"
CAT_EBOOK = "电子书"
CAT_GEO = "地理数据"
CAT_DB = "数据库"
CAT_BIN = "二进制分析"
CAT_DICOM = "医学影像"
CAT_OUTLINE = "大纲"


def register(conversions, category_exts):
    from converters_legacy import IMAGE_EXTS, Conversion

    category_exts.setdefault(CAT_SUB, subtitles.SUB_EXTS)
    category_exts.setdefault(CAT_ARCHIVE, archives.ARCHIVE_EXTS)
    category_exts.setdefault(CAT_FONT, fonts.FONT_EXTS)
    category_exts.setdefault(CAT_MESH, mesh.MESH_EXTS)
    category_exts.setdefault(CAT_MAIL, (".eml", ".mbox"))
    category_exts.setdefault(CAT_CONTACT, (".vcf",))
    category_exts.setdefault(CAT_CALENDAR, (".ics",))
    category_exts.setdefault(CAT_EBOOK, (".epub", ".fb2"))
    category_exts.setdefault(CAT_GEO, (".geojson", ".kml", ".gpx"))
    category_exts.setdefault(CAT_DB, (".dbf", ".sqlite", ".sqlite3", ".db"))
    category_exts.setdefault(CAT_BIN, (".pcap", ".pcapng"))
    category_exts.setdefault(CAT_DICOM, (".dcm", ".dicom"))
    category_exts.setdefault(CAT_OUTLINE, (".opml", ".mm"))

    new: list[Conversion] = []

    # ── 字幕 ──
    new.append(Conversion(
        label="字幕格式互转",
        src=CAT_SUB, dst=CAT_SUB,
        extensions=subtitles.SUB_EXTS,
        handler=subtitles.convert_subtitles,
        accepts=subtitles.SUB_TARGETS + ("txt",),
        accepts_label="目标格式",
        workers=4,
        description="SRT / VTT / ASS / TTML / LRC 互转，纯 Python 解析，保留时间轴与换行。",
    ))
    new.append(Conversion(
        label="字幕 转 纯文本",
        src=CAT_SUB, dst="文本",
        extensions=subtitles.SUB_EXTS,
        handler=subtitles.convert_subtitle_to_text,
        workers=4,
        description="按字幕顺序导出台词，去掉样式标签，适合做翻译稿或剧本。",
    ))

    # ── 压缩包 ──
    new.append(Conversion(
        label="压缩包格式互转",
        src=CAT_ARCHIVE, dst=CAT_ARCHIVE,
        extensions=archives.ARCHIVE_EXTS,
        handler=archives.convert_archives,
        accepts=archives.ARCHIVE_TARGETS,
        accepts_label="目标格式",
        workers=2,
        description="ZIP / TAR / TAR.GZ / TAR.BZ2 / TAR.XZ / 7Z 互转：解包后重新打包，保留目录结构。",
    ))
    new.append(Conversion(
        label="压缩包 清单导出",
        src=CAT_ARCHIVE, dst="数据",
        extensions=archives.ARCHIVE_EXTS,
        handler=archives.export_archive_list,
        accepts=("json", "csv"),
        accepts_label="清单格式",
        workers=2,
        description="列出压缩包内每个文件的路径、原始大小、压缩后大小与时间，不改动文件内容。",
    ))

    # ── 字体 ──
    new.append(Conversion(
        label="字体格式互转",
        src=CAT_FONT, dst=CAT_FONT,
        extensions=fonts.FONT_EXTS,
        handler=fonts.convert_fonts,
        accepts=fonts.FONT_TARGETS,
        accepts_label="目标格式",
        workers=4,
        description="TTF / OTF / WOFF / WOFF2 互转（fontTools）；只换容器封装，不做 CFF↔TrueType 轮廓重算。",
    ))
    new.append(Conversion(
        label="字体信息 导出",
        src=CAT_FONT, dst="数据",
        extensions=fonts.FONT_EXTS,
        handler=fonts.export_font_info,
        workers=2,
        description="导出字体家族、版本、字形数、字符映射等元信息为 JSON。",
    ))

    # ── 3D 模型 ──
    new.append(Conversion(
        label="3D 模型互转",
        src=CAT_MESH, dst=CAT_MESH,
        extensions=mesh.MESH_EXTS,
        handler=mesh.convert_mesh,
        accepts=mesh.MESH_TARGETS,
        accepts_label="目标格式",
        workers=2,
        description="OBJ / STL / PLY / glTF / GLB 互转；场景节点变换会被应用，多个网格合并为一个。",
    ))

    # ── 邮件 ──
    new.append(Conversion(
        label="邮件 转 文本 / HTML",
        src=CAT_MAIL, dst="文本",
        extensions=mailfmt.MAIL_EXTS,
        handler=mailfmt.convert_mail,
        accepts=("txt", "html"),
        accepts_label="输出格式",
        workers=2,
        description="提取主题、收发件人、日期与正文；EML / MBOX 均可，附件只列清单。",
    ))
    new.append(Conversion(
        label="邮件结构 导出 JSON",
        src=CAT_MAIL, dst="数据",
        extensions=mailfmt.MAIL_EXTS,
        handler=mailfmt.export_mail_json,
        workers=2,
        description="完整头部、正文（文本 + HTML）与附件元数据，方便脚本处理。",
    ))
    new.append(Conversion(
        label="MBOX 拆分为单封 EML",
        src=CAT_MAIL, dst=CAT_MAIL,
        extensions=(".mbox", ".eml"),
        handler=mailfmt.split_mbox,
        description="一个 mbox 里有多少封邮件就生成多少个 .eml，文件名带序号与主题。",
    ))
    new.append(Conversion(
        label="多封 EML 合并为 MBOX",
        src=CAT_MAIL, dst=CAT_MAIL,
        extensions=(".eml",),
        handler=mailfmt.merge_mbox,
        per_file=False,
        description="按文件队列顺序合并成一个 .mbox，可被 Thunderbird / Outlook 导入。",
    ))

    # ── 联系人 / 日历 ──
    new.append(Conversion(
        label="vCard 联系人 转 CSV / JSON",
        src=CAT_CONTACT, dst="数据",
        extensions=mailfmt.CONTACT_EXTS,
        handler=mailfmt.convert_contacts,
        accepts=("csv", "json"),
        accepts_label="输出格式",
        workers=4,
        description="解析多个 VCARD 条目，姓名、电话、邮箱、单位、地址展平成表格。",
    ))
    new.append(Conversion(
        label="iCalendar 日历 转 CSV / JSON",
        src=CAT_CALENDAR, dst="数据",
        extensions=mailfmt.CALENDAR_EXTS,
        handler=mailfmt.convert_calendar,
        accepts=("csv", "json"),
        accepts_label="输出格式",
        workers=4,
        description="导出 VEVENT 的开始/结束时间、标题、地点、参与人，重复规则原样保留。",
    ))
    new.append(Conversion(
        label="CSV / JSON 转 vCard",
        src="数据", dst=CAT_CONTACT,
        extensions=(".csv", ".tsv", ".json", ".xlsx"),
        handler=mailfmt.data_to_contacts,
        workers=2,
        description="把表格里的姓名、电话、邮箱、单位、地址写成一条条 VCARD；列名支持中英文。",
    ))
    new.append(Conversion(
        label="CSV / JSON 转 iCalendar",
        src="数据", dst=CAT_CALENDAR,
        extensions=(".csv", ".tsv", ".json", ".xlsx"),
        handler=mailfmt.data_to_calendar,
        workers=2,
        description="按「开始 / 标题 / 地点」列生成 VEVENT，支持 2024-01-01 10:00:00 这类常见时间写法。",
    ))

    # ── 电子书 ──
    new.append(Conversion(
        label="电子书 转 文本 / Markdown / HTML",
        src=CAT_EBOOK, dst="文本",
        extensions=ebook.EBOOK_EXTS,
        handler=ebook.convert_ebook,
        accepts=("txt", "md", "html"),
        accepts_label="输出格式",
        workers=2,
        description="EPUB（按 spine 顺序）与 FB2 提取章节；MOBI/AZW3 暂不支持，请先转 EPUB。",
    ))
    new.append(Conversion(
        label="电子书 转 Word",
        src=CAT_EBOOK, dst="Word",
        extensions=ebook.EBOOK_EXTS,
        handler=ebook.convert_ebook_docx,
        workers=2,
        description="章节标题用 Word 标题样式，正文按段落写入，可继续编辑。",
    ))
    new.append(Conversion(
        label="文本 转 EPUB",
        src="文本", dst=CAT_EBOOK,
        extensions=(".md", ".markdown", ".txt", ".html", ".htm"),
        handler=ebook.text_to_epub,
        workers=2,
        description="Markdown / HTML / TXT 打包成 EPUB 3；标题取第一个一级标题，单章结构。",
    ))

    # ── 配置 / 序列化（数据类别的补充） ──
    new.append(Conversion(
        label="配置 / 序列化互转",
        src="数据", dst="数据",
        extensions=serial.SERIAL_EXTS,
        handler=serial.convert_document,
        accepts=serial.SERIAL_TARGETS,
        accepts_label="目标格式",
        workers=2,
        description="JSON / YAML / TOML / INI / Properties / XML / CSV / TSV / MessagePack / CBOR / plist 互转。",
    ))

    # ── 地理数据 ──
    new.append(Conversion(
        label="地理数据互转",
        src=CAT_GEO, dst=CAT_GEO,
        extensions=(".geojson", ".json", ".kml", ".gpx"),
        handler=geo.convert_geo,
        accepts=geo.GEO_TARGETS,
        accepts_label="目标格式",
        workers=2,
        description="GeoJSON / KML / GPX 互转，保留要素属性；不依赖 GDAL。",
    ))
    new.append(Conversion(
        label="地理数据 转 CSV",
        src=CAT_GEO, dst="数据",
        extensions=(".geojson", ".json", ".kml", ".gpx"),
        handler=lambda files, out: geo.convert_geo(files, out, "csv"),
        workers=2,
        description="点要素展开成经纬度列，线/面把完整几何写进 WKT 列。",
    ))

    # ── 数据库 ──
    new.append(Conversion(
        label="数据库 转 CSV / JSON",
        src=CAT_DB, dst="数据",
        extensions=db.DB_EXTS,
        handler=db.db_to_data,
        accepts=("csv", "json"),
        accepts_label="输出格式",
        workers=2,
        description="DBF 按字段导出；SQLite 每张表单独一个 CSV，或整体一个 JSON。",
    ))
    new.append(Conversion(
        label="表格数据 转 数据库",
        src=CAT_DB, dst=CAT_DB,
        extensions=(".csv", ".json", ".dbf"),
        handler=db.data_to_db,
        accepts=("sqlite", "dbf"),
        accepts_label="目标格式",
        description="CSV / JSON / DBF 写入 SQLite 或 DBF；列类型按内容自动推断。",
    ))

    # ── 二进制结构分析 ──
    new.append(Conversion(
        label="二进制结构解析",
        src=CAT_BIN, dst="数据",
        extensions=binary.BINARY_EXTS,
        handler=binary.inspect_binary,
        accepts=binary.BINARY_TARGETS,
        accepts_label="输出格式",
        workers=2,
        description="解析 MP4 box 树、JPEG 段与 EXIF、PNG 块、FLAC 元数据、PCAP 抓包统计。",
    ))

    # ── 医学影像 ──
    new.append(Conversion(
        label="DICOM 转 图片",
        src=CAT_DICOM, dst="图片",
        extensions=dicom.DICOM_EXTS,
        handler=dicom.convert_dicom,
        accepts=dicom.DICOM_TARGETS,
        accepts_label="目标格式",
        description="支持未压缩 DICOM（8/16 位、灰度/RGB），应用窗宽窗位与斜率截距。",
    ))
    new.append(Conversion(
        label="DICOM 信息 导出",
        src=CAT_DICOM, dst="数据",
        extensions=dicom.DICOM_EXTS,
        handler=dicom.export_dicom_info,
        description="导出患者/检查/序列/像素参数等关键标签为 JSON。",
    ))
    new.append(Conversion(
        label="DICOM 多帧 转 GIF",
        src=CAT_DICOM, dst="图片",
        extensions=dicom.DICOM_EXTS,
        handler=dicom.dicom_to_gif,
        description="把多帧 DICOM（超声/CT 序列等）合成为循环 GIF；单帧文件请用「DICOM 转 图片」。",
    ))

    # ── 大纲 / 思维导图 ──
    new.append(Conversion(
        label="大纲 / 思维导图互转",
        src=CAT_OUTLINE, dst=CAT_OUTLINE,
        extensions=outline.OUTLINE_EXTS,
        handler=outline.convert_outline,
        accepts=outline.OUTLINE_TARGETS,
        accepts_label="目标格式",
        workers=4,
        description="OPML / FreeMind / Markdown 大纲互转，保留层级；XMind 请先导出 OPML。",
    ))
    new.append(Conversion(
        label="大纲 转 纯文本",
        src=CAT_OUTLINE, dst="文本",
        extensions=outline.OUTLINE_EXTS,
        handler=lambda files, out: outline.convert_outline(files, out, "txt"),
        workers=4,
        description="缩进 + 短横线形式输出，适合贴进聊天或文本编辑器。",
    ))

    # ── 原有类别里的补充 ──
    new.append(Conversion(
        label="Excel / CSV 转 网页 / Markdown / TSV",
        src="Excel", dst="文本",
        extensions=extras.TABLE_EXTS,
        handler=extras.convert_table_text,
        accepts=extras.TABLE_TARGETS,
        accepts_label="输出格式",
        workers=2,
        description="把当前工作表排版成 HTML 表格、Markdown 表格或 TSV，不经过 LibreOffice。",
    ))
    new.append(Conversion(
        label="Markdown / HTML 互转",
        src="文本", dst="文本",
        extensions=extras.TEXT_MARKUP_EXTS,
        handler=extras.convert_markup,
        accepts=extras.TEXT_MARKUP_TARGETS,
        accepts_label="目标格式",
        workers=2,
        description="Markdown → 带样式的 HTML；HTML → 干净的 Markdown（保留链接与图片语法）。",
    ))
    new.append(Conversion(
        label="图片 转 多尺寸 ICO",
        src="图片", dst="图片",
        extensions=IMAGE_EXTS,
        handler=extras.images_to_multi_ico,
        workers=4,
        description="一次生成 16/24/32/48/64/128/256 多尺寸图标，适合程序与网页 favicon。",
    ))
    new.append(Conversion(
        label="SVG 转 PDF（矢量）",
        src="图片", dst="PDF",
        extensions=(".svg",),
        handler=svg.svg_to_pdf,
        workers=2,
        description="SVG 直接输出矢量 PDF，不栅格化；适合 logo、图表和打印。",
    ))
    new.append(Conversion(
        label="多张图片 合成多页 TIFF",
        src="图片", dst="图片",
        extensions=IMAGE_EXTS,
        handler=extras.images_to_multipage_tiff,
        per_file=False,
        description="按队列顺序合成为多页 TIFF（Deflate 压缩），扫描件归档常用。",
    ))
    new.append(Conversion(
        label="多页 TIFF 拆分为图片",
        src="图片", dst="图片",
        extensions=(".tif", ".tiff", ".gif"),
        handler=extras.split_multipage_image,
        accepts=extras.TIFF_SPLIT_TARGETS,
        accepts_label="输出格式",
        workers=2,
        description="多页 TIFF / 多帧 GIF 每页导出为一张 PNG 或 JPG，文件名带 3 位页码。",
    ))
    new.append(Conversion(
        label="视频 转 图片序列",
        src="音视频", dst="图片",
        extensions=extras.VIDEO_FRAME_EXTS,
        handler=extras.video_to_frames,
        accepts=("jpg", "png"),
        accepts_label="图片格式",
        description="按 1 秒 1 帧抽取，最多 300 帧；输出名带 4 位序号。",
    ))
    new.append(Conversion(
        label="视频 提取内嵌字幕",
        src="音视频", dst="字幕",
        extensions=extras.VIDEO_FRAME_EXTS,
        handler=extras.extract_subtitles,
        accepts=extras.SUBTITLE_TARGETS,
        accepts_label="字幕格式",
        description="取第一条文字字幕轨转成 SRT / VTT / ASS；PGS 等图形字幕无法转文字。",
    ))
    new.append(Conversion(
        label="CSV / TSV 转 Excel（直转）",
        src="Excel", dst="Excel",
        extensions=(".csv", ".tsv"),
        handler=extras.table_to_xlsx,
        workers=2,
        description="openpyxl 直接写 XLSX，不启动 LibreOffice；数字会自动变成数值列。",
    ))
    new.append(Conversion(
        label="XLSX 转 CSV / TSV（直转）",
        src="Excel", dst="Excel",
        extensions=(".xlsx",),
        handler=extras.convert_table_text,
        accepts=("csv", "tsv"),
        accepts_label="输出格式",
        workers=2,
        description="读取第一张工作表直接写 CSV / TSV，不启动 LibreOffice；适合先导出再导入数据库。",
    ))
    new.append(Conversion(
        label="PDF 转 Markdown / HTML",
        src="PDF", dst="文本",
        extensions=(".pdf",),
        handler=docs.convert_pdf_text,
        accepts=("md", "html", "txt"),
        accepts_label="输出格式",
        workers=2,
        description="pdfplumber 提取文字层与表格，按页组织成 Markdown / HTML；扫描件没有文字层会为空。",
    ))
    new.append(Conversion(
        label="Word(.docx) 转 Markdown / 纯文本",
        src="Word", dst="文本",
        extensions=(".docx",),
        handler=docs.convert_docx,
        accepts=("md", "txt", "html"),
        accepts_label="输出格式",
        workers=2,
        description="python-docx 按文档顺序读标题、列表与表格，不启动 LibreOffice；图片不导出。",
    ))

    conversions.extend(new)
    return new
