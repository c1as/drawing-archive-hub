"""非默认端口冒烟测试：验证 OCR_PORT 改为 8812 后全链路仍可用。

覆盖：
1. /health 在新端口响应；
2. 根页面注入真实端口标记，前端 OCR_BASE 走同源；
3. CORS 放行新端口来源；
4. settings.local_base_url 从 OCR_PORT 派生；
5. /api/pdf/auto-archive 的服务内自调用 /ocr 走新端口（真 PDF + 真引擎）。

测试数据写入 launcher/_port_test_data/，不碰正式 data 目录。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
SERVICE_DIR = BASE / "ocr-service"
PY_EXE = SERVICE_DIR / "runtime" / "python" / "python.exe"
TEST_DATA = HERE / "_port_test_data"
TEST_LOG = HERE / "_port_test_service.log"
SAMPLE_PDF = BASE / "data" / "test_pdfs" / "真实两页.pdf"
PORT = 8812
BASE_URL = f"http://127.0.0.1:{PORT}"

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def request(path: str, *, data: bytes | None = None, headers: dict | None = None,
            method: str | None = None, timeout: int = 30):
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, dict(resp.headers), resp.read()


def wait_health(proc: subprocess.Popen, timeout: int = 150) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            print("服务进程提前退出，日志尾部：")
            print(TEST_LOG.read_text(encoding="utf-8", errors="replace")[-2000:])
            return None
        try:
            status, _, body = request("/health", timeout=2)
            if status == 200:
                return json.loads(body.decode("utf-8", "replace"))
        except Exception:
            pass
        time.sleep(1)
    return None


def multipart_pdf(pdf: bytes, batch_id: str) -> tuple[bytes, dict]:
    boundary = "----portsmoke" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="sample.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + pdf + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="batch_id"\r\n\r\n'
        f"{batch_id}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="min_confidence"\r\n\r\n'
        "0.5\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


def main() -> int:
    # 每次跑用独立数据目录，避免上一轮归档的图号触发版本去重导致 kept=0
    run_data = TEST_DATA / (time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6])
    run_data.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "OCR_ENGINE": "paddle",
        "OCR_HOST": "127.0.0.1",
        "OCR_PORT": str(PORT),
        "WORKFLOW_DB": str(run_data / "workflow.db"),
        "ARCHIVE_ROOT": str(run_data / "archive"),
    })
    with TEST_LOG.open("w", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            [str(PY_EXE), "run.py"], cwd=str(SERVICE_DIR), env=env,
            stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    try:
        health = wait_health(proc)
        record("新端口 /health 响应", bool(health),
               f"engine={(health or {}).get('engine', {}).get('engine')}" if health else "无响应")
        if not health:
            return 1

        probe = subprocess.run(
            [str(PY_EXE), "-c",
             "from app.config import settings; print(settings.local_base_url)"],
            cwd=str(SERVICE_DIR), env=env, capture_output=True, text=True,
        )
        local_url = probe.stdout.strip()
        record("settings.local_base_url 派生端口",
               probe.returncode == 0 and local_url.endswith(f":{PORT}"), local_url)

        _, _, root_html = request("/", timeout=10)
        root = root_html.decode("utf-8", "replace")
        record("根页面注入端口标记", f"window.__OCR_SERVICE_PORT__={PORT};" in root)
        record("前端 OCR_BASE 走同源",
               "window.__OCR_SERVICE_PORT__ ? location.origin" in root)

        cors_req = urllib.request.Request(
            BASE_URL + "/health", method="OPTIONS",
            headers={"Origin": BASE_URL, "Access-Control-Request-Method": "GET"},
        )
        try:
            with urllib.request.urlopen(cors_req, timeout=10) as resp:
                allow = resp.headers.get("Access-Control-Allow-Origin", "")
            record("CORS 放行新端口", allow == BASE_URL, allow)
        except urllib.error.HTTPError as exc:
            record("CORS 放行新端口", False, f"HTTP {exc.code}")

        if not SAMPLE_PDF.is_file():
            record("样本 PDF", False, str(SAMPLE_PDF))
            return 1
        body, headers = multipart_pdf(SAMPLE_PDF.read_bytes(), "PORT-SMOKE-001")
        status, _, payload = request(
            "/api/pdf/auto-archive", data=body, headers=headers, timeout=180
        )
        data = json.loads(payload.decode("utf-8", "replace"))
        pages = data.get("total_pages", data.get("pages"))
        kept = data.get("kept", data.get("kept_pages"))
        record("自调用 /ocr 走新端口", status == 200 and bool(kept),
               f"HTTP {status}, pages={pages}, kept={kept}")
        return 0 if all(ok for _, ok, _ in results) else 1
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        print(f"[清理] 已停止 8812 测试进程 PID={proc.pid}")


if __name__ == "__main__":
    sys.exit(main())
