"""四类目录布局（S9）：正式 / 原始 / 待确认 / 批次，彼此隔离便于备份与复核。

V1 要求「正式、原始、待确认、批次四类目录分离」。默认关闭（legacy 兼容旧测试），
生产可通过 ArchiveService(layout=True) 开启；开启后正式文件落到 <root>/formal/。
"""
from __future__ import annotations

import os

FORMAL = "formal"
RAW = "raw"
REVIEW = "review"
BATCH = "batches"
DIRS = (FORMAL, RAW, REVIEW, BATCH)


class ArchiveLayout:
    def __init__(self, root: str, enabled: bool = False):
        self.root = root
        self.enabled = enabled

    def ensure(self) -> None:
        if not self.enabled:
            return
        for name in DIRS:
            os.makedirs(os.path.join(self.root, name), exist_ok=True)

    def formal_path(self, rel: str) -> str:
        if not self.enabled:
            return os.path.join(self.root, rel)
        return os.path.join(self.root, FORMAL, rel)

    def review_path(self, filename: str) -> str:
        return os.path.join(self.root, REVIEW, filename)

    def batch_path(self, batch_id: str, filename: str) -> str:
        return os.path.join(self.root, BATCH, batch_id, filename)
