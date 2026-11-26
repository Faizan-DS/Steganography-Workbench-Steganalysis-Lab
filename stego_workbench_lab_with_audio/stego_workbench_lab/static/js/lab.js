// Steganalysis Lab behaviour.
import { $, $$, api, toast, loggedToast, esc, downloadBlob } from "./app.js";
import { CoverPicker } from "./picker.js";
import { gaugeSVG, sweepGauge, distributionHTML, heatmapHTML } from "./charts.js";

const S = { fn: "scan", sus: null, clean: null, result: null, saved: false, ids: null };
const HINTS = {
  scan: "Scan for Stego: a quick verdict and score.",
  steganalysis: "Steganalysis: full score plus a card for every enabled check.",
  detailed: "Detailed Analysis: adds a per-region heat map and clean-versus-stego pixel statistics.",
};
const sus = CoverPicker("pick-sus", (i) => { S.sus = i; });
const clean = CoverPicker("pick-clean", (i) => { S.clean = i; });
$$("#fn-seg button").forEach((b) => b.addEventListener("click", () => {
  S.fn = b.dataset.fn; $$("#fn-seg button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
  $("#fn-hint").textContent = HINTS[S.fn];
}));
$("#cmp-on").addEventListener("change", (e) => { $("#cmp-box").hidden = !e.target.checked; });
$$("#chan button").forEach((b) => b.addEventListener("click", () => {
  $$("#chan button").forEach((x) => x.classList.toggle("on", x === b));
  if (S.result) $("#plane").src = S.result.bit_planes[b.dataset.ch];
}));

const RISK_CLS = { Low: "ok", Moderate: "wn", High: "er" };
function render(d) {
  S.result = d; S.saved = d.saved; S.ids = d.saved ? { run_id: d.run_id, report_id: d.report_id } : null;
  $("#gauge").innerHTML = gaugeSVG(d.score, d.risk); sweepGauge($("#gauge"));
  $("#score").textContent = d.score;
  const rk = $("#risk"); rk.className = `badge lg ${RISK_CLS[d.risk]}`; rk.innerHTML = `<svg class="ic" aria-hidden="true"><use href="#i-${d.risk === "Low" ? "check-c" : "warn"}"/></svg>${d.risk === "High" ? "High Anomaly" : d.risk === "Moderate" ? "Moderate Risk" : "Low Risk"}`;
  const cards = $("#cards");
  cards.hidden = d.mode === "scan";
  cards.innerHTML = d.checks.map((c) => `<div class="card pad-s col" style="gap:8px;box-shadow:none;background:var(--sf2)"><b>${esc(c.name)}</b><span class="badge ${c.status === "Flagged" ? "er" : c.status === "Moderate" ? "wn" : "ok"}" style="align-self:flex-start">${esc(c.status)} · ${esc(c.headline)}</span><div class="t2 sm">${esc(c.detail)}</div><div class="mono sm mu">Weight ${(c.weight * 100).toFixed(0)}% · sub-score ${(c.score * 100).toFixed(0)}%</div></div>`).join("");
  const cmp = d.compare;
  $("#cmp-res").hidden = !cmp;
  if (cmp) $("#cmp-res-t").textContent = cmp.comparable
    ? `Versus ${cmp.clean_label}: ${cmp.changed_pixel_pct}% of pixels differ, max change ${cmp.max_abs_diff} level${cmp.max_abs_diff === 1 ? "" : "s"}${cmp.lsb_only ? " (least-significant bit only)" : ""}. Clean reference scores ${cmp.clean_score}%.`
    : cmp.message;
  $("#evidence").hidden = false;
  const ch = $("#chan .on").dataset.ch; $("#plane").src = d.bit_planes[ch];
  $("#dist").innerHTML = distributionHTML(d.distribution);
  $("#heat-box").hidden = !d.heatmap; if (d.heatmap) $("#heat").innerHTML = heatmapHTML(d.heatmap);
  $("#actions").hidden = false; syncActions();
}
function syncActions() {
  const rep = $("#view-report"), save = $("#save-btn");
  if (S.saved) { rep.href = `/report/${S.ids.report_id}`; rep.removeAttribute("aria-disabled"); rep.style.opacity = ""; save.disabled = true; save.textContent = "Saved to History"; }
  else { rep.href = "#"; rep.setAttribute("aria-disabled", "true"); rep.style.opacity = ".45"; save.disabled = false; save.textContent = "Save to History"; }
}
$("#view-report").addEventListener("click", (e) => { if (!S.saved) { e.preventDefault(); toast("info", "Save to History first", "Auto-save is off. Save this run to generate its report."); } });
$("#save-btn").addEventListener("click", async () => {
  try { const d = await api("/api/lab/save", { method: "POST", json: { details: S.result.details, operation: S.result.operation } }); S.saved = true; S.ids = d; syncActions(); loggedToast(d); } catch (e) { /* toast */ }
});
$("#export-json").addEventListener("click", () => {
  const { bit_planes, ...rest } = S.result; downloadBlob(`forensics_${Date.now()}.json`, JSON.stringify(rest, null, 2));
});

$("#run-btn").addEventListener("click", async () => {
  const err = $("#lab-err"); err.hidden = true;
  const show = (m) => { err.hidden = false; $(".msg", err).textContent = m; };
  if (!S.sus) return show("Select an image to inspect.");
  const checks = $$('.chk input[type=checkbox][value]').filter((c) => c.checked).map((c) => c.value);
  if (!checks.length) return show("Select at least one detection check.");
  if ($("#cmp-on").checked && !S.clean) return show("Select a clean reference image or turn off the comparison.");
  const btn = $("#run-btn"), lab = btn.lastElementChild; btn.disabled = true; lab.textContent = "Analyzing";
  $("#res-empty").hidden = true; $("#res").hidden = true; $("#res-skel").hidden = false;
  try {
    const d = await api("/api/lab/analyze", { method: "POST", json: { image: S.sus.ref, clean: $("#cmp-on").checked ? S.clean.ref : null, checks, mode: S.fn }, silent: true });
    $("#res").hidden = false; render(d);
    if (d.saved) loggedToast(d); else toast("info", "Analysis complete", "Auto-save is off. Use Save to History to keep this run.");
  } catch (e) { $("#res-empty").hidden = false; show(e.message); }
  finally { $("#res-skel").hidden = true; btn.disabled = false; lab.textContent = "Run Analysis"; }
});

(async function init() {
  const q = new URLSearchParams(location.search);
  if (["scan", "steganalysis", "detailed"].includes(q.get("mode"))) $(`#fn-seg [data-fn="${q.get("mode")}"]`).click();
  const ref = q.get("image") || q.get("ref");
  if (ref) await sus.selectRef(ref); else await sus.selectRef("sample:texture");
  if (q.get("clean")) { $("#cmp-on").checked = true; $("#cmp-box").hidden = false; await clean.selectRef(q.get("clean")); }
})();
