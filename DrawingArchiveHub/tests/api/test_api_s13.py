"""S13：默认拒绝 + 真实 PDF 字节 + 访问审计 + 资源范围限制。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_SRC = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(_SRC))

from mod_api.access_audit import AccessAuditStore  # noqa: E402
from mod_api.app import create_app  # noqa: E402
from mod_api.auth import StaticTokenPolicy, build_access_policy  # noqa: E402


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    (root / "HT-2380").mkdir(parents=True)
    (root / "HT-2380" / "HT-2380-0451_p001.pdf").write_bytes(b"%PDF-real-bytes")
    (root / "secret.txt").write_text("should not appear")
    return str(root)


def make_client(archive, tmp_path, policy=None):
    return TestClient(create_app(
        archive_root=archive,
        access_policy=policy,  # 默认拒绝
        ocr_health_url="http://127.0.0.1:1/health",
        audit_db=str(tmp_path / "access.db"),
    ))


def test_default_deny_all_endpoints(archive, tmp_path):
    c = make_client(archive, tmp_path)
    assert c.get("/drawings").status_code == 403
    assert c.get("/drawings/HT-2380/HT-2380-0451_p001.pdf").status_code == 403
    assert c.get("/healthz").status_code == 403


def test_denied_requests_are_audited(archive, tmp_path):
    c = make_client(archive, tmp_path)
    c.get("/drawings")
    c.get("/drawings/HT-2380/HT-2380-0451_p001.pdf")
    store = AccessAuditStore(str(tmp_path / "access.db"))
    rows = store.query(allowed=False)
    assert len(rows) == 2
    assert {r["resource"] for r in rows} == {
        "drawings", "drawings/HT-2380/HT-2380-0451_p001.pdf",
    }
    assert store.stats() == {"total": 2, "denied": 2, "allowed": 0}


def test_token_policy_returns_pdf_bytes_and_audits(archive, tmp_path):
    policy = StaticTokenPolicy({"good"}, resource_prefixes=["drawings"])
    c = make_client(archive, tmp_path, policy)
    r = c.get("/drawings/HT-2380/HT-2380-0451_p001.pdf",
              headers={"X-Principal": "good"})
    assert r.status_code == 200
    assert r.content == b"%PDF-real-bytes"
    assert r.headers["content-type"].startswith("application/pdf")
    assert "inline" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert archive not in str(r.headers)  # 无物理路径泄露
    store = AccessAuditStore(str(tmp_path / "access.db"))
    assert store.stats()["allowed"] == 1
    assert store.query(principal="good")[0]["action"] == "download"


def test_resource_scope_restricted(archive, tmp_path):
    policy = StaticTokenPolicy({"good"}, resource_prefixes=["drawings"])
    c = make_client(archive, tmp_path, policy)
    assert c.get("/healthz", headers={"X-Principal": "good"}).status_code == 403
    assert c.get("/drawings", headers={"X-Principal": "good"}).status_code == 200


def test_no_path_leak_or_traversal(archive, tmp_path):
    policy = StaticTokenPolicy({"good"})
    c = make_client(archive, tmp_path, policy)
    assert c.get("/drawings/../../etc/passwd",
                 headers={"X-Principal": "good"}).status_code in (400, 404)
    r = c.get("/drawings", headers={"X-Principal": "good"})
    assert "secret.txt" not in str(r.json())
    assert archive not in str(r.json())


def test_readonly_no_write_routes(archive, tmp_path):
    policy = StaticTokenPolicy({"good"})
    c = make_client(archive, tmp_path, policy)
    for method, path in (("post", "/drawings"), ("delete", "/drawings/x"),
                         ("put", "/drawings/x")):
        assert getattr(c, method)(path, headers={"X-Principal": "good"}).status_code == 405


def test_build_policy_variants():
    assert build_access_policy("deny_by_default").allow("anyone", "drawings") is False
    p = build_access_policy("static_token", ["t1"], ["drawings"])
    assert p.allow("t1", "drawings/abc") is True
    assert p.allow("t1", "healthz") is False
