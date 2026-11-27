"""归口规则：顶层目录名映射 + 白黑名单 + 客户类型标记，确定性配置而非智能识别。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from arch_contracts import GovernanceRule

# 默认归口规则：大客户 / 小客户 / 零散 / 未归口
DEFAULT_RULES: list[tuple[str, str]] = [
    ("大客户A", r"(?i)(大客户A|客户A|customerA|clientA)"),
    ("大客户B", r"(?i)(大客户B|客户B|customerB|clientB)"),
    ("零散", r"(?i)(零散|misc|混乱资料)"),
]

# 客户类型取值（V1 归口维度）：大客户 / 小客户 / 零散 / 未知
CUSTOMER_TYPES = ("大客户", "小客户", "零散", "未知")


@dataclass
class GovernanceConfig:
    """确定性归口配置：顶层目录映射、白黑名单、客户类型映射。"""

    rules: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_RULES))
    whitelist: list[str] = field(default_factory=list)   # 命中才纳入（空=不限制）
    blacklist: list[str] = field(default_factory=list)   # 命中直接排除
    customer_map: dict[str, str] = field(default_factory=lambda: {
        "大客户A": "大客户", "大客户B": "小客户", "零散": "零散", "未归口": "未知",
    })

    def category_of(self, path: str) -> str:
        for category, pattern in self.rules:
            if re.search(pattern, path):
                return category
        return "未归口"

    def is_excluded(self, path: str) -> bool:
        return any(re.search(p, path) for p in self.blacklist)

    def is_allowed(self, path: str) -> bool:
        return not self.whitelist or any(re.search(p, path) for p in self.whitelist)

    def customer_type_of(self, category: str) -> str:
        mapping = self.customer_map or {
            "大客户A": "大客户", "大客户B": "小客户", "零散": "零散", "未归口": "未知",
        }
        return mapping.get(category, "未知")


@dataclass
class GovernanceRules(GovernanceRule):
    """一组有序归口规则，命中第一条即返回；可叠加白黑名单。"""

    rules: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_RULES))
    config: GovernanceConfig | None = None

    def apply(self, path: str) -> str:
        cfg = self.config
        if cfg is not None:
            return cfg.category_of(path)
        for category, pattern in self.rules:
            if re.search(pattern, path):
                return category
        return "未归口"


class RegexGovernanceRule(GovernanceRule):
    """单条正则归口规则（实现契约协议）。"""

    def __init__(self, category: str, pattern: str):
        self.category = category
        self.pattern = re.compile(pattern)

    def apply(self, path: str) -> str:
        return self.category if self.pattern.search(path) else "未归口"


def build_governance_rule(
    name: str = "default",
    rules: list[tuple[str, str]] | None = None,
    whitelist: list[str] | None = None,
    blacklist: list[str] | None = None,
    customer_map: dict[str, str] | None = None,
) -> GovernanceRule:
    """工厂：default 返回规则集（其 apply 符合协议）；其余预留。"""
    if name == "default":
        cfg = GovernanceConfig(
            rules=list(rules) if rules else list(DEFAULT_RULES),
            whitelist=list(whitelist or []),
            blacklist=list(blacklist or []),
            customer_map=dict(customer_map) if customer_map is not None else None,
        )
        return GovernanceRules(rules=cfg.rules, config=cfg)
    if name == "regex":
        if not rules:
            raise ValueError("regex 归口需提供 rules=[(类别, 正则), ...]")
        category, pattern = rules[0]
        return RegexGovernanceRule(category, pattern)
    raise ValueError(f"未知归口规则 {name!r}")
