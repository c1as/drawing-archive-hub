"""零件号解析 Provider：可配置关键词/正则 + 独立置信度阈值（S8）。

V1 要点：关键词定位、正则配置、置信度阈值；置信度低/结果不唯一/格式不匹配
一律不自动归档，转人工确认。本模块负责「识别可信度」评分，是否归档由 ArchiveService 决定。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from arch_contracts import OcrResult, PageContext, PartNumber, PartNumberParser, RecognizedDrawing

# 默认关键词与标签模式（可通过 ParserConfig 覆盖）
DEFAULT_KEYWORDS = ("零件号", "图号", "Part No", "DWG", "Drawing No")
_DEFAULT_LABEL = r"(?:零件号|图号|Part\s*No\.?|DWG|Drawing\s*No\.?)[:：\s]*([A-Z0-9][A-Z0-9-]{3,})"
# 裸图号：机械图纸标题栏的件号常独立成行、无标签；要求字母+数字且长度≥6。
_DEFAULT_BARE = r"\b(?=[A-Z0-9_-]{6,}\b)(?=[A-Z0-9_-]*\d)(?=[A-Z0-9_-]*[A-Z])[A-Z][A-Z0-9_-]{5,}\b"

# 证据强度基线：标签命中 > 高频裸号 > 唯一候选。
_CONF_LABEL = 0.95
_CONF_REPEATED = 0.85
_CONF_UNIQUE = 0.65


@dataclass(frozen=True)
class ParserConfig:
    """解析规则配置（模块内部 DTO，不进冻结契约）。

    min_confidence 低于阈值的解析结果仍返回，但 ``needs_review=True`` 写入
    RecognizedDrawing.extension_data，由下游归档转人工，不在识别层丢结果。
    """

    keywords: tuple[str, ...] = DEFAULT_KEYWORDS
    patterns: tuple[str, ...] = ()          # 额外自定义正则（捕获组 1 为零件号）
    min_confidence: float = 0.5
    min_length: int = 6
    allow_bare: bool = True

    def label_patterns(self) -> list[re.Pattern[str]]:
        out = [re.compile(_DEFAULT_LABEL, re.I)]
        for p in self.patterns:
            try:
                out.append(re.compile(p, re.I))
            except re.error:
                continue
        return out


@dataclass
class ParseEvidence:
    """解析证据：值、置信度、来源与候选列表。"""

    value: str
    confidence: float
    source: str                      # label / custom / repeated_bare / unique_bare
    candidates: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        """结果不唯一即转人工（V1：结果不唯一一律不自动归档）。"""
        return len(self.candidates) > 1


def _canonical_pn(value: str, min_length: int = 6) -> str:
    """去掉图纸图号常见的短后缀（如 TD90320R167_CRC → TD90320R167）。"""
    value = value.rstrip("_")  # OCR 常在标题栏图号后带一个孤立下划线
    if "_" in value:
        head, _, tail = value.partition("_")
        if len(head) >= min_length and len(tail) <= 6:
            return head
    return value


def evaluate_text(text: str, ocr_confidence: float, config: ParserConfig | None = None) -> ParseEvidence | None:
    """从 OCR 文本解析零件号并计算独立置信度（不依赖 OCR 全局值）。"""
    cfg = config or ParserConfig()
    upper = text.upper()
    for pattern in cfg.label_patterns():
        m = pattern.search(upper)
        if m:
            value = _canonical_pn(m.group(1).strip(), cfg.min_length)
            if len(value) >= cfg.min_length and re.search(r"\d", value):
                return ParseEvidence(value, _CONF_LABEL, "label", [value])

    if not cfg.allow_bare:
        return None

    bare = re.compile(_DEFAULT_BARE)
    candidates = [_canonical_pn(c, cfg.min_length) for c in bare.findall(upper)]
    candidates = [c for c in candidates if len(c) >= cfg.min_length and re.search(r"\d", c)]
    if not candidates:
        return None

    counter = Counter(candidates)
    repeated = [(c, n) for c, n in counter.items() if n >= 2]
    uniques = list(dict.fromkeys(candidates))
    if repeated:
        best_n = max(n for _, n in repeated)
        ties = [c for c, n in repeated if n == best_n]
        # 同频次并列取最长、最后出现者（标题栏主图号在底部，裁剪后常在末行）
        value = max(ties, key=lambda c: (len(c), upper.rfind(c)))
        return ParseEvidence(value, _CONF_REPEATED, "repeated_bare", uniques)
    value = max(uniques, key=lambda c: (len(c), upper.rfind(c)))
    return ParseEvidence(value, _CONF_UNIQUE, "unique_bare", uniques)


def _extract_part_number(text: str) -> str | None:
    """兼容旧调用：只取零件号字符串。"""
    ev = evaluate_text(text, 1.0)
    return ev.value if ev else None


class ParserStub(PartNumberParser):
    """固定返回标注零件号。"""

    async def parse(self, ocr_result: OcrResult) -> RecognizedDrawing | None:
        pn = PartNumber(value="HT-2380-0451", confidence=0.98, raw_text=ocr_result.text[:200])
        return RecognizedDrawing(part_number=pn, page=PageContext(image=b""), full_text=ocr_result.text, engine="stub")


class ParserReal(PartNumberParser):
    """配置化解析：独立置信度 + 阈值标记 + 多候选标记。"""

    def __init__(self, config: ParserConfig | None = None):
        self.config = config or ParserConfig()

    async def parse(self, ocr_result: OcrResult) -> RecognizedDrawing | None:
        ev = evaluate_text(ocr_result.text, ocr_result.confidence, self.config)
        if not ev:
            return None
        # 解析置信度与 OCR 置信度折中：OCR 差时下调，但不受单个 OCR 全局值直接覆盖。
        confidence = round(ev.confidence * (0.6 + 0.4 * ocr_result.confidence), 4)
        low_confidence = confidence < self.config.min_confidence
        needs_review = low_confidence or ev.needs_review
        pn = PartNumber(value=ev.value, confidence=confidence, raw_text=ev.value)
        return RecognizedDrawing(
            part_number=pn, page=PageContext(image=b""), full_text=ocr_result.text,
            engine=ocr_result.engine,
            extension_data={
                "parser_source": ev.source,
                "candidates": ev.candidates,
                "ocr_confidence": ocr_result.confidence,
                "needs_review": needs_review,
                "review_reasons": (
                    ([f"low_confidence:{confidence:.2f}"] if low_confidence else [])
                    + (["multi_candidate"] if ev.needs_review else [])
                ),
            },
        )


class ParserNoop(PartNumberParser):
    async def parse(self, ocr_result: OcrResult) -> RecognizedDrawing | None:
        return None


def build_parser(name: str = "real", config: ParserConfig | None = None) -> PartNumberParser:
    if name == "real":
        return ParserReal(config)
    return {"stub": ParserStub, "noop": ParserNoop}[name]()
