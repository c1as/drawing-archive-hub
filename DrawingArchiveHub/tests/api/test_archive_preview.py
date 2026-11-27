"""正式归档 PDF 缩略图/内联查看端点：真实文件 + 路径越界防护。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))
os.environ["OCR_ENGINE"] = "stub"

from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture
def formal_pdf(tmp_path, monkeypatch):
    root = tmp_path / "archive"
    pdf = root / "formal" / "T1" / "T1_p001.pdf"
    pdf.parent.mkdir(parents=True)
    img = Image.new("RGB", (420, 220), "white")
    ImageDraw.Draw(img).rectangle((20, 20, 400, 200), outline="black", width=3)
    img.save(pdf, "PDF", resolution=100.0)
    monkeypatch.setenv("ARCHIVE_ROOT", str(root))
    return "T1/T1_p001.pdf", pdf


def test_thumbnail_is_real_png(formal_pdf):
    ref, _ = formal_pdf
    r = client.get("/api/archive/thumbnail", params={"ref": ref})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("image/png")
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(r.content) > 200


def test_open_pdf_is_inline(formal_pdf):
    ref, _ = formal_pdf
    r = client.get("/api/archive/file", params={"ref": ref})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "inline" in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF-")


@pytest.mark.parametrize("bad", ["../raw/x.pdf", "T1/../../outside.pdf", "/etc/passwd",
                                  "C:/tmp/x.pdf", "T1/x.txt", "T1/missing.pdf", ""])
def test_reject_out_of_scope_or_missing(formal_pdf, bad):
    for path in ("/api/archive/thumbnail", "/api/archive/file"):
        r = client.get(path, params={"ref": bad})
        assert r.status_code == 400, (path, bad, r.text)


def _review_item(tmp_path, monkeypatch, source_pdf, candidate, source_ref=None):
    """建一个指向已登记来源目录的确认项。"""
    import json
    import sqlite3
    from mod_archive import ReviewQueue
    from mod_ingest import SourceRegistry

    workflow_db = tmp_path / "workflow.db"
    SourceRegistry(str(workflow_db)).add("local", str(source_pdf.parent))
    monkeypatch.setenv("WORKFLOW_DB", str(workflow_db))

    review_db = tmp_path / "review.db"
    ReviewQueue(str(review_db))
    monkeypatch.setenv("REVIEW_DB", str(review_db))
    conn = sqlite3.connect(review_db)
    cur = conn.execute(
        "INSERT INTO review_items (part_number, reason, category, batch_id, source_ref, "
        "page_index, status, created_at, candidates, extension_data) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("T1", "低置信", "low_confidence", "B-1", source_ref or str(source_pdf), 0, "pending",
         "2026-11-27T00:00:00", json.dumps([{"source_ref": candidate}]), "{}"),
    )
    item_id = cur.lastrowid
    conn.commit()
    conn.close()
    return item_id


def test_review_thumbnail_small_and_full(tmp_path, monkeypatch):
    src_dir = tmp_path / "source"
    src_dir.mkdir()
    pdf = src_dir / "T1.pdf"
    Image.new("RGB", (420, 220), "#eeeeee").save(pdf, "PDF", resolution=100.0)
    item_id = _review_item(tmp_path, monkeypatch, pdf, f"{pdf}#p1")

    small = client.get("/api/review/thumbnail", params={"item_id": item_id})
    assert small.status_code == 200, small.text
    assert small.content[:8] == b"\x89PNG\r\n\x1a\n"
    full = client.get("/api/review/thumbnail", params={"item_id": item_id, "full": "1"})
    assert full.status_code == 200, full.text
    assert len(full.content) >= len(small.content)

    missing = client.get("/api/review/thumbnail", params={"item_id": 999999})
    assert missing.status_code == 400


def test_review_thumbnail_rejects_unregistered_path(tmp_path, monkeypatch):
    src_dir = tmp_path / "source"
    src_dir.mkdir()
    pdf = src_dir / "T1.pdf"
    Image.new("RGB", (100, 100), "white").save(pdf, "PDF", resolution=100.0)
    outside = tmp_path / "outside.pdf"
    Image.new("RGB", (100, 100), "white").save(outside, "PDF", resolution=100.0)
    item_id = _review_item(tmp_path, monkeypatch, pdf, str(outside), source_ref=str(outside))
    r = client.get("/api/review/thumbnail", params={"item_id": item_id})
    assert r.status_code == 400

