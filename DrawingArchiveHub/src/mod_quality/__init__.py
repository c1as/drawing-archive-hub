"""Mod.Quality（S4 验收量化）：标注样本 + 页面分类质量指标。"""
from .metrics import (
    CUSTOMER_TYPES, TARGET_FALSE_POSITIVE, TARGET_RECALL, TRUTH_LABELS,
    QualitySample, quality_report, summarize,
)
from .classify import label_page, score_to_label
from .store import QualityStore

__version__ = "1.0.0"

__all__ = [
    "__version__", "QualitySample", "QualityStore", "quality_report", "summarize",
    "label_page", "score_to_label", "TRUTH_LABELS", "CUSTOMER_TYPES",
    "TARGET_RECALL", "TARGET_FALSE_POSITIVE",
]
