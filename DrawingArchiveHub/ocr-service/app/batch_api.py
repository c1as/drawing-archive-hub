"""批次进度桥接：把 SchedulerService 落库的真实进度接到总览看板。

此前看板「批处理进度」表是硬编码示意数据；本端点读取 BatchProgressStore
的 SQLite 记录，无数据时如实返回空列表（前端显示「—」而非伪造百分比）。

不动冻结契约：这是 8811 服务新增端点，21 接口指纹不变。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_scheduler import BatchProgressStore  # noqa: E402

# 与 workflow_api 共用同一默认库，保证 dispatch 写入的批次进度能被看板直接读到；
# 显式设置 BATCH_DB 时仍可分离（兼容既有部署）。
DEFAULT_DB = os.environ.get("BATCH_DB", os.environ.get("WORKFLOW_DB", "data/workflow.db"))


def get_store() -> BatchProgressStore:
    return BatchProgressStore(DEFAULT_DB)


def progress(batch_id: str | None = None) -> dict:
    """批次进度快照：按客户类型分组的真实行 + 汇总。"""
    store = get_store()
    rows = store.rows(batch_id)
    return {
        "rows": rows,
        "summary": store.stats(),
        "latest_batch_id": batch_id or store.latest_batch_id(),
        "source": "SQLite · mod_scheduler.BatchProgressStore",
        "db": os.path.abspath(DEFAULT_DB),
    }
