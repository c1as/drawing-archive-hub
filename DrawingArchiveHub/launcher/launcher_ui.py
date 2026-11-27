"""按 showcase.html 风格设计的启动器界面：侧边栏 + 顶栏 + 卡片 + 状态徽标。

仅使用 tkinter/ttk，保持单文件 EXE 无需额外运行时依赖。
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import downloader
import update_sources
import launcher_core as core
from launcher_version import __version__ as LAUNCHER_VERSION
from ui_widgets import RoundedFrame, RoundedButton, round_rect

APP_DIR = core.APP_DIR


def _resource_path(relative: str) -> Path:
    """兼容源码运行与 PyInstaller onefile 的临时解包目录。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


ICON_PATH = _resource_path("assets/launcher_icon.ico")
ICON_PNG_PATH = _resource_path("assets/launcher_icon_512.png")

BG = "#f4f6fa"
SURFACE = "#ffffff"
INK = "#0f172a"
INK2 = "#334155"
MUTED = "#64748b"
FAINT = "#94a3b8"
LINE = "#e6eaf1"
LINE2 = "#f1f5f9"
BRAND = "#2563eb"
BRAND_DARK = "#1d4ed8"
BRAND_WEAK = "#eef4ff"
DANGER = "#dc2626"
DANGER_WEAK = "#fef2f2"
OK = "#059669"
OK_WEAK = "#ecfdf5"
WARN = "#b45309"
WARN_WEAK = "#fffbeb"

FONT = ("Microsoft YaHei UI", 10)
FONT_SMALL = ("Microsoft YaHei UI", 9)
FONT_BOLD = ("Microsoft YaHei UI", 11, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")
FONT_STAT = ("Microsoft YaHei UI", 20, "bold")

NAV = [
    ("overview", "总览", "⌂", ""),
    ("service", "服务控制", "▣", "运行"),
    ("update", "下载与更新", "⇅", ""),
    ("data", "数据管理", "◫", "维护"),
    ("ocr", "OCR 检查", "◎", ""),
    ("logs", "日志诊断", "▤", ""),
    ("settings", "设置", "⚙", ""),
]
TITLES = {
    "overview": "总览", "service": "服务控制", "update": "下载与更新",
    "data": "数据管理", "ocr": "OCR 检查管理", "logs": "日志与诊断", "settings": "设置",
}


def make_tray(app: "LauncherApp"):
    try:
        import pystray
        from PIL import Image
    except ImportError:
        return None
    try:
        tray_image = Image.open(ICON_PNG_PATH).convert("RGBA")
    except (OSError, ValueError):
        tray_image = Image.new("RGB", (64, 64), BRAND)
    icon = pystray.Icon(
        "drawing_archive_hub",
        tray_image,
        "图纸识别归档中枢",
        menu=pystray.Menu(
            pystray.MenuItem("显示窗口", lambda: app.after(0, app.show_window)),
            pystray.MenuItem("启动服务", lambda: app.after(0, lambda: app.run_async(app.start))),
            pystray.MenuItem("停止服务", lambda: app.after(0, lambda: app.run_async(app.stop))),
            pystray.MenuItem("打开界面", lambda: app.after(0, app.open_ui)),
            pystray.MenuItem("退出", lambda: app.after(0, app.quit_app)),
        ),
    )
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


class LauncherApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("图纸识别归档中枢 · 控制台")
        try:
            self.iconbitmap(str(ICON_PATH))
        except (tk.TclError, OSError):
            pass
        self.geometry("1120x760")
        self.minsize(1020, 680)
        self.configure(bg=BG)

        self.cfg = core.load_config()
        self.secrets = core.load_json(core.SECRETS_PATH, {})
        self.proc = None
        self.tray_icon = None
        self.busy = False
        self.current_page = "overview"
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.action_buttons: list = []
        self._rounded_frames: list[RoundedFrame] = []
        self.pages: dict[str, tk.Frame] = {}
        self.nav_buttons: dict[str, tk.Label] = {}
        self.cancel_event: threading.Event | None = None
        self.current_headers: dict = {}
        self.last_status = 0.0
        self._poll_busy = False

        self._init_vars()
        self._build_shell()
        self.emit("控制台就绪。所有高危操作均先停服并移入隔离区，可恢复。")
        self.tray_icon = make_tray(self)
        if self.tray_icon is None:
            self.emit("提示：托盘组件不可用，窗口功能正常。")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(200, self.poll)
        if bool(self.cfg.get("auto_check_update", False)):
            self.after(1200, self.auto_update_check)

    # ---------- 变量 ----------
    def _init_vars(self) -> None:
        cfg = self.cfg
        default_user = (
            self.secrets.get("github_token", "") if cfg.get("source_type") == "GitHub Releases"
            else self.secrets.get("webdav_user", "") if cfg.get("source_type") == "WebDAV" else ""
        )
        self.port_var = tk.StringVar(value=str(cfg.get("port", 8811)))
        self.host_var = tk.StringVar(value=str(cfg.get("host", "0.0.0.0")))
        self.engine_var = tk.StringVar(value=str(cfg.get("engine", "paddle")))
        self.dpi_var = tk.StringVar(value=str(cfg.get("dpi", 200)))
        self.auto_var = tk.BooleanVar(value=bool(cfg.get("auto_open", True)))
        self.autostart_var = tk.BooleanVar(value=bool(cfg.get("autostart", False)) or core.is_autostart())
        self.archive_dir_var = tk.StringVar(value=str(cfg.get("archive_dir", "")))
        self.auto_check_var = tk.BooleanVar(value=bool(cfg.get("auto_check_update", False)))
        self.source_var = tk.StringVar(value=str(cfg.get("source_type", "直链/本地")))
        self.source_location_var = tk.StringVar(value=str(cfg.get("source_location", "")))
        self.source_match_var = tk.StringVar(value=str(cfg.get("source_match", "")))
        self.source_tag_var = tk.StringVar(value=str(cfg.get("source_tag", "")))
        self.source_user_var = tk.StringVar(value=default_user)
        self.source_pass_var = tk.StringVar(value=str(self.secrets.get("webdav_password", "")))
        self.url_var = tk.StringVar(value="")
        self.sha_var = tk.StringVar(value="")
        self.dl_status_var = tk.StringVar(value="空闲")
        self.update_info_var = tk.StringVar(value="尚未检查更新")
        self.status_var = tk.StringVar(value="服务：未检查")
        self.pill_var = tk.StringVar(value="端口 8811")
        self.stat_vars = {key: tk.StringVar(value="-") for key in
                          ("service", "port", "archive", "review", "today", "engine", "model", "reference")}
        self.ocr_info_var = tk.StringVar(value="未获取")
        self.contract_var = tk.StringVar(value="未校验")
        self.env_summary_var = tk.StringVar(value="未检查")

    # ---------- 通用组件 ----------
    def _button(self, parent, text, command, kind="ghost", keep=False, width=None):
        btn = RoundedButton(parent, text, command, kind=kind)
        if not keep:
            self.action_buttons.append(btn)
        return btn

    def _card(self, parent, title: str, subtitle: str = ""):
        outer = RoundedFrame(parent, radius=14, fill=SURFACE, outline=LINE,
                             shadow=True, pad=12)
        self._rounded_frames.append(outer)
        header = tk.Frame(outer.content, bg=SURFACE)
        header.pack(fill="x", pady=(2, 6))
        tk.Label(header, text=title, font=FONT_BOLD, bg=SURFACE, fg=INK).pack(side="left")
        if subtitle:
            tk.Label(header, text=subtitle, font=FONT_SMALL, bg=SURFACE, fg=FAINT).pack(side="left", padx=(10, 0))
        body = tk.Frame(outer.content, bg=SURFACE)
        body.pack(fill="both", expand=True)
        return outer, body

    def _field(self, parent, label: str, variable, width=28, show=None, values=None, readonly=False):
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, width=10, anchor="w", bg=SURFACE, fg=MUTED, font=FONT_SMALL).pack(side="left")
        if values is not None:
            widget = ttk.Combobox(row, textvariable=variable, values=values, width=width,
                                  state="readonly" if readonly else "normal")
            widget.pack(side="left", fill="x", expand=True)
        else:
            box = RoundedFrame(row, radius=8, fill="#f8fafc", outline=LINE,
                               shadow=False, pad=3, height=28)
            self._rounded_frames.append(box)
            box.pack(side="left", fill="x", expand=True)
            widget = tk.Entry(box.content, textvariable=variable, show=show,
                              bg="#f8fafc", fg=INK, relief="flat", bd=0,
                              highlightthickness=0, font=FONT_SMALL)
            widget.pack(fill="both", expand=True, padx=4)
        return widget

    def _stat(self, parent, key: str, label: str, color=BRAND):
        box = RoundedFrame(parent, radius=14, fill=SURFACE, outline=LINE,
                           shadow=True, pad=12, height=108)
        self._rounded_frames.append(box)
        box.pack(side="left", fill="both", expand=True, padx=(0, 12))
        bar = tk.Canvas(box.content, height=4, bg=SURFACE, highlightthickness=0, bd=0)
        bar.pack(fill="x")
        bar.bind("<Configure>", lambda e: (
            bar.delete("bar"),
            round_rect(bar, (1, 1, e.width - 1, 4), 2, color, "", "bar"),
        ))
        tk.Label(box.content, text=label, bg=SURFACE, fg=MUTED, font=FONT_SMALL,
                 anchor="w").pack(fill="x", pady=(8, 0))
        tk.Label(box.content, textvariable=self.stat_vars[key], bg=SURFACE, fg=INK,
                 font=FONT_STAT, anchor="w").pack(fill="x", pady=(2, 0))
        return box

    def _tree(self, parent, columns: list[tuple[str, str, int]], height=8):
        frame = RoundedFrame(parent, radius=10, fill=SURFACE, outline=LINE,
                             shadow=False, pad=5)
        self._rounded_frames.append(frame)
        frame.pack(fill="both", expand=True, pady=(6, 0))
        style = ttk.Style(self)
        style.configure("Dah.Treeview", background=SURFACE, fieldbackground=SURFACE,
                        foreground=INK2, rowheight=26, font=FONT_SMALL, borderwidth=0)
        style.configure("Dah.Treeview.Heading", background=LINE2, foreground=MUTED,
                        font=FONT_SMALL, borderwidth=0)
        tree = ttk.Treeview(frame.content, columns=[c[0] for c in columns], show="headings",
                            height=height, style="Dah.Treeview")
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(frame.content, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def _log_text(self, parent, height=12):
        frame = RoundedFrame(parent, radius=10, fill="#fbfcfe", outline=LINE,
                             shadow=False, pad=5)
        self._rounded_frames.append(frame)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame.content, height=height, wrap="word", bg="#fbfcfe", fg=INK2,
                       font=("Consolas", 9), relief="flat", bd=0, padx=8, pady=8)
        scroll = ttk.Scrollbar(frame.content, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return text

    # ---------- 主框架 ----------
    def _build_shell(self) -> None:
        shell = tk.Frame(self, bg=BG)
        shell.pack(fill="both", expand=True)

        side_wrap = tk.Frame(shell, bg=BG, width=268)
        side_wrap.pack(side="left", fill="y")
        side_wrap.pack_propagate(False)
        sidebar = RoundedFrame(side_wrap, radius=16, fill=SURFACE, outline=LINE,
                               shadow=True, pad=12)
        self._rounded_frames.append(sidebar)
        sidebar.pack(fill="both", expand=True, padx=(12, 0), pady=12)
        side = sidebar.content

        brand = tk.Frame(side, bg=SURFACE)
        brand.pack(fill="x", padx=10, pady=(18, 12))
        mark = RoundedFrame(brand, radius=9, fill=BRAND, outline="", shadow=False,
                            pad=2, width=44, height=40)
        mark.pack(side="left")
        tk.Label(mark.content, text="D", bg=BRAND, fg="white",
                 font=("Microsoft YaHei UI", 14, "bold")).pack(expand=True, fill="both")
        names = tk.Frame(brand, bg=SURFACE)
        names.pack(side="left", padx=(10, 0))
        tk.Label(names, text="图纸识别归档中枢", font=FONT_BOLD, bg=SURFACE, fg=INK,
                 anchor="w").pack(anchor="w")
        tk.Label(names, text="Windows 控制台", font=FONT_SMALL, bg=SURFACE, fg=FAINT,
                 anchor="w").pack(anchor="w", pady=(2, 0))

        nav = tk.Frame(side, bg=SURFACE)
        nav.pack(fill="x", padx=8)
        previous_group = ""
        for key, text, _icon, group in NAV:
            if group and group != previous_group:
                tk.Label(nav, text=group, bg=SURFACE, fg=FAINT, font=FONT_SMALL,
                         anchor="w").pack(fill="x", padx=10, pady=(12, 4))
            previous_group = group
            item = RoundedFrame(nav, radius=10, fill=SURFACE, outline="",
                                shadow=False, pad=4, height=36)
            self._rounded_frames.append(item)
            item.pack(fill="x", pady=2)
            chip = RoundedFrame(item.content, radius=8, fill=LINE2, outline="",
                                shadow=False, pad=1, width=26, height=26)
            chip.pack(side="left", padx=(4, 8))
            chip_label = tk.Label(chip.content, text=text[0], bg=LINE2, fg=MUTED,
                                  font=FONT_SMALL)
            chip_label.pack(expand=True, fill="both")
            label = tk.Label(item.content, text=text, bg=SURFACE, fg=INK2,
                             font=FONT, anchor="w")
            label.pack(side="left", fill="x", expand=True)
            for widget in (item, chip, chip_label, label):
                widget.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
            self.nav_buttons[key] = (item, chip, chip_label, label)

        foot = tk.Frame(side, bg=SURFACE)
        foot.pack(side="bottom", fill="x", padx=14, pady=16)
        tk.Label(foot, text=f"v{LAUNCHER_VERSION} · 数据保存在本机", bg=SURFACE, fg=FAINT,
                 font=FONT_SMALL, anchor="w").pack(fill="x")

        main = tk.Frame(shell, bg=BG)
        main.pack(side="right", fill="both", expand=True)

        topbar = tk.Frame(main, bg=BG, height=64)
        topbar.pack(fill="x", padx=22, pady=(14, 8))
        self.top_title = tk.Label(topbar, text="总览", font=FONT_TITLE, bg=BG, fg=INK)
        self.top_title.pack(side="left")
        pill = RoundedFrame(topbar, radius=12, fill=SURFACE, outline=LINE,
                            shadow=False, pad=6, width=160, height=30)
        self._rounded_frames.append(pill)
        pill.pack(side="left", padx=(14, 0))
        tk.Label(pill.content, textvariable=self.pill_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL).pack(expand=True, fill="both")
        self._button(topbar, "设置", lambda: self.show_page("settings"), "ghost").pack(side="right")
        self._button(topbar, "刷新", self.refresh_stats, "ghost").pack(side="right", padx=(0, 8))

        container = tk.Frame(main, bg=BG)
        container.pack(fill="both", expand=True, padx=22, pady=(0, 8))
        self.container = container

        for key, _text, _icon, _group in NAV:
            page = tk.Frame(container, bg=BG)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)

        statusbar = RoundedFrame(main, radius=12, fill=SURFACE, outline=LINE,
                                 shadow=True, pad=4, height=44)
        self._rounded_frames.append(statusbar)
        statusbar.pack(fill="x", padx=22, pady=(0, 14))
        tk.Label(statusbar.content, textvariable=self.status_var, bg=SURFACE, fg=INK2,
                 font=FONT_SMALL, anchor="w").pack(side="left", padx=8)
        self.progress = ttk.Progressbar(statusbar.content, orient="horizontal",
                                        mode="determinate", length=180)
        self.progress.pack(side="right", padx=8)

        self._build_overview()
        self._build_service()
        self._build_update()
        self._build_data()
        self._build_ocr()
        self._build_logs()
        self._build_settings()
        self.show_page("overview")
        self.after(150, self._fit_rounded)

    def _fit_rounded(self) -> None:
        # 内层先撑开、外层后撑开；多轮保证外层能感知内层增长。
        # 若按创建顺序（外层先）fit，外层会把未撑开的内层高度固定，导致内容被裁切。
        for _ in range(2):
            for frame in reversed(self._rounded_frames):
                try:
                    frame.fit()
                except tk.TclError:
                    pass
            for frame in self._rounded_frames:
                try:
                    frame.fit()
                except tk.TclError:
                    pass

    def show_page(self, key: str) -> None:
        if key not in self.pages:
            key = "overview"
        self.current_page = key
        self.pages[key].tkraise()
        self.top_title.configure(text=TITLES[key])
        for name, widgets in self.nav_buttons.items():
            active = name == key
            item, chip, chip_label, label = widgets
            item.set_fill(BRAND_WEAK if active else SURFACE)
            chip.set_fill(BRAND if active else LINE2)
            chip_label.configure(bg=BRAND if active else LINE2,
                                 fg="white" if active else MUTED)
            label.configure(bg=BRAND_WEAK if active else SURFACE,
                            fg=BRAND_DARK if active else INK2,
                            font=("Microsoft YaHei UI", 10, "bold") if active else FONT)
        if key == "overview":
            self.refresh_stats()
        elif key == "data":
            self.refresh_inventory()
            self.refresh_quarantine()
        elif key == "update":
            self.refresh_backups()
        elif key == "ocr":
            self.refresh_ocr()
        self.after(30, self._fit_rounded)

    # ---------- 页面：总览 ----------
    def _build_overview(self) -> None:
        page = self.pages["overview"]
        stats = tk.Frame(page, bg=BG)
        stats.pack(fill="x", pady=(4, 14))
        self._stat(stats, "service", "服务状态", BRAND)
        self._stat(stats, "port", "端口 / 引擎", "#6366f1")
        self._stat(stats, "archive", "正式归档", OK)
        self._stat(stats, "review", "待确认", WARN)

        card1, body1 = self._card(page, "快捷操作", "常用动作")
        card1.pack(fill="x")
        actions = [
            ("启动工作台", lambda: self.run_async(self.workbench), "primary"),
            ("停止服务", lambda: self.run_async(self.stop), "ghost"),
            ("重启服务", lambda: self.run_async(self.restart), "ghost"),
            ("仅启动服务", lambda: self.run_async(self.start), "ghost"),
            ("打开界面", self.open_ui, "ghost"),
            ("环境检查", lambda: self.run_async(self.check_env), "ghost"),
        ]
        for text, command, kind in actions:
            self._button(body1, text, command, kind).pack(side="left", padx=(0, 8), pady=4)

        card2, body2 = self._card(page, "运行状态", "来自 /health 与真实 SQLite")
        card2.pack(fill="x", pady=(12, 0))
        for key, label in (("engine", "OCR 引擎"), ("model", "模型加载"),
                           ("today", "今日处理"), ("reference", "参考库条目")):
            row = tk.Frame(body2, bg=SURFACE)
            row.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=6)
            tk.Label(row, text=label, bg=SURFACE, fg=MUTED, font=FONT_SMALL).pack(anchor="w")
            tk.Label(row, textvariable=self.stat_vars[key], bg=SURFACE, fg=INK,
                     font=FONT_BOLD).pack(anchor="w", pady=(2, 0))

        card3, body3 = self._card(page, "最近日志", "完整记录见「日志诊断」")
        card3.pack(fill="both", expand=True, pady=(12, 0))
        self.overview_log = self._log_text(body3, height=8)

    # ---------- 页面：服务控制 ----------
    def _build_service(self) -> None:
        page = self.pages["service"]
        top = tk.Frame(page, bg=BG)
        top.pack(fill="x")

        card1, body1 = self._card(top, "服务配置", "端口可随时修改")
        card1.pack(side="left", fill="both", expand=True)
        self._field(body1, "端口", self.port_var, 12)
        self._field(body1, "监听地址", self.host_var, 18,
                    values=["0.0.0.0", "127.0.0.1"], readonly=True)
        self._field(body1, "OCR 引擎", self.engine_var, 18,
                    values=["paddle", "stub", "noop"], readonly=True)
        self._field(body1, "DPI", self.dpi_var, 12)
        tk.Checkbutton(body1, text="启动后自动打开界面", variable=self.auto_var,
                       bg=SURFACE, fg=INK2, font=FONT_SMALL, activebackground=SURFACE,
                       selectcolor=SURFACE).pack(anchor="w", pady=6)
        self._button(body1, "保存配置", self.save_config, "primary").pack(anchor="w", pady=(6, 0))
        tk.Label(body1, text="0.0.0.0 允许局域网访问；改端口后需同步修改防火墙 LocalPort。",
                 fg=WARN, bg=SURFACE, font=FONT_SMALL, wraplength=380,
                 justify="left").pack(anchor="w", pady=(8, 0))

        card2, body2 = self._card(top, "服务操作", "主入口：一键工作台（起服务 + 开界面）")
        card2.pack(side="right", fill="both", expand=True, padx=(8, 0))
        main_action = tk.Frame(body2, bg=SURFACE)
        main_action.pack(fill="x", pady=(2, 6))
        self._button(main_action, "启动工作台",
                     lambda: self.run_async(self.workbench), "primary").pack(side="left")
        tk.Label(main_action, text="起服务 + 打开 Web UI", bg=SURFACE, fg=FAINT,
                 font=FONT_SMALL).pack(side="left", padx=(8, 0))
        sub_actions = tk.Frame(body2, bg=SURFACE)
        sub_actions.pack(fill="x")
        for index, (text, command) in enumerate((
            ("启动", self.start), ("停止", self.stop), ("重启", self.restart),
            ("打开界面", self.open_ui), ("查看服务日志", self.open_service_log),
        )):
            self._button(sub_actions, text, lambda c=command: self.run_async(c) if c in (
                self.start, self.stop, self.restart) else c(), "ghost").grid(
                row=index // 3, column=index % 3, sticky="w", padx=(0, 6), pady=4)

        card3, body3 = self._card(page, "运行环境检查", "依赖 / 端口 / 磁盘 / 路径")
        card3.pack(fill="both", expand=True, pady=(12, 0))
        self.env_tree = self._tree(body3, [("name", "检查项", 150), ("ok", "结果", 70),
                                           ("detail", "详情", 460)], 7)
        bar = tk.Frame(body3, bg=SURFACE)
        bar.pack(fill="x", pady=(8, 0))
        self._button(bar, "开始检查", lambda: self.run_async(self.check_env), "primary").pack(side="left")
        self._button(bar, "导出诊断报告", self.export_diagnostic, "ghost").pack(side="left", padx=(8, 0))
        tk.Label(bar, textvariable=self.env_summary_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL).pack(side="left", padx=(12, 0))

        card4, body4 = self._card(page, "开机自启", "写入当前用户 Run 项，无需管理员")
        card4.pack(fill="x", pady=(12, 0))
        tk.Checkbutton(body4, text="开机自动启动控制台", variable=self.autostart_var,
                       bg=SURFACE, fg=INK2, font=FONT_SMALL, activebackground=SURFACE,
                       selectcolor=SURFACE).pack(anchor="w")
        self._button(body4, "应用", self.apply_autostart, "ghost").pack(anchor="w", pady=(6, 0))

    # ---------- 页面：下载与更新 ----------
    def _build_update(self) -> None:
        page = self.pages["update"]
        card1, body1 = self._card(page, "更新源", "GitHub Releases / WebDAV / 直链")
        card1.pack(fill="x")
        row = tk.Frame(body1, bg=SURFACE)
        row.pack(fill="x", pady=4)
        tk.Label(row, text="源类型", width=10, anchor="w", bg=SURFACE, fg=MUTED, font=FONT_SMALL).pack(side="left")
        ttk.Combobox(row, textvariable=self.source_var,
                     values=["直链/本地", "GitHub Releases", "WebDAV"], width=18,
                     state="readonly").pack(side="left")
        self._button(row, "保存更新源", self.save_source_config, "ghost").pack(side="left", padx=(10, 0))
        self._button(row, "检查更新", self.check_update, "primary").pack(side="left", padx=(6, 0))
        tk.Checkbutton(row, text="自动检测", variable=self.auto_check_var,
                       bg=SURFACE, fg=INK2, font=FONT_SMALL, activebackground=SURFACE,
                       selectcolor=SURFACE).pack(side="left", padx=(10, 0))
        tk.Label(row, textvariable=self.update_info_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL).pack(side="left", padx=(12, 0))
        self._field(body1, "仓库/地址", self.source_location_var, 56)
        self._field(body1, "令牌/用户名", self.source_user_var, 30)
        self._field(body1, "密码", self.source_pass_var, 30, show="*")
        self._field(body1, "匹配/清单", self.source_match_var, 30)
        self._field(body1, "Tag", self.source_tag_var, 30)
        tk.Label(body1, text="GitHub 仓库填 owner/repo；WebDAV 填目录 URL。凭据仅存本机 launcher_secrets.json。",
                 bg=SURFACE, fg=FAINT, font=FONT_SMALL, wraplength=760,
                 justify="left").pack(anchor="w", pady=(6, 0))
        self._button(body1, "在线一键部署 OCR（下载运行时+资源+安装+复检）",
                     self.online_deploy_ocr, "primary").pack(anchor="w", pady=(8, 0))

        card2, body2 = self._card(page, "下载与校验", "断点续传 · SHA256 · 应用前自动备份")
        card2.pack(fill="x", pady=(12, 0))
        self._field(body2, "更新包地址", self.url_var, 64)
        self._field(body2, "期望 SHA256", self.sha_var, 64)
        bar = tk.Frame(body2, bg=SURFACE)
        bar.pack(fill="x", pady=(8, 0))
        self._button(bar, "下载", self.start_download, "primary").pack(side="left")
        self.cancel_btn = self._button(bar, "取消下载", self.cancel_download, "ghost", keep=True)
        self.cancel_btn.pack(side="left", padx=(6, 0))
        self._button(bar, "校验文件", self.verify_download, "ghost").pack(side="left", padx=(6, 0))
        self._button(bar, "打开下载目录", self.open_downloads, "ghost").pack(side="left", padx=(6, 0))
        self._button(bar, "应用更新", self.apply_update, "danger").pack(side="left", padx=(6, 0))
        pb = tk.Frame(body2, bg=SURFACE)
        pb.pack(fill="x", pady=(8, 0))
        self.progress_download = ttk.Progressbar(pb, orient="horizontal", mode="determinate", length=420)
        self.progress_download.pack(side="left")
        tk.Label(pb, textvariable=self.dl_status_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL).pack(side="left", padx=(12, 0))

        card_deploy, body_deploy = self._card(page, "本地部署", "用本地 zip 部署 Web / OCR；覆盖前自动备份")
        card_deploy.pack(fill="x", pady=(12, 0))
        row_deploy = tk.Frame(body_deploy, bg=SURFACE)
        row_deploy.pack(fill="x", pady=4)
        self._button(row_deploy, "部署 Web（界面.html）", self.deploy_web_flow, "primary").pack(side="left")
        self._button(row_deploy, "部署 OCR 资源", self.deploy_ocr_flow, "ghost").pack(side="left", padx=(8, 0))
        tk.Label(body_deploy, text="OCR 资源目标：wheels / models / runtime；在线一键部署请使用上方「更新源」区按钮。部署后自动对接归档目录。",
                 bg=SURFACE, fg=FAINT, font=FONT_SMALL, wraplength=760,
                 justify="left").pack(anchor="w", pady=(4, 0))

        card3, body3 = self._card(page, "更新备份", "应用更新前自动生成；可回滚程序文件")
        card3.pack(fill="both", expand=True, pady=(12, 0))
        self.backup_tree = self._tree(body3, [("name", "备份文件", 330),
                                              ("size", "大小", 100), ("mtime", "时间", 170)], 7)
        bar3 = tk.Frame(body3, bg=SURFACE)
        bar3.pack(fill="x", pady=(8, 0))
        self._button(bar3, "刷新", self.refresh_backups, "ghost").pack(side="left")
        self._button(bar3, "恢复选中备份", self.restore_selected_backup, "ghost").pack(side="left", padx=(8, 0))
        self._button(bar3, "打开备份目录", self.open_backups, "ghost").pack(side="left", padx=(8, 0))

    # ---------- 页面：数据管理 ----------
    def _build_data(self) -> None:
        page = self.pages["data"]

        card1, body1 = self._card(page, "文件夹管理", "只读统计容量与文件数，不修改来源目录")
        card1.pack(fill="x")
        self.inventory_tree = self._tree(body1, [("name", "名称", 110), ("path", "路径", 400),
                                                 ("files", "文件数", 80), ("size", "大小", 80)], 8)
        bar1 = tk.Frame(body1, bg=SURFACE)
        bar1.pack(fill="x", pady=(8, 0))
        self._button(bar1, "刷新", self.refresh_inventory, "ghost").pack(side="left")
        self._button(bar1, "打开选中目录", self.open_selected_inventory, "ghost").pack(side="left", padx=(8, 0))
        self._button(bar1, "选择归档目录", self.choose_archive_dir, "ghost").pack(side="left", padx=(8, 0))
        self._button(bar1, "清除配置", self.clear_archive_dir, "ghost").pack(side="left", padx=(8, 0))
        tk.Label(body1, textvariable=self.archive_dir_var, bg=SURFACE, fg=FAINT,
                 font=FONT_SMALL, anchor="w", wraplength=820,
                 justify="left").pack(fill="x", pady=(4, 0))

        lower = tk.Frame(page, bg=BG)
        lower.pack(fill="both", expand=True, pady=(12, 0))
        left = tk.Frame(lower, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = tk.Frame(lower, bg=BG)
        right.pack(side="right", fill="both", expand=True, padx=(8, 0))

        card2, body2 = self._card(left, "备份与恢复", "SQLite 一致性备份，不直接拷贝 db")
        card2.pack(fill="x")
        self._button(body2, "立即备份数据", lambda: self.run_async(self.backup_data_now), "primary").pack(side="left")
        self._button(body2, "从备份包恢复", self.restore_backup_dialog, "ghost").pack(side="left", padx=(8, 0))
        self._button(body2, "打开备份目录", self.open_backups, "ghost").pack(side="left", padx=(8, 0))

        card3, body3 = self._card(right, "隔离区", "删除 OCR / 删除 Web / 清空数据都可从这里恢复")
        card3.pack(fill="both", expand=True)
        self.quarantine_tree = self._tree(body3, [("kind", "类型", 100), ("folder", "隔离批次", 170),
                                                  ("created", "时间", 160)], 6)
        bar3 = tk.Frame(body3, bg=SURFACE)
        bar3.pack(fill="x", pady=(8, 0))
        self._button(bar3, "恢复选中项", self.restore_selected_quarantine, "primary").pack(side="left")
        self._button(bar3, "打开隔离区", self.open_quarantine, "ghost").pack(side="left", padx=(8, 0))

        card4, body4 = self._card(left, "危险操作", "需要二次验证；执行前强制停止服务")
        card4.set_outline("#fecaca")
        card4.pack(fill="x", pady=(12, 0))
        danger_grid = tk.Frame(body4, bg=SURFACE)
        danger_grid.pack(fill="x")
        danger_grid.columnconfigure(0, weight=1)
        danger_grid.columnconfigure(1, weight=1)
        for idx, (title, desc, command) in enumerate((
            ("删除 OCR", "停服并隔离整个 ocr-service（运行时/模型/wheels/数据），可恢复。", self.delete_ocr_flow),
            ("删除 Web", "隔离界面.html 与 WebUI-V4.html，不动引擎与数据。", self.delete_web_flow),
            ("清空数据", "隔离业务库、参考库与归档；流程配置保留。", self.clear_data_flow),
            ("恢复最近项", "从最近隔离清单恢复 OCR / Web / 数据。", self.restore_latest_flow),
        )):
            row = RoundedFrame(danger_grid, radius=10, fill=DANGER_WEAK, outline="",
                               shadow=False, pad=6)
            self._rounded_frames.append(row)
            col = idx % 2
            row.grid(row=idx // 2, column=col, sticky="nsew",
                     padx=(0, 6) if col == 0 else (6, 0), pady=(0, 6))
            head = tk.Frame(row.content, bg=DANGER_WEAK)
            head.pack(fill="x")
            tk.Label(head, text=title, font=FONT_SMALL, bg=DANGER_WEAK,
                     fg=DANGER, anchor="w").pack(side="left")
            self._button(head, title, command, "danger").pack(side="right")
            tk.Label(row.content, text=desc, font=FONT_SMALL, bg=DANGER_WEAK,
                     fg=INK2, anchor="w", wraplength=170,
                     justify="left").pack(fill="x")

    # ---------- 页面：OCR ----------
    def _build_ocr(self) -> None:
        page = self.pages["ocr"]
        wrap = tk.Frame(page, bg=BG)
        wrap.pack(fill="both", expand=True)
        left = tk.Frame(wrap, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = tk.Frame(wrap, bg=BG)
        right.pack(side="right", fill="both", expand=True, padx=(8, 0))

        card1, body1 = self._card(left, "识别引擎状态", "来自 /health 与真实统计")
        card1.pack(fill="x")
        for label, key in (("引擎", "engine"), ("模型加载", "model"), ("今日处理", "today"),
                           ("正式归档", "archive"), ("待确认", "review"), ("参考库条目", "reference")):
            row = tk.Frame(body1, bg=SURFACE)
            row.pack(fill="x", pady=4)
            tk.Label(row, text=label, width=14, anchor="w", bg=SURFACE, fg=MUTED,
                     font=FONT_SMALL).pack(side="left")
            tk.Label(row, textvariable=self.stat_vars[key], bg=SURFACE, fg=INK,
                     font=FONT_BOLD, anchor="w").pack(side="left")
        self._button(body1, "刷新状态", self.refresh_ocr, "primary").pack(anchor="w", pady=(8, 0))

        card2, body2 = self._card(left, "检查与验证", "引擎自检 / 契约冻结")
        card2.pack(fill="both", expand=True, pady=(12, 0))
        self._field(body2, "引擎", self.engine_var, 18, values=["paddle", "stub", "noop"], readonly=True)
        self._field(body2, "DPI", self.dpi_var, 12)
        self._button(body2, "保存识别参数", self.save_config, "primary").pack(anchor="w", pady=(6, 0))
        self._button(body2, "模型预热自检", lambda: self.run_async(self.warmup_model), "ghost").pack(anchor="w", pady=(4, 0))
        self._button(body2, "契约冻结校验", lambda: self.run_async(self.check_contract), "ghost").pack(anchor="w", pady=(4, 0))
        tk.Label(body2, textvariable=self.contract_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL, wraplength=400, justify="left").pack(anchor="w", pady=(8, 0))

        card3, body3 = self._card(right, "运行指标", "OCR 自动运行痕迹")
        card3.pack(fill="x")
        tk.Label(body3, textvariable=self.ocr_info_var, bg=SURFACE, fg=INK2,
                 font=FONT_SMALL, wraplength=380, justify="left").pack(anchor="w")

        card4, body4 = self._card(right, "快捷入口", "跳转到 Web 管理界面")
        card4.pack(fill="x", pady=(12, 0))
        for text, path in (("人工确认队列", "/"), ("图纸资产库", "/"), ("流程定义", "/")):
            self._button(body4, text, lambda p=path: self.open_ui(p), "ghost").pack(side="left", padx=(0, 8), pady=4)
        self._button(body4, "打开图号参考库", self.open_reference, "ghost").pack(side="left", padx=(0, 8), pady=4)

        card5, body5 = self._card(right, "环境说明", "")
        card5.pack(fill="both", expand=True, pady=(12, 0))
        tk.Label(body5, text=(
            "推荐引擎：paddle（真实识别）\n"
            "默认 DPI：200；高分辨率图纸可试 300\n"
            "stub/noop 仅用于联调，不用于正式归档\n"
            "模型路径含中文时若加载失败，请改用纯 ASCII 缓存目录\n"
            "接口变更需 verify --approve 更新契约基线"
        ), bg=SURFACE, fg=MUTED, font=FONT_SMALL, justify="left", anchor="w").pack(anchor="w")

    # ---------- 页面：日志诊断 ----------
    def _build_logs(self) -> None:
        page = self.pages["logs"]
        card1, body1 = self._card(page, "运行日志", "service.log 与启动器事件")
        card1.pack(fill="both", expand=True)
        self.log_text = self._log_text(body1, height=18)
        bar = tk.Frame(body1, bg=SURFACE)
        bar.pack(fill="x", pady=(8, 0))
        self._button(bar, "打开 service.log", self.open_service_log, "ghost").pack(side="left")
        self._button(bar, "清空视图", lambda: self.log_text.delete("1.0", "end"), "ghost").pack(side="left", padx=(8, 0))

        card2, body2 = self._card(page, "诊断与契约", "报告中不含凭据")
        card2.pack(fill="x", pady=(12, 0))
        self._button(body2, "导出诊断报告", self.export_diagnostic, "primary").pack(side="left")
        self._button(body2, "契约冻结校验", lambda: self.run_async(self.check_contract), "ghost").pack(side="left", padx=(8, 0))
        self._button(body2, "打开诊断目录", lambda: core.open_path(core.DIAG_DIR), "ghost").pack(side="left", padx=(8, 0))
        tk.Label(body2, textvariable=self.contract_var, bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL, wraplength=760, justify="left").pack(anchor="w", pady=(8, 0))

    # ---------- 页面：设置 ----------
    def _build_settings(self) -> None:
        page = self.pages["settings"]
        wrap = tk.Frame(page, bg=BG)
        wrap.pack(fill="both", expand=True)
        left = tk.Frame(wrap, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = tk.Frame(wrap, bg=BG)
        right.pack(side="right", fill="both", expand=True, padx=(8, 0))

        card1, body1 = self._card(left, "常规", "本机用户级设置")
        card1.pack(fill="x")
        tk.Checkbutton(body1, text="开机自动启动控制台", variable=self.autostart_var,
                       bg=SURFACE, fg=INK2, font=FONT_SMALL, activebackground=SURFACE,
                       selectcolor=SURFACE).pack(anchor="w")
        tk.Checkbutton(body1, text="启动时自动检测更新（需配置在线更新源）", variable=self.auto_check_var,
                       bg=SURFACE, fg=INK2, font=FONT_SMALL, activebackground=SURFACE,
                       selectcolor=SURFACE).pack(anchor="w")
        self._button(body1, "保存设置并应用自启", self.apply_settings, "primary").pack(anchor="w", pady=(6, 0))
        self._button(body1, "打开配置目录", lambda: core.open_path(APP_DIR), "ghost").pack(anchor="w", pady=(4, 0))
        self._button(body1, "保存当前配置", self.save_config, "ghost").pack(anchor="w", pady=(4, 0))

        card_boot, body_boot = self._card(left, "启动方式", "启动器为主，bat 脚本为备份")
        card_boot.pack(fill="x", pady=(12, 0))
        boot_paths = core.web_ui_paths(self.cfg)
        version = core.web_ui_version(boot_paths["served"])
        tk.Label(body_boot, text=(
            f"主入口：本启动器「启动工作台」→ 服务 + Web UI V{version}\n"
            "备份方式：ocr-service 目录下的 bat 脚本（启动服务 / 一键自检 / 一键安装）\n"
            "独立界面：项目根目录的 WebUI-V4.html，可直接双击查看"
        ), bg=SURFACE, fg=INK2, font=FONT_SMALL, justify="left",
            anchor="w", wraplength=380).pack(anchor="w")
        self._button(body_boot, "打开备份脚本目录",
                     lambda: core.open_path(boot_paths["backup_scripts"]),
                     "ghost").pack(anchor="w", pady=(6, 0))

        card2, body2 = self._card(left, "安全边界", "监听地址与防火墙")
        card2.pack(fill="x", pady=(12, 0))
        tk.Label(body2, text=(
            "127.0.0.1：仅本机访问，最安全\n"
            "0.0.0.0：允许局域网访问，需要防火墙放行\n"
            "修改端口后，防火墙规则的 LocalPort 也要同步修改。\n"
            "API 访问统计可通过 /api/system/status 查看。"
        ), bg=SURFACE, fg=MUTED, font=FONT_SMALL, justify="left", anchor="w").pack(anchor="w")
        self._button(body2, "打开系统状态", lambda: self.open_ui("/api/system/status"), "ghost").pack(anchor="w", pady=(8, 0))

        card3, body3 = self._card(right, "危险区域", "二次验证后执行，均可从隔离区恢复")
        card3.set_outline("#fecaca")
        card3.pack(fill="x")
        rows = [
            ("前往数据管理", "删除 OCR / 删除 Web / 清空数据及恢复，统一在「数据管理」页操作",
             self.goto_data_page),
        ]
        for title, desc, command in rows:
            row = RoundedFrame(body3, radius=10, fill=DANGER_WEAK, outline="",
                               shadow=False, pad=5)
            self._rounded_frames.append(row)
            row.pack(fill="x", pady=(0, 4))
            head = tk.Frame(row.content, bg=DANGER_WEAK)
            head.pack(fill="x")
            soft = "恢复" in title or "前往" in title
            tk.Label(head, text=title, font=FONT_SMALL, bg=DANGER_WEAK,
                     fg=BRAND_DARK if soft else DANGER,
                     anchor="w").pack(side="left")
            self._button(head, title, command,
                         "soft" if soft else "danger").pack(side="right")
            tk.Label(row.content, text=desc, font=FONT_SMALL, bg=DANGER_WEAK,
                     fg=INK2, wraplength=360, justify="left",
                     anchor="w").pack(fill="x")

        card4, body4 = self._card(right, "关于", "")
        card4.pack(fill="x", pady=(12, 0))
        tk.Label(body4, text=(
            f"图纸识别归档中枢 Windows 控制台 v{LAUNCHER_VERSION}\n"
            f"项目目录：{self.cfg.get('base_dir')}\n"
            f"启动器目录：{APP_DIR}\n"
            "技术栈：Python 3.12 + tkinter + PyInstaller"
        ), bg=SURFACE, fg=MUTED, font=FONT_SMALL, justify="left", anchor="w",
           wraplength=380).pack(anchor="w")

    # ---------- 异步与日志 ----------
    def emit(self, message: str) -> None:
        self.log_queue.put(f"[{time.strftime('%H:%M:%S')}] {message}")

    def set_buttons(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for btn in self.action_buttons:
            if getattr(btn, "_keep_enabled", False) and not enabled:
                continue
            try:
                btn.configure(state=state)
            except tk.TclError:
                pass

    def run_async(self, func) -> None:
        if self.busy:
            self.emit("已有任务执行中，请稍候。")
            return
        self.busy = True
        self.set_buttons(False)

        def worker():
            try:
                func()
            except Exception as exc:
                self.emit(f"[异常] {type(exc).__name__}: {exc}")
            finally:
                self.busy = False
                self.after(0, lambda: self.set_buttons(True))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self) -> None:
        if core.consume_show_request():
            self.show_window()
        while True:
            try:
                message = self.log_queue.get_nowait()
            except queue.Empty:
                break
            for widget in (getattr(self, "log_text", None), getattr(self, "overview_log", None)):
                if widget is not None:
                    widget.insert("end", message + "\n")
                    widget.see("end")
        if time.time() - self.last_status > 3 and not self._poll_busy:
            self.last_status = time.time()
            self.request_status_refresh()
        self.after(250, self.poll)

    def request_status_refresh(self) -> None:
        """后台刷新状态；本地 HTTP 检查绝不在 UI 线程等待。"""
        if self._poll_busy:
            return
        self._poll_busy = True
        cfg = dict(self.cfg)
        proc = self.proc
        page = self.current_page

        def worker() -> None:
            snap = None
            stats = None
            try:
                snap = core.service_snapshot(cfg, proc)
                # 服务没起来时不再白等 dashboard/system 两个接口
                if snap.get("running") and page in ("overview", "ocr"):
                    try:
                        stats = core.ocr_overview(cfg)
                    except Exception:
                        stats = None
            except Exception as exc:
                self.emit(f"[状态] 刷新失败：{type(exc).__name__}: {exc}")
            self.after(0, lambda: self._apply_status(snap, stats))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_status(self, snap: dict | None, stats: dict | None) -> None:
        try:
            if snap is not None:
                self.pill_var.set(f"端口 {snap['port']}" + (" · 运行中" if snap["running"] else " · 未运行"))
                if snap["running"]:
                    self.status_var.set(f"服务运行中 · 端口 {snap['port']} · PID {snap['pid']} · 引擎 {snap['engine']}")
                else:
                    self.status_var.set(f"服务未运行 · 端口 {snap['port']}")
                self.stat_vars["service"].set("运行中" if snap["running"] else "未运行")
                self.stat_vars["port"].set(str(snap["port"]))
                self.stat_vars["engine"].set(str(snap["engine"]))
                self.stat_vars["model"].set("是" if snap["model_loaded"] else "否")
            if stats is not None:
                self.stat_vars["archive"].set(str(stats["archived_total"]))
                self.stat_vars["review"].set(str(stats["pending_review"]))
                self.stat_vars["today"].set(str(stats["today_processed"]))
                self.stat_vars["reference"].set(str(stats["reference_count"]))
                runs = stats["ocr_runs"]
                self.ocr_info_var.set(
                    f"总任务 {runs.get('total', 0)} · 成功 {runs.get('ok', 0)} · "
                    f"失败 {runs.get('failed', 0)} · 自动成功率 "
                    f"{float(stats['kpi'].get('auto_success_rate', 0)) * 100:.0f}%"
                )
        finally:
            self._poll_busy = False

    def refresh_stats(self) -> None:
        self.request_status_refresh()

    # ---------- 配置与服务 ----------
    def collect_config(self) -> dict:
        cfg = dict(self.cfg)
        cfg.update({
            "port": self.port_var.get().strip(),
            "host": self.host_var.get().strip() or "0.0.0.0",
            "engine": self.engine_var.get().strip() or "paddle",
            "dpi": self.dpi_var.get().strip(),
            "auto_open": bool(self.auto_var.get()),
            "archive_dir": self.archive_dir_var.get().strip(),
            "auto_check_update": bool(self.auto_check_var.get()),
            "source_type": self.source_var.get().strip(),
            "source_location": self.source_location_var.get().strip(),
            "source_match": self.source_match_var.get().strip(),
            "source_tag": self.source_tag_var.get().strip(),
            "autostart": bool(self.autostart_var.get()),
        })
        core.validate_config(cfg)
        return cfg

    def save_config(self) -> None:
        try:
            self.cfg = self.collect_config()
            core.save_config(self.cfg)
            self.save_secrets()
            self.emit(f"[配置] 已保存：端口 {self.cfg['port']} / {self.cfg['host']} / "
                      f"{self.cfg['engine']} / DPI {self.cfg['dpi']}")
        except ValueError as exc:
            messagebox.showwarning("配置无效", str(exc))

    def apply_settings(self) -> None:
        self.save_config()
        try:
            core.set_autostart(bool(self.autostart_var.get()))
            self.emit(f"[自启] 已{'开启' if self.autostart_var.get() else '关闭'}")
        except Exception as exc:
            messagebox.showerror("自启设置失败", str(exc))

    def apply_autostart(self) -> None:
        self.apply_settings()

    def start(self) -> None:
        self.cfg = self.collect_config()
        self.proc = core.start_service(self.cfg, self.proc, self.emit)
        self.after(0, self.refresh_stats)
        if bool(self.cfg.get("auto_open", True)):
            self.after(0, self.open_ui)

    def workbench(self) -> None:
        """主入口：启动服务并打开 V4 Web 工作台；服务已在跑则只打开界面。"""
        self.cfg = self.collect_config()
        port = int(self.cfg.get("port", 8811))
        if core.fetch_health(port, 2):
            self.emit(f"[工作台] 服务已在 {port} 端口运行，直接打开界面。")
        else:
            self.proc = core.start_service(self.cfg, self.proc, self.emit)
        paths = core.web_ui_paths(self.cfg)
        version = core.web_ui_version(paths["served"])
        self.emit(f"[工作台] Web UI V{version} · http://127.0.0.1:{port}/")
        self.after(0, self.open_ui)
        self.after(0, self.refresh_stats)

    def stop(self) -> None:
        self.proc = core.stop_service(self.cfg, self.proc, self.emit)
        self.after(0, self.refresh_stats)

    def restart(self) -> None:
        self.emit("[重启] 先停止，再启动 ...")
        self.stop()
        self.start()

    def open_ui(self, path: str = "/") -> None:
        url = f"http://127.0.0.1:{int(self.cfg.get('port', 8811))}{path}"
        webbrowser.open(url)
        self.emit(f"[界面] 已打开 {url}")

    def open_service_log(self) -> None:
        if not core.open_path(core.SERVICE_LOG):
            self.emit("[提示] 服务日志尚未生成。")

    def check_env(self) -> None:
        checks = core.environment_checks(self.cfg)
        for item in checks:
            self.emit(f"[{'OK' if item['ok'] else '缺失'}] {item['name']}：{item['detail']}")
        self.after(0, lambda: self._fill_env(checks))
        failed = sum(1 for item in checks if not item["ok"])
        self.env_summary_var.set(f"{len(checks) - failed}/{len(checks)} 项通过")

    def _fill_env(self, checks: list[dict]) -> None:
        tree = getattr(self, "env_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for item in checks:
            tree.insert("", "end", values=(item["name"], "OK" if item["ok"] else "缺失", item["detail"]))

    def export_diagnostic(self) -> None:
        try:
            path = core.diagnostic_report(self.cfg, self.proc)
            self.emit(f"[诊断] 报告已生成：{path}")
        except Exception as exc:
            messagebox.showerror("诊断失败", str(exc))

    # ---------- 部署 ----------
    def goto_data_page(self) -> None:
        self.show_page("data")

    def save_source_config(self) -> None:
        self.save_config()
        self._auto_update_done = False
        self.emit("[配置] 更新源已保存；自动检测将在下次启动时生效。")

    def choose_archive_dir(self) -> None:
        path = filedialog.askdirectory(title="选择归档目录（只读统计/打开）")
        if not path:
            return
        self.archive_dir_var.set(path)
        self.save_config()
        self.refresh_inventory()
        self.emit(f"[配置] 归档目录：{path}")

    def clear_archive_dir(self) -> None:
        self.archive_dir_var.set("")
        self.save_config()
        self.refresh_inventory()
        self.emit("[配置] 已清除自定义归档目录，恢复默认统计")

    def deploy_web_flow(self) -> None:
        initial = str(core.DOWNLOAD_DIR if core.DOWNLOAD_DIR.is_dir() else APP_DIR)
        path = filedialog.askopenfilename(title="选择 Web 部署包 (.zip)", initialdir=initial,
                                          filetypes=[("ZIP 包", "*.zip")])
        if path:
            self.run_async(lambda: self._deploy_web_worker(Path(path)))

    def _deploy_web_worker(self, zip_path: Path) -> None:
        try:
            result = core.deploy_web(self.cfg, zip_path, self.emit, align_archive=True)
            self.emit(f"[部署] Web 完成：V{result['version']} · {len(result['copied'])} 个文件")
            self.after(0, lambda: (self._sync_archive_var(), self.refresh_inventory(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[部署] Web 失败：{type(exc).__name__}: {exc}")

    def deploy_ocr_flow(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("部署 OCR 资源")
        dialog.configure(bg=SURFACE)
        dialog.geometry("460x230")
        dialog.transient(self)
        tk.Label(dialog, text="选择资源类型与本地 zip（不填则一键部署时从更新源拉取）",
                 bg=SURFACE, fg=INK, font=FONT_BOLD, wraplength=400,
                 justify="left").pack(padx=20, pady=(18, 8), anchor="w")
        target = tk.StringVar(value="wheels")
        row = tk.Frame(dialog, bg=SURFACE)
        row.pack(padx=20, anchor="w")
        ttk.Combobox(row, textvariable=target, values=["wheels", "models", "runtime"],
                     width=14, state="readonly").pack(side="left")
        path_var = tk.StringVar(value="")
        tk.Entry(row, textvariable=path_var, width=30, font=FONT_SMALL).pack(side="left", padx=(8, 0))

        def choose():
            path = filedialog.askopenfilename(title="选择资源包 (.zip)",
                                              filetypes=[("ZIP 包", "*.zip")])
            if path:
                path_var.set(path)

        bar = tk.Frame(dialog, bg=SURFACE)
        bar.pack(padx=20, pady=(10, 0), anchor="w")
        RoundedButton(bar, "选择文件", choose, kind="ghost").pack(side="left")
        RoundedButton(bar, "取消", dialog.destroy, kind="ghost").pack(side="left", padx=(8, 0))

        def confirm():
            if not path_var.get().strip():
                messagebox.showwarning("未选择文件", "请选择本地 zip。", parent=dialog)
                return
            dialog.destroy()
            chosen, value = target.get(), path_var.get().strip()
            self.run_async(lambda: self._deploy_ocr_worker(chosen, Path(value)))

        RoundedButton(bar, "开始部署", confirm, kind="primary").pack(side="left", padx=(8, 0))

    def _deploy_ocr_worker(self, target: str, zip_path: Path) -> None:
        try:
            result = core.deploy_ocr_resources(self.cfg, zip_path, target, self.emit, align_archive=True)
            self.emit(f"[部署] {target} 完成：{result['files']} 个文件 → {result['dest']}")
            self.after(0, lambda: (self._sync_archive_var(), self.refresh_inventory(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[部署] {target} 失败：{type(exc).__name__}: {exc}")

    def _sync_archive_var(self) -> None:
        self.archive_dir_var.set(str(self.cfg.get("archive_dir") or ""))

    def online_deploy_ocr(self) -> None:
        """在线一键部署：使用当前更新源拉取 wheels/models，缺运行时自动下载。"""
        try:
            source = self.build_source()
        except ValueError as exc:
            messagebox.showwarning("更新源配置无效", str(exc))
            return
        if source is None:
            messagebox.showinfo("需要在线更新源", "请先在「更新源」配置 GitHub Releases 或 WebDAV。")
            return
        self.save_config()
        self.save_secrets()
        self.emit(f"[部署] 在线一键部署开始（来源：{source.source}）")
        self.run_async(lambda: self._deploy_ocr_all_worker(source))

    def _deploy_ocr_all_worker(self, source) -> None:
        try:
            result = core.deploy_ocr_all(
                self.cfg, source=source, on_log=self.emit,
                cancel_event=self.cancel_event, align_archive=True)
            failed = result["failed"]
            if failed:
                self.emit(f"[部署] 以下检查未通过：{', '.join(failed)}")
            else:
                self.emit("[部署] 全部环境检查通过。")
            self.after(0, lambda: (self._sync_archive_var(), self.refresh_inventory(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[部署] 在线一键部署失败：{type(exc).__name__}: {exc}")

    def auto_update_check(self) -> None:
        if getattr(self, "_auto_update_done", False):
            return
        self._auto_update_done = True
        self.run_async(self._auto_update_worker)

    def _auto_update_worker(self) -> None:
        result = core.auto_check_update(self.cfg, self.secrets)
        if result["status"] != "found":
            self.emit(f"[自动更新] {result['detail']}")
            return
        detail = result["detail"]
        self.after(0, lambda: self.update_info_var.set(detail + " · 自动检测"))
        self.emit(f"[自动更新] {detail}；请到「下载与更新」确认后下载。")

    # ---------- 更新 ----------
    def save_secrets(self) -> None:
        core.atomic_write_json(core.SECRETS_PATH, {
            "github_token": self.source_user_var.get().strip()
            if self.source_var.get() == "GitHub Releases" else self.secrets.get("github_token", ""),
            "webdav_user": self.source_user_var.get().strip()
            if self.source_var.get() == "WebDAV" else self.secrets.get("webdav_user", ""),
            "webdav_password": self.source_pass_var.get()
            if self.source_var.get() == "WebDAV" else self.secrets.get("webdav_password", ""),
        })
        self.secrets = core.load_json(core.SECRETS_PATH, {})

    def build_source(self):
        kind = self.source_var.get()
        location = self.source_location_var.get().strip()
        user = self.source_user_var.get().strip()
        match = self.source_match_var.get().strip()
        tag = self.source_tag_var.get().strip()
        if kind == "GitHub Releases":
            owner, _, repo = location.partition("/")
            return update_sources.GitHubSource(owner, repo, token=user,
                                               asset_pattern=match or r"\.zip$", tag=tag)
        if kind == "WebDAV":
            return update_sources.WebDAVSource(location, username=user,
                                               password=self.source_pass_var.get(),
                                               manifest_name=match or "manifest.json")
        return None

    def check_update(self) -> None:
        try:
            source = self.build_source()
        except ValueError as exc:
            messagebox.showwarning("更新源配置无效", str(exc))
            return
        if source is None:
            messagebox.showinfo("直链/本地", "请直接在【更新包地址】填写 URL、file:// 或本地路径。")
            return
        self.save_secrets()
        self.run_async(lambda: self._check_worker(source))

    def _check_worker(self, source) -> None:
        try:
            info = source.latest()
            self.current_headers = info.headers
            self.after(0, lambda: self.url_var.set(info.url))
            self.after(0, lambda: self.sha_var.set(info.sha256))
            detail = (f"发现 {info.version or '未知版本'} · {info.name} · {info.size or '?'} 字节"
                      + (" · 已带 SHA256" if info.sha256 else " · 无 SHA256，下载后仅记录"))
            self.after(0, lambda: self.update_info_var.set(detail))
            self.emit(f"[更新源] {source.source}：{detail}")
            if info.notes:
                self.emit(f"[更新源] {info.notes[:160]}")
        except Exception as exc:
            self.after(0, lambda: self.update_info_var.set("检查失败"))
            self.emit(f"[更新源] 失败：{type(exc).__name__}: {exc}")

    def start_download(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("缺少地址", "请填写更新包地址。")
            return
        self.cancel_event = threading.Event()
        self.progress_download.configure(value=0)
        self.dl_status_var.set("准备中")
        self.run_async(self._download_worker)

    def _download_worker(self) -> None:
        def on_progress(done: int, total: int, speed: float) -> None:
            pct = done / total * 100 if total else 0
            self.after(0, lambda: (
                self.progress_download.configure(value=pct),
                self.dl_status_var.set(f"{done}/{total} 字节 · {speed / 1024:.0f} KB/s"),
            ))
        try:
            result = downloader.download(
                self.url_var.get().strip(), core.DOWNLOAD_DIR,
                expected_sha256=self.sha_var.get().strip(),
                extra_headers={} if self.source_var.get() == "直链/本地" else self.current_headers,
                cancel_event=self.cancel_event, progress=on_progress,
            )
            self.after(0, lambda: self.progress_download.configure(value=100))
            self.after(0, lambda: self.dl_status_var.set("下载完成"))
            self.emit(f"[下载] 完成：{result['path']} · SHA256 {result['sha256']} · "
                      f"{result['bytes']} 字节" + ("（断点续传）" if result["resumed"] else ""))
        except downloader.DownloadCancelled:
            self.after(0, lambda: self.dl_status_var.set("已取消"))
            self.emit("[下载] 已取消，.part 保留，下次可续传。")
        except Exception as exc:
            self.after(0, lambda: self.dl_status_var.set("失败"))
            self.emit(f"[下载] 失败：{type(exc).__name__}: {exc}")

    def cancel_download(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.emit("[下载] 已发送取消请求。")

    def verify_download(self) -> None:
        initial = str(core.DOWNLOAD_DIR if core.DOWNLOAD_DIR.is_dir() else APP_DIR)
        path = filedialog.askopenfilename(title="选择要校验的文件", initialdir=initial)
        if not path:
            return
        digest = downloader.sha256_file(Path(path))
        expected = self.sha_var.get().strip()
        if expected and digest.lower() != expected.lower():
            self.emit(f"[校验] 不匹配：文件 {digest} / 期望 {expected}")
        else:
            self.emit(f"[校验] 通过：{Path(path).name} · SHA256 {digest}")

    def open_downloads(self) -> None:
        core.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        core.open_path(core.DOWNLOAD_DIR)

    def apply_update(self) -> None:
        if core.fetch_health(int(self.cfg.get("port", 8811)), 1):
            messagebox.showwarning("请先停止服务", "应用更新前请先停止 OCR 服务。")
            return
        initial = str(core.DOWNLOAD_DIR if core.DOWNLOAD_DIR.is_dir() else APP_DIR)
        path = filedialog.askopenfilename(title="选择更新包 (.zip)", initialdir=initial,
                                          filetypes=[("ZIP 更新包", "*.zip")])
        if path:
            self.run_async(lambda: self._apply_worker(Path(path)))

    def _apply_worker(self, zip_path: Path) -> None:
        try:
            result = downloader.apply_update(zip_path, Path(self.cfg["base_dir"]),
                                             backup_dir=core.BACKUP_DIR)
            self.emit(f"[更新] 已应用：复制 {result['copied']} 个文件；备份 {result['backup']}")
            self.emit("[更新] data/ 与 runtime 未改动；若更新涉及启动器本身，请重启启动器。")
        except Exception as exc:
            self.emit(f"[更新] 失败：{type(exc).__name__}: {exc}")

    def refresh_backups(self) -> None:
        tree = getattr(self, "backup_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for item in core.list_backups():
            tree.insert("", "end", iid=item["path"],
                        values=(item["name"], item["size"], item["mtime"]))

    def restore_selected_backup(self) -> None:
        selected = self.backup_tree.selection()
        if not selected:
            messagebox.showinfo("未选择", "请先选择一个备份文件。")
            return
        path = Path(selected[0])
        if not messagebox.askyesno("确认恢复", f"将用 {path.name} 覆盖程序文件（data/runtime 不覆盖）。继续？"):
            return
        self.run_async(lambda: self._restore_backup_worker(path))

    def _restore_backup_worker(self, path: Path) -> None:
        try:
            result = core.restore_backup_zip(path, self.cfg)
            self.emit(f"[恢复] 已从 {path.name} 恢复 {result['copied']} 个程序文件。")
        except Exception as exc:
            self.emit(f"[恢复] 失败：{type(exc).__name__}: {exc}")

    def restore_backup_dialog(self) -> None:
        path = filedialog.askopenfilename(title="选择备份包", initialdir=str(core.BACKUP_DIR),
                                          filetypes=[("ZIP 备份", "*.zip")])
        if path and messagebox.askyesno("确认恢复", "将恢复程序文件，data/runtime 不覆盖。继续？"):
            self.run_async(lambda: self._restore_backup_worker(Path(path)))

    def open_backups(self) -> None:
        core.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        core.open_path(core.BACKUP_DIR)

    # ---------- 数据管理 ----------
    def refresh_inventory(self) -> None:
        tree = getattr(self, "inventory_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for item in core.folder_inventory(self.cfg):
            tree.insert("", "end", iid=item["path"],
                        values=(item["name"], item["path"], item["files"], item["size"]))

    def open_selected_inventory(self) -> None:
        selected = self.inventory_tree.selection()
        if not selected:
            messagebox.showinfo("未选择", "请先选择一个目录。")
            return
        if not core.open_path(Path(selected[0])):
            messagebox.showinfo("目录不存在", str(selected[0]))

    def backup_data_now(self) -> None:
        result = core.backup_data(self.cfg)
        self.emit(f"[备份] 数据备份完成：{result['path']} · {result['files']} 个文件 · {result['bytes']} 字节")
        self.refresh_backups()

    def refresh_quarantine(self) -> None:
        tree = getattr(self, "quarantine_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for item in core.list_quarantine():
            label = {"server_delete": "删除服务器", "ocr_delete": "删除 OCR",
                     "web_delete": "删除 Web", "data_clear": "清空数据"}.get(
                         item.get("kind"), item.get("kind", "未知"))
            tree.insert("", "end", iid=item["manifest_path"],
                        values=(label, item.get("folder", "-"), item.get("created_at", "-")))

    def restore_selected_quarantine(self) -> None:
        selected = self.quarantine_tree.selection()
        if not selected:
            messagebox.showinfo("未选择", "请先选择一个隔离批次。")
            return
        self._restore_quarantine(Path(selected[0]))

    def _restore_quarantine(self, manifest: Path) -> None:
        if not messagebox.askyesno("确认恢复", "将把隔离内容恢复到原位置；若目标已有文件会拒绝覆盖。继续？"):
            return
        self.run_async(lambda: self._restore_quarantine_worker(manifest))

    def _restore_quarantine_worker(self, manifest: Path) -> None:
        try:
            result = core.restore_quarantine(manifest)
            self.emit(f"[恢复] 已恢复隔离项：{result}")
            self.after(0, lambda: (self.refresh_inventory(), self.refresh_quarantine()))
        except Exception as exc:
            self.emit(f"[恢复] 失败：{type(exc).__name__}: {exc}")

    def open_quarantine(self) -> None:
        core.QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
        core.open_path(core.QUARANTINE_DIR)

    def confirm_danger(self, title: str, message: str, phrase: str) -> bool:
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)
        dialog.configure(bg=SURFACE)
        tk.Label(dialog, text=title, font=FONT_BOLD, bg=SURFACE, fg=DANGER).pack(anchor="w", padx=20, pady=(18, 6))
        tk.Label(dialog, text=message, bg=SURFACE, fg=INK2, font=FONT_SMALL,
                 wraplength=430, justify="left", anchor="w").pack(anchor="w", padx=20)
        tk.Label(dialog, text=f"请输入「{phrase}」确认：", bg=SURFACE, fg=MUTED,
                 font=FONT_SMALL, anchor="w").pack(anchor="w", padx=20, pady=(14, 4))
        entry = tk.Entry(dialog, width=30, highlightthickness=1, highlightbackground=LINE,
                         relief="flat", font=FONT_SMALL)
        entry.pack(padx=20, anchor="w")
        entry.focus_set()
        result = {"ok": False}

        def confirm():
            if entry.get().strip() == phrase:
                result["ok"] = True
                dialog.destroy()
            else:
                messagebox.showwarning("确认文本不匹配", f"请输入「{phrase}」", parent=dialog)

        bar = tk.Frame(dialog, bg=SURFACE)
        bar.pack(fill="x", padx=20, pady=(18, 18))
        RoundedButton(bar, "取消", dialog.destroy, kind="ghost").pack(side="right")
        RoundedButton(bar, "确认执行", confirm, kind="danger").pack(side="right", padx=(0, 8))
        self.wait_window(dialog)
        return result["ok"]

    def clear_data_flow(self) -> None:
        message = ("将停止服务，并把项目根 data/、OCR 归档、业务数据库移入隔离区；\n"
                   "流程配置 flow_definition.json、运行时、模型、wheels、.workbuddy 均保留。\n"
                   "操作可从「隔离区」恢复，不会直接物理删除。")
        if self.confirm_danger("清空数据", message, "清空数据"):
            self.run_async(self._clear_data_worker)

    def _clear_data_worker(self) -> None:
        try:
            result = core.clear_data(self.cfg, self.stop)
            self.emit(f"[危险操作] 数据已清空并移入隔离区：{result['moved']} 项 / "
                      f"{result['files']} 文件 / {core.human_size(result['bytes'])}")
            self.after(0, lambda: (self.refresh_inventory(), self.refresh_quarantine(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[危险操作] 清空数据失败：{type(exc).__name__}: {exc}")

    def delete_ocr_flow(self) -> None:
        message = ("将停止服务，并把整个 ocr-service（含运行时、模型、wheels、数据）\n"
                   "移入隔离区；项目根 data/ 与启动器配置保留。\n"
                   "服务将无法启动，直到从隔离区恢复。不会直接物理删除。")
        if self.confirm_danger("删除 OCR", message, "删除 OCR"):
            self.run_async(self._delete_ocr_worker)

    def _delete_ocr_worker(self) -> None:
        try:
            result = core.delete_ocr(self.cfg, self.stop)
            self.emit(f"[危险操作] OCR 已整体移入隔离区：{result['files']} 文件 / "
                      f"{core.human_size(result['bytes'])}")
            self.after(0, lambda: (self.refresh_inventory(), self.refresh_quarantine(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[危险操作] 删除 OCR 失败：{type(exc).__name__}: {exc}")

    def delete_web_flow(self) -> None:
        message = ("将停止服务，并把服务端首页（界面.html）与根目录独立界面（WebUI-V4.html）\n"
                   "移入隔离区；OCR 引擎与业务数据不动。\n"
                   "可从「隔离区」恢复。不会直接物理删除。")
        if self.confirm_danger("删除 Web", message, "删除 Web"):
            self.run_async(self._delete_web_worker)

    def _delete_web_worker(self) -> None:
        try:
            result = core.delete_web(self.cfg, self.stop)
            self.emit(f"[危险操作] Web 已移入隔离区：{result['files']} 个文件")
            self.after(0, lambda: (self.refresh_inventory(), self.refresh_quarantine(), self.refresh_stats()))
        except Exception as exc:
            self.emit(f"[危险操作] 删除 Web 失败：{type(exc).__name__}: {exc}")

    def restore_latest_flow(self) -> None:
        items = core.list_quarantine()
        if not items:
            messagebox.showinfo("无记录", "没有可恢复的隔离记录。")
            return
        self._restore_quarantine(Path(items[0]["manifest_path"]))

    def restore_server_flow(self) -> None:
        items = core.list_quarantine("server_delete")
        if not items:
            messagebox.showinfo("无记录", "没有可恢复的服务器隔离记录。")
            return
        self._restore_quarantine(Path(items[0]["manifest_path"]))

    def restore_data_flow(self) -> None:
        items = core.list_quarantine("data_clear")
        if not items:
            messagebox.showinfo("无记录", "没有可恢复的数据隔离记录。")
            return
        self._restore_quarantine(Path(items[0]["manifest_path"]))

    # ---------- OCR ----------
    def refresh_ocr(self) -> None:
        self.refresh_stats()

    def warmup_model(self) -> None:
        result = core.warmup(self.cfg)
        self.emit(f"[OCR] 预热自检：{result if result else '无响应（服务可能未启动）'}")

    def check_contract(self) -> None:
        result = core.contract_check(self.cfg)
        self.contract_var.set(result["output"][:300])
        self.emit(f"[契约] {'通过' if result['ok'] else '失败'}：{result['output'].splitlines()[-1:]}")
        if not result["ok"]:
            self.emit("[契约] 接口变更需评审后运行 verify --approve 更新基线。")

    def open_reference(self) -> None:
        path = Path(self.cfg["base_dir"]) / "data" / "reference"
        if not core.open_path(path):
            self.emit("[提示] 参考库目录不存在（可能已清空）。")

    # ---------- 窗口 ----------
    def show_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def on_close(self) -> None:
        if self.tray_icon is not None:
            self.withdraw()
            self.emit("[提示] 已最小化到托盘。")
        else:
            self.quit_app()

    def quit_app(self) -> None:
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.destroy()
