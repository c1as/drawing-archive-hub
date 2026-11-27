"""契约层独立验证入口：python -m arch_contracts.verify [--approve]

输出契约冻结状态与接口清单；--approve 用于在评审后更新基线。
对应开发计划 1.4 节的独立验证入口（Arch.Contracts 的契约冻结测试）。
"""
from __future__ import annotations

import sys

from . import CONTRACT_VERSION, __version__
from .freeze import save_baseline, verify_frozen
from .protocols import CONTRACT_INTERFACES


def main() -> int:
    args = sys.argv[1:]
    if "--approve" in args:
        save_baseline()
        print("已更新契约基线 contract_baseline.json（请随变更一并提交）")
        return 0

    result = verify_frozen()
    print(f"Arch.Contracts v{__version__} / 契约版本 {CONTRACT_VERSION}")
    print(f"登记接口数：{len(CONTRACT_INTERFACES)}")
    print(f"冻结校验：{'通过' if result['ok'] else '失败'}（{result.get('reason')}）")
    if result.get("added_interfaces"):
        print("新增接口（提示）：", ", ".join(result["added_interfaces"]))
    for name, diff in result.get("changed_interfaces", {}).items():
        print(f"  [变更] {name}: -{diff['removed']} +{diff['added']}")
    for name in result.get("removed_interfaces", []):
        print(f"  [删除] {name}")
    if not result["ok"]:
        print("\n提示：接口变更需评审通过后运行 `python -m arch_contracts.verify --approve` 更新基线")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
