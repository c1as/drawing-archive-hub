"""Mod.Api（S13）：对外只读 Web API / 权限 / 自检页 / CLI 宿主。"""
from __future__ import annotations

from .auth import StaticTokenPolicy, AllowAllPolicy, DenyByDefaultPolicy, build_access_policy
from .app import create_app
from .ratelimit import ApiRateLimiter, build_rate_limiter

__version__ = "1.0.0"
__all__ = [
    "__version__", "create_app", "StaticTokenPolicy", "AllowAllPolicy",
    "DenyByDefaultPolicy", "build_access_policy", "ApiRateLimiter", "build_rate_limiter",
]
