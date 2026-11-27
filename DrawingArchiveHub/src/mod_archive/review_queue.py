"""人工确认队列（S10）：SQLite 持久化 + 分类 + 批次筛选 + 清单导出 + 状态流转。

实现冻结的 ReviewSink.submit(item) 签名；额外能力（query/resolve/export/stats）
作为模块内部方法，不改 Arch.Contracts 接口。状态：pending → claimed → resolved/rejected。
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from arch_contracts import ReviewItem, ReviewSink

_STATUSES = ("pending", "claimed", "resolved", "rejected")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_number TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'version_conflict',
    batch_id TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    page_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    resolved_by TEXT NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    resolved_at TEXT NOT NULL DEFAULT '',
    candidates TEXT NOT NULL DEFAULT '[]',
    extension_data TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_review_status ON review_items(status);
CREATE INDEX IF NOT EXISTS idx_review_batch ON review_items(batch_id);
CREATE INDEX IF NOT EXISTS idx_review_category ON review_items(category);
CREATE INDEX IF NOT EXISTS idx_review_part ON review_items(part_number);
"""


class ReviewQueue(ReviewSink):
    """可筛选、可导出、可流转的人工确认队列。"""

    def __init__(self, path: str = "data/review_queue.db"):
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
        """短会话：提交事务后关闭连接（Windows 上未关闭会锁住 db 文件）。"""
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def submit(self, item: ReviewItem) -> int:
        """ReviewSink 协议入口；返回新条目 id 供调用方追踪。"""
        ext = item.extension_data or {}
        created = item.created_at or datetime.now()
        created_at = created.isoformat() if hasattr(created, "isoformat") else str(created)
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO review_items "
                "(part_number, reason, category, batch_id, source_ref, page_index, "
                " status, created_at, candidates, extension_data) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    item.part_number, item.reason,
                    ext.get("category", "version_conflict"),
                    ext.get("batch_id", ""), ext.get("source_ref", ""),
                    int(ext.get("page_index", 0) or 0),
                    "resolved" if item.resolved else "pending",
                    created_at,
                    json.dumps([c.model_dump(mode="json") for c in item.candidates],
                               ensure_ascii=False),
                    json.dumps(ext, ensure_ascii=False, sort_keys=True),
                ),
            )
            return int(cur.lastrowid)

    def query(
        self, batch_id: str | None = None, status: str | None = None,
        category: str | None = None, part_number: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses, args = [], []
        for column, value in (
            ("batch_id", batch_id), ("status", status),
            ("category", category), ("part_number", part_number),
        ):
            if value:
                clauses.append(f"{column} = ?")
                args.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM review_items" + where + " ORDER BY id", args
            ).fetchall()
        return [self._to_dict(r) for r in rows]

    @staticmethod
    def _to_dict(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["candidates"] = json.loads(out.get("candidates") or "[]")
        out["extension_data"] = json.loads(out.get("extension_data") or "{}")
        return out

    def get(self, item_id: int) -> dict[str, Any] | None:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
        return self._to_dict(row) if row else None

    def claim(self, item_id: int, actor: str) -> bool:
        """领取：pending → claimed；领过的不能再被他人领取。"""
        with self._session() as conn:
            cur = conn.execute(
                "UPDATE review_items SET status='claimed', resolved_by=? "
                "WHERE id=? AND status='pending'", (actor, item_id)
            )
            return cur.rowcount > 0

    def resolve(self, item_id: int, decision: str, actor: str = "", note: str = "") -> bool:
        """办结：claimed/pending → resolved 或 rejected；完整留痕。"""
        if decision not in ("resolved", "rejected"):
            raise ValueError(f"未知处理决定 {decision!r}，支持 resolved/rejected")
        with self._session() as conn:
            cur = conn.execute(
                "UPDATE review_items SET status=?, resolved_by=?, resolution_note=?, "
                "resolved_at=? WHERE id=? AND status IN ('pending','claimed')",
                (decision, actor, note, datetime.now().isoformat(timespec="seconds"), item_id),
            )
            return cur.rowcount > 0

    def stats(self) -> dict[str, Any]:
        with self._session() as conn:
            total = conn.execute("SELECT COUNT(*) FROM review_items").fetchone()[0]
            by_status = dict(conn.execute(
                "SELECT status, COUNT(*) FROM review_items GROUP BY status"
            ).fetchall())
            by_category = dict(conn.execute(
                "SELECT category, COUNT(*) FROM review_items GROUP BY category"
            ).fetchall())
            by_batch = dict(conn.execute(
                "SELECT batch_id, COUNT(*) FROM review_items GROUP BY batch_id"
            ).fetchall())
        return {
            "total": total,
            "by_status": {s: by_status.get(s, 0) for s in _STATUSES},
            "by_category": by_category,
            "by_batch": by_batch,
        }

    def export(self, path: str, fmt: str = "csv", **filters) -> int:
        """按批次/状态/类别/零件号导出清单（CSV 或 JSON），返回条目数。"""
        rows = self.query(**{k: v for k, v in filters.items() if v})
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if fmt == "csv":
            fields = ["id", "part_number", "category", "batch_id", "source_ref",
                      "page_index", "status", "reason", "created_at"]
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
        elif fmt == "json":
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False, indent=2)
        else:
            raise ValueError(f"未知导出格式 {fmt!r}，支持 csv/json")
        return len(rows)


def build_review_queue(path: str = "data/review_queue.db") -> ReviewQueue:
    return ReviewQueue(path)
