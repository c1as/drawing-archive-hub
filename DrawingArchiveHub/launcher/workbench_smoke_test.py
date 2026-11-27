"""验证整合：Web UI V4 文件、服务首页、工作台启动链路。不依赖 GUI。"""
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import launcher_core as core  # noqa: E402

passed = 0
failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))
    else:
        failed += 1
        print(f"[FAIL] {name}" + (f" — {detail}" if detail else ""))


cfg = core.load_config()
paths = core.web_ui_paths(cfg)
port = int(cfg.get("port", 8811))

# 1) V4 首页与独立单文件
served_version = core.web_ui_version(paths["served"])
check("服务首页为 V4", served_version == "4.0", f"V{served_version}")
check("独立 WebUI 单文件存在", paths["standalone"].is_file(), str(paths["standalone"]))
standalone_version = core.web_ui_version(paths["standalone"])
check("独立单文件为 V4", standalone_version == "4.0", f"V{standalone_version}")

# 2) 环境检查包含 Web UI 版本项
checks = core.environment_checks(cfg)
ui_item = next((c for c in checks if c["name"] == "Web UI 首页"), None)
check("环境检查含 Web UI 首页项", ui_item is not None)
check("环境检查判定 V4 通过", bool(ui_item and ui_item["ok"]),
      ui_item["detail"] if ui_item else "")

# 3) 备份脚本仍在（作为备用启动方式）
scripts = ["启动服务.bat", "一键自检.bat", "一键安装.bat", "环境诊断.bat"]
missing = [s for s in scripts if not (paths["backup_scripts"] / s).is_file()]
check("备份 bat 脚本保留", not missing, f"缺失 {missing}" if missing else ", ".join(scripts))

# 4) 工作台链路：健康检查函数可用（不实际起服务，避免干扰现有进程）
try:
    health = core.fetch_health(port, 2)
    check("健康检查接口可用", health is None or isinstance(health, dict),
          "已在运行" if health else "当前未运行（工作台会负责启动）")
except Exception as exc:
    check("健康检查接口可用", False, str(exc))

print(f"\n结果：{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
