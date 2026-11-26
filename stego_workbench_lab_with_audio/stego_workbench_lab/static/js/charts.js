// Plain SVG chart builders. No libraries.
const NS = "http://www.w3.org/2000/svg";
const css = (v) => `var(${v})`;

export function gaugeSVG(score, risk) {
  const arc = (a0, a1) => {
    const p = (a) => { const r = (a * Math.PI) / 180; return `${(100 + 80 * Math.cos(r)).toFixed(2)} ${(100 - 80 * Math.sin(r)).toFixed(2)}`; };
    return `M ${p(a0)} A 80 80 0 0 1 ${p(a1)}`;
  };
  const angle = -90 + (Math.min(Math.max(score, 0), 100) / 100) * 180;
  return `<svg class="gauge" viewBox="0 0 200 116" role="img" aria-label="Suspicion gauge ${score} percent, ${risk} risk">
    <path d="${arc(180, 123)}" fill="none" stroke="#16A34A" stroke-width="12" opacity=".8"/>
    <path d="${arc(121, 65)}" fill="none" stroke="#D97706" stroke-width="12" opacity=".8"/>
    <path d="${arc(63, 0)}" fill="none" stroke="#DC2626" stroke-width="12" opacity=".8"/>
    <g class="needle" style="--a:-90deg" data-angle="${angle}"><line x1="100" y1="100" x2="100" y2="32" stroke="${css("--tx")}" stroke-width="3" stroke-linecap="round"/></g>
    <circle cx="100" cy="100" r="7" fill="${css("--tx")}"/></svg>`;
}
export function sweepGauge(el, delay = 80) {
  const n = el.querySelector(".needle");
  if (n) setTimeout(() => n.style.setProperty("--a", `${n.dataset.angle}deg`), delay);
}

export function distributionHTML(dist) {
  return dist.map((d, i) => {
    const h0 = Math.max(Math.round(d.bit0 * 1.3), 2), h1 = Math.max(Math.round(d.bit1 * 1.3), 2);
    return `<div class="col grow" style="align-items:center;gap:8px;min-width:0"><div class="pair"><i style="height:${h0}px;background:var(--mu);animation-delay:${i * 60}ms" title="Bit 0: ${d.bit0}%"></i><i style="height:${h1}px;background:var(--ac);animation-delay:${i * 60}ms" title="Bit 1: ${d.bit1}%"></i></div><b>${d.channel}</b><span class="mono sm mu">${d.bit0.toFixed(1)}% / ${d.bit1.toFixed(1)}%</span></div>`;
  }).join("");
}

export function heatmapHTML(grid) {
  return grid.flat().map((v, i) => `<i style="--o:${Math.max(v, 0.04)}" title="Region ${i + 1}: ${(v * 100).toFixed(0)}% random-looking"></i>`).join("");
}

// Line chart of runs over time. data = [{date, runs}]
export function lineChart(el, data) {
  const W = 600, H = 220, L = 32, R = 22, T = 16, B = 28;
  const max = Math.max(4, Math.ceil(Math.max(...data.map((d) => d.runs)) / 4) * 4);
  const x = (i) => L + (i * (W - L - R)) / Math.max(data.length - 1, 1);
  const y = (v) => T + (1 - v / max) * (H - T - B);
  const total = data.reduce((a, d) => a + d.runs, 0);
  const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => { const v = Math.round(max * f); return `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--ln)"/><text x="0" y="${y(v) + 4}">${v}</text>`; }).join("");
  const labels = data.map((d, i) => (i % 3 === 0 || i === data.length - 1) ? `<text x="${x(i)}" y="${H - 8}" text-anchor="middle">${d.date.slice(5)}</text>` : "").join("");
  const pts = data.map((d, i) => [x(i), y(d.runs)]);
  const path = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const dots = data.map((d, i) => `<circle cx="${pts[i][0]}" cy="${pts[i][1]}" r="${i === data.length - 1 ? 5 : 3}" fill="${i === data.length - 1 ? "var(--ac)" : "var(--sf)"}" stroke="var(--ac)" stroke-width="2"><title>${d.date}: ${d.runs} runs</title></circle>`).join("");
  el.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Line chart of runs per day over the last ${data.length} days. ${total} runs in total.">${grid}${labels}<path d="${path}" fill="none" stroke="var(--ac)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>${dots}</svg>`;
}

// Donut. parts = [{label, value, color}]
export function donut(el, parts) {
  const total = parts.reduce((a, p) => a + p.value, 0), C = 2 * Math.PI * 60;
  let off = 0;
  const segs = total ? parts.map((p) => { const len = (p.value / total) * C; const s = `<circle cx="80" cy="80" r="60" fill="none" stroke="${p.color}" stroke-width="18" stroke-dasharray="${len.toFixed(2)} ${(C - len).toFixed(2)}" stroke-dashoffset="${(-off).toFixed(2)}" transform="rotate(-90 80 80)"><title>${p.label}: ${p.value}</title></circle>`; off += len; return s; }).join("")
    : `<circle cx="80" cy="80" r="60" fill="none" stroke="var(--sf3)" stroke-width="18"/>`;
  const pct = (p) => (total ? Math.round((p.value / total) * 100) : 0);
  el.innerHTML = `<div class="row" style="gap:24px"><svg viewBox="0 0 160 160" style="width:140px;flex:none" role="img" aria-label="Donut chart: ${parts.map((p) => `${p.label} ${pct(p)} percent`).join(", ")}">${segs}<text x="80" y="86" text-anchor="middle" style="fill:var(--tx);font-size:20px;font-weight:500">${total}</text></svg>
    <div class="col" style="gap:12px">${parts.map((p) => `<div class="row" style="gap:8px"><i class="dot-s" style="background:${p.color}"></i><span>${p.label} <span class="mono t2">(${pct(p)}%)</span></span></div>`).join("")}</div></div>`;
}
