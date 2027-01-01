// Personal portfolio: every portfolio at once, and everything that was about them on Papers and strategies (the predictor, profit and
// loss, your portfolios, the ideas and the reading list). Nik, 1 Jan 2027: "Build this tab like a million dollar project. Make it super
// fast." The pictures: a personal stock portfolio dashboard, a fund dashboard, and a model portfolio page (performance against a
// benchmark by span, holdings mix, sector exposure, the downside).
// Fast: one answer for the whole tab (folio/overview, kept on the server a minute), asked for as soon as the page opens; each part is
// drawn the first time it is opened and then kept, so moving between them is instant.
import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { ArrowDownRight, ArrowUpRight, ChevronDown, Search } from "lucide-react";
import { Wait, day, get } from "./bits.jsx";
import { Curve, Ideas, Machine, Pnl } from "./desk.jsx";
import { Folio } from "./folio.jsx";

const rupees = v => v == null ? "–" : (v < 0 ? "−₹" : "₹") + Math.abs(Math.round(v)).toLocaleString("en-IN");
const big = v => v == null ? "–" : Math.abs(v) >= 1e7 ? "₹" + (v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " cr" : Math.abs(v) >= 1e5 ? "₹" + (v / 1e5).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " lakh" : rupees(v);
const pct = (v, n = 2) => v == null || !isFinite(v) ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(n) + "%";
const tone = v => v == null || Math.abs(v) < 1e-6 ? "text-ink2" : v > 0 ? "text-up" : "text-down";
const BLUE = "#6f8cff", GREY = "#8a90b4";
const MIX = ["#6f8cff", "#3fb68b", "#f0a23b", "#8b6cf0", "#e0605a", "#4fb0e0", "#d9508f", "#2fb5a8", "#e07a3a", "#8fc43f", "#b38cff", "#ffcf8a"];
const SPAN = { "1W": "1 week", "1M": "1 month", "3M": "3 months", "6M": "6 months", YTD: "This year", "1Y": "1 year" };

// asked for when the page opens, so the tab is there at once
// the portfolio chosen at P: (Nik, 1 Jan 2027: "in P:All there should be Portfolio Selection dropdown"); "" is all of them
let first = null;
const chosen = () => localStorage.getItem("personalPick") || "";
const load = (name = chosen()) => (first = get("folio/overview", name ? { name } : {}).catch(e => ({ wrong: e.message })));
load();

function Kpi({ k, v, sub, cls = "" }) {
  return <div className="min-w-0 flex-1 border-l border-white/10 px-5 first:border-l-0 first:pl-0">
    <div className="font-mono text-[11px] tracking-[.18em] text-ink3 uppercase">{k}</div>
    <div className={"mt-1.5 text-[30px] leading-none font-semibold tracking-tight tabular-nums " + cls}>{v}</div>
    {sub && <div className="mt-1.5 text-[12.5px] text-ink3">{sub}</div>}
  </div>;
}

// returns over each span, the portfolios against the Sensex, as grouped bars
function Bars({ rows, ytd }) {
  const spans = Object.keys(SPAN), W = 900, H = 250, P = { l: 40, r: 8, t: 12, b: 30 }, vals = rows.flatMap(r => spans.map(s => r.spans?.[s])).filter(v => v != null);
  const hi = Math.max(.02, ...vals) * 1.15, lo = Math.min(0, ...vals) * 1.15, Y = v => P.t + (hi - v) / (hi - lo) * (H - P.t - P.b), gw = (W - P.l - P.r) / spans.length, bw = Math.min(26, gw / (rows.length + 1.5));
  const ticks = [lo, 0, hi / 2, hi].filter((v, i, a) => a.indexOf(v) === i);
  return <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Returns over each span against the Sensex">
    {ticks.map(v => <g key={v}><line x1={P.l} x2={W - P.r} y1={Y(v)} y2={Y(v)} stroke="#fff" opacity={v === 0 ? .25 : .06} /><text x={P.l - 6} y={Y(v) + 4} textAnchor="end" className="fill-ink3" style={{ font: "10.5px var(--font-mono)" }}>{(v * 100).toFixed(0)}%</text></g>)}
    {spans.map((s, i) => <g key={s}>
      {rows.map((r, j) => { const v = r.spans?.[s]; if (v == null) return null; const x = P.l + i * gw + (gw - bw * rows.length) / 2 + j * bw;
        return <motion.rect key={j} x={x + 2} width={bw - 4} rx="2" fill={r.color} initial={{ y: Y(0), height: 0 }} animate={{ y: Math.min(Y(v), Y(0)), height: Math.abs(Y(v) - Y(0)) }} transition={{ duration: .6, delay: i * .04 }}><title>{r.name}, {SPAN[s]}: {pct(v)}</title></motion.rect>; })}
      <text x={P.l + i * gw + gw / 2} y={H - 8} textAnchor="middle" className="fill-ink3" style={{ font: "11px var(--font-mono)" }}>{s === "YTD" ? ytd || s : s}</text></g>)}
  </svg>;
}

function Donut({ parts, size = 190, label }) {
  const [on, setOn] = useState(null), R = size / 2, r0 = R * .6, tot = parts.reduce((a, p) => a + p[1], 0) || 1;
  let a = -Math.PI / 2;
  const arcs = parts.map(([k, v], i) => { const s = a, e = a + v / tot * Math.PI * 2; a = e; return { k, v, s, e, c: k === "Others" ? "#4a5178" : MIX[i % MIX.length] }; });
  const arc = (s, e) => { const p = (r, t) => `${R + r * Math.cos(t)},${R + r * Math.sin(t)}`, L = e - s > Math.PI ? 1 : 0; return e - s > 6.28 ? `M${p(R, 0)}A${R},${R} 0 1 1 ${p(R, 3.14159)}A${R},${R} 0 1 1 ${p(R, 0)}Z` : `M${p(R, s)}A${R},${R} 0 ${L} 1 ${p(R, e)}L${p(r0, e)}A${r0},${r0} 0 ${L} 0 ${p(r0, s)}Z`; };
  const hit = on == null ? null : arcs[on];
  return <div className="flex flex-wrap items-center gap-5">
    <svg width={size} height={size} className="shrink-0">{arcs.map((x, i) => <path key={x.k} d={arc(x.s, x.e)} fill={x.c} stroke="#0f1533" strokeWidth="1.5" opacity={on == null || on === i ? 1 : .4} onMouseEnter={() => setOn(i)} onMouseLeave={() => setOn(null)} />)}
      <text x={R} y={R + 2} textAnchor="middle" className="fill-ink" style={{ font: "600 26px var(--font-sans)" }}>{hit ? (hit.v / tot * 100).toFixed(1) + "%" : label[0]}</text>
      <text x={R} y={R + 20} textAnchor="middle" className="fill-ink3" style={{ font: "10px var(--font-mono)", letterSpacing: ".15em" }}>{hit ? hit.k.slice(0, 14).toUpperCase() : label[1]}</text></svg>
    <ul className="grid min-w-[200px] flex-1 grid-cols-2 gap-x-4 gap-y-1.5 text-[12.5px]">{arcs.map((x, i) => <li key={x.k} onMouseEnter={() => setOn(i)} onMouseLeave={() => setOn(null)} className="flex cursor-default items-center gap-2 truncate"><span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: x.c }} /><span className="truncate">{x.k}</span><span className="ml-auto text-ink3 tabular-nums">{(x.v / tot * 100).toFixed(1)}%</span></li>)}</ul>
  </div>;
}

function Meter({ label, v, of = 1, color = "#3fb68b", right }) {
  return <div className="grid grid-cols-[minmax(0,150px)_1fr_auto] items-center gap-3 text-[13px]"><span className="truncate text-ink2">{label}</span>
    <div className="h-3 overflow-hidden rounded-[3px] bg-white/[.06]"><motion.div className="h-full rounded-[3px]" style={{ background: color }} initial={{ width: 0 }} animate={{ width: `${Math.min(100, Math.abs(v) / of * 100)}%` }} transition={{ duration: .6 }} /></div>
    <span className="min-w-[44px] text-right font-mono text-[12.5px] whitespace-nowrap tabular-nums">{right}</span></div>;
}

function Spark({ line, w = 110, h = 26 }) {
  if (!line || line.length < 2) return <span className="text-ink3">–</span>;
  const lo = Math.min(...line), hi = Math.max(...line), c = line.at(-1) >= line[0] ? "#5be3a0" : "#ff7a86";
  const d = line.map((v, i) => `${i ? "L" : "M"}${(i / (line.length - 1) * w).toFixed(1)},${(h - 2 - (v - lo) / (hi - lo || 1) * (h - 4)).toFixed(1)}`).join("");
  return <svg width={w} height={h}><path d={d} fill="none" stroke={c} strokeWidth="1.4" /></svg>;
}

function Overview({ o }) {
  const t = o.total, ports = o.portfolios;
  const rows = [{ name: o.only || "All your portfolios", spans: Object.fromEntries(Object.entries(o.spans || {}).map(([k, v]) => [k, v?.mine])), color: BLUE },
    { name: "Sensex", spans: Object.fromEntries(Object.entries(o.spans || {}).map(([k, v]) => [k, v?.sensex])), color: GREY }];
  const table = [...rows.slice(0, 1), ...(o.only ? [] : ports).map(p => ({ name: p.name, spans: Object.fromEntries(Object.entries(p.spans || {}).map(([k, v]) => [k, v?.mine])) })), rows[1]];
  const mix = useMemo(() => { const top = o.holdings.slice(0, 11).map(h => [h.ticker, h.worth]), rest = o.holdings.slice(11).reduce((a, h) => a + h.worth, 0); return rest > 0 ? [...top, ["Others", rest]] : top; }, [o]);
  const most = Math.max(...o.sectors.map(s => s[1]), .01), movers = [...o.holdings].filter(h => h.today != null).sort((a, b) => b.today - a.today);
  return <div className="space-y-10">
    <section><div className="flex flex-wrap items-baseline gap-4"><h3 className="text-[22px] font-semibold tracking-tight">Performance against the Sensex</h3>
      <div className="ml-auto flex gap-4 text-[12.5px]">{rows.map(r => <span key={r.name} className="flex items-center gap-1.5"><span className="size-2.5 rounded-[3px]" style={{ background: r.color }} />{r.name}</span>)}</div></div>
      <div className="mt-3"><Bars rows={rows} ytd={o.ytd_label} /></div>
      <div className="mt-3 overflow-x-auto border-t border-white/10 pt-3"><table className="w-full min-w-[640px] text-[13px]"><thead><tr className="font-mono text-[10.5px] tracking-[.15em] text-ink3"><th className="py-1.5 text-left font-normal">TOTAL RETURN</th>{Object.keys(SPAN).map(s => <th key={s} className="text-right font-normal">{s === "YTD" ? o.ytd_label || s : s}</th>)}<th className="text-right font-normal">WORST FALL</th></tr></thead>
        <tbody>{table.map((r, i) => { const p = ports.find(x => x.name === r.name), fall = i === 0 ? o.fall : r.name === "Sensex" ? o.fall_sensex : p?.fall;
          return <tr key={r.name} className={i === 0 ? "font-semibold" : r.name === "Sensex" ? "text-ink3" : ""}><td className="py-1.5 pr-3">{r.name}{p?.back && <span className="ml-1.5 text-[11px] font-normal text-ink3" title="Bought lately: the same holdings over the past year">held lately</span>}</td>
            {Object.keys(SPAN).map(s => <td key={s} className={"text-right font-mono tabular-nums " + (r.name === "Sensex" ? "" : tone(r.spans[s]))}>{pct(r.spans[s])}</td>)}<td className="text-right font-mono text-down tabular-nums">{pct(fall)}</td></tr>; })}</tbody></table></div>
    </section>
    {o.line?.length > 1 && <section><h3 className="mb-3 text-[22px] font-semibold tracking-tight">A year of all of them, against the Sensex</h3><div className="h-[300px] rounded-2xl bg-white/[.03] p-3 ring-1 ring-white/[.08]"><Curve x={{ line: o.line.map(r => [r[0], r[1], r[2], null]) }} color={BLUE} /></div>
      <p className="mt-1.5 text-[11.5px] text-ink3">Each portfolio weighted by what it is worth now; a portfolio bought lately counts its holdings over the past year. Dashed: the Sensex.</p></section>}
    <section className="grid gap-10 border-t border-white/10 pt-8 xl:grid-cols-3">
      <div><h3 className="mb-4 text-[19px] font-semibold tracking-tight">Holdings mix</h3><Donut parts={mix} label={[String(t.holdings), "HOLDINGS"]} /></div>
      <div><h3 className="mb-4 text-[19px] font-semibold tracking-tight">Portfolios</h3><div className="space-y-2.5">{ports.map((p, i) => <Meter key={p.name} label={p.name} v={p.worth} of={Math.max(...ports.map(x => x.worth))} color={MIX[i % MIX.length]} right={big(p.worth)} />)}
        {t.cash > 1 && <Meter label="Cash in them" v={t.cash} of={Math.max(...ports.map(x => x.worth))} color="#4a5178" right={big(t.cash)} />}</div><p className="mt-3 text-[11.5px] text-ink3">What each is worth today, cash included.</p></div>
      <div><h3 className="mb-4 text-[19px] font-semibold tracking-tight">Sector exposure</h3><div className="space-y-2.5">{o.sectors.slice(0, 9).map(([k, v]) => <Meter key={k} label={k} v={v} of={most} right={(v * 100).toFixed(1)} />)}
        {o.sectors.length > 9 && <Meter label="Other sectors" v={o.sectors.slice(9).reduce((a, s) => a + s[1], 0)} of={most} color="#7d8aa8" right={(o.sectors.slice(9).reduce((a, s) => a + s[1], 0) * 100).toFixed(1)} />}</div><p className="mt-3 text-[11.5px] text-ink3">Weights in percent of the shares held.</p></div>
    </section>
    <section className="grid gap-10 border-t border-white/10 pt-8 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)]">
      <div><h3 className="text-[22px] font-semibold tracking-tight">The downside, one year</h3><p className="mt-2 max-w-md text-[14px] text-ink2">{o.fall != null && o.fall_sensex != null ? (Math.abs(o.fall) < Math.abs(o.fall_sensex) ? `Your portfolios fell at most ${pct(o.fall, 1).replace("−", "")} from a high; the Sensex fell ${pct(o.fall_sensex, 1).replace("−", "")}. You gave up ${Math.round((1 - o.fall / o.fall_sensex) * 100)}% less at the worst.` : `Your portfolios fell further than the Sensex at the worst: ${pct(o.fall, 1)} against ${pct(o.fall_sensex, 1)}.`) : "Not enough days yet to judge."}</p></div>
      <div className="space-y-5">
        {[[o.only || "All your portfolios", o.fall, BLUE], ["Sensex", o.fall_sensex, GREY]].map(([k, v, c]) => <div key={k}><div className="mb-1.5 flex justify-between text-[13.5px]"><span className={k === "Sensex" ? "text-ink2" : "font-semibold"}>{k}</span><span className="font-mono tabular-nums">{pct(v)}</span></div>
          <div className="h-5 overflow-hidden rounded-[3px] bg-white/[.06]"><motion.div className="h-full" style={{ background: c }} initial={{ width: 0 }} animate={{ width: `${Math.abs(v || 0) / Math.max(Math.abs(o.fall || 0), Math.abs(o.fall_sensex || 0), .01) * 100}%` }} transition={{ duration: .7 }} /></div></div>)}
        <div className="grid grid-cols-3 gap-4 border-t border-white/10 pt-4">
          <div><div className="font-mono text-[10.5px] tracking-[.15em] text-ink3">TODAY</div><div className={"mt-1 text-[20px] font-semibold tabular-nums " + tone(t.today)}>{rupees(t.today)}</div><div className="text-[12px] text-ink3">on prices of {day(o.on)}</div></div>
          <div><div className="font-mono text-[10.5px] tracking-[.15em] text-ink3">BEST TODAY</div><div className="mt-1 text-[20px] font-semibold">{movers[0]?.ticker || "–"}</div><div className={"text-[12px] " + tone(movers[0]?.day)}>{pct(movers[0]?.day)} · {rupees(movers[0]?.today)}</div></div>
          <div><div className="font-mono text-[10.5px] tracking-[.15em] text-ink3">WORST TODAY</div><div className="mt-1 text-[20px] font-semibold">{movers.at(-1)?.ticker || "–"}</div><div className={"text-[12px] " + tone(movers.at(-1)?.day)}>{pct(movers.at(-1)?.day)} · {rupees(movers.at(-1)?.today)}</div></div>
        </div></div>
    </section>
  </div>;
}

const COLS = [["ticker", "Stock", "l"], ["sector", "Sector", "l"], ["shares", "Units", "r"], ["close", "Price", "r"], ["worth", "Market value", "r"], ["today", "Today", "r"], ["gain", "Gain or loss", "r"], ["weight", "Weight", "r"], ["model", "Pick score", "r"], ["year", "Last 12 months", "r"]];
function Holdings({ o }) {
  const [by, setBy] = useState(["worth", -1]), [q, setQ] = useState(""), most = Math.max(...o.holdings.map(h => h.worth), 1);
  const list = useMemo(() => { const f = q.trim().toLowerCase(), l = o.holdings.filter(h => !f || (h.ticker + " " + h.name + " " + h.sector + " " + h.in.join(" ")).toLowerCase().includes(f));
    return [...l].sort((a, b) => { const x = a[by[0]], y = b[by[0]]; return (typeof x === "string" ? String(x).localeCompare(y) : (x ?? -1e18) - (y ?? -1e18)) * by[1]; }); }, [o, by, q]);
  const sum = k => list.reduce((a, h) => a + (h[k] || 0), 0);
  return <div>
    <div className="mb-3 flex flex-wrap items-center gap-3"><h3 className="text-[22px] font-semibold tracking-tight">Every holding, all portfolios together</h3>
      <div className="relative ml-auto"><Search size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink3" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Find a share, sector or portfolio" className="w-72 rounded-full bg-white/[.05] py-1.5 pr-3 pl-9 text-[13px] outline-none ring-1 ring-white/10 focus:ring-white/30" /></div></div>
    <div className="overflow-x-auto rounded-[14px] ring-1 ring-white/10"><table className="w-full min-w-[1100px] text-[13px]">
      <thead className="sticky top-0 bg-[#1a2250] text-[11px] text-ink3"><tr>{COLS.map(([k, t, al]) => <th key={k} onClick={() => k !== "year" && setBy(b => [k, b[0] === k ? -b[1] : -1])} className={"cursor-pointer px-3 py-2 font-medium select-none hover:text-ink " + (al === "r" ? "text-right" : "text-left")}>{t}{by[0] === k ? (by[1] < 0 ? " ↓" : " ↑") : ""}</th>)}</tr></thead>
      <tbody>{list.map((h, i) => <tr key={h.ticker} className={"border-t border-white/[.05] " + (i % 2 ? "bg-white/[.015]" : "")}>
        <td className="px-3 py-1.5"><button onDoubleClick={() => { location.hash = "q=" + encodeURIComponent(h.name); }} title="Double-click to open the company" className="text-left"><b>{h.ticker}</b> <span className="text-[11.5px] text-ink3">{h.name}</span></button>{h.in.length > 1 && <div className="text-[10.5px] text-ink3">in {h.in.join(", ")}</div>}</td>
        <td className="max-w-[170px] truncate px-3 text-ink2">{h.sector}</td>
        <td className="px-3 text-right font-mono tabular-nums">{h.shares.toLocaleString("en-IN")}</td>
        <td className="px-3 text-right font-mono tabular-nums">₹{h.close?.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>
        <td className="px-3"><div className="flex items-center justify-end gap-2"><div className="h-2.5 w-24 overflow-hidden rounded-[2px] bg-white/[.05]"><div className="h-full bg-[#6f8cff]" style={{ width: `${h.worth / most * 100}%` }} /></div><span className="w-24 text-right font-mono tabular-nums">{rupees(h.worth)}</span></div></td>
        <td className={"px-3 text-right font-mono tabular-nums " + (h.day == null ? "" : h.day > 0 ? "bg-up/15 text-up" : h.day < 0 ? "bg-down/15 text-down" : "")}>{h.day == null ? "–" : <>{h.day > 0 ? "▲" : h.day < 0 ? "▼" : ""} {rupees(h.today)} <span className="text-[11px]">{pct(h.day)}</span></>}</td>
        <td className={"px-3 text-right font-mono tabular-nums " + tone(h.gain)}>{rupees(h.gain)} <span className="text-[11px]">{pct(h.gain_pct, 1)}</span></td>
        <td className="px-3 text-right font-mono tabular-nums text-ink2">{(h.weight * 100).toFixed(1)}%</td>
        <td className="px-3 text-right">{h.model == null ? <span className="text-ink3">–</span> : <span className={"inline-grid size-7 place-items-center rounded-full text-[11px] font-semibold " + (h.model >= 67 ? "bg-up/20 text-up" : h.model <= 33 ? "bg-down/20 text-down" : "bg-white/10")} title={`Pick score ${h.model} of 100: its place among the most traded shares`}>{h.model}</span>}</td>
        <td className="px-3 py-1"><div className="flex justify-end"><Spark line={h.year} /></div></td></tr>)}
        <tr className="border-t border-white/20 font-semibold"><td className="px-3 py-2" colSpan={4}>{list.length} holdings</td><td className="px-3 text-right font-mono tabular-nums">{rupees(sum("worth"))}</td><td className={"px-3 text-right font-mono tabular-nums " + tone(sum("today"))}>{rupees(sum("today"))}</td><td className={"px-3 text-right font-mono tabular-nums " + tone(sum("gain"))}>{rupees(sum("gain"))}</td><td colSpan={3} /></tr></tbody></table></div>
    <p className="mt-2 text-[11.5px] text-ink3">The same share in more than one portfolio is added up. Today: the last trading day's move on what you hold. Pick score: its place for the share among the most traded, 0 to 100. Click a column to sort it.</p>
  </div>;
}

const TABS = [["overview", "Overview"], ["holdings", "Holdings"], ["pnl", "Profit and loss"], ["mine", "Your portfolios"], ["research", "Personal research"]];
export function Personal({ s }) {
  const [o, setO] = useState(null), [tab, setTab] = useState(() => (k => TABS.some(x => x[0] === k) ? k : "overview")(localStorage.getItem("personalTab"))), [seen, setSeen] = useState(() => new Set([(k => TABS.some(x => x[0] === k) ? k : "overview")(localStorage.getItem("personalTab"))]));
  useEffect(() => { let on = true; first.then(r => on && setO(r));
    const again = () => { load().then(r => on && setO(r)); };
    addEventListener("personal-pick", again);
    const t = setInterval(again, 60000); addEventListener("folio-saved", again); addEventListener("folio-changed", again);
    return () => { on = false; clearInterval(t); removeEventListener("folio-saved", again); removeEventListener("folio-changed", again); removeEventListener("personal-pick", again); }; }, []);
  const pick = name => { localStorage.setItem("personalPick", name); setO(x => x && { ...x, loading: true }); dispatchEvent(new Event("personal-pick")); };
  const go = k => { setTab(k); setSeen(x => new Set(x).add(k)); localStorage.setItem("personalTab", k); };
  const t = o?.total, n = o?.portfolios?.length || 0;
  const part = (k, el) => seen.has(k) && <div key={k} hidden={tab !== k}>{el}</div>;
  return <div className="h-full overflow-auto">
    <div className="mx-auto max-w-[1500px] p-5 lg:p-8">
      <header className="flex flex-wrap items-start gap-6">
        <div className="min-w-0 flex-1"><div className="flex items-center gap-3"><label className="relative inline-flex items-center rounded-md bg-[#6f8cff]/15 font-mono text-[12px] tracking-[.15em] text-[#a9b8ff] ring-1 ring-[#6f8cff]/30 hover:bg-[#6f8cff]/25" title="Choose a portfolio, or all of them">
            <select aria-label="Portfolio" value={o?.only || ""} onChange={e => pick(e.target.value)} className="cursor-pointer appearance-none bg-transparent py-1 pr-7 pl-2.5 uppercase outline-none">
              <option value="" className="bg-[#1a2250]">P:ALL</option>
              {(o?.every || []).map(n => <option key={n} value={n} className="bg-[#1a2250]">P:{n}</option>)}
            </select><ChevronDown size={13} className="pointer-events-none absolute right-2" /></label>
          {o?.loading && <span className="text-[12px] text-ink3">loading…</span>}<span className="font-mono text-[12px] tracking-[.25em] text-ink3">PERSONAL PORTFOLIO</span></div>
          <h2 className="mt-3 text-[40px] leading-tight font-semibold tracking-tight lg:text-[48px]">{o?.only || "Everything you hold"}</h2>
          <p className="mt-1 text-[15px] text-ink3">{o?.user ? `${n} portfolio${n === 1 ? "" : "s"} · ${t?.holdings ?? 0} holdings across ${t?.sectors ?? 0} sectors · prices of ${day(o.on)}` : "Your portfolios and your research, in one place"}</p></div>
        {t && <div className="text-right"><div className="font-mono text-[12px] tracking-[.25em] text-ink3">TOTAL VALUE</div><div className="mt-1 text-[40px] leading-none font-bold tracking-tight tabular-nums">{rupees(t.worth)}</div>
          <div className={"mt-2 inline-flex items-center gap-1 text-[15px] font-semibold tabular-nums " + tone(t.today)}>{t.today >= 0 ? <ArrowUpRight size={16} /> : <ArrowDownRight size={16} />}{rupees(t.today)} ({pct(t.today / (t.worth - t.today))}) <span className="font-normal text-ink3">today</span></div></div>}
      </header>
      {o?.wrong && <p className="mt-4 text-down">{o.wrong}</p>}
      {o && o.user === null && <p className="mt-4 text-ink3">Open this page from delta (number 31) while you are logged in, and your portfolios show here.</p>}
      {!o ? <div className="mt-8"><Wait /></div> : t && <div className="mt-8 flex flex-wrap gap-y-6 border-y border-white/10 py-6">
        <Kpi k="Return 1Y" v={pct(o.spans?.["1Y"]?.mine)} cls={tone(o.spans?.["1Y"]?.mine)} sub={`Sensex: ${pct(o.spans?.["1Y"]?.sensex)}`} />
        <Kpi k="Worst fall 1Y" v={pct(o.fall)} cls="text-down" sub={`Sensex: ${pct(o.fall_sensex)}`} />
        <Kpi k="Unrealised gain" v={rupees(t.unrealised)} cls={tone(t.unrealised)} sub={`on ${big(t.cost)} paid for the shares`} />
        <Kpi k="Dividends" v={rupees(t.dividends)} sub="received since bought" />
        <Kpi k="Holdings" v={t.holdings} sub={`across ${t.sectors} sectors`} />
        <Kpi k="Shares / cash" v={`${Math.round((1 - t.cash / (t.worth || 1)) * 100)} / ${Math.round(t.cash / (t.worth || 1) * 100)}`} sub="percent of the total" />
      </div>}
      <nav className="sticky top-0 z-20 -mx-2 mt-6 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-white/10 bg-[#0c1230]/90 px-2 backdrop-blur" aria-label="Parts of Personal portfolio">
        {TABS.map(([k, l]) => <button key={k} onClick={() => go(k)} onMouseEnter={() => setSeen(x => x.has(k) ? x : new Set(x).add(k))} className={"relative px-3.5 py-3 text-[15px] whitespace-nowrap transition " + (tab === k ? "font-semibold text-ink" : "text-ink3 hover:text-ink2")}>{l}
          {tab === k && <motion.span layoutId="ptab" className="absolute inset-x-2 -bottom-px h-[3px] rounded-full bg-[#6f8cff]" />}</button>)}</nav>
      <div className="mt-7">
          {part("overview", !o ? <Wait /> : o.portfolios?.length ? <Overview o={o} /> : o.user ? <p className="text-ink3">No portfolio yet: make one under Your portfolios.</p> : null)}
          {part("holdings", !o ? <Wait /> : o.holdings?.length ? <Holdings o={o} /> : <p className="text-ink3">No holdings yet.</p>)}
          {part("pnl", <section className="card px-5 pb-5 lg:px-7 lg:pb-6"><Pnl /></section>)}
          {part("mine", <Folio s={s} />)}
          {part("research", <div className="space-y-6"><Machine s={s} /><Ideas s={s} /></div>)}
      </div>
      <p className="mt-10 border-t border-white/10 pt-4 font-mono text-[11px] text-ink3">Your own portfolios, on the prices in your database. Past results do not say what comes next; for research, not investment advice.</p>
    </div>
  </div>;
}
