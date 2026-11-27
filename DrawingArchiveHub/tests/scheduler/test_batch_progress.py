"""批次进度：SchedulerService 真实运行 → SQLite → 按客户类型聚合（接真数据）。"""
from __future__ import annotations

import asyncio

from mod_scheduler import BatchProgressStore, SchedulerService, build_rate_limiter


def test_store_record_and_rows(tmp_path):
    db = str(tmp_path / "batches.db")
    store = BatchProgressStore(db)
    store.record_batch("B1", {
        "大客户": {"total": 10, "done": 8, "failed": 0, "running": 1, "pending": 1},
        "零散": {"total": 5, "done": 5, "failed": 0, "running": 0, "pending": 0},
    })
    rows = store.rows("B1")
    assert len(rows) == 2
    by_type = {r["customer_type"]: r for r in rows}
    assert by_type["大客户"]["progress_pct"] == 80.0
    assert by_type["大客户"]["status"] == "processing"
    assert by_type["零散"]["status"] == "done"
    assert by_type["零散"]["progress_pct"] == 100.0
    assert store.latest_batch_id() == "B1"
    assert store.stats()["batches"] == 1
    assert store.stats()["files"] == 15


def test_store_total_zero_no_division(tmp_path):
    store = BatchProgressStore(str(tmp_path / "b.db"))
    store.record_batch("B0", {"未知": {"total": 0, "done": 0, "failed": 0,
                                       "running": 0, "pending": 0}})
    row = store.rows("B0")[0]
    assert row["progress_pct"] == 0.0
    assert row["status"] == "pending"


def test_store_upsert_idempotent(tmp_path):
    store = BatchProgressStore(str(tmp_path / "b.db"))
    g = {"大客户": {"total": 3, "done": 1, "failed": 0, "running": 1, "pending": 1}}
    store.record_batch("B2", g)
    store.record_batch("B2", {"大客户": {**g["大客户"], "done": 3, "running": 0, "pending": 0}})
    rows = store.rows("B2")
    assert len(rows) == 1
    assert rows[0]["done"] == 3
    assert rows[0]["status"] == "done"


def test_scheduler_writes_real_progress(tmp_path):
    """真实调度跑 4 任务（大客户/零散混合），进度按客户类型入库。"""
    db = str(tmp_path / "progress.db")
    store = BatchProgressStore(db)
    svc = SchedulerService(limiter=build_rate_limiter(rate=0),
                           progress_store=store, batch_id="B-REAL")
    for i in range(4):
        asyncio.run(svc.queue.enqueue({
            "id": f"t{i}",
            "kind": "新增" if i % 2 == 0 else "旧图",
            "customer_type": "大客户" if i < 2 else "零散",
        }))

    async def handler(task):
        return None

    report = asyncio.run(svc.run(handler))
    assert report.processed == 4
    rows = store.rows("B-REAL")
    by_type = {r["customer_type"]: r for r in rows}
    assert by_type["大客户"]["done"] == 2
    assert by_type["零散"]["done"] == 2
    assert all(r["status"] == "done" for r in rows)
    assert all(r["progress_pct"] == 100.0 for r in rows)


def test_scheduler_progress_with_failure_and_pause(tmp_path):
    db = str(tmp_path / "progress.db")
    store = BatchProgressStore(db)
    svc = SchedulerService(progress_store=store, batch_id="B-PAUSE")
    for i in range(3):
        asyncio.run(svc.queue.enqueue({
            "id": f"p{i}", "kind": "旧图",
            "customer_type": "大客户" if i == 0 else "零散",
        }))

    async def handler(task):
        if task["id"] == "p1":
            raise RuntimeError("模拟失败")
        if task["id"] == "p2":
            svc.queue.pause()

    asyncio.run(svc.run(handler))
    rows = store.rows("B-PAUSE")
    by_type = {r["customer_type"]: r for r in rows}
    # p0 大客户成功、p1 零散失败、p2 暂停前可能已执行或留在 pending
    assert by_type["大客户"]["done"] == 1
    assert by_type["零散"]["failed"] == 1
