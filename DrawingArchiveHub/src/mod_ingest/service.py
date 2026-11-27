"""IngestService：编排扫描→PDF校验→白黑名单→哈希→归口→去重→版本候选→画像。

对外唯一稳定入口；内部能力（scanner/hash/governance/pdf 校验）均可替换。
源目录全程只读；损坏或伪装扩展名文件跳过并记录，不中断整批。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from arch_contracts import GovernanceRule, HashPolicy, SourceScanner

from .governance import GovernanceConfig, GovernanceRules
from .hashing import PdfHeaderValidator, Sha256HashPolicy
from .models import (
    DirectoryProfile, DuplicateGroup, FileEntry, GovernanceResult,
    IngestReport, VersionCandidate,
)
from .scanners import LocalScanner

# 版本后缀：_v1 / _rev2 / (1) / -副本 / _CRC 等，归一后用于同名基分组
_VERSION_SUFFIX = re.compile(
    r"(?:[_\-\s]*(?:v|rev|ver|version)[._\-\s]*\d+|[_\-]?\(\d+\)|[_\-]?(?:副本|copy|备份)|\.pdf)$",
    re.IGNORECASE,
)


def _base_name(path: str) -> str:
    name = Path(path).name
    prev = None
    while prev != name:  # 反复剥离叠加后缀（如 _v2(1).pdf）
        prev = name
        name = _VERSION_SUFFIX.sub("", name)
    return name.strip(" _-.") or Path(path).name


def _top_dir(rel: str) -> str:
    parts = Path(rel).parts
    return parts[0] if len(parts) > 1 else "."


class IngestService:
    def __init__(
        self,
        scanner: SourceScanner | None = None,
        hasher: HashPolicy | None = None,
        governance: GovernanceRule | None = None,
        pdf_validator: PdfHeaderValidator | None | bool = None,
        source_type: str = "旧图",
    ):
        self.scanner = scanner or LocalScanner()
        self.hasher = hasher or Sha256HashPolicy()
        self.governance = governance or GovernanceRules()
        # 默认开启 PDF 双重校验；显式 False 关闭（供纯链路验证）
        self.pdf_validator = PdfHeaderValidator() if pdf_validator is None else (
            PdfHeaderValidator() if pdf_validator is True else (None if pdf_validator is False else pdf_validator)
        )
        self.source_type = source_type

    async def run(self, source: str, relative_to: str | None = None) -> IngestReport:
        """扫描一个来源并产出五类盘点结果。全程只读，绝不修改源目录。"""
        report = IngestReport(source=source)
        try:
            paths = await self.scanner.scan(source)
        except Exception as exc:  # 扫描失败记录为错误，不抛出中断整批
            report.errors.append(f"扫描失败: {exc}")
            report.finalize()
            return report
        report.errors.extend(getattr(self.scanner, "errors", []) or [])

        base = Path(relative_to or source).resolve()
        by_hash: dict[str, list[str]] = {}
        by_base: dict[str, list[tuple[str, str, str]]] = {}  # base -> [(rel, sha, path)]
        cfg: GovernanceConfig | None = getattr(self.governance, "config", None)

        for path in paths:
            try:
                if cfg is not None and cfg.is_excluded(path):
                    report.excluded.append(path)
                    continue
                if cfg is not None and not cfg.is_allowed(path):
                    report.excluded.append(path)
                    continue
                if self.pdf_validator is not None:
                    ok, reason = self.pdf_validator.validate(path)
                    if not ok:
                        report.errors.append(f"跳过 {path}: {reason}")
                        continue
                st = os.stat(path)
                digest = self.hasher.compute(path)
                rel = str(Path(path).resolve().relative_to(base)) if self._under(path, base) else path
                category = self.governance.apply(path)
                customer = cfg.customer_type_of(category) if cfg else self._customer_fallback(category)
                directory = _top_dir(rel)
                entry = FileEntry(
                    path=rel, size=st.st_size, mtime=st.st_mtime,
                    sha256=digest, governance=category, source=source,
                    customer_type=customer, source_type=self.source_type, directory=directory,
                )
                report.entries.append(entry)
                report.governance.add(category)
                if category == "未归口":
                    report.unassigned.append(rel)
                if digest:  # noop 哈希为空时不参与去重
                    by_hash.setdefault(digest, []).append(rel)
                by_base.setdefault(_base_name(rel), []).append((rel, digest, path))

                profile = report.profiles.setdefault(
                    directory, DirectoryProfile(directory=directory, customer_type=customer)
                )
                profile.add(st.st_size, st.st_mtime, category)
            except Exception as exc:
                report.errors.append(f"处理失败 {path}: {exc}")

        report.duplicates = [
            DuplicateGroup(sha256=h, paths=p) for h, p in by_hash.items() if len(p) > 1
        ]
        # 版本候选：同基名、内容不同（多个不同哈希）；完全重复已单独归入 duplicates
        for name, items in by_base.items():
            distinct_sha = {sha for _rel, sha, _path in items if sha}
            if len(distinct_sha) > 1:
                report.version_candidates.append(VersionCandidate(
                    base_name=name,
                    paths=[rel for rel, _sha, _path in items],
                    sha256s=sorted(distinct_sha),
                ))
        report.version_candidates.sort(key=lambda c: c.base_name)
        report.finalize()
        return report

    @staticmethod
    def _customer_fallback(category: str) -> str:
        return {"大客户A": "大客户", "大客户B": "小客户", "零散": "零散"}.get(category, "未知")

    @staticmethod
    def _under(path: str, base: Path) -> bool:
        try:
            Path(path).resolve().relative_to(base)
            return True
        except ValueError:
            return False
