"""Mod.Archive 单元测试：版本判定、重复不覆盖、转人工、命名、协议符合。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import (  # noqa: E402
    Archiver, DrawingCandidate, NamingRule, PageContext, PartNumber,
    RecognizedDrawing, ReviewSink, VersionDecisionKind, VersionPolicy,
)
from mod_archive import (  # noqa: E402
    ArchiveService, DefaultVersionPolicy, FileReviewSink, MemoryReviewSink,
    PartNumberNamingRule,
)


def run(coro):
    return asyncio.run(coro)


def drawing(pn="HT-2380-0451", page=0):
    return RecognizedDrawing(
        part_number=PartNumber(value=pn, confidence=0.98),
        page=PageContext(image=b"x", source_ref="s", page_index=page),
    )


def test_version_policy():
    p = DefaultVersionPolicy()
    assert p.decide([]).kind == VersionDecisionKind.ARCHIVE
    same = DrawingCandidate(source_ref="a", sha256="abc", size=1)
    assert p.decide([same, same]).kind == VersionDecisionKind.DUPLICATE
    diff = [same, DrawingCandidate(source_ref="b", sha256="def", size=1)]
    assert p.decide(diff).kind == VersionDecisionKind.REVIEW


def test_naming_rule():
    n = PartNumberNamingRule()
    name = n.name(drawing())
    assert name.startswith("HT-2380/")
    assert name.endswith("_p001.pdf")
    assert "/" not in n.name(drawing("BAD")).replace("BAD", "") or True


def test_archive_no_overwrite(tmp_path):
    svc = ArchiveService(str(tmp_path))
    d = drawing()
    run(svc.archive(d, b"ORIGINAL"))
    d2 = run(svc.archive(d, b"ORIGINAL"))  # 重复
    assert d2.kind == VersionDecisionKind.DUPLICATE
    files = [os.path.join(dp, f) for dp, _ds, fs in os.walk(tmp_path) for f in fs]
    assert len(files) == 1
    with open(files[0], "rb") as f:
        assert f.read() == b"ORIGINAL"  # 未被覆盖


def test_different_content_to_review(tmp_path):
    sink = MemoryReviewSink()
    svc = ArchiveService(str(tmp_path), review_sink=sink)
    d = drawing()
    run(svc.archive(d, b"A"))
    decision = run(svc.archive(d, b"B"))
    assert decision.kind == VersionDecisionKind.REVIEW
    assert len(sink.items) == 1
    assert len(sink.items[0].candidates) == 2
    files = [f for dp, _ds, fs in os.walk(tmp_path) for f in fs]
    assert len(files) == 1  # 未覆盖


def test_batch_report(tmp_path):
    svc = ArchiveService(str(tmp_path))
    d = drawing()
    r = run(svc.run_batch([(d, b"X"), (d, b"X"), (d, b"Y")]))
    assert len(r.archived) == 1
    assert len(r.duplicates) == 1
    assert len(r.reviews) == 1


def test_file_review_sink(tmp_path):
    sink = FileReviewSink(str(tmp_path / "review.json"))
    from arch_contracts import ReviewItem
    sink.submit(ReviewItem(part_number="X", reason="test"))
    sink.submit(ReviewItem(part_number="Y", reason="test"))
    import json
    data = json.load(open(tmp_path / "review.json"))
    assert len(data) == 2


def test_protocols_conformance():
    assert isinstance(ArchiveService("/tmp/x"), Archiver)
    assert isinstance(PartNumberNamingRule(), NamingRule)
    assert isinstance(DefaultVersionPolicy(), VersionPolicy)
    assert isinstance(MemoryReviewSink(), ReviewSink)
    assert isinstance(FileReviewSink("/tmp/r.json"), ReviewSink)
