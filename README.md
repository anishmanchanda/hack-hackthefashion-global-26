# Honest Mirror

What else changed when you tried on a shirt? Honest Mirror compares a try-on with the original image and the product image, marks the differences and issues a receipt. **Testing so far used drawn people only. No real photos were tested.** These checks cannot predict size, physical fit or anatomy under clothes.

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

1. **Try on** opens on an AI-generated Clothsy result saved on 2026-12-23. Only the Breton stripe top was requested, but the trousers disappeared. Drag over the legs and inspect **Rest of your outfit**.
2. Pick another **Separate saved request** and press **Replay request**. The menu reads `data/saved/index.json`. Each recording has its own date, ID and exact title. A different title is a separate request. No cause is inferred from title changes.
3. **Simulated · Narrowed shoulders** shows a deliberate error followed by a second try. Switch to the first attempt to see the marks. Choose **Every try** to exercise a persistent failure.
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

The optional client in `mirror/clothsy.py` uploads the person and product images, starts a try-on, polls the job and downloads the result. A network repeat of the same start uses the same idempotency key. A changed render triggers one new generation of the same request. **Live Clothsy costs one credit per render, two if retried.** Local checks, saved replays and simulations use no credits. The automated tests use a localhost stand-in for live requests.

Only enable live rendering after reviewing the provider's terms and obtaining the necessary rights and consent. Configure `CLOTHSY_API_KEY` on the server, never in browser code. See `.env.example` for limits. The batch source `live` sends images to Clothsy. **Clothsy keeps the person photo, product image and result for 90 days and uses them to train its AI during that time. Deletion cannot undo what the AI learned.** Simulator-only uploads are never sent to Clothsy. AI-generated Clothsy results have a visible label and embedded XMP. The recorder preserves downloaded bytes.

Local session images expire after 30 minutes of inactivity or can be cleared with **Delete my images now**. The SQLite log keeps measurements and sample IDs, no photos. The offline demo uses an in-memory log if SQLite cannot open the file. Use a single server process.

## Measurements and limitations

- The person checks compare shoulder and elbow spans, face proportions, arm angles, cheek and forehead colour, and the clothes on the legs when visible.
- Waist and hip checks compare the central connected silhouette in horizontal bands located from shoulder and hip landmarks. The checks need a similar crop, visible hips and separated arms. **Flag loose clothing** to make both checks unsure. Extra width beyond normal variation also gives unsure. We cannot separate fabric from anatomy or check hidden contours, body depth or side views.
- Garment checks compare the main colour using CIEDE2000 and the aligned pattern and contrast. Background drift is used to correct lighting. A changed background can prevent comparison.
- Limits use the maximum faithful calibration variation or a fixed floor, whichever is larger. Changed starts 25% higher. Waist and hip calibration excludes loose outfits and separates narrowing from widening. Development, calibration and scoring use separate seeds in `mirror/evaluation.py`. The cases are generated by this project, so rates do not estimate performance on real people or Clothsy. No user study or retailer partnership.

### Reproduce the simulator results

```sh
./scripts/python.sh scripts/evaluate.py --saved  # recompute from measured values
./scripts/python.sh scripts/evaluate.py          # regenerate and measure from seeds
```

The following counts use 96 calibration images and a separate scored set. Earlier development groups were retired after changes to the checks. All data is synthetic.

| Scored images | Total | Changed | Unsure | Matches |
|---|---:|---:|---:|---:|
| Deliberately altered | 288 | 261 | 26 | 1 |
| Faithful | 96 | 0 | 34 | 62 |

The intended check caught 248 alterations. One moved arm was missed. Of 24 waist cases, the waist check flagged 14 and any check flagged 19. Of 24 hip cases, the hip check flagged 16 and any check flagged 17. An unsure verdict is counted separately from both a detection and a pass.

See [REUSED.md](REUSED.md) for prior work and [THIRD_PARTY.md](THIRD_PARTY.md) for licences and AI assistance.
