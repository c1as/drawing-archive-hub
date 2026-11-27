"""把源码/构建产物打成启动器可消费的更新包。

产物（默认 release_out/）：
  <zip-name>     更新包 zip
  manifest.json  GitHubSource/WebDAVSource 兼容清单：version/file/sha256/size/notes

启动器 update_sources.py 的约定：
  - manifest 文件名必须是 manifest.json 或 update-manifest.json
  - 用 manifest["file"] 精确匹配 Release 里的附件名
  - 读 version / sha256 / size / notes

用法：
  python scripts/make_update_package.py \
      --out release_out --zip launcher.zip --version 42 \
      --notes "启动器自更新包" \
      --src DrawingArchiveHub/launcher/dist/DrawingArchiveHubLauncher launcher \
      --src DRAW_LICENSE.txt launcher/LICENSE.txt
其中 --src <源路径> <zip内相对路径> 可重复；源为目录时递归收录其全部文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

CHUNK = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_rel(rel: str) -> str:
    normalized = rel.replace("\\", "/").strip("/")
    if not normalized or normalized.startswith("/") or ".." in normalized.split("/"):
        raise ValueError(f"非法的 zip 内路径：{rel}")
    return normalized


def add_source(zf: zipfile.ZipFile, src: Path, dest: str, exclude: list[str]) -> int:
    """把 src（文件或目录）写入 zip 的 dest 路径，返回写入文件数。"""
    import fnmatch

    dest = safe_rel(dest)
    if not src.exists():
        raise FileNotFoundError(f"源不存在：{src}")

    def excluded(path: Path) -> bool:
        rel = path.as_posix()
        name = path.name
        return any(
            fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern)
            for pattern in exclude
        )

    count = 0
    if src.is_dir():
        for item in sorted(src.rglob("*")):
            if not item.is_file() or excluded(item):
                continue
            rel = safe_rel(dest + "/" + item.relative_to(src).as_posix())
            zf.write(item, rel)
            count += 1
    else:
        if excluded(src):
            return 0
        zf.write(src, dest)
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="release_out", help="输出目录")
    parser.add_argument("--zip", required=True, help="更新包文件名，如 launcher.zip")
    parser.add_argument("--version", required=True, help="版本号，如 42 或 v3.0.1")
    parser.add_argument("--notes", default="", help="更新说明")
    parser.add_argument("--src", nargs=2, action="append", metavar=("SOURCE", "DEST"),
                        required=True, help="源文件/目录与 zip 内相对路径，可重复")
    parser.add_argument("--exclude", action="extend", nargs="+", default=[], metavar="PATTERN",
                        help="排除通配符（匹配文件名或相对路径），可多个；建议 *__pycache__* *.pyc")
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / args.zip
    if zip_path.exists():
        zip_path.unlink()

    total = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for source, dest in args.src:
            total += add_source(zf, Path(source), dest, args.exclude)
    if total == 0:
        raise ValueError("更新包为空：没有收录任何文件")

    digest = sha256_file(zip_path)
    size = zip_path.stat().st_size
    manifest = {
        "version": args.version,
        "file": args.zip,
        "sha256": digest,
        "size": size,
        "notes": args.notes,
        "files": total,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"更新包：{zip_path}")
    print(f"  {total} 个文件 · {size / 1_048_576:.2f} MB · sha256={digest}")
    print(f"  manifest.json 已生成（file={args.zip}, version={args.version}）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, FileNotFoundError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(1)
