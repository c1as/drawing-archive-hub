"""OCR Provider：Stub / HTTP 客户端（调独立 Ocr.Service）/ Noop。

实现 Arch.Contracts.OcrEngine 协议，与 ocr-service 的引擎三态语义一致。
"""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
import uuid

from arch_contracts import Box, OcrEngine, OcrOptions, OcrResult

_DEFAULT_URL = "http://127.0.0.1:8811"


class OcrEngineStub(OcrEngine):
    name = "stub"

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        return OcrResult(
            text="零件号 HT-2380-0451\n大客户A\n版本 v3",
            boxes=[Box(text="零件号 HT-2380-0451", confidence=0.99, x=10, y=10, w=180, h=20)],
            confidence=0.97, engine="stub", extension_data={"image_bytes": len(image)},
        )

    def health(self) -> dict:
        return {"status": "ok", "engine": "stub"}

    async def warmup(self) -> None:
        return None

    async def close(self) -> None:
        return None


class OcrEngineNoop(OcrEngine):
    name = "noop"

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        return OcrResult(text="", confidence=0.0, engine="noop")

    def health(self) -> dict:
        return {"status": "ok", "engine": "noop"}

    async def warmup(self) -> None:
        return None

    async def close(self) -> None:
        return None


class OcrClientHttp(OcrEngine):
    """HTTP 客户端：调独立 OCR 服务的 POST /ocr（multipart/form-data）。

    与 ocr-service/app/main.py 的 /ocr 签名一致：image=UploadFile, dpi=Form,
    preprocess=Form；响应 OcrResult 与主中枢 arch_contracts 同构。
    """

    name = "http"

    def __init__(self, base_url: str = _DEFAULT_URL, timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def recognize(self, image: bytes, options: OcrOptions) -> OcrResult:
        boundary = "----dahOcr" + uuid.uuid4().hex
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="image"; filename="drawing.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + image + (
            f"\r\n--{boundary}\r\n"
            'Content-Disposition: form-data; name="dpi"\r\n\r\n'
            f"{options.dpi}\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="preprocess"\r\n\r\n'
            f"{str(options.preprocess).lower()}\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/ocr", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )

        def _blocking_call() -> dict:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                raise RuntimeError(f"OCR 服务返回 HTTP {exc.code}: {detail}") from exc

        # 自调用场景（8811 服务的调度端点调同源 /ocr）必须把阻塞 IO 移出事件循环，
        # 否则单 worker 的事件循环被自身请求占满 → 服务假死。
        payload = await asyncio.to_thread(_blocking_call)
        return OcrResult(**_normalize_payload(payload))


def _normalize_payload(payload: dict) -> dict:
    """兼容 ocr-service 的逐页扩展字段：page/pages 收进 extension_data。

    服务端 Box 增加了 page、OcrResult 增加了 pages；主中枢 DTO 由契约冻结锁定，
    不新增字段。此处在消费者边界保留扩展信息，不丢失页码语义。
    """
    data = dict(payload)
    boxes = []
    for box in data.get("boxes") or []:
        item = dict(box)
        page = item.pop("page", None)
        if page is not None:
            ext = dict(item.get("extension_data") or {})
            ext.setdefault("page", page)
            item["extension_data"] = ext
        boxes.append(item)
    if "boxes" in data:
        data["boxes"] = boxes
    pages = data.pop("pages", None)
    if pages is not None:
        ext = dict(data.get("extension_data") or {})
        ext.setdefault("pages", pages)
        data["extension_data"] = ext
    return data

    def health(self) -> dict:
        try:
            with urllib.request.urlopen(self.base_url + "/health", timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {"status": "unavailable", "error": str(exc)}

    async def warmup(self) -> None:
        req = urllib.request.Request(self.base_url + "/warmup", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            resp.read()

    async def close(self) -> None:
        return None


def build_ocr(name: str = "http", base_url: str = _DEFAULT_URL) -> OcrEngine:
    if name == "http":
        return OcrClientHttp(base_url)
    return {"stub": OcrEngineStub, "noop": OcrEngineNoop}[name]()
