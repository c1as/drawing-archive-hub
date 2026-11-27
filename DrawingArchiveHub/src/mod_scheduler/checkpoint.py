"""断点存储：内存 / 文件(JSON)，可换。实现 Arch.Contracts.CheckpointStore。"""
from __future__ import annotations

import json
import os

from arch_contracts import CheckpointStore


class MemoryCheckpointStore(CheckpointStore):
    def __init__(self):
        self._state: dict = {}

    def load(self) -> dict:
        return dict(self._state)

    def save(self, state: dict) -> None:
        self._state = dict(state)


class FileCheckpointStore(CheckpointStore):
    def __init__(self, path: str):
        self.path = path

    def load(self) -> dict:
        if not os.path.isfile(self.path):
            return {}
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def save(self, state: dict) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)


def build_checkpoint_store(name: str = "memory", path: str = "data/checkpoint.json") -> CheckpointStore:
    return {"memory": MemoryCheckpointStore, "file": lambda: FileCheckpointStore(path)}[name]()
