"""PaddleOCR 真实现：延迟导入，未安装时明确报 EngineUnavailable，不拖垮启动。"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from ..errors import BadRequest, EngineUnavailable
from ..models import Box, OcrOptions, OcrResult
from .base import OcrEngine


class PaddleEngine(OcrEngine):
    name = "paddle"

    def __init__(self) -> None:
        self._ocr = None

    def _ensure(self):
        if self._ocr is not None:
            return self._ocr
        # 模型存放路径：必须在 import paddleocr 之前设置，官方据此决定模型根目录。
        # 优先级：显式 OCR_MODEL_DIR > 服务目录下内置的 models/ > paddle 默认（用户目录）。
        # 内置模型随包走，目标机零下载；此处自动探测，无需用户配置。
        from ..config import settings
        base = None
        if settings.model_dir:
            base = Path(settings.model_dir).expanduser().resolve()
        else:
            # PaddleOCR 内部会拼 BASE_DIR/whl/{det,rec,cls}/...，
            # 故 BASE_DIR 指向服务根目录的 models/（其下已有 whl 子目录）。
            bundled = Path(__file__).resolve().parents[2] / "models"  # 服务根目录/models
            if (bundled / "whl").is_dir():
                base = bundled
        if base is not None:
            # Paddle 的 C++ 推理层以窄字符打开模型路径，中文/非 ASCII 目录会
            # 导致 Cannot open file（本工作区路径含中文即触发）。自动复制到
            # 纯 ASCII 临时目录，按模型文件大小校验，避免每次启动重复复制。
            base = self._ensure_ascii_model_dir(base)
            os.environ["PADDLE_OCR_BASE_DIR"] = str(base)
        try:
            from paddleocr import PaddleOCR  # 延迟导入：未装依赖时服务仍可启动
        except ImportError as exc:
            raise EngineUnavailable(
                "PaddleOCR 未安装，请运行一键安装.bat 或 pip install paddleocr",
                {"hint": "OCR_ENGINE=stub 可先用桩引擎跑通链路"},
            ) from exc
        self._ocr = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
        return self._ocr

    @staticmethod
    def _ensure_ascii_model_dir(src: Path) -> Path:
        """把含非 ASCII 字符的模型目录映射到纯 ASCII 临时目录，规避 Paddle C++ 路径限制。"""
        if all(ord(c) < 128 for c in str(src)):
            return src
        # 必须用稳定哈希：Python 字符串 hash 跨进程随机化，会让每次启动都新建缓存目录。
        import hashlib
        marker = src.name + "_" + hashlib.md5(str(src).encode("utf-8")).hexdigest()[:10]
        target = Path(tempfile.gettempdir()) / "dah_ocr_models" / marker

        def fingerprint(p: Path) -> tuple:
            files = sorted(p.rglob("*.pdmodel")) + sorted(p.rglob("*.pdiparams"))
            return tuple((str(f.relative_to(p)), f.stat().st_size) for f in files)

        try:
            if target.is_dir() and fingerprint(target) == fingerprint(src):
                return target
            if target.is_dir():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, target)
            return target
        except OSError:
            # 复制失败则退回原路径，让上层给出明确的引擎错误，不静默吞掉
            return src

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        import numpy as np
        from PIL import Image
        import io

        ocr = self._ensure()
        try:
            pil = Image.open(io.BytesIO(image)).convert("RGB")
        except Exception as exc:
            raise BadRequest(
                "图片无法解码，请确认文件未损坏或改用 PDF 上传",
                {"reason": type(exc).__name__},
            ) from exc
        if options.preprocess:
            pil = pil.resize((pil.width * options.dpi // 200, pil.height * options.dpi // 200))
        arr = np.array(pil)
        raw = ocr.ocr(arr, cls=True)
        boxes: list[Box] = []
        texts: list[str] = []
        confs: list[float] = []
        for line in raw or []:
            for item in line or []:
                pts, (txt, conf) = item
                texts.append(txt)
                confs.append(float(conf))
                xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
                boxes.append(Box(text=txt, confidence=float(conf),
                                 x=min(xs), y=min(ys),
                                 w=max(xs) - min(xs), h=max(ys) - min(ys)))
        confidence = sum(confs) / len(confs) if confs else 0.0
        return OcrResult(text="\n".join(texts), boxes=boxes, confidence=confidence,
                         engine=self.name, extension_data={"lines": len(boxes)})

    def health(self) -> dict:
        try:
            self._ensure()
            return {"status": "ok", "engine": self.name, "model_loaded": True}
        except EngineUnavailable as exc:
            return {"status": "degraded", "engine": self.name, "model_loaded": False,
                    "reason": exc.message}

    async def warmup(self) -> None:
        self._ensure()

    async def close(self) -> None:
        self._ocr = None
