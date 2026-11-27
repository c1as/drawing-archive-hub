"""结构化审计字段：识别链路的可查询字段统一落在 AuditRecord.extension_data。

冻结契约（21 接口）不新增字段、不改签名；识别过程的 trace / 阶段 / Provider /
耗时 / 结果全部写入 extension_data["recognition"]，JSONL 与 SQLite sink 均可持久化。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from arch_contracts import AuditRecord

RECOGNITION_KEY = "recognition"
FIELDS_SCHEMA = "recognition/audit/v1"

STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_EXCEPTION = "exception"


def _iso(value: datetime | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(timespec="milliseconds")
    return str(value)


def build_recognition_fields(
    *,
    source_ref: str = "",
    page_index: int = 0,
    trace_id: str = "",
    started_at: datetime | str | None = None,
    finished_at: datetime | str | None = None,
    duration_ms: float = 0.0,
    providers: dict[str, str] | None = None,
    stages: list[dict[str, Any]] | None = None,
    recognized_part: str = "",
    confidence: float = 0.0,
    errors: list[str] | None = None,
    image_bytes: int = 0,
    status: str | None = None,
) -> dict[str, Any]:
    """构造识别审计结构化字段（纯函数，无副作用）。"""
    errs = list(errors or [])
    if status is None:
        status = STATUS_SUCCESS if recognized_part and not errs else STATUS_FAILED
    return {
        "schema": FIELDS_SCHEMA,
        "trace_id": trace_id,
        "source_ref": source_ref,
        "page_index": page_index,
        "status": status,
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "duration_ms": round(float(duration_ms), 3),
        "providers": dict(providers or {}),
        "stages": list(stages or []),
        "recognized_part": recognized_part,
        "confidence": round(float(confidence), 6),
        "errors": errs,
        "image_bytes": int(image_bytes),
    }


def recognition_summary(fields: dict[str, Any]) -> str:
    """人类可读摘要，写入 AuditRecord.detail。"""
    return (
        f"status={fields.get('status', '')} "
        f"part={fields.get('recognized_part') or '-'} "
        f"conf={float(fields.get('confidence', 0.0)):.2f} "
        f"stages={len(fields.get('stages') or [])} "
        f"duration_ms={float(fields.get('duration_ms', 0.0)):.1f}"
    )


def extract_recognition_fields(record: AuditRecord) -> dict[str, Any]:
    """从审计记录读回结构化字段；非识别事件返回空字典。"""
    ext = record.extension_data or {}
    value = ext.get(RECOGNITION_KEY) if isinstance(ext, dict) else None
    return dict(value) if isinstance(value, dict) else {}
