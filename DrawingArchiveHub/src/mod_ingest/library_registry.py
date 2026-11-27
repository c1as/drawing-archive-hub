"""客户库注册表：按「客户库 → 多个真实来源地址」两级结构持久化接入路径。

对应数据接入结构设计：
    a客户库
      |- 来源地址 smb
      |- 来源地址 本地目录1
      |- 来源地址 本地目录2
    b客户库
      |- 来源地址 ...

此前 SourceRegistry 只存扁平来源，无「库」概念。本模块在同一个 SQLite 文件里
增加 client_libraries（客户库）与来源的 library_id 归属列，兼容旧的未归库来源。
源目录仍全程只读：此处只保存路径元信息。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from .source_registry import SourceRegistry

_LIBRARY_SCHEMA = """
CREATE TABLE IF NOT EXISTS client_libraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    customer_type TEXT NOT NULL DEFAULT '旧图',
    strategy TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    UNIQUE(name)
);
"""


class LibraryRegistry:
    """客户库 + 库内来源（短会话，避免 Windows SQLite 锁文件）。"""

    def __init__(self, path: str = "data/workflow.db"):
        self.path = os.path.abspath(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        # 确保基础来源表存在（新库直接建、旧库复用），再加库表与归属列
        SourceRegistry(self.path)
        with self._session() as conn:
            conn.executescript(_LIBRARY_SCHEMA)
            # 兼容旧库：ingest_sources 尚无 library_id 时补列（可空 → 未归库）
            cols = {r[1] for r in conn.execute("PRAGMA table_info(ingest_sources)")}
            if cols and "library_id" not in cols:
                conn.execute("ALTER TABLE ingest_sources ADD COLUMN library_id INTEGER")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_src_library "
                         "ON ingest_sources(library_id)")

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

    # ---------- 客户库 ----------
    def add_library(self, name: str, customer_type: str = "旧图",
                    strategy: str = "", note: str = "") -> dict:
        """新建客户库（同名幂等返回既有库）。"""
        name = (name or "").strip()
        if not name:
            raise ValueError("客户库名不能为空")
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._session() as conn:
            conn.execute(
                "INSERT INTO client_libraries (name, customer_type, strategy, note, created_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(name) DO NOTHING",
                (name, customer_type, strategy, note, stamp),
            )
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM client_libraries WHERE name=?", (name,)
            ).fetchone()
        return self._with_count(dict(row))

    def list_libraries(self) -> list[dict]:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM client_libraries ORDER BY id"
            ).fetchall()
        return [self._with_count(dict(r)) for r in rows]

    def get_library(self, library_id: int) -> dict | None:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM client_libraries WHERE id=?", (library_id,)
            ).fetchone()
        return self._with_count(dict(row)) if row else None

    def remove_library(self, library_id: int) -> bool:
        """删库：库内来源不删除，改为「未归库」（library_id=NULL），避免误删路径。"""
        with self._session() as conn:
            cur = conn.execute("DELETE FROM client_libraries WHERE id=?", (library_id,))
            if cur.rowcount:
                conn.execute(
                    "UPDATE ingest_sources SET library_id=NULL WHERE library_id=?",
                    (library_id,),
                )
            return cur.rowcount > 0

    def _with_count(self, lib: dict) -> dict:
        with self._session() as conn:
            lib["source_count"] = conn.execute(
                "SELECT COUNT(*) FROM ingest_sources WHERE library_id=?", (lib["id"],)
            ).fetchone()[0]
        return lib

    # ---------- 库内来源 ----------
    def add_source(self, library_id: int, kind: str, path: str,
                   source_type: str = "旧图", staging_dir: str = "data/http_staging",
                   label: str = "") -> dict:
        if not self.get_library(library_id):
            raise ValueError(f"客户库不存在: {library_id}")
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._session() as conn:
            conn.execute(
                "INSERT INTO ingest_sources "
                "(kind, path, source_type, staging_dir, label, created_at, library_id) "
                "VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(kind,path) DO UPDATE SET source_type=excluded.source_type, "
                "staging_dir=excluded.staging_dir, label=excluded.label, "
                "library_id=excluded.library_id",
                (kind, path, source_type, staging_dir, label, stamp, library_id),
            )
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM ingest_sources WHERE kind=? AND path=?", (kind, path)
            ).fetchone()
        return dict(row)

    def list_sources(self, library_id: int | None = None) -> list[dict]:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            if library_id is None:
                rows = conn.execute(
                    "SELECT * FROM ingest_sources ORDER BY library_id, created_at DESC, id DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ingest_sources WHERE library_id=? "
                    "ORDER BY created_at DESC, id DESC", (library_id,)
                ).fetchall()
        return [dict(r) for r in rows]

    def remove_source(self, source_id: int) -> bool:
        with self._session() as conn:
            return conn.execute(
                "DELETE FROM ingest_sources WHERE id=?", (source_id,)
            ).rowcount > 0

    def touch_source(self, source_id: int, files: int) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE ingest_sources SET last_scan_at=?, last_files=? WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), int(files), source_id),
            )

    def tree(self) -> list[dict]:
        """按用户结构设计返回：每个库 + 库下真实来源地址（另附未归库来源）。"""
        libs = self.list_libraries()
        by_lib: dict[int, list[dict]] = {}
        for s in self.list_sources():
            by_lib.setdefault(s.get("library_id"), []).append(s)
        result = []
        for lib in libs:
            item = dict(lib)
            item["sources"] = by_lib.get(lib["id"], [])
            result.append(item)
        orphans = by_lib.get(None, [])
        if orphans:
            result.append({
                "id": 0, "name": "未归库来源", "customer_type": "旧图",
                "strategy": "", "note": "旧版保存、尚未归属客户库的来源",
                "created_at": "", "source_count": len(orphans), "sources": orphans,
            })
        return result
