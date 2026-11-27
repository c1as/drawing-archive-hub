"""Mod.Scheduler 单元测试：队列/重试/断点/限速/协议符合。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import CheckpointStore, RetryPolicy, TaskQueue  # noqa: E402
from mod_scheduler import (  # noqa: E402
    ExponentialRetryPolicy, FileCheckpointStore, MemoryCheckpointStore,
    NoRetryPolicy, SchedulerService, TaskQueueService,
)
from mod_scheduler.limiter import RateLimiter  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_queue_enqueue_snapshot_restore():
    q = TaskQueueService()
    run(q.enqueue({"id": "a"}))
    run(q.enqueue({"id": "b"}))
    assert len(q) == 2
    snap = q.snapshot()
    q.pop()
    assert len(q) == 1
    q.restore(snap)
    assert len(q) == 2  # 去重恢复


def test_retry_policy():
    assert ExponentialRetryPolicy(max_attempts=3).should_retry(1, Exception()) is True
    assert ExponentialRetryPolicy(max_attempts=3).should_retry(3, Exception()) is False
    assert NoRetryPolicy().should_retry(1, Exception()) is False
    assert ExponentialRetryPolicy(base_delay=0.1).delay(2) == pytest.approx(0.2)


def test_checkpoint_memory_and_file(tmp_path):
    m = MemoryCheckpointStore()
    m.save({"pending": [{"id": "x"}]})
    assert m.load()["pending"][0]["id"] == "x"
    f = FileCheckpointStore(str(tmp_path / "cp.json"))
    f.save({"total": 5})
    assert f.load()["total"] == 5


def test_scheduler_happy_path():
    s = SchedulerService()
    for i in range(4):
        run(s.queue.enqueue({"id": f"t{i}"}))
    done = []
    r = run(s.run(lambda t: asyncio.sleep(0, result=done.append(t["id"]))))
    assert r.processed == 4 and r.failed == 0
    assert len(done) == 4


def test_scheduler_retry_then_fail():
    s = SchedulerService(retry=ExponentialRetryPolicy(max_attempts=3, base_delay=0))
    run(s.queue.enqueue({"id": "bad"}))
    calls = []

    async def handler(t):
        calls.append(1)
        raise RuntimeError("boom")

    r = run(s.run(handler))
    assert r.failed == 1
    assert len(calls) == 3  # 3 次尝试
    assert r.retried == 2


def test_scheduler_checkpoint_resume(tmp_path):
    cp = FileCheckpointStore(str(tmp_path / "cp.json"))
    cp.save({"pending": [{"id": "resumed"}]})
    s = SchedulerService(checkpoint=cp)
    seen = []
    r = run(s.run(lambda t: asyncio.sleep(0, result=seen.append(t["id"]))))
    assert "resumed" in seen
    assert r.processed == 1


def test_rate_limiter_concurrency():
    lim = RateLimiter(2)
    assert lim.max_concurrency == 2
    with pytest.raises(ValueError):
        RateLimiter(0)


def test_protocols_conformance():
    assert isinstance(TaskQueueService(), TaskQueue)
    assert isinstance(ExponentialRetryPolicy(), RetryPolicy)
    assert isinstance(MemoryCheckpointStore(), CheckpointStore)
