"""审计增强测试：结构化字段 / SQLite 持久化 / 主流程自动埋点。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import AuditSink, PageContext  # noqa: E402
from mod_audit import (  # noqa: E402
    RECOGNITION_KEY, STATUS_FAILED, STATUS_SUCCESS,
    AuditLogService, AuditService, SqliteAuditSink, build_audit_sink,
    build_recognition_fields, extract_recognition_fields, recognition_summary,
)
from mod_recognition import build_pipeline  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_build_recognition_fields_contains_all_structured_columns():
    fields = build_recognition_fields(
        source_ref="doc.pdf#p1", trace_id="t-1", duration_ms=12.5,
        providers={"ocr": "PaddleOcr"}, stages=[{"stage": "ocr", "ok": True}],
        recognized_part="TD123", confidence=0.9, errors=[], image_bytes=1024,
    )
    assert fields["schema"] == "recognition/audit/v1"
    assert fields["status"] == STATUS_SUCCESS
    assert fields["trace_id"] == "t-1"
    assert fields["providers"] == {"ocr": "PaddleOcr"}
    assert fields["stages"][0]["stage"] == "ocr"
    assert fields["duration_ms"] == 12.5
    assert fields["image_bytes"] == 1024
    assert "part=TD123" in recognition_summary(fields)


def test_build_recognition_fields_marks_failure():
    fields = build_recognition_fields(errors=["OCR 失败"], recognized_part="")
    assert fields["status"] == STATUS_FAILED
    assert fields["errors"] == ["OCR 失败"]


def test_audit_record_extension_roundtrip():
    fields = build_recognition_fields(source_ref="x", trace_id="t-2")
    a = AuditService()
    r = a.record("recognize", "x", data={RECOGNITION_KEY: fields}, trace_id="t-2")
    assert r.trace_id == "t-2"
    assert extract_recognition_fields(r)["trace_id"] == "t-2"
    assert extract_recognition_fields(a.record("ingest", "x")) == {}


def test_sqlite_sink_persists_and_queries(tmp_path):
    db = str(tmp_path / "nested" / "audit.db")
    sink = SqliteAuditSink(db)
    assert isinstance(sink, AuditSink)
    a = AuditService(AuditLogService(sink))
    fields = build_recognition_fields(source_ref="doc#p1", trace_id="tr-1", recognized_part="TD123")
    a.record("recognize", "doc#p1", data={RECOGNITION_KEY: fields}, trace_id="tr-1")
    a.record("archive", "doc#p1", detail="归档")

    # 重新打开数据库，数据仍在
    reopened = AuditLogService(SqliteAuditSink(db))
    chain = reopened.trace("doc#p1")
    assert [r.action for r in chain] == ["recognize", "archive"]
    assert extract_recognition_fields(chain[0])["status"] == STATUS_SUCCESS
    assert reopened.query("other") == []
    assert len(reopened.all()) == 2
    assert sink.count() == 2
    assert len(SqliteAuditSink(db).query_trace("tr-1")) == 1


def test_report_from_sqlite_includes_structured_counts(tmp_path):
    db = str(tmp_path / "audit.db")
    a = AuditService(AuditLogService(SqliteAuditSink(db)))
    a.record("recognize", "a", data={RECOGNITION_KEY: build_recognition_fields(
        providers={"ocr": "Stub"}, status=STATUS_SUCCESS)})
    a.record("recognize", "b", data={RECOGNITION_KEY: build_recognition_fields(
        providers={"ocr": "Stub"}, status=STATUS_FAILED)})
    rep = a.report()
    assert rep.total == 2
    assert rep.by_action == {"recognize": 2}
    assert rep.by_status == {STATUS_SUCCESS: 1, STATUS_FAILED: 1}
    assert rep.by_provider == {"Stub": 2}


def test_build_audit_sink_sqlite(tmp_path):
    assert isinstance(build_audit_sink("sqlite", str(tmp_path / "audit.db")), SqliteAuditSink)


def test_pipeline_auto_audit_to_sqlite(tmp_path):
    """主流程每次 run_with_report 自动落一条 recognize 审计记录。"""
    db = str(tmp_path / "audit.db")
    audit = AuditService(AuditLogService(SqliteAuditSink(db)))
    pipeline = build_pipeline(
        classifier="stub", splitter="stub", locator="stub",
        ocr="stub", parser="stub", audit=audit,
    )
    page = PageContext(image=b"\x89PNG\r\n" + b"x" * 2048, source_ref="auto.pdf#p1")
    report = run(pipeline.run_with_report(page))
    assert report.trace_id
    assert report.recognized_part == "HT-2380-0451"

    records = AuditLogService(SqliteAuditSink(db)).query("auto.pdf#p1")
    assert len(records) == 1
    r = records[0]
    assert r.action == "recognize"
    assert r.trace_id == report.trace_id
    fields = extract_recognition_fields(r)
    assert fields["status"] == STATUS_SUCCESS
    assert fields["trace_id"] == report.trace_id
    assert fields["recognized_part"] == "HT-2380-0451"
    assert [s["stage"] for s in fields["stages"]] == ["classify", "split", "locate", "ocr", "parse"]
    assert fields["providers"]["ocr"] == "OcrEngineStub"
    assert fields["duration_ms"] >= 0
    assert fields["source_ref"] == "auto.pdf#p1"


def test_pipeline_failed_run_also_audited(tmp_path):
    db = str(tmp_path / "audit.db")
    audit = AuditService(AuditLogService(SqliteAuditSink(db)))
    pipeline = build_pipeline(classifier="stub", splitter="noop", ocr="stub", audit=audit)
    report = run(pipeline.run_with_report(PageContext(image=b"x", source_ref="bad.pdf")))
    assert report.errors
    fields = extract_recognition_fields(AuditLogService(SqliteAuditSink(db)).query("bad.pdf")[0])
    assert fields["status"] == STATUS_FAILED
    assert fields["errors"] == report.errors


def test_pipeline_exception_also_audited(tmp_path):
    """异常路径同样留痕，且异常原样抛出。"""
    class BoomSplitter:
        async def split(self, page):
            raise RuntimeError("boom")

    db = str(tmp_path / "audit.db")
    audit = AuditService(AuditLogService(SqliteAuditSink(db)))
    pipeline = build_pipeline(classifier="stub", ocr="stub", audit=audit)
    pipeline.splitter = BoomSplitter()
    with pytest.raises(RuntimeError, match="boom"):
        run(pipeline.run_with_report(PageContext(image=b"x", source_ref="boom.pdf")))
    fields = extract_recognition_fields(AuditLogService(SqliteAuditSink(db)).query("boom.pdf")[0])
    assert fields["status"] == "exception"
    assert "boom" in " ".join(fields["errors"])


def test_default_pipeline_has_in_memory_audit():
    """不注入 audit 时仍有内存埋点，且不影响识别结果。"""
    pipeline = build_pipeline(classifier="stub", splitter="stub", locator="stub", ocr="stub", parser="stub")
    report = run(pipeline.run_with_report(PageContext(image=b"x" * 2048, source_ref="mem")))
    records = pipeline.audit.log.all()
    assert len(records) == 1
    assert records[0].action == "recognize"
    assert extract_recognition_fields(records[0])["trace_id"] == report.trace_id
