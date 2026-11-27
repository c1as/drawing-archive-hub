"""OCR 运行痕迹：让每一次识别/调度执行都留下可查询的真实记录。

此前 OCR 执行完即返回，看板看不到「是否自动运行、跑了什么、耗时多少、结果如何」。
本模块提供 SQLite 运行日志：engine / source / part_number / verdict / decision /
耗时 / 成败 / 错误。供总览看板「OCR 自动运行监控」区块读取。

不改变冻结契约的 21 个接口签名；本模块是 mod_ops 内部实现。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ocr_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    batch_id TEXT NOT NULL DEFAULT '',
    task_id TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    customer_type TEXT NOT NULL DEFAULT '未知',
    trigger TEXT NOT NULL DEFAULT 'manual',
    engine TEXT NOT NULL DEFAULT '',
    part_number TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0,
    elapsed_ms REAL NOT NULL DEFAULT 0,
    pages INTEGER NOT NULL DEFAULT 1,
    ok INTEGER NOT NULL DEFAULT 1,
    error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_run_ts ON ocr_runs(ts);
CREATE INDEX IF NOT EXISTS idx_run_batch ON ocr_runs(batch_id);
CREATE INDEX IF NOT EXISTS idx_run_trigger ON ocr_runs(trigger);
"""


class RunLogStore:
    """OCR 运行日志（短会话，避免 Windows SQLite 锁文件）。"""

    def __init__(self, path: str = "data/ops.db"):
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

    def add(self, *, batch_id: str = "", task_id: str = "", source_ref: str = "",
            customer_type: str = "未知", trigger: str = "manual", engine: str = "",
            part_number: str = "", verdict: str = "", decision: str = "",
            confidence: float = 0.0, elapsed_ms: float = 0.0, pages: int = 1,
            ok: bool = True, error: str = "") -> int:
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO ocr_runs (ts, batch_id, task_id, source_ref, customer_type, "
                "trigger, engine, part_number, verdict, decision, confidence, "
                "elapsed_ms, pages, ok, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), batch_id, task_id,
                 source_ref, customer_type, trigger, engine, part_number, verdict,
                 decision, confidence, elapsed_ms, pages, int(ok), error[:1000]),
            )
            return cur.lastrowid

    def recent(self, limit: int = 20, batch_id: str | None = None,
               trigger: str | None = None) -> list[dict]:
        clauses, args = [], []
        if batch_id:
            clauses.append("batch_id=?")
            args.append(batch_id)
        if trigger:
            clauses.append("trigger=?")
            args.append(trigger)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        args.append(max(1, min(limit, 200)))
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM ocr_runs" + where + " ORDER BY id DESC LIMIT ?", args
            ).fetchall()
        return [dict(r) for r in rows]

    def stats(self, batch_id: str | None = None) -> dict:
        """汇总：总数/成败/自动运行次数/平均耗时/引擎分布/最近运行时间。"""
        where = " WHERE batch_id=?" if batch_id else ""
        args = [batch_id] if batch_id else []
        with self._session() as conn:
            row = conn.execute(
                "SELECT COUNT(*) total, SUM(ok) ok_count, "
                "SUM(trigger='auto') auto_count, AVG(elapsed_ms) avg_ms, "
                "MAX(ts) last_ts FROM ocr_runs" + where, args
            ).fetchone()
            engines = conn.execute(
                "SELECT engine, COUNT(*) n FROM ocr_runs" + where +
                " GROUP BY engine ORDER BY n DESC", args
            ).fetchall()
        total = row[0] or 0
        ok_count = row[1] or 0
        auto_count = row[2] or 0
        return {
            "total": total,
            "ok": ok_count,
            "failed": total - ok_count,
            "auto_runs": auto_count,
            "avg_elapsed_ms": round(row[3], 1) if row[3] else 0.0,
            "last_run_at": row[4] or "",
            "engines": {e[0] or "unknown": e[1] for e in engines},
            "success_rate": round(ok_count / total, 4) if total else None,
        }
