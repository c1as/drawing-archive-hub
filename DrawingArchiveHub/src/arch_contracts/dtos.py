"""跨模块 DTO：Pydantic v2 模型，稳定字段 + extension_data 扩展位。

对齐 ocr-service/app/models.py 中的 Box/OcrOptions/OcrResult（字段名、类型一致），
OCR 服务可后续改为直接 import 本包以彻底消除重复定义。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BaseDTO(BaseModel):
    """所有 DTO 基类：允许扩展位、禁止可变默认值被共享。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    extension_data: dict[str, Any] | None = None


# ---- OCR 相关（与 ocr-service 对齐，扩展位改为继承 BaseDTO）----
class Box(BaseDTO):
    text: str
    confidence: float = Field(ge=0.0, le=1.0)
    x: float
    y: float
    w: float
    h: float


class OcrOptions(BaseDTO):
    dpi: int = Field(default=200, ge=72, le=600)
    preprocess: bool = True


class OcrResult(BaseDTO):
    text: str
    boxes: list[Box] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    engine: str = ""
    extension_data: dict[str, Any] | None = None


# ---- 识别链路 ----
class PageContext(BaseDTO):
    """一页待识别图纸的上下文。image 为原始字节；source_ref 指向来源位置。"""

    image: bytes
    source_ref: str = ""
    page_index: int = Field(default=0, ge=0)
    dpi_hint: int | None = Field(default=None, ge=72, le=600)


class PartNumber(BaseDTO):
    value: str
    confidence: float = Field(ge=0.0, le=1.0)
    box: Box | None = None
    raw_text: str = ""


class RecognizedDrawing(BaseDTO):
    """Mod.Recognition 对外输出，Mod.Archive 归档输入。"""

    part_number: PartNumber
    page: PageContext
    full_text: str = ""
    engine: str = ""
    created_at: datetime | None = None


# ---- 归档 / 版本 ----
class DrawingCandidate(BaseDTO):
    """版本候选：同名/同零件号不同内容的图纸。"""

    source_ref: str
    sha256: str
    size: int
    captured_at: datetime | None = None
    part_number: str = ""


class VersionDecisionKind(str, Enum):
    ARCHIVE = "archive"        # 归档为新版本
    DUPLICATE = "duplicate"    # 重复，跳过
    REVIEW = "review"          # 转人工确认（第一版默认策略）


class VersionDecision(BaseDTO):
    kind: VersionDecisionKind
    chosen: DrawingCandidate | None = None
    reason: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class ReviewItem(BaseDTO):
    """待人工确认队列条目。"""

    part_number: str
    candidates: list[DrawingCandidate] = Field(default_factory=list)
    reason: str = ""
    created_at: datetime | None = None
    resolved: bool = False


# ---- 审计 / 事件 ----
class AuditRecord(BaseDTO):
    action: str
    target: str
    actor: str = "system"
    detail: str = ""
    occurred_at: datetime | None = None
    trace_id: str = ""


class DomainEvent(BaseDTO):
    """领域事件基类：event_type 由子类覆盖，payload 承载数据。"""

    event_type: str = "domain_event"
    occurred_at: datetime | None = None
    trace_id: str = ""
