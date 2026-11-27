"""对外 API 权限模型：静态 token / 全放行（验证用），可换。实现 ExternalApiAccessPolicy。"""
from __future__ import annotations

from arch_contracts import ExternalApiAccessPolicy


class AllowAllPolicy(ExternalApiAccessPolicy):
    def allow(self, principal: str, resource: str) -> bool:
        return True


class DenyByDefaultPolicy(ExternalApiAccessPolicy):
    """默认拒绝：未显式授权的主体一律拒绝（S13 安全边界）。"""

    def allow(self, principal: str, resource: str) -> bool:
        return False


class StaticTokenPolicy(ExternalApiAccessPolicy):
    """principal 为客户端提供的 token，与配置白名单比对。

    资源范围可进一步限制：resource_prefixes 为空表示允许全部资源，
    否则 principal 只能访问前缀匹配的资源（最小权限）。
    """

    def __init__(self, tokens: set[str], resource_prefixes: list[str] | None = None):
        self.tokens = tokens
        self.resource_prefixes = resource_prefixes or []

    def allow(self, principal: str, resource: str) -> bool:
        if principal not in self.tokens:
            return False
        if not self.resource_prefixes:
            return True
        return any(resource.startswith(p) for p in self.resource_prefixes)


def build_access_policy(name: str = "deny_by_default", tokens: list[str] | None = None,
                        resource_prefixes: list[str] | None = None) -> ExternalApiAccessPolicy:
    """默认拒绝策略；allow_all 仅供本地联调显式启用。"""
    if name == "static_token":
        if not tokens:
            raise ValueError("static_token 策略需提供 tokens")
        return StaticTokenPolicy(set(tokens), resource_prefixes)
    if name == "allow_all":
        return AllowAllPolicy()
    if name == "deny_by_default":
        return DenyByDefaultPolicy()
    raise ValueError(f"未知权限策略 {name!r}")
