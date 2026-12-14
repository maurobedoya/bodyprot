"""Make every logo and icon the app uses from the two source logos.

    python scripts/make_icons.py          (needs PyMuPDF and Pillow)

Sources (Mauro's originals, never modified), in frontend/public/:
    bodyprot_logo_dark_theme.png    white mark on black
    bodyprot_logo_light_theme.png   black mark on white

Writes, in frontend/public/:
    logo-dark.png, logo-light.png      the mark alone on a transparent background (top bar, About)
    favicon-dark.png, favicon-light.png  32 px browser-tab icons (picked by the system light/dark setting)
    icon-180.png, icon-192.png, icon-512.png   web-app icons (the dark logo, square, opaque)
    app-icon.png                       1024 px desktop / installer icon: the white mark with a thin dark
                                       outline on a transparent background, filling the square, so it
                                       reads on light and dark desktops (packaging/build.py turns it into
                                       .ico / .icns / .png)

Edit or replace the two source PNGs, then re-run this.
"""
from __future__ import annotations

from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # older PyMuPDF
    import fitz

PUBLIC = Path(__file__).resolve().parents[1] / "frontend" / "public"
DARK = PUBLIC / "bodyprot_logo_dark_theme.png"
LIGHT = PUBLIC / "bodyprot_logo_light_theme.png"


def _rgb(path: Path) -> fitz.Pixmap:
    pix = fitz.Pixmap(str(path))
    if pix.alpha:
        pix = fitz.Pixmap(pix, 0)  # drop alpha
    if pix.n != 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    return pix


def transparent_mark(path: Path, mark_is_white: bool, pad: float = 0.06) -> fitz.Pixmap:
    """The mark in pure white or black, with alpha from its brightness; trimmed to a padded square."""
    src = _rgb(path)
    w, h, s = src.width, src.height, src.samples
    alpha = bytearray(w * h)
    for i in range(w * h):
        r, g, b = s[3 * i], s[3 * i + 1], s[3 * i + 2]
        lum = (r * 299 + g * 587 + b * 114) // 1000
        alpha[i] = lum if mark_is_white else 255 - lum
    # bounding box of the mark
    xs = [i % w for i in range(w * h) if alpha[i] > 24]
    ys = [i // w for i in range(w * h) if alpha[i] > 24]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    side = int(max(x1 - x0, y1 - y0) * (1 + 2 * pad)) + 1
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    ox, oy = cx - side // 2, cy - side // 2
    c = 1 if mark_is_white else 0
    out = bytearray(side * side * 4)
    for y in range(side):
        sy = oy + y
        for x in range(side):
            sx = ox + x
            a = alpha[sy * w + sx] if 0 <= sx < w and 0 <= sy < h else 0
            j = (y * side + x) * 4
            v = a if c else 0  # PyMuPDF pixmaps hold premultiplied colour
            out[j : j + 4] = bytes((v, v, v, a))
    return fitz.Pixmap(fitz.csRGB, side, side, bytes(out), True)


def scaled(pix: fitz.Pixmap, size: int) -> fitz.Pixmap:
    return fitz.Pixmap(pix, size, size, None)


def save(pix: fitz.Pixmap, name: str) -> None:
    pix.save(str(PUBLIC / name))
    print("wrote", name, f"{pix.width}x{pix.height}")


white = transparent_mark(DARK, mark_is_white=True)
black = transparent_mark(LIGHT, mark_is_white=False)
save(scaled(white, 256), "logo-dark.png")
save(scaled(black, 256), "logo-light.png")
save(scaled(white, 32), "favicon-dark.png")
save(scaled(black, 32), "favicon-light.png")
tile = _rgb(DARK)
for size in (180, 192, 512):
    save(scaled(tile, size), f"icon-{size}.png")


def desktop_icon(path: Path, size: int = 1024, pad: float = 0.02, outline: float = 0.022) -> None:
    """White mark + dark outline, alpha from the dark-theme logo's brightness, mark filling the square."""
    from PIL import Image, ImageFilter

    # clip the source's dark-grey noise so the background ends up fully transparent
    lum = Image.open(path).convert("L").point(lambda v: 0 if v < 48 else min(255, (v - 48) * 255 // 160))
    box = lum.point(lambda v: 255 if v > 24 else 0).getbbox()
    mark = lum.crop(box)
    w, h = mark.size
    inner = round(size * (1 - 2 * pad - 2 * outline))
    k = inner / max(w, h)
    mark = mark.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    alpha = Image.new("L", (size, size), 0)
    alpha.paste(mark, ((size - mark.width) // 2, (size - mark.height) // 2))
    r = max(1, round(size * outline))
    ring = alpha.filter(ImageFilter.MaxFilter(2 * r + 1)).filter(ImageFilter.GaussianBlur(1))
    out = Image.new("RGBA", (size, size), (18, 18, 22, 0))
    out.putalpha(ring)
    white = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    white.putalpha(alpha)
    out = Image.alpha_composite(out, white)
    out.save(PUBLIC / "app-icon.png")
    print("wrote app-icon.png", f"{size}x{size}")


desktop_icon(DARK)
