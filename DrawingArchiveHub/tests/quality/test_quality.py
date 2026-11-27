"""S4 报告页误判率量化：混淆矩阵口径 + SQLite 持久化 + 真实分类器标注。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from arch_contracts import PageContext  # noqa: E402
from mod_quality import (  # noqa: E402
    QualitySample, QualityStore, label_page, quality_report, score_to_label, summarize,
)
from mod_recognition.providers.classifier import (  # noqa: E402
    PageClassifierReal, PageClassifierStub,
)


def sample(truth: str, predicted: str, customer: str = "未知", batch: str = ""):
    return QualitySample(
        source_ref="s.pdf", truth=truth, predicted=predicted,
        customer_type=customer, batch_id=batch,
    )


def test_confusion_matrix_and_ratios():
    # 10 真图纸：9 判图纸；10 真报告：1 误判图纸 → 召回 90%、误判 10%
    samples = [sample("drawing", "drawing") for _ in range(9)]
    samples += [sample("drawing", "report")]
    samples += [sample("report", "drawing")]
    samples += [sample("report", "report") for _ in range(9)]
    d = summarize(samples)
    assert d["confusion"] == {
        "true_positive": 9, "false_negative": 1,
        "false_positive": 1, "true_negative": 9, "unknown": 0,
    }
    assert d["recall"] == 0.9 and d["false_positive_rate"] == 0.1
    assert d["precision"] == 0.9 and d["accuracy"] == 0.9
    assert d["recall_ok"] is False and d["false_positive_ok"] is False


def test_empty_sample_is_not_measured():
    d = summarize([])
    assert d["measured"] is False
    assert d["recall"] is None and d["false_positive_rate"] is None
    assert d["recall_ok"] is False and d["false_positive_ok"] is False


def test_group_by_customer_and_batch():
    samples = [
        sample("drawing", "drawing", "大客户", "B1"),
        sample("drawing", "drawing", "大客户", "B1"),
        sample("report", "drawing", "大客户", "B1"),
        sample("drawing", "report", "零散", "B2"),
    ]
    d = quality_report(samples)
    assert d["by_customer_type"]["大客户"]["recall"] == 1.0
    assert d["by_customer_type"]["大客户"]["false_positive_rate"] == 1.0
    assert d["by_customer_type"]["大客户"]["recall_ok"] is True
    assert d["by_batch"]["B2"]["recall"] == 0.0
    assert d["targets"]["big_customer_recall"] == 0.95
    assert d["targets"]["report_false_positive"] == 0.05


def test_score_to_label_threshold():
    assert score_to_label(0.5, 0.5) == "drawing"
    assert score_to_label(0.49, 0.5) == "report"


def test_store_persists_and_filters(tmp_path):
    store = QualityStore(str(tmp_path / "q.db"))
    store.add(sample("drawing", "drawing", "大客户", "B1"))
    store.add(sample("report", "report", "小客户", "B2"))
    store.add(sample("drawing", "report", "大客户", "B1"))
    assert len(store.query()) == 3
    assert len(store.query(batch_id="B1", customer_type="大客户")) == 2
    assert len(store.query(truth="report")) == 1
    r = store.report(batch_id="B1")
    assert r["overall"]["samples"] == 2
    assert r["overall"]["recall"] == 0.5
    assert len(r["samples_detail"]) == 2
    assert store.clear() == 3
    assert store.query() == []


def test_label_page_uses_real_classifier_score():
    page = PageContext(image=b"x" * 2048, source_ref="a.pdf")
    out = asyncio.run(label_page(
        PageClassifierReal(), page, truth="drawing", threshold=0.5,
        customer_type="大客户", batch_id="B9",
    ))
    assert out.predicted in ("drawing", "report")
    assert 0.0 <= out.score <= 1.0
    assert out.classifier == "PageClassifierReal"
    assert out.customer_type == "大客户" and out.batch_id == "B9"


def test_invalid_labels_rejected():
    with pytest.raises(ValueError):
        sample("bad", "drawing")
    with pytest.raises(ValueError):
        sample("drawing", "bad")
