"""Genere icon.ico multi-tailles pour SHW Agent Ary (marque SHW + ARY)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "icon.ico"
PNG = Path(__file__).resolve().parent / "icon_512.png"

SIZES = [16, 24, 32, 48, 64, 128, 256]


def find_font(bold=True, size=160):
    candidates = [
        r"C:/Windows/Fonts/segoevb.ttf" if bold else r"C:/Windows/Fonts/segoeui.ttf",
        r"C:/Windows/Fonts/seguisb.ttf",
        r"C:/Windows/Fonts/arialbd.ttf" if bold else r"C:/Windows/Fonts/arial.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def draw(size: int) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    pad = max(1, size // 32)
    # fond arrondi
    r = size // 6
    dr.rounded_rectangle([pad, pad, size - pad, size - pad], radius=r, fill=(20, 23, 28, 255))
    # liseret orange
    dr.rounded_rectangle([pad, pad, size - pad, size - pad], radius=r, outline=(255, 110, 45, 255), width=max(1, size // 128 + 1))
    # texte SHW
    sz1 = int(size * 0.34)
    sz2 = int(size * 0.17)
    f1 = find_font(True, sz1)
    f2 = find_font(True, sz2)
    tw1, th1 = dr.textbbox((0, 0), "SHW", font=f1)[2:]
    dr.text(((size - tw1) / 2, size * 0.26), "SHW", fill=(244, 245, 247, 255), font=f1)
    # texte ARY
    tw2, th2 = dr.textbbox((0, 0), "ARY", font=f2)[2:]
    dr.text(((size - tw2) / 2, size * 0.63), "ARY", fill=(255, 138, 42, 255), font=f2)
    # trait
    y = int(size * 0.87)
    dr.rectangle([int(size * 0.25), y, int(size * 0.75), y + max(1, size // 64)], fill=(255, 138, 42, 230))
    return im


imgs = [draw(s) for s in SIZES]
# ICO Pillow accepte list via save sizes
big = draw(512)
big.save(PNG, format="PNG")
imgs[-1].save(OUT, format="ICO", sizes=[(s, s) for s in SIZES])
print(f"OK: {OUT}  ({OUT.stat().st_size} bytes)")
print(f"OK: {PNG}")
