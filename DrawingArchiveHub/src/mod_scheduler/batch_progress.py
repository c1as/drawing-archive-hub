"""批次进度持久化：把 SchedulerService 的真实运行进度落到 SQLite。

动机：总览看板「批处理进度」此前是硬编码示意数据（1,240 / 92% 等），
与真实调度运行脱节。本模块提供 BatchProgressStore，SchedulerService 在每次
保存断点时按客户类型写入 total/done/failed/pending/running，看板通过
GET /api/batches/progress 读取真实进度。

不进冻结契约：这是模块内部实现，21 个契约接口签名保持不变。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_progress (
    batch_id TEXT NOT NULL,
    customer_type TEXT NOT NULL,
    strategy TEXT NOT NULL DEFAULT '',
    total INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    running INTEGER NOT NULL DEFAULT 0,
    pending INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (batch_id, customer_type)
);
CREATE INDEX IF NOT EXISTS idx_batch_progress_batch ON batch_progress(batch_id);
"""

# 客户类型 → 分层策略说明（决策 1B：大客户从严、零散放宽）
DEFAULT_STRATEGIES: dict[str, str] = {
    "大客户": "高质量 · 从严阈值",
    "小客户": "平衡 · 标准阈值",
    "零散": "高自动 · 宽阈值",
    "未知": "低峰异步 · 限速",
}


class BatchProgressStore:
    """批次进度 SQLite 存储（短会话，避免 Windows 锁文件）。"""

    def __init__(self, path: str = "data/batches.db"):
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

    def record_batch(
        self, batch_id: str,
        groups: dict[str, dict],
    ) -> int:
        """整批覆盖写入：groups = {customer_type: {total,done,failed,running,pending,strategy}}。

        返回写入行数。status 由计数推导：done+failed>=total 且 total>0 → done；
        running>0 → processing；pending>0 → pending；否则 pending。
        """
        if not batch_id:
            return 0
        stamp = datetime.now().isoformat(timespec="seconds")
        written = 0
        with self._session() as conn:
            for customer_type, g in groups.items():
                total = int(g.get("total", 0))
                done = int(g.get("done", 0))
                failed = int(g.get("failed", 0))
                running = int(g.get("running", 0))
                pending = int(g.get("pending", 0))
                if total > 0 and done + failed >= total:
                    status = "done"
                elif running > 0:
                    status = "processing"
                elif pending > 0:
                    status = "pending"
                else:
                    status = "pending"
                strategy = g.get("strategy") or DEFAULT_STRATEGIES.get(customer_type, "")
                conn.execute(
                    "INSERT INTO batch_progress "
                    "(batch_id, customer_type, strategy, total, done, failed, "
                    " running, pending, status, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(batch_id, customer_type) DO UPDATE SET "
                    "strategy=excluded.strategy, total=excluded.total, "
                    "done=excluded.done, failed=excluded.failed, "
                    "running=excluded.running, pending=excluded.pending, "
                    "status=excluded.status, updated_at=excluded.updated_at",
                    (batch_id, customer_type, strategy, total, done, failed,
                     running, pending, status, stamp),
                )
                written += 1
        return written

    def rows(self, batch_id: str | None = None) -> list[dict]:
        """读取进度行，附 progress_pct（done+failed 占比，total=0 时为 0）。"""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            if batch_id:
                rows = conn.execute(
                    "SELECT * FROM batch_progress WHERE batch_id=? "
                    "ORDER BY customer_type", (batch_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM batch_progress ORDER BY updated_at DESC, batch_id, customer_type"
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            total = d["total"]
            d["progress_pct"] = round(
                100.0 * (d["done"] + d["failed"]) / total, 1
            ) if total else 0.0
            out.append(d)
        return out

    def latest_batch_id(self) -> str:
        with self._session() as conn:
            row = conn.execute(
                "SELECT batch_id FROM batch_progress "
                "ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else ""

    def stats(self) -> dict:
        """汇总：批次总数、各状态计数、文件总数。"""
        with self._session() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT batch_id), COALESCE(SUM(total),0) "
                "FROM batch_progress"
            ).fetchone()
            status_rows = conn.execute(
                "SELECT status, COUNT(*) FROM batch_progress GROUP BY status"
            ).fetchall()
        return {
            "batches": row[0] or 0,
            "files": row[1] or 0,
            "by_status": {s: c for s, c in status_rows},
        }

    def clear(self) -> int:
        with self._session() as conn:
            return conn.execute("DELETE FROM batch_progress").rowcount
