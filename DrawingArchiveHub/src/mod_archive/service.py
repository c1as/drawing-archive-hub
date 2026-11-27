"""ArchiveService：归档编排——PDF校验→置信度门槛→版本判定→不覆盖→索引→落盘（S9）。

V1 要点：双重校验、低置信转人工、重复不覆盖、按零件号归档、批次可回溯。
冻结的 Archiver.archive(drawing, image) 签名不变；批次/索引/布局均为构造参数。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime

from arch_contracts import (
    Archiver, DrawingCandidate, RecognizedDrawing, ReviewItem,
    VersionDecision, VersionDecisionKind,
)

from .index import ArchiveIndex
from .layout import ArchiveLayout
from .naming import PartNumberNamingRule
from .review import MemoryReviewSink
from .version import DefaultVersionPolicy

_PDF_MAGIC = b"%PDF-"


@dataclass
class ArchiveReport:
    archived: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    batch_id: str = ""
    indexed: int = 0


def _is_pdf(data: bytes) -> bool:
    return data.startswith(_PDF_MAGIC)


class ArchiveService(Archiver):
    def __init__(
        self, root: str, naming=None, version_policy=None, review_sink=None,
        batch_id: str = "", index: ArchiveIndex | None = None,
        validate_pdf: bool = False, min_confidence: float = 0.5,
        layout: bool = False, layout_root: ArchiveLayout | None = None,
        source_paths: list[str] | None = None,
    ):
        # 验收四：同内容多来源时，识别一次、归档一次、全部来源路径写索引
        self.source_paths = source_paths or []
        self.root = root
        self.naming = naming or PartNumberNamingRule()
        self.version_policy = version_policy or DefaultVersionPolicy()
        self.review_sink = review_sink or MemoryReviewSink()
        self.batch_id = batch_id
        self.index = index
        self.validate_pdf = validate_pdf
        self.min_confidence = min_confidence
        self.layout = layout_root or ArchiveLayout(root, enabled=layout)
        self.layout.ensure()

    @staticmethod
    def _sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _to_review(
        self, drawing: RecognizedDrawing, reason: str,
        candidates: list[DrawingCandidate], category: str,
    ) -> VersionDecision:
        """统一转人工出口：写 ReviewSink + 布局模式落待确认副本。"""
        item = ReviewItem(
            part_number=drawing.part_number.value,
            candidates=candidates, reason=reason, created_at=datetime.now(),
            extension_data={
                "category": category,
                "batch_id": self.batch_id,
                "source_ref": drawing.page.source_ref,
                "page_index": drawing.page.page_index,
                "raw_text": drawing.full_text[:4000],
                "customer_type": (drawing.extension_data or {}).get("customer_type", ""),
                "parser_confidence": drawing.part_number.confidence,
            },
        )
        self.review_sink.submit(item)
        if self.layout.enabled and category in ("version_conflict", "low_confidence", "invalid_pdf"):
            try:
                name = f"{drawing.part_number.value}_{item.created_at.strftime('%Y%m%d%H%M%S%f')}.json"
                with open(self.layout.review_path(name), "w", encoding="utf-8") as f:
                    json.dump(item.model_dump(mode="json"), f, ensure_ascii=False, indent=2)
            except OSError:
                pass
        return VersionDecision(kind=VersionDecisionKind.REVIEW, reason=reason, confidence=0.5)

    async def archive(
        self, drawing: RecognizedDrawing, image: bytes,
        source_paths: list[str] | None = None,
    ) -> VersionDecision:
        """归档单张；业务异常一律转人工，不抛异常中断批次。

        source_paths 为可选扩展参数（冻结契约 ArchiveService.archive 签名兼容）：
        验收四要求同一内容的全部来源路径都登记，即便只识别了一次。
        """
        pn = drawing.part_number.value

        # 1. 双重校验：文件名由命名规则保证 .pdf，这里校验 PDF 文件头。
        if self.validate_pdf and not _is_pdf(image):
            return self._to_review(drawing, "PDF 文件头校验失败(伪装扩展名)",
                                   [], "invalid_pdf")

        # 2. 置信度门槛：低置信/解析层标记不唯一一律转人工。
        ext = drawing.extension_data or {}
        if drawing.part_number.confidence < self.min_confidence or ext.get("needs_review"):
            reasons = ",".join(ext.get("review_reasons") or []) or "低置信度"
            return self._to_review(drawing, f"置信度门槛未通过: {reasons}",
                                   [], "low_confidence")

        rel = self.naming.name(drawing)
        target = self.layout.formal_path(rel)
        candidate = DrawingCandidate(
            source_ref=drawing.page.source_ref, sha256=self._sha256(image),
            size=len(image), part_number=pn,
        )

        candidates = [candidate]
        if os.path.isfile(target):
            with open(target, "rb") as f:
                existing = f.read()
            candidates.insert(0, DrawingCandidate(
                source_ref=rel, sha256=self._sha256(existing), size=len(existing),
                part_number=pn,
            ))

        decision = self.version_policy.decide(candidates)
        if decision.kind == VersionDecisionKind.DUPLICATE:
            return decision
        if decision.kind == VersionDecisionKind.REVIEW:
            return self._to_review(drawing, decision.reason, candidates, "version_conflict")

        # 3. 落盘（重复已在上游拦截，绝不覆盖）
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(image)

        # 4. 批次索引：可回溯来源路径/页码/原文/批次
        if self.index is not None:
            self.index.add(
                part_number=pn, rel_path=rel, sha256=candidate.sha256,
                size=candidate.size, source_ref=drawing.page.source_ref,
                batch_id=self.batch_id, page_index=drawing.page.page_index,
                customer_type=ext.get("customer_type", ""),
                raw_text=drawing.full_text,
            )
            # 验收四：登记全部重复来源（代表文件即 drawing.page.source_ref）
            from_ext = (drawing.extension_data or {}).get("all_source_paths") or []
            all_sources = list(dict.fromkeys(
                [drawing.page.source_ref] + list(self.source_paths)
                + list(source_paths or []) + list(from_ext)
            ))
            self.index.link_sources(
                candidate.sha256, [p for p in all_sources if p], pn, self.batch_id
            )
        return decision

    async def run_batch(self, items: list[tuple[RecognizedDrawing, bytes]]) -> ArchiveReport:
        """批量归档；批次模式下落 manifest 清单，便于复核与断点对照。"""
        report = ArchiveReport(batch_id=self.batch_id)
        for drawing, image in items:
            try:
                d = await self.archive(drawing, image)
                key = drawing.part_number.value
                if d.kind == VersionDecisionKind.ARCHIVE:
                    report.archived.append(key)
                elif d.kind == VersionDecisionKind.DUPLICATE:
                    report.duplicates.append(key)
                else:
                    report.reviews.append(key)
            except Exception as exc:
                report.errors.append(f"{drawing.part_number.value}: {exc}")
        if self.index is not None:
            report.indexed = self.index.count()
        if self.batch_id and self.layout.enabled:
            try:
                path = self.layout.batch_path(self.batch_id, "manifest.json")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(report.__dict__, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
        return report
