# Honest Mirror

A shopper asks a virtual try-on for a striped top. The result also removes the trousers. Honest Mirror compares a try-on with the original photo and the product photo before a shopper or retailer relies on it. It was built for HackTheFashion Global'26 and uses the Clothsy AI try-on API. Solo entry by [[NAME]]; the team name is Honest Mirror.

- Code: [[REPO]]
- Live demo (static replay, no key, no uploads): [[DEMO]]
- Demo video: [media/demo.mp4](media/demo.mp4)

## What it does

- **Try on:** renders a top, checks the result, retries once if something changed, and holds the image back with the areas marked if both attempts fail.
- **Check a render:** takes an original, a product photo and a result from any tool.
- **Catalogue:** tries several tops on several people, advises offer, review or do not offer, and exports CSV.
- **Retailer API:** the same checks over HTTP.

It checks visible shoulder and arm spans, the outline at waist and hip height, face proportions, skin tone, pose, the rest of the outfit, fabric colour and print. It does not predict size or physical fit.

## Run it

macOS or Linux, Python 3.10–3.13 with venv and pip. Tests also need curl and either Chrome/Chromium or Node.js 20+ with npm.

```sh
./run.sh                   # http://localhost:8000
PORT=13320 ./run.sh        # another port
./test.sh                  # installs test dependencies, exits non-zero on failure
```

The first install needs package registry access. Later runs work offline. No key is needed for saved results or the simulator. Run one server at a time.

Without a server, open `dist/index.html` or serve `dist/` from any static host. Rebuild it with `./setup.sh` and `./scripts/python.sh scripts/build_static.py`. The replay covers Try on, Test results and How it works.

## What to click

1. The first screen is a saved Clothsy result where the trousers disappeared. Open **Show the measurements**.
2. Follow the link to the separate “T-shirt (top only)” request, which kept them.
3. Press **Try another look**, then **Simulated · Narrowed shoulders**. The mistake is added on purpose, caught, and the retry runs with it switched off. Choose **Every try** to see a result held back.
4. Open **Test results** for every miss, false alarm and unsure case, and **Catalogue** for a batch run.

## How it works

1. `mirror/clothsy.py` uploads the person and product images, starts a try-on titled “… T-shirt (top only)”, polls the job and downloads the result. It limits its own start rate and repeats a failed call with the same idempotency key.
2. `mirror/framing.py` aligns the result with the original. `mirror/landmarks.py` runs MediaPipe models locally.
3. `mirror/checks.py` measures each item and returns matches, changed or unsure against limits in `data/results/thresholds.json`.
4. `mirror/pipeline.py` retries once on “changed” only, keeps the better attempt, and shows, cautions or holds it.

The product uses no language model.

## Retailer API

Use a drawn person ID from `GET /api/config` or the `upload:…` reference returned by `POST /api/upload` with multipart fields `kind=person`, `file`, `adult=true`, `consent=true`. Use the same session cookie for all uploads and reads. Confirm adulthood and consent only when true. Only upload a consenting adult's image.

`POST /api/check` takes multipart `person` (or a `photo` file instead), `product`, `result`, both confirmations, and optional `loose=true`. It checks an existing render locally. JSON includes `status` (shown, caution or held), `attempts[0].receipt.outcome` and individual decisions with reasons, limits, measurements and optional normalized marks in x, y, width, height order. A labelled AI image keeps its XMP label.

The following example uses a drawn sample and saved AI-generated Clothsy output. Run in the project root with the server running on the same PORT. The test suite executes this block verbatim.

```sh
base="http://localhost:${PORT:-8000}"
mkdir -p .cache
curl -fsS "$base/img/garment/breton.jpg" -o .cache/top.jpg
curl -fsS "$base/api/check" -F person=ana -F consent=true -F adult=true \
  -F product=@.cache/top.jpg -F result=@data/saved/ana_breton_0.jpg
```

For a batch, post each product separately with `kind=garment`. Pass their IDs to `POST /api/batch` as JSON with `people` and `garments` arrays. Keep the session cookie. The limit is six people and twelve products per batch. This example uses generated product images and runs locally with deliberate mistakes disabled.

```sh
base="http://localhost:${PORT:-8000}"
mkdir -p .cache
jar=$(mktemp .cache/cookies.XXXXXX)
for top in breton sun-print; do
  curl -fsS "$base/img/garment/$top.jpg" -o ".cache/$top.jpg"
  curl -fsS -b "$jar" -c "$jar" "$base/api/upload" -F kind=garment \
    -F "file=@.cache/$top.jpg" -o ".cache/$top.json"
done
./scripts/python.sh -c 'import json; print(json.dumps(dict(people=["ana"], garments=[json.load(open(".cache/"+g+".json"))["id"] for g in ["breton","sun-print"]], source="simulator", mistake_rate=0)))' > .cache/request.json
curl -fsS -b "$jar" "$base/api/batch" -H 'Content-Type: application/json' \
  --data-binary @.cache/request.json
```

Poll `GET /api/batch/{id}` with the same cookie until `done == total`. Each successful cell has a receipt and the number of attempts. Download `GET /api/batch/{id}/export.csv` or end the session with `DELETE /api/session`. For session-specific renders and private batches, a missing or expired cookie returns HTTP 404. Missing confirmations or invalid images return HTTP 422.

## Clothsy and privacy

Live rendering needs `CLOTHSY_API_KEY` on the server (see `.env.example`), never in browser code. **One credit per render, two if retried.** Review the provider's terms and have the necessary rights and consent first. **Clothsy keeps the person photo, product image and result for 90 days and uses them to train its AI during that time. Deletion cannot undo what the AI learned.** Saved replays and simulations send nothing to Clothsy. AI-generated results carry a visible label and embedded XMP.

Local session images expire after 30 minutes of inactivity or with **Delete my images now**. The SQLite log keeps measurements and sample IDs, no photos.

## Measured results

All images behind these numbers are synthetic: people and tops drawn by code, plus Clothsy outputs made from them. No real person appears.

### Saved Clothsy results (7 real API responses, recorded 2026-12-23)

- Trousers disappeared in 4 of 5 requests with the short product title and 0 of 2 titled “T-shirt (top only)”. Too few to say the title caused it.
- The outfit check flagged all 4 missing cases and matched all 3 kept ones. The check was built after seeing the failure, so these are development examples, not an accuracy estimate. The kept/missing labels were set by an AI coding assistant looking at the images; no person independently verified them.
- **False alarm:** brightening the passing `ana_breton_1` result by 8% gets it held for garment colour. `ben_breton_0` drops from matches to unsure.
- **Widening shown as a match:** on the three passing results the waist outline measures about 13–24% wider than in the original and still reads “matches”, because widening only becomes “unsure” above about 32%.

Reproduce all four from the project root after `./setup.sh`:

```sh
./scripts/python.sh - <<'PY'
import json, numpy as np
from mirror import people, garments, images
from mirror.checks import check
for e in json.load(open("data/saved/index.json")):
    person = people.draw_person(people.BY_ID[e["person"]])
    product = garments.product_photo(garments.BY_ID[e["garment"]])
    render = images.load(open("data/saved/" + e["file"], "rb").read(), max_side=1600)
    for gain in (1.0, 1.08):
        r = check(person, product, np.clip(render.astype(float) * gain, 0, 255).astype(np.uint8))
        print(e["id"], gain, r.outcome, [d.check for d in r.decisions if d.outcome == "changed"], [(d.check, d.value, d.data.get('signed')) for d in r.decisions if d.check in ("waist","hips")])
PY
```

### Simulator (synthetic edits with known answers)

96 calibration renders (seed 1937281) set the limits; 528 separate renders (seed 8519374) were scored. Each match limit is the larger of a fixed floor and the largest faithful calibration measurement; “changed” starts 25% higher, with unsure between. Waist and hip limits have their own rules, described under How the measurements work.

- Altered renders: 305 of 336 flagged, 24 unsure, 7 missed.
- Faithful renders: 1 of 192 wrongly rejected, 38 unsure, 153 passed.

The outline calibration rule was revised after looking at the scored split, so treat these as development results. They say nothing about real people or about Clothsy.

```sh
./scripts/python.sh scripts/evaluate.py --saved  # recompute from stored measurements
./scripts/python.sh scripts/evaluate.py          # regenerate and measure from seeds
./scripts/python.sh scripts/build_static.py      # refresh the offline replay
```

| Faithful images | Total | Wrongly rejected | Unsure | Passed |
|---|---:|---:|---:|---:|
| Ordinary variation | 96 | 0 | 18 | 78 |
| Crop per side (1–5%) | 24 | 1 | 5 | 18 |
| Zoom in (1–5%) | 24 | 0 | 3 | 21 |
| Shift (1–5%) | 24 | 0 | 5 | 19 |
| Whole image 12% brighter | 24 | 0 | 7 | 17 |
| **All faithful** | 192 | 1 | 38 | 153 |

Camera cases apply 1%, 1.5%, 2%, 3%, 4% and 5% changes, with cropping on every edge, centred zoom or diagonal shift. Brightness multiplies RGB values by 1.12 and clips at white. The false alarm was a colour flag on a cropped fine pinstripe (`test/crop/4`).

| Deliberate edit | Total | Caught | Intended check | Unsure | Missed |
|---|---:|---:|---:|---:|---:|
| Narrows the shoulders | 24 | 22 | 17 | 2 | 0 |
| Slims the face | 24 | 23 | 23 | 1 | 0 |
| Lightens the skin | 24 | 23 | 23 | 1 | 0 |
| Darkens the skin | 24 | 24 | 24 | 0 | 0 |
| Moves an arm | 24 | 24 | 15 | 0 | 0 |
| Shifts the garment colour | 24 | 23 | 23 | 1 | 0 |
| Loses the pattern or print | 24 | 23 | 23 | 1 | 0 |
| Garbles the pattern or print | 24 | 24 | 24 | 0 | 0 |
| Adds a print that is not there | 24 | 24 | 24 | 0 | 0 |
| Removes the trousers | 24 | 24 | 24 | 0 | 0 |
| Narrows the shoulders and crops the image | 24 | 19 | 11 | 5 | 0 |
| Shifts the garment colour and brightens the image | 24 | 21 | 21 | 3 | 0 |
| Narrows the waist outline | 24 | 15 | 14 | 6 | 3 |
| Narrows the hip outline | 24 | 16 | 16 | 4 | 4 |
| **All altered** | 336 | 305 | 282 | 24 | 7 |

“Caught” includes any change flag. The intended check column counts only the targeted difference. Narrowing edits use a local horizontal warp with peak compression sampled between 14% and 30%. The standalone regression tests also exercise a flat 25% warp at both heights with the arms left alone. Seven edits passed, all in loose clothing cases. Three were at waist height and four at hip height. **Test results** includes every miss, false alarm and unsure result. The JSON in `data/results/` contains measurements, limits, seeds and decisions.

### Tests

`./test.sh` passed 55 check tests, 22 app tests and the page click-through. The click-through ran in Happy DOM, which checks behaviour but not layout. Live-client tests use a localhost stand-in, not Clothsy.

## How the measurements work

- For front-facing images, the checker tracks corners on the background, face and legs in both directions. It fits a single scale and translation, excluding the top and arms. A small or inconsistent set of matches, excessive movement or a very different aspect ratio gives **unsure**. It maps the marks back to the displayed render. A new background, a different pose or motion blur can prevent reliable comparison.
- The person checks compare shoulder joints, the span across the elbows, facial proportions, arm angles and cheek and forehead colour. Arm spacing needs separate silhouettes at forearm or wrist height. The outfit check compares colour on the legs where visible. A loose top makes a large shoulder span difference inconclusive. A flag is evidence of an image difference, never proof of an anatomical change.
- The waist and hip checks compare the median ratio of widths across corresponding rows, centred 63% and 98% of the way from shoulders to hips. Each band spans 15% of torso length. The algorithm takes the central connected silhouette and rejects rows touching an image edge or likely to include an arm. Fewer than 55% usable rows, uncertain landmarks or unreliable alignment give an unsure result. A narrower outline is an image difference. Cut, drape, pose and occlusion can explain it. A large difference on a loose top or large widening gives unsure. A loose garment can completely conceal an edit.
- Background pixels estimate lighting drift per channel. Skin midtones that agree refine the gain for the garment. The product comparison accounts for clipped highlights and compares fabric colour using CIEDE2000 with reduced lightness weight. On bright printed tops it can also compare darker ink. Shading and clipping can still hide edits. Print checks compare aligned patterns, spacing and contrast.
- Each match limit is the larger of a fixed floor and the largest faithful calibration measurement. The upper limit is 25% higher, with an unsure band in between. Waist and hip narrowing use only fitted calibration cases, with a floor of 6% and a change threshold of 7.5%. Widening has a separate baseline including loose clothing and can only give matches or unsure. See `data/results/thresholds.json` for the actual limits. The seed groups are defined in `mirror/evaluation.py`. There was no user study or retailer partnership.

### Recalibrate locally with an approved photo set

No real-photo limits have been set. For a separate study, use only consenting adults and original, legally obtained Clothsy outputs. Have a reviewer label the images before scoring. Keep all repeats for the same subject in the same split. Include faithful calibration repeats, then both faithful and faulty test renders of different subjects. Keep the manifest and images private, outside the published checkout. Use anonymous subject codes.

Run `./scripts/python.sh scripts/photo_study.py /path/to/private/manifest.json` after setup. The JSON is an array. Each entry must include the following fields.

| Fields | Values |
|---|---|
| `photo`, `product`, `render` | Image paths relative to the manifest |
| `subject`, `split`, `label` | Anonymous code, `cal` or `test`, and `faithful` or `fault` |
| `adult`, `consent`, `clothsy`, `reviewed` | Each must be true and is a declaration by the operator |
| `loose` | Boolean indicating loose clothing in either view |

The script rejects duplicate renders and overlap between the subject groups. It computes fresh limits on the calibration group, then prints aggregate outcomes, misses and false alarms. No images are uploaded, printed or copied. The demo limits stay unchanged. Missing measurement categories use the stated floors. A small group cannot establish real-world reliability.

## Limits

- No real-photo validation: the limits come from drawn images and need resetting on real ones.
- No user study and no retailer partner.
- Seven saved Clothsy renders are a very small sample.
- The colour false alarm and the widening behaviour above are open.
- In the catalogue table, a flagged waist or hip outline has no short label and shows as an empty item between commas.
- Front-facing tops with arms apart only. Side views, body depth and covered anatomy are outside the checks.
- A loose garment can hide an edit. All 7 simulator misses are loose-clothing cases.
- It does not predict size or physical fit.
- One server process; it is not set up for production load.

## What was reused

- The `Decision` dataclass in `mirror/checks.py` (the guard interface) is adapted from Paper Trail, a project built for Automate India 2026.
- An early local version adapted the rate limiter and retry logic (about 30 lines) from another project, op-5. That code was removed before publication and rewritten from Clothsy's error and rate-limit documentation.
- Everything else is new for this event.
- Libraries, MediaPipe models and licences: [THIRD_PARTY.md](THIRD_PARTY.md). See also [REUSED.md](REUSED.md). The UI uses system fonts.

## AI use

This project was built with Claude agents and OpenAI Codex, directed by the entrant. Software agents wrote most of the code and helped draft the documentation, slides and video script. The video narration is a synthetic voice. The supplied rules do not spell out an AI-disclosure duty; it is declared anyway.

## Licence

MIT, see [LICENSE](LICENSE).
