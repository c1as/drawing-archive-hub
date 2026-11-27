"""对外 API 限流：按主体令牌桶 + 429 + Retry-After + 访问审计。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_SRC = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(_SRC))

from mod_api.access_audit import AccessAuditStore  # noqa: E402
from mod_api.app import create_app  # noqa: E402
from mod_api.auth import AllowAllPolicy  # noqa: E402
from mod_api.ratelimit import ApiRateLimiter, build_rate_limiter  # noqa: E402


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    root.mkdir(parents=True)
    (root / "HT-2380-0451_p001.pdf").write_bytes(b"%PDF-bytes")
    return str(root)


def test_limiter_disabled_by_default():
    limiter = ApiRateLimiter(0)
    assert limiter.enabled is False
    assert limiter.check("p1").allowed is True
    assert limiter.check("p1").allowed is True


def test_limiter_bucket_refill(monkeypatch):
    clock = {"t": 100.0}
    limiter = ApiRateLimiter(rate=2, capacity=1, time_fn=lambda: clock["t"])
    assert limiter.check("p1").allowed is True
    assert limiter.check("p1").allowed is False
    clock["t"] += 0.6  # 补充 1.2 令牌
    d = limiter.check("p1")
    assert d.allowed is True
    assert d.remaining == 0


def test_limiter_per_principal():
    limiter = ApiRateLimiter(rate=1, capacity=1)
    assert limiter.check("alice").allowed is True
    assert limiter.check("alice").allowed is False
    assert limiter.check("bob").allowed is True  # 独立桶


def test_limiter_reset():
    limiter = ApiRateLimiter(rate=1, capacity=1)
    limiter.check("p1")
    assert limiter.check("p1").allowed is False
    limiter.reset()
    assert limiter.check("p1").allowed is True


def test_app_rate_limit_returns_429(archive, tmp_path):
    limiter = ApiRateLimiter(rate=1, capacity=1)
    client = TestClient(create_app(
        archive_root=archive,
        access_policy=AllowAllPolicy(),
        ocr_health_url="http://127.0.0.1:1/health",
        audit_db=str(tmp_path / "access.db"),
        rate_limiter=limiter,
    ))
    h = {"X-Principal": "alice"}
    r1 = client.get("/drawings", headers=h)
    assert r1.status_code == 200
    assert "X-RateLimit-Remaining" in r1.headers
    r2 = client.get("/drawings", headers=h)
    assert r2.status_code == 429
    assert "Retry-After" in r2.headers
    assert r2.json()["detail"] == "rate limit exceeded"


def test_app_rate_limit_audited(archive, tmp_path):
    limiter = build_rate_limiter(rate=1, capacity=1)
    client = TestClient(create_app(
        archive_root=archive,
        access_policy=AllowAllPolicy(),
        ocr_health_url="http://127.0.0.1:1/health",
        audit_db=str(tmp_path / "access.db"),
        rate_limiter=limiter,
    ))
    h = {"X-Principal": "bob"}
    client.get("/drawings", headers=h)
    client.get("/drawings", headers=h)  # 429
    store = AccessAuditStore(str(tmp_path / "access.db"))
    limited = store.query(allowed=False)
    assert len(limited) == 1
    assert limited[0]["action"] == "rate_limited"
    assert limited[0]["status"] == 429


def test_app_no_rate_limiter_unchanged(archive, tmp_path):
    """既有 S13 行为：不传 limiter 时不限速、无速率头。"""
    client = TestClient(create_app(
        archive_root=archive,
        access_policy=AllowAllPolicy(),
        ocr_health_url="http://127.0.0.1:1/health",
    ))
    for _ in range(5):
        r = client.get("/drawings", headers={"X-Principal": "x"})
        assert r.status_code == 200
        assert "X-RateLimit-Remaining" not in r.headers
