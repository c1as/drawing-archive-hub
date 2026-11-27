"""S3 调度专项：三类分流 + 优先级 + 令牌桶限速 + 暂停 + 断点续跑。"""
from __future__ import annotations

import asyncio
import os
import sys
import time

from mod_scheduler import (  # noqa: E402
    FileCheckpointStore, SchedulerService, TaskQueueService, TokenBucketLimiter,
    build_rate_limiter, task_priority,
)

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))


def run(coro):
    return asyncio.run(coro)


def test_task_priority_order():
    assert task_priority({"customer_type": "大客户", "kind": "新增"}) < task_priority(
        {"customer_type": "零散", "kind": "旧图"}
    )
    assert task_priority({"kind": "新增"}) < task_priority({"kind": "旧图"})


def test_queue_priority_dispatch():
    q = TaskQueueService()
    run(q.enqueue({"id": "low", "customer_type": "零散", "kind": "旧图"}))
    run(q.enqueue({"id": "high", "customer_type": "大客户", "kind": "新增"}))
    run(q.enqueue({"id": "mid", "customer_type": "小客户", "kind": "混乱资料"}))
    assert q.pop()["id"] == "high"
    assert q.pop()["id"] == "mid"
    assert q.pop()["id"] == "low"


def test_queue_kind_filter_and_pause():
    q = TaskQueueService()
    run(q.enqueue({"id": "a", "kind": "新增"}))
    run(q.enqueue({"id": "b", "kind": "旧图"}))
    assert q.pop("旧图")["id"] == "b"
    assert q.kinds() == {"新增": 1}
    q.pause()
    assert q.paused is True and q.pop() is None
    q.resume()
    assert q.pop()["id"] == "a"


def test_token_bucket_rate_limit():
    """令牌桶 rate=100/s、capacity=2：前 2 个立即通过，第 3 个需等待补充。"""
    now = [0.0]
    lim = TokenBucketLimiter(rate=100, capacity=2, time_fn=lambda: now[0])

    async def scenario():
        await lim.acquire()
        await lim.acquire()
        start = time.perf_counter()
        now[0] = 0.01  # 推进 10ms，补 1 个令牌
        await lim.acquire()
        return time.perf_counter() - start

    elapsed = run(scenario())
    assert elapsed < 0.2  # 有令牌时应立即通过，不因 fake time 死锁
    assert build_rate_limiter(rate=5).__class__ is TokenBucketLimiter
    assert build_rate_limiter(max_concurrency=2).__class__.__name__ == "RateLimiter"


def test_three_kind_dispatch(monkeypatch):
    s = SchedulerService()
    for i, kind in enumerate(("新增", "旧图", "混乱资料")):
        run(s.queue.enqueue({"id": f"k{i}", "kind": kind}))
    seen: dict[str, list[str]] = {}

    async def handler(task):
        seen.setdefault("default", []).append(task["id"])

    async def h_new(task):
        seen.setdefault("新增", []).append(task["id"])

    async def h_old(task):
        seen.setdefault("旧图", []).append(task["id"])

    async def h_mess(task):
        seen.setdefault("混乱资料", []).append(task["id"])

    r = run(s.run(handler, handlers={"新增": h_new, "旧图": h_old, "混乱资料": h_mess}))
    assert r.processed == 3
    assert all(len(seen[k]) == 1 for k in ("新增", "旧图", "混乱资料"))
    assert r.by_kind == {"新增": 1, "混乱资料": 1, "旧图": 1}


def test_checkpoint_resume_skips_done(tmp_path):
    cp = FileCheckpointStore(str(tmp_path / "cp.json"))
    cp.save({"done": ["done1"], "failed": ["failed1"], "pending": [
        {"id": "done1"}, {"id": "failed1"}, {"id": "todo"},
    ], "total": 3})
    s = SchedulerService(checkpoint=cp)
    seen = []
    r = run(s.run(lambda t: asyncio.sleep(0, result=seen.append(t["id"]))))
    assert seen == ["todo"]
    assert r.processed == 1 and r.skipped == 2
    state = cp.load()
    assert "done1" in state["done"] and "todo" in state["done"]
    assert "failed1" in state["failed"]
    assert state["running"] == []


def test_pause_saves_checkpoint(tmp_path):
    cp = FileCheckpointStore(str(tmp_path / "cp.json"))
    s = SchedulerService(checkpoint=cp)
    for i in range(4):
        run(s.queue.enqueue({"id": f"p{i}", "kind": "新增"}))
    seen = []

    async def handler(task):
        seen.append(task["id"])
        if len(seen) == 2:
            s.queue.pause()

    r = run(s.run(handler))
    assert r.processed == 2
    assert any("已暂停" in d for d in r.details)
    state = cp.load()
    assert len(state["done"]) == 2
    assert len(state["pending"]) == 2

    # 恢复后继续跑完剩余任务，已完成不重复
    s.queue.resume()
    # 用不暂停的新 handler 恢复，验证已完成项不重复执行
    resumed = []

    async def resume_handler(task):
        resumed.append(task["id"])

    r2 = run(s.run(resume_handler))
    assert r2.processed == 2
    assert set(resumed) == {"p2", "p3"}
    assert len(seen) == 2  # 原 handler 未被再次调用
