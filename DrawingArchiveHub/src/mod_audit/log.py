"""审计日志服务：写入 + 按目标追溯。实现 Arch.Contracts.AuditLog。"""
from __future__ import annotations

import json
import os

from arch_contracts import AuditLog, AuditRecord

from .sinks import MemoryAuditSink


class AuditLogService(AuditLog):
    def __init__(self, sink=None):
        self.sink = sink or MemoryAuditSink()

    def write(self, record: AuditRecord) -> None:
        self.sink.write(record)

    def all(self) -> list[AuditRecord]:
        """全部记录：优先用 sink 自带的查询能力，兼容 memory / jsonl / sqlite。"""
        loader = getattr(self.sink, "all", None)
        if callable(loader):
            return loader()
        records = getattr(self.sink, "records", None)
        if records is not None:
            return list(records)
        path = getattr(self.sink, "path", None)
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                return [AuditRecord(**json.loads(line)) for line in f if line.strip()]
        return []

    def query(self, target: str) -> list[AuditRecord]:
        q = getattr(self.sink, "query", None)
        if callable(q):  # sqlite sink：下推到索引查询
            return q(target)
        return [r for r in self.all() if r.target == target]

    def trace(self, target: str) -> list[AuditRecord]:
        """追溯：按目标返回完整链路（按 occurred_at 排序，缺失者排后）。"""
        records = self.query(target)
        ts = lambda r: (r.occurred_at is None, r.occurred_at or "")
        return sorted(records, key=ts)
