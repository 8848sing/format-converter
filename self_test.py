# -*- coding: utf-8 -*-
"""self_test.py — 自检入口。

优先运行 C++ 核心的 fccli self-test；找不到 C++ 核心时才回退到旧的
纯 Python 自检，方便没有编译产物的开发环境。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path


def _make_text_pdf(path: Path, text: str) -> Path:
    """手写一个只含一行文字的合法 PDF，用于验证 PDF → Markdown（不依赖 pymupdf）。"""
    content = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(payload))
        payload += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(payload)
    payload += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        payload += f"{offset:010d} 00000 n \n".encode()
    payload += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    path.write_bytes(bytes(payload))
    return path


def _run_cpp_self_test() -> int | None:
    try:
        import cpp_bridge
    except Exception:
        return None
    if not cpp_bridge.available():
        return None
    exe = cpp_bridge.cli_path()
    if exe is None:
        return None
    try:
        proc = subprocess.run(
            [str(exe), "self-test", "--base-dir", str(cpp_bridge.base_dir())],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=1800,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return None
    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    if stdout.strip():
        print(stdout.strip())
    if stderr.strip():
        print(stderr.strip())
    return proc.returncode


def _run_python_self_test() -> int:
    from PIL import Image, ImageDraw

    import converters as c

    checks = []
    with tempfile.TemporaryDirectory(prefix='format-converter-test-') as tmp:
        root = Path(tmp)
        inputs = root / 'inputs'
        outputs = root / 'outputs'
        inputs.mkdir()
        outputs.mkdir()

        image_path = inputs / 'sample.png'
        image = Image.new('RGB', (320, 180), '#3975ff')
        ImageDraw.Draw(image).rectangle((20, 20, 300, 160), outline='white', width=4)
        image.save(image_path)

        def check(name, func):
            try:
                ok = bool(func())
                checks.append({'name': name, 'ok': ok, 'error': '' if ok else 'empty output'})
            except Exception as exc:
                checks.append({'name': name, 'ok': False, 'error': str(exc)})

        check('image-jpg', lambda: c.convert_images_format_plus([image_path], outputs, 'jpg')[0].stat().st_size > 0)
        try:
            check('image-heic-roundtrip', lambda: c.convert_images_format_plus([c.convert_images_format_plus([image_path], outputs, 'heic')[0]], outputs, 'png')[0].stat().st_size > 0)
            check('image-avif', lambda: c.convert_images_format_plus([image_path], outputs, 'avif')[0].stat().st_size > 0)
        except Exception as exc:
            checks.append({'name': 'image-heic-avif', 'ok': False, 'error': str(exc)})
        check('image-ico', lambda: c.convert_images_format_plus([image_path], outputs, 'ico')[0].stat().st_size > 0)

        pdf_a = outputs / 'a.pdf'
        pdf_b = outputs / 'b.pdf'
        image.save(pdf_a, 'PDF')
        image.save(pdf_b, 'PDF')

        # 带文字层的样本 PDF：pymupdf 是可选的（打包时被精简掉），
        # 没有就跳过依赖文字层的两项，而不是让整个自检失败。
        try:
            import pymupdf

            text_doc = pymupdf.open()
            text_page = text_doc.new_page()
            text_page.insert_text((72, 72), 'Hello 12345')
            text_page.insert_text((72, 100), 'Second line for extraction')
            text_pdf = outputs / 'text.pdf'
            text_doc.save(text_pdf)
            text_doc.close()
        except Exception:
            text_pdf = None
            checks.append({'name': 'pdf-text-sample', 'ok': True,
                           'error': '未安装 pymupdf，跳过文字层相关检查'})

        check('pdf-merge', lambda: len(__import__('pypdf').PdfReader(str(c.merge_pdfs([pdf_a, pdf_b], outputs)[0])).pages) == 2)
        check('pdf-split-rotate-compress', lambda: len(c.split_pdf([c.rotate_pdf([c.compress_pdf([pdf_a], outputs)[0]], outputs, '90')[0]], outputs)) == 1)
        check('pdf-to-image', lambda: c.convert_pdf_to_images([pdf_a], outputs, 'png')[0].stat().st_size > 0)
        check('pdf-to-ppt', lambda: c.convert_pdf_to_ppt([pdf_a], outputs)[0].stat().st_size > 0)
        if text_pdf is not None:
            check('pdf-to-text', lambda: c.convert_pdf_to_text([text_pdf], outputs)[0].stat().st_size > 0)
            check('pdf-to-excel', lambda: c.convert_pdf_to_excel([text_pdf], outputs)[0].exists())

        try:
            soffice = c.find_soffice()
        except Exception:
            soffice = None
        checks.append({'name': 'libreoffice-found', 'ok': bool(soffice),
                       'error': '' if soffice else 'soffice.exe not found'})
        if soffice:
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws['A1'] = 'self test'
            ws['B2'] = 42
            xlsx_in = inputs / 'sheet.xlsx'
            wb.save(xlsx_in)
            check('office-to-pdf', lambda: c.office_to_pdf([xlsx_in], outputs, 'pdf')[0].stat().st_size > 0)

        try:
            ffmpeg = c.find_ffmpeg()
        except c.ConvertError:
            ffmpeg = None
        checks.append({'name': 'ffmpeg-found', 'ok': bool(ffmpeg),
                       'error': '' if ffmpeg else '未找到 FFmpeg（tools/FFmpeg/ffmpeg.exe）'})
        if ffmpeg is not None:
            wav = inputs / 'tone.wav'
            subprocess.run(
                [str(ffmpeg), '-hide_banner', '-y', '-f', 'lavfi', '-i',
                 'sine=frequency=880:duration=1', str(wav)],
                check=True, capture_output=True,
            )
            check('ffmpeg-mp3', lambda: c.convert_media([wav], outputs, 'mp3')[0].stat().st_size > 0)

        source = inputs / 'data.json'
        source.write_text(json.dumps({'items': [{'name': 'A', 'value': 1}, {'name': 'B', 'value': 2}]}), encoding='utf-8')
        yaml_file = c.convert_structured([source], outputs, 'yaml')[0]
        xml_file = c.convert_structured([source], outputs, 'xml')[0]
        xlsx_file = c.convert_structured([source], outputs, 'xlsx')[0]
        check('data-convert', lambda: all(p.stat().st_size > 0 for p in (yaml_file, xml_file, xlsx_file)))
        check('excel-json', lambda: c.convert_table_to_json([xlsx_file], outputs)[0].stat().st_size > 0)

        # ---- v1.9 扩展格式：每个类别做一次最小规模的真实转换 ----
        import struct

        from format_ext import mesh

        def find_conv(label):
            return next((item for item in c.CONVERSIONS if item.label == label), None)

        def run(label, files, target=''):
            conv = find_conv(label)
            if conv is None:
                raise RuntimeError(f'注册表缺少 {label}')
            result = conv.run_batch([Path(f) for f in files], outputs, target, options={'workers': 2})
            if result.failed:
                raise RuntimeError('; '.join(result.errors[:2]))
            return result.outputs

        srt_file = inputs / '字幕.srt'
        srt_file.write_text('1\n00:00:01,000 --> 00:00:02,000\n自检字幕\n', encoding='utf-8')
        check('ext-subtitle', lambda: '自检字幕' in run('字幕格式互转', [srt_file], 'vtt')[0].read_text(encoding='utf-8'))

        config_file = inputs / '配置.json'
        config_file.write_text(json.dumps({'名称': '自检', '数量': 2, '嵌套': {'开': True}}, ensure_ascii=False), encoding='utf-8')
        check('ext-serial', lambda: run('配置 / 序列化互转', [config_file], 'toml')[0].stat().st_size > 0)

        import zipfile as _zip

        archive_file = inputs / '压缩.zip'
        with _zip.ZipFile(archive_file, 'w') as handle:
            handle.writestr('a.txt', 'archive self test')
        check('ext-archive', lambda: run('压缩包格式互转', [archive_file], 'tar.gz')[0].stat().st_size > 0)

        def _seven_roundtrip():
            seven = run('压缩包格式互转', [archive_file], '7z')[0]
            return run('压缩包格式互转', [seven], 'zip')[0].stat().st_size > 0

        check('ext-7z', _seven_roundtrip)

        font_candidates = [
            Path(r'C:\Windows\Fonts\segoeui.ttf'),
            Path(r'C:\Windows\Fonts\arial.ttf'),
            Path(r'C:\Windows\Fonts\msyh.ttc'),
        ]
        font_file = next((item for item in font_candidates if item.exists()), None)
        if font_file is None:
            checks.append({'name': 'ext-font', 'ok': True, 'error': '系统里没有可用字体，跳过'})
        else:
            check('ext-font', lambda: run('字体格式互转', [font_file], 'woff')[0].stat().st_size > 0)
            check('ext-font-woff2', lambda: run('字体格式互转', [font_file], 'woff2')[0].stat().st_size > 0)
            check('ext-font-info', lambda: run('字体信息 导出', [font_file])[0].stat().st_size > 100)

        cube_file = inputs / '模型.obj'
        cube_file.write_text(
            'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3\nf 1 3 4\n',
            encoding='utf-8',
        )
        check('ext-mesh', lambda: len(mesh.load_mesh(run('3D 模型互转', [cube_file], 'stl')[0]).faces) == 2)

        eml_file = inputs / '邮件.eml'
        eml_file.write_text(
            'From: a@example.com\nTo: b@example.com\nSubject: 自检邮件\nDate: Mon, 01 Jan 2024 10:00:00 +0800\n'
            'Content-Type: text/plain; charset="utf-8"\n\n自检正文\n',
            encoding='utf-8',
        )
        check('ext-mail', lambda: '自检正文' in run('邮件 转 文本 / HTML', [eml_file], 'txt')[0].read_text(encoding='utf-8'))

        epub_file = inputs / '书.epub'
        with _zip.ZipFile(epub_file, 'w') as handle:
            handle.writestr('mimetype', 'application/epub+zip')
            handle.writestr(
                'META-INF/container.xml',
                '<?xml version="1.0"?><container version="1.0" '
                'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
                '</rootfiles></container>',
            )
            handle.writestr(
                'content.opf',
                '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>自检书</dc:title></metadata>'
                '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
                '<spine><itemref idref="c1"/></spine></package>',
            )
            handle.writestr('c1.xhtml', '<html><body><h1>第一章</h1><p>自检正文</p></body></html>')
        check('ext-ebook', lambda: '自检正文' in run('电子书 转 文本 / Markdown / HTML', [epub_file], 'md')[0].read_text(encoding='utf-8'))

        geojson_file = inputs / '地理.geojson'
        geojson_file.write_text(
            json.dumps({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [116.4, 39.9]},
                        'properties': {'name': '北京'}}, ensure_ascii=False),
            encoding='utf-8',
        )
        check('ext-geo', lambda: run('地理数据互转', [geojson_file], 'kml')[0].stat().st_size > 0)

        table_csv = inputs / '表格.csv'
        table_csv.write_text('姓名,数量\n张三,3\n', encoding='utf-8-sig')
        check('ext-database', lambda: run('数据库 转 CSV / JSON', [run('表格数据 转 数据库', [table_csv], 'sqlite')[0]], 'csv')[0].stat().st_size > 0)

        sample_png = inputs / '样本.png'
        image.save(sample_png)
        check('ext-binary', lambda: run('二进制结构解析', [sample_png], 'json')[0].stat().st_size > 0)

        dicom_file = inputs / '影像.dcm'
        dicom_file.write_bytes(b'\x00' * 128 + b'DICM' + b''.join([
            struct.pack('<HH2sH', 0x0028, 0x0002, b'US', 2) + struct.pack('<H', 1),
            struct.pack('<HH2sH', 0x0028, 0x0004, b'CS', 11) + b'MONOCHROME2',
            struct.pack('<HH2sH', 0x0028, 0x0010, b'US', 2) + struct.pack('<H', 2),
            struct.pack('<HH2sH', 0x0028, 0x0011, b'US', 2) + struct.pack('<H', 2),
            struct.pack('<HH2sH', 0x0028, 0x0100, b'US', 2) + struct.pack('<H', 8),
            struct.pack('<HH2sHI', 0x7FE0, 0x0010, b'OB', 0, 4) + b'\x00\x40\x80\xff',
        ]))
        check('ext-dicom', lambda: run('DICOM 转 图片', [dicom_file], 'png')[0].stat().st_size > 0)

        opml_file = inputs / '大纲.opml'
        opml_file.write_text(
            '<?xml version="1.0"?><opml version="2.0"><head><title>自检</title></head>'
            '<body><outline text="第一层"><outline text="第二层"/></outline></body></opml>',
            encoding='utf-8',
        )
        check('ext-outline', lambda: '第二层' in run('大纲 / 思维导图互转', [opml_file], 'md')[0].read_text(encoding='utf-8'))

        check('ext-table', lambda: '<table>' in run('Excel / CSV 转 网页 / Markdown / TSV', [xlsx_file], 'html')[0].read_text(encoding='utf-8'))

        markdown_source = inputs / '说明.md'
        markdown_source.write_text('# 标题\n\n**加粗** 内容\n', encoding='utf-8')

        def _markup_roundtrip():
            html_file = run('Markdown / HTML 互转', [markdown_source], 'html')[0]
            back = run('Markdown / HTML 互转', [html_file], 'md')[0]
            return '<h1>' in html_file.read_text(encoding='utf-8') and '加粗' in back.read_text(encoding='utf-8')

        check('ext-markdown', _markup_roundtrip)
        check('ext-jsonl', lambda: run('配置 / 序列化互转', [config_file], 'jsonl')[0].stat().st_size > 0)

        tiff_file = run('多张图片 合成多页 TIFF', [sample_png, sample_png])[0]
        check('ext-tiff-split', lambda: len(run('多页 TIFF 拆分为图片', [tiff_file], 'png')) == 2)
        check('ext-csv-xlsx', lambda: run('CSV / TSV 转 Excel（直转）', [table_csv])[0].stat().st_size > 0)
        check('ext-xlsx-csv', lambda: '张三' in run('XLSX 转 CSV / TSV（直转）', [run('CSV / TSV 转 Excel（直转）', [table_csv])[0]], 'csv')[0].read_text(encoding='utf-8-sig'))
        check('ext-multi-ico', lambda: run('图片 转 多尺寸 ICO', [sample_png])[0].stat().st_size > 1000)

        # 文档文本化：DOCX / PDF 直转 Markdown
        try:
            from docx import Document

            docx_file = inputs / '文档.docx'
            document = Document()
            document.add_heading('自检标题', level=1)
            document.add_paragraph('自检正文')
            document.save(docx_file)
            check('ext-docx', lambda: '自检正文' in run('Word(.docx) 转 Markdown / 纯文本', [docx_file], 'md')[0].read_text(encoding='utf-8'))
        except Exception as exc:  # noqa: BLE001
            checks.append({'name': 'ext-docx', 'ok': False, 'error': str(exc)})

        pdf_text_file = _make_text_pdf(inputs / '文本.pdf', 'Selftest PDF text')
        check('ext-pdf-md', lambda: 'Selftest PDF text' in run('PDF 转 Markdown / HTML', [pdf_text_file], 'md')[0].read_text(encoding='utf-8'))

        # Markdown → EPUB，再用电子书读取器读回来
        md_file = inputs / '书稿.md'
        md_file.write_text('# 自检电子书\n\n第一段正文。\n', encoding='utf-8')
        epub_out = run('文本 转 EPUB', [md_file])[0]
        check('ext-epub', lambda: '自检电子书' in run('电子书 转 文本 / Markdown / HTML', [epub_out], 'txt')[0].read_text(encoding='utf-8'))

        # DICOM 多帧 → GIF
        multi_dicom = inputs / '多帧.dcm'
        multi_dicom.write_bytes(b'\x00' * 128 + b'DICM' + b''.join([
            struct.pack('<HH2sH', 0x0028, 0x0002, b'US', 2) + struct.pack('<H', 1),
            struct.pack('<HH2sH', 0x0028, 0x0004, b'CS', 11) + b'MONOCHROME2',
            struct.pack('<HH2sH', 0x0028, 0x0008, b'IS', 2) + b'2 ',
            struct.pack('<HH2sH', 0x0028, 0x0010, b'US', 2) + struct.pack('<H', 8),
            struct.pack('<HH2sH', 0x0028, 0x0011, b'US', 2) + struct.pack('<H', 8),
            struct.pack('<HH2sH', 0x0028, 0x0100, b'US', 2) + struct.pack('<H', 8),
            struct.pack('<HH2sHI', 0x7FE0, 0x0010, b'OB', 0, 128) + bytes(range(128)),
        ]))
        check('ext-dicom-gif', lambda: run('DICOM 多帧 转 GIF', [multi_dicom])[0].stat().st_size > 0)

        svg_file = inputs / '图形.svg'
        svg_file.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
            '<rect width="200" height="100" fill="white"/>'
            '<circle cx="100" cy="50" r="40" fill="#22aaff"/></svg>',
            encoding='utf-8',
        )
        check('ext-svg', lambda: run('图片格式互转', [svg_file], 'png')[0].stat().st_size > 500)
        check('ext-svg-pdf', lambda: run('SVG 转 PDF（矢量）', [svg_file])[0].stat().st_size > 500)
        check('ext-registry', lambda: len(c.CONVERSIONS) >= 50)


    result = {'ok': all(item['ok'] for item in checks), 'checks': checks}
    report = c.base_dir() / 'self-test-result.json'
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if result['ok'] else 1


def run_self_test() -> int:
    code = _run_cpp_self_test()
    if code is not None:
        return code
    return _run_python_self_test()