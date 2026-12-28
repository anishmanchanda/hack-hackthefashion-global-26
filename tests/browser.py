"""Drives a real Chromium page over the DevTools protocol, with no browser driver to download.

Uses an installed Chrome or Chromium. If none starts, it installs Qt WebEngine (also Chromium) from PyPI
into .cache/ui-browser.
"""
import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
QT = r'''
import os, sys
os.environ.update(QTWEBENGINE_DISABLE_SANDBOX="1", QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--single-process --no-zygote --in-process-gpu --disable-gpu --no-sandbox --enable-features=NetworkServiceInProcess2 --remote-debugging-port=" + sys.argv[1])
from PySide6.QtCore import QUrl
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication
a = QApplication(sys.argv); v = QWebEngineView(); v.resize(1360, 900); v.setUrl(QUrl("about:blank")); v.show(); a.exec()
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url, proc, seconds):
    end = time.time() + seconds
    while time.time() < end and proc.poll() is None:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.read()
        except OSError:
            time.sleep(.2)
    return None


class Browser:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="mirror-ui-")
        self.proc, port, self.name = self._start()
        page = next(t for t in json.loads(wait_http(f"http://127.0.0.1:{port}/json/list", self.proc, 10)) if t["type"] == "page")
        self.ws = connect(page["webSocketDebuggerUrl"], max_size=None, origin=f"http://127.0.0.1:{port}")
        self.n, self.errors = itertools.count(1), []
        for d in ("Page", "Runtime", "Log"):
            self.call(d + ".enable")

    def _start(self):
        names = [os.environ.get("BROWSER_BIN"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "google-chrome", "chromium", "chromium-browser"]
        for b in filter(None, (shutil.which(n) for n in names if n)):
            port = free_port()
            p = subprocess.Popen([b, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={self.tmp}/profile", "--no-first-run", "--remote-allow-origins=*",
                                  *(["--no-sandbox"] if sys.platform == "linux" else []), "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if wait_http(f"http://127.0.0.1:{port}/json/version", p, 12):
                return p, port, Path(b).name
            p.terminate()
        venv = ROOT / ".cache" / "ui-browser"
        py = venv / "bin" / "python"
        if not (venv / "ok").exists():
            print("No Chrome could be started. Installing Qt WebEngine from PyPI (large, once only)...", flush=True)
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
            subprocess.run([str(py), "-m", "pip", "install", "-q", "PySide6-Essentials==6.11.*", "PySide6-Addons==6.11.*"], check=True)
            (venv / "ok").touch()
        port, script = free_port(), Path(self.tmp) / "qt.py"
        script.write_text(QT)
        p = subprocess.Popen([str(py), str(script), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_http(f"http://127.0.0.1:{port}/json/version", p, 40):
            raise SystemExit("No browser could be started, so the page was not tested.")
        return p, port, "Qt WebEngine"

    def call(self, method, **params):
        i = next(self.n)
        self.ws.send(json.dumps({"id": i, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv(timeout=60))
            if m.get("method") == "Runtime.exceptionThrown":
                self.errors.append(m["params"]["exceptionDetails"].get("exception", {}).get("description", "error"))
            if m.get("method") == "Log.entryAdded" and m["params"]["entry"]["level"] == "error":
                self.errors.append(m["params"]["entry"]["text"])
            if m.get("id") == i:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m["result"]

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", code))
        return r["result"].get("value")

    def until(self, code, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if v := self.js(f"!!({code})"):
                return v
            time.sleep(.1)
        raise AssertionError(f"Timed out waiting for: {code}\nErrors: {self.errors}\nPage says: {self.js('document.querySelector(`main`).innerText')[-900:]}")

    def goto(self, url):
        self.call("Page.navigate", url=url)
        self.until("document.readyState === 'complete' && location.href !== 'about:blank'")

    def size(self, w, h, mobile=False):
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)

    def shot(self, path, full=False):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(base64.b64decode(self.call("Page.captureScreenshot", format="png", captureBeyondViewport=full)["data"]))

    def close(self):
        self.ws.close()
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)
