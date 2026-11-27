"""图纸识别归档中枢 · Windows 启动器入口。

界面在 launcher_ui.py，核心能力在 launcher_core.py；本文件只负责启动与兼容旧调用。
"""
from __future__ import annotations

import sys
from pathlib import Path

import launcher_core as core
from launcher_version import __version__ as LAUNCHER_VERSION
from launcher_ui import LauncherApp

APP_DIR = core.APP_DIR
BASE = Path(core.load_config()["base_dir"])

# 兼容旧脚本里 from launcher import LauncherApp 的写法
__all__ = ["LauncherApp", "APP_DIR", "BASE", "main"]


def main() -> int:
    if sys.version_info < (3, 10):
        print("需要 Python 3.10 及以上（推荐 3.12.5，带 tkinter）")
        return 1
    if "--smoke" not in sys.argv and not core.acquire_single_instance():
        # 已有实例：只发唤醒请求，不新开窗口
        core.request_show_window()
        return 0
    app = LauncherApp()
    if "--smoke" in sys.argv:
        marker = core.APP_DIR / "_exe_smoke.txt"
        marker.write_text(f"ok base={app.cfg['base_dir']} version={LAUNCHER_VERSION}", encoding="utf-8")
        app.after(600, app.destroy)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
