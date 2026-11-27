"""S13 对外访问审计：每次 API 请求记录主体/资源/动作/结果，只写不删。"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS api_access_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    principal TEXT NOT NULL DEFAULT '',
    resource TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    allowed INTEGER NOT NULL DEFAULT 0,
    status INTEGER NOT NULL DEFAULT 0,
    client_ip TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_principal ON api_access_audit(principal);
CREATE INDEX IF NOT EXISTS idx_audit_resource ON api_access_audit(resource);
CREATE INDEX IF NOT EXISTS idx_audit_allowed ON api_access_audit(allowed);
"""


class AccessAuditStore:
    """访问审计 SQLite 落点（短会话）。"""

    def __init__(self, path: str = "data/api_access.db"):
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

    def record(self, principal: str, resource: str, action: str,
               allowed: bool, status: int, client_ip: str = "") -> int:
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO api_access_audit "
                "(principal, resource, action, allowed, status, client_ip, occurred_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (principal, resource, action, int(allowed), status, client_ip,
                 datetime.now().isoformat(timespec="seconds")),
            )
            return int(cur.lastrowid)

    def query(self, principal: str | None = None, allowed: bool | None = None,
              limit: int = 100) -> list[dict[str, Any]]:
        clauses, args = [], []
        if principal:
            clauses.append("principal = ?")
            args.append(principal)
        if allowed is not None:
            clauses.append("allowed = ?")
            args.append(int(allowed))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM api_access_audit" + where + " ORDER BY id DESC LIMIT ?",
                (*args, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, int]:
        with self._session() as conn:
            total = conn.execute("SELECT COUNT(*) FROM api_access_audit").fetchone()[0]
            denied = conn.execute(
                "SELECT COUNT(*) FROM api_access_audit WHERE allowed = 0"
            ).fetchone()[0]
        return {"total": int(total), "denied": int(denied), "allowed": int(total) - int(denied)}
