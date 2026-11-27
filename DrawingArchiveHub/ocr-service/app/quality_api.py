"""质量报告桥接：标注样本入库 + 召回率/误判率统计，供总览看板真实渲染。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_quality import QualitySample, QualityStore  # noqa: E402

from .errors import BadRequest  # noqa: E402

DEFAULT_DB = os.environ.get("QUALITY_DB", "data/quality.db")
CUSTOMER_TYPES = ("大客户", "小客户", "零散", "未知")
TRUTH_LABELS = ("drawing", "report", "unknown")


def get_store() -> QualityStore:
    return QualityStore(DEFAULT_DB)


class QualitySampleRequest(BaseModel):
    source_ref: str = Field("", description="来源路径/编号")
    truth: str = Field(..., description="人工标注真值：drawing / report / unknown")
    predicted: str = Field(..., description="系统判定：drawing / report / unknown")
    customer_type: str = Field("未知", description="大客户 / 小客户 / 零散 / 未知")
    score: float | None = Field(None, ge=0.0, le=1.0)
    batch_id: str = ""
    classifier: str = ""
    trace_id: str = ""
    page_index: int = Field(0, ge=0)


def add_sample(req: QualitySampleRequest) -> dict:
    try:
        sample = QualitySample(**req.model_dump())
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    store = get_store()
    sample_id = store.add(sample)
    return {"id": sample_id, "sample": req.model_dump()}


def report(batch_id: str | None = None, customer_type: str | None = None,
           truth: str | None = None) -> dict:
    for name, value, allowed in (
        ("customer_type", customer_type, CUSTOMER_TYPES),
        ("truth", truth, TRUTH_LABELS),
    ):
        if value and value not in allowed:
            raise BadRequest(f"未知{name}筛选值 {value!r}", {"supported": list(allowed)})
    result = get_store().report(batch_id=batch_id, customer_type=customer_type, truth=truth)
    # 明细最多返回 50 条，避免总览看板首屏过重；统计始终基于全量样本。
    result["samples_detail"] = result["samples_detail"][:50]
    return result
