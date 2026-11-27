"""数据接入 Web API：三类来源扫描 + 参数校验 + 端点联调（真实 TestClient）。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "ocr-service"))
sys.path.insert(0, str(_ROOT / "src"))

os.environ["OCR_ENGINE"] = "stub"  # 必须在导入 app.main 前锁定，避免加载 paddle 模型

from app.errors import BadRequest  # noqa: E402
from app.ingest_api import IngestScanRequest, scan_source, validate_request  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def run(coro):
    return asyncio.run(coro)


def _pdf(tag: bytes) -> bytes:
    return b"%PDF-1.4\n" + tag + b"\n%%EOF\n"


@pytest.fixture
def source_tree(tmp_path):
    (tmp_path / "大客户A").mkdir()
    (tmp_path / "大客户A" / "a.pdf").write_bytes(_pdf(b"A"))
    (tmp_path / "大客户A" / "a_v2.pdf").write_bytes(_pdf(b"B"))
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf at all")
    return tmp_path


@pytest.fixture
def http_source():
    pdf_a, pdf_b = _pdf(b"A"), _pdf(b"B")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/index.json":
                body = json.dumps({"files": ["files/a.pdf", "files/b.pdf"]}).encode()
            elif self.path == "/files/a.pdf":
                body = pdf_a
            elif self.path == "/files/b.pdf":
                body = pdf_b
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_scan_local_real_pdf_and_version_candidate(source_tree):
    d = run(scan_source(IngestScanRequest(kind="local", path=str(source_tree))))
    assert d["total_files"] == 2
    assert d["total_bytes"] > 0
    assert d["scanned_at"]
    assert len(d["errors"]) == 1 and "broken.pdf" in d["errors"][0]
    assert d["governance"].get("大客户A") == 2
    assert len(d["version_candidates"]) == 1  # a.pdf / a_v2.pdf 同基名、内容不同
    assert d["duplicate_files"] == 0


def test_scan_local_source_type_passthrough(source_tree):
    d = run(scan_source(IngestScanRequest(
        kind="local", path=str(source_tree), source_type="混乱资料"
    )))
    assert d["entries"] and all(e["source_type"] == "混乱资料" for e in d["entries"])


def test_scan_smb_alias(source_tree):
    d = run(scan_source(IngestScanRequest(kind="smb", path=str(source_tree))))
    assert d["total_files"] == 2


def test_scan_http_index(http_source, tmp_path):
    d = run(scan_source(IngestScanRequest(
        kind="http", path=http_source + "/index.json",
        staging_dir=str(tmp_path / "staging"),
    )))
    assert d["total_files"] == 2
    assert d["errors"] == []
    assert all(Path(e["path"]).is_file() for e in d["entries"])  # 已下载到中转目录


@pytest.mark.parametrize("kind,path", [
    ("ftp", "x"),
    ("http", "/local/path/index.json"),
    ("local", "/definitely/not/a/dir"),
])
def test_validate_rejects_bad_source(kind, path):
    with pytest.raises(BadRequest):
        validate_request(IngestScanRequest(kind=kind, path=path))


def test_validate_rejects_bad_source_type(source_tree):
    with pytest.raises(BadRequest):
        validate_request(IngestScanRequest(
            kind="local", path=str(source_tree), source_type="未知"
        ))


def test_endpoint_sources_metadata():
    r = client.get("/api/ingest/sources")
    assert r.status_code == 200
    body = r.json()
    assert [k["value"] for k in body["kinds"]] == ["local", "smb", "http"]
    assert body["readonly"] is True
    assert "旧图" in body["source_types"]


def test_endpoint_scan_local(source_tree):
    r = client.post("/api/ingest/scan", json={"kind": "local", "path": str(source_tree)})
    assert r.status_code == 200
    body = r.json()
    assert body["total_files"] == 2
    assert len(body["entries"]) == 2
    assert "governance" in body and "profiles" in body and "version_candidates" in body


def test_endpoint_bad_request_returns_structured_error():
    r = client.post("/api/ingest/scan", json={"kind": "ftp", "path": "x"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"
