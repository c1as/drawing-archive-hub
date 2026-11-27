"""PDF 自动归口：扫描通过后把 PDF 复制到归档四类目录的 raw/ 分区。

此前 ingest 只对路径「打标签」（governance/customer_type），文件仍留在源目录，
归档目录既不增长、看板也无数据。本模块把归口变成真实动作：

- 按客户类型/归口类别复制到 <archive_root>/raw/<客户类型>/<类别>/；
- 未归口复制到 review/unassigned/ 并写入人工确认队列；
- 按 SHA-256 去重，同内容只落一份，全部来源登记到 SQLite；
- 源目录全程只读（复制，不移动、不删除）。

不进冻结契约：模块内部能力与 SQLite 存储，21 接口签名不变。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from arch_contracts import ReviewItem

from mod_archive.layout import RAW, REVIEW
from mod_archive.review_queue import ReviewQueue

_SCHEMA = """
CREATE TABLE IF NOT EXISTS routed_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL,
    source_path TEXT NOT NULL,
    routed_path TEXT NOT NULL,
    customer_type TEXT NOT NULL DEFAULT '',
    governance TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT '',
    batch_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'routed',
    created_at TEXT NOT NULL DEFAULT '',
    UNIQUE(sha256, routed_path)
);
CREATE INDEX IF NOT EXISTS idx_routed_batch ON routed_files(batch_id);
CREATE INDEX IF NOT EXISTS idx_routed_sha ON routed_files(sha256);
"""


@dataclass
class RoutingReport:
    batch_id: str = ""
    routed: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    unassigned: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def routed_count(self) -> int:
        return len(self.routed)

    def to_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "routed": self.routed, "duplicates": self.duplicates,
            "unassigned": self.unassigned, "errors": self.errors,
            "routed_count": len(self.routed),
        }


class RoutingStore:
    """归口索引（短会话，避免 Windows SQLite 锁文件）。"""

    def __init__(self, path: str = "data/routing.db"):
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

    def add(self, sha256: str, source_path: str, routed_path: str,
            customer_type: str, governance: str, source_type: str,
            batch_id: str, status: str = "routed") -> bool:
        """登记一条归口记录；同 sha+目标路径已存在时返回 False。"""
        with self._session() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO routed_files "
                "(sha256, source_path, routed_path, customer_type, governance, "
                " source_type, batch_id, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (sha256, source_path, routed_path, customer_type, governance,
                 source_type, batch_id, status,
                 datetime.now().isoformat(timespec="seconds")),
            )
        return cur.rowcount > 0

    def rows(self, batch_id: str | None = None) -> list[dict]:
        with self._session() as conn:
            conn.row_factory = sqlite3.Row
            if batch_id:
                rows = conn.execute(
                    "SELECT * FROM routed_files WHERE batch_id=? ORDER BY id", (batch_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM routed_files ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def paths_for(self, sha256: str) -> list[str]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT source_path FROM routed_files WHERE sha256=?", (sha256,)
            ).fetchall()
        return [r[0] for r in rows]

    def stats(self) -> dict:
        with self._session() as conn:
            total, files = conn.execute(
                "SELECT COUNT(DISTINCT sha256), COUNT(*) FROM routed_files"
            ).fetchone()
        return {"unique_docs": total or 0, "routed_files": files or 0}


class AutoRouter:
    """把 IngestReport 的 entries 真实归口到归档目录。"""

    def __init__(
        self, archive_root: str = "data/archive", db: str = "data/routing.db",
        review_db: str = "data/review_queue.db",
    ):
        self.archive_root = os.path.abspath(archive_root)
        self.store = RoutingStore(db)
        self.review = ReviewQueue(review_db)
        for name in (RAW, REVIEW):
            os.makedirs(os.path.join(self.archive_root, name), exist_ok=True)

    def _dest(self, entry) -> str:
        name = Path(entry.path).name
        if entry.governance == "未归口":
            folder = os.path.join(self.archive_root, REVIEW, "unassigned")
        else:
            folder = os.path.join(
                self.archive_root, RAW, entry.customer_type or "未知", entry.governance
            )
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name)

    def route(self, report, source_root: str, batch_id: str = "") -> RoutingReport:
        """逐条复制 PDF 到归口目录；重复内容只落第一份但仍登记全部来源。"""
        out = RoutingReport(batch_id=batch_id)
        root = Path(source_root).expanduser().resolve()
        seen: set[str] = set()
        for entry in report.entries:
            src = Path(entry.path)
            if not src.is_absolute():
                src = root / src
            src = src.resolve()
            try:
                if not src.is_file():
                    raise FileNotFoundError(f"源文件不存在: {src}")
                data = src.read_bytes()
                if not data.startswith(b"%PDF-"):
                    raise ValueError("PDF 文件头校验失败，拒绝归口")
                sha = entry.sha256 or __import__("hashlib").sha256(data).hexdigest()
                dest = self._dest(entry)
                if not os.path.isfile(dest):
                    shutil.copy2(src, dest)
                added = self.store.add(
                    sha, str(src), dest, entry.customer_type, entry.governance,
                    entry.source_type, batch_id,
                    "unassigned" if entry.governance == "未归口" else "routed",
                )
                if sha in seen or not added:
                    out.duplicates.append(str(src))
                else:
                    seen.add(sha)
                    out.routed.append(dest)
                if entry.governance == "未归口":
                    out.unassigned.append(str(src))
                    item = ReviewItem(
                        part_number=Path(entry.path).stem,
                        reason=f"未归口：{entry.path}",
                        created_at=datetime.now(),
                        extension_data={
                            "category": "unassigned", "batch_id": batch_id,
                            "source_ref": str(src), "routed_path": dest,
                            "customer_type": entry.customer_type,
                        },
                    )
                    self.review.submit(item)
            except Exception as exc:
                out.errors.append(f"{entry.path}: {exc}")
        return out
