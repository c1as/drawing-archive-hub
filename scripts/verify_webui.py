"""WebUI 静态校验：内联 JS 语法、HTML 结构闭合、DOM id 引用一致性。

用法：
    python scripts/verify_webui.py [路径/到/界面.html]

默认校验仓库根的「图纸识别归档中枢-WebUI-V4.html」。
退出码 0 表示全部通过，非 0 表示存在问题。
"""
from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML = ROOT / "图纸识别归档中枢-WebUI-V4.html"

VOID_TAGS = {
    "meta", "input", "img", "br", "hr", "use", "path", "rect", "circle",
    "ellipse", "polygon", "source", "link", "area", "base", "col", "embed",
    "param", "track", "wbr",
}


class StructureChecker(HTMLParser):
    """检查标签是否正确闭合（忽略 void 元素与自闭合标签）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        pass

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            idx = len(self.stack) - 1 - self.stack[::-1].index(tag)
            self.errors.append(("unclosed-before-close", tag))
            del self.stack[idx:]
        else:
            self.errors.append(("stray-close", tag))


def extract_inline_js(html: str) -> str:
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S | re.I)
    return "\n".join(scripts)


def collect_ids(html: str) -> set[str]:
    return set(re.findall(r"\bid\s*=\s*[\"']([^\"']+)[\"']", html))


def collect_id_refs(html: str) -> set[str]:
    refs: set[str] = set()
    refs.update(re.findall(r"getElementById\(\s*[\"']([^\"']+)[\"']\s*\)", html))
    # 页面内定义了 $ = id => document.getElementById(id)，引用形如 $('xxx')
    refs.update(re.findall(r"\$\(\s*[\"']([A-Za-z_][\w-]*)[\"']\s*\)", html))
    refs.update(re.findall(r"querySelector\(\s*[\"']#([A-Za-z_][\w-]*)[\"']\s*\)", html))
    refs.update(re.findall(r"querySelectorAll\(\s*[\"']#([A-Za-z_][\w-]*)[\"']\s*\)", html))
    return refs


def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_HTML
    if not target.is_file():
        print(f"[FAIL] 文件不存在: {target}")
        return 1

    html = target.read_text(encoding="utf-8")
    failed = 0

    # 1) HTML 结构闭合
    checker = StructureChecker()
    checker.feed(html)
    if checker.stack or checker.errors:
        failed += 1
        print(f"[FAIL] HTML 结构: 未闭合 {checker.stack[-5:]}，错误 {checker.errors[:5]}")
    else:
        print("[PASS] HTML 结构闭合")

    # 2) DOM id 引用一致性
    ids = collect_ids(html)
    refs = collect_id_refs(html)
    missing = sorted(refs - ids)
    if missing:
        failed += 1
        print(f"[FAIL] DOM id 引用缺失 {len(missing)} 项: {missing[:10]}")
    else:
        print(f"[PASS] DOM id 引用完整（{len(ids)} 个 id，{len(refs)} 处静态引用）")

    # 3) 内联 JS 落盘，供调用方做 node --check
    js = extract_inline_js(html)
    if not js.strip():
        failed += 1
        print("[FAIL] 未提取到内联 JS")
    else:
        out = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path("webui_inline.js")
        out.write_text(js, encoding="utf-8")
        print(f"[PASS] 内联 JS 已提取到 {out}（{len(js)} 字符）")

    print(f"\n结果：{'全部通过' if failed == 0 else f'{failed} 项失败'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
