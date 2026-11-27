"""数据源注册表：把 Web 数据接入页填写的路径真正持久化到 SQLite。

此前「数据接入」只有一次性的 scan 请求，刷新页面路径即丢失。本模块提供
add/list/remove/touch 能力，源目录仍然全程只读；注册表只保存路径元信息。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT '旧图',
    staging_dir TEXT NOT NULL DEFAULT 'data/http_staging',
    label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    last_scan_at TEXT NOT NULL DEFAULT '',
    last_files INTEGER NOT NULL DEFAULT 0,
    UNIQUE(kind, path)
);
"""


class SourceRegistry:
    """已保存来源（短会话，避免 Windows SQLite 锁文件）。"""

    def __init__(self, path: str = "data/ingest_sources.db"):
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

    def add(self, kind: str, path: str, source_type: str = "旧图",
            staging_dir: str = "data/http_staging", label: str = "") -> dict:
        """新增或更新（同 kind+path 视为同一来源），返回保存后的记录。"""
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._session() as conn:
            conn.execute(
                "INSERT INTO ingest_sources "
                "(kind, path, source_type, staging_dir, label, created_at) "
                "VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(kind,path) DO UPDATE SET source_type=excluded.source_type, "
                "staging_dir=excluded.staging_dir, label=excluded.label",
                (kind, path, source_type, staging_dir, label, stamp),
            )
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM ingest_sources WHERE kind=? AND path=?", (kind, path)
            ).fetchone()
        return dict(row)

    def list(self) -> list[dict]:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM ingest_sources ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get(self, source_id: int) -> dict | None:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM ingest_sources WHERE id=?", (source_id,)
            ).fetchone()
        return dict(row) if row else None

    def remove(self, source_id: int) -> bool:
        with self._session() as conn:
            return conn.execute(
                "DELETE FROM ingest_sources WHERE id=?", (source_id,)
            ).rowcount > 0

    def touch(self, source_id: int, files: int) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE ingest_sources SET last_scan_at=?, last_files=? WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), int(files), source_id),
            )
