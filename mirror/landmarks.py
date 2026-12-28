"""Pose and face landmarks from MediaPipe's published TFLite models, run directly on CPU.

The MediaPipe Python runtime wants a GPU context on macOS and pulls in hundreds of MB, so
this module does the pre/post-processing itself: detector -> rotated crop -> landmark model.
"""
from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(__file__).resolve().parent.parent / "models"
POSE = {"nose": 0, "l_eye": 2, "r_eye": 5, "l_ear": 7, "r_ear": 8, "l_sh": 11, "r_sh": 12, "l_el": 13, "r_el": 14,
        "l_wr": 15, "r_wr": 16, "l_hip": 23, "r_hip": 24, "l_kn": 25, "r_kn": 26, "l_an": 27, "r_an": 28}

MIRROR = {i: POSE[("r" if n[0] == "l" else "l") + n[1:]] if n[1] == "_" else i for n, i in POSE.items()}


@dataclass
class Landmarks:
    pose: dict[str, np.ndarray] = field(default_factory=dict)   # name -> (x, y) in pixels
    vis: dict[str, float] = field(default_factory=dict)
    face: np.ndarray | None = None                              # (468, 2) pixels
    person: np.ndarray | None = None                            # soft person mask 0..1, full size

    def ok(self, *names: str, min_vis: float = 0.5) -> bool:
        return all(n in self.pose and self.vis[n] >= min_vis for n in names)


def _anchors(size: int, strides: list[int]) -> np.ndarray:
    out, i = [], 0
    while i < len(strides):
        s, n = strides[i], 0
        while i < len(strides) and strides[i] == s:
            n, i = n + 2, i + 1
        g = int(np.ceil(size / s))
        yy, xx = np.mgrid[0:g, 0:g]
        out.append(np.repeat(np.stack([(xx + .5) / g, (yy + .5) / g], -1).reshape(-1, 2), n, axis=0))
    return np.concatenate(out).astype(np.float32)


def _sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -50, 50)))


class _Net:
    def __init__(self, name: str):
        from ai_edge_litert.interpreter import Interpreter
        self.i = Interpreter(str(MODELS / name), num_threads=int(os.environ.get("MIRROR_THREADS") or 2))
        self.i.allocate_tensors()
        self.inp = self.i.get_input_details()[0]["index"]
        self.out = [d["index"] for d in self.i.get_output_details()]

    def __call__(self, x: np.ndarray) -> list[np.ndarray]:
        self.i.set_tensor(self.inp, x[None].astype(np.float32))
        self.i.invoke()
        return [self.i.get_tensor(k)[0].copy() for k in self.out]


def _letterbox(img, size, lo, hi):
    h, w = img.shape[:2]
    s = size / max(h, w)
    M = np.float32([[s, 0, (size - w * s) / 2], [0, s, (size - h * s) / 2]])
    x = cv2.warpAffine(img, M, (size, size), flags=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    return x.astype(np.float32) / 255 * (hi - lo) + lo, cv2.invertAffineTransform(M)


def _apply(M, pts):
    return pts @ M[:, :2].T + M[:, 2]


def _roi(center, half, angle, size):
    """Affine taking the rotated square ROI to a size x size crop, and its inverse."""
    c, s = np.cos(angle), np.sin(angle)
    ux, uy = np.array([c, s]) * half, np.array([-s, c]) * half
    src = np.float32([center - ux - uy, center + ux - uy, center - ux + uy])
    M = cv2.getAffineTransform(src, np.float32([[0, 0], [size, 0], [0, size]]))
    return M, cv2.invertAffineTransform(M)


class Detector:
    def __init__(self):
        self.pd, self.pl = _Net("pose_detection.tflite"), _Net("pose_landmark_full.tflite")
        self.fd, self.fl = _Net("face_detection_short_range.tflite"), _Net("face_landmark.tflite")
        self.pa, self.fa = _anchors(224, [8, 16, 32, 32, 32]), _anchors(128, [8, 16, 16, 16])

    @staticmethod
    def _best(raw, score, anchors, size, thr):
        """Weighted average of the boxes that agree with the strongest one."""
        p = _sigmoid(score[:, 0])
        k = int(p.argmax())
        if p[k] < thr:
            return None
        pts = raw[:, :].reshape(len(raw), -1, 2) / size
        ctr = pts[:, :1] + anchors[:, None]
        kps = pts[:, 2:] + anchors[:, None]
        near = (p > thr) & (np.linalg.norm(ctr[:, 0] - ctr[k, 0], axis=1) < .25 * np.abs(pts[k, 1]).max())
        w = p[near][:, None, None]
        kp = (kps[near] * w).sum(0) / w.sum() * size
        c = (ctr[near] * w).sum(0)[0] / w.sum() * size
        return c, np.abs((pts[near, 1] * w[:, 0]).sum(0) / w.sum()) * size, kp

    def _pose(self, img, out: Landmarks) -> None:
        x, inv = _letterbox(img, 224, -1, 1)
        det = self._best(*self.pd(x), self.pa, 224, .5)
        if det is None:
            return
        kp = _apply(inv, det[2])
        c, tip = kp[0], kp[1]
        acc, seg = [], None
        # Pass 0 re-centres the crop from the model's own alignment points. The others look at slightly
        # different crops, one mirrored, and are averaged: it cuts landmark jitter between renders.
        for k, (zoom, turn, flip) in enumerate([(1, 0, 0), (1, 0, 0), (1.06, .05, 0), (.95, -.05, 0), (1, 0, 1), (1.06, -.05, 1), (.95, .05, 1)]):
            half = np.linalg.norm(tip - c) * 1.25 * zoom
            if half < 8:
                return
            ang = np.pi / 2 - np.arctan2(-(tip[1] - c[1]), tip[0] - c[0]) + turn
            M, Minv = _roi(c, half, ang, 256)
            crop = cv2.warpAffine(img, M, (256, 256), flags=cv2.INTER_LINEAR)
            lm, flag, sg, *_ = self.pl((crop[:, ::-1] if flip else crop).astype(np.float32) / 255)
            if float(np.ravel(flag)[0]) < .5:
                return
            lm = lm.reshape(39, 5)
            if flip:
                lm[:, 0] = 255 - lm[:, 0]
                lm[list(POSE.values())] = lm[[MIRROR[i] for i in POSE.values()]]
            pts = _apply(Minv, lm[:, :2])
            if k == 0:
                c, tip = pts[33], pts[34]
                continue
            if k == 1:
                seg, segM = sg, Minv
            acc.append(np.concatenate([pts[:33], lm[:33, 3:4]], 1))
        mean = np.mean(acc, 0)
        for n, i in POSE.items():
            out.pose[n] = mean[i, :2]
            out.vis[n] = float(_sigmoid(mean[i, 2]))
        out.person = cv2.warpAffine(_sigmoid(seg[..., 0]).astype(np.float32), segM, (img.shape[1], img.shape[0]), flags=cv2.INTER_LINEAR)

    def _face(self, img, out: Landmarks) -> None:
        h, w = img.shape[:2]
        x0 = y0 = 0
        crop = img
        if out.pose:  # full-length photo: look for the face near the pose's head
            c = out.pose["nose"]
            r = max(np.linalg.norm(out.pose["l_sh"] - out.pose["r_sh"]) * .95, 48)
            x0, y0 = int(max(0, c[0] - r)), int(max(0, c[1] - r))
            crop = img[y0:int(min(h, c[1] + r)), x0:int(min(w, c[0] + r))]
            if min(crop.shape[:2]) < 24:
                return
        x, inv = _letterbox(crop, 128, -1, 1)
        det = self._best(*self.fd(x), self.fa, 128, .5)
        if det is None:
            return
        off = np.array([x0, y0])
        kp = _apply(inv, det[2]) + off
        c = _apply(inv, det[0][None])[0] + off
        half = det[1].max() * abs(inv[0, 0]) * .75
        ang = np.arctan2(kp[1][1] - kp[0][1], kp[1][0] - kp[0][0])
        acc = []
        for zoom, turn in ((1, 0), (1, 0), (1.05, .04), (.95, -.04)):
            M, Minv = _roi(c, half * zoom, ang + turn, 192)
            pts, score = self.fl(cv2.warpAffine(img, M, (192, 192)).astype(np.float32) / 255)
            if float(np.ravel(score)[0]) < .5:
                return
            f = _apply(Minv, pts.reshape(468, 3)[:, :2])
            if zoom == 1:
                lo, hi = f.min(0), f.max(0)
                c, half = (lo + hi) / 2, (hi - lo).max() * .75
                ang = np.arctan2(*(f[263] - f[33])[::-1])
            acc.append(f)
        f = np.mean(acc[1:], 0)
        out.face = f

    def __call__(self, img: np.ndarray) -> Landmarks:
        out = Landmarks()
        self._pose(img, out)
        self._face(img, out)
        return out


_local = threading.local()
_seen: OrderedDict[bytes, Landmarks] = OrderedDict()     # the same photo is checked again on every retry
_lock = threading.Lock()


def detect(img: np.ndarray) -> Landmarks:
    """RGB uint8 in, landmarks out. One interpreter set per thread; the last few results are kept."""
    key = hashlib.blake2b(np.ascontiguousarray(img), digest_size=16, person=str(img.shape).encode()[:16]).digest()
    with _lock:
        if key in _seen:
            _seen.move_to_end(key)
            return _seen[key]
    if not hasattr(_local, "d"):
        _local.d = Detector()
    out = _local.d(img)
    with _lock:
        _seen[key] = out
        while len(_seen) > 24:
            _seen.popitem(last=False)
    return out


def forget() -> None:
    """Drop cached landmarks, called when a session's images are deleted."""
    with _lock:
        _seen.clear()
