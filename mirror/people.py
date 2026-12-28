"""Code-drawn adult figures used as sample photos. Nobody here is a real person."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache

import cv2
import numpy as np

W, H, SS = 480, 720, 2  # output size and supersampling factor


@dataclass(frozen=True)
class Person:
    id: str
    label: str
    skin: tuple[int, int, int]          # RGB
    hair: tuple[int, int, int]
    hair_style: str = "short"           # short | long | bun
    top: tuple[int, int, int] = (176, 178, 182)
    trousers: tuple[int, int, int] = (58, 66, 88)
    wall: tuple[int, int, int] = (214, 208, 198)
    shoulder: float = 78                # half width, px
    hip: float = 54
    torso: float = 190
    head: float = 41                    # half width, px
    arm: float = 14                     # arm angle from vertical, degrees
    loose: bool = False                 # wears a loose top in the original photo
    seed: int = 1


PEOPLE = [
    Person("ana", "Sample A", (224, 178, 148), (74, 48, 34), "long", seed=1),
    Person("ben", "Sample B", (142, 94, 66), (28, 22, 20), "short", shoulder=86, hip=56, torso=196,
           wall=(196, 206, 210), trousers=(70, 64, 58), seed=2),
    Person("chi", "Sample C", (196, 146, 108), (32, 26, 26), "bun", shoulder=73, hip=55, torso=182,
           wall=(222, 214, 200), top=(120, 134, 150), seed=3),
    Person("dev", "Sample D", (104, 68, 48), (20, 17, 17), "short", shoulder=82, hip=60, torso=192, head=42,
           wall=(208, 202, 212), top=(198, 192, 180), seed=4),
    Person("eva", "Sample E", (236, 198, 174), (150, 96, 52), "bun", shoulder=80, hip=62, torso=186, head=42,
           wall=(192, 202, 190), trousers=(44, 46, 54), seed=5),
    Person("fin", "Sample F (loose top)", (176, 126, 92), (52, 36, 28), "short", shoulder=80, hip=58, torso=194,
           wall=(210, 210, 206), top=(132, 146, 128), loose=True, seed=6),
]
BY_ID = {p.id: p for p in PEOPLE}


class _Canvas:
    def __init__(self, img: np.ndarray):
        self.img = img

    def mask(self) -> np.ndarray:
        return np.zeros(self.img.shape[:2], np.uint8)

    @staticmethod
    def _box(mask, pad):
        x, y, w, h = cv2.boundingRect(mask)
        pad = int(pad) + 2
        return np.s_[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]

    def paint(self, mask: np.ndarray, rgb, round_px: float = 0, floor: float = 0.72, soft: float = 0.7) -> None:
        """Fill `mask` with a colour; edges darken over `round_px` so limbs look round."""
        b = self._box(mask, 8 * SS)
        mask = mask[b]
        a = cv2.GaussianBlur(mask, (0, 0), soft * SS).astype(np.float32)[..., None] / 255
        col = np.ones((*mask.shape, 3), np.float32) * np.array(rgb, np.float32)
        if round_px:
            d = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
            t = np.clip(d / (round_px * SS), 0, 1)
            shade = floor + (1 - floor) * np.sin(t * np.pi / 2)
            shade = cv2.GaussianBlur(shade.astype(np.float32), (0, 0), 2 * SS)
            col *= shade[..., None]
        self.img[b] = self.img[b] * (1 - a) + col * a

    def tint(self, mask: np.ndarray, rgb, alpha: float, blur: float) -> None:
        b = self._box(mask, 3 * blur * SS)
        a = cv2.GaussianBlur(mask[b], (0, 0), blur * SS).astype(np.float32)[..., None] / 255 * alpha
        self.img[b] = self.img[b] * (1 - a) + np.array(rgb, np.float32) * a


def _p(*pts) -> np.ndarray:
    return np.round(np.array(pts, np.float32) * SS).astype(np.int32)


def _smooth(pts, n: int = 14) -> np.ndarray:
    """Closed Catmull-Rom curve through the points."""
    P = np.array(pts, np.float32)
    out = []
    for i in range(len(P)):
        a, b, c, d = P[i - 1], P[i], P[(i + 1) % len(P)], P[(i + 2) % len(P)]
        for t in np.linspace(0, 1, n, endpoint=False):
            out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
    return np.round(np.array(out) * SS).astype(np.int32)


def _limb(c: _Canvas, pts, radii, rgb, round_px) -> None:
    m = c.mask()
    for (p, q), (r, s) in zip(zip(pts, pts[1:]), zip(radii, radii[1:])):
        p, q = np.array(p, float), np.array(q, float)
        d = (q - p) / (np.linalg.norm(q - p) + 1e-6)
        n = np.array([-d[1], d[0]])
        cv2.fillPoly(m, [_p(p + n * r, q + n * s, q - n * s, p - n * r)], 255)
        cv2.circle(m, tuple(_p(p)[0]), int(r * SS), 255, -1)
        cv2.circle(m, tuple(_p(q)[0]), int(s * SS), 255, -1)
    c.paint(m, rgb, round_px)


def _background(p: Person, rng) -> np.ndarray:
    h, w = H * SS, W * SS
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.ones((h, w, 3), np.float32) * np.array(p.wall, np.float32)
    img *= (1.05 - 0.13 * np.hypot((xx - w * .35) / w, (yy - h * .3) / h))[..., None]
    floor = int(646 * SS)
    img[floor:] = np.array(p.wall, np.float32) * np.array([.66, .60, .54], np.float32)
    img[floor - 8 * SS:floor] = np.array(p.wall, np.float32) * 0.9
    # picture frame and plant give the lighting check something unchanged to read
    x0 = 372
    cv2.rectangle(img, tuple(_p((x0, 70))[0]), tuple(_p((x0 + 74, 170))[0]), (92, 74, 60), -1)
    cv2.rectangle(img, tuple(_p((x0 + 7, 77))[0]), tuple(_p((x0 + 67, 163))[0]), (236, 230, 220), -1)
    cv2.circle(img, tuple(_p((x0 + 37, 112))[0]), 17 * SS, (204, 138, 92), -1, cv2.LINE_AA)
    cv2.rectangle(img, tuple(_p((x0 + 16, 134))[0]), tuple(_p((x0 + 58, 150))[0]), (92, 122, 130), -1)
    for k in range(9):
        ang = np.deg2rad(-150 + k * 15 + rng.uniform(-4, 4))
        tip = (52 + 70 * np.cos(ang) * .62, 596 + 92 * np.sin(ang))
        mid = (52 + 38 * np.cos(ang) * .9 + 4, 596 + 50 * np.sin(ang))
        cv2.fillPoly(img, [_smooth([(50, 598), (mid[0] - 6, mid[1]), tip, (mid[0] + 7, mid[1] + 3)])],
                     (74 + 5 * k, 112 + 4 * k, 82), cv2.LINE_AA)
    cv2.fillPoly(img, [_p((32, 594), (74, 594), (68, 650), (38, 650))], (186, 112, 82), cv2.LINE_AA)
    return img


def joints(p: Person) -> dict[str, tuple[float, float]]:
    cx, sy = W / 2, 196.0
    a = np.deg2rad(p.arm)
    out = {"nose": (cx, 116.0)}
    for side, s in (("l", 1), ("r", -1)):
        sh = np.array([cx + s * (p.shoulder - 13), sy + 6])
        el = sh + 96 * np.array([s * np.sin(a), np.cos(a)])
        wr = el + 86 * np.array([s * np.sin(a * .55), np.cos(a * .55)])
        hip = np.array([cx + s * p.hip * .62, sy + p.torso])
        out |= {f"{side}_sh": tuple(sh), f"{side}_el": tuple(el), f"{side}_wr": tuple(wr), f"{side}_hip": tuple(hip)}
    return out


def top_mask(p: Person, ease: float) -> np.ndarray:
    """Outline of a T-shirt on this body, supersampled. `ease` is extra room in px."""
    J, cx, sy = joints(p), W / 2, 196.0
    sh, hp, hipy = p.shoulder, p.hip, sy + p.torso
    waist = min(sh, hp) * .95 + ease
    m = np.zeros((H * SS, W * SS), np.uint8)
    cv2.fillPoly(m, [_smooth([(cx - 27, 186), (cx, 203), (cx + 27, 186), (cx + sh - 16, 193), (cx + sh - 4, 206), (cx + sh - 12 + ease * .6, 262),
                              (cx + waist, sy + p.torso * .62), (cx + hp + 6 + ease, hipy + 14), (cx, hipy + 20), (cx - hp - 6 - ease, hipy + 14),
                              (cx - waist, sy + p.torso * .62), (cx - sh + 12 - ease * .6, 262), (cx - sh + 4, 206), (cx - sh + 16, 193)])], 255)
    for s, sd in (("l", 1), ("r", -1)):
        a, b = np.array(J[f"{s}_sh"]), np.array(J[f"{s}_el"])
        d = (b - a) / np.linalg.norm(b - a)
        n = np.array([d[1], -d[0]]) * sd          # points away from the torso
        e = a + d * 54
        r = 17 + ease * .35
        cv2.fillPoly(m, [_p((cx + sd * (sh - 20), 192.5), a + n * 15 - d * 3, e + n * r, e - n * r, a - n * 16 + d * 34, a - n * 24)], 255)
    return cv2.threshold(cv2.GaussianBlur(m, (0, 0), 3 * SS), 127, 255, cv2.THRESH_BINARY)[1]


def _face(c: _Canvas, p: Person) -> None:
    cx, cy, hw = W / 2, 110.0, p.head
    s = hw / 41
    skin = np.array(p.skin, float)
    dark, light = skin * .62, np.minimum(skin * 1.1 + 8, 255)
    for sd in (-1, 1):  # ears
        m = c.mask(); cv2.ellipse(m, tuple(_p((cx + sd * hw, cy + 3))[0]), (7 * SS, 12 * SS), 0, 0, 360, 255, -1)
        c.paint(m, skin * .9, 6)
    m = c.mask()
    cv2.fillPoly(m, [_smooth([(cx, cy - 56 * s), (cx + hw * .8, cy - 40 * s), (cx + hw, cy - 4), (cx + hw * .88, cy + 27 * s),
                              (cx + hw * .45, cy + 50 * s), (cx, cy + 58 * s), (cx - hw * .45, cy + 50 * s),
                              (cx - hw * .88, cy + 27 * s), (cx - hw, cy - 4), (cx - hw * .8, cy - 40 * s)])], 255)
    c.paint(m, skin, 26, .78)
    def blob(x, y, rx, ry, col, alpha, blur, ang=0):
        k = c.mask(); cv2.ellipse(k, tuple(_p((x, y))[0]), (max(1, int(rx * SS)), max(1, int(ry * SS))), ang, 0, 360, 255, -1)
        c.tint(k, col, alpha, blur)
    blob(cx, cy - 32 * s, 22 * s, 9 * s, light, .5, 7)
    for sd in (-1, 1):
        ex, ey = cx + sd * 17.5 * s, cy - 5 * s
        blob(ex, ey - 1, 12 * s, 8 * s, dark, .42, 3)                                   # socket
        blob(ex, ey, 8.4 * s, 4.2 * s, (244, 240, 236), .96, .6)                        # white
        blob(ex, ey, 3.9 * s, 4.1 * s, (62, 42, 30), .97, .5)                           # iris
        blob(ex, ey, 1.8 * s, 1.9 * s, (12, 10, 10), 1, .4)
        blob(ex - 1.4, ey - 1.5, 1.0, 1.0, (255, 255, 255), .95, .3)
        k = c.mask(); cv2.ellipse(k, tuple(_p((ex, ey + 1.5 * s))[0]), (int(9.4 * s * SS), int(6.4 * s * SS)), 0, 195, 345, 255, int(1.7 * SS))
        c.tint(k, dark * .35, .9, .5)                                                   # lash line
        k = c.mask(); cv2.ellipse(k, tuple(_p((ex, ey - 5 * s))[0]), (int(12 * s * SS), int(8 * s * SS)), sd * 4, 205, 335, 255, int(3.1 * SS))
        c.tint(k, np.array(p.hair) * .8 + 8, .85, .8)                                   # brow
        blob(cx + sd * 24 * s, cy + 20 * s, 9 * s, 7 * s, (214, 104, 92), .13, 5)       # cheek
        blob(cx + sd * 5.6 * s, cy + 18.5 * s, 2.3, 1.5, dark * .5, .75, .8)            # nostril
        blob(cx + sd * 7.6 * s, cy + 15 * s, 2.4, 4, dark, .42, 1.6)
        blob(cx + sd * 5 * s, cy + 2 * s, 2, 11 * s, dark, .22, 2.4)
    blob(cx, cy + 4 * s, 2.6, 13 * s, light, .6, 2)                                      # nose bridge
    blob(cx, cy + 15 * s, 4.6, 3.6, light, .6, 2)
    blob(cx, cy + 22 * s, 8, 2, dark, .35, 1.8)
    lip = skin * np.array([.80, .52, .52]) + np.array([26, 6, 8])
    up = c.mask(); cv2.fillPoly(up, [_smooth([(cx - 14 * s, cy + 33 * s), (cx - 4 * s, cy + 29.5 * s), (cx, cy + 31 * s), (cx + 4 * s, cy + 29.5 * s), (cx + 14 * s, cy + 33 * s), (cx, cy + 35 * s)])], 255)
    c.tint(up, lip * .88, .95, .6)
    lo = c.mask(); cv2.fillPoly(lo, [_smooth([(cx - 13 * s, cy + 34 * s), (cx, cy + 35 * s), (cx + 13 * s, cy + 34 * s), (cx + 6 * s, cy + 40 * s), (cx - 6 * s, cy + 40 * s)])], 255)
    c.tint(lo, lip, .95, .7)
    k = c.mask(); cv2.polylines(k, [_p((cx - 13 * s, cy + 33.6 * s), (cx, cy + 35 * s), (cx + 13 * s, cy + 33.6 * s))], False, 255, SS)
    c.tint(k, lip * .4, .8, .5)
    blob(cx, cy + 45 * s, 8, 2, dark, .3, 2.4)
    # hair cap
    m = c.mask()
    cv2.fillPoly(m, [_smooth([(cx - hw - 4, cy + 2), (cx - hw - 3, cy - 32 * s), (cx - 24 * s, cy - 62 * s), (cx, cy - 68 * s),
                              (cx + 24 * s, cy - 62 * s), (cx + hw + 3, cy - 32 * s), (cx + hw + 4, cy + 2), (cx + hw - 3, cy - 14 * s),
                              (cx + 25 * s, cy - 36 * s), (cx + 4, cy - 42 * s), (cx - 22 * s, cy - 38 * s), (cx - hw + 3, cy - 14 * s)])], 255)
    c.paint(m, p.hair, 10, .75)


def draw_person(p: Person) -> np.ndarray:
    """Return an RGB uint8 image."""
    return _draw(p).copy()


@lru_cache(maxsize=16)
def _draw(p: Person, noise: float = 1.6) -> np.ndarray:
    rng = np.random.default_rng(p.seed)
    c = _Canvas(_background(p, rng))
    J, cx, sy = joints(p), W / 2, 196.0
    sh, hp, hipy = p.shoulder, p.hip, sy + p.torso
    for sd in (-1, 1):  # soft contact shadow
        m = c.mask(); cv2.ellipse(m, tuple(_p((cx + 10, 690))[0]), (90 * SS, 12 * SS), 0, 0, 360, 255, -1)
        c.tint(m, (40, 34, 30), .3, 9)
    if p.hair_style == "long":
        m = c.mask()
        cv2.fillPoly(m, [_smooth([(cx, 44), (cx + 46, 70), (cx + 53, 130), (cx + 50, 188), (cx + 30, 200), (cx - 30, 200),
                                  (cx - 50, 188), (cx - 53, 130), (cx - 46, 70)])], 255)
        c.paint(m, p.hair, 14, .7)
    if p.hair_style == "bun":
        m = c.mask(); cv2.circle(m, tuple(_p((cx, 38))[0]), 18 * SS, 255, -1); c.paint(m, p.hair, 12, .7)
    skin = np.array(p.skin, float)
    for sd in (-1, 1):  # legs and shoes
        hx = cx + sd * hp * .5
        _limb(c, [(hx, hipy + 4), (hx + sd * 3, hipy + 140), (hx + sd * 4, 672)], [hp * .52, 21, 16], p.trousers, 18)
        m = c.mask(); cv2.ellipse(m, tuple(_p((hx + sd * 8, 682))[0]), (20 * SS, 10 * SS), sd * 8, 0, 360, 255, -1)
        c.paint(m, (236, 234, 230), 8)
    for s in ("l", "r"):
        a, b, w = (np.array(J[f"{s}_{k}"]) for k in ("sh", "el", "wr"))
        _limb(c, [a + (b - a) * .2, b, w], [14, 12.5, 8.5], skin, 12)
        d = (w - b) / np.linalg.norm(w - b)
        _limb(c, [w + d * 3, w + d * 17, w + d * 31], [8, 9.5, 5], skin, 8)
        n = np.array([-d[1], d[0]]) * (-1 if s == "l" else 1)
        _limb(c, [w + d * 8, w + d * 20 - n * 10], [4, 3.2], skin, 4)
    m = c.mask()  # neck
    cv2.fillPoly(m, [_smooth([(cx - 18, 146), (cx + 18, 146), (cx + 20, 178), (cx + 36, 200), (cx, 212), (cx - 36, 200), (cx - 20, 178)])], 255)
    c.paint(m, skin * .93, 14)
    c.paint(top_mask(p, 16 if p.loose else 0), p.top, 26, .74)
    m = c.mask(); cv2.ellipse(m, tuple(_p((cx, 170))[0]), (26 * SS, 9 * SS), 0, 0, 180, 255, -1)
    c.tint(m, skin * .5, .38, 5)
    _face(c, p)
    img = cv2.resize(c.img, (W, H), interpolation=cv2.INTER_AREA)
    img = img + rng.normal(0, noise, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def jitter(p: Person, rng: np.random.Generator, pid: str) -> Person:
    """A new figure near `p`, for calibration and held-out sets."""
    k = lambda c, r: tuple(int(np.clip(v + rng.integers(-r, r + 1), 12, 245)) for v in c)
    return replace(p, id=pid, label=pid, skin=k(p.skin, 9), hair=k(p.hair, 8), top=k(p.top, 25), wall=k(p.wall, 12),
                   shoulder=p.shoulder + rng.uniform(-5, 6), hip=p.hip + rng.uniform(-4, 5), torso=p.torso + rng.uniform(-8, 8),
                   head=p.head + rng.uniform(-1.5, 1.5), arm=p.arm + rng.uniform(-3, 6), seed=int(rng.integers(1 << 30)))
