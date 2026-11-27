"""Stub 引擎：固定返回标注文本，供链路验证用（OCR 未就绪不阻塞）。"""
from __future__ import annotations

from ..models import Box, OcrOptions, OcrResult
from .base import OcrEngine


class StubEngine(OcrEngine):
    name = "stub"
    # 一段模拟"图纸标题栏"的标注文本，含典型零件号，便于下游解析模块联调
    SAMPLE = "零件号 HT-2380-0451\n大客户A\n版本 v3"

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        boxes = [
            Box(text="零件号 HT-2380-0451", confidence=0.99, x=10, y=10, w=180, h=20),
            Box(text="大客户A", confidence=0.97, x=10, y=35, w=90, h=18),
            Box(text="版本 v3", confidence=0.96, x=10, y=58, w=70, h=18),
        ]
        return OcrResult(
            text=self.SAMPLE,
            boxes=boxes,
            confidence=0.97,
            engine=self.name,
            extension_data={"image_bytes": len(image), "mode": "stub"},
        )

    def health(self) -> dict:
        return {"status": "ok", "engine": self.name, "model_loaded": True, "mode": "fixed-sample"}
