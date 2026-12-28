# Third-party material

Licences are as stated by each project. Check them again before submitting.

| Item | Used for | Licence |
|---|---|---|
| MediaPipe models in `models/` (pose detection, pose landmark full, face detection short range, face landmark), copied from the `mediapipe` 0.10.21 package | Landmarks | Apache 2.0, text in `models/LICENSE` |
| ai-edge-litert | Running the models | Apache 2.0 |
| OpenCV (`opencv-python-headless`) | Image processing | Apache 2.0 (wheel includes FFmpeg, LGPL 2.1) |
| NumPy, SciPy, scikit-image | Numerics, CIEDE2000 | BSD 3-Clause |
| Pillow | Image reading | MIT-CMU |
| FastAPI | Server | MIT |
| Uvicorn, Starlette, HTTPX | Server and HTTP client | BSD 3-Clause |
| python-multipart | Uploads | Apache 2.0 |
| pytest, websockets | Tests only | MIT, BSD 3-Clause |
| Happy DOM | Functional tests when Chromium is unavailable | MIT |

## Clothsy

The project’s review notes say the [Clothsy terms](https://clothsyai.fabricvton.com/tos), last updated 24 December 2026, were read on 28 December 2026. The following requirements and disclosures apply.

- Keep the AI label. The recorder saves the original output bytes. `mirror/images.py` embeds the XMP AI label in re-encoded results, including thumbnails served by `mirror/server.py` and the offline replay built by `scripts/build_static.py`.
- Label results as AI-generated. `web/app.js` captions saved and live previews, receipts and catalogue cells. CSV exports identify the source.
- Use only adults who agreed. The person upload and external render forms in `web/index.html` require adulthood and consent. The upload and check endpoints in `mirror/server.py` enforce those declarations. They cannot verify identity or age.
- Tell API users about retention and training. The upload notice, live try-on and live catalogue confirmations, How it works and the README disclose that Clothsy keeps the photos, product images and results for 90 days and uses them to train its AI. Local session deletion cannot undo training.

All sample people and products are drawn by code. Saved AI-generated try-ons are Clothsy output. The UI uses system fonts.

# AI use

Software agents wrote the code, tests and documentation. The product itself uses no language model.

## Local presentation materials

The captures in `docs/` use the app's own sample images and saved Clothsy results. Capture and video tools were used locally only. WeasyPrint (BSD 3-Clause) rendered HTML, pypdfium2 (Apache 2.0 or BSD 3-Clause) and PDFium (BSD 3-Clause) rasterized the output, ImageMagick (ImageMagick License) set the captions, and FFmpeg with libx264 (GPL) encoded the silent walkthrough. Arial and Georgia were rendered using installed system fonts. No font files or capture binaries are distributed. An AI coding assistant supplied the visual labels and captions.
