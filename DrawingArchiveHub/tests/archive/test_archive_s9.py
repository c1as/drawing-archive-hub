"""S9 专项：批次索引、PDF 双重校验、置信度门槛、四类目录布局。"""
from __future__ import annotations

import asyncio
import json
import os
import sys

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import (  # noqa: E402
    DrawingCandidate, PageContext, PartNumber, RecognizedDrawing, VersionDecisionKind,
)
from mod_archive import (  # noqa: E402
    ArchiveIndex, ArchiveLayout, ArchiveService, ARCHIVE_DIRS, MemoryReviewSink,
)


def run(coro):
    return asyncio.run(coro)


def drawing(pn="HT-2380-0451", conf=0.95, source="src/dir/a.pdf", page=2, extra=None):
    return RecognizedDrawing(
        part_number=PartNumber(value=pn, confidence=conf),
        page=PageContext(image=b"%PDF-1.4\n", source_ref=source, page_index=page),
        full_text="零件号 " + pn + " 原文",
        extension_data=extra or {},
    )


def test_index_query_and_batch_stats(tmp_path):
    idx = ArchiveIndex(str(tmp_path / "idx.db"))
    idx.add("HT-2380-0451", "HT-2380/a.pdf", "sha1", 100, "src/a.pdf", "B001", 1, "大客户", "原文")
    idx.add("HT-2380-0451", "HT-2380/b.pdf", "sha2", 120, "src/b.pdf", "B002", 2, "小客户", "原文2")
    assert idx.count() == 2
    assert len(idx.query(part_number="HT-2380-0451")) == 2
    assert len(idx.query(batch_id="B001")) == 1
    assert len(idx.query(sha256="sha2")) == 1
    assert idx.stats_by_batch() == {"B001": 1, "B002": 1}


def test_batch_index_records_source_page_raw_text(tmp_path):
    idx = ArchiveIndex(str(tmp_path / "idx.db"))
    svc = ArchiveService(str(tmp_path / "arch"), batch_id="B-20261126", index=idx)
    d = drawing()
    r = run(svc.run_batch([(d, b"%PDF-1.4\nx")]))
    assert r.archived == ["HT-2380-0451"] and r.indexed == 1
    row = idx.query()[0]
    assert row["source_ref"] == "src/dir/a.pdf" and row["page_index"] == 2
    assert row["batch_id"] == "B-20261126" and "HT-2380" in row["raw_text"]


def test_pdf_header_validation_routes_to_review(tmp_path):
    sink = MemoryReviewSink()
    svc = ArchiveService(str(tmp_path), review_sink=sink, validate_pdf=True)
    decision = run(svc.archive(drawing(), b"NOT-A-PDF"))  # 扩展名 .pdf，字节伪装
    assert decision.kind == VersionDecisionKind.REVIEW
    assert sink.items[0].extension_data["category"] == "invalid_pdf"
    files = [f for dp, _ds, fs in os.walk(tmp_path) for f in fs]
    assert files == []  # 伪装文件绝不落正式库


def test_low_confidence_routes_to_review(tmp_path):
    sink = MemoryReviewSink()
    svc = ArchiveService(str(tmp_path), review_sink=sink, min_confidence=0.8)
    decision = run(svc.archive(drawing(conf=0.6), b"%PDF-1.4\n"))
    assert decision.kind == VersionDecisionKind.REVIEW
    assert sink.items[0].extension_data["category"] == "low_confidence"


def test_multi_candidate_marker_routes_to_review(tmp_path):
    sink = MemoryReviewSink()
    svc = ArchiveService(str(tmp_path), review_sink=sink)
    d = drawing(extra={"needs_review": True, "review_reasons": ["multi_candidate"]})
    assert run(svc.archive(d, b"%PDF-1.4\n")).kind == VersionDecisionKind.REVIEW
    assert sink.items[0].extension_data["category"] == "low_confidence"


def test_four_directory_layout_and_batch_manifest(tmp_path):
    root = tmp_path / "arch"
    svc = ArchiveService(str(root), batch_id="B3", layout=True)
    run(svc.run_batch([(drawing(), b"%PDF-1.4\nx")]))
    for name in ARCHIVE_DIRS:
        assert (root / name).is_dir()
    assert (root / "formal" / "HT-2380" / "HT-2380-0451_p003.pdf").is_file()
    manifest = json.load(open(root / "batches" / "B3" / "manifest.json", encoding="utf-8"))
    assert manifest["batch_id"] == "B3" and manifest["archived"] == ["HT-2380-0451"]


def test_default_layout_stays_legacy(tmp_path):
    svc = ArchiveService(str(tmp_path))
    run(svc.archive(drawing(), b"%PDF-1.4\n"))
    assert (tmp_path / "HT-2380" / "HT-2380-0451_p003.pdf").is_file()
    assert not (tmp_path / "formal").exists()


def test_version_conflict_still_no_overwrite(tmp_path):
    sink = MemoryReviewSink()
    root = tmp_path / "arch"
    svc = ArchiveService(str(root), review_sink=sink)
    run(svc.archive(drawing(), b"%PDF-1.4\nA"))
    d = run(svc.archive(drawing(), b"%PDF-1.4\nB"))
    assert d.kind == VersionDecisionKind.REVIEW
    assert sink.items[0].extension_data["category"] == "version_conflict"
    assert len(sink.items[0].candidates) == 2
    with open(root / "HT-2380" / "HT-2380-0451_p003.pdf", "rb") as f:
        assert f.read() == b"%PDF-1.4\nA"
