"""对外 API 限流：按主体的令牌桶 + 并发上限，防止图纸批量下载压垮服务。

设计：
- 默认关闭（rate_limit=0）—— S13 既有调用零影响；显式配置才启用。
- ApiRateLimiter 按 principal 独立计量（也可用 client ip），返回 429 + Retry-After。
- 不引入新依赖；令牌桶算法与 mod_scheduler.TokenBucketLimiter 同思路，但这里
  是同步场景（FastAPI 依赖/中间件主线程），用单调时钟 + 锁，线程安全。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass
class RateLimitDecision:
    allowed: bool
    remaining: int = 0
    retry_after: float = 0.0


class ApiRateLimiter:
    """按 key（principal）的令牌桶限流器，线程安全。

    rate: 每秒补充令牌数（<=0 不限速，全部放行）；
    capacity: 突发容量（默认等于 rate 向上取整，至少 1）。
    """

    def __init__(self, rate: float = 0.0, capacity: int | None = None,
                 time_fn=time.monotonic):
        if rate < 0:
            raise ValueError("rate 必须 >= 0")
        self.rate = float(rate)
        self.capacity = max(1, int(capacity if capacity is not None else max(1, rate or 1)))
        self._time_fn = time_fn
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.rate > 0

    def check(self, key: str) -> RateLimitDecision:
        if not self.enabled:
            return RateLimitDecision(True, self.capacity)
        now = self._time_fn()
        with self._lock:
            tokens, last = self._buckets.get(key, (float(self.capacity), now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens >= 1:
                tokens -= 1
                self._buckets[key] = (tokens, now)
                return RateLimitDecision(True, int(tokens))
            self._buckets[key] = (tokens, now)
            retry = (1 - tokens) / self.rate if self.rate > 0 else 0.0
            return RateLimitDecision(False, 0, retry)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def build_rate_limiter(rate: float = 0.0, capacity: int | None = None) -> ApiRateLimiter:
    return ApiRateLimiter(rate, capacity)
