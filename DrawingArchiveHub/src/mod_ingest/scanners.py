"""来源扫描器：本地目录 / SMB(UNC) / HTTP 三类，均只读。

实现 Arch.Contracts.SourceScanner.scan(source) -> list[str] 协议。
HTTP 来源：拉取服务器上的 JSON 清单，把清单内文件下载到本地中转目录，
返回中转文件路径供后续哈希/归口；远端源站全程只读（仅 GET）。
"""
from __future__ import annotations

import asyncio
import hashlib
import html.parser
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from arch_contracts import SourceScanner

# 生产默认：本系统只处理 PDF 图纸（V1 验收口径）。其它格式需要显式传入 extensions 才纳入，
# 避免「dwg/png/jpg 混进扫描清单、后续 OCR 误识别」——页头双重校验再兜住伪装扩展名。
DEFAULT_EXTENSIONS = {".pdf"}
# 显式可配置的宽口径（仅供兼容旧链路/诊断，不用于生产默认）
LEGACY_EXTENSIONS = {".pdf", ".dwg", ".dxf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


class LocalScanner(SourceScanner):
    """本地目录只读扫描。"""

    def __init__(self, extensions: set[str] | None = None):
        self.extensions = extensions if extensions is not None else DEFAULT_EXTENSIONS

    async def scan(self, source: str) -> list[str]:
        root = Path(source).expanduser()
        if not root.is_dir():
            raise ValueError(f"源目录不存在或不是目录: {source}")
        out: list[str] = []
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if self.extensions and Path(name).suffix.lower() not in self.extensions:
                    continue
                p = Path(dirpath) / name
                out.append(str(p))
        return sorted(out)


class SmbScanner(LocalScanner):
    """SMB/UNC 路径扫描：在已挂载/可访问 UNC 的 Windows 上等价于本地遍历。

    Linux 上 UNC 需先挂载（mount -t cifs）后传挂载点；本类只读，不改源。
    """

    async def scan(self, source: str) -> list[str]:
        if source.startswith("\\\\") or source.startswith("//"):
            # UNC 路径在 Windows 下 os.walk 直接支持；Linux 下若未挂载会不可访问
            if not os.name == "nt" and not os.path.isdir(source):
                raise ValueError(
                    f"UNC 路径 {source!r} 在当前系统不可直接访问；"
                    "请先挂载到本地目录后传挂载点（本模块只读，不会修改源）"
                )
        return await super().scan(source)


class _HrefParser(html.parser.HTMLParser):
    """从 Apache/nginx 目录列表页提取 href。"""

    def __init__(self):
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            for key, value in attrs:
                if key.lower() == "href" and value:
                    self.hrefs.append(value)


class HttpScanner(SourceScanner):
    """HTTP 来源（新增拉取）：GET 一个索引，拉取其中文件到本地中转目录。

    索引支持两种格式：
    - JSON：字符串数组，或 ``{"files": [...]}``；元素可为绝对 URL 或相对路径。
    - HTML 目录列表：从 ``<a href>`` 提取文件链接。
    只对中转目录写入，源站只读；下载失败逐项记录到 ``self.errors``，不中断整批。
    """

    def __init__(
        self,
        staging_dir: str = "data/http_staging",
        extensions: set[str] | None = None,
        timeout: int = 15,
        max_bytes: int = 512 * 1024 * 1024,
    ):
        self.staging_dir = Path(staging_dir).expanduser()
        self.extensions = extensions if extensions is not None else DEFAULT_EXTENSIONS
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.errors: list[str] = []

    @staticmethod
    def _fetch(url: str, timeout: int) -> bytes:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read()

    def _parse_index(self, raw: bytes, source_url: str) -> list[str]:
        text = raw.decode("utf-8", errors="replace").strip()
        links: list[str] = []
        if text.startswith("{") or text.startswith("["):
            payload = json.loads(text)
            if isinstance(payload, dict):
                payload = payload.get("files") or payload.get("items") or []
            if not isinstance(payload, list):
                raise ValueError("HTTP 索引 JSON 格式不支持（需数组或含 files 数组的对象）")
            links = [str(item) for item in payload]
        else:
            parser = _HrefParser()
            parser.feed(text)
            links = parser.hrefs
        out: list[str] = []
        for link in links:
            href = urllib.parse.urljoin(source_url, link)
            parsed = urllib.parse.urlparse(href)
            if parsed.scheme not in ("http", "https"):
                continue
            name = Path(urllib.parse.unquote(parsed.path)).name
            if self.extensions and Path(name).suffix.lower() not in self.extensions:
                continue
            if not name:
                continue
            out.append(href)
        return sorted(set(out))

    async def scan(self, source: str) -> list[str]:
        self.errors = []
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        try:
            raw = await asyncio.to_thread(self._fetch, source, self.timeout)
            links = self._parse_index(raw, source)
        except Exception as exc:
            self.errors.append(f"拉取 HTTP 索引失败 {source}: {exc}")
            return []

        out: list[str] = []
        for url in links:
            name = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
            # 同名文件用 URL 指纹避免覆盖
            digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:10]
            target = self.staging_dir / f"{digest}_{name}"
            try:
                data = await asyncio.to_thread(self._fetch, url, self.timeout)
                if len(data) > self.max_bytes:
                    raise ValueError(f"超过大小上限 {self.max_bytes} 字节")
                target.write_bytes(data)  # 只写本地中转目录，源站只读
                out.append(str(target))
            except Exception as exc:
                self.errors.append(f"下载失败 {url}: {exc}")
        return sorted(out)


def build_scanner(kind: str, **kwargs) -> SourceScanner:
    """工厂：按来源类型构建扫描器。unknown -> 抛错（fail-fast）。"""
    mapping = {
        "local": LocalScanner,
        "smb": SmbScanner,
        "http": HttpScanner,
    }
    if kind not in mapping:
        raise ValueError(f"未知来源类型 {kind!r}，支持: {list(mapping)}")
    return mapping[kind](**kwargs)
