"""AuditService：记录全链路事件 + 追溯 + 报表。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from arch_contracts import AuditRecord

from .fields import extract_recognition_fields
from .log import AuditLogService
from .publisher import InMemoryEventPublisher


@dataclass
class AuditReport:
    total: int = 0
    by_action: dict[str, int] = field(default_factory=dict)
    by_actor: dict[str, int] = field(default_factory=dict)
    by_status: dict[str, int] = field(default_factory=dict)
    by_provider: dict[str, int] = field(default_factory=dict)


class AuditService:
    def __init__(self, audit_log: AuditLogService | None = None, publisher: InMemoryEventPublisher | None = None):
        self.log = audit_log or AuditLogService()
        self.publisher = publisher or InMemoryEventPublisher()

    def record(
        self, action: str, target: str, actor: str = "system", detail: str = "",
        *, data: dict | None = None, trace_id: str = "",
    ) -> AuditRecord:
        """记录事件；data 写入 extension_data（结构化审计字段），不改冻结 DTO。"""
        r = AuditRecord(
            action=action, target=target, actor=actor, detail=detail,
            occurred_at=datetime.now(), trace_id=trace_id or self._now_trace(),
            extension_data=dict(data) if data else None,
        )
        self.log.write(r)
        return r

    @staticmethod
    def _now_trace() -> str:
        return datetime.now().strftime("%Y%m%d%H%M%S%f")

    def trace(self, target: str) -> list[AuditRecord]:
        """任一图纸可回溯至来源/页码。"""
        return self.log.trace(target)

    def report(self) -> AuditReport:
        records = self.log.all()
        statuses = Counter()
        providers = Counter()
        for r in records:
            fields = extract_recognition_fields(r)
            if not fields:
                continue
            statuses[fields.get("status", "unknown")] += 1
            for name in (fields.get("providers") or {}).values():
                providers[name] += 1
        return AuditReport(
            total=len(records),
            by_action=dict(Counter(r.action for r in records)),
            by_actor=dict(Counter(r.actor for r in records)),
            by_status=dict(statuses),
            by_provider=dict(providers),
        )
