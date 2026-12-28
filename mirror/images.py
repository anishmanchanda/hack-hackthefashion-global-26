"""Decoding, limits and JPEG output."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MAX_UPLOAD = 12 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 50_000_000


def load(data: bytes, max_side: int = 1000, min_side: int = 160) -> np.ndarray:
    """Bytes to upright RGB. Re-encoding later drops EXIF, including location."""
    if len(data) > MAX_UPLOAD:
        raise ValueError("The image is larger than 12 MB.")
    try:
        im = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"])
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, (238, 238, 236, 255)), im)
        im = im.convert("RGB")
    except Exception as e:
        raise ValueError("That file is not a readable JPEG, PNG or WebP image.") from e
    im.thumbnail((max_side, max_side), Image.LANCZOS)
    if min(im.size) < min_side:
        raise ValueError(f"The image is too small. Its short side needs at least {min_side} pixels.")
    return np.asarray(im).copy()


AI_LABEL = b"http://ns.adobe.com/xap/1.0/\0" + (Path(__file__).parent / "ai_label.xmp").read_bytes()


def labelled(jpg: bytes) -> bytes:
    """Clothsy marks every render as AI-generated in the file. Re-encoding drops that mark, and its terms say to keep it: put the same block back."""
    if b"trainedalgorithmicmedia" in jpg.lower():
        return jpg
    return jpg[:2] + b"\xff\xe1" + (len(AI_LABEL) + 2).to_bytes(2, "big") + AI_LABEL + jpg[2:]


def jpeg(img: np.ndarray, quality: int = 92) -> bytes:
    b = io.BytesIO()
    Image.fromarray(img).save(b, "JPEG", quality=quality)
    return b.getvalue()
