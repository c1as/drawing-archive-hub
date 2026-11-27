"""Mod.Audit（S11/S12）：全过程记录、追溯、报表看板 + SQLite 持久化。"""
from __future__ import annotations

from .fields import (
    RECOGNITION_KEY, STATUS_EXCEPTION, STATUS_FAILED, STATUS_SUCCESS,
    build_recognition_fields, extract_recognition_fields, recognition_summary,
)
from .sinks import MemoryAuditSink, JsonlAuditSink, build_audit_sink
from .sqlite import SqliteAuditSink
from .log import AuditLogService
from .publisher import InMemoryEventPublisher, build_event_publisher
from .service import AuditService, AuditReport

__version__ = "1.1.0"
__all__ = [
    "__version__", "AuditService", "AuditReport", "AuditLogService",
    "MemoryAuditSink", "JsonlAuditSink", "SqliteAuditSink", "build_audit_sink",
    "RECOGNITION_KEY", "STATUS_SUCCESS", "STATUS_FAILED", "STATUS_EXCEPTION",
    "build_recognition_fields", "extract_recognition_fields", "recognition_summary",
    "InMemoryEventPublisher", "build_event_publisher",
]
