"""归档索引库：SQLite 记录零件号→文件、批次、来源、页码、原文（S9/S11）。

只索引已归档文件；重复与转人工不进正式索引。短连接写入，避免跨线程共享。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS archived_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_number TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    source_ref TEXT NOT NULL DEFAULT '',
    batch_id TEXT NOT NULL DEFAULT '',
    page_index INTEGER NOT NULL DEFAULT 0,
    customer_type TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL DEFAULT '',
    archived_at TEXT NOT NULL DEFAULT ''
);
-- 验收四：一个哈希对应多个来源路径，重复文件只识别一次但路径全部保留
CREATE TABLE IF NOT EXISTS archived_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL,
    source_path TEXT NOT NULL,
    part_number TEXT NOT NULL DEFAULT '',
    batch_id TEXT NOT NULL DEFAULT '',
    linked_at TEXT NOT NULL DEFAULT '',
    UNIQUE(sha256, source_path)
);
CREATE INDEX IF NOT EXISTS idx_arch_part ON archived_docs(part_number);
CREATE INDEX IF NOT EXISTS idx_arch_batch ON archived_docs(batch_id);
CREATE INDEX IF NOT EXISTS idx_arch_sha ON archived_docs(sha256);
CREATE INDEX IF NOT EXISTS idx_arch_src_sha ON archived_sources(sha256);
CREATE INDEX IF NOT EXISTS idx_arch_src_part ON archived_sources(part_number);
"""


class ArchiveIndex:
    """归档索引（模块内部实现，不进冻结契约）。"""

    def __init__(self, path: str = "data/archive_index.db"):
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

    def add(
        self, part_number: str, rel_path: str, sha256: str, size: int,
        source_ref: str = "", batch_id: str = "", page_index: int = 0,
        customer_type: str = "", raw_text: str = "",
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO archived_docs "
                "(part_number, rel_path, sha256, size, source_ref, batch_id, "
                " page_index, customer_type, raw_text, archived_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (part_number, rel_path, sha256, size, source_ref, batch_id,
                 page_index, customer_type, raw_text[:4000],
                 datetime.now().isoformat(timespec="seconds")),
            )

    def query(
        self, part_number: str | None = None, batch_id: str | None = None,
        sha256: str | None = None,
    ) -> list[dict]:
        clauses, args = [], []
        if part_number:
            clauses.append("part_number = ?")
            args.append(part_number)
        if batch_id:
            clauses.append("batch_id = ?")
            args.append(batch_id)
        if sha256:
            clauses.append("sha256 = ?")
            args.append(sha256)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM archived_docs" + where + " ORDER BY id", args
            ).fetchall()
        return [dict(r) for r in rows]

    def all(self) -> list[dict]:
        return self.query()

    def count(self) -> int:
        with self._session() as conn:
            return conn.execute("SELECT COUNT(*) FROM archived_docs").fetchone()[0]

    def stats_by_batch(self) -> dict[str, int]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT batch_id, COUNT(*) FROM archived_docs GROUP BY batch_id ORDER BY batch_id"
            ).fetchall()
        return {r[0] or "(无批次)": r[1] for r in rows}

    def link_sources(
        self, sha256: str, paths: list[str], part_number: str = "", batch_id: str = "",
    ) -> int:
        """登记同一内容哈希的全部来源路径（验收四：不重复识别但路径全留）。

        返回本次新增条数；重复调用幂等（UNIQUE 约束）。
        """
        if not sha256 or not paths:
            return 0
        stamp = datetime.now().isoformat(timespec="seconds")
        added = 0
        with self._session() as conn:
            for path in paths:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO archived_sources "
                    "(sha256, source_path, part_number, batch_id, linked_at) "
                    "VALUES (?,?,?,?,?)",
                    (sha256, path, part_number, batch_id, stamp),
                )
                added += cur.rowcount
        return added

    def sources_for(self, *, sha256: str | None = None,
                    part_number: str | None = None) -> list[str]:
        """反查：按哈希或零件号取回全部来源路径，供追溯。"""
        if not sha256 and not part_number:
            return []
        column = "sha256" if sha256 else "part_number"
        value = sha256 or part_number
        with self._session() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT source_path FROM archived_sources WHERE {column} = ? "
                "ORDER BY source_path", (value,),
            ).fetchall()
        return [r[0] for r in rows]

    def dedup_stats(self) -> dict[str, int]:
        """去重效果统计：唯一内容数、登记来源数、可省识别次数。"""
        with self._session() as conn:
            unique = conn.execute(
                "SELECT COUNT(DISTINCT sha256) FROM archived_sources"
            ).fetchone()[0]
            total = conn.execute("SELECT COUNT(*) FROM archived_sources").fetchone()[0]
        return {
            "unique_hashes": unique,
            "source_paths": total,
            "recognitions_saved": max(0, total - unique),
        }
