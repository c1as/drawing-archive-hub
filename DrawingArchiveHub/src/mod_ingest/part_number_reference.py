"""图号参考库：从客户提供的零件图号 CSV 学习「命名格式白名单」。

用途：单 PDF 归口时，OCR 识别出的候选图号必须与参考库一致才算「图纸」，
否则视为非图纸页丢弃/转人工。判定分三层（命中即止）：

1. 精确命中：规范化后图号在 CSV 集合中（大小写/噪声后缀已归一）；
2. 骨架命中：把图号抽象成 AA99999A99 这类字母/数字骨架，命中参考库学到的
   高频骨架族（覆盖未列出但同格式的新图号）；
3. 前缀族命中：图号前缀属于参考库高频前缀且含数字，长度在合理区间。

规范化处理 OCR 常见噪声：尾部孤立下划线、_CRC/_BD 等短后缀、括号备注、
中文物料描述、全角符号、空白。参考文件默认随包发布在 data/reference/，
路径可通过构造参数或环境变量 PART_NUMBER_REFERENCE_CSV 覆盖；文件缺失时
库为空（match 全部 False），不会用内置假数据顶替。

不进冻结契约：模块内部能力，21 接口签名不变。
"""
from __future__ import annotations

import csv
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CSV = os.environ.get(
    "PART_NUMBER_REFERENCE_CSV",
    str(Path(__file__).resolve().parents[2] / "data" / "reference" / "零件图号参考库.csv"),
)

# OCR/文本常见噪声后缀：这些不是图号主体，规范化时去掉
_NOISE_SUFFIX = re.compile(r"[_-](CRC|BD|CNC|X|U|B193|L)$", re.I)
_PAREN = re.compile(r"[（(].*$")
_CJK = re.compile(r"[\u4e00-\u9fff\uff00-\uffef]")
# 图号主体：至少 4 位、含数字、允许字母数字与 - _ （去噪后）
_BODY = re.compile(r"^[A-Z0-9][A-Z0-9_-]{3,}$")


def normalize(value: str) -> str:
    """把一个图号/OCR 片段规范化为可比对主体；非图号返回空串。"""
    if not value:
        return ""
    v = str(value).strip().upper()
    v = _PAREN.split(v)[0]           # 去掉括号备注：（20CrMo / (0E1001250)
    v = _CJK.sub(" ", v)             # 去中文与全角
    v = re.sub(r"[\s\"'’“”]+", "", v)
    v = v.rstrip("_")
    # 去掉一段短后缀：TD90510R87-X → TD90510R87（仅当主体仍够长）
    m = _NOISE_SUFFIX.search(v)
    if m and len(v[: m.start()]) >= 6:
        v = v[: m.start()]
    if not _BODY.match(v) or not re.search(r"\d", v):
        return ""
    return v


def _skeleton(value: str) -> str:
    """字母→A，数字→9，保留分隔符，得到格式骨架。"""
    s = re.sub(r"\d", "9", value)
    return re.sub(r"[A-Z]", "A", s)


@dataclass
class MatchResult:
    hit: bool
    mode: str = ""                   # exact / skeleton / prefix / none
    normalized: str = ""
    matched: str = ""                # 命中的参考值/骨架/前缀

    def to_dict(self) -> dict:
        return {
            "hit": self.hit, "mode": self.mode,
            "normalized": self.normalized, "matched": self.matched,
        }


class PartNumberReference:
    """图号格式白名单，构造时从 CSV 学习，之后只读。"""

    def __init__(self, csv_path: str | None = None,
                 min_skeleton: int = 20, min_prefix: int = 5):
        self.path = os.path.abspath(csv_path or DEFAULT_CSV)
        self.exact: set[str] = set()
        self.skeletons: Counter[str] = Counter()
        self.prefixes: Counter[str] = Counter()
        self.raw_count = 0
        self._load()
        # 只保留出现次数达阈值的骨架/前缀，避免长尾噪声放宽白名单
        self.skeleton_set = {s for s, n in self.skeletons.items() if n >= min_skeleton}
        self.prefix_set = {p for p, n in self.prefixes.items() if n >= min_prefix}
        self._skeleton_re = re.compile(r"^[A-Z0-9_-]{4,}$")

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        with open(self.path, "r", encoding="utf-8-sig", errors="replace") as f:
            rows = list(csv.reader(f))
        for row in rows:
            if not row or not row[0].strip():
                continue
            self.raw_count += 1
            value = normalize(row[0])
            if not value:
                continue
            self.exact.add(value)
            self.skeletons[_skeleton(value)] += 1
            m = re.match(r"^[A-Z]+", value)
            if m:
                self.prefixes[m.group(0)] += 1

    @property
    def loaded(self) -> bool:
        return self.raw_count > 0

    def match(self, value: str) -> MatchResult:
        """判定候选图号是否符合参考库命名格式（命中即止）。"""
        norm = normalize(value)
        if not norm:
            return MatchResult(False, "none", "", "")
        if not self.loaded:
            # 参考库缺失：不编造命中，交给调用方转人工/丢弃
            return MatchResult(False, "no_reference", norm, "")
        if norm in self.exact:
            return MatchResult(True, "exact", norm, norm)
        skel = _skeleton(norm)
        if skel in self.skeleton_set:
            return MatchResult(True, "skeleton", norm, skel)
        m = re.match(r"^[A-Z]+", norm)
        if m and m.group(0) in self.prefix_set and len(norm) >= 6:
            return MatchResult(True, "prefix", norm, m.group(0))
        return MatchResult(False, "none", norm, "")

    def stats(self) -> dict:
        return {
            "loaded": self.loaded,
            "csv": self.path,
            "raw_rows": self.raw_count,
            "exact_values": len(self.exact),
            "skeleton_families": len(self.skeleton_set),
            "prefix_families": len(self.prefix_set),
            "top_prefixes": dict(self.prefixes.most_common(12)),
        }


_default: PartNumberReference | None = None


def get_reference(csv_path: str | None = None) -> PartNumberReference:
    """进程内单例；显式传路径时每次新建（便于测试）。"""
    global _default
    if csv_path is not None:
        return PartNumberReference(csv_path)
    if _default is None:
        _default = PartNumberReference()
    return _default
