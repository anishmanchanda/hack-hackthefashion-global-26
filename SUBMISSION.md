# Honest Mirror: submission answers

Project name and team name: Honest Mirror. Solo entry: Anish Manchanda.

## Code repository URL

https://github.com/anishmanchanda/hack-hackthefashion-global-26

## Text description

Honest Mirror checks a virtual try-on before a shopper or retailer relies on it.

**The problem.** A try-on model draws a new image. Besides adding the garment, it can change things nobody asked for. In one of our saved Clothsy results, only a striped top was requested and the trousers disappeared.

**What it does.** It sends the person and product photos to the Clothsy AI try-on API, then compares the result with both: visible shoulder and arm spans, waist and hip outline, face proportions, skin tone, pose, the rest of the outfit, fabric colour and print. Each item reads matches, changed or unsure. A change triggers one new render; if that also fails, the image is held back with the areas marked. Shoppers get a plain headline with the measurements behind it. Retailers can check a render from any tool, run a catalogue, export CSV or call the API.

**How Clothsy is used.** Image upload, try-on start with consent, an idempotency key and an explicit “top only” title, polling, result download, rate and error handling, and one retry driven by the checks.

**What we measured.** All test images are synthetic. In seven saved Clothsy results, trousers disappeared in 4 of 5 requests with a short product title and 0 of 2 titled “T-shirt (top only)”; too few to say why. On 528 simulated renders, the checks flagged 305 of 336 altered images (24 unsure, 7 missed) and wrongly rejected 1 of 192 faithful ones (38 unsure).

**Limits.** No real-photo validation. Brightening one passing Clothsy result by 8% gets it wrongly held for colour, and a waist drawn 13–24% wider on three passing results still reads “matches”. The tool does not predict size or physical fit.

**New or existing.** New for this event, apart from the reused pieces listed below.

## Screenshots

Upload from `docs/`, with these captions. They show the app's page state rendered to image with capture-specific layout adjustments, not taken in a desktop browser.

1. `saved.png`: A saved Clothsy result (AI-generated, drawn adult) is held back because the trousers disappeared.
2. `receipt.png`: The measurements behind the verdict.
3. `top-only.png`: A separate saved request titled “top only” keeps the trousers.
4. `rejected.png`: A deliberately simulated shoulder change is caught.
5. `retry.png`: The simulated retry, with the deliberate change switched off.
6. `scores.png`: Simulator test results.

## 1–3 minute public demo video

https://www.youtube.com/watch?v=o00Q--A3loA

Source file: `media/demo.mp4`. Narration is a synthetic voice (Kokoro or macOS text to speech).

## Testing access for the Sponsor, Administrator and judges until judging ends

Free, no account and no key.

- Live demo: https://anishmanchanda.github.io/hack-hackthefashion-global-26/. A static replay of saved Clothsy results and simulator tests. It takes no uploads and makes no API calls.
- Full app: clone https://github.com/anishmanchanda/hack-hackthefashion-global-26 and run `./run.sh` (macOS or Linux, Python 3.10–3.13), then open http://localhost:8000. The simulator, uploads, render checker and catalogue work without a key. Live rendering needs your own `CLOTHSY_API_KEY` and costs one credit per render, two with a retry.

Judging runs from 22 to 29 January 2027.

## Disclosures

**Earlier code.** The guard interface (the `Decision` dataclass) is adapted from Paper Trail, which was built for Automate India 2026. An early local version also adapted the rate limiter and retry logic from op-5; that code was removed before publication and rewritten from Clothsy's documentation, so none of it is in the repository. Everything else is new for this event.

**AI use.** Built with Claude agents and OpenAI Codex directed by the entrant. Software agents wrote most of the code and helped draft the text and video script. The video voice is synthetic. The supplied rules do not spell out an AI-disclosure duty, but it is declared anyway. The product uses no language model; it runs MediaPipe vision models locally.

**Clothsy AI try-on API.** Used under Clothsy's terms (https://clothsyai.fabricvton.com/tos). Clothsy keeps the person photo, product image and result for 90 days and uses them to train its AI. Saved results are labelled as AI-generated.

**Third-party libraries, models, fonts and assets.**

| Item | Licence |
|---|---|
| MediaPipe pose and face models | Apache 2.0 |
| ai-edge-litert | Apache 2.0 |
| OpenCV (opencv-python-headless) | Apache 2.0; the wheel includes FFmpeg, LGPL 2.1 |
| NumPy, SciPy, scikit-image | BSD 3-Clause |
| Pillow | MIT-CMU |
| FastAPI | MIT |
| Uvicorn, Starlette, HTTPX | BSD 3-Clause |
| python-multipart | Apache 2.0 |
| pytest, Happy DOM (tests only) | MIT |
| websockets (tests only) | BSD 3-Clause |
| WeasyPrint, pypdfium2, PDFium, ImageMagick, FFmpeg with libx264 (used to make the screenshots; not distributed) | BSD 3-Clause; Apache 2.0 or BSD 3-Clause; BSD 3-Clause; ImageMagick License; GPL |

No font files are distributed; the app uses system fonts. Screenshot rendering used installed Arial and Georgia.

**People and garments.** All sample people and garments are synthetic, drawn by code. Saved try-ons are Clothsy output made from those drawings. No real person's image is shown anywhere in the submission. The app requires anyone uploading a photo to confirm the person is an adult who agreed.

**Deliberate failures and saved results.** The simulator's narrowed shoulders, waist and hips, face, skin, arm, colour, print and trouser changes are created on purpose for testing, and its retry switches the fault off unless “Every try” is chosen. The trouser disappearance in the saved results was not created on purpose. The Clothsy results are saved from 2026-12-23, not live. The video and live demo show saved and simulated results.

**Test size, thresholds, errors.** 96 calibration renders set the limits: the larger of a fixed floor and the largest faithful calibration measurement, with “changed” 25% higher and “unsure” between. Waist and hip have their own rules. 528 separate simulated renders were scored: 305 of 336 altered flagged, 24 unsure, 7 missed; 1 of 192 faithful wrongly rejected, 38 unsure. The outline rule was revised after looking at the scored set, so these are development results. The seven Clothsy results prompted the outfit check and were labelled by an AI assistant only. No user study and no retailer partner.

**Size and fit.** The tool does not predict size or physical fit.
