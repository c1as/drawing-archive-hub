"""审计落点：内存 / JSONL 文件，可换。实现 Arch.Contracts.AuditSink。"""
from __future__ import annotations

import json
import os

from arch_contracts import AuditRecord, AuditSink


class MemoryAuditSink(AuditSink):
    def __init__(self):
        self.records: list[AuditRecord] = []

    def write(self, record: AuditRecord) -> None:
        self.records.append(record)


class JsonlAuditSink(AuditSink):
    """每行一条 JSON，追加写，适合长期留痕。"""

    def __init__(self, path: str):
        self.path = path

    def write(self, record: AuditRecord) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n")


def build_audit_sink(name: str = "memory", path: str = "data/audit.jsonl") -> AuditSink:
    """按名字构造落点：memory / jsonl / sqlite（sqlite 的 path 为 .db 路径）。"""
    if name == "sqlite":
        from .sqlite import SqliteAuditSink
        return SqliteAuditSink(path)
    return {"memory": MemoryAuditSink, "jsonl": lambda: JsonlAuditSink(path)}[name]()
