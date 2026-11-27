"""GitHub Releases / WebDAV 更新源冒烟测试（本地模拟服务器，不联网）。"""
from __future__ import annotations

import hashlib
import http.server
import json
import shutil
import threading
from pathlib import Path

import downloader
from update_sources import GitHubSource, WebDAVSource

HERE = Path(__file__).resolve().parent
TMP = HERE / "_source_test"
PAYLOAD = b"GitHub + WebDAV update source smoke test\n" * 4096
SHA = hashlib.sha256(PAYLOAD).hexdigest()
SEEN_HEADERS: list[dict] = []

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def _send(self, body: bytes, content_type: str = "application/octet-stream", range_header: str = ""):
        if range_header.startswith("bytes="):
            start = int(range_header[6:].split("-")[0])
            chunk = body[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(body)-1}/{len(body)}")
        else:
            chunk = body
            self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)

    def do_GET(self):
        SEEN_HEADERS.append(dict(self.headers))
        path = self.path
        if path == "/repos/acme/hub/releases/latest":
            body = json.dumps({
                "tag_name": "v1.2.0",
                "assets": [
                    {"name": "manifest.json", "url": self.base + "/assets/manifest.json", "size": 200},
                    {"name": "hub_1.2.0.zip", "url": self.base + "/assets/hub_1.2.0.zip", "size": len(PAYLOAD)},
                ],
            }).encode()
            return self._send(body, "application/json")
        if path == "/assets/manifest.json" or path == "/dav/manifest.json":
            body = json.dumps({
                "version": "1.2.0", "file": "hub_1.2.0.zip", "sha256": SHA,
                "size": len(PAYLOAD), "notes": "smoke test",
            }).encode()
            return self._send(body, "application/json")
        if path in ("/assets/hub_1.2.0.zip", "/dav/hub_1.2.0.zip"):
            return self._send(PAYLOAD, range_header=self.headers.get("Range", ""))
        self.send_error(404)

    def do_PROPFIND(self):
        SEEN_HEADERS.append(dict(self.headers))
        if not self.path.startswith("/dav"):
            self.send_error(404)
            return
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:multistatus xmlns:d="DAV:">'
            f'<d:response><d:href>{self.base}/dav/manifest.json</d:href></d:response>'
            f'<d:response><d:href>{self.base}/dav/hub_1.2.0.zip</d:href></d:response>'
            '</d:multistatus>'
        ).encode()
        self._send(body, "application/xml")


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    downloads = TMP / "downloads"
    try:
        github = GitHubSource("acme", "hub", token="TESTTOKEN", api_base=base)
        info = github.latest()
        record("GitHub 解析 Release", info.version == "1.2.0" and info.sha256 == SHA and info.name == "hub_1.2.0.zip")
        result = downloader.download(info.url, downloads, filename="gh.zip",
                                     extra_headers=info.headers, expected_sha256=info.sha256)
        record("GitHub 更新包下载+校验", Path(result["path"]).read_bytes() == PAYLOAD)
        record("GitHub Bearer token 已携带",
               any(h.get("Authorization") == "Bearer TESTTOKEN" for h in SEEN_HEADERS))

        webdav = WebDAVSource(base + "/dav/", username="user", password="pass")
        info2 = webdav.latest()
        record("WebDAV PROPFIND 解析", info2.version == "1.2.0" and info2.sha256 == SHA)
        result2 = downloader.download(info2.url, downloads, filename="dav.zip",
                                      extra_headers=info2.headers, expected_sha256=info2.sha256)
        record("WebDAV 更新包下载+校验", Path(result2["path"]).read_bytes() == PAYLOAD)
        expected_basic = "Basic " + __import__("base64").b64encode(b"user:pass").decode()
        record("WebDAV Basic Auth 已携带",
               any(h.get("Authorization") == expected_basic for h in SEEN_HEADERS))
        return 0 if all(ok for _, ok, _ in results) else 1
    finally:
        server.shutdown()
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
