"""验收四：完全重复只识别一次，全部来源路径写回归档索引。"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from arch_contracts import PageContext, VersionDecision, VersionDecisionKind  # noqa: E402
from mod_archive import ArchiveIndex, ArchiveService  # noqa: E402
from mod_ingest import (  # noqa: E402
    DedupBatchRunner, IngestReport, build_dedup_plan,
)
from mod_ingest.models import FileEntry  # noqa: E402


PDF = b"%PDF-1.4\ndedup\n%%EOF\n"


def _entry(path: str, data: bytes, customer: str = "大客户") -> FileEntry:
    return FileEntry(
        path=path, size=len(data), mtime=1.0,
        sha256=hashlib.sha256(data).hexdigest(),
        customer_type=customer,
    )


def test_build_dedup_plan_collapses_duplicates():
    report = IngestReport(source="s")
    report.entries = [
        _entry("b.pdf", PDF),          # 同内容
        _entry("a.pdf", PDF),          # 同内容 → 代表应为字典序 a.pdf
        _entry("other.pdf", b"OTHER"),
        FileEntry(path="nohash.pdf", size=10, mtime=1),  # noop 哈希单独成任务
    ]
    plan = build_dedup_plan(report, batch_id="B1")
    assert plan.total_files == 4
    assert plan.unique_files == 3
    assert plan.skipped_files == 1
    dup = next(t for t in plan.tasks if t.sha256 == hashlib.sha256(PDF).hexdigest())
    assert dup.representative == "a.pdf"
    assert dup.all_sources == ["a.pdf", "b.pdf"]
    assert dup.skipped == 1
    assert dup.batch_id == "B1"


class CountingPipeline:
    """记录真实识别调用次数，用于证明重复文件没有重复识别。"""

    def __init__(self):
        self.calls = 0

    async def run_with_report(self, page: PageContext):
        self.calls += 1
        report = type("R", (), {
            "recognized_part": "HT-2380-0451", "confidence": 0.95,
            "errors": [],
        })()
        return report


def test_dedup_batch_recognizes_once_and_links_all_paths(tmp_path):
    root = tmp_path / "arch"
    index = ArchiveIndex(str(tmp_path / "idx.db"))
    archiver = ArchiveService(
        str(root), index=index, batch_id="B-DEDUP", validate_pdf=True,
        min_confidence=0.8,
    )
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    pdf_a.write_bytes(PDF)
    pdf_b.write_bytes(PDF)

    report = IngestReport(source="s")
    report.entries = [_entry(str(pdf_a), PDF), _entry(str(pdf_b), PDF)]
    plan = build_dedup_plan(report, batch_id="B-DEDUP")
    assert plan.total_files == 2 and plan.unique_files == 1

    pipeline = CountingPipeline()
    result = asyncio.run(DedupBatchRunner(pipeline, archiver).run(plan))
    assert pipeline.calls == 1          # 关键：两个同内容文件只识别一次
    assert result.recognitions == 1
    assert result.recognized == ["HT-2380-0451"]
    assert result.failed == []

    paths = index.sources_for(part_number="HT-2380-0451")
    assert len(paths) == 2              # 全部来源路径都登记
    assert str(pdf_a) in paths
    assert str(pdf_b) in paths
    assert index.dedup_stats() == {
        "unique_hashes": 1, "source_paths": 2, "recognitions_saved": 1,
    }
    # 归档目录只落一份 PDF，重复内容不覆盖、不多写
    archived = list(root.rglob("*.pdf"))
    assert len(archived) == 1


def test_dedup_runner_resolves_relative_paths_against_base_dir(tmp_path):
    """盘点报告里的相对路径要能按来源目录解析（真实链路常见场景）。"""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(PDF)
    report = IngestReport(source=str(src))
    report.entries = [_entry("a.pdf", PDF)]
    plan = build_dedup_plan(report)

    index = ArchiveIndex(str(tmp_path / "idx.db"))
    archiver = ArchiveService(
        str(tmp_path / "arch"), index=index, validate_pdf=False, min_confidence=0.5,
    )
    result = asyncio.run(DedupBatchRunner(
        CountingPipeline(), archiver, base_dir=str(src)
    ).run(plan))
    assert result.recognized == ["HT-2380-0451"]
    assert result.failed == []
    assert result.errors == []


def test_link_sources_is_idempotent(tmp_path):
    index = ArchiveIndex(str(tmp_path / "idx.db"))
    assert index.link_sources("abc", ["a.pdf", "b.pdf"], "PN-1", "B1") == 2
    assert index.link_sources("abc", ["a.pdf", "b.pdf", "c.pdf"], "PN-1", "B1") == 1
    assert index.sources_for(sha256="abc") == ["a.pdf", "b.pdf", "c.pdf"]
    assert index.dedup_stats()["recognitions_saved"] == 2
    assert index.link_sources("", ["x.pdf"]) == 0
    assert index.sources_for() == []
