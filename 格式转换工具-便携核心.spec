# -*- mode: python ; coding: utf-8 -*-
"""单文件便携版的内核构建（onedir）。

与 onefile 版相比，启动时不需要把几十 MB 运行时解压到临时目录；
文件会被便携启动器一次性解到缓存，后续启动只需 2～3 秒。
"""
import os

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.hooks import collect_data_files

datas = []
binaries = []
hiddenimports = []

for _name in ('fccli.exe', 'pdfium.dll'):
    _path = os.path.join('bin', _name)
    if os.path.exists(_path):
        binaries.append((_path, 'bin'))
datas += collect_data_files('pdfminer')
datas += collect_data_files('pdfplumber')
datas += collect_data_files('ttkbootstrap')

EXCLUDES = [
    'cv2', 'numpy', 'fitz', 'pymupdf', 'pymupdf_fonts', 'pdf2docx',
    'IPython', 'jedi', 'parso', 'pygments', 'traitlets', 'wcwidth',
    'matplotlib', 'pandas', 'scipy', 'sympy',
    'requests', 'urllib3', 'certifi', 'idna',
    'lib2to3', 'pydoc_data', 'tkinter.test', 'test', 'pytest', '_pytest',
    'nbformat', 'nbconvert', 'notebook', 'jupyter', 'jupyter_client',
    'jupyter_core', 'zmq', 'tornado', 'ipyparallel',
]

for package in (
    'pypdfium2', 'tkinterdnd2', 'pillow_heif', 'yaml', 'pypdf',
    'fontTools', 'brotli', 'py7zr', 'markdown', 'lxml', 'docx',
    'svglib', 'reportlab',
):
    tmp_ret = collect_all(package)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

hiddenimports += [
    'pyzstd', 'pybcj', 'pyppmd', 'inflate64', 'multivolumefile',
    'pycryptodomex', 'Cryptodome',
    'fontTools.ttLib', 'fontTools.ttLib.woff2', 'fontTools.pens',
    'reportlab.graphics.renderPDF', 'reportlab.pdfbase.ttfonts',
    'svglib.fonts', 'svglib.svglib',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='format-converter',
    icon='app_icon.ico',
    manifest='dpi_aware.manifest',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='app',
)
