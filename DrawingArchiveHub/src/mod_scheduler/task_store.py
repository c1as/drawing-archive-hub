"""图纸识别任务持久化：把扫描/归口结果变成可调度的真实任务。

此前扫描结果只展示，不入 TaskQueueService，Web 与调度完全脱节。本模块提供
SQLite 任务表 + enqueue/list/finish，由 API 层在扫描后批量建任务，SchedulerService
执行时按 id 驱动进度。冻结契约 TaskQueue 签名不变。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS drawing_tasks (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '旧图',
    customer_type TEXT NOT NULL DEFAULT '未知',
    source_ref TEXT NOT NULL DEFAULT '',
    routed_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    result TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_task_batch ON drawing_tasks(batch_id);
CREATE INDEX IF NOT EXISTS idx_task_status ON drawing_tasks(status);
"""
_STATUSES = ("pending", "running", "done", "failed", "skipped")


class TaskStore:
    """调度任务 SQLite 存储（短会话，避免 Windows 锁文件）。"""

    def __init__(self, path: str = "data/tasks.db"):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._session() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    @contextmanager
    def _session(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def add_many(self, tasks: list[dict], batch_id: str = "") -> int:
        """批量建任务（同 id 已存在则跳过），返回新增条数。"""
        stamp = datetime.now().isoformat(timespec="seconds")
        count = 0
        with self._session() as conn:
            for t in tasks:
                tid = str(t.get("id") or "").strip()
                if not tid:
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO drawing_tasks "
                    "(id, batch_id, kind, customer_type, source_ref, routed_path, "
                    " sha256, status, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,'pending',?,?)",
                    (tid, t.get("batch_id") or batch_id,
                     t.get("kind") or t.get("source_type") or "旧图",
                     t.get("customer_type") or "未知",
                     t.get("source_ref") or "", t.get("routed_path") or "",
                     t.get("sha256") or "", stamp, stamp),
                )
                count += cur.rowcount
        return count

    def list(self, batch_id: str | None = None, status: str | None = None) -> list[dict]:
        clauses, args = [], []
        if batch_id:
            clauses.append("batch_id=?")
            args.append(batch_id)
        if status:
            if status not in _STATUSES:
                raise ValueError(f"未知任务状态 {status!r}")
            clauses.append("status=?")
            args.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM drawing_tasks" + where + " ORDER BY created_at DESC, rowid DESC",
                args,
            ).fetchall()
        return [dict(r) for r in rows]

    def pending(self, batch_id: str | None = None) -> list[dict]:
        return self.list(batch_id, status="pending")

    def finish(self, task_id: str, status: str, result: str = "") -> bool:
        if status not in _STATUSES:
            raise ValueError(f"未知任务状态 {status!r}")
        with self._session() as conn:
            cur = conn.execute(
                "UPDATE drawing_tasks SET status=?, result=?, updated_at=? WHERE id=?",
                (status, result[:2000], datetime.now().isoformat(timespec="seconds"), task_id),
            )
        return cur.rowcount > 0

    def stats(self, batch_id: str | None = None) -> dict:
        rows = self.list(batch_id)
        by_status: dict[str, int] = {}
        for r in rows:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        return {"total": len(rows), "by_status": by_status}

    def latest_batch_id(self) -> str:
        with self._session() as conn:
            row = conn.execute(
                "SELECT batch_id FROM drawing_tasks "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else ""
