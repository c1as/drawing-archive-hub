"""verify recognize CLI：python -m mod_recognition.cli verify <图片> [--mode stub|real|noop]

输出各阶段指标，作为 Mod.Recognition 的独立验证入口。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from arch_contracts import PageContext

from .pipeline import build_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(prog="verify recognize")
    sub = parser.add_subparsers(dest="cmd")
    v = sub.add_parser("verify", help="跑识别链路并输出各阶段指标")
    v.add_argument("image", help="图片文件路径")
    v.add_argument("--mode", default="real", choices=["stub", "real", "noop"], help="Provider 组合模式（默认 real）")
    v.add_argument("--ocr", default="http", choices=["stub", "http", "noop"], help="OCR Provider（默认 http 真识别）")
    v.add_argument("--json", action="store_true")
    v.add_argument("--audit-db", default="", help="审计 SQLite 路径；传入则持久化识别审计")
    args = parser.parse_args()

    if args.cmd != "verify":
        parser.print_help()
        return 1

    with open(args.image, "rb") as f:
        image = f.read()
    page = PageContext(image=image, source_ref=args.image)

    audit = None
    if args.audit_db:
        from mod_audit import AuditLogService, AuditService, SqliteAuditSink
        audit = AuditService(AuditLogService(SqliteAuditSink(args.audit_db)))
    pipeline = build_pipeline(
        classifier=args.mode, splitter=args.mode, locator=args.mode,
        ocr=args.ocr if args.ocr != "noop" else "noop", parser=args.mode,
        audit=audit,
    )
    report = asyncio.run(pipeline.run_with_report(page))

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"来源: {report.source_ref}")
        for s in report.stages:
            mark = "OK" if s.ok else "FAIL"
            print(f"  [{mark}] {s.stage:9s} {s.provider:24s} {s.detail} ({s.elapsed_ms:.1f}ms)")
        print(f"零件号: {report.recognized_part or '-'} | 置信度: {report.confidence:.2f}")
        if report.errors:
            print("错误: " + "; ".join(report.errors))
    if args.audit_db:
        print(f"审计库: {args.audit_db} | trace: {report.trace_id}")
    return 0 if not report.errors else 2


if __name__ == "__main__":
    sys.exit(main())
