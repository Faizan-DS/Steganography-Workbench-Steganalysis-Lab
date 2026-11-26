// Workbench: embed, extract, stress-test.
import { $, $$, api, toast, loggedToast, esc, ICON, fmtBytes, nf, downloadBlob, copyText } from "./app.js";
import { CoverPicker } from "./picker.js";

const root = $("#wb");
const threshold = parseFloat(root.dataset.threshold) || 50;
const S = { mode: "embed", cover: null, method: root.dataset.defaultMethod || "sequential", ptype: "text", file: null, fileHash: "",
  last: null, extract: null, stressCover: null, xmode: "known", lastReceipt: null, busy: false };
const METHOD_LABEL = { sequential: "Sequential LSB", prng: "Key-Randomized PRNG LSB", redundant: "Redundant / Majority-Vote" };

const embedPicker = CoverPicker("pick-embed", (i) => { S.cover = i; refreshEmbed(); });
const extractPicker = CoverPicker("pick-extract", (i) => { S.extract = { ref: i.ref, label: i.label }; $("#ex-selected").textContent = `Selected: ${i.label}`; });
const stressPicker = CoverPicker("pick-stress", (i) => { S.stressCover = i; });

// ------------------------------------------------------------------ mode tabs
function setMode(m) {
  S.mode = m;
  $$("#mode-tabs button").forEach((b) => { const on = b.dataset.mode === m; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  ["embed", "extract", "stress"].forEach((k) => { $("#panel-" + k).hidden = k !== m; });
  $$("[data-mode-card]").forEach((c) => { c.classList.toggle("on", c.dataset.modeCard === m); });
  const u = new URL(location); u.searchParams.set("tab", m); history.replaceState(null, "", u);
}
$$("#mode-tabs button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
$$("[data-mode-card]").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.modeCard)));

// ------------------------------------------------------------------ embed state
const keyEl = $("#passkey");
function payloadBytes() {
  if (S.ptype === "file") return S.file ? S.file.size + S.file.name.length + 1 : 0;
  return new TextEncoder().encode($("#payload-text").value).length;
}
function capFor(method) { return S.cover?.capacity?.[method] ?? 0; }
function refreshEmbed() {
  const m = S.method, cap = capFor(m), used = payloadBytes();
  $$("#schemes .scheme").forEach((b) => { const on = b.dataset.method === m; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
  const pct = cap ? (used / cap) * 100 : 0;
  $("#cap-text").textContent = S.cover ? `Maximum capacity: ${nf(cap)} bytes` : "Maximum capacity: —";
  $("#cap-used").textContent = S.cover ? `${nf(used)} B used (${pct < 0.01 && used ? "<0.01" : pct.toFixed(2)}%)` : "—";
  const bar = $("#cap-bar"); bar.style.setProperty("--v", Math.min(pct / 100, 1) || 0);
  bar.className = `bar ${pct > 100 ? "bad" : pct >= threshold ? "warn" : ""}`;
  const over = S.cover && used > cap;
  $("#err-capacity").hidden = !over;
  if (over) $("#err-capacity-msg").textContent = `Payload exceeds capacity (${nf(used)} B > ${nf(cap)} B). Embed disabled.`;
  const high = S.cover && !over && pct >= threshold;
  $("#warn-util").hidden = !high;
  if (high) $("#warn-util-msg").textContent = `High distortion risk: utilization is ${pct.toFixed(1)}%, above your ${threshold}% threshold. A fuller image is easier for the Lab to flag.`;
  $("#cap-note").textContent = !S.cover ? "Select a cover image to compute capacity" : over ? "Reduce the payload or pick a larger image" : high ? "Above the distortion threshold" : "Low distortion risk · Imperceptible delta";
  const needKey = m === "prng" && !keyEl.value;
  $("#warn-params").hidden = !needKey;
  const noPayload = S.ptype === "text" ? !$("#payload-text").value : !S.file;
  const ready = S.cover && !over && !needKey && !noPayload;
  $("#embed-btn").disabled = !ready || S.busy;
  const st = (n, c) => { const e = $(`[data-step="${n}"]`); e.className = `step ${c}`; };
  st(1, S.cover ? "done" : "cur"); st(2, S.cover ? "done" : ""); st(3, needKey ? "warn" : S.cover ? "done" : "");
  st(4, ready ? "cur" : "");
  $("#p-text-meta").textContent = `UTF-8 encoded with CRC32 header · ${$("#payload-text").value.length} chars · ${nf(new TextEncoder().encode($("#payload-text").value).length)} bytes`;
}
$$("#schemes .scheme").forEach((b) => b.addEventListener("click", () => { S.method = b.dataset.method; refreshEmbed(); }));
$("#payload-text").addEventListener("input", refreshEmbed);
keyEl.addEventListener("input", refreshEmbed);
$("#pk-eye").addEventListener("click", (e) => { const s = keyEl.type === "password"; keyEl.type = s ? "text" : "password"; e.currentTarget.innerHTML = ICON(s ? "eye-off" : "eye"); e.currentTarget.setAttribute("aria-label", s ? "Hide passkey" : "Show passkey"); });
$("#pk-gen").addEventListener("click", () => {
  const a = new Uint8Array(9); crypto.getRandomValues(a);
  keyEl.value = [...a].map((b) => "abcdefghjkmnpqrstuvwxyz23456789"[b % 31]).join("").replace(/(.{3})(?=.)/g, "$1-");
  keyEl.type = "text"; refreshEmbed(); toast("info", "Random key generated", "Copy it somewhere safe. You need it to extract.", 4000);
});
$$("#ptype button").forEach((b) => b.addEventListener("click", () => {
  S.ptype = b.dataset.ptype;
  $$("#ptype button").forEach((x) => x.classList.toggle("on", x === b));
  $("#p-text").hidden = S.ptype !== "text"; $("#p-file").hidden = S.ptype !== "file"; refreshEmbed();
}));
$("#payload-file").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  if (f.size > 5 * 1024 * 1024) { toast("error", "Payload file is too large", "The maximum is 5 MB."); e.target.value = ""; return; }
  S.file = f;
  $("#p-file-info").hidden = false; $("#pf-name").textContent = f.name; $("#pf-size").textContent = fmtBytes(f.size); $("#pf-hash").textContent = "SHA-256: computing…";
  try { const h = await crypto.subtle.digest("SHA-256", await f.arrayBuffer()); S.fileHash = [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, "0")).join(""); $("#pf-hash").textContent = `SHA-256: ${S.fileHash}`; } catch (er) { $("#pf-hash").textContent = "SHA-256: unavailable in this browser"; }
  refreshEmbed();
});
$("#embed-reset").addEventListener("click", () => {
  $("#payload-text").value = ""; keyEl.value = ""; S.file = null; $("#payload-file").value = ""; $("#p-file-info").hidden = true;
  $("#embed-result").hidden = true; $("#embed-empty").hidden = false; $("#embed-badge").hidden = true; refreshEmbed();
});

// compare slider
(function () {
  const box = $("#cmp"), h = $("#cmp-h");
  const set = (pct) => box.style.setProperty("--p", Math.min(100, Math.max(0, pct)) + "%");
  const move = (e) => { const r = box.getBoundingClientRect(); set(((e.clientX - r.left) / r.width) * 100); };
  box.addEventListener("pointerdown", (e) => { box.setPointerCapture(e.pointerId); move(e); box.onpointermove = move; });
  box.addEventListener("pointerup", () => { box.onpointermove = null; });
  h.addEventListener("keydown", (e) => { const cur = parseFloat(getComputedStyle(box).getPropertyValue("--p")) || 50; if (e.key === "ArrowLeft") set(cur - 5); if (e.key === "ArrowRight") set(cur + 5); });
})();

$("#embed-btn").addEventListener("click", async () => {
  if (S.busy) return; S.busy = true; refreshEmbed();
  const btn = $("#embed-btn"); btn.firstElementChild.nextElementSibling.textContent = "Embedding";
  $("#embed-empty").hidden = true; $("#embed-result").hidden = true; $("#embed-skel").hidden = false; $("#embed-badge").hidden = true;
  const form = new FormData();
  form.append("cover", S.cover.ref); form.append("method", S.method); form.append("key", keyEl.value); form.append("payload_type", S.ptype);
  if (S.ptype === "file") form.append("payload_file", S.file); else form.append("text", $("#payload-text").value);
  try {
    const d = await api("/api/embed", { method: "POST", form, silent: true });
    S.last = { ref: d.output.ref, label: d.output.label, url: d.output.url, method: S.method, key: keyEl.value, cover: S.cover };
    S.lastReceipt = d.receipt;
    $("#cmp-a").src = d.original_url; $("#cmp-b").src = d.output.url; $("#cmp").style.setProperty("--p", "50%");
    $("#m-mse").textContent = d.metrics.mse.toFixed(4); $("#m-psnr").textContent = d.metrics.psnr_db === null ? "∞" : d.metrics.psnr_db.toFixed(2);
    $("#m-util").textContent = `${d.metrics.utilization_pct}%`; $("#m-ms").textContent = `${d.metrics.exec_ms} ms`;
    $("#t-mse").innerHTML = "MSE"; $("#out-warn").hidden = !d.warning;
    $("#dl-stego").href = `${d.output.url}?download=1&as=${encodeURIComponent(d.output.label)}`; $("#dl-stego").setAttribute("download", d.output.label);
    $("#embed-result").hidden = false; $("#embed-badge").hidden = false; $("#embed-done").hidden = false;
    $("#embed-result .cmp").scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    loggedToast(d); if (d.warning) toast("warning", "High distortion risk", `Utilization ${d.metrics.utilization_pct}% is above your ${d.threshold}% threshold.`);
    setLast();
  } catch (e) {
    $("#embed-empty").hidden = false;
    if (e.data?.code === "capacity") { $("#err-capacity").hidden = false; $("#err-capacity-msg").textContent = e.message; toast("error", "Payload exceeds capacity", esc(e.message)); }
    else if (e.data?.code === "params") { toast("warning", "Parameters incomplete", esc(e.message)); }
    else if (e.data?.code === "offline") toast("error", e.message);
    else toast("error", e.message);
  } finally { $("#embed-skel").hidden = true; S.busy = false; btn.firstElementChild.nextElementSibling.textContent = "Embed Payload"; refreshEmbed(); }
});
$("#dl-receipt").addEventListener("click", () => downloadBlob(`receipt_${S.lastReceipt.report_id}.json`, JSON.stringify(S.lastReceipt, null, 2)));
$("#to-extract").addEventListener("click", () => { useLast(); setMode("extract"); });
$("#to-lab").addEventListener("click", () => { location.href = `/lab?image=${encodeURIComponent(S.last.ref)}&clean=${encodeURIComponent(S.last.cover.ref)}`; });

// ------------------------------------------------------------------ extract
function setLast() {
  if (!S.last) return;
  $("#last-thumb").src = S.last.url; $("#last-thumb").hidden = false;
  $("#last-meta").textContent = `${S.last.label} · ${METHOD_LABEL[S.last.method]}`; $("#use-last").disabled = false;
}
function useLast() {
  if (!S.last) return;
  S.extract = { ref: S.last.ref, label: S.last.label };
  $("#ex-selected").textContent = `Selected: ${S.last.label} (last generated output)`;
  $("#ex-method").value = S.last.method; $("#ex-key").value = S.last.key || "";
}
$("#use-last").addEventListener("click", useLast);
$$("#ex-mode button").forEach((b) => b.addEventListener("click", () => {
  S.xmode = b.dataset.xmode; $$("#ex-mode button").forEach((x) => x.classList.toggle("on", x === b));
  $("#known-fields").hidden = S.xmode !== "known"; $("#brute-fields").hidden = S.xmode !== "brute";
}));
$("#ex-btn").addEventListener("click", async () => {
  if (!S.extract) { toast("warning", "Choose an image first", "Use the last stego output or pick an image."); return; }
  const btn = $("#ex-btn"), label = btn.lastElementChild; label.textContent = "Extracting"; btn.disabled = true;
  ["ex-empty", "ex-ok", "ex-fail", "log-box", "ex-badge"].forEach((i) => { $("#" + i).hidden = true; });
  $("#ex-prog").hidden = false; $("#ex-prog-t").textContent = S.xmode === "brute" ? "Trying methods and keys" : "Reading hidden bits"; $("#ex-prog-p").textContent = "";
  $("#ex-bar").style.setProperty("--v", ".15"); const tick = setInterval(() => { const v = parseFloat($("#ex-bar").style.getPropertyValue("--v")); $("#ex-bar").style.setProperty("--v", Math.min(v + (0.9 - v) * 0.2, 0.9)); }, 250);
  try {
    const d = await api("/api/extract", { method: "POST", json: { image: S.extract.ref, mode: S.xmode, method: $("#ex-method").value, key: $("#ex-key").value, wordlist: $("#ex-words").value }, silent: true });
    $("#ex-bar").style.setProperty("--v", 1); $("#ex-prog-p").textContent = `Attempts: ${d.attempts.length} / ${d.attempts.length}`;
    if (S.xmode === "brute" || d.attempts.length > 1) {
      $("#log-box").hidden = false;
      $("#log-body").innerHTML = d.attempts.map((a) => `<tr><td>${esc(a.method)}</td><td class="mono">${esc(a.key)}</td><td><span class="badge ${a.result.startsWith("Match") ? "ok" : "er"}">${a.result.startsWith("Match") ? ICON("check") : ICON("x")}${esc(a.result)}</span></td><td class="mono r">${a.ms} ms</td></tr>`).join("");
    }
    if (d.found) {
      $("#ex-ok").hidden = false; $("#ex-badge").hidden = false; $("#ex-badge").innerHTML = `${ICON("check-c")}Checksum Valid · ${esc(d.method_label)}`;
      $("#ex-text-box").hidden = d.kind !== "text"; $("#ex-file-box").hidden = d.kind !== "file";
      if (d.kind === "text") { $("#ex-text").textContent = d.text; $("#ex-copy").onclick = () => copyText(d.text); }
      else { $("#ex-fname").textContent = d.filename; $("#ex-fsize").textContent = fmtBytes(d.bytes); $("#ex-fhash").textContent = `SHA-256: ${d.sha256}`; $("#ex-dl").href = d.download; }
      if (S.xmode === "brute") toast("success", "Payload found", `Method: ${esc(d.method_label)}${d.key ? ` · key: <span class="mono">${esc(d.key)}</span>` : ""}`);
    } else { $("#ex-fail").hidden = false; $("#ex-fail-msg").textContent = d.message; }
    loggedToast(d);
  } catch (e) { $("#ex-empty").hidden = false; if (e.data?.code === "params") toast("warning", "Choose a method", e.message); }
  finally { clearInterval(tick); setTimeout(() => { $("#ex-prog").hidden = true; }, 500); btn.disabled = false; label.textContent = "Extract"; }
});

// ------------------------------------------------------------------ stress
$$("#dcards .dcard").forEach((c) => {
  const cb = $("input[type=checkbox]", c), rg = $("input[type=range]", c), v = $("[data-val]", c);
  const fmts = { jpeg: (x) => `Q = ${x}`, resize: (x) => `${x}%`, gaussian: (x) => `σ = ${x}`, saltpepper: (x) => `${x}% of pixels`, crop: (x) => `${x}% of rows` };
  rg.addEventListener("input", () => { v.textContent = fmts[c.dataset.kind](parseFloat(rg.value)); });
  cb.addEventListener("change", () => c.classList.toggle("on", cb.checked));
});
const MCOL = { sequential: "#94A3B8", prng: "var(--ac2)", redundant: "var(--ac)" };
$("#st-btn").addEventListener("click", async () => {
  const err = $("#st-err"); err.hidden = true;
  if (!S.stressCover) { err.hidden = false; $(".msg", err).textContent = "Select a cover image first."; return; }
  const tests = $$("#dcards .dcard").filter((c) => $("input[type=checkbox]", c).checked).map((c) => ({ kind: c.dataset.kind, value: parseFloat($("input[type=range]", c).value) }));
  if (!tests.length) { err.hidden = false; $(".msg", err).textContent = "Select at least one distortion."; return; }
  const btn = $("#st-btn"), label = btn.lastElementChild; btn.disabled = true; label.textContent = "Running";
  $("#st-empty").hidden = true; $("#st-out").hidden = true; $("#st-skel").hidden = false;
  try {
    const d = await api("/api/stress", { method: "POST", json: { cover: S.stressCover.ref, text: $("#st-text").value, key: $("#st-key").value, primary: $("#st-primary").value, tests }, silent: true });
    const cell = (r) => `<span class="badge ${r.pass ? "ok" : "er"}">${r.pass ? ICON("check") : ICON("x")}${r.pass ? "PASS" : "FAIL"}</span> <span class="mono sm">${r.ber_pct.toFixed(1)}%</span>`;
    $("#st-body").innerHTML = d.rows.map((r) => `<tr><td>${esc(r.label)}</td><td class="mono">${esc(r.param)}</td><td>${cell(r.results.sequential)}</td><td>${cell(r.results.prng)}</td><td>${cell(r.results.redundant)}</td><td class="r"><a class="lnk" href="${r.image.url}?download=1&as=${encodeURIComponent(r.image.label)}">Download</a></td></tr>`).join("");
    $("#st-bars").innerHTML = `<div class="row sm mu">${Object.keys(MCOL).map((m) => `<span class="row" style="gap:6px"><i class="dot-s" style="background:${MCOL[m]}"></i>${METHOD_LABEL[m]}</span>`).join("")}</div>` +
      d.rows.map((r) => `<div class="col" style="gap:6px"><div class="sm"><b>${esc(r.label)}</b> <span class="mono mu">${esc(r.param)}</span></div>${Object.keys(MCOL).map((m) => `<div class="berrow"><span class="nm sm">${METHOD_LABEL[m]}</span><div class="bar" role="img" aria-label="${METHOD_LABEL[m]} BER ${r.results[m].ber_pct}%"><i style="--v:${Math.max(r.results[m].ber_pct / 100, 0.004)};background:${MCOL[m]}"></i></div><span class="vl mono sm">${r.results[m].ber_pct.toFixed(1)}%</span></div>`).join("")}</div>`).join("");
    const first = d.rows[0].image; $("#st-dl").href = `${first.url}?download=1&as=${encodeURIComponent(first.label)}`; $("#st-dl").setAttribute("download", first.label);
    $("#st-out").hidden = false; loggedToast(d);
  } catch (e) { $("#st-empty").hidden = false; err.hidden = false; $(".msg", err).textContent = e.message; }
  finally { $("#st-skel").hidden = true; btn.disabled = false; label.textContent = "Run Stress-Test"; }
});

// ------------------------------------------------------------------ presets from other pages
(async function init() {
  const q = new URLSearchParams(location.search);
  if (["embed", "extract", "stress"].includes(q.get("tab"))) setMode(q.get("tab")); else setMode("embed");
  if (["sequential", "prng", "redundant"].includes(q.get("method"))) { S.method = q.get("method"); $("#ex-method").value = S.method; }
  const ref = q.get("cover") || q.get("image");
  const prefill = q.get("text"); if (prefill) $("#payload-text").value = prefill;
  if (ref) { await embedPicker.selectRef(ref); await stressPicker.selectRef(ref); if (S.mode === "extract") { await extractPicker.selectRef(ref); } }
  else if (!S.cover) { await embedPicker.selectRef("sample:gradient"); stressPicker.selectRef("sample:texture"); }
  refreshEmbed();
})();
