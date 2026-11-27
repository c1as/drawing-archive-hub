"""模块内部模型：流水线逐阶段结果（用于 verify 输出各阶段指标）。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StageResult:
    stage: str
    provider: str
    ok: bool = True
    detail: str = ""
    elapsed_ms: float = 0.0


@dataclass
class PipelineReport:
    """verify recognize 输出：各阶段指标 + 最终结果。"""

    source_ref: str = ""
    stages: list[StageResult] = field(default_factory=list)
    recognized_part: str = ""
    confidence: float = 0.0
    errors: list[str] = field(default_factory=list)
    trace_id: str = ""
    template_key: str = ""        # 多模板匹配命中键（未启用模板时为空）
    template_matched_by: str = ""  # exact / source_pattern / default
    ocr_text: str = ""            # 最后一次 OCR 原文（供图号核验独立扫描）
    ocr_confidence: float = 0.0   # 对应 OCR 置信度

    def add(self, stage: str, provider: str, ok: bool = True, detail: str = "", elapsed_ms: float = 0.0):
        self.stages.append(StageResult(stage, provider, ok, detail, elapsed_ms))

    def to_dict(self) -> dict:
        return {
            "source_ref": self.source_ref,
            "trace_id": self.trace_id,
            "stages": [s.__dict__ for s in self.stages],
            "recognized_part": self.recognized_part,
            "confidence": self.confidence,
            "errors": self.errors,
            "template_key": self.template_key,
            "template_matched_by": self.template_matched_by,
            "ocr_text": self.ocr_text[:4000],
            "ocr_confidence": self.ocr_confidence,
        }
