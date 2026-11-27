"""任务队列：按优先级排序的内存队列，支持三类任务分流与断点恢复。

实现 Arch.Contracts.TaskQueue：enqueue(task)->str / run()->None 签名不变。
优先级：大客户最高；新增任务优先于批量旧图；零散最低。同优先级 FIFO。
"""
from __future__ import annotations

import asyncio
import heapq
import itertools
from collections import defaultdict

from arch_contracts import TaskQueue

# 三类任务来源（V1 归口维度）
TASK_KINDS = ("新增", "旧图", "混乱资料")
# 来源类型优先级（数字越小越先执行）
KIND_PRIORITY = {"新增": 0, "混乱资料": 1, "旧图": 2}
# 客户类型优先级：大客户 > 小客户 > 零散 > 未知
CUSTOMER_PRIORITY = {"大客户": 0, "小客户": 1, "零散": 2, "未知": 3}


def task_priority(task: dict) -> tuple[int, int, int]:
    """计算任务排序键：(客户优先级, 来源优先级, 序号由调用方补)。"""
    return (
        CUSTOMER_PRIORITY.get(task.get("customer_type", "未知"), 3),
        KIND_PRIORITY.get(task.get("kind", task.get("source_type", "旧图")), 2),
    )


class TaskQueueService(TaskQueue):
    def __init__(self):
        self._heap: list[tuple[int, int, int, dict]] = []
        self._counter = itertools.count()
        self._ids: set[str] = set()
        self._paused = False

    async def enqueue(self, task: dict) -> str:
        self._counter_poke()
        task_id = task.get("id") or f"task-{next(self._counter):06d}"
        payload = {"id": task_id, **task}
        c_prio, k_prio = task_priority(payload)
        seq = next(self._counter)
        heapq.heappush(self._heap, (c_prio, k_prio, seq, payload))
        self._ids.add(task_id)
        return task_id

    def _counter_poke(self) -> None:
        return None

    async def run(self) -> None:
        """由 SchedulerService 驱动，队列本身只存取。"""
        return None

    def pop(self, kind: str | None = None) -> dict | None:
        """按优先级弹出；kind 指定时只弹该来源类型。暂停时返回 None。"""
        if self._paused:
            return None
        if kind is None:
            if not self._heap:
                return None
            return heapq.heappop(self._heap)[3]
        # 指定 kind：从堆里挑出最高优先级的一条
        for i, (c, k, seq, item) in enumerate(self._heap):
            if item.get("kind", item.get("source_type", "旧图")) == kind:
                del self._heap[i]
                return item
        return None

    def peek(self) -> dict | None:
        return self._heap[0][3] if self._heap else None

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    @property
    def paused(self) -> bool:
        return self._paused

    def restore(self, items: list[dict]) -> None:
        """断点恢复：把已存任务重新入队（仅与当前队列内任务去重）。

        已 pop 但尚未完成的任务不在当前队列中，必须允许恢复。
        """
        existing = {item[3].get("id") for item in self._heap}
        for item in items:
            task_id = item.get("id")
            if not task_id or task_id in existing:
                continue
            c_prio, k_prio = task_priority(item)
            heapq.heappush(self._heap, (c_prio, k_prio, next(self._counter), item))
            existing.add(task_id)
            self._ids.add(task_id)

    def snapshot(self) -> list[dict]:
        return [item[3] for item in sorted(self._heap)]

    def kinds(self) -> dict[str, int]:
        """按三类任务来源统计当前排队量。"""
        counts: dict[str, int] = defaultdict(int)
        for _c, _k, _s, item in self._heap:
            counts[item.get("kind", item.get("source_type", "旧图"))] += 1
        return dict(counts)

    def __len__(self) -> int:
        return len(self._heap)


def build_task_queue() -> TaskQueueService:
    return TaskQueueService()
