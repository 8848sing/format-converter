# -*- coding: utf-8 -*-
"""format_ext — 扩展格式转换实现（纯 Python）。

`converters_legacy` 只保留原有 8 个格式类别；这里新增的类别（字幕、压缩包、
字体、3D 模型、邮件、电子书、地理数据、数据库、二进制分析、医学影像、大纲）
都放在本包里，由 `format_ext.registry.register()` 在启动时追加到注册表。

设计约定与原有实现保持一致：

* 每个 handler 接收 `(files, out_dir[, target])`，返回生成的 `Path` 列表；
* 失败抛 `converters_legacy.ConvertError`，单文件失败不影响整批；
* 输出名统一走 `unique_path`，同名文件自动加 `_1`/`_2`；
* 只有标准库 / 已打包的第三方库，缺少依赖时给出可读的中文提示，
  而不是抛 ImportError 栈。
"""
