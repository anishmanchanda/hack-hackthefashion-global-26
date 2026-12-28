#!/usr/bin/env python3
"""Set thresholds on the calibration group, then score the separate test group.

  python scripts/evaluate.py             render and measure all cases again (a few minutes)
  python scripts/evaluate.py --saved     recompute limits and rates from the saved measurements
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402

from mirror import evaluation as E  # noqa: E402
from mirror.checks import THRESHOLDS, judge, measure  # noqa: E402

OUT = THRESHOLDS.parent


def run(cid):
    c = E.case(cid)
    m, light = measure(*E.images(c))
    return {"id": cid, "view": c["view"], "fault": c["fault"], "strength": None if c["strength"] is None else round(c["strength"], 3), "loose": c["loose"],
            "person": c["person"].id, "garment": c["garment"].name, "metrics": m, "light": light}


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return round(float(o), 4) if isinstance(o, float) or hasattr(o, "dtype") else o


def compute(cal, test):
    limits = E.thresholds(cal)
    for r in test:
        rec = judge(r["metrics"], r["light"], limits, r["loose"])
        r["outcome"], r["outcomes"] = rec.outcome, {d.check: d.outcome for d in rec.decisions}
    return limits, E.tally(test)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--saved", action="store_true")
    a.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    a.add_argument("--shard", nargs=3, metavar=("I", "N", "FILE"), help=argparse.SUPPRESS)
    a = a.parse_args()
    ids = E.ids("cal") + E.ids("test")
    if a.shard:                          # child process: every case of its share of the people, one CPU thread
        cv2.setNumThreads(1)
        i, n, f = int(a.shard[0]), int(a.shard[1]), a.shard[2]
        Path(f).write_text(json.dumps([clean(run(c)) for c in ids if zlib.crc32(E.case(c)["person"].id.encode()) % n == i]))
        return
    OUT.mkdir(parents=True, exist_ok=True)
    if a.saved:
        d = json.loads((OUT / "measurements.json").read_text())
        cal, test = d["calibration"], d["test"]
    else:
        t = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            files = [f"{tmp}/{i}.json" for i in range(a.workers)]
            kids = [subprocess.Popen([sys.executable, __file__, "--shard", str(i), str(a.workers), f], env={**os.environ, "MIRROR_THREADS": "1"}) for i, f in enumerate(files)]
            if any([k.wait() for k in kids]):
                sys.exit("A worker failed.")
            found = {r["id"]: r for f in files for r in json.loads(Path(f).read_text())}
        rows = [found[c] for c in ids]
        cal, test = rows[:E.N_CALIBRATION], rows[E.N_CALIBRATION:]
        (OUT / "measurements.json").write_text(json.dumps({"calibration": cal, "test": test}, separators=(",", ":")))
        print(f"measured {len(rows)} renders in {time.time() - t:.0f} s")
    limits, res = compute(cal, test)
    THRESHOLDS.write_text(json.dumps({"limits": limits, "from": f"{len(cal)} faithful simulated renders", "margin": E.MARGIN, "floors": E.FLOORS}, indent=1) + "\n")
    cases = [{k: r[k] for k in ("id", "view", "fault", "strength", "garment", "outcome", "outcomes")} for r in test]
    (OUT / "evaluation.json").write_text(json.dumps({**res, "seeds": E.SALT, "calibration_n": len(cal), "cases": cases}, indent=1) + "\n")
    print("limits", limits)
    c, b = res["clean"], res["altered"]
    print(f"faithful: {c['n']}  matches {c['matches']}  unsure {c['unsure']}  false alarms {c['changed']}")
    print(f"altered:  {b['n']}  caught {b['changed']}  unsure {b['unsure']}  missed {b['matches']}  right reason {b['right_reason']}")
    for v in res["views"]:
        print(f"  {v['label']:<36} n {v['n']}  wrongly rejected {v['changed']}  unsure {v['unsure']}  passed {v['matches']}")
    for f in res["faults"]:
        print(f"  {f['label']:<36} n {f['n']}  caught {f['changed']:>2}  unsure {f['unsure']:>2}  missed {f['matches']:>2}  right reason {f['right_reason']:>2}")


if __name__ == "__main__":
    main()
