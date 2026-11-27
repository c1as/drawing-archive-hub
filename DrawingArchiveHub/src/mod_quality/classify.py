"""把真实页面分类器的判定转成质量标注样本。

系统判定不靠人工填写：调用 PageClassifier.classify 的真实分数，
按阈值映射为 drawing / report，避免误判率指标被手工注水。
"""
from __future__ import annotations

from arch_contracts import PageContext

from .metrics import QualitySample


def score_to_label(score: float, threshold: float = 0.5) -> str:
    return "drawing" if score >= threshold else "report"


async def label_page(
    classifier, page: PageContext, truth: str,
    *, threshold: float = 0.5, customer_type: str = "未知",
    batch_id: str = "", trace_id: str = "",
) -> QualitySample:
    """跑一次真实分类器 → 产出带判定依据的标注样本。"""
    score = float(await classifier.classify(page))
    evidence = (page.extension_data or {}).get("classify") or {}
    return QualitySample(
        source_ref=page.source_ref,
        page_index=page.page_index,
        customer_type=customer_type,
        truth=truth,
        predicted=score_to_label(score, threshold),
        score=round(score, 4),
        batch_id=batch_id,
        classifier=type(classifier).__name__,
        trace_id=trace_id,
        extension_data={"classify": evidence},
    )
