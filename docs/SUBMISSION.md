# Honest Mirror

A shopper asked for a striped top. The try-on also took away the trousers. Honest Mirror checks what changed before a customer or retailer relies on a virtual try-on.

The optional Clothsy client uploads the consented adult image and product, requests a top-only try-on, polls for the output and compares it with both inputs. A change triggers one new render. If neither attempt passes or qualifies for a caution, the app holds the result and marks the differences. A retailer can inspect a catalogue and export decisions as CSV.

The check aligns images and compares visible outlines, face proportions, pose, exposed skin colour, the rest of the outfit, fabric colour and print. A different cut can change the outline. The receipt reports uncertainty when the comparison is unreliable. Honest Mirror cannot establish what happened to a person's anatomy or predict physical fit.

## Evidence

- The seven saved AI-generated Clothsy renders use drawn adults and code-generated tops. Four of five short-title requests lost the trousers. Both separate requests ending in “T-shirt (top only)” kept them. These observations motivated the outfit check. A visual review by an AI assistant agreed with that check on these development examples. There was no independent human review.
- The local simulator generated 96 calibration and 528 scored images. The checks flagged 305 of 336 deliberately altered images. Of the rest, 24 were uncertain and 7 passed. The checker wrongly rejected 1 of 192 faithful images and marked another 38 unsure. The outline calibration rule was revised after inspecting this split. These results measure the simulator only.
- There is no real-photo validation, user study or retailer partnership. No API requests were made during this round. The simulated retry deliberately removes the fault unless “Every try” is selected.

## Try it

Run `./run.sh` and open [the local app](http://localhost:8000). Drag the slider, read the receipt and compare the separate top-only request. Open **Try another look** for a simulated failure and retry. **Test results** includes clickable failures and the saved requests. **Catalogue** runs the generated sample set locally and exports CSV.

[Captioned walkthrough](demo.mp4) · [Saved failure](saved.png) · [Receipt](receipt.png) · [Top-only request](top-only.png) · [Rejected attempt](rejected.png) · [Retry](retry.png) · [Waist check](waist.png) · [Visual labels](audit.png) · [Test results](scores.png) · [Catalogue](catalogue.png)

These are local materials. The silent walkthrough uses still captures of the running app. Happy DOM supplied the interactive page state. WeasyPrint and PDFium rendered the HTML with capture-specific layout adjustments, including a focused receipt and catalogue results. Chromium could not start here. To capture actual Chromium screenshots on a supported machine, run `./test.sh` and then `./scripts/python.sh tests/ui_check.py --shots .cache/browser-shots`. Public hosting, a public video link and submission remain outstanding.

## Credits

AI software agents wrote code, documentation and captions. The Paper Trail decision structure was adapted from a project built for Automate India 2026. The earlier op-5 retry and limiter adaptation was removed and rewritten. See [reuse](../REUSED.md), [third-party credits](../THIRD_PARTY.md) and [method and test details](../README.md).
