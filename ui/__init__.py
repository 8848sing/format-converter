# -*- coding: utf-8 -*-
"""ui — 格式转换工具的图形界面包。

* theme   配色 / 字体 / 高分屏缩放
* widgets 通用圆角控件
* dialogs 设置与使用说明窗口
* app     主窗口

main.py 依旧 `from ui import main`，入口不变。
"""
from .app import App, main

__all__ = ["App", "main"]