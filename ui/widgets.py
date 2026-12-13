# -*- coding: utf-8 -*-
"""ui/widgets.py — 通用圆角控件：卡片、图标圆、药丸按钮、分类 chip、悬浮提示。"""
from __future__ import annotations

import tkinter as tk

from .theme import (
    BG,
    BORDER,
    PRIMARY,
    SURFACE,
    SURFACE_ALT,
    SURFACE_HOVER,
    TEXT,
    TEXT_SOFT,
    UI_FONT,
    px,
)


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, radius, **kwargs):
    """在 Canvas 上绘制圆角矩形。"""
    r = min(radius, max(1, (x2 - x1) / 2), max(1, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1,
        x2, y1, x2, y1 + r, x2, y1 + r, x2, y2 - r,
        x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2,
        x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r,
        x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


class RoundedCard(tk.Canvas):
    """带圆角、细边框和内部 Frame 的卡片容器。"""

    def __init__(
        self,
        master,
        *,
        fill=SURFACE,
        outline=BORDER,
        outer_bg=BG,
        radius=16,
        padding=14,
        height=120,
        **kwargs,
    ):
        super().__init__(
            master,
            height=px(height),
            bg=outer_bg,
            bd=0,
            highlightthickness=0,
            **kwargs,
        )
        self.fill = fill
        self.outline = outline
        self.radius = px(radius)
        self.padding = px(padding)
        self.inner = tk.Frame(self, bg=fill)
        self._window = self.create_window(
            px(padding), px(padding), anchor="nw", window=self.inner
        )
        self.bind("<Configure>", self._redraw)

    def _redraw(self, _event=None):
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        self.delete("card_bg")
        round_rect(
            self,
            1,
            1,
            w - 1,
            h - 1,
            self.radius,
            fill=self.fill,
            outline=self.outline,
            width=1,
            tags="card_bg",
        )
        self.tag_lower("card_bg")
        self.itemconfigure(
            self._window,
            width=max(1, w - self.padding * 2),
            height=max(1, h - self.padding * 2),
        )


class IconCircle(tk.Canvas):
    """圆形图标。"""

    def __init__(
        self,
        master,
        *,
        size=54,
        fill=PRIMARY,
        text="⇄",
        fg=TEXT,
        outer_bg=SURFACE,
        font=(UI_FONT, 19, "bold"),
        outline="",
    ):
        size = px(size)
        super().__init__(
            master,
            width=size,
            height=size,
            bg=outer_bg,
            bd=0,
            highlightthickness=0,
        )
        self.create_oval(
            1, 1, size - 1, size - 1, fill=fill, outline=outline or fill
        )
        self.create_text(size / 2, size / 2, text=text, fill=fg, font=font)


class PillButton(tk.Canvas):
    """可悬停、可启停的圆角按钮。"""

    def __init__(
        self,
        master,
        *,
        text,
        command,
        width=120,
        height=38,
        fill=PRIMARY,
        hover=None,
        fg="#FFFFFF",
        disabled_fill="#2B3446",
        disabled_fg="#738097",
        outer_bg=SURFACE,
        font=(UI_FONT, 9, "bold"),
        radius=11,
        outline="",
    ):
        super().__init__(
            master,
            width=px(width),
            height=px(height),
            bg=outer_bg,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._fill = fill
        self._hover = hover if hover is not None else _lighten(fill)
        self._fg = fg
        self._disabled_fill = disabled_fill
        self._disabled_fg = disabled_fg
        self._font = font
        self._radius = px(radius)
        self._outline = outline
        self._enabled = True
        self._hovered = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _draw(self):
        self.delete("all")
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        fill = self._fill if self._enabled else self._disabled_fill
        if self._enabled and self._hovered:
            fill = self._hover
        round_rect(
            self,
            1,
            1,
            w - 1,
            h - 1,
            self._radius,
            fill=fill,
            outline=self._outline or fill,
            width=1,
        )
        self.create_text(
            w / 2,
            h / 2 + 1,
            text=self._text,
            fill=self._fg if self._enabled else self._disabled_fg,
            font=self._font,
        )

    def _on_enter(self, _event=None):
        self._hovered = True
        if self._enabled:
            self.configure(cursor="hand2")
        self._draw()

    def _on_leave(self, _event=None):
        self._hovered = False
        self._draw()

    def _on_click(self, _event=None):
        if self._enabled and self._command:
            self._command()

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._draw()

    def set_text(self, text: str):
        self._text = text
        self._draw()


class CategoryChip(tk.Canvas):
    """源格式快捷 chip：色点 + 名称，选中时描主题色边框。"""

    def __init__(self, master, *, text, dot, command, outer_bg=BG, height=36):
        super().__init__(
            master,
            height=px(height),
            bg=outer_bg,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.text = text
        self.dot = dot
        self.command = command
        self.active = False
        self.hovered = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self.command())

    def _set_hover(self, value: bool):
        self.hovered = value
        self._draw()

    def set_active(self, value: bool):
        self.active = bool(value)
        self._draw()

    def _draw(self):
        self.delete("all")
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        outline = self.dot if (self.active or self.hovered) else BORDER
        fill = SURFACE_HOVER if (self.active or self.hovered) else SURFACE_ALT
        round_rect(
            self, 1, 1, w - 1, h - 1, px(10),
            fill=fill, outline=outline, width=2 if self.active else 1,
        )
        cy = h / 2
        r = px(5)
        cx = px(14)
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=self.dot, outline=self.dot)
        self.create_text(
            cx + r + px(7), cy, text=self.text,
            fill=TEXT if self.active else TEXT_SOFT,
            font=(UI_FONT, 9, "bold"), anchor="w",
        )


class Tooltip:
    """轻量悬浮提示：在控件下方显示一句功能说明。"""

    def __init__(self, widget, text: str, delay: int = 350, wraplength: int = 320):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.wraplength = wraplength
        self._after_id = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self):
        if self._tip is not None or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + 12
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        except Exception:
            return
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.configure(bg=BORDER)
        try:
            tip.attributes("-topmost", True)
        except Exception:
            pass
        label = tk.Label(
            tip,
            text=self.text,
            justify="left",
            bg="#0F1520",
            fg=TEXT_SOFT,
            font=(UI_FONT, 9),
            padx=10,
            pady=7,
            wraplength=px(self.wraplength),
        )
        label.pack(padx=1, pady=1)
        tip.wm_geometry(f"+{x}+{y}")
        self._tip = tip

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def _lighten(color: str, amount: float = 0.18) -> str:
    """把 #RRGGBB 提亮一点，用作默认 hover 色。"""
    try:
        r = int(color[1:3], 16)
        g = int(color[3:5], 16)
        b = int(color[5:7], 16)
    except (ValueError, IndexError):
        return SURFACE_HOVER
    r = min(255, int(r + (255 - r) * amount))
    g = min(255, int(g + (255 - g) * amount))
    b = min(255, int(b + (255 - b) * amount))
    return f"#{r:02X}{g:02X}{b:02X}"