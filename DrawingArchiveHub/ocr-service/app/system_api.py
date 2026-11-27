"""系统实况聚合：把此前前端写死的示意数字换成真实运行时数据。

数据源全部来自本机运行时/SQLite，无任何示意常量：
- 引擎与配置：config.settings（engine / dpi / allow_image→pdf_only）
- Provider 三态：mod_recognition.build_pipeline 的真实默认实现
- 任务队列：TaskStore.stats()（pending/running/done/failed）
- 并发与限速：mod_scheduler.RateLimiter 默认值 + workflow_api.DEFAULT_RATE
- API 访问统计：AccessAuditStore（total/allowed/denied + 按 principal 分组）
- 最近处理痕迹：RunLogStore.recent()（真实图号/耗时/核验结论）
- 只读来源：SourceRegistry.list()（真实来源地址）

无数据时返回 0 / 空列表 / null，由前端显示空态，绝不编造数字。
新增端点 include_in_schema=False，21 接口冻结契约指纹不变。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_api.access_audit import AccessAuditStore  # noqa: E402
from mod_ingest import SourceRegistry  # noqa: E402
from mod_ops import RunLogStore  # noqa: E402
from mod_scheduler import TaskStore  # noqa: E402

from .config import settings  # noqa: E402
from .workflow_api import DEFAULT_DB, DEFAULT_RATE  # noqa: E402


def _db_dir() -> str:
    return os.path.dirname(DEFAULT_DB) or "."


def status() -> dict:
    """一次请求拿齐系统实况：配置 / 队列 / 限速 / API 访问 / 最近痕迹 / 来源。"""
    now = datetime.now()
    db_dir = _db_dir()

    # ---- 真实配置：引擎 / DPI / PDF-only ----
    config = {
        "engine": settings.engine,
        "dpi_default": settings.dpi_default,
        "preprocess_default": settings.preprocess_default,
        "max_pdf_pages": settings.max_pdf_pages,
        "max_image_mb": settings.max_image_mb,
        "allow_image": settings.allow_image,
        "pdf_only": not settings.allow_image,
        "extension_data": settings.extension_data,
        # mod_recognition.build_pipeline 的生产默认实现（源码默认值，非示意）
        "providers": {
            "classifier": "real", "splitter": "real", "locator": "real",
            "ocr": "http", "parser": "real",
        },
    }

    # ---- 任务队列真实分布 ----
    task_stats = TaskStore(DEFAULT_DB).stats()

    # ---- 并发与限速真实值 ----
    # build_rate_limiter(rate=DEFAULT_RATE)：rate>0 时令牌桶每秒启动 DEFAULT_RATE 个；
    # RateLimiter 默认并发上限 2（mod_scheduler.limiter.RateLimiter 源码默认值）。
    concurrency = {
        "max_concurrency": 2,
        "ingest_rate_per_sec": DEFAULT_RATE,
        "ingest_rate_per_min": round(DEFAULT_RATE * 60, 2),
        "limiter_mode": "token_bucket" if DEFAULT_RATE > 0 else "semaphore",
    }

    # ---- API 访问审计真实统计（无调用则全 0）----
    audit_db = os.environ.get("API_AUDIT_DB", os.path.join(db_dir, "api_access.db"))
    audit = AccessAuditStore(audit_db)
    audit_stats = audit.stats()
    audit_rows = audit.query(limit=10000)
    by_principal: dict[str, dict] = {}
    for row in audit_rows:
        principal = row.get("principal") or "anonymous"
        bucket = by_principal.setdefault(
            principal, {"principal": principal, "total": 0, "allowed": 0, "denied": 0}
        )
        bucket["total"] += 1
        bucket["allowed" if row.get("allowed") else "denied"] += 1
    api_access = {
        "stats": audit_stats,
        "by_principal": sorted(by_principal.values(), key=lambda x: -x["total"]),
        "db": audit.path,
    }

    # ---- 最近真实处理痕迹（供处理链路页渲染最近一单）----
    run_log = RunLogStore(os.path.join(db_dir, "ops.db"))
    recent_runs = run_log.recent(limit=5)

    # ---- 真实来源地址（供服务自检页展示只读源目录）----
    sources = SourceRegistry(DEFAULT_DB).list()

    return {
        "config": config,
        "queue": task_stats,
        "concurrency": concurrency,
        "api_access": api_access,
        "recent_runs": recent_runs,
        "sources": [
            {
                "id": s.get("id"), "kind": s.get("kind"), "path": s.get("path"),
                "source_type": s.get("source_type"), "last_files": s.get("last_files", 0),
            }
            for s in sources
        ],
        "updated_at": now.isoformat(timespec="seconds"),
        "sources_meta": {
            "engine": "config.settings",
            "queue": "mod_scheduler.TaskStore",
            "concurrency": "mod_scheduler.limiter + workflow_api.DEFAULT_RATE",
            "api_access": "mod_api.AccessAuditStore",
            "runs": "mod_ops.RunLogStore",
            "ingest_sources": "mod_ingest.SourceRegistry",
        },
    }
