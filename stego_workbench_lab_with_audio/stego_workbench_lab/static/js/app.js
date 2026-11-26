// Shared helpers: API client, toasts, modals, theme, offline + session handling, formatting.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";
const ICON = (n, c = "") => `<svg class="ic ${c}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---- toasts ------------------------------------------------------------------
function toast(kind, title, html = "", ms = 6000) {
  const host = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.setAttribute("role", kind === "error" ? "alert" : "status");
  const icon = { success: "check-c", error: "alert-c", warning: "warn", info: "info" }[kind] || "info";
  el.innerHTML = `${ICON(icon, "lg")}<div><div class="tt">${esc(title)}</div>${html ? `<div>${html}</div>` : ""}</div><button class="x" type="button" aria-label="Dismiss">${ICON("x")}</button>`;
  el.querySelector(".x").onclick = () => el.remove();
  host.appendChild(el);
  while (host.children.length > 4) host.firstChild.remove();
  if (ms) setTimeout(() => el.remove(), ms);
  return el;
}
function loggedToast(ids) {
  if (!ids?.report_id) return toast("success", "Activity logged", "Run saved to history.");
  return toast("success", "Activity logged. Report generated.", `<a href="/report/${esc(ids.report_id)}">View report</a>`, 9000);
}

// ---- modal -------------------------------------------------------------------
function modal({ title, body = "", actions = [], wide = false, onMount, dismissible = true }) {
  const host = $("#modal-host");
  const root = document.createElement("div");
  root.className = "modal";
  root.innerHTML = `<div class="scrim"></div><div class="box ${wide ? "wide" : ""}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h2>${esc(title)}</h2><div class="mbody">${body}</div><div class="acts"></div></div>`;
  const acts = root.querySelector(".acts");
  const close = () => { root.remove(); document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  const prev = document.activeElement;
  const onKey = (e) => { if (e.key === "Escape" && dismissible) close(); };
  actions.forEach((a) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `btn ${a.cls || ""}`;
    b.innerHTML = a.label;
    b.onclick = async () => { const keep = a.onClick ? await a.onClick(root, close) : undefined; if (keep !== false) close(); };
    acts.appendChild(b);
  });
  if (dismissible) root.querySelector(".scrim").onclick = close;
  document.addEventListener("keydown", onKey);
  host.appendChild(root);
  (root.querySelector("[autofocus]") || acts.querySelector(".pri, .dng") || acts.firstChild)?.focus();
  onMount?.(root, close);
  return { root, close };
}
function confirmDialog({ title, message, confirmLabel = "Confirm", danger = false, input = null }) {
  return new Promise((resolve) => {
    const field = input ? `<div style="margin-top:12px"><label class="lbl" for="cf-in">${esc(input.label)}</label><input id="cf-in" class="field" type="${input.type || "text"}" autocomplete="off" autofocus></div><div class="err" id="cf-err" hidden></div>` : "";
    let done = false;
    const m = modal({
      title, body: `<p class="t2">${message}</p>${field}`,
      actions: [
        { label: "Cancel", onClick: () => { done = true; resolve(null); } },
        { label: confirmLabel, cls: danger ? "dng fill" : "pri", onClick: (root) => { done = true; resolve(input ? root.querySelector("#cf-in").value : true); } },
      ],
    });
    m.root.querySelector(".scrim").addEventListener("click", () => !done && resolve(null));
  });
}
function sessionExpiredModal() {
  if ($("#expired-modal")) return;
  const m = modal({
    title: "Session expired", dismissible: false,
    body: `<div id="expired-modal" class="row" style="align-items:flex-start;flex-wrap:nowrap">${ICON("clock", "xl")}<p class="t2">You were signed out after 30 minutes of inactivity. Your work is saved in History. Log in again to continue.</p></div>`,
    actions: [{ label: "Login again", cls: "pri", onClick: () => { location.href = "/login?expired=1"; return false; } }],
  });
  return m;
}

// ---- api ---------------------------------------------------------------------
class ApiError extends Error { constructor(msg, data, status) { super(msg); this.data = data; this.status = status; } }
async function api(url, { method = "GET", json, form, silent = false } = {}) {
  const opts = { method, headers: { "X-CSRF-Token": csrf() }, credentials: "same-origin" };
  if (json !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(json); }
  if (form) opts.body = form;
  let res;
  try { res = await fetch(url, opts); } catch (e) { setOffline(true); throw new ApiError("Server unreachable. Check that the app is running.", { code: "offline" }, 0); }
  setOffline(false);
  let data = {};
  try { data = await res.json(); } catch (e) { data = { ok: false, error: "Unexpected server response." }; }
  if (res.status === 401 && data.code === "session_expired") { sessionExpiredModal(); throw new ApiError(data.error, data, 401); }
  if (res.status === 401 && data.code === "login_required") { location.href = "/login"; throw new ApiError(data.error, data, 401); }
  if (!res.ok || data.ok === false) {
    if (!silent && !data.errors && data.code !== "capacity" && data.code !== "params") toast("error", data.error || "Request failed");
    throw new ApiError(data.error || "Request failed", data, res.status);
  }
  return data;
}
function setOffline(on) { const b = $("#offline"); if (b) b.hidden = !on; }
$("#offline-retry")?.addEventListener("click", async () => {
  try { await fetch("/api/status", { cache: "no-store" }); setOffline(false); toast("success", "Back online"); } catch (e) { toast("error", "Still unreachable"); }
});
addEventListener("offline", () => setOffline(true));

// ---- upload validation (client mirrors server rules) -----------------------------
const UPLOAD_MESSAGES = { unsupported_type: "Unsupported file type. Upload a PNG or JPEG image.", too_large: "File is too large. The maximum size is 5 MB.", corrupted: "This file is corrupted or is not a valid image." };
function validateUpload(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  if (!["png", "jpg", "jpeg"].includes(ext) || (file.type && !["image/png", "image/jpeg"].includes(file.type))) return UPLOAD_MESSAGES.unsupported_type;
  if (file.size > 5 * 1024 * 1024) return UPLOAD_MESSAGES.too_large;
  return "";
}
async function uploadImage(file, bannerEl) {
  const show = (msg) => { if (bannerEl) { bannerEl.hidden = !msg; bannerEl.querySelector(".msg").textContent = msg || ""; } };
  const bad = validateUpload(file);
  if (bad) { show(bad); return null; }
  show("");
  const form = new FormData();
  form.append("file", file);
  try { return (await api("/api/upload", { method: "POST", form, silent: true })).image; }
  catch (e) { if (e.data?.code !== "offline") show(e.message); else toast("error", e.message); return null; }
}
const uploadBanner = (id) => `<div class="banner er" id="${id}" role="alert" hidden>${ICON("alert-c")}<span class="msg"></span><button class="x" type="button" aria-label="Dismiss" onclick="this.parentElement.hidden=true">${ICON("x")}</button></div>`;

// ---- formatting ----------------------------------------------------------------
const fmtBytes = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(2)} MB`);
const nf = (n) => Number(n).toLocaleString("en-US");
function relTime(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} mins ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} hrs ago`;
  return `${Math.floor(s / 86400)} days ago`;
}
const fmtTs = (iso) => { const d = new Date(iso); const p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; };
function jsonView(obj) {
  return esc(JSON.stringify(obj, null, 2)).replace(/(&quot;[^&]*?&quot;)(\s*:)?|\b(-?\d+\.?\d*(?:e[+-]?\d+)?|true|false|null)\b/g, (m, s, colon, n) =>
    s ? (colon ? `<span class="jk">${s}</span>${colon}` : `<span class="js">${s}</span>`) : `<span class="jn">${n}</span>`);
}
function downloadBlob(name, text, type = "application/json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name; document.body.appendChild(a); a.click(); a.remove();
}
function copyText(t) { return navigator.clipboard?.writeText(t).then(() => toast("info", "Copied to clipboard", "", 2500)).catch(() => toast("warning", "Copy failed", "Select the text and copy it manually.")); }

// ---- theme + chrome ------------------------------------------------------------
function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("stego-theme", t); } catch (e) {}
  const lbl = $("#theme-label"); if (lbl) lbl.textContent = t === "dark" ? "Light theme" : "Dark theme";
  const use = $("#theme-toggle use"); if (use) use.setAttribute("href", t === "dark" ? "#i-sun" : "#i-moon");
  document.dispatchEvent(new CustomEvent("themechange", { detail: t }));
}
async function toggleTheme() {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  applyTheme(next);
  if (document.body.dataset.auth === "1") api("/api/settings", { method: "POST", json: { theme: next }, silent: true }).catch(() => {});
}
applyTheme(document.documentElement.getAttribute("data-theme") || "light");
$("#theme-toggle")?.addEventListener("click", toggleTheme);
$("#theme-toggle-m")?.addEventListener("click", toggleTheme);

const avBtn = $("#avatar-btn"), avMenu = $("#avatar-menu");
if (avBtn) {
  const set = (o) => { avMenu.hidden = !o; avBtn.setAttribute("aria-expanded", o); };
  avBtn.onclick = (e) => { e.stopPropagation(); set(avMenu.hidden); };
  document.addEventListener("click", (e) => { if (!avMenu.contains(e.target)) set(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
}
const drawer = $("#drawer");
if (drawer) {
  const setD = (o) => { drawer.classList.toggle("open", o); drawer.setAttribute("aria-hidden", !o); if (o) drawer.querySelector("a")?.focus(); else $("#burger")?.focus(); };
  $("#burger")?.addEventListener("click", () => setD(true));
  $$("[data-close-drawer]").forEach((b) => b.addEventListener("click", () => setD(false)));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setD(false); });
}

// ---- inactivity (mirrors the server 30 minute rule) ------------------------------
if (document.body.dataset.auth === "1") {
  let timer; const LIMIT = 30 * 60 * 1000;
  const reset = () => { clearTimeout(timer); timer = setTimeout(() => api("/api/ping", { silent: true }).catch(() => {}), LIMIT + 2000); };
  ["click", "keydown", "mousemove", "touchstart"].forEach((ev) => addEventListener(ev, reset, { passive: true }));
  reset();
}

// ---- tooltips for metrics ---------------------------------------------------------
const TIPS = {
  mse: "Mean squared error: average squared pixel difference between cover and stego. Lower is better.",
  psnr: "Peak signal-to-noise ratio in dB. Above about 50 dB the change is invisible. Infinity means identical images.",
  ber: "Bit error rate: share of hidden bits that came back wrong after distortion. 0% is perfect, 50% is random.",
  util: "Utilization: payload bytes divided by the maximum capacity for this image and scheme.",
  chi: "Chi-square pair-of-values test: LSB embedding equalises the counts of values 2k and 2k+1.",
  entropy: "Entropy of the least-significant bit plane. Random embedding pushes it toward 1 bit.",
};
const tip = (k, label) => `<span class="tip" tabindex="0" data-tip="${esc(TIPS[k])}">${label}</span>`;

window.Stego = { $, $$, api, toast, loggedToast, modal, confirmDialog, esc, ICON, fmtBytes, nf, relTime, fmtTs, jsonView, downloadBlob, copyText, uploadImage, uploadBanner, validateUpload, tip, TIPS, applyTheme, sessionExpiredModal };
export { $, $$, api, toast, loggedToast, modal, confirmDialog, esc, ICON, fmtBytes, nf, relTime, fmtTs, jsonView, downloadBlob, copyText, uploadImage, uploadBanner, validateUpload, tip, TIPS, applyTheme, sessionExpiredModal, ApiError };

// API failures are already surfaced to the person (toast, banner or modal); don't leave them as uncaught errors.
addEventListener("unhandledrejection", (e) => { if (e.reason instanceof ApiError) e.preventDefault(); });
