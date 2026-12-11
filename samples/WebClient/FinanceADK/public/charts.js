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

// ------------------------------------------------------------------ multi-series
/** Format a value by unit: price | percent | index | ratio | volume | rebased. */
export function fmtUnit(v, unit) {
  if (v == null || Number.isNaN(v)) return "—";
  switch (unit) {
    case "percent": return `${v > 0 ? "+" : ""}${v.toFixed(2)}%`;   // a change: signed
    case "pct": return `${v.toFixed(2)}%`;                             // a level: unsigned
    case "index": return v.toFixed(1);
    case "ratio": return v.toFixed(2);
    case "volume": return fmt(v);
    case "rebased": return v.toFixed(1);
    case "pct-tick": return `${+v.toFixed(2)}%`;
    case "money": return Math.round(v).toLocaleString();
    default: return fmt(v);
  }
}

/**
 * Multi-series line chart with a shared crosshair tooltip.
 * spec: {title, subtitle?, labels: string[], series: [{name, values: (number|null)[], color, dash?}],
 *        unit, refs?: [{value, label}], partialLast?: bool}
 * Identity is never colour-alone: a legend for 2+ series and end-of-line name labels for <= 4.
 */
export function multiLineChart(spec) {
  const { labels, series, unit = "price", refs = [] } = spec;
  const card = document.createElement("div");
  card.className = "card chart mchart";
  card.innerHTML = `<h3></h3><div class="sub"></div>`;
  card.querySelector("h3").textContent = spec.title;
  card.querySelector(".sub").textContent = spec.subtitle || "";

  const direct = series.length >= 2 && series.length <= 4;
  // The chart is drawn at its box's real pixel width (redrawn when that changes), so text and
  // line weights stay the same on-screen size at any window width instead of being scaled down.
  let W = spec.wide ? 1080 : 720;
  // Right margin fits the longest line-end label (≈7px per character at 11px text).
  const longest = Math.max(0, ...series.map((s) => String(s.name).length));
  const H = spec.wide ? 300 : 250, L = 56, R = direct ? Math.min(170, 26 + longest * 7) : 16, T = 12, B = 28;
  const all = series.flatMap((s) => s.values).filter((v) => v != null);
  if (!all.length) { card.append(Object.assign(document.createElement("p"), { className: "muted", textContent: "No data for this indicator." })); return card; }
  let min = Math.min(...all, ...refs.map((r) => r.value)), max = Math.max(...all, ...refs.map((r) => r.value));
  const pad = (max - min) * 0.08 || Math.abs(max) * 0.05 || 1;
  min -= pad; max += pad;
  const n = labels.length;
  const x = (i) => L + (n === 1 ? 0.5 : i / (n - 1)) * (W - L - R);
  const y = (v) => T + (1 - (v - min) / (max - min)) * (H - T - B);

  const wrap = document.createElement("div");
  wrap.className = "plot";
  const tip = document.createElement("div");
  tip.className = "tt";
  tip.hidden = true;
  wrap.append(tip);
  card.append(wrap);
  let current = null;
  const draw = () => {
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${spec.title}: ${series.map((s) => s.name).join(", ")}` });
    for (const t of niceTicks(min, max)) {
      svg.append(el("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), class: t === 0 ? "axis zero" : "axis" }));
      svg.append(el("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end", class: "lbl" }, fmtUnit(t, unit === "percent" || unit === "pct" ? "pct-tick" : unit)));
    }
    for (const r of refs) {
      svg.append(el("line", { x1: L, x2: W - R, y1: y(r.value), y2: y(r.value), class: "ref" }));
      svg.append(el("text", { x: W - R - 4, y: y(r.value) - 4, "text-anchor": "end", class: "lbl" }, r.label));
    }
    const xt = n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...Array(n).keys()];
    xt.forEach((i, k) => svg.append(el("text", {
      x: x(i), y: H - 8, "text-anchor": n === 1 ? "middle" : k === 0 ? "start" : k === xt.length - 1 ? "end" : "middle", class: "lbl",
    }, labels[i])));

    // Lines (gaps where a value is missing)
    for (const s of series) {
      let d = "", pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { pen = false; return; }
        d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
        pen = true;
      });
      svg.append(el("path", { d, class: "mline", stroke: s.color, ...(s.dash ? { "stroke-dasharray": "6 4" } : {}) }));
      if (n <= 1 || s.values.filter((v) => v != null).length === 1) {
        s.values.forEach((v, i) => v != null && svg.append(el("circle", { cx: x(i), cy: y(v), r: 4, fill: s.color })));
      }
    }

    // Direct end labels (<= 4 series), nudged apart so they never overlap.
    if (direct) {
      const ends = series.map((s) => {
        let i = s.values.length - 1;
        while (i >= 0 && s.values[i] == null) i--;
        return i < 0 ? null : { s, i, y: y(s.values[i]) };
      }).filter(Boolean).sort((a, b) => a.y - b.y);
      for (let k = 1; k < ends.length; k++) ends[k].y = Math.max(ends[k].y, ends[k - 1].y + 14);
      for (const e of ends) {
        svg.append(el("circle", { cx: W - R + 8, cy: e.y, r: 4, fill: e.s.color }));
        svg.append(el("text", { x: W - R + 16, y: e.y + 4, class: "lbl end" }, e.s.name));
      }
    }

    // Hover layer
    const hl = el("line", { y1: T, y2: H - B, class: "hover-line", visibility: "hidden" });
    svg.append(hl);
    const dots = series.map((s) => { const c = el("circle", { r: 4.5, fill: s.color, class: "hdot", visibility: "hidden" }); svg.append(c); return c; });
    const hit = el("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
    svg.append(hit);
    if (current) current.replaceWith(svg); else wrap.prepend(svg);
    current = svg;

    const show = (i) => {
      hl.setAttribute("x1", x(i)); hl.setAttribute("x2", x(i)); hl.setAttribute("visibility", "visible");
      const rows = series.map((s, k) => {
        const v = s.values[i];
        dots[k].setAttribute("visibility", v == null ? "hidden" : "visible");
        if (v != null) { dots[k].setAttribute("cx", x(i)); dots[k].setAttribute("cy", y(v)); }
        return { s, v };
      }).sort((a, b) => (b.v ?? -Infinity) - (a.v ?? -Infinity));
      tip.innerHTML = "";
      const h = document.createElement("div");
      h.className = "tt-h";
      h.textContent = labels[i] + (spec.partialLast && i === n - 1 ? " (in progress)" : "");
      tip.append(h);
      for (const { s, v } of rows) {
        const r = document.createElement("div");
        r.className = "tt-r";
        r.innerHTML = `<i></i><span></span><b></b>`;
        r.querySelector("i").style.background = s.color;
        r.querySelector("span").textContent = s.name;
        r.querySelector("b").textContent = fmtUnit(v, unit);
        tip.append(r);
      }
      tip.hidden = false;
      const box = svg.getBoundingClientRect(), px = (x(i) / W) * box.width;
      const left = px > box.width / 2;
      tip.style.left = left ? "" : `${px + 12}px`;
      tip.style.right = left ? `${box.width - px + 12}px` : "";
    };
    const hide = () => { hl.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); tip.hidden = true; };
    svg.addEventListener("pointermove", (e) => {
      const r = svg.getBoundingClientRect();
      const px = ((e.clientX - r.left) / r.width) * W;
      show(Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1)))));
    });
    svg.addEventListener("pointerleave", hide);
  };
  draw();
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => {
      const w = Math.round(wrap.clientWidth);
      if (w >= 240 && Math.abs(w - W) > 2) { W = w; tip.hidden = true; draw(); }
    }).observe(wrap);
  }

  if (series.length >= 2) {
    const lg = document.createElement("div");
    lg.className = "legend";
    for (const s of series) {
      const sp = document.createElement("span");
      sp.innerHTML = `<i></i>`;
      const sw = sp.querySelector("i");
      if (s.dash) { sw.className = "dash"; sw.style.borderTopColor = s.color; }   // dashed series: a dashed swatch
      else sw.style.background = s.color;
      sp.append(document.createTextNode(s.name));
      lg.append(sp);
    }
    card.append(lg);
  }
  return card;
}

/** Categorical colours in fixed order (validated palette, light + dark steps in CSS). */
export const seriesColor = (i) => `var(--s${(i % 8) + 1})`;
