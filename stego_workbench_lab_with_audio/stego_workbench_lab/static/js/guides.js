// Guides: gallery, section jump, plan selection.
import { $, $$, api, toast, esc, fmtBytes, nf, ICON } from "./app.js";

$$("[data-jump]").forEach((b) => b.addEventListener("click", () => {
  $$("[data-jump]").forEach((x) => x.classList.toggle("on", x === b));
  document.getElementById(b.dataset.jump).scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  history.replaceState(null, "", `#${b.dataset.jump}`);
}));

(async function gallery() {
  try {
    const { samples } = await api("/api/samples");
    $("#gal").innerHTML = samples.map((s) => `<article class="card pad col" style="gap:12px">
      <img src="${s.url}" alt="${esc(s.label)} sample image" loading="lazy">
      <div class="row between"><h3 class="sec">${esc(s.label)}</h3><span class="mono sm mu">${s.width} × ${s.height}</span></div>
      <table aria-label="Capacity of ${esc(s.label)}"><tbody>
        <tr><td>Sequential LSB</td><td class="mono r">${nf(s.capacity.sequential)} B</td></tr>
        <tr><td>Key-Randomized PRNG</td><td class="mono r">${nf(s.capacity.prng)} B</td></tr>
        <tr><td>Redundant / Majority-Vote</td><td class="mono r">${nf(s.capacity.redundant)} B</td></tr></tbody></table>
      <div class="row"><a class="btn pri sm" href="/workbench?tab=embed&cover=${encodeURIComponent(s.ref)}">${ICON("lock")}Send to Workbench</a><a class="btn sm" href="/lab?image=${encodeURIComponent(s.ref)}">${ICON("search")}Send to Lab</a></div></article>`).join("");
  } catch (e) { $("#gal").innerHTML = `<div class="banner er">Could not load the gallery. ${esc(e.message)}</div>`; }
})();

$$("[data-select]").forEach((btn) => btn.addEventListener("click", async () => {
  const name = btn.dataset.select;
  try {
    const d = await api("/api/plan", { method: "POST", json: { plan: name } });
    $$("[data-plan]").forEach((c) => {
      const cur = c.dataset.plan === d.plan; c.classList.toggle("cur", cur); $("[data-cur]", c).hidden = !cur;
      const b = $("[data-select]", c); b.disabled = cur; b.textContent = cur ? "Selected" : `Select ${c.dataset.plan}`; b.classList.toggle("pri", !cur);
    });
    $("#sub-text").innerHTML = `Current plan: <b>${esc(d.plan)}</b> (${esc(d.price)} / month, demo only). ${d.features.map(esc).join(" · ")}.`;
    $("#sub-badge").innerHTML = `${ICON("check-c")}${esc(d.plan)}`;
    toast("success", "Subscription updated", `You are now on the ${esc(d.plan)} plan. Demo only, no payment taken.`);
  } catch (e) { /* toast shown by api */ }
}));
