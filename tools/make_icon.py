# -*- coding: utf-8 -*-
"""Иконка «Аудиокниги»: наушники + кнопка Play на градиенте."""
import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "icon.ico")
S = 1024


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def make():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGB", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bot = (99, 102, 241), (30, 58, 138)
    for y in range(S):
        gd.line([(0, y), (S, y)], fill=lerp(top, bot, y / S))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([32, 32, S - 32, S - 32], radius=230, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)

    # дуга наушников
    d.arc([232, 200, 792, 800], start=180, end=360, fill=(255, 255, 255, 255), width=52)
    # чашки
    d.rounded_rectangle([170, 470, 300, 760], radius=58, fill=(255, 255, 255, 255))
    d.rounded_rectangle([724, 470, 854, 760], radius=58, fill=(255, 255, 255, 255))
    # оранжевый кружок Play
    cx, cy, r = 512, 610, 148
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(245, 158, 11, 255))
    d.polygon([(cx - 46, cy - 74), (cx - 46, cy + 74), (cx + 82, cy)], fill=(255, 255, 255, 255))

    sizes = [256, 128, 64, 48, 32, 24, 16]
    img.resize((S, S), Image.LANCZOS).save(OUT, format="ICO", sizes=[(s, s) for s in sizes])
    print("saved", OUT, os.path.getsize(OUT))


if __name__ == "__main__":
    make()
