"""Code-drawn T-shirts with known colours and patterns. None is a real product."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

GW, GH, S = 420, 400, 2
CX, HALF, TOP, HEM = 210, 120, 45, 357
BACK = (238, 238, 236)


@dataclass(frozen=True)
class Garment:
    id: str
    name: str
    color: tuple[int, int, int]
    pattern: str = "plain"              # plain | stripes | pinstripe | check | dots | sun | wave | leaf | word
    accent: tuple[int, int, int] = (245, 240, 228)
    accent2: tuple[int, int, int] = (226, 120, 74)
    size: float = 1.0
    loose: bool = False


GARMENTS = [
    Garment("tomato-plain", "Tomato plain tee", (196, 62, 48)),
    Garment("forest-plain", "Forest plain tee", (48, 96, 74)),
    Garment("breton", "Breton stripe", (240, 234, 220), "stripes", (38, 54, 96)),
    Garment("sun-print", "Sunrise print", (36, 48, 78), "sun", (244, 196, 92), (226, 104, 70)),
    Garment("leaf-print", "Leaf print", (232, 224, 204), "leaf", (52, 112, 78), (160, 176, 84)),
    Garment("picnic", "Picnic check", (236, 228, 214), "check", (186, 58, 62)),
    Garment("polka", "Polka dot", (112, 52, 92), "dots", (246, 226, 214)),
    Garment("wave-print", "Wave print", (244, 242, 236), "wave", (34, 98, 142), (112, 180, 196)),
    Garment("slogan", "MIRROR slogan", (222, 178, 60), "word", (34, 30, 34)),
    Garment("pinstripe", "Fine pinstripe", (70, 88, 122), "pinstripe", (206, 214, 226)),
    Garment("lilac-loose", "Lilac loose tee", (164, 144, 196), loose=True),
    Garment("sky-stripe-loose", "Sky stripe, loose", (126, 170, 206), "stripes", (248, 246, 240), loose=True),
]
BY_ID = {g.id: g for g in GARMENTS}


def fabric(g: Garment) -> np.ndarray:
    """The garment's cloth without an outline, RGB uint8, product-sized."""
    h, w = GH * S, GW * S
    img = np.ones((h, w, 3), np.uint8) * np.array(g.color, np.uint8)
    k, cx = g.size, CX * S
    pt = lambda x, y: (int(round(cx + x * k * S)), int(round((158 + y * k) * S)))
    if g.pattern in ("stripes", "pinstripe"):
        period, thick = (30 * k, 12 * k) if g.pattern == "stripes" else (9 * k, 2.4)
        for i in range(-2, int(max(GW, GH) / period) + 2):
            a = int(round(i * period * S)); b = int(round((i * period + thick) * S))
            if g.pattern == "stripes":
                img[max(a, 0):max(b, 0)] = g.accent
            else:
                img[:, max(a, 0):max(b, 0)] = g.accent
    elif g.pattern == "check":
        p, f = 36 * k * S, img.astype(np.float32)
        yy, xx = np.mgrid[0:h, 0:w]
        t = (((xx - cx) % p < p / 2).astype(np.float32) + (yy % p < p / 2)) / 2
        img = (f * (1 - t[..., None]) + np.array(g.accent, np.float32) * t[..., None]).astype(np.uint8)
    elif g.pattern == "dots":
        p = 34 * k
        for j in range(-1, int(GH / p) + 2):
            for i in range(-int(GW / p), int(GW / p) + 1):
                cv2.circle(img, (int(cx + (i + (j % 2) / 2) * p * S), int(j * p * S)), int(7.5 * k * S), g.accent, -1, cv2.LINE_AA)
    elif g.pattern == "sun":
        cv2.circle(img, pt(0, 0), int(38 * k * S), g.accent, -1, cv2.LINE_AA)
        for i in range(12):
            a = np.deg2rad(i * 30)
            cv2.line(img, pt(46 * np.cos(a), 46 * np.sin(a)), pt(62 * np.cos(a), 62 * np.sin(a)), g.accent, int(6 * k * S), cv2.LINE_AA)
        for j, y in enumerate((8, 20, 32)):
            cv2.line(img, pt(-60, y + 12), pt(60 - 14 * j, y + 12), g.accent2, int(7 * k * S), cv2.LINE_AA)
    elif g.pattern == "wave":
        for j in range(4):
            xs = np.linspace(-66, 66, 80)
            pts = np.array([pt(x, -30 + j * 24 + 11 * np.sin(x / 12 + j)) for x in xs], np.int32)
            cv2.polylines(img, [pts], False, g.accent if j % 2 == 0 else g.accent2, int(9 * k * S), cv2.LINE_AA)
    elif g.pattern == "leaf":
        cv2.line(img, pt(0, 62), pt(0, -56), g.accent, int(5 * k * S), cv2.LINE_AA)
        for j, y in enumerate((-34, -8, 18, 42)):
            for sd in (-1, 1):
                cv2.ellipse(img, pt(sd * 26, y - 8), (int(25 * k * S), int(10 * k * S)), -sd * 28, 0, 360, g.accent if (j + (sd > 0)) % 2 else g.accent2, -1, cv2.LINE_AA)
    elif g.pattern == "word":
        for txt, y, sc in (("HONEST", -6, 1.15), ("MIRROR", 34, 1.15)):
            (tw, _), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_DUPLEX, sc * k * S, int(4 * S))
            cv2.putText(img, txt, (cx - tw // 2, pt(0, y)[1]), cv2.FONT_HERSHEY_DUPLEX, sc * k * S, g.accent, int(4 * S), cv2.LINE_AA)
        cv2.rectangle(img, pt(-66, 50), pt(66, 56), g.accent, -1)
    return cv2.resize(img, (GW, GH), interpolation=cv2.INTER_AREA)


def outline(g: Garment) -> np.ndarray:
    hw = HALF + (8 if g.loose else 0)
    r = [(34, TOP - 7), (74, TOP + 2), (hw - 8, TOP + 14), (hw + 58, TOP + 92), (hw + 22, TOP + 116), (hw - 3, TOP + 84), (hw, 200), (hw + 2, HEM), (0, HEM + 5)]
    pts = [(CX + x, y) for x, y in r] + [(CX - x, y) for x, y in r[-2::-1]]
    m = np.zeros((GH * S, GW * S), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts) * S).astype(np.int32)], 255, cv2.LINE_AA)
    cv2.ellipse(m, (CX * S, (TOP - 9) * S), (34 * S, 24 * S), 0, 0, 180, 0, -1, cv2.LINE_AA)
    return cv2.GaussianBlur(cv2.resize(m, (GW, GH), interpolation=cv2.INTER_AREA), (0, 0), .6)


def product_photo(g: Garment) -> np.ndarray:
    """Flat-lay product photo, RGB uint8."""
    m = outline(g).astype(np.float32) / 255
    d = cv2.distanceTransform((m > .5).astype(np.uint8), cv2.DIST_L2, 5)
    shade = .84 + .16 * np.sin(np.clip(d / 14, 0, 1) * np.pi / 2)
    img = np.ones((GH, GW, 3), np.float32) * np.array(BACK, np.float32)
    sh = cv2.GaussianBlur(np.roll(m, (5, 3), (0, 1)), (0, 0), 7)
    img *= (1 - .2 * sh)[..., None]
    img = img * (1 - m[..., None]) + fabric(g).astype(np.float32) * shade[..., None] * m[..., None]
    cv2.ellipse(img, (CX, TOP - 9), (37, 27), 0, 8, 172, tuple(float(v) * .72 for v in g.color), 1, cv2.LINE_AA)
    return np.clip(img, 0, 255).astype(np.uint8)
