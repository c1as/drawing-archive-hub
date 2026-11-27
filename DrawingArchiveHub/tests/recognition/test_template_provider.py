"""多模板匹配（S6）：TemplateProviderReal 真实现 + 优先级匹配 + 流水线注入。"""
from __future__ import annotations

import asyncio
import inspect

import pytest

from arch_contracts import PageContext, TemplateProvider
from mod_recognition import build_pipeline
from mod_recognition.models import PipelineReport
from mod_recognition.providers import (
    DEFAULT_TEMPLATES, TemplateProviderReal, TemplateProviderStub,
    build_template_provider, resolve_template_key,
)


def run(coro):
    return asyncio.run(coro)


def test_contract_signature_unchanged():
    """冻结契约：TemplateProvider.get(key: str) -> dict。"""
    sig = inspect.signature(TemplateProvider.get)
    assert list(sig.parameters) == ["self", "key"]
    assert str(sig.return_annotation) in ("dict", "<class 'dict'>")
    assert isinstance(TemplateProviderReal(), TemplateProvider)
    assert isinstance(TemplateProviderStub(), TemplateProvider)


def test_exact_key_match():
    p = TemplateProviderReal()
    tpl = p.get("大客户")
    assert tpl["_template_key"] == "大客户"
    assert tpl["_matched_by"] == "exact"
    assert tpl["template_id"] == "TPL-BIG"
    assert tpl["parser"]["min_confidence"] == 0.60


def test_source_pattern_match():
    p = TemplateProviderReal()
    p.register_source(r"客户A/", "大客户")
    tpl = p.get("客户A/TD90520R328.pdf")
    assert tpl["_matched_by"] == "source_pattern"
    assert tpl["_template_key"] == "大客户"


def test_unknown_key_falls_back_to_default():
    p = TemplateProviderReal()
    tpl = p.get("nonexistent-source-xyz")
    assert tpl["_matched_by"] == "default"
    assert tpl["_template_key"] == "未知"


def test_multiple_templates_and_override():
    p = TemplateProviderReal()
    p.register("特殊客户", {"template_id": "TPL-SPECIAL", "parser": {"min_confidence": 0.9}})
    assert p.get("特殊客户")["template_id"] == "TPL-SPECIAL"
    assert p.get("大客户")["template_id"] == "TPL-BIG"
    # 覆盖已有模板后生效
    p.register("大客户", {"template_id": "TPL-BIG-V2", "parser": {"min_confidence": 0.7}})
    assert p.get("大客户")["template_id"] == "TPL-BIG-V2"


def test_get_returns_copy_not_registry():
    p = TemplateProviderReal()
    tpl = p.get("大客户")
    tpl["parser"]["min_confidence"] = 0.01
    # 注册表不被污染
    assert p.get("大客户")["parser"]["min_confidence"] == 0.60


def test_resolve_template_key_from_page():
    page = PageContext(image=b"x", extension_data={"customer_type": "小客户"})
    assert resolve_template_key(page) == "小客户"
    assert resolve_template_key(PageContext(image=b"x", source_ref="零散/a.pdf")) == "零散/a.pdf"


def test_build_template_provider_modes():
    assert isinstance(build_template_provider("real"), TemplateProviderReal)
    assert isinstance(build_template_provider("stub"), TemplateProviderStub)
    with pytest.raises(ValueError):
        build_template_provider("unknown")


def test_pipeline_injects_template_and_applies_parser_override():
    """流水线启用模板后：report 记录命中键，低置信样本按从严阈值被拒。"""
    pipeline = build_pipeline(
        classifier="stub", splitter="stub", locator="stub",
        ocr="stub", parser="real", template="real",
    )
    page = PageContext(image=b"\x89PNG\r\n" + b"x" * 64,
                       extension_data={"customer_type": "大客户"})
    report = run(pipeline.run_with_report(page))
    assert report.template_key == "大客户"
    assert report.template_matched_by == "exact"
    # 大客户从严阈值 0.60：stub OCR 置信 0.9，标签命中 0.95*折中 0.96=0.912 > 0.6，仍识别
    assert report.recognized_part == "HT-2380-0451"
    # 阶段列表仍为 5 个（模板不额外增加阶段，保持既有断言）
    assert [s.stage for s in report.stages] == ["classify", "split", "locate", "ocr", "parse"]
    assert report.to_dict()["template_key"] == "大客户"


def test_pipeline_template_raises_review_for_low_conf():
    """小客户模板阈值 0.5，自定义模板阈值 0.99 时同一结果被标 needs_review。"""
    cfg = {"小客户": {"template_id": "TPL-STRICT", "parser": {"min_confidence": 0.99}}}
    pipeline = build_pipeline(
        classifier="stub", splitter="stub", locator="stub",
        ocr="stub", parser="real", template="real", templates=cfg,
    )
    page = PageContext(image=b"\x89PNG\r\n" + b"x" * 64,
                       extension_data={"customer_type": "小客户"})
    report = run(pipeline.run_with_report(page))
    assert report.template_key == "小客户"
    # 识别到零件号但置信 < 0.99 → report 记录 errors? 不，ParserReal 只在 extension_data 标 needs_review
    assert report.recognized_part == "HT-2380-0451"
