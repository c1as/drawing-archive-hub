"""验收十一：容量监控 + 增量备份 + 告警（不自动删除）。"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from mod_ops import BackupService, CapacityMonitor, OpsStore  # noqa: E402


def test_capacity_measure_and_alerts(tmp_path):
    store = OpsStore(str(tmp_path / "ops.db"))
    root = tmp_path / "archive"
    (root / "HT-2380").mkdir(parents=True)
    (root / "HT-2380" / "a.pdf").write_bytes(b"%PDF-a" * 10)
    (root / "notes.txt").write_text("x")

    mon = CapacityMonitor(store, max_file_bytes=10, min_free_percent=0)
    rep = mon.measure(str(root))
    assert rep.file_count == 2
    assert rep.total_bytes > 0
    assert rep.by_ext == {".pdf": 1, ".txt": 1}
    assert rep.largest_file == "HT-2380/a.pdf"
    assert any("单文件" in a for a in rep.alerts)  # 超阈告警
    assert store.events(kind="capacity", severity="warning")


def test_missing_root_does_not_emit_false_capacity_alert(tmp_path):
    """归档根不存在时向上找已存在祖先采样真实磁盘，不能误报「磁盘剩余 0%」。"""
    import shutil
    store = OpsStore(str(tmp_path / "ops.db"))
    rep = CapacityMonitor(store).measure(str(tmp_path / "not_exist"))
    # 向上回退到 tmp_path（已存在），拿到真实磁盘容量而非 0
    expected = shutil.disk_usage(str(tmp_path))
    assert rep.disk_total == expected.total
    assert rep.disk_free_percent > 0
    assert rep.alerts == []
    assert store.events(kind="capacity") == []


def test_backup_incremental_and_no_delete(tmp_path):
    store = OpsStore(str(tmp_path / "ops.db"))
    src = tmp_path / "archive"
    (src / "HT-2380").mkdir(parents=True)
    f = src / "HT-2380" / "a.pdf"
    f.write_bytes(b"%PDF-a")
    backup = tmp_path / "backup"

    svc = BackupService(store)
    r1 = svc.run(str(src), str(backup))
    assert r1.copied == 1 and r1.skipped == 0 and r1.errors == []
    assert (backup / "HT-2380" / "a.pdf").read_bytes() == b"%PDF-a"
    assert f.exists()  # 源文件未被删除/移动

    r2 = svc.run(str(src), str(backup))
    assert r2.copied == 0 and r2.skipped == 1  # 相同内容不重复备份

    f.write_bytes(b"%PDF-b")  # 内容变了 → 新哈希 → 新备份
    r3 = svc.run(str(src), str(backup))
    assert r3.copied == 1 and r3.skipped == 0
    assert store.backup_stats() == {"files": 2, "bytes": 12}
    assert store.events(kind="backup")


def test_backup_missing_source_emits_error(tmp_path):
    store = OpsStore(str(tmp_path / "ops.db"))
    rep = BackupService(store).run(str(tmp_path / "missing"), str(tmp_path / "backup"))
    assert rep.errors and rep.copied == 0
    assert store.events(kind="backup", severity="error")


def test_ops_store_events_filter_and_stats(tmp_path):
    store = OpsStore(str(tmp_path / "ops.db"))
    store.emit("capacity", "warning", "磁盘不足", free_percent=5)
    store.emit("backup", "info", "备份完成", copied=3)
    assert len(store.events(kind="capacity")) == 1
    assert len(store.events(severity="warning")) == 1
    assert store.events(limit=1)[0]["message"] == "备份完成"
