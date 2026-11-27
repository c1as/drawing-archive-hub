"""命名规则：按零件号生成归档文件名/目录，可换。实现 Arch.Contracts.NamingRule。"""
from __future__ import annotations

import re

from arch_contracts import NamingRule, RecognizedDrawing


class PartNumberNamingRule(NamingRule):
    """目录按零件号前两段，文件名 = 零件号_页码.pdf。"""

    def name(self, drawing: RecognizedDrawing) -> str:
        pn = re.sub(r"[^A-Za-z0-9_-]", "_", drawing.part_number.value)
        parts = pn.split("-")
        folder = "-".join(parts[:2]) if len(parts) >= 2 else pn
        return f"{folder}/{pn}_p{drawing.page.page_index + 1:03d}.pdf"


def build_naming_rule(name: str = "part_number") -> NamingRule:
    return {"part_number": PartNumberNamingRule}[name]()
