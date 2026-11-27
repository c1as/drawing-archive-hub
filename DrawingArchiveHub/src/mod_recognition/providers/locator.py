"""区域定位 Provider：裁剪底部标题栏，让 OCR 聚焦零件号区域。

Real 实现：在页面下部找"长横线簇"（标题栏表格由连续横线构成），
以簇的最上沿作为标题栏上边界；检测不到则退回底部 65% 兜底。
裁剪坐标写入 extension_data，不新增 DTO 字段。聚焦区域放大后 OCR
对图号的识别更稳（避免整页小字号被误识）。
"""
from __future__ import annotations

from arch_contracts import PageContext, RegionLocator


def _decode(page: PageContext):
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(page.image, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _title_block_top(gray) -> tuple[int, str]:
    """返回 (标题栏上边界 y, 来源标记)。"""
    import cv2
    import numpy as np
    h, w = gray.shape
    bw = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY_INV)[1] > 0
    row_ink = bw.mean(axis=1)

    # 标题栏特征：下部存在多条"贯穿大半宽度"的横线，且彼此靠近。
    long_rows = np.where(row_ink[int(h * 0.55):] > 0.5)[0] + int(h * 0.55)
    if len(long_rows) >= 3:
        # 连续行聚簇（间距 <= 3px），取最靠上的簇起点，但限制不高于 0.55h
        clusters = []
        for y in long_rows:
            if clusters and y - clusters[-1][-1] <= 3:
                clusters[-1].append(y)
            else:
                clusters.append([y])
        # 选行数最多的簇（标题栏表格横线密集区），并列时取更靠下的
        best = max(clusters, key=lambda c: (len(c), c[0]))
        top = int(best[0])
        if h * 0.55 <= top <= h * 0.90:
            return max(0, top - int(h * 0.02)), "line_cluster"

    return int(h * 0.65), "fallback_65pct"


def _encode(img) -> bytes:
    import cv2
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("标题栏区域 PNG 编码失败")
    return buf.tobytes()


class LocatorStub(RegionLocator):
    async def locate(self, page: PageContext) -> list[PageContext]:
        return [page]


class LocatorReal(RegionLocator):
    """底部标题栏裁剪；检测不可信时整页兜底。"""

    async def locate(self, page: PageContext) -> list[PageContext]:
        img = _decode(page)
        if img is None:
            return [page]

        h, w = img.shape[:2]
        if w < 300 or h < 300:
            return [page]

        import cv2
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        top, source = _title_block_top(gray)
        # 多模板匹配：命中模板时按 template.locate.crop_top_ratio 覆盖裁剪起点
        template = (page.extension_data or {}).get("template") or {}
        locate_cfg = template.get("locate") or {}
        ratio = locate_cfg.get("crop_top_ratio")
        if ratio is not None and 0 < float(ratio) < 0.9:
            top = int(h * float(ratio))
            source = f"template:{template.get('_template_key', '?')}"
        # 安全边界：裁剪高度至少 10% 页高，至多 40%（避免误裁成细条）
        crop_h = h - top
        if crop_h < h * 0.10:
            top, source = int(h * 0.65), "fallback_too_thin"
        elif crop_h > h * 0.40:
            top, source = int(h * 0.60), "fallback_too_tall"

        region = img[top:, :]
        cropped = PageContext(
            image=_encode(region),
            source_ref=page.source_ref,
            page_index=page.page_index,
            dpi_hint=page.dpi_hint,
            extension_data={**(page.extension_data or {}), "locate": {
                "crop": {"x": 0, "y": top, "w": w, "h": h - top},
                "source": source, "focus": "title_block",
            }},
        )
        return [cropped]


class LocatorNoop(RegionLocator):
    async def locate(self, page: PageContext) -> list[PageContext]:
        return []


def build_locator(name: str = "real") -> RegionLocator:
    return {"stub": LocatorStub, "real": LocatorReal, "noop": LocatorNoop}[name]()
