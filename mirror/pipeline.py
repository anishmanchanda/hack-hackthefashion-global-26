"""Render, check, retry once, then show the better render or hold it back."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .checks import Receipt, check

MAX_ATTEMPTS = 2


@dataclass
class Attempt:
    image: np.ndarray
    receipt: Receipt


@dataclass
class TryOn:
    status: str                 # shown | caution | held
    chosen: int
    attempts: list[Attempt]
    retry_error: str = ""


def run(photo: np.ndarray, product: np.ndarray, make: Callable[[int], np.ndarray], loose: bool = False, limits: dict | None = None) -> TryOn:
    """`make(n)` returns the render for attempt n (0-based). Only a 'changed' result is retried."""
    tries: list[Attempt] = []
    err = ""
    for n in range(MAX_ATTEMPTS):
        try:
            img = make(n)
        except Exception as e:
            if not tries:
                raise
            err = str(e)        # the first render still stands, with its own verdict
            break
        tries.append(Attempt(img, check(photo, product, img, loose, limits)))
        if tries[-1].receipt.outcome != "changed":
            break
    best = min(range(len(tries)), key=lambda i: tries[i].receipt.score)
    status = {"matches": "shown", "unsure": "caution", "changed": "held"}[tries[best].receipt.outcome]
    return TryOn(status, best, tries, err)
