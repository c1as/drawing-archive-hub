"""S2 盘点归口专项：五类输出 + 目录画像 + 白黑名单 + 版本候选。"""
from __future__ import annotations

import asyncio
import os
import sys

from mod_ingest import (  # noqa: E402
    CUSTOMER_TYPES, IngestService, build_governance_rule,
)

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))


def run(coro):
    return asyncio.run(coro)


def _pdf(name: str) -> bytes:
    return f"%PDF-1.4\n{name}".encode()


def _tree(tmp_path, *, versions=False, unassigned=False):
    (tmp_path / "大客户A").mkdir()
    (tmp_path / "零散").mkdir()
    (tmp_path / "大客户A" / "sheet_v1.pdf").write_bytes(_pdf("v1"))
    (tmp_path / "大客户A" / "sheet_v2.pdf").write_bytes(_pdf("v2"))
    (tmp_path / "大客户A" / "same1.pdf").write_bytes(_pdf("dup"))
    (tmp_path / "零散" / "same2.pdf").write_bytes(_pdf("dup"))
    if unassigned:
        (tmp_path / "other").mkdir()
        (tmp_path / "other" / "unknown.pdf").write_bytes(_pdf("unknown"))
    return tmp_path


def test_five_outputs_present(tmp_path):
    tree = _tree(tmp_path, unassigned=True)
    report = run(IngestService().run(str(tree)))
    assert report.total_files == 5                    # ① 文件清单
    assert len(report.duplicates) == 1                # ② 重复组
    assert len(report.version_candidates) >= 1        # ③ 版本候选组
    assert report.governance.counts                   # ④ 归口结果
    assert report.unassigned                          # ⑤ 未归口清单
    assert all(e.path in [x.path for x in report.entries] for e in report.entries)


def test_duplicate_records_all_paths(tmp_path):
    report = run(IngestService().run(str(_tree(tmp_path))))
    dup = [g for g in report.duplicates if len(g.paths) == 2]
    assert len(dup) == 1
    assert all("same" in p for p in dup[0].paths)


def test_version_candidate_not_auto_decided(tmp_path):
    report = run(IngestService().run(str(_tree(tmp_path))))
    names = [c.base_name for c in report.version_candidates]
    assert "sheet" in names
    cand = next(c for c in report.version_candidates if c.base_name == "sheet")
    assert len(cand.sha256s) == 2
    assert len(cand.paths) == 2
    # 只标记候选，不自动判定哪个是最新版：条目仍是待识别状态
    assert all(e.status == "待识别" for e in report.entries)


def test_directory_profile(tmp_path):
    report = run(IngestService().run(str(_tree(tmp_path))))
    assert "大客户A" in report.profiles
    profile = report.profiles["大客户A"]
    assert profile.file_count == 3
    assert profile.total_bytes > 0
    assert profile.customer_type == "大客户"
    assert profile.mtime_min <= profile.mtime_max


def test_customer_type_tags(tmp_path):
    report = run(IngestService().run(str(_tree(tmp_path))))
    a = next(e for e in report.entries if "大客户A" in e.path)
    scattered = next(e for e in report.entries if "零散" in e.path)
    assert a.customer_type == "大客户"
    assert scattered.customer_type == "零散"
    assert {e.customer_type for e in report.entries} <= set(CUSTOMER_TYPES)
    assert all(e.source_type == "旧图" for e in report.entries)


def test_whitelist_and_blacklist(tmp_path):
    tree = _tree(tmp_path)
    rule = build_governance_rule("default", blacklist=[r"same2\.pdf$"])
    report = run(IngestService(governance=rule).run(str(tree)))
    assert report.total_files == 3
    assert any("same2.pdf" in p for p in report.excluded)

    rule2 = build_governance_rule("default", whitelist=[r"大客户A"])
    report2 = run(IngestService(governance=rule2).run(str(tree)))
    assert report2.total_files == 3
    assert any("same2.pdf" in p for p in report2.excluded)


def test_unassigned_goes_to_list(tmp_path):
    tree = _tree(tmp_path, unassigned=True)
    report = run(IngestService().run(str(tree)))
    assert any("unknown.pdf" in p for p in report.unassigned)
    assert report.governance.counts.get("未归口", 0) == 1


def test_cli_json_includes_five_outputs(tmp_path, capsys):
    from mod_ingest.cli import main
    sys.argv = ["verify", "verify", str(_tree(tmp_path)), "--json"]
    assert main() == 0
    import json
    payload = json.loads(capsys.readouterr().out)
    for key in ("duplicates", "version_candidates", "governance", "unassigned", "entries"):
        assert key in payload
