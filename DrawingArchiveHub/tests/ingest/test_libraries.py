"""客户库分层：每个客户一个库，库下挂多个真实来源地址。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from mod_ingest import LibraryRegistry, SourceRegistry  # noqa: E402


def test_library_holds_multiple_real_paths(tmp_path):
    reg = LibraryRegistry(str(tmp_path / "wf.db"))
    a = reg.add_library("a客户", "旧图", "从严阈值")
    b = reg.add_library("b客户")

    reg.add_source(a["id"], "local", str(tmp_path / "dir1"), "旧图")
    reg.add_source(a["id"], "smb", r"\\srv\drawings", "新增")
    reg.add_source(a["id"], "local", str(tmp_path / "dir2"))
    reg.add_source(b["id"], "http", "http://example.com/index", "混乱资料")

    lib_a = reg.get_library(a["id"])
    assert lib_a["source_count"] == 3
    assert lib_a["strategy"] == "从严阈值"
    assert len(reg.list_sources(a["id"])) == 3
    assert len(reg.list_sources(b["id"])) == 1

    tree = reg.tree()
    by_name = {x["name"]: x for x in tree}
    assert set(by_name["a客户"]["sources"][0]["path"] for _ in [0]) <= {
        str(tmp_path / "dir1"), r"\\srv\drawings", str(tmp_path / "dir2")
    }
    assert by_name["b客户"]["source_count"] == 1


def test_add_source_same_path_moves_library(tmp_path):
    """同 kind+path 幂等：再次加入另一库时归属更新，不产生重复来源。"""
    reg = LibraryRegistry(str(tmp_path / "wf.db"))
    a = reg.add_library("a客户")
    b = reg.add_library("b客户")
    p = str(tmp_path / "shared")
    reg.add_source(a["id"], "local", p)
    reg.add_source(b["id"], "local", p)
    assert reg.get_library(a["id"])["source_count"] == 0
    assert reg.get_library(b["id"])["source_count"] == 1
    assert len(reg.list_sources()) == 1


def test_remove_library_keeps_sources_as_orphans(tmp_path):
    """删库不删来源，安全降级为未归库（避免误删真实路径）。"""
    reg = LibraryRegistry(str(tmp_path / "wf.db"))
    lib = reg.add_library("a客户")
    reg.add_source(lib["id"], "local", str(tmp_path / "d"))
    assert reg.remove_library(lib["id"]) is True
    tree = reg.tree()
    orphan = next((x for x in tree if x["name"] == "未归库来源"), None)
    assert orphan and orphan["source_count"] == 1
    assert reg.get_library(lib["id"]) is None
    assert reg.remove_library(9999) is False


def test_add_source_to_missing_library_rejected(tmp_path):
    reg = LibraryRegistry(str(tmp_path / "wf.db"))
    with pytest.raises(ValueError, match="客户库不存在"):
        reg.add_source(9999, "local", str(tmp_path / "d"))


def test_duplicate_library_name_is_idempotent(tmp_path):
    reg = LibraryRegistry(str(tmp_path / "wf.db"))
    a = reg.add_library("a客户", "旧图")
    a2 = reg.add_library("a客户", "新增")
    assert a2["id"] == a["id"]
    assert len(reg.list_libraries()) == 1


def test_legacy_sources_visible_as_orphans(tmp_path):
    """旧版 SourceRegistry 保存的扁平来源，升级后显示为未归库，不丢失。"""
    db = str(tmp_path / "wf.db")
    SourceRegistry(db).add("local", str(tmp_path / "legacy"), "旧图")
    reg = LibraryRegistry(db)
    tree = reg.tree()
    orphan = next((x for x in tree if x["name"] == "未归库来源"), None)
    assert orphan and any(s["path"] == str(tmp_path / "legacy") for s in orphan["sources"])
