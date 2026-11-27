"""总览看板聚合：KPI / 最近归档 / OCR 运行痕迹全部来自真实 SQLite。

此前界面.html 的「今日处理页数 3842 / 已归档 18764 / 成功率 87.4%」与最近归档表
均为硬编码示意。本模块一次请求聚合 task_store / archive_index / quality / review /
run_log / ops 六类真实数据，无任何示意数字；无数据时返回 0 / null / 空列表。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_archive import ArchiveIndex, ReviewQueue  # noqa: E402
from mod_ops import RunLogStore  # noqa: E402
from mod_quality import QualityStore  # noqa: E402
from mod_scheduler import TaskStore  # noqa: E402

from .errors import BadRequest  # noqa: E402

DEFAULT_DB = os.environ.get("WORKFLOW_DB", "data/workflow.db")
DEFAULT_ARCHIVE = os.environ.get("ARCHIVE_ROOT", "data/archive")


def _db_dir() -> str:
    return os.path.dirname(DEFAULT_DB) or "."


def _pct(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def overview() -> dict:
    """看板全部真实数据：KPI + 最近归档 + 运行监控 + 时间戳。"""
    now = datetime.now()
    task_store = TaskStore(DEFAULT_DB)
    archive = ArchiveIndex(os.path.join(_db_dir(), "archive_index.db"))
    review = ReviewQueue(os.path.join(_db_dir(), "review_queue.db"))
    quality = QualityStore(os.path.join(_db_dir(), "quality.db"))
    runs = RunLogStore(os.path.join(_db_dir(), "ops.db"))

    # ---- KPI 1：今日处理（今日完成的任务 + 今日识别运行数，取真实时间戳）----
    all_tasks = task_store.list()
    today = now.strftime("%Y-%m-%d")
    done_tasks = [t for t in all_tasks if t.get("status") == "done"]
    today_done = [t for t in done_tasks if (t.get("updated_at") or "").startswith(today)]
    by_customer: dict[str, int] = {}
    for t in today_done:
        key = t.get("customer_type") or "未知"
        by_customer[key] = by_customer.get(key, 0) + 1
    status_counts: dict[str, int] = {}
    for t in all_tasks:
        status_counts[t.get("status", "unknown")] = status_counts.get(t.get("status", "unknown"), 0) + 1

    # ---- KPI 2：已归档图纸（真实索引 count + 近7天新增）----
    archived_docs = archive.all()
    archived_total = len(archived_docs)
    week_ago = (now - timedelta(days=7)).isoformat(timespec="seconds")
    week_new = sum(1 for d in archived_docs if (d.get("archived_at") or "") >= week_ago)

    # ---- KPI 3：自动提取成功率（质量报告准确率；无标注样本显示 null）----
    qreport = quality.report()
    overall = qreport.get("overall", {})
    accuracy = overall.get("accuracy")
    recall = overall.get("recall")
    by_cust_quality = qreport.get("by_customer_type", {})

    # ---- KPI 4：待人工确认（真实确认队列）----
    review_stats = review.stats()
    pending_review = review_stats.get("pending", 0) if isinstance(review_stats, dict) else 0

    # ---- 最近归档（真实索引，按归档时间倒序取 8 条）----
    recent = sorted(archived_docs, key=lambda d: d.get("archived_at") or "", reverse=True)[:8]
    recent_archives = [{
        "part_number": d.get("part_number", ""),
        "customer_type": d.get("customer_type", "") or "未知",
        "batch_id": d.get("batch_id", ""),
        "archived_at": d.get("archived_at", ""),
        "source_ref": d.get("source_ref", ""),
        "status": "已归档",
    } for d in recent]

    # ---- OCR 自动运行监控（真实运行日志）----
    run_stats = runs.stats()
    run_recent = runs.recent(limit=10)

    return {
        "kpi": {
            "today_processed": len(today_done),
            "today_by_customer": by_customer,
            "task_status": status_counts,
            "archived_total": archived_total,
            "archived_week_new": week_new,
            "auto_success_rate": accuracy,
            "drawing_recall": recall,
            "quality_measured": overall.get("measured", False),
            "quality_by_customer": {
                k: {"accuracy": v.get("accuracy"), "recall": v.get("recall")}
                for k, v in by_cust_quality.items()
            },
            "pending_review": pending_review,
        },
        "recent_archives": recent_archives,
        "ocr_runs": {"stats": run_stats, "recent": run_recent},
        "updated_at": now.isoformat(timespec="seconds"),
        "sources": {
            "task_db": task_store.path,
            "archive_db": archive.path,
            "review_db": review.path,
            "quality_db": quality.path,
            "run_log_db": runs.path,
        },
    }


def archive_docs(keyword: str = "", limit: int = 60) -> dict:
    """图纸资产库检索：只读正式归档索引（part_number / 客户 / 批次），无假卡片。"""
    archive = ArchiveIndex(os.path.join(_db_dir(), "archive_index.db"))
    docs = archive.all()
    kw = (keyword or "").strip().lower()
    if kw:
        docs = [d for d in docs if any(
            kw in str(d.get(f) or "").lower()
            for f in ("part_number", "customer_type", "batch_id", "source_ref")
        )]
    docs = sorted(docs, key=lambda d: d.get("archived_at") or "", reverse=True)[:max(1, min(limit, 200))]
    items = [{
        "part_number": d.get("part_number", ""),
        "customer_type": d.get("customer_type", "") or "未知",
        "batch_id": d.get("batch_id", ""),
        "archived_at": d.get("archived_at", ""),
        "source_ref": d.get("source_ref", ""),
        "rel_path": d.get("rel_path", ""),
        "page_index": d.get("page_index", 0),
    } for d in docs]
    return {
        "items": items, "total": len(items), "keyword": keyword,
        "db": archive.path,
        "archive_root": str(Path(DEFAULT_ARCHIVE).resolve() / "formal"),
    }


def runs_endpoint(limit: int = 20, batch_id: str | None = None,
                  trigger: str | None = None) -> dict:
    if trigger and trigger not in ("manual", "auto", "schedule"):
        raise BadRequest(f"未知触发方式 {trigger!r}", {"supported": ["manual", "auto", "schedule"]})
    runs = RunLogStore(os.path.join(_db_dir(), "ops.db"))
    return {
        "stats": runs.stats(batch_id),
        "items": runs.recent(limit, batch_id, trigger),
        "db": runs.path,
    }
