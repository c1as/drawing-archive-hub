"""OCR 引擎层：面向接口，三态实现，配置切换，不动调用方。"""
from __future__ import annotations

from .base import OcrEngine
from .noop import NoopEngine
from .paddle import PaddleEngine
from .stub import StubEngine

__all__ = ["OcrEngine", "StubEngine", "NoopEngine", "PaddleEngine", "build_engine"]


def build_engine(name: str) -> OcrEngine:
    """工厂：按配置构建引擎实例。未知类型在 config 层已 fail-fast。"""
    return {"stub": StubEngine, "noop": NoopEngine, "paddle": PaddleEngine}[name]()
