"""Mod.Ingest（S1/S2）：三类来源只读扫描、哈希、盘点归口、去重、版本候选。

依赖 Arch.Contracts 的 SourceScanner / HashPolicy / GovernanceRule 协议；
内部实现可插拔（Real/Stub/Noop），对外只暴露 IngestService。
"""
from __future__ import annotations

from .models import (
    FileEntry, IngestReport, GovernanceResult, DuplicateGroup,
    VersionCandidate, DirectoryProfile,
)
from .governance import GovernanceConfig, CUSTOMER_TYPES
from .scanners import (
    LocalScanner, SmbScanner, HttpScanner, build_scanner,
    DEFAULT_EXTENSIONS, LEGACY_EXTENSIONS,
)
from .hashing import PdfHeaderValidator, Sha256HashPolicy, build_hash_policy, build_pdf_validator
from .governance import GovernanceRules, RegexGovernanceRule, build_governance_rule
from .dedup import DedupPlan, DedupTask, build_dedup_plan
from .dedup_runner import DedupBatchReport, DedupBatchRunner
from .service import IngestService
from .source_registry import SourceRegistry
from .library_registry import LibraryRegistry
from .routing import AutoRouter, RoutingStore, RoutingReport
from .part_number_reference import (
    PartNumberReference, MatchResult, get_reference, normalize as normalize_part_number,
)

__version__ = "1.0.0"

__all__ = [
    "__version__", "IngestService",
    "FileEntry", "IngestReport", "GovernanceResult", "DuplicateGroup",
    "VersionCandidate", "DirectoryProfile", "GovernanceConfig", "CUSTOMER_TYPES",
    "LocalScanner", "SmbScanner", "HttpScanner", "build_scanner",
    "DEFAULT_EXTENSIONS", "LEGACY_EXTENSIONS",
    "SourceRegistry", "LibraryRegistry", "AutoRouter", "RoutingStore", "RoutingReport",
    "PartNumberReference", "MatchResult", "get_reference", "normalize_part_number",
    "Sha256HashPolicy", "PdfHeaderValidator", "build_hash_policy", "build_pdf_validator",
    "GovernanceRules", "RegexGovernanceRule", "build_governance_rule",
    "DedupPlan", "DedupTask", "build_dedup_plan",
    "DedupBatchReport", "DedupBatchRunner",
]
