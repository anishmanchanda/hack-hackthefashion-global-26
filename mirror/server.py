"""HTTP API and static page."""
from __future__ import annotations

import csv
import io
import json
import os
import secrets
import threading
import time
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

import cv2
import numpy as np
from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import evaluation as ev
from . import garments as G
from . import images, pipeline
from . import people as P
from .checks import CHECKS, THRESHOLDS, check, load_thresholds, product_mask
from .clothsy import ClothsyClient, ClothsyError, StartBudget, top_title
from .landmarks import detect, forget
from .simulator import FAULTS, NEEDS_PATTERN, NEEDS_PLAIN, body_of_person, body_of_photo, render, spread
from .store import Runs, Sessions

ROOT = Path(__file__).resolve().parent.parent
SAVED = Path(os.environ.get("MIRROR_SAVED_DIR") or ROOT / "data" / "saved")
COOKIE = "mirror_session"

cv2.setNumThreads(2)
app = FastAPI(title="Honest Mirror", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
sessions, runs, clothsy = Sessions(), Runs(), ClothsyClient()
LIVE_CAP = int(os.environ.get("CLOTHSY_DAILY_CAP") or 100)
PER_MINUTE = int(os.environ.get("MIRROR_REQUESTS_PER_MINUTE") or 60)
work = threading.BoundedSemaphore(4)            # image work running at once
pool = ThreadPoolExecutor(3)
batches: dict[str, dict] = {}
_limits: dict[str, StartBudget] = {}
_limits_lock = threading.Lock()


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method in ("POST", "DELETE"):
        # The page is same-origin; refuse browser posts from anywhere else.
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
            return JSONResponse({"detail": "Cross-site request refused."}, 403)
        if int(request.headers.get("content-length") or 0) > 3 * images.MAX_UPLOAD + 10_000:
            return JSONResponse({"detail": "The upload is too large."}, 413)
        ip = request.client.host if request.client else "?"
        with _limits_lock:
            if len(_limits) > 5000:
                _limits.clear()
            lim = _limits.setdefault(ip, StartBudget(PER_MINUTE))
        if (wait := lim.book()) > 0:
            return JSONResponse({"detail": f"Too many requests. Try again in {int(wait) + 1} seconds."}, 429, {"Retry-After": str(int(wait) + 1)})
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith("/api/docs"):
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    if request.url.path.startswith("/api/") and "cache-control" not in r.headers:
        r.headers["Cache-Control"] = "no-store"
    return r


def _jpeg(img, cache=False, ai=False):
    raw = images.jpeg(img)
    return Response(images.labelled(raw) if ai else raw, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600" if cache else "no-store"})


def _session(sid: str | None, response: Response):
    s = sessions.get(sid)
    if s is None:
        s = sessions.new()
        response.set_cookie(COOKIE, s.id, httponly=True, samesite="strict", max_age=1800, secure=os.environ.get("MIRROR_HTTPS") == "1")
    return s


async def _read(f: UploadFile, **kw) -> tuple[np.ndarray, bool]:
    data = await f.read(images.MAX_UPLOAD + 1)
    try:
        return images.load(data, **kw), b"trainedalgorithmicmedia" in data.lower()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


# ---------- samples ----------

def saved_index() -> list[dict]:
    try:
        return json.loads((SAVED / "index.json").read_text())
    except FileNotFoundError:
        return []


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config")
def config():
    return {
        "live": clothsy.configured, "live_cap": LIVE_CAP, "limits": load_thresholds(),
        "people": [{"id": p.id, "label": p.label, "loose": p.loose} for p in P.PEOPLE],
        "garments": [{"id": g.id, "name": g.name, "loose": g.loose, "plain": g.pattern == "plain"} for g in G.GARMENTS],
        "faults": [{"id": k, "label": v[0], "check": v[1], "needs": "pattern" if k in NEEDS_PATTERN else "plain" if k in NEEDS_PLAIN else None} for k, v in FAULTS.items()],
        "saved": [{k: e.get(k) for k in ("id", "person", "garment", "recorded", "title", "trousers")} for e in saved_index()],
        "session_minutes": int(sessions.ttl // 60),
    }


@app.get("/img/person/{pid}.jpg")
def person_image(pid: str):
    if pid not in P.BY_ID:
        raise HTTPException(404)
    return _jpeg(P.draw_person(P.BY_ID[pid]), True)


@app.get("/img/garment/{gid}.jpg")
def garment_image(gid: str):
    if gid not in G.BY_ID:
        raise HTTPException(404)
    return _jpeg(G.product_photo(G.BY_ID[gid]), True)


# ---------- session images ----------

@app.post("/api/upload")
async def upload(response: Response, file: UploadFile = File(...), kind: Literal["person", "garment"] = Form(...), consent: bool = Form(False),
                 adult: bool = Form(False), mirror_session: Optional[str] = Cookie(None)):
    if kind == "person" and not (consent and adult):
        raise HTTPException(422, "Confirm that the person in the photo is 18 or over and has agreed to this use.")
    img, ai = await _read(file)

    def look():
        with work:
            if kind == "garment":
                return "" if product_mask(img) is not None else "The garment does not stand out from the background. Use a product photo on a plain background."
            lm = detect(img)
            if not lm.ok("l_sh", "r_sh", "l_hip", "r_hip", "l_el", "r_el"):
                return "Shoulders, elbows and hips must all be visible. Use a front-facing photo from the knees up."
            return "" if lm.face is not None else "No face was found, so face and skin could not be checked. Try a clearer, front-facing photo."
    from starlette.concurrency import run_in_threadpool
    if why := await run_in_threadpool(look):
        raise HTTPException(422, why)
    s = _session(mirror_session, response)
    k = sessions.put(s, img, kind=kind, ai=ai)
    return {"id": f"upload:{k}", "ai": ai, "url": f"/api/image/{k}.jpg"}


@app.get("/api/image/{key}.jpg")
def session_image(key: str, mirror_session: Optional[str] = Cookie(None)):
    s = sessions.get(mirror_session)
    if s is None or key not in s.images:
        raise HTTPException(404, "That image is gone. Images are deleted when a session ends.")
    return _jpeg(s.images[key], ai=s.meta[key].get("ai", False))


@app.delete("/api/session")
def end_session(response: Response, mirror_session: Optional[str] = Cookie(None)):
    for key, b in list(batches.items()):
        if b.get("owner") and b["owner"] == mirror_session:
            b["stop"] = True
            batches.pop(key, None)
    n = sessions.end(mirror_session)
    forget()
    response.delete_cookie(COOKIE)
    return {"deleted": n}


# ---------- try-on ----------

class Ask(BaseModel):
    person: str = Field(max_length=60)
    garment: str = Field(max_length=60)
    source: Literal["simulator", "live", "saved"] = "simulator"
    saved_id: Optional[str] = None
    fault: Optional[str] = None
    every_time: bool = False
    loose: bool = False
    seed: int = Field(1, ge=0, le=1_000_000)


@lru_cache(maxsize=32)
def _sample_garment(gid: str):
    return G.product_photo(G.BY_ID[gid]), G.fabric(G.BY_ID[gid])


def _resolve(ask: Ask, s):
    """Photo, product, cloth maker, loose flag."""
    def own(ref, kind):
        k = ref.split(":", 1)[1]
        if s is None or k not in s.images or s.meta[k].get("kind") != kind:
            raise HTTPException(404, "That upload is gone. Please choose it again.")
        return s.images[k]
    if ask.person.startswith("upload:"):
        photo, person = own(ask.person, "person"), None
    elif ask.person in P.BY_ID:
        person = P.BY_ID[ask.person]
        photo = P.draw_person(person)
    else:
        raise HTTPException(404, "Unknown person.")
    if ask.garment.startswith("upload:"):
        product, cloth, garment = own(ask.garment, "garment"), None, None
    elif ask.garment in G.BY_ID:
        garment = G.BY_ID[ask.garment]
        product, cloth = _sample_garment(ask.garment)
    else:
        raise HTTPException(404, "Unknown garment.")
    loose = ask.loose or bool(person and person.loose) or bool(garment and garment.loose)
    return photo, product, cloth, person, garment, loose


def live_render(photo, product, title="") -> np.ndarray:
    if not clothsy.configured:
        raise HTTPException(409, "Clothsy is not connected on this server. Use the simulator.")
    if not runs.take_live(LIVE_CAP):
        raise ClothsyError("Today's limit of live renders has been reached. The simulator still works.")
    return images.load(clothsy.try_on(images.jpeg(photo, 95), images.jpeg(product, 95), title), max_side=1600)


_kept: OrderedDict[str, tuple] = OrderedDict()


def do_tryon(ask: Ask, s, fault_for=None) -> tuple[pipeline.TryOn, np.ndarray, np.ndarray]:
    """Built-in samples always give the same answer, so theirs is kept. Uploads and live renders never are."""
    own = ask.person.startswith("upload:") or ask.garment.startswith("upload:") or ask.source == "live" or fault_for
    if own:
        return _do_tryon(ask, s, fault_for)
    key = ask.model_dump_json()
    got = _kept.get(key)
    if got is None:
        got = _kept[key] = (*_do_tryon(ask, s), ask.saved_id)
        if len(_kept) > 24:
            _kept.popitem(last=False)
    *got, ask.saved_id = got
    return tuple(got)


def _do_tryon(ask: Ask, s, fault_for=None) -> tuple[pipeline.TryOn, np.ndarray, np.ndarray]:
    photo, product, cloth, person, garment, loose = _resolve(ask, s)
    if ask.fault and ask.fault not in FAULTS:
        raise HTTPException(422, "Unknown mistake.")
    if ask.source == "simulator":
        plain = garment is not None and garment.pattern == "plain"
        if ask.fault in NEEDS_PATTERN and plain:
            raise HTTPException(422, "This garment is plain, so it has no print to lose. Pick a patterned one.")
        if ask.fault in NEEDS_PLAIN and not plain:
            raise HTTPException(422, "Pick a plain sample garment to add a print to.")
        try:
            cloth = spread(product) if cloth is None else cloth
            body = body_of_person(person, loose) if person else body_of_photo(photo, detect(photo), loose)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        fault_for = fault_for or (lambda n: ask.fault if n == 0 or ask.every_time else None)
        make = lambda n: render(photo, cloth, body, ask.seed * 10 + n, fault_for(n))
    elif ask.source == "live":
        make = lambda n: live_render(photo, product, top_title(garment.name if garment else ""))
    else:
        # Each recording is a separate request. A title change is never a retry.
        entry = next((e for e in saved_index() if e["person"] == ask.person and e["garment"] == ask.garment
                      and (ask.saved_id is None or e["id"] == ask.saved_id)), None)
        if entry is None:
            raise HTTPException(404, "There is no saved Clothsy result for this request.")
        with work:
            img = images.load((SAVED / Path(entry["file"]).name).read_bytes(), max_side=1600)
            rec = check(photo, product, img, loose)
        status = {"matches": "shown", "unsure": "caution", "changed": "held"}[rec.outcome]
        ask.saved_id = entry["id"]
        return pipeline.TryOn(status, 0, [pipeline.Attempt(img, rec)]), photo, product
    with work:
        try:
            return pipeline.run(photo, product, make, loose), photo, product
        except ClothsyError as e:
            raise HTTPException(502, str(e)) from e


def _log(ask: Ask, t: pipeline.TryOn):
    r = t.attempts[t.chosen].receipt
    runs.add(ask.source, "upload" if ask.garment.startswith("upload:") else ask.garment, t.status, len(t.attempts), {d.check: [d.outcome, d.value] for d in r.decisions})


@app.post("/api/tryon")
def tryon(ask: Ask, response: Response, mirror_session: Optional[str] = Cookie(None)):
    s = _session(mirror_session, response)
    t0 = time.perf_counter()
    t, *_ = do_tryon(ask, s)
    _log(ask, t)
    out = [{"url": f"/api/image/{sessions.put(s, a.image, kind='render', ai=ask.source in ('saved', 'live'))}.jpg", "receipt": a.receipt.to_dict()} for a in t.attempts]
    pic = lambda ref, kind: f"/api/image/{ref[7:]}.jpg" if ref.startswith("upload:") else f"/img/{kind}/{ref}.jpg"
    recording = next((e for e in saved_index() if e["id"] == ask.saved_id), None) if ask.source == "saved" else None
    return {"recording": recording, "status": t.status, "chosen": t.chosen, "attempts": out, "retry_error": t.retry_error, "source": ask.source, "every_time": ask.every_time if ask.source == "simulator" else None, "fault": ask.fault if ask.source == "simulator" else None,
            "photo": pic(ask.person, "person"), "product": pic(ask.garment, "garment"), "seconds": round(time.perf_counter() - t0, 2)}


@app.post("/api/check")
async def check_any(response: Response, photo: Optional[UploadFile] = File(None), person: Optional[str] = Form(None), product: UploadFile = File(...), result: UploadFile = File(...),
                    consent: bool = Form(False), adult: bool = Form(False), loose: bool = Form(False), mirror_session: Optional[str] = Cookie(None)):
    """Check a render made anywhere. Nothing leaves this server."""
    if not (consent and adult):
        raise HTTPException(422, "Confirm that the person in the photo is 18 or over and has agreed to this use.")
    if (photo is None) == (person is None):
        raise HTTPException(422, "Supply either a person reference or a photo.")
    if photo is not None:
        original = await _read(photo)
    elif person in P.BY_ID:
        original = (P.draw_person(P.BY_ID[person]), False)
        loose = loose or P.BY_ID[person].loose
    else:
        s = sessions.get(mirror_session)
        key = person.removeprefix("upload:")
        if not person.startswith("upload:") or not s or s.meta.get(key, {}).get("kind") != "person":
            raise HTTPException(404, "Unknown person reference.")
        original = (s.images[key], s.meta[key].get("ai", False))
    inputs = [original, await _read(product), await _read(result)]
    a, b, c = (x for x, ai in inputs)

    def go():
        with work:
            return check(a, b, c, loose)
    from starlette.concurrency import run_in_threadpool
    rec = await run_in_threadpool(go)
    s = _session(mirror_session, response)
    urls = [f"/api/image/{sessions.put(s, x, kind='check', ai=ai)}.jpg" for x, ai in inputs]
    status = {"matches": "shown", "unsure": "caution", "changed": "held"}[rec.outcome]
    return {"status": status, "chosen": 0, "attempts": [{"url": urls[2], "receipt": rec.to_dict()}], "retry_error": "", "source": "yours", "ai": [ai for _, ai in inputs], "fault": None, "photo": urls[0], "product": urls[1]}


# ---------- catalogue ----------

class BatchAsk(BaseModel):
    people: list[str] = Field(min_length=1, max_length=6)
    garments: list[str] = Field(min_length=1, max_length=12)
    source: Literal["simulator", "live"] = "simulator"
    loose: bool = False
    mistake_rate: float = Field(0, ge=0, le=1)
    seed: int = Field(1, ge=0, le=1_000_000)


def batch_fault(gid: str, pid: str, seed: int, rate: float, attempt: int) -> str | None:
    """The simulator's mistakes in a batch: seeded, so the same settings give the same table."""
    rng = np.random.default_rng(zlib.crc32(f"{gid}|{pid}|{seed}|{attempt}".encode()))
    if rng.random() >= rate:
        return None
    if gid not in G.BY_ID:
        return str(rng.choice([f for f in FAULTS if f not in NEEDS_PATTERN | NEEDS_PLAIN]))
    plain = G.BY_ID[gid].pattern == "plain"
    return str(rng.choice([f for f in FAULTS if not (f in NEEDS_PATTERN and plain) and not (f in NEEDS_PLAIN and not plain)]))


_cells: dict[str, tuple] = {}


def batch_cell(b: dict, gid: str, pid: str, ask: BatchAsk):
    if b.get("stop"):
        return
    sample = pid in P.BY_ID and gid in G.BY_ID and ask.source != "live"
    key = f"{gid}|{pid}|{ask.source}|{ask.loose}|{ask.seed}|{ask.mistake_rate}"
    if sample and key in _cells:                                # the same samples and settings always give the same cell
        cell, thumb = _cells[key]
        b["thumbs"][cell["thumb"]] = thumb
        b["cells"][f"{gid}|{pid}"] = cell
        return
    a = Ask(person=pid, garment=gid, source=ask.source, loose=ask.loose, seed=zlib.crc32(f"{gid}{pid}{ask.seed}".encode()) % 1_000_000)
    try:
        owner = sessions.get(b.get("owner"))
        t, *_ = do_tryon(a, owner, lambda n: batch_fault(gid, pid, ask.seed, ask.mistake_rate, n))
        _log(a, t)
        best = t.attempts[t.chosen]
        flags = [d for d in best.receipt.decisions if d.outcome in ("changed", "unsure")]
        cell = {"receipt": best.receipt.to_dict(), "status": t.status, "attempts": len(t.attempts), "reasons": [d.reason for d in flags], "checks": [d.check for d in flags],
                "values": {d.check: d.value for d in best.receipt.decisions}, "thumb": secrets.token_urlsafe(6)}
        im = best.image
        thumbs = owner.thumbnails if owner else b["thumbs"]
        thumbs[cell["thumb"]] = cv2.resize(im, (240, int(240 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA)
        if sample and not owner and len(_cells) < 500:
            _cells[key] = cell, thumbs[cell["thumb"]]
    except Exception as e:
        cell = {"status": "error", "attempts": 0, "reasons": [getattr(e, "detail", None) or "The render could not be made."], "checks": [], "values": {}, "thumb": None}
    b["cells"][f"{gid}|{pid}"] = cell


def advice(cells: list[dict], expected: int) -> str:
    if len(cells) < expected:
        return "running"
    st = {c["status"] for c in cells}
    return "hold" if "held" in st else "error" if "error" in st else "review" if "caution" in st else "offer"


@app.post("/api/batch")
def start_batch(ask: BatchAsk, mirror_session: Optional[str] = Cookie(None)):
    ask.people, ask.garments = list(dict.fromkeys(ask.people)), list(dict.fromkeys(ask.garments))
    s = sessions.get(mirror_session)
    private = False
    names = {}
    for kind, refs, samples in (("person", ask.people, P.BY_ID), ("garment", ask.garments, G.BY_ID)):
        for i, ref in enumerate(refs, 1):
            if ref in samples:
                names[ref] = samples[ref].label if kind == "person" else samples[ref].name
            elif ref.startswith("upload:") and s and s.meta.get(ref[7:], {}).get("kind") == kind:
                names[ref] = f"Uploaded {kind} {i}"
                private = True
            else:
                raise HTTPException(404, "Unknown sample or expired upload.")
    if ask.source == "live" and not clothsy.configured:
        raise HTTPException(409, "Clothsy is not connected on this server. Use the simulator.")
    if sum(not _done(b) for b in batches.values()) >= 3:
        raise HTTPException(429, "Three catalogue runs are already going. Try again shortly.")
    while len(batches) >= 20:
        batches.pop(next(iter(batches)))
    bid = secrets.token_urlsafe(9)
    b = batches[bid] = {"ask": ask, "owner": s.id if private else None, "names": names, "cells": {}, "thumbs": {}, "total": len(ask.people) * len(ask.garments)}
    for g in ask.garments:
        for p in ask.people:
            pool.submit(batch_cell, b, g, p, ask)
    return {"id": bid, "total": b["total"]}


def _done(b):
    return len(b["cells"]) >= b["total"]


def _batch(bid, sid):
    owner = batches.get(bid, {}).get("owner")
    if bid not in batches or (owner and (owner != sid or not sessions.get(sid))):
        raise HTTPException(404, "That run is gone. Start it again.")
    return batches[bid]


def _rows(b):
    ask = b["ask"]
    for g in ask.garments:
        cells = {p: b["cells"].get(f"{g}|{p}") for p in ask.people}
        yield g, cells, advice([c for c in cells.values() if c], len(cells))


@app.get("/api/batch/{bid}")
def batch(bid: str, mirror_session: Optional[str] = Cookie(None)):
    b = _batch(bid, mirror_session)
    return {"done": len(b["cells"]), "total": b["total"], "source": b["ask"].source, "rows": [{"garment": g, "name": b["names"][g], "cells": c, "advice": a} for g, c, a in _rows(b)]}


@app.get("/api/batch/{bid}/export.csv")
def batch_csv(bid: str, mirror_session: Optional[str] = Cookie(None)):
    b = _batch(bid, mirror_session)
    if not _done(b):
        raise HTTPException(409, "The run has not finished yet.")
    f = io.StringIO()
    w = csv.writer(f)
    names = list(CHECKS)
    w.writerow(["garment_id", "garment", "advice", "person", "result", "attempts", *[f"{n}_measure" for n in names], "reasons", "render_source"])
    for g, cells, a in _rows(b):
        for p, c in cells.items():
            w.writerow([g, b["names"][g], a, b["names"][p], c["status"], c["attempts"], *[c["values"].get(n, "") for n in names], " ".join(c["reasons"]),
                        "local simulator, not Clothsy" if b["ask"].source == "simulator" else "AI-generated try-on by Clothsy"])
    return Response(f.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="honest-mirror-catalogue.csv"'})


@app.get("/api/batch/{bid}/{thumb}.jpg")
def batch_thumb(bid: str, thumb: str, mirror_session: Optional[str] = Cookie(None)):
    b = _batch(bid, mirror_session)
    thumbs = sessions.get(mirror_session).thumbnails if b["owner"] else b["thumbs"]
    im = thumbs.get(thumb)
    if im is None:
        raise HTTPException(404)
    return _jpeg(im, cache=not b["owner"], ai=b["ask"].source == "live")


# ---------- test results ----------

@app.get("/api/evaluation")
def evaluation():
    f = THRESHOLDS.parent / "evaluation.json"
    if not f.exists():
        raise HTTPException(404, "Run scripts/evaluate.py first.")
    # Keep the saved AI requests separate from synthetic cases with known answers.
    saved, outfit = {}, {}
    for entry in saved_index():
        ask = Ask(person=entry["person"], garment=entry["garment"], source="saved", saved_id=entry["id"])
        t, *_ = do_tryon(ask, None)
        saved[entry["id"]] = t.status
        outfit[entry["id"]] = next((d.outcome for d in t.attempts[0].receipt.decisions if d.check == "outfit"), "unsure")
    return {**json.loads(f.read_text()), "limits": load_thresholds(), "saved_status": saved, "saved_outfit": outfit}


@lru_cache(maxsize=12)
def _case(cid: str):
    c = ev.case(cid)
    return c, ev.images(c)


@app.get("/api/case/{group}/{kind}/{n}")
def case(group: str, kind: str, n: int):
    """Rebuild one test case and check it again, now."""
    cid = f"{group}/{kind}/{n}"
    try:
        with work:
            c, (a, b, r) = _case(cid)
            rec = check(a, b, r, c["loose"])
    except KeyError as e:
        raise HTTPException(404, "Unknown test case.") from e
    u = f"/api/case/{cid}"
    status = {"matches": "shown", "unsure": "caution", "changed": "held"}[rec.outcome]
    return {"status": status, "chosen": 0, "attempts": [{"url": f"{u}/render.jpg", "receipt": rec.to_dict()}], "source": "test", "fault": c["fault"], "strength": c["strength"],
            "photo": f"{u}/photo.jpg", "product": f"{u}/product.jpg", "retry_error": "", "garment": c["garment"].name}


@app.get("/api/case/{group}/{kind}/{n}/{which}.jpg")
def case_image(group: str, kind: str, n: int, which: Literal["photo", "product", "render"]):
    try:
        with work:
            _, im = _case(f"{group}/{kind}/{n}")
    except KeyError as e:
        raise HTTPException(404) from e
    return _jpeg(im[("photo", "product", "render").index(which)], True)


@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=ROOT / "web"), name="web")
