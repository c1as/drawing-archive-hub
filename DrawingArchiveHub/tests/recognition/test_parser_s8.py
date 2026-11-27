"""S8 专项：可配置关键词/正则、独立置信度、阈值与多候选转人工标记。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import OcrResult  # noqa: E402
from mod_recognition.providers.parser import (  # noqa: E402
    ParserConfig, ParserReal, build_parser, evaluate_text,
)


def run(coro):
    return asyncio.run(coro)


def test_configurable_label_keywords_and_patterns():
    cfg = ParserConfig(min_length=5, patterns=[r"DRAWING[\s:]+([A-Z0-9-]{5,})"])
    ev = evaluate_text("DRAWING: AB1234 rev2", 0.9, cfg)
    assert ev is not None and ev.value == "AB1234"
    assert ev.source == "custom" or ev.source == "label"


def test_confidence_independent_from_ocr_global():
    low = run(ParserReal().parse(OcrResult(text="零件号: HT-2380-0451", confidence=0.2)))
    high = run(ParserReal().parse(OcrResult(text="零件号: HT-2380-0451", confidence=1.0)))
    assert low.part_number.confidence < high.part_number.confidence
    # 标签命中基线一致，差异仅来自 OCR 折中系数，不再等于 OCR 全局值
    assert abs(high.part_number.confidence - 0.95) < 1e-6
    assert low.part_number.confidence != 0.2


def test_min_confidence_threshold_marks_review():
    cfg = ParserConfig(min_confidence=0.8)
    # 唯一裸候选基线 0.65 × 折中，低于阈值
    drawing = run(ParserReal(cfg).parse(OcrResult(text="HT2380 0451 参考", confidence=0.5)))
    assert drawing is not None
    assert drawing.extension_data["needs_review"] is True
    assert any(r.startswith("low_confidence") for r in drawing.extension_data["review_reasons"])


def test_multi_candidates_mark_review():
    text = "参考 TD90001R111 与 TD90002R222 图纸"
    drawing = run(ParserReal().parse(OcrResult(text=text, confidence=0.9)))
    assert drawing is not None
    assert drawing.extension_data["needs_review"] is True
    assert "multi_candidate" in drawing.extension_data["review_reasons"]
    assert len(drawing.extension_data["candidates"]) >= 2


def test_label_hit_wins_over_bare_candidates():
    text = "参考 TD90001R111\n零件号: HT-2380-0451"
    drawing = run(ParserReal().parse(OcrResult(text=text, confidence=0.9)))
    assert drawing.part_number.value == "HT-2380-0451"
    assert drawing.extension_data["parser_source"] == "label"
    assert drawing.extension_data["needs_review"] is False


def test_allow_bare_false_rejects_unlabeled():
    cfg = ParserConfig(allow_bare=False)
    ev = evaluate_text("HT-2380-0451 独立成行无标签", 0.9, cfg)
    assert ev is None
    assert evaluate_text("图号 HT-2380-0451", 0.9, cfg).value == "HT-2380-0451"


def test_build_parser_config_passthrough():
    parser = build_parser("real", ParserConfig(min_confidence=0.9))
    assert isinstance(parser, ParserReal) and parser.config.min_confidence == 0.9
    assert build_parser("stub").__class__.__name__ == "ParserStub"
