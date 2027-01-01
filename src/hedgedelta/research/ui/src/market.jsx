// The market at a glance and a portfolio optimiser in n dimensions, on Papers and strategies.
// Nik, 1 Jan 2027: "Use these images to improve the Paper and Strategies page. And add stock market portfolio n dimensional plane, and the
// main objective is to minimize risk and maximize profit." The pictures: an exchange's price board, a sector heat map of shares sized by
// value, a portfolio dashboard, dark glass cards, and a 3D surface of a cost over two inputs.
import { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "motion/react";
import { Box, Check, Grid3x3, Orbit, RotateCcw } from "lucide-react";
import { Wait, get, post } from "./bits.jsx";

const pct = (v, n = 1) => v == null || !isFinite(v) ? "–" : (v > 0 ? "+" : "") + (v * 100).toFixed(n) + "%";
const plain = (v, n = 1) => v == null || !isFinite(v) ? "–" : (v * 100).toFixed(n) + "%";
const crore = v => v == null ? "–" : "₹" + (v >= 1e5 ? (v / 1e5).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " lakh cr" : Math.round(v).toLocaleString("en-IN") + " cr");
const rs = v => "₹" + (+v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const mix = (a, b, t) => a.map((x, i) => Math.round(x + (b[i] - x) * t));
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const scale = stops => v => { v = Math.max(0, Math.min(1, v)); const n = stops.length - 1, i = Math.min(n - 1, Math.floor(v * n)); return `rgb(${mix(hex(stops[i]), hex(stops[i + 1]), v * n - i).join(",")})`; };
// viridis, as in the picture of the surface
const VIRIDIS = scale(["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725"]);
// red to grey to green, as in the heat map picture
const HEAT = scale(["#6e1620", "#b3303b", "#d9545d", "#6f6878", "#4fae75", "#2f8f57", "#15603a"]);

function useHeat() {
  const [x, set] = useState(null);
  useEffect(() => { let on = true; const load = () => get("market/heat").then(r => on && set(r)).catch(() => {}); load(); const t = setInterval(load, 600000); return () => { on = false; clearInterval(t); }; }, []);
  return x;
}

// ---- the tape: an exchange's price board, dotted lights, blue up and orange down, running right to left ----
export function Tape({ x }) {
  const items = (x?.shares || []).slice(0, 90);
  if (!items.length) return <div className="h-[74px] animate-pulse rounded-[18px] bg-white/[.03]" />;
  const row = (list, k) => <div className="tape-run flex w-max gap-9 whitespace-nowrap" style={{ animationDuration: `${list.length * 2.6}s`, animationDirection: k ? "reverse" : "normal" }}>
    {[...list, ...list].map((s, i) => { const v = s.d ?? 0, c = v > 0.0005 ? "#5fb8ff" : v < -0.0005 ? "#ff8a3d" : "#9fa6cf";
      return <button key={i} onDoubleClick={() => { location.hash = "q=" + encodeURIComponent(s.n); }} title={`${s.n} · double-click to open it`} className="led flex items-baseline gap-2" style={{ color: c }}>
        <span className="opacity-80">{s.t}</span><span>{s.p.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span><span>{pct(v, 2)}</span><span className="text-[11px]">{v > 0.0005 ? "▲" : v < -0.0005 ? "▼" : "■"}</span></button>; })}
  </div>;
  return <section aria-label="Price board" className="relative overflow-hidden rounded-[18px] bg-[#05070f] py-2.5 ring-1 ring-white/10" style={{ backgroundImage: "radial-gradient(#ffffff0d 1px, transparent 1.2px)", backgroundSize: "5px 5px" }}>
    <style>{`@keyframes tape { from { transform: translateX(0) } to { transform: translateX(-50%) } } .tape-run { animation: tape linear infinite; } section:hover > div > .tape-run { animation-play-state: paused; }
      .led { font: 600 15px/1.35 var(--font-mono); letter-spacing: .04em; text-shadow: 0 0 6px currentColor, 0 0 14px color-mix(in srgb, currentColor 45%, transparent); }`}</style>
    <div className="overflow-hidden">{row(items.filter((_, i) => i % 2 === 0), 0)}</div>
    <div className="mt-1 overflow-hidden opacity-80">{row(items.filter((_, i) => i % 2 === 1), 1)}</div>
    <div className="pointer-events-none absolute inset-y-0 left-0 w-16 bg-gradient-to-r from-[#05070f] to-transparent" /><div className="pointer-events-none absolute inset-y-0 right-0 w-16 bg-gradient-to-l from-[#05070f] to-transparent" />
  </section>;
}

// ---- the heat map: squarified blocks (Bruls, Huizing and van Wijk), sectors first, shares inside ----
function squarify(items, x, y, w, h) {
  const out = [], total = items.reduce((a, b) => a + b.v, 0);
  if (!total || w <= 0 || h <= 0) return out;
  const k = w * h / total, rest = items.map(i => ({ ...i, a: i.v * k }));
  let row = [], X = x, Y = y, W = w, H = h;
  const worst = (r, side) => { const s = r.reduce((a, b) => a + b.a, 0), mx = Math.max(...r.map(i => i.a)), mn = Math.min(...r.map(i => i.a)); return Math.max(side * side * mx / (s * s), s * s / (side * side * mn)); };
  const lay = r => { const s = r.reduce((a, b) => a + b.a, 0);
    if (W >= H) { const cw = s / H; let cy = Y; for (const i of r) { const ch = i.a / cw; out.push({ ...i, x: X, y: cy, w: cw, h: ch }); cy += ch; } X += cw; W -= cw; }
    else { const ch = s / W; let cx = X; for (const i of r) { const cw = i.a / ch; out.push({ ...i, x: cx, y: Y, w: cw, h: ch }); cx += cw; } Y += ch; H -= ch; } };
  for (const i of rest) { const side = Math.min(W, H); if (!row.length || worst([...row, i], side) <= worst(row, side)) row.push(i); else { lay(row); row = [i]; } }
  if (row.length) lay(row);
  return out;
}

function Spark({ line, w = 200, h = 56, up }) {
  if (!line || line.length < 2) return null;
  const lo = Math.min(...line), hi = Math.max(...line), Y = v => h - 4 - (v - lo) / (hi - lo || 1) * (h - 8), c = up ? "#5be3a0" : "#ff7a86";
  const d = line.map((v, i) => `${i ? "L" : "M"}${(i / (line.length - 1) * w).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  return <svg width={w} height={h}><path d={`${d}L${w},${h}L0,${h}Z`} fill={c} opacity=".12" /><path d={d} fill="none" stroke={c} strokeWidth="1.6" /></svg>;
}

const BY = [["d", "Day", .03], ["w", "Week", .06], ["m", "Month", .12], ["y", "Year", .4]];
export function Heat({ x }) {
  const box = useRef(), [W, setW] = useState(1000), [by, setBy] = useState(() => localStorage.getItem("heatBy") || "d"), [size, setSize] = useState("cap"), [tip, setTip] = useState(null), [only, setOnly] = useState("");
  useEffect(() => { const o = new ResizeObserver(([e]) => setW(Math.max(320, e.contentRect.width))); o.observe(box.current); return () => o.disconnect(); }, []);
  const H = Math.round(Math.min(720, Math.max(420, W * .56))), lim = BY.find(b => b[0] === by)[2];
  const laid = useMemo(() => {
    const shares = (x?.shares || []).filter(s => !only || s.s === only), by_s = {};
    for (const s of shares) (by_s[s.s] ||= []).push(s);
    const val = s => size === "cap" ? Math.sqrt(s.cap) : 1;  // the square root: the largest do not swallow the map, as on the picture
    const secs = Object.entries(by_s).map(([k, list]) => ({ k, list, v: list.reduce((a, s) => a + val(s), 0), cap: list.reduce((a, s) => a + s.cap, 0) })).sort((a, b) => b.v - a.v);
    const out = [];
    for (const r of squarify(secs, 0, 0, W, H)) {
      const head = r.h > 40 && r.w > 60 ? 18 : 0, move = r.list.reduce((a, s) => a + (s[by] ?? 0) * s.cap, 0) / (r.cap || 1);
      out.push({ sector: r.k, x: r.x, y: r.y, w: r.w, h: r.h, head, move, n: r.list.length,
        tiles: squarify(r.list.map(s => ({ s, v: val(s) })).sort((a, b) => b.v - a.v), r.x + 1, r.y + head + 1, r.w - 2, r.h - head - 2) });
    }
    return out;
  }, [x, W, H, by, size, only]);
  const sectors = useMemo(() => [...new Set((x?.shares || []).map(s => s.s))].sort(), [x]);
  return <section aria-label="Market heat map" className="card p-4 lg:p-5">
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <div><h3 className="text-[22px] font-semibold tracking-tight">The market, by sector</h3><p className="text-[12.5px] text-ink3">The {x?.shares?.length || 600} largest listed shares, each block sized by its market value, coloured by its move. {x && `Prices of ${x.on}.`}</p></div>
      <div className="ml-auto flex flex-wrap items-center gap-2 text-[12.5px]">
        <span className="text-ink3">Colour by</span><div className="flex rounded-full bg-white/[.05] p-0.5 ring-1 ring-white/10">{BY.map(([k, t]) => <button key={k} onClick={() => { setBy(k); localStorage.setItem("heatBy", k); }} className={"rounded-full px-2.5 py-0.5 transition " + (by === k ? "bg-white text-black" : "text-ink2 hover:text-ink")}>{t}</button>)}</div>
        <span className="text-ink3">Size by</span><div className="flex rounded-full bg-white/[.05] p-0.5 ring-1 ring-white/10">{[["cap", "Market value"], ["one", "Same size"]].map(([k, t]) => <button key={k} onClick={() => setSize(k)} className={"rounded-full px-2.5 py-0.5 transition " + (size === k ? "bg-white text-black" : "text-ink2 hover:text-ink")}>{t}</button>)}</div>
        <select value={only} onChange={e => setOnly(e.target.value)} className="rounded-full bg-white/[.05] px-3 py-1 text-ink2 ring-1 ring-white/10 outline-none"><option value="">All sectors</option>{sectors.map(s => <option key={s}>{s}</option>)}</select>
      </div></div>
    <div ref={box} className="relative w-full overflow-hidden rounded-[14px] bg-[#07091a]" style={{ height: H }} onMouseLeave={() => setTip(null)}>
      {!x ? <div className="p-4"><Wait /></div> : laid.map(r => <div key={r.sector}>
        <div className="absolute border border-[#07091a]" style={{ left: r.x, top: r.y, width: r.w, height: r.h }} />
        {r.head > 0 && <button onClick={() => setOnly(only ? "" : r.sector)} className="absolute flex items-center gap-1.5 truncate px-1.5 text-left text-[11.5px] font-semibold text-white/90 hover:text-white" style={{ left: r.x + 1, top: r.y + 1, width: r.w - 2, height: r.head }} title={only ? "All sectors" : `${r.sector} alone`}>
          <span className="truncate">{r.sector}</span><span className="tabular-nums" style={{ color: r.move > 0 ? "#7be0a3" : r.move < 0 ? "#ff9aa2" : "#cfcfe0" }}>{pct(r.move, 1)}</span></button>}
        {r.tiles.map(t => { const v = t.s[by], area = t.w * t.h, f = Math.min(34, Math.sqrt(area) / 4.2, (t.w - 6) / (t.s.t.length * .64)), fits = f >= 8.5;  // the name fits its block, or is left out
          return <div key={t.s.t} onMouseMove={e => { const b = box.current.getBoundingClientRect(); setTip({ s: t.s, x: e.clientX - b.left, y: e.clientY - b.top }); }} onDoubleClick={() => { location.hash = "q=" + encodeURIComponent(t.s.n); }}
            className="absolute flex cursor-pointer flex-col items-center justify-center overflow-hidden border border-[#07091a] text-center text-white transition-[filter] hover:z-10 hover:brightness-125"
            style={{ left: t.x, top: t.y, width: t.w, height: t.h, background: v == null ? "#3a3a4a" : HEAT(.5 + v / lim / 2) }}>
            {fits && t.h > 14 && <span className="leading-none font-bold tracking-tight" style={{ fontSize: f }}>{t.s.t}</span>}
            {fits && t.w > 34 && t.h > f * 2.2 && <span className="mt-0.5 leading-none tabular-nums opacity-90" style={{ fontSize: Math.max(9, f * .62) }}>{pct(v, 2)}</span>}
          </div>; })}
      </div>)}
      {tip && <div className="pointer-events-none absolute z-30 w-[236px] rounded-[14px] bg-[#f4f5ff] p-3 text-[#0b1026] shadow-[0_20px_50px_-12px_#000]" style={{ left: Math.min(tip.x + 14, W - 250), top: Math.min(tip.y + 14, H - 210) }}>
        <div className="truncate text-[13px] font-semibold">{tip.s.n} <span className="font-normal text-[#5a6190]">({tip.s.t})</span></div>
        <div className="text-[20px] font-bold tabular-nums" style={{ color: (tip.s[by] ?? 0) >= 0 ? "#137a45" : "#c2283a" }}>{pct(tip.s[by], 2)} <span className="text-[12px] font-normal text-[#5a6190]">{BY.find(b => b[0] === by)[1].toLowerCase()}</span></div>
        <div className="mt-1 rounded-lg bg-white p-1.5 ring-1 ring-[#0b1026]/10"><div className="flex justify-between text-[11px] text-[#5a6190]"><span>last 40 days</span><span className="font-semibold text-[#0b1026] tabular-nums">{rs(tip.s.p)}</span></div><Spark line={tip.s.l} up={(tip.s.l?.at(-1) ?? 0) >= (tip.s.l?.[0] ?? 0)} /></div>
        <div className="mt-1.5 grid grid-cols-4 gap-1 text-center text-[10.5px]">{BY.map(([k, t]) => <div key={k}><div className="text-[#5a6190]">{t}</div><div className="font-semibold tabular-nums" style={{ color: (tip.s[k] ?? 0) >= 0 ? "#137a45" : "#c2283a" }}>{pct(tip.s[k], 1)}</div></div>)}</div>
        <div className="mt-1.5 flex justify-between text-[11px] text-[#5a6190]"><span className="truncate">{tip.s.s}</span><span className="shrink-0 pl-2 tabular-nums">{crore(tip.s.cap)}{tip.s.pe ? ` · P/E ${tip.s.pe.toFixed(1)}` : ""}</span></div>
      </div>}
    </div>
    <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[12px] text-ink3"><span>Double-click a block to open the company; click a sector's name to see it alone.</span>
      <div className="ml-auto flex overflow-hidden rounded-md">{[-1, -.75, -.5, -.25, 0, .25, .5, .75, 1].map(k => <span key={k} className="px-2 py-0.5 text-[11px] font-semibold text-white tabular-nums" style={{ background: HEAT(.5 + k / 2) }}>{k > 0 ? "+" : k < 0 ? "−" : "±"}{(Math.abs(k) * lim * 100).toFixed(lim < .1 ? 1 : 0)}%</span>)}</div></div>
  </section>;
}

// ---- the optimiser: a portfolio of n shares is a point in n dimensions ----
const POINTS = [["now", "Yours now", "#ffffff"], ["least", "Least risk", "#8ccaff"], ["best", "Most return per risk", "#ffcf8a"], ["balance", "Balance for your risk", "#ff9fbd"], ["equal", "Equal weights", "#9fa6cf"]];

function Cloud({ o, hover, setHover }) {
  const Wd = 640, Hd = 420, P = { l: 52, r: 16, t: 16, b: 40 }, all = [...o.cloud.map(p => [p[0], p[1]]), ...o.frontier.map(p => [p.vol, p.ret]), ...o.shares.map(s => [s.swing, s.expected])];
  const v1 = Math.max(...all.map(p => p[0])) * 1.05, r0 = Math.min(...all.map(p => p[1])) - .01, r1 = Math.max(...all.map(p => p[1])) + .01, v0 = Math.max(0, Math.min(...all.map(p => p[0])) - .02);
  const X = v => P.l + (v - v0) / (v1 - v0) * (Wd - P.l - P.r), Y = r => Hd - P.b - (r - r0) / (r1 - r0) * (Hd - P.t - P.b);
  const sh = o.cloud.map(p => p[2]), s0 = Math.min(...sh), s1 = Math.max(...sh);
  const ticks = (a, b, n) => Array.from({ length: n + 1 }, (_, i) => a + (b - a) * i / n);
  return <svg viewBox={`0 0 ${Wd} ${Hd}`} className="w-full" role="img" aria-label="Every mix of these shares: risk across, expected return up">
    {ticks(r0, r1, 5).map(r => <g key={r}><line x1={P.l} x2={Wd - P.r} y1={Y(r)} y2={Y(r)} stroke="#fff" opacity=".06" /><text x={P.l - 6} y={Y(r) + 4} textAnchor="end" className="fill-ink3" style={{ font: "10.5px var(--font-sans)" }}>{(r * 100).toFixed(0)}%</text></g>)}
    {ticks(v0, v1, 5).map(v => <text key={v} x={X(v)} y={Hd - P.b + 16} textAnchor="middle" className="fill-ink3" style={{ font: "10.5px var(--font-sans)" }}>{(v * 100).toFixed(0)}%</text>)}
    <text x={(Wd + P.l) / 2} y={Hd - 4} textAnchor="middle" className="fill-ink3" style={{ font: "11.5px var(--font-sans)" }}>risk: swing a year →</text>
    <text transform={`translate(13 ${(Hd - P.b) / 2}) rotate(-90)`} textAnchor="middle" className="fill-ink3" style={{ font: "11.5px var(--font-sans)" }}>expected return a year →</text>
    {o.cloud.map((p, i) => <circle key={i} cx={X(p[0])} cy={Y(p[1])} r="2.1" fill={VIRIDIS((p[2] - s0) / (s1 - s0 || 1))} opacity=".75" />)}
    <motion.path d={o.frontier.map((p, i) => (i ? "L" : "M") + X(p.vol).toFixed(1) + "," + Y(p.ret).toFixed(1)).join("")} fill="none" stroke="#fff" strokeWidth="2.5" strokeLinecap="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1 }} />
    {o.shares.map(s => <g key={s.t}><rect x={X(s.swing) - 3.5} y={Y(s.expected) - 3.5} width="7" height="7" transform={`rotate(45 ${X(s.swing)} ${Y(s.expected)})`} fill="#0b1026" stroke="#d3d7f2" strokeWidth="1.2" />
      <text x={X(s.swing) + 7} y={Y(s.expected) + 3.5} className="fill-ink2" style={{ font: "10px var(--font-sans)" }}>{s.t}</text></g>)}
    {POINTS.filter(([k]) => o.points[k]).map(([k, t, c]) => { const p = o.points[k], on = hover === k;
      return <g key={k} onMouseEnter={() => setHover(k)} onMouseLeave={() => setHover(null)} className="cursor-pointer">
        <circle cx={X(p.swing)} cy={Y(p.expected)} r={on ? 15 : 11} fill={c} opacity=".18" /><circle cx={X(p.swing)} cy={Y(p.expected)} r="6" fill={c} stroke="#0b1026" strokeWidth="1.5" />
        {on && <text x={X(p.swing) + 12} y={Y(p.expected) - 10} className="fill-ink" style={{ font: "600 12px var(--font-sans)" }}>{t}: {pct(p.expected)} for {plain(p.swing)} swing</text>}</g>; })}
  </svg>;
}

// A surface over two weights, drawn with a turnable view: drag to turn it, as a 3D plot would.
function Surface({ o, z }) {
  const cv = useRef(), [view, setView] = useState({ az: -.75, el: .5 }), drag = useRef(null), [hint, setHint] = useState(null);
  const s = o.surface, grid = s[z], steps = s.steps;
  const vals = grid.flat().filter(v => v != null), lo = Math.min(...vals), hi = Math.max(...vals);
  const best = useMemo(() => { let b = null; grid.forEach((row, i) => row.forEach((v, j) => { if (v != null && (b == null || (z === "swing" ? v < b.v : v > b.v))) b = { i, j, v }; })); return b; }, [grid, z]);
  useEffect(() => {
    const c = cv.current, dpr = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; c.width = w * dpr; c.height = h * dpr;
    const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const { az, el } = view, ca = Math.cos(az), sa = Math.sin(az), ce = Math.cos(el), se = Math.sin(el), k = Math.min(w, h) * .56;
    // the box: x and y from 0 to 1 (weights), z from lo to hi, centred
    const P = (x, y, zz) => { const X = x - .5, Y = y - .5, Z = ((zz - lo) / (hi - lo || 1) - .5) * .8; const x1 = X * ca - Y * sa, y1 = X * sa + Y * ca; const d = y1 * ce - Z * se, up = y1 * se + Z * ce; const f = 1 / (1 + d * .35); return [w / 2 + x1 * k * f, h * .5 - up * k * f, d]; };
    const line = (a, b, st, lw = 1) => { g.strokeStyle = st; g.lineWidth = lw; g.beginPath(); g.moveTo(...a.slice(0, 2)); g.lineTo(...b.slice(0, 2)); g.stroke(); };
    // the floor and back walls with a grid, as in the picture
    g.font = "10.5px Archivo, sans-serif"; g.fillStyle = "#9fa6cf";
    for (let t = 0; t <= 1.0001; t += .2) { line(P(t, 0, lo), P(t, 1, lo), "#ffffff14"); line(P(0, t, lo), P(1, t, lo), "#ffffff14"); }
    const back = [[0, 0], [1, 0], [1, 1], [0, 1]].map(([a, b]) => ({ a, b, d: P(a, b, lo)[2] })).sort((p, q) => q.d - p.d)[0];
    for (let t = 0; t <= 1.0001; t += .25) { const zz = lo + (hi - lo) * t; line(P(back.a, 0, zz), P(back.a, 1, zz), "#ffffff10"); line(P(0, back.b, zz), P(1, back.b, zz), "#ffffff10"); }
    line(P(back.a, back.b, lo), P(back.a, back.b, hi), "#ffffff30");
    // the quads, far ones first
    const quads = [];
    for (let i = 0; i < steps.length - 1; i++) for (let j = 0; j < steps.length - 1; j++) {
      const c4 = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]].filter(([a, b]) => grid[a]?.[b] != null);
      if (c4.length < 3) continue;
      const pts = c4.map(([a, b]) => P(steps[a], steps[b], grid[a][b])), avg = c4.reduce((m, [a, b]) => m + grid[a][b], 0) / c4.length;
      quads.push({ pts, d: pts.reduce((m, p) => m + p[2], 0) / pts.length, v: avg });
    }
    quads.sort((a, b) => b.d - a.d);
    for (const q of quads) { const col = VIRIDIS((q.v - lo) / (hi - lo || 1)); g.fillStyle = col; g.strokeStyle = col; g.lineWidth = .6; g.beginPath(); q.pts.forEach((p, n) => n ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); g.closePath(); g.fill(); g.stroke(); }
    // the best point: a ring and a stalk down to the floor
    if (best) { const top = P(steps[best.i], steps[best.j], best.v), foot = P(steps[best.i], steps[best.j], lo); line(top, foot, "#ffffffaa", 1.2); g.fillStyle = "#fff"; g.beginPath(); g.arc(top[0], top[1], 4.5, 0, 7); g.fill(); g.strokeStyle = "#0b1026"; g.lineWidth = 1.5; g.stroke(); }
    // ticks and names of the axes
    g.fillStyle = "#c9cdee";
    const lab = (p, t, al = "center") => { g.textAlign = al; g.fillText(t, p[0], p[1]); };
    for (let t = 0; t <= 1.0001; t += .2) { lab(P(t, -.08, lo), Math.round(t * 100) + "%"); lab(P(1.08, t, lo), Math.round(t * 100) + "%"); }
    for (let t = 0; t <= 1.0001; t += .25) { const zz = lo + (hi - lo) * t; lab(P(back.a ? 1.04 : -.04, back.b ? 1.04 : -.04, zz), z === "sharpe" ? zz.toFixed(2) : (zz * 100).toFixed(1) + "%", "left"); }
    g.font = "600 12px Archivo, sans-serif"; g.fillStyle = "#f4f5ff";
    lab(P(.5, -.3, lo), s.x + " weight"); lab(P(1.34, .5, lo), s.y + " weight");
  }, [view, grid, lo, hi, steps, best, s.x, s.y, z]);
  const down = e => { drag.current = { x: e.clientX, y: e.clientY, ...view }; e.currentTarget.setPointerCapture(e.pointerId); };
  const move = e => { if (!drag.current) return; const d = drag.current; setView({ az: d.az + (e.clientX - d.x) * .008, el: Math.max(-.1, Math.min(1.4, d.el + (e.clientY - d.y) * .006)) }); };
  useEffect(() => { if (best) setHint({ x: steps[best.i], y: steps[best.j], v: best.v }); }, [best, steps]);
  return <div className="relative">
    <canvas ref={cv} className="h-[420px] w-full cursor-grab touch-none active:cursor-grabbing" onPointerDown={down} onPointerMove={move} onPointerUp={() => { drag.current = null; }} aria-label={`Surface of ${z} over the weights of ${s.x} and ${s.y}`} />
    <button onClick={() => setView({ az: -.75, el: .5 })} className="absolute top-1 right-1 inline-flex items-center gap-1 rounded-full bg-white/[.06] px-2.5 py-1 text-[11.5px] text-ink2 ring-1 ring-white/10 hover:text-ink"><RotateCcw size={12} />Reset view</button>
    {hint && <div className="pointer-events-none absolute top-1 left-1 rounded-[10px] bg-black/40 px-2.5 py-1.5 text-[11.5px] text-ink2 ring-1 ring-white/10 backdrop-blur">{z === "swing" ? "Least swing" : z === "sharpe" ? "Most return per risk" : "Highest return"} on this slice: <b className="text-ink">{z === "sharpe" ? hint.v.toFixed(2) : plain(hint.v)}</b><br />at {Math.round(hint.x * 100)}% {s.x}, {Math.round(hint.y * 100)}% {s.y}</div>}
    <div className="mt-1 flex items-center gap-2 text-[11px] text-ink3"><span>{z === "sharpe" ? lo.toFixed(2) : plain(lo)}</span><span className="h-2 flex-1 rounded-full" style={{ background: `linear-gradient(90deg, ${[0, .2, .4, .6, .8, 1].map(VIRIDIS).join(",")})` }} /><span>{z === "sharpe" ? hi.toFixed(2) : plain(hi)}</span></div>
  </div>;
}

function Corr({ o }) {
  const n = o.shares.length, c = Math.max(14, Math.min(30, 360 / n));
  return <div className="overflow-x-auto"><table className="border-separate border-spacing-[2px] text-[10px]"><thead><tr><th />{o.shares.map(s => <th key={s.t} className="h-14 align-bottom font-normal text-ink3"><div className="origin-bottom-left translate-x-2 -rotate-50 whitespace-nowrap">{s.t}</div></th>)}</tr></thead>
    <tbody>{o.shares.map((s, i) => <tr key={s.t}><td className="pr-1.5 text-right whitespace-nowrap text-ink3">{s.t}</td>{o.corr[i].map((v, j) => <td key={j} title={`${s.t} and ${o.shares[j].t} move together ${v.toFixed(2)}`} style={{ width: c, height: c, background: i === j ? "#ffffff14" : `rgba(${v > 0 ? "255,122,134" : "91,227,160"},${Math.min(.9, Math.abs(v))})` }} className="rounded-[3px] text-center tabular-nums text-white/80">{n <= 12 && i !== j ? v.toFixed(1) : ""}</td>)}</tr>)}</tbody></table></div>;
}

export function Optimiser() {
  const [o, setO] = useState(null), [wrong, setWrong] = useState(""), [busy, setBusy] = useState(false), [src, setSrc] = useState(() => localStorage.getItem("optSrc") || ""), [typed, setTyped] = useState(""), [risk, setRisk] = useState("medium"), [axes, setAxes] = useState(""), [z, setZ] = useState("sharpe"), [hover, setHover] = useState(null), [saved, setSaved] = useState(""), [keep, setKeep] = useState("best");
  const load = (q) => { setBusy(true); setWrong(""); get("optimise", q).then(r => { setO(r); setBusy(false); }).catch(e => { setWrong(e.message); setBusy(false); }); };
  useEffect(() => { load({ ...(src.startsWith("t:") ? { tickers: src.slice(2) || "*" } : { name: src }), risk, axes }); }, [src, risk, axes]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const k = () => load({ ...(src.startsWith("t:") ? { tickers: src.slice(2) || "*" } : { name: src }), risk, axes }); addEventListener("folio-changed", k); return () => removeEventListener("folio-changed", k); }); // eslint-disable-line react-hooks/exhaustive-deps
  const pickSrc = v => { setSrc(v); setAxes(""); localStorage.setItem("optSrc", v); setSaved(""); };
  const save = async () => {
    const p = o.points[keep], amount = o.amount || 1e6, price = Object.fromEntries(o.shares.map(s => [s.t, s.price]));
    const holdings = Object.entries(p.weights).map(([t, w]) => ({ ticker: t, shares: Math.floor(amount * w / price[t]) })).filter(h => h.shares > 0);
    const name = `${(o.label || "Mix").slice(0, 22)} ${keep === "least" ? "least risk" : keep === "best" ? "best" : "balanced"}`.slice(0, 40);
    const r = await post("folio/save", { name, amount, risk: o.risk, holdings }), j = await r.json();
    setSaved(r.ok ? `Saved as ${j.name}, bought today at today's prices` : "✕ " + (j.error || "It was not saved")); if (r.ok) dispatchEvent(new CustomEvent("folio-saved", { detail: j.name }));
  };
  const tile = (k, label, f, good) => { const a = o.points.now?.[k], b = o.points[keep]?.[k], d = a == null || b == null ? null : (good === "low" ? a - b : b - a);
    return <div className="rounded-[16px] bg-gradient-to-b from-white/[.07] to-white/[.02] p-3.5 ring-1 ring-white/10"><div className="text-[11.5px] text-ink3">{label}</div>
      <div className="mt-0.5 text-[22px] font-semibold tabular-nums">{f(b)}</div>
      {a != null && <div className="text-[11.5px] tabular-nums text-ink3">now {f(a)} {d != null && Math.abs(d) > 1e-4 && <span className={d > 0 ? "text-up" : "text-down"}>· {d > 0 ? "better" : "worse"}</span>}</div>}</div>; };
  return <section aria-label="Portfolio optimiser" className="card relative overflow-hidden p-5 lg:p-6">
    <div className="pointer-events-none absolute -top-28 -left-20 size-96 rounded-full bg-[#7b5cff]/15 blur-[90px]" /><div className="pointer-events-none absolute -right-24 -bottom-32 size-96 rounded-full bg-[#fde725]/[.06] blur-[90px]" />
    <div className="relative flex flex-wrap items-start gap-3">
      <div className="min-w-0 flex-1"><p className="text-[12px] tracking-wide text-[#c6a8ff] uppercase">Portfolio in n dimensions</p><h3 className="display text-[34px] leading-tight">Least risk, most return</h3>
        <p className="max-w-3xl text-ink2">A portfolio of n shares is a point in n dimensions: one weight for each share. Each point has an expected return and a risk (its swing a year). Below are {o ? o.cloud.length.toLocaleString("en-IN") : "thousands of"} mixes drawn at random; the white line is the efficient frontier, the least risk for each return. On it sit the mix with the least risk, the one with the most return per unit of risk, and the balance for the risk you choose.</p></div></div>
    <div className="relative mt-4 flex flex-wrap items-center gap-1.5 text-[12.5px]">
      {(o?.portfolios || []).map(n => <button key={n} onClick={() => pickSrc(n)} className={"rounded-full px-3 py-1 ring-1 transition " + (o?.label === n ? "bg-white text-black ring-white" : "bg-white/[.05] text-ink2 ring-white/10 hover:text-ink")}>{n}</button>)}
      <button onClick={() => pickSrc("t:")} className={"rounded-full px-3 py-1 ring-1 transition " + (o?.label === "Top ten stock picks" ? "bg-white text-black ring-white" : "bg-white/[.05] text-ink2 ring-white/10 hover:text-ink")}>Top ten stock picks</button>
      <form onSubmit={e => { e.preventDefault(); if (typed.trim()) pickSrc("t:" + typed.replace(/\s+/g, "").toUpperCase()); }} className="flex items-center gap-1"><input value={typed} onChange={e => setTyped(e.target.value)} placeholder="or type shares: TCS, INFY, HDFCBANK…" className="w-64 rounded-full bg-white/[.05] px-3 py-1 text-ink outline-none ring-1 ring-white/10 focus:ring-white/30" /><button className="rounded-full bg-white/[.08] px-3 py-1 text-ink2 ring-1 ring-white/10 hover:text-ink">Try</button></form>
      <span className="ml-auto text-ink3">Your risk</span><div className="flex rounded-full bg-white/[.05] p-0.5 ring-1 ring-white/10">{["low", "medium", "high"].map(k => <button key={k} onClick={() => setRisk(k)} className={"rounded-full px-2.5 py-0.5 capitalize transition " + (risk === k ? "bg-white text-black" : "text-ink2 hover:text-ink")}>{k}</button>)}</div>
      {busy && <span className="h-2 w-2 animate-pulse rounded-full bg-[#c6a8ff]" />}
    </div>
    {wrong && <p className="relative mt-3 text-[13px] text-down">{wrong}</p>}
    {!o ? <div className="relative mt-4"><Wait /></div> : <div className="relative">
      {o.gone?.length > 0 && <p className="mt-2 text-[12px] text-ink3">Left out, too few prices over two years: {o.gone.join(", ")}.</p>}
      <div className="mt-4 flex flex-wrap items-center gap-1.5 text-[12.5px]"><span className="text-ink3">Show</span>{POINTS.filter(([k]) => k !== "now" && o.points[k]).map(([k, t, c]) => <button key={k} onClick={() => setKeep(k)} className={"inline-flex items-center gap-1.5 rounded-full px-3 py-1 ring-1 transition " + (keep === k ? "bg-white/15 text-ink ring-white/30" : "bg-white/[.04] text-ink3 ring-white/10 hover:text-ink2")}><span className="size-2.5 rounded-full" style={{ background: c }} />{t}</button>)}
        {o.points.now && <span className="text-ink3">against yours now</span>}</div>
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
        {tile("expected", "Expected return a year", v => pct(v, 1), "high")}{tile("swing", "Risk: swing a year", v => plain(v, 1), "low")}{tile("sharpe", "Return per risk (Sharpe)", v => v == null ? "–" : v.toFixed(2), "high")}
        {tile("past_year", "Past year at these weights", v => pct(v, 1), "high")}{tile("past_two", "Past two years", v => pct(v, 1), "high")}{tile("worst_fall", "Worst fall", v => pct(v, 1), "high")}</div>
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <div className="rounded-[18px] bg-[#0a0f2480] p-3 ring-1 ring-white/10"><div className="mb-1 flex items-center gap-2 text-[13px]"><Orbit size={15} className="text-[#c6a8ff]" /><span className="font-semibold">Every mix: risk against return</span><span className="ml-auto text-[11px] text-ink3">colour: return per risk · ◆ one share alone</span></div>
          <Cloud o={o} hover={hover} setHover={setHover} />
          <div className="flex flex-wrap gap-3 text-[11.5px] text-ink3">{POINTS.filter(([k]) => o.points[k]).map(([k, t, c]) => <span key={k} onMouseEnter={() => setHover(k)} onMouseLeave={() => setHover(null)} className="inline-flex cursor-default items-center gap-1.5"><span className="size-2.5 rounded-full" style={{ background: c }} />{t}</span>)}</div></div>
        <div className="rounded-[18px] bg-[#0a0f2480] p-3 ring-1 ring-white/10"><div className="mb-1 flex flex-wrap items-center gap-2 text-[13px]"><Box size={15} className="text-[#fde725]" /><span className="font-semibold">A slice through n dimensions</span>
          <select value={o.surface.x} onChange={e => setAxes(e.target.value + "," + (e.target.value === o.surface.y ? o.surface.x : o.surface.y))} className="rounded-full bg-white/[.06] px-2 py-0.5 text-[12px] ring-1 ring-white/10 outline-none">{o.shares.map(s => <option key={s.t}>{s.t}</option>)}</select>
          <span className="text-ink3">and</span>
          <select value={o.surface.y} onChange={e => setAxes((e.target.value === o.surface.x ? o.surface.y : o.surface.x) + "," + e.target.value)} className="rounded-full bg-white/[.06] px-2 py-0.5 text-[12px] ring-1 ring-white/10 outline-none">{o.shares.map(s => <option key={s.t}>{s.t}</option>)}</select>
          <div className="ml-auto flex rounded-full bg-white/[.05] p-0.5 text-[11.5px] ring-1 ring-white/10">{[["sharpe", "Return per risk"], ["expected", "Return"], ["swing", "Risk"]].map(([k, t]) => <button key={k} onClick={() => setZ(k)} className={"rounded-full px-2 py-0.5 transition " + (z === k ? "bg-white text-black" : "text-ink2 hover:text-ink")}>{t}</button>)}</div></div>
          <Surface o={o} z={z} />
          <p className="text-[11px] text-ink3">Across: the weights of two shares, 0 to 100%; the rest in the proportions of {o.points.now ? "yours now" : "the mix with most return per risk"}. Drag to turn it.</p></div>
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <div className="overflow-x-auto"><div className="mb-2 flex items-center gap-2 text-[13px]"><Grid3x3 size={15} className="text-[#8ccaff]" /><span className="font-semibold">The weights, share by share</span></div>
          <table className="w-full min-w-[720px] text-[12.5px]"><thead><tr className="text-left text-[11px] text-ink3"><th className="py-1.5 font-normal">Share</th><th className="px-2 text-right font-normal">Expected</th><th className="px-2 text-right font-normal">Swing</th><th className="px-2 text-right font-normal">Beta</th><th className="px-2 text-right font-normal">Rank</th>
            {POINTS.filter(([k]) => o.points[k]).map(([k, t, c]) => <th key={k} className="px-2 text-right font-normal"><span className="inline-flex items-center gap-1"><span className="size-2 rounded-full" style={{ background: c }} />{t}</span></th>)}</tr></thead>
            <tbody>{o.shares.map(s => <tr key={s.t} className="border-t border-white/[.06]"><td className="py-1.5 pr-2"><b>{s.t}</b> <span className="text-[11px] text-ink3">{s.sector}</span></td><td className="px-2 text-right tabular-nums">{pct(s.expected)}</td><td className="px-2 text-right tabular-nums">{plain(s.swing)}</td><td className="px-2 text-right tabular-nums">{s.beta.toFixed(2)}</td><td className="px-2 text-right tabular-nums">{s.rank ?? "–"}</td>
              {POINTS.filter(([k]) => o.points[k]).map(([k, , c]) => { const w = o.points[k].weights[s.t] || 0; return <td key={k} className="px-2"><div className="flex items-center justify-end gap-1.5"><div className="h-1.5 w-14 overflow-hidden rounded-full bg-white/[.06]"><div className="h-full rounded-full" style={{ width: `${w * 100}%`, background: c }} /></div><span className="w-10 text-right tabular-nums">{w ? Math.round(w * 100) + "%" : "–"}</span></div></td>; })}</tr>)}</tbody></table>
          <div className="mt-3 flex flex-wrap items-center gap-2"><button onClick={save} className="inline-flex items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-[13px] font-semibold text-black hover:bg-white/85"><Check size={14} />Keep “{POINTS.find(p => p[0] === keep)[1]}” as a new portfolio</button>
            <span className="text-[11.5px] text-ink3">{o.points.now ? `With ${o.label}'s money today` : "With ₹10 lakh"}; whole shares only.</span>{saved && <span className={"text-[12.5px] " + (saved.startsWith("✕") ? "text-down" : "text-up")}>{saved}</span>}</div></div>
        <div><div className="mb-2 text-[13px] font-semibold">How they move together</div><Corr o={o} /><p className="mt-2 text-[11px] text-ink3">Red: they rise and fall together, little to gain from holding both. Green: they move apart, and together they swing less than alone.</p></div>
      </div>
      <p className="dim mt-4 text-[11.5px]">Expected return a year: treasury bills ({(o.rf * 100).toFixed(1)}%) + beta to the Sensex × a 6% market premium + a small tilt for the predictor's rank; a past average is a poor guess of the next year. Risk from two years of daily returns, shrunk (Ledoit and Wolf). Long only, at most {Math.round(o.cap * 100)}% in one share. The past columns are hindsight. A model, not a promise; for research, not investment advice.</p>
    </div>}
  </section>;
}

export function MarketTop() { const x = useHeat(); return <><Tape x={x} /><Heat x={x} /></>; }
