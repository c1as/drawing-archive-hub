"""总体流程定义 API：默认定义、保存、校验、恢复默认。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))
os.environ["OCR_ENGINE"] = "stub"

from app.main import app  # noqa: E402

client = TestClient(app)


def test_flow_default_and_save(tmp_path, monkeypatch):
    target = tmp_path / "flow.json"
    monkeypatch.setenv("FLOW_FILE", str(target))

    r = client.get("/api/flow/definition")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["saved"] is False
    assert len(data["nodes"]) >= 10
    assert len(data["edges"]) >= 10

    data["nodes"][0]["title"] = "建立客户库（已改）"
    saved = client.put("/api/flow/definition", json=data)
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"] is True
    assert json.loads(target.read_text(encoding="utf-8"))["nodes"][0]["title"] == "建立客户库（已改）"

    again = client.get("/api/flow/definition").json()
    assert again["nodes"][0]["title"] == "建立客户库（已改）"


def test_flow_rejects_bad_ref(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_FILE", str(tmp_path / "flow.json"))
    bad = {
        "nodes": [{"id": "a", "title": "A", "kind": "start"},
                  {"id": "b", "title": "B", "kind": "end"}],
        "edges": [{"from": "a", "to": "missing", "label": "x"}],
    }
    r = client.put("/api/flow/definition", json=bad)
    assert r.status_code == 400
    assert "不存在的节点" in r.text


def test_flow_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_FILE", str(tmp_path / "flow.json"))
    client.put("/api/flow/definition", json={
        "nodes": [{"id": "x", "title": "临时", "kind": "process"}], "edges": [],
    })
    reset = client.post("/api/flow/reset")
    assert reset.status_code == 200, reset.text
    doc = reset.json()
    assert doc["nodes"][0]["title"] == "建立客户库"
    assert any(e["label"] == "无法确认" for e in doc["edges"])


def test_flow_canvas_coordinates(tmp_path, monkeypatch):
    target = tmp_path / "flow.json"
    target.write_text(json.dumps({
        "nodes": [{"id": "a", "title": "旧定义", "kind": "process"}], "edges": [],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("FLOW_FILE", str(target))

    old = client.get("/api/flow/definition").json()
    assert 40 <= old["nodes"][0]["x"] <= 1360
    assert 40 <= old["nodes"][0]["y"] <= 780

    old["nodes"][0]["x"] = 321
    old["nodes"][0]["y"] = 222
    saved = client.put("/api/flow/definition", json=old)
    assert saved.status_code == 200, saved.text
    assert saved.json()["nodes"][0]["x"] == 321
    assert json.loads(target.read_text(encoding="utf-8"))["nodes"][0]["y"] == 222
