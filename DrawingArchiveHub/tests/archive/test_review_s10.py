"""S10 专项：异常分类入队、批次筛选、CSV/JSON 导出、状态流转与统计。"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import PageContext, PartNumber, RecognizedDrawing, ReviewItem  # noqa: E402
from mod_archive import ArchiveService, ReviewQueue  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def item(pn, category, batch, source="", page=0):
    return ReviewItem(
        part_number=pn, reason=category, created_at=None,
        extension_data={"category": category, "batch_id": batch,
                        "source_ref": source, "page_index": page},
    )


def test_submit_and_query_filters(tmp_path):
    q = ReviewQueue(str(tmp_path / "q.db"))
    q.submit(item("PN-A", "low_confidence", "B1", "src/a.pdf", 1))
    q.submit(item("PN-B", "version_conflict", "B1"))
    q.submit(item("PN-C", "unassigned", "B2", "src/c.pdf", 3))
    assert len(q.query()) == 3
    assert len(q.query(batch_id="B1")) == 2
    assert len(q.query(status="pending")) == 3
    assert len(q.query(category="version_conflict")) == 1
    assert len(q.query(part_number="PN-C")) == 1
    row = q.query(batch_id="B2")[0]
    assert row["source_ref"] == "src/c.pdf" and row["page_index"] == 3


def test_status_transition_pending_to_claimed_to_resolved(tmp_path):
    q = ReviewQueue(str(tmp_path / "q.db"))
    iid = q.submit(item("PN-A", "low_confidence", "B1"))
    assert q.claim(iid, "alice") is True
    assert q.claim(iid, "bob") is False  # 已被领取
    assert q.get(iid)["status"] == "claimed"
    assert q.resolve(iid, "resolved", "alice", "确认归档") is True
    final = q.get(iid)
    assert final["status"] == "resolved"
    assert final["resolved_by"] == "alice" and final["resolution_note"] == "确认归档"
    assert final["resolved_at"]
    assert q.resolve(iid, "rejected") is False  # 已办结不可再改


def test_reject_transition_and_stats(tmp_path):
    q = ReviewQueue(str(tmp_path / "q.db"))
    q.submit(item("PN-A", "low_confidence", "B1"))
    q.submit(item("PN-B", "unassigned", "B2"))
    iid = q.query(category="low_confidence")[0]["id"]
    assert q.resolve(iid, "rejected", "bob", "识别错误") is True
    s = q.stats()
    assert s["total"] == 2
    assert s["by_status"] == {"pending": 1, "claimed": 0, "resolved": 0, "rejected": 1}
    assert s["by_batch"] == {"B1": 1, "B2": 1}
    assert "low_confidence" in s["by_category"]


def test_export_csv_and_json(tmp_path):
    q = ReviewQueue(str(tmp_path / "q.db"))
    q.submit(item("PN-A", "low_confidence", "B1", "src/a.pdf", 1))
    q.submit(item("PN-B", "version_conflict", "B2"))
    csv_path = str(tmp_path / "review.csv")
    assert q.export(csv_path, "csv", batch_id="B1") == 1
    with open(csv_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and rows[0]["part_number"] == "PN-A"
    json_path = str(tmp_path / "review.json")
    assert q.export(json_path, "json") == 2
    assert len(json.load(open(json_path, encoding="utf-8"))) == 2


def test_archive_service_routes_all_exception_categories(tmp_path):
    q = ReviewQueue(str(tmp_path / "q.db"))
    svc = ArchiveService(str(tmp_path / "arch"), review_sink=q,
                         validate_pdf=True, min_confidence=0.8)

    def d(pn, conf=0.95, extra=None):
        return RecognizedDrawing(
            part_number=PartNumber(value=pn, confidence=conf),
            page=PageContext(image=b"%PDF-", source_ref=f"src/{pn}.pdf"),
            full_text=pn, extension_data=extra or {},
        )

    run(svc.archive(d("PN-1"), b"FAKE"))                       # invalid_pdf
    run(svc.archive(d("PN-2", conf=0.4), b"%PDF-1.4"))          # low_confidence
    run(svc.archive(d("PN-3"), b"%PDF-1.4"))                    # 归档成功
    run(svc.archive(d("PN-3"), b"%PDF-1.5"))                    # version_conflict

    cats = {r["category"] for r in q.query()}
    assert cats == {"invalid_pdf", "low_confidence", "version_conflict"}
    assert len(q.query(status="pending")) == 3
    # 未归口来自 mod_ingest，可直接在队列登记
    q.submit(item("PN-4", "unassigned", "B9", "src/unknown.pdf"))
    assert "unassigned" in {r["category"] for r in q.query()}
