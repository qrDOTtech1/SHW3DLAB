"""Dessine le logo du simulateur de turbine (helice a 3 pales sur fond orange SHWork) -> simulateur_turbine.ico (+ .png)."""
import math
from pathlib import Path
from PIL import Image, ImageDraw

ici = Path(__file__).resolve().parent
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# fond : carre arrondi degrade orange SHWork
fond = Image.new("RGBA", (S, S))
fp = fond.load()
for y in range(S):
    for x in range(S):
        t = (x + y) / (2 * S)
        fp[x, y] = (255, int(100 + 70 * t), int(16 + 50 * t), 255)
masque = Image.new("L", (S, S), 0)
ImageDraw.Draw(masque).rounded_rectangle((24, 24, S - 24, S - 24), radius=210, fill=255)
img.paste(fond, (0, 0), masque)
# carene (anneau)
cx = cy = S / 2
d.ellipse((cx - 400, cy - 400, cx + 400, cy + 400), outline=(13, 15, 19, 255), width=34)
# 3 pales vrillees
def pale(angle):
    pts_g, pts_d = [], []
    for k in range(24):
        t = k / 23
        r = 70 + 300 * t
        w = 20 + 70 * math.sin(math.pi * (0.08 + 0.84 * t)) ** 0.8
        sweep = 0.75 * t
        for sgn, liste in ((1, pts_g), (-1, pts_d)):
            a = angle + sweep + sgn * w / r
            liste.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts_g + pts_d[::-1]
for k in range(3):
    d.polygon(pale(math.radians(-90 + 120 * k)), fill=(13, 15, 19, 255))
d.ellipse((cx - 62, cy - 62, cx + 62, cy + 62), fill=(255, 255, 255, 255))
d.ellipse((cx - 24, cy - 24, cx + 24, cy + 24), fill=(13, 15, 19, 255))
img.save(ici / "simulateur_turbine.png")
img.save(ici / "simulateur_turbine.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
print("icone ecrite :", ici / "simulateur_turbine.ico")
