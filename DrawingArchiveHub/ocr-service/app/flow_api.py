"""总体流程定义：读取/保存/恢复默认流程，供工作台流程编辑器使用。

默认定义来自用户提供的《总体流程》文档；编辑后落盘到 FLOW_FILE（默认 data/flow_definition.json）。
只做流程元数据管理，不直接改变运行时管线行为。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .errors import BadRequest

KINDS = ("start", "process", "decision", "note", "end")
KIND_LABELS = {
    "start": "起点", "process": "处理", "decision": "判定/分支",
    "note": "说明", "end": "终点",
}

# 画布中心坐标（SVG viewBox 0 0 1400 820），旧定义没有坐标时按序回退到这些位置。
_DEFAULT_POSITIONS = (
    (95, 205), (245, 205), (395, 205),
    (560, 145), (560, 300), (720, 300), (880, 300),
    (1080, 430), (1230, 430),
    (720, 70), (1230, 620),
)


def _coord(value: Any, fallback: float, limit: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = fallback
    if num != num:
        num = fallback
    return round(max(40.0, min(limit, num)), 1)


def flow_file() -> Path:
    return Path(os.environ.get("FLOW_FILE", "data/flow_definition.json")).resolve()


def default_definition() -> dict[str, Any]:
    """按用户文档逐条落节点与分支；描述中如实标注尚未实现的环节。"""
    return {
        "version": 1,
        "source": "用户提供的《总体流程》文档",
        "nodes": [
            {"id": "n1", "kind": "start", "title": "建立客户库",
             "desc": "每个客户一个库，库下可挂多个真实存放地址；源目录只读。"},
            {"id": "n2", "kind": "process", "title": "添加图纸存放地址",
             "desc": "本地目录 / UNC / HTTP 索引，保存到客户库。"},
            {"id": "n3", "kind": "process", "title": "自动扫描图纸目录",
             "desc": "剔除与 PDF 无关文件；默认仅收 .pdf。"},
            {"id": "n4", "kind": "decision", "title": "流程 A · 单页按图号自动归档",
             "desc": "单 PDF 页且有明确图纸号 → 按图号格式归档入库；多版本相同 PDF 无归属 → 流程 B。"},
            {"id": "n5", "kind": "process", "title": "多页 PDF 拆页",
             "desc": "逐页渲染为单页 PDF；当前为光栅化，不保留原始矢量层。"},
            {"id": "n6", "kind": "note", "title": "复制好可以确认剪裁",
             "desc": "文档原文步骤；当前仅有自动标题栏裁剪，人工确认剪裁尚未实现。"},
            {"id": "n7", "kind": "decision", "title": "OCR 扫描确认图纸号",
             "desc": "未识别图号的页丢弃；其余按图号进入流程 A；无法确认进入人工确认。"},
            {"id": "n8", "kind": "decision", "title": "流程 B · 人工确认",
             "desc": "填写图纸号 / 划分客户 → 流程 A；确认版本号 → 流程 C；确认相同图纸丢弃。"},
            {"id": "n9", "kind": "process", "title": "流程 C · 多版本归档入库",
             "desc": "文档要求；当前版本策略对同名不同内容一律转人工，多版本归档尚未实现。"},
            {"id": "n10", "kind": "end", "title": "归档完成", "desc": "正式库落盘并写索引。"},
            {"id": "n11", "kind": "end", "title": "丢弃", "desc": "非图纸页 / 确认相同的重复图纸。"},
        ],
        "edges": [
            {"from": "n1", "to": "n2", "label": "建库后"},
            {"from": "n2", "to": "n3", "label": ""},
            {"from": "n3", "to": "n4", "label": "单页 PDF"},
            {"from": "n3", "to": "n5", "label": "多页 PDF"},
            {"from": "n4", "to": "n8", "label": "多版本相同 PDF 无归属"},
            {"from": "n4", "to": "n10", "label": "归档完成"},
            {"from": "n5", "to": "n6", "label": ""},
            {"from": "n6", "to": "n7", "label": ""},
            {"from": "n7", "to": "n4", "label": "图号确认"},
            {"from": "n7", "to": "n8", "label": "无法确认"},
            {"from": "n7", "to": "n11", "label": "未识别图号"},
            {"from": "n8", "to": "n4", "label": "填写图纸号 / 划分客户"},
            {"from": "n8", "to": "n9", "label": "确认版本号"},
            {"from": "n8", "to": "n11", "label": "确认相同图纸丢弃"},
            {"from": "n9", "to": "n4", "label": "多版本归档完成"},
        ],
    }


def _validate(doc: Any) -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise BadRequest("流程定义必须是对象")
    nodes, edges = doc.get("nodes"), doc.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise BadRequest("流程定义必须包含 nodes / edges 数组")
    if not nodes or len(nodes) > 60 or len(edges) > 120:
        raise BadRequest("节点数需 1~60，分支数不超过 120")

    ids: set[str] = set()
    clean_nodes: list[dict[str, Any]] = []
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise BadRequest(f"第 {i+1} 个节点格式错误")
        nid = str(node.get("id") or "").strip()
        title = str(node.get("title") or "").strip()
        kind = str(node.get("kind") or "process").strip()
        if not nid or nid in ids:
            raise BadRequest(f"节点 id 为空或重复：{nid!r}")
        if kind not in KINDS:
            raise BadRequest(f"未知节点类型 {kind!r}", {"supported": list(KINDS)})
        if not title:
            raise BadRequest(f"节点 {nid} 缺少标题")
        ids.add(nid)
        fx, fy = _DEFAULT_POSITIONS[len(clean_nodes)] if len(clean_nodes) < len(_DEFAULT_POSITIONS) else (
            120.0 + (len(clean_nodes) % 6) * 200.0, 120.0 + (len(clean_nodes) // 6) * 180.0,
        )
        clean_nodes.append({
            "id": nid, "kind": kind, "title": title[:120],
            "desc": str(node.get("desc") or "")[:1000],
            "x": _coord(node.get("x"), fx, 1360),
            "y": _coord(node.get("y"), fy, 780),
        })

    clean_edges: list[dict[str, str]] = []
    for i, edge in enumerate(edges):
        if not isinstance(edge, dict):
            raise BadRequest(f"第 {i+1} 条分支格式错误")
        src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
        if src not in ids or dst not in ids:
            raise BadRequest(f"分支 {i+1} 引用了不存在的节点", {"from": src, "to": dst})
        clean_edges.append({
            "from": src, "to": dst, "label": str(edge.get("label") or "")[:200],
        })

    return {
        "version": int(doc.get("version") or 1),
        "source": str(doc.get("source") or "自定义流程")[:200],
        "nodes": clean_nodes,
        "edges": clean_edges,
    }


def get_definition() -> dict[str, Any]:
    path = flow_file()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            doc = _validate(data)
        except (OSError, ValueError) as exc:
            raise BadRequest("流程定义文件损坏", {"path": str(path), "reason": type(exc).__name__}) from exc
    else:
        doc = default_definition()
    stat = path.stat() if path.is_file() else None
    doc["saved"] = bool(stat)
    doc["updated_at"] = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds") if stat else None
    doc["file"] = str(path)
    doc["kind_labels"] = KIND_LABELS
    return doc


def save_definition(doc: Any) -> dict[str, Any]:
    clean = _validate(doc)
    path = flow_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return get_definition()


def reset_definition() -> dict[str, Any]:
    return save_definition(default_definition())
