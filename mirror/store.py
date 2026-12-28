"""Images live in memory for one session. Only measurements go to SQLite."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
TTL = 30 * 60
MAX_IMAGES = 60


@dataclass
class Session:
    id: str
    seen: float
    images: dict[str, np.ndarray] = field(default_factory=dict)
    meta: dict[str, dict] = field(default_factory=dict)
    thumbnails: dict[str, np.ndarray] = field(default_factory=dict)


class Sessions:
    def __init__(self, ttl: float = TTL):
        self.ttl, self._s, self._lock = ttl, {}, threading.Lock()

    def sweep(self) -> None:
        now = time.monotonic()
        with self._lock:
            for k in [k for k, s in self._s.items() if now - s.seen > self.ttl]:
                del self._s[k]

    def get(self, sid: str | None) -> Session | None:
        self.sweep()
        with self._lock:
            s = self._s.get(sid or "")
            if s:
                s.seen = time.monotonic()
            return s

    def new(self) -> Session:
        s = Session(secrets.token_urlsafe(24), time.monotonic())
        with self._lock:
            if len(self._s) >= 200:                       # bound memory: drop the least recently used
                del self._s[min(self._s, key=lambda k: self._s[k].seen)]
            self._s[s.id] = s
        return s

    def end(self, sid: str | None) -> int:
        with self._lock:
            s = self._s.pop(sid or "", None)
        return len(s.images) if s else 0

    @staticmethod
    def put(s: Session, img: np.ndarray, **meta) -> str:
        while len(s.images) >= MAX_IMAGES:
            k = next(iter(s.images))
            s.images.pop(k), s.meta.pop(k, None)
        k = secrets.token_urlsafe(9)
        s.images[k], s.meta[k] = img, meta
        return k


class Runs:
    """No image, file name, address or session id is stored."""

    def __init__(self, path: Path | None = None):
        path = path or Path(os.environ.get("MIRROR_DB") or ROOT / "var" / "runs.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        try:
            self.db = sqlite3.connect(path, check_same_thread=False)
        except sqlite3.OperationalError:
            # Restricted local demos can lack SQLite's parent-directory access.
            # Never allow a live credit budget to reset on restart.
            if os.environ.get("CLOTHSY_API_KEY"):
                raise
            self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, day TEXT, source TEXT, garment TEXT, status TEXT, attempts INTEGER, measures TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS live_calls (day TEXT PRIMARY KEY, n INTEGER)")
        self.db.commit()

    def add(self, source: str, garment: str, status: str, attempts: int, measures: dict) -> None:
        with self._lock:
            self.db.execute("INSERT INTO runs (day, source, garment, status, attempts, measures) VALUES (date('now'),?,?,?,?,?)",
                            (source, garment, status, attempts, json.dumps(measures)))
            self.db.commit()

    def counts(self) -> dict:
        with self._lock:
            return {f"{a}/{b}": n for a, b, n in self.db.execute("SELECT source, status, COUNT(*) FROM runs GROUP BY 1, 2")}

    def take_live(self, cap: int) -> bool:
        """Count one live call against today's cap. False when the cap is reached."""
        with self._lock:
            self.db.execute("INSERT OR IGNORE INTO live_calls VALUES (date('now'), 0)")
            ok = self.db.execute("UPDATE live_calls SET n = n + 1 WHERE day = date('now') AND n < ?", (cap,)).rowcount == 1
            self.db.commit()
            return ok
