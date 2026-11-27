"""客户库管理桥接：客户库 → 多个真实来源路径（对应数据接入结构设计）。

复用 workflow_api 的 DEFAULT_DB 与来源校验，库元数据落在同一 SQLite。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_ingest import LibraryRegistry  # noqa: E402

from .errors import BadRequest  # noqa: E402
from .ingest_api import KIND_LABELS, KINDS, IngestScanRequest, SOURCE_TYPES, validate_request  # noqa: E402
from .workflow_api import DEFAULT_DB  # noqa: E402


class LibraryCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, description="客户库名（如「a客户」）")
    customer_type: str = Field("旧图", description="新增 / 旧图 / 混乱资料")
    strategy: str = Field("", description="处理策略说明")
    note: str = Field("")


class LibrarySourceRequest(BaseModel):
    kind: str = Field("local", description="local / smb / http")
    path: str = Field(..., min_length=1, description="真实来源地址")
    source_type: str = Field("旧图")
    staging_dir: str = Field("data/http_staging")
    label: str = Field("")


def registry() -> LibraryRegistry:
    return LibraryRegistry(DEFAULT_DB)


def libraries_tree() -> dict:
    return {
        "items": registry().tree(),
        "kinds": [{"value": k, "label": KIND_LABELS[k]} for k in KINDS],
        "source_types": list(SOURCE_TYPES),
        "db": os.path.abspath(DEFAULT_DB),
    }


def add_library(req: LibraryCreateRequest) -> dict:
    if req.customer_type not in SOURCE_TYPES:
        raise BadRequest(f"未知任务类型 {req.customer_type!r}", {"supported": list(SOURCE_TYPES)})
    return registry().add_library(req.name, req.customer_type, req.strategy, req.note)


def remove_library(library_id: int) -> dict:
    if not registry().remove_library(library_id):
        raise BadRequest("客户库不存在", {"id": library_id})
    return {"removed": True, "id": library_id}


def add_library_source(library_id: int, req: LibrarySourceRequest) -> dict:
    if req.kind not in KINDS:
        raise BadRequest(f"未知来源类型 {req.kind!r}", {"supported": list(KINDS)})
    if req.source_type not in SOURCE_TYPES:
        raise BadRequest(f"未知任务类型 {req.source_type!r}", {"supported": list(SOURCE_TYPES)})
    # 与已保存来源同样做 fail-fast 校验（本地目录必须存在等）
    validate_request(IngestScanRequest(
        kind=req.kind, path=req.path, source_type=req.source_type,
        staging_dir=req.staging_dir,
    ))
    try:
        return registry().add_source(
            library_id, req.kind, req.path, req.source_type, req.staging_dir, req.label
        )
    except ValueError as exc:
        raise BadRequest(str(exc), {"id": library_id}) from exc


def remove_library_source(source_id: int) -> dict:
    if not registry().remove_source(source_id):
        raise BadRequest("来源不存在", {"id": source_id})
    return {"removed": True, "id": source_id}
