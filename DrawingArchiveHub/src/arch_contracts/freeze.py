"""契约冻结：对接口的公开方法签名做哈希快照，变更需显式批准。

机制：
- snapshot() 采集所有 CONTRACT_INTERFACES 的方法签名（名称 + 参数 + 注解）。
- 基线存于同目录 contract_baseline.json；首次用 save_baseline() 生成。
- verify_frozen() 比对当前快照与基线：新增接口=警告，删除/改签名=失败（除非重新批准）。
- 改接口的正确流程：评审通过 → 调用 save_baseline() 更新基线 → 提交时带上基线变更。
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
from typing import Any

from .protocols import CONTRACT_INTERFACES

_BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contract_baseline.json")


def _normalize(annotation: Any) -> str:
    """把注解规范化为稳定字符串（去掉 typing. 前缀差异）。"""
    text = str(annotation).replace("typing.", "")
    for token in ("staticmethod", "classmethod"):
        text = text.replace(token, "")
    return " ".join(text.split())


def _method_sig(member: Any) -> str:
    sig = inspect.signature(member)
    params = ", ".join(
        f"{name}:{_normalize(p.annotation)}" for name, p in sig.parameters.items()
        if name != "self"
    )
    return f"{member.__name__}({params})->{_normalize(sig.return_annotation)}"


def snapshot() -> dict[str, list[str]]:
    """采集当前所有契约接口的方法签名。"""
    result: dict[str, list[str]] = {}
    for iface in CONTRACT_INTERFACES:
        methods = []
        for name, member in vars(iface).items():
            if name.startswith("_") or not callable(member):
                continue
            try:
                methods.append(_method_sig(member))
            except (ValueError, TypeError):
                methods.append(name)  # 解析失败的降级为名字，仍可比对
        result[iface.__name__] = sorted(methods)
    return result


def _fingerprint(obj: dict[str, list[str]]) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def save_baseline() -> dict[str, list[str]]:
    """（重新）生成基线——仅在接口评审批准后调用。"""
    snap = snapshot()
    payload = {"fingerprint": _fingerprint(snap), "interfaces": snap}
    with open(_BASELINE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return snap


def verify_frozen() -> dict:
    """比对当前快照与基线，返回结构化校验结果。

    ok=False 表示接口发生未批准变更（删除接口 / 删方法 / 改签名）。
    """
    if not os.path.isfile(_BASELINE):
        return {"ok": False, "reason": "baseline_missing",
                "hint": "调用 save_baseline() 生成基线并提交版本库"}
    with open(_BASELINE, encoding="utf-8") as f:
        payload = json.load(f)
    base: dict[str, list[str]] = payload["interfaces"]
    current = snapshot()

    added_ifaces = sorted(set(current) - set(base))
    removed_ifaces = sorted(set(base) - set(current))
    changed: dict[str, dict] = {}
    for name in sorted(set(current) & set(base)):
        removed_methods = sorted(set(base[name]) - set(current[name]))
        added_methods = sorted(set(current[name]) - set(base[name]))
        if removed_methods or added_methods:
            changed[name] = {"removed": removed_methods, "added": added_methods}

    ok = not removed_ifaces and not changed
    return {
        "ok": ok,
        "interface_count": len(current),
        "fingerprint": _fingerprint(current),
        "baseline_fingerprint": payload.get("fingerprint"),
        "added_interfaces": added_ifaces,   # 新增接口仅提示，不算破坏
        "removed_interfaces": removed_ifaces,
        "changed_interfaces": changed,
        "reason": "unapproved_change" if not ok else "ok",
    }
