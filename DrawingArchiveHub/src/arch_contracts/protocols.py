"""全部对外契约（typing.Protocol）——模块之间唯一的接缝。

设计约束：
- 只依赖本包 DTO 与 Python 标准库，零业务依赖。
- 方法签名一经冻结写入 baseline，变更需显式批准（见 freeze.py）。
- 每个可能变化的能力都是独立 Protocol，实现通过工厂 + 配置键切换，不动调用方。
- async 方法与 ocr-service 已实现引擎保持一致。
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .dtos import (
    AuditRecord, DrawingCandidate, DomainEvent, OcrOptions, OcrResult,
    PageContext, RecognizedDrawing, ReviewItem, VersionDecision,
)


# ---- L0 识别链路（S4-S8）----
@runtime_checkable
class OcrEngine(Protocol):
    """OCR 引擎：面向未来任意引擎，PaddleOCR 只是第一版实现。"""

    name: str

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult: ...
    def health(self) -> dict: ...
    async def warmup(self) -> None: ...
    async def close(self) -> None: ...


@runtime_checkable
class PageClassifier(Protocol):
    """页面分类：判断一页是否为目标图纸。"""

    async def classify(self, page: PageContext) -> float: ...


@runtime_checkable
class Splitter(Protocol):
    """拆分：多图/多页拆成单张。"""

    async def split(self, page: PageContext) -> list[PageContext]: ...


@runtime_checkable
class RegionLocator(Protocol):
    """区域定位：定位标题栏/零件号区域。"""

    async def locate(self, page: PageContext) -> list[PageContext]: ...


@runtime_checkable
class PartNumberParser(Protocol):
    """零件号解析：从识别文本提取零件号。"""

    async def parse(self, ocr_result: OcrResult) -> RecognizedDrawing | None: ...


@runtime_checkable
class TemplateProvider(Protocol):
    """多模板：按来源/客户返回定位与解析模板。"""

    def get(self, key: str) -> dict: ...


@runtime_checkable
class RecognitionPipeline(Protocol):
    """识别流水线：对外稳定面，内部 5 个 Provider 可全部替换。"""

    async def run(self, page: PageContext) -> RecognizedDrawing: ...


# ---- L1 来源接入（S1-S2）----
@runtime_checkable
class SourceScanner(Protocol):
    """来源扫描：三类来源只读扫描，返回候选文件引用。"""

    async def scan(self, source: str) -> list[str]: ...


@runtime_checkable
class HashPolicy(Protocol):
    """哈希策略：算法可换。"""

    def compute(self, path: str) -> str: ...


@runtime_checkable
class GovernanceRule(Protocol):
    """归口规则：按规则判定文件归属，可插拔。"""

    def apply(self, path: str) -> str: ...


# ---- L3 调度（S3）----
@runtime_checkable
class TaskQueue(Protocol):
    """任务队列：入队与运行。"""

    async def enqueue(self, task: dict) -> str: ...
    async def run(self) -> None: ...


@runtime_checkable
class RetryPolicy(Protocol):
    """重试策略：可换。"""

    def should_retry(self, attempt: int, error: Exception) -> bool: ...


@runtime_checkable
class CheckpointStore(Protocol):
    """断点存储：可换。"""

    def load(self) -> dict: ...
    def save(self, state: dict) -> None: ...


# ---- L3 归档（S9-S10）----
@runtime_checkable
class NamingRule(Protocol):
    """命名规则：可换。"""

    def name(self, drawing: RecognizedDrawing) -> str: ...


@runtime_checkable
class VersionPolicy(Protocol):
    """版本判定策略：第一版返回 REVIEW（转人工），未来可替换自动判定。"""

    def decide(self, candidates: list[DrawingCandidate]) -> VersionDecision: ...


@runtime_checkable
class ReviewSink(Protocol):
    """待确认队列出口：可换（库/文件/三方）。"""

    def submit(self, item: ReviewItem) -> None: ...


@runtime_checkable
class Archiver(Protocol):
    """归档：对外稳定面。"""

    async def archive(self, drawing: RecognizedDrawing) -> VersionDecision: ...


# ---- L3 审计（S11-S12）----
@runtime_checkable
class AuditSink(Protocol):
    """审计落点：写库/写事件日志/上报可换。"""

    def write(self, record: AuditRecord) -> None: ...


@runtime_checkable
class AuditLog(Protocol):
    """审计日志：写入与查询。"""

    def write(self, record: AuditRecord) -> None: ...
    def query(self, target: str) -> list[AuditRecord]: ...


@runtime_checkable
class DomainEventPublisher(Protocol):
    """领域事件钩子：主流程在关键节点发布，不改流程即可接新消费者。"""

    def publish(self, event: DomainEvent) -> None: ...


# ---- L4 API（S13）----
@runtime_checkable
class ExternalApiAccessPolicy(Protocol):
    """对外 API 权限模型：可换。"""

    def allow(self, principal: str, resource: str) -> bool: ...


# ---- 契约登记：所有对外接口集中于此，freeze 工具据此校验 ----
CONTRACT_INTERFACES = [
    OcrEngine, PageClassifier, Splitter, RegionLocator, PartNumberParser,
    TemplateProvider, RecognitionPipeline, SourceScanner, HashPolicy,
    GovernanceRule, TaskQueue, RetryPolicy, CheckpointStore, NamingRule,
    VersionPolicy, ReviewSink, Archiver, AuditSink, AuditLog,
    DomainEventPublisher, ExternalApiAccessPolicy,
]
