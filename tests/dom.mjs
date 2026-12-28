// Functional fallback for environments that cannot start a browser process.
// This exercises the JS and real localhost API, without claiming layout coverage.
import {Window} from "../.cache/dom/node_modules/happy-dom/lib/index.js";
import {readFileSync} from "node:fs";
import {createInterface} from "node:readline";

let window;
const errors = [];
process.on("unhandledRejection", e => errors.push(String(e.stack || e)));
async function openPage(url) {
  const local = url.startsWith("file:");
  window = new Window({url, settings: {
    disableJavaScriptFileLoading: true, disableCSSFileLoading: true,
    disableIframePageLoading: true, disableJavaScriptEvaluation: false
  }});
  window.addEventListener("error", e => errors.push(e.message));
  const get = async file => local ? readFileSync("dist/" + file, "utf8") : (await fetch(new URL(file, url))).text();
  window.document.write((await get(local ? "index.html" : "")).replace(/<script.*?<\/script>/g,""));
  window.document.close();
  const request = window.fetch.bind(window);
  window.fetch = async (input, opts) => {
    if (local || new URL(input, url).origin !== window.location.origin) throw Error("Unexpected network request");
    return request(input, opts);
  };
  if (local) window.eval(await get("results.js"));
  window.eval(await get("app.js"));
}

for await (const line of createInterface({input:process.stdin})) {
  try {
    const {url, code} = JSON.parse(line);
    const value = url ? await openPage(url) : await window.eval(code);
    console.log(JSON.stringify({value: typeof value === "object" ? null : value, errors}));
  } catch (e) {
    console.log(JSON.stringify({error:e.stack || String(e), errors}));
  }
}
