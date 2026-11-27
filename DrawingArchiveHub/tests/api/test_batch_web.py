"""批次进度看板 Web API：真实 TestClient + SQLite 端到端。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))

os.environ["OCR_ENGINE"] = "stub"  # 导入 app.main 前锁定，避免加载 paddle

from app import batch_api  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture
def batch_db(tmp_path, monkeypatch):
    db = str(tmp_path / "batches.db")
    monkeypatch.setattr(batch_api, "DEFAULT_DB", db)
    return db


def test_progress_empty_state(batch_db):
    r = client.get("/api/batches/progress")
    assert r.status_code == 200
    d = r.json()
    assert d["rows"] == []
    assert d["summary"]["batches"] == 0
    assert d["latest_batch_id"] == ""


def test_progress_real_rows(batch_db):
    store = batch_api.get_store()
    store.record_batch("B-WEB", {
        "大客户": {"total": 4, "done": 3, "failed": 0, "running": 1, "pending": 0},
        "小客户": {"total": 2, "done": 2, "failed": 0, "running": 0, "pending": 0},
    })
    r = client.get("/api/batches/progress")
    assert r.status_code == 200
    d = r.json()
    assert len(d["rows"]) == 2
    assert d["summary"]["batches"] == 1
    assert d["summary"]["files"] == 6
    assert d["latest_batch_id"] == "B-WEB"
    by_type = {row["customer_type"]: row for row in d["rows"]}
    assert by_type["大客户"]["progress_pct"] == 75.0
    assert by_type["小客户"]["status"] == "done"


def test_progress_filter_by_batch(batch_db):
    store = batch_api.get_store()
    store.record_batch("B-A", {"大客户": {"total": 1, "done": 1}})
    store.record_batch("B-B", {"零散": {"total": 1, "done": 0, "pending": 1}})
    r = client.get("/api/batches/progress", params={"batch_id": "B-B"})
    assert r.status_code == 200
    d = r.json()
    assert len(d["rows"]) == 1
    assert d["rows"][0]["customer_type"] == "零散"
