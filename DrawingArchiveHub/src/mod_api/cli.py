"""启动对外 API：python -m mod_api.cli [--port 5000] [--archive-root DIR]

默认拒绝策略；要开放访问需显式 --policy static_token --tokens T1,T2。
"""
from __future__ import annotations

import argparse
import sys

import uvicorn

from .app import create_app
from .auth import build_access_policy
from .ratelimit import ApiRateLimiter


def main() -> int:
    p = argparse.ArgumentParser(prog="mod_api")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--archive-root", default="data/archive")
    p.add_argument("--policy", default="deny_by_default",
                   choices=["deny_by_default", "static_token", "allow_all"])
    p.add_argument("--tokens", default="", help="static_token 策略的令牌，逗号分隔")
    p.add_argument("--resource-prefixes", default="",
                   help="static_token 可访问的资源前缀，逗号分隔；空为全部")
    p.add_argument("--audit-db", default="data/api_access.db", help="访问审计 SQLite 路径")
    p.add_argument("--rate-limit", type=float, default=0.0,
                   help="每主体每秒请求数上限（0=不限速，默认 0）")
    p.add_argument("--rate-capacity", type=int, default=None,
                   help="令牌桶突发容量（默认=rate 向上取整）")
    a = p.parse_args()
    tokens = [t.strip() for t in a.tokens.split(",") if t.strip()]
    prefixes = [x.strip() for x in a.resource_prefixes.split(",") if x.strip()]
    policy = build_access_policy(a.policy, tokens, prefixes or None)
    app = create_app(
        archive_root=a.archive_root, access_policy=policy, audit_db=a.audit_db,
        rate_limiter=ApiRateLimiter(a.rate_limit, a.rate_capacity),
    )
    uvicorn.run(app, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
