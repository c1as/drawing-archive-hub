"""更新源：GitHub Releases 与 WebDAV。

统一输出 ReleaseInfo，供启动器填入下载地址、认证头与 SHA256。
只做拉取（下载），不向任何外部通道上传。
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

USER_AGENT = "DrawingArchiveHub-Launcher/1.0"
MANIFEST_NAMES = ("manifest.json", "update-manifest.json")


@dataclass
class ReleaseInfo:
    version: str
    name: str
    url: str
    headers: dict = field(default_factory=dict)
    sha256: str = ""
    size: int = 0
    notes: str = ""
    source: str = ""


def _request(url: str, headers: dict | None = None, *, method: str = "GET",
             data: bytes | None = None, timeout: int = 20):
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.headers, response.read()


def _parse_manifest(raw: bytes) -> dict:
    try:
        manifest = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise ValueError(f"更新清单不是合法 JSON：{exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("更新清单必须是 JSON 对象")
    return manifest


class GitHubSource:
    """GitHub Releases：支持 latest 或指定 tag，可选 Bearer token。"""

    def __init__(self, owner: str, repo: str, token: str = "", asset_pattern: str = "",
                 tag: str = "", api_base: str = "https://api.github.com") -> None:
        self.owner = owner.strip().strip("/")
        self.repo = repo.strip().strip("/")
        self.token = token.strip()
        self.asset_pattern = asset_pattern.strip() or r"\.zip$"
        self.tag = tag.strip()
        self.api_base = api_base.rstrip("/")
        if not self.owner or not self.repo:
            raise ValueError("请填写 GitHub 仓库，格式 owner/repo")

    def _headers(self, *, octet_stream: bool = False) -> dict:
        headers = {
            "Accept": "application/octet-stream" if octet_stream else "application/vnd.github+json"
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def latest(self) -> ReleaseInfo:
        if self.tag:
            endpoint = (
                f"{self.api_base}/repos/{self.owner}/{self.repo}/"
                f"releases/tags/{urllib.parse.quote(self.tag)}"
            )
        else:
            endpoint = f"{self.api_base}/repos/{self.owner}/{self.repo}/releases/latest"
        _, raw = _request(endpoint, self._headers())
        release = json.loads(raw.decode("utf-8", "replace"))
        assets = release.get("assets") or []
        if not assets:
            raise ValueError("该 Release 没有可下载附件")

        manifest = None
        for asset in assets:
            if asset.get("name", "").lower() in MANIFEST_NAMES:
                _, manifest_raw = _request(asset["url"], self._headers(octet_stream=True))
                manifest = _parse_manifest(manifest_raw)
                break

        wanted = (manifest or {}).get("file")
        target = next((a for a in assets if a.get("name") == wanted), None) if wanted else None
        if target is None:
            candidates = [
                a for a in assets
                if re.search(self.asset_pattern, a.get("name", ""), re.IGNORECASE)
            ]
            target = candidates[0] if candidates else None
        if target is None:
            raise ValueError(f"未匹配到更新包（匹配规则：{self.asset_pattern}）")

        return ReleaseInfo(
            version=(manifest or {}).get("version") or release.get("tag_name", ""),
            name=target.get("name", ""),
            url=target["url"],
            headers=self._headers(octet_stream=True),
            sha256=(manifest or {}).get("sha256", ""),
            size=int(target.get("size") or (manifest or {}).get("size") or 0),
            notes=(manifest or {}).get("notes") or release.get("body", "")[:300],
            source="github",
        )


class WebDAVSource:
    """WebDAV：PROPFIND 列目录，Basic Auth，支持清单或直接指向 zip。"""

    def __init__(self, url: str, username: str = "", password: str = "",
                 manifest_name: str = "manifest.json") -> None:
        self.url = url.strip()
        self.username = username.strip()
        self.password = password
        self.manifest_name = manifest_name.strip() or "manifest.json"
        if not self.url:
            raise ValueError("请填写 WebDAV 地址")

    def _headers(self) -> dict:
        if not self.username:
            return {}
        token = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {token}"}

    def _list_files(self) -> list[str]:
        body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<d:propfind xmlns:d="DAV:"><d:prop><d:href/><d:getcontentlength/></d:prop></d:propfind>'
        )
        headers = {**self._headers(), "Depth": "1", "Content-Type": "application/xml"}
        _, raw = _request(self.url, headers, method="PROPFIND", data=body)
        root = ET.fromstring(raw)
        base = self.url if self.url.endswith("/") else self.url + "/"
        files: list[str] = []
        for element in root.iter("{DAV:}href"):
            href = urllib.parse.unquote(element.text or "")
            full = urllib.parse.urljoin(base, href)
            if full.rstrip("/") != self.url.rstrip("/"):
                files.append(full)
        return files

    def latest(self) -> ReleaseInfo:
        direct = self.url.lower().split("?", 1)[0].endswith(".zip")
        files = [] if direct else self._list_files()
        zip_files = [f for f in files if f.lower().endswith(".zip")]
        if direct:
            zip_url = self.url
        elif zip_files:
            zip_url = zip_files[0]
        else:
            raise ValueError("WebDAV 目录中没有找到 .zip 更新包")

        manifest = None
        manifest_url = next(
            (f for f in files if f.rsplit("/", 1)[-1].lower() == self.manifest_name.lower()),
            None,
        )
        if manifest_url:
            _, raw = _request(manifest_url, self._headers())
            manifest = _parse_manifest(raw)
            wanted = manifest.get("file")
            if wanted:
                matched = next(
                    (f for f in zip_files if f.rsplit("/", 1)[-1] == wanted), None
                )
                if matched:
                    zip_url = matched

        name = urllib.parse.unquote(zip_url.rsplit("/", 1)[-1].split("?", 1)[0])
        return ReleaseInfo(
            version=(manifest or {}).get("version", ""),
            name=name,
            url=zip_url,
            headers=self._headers(),
            sha256=(manifest or {}).get("sha256", ""),
            size=int((manifest or {}).get("size") or 0),
            notes=(manifest or {}).get("notes", ""),
            source="webdav",
        )
