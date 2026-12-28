"""Drives a real Chromium page over the DevTools protocol, with no browser driver to download.

Uses an installed Chrome or Chromium, with a DOM-only fallback on restricted machines.
"""
import base64
import itertools
import json
import os
import shutil
from ports import free_port
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent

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
        try:
            page = next(t for t in json.loads(wait_http(f"http://127.0.0.1:{port}/json/list", self.proc, 10)) if t["type"] == "page")
            self.ws = connect(page["webSocketDebuggerUrl"], max_size=None, origin=f"http://127.0.0.1:{port}")
            self.n, self.errors = itertools.count(1), []
            for d in ("Page", "Runtime", "Log"):
                self.call(d + ".enable")
        except Exception as e:
            # A browser that starts and then drops the connection is as unusable as one that never starts.
            self.proc.kill()
            shutil.rmtree(self.tmp, ignore_errors=True)
            raise OSError(f"Chromium unavailable: {e}") from e

    def _start(self):
        names = [os.environ.get("BROWSER_BIN"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "google-chrome", "chromium", "chromium-browser"]
        for b in filter(None, (shutil.which(n) for n in names if n)):
            port = free_port(8)
            p = subprocess.Popen([b, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={self.tmp}/profile", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-first-run", "--remote-allow-origins=*",
                                  *(["--no-sandbox"] if sys.platform == "linux" else []), "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if wait_http(f"http://127.0.0.1:{port}/json/version", p, 12):
                return p, port, Path(b).name
            p.terminate()
        raise OSError("Chromium unavailable")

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

class DOM(Browser):
    name = "Happy DOM (functional checks only, no layout engine)"

    def __init__(self):
        cache = ROOT / ".cache"
        if not (cache / "dom/node_modules/happy-dom/lib/index.js").exists():
            subprocess.run(["npm", "install", "--prefix", str(cache / "dom"), "--cache", str(cache / "npm"),
                            "--ignore-scripts", "--no-audit", "--no-fund", "--no-save", "happy-dom@20.0.11"], check=True)
        self.proc = subprocess.Popen(["node", "--preserve-symlinks", "--preserve-symlinks-main", "tests/dom.mjs"],
                                     cwd=ROOT, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.errors = []

    def js(self, code, url=None):
        print(json.dumps(dict(code=code, url=url)), file=self.proc.stdin, flush=True)
        data = json.loads(self.proc.stdout.readline())
        self.errors = data["errors"]
        if "error" in data:
            raise RuntimeError(data["error"])
        return data.get("value")

    def goto(self, url):
        self.js(None, url)

    def size(self, w, h, mobile=False):
        pass

    def close(self):
        self.proc.terminate()
        self.proc.wait(10)
