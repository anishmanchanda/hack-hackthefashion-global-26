# Honest Mirror

What else changed when you tried on a shirt? Honest Mirror compares a try-on with the original image and the product image, marks the differences and issues a receipt. **All people tested were drawn by code. No consented adult photos were available.** These checks cannot predict size, physical fit or anatomy under clothes.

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
2. Pick another **Separate saved request** and press **Replay request**. The menu reads `data/saved/index.json`. Each recording has its own date, ID and exact title. Try `ben_breton_0` for a pass. No two saved entries share a person, garment and exact title, so there is no recorded Clothsy retry.
3. **Simulated · Narrowed shoulders** shows a deliberate error followed by a **simulated retry** with the error switched off. Switch to the first attempt to see the marks. Choose **Every try** to exercise a persistent failure.
4. **Check a render** accepts three images or a simulated sample. **Catalogue** uses the sample tops or your uploaded product images and exports CSV. **Test results** includes the misses and uncertain cases.

## Retailer API

Use a drawn person ID from `GET /api/config` or the `upload:…` reference returned by `POST /api/upload` with multipart fields `kind=person`, `file`, `adult=true`, `consent=true`. Use the same session cookie for all uploads and reads. Confirm adulthood and consent only when true. Only upload a consenting adult's image.

`POST /api/check` takes multipart `person` (or a `photo` file instead), `product`, `result`, both confirmations, and optional `loose=true`. It checks an existing render locally. JSON includes `status` (shown, caution or held), `attempts[0].receipt.outcome` and individual decisions with reasons, limits, measurements and optional normalized marks in x, y, width, height order. Covered outline checks stay on the receipt with `outcome=not_checked` and no numeric value. They do not count towards the verdict. A labelled AI image keeps its XMP label.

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

- The person checks compare shoulder and elbow spans, face proportions, arm angles, cheek and forehead colour, and clothing on the legs when visible. Arm spacing compares the centres of two separate arm silhouettes at forearm and wrist height. If neither band separates from the torso, this extra check is omitted.
- Waist and hip checks use the central silhouette only where both images show skin or matching trousers. The check compares a band with colours sampled from the upper chest, face and thighs. Similar colours, shadows, prints and partial coverage can fool it. A top covering either view gives **Not checked · Covered by the top**. Inconclusive evidence stays unsure. The loose flag prevents an otherwise measurable outline from being treated as a body change. A wider outline outside the limit also stays unsure.
- Garment checks compare the main colour using CIEDE2000 and the aligned pattern and contrast. Background drift is used to correct lighting. A changed background can prevent comparison.
- Limits use the maximum faithful calibration variation or a fixed floor, whichever is larger. Changed starts 25% higher. Waist and hip calibration excludes loose outfits and separates narrowing from widening. Development, calibration and scoring use separate seeds in `mirror/evaluation.py`. The cases are generated by this project, so rates do not estimate performance on real people or Clothsy. No user study or retailer partnership.

### Saved Clothsy results

The seven saved AI outputs were evaluated after freezing the checks. **3 shown, 0 unsure, 4 rejected**. Each top covered the waist and hip bands, so neither band was scored. The four flags were all changes to the rest of the outfit. Visual inspection confirmed missing trousers in those four images. A pass only describes the measured areas.

| Saved request | Verdict |
|---|---|
| `ana_sun-print_0` | Rejected |
| `ana_breton_0` | Rejected |
| `ben_breton_0` | Shown |
| `chi_sun-print_0` | Rejected |
| `chi_breton_0` | Rejected |
| `ana_breton_1` | Shown |
| `chi_sun-print_1` | Shown |

Open **Test results** or request `GET /api/evaluation` to recompute the saved verdicts locally. These are separate Clothsy requests on drawings. No live service calls or real-person testing were used for this evaluation.

### Reproduce the simulator results

```sh
./scripts/python.sh scripts/evaluate.py --saved  # recompute from measured values
./scripts/python.sh scripts/evaluate.py          # regenerate and measure from seeds
```

The previous simulation set had 34 unsure results among 96 faithful renders. Loose clothing alone accounted for 28, and a wider shirt for one. The remaining five had a borderline face (two), pose, colour or pattern reading, including two that also had loose clothing. We retired that set before scoring the revised checks. No existing limit was loosened.

The following results use 96 calibration renders (seed 7001) and a fresh scored set (seed 468079). All data is synthetic.

| Scored images | Total | Changed | Unsure | Matches |
|---|---:|---:|---:|---:|
| Deliberately altered | 288 | 281 | 4 | 3 |
| Faithful | 96 | 0 | 0 | 96 |

The intended check caught 216 alterations. The three misses were two colour shifts and one hip warp. Four alterations were unsure. The simulator warps nearby pixels along with the shirt, often moving the arms too. Other checks caught 23 of 24 waist warps and 23 of 24 hip warps. **Neither outline check directly detected any of them.** Both bands were covered throughout this set, including calibration, so outline thresholds use the fixed floors. Separate controlled tests exercise visible skin and trousers. This benchmark cannot establish accuracy for hidden anatomy or for real people.

See [REUSED.md](REUSED.md) for prior work and [THIRD_PARTY.md](THIRD_PARTY.md) for licences and AI assistance.
