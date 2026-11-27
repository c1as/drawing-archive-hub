"""Noop 引擎：空实现，用于隔离 OCR 依赖、验证上游不崩。"""
from __future__ import annotations

from ..models import OcrOptions, OcrResult
from .base import OcrEngine


class NoopEngine(OcrEngine):
    name = "noop"

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        return OcrResult(text="", boxes=[], confidence=0.0, engine=self.name,
                         extension_data={"mode": "noop"})

    def health(self) -> dict:
        return {"status": "ok", "engine": self.name, "model_loaded": True, "mode": "noop"}
