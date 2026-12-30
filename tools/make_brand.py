# -*- coding: utf-8 -*-
"""Иконка и логотип Istratius: космос, орбита, монограмма «I»."""
import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S = 1024


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(len(c1)))


def find_font(names, size):
    for n in names:
        p = os.path.join(r"C:\Windows\Fonts", n)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def make_canvas():
    # глубокий космический градиент
    grad = Image.new("RGB", (S, S))
    gd = ImageDraw.Draw(grad)
    top, mid, bot = (8, 11, 34), (13, 20, 58), (4, 6, 20)
    for y in range(S):
        t = y / S
        c = lerp(top, mid, t / 0.55) if t < 0.55 else lerp(mid, bot, (t - 0.55) / 0.45)
        gd.line([(0, y), (S, y)], fill=c)

    # туманности (размытые цветные пятна)
    neb = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    nd = ImageDraw.Draw(neb)
    nd.ellipse([90, 80, 640, 560], fill=(70, 52, 165, 95))       # фиолетовая
    nd.ellipse([430, 330, 980, 860], fill=(22, 108, 150, 85))    # бирюзовая
    nd.ellipse([200, 560, 720, 1000], fill=(140, 96, 60, 40))    # тёплая
    neb = neb.filter(ImageFilter.GaussianBlur(120))
    base = grad.convert("RGBA")
    base.alpha_composite(neb)

    # звёзды
    rng = random.Random(7)
    stars = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(220):
        x, y = rng.randint(0, S - 1), rng.randint(0, S - 1)
        r = rng.choice([1, 1, 1, 2, 2, 3])
        a = rng.randint(90, 230)
        col = rng.choice([(255, 255, 255), (190, 225, 255), (255, 238, 205)])
        sd.ellipse([x - r, y - r, x + r, y + r], fill=col + (a,))
    for _ in range(7):  # яркие звёздочки с крестиком
        x, y = rng.randint(80, S - 80), rng.randint(80, S - 80)
        l = rng.randint(10, 20)
        sd.line([(x - l, y), (x + l, y)], fill=(230, 242, 255, 220), width=3)
        sd.line([(x, y - l), (x, y + l)], fill=(230, 242, 255, 220), width=3)
        sd.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 255, 255, 240))
    base.alpha_composite(stars)
    return base


def draw_orbit_layer(angle=-24):
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # внешняя золотая орбита
    d.ellipse([118, 392, 906, 632], outline=(232, 194, 122, 235), width=16)
    # внутренняя тонкая бирюзовая
    d.ellipse([190, 430, 834, 594], outline=(111, 214, 255, 150), width=5)
    # точка-спутник на орбите
    d.ellipse([846, 430, 882, 466], fill=(255, 245, 220, 255))
    layer = layer.filter(ImageFilter.GaussianBlur(0.6))
    # поворот
    rot = layer.rotate(angle, resample=Image.BICUBIC, center=(S / 2, S / 2))
    return rot


def make_icon():
    base = make_canvas()

    # монограмма I (Palatino / Georgia), с лёгким золотым градиентом и свечением
    font = find_font(["palab.ttf", "georgiab.ttf", "arialbd.ttf"], 560)
    mono_mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mono_mask)
    bbox = md.textbbox((0, 0), "I", font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (S - tw) / 2 - bbox[0]
    ty = (S - th) / 2 - bbox[1] - 10
    md.text((tx, ty), "I", font=font, fill=255)

    # золотой градиент для буквы
    gold = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gold)
    for y in range(S):
        t = y / S
        c = lerp((252, 240, 214), (214, 168, 92), t)
        gd.line([(0, y), (S, y)], fill=c + (255,))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glow.paste((240, 205, 140, 150), mask=mono_mask)
    glow = glow.filter(ImageFilter.GaussianBlur(26))
    base.alpha_composite(glow)
    letter = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    letter.paste(gold, mask=mono_mask)
    base.alpha_composite(letter)

    # орбита поверх буквы
    orbit = draw_orbit_layer()
    oglow = orbit.filter(ImageFilter.GaussianBlur(10))
    base.alpha_composite(oglow)
    base.alpha_composite(orbit)

    # лёгкие звуковые дуги по бокам (мелкие, бирюзовые)
    arcs = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ad = ImageDraw.Draw(arcs)
    for side in (-1, 1):
        cx = S / 2 + side * 300
        for k, r in enumerate((48, 84, 120)):
            box = [cx - r, S / 2 - r - 12, cx + r, S / 2 + r - 12]
            if side > 0:
                ad.arc(box, start=-50, end=50, fill=(111, 214, 255, 150 - k * 35), width=9)
            else:
                ad.arc(box, start=130, end=230, fill=(111, 214, 255, 150 - k * 35), width=9)
    arcs = arcs.filter(ImageFilter.GaussianBlur(1.5))
    base.alpha_composite(arcs)

    # скругённая маска
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([28, 28, S - 28, S - 28], radius=225, fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask)

    ico = os.path.join(ROOT, "icon.ico")
    out.resize((S, S), Image.LANCZOS).save(ico, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
    # PNG-логотип для шапки приложения
    out.resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, "logo.png"))
    # превью для проверки
    os.makedirs(os.path.join(ROOT, "tests"), exist_ok=True)
    prev = Image.new("RGB", (S + 60, 320), (12, 14, 28))
    prev.paste(out.resize((256, 256), Image.LANCZOS), (20, 32), out.resize((256, 256), Image.LANCZOS))
    prev.paste(out.resize((64, 64), Image.LANCZOS), (320, 80), out.resize((64, 64), Image.LANCZOS))
    prev.paste(out.resize((32, 32), Image.LANCZOS), (320, 170), out.resize((32, 32), Image.LANCZOS))
    prev.paste(out.resize((16, 16), Image.LANCZOS), (380, 178), out.resize((16, 16), Image.LANCZOS))
    prev.save(os.path.join(ROOT, "tests", "brand_preview.png"))
    print("saved", ico, os.path.join(ROOT, "logo.png"))


if __name__ == "__main__":
    make_icon()
