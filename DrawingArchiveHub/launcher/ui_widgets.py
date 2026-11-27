"""tkinter 圆角控件：Canvas 自绘圆角背景，不依赖 PIL / 第三方主题。

- RoundedFrame：圆角卡片容器，子控件放进 .content
- RoundedButton：圆角按钮，支持 normal / hover / disabled 三态
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont


def round_rect(canvas, box, radius, fill, outline="", tag="round"):
    """在 Canvas 上画一个圆角矩形（4 个扇形 + 2 个矩形）。"""
    x1, y1, x2, y2 = box
    if x2 <= x1 or y2 <= y1:
        return
    r = int(max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2)))
    canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="", tags=tag)
    canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="", tags=tag)
    arcs = (
        (x1, y1, 90),
        (x2 - 2 * r, y1, 0),
        (x2 - 2 * r, y2 - 2 * r, 270),
        (x1, y2 - 2 * r, 180),
    )
    for ox, oy, start in arcs:
        canvas.create_arc(ox, oy, ox + 2 * r, oy + 2 * r,
                          start=start, extent=90, fill=fill, outline="", tags=tag)
    if outline:
        canvas.create_line(x1 + r, y1, x2 - r, y1, fill=outline, tags=tag)
        canvas.create_line(x2, y1 + r, x2, y2 - r, fill=outline, tags=tag)
        canvas.create_line(x2 - r, y2, x1 + r, y2, fill=outline, tags=tag)
        canvas.create_line(x1, y2 - r, x1, y1 + r, fill=outline, tags=tag)
        for ox, oy, start in arcs:
            canvas.create_arc(ox, oy, ox + 2 * r, oy + 2 * r,
                              start=start, extent=90, style="arc",
                              outline=outline, tags=tag)


class RoundedFrame(tk.Canvas):
    """圆角容器。父控件放 self.content，绘制层永远在内容下方。"""

    def __init__(self, master, *, radius=14, fill="#ffffff", outline="#e6eaf1",
                 shadow=True, pad=12, bg=None, **kw):
        parent_bg = bg
        if parent_bg is None:
            try:
                parent_bg = master.cget("bg")
            except Exception:
                parent_bg = "#f4f6fa"
        # 某些 Tk 构建下 Canvas 默认 width 高达 377px，多列布局会互相挤掉，必须显式给小初值
        width = kw.pop("width", 10)
        height = kw.pop("height", 10)
        super().__init__(master, bg=parent_bg, highlightthickness=0, bd=0,
                         width=width, height=height, **kw)
        self._radius = radius
        self._fill = fill
        self._outline = outline
        self._shadow = shadow
        self._pad = pad
        self.content = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self._win = self.create_window(pad, pad, window=self.content, anchor="nw",
                                       width=10, height=10)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event) -> None:
        # 拖动窗口会高频触发 Configure；尺寸没变就不重绘
        size = (event.width, event.height)
        if size == getattr(self, "_last_size", None):
            return
        self._last_size = size
        self._redraw(event.width, event.height)

    def _redraw(self, w, h) -> None:
        if w < 6 or h < 6:
            return
        self.delete("shadow")
        self.delete("round")
        if self._shadow:
            round_rect(self, (2, 3, w - 1, h - 1), self._radius,
                       "#e4e9f2", "", "shadow")
        round_rect(self, (1, 1, w - 2, h - 2), self._radius,
                   self._fill, self._outline, "round")
        self.itemconfigure(self._win,
                           width=max(1, w - 2 * self._pad),
                           height=max(1, h - 2 * self._pad))
        self.tag_raise(self._win)

    def set_fill(self, color: str, content_bg: bool = True) -> None:
        self._fill = color
        if content_bg:
            self.content.configure(bg=color)
        self._redraw(self.winfo_width(), self.winfo_height())

    def set_outline(self, color: str) -> None:
        self._outline = color
        self._redraw(self.winfo_width(), self.winfo_height())

    def fit(self) -> None:
        """按内容实际高度撑开 canvas。expand=1 的容器由 pack 分配空间，不能强设高度。"""
        try:
            if self.winfo_manager() == "pack" and self.pack_info().get("expand"):
                return
        except Exception:
            pass
        self.update_idletasks()
        need = self.content.winfo_reqheight() + 2 * self._pad + 2
        if need > self.winfo_height():
            self.configure(height=need)


class RoundedButton(tk.Canvas):
    """圆角按钮，用 Canvas 绘制，保持与 ttk/tk.Button 相同的调用方式。"""

    # normal_bg, hover_bg, disabled_bg, fg, disabled_fg, outline
    PALETTE = {
        "primary": ("#2563eb", "#1d4ed8", "#93c5fd", "#ffffff", "#ffffff", "#2563eb"),
        "ghost": ("#ffffff", "#f1f5f9", "#f8fafc", "#334155", "#94a3b8", "#e6eaf1"),
        "danger": ("#dc2626", "#b91c1c", "#fca5a5", "#ffffff", "#ffffff", "#b91c1c"),
        "ok": ("#059669", "#047857", "#6ee7b7", "#ffffff", "#ffffff", "#059669"),
        "soft": ("#eef4ff", "#dbeafe", "#e2e8f0", "#1d4ed8", "#94a3b8", "#dbeafe"),
    }

    def __init__(self, master, text, command=None, *, kind="ghost",
                 radius=8, height=28, pad=13, bg=None, font=None):
        parent_bg = bg
        if parent_bg is None:
            try:
                parent_bg = master.cget("bg")
            except Exception:
                parent_bg = "#f4f6fa"
        self._font = font or ("Microsoft YaHei UI", 9)
        self._text = text
        self._command = command
        self._kind = kind
        self._radius = radius
        self._pad = pad
        self._enabled = True
        self._hover = False
        measure_font = tkfont.Font(font=self._font)
        width = measure_font.measure(text) + pad * 2 + 4
        super().__init__(master, bg=parent_bg, highlightthickness=0, bd=0,
                         width=int(width), height=height, cursor="hand2")
        self.bind("<Configure>", self._draw)
        self.bind("<Enter>", lambda _e: self._enter())
        self.bind("<Leave>", lambda _e: self._leave())
        self.bind("<Button-1>", lambda _e: self._click())

    def _colors(self):
        normal, active, disabled, fg, disabled_fg, outline = self.PALETTE.get(
            self._kind, self.PALETTE["ghost"])
        if not self._enabled:
            return disabled, outline, disabled_fg
        if self._hover:
            return active, outline, fg
        return normal, outline, fg

    def _draw(self, _event=None) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        self.delete("all")
        fill, outline, fg = self._colors()
        round_rect(self, (1, 1, w - 2, h - 2), self._radius, fill, outline, "btn")
        if self._kind == "ghost":
            self.tag_raise("btn")
        self.create_text(w // 2, h // 2, text=self._text, font=self._font,
                         fill=fg, tags="label")

    def _enter(self) -> None:
        if self._enabled:
            self._hover = True
            self._draw()

    def _leave(self) -> None:
        self._hover = False
        self._draw()

    def _click(self) -> None:
        if self._enabled and self._command is not None:
            self._command()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        if not self._enabled:
            self._hover = False
        self._draw()

    # 让既有调用 set_buttons 的代码仍然可用
    def configure(self, cnf=None, **kw):
        state = kw.pop("state", None)
        if state is not None:
            self.set_enabled(state == "normal")
        return super().configure(cnf or {}, **kw) if cnf else super().configure(**kw)
