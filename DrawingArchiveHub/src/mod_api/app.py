"""FastAPI 应用工厂：对外只读 API + 权限 + 访问审计 + 自检页。

安全约束（S13 完成定义）：
- 默认拒绝：未显式授权的 principal 一律 403（DenyByDefaultPolicy）。
- 只返回已归档目录内的 PDF 文件字节；路径以相对标识传入，绝不暴露物理路径。
- 每个请求经 ExternalApiAccessPolicy.allow 校验，并写入访问审计（含拒绝）。
- 只读：无任何 POST/PUT/DELETE 修改归档数据的端点。
"""
from __future__ import annotations

import os

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from arch_contracts import ExternalApiAccessPolicy

from .access_audit import AccessAuditStore
from .auth import DenyByDefaultPolicy
from .ratelimit import ApiRateLimiter


class ArchivedDoc(BaseModel):
    ref: str          # 相对标识（相对归档根），非物理路径
    part_number: str


def _safe_rel(root: str, path: str) -> str:
    """返回相对归档根的安全标识；越界则返回 None。"""
    try:
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
    except ValueError:
        return ""
    if rel.startswith("..") or os.path.isabs(rel):
        return ""
    return rel.replace(os.sep, "/")


def _scan_archived(root: str) -> list[tuple[str, str]]:
    """扫描归档目录下所有 PDF，返回 (相对标识, 零件号)。"""
    out: list[tuple[str, str]] = []
    if not os.path.isdir(root):
        return out
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.lower().endswith(".pdf"):
                full = os.path.join(dirpath, name)
                rel = _safe_rel(root, full)
                if rel:
                    out.append((rel, name.split("_")[0]))
    return sorted(out)


def create_app(
    archive_root: str = "data/archive",
    access_policy: ExternalApiAccessPolicy | None = None,
    ocr_health_url: str = "http://127.0.0.1:8811/health",
    audit_db: str | None = None,
    rate_limiter: ApiRateLimiter | None = None,
) -> FastAPI:
    """创建对外 API：默认拒绝 + 访问审计 + 仅返回归档 PDF 字节 + 可选限流。

    rate_limiter 不传则不限速（S13 既有行为不变）；传入 ApiRateLimiter 后，
    每个请求按 X-Principal（缺失时 client ip）计量，超限返回 429 + Retry-After。
    """
    policy = access_policy or DenyByDefaultPolicy()
    audit = AccessAuditStore(audit_db) if audit_db else None
    app = FastAPI(title="DrawingArchiveHub API", version="1.0.0")

    if rate_limiter is not None and rate_limiter.enabled:
        @app.middleware("http")
        async def rate_limit_middleware(request: Request, call_next):
            principal = request.headers.get("x-principal") or (
                request.client.host if request.client else "anonymous"
            )
            decision = rate_limiter.check(principal)
            if not decision.allowed:
                if audit is not None:
                    audit.record(principal, request.url.path, "rate_limited",
                                 False, 429, request.client.host if request.client else "")
                return JSONResponse(
                    status_code=429,
                    content={"detail": "rate limit exceeded"},
                    headers={"Retry-After": f"{max(1, round(decision.retry_after))}"},
                )
            response = await call_next(request)
            response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
            return response

    def _authorize(principal: str, resource: str, request: Request, action: str) -> None:
        allowed = policy.allow(principal or "anonymous", resource)
        client_ip = request.client.host if request.client else ""
        if audit is not None:
            # 实际响应码由调用方在放行后继续记录；此处先记录鉴权结果
            audit.record(principal or "anonymous", resource, action,
                         allowed, 200 if allowed else 403, client_ip)
        if not allowed:
            raise HTTPException(status_code=403, detail="access denied")

    @app.get("/healthz")
    def healthz(request: Request,
                x_principal: str | None = Header(default=None, alias="X-Principal")):
        _authorize(x_principal or "", "healthz", request, "healthz")
        import urllib.request
        ocr_ok = False
        try:
            with urllib.request.urlopen(ocr_health_url, timeout=2) as resp:
                ocr_ok = resp.status == 200
        except Exception:
            pass
        return {
            "status": "ok",
            "components": {
                "api": "ok",
                "storage": "ok" if os.path.isdir(archive_root) else "missing",
                "ocr": "ok" if ocr_ok else "unavailable",
            },
        }

    @app.get("/drawings", response_model=list[ArchivedDoc])
    def list_drawings(request: Request,
                      x_principal: str | None = Header(default=None, alias="X-Principal")):
        _authorize(x_principal or "", "drawings", request, "list")
        return [ArchivedDoc(ref=rel, part_number=pn) for rel, pn in _scan_archived(archive_root)]

    @app.get("/drawings/{ref:path}")
    def get_drawing(request: Request, ref: str,
                    x_principal: str | None = Header(default=None, alias="X-Principal")):
        _authorize(x_principal or "", f"drawings/{ref}", request, "download")
        # 仅允许相对标识：拒绝绝对路径与越界
        if os.path.isabs(ref) or ".." in ref.split("/"):
            raise HTTPException(status_code=400, detail="invalid ref")
        full = os.path.join(archive_root, ref)
        if not os.path.isfile(full) or not full.lower().endswith(".pdf"):
            raise HTTPException(status_code=404, detail="not found")
        # S13：返回已归档 PDF 的真实文件字节，响应头不带任何物理路径
        with open(full, "rb") as f:
            content = f.read()
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="{os.path.basename(ref)}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    return app
