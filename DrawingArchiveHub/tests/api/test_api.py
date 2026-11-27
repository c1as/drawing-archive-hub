"""Mod.Api 测试：真实 HTTP 请求(TestClient)验证只读、权限、无路径泄露。"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import ExternalApiAccessPolicy  # noqa: E402
from mod_api.app import create_app  # noqa: E402
from mod_api.auth import (  # noqa: E402
    AllowAllPolicy, DenyByDefaultPolicy, StaticTokenPolicy, build_access_policy,
)


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    (root / "HT-2380").mkdir(parents=True)
    (root / "HT-2380" / "HT-2380-0451_p001.pdf").write_bytes(b"%PDF-fake")
    (root / "HT-2380" / "notes.txt").write_text("should not appear")
    return str(root)


def client(root, policy=None):
    # ocr_health_url 指向不可达地址，验证容错不 500
    # S13 起默认拒绝，旧测试显式用 allow_all 保持原有断言语义
    return TestClient(create_app(
        archive_root=root,
        access_policy=policy or AllowAllPolicy(),
        ocr_health_url="http://127.0.0.1:1/health",
    ))


def test_healthz(archive):
    r = client(archive).get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["components"]["storage"] == "ok"
    assert body["components"]["ocr"] == "unavailable"  # 不可达不拖垮


def test_list_only_pdf_and_relative_ref(archive):
    r = client(archive).get("/drawings")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["ref"] == "HT-2380/HT-2380-0451_p001.pdf"
    assert data[0]["part_number"] == "HT-2380-0451"
    # 无物理路径泄露
    assert archive not in str(data)


def test_get_drawing_valid(archive):
    r = client(archive).get("/drawings/HT-2380/HT-2380-0451_p001.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content == b"%PDF-fake"  # S13：返回真实 PDF 字节，不是元数据 JSON


def test_get_drawing_rejects_traversal(archive):
    r = client(archive).get("/drawings/../../etc/passwd")
    assert r.status_code in (400, 404)


def test_non_pdf_not_found(archive):
    r = client(archive).get("/drawings/HT-2380/notes.txt")
    assert r.status_code == 404


def test_readonly_no_write_endpoints(archive):
    c = client(archive)
    assert c.post("/drawings", json={}).status_code == 405
    assert c.delete("/drawings/x").status_code == 405


def test_access_policy_denies(archive):
    policy = StaticTokenPolicy({"good-token"})
    c = client(archive, policy)
    assert c.get("/drawings").status_code == 403  # 无 token
    assert c.get("/drawings", headers={"X-Principal": "bad"}).status_code == 403
    assert c.get("/drawings", headers={"X-Principal": "good-token"}).status_code == 200


def test_policy_defaults_and_protocol():
    assert isinstance(AllowAllPolicy(), ExternalApiAccessPolicy)
    assert isinstance(DenyByDefaultPolicy(), ExternalApiAccessPolicy)
    assert isinstance(build_access_policy(), DenyByDefaultPolicy)  # S13 默认拒绝
    assert isinstance(build_access_policy("allow_all"), ExternalApiAccessPolicy)
    with pytest.raises(ValueError):
        build_access_policy("static_token")  # 缺 tokens
    with pytest.raises(ValueError):
        build_access_policy("unknown_policy")
