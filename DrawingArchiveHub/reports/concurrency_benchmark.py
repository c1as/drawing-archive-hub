"""L2-4 并发压测：并发 1/2/4 提交 /ocr，测稳定性与耗时曲线。

用法：python reports/concurrency_benchmark.py
前置：OCR 服务以 paddle 真引擎运行于 8811，reports/dpi_images/200/ 有 6 张渲染图。
方法：每档固定 8 次请求（6 张图纸 + 前 2 张重复），ThreadPoolExecutor 同时提交，
      记录墙钟耗时、单请求 P50/P95、吞吐、成功率、零件号命中率。
"""
from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime

OCR_URL = os.getenv("OCR_URL", "http://127.0.0.1:8811/ocr")
SRC = r"D:/workbuuddy工作区/图纸识别归档中枢-V3.0/DrawingArchiveHub/reports/dpi_images/200"
OUT = r"D:/workbuuddy工作区/图纸识别归档中枢-V3.0/DrawingArchiveHub/reports"
LEVELS = (1, 2, 4)
REPEATS = (0, 1)  # 6 张图 + 前 2 张重复 = 8 请求/档


def call_ocr(path: str, gt: str) -> dict:
    boundary = "----conc" + uuid.uuid4().hex
    with open(path, "rb") as f:
        image = f.read()
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="image"; filename="page.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode() + image + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="dpi"\r\n\r\n'
        "200\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="preprocess"\r\n\r\n'
        f"false\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(
        OCR_URL, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            raw = resp.read().decode()
            status = resp.status
        data = json.loads(raw)
        ok = status == 200 and isinstance(data.get("text"), str)
        hit = bool(gt and gt in re.findall(r"TD?\d+[A-Z]?\d*", data.get("text", "").upper()))
        return {"seconds": time.perf_counter() - t0, "ok": ok, "hit": hit,
                "confidence": round(data.get("confidence", 0), 4), "status": status}
    except Exception as e:
        return {"seconds": time.perf_counter() - t0, "ok": False, "hit": False,
                "confidence": 0, "status": type(e).__name__ + ": " + str(e)[:80]}


def percentile(xs: list[float], p: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 3)


def main() -> None:
    images = sorted(glob.glob(os.path.join(SRC, "*.png")))
    originals = sorted(glob.glob(r"D:/workbuuddy工作区/ocr/*.pdf"))
    if not images:
        raise SystemExit("未找到 200 DPI 渲染图：" + SRC)
    gts = []
    for p in originals:
        m = re.search(r"TD?\d+[A-Z]?\d*", os.path.basename(p).upper())
        gts.append(m.group(0) if m else "")
    results = {}
    for level in LEVELS:
        tasks = [(images[i % len(images)], gts[i % len(images)])
                 for i in range(len(images) + len(REPEATS))]
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=level) as ex:
            rows = list(ex.map(lambda t: call_ocr(*t), tasks))
        wall = time.perf_counter() - t0
        secs = [r["seconds"] for r in rows]
        ok = sum(r["ok"] for r in rows)
        results[level] = {
            "wall_seconds": round(wall, 3),
            "avg_seconds": round(statistics.mean(secs), 3),
            "p50_seconds": percentile(secs, 0.5),
            "p95_seconds": percentile(secs, 0.95),
            "max_seconds": round(max(secs), 3),
            "throughput_rps": round(len(rows) / wall, 3),
            "success": ok,
            "total": len(rows),
            "hit_rate": round(sum(r["hit"] for r in rows) / len(rows), 4),
            "avg_confidence": round(statistics.mean(r["confidence"] for r in rows if r["ok"]), 4),
            "errors": [r["status"] for r in rows if not r["ok"]],
        }
        s = results[level]
        print(f"并发={level}: 墙钟={s['wall_seconds']}s 吞吐={s['throughput_rps']}req/s "
              f"P50={s['p50_seconds']}s P95={s['p95_seconds']}s "
              f"成功={s['success']}/{s['total']} 命中={s['hit_rate']*100:.0f}%")

    base = results[1]["wall_seconds"]
    for level in LEVELS:
        results[level]["speedup_vs_c1"] = round(base / results[level]["wall_seconds"], 2)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(OUT, f"concurrency_benchmark_{ts}.json")
    md_path = os.path.join(OUT, f"concurrency_benchmark_{ts}.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"generated": ts, "engine": "paddle", "dpi": 200,
                   "requests_per_level": 8, "results": results}, f, ensure_ascii=False, indent=2)

    lines = [
        "# L2-4 并发压测报告", "",
        f"- 时间：{ts}　引擎：paddle　DPI：200　每档请求数：8（6 张真实图纸 + 前 2 张重复）",
        "- 方法：ThreadPoolExecutor 同时提交，客户端墙钟计时；服务端单进程 uvicorn。",
        "- 命中判定：OCR 文本含文件名中的零件号（ground truth）。", "",
        "## 汇总", "",
        "| 并发 | 墙钟耗时 | 吞吐 | P50 | P95 | 最慢 | 加速比 | 成功 | 命中 | 平均置信度 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for level in LEVELS:
        s = results[level]
        lines.append(
            f"| {level} | {s['wall_seconds']}s | {s['throughput_rps']} req/s | {s['p50_seconds']}s | "
            f"{s['p95_seconds']}s | {s['max_seconds']}s | {s['speedup_vs_c1']}x | "
            f"{s['success']}/{s['total']} | {s['hit_rate']*100:.0f}% | {s['avg_confidence']:.3f} |"
        )
    max_speedup = max(results[l]["speedup_vs_c1"] for l in LEVELS)
    all_ok = all(v["success"] == v["total"] for v in results.values())
    if max_speedup < 1.2:
        verdict = (f"并发未带来吞吐提升（最大加速比 {max_speedup}x < 1.2x），P50 随并发近似线性增长，"
                   "请求实际排队串行执行。推荐 `concurrency_limit=1`（单进程 + 队列），"
                   "扩容需多 worker/多进程而非提高单进程并发。")
    else:
        best = max(LEVELS, key=lambda l: results[l]["throughput_rps"])
        verdict = (f"并发有吞吐收益，推荐 `concurrency_limit={best}`"
                   f"（最高吞吐 {results[best]['throughput_rps']} req/s）。")
    lines += ["", "## 结论与建议", "",
              f"- 稳定性：{'全部请求成功，无 5xx/超时' if all_ok else '存在失败请求，见错误明细'}",
              f"- {verdict}"]
    errs = [(k, v["errors"]) for k, v in results.items() if v["errors"]]
    lines += ["", "## 错误明细", ""]
    lines += [f"- 并发 {k}: {e}" for k, e in errs] if errs else ["- 无错误"]
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\n报告：{md_path}\n数据：{json_path}")


if __name__ == "__main__":
    main()
