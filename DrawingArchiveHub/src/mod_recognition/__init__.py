"""Mod.Recognition（S4-S8）：识别主链路，5 个 Provider 可插拔。

依赖 Arch.Contracts 的 RecognitionPipeline / 5 个内部 Provider 协议；
对外只暴露 build_pipeline() 与 RecognitionService，三态可切换。
"""
from __future__ import annotations

from .pipeline import RecognitionService, build_pipeline
from .verification import DrawingNumberVerifier, VerificationReport
from .models import StageResult, PipelineReport

__version__ = "1.0.0"

__all__ = [
    "__version__", "RecognitionService", "build_pipeline", "StageResult", "PipelineReport",
    "DrawingNumberVerifier", "VerificationReport",
]
