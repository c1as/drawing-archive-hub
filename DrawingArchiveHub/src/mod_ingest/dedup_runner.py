"""验收四执行器：按去重计划跑批次，重复内容只识别一次。

链路：DedupPlan.tasks（每哈希一个代表）→ 读代表文件 → RecognitionPipeline.run_with_report
      → RecognizedDrawing → Archiver.archive（带全部来源路径）→ ArchiveIndex 回溯。
不修改冻结契约：RecognitionPipeline.run_with_report(page) / Archiver.archive(drawing, image)
均按既有签名调用，"全部来源路径"通过显式注入 archiver 索引实现。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime

from arch_contracts import PageContext, PartNumber, RecognizedDrawing

from .dedup import DedupPlan


@dataclass
class DedupBatchReport:
    """批次执行结果：识别次数与跳过的重复数一目了然。"""

    batch_id: str = ""
    recognized: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    source_paths_linked: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def recognitions(self) -> int:
        """真实执行的识别次数 = 成功 + 失败（重复文件未计入）。"""
        return len(self.recognized) + len(self.failed)

    def to_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "recognized": self.recognized,
            "failed": self.failed,
            "recognitions": self.recognitions,
            "source_paths_linked": self.source_paths_linked,
            "errors": self.errors,
        }


class DedupBatchRunner:
    """把去重计划落到识别 + 归档，可注入 reader / archiver 供测试。"""

    def __init__(self, pipeline, archiver, reader=None, base_dir: str = ""):
        self.pipeline = pipeline
        self.archiver = archiver
        # 盘点报告里的路径可能是相对来源目录的；默认 reader 需知道基准目录。
        self.base_dir = base_dir
        self.reader = reader or (
            (lambda p: self._default_reader(p)) if not base_dir
            else (lambda p: self._default_reader(
                p if os.path.isabs(p) else os.path.join(base_dir, p)
            ))
        )

    @staticmethod
    def _default_reader(path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    async def run(self, plan: DedupPlan, batch_id: str = "") -> DedupBatchReport:
        report = DedupBatchReport(batch_id=batch_id or (
            plan.tasks[0].batch_id if plan.tasks else ""
        ))
        for task in plan.tasks:
            try:
                image = self.reader(task.representative)
                page = PageContext(image=image, source_ref=task.representative, page_index=0)
                result = await self.pipeline.run_with_report(page)
                if not result.recognized_part:
                    report.failed.append(task.representative)
                    report.errors.extend(result.errors)
                    continue
                drawing = RecognizedDrawing(
                    part_number=PartNumber(
                        value=result.recognized_part, confidence=result.confidence,
                    ),
                    page=page, full_text="", engine="dedup_batch",
                    created_at=datetime.now(),
                )
                # 全部来源路径作为扩展位写入 drawing，供归档索引回溯；
                # 同时尝试通过可选参数传给 archiver（自定义实现可消费）。
                drawing.extension_data = {"all_source_paths": task.all_sources}
                try:
                    decision = await self.archiver.archive(
                        drawing, image, source_paths=task.all_sources
                    )
                except TypeError:
                    decision = await self.archiver.archive(drawing, image)
                kind = getattr(getattr(decision, "kind", None), "value", "")
                if kind == "archive":
                    report.recognized.append(result.recognized_part)
                else:
                    report.failed.append(task.representative)
                index = getattr(self.archiver, "index", None)
                if index is not None:
                    report.source_paths_linked += len(index.sources_for(
                        part_number=result.recognized_part
                    ))
            except Exception as exc:
                report.failed.append(task.representative)
                report.errors.append(f"{task.representative}: {exc}")
        return report
