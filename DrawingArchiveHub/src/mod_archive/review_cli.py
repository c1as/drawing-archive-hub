"""verify review CLI：人工确认队列的筛选、导出与状态流转（S10）。"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .review_queue import ReviewQueue


def main() -> int:
    p = argparse.ArgumentParser(prog="verify review")
    p.add_argument("--db", default="data/review_queue.db", help="队列 SQLite 路径")
    sub = p.add_subparsers(dest="cmd")

    q = sub.add_parser("list", help="按批次/状态/类别筛选")
    q.add_argument("--batch")
    q.add_argument("--status", choices=["pending", "claimed", "resolved", "rejected"])
    q.add_argument("--category")
    q.add_argument("--part")

    e = sub.add_parser("export", help="导出清单 csv/json")
    e.add_argument("path")
    e.add_argument("--fmt", choices=["csv", "json"], default="csv")
    e.add_argument("--batch")
    e.add_argument("--status")
    e.add_argument("--category")

    c = sub.add_parser("claim", help="领取条目")
    c.add_argument("id", type=int)
    c.add_argument("--actor", default="reviewer")

    r = sub.add_parser("resolve", help="办结条目")
    r.add_argument("id", type=int)
    r.add_argument("decision", choices=["resolved", "rejected"])
    r.add_argument("--actor", default="reviewer")
    r.add_argument("--note", default="")

    sub.add_parser("stats", help="统计")

    args = p.parse_args()
    queue = ReviewQueue(args.db)
    cmd = args.cmd or "stats"

    if cmd == "list":
        rows = queue.query(batch_id=args.batch, status=args.status,
                           category=args.category, part_number=args.part)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    elif cmd == "export":
        n = queue.export(args.path, args.fmt, batch_id=args.batch,
                         status=args.status, category=args.category)
        print(f"导出 {n} 条 -> {args.path}")
    elif cmd == "claim":
        print("领取成功" if queue.claim(args.id, args.actor) else "领取失败（状态非 pending）")
    elif cmd == "resolve":
        ok = queue.resolve(args.id, args.decision, args.actor, args.note)
        print("办结成功" if ok else "办结失败（状态非 pending/claimed）")
    else:
        print(json.dumps(queue.stats(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
