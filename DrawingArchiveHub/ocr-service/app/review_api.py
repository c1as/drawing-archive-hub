"""人工确认看板桥接：把 ReviewQueue 暴露给本地工作台前端。

只读/写操作均指向服务本地 SQLite（默认 data/review_queue.db），
不改冻结的 ReviewSink.submit 签名；claim/resolve/export 为模块内部能力。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_archive import ReviewQueue  # noqa: E402

from .errors import BadRequest  # noqa: E402

DEFAULT_DB = os.environ.get("REVIEW_DB", "data/review_queue.db")
CATEGORIES = ("version_conflict", "low_confidence", "invalid_pdf", "unassigned", "other")
CATEGORY_LABELS = {
    "version_conflict": "版本候选", "low_confidence": "低置信识别",
    "invalid_pdf": "PDF 无效", "unassigned": "未归口", "other": "其它异常",
}
STATUSES = ("pending", "claimed", "resolved", "rejected")


def get_queue() -> ReviewQueue:
    return ReviewQueue(DEFAULT_DB)


class ReviewClaimRequest(BaseModel):
    id: int = Field(..., gt=0)
    actor: str = Field("web", min_length=1)


class ReviewResolveRequest(BaseModel):
    id: int = Field(..., gt=0)
    decision: str = Field("resolved", description="resolved / rejected")
    actor: str = Field("web", min_length=1)
    note: str = ""


def validate_resolve(req: ReviewResolveRequest) -> None:
    if req.decision not in ("resolved", "rejected"):
        raise BadRequest(f"未知处理决定 {req.decision!r}", {"supported": ["resolved", "rejected"]})


def queue_snapshot(batch_id: str | None = None, status: str | None = None,
                   category: str | None = None) -> dict:
    """列表 + 统计 + 选项元数据，一次请求拿齐看板所需数据。"""
    for name, value in (("status", status), ("category", category)):
        allowed = STATUSES if name == "status" else CATEGORIES
        if value and value not in allowed:
            raise BadRequest(f"未知{name}筛选值 {value!r}", {"supported": list(allowed)})
    q = get_queue()
    return {
        "items": q.query(batch_id=batch_id, status=status, category=category),
        "stats": q.stats(),
        "options": {
            "statuses": [{"value": s, "label": s} for s in STATUSES],
            "categories": [{"value": c, "label": CATEGORY_LABELS[c]} for c in CATEGORIES],
        },
        "db": q.path,
    }


def claim(req: ReviewClaimRequest) -> dict:
    ok = get_queue().claim(req.id, req.actor)
    if not ok:
        raise BadRequest("条目不存在或已被领取", {"id": req.id})
    return {"id": req.id, "status": "claimed", "actor": req.actor}


def resolve(req: ReviewResolveRequest) -> dict:
    validate_resolve(req)
    ok = get_queue().resolve(req.id, req.decision, req.actor, req.note)
    if not ok:
        raise BadRequest("条目不存在或已办结", {"id": req.id})
    return {"id": req.id, "status": req.decision, "actor": req.actor}


def export_list(fmt: str = "csv", **filters) -> tuple[bytes, str]:
    """导出清单：返回 (字节, 媒体类型)，由端点包装成下载响应。"""
    if fmt not in ("csv", "json"):
        raise BadRequest(f"未知导出格式 {fmt!r}", {"supported": ["csv", "json"]})
    q = get_queue()
    path = os.path.join(os.path.dirname(q.path), f"review_export.{fmt}")
    count = q.export(path, fmt=fmt, **filters)
    data = Path(path).read_bytes()
    os.remove(path)
    return data, "text/csv; charset=utf-8" if fmt == "csv" else "application/json"
