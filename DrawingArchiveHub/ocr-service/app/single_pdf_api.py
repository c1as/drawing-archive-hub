"""单 PDF 自动归口入库：单页直接识别归档；多页拆成单页 PDF 逐页识别，
命中图号参考格式的页归档进资产库，其余丢弃。

链路（全部真实）：
1. pypdfium2 打开 PDF，逐页渲染为图片（多页即"拆成单页"）；
2. 每页渲染为单页 PDF 后发本机 /ocr → 真引擎；候选经 DrawingNumberVerifier 核验；
3. 候选图号到 PartNumberReference（客户 CSV 图号库）做格式判定：
   命中（exact/skeleton/prefix）→ 保留；否则丢弃（记录原因）；
4. 保留页以单页 PDF 落盘，经 ArchiveService(layout=True) 写进 formal 资产库 + 归档索引；
5. 每页写 RunLogStore 痕迹（trigger=auto，含图号/核验/命中/取舍）。

不动冻结契约：这是 OCR 服务新增端点（默认端口 8811，可由 OCR_PORT 覆盖），21 接口签名不变。
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import File, Form, UploadFile

from .config import settings

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from PIL import Image  # noqa: E402
from arch_contracts import OcrResult, PageContext, PartNumber, RecognizedDrawing  # noqa: E402

from mod_archive import ArchiveIndex, ArchiveService, ReviewQueue  # noqa: E402
from mod_ingest import get_reference  # noqa: E402
from mod_ops import RunLogStore  # noqa: E402
from mod_recognition import DrawingNumberVerifier  # noqa: E402
from mod_recognition.providers.parser import evaluate_text  # noqa: E402

from .errors import BadRequest  # noqa: E402
from .pdf import PDF_MAGIC  # noqa: E402
from .workflow_api import DEFAULT_ARCHIVE, DEFAULT_DB, DEFAULT_RATE  # noqa: E402

MAX_AUTO_PAGES = int(os.environ.get("PDF_AUTO_MAX_PAGES", "50"))
PDF_MB_LIMIT = int(os.environ.get("PDF_AUTO_MAX_MB", "40"))


def _db_dir() -> str:
    return os.path.dirname(DEFAULT_DB) or "."


def _new_batch_id() -> str:
    return "AUTO-" + datetime.now().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:4].upper()


def _render_pages(data: bytes) -> list[Image.Image]:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise BadRequest("PDF 渲染组件缺失（pypdfium2 未安装）") from exc
    try:
        with pdfium.PdfDocument(data) as doc:
            count = len(doc)
            if count == 0:
                raise BadRequest("PDF 没有可识别的页面")
            if count > MAX_AUTO_PAGES:
                raise BadRequest(
                    f"PDF 共 {count} 页，超过自动归口上限 {MAX_AUTO_PAGES} 页",
                    {"pages": count, "max_pages": MAX_AUTO_PAGES},
                )
            return [doc[i].render(scale=200 / 72).to_pil().convert("RGB") for i in range(count)]
    except BadRequest:
        raise
    except Exception as exc:
        raise BadRequest("PDF 无法解析，请确认文件未损坏且未加密",
                         {"reason": type(exc).__name__}) from exc


def _image_to_pdf(img: Image.Image) -> bytes:
    """把单页渲染图存成单页 PDF（拆分后的独立 PDF 页）。"""
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=200.0)
    return buf.getvalue()


async def _ocr_pdf(pdf_bytes: bytes, filename: str) -> dict:
    """把单页 PDF 发给本机 /ocr 做真识别（复用已验证的 PDF-only 链路）。

    自调用必须放 to_thread，否则单 worker 事件循环被自身请求占满导致假死。
    """
    boundary = "----dahAuto" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + pdf_bytes + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="dpi"\r\n\r\n200\r\n'
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="preprocess"\r\n\r\ntrue\r\n'
        f"--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(
        f"{settings.local_base_url}/ocr", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )

    def _call() -> dict:
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"OCR HTTP {exc.code}: {detail}") from exc

    return await asyncio.to_thread(_call)


async def auto_archive(
    image: UploadFile, batch_id: str = Form(""), min_confidence: float = Form(0.5),
) -> dict:
    """上传 PDF → 逐页识别 → 图号参考库判定 → 保留页归档、丢弃非图纸页。"""
    data = await image.read()
    if not data:
        raise BadRequest("文件内容为空")
    if not data.startswith(PDF_MAGIC):
        raise BadRequest("本接口仅接受 PDF 文件", {"hint": "按文件头校验，非 PDF 已拒绝"})
    if len(data) > PDF_MB_LIMIT * 1024 * 1024:
        raise BadRequest(f"PDF 超过 {PDF_MB_LIMIT}MB 上限")

    filename = image.filename or "upload.pdf"
    bid = batch_id.strip() or _new_batch_id()
    pages_img = _render_pages(data)
    reference = get_reference()
    verifier = DrawingNumberVerifier()

    run_log = RunLogStore(os.path.join(_db_dir(), "ops.db"))
    archiver = ArchiveService(
        DEFAULT_ARCHIVE, validate_pdf=True,
        index=ArchiveIndex(os.path.join(_db_dir(), "archive_index.db")),
        review_sink=ReviewQueue(os.path.join(_db_dir(), "review_queue.db")),
        batch_id=bid, layout=True,
    )

    details: list[dict] = []
    kept = 0
    discarded = 0
    for idx, img in enumerate(pages_img, start=1):
        t0 = datetime.now()
        source_ref = f"{filename}#p{idx}"
        page_report: dict = {
            "page": idx, "part_number": "", "verdict": "", "format_hit": False,
            "match_mode": "", "decision": "discarded", "archive_path": "",
            "reason": "", "candidates": [],
        }
        try:
            # 每页先渲染为独立单页 PDF，再发本机 /ocr 做真识别（PDF-only 链路）
            single_pdf = await asyncio.to_thread(_image_to_pdf, img)
            ocr_payload = await _ocr_pdf(single_pdf, f"page_{idx}.pdf")
            text = ocr_payload.get("text") or ""
            confidence = float(ocr_payload.get("confidence") or 0.0)
            ext = ocr_payload.get("extension_data") or {}
            page_report["verdict"] = (ext.get("verification") or {}).get("verdict", "")

            ev = evaluate_text(text, confidence)
            candidates = list(ev.candidates) if ev else []
            value = (ev.value if ev else "")
            page_report["candidates"] = candidates[:8]

            # 参考库判定：图号是否符合客户 CSV 命名格式
            match = reference.match(value) if value else None
            page_report["part_number"] = match.normalized if match else ""
            page_report["match_mode"] = match.mode if match else "none"
            page_report["format_hit"] = bool(match and match.hit)

            # 图号核验（格式/候选一致性），与 /ocr 同口径
            ocr_result = OcrResult(text=text, confidence=confidence, engine="pipeline")
            verification = verifier.verify_result(ocr_result, source_ref)
            page_report["verdict"] = verification.verdict

            # 判定：参考库「精确命中」本身是最强证据（客户 CSV 真实图号），
            # OCR 的其它候选多为 T/I、0/O 等字形噪声，不因多候选否定精确命中。
            # 仅弱命中（skeleton/prefix）且需复核，或置信度过低，才丢弃转人工。
            strong_exact = bool(match and match.mode == "exact")
            if not match or not match.hit:
                page_report["reason"] = "图号未命中参考库命名格式（非图纸页，丢弃）"
            elif verification.verdict == "rejected":
                page_report["reason"] = "图号核验未通过（rejected，丢弃）"
            elif (verification.verdict == "needs_review" and not strong_exact) \
                    or (confidence < min_confidence and not strong_exact):
                page_report["reason"] = "图号弱命中且需人工复核（不自动归档，丢弃）"
            else:
                # 命中且核验通过 → 以单页 PDF 归档进 formal 资产库
                drawing = RecognizedDrawing(
                    part_number=PartNumber(
                        value=match.normalized, confidence=confidence,
                        raw_text=match.normalized,
                    ),
                    page=PageContext(image=single_pdf, source_ref=source_ref,
                                     page_index=idx - 1),
                    full_text=text[:4000], engine="pipeline",
                    extension_data={
                        "customer_type": "自动归口", "batch_id": bid,
                        "needs_review": False, "match_mode": match.mode,
                        "verification": verification.to_dict(),
                        "rasterized": True,
                    },
                )
                decision = await archiver.archive(drawing, single_pdf)
                kind = decision.kind.value if hasattr(decision.kind, "value") else str(decision.kind)
                if kind == "archive":
                    page_report["decision"] = "kept_archived"
                    page_report["archive_path"] = archiver.layout.formal_path(
                        archiver.naming.name(drawing)
                    )
                    kept += 1
                elif kind == "duplicate":
                    page_report["decision"] = "duplicate"
                    page_report["reason"] = "同图号同内容已归档（不覆盖）"
                else:
                    page_report["decision"] = "review"
                    page_report["reason"] = "版本策略转人工确认"
            if page_report["decision"] == "discarded":
                discarded += 1
        except Exception as exc:
            page_report["reason"] = f"处理异常：{type(exc).__name__}: {exc}"

        elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
        details.append(page_report)
        # 每页真实痕迹
        try:
            run_log.add(
                batch_id=bid, source_ref=source_ref, trigger="auto",
                engine=os.environ.get("OCR_ENGINE", "paddle"),
                part_number=page_report["part_number"],
                verdict=page_report["verdict"], ok=(page_report["decision"] == "kept_archived"),
                elapsed_ms=elapsed_ms,
                error=page_report["reason"],
            )
        except Exception:
            pass

    return {
        "batch_id": bid,
        "source": filename,
        "pages": len(pages_img),
        "kept": kept,
        "discarded": discarded,
        "reference": reference.stats(),
        "details": details,
        "archive_root": os.path.abspath(DEFAULT_ARCHIVE),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "note": "多页已逐页渲染为单页 PDF 后识别；命中图号参考格式的页归档，其余丢弃。拆分页为光栅化 PDF。",
    }
