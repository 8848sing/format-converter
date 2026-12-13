# -*- coding: utf-8 -*-
"""启动 USB 里的新 exe，等窗口出现后截一张效果图。"""
import ctypes
import subprocess
import time
from ctypes import wintypes

from PIL import ImageGrab

EXE = r"F:\Desktop\format-converter-USB\format-converter.exe"
OUT = r"F:\Desktop\format-converter\docs\ui-1.9.0-exe.png"

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def find_hwnd(title_prefix: str):
    found = []

    def cb(hwnd, _l):
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value.startswith(title_prefix):
                found.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found[0] if found else None


hwnd = find_hwnd("格式转换工具 v")
if hwnd is None:
    subprocess.Popen([EXE])
    for _ in range(45):
        time.sleep(1)
        hwnd = find_hwnd("格式转换工具 v")
        if hwnd:
            break
if not hwnd:
    raise SystemExit("窗口没出现")
user32.ShowWindow(hwnd, 9)  # SW_RESTORE
user32.BringWindowToTop(hwnd)
user32.SetForegroundWindow(hwnd)
time.sleep(1.5)
rect = wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
bbox = (rect.left, rect.top, rect.right, rect.bottom)
ImageGrab.grab(bbox=bbox).save(OUT)
print(f"OK {bbox} -> {OUT}")