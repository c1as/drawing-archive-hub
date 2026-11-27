# Mod.Scheduler（S3）

任务分流、限速、断点续跑。实现 Arch.Contracts 的 TaskQueue / RetryPolicy / CheckpointStore 协议。

| 能力 | 实现 | 可替换 |
|---|---|---|
| 队列 | `TaskQueueService`（内存 FIFO，可快照/恢复） | `TaskQueue` |
| 重试 | 指数退避 / 不重试 | `RetryPolicy` |
| 断点 | 内存 / 文件 JSON | `CheckpointStore` |
| 限速 | 信号量并发上限 / 令牌桶（`--rate`） | `RateLimiter` / `TokenBucketLimiter` |
| 批次进度 | `BatchProgressStore`（SQLite，按客户类型聚合 done/failed/pending，看板读真实数据） | 可选注入 |

`SchedulerService(progress_store=BatchProgressStore(...), batch_id="B1")` 每次断点保存时把进度落 SQLite；8811 的 `GET /api/batches/progress` 读取。CLI 加 `--progress-db data/batches.db --batch-id B1` 即可产出真实看板数据。

## 验证
```bash
PYTHONPATH=src python3 -m mod_scheduler.cli --tasks 6 --fail task-2
PYTHONPATH=src python3 -m mod_scheduler.cli --tasks 12 --progress-db data/batches.db --batch-id B-DEMO
PYTHONPATH=src python3 -m pytest tests/scheduler/ -q
```
