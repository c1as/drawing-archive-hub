"""领域事件：主流程在关键节点发布，新增消费者不改主流程。"""
from __future__ import annotations

from .dtos import DomainEvent


class Ingested(DomainEvent):
    event_type: str = "ingested"
    source_ref: str = ""


class Recognized(DomainEvent):
    event_type: str = "recognized"
    part_number: str = ""


class Archived(DomainEvent):
    event_type: str = "archived"
    target_path: str = ""


class SentToReview(DomainEvent):
    event_type: str = "sent_to_review"
    reason: str = ""
