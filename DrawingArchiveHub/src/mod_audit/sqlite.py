"""SQLite 审计落点：结构化字段以 JSON 持久化，支持追溯与报表。

实现冻结的 AuditSink.write(record) 签名；额外提供 query()/all() 供 AuditLogService 适配。
短连接写入，避免跨线程共享连接。
"""
from __future__ import annotations

import json
import os
import sqlite3

from arch_contracts import AuditRecord, AuditSink

_COLUMNS = "action, target, actor, detail, occurred_at, trace_id, extension_data"
_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS audit_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    detail TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL DEFAULT '',
    trace_id TEXT NOT NULL DEFAULT '',
    extension_data TEXT NOT NULL DEFAULT '{{}}'
);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_records(target);
CREATE INDEX IF NOT EXISTS idx_audit_trace ON audit_records(trace_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_records(action);
CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_records(occurred_at);
"""


class SqliteAuditSink(AuditSink):
    """审计记录持久化到 SQLite；结构化审计字段存 extension_data 的 JSON 文本。"""

    def __init__(self, path: str = "data/audit.db"):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    @staticmethod
    def _to_row(record: AuditRecord) -> tuple:
        occurred = record.occurred_at
        ts = occurred.isoformat() if hasattr(occurred, "isoformat") else str(occurred or "")
        ext = json.dumps(record.extension_data or {}, ensure_ascii=False, sort_keys=True)
        return (
            record.action, record.target, record.actor, record.detail,
            ts, record.trace_id or "", ext,
        )

    @staticmethod
    def _from_row(row: tuple) -> AuditRecord:
        action, target, actor, detail, ts, trace_id, ext = row
        try:
            extension = json.loads(ext) if ext else None
        except (json.JSONDecodeError, TypeError):
            extension = None
        return AuditRecord(
            action=action, target=target, actor=actor, detail=detail,
            occurred_at=ts or None, trace_id=trace_id, extension_data=extension,
        )

    def write(self, record: AuditRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_records (" + _COLUMNS + ") VALUES (?,?,?,?,?,?,?)",
                self._to_row(record),
            )

    def query(self, target: str, limit: int | None = None) -> list[AuditRecord]:
        sql = f"SELECT {_COLUMNS} FROM audit_records WHERE target = ? ORDER BY occurred_at, id"
        params: list = [target]
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._from_row(row) for row in rows]

    def query_trace(self, trace_id: str) -> list[AuditRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM audit_records WHERE trace_id = ? ORDER BY occurred_at, id",
                (trace_id,),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def all(self) -> list[AuditRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM audit_records ORDER BY occurred_at, id"
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0])
