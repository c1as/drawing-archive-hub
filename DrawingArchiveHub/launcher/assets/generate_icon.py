"""生成图纸识别归档中枢启动器图标。

输出：
- launcher_icon_1024.png  高清主图
- launcher_icon_512.png   常用尺寸
- launcher_icon.ico       Windows 多尺寸图标（16/24/32/48/64/128/256）
- icon-preview.png        设计预览（含小尺寸实拍）

依赖：Pillow（Python 3.12 环境已安装）。
运行：python generate_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

OUT = Path(__file__).resolve().parent

BLUE_LIGHT = (59, 130, 246)
BLUE_DARK = (29, 78, 216)
BLUE_LINE = (37, 99, 235)
GRID = (219, 234, 254)
FOLD = (191, 219, 254)
FOLD_SHADE = (147, 197, 253)
GREEN = (5, 150, 105)
WHITE = (255, 255, 255)


def _px(v: float, n: int) -> float:
    return v * n


def _stroke(draw: ImageDraw.ImageDraw, points, fill, width: float, joint: str = "curve") -> None:
    draw.line(points, fill=fill, width=max(1, int(round(width))), joint=joint)


def draw_icon(size: int, *, detail: bool = True, supersample: int = 8) -> Image.Image:
    """按目标尺寸绘制图标；先超采样再缩小，保证小字号清晰。"""
    n = size * supersample
    # 背景：对角渐变，圆角方块，四周透明
    g = Image.linear_gradient("L").resize((n, n), Image.Resampling.BICUBIC)
    gx = g.rotate(90, expand=False)
    blend = Image.blend(g, gx, 0.5)
    bg = ImageOps.colorize(blend, black=BLUE_LIGHT, white=BLUE_DARK).convert("RGBA")

    pad = _px(0.035, n)
    radius = _px(0.235, n)
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad, pad, n - pad, n - pad), radius=radius, fill=255
    )
    bg.putalpha(mask)

    # 内高光边框，强化圆角质感
    gloss = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    gd.rounded_rectangle(
        (pad + _px(0.008, n), pad + _px(0.008, n),
         n - pad - _px(0.008, n), n - pad - _px(0.008, n)),
        radius=radius - _px(0.008, n),
        outline=(WHITE[0], WHITE[1], WHITE[2], 58),
        width=max(1, int(_px(0.006, n))),
    )
    bg.alpha_composite(gloss)

    art = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)

    # 图纸：白色圆角矩形 + 轻微投影
    doc = (_px(0.245, n), _px(0.195, n), _px(0.775, n), _px(0.805, n))
    doc_radius = _px(0.035, n)
    d.rounded_rectangle(
        (doc[0], doc[1] + _px(0.018, n), doc[2], doc[3] + _px(0.018, n)),
        radius=doc_radius, fill=(15, 23, 42, 48),
    )
    d.rounded_rectangle(doc, radius=doc_radius, fill=WHITE + (255,))

    fold = _px(0.135, n)
    d.polygon(
        [(doc[2] - fold, doc[1]), (doc[2], doc[1]), (doc[2], doc[1] + fold)],
        fill=FOLD + (255,),
    )
    d.line(
        [(doc[2] - fold, doc[1]), (doc[2], doc[1] + fold)],
        fill=FOLD_SHADE + (255,), width=max(1, int(_px(0.008, n))),
    )

    if detail:
        # 图纸网格与示意文字线（仅大尺寸保留细节）
        grid_layer = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        gg = ImageDraw.Draw(grid_layer)
        x0, y0, x1, y1 = doc
        step = _px(0.085, n)
        x = x0 + step
        while x < x1 - fold * 0.4:
            gg.line([(x, y0 + fold + _px(0.02, n)), (x, y1 - _px(0.03, n))],
                    fill=GRID + (255,), width=max(1, int(_px(0.004, n))))
            x += step
        y = y0 + fold + step
        while y < y1 - _px(0.03, n):
            gg.line([(x0 + _px(0.03, n), y), (x1 - _px(0.03, n), y)],
                    fill=GRID + (255,), width=max(1, int(_px(0.004, n))))
            y += step
        doc_mask = Image.new("L", (n, n), 0)
        ImageDraw.Draw(doc_mask).rounded_rectangle(doc, radius=doc_radius, fill=255)
        grid_layer.putalpha(Image.composite(grid_layer.getchannel("A"), Image.new("L", (n, n), 0), doc_mask))
        art.alpha_composite(grid_layer)
        d = ImageDraw.Draw(art)
        for i, yy in enumerate((0.365, 0.445, 0.525)):
            length = (0.19, 0.15, 0.17)[i]
            d.rounded_rectangle(
                (_px(0.29, n), _px(yy - 0.009, n),
                 _px(0.29 + length, n), _px(yy + 0.009, n)),
                radius=_px(0.009, n), fill=(148, 163, 184, 255),
            )

    # 放大镜：白色描边让手柄在蓝底上也能分离
    cx, cy = _px(0.505, n), _px(0.515, n)
    r = _px(0.165, n)
    handle_start = (cx + r * 0.707, cy + r * 0.707)
    handle_end = (_px(0.795, n), _px(0.805, n))
    handle_w = _px(0.088, n)
    d.line([handle_start, handle_end], fill=WHITE + (255,), width=int(handle_w))
    d.line([handle_start, handle_end], fill=BLUE_LINE + (255,), width=int(handle_w * 0.68))
    d.ellipse(
        (cx - r, cy - r, cx + r, cy + r),
        fill=WHITE + (255,), outline=BLUE_LINE + (255,), width=max(1, int(_px(0.05, n))),
    )
    # 识别完成勾
    check_w = max(1, int(_px(0.052 if size >= 24 else 0.062, n)))
    _stroke(
        d,
        [(cx - _px(0.075, n), cy + _px(0.005, n)),
         (cx - _px(0.018, n), cy + _px(0.062, n)),
         (cx + _px(0.088, n), cy - _px(0.058, n))],
        GREEN + (255,), check_w,
    )

    bg.alpha_composite(art)
    return bg.resize((size, size), Image.Resampling.LANCZOS)


def _font(size: int) -> ImageFont.ImageFont:
    for path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def build_preview(master: Image.Image) -> None:
    canvas = Image.new("RGBA", (900, 720), (244, 246, 250, 255))
    d = ImageDraw.Draw(canvas)
    label_font = _font(18)
    title_font = _font(24)
    sub_font = _font(16)

    # 大图
    big = master.resize((512, 512), Image.Resampling.LANCZOS)
    canvas.alpha_composite(big, (48, 48))

    # 小尺寸实拍：直接贴 ICO 内的实际像素，便于观察辨识度
    x = 620
    y = 70
    for size in (64, 48, 32, 24, 16):
        d.text((x, y + 18), f"{size}px", fill=(100, 116, 139, 255), font=label_font)
        icon = draw_icon(size, detail=size >= 48, supersample=8)
        canvas.alpha_composite(icon, (x + 92, y))
        y += 92

    d.text((48, 600), "图纸识别归档中枢 · 启动器图标", fill=(15, 23, 42, 255), font=title_font)
    d.text((48, 638), "圆角蓝底 / 折角图纸 / 放大镜识别 / 归档完成", fill=(100, 116, 139, 255), font=sub_font)
    canvas.convert("RGB").save(OUT / "icon-preview.png", quality=95)


def main() -> None:
    master = draw_icon(1024, detail=True, supersample=2)
    master.save(OUT / "launcher_icon_1024.png")
    master.resize((512, 512), Image.Resampling.LANCZOS).save(OUT / "launcher_icon_512.png")

    sizes = [16, 24, 32, 48, 64, 128, 256]
    # Pillow 只能从母版缩小，不能把 16px 放大成 256px，因此用 256px 作为 ICO 母版
    ico_master = draw_icon(256, detail=True, supersample=4)
    ico_master.save(
        OUT / "launcher_icon.ico",
        format="ICO",
        sizes=[(s, s) for s in sizes],
    )
    build_preview(master)
    print("生成完成：", ", ".join(p.name for p in sorted(OUT.glob("*"))))


if __name__ == "__main__":
    main()
