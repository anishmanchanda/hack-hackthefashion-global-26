"""Clothsy try-on client: upload both images, start the try-on, poll until it is done.
Contract: https://clothsyai.fabricvton.com/docs/api
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from urllib.parse import urlparse

import httpx

MAX_BYTES = 15 * 1024 * 1024
TRY_AGAIN = (429, 500, 502, 503)


class ClothsyError(RuntimeError):
    pass


def top_title(name: str = "") -> str:
    """Specify the garment type. Two repeats with longer titles do not establish causation."""
    return f"{name} T-shirt (top only)" if name else "Top only"


def _json(r: httpx.Response) -> dict:
    try:
        got = r.json()
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


class StartBudget:
    """At most `size` starts in any `window` seconds. Each start books a seat, and a seat opens again `window` seconds later. Size 0 means no limit."""

    def __init__(self, size: int, window: float = 60.0) -> None:
        self.window = window
        self._opens = [0.0] * size                              # when each seat is next free
        self._lock = threading.Lock()

    def book(self) -> float:
        """Take a seat and return 0, or return the seconds until one opens."""
        if not self._opens:
            return 0.0
        now = time.monotonic()
        with self._lock:
            seat = min(range(len(self._opens)), key=self._opens.__getitem__)
            wait = self._opens[seat] - now
            if wait > 0:
                return wait
            self._opens[seat] = now + self.window
            return 0.0


class ClothsyClient:
    def __init__(self, env: dict | None = None, transport: httpx.BaseTransport | None = None):
        e = {k: v for k, v in (os.environ if env is None else env).items() if v != ""}
        self.key = e.get("CLOTHSY_API_KEY", "")
        self.url = e.get("CLOTHSY_API_URL", "https://api.clothsyai.fabricvton.com").rstrip("/") + "/api/v1"
        self.timeout = float(e.get("CLOTHSY_TIMEOUT_S", "120"))
        self.poll_every = float(e.get("CLOTHSY_POLL_EVERY_S", "2.5"))
        self.backoff = float(e.get("CLOTHSY_BACKOFF_S", "1"))
        self.starts = StartBudget(int(e.get("CLOTHSY_RPM", "10")))         # Clothsy allows 12 new try-ons a minute
        self.http = httpx.Client(timeout=httpx.Timeout(30, connect=10), transport=transport, trust_env=bool(self.key and not self.url.startswith("http://127.0.0.1:")))

    @property
    def configured(self) -> bool:
        return bool(self.key)

    def _send(self, method: str, path: str, deadline: float, headers: dict | None = None, **kw) -> dict:
        """One API call. The docs name the replies worth repeating (TRY_AGAIN) and the pauses between tries: 1 s, then 2 s."""
        why = ""
        for pause in (1, 2, None):
            asked = None
            try:
                r = self.http.request(method, self.url + path, headers={"Authorization": f"Bearer {self.key}", **(headers or {})}, **kw)
            except httpx.TransportError as e:
                why = type(e).__name__
            else:
                reply = _json(r)
                if r.is_success:
                    return reply
                why = f"{reply.get('error') or 'Clothsy refused the request.'} ({reply.get('code') or f'HTTP {r.status_code}'})"
                if r.status_code not in TRY_AGAIN:
                    raise ClothsyError(why)
                asked = r.headers.get("Retry-After", "")
            if pause is None:
                break
            delay = float(asked) if asked and asked.isdigit() else pause * self.backoff
            if time.monotonic() + delay > deadline:
                raise ClothsyError(f"Clothsy took too long. Last reply: {why}")
            time.sleep(delay)
        raise ClothsyError(f"Clothsy did not answer in 3 attempts. Last reply: {why}")

    def _upload(self, jpeg: bytes, deadline: float) -> str:
        got = self._send("POST", "/images", deadline, files={"file": ("image.jpg", jpeg, "image/jpeg")}).get("id")
        if not isinstance(got, str):
            raise ClothsyError("Clothsy returned no image id.")
        return got

    def _fetch(self, url) -> bytes:
        """Download the result. Its link is public, so the key does not go along."""
        if not isinstance(url, str) or urlparse(url).scheme != "https" and not url.startswith(self.url.removesuffix("/api/v1") + "/"):
            raise ClothsyError("Clothsy returned no usable result link.")
        try:
            r = self.http.get(url)
        except httpx.TransportError as e:
            raise ClothsyError(f"The result image could not be downloaded: {type(e).__name__}") from e
        if r.status_code != 200:
            raise ClothsyError(f"The result image could not be downloaded: HTTP {r.status_code}")
        if len(r.content) > MAX_BYTES:
            raise ClothsyError("The result image is too large.")
        return r.content

    def try_on(self, person_jpeg: bytes, garment_jpeg: bytes, title: str = "") -> bytes:
        """Callers have confirmed that the person is an adult who agreed; Clothsy requires `consent` to say so."""
        if not self.configured:
            raise ClothsyError("No Clothsy key is set.")
        deadline = time.monotonic() + self.timeout
        body = {"personImageId": self._upload(person_jpeg, deadline), "garmentImageId": self._upload(garment_jpeg, deadline), "consent": True}
        if title:
            body["title"] = title[:120]
        while (wait := self.starts.book()) > 0:
            if time.monotonic() + wait > deadline:
                raise ClothsyError("Clothsy took too long: too many try-ons were waiting to start.")
            time.sleep(wait)
        # One key per try-on: a repeated request returns the same try-on instead of paying for a second.
        data = self._send("POST", "/tryons", deadline, {"Idempotency-Key": str(uuid.uuid4())}, json=body)
        job = data.get("id")
        if not isinstance(job, str) or not job.replace("-", "").isalnum():
            raise ClothsyError("Clothsy returned no try-on id.")
        while data.get("status") == "pending":
            if time.monotonic() + self.poll_every > deadline:
                raise ClothsyError("Clothsy took too long.")
            time.sleep(self.poll_every)
            data = self._send("GET", f"/tryons/{job}", deadline)
        if data.get("status") != "success":
            raise ClothsyError(f"Clothsy could not make this try-on: {data.get('error') or 'no reason given'}")
        return self._fetch(data.get("resultUrl"))
