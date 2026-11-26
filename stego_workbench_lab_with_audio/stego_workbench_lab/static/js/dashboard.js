// Dashboard: metrics, history, reports, profile and settings.
import { $, $$, api, toast, modal, confirmDialog, esc, ICON, fmtTs, relTime, jsonView, downloadBlob, applyTheme, nf } from "./app.js";
import { lineChart, donut } from "./charts.js";

const TABS = ["metrics", "history", "reports", "settings"];
let loaded = {}, view = "table", runsCache = [];

function setTab(t) {
  if (!TABS.includes(t)) t = "metrics";
  $$("#tabs button").forEach((b) => { const on = b.dataset.tab === t; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  TABS.forEach((k) => { $("#tab-" + k).hidden = k !== t; });
  history.replaceState(null, "", t === "metrics" ? location.pathname : `#${t}`);
  ({ metrics: loadMetrics, history: loadHistory, reports: loadReports, settings: loadSettings })[t]();
}
$$("#tabs button").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
$$("[data-goto]").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.goto)));
addEventListener("hashchange", () => setTab(location.hash.slice(1)));

// ---------------------------------------------------------------- metrics
const opsRow = (r) => `<tr><td class="mono">${fmtTs(r.created_at)}</td><td>${esc(r.module)}</td><td>${esc(r.operation)}</td><td class="mono">${esc(r.filename)}</td><td class="mono">${metric(r)}</td></tr>`;
function metric(r) {
  if (r.metric_value === null || r.metric_value === undefined) return r.metric_label === "PSNR dB" ? "∞ dB" : "—";
  return { "PSNR dB": `${r.metric_value.toFixed(2)} dB`, "Score %": `Score ${r.metric_value}%`, "Avg BER %": `BER ${r.metric_value}%`, Attempts: `${r.metric_value} attempt${r.metric_value === 1 ? "" : "s"}` }[r.metric_label] || String(r.metric_value);
}
async function loadMetrics() {
  const [{ stats: s }, { runs }] = await Promise.all([api("/api/stats"), api("/api/runs")]);
  const k = (label, v, note) => `<div class="card kpi rise"><div class="mu sm" style="font-weight:500">${label}</div><div class="v mono">${v}</div><div class="mu sm">${note}</div></div>`;
  $("#kpis").innerHTML = [
    k("Total Embeds", nf(s.embeds), "Workbench"), k("Total Extractions", nf(s.extractions), "Workbench"), k("Stress-Tests", nf(s.stress), "Workbench"),
    k("Lab Scans", nf(s.scans), "Steganalysis"), k("Avg PSNR", s.avg_psnr === null ? "—" : `${s.avg_psnr} dB`, "Across embeds"), k("Avg Detection", s.avg_detection === null ? "—" : `${s.avg_detection}%`, "Across lab scans"),
  ].join("");
  lineChart($("#line"), s.series); $("#line-sub").textContent = `Last 14 days · ${nf(s.series.reduce((a, d) => a + d.runs, 0))} runs`;
  donut($("#donut"), [{ label: "Workbench", value: s.modules.Workbench, color: "var(--ac)" }, { label: "Lab", value: s.modules.Lab, color: "var(--ac2)" }]);
  $("#recent").innerHTML = runs.length ? `<table><thead><tr><th>Timestamp</th><th>Module</th><th>Operation</th><th>Filename</th><th>Key Metric</th></tr></thead><tbody>${runs.slice(0, 5).map(opsRow).join("")}</tbody></table>` : `<div class="empty">${ICON("clock", "xl")}<b>No runs yet</b><span class="sm">Embed, extract, stress-test or scan an image and it shows up here.</span><a class="btn pri" href="/workbench">Open Workbench</a></div>`;
}

// ---------------------------------------------------------------- history
async function loadHistory() {
  const mod = $("#f-mod").value, q = $("#f-q").value.trim();
  $("#hist").innerHTML = `<div class="skel" style="height:140px"></div>`;
  const { runs } = await api(`/api/runs?module=${encodeURIComponent(mod)}&q=${encodeURIComponent(q)}`);
  runsCache = runs; renderHistory();
}
function renderHistory() {
  const box = $("#hist");
  if (!runsCache.length) { box.innerHTML = `<div class="empty">${ICON("clock", "xl")}<b>No runs match</b><span class="sm">Try clearing the filters, or run something in the Workbench or Lab.</span></div>`; return; }
  if (view === "table") {
    box.innerHTML = `<table><thead><tr><th>Timestamp</th><th>Module</th><th>Operation</th><th>Filename</th><th>Key Metric</th><th></th></tr></thead><tbody>${runsCache.map((r) => `<tr><td class="mono">${fmtTs(r.created_at)}</td><td>${esc(r.module)}</td><td>${esc(r.operation)}</td><td class="mono">${esc(r.filename)}</td><td class="mono">${metric(r)}</td><td class="r" style="white-space:nowrap"><button class="lnk" type="button" data-run="${r.id}">View details</button>${r.report_id ? ` · <a class="lnk" href="/report/${r.report_id}">Report</a>` : ""}</td></tr>`).join("")}</tbody></table>`;
  } else {
    box.innerHTML = `<div class="timeline">${runsCache.map((r) => `<div class="tl"><div class="row between"><b>${esc(r.operation)}</b><span class="mono sm mu">${fmtTs(r.created_at)} · ${relTime(r.created_at)}</span></div><div class="t2">${esc(r.module)} · <span class="mono">${esc(r.filename)}</span> · <span class="mono">${metric(r)}</span></div><button class="lnk" type="button" data-run="${r.id}" style="min-height:32px">View details</button></div>`).join("")}</div>`;
  }
  $$("[data-run]", box).forEach((b) => b.addEventListener("click", () => openRun(b.dataset.run)));
}
async function openRun(id) {
  const { run } = await api(`/api/runs/${id}`);
  modal({ title: "Run Details", wide: true,
    body: `<div class="row sm mu" style="margin-bottom:12px"><span class="badge">${esc(run.module)}</span><span class="badge">${esc(run.operation)}</span><span class="mono">${fmtTs(run.created_at)}</span></div><pre class="json">${jsonView(run)}</pre>`,
    actions: [{ label: `${ICON("copy")}Copy JSON`, onClick: () => { navigator.clipboard?.writeText(JSON.stringify(run, null, 2)); toast("info", "Copied", "", 2000); return false; } }, { label: "Close", cls: "pri" }] });
}
$("#f-mod").addEventListener("change", loadHistory);
let qt; $("#f-q").addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(loadHistory, 250); });
$$("#view-toggle button").forEach((b) => b.addEventListener("click", () => { view = b.dataset.view; $$("#view-toggle button").forEach((x) => x.classList.toggle("on", x === b)); renderHistory(); }));

// ---------------------------------------------------------------- reports
async function loadReports() {
  const { reports } = await api("/api/reports");
  $("#reports").innerHTML = reports.length ? reports.map((r) => `<div class="row between" style="padding:12px 0;border-bottom:1px solid var(--ln)"><div><div class="mono sm">${esc(r.id)}</div><div>${esc(r.title)}</div><div class="mono sm mu">${fmtTs(r.created_at)}</div></div><div class="row"><a class="btn sm" href="/report/${esc(r.id)}">Open</a><a class="btn sm" href="/api/report/${esc(r.id)}" download>${ICON("download")}Download</a></div></div>`).join("")
    : `<div class="empty">${ICON("file", "xl")}<b>No reports yet</b><span class="sm">Every operation generates a report. Run something to see it here.</span></div>`;
}
$$("[data-export]").forEach((b) => b.addEventListener("click", async () => {
  const [what, fmt] = b.dataset.export.split("-");
  const res = await fetch(`/api/export?what=${what}&format=${fmt}`).catch(() => null);
  if (!res || !res.ok) return toast("error", "Export failed", "Server unreachable or session expired.");
  downloadBlob(`stego_${what}.${fmt}`, await res.text(), fmt === "csv" ? "text/csv" : "application/json");
  toast("success", "Export ready", `stego_${what}.${fmt}`);
}));

// ---------------------------------------------------------------- settings
async function loadSettings() {
  const { settings: s, profile: p } = await api("/api/settings");
  $("#s-name").value = p.display_name; $("#s-email").value = p.email || ""; $("#s-plan").textContent = p.plan;
  $("#s-method").value = s.default_method; $("#s-thr").value = s.warn_threshold; $("#s-theme").checked = s.theme === "dark"; $("#s-auto").checked = s.autosave === "1";
}
$("#profile-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const err = $("#profile-err"); err.hidden = true;
  try {
    await api("/api/settings", { method: "POST", silent: true, json: { display_name: $("#s-name").value, email: $("#s-email").value, default_method: $("#s-method").value, warn_threshold: $("#s-thr").value, theme: $("#s-theme").checked ? "dark" : "light", autosave: $("#s-auto").checked } });
    applyTheme($("#s-theme").checked ? "dark" : "light");
    toast("success", "Settings saved");
  } catch (ex) { err.hidden = false; $(".msg", err).textContent = ex.message; }
});
$("#pw-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const err = $("#pw-err"); err.hidden = true;
  try {
    await api("/api/password", { method: "POST", silent: true, json: { current: $("#pw-cur").value, new: $("#pw-new").value, confirm: $("#pw-cf").value } });
    toast("success", "Password updated"); e.target.reset();
  } catch (ex) { err.hidden = false; $(".msg", err).textContent = ex.message; }
});
$("#clear-temp").addEventListener("click", async () => {
  if (!await confirmDialog({ title: "Clear temporary files?", message: "This deletes your uploaded images and generated outputs. Runs and reports in History are kept, but their images can no longer be opened.", confirmLabel: "Clear files" })) return;
  const d = await api("/api/clear-temp", { method: "POST", json: {} }); toast("success", "Temporary files cleared", `${d.removed} file${d.removed === 1 ? "" : "s"} removed.`);
});
$("#reset-demo").addEventListener("click", async () => {
  if (!await confirmDialog({ title: "Reset demo data?", message: "This deletes all your runs, reports, uploads and outputs. Your account and settings stay.", confirmLabel: "Reset data", danger: true })) return;
  await api("/api/reset-demo", { method: "POST", json: {} }); toast("success", "Demo data reset", "History and reports are now empty."); loaded = {}; setTab("metrics");
});
$("#del-acct").addEventListener("click", async () => {
  const pw = await confirmDialog({ title: "Delete your account?", message: "This permanently removes your account, runs, reports and files. This cannot be undone. Enter your password to confirm.", confirmLabel: "Delete account", danger: true, input: { label: "Password", type: "password" } });
  if (pw === null) return;
  try { const d = await api("/api/delete-account", { method: "POST", json: { password: pw }, silent: true }); location.href = d.next; }
  catch (e) { toast("error", "Account not deleted", esc(e.message)); }
});

setTab(location.hash.slice(1) || "metrics");
