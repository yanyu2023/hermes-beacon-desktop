#!/usr/bin/env python3
"""生成 Hermes 信使灯自有图标（几何绘制，不依赖任何字体，零侵权）"""
from PIL import Image, ImageDraw

SS = 8  # 超采样倍数

def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m

def vgrad(size, c1, c2):
    img = Image.new("RGB", (1, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / max(1, size - 1)
        d.point((0, y), tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    return img.resize((size, size), Image.NEAREST)

def draw_h(d, size, color):
    """画字母 H：两条圆角竖条 + 中间横杠"""
    w = max(1, int(round(size * 0.135)))     # 竖条宽
    top = int(round(size * 0.265))
    bot = int(round(size * 0.735))
    lx = int(round(size * 0.285))
    rx = int(round(size * 0.715)) - w
    bar_top = int(round(size * 0.455))
    bar_bot = int(round(size * 0.545))
    r = max(1, w // 2)
    d.rounded_rectangle([lx, top, lx + w, bot], radius=r, fill=color)
    d.rounded_rectangle([rx, top, rx + w, bot], radius=r, fill=color)
    d.rectangle([lx, bar_top, rx + w, bar_bot], fill=color)

def make(size, top_color, bot_color, h_color=(255, 255, 255, 255)):
    s = size * SS if size * SS <= 2048 else 2048
    img = vgrad(s, top_color, bot_color).convert("RGBA")
    img.putalpha(rounded_mask(s, int(s * 0.225)))
    d = ImageDraw.Draw(img)
    draw_h(d, s, h_color)
    return img.resize((size, size), Image.LANCZOS)

# ---- 品牌配色（应用图标固定用蓝） ----
BRAND_TOP = (60, 130, 246)   # #3c82f6
BRAND_BOT = (23, 68, 190)    # #1744be

STATES = {
    "working": ((56, 189, 248), (2, 108, 190)),
    "idle":    ((52, 211, 153), (4, 120, 87)),
    "error":   ((248, 113, 113), (153, 27, 27)),
    "offline": ((250, 204, 21), (161, 98, 7)),
}

OUT = "/root/pet-app/assets"

# 1) 应用图标 icon.ico（多尺寸）
ico_sizes = [256, 128, 64, 48, 32, 16]
imgs = [make(s, BRAND_TOP, BRAND_BOT) for s in ico_sizes]
imgs[0].save(f"{OUT}/icon.ico", format="ICO", sizes=[(s, s) for s in ico_sizes])
for s, im in zip(ico_sizes, imgs):
    im.save(f"{OUT}/app-{s}.png")

# 2) 托盘图标：白细框 + 黑底 + 中间灰屏 + 双发光圆点 + 右下两道斜杠（颜色跟状态走）
import math
from PIL import ImageFilter

TRAY_STATES = {
    "idle":    (148, 163, 184),  # 灰 #94a3b8
    "working": (56, 189, 248),   # 蓝 #38bdf8
    "waiting": (245, 158, 11),   # 橙 #f59e0b（闪烁）
    "done":    (52, 211, 153),   # 绿 #34d399
    "error":   (248, 113, 113),  # 红 #f87171
    "offline": (239, 68, 68),    # 红 #ef4444（与出错同色，靠闪烁区分）
}


def draw_tray(size, fg):
    """按 AI Passport 造型画托盘图标"""
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 白色细外框
    pad = max(1, round(S * 0.030))
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=round(S * 0.240), fill=(255, 255, 255, 255))
    # 黑色内块
    d.rounded_rectangle([pad, pad, S - 1 - pad, S - 1 - pad],
                        radius=round(S * 0.220), fill=(10, 11, 13, 255))

    # 中间深灰圆角屏
    sw, sh = round(S * 0.640), round(S * 0.460)
    sx = (S - sw) // 2
    sy = (S - sh) // 2 - round(S * 0.080)
    d.rounded_rectangle([sx, sy, sx + sw, sy + sh],
                        radius=round(sw * 0.130), fill=(30, 33, 38, 255))

    # 双发光圆点（放大，32px 下才看得清颜色）
    dr = round(S * 0.105)
    gap = round(S * 0.080)
    cy = sy + sh // 2
    centers = [S // 2 - gap // 2 - dr, S // 2 + gap // 2 + dr]

    g = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(g)
    for cx in centers:
        gd.ellipse([cx - dr * 2, cy - dr * 2, cx + dr * 2, cy + dr * 2], fill=fg + (110,))
    g = g.filter(ImageFilter.GaussianBlur(S * 0.022))
    img = Image.alpha_composite(img, g)
    d = ImageDraw.Draw(img)
    for cx in centers:
        d.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=fg + (255,))

    # 右下两道斜杠
    bw = round(S * 0.030)
    bh = round(S * 0.130)
    bgap = round(S * 0.045)
    skew = bh * math.tan(math.radians(22))
    x_right = S - round(S * 0.185)
    y_bot = S - round(S * 0.175)
    y_top = y_bot - bh
    for k in (1, 0):
        x1 = x_right - k * (bw + bgap) - bw
        x2 = x1 + bw
        d.polygon([(x1 + skew, y_top), (x2 + skew, y_top),
                   (x2, y_bot), (x1, y_bot)], fill=fg + (255,))

    return img.resize((size, size), Image.LANCZOS)


# 32px 主图 + 64px @2x（Electron 自动按 DPI 挑）
for name, fg in TRAY_STATES.items():
    draw_tray(32, fg).save(f"{OUT}/tray-{name}.png")
    draw_tray(64, fg).save(f"{OUT}/tray-{name}@2x.png")

# 「等你」「失联」各生成一帧暗的，供托盘闪烁用（1.2s 一轮，与主窗口呼吸同节奏）
for blink_name in ("waiting", "offline"):
    for size, suffix in ((32, ""), (64, "@2x")):
        im = draw_tray(size, TRAY_STATES[blink_name])
        dim = im.copy()
        dim.putalpha(dim.getchannel("A").point(lambda v: int(v * 0.5)))
        dim.save(f"{OUT}/tray-{blink_name}-dim{suffix}.png")

# 默认托盘（无状态时用 working 色）
draw_tray(32, TRAY_STATES["working"]).save(f"{OUT}/tray.png")
draw_tray(64, TRAY_STATES["working"]).save(f"{OUT}/tray@2x.png")

print("生成完成：")
import os
for f in sorted(os.listdir(OUT)):
    print(" ", f, os.path.getsize(os.path.join(OUT, f)), "字节")
