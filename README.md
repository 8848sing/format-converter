# Format Converter

**A zero-setup batch format converter for Windows.** Images, PDF, Office documents, audio/video and structured data all live in one window. Drag files in, pick a direction, hit Start — no ads, no accounts, no network calls.

> **Since v1.6.0 the conversion core is C++17** (`cpp/`, CMake). Python/Tkinter now only handles the UI, queue and progress; desktop calls `bin/fccli.exe`, and Android reuses the same core through JNI. A pure-Python fallback remains in `converters_legacy.py`.

[English](README.md) | [简体中文](README.zh-CN.md)

[![CI](https://github.com/8848sing/format-converter/actions/workflows/ci.yml/badge.svg)](https://github.com/8848sing/format-converter/actions/workflows/ci.yml)
![platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0078D4)
![cpp](https://img.shields.io/badge/C%2B%2B-17-00599C)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB)
![license](https://img.shields.io/badge/license-MIT-green)

![Screenshot](docs/screenshot.png)

> Format Converter is a portable Windows batch conversion toolbox built with Tkinter — 71 conversion modes across 21 format families: images, PDF, Office documents, audio/video, structured data, subtitles, archives, fonts, 3D meshes, email, e-books, geo data, databases, binary inspection, DICOM and outlines. No ads, no accounts, no telemetry.

## Why this one

- **One entry point, 71 conversion modes across 21 categories.** Stop hunting for a different online tool every time you need a format.
- **Truly batch.** Drop a whole folder in: every file is processed independently, a single failure never aborts the batch, and pure-Python paths (images, subtitles, fonts, data) run in parallel up to the worker count configured in Settings.
- **Cancellable and non-destructive.** Stop the remaining queue at any time; colliding output names get `_1`, `_2` suffixes, and source files are never touched.
- **Fully local.** Every conversion happens on your machine — no uploads, no network, no data collection.
- **Single-file portable.** Releases pack FFmpeg, LibreOffice and every converter into one exe; the first run unpacks them to a local cache (about 1.7 GB), later launches take 1–3 seconds. No `tools/` folder and no installation required.
- **Photos stay upright.** EXIF orientation is applied automatically, so phone shots never come out sideways or upside down.

## What it converts

| Category | Input | Capabilities |
| --- | --- | --- |
| Image | JPG, PNG, WebP, AVIF, HEIC/HEIF, ICO, TIFF, BMP, GIF, TGA, PPM, PCX, SVG | Convert between formats, one image per PDF, merge several into one PDF, looping GIFs, multi-size ICO, multi-page TIFF merge/split, SVG raster or vector PDF |
| PDF | PDF | To images (one per page), editable Word, Excel, PowerPoint, plain text, Markdown/HTML (direct), merge, split per page, rotate, compress content streams |
| Word | DOC, DOCX, RTF, ODT | To PDF, to images, to plain text, DOCX direct to Markdown/HTML/TXT, convert among doc/docx/odt/rtf |
| Excel | XLS, XLSX, ODS, CSV, TSV | To PDF, to images; convert among xlsx/xls/ods/csv; to JSON; CSV/TSV straight to XLSX and XLSX straight to CSV/TSV |
| PowerPoint | PPT, PPTX, ODP | To PDF, to images; convert among pptx/ppt/odp |
| Text | TXT, Markdown, HTML | To PDF, to Word (HTML included); Markdown ↔ HTML; Markdown/HTML/TXT → EPUB |
| Audio | MP3, WAV, FLAC, M4A, M4B, AAC, OGG, OPUS, WMA, AIFF, AMR, APE, WV | Output MP3 / WAV / FLAC / M4A / AAC / OGG / OPUS / WMA |
| Video | MP4, M4V, MKV, MOV, WebM, AVI, WMV, FLV, TS, MTS, M2TS, 3GP, OGV, MXF, VOB | Output MP4 / MKV / MOV / WebM / AVI / WMV / GIF, extract audio, export frames, extract embedded subtitles |
| Data | JSON, JSONL, YAML, TOML, INI, Properties, XML, CSV, TSV, MessagePack, CBOR, plist, XLSX | Convert among all, flatten into Excel, tables to JSON, JSON Lines, generate vCard/iCalendar |
| Subtitles | SRT, VTT, ASS/SSA, TTML/DFXP, SBV, MicroDVD, LRC, SMI | Convert subtitle formats, export plain text, extract embedded subtitles from video |
| Archives | ZIP, TAR, TAR.GZ, TAR.BZ2, TAR.XZ, 7Z, GZ | Repack between archive formats, export a JSON/CSV listing |
| Fonts | TTF, OTF, WOFF, WOFF2, TTC | Convert font containers, export font metadata as JSON |
| 3D models | OBJ, STL, PLY, glTF, GLB | Mesh interconversion (objects merged, node transforms applied) |
| Email | EML, MBOX | To TXT/HTML/JSON, split MBOX into EML, merge EML into MBOX |
| Contacts / Calendar | vCard (.vcf), iCalendar (.ics) | Export to CSV/JSON, and generate vCard/iCalendar from CSV/JSON |
| E-books | EPUB, FB2 | To TXT / Markdown / HTML / Word; Markdown/HTML/TXT can generate EPUB |
| Geo data | GeoJSON, KML, GPX | Interconversion, CSV export with WKT column |
| Databases | DBF, SQLite | Export CSV/JSON; write CSV/JSON/DBF into SQLite or DBF |
| Binary inspector | MP4/MOV, JPEG, PNG, FLAC, PCAP | Structure tree as JSON/YAML (box tree, EXIF, metadata, packet stats) |
| Medical imaging | DICOM | To PNG/JPG (windowing, rescale), multi-frame to GIF, metadata as JSON |
| Outlines | OPML, FreeMind | Interconvert with Markdown outlines, export plain text |

The full registry is `CONVERSIONS` in [`converters_legacy.py`](converters_legacy.py) plus [`format_ext/registry.py`](format_ext/registry.py) — 71 entries.

## Quick start

### Option 1: download a release

Grab the latest Windows package (`format-converter-vX.Y.Z-win-x64.exe`) from the [Releases](../../releases) page and double-click it. On first launch SmartScreen may warn about an "unknown publisher" because the project has no publicly trusted code-signing certificate — choose "More info → Run anyway". See [`docs/CODE-SIGNING.md`](docs/CODE-SIGNING.md) for signing options, free OSS eligibility, and the signing script.

### Option 2: run from source

```powershell
git clone https://github.com/8848sing/format-converter.git
cd format-converter
python -m pip install -r requirements.txt
python main.py
```

Requires Windows 10/11 and Python 3.11 or 3.12 (`pdf2docx` usually lags behind new Python releases).

### Option 3: build the C++ core (recommended)

Requirements: CMake 3.20+ and a C++17 compiler (MSVC 2022 / MinGW-w64). PDFium is a prebuilt package:

```powershell
# extract pdfium-win-x64.tgz into cpp/third_party/pdfium-win first
cmake -S cpp -B cpp/build -G "Visual Studio 17 2022" -A x64 `
  -DFC_PDFIUM_DIR="$PWD/cpp/third_party/pdfium-win"
cmake --build cpp/build --config Release
```

`bin/fccli.exe` and `bin/pdfium.dll` are copied automatically and the Python UI will use them.
See [`cpp/README.zh-CN.md`](cpp/README.zh-CN.md) for the full build, CLI, C API and feature matrix.

### Self-test

```powershell
python main.py --self-test
```

Runs the C++ core's basic `fccli self-test` (image/PDF/data smoke plus LibreOffice/FFmpeg detection) when available, falling back to the Python suite: 16 base checks plus 29 v1.9 extension checks (subtitles, serialization, archives, fonts, 3D, email, e-books, geo, databases, binary inspection, DICOM, outlines, tables, ICO, JSON Lines, TIFF splitting, CSV/XLSX direct, DOCX/PDF text extraction, EPUB generation, SVG). The result is written to `self-test-result.json`. Without `tools/`, the Office and FFmpeg entries are reported as failures.

## About `tools/`

Office and audio/video conversion depend on two external programs that are far too large for version control (about 1.06 GB combined). Place them yourself:

```text
tools/
├─ FFmpeg/ffmpeg.exe
└─ LibreOffice/program/soffice.exe
```

- FFmpeg: download an LGPL build from [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) and extract it into `tools/FFmpeg/`.
- LibreOffice: [LibreOffice Portable](https://www.libreoffice.org/download/portable-versions/) works; extract it into `tools/LibreOffice/`.

Alternatively create `settings.json` next to the executable and point at existing installs:

```json
{
  "ffmpeg": "tools/FFmpeg/ffmpeg.exe",
  "soffice": "C:/Program Files/LibreOffice/program/soffice.exe"
}
```

Sources, versions, SHA-256 hashes and the verification steps are in [`THIRD_PARTY_SECURITY.md`](THIRD_PARTY_SECURITY.md).

## Building

### Folder build (exe + tools/)

```powershell
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --clean --noconfirm 格式转换工具.spec
```

The artifact is `dist/格式转换工具.exe` and needs `tools/FFmpeg` plus `tools/LibreOffice` beside it. The spec disables UPX to reduce antivirus false positives.

### Single-file build (all tools embedded, recommended for distribution)

A C# launcher plus a payload zip containing the onedir core, FFmpeg and LibreOffice. The first run unpacks the payload to `%LOCALAPPDATA%\FormatConverter\runtime-<digest>\`; later launches take 1–3 seconds.

```powershell
# 1) onedir core (fast startup, no per-launch runtime extraction)
python -m PyInstaller --clean --noconfirm 格式转换工具-便携核心.spec

# 2) compile the C# launcher with the built-in csc.exe
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" `
  /nologo /target:winexe /codepage:65001 /out:build\portable\launcher.exe `
  /reference:"$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\System.Windows.Forms.dll" `
  /reference:"$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\System.Drawing.dll" `
  /reference:"$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\System.IO.Compression.dll" `
  /reference:"$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\System.IO.Compression.FileSystem.dll" `
  portable_launcher.cs

# 3) build the payload and append it
python build_portable.py --core dist\app --tools <tools dir> --out dist\format-converter-portable.exe
```

The result is about 675 MB; `FC_RUNTIME_DIR` can move the unpack cache to another drive. `build/`, `dist/` and `*.exe` are git-ignored — ship builds through GitHub Releases.

## Project layout

```text
├─ main.py                  # entry point: high-DPI, --version, --self-test
├─ ui/                      # Tkinter / ttkbootstrap UI package (theme / widgets / dialogs / app)
├─ converters.py            # registry + C++ bridge (C++ first, Python fallback)
├─ converters_legacy.py     # original pure-Python implementation (fallback)
├─ format_ext/              # v1.9 formats: subtitles/archives/fonts/3D/mail/ebooks/geo/db/binary/DICOM/outline
├─ cpp_bridge.py            # invokes bin/fccli.exe and parses JSON events
├─ cpp/                     # C++17 core: CMake, PDFium, libwebp, yaml-cpp
│  ├─ src/                  # image/PDF/Office/media/data implementations
│  ├─ include/fc/core.h     # stable C API (JNI/ctypes)
│  ├─ android/              # Android JNI + Gradle shell
│  └─ README.zh-CN.md       # C++ build and feature matrix
├─ bin/                     # fccli.exe + pdfium.dll (build output, git-ignored)
├─ version.py               # single source of truth for the version string
├─ self_test.py             # C++-first full-feature self-test
├─ tests/test_registry.py   # registry structure test (no third-party deps)
├─ tests/test_ext.py        # end-to-end extension tests (16 groups)
├─ docs/screenshot.png      # UI screenshot
├─ tools/                   # LibreOffice / FFmpeg, git-ignored (bundled into the single-file build)
├─ portable_launcher.cs     # C# launcher for the single-file build (.NET Framework 4.x)
├─ build_portable.py        # payload builder + single-file assembler
├─ 格式转换工具-便携核心.spec # onedir core spec
├─ 格式转换工具.spec         # onefile folder-build spec
└─ requirements.txt
```

## Design notes

- Conversion logic is isolated from the UI: `converters.py` only uses the standard library plus lazily imported third-party packages, so startup never loads heavy dependencies.
- One error type: failures raise `ConvertError`, the UI catches it per file, and a single bad file never aborts the batch.
- Bounded concurrency: 2–4 worker threads per task type (image batches scale to the logical CPU count, up to 16), with at most 2× the tasks queued ahead, so tens of thousands of files don't exhaust memory.
- Output reservations: a lock registers allocated filenames during parallel conversion, so two workers can never write the same path.
- External programs are always invoked with argument arrays, never through a shell, so filenames are never interpreted as commands.

## Changelog

### v1.9.0 (desktop)

- **21 format families, 71 conversion modes.** Thirteen new categories — subtitles, archives, fonts, 3D models, email, contacts, calendar, e-books, geo data, databases, binary inspection, DICOM and outlines — all implemented in C/C++/Python with no new external engine.
- Subtitles SRT/VTT/ASS/TTML/SBV/MicroDVD/LRC; serialization across JSON/YAML/TOML/INI/Properties/XML/CSV/TSV/MessagePack/CBOR/plist; archive repacking for ZIP/TAR/GZ/BZ2/XZ/7Z.
- Fonts (fontTools), OBJ/STL/PLY/glTF/GLB meshes, EPUB/FB2 e-books, EML/MBOX mail, vCard/iCalendar, GeoJSON/KML/GPX, DBF/SQLite, MP4/JPEG/PNG/FLAC/PCAP structure inspection, DICOM→PNG/JPG, OPML/FreeMind/Markdown outlines.
- Per-file Python conversions now honour the configured worker count (up to 16) while keeping the same per-file callbacks and partial-failure semantics.
- Security update (2026-12-13): Pillow 13.0.0, pillow-heif 1.9.0, brotli/brotlicffi 1.2.1, pypdf 6.21.4 and ttkbootstrap 2.2.8 replace versions with known decoder/parser issues; the single-file hash was regenerated.
- Single-file portable release: a C# launcher plus payload.zip packs FFmpeg, LibreOffice and the onedir core into one ~675 MB exe. The first run unpacks to a local cache (~1.7 GB, with a progress window); later launches take 1–3 seconds and no `tools/` folder is needed. `FC_RUNTIME_DIR` moves the cache.
- SVG support: SVG can feed any image conversion (PNG/JPG/WebP/ICO/multi-page TIFF) or produce vector PDF. Implemented with svglib + reportlab → vector PDF → pypdfium2 raster, so no cairo/Inkscape needed; CJK text in SVG switches to the system Heiti font.
- HTML joins the text category: HTML → PDF / Word uses the existing LibreOffice path.
- Document extraction: PDF → Markdown/HTML/TXT via pdfplumber and DOCX → Markdown/HTML/TXT via python-docx, both without LibreOffice.
- Markdown/HTML/TXT → EPUB 3 generation, completing the e-book direction.
- Multi-frame DICOM → animated GIF; XLSX → CSV/TSV direct export; CSV delimiter sniffing (comma/semicolon/tab/pipe); XLSX input for contacts and calendars; Ctrl+Enter starts a conversion.
- Quality (10–100) and DPI sliders now really affect the Python engine's output (images and PDF/Office rendering); JPEG saving retries without libjpeg `optimize` when a high-entropy photo triggers the known encoder error.
- High-frequency extras: embedded-subtitle extraction from video (SRT/VTT/ASS), multi-page TIFF splitting, SMI subtitle input, JSON Lines, and CSV/TSV → XLSX without LibreOffice.
- Contacts and calendars are now bidirectional: CSV/JSON can generate vCard and iCalendar as well as export them.
- More input formats: images (.jfif/.jpe/.dib/.pcx), audio (.m4b/.ape/.wv), video (.ogv/.mxf/.vob).
- Archive extraction is guarded (200k entries / 50 GB) and gzip listings read the trailer size instead of decompressing the whole file.
- UI: nine category chips (images, Office, PDF, audio/video, data, text, subtitles, archives, fonts); the rest live in the source dropdown. Help text covers all 21 categories.
- Self-test grows by 16 extension checks so a packaged exe can prove its bundled dependencies work.

### Unreleased (fixes and tuning on main)

- **Fixed: audio/video conversion froze from the GUI.** Child processes inherited `fccli`'s stdin (a pipe that stays open), so FFmpeg blocked waiting for input: no progress, 0% CPU, 0-byte output, until the 30-minute timeout. Child stdin now goes to NUL and FFmpeg gets `-nostdin`; 20 s of 1080p now takes 2.8 s (MP4), 2.9 s (MKV) and 0.3 s (MP3 extraction).
- **Hardware video encoding**: MP4/MKV/MOV output probes `ffmpeg -encoders` and uses `h264_nvenc` (`-cq 28 -maxrate 16M`) when available — 1080p30 went from 6.4 s to 2.7 s with better SSIM (0.993 vs 0.982); falls back to `libopenh264` if NVENC cannot initialize.
- **Image concurrency fills the CPU**: automatic worker count raised from a hard cap of 8 to the logical thread count (max 16).
- **Window sizes itself to the work area**: uses the Windows work area (minus the taskbar) instead of dividing the screen size by the scale factor, so a 2560×1440 display at 150% no longer opens a 1678×959 window; restored geometry is clamped back on screen.
- **Drop-zone copy no longer clipped**: the card grew to fit all four lines of text.

### v1.8.0 (desktop)

- **UI rebuilt narrow**: the window now defaults to 980×720 (min 860×600) instead of 1400×940, and the layout follows a three-step flow — "① add files → ② pick target format → ③ convert" — so the whole workflow fits on one screen.
- **Always-visible log**: the sash and the "expand log" toggle are gone; the log is permanently docked at the bottom with auto-scroll, no paging or expanding needed. "Copy all" and "clear log" remain.
- **Simplified queue table** to four columns (name / status / type / size); double-clicking a row still opens the file's folder.
- Restored geometries from older wide builds are clamped back to the narrow size range.

### v1.7.0 (desktop)

- **One process per batch**: a whole batch goes to a single `fccli` process that runs the files concurrently; 40 small images dropped from 0.80 s to 0.22 s.
- **Real cancellation**: `fccli convert --job-line -` accepts a cancel command on stdin and stops between files, leaving no `.part` leftovers.
- **Leaner build**: dropped the OpenCV / PyMuPDF / pdf2docx stack that only the Python fallback used — the EXE went from **127.6 MB to 56.5 MB**, startup about 25% faster.
- **AVIF works**: when the system has no AVIF encoder, it falls back to `tools/FFmpeg` (libsvtav1); the quality slider applies too.
- **Sturdier Office**: child process trees are hosted in a Windows job object, so a timeout kills the whole tree (no orphaned `soffice.bin` blocking later conversions); per-file timeout trimmed to 120 s.
- **Word-to-text uses the built-in extractor by default**: `.docx` goes through `docx_text` (0.14 s), `.doc`/`.rtf`/`.odt` still use LibreOffice with automatic fallback; switchable in Settings.
- **UI**: per-file status column, image quality slider, render DPI, worker count, one-click retry of failed files, queue keyword filter, engine badge, settings dialog, remembered preferences, collapsible log, completion beep; window no longer overflows the screen on HiDPI.
- **Packaging**: the EXE declares per-monitor v2 DPI awareness, so the UI is no longer blurry at 125%/150% scaling.
- Added `sync_version.py` (one command for the three version locations) and `settings_store.py` (atomic `settings.json` access).

### v1.6.0

- **C++17 core migration**: added `cpp/`, `fccli.exe`, `fccore.dll` and a stable C API; images, PDF, Office, audio/video and data conversions are dispatched by C++.
- **Android groundwork**: `cpp/android/` JNI bridge, Java UI and Gradle project; first Android scope covers images, PDF and data.
- The Python UI is now "C++ first, Python fallback"; `converters_legacy.py` keeps the old implementation.
- Vendored stb, libwebp, PDFium, yaml-cpp, miniz, tinyxml2 and gif.h; Office/FFmpeg still reuse `tools/`.
- Fixed Windows narrow-string path handling for Chinese/spaced paths; outputs use atomic `.part` writes.
- Self-test prefers `fccli self-test`; PyInstaller bundles `bin/fccli.exe` and `bin/pdfium.dll`.

### v1.5.0

- Image batch conversion now scales to CPU cores (up to 8 workers), for higher throughput on multi-core machines.
- WebP switched to a faster encoder preset: roughly 40% faster at about the same file size.
- PNG dropped the low-yield exhaustive compression search: about twice as fast.
- Phone photos now apply EXIF orientation automatically — no more sideways or inverted output.
- PDF-to-text now uses pypdfium2's native extraction, noticeably faster on large documents, with automatic fallback to pdfplumber.
- Added an "Open folder" button next to the output location; double-clicking a queue item opens its folder.
- Fixed: empty Office output files were counted as successes; batch-level failures left the progress bar stuck and success/failure counts mismatched.
- Fixed: image-to-PDF and PDF merge did not release file handles promptly; memory peak is now lower for large batches.

## Known limitations

- **PDF to Word / Excel** uses the native C++ implementation: it extracts the text layer into DOCX/XLSX; layout and table fidelity is lower than `pdf2docx`, and scanned documents need OCR first.
- PDF to PowerPoint is a "page images" conversion — the text is not editable.
- PDF compression rewrites the document structure; embedded high-resolution images are not re-encoded.
- **AVIF encoding** depends on a system WIC codec; Windows usually does not ship one, so the app asks you to use PNG/WebP. HEIC/AVIF **decoding** also depends on the system extension; TIFF/ICO use WIC.
- Without `tools/` in the package, Office and audio/video conversion report that LibreOffice / FFmpeg cannot be found.
- Android v1 does not support Office or audio/video yet (requires additional LibreOffice/FFmpeg integration); image input covers JPEG/PNG/WebP/BMP/GIF/TGA/PPM/ICO, while HEIC/TIFF/AVIF still need an Android Bitmap decoder bridge.
- There is no commercial code-signing certificate, so SmartScreen may warn about an unknown publisher.
- The application UI is currently in Chinese only; the documentation here is bilingual.
- **New format limits**: e-books support EPUB/FB2 only (MOBI/AZW3 need an external decoder); outlines support OPML/FreeMind/Markdown (export XMind to OPML first); DICOM handles uncompressed transfer syntaxes and reports compressed JPEG/RLE clearly; DBF field names must be ASCII (data keeps its original text); TTF/OTF conversion only changes the container, not the CFF↔TrueType outlines; archive conversion repacks files and does not preserve encryption, ACLs or symlinks.

## Android

The C++ core ships with a JNI bridge and a Java shell under [`cpp/android/`](cpp/android/README.zh-CN.md).
The first version covers images, PDF and data conversions; Office/audio-video will follow with FFmpeg and a document engine.
Building requires Android Studio, NDK 27 and the prebuilt PDFium Android packages.

## Contributing

Issues and pull requests are welcome — please read [`CONTRIBUTING.md`](CONTRIBUTING.md) first. CI runs Ruff, a compile check and the registry tests.

## License

Released under the [MIT License](LICENSE). The bundled FFmpeg is an LGPL build and LibreOffice is MPL 2.0; each follows its own license — see [`THIRD_PARTY_SECURITY.md`](THIRD_PARTY_SECURITY.md).