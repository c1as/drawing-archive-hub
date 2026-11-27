"""演示：真实采购 PDF → OCR → 零件号解析 → 归档 → 审计 → 只读 API 全链路。

运行：
    ./ocr-service/runtime/python/python.exe demo_pdf_archive.py <图纸图片.png>

前置：OCR 服务以 paddle 真引擎启动（OCR_ENGINE=paddle），模型在纯英文路径。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from arch_contracts import OcrResult, Box
from mod_recognition.providers.parser import ParserReal
from mod_archive import ArchiveService
from mod_audit import AuditService
from mod_api.app import create_app
from fastapi.testclient import TestClient

OCR_URL = os.getenv("OCR_URL", "http://127.0.0.1:8811/ocr")


def call_ocr(image_path: str) -> OcrResult:
    """把图片 multipart 上传到本机 OCR 服务。"""
    import uuid

    boundary = "----demo" + uuid.uuid4().hex
    with open(image_path, "rb") as f:
        image_bytes = f.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{os.path.basename(image_path)}"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode() + image_bytes + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(OCR_URL, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode())
    return OcrResult(
        text=data["text"],
        boxes=[Box(**b) for b in data["boxes"]],
        confidence=data["confidence"],
        engine=data["engine"],
    )


async def main(image_path: str) -> None:
    print("=" * 64)
    print("图纸识别归档中枢 · 真实 PDF 全链路演示")
    print("=" * 64)

    # 1) OCR 识别
    print("\n[1/5] OCR 识别（paddle 真引擎）...")
    ocr = call_ocr(image_path)
    print(f"  引擎={ocr.engine}  置信度={ocr.confidence:.3f}  识别行数={len(ocr.boxes)}")

    # 2) 零件号解析
    print("\n[2/5] 零件号解析...")
    drawing = await ParserReal().parse(ocr)
    if not drawing:
        print("  未识别到零件号，流程终止")
        return
    pn = drawing.part_number.value
    print(f"  零件号 = {pn}")

    # 3) 归档
    print("\n[3/5] 归档决策...")
    with tempfile.TemporaryDirectory() as arch:
        audit = AuditService()
        audit.record("ingest", os.path.basename(image_path), detail="扫描归口:采购交付")
        archive = ArchiveService(arch)
        decision = await archive.archive(drawing, open(image_path, "rb").read())
        audit.record("archive", pn, detail=f"归档:{decision.kind.value}")
        print(f"  归档决策 = {decision.kind.value}")
        print(f"  归档目录内容 = {os.listdir(arch)}")

        # 4) 审计
        print("\n[4/5] 审计追溯...")
        chain = audit.report()
        print(f"  审计记录 = {chain.total} 条")

        # 5) 只读 API
        print("\n[5/5] 只读 API 查询...")
        app = create_app(archive_root=arch, ocr_health_url="http://127.0.0.1:1/health")
        client = TestClient(app)
        docs = client.get("/drawings").json()
        print(f"  GET /drawings -> {docs}")

    print("\n" + "=" * 64)
    print("全链路演示完成")
    print("=" * 64)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: demo_pdf_archive.py <图纸图片.png>")
        sys.exit(1)
    asyncio.run(main(sys.argv[1]))
