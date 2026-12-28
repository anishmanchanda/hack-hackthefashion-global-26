# Honest Mirror

Honest Mirror checks a virtual top against the original and product images. It compares visible shoulder and arm spans, face proportions, skin tone, pose, the rest of the outfit, fabric colour and print. It also measures the visible outline at waist and hip height. It cannot predict size or physical fit. Samples use drawn adults. No consented real-photo set was available for this build.

**Saved Clothsy example.** When the request used the short product title, trousers disappeared in 4 of 5 renders. Both requests whose titles ended in “T-shirt (top only)” kept them. The live client uses the explicit wording. This small comparison cannot tell us whether the title caused the difference.

[Watch the captioned demo](docs/demo.mp4) · [Submission description and screen captures](docs/SUBMISSION.md) · [Open the local replay](dist/index.html)

The video and replay are local files. There is no public testing URL or video host in this checkout.

## Run locally

Use macOS or Linux, Python 3.10–3.13 with venv and pip, and a shell. For tests install curl and either Chrome/Chromium or Node.js 20+ with npm.

```sh
./run.sh                   # http://localhost:8000
PORT=13320 ./run.sh        # example alternate port
./test.sh                  # installs test dependencies, exits non-zero on failure
```

Run one server at a time. The first install needs package registry access. Dependencies and caches stay in this folder. Later runs work offline. No key is needed. If a sandbox blocks the virtual environment launcher, the scripts use the matching Python interpreter with the same local packages. Browser checks prefer headless Chromium. If unavailable, the same functional checks run using Happy DOM, without layout or screenshot coverage.

For a **free, keyless replay**, open `dist/index.html` directly, or serve the entire `dist/` folder with any static host. No backend, web fonts or external requests are needed. Rebuild from the repository with `./setup.sh` followed by `./scripts/python.sh scripts/build_static.py`. This freezes the saved index, receipts and test images at build time. Hosting and keeping a public URL available through 8 January 2027 are separate deployment steps.

## What to click

1. **Try on** opens on an AI-generated Clothsy result saved on 2026-12-23. Only the Breton stripe top was requested, but the trousers disappeared. Drag over the legs, then open **Show the measurements** to inspect **Rest of your outfit**. Keep the original when a result is held. Use the separate request link to replay the same sample and top with the explicit title.
2. Click **Try another look** and pick another **Separate saved request** and press **Replay request**. The menu reads `data/saved/index.json`. Each recording has its own date, ID and exact title. Try `ben_breton_0` for a pass. Each recording replays on its own.
3. **Simulated · Narrowed shoulders** shows a deliberate error followed by a **simulated retry** with the error switched off. Switch to the first attempt to see the marks. Choose **Every try** to exercise a persistent failure. To test central narrowing choose **Local simulator**, **Narrows the waist outline** or **Narrows the hip outline**, and the Breton top on Sample A.
4. **Check a render** accepts three images or a simulated sample. **Catalogue** uses the sample tops or your uploaded product images and exports CSV. **Test results** includes the misses and uncertain cases.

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

The optional client in `mirror/clothsy.py` uploads the person and product images, starts a try-on, polls the job and downloads the result. A network repeat of the same start uses the same idempotency key. A changed live render triggers one new generation of the same request. **Live Clothsy costs one credit per render, two if retried.** Local checks, saved replays and simulations use no credits. The automated tests use a localhost stand-in for live requests.

Only enable live rendering after reviewing the provider's terms and obtaining the necessary rights and consent. Configure `CLOTHSY_API_KEY` on the server, never in browser code. See `.env.example` for limits. The batch source `live` sends images to Clothsy. **Clothsy keeps the person photo, product image and result for 90 days and uses them to train its AI during that time. Deletion cannot undo what the AI learned.** Simulator-only uploads are never sent to Clothsy. AI-generated Clothsy results have a visible label and embedded XMP. The recorder preserves downloaded bytes.

Local session images expire after 30 minutes of inactivity or can be cleared with **Delete my images now**. The SQLite log keeps measurements and sample IDs, no photos. The offline demo uses an in-memory log if SQLite cannot open the file. Use a single server process.

## Measurements and limitations

- For front-facing images, the checker tracks corners on the background, face and legs in both directions. It fits a single scale and translation, excluding the top and arms. A small or inconsistent set of matches, excessive movement or a very different aspect ratio gives **unsure**. It maps the marks back to the displayed render. A new background, a different pose or motion blur can prevent reliable comparison.
- The person checks compare shoulder joints, the span across the elbows, facial proportions, arm angles and cheek and forehead colour. Arm spacing needs separate silhouettes at forearm or wrist height. The outfit check compares colour on the legs where visible. A loose top makes a large shoulder span difference inconclusive. A flag is evidence of an image difference, never proof of an anatomical change.
- The waist and hip checks compare the median ratio of widths across corresponding rows, centred 63% and 98% of the way from shoulders to hips. Each band spans 15% of torso length. The algorithm takes the central connected silhouette and rejects rows touching an image edge or likely to include an arm. Fewer than 55% usable rows, uncertain landmarks or unreliable alignment give an unsure result. A narrower outline is an image difference. Cut, drape, pose and occlusion can explain it. A large difference on a loose top or large widening gives unsure. A loose garment can completely conceal an edit.
- Background pixels estimate lighting drift per channel. Skin midtones that agree refine the gain for the garment. The product comparison accounts for clipped highlights and compares fabric colour using CIEDE2000 with reduced lightness weight. On bright printed tops it can also compare darker ink. Shading and clipping can still hide edits. Print checks compare aligned patterns, spacing and contrast.
- Each match limit is the larger of a fixed floor and the largest faithful calibration measurement. The upper limit is 25% higher, with an unsure band in between. Waist and hip narrowing use only fitted calibration cases, with a floor of 6% and a change threshold of 7.5%. Widening has a separate baseline including loose clothing and can only give matches or unsure. See `data/results/thresholds.json` for the actual limits. The seed groups are defined in `mirror/evaluation.py`. There was no user study or retailer partnership.

### Saved Clothsy results

The seven saved Clothsy outputs are real API responses to synthetic inputs. An AI coding assistant visually inspected each original and saved image and annotated `trousers` in `data/saved/index.json`. “Kept” means both trouser legs are visible. “Missing” means they disappeared. No human independently verified these labels. The outfit check reads the images without consulting those labels. It flagged all four missing cases and matched all three kept cases. The feature was built after seeing the failure, so these are development examples. No independent Clothsy accuracy estimate is available.

Open **Test results → Inspect 7 visual labels and outfit checks** to replay each row. `GET /api/evaluation` recomputes `saved_outfit` and `saved_status`. Each saved request stands alone. The API was not called during this fix round.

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

### Reproduce the simulator results

```sh
./scripts/python.sh scripts/evaluate.py --saved  # recompute from measured values
./scripts/python.sh scripts/evaluate.py          # regenerate and measure from seeds
./scripts/python.sh scripts/build_static.py      # refresh offline replay
```

The simulator used 96 calibration renders (seed 1937281) and 528 separate scored renders (seed 8519374). The first run highlighted that loose tops inflated the narrowing baseline. I restricted that baseline to fitted calibration examples after looking at this split. Treat these as development results. Repeated drawings and garments make the Wilson intervals descriptive only. The rates do not estimate performance on real people or on Clothsy.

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

See [REUSED.md](REUSED.md) for prior work and [THIRD_PARTY.md](THIRD_PARTY.md) for licences and AI assistance.
