"""重试策略：指数退避 / 不重试，可换。实现 Arch.Contracts.RetryPolicy。"""
from __future__ import annotations

from arch_contracts import RetryPolicy


class ExponentialRetryPolicy(RetryPolicy):
    def __init__(self, max_attempts: int = 3, base_delay: float = 0.01):
        self.max_attempts = max_attempts
        self.base_delay = base_delay

    def should_retry(self, attempt: int, error: Exception) -> bool:
        return attempt < self.max_attempts

    def delay(self, attempt: int) -> float:
        return self.base_delay * (2 ** (attempt - 1))


class NoRetryPolicy(RetryPolicy):
    def should_retry(self, attempt: int, error: Exception) -> bool:
        return False


def build_retry_policy(name: str = "exponential", **kwargs) -> RetryPolicy:
    return {"exponential": ExponentialRetryPolicy, "none": NoRetryPolicy}[name](**kwargs)
