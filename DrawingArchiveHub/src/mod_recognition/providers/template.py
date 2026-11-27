"""多模板匹配 Provider（S6 模板匹配）：按客户类型 / 来源模式选择定位+解析模板。

契约冻结：TemplateProvider.get(key: str) -> dict（唯一方法，签名不可改）。
本模块提供真实现 TemplateProviderReal：注册多个模板，按「精确客户类型 →
来源正则 → 默认模板」优先级匹配，返回可直接供 LocatorReal / ParserReal 消费
的配置字典。全套配置写在 extension_data，不新增任何 DTO 字段。

决策 1B：大客户从严阈值（高裁剪起点、高置信度门槛），零散放宽提自动率。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from arch_contracts import TemplateProvider

# 内置模板集：按客户类型分档（多模板匹配的最小可用库）
DEFAULT_TEMPLATES: dict[str, dict] = {
    "大客户": {
        "template_id": "TPL-BIG",
        "strategy": "高质量 · 从严阈值",
        "locate": {"crop_top_ratio": 0.60, "focus": "title_block"},
        "parser": {"min_confidence": 0.60, "allow_bare": True, "keywords": ("零件号", "图号", "DWG")},
    },
    "小客户": {
        "template_id": "TPL-SMALL",
        "strategy": "平衡 · 标准阈值",
        "locate": {"crop_top_ratio": 0.65, "focus": "title_block"},
        "parser": {"min_confidence": 0.50, "allow_bare": True},
    },
    "零散": {
        "template_id": "TPL-MISC",
        "strategy": "高自动 · 宽阈值",
        "locate": {"crop_top_ratio": 0.70, "focus": "title_block"},
        "parser": {"min_confidence": 0.40, "allow_bare": True},
    },
    "未知": {
        "template_id": "TPL-DEFAULT",
        "strategy": "低峰异步 · 限速",
        "locate": {"crop_top_ratio": 0.65, "focus": "title_block"},
        "parser": {"min_confidence": 0.50, "allow_bare": True},
    },
}


@dataclass
class TemplateProviderReal(TemplateProvider):
    """多模板注册表 + 优先级匹配；get(key) 返回合并后的模板字典。"""

    templates: dict[str, dict] = field(default_factory=lambda: {
        k: dict(v) for k, v in DEFAULT_TEMPLATES.items()
    })
    source_patterns: list[tuple[str, str]] = field(default_factory=list)
    default_key: str = "未知"

    def register(self, key: str, template: dict) -> None:
        """注册/覆盖一个模板（模块内部增强方法，不影响契约 get 签名）。"""
        self.templates[key] = dict(template)

    def register_source(self, pattern: str, template_key: str) -> None:
        """给来源路径正则绑定模板键；匹配顺序为注册顺序。"""
        re.compile(pattern)  # 提前校验，非法正则立即暴露
        self.source_patterns.append((pattern, template_key))

    def get(self, key: str) -> dict:
        """按 key 匹配模板：精确键 → 来源正则 → 默认模板。

        返回值带 `_template_key` / `_matched_by` 便于审计追溯；深拷贝副本，
        调用方修改不会污染注册表。
        """
        matched_key: str | None = None
        matched_by = "default"

        if key and key in self.templates:
            matched_key = key
            matched_by = "exact"
        elif key:
            for pattern, tpl_key in self.source_patterns:
                if re.search(pattern, key) and tpl_key in self.templates:
                    matched_key = tpl_key
                    matched_by = "source_pattern"
                    break

        if matched_key is None:
            matched_key = self.default_key if self.default_key in self.templates else "未知"
        base = self.templates.get(matched_key) or DEFAULT_TEMPLATES["未知"]
        # 浅拷贝两层，避免调用方改动嵌套 locate/parser 污染注册表
        out = dict(base)
        for section in ("locate", "parser"):
            if isinstance(base.get(section), dict):
                out[section] = dict(base[section])
        out["_template_key"] = matched_key
        out["_matched_by"] = matched_by
        return out


class TemplateProviderStub(TemplateProvider):
    """桩：只返回默认模板，隔离外部配置。"""

    def get(self, key: str) -> dict:
        out = dict(DEFAULT_TEMPLATES["未知"])
        out["_template_key"] = "未知"
        out["_matched_by"] = "stub"
        return out


def resolve_template_key(page) -> str:
    """从 PageContext 推导模板键：优先 extension_data.customer_type，其次来源路径。"""
    ext = getattr(page, "extension_data", None) or {}
    customer_type = ext.get("customer_type")
    if customer_type:
        return str(customer_type)
    return getattr(page, "source_ref", "") or ""


def build_template_provider(name: str = "real", templates: dict[str, dict] | None = None) -> TemplateProvider:
    """工厂：real 用可配置注册表；stub 固定默认模板。"""
    if name == "real":
        return TemplateProviderReal(templates=templates) if templates else TemplateProviderReal()
    if name == "stub":
        return TemplateProviderStub()
    raise ValueError(f"未知模板 Provider {name!r}")
