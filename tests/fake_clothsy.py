"""A localhost stand-in that follows Clothsy's documented API. It returns simulator renders."""
import json
import threading
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ports import ports
from mirror import images
from mirror.garments import BY_ID as G
from mirror.people import BY_ID as P
from mirror.simulator import render_sample


class Fake:
    """`fail` lists HTTP codes for the first requests that start a try-on; `mode` picks how a try-on ends."""

    def __init__(self, mode="ok", fail=(), faults=()):
        self.mode, self.fail, self.faults = mode, list(fail), list(faults)
        self.calls, self.uploads, self.bodies, self.keys, self.auth, self.download_auth, self.polls = 0, [], [], [], [], [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def send(self, code, body, kind="application/json", **h):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in {"Content-Type": kind, "Content-Length": len(body), **h}.items():
                    self.send_header(k.replace("_", "-"), str(v))
                self.end_headers(); self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.auth.append(self.headers.get("Authorization"))
                if self.path == "/api/v1/images":
                    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body)
                    part, = msg.iter_parts()
                    assert part.get_param("name", header="content-disposition") == "file"
                    outer.uploads.append(part.get_payload(decode=True))
                    return self.send(201, {"id": f"img_{len(outer.uploads) - 1}"})
                assert self.path == "/api/v1/tryons"
                outer.keys.append(self.headers["Idempotency-Key"])
                if outer.fail:
                    return self.send(outer.fail.pop(0), {"error": "Refused.", "code": "SOME_CODE"}, Retry_After=0)
                outer.bodies.append(json.loads(body))
                fault = outer.faults[outer.calls] if outer.calls < len(outer.faults) else None
                outer.calls += 1
                outer.polls = 0
                outer.img = images.jpeg(render_sample(P["ana"], G["sun-print"], 40 + outer.calls, fault))
                self.send(202, {"id": "job-1", "status": "pending", "pollUrl": "/api/v1/tryons/job-1"})

            def do_GET(self):
                if self.path == "/api/v1/tryons/job-1":
                    outer.polls += 1
                    if outer.polls < 3 or outer.mode == "slow":
                        return self.send(200, {"id": "job-1", "status": "pending", "resultUrl": None})
                    if outer.mode == "failed":
                        return self.send(200, {"id": "job-1", "status": "failed", "resultUrl": None, "error": "Please use a clear photo."})
                    return self.send(200, {"id": "job-1", "status": "success",
                                           "resultUrl": "http://example.invalid/x.jpg" if outer.mode == "http" else outer.url + "/i/out.jpg"})
                outer.download_auth.append(self.headers.get("Authorization"))
                self.send(200, outer.img, "image/jpeg")

        for port in ports(3):
            try:
                self.srv = ThreadingHTTPServer(("127.0.0.1", port), H)
                break
            except OSError:
                continue
        else:
            raise RuntimeError("No available port for fake Clothsy")
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def __enter__(self): return self
    def __exit__(self, *a): self.srv.shutdown(); self.srv.server_close()
