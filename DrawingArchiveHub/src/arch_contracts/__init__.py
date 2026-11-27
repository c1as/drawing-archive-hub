"""Arch.Contracts —— 中枢系统唯一的接口与 DTO 登记处（零业务依赖，仅 pydantic）。

所有模块之间只通过本包通信。接口先冻结、后实现；替换实现不动调用方。
"""
from __future__ import annotations

from .dtos import (
    BaseDTO, Box, OcrOptions, OcrResult,
    PageContext, PartNumber, RecognizedDrawing,
    DrawingCandidate, VersionDecision, VersionDecisionKind,
    AuditRecord, ReviewItem, DomainEvent,
)
from .protocols import (
    RecognitionPipeline, OcrEngine, PageClassifier, Splitter,
    RegionLocator, PartNumberParser, TemplateProvider,
    SourceScanner, HashPolicy, GovernanceRule,
    TaskQueue, RetryPolicy, CheckpointStore,
    Archiver, NamingRule, VersionPolicy, ReviewSink,
    AuditLog, AuditSink, DomainEventPublisher, ExternalApiAccessPolicy,
)
from .events import (
    Ingested, Recognized, Archived, SentToReview,
)
from .freeze import verify_frozen, snapshot, save_baseline

__version__ = "1.0.0"
CONTRACT_VERSION = "v1"

__all__ = [
    "__version__", "CONTRACT_VERSION",
    # DTO
    "BaseDTO", "Box", "OcrOptions", "OcrResult", "PageContext", "PartNumber",
    "RecognizedDrawing", "DrawingCandidate", "VersionDecision", "VersionDecisionKind",
    "AuditRecord", "ReviewItem", "DomainEvent",
    # Protocols
    "RecognitionPipeline", "OcrEngine", "PageClassifier", "Splitter", "RegionLocator",
    "PartNumberParser", "TemplateProvider", "SourceScanner", "HashPolicy", "GovernanceRule",
    "TaskQueue", "RetryPolicy", "CheckpointStore", "Archiver", "NamingRule", "VersionPolicy",
    "ReviewSink", "AuditLog", "AuditSink", "DomainEventPublisher", "ExternalApiAccessPolicy",
    # Events
    "Ingested", "Recognized", "Archived", "SentToReview",
    # Freeze
    "verify_frozen", "snapshot", "save_baseline",
]
