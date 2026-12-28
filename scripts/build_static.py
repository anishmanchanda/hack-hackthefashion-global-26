#!/usr/bin/env python3
"""Freeze the public recordings and measured synthetic test cases for file:// replay."""
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["MIRROR_DB"] = ":memory:"
os.environ.pop("CLOTHSY_API_KEY", None)
from mirror import images, server, evaluation
from mirror.checks import judge, THRESHOLDS
from mirror.people import draw_person
from mirror.garments import product_photo
from mirror.simulator import render_sample

OUT = ROOT / "dist"


def build():
    (OUT / "images").mkdir(parents=True, exist_ok=True)
    for name in ("style.css", "app.js", "icon.svg"):
        shutil.copyfile(ROOT / "web" / name, OUT / name)

    def save(name, img, ai=False):
        path = "images/" + name + ".jpg"
        raw = images.jpeg(img)
        (OUT / path).write_bytes(images.labelled(raw) if ai else raw)
        return path

    cfg = server.config()
    data = dict(cfg=cfg, saved=[], evaluation=server.evaluation(), cases={})
    for i, entry in enumerate(sorted(cfg["saved"], key=lambda r: r["id"] != "ana_breton_0")):
        ask = server.Ask(person=entry["person"], garment=entry["garment"], saved_id=entry["id"], source="saved")
        t, photo, product = server.do_tryon(ask, None)
        a = t.attempts[0]
        data["saved"].append(dict(recording=entry, source="saved", status=t.status, chosen=0,
            attempts=[dict(url=save(f"saved-{i}", a.image, True), receipt=a.receipt.to_dict())],
            photo=save("sample-" + ask.person, photo), product=save("top-" + ask.garment, product)))

    measured = json.loads((THRESHOLDS.parent / "measurements.json").read_text())["test"]
    for i, row in enumerate(measured):
        c = evaluation.case(row["id"])
        rec = judge(row["metrics"], row["light"], cfg["limits"], row["loose"])
        status = {"matches": "shown", "unsure": "caution", "changed": "held"}[rec.outcome]
        render = render_sample(c["person"], c["garment"], c["seed"], c["fault"], c["amount"])
        data["cases"][row["id"]] = dict(source="test", fault=c["fault"], status=status, chosen=0,
            attempts=[dict(url=save(f"render-{i}", render), receipt=rec.to_dict())],
            photo=save(c["person"].id, draw_person(c["person"])), product=save(f"product-{i}", product_photo(c["garment"])))
    (OUT / "results.js").write_text("window.MIRROR_REPLAY=" + json.dumps(data, allow_nan=False, separators=(",", ":")) + ";\n")
    (OUT / "index.html").write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Honest Mirror · Saved replay</title><link rel="icon" href="icon.svg"><link rel="stylesheet" href="style.css"></head>
<body><div class="banner"><strong>Replay of saved results</strong> · Open the full app with <code>./run.sh</code>. No key or server needed here.</div>
<header class="top"><a class="brand" href="#try">Honest Mirror</a>
<nav aria-label="Main"><a href="#try">Saved Clothsy results</a><a href="#tests">Test results</a><a href="#about">How it works</a></nav></header>
<main><section id="try" class="page"><div class="intro"><h1>What did the try-on change?</h1>
<p>Real Clothsy requests on drawn people. No real photos were tested. Select a separate request to see its title, image and receipt.</p></div>
<div class="examples"><select id="record" aria-label="Separate saved requests"></select></div><div id="result" class="result"></div></section>
<section id="tests" class="page" hidden><div class="intro"><h1>Saved simulator tests</h1><p id="tests-lead"></p></div><div id="tests-out"></div></section>
<section id="about" class="page prose" hidden></section></main>
<dialog id="case"><button class="close" aria-label="Close">×</button><div id="case-out" class="result"></div></dialog>
<script src="results.js"></script><script src="app.js"></script></body></html>""")
    print(f"Wrote {len(data['saved'])} saved requests and {len(data['cases'])} test cases to dist/")


if __name__ == "__main__":
    build()
