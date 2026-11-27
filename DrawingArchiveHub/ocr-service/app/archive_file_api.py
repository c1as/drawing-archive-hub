"""归档 / 待确认 PDF 只读预览：PNG 缩略图 + 内联打开。

正式归档仅允许 ARCHIVE_ROOT/formal 内的 rel_path；待确认项按队列记录里登记的
候选路径解析，限制在正式归档根、项目 data 目录与已保存来源目录内。
"""
from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path

from fastapi.responses import FileResponse, Response

from .errors import BadRequest

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

THUMB_MAX_PX = 900
THUMB_SCALE = 100 / 72  # 100 DPI，足够手机端看清标题栏
SMALL_MAX_PX = 180
SMALL_SCALE = 55 / 72   # 列表小图，控制移动端流量
FULL_MAX_PX = 1400
FULL_SCALE = 130 / 72   # 放大查看


def formal_root() -> Path:
    """正式归档根目录（每次调用读取环境变量，便于隔离测试）。"""
    return Path(os.environ.get("ARCHIVE_ROOT", "data/archive")).resolve() / "formal"


def _is_under(path: Path, root: Path) -> bool:
    try:
        return path.is_relative_to(root)
    except AttributeError:  # pragma: no cover
        return root in path.parents


def resolve_archived_pdf(ref: str) -> Path:
    """把索引 rel_path 解析为 formal 根下的真实 PDF，越界即拒绝。"""
    raw = (ref or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or ":" in raw or "\x00" in raw:
        raise BadRequest("归档路径无效", {"ref": ref})
    if not raw.lower().endswith(".pdf") or ".." in raw.split("/"):
        raise BadRequest("只允许访问正式归档 PDF", {"ref": ref})
    base = formal_root()
    target = (base / raw).resolve()
    if not _is_under(target, base) or not target.is_file():
        raise BadRequest("归档 PDF 不存在", {"ref": ref})
    return target


def _render(data: bytes, page_index: int, max_px: int, scale: float, label: str) -> bytes:
    """用 pypdfium2 渲染指定页，输出 PNG 字节。"""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise BadRequest("PDF 渲染组件未安装", {"hint": "pypdfium2"}) from exc
    try:
        with pdfium.PdfDocument(data) as doc:
            if len(doc) == 0:
                raise BadRequest("PDF 没有页面", {"ref": label})
            page = max(0, min(page_index, len(doc) - 1))
            image = doc[page].render(scale=scale).to_pil().convert("RGB")
        image.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    except BadRequest:
        raise
    except Exception as exc:
        raise BadRequest("PDF 无法渲染", {
            "ref": label, "reason": type(exc).__name__,
        }) from exc


def _png_response(content: bytes) -> Response:
    return Response(content=content, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=300"})


def thumbnail(ref: str) -> Response:
    """正式归档 PDF 首页缩略图，供资产库卡片直接显示。"""
    target = resolve_archived_pdf(ref)
    return _png_response(_render(target.read_bytes(), 0, THUMB_MAX_PX, THUMB_SCALE, ref))


def open_pdf(ref: str) -> FileResponse:
    """浏览器内联打开正式归档 PDF（不下载、不改写）。"""
    target = resolve_archived_pdf(ref)
    return FileResponse(
        target, media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="drawing.pdf"'},
    )


def _allowed_roots() -> list[Path]:
    roots = [formal_root().parent, (Path.cwd() / "data").resolve()]
    try:
        from mod_ingest import SourceRegistry
        db = os.environ.get("WORKFLOW_DB", "data/workflow.db")
        for src in SourceRegistry(db).list():
            path = Path(str(src.get("path") or "")).resolve()
            if path.is_dir():
                roots.append(path)
    except Exception:
        pass  # 来源注册表不可读时仍保留归档根与项目 data 目录
    return roots


def _review_pdf(item_id: int) -> tuple[Path, int]:
    """按确认项登记的路径找可预览 PDF，返回 (路径, 页码)。"""
    from mod_archive import ReviewQueue

    q = ReviewQueue(os.environ.get("REVIEW_DB", "data/review_queue.db"))
    item = q.get(item_id)
    if not item:
        raise BadRequest("确认项不存在", {"id": item_id})

    refs: list[str] = []
    for cand in item.get("candidates") or []:
        if isinstance(cand, dict) and cand.get("source_ref"):
            refs.append(str(cand["source_ref"]))
    if item.get("source_ref"):
        refs.append(str(item["source_ref"]))
    ext = item.get("extension_data") or {}
    if isinstance(ext, dict) and ext.get("source_ref"):
        refs.append(str(ext["source_ref"]))

    roots = _allowed_roots()
    formal = formal_root()
    default_page = int(item.get("page_index") or 0)
    for ref in refs:
        raw = ref.strip().replace("\\", "/")
        page = default_page
        hit = re.search(r"#p(\d+)$", raw, re.I)
        if hit:
            page = int(hit.group(1)) - 1
            raw = raw[:hit.start()]
        if not raw.lower().endswith(".pdf") or "\x00" in raw:
            continue
        candidate = Path(raw)
        if candidate.is_absolute() or ":" in raw:
            target = candidate.resolve()
            if not any(_is_under(target, root) for root in roots):
                continue
        else:
            target = (formal / raw).resolve()
            if not _is_under(target, formal):
                continue
        if target.is_file():
            return target, page
    raise BadRequest("该确认项未登记可预览的 PDF", {"id": item_id})


def review_thumbnail(item_id: int, full: bool = False) -> Response:
    """人工确认页缩略图：列表用小图，弹层放大用大图。"""
    target, page = _review_pdf(item_id)
    max_px, scale = (FULL_MAX_PX, FULL_SCALE) if full else (SMALL_MAX_PX, SMALL_SCALE)
    return _png_response(_render(target.read_bytes(), page, max_px, scale, str(target)))
