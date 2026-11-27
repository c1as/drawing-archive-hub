"""数据接入桥接：把 mod_ingest 三类来源扫描暴露给本地工作台前端。

只读约束沿用 IngestService：源目录/源站全程只读，HTTP 仅 GET 且下载到中转目录。
本模块只做参数校验与 DTO 序列化，业务实现仍在 src/mod_ingest。
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field

# 运行包 _pth 只把项目根加入 sys.path；src 下的业务模块需显式注入。
_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_ingest import IngestService, build_scanner  # noqa: E402

from .errors import BadRequest  # noqa: E402

KINDS = ("local", "smb", "http")
KIND_LABELS = {
    "local": "本地目录",
    "smb": "网络共享 (UNC)",
    "http": "HTTP 索引",
}
SOURCE_TYPES = ("新增", "旧图", "混乱资料")


class IngestScanRequest(BaseModel):
    kind: str = Field("local", description="来源类型：local / smb / http")
    path: str = Field(..., min_length=1, description="本地目录 / UNC 路径 / HTTP 索引 URL")
    source_type: str = Field("旧图", description="任务类型：新增 / 旧图 / 混乱资料")
    staging_dir: str = Field("data/http_staging", description="HTTP 来源的中转目录（仅 http 生效）")


def validate_request(req: IngestScanRequest) -> None:
    """fail-fast 校验；业务层错误（扫描失败/文件损坏）留报告 errors 里返回。"""
    if req.kind not in KINDS:
        raise BadRequest(f"未知来源类型 {req.kind!r}", {"supported": list(KINDS)})
    if req.source_type not in SOURCE_TYPES:
        raise BadRequest(f"未知任务类型 {req.source_type!r}", {"supported": list(SOURCE_TYPES)})
    if req.kind == "http":
        scheme = urlparse(req.path).scheme
        if scheme not in ("http", "https"):
            raise BadRequest("HTTP 来源必须是 http:// 或 https:// 索引 URL", {"path": req.path})
    elif req.kind == "local":
        if not Path(req.path).expanduser().is_dir():
            raise BadRequest("本地目录不存在或不是目录", {"path": req.path})
    # smb：Windows UNC 由 os.walk 直接访问；Linux 未挂载时业务层会记错误


def serialize_report(report) -> dict:
    """IngestReport -> JSON DTO（全部为 module 内部模型，不触碰冻结契约）。"""
    return {
        "source": report.source,
        "scanned_at": report.scanned_at,
        "total_files": report.total_files,
        "total_bytes": report.total_bytes,
        "duplicate_files": report.duplicate_files,
        "entries": [e.to_dict() for e in report.entries],
        "duplicates": [{"sha256": g.sha256, "paths": g.paths} for g in report.duplicates],
        "version_candidates": [c.to_dict() for c in report.version_candidates],
        "governance": report.governance.counts,
        "unassigned": report.unassigned,
        "profiles": {k: p.to_dict() for k, p in report.profiles.items()},
        "excluded": report.excluded,
        "errors": report.errors,
    }


async def scan_source(req: IngestScanRequest) -> dict:
    """执行扫描，返回五类盘点结果（错误逐项记录在 errors 字段，不抛 500）。"""
    validate_request(req)
    scanner_kwargs = {"staging_dir": req.staging_dir} if req.kind == "http" else {}
    service = IngestService(
        scanner=build_scanner(req.kind, **scanner_kwargs),
        source_type=req.source_type,
    )
    report = await service.run(req.path)
    return serialize_report(report)
