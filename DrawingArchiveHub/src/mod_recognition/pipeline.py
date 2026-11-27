"""识别流水线编排：分类→拆分→定位→OCR→解析，5 个 Provider 可整体替换。

主流程自动埋点：每次 run_with_report 都产出一条 recognize 审计记录，
结构化字段写入 AuditRecord.extension_data（trace / 阶段 / Provider / 耗时 / 结果）。
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime

from arch_contracts import (
    OcrOptions, PageContext, RecognitionPipeline, RecognizedDrawing,
)

from mod_audit import (
    AuditService, RECOGNITION_KEY, build_recognition_fields, recognition_summary,
)

from .models import PipelineReport
from .providers import (
    build_classifier, build_locator, build_ocr, build_parser, build_splitter,
    build_template_provider, resolve_template_key,
)

_log = logging.getLogger(__name__)


class RecognitionService(RecognitionPipeline):
    """实现 Arch.Contracts.RecognitionPipeline 协议。"""

    def __init__(
        self, classifier, splitter, locator, ocr, parser,
        min_score: float = 0.5, audit: AuditService | None = None,
        template_provider=None,
    ):
        self.classifier = classifier
        self.splitter = splitter
        self.locator = locator
        self.ocr = ocr
        self.parser = parser
        self.min_score = min_score
        self.audit = audit or AuditService()  # 默认内存埋点，不改变识别结果
        # 多模板匹配（S6）：可选注入，默认关闭以保持既有链路与测试稳定。
        self.template_provider = template_provider

    async def run(self, page: PageContext) -> RecognizedDrawing:
        """对外稳定面：返回最终结果（找不到零件号时抛 ValueError）。"""
        result = await self.run_with_report(page)
        if result.errors or not result.recognized_part:
            raise ValueError("; ".join(result.errors) or "未识别到零件号")
        # 从最后一个阶段无法直接拿 DTO，这里重新拼装最小结果
        from arch_contracts import PartNumber
        return RecognizedDrawing(
            part_number=PartNumber(value=result.recognized_part, confidence=result.confidence),
            page=page, full_text="", engine="pipeline",
        )

    async def run_with_report(self, page: PageContext) -> PipelineReport:
        """带逐阶段指标的验证入口（verify recognize 用）；无论成败自动埋点。"""
        report = PipelineReport(source_ref=page.source_ref, trace_id=uuid.uuid4().hex)
        started_at = datetime.now()
        t0 = time.perf_counter()
        status = "exception"
        try:
            await self._execute(page, report)
            status = "success" if report.recognized_part and not report.errors else "failed"
            return report
        except Exception as exc:
            report.errors.append(f"流水线异常: {exc}")
            status = "exception"
            raise
        finally:
            self._emit_audit(page, report, report.trace_id, started_at,
                             (time.perf_counter() - t0) * 1000, status)

    async def _execute(self, page: PageContext, report: PipelineReport) -> None:
        """原主流程主体；中间节点失败时直接 return，由 report.errors 表达。"""
        # 0. 多模板匹配（可选）：解析模板并注入页面扩展位，供定位/解析阶段消费
        template: dict | None = None
        if self.template_provider is not None:
            key = resolve_template_key(page)
            template = self.template_provider.get(key)
            report.template_key = template.get("_template_key", "")
            report.template_matched_by = template.get("_matched_by", "")
            page.extension_data = {
                **(page.extension_data or {}), "template": template,
            }

        # 1. 分类
        t0 = time.perf_counter()
        try:
            score = await self.classifier.classify(page)
            report.add("classify", type(self.classifier).__name__, score >= self.min_score,
                       f"score={score:.2f}", (time.perf_counter() - t0) * 1000)
            if score < self.min_score:
                report.errors.append(f"非目标图纸(score={score:.2f})")
                return
        except Exception as exc:
            report.add("classify", type(self.classifier).__name__, False, str(exc))
            report.errors.append(f"分类失败: {exc}")
            return

        # 2. 拆分 → 3. 定位 → 4. OCR → 5. 解析
        pages = await self.splitter.split(page)
        report.add("split", type(self.splitter).__name__, bool(pages), f"{len(pages)} 页")
        if not pages:
            report.errors.append("拆分为空")
            return

        best = None
        for sub in pages:
            regions = await self.locator.locate(sub)
            report.add("locate", type(self.locator).__name__, bool(regions), f"{len(regions)} 区域")
            for region in regions:
                t1 = time.perf_counter()
                try:
                    ocr_result = await self.ocr.recognize(region.image, OcrOptions())
                    # 保留最后一次 OCR 原文：核验器需要独立扫描全文候选，
                    # 不能只依赖 parser 命中后返回的单一值。
                    report.ocr_text = ocr_result.text or ""
                    report.ocr_confidence = ocr_result.confidence
                    report.add("ocr", type(self.ocr).__name__, True,
                               f"engine={ocr_result.engine}, text_len={len(ocr_result.text)}",
                               (time.perf_counter() - t1) * 1000)
                except Exception as exc:
                    report.add("ocr", type(self.ocr).__name__, False, str(exc))
                    report.errors.append(f"OCR 失败: {exc}")
                    continue

                t2 = time.perf_counter()
                drawing = await self._parse(ocr_result, template)
                ok = drawing is not None
                report.add("parse", type(self.parser).__name__, ok,
                           drawing.part_number.value if drawing else "no match",
                           (time.perf_counter() - t2) * 1000)
                if drawing and (best is None or drawing.part_number.confidence > best[0]):
                    best = (drawing.part_number.confidence, drawing.part_number.value)

        if best:
            report.confidence, report.recognized_part = best
        else:
            report.errors.append("未提取到零件号")

    async def _parse(self, ocr_result, template: dict | None):
        """解析阶段：若命中模板且解析器为 ParserReal，应用模板的解析配置覆盖。

        只覆盖 ParserConfig 支持的字段（关键词/最小置信度/最小长度/允许裸号）；
        其它 Provider（stub/noop/自定义）保持原样调用，不破坏可插拔性。
        """
        if template:
            overrides = template.get("parser") or {}
            if overrides and type(self.parser).__name__ == "ParserReal":
                from .providers.parser import ParserConfig, ParserReal
                base = self.parser.config
                cfg = ParserConfig(
                    keywords=tuple(overrides.get("keywords", base.keywords)),
                    patterns=tuple(overrides.get("patterns", base.patterns)),
                    min_confidence=float(overrides.get("min_confidence", base.min_confidence)),
                    min_length=int(overrides.get("min_length", base.min_length)),
                    allow_bare=bool(overrides.get("allow_bare", base.allow_bare)),
                )
                return await ParserReal(cfg).parse(ocr_result)
        return await self.parser.parse(ocr_result)

    def _emit_audit(self, page, report, trace_id, started_at, duration_ms, status):
        """自动埋点：审计失败不影响识别主流程。"""
        fields = build_recognition_fields(
            source_ref=page.source_ref,
            page_index=page.page_index,
            trace_id=trace_id,
            started_at=started_at,
            finished_at=datetime.now(),
            duration_ms=duration_ms,
            providers={
                "classifier": type(self.classifier).__name__,
                "splitter": type(self.splitter).__name__,
                "locator": type(self.locator).__name__,
                "ocr": type(self.ocr).__name__,
                "parser": type(self.parser).__name__,
                **({"template": type(self.template_provider).__name__,
                    "template_key": report.template_key} if self.template_provider else {}),
            },
            stages=[s.__dict__ for s in report.stages],
            recognized_part=report.recognized_part,
            confidence=report.confidence,
            errors=report.errors,
            image_bytes=len(page.image),
            status=status,
        )
        try:
            self.audit.record(
                "recognize", page.source_ref or f"page#{page.page_index}",
                actor="pipeline", detail=recognition_summary(fields),
                data={RECOGNITION_KEY: fields}, trace_id=trace_id,
            )
        except Exception as exc:  # 审计落库失败不能影响识别
            _log.warning("识别审计写入失败: %s", exc)


def build_pipeline(
    classifier: str = "real", splitter: str = "real", locator: str = "real",
    ocr: str = "http", parser: str = "real",
    ocr_base_url: str = "http://127.0.0.1:8811",
    min_score: float = 0.5, audit: AuditService | None = None,
    template: str | None = None, templates: dict[str, dict] | None = None,
) -> RecognitionService:
    """工厂：默认 real 三件套 + http OCR + real parser（生产链路开箱即用）。

    需要纯链路验证时显式传全 stub；noop 用于空跑。
    audit 不传则使用内存埋点；传带 SqliteAuditSink 的 AuditService 可持久化。
    """
    return RecognitionService(
        classifier=build_classifier(classifier),
        splitter=build_splitter(splitter),
        locator=build_locator(locator),
        ocr=build_ocr(ocr, ocr_base_url),
        parser=build_parser(parser),
        min_score=min_score,
        audit=audit,
        template_provider=build_template_provider(template, templates) if template else None,
    )
