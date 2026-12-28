"""Local try-on simulator. It is NOT Clothsy: it pastes a garment on a photo and can be told
to make specific mistakes, so the checks can be tested against changes that are known."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .garments import CX, GH, GW, HALF, TOP, Garment, fabric
from .landmarks import Landmarks, detect
from .people import H, SS, W, Person, draw_person, joints, top_mask

# name -> (plain label, which check should notice, mild..strong magnitude)
FAULTS = {
    "narrow_shoulders": ("Narrows the shoulders", "body", (.08, .18)),
    "slim_face": ("Slims the face", "face", (.08, .18)),
    "lighten_skin": ("Lightens the skin", "skin", (.14, .34)),
    "darken_skin": ("Darkens the skin", "skin", (.14, .30)),
    "move_arm": ("Moves an arm", "pose", (16, 34)),
    "shift_colour": ("Shifts the garment colour", "colour", (.35, 1.0)),
    "lose_print": ("Loses the pattern or print", "pattern", (.75, 1.0)),
    "garble_print": ("Garbles the pattern or print", "pattern", (6, 12)),
    "invent_print": ("Adds a print that is not there", "pattern", (.35, 1.0)),
    "drop_trousers": ("Removes the trousers", "outfit", (.5, 1.0)),          # seen in real Clothsy renders
    "cropped_narrow": ("Narrows the shoulders and crops the image", "body", (.08, .18)),
    "bright_shift": ("Shifts the garment colour and brightens the image", "colour", (.35, 1.0)),
    "narrow_waist": ("Narrows the waist outline", "waist", (.14, .30)),
    "narrow_hips": ("Narrows the hip outline", "hips", (.14, .30)),
}
NEEDS_PLAIN = {"invent_print"}
NEEDS_PATTERN = {"lose_print", "garble_print"}


@dataclass
class Body:
    """What the simulator needs to know to dress someone."""
    mask: np.ndarray            # where the new top goes, 0..1
    origin: np.ndarray          # neck point
    down: np.ndarray            # unit vector neck -> hips
    scale: float                # product px -> photo px
    joints: dict[str, np.ndarray]


def body_of_person(p: Person, loose: bool) -> Body:
    ease = 16 if (loose or p.loose) else 3
    m = cv2.resize(top_mask(p, ease), (W, H), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    J = {k: np.array(v) for k, v in joints(p).items()}
    return Body(m, np.array([W / 2, 186.]), np.array([0., 1.]), p.shoulder * 1.08 / HALF, J)


def body_of_photo(img: np.ndarray, lm: Landmarks, loose: bool) -> Body:
    """Rough body outline from detected joints, for uploaded photos."""
    if not lm.ok("l_sh", "r_sh", "l_hip", "r_hip", "l_el", "r_el"):
        raise ValueError("Shoulders, elbows and hips must all be visible.")
    J = lm.pose
    sm, hm = (J["l_sh"] + J["r_sh"]) / 2, (J["l_hip"] + J["r_hip"]) / 2
    d = (hm - sm) / max(np.linalg.norm(hm - sm), 1)
    sw, L = np.linalg.norm(J["l_sh"] - J["r_sh"]) / 2, np.linalg.norm(hm - sm)
    x = J["l_sh"] - J["r_sh"]; x = x / max(np.linalg.norm(x), 1)
    e = 1.12 if loose else 1.0
    at = lambda u, v: sm + x * u * sw + d * v * L
    m = np.zeros(img.shape[:2], np.uint8)
    pts = [at(.38, -.13), at(0, -.02), at(-.38, -.13), at(-1.12, -.05), at(-1.12 * e, .25), at(-.98 * e, .6), at(-1.02 * e, 1.1), at(1.02 * e, 1.1), at(.98 * e, .6), at(1.12 * e, .25), at(1.12, -.05)]
    cv2.fillPoly(m, [np.int32(pts)], 255)
    for s in "lr":
        a, b = J[f"{s}_sh"], J[f"{s}_el"]
        cv2.line(m, tuple(np.int32(a)), tuple(np.int32(a + (b - a) * .55)), 255, max(2, int(sw * .5 * e)))
    m = cv2.GaussianBlur(m, (0, 0), max(1., sw * .05)).astype(np.float32) / 255
    m = np.clip((m - .35) / .3, 0, 1)
    return Body(m, sm - d * .06 * L, d, sw * 1.3 / HALF, dict(J))


def dress(img: np.ndarray, body: Body, cloth: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    c, s = body.down[1] * body.scale, -body.down[0] * body.scale
    M = np.float32([[c, -s, 0], [s, c, 0]])
    M[:, 2] = body.origin - M[:, :2] @ np.array([CX, TOP + 2])
    h, w = img.shape[:2]
    tex = cv2.warpAffine(cloth, M, (w, h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    k = body.scale / .7
    d = cv2.distanceTransform((body.mask > .5).astype(np.uint8), cv2.DIST_L2, 5)
    shade = .78 + .22 * np.sin(np.clip(d / (22 * k), 0, 1) * np.pi / 2)
    folds = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 9 * k, sigmaY=22 * k)
    shade = shade * (1 + .035 * folds / (folds.std() + 1e-6))
    m = body.mask[..., None]
    return img * (1 - m) + tex * shade[..., None] * m


def _warp(img, dx, dy=None):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(img.astype(np.float32), xx + dx.astype(np.float32), yy + (0 if dy is None else dy.astype(np.float32)), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _squeeze(img, cx, y0, y1, reach, amount, soft):
    """Pull pixels toward x=cx by `amount` between y0 and y1, fading out by 1.7x reach."""
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sig = lambda z: 1 / (1 + np.exp(-np.clip(z, -40, 40)))
    v = sig((yy - y0) / soft) * sig((y1 - yy) / soft)
    u = np.abs(xx - cx) / reach
    fade = np.clip((2.0 - u) / 1.0, 0, 1)
    return _warp(img, (xx - cx) * (1 / (1 - amount) - 1) * v * fade)


def skin_mask(img: np.ndarray, lm: Landmarks) -> np.ndarray:
    """Pixels that look like this person's cheeks, inside the person outline."""
    lab = cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    f = lm.face
    c = np.concatenate([lab[int(f[i][1]) - 3:int(f[i][1]) + 4, int(f[i][0]) - 3:int(f[i][0]) + 4].reshape(-1, 3) for i in (50, 280, 151)])
    d = (lab - np.median(c, 0)) / np.array([34, 9, 11])
    m = (np.sqrt((d**2).sum(-1)) < 1.6).astype(np.float32)
    if lm.person is not None:
        m *= lm.person > .3
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5)))
    hull = np.zeros(m.shape, np.float32)
    cv2.fillConvexPoly(hull, cv2.convexHull(np.int32(f)), 1)
    return cv2.GaussianBlur(np.maximum(m, hull * .92), (0, 0), 2.2)


def make_cloth(cloth: np.ndarray, fault: str | None, amount: float, rng) -> np.ndarray:
    if fault == "shift_colour":
        lab = cv2.cvtColor(cloth.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
        a = rng.uniform(0, 2 * np.pi)
        lab += np.float32([rng.choice([-1, 1]) * 13, 24 * np.cos(a), 24 * np.sin(a)]) * amount
        return np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB) * 255, 0, 255).astype(np.uint8)
    if fault == "lose_print":
        flat = cv2.medianBlur(cloth, 5).reshape(-1, 3)
        vals, n = np.unique(flat // 6, axis=0, return_counts=True)
        near = (flat // 6 == vals[n.argmax()]).all(1)
        base = np.median(flat[near], 0)
        return (cloth * (1 - amount) + base * amount).astype(np.uint8)
    if fault == "garble_print":
        n = lambda: cv2.GaussianBlur(rng.normal(0, 1, cloth.shape[:2]).astype(np.float32), (0, 0), 9)
        a, b = n(), n()
        return np.clip(cv2.GaussianBlur(_warp(cloth, a / a.std() * amount, b / b.std() * amount), (0, 0), amount / 4), 0, 255).astype(np.uint8)
    if fault == "invent_print":
        base = np.median(cloth.reshape(-1, 3), 0)
        tone = (245, 240, 228) if base.mean() < 150 else (40, 44, 60)
        art = fabric(Garment("x", "x", tuple(int(v) for v in base), rng.choice(["sun", "wave", "leaf"]), tone, tone))
        return (cloth * (1 - amount) + art * amount).astype(np.uint8)
    return cloth


def damage(img: np.ndarray, lm: Landmarks, fault: str | None, amount: float) -> np.ndarray:
    J, f = lm.pose, lm.face
    if fault in ("narrow_waist", "narrow_hips"):
        sh, hip = [(J["l_"+k] + J["r_"+k]) / 2 for k in ("sh", "hip")]
        length = hip[1] - sh[1]
        cx, cy = sh + (.62 if fault == "narrow_waist" else 1.) * (hip - sh)
        yy, xx = np.indices(img.shape[:2], dtype=np.float32)
        # Local deformation fades to zero before the forearms on a frontal pose.
        taper = np.clip((.47 - np.abs(xx-cx) / length) / .16, 0, 1)
        v = np.exp(-.5 * ((yy-cy) / (.105 * length))**2)
        return _warp(img, (xx-cx) * taper * v * amount / (1-amount))
    if fault == "narrow_shoulders":
        sm = (J["l_sh"] + J["r_sh"]) / 2
        L = np.linalg.norm(J["l_hip"] - J["l_sh"])
        chin = f[152][1] if f is not None else sm[1] - .3 * L
        return _squeeze(img, sm[0], (chin + sm[1]) / 2, sm[1] + L * 1.15, np.linalg.norm(J["l_sh"] - J["r_sh"]) * .95, amount, L * .035)
    if fault == "slim_face" and f is not None:
        lo, hi = f.min(0), f.max(0)
        return _squeeze(img, (lo[0] + hi[0]) / 2, lo[1] - 6, hi[1] + 4, (hi[0] - lo[0]) / 2 * 1.2, amount, 5)
    if fault in ("lighten_skin", "darken_skin") and f is not None:
        m = skin_mask(img, lm)[..., None]
        if fault == "lighten_skin":
            return img * (1 - m) + (img + (np.float32([250, 236, 226]) - img) * amount) * m
        return img * (1 - m * amount)
    if fault == "move_arm":
        e, w = J["l_el"], J["l_wr"]
        tip = w + (w - e) * .35
        h, wd = img.shape[:2]
        yy, xx = np.mgrid[0:h, 0:wd].astype(np.float32)
        ab = tip - e
        t = np.clip(((xx - e[0]) * ab[0] + (yy - e[1]) * ab[1]) / (ab @ ab), 0, 1.15)
        k = np.linalg.norm(ab) / 116
        t2 = np.clip((yy - e[1]) / ab[1], 0, 1.05) if abs(ab[1]) > 1 else t
        sx = amount * k * t2                                    # sideways push grows toward the hand
        cx = e[0] + ab[0] * t2 + sx
        fall = np.exp(-(np.clip(np.abs(xx - cx) - 22 * k, 0, None) / (14 * k)) ** 2)
        return _warp(img, -sx * fall)
    if fault == "drop_trousers" and f is not None and lm.person is not None:
        hip, sh = (J["l_hip"][1] + J["r_hip"][1]) / 2, (J["l_sh"][1] + J["r_sh"][1]) / 2
        y = np.arange(img.shape[0], dtype=np.float32)[:, None]
        m = cv2.GaussianBlur((lm.person > .5).astype(np.float32), (0, 0), 1.2) * np.clip((y - hip - .15 * (hip - sh)) / 6, 0, 1) * np.clip((J["l_an"][1] - 8 - y) / 6, 0, 1)
        skin = np.median([img[int(f[i][1]), int(f[i][0])] for i in (50, 280, 151)], 0)
        return img + (skin - img) * (m * amount)[..., None]
    return img


def natural_variation(img: np.ndarray, rng: np.random.Generator, level: float = 1.0) -> np.ndarray:
    """What a faithful render may still do: relight, wobble by a pixel or so, recompress."""
    h, w = img.shape[:2]
    g = (1 + rng.normal(0, .045 * level)) * (1 + rng.normal(0, .014 * level, 3))
    lin = (np.clip(img, 0, 255) / 255) ** 2.2 * g
    out = np.clip(lin, 0, 1) ** (1 / 2.2) * 255
    n = lambda: cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), w / 14)
    a, b = n(), n()
    s = w / W * level
    out = _warp(out, a / a.std() * .8 * s + rng.normal(0, 1.2) * s, b / b.std() * .8 * s + rng.normal(0, 1.2) * s)
    out = cv2.GaussianBlur(out, (0, 0), rng.uniform(.3, .75))
    out = np.clip(out + rng.normal(0, 1.5, out.shape), 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", out[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(80, 96))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)[..., ::-1].copy()


def spread(product: np.ndarray) -> np.ndarray:
    """Turn an uploaded product photo into cloth by filling the background from the nearest garment pixel."""
    from .checks import product_mask
    m = product_mask(product)
    if m is None:
        raise ValueError("The garment could not be separated from the background of the product photo.")
    ys, xs = np.nonzero(m)
    crop, cm = product[ys.min():ys.max() + 1, xs.min():xs.max() + 1], m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    cm = cv2.erode(cm.astype(np.uint8), np.ones((5, 5)))
    _, lab = cv2.distanceTransformWithLabels(1 - cm, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    lut = np.zeros((lab.max() + 1, 3), np.uint8)
    lut[lab[cm > 0]] = crop[cm > 0]
    full = lut[lab]
    # place it where a catalogue garment sits
    x0, x1, y0, y1 = 32, 388, TOP - 6, 362
    M = cv2.getAffineTransform(np.float32([[0, 0], [crop.shape[1], 0], [0, crop.shape[0]]]), np.float32([[x0, y0], [x1, y0], [x0, y1]]))
    return cv2.warpAffine(full, M, (GW, GH), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)


def vary_view(img, kind, amount, direction=1):
    """Apply a camera or exposure change to a finished image."""
    if kind == "bright":
        return np.clip(img.astype(np.float32) * (1 + amount), 0, 255).astype(np.uint8)
    h, w = img.shape[:2]
    if kind == "crop":
        x, y = round(w * amount), round(h * amount)
        return cv2.resize(img[y:-y, x:-x], (w, h), interpolation=cv2.INTER_CUBIC)
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 0, 1 + amount if kind == "zoom" else 1.)
    if kind == "shift":
        matrix[:, 2] += np.array([w, -h]) * amount * direction
    return cv2.warpAffine(img, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)


def render(photo: np.ndarray, cloth: np.ndarray, body: Body, seed: int, fault: str | None = None,
           amount: float | None = None, level: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if fault and amount is None:
        lo, hi = FAULTS[fault][2]
        amount = lo + (hi - lo) * .75
    combined = fault
    fault = {"cropped_narrow": "narrow_shoulders", "bright_shift": "shift_colour"}.get(fault, fault)
    out = dress(photo.astype(np.float32), body, make_cloth(cloth, fault, amount or 0, rng), rng)
    if fault and FAULTS[fault][1] in ("body", "face", "skin", "pose", "outfit", "waist", "hips"):
        out = damage(out, detect(photo), fault, amount)
    result = natural_variation(out, rng, level)
    if combined == "cropped_narrow":
        return vary_view(result, "crop", rng.uniform(.01, .05))
    if combined == "bright_shift":
        return vary_view(result, "bright", .12)
    return result


def render_sample(p: Person, g: Garment, seed: int, fault: str | None = None, amount: float | None = None, level: float = 1.0) -> np.ndarray:
    return render(draw_person(p), fabric(g), body_of_person(p, g.loose), seed, fault, amount, level)
