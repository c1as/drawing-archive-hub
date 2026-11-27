"""冒烟测试：用 TestClient 验证契约（无需起真实端口）。
运行：python smoke_test.py
注意：自检固定 stub 引擎，断言预设样本与固定文本；与生产默认 paddle 无关。
"""
import io
import os
import sys
from pathlib import Path

# 自检不依赖真模型：必须在导入 app.main 前锁定 stub
os.environ["OCR_ENGINE"] = "stub"

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app

client = TestClient(app)
passed = 0


def check(name, cond):
    global passed
    assert cond, f"FAIL: {name}"
    passed += 1
    print(f"  PASS  {name}")


def main():
    print("== OCR 服务冒烟测试 ==")
    # 1) 健康检查
    r = client.get("/health")
    check("GET /health 返回 200", r.status_code == 200)
    check("health 含 engine 状态", r.json()["engine"]["engine"] == "stub")

    # 2) 就绪
    r = client.get("/ready")
    check("GET /ready ready=true", r.json()["ready"] is True)

    # 3) 预热
    r = client.post("/warmup")
    check("POST /warmup warmed=true", r.json()["warmed"] is True)

    # 4) 识别：构造一张真实 PNG（PDF-only 默认，图片需显式 allow_image=true）
    buf = io.BytesIO()
    Image.new("RGB", (320, 120), "white").save(buf, format="PNG")
    r = client.post("/ocr", files={"image": ("sample.png", buf.getvalue(), "image/png")},
                    data={"dpi": 200, "preprocess": "true"})
    check("图片默认被拒（PDF-only）", r.status_code == 400)
    r = client.post("/ocr", files={"image": ("sample.png", buf.getvalue(), "image/png")},
                    data={"dpi": 200, "preprocess": "true", "allow_image": "true"})
    check("显式 allow_image 可识别图片", r.status_code == 200)
    out = r.json()
    check("返回含文本", "HT-2380-0451" in out["text"])
    check("返回含 boxes", len(out["boxes"]) == 3)
    check("返回含扩展位", out["extension_data"]["mode"] == "stub")
    check("图片识别也带图号核验", "verification" in out["extension_data"])

    # 5) 边界：空文件
    r = client.post("/ocr", files={"image": ("empty.png", b"", "image/png")})
    check("空文件返回 400", r.status_code == 400)

    # 6) 边界：非图片非 PDF（截图中的 500 场景）
    r = client.post("/ocr", files={"image": ("note.txt", b"plain text", "text/plain")})
    check("非法文件返回 400", r.status_code == 400)
    check("非法文件错误信息为中文", "仅识别 PDF" in r.json()["error"]["message"])

    # 7) PDF：用工作区真实票据 PDF 做端到端（存在则测，缺失则构造最小 PDF 兜底）
    sample = Path("D:/workbuuddy工作区/ocr测试图纸/208、T202745R59托架.pdf")
    if sample.is_file():
        pdf_bytes = sample.read_bytes()
        expect_pages = 8
    else:
        buf = io.BytesIO()
        Image.new("RGB", (320, 120), "white").save(buf, format="PDF")
        pdf_bytes = buf.getvalue()
        expect_pages = 1
    r = client.post("/ocr", files={"image": ("ticket.pdf", pdf_bytes, "application/pdf")},
                    data={"dpi": 200, "preprocess": "true"})
    check("PDF 上传返回 200", r.status_code == 200)
    out = r.json()
    check("PDF 页数正确", out["pages"] == expect_pages)
    check("PDF boxes 标注页码", all(b["page"] >= 1 for b in out["boxes"]))
    check("PDF 扩展位标注来源", out["extension_data"]["source_type"] == "pdf")
    check("PDF 含识别文本", bool(out["text"].strip()))
    check("PDF 自动核验图号", out["extension_data"]["verification"]["verdict"] in
          ("verified", "needs_review", "rejected"))

    print(f"\n全部通过：{passed} 项断言")
    return 0


if __name__ == "__main__":
    sys.exit(main())
