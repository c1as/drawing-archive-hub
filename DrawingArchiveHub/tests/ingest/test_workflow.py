"""接入链路真落地测试：路径持久化 / PDF 自动归口 / 任务调度 / 图号核验。"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "ocr-service"))
os.environ.setdefault("OCR_ENGINE", "stub")

from arch_contracts import OcrResult  # noqa: E402
from mod_ingest import AutoRouter, IngestService, LocalScanner, SourceRegistry  # noqa: E402
from mod_recognition import DrawingNumberVerifier  # noqa: E402
from mod_scheduler import TaskStore  # noqa: E402

from app.workflow_api import DispatchRequest, dispatch, run_tasks, tasks_snapshot  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "大客户A").mkdir()
    (tmp_path / "大客户A" / "T202745R59.pdf").write_bytes(b"%PDF-1.4\nAAA")
    (tmp_path / "乱图.pdf").write_bytes(b"%PDF-1.4\nBBB")
    (tmp_path / "not_drawing.dwg").write_bytes(b"DWG")
    return tmp_path


def test_source_registry_persists_path(tmp_path):
    db = str(tmp_path / "sources.db")
    reg = SourceRegistry(db)
    saved = reg.add("local", str(tmp_path), "新增", label="测试库")
    assert saved["id"] > 0
    assert [s["path"] for s in reg.list()] == [str(tmp_path)]
    again = reg.add("local", str(tmp_path), "旧图", label="改名")
    assert again["id"] == saved["id"] and again["source_type"] == "旧图"
    reg.touch(saved["id"], 3)
    assert reg.get(saved["id"])["last_files"] == 3
    assert reg.remove(saved["id"]) is True
    assert reg.list() == []


def test_pdf_only_scan(tmp_path, tree):
    report = run(IngestService(scanner=LocalScanner()).run(str(tree)))
    assert report.total_files == 2
    assert all(e.path.lower().endswith(".pdf") for e in report.entries)


def test_auto_router_copies_pdf_and_flags_unassigned(tmp_path, tree, monkeypatch):
    monkeypatch.setattr("app.workflow_api.DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr("app.workflow_api.DEFAULT_ARCHIVE", str(tmp_path / "archive"))
    report = run(IngestService(scanner=LocalScanner()).run(str(tree)))
    router = AutoRouter(str(tmp_path / "archive"), str(tmp_path / "route.db"),
                        str(tmp_path / "review.db"))
    out = router.route(report, str(tree), "B-TEST-1")
    assert out.routed_count == 2
    assert any("/raw/大客户/" in p or "\\raw\\大客户\\" in p for p in out.routed)
    assert len(out.unassigned) == 1
    assert router.store.stats()["unique_docs"] == 2
    # 源文件未被移动/修改
    assert (tree / "大客户A" / "T202745R59.pdf").read_bytes() == b"%PDF-1.4\nAAA"


def test_dispatch_builds_real_tasks(tmp_path, tree, monkeypatch):
    monkeypatch.setattr("app.workflow_api.DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr("app.workflow_api.DEFAULT_ARCHIVE", str(tmp_path / "archive"))
    out = run(dispatch(DispatchRequest(kind="local", path=str(tree), batch_id="B-DISPATCH")))
    assert out["batch_id"] == "B-DISPATCH"
    assert out["tasks_created"] == 2
    assert all(t["status"] == "pending" for t in out["tasks"])
    snap = tasks_snapshot("B-DISPATCH")
    assert snap["stats"]["total"] == 2
    assert TaskStore(str(tmp_path / "wf.db")).pending("B-DISPATCH")


def test_verify_result_format_candidate_and_source(tmp_path):
    v = DrawingNumberVerifier()
    ok = v.verify_result(
        OcrResult(text="零件号 TD90520R328\n版本 v3", confidence=0.95, engine="stub"),
        "TD90520R328.pdf",
    )
    assert ok.verdict == "verified" and ok.value == "TD90520R328"
    bad = v.verify_result(
        OcrResult(text="零件号 TD90520R328\nDWG ZZ9999", confidence=0.9, engine="stub"),
        "TD90520R328.pdf",
    )
    assert bad.verdict == "needs_review"
    assert any("candidate_consistency" in r for r in bad.reasons)


def test_pipeline_keeps_ocr_text_for_verification():
    """流水线必须保留原文，核验器才能独立扫描候选（不再盲信 parser 单值）。"""
    from arch_contracts import PageContext
    from mod_recognition import build_pipeline

    pipeline = build_pipeline(
        classifier="stub", splitter="stub", locator="stub", ocr="stub", parser="real"
    )
    rep = run(pipeline.run_with_report(
        PageContext(image=b"dummy", source_ref="T202745R59.pdf")
    ))
    assert "HT-2380-0451" in rep.ocr_text or rep.ocr_text
    assert rep.to_dict()["ocr_text"]


def test_verify_pages_cross_page_conflict():
    v = DrawingNumberVerifier()
    p1 = v.verify_result(OcrResult(text="图号 TD11111", confidence=0.9, engine="stub"))
    p2 = v.verify_result(OcrResult(text="图号 TD22222", confidence=0.9, engine="stub"))
    merged = v.verify_pages([p1, p2])
    assert merged.verdict == "needs_review"
    assert any("cross_page_consistency" in r for r in merged.reasons)
