# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow==12.3.0"]
# ///
"""Bake stage alpha masks once; pass a folder containing the named Kenney PNGs."""

import sys
from math import exp, hypot, pi, sin
from pathlib import Path
from random import Random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SIZE = 512
ROOT = Path(__file__).resolve().parents[1]
MASKS = ROOT / "Sources/ReachyConsole/Resources/Halo"
ART = ROOT / "Art/Halo"


def blank(size=SIZE):
    return Image.new("L", (size, size))


def save(name, alpha):
    image = Image.new("RGBA", alpha.size, (255, 255, 255, 0))
    image.putalpha(alpha)
    image.save(MASKS / f"{name}.png", optimize=True)


def softened(alpha, radius, gain=1):
    return alpha.filter(ImageFilter.GaussianBlur(radius)).point(lambda a: min(255, round(a * gain)) if a > 2 else 0)


def sprite(source, name, size, blur, gain, offset=(0, 0)):
    alpha = Image.open(source).convert("RGBA").getchannel("A")
    alpha = alpha.crop(alpha.getbbox()).resize(size, Image.Resampling.LANCZOS)
    layer = blank()
    layer.paste(alpha, tuple((SIZE - n) // 2 + d for n, d in zip(size, offset)))
    save(name, softened(layer, blur, gain))


def classic():
    alpha = blank(256)
    for y in range(256):
        for x in range(256):
            r = hypot(x - 127.5, y - 127.5) / 126.5
            value = 1 - 0.44 * r / 0.69 if r <= 0.69 else 0.56 * (1 - r) / 0.31
            alpha.putpixel((x, y), round(max(0, value) * 255))
    save("classic", alpha)


def vector(name, shapes):
    """Export editable vector geometry and bake soft halos around its bright edges."""
    alpha = blank()
    draw = ImageDraw.Draw(alpha)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">']
    for points, width, strength in shapes:
        coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        opacity = f"{strength / 255:.3f}"
        if width:
            draw.line(points, fill=strength, width=width, joint="curve")
            svg.append(f'<polyline points="{coords}" fill="none" stroke="white" stroke-width="{width}" stroke-opacity="{opacity}"/>')
        else:
            draw.polygon(points, fill=strength)
            svg.append(f'<polygon points="{coords}" fill="white" fill-opacity="{opacity}"/>')
    (ART / f"{name}.svg").write_text("\n".join([*svg, "</svg>", ""]), encoding="utf-8")
    save(name, ImageChops.add(softened(alpha, 2), softened(alpha, 15, 0.85)))


def vector_art():
    panels = [([(61, 290), (207, 157), (262, 151), (109, 319)], 0, 122),
              ([(172, 358), (337, 167), (401, 151), (229, 358)], 0, 92),
              ([(264, 353), (398, 197), (443, 188), (316, 358)], 0, 63),
              ([(67, 308), (216, 153), (262, 151)], 3, 168),
              ([(171, 367), (337, 167), (404, 151)], 3, 147),
              ([(275, 340), (398, 200), (446, 188)], 2, 103)]
    vector("vector-shards", panels)
    arcs = []
    for i in range(6):
        points = []
        for j in range(81):
            t = j / 80
            points.append((69 + 367 * t, 295 + i * 15 - (128 + i * 6) * sin(pi * t) + 31 * sin(2 * pi * t + i * 0.15)))
        arcs.append((points, 3 + i % 3, 70 + i * 16))
    vector("vector-arcs", arcs)


def aurora():
    bands = []
    for i in range(4):
        upper, lower = [], []
        for j in range(94):
            t = j / 93
            y = 277 - 100 * t + (36 + i * 6) * sin(2.15 * pi * t + i * 0.30) + 24 * i
            x = 43 + t * (398 + i * 5)
            upper.append((x, y))
            lower.append((x, y + (22 + 2 * i) * sin(pi * t)))
        bands.append((upper + lower[::-1], 0, 120 - i * 13))
    vector("aurora", bands)


def contours():
    runs = []
    for i in range(11):
        points = []
        for j in range(101):
            t = j / 100
            x = 55 + 396 * t
            hill = sin(pi * t) * (42 * sin(2.1 * pi * t + i * 0.17) + 22 * sin(4.2 * pi * t - i * 0.24))
            points.append((x, 130 + 24 * i + hill + 18 * (t - 0.5)))
        runs.append((points, 3 if i % 4 == 0 else 2, 74 + 63 * sin(pi * (i + 1) / 12)))
    vector("contours", [(pts, width, round(alpha)) for pts, width, alpha in runs])


def caustics():
    rng = Random(3491)
    centers = [(x + rng.uniform(-17, 17), y + rng.uniform(-12, 12))
               for x in range(18, 256, 39) for y in range(16, 256, 31)]
    mask = blank(256)
    for y in range(20, 236):
        for x in range(20, 236):
            u, v = x + 9 * sin(y / 18) + 4 * sin((x + y) / 11), y + 7 * sin(x / 17)
            a, b = sorted(hypot(u - cx, v - cy) for cx, cy in centers)[:2]
            fade = max(0, 1 - ((x - 131) / 115) ** 2 - ((y - 123) / 97) ** 2) ** 0.7
            strength = fade * (0.65 + 0.35 * sin((x - 2 * y) / 25) ** 2)
            mask.putpixel((x, y), round(198 * strength * exp(-((b - a) / 1.9) ** 2)))
    save("caustics", softened(mask.resize((SIZE, SIZE), Image.Resampling.BICUBIC), 2.2, 1.2))


def dust(source):
    rng = Random(7219)
    mask = blank()
    draw = ImageDraw.Draw(mask)
    for _ in range(160):
        x, y = rng.uniform(47, 465), rng.uniform(62, 450)
        edge = ((x - 256) / 208) ** 2 + ((y - 256) / 176) ** 2
        if edge >= 1 or rng.random() > 1 - 0.75 * edge:
            continue
        r = rng.choices((0.8, 1.4, 2.6, 4.9), (5, 8, 6, 2))[0]
        draw.ellipse((x - r, y - r, x + r, y + r), fill=rng.randint(48, 235))
    source_mask = Image.open(source).convert("RGBA").getchannel("A").resize((360, 360), Image.Resampling.LANCZOS)
    flecks = blank()
    flecks.paste(source_mask, (62, 72))
    save("dust", ImageChops.add(softened(mask, 1.0), softened(flecks, 2.5, 0.36)))


def leak(source):
    flare = Image.open(source).convert("RGBA").getchannel("A")
    flare = flare.crop(flare.getbbox()).resize((340, 142), Image.Resampling.LANCZOS).rotate(22, expand=True)
    mask = blank()
    mask.paste(flare, (39, 91))
    fill = blank()
    for y in range(22, 490):
        for x in range(22, 490):
            u = (x - 166) / 129
            v = (y - 324 + 0.65 * (x - 166)) / 68
            edge = max(0, 1 - ((x - 237) / 226) ** 2 - ((y - 253) / 218) ** 2)
            fill.putpixel((x, y), round(192 * edge * exp(-0.5 * (u * u + v * v))))
    save("leak", ImageChops.add(softened(mask, 21, 0.82), fill))


def main(source):
    ART.mkdir(parents=True, exist_ok=True)
    classic()
    for original, name, size, blur, gain in [
        ("smoke_04", "fog-lobes", (407, 394), 20, 1.32),
        ("smoke_05", "fog-plume", (418, 356), 17, 1.46),
        ("twirl_01", "game-vortex", (407, 390), 6, 1.10),
        ("slash_02", "game-cut", (395, 333), 7, 1.15),
        ("magic_03", "game-magic", (398, 386), 6, 1.07),
    ]:
        sprite(source / f"{original}.png", name, size, blur, gain)
    vector_art()
    aurora()
    caustics()
    dust(source / "spark_03.png")
    leak(source / "flare_01.png")
    contours()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
