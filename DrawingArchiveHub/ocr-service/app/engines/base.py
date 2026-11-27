"""引擎抽象基类：对齐 Arch.Contracts 的 OcrEngine.recognize 协议。"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import OcrOptions, OcrResult


class OcrEngine(ABC):
    name: str = "base"

    @abstractmethod
    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        """识别单张图片。image 为原始字节，options 含 dpi/preprocess。"""

    @abstractmethod
    def health(self) -> dict:
        """返回引擎自身健康状态，供 /health 聚合。"""

    async def warmup(self) -> None:
        """预热（默认空实现，真引擎可重载）。"""
        return None

    async def close(self) -> None:
        """释放资源（默认空实现）。"""
        return None
