"""DTO：与 Python Arch.Contracts 的 OcrOptions / OcrResult / Box 对齐，含扩展位。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Box(BaseModel):
    text: str
    confidence: float = Field(ge=0.0, le=1.0)
    x: float
    y: float
    w: float
    h: float
    page: int = Field(default=1, ge=1, description="页码，从 1 开始；图片输入恒为 1")


class OcrOptions(BaseModel):
    dpi: int = Field(default=200, ge=72, le=600)
    preprocess: bool = True


class OcrResult(BaseModel):
    text: str
    boxes: list[Box] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    engine: str = ""
    pages: int = Field(default=1, ge=1, description="识别页数；图片为 1，PDF 为实际页数")
    extension_data: dict[str, Any] | None = None  # 对齐 Arch.Contracts 的 DTO 扩展位 ExtensionData
