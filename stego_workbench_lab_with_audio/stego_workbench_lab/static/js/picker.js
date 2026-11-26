// Shared cover/sample image picker with upload + drag and drop.
import { $, $$, api, toast, esc, fmtBytes, uploadImage } from "./app.js";

let catalog = null;
async function loadCatalog(force = false) {
  if (!catalog || force) catalog = await api("/api/samples");
  return catalog;
}
export function CoverPicker(id, onPick) {
  const el = $("#" + id), thumbs = $("[data-thumbs]", el), banner = $("[data-banner]", el), meta = $("[data-meta]", el), drop = $("[data-drop]", el), file = $("[data-file]", el);
  let selected = null;
  const render = async (force) => {
    const c = await loadCatalog(force);
    const items = [...c.samples, ...c.uploads];
    thumbs.innerHTML = items.map((i) => `<button type="button" class="thumb ${selected?.ref === i.ref ? "on" : ""}" data-ref="${esc(i.ref)}" aria-pressed="${selected?.ref === i.ref}" title="${esc(i.label)}"><img src="${i.url}" alt="" loading="lazy"><span>${esc(i.label)}</span></button>`).join("");
    $$(".thumb", thumbs).forEach((b) => b.addEventListener("click", () => pick(items.find((i) => i.ref === b.dataset.ref))));
  };
  const pick = (info) => {
    if (!info) return;
    selected = info;
    $$(".thumb", thumbs).forEach((b) => { const on = b.dataset.ref === info.ref; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    meta.textContent = `${info.label} · ${info.width} × ${info.height} px · ${fmtBytes(info.bytes)}`;
    onPick(info);
  };
  const doUpload = async (f) => {
    if (!f) return;
    drop.style.opacity = ".6";
    const info = await uploadImage(f, banner);
    drop.style.opacity = "";
    if (info) { await render(true); pick(info); toast("success", "Image uploaded", esc(info.label)); }
    file.value = "";
  };
  file.addEventListener("change", () => doUpload(file.files[0]));
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => doUpload(e.dataTransfer.files[0]));
  render().catch(() => { thumbs.innerHTML = `<div class="banner er">Could not load images.</div>`; });
  return { pick, refresh: () => render(true), get selected() { return selected; }, async selectRef(ref) { const c = await loadCatalog(true); await render(); const i = [...c.samples, ...c.uploads].find((x) => x.ref === ref); if (i) pick(i); return i; } };
}
