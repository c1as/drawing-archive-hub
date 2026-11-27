"""限速器：并发上限 + 令牌桶速率限制，防止批量任务压垮 OCR。"""
from __future__ import annotations

import asyncio
import time


class RateLimiter:
    """并发上限（信号量），保留原语义。"""

    def __init__(self, max_concurrency: int = 2):
        if max_concurrency < 1:
            raise ValueError("max_concurrency 必须 >= 1")
        self.max_concurrency = max_concurrency
        self._sem: asyncio.Semaphore | None = None

    def _get_sem(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(self.max_concurrency)
        return self._sem

    async def acquire(self) -> None:
        await self._get_sem().acquire()

    def release(self) -> None:
        self._get_sem().release()


class TokenBucketLimiter:
    """令牌桶：每秒补充 rate 个令牌，突发不超过 capacity。

    与并发上限互补：并发上限限制同时在跑的任务数，令牌桶限制单位时间启动数。
    rate <= 0 表示不限速（acquire 立即返回）。
    """

    def __init__(self, rate: float = 0.0, capacity: int | None = None, time_fn=time.monotonic):
        if rate < 0:
            raise ValueError("rate 必须 >= 0")
        self.rate = float(rate)
        self.capacity = max(1, int(capacity if capacity is not None else max(1, rate)))
        self._tokens = float(self.capacity)
        self._last = time_fn()
        self._time_fn = time_fn
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        if self.rate <= 0:
            return
        async with self._lock:
            while True:
                now = self._time_fn()
                self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
                self._last = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                wait = (1 - self._tokens) / self.rate
                await asyncio.sleep(wait)


def build_rate_limiter(max_concurrency: int = 2, rate: float = 0.0, capacity: int | None = None) -> RateLimiter | TokenBucketLimiter:
    """rate>0 用令牌桶限速；否则用并发上限信号量。"""
    if rate > 0:
        return TokenBucketLimiter(rate, capacity)
    return RateLimiter(max_concurrency)
