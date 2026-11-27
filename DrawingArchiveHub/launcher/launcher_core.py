"""启动器核心能力：配置、服务控制、环境检查、数据维护与高危操作。

设计约束：
- 所有用户数据操作先停止服务，并把对象移入 launcher/quarantine/，可恢复；
- 删除服务器 = 把 ocr-service 整体移入隔离区，不直接物理删除；
- 清空数据 = 把项目根 data/、ocr-service/data/archive/、ocr-service/data/*.db 移入隔离区；
- 永不触碰 .workbuddy/、启动器自身、运行时/模型/wheels；
- 配置与凭据分文件保存，诊断报告不写入凭据。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "launcher_config.json"
SECRETS_PATH = APP_DIR / "launcher_secrets.json"
RUNTIME_PATH = APP_DIR / "launcher_runtime.json"
SERVICE_LOG = APP_DIR / "service.log"
DOWNLOAD_DIR = APP_DIR / "downloads"
BACKUP_DIR = APP_DIR / "backups"
QUARANTINE_DIR = APP_DIR / "quarantine"
DIAG_DIR = APP_DIR / "diagnostics"

DEFAULTS: dict = {
    "base_dir": "",
    "port": 8811,
    "host": "0.0.0.0",
    "engine": "paddle",
    "dpi": 200,
    "auto_open": True,
    "autostart": False,
    "archive_dir": "",
    "auto_check_update": False,
    "source_type": "直链/本地",
    "source_location": "",
    "source_match": "",
    "source_tag": "",
}

AUTOSTART_NAME = "DrawingArchiveHubLauncher"


# ---------- 通用 ----------
def load_json(path: Path, default: dict | None = None) -> dict:
    default = default or {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else dict(default)
    except (OSError, ValueError):
        return dict(default)


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def valid_port(value) -> bool:
    try:
        return 1 <= int(str(value).strip()) <= 65535
    except (TypeError, ValueError):
        return False


def detect_base(app_dir: Path, config: dict | None = None) -> Path:
    config = config or load_json(CONFIG_PATH, DEFAULTS)
    configured = str(config.get("base_dir") or "").strip()
    candidates = []
    if configured:
        candidates.append(Path(configured))
    candidates.extend([app_dir.parent, Path.cwd(), app_dir])
    for candidate in candidates:
        try:
            if (candidate / "launcher").is_dir() or (candidate / "ocr-service" / "run.py").is_file():
                return candidate.resolve()
        except OSError:
            continue
    return app_dir.parent.resolve()


def load_config() -> dict:
    cfg = load_json(CONFIG_PATH, DEFAULTS)
    for key, value in DEFAULTS.items():
        cfg.setdefault(key, value)
    if not str(cfg.get("base_dir") or "").strip():
        cfg["base_dir"] = str(detect_base(APP_DIR, cfg))
    return cfg


def save_config(cfg: dict) -> None:
    atomic_write_json(CONFIG_PATH, cfg)


def validate_config(cfg: dict) -> tuple[int, int]:
    port = str(cfg.get("port", "")).strip()
    dpi = str(cfg.get("dpi", "")).strip()
    if not valid_port(port):
        raise ValueError("端口必须是 1-65535 的整数")
    if not dpi.isdigit() or not 72 <= int(dpi) <= 600:
        raise ValueError("DPI 必须是 72-600 的整数")
    return int(port), int(dpi)


_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch_json(url: str, timeout: float = 3.0, method: str = "GET") -> dict | None:
    """请求 JSON。本地回环地址强制绕过系统代理并缩短超时，避免 UI 被慢请求拖住。"""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if host in {"127.0.0.1", "localhost", "::1"}:
            opener = _LOCAL_OPENER
            # warmup 等长任务显式传 >3 秒，不裁剪；常规状态请求快速失败即可
            if timeout <= 3:
                timeout = min(timeout, 0.6)
        else:
            opener = urllib.request
        req = urllib.request.Request(url, method=method)
        with opener.open(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None
    return None


def fetch_health(port: int, timeout: float = 2.0) -> dict | None:
    return fetch_json(f"http://127.0.0.1:{port}/health", timeout)


def open_path(path: Path) -> bool:
    if not path.exists():
        return False
    os.startfile(str(path))  # noqa: S606 - 用户主动点击打开
    return True


def _assert_within(path: Path, root: Path) -> None:
    """阻止任何越界移动/删除（含 .workbuddy 与启动器自身）。"""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"拒绝越界操作：{path} 不在 {root} 内") from exc
    normalized = path.resolve().as_posix().lower()
    if "/.workbuddy/" in normalized or normalized.endswith("/.workbuddy"):
        raise ValueError("拒绝操作 .workbuddy 目录")
    if path.resolve() == APP_DIR.resolve() or APP_DIR.resolve() in path.resolve().parents:
        raise ValueError("拒绝操作启动器目录自身")


def _has_no_files(path: Path) -> bool:
    """目录可能含重建的空子目录；只要没有文件就允许恢复覆盖。"""
    if path.is_file():
        return False
    return not any(item.is_file() for item in path.rglob("*"))


def _tree_stats(path: Path) -> tuple[int, int]:
    if path.is_file():
        return 1, path.stat().st_size
    if not path.is_dir():
        return 0, 0
    count = 0
    size = 0
    for item in path.rglob("*"):
        if item.is_file():
            count += 1
            size += item.stat().st_size
    return count, size


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} GB"


# ---------- 服务控制 ----------
def service_snapshot(cfg: dict, proc=None) -> dict:
    port = int(cfg.get("port", 8811))
    health = fetch_health(port, 1.2)
    engine = health.get("engine") if isinstance(health, dict) else None
    pid = None
    if proc is not None and proc.poll() is None:
        pid = proc.pid
    elif health:
        runtime = load_json(RUNTIME_PATH, {})
        pid = runtime.get("pid")
    return {
        "running": bool(health),
        "port": port,
        "pid": pid,
        "engine": (engine or {}).get("engine", "-"),
        "model_loaded": (engine or {}).get("model_loaded", "-"),
        "health": health,
    }


def start_service(cfg: dict, proc=None, on_log: Callable[[str], None] = lambda _m: None) -> object:
    port, dpi = validate_config(cfg)
    if proc is not None and proc.poll() is None:
        on_log(f"[提示] 服务已由本启动器运行，PID={proc.pid}")
        return proc
    if fetch_health(port, 2):
        raise RuntimeError(f"端口 {port} 已有服务响应，未重复启动。请先停止或改用其它端口。")
    base = Path(cfg["base_dir"])
    service_dir = base / "ocr-service"
    py_exe = service_dir / "runtime" / "python" / "python.exe"
    run_py = service_dir / "run.py"
    if not py_exe.is_file() or not run_py.is_file():
        raise FileNotFoundError(f"服务端缺失：{py_exe} / {run_py}。可到「数据管理」从隔离区恢复。")
    env = os.environ.copy()
    env.update({
        "OCR_ENGINE": str(cfg.get("engine", "paddle")),
        "OCR_HOST": str(cfg.get("host", "0.0.0.0")),
        "OCR_PORT": str(port),
        "OCR_DPI_DEFAULT": str(dpi),
    })
    SERVICE_LOG.parent.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with SERVICE_LOG.open("a", encoding="utf-8", errors="replace") as log_file:
        new_proc = subprocess.Popen(
            [str(py_exe), str(run_py)],
            cwd=str(service_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
    atomic_write_json(RUNTIME_PATH, {
        "pid": new_proc.pid,
        "port": port,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    on_log(f"[启动] PID={new_proc.pid}，OCR_PORT={port}，等待 /health ...")

    deadline = time.time() + 90
    while time.time() < deadline:
        if new_proc.poll() is not None:
            raise RuntimeError("服务进程提前退出，请查看 service.log 末尾。")
        health = fetch_health(port, 2)
        if health:
            engine = health.get("engine") or {}
            on_log(f"[就绪] http://127.0.0.1:{port} · 引擎 {engine.get('engine')} · 模型 {engine.get('model_loaded')}")
            return new_proc
        time.sleep(1)
    raise TimeoutError("90 秒内服务未就绪，请查看 service.log。")


def stop_service(cfg: dict, proc=None, on_log: Callable[[str], None] = lambda _m: None) -> object | None:
    port = int(cfg.get("port", 8811))
    if proc is not None and proc.poll() is None:
        pid = proc.pid
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        on_log(f"[停止] 已结束 PID={pid}")
    else:
        runtime = load_json(RUNTIME_PATH, {})
        pid = runtime.get("pid")
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True)
            on_log(f"[停止] 已按运行记录结束残留 PID={pid}")
        else:
            on_log("[提示] 没有本启动器管理的服务进程。")
    RUNTIME_PATH.unlink(missing_ok=True)
    deadline = time.time() + 15
    while time.time() < deadline and fetch_health(port, 1):
        time.sleep(0.5)
    on_log(f"[停止] 端口 {port} 已释放" if not fetch_health(port, 1)
           else f"[警告] 端口 {port} 仍有外部服务响应")
    return None


# ---------- Web UI ----------
def web_ui_version(path: Path) -> str:
    """读取界面 HTML 标题里的版本号，读不到返回 unknown。"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return "unknown"
    match = re.search(r"<title>[^<]*V(\d+(?:\.\d+)?)", text, re.I)
    return match.group(1) if match else "unknown"


def web_ui_paths(cfg: dict) -> dict:
    """主 Web UI（服务首页）与独立 V4 单文件的位置。"""
    base = Path(cfg["base_dir"])
    return {
        "served": base / "ocr-service" / "界面.html",
        "standalone": base.parent / "图纸识别归档中枢-WebUI-V4.html",
        "backup_scripts": base / "ocr-service",
    }


# ---------- 环境检查 / 诊断 ----------
def environment_checks(cfg: dict) -> list[dict]:
    base = Path(cfg["base_dir"])
    service_dir = base / "ocr-service"
    py_exe = service_dir / "runtime" / "python" / "python.exe"
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("服务端目录", service_dir.is_dir(), str(service_dir))
    add("内嵌 Python", py_exe.is_file(), str(py_exe))
    add("服务入口 run.py", (service_dir / "run.py").is_file(), str(service_dir / "run.py"))
    ui_path = service_dir / "界面.html"
    ui_ok = ui_path.is_file()
    ui_ver = web_ui_version(ui_path) if ui_ok else "-"
    add("Web UI 首页", ui_ok and ui_ver == "4.0",
        f"{ui_path} · V{ui_ver}" if ui_ok else str(ui_path))
    wheels = len(list((service_dir / "wheels").glob("*.whl"))) if (service_dir / "wheels").is_dir() else 0
    add("离线 wheels", wheels > 0, f"{wheels} 个")
    add("模型目录", (service_dir / "models").is_dir(), str(service_dir / "models"))
    add("项目根 data", (base / "data").is_dir(), str(base / "data"))

    if py_exe.is_file():
        probe = (
            "import fastapi,uvicorn,numpy,paddle,paddleocr,httpx;"
            "print('fastapi='+fastapi.__version__+' uvicorn='+uvicorn.__version__+"
            "' numpy='+numpy.__version__+' paddleocr='+paddleocr.__version__)"
        )
        try:
            result = subprocess.run([str(py_exe), "-c", probe], cwd=str(service_dir),
                                    capture_output=True, text=True, timeout=180)
            lines = (result.stdout or result.stderr or "").strip().splitlines()
            add("关键依赖", result.returncode == 0, (lines[-1] if lines else "")[:180])
        except Exception as exc:
            add("关键依赖", False, f"{type(exc).__name__}: {exc}")
    else:
        add("关键依赖", False, "内嵌 Python 缺失，跳过")

    port = int(cfg.get("port", 8811))
    add(f"端口 {port}", True, "已被服务占用（运行中）" if fetch_health(port, 1.5) else "空闲，可启动")
    usage = shutil.disk_usage(str(base))
    add("磁盘空间", usage.free >= 2 * 1024 ** 3, f"剩余 {usage.free / 1024 ** 3:.1f} GB")
    add("路径提示", True, "项目路径含中文；若模型加载失败，请设置 ASCII 模型缓存目录" if any(
        ord(ch) > 127 for ch in str(base)) else "纯 ASCII 路径")
    return checks


def contract_check(cfg: dict) -> dict:
    base = Path(cfg["base_dir"])
    py_exe = base / "ocr-service" / "runtime" / "python" / "python.exe"
    if not py_exe.is_file():
        return {"ok": False, "output": "内嵌 Python 缺失，无法校验契约"}
    code = (
        "import sys;sys.path.insert(0,r'" + str(base / "src").replace("'", "\\'") + "');"
        "from arch_contracts.verify import main;raise SystemExit(main())"
    )
    try:
        result = subprocess.run([str(py_exe), "-c", code], cwd=str(base),
                                capture_output=True, text=True, timeout=90)
        return {"ok": result.returncode == 0, "output": (result.stdout or result.stderr).strip()}
    except Exception as exc:
        return {"ok": False, "output": f"{type(exc).__name__}: {exc}"}


def diagnostic_report(cfg: dict, proc=None) -> Path:
    DIAG_DIR.mkdir(parents=True, exist_ok=True)
    port = int(cfg.get("port", 8811))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = DIAG_DIR / f"diagnostic_{stamp}.txt"
    lines = [
        "图纸识别归档中枢 · 诊断报告",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"项目目录：{cfg['base_dir']}",
        f"配置：端口={port} 监听={cfg.get('host')} 引擎={cfg.get('engine')} DPI={cfg.get('dpi')}",
        "",
        "== 服务状态 ==",
        json.dumps(service_snapshot(cfg, proc), ensure_ascii=False, indent=2, default=str),
        "",
        "== 环境检查 ==",
    ]
    for item in environment_checks(cfg):
        lines.append(f"[{'OK' if item['ok'] else 'FAIL'}] {item['name']}：{item['detail']}")
    lines.extend(["", "== 契约冻结 ==", contract_check(cfg)["output"], "", "== 服务日志末尾 =="])
    if SERVICE_LOG.is_file():
        tail = SERVICE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
        lines.extend(tail)
    else:
        lines.append("(无日志)")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


# ---------- 数据维护 ----------
def configured_archive(cfg: dict) -> Path | None:
    """用户配置的归档目录；只读统计与打开，不参与清空/隔离。"""
    raw = str(cfg.get("archive_dir") or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw).expanduser()
        return path if path.exists() else path
    except (OSError, ValueError):
        return None


def folder_inventory(cfg: dict) -> list[dict]:
    base = Path(cfg["base_dir"])
    service_data = base / "ocr-service" / "data"
    items = [
        ("正式归档", service_data / "archive" / "formal"),
        ("原始待处理", service_data / "archive" / "raw"),
        ("人工确认", service_data / "archive" / "review"),
        ("项目数据", base / "data"),
        ("图号参考库", base / "data" / "reference"),
        ("OCR 数据", service_data),
        ("备份目录", BACKUP_DIR),
        ("下载目录", DOWNLOAD_DIR),
        ("隔离区", QUARANTINE_DIR),
    ]
    custom_archive = configured_archive(cfg)
    if custom_archive is not None:
        items.insert(0, ("自定义归档", custom_archive))
    result = []
    for name, path in items:
        count, size = _tree_stats(path)
        result.append({"name": name, "path": str(path), "exists": path.exists(),
                       "files": count, "bytes": size, "size": human_size(size)})
    return result


def data_targets(base: Path) -> list[Path]:
    targets: list[Path] = []
    root_data = base / "data"
    service_data = base / "ocr-service" / "data"
    for path in (root_data, service_data / "archive"):
        if path.exists():
            targets.append(path)
    if service_data.is_dir():
        targets.extend(sorted(service_data.glob("*.db")))
    return targets


def backup_data(cfg: dict) -> dict:
    base = Path(cfg["base_dir"])
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = BACKUP_DIR / f"data_backup_{stamp}.zip"
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in data_targets(base):
            if item.is_file():
                archive.write(item, item.relative_to(base).as_posix())
                count += 1
                continue
            for path in sorted(item.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    archive.write(path, path.relative_to(base).as_posix())
                    count += 1
    return {"path": str(target), "files": count, "bytes": target.stat().st_size}


def clear_data(cfg: dict, stop_callback: Callable[[], None] | None = None) -> dict:
    """把业务数据移入隔离区；保留流程配置与运行时，不永久删除。"""
    base = Path(cfg["base_dir"])
    if stop_callback:
        stop_callback()
    targets = data_targets(base)
    if not targets:
        raise RuntimeError("没有找到可清空的业务数据")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    root = QUARANTINE_DIR / f"data_{stamp}"
    root.mkdir(parents=True, exist_ok=False)
    records = []
    for source in targets:
        _assert_within(source, base)
        if not source.exists():
            continue
        destination = root / source.relative_to(base)
        destination.parent.mkdir(parents=True, exist_ok=True)
        files, size = _tree_stats(source)
        shutil.move(str(source), str(destination))
        records.append({
            "source": str(source),
            "quarantined": str(destination),
            "files": files,
            "bytes": size,
        })
    for directory in (
        base / "data" / "reference",
        base / "ocr-service" / "data" / "archive" / "formal",
        base / "ocr-service" / "data" / "archive" / "raw",
        base / "ocr-service" / "data" / "archive" / "review" / "unassigned",
    ):
        directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "kind": "data_clear",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base": str(base),
        "records": records,
    }
    manifest_path = root / "manifest.json"
    atomic_write_json(manifest_path, manifest)
    return {
        "manifest": str(manifest_path),
        "moved": len(records),
        "files": sum(item["files"] for item in records),
        "bytes": sum(item["bytes"] for item in records),
    }


def delete_server(cfg: dict, stop_callback: Callable[[], None] | None = None) -> dict:
    """把 ocr-service 整体移入隔离区；可一键恢复，不物理删除。"""
    base = Path(cfg["base_dir"])
    service_dir = base / "ocr-service"
    if not service_dir.is_dir():
        raise RuntimeError("服务端目录不存在，无需删除")
    if stop_callback:
        stop_callback()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    root = QUARANTINE_DIR / f"server_{stamp}"
    root.mkdir(parents=True, exist_ok=False)
    _assert_within(service_dir, base)
    files, size = _tree_stats(service_dir)
    destination = root / "ocr-service"
    shutil.move(str(service_dir), str(destination))
    manifest = {
        "kind": "server_delete",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base": str(base),
        "origin": str(service_dir),
        "quarantined": str(destination),
        "files": files,
        "bytes": size,
    }
    manifest_path = root / "manifest.json"
    atomic_write_json(manifest_path, manifest)
    return {"manifest": str(manifest_path), "files": files, "bytes": size}


def list_quarantine(kind: str | None = None) -> list[dict]:
    if not QUARANTINE_DIR.is_dir():
        return []
    result = []
    for manifest_path in sorted(QUARANTINE_DIR.glob("*/manifest.json"), reverse=True):
        item = load_json(manifest_path, {})
        if kind and item.get("kind") != kind:
            continue
        item["manifest_path"] = str(manifest_path)
        item["folder"] = manifest_path.parent.name
        result.append(item)
    return result


def restore_quarantine(manifest_path: Path) -> dict:
    manifest = load_json(manifest_path, {})
    kind = manifest.get("kind")
    base = Path(manifest.get("base") or "")
    if kind not in ("data_clear", "server_delete", "ocr_delete", "web_delete") or not base.is_dir():
        raise ValueError("隔离清单无效或原项目目录不存在")
    if kind == "web_delete":
        restored = []
        for record in reversed(manifest.get("records", [])):
            source = Path(record["quarantined"])
            target = Path(record["source"])
            if not source.is_file():
                raise FileNotFoundError(f"隔离文件缺失：{source}")
            if target.exists():
                raise RuntimeError(f"目标已存在，拒绝覆盖：{target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
            restored.append(str(target))
        return {"kind": kind, "restored": len(restored)}
    if kind in ("server_delete", "ocr_delete"):
        origin = Path(manifest["origin"])
        quarantined = Path(manifest["quarantined"])
        if origin.exists():
            raise RuntimeError("目标目录已存在，拒绝覆盖；请先移走当前 ocr-service")
        if not quarantined.is_dir():
            raise FileNotFoundError(str(quarantined))
        origin.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(quarantined), str(origin))
        return {"kind": kind, "restored": str(origin)}
    restored = []
    for record in reversed(manifest.get("records", [])):
        source = Path(record["quarantined"])
        target = Path(record["source"])
        if not source.exists():
            raise FileNotFoundError(f"隔离文件缺失：{source}")
        if target.exists():
            # 清空后重建的空目录可以被恢复覆盖；文件/非空目录绝不覆盖
            if target.is_dir() and _has_no_files(target):
                shutil.rmtree(target)
            else:
                raise RuntimeError(f"目标已存在，拒绝覆盖：{target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        restored.append(str(target))
    return {"kind": kind, "restored": len(restored)}


def list_backups() -> list[dict]:
    if not BACKUP_DIR.is_dir():
        return []
    items = []
    for path in sorted(BACKUP_DIR.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        items.append({"name": path.name, "path": str(path),
                      "bytes": path.stat().st_size, "size": human_size(path.stat().st_size),
                      "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime))})
    return items


def restore_backup_zip(zip_path: Path, cfg: dict) -> dict:
    """从备份包恢复程序文件；data/runtime/models/wheels 永不覆盖。"""
    import downloader

    base = Path(cfg["base_dir"])
    with zipfile.ZipFile(zip_path) as archive:
        if archive.testzip():
            raise ValueError("备份包损坏")
        for name in archive.namelist():
            pure = name.replace("\\", "/")
            if pure.startswith("/") or ".." in pure.split("/") or ":" in pure.split("/")[0]:
                raise ValueError(f"备份包包含非法路径：{name}")
    staging = BACKUP_DIR / ("_restore_" + time.strftime("%Y%m%d_%H%M%S"))
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(staging)
        copied = 0
        for source in sorted(p for p in staging.rglob("*") if p.is_file()):
            rel = source.relative_to(staging).as_posix()
            if downloader._is_protected(rel):
                continue
            target = base / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied += 1
        return {"copied": copied, "zip": str(zip_path)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def delete_ocr(cfg: dict, stop_callback: Callable[[], None] | None = None) -> dict:
    """删除 OCR：把整个 ocr-service（含 app/runtime/models/wheels/data）移入隔离区。

    与 delete_server 的区别：全部内容都隔离，连项目根 data 也不保留映射；
    项目根 data 仍保留（它是归档库，不属于 OCR 引擎）。可恢复。
    """
    base = Path(cfg["base_dir"])
    service_dir = base / "ocr-service"
    if not service_dir.is_dir():
        raise RuntimeError("OCR 目录不存在，无需删除")
    if stop_callback:
        stop_callback()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    root = QUARANTINE_DIR / f"ocr_{stamp}"
    root.mkdir(parents=True, exist_ok=False)
    _assert_within(service_dir, base)
    files, size = _tree_stats(service_dir)
    destination = root / "ocr-service"
    shutil.move(str(service_dir), str(destination))
    manifest = {
        "kind": "ocr_delete",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base": str(base),
        "origin": str(service_dir),
        "quarantined": str(destination),
        "files": files,
        "bytes": size,
    }
    atomic_write_json(root / "manifest.json", manifest)
    return {"manifest": str(root / "manifest.json"), "files": files, "bytes": size}


def delete_web(cfg: dict, stop_callback: Callable[[], None] | None = None) -> dict:
    """删除 Web：把服务端首页与根目录独立界面移入隔离区，可恢复；不动 ocr-service 本体。"""
    base = Path(cfg["base_dir"])
    paths = [base / "ocr-service" / "界面.html",
             base.parent / "图纸识别归档中枢-WebUI-V4.html"]
    existing = [p for p in paths if p.is_file()]
    if not existing:
        raise RuntimeError("没有找到可删除的 Web 界面文件")
    if stop_callback:
        stop_callback()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    root = QUARANTINE_DIR / f"web_{stamp}"
    root.mkdir(parents=True, exist_ok=False)
    records = []
    for source in existing:
        destination = root / source.name
        shutil.move(str(source), str(destination))
        records.append({"source": str(source), "quarantined": str(destination),
                        "bytes": destination.stat().st_size})
    manifest = {
        "kind": "web_delete",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base": str(base),
        "records": records,
    }
    atomic_write_json(root / "manifest.json", manifest)
    return {"manifest": str(root / "manifest.json"), "files": len(records)}


def align_archive_after_deploy(cfg: dict) -> dict:
    """部署 Web/OCR 后自动对接归档目录：若未配置则指向 ocr-service/data/archive。"""
    base = Path(cfg["base_dir"])
    default = base / "ocr-service" / "data" / "archive"
    changed = False
    if not str(cfg.get("archive_dir") or "").strip() and default.is_dir():
        cfg["archive_dir"] = str(default)
        changed = True
    for sub in ("formal", "raw", "review"):
        (default / sub).mkdir(parents=True, exist_ok=True)
    if changed:
        save_config(cfg)
    return {"archive_dir": str(cfg.get("archive_dir") or default), "changed": changed}


# ---------- 本地部署 ----------
_PY_EMBED_VERSION = "3.11.9"
_PY_EMBED_NAME = f"python-{_PY_EMBED_VERSION}-embed-amd64.zip"
_PY_EMBED_URL = f"https://www.python.org/ftp/python/{_PY_EMBED_VERSION}/{_PY_EMBED_NAME}"


def _extract_zip(zip_path: Path, dest: Path, *, prefix: str = "") -> int:
    """安全解压：拒绝绝对路径与 ..，返回文件数。"""
    import downloader

    with zipfile.ZipFile(zip_path) as archive:
        if archive.testzip():
            raise ValueError(f"压缩包损坏：{zip_path.name}")
        members = []
        for info in archive.infolist():
            if info.is_dir():
                continue
            pure = info.filename.replace("\\", "/").strip("/")
            if pure.startswith("/") or ".." in pure.split("/") or ":" in pure.split("/")[0]:
                raise ValueError(f"压缩包包含非法路径：{info.filename}")
            if prefix:
                if not pure.startswith(prefix + "/"):
                    continue
                pure = pure[len(prefix) + 1:]
            if not pure:
                continue
            members.append((info, dest / pure))
    for info, target in members:
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as archive:
            with archive.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    return len(members)


def _ensure_embedded_python(cfg: dict, on_log: Callable[[str], None],
                            cancel_event=None) -> Path:
    """确保 ocr-service/runtime/python/python.exe 存在；缺失则下载官方 embed 包。"""
    import downloader

    base = Path(cfg["base_dir"])
    service = base / "ocr-service"
    runtime = service / "runtime" / "python"
    py_exe = runtime / "python.exe"
    if py_exe.is_file():
        on_log(f"[部署] 运行时已存在：{py_exe}")
        return py_exe
    on_log(f"[部署] 下载内嵌 Python {_PY_EMBED_VERSION} ...")
    result = downloader.download(_PY_EMBED_URL, DOWNLOAD_DIR, filename=_PY_EMBED_NAME,
                                 cancel_event=cancel_event)
    on_log(f"[部署] 解压运行时到 {runtime}")
    runtime.mkdir(parents=True, exist_ok=True)
    count = _extract_zip(Path(result["path"]), runtime)
    if not py_exe.is_file():
        raise RuntimeError(f"解压后未找到 {py_exe.name}（写入 {count} 个文件）")
    for pth in runtime.glob("python*._pth"):
        text = pth.read_text(encoding="utf-8", errors="replace")
        if "#import site" in text:
            pth.write_text(text.replace("#import site", "import site"), encoding="utf-8")
    on_log("[部署] 运行时就绪（首次安装依赖可能需 1-3 分钟）")
    return py_exe


def deploy_web(cfg: dict, zip_path: Path, on_log: Callable[[str], None],
               *, align_archive: bool = False) -> dict:
    """本地部署 Web：用 zip 中的 界面.html 覆盖服务端首页，并同步根目录单文件。"""
    base = Path(cfg["base_dir"])
    service = base / "ocr-service"
    served = service / "界面.html"
    standalone = base.parent / "图纸识别归档中枢-WebUI-V4.html"
    if not service.is_dir():
        raise RuntimeError("ocr-service 不存在：请先部署 OCR 或恢复服务器")
    name = ""
    with zipfile.ZipFile(zip_path) as archive:
        candidates = [n for n in archive.namelist()
                      if not n.endswith("/") and Path(n).name in ("界面.html", "WebUI-V4.html")]
        if not candidates:
            raise ValueError("压缩包内未找到 界面.html 或 WebUI-V4.html")
        name = sorted(candidates, key=lambda n: (Path(n).name != "界面.html", len(n)))[0]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_DIR / f"webui_before_{stamp}.html"
    if served.is_file():
        shutil.copy2(served, backup)
        on_log(f"[部署] 原界面已备份：{backup.name}")
    with zipfile.ZipFile(zip_path) as archive:
        raw = archive.read(name)
    served.write_bytes(raw)
    copied = [str(served)]
    on_log(f"[部署] 已覆盖服务端首页：{served}")
    if standalone.parent.is_dir():
        try:
            standalone.write_bytes(raw)
            copied.append(str(standalone))
            on_log(f"[部署] 已同步独立界面：{standalone.name}")
        except OSError as exc:
            on_log(f"[部署] 独立界面同步跳过：{exc}")
    result = {"copied": copied, "backup": str(backup) if backup.exists() else "", "version": web_ui_version(served)}
    if align_archive:
        result["archive"] = align_archive_after_deploy(cfg)
        on_log(f"[部署] 归档目录已对接：{result['archive']['archive_dir']}")
    return result


def deploy_ocr_resources(cfg: dict, zip_path: Path, target: str,
                         on_log: Callable[[str], None], *, align_archive: bool = False) -> dict:
    """部署 OCR 资源：wheels / models / runtime。target ∈ {wheels, models, runtime}。"""
    if target not in ("wheels", "models", "runtime"):
        raise ValueError("部署目标无效")
    base = Path(cfg["base_dir"])
    service = base / "ocr-service"
    if not service.is_dir():
        raise RuntimeError("ocr-service 不存在：请先恢复服务器")
    dest = service / target
    backup = BACKUP_DIR / f"ocr_{target}_before_{time.strftime('%Y%m%d_%H%M%S')}"
    if dest.is_dir():
        shutil.copytree(dest, backup, dirs_exist_ok=True)
        on_log(f"[部署] 原 {target} 已备份：{backup.name}")
    dest.mkdir(parents=True, exist_ok=True)
    count = _extract_zip(zip_path, dest)
    on_log(f"[部署] {target} 已更新：{count} 个文件")
    result = {"target": target, "files": count, "dest": str(dest),
              "backup": str(backup) if backup.exists() else ""}
    if align_archive:
        result["archive"] = align_archive_after_deploy(cfg)
        on_log(f"[部署] 归档目录已对接：{result['archive']['archive_dir']}")
    return result


def deploy_ocr_all(cfg: dict, *, source=None, wheels_zip: Path | None = None,
                   models_zip: Path | None = None, on_log: Callable[[str], None] = print,
                   cancel_event=None, align_archive: bool = False) -> dict:
    """一键部署 OCR：运行时 → wheels → models → 离线安装依赖 → 环境复检。

    本地 zip 优先；未提供时从已配置的更新源拉取（GitHub tag 需在 UI 指定）。
    """
    import downloader

    base = Path(cfg["base_dir"])
    service = base / "ocr-service"
    if not service.is_dir():
        raise RuntimeError("ocr-service 不存在：请先恢复服务器")
    runtime = service / "runtime" / "python" / "python.exe"
    if not runtime.is_file():
        runtime = _ensure_embedded_python(cfg, on_log, cancel_event)

    def obtain(provided: Path | None, filename: str) -> Path:
        if provided is not None:
            return provided
        if source is None:
            raise ValueError(f"缺少 {filename}，请先在「下载与更新」配置更新源或选择本地包")
        info = source.latest()
        on_log(f"[部署] 下载 {filename} ...")
        result = downloader.download(info.url, DOWNLOAD_DIR, filename=filename,
                                     expected_sha256=info.sha256,
                                     extra_headers=info.headers or None,
                                     cancel_event=cancel_event)
        return Path(result["path"])

    wheels = obtain(wheels_zip, "ocr-wheels.zip")
    models = obtain(models_zip, "ocr-models.zip")
    deploy_ocr_resources(cfg, wheels, "wheels", on_log)
    deploy_ocr_resources(cfg, models, "models", on_log)

    wheel_dir = service / "wheels"
    requirements = service / "requirements-all.txt"
    if not requirements.is_file():
        raise FileNotFoundError(str(requirements))
    on_log("[部署] 离线安装依赖（paddlepaddle / paddleocr，约 340MB，1-3 分钟）...")
    cmd = [str(runtime), "-m", "pip", "install", "--no-index",
           "--find-links", str(wheel_dir), "-r", str(requirements)]
    result = subprocess.run(cmd, cwd=str(service), capture_output=True, text=True,
                            timeout=1800)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-8:]
        raise RuntimeError("pip 离线安装失败：" + " | ".join(tail))
    checks = environment_checks(cfg)
    failed = [c["name"] for c in checks if not c["ok"]]
    on_log(f"[部署] 完成；环境复检 {len(checks) - len(failed)}/{len(checks)} 项通过")
    result = {"checks": checks, "failed": failed, "runtime": str(runtime)}
    if align_archive:
        result["archive"] = align_archive_after_deploy(cfg)
        on_log(f"[部署] 归档目录已对接：{result['archive']['archive_dir']}")
    return result


def auto_check_update(cfg: dict, secrets: dict) -> dict:
    """后台自动检测更新（仅 GitHub/WebDAV 源）。返回 {status, version, detail}。"""
    kind = str(cfg.get("source_type") or "")
    if kind not in ("GitHub Releases", "WebDAV"):
        return {"status": "skip", "detail": "未配置在线更新源"}
    try:
        import update_sources

        location = str(cfg.get("source_location") or "").strip()
        match = str(cfg.get("source_match") or "").strip()
        tag = str(cfg.get("source_tag") or "").strip()
        if kind == "GitHub Releases":
            owner, _, repo = location.partition("/")
            source = update_sources.GitHubSource(
                owner, repo,
                token=str(secrets.get("github_token") or ""),
                asset_pattern=match or r"\.zip$", tag=tag)
        else:
            source = update_sources.WebDAVSource(
                location, username=str(secrets.get("webdav_user") or ""),
                password=str(secrets.get("webdav_password") or ""),
                manifest_name=match or "manifest.json")
        info = source.latest()
        return {"status": "found", "version": info.version, "name": info.name,
                "detail": f"发现 {info.version or '新版本'} · {info.name}",
                "source": info.source}
    except Exception as exc:
        return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}


# ---------- OCR 管理 ----------
def ocr_overview(cfg: dict) -> dict:
    port = int(cfg.get("port", 8811))
    base = f"http://127.0.0.1:{port}"
    health = fetch_health(port, 2)
    dashboard = fetch_json(base + "/api/dashboard/overview", 3) or {}
    system = fetch_json(base + "/api/system/status", 3) or {}
    kpi = dashboard.get("kpi") or {}
    csv_path = Path(cfg["base_dir"]) / "data" / "reference" / "零件图号参考库.csv"
    ref_count = 0
    if csv_path.is_file():
        try:
            ref_count = max(0, len(csv_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()) - 1)
        except OSError:
            ref_count = 0
    return {
        "health": health,
        "kpi": kpi,
        "system": system,
        "reference_count": ref_count,
        "pending_review": kpi.get("pending_review", 0),
        "archived_total": kpi.get("archived_total", 0),
        "today_processed": kpi.get("today_processed", 0),
        "ocr_runs": (dashboard.get("ocr_runs") or {}).get("stats", {}),
    }


def warmup(cfg: dict) -> dict | None:
    return fetch_json(f"http://127.0.0.1:{int(cfg.get('port', 8811))}/warmup", 30, method="POST")


# ---------- 开机自启 ----------
def is_autostart() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.QueryValueEx(key, AUTOSTART_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if getattr(sys, "frozen", False):
                command = f'"{Path(sys.executable).resolve()}"'
            else:
                command = (f'"{Path(sys.executable).resolve()}" '
                           f'"{Path(__file__).resolve().with_name("launcher.py")}"')
            winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_NAME)
            except FileNotFoundError:
                pass
    return True


# ---------- 单实例 ----------
_SINGLE_INSTANCE_NAME = r"Local\DrawingArchiveHubLauncher_SingleInstance"
_single_instance_handle = None  # 必须保持引用，避免句柄被 GC 关闭
SHOW_REQUEST_PATH = APP_DIR / "launcher_show_request.json"


def acquire_single_instance() -> bool:
    """返回 True 表示当前进程是首个实例；False 表示已有实例在运行。"""
    global _single_instance_handle
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, True, _SINGLE_INSTANCE_NAME)
        if not handle:
            return True  # 创建失败时降级为允许启动
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _single_instance_handle = handle
        return True
    except Exception:
        return True


def request_show_window() -> None:
    """新进程发现已有实例时留下唤醒请求，然后自行退出。"""
    try:
        SHOW_REQUEST_PATH.write_text(
            json.dumps({"requested_at": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def consume_show_request() -> bool:
    """首个实例轮询消费唤醒请求。"""
    try:
        if not SHOW_REQUEST_PATH.exists():
            return False
        SHOW_REQUEST_PATH.unlink()
        return True
    except OSError:
        return False
