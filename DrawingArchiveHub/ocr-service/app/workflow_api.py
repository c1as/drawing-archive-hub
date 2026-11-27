"""接入→调度→识别→核验→归档 编排桥接（本地工作台专用，不进冻结契约）。

把此前互相脱节的五段串成一条真链路：
1. SourceRegistry 持久化来源路径（刷新页面不丢）；
2. IngestService 只读扫描（生产默认 PDF-only）；
3. AutoRouter 复制到 raw/ 归口目录 + 未归口进确认队列；
4. TaskStore 建立真实识别任务并喂给 SchedulerService（按客户类型分层限速）；
5. 执行器跑 build_pipeline（真 OCR）+ DrawingNumberVerifier（图号核验）+ ArchiveService。
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_archive import ArchiveIndex, ArchiveService, ReviewQueue  # noqa: E402
from mod_ingest import (  # noqa: E402
    AutoRouter, IngestService, SourceRegistry, build_scanner,
)
from mod_recognition import DrawingNumberVerifier, build_pipeline  # noqa: E402
from mod_scheduler import (  # noqa: E402
    BatchProgressStore, SchedulerService, TaskStore, build_rate_limiter,
)

from .config import settings  # noqa: E402
from .errors import BadRequest  # noqa: E402
from .ingest_api import KIND_LABELS, KINDS, SOURCE_TYPES, serialize_report, validate_request  # noqa: E402

DEFAULT_DB = os.environ.get("WORKFLOW_DB", "data/workflow.db")
DEFAULT_ARCHIVE = os.environ.get("ARCHIVE_ROOT", "data/archive")
DEFAULT_RATE = float(os.environ.get("INGEST_RATE", "1"))


class SourceSaveRequest(BaseModel):
    kind: str = Field("local", description="local / smb / http")
    path: str = Field(..., min_length=1)
    source_type: str = Field("旧图", description="新增 / 旧图 / 混乱资料")
    staging_dir: str = Field("data/http_staging")
    label: str = Field("")


class DispatchRequest(BaseModel):
    source_id: int | None = Field(None, gt=0, description="已保存来源 id（优先）")
    kind: str = Field("local")
    path: str = Field("", description="未传 source_id 时直接用此路径，不保存")
    source_type: str = Field("旧图")
    staging_dir: str = Field("data/http_staging")
    batch_id: str = Field("", description="留空自动生成 B-YYYYMMDD-xxxx")


def registry() -> SourceRegistry:
    return SourceRegistry(DEFAULT_DB)


def task_store() -> TaskStore:
    return TaskStore(DEFAULT_DB)


def progress_store() -> BatchProgressStore:
    return BatchProgressStore(DEFAULT_DB)


def _new_batch_id() -> str:
    from datetime import datetime
    return "B-" + datetime.now().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:4].upper()


def _task_id(rel: str, source: str) -> str:
    return hashlib.sha256(f"{source}|{rel}".encode("utf-8")).hexdigest()[:16]


def sources_list() -> dict:
    reg = registry()
    return {
        "items": reg.list(),
        "kinds": [{"value": k, "label": KIND_LABELS[k]} for k in KINDS],
        "source_types": list(SOURCE_TYPES),
        "db": reg.path,
    }


def save_source(req: SourceSaveRequest) -> dict:
    if req.kind not in KINDS:
        raise BadRequest(f"未知来源类型 {req.kind!r}", {"supported": list(KINDS)})
    if req.source_type not in SOURCE_TYPES:
        raise BadRequest(f"未知任务类型 {req.source_type!r}", {"supported": list(SOURCE_TYPES)})
    # 本地路径必须真实存在，避免保存后扫描才发现错误
    from .ingest_api import IngestScanRequest
    validate_request(IngestScanRequest(
        kind=req.kind, path=req.path, source_type=req.source_type,
        staging_dir=req.staging_dir,
    ))
    return registry().add(req.kind, req.path, req.source_type, req.staging_dir, req.label)


def remove_source(source_id: int) -> bool:
    if not registry().remove(source_id):
        raise BadRequest("来源不存在", {"id": source_id})
    return True


def tasks_snapshot(batch_id: str | None = None, status: str | None = None) -> dict:
    store = task_store()
    return {
        "items": store.list(batch_id, status),
        "stats": store.stats(batch_id),
        "latest_batch_id": batch_id or store.latest_batch_id(),
        "db": store.path,
    }


async def dispatch(req: DispatchRequest) -> dict:
    """扫描已保存（或临时）来源 → 归口 → 建任务 → 进度落库。返回Summary。"""
    source = ""
    if req.source_id:
        row = registry().get(req.source_id)
        if not row:
            raise BadRequest("来源不存在，请先保存", {"id": req.source_id})
        kind, source = row["kind"], row["path"]
        source_type, staging = row["source_type"], row["staging_dir"]
    else:
        if not req.path:
            raise BadRequest("请保存来源或填写路径")
        kind, source = req.kind, req.path
        source_type, staging = req.source_type, req.staging_dir
        validate_request(
            __import__("app.ingest_api", fromlist=["IngestScanRequest"]).IngestScanRequest(
                kind=kind, path=source, source_type=source_type, staging_dir=staging,
            )
        )

    scan_req = __import__("app.ingest_api", fromlist=["IngestScanRequest"]).IngestScanRequest(
        kind=kind, path=source, source_type=source_type, staging_dir=staging,
    )
    service = IngestService(
        scanner=build_scanner(kind, **({"staging_dir": staging} if kind == "http" else {})),
        source_type=source_type,
    )
    report = await service.run(source)
    batch_id = req.batch_id or _new_batch_id()

    _db_dir = os.path.dirname(DEFAULT_DB) or "."
    router = AutoRouter(
        DEFAULT_ARCHIVE,
        db=os.path.join(_db_dir, "routing.db"),
        review_db=os.path.join(_db_dir, "review_queue.db"),
    )
    route_report = router.route(report, source, batch_id)

    # 用归口后的真实路径建任务（一文件一任务，含客户类型用于分层调度）
    store = task_store()
    tasks = []
    by_customer: dict[str, dict] = {}
    for row in router.store.rows(batch_id):
        tid = _task_id(row["source_path"], batch_id)
        tasks.append({
            "id": tid, "batch_id": batch_id, "kind": source_type,
            "customer_type": row["customer_type"] or "未知",
            "source_ref": row["source_path"], "routed_path": row["routed_path"],
            "sha256": row["sha256"],
        })
        g = by_customer.setdefault(row["customer_type"] or "未知", {
            "total": 0, "done": 0, "failed": 0, "running": 0, "pending": 0,
        })
        g["total"] += 1
        g["pending"] += 1
    created = store.add_many(tasks, batch_id)
    progress_store().record_batch(batch_id, by_customer)
    if req.source_id:
        registry().touch(req.source_id, len(tasks))

    return {
        "batch_id": batch_id,
        "source": source,
        "scan": serialize_report(report),
        "routing": route_report.to_dict(),
        "tasks_created": created,
        "tasks": store.list(batch_id),
        "archive_root": os.path.abspath(DEFAULT_ARCHIVE),
    }


async def _recognize_task(task: dict) -> dict:
    """单任务真执行：PDF → 识别 → 图号核验 → 归档（失败抛异常交给调度重试）。"""
    path = task["routed_path"]
    data = Path(path).read_bytes()
    if not data.startswith(b"%PDF-"):
        raise ValueError("PDF 文件头校验失败(伪装扩展名)")
    pipeline = build_pipeline(ocr="http", ocr_base_url=settings.local_base_url)
    page = __import__("arch_contracts", fromlist=["PageContext"]).PageContext(
        image=data, source_ref=task.get("source_ref") or path, page_index=0,
    )
    rep = await pipeline.run_with_report(page)
    if not rep.recognized_part:
        raise ValueError("; ".join(rep.errors) or "未识别到图号")
    # 图号核验：用流水线保留的真实 OCR 原文独立扫描候选（不盲信 parser 单值）
    from arch_contracts import OcrResult
    ocr_result = OcrResult(
        text=rep.ocr_text, confidence=rep.ocr_confidence or rep.confidence,
        engine="pipeline",
    )
    verifier = DrawingNumberVerifier()
    verification = verifier.verify_result(ocr_result, page.source_ref)
    # 流水线选定的图号必须出现在独立扫描候选中，否则视为解析层分歧 → 转人工
    verification.add(
        "pipeline_match",
        rep.recognized_part in verification.candidates,
        "流水线=" + rep.recognized_part + " 候选=" + ",".join(verification.candidates[:5]),
        "review",
    )
    verification.value = rep.recognized_part
    verification.reasons = [
        r for r in verification.reasons if not r.startswith("reject:text_present")
        or not verification.candidates
    ]
    if any(r.startswith("reject:") for r in verification.reasons):
        verification.verdict = "rejected"
    elif verification.reasons:
        verification.verdict = "needs_review"
    else:
        verification.verdict = "verified"

    from arch_contracts import PageContext, PartNumber, RecognizedDrawing
    drawing = RecognizedDrawing(
        part_number=PartNumber(
            value=rep.recognized_part, confidence=rep.confidence,
            raw_text=rep.recognized_part,
        ),
        page=page,
        full_text=" | ".join(
            f"{s.provider}:{s.detail}" for s in rep.stages if s.stage == "parse"
        ),
        engine="pipeline",
        extension_data={
            "customer_type": task["customer_type"],
            "batch_id": task["batch_id"],
            "needs_review": verification.verdict != "verified",
            "review_reasons": verification.reasons,
            "verification": verification.to_dict(),
        },
    )
    archiver = ArchiveService(
        DEFAULT_ARCHIVE, validate_pdf=True,
        index=ArchiveIndex(os.path.join(os.path.dirname(DEFAULT_DB), "archive_index.db")),
        review_sink=ReviewQueue(os.path.join(os.path.dirname(DEFAULT_DB), "review_queue.db")),
        batch_id=task["batch_id"], layout=True,
    )
    decision = await archiver.archive(drawing, data)
    return {
        "part_number": rep.recognized_part,
        "confidence": rep.confidence,
        "verification": verification.to_dict(),
        "decision": decision.kind.value if hasattr(decision.kind, "value") else str(decision.kind),
    }


async def run_tasks(batch_id: str | None = None, limit: int = 50) -> dict:
    """执行 pending 任务：真识别 + 核验 + 归档，逐条更新任务/进度状态。"""
    store = task_store()
    pending = store.list(batch_id, status="pending")[:max(1, min(limit, 500))]
    if not pending:
        return {"processed": 0, "message": "没有待执行任务",
                "stats": store.stats(batch_id)}

    bid = batch_id or pending[0]["batch_id"]
    sched = SchedulerService(
        limiter=build_rate_limiter(rate=DEFAULT_RATE),
        progress_store=progress_store(), batch_id=bid,
    )
    for t in pending:
        await sched.queue.enqueue({
            "id": t["id"], "batch_id": t["batch_id"], "kind": t["kind"],
            "customer_type": t["customer_type"],
            "routed_path": t["routed_path"], "source_ref": t["source_ref"],
            "sha256": t["sha256"],
        })
    results: dict[str, dict] = {}

    # OCR 运行痕迹：每次自动执行都落库，供总览看板监控（trigger=auto）
    from mod_ops import RunLogStore
    run_log = RunLogStore(os.path.join(os.path.dirname(DEFAULT_DB), "ops.db"))
    try:
        engine_name = os.environ.get("OCR_ENGINE", "paddle")
    except Exception:
        engine_name = ""

    async def handler(task: dict):
        import time
        tid = task["id"]
        t0 = time.perf_counter()
        store.finish(tid, "running")
        try:
            result = await _recognize_task(task)
        except Exception as exc:
            store.finish(tid, "failed")
            run_log.add(
                batch_id=task.get("batch_id", ""), task_id=tid,
                source_ref=task.get("source_ref", ""),
                customer_type=task.get("customer_type", "未知"),
                trigger="auto", engine=engine_name, ok=False, error=str(exc),
                elapsed_ms=(time.perf_counter() - t0) * 1000,
            )
            raise
        elapsed_ms = (time.perf_counter() - t0) * 1000
        verification = result.get("verification", {})
        run_log.add(
            batch_id=task.get("batch_id", ""), task_id=tid,
            source_ref=task.get("source_ref", ""),
            customer_type=task.get("customer_type", "未知"),
            trigger="auto", engine=engine_name,
            part_number=result.get("part_number", ""),
            verdict=verification.get("verdict", ""),
            decision=result.get("decision", ""),
            confidence=result.get("confidence", 0.0),
            elapsed_ms=elapsed_ms, ok=True,
        )
        results[tid] = result
        store.finish(tid, "done", result["part_number"])

    report = await sched.run(handler)
    return {
        "batch_id": bid,
        "processed": report.processed, "failed": report.failed,
        "retried": report.retried, "skipped": report.skipped,
        "details": report.details[:20],
        "results": results,
        "stats": store.stats(bid),
    }
