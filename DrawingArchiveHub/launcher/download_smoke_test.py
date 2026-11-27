"""下载器冒烟测试：正常下载、断点续传、SHA256 失败、安全更新保留数据。"""
from __future__ import annotations

import hashlib
import http.server
import shutil
import threading
import zipfile
from pathlib import Path

import downloader

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
SRC_DIR = HERE / "_dl_test_src"
DOWNLOAD_DIR = HERE / "_dl_downloads"
BACKUP_DIR = SRC_DIR / "backups"
PAYLOAD = (b"DrawingArchiveHub download smoke test\n" * 8192)

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


class RangeHandler(http.server.BaseHTTPRequestHandler):
    payload_path = SRC_DIR / "update_probe.bin"

    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.payload_path.read_bytes()
        header = self.headers.get("Range", "")
        if header.startswith("bytes="):
            start = int(header[6:].split("-")[0])
            chunk = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
        else:
            chunk = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(chunk)


def main() -> int:
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    SRC_DIR.joinpath("update_probe.bin").write_bytes(PAYLOAD)
    expected = hashlib.sha256(PAYLOAD).hexdigest()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/update_probe.bin"

    try:
        last_progress = [0, 0, 0.0]
        result = downloader.download(
            url, DOWNLOAD_DIR, filename="normal.bin", expected_sha256=expected,
            progress=lambda d, t, s: last_progress.__setitem__(slice(None), (d, t, s)),
        )
        ok = Path(result["path"]).stat().st_size == len(PAYLOAD) and result["sha256"] == expected
        record("正常下载 + SHA256 校验", ok, f"{result['bytes']} bytes")
        record("进度回调", last_progress[0] == last_progress[1] == len(PAYLOAD))

        # 断点续传：预置 .part，服务器返回 206
        final = DOWNLOAD_DIR / "resume.bin"
        part = final.with_name(final.name + ".part")
        part.write_bytes(PAYLOAD[:100_000])
        result2 = downloader.download(url, DOWNLOAD_DIR, filename="resume.bin", expected_sha256=expected)
        record("Range 断点续传", result2["resumed"] and Path(result2["path"]).read_bytes() == PAYLOAD)

        # 校验失败
        try:
            downloader.download(url, DOWNLOAD_DIR, filename="bad.bin", expected_sha256="0" * 64)
            record("SHA256 不匹配时拒绝", False)
        except ValueError as exc:
            record("SHA256 不匹配时拒绝", "SHA256 不匹配" in str(exc))

        # 安全更新：更新包含 src 文件 + 试图覆盖 data 文件
        sentinel = BASE / "data" / "_update_probe_sentinel.txt"
        sentinel.write_text("DO-NOT-TOUCH", encoding="utf-8")
        update_zip = SRC_DIR / "fake_update.zip"
        with zipfile.ZipFile(update_zip, "w") as archive:
            archive.writestr("src/update_probe.txt", "updated by smoke test")
            archive.writestr("data/_update_probe_sentinel.txt", "POISON")
        updated = downloader.apply_update(update_zip, BASE, backup_dir=BACKUP_DIR)
        probe = BASE / "src" / "update_probe.txt"
        record("更新包写入程序文件", probe.is_file() and probe.read_text(encoding="utf-8") == "updated by smoke test")
        record("data 目录受保护", sentinel.read_text(encoding="utf-8") == "DO-NOT-TOUCH")
        record("更新前自动备份", Path(updated["backup"]).is_file(), Path(updated["backup"]).name)
        return 0 if all(ok for _, ok, _ in results) else 1
    finally:
        server.shutdown()
        for path in [
            BASE / "src" / "update_probe.txt",
            BASE / "data" / "_update_probe_sentinel.txt",
        ]:
            path.unlink(missing_ok=True)
        for folder in [SRC_DIR, DOWNLOAD_DIR]:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
