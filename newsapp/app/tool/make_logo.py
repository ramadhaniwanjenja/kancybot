"""Draws the KancyAI logo and the Android launcher icons.

Run (needs Pillow):  python tool/make_logo.py   from newsapp/app
Writes assets/logo/kancyai_logo.png (1024 px, for the app and profile pictures),
assets/logo/kancyai_logo_round.png (round crop) and android mipmap ic_launcher.png files.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

APP = Path(__file__).resolve().parents[1]
FONT = "/usr/share/fonts/truetype/open-sans/OpenSans-ExtraBold.ttf"
S = 1024
BG_TOP, BG_BOT = (22, 25, 33), (8, 9, 13)
GOLD_LIGHT, GOLD, GOLD_DARK = (255, 226, 140), (212, 166, 74), (140, 98, 30)
GREEN, RED = (76, 175, 122), (224, 102, 102)


def vgrad(size, top, bot):
    w, h = size
    g = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        g.putpixel((0, y), tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    return g.resize((w, h))


def radial(size, inner, outer, center=(0.35, 0.3)):
    w, h = size
    img = Image.new("RGB", size)
    px = img.load()
    cx, cy = center[0] * w, center[1] * h
    rmax = math.hypot(w, h) * 0.75
    for y in range(h):
        for x in range(w):
            t = min(1.0, math.hypot(x - cx, y - cy) / rmax)
            px[x, y] = tuple(int(inner[i] + (outer[i] - inner[i]) * t) for i in range(3))
    return img


def logo() -> Image.Image:
    img = vgrad((S, S), BG_TOP, BG_BOT).convert("RGBA")
    d = ImageDraw.Draw(img)

    # soft gold glow behind the coin
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((222, 92, 802, 672), fill=GOLD + (90,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(60)))

    # the coin: rim, face with a radial shine, inner ring
    cx, cy, r = 512, 382, 270
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GOLD_DARK)
    face = radial((2 * r, 2 * r), GOLD_LIGHT, GOLD_DARK)
    mask = Image.new("L", (2 * r, 2 * r), 0)
    ImageDraw.Draw(mask).ellipse((14, 14, 2 * r - 14, 2 * r - 14), fill=255)
    img.paste(face, (cx - r, cy - r), mask)
    d.ellipse((cx - r + 40, cy - r + 40, cx + r - 40, cy + r - 40), outline=GOLD_DARK + (200,), width=8)

    # small candles + a rising line across the coin
    candles = [(-150, 50, 60, RED), (-90, 35, 50, GREEN), (-30, 25, 45, GREEN), (30, 20, 40, RED), (90, 0, 50, GREEN), (150, -20, 55, GREEN)]
    for dx, mid, height, col in candles:
        x = cx + dx
        y0, y1 = cy + 120 + mid - height // 2, cy + 120 + mid + height // 2
        d.line((x, y0 - 18, x, y1 + 18), fill=(40, 30, 10, 170), width=5)
        d.rounded_rectangle((x - 16, y0, x + 16, y1), radius=4, fill=col + (215,))

    # the K
    fk = ImageFont.truetype(FONT, 250)
    box = d.textbbox((0, 0), "K", font=fk)
    kw, kh = box[2] - box[0], box[3] - box[1]
    kx, ky = cx - kw / 2 - box[0], cy - 95 - kh / 2 - box[1]
    d.text((kx + 6, ky + 8), "K", font=fk, fill=(70, 45, 5, 160))
    d.text((kx, ky), "K", font=fk, fill=(32, 24, 8))

    # rising arrow over the candles
    pts = [(cx - 190, cy + 185), (cx - 60, cy + 140), (cx + 20, cy + 160), (cx + 180, cy + 75)]
    d.line(pts, fill=(255, 255, 255, 235), width=12, joint="curve")
    ax, ay = pts[-1]
    d.polygon([(ax + 38, ay - 26), (ax - 18, ay - 18), (ax + 14, ay + 30)], fill=(255, 255, 255, 235))

    # the name
    ft = ImageFont.truetype(FONT, 190)
    for txt, col, off in (("KancyAI", (0, 0, 0, 150), 6), ("KancyAI", None, 0)):
        tb = d.textbbox((0, 0), txt, font=ft)
        tx = (S - (tb[2] - tb[0])) / 2 - tb[0]
        ty = 700 - tb[1]
        if col:
            d.text((tx + off, ty + off), txt, font=ft, fill=col)
        else:
            # gold gradient text
            text_mask = Image.new("L", (S, S), 0)
            ImageDraw.Draw(text_mask).text((tx, ty), txt, font=ft, fill=255)
            grad = Image.new("RGB", (S, S), GOLD)
            grad.paste(vgrad((S, tb[3] - tb[1]), GOLD_LIGHT, GOLD), (0, int(ty + tb[1])))
            img.paste(grad, (0, 0), text_mask)
    # a thin gold underline
    d.rounded_rectangle((362, 930, 662, 942), radius=6, fill=GOLD + (230,))
    return img


def rounded(img: Image.Image, radius: int) -> Image.Image:
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, img.size[0] - 1, img.size[1] - 1), radius=radius, fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), m)
    return out


def main():
    out = APP / "assets" / "logo"
    out.mkdir(parents=True, exist_ok=True)
    big = logo()
    big.convert("RGB").save(out / "kancyai_logo.png", optimize=True)
    circ = Image.new("L", big.size, 0)
    ImageDraw.Draw(circ).ellipse((0, 0, S - 1, S - 1), fill=255)
    round_img = Image.new("RGBA", big.size, (0, 0, 0, 0))
    round_img.paste(big, (0, 0), circ)
    round_img.save(out / "kancyai_logo_round.png", optimize=True)
    icon = rounded(big, 180)
    res = APP / "android" / "app" / "src" / "main" / "res"
    for folder, px in {"mipmap-mdpi": 48, "mipmap-hdpi": 72, "mipmap-xhdpi": 96, "mipmap-xxhdpi": 144, "mipmap-xxxhdpi": 192}.items():
        icon.resize((px, px), Image.LANCZOS).save(res / folder / "ic_launcher.png", optimize=True)
    print("written", out, res)


if __name__ == "__main__":
    main()
