"""Mod.Scheduler（S3）：任务分流、限速、断点续跑。"""
from __future__ import annotations

from .queue import TASK_KINDS, KIND_PRIORITY, CUSTOMER_PRIORITY, TaskQueueService, task_priority, build_task_queue
from .retry import ExponentialRetryPolicy, NoRetryPolicy, build_retry_policy
from .checkpoint import FileCheckpointStore, MemoryCheckpointStore, build_checkpoint_store
from .limiter import RateLimiter, TokenBucketLimiter, build_rate_limiter
from .service import SchedulerService
from .task_store import TaskStore
from .batch_progress import BatchProgressStore, DEFAULT_STRATEGIES

__version__ = "1.0.0"
__all__ = [
    "__version__", "SchedulerService", "TaskQueueService", "build_task_queue",
    "TASK_KINDS", "KIND_PRIORITY", "CUSTOMER_PRIORITY", "task_priority",
    "ExponentialRetryPolicy", "NoRetryPolicy", "build_retry_policy",
    "FileCheckpointStore", "MemoryCheckpointStore", "build_checkpoint_store",
    "RateLimiter", "TokenBucketLimiter", "build_rate_limiter",
    "BatchProgressStore", "DEFAULT_STRATEGIES",
    "TaskStore",
]
