"""验收四：完全重复文件只识别一次，全部来源路径写回索引。

IngestReport 已经按 sha256 分出重复组，但主链路此前未消费：
每个重复文件都会再跑一遍分类/OCR/解析。本模块把报告转成「去重计划」：
- 每个 sha256 只保留一个代表文件进入识别（unique_tasks）；
- 其余路径记录为该哈希的 alias（all_sources），不重复识别；
- ArchiveIndex.link_sources() 把全部来源路径写进索引，任一归档件可回溯全部副本。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import IngestReport


@dataclass
class DedupTask:
    """一个哈希对应的识别任务：代表路径 + 全部来源路径。"""

    sha256: str
    representative: str
    all_sources: list[str] = field(default_factory=list)
    size: int = 0
    customer_type: str = ""
    batch_id: str = ""

    @property
    def skipped(self) -> int:
        return max(0, len(self.all_sources) - 1)

    def to_dict(self) -> dict:
        return {
            "sha256": self.sha256, "representative": self.representative,
            "all_sources": self.all_sources, "size": self.size,
            "customer_type": self.customer_type, "batch_id": self.batch_id,
            "skipped": self.skipped,
        }


@dataclass
class DedupPlan:
    """去重后的识别计划与统计。"""

    tasks: list[DedupTask] = field(default_factory=list)
    total_files: int = 0
    skipped_files: int = 0

    @property
    def unique_files(self) -> int:
        return len(self.tasks)

    def to_dict(self) -> dict:
        return {
            "total_files": self.total_files,
            "unique_files": self.unique_files,
            "skipped_files": self.skipped_files,
            "tasks": [t.to_dict() for t in self.tasks],
        }


def build_dedup_plan(report: IngestReport, batch_id: str = "") -> DedupPlan:
    """从盘点报告生成去重计划：同 sha256 只跑一次，全路径保留。

    无哈希的条目（noop 策略）各自单独成任务，避免误合并。
    代表文件选取：同组内路径字典序最小者，保证结果可复现。
    """
    groups: dict[str, list] = {}
    no_hash: list = []
    for entry in report.entries:
        if entry.sha256:
            groups.setdefault(entry.sha256, []).append(entry)
        else:
            no_hash.append(entry)

    plan = DedupPlan(total_files=report.total_files)
    for sha, entries in sorted(groups.items()):
        entries = sorted(entries, key=lambda e: e.path)
        rep = entries[0]
        plan.tasks.append(DedupTask(
            sha256=sha,
            representative=rep.path,
            all_sources=[e.path for e in entries],
            size=rep.size,
            customer_type=rep.customer_type,
            batch_id=batch_id,
        ))
    for entry in no_hash:
        plan.tasks.append(DedupTask(
            sha256="", representative=entry.path,
            all_sources=[entry.path], size=entry.size,
            customer_type=entry.customer_type, batch_id=batch_id,
        ))
    plan.skipped_files = sum(t.skipped for t in plan.tasks)
    return plan
