"""The checks. They see three images only: the original photo, the product photo and the render.

Every check returns a number, and `judge` turns numbers into matches / unsure / changed using
thresholds measured on faithful renders (data/results/thresholds.json).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, Optional

import cv2
import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from . import framing
from .landmarks import Landmarks, detect

ROOT = Path(__file__).resolve().parent.parent
THRESHOLDS = ROOT / "data" / "results" / "thresholds.json"
Outcome = Literal["matches", "changed", "unsure"]
CHECKS = {
    "body": ("you", "Shoulders and limbs"),
    "arms": ("you", "Arm spacing"),
    "face": ("you", "Face shape"),
    "skin": ("you", "Skin tone"),
    "pose": ("you", "Pose"),
    "colour": ("garment", "Garment colour"),
    "pattern": ("garment", "Pattern and print"),
    "outfit": ("you", "Rest of your outfit"),
    "waist": ("you", "Waist outline"),
    "hips": ("you", "Hip outline"),
}


@dataclass
class Decision:
    """Adapted from Paper Trail's agent/guard.py: outcome + layer + data + reason."""
    outcome: Outcome
    check: str
    value: Optional[float] = None       # the number compared with the thresholds
    unit: str = ""
    limit: tuple[float, float] | None = None   # (still a match, definitely changed)
    reason: str = ""
    data: dict = field(default_factory=dict)
    mark: Optional[list[float]] = None  # x, y, w, h as fractions of the render


@dataclass
class Receipt:
    outcome: Outcome
    decisions: list[Decision]
    lighting: dict
    note: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        for x in d["decisions"]:
            x["side"], x["label"] = CHECKS[x["check"]]
        return d

    @property
    def score(self) -> float:
        """Lower is better; used to choose between two attempts."""
        rank = {"matches": 0, "unsure": 1, "changed": 3}
        scored = self.decisions
        over = [min((d.value or 0) / d.limit[1], 3) if d.limit else .5 for d in scored]
        return sum(rank[d.outcome] for d in scored) * 10 + sum(over)


# ---------- helpers ----------

def _lin(x):
    return (np.asarray(x, np.float32) / 255) ** 2.2


def _lab(rgb):
    return rgb2lab(np.clip(np.asarray(rgb, np.float32), 0, 255).reshape(1, -1, 3) / 255)[0]


def _de(a, b, kL=1.0) -> float:
    return float(deltaE_ciede2000(np.asarray(a, float)[None], np.asarray(b, float)[None], kL=kL)[0])


def lighting(photo, render, lp: Landmarks, lr: Landmarks) -> dict:
    """Per-channel gain between the two images, read from background that should not have changed."""
    h, w = photo.shape[:2]
    if lp.person is None or lr.person is None:
        return {"ok": False, "gain": [1., 1., 1.], "why": "no clear background"}
    k = np.ones((max(3, w // 40),) * 2, np.uint8)
    person = cv2.dilate((np.maximum(lp.person, lr.person) > .15).astype(np.uint8), k)
    s = 4
    a = cv2.resize(photo, (w // s, h // s), interpolation=cv2.INTER_AREA).astype(np.float32)
    b = cv2.resize(render, (w // s, h // s), interpolation=cv2.INTER_AREA).astype(np.float32)
    bg = cv2.resize(person, (w // s, h // s), interpolation=cv2.INTER_NEAREST) == 0
    bg &= (a.min(-1) > 20) & (a.max(-1) < 250) & (b.min(-1) > 20) & (b.max(-1) < 250)
    if bg.sum() < 400:
        return {"ok": False, "gain": [1., 1., 1.], "why": "too little background to compare"}
    ratio = _lin(b[bg]) / _lin(a[bg])
    gain = np.median(ratio, 0)
    off = np.abs(np.log(ratio / gain)).max(1)
    same = float((off < .22).mean())
    ok = same > .7 and bool(np.all(gain > .4) and np.all(gain < 2.5))
    # Use facial midtones as a second reference for fabric only. Ignore
    # clipped channels and disagreements so a skin edit cannot set the light.
    fabric_gain = gain.copy()
    if ok and lp.face is not None and lr.face is not None:
        idx = [50, 280, 205, 425, 151, 9]
        pa = _patch(photo, lp.face[idx], 2)
        pb = _patch(render, lr.face[idx], 2)
        if pa is not None and pb is not None:
            x, y = np.median(pa, 0), np.median(pb, 0)
            skin_gain = _lin(y) / np.maximum(_lin(x), .001)
            agree = (x > 30) & (x < 248) & (y < 248) & (np.abs(skin_gain / gain - 1) < .05)
            fabric_gain[agree] = (.75 * gain + .25 * skin_gain)[agree]
    return {"ok": ok, "fabric_gain": [round(float(g), 4) for g in fabric_gain], "gain": [round(float(g), 4) for g in gain], "same_background": round(same, 3),
            "why": "" if ok else "the background changed too, so lighting cannot be separated from colour"}


def relight(img, gain):
    """Undo the lighting drift, so the render can be compared with the original."""
    return np.clip(_lin(img) / np.array(gain, np.float32), 0, 1) ** (1 / 2.2) * 255


# ---------- 'you' ----------

def visible_reference(rgb, gain):
    """A brightened channel clips at white. Compare only the recoverable range."""
    ceiling = 255 / np.power(np.asarray(gain, np.float32), 1 / 2.2)
    return np.minimum(rgb, ceiling)


def _patch(img, pts, r):
    out = []
    h, w = img.shape[:2]
    for x, y in pts:
        x, y = int(round(x)), int(round(y))
        if r <= x < w - r and r <= y < h - r:
            out.append(img[y - r:y + r + 1, x - r:x + r + 1].reshape(-1, 3))
    return np.concatenate(out) if out else None


def face_shape(f: np.ndarray) -> np.ndarray:
    d = lambda a, b: np.linalg.norm(f[a] - f[b])
    tall = d(10, 152)
    return np.array([d(234, 454) / tall, d(172, 397) / tall, d(58, 288) / tall])


def _limbs(J) -> dict[str, float]:
    d = lambda a, b: float(np.linalg.norm(a - b))
    return {"shoulder": d(J["l_sh"], J["r_sh"]), "torso": d((J["l_sh"] + J["r_sh"]) / 2, (J["l_hip"] + J["r_hip"]) / 2)}


def _elbow_span(lp: Landmarks, lr: Landmarks) -> float | None:
    """Relative change of the body outline's width around the elbows, read at the same rows in both images."""
    J = lp.pose
    el, sh = (J["l_el"][1] + J["r_el"][1]) / 2, (J["l_sh"][1] + J["r_sh"][1]) / 2
    if el - sh < 20:
        return None                       # arms raised or folded
    rows = slice(int(el - .1 * (el - sh)), int(el + .2 * (el - sh)))

    def width(p):
        out = []
        for r in p[rows]:
            xs = np.nonzero(r > .5)[0]
            if len(xs) > 1 and xs[0] > 0 and xs[-1] + 1 < len(r):
                l, h = xs[0], xs[-1]
                out.append(h + (r[h] - .5) / (r[h] - r[h + 1] + 1e-6) - l + (r[l] - .5) / (r[l] - r[l - 1] + 1e-6))
        return float(np.median(out)) if len(out) > 3 else None

    a, b = width(lp.person), width(lr.person)
    return b / a - 1 if a and b else None


ARMS = {"left upper arm": ("l_sh", "l_el"), "right upper arm": ("r_sh", "r_el"), "left forearm": ("l_el", "l_wr"), "right forearm": ("r_el", "r_wr")}


def _box(pts, shape, pad=.03):
    h, w = shape[:2]
    p = np.asarray(pts, float) / [w, h]
    lo, hi = np.clip(p.min(0) - pad, 0, 1), np.clip(p.max(0) + pad, 0, 1)
    return [round(float(v), 4) for v in (*lo, *(hi - lo))]


def arm_spacing(lp, lr, light):
    """Independent of the central outline. A local warp can move the arms too."""
    if not light["ok"] or any(l.person is None or not l.ok("l_sh", "r_sh", "l_hip", "r_hip",
                                                           "l_el", "r_el", "l_wr", "r_wr") for l in (lp, lr)):
        return {"value": None, "skip": True}
    sh, hp = [(lp.pose["l_"+k] + lp.pose["r_"+k]) / 2 for k in ("sh", "hip")]
    length = hp[1] - sh[1]

    def centres(l, y0, y1):
        pairs = []
        for row in l.person[y0:y1]:
            edges = np.flatnonzero(np.diff(row > .5))
            if len(edges) != 6 or row[0] >= .5 or row[-1] >= .5:
                continue
            a, b, _, _, c, d = edges
            if .035 * length < min(b-a, d-c) and max(b-a, d-c) < .21 * length:
                pairs.append(((a+b)/2, (c+d)/2))
        if len(pairs) >= .5 * (y1-y0):
            return np.median(pairs, axis=0)

    spans = []
    for level, label in ((.64, "forearms"), (.95, "wrists")):
        y = sh[1] + level * length
        y0, y1 = int(y - .06 * length), int(y + .06 * length)
        if length < 50 or y0 < 0 or y1 >= len(lp.person):
            continue
        a, b = centres(lp, y0, y1), centres(lr, y0, y1)
        if a is None or b is None:
            continue
        signed = float(100 * ((b[1]-b[0]) / (a[1]-a[0]) - 1))
        spans.append({"value": abs(signed), "unit": "%", "signed": signed, "part": label,
                      "mark": _box([[b[0], y0], [b[1], y1]], lr.person.shape)})
    return max(spans, key=lambda m: m["value"], default={"value": None, "skip": True})


def outline_widths(lp, lr, light):
    """Compare just the connected torso span, at shared rows after registration."""
    result = {k: {"value": None, "why": "A clear front view with arms apart is needed to compare this outline."}
              for k in ("waist", "hips")}
    if not light["ok"] or any(l.person is None or not l.ok("l_sh", "r_sh", "l_hip", "r_hip",
                                                           "l_el", "r_el", "l_wr", "r_wr") for l in (lp, lr)):
        return result
    sh, hip = [(lp.pose["l_"+k] + lp.pose["r_"+k]) / 2 for k in ("sh", "hip")]
    length = hip[1] - sh[1]
    if length < 50:
        return result

    def span(l, y, x):
        row = l.person[y] > .5
        if not 0 <= x < row.size or not row[x]:
            return
        edges = np.flatnonzero(np.diff(row))
        i = np.searchsorted(edges, x)
        if i == 0 or i == len(edges):
            return
        left, right = edges[i-1:i+1]
        if not .25 * length < right - left < 1.25 * length:
            return
        # Discard rows where an arm overlaps or merges with the centre run.
        for side in ("l", "r"):
            el, wr = (l.pose[side + k] for k in ("_el", "_wr"))
            if min(el[1], wr[1]) - .12*length <= y <= max(el[1], wr[1]) + .16*length:
                t = np.clip((y - el[1]) / (wr[1] - el[1] + 1e-6), 0, 1)
                arm = el[0] + t * (wr[0] - el[0])
                if left - .035*length <= arm <= right + .035*length:
                    return
        return left, right

    for name, level in (("waist", .63), ("hips", .98)):
        x, y = sh + level * (hip - sh)
        start, stop = int(y - .075*length), int(y + .075*length)
        if start < 0 or stop > len(lp.person):
            continue
        pairs = []
        for row in range(start, stop):
            a, b = span(lp, row, int(x)), span(lr, row, int(x))
            if a and b:
                pairs.append(((b[1]-b[0]) / (a[1]-a[0]), *b))
        if len(pairs) < .55 * (stop-start):
            continue
        ratio, left, right = np.median(pairs, axis=0)
        signed = float(100 * (ratio - 1))
        result[name] = {"value": abs(signed), "unit": "%", "signed": signed, "rows": len(pairs),
                        "mark": _box([[left, start], [right, stop]], lr.person.shape, .015)}
    return result


def check_you(photo, render, lp: Landmarks, lr: Landmarks, light: dict) -> dict[str, dict]:
    m = {"arms": arm_spacing(lp, lr, light), **outline_widths(lp, lr, light)}
    need = ("l_sh", "r_sh", "l_hip", "r_hip", "l_el", "r_el", "l_wr", "r_wr")
    if lp.ok(*need) and lr.ok(*need):
        J = lr.pose
        t, sh = _limbs(lp.pose), _limbs(J)
        by_torso = (sh["shoulder"] / sh["torso"]) / (t["shoulder"] / t["torso"]) - 1
        mark = _box([J[k] for k in ("l_sh", "r_sh", "l_el", "r_el")], render.shape, .04)
        span = _elbow_span(lp, lr) if light["ok"] else None
        if span is not None:
            # Registration puts widths on the same scale. The outline at elbow height is
            # visible arm, not cloth, and is far steadier than the shoulder joints, which count for a third.
            joints = sh["shoulder"] / t["shoulder"] - 1
            signed = span if abs(span) >= abs(joints) / 3 else joints / 3
            m["body"] = {"value": abs(signed) * 100, "unit": "%", "signed": signed * 100, "ruler": "photo", "by_joints": round(joints * 100, 1),
                         "by_outline": round(span * 100, 1), "by_torso": round(by_torso * 100, 2), "mark": mark}
        else:
            m["body"] = {"value": abs(by_torso) * 100, "unit": "%", "signed": by_torso * 100, "ruler": "torso", "mark": mark}
        ang = {}
        for n, (s, e) in ARMS.items():
            u, v = lp.pose[e] - lp.pose[s], lr.pose[e] - lr.pose[s]
            ang[n] = float(np.degrees(abs(np.arctan2(u[0] * v[1] - u[1] * v[0], u @ v))))
        worst = max(ang, key=ang.get)
        m["pose"] = {"value": ang[worst], "unit": "°", "part": worst, "parts": {k: round(v, 1) for k, v in ang.items()},
                     "mark": _box([J[k] for k in ARMS[worst]], render.shape)}
    else:
        why = "The shoulders, arms or hips are not all clearly visible in both images."
        m["body"] = m["pose"] = {"value": None, "why": why}
    if lp.face is None or lr.face is None:
        m["face"] = m["skin"] = {"value": None, "why": "A face was not found in both images."}
        return m
    a, b = face_shape(lp.face), face_shape(lr.face)
    ch = b / a - 1
    m["face"] = {"value": abs(float(ch.mean())) * 100, "unit": "%", "signed": float(ch.mean()) * 100, "mark": _box(lr.face, render.shape, .015)}
    pts = [50, 280, 205, 425, 151, 9]
    r = max(2, int(np.linalg.norm(lp.face[234] - lp.face[454]) / 22))
    pa, pb = _patch(photo, lp.face[pts], r), _patch(render, lr.face[pts], r)
    if pa is None or pb is None:
        m["skin"] = {"value": None, "why": "The face is cut off at the edge."}
    elif not light["ok"]:
        m["skin"] = {"value": None, "why": f"Lighting could not be separated from skin tone: {light['why']}."}
    else:
        la, lb = np.median(_lab(visible_reference(pa, light["gain"])), 0), np.median(_lab(relight(pb, light["gain"])), 0)
        m["skin"] = {"value": _de(la, lb), "unit": "ΔE", "signed": float(lb[0] - la[0]), "from": _hex(np.median(pa, 0)), "to": _hex(np.median(relight(pb, light["gain"]), 0)),
                     "mark": _box(lr.face, render.shape, .005)}
    return m


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(np.clip(v, 0, 255)) for v in rgb)


def check_outfit(photo, render, lp: Landmarks, lr: Landmarks, light: dict) -> dict:
    """Colour of the legs, which a top must not change. Added after real Clothsy renders took the trousers off."""
    need = ("l_sh", "r_sh", "l_hip", "r_hip", "l_kn", "r_kn")
    if not lp.ok(*need) or lp.person is None:
        return {"value": None, "skip": True}                        # a waist-up photo has nothing to compare
    if not lr.ok(*need) or lr.person is None:
        return {"value": None, "why": "The legs are visible in your photo but not in the render."}
    if not light["ok"]:
        return {"value": None, "why": f"Lighting could not be separated from clothing colour: {light['why']}."}
    J = lp.pose
    hip = (J["l_hip"][1] + J["r_hip"][1]) / 2
    torso, knee = hip - (J["l_sh"][1] + J["r_sh"][1]) / 2, (J["l_kn"][1] + J["r_kn"][1]) / 2
    top, end = int(max(hip + .3 * torso, hip + .45 * (knee - hip))), int(min(knee + .7 * (knee - hip), photo.shape[0]))
    both, fixed = np.minimum(lp.person, lr.person) > .8, relight(render, light["gain"])
    worst = None
    for y0, y1, part in ((top, (top + end) // 2, "upper legs"), ((top + end) // 2, end, "lower legs")):
        m = both[y0:y1]
        if y1 - y0 < 8 or m.sum() < 150:
            continue
        a, b = np.median(photo[y0:y1][m], 0), np.median(fixed[y0:y1][m], 0)
        v = _de(_lab(a)[0], _lab(b)[0])
        if worst is None or v > worst["value"]:
            xs = np.nonzero(m.any(0))[0]
            worst = {"value": v, "unit": "ΔE", "part": part, "from": _hex(a), "to": _hex(b), "mark": _box([[xs[0], top], [xs[-1], end]], render.shape, .01)}
    return worst or {"value": None, "skip": True}


# ---------- 'garment' ----------

PW, PH = 132, 156    # rectified torso patch


def product_mask(img) -> np.ndarray | None:
    h, w = img.shape[:2]
    e = max(2, min(h, w) // 40)
    edge = np.concatenate([img[:e].reshape(-1, 3), img[-e:].reshape(-1, 3), img[:, :e].reshape(-1, 3), img[:, -e:].reshape(-1, 3)])
    lab = cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    el = cv2.cvtColor(edge[None].astype(np.float32) / 255, cv2.COLOR_RGB2LAB)[0]
    bg = np.median(el, 0)
    if np.percentile(np.linalg.norm(el - bg, axis=1), 90) > 12:
        return None                                 # busy background
    m = (np.linalg.norm(lab - bg, axis=-1) > 6).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((e, e), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    if cv2.contourArea(c) < .08 * h * w:
        return None
    out = np.zeros((h, w), np.uint8)
    cv2.drawContours(out, [c], -1, 1, -1)
    return out.astype(bool)


def product_patch(img, mask) -> np.ndarray:
    """Front of the garment, below the collar and inside the sleeves."""
    ys = np.nonzero(mask.any(1))[0]
    y0, y1 = ys[0], ys[-1]
    low = mask[int(y0 + .6 * (y1 - y0)):int(y0 + .9 * (y1 - y0))]
    xs = [np.nonzero(r)[0] for r in low if r.any()]
    l, r = np.median([x[0] for x in xs]), np.median([x[-1] for x in xs])
    cx, hw, hh = (l + r) / 2, (r - l) / 2, y1 - y0
    src = np.float32([[cx - .8 * hw, y0 + .13 * hh], [cx + .8 * hw, y0 + .13 * hh], [cx - .8 * hw, y0 + .90 * hh]])
    M = cv2.getAffineTransform(src, np.float32([[0, 0], [PW, 0], [0, PH]]))
    return cv2.warpAffine(img, M, (PW, PH), flags=cv2.INTER_AREA)


def render_patch(img, lm: Landmarks):
    J = lm.pose
    sm, hm = (J["l_sh"] + J["r_sh"]) / 2, (J["l_hip"] + J["r_hip"]) / 2
    x = (J["l_sh"] - J["r_sh"]) / 2
    q = lambda u, v: sm + x * u + (hm - sm) * v
    src = np.float32([q(-.95, .06), q(.95, .06), q(-.95, 1.0)])
    M = cv2.getAffineTransform(src, np.float32([[0, 0], [PW, 0], [0, PH]]))
    if np.linalg.det(M[:, :2]) < 0:                # person seen mirrored: keep prints readable
        src = np.float32([q(.95, .06), q(-.95, .06), q(.95, 1.0)])
        M = cv2.getAffineTransform(src, np.float32([[0, 0], [PW, 0], [0, PH]]))
    return cv2.warpAffine(img, M, (PW, PH), flags=cv2.INTER_AREA), cv2.invertAffineTransform(M)


def _detail(patch, sigma: float = 22) -> np.ndarray:
    """Lab with slow shading removed: what is left is pattern."""
    lab = cv2.cvtColor(np.clip(patch, 0, 255).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    lab = cv2.GaussianBlur(lab, (0, 0), .8)
    return lab - cv2.GaussianBlur(lab, (0, 0), sigma)


def _palette(patch, k=4):
    lab = cv2.cvtColor(np.clip(patch, 0, 255).astype(np.float32) / 255, cv2.COLOR_RGB2LAB).reshape(-1, 3)
    cv2.setRNGSeed(7)
    w = np.float32([.5, 1, 1])                      # folds move lightness, not hue
    _, ids, _ = cv2.kmeans(lab * w, k, None, (3, 25, .2), 2, cv2.KMEANS_PP_CENTERS)
    ids = ids[:, 0]
    return [(np.median(lab[ids == i], 0), float((ids == i).mean())) for i in range(k) if (ids == i).any()]


def _merge(pal, tol=9):
    pal, out = sorted(pal, key=lambda t: -t[1]), []
    for c, s in pal:
        for o in out:
            if _de(c, o[0], 2) < tol:
                o[1] += s
                break
        else:
            out.append([c, s])
    return out


def _match(product, render):
    """Best normalised correlation over small shifts and stretches. Returns score, aligned product, render core."""
    P, R = _detail(product), _detail(render)
    m = 16
    core = R[m:-m, m:-m]

    def fit(sx, sy):
        t = cv2.resize(P, (int(round(PW * sx)), int(round(PH * sy))), interpolation=cv2.INTER_AREA)
        px, py = max(0, int((PW - t.shape[1]) / 2) + 6), max(0, int((PH - t.shape[0]) / 2) + 6)
        t = cv2.copyMakeBorder(t, py, py, px, px, cv2.BORDER_CONSTANT)
        r = cv2.matchTemplate(t, core, cv2.TM_CCOEFF_NORMED)
        cy, cx = r.shape[0] // 2, r.shape[1] // 2   # stay near the middle so repeats cannot match far away
        y0, x0 = max(0, cy - 26), max(0, cx - 14)
        _, v, _, loc = cv2.minMaxLoc(r[y0:cy + 27, x0:cx + 15])
        y, x = loc[1] + y0, loc[0] + x0
        return float(v), t[y:y + core.shape[0], x:x + core.shape[1]]

    grid = {(round(sx, 3), round(sy, 3)): 0. for sx in np.arange(.74, 1.23, .06) for sy in np.arange(.80, 1.29, .06)}
    for k in grid:
        grid[k] = fit(*k)[0]
    for sx, sy in sorted(grid, key=grid.get, reverse=True)[:2]:      # refine the two best
        for dx in (-.04, -.02, 0, .02, .04):
            for dy in (-.03, 0, .03):
                k = (round(sx + dx, 3), round(sy + dy, 3))
                if k not in grid:
                    grid[k] = fit(*k)[0]
    v, t = fit(*max(grid, key=grid.get))
    return v, t, core


def _rhythm(p, r) -> float:
    """Correlation of blurred magnitude spectra: spacing and direction count, position does not."""
    win = np.outer(np.hanning(PH), np.hanning(PW)).astype(np.float32)
    f = lambda x: cv2.GaussianBlur(np.abs(np.fft.fftshift(np.fft.fft2(x[..., 0] * win))).astype(np.float32), (0, 0), 2.5)
    a, b = f(p), f(r)
    return float(np.corrcoef(a.ravel(), b.ravel())[0, 1])


def check_garment(product, render, lr: Landmarks, light: dict) -> dict[str, dict]:
    mask = product_mask(product)
    if mask is None:
        why = "The garment could not be separated from the product photo's background."
        return {"colour": {"value": None, "why": why}, "pattern": {"value": None, "why": why}}
    if not lr.ok("l_sh", "r_sh", "l_hip", "r_hip"):
        why = "The front of the garment is not clearly visible in the render."
        return {"colour": {"value": None, "why": why}, "pattern": {"value": None, "why": why}}
    pp = product_patch(product, mask)
    rp, inv = render_patch(render, lr)
    gain = light.get("fabric_gain", light["gain"])
    rl = relight(rp, gain) if light["ok"] else rp.astype(np.float32)
    if light["ok"]:
        pp = visible_reference(pp, gain)
    corners = np.float32([[0, 0], [PW, 0], [PW, PH], [0, PH]]) @ inv[:, :2].T + inv[:, 2]
    whole = _box(corners, render.shape, 0)
    out = {}
    candidates = _palette(rl)
    a, b = _merge(_palette(pp)), _merge(candidates)
    main = a[0]
    cand = [c for c in b if c[1] > .18] or b[:1]
    # When bright fabric clips, the lit and shaded folds can form distinct
    # clusters. Keep substantial highlights available even after merging.
    if max(gain) > 1.1:
        cand.extend(c for c in candidates if c[1] > .18)
    near = min(cand, key=lambda c: _de(main[0], c[0], 2))
    # A white background on a printed shirt can saturate completely. If a
    # darker coloured ink is visible in both, also test its nearest colour.
    source = "Main fabric"
    if max(gain) > 1.1 and main[0][0] > 85:
        inks = [c for c in a[1:] if c[1] >= .05 and c[0][0] < 65 and np.linalg.norm(c[0][1:]) > 15]
        visible = [c for c in b if c[1] >= .045 and c[0][0] < 70]
        if inks and visible:
            ink = max(inks, key=lambda c: c[1])
            match = min(visible, key=lambda c: _de(ink[0], c[0], 2))
            if _de(ink[0], match[0], 2) > _de(main[0], near[0], 2):
                main, near, source = ink, match, "Print"
    tohex = lambda lab: _hex(cv2.cvtColor(np.float32(lab)[None, None], cv2.COLOR_LAB2RGB)[0, 0] * 255)
    if light["ok"]:
        out["colour"] = {"value": _de(main[0], near[0], 2), "unit": "ΔE", "source": source, "from": tohex(main[0]), "to": tohex(near[0]), "mark": whole}
    else:
        out["colour"] = {"value": None, "why": f"Lighting could not be separated from garment colour: {light['why']}."}
    ep, er = (float(np.sqrt((_detail(x) ** 2).sum(-1).mean())) for x in (pp, rl))
    if ep < 3.2:                                     # plain product: only ask whether a pattern appeared
        # fine detail only, so folds do not count; the busiest tenth, so a small logo still does
        mid = np.s_[PH // 10:-PH // 10, PW // 5:-PW // 5]          # clear of arms, waist and background
        fine = [float(np.percentile(np.linalg.norm(_detail(x, 4)[mid], axis=-1), 92)) for x in (pp, rl)]
        out["pattern"] = {"value": max(0., fine[1] - fine[0]), "unit": "pts", "kind": "plain", "mark": whole}
        return out
    score, tp, core = _match(pp, rl)
    P = _detail(pp)
    is_fine = float((cv2.GaussianBlur(P, (0, 0), 2.2) ** 2).sum() / (P**2).sum()) < .3
    if is_fine:            # thin repeats cannot be lined up thread by thread, so compare their rhythm instead
        score = max(score, _rhythm(P, _detail(rl)))
    kept = er / ep
    # the worst of: structure mismatch, contrast loss
    value = max(1 - score, (1 - kept) * .9 if kept < 1 else 0) * 100
    # mark the block where the two differ most
    diff = cv2.blur(np.sqrt(((tp - core) ** 2).sum(-1)), (34, 34))
    _, _, _, (x, y) = cv2.minMaxLoc(diff)
    pts = np.float32([[x + 16 + dx, y + 16 + dy] for dx in (-24, 24) for dy in (-24, 24)]) @ inv[:, :2].T + inv[:, 2]
    out["pattern"] = {"value": value, "unit": "%", "kind": "fine" if is_fine else "patterned", "similarity": round(score, 3), "contrast_kept": round(kept, 3), "mark": _box(pts, render.shape, 0)}
    return out


# ---------- verdict ----------

def measure(photo: np.ndarray, product: np.ndarray, render: np.ndarray) -> tuple[dict, dict]:
    h, w = photo.shape[:2]
    rh, rw = render.shape[:2]
    lp = detect(photo)
    if (rh, rw) != (h, w):
        render = cv2.resize(render, (w, h), interpolation=cv2.INTER_AREA)
    frame = framing.estimate(photo, render, lp) if abs(w * rh / (h * rw) - 1) <= .03 else None
    if frame is None:
        why = "The framing changed or there was too little detail to align the images."
        return ({k: {"value": None, "why": why} for k in CHECKS},
                {"ok": False, "gain": [1., 1., 1.], "why": why, "framing": None})
    aligned = framing.align(render, frame)
    lr = detect(aligned)
    light = lighting(photo, aligned, lp, lr)
    light["framing"] = frame
    metrics = {**check_you(photo, aligned, lp, lr, light), **check_garment(product, aligned, lr, light),
               "outfit": check_outfit(photo, aligned, lp, lr, light)}
    for metric in metrics.values():
        if metric.get("mark"):
            metric["mark"] = framing.render_mark(metric["mark"], render.shape, frame)
    return metrics, light


def load_thresholds() -> dict[str, list[float]]:
    return json.loads(THRESHOLDS.read_text())["limits"]


def _say(check: str, m: dict, outcome: str) -> str:
    v = m["value"]
    if check in ("waist", "hips"):
        return f"The visible outline at the {check} is {v:.1f}% {'narrower' if m['signed'] < 0 else 'wider'}. Clothing can change this outline."
    if check == "arms":
        return f"The gap between your {m['part']} is {v:.1f}% {'smaller' if m['signed'] < 0 else 'larger'}."
    if check == "body":
        d = "narrower" if m["signed"] < 0 else "wider"
        if m["ruler"] == "torso":
            return f"Shoulders are {v:.1f}% {d} for the same torso length."
        return f"Shoulders and arms span {v:.1f}% {'less' if m['signed'] < 0 else 'more'} width than in your photo."
    if check == "face":
        return f"Face is {v:.1f}% {'narrower' if m['signed'] < 0 else 'wider'} for its height."
    if check == "skin":
        word = "lighter" if m["signed"] > 0 else "darker"
        return f"Skin is ΔE {v:.1f} from the original" + (f", {word} after correcting for room light." if outcome != "matches" else " after correcting for room light.")
    if check == "pose":
        return f"The {m['part']} moved by {v:.0f}°."
    if check == "outfit":
        return f"The clothes on your {m['part']} are ΔE {v:.1f} from your photo" + (", although you only tried on a top." if outcome != "matches" else ".")
    if check == "colour":
        return f"{m.get('source', 'Main fabric')} colour is ΔE {v:.1f} from the product photo."
    if m["kind"] == "plain":
        return "Plain in both images." if outcome == "matches" else "A pattern appeared on a plain garment."
    if m["contrast_kept"] < .6:
        return f"Only {m['contrast_kept'] * 100:.0f}% of the pattern's contrast survived."
    if m["kind"] == "fine":
        return f"Fine pattern's spacing and direction match the product photo {m['similarity'] * 100:.0f}%."
    return f"Pattern lines up {m['similarity'] * 100:.0f}% with the product photo."


def judge(metrics: dict, light: dict, limits: dict, loose: bool = False) -> Receipt:
    ds = []
    for name in CHECKS:
        m = dict(metrics[name])
        v = m.pop("value")
        if m.pop("skip", False):
            continue
        if v is None:
            ds.append(Decision("unsure", name, reason=m["why"]))
            continue
        key = f"pattern_{m['kind']}" if m.get("kind") in ("plain", "fine") else "body_torso" if m.get("ruler") == "torso" else name
        if name in ("waist", "hips") and m["signed"] > 0:
            key += "_wide"
        lo, hi = limits[key]
        out: Outcome = "matches" if v <= lo else "changed" if v >= hi else "unsure"
        reason = _say(name, {**m, "value": v}, out)
        if name in ("waist", "hips") and out == "changed" and (loose or m["signed"] > 0):
            out = "unsure"
            reason += " Loose fabric or a different cut could explain the difference."
        elif name == "body" and out == "changed" and loose:
            out = "unsure"
            reason += " Loose clothing can cause this, so it is not counted as a changed body."
        elif out == "unsure":
            reason += " That is more than normal variation, but too small to call."
        mark = m.pop("mark", None)
        ds.append(Decision(out, name, round(float(v), 2), m.pop("unit"), (lo, hi), reason, m, mark if out != "matches" else None))
    by = {d.check: d for d in ds}
    # Arms held closer also make the outline narrower. If an upper arm moved and the shoulder joints
    # do not back up the change, it is not called a changed body.
    body = by["body"]
    if body.outcome == by["pose"].outcome == "changed" and "upper" in by["pose"].data["part"] and body.data["ruler"] == "photo":
        if body.data["by_joints"] * body.data["signed"] <= 0 or abs(body.data["by_joints"]) < .25 * abs(body.data["signed"]):
            body.outcome = "unsure"
            body.reason += " An upper arm moved too, which could explain it."
    outs = [d.outcome for d in ds]
    total: Outcome = "changed" if "changed" in outs else "unsure" if "unsure" in outs else "matches"
    return Receipt(total, ds, light)


def check(photo, product, render, loose: bool = False, limits: dict | None = None) -> Receipt:
    m, light = measure(photo, product, render)
    return judge(m, light, limits or load_thresholds(), loose)
