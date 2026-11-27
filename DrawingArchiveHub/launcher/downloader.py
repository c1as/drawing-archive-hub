"""下载与更新工具：断点续传 + SHA256 校验 + 保留数据的程序目录更新。

被 launcher.py 调用，也可独立运行做自动化验证。
默认下载目录：launcher/downloads/
默认备份目录：launcher/backups/
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

CHUNK_SIZE = 64 * 1024
Progress = Callable[[int, int, float], None]

# 更新时绝不覆盖的目录/文件（相对项目根目录或 ocr-service 目录）
PROTECTED = {
    "data",
    "ocr-service/data",
    "ocr-service/models",
    "ocr-service/runtime",
    "ocr-service/wheels",
    "launcher/downloads",
    "launcher/backups",
    "launcher/_port_test_data",
    "launcher/launcher_config.json",
    "launcher/launcher_runtime.json",
    "launcher/launcher.log",
    "launcher/service.log",
}


class DownloadCancelled(Exception):
    """用户取消下载。"""


def sha256_file(path: Path, progress: Progress | None = None) -> str:
    digest = hashlib.sha256()
    total = path.stat().st_size if path.exists() else 0
    done = 0
    started = time.monotonic()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress:
                elapsed = max(time.monotonic() - started, 0.001)
                progress(done, total, done / elapsed)
    return digest.hexdigest()


def _name_from_url(url: str) -> str:
    tail = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    name = os.path.basename(tail) or "download.bin"
    return name


def _checked_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled("用户取消下载")


def download(
    url: str,
    dest_dir: Path,
    *,
    filename: str | None = None,
    expected_sha256: str = "",
    extra_headers: dict | None = None,
    cancel_event=None,
    progress: Progress | None = None,
    timeout: int = 30,
) -> dict:
    """下载到 dest_dir，返回 {path, sha256, bytes, resumed}。

    HTTP/HTTPS 支持 Range 断点续传；本地路径/file:// 直接复制。
    extra_headers 用于携带 GitHub token / WebDAV Basic Auth 等认证头。
    SHA256 不符时保留文件并抛 ValueError（便于用户核对）。
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = filename or _name_from_url(url)
    final = dest_dir / name
    part = final.with_name(final.name + ".part")

    local_path: Path | None = None
    if url.startswith("file://"):
        local_path = Path(urllib.request.url2pathname(url[len("file://"):]))
    elif "://" not in url and Path(url).exists():
        local_path = Path(url)

    if local_path is not None:
        if not local_path.is_file():
            raise FileNotFoundError(str(local_path))
        total = local_path.stat().st_size
        done = 0
        started = time.monotonic()
        with local_path.open("rb") as source, part.open("wb") as target:
            while True:
                _checked_cancel(cancel_event)
                chunk = source.read(CHUNK_SIZE)
                if not chunk:
                    break
                target.write(chunk)
                done += len(chunk)
                if progress:
                    elapsed = max(time.monotonic() - started, 0.001)
                    progress(done, total, done / elapsed)
        resumed = False
    else:
        existing = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": "DrawingArchiveHub-Launcher/1.0"}
        if extra_headers:
            headers.update(extra_headers)
        if existing:
            headers["Range"] = f"bytes={existing}-"
        req = urllib.request.Request(url, headers=headers)
        response = urllib.request.urlopen(req, timeout=timeout)
        try:
            content_range = response.headers.get("Content-Range", "")
            match = re.search(r"/(\d+)$", content_range)
            resumed = bool(existing and response.status == 206)
            content_length = int(response.headers.get("Content-Length", 0) or 0)
            if resumed:
                total = int(match.group(1)) if match else existing + content_length
            else:
                existing = 0
                total = content_length
            done = existing
            started = time.monotonic()
            mode = "ab" if resumed else "wb"
            with part.open(mode) as target:
                while True:
                    _checked_cancel(cancel_event)
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    target.write(chunk)
                    done += len(chunk)
                    if progress:
                        elapsed = max(time.monotonic() - started, 0.001)
                        progress(done, total, done / elapsed)
        finally:
            response.close()

    digest = sha256_file(part)
    if expected_sha256 and digest.lower() != expected_sha256.strip().lower():
        raise ValueError(f"SHA256 不匹配：期望 {expected_sha256}，实际 {digest}")
    part.replace(final)
    return {
        "path": str(final),
        "sha256": digest,
        "bytes": final.stat().st_size,
        "resumed": resumed,
    }


def _is_protected(rel: str) -> bool:
    normalized = rel.replace("\\", "/").strip("/")
    return any(
        normalized == item or normalized.startswith(item + "/")
        for item in PROTECTED
    )


def backup_program(base_dir: Path, backup_dir: Path) -> Path:
    """把当前程序目录（排除 data/runtime 等）打包备份，返回 zip 路径。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"program_backup_{stamp}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(base_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(base_dir).as_posix()
            if _is_protected(rel) or target.name in rel:
                continue
            archive.write(path, rel)
    return target


def apply_update(
    zip_path: Path,
    base_dir: Path,
    *,
    backup_dir: Path | None = None,
    cancel_event=None,
    progress: Progress | None = None,
) -> dict:
    """安全应用更新包：先备份程序目录，再覆盖，绝不触碰 data/config。"""
    with zipfile.ZipFile(zip_path) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError(f"更新包损坏：{bad}")
        names = archive.namelist()
        for name in names:
            pure = name.replace("\\", "/")
            if pure.startswith("/") or ".." in pure.split("/") or ":" in pure.split("/")[0]:
                raise ValueError(f"更新包包含非法路径：{name}")

    backup_dir = backup_dir or base_dir / "launcher" / "backups"
    backup = backup_program(base_dir, backup_dir)

    staging = backup_dir / ("_staging_" + time.strftime("%Y%m%d_%H%M%S"))
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(staging)
        copied = 0
        files = [p for p in staging.rglob("*") if p.is_file()]
        for index, source in enumerate(files, start=1):
            _checked_cancel(cancel_event)
            rel = source.relative_to(staging).as_posix()
            if _is_protected(rel):
                continue
            target = base_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied += 1
            if progress:
                progress(index, len(files), float(index))
        return {
            "backup": str(backup),
            "copied": copied,
            "zip": str(zip_path),
            "sha256": sha256_file(zip_path),
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="下载文件并校验 SHA256")
    parser.add_argument("url")
    parser.add_argument("--out", default="launcher/downloads")
    parser.add_argument("--sha256", default="")
    args = parser.parse_args()
    result = download(args.url, Path(args.out), expected_sha256=args.sha256)
    print(result)
