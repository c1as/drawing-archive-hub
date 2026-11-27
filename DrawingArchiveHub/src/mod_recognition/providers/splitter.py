"""拆分 Provider：按页拆分并排/拼接的多页图纸。

Real 实现用垂直投影找"接近全白的分隔带"把并排页切开；单页图纸（含 A3 横版）
无稳定分隔带时单页直通。切分元数据写入 extension_data，不新增 DTO 字段。
"""
from __future__ import annotations

from arch_contracts import PageContext, Splitter


def _decode(page: PageContext):
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(page.image, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _split_bands(col_ink, width: int):
    """找垂直空白带 (start, end, width)；要求位于页面中部且足够宽。"""
    thr = 0.005
    min_w = max(20, int(width * 0.01))
    mask = col_ink < thr
    bands = []
    start = None
    for x, low in enumerate(mask):
        if low and start is None:
            start = x
        if not low and start is not None:
            if x - start >= min_w:
                bands.append((start, x, x - start))
            start = None
    if start is not None and width - start >= min_w:
        bands.append((start, width, width - start))
    # 只保留中部带，排除页边空白
    return [b for b in bands if width * 0.15 < b[0] < width * 0.85]


def _encode(img) -> bytes:
    import cv2
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("拆分页 PNG 编码失败")
    return buf.tobytes()


class SplitterStub(Splitter):
    async def split(self, page: PageContext) -> list[PageContext]:
        return [page]


class SplitterReal(Splitter):
    """并排多页检测 + 单页直通；每页带 split 元数据。"""

    async def split(self, page: PageContext) -> list[PageContext]:
        img = _decode(page)
        if img is None:
            return [page]

        h, w = img.shape[:2]
        if w < 300 or h < 300:
            return [page]

        import numpy as np
        gray = __import__("cv2").cvtColor(img, __import__("cv2").COLOR_BGR2GRAY)
        bw = __import__("cv2").threshold(gray, 200, 255, __import__("cv2").THRESH_BINARY_INV)[1] > 0
        bands = _split_bands(bw.mean(axis=0), w)
        if not bands:
            page.extension_data = {**(page.extension_data or {}),
                                   "split": {"pages": 1, "reason": "single_page"}}
            return [page]

        # 以空白带中心为切点，从左到右切出子图
        cuts = [0] + [(b[0] + b[1]) // 2 for b in bands] + [w]
        parts = []
        for idx in range(len(cuts) - 1):
            x0, x1 = cuts[idx], cuts[idx + 1]
            if x1 - x0 < w * 0.15:  # 过窄碎片丢弃
                continue
            sub = img[:, x0:x1]
            parts.append(PageContext(
                image=_encode(sub),
                source_ref=f"{page.source_ref}#part{idx + 1}" if page.source_ref else f"#part{idx + 1}",
                page_index=idx,
                dpi_hint=page.dpi_hint,
                extension_data={**(page.extension_data or {}), "split": {
                    "pages": len(bands) + 1, "part": idx + 1,
                    "x_range": [x0, x1], "bands": len(bands),
                }},
            ))

        if len(parts) <= 1:
            page.extension_data = {**(page.extension_data or {}),
                                   "split": {"pages": 1, "reason": "no_valid_cut"}}
            return [page]
        return parts


class SplitterNoop(Splitter):
    async def split(self, page: PageContext) -> list[PageContext]:
        return []


def build_splitter(name: str = "real") -> Splitter:
    return {"stub": SplitterStub, "real": SplitterReal, "noop": SplitterNoop}[name]()
