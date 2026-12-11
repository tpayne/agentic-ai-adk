// charts.js — tiny inline-SVG charts (no external libraries).
const NS = "http://www.w3.org/2000/svg";
const el = (name, attrs = {}, text) => {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
};

const fmt = (v) => {
  const a = Math.abs(v);
  if (a >= 1e9) return (v / 1e9).toFixed(1) + "B";
  if (a >= 1e6) return (v / 1e6).toFixed(1) + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(0) + "k";
  if (a >= 100) return v.toFixed(0);
  return v.toFixed(2);
};

function niceTicks(min, max, n = 4) {
  if (min === max) { min -= 1; max += 1; }
  const step0 = (max - min) / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0);
  const out = [];
  for (let t = Math.ceil(min / step) * step; t <= max + 1e-9; t += step) out.push(+t.toFixed(10));
  return out;
}

/** Line/area chart for [{date, value}] with hover read-out. */
export function lineChart({ title, points, metric }) {
  const card = document.createElement("div");
  card.className = "card chart";
  const first = points[0].value, last = points[points.length - 1].value;
  const chg = first ? ((last / first - 1) * 100).toFixed(2) : "0";
  card.innerHTML = `<h3></h3><div class="sub"></div>`;
  card.querySelector("h3").textContent = title || "Chart";
  card.querySelector(".sub").textContent =
    `${points[0].date} → ${points[points.length - 1].date} · last ${fmt(last)}` + (metric !== "Volume" ? ` · ${chg > 0 ? "+" : ""}${chg}%` : "");

  const W = 720, H = 240, L = 48, R = 12, T = 10, B = 26;
  const vals = points.map((p) => p.value);
  let min = Math.min(...vals), max = Math.max(...vals);
  const pad = (max - min) * 0.06 || 1;
  min -= pad; max += pad;
  const x = (i) => L + (i / Math.max(points.length - 1, 1)) * (W - L - R);
  const y = (v) => T + (1 - (v - min) / (max - min)) * (H - T - B);

  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title || "chart" });
  for (const t of niceTicks(min, max)) {
    svg.append(el("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), class: "axis" }));
    svg.append(el("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end", class: "lbl" }, fmt(t)));
  }
  const xt = [0, Math.floor((points.length - 1) / 2), points.length - 1];
  xt.forEach((i, k) => svg.append(el("text", {
    x: x(i), y: H - 6, "text-anchor": k === 0 ? "start" : k === 2 ? "end" : "middle", class: "lbl",
  }, points[i].date)));

  const d = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  svg.append(el("path", { d: `${d}L${x(points.length - 1)},${H - B}L${L},${H - B}Z`, class: "area" }));
  svg.append(el("path", { d, class: "line" }));

  const hl = el("line", { y1: T, y2: H - B, class: "hover-line", visibility: "hidden" });
  const dot = el("circle", { r: 4, class: "pt-a", visibility: "hidden" });
  const tip = el("text", { class: "tip", visibility: "hidden" });
  svg.append(hl, dot, tip);
  svg.addEventListener("pointermove", (e) => {
    const r = svg.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(points.length - 1, Math.round(((px - L) / (W - L - R)) * (points.length - 1))));
    const p = points[i];
    hl.setAttribute("x1", x(i)); hl.setAttribute("x2", x(i));
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(p.value));
    tip.textContent = `${p.date}  ${fmt(p.value)}`;
    const tx = x(i) > W - 170 ? x(i) - 8 : x(i) + 8;
    tip.setAttribute("x", tx); tip.setAttribute("y", T + 14);
    tip.setAttribute("text-anchor", x(i) > W - 170 ? "end" : "start");
    [hl, dot, tip].forEach((n) => n.setAttribute("visibility", "visible"));
  });
  svg.addEventListener("pointerleave", () => [hl, dot, tip].forEach((n) => n.setAttribute("visibility", "hidden")));
  card.append(svg);
  return card;
}

/** Beta vs annualised-return scatter for a build_index_portfolio result. */
export function portfolioCard(result) {
  const card = document.createElement("div");
  card.className = "card chart";
  const rc = result.portfolio?.risk_categories || {};
  const hi = rc.high_performer_high_risk || [];
  const lo = rc.stable_performer_low_mid_risk || [];
  const status = result.review?.review_status || "—";
  card.innerHTML = `<h3></h3><div class="sub"></div>`;
  card.querySelector("h3").textContent = `${result.display_name || result.index} portfolio · beta vs annualised return`;
  const sub = card.querySelector(".sub");
  const badge = document.createElement("span");
  badge.className = `review ${status}`;
  badge.textContent = `QA: ${status}`;
  sub.append(badge, document.createTextNode(
    `  ${hi.length + lo.length} holdings · ${result.period} look-back · ` +
    `${result.coverage?.with_sufficient_history ?? "?"} of ${result.coverage?.constituents ?? "?"} constituents analysed`));

  const pts = [...hi.map((p) => ({ ...p, k: "a" })), ...lo.map((p) => ({ ...p, k: "b" }))]
    .filter((p) => p.beta != null && p.annualized_return != null);
  if (!pts.length) return card;
  const W = 720, H = 260, L = 48, R = 16, T = 12, B = 30;
  const bx = pts.map((p) => p.beta), ry = pts.map((p) => p.annualized_return * 100);
  let [x0, x1] = [Math.min(0, ...bx), Math.max(...bx) * 1.08], [y0, y1] = [Math.min(0, ...ry), Math.max(...ry)];
  const py = (y1 - y0) * 0.1 || 1; y0 -= py; y1 += py;
  const x = (v) => L + ((v - x0) / (x1 - x0)) * (W - L - R);
  const y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Portfolio beta vs return" });
  for (const t of niceTicks(y0, y1)) {
    svg.append(el("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), class: "axis" }));
    svg.append(el("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end", class: "lbl" }, `${fmt(t)}%`));
  }
  for (const t of niceTicks(x0, x1, 5)) {
    svg.append(el("text", { x: x(t), y: H - 10, "text-anchor": "middle", class: "lbl" }, t.toFixed(1)));
  }
  svg.append(el("text", { x: W - R, y: H - 10, "text-anchor": "end", class: "lbl" }, "beta →"));
  for (const p of pts) {
    const c = el("circle", { cx: x(p.beta), cy: y(p.annualized_return * 100), r: 5.5, class: `pt-${p.k}`, "fill-opacity": 0.85 });
    c.append(el("title", {}, `${p.symbol}  beta ${p.beta.toFixed(2)}  return ${(p.annualized_return * 100).toFixed(1)}%`));
    svg.append(c);
    svg.append(el("text", { x: x(p.beta) + 7, y: y(p.annualized_return * 100) + 4, class: "lbl" }, p.symbol));
  }
  card.append(svg);
  const lg = document.createElement("div");
  lg.className = "legend";
  lg.innerHTML = `<span><i style="background:var(--chart-line)"></i>High performer / higher risk</span>
                  <span><i style="background:var(--chart-b)"></i>Stable / low–mid risk</span>`;
  card.append(lg);
  return card;
}
