"""Mod.Recognition 单元测试：全 Stub 链路、各 Provider 三态、协议符合、真实正则解析。"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, os.path.abspath(_SRC))

from arch_contracts import (  # noqa: E402
    OcrEngine, OcrResult, PageClassifier, PageContext, PartNumberParser,
    RecognitionPipeline, RecognizedDrawing, RegionLocator, Splitter,
)
from mod_recognition import build_pipeline  # noqa: E402
from mod_recognition.providers import (  # noqa: E402
    OcrEngineStub, OcrEngineNoop, ParserReal, build_locator, build_parser,
)


def run(coro):
    return asyncio.run(coro)


IMG = b"\x89PNG\r\n" + b"x" * 2048  # 足够大，real 分类判定为目标


def test_all_stub_pipeline():
    """全 Stub 链路：证明 5 Provider 编排正确，不依赖 OCR。"""
    pipeline = build_pipeline(classifier="stub", splitter="stub", locator="stub", ocr="stub", parser="stub")
    report = run(pipeline.run_with_report(PageContext(image=IMG, source_ref="s1")))
    assert [s.stage for s in report.stages] == ["classify", "split", "locate", "ocr", "parse"]
    assert all(s.ok for s in report.stages)
    assert report.recognized_part == "HT-2380-0451"
    assert report.confidence == pytest.approx(0.98)
    assert report.errors == []


def test_run_protocol_returns_drawing():
    pipeline = build_pipeline(ocr="stub")
    drawing = run(pipeline.run(PageContext(image=IMG)))
    assert isinstance(drawing, RecognizedDrawing)
    assert drawing.part_number.value == "HT-2380-0451"


def test_real_classifier_with_small_image():
    pipeline = build_pipeline(classifier="real", ocr="stub")
    report = run(pipeline.run_with_report(PageContext(image=b"tiny")))
    assert any("非目标图纸" in e for e in report.errors)


def test_noop_providers_break_chain():
    pipeline = build_pipeline(classifier="stub", splitter="noop", ocr="stub")
    report = run(pipeline.run_with_report(PageContext(image=IMG)))
    assert "拆分为空" in report.errors


def test_real_parser_regex():
    parser = ParserReal()
    result = OcrResult(text="图纸 零件号: HT-2380-0451 版本v3", confidence=0.9, engine="stub")
    drawing = run(parser.parse(result))
    assert drawing.part_number.value == "HT-2380-0451"
    # S8：解析置信度独立于 OCR 全局值（标签命中 0.95 × (0.6+0.4×0.9) = 0.912）
    assert abs(drawing.part_number.confidence - 0.912) < 1e-6


def test_real_parser_bare_pn_with_suffix():
    """真实图纸图号带 _CRC 等短后缀，且材料牌号噪声频次不占优时应取图号。"""
    parser = ParserReal()
    text = ("As drawn/如图 TD90320R167_CRC\nTD90320R167_CRC\n"
            "Mat1.: G26CrMo4+QT1\nG26CrMo4+QT1 DIN EN 10293")
    result = OcrResult(text=text, confidence=0.9, engine="paddle")
    drawing = run(parser.parse(result))
    assert drawing.part_number.value == "TD90320R167"


def test_real_parser_no_match():
    parser = ParserReal()
    result = OcrResult(text="无零件号文本", confidence=0.9)
    assert run(parser.parse(result)) is None


def test_real_parser_trailing_underscore_does_not_split_candidate():
    """标题栏图号 OCR 常带孤立下划线：归一化后应与无后缀写法合并计数。"""
    parser = ParserReal()
    text = ("Mat1.: G26CrMo4+QT1\nG26CrMo4+QT1(1.7221) DIN EN 10293\n"
            "TD90320R167_\nTD90320R167_CRC")
    drawing = run(parser.parse(OcrResult(text=text, confidence=0.94, engine="paddle")))
    assert drawing.part_number.value == "TD90320R167"


def test_real_parser_same_length_tie_prefers_last_occurrence():
    """裁剪 OCR 下主图号在末行、镜像号在上方：同频次同长度应取最后出现者。"""
    parser = ParserReal()
    text = "T411188R30 spieaelbildlich/镜像\nT411188R15\nT411188R29"
    drawing = run(parser.parse(OcrResult(text=text, confidence=0.95, engine="paddle")))
    assert drawing.part_number.value == "T411188R29"


# ---- S4/S5/S6 Real Provider 真实现测试 ----
_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _fixture(name: str) -> bytes:
    with open(os.path.join(_FIXTURES, name), "rb") as fh:
        return fh.read()


def test_real_classifier_distinguishes_drawing_from_blank():
    """图框+文本特征：合成图纸高分、纯白图低分。"""
    from mod_recognition.providers import build_classifier
    clf = build_classifier("real")
    synth = run(clf.classify(PageContext(image=_fixture("synthetic_drawing.png"))))
    blank = run(clf.classify(PageContext(image=_fixture("blank.png"))))
    assert synth >= 0.8
    assert blank < 0.3
    assert synth - blank > 0.5


def test_real_classifier_records_features_in_extension():
    from mod_recognition.providers import build_classifier
    page = PageContext(image=_fixture("synthetic_drawing.png"))
    run(build_classifier("real").classify(page))
    feat = (page.extension_data or {}).get("classify", {})
    assert feat.get("long_h_lines", 0) >= 3 and feat.get("long_v_lines", 0) >= 3
    assert feat.get("text_blocks", 0) > 0


def test_real_splitter_splits_side_by_side_pages():
    """并排两页（中间空白带）应切成 2 份；单页图纸不切。"""
    from mod_recognition.providers import build_splitter
    sp = build_splitter("real")
    two = run(sp.split(PageContext(image=_fixture("two_pages.png"), source_ref="doc")))
    one = run(sp.split(PageContext(image=_fixture("synthetic_drawing.png"))))
    assert len(two) == 2
    assert [p.page_index for p in two] == [0, 1]
    assert all("#part" in p.source_ref for p in two)
    assert len(one) == 1


def test_real_splitter_falls_back_on_non_image_bytes():
    from mod_recognition.providers import build_splitter
    assert len(run(build_splitter("real").split(PageContext(image=IMG)))) == 1


def test_real_locator_crops_title_block():
    """定位：裁剪底部标题栏，记录 crop 坐标，区域图明显小于整页。"""
    from mod_recognition.providers import build_locator
    loc = build_locator("real")
    original = _fixture("synthetic_drawing.png")
    regions = run(loc.locate(PageContext(image=original, source_ref="doc")))
    assert len(regions) == 1
    meta = (regions[0].extension_data or {}).get("locate", {})
    assert meta.get("focus") == "title_block"
    assert meta.get("crop", {}).get("y", 0) > 0
    assert len(regions[0].image) < len(original)  # 裁剪后字节更小


def test_real_locator_falls_back_on_non_image_bytes():
    from mod_recognition.providers import build_locator
    regions = run(build_locator("real").locate(PageContext(image=IMG)))
    assert len(regions) == 1 and regions[0].image == IMG


def test_ocr_stub_and_noop():
    for engine in (OcrEngineStub(), OcrEngineNoop()):
        r = run(engine.recognize(b"img", None))
        assert isinstance(r, OcrResult)
        assert engine.health()["status"] == "ok"


def test_protocols_conformance():
    assert isinstance(build_pipeline(), RecognitionPipeline)
    assert isinstance(OcrEngineStub(), OcrEngine)
    assert isinstance(OcrEngineNoop(), OcrEngine)
    assert isinstance(ParserReal(), PartNumberParser)
    from mod_recognition.providers import build_classifier, build_splitter
    assert isinstance(build_classifier("stub"), PageClassifier)
    assert isinstance(build_splitter("stub"), Splitter)
    assert isinstance(build_locator("stub"), RegionLocator)


def test_bad_provider_name():
    from mod_recognition.providers import build_classifier
    with pytest.raises(KeyError):
        build_classifier("unknown")


def test_stage_elapsed_recorded():
    pipeline = build_pipeline(ocr="stub")
    report = run(pipeline.run_with_report(PageContext(image=IMG)))
    assert all(s.elapsed_ms >= 0 for s in report.stages)


def test_http_ocr_client_does_not_block_event_loop():
    """自调用场景：HTTP OCR 不能阻塞事件循环，否则 8811 调度端点会自己把自己打死。"""
    import asyncio
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from arch_contracts import OcrOptions
    from mod_recognition.providers import OcrClientHttp

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            payload = json.dumps({
                "text": "TD90520R328", "boxes": [], "confidence": 0.9, "engine": "stub",
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ticks = []

    async def scenario():
        async def ticker():
            for _ in range(5):
                await asyncio.sleep(0)
                ticks.append(1)
        client = OcrClientHttp(base_url=f"http://127.0.0.1:{server.server_port}")
        await asyncio.gather(client.recognize(b"x", OcrOptions()), ticker())

    try:
        run(scenario())
        assert len(ticks) == 5  # 同步阻塞实现会让 ticker 无法运行
    finally:
        server.shutdown()
        server.server_close()


def test_http_ocr_client_multipart_contract():
    """OcrClientHttp 必须按 ocr-service /ocr 的 multipart 契约发请求（旧 JSON 实现会失败）。"""
    import json
    import threading
    from email.message import EmailMessage
    from email.parser import BytesParser
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from arch_contracts import OcrOptions
    from mod_recognition.providers import OcrClientHttp

    captured: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            ctype = self.headers.get("Content-Type", "")
            captured["path"] = self.path
            captured["content_type"] = ctype
            if not ctype.startswith("multipart/form-data; boundary="):
                self.send_response(422)
                self.end_headers()
                return
            boundary = ctype.split("boundary=", 1)[1].strip().strip('"')
            msg = BytesParser(_class=EmailMessage).parsebytes(
                ("Content-Type: multipart/form-data; boundary=" + boundary + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + raw
            )
            fields = {part.get_param("name", header="Content-Disposition"): part for part in msg.iter_parts()}
            captured["fields"] = sorted(fields)
            captured["image"] = fields["image"].get_payload(decode=True)
            captured["dpi"] = fields["dpi"].get_payload(decode=True).decode()
            captured["preprocess"] = fields["preprocess"].get_payload(decode=True).decode()
            payload = json.dumps({
                "text": "零件号 TD90520R328",
                "boxes": [{"text": "TD90520R328", "confidence": 0.95,
                           "x": 1, "y": 2, "w": 3, "h": 4, "page": 2}],
                "confidence": 0.91, "engine": "paddle", "pages": 3,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = OcrClientHttp(base_url=f"http://127.0.0.1:{server.server_port}")
        result = run(client.recognize(b"\x89PNG\r\n" + b"x" * 2048, OcrOptions(dpi=150, preprocess=False)))
        assert result.engine == "paddle"
        assert "TD90520R328" in result.text
        assert captured["path"] == "/ocr"
        assert captured["fields"] == ["dpi", "image", "preprocess"]
        assert captured["image"] == b"\x89PNG\r\n" + b"x" * 2048
        assert captured["dpi"] == "150"
        assert captured["preprocess"] == "false"
        # 服务端逐页扩展字段 page/pages 经消费者适配收进 extension_data，不破坏冻结 DTO
        assert result.extension_data["pages"] == 3
        assert result.boxes[0].extension_data["page"] == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
