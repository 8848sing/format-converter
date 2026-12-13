# -*- coding: utf-8 -*-
"""format_ext.outline — 大纲 / 思维导图互转。

以「树」作为中间结构，支持 OPML、FreeMind（.mm）、Markdown 大纲、纯文本
缩进大纲之间的互转。XMind 的专有打包格式没有稳定的纯 Python 读写方案，
这里不做；需要时可以先从 XMind 导出 OPML 或 Markdown。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .common import ConvertError, read_text, unique_out, write_text

OUTLINE_EXTS = (".opml", ".mm", ".md", ".markdown", ".txt")
OUTLINE_TARGETS = ("opml", "mm", "md", "txt")


@dataclass
class Node:
    text: str
    children: list["Node"] = field(default_factory=list)


def _tag(node) -> str:
    return node.tag.split("}")[-1].lower()


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _parse_opml(text: str) -> Node:
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"OPML 解析失败：{exc}") from exc
    title = ""
    for node in root.iter():
        if _tag(node) == "title" and (node.text or "").strip():
            title = node.text.strip()
            break
    tree = Node(title or "大纲")

    def walk(elem, parent: Node):
        for child in elem:
            if _tag(child) != "outline":
                continue
            text = child.get("text") or child.get("title") or ""
            node = Node(text.strip() or "未命名")
            parent.children.append(node)
            walk(child, node)

    body = next((node for node in root if _tag(node) == "body"), root)
    walk(body, tree)
    if not tree.children:
        raise ConvertError("OPML 里没有 outline 节点")
    return tree


def _parse_freemind(text: str) -> Node:
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"FreeMind 解析失败：{exc}") from exc
    first = next((node for node in root.iter() if _tag(node) == "node"), None)
    if first is None:
        raise ConvertError("FreeMind 里没有 node 节点")

    def build(elem) -> Node:
        text = elem.get("TEXT") or elem.get("text") or ""
        node = Node(text.strip() or "未命名")
        for child in elem:
            if _tag(child) == "node":
                node.children.append(build(child))
            elif _tag(child) == "richcontent":
                rich = " ".join(part.strip() for part in child.itertext() if part.strip())
                if rich:
                    node.text = rich
        return node

    return build(first)


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBERED = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")


def _parse_markdown(text: str, fallback: str) -> Node:
    tree = Node(fallback or "大纲")
    stack: list[tuple[int, Node]] = [(0, tree)]
    heading_depth = 0
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            continue
        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            text_value = heading.group(2).strip()
            heading_depth = level
            depth = level
        else:
            bullet = _BULLET.match(line) or _NUMBERED.match(line)
            if not bullet:
                # 普通段落：并到上一节点的文本里，避免丢内容。
                if stack[-1][1].children:
                    continue
                continue
            indent = len(bullet.group(1).replace("\t", "  "))
            text_value = bullet.group(2).strip()
            depth = heading_depth + 1 + indent // 2
        while len(stack) > 1 and stack[-1][0] >= depth:
            stack.pop()
        node = Node(text_value or "未命名")
        stack[-1][1].children.append(node)
        stack.append((depth, node))
    if not tree.children:
        raise ConvertError("Markdown 里没有标题或列表项，无法整理成大纲")
    return tree


def _parse_text(text: str, fallback: str) -> Node:
    tree = Node(fallback or "大纲")
    stack: list[tuple[int, Node]] = [(0, tree)]
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            continue
        expanded = line.replace("\t", "    ")
        indent = len(expanded) - len(expanded.lstrip(" "))
        value = expanded.strip().lstrip("-*+ ").strip()
        if not value:
            continue
        depth = indent // 2 + 1
        while len(stack) > 1 and stack[-1][0] >= depth:
            stack.pop()
        node = Node(value)
        stack[-1][1].children.append(node)
        stack.append((depth, node))
    if not tree.children:
        raise ConvertError("文本里没有可识别的大纲行")
    return tree


def load_outline(path: Path) -> Node:
    text = read_text(path)
    suffix = path.suffix.lower()
    if suffix == ".opml":
        return _parse_opml(text)
    if suffix == ".mm":
        return _parse_freemind(text)
    if suffix in (".md", ".markdown"):
        return _parse_markdown(text, path.stem)
    if suffix == ".txt":
        return _parse_text(text, path.stem)
    raise ConvertError(f"不支持的大纲格式：{path.name}")


# ---------------------------------------------------------------------------
# 写出
# ---------------------------------------------------------------------------

def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _dump_opml(tree: Node) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        "  <head>",
        f"    <title>{_xml_escape(tree.text)}</title>",
        "  </head>",
        "  <body>",
    ]

    def emit(node: Node, indent: int):
        pad = "  " * indent
        if node.children:
            lines.append(f'{pad}<outline text="{_xml_escape(node.text)}">')
            for child in node.children:
                emit(child, indent + 1)
            lines.append(f"{pad}</outline>")
        else:
            lines.append(f'{pad}<outline text="{_xml_escape(node.text)}"/>')

    for child in tree.children:
        emit(child, 2)
    lines.extend(["  </body>", "</opml>"])
    return "\n".join(lines) + "\n"


def _dump_freemind(tree: Node) -> str:
    lines = [
        '<map version="1.0.1">',
        f'<node TEXT="{_xml_escape(tree.text)}">',
    ]

    def emit(node: Node, indent: int):
        pad = "  " * indent
        lines.append(f'{pad}<node TEXT="{_xml_escape(node.text)}">')
        for child in node.children:
            emit(child, indent + 1)
        lines.append(f"{pad}</node>")

    for child in tree.children:
        emit(child, 1)
    lines.extend(["</node>", "</map>"])
    return "\n".join(lines) + "\n"


def _dump_markdown(tree: Node) -> str:
    lines = [f"# {tree.text}", ""]

    def emit(node: Node, depth: int):
        lines.append("  " * depth + f"- {node.text}")
        for child in node.children:
            emit(child, depth + 1)

    for child in tree.children:
        emit(child, 0)
    return "\n".join(lines).strip() + "\n"


def _dump_text(tree: Node) -> str:
    lines = [tree.text, ""]

    def emit(node: Node, depth: int):
        lines.append("  " * depth + "- " + node.text)
        for child in node.children:
            emit(child, depth + 1)

    for child in tree.children:
        emit(child, 0)
    return "\n".join(lines).strip() + "\n"


def convert_outline(files, out_dir: Path, target: str = "opml") -> list[Path]:
    target = (target or "opml").lower().lstrip(".")
    if target not in OUTLINE_TARGETS:
        raise ConvertError(f"不支持的大纲目标格式：{target}")
    render = {
        "opml": (_dump_opml, ".opml"),
        "mm": (_dump_freemind, ".mm"),
        "md": (_dump_markdown, ".md"),
        "txt": (_dump_text, ".txt"),
    }[target]
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        tree = load_outline(path)
        out = unique_out(out_dir, path.stem, render[1])
        write_text(out, render[0](tree))
        outs.append(out)
    return outs
