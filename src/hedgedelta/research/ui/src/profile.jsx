import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AreaSeries, CandlestickSeries, HistogramSeries, LineSeries, createChart, createSeriesMarkers } from "lightweight-charts";
import { ArrowDownRight, ArrowUpRight, Crosshair, Link2, Minus, Search } from "lucide-react";
import { Change, Gain, H, Pct, tint, Icon, KIND, Note, Row, Source, Wait, day, get, inr, money, num, post, web } from "./bits.jsx";

export function Tabs({ items, id }) {
  const [on, set] = useState(items[0][0]), now = items.find(x => x[0] === on) || items[0];
  return <>
    <div role="tablist" className="sticky -top-5 z-10 -mx-4 mt-3 mb-1 flex flex-wrap border-b border-edge bg-well px-4 pt-2">
      {items.map(([k, t]) => <button key={k} role="tab" aria-selected={k === now[0]} onClick={() => set(k)} className={"tab " + (k === now[0] ? "tab-on" : "")}>
        {k === now[0] && <motion.span layoutId={"tab" + id} className="tab-line" transition={{ type: "spring", stiffness: 500, damping: 38 }} />}<span className="relative">{t}</span></button>)}
    </div>
    <motion.div key={now[0]} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .18 }}>{now[2]()}</motion.div>
  </>;
}

export const Lead = ({ x, show }) => <Row className="!py-4">
  <p className="font-semibold">{x.title}</p><p className="mt-0.5">{x.why}</p>
  {x.steps.map((s, i) => <div key={i} className="mt-1 border-l-2 border-edge pl-2.5"><p className="dim">{money(s)}</p><Source at={s.last} source={s.source} link={s.link} /></div>)}
  <p className="dim mt-1.5">{x.but}</p><button className="btn mt-2 text-[12px]" onClick={() => show(x.nodes, x.title)}><Crosshair size={13} />Show on the globe</button>
</Row>;

const Spike = ({ x }) => <Row>
  <p><b>{day(x.day)}</b> <Change v={x.ret} /> <span className="dim">market <Pct v={x.market} />{x.times >= 2 && `, ${x.times.toFixed(0)} times the usual trading`}</span></p>
  {x.around.length ? x.around.map((y, i) => <div key={i} className="mt-1"><p><span className="mr-1 rounded border border-edge px-1.5 text-[11px] text-ink2">{y.kind}</span>{y.text}{y.amount ? ", " + inr(y.amount) : ""}</p><Source at={y.at} link={y.link} /></div>) : <p className="dim">Nothing that delta holds explains this day.</p>}
  {x.early.length > 0 && <Note>Insiders had dealt the same way before: {x.early.map(y => `${y.text} on ${day(y.at)}${y.amount ? " for " + inr(y.amount) : ""}`).join("; ")}</Note>}
</Row>;

// The price chart (Nik, 1 Jan 2027: graphs in Research as in delta's terminal): candles, averages, Bollinger bands and an index beside it,
// the wheel zooms, dragging moves it in time, and the candle under the pointer is written out in full above the chart.
const UPC = "#45f0a4", DNC = "#ff5f7a", MA1 = "#e0b46a", MA2 = "#f4a7c0", BND = "#4f8f86", VSC = "#ffffff";
const avg = (xs, n) => xs.map((_, i) => i + 1 < n ? null : xs.slice(i + 1 - n, i + 1).reduce((a, b) => a + b, 0) / n);
const sd = (xs, n, m) => xs.map((_, i) => i + 1 < n ? null : Math.sqrt(xs.slice(i + 1 - n, i + 1).reduce((a, b) => a + (b - m[i]) ** 2, 0) / n));
const BENCHES = ["Nifty 50", "Nifty Bank", "Nifty IT", "Nifty Midcap 100", "Nifty Smallcap 100", "Nifty Next 50"];
const f2 = v => v == null ? "–" : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function Chart({ id, spikes, actions, ahead }) {
  const box = useRef(), [rows, set] = useState(null), [span, setSpan] = useState(365), api = useRef(), [hov, setHov] = useState(null);
  const [look, setLook] = useState({ candles: true, ma: true, bands: false, vol: true }), [vs, setVs] = useState(""), [bench, setBench] = useState(null), [big, setBig] = useState(false);
  useEffect(() => { if (!big) return; const k = e => e.key === "Escape" && setBig(false); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [big]);
  useEffect(() => { let on = true; get("chart", { id }).then(r => on && set(r)).catch(() => on && set([])); return () => { on = false; }; }, [id]);
  useEffect(() => { let on = true; setBench(null); if (vs) get("bench", { id, name: vs }).then(r => on && setBench(r)).catch(() => on && setBench([])); return () => { on = false; }; }, [vs, id]);
  const calc = useMemo(() => {
    if (!rows?.length) return null;
    const cl = rows.map(r => r[1]), a20 = avg(cl, 20), a50 = avg(cl, 50), s20 = sd(cl, 20, a20);
    return { cl, a20, a50, up: a20.map((m, i) => m == null ? null : m + 2 * s20[i]), lo: a20.map((m, i) => m == null ? null : m - 2 * s20[i]), at: new Map(rows.map((r, i) => [r[0], i])) };
  }, [rows]);
  useEffect(() => {
    if (!rows?.length || !box.current || !calc) return;
    const c = createChart(box.current, { autoSize: true, layout: { background: { color: "transparent" }, textColor: "#a6abb5", fontFamily: "Archivo, Segoe UI, sans-serif", fontSize: 11 }, grid: { vertLines: { visible: false }, horzLines: { color: "#ffffff12" } }, rightPriceScale: { borderVisible: false, scaleMargins: { top: .08, bottom: look.vol ? .22 : .06 } }, timeScale: { borderVisible: false, minBarSpacing: .5, rightOffset: 3 }, crosshair: { mode: 0, horzLine: { labelBackgroundColor: "#3a4680" }, vertLine: { labelBackgroundColor: "#3a4680" } }, localization: { locale: "en-IN" }, handleScroll: { vertTouchDrag: false }, handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true } });
    const ohlc = rows.every(r => r.length > 3) || rows.filter(r => r.length > 3).length > rows.length * .8;
    const main = look.candles && ohlc
      ? c.addSeries(CandlestickSeries, { upColor: UPC, downColor: DNC, borderVisible: false, wickUpColor: UPC, wickDownColor: DNC, priceLineVisible: false })
      : c.addSeries(AreaSeries, { lineColor: "#a9b8ff", topColor: "#a9b8ff38", bottomColor: "#a9b8ff00", lineWidth: 2, priceLineVisible: false });
    main.setData(look.candles && ohlc ? rows.map(r => r.length > 3 ? { time: r[0], open: r[3], high: r[4], low: r[5], close: r[1] } : { time: r[0], open: r[1], high: r[1], low: r[1], close: r[1] }) : rows.map(r => ({ time: r[0], value: r[1] })));
    const line = (vals, color, width = 1, style = 0) => { const s = c.addSeries(LineSeries, { color, lineWidth: width, lineStyle: style, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }); s.setData(rows.map((r, i) => vals[i] == null ? { time: r[0] } : { time: r[0], value: vals[i] })); return s; };
    if (look.ma) { line(calc.a20, MA1); line(calc.a50, MA2); }
    if (look.bands) { line(calc.up, BND, 1, 2); line(calc.lo, BND, 1, 2); }
    if (look.vol) {
      const vol = c.addSeries(HistogramSeries, { priceScaleId: "v", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
      vol.setData(rows.filter(r => r[2] != null).map(r => ({ time: r[0], value: r[2] / 1e7, color: (r.length > 3 ? r[1] >= r[3] : true) ? UPC + "55" : DNC + "55" }))); c.priceScale("v").applyOptions({ scaleMargins: { top: .84, bottom: 0 } });
    }
    let vsLine = null;
    if (bench?.length) {  // the index, started at the share's price where the visible part begins, so both run from one point
      vsLine = c.addSeries(LineSeries, { color: VSC, lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
      const bm = new Map(bench), rebase = () => { const r = c.timeScale().getVisibleLogicalRange(), i = Math.max(0, Math.min(rows.length - 1, Math.ceil(r?.from ?? 0))); let j = i; while (j < rows.length && !bm.has(rows[j][0])) j++; if (j >= rows.length) return; const k = rows[j][1] / bm.get(rows[j][0]); vsLine.setData(rows.filter(x => bm.has(x[0])).map(x => ({ time: x[0], value: bm.get(x[0]) * k }))); };
      rebase(); c.timeScale().subscribeVisibleLogicalRangeChange(rebase); vsLine.bm = bm;
    }
    const days = new Set(rows.map(r => r[0])), marks = [...(spikes || []).filter(x => days.has(x.day)).map(x => ({ time: x.day, position: x.ret > 0 ? "aboveBar" : "belowBar", shape: x.ret > 0 ? "arrowUp" : "arrowDown", color: x.around.length ? "#d8c39a" : "#a6abb5", size: .8 })), ...(actions || []).filter(x => days.has(String(x.at).slice(0, 10))).map(x => ({ time: String(x.at).slice(0, 10), position: "inBar", shape: "circle", color: "#6f9fd8", size: .6 }))].sort((a, b) => a.time < b.time ? -1 : 1);
    createSeriesMarkers(main, marks);
    if (ahead) {  // the likely range, from the last day on
      const at = rows.at(-1)[0], later = n => new Date(new Date(at + "T00:00Z").getTime() + n * 864e5).toISOString().slice(0, 10), base = rows.at(-1)[1];
      [[r => r.range[3], 1], [r => r.mid, 0], [r => r.range[0], 1]].forEach(([f, dash]) => { const s = c.addSeries(LineSeries, { color: "#f2efe9", lineWidth: dash ? 1 : 2, lineStyle: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }); s.setData([{ time: at, value: base }, ...Object.entries(ahead).map(([d, r]) => ({ time: later(+d), value: base * (1 + f(r)) }))]); });
    }
    c.subscribeCrosshairMove(p => { const i = p?.time != null ? calc.at.get(typeof p.time === "string" ? p.time : `${p.time.year}-${String(p.time.month).padStart(2, "0")}-${String(p.time.day).padStart(2, "0")}`) : undefined; setHov(i ?? null); });
    api.current = c;
    return () => { api.current = null; c.remove(); };
  }, [rows, spikes, actions, ahead, look, bench, calc]);
  useEffect(() => { if (!api.current || !rows?.length) return; const n = rows.length, last = new Date(rows.at(-1)[0]), from = span ? rows.findIndex(r => (last - new Date(r[0])) / 864e5 <= span) : 0; api.current.timeScale().setVisibleLogicalRange({ from: Math.max(0, from), to: n + (ahead ? 5 : 0) + 1 }); }, [rows, span, ahead, spikes, look, bench]);
  if (rows && !rows.length) return null;
  const i = hov ?? (rows ? rows.length - 1 : null), r = rows && i != null ? rows[i] : null, prev = r && i > 0 ? rows[i - 1][1] : null, ch = r && prev ? r[1] - prev : null;
  const bm = bench?.length ? new Map(bench) : null, bv = r && bm ? bm.get(r[0]) : null;
  const tog = (k, t) => <button key={k} aria-pressed={look[k]} onClick={() => setLook(l => ({ ...l, [k]: !l[k] }))} className={"rounded-md px-2 py-1 text-[12px] transition " + (look[k] ? "bg-raise font-semibold text-copper" : "text-ink3 hover:text-ink")}>{t}</button>;
  return <div className={big ? "fixed inset-4 z-50 flex flex-col rounded-2xl border border-edge bg-panel p-4 shadow-2xl" : "chart"}>
    <div className="flex flex-wrap items-center justify-between gap-1 px-1 pb-1">
      <span className="flex flex-wrap gap-0.5">{tog("candles", "Candles")}{tog("ma", "Averages 20, 50")}{tog("bands", "Bollinger")}{tog("vol", "Volume")}
        <select value={vs} onChange={e => setVs(e.target.value)} aria-label="Compare with an index" className="rounded-md border border-edge bg-well px-1.5 py-0.5 text-[12px] text-ink2"><option value="">Compare with…</option>{BENCHES.map(b => <option key={b} value={b}>{b}</option>)}</select>
        <button onClick={() => setBig(!big)} className="rounded-md px-2 py-1 text-[12px] text-ink3 transition hover:text-ink">{big ? "Close ✕" : "Full screen ⤢"}</button></span>
      <span className="flex gap-0.5">{[[31, "1M"], [92, "3M"], [183, "6M"], [365, "1Y"], [1830, "5Y"], [0, "All"]].map(([d, t]) => <button key={d} aria-pressed={span === d} onClick={() => setSpan(d)} className={"rounded-md px-2.5 py-1 text-[12px] transition " + (span === d ? "bg-raise font-semibold text-copper" : "text-ink3 hover:text-ink")}>{t}</button>)}</span>
    </div>
    {r && <div className="flex flex-wrap items-baseline gap-x-3 px-1 pb-1 font-mono text-[11.5px]">
      <span className="rounded bg-copper px-1.5 font-semibold text-[#1b1712]">{day(r[0])}</span>
      {r.length > 3 && <><span><span className="dim">O</span> {f2(r[3])}</span><span><span className="dim">H</span> <span style={{ color: UPC }}>{f2(r[4])}</span></span><span><span className="dim">L</span> <span style={{ color: DNC }}>{f2(r[5])}</span></span></>}
      <span><span className="dim">C</span> <b>{f2(r[1])}</b></span>
      {ch != null && <span style={{ color: ch >= 0 ? UPC : DNC }}>{ch >= 0 ? "+" : ""}{f2(ch)} ({(ch / prev * 100).toFixed(2)}%)</span>}
      {r[2] != null && <span><span className="dim">traded</span> ₹{f2(r[2] / 1e7)} cr</span>}
      {look.ma && <><span style={{ color: MA1 }}>avg 20 {f2(calc.a20[i])}</span><span style={{ color: MA2 }}>avg 50 {f2(calc.a50[i])}</span></>}
      {look.bands && <span style={{ color: BND }}>bands {f2(calc.lo[i])} – {f2(calc.up[i])}</span>}
      {bv != null && <span><span className="dim">{vs}</span> {f2(bv)}</span>}
      {hov == null && <span className="dim">point at a day for its numbers; wheel zooms, drag moves</span>}
    </div>}
    <div ref={box} className={big ? "min-h-0 flex-1" : "h-80"} role="img" aria-label="Price chart. The strongest moves are listed under Price moves." />
    <div className="dim flex flex-wrap gap-x-3 px-1 pt-1"><span>Prices adjusted for splits and bonuses; value traded in crore</span><span><span className="text-warn">▲▼</span> strong move with news</span><span>▲▼ without</span><span><span className="text-[#6f9fd8]">●</span> dividend, bonus, split</span>{ahead && <span><span className="text-ink">┄</span> likely range ahead</span>}{bench?.length > 0 && <span><span className="text-white">━</span> {vs}, from the same start</span>}</div>
  </div>;
}

const WAY = { 1: ["up", ArrowUpRight], "-1": ["down", ArrowDownRight], 0: ["unclear", Minus] };
export function Way({ v, children }) { const [, I] = WAY[v]; return <span className="inline-flex items-center gap-1 rounded-md border border-edge bg-raise px-2 py-0.5 text-[12px] whitespace-nowrap"><I size={13} />{children}</span>; }

function Pull({ id }) {
  const [x, set] = useState();
  useEffect(() => { let on = true, timer; const ask = () => get("pull", { id }).then(r => { if (!on) return; set(r); if (r?.left || r?.asking) timer = setTimeout(ask, r.asking ? 2500 : 10000); }).catch(() => {}); ask(); return () => { on = false; clearTimeout(timer); }; }, [id]);
  if (!x || !x.stories) return x ? <Note>{x.left ? x.says : "No story of the last ten days names this company. \"Search for more now\" looks for some."}</Note> : null;
  return <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-3 rounded-[14px] border border-rim bg-panel p-4">
    <div className="flex flex-wrap items-center gap-2"><span className="text-[13px] font-semibold">Is the news moving the price?</span><Way v={x.news}>news {x.news ? (x.news > 0 ? "good" : "bad") : "mixed"}</Way>{x.change != null && <Way v={x.price}><span>price <Pct v={x.change} />, market <Pct v={x.market} /></span></Way>}{x.sure && <span className="dim">certainty {x.sure}</span>}</div>
    <p className="mt-1.5">{tint(x.says)}</p>
    <details className="mt-1"><summary className="dim cursor-pointer">The {x.stories} stories, read by the local model</summary>{x.list.map(s => <Row key={s.id}><p>{s.title}</p><div className="flex flex-wrap items-center gap-x-2"><span className="dim">{s.tells === "event" ? (s.effect > 0 ? "▲ good news" : s.effect < 0 ? "▼ bad news" : "event, effect unclear") : s.tells + ", not counted"}</span><Source at={s.at} source={s.source} link={s.link} /></div></Row>)}</details>
  </motion.div>;
}

export function Ahead({ x }) {
  if (!x) return <Note>The forecast is being made. It takes about two minutes the first time.</Note>;
  if (!x.ahead) return <Note>There is no forecast: this share trades too little, too short a time, or did not trade on {day(x.until)}.</Note>;
  const rows = Object.entries(x.ahead), top = Math.max(...rows.map(([, r]) => r.range[3])), low = Math.min(...rows.map(([, r]) => r.range[0])), at = v => (v - low) / (top - low) * 100, p = v => "₹" + (x.close * (1 + v)).toLocaleString("en-IN", { maximumFractionDigits: x.close > 200 ? 0 : 2 }), h = x.horizons;
  return <>
    <p className="dim mt-1">From ₹{num(x.close)} on {day(x.at)}. The bar is where the price ended in about 8 of 10 past cases; the thick part in half of them. An estimate, not advice.</p>
    {rows.map(([d, r], i) => <motion.div key={d} initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * .05 }} className="border-b border-edge/50 py-2.5">
      <div className="flex items-baseline justify-between gap-2"><b>{d} days</b><span className="tabular-nums">{p(r.mid)} <span className="text-[12px]"><Pct v={r.mid} /></span></span></div>
      <div className="relative my-2 h-3 rounded bg-raise">
        <div className="absolute inset-y-1 rounded-sm bg-copper/40" style={{ left: at(r.range[0]) + "%", width: at(r.range[3]) - at(r.range[0]) + "%" }} />
        <div className="absolute inset-y-0.5 rounded-sm bg-copper" style={{ left: at(r.range[1]) + "%", width: at(r.range[2]) - at(r.range[1]) + "%" }} />
        <div className="absolute -inset-y-0.5 w-px bg-ink3" style={{ left: at(0) + "%" }} title="Today's price" /><div className="absolute -inset-y-0.5 w-0.5 bg-white" style={{ left: at(r.mid) + "%" }} />
      </div>
      <div className="dim flex flex-wrap justify-between gap-x-3"><span>likely {p(r.range[0])} to {p(r.range[3])}</span><span>chance to be higher {(r.up * 100).toFixed(0)}%</span><span>better than {(r.rank * 100).toFixed(0)}% of shares expected</span></div>
    </motion.div>)}
    <H>What it is based on</H><p>{x.ahead[30]?.why.map(([t, up]) => `${t} (${up ? "speaks for it" : "against it"})`).join(", ")}.</p>
    <p className="dim mt-1">In all: prices and trading, results, block and bulk deals, insider trades, filings, and the companies tied to it in the graph. News is shown apart, because it is saved for too short a time to be tested.</p>
    <Tested h={h} />
  </>;
}

export function Tested({ h }) {
  return <><H>How good such forecasts were</H>
    <table className="w-full text-[13px]"><thead><tr className="text-left text-ink3"><th className="py-1 font-normal">Ahead</th><th className="text-right font-normal">Beat the middle?</th><th className="text-right font-normal">Up or down?</th><th className="text-right font-normal">Always the same</th><th className="text-right font-normal">In the range</th></tr></thead>
      <tbody>{Object.entries(h).map(([d, r]) => <tr key={d} className="border-t border-edge/50 tabular-nums"><td className="py-1">{d} days</td>{[r.right_side, r.direction, r.always_same, r.inside].map((v, i) => <td key={i} className="text-right">{(v * 100).toFixed(1)}%</td>)}</tr>)}</tbody></table>
    <p className="dim mt-2">Right guesses on {h[30].years}, each year guessed only from the years before it, companies that no longer exist included. A coin gets 50%. "Always the same" is what one gets by always saying up, or always down: where "Up or down?" is not above it, the forecast does not help there. The range is right far more often than the direction.</p></>;
}

// what each model deployed from the Lab's notebook says of this share today (Nik, 1 Jan 2027)
function Ranks({ ticker }) {
  const [r, setR] = useState(null);
  useEffect(() => { if (ticker) get("nb/ranks", { ticker }).then(setR).catch(() => setR([])); }, [ticker]);
  if (!r?.length) return null;
  return <div className="mt-3 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2"><div className="dim text-[11.5px]">Deployed models, place among the shares they rank (100 is the best)</div>
    {r.map(x => <div key={x.name} className="mt-1.5 flex items-center gap-3 text-[13px]"><span className="w-40 truncate">{x.name}</span><div className="h-1.5 flex-1 rounded-full bg-white/10"><div className="h-full rounded-full bg-copper" style={{ width: x.place + "%" }} /></div><span className="w-8 text-right tabular-nums">{x.place}</span></div>)}
    <div className="dim mt-1 text-[11px]">Month {r[0].month}{r[0].ic != null && ` · tested rank correlation ${Number(r[0].ic).toFixed(3)}`}. A ranking from a tested model, not advice.</div></div>;
}

export function Profile({ id, open, show, ask, home }) {
  const [p, set] = useState(null), [wrong, fail] = useState(null), [live, setLive] = useState(null), [ahead, setAhead] = useState(null), [dig, setDig] = useState(null);
  useEffect(() => {
    let on = true, timer, seen; set(null); fail(null); setLive(null); setAhead(null); setDig(null);
    get("profile", { id }).then(x => { if (!on) return; set(x); if (x.node.kind !== "company") return; try { localStorage.setItem("last", JSON.stringify(x.node.ticker)); } catch { /* private window */ }
      get("forecast", { id }).then(f => on && setAhead(f)).catch(() => {});
      const quote = () => { clearTimeout(timer); let next = 15000; return get("quote", { id }).then(q => { if (on && q) { setLive(q); next = q.open ? 4000 : 60000; } }).catch(() => {}).finally(() => { clearTimeout(timer); if (on) timer = setTimeout(quote, document.hidden ? 60000 : next); }); }; seen = () => { if (!document.hidden) quote(); }; document.addEventListener("visibilitychange", seen); quote();
    }).catch(e => on && fail(e));
    return () => { on = false; clearTimeout(timer); if (seen) document.removeEventListener("visibilitychange", seen); };
  }, [id]);
  if (wrong) return <><h2 className="text-lg font-semibold">That did not work</h2><p>{wrong.message}</p></>;
  if (!p) return <Wait />;
  const n = p.node, a = n.about, f = p.facts || {}, now = f.now, main = ["company", "person", "firm", "project"].includes(n.kind);
  const group = (ks, most = 99) => p.groups.filter(g => ks(g.kind)).slice(0, most).map(g => <div key={g.kind + g.says}><H more={g.count > g.links.length ? `${g.links.length} of ${g.count}` : g.count}>{g.says}</H>{g.links.map(x => <Row key={x.id}>
    <div className="flex items-baseline gap-2"><Icon kind={x.other.kind} /><div className="min-w-0"><button className="name" onClick={() => open(x.other.id)}>{x.other.name}</button> <span className="dim">{[x.label, x.amount ? inr(x.amount) : "", x.times > 1 ? x.times + " entries" : "", x.last ? "last " + day(x.last) : ""].filter(Boolean).join(" · ")}</span></div></div>
    <details><summary className="dim cursor-pointer">Evidence</summary>{(x.facts || []).map((y, i) => <div key={i}>{y.text && <p className="dim">{money(y)}</p>}<Source at={y.at} source={y.source} link={y.link} /></div>)}</details></Row>)}</div>);
  const NEWS = new Set(["mentions", "names", "says", "around", "moved", "action"]), PEOPLE = new Set(["director", "insider", "holds", "auditor"]), CASH = new Set(["loan", "repay", "invest", "guarantee", "funds", "lends", "trade", "pay", "other", "order", "pledge"]);
  const facts = [["sector", "Sector"], ["state", "State"], ["status", "Status"], ["owner", "Owner"], ["due", "Due"], ["source", "Source"], ["category", "Kind"], ["starts", "Began"], ["ends", "Ended"]].filter(([k]) => a[k]);
  const items = [["all", "Overview", () => <>
    {facts.map(([k, t]) => <p key={k} className="dim">{t}: {a[k]}</p>)}{a.cost && <p className="dim">Cost: {inr(a.cost)}</p>}{a.when && <p className="dim">Date: {day(a.when)}</p>}{a.says && <p className="mt-2">{a.says}</p>}
    {web(a.link) && <p className="mt-2"><a href={a.link} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">Open the source</a></p>}
    {p.spelled.length > 1 && <p className="dim mt-1">Also written: {p.spelled.slice(1, 6).join("; ")}</p>}{f.busy && <Note>The market database is busy, so prices and trades are missing for now.</Note>}
    {p.leads.length > 0 && <><H>Patterns worth a look</H>{p.leads.slice(0, 3).map((x, i) => <Lead key={i} x={x} show={show} />)}</>}
    {group(k => !NEWS.has(k) && !["meeting", "filed", "deal", "swap"].includes(k), 14)}
    {p.similar.length > 0 && <><H>In a similar place of the graph</H>{p.similar.map(x => <Row key={x.id}><button className="name" onClick={() => open(x.id)}>{x.name}</button> <span className="dim">{Math.round(x.score * 100)}% alike</span></Row>)}</>}
    {p.missing.length > 0 && <><H>Ties the network would expect</H><p className="dim">A guess from the shape of the graph. No filing here shows these.</p>{p.missing.map(x => <Row key={x.id}><button className="name" onClick={() => open(x.id)}>{x.name}</button>{x.via && <span className="dim"> over {x.via}</span>}</Row>)}</>}
  </>]];
  const tab = (k, t, ks) => { if (p.groups.some(g => ks(g.kind))) items.push([k, t, () => group(ks)]); };
  if (n.kind === "company") items.push(["ahead", "Forecast", () => <Ahead x={ahead} />]);
  tab("people", n.kind === "person" ? "Roles" : "People", k => PEOPLE.has(k)); tab("money", "Money", k => CASH.has(k));
  if (f.trades?.length || f.deals?.length) items.push(["trades", "Trades", () => [["trades", "Insider trades"], ["deals", "Block and bulk deals"]].map(([k, t]) => f[k]?.length > 0 && <div key={k}><H>{t}</H><table className="w-full text-[13px]"><tbody>{f[k].map((x, i) => <tr key={i} className="border-t border-edge/50 align-top"><td className="py-1.5 pr-2 whitespace-nowrap">{day(x.at)}</td><td className="py-1.5 pr-2 wrap-anywhere">{x.who}<div className="dim">{[x.as_, x.mode].filter(Boolean).join(", ")}</div></td><td className="py-1.5 pr-2">{x.side}</td><td className="py-1.5 text-right tabular-nums whitespace-nowrap">{inr(x.value)}</td></tr>)}</tbody></table></div>)]);
  if (p.spikes?.length) items.push(["spikes", "Price moves", () => <><p className="dim mt-1">Days far outside what is usual for this share, with what was published, filed or traded from four days before to two days after. Close in time does not mean it was the cause.</p>{p.spikes.map(x => <Spike key={x.day} x={x} />)}</>]);
  if (f.actions?.length) items.push(["pay", "Dividends", () => f.actions.map((x, i) => <Row key={i}><b>{day(x.at)}</b> {x.subject}</Row>)]);
  if (p.meetings?.length || p.groups.some(g => g.kind === "meeting")) items.push(["met", "Board meetings", () => <>{group(k => k === "meeting")}<H>Dates and attendance</H>{(p.meetings || []).map((m, i) => <Row key={i} className="flex justify-between gap-3"><span>{web(m.link) ? <a href={m.link} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">{day(m.day)}</a> : day(m.day)} <span className="dim">{m.body}{m.quarter && ", results"}</span></span><span className="dim text-right">{m.starts && m.starts + (m.ends ? " to " + m.ends : "")} {m.present != null && `${m.present}${m.total ? " of " + m.total : ""} there`}</span></Row>)}</>]);
  tab("news", "News", k => NEWS.has(k)); tab("filed", "Filings", k => ["filed", "dispute", "rates"].includes(k)); tab("built", "Projects", k => k === "builds");
  if (p.leads.length) items.push(["leads", "Patterns", () => p.leads.map((x, i) => <Lead key={i} x={x} show={show} />)]);
  const more = async () => { setDig("Asking the sources"); try { const x = await (await post("dig", { id })).json(); setDig(x.error || x.wait || `${x.new} new${x.wrong?.length ? ". " + x.wrong.join(". ") : ""}`); if (x.new) setTimeout(() => open(id), 1200); } catch { setDig("No answer"); } };
  const old = live?.updated && Date.now() - new Date(live.updated) > 4 * 864e5;
  return <>
    <div className="dim flex items-center gap-1.5"><Icon kind={n.kind} />{KIND[n.kind]}{n.ticker && " · " + n.ticker}</div>
    <h2 className="mt-1.5 text-[30px] wrap-anywhere">{n.name}</h2>
    {(live?.last != null || now?.close != null) && <div className="mt-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3 border-t border-edge pt-4">
      <div><motion.div key={live?.last ?? now.close} initial={{ opacity: .3 }} animate={{ opacity: 1 }} className="text-[46px] leading-[.95] font-medium tracking-[-.045em] tabular-nums">₹{num(live?.last ?? now.close)}</motion.div>
        <div className="mt-2.5 flex items-baseline gap-2.5">{live?.last != null && !old && live.change_pct != null && <Change v={live.change_pct / 100} />}<span className="dim">{live?.last == null ? day(now.date) : old ? "Last traded " + day(live.updated) : "Live, " + String(live.updated || "").slice(11, 16)}</span></div></div>
      <dl className="space-y-1 text-right">{now?.ret_1y != null && <div><dt className="dim inline">One year </dt><dd className="ml-2 inline text-[17px] font-medium tracking-tight"><Change v={now.ret_1y} /></dd></div>}{now?.market_cap ? <div><dt className="dim inline">Market value </dt><dd className="ml-2 inline text-[17px] font-medium tracking-tight tabular-nums">{inr(now.market_cap)}</dd></div> : null}</dl>
    </div>}
    <div className="mt-4 flex flex-wrap gap-2"><button className="btn" onClick={() => open(id)}><Crosshair size={14} />Centre</button>{main && <button className="btn" onClick={more} disabled={!!dig}><Search size={14} />{dig || "Search for more now"}</button>}{main && <button className="btn" onClick={() => ask(`What is the connection between ${n.ticker || n.name} and `, false)}><Link2 size={14} />Connect with</button>}</div>
    {n.kind === "company" && <div className="mt-2 flex flex-wrap gap-1.5">{[`Why did ${n.ticker} move?`, `Is ${n.ticker} undervalued?`, `Where will ${n.ticker} be in 30 days?`].map(q => <button key={q} onClick={() => ask(q, true)} className="rounded-md border border-edge px-2.5 py-1 text-[12px] text-ink2 transition hover:border-copper hover:text-ink">{q}</button>)}</div>}
    {n.kind === "company" && <><Chart id={id} spikes={p.spikes} actions={f.actions} ahead={ahead?.ahead} /><Ranks ticker={n.ticker} /><Pull id={id} /></>}
    {now && <div className="mt-4">{[["P/E", now.pe > 0 && now.pe.toFixed(1)], ["Promoters hold", now.promoter_pct != null && now.promoter_pct.toFixed(1) + "%"], ["Sales, 12 months", inr(now.revenue_12m)], ["Profit, 12 months", now.net_profit_12m != null && <Gain v={now.net_profit_12m}>{inr(now.net_profit_12m)}</Gain>]].filter(x => x[1]).map(([k, v], i) => <motion.div key={k} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * .03 }} className="flex items-baseline justify-between gap-3 border-t border-edge py-2.5"><span className="text-[13px] text-ink3">{k}</span><b className="text-[17px] font-medium tracking-tight tabular-nums">{v}</b></motion.div>)}</div>}
    <Tabs key={id} id={id} items={items} />
  </>;
}
