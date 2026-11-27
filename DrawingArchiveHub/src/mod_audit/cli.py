"""verify audit CLI：演示记录→追溯→报表（内存 / SQLite）。"""
from __future__ import annotations

import argparse
import sys

from .log import AuditLogService
from .service import AuditService
from .sinks import MemoryAuditSink


def main() -> int:
    p = argparse.ArgumentParser(prog="verify audit")
    p.add_argument("--db", default="", help="SQLite 审计库路径；不传则用内存 sink")
    args = p.parse_args()

    if args.db:
        from .sqlite import SqliteAuditSink
        sink = SqliteAuditSink(args.db)
    else:
        sink = MemoryAuditSink()
    a = AuditService(AuditLogService(sink))
    t = "图纸A.pdf#p1"
    a.record("ingest", t, detail="扫描归口")
    a.record("recognize", t, detail="零件号 HT-2380")
    a.record("archive", t, detail="归档完成")
    chain = a.trace(t)
    print(f"追溯 {t}: {len(chain)} 条")
    for r in chain:
        print(f"  - [{r.action}] {r.actor}: {r.detail}")
    rep = a.report()
    print(f"报表: 共 {rep.total} 条 | 按动作 {rep.by_action}")
    if args.db:
        print(f"持久化: {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
