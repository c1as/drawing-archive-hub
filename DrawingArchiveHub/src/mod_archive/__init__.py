"""Mod.Archive（S9/S10）：按零件号归档、重复不覆盖、待确认队列、目录组织。"""
from __future__ import annotations

from .naming import PartNumberNamingRule, build_naming_rule
from .version import DefaultVersionPolicy, build_version_policy
from .review import FileReviewSink, MemoryReviewSink, build_review_sink
from .index import ArchiveIndex
from .layout import ArchiveLayout, DIRS as ARCHIVE_DIRS
from .review_queue import ReviewQueue, build_review_queue
from .service import ArchiveService, ArchiveReport

__version__ = "1.0.0"
__all__ = [
    "__version__", "ArchiveService", "ArchiveReport", "PartNumberNamingRule", "build_naming_rule",
    "DefaultVersionPolicy", "build_version_policy",
    "FileReviewSink", "MemoryReviewSink", "build_review_sink",
    "ArchiveIndex", "ArchiveLayout", "ARCHIVE_DIRS",
    "ReviewQueue", "build_review_queue",
]
