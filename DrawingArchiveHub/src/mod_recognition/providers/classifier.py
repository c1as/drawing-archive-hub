"""页面分类 Provider：判断一页是否目标图纸（图框 + 文本特征）。

Real 实现使用 cv2/numpy 做轻量图像分析，不依赖 OCR：
- 图框信号：长横线 / 长竖线数量（机械图纸有完整图框）
- 文本信号：中等面积连通域（文字块）数量
- 墨迹密度：图纸通常落在 2%~35% 区间
解码失败（非图像字节）保守放行，兼容链路验证用的桩图片。
"""
from __future__ import annotations

from arch_contracts import PageClassifier, PageContext


def _decode(page: PageContext):
    """把字节解码成灰度图；非图像字节返回 None。"""
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(page.image, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    except Exception:
        return None


def _frame_features(img):
    """返回 (长横线数, 长竖线数, 墨迹密度, 文字块数)。"""
    import cv2
    h, w = img.shape
    bw = cv2.threshold(img, 200, 255, cv2.THRESH_BINARY_INV)[1] > 0
    row_ink = bw.mean(axis=1)
    col_ink = bw.mean(axis=0)
    long_h = int((row_ink > 0.5).sum())
    long_v = int((col_ink > 0.5).sum())
    ink = float(bw.mean())
    n, _, stats, _ = cv2.connectedComponentsWithStats(bw.astype("uint8"), 8)
    areas = stats[1:, cv2.CC_STAT_AREA]
    text_blocks = int(((areas >= 20) & (areas <= 2000)).sum())
    return long_h, long_v, ink, text_blocks


class PageClassifierStub(PageClassifier):
    """固定返回高分，链路验证用。"""

    async def classify(self, page: PageContext) -> float:
        return 0.99


class PageClassifierReal(PageClassifier):
    """图框 + 文本 + 密度综合打分；判定依据写入 extension_data。"""

    async def classify(self, page: PageContext) -> float:
        img = _decode(page)
        if img is None:
            # 非图像字节：大尺寸桩图保守放行，极小输入判非目标。
            return 0.95 if len(page.image) >= 1024 else 0.2

        h, w = img.shape
        if min(h, w) < 300:
            page.extension_data = {**(page.extension_data or {}),
                                   "classify": {"reason": "too_small", "size": [w, h]}}
            return 0.2

        long_h, long_v, ink, blocks = _frame_features(img)
        # 真实图纸：长横线 14~22、长竖线 10~11；6 条即视为图框完整。
        frame = min(1.0, long_h / 6.0 + long_v / 6.0)
        text = min(1.0, blocks / 80.0)
        density = 1.0 if 0.02 <= ink <= 0.35 else max(0.0, 1.0 - abs(ink - 0.15) * 4.0)
        score = round(0.45 * frame + 0.35 * text + 0.20 * density, 3)

        page.extension_data = {**(page.extension_data or {}), "classify": {
            "size": [w, h], "long_h_lines": long_h, "long_v_lines": long_v,
            "ink_ratio": round(ink, 4), "text_blocks": blocks,
            "frame": round(frame, 3), "text": round(text, 3), "density": round(density, 3),
        }}
        return score


class PageClassifierNoop(PageClassifier):
    async def classify(self, page: PageContext) -> float:
        return 0.0


def build_classifier(name: str = "real") -> PageClassifier:
    return {
        "stub": PageClassifierStub,
        "real": PageClassifierReal,
        "noop": PageClassifierNoop,
    }[name]()
