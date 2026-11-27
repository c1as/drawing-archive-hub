"""图纸号核验：OCR 识别后自动扫描文本、交叉复核候选号，给出明确结论。

此前 parser 只「挑一个候选」就返回，没有核验动作：标签号与裸号冲突、
跨页图号不一致、候选互相矛盾都不会被发现，直接流到归档/人工队列。

本模块提供确定性的核验（不引入新模型）：
- 格式校验：长度/字符/必须含数字；
- 候选一致性：标签号优先，裸号频次一致才采信，冲突转人工；
- 跨页一致性：同一 PDF 多页解析出的图号不同 → 冲突；
- 来源交叉：来源文件名含图号时与之比对，不一致标记复核（不自动改判）；
- 结论：verified / needs_review / rejected + 逐项 reasons。

不进冻结契约：只在 RecognizedDrawing.extension_data 写入 verification 字段，
PipelineReport 增加同名只读字段；21 接口签名不变。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from arch_contracts import OcrResult

from .providers.parser import ParserConfig, evaluate_text

_FILENAME_NUMBER = re.compile(r"\b[A-Z][A-Z0-9_-]{5,}\b")
# 核验器独立扫描全文裸号：不复用 parser 的「命中即返回」逻辑，避免标签号掩盖冲突候选
_BARE_SCAN = re.compile(r"\b(?=[A-Z0-9_-]{6,}\b)(?=[A-Z0-9_-]*\d)(?=[A-Z0-9_-]*[A-Z])[A-Z][A-Z0-9_-]{5,}\b")


def _all_candidates(text: str, min_length: int) -> list[str]:
    found = []
    for raw in _BARE_SCAN.findall(text.upper()):
        value = raw.rstrip("_")
        if "_" in value:
            head, _, tail = value.partition("_")
            if len(head) >= min_length and len(tail) <= 6:
                value = head
        if len(value) >= min_length and re.search(r"\d", value) and value not in found:
            found.append(value)
    return found


@dataclass
class VerificationReport:
    value: str = ""
    verdict: str = "rejected"          # verified / needs_review / rejected
    checks: list[dict] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    pages: dict[str, str] = field(default_factory=dict)

    def add(self, name: str, ok: bool, detail: str = "",
            level: str = "review") -> None:
        self.checks.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            self.reasons.append(f"{level}:{name}" + (f"({detail})" if detail else ""))

    def to_dict(self) -> dict:
        return {
            "value": self.value, "verdict": self.verdict,
            "checks": self.checks, "reasons": self.reasons,
            "candidates": self.candidates, "pages": self.pages,
        }


class DrawingNumberVerifier:
    """确定性图号核验器；可通过 config 复用 parser 的关键词/正则/长度配置。"""

    def __init__(self, config: ParserConfig | None = None,
                 min_confidence: float = 0.5):
        self.config = config or ParserConfig()
        self.min_confidence = min_confidence

    @staticmethod
    def _valid_format(value: str, min_length: int = 6) -> bool:
        return (
            len(value) >= min_length
            and bool(re.search(r"\d", value))
            and bool(re.fullmatch(r"[A-Za-z0-9_-]+", value))
        )

    def verify_result(self, result: OcrResult, source_ref: str = "") -> VerificationReport:
        """对一次 OCR 输出做完整核验（Web /ocr 端点直接调用）。"""
        rep = VerificationReport()
        text = result.text or ""
        if not text.strip():
            rep.add("text_present", False, "OCR 文本为空", "reject")
            return rep

        ev = evaluate_text(text, result.confidence, self.config)
        if not ev:
            rep.add("number_found", False, "未找到候选图号", "reject")
            return rep

        rep.value = ev.value
        # 独立扫描全文 + parser 候选合并去重（标签命中时 parser 只返回 1 个，
        # 会让「图中另有不同图号」被漏掉）
        scanned = _all_candidates(text, self.config.min_length)
        rep.candidates = list(dict.fromkeys(list(ev.candidates) + scanned))
        rep.add("number_found", True, ev.source)

        if not self._valid_format(ev.value, self.config.min_length):
            rep.add("format", False, ev.value, "reject")
        else:
            rep.add("format", True, ev.value)

        # 独立扫描后：出现与选定图号不同的候选即标复核（含标签命中场景）
        others = [c for c in rep.candidates if c != ev.value]
        if others:
            rep.add("candidate_consistency", False,
                    "存在其它候选图号: " + ",".join(others[:5]))
        else:
            rep.add("candidate_consistency", True)

        # 来源文件名交叉比对（只复核，不自动改判系统识别结果）
        name = Path(source_ref).stem.upper() if source_ref else ""
        file_numbers = set(_FILENAME_NUMBER.findall(name))
        if file_numbers:
            if ev.value in file_numbers:
                rep.add("source_ref_match", True, ev.value)
            else:
                rep.add("source_ref_match", False,
                        "文件名候选=" + ",".join(sorted(file_numbers)[:5]))

        if any(r.startswith("reject:") for r in rep.reasons):
            rep.verdict = "rejected"
        elif rep.reasons:
            rep.verdict = "needs_review"
        else:
            rep.verdict = "verified"
        return rep

    def verify_pages(self, reports: list[VerificationReport]) -> VerificationReport:
        """跨页一致性：合并每页结论，页间图号不同则 needs_review。"""
        merged = VerificationReport()
        values: dict[str, str] = {}
        for i, rep in enumerate(reports, start=1):
            values[str(i)] = rep.value or "—"
            merged.candidates.extend(rep.candidates)
            for reason in rep.reasons:
                merged.reasons.append(f"p{i}:{reason}")
        merged.pages = values
        distinct = {v for v in values.values() if v and v != "—"}
        merged.value = next(iter(distinct), "")
        if len(distinct) > 1:
            merged.add("cross_page_consistency", False,
                       "页间图号不一致: " + ",".join(sorted(distinct)))
        elif distinct:
            merged.add("cross_page_consistency", True)
        else:
            merged.add("cross_page_consistency", False, "所有页均未识别到图号", "reject")
        merged.candidates = list(dict.fromkeys(merged.candidates))
        if any(r.startswith("reject:") for r in merged.reasons) or \
           any("未识别到图号" in r for r in merged.reasons):
            merged.verdict = "rejected"
        elif merged.reasons:
            merged.verdict = "needs_review"
        else:
            merged.verdict = "verified"
        return merged
