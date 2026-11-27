"""接入编排 Web API 联调：路径保存 / dispatch / 任务 / PDF-only / 图号核验。"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))
os.environ["OCR_ENGINE"] = "stub"

from app import batch_api, workflow_api  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(workflow_api, "DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr(batch_api, "DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr(workflow_api, "DEFAULT_ARCHIVE", str(tmp_path / "archive"))
    return tmp_path


@pytest.fixture
def pdf_tree(isolated_db):
    d = isolated_db / "incoming"
    (d / "大客户A").mkdir(parents=True)
    (d / "大客户A" / "TD90520R328.pdf").write_bytes(b"%PDF-1.4\nAAA")
    (d / "乱图.pdf").write_bytes(b"%PDF-1.4\nBBB")
    (d / "photo.png").write_bytes(b"not a pdf")
    return d


def test_save_and_list_source(pdf_tree):
    r = client.post("/api/ingest/saved", json={
        "kind": "local", "path": str(pdf_tree), "source_type": "新增", "label": "真目录",
    })
    assert r.status_code == 200
    sid = r.json()["id"]
    d = client.get("/api/ingest/saved").json()
    assert any(s["id"] == sid and s["path"] == str(pdf_tree) for s in d["items"])
    assert client.delete(f"/api/ingest/saved/{sid}").json()["removed"] is True
    assert sid not in [s["id"] for s in client.get("/api/ingest/saved").json()["items"]]


def test_save_rejects_missing_path():
    r = client.post("/api/ingest/saved", json={"kind": "local", "path": "D:/definitely/not/here"})
    assert r.status_code == 400


def test_dispatch_pdf_only_and_tasks(pdf_tree):
    r = client.post("/api/ingest/dispatch", json={
        "kind": "local", "path": str(pdf_tree), "batch_id": "B-WEB",
    })
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["scan"]["total_files"] == 2  # png 被默认 PDF-only 过滤
    assert d["routing"]["routed_count"] == 2
    assert d["tasks_created"] == 2
    tasks = client.get("/api/scheduler/tasks", params={"batch_id": "B-WEB"}).json()
    assert tasks["stats"]["total"] == 2
    assert all(t["status"] == "pending" for t in tasks["items"])
    progress = client.get("/api/batches/progress", params={"batch_id": "B-WEB"}).json()
    assert sum(r["total"] for r in progress["rows"]) == 2  # 按客户类型分组：大客户1 + 未知1


def test_dispatch_from_saved_source(pdf_tree):
    sid = client.post("/api/ingest/saved", json={
        "kind": "local", "path": str(pdf_tree), "source_type": "旧图",
    }).json()["id"]
    r = client.post("/api/ingest/dispatch", json={"source_id": sid, "batch_id": "B-SAVED"})
    assert r.status_code == 200, r.text
    assert r.json()["tasks_created"] == 2
    saved = [s for s in client.get("/api/ingest/saved").json()["items"] if s["id"] == sid][0]
    assert saved["last_files"] == 2 and saved["last_scan_at"]


def test_ocr_rejects_image_by_default_and_verifies_pdf():
    buf = io.BytesIO()
    Image.new("RGB", (320, 120), "white").save(buf, format="PNG")
    r = client.post("/ocr", files={"image": ("x.png", buf.getvalue(), "image/png")})
    assert r.status_code == 400 and "仅识别 PDF" in r.json()["error"]["message"]

    pdf = io.BytesIO()
    Image.new("RGB", (320, 120), "white").save(pdf, format="PDF")
    r = client.post("/ocr", files={"image": ("TD90520R328.pdf", pdf.getvalue(), "application/pdf")})
    assert r.status_code == 200, r.text
    ext = r.json()["extension_data"]
    assert ext["source_type"] == "pdf" and "verification" in ext
    assert ext["verification"]["verdict"] in ("verified", "needs_review", "rejected")
