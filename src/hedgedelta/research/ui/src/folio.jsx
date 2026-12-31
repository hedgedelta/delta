// Your portfolios: the same ones as `portfolio` in the terminal. Make, change or delete one; see it as a ring; see what the ideas and the predictor say of each holding.
// The look Nik asked for (30 Dec 2026): minimal, like Apple's own apps: quiet type, one accent, plenty of room, round controls.
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "motion/react";
import { LoaderCircle, Pencil, Plus, Search, Sparkles, Trash2, X } from "lucide-react";
import { day, get, post } from "./bits.jsx";
import { Curve } from "./desk.jsx";

const PIE = ["#ffb38a", "#8ccaff", "#8fe8b8", "#c6a8ff", "#ffe08a", "#ff9fbd", "#9be7e3", "#d8f08a", "#f5c2a0", "#a9b8ff", "#ffd1e3", "#b5e8ff"];
const rupees = v => v == null ? "–" : "₹" + Math.round(v).toLocaleString("en-IN");
const pct = (v, n = 1) => v == null ? "–" : (v > 0 ? "+" : "") + (v * 100).toFixed(n) + "%";
const tone = v => v == null || Math.abs(v) < 1e-5 ? "" : v > 0 ? "text-up" : "text-down";
const today = () => new Date().toISOString().slice(0, 10);

// A ring of slices; the one under the pointer lifts and says what it is.
function Ring({ parts, size = 230 }) {
  const [on, setOn] = useState(null), R = size / 2, r0 = R * .62, tot = parts.reduce((a, p) => a + p[1], 0) || 1;
  let a = -Math.PI / 2;
  const arcs = parts.map(([label, v], i) => { const s = a, e = a + v / tot * 2 * Math.PI; a = e; return { label, v, s, e, c: label === "Cash" ? "#5b6488" : PIE[i % PIE.length] }; });
  const path = (s, e, lift) => { const m = (s + e) / 2, dx = Math.cos(m) * lift, dy = Math.sin(m) * lift, big = e - s > Math.PI ? 1 : 0, p = (r, t) => `${R + dx + r * Math.cos(t)},${R + dy + r * Math.sin(t)}`;
    return e - s >= 2 * Math.PI - 1e-6 ? `M${p(R - 4, 0)}A${R - 4},${R - 4} 0 1 1 ${p(R - 4, Math.PI)}A${R - 4},${R - 4} 0 1 1 ${p(R - 4, 0)}M${p(r0, 0)}A${r0},${r0} 0 1 0 ${p(r0, Math.PI)}A${r0},${r0} 0 1 0 ${p(r0, 0)}Z`
      : `M${p(R - 4, s)}A${R - 4},${R - 4} 0 ${big} 1 ${p(R - 4, e)}L${p(r0, e)}A${r0},${r0} 0 ${big} 0 ${p(r0, s)}Z`; };
  const hit = on == null ? null : arcs[on];
  return <div className="flex flex-wrap items-start gap-6">
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="How the portfolio is split" className="shrink-0 overflow-visible">
      {arcs.map((x, i) => <motion.path key={x.label} d={path(x.s, x.e, on === i ? 6 : 0)} fill={x.c} stroke="#0b1026" strokeWidth="2" initial={{ opacity: 0 }} animate={{ opacity: on == null || on === i ? 1 : .45 }} transition={{ duration: .25 }} onMouseEnter={() => setOn(i)} onMouseLeave={() => setOn(null)} />)}
      <text x={R} y={R - 6} textAnchor="middle" className="fill-ink" style={{ font: "600 22px var(--font-sans)" }}>{hit ? (hit.v / tot * 100).toFixed(1) + "%" : parts.length}</text>
      <text x={R} y={R + 16} textAnchor="middle" className="fill-ink3" style={{ font: "12px var(--font-sans)" }}>{hit ? (hit.label.length > 22 ? hit.label.slice(0, 21) + "…" : hit.label) : parts.length === 1 ? "slice" : "slices"}</text>
    </svg>
    <ul className="min-w-[180px] flex-1 space-y-1.5 overflow-auto pr-1 text-[13px]" style={{ maxHeight: size }}>{arcs.map((x, i) => <li key={x.label} onMouseEnter={() => setOn(i)} onMouseLeave={() => setOn(null)} className={"flex items-center gap-2.5 rounded-lg px-2 py-1 transition " + (on === i ? "bg-white/[.06]" : "")}><span className="size-2.5 shrink-0 rounded-full" style={{ background: x.c }} /><span className="truncate text-ink2">{x.label}</span><span className="ml-auto tabular-nums text-ink3">{(x.v / tot * 100).toFixed(1)}%</span></li>)}</ul>
  </div>;
}

// A place from 0 to 100 as a small mark: the idea likes it (top third), is neutral, or does not (bottom third).
const Mark = ({ v }) => v == null ? <span className="text-ink3">·</span> : <span title={`Place ${v} of 100 among the shares tested`} className={"inline-grid size-7 place-items-center rounded-full text-[11px] font-semibold tabular-nums " + (v >= 67 ? "bg-up/20 text-up" : v <= 33 ? "bg-down/20 text-down" : "bg-white/[.07] text-ink2")}>{v}</span>;

function Builder({ start, close, saved }) {
  const [f, setF] = useState(start || { name: "", amount: 1000000, risk: "medium", bought_on: today(), rows: [] }), [q, setQ] = useState(""), [hits, setHits] = useState([]), [wrong, setWrong] = useState(""), [busy, setBusy] = useState(false);
  const [follow, setFollow] = useState(true); // the amount is what the shares add up to, unless one is typed (the rest kept as cash)
  const put = f.rows.reduce((a, r) => a + r.shares * r.price, 0), amount = follow ? Math.round(put * 100) / 100 : f.amount, left = amount - put, over = left < -0.005;
  useEffect(() => { let on = true; const t = setTimeout(() => q.trim().length >= 2 ? get("folio/find", { q }).then(r => on && setHits(r)).catch(() => {}) : setHits([]), 180); return () => { on = false; clearTimeout(t); }; }, [q]);
  // a new day bought: the prices of that day
  // the portfolio's day moves the rows that follow it; a row given its own day keeps it
  const opened = useRef(true); // opening an edit is not a change of day: the saved prices stay
  useEffect(() => { if (opened.current) { opened.current = false; return; } let on = true; const follow = f.rows.map(r => !r.own); Promise.all(f.rows.map((r, i) => follow[i] ? get("folio/price", { ticker: r.ticker, on: f.bought_on }).catch(() => null) : null)).then(ps => on && setF(x => ({ ...x, rows: x.rows.map((r, i) => ps[i] ? { ...r, day: x.bought_on, price: ps[i].price, on: ps[i].on, avg: ps[i].price, low: ps[i].low, high: ps[i].high, close: ps[i].close, note: ps[i].note, mine: false } : r) }))); return () => { on = false; }; }, [f.bought_on]); // eslint-disable-line react-hooks/exhaustive-deps
  const setDay = async (i, d) => { d = d || f.bought_on; const r0 = f.rows[i]; setF(x => ({ ...x, rows: x.rows.map((r, j) => j === i ? { ...r, day: d, own: d !== x.bought_on } : r) }));
    const p = await get("folio/price", { ticker: r0.ticker, on: d }).catch(e => { setWrong(`${r0.ticker}: ${e.message}`); return null; });
    if (p) setF(x => ({ ...x, rows: x.rows.map(r => r.ticker === r0.ticker ? { ...r, price: p.price, on: p.on, avg: p.price, low: p.low, high: p.high, close: p.close, note: p.note, mine: false } : r) })); };
  const setPrice = (i, v) => setF(x => ({ ...x, rows: x.rows.map((r, j) => j === i ? { ...r, price: v === "" ? 0 : +v, typed: v, mine: true } : r) }));
  const add = async h => { setQ(""); setHits([]); if (f.rows.some(r => r.ticker === h.ticker)) return; const p = f.bought_on === today() ? h : await get("folio/price", { ticker: h.ticker, on: f.bought_on }).catch(() => h);
    const can = Math.max(1, Math.floor((follow ? 10000 : Math.max(0, left) * .1) / p.price)); setF(x => ({ ...x, rows: [...x.rows, { ticker: h.ticker, name: h.name, sector: h.sector, price: p.price, on: p.on, shares: can, day: f.bought_on, own: false, avg: p.price, low: p.low, high: p.high, close: p.close, note: p.note, mine: false }] })); };
  const set = (i, v) => setF(x => ({ ...x, rows: x.rows.map((r, j) => j === i ? { ...r, shares: Math.max(0, Math.floor(+v || 0)) } : r) }));
  const save = async () => { setBusy(true); setWrong(""); const r = await post("folio/save", { was: start?.name, name: f.name.trim(), amount: +amount, risk: f.risk, bought_on: f.bought_on, holdings: f.rows.filter(r => r.shares > 0).map(r => ({ ticker: r.ticker, shares: r.shares, bought_on: r.day || f.bought_on, ...(r.mine ? { price: r.price } : {}) })) }); const x = await r.json(); setBusy(false); if (!r.ok) return setWrong(x.error || "It was not saved"); saved(x.name); };
  // on the page itself, not inside the scrolling view: there a moving parent would clip it and the idea cards would cover it
  useEffect(() => { const k = e => e.key === "Escape" && close(); addEventListener("keydown", k); const was = document.body.style.overflow; document.body.style.overflow = "hidden"; return () => { removeEventListener("keydown", k); document.body.style.overflow = was; }; }, [close]);
  return createPortal(<motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-[1000] grid place-items-center bg-[#05081add] p-4 backdrop-blur-md" onClick={close}>
    <motion.div initial={{ y: 20, scale: .98 }} animate={{ y: 0, scale: 1 }} transition={{ type: "spring", stiffness: 300, damping: 28 }} onClick={e => e.stopPropagation()} className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-[28px] bg-[#141a36f2] shadow-[0_40px_80px_-30px_#000] ring-1 ring-white/10">
      <div className="flex items-center px-7 pt-6"><h3 className="text-[22px] font-semibold tracking-tight">{start ? "Edit portfolio" : "New portfolio"}</h3><button onClick={close} aria-label="Close" className="ml-auto grid size-8 place-items-center rounded-full bg-white/[.07] text-ink2 hover:bg-white/[.12]"><X size={15} /></button></div>
      <div className="min-h-0 flex-1 space-y-5 overflow-auto px-7 py-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block"><span className="text-[12px] text-ink3">Name</span><input value={f.name} maxLength={40} onChange={e => setF({ ...f, name: e.target.value })} placeholder="Long term" className="mt-1 w-full rounded-xl bg-white/[.06] px-3.5 py-2.5 text-[15px] ring-1 ring-white/10 outline-none focus:ring-copper" /></label>
          <label className="block"><span className="flex text-[12px] text-ink3">Amount invested, ₹{follow ? <span className="ml-auto text-ink3">the total of the shares</span> : <button onClick={() => setFollow(true)} className="ml-auto text-copper hover:underline">match the shares</button>}</span><input inputMode="numeric" value={amount ? Math.round(amount).toLocaleString("en-IN") : ""} placeholder="The total of the shares" title="Follows the shares you add. Type a larger amount to keep the rest as cash." onChange={e => { setFollow(false); setF({ ...f, amount: +e.target.value.replace(/[^\d]/g, "") || 0 }); }} className="mt-1 w-full rounded-xl bg-white/[.06] px-3.5 py-2.5 text-[15px] tabular-nums ring-1 ring-white/10 outline-none focus:ring-copper" /></label>
          <div><span className="text-[12px] text-ink3">Risk appetite</span><div className="mt-1 flex rounded-xl bg-white/[.06] p-1 ring-1 ring-white/10">{["low", "medium", "high"].map(k => <button key={k} onClick={() => setF({ ...f, risk: k })} className={"relative flex-1 rounded-lg py-1.5 text-[13.5px] capitalize transition " + (f.risk === k ? "text-ink" : "text-ink3 hover:text-ink2")}>{f.risk === k && <motion.span layoutId="risk" className="absolute inset-0 rounded-lg bg-white/[.14] shadow" />}<span className="relative">{k}</span></button>)}</div></div>
          <label className="block"><span className="text-[12px] text-ink3">Bought on</span><input type="date" value={f.bought_on} max={today()} min="2000-01-01" onChange={e => setF({ ...f, bought_on: e.target.value || today() })} className="mt-1 w-full rounded-xl bg-white/[.06] px-3.5 py-2 text-[15px] ring-1 ring-white/10 outline-none [color-scheme:dark] focus:ring-copper" /></label>
        </div>
        <div className="relative"><Search size={15} className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-ink3" /><input value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && hits[0]) add(hits[0]); }} placeholder="Add a company or ETF" className="w-full rounded-xl bg-white/[.06] py-2.5 pr-24 pl-10 text-[15px] ring-1 ring-white/10 outline-none focus:ring-copper" />
          <button disabled={!hits.length} onClick={() => add(hits[0])} title={hits[0] ? `Add ${hits[0].ticker}` : "Type a name, then add it"} className="absolute top-1.5 right-1.5 inline-flex h-[34px] items-center gap-1 rounded-lg bg-copper px-3.5 text-[13.5px] font-semibold text-[#0b1026] transition hover:brightness-110 disabled:opacity-35"><Plus size={15} /> Add</button>
          <AnimatePresence>{hits.length > 0 && <motion.ul initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="mt-1.5 max-h-72 overflow-auto rounded-xl bg-[#1d2446] shadow-2xl ring-1 ring-white/10">{hits.map(h => <li key={h.ticker}><button onClick={() => add(h)} className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left hover:bg-white/[.06]"><span className="w-32 shrink-0 truncate font-semibold">{h.ticker}</span><span className="min-w-0 flex-1 truncate text-ink2">{h.name}</span><span className="tabular-nums text-ink3">{rupees(h.price)}</span></button></li>)}</motion.ul>}</AnimatePresence></div>
        <div className="divide-y divide-white/[.06] rounded-2xl bg-white/[.03] ring-1 ring-white/[.08]">
          {!f.rows.length && <p className="px-4 py-6 text-center text-[13.5px] text-ink3">Add companies above. You choose how many shares; the price starts at that day's average (what the day's trades paid on the whole), and you can type what you paid instead.</p>}
          {f.rows.map((r, i) => <div key={r.ticker} className="flex items-center gap-3 px-4 py-2.5"><div className="min-w-0 flex-1"><div className="truncate font-semibold">{r.ticker}</div><div className="truncate text-[12px] text-ink3">{r.name}</div>{r.note && <div className="text-[11.5px] leading-snug text-amber-300/90">⚠ Did not trade that day: see below</div>}</div>
            <input type="date" aria-label={`Day ${r.ticker} was bought`} title="The day this one was bought: its price is that day's close" value={r.day || f.bought_on} max={today()} min="2000-01-01" onChange={e => setDay(i, e.target.value)} className={"w-[138px] rounded-lg bg-white/[.06] px-2 py-1.5 text-[13px] ring-1 outline-none [color-scheme:dark] focus:ring-copper " + (r.own ? "text-ink ring-copper/50" : "text-ink3 ring-white/10")} />
            <label className="relative" title={r.avg ? `That day: average ₹${r.avg} (turnover ÷ shares traded), low ₹${r.low}, high ₹${r.high}, close ₹${r.close}. Type what you paid to change it.` : "Type what you paid"}>
              <span className="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 text-[12px] text-ink3">₹</span>
              <input inputMode="decimal" aria-label={`Price paid for each ${r.ticker} share`} value={r.mine ? (r.typed ?? r.price) : r.price} onChange={e => setPrice(i, e.target.value.replace(/[^\d.]/g, ""))} className={"w-[92px] rounded-lg bg-white/[.06] py-1.5 pr-2 pl-5 text-right text-[13px] tabular-nums ring-1 outline-none focus:ring-copper " + (r.mine ? "text-ink ring-copper/50" : "text-ink2 ring-white/10")} />
              {r.mine && r.avg && <button onClick={() => setF(x => ({ ...x, rows: x.rows.map((y, j) => j === i ? { ...y, price: y.avg, mine: false, typed: undefined } : y) }))} className="absolute -bottom-3.5 right-0 text-[10.5px] text-ink3 hover:text-ink">day's avg ₹{r.avg}</button>}
            </label>
            <input inputMode="numeric" aria-label={`Shares of ${r.ticker}`} value={r.shares} onChange={e => set(i, e.target.value.replace(/[^\d]/g, ""))} className="w-24 rounded-lg bg-white/[.06] px-2.5 py-1.5 text-right tabular-nums ring-1 ring-white/10 outline-none focus:ring-copper" />
            <span className="w-28 text-right tabular-nums">{rupees(r.shares * r.price)}</span>
            <button onClick={() => setF(x => ({ ...x, rows: x.rows.filter((_, j) => j !== i) }))} aria-label={`Remove ${r.ticker}`} className="grid size-7 place-items-center rounded-full text-ink3 hover:bg-white/[.08] hover:text-down"><X size={14} /></button></div>)}
        </div>
        {f.rows.some(r => r.shares > 0) && <div className="rounded-2xl bg-white/[.03] px-4 py-3 ring-1 ring-white/[.08]"><div className="mb-1.5 text-[12px] text-ink3">What you have added</div>
          <ul className="list-disc space-y-1 pl-5 text-[13.5px] marker:text-copper">{f.rows.filter(r => r.shares > 0).map(r => <li key={r.ticker}><b>{r.name && r.name !== r.ticker ? `${r.name} (${r.ticker})` : r.ticker}</b>: {r.shares.toLocaleString("en-IN")} shares bought on {new Date((r.day || f.bought_on) + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} at {"₹" + r.price.toLocaleString("en-IN", { maximumFractionDigits: 2 })}{r.mine ? " (your price)" : r.avg ? " (that day's average)" : ""} = <span className="tabular-nums">{rupees(r.shares * r.price)}</span>{r.sector ? <span className="text-ink3"> · {r.sector}</span> : null}{r.note && <div className="text-[12px] text-amber-300/90">⚠ {r.note}</div>}</li>)}
            {left > 0.5 && <li className="text-ink3">Cash kept aside: {rupees(left)} of {rupees(amount)}</li>}
            <li className="text-ink3">Total invested: <b className="text-ink">{rupees(put)}</b></li></ul></div>}
      </div>
      <div className="border-t border-white/[.08] px-7 py-4">
        <div className="h-1.5 overflow-hidden rounded-full bg-white/[.07]"><motion.div animate={{ width: Math.min(100, put / (amount || 1) * 100) + "%" }} className={"h-full rounded-full " + (over ? "bg-down" : "bg-copper")} /></div>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[13.5px]"><span className="text-ink3">Invested <span className="text-ink tabular-nums">{rupees(put)}</span></span><span className="text-ink3">Cash left <span className={"tabular-nums " + (over ? "text-down" : "text-ink")}>{rupees(left)}</span></span>
          {wrong && <span className="text-down">{wrong}</span>}
          <button disabled={busy || over || !f.name.trim() || !f.rows.some(r => r.shares > 0)} onClick={save} className="ml-auto rounded-full bg-copper px-5 py-2 text-[14px] font-semibold text-[#0b1026] transition hover:brightness-110 disabled:opacity-40">{busy ? "Saving…" : "Save"}</button></div>
      </div>
    </motion.div>
  </motion.div>, document.body);
}

// The efficient frontier: expected return against swing, the part the risk appetite allows, and the point picked.
function Frontier({ x }) {
  const W = 900, H = 300, P = { l: 44, r: 14, t: 14, b: 32 }, pts = x.frontier, all = [...pts, { vol: x.vol, ret: x.expected }];
  const v0 = 0, v1 = Math.max(...all.map(p => p.vol), x.allowed_vol) * 1.08, r0 = Math.min(...all.map(p => p.ret)) * .9, r1 = Math.max(...all.map(p => p.ret)) * 1.06;
  const X = v => P.l + (v - v0) / (v1 - v0) * (W - P.l - P.r), Y = r => H - P.b - (r - r0) / (r1 - r0) * (H - P.t - P.b);
  const tick = (a, b, n) => Array.from({ length: n + 1 }, (_, i) => a + (b - a) * i / n);
  return <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Efficient frontier">
    <rect x={X(0)} y={P.t} width={X(x.allowed_vol) - X(0)} height={H - P.t - P.b} fill="#a9b8ff" opacity=".06" rx="6" />
    <line x1={X(x.allowed_vol)} x2={X(x.allowed_vol)} y1={P.t} y2={H - P.b} stroke="#a9b8ff" strokeDasharray="3 4" opacity=".5" />
    <text x={X(x.allowed_vol) - 4} y={P.t + 12} textAnchor="end" className="fill-ink3" style={{ font: "11px var(--font-sans)" }}>most swing for {x.risk} risk</text>
    {tick(r0, r1, 4).map(r => <g key={r}><line x1={P.l} x2={W - P.r} y1={Y(r)} y2={Y(r)} stroke="#fff" opacity=".05" /><text x={P.l - 6} y={Y(r) + 4} textAnchor="end" className="fill-ink3" style={{ font: "10.5px var(--font-sans)" }}>{(r * 100).toFixed(0)}%</text></g>)}
    {tick(0, v1, 4).map(v => <text key={v} x={X(v)} y={H - P.b + 16} textAnchor="middle" className="fill-ink3" style={{ font: "10.5px var(--font-sans)" }}>{(v * 100).toFixed(0)}%</text>)}
    <text x={(W + P.l) / 2} y={H - 2} textAnchor="middle" className="fill-ink3" style={{ font: "11px var(--font-sans)" }}>swing a year</text>
    <motion.path d={pts.map((p, i) => (i ? "L" : "M") + X(p.vol) + "," + Y(p.ret)).join("")} fill="none" stroke="url(#fr)" strokeWidth="3" strokeLinecap="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: .9 }} />
    <defs><linearGradient id="fr" x1="0" x2="1"><stop offset="0" stopColor="#8fe8b8" /><stop offset="1" stopColor="#ffb38a" /></linearGradient></defs>
    {pts.map((p, i) => <circle key={i} cx={X(p.vol)} cy={Y(p.ret)} r="2.5" fill="#fff" opacity=".5" />)}
    <motion.circle cx={X(x.vol)} cy={Y(x.expected)} r="7" fill="#ffcf8a" initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ delay: .7, type: "spring" }} />
    <circle cx={X(x.vol)} cy={Y(x.expected)} r="13" fill="none" stroke="#ffcf8a" opacity=".35" />
    <text x={X(x.vol) + 14} y={Y(x.expected) + 18} className="fill-ink" style={{ font: "600 12px var(--font-sans)" }}>Suggested</text>
  </svg>;
}

function Suggest({ close, saved, sectors0 }) {
  const [f, setF] = useState({ amount: 1000000, risk: "medium", count: 15 }), [avoid, setAvoid] = useState([]), [x, setX] = useState(null), [busy, setBusy] = useState(false), [wrong, setWrong] = useState(""), [name, setName] = useState("");
  const run = async (av = avoid) => { setBusy(true); setWrong(""); try { setX(await get("folio/suggest", { amount: f.amount, risk: f.risk, count: f.count, avoid: av.join("|") })); } catch (e) { setWrong(e.message); } setBusy(false); };
  const keep = async () => { setWrong(""); const r = await post("folio/save", { name: name.trim(), amount: f.amount, risk: f.risk, bought_on: today(), holdings: x.picks.map(p => ({ ticker: p.ticker, shares: p.shares })) }); const j = await r.json(); if (!r.ok) return setWrong(j.error || "It was not saved"); saved(j.name); };
  useEffect(() => { const k = e => e.key === "Escape" && close(); addEventListener("keydown", k); const was = document.body.style.overflow; document.body.style.overflow = "hidden"; return () => { removeEventListener("keydown", k); document.body.style.overflow = was; }; }, [close]);
  const flip = s => { const a = avoid.includes(s) ? avoid.filter(y => y !== s) : [...avoid, s]; setAvoid(a); if (x) run(a); };
  const secs = [...new Set([...(x?.sectors || []).map(s => s[0]), ...avoid, ...(sectors0 || [])])].filter(s => !["Government bonds", "Gold", "Silver", "Index"].includes(s) || avoid.includes(s));
  return createPortal(<motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-[1000] grid place-items-center bg-[#05081add] p-4 backdrop-blur-md" onClick={close}>
    <motion.div initial={{ y: 20, scale: .98 }} animate={{ y: 0, scale: 1 }} transition={{ type: "spring", stiffness: 300, damping: 28 }} onClick={e => e.stopPropagation()} className="flex max-h-[94vh] w-full max-w-5xl flex-col overflow-hidden rounded-[28px] bg-[#141a36f2] shadow-[0_40px_80px_-30px_#000] ring-1 ring-white/10">
      <div className="flex items-center gap-3 px-7 pt-6"><span className="grid size-9 place-items-center rounded-full bg-gradient-to-br from-[#ffcf8a] to-[#c6a8ff] text-[#0b1026]"><Sparkles size={17} /></span><div><h3 className="text-[22px] font-semibold tracking-tight">Suggest a portfolio</h3><p className="text-[12.5px] text-ink3">On the efficient frontier for your risk, spread as widely as it can be</p></div><button onClick={close} aria-label="Close" className="ml-auto grid size-8 place-items-center rounded-full bg-white/[.07] text-ink2 hover:bg-white/[.12]"><X size={15} /></button></div>
      <div className="min-h-0 flex-1 space-y-6 overflow-auto px-7 py-5">
        <div className="grid items-end gap-4 md:grid-cols-[1fr_1.2fr_1.2fr_auto]">
          <label className="block"><span className="text-[12px] text-ink3">Amount to invest, ₹</span><input inputMode="numeric" value={f.amount ? Number(f.amount).toLocaleString("en-IN") : ""} onChange={e => setF({ ...f, amount: +e.target.value.replace(/[^\d]/g, "") || 0 })} className="mt-1 w-full rounded-xl bg-white/[.06] px-3.5 py-2.5 text-[15px] tabular-nums ring-1 ring-white/10 outline-none focus:ring-copper" /></label>
          <div><span className="text-[12px] text-ink3">Risk appetite</span><div className="mt-1 flex rounded-xl bg-white/[.06] p-1 ring-1 ring-white/10">{["low", "medium", "high"].map(k => <button key={k} onClick={() => setF({ ...f, risk: k, count: { low: 20, medium: 15, high: 12 }[k] })} className={"relative flex-1 rounded-lg py-1.5 text-[13.5px] capitalize transition " + (f.risk === k ? "text-ink" : "text-ink3 hover:text-ink2")}>{f.risk === k && <motion.span layoutId="srisk" className="absolute inset-0 rounded-lg bg-white/[.14] shadow" />}<span className="relative">{k}</span></button>)}</div></div>
          <label className="block"><span className="flex text-[12px] text-ink3">Holdings<span className="ml-auto tabular-nums text-ink2">{f.count}</span></span><input type="range" min="5" max="40" value={f.count} onChange={e => setF({ ...f, count: +e.target.value })} className="mt-3 w-full accent-[#a9b8ff]" /></label>
          <button disabled={busy || f.amount < 10000} onClick={() => run()} className="inline-flex h-[42px] items-center gap-2 rounded-full bg-gradient-to-r from-[#ffcf8a] to-[#c6a8ff] px-5 text-[14px] font-semibold text-[#0b1026] transition hover:brightness-110 disabled:opacity-50">{busy ? <LoaderCircle size={16} className="animate-spin" /> : <Sparkles size={16} />}{x ? "Make again" : "Suggest"}</button>
        </div>
        {secs.length > 0 && <div><div className="mb-2 text-[12px] text-ink3">Leave out a sector</div><div className="flex flex-wrap gap-1.5">{secs.map(s => <button key={s} onClick={() => flip(s)} className={"rounded-full px-3 py-1 text-[12.5px] ring-1 transition " + (avoid.includes(s) ? "bg-down/15 text-down ring-down/40 line-through" : "bg-white/[.04] text-ink2 ring-white/10 hover:bg-white/[.08]")}>{s}</button>)}</div></div>}
        {wrong && <p className="text-down">{wrong}</p>}
        {!x && !busy && <div className="rounded-2xl bg-white/[.03] p-6 text-[13.5px] leading-relaxed text-ink2 ring-1 ring-white/[.08]">It looks at the shares the predictor ranks each evening, the best few of every sector, and ETFs for gold, silver, government bonds and the index. It measures how they swing together over two years, then finds the most expected return for each level of swing: the efficient frontier. Your risk picks the point on it; caps on each share and each sector, and the number of holdings, keep it spread.</div>}
        {busy && !x && <div className="grid h-60 place-items-center text-ink3"><LoaderCircle className="animate-spin" /></div>}
        {x && <motion.div key={x.expected + x.vol} initial={{ opacity: 0 }} animate={{ opacity: busy ? .5 : 1 }} className="space-y-6">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">{[["Expected a year", pct(x.expected), "model estimate"], ["Swing a year", (x.vol * 100).toFixed(1) + "%", `allowed ${(x.allowed_vol * 100).toFixed(0)}%`], ["Sharpe", x.sharpe?.toFixed(2), "return over T-bills per swing"], ["Holdings", x.count, `as diverse as ${x.effective.toFixed(1)} equal ones`], ["Cash left", rupees(x.cash), "from " + rupees(x.amount)]].map(([k, v, n]) => <div key={k} className="rounded-2xl bg-white/[.04] p-3.5 ring-1 ring-white/[.07]"><div className="text-[11.5px] text-ink3">{k}</div><div className="mt-0.5 text-[20px] font-semibold tracking-tight tabular-nums">{v}</div><div className="text-[11px] text-ink3">{n}</div></div>)}</div>
          <div><div className="mb-2 text-[13px] text-ink3">Efficient frontier</div><div className="rounded-2xl bg-white/[.03] p-3 ring-1 ring-white/[.08]"><Frontier x={x} /></div></div>
          <div><div className="mb-2 text-[13px] text-ink3">By sector and kind</div><Ring parts={x.sectors} size={210} /></div>
          <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-[13px]"><thead><tr className="text-left text-[11.5px] text-ink3"><th className="py-2 font-normal">Holding</th><th className="font-normal">Sector or kind</th><th className="text-right font-normal">Shares</th><th className="text-right font-normal">Price</th><th className="text-right font-normal">Amount</th><th className="text-right font-normal">Weight</th><th className="text-center font-normal text-[#ffcf8a]">Predictor</th><th className="text-right font-normal">Expected</th></tr></thead>
            <tbody>{x.picks.map(p => <tr key={p.ticker} className="border-t border-white/[.06]"><td className="py-2"><div className="font-semibold">{p.ticker}</div><div className="max-w-[220px] truncate text-[11.5px] text-ink3">{p.name}</div></td><td className="text-ink2">{p.sector}</td><td className="text-right tabular-nums">{p.shares.toLocaleString("en-IN")}</td><td className="text-right tabular-nums text-ink3">{rupees(p.price)}</td><td className="text-right tabular-nums">{rupees(p.cost)}</td><td className="text-right tabular-nums">{(p.weight * 100).toFixed(1)}%</td><td className="text-center">{p.rank == null ? <span className="text-[11px] text-ink3">ETF</span> : <Mark v={p.rank} />}</td><td className="text-right tabular-nums text-ink2">{pct(p.expected)}</td></tr>)}</tbody></table></div>
          <div className="flex flex-wrap items-center gap-3 rounded-2xl bg-white/[.04] p-4 ring-1 ring-white/[.08]"><input value={name} maxLength={40} onChange={e => setName(e.target.value)} placeholder="Name it to save, such as Frontier medium" className="min-w-[240px] flex-1 rounded-xl bg-white/[.06] px-3.5 py-2.5 text-[14.5px] ring-1 ring-white/10 outline-none focus:ring-copper" /><button disabled={!name.trim()} onClick={keep} className="rounded-full bg-copper px-5 py-2.5 text-[14px] font-semibold text-[#0b1026] hover:brightness-110 disabled:opacity-40">Save as my portfolio</button></div>
          <p className="dim">Expected return: treasury bills {(x.assumptions.rf * 100).toFixed(1)}% plus beta times a {(x.assumptions.premium * 100).toFixed(0)}% equity premium, plus at most ±{(x.assumptions.tilt * 100).toFixed(0)}% from the predictor's rank today. Swing from {x.assumptions.years} years of daily prices to {day(x.as_of)}, shrunk to a steadier estimate (Ledoit and Wolf). At most {(x.assumptions.cap * 100).toFixed(0)}% in one share and {(x.assumptions.sector_cap * 100).toFixed(0)}% in one sector. Whole shares at the last close. A model's estimate, not a promise; for research, not investment advice.</p>
        </motion.div>}
      </div>
    </motion.div>
  </motion.div>, document.body);
}

export function Folio({ s }) {
  const [ai, setAi] = useState(false), [list, setList] = useState(null), [user, setUser] = useState(undefined), [pick, setPick] = useState(""), [p, setP] = useState(null), [by, setBy] = useState("holding"), [edit, setEdit] = useState(null), [sure, setSure] = useState(false), [wrong, setWrong] = useState("");
  const [again, setAgain] = useState(0);
  const load = (keep) => get("folio/mine").then(r => { setUser(r.user); setList(r.list); setPick(k => keep || (r.list.some(x => x.name === k) ? k : r.list[0]?.name || "")); }).catch(e => setWrong(e.message));
  // a portfolio saved elsewhere on the page (the what-if's Save as a new portfolio): show it here at once, picked
  useEffect(() => { const k = e => load(e.detail); addEventListener("folio-saved", k); return () => removeEventListener("folio-saved", k); }, []);
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let on = true, timer; setP(null); setSure(false);
    // a portfolio worked out the first time comes back "making": ask again until it is there
    const load = () => get("folio/one", { name: pick }).then(r => { if (!on) return; if (r.making) timer = setTimeout(load, 2000); else setP(r); }).catch(e => on && setWrong(e.message));
    if (pick) load(); return () => { on = false; clearTimeout(timer); };
  }, [pick, !s?.papers, again]); // eslint-disable-line react-hooks/exhaustive-deps
  const parts = useMemo(() => !p?.holdings ? [] : by === "sector" ? p.sectors : [...p.holdings.map(h => [h.ticker, h.weight]), ...(p.cash > .5 ? [["Cash", p.cash / p.worth]] : [])], [p, by]);
  const remove = async () => { await post("folio/delete", { name: p.name }); setPick(""); load(""); dispatchEvent(new CustomEvent("folio-changed")); };
  const openEdit = () => setEdit({ name: p.name, amount: p.amount, risk: p.risk, bought_on: p.holdings[0]?.bought_on || today(), rows: p.holdings.map(h => ({ ticker: h.ticker, name: h.name, sector: h.sector, price: h.paid, mine: true, shares: h.shares, day: h.bought_on, own: h.bought_on !== (p.holdings[0]?.bought_on) })) });
  if (user === null) return <section className="card p-6"><h3 className="text-[22px] font-semibold tracking-tight">Your portfolios</h3><p className="mt-1 text-ink3">Open this page from delta (number 31) while you are logged in, and your portfolios show here.</p></section>;
  return <section aria-label="Your portfolios" className="card p-5 lg:p-7">
    <div className="flex flex-wrap items-center gap-3"><div><h3 className="text-[24px] font-semibold tracking-tight">Your portfolios</h3><p className="text-[13px] text-ink3">The same as in the terminal, judged by the ideas and the predictor.</p></div>
      <button onClick={() => setAi(true)} className="ml-auto inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-[#ffcf8a] to-[#c6a8ff] px-4 py-2 text-[14px] font-semibold text-[#0b1026] hover:brightness-110"><Sparkles size={15} />Suggest</button>
      <button onClick={() => setEdit({})} className="inline-flex items-center gap-1.5 rounded-full bg-copper px-4 py-2 text-[14px] font-semibold text-[#0b1026] hover:brightness-110"><Plus size={15} />New</button></div>
    {list?.length > 0 && <div className="mt-4 flex flex-wrap gap-2">{list.map(x => <button key={x.name} onClick={() => setPick(x.name)} className={"relative rounded-full px-4 py-1.5 text-[13.5px] transition " + (pick === x.name ? "text-ink" : "text-ink3 hover:text-ink2")}>{pick === x.name && <motion.span layoutId="folio" className="absolute inset-0 rounded-full bg-white/[.1] ring-1 ring-white/15" />}<span className="relative">{x.name}</span></button>)}</div>}
    {list && !list.length && <p className="mt-5 text-ink3">No portfolio yet. Make one with New, or in the terminal with portfolio create.</p>}
    {wrong && !p && <p className="mt-4 text-down">{wrong}</p>}
    <AnimatePresence mode="wait">{p && <motion.div key={p.name} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="mt-6 space-y-7">
      <div className="flex flex-wrap items-end gap-x-10 gap-y-3">
        <div><div className="text-[12px] text-ink3">Worth now</div><div className="text-[34px] font-semibold tracking-tight tabular-nums">{rupees(p.worth)}</div></div>
        <div><div className="text-[12px] text-ink3">Return</div><div className={"text-[22px] font-semibold tabular-nums " + tone(p.gain)}>{pct(p.gain, 2)}</div></div>
        {p.dividends > 0.5 && <div title="Cash dividends paid on these shares since each was bought (ex-dates after the day bought), counted in the worth and the return"><div className="text-[12px] text-ink3">Dividends received</div><div className="text-[17px] tabular-nums text-up">+{rupees(p.dividends)}</div></div>}
        <div><div className="text-[12px] text-ink3">Invested of</div><div className="text-[17px] tabular-nums text-ink2">{rupees(p.amount)} · <span className="capitalize">{p.risk}</span> risk</div></div>
        <div className="ml-auto flex gap-2"><button onClick={openEdit} className="inline-flex items-center gap-1.5 rounded-full bg-white/[.07] px-3.5 py-1.5 text-[13px] hover:bg-white/[.12]"><Pencil size={13} />Edit</button>
          {sure ? <button onClick={remove} className="rounded-full bg-down/20 px-3.5 py-1.5 text-[13px] text-down hover:bg-down/30">Delete {p.name} for good</button> : <button onClick={() => setSure(true)} className="inline-flex items-center gap-1.5 rounded-full bg-white/[.07] px-3.5 py-1.5 text-[13px] text-ink2 hover:text-down"><Trash2 size={13} />Delete</button>}</div>
      </div>
      <div className="grid gap-8 xl:grid-cols-2">
        <div><div className="mb-3 flex items-center"><span className="text-[13px] text-ink3">How it is split</span><div className="ml-auto flex rounded-full bg-white/[.06] p-0.5 text-[12.5px]">{["holding", "sector"].map(k => <button key={k} onClick={() => setBy(k)} className={"relative rounded-full px-3 py-1 capitalize " + (by === k ? "text-ink" : "text-ink3")}>{by === k && <motion.span layoutId="by" className="absolute inset-0 rounded-full bg-white/[.12]" />}<span className="relative">By {k}</span></button>)}</div></div><Ring parts={parts} /></div>
        <div><div className="mb-3 text-[13px] text-ink3">{p.back ? "Bought lately: the same holdings over the past year, against the Sensex" : "Since it was bought, against the Sensex"}</div><div className="relative h-[260px] rounded-2xl bg-white/[.03] p-3 ring-1 ring-white/[.08]">{(p.back || p.line).length > 1 ? <Curve x={{ line: p.back || p.line }} color="#ffb38a" /> : <p className="p-4 text-ink3">No prices yet.</p>}</div>{p.back && <p className="dim mt-2">A look back, not your result: as if the same rupees went into each holding a year ago. Your own line starts once it has a few weeks.</p>}</div>
      </div>
      <div><div className="mb-1 flex flex-wrap items-baseline gap-2"><span className="text-[17px] font-semibold tracking-tight">What the ideas say of it</span><span className="text-[12.5px] text-ink3">place of each holding among the {p.as_of ? "most traded shares" : "shares tested"} today, 0 to 100; green: the idea likes it</span></div>
        <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[860px] text-[13px]"><thead><tr className="text-left text-[11.5px] text-ink3"><th className="py-2 pr-3 font-normal">Holding</th><th className="px-2 text-right font-normal">Weight</th><th className="px-2 text-right font-normal">Return</th><th className="px-2 text-right font-normal">Dividends</th><th className="px-2 text-center font-normal text-[#ffcf8a]">Predictor</th>{p.ideas.map(i => <th key={i.key} className="px-1 text-center font-normal">{i.name}</th>)}</tr></thead>
          <tbody>{p.holdings.map((h, n) => { const v = p.verdicts[n]; return <tr key={h.ticker} className="border-t border-white/[.06]"><td className="py-2 pr-3"><div className="font-semibold">{h.ticker}</div><div className="max-w-[220px] truncate text-[11.5px] text-ink3">{h.name}</div></td><td className="px-2 text-right tabular-nums text-ink2">{(h.weight * 100).toFixed(1)}%</td><td className={"px-2 text-right tabular-nums " + tone(h.gain)}>{pct(h.gain)}</td><td className="px-2 text-right tabular-nums text-ink2" title={(h.paid_out || []).map(([d, v]) => `${d}: ₹${v} a share`).join("\n") || "None since bought"}>{h.dividends > 0.5 ? rupees(h.dividends) : "–"}</td>
            <td className="px-2 text-center">{v.model == null ? <span className="text-[11px] text-ink3">not tested</span> : <Mark v={v.model} />}</td>{p.ideas.map(i => <td key={i.key} className="px-1 text-center"><Mark v={v.ideas[i.key]} /></td>)}</tr>; })}
            <tr className="border-t border-white/15 font-semibold"><td className="py-2.5 pr-3">The portfolio</td><td className="px-2 text-right text-ink3 tabular-nums">{p.summary.judged} of {p.summary.of} tested</td><td /><td className="px-2 text-right tabular-nums text-up">{p.dividends > 0.5 ? rupees(p.dividends) : ""}</td><td className="px-2 text-center"><Mark v={p.summary.model == null ? null : Math.round(p.summary.model)} /></td>{p.ideas.map(i => <td key={i.key} className="px-1 text-center"><Mark v={p.summary.ideas[i.key] == null ? null : Math.round(p.summary.ideas[i.key])} /></td>)}</tr></tbody></table></div>
        <p className="dim mt-3">Each idea and the predictor rank the most traded shares every evening; a holding outside them is not tested. A low place is not a call to sell: past results do not say what comes next; for research, not investment advice.</p></div>
    </motion.div>}</AnimatePresence>
    <AnimatePresence>{ai && <Suggest close={() => setAi(false)} saved={name => { setAi(false); load(name); setPick(name); dispatchEvent(new CustomEvent("folio-changed", { detail: name })); }} />}</AnimatePresence>
    <AnimatePresence>{edit && <Builder start={edit.name ? edit : null} close={() => setEdit(null)} saved={name => { setEdit(null); setP(null); load(name); setPick(name); setAgain(a => a + 1); dispatchEvent(new CustomEvent("folio-changed", { detail: name })); }} />}</AnimatePresence>
  </section>;
}
