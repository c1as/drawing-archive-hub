"""Mod.Ingest 单元测试：扫描/哈希/归口/去重/只读保证/协议符合。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import GovernanceRule, HashPolicy, SourceScanner  # noqa: E402
from mod_ingest import (  # noqa: E402
    IngestService, LocalScanner, Sha256HashPolicy, build_scanner,
    build_governance_rule, build_hash_policy, LEGACY_EXTENSIONS,
)


@pytest.fixture
def sample_tree(tmp_path):
    """构造含客户A/客户B/零散/重复文件的样本目录。"""
    (tmp_path / "大客户A").mkdir()
    (tmp_path / "大客户B").mkdir()
    (tmp_path / "零散").mkdir()
    (tmp_path / "大客户A" / "drawing1.pdf").write_bytes(b"%PDF-1.4\nAAA-unique-1")
    (tmp_path / "大客户A" / "drawing2.dwg").write_bytes(b"BBB-unique-2")
    (tmp_path / "大客户B" / "drawing3.pdf").write_bytes(b"%PDF-1.4\nCCC-unique-3")
    (tmp_path / "零散" / "copy1.png").write_bytes(b"SAME-CONTENT")
    (tmp_path / "零散" / "copy2.png").write_bytes(b"SAME-CONTENT")  # 与 copy1 重复
    (tmp_path / "ignore.txt").write_text("not a drawing")  # 扩展名过滤
    return tmp_path


def run(coro):
    return asyncio.run(coro)


def test_scanner_readonly_and_filter(sample_tree):
    # 生产默认只纳入 PDF；旧样本含 dwg/png，需显式宽口径才能复现原用例
    scanner = LocalScanner(extensions=set(LEGACY_EXTENSIONS))
    paths = run(scanner.scan(str(sample_tree)))
    assert len(paths) == 5  # 排除 ignore.txt
    assert all(str(sample_tree) in p for p in paths)
    # 源文件未被修改（只读）
    assert (sample_tree / "大客户A" / "drawing1.pdf").read_bytes() == b"%PDF-1.4\nAAA-unique-1"


def test_scanner_pdf_only_by_default(sample_tree):
    """生产默认：dwg/png 不进入扫描清单（V1 验收「只识别 PDF」）。"""
    paths = run(LocalScanner().scan(str(sample_tree)))
    assert len(paths) == 2
    assert all(p.lower().endswith(".pdf") for p in paths)


def test_hash_policy(sample_tree):
    f = sample_tree / "大客户A" / "drawing1.pdf"
    h = Sha256HashPolicy()
    assert len(h.compute(str(f))) == 64
    assert h.compute(str(f)) == h.compute(str(f))  # 稳定


def test_governance_rules():
    g = build_governance_rule("default")
    assert g.apply("/x/大客户A/a.pdf") == "大客户A"
    assert g.apply("/x/客户B/b.pdf") == "大客户B"
    assert g.apply("/x/unknown/c.pdf") == "未归口"


def test_full_pipeline_governance_and_dedupe(sample_tree):
    # 显式宽口径：保留多格式归口/去重能力验证（生产默认见 test_scanner_pdf_only_by_default）
    service = IngestService(scanner=LocalScanner(extensions=set(LEGACY_EXTENSIONS)))
    report = run(service.run(str(sample_tree)))
    assert report.total_files == 5
    assert report.governance.counts == {"大客户A": 2, "大客户B": 1, "零散": 2}
    assert len(report.duplicates) == 1
    assert report.duplicate_files == 1
    assert report.errors == []


def test_noop_hash_no_dedupe(sample_tree):
    service = IngestService(hasher=build_hash_policy("noop"))
    report = run(service.run(str(sample_tree)))
    assert report.duplicates == []  # noop 哈希不参与去重


def test_source_unchanged(sample_tree):
    before = {p.name: p.stat().st_mtime_ns for p in sample_tree.rglob("*") if p.is_file()}
    service = IngestService()
    run(service.run(str(sample_tree)))
    after = {p.name: p.stat().st_mtime_ns for p in sample_tree.rglob("*") if p.is_file()}
    assert before == after, "扫描过程不得修改源文件"


def test_protocols_conformance():
    assert isinstance(LocalScanner(), SourceScanner)
    assert isinstance(Sha256HashPolicy(), HashPolicy)
    assert isinstance(build_hash_policy("sha256"), HashPolicy)
    assert isinstance(build_governance_rule("default"), GovernanceRule)


def test_build_scanner_bad_kind():
    with pytest.raises(ValueError):
        build_scanner("ftp")


def test_cli_text_output(sample_tree):
    from mod_ingest.cli import main
    sys.argv = ["verify", "verify", str(sample_tree)]
    assert main() == 0
