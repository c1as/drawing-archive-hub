"""模块内部模型（非跨模块契约，仅在 Mod.Ingest 内使用）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class FileEntry:
    """一个被扫描到的源文件（只读元信息，不保存内容）。"""

    path: str                      # 相对路径或 URI
    size: int
    mtime: float
    sha256: str = ""
    governance: str = ""           # 归口类别
    source: str = ""               # 来源标识
    customer_type: str = ""        # 客户类型：大客户/小客户/零散/未知
    status: str = "待识别"         # 待识别/已识别/待确认/已归档/已驳回
    source_type: str = "旧图"      # 新增/旧图/混乱资料
    directory: str = ""            # 顶层目录（画像分组用）

    def to_dict(self) -> dict:
        return {
            "path": self.path, "size": self.size, "mtime": self.mtime,
            "sha256": self.sha256, "governance": self.governance, "source": self.source,
            "customer_type": self.customer_type, "status": self.status,
            "source_type": self.source_type, "directory": self.directory,
        }


@dataclass
class GovernanceResult:
    """归口清单：类别 -> 文件数。"""

    counts: dict[str, int] = field(default_factory=dict)

    def add(self, category: str) -> None:
        self.counts[category] = self.counts.get(category, 0) + 1


@dataclass
class DuplicateGroup:
    """完全重复组：同一 sha256 下的多个文件（记录全部来源路径）。"""

    sha256: str
    paths: list[str] = field(default_factory=list)


@dataclass
class VersionCandidate:
    """版本候选组：同名或同基名但内容不同，不自动判定，转人工确认。"""

    base_name: str
    paths: list[str] = field(default_factory=list)
    sha256s: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"base_name": self.base_name, "paths": self.paths, "sha256s": self.sha256s}


@dataclass
class DirectoryProfile:
    """目录画像：文件数、体积、mtime 分布、客户类型标记。"""

    directory: str
    file_count: int = 0
    total_bytes: int = 0
    customer_type: str = ""
    mtime_min: float = 0.0
    mtime_max: float = 0.0
    governance: dict[str, int] = field(default_factory=dict)

    def add(self, size: int, mtime: float, category: str) -> None:
        self.file_count += 1
        self.total_bytes += size
        if self.file_count == 1:
            self.mtime_min = self.mtime_max = mtime
        else:
            self.mtime_min = min(self.mtime_min, mtime)
            self.mtime_max = max(self.mtime_max, mtime)
        self.governance[category] = self.governance.get(category, 0) + 1

    def to_dict(self) -> dict:
        return {
            "directory": self.directory, "file_count": self.file_count,
            "total_bytes": self.total_bytes, "customer_type": self.customer_type,
            "mtime_min": self.mtime_min, "mtime_max": self.mtime_max,
            "governance": self.governance,
        }


@dataclass
class IngestReport:
    """verify ingest 输出：V1 标准二要求的五类盘点结果。"""

    source: str
    scanned_at: str = ""
    entries: list[FileEntry] = field(default_factory=list)              # ① 文件清单
    duplicates: list[DuplicateGroup] = field(default_factory=list)      # ② 重复组
    version_candidates: list[VersionCandidate] = field(default_factory=list)  # ③ 版本候选组
    governance: GovernanceResult = field(default_factory=GovernanceResult)    # ④ 归口结果
    unassigned: list[str] = field(default_factory=list)                 # ⑤ 未归口清单
    profiles: dict[str, DirectoryProfile] = field(default_factory=dict)  # 目录画像
    excluded: list[str] = field(default_factory=list)                   # 黑名单排除
    errors: list[str] = field(default_factory=list)

    @property
    def total_files(self) -> int:
        return len(self.entries)

    @property
    def total_bytes(self) -> int:
        return sum(e.size for e in self.entries)

    @property
    def duplicate_files(self) -> int:
        return sum(len(g.paths) - 1 for g in self.duplicates)

    def finalize(self) -> None:
        self.scanned_at = datetime.now().isoformat(timespec="seconds")
