"""verify ingest CLI：python -m mod_ingest.cli verify <目录> [--source local|smb|http]

输出 V1 标准二的五类盘点结果（清单/重复组/版本候选/归口/未归口）与目录画像。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .service import IngestService


def _print_report(report) -> None:
    print(f"来源: {report.source}")
    print(f"扫描时间: {report.scanned_at}")
    print(f"文件数: {report.total_files} | 总大小: {report.total_bytes / 1024 / 1024:.2f} MB")
    print("归口清单:")
    for k, v in sorted(report.governance.counts.items()):
        print(f"  {k}: {v}")
    print(f"重复组: {len(report.duplicates)} 组 / 冗余 {report.duplicate_files} 个文件")
    for group in report.duplicates[:20]:
        print(f"  [{group.sha256[:12]}] " + " | ".join(group.paths))
    print(f"版本候选组: {len(report.version_candidates)} 组")
    for cand in report.version_candidates[:20]:
        print(f"  [{cand.base_name}] " + " | ".join(cand.paths))
    print(f"未归口: {len(report.unassigned)} | 黑名单排除: {len(report.excluded)}")
    print("目录画像:")
    for profile in sorted(report.profiles.values(), key=lambda p: -p.total_bytes):
        print(f"  {profile.directory}: {profile.file_count} 文件 / {profile.total_bytes} B / {profile.customer_type}")
    if report.errors:
        print(f"错误/跳过 ({len(report.errors)}):")
        for e in report.errors[:20]:
            print("  -", e)


def main() -> int:
    parser = argparse.ArgumentParser(prog="verify ingest")
    sub = parser.add_subparsers(dest="cmd")
    v = sub.add_parser("verify", help="扫描来源并输出五类盘点结果")
    v.add_argument("directory", help="要扫描的目录（只读）")
    v.add_argument("--source", default="local", choices=["local", "smb", "http"])
    v.add_argument("--source-type", default="旧图", choices=["新增", "旧图", "混乱资料"])
    v.add_argument("--json", action="store_true", help="输出 JSON 而非文本")
    args = parser.parse_args()

    if args.cmd != "verify":
        parser.print_help()
        return 1

    from .scanners import build_scanner
    service = IngestService(scanner=build_scanner(args.source), source_type=args.source_type)
    report = asyncio.run(service.run(args.directory))

    if args.json:
        payload = {
            "source": report.source, "scanned_at": report.scanned_at,
            "total_files": report.total_files, "total_bytes": report.total_bytes,
            "governance": report.governance.counts,
            "duplicates": [{"sha256": g.sha256, "paths": g.paths} for g in report.duplicates],
            "version_candidates": [c.to_dict() for c in report.version_candidates],
            "unassigned": report.unassigned,
            "excluded": report.excluded,
            "profiles": {k: p.to_dict() for k, p in report.profiles.items()},
            "entries": [e.to_dict() for e in report.entries],
            "errors": report.errors,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return 0 if not report.errors else 2


if __name__ == "__main__":
    sys.exit(main())
