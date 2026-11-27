"""哈希策略：SHA-256 流式计算，只读打开，支持大文件。

同时提供 PDF 双重校验（扩展名 + 文件头），对应 V1 关键设计要点。
"""
from __future__ import annotations

import hashlib
import os

from arch_contracts import HashPolicy

_CHUNK = 1024 * 1024  # 1MB，避免大文件占满内存
_PDF_MAGIC = b"%PDF-"


class Sha256HashPolicy(HashPolicy):
    def compute(self, path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:  # 只读
            for chunk in iter(lambda: f.read(_CHUNK), b""):
                h.update(chunk)
        return h.hexdigest()


class NoopHashPolicy(HashPolicy):
    """空实现：隔离哈希依赖，链路验证用。"""

    def compute(self, path: str) -> str:
        return ""


def build_hash_policy(name: str = "sha256") -> HashPolicy:
    return {"sha256": Sha256HashPolicy, "noop": NoopHashPolicy}[name]()


class PdfHeaderValidator:
    """PDF 双重校验：扩展名为 .pdf 且文件头为 %PDF- 才通过。

    非 PDF 扩展名不属于本校验范围（由扫描器扩展名过滤负责）。
    损坏或被伪装的文件返回 (False, 原因)，由 IngestService 跳过并记录。
    """

    def __init__(self, magic: bytes = _PDF_MAGIC):
        self.magic = magic

    def validate(self, path: str) -> tuple[bool, str]:
        if not os.path.splitext(path)[1].lower() == ".pdf":
            return True, ""
        try:
            with open(path, "rb") as f:
                head = f.read(len(self.magic))
        except OSError as exc:
            return False, f"无法读取文件头: {exc}"
        if head != self.magic:
            return False, "PDF 头校验失败（扩展名与文件头不一致或文件损坏）"
        return True, ""


def build_pdf_validator(enabled: bool = True) -> PdfHeaderValidator | None:
    return PdfHeaderValidator() if enabled else None
