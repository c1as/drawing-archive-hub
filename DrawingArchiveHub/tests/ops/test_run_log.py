"""OCR 运行痕迹：每次识别/调度执行都留真实记录，供看板监控。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from mod_ops import RunLogStore  # noqa: E402


def test_add_and_recent(tmp_path):
    log = RunLogStore(str(tmp_path / "ops.db"))
    log.add(source_ref="a.pdf", trigger="manual", engine="paddle",
            part_number="HT-1", verdict="verified", decision="archived", elapsed_ms=1234)
    log.add(source_ref="b.pdf", trigger="auto", engine="paddle",
            part_number="HT-2", verdict="needs_review", batch_id="B-1", ok=True)
    log.add(source_ref="c.pdf", trigger="auto", batch_id="B-1", ok=False, error="timeout")

    all_rows = log.recent()
    assert len(all_rows) == 3
    assert all_rows[0]["ok"] == 0  # 倒序：最近一条
    assert all_rows[0]["error"] == "timeout"
    auto = log.recent(trigger="auto")
    assert len(auto) == 2
    assert all(r["trigger"] == "auto" for r in auto)
    batch = log.recent(batch_id="B-1")
    assert len(batch) == 2


def test_stats_auto_runs_and_success_rate(tmp_path):
    log = RunLogStore(str(tmp_path / "ops.db"))
    for ok, trigger in [(True, "auto"), (True, "auto"), (False, "manual")]:
        log.add(trigger=trigger, ok=ok, engine="paddle", elapsed_ms=1000)
    s = log.stats()
    assert s["total"] == 3
    assert s["ok"] == 2
    assert s["failed"] == 1
    assert s["auto_runs"] == 2
    assert s["success_rate"] == round(2 / 3, 4)
    assert s["avg_elapsed_ms"] == 1000.0
    assert s["engines"] == {"paddle": 3}
    assert s["last_run_at"]  # 真实时间戳


def test_stats_empty_has_no_false_numbers(tmp_path):
    log = RunLogStore(str(tmp_path / "ops.db"))
    s = log.stats()
    assert s["total"] == 0
    assert s["success_rate"] is None  # 前端显示「—」，不当作 0%
    assert s["last_run_at"] == ""
