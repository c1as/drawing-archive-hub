"""PDF 支持：把 PDF 字节流逐页渲染为图片，供 OCR 引擎识别。

依赖 pypdfium2（自带 PDFium 二进制的 wheel，目标机零系统依赖）。
渲染基准固定 200 DPI，dpi 参数的缩放仍由引擎统一处理，避免二次放大。
"""
from __future__ import annotations

from PIL import Image

from .errors import BadRequest, PayloadTooLarge

PDF_MAGIC = b"%PDF-"


def is_pdf(data: bytes) -> bool:
    """按文件头判断是否为 PDF（不信任上传的 content-type）。"""
    return data.startswith(PDF_MAGIC)


def render_pages(data: bytes, max_pages: int) -> list[Image.Image]:
    """把 PDF 渲染为图片列表；空 PDF / 超页数上限均给出明确的中文错误。"""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise BadRequest(
            "PDF 渲染组件未安装，请联系管理员运行一键安装.bat",
            {"hint": "pypdfium2 未安装"},
        ) from exc

    try:
        with pdfium.PdfDocument(data) as doc:
            count = len(doc)
            if count == 0:
                raise BadRequest("PDF 文件没有可识别的页面")
            if count > max_pages:
                raise PayloadTooLarge(
                    f"PDF 共 {count} 页，超过 {max_pages} 页上限",
                    {"pages": count, "max_pages": max_pages},
                )
            # 200 DPI 基准：与 stub/paddle 引擎的 dpi 缩放语义保持一致
            scale = 200 / 72
            pages: list[Image.Image] = []
            for i in range(count):
                bitmap = doc[i].render(scale=scale)
                pages.append(bitmap.to_pil().convert("RGB"))
            return pages
    except (BadRequest, PayloadTooLarge):
        raise
    except Exception as exc:
        raise BadRequest(
            "PDF 文件无法解析，请确认文件未损坏且未加密",
            {"reason": type(exc).__name__},
        ) from exc
