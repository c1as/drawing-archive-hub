"""Mod.Audit 单元测试：记录/追溯/报表/事件/协议符合。"""
from __future__ import annotations

import json
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import Archived, AuditLog, AuditSink, DomainEventPublisher  # noqa: E402
from mod_audit import (  # noqa: E402
    AuditLogService, AuditService, InMemoryEventPublisher, JsonlAuditSink, MemoryAuditSink,
)


def test_record_and_trace():
    a = AuditService()
    a.record("ingest", "doc#p1", detail="扫描")
    a.record("archive", "doc#p1", detail="归档")
    a.record("ingest", "doc#p2", detail="另一页")
    chain = a.trace("doc#p1")
    assert len(chain) == 2
    assert [r.action for r in chain] == ["ingest", "archive"]


def test_report():
    a = AuditService()
    a.record("ingest", "x", actor="u1")
    a.record("ingest", "y", actor="u1")
    a.record("archive", "z", actor="u2")
    rep = a.report()
    assert rep.total == 3
    assert rep.by_action == {"ingest": 2, "archive": 1}
    assert rep.by_actor == {"u1": 2, "u2": 1}


def test_jsonl_sink(tmp_path):
    sink = JsonlAuditSink(str(tmp_path / "audit.jsonl"))
    a = AuditService(audit_log=AuditLogService(sink))
    a.record("ingest", "x")
    a.record("archive", "x")
    lines = open(tmp_path / "audit.jsonl", encoding="utf-8").read().strip().split("\n")
    assert len(lines) == 2
    assert json.loads(lines[0])["action"] == "ingest"


def test_trace_apnd_and_order(tmp_path):
    from arch_contracts import AuditRecord
    from datetime import datetime, timedelta
    sink = MemoryAuditSink()
    log = AuditLogService(sink)
    t0 = datetime(2026, 1, 1, 10, 0, 0)
    log.write(AuditRecord(action="b", target="x", occurred_at=t0 + timedelta(seconds=2)))
    log.write(AuditRecord(action="a", target="x", occurred_at=t0))
    assert [r.action for r in log.trace("x")] == ["a", "b"]


def test_event_publisher_subscribe():
    pub = InMemoryEventPublisher()
    got = []
    pub.subscribe("archived", lambda e: got.append(e))
    ev = Archived(target_path="a.pdf")
    pub.publish(ev)
    assert got == [ev]
    assert pub.events == [ev]


def test_protocols_conformance():
    assert isinstance(MemoryAuditSink(), AuditSink)
    assert isinstance(JsonlAuditSink("/tmp/a.jsonl"), AuditSink)
    assert isinstance(AuditLogService(), AuditLog)
    assert isinstance(InMemoryEventPublisher(), DomainEventPublisher)
