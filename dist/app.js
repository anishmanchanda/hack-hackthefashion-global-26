const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const api = async (url, opt) => {
  let r;
  try { r = await fetch(url, opt); } catch { throw Error("The server did not answer. Check that it is still running."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(typeof d.detail === "string" ? d.detail : "Something in that request was not accepted.");
  return d;
};
const post = (url, body) => api(url, body instanceof FormData ? { method: "POST", body } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const WORD = { matches: "Matches", changed: "Changed", unsure: "Unsure", not_checked: "Not checked" };
const replay = window.MIRROR_REPLAY;
let cfg, seed = 1, sampleFile;
const policy = $("#up .policy")?.textContent;
if (policy) document.querySelectorAll(".policy").forEach(p => p.textContent = policy);

// ---------- pages ----------
const pages = replay ? ["try", "tests", "about"] : ["try", "own", "catalogue", "tests", "about"];
function route() {
  const id = pages.includes(location.hash.slice(1)) ? location.hash.slice(1) : "try";
  for (const p of pages) $("#" + p).hidden = p !== id;
  document.querySelectorAll("nav a").forEach(a => a.getAttribute("href") === "#" + id ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  scrollTo(0, 0);
  if (cfg && id === "tests") tests();
}
addEventListener("hashchange", route);

// ---------- result ----------
const AI = "AI-generated try-on";
const FROM = {
  simulator: "Simulated try-on", live: AI + " by Clothsy", saved: AI + " by Clothsy",
  yours: "Uploaded try-on", test: "Simulated test render",
};
function caption(r, at = r.chosen) {
  if (r.source === "simulator" && at > 0) return "Simulated retry";
  if (r.recording) return FROM.saved + " · Saved " + r.recording.recorded;
  if (r.source === "yours" && r.ai?.[2]) return AI + " · Uploaded with AI label";
  if (r.sample) return "Simulated try-on · Deliberately lightened skin";
  return FROM[r.source];
}
const faultName = id => cfg.faults.find(f => f.id === id)?.label.toLowerCase();

function receipt(a, r, at) {
  const items = side => a.receipt.decisions.filter(d => d.side === side).sort((x,y) => Number(y.outcome === "changed") - Number(x.outcome === "changed")).map(d => {
    const sw = d.data.from ? `<span class="sw" style="background:${esc(d.data.from)}"></span><span class="sw" style="background:${esc(d.data.to)}"></span>` : "";
    let meter = "";
    if (d.limit) {
      const top = d.limit[1] * 2, pc = v => Math.min(98, v / top * 100);
      meter = `<div class="meter" style="--a:${pc(d.limit[0])}%;--b:${pc(d.limit[1])}%" role="img" aria-label="Measured ${d.value} ${esc(d.unit)}. Match limit ${d.limit[0]}, changed from ${d.limit[1]}."><b style="left:${pc(d.value)}%"></b></div>`;
    }
    return `<div class="item"><div class="ln"><span>${esc(d.label)}</span><i></i><span class="out ${d.outcome}">${WORD[d.outcome]}</span></div>${meter}<p>${sw}${esc(d.reason)}</p></div>`;
  }).join("");
  const l = a.receipt.lighting;
  const drift = l.ok ? Math.round((l.gain.reduce((x, y) => x + y) / 3 - 1) * 100) : 0;
  return `<div class="receipt"><h3>Render receipt</h3><p class="sub">${esc(caption(r, at))}</p>
    <h4>You</h4>${items("you")}<h4>The garment</h4>${items("garment")}
    <p class="foot">${l.ok ? `Room light: ${Math.abs(drift) < 1 ? "no change" : `${Math.abs(drift)}% ${drift > 0 ? "brighter" : "darker"}`}, corrected before comparing colours.` : `Room light: not corrected, because ${esc(l.why)}.`}<br>This does not check size or fit.</p></div>`;
}

function show(box, r) {
  let at = r.chosen, open = r.status !== "held" || ["saved", "yours", "test"].includes(r.source), x = r.status === "shown" ? 35 : 0;
  const n = r.attempts.length, simulated = r.source === "simulator";
  const retry = simulated ? "Simulated retry" : "Live retry";
  const retryNote = simulated && n > 1 && !r.fault ? "Simulated retry without a deliberate change." : simulated && n > 1
    ? r.every_time ? "Simulated retry with the same deliberate change." : "Simulated retry with the deliberate change switched off."
    : "";
  const head = () => {
    const a = r.attempts[at], flagged = a.receipt.decisions.filter(d => d.outcome === "changed").map(d => d.label.toLowerCase()).join(", ");
    if (r.recording?.id === "ana_breton_0" &&
        a.receipt.decisions.some(d => d.check === "outfit" && d.outcome === "changed")) {
      return '<div class="verdict"><h2>Held back · The trousers disappeared</h2><p>Only the top was requested. Drag across the legs to compare.</p></div>';
    }
    const T = ["saved", "yours", "test"].includes(r.source) ? { shown: ["This render matches", ""], caution: ["Not sure about this one", "See the uncertain checks on the receipt."], held: ["This render changed something", `Changed: ${flagged}.`] }[r.status]
      : { shown: ["This render passed", n > 1 ? retryNote || "The live retry passed." : ""], caution: ["Shown with a caution", retryNote || "See the uncertain checks on the receipt."], held: ["Held back", n > 1 ? retryNote || "Both live attempts changed something." : "The render changed something."] }[r.status];
    if (at !== r.chosen) [T[0], T[1]] = [simulated ? "Rejected simulated attempt" : "Rejected live attempt", `Changed: ${flagged}. ${retryNote || (r.status === "held" ? "Both live attempts failed." : "The live retry is selected.")}`];
    return `<div class="verdict"><h2>${T[0]}</h2><p>${T[1]}</p></div>`;
  };
  const draw = () => {
    const a = r.attempts[at], veil = r.status === "held" && !open;
    const marks = veil ? "" : a.receipt.decisions.filter(d => d.mark).map(d => {
      const [l, t, w, h] = d.mark.map(v => v * 100);
      return `<div class="mark ${d.outcome} ${t < 8 || d.check === "colour" ? "low" : ""}" style="left:${l}%;top:${t}%;width:${w}%;height:${h}%"><span>${esc(d.label)}</span></div>`;
    }).join("");
    box.innerHTML = `${head()}<div class="look"><div>
      ${n > 1 ? `<div class="tabs" role="group" aria-label="${simulated ? "Simulated" : "Live"} attempts">${r.attempts.map((t, i) => `<button type="button" data-i="${i}" aria-pressed="${i === at}">${i ? retry : simulated ? "Simulation" : "First attempt"}: ${WORD[t.receipt.outcome].toLowerCase()}</button>`).join("")}</div>` : ""}
      <div class="caption">${esc(caption(r, at))}${r.recording ? `<small>Request title “${esc(r.recording.title)}” · ${esc(r.recording.id)}</small>` : ""}</div>
      <div class="stage" style="--x:${x}%"><img src="${r.photo}" alt="${r.ai?.[0] ? AI : "Original photo"}"><div class="over"><img src="${a.url}" alt="${esc(caption(r, at))}">${marks}</div>
        ${veil ? `<div class="veil"><strong>We held this one back</strong><span>${a.receipt.decisions.filter(d => d.outcome === "changed").map(d => esc(d.reason)).join("<br>")}</span><button type="button" class="plain" data-open>Show it with the changes marked</button></div>`
      : `<div class="bar-x"></div><span class="tag l">${r.ai?.[0] ? AI : "Original"}</span><span class="tag r">${r.source === "simulator" || r.source === "test" || r.sample ? "Simulated" : r.ai?.[2] || r.source === "saved" || r.source === "live" ? AI : "Render"}</span><input type="range" min="0" max="100" value="${x}" aria-label="Compare the original with the render">`}</div>
      <div class="under"><img src="${r.product}" alt="${r.ai?.[1] ? AI : "Product photo"}"><span>${r.ai?.[1] ? AI + " as product · " : ""}${esc(caption(r, at))}.${r.fault ? ` Altered on purpose: it ${esc(faultName(r.fault))}${r.source === "test" ? "" : n > 1 && !r.every_time ? " on the first simulated try" : ""}.` : ""}${r.retry_error ? ` ${retry} failed: ${esc(r.retry_error)}` : ""}</span></div>
      </div>${receipt(a, r, at)}</div>`;
    const s = $("input[type=range]", box);
    if (s) s.oninput = () => { x = +s.value; $(".stage", box).style.setProperty("--x", x + "%"); };
    box.querySelectorAll("[data-i]").forEach(b => b.onclick = () => { at = +b.dataset.i; open = true; x = r.attempts[at].receipt.outcome === "matches" ? 35 : 0; draw(); $(`[data-i="${at}"]`, box).focus(); });
    const o = $("[data-open]", box);
    if (o) o.onclick = () => { open = true; x = 0; draw(); $("input[type=range]", box).focus(); };
  };
  draw();
}
const busy = (box, text) => box.innerHTML = `<div class="busy">${text}</div>`;

// ---------- try on ----------
const pick = (name, id, src, label, on, ai = false) => `<label class="pick" title="${esc(label)}"><input type="radio" name="${name}" value="${esc(id)}" ${on ? "checked" : ""} aria-label="${esc(label)}"><img src="${src}" alt="${ai ? AI : ""}">${ai ? `<small>${AI}</small>` : ""}</label>`;
const chosen = name => $(`#ask input[name=${name}]:checked`)?.value;

function selectRecord(entry) {
  if (!entry) return;
  $("#record").value = entry.id;
  for (const kind of ["person", "garment"]) {
    const radio = [...document.querySelectorAll(`#ask input[name=${kind}]`)].find(i => i.value === entry[kind]);
    if (radio) radio.checked = true;
  }
}

function syncAsk(e) {
  if (e && e.target.id !== "live-agree") $("#live-agree").checked = false;
  if (e && $("#source").value === "saved") {
    if (e.target.id === "record" || e.target.id === "source") {
      selectRecord(cfg.saved.find(r => r.id === $("#record").value));
    } else if (["person", "garment"].includes(e.target.name)) {
      const entry = cfg.saved.find(r => r.person === chosen("person") && r.garment === chosen("garment"));
      if (entry) selectRecord(entry);
      else $("#source").value = "simulator";
    }
  }
  const src = $("#source").value, g = cfg.garments.find(x => x.id === chosen("garment"));
  $("#sim").hidden = src !== "simulator";
  $("#record-field").hidden = src !== "saved";
  $("#live-consent").hidden = src !== "live";
  $("#live-agree").required = src === "live";
  $("#go").textContent = src === "saved" ? "Replay request" : "Try it on";
  $("#when").hidden = !$("#fault").value;
  $("#source-note").textContent = { simulator: "Runs on this server. It stands in for Clothsy so the checks can be tested.",
    live: "One Clothsy credit per render, two with a retry.", saved: `Choose from ${cfg.saved.length} real Clothsy results on drawn people. Each is a separate request. Other combinations switch to the simulator.` }[src];
  for (const o of $("#fault").options) {
    const need = cfg.faults.find(f => f.id === o.value)?.needs;
    o.disabled = need === "pattern" ? !!g?.plain : need === "plain" ? !g?.plain : false;
  }
  if ($("#fault").selectedOptions[0]?.disabled) { $("#fault").value = ""; $("#when").hidden = true; }
}

async function tryOn(e) {
  e?.preventDefault();
  const box = $("#result"), b = $("#go");
  $("#ask-error").textContent = "";
  b.disabled = true;
  const saved = $("#source").value === "saved";
  $("#caught").setAttribute("aria-pressed", saved && $("#record").value === "ana_breton_0");
  $("#shoulders").setAttribute("aria-pressed", $("#source").value === "simulator" && $("#fault").value === "narrow_shoulders");
  busy(box, saved ? "Checking the saved render" : "Rendering, then checking");
  try {
    show(box, await post("/api/tryon", { person: chosen("person"), garment: chosen("garment"), source: $("#source").value, saved_id: saved ? $("#record").value : null, fault: $("#fault").value || null,
      every_time: $("input[name=when]:checked").value === "every", loose: $("#loose").checked, seed: seed++ }));
    if (e && innerWidth < 800) box.scrollIntoView({ behavior: "smooth" });
  } catch (err) { box.innerHTML = `<p class="hint">No render to show.</p>`; $("#ask-error").textContent = err.message; }
  b.disabled = false;
}

let upKind;
function openUpload(kind) {
  upKind = kind;
  const p = kind === "person";
  $("#up-title").textContent = p ? "Use your own photo" : "Use a product photo";
  $("#up-text").textContent = p ? `Front-facing, from the knees up, arms a little away from the body. It stays in this server's memory for up to ${cfg.session_minutes} minutes after you stop using the page. It goes to Clothsy only if you choose Clothsy as the renderer.`
    : "One T-shirt or top, front view, on a plain background that contrasts with it.";
  $("#up-consent").hidden = !p;
  $("#up-form").reset(); $("#up-error").textContent = "";
  $("#up").showModal();
}
async function sendUpload(e) {
  if (e.submitter?.value !== "go") return;
  e.preventDefault();
  const f = $("#up-file").files[0], err = $("#up-error"), p = upKind === "person";
  if (!f) return err.textContent = "Choose an image file first.";
  if (p && !($("#up-agree").checked && $("#up-adult").checked)) return err.textContent = "Both confirmations are needed for a photo of a person.";
  const d = new FormData();
  d.set("file", f); d.set("kind", upKind); d.set("consent", $("#up-agree").checked); d.set("adult", $("#up-adult").checked);
  $("#up-go").disabled = true; err.textContent = "";
  try {
    const r = await post("/api/upload", d);
    $(p ? "#people" : "#garments").insertAdjacentHTML("afterbegin", pick(upKind, r.id, r.url, "Your photo", true, r.ai));
    if ($("#source").value === "saved") $("#source").value = "simulator";
    $("#live-agree").checked = false;
    $("#up").close(); syncAsk();
  } catch (x) { err.textContent = x.message; }
  $("#up-go").disabled = false;
}

// ---------- check your own ----------
async function preview(inp) {
  const s = inp.nextElementSibling, f = inp.files[0];
  s.classList.toggle("full", !!f);
  if (s.dataset.blob) URL.revokeObjectURL(s.dataset.blob);
  s.replaceChildren();
  let label = inp.name;
  if (inp.name === "result") {
    label = !f ? "Try-on result" : f === sampleFile ? "Simulated try-on" : "Uploaded try-on";
    if (f) {
      const data = new TextDecoder().decode(await f.slice(0, 12 * 1024 * 1024).arrayBuffer());
      if (inp.files[0] !== f) return;
      if (/trainedalgorithmicmedia/i.test(data)) label = AI;
    }
    $("#result-label").textContent = label;
  }
  if (f) {
    const img = new Image();
    img.alt = label;
    img.src = s.dataset.blob = URL.createObjectURL(f);
    s.append(img);
  } else s.textContent = "Choose a photo";
}
async function ownSample() {
  const f = $("#own-form"), err = $(".error", f);
  err.textContent = "";
  try {
    const r = await api("/api/case/dev/lighten_skin/4");
    for (const [name, url] of [["photo", r.photo], ["product", r.product], ["result", r.attempts[0].url]]) {
      const b = await (await fetch(url)).blob(), t = new DataTransfer();
      t.items.add(new File([b], name + ".jpg", { type: "image/jpeg" }));
      f.elements[name].files = t.files;
      if (name === "result") sampleFile = f.elements[name].files[0];
      await preview(f.elements[name]);
    }
    f.elements.consent.checked = f.elements.adult.checked = true;   // drawn person
  } catch (e) { err.textContent = e.message; }
}
async function ownCheck(e) {
  e.preventDefault();
  const f = e.target, err = $(".error", f), box = $("#own-result"), b = $(".primary", f);
  err.textContent = ""; b.disabled = true; busy(box, "Checking");
  try { const r = await post("/api/check", new FormData(f)); r.sample = f.elements.result.files[0] === sampleFile; show(box, r); box.scrollIntoView({ behavior: "smooth" }); } catch (x) { box.innerHTML = ""; err.textContent = x.message; }
  b.disabled = false;
}

// ---------- catalogue ----------
const ADV = { offer: "Offer", review: "Review first", hold: "Do not offer", error: "Could not render", running: "Checking" };
const CELL = { shown: "Passed", caution: "Unsure", held: "Held back", error: "Error" };
const CHK = { arms: "arm spacing", waist: "waist", hips: "hips", body: "body", face: "face", skin: "skin", pose: "pose", colour: "colour", pattern: "pattern", outfit: "outfit" };
async function runBatch(e) {
  e.preventDefault();
  const out = $("#batch-out"), err = $("#batch-error"), b = $(".primary", e.target), people = [...document.querySelectorAll("#batch-people input:checked")].map(i => i.value);
  err.textContent = ""; $("#csv").hidden = true;
  if (!people.length) return err.textContent = "Choose at least one person.";
  const source = $("#batch-source").value, files = [...$("#products").files], total = people.length * (files.length || cfg.garments.length);
  if (files.length > 12) return err.textContent = "Choose up to 12 product images.";
  if (source === "live" && !confirm(`This makes at least ${total} Clothsy renders, and up to ${total * 2} with retries. Continue?`)) return;
  b.disabled = true;
  try {
    const uploaded = new Map();
    for (const file of files) {
      const form = new FormData();
      form.set("kind", "garment"); form.set("file", file);
      const product = await post("/api/upload", form);
      uploaded.set(product.id, product);
    }
    const garments = files.length ? [...uploaded.keys()] : cfg.garments.map(g => g.id);
    const { id } = await post("/api/batch", { people, garments, loose: $("#batch-loose").checked, source, mistake_rate: +$("#rate").value, seed: 1 });
    let d;
    do {
      await new Promise(r => setTimeout(r, 600));
      d = await api("/api/batch/" + id);
      const n = k => d.rows.filter(r => r.advice === k).length;
      out.innerHTML = `<div class="sum">${d.done < d.total ? `<progress max="${d.total}" value="${d.done}"></progress><span>${d.done} of ${d.total} checked</span>`
        : `<strong>${n("offer")} of ${d.rows.length} garments can be offered.</strong><span>${n("review")} to review, ${n("hold")} not to offer${n("error") ? `, ${n("error")} could not render` : ""}.</span>`}</div>
        <p class="hint note">${d.source === "simulator" ? "Simulated renders with seeded mistakes. This shows how the workflow behaves and says nothing about Clothsy." : "AI-generated try-ons by Clothsy."}</p>
        <div class="scroll"><table><thead><tr><th>Garment</th><th>Advice</th>${people.map(p => `<th>${esc(cfg.people.find(x => x.id === p).label)}</th>`).join("")}</tr></thead><tbody>
        ${d.rows.map(r => `<tr><th scope="row"><div class="gar"><img src="${uploaded.get(r.garment)?.url || `/img/garment/${r.garment}.jpg`}" alt="${uploaded.get(r.garment)?.ai ? AI : ""}">${uploaded.get(r.garment)?.ai ? AI : ""}${esc(r.name)}</div></th><td><span class="pill ${r.advice}">${ADV[r.advice]}</span></td>
          ${people.map(p => { const c = r.cells[p]; return `<td>${c ? `<div class="cell" title="${esc(c.reasons.join(" "))}">${c.thumb ? `<img src="/api/batch/${id}/${c.thumb}.jpg" alt="${FROM[d.source]}">` : ""}<div>${CELL[c.status]}<small>${c.thumb ? FROM[d.source] : ""}</small><small>${c.status === "error" ? esc(c.reasons[0]) : [c.checks.map(k => CHK[k]).join(", "), c.attempts > 1 ? d.source === "simulator" ? "Simulated retry" : "Live retry" : ""].filter(Boolean).join(" · ")}</small></div></div>` : ""}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
    } while (d.done < d.total);
    $("#csv").href = `/api/batch/${id}/export.csv`; $("#csv").hidden = false;
  } catch (x) { err.textContent = x.message; }
  b.disabled = false;
}

// ---------- tests ----------
let tested;
async function tests() {
  if (tested) return;
  const out = $("#tests-out");
  try {
    const d = replay?.evaluation || await api("/api/evaluation"), c = d.clean, a = d.altered, pc = (x, n) => Math.round(x / n * 100) + "%", ci = v => v.map(x => Math.round(x * 100)).join("–") + "%";
    tested = true;
    $("#tests-lead").textContent = `${c.n + a.n} simulated renders on drawn people. No real photos were tested. The limits were set on ${d.calibration_n} other renders, with different drawn people and garment colours.`;
    const bar = f => `<div class="stack" role="img" aria-label="${f.changed} caught, ${f.unsure} unsure, ${f.matches} missed"><i class="c" style="width:${f.changed / f.n * 100}%"></i><i class="u" style="width:${f.unsure / f.n * 100}%"></i><i class="m" style="width:${f.matches / f.n * 100}%"></i></div>`;
    const wrong = d.cases.filter(x => x.fault ? x.outcome === "matches" : x.outcome === "changed"), soft = d.cases.filter(x => x.outcome === "unsure"), good = cfg.faults.map(f => d.cases.find(x => x.fault === f.id && x.outcomes[f.check] === "changed") || d.cases.find(x => x.fault === f.id && x.outcome === "changed")).filter(Boolean);
    const btn = x => `<button type="button" data-case="${x.id}">${x.fault ? esc(cfg.faults.find(f => f.id === x.fault).label) : "Faithful render"}<small>${esc(x.garment)}${x.fault ? `, strength ${Math.round(x.strength * 100)}%` : ""}</small></button>`;
    const saved = Object.values(d.saved_status), count = status => saved.filter(s => s === status).length;
    out.innerHTML = `${saved.length ? `<div class="saved-summary"><strong>Saved Clothsy requests on drawn people</strong>
      <p>${saved.length} separate requests · ${count("shown")} shown · ${count("caution")} unsure · ${count("held")} rejected</p>
      <p>Replay each request on the first tab. These verdicts are separate from the simulator scores below.</p></div>` : ""}
      <div class="two">
      <div class="score"><h3>Altered renders caught</h3><strong>${a.changed} of ${a.n}</strong><p>${pc(a.changed, a.n)}, 95% interval ${ci(a.caught_ci)}. ${a.unsure} more were marked unsure and ${a.matches} ${a.matches === 1 ? "was" : "were"} missed. The intended check flagged ${a.right_reason} cases. Other catches include shifts in arm spacing when a warp also moved the arms.</p></div>
      <div class="score"><h3>Faithful renders wrongly rejected</h3><strong>${c.changed} of ${c.n}</strong><p>${pc(c.changed, c.n)}, 95% interval ${ci(c.false_alarm_ci)}. ${c.unsure} more were marked unsure and ${c.matches} passed.</p></div></div>
      <h2>By kind of change</h2><p>“Caught” counts any change flag. “Intended” counts only the check targeted by the alteration. The tops cover the waist and hips, so those warps can only be caught through other visible changes. Mild and strong split each group at the middle of its range.</p>
      <div class="scroll"><table><thead><tr><th>Change made on purpose</th><th></th><th class="n">Caught</th><th class="n">Intended</th><th class="n">Unsure</th><th class="n">Missed</th><th class="n">Mild caught</th><th class="n">Strong caught</th></tr></thead><tbody>
      ${d.faults.map(f => `<tr><th scope="row">${esc(f.label)}</th><td>${bar(f)}</td><td class="n">${f.changed}/${f.n}</td><td class="n">${f.right_reason}</td><td class="n">${f.unsure}</td><td class="n">${f.matches}</td><td class="n">${f.mild.changed}/${f.mild.n}</td><td class="n">${f.strong.changed}/${f.strong.n}</td></tr>`).join("")}</tbody></table></div>
      <div class="key"><span><i style="background:#2c8a60"></i>Caught</span><span><i style="background:#e2b64f"></i>Unsure</span><span><i style="background:#c94a40"></i>Missed</span></div>
      <h2>Every mistake it made</h2><p>${wrong.length ? "Open a case to inspect its receipt." : "There were no misses or false alarms in this group."}</p><div class="cases">${wrong.map(btn).join("")}</div>
      ${soft.length ? `<h2>Marked unsure</h2><p>Open a receipt to see which measurements were inconclusive. Covered areas do not count as unsure.</p><div class="cases">${soft.map(btn).join("")}</div>` : ""}
      <h2>Examples caught</h2><p>Open an example to see the image and receipt.</p><div class="cases">${good.map(btn).join("")}</div>
      ${replay ? `<details><summary>Browse all saved test receipts</summary><div class="cases">${d.cases.map(btn).join("")}</div></details>` : ""}
      <h2>What this does not show</h2><p>All of these people, garments and mistakes are drawn or simulated by code in this project. The rates say how the checks behave on those images. They are not a measurement of Clothsy, and no real photos were tested.</p>`;
    out.querySelectorAll("[data-case]").forEach(b => b.onclick = async () => {
      const box = $("#case-out"); busy(box, "Opening this case"); $("#case").showModal();
      try { show(box, replay ? replay.cases[b.dataset.case] : await api("/api/case/" + b.dataset.case)); } catch (x) { box.textContent = x.message; }
    });
  } catch (x) { out.innerHTML = `<p class="error">${esc(x.message)}</p>`; }
}

function about() {
  const L = cfg.limits, row = (n, how, k, u) => `<tr><th scope="row">${n}</th><td>${how}</td><td class="n">${L[k][0]}${u}</td><td class="n">${L[k][1]}${u}</td></tr>`;
  $("#about").innerHTML = `<div class="intro"><h1>How it works</h1><p>Compare the original, product and render. Tested on drawn people only. No real photos were tested.</p></div>
  <div class="scroll"><table><thead><tr><th>Check</th><th>What is compared</th><th class="n">Matches up to</th><th class="n">Changed from</th></tr></thead><tbody>
  ${row("Shoulders and limbs", "Width of your outline at elbow height, plus shoulder joints", "body", "%")}${row("Arm spacing", "Distance between separate arm silhouettes at forearm or wrist height", "arms", "%")}${row("Waist narrowing", "Central outline between shoulders and hips", "waist_narrow", "%")}${row("Hip narrowing", "Central outline at hip height", "hips_narrow", "%")}${row("Face shape", "Face, jaw and mouth width against face height", "face", "%")}
  ${row("Skin tone", "Colour of cheeks and forehead (CIEDE2000)", "skin", " ΔE")}${row("Pose", "Angle of each arm segment", "pose", "°")}
  ${row("Garment colour", "Main fabric colour (CIEDE2000)", "colour", " ΔE")}${row("Pattern and print", "Best alignment with the product photo, and contrast kept", "pattern", "%")}
  ${row("Rest of your outfit", "Colour of the clothes on your legs, when they are in the photo (CIEDE2000)", "outfit", " ΔE")}</tbody></table></div>
  <p class="hint">Between the two limits the answer is “unsure”. Plain garments and fine pinstripes have their own limits.</p>
  <h2>New live and simulated requests</h2><ul><li>It passes: you see it with its receipt.</li><li>It is unsure: you see it with a caution.</li><li>A change triggers one more attempt. The simulator runs a simulated retry with the mistake switched off unless you choose “Every try”. Live mode requests a new Clothsy render. Saved requests replay individually. The better attempt is shown with its receipt or held back if it also failed.</li></ul>
  <h2>Keeping the comparison fair</h2><ul><li>Light: the background should not change, so it shows how the lighting drifted. That drift is removed before colours are compared.</li><li>Waist and hip outlines need visible skin or matching trousers in both images. If a top covers either view, the receipt says “Not checked” and that area has no vote. Ambiguous outlines, loose clothing around a measurable band and extra width outside the normal range give “unsure”. A change in arm spacing says nothing about the waist or hips underneath a top.</li><li>If the background was replaced, skin and fabric colour are marked unsure.</li></ul>
  <h2>Limits</h2><ul><li>It does not predict size or physical fit.</li><li>Use front-facing views of tops with arms apart. Side views, body depth and covered anatomy are outside these checks.</li><li>The limits come from simulated renders. They should be set again on real Clothsy renders before anyone relies on them.</li></ul>
  <h2>Your photos</h2><ul><li>Local session images expire after ${cfg.session_minutes} minutes without use or when you press “Delete my images now”.</li><li>${esc(policy || "This replay does not accept uploads.")}</li><li>The database keeps measurements and garment names. It keeps no images.</li></ul>
  <h2>Clothsy connection</h2><p>${cfg.live ? "A Clothsy key is set on this server, so live renders are available." : "Live rendering is off."} ${cfg.saved.length ? `${cfg.saved.length} real results are saved for replay.` : "No real Clothsy results have been recorded yet."}</p>`;
}

// ---------- start ----------
async function start() {
  if (replay) return startReplay();
  busy($("#result"), "Setting up the mirror");
  try { cfg = await api("/api/config"); } catch (e) { $("#result").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("#people").innerHTML = cfg.people.map((p, i) => pick("person", p.id, `/img/person/${p.id}.jpg`, p.label, !i)).join("");
  $("#garments").innerHTML = cfg.garments.map(g => pick("garment", g.id, `/img/garment/${g.id}.jpg`, g.name, g.id === "sun-print")).join("");
  const first = cfg.saved.find(r => r.id === "ana_breton_0") || cfg.saved[0];
  $("#record").innerHTML = cfg.saved.map(r => `<option value="${esc(r.id)}">${esc(cfg.people.find(p => p.id === r.person)?.label)} · ${esc(r.title)} · ${esc(r.recorded)} · ${esc(r.id)}</option>`).join("");
  const live = cfg.live ? "" : "disabled";
  $("#source").innerHTML = `<option value="simulator">Local simulator</option><option value="live" ${live}>Clothsy${cfg.live ? "" : " (no key set)"}</option><option value="saved" ${cfg.saved.length ? "" : "disabled"}>Saved Clothsy results${cfg.saved.length ? "" : " (none yet)"}</option>`;
  $("#batch-source").innerHTML = `<option value="simulator">Local simulator</option><option value="live" ${live}>Clothsy${cfg.live ? "" : " (no key set)"}</option>`;
  $("#fault").innerHTML = `<option value="">Do the job properly</option>` + cfg.faults.map(f => `<option value="${f.id}" ${f.id === "narrow_shoulders" ? "selected" : ""}>${esc(f.label)}</option>`).join("");
  $("#batch-people").innerHTML = cfg.people.map((p, i) => `<label><input type="checkbox" value="${p.id}" ${i < 3 ? "checked" : ""}><span>${esc(p.label)}</span></label>`).join("");
  $("#caught").hidden = !first;
  function example(saved) {
    $("#source").value = saved ? "saved" : "simulator";
    if (saved) selectRecord(first);
    else {
      $("#ask input[value=ana]").checked = $("#ask input[value=sun-print]").checked = $("#ask input[value=first]").checked = true;
      $("#fault").value = "narrow_shoulders";
    }
    $("#loose").checked = false;
    syncAsk(); tryOn();
  }
  $("#caught").onclick = () => example(true);
  $("#shoulders").onclick = () => example(false);
  $("#ask").onsubmit = tryOn; $("#ask").onchange = syncAsk;
  document.querySelectorAll("[data-upload]").forEach(b => b.onclick = () => openUpload(b.dataset.upload));
  $("#up-form").onsubmit = sendUpload;
  $("#own-form").onsubmit = ownCheck; $("#own-sample").onclick = ownSample;
  document.querySelectorAll(".drop input").forEach(i => i.onchange = () => {
    if (i.name !== "product") $("#own-form").elements.consent.checked = $("#own-form").elements.adult.checked = false;
    preview(i);
  });
  $("#batch-form").onsubmit = runBatch;
  $("#batch-source").onchange = () => {
    const live = $("#batch-source").value === "live";
    $("#batch-consent").hidden = !live;
    $("#batch-agree").checked = false;
    $("#batch-agree").required = $("#rate-field").hidden = live;
  };
  $("#products").onchange = () => {
    $("#batch-agree").checked = false;
    const n = $("#products").files.length;
    $("#rate").value = n ? "0" : "0.3";
    $("#batch-form .primary").textContent = n ? `Run ${n} uploaded` : "Run catalogue";
  };
  $("#case .close").onclick = () => $("#case").close();
  $("#wipe").onclick = async () => {
    try {
      const r = await api("/api/session", { method: "DELETE" });
      $("#privacy-line").textContent = r.deleted ? `Deleted ${r.deleted} image${r.deleted > 1 ? "s" : ""}.` : "There were no images to delete.";
      document.querySelectorAll('.pick input[value^="upload:"]').forEach(i => i.closest(".pick").remove());
      for (const n of ["person", "garment"]) if (!chosen(n)) $(`#ask input[name=${n}]`).checked = true;
      $("#batch-out").innerHTML = ""; $("#csv").hidden = true; $("#products").value = ""; $("#products").onchange();
      $("#own-result").innerHTML = ""; $("#result").innerHTML = `<p class="hint">Your images are deleted. Choose a person and a garment to start again.</p>`; $("#own-form").reset(); document.querySelectorAll(".drop input").forEach(preview); syncAsk();
    } catch (e) { $("#privacy-line").textContent = e.message; }
  };
  about(); route(); example(!!first);
}
function startReplay() {
  cfg = replay.cfg;
  const menu = $("#record");
  menu.innerHTML = replay.saved.map((r,i) => `<option value="${i}">${esc(r.recording.id)} · ${esc(r.recording.title)} · ${esc(r.recording.recorded)}</option>`).join("");
  menu.onchange = () => show($("#result"), replay.saved[+menu.value]);
  $("#case .close").onclick = () => $("#case").close();
  about(); route(); menu.onchange();
}
start();
