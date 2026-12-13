# -*- coding: utf-8 -*-
"""扩展格式的集成测试：每个新格式都做一次真实转换 + 结果校验。

运行：python tests/test_ext.py
没有可用样本（例如系统字体、FFmpeg）的检查会标记为 SKIP，不算失败。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from converters import CONVERSIONS  # noqa: E402
from format_ext import mesh, subtitles  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, func):
    try:
        func()
        RESULTS.append((name, True, ""))
    except SkipTest as exc:
        RESULTS.append((name, True, f"SKIP: {exc}"))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


class SkipTest(RuntimeError):
    pass


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def make_png(path: Path, color=(40, 120, 220), size=(64, 48)):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, color)
    ImageDraw.Draw(image).rectangle((4, 4, size[0] - 5, size[1] - 5), outline="white", width=2)
    image.save(path)
    return path


def make_text_pdf(path: Path, text: str):
    """不依赖第三方库，手写一个只含一行文字的合法 PDF。"""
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


def run_conversion(label: str, files, out_dir: Path, target: str = "", workers: int = 4):
    conversion = next((item for item in CONVERSIONS if item.label == label), None)
    if conversion is None:
        raise AssertionError(f"注册表里找不到 {label}")
    result = conversion.run_batch(
        [Path(item) for item in files], out_dir, target, options={"workers": workers}
    )
    if result.failed:
        raise AssertionError(f"{label} 失败：{result.errors[:3]}")
    return result.outputs


# ---------------------------------------------------------------------------
# 各格式的测试
# ---------------------------------------------------------------------------

def test_subtitles(tmp: Path):
    source = tmp / "字幕样本.srt"
    source.write_text(
        "1\n00:00:01,000 --> 00:00:03,500\n第一句字幕\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\n第二句\n换行内容\n",
        encoding="utf-8",
    )
    out = tmp / "字幕输出"
    for target in ("vtt", "ass", "ttml", "lrc"):
        files = run_conversion("字幕格式互转", [source], out, target)
        assert files and files[0].stat().st_size > 0, target
        cues = subtitles.load_cues(files[0])
        assert len(cues) >= 2, f"{target} 只解析出 {len(cues)} 条"
        assert "第一句字幕" in cues[0].text
    txt_file = run_conversion("字幕格式互转", [source], out, "txt")[0]
    assert "第一句字幕" in txt_file.read_text(encoding="utf-8")

    smi = tmp / "字幕样本.smi"
    smi.write_text(
        "<SAMI><BODY><SYNC Start=1000><P Class=CN>第一句<BR>第二行"
        "<SYNC Start=3000><P Class=CN>第二句<SYNC Start=5000><P Class=CN>&nbsp;</BODY></SAMI>",
        encoding="utf-8",
    )
    smi_srt = run_conversion("字幕格式互转", [smi], out, "srt")[0]
    smi_text = smi_srt.read_text(encoding="utf-8")
    assert "第一句" in smi_text and "第二行" in smi_text and "第二句" in smi_text
    text_file = run_conversion("字幕 转 纯文本", [source], out)
    assert "第二句" in text_file[0].read_text(encoding="utf-8")


def test_serial(tmp: Path):
    source = tmp / "配置.json"
    source.write_text(
        json.dumps(
            {"名称": "示例", "数量": 3, "开启": True, "标签": ["a", "b"], "嵌套": {"x": 1.5, "flag": False}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out = tmp / "配置输出"
    obj = read_json(run_conversion("配置 / 序列化互转", [source], out, "json")[0])
    assert obj["嵌套"]["x"] == 1.5 and obj["标签"] == ["a", "b"]
    for target in ("yaml", "toml", "msgpack", "cbor", "plist"):
        files = run_conversion("配置 / 序列化互转", [source], out, target)
        assert files[0].stat().st_size > 0, target
        back = read_json(run_conversion("配置 / 序列化互转", [files[0]], out, "json")[0])
        assert back["数量"] in (3, "3"), f"{target} 回读异常：{back}"
    xml_file = run_conversion("配置 / 序列化互转", [source], out, "xml")[0]
    xml_back = read_json(run_conversion("配置 / 序列化互转", [xml_file], out, "json")[0])
    # XML 用根节点包一层，取根节点里的内容继续校验。
    root_name = next(iter(xml_back))
    assert xml_back[root_name]["数量"] in (3, "3"), xml_back

    jsonl_file = run_conversion("配置 / 序列化互转", [source], out, "jsonl")[0]
    assert jsonl_file.read_text(encoding="utf-8").count("\n") == 1
    jsonl_back = read_json(run_conversion("配置 / 序列化互转", [jsonl_file], out, "json")[0])
    assert jsonl_back[0]["名称"] == "示例"

    semicolon = tmp / "分号.csv"
    semicolon.write_text("名称;数量\n苹果;3\n香蕉;5\n", encoding="utf-8-sig")
    semicolon_obj = read_json(run_conversion("配置 / 序列化互转", [semicolon], out, "json")[0])
    assert semicolon_obj[0]["名称"] == "苹果", semicolon_obj
    # INI / Properties 是扁平结构，单独用扁平数据验证
    flat = tmp / "扁平.json"
    flat.write_text(json.dumps({"main": {"a": "1", "b": "2"}}, ensure_ascii=False), encoding="utf-8")
    ini_files = run_conversion("配置 / 序列化互转", [flat], out, "ini")
    ini_back = read_json(run_conversion("配置 / 序列化互转", [ini_files[0]], out, "json")[0])
    assert ini_back["main"]["a"] == "1", ini_back
    prop_files = run_conversion("配置 / 序列化互转", [tmp / "扁平.json"], out, "properties")
    assert "a=1" in prop_files[0].read_text(encoding="utf-8")


def test_archives(tmp: Path):
    source_dir = tmp / "压缩样本"
    (source_dir / "子目录").mkdir(parents=True)
    (source_dir / "a.txt").write_text("hello", encoding="utf-8")
    (source_dir / "子目录" / "b.txt").write_text("world", encoding="utf-8")
    out = tmp / "压缩输出"
    import zipfile as zf

    src_zip = tmp / "样本.zip"
    with zf.ZipFile(src_zip, "w") as handle:
        handle.write(source_dir / "a.txt", "a.txt")
        handle.write(source_dir / "子目录" / "b.txt", "子目录/b.txt")
    seven = run_conversion("压缩包格式互转", [src_zip], out, "7z")[0]
    targz = run_conversion("压缩包格式互转", [seven], out, "tar.gz")[0]
    back_zip = run_conversion("压缩包格式互转", [targz], out, "zip")[0]
    with zipfile.ZipFile(back_zip) as handle:
        names = set(handle.namelist())
    assert names == {"a.txt", "子目录/b.txt"}, names
    listing = read_json(run_conversion("压缩包 清单导出", [src_zip], out, "json")[0])
    assert any(row["name"] == "a.txt" for row in listing)
    gz = tmp / "单文件.txt.gz"
    import gzip

    with gzip.open(gz, "wb") as handle:
        handle.write("压缩测试".encode("utf-8"))
    gz_zip = run_conversion("压缩包格式互转", [gz], out, "zip")[0]
    with zipfile.ZipFile(gz_zip) as handle:
        assert "压缩测试".encode("utf-8") in handle.read(handle.namelist()[0])


def test_fonts(tmp: Path):
    candidates = [
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path(r"C:\Windows\Fonts\simsun.ttc"),
    ]
    source = next((item for item in candidates if item.exists()), None)
    if source is None:
        raise SkipTest("系统里没有找到可用字体")
    out = tmp / "字体输出"
    woff = run_conversion("字体格式互转", [source], out, "woff")[0]
    woff2 = run_conversion("字体格式互转", [woff], out, "woff2")[0]
    back = run_conversion("字体格式互转", [woff2], out, "ttf")[0]
    assert back.stat().st_size > 1000
    info = read_json(run_conversion("字体信息 导出", [source], out)[0])
    assert info["字形数量"] > 0


def test_mesh(tmp: Path):
    cube = tmp / "立方体.obj"
    cube.write_text(
        "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 0 0 1\nv 1 0 1\nv 1 1 1\nv 0 1 1\n"
        "f 1 2 3\nf 1 3 4\nf 5 8 7\nf 5 7 6\nf 1 2 6\nf 1 6 5\n"
        "f 2 3 7\nf 2 7 6\nf 3 4 8\nf 3 8 7\nf 4 1 5\nf 4 5 8\n",
        encoding="utf-8",
    )
    out = tmp / "模型输出"
    for target in ("stl", "ply", "gltf", "glb"):
        files = run_conversion("3D 模型互转", [cube], out, target)
        loaded = mesh.load_mesh(files[0])
        assert len(loaded.vertices) >= 8, f"{target} 顶点数 {len(loaded.vertices)}"
        assert len(loaded.faces) >= 12, f"{target} 面数 {len(loaded.faces)}"
    stl = run_conversion("3D 模型互转", [cube], out, "stl")[0]
    obj = run_conversion("3D 模型互转", [stl], out, "obj")[0]
    assert len(mesh.load_mesh(obj).faces) >= 12


def _make_eml(path: Path, subject: str, body: str):
    from email.message import EmailMessage

    message = EmailMessage()
    message["From"] = "张三 <zhangsan@example.com>"
    message["To"] = "李四 <lisi@example.com>"
    message["Subject"] = subject
    message["Date"] = "Mon, 01 Jan 2024 10:00:00 +0800"
    message.set_content(body)
    message.add_alternative(f"<html><body><p>{body}</p></body></html>", subtype="html")
    message.add_attachment(b"attachment", maintype="application", subtype="octet-stream", filename="a.bin")
    path.write_bytes(message.as_bytes())


def test_mail(tmp: Path):
    eml = tmp / "邮件样本.eml"
    _make_eml(eml, "测试邮件", "这是一封测试邮件")
    out = tmp / "邮件输出"
    text_out = run_conversion("邮件 转 文本 / HTML", [eml], out, "txt")[0]
    assert "这是一封测试邮件" in text_out.read_text(encoding="utf-8")
    html_out = run_conversion("邮件 转 文本 / HTML", [eml], out, "html")[0]
    assert "<html>" in html_out.read_text(encoding="utf-8").lower()
    info = read_json(run_conversion("邮件结构 导出 JSON", [eml], out)[0])
    assert info["主题"] == "测试邮件" and info["附件"]

    # EML → MBOX → 拆分 EML
    mbox = run_conversion("多封 EML 合并为 MBOX", [eml, eml], out)[0]
    parts = run_conversion("MBOX 拆分为单封 EML", [mbox], out)
    assert len(parts) == 2, f"MBOX 拆分出 {len(parts)} 封"

    vcf = tmp / "联系人.vcf"
    vcf.write_text(
        "BEGIN:VCARD\nVERSION:3.0\nFN:王小明\nN:王;小明;;;\nTEL;TYPE=CELL:13800000000\n"
        "EMAIL:wxm@example.com\nORG:示例公司\nEND:VCARD\n",
        encoding="utf-8",
    )
    cards = read_json(run_conversion("vCard 联系人 转 CSV / JSON", [vcf], out, "json")[0])
    assert cards[0]["姓名"] == "王小明" and "13800000000" in cards[0]["电话"]
    contact_csv = run_conversion("vCard 联系人 转 CSV / JSON", [vcf], out, "csv")[0]
    contact_text = contact_csv.read_text(encoding="utf-8-sig")
    assert "王小明" in contact_text and "13800000000" in contact_text, contact_text
    ics = tmp / "日历.ics"
    ics.write_text(
        "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nDTSTART:20240101T100000Z\n"
        "DTEND:20240101T110000Z\nSUMMARY:周会\nLOCATION:会议室\n"
        "ATTENDEE:mailto:a@example.com\nEND:VEVENT\nEND:VCALENDAR\n",
        encoding="utf-8",
    )
    events = read_json(run_conversion("iCalendar 日历 转 CSV / JSON", [ics], out, "json")[0])
    assert events[0]["标题"] == "周会" and events[0]["开始"].startswith("2024-01-01")

    contacts_csv = tmp / "联系人表格.csv"
    contacts_csv.write_text("姓名,电话,邮箱,单位\n王小明,13800000000,wxm@example.com,示例公司\n", encoding="utf-8-sig")
    vcf_back = run_conversion("CSV / JSON 转 vCard", [contacts_csv], out)[0]
    vcf_text = vcf_back.read_text(encoding="utf-8")
    assert "BEGIN:VCARD" in vcf_text and "FN:王小明" in vcf_text and "13800000000" in vcf_text
    assert read_json(run_conversion("vCard 联系人 转 CSV / JSON", [vcf_back], out, "json")[0])[0]["姓名"] == "王小明"

    semicolon_contacts = tmp / "分号联系人.csv"
    semicolon_contacts.write_text("姓名;电话\n王小明;13800000000\n", encoding="utf-8-sig")
    semicolon_vcf = run_conversion("CSV / JSON 转 vCard", [semicolon_contacts], out)[0]
    assert "FN:王小明" in semicolon_vcf.read_text(encoding="utf-8")

    contacts_xlsx = run_conversion("CSV / TSV 转 Excel（直转）", [contacts_csv], out)[0]
    xlsx_vcf = run_conversion("CSV / JSON 转 vCard", [contacts_xlsx], out)[0]
    assert "FN:王小明" in xlsx_vcf.read_text(encoding="utf-8")

    calendar_csv = tmp / "日历表格.csv"
    calendar_csv.write_text(
        "开始,结束,标题,地点\n2024-01-01 10:00:00,2024-01-01 11:00:00,周会,会议室\n",
        encoding="utf-8-sig",
    )
    ics_back = run_conversion("CSV / JSON 转 iCalendar", [calendar_csv], out)[0]
    ics_text = ics_back.read_text(encoding="utf-8")
    assert "DTSTART:20240101T100000" in ics_text and "SUMMARY:周会" in ics_text
    assert read_json(run_conversion("iCalendar 日历 转 CSV / JSON", [ics_back], out, "json")[0])[0]["标题"] == "周会"


def _make_epub(path: Path):
    with zipfile.ZipFile(path, "w") as handle:
        handle.writestr("mimetype", "application/epub+zip")
        handle.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        handle.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>测试电子书</dc:title>'
            "<dc:creator>作者甲</dc:creator><dc:language>zh</dc:language></metadata>"
            '<manifest><item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        handle.writestr(
            "OEBPS/chapter1.xhtml",
            "<html><body><h1>第一章</h1><p>正文第一段。</p><p>正文第二段。</p>"
            "<ul><li>要点一</li></ul></body></html>",
        )


def test_ebook(tmp: Path):
    epub = tmp / "电子书.epub"
    _make_epub(epub)
    out = tmp / "电子书输出"
    text_out = run_conversion("电子书 转 文本 / Markdown / HTML", [epub], out, "md")[0]
    content = text_out.read_text(encoding="utf-8")
    assert "第一章" in content and "正文第一段" in content
    html_out = run_conversion("电子书 转 文本 / Markdown / HTML", [epub], out, "html")[0]
    assert "第一章" in html_out.read_text(encoding="utf-8")
    docx = run_conversion("电子书 转 Word", [epub], out)[0]
    assert docx.stat().st_size > 5000
    fb2 = tmp / "电子书.fb2"
    fb2.write_text(
        '<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        "<description><title-info><book-title>FB2 样本</book-title>"
        "<author><first-name>鲁</first-name><last-name>迅</last-name></author></title-info></description>"
        "<body><section><title><p>第一节</p></title><p>正文内容</p></section></body></FictionBook>",
        encoding="utf-8",
    )
    fb2_text = run_conversion("电子书 转 文本 / Markdown / HTML", [fb2], out, "txt")[0]
    assert "正文内容" in fb2_text.read_text(encoding="utf-8")

    md_source = tmp / "书稿.md"
    md_source.write_text("# 我的书\n\n第一段。\n\n## 第一章\n\n- 要点\n", encoding="utf-8")
    epub_from_md = run_conversion("文本 转 EPUB", [md_source], out)[0]
    with zipfile.ZipFile(epub_from_md) as handle:
        assert handle.namelist()[0] == "mimetype"
        assert handle.read("mimetype") == b"application/epub+zip"
    back_text = run_conversion("电子书 转 文本 / Markdown / HTML", [epub_from_md], out, "txt")[0]
    content = back_text.read_text(encoding="utf-8")
    assert "第一段" in content and "要点" in content


def test_geo(tmp: Path):
    geojson = tmp / "地理.geojson"
    geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [116.4, 39.9]},
                     "properties": {"name": "北京"}},
                    {"type": "Feature", "geometry": {"type": "LineString",
                     "coordinates": [[116.4, 39.9], [121.5, 31.2]]}, "properties": {"name": "路线"}},
                    {"type": "Feature", "geometry": {"type": "Polygon", "coordinates":
                     [[[116, 39], [117, 39], [117, 40], [116, 39]]]}, "properties": {"name": "区域"}},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out = tmp / "地理输出"
    kml = run_conversion("地理数据互转", [geojson], out, "kml")[0]
    back = read_json(run_conversion("地理数据互转", [kml], out, "geojson")[0])
    assert len(back["features"]) == 3, back
    gpx = run_conversion("地理数据互转", [geojson], out, "gpx")[0]
    gpx_back = read_json(run_conversion("地理数据互转", [gpx], out, "geojson")[0])
    assert gpx_back["features"], "GPX 往返为空"
    csv_out = run_conversion("地理数据 转 CSV", [geojson], out)[0]
    csv_back = run_conversion("地理数据互转", [csv_out], out, "geojson")[0]
    assert read_json(csv_back)["features"], "CSV 往返为空"


def test_db(tmp: Path):
    csv_file = tmp / "数据.csv"
    csv_file.write_text("姓名,年龄,城市\n张三,30,北京\n李四,25,上海\n", encoding="utf-8-sig")
    out = tmp / "数据库输出"
    sqlite_file = run_conversion("表格数据 转 数据库", [csv_file], out, "sqlite")[0]
    exported = run_conversion("数据库 转 CSV / JSON", [sqlite_file], out, "csv")[0]
    content = exported.read_text(encoding="utf-8-sig")
    assert "张三" in content and "30" in content
    dbf = run_conversion("表格数据 转 数据库", [csv_file], out, "dbf")[0]
    dbf_csv = run_conversion("数据库 转 CSV / JSON", [dbf], out, "csv")[0]
    dbf_text = dbf_csv.read_text(encoding="utf-8-sig")
    assert "张三" in dbf_text, dbf_text
    js = run_conversion("数据库 转 CSV / JSON", [sqlite_file], out, "json")[0]
    assert "数据" in read_json(js)


def test_binary(tmp: Path):
    png = make_png(tmp / "图片.png")
    jpg = tmp / "图片.jpg"
    from PIL import Image

    Image.open(png).save(jpg, quality=90)
    out = tmp / "结构输出"
    report = read_json(run_conversion("二进制结构解析", [png], out, "json")[0])
    assert report["格式"] == "PNG" and report["宽度"] == 64
    report = read_json(run_conversion("二进制结构解析", [jpg], out, "json")[0])
    assert report["格式"] == "JPEG" and report["高度"] == 48
    # 手写一个含 1 个包的 PCAP
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    packet_header = struct.pack("<IIII", 1700000000, 0, 16, 16)
    packet = b"\xff" * 16
    pcap = tmp / "抓包.pcap"
    pcap.write_bytes(header + packet_header + packet)
    report = read_json(run_conversion("二进制结构解析", [pcap], out, "json")[0])
    assert report["数据包总数"] == 1


def _make_dicom(path: Path):
    elements = []
    def add(group, element, vr, value):
        elements.append(struct.pack("<HH2sH", group, element, vr, len(value)) + value)

    add(0x0008, 0x0060, b"CS", b"CT")
    add(0x0028, 0x0002, b"US", struct.pack("<H", 1))
    add(0x0028, 0x0004, b"CS", b"MONOCHROME2")
    add(0x0028, 0x0010, b"US", struct.pack("<H", 8))
    add(0x0028, 0x0011, b"US", struct.pack("<H", 8))
    add(0x0028, 0x0100, b"US", struct.pack("<H", 8))
    add(0x0028, 0x0101, b"US", struct.pack("<H", 8))
    add(0x0028, 0x0103, b"US", struct.pack("<H", 0))
    add(0x0028, 0x1050, b"DS", b"128")
    add(0x0028, 0x1051, b"DS", b"256")
    pixels = bytes((index * 3) % 256 for index in range(64))
    elements.append(struct.pack("<HH2sHI", 0x7FE0, 0x0010, b"OB", 0, len(pixels)) + pixels)
    meta_ts = struct.pack("<HH2sH", 0x0002, 0x0010, b"UI", len(b"1.2.840.10008.1.2.1")) + b"1.2.840.10008.1.2.1"
    meta_group_len = 2 + 2 + 4 + len(b"1.2.840.10008.1.2.1")
    meta = struct.pack("<HH2sHI", 0x0002, 0x0000, b"UL", 4, meta_group_len) + meta_ts
    path.write_bytes(b"\x00" * 128 + b"DICM" + meta + b"".join(elements))


def test_dicom(tmp: Path):
    dcm = tmp / "影像.dcm"
    _make_dicom(dcm)
    out = tmp / "影像输出"
    png = run_conversion("DICOM 转 图片", [dcm], out, "png")[0]
    from PIL import Image

    with Image.open(png) as image:
        assert image.size == (8, 8)
    info = read_json(run_conversion("DICOM 信息 导出", [dcm], out)[0])
    assert info["设备类型"] == "CT"

    frames = [
        struct.pack("<HH2sH", 0x0028, 0x0002, b"US", 2) + struct.pack("<H", 1),
        struct.pack("<HH2sH", 0x0028, 0x0004, b"CS", 11) + b"MONOCHROME2",
        struct.pack("<HH2sH", 0x0028, 0x0008, b"IS", 2) + b"2 ",
        struct.pack("<HH2sH", 0x0028, 0x0010, b"US", 2) + struct.pack("<H", 8),
        struct.pack("<HH2sH", 0x0028, 0x0011, b"US", 2) + struct.pack("<H", 8),
        struct.pack("<HH2sH", 0x0028, 0x0100, b"US", 2) + struct.pack("<H", 8),
        struct.pack("<HH2sHI", 0x7FE0, 0x0010, b"OB", 0, 128) + bytes(range(128)),
    ]
    multi = tmp / "多帧.dcm"
    multi.write_bytes(b"\x00" * 128 + b"DICM" + b"".join(frames))
    gif = run_conversion("DICOM 多帧 转 GIF", [multi], out)[0]
    with Image.open(gif) as animation:
        assert getattr(animation, "n_frames", 1) == 2


def test_outline(tmp: Path):
    opml = tmp / "大纲.opml"
    opml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><opml version="2.0"><head><title>项目计划</title></head>'
        '<body><outline text="第一阶段"><outline text="调研"/><outline text="原型"><outline text="原型细节"/></outline></outline>'
        '<outline text="第二阶段"/></body></opml>',
        encoding="utf-8",
    )
    out = tmp / "大纲输出"
    md = run_conversion("大纲 / 思维导图互转", [opml], out, "md")[0]
    assert "原型细节" in md.read_text(encoding="utf-8")
    back = run_conversion("大纲 / 思维导图互转", [md], out, "opml")[0]
    content = back.read_text(encoding="utf-8")
    assert "第一阶段" in content and "原型细节" in content
    mm = run_conversion("大纲 / 思维导图互转", [opml], out, "mm")[0]
    assert "第二阶段" in mm.read_text(encoding="utf-8")
    txt = run_conversion("大纲 转 纯文本", [mm], out)[0]
    assert "原型细节" in txt.read_text(encoding="utf-8")


def test_extras(tmp: Path):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["名称", "数量", "备注"])
    sheet.append(["苹果", 3, "红|甜"])
    sheet.append(["香蕉", 5, '含"引号"'])
    xlsx = tmp / "表格.xlsx"
    workbook.save(xlsx)
    out = tmp / "表格输出"
    html_file = run_conversion("Excel / CSV 转 网页 / Markdown / TSV", [xlsx], out, "html")[0]
    assert "<table>" in html_file.read_text(encoding="utf-8")
    md_file = run_conversion("Excel / CSV 转 网页 / Markdown / TSV", [xlsx], out, "md")[0]
    assert "苹果" in md_file.read_text(encoding="utf-8")
    tsv_file = run_conversion("Excel / CSV 转 网页 / Markdown / TSV", [xlsx], out, "tsv")[0]
    assert "\t" in tsv_file.read_text(encoding="utf-8-sig")

    markdown_file = tmp / "说明.md"
    markdown_file.write_text("# 标题\n\n- 列表项\n\n**加粗** 内容\n", encoding="utf-8")
    html_out = run_conversion("Markdown / HTML 互转", [markdown_file], out, "html")[0]
    assert "<h1>" in html_out.read_text(encoding="utf-8")
    back_md = run_conversion("Markdown / HTML 互转", [html_out], out, "md")[0]
    assert "加粗" in back_md.read_text(encoding="utf-8")

    html_source = tmp / "页面.html"
    html_source.write_text(
        '<h1>标题</h1><p>一段<strong>加粗</strong>和<a href="https://example.test">链接</a></p>'
        "<ul><li>第一项</li></ul>",
        encoding="utf-8",
    )
    html_md = run_conversion("Markdown / HTML 互转", [html_source], out, "md")[0].read_text(encoding="utf-8")
    assert "# 标题" in html_md and "**加粗**" in html_md
    assert "[链接](https://example.test)" in html_md and "- 第一项" in html_md, html_md

    image = make_png(tmp / "图标源.png", size=(256, 256))
    ico = run_conversion("图片 转 多尺寸 ICO", [image], out)[0]
    from PIL import Image

    with Image.open(ico) as icon:
        assert max(icon.size) >= 256
    tiff = run_conversion("多张图片 合成多页 TIFF", [image, image], out)[0]
    with Image.open(tiff) as pages:
        assert getattr(pages, "n_frames", 1) == 2
    split_pages = run_conversion("多页 TIFF 拆分为图片", [tiff], out, "png")
    assert len(split_pages) == 2, split_pages

    csv_source = tmp / "表格数据.csv"
    csv_source.write_text("名称,数量\n苹果,3\n香蕉,5\n", encoding="utf-8-sig")
    xlsx_out = run_conversion("CSV / TSV 转 Excel（直转）", [csv_source], out)[0]
    from openpyxl import load_workbook

    workbook = load_workbook(xlsx_out, read_only=True)
    values = list(workbook.active.values)
    workbook.close()
    assert values[1][1] == 3, values
    csv_from_xlsx = run_conversion("XLSX 转 CSV / TSV（直转）", [xlsx_out], out, "csv")[0]
    assert "苹果" in csv_from_xlsx.read_text(encoding="utf-8-sig")

    svg = tmp / "图表.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">'
        '<rect width="400" height="200" fill="white"/>'
        '<rect x="20" y="80" width="80" height="100" fill="#3b82f6"/>'
        '<circle cx="300" cy="100" r="60" fill="#f59e0b"/>'
        '<text x="20" y="40" font-size="28" fill="#111">Sales</text></svg>',
        encoding="utf-8",
    )
    svg_png = run_conversion("图片格式互转", [svg], out, "png")[0]
    assert svg_png.stat().st_size > 1000
    svg_pdf = run_conversion("SVG 转 PDF（矢量）", [svg], out)[0]
    assert svg_pdf.stat().st_size > 500
    svg_ico = run_conversion("图片 转 多尺寸 ICO", [svg], out)[0]
    assert svg_ico.stat().st_size > 1000


def test_docs(tmp: Path):
    from docx import Document

    source = tmp / "文档.docx"
    document = Document()
    document.add_heading("项目说明", level=1)
    paragraph = document.add_paragraph("这是 ")
    paragraph.add_run("加粗").bold = True
    paragraph.add_run(" 内容。")
    document.add_paragraph("第一项", style="List Bullet")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "名称"
    table.cell(0, 1).text = "数量"
    table.cell(1, 0).text = "苹果"
    table.cell(1, 1).text = "3"
    document.save(source)

    out = tmp / "文本输出"
    markdown = run_conversion("Word(.docx) 转 Markdown / 纯文本", [source], out, "md")[0]
    content = markdown.read_text(encoding="utf-8")
    assert "# 项目说明" in content and "**加粗**" in content, content
    assert "- 第一项" in content and "| 苹果 | 3 |" in content, content
    html = run_conversion("Word(.docx) 转 Markdown / 纯文本", [source], out, "html")[0]
    html_text = html.read_text(encoding="utf-8")
    assert "<h1>" in html_text and "<table>" in html_text and "苹果" in html_text

    pdf = make_text_pdf(tmp / "文本.pdf", "Hello PDF 123")
    pdf_markdown = run_conversion("PDF 转 Markdown / HTML", [pdf], out, "md")[0]
    assert "Hello PDF 123" in pdf_markdown.read_text(encoding="utf-8")
    pdf_html = run_conversion("PDF 转 Markdown / HTML", [pdf], out, "html")[0]
    assert "Hello PDF 123" in pdf_html.read_text(encoding="utf-8")

    html_source = tmp / "页面.html"
    html_source.write_text(
        "<html><body><h1>网页标题</h1><p>网页正文</p></body></html>",
        encoding="utf-8",
    )
    # 「文本 转 PDF」是批处理回调型，run_batch 只负责进度，不回收输出路径；
    # 这里直接用 run() 拿到生成的文件。
    html_conversion = next(item for item in CONVERSIONS if item.label == "文本 转 PDF")
    html_outputs = html_conversion.run([html_source], out)
    assert html_outputs and html_outputs[0].stat().st_size > 500


def test_video_subtitles(tmp: Path):
    from converters_legacy import find_ffmpeg

    try:
        ffmpeg = find_ffmpeg()
    except Exception:  # noqa: BLE001
        raise SkipTest("没有 FFmpeg")
    import subprocess

    srt = tmp / "内嵌.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,500\n测试内嵌字幕\n", encoding="utf-8")
    video = tmp / "带字幕.mkv"
    result = subprocess.run(
        [
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=5",
            "-i", str(srt), "-map", "0:v", "-map", "1:s",
            "-c:v", "libopenh264", "-c:s", "srt", "-shortest", str(video),
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        raise SkipTest("FFmpeg 构建不支持封装字幕")
    extracted = run_conversion("视频 提取内嵌字幕", [video], tmp / "字幕输出", "srt")[0]
    assert "测试内嵌字幕" in extracted.read_text(encoding="utf-8")


def test_registry_smoke(tmp: Path):
    """确认所有新增条目都出现在界面的「源 → 目标」下拉里。"""
    import converters

    labels = {item.label for item in converters.CONVERSIONS}
    required = {
        "字幕格式互转", "压缩包格式互转", "字体格式互转", "3D 模型互转",
        "邮件 转 文本 / HTML", "电子书 转 文本 / Markdown / HTML",
        "地理数据互转", "数据库 转 CSV / JSON", "二进制结构解析",
        "DICOM 转 图片", "大纲 / 思维导图互转", "配置 / 序列化互转",
    }
    missing = required - labels
    assert not missing, f"缺少注册项：{missing}"
    srcs = converters.categories_src()
    for category in ("字幕", "压缩包", "字体", "3D模型", "邮件", "电子书", "地理数据", "数据库", "二进制分析", "医学影像", "大纲"):
        assert category in srcs, f"源格式下拉缺少 {category}"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="fc-ext-test-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "中文测试目录"
        root.mkdir()
        checks = [
            ("字幕", test_subtitles),
            ("配置/序列化", test_serial),
            ("压缩包", test_archives),
            ("字体", test_fonts),
            ("3D 模型", test_mesh),
            ("邮件/联系人/日历", test_mail),
            ("电子书", test_ebook),
            ("地理数据", test_geo),
            ("数据库", test_db),
            ("二进制分析", test_binary),
            ("DICOM", test_dicom),
            ("大纲", test_outline),
            ("表格/文本/图片补充", test_extras),
            ("文档文本化", test_docs),
            ("视频字幕", test_video_subtitles),
            ("注册表", test_registry_smoke),
        ]
        for name, func in checks:
            work = root / name.replace("/", "-")
            work.mkdir(exist_ok=True)
            check(name, lambda f=func, w=work: f(w))
    failed = [item for item in RESULTS if not item[1]]
    for name, ok, detail in RESULTS:
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}" + (f"  {detail}" if detail else ""))
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
