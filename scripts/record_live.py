#!/usr/bin/env python3
"""Make real Clothsy renders and save them for judge mode. Uses quota, so it asks first.

  python scripts/record_live.py --people ana ben --garments sun-print breton --repeats 2

Only the drawn sample people are sent. Repeats show Clothsy's own render-to-render variation: compare the
printed numbers with the limits before trusting the checks on real output.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mirror import images  # noqa: E402
from mirror.checks import judge, load_thresholds, measure  # noqa: E402
from mirror.clothsy import ClothsyClient, ClothsyError, top_title  # noqa: E402
from mirror.garments import BY_ID as GARMENTS, product_photo  # noqa: E402
from mirror.people import BY_ID as PEOPLE, draw_person  # noqa: E402

DEFAULT = Path(__file__).resolve().parent.parent / "data" / "saved"


def main(argv=None, client=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--people", nargs="+", default=["ana"], choices=list(PEOPLE))
    a.add_argument("--garments", nargs="+", default=["sun-print"], choices=list(GARMENTS))
    a.add_argument("--repeats", type=int, default=1)
    a.add_argument("--out", type=Path, default=DEFAULT)
    a.add_argument("--yes", action="store_true", help="skip the question")
    a = a.parse_args(argv)
    client = client or ClothsyClient()
    if not client.configured:
        print("Set CLOTHSY_API_KEY first (see .env.example).")
        return 2
    n = len(a.people) * len(a.garments) * a.repeats
    if not a.yes and input(f"This makes {n} Clothsy renders. Type yes to continue: ").strip().lower() != "yes":
        return 1
    a.out.mkdir(parents=True, exist_ok=True)
    f = a.out / "index.json"
    index = json.loads(f.read_text()) if f.exists() else []
    limits, failed = load_thresholds(), 0
    for p in a.people:
        for g in a.garments:
            title = top_title(GARMENTS[g].name)
            photo, product = draw_person(PEOPLE[p]), product_photo(GARMENTS[g])
            for _ in range(a.repeats):
                try:
                    raw = client.try_on(images.jpeg(photo, 95), images.jpeg(product, 95), title)
                    img = images.load(raw, max_side=1600)
                except (ClothsyError, ValueError) as e:
                    print(f"{p} {g}: failed: {e}")
                    failed += 1
                    continue
                k = sum(e["person"] == p and e["garment"] == g for e in index)
                name = f"{p}_{g}_{k}.jpg"
                (a.out / name).write_bytes(raw)                      # as downloaded, so the AI label inside survives
                index.append({"id": name[:-4], "person": p, "garment": g, "file": name, "title": title, "recorded": datetime.date.today().isoformat()})
                f.write_text(json.dumps(index, indent=1) + "\n")
                m, light = measure(photo, product, img)
                r = judge(m, light, limits, PEOPLE[p].loose or GARMENTS[g].loose)
                print(f"{name[:-4]}: {r.outcome}  " + "  ".join(f"{d.check} {d.value}" for d in r.decisions))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
