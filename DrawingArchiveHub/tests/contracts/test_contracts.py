"""Arch.Contracts 契约层单元测试（pytest）。

覆盖：契约冻结、DTO 扩展位与校验、事件继承、三态可替换（Protocol 结构符合）。
"""
from __future__ import annotations

import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import (  # noqa: E402
    Archived, AuditRecord, Box, DrawingCandidate, DomainEvent, OcrOptions,
    OcrResult, PageContext, PartNumber, RecognizedDrawing, ReviewItem,
    VersionDecision, VersionDecisionKind, verify_frozen,
)
from arch_contracts.freeze import save_baseline  # noqa: E402


# ---- 契约冻结 ----
def test_contract_frozen():
    r = verify_frozen()
    assert r.get("reason") != "baseline_missing", "基线缺失，请先生成"
    assert r["ok"] is True, f"契约发生未批准变更：{r}"
    assert r["interface_count"] >= 20


def test_snapshot_stable():
    from arch_contracts.freeze import snapshot
    assert snapshot() == snapshot(), "快照必须稳定可重复"


# ---- DTO 扩展位与校验 ----
def test_extension_data_roundtrip():
    r = OcrResult(text="ok", confidence=0.9, extension_data={"k": 1})
    assert r.extension_data == {"k": 1}
    assert OcrResult(text="x", confidence=0.5).extension_data is None


def test_dto_validation():
    with pytest.raises(Exception):
        Box(text="x", confidence=1.5, x=0, y=0, w=1, h=1)  # confidence>1
    with pytest.raises(Exception):
        OcrOptions(dpi=999)  # 超范围
    assert OcrOptions(dpi=300, preprocess=False).dpi == 300


def test_extra_field_forbidden():
    with pytest.raises(Exception):
        OcrResult(text="x", confidence=0.5, unknown_field=1)


# ---- 事件继承 ----
def test_domain_events():
    e = Archived(target_path="D:\\a.pdf")
    assert isinstance(e, DomainEvent)
    assert e.event_type == "archived"
    assert e.target_path.endswith(".pdf")


# ---- 枚举与版本决策 ----
def test_version_decision_kinds():
    assert VersionDecision(kind=VersionDecisionKind.REVIEW).kind.value == "review"
    assert len(list(VersionDecisionKind)) == 3


def test_recognized_drawing_composable():
    box = Box(text="HT-2380", confidence=0.98, x=0, y=0, w=10, h=10)
    pn = PartNumber(value="HT-2380", confidence=0.98, box=box)
    page = PageContext(image=b"\x89PNG", source_ref="s1", page_index=0)
    d = RecognizedDrawing(part_number=pn, page=page, engine="stub")
    assert d.part_number.value == "HT-2380"
    assert d.page.image[:1] == b"\x89"


# ---- 三态可替换：Protocol 结构符合 ----
def test_three_state_implementations():
    from arch_contracts import OcrEngine

    class StubEngine:
        name = "stub"

        async def recognize(self, image, options):
            return OcrResult(text="stub", confidence=1.0, engine="stub")

        def health(self):
            return {"status": "ok"}

        async def warmup(self):
            return None

        async def close(self):
            return None

    class NoopEngine(StubEngine):
        name = "noop"

    assert isinstance(StubEngine(), OcrEngine)
    assert isinstance(NoopEngine(), OcrEngine)
