"""OCR 服务主入口：FastAPI，默认端口 8811（OCR_PORT 可覆盖），契约对齐 /health /ocr /warmup。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
import sys

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response

from . import errors
from .archive_file_api import (
    open_pdf as archive_open_pdf, review_thumbnail as archive_review_thumbnail,
    thumbnail as archive_thumbnail,
)
from .batch_api import progress as batch_progress
from .config import settings
from .dashboard_api import (
    archive_docs as dashboard_archive_docs, overview as dashboard_overview,
    runs_endpoint as dashboard_runs,
)
from .engines import build_engine
from .flow_api import get_definition as flow_get, reset_definition as flow_reset, save_definition as flow_save
from .library_api import (
    LibraryCreateRequest, LibrarySourceRequest,
    add_library, add_library_source, libraries_tree, remove_library, remove_library_source,
)
from .ingest_api import KIND_LABELS, KINDS, SOURCE_TYPES, IngestScanRequest, scan_source
from .models import OcrOptions, OcrResult
from .ops_api import BackupRequest, run_backup, snapshot as ops_snapshot
from .quality_api import QualitySampleRequest, add_sample, report as quality_report
from .workflow_api import (
    DispatchRequest, SourceSaveRequest, dispatch, remove_source,
    run_tasks, save_source, sources_list, tasks_snapshot,
)
from .review_api import (
    ReviewClaimRequest, ReviewResolveRequest, claim, export_list,
    queue_snapshot, resolve,
)
from .system_api import status as system_status
from .single_pdf_api import auto_archive as pdf_auto_archive
from .pdf import is_pdf, render_pages

# 图号核验器：OCR 完成后自动扫描识别文本复核图号（格式/候选一致性/来源交叉）
_VERIFIER_SYS = Path(__file__).resolve().parents[2] / "src"
if str(_VERIFIER_SYS) not in sys.path:
    sys.path.insert(0, str(_VERIFIER_SYS))
from mod_recognition import DrawingNumberVerifier  # noqa: E402

errors.setup_logging(settings.log_level)
engine = build_engine(settings.engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    errors.log.info("OCR service starting engine=%s port=%s", settings.engine, settings.port)
    yield
    await engine.close()
    errors.log.info("OCR service shutdown complete")


app = FastAPI(title="图纸识别归档中枢 · OCR 服务", version="1.0.0", lifespan=lifespan)
# 同源访问界面时无需 CORS；此处放行本地常见来源，便于 file:// 直开或其它本地端口调试。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5000", "http://127.0.0.1:5000",
        "http://localhost:8811", "http://127.0.0.1:8811",
        f"http://localhost:{settings.port}", f"http://127.0.0.1:{settings.port}",
        "null",  # file:// 本地直开时 Origin 为 null
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.middleware("http")(errors.bind_request_id)
app.add_exception_handler(errors.AppError, errors.app_error_handler)
app.add_exception_handler(Exception, errors.unhandled_handler)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index():
    """根路径：优先返回交互工作台界面（同源可用），缺失时回退到内嵌落地页。"""
    ui = Path(__file__).resolve().parents[1] / "界面.html"
    if ui.is_file():
        html = ui.read_text(encoding="utf-8")
        marker = f"<script>window.__OCR_SERVICE_PORT__={settings.port};</script>"
        html = html.replace("<head>", "<head>" + marker, 1)
        return HTMLResponse(html)
    return _fallback_index_html()


def _fallback_index_html() -> str:
    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>图纸识别归档中枢 · OCR 服务</title>
<style>
body{font-family:"Microsoft YaHei",sans-serif;background:#fdf6ec;color:#3d3226;margin:0;padding:48px 24px}
.box{max-width:720px;margin:0 auto;background:#fff;border:1px solid #e8d9c5;border-radius:10px;padding:32px 36px;box-shadow:0 4px 16px rgba(120,80,40,.08)}
h1{margin:0 0 6px;font-size:24px;color:#8a5a2b}
.sub{color:#9c8b76;margin-bottom:24px;font-size:14px}
a{display:block;padding:12px 16px;margin:8px 0;background:#fff8ef;border:1px solid #f0dfc8;border-radius:6px;color:#7a4e22;text-decoration:none}
a:hover{background:#f9ead4;border-color:#d9b98f}
code{background:#f5eee3;padding:2px 6px;border-radius:3px;font-size:13px}
.hint{margin-top:22px;font-size:13px;color:#a08d75;line-height:1.7}
</style></head><body><div class="box">
<h1>图纸识别归档中枢 · OCR 服务</h1>
<div class="sub">服务运行中 · 端口 8811 · 引擎状态见 <a href="/health" style="display:inline;padding:0;margin:0;background:none;border:none">/health</a></div>
<a href="/docs">📘 Swagger 交互文档（可在线试 /ocr 接口）→ /docs</a>
<a href="/health">❤️ 健康检查 → /health</a>
<a href="/ready">✅ 就绪探针 → /ready</a>
<a href="/redoc">📄 ReDoc 文档 → /redoc</a>
<div class="hint">识别接口：<code>POST /ocr</code>（上传图片/PDF）· <code>POST /warmup</code>（预热引擎）<br>
交互工作台：把 <code>界面.html</code> 放在服务目录后，访问根路径即可使用。<br>
默认引擎为 stub（固定样本）；切换真识别需在 <code>启动服务.bat</code> 中设置 <code>OCR_ENGINE=paddle</code>。</div>
</div></body></html>"""
    return html.replace("端口 8811", f"端口 {settings.port}")


@app.get("/api/ingest/sources", include_in_schema=False)
async def ingest_sources():
    """数据接入页元数据：三类来源与任务类型选项。"""
    return {
        "kinds": [{"value": k, "label": KIND_LABELS[k]} for k in KINDS],
        "source_types": list(SOURCE_TYPES),
        "readonly": True,
    }


@app.post("/api/ingest/scan", include_in_schema=False)
async def ingest_scan(req: IngestScanRequest):
    """三类来源只读扫描，返回五类盘点结果（业务错误在 errors 字段）。"""
    return await scan_source(req)


@app.get("/api/ingest/saved", include_in_schema=False)
async def ingest_saved():
    """已保存来源列表（路径持久化，刷新页面不丢）。"""
    return sources_list()


@app.post("/api/ingest/saved", include_in_schema=False)
async def ingest_save_source(req: SourceSaveRequest):
    """保存一个来源路径到 SQLite（源目录仍全程只读）。"""
    return save_source(req)


@app.delete("/api/ingest/saved/{source_id}", include_in_schema=False)
async def ingest_remove_source(source_id: int):
    return {"removed": remove_source(source_id), "id": source_id}


@app.post("/api/ingest/dispatch", include_in_schema=False)
async def ingest_dispatch(req: DispatchRequest):
    """扫描→PDF自动归口→建识别任务；返回批次与任务清单。"""
    return await dispatch(req)


@app.get("/api/scheduler/tasks", include_in_schema=False)
async def scheduler_tasks(batch_id: str | None = None, status: str | None = None):
    """任务队列快照（真实 SQLite 任务，按状态筛选）。"""
    return tasks_snapshot(batch_id, status)


@app.post("/api/scheduler/run", include_in_schema=False)
async def scheduler_run(batch_id: str | None = None, limit: int = 50):
    """执行待处理任务：真 OCR → 图号核验 → 自动归档。"""
    return await run_tasks(batch_id, limit)


@app.get("/api/review/queue", include_in_schema=False)
async def review_queue(batch_id: str | None = None, status: str | None = None,
                       category: str | None = None):
    """确认看板：按批次/状态/类别筛选队列条目与统计。"""
    return queue_snapshot(batch_id, status, category)


@app.post("/api/review/claim", include_in_schema=False)
async def review_claim(req: ReviewClaimRequest):
    """领取条目：pending → claimed。"""
    return claim(req)


@app.post("/api/review/resolve", include_in_schema=False)
async def review_resolve(req: ReviewResolveRequest):
    """办结/驳回条目：pending|claimed → resolved|rejected。"""
    return resolve(req)


@app.get("/api/review/export", include_in_schema=False)
async def review_export(fmt: str = "csv", batch_id: str | None = None,
                        status: str | None = None, category: str | None = None):
    """导出确认清单（CSV / JSON），以附件形式下载。"""
    data, media_type = export_list(
        fmt, batch_id=batch_id, status=status, category=category
    )
    filename = f"review_export.{fmt}"
    return Response(
        content=data, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/quality/report", include_in_schema=False)
async def quality_metrics(batch_id: str | None = None, customer_type: str | None = None,
                          truth: str | None = None):
    """质量报告：召回率/误判率/精度/混淆矩阵，可按批次或客户类型筛选。"""
    return quality_report(batch_id, customer_type, truth)


@app.post("/api/quality/samples", include_in_schema=False)
async def quality_add_sample(req: QualitySampleRequest):
    """录入一条人工标注样本（真值 + 系统判定）。"""
    return add_sample(req)


@app.get("/api/batches/progress", include_in_schema=False)
async def batch_progress_endpoint(batch_id: str | None = None):
    """批次进度看板：SchedulerService 落库的真实进度（无数据显示空态）。"""
    return batch_progress(batch_id)


@app.get("/api/dashboard/overview", include_in_schema=False)
async def dashboard_overview_endpoint():
    """总览看板聚合：KPI / 最近归档 / OCR 自动运行痕迹全部来自真实 SQLite。"""
    return dashboard_overview()


@app.get("/api/archive/docs", include_in_schema=False)
async def archive_docs_endpoint(keyword: str = "", limit: int = 60):
    """图纸资产库：只读正式归档索引，支持图号/客户/批次检索。"""
    return dashboard_archive_docs(keyword, limit)


@app.get("/api/archive/thumbnail", include_in_schema=False)
async def archive_thumbnail_endpoint(ref: str = ""):
    """正式归档 PDF 首页缩略图（PNG），只接受索引 rel_path。"""
    return archive_thumbnail(ref)


@app.get("/api/archive/file", include_in_schema=False)
async def archive_file_endpoint(ref: str = ""):
    """正式归档 PDF 内联打开，路径限制在 formal 归档根内。"""
    return archive_open_pdf(ref)


@app.get("/api/review/thumbnail", include_in_schema=False)
async def review_thumbnail_endpoint(item_id: int, full: bool = False):
    """人工确认项图纸缩略图（full=1 放大），只取队列登记过的 PDF。"""
    return archive_review_thumbnail(item_id, full)


@app.get("/api/flow/definition", include_in_schema=False)
async def flow_definition_endpoint():
    """总体流程定义：未保存时返回文档默认版。"""
    return flow_get()


@app.put("/api/flow/definition", include_in_schema=False)
async def flow_definition_save_endpoint(body: dict):
    """保存流程编辑器提交的定义（校验节点与分支引用）。"""
    return flow_save(body)


@app.post("/api/flow/reset", include_in_schema=False)
async def flow_definition_reset_endpoint():
    """恢复用户文档中的默认流程定义。"""
    return flow_reset()


@app.get("/api/ops/runs", include_in_schema=False)
async def ops_runs_endpoint(limit: int = 20, batch_id: str | None = None,
                            trigger: str | None = None):
    """OCR 运行痕迹：每次识别/调度执行的真实记录与统计。"""
    return dashboard_runs(limit, batch_id, trigger)


@app.get("/api/system/status", include_in_schema=False)
async def system_status_endpoint():
    """系统实况：配置/队列/限速/API访问/最近痕迹/来源，全部真实运行时数据。"""
    return system_status()


@app.post("/api/pdf/auto-archive", include_in_schema=False)
async def pdf_auto_archive_endpoint(
    image: UploadFile = File(..., description="待归口的 PDF（单页直接入库，多页拆页逐页判定）"),
    batch_id: str = Form(""),
    min_confidence: float = Form(0.5),
):
    """单 PDF 自动归口：逐页识别图号→参考库格式判定→命中归档、其余丢弃。"""
    return await pdf_auto_archive(image, batch_id, min_confidence)


@app.get("/api/pdf/reference", include_in_schema=False)
async def pdf_reference_endpoint():
    """图号参考库统计（客户 CSV，真实数据）。"""
    from mod_ingest import get_reference
    return get_reference().stats()


@app.get("/api/ingest/libraries", include_in_schema=False)
async def ingest_libraries():
    """客户库树：每个客户库 → 库下多个真实来源地址。"""
    return libraries_tree()


@app.post("/api/ingest/libraries", include_in_schema=False)
async def ingest_add_library(req: LibraryCreateRequest):
    return add_library(req)


@app.delete("/api/ingest/libraries/{library_id}", include_in_schema=False)
async def ingest_remove_library(library_id: int):
    return remove_library(library_id)


@app.post("/api/ingest/libraries/{library_id}/sources", include_in_schema=False)
async def ingest_add_library_source(library_id: int, req: LibrarySourceRequest):
    return add_library_source(library_id, req)


@app.delete("/api/ingest/library-sources/{source_id}", include_in_schema=False)
async def ingest_remove_library_source(source_id: int):
    return remove_library_source(source_id)


@app.get("/api/ops/snapshot", include_in_schema=False)
async def ops_status(archive_root: str | None = None):
    """运维快照：容量监控 + 备份状态 + 告警（只读）。"""
    return ops_snapshot(archive_root)


@app.post("/api/ops/backup", include_in_schema=False)
async def ops_backup(req: BackupRequest):
    """显式触发一次增量备份（不自动删除任何文件）。"""
    return run_backup(req)


@app.get("/health")
async def health():
    """存活 + 引擎状态聚合（对齐界面预览的 8811/health）。"""
    return {"status": "ok", "service": "ocr", "engine": engine.health()}


@app.get("/ready")
async def ready():
    """就绪探针：引擎是否可用。"""
    h = engine.health()
    return {"ready": h.get("model_loaded", False), "engine": h}


@app.post("/warmup")
async def warmup():
    """预热引擎（真引擎加载模型，桩引擎空操作）。"""
    await engine.warmup()
    return {"warmed": True, "engine": settings.engine}


@app.post("/ocr", response_model=OcrResult)
async def ocr(
    image: UploadFile = File(..., description="待识别的 PDF 图纸（逐页识别）"),
    dpi: int = Form(settings.dpi_default, ge=72, le=600),
    preprocess: bool = Form(settings.preprocess_default),
    allow_image: bool = Form(False, description="显式开启才接受图片（默认仅 PDF）"),
):
    """识别 PDF 图纸（默认）：逐页渲染→识别→自动扫描并核验图纸号。

    图片入口默认关闭（V1 验收：本系统只识别 PDF）；需要诊断图片时显式传
    allow_image=true 或环境变量 OCR_ALLOW_IMAGE=true。
    """
    data = await image.read()
    if not data:
        raise errors.BadRequest("文件内容为空")
    if len(data) > settings.max_image_mb * 1024 * 1024:
        raise errors.PayloadTooLarge(f"文件超过 {settings.max_image_mb}MB 上限")

    options = OcrOptions(dpi=dpi, preprocess=preprocess)
    filename = image.filename or ""
    verifier = DrawingNumberVerifier()
    source_ref = filename

    if is_pdf(data):
        images = render_pages(data, settings.max_pdf_pages)
        results = [await engine.recognize(_to_bytes(img), options) for img in images]
        result = _merge_pages(results)
        # 自动扫描图纸号：逐页核验 + 跨页一致性
        page_reports = [
            verifier.verify_result(r, f"{filename}#p{i}")
            for i, r in enumerate(results, start=1)
        ]
        verification = verifier.verify_pages(page_reports)
        if settings.extension_data:
            result.extension_data = {
                **(result.extension_data or {}),
                "source_type": "pdf",
                "pages": len(results),
                "verification": verification.to_dict(),
            }
    else:
        if not (settings.allow_image or allow_image):
            raise errors.BadRequest(
                "本系统仅识别 PDF 图纸：请上传 PDF 文件",
                {"hint": "扫描入口也只纳入 PDF；图片入口需显式 allow_image=true"},
            )
        if not _is_image(data):
            raise errors.BadRequest(
                "仅支持图片（PNG/JPG/BMP/TIFF）或 PDF 文件",
                {"hint": "请上传真正的图纸图片或 PDF"},
            )
        result = await engine.recognize(data, options)
        verification = verifier.verify_result(result, source_ref)
        if settings.extension_data:
            result.extension_data = {
                **(result.extension_data or {}),
                "source_type": "image",
                "pages": 1,
                "verification": verification.to_dict(),
            }

    if not settings.extension_data:
        result.extension_data = None

    # OCR 运行痕迹：工作台每次识别也落库（trigger=manual），与自动调度执行一并可监控
    try:
        from .workflow_api import DEFAULT_DB as _WF_DB
        from mod_ops import RunLogStore
        _verify = (result.extension_data or {}).get("verification", {}) if result.extension_data else {}
        RunLogStore(os.path.join(os.path.dirname(os.path.abspath(_WF_DB)), "ops.db")).add(
            source_ref=filename, trigger="manual", engine=settings.engine,
            part_number="", verdict=_verify.get("verdict", ""),
            confidence=result.confidence, pages=getattr(result, "pages", 1) or 1,
        )
    except Exception:  # 痕迹落库失败不影响识别结果
        pass
    return result


def _is_image(data: bytes) -> bool:
    """按文件头判断常见图片格式，避免把任意字节流交给 PIL 导致 500。"""
    signatures = (
        b"\x89PNG\r\n\x1a\n",  # PNG
        b"\xff\xd8\xff",        # JPEG
        b"BM",                   # BMP
        b"II*\x00", b"MM\x00*",  # TIFF
        b"GIF87a", b"GIF89a",    # GIF
        b"RIFF",                 # WEBP
    )
    return any(data.startswith(sig) for sig in signatures)


def _to_bytes(img) -> bytes:
    """把渲染后的 PIL 图片转回 PNG 字节流，交给现有引擎接口（无需改引擎契约）。"""
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _merge_pages(results: list[OcrResult]) -> OcrResult:
    """合并多页识别结果：文本按页换行拼接，boxes 标注页码，置信度取均值。"""
    if not results:
        raise errors.BadRequest("没有可识别的页面")
    first = results[0]
    texts: list[str] = []
    boxes = []
    for page_no, res in enumerate(results, start=1):
        if res.text:
            texts.append(res.text)
        for box in res.boxes:
            box.page = page_no
            boxes.append(box)
    confs = [r.confidence for r in results]
    return OcrResult(
        text="\n".join(texts),
        boxes=boxes,
        confidence=sum(confs) / len(confs) if confs else 0.0,
        engine=first.engine,
        pages=len(results),
        extension_data={"lines": len(boxes)},
    )
