# Honest Mirror

A virtual try-on that checks itself before you see it. Every render is measured against your original photo and the product photo. If it changed you or the clothes, it is retried once, then shown or held back with the reason marked on the image.

![A rejected attempt with the changes marked](docs/screens/2-rejected-attempt.png)

## Run it

You need macOS or Linux and Python 3.10 to 3.13.

```
./run.sh              # http://localhost:8000, or PORT=9000 ./run.sh
./test.sh             # installs what it needs and runs every test
```

The first run installs packages into `.venv` (about 350 MB). After that it works offline. No key is needed: a local simulator stands in for Clothsy.

`./test.sh` drives the page in Chrome or Chromium. If neither starts, it installs Qt WebEngine from PyPI (about 1 GB) into `.cache`.

## What to click

1. **Try on** opens on a finished example. Attempt 1 narrowed the shoulders and was rejected. Attempt 2 passed. Open attempt 1 to see the marks.
2. Under **Simulator behaviour**, choose a mistake and **Every try** to see a render held back.
3. **Check a render** takes three images from any try-on tool. **Fill with a sample set** gives you one to try.
4. **Catalogue** renders 12 garments on several people, advises which to offer, and exports a CSV.
5. **Test results** shows the detection rates and every miss. Click a case to rebuild it and check it again.

## Clothsy connection

`mirror/clothsy.py` follows [Clothsy's documented API](https://clothsyai.fabricvton.com/docs/api): upload both images, start the try-on, poll until it is done. A repeated request reuses its `Idempotency-Key`, so it is never charged twice.

**What real renders taught us, 23 December 2026.** We tried two tops on three drawn sample people. One request got HTTP 502 and was not made. In four of the five that finished, Clothsy had removed the person's trousers, and our six checks at the time passed all of them. We found it by looking at the images, so we added a seventh check, **Rest of your outfit**:

| | Colour change on the legs (ΔE) | Verdict now |
|---|---|---|
| 4 renders without trousers | 39.0 to 49.7 | changed |
| 1 render that kept them | 0.6 | matches |
| Limit | matches up to 6.0, changed from 7.5 | |

The cause looks like the garment title. "Breton stripe" lost the trousers; "Breton stripe T-shirt (top only)" kept them, in both pairs we repeated. The app now always sends the longer form. That is two repeats, so the check stays on.

Replay both versions under "Saved Clothsy results": Sample A with Breton stripe is rejected on attempt 1 and passes on attempt 2. These replays are saved renders, not live calls. Seven renders of drawn people are a first check, not an error rate.

To make more, copy `.env.example` to `.env`, set the key, and run:

```
set -a; . ./.env; set +a; .venv/bin/python scripts/record_live.py --repeats 3
```

It asks before using credits. Live calls are limited per minute and per day (`CLOTHSY_RPM`, `CLOTHSY_DAILY_CAP`).

## How the checks work

| Check | Measurement |
|---|---|
| Shoulders and limbs | Width of the body outline at elbow height, plus shoulder joints |
| Face shape | Face, jaw and mouth width against face height |
| Skin tone | CIEDE2000 on cheeks and forehead |
| Pose | Angle of each arm segment |
| Garment colour | CIEDE2000 of the main fabric colour |
| Pattern and print | Best alignment with the product photo, and contrast kept |
| Rest of your outfit | CIEDE2000 of the clothes on the legs, when they are in the photo |

- **Lighting:** the background should not change, so its drift is measured and removed before colours are compared. If the background was replaced, colour results are "unsure".
- **Loose clothing** never counts as proof of a changed body. The result is capped at "unsure".
- **Limits:** "matches" goes up to the largest value seen in 96 faithful simulated renders, or a fixed floor if that is higher. "Changed" starts 25% above that. In between is "unsure".

## Measured results

336 simulated renders, using different drawn people and garment colours from the ones that set the limits:

| | Total | Flagged as changed | Unsure | Passed |
|---|---|---|---|---|
| Altered on purpose | 240 | 222 | 17 | 1 |
| Faithful | 96 | 0 | 5 | 91 |

The weakest checks are moved arms (14 of 24 caught, 9 unsure, 1 missed) and narrowed shoulders (17 of 24 caught, 7 unsure).

**The table above is about simulated renders, not Clothsy or real photos.** The people, garments, lighting changes and mistakes all come from code in this repo. The changes were chosen by the same project that wrote the checks. Two earlier test groups were scored and then retired because their results led to changes; the table is from the third. The trousers check was added after that, with its own 24 cases; the other limits did not change.

```
.venv/bin/python scripts/evaluate.py --saved   # recompute the table from saved measurements
.venv/bin/python scripts/evaluate.py           # render and measure all 432 cases again
```

## Privacy

- Uploads need confirmation that the person is 18 or over and has agreed.
- Photos stay in memory. They are deleted after 30 minutes without use, or at once with "Delete my images now".
- Photos go to Clothsy only when Clothsy is chosen as the renderer. The key stays on the server.
- SQLite (`var/runs.db`) keeps measurements and garment names, never images.

## Limits

- It does not predict size or physical fit.
- It works on front-facing photos of tops, with shoulders, elbows, hips and face visible.
- It has not been tested on real photos. The sample people are drawings.
- The simulator's fit on uploaded photos is rough. It exists to exercise the checks.
- Sessions and catalogue runs live in one process, so run a single server process.

## Changes from the plan

- The page is plain HTML, CSS and JavaScript instead of Next.js, so one command serves everything offline.
- MediaPipe's models run through LiteRT instead of the MediaPipe package, which needs a graphics context on macOS.
- Browser tests use the DevTools protocol directly instead of Playwright.

## Layout

`mirror/checks.py` checks and verdicts · `landmarks.py` pose and face models · `clothsy.py` API client · `simulator.py`, `people.py`, `garments.py` test images · `pipeline.py` retry rule · `evaluation.py` test cases · `server.py` API · `web/` page

Reused code is listed in [REUSED.md](REUSED.md), licences and AI use in [THIRD_PARTY.md](THIRD_PARTY.md).
