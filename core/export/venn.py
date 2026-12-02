"""Eyler-Venn diagrammasi rasmi (PIL)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = ["/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                   "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"]


def _font(size):
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    try:
        import glob
        g = glob.glob("/usr/share/fonts/**/*Serif*Bold*.ttf", recursive=True)
        if g:
            return ImageFont.truetype(g[0], size)
    except Exception:
        pass
    return ImageFont.load_default()


def _wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:2]


def draw_venn(left: str, right: str, path: Path) -> Path:
    W, H = 900, 520
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_title, f_num = _font(30), _font(44)
    r = 190
    cl, cr, cy = (330, 320), (570, 320), 320
    for (cx, _), col in ((cl, (31, 99, 214)), (cr, (226, 87, 28))):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=6)
    for txt, cx in ((left, 230), (right, 670)):
        lines = _wrap(d, txt, f_title, 380)
        for i, ln in enumerate(lines):
            w = d.textlength(ln, font=f_title)
            d.text((cx - w / 2, 20 + i * 36), ln, fill=(15, 42, 92), font=f_title)
    for num, x in (("1", 240), ("3", 450), ("2", 660)):
        w = d.textlength(num, font=f_num)
        d.text((x - w / 2, cy - 26), num, fill=(15, 42, 92), font=f_num)
    img.save(path)
    return path
