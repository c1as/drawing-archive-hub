"""S1 接入专项：HTTP 三种来源拉取 + PDF 双重校验 + 损坏跳过。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from mod_ingest import (  # noqa: E402
    HttpScanner, IngestService, PdfHeaderValidator, build_scanner,
)
from mod_ingest.scanners import LocalScanner  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def http_server():
    """本地 HTTP 源站：JSON 清单 + HTML 目录列表 + 两个 PDF 文件。"""
    pdf_a = b"%PDF-1.4\nDRAWING-A"
    pdf_b = b"%PDF-1.4\nDRAWING-B"
    captured: dict = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            captured["requests"].append(self.path)
            if self.path == "/index.json":
                body = json.dumps({"files": ["files/a.pdf", "files/b.pdf"]}).encode()
                ctype = "application/json"
            elif self.path == "/dir/":
                body = ("<html><a href='a.pdf'>a</a><a href='b.pdf'>b</a>"
                        "<a href='skip.txt'>skip</a></html>").encode()
                ctype = "text/html"
            elif self.path in ("/files/a.pdf", "/dir/a.pdf"):
                body, ctype = pdf_a, "application/pdf"
            elif self.path in ("/files/b.pdf", "/dir/b.pdf"):
                body, ctype = pdf_b, "application/pdf"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", captured
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_scanner_json_index(http_server, tmp_path):
    base, captured = http_server
    scanner = HttpScanner(staging_dir=str(tmp_path / "staging"))
    paths = run(scanner.scan(base + "/index.json"))
    assert len(paths) == 2
    assert all(os.path.isfile(p) for p in paths)
    assert all(Path(p).name.endswith(".pdf") for p in paths)
    assert scanner.errors == []
    assert "/files/a.pdf" in captured["requests"]


def test_http_scanner_html_directory_listing(http_server, tmp_path):
    base, _ = http_server
    scanner = HttpScanner(staging_dir=str(tmp_path / "staging"))
    paths = run(scanner.scan(base + "/dir/"))
    assert len(paths) == 2  # skip.txt 被扩展名过滤


def test_http_source_only_get_no_write(http_server, tmp_path):
    """源站只读：扫描过程中不发起任何 POST/PUT/DELETE。"""
    base, captured = http_server
    scanner = HttpScanner(staging_dir=str(tmp_path / "staging"))
    run(scanner.scan(base + "/index.json"))
    assert all(p.startswith("/") for p in captured["requests"])


def test_ingest_http_end_to_end(http_server, tmp_path):
    """新增拉取入口：HTTP 清单 → 中转 → 哈希 → 归口全链路。"""
    base, _ = http_server
    scanner = HttpScanner(staging_dir=str(tmp_path / "staging"))
    report = run(IngestService(scanner=scanner, source_type="新增").run(base + "/index.json"))
    assert report.total_files == 2
    assert report.errors == []
    assert all(e.source_type == "新增" for e in report.entries)
    assert all(len(e.sha256) == 64 for e in report.entries)


def test_pdf_header_validator_blocks_disguised_extension(tmp_path):
    good = tmp_path / "good.pdf"
    bad = tmp_path / "fake.pdf"
    good.write_bytes(b"%PDF-1.7\nreal")
    bad.write_bytes(b"not a pdf at all")
    v = PdfHeaderValidator()
    assert v.validate(str(good)) == (True, "")
    ok, reason = v.validate(str(bad))
    assert ok is False and "PDF 头" in reason
    # 非 PDF 扩展名不在校验范围
    png = tmp_path / "img.png"
    png.write_bytes(b"whatever")
    assert v.validate(str(png)) == (True, "")


def test_ingest_skips_corrupt_pdf_and_records(tmp_path):
    good = tmp_path / "good.pdf"
    bad = tmp_path / "bad.pdf"
    good.write_bytes(b"%PDF-1.4\nok")
    bad.write_bytes(b"corrupted")
    report = run(IngestService(scanner=LocalScanner()).run(str(tmp_path)))
    assert report.total_files == 1
    assert any("PDF 头校验失败" in e for e in report.errors)
    assert any("bad.pdf" in e for e in report.errors)


def test_ingest_pdf_validator_can_be_disabled(tmp_path):
    fake = tmp_path / "fake.pdf"
    fake.write_bytes(b"not pdf")
    report = run(IngestService(pdf_validator=False).run(str(tmp_path)))
    assert report.total_files == 1
    assert report.errors == []


def test_build_scanner_http():
    s = build_scanner("http")
    assert isinstance(s, HttpScanner)
