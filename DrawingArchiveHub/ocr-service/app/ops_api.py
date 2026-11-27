"""运维看板桥接：容量快照 + 备份状态 + 告警事件，供部署向导页展示。

安全：只读查询；备份是显式动作（不自动执行、不自动删除任何文件）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mod_ops import BackupService, CapacityMonitor, OpsStore  # noqa: E402

from .errors import BadRequest  # noqa: E402

DEFAULT_DB = os.environ.get("OPS_DB", "data/ops.db")
DEFAULT_ARCHIVE = os.environ.get("ARCHIVE_ROOT", "data/archive")
DEFAULT_BACKUP = os.environ.get("BACKUP_ROOT", "data/backup")


def get_store() -> OpsStore:
    return OpsStore(DEFAULT_DB)


class BackupRequest(BaseModel):
    archive_root: str = Field(DEFAULT_ARCHIVE)
    backup_root: str = Field(DEFAULT_BACKUP)


def snapshot(archive_root: str | None = None) -> dict:
    """容量 + 备份状态 + 最近告警，一次请求拿齐。"""
    root = archive_root or DEFAULT_ARCHIVE
    store = get_store()
    capacity = CapacityMonitor(store).measure(root)
    return {
        "capacity": capacity.to_dict(),
        "backup": store.backup_stats(),
        "alerts": store.events(severity="warning", limit=20),
        "events": store.events(limit=20),
        "policy": {
            "auto_delete": False,
            "note": "正式图纸长期保留，不设自动删除；备份按 sha256 增量执行。",
        },
    }


def run_backup(req: BackupRequest) -> dict:
    """显式触发一次增量备份（不删除源文件）。"""
    if not os.path.isdir(req.archive_root):
        raise BadRequest("归档目录不存在", {"path": req.archive_root})
    return BackupService(get_store()).run(req.archive_root, req.backup_root).to_dict()
