"""Ritar appikonerna från loggans geometri (viewBox 120: polylinje M + himmelsblå punkt)."""
from PIL import Image, ImageDraw
NAVY, VIT, BLA = (15, 27, 45), (255, 255, 255), (59, 169, 245)
def rita(size, rund=True, skala=1.0):
    S = 4 * size; f = S / 120
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    if rund: d.rounded_rectangle([0, 0, S - 1, S - 1], radius=28 * f, fill=NAVY)
    else: d.rectangle([0, 0, S, S], fill=NAVY)
    c = 60
    P = [(31, 88), (31, 50), (56, 74), (88, 34), (88, 88)]
    P = [((x - c) * skala + c, (y - c) * skala + c) for x, y in P]
    w = 11 * skala * f
    pts = [(x * f, y * f) for x, y in P]
    d.line(pts, fill=VIT, width=int(round(w)), joint="curve")
    r = 10.5 * skala * f; cx, cy = pts[3]
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BLA)
    return im.resize((size, size), Image.LANCZOS)
import os; os.makedirs("docs/ikoner", exist_ok=True)
rita(180, rund=False, skala=0.92).convert("RGB").save("docs/ikoner/apple-touch-icon.png")
rita(192).save("docs/ikoner/ikon-192.png"); rita(512).save("docs/ikoner/ikon-512.png")
rita(512, rund=False, skala=0.78).convert("RGB").save("docs/ikoner/ikon-maskable-512.png")
rita(96).save("docs/ikoner/ikon-96.png")
print("ok")
