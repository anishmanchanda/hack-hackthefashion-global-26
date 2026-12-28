"""Local-only recalibration and evaluation of separately reviewed Clothsy images.

Run with a private manifest as described in README. No upload or modification
of the demo thresholds. Never emit image paths, subject identifiers or photos.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mirror import evaluation, images
from mirror.checks import judge, measure


def study(path):
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise ValueError("Expected a list of reviews.")
    subjects = {}
    for row in rows:
        if not all(row.get(key) is True for key in ("adult", "consent", "clothsy", "reviewed")):
            raise ValueError("Confirm adult, consent, Clothsy provenance and independent review for each row.")
        group, label, subject = row["split"], row["label"], row["subject"]
        if not subject or subjects.setdefault(subject, group) != group:
            raise ValueError("Use distinct subjects for calibration and testing.")
        if group not in ("cal", "test") or label not in ("faithful", "fault") or (group == "cal" and label != "faithful"):
            raise ValueError("Calibration requires faithful images. Test labels must be faithful or fault.")
        if type(row.get("loose")) is not bool:
            raise ValueError("Specify whether either top is loose.")

    cal, test, originals, seen = [], [], {}, set()
    for row in rows:
        photo, product, render = [images.load((path.parent / row[key]).read_bytes(), max_side=size)
                                  for key, size in (("photo", 1000), ("product", 1000), ("render", 1600))]
        original = hashlib.sha256(photo.tobytes()).digest()
        output = hashlib.sha256(render.tobytes()).digest()
        if originals.setdefault(original, row["split"]) != row["split"] or output in seen:
            raise ValueError("Repeated render or an original shared between splits.")
        seen.add(output)
        metrics, light = measure(photo, product, render)
        if row["split"] == "cal":
            if any(m["value"] is None for k, m in metrics.items() if k != "arms"):
                raise ValueError("Incomplete calibration image. Check alignment, background and visible outlines.")
            cal.append({"metrics": metrics, "loose": row["loose"]})
        else:
            test.append((metrics, light, row["loose"], row["label"]))
    if not cal or {r[3] for r in test} != {"faithful", "fault"}:
        raise ValueError("Include calibration images and both faithful and faulty test cases.")
    limits = evaluation.thresholds(cal)
    counts = {label: dict(matches=0, unsure=0, changed=0) for label in ("faithful", "fault")}
    for metrics, light, loose, label in test:
        counts[label][judge(metrics, light, limits, loose).outcome] += 1
    return {"calibration": len(cal), "test": len(test), "limits": limits, "outcomes": counts,
            "misses": counts["fault"]["matches"], "false_alarms": counts["faithful"]["changed"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(study(args.manifest), indent=2))
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error("Check the manifest and local images." if not isinstance(exc, ValueError) else str(exc))
