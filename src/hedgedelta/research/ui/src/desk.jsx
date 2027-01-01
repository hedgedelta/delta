// Papers and strategies: quant papers (arXiv, Quantocracy), the trading ideas in them, and how each idea did on Indian shares.
// The look of a planner (Nik, 30 Dec 2026): a big serif greeting, soft glass cards, pastel cards for the ideas, round pills.
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AreaSeries, LineSeries, createChart } from "lightweight-charts";
import { BookOpen, Check, ExternalLink, FileText, Search, Sparkles, X } from "lucide-react";
import { Wait, day, get, num, post } from "./bits.jsx";
import { Folio } from "./folio.jsx";
import { MarketTop, Optimiser } from "./market.jsx";

const pct = (v, n = 1) => v == null ? "–" : (v > 0 ? "+" : "") + (v * 100).toFixed(n) + "%";
const up = v => v == null ? "text-ink3" : v > 0 ? "text-up" : v < 0 ? "text-down" : "text-ink";
// One pastel for each idea, as the cards of a planner.
const PASTEL = { momentum: ["#ffb38a", "#3a1d0e"], reversal: ["#ffe08a", "#3a2c06"], lowvol: ["#8fe8b8", "#0b3321"], kalman: ["#8ccaff", "#0a2540"], high52: ["#c6a8ff", "#25124a"], breakout: ["#ff9fbd", "#47101f"], volume: ["#9be7e3", "#073331"], quality: ["#d8f08a", "#2a3406"] };
const hello = () => { const h = new Date().getHours(); return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : h < 22 ? "Good evening" : "Good night"; };

function Spark({ line, w = 120, h = 34, color = "#0006" }) {
  if (!line?.length) return <svg width={w} height={h} />;
  const v = line.map(r => r[1]), lo = Math.min(...v), hi = Math.max(...v), y = x => h - 3 - (x - lo) / (hi - lo || 1) * (h - 6);
  const d = v.map((x, i) => `${i ? "L" : "M"}${(i / (v.length - 1) * w).toFixed(1)},${y(x).toFixed(1)}`).join("");
  return <svg width={w} height={h} aria-hidden="true"><path d={`${d}L${w},${h}L0,${h}Z`} fill={color} opacity=".14" /><path d={d} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}

function IdeaCard({ i, on, pick, n }) {
  const [bg, ink] = PASTEL[i.key] || ["#d3d7f2", "#111"], t = i.test, good = t && t.better >= .9;
  return <motion.button initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: n * .04, type: "spring", stiffness: 260, damping: 24 }} whileHover={{ y: -3 }} whileTap={{ scale: .98 }}
    onClick={pick} aria-pressed={on} style={{ background: bg, color: ink }}
    className={"relative flex min-w-[168px] flex-1 flex-col rounded-[20px] p-3.5 text-left shadow-[0_18px_40px_-22px_#000] transition-[outline] " + (on ? "outline-2 outline-offset-3 outline-white" : "outline-0")}>
    <div className="flex items-start gap-2"><span className="text-[14px] leading-tight font-semibold">{i.name}</span>
      <span className={"ml-auto grid size-6 shrink-0 place-items-center rounded-full " + (good ? "bg-black/80 text-white" : "border-2 border-black/25")} title={good ? "Beat almost every portfolio drawn by chance" : "Not clearly better than chance"}>{good && <Check size={14} strokeWidth={3} />}</span></div>
    <div className="mt-0.5 text-[11.5px] opacity-70">{num(i.papers)} papers</div>
    <div className="mt-auto flex items-end justify-between gap-2 pt-2"><span className="text-[22px] leading-none font-semibold tabular-nums">{t ? pct(t.year) : "–"}</span><Spark line={t?.line} w={70} h={28} color={ink} /></div>
    <div className="mt-0.5 text-[11px] opacity-70">a year{t ? ` · beats ${Math.round(t.better * 100)}% of luck` : ""}</div>
  </motion.button>;
}

function Chip({ k, v, cls = "" }) {
  return <div className="rounded-[16px] bg-white/[.06] px-3.5 py-2.5 ring-1 ring-white/10"><div className="text-[11.5px] text-ink3">{k}</div><div className={"mt-0.5 text-[20px] font-semibold tabular-nums " + cls}>{v}</div></div>;
}

export function Curve({ x, color }) {
  const box = useRef();
  useEffect(() => {
    if (!x) return;
    const c = createChart(box.current, { autoSize: true, layout: { background: { color: "transparent" }, textColor: "#9fa6cf", fontFamily: "Archivo, Segoe UI, sans-serif", fontSize: 11 }, grid: { vertLines: { visible: false }, horzLines: { color: "#ffffff0f" } }, rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false }, crosshair: { horzLine: { labelBackgroundColor: "#3a4680" }, vertLine: { labelBackgroundColor: "#3a4680" } }, localization: { locale: "en-IN", priceFormatter: v => (v >= 0 ? "+" : "") + v.toFixed(0) + "%" } });
    const pts = i => x.line.filter(r => r[i] != null).map(r => ({ time: r[0], value: (r[i] - 1) * 100 }));
    c.addSeries(AreaSeries, { lineColor: color, topColor: color + "55", bottomColor: color + "00", lineWidth: 3, priceLineVisible: false }).setData(pts(1));
    c.addSeries(LineSeries, { color: "#d3d7f2", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false }).setData(pts(2));
    c.addSeries(LineSeries, { color: "#7d86b8", lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(pts(3));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [x, color]);
  return <div ref={box} className="size-full" />;
}

function Paper({ p, close }) {
  return <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-50 grid place-items-center bg-[#05081acc] p-6 backdrop-blur-sm" onClick={close}>
    <motion.div initial={{ scale: .96, y: 10 }} animate={{ scale: 1, y: 0 }} onClick={e => e.stopPropagation()} className="glass flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden">
      <div className="flex items-start gap-3 p-6 pb-4"><span className="grid size-10 shrink-0 place-items-center rounded-full bg-copper/20 text-copper"><FileText size={18} /></span><div className="min-w-0 flex-1"><h3 className="display text-[26px] leading-tight">{p.title}</h3><div className="mt-1.5 text-[13px] text-ink3">{p.source === "arXiv" ? p.authors.join(", ") : p.authors[0]}</div><div className="text-[13px] text-ink3">{day(p.published)} · {p.section}</div></div><button onClick={close} aria-label="Close" className="btn px-2.5"><X size={15} /></button></div>
      <div className="min-h-0 flex-1 overflow-auto px-6 text-[15px] leading-relaxed text-ink2">{p.summary}</div>
      <div className="flex flex-wrap items-center gap-2 p-6 pt-4"><a className="btn main-btn" href={p.link} target="_blank" rel="noopener noreferrer"><ExternalLink size={14} />{p.link.includes("arxiv.org") ? "Page on arXiv" : p.source === "SSRN" ? "Page on SSRN" : "Open the article"}</a>{p.pdf && <a className="btn" href={p.pdf} target="_blank" rel="noopener noreferrer"><BookOpen size={14} />Read the PDF</a>}{p.source === "Quantocracy" && <span className="dim">Quantocracy's excerpt; the whole article is on its own site.</span>}{p.source === "Turnleaf" && <span className="dim">From Turnleaf Analytics' #QuantLinkADay list{p.host === "SSRN" ? "; SSRN does not let scripts read it, so open it yourself." : "."}</span>}</div>
    </motion.div>
  </motion.div>;
}

// The predictor: one model on the inputs the papers study, prices and money, tested only on years it had not seen.
const inrS = v => (v < 0 ? "−₹" : "₹") + Math.abs(Math.round(v)).toLocaleString("en-IN");
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const label = (k, w) => w === "daily" ? day(k) : w === "monthly" ? MONTH[+k.slice(5, 7) - 1] + " " + k.slice(2, 4) : k;

// Profit and loss of the user's portfolios: what buying the same holdings 1 week to 5 years ago would have made by now; and for each
// second, minute, hour, day, week, month or year, which company gained or lost and how much (click a period for all of them).
const STEPS = [["second", "Second"], ["minute", "Minute"], ["hour", "Hour"], ["day", "Day"], ["week", "Week"], ["month", "Month"], ["year", "Year"]];
const WHEN = (k, step) => step === "second" ? k.slice(11) + " · " + day(k.slice(0, 10)) : step === "minute" ? k.slice(11) + " · " + day(k.slice(0, 10)) : step === "hour" ? `${k.slice(11, 13)}:00–${String(+k.slice(11, 13) + 1).padStart(2, "0")}:00 · ${day(k.slice(0, 10))}` : step === "day" ? new Date(k).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" }) : step === "week" ? "Week of " + day(k) : step === "month" ? MONTH[+k.slice(5, 7) - 1] + " " + k.slice(0, 4) : k;

// one ask for the what-if of a portfolio, shared by the look ahead and the swaps, kept 60 s on the page
const wiKept = {};
const whatif = (name, fresh) => {
  const k = wiKept[name];
  if (!fresh && k && Date.now() - k.at < 60000) return k.p;
  const p = get("folio/whatif", { name });
  wiKept[name] = { at: Date.now(), p }; p.catch(() => delete wiKept[name]);
  return p;
};

// From today on: what the same shares may be worth, the middle of the likely outcomes and the band 8 in 10 fall in (whatif.ahead)
function Ahead({ name }) {
  const [x, setX] = useState(null), [wrong, setWrong] = useState("");
  useEffect(() => {
    setX(null); setWrong(""); let on = true, timer;
    // an answer stored before the look ahead was added comes first while the new one is made: ask again shortly
    const load = again => whatif(name, again).then(r => { if (!on) return; setX(r); if (!r.now?.ahead) timer = setTimeout(() => load(true), 3000); }).catch(e => on && setWrong(e.message));
    load(); return () => { on = false; clearTimeout(timer); };
  }, [name]);
  if (wrong) return null;
  const a = x?.now?.ahead;
  if (!x || x.making) return <><div className="mb-1.5 text-[12px] text-ink3">If you keep the same shares from today, by then they may be worth</div><div className="mb-4 h-[74px] animate-pulse rounded-[12px] bg-white/[.03]" /></>;
  return <><div className="mb-1.5 text-[12px] text-ink3">If you keep the same shares from today, by then they may be worth</div>
    {!a ? <div className="mb-4 h-[74px] animate-pulse rounded-[12px] bg-white/[.03]" /> :
      <div className="mb-4 grid grid-cols-4 gap-1.5 2xl:grid-cols-8">{a.map(g => <div key={g.label} className="rounded-[12px] bg-white/[.04] px-2.5 py-2 ring-1 ring-white/[.07]" title={`8 times in 10 between ${inrS(g.low)} and ${inrS(g.high)}; ${Math.round(g.chance_up * 100)}% chance of a gain`}>
        <div className="text-[11px] text-ink3">{g.label}</div><div className={"text-[13.5px] font-semibold tabular-nums " + up(g.gain)}>{inrS(g.gain)}</div>
        <div className="text-[11px] tabular-nums text-ink3">{inrS(g.low - x.worth)} to {inrS(g.high - x.worth)}</div>
        <div className="mt-1 h-1 overflow-hidden rounded-full bg-down/40"><div className="h-full bg-up/80" style={{ width: `${Math.round(g.chance_up * 100)}%` }} /></div>
        <div className="text-[10.5px] text-ink3">{Math.round(g.chance_up * 100)}% chance of a gain</div></div>)}</div>}
    {a && <p className="dim -mt-2 mb-4 text-[11px]">A model, not a promise: the middle of the likely outcomes from the expected return ({pct(x.now.expected, 1)} a year) and the swing ({pct(x.now.swing, 1).replace("+", "")} a year) of these shares over two years; 8 times in 10 inside the range. A crash larger than the last two years' is not in it.</p>}</>;
}

// What if: the weakest holdings out, suggested shares in with the same money. Worked out ahead and stored, so it opens at once.
function WhatIf({ name, saved }) {
  const [open, setOpen] = useState(false), [x, setX] = useState(null), [wrong, setWrong] = useState(""), [pick, setPick] = useState(null);
  const [as, setAs] = useState(""), [said, setSaid] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { setX(null); setPick(null); setWrong(""); setSaid(""); }, [name]);
  useEffect(() => {
    if (!open || x) return; let on = true, timer;
    const load = again => whatif(name, again).then(r => { if (!on) return; if (r.making) { timer = setTimeout(() => load(true), 3000); return; } setX(r); setPick(r.best); }).catch(e => on && setWrong(e.message));
    load(); return () => { on = false; clearTimeout(timer); };
  }, [open, x, name]);
  useEffect(() => { setAs(`${name} swap ${pick == null ? "" : pick + 1}`.slice(0, 40)); setSaid(""); }, [name, pick]);
  // the swapped portfolio: every holding but those taken out, and the new shares the same money buys
  const keep = async () => {
    const y = x.tries[pick], out = new Set(y.swaps.map(s => s.out));
    const holdings = x.portfolio.holdings.filter(h => !out.has(h.ticker)).concat(y.swaps.filter(s => s.in_shares > 0).map(s => ({ ticker: s.in, shares: s.in_shares })));
    setBusy(true); setSaid("");
    const r = await post("folio/save", { name: as.trim(), amount: x.portfolio.amount || x.worth, risk: x.portfolio.risk || "medium", holdings });
    const j = await r.json(); setBusy(false);
    if (!r.ok) return setSaid("✕ " + (j.error || "It was not saved"));
    setSaid(`Saved as ${j.name}, bought today at today's prices`); saved?.(j.name); dispatchEvent(new CustomEvent("folio-saved", { detail: j.name }));
  };
  const t = x && pick != null ? x.tries[pick] : null;
  const row = (label, k, better, fmt = v => pct(v, 1)) => { const d = t ? t.better[k] : null, good = d == null ? null : better === "low" ? -d : d;
    return <div className="rounded-[12px] bg-white/[.04] px-3 py-2 ring-1 ring-white/[.07]"><div className="text-[11px] text-ink3">{label}</div>
      <div className="flex items-baseline gap-2 tabular-nums"><span className="text-[12.5px] text-ink3">{fmt(x.now[k])}</span><span className="text-ink3">→</span><span className="text-[14px] font-semibold">{t ? fmt(t[k]) : "–"}</span>
        {d != null && <span className={"text-[11.5px] " + up(good)}>{(good > 0 ? "better " : good < 0 ? "worse " : "") + (k === "sharpe" ? (d > 0 ? "+" : "") + d.toFixed(2) : pct(Math.abs(d), 1).replace("+", ""))}</span>}</div></div>; };
  return <div className="mb-4">
    <button onClick={() => setOpen(!open)} className={"inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[12.5px] ring-1 transition " + (open ? "bg-white text-black ring-white" : "bg-white/[.05] text-ink2 ring-white/10 hover:text-ink")}><Sparkles size={13} /> What if I swap the weakest shares?</button>
    {open && <div className="mt-3 rounded-[16px] bg-white/[.03] p-4 ring-1 ring-white/[.08]">
      {wrong ? <p className="text-[13px] text-down">{wrong}</p> : !x ? <Wait /> : <>
        <div className="mb-2 text-[12.5px] text-ink3">Weakest first: low on the last year and on the predictor's rank today (0 to 100).</div>
        <div className="mb-4 flex flex-wrap gap-1.5">{x.holdings.map(h => <span key={h.ticker} title={h.rank == null ? h.name + ": not a share the predictor ranks, so it is kept" : h.name} className={"rounded-full px-2.5 py-1 text-[12px] tabular-nums ring-1 " + (t?.swaps.some(s => s.out === h.ticker) ? "bg-down/12 text-down ring-down/30 line-through decoration-1" : "bg-white/[.04] text-ink2 ring-white/10")}>{h.ticker} <span className={up(h.past_year)}>{pct(h.past_year, 0)}</span> · rank {h.rank ?? "–"}</span>)}</div>
        <div className="mb-3 flex flex-wrap gap-1.5">{x.tries.map((y, i) => <button key={i} onClick={() => setPick(i)} className={"rounded-[12px] px-3 py-1.5 text-left text-[12px] ring-1 transition " + (pick === i ? "bg-white/12 text-ink ring-white/30" : "bg-white/[.03] text-ink3 ring-white/10 hover:text-ink")}>
          <div className="font-semibold">Take out {y.take_out}{i === x.best && <span className="ml-1.5 rounded-full bg-up/15 px-1.5 text-[10.5px] text-up">best balance</span>}</div><div>{y.how}</div></button>)}</div>
        {t && <>
          <div className="mb-3 space-y-1">{t.swaps.map(s => <div key={s.out} className="flex flex-wrap items-center gap-2 text-[13px]"><span className="text-down">− {s.out}</span><span className="text-ink3">{s.out_name}</span><span className="text-ink3">→</span>
            <span className="text-up">+ {s.in}</span><span className="text-ink2">{s.in_name}</span><span className="text-[11.5px] text-ink3">{s.in_sector} · rank {s.in_rank} · {s.in_shares.toLocaleString("en-IN")} shares at ₹{Math.round(s.in_price).toLocaleString("en-IN")} with {inrS(s.money)}</span></div>)}</div>
          <div className="grid grid-cols-2 gap-1.5 lg:grid-cols-3 2xl:grid-cols-6">
            {row("Expected a year", "expected", "high")}{row("Swing a year", "swing", "low")}{row("Return per swing (Sharpe)", "sharpe", "high", v => v.toFixed(2))}
            {row("Past year, at these weights", "past_year", "high")}{row("Past two years", "past_two", "high")}{row("Worst fall", "worst_fall", "high")}</div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <input value={as} maxLength={40} onChange={e => setAs(e.target.value)} className="w-56 rounded-full bg-white/[.05] px-3 py-1.5 text-[13px] text-ink outline-none ring-1 ring-white/10 focus:ring-white/30" />
            <button disabled={busy || !as.trim()} onClick={keep} className="inline-flex items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-[13px] font-semibold text-black transition hover:bg-white/85 disabled:opacity-50"><Check size={14} /> {busy ? "Saving…" : "Save as a new portfolio"}</button>
            {said && <span className={"text-[12.5px] " + (said.startsWith("✕") ? "text-down" : "text-up")}>{said}</span>}
            <span className="text-[11.5px] text-ink3">Your {name} stays as it is.</span></div></>}
        <p className="dim mt-3 text-[11.5px]">The same money, nothing added. Expected: treasury bills + beta to the Sensex × the market premium + a small tilt for the predictor's rank. Swing from two years of daily returns. The past columns are hindsight: today's ranks chose the new shares. Worked out {x.as_of}; stored, so it opens at once. For research, not investment advice.</p></>}
    </div>}
  </div>;
}

export function Pnl() {
  const [x, setX] = useState(null), [pick, setPick] = useState(() => localStorage.getItem("pnlPick") || ""), [step, setStep] = useState(() => localStorage.getItem("pnlStep") || "day"), [m, setM] = useState(null), [open, setOpen] = useState(null), [wrong, setWrong] = useState("");
  // what is stored comes at once; a portfolio worked out the first time says so, and the card asks again until it is there
  const [ask, setAsk] = useState(0);
  // a portfolio made, changed or deleted under Your portfolios: ask again, and show the one just saved
  useEffect(() => { const k = e => { if (e.detail) { setPick(e.detail); localStorage.setItem("pnlPick", e.detail); } for (const n in wiKept) delete wiKept[n]; setAsk(a => a + 1); };
    addEventListener("folio-changed", k); addEventListener("folio-saved", k); return () => { removeEventListener("folio-changed", k); removeEventListener("folio-saved", k); }; }, []);
  useEffect(() => { let on = true, timer; get("folio/pnl").then(r => { if (!on) return; setX(r); if (r.portfolios?.some(y => y.making)) timer = setTimeout(() => setAsk(a => a + 1), 2000); }).catch(() => on && setX({ portfolios: [] })); return () => { on = false; clearTimeout(timer); }; }, [ask]);
  const p = x?.portfolios?.find(y => y.name === pick) || x?.portfolios?.[0];
  useEffect(() => {
    if (!p || p.wrong) return; let on = true, timer; setWrong("");
    const load = () => get("folio/moved", { name: p.name, step }).then(r => on && setM(r)).catch(e => on && setWrong(e.message)).finally(() => { if (on && ["second", "minute", "hour"].includes(step)) timer = setTimeout(load, step === "second" ? 2000 : 60000); });
    setM(null); setOpen(null); load(); return () => { on = false; clearTimeout(timer); };
  }, [p?.name, step]);
  const head = <div className="mt-5 mb-3 flex flex-wrap items-center gap-2"><span className="text-[22px] font-semibold tracking-tight">Profit and loss of your portfolios</span>
    <div className="ml-auto flex flex-wrap rounded-full bg-white/[.05] p-0.5 ring-1 ring-white/10">{STEPS.map(([k, t]) => <button key={k} onClick={() => { setStep(k); localStorage.setItem("pnlStep", k); }} className={"rounded-full px-2.5 py-0.5 text-[12px] transition " + (step === k ? "bg-white/15 text-ink" : "text-ink3 hover:text-ink")}>{t}</button>)}</div></div>;
  if (!x) return <>{head}<Wait /></>;
  if (!x.user) return <>{head}<p className="dim">Open this page from delta (number 31) to see your portfolios.</p></>;
  if (!x.portfolios.length) return <>{head}<p className="dim">No portfolio yet. Make one below, under Your portfolios, or in the terminal with portfolio create.</p></>;
  const rows = m?.step === step ? m.periods : [], most = Math.max(1, ...rows.map(r => Math.abs(r.rupees))), name = t => m?.names?.[t] || t;
  const firm = (f, big) => <span key={f.ticker} className={"inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11.5px] tabular-nums " + (f.rupees > 0 ? "bg-up/12 text-up" : f.rupees < 0 ? "bg-down/12 text-down" : "bg-white/[.05] text-ink3")} title={name(f.ticker)}>{f.rupees > 0 ? "▲" : f.rupees < 0 ? "▼" : "·"} {f.ticker} {inrS(f.rupees)}{big && ` · ${pct(f.pct, 2)}`}</span>;
  return <>{head}
    <div className="mb-3 flex flex-wrap items-center gap-1.5">{x.portfolios.map(y => <button key={y.name} onClick={() => { setPick(y.name); localStorage.setItem("pnlPick", y.name); }} className={"rounded-full px-3 py-1 text-[12.5px] ring-1 transition " + (y.name === p.name ? "bg-white text-black ring-white" : "bg-white/[.04] text-ink2 ring-white/10 hover:text-ink")}>{y.name}</button>)}
      {!p.wrong && !p.making && <span className="ml-auto text-[13px]">Since you bought it on {day(p.bought)}: <b className={up(p.real)}>{inrS(p.real)}</b> <span className={up(p.real_pct)}>{pct(p.real_pct, 2)}</span>{p.dividends > 0.5 && <span className="text-ink3" title="Cash dividends paid since you bought, counted in the profit"> · incl. <b className="text-up">{inrS(p.dividends)}</b> dividends</span>}</span>}</div>
    {p.wrong ? <p className="dim">{p.wrong}</p> : p.making ? <div className="mb-4 flex items-center gap-2 rounded-[12px] bg-white/[.03] px-3 py-3 text-[13px] text-ink2 ring-1 ring-white/[.07]"><span className="h-2 w-2 animate-pulse rounded-full bg-up" />Working out {p.name} for the first time with today's prices. It shows here by itself in a few seconds, and opens at once after that.</div> : <>
      {p.ago?.length > 0 && <><div className="mb-1.5 text-[12px] text-ink3">Had you bought the same shares this long ago, by now you would have</div>
        <div className="mb-4 grid grid-cols-4 gap-1.5 2xl:grid-cols-8">{p.ago.map(a => <div key={a.label} className="rounded-[12px] bg-white/[.04] px-2.5 py-2 ring-1 ring-white/[.07]" title={`From ${day(a.on)}`}><div className="text-[11px] text-ink3">{a.label}</div><div className={"text-[13.5px] font-semibold tabular-nums " + up(a.rupees)}>{inrS(a.rupees)}</div><div className={"text-[11.5px] tabular-nums " + up(a.pct)}>{pct(a.pct, 1)}</div></div>)}</div></>}
      <Ahead name={p.name} />
      <WhatIf name={p.name} saved={() => setTimeout(() => get("folio/pnl").then(setX).catch(() => {}), 400)} />
      {wrong && <p className="text-[13px] text-down">{wrong}</p>}
      {!m && !wrong ? <Wait /> : <>
        {m?.note && <p className="mb-2 text-[12.5px] text-copper">{m.note}</p>}
        {Object.keys(m?.wrong || {}).length > 0 && <p className="mb-2 text-[12px] text-ink3">{Object.entries(m.wrong).map(([t, w]) => `${t}: ${w}`).join(" · ")}</p>}
        {rows.length > 0 && <div className="flex h-24 items-center gap-px rounded-[14px] bg-white/[.03] px-2 ring-1 ring-white/[.07]">{rows.slice(-120).map(r => <button key={r.when} onClick={() => setOpen(open === r.when ? null : r.when)} className={"relative flex h-full flex-1 flex-col justify-center " + (r.before ? "opacity-45 " : "") + (open === r.when ? "bg-white/10" : "hover:bg-white/[.05]")} title={`${WHEN(r.when, step)}: ${inrS(r.rupees)} (${pct(r.pct, 2)})${r.before ? ", before you bought" : ""}`}>
          <div className="flex h-1/2 w-full items-end"><div className="w-full rounded-t-sm bg-up/80" style={{ height: r.rupees > 0 ? `${r.rupees / most * 100}%` : 0 }} /></div>
          <div className="flex h-1/2 w-full items-start border-t border-white/15"><div className="w-full rounded-b-sm bg-down/80" style={{ height: r.rupees < 0 ? `${-r.rupees / most * 100}%` : 0 }} /></div></button>)}</div>}
        <div className="mt-2 max-h-[420px] space-y-1 overflow-y-auto pr-1">{!rows.length ? <p className="dim py-3">Nothing for this step yet.</p> : [...rows].reverse().map(r => { const ups = r.firms.filter(f => f.rupees > 0), downs = r.firms.filter(f => f.rupees < 0).reverse(); return <div key={r.when} className={"rounded-[12px] " + (open === r.when ? "bg-white/[.05] ring-1 ring-white/10" : "") + (r.before ? " opacity-70" : "")}>
          <button onClick={() => setOpen(open === r.when ? null : r.when)} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-2 py-1.5 text-left text-[13px] hover:bg-white/[.04]"><span className="w-56 shrink-0 text-ink2">{WHEN(r.when, step)}{r.before && <span className="ml-1 text-[11px] text-ink3">· before you bought</span>}</span><span className={"w-28 text-right font-semibold tabular-nums " + up(r.rupees)}>{inrS(r.rupees)}</span><span className={"w-16 text-right tabular-nums " + up(r.pct)}>{pct(r.pct, 2)}</span>
            <span className="flex min-w-0 flex-1 flex-wrap gap-1">{ups.slice(0, 2).map(f => firm(f))}{downs.slice(0, 2).map(f => firm(f))}{r.firms.length > 4 && <span className="text-[11.5px] text-ink3">+{r.firms.length - 4} more</span>}</span></button>
          {open === r.when && <div className="px-2 pb-2"><table className="w-full text-[12.5px]"><thead><tr className="text-left text-[11px] text-ink3"><th className="py-1 font-normal">Company</th><th className="text-right font-normal">Gain or loss</th><th className="text-right font-normal">Change</th><th className="text-right font-normal">Worth at the end</th></tr></thead>
            <tbody>{r.firms.map(f => <tr key={f.ticker} className="border-t border-white/[.06]"><td className="py-1"><b>{f.ticker}</b> <span className="text-ink3">{name(f.ticker)}</span></td><td className={"text-right font-semibold tabular-nums " + up(f.rupees)}>{inrS(f.rupees)}</td><td className={"text-right tabular-nums " + up(f.pct)}>{pct(f.pct, 2)}</td><td className="text-right tabular-nums text-ink2">{inrS(f.worth)}</td></tr>)}</tbody></table></div>}
        </div>; })}</div>
        <p className="dim mt-2 text-[12px]">{step === "second" ? "Seconds: recorded here from NSE's live price while this is open in market hours; NSE keeps no record of each second." : step === "minute" || step === "hour" ? "The latest trading day, from NSE's price a minute; it refreshes every minute. India's time." : "From end-of-day prices, the same shares as you hold over the past five years. Faded: before you bought, a look back."} Click a period for every company in it. Past results do not say what comes next.</p></>}</>}
  </>;
}

export function Machine({ s }) {
  const [m, set] = useState(null), [open, setOpen] = useState(false);
  useEffect(() => { let on = true; get("machine").then(r => on && set(r)).catch(() => {}); return () => { on = false; }; }, [!s?.papers]);
  if (!m?.test) return null;
  const t = m.test, most = Math.max(...m.inputs.map(i => i.weight));
  return <section aria-label="The predictor" className="card relative overflow-hidden p-5 lg:p-6">
    <div className="pointer-events-none absolute -top-24 -right-16 size-80 rounded-full bg-[#ffb340]/15 blur-[80px]" />
    <div className="relative flex flex-wrap items-start gap-3">
      <div className="min-w-0 flex-1"><p className="text-[12px] tracking-wide text-[#ffcf8a] uppercase">The predictor</p><h3 className="display text-[34px] leading-tight">One model, every signal</h3>
        <p className="max-w-3xl text-ink2">It joins the price signals the papers study with the money behind each share: institutions' deals, promoters' and directors' own trades, short selling, delivery and pledges. Each month it ranks the {m.top} most traded shares for the next {m.ahead} trading days. It learned only from the years before each year it was tested on.</p></div>
      <span className={"rounded-full px-3.5 py-1.5 text-[13px] font-semibold " + (t.better >= .9 ? "bg-up/15 text-up" : "bg-white/10 text-ink")}>Beat {Math.round(t.better * 100)}% of random portfolios</span></div>
    <div className="relative mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-6">
      <Chip k="A year, tested" v={pct(t.year)} cls={up(t.year)} /><Chip k="All shares" v={pct(t.all)} cls={up(t.all)} /><Chip k="Sensex" v={pct(t.sensex)} cls={up(t.sensex)} />
      <Chip k="Months its 20 beat the average share" v={m.hit == null ? "–" : Math.round(m.hit * 100) + "%"} /><Chip k="Worst fall" v={pct(t.fall)} cls="text-down" /><Chip k="Papers read in full" v={num(m.read)} />
    </div>
    <div className="relative mt-4 grid gap-5 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
      <div className="flex flex-col"><div className="min-h-[240px] flex-1 rounded-[18px] bg-[#0a0f2480] p-3 ring-1 ring-white/10"><Curve x={t} color="#ffb340" /></div></div>
      <div><div className="mb-2 flex items-baseline gap-2 text-[13px] text-ink3"><span>Its picks for the next month</span><span className="ml-auto">as of {day(m.end)}</span></div>
        <div className="space-y-1.5">{m.picks.slice(0, open ? 30 : 12).map((p, n) => <div key={p.ticker} className="flex items-center gap-3 rounded-[14px] bg-white/[.04] px-3 py-2 ring-1 ring-white/[.07]"><span className="w-5 text-right text-[12px] text-ink3 tabular-nums">{n + 1}</span><span className="w-28 shrink-0 font-semibold">{p.ticker}</span><span className="flex min-w-0 flex-wrap gap-1">{p.why.map(w => <span key={w.input} title={w.text} className="rounded-full bg-white/[.08] px-2 py-0.5 text-[11px] text-ink2">{w.input} {w.place >= 50 ? "high" : "low"}</span>)}</span></div>)}</div>
        {m.picks.length > 12 && <button className="btn mt-2 text-[12.5px]" onClick={() => setOpen(!open)}>{open ? "Fewer" : `All ${m.picks.length}`}</button>}</div>
    </div>
    <p className="dim relative mt-4">Tested {m.start?.slice(0, 4)} to {m.end?.slice(0, 4)}: the best {m.places} each month, {(m.cost * 100).toFixed(2)}% costs a trade. Its order matched what came with a correlation of {m.ic?.toFixed(3)}, small, as real signals are. News and route blockages are not inputs yet: press news may not be used for training, and blockages have no history to test with. Past results do not say what comes next; for research, not investment advice.</p>
    {m.history?.length > 0 && <div className="relative mt-5 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
      <div className="flex items-baseline justify-between gap-3"><h3 className="text-[13px] font-semibold text-ink">How it improves itself</h3><span className="text-[11.5px] text-ink3">uses {m.use?.length ?? m.inputs?.length} of {m.inputs?.length} inputs · {num(m.read)} papers read</span></div>
      <p className="mt-1 text-[12px] text-ink3">When new papers or prices come in it trains again and tries at most two changes the papers point to: leave out the input that helped least, or take back the one most papers study. A change is kept only if the test from {m.start?.slice(0, 4)} gets better on both counts.</p>
      {m.tried?.length > 0 && <div className="mt-3 grid gap-1">{m.tried.map(c => <div key={c.change} className="flex items-center gap-2 text-[12px]"><span className={"rounded-full px-2 py-0.5 " + (c.kept ? "bg-emerald-400/15 text-emerald-300" : "bg-white/10 text-ink3")}>{c.kept ? "kept" : "not kept"}</span><span className="text-ink2">Tried: {c.change}</span><span className="ml-auto tabular-nums text-ink3">correlation {c.ic.toFixed(3)} · beat the average {(c.hit * 100).toFixed(0)}%</span></div>)}</div>}
      <div className="mt-3 grid gap-0.5">{m.history.slice(-6).reverse().map(h => <div key={h.at} className="flex gap-3 text-[11.5px] tabular-nums text-ink3"><span>{h.at}</span><span>correlation {h.ic.toFixed(3)}</span><span>beat the average {(h.hit * 100).toFixed(0)}%</span><span>{h.inputs} inputs</span><span className="truncate">{h.change ? "changed: " + h.change : "no change"}</span></div>)}</div>
    </div>}
  </section>;
}

export function Desk({ s }) {
  const [x, set] = useState(null);
  useEffect(() => { let on = true; get("papers", { q: "", idea: "" }).then(r => on && set(r)).catch(() => {}); return () => { on = false; }; }, [!s?.papers]);
  const ranked = (x?.ideas || []).filter(i => i.test), beat = ranked.filter(i => i.test.better >= .9).length;
  return <div className="h-full overflow-auto">
    <div className="mx-auto flex max-w-[1500px] flex-col gap-5 p-5 lg:p-7">
      <header className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <div><p className="text-[13px] text-ink3">{new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
          <h2 className="display text-[44px] leading-[1.05] lg:text-[54px]">{hello()}.<br /><span className="text-ink3">Here is what the research says.</span></h2></div>
        <div className="ml-auto flex flex-wrap gap-2 text-[13px]">
          <span className="rounded-full bg-white/[.07] px-3.5 py-1.5 ring-1 ring-white/10">{num(x?.total)} papers and articles</span>
          {x && <span className="rounded-full bg-white/[.07] px-3.5 py-1.5 ring-1 ring-white/10">{beat} of {ranked.length} ideas beat chance</span>}
          {s?.papers && <span className="rounded-full bg-copper/20 px-3.5 py-1.5 text-copper">{s.papers}</span>}
        </div>
      </header>

      <MarketTop />

      <Optimiser />
    </div>
  </div>;
}

// The ideas from the papers, how each did, and the reading list (moved to Personal portfolio, Nik 1 Jan 2027)
export function Ideas({ s }) {
  const [x, set] = useState(null), [q, setQ] = useState(""), [pick, setPick] = useState(""), [only, setOnly] = useState(false), [paper, setPaper] = useState(null), [wrong, setWrong] = useState(null), [onIdea, setOnIdea] = useState([]);
  useEffect(() => { let on = true; const t = setTimeout(() => get("papers", { q, idea: only ? pick : "" }).then(r => { if (on) { set(r); setWrong(null); } }).catch(e => on && setWrong(e.message)), q ? 160 : 0); return () => { on = false; clearTimeout(t); }; }, [q, pick, only, !s?.papers]);
  const ideas = x?.ideas || [], ranked = ideas.filter(i => i.test).sort((a, b) => (b.test.better - a.test.better) || (b.test.year - a.test.year)), idea = ideas.find(i => i.key === pick) || ranked[0];
  useEffect(() => { if (!pick && idea) setPick(idea.key); }, [idea, pick]);
  useEffect(() => { let on = true; if (idea) get("papers", { idea: idea.key }).then(r => on && setOnIdea(r.papers)).catch(() => {}); return () => { on = false; }; }, [idea?.key, !s?.papers]);
  if (wrong && !x) return <p className="p-6 text-ink3">That did not work: {wrong}</p>;
  const t = idea?.test, [bg] = PASTEL[idea?.key] || ["#a9b8ff"], beat = ranked.filter(i => i.test.better >= .9).length;
  return <div className="flex flex-col gap-5">
      <section aria-label="Ideas from the papers" className="flex gap-3 overflow-x-auto px-1 pt-1 pb-2">{!x ? <div className="w-full"><Wait /></div> : ideas.map((i, n) => <IdeaCard key={i.key} i={i} n={n} on={idea?.key === i.key} pick={() => setPick(i.key)} />)}</section>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(360px,1fr)]">
        <AnimatePresence mode="wait"><motion.section key={idea?.key || "none"} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: .2 }} className="card flex flex-col gap-4 p-5 lg:p-6">
          {!idea ? <Wait /> : !t ? <p className="text-ink3">Not tested yet: it runs by itself a minute after the page opens.</p> : <>
            <div className="flex flex-wrap items-start gap-3"><span className="mt-2.5 size-3.5 rounded-full" style={{ background: bg }} /><div className="min-w-0 flex-1"><h3 className="display text-[32px] leading-tight">{idea.name}</h3><p className="text-ink2">{idea.rule}</p></div>
              <span className={"rounded-full px-3.5 py-1.5 text-[13px] font-semibold " + (t.better >= .9 ? "bg-up/15 text-up" : t.better >= .7 ? "bg-white/10 text-ink" : "bg-down/15 text-down")}>{t.better >= .9 ? "Beat almost every random portfolio" : t.better >= .7 ? "Beat most random portfolios" : "No better than chance"}</span></div>
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 2xl:grid-cols-6">
              <Chip k="A year" v={pct(t.year)} cls={up(t.year)} /><Chip k="All shares" v={pct(t.all)} cls={up(t.all)} /><Chip k="Sensex" v={pct(t.sensex)} cls={up(t.sensex)} />
              <Chip k="Sharpe" v={t.sharpe?.toFixed(2) ?? "–"} /><Chip k="Worst fall" v={pct(t.fall)} cls="text-down" /><Chip k="Beats luck" v={Math.round(t.better * 100) + "%"} />
            </div>
            <div className="relative h-[300px] rounded-[18px] bg-[#0a0f2480] p-3 ring-1 ring-white/10"><Curve x={t} color={bg} />
              <div className="pointer-events-none absolute top-3 left-4 flex gap-4 text-[12px] text-ink3"><span className="flex items-center gap-1.5"><span className="h-1 w-4 rounded" style={{ background: bg }} />this idea</span><span className="flex items-center gap-1.5"><span className="h-px w-4 border-t border-dashed border-ink2" />all shares, equal</span><span className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded bg-[#7d86b8]" />Sensex</span></div></div>
            <div className="grid gap-4 lg:grid-cols-2">
              <div><div className="mb-2 text-[13px] text-ink3">Year by year</div><div className="space-y-1.5">{t.years.map(y => { const w = Math.min(100, Math.abs(y.mine) * 100); return <div key={y.year} className="flex items-center gap-3 text-[13px] tabular-nums"><span className="w-10 text-ink3">{y.year}</span><div className="relative h-6 flex-1 overflow-hidden rounded-full bg-white/[.05]"><motion.div initial={{ width: 0 }} animate={{ width: w + "%" }} transition={{ duration: .6, ease: "easeOut" }} className="h-full rounded-full" style={{ background: y.mine >= 0 ? bg : "#ff7a86" }} /></div><span className={"w-16 text-right " + up(y.mine)}>{pct(y.mine)}</span><span className="w-16 text-right text-ink3">{pct(y.sensex)}</span></div>; })}</div><div className="mt-1 text-right text-[11px] text-ink3">idea · Sensex</div></div>
              <div><div className="mb-2 text-[13px] text-ink3">It holds now</div><div className="flex flex-wrap gap-1.5">{t.now.map(([tk]) => <span key={tk} className="rounded-full bg-white/[.07] px-2.5 py-1 text-[12px] ring-1 ring-white/10">{tk}</span>)}</div>
                <div className="mt-4 mb-1 text-[13px] text-ink3">Papers on it · {num(idea.papers)}</div>{onIdea.slice(0, 5).map(p => <button key={p.id} onClick={() => setPaper(p)} className="name block py-1 text-[13.5px] leading-snug">{p.title}</button>)}
                <a href={`https://papers.ssrn.com/sol3/results.cfm?txtKey_Words=${encodeURIComponent(idea.name)}`} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex items-center gap-1.5 text-[13px] text-copper hover:underline"><ExternalLink size={13} />Search SSRN for {idea.name.toLowerCase()}</a></div>
            </div>
            {x?.tested_on && <p className="dim">Top {x.tested_on.top} shares by turnover, {x.tested_on.places} held, chosen again every month, {(x.tested_on.cost * 100).toFixed(2)}% costs a trade, {x.tested_on.start.slice(0, 4)} to {x.tested_on.end.slice(0, 4)}. Beside 200 portfolios drawn by chance. Past results do not say what comes next; for research, not investment advice.</p>}
          </>}
        </motion.section></AnimatePresence>

        <section aria-label="Papers" className="card flex max-h-[min(78vh,980px)] min-h-[420px] flex-col p-4 lg:p-5 xl:h-0 xl:max-h-none xl:min-h-full">
          <div className="flex items-baseline gap-2"><h3 className="display text-[26px]">Reading list</h3><span className="ml-auto text-[12px] text-ink3">{x && `${num(x.found)} of ${num(x.total)}`}</span></div>
          <div className="mt-3 flex items-center gap-2"><div className="relative flex-1"><Search size={14} className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-ink3" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="Find in titles, abstracts, authors" aria-label="Find papers" className="field pl-9 text-[13.5px]" /></div>
            <button onClick={() => setOnly(!only)} aria-pressed={only} title="Only papers on the chosen idea" className={"btn text-[13px] " + (only ? "border-copper bg-copper/20 text-copper" : "")}><Sparkles size={14} />This idea</button></div>
          <div className="mt-3 -mr-2 min-h-0 flex-1 space-y-2 overflow-auto pr-2">{!x ? <Wait /> : !x.total ? <p className="text-ink3">{s?.papers || "The first papers come a minute after the page opens."}</p> : x.papers.map((p, i) => { const tag = ideas.find(k => k.key === p.idea), [tb, ti] = PASTEL[p.idea] || []; return <motion.button key={p.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 10) * .025 }} onClick={() => setPaper(p)} className="block w-full rounded-[16px] bg-white/[.04] p-3 text-left ring-1 ring-white/[.08] transition hover:bg-white/[.08]">
            <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-ink3"><span>{day(p.published)}</span><span className={"rounded-full px-2 py-0.5 " + (p.source === "arXiv" ? "bg-white/10" : "bg-copper/20 text-copper")}>{p.source === "Turnleaf" ? "#QuantLinkADay" : p.source}</span><span className="truncate">{p.source === "arXiv" ? p.section : p.authors[0]}</span>{tag && <span className="ml-auto rounded-full px-2 py-0.5 font-semibold" style={{ background: tb, color: ti }}>{tag.name}</span>}</div>
            <div className="mt-1 text-[14px] leading-snug">{p.title}</div>
            {p.source === "arXiv" && <div className="mt-0.5 truncate text-[12px] text-ink3">{p.authors.slice(0, 3).join(", ")}{p.authors.length > 3 ? " and others" : ""}</div>}
          </motion.button>; })}</div>
          {x?.checked && <div className="mt-3 text-[11.5px] text-ink3">arXiv {num(x.by_source?.arXiv)} · Quantocracy {num(x.by_source?.Quantocracy)} · Turnleaf {num(x.by_source?.Turnleaf)} · SSRN {num(x.by_source?.SSRN)} · checked {x.checked}, again every 6 hours</div>}
        </section>
      </div>
    <AnimatePresence>{paper && <Paper p={paper} close={() => setPaper(null)} />}</AnimatePresence>
  </div>;
}
