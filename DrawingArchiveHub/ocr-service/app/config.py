"""集中配置：全部来自环境变量，启动时 fail-fast 校验。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


class ConfigError(ValueError):
    """配置错误（类型化）。"""


def _int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        val = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数，收到 {raw!r}") from exc
    if not lo <= val <= hi:
        raise ConfigError(f"{name} 必须在 [{lo},{hi}]，收到 {val}")
    return val


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} 必须是布尔值，收到 {raw!r}")


@dataclass(frozen=True)
class Settings:
    engine: str = "paddle"               # stub | noop | paddle —— 默认真识别；自检脚本会强制 stub
    host: str = "127.0.0.1"
    port: int = 8811
    dpi_default: int = 200
    preprocess_default: bool = True
    max_image_mb: int = 20               # 上传文件（图片/PDF）大小上限，防止大文件压垮服务
    max_pdf_pages: int = 50               # PDF 页数上限，防止超长文档耗尽内存
    request_timeout_s: int = 60
    log_level: str = "INFO"
    extension_data: bool = True          # 是否在结果中回传扩展位（对齐 Arch.Contracts DTO）
    allow_image: bool = False            # 默认只识别 PDF；显式开启才兼容图片上传
    model_dir: str = ""                  # OCR 模型存放根目录；空=用 paddle 默认（用户目录 .paddleocr）

    @classmethod
    def load(cls) -> "Settings":
        s = cls(
            engine=os.getenv("OCR_ENGINE", "paddle").strip().lower(),
            host=os.getenv("OCR_HOST", "127.0.0.1"),
            port=_int("OCR_PORT", 8811, 1, 65535),
            dpi_default=_int("OCR_DPI_DEFAULT", 200, 72, 600),
            preprocess_default=_bool("OCR_PREPROCESS_DEFAULT", True),
            max_image_mb=_int("OCR_MAX_IMAGE_MB", 20, 1, 200),
            max_pdf_pages=_int("OCR_MAX_PDF_PAGES", 50, 1, 500),
            request_timeout_s=_int("OCR_TIMEOUT_S", 60, 5, 600),
            log_level=os.getenv("OCR_LOG_LEVEL", "INFO").upper(),
            extension_data=_bool("OCR_EXTENSION_DATA", True),
            allow_image=_bool("OCR_ALLOW_IMAGE", False),
            model_dir=os.getenv("OCR_MODEL_DIR", "").strip(),
        )
        if s.engine not in ("stub", "noop", "paddle"):
            raise ConfigError(f"OCR_ENGINE 仅支持 stub|noop|paddle，收到 {s.engine!r}")
        if s.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            raise ConfigError(f"OCR_LOG_LEVEL 非法：{s.log_level!r}")
        return s

    @property
    def local_base_url(self) -> str:
        """服务自调用基址。

        监听地址可能是 0.0.0.0（跨机访问），但客户端回连必须走回环地址，
        因此这里固定用 127.0.0.1 + 当前 OCR_PORT，避免端口写死 8811。
        """
        return f"http://127.0.0.1:{self.port}"


settings = Settings.load()
