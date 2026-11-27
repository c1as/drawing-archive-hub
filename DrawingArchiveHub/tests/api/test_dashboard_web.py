"""总览看板 Web API：客户库 CRUD + 聚合真实数据 + OCR 运行痕迹端点。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))
os.environ["OCR_ENGINE"] = "stub"

from app import dashboard_api, library_api, workflow_api  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(workflow_api, "DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr(library_api, "DEFAULT_DB", str(tmp_path / "wf.db"))
    monkeypatch.setattr(dashboard_api, "DEFAULT_DB", str(tmp_path / "wf.db"))
    return tmp_path


def test_library_crud_and_tree_with_paths(tmp_path):
    # 建库
    r = client.post("/api/ingest/libraries", json={
        "name": "a客户", "customer_type": "旧图", "strategy": "从严阈值",
    })
    assert r.status_code == 200
    lib_id = r.json()["id"]

    # 建库下真实目录并保存两个地址
    d1 = tmp_path / "dir1"
    d2 = tmp_path / "dir2"
    d1.mkdir(); d2.mkdir()
    for p in (d1, d2):
        s = client.post(f"/api/ingest/libraries/{lib_id}/sources", json={
            "kind": "local", "path": str(p), "source_type": "旧图",
        })
        assert s.status_code == 200, s.text

    tree = client.get("/api/ingest/libraries").json()["items"]
    lib = next(x for x in tree if x["id"] == lib_id)
    assert lib["source_count"] == 2
    assert len(lib["sources"]) == 2

    # 删一个地址
    sid = lib["sources"][0]["id"]
    assert client.delete(f"/api/ingest/library-sources/{sid}").json()["removed"] is True
    # 删库（来源变未归库）
    assert client.delete(f"/api/ingest/libraries/{lib_id}").json()["removed"] is True
    tree2 = client.get("/api/ingest/libraries").json()["items"]
    assert any(x["name"] == "未归库来源" for x in tree2)


def test_library_source_rejects_missing_dir(tmp_path):
    lib_id = client.post("/api/ingest/libraries", json={"name": "b客户"}).json()["id"]
    r = client.post(f"/api/ingest/libraries/{lib_id}/sources", json={
        "kind": "local", "path": str(tmp_path / "not_exist"),
    })
    assert r.status_code == 400
    assert "目录不存在" in r.json()["error"]["message"]


def test_overview_returns_real_zeros_no_fake(tmp_path):
    d = client.get("/api/dashboard/overview").json()
    assert d["kpi"]["today_processed"] == 0
    assert d["kpi"]["archived_total"] == 0
    assert d["kpi"]["auto_success_rate"] is None  # 无样本 → 前端「—」
    assert d["kpi"]["pending_review"] == 0
    assert d["recent_archives"] == []
    assert d["ocr_runs"]["stats"]["total"] == 0
    assert d["updated_at"]  # 真实时间戳
    assert "sources" in d  # 数据源可追溯


def test_overview_reflects_real_run_log(tmp_path):
    from mod_ops import RunLogStore
    log = RunLogStore(str(tmp_path / "ops.db"))
    log.add(trigger="auto", engine="paddle", part_number="HT-1",
            verdict="verified", ok=True, elapsed_ms=1500)
    log.add(trigger="auto", ok=False, error="fail")
    d = client.get("/api/dashboard/overview").json()
    runs = d["ocr_runs"]
    assert runs["stats"]["total"] == 2
    assert runs["stats"]["auto_runs"] == 2
    assert len(runs["recent"]) == 2
    assert runs["recent"][0]["part_number"] in ("HT-1", "")


def test_archive_docs_real_index_no_fake(tmp_path):
    from mod_archive import ArchiveIndex
    idx = ArchiveIndex(str(tmp_path / "archive_index.db"))
    idx.add("NEW20261127", "formal/x.pdf", "abc", 100,
            customer_type="大客户", batch_id="B-1")

    d = client.get("/api/archive/docs").json()
    assert d["total"] == 1
    assert d["items"][0]["part_number"] == "NEW20261127"
    hit = client.get("/api/archive/docs", params={"keyword": "new2026"}).json()
    assert hit["total"] == 1  # 大小写不敏感检索
    miss = client.get("/api/archive/docs", params={"keyword": "zzz"}).json()
    assert miss["total"] == 0


def test_runs_endpoint_filters_and_stats(tmp_path):
    from mod_ops import RunLogStore
    log = RunLogStore(str(tmp_path / "ops.db"))
    log.add(trigger="auto", batch_id="B-1", ok=True)
    log.add(trigger="manual", batch_id="B-2", ok=True)
    r = client.get("/api/ops/runs", params={"trigger": "auto"})
    assert r.status_code == 200
    d = r.json()
    assert len(d["items"]) == 1
    assert d["items"][0]["trigger"] == "auto"
    assert d["stats"]["auto_runs"] == 1

    bad = client.get("/api/ops/runs", params={"trigger": "bogus"})
    assert bad.status_code == 400
