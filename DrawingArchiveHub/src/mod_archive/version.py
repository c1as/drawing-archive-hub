"""版本判定策略：第一版遇到同名不同内容一律转人工，不自动覆盖。"""
from __future__ import annotations

from arch_contracts import DrawingCandidate, VersionDecision, VersionDecisionKind, VersionPolicy


class DefaultVersionPolicy(VersionPolicy):
    """规则：候选≤1→新归档；全同哈希→重复；有不同哈希→转人工。

    candidates 含历史版本 + 当前文件；仅 1 个说明无历史，是新文件。
    """

    def decide(self, candidates: list[DrawingCandidate]) -> VersionDecision:
        if len(candidates) <= 1:
            return VersionDecision(kind=VersionDecisionKind.ARCHIVE, reason="无历史版本，新归档")
        hashes = {c.sha256 for c in candidates}
        if len(hashes) == 1:
            return VersionDecision(
                kind=VersionDecisionKind.DUPLICATE, chosen=candidates[0], reason="内容相同"
            )
        return VersionDecision(
            kind=VersionDecisionKind.REVIEW, reason=f"同名不同内容({len(hashes)} 个版本),转人工", confidence=0.5
        )


def build_version_policy(name: str = "default") -> VersionPolicy:
    return {"default": DefaultVersionPolicy}[name]()
