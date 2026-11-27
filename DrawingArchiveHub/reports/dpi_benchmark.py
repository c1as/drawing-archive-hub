"""L2-3 DPI 三档跑图基准：150/200/300 对真实图纸，记录识别率×耗时。

用法：python reports/dpi_benchmark.py
前置：OCR 服务以 paddle 真引擎运行于 8811。
"""
from __future__ import annotations

import glob
import json
import os
import re
import time
import urllib.request
import uuid
from difflib import SequenceMatcher
from datetime import datetime

OCR_URL = os.getenv("OCR_URL", "http://127.0.0.1:8811/ocr")
# 三档均由 pymupdf 按真实 DPI 渲染（尺寸不同）；服务端 preprocess=false 关闭二次缩放。
SRC = r"D:/workbuuddy工作区/图纸识别归档中枢-V3.0/DrawingArchiveHub/reports/dpi_images"
OUT = r"D:/workbuuddy工作区/图纸识别归档中枢-V3.0/DrawingArchiveHub/reports"
DPI_LEVELS = (150, 200, 300)


def gt_of(name: str) -> str:
    m = re.search(r"(TD?\d+[A-Z]?\d*)", name.upper())
    return m.group(1) if m else ""


def call_ocr(path: str, dpi: int) -> tuple[float, dict]:
    boundary = "----dpi" + uuid.uuid4().hex
    with open(path, "rb") as f:
        image = f.read()
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="image"; filename="page.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode() + image + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="dpi"\r\n\r\n'
        f"{dpi}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="preprocess"\r\n\r\n'
        f"false\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(
        OCR_URL, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode())
    return time.perf_counter() - t0, data


def hit_info(gt: str, text: str) -> tuple[bool, bool, list[str]]:
    cands = re.findall(r"TD?\d+[A-Z]?\d*", text.upper())
    exact = gt in cands
    fuzzy = any(SequenceMatcher(None, gt, c).ratio() >= 0.85 for c in cands)
    return exact, fuzzy, sorted(set(cands))[:6]


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    # 原始图纸文件名（含零件号），按渲染时的排序下标对应
    originals = sorted(glob.glob(r"D:/workbuuddy工作区/ocr/*.pdf"))
    gt_list = [gt_of(os.path.basename(p)) for p in originals]
    rows = []
    print(f"共 {len(gt_list)} 份图纸 × {len(DPI_LEVELS)} 档 = {len(gt_list)*len(DPI_LEVELS)} 次识别")
    for idx, gt in enumerate(gt_list, start=1):
        for dpi in DPI_LEVELS:
            img = os.path.join(SRC, str(dpi), f"{idx}.png")
            elapsed, data = call_ocr(img, dpi)
            exact, fuzzy, cands = hit_info(gt, data["text"])
            row = {
                "image": os.path.basename(originals[idx - 1]), "gt": gt, "dpi": dpi,
                "seconds": round(elapsed, 3),
                "confidence": round(data["confidence"], 4),
                "lines": len(data["boxes"]),
                "exact": exact, "fuzzy": fuzzy,
                "candidates": cands,
            }
            rows.append(row)
            flag = "OK" if exact else ("~" if fuzzy else "MISS")
            print(f"  {flag:4s} {gt:16s} dpi={dpi:3d} {elapsed:5.2f}s conf={data['confidence']:.3f} "
                  f"lines={len(data['boxes']):3d}")

    # 汇总
    summary = {}
    for dpi in DPI_LEVELS:
        subset = [r for r in rows if r["dpi"] == dpi]
        n = len(subset)
        summary[dpi] = {
            "avg_seconds": round(sum(r["seconds"] for r in subset) / n, 3),
            "min_seconds": min(r["seconds"] for r in subset),
            "max_seconds": max(r["seconds"] for r in subset),
            "avg_confidence": round(sum(r["confidence"] for r in subset) / n, 4),
            "exact_rate": round(sum(r["exact"] for r in subset) / n, 4),
            "fuzzy_rate": round(sum(r["fuzzy"] for r in subset) / n, 4),
            "avg_lines": round(sum(r["lines"] for r in subset) / n, 1),
        }

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(OUT, f"dpi_benchmark_{ts}.json")
    md_path = os.path.join(OUT, f"dpi_benchmark_{ts}.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"generated": ts, "engine": "paddle", "rows": rows, "summary": summary},
                  f, ensure_ascii=False, indent=2)

    lines = [
        "# L2-3 DPI 三档跑图基准",
        "",
        f"- 时间：{ts}　引擎：paddle　样本：{len(gt_list)} 份真实图纸",
        f"- 标注来源：PDF 文件名中的零件号（ground truth）",
        f"- 方法论：pymupdf 按 150/200/300 真实 DPI 渲染（1241/1654/2481 宽），服务端 preprocess=false 关闭二次缩放",
        f"- 命中判定：exact=候选号完全一致；fuzzy=相似度≥0.85",
        "",
        "## 汇总",
        "",
        "| DPI | 平均耗时 | 最快/最慢 | 平均置信度 | 精确命中 | 模糊命中 | 平均行数 |",
        "|---|---|---|---|---|---|---|",
    ]
    for dpi in DPI_LEVELS:
        s = summary[dpi]
        lines.append(
            f"| {dpi} | {s['avg_seconds']}s | {s['min_seconds']}/{s['max_seconds']}s | "
            f"{s['avg_confidence']:.3f} | {s['exact_rate']*100:.1f}% | "
            f"{s['fuzzy_rate']*100:.1f}% | {s['avg_lines']} |"
        )
    lines += ["", "## 逐图明细", "", "| 图纸 | GT | DPI | 耗时 | 置信度 | 行数 | 判定 | 候选 |",
              "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        flag = "OK" if r["exact"] else ("~" if r["fuzzy"] else "MISS")
        lines.append(
            f"| {r['image'][:32]} | {r['gt']} | {r['dpi']} | {r['seconds']}s | "
            f"{r['confidence']:.3f} | {r['lines']} | {flag} | {','.join(r['candidates'])} |"
        )
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print("\n汇总：")
    for dpi in DPI_LEVELS:
        s = summary[dpi]
        print(f"  dpi={dpi}: {s['avg_seconds']}s conf={s['avg_confidence']:.3f} "
              f"exact={s['exact_rate']*100:.1f}% fuzzy={s['fuzzy_rate']*100:.1f}%")
    print(f"\n报告：{md_path}\n数据：{json_path}")


if __name__ == "__main__":
    main()
