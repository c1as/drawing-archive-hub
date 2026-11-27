"""打包 OCR 离线资源为 GitHub Release 附件 + manifest.json。

用法（在 DrawingArchiveHub 目录下）:
    python ocr-service/pack_resources.py                 # 本地模式：打包 ocr-service/wheels + ocr-service/models
    python ocr-service/pack_resources.py --from-ci DIR   # CI 模式：DIR 内为 workflow 下载产物
输出 release_out/:
    ocr-wheels.zip      61 个 win_amd64 wheel（一键安装.bat 离线安装用）
    ocr-models.zip      PaddleOCR det/rec/cls 三件套（按 ocr-service/models/whl 布局）
    manifest.json       version + files[{name,size,sha256,path}]，供启动器 GitHubSource 下载校验

runtime/（嵌入式 Python）不打包：目标机用 下载运行时.bat 从 python.org 在线组装，
一键安装.bat 再从 ocr-wheels.zip 解出的 wheels 离线安装依赖。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import shutil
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


def zip_dir(source: Path, dest: Path) -> Path:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(source.rglob("*")):
            if item.is_file():
                zf.write(item, item.relative_to(source))
    return dest


def pack(source_dir: Path, out_dir: Path, version: str, repo_slug: str, tag: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []

    # 1) wheels
    wheels = source_dir / "wheels"
    if wheels.is_dir() and any(wheels.iterdir()):
        name = "ocr-wheels.zip"
        print(f"打包 {name} ...")
        zip_dir(wheels, out_dir / name)
        entries.append(name)
    else:
        print("[跳过] 未找到 wheels 目录")

    # 2) models（det/rec/cls 三件套，按 whl 布局）
    models_root = source_dir / "models"
    staging = out_dir / "_models_stage"
    if staging.exists():
        shutil.rmtree(staging)
    if models_root.is_dir():
        for sub, inner in (("det", "ch"), ("rec", "ch"), ("cls", "")):
            candidates = [p for p in models_root.rglob(f"{'*' if not inner else inner}/*_{sub}_infer" if sub != "cls" else "*_cls_infer")
                          if p.is_dir()]
            if not candidates:
                print(f"[警告] 未找到 {sub} 模型目录")
                continue
            target = staging / sub / (inner if inner else "")
            target.mkdir(parents=True, exist_ok=True)
            shutil.copytree(candidates[0], target / candidates[0].name)
        if staging.exists() and any(staging.iterdir()):
            name = "ocr-models.zip"
            print(f"打包 {name} ...")
            zip_dir(staging, out_dir / name)
            entries.append(name)
            shutil.rmtree(staging)
    else:
        print("[跳过] 未找到 models 目录")

    # 3) CI 模式下顺带镜像 python-embed zip
    for pyzip in sorted(source_dir.glob("python-*-embed-*.zip")):
        name = pyzip.name
        shutil.copy2(pyzip, out_dir / name)
        entries.append(name)
        print(f"收录 {name}")

    # 4) manifest.json
    files = []
    for name in entries:
        path = out_dir / name
        files.append({
            "name": name,
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
            "path": f"releases/download/{tag}/{name}",
        })
        print(f"  {name}: {path.stat().st_size / 1_048_576:.1f} MB  sha256={files[-1]['sha256'][:16]}...")

    manifest = {
        "version": version,
        "generated": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tag": tag,
        "repo": repo_slug or None,
        "files": files,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"输出 manifest.json（{len(files)} 个附件）→ {out_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-ci", metavar="DIR", help="CI 产物目录（wheels、models tar 解压结果、python-embed zip）")
    parser.add_argument("--version", default=_dt.date.today().strftime("%Y.%m.%d"))
    parser.add_argument("--repo", default="", help="owner/repo，用于 manifest 记录")
    parser.add_argument("--tag", default="ocr-resources", help="Release tag")
    parser.add_argument("--out", default="release_out", help="输出目录")
    args = parser.parse_args()

    service_dir = Path(__file__).resolve().parent
    if args.from_ci:
        ci_dir = Path(args.from_ci).resolve()
        # 重排：CI 解压 tar 得到顶层 ch_PP-OCRv4_det_infer 等目录，归位到 models/det|rec|cls
        stage = ci_dir / "models"
        if stage.exists():
            for sub, prefix in (("det", "ch_PP-OCRv4_det_infer"), ("rec", "ch_PP-OCRv4_rec_infer"), ("cls", "ch_ppocr_mobile_v2.0_cls_infer")):
                src = ci_dir / prefix
                dst = stage / sub / "ch" / prefix
                if src.is_dir() and not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
        pack(ci_dir, Path(args.out).resolve(), args.version, args.repo, args.tag)
    else:
        pack(service_dir, Path(args.out).resolve(), args.version, args.repo, args.tag)
    return 0


if __name__ == "__main__":
    sys.exit(main())
