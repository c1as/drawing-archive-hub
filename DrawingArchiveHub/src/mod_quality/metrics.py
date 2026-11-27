"""页面分类质量度量（S4 验收量化）。

口径来自 V1 规划书第七章：
- 图纸页召回率 = 真图纸判为图纸 / 全部真图纸（大客户要求 >= 95%）
- 报告页误判率 = 真报告判为图纸 / 全部真报告（要求 <= 5%）
- 同时给出精度、准确率与混淆矩阵，支持按客户类型分组。

冻结契约不变：本模块是独立保障模块，不注册到 Arch.Contracts 的 21 接口。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TRUTH_LABELS = ("drawing", "report", "unknown")
CUSTOMER_TYPES = ("大客户", "小客户", "零散", "未知")
# V1 第七章：大客户图纸召回 >=95%，报告页误判 <=5%
TARGET_RECALL = 0.95
TARGET_FALSE_POSITIVE = 0.05


@dataclass
class QualitySample:
    """一条人工标注样本：真值(truth) + 系统判定(predicted)。"""

    source_ref: str
    truth: str
    predicted: str
    customer_type: str = "未知"
    score: float | None = None
    batch_id: str = ""
    classifier: str = ""
    trace_id: str = ""
    page_index: int = 0
    extension_data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.truth not in TRUTH_LABELS:
            raise ValueError(f"未知标注页型 {self.truth!r}，支持 {TRUTH_LABELS}")
        if self.predicted not in TRUTH_LABELS:
            raise ValueError(f"未知判定页型 {self.predicted!r}，支持 {TRUTH_LABELS}")
        if self.customer_type not in CUSTOMER_TYPES:
            self.customer_type = "未知"


def _ratio(num: int, den: int) -> float | None:
    """分母为 0 时返回 None（前端展示为「—」，不当作 0% 误判）。"""
    return round(num / den, 4) if den else None


def summarize(samples: list[QualitySample]) -> dict[str, Any]:
    """按混淆矩阵计算一组样本的质量指标。"""
    tp = sum(s.truth == "drawing" and s.predicted == "drawing" for s in samples)
    fn = sum(s.truth == "drawing" and s.predicted != "drawing" for s in samples)
    fp = sum(s.truth == "report" and s.predicted == "drawing" for s in samples)
    tn = sum(s.truth == "report" and s.predicted != "drawing" for s in samples)
    unknown = sum(s.truth == "unknown" for s in samples)
    decided = tp + fn + fp + tn
    recall = _ratio(tp, tp + fn)
    false_positive = _ratio(fp, fp + tn)
    precision = _ratio(tp, tp + fp)
    accuracy = _ratio(tp + tn, decided)
    return {
        "samples": len(samples),
        "decided_samples": decided,
        "confusion": {
            "true_positive": tp, "false_negative": fn,
            "false_positive": fp, "true_negative": tn,
            "unknown": unknown,
        },
        "recall": recall,
        "false_positive_rate": false_positive,
        "precision": precision,
        "accuracy": accuracy,
        "target_recall": TARGET_RECALL,
        "target_false_positive": TARGET_FALSE_POSITIVE,
        "recall_ok": recall is not None and recall >= TARGET_RECALL,
        "false_positive_ok": false_positive is not None
        and false_positive <= TARGET_FALSE_POSITIVE,
        "measured": bool(decided),
    }


def quality_report(samples: list[QualitySample]) -> dict[str, Any]:
    """全局 + 按客户类型 / 批次分组的质量报告。"""
    by_customer = {
        customer: summarize([s for s in samples if s.customer_type == customer])
        for customer in CUSTOMER_TYPES
        if any(s.customer_type == customer for s in samples)
    }
    batches = sorted({s.batch_id for s in samples if s.batch_id})
    by_batch = {
        batch: summarize([s for s in samples if s.batch_id == batch])
        for batch in batches
    }
    overall = summarize(samples)
    return {
        "overall": overall,
        "by_customer_type": by_customer,
        "by_batch": by_batch,
        "targets": {
            "big_customer_recall": TARGET_RECALL,
            "report_false_positive": TARGET_FALSE_POSITIVE,
        },
        "note": "口径：图纸召回=真图纸判图纸/真图纸；报告误判=真报告判图纸/真报告。无样本返回 measured=false。",
    }
