"""Test cases with known answers. Each is rebuilt from its id, so anyone can open or re-run one."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .garments import GARMENTS, Garment, product_photo
from .people import PEOPLE, Person, draw_person, jitter
from .simulator import FAULTS, NEEDS_PATTERN, NEEDS_PLAIN, render_sample

N_CALIBRATION, N_CLEAN, N_PER_FAULT, N_PEOPLE = 96, 96, 24, 12
# Separate figures, garment colours and noise for each group. `dev` was used while improving the checks.
# Two earlier test groups (seeds 90001 and 260412) were each scored once, then retired because their
# results led to changes. The published numbers come from the third group, scored after the last change.
SALT = {"cal": 7001, "dev": 5501, "test": 777013}
SETS = list(FAULTS)


def _people(group: str) -> list[Person]:
    rng = np.random.default_rng(SALT[group])
    return [jitter(PEOPLE[i % len(PEOPLE)], rng, f"{group}-{i}") for i in range(N_PEOPLE)]


def _recolour(g: Garment, rng) -> Garment:
    k = lambda c: tuple(int(np.clip(v + rng.integers(-18, 19), 8, 246)) for v in c)
    size = 1.0 if g.pattern == "plain" else float(rng.uniform(.88, 1.14))
    return replace(g, color=k(g.color), accent=k(g.accent), accent2=k(g.accent2), size=size)


def case(cid: str) -> dict:
    """cid is group/kind/number, e.g. test/clean/3 or test/slim_face/11."""
    try:
        group, kind, n = cid.split("/")
        i = int(n)
        assert group in SALT and (kind == "clean" or (kind in FAULTS and group != "cal"))
        assert 0 <= i < (N_CALIBRATION if group == "cal" else N_CLEAN if kind == "clean" else N_PER_FAULT)
    except (ValueError, AssertionError) as e:
        raise KeyError(cid) from e
    k = 0 if kind == "clean" else SETS.index(kind) + 1
    rng = np.random.default_rng([SALT[group], k, i])
    p = _people(group)[(i + k) % N_PEOPLE]
    pool = [g for g in GARMENTS if (g.pattern != "plain" or kind not in NEEDS_PATTERN) and (g.pattern == "plain" or kind not in NEEDS_PLAIN)]
    g = _recolour(pool[(i * 5 + i // len(pool) + k) % len(pool)], rng)
    lo, hi = FAULTS[kind][2] if k else (0, 0)
    amount = float(rng.uniform(lo, hi)) if k else None
    return {"id": cid, "fault": kind if k else None, "amount": amount, "strength": (amount - lo) / (hi - lo) if k else None,
            "person": p, "garment": g, "seed": int(rng.integers(1 << 30)), "loose": g.loose or p.loose}


def images(c: dict):
    return draw_person(c["person"]), product_photo(c["garment"]), render_sample(c["person"], c["garment"], c["seed"], c["fault"], c["amount"])


def ids(group: str) -> list[str]:
    if group == "cal":
        return [f"cal/clean/{i}" for i in range(N_CALIBRATION)]
    return [f"test/clean/{i}" for i in range(N_CLEAN)] + [f"test/{f}/{i}" for f in FAULTS for i in range(N_PER_FAULT)]


# a change smaller than this is hard to see, whatever the noise allows
FLOORS = {"waist": 7., "hips": 7., "waist_narrow": 4.5, "hips_narrow": 4.5, "skin": 2.0, "colour": 2.5, "body": 3.0, "body_torso": 3.0, "face": 3.0, "pose": 4.0, "outfit": 6.0, "pattern": 10.0, "pattern_plain": 3.0,
          "pattern_fine": 30.0}     # thin repeats are few in the calibration group, so they get a wide floor
MARGIN = 1.25


def thresholds(rows: list[dict]) -> dict[str, list[float]]:
    """Match limit = largest value among faithful calibration renders (or the floor); changed = 25% above it."""
    def value(r, k):
        if k.split("_")[0] in ("waist", "hips"):
            m = r["metrics"][k.split("_")[0]]
            if r["loose"] or m["value"] is None or (m["signed"] < 0) != k.endswith("_narrow"):
                return None
            return m["value"]
        if k == "body_torso":
            return abs(r["metrics"]["body"].get("by_torso", 0))
        m = r["metrics"][k.split("_")[0]]
        if k.startswith("pattern") and m.get("kind") != (k.split("_") + ["patterned"])[1]:
            return None
        return m["value"]

    out = {}
    for k, floor in FLOORS.items():
        lo = max([floor] + [v for r in rows if (v := value(r, k)) is not None])
        out[k] = [round(lo, 2), round(lo * MARGIN, 2)]
    return out


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [0., 1.]
    z, p = 1.96, k / n
    d, c = 1 + z * z / n, p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0, (c - r) / d), 4), round(min(1, (c + r) / d), 4)]


def tally(rows: list[dict]) -> dict:
    """rows: test cases with `outcome` and per-check `outcomes`."""
    count = lambda rs: {"n": len(rs), **{o: sum(r["outcome"] == o for r in rs) for o in ("changed", "unsure", "matches")}}
    clean = [r for r in rows if not r["fault"]]
    bad = [r for r in rows if r["fault"]]
    faults = []
    for f, (label, chk, _) in FAULTS.items():
        rs = [r for r in bad if r["fault"] == f]
        faults.append({"fault": f, "label": label, "check": chk, **count(rs), "right_reason": sum(r["outcomes"][chk] == "changed" for r in rs),
                       "mild": count([r for r in rs if r["strength"] < .5]), "strong": count([r for r in rs if r["strength"] >= .5])})
    c, b = count(clean), count(bad)
    return {"clean": {**c, "false_alarm_ci": wilson(c["changed"], c["n"])}, "altered": {**b, "caught_ci": wilson(b["changed"], b["n"]),
            "right_reason": sum(x["right_reason"] for x in faults)}, "faults": faults}
