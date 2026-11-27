"""标注样本 SQLite 持久化：人工标注真值 + 系统判定 + 判定依据。

短会话模式（提交即关闭），避免 Windows 上文件句柄未释放导致目录清理失败。
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from .metrics import QualitySample, quality_report

_SCHEMA = """
CREATE TABLE IF NOT EXISTS quality_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_ref TEXT NOT NULL DEFAULT '',
    page_index INTEGER NOT NULL DEFAULT 0,
    customer_type TEXT NOT NULL DEFAULT '未知',
    truth TEXT NOT NULL,
    predicted TEXT NOT NULL,
    score REAL,
    batch_id TEXT NOT NULL DEFAULT '',
    classifier TEXT NOT NULL DEFAULT '',
    trace_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    extension_data TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_quality_truth ON quality_samples(truth);
CREATE INDEX IF NOT EXISTS idx_quality_customer ON quality_samples(customer_type);
CREATE INDEX IF NOT EXISTS idx_quality_batch ON quality_samples(batch_id);
"""


class QualityStore:
    """可查询、可分组统计的标注样本库。"""

    def __init__(self, path: str = "data/quality.db"):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._session() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _session(self):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def add(self, sample: QualitySample) -> int:
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO quality_samples "
                "(source_ref, page_index, customer_type, truth, predicted, score, "
                " batch_id, classifier, trace_id, created_at, extension_data) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample.source_ref, sample.page_index, sample.customer_type,
                    sample.truth, sample.predicted, sample.score,
                    sample.batch_id, sample.classifier, sample.trace_id,
                    datetime.now().isoformat(timespec="seconds"),
                    json.dumps(sample.extension_data, ensure_ascii=False, sort_keys=True),
                ),
            )
            return int(cur.lastrowid)

    def query(self, batch_id: str | None = None, customer_type: str | None = None,
              truth: str | None = None) -> list[dict[str, Any]]:
        clauses, args = [], []
        for key, value in (("batch_id", batch_id), ("customer_type", customer_type),
                           ("truth", truth)):
            if value:
                clauses.append(f"{key} = ?")
                args.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM quality_samples" + where + " ORDER BY id", args
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["extension_data"] = json.loads(item.get("extension_data") or "{}")
            out.append(item)
        return out

    def report(self, **filters) -> dict[str, Any]:
        rows = self.query(**{k: v for k, v in filters.items() if v})
        samples = [
            QualitySample(
                source_ref=r["source_ref"], page_index=int(r["page_index"]),
                customer_type=r["customer_type"], truth=r["truth"],
                predicted=r["predicted"], score=r["score"], batch_id=r["batch_id"],
                classifier=r["classifier"], trace_id=r["trace_id"],
                extension_data=r["extension_data"],
            )
            for r in rows
        ]
        result = quality_report(samples)
        result["samples_detail"] = rows
        return result

    def clear(self) -> int:
        with self._session() as conn:
            return conn.execute("DELETE FROM quality_samples").rowcount
