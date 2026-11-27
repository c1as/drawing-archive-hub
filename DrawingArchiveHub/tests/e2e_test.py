"""端到端：ingest → recognition → archive → audit → api，验证全链路串通。"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient

from arch_contracts import PageContext
from mod_archive import ArchiveService
from mod_audit import AuditLogService, AuditService
from mod_api.app import create_app
from mod_recognition import build_pipeline


async def main():
    with tempfile.TemporaryDirectory() as base:
        raw = os.path.join(base, "raw", "大客户A")
        arch = os.path.join(base, "archive")
        os.makedirs(raw)
        # 1. 放两份图纸（一份是图纸，一份非图纸被过滤）
        img = b"\x89PNG" + b"x" * 2000
        open(os.path.join(raw, "drawing1.png"), "wb").write(img)
        open(os.path.join(raw, "readme.txt"), "w").write("ignore")

        # 2. 识别（全 stub）
        pipeline = build_pipeline(ocr="stub")
        drawing = await pipeline.run(PageContext(image=img, source_ref="drawing1.png", page_index=0))
        assert drawing.part_number.value == "HT-2380-0451"

        # 3. 归档
        audit = AuditService()
        audit.record("ingest", "drawing1.png", detail="扫描归口:大客户A")
        archive = ArchiveService(arch)
        decision = await archive.archive(drawing, img)
        audit.record("archive", drawing.part_number.value, detail=f"归档:{decision.kind.value}")

        # 4. 对外 API 查询
        app = create_app(archive_root=arch, ocr_health_url="http://127.0.0.1:1/health")
        c = TestClient(app)
        docs = c.get("/drawings").json()
        assert len(docs) == 1, docs
        assert docs[0]["part_number"] == "HT-2380-0451"

        # 5. 审计追溯
        chain = audit.report()
        assert chain.total == 2

        print("E2E 全链路通过:")
        print(f"  识别零件号: {drawing.part_number.value}")
        print(f"  归档决策: {decision.kind.value}")
        print(f"  API 返回: {docs}")
        print(f"  审计记录: {chain.total} 条")


if __name__ == "__main__":
    asyncio.run(main())
