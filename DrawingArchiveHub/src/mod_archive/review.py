"""待确认队列出口：内存 / 文件 JSON，可换。实现 Arch.Contracts.ReviewSink。"""
from __future__ import annotations

import json
import os

from arch_contracts import ReviewItem, ReviewSink


class MemoryReviewSink(ReviewSink):
    def __init__(self):
        self.items: list[ReviewItem] = []

    def submit(self, item: ReviewItem) -> None:
        self.items.append(item)


class FileReviewSink(ReviewSink):
    def __init__(self, path: str):
        self.path = path

    def submit(self, item: ReviewItem) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        existing = []
        if os.path.isfile(self.path):
            with open(self.path, encoding="utf-8") as f:
                existing = json.load(f)
        existing.append(item.model_dump(mode="json"))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)


def build_review_sink(name: str = "memory", path: str = "data/review.json") -> ReviewSink:
    return {"memory": MemoryReviewSink, "file": lambda: FileReviewSink(path)}[name]()
