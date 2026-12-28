"""Register the render using regions outside the garment, without fitting body width."""
import cv2
import numpy as np


def estimate(photo, render, lp):
    """Fit render_xy = scale * photo_xy + shift from reversible corner tracks.

    Only a uniform scale is allowed. An independent horizontal stretch could
    absorb exactly the narrowing we want to detect.
    """
    h, w = photo.shape[:2]
    if lp.person is None or not lp.ok("l_sh", "r_sh", "l_hip", "r_hip"):
        return None
    sh, hip = [np.mean([lp.pose[s + k][1] for s in ("l_", "r_")]) for k in ("sh", "hip")]
    radius = max(4, int(.045 * w))
    outside = cv2.dilate((lp.person > .1).astype(np.uint8), np.ones((radius, radius), np.uint8)) == 0
    y = np.arange(h)[:, None]
    stable = outside | (y < sh - .23 * (hip - sh)) | (y > hip + .42 * (hip - sh))
    a, b = [cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) for img in (photo, render)]
    pts = cv2.goodFeaturesToTrack(a, 240, .003, max(5, w / 70), mask=stable.astype(np.uint8))
    if pts is None or len(pts) < 8:
        return None
    opts = dict(winSize=(23, 23), maxLevel=4)
    dest, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None, **opts)
    back, reverse, _ = cv2.calcOpticalFlowPyrLK(b, a, dest, None, **opts)
    tol = max(3., .006 * h)
    good = (ok & reverse).ravel().astype(bool) & (np.linalg.norm((back - pts)[:, 0], axis=1) < tol / 2)
    p, q = pts[good, 0].astype(float), dest[good, 0].astype(float)
    if len(p) < 8:
        return None
    # Seek consensus among pairs far enough apart to estimate scale reliably.
    i, j = np.triu_indices(len(p), 1)
    dist = np.linalg.norm(p[i] - p[j], axis=1)
    far = dist > .38 * h
    if not far.any():
        return None
    scale = np.median(np.linalg.norm(q[i[far]] - q[j[far]], axis=1) / dist[far])
    shift = np.median(q - scale * p, axis=0)
    for _ in range(3):
        keep = np.linalg.norm(q - (p * scale + shift), axis=1) < tol
        x, z = p[keep], q[keep]
        if len(x) < max(8, .55 * len(p)) or np.ptp(x[:, 1]) < .38 * h:
            return None
        dx = x - x.mean(0)
        scale = float((dx * (z - z.mean(0))).sum() / (dx * dx).sum())
        shift = z.mean(0) - x.mean(0) * scale
    offset = shift + (scale - 1) * np.array([w, h]) / 2
    if not .82 <= scale <= 1.2 or (np.abs(offset) > .12 * np.array([w, h])).any():
        return None
    return dict(scale=scale, shift=shift.tolist(), inliers=len(x), tracked=len(p))


def align(render, frame):
    h, w = render.shape[:2]
    s, (x, y) = frame["scale"], frame["shift"]
    matrix = np.float32([[s, 0, x], [0, s, y]])
    return cv2.warpAffine(render, matrix, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def render_mark(box, shape, frame):
    """Move a normalised mark back to the original render shown by the slider."""
    h, w = shape[:2]
    x, y, dx, dy = box
    corners = np.array([[x, y], [x + dx, y + dy]])
    lo, hi = np.clip(frame["scale"] * corners + np.array(frame["shift"]) / [w, h], 0, 1)
    return [round(float(v), 4) for v in (*lo, *(hi - lo))]
