"""验收十一：存储运维——容量监控 + 定期备份 + 异常告警（长期保留，不自动删除）。

V1 边界：
- 不设自动删除策略：本模块只备份、只告警，绝无 delete/rm 归档文件。
- 容量监控：归档库文件数/体积/最大文件 + 磁盘剩余空间，阈值触发告警。
- 定期备份：按 sha256 增量复制新文件到备份目录，已有相同内容不重复拷贝。
- 告警：结构化事件写入 SQLite（容量超阈、备份失败、备份成功），可查询。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class CapacityReport:
    """归档库容量快照。"""

    root: str = ""
    file_count: int = 0
    total_bytes: int = 0
    largest_file: str = ""
    largest_bytes: int = 0
    by_ext: dict[str, int] = field(default_factory=dict)
    disk_total: int = 0
    disk_free: int = 0
    disk_free_percent: float = 0.0
    alerts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "root": self.root, "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "largest_file": self.largest_file, "largest_bytes": self.largest_bytes,
            "by_ext": self.by_ext,
            "disk_total": self.disk_total, "disk_free": self.disk_free,
            "disk_free_percent": round(self.disk_free_percent, 2),
            "alerts": self.alerts,
        }


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


_ops_schema = """
CREATE TABLE IF NOT EXISTS ops_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}',
    occurred_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ops_kind ON ops_events(kind);
CREATE INDEX IF NOT EXISTS idx_ops_severity ON ops_events(severity);
CREATE TABLE IF NOT EXISTS backup_manifest (
    sha256 TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    backed_up_at TEXT NOT NULL DEFAULT ''
);
"""


class OpsStore:
    """运维事件与备份清单的 SQLite 落点（短会话，Windows 不锁文件）。"""

    def __init__(self, path: str = "data/ops.db"):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._session() as conn:
            conn.executescript(_ops_schema)

    @contextmanager
    def _session(self):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def emit(self, kind: str, severity: str, message: str, **detail) -> int:
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO ops_events (kind, severity, message, detail, occurred_at) "
                "VALUES (?,?,?,?,?)",
                (kind, severity, message, json.dumps(detail, ensure_ascii=False),
                 datetime.now().isoformat(timespec="seconds")),
            )
            return int(cur.lastrowid)

    def events(self, kind: str | None = None, severity: str | None = None,
               limit: int = 100) -> list[dict[str, Any]]:
        clauses, args = [], []
        if kind:
            clauses.append("kind = ?")
            args.append(kind)
        if severity:
            clauses.append("severity = ?")
            args.append(severity)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM ops_events" + where + " ORDER BY id DESC LIMIT ?",
                (*args, limit),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d.get("detail") or "{}")
            out.append(d)
        return out

    def has_backup(self, sha256: str) -> bool:
        with self._session() as conn:
            return conn.execute(
                "SELECT 1 FROM backup_manifest WHERE sha256 = ?", (sha256,)
            ).fetchone() is not None

    def mark_backup(self, sha256: str, rel_path: str, size: int) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO backup_manifest (sha256, rel_path, size, backed_up_at) "
                "VALUES (?,?,?,?)",
                (sha256, rel_path, size, datetime.now().isoformat(timespec="seconds")),
            )

    def backup_stats(self) -> dict[str, int]:
        with self._session() as conn:
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM backup_manifest"
            ).fetchone()
        return {"files": int(row[0]), "bytes": int(row[1])}


class CapacityMonitor:
    """归档库容量采样；超阈值写入告警事件。"""

    def __init__(self, store: OpsStore | None = None,
                 max_file_bytes: int = 500 * 1024 * 1024,
                 min_free_percent: float = 10.0):
        self.store = store or OpsStore()
        self.max_file_bytes = max_file_bytes
        self.min_free_percent = min_free_percent

    def measure(self, root: str) -> CapacityReport:
        rep = CapacityReport(root=root)
        if os.path.isdir(root):
            for dirpath, _dirs, files in os.walk(root):
                for name in files:
                    full = os.path.join(dirpath, name)
                    try:
                        size = os.path.getsize(full)
                    except OSError:
                        continue
                    rep.file_count += 1
                    rep.total_bytes += size
                    if size > rep.largest_bytes:
                        rep.largest_bytes = size
                        rep.largest_file = os.path.relpath(full, root).replace(os.sep, "/")
                    ext = os.path.splitext(name)[1].lower() or "(无扩展名)"
                    rep.by_ext[ext] = rep.by_ext.get(ext, 0) + 1
        # 磁盘采样：归档根尚未建立时，向上找最近的已存在祖先目录取样，
        # 避免「磁盘剩余 0%」的假数据（根不存在 ≠ 磁盘满了）。
        sample_path = os.path.abspath(root)
        while not os.path.exists(sample_path):
            parent = os.path.dirname(sample_path)
            if parent == sample_path:  # 已到文件系统根
                break
            sample_path = parent
        try:
            usage = shutil.disk_usage(sample_path)
            rep.disk_total, rep.disk_free = usage.total, usage.free
            rep.disk_free_percent = usage.free / usage.total * 100 if usage.total else 0.0
        except OSError:
            pass
        # disk_total=0 表示磁盘采样失败（无权限/无有效路径），不能误报为「剩余 0%」
        if rep.disk_total > 0 and rep.disk_free_percent < self.min_free_percent:
            msg = (f"磁盘剩余空间 {rep.disk_free_percent:.1f}% 低于阈值 "
                   f"{self.min_free_percent:.0f}%")
            rep.alerts.append(msg)
            self.store.emit("capacity", "warning", msg, root=root,
                            free_percent=round(rep.disk_free_percent, 2))
        if rep.largest_bytes > self.max_file_bytes:
            msg = f"单文件 {rep.largest_file} 超过 {self.max_file_bytes} 字节"
            rep.alerts.append(msg)
            self.store.emit("capacity", "warning", msg, root=root,
                            largest_file=rep.largest_file)
        return rep


@dataclass
class BackupReport:
    """一次备份执行结果。"""

    source_root: str = ""
    backup_root: str = ""
    copied: int = 0
    skipped: int = 0
    bytes_copied: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_root": self.source_root, "backup_root": self.backup_root,
            "copied": self.copied, "skipped": self.skipped,
            "bytes_copied": self.bytes_copied, "errors": self.errors,
        }


class BackupService:
    """增量备份：按 sha256 去重，只复制未备份过的文件，不删除任何源文件。"""

    def __init__(self, store: OpsStore | None = None, backends: list[str] | None = None):
        self.store = store or OpsStore()
        self.backends = backends or ["local"]

    def run(self, source_root: str, backup_root: str) -> BackupReport:
        rep = BackupReport(source_root=source_root, backup_root=backup_root)
        if not os.path.isdir(source_root):
            rep.errors.append("源归档目录不存在")
            self.store.emit("backup", "error", "备份失败：源目录不存在",
                            source_root=source_root, backup_root=backup_root)
            return rep
        try:
            os.makedirs(backup_root, exist_ok=True)
            for dirpath, _dirs, files in os.walk(source_root):
                for name in files:
                    src = os.path.join(dirpath, name)
                    rel = os.path.relpath(src, source_root)
                    try:
                        digest = _sha256(src)
                        if self.store.has_backup(digest):
                            rep.skipped += 1
                            continue
                        dst = os.path.join(backup_root, rel)
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.copy2(src, dst)
                        size = os.path.getsize(dst)
                        self.store.mark_backup(digest, rel.replace(os.sep, "/"), size)
                        rep.copied += 1
                        rep.bytes_copied += size
                    except OSError as exc:
                        rep.errors.append(f"{rel}: {exc}")
        except OSError as exc:
            rep.errors.append(str(exc))
        if rep.errors:
            self.store.emit("backup", "error", f"备份完成但有 {len(rep.errors)} 项失败",
                            source_root=source_root, backup_root=backup_root,
                            errors=rep.errors[:20])
        else:
            self.store.emit("backup", "info",
                            f"备份完成：新增 {rep.copied} 个，跳过 {rep.skipped} 个（相同内容）",
                            source_root=source_root, backup_root=backup_root,
                            copied=rep.copied, skipped=rep.skipped)
        return rep
