"""5 个内部 Provider 的三态实现 + 工厂。"""
from __future__ import annotations

from .classifier import PageClassifierStub, PageClassifierReal, PageClassifierNoop, build_classifier
from .splitter import SplitterStub, SplitterReal, SplitterNoop, build_splitter
from .locator import LocatorStub, LocatorReal, LocatorNoop, build_locator
from .ocr import OcrClientHttp, OcrEngineStub, OcrEngineNoop, build_ocr
from .parser import ParserStub, ParserReal, ParserNoop, build_parser
from .template import (
    TemplateProviderReal, TemplateProviderStub, build_template_provider,
    resolve_template_key, DEFAULT_TEMPLATES,
)

__all__ = [
    "PageClassifierStub", "PageClassifierReal", "PageClassifierNoop", "build_classifier",
    "SplitterStub", "SplitterReal", "SplitterNoop", "build_splitter",
    "LocatorStub", "LocatorReal", "LocatorNoop", "build_locator",
    "OcrClientHttp", "OcrEngineStub", "OcrEngineNoop", "build_ocr",
    "ParserStub", "ParserReal", "ParserNoop", "build_parser",
    "TemplateProviderReal", "TemplateProviderStub", "build_template_provider",
    "resolve_template_key", "DEFAULT_TEMPLATES",
]
