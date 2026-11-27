"""verify scheduler CLI：演示三类分流→优先级→限速→重试→断点恢复。"""
from __future__ import annotations

import argparse
import asyncio
import sys

from .batch_progress import BatchProgressStore
from .limiter import build_rate_limiter
from .service import SchedulerService


async def _demo(n: int, fail_ids: set[str], rate: float, pause_at: int,
                progress_db: str = "", batch_id: str = ""):
    store = BatchProgressStore(progress_db) if progress_db else None
    s = SchedulerService(
        limiter=build_rate_limiter(rate=rate),
        progress_store=store, batch_id=batch_id,
    )
    kinds = ["新增", "旧图", "混乱资料"]
    for i in range(n):
        await s.queue.enqueue({
            "id": f"task-{i}",
            "kind": kinds[i % 3],
            "customer_type": "大客户" if i % 4 == 0 else "零散",
        })

    seen: list[str] = []

    async def handler(task):
        if len(seen) == pause_at:  # 模拟中途暂停，验证断点续跑
            s.queue.pause()
        seen.append(task["id"])
        if task["id"] in fail_ids:
            raise RuntimeError("模拟失败")

    return await s.run(handler), seen


def main() -> int:
    p = argparse.ArgumentParser(prog="verify scheduler")
    p.add_argument("--tasks", type=int, default=6)
    p.add_argument("--fail", default="", help="逗号分隔的失败任务 id，如 task-2,task-4")
    p.add_argument("--rate", type=float, default=0.0, help="令牌桶限速（每秒任务数，0=不限速）")
    p.add_argument("--pause-at", type=int, default=-1, help="执行到第 N 个任务时暂停（-1=不暂停）")
    p.add_argument("--progress-db", default="", help="批次进度 SQLite 路径（写入真实进度供看板读取）")
    p.add_argument("--batch-id", default="", help="批次号（配合 --progress-db）")
    a = p.parse_args()
    fails = {x.strip() for x in a.fail.split(",") if x.strip()}
    r, seen = asyncio.run(_demo(a.tasks, fails, a.rate, a.pause_at,
                                a.progress_db, a.batch_id))
    print(f"任务 {a.tasks} | 成功 {r.processed} | 失败 {r.failed} | 重试 {r.retried} | 跳过 {r.skipped}")
    print(f"分流: {r.by_kind}")
    print(f"执行顺序: {seen}")
    for d in r.details:
        print("  -", d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
