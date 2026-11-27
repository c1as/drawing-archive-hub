"""SchedulerService：编排入队→三类分流→限速→重试→断点续跑。"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime

from .batch_progress import DEFAULT_STRATEGIES, BatchProgressStore
from .checkpoint import MemoryCheckpointStore
from .limiter import RateLimiter
from .queue import TASK_KINDS, TaskQueueService
from .retry import ExponentialRetryPolicy


@dataclass
class SchedulerReport:
    processed: int = 0
    failed: int = 0
    retried: int = 0
    skipped: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    details: list[str] = field(default_factory=list)


class SchedulerService:
    def __init__(self, queue=None, retry=None, checkpoint=None, limiter=None,
                 progress_store: BatchProgressStore | None = None,
                 batch_id: str = ""):
        self.queue = queue or TaskQueueService()
        self.retry = retry or ExponentialRetryPolicy()
        self.checkpoint = checkpoint or MemoryCheckpointStore()
        self.limiter = limiter or RateLimiter(2)
        # 批次进度落点：可选注入，默认不写（不影响既有调用与测试）
        self.progress_store = progress_store
        self.batch_id = batch_id
        self._state: dict = {}
        # task_id -> customer_type，用于把断点计数按客户类型聚合到进度看板
        self._task_types: dict[str, str] = {}

    def _sync_progress(self) -> None:
        """把当前断点状态按客户类型聚合写入 BatchProgressStore（可选）。"""
        if self.progress_store is None or not self.batch_id:
            return
        state = self._state
        done_ids = set(state.get("done", []))
        failed_ids = set(state.get("failed", []))
        running_ids = set(state.get("running", []))
        # 待处理任务保留完整 dict（含 customer_type）
        pending_tasks = state.get("pending", [])
        for t in pending_tasks:
            if t.get("id"):
                self._task_types[t["id"]] = t.get("customer_type", "未知")

        groups: dict[str, dict] = {}

        def slot(customer_type: str) -> dict:
            return groups.setdefault(customer_type, {
                "total": 0, "done": 0, "failed": 0, "running": 0, "pending": 0,
                "strategy": DEFAULT_STRATEGIES.get(customer_type, ""),
            })

        for t in pending_tasks:
            slot(self._task_types.get(t.get("id", ""), t.get("customer_type", "未知")))["pending"] += 1
        for tid in done_ids:
            slot(self._task_types.get(tid, "未知"))["done"] += 1
        for tid in failed_ids:
            slot(self._task_types.get(tid, "未知"))["failed"] += 1
        for tid in running_ids:
            slot(self._task_types.get(tid, "未知"))["running"] += 1
        for g in groups.values():
            g["total"] = g["done"] + g["failed"] + g["running"] + g["pending"]
        try:
            self.progress_store.record_batch(self.batch_id, groups)
        except Exception:  # 进度落库失败不能影响调度主流程
            pass

    def _load_state(self) -> dict:
        state = self.checkpoint.load()
        state.setdefault("done", [])
        state.setdefault("failed", [])
        state.setdefault("running", [])
        state.setdefault("total", 0)
        return state

    def _save_state(self) -> None:
        self.checkpoint.save(dict(self._state))
        self._sync_progress()

    async def run(self, handler, handlers: dict[str, callable] | None = None) -> SchedulerReport:
        """执行队列任务。

        handler: async fn(task)->None（默认处理器）
        handlers: 可选 {kind: async fn(task)}，按任务来源类型分流。
        断点续跑：done/failed 中的 id 不再重复处理；状态每完成一条保存一次。
        暂停：由外部调用 queue.pause() 后，run 会停止取新任务并保存断点。
        """
        report = SchedulerReport()
        state = self._load_state()
        self._state = state
        done_ids = set(state["done"])
        failed_ids = set(state["failed"])

        # 断点恢复：只恢复既不在 done 也不在 failed 的任务；已完成的计入 skipped
        finished_ids = done_ids | failed_ids
        pending = [t for t in state.get("pending", []) if t.get("id") not in finished_ids]
        report.skipped = sum(1 for t in state.get("pending", []) if t.get("id") in finished_ids)
        self.queue.restore(pending)
        if not state["total"]:
            state["total"] = len(self.queue) + len(done_ids) + len(failed_ids)
        total = state["total"]

        while len(self.queue):
            if getattr(self.queue, "paused", False):
                report.details.append("已暂停，断点已保存")
                break
            task = self.queue.pop()
            if task is None:
                break
            task_id = task["id"]
            if task.get("customer_type"):
                self._task_types[task_id] = task["customer_type"]
            if task_id in done_ids or task_id in failed_ids:
                report.skipped += 1
                continue

            kind = task.get("kind", task.get("source_type", "旧图"))
            if kind not in TASK_KINDS:
                kind = "旧图"
            state["running"] = [task_id]
            self._save_state()

            attempt = 0
            while True:
                attempt += 1
                await self.limiter.acquire()
                try:
                    fn = (handlers or {}).get(kind) or handler
                    await fn(task)
                    report.processed += 1
                    report.by_kind[kind] = report.by_kind.get(kind, 0) + 1
                    report.details.append(f"OK {task_id} [{kind}]")
                    done_ids.add(task_id)
                    state["done"] = sorted(done_ids)
                    break
                except Exception as exc:
                    if self.retry.should_retry(attempt, exc):
                        report.retried += 1
                        delay = getattr(self.retry, "delay", lambda _a: 0)(attempt)
                        if delay:
                            await asyncio.sleep(delay)
                        continue
                    report.failed += 1
                    report.details.append(f"FAIL {task_id} [{kind}]: {exc}")
                    failed_ids.add(task_id)
                    state["failed"] = sorted(failed_ids)
                    break
                finally:
                    release = getattr(self.limiter, "release", None)
                    if callable(release):
                        release()

            state["running"] = []
            state["pending"] = self.queue.snapshot()
            state["total"] = total
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            self._save_state()
        return report
