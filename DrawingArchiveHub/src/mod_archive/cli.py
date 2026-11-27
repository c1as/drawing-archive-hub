"""verify archive CLI：演示批量归档与版本判定。"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile

from arch_contracts import Box, OcrResult, PageContext, PartNumber, RecognizedDrawing
from mod_recognition.providers import ParserStub

from .service import ArchiveService


async def _demo():
    with tempfile.TemporaryDirectory() as root:
        svc = ArchiveService(root)
        parser = ParserStub()
        ocr = OcrResult(text="零件号 HT-2380-0451", confidence=0.98)
        drawing = await parser.parse(ocr)
        drawing.page = PageContext(image=b"ORIGINAL", source_ref="s1", page_index=0)
        items = [(drawing, b"ORIGINAL"), (drawing, b"ORIGINAL"), (drawing, b"DIFFERENT")]
        report = await svc.run_batch(items)
        print(f"归档 {len(report.archived)} | 重复 {len(report.duplicates)} | 转人工 {len(report.reviews)} | 错误 {len(report.errors)}")
        for k, v in report.__dict__.items():
            if v:
                print(f"  {k}: {v}")
        files = []
        for dp, _ds, fs in os.walk(root):
            files += [os.path.join(dp, f) for f in fs]
        print(f"落盘文件: {len(files)} (重复未覆盖)")


def main() -> int:
    p = argparse.ArgumentParser(prog="verify archive")
    p.parse_args()
    asyncio.run(_demo())
    return 0


if __name__ == "__main__":
    sys.exit(main())
