// Splash checks, login and register behaviour.
import { $, $$, api, ICON, toast } from "./app.js";

const page = document.body.dataset.page;

// ---------------------------------------------------------------- splash
if (page === "splash") {
  const rows = $$("#rows .chkrow"), bar = $("#bar i"), pct = $("#pct"), cont = $("#continue"), retry = $("#retry");
  let timer, nextUrl = "/login";
  const setRow = (el, state, title, detail) => {
    el.className = `chkrow ${state}`;
    const icon = state === "ok" ? "check-c" : state === "bad" ? "alert-c" : "refresh";
    el.innerHTML = `${ICON(icon, state === "wait" ? "spin" : "")}<div class="grow"><div style="font-weight:500">${title}</div><div class="mono sm mu">${detail}</div></div>`;
  };
  const progress = (n) => { bar.style.setProperty("--v", n / 100); pct.textContent = `${n}%`; };
  async function run() {
    clearInterval(timer); $("#auto").textContent = ""; retry.hidden = true; $("#fail").hidden = true;
    cont.setAttribute("aria-disabled", "true"); $("#state-label").textContent = "Running checks"; $("#state-label").style.color = "";
    rows.forEach((r) => setRow(r, "wait", r.querySelector("div div").textContent, "Checking"));
    progress(8);
    let data;
    try { data = await fetch("/api/status", { cache: "no-store" }).then((r) => r.json()); }
    catch (e) { data = { checks: [{ key: "db", ok: false, title: "Server unreachable", detail: "Start the app with python app.py and retry." }], all_ok: false }; }
    const byKey = Object.fromEntries(data.checks.map((c) => [c.key, c]));
    let done = 0;
    for (const r of rows) {
      await new Promise((res) => setTimeout(res, 260));
      const c = byKey[r.dataset.key];
      if (!c) { setRow(r, "wait", "Skipped", "Waiting"); continue; }
      setRow(r, c.ok ? "ok" : "bad", c.title, c.detail);
      done += 1; progress(Math.round((done / rows.length) * 100));
      if (!c.ok) break;
    }
    if (data.all_ok) {
      nextUrl = data.next; cont.href = nextUrl; cont.removeAttribute("aria-disabled");
      $("#state-label").textContent = "Ready"; $("#state-label").style.color = "#4ADE80";
      let left = 2; $("#auto").textContent = `Continuing in ${left}s`;
      timer = setInterval(() => { left -= 1; if (left <= 0) { clearInterval(timer); location.href = nextUrl; } else $("#auto").textContent = `Continuing in ${left}s`; }, 1000);
    } else {
      const bad = data.checks.find((c) => !c.ok);
      $("#fail").hidden = false; $("#fail-title").textContent = bad.title; $("#fail-detail").textContent = bad.detail;
      $("#state-label").textContent = "Init failed"; $("#state-label").style.color = "#F87171";
      $("#bar").classList.add("bad"); retry.hidden = false;
    }
  }
  cont.addEventListener("click", (e) => { if (cont.getAttribute("aria-disabled") === "true") e.preventDefault(); else clearInterval(timer); });
  retry.addEventListener("click", () => { $("#bar").classList.remove("bad"); run(); });
  run();
}

// ---------------------------------------------------------------- login
if (page === "login_page") {
  const form = $("#login-form"), btn = $("#login-btn"), err = $("#login-err");
  const setLoading = (on) => { btn.disabled = on; btn.firstElementChild.innerHTML = on ? `${ICON("refresh", "spin")} Signing in` : "Login"; btn.style.gap = "8px"; btn.style.display = "inline-flex"; btn.style.alignItems = "center"; };
  const fail = (msg) => { $("#login-err-msg").textContent = msg; err.hidden = false; $("#username").classList.add("bad"); $("#password").classList.add("bad"); };
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); err.hidden = true;
    $("#username").classList.remove("bad"); $("#password").classList.remove("bad");
    const username = $("#username").value.trim(), password = $("#password").value;
    if (!username || !password) return fail("Enter your username and password");
    setLoading(true);
    try {
      const d = await api("/api/login", { method: "POST", json: { username, password, next: form.elements.next.value }, silent: true });
      location.href = d.next;
    } catch (ex) { setLoading(false); if (ex.data?.code === "offline") toast("error", ex.message); else fail(ex.message); }
  });
  $("#demo-btn").addEventListener("click", async () => {
    try { const d = await api("/api/demo-login", { method: "POST", json: {} }); location.href = d.next; } catch (e) { /* toast shown */ }
  });
  $("#toggle-pw").addEventListener("click", (e) => {
    const f = $("#password"), show = f.type === "password"; f.type = show ? "text" : "password";
    e.currentTarget.innerHTML = ICON(show ? "eye-off" : "eye"); e.currentTarget.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
}

// ---------------------------------------------------------------- register
if (page === "register_page") {
  const pw = $("#r-pw"), cf = $("#r-cf"), form = $("#reg-form");
  const rules = { len: (v) => v.length >= 8, case: (v) => /[a-z]/.test(v) && /[A-Z]/.test(v), num: (v) => /\d/.test(v), sym: (v) => /[^A-Za-z0-9]/.test(v) };
  const labels = ["Too weak", "Weak", "Fair", "Good", "Strong"];
  const strength = () => {
    const v = pw.value; let n = 0;
    $$("#rules li").forEach((li) => { const ok = rules[li.dataset.r](v); li.classList.toggle("ok", ok); if (ok) n += 1; });
    $("#meter").className = `meter ${v ? "s" + Math.max(n, 1) : ""}`;
    $("#meter-label").textContent = v ? `Strength: ${labels[n]}` : "Strength: enter a password";
  };
  pw.addEventListener("input", strength);
  const clear = () => { ["username", "password", "confirm"].forEach((k) => { $("#e-" + k).hidden = true; }); $$(".field").forEach((f) => f.classList.remove("bad")); };
  const show = (k, msg, field) => { const e = $("#e-" + k); e.innerHTML = `${ICON("alert-c")}${msg}`; e.hidden = false; field.classList.add("bad"); };
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); clear();
    const btn = $("#reg-btn"); btn.disabled = true; btn.firstElementChild.textContent = "Creating account";
    try {
      const u = $("#r-user").value.trim();
      await api("/api/register", { method: "POST", json: { username: u, display_name: $("#r-name").value, password: pw.value, confirm: cf.value }, silent: true });
      form.hidden = true; $("#reg-done").hidden = false; $("#done-user").textContent = u;
    } catch (ex) {
      const er = ex.data?.errors || {};
      if (er.username) show("username", er.username, $("#r-user"));
      if (er.password) show("password", er.password, pw);
      if (er.confirm) show("confirm", er.confirm, cf);
      if (!ex.data?.errors) toast("error", ex.message);
    } finally { btn.disabled = false; btn.firstElementChild.textContent = "Create Account"; }
  });
  cf.addEventListener("input", () => { if (cf.value && cf.value !== pw.value) show("confirm", "Passwords do not match", cf); else { $("#e-confirm").hidden = true; cf.classList.remove("bad"); } });
}
