"""领域事件发布：内存实现，便于将来接通知/统计消费者。实现 DomainEventPublisher。"""
from __future__ import annotations

from arch_contracts import DomainEvent, DomainEventPublisher


class InMemoryEventPublisher(DomainEventPublisher):
    def __init__(self):
        self.events: list[DomainEvent] = []
        self.subscribers: dict[str, list] = {}

    def publish(self, event: DomainEvent) -> None:
        self.events.append(event)
        for cb in self.subscribers.get(event.event_type, []):
            cb(event)

    def subscribe(self, event_type: str, callback) -> None:
        self.subscribers.setdefault(event_type, []).append(callback)


def build_event_publisher(name: str = "memory") -> DomainEventPublisher:
    if name != "memory":
        raise ValueError(f"未知事件发布器 {name!r}")
    return InMemoryEventPublisher()
