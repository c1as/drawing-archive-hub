"""高危维护操作冒烟测试：删除服务器 / 清空数据 / 隔离恢复 / 备份。

全部在临时目录中进行，不触碰真实项目数据。
"""
from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path

import launcher_core as core

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def make_project(root: Path) -> Path:
    base = root / "project"
    service = base / "ocr-service"
    (service / "app").mkdir(parents=True)
    (service / "runtime").mkdir()
    (service / "models").mkdir()
    (service / "wheels").mkdir()
    (service / "data" / "archive" / "formal").mkdir(parents=True)
    (service / "data" / "archive" / "raw").mkdir(parents=True)
    (service / "data" / "archive" / "review" / "unassigned").mkdir(parents=True)
    (base / "data" / "reference").mkdir(parents=True)
    (base / ".workbuddy" / "memory").mkdir(parents=True)
    (service / "run.py").write_text("# fake", encoding="utf-8")
    (service / "data" / "flow_definition.json").write_text("{}", encoding="utf-8")
    (service / "data" / "archive_index.db").write_bytes(b"fake-db")
    (service / "data" / "archive" / "formal" / "T1.pdf").write_bytes(b"pdf")
    (base / "data" / "batches.db").write_bytes(b"fake-db")
    (base / "data" / "reference" / "零件图号参考库.csv").write_text("图号,名称\nT1,法兰\n", encoding="utf-8")
    (base / ".workbuddy" / "memory" / "MEMORY.md").write_text("must survive", encoding="utf-8")
    (service / "runtime" / "keep.txt").write_text("runtime", encoding="utf-8")
    (service / "models" / "keep.txt").write_text("models", encoding="utf-8")
    (service / "wheels" / "keep.whl").write_text("wheel", encoding="utf-8")
    return base


def main() -> int:
    temp = Path(tempfile.mkdtemp(prefix="dah_maintenance_"))
    old_app_dir = core.APP_DIR
    old_quarantine = core.QUARANTINE_DIR
    old_backup = core.BACKUP_DIR
    try:
        base = make_project(temp)
        core.APP_DIR = temp / "launcher_app"
        core.APP_DIR.mkdir()
        core.QUARANTINE_DIR = core.APP_DIR / "quarantine"
        core.BACKUP_DIR = core.APP_DIR / "backups"
        cfg = {"base_dir": str(base), "port": 8811, "host": "127.0.0.1",
               "engine": "paddle", "dpi": 200}

        stopped = []
        deleted = core.delete_server(cfg, lambda: stopped.append("server"))
        record("删除服务器前强制停服", stopped == ["server"])
        record("服务端已移出原位置", not (base / "ocr-service").exists())
        record("删除服务器生成隔离清单", Path(deleted["manifest"]).is_file(), Path(deleted["manifest"]).name)
        record("项目根 data 保留", (base / "data" / "batches.db").is_file())
        record(".workbuddy 未受影响", (base / ".workbuddy" / "memory" / "MEMORY.md").is_file())
        restored = core.restore_quarantine(Path(deleted["manifest"]))
        record("服务器可从隔离区恢复", (base / "ocr-service" / "run.py").is_file(), str(restored))

        stopped.clear()
        cleared = core.clear_data(cfg, lambda: stopped.append("data"))
        record("清空数据前强制停服", stopped == ["data"])
        record("数据库已清空", not (base / "data" / "batches.db").exists()
               and not (base / "ocr-service" / "data" / "archive_index.db").exists())
        record("参考库已清空", not (base / "data" / "reference" / "零件图号参考库.csv").exists())
        record("归档已清空", not (base / "ocr-service" / "data" / "archive" / "formal" / "T1.pdf").exists())
        record("流程配置保留", (base / "ocr-service" / "data" / "flow_definition.json").is_file())
        record("运行时/模型/wheels 保留", all((base / "ocr-service" / p).exists()
               for p in ("runtime/keep.txt", "models/keep.txt", "wheels/keep.whl")))
        record(".workbuddy 仍保留", (base / ".workbuddy" / "memory" / "MEMORY.md").is_file())
        record("清空数据生成隔离清单", Path(cleared["manifest"]).is_file())
        core.restore_quarantine(Path(cleared["manifest"]))
        record("业务数据可从隔离区恢复", (base / "data" / "batches.db").is_file()
               and (base / "ocr-service" / "data" / "archive" / "formal" / "T1.pdf").is_file())

        backup = core.backup_data(cfg)
        with zipfile.ZipFile(backup["path"]) as archive:
            names = archive.namelist()
        record("数据备份包含业务文件", "data/batches.db" in names
               and "ocr-service/data/archive_index.db" in names, backup["path"])
        record("备份不含流程配置与运行时", "ocr-service/data/flow_definition.json" not in names
               and not any("runtime/" in n for n in names))

        try:
            core._assert_within(base / ".workbuddy" / "memory", base)
            record("拒绝操作 .workbuddy", False)
        except ValueError:
            record("拒绝操作 .workbuddy", True)

        kinds = {item["kind"] for item in core.list_quarantine()}
        record("隔离清单按类型可枚举", kinds == {"data_clear", "server_delete"}, str(kinds))
        return 0 if all(ok for _, ok, _ in results) else 1
    finally:
        core.APP_DIR = old_app_dir
        core.QUARANTINE_DIR = old_quarantine
        core.BACKUP_DIR = old_backup
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
