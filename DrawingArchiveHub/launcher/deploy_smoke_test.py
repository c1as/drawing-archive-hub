"""部署/归档/删除 OCR 冒烟测试：全部在临时目录，不触碰真实项目。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launcher_core as c  # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'} {name}" + (f" | {detail}" if detail else ""))


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # 隔离配置写入，避免测试污染真实 launcher_config.json
        original_config_path = c.CONFIG_PATH
        c.CONFIG_PATH = root / "launcher_config.json"
        base = root / "project"
        (base / "ocr-service").mkdir(parents=True)
        (base / "ocr-service" / "data").mkdir()
        (base / "ocr-service" / "app").mkdir()
        (base / "data").mkdir()
        (base.parent / "图纸识别归档中枢-WebUI-V4.html").write_text("old", encoding="utf-8")
        (base / "ocr-service" / "界面.html").write_text("<html>old</html>", encoding="utf-8")
        (base / "ocr-service" / "requirements-all.txt").write_text("fastapi\n", encoding="utf-8")
        cfg = {
            "base_dir": str(base),
            "port": 8811,
            "archive_dir": str(root / "custom_archive"),
            "auto_check_update": False,
        }
        (root / "custom_archive").mkdir()
        (root / "custom_archive" / "a.pdf").write_bytes(b"%PDF test")

        inv = {item["name"]: item for item in c.folder_inventory(cfg)}
        check("自定义归档目录统计", inv.get("自定义归档", {}).get("files") == 1,
              str(inv.get("自定义归档")))
        check("自定义归档只读", c.configured_archive(cfg) == root / "custom_archive")

        web_zip = make_zip(root / "web.zip", {
            "package/界面.html": b"<html><head><title>OCR V4.0</title></head><body>new-v4</body></html>",
            "package/readme.txt": b"skip",
        })
        result = c.deploy_web(cfg, web_zip, lambda msg: None)
        expected_web = "<html><head><title>OCR V4.0</title></head><body>new-v4</body></html>"
        check("Web 部署覆盖界面.html",
              (base / "ocr-service" / "界面.html").read_text(encoding="utf-8") == expected_web)
        check("Web 部署同步独立文件",
              (base.parent / "图纸识别归档中枢-WebUI-V4.html").read_text(encoding="utf-8") == expected_web)
        check("Web 部署前备份", Path(result["backup"]).is_file())
        check("Web 版本识别", result["version"] == "4.0", str(result["version"]))

        wheels_zip = make_zip(root / "wheels.zip", {"fastapi-0.1.0-py3-none-any.whl": b"x"})
        result = c.deploy_ocr_resources(cfg, wheels_zip, "wheels", lambda msg: None)
        check("OCR 资源部署 wheels",
              (base / "ocr-service" / "wheels" / "fastapi-0.1.0-py3-none-any.whl").is_file()
              and result["files"] == 1)

        before = c.QUARANTINE_DIR
        c.QUARANTINE_DIR = root / "quarantine"
        try:
            (base / "ocr-service" / "models").mkdir()
            result = c.delete_ocr(cfg)
            check("删除 OCR 整体隔离", not (base / "ocr-service").exists())
            check("删除 OCR 保留项目 data", (base / "data").is_dir())
            check("删除 OCR 写入清单",
                  json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))["kind"] == "ocr_delete")
            items = c.list_quarantine("ocr_delete")
            check("隔离区列出 OCR", len(items) == 1)
            c.restore_quarantine(Path(items[0]["manifest_path"]))
            check("恢复 OCR", (base / "ocr-service" / "app").is_dir()
                  and (base / "ocr-service" / "models").is_dir())
        finally:
            c.QUARANTINE_DIR = before

        check("未配置在线源时自动检测跳过",
              c.auto_check_update({"source_type": "直链/本地"}, {})["status"] == "skip")

        # 部署后自动对接归档目录
        (base / "ocr-service" / "data" / "archive" / "formal").mkdir(parents=True, exist_ok=True)
        cfg2 = dict(cfg)
        cfg2["archive_dir"] = ""
        aligned = c.align_archive_after_deploy(cfg2)
        check("归档目录自动对接", aligned["changed"]
              and cfg2["archive_dir"] == str(base / "ocr-service" / "data" / "archive"),
              cfg2["archive_dir"])

        # 删除 Web 与恢复
        c.QUARANTINE_DIR = root / "quarantine"
        result = c.delete_web(cfg2)
        check("删除 Web 隔离两个界面", not (base / "ocr-service" / "界面.html").exists()
              and not (base.parent / "图纸识别归档中枢-WebUI-V4.html").exists()
              and result["files"] == 2)
        web_items = c.list_quarantine("web_delete")
        check("隔离区列出 Web", len(web_items) == 1)
        c.restore_quarantine(Path(web_items[0]["manifest_path"]))
        check("恢复 Web", (base / "ocr-service" / "界面.html").is_file()
              and (base.parent / "图纸识别归档中枢-WebUI-V4.html").is_file())

        c.CONFIG_PATH = original_config_path

    print(f"\n结果：{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
