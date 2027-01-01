import { useEffect, useMemo, useRef, useState } from "react";
import { LineSeries, createChart } from "lightweight-charts";
import { Dices, FolderOpen, Play, Plus, Save, Square } from "lucide-react";
import { Change, H, Note, Wait, day, get, num, post, Pct } from "./bits.jsx";
import { Editor } from "./editor.jsx";
import { Model } from "./model.jsx";
import { Notebook } from "./notebook.jsx";

const LANGS = [["python", "Python"], ["c", "C"], ["cpp", "C++"], ["rust", "Rust"]], MINE = "#d08454", ALL = "#4a86c5", LUCK = "#b0609c", SENSEX = "#a6abb5";
const EVERY = [[1, "every day"], [5, "every week"], [10, "every 2 weeks"], [21, "every month"], [42, "every 2 months"], [63, "every 3 months"], [105, "every 5 months"]];
const kept = (k, d) => { try { return { ...d, ...JSON.parse(localStorage.getItem(k)) }; } catch { return d; } }, keep = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } };
const pct = (v, n = 1) => <Pct v={v} n={n} />, part = v => v == null ? "–" : Math.round(v * 100) + "%", two = v => v == null ? "–" : v.toFixed(2);
const field = "field";
const Label = ({ t, children, more }) => <label className="block text-[13px] text-ink2">{t}<div className="mt-1 text-ink">{children}</div>{more && <span className="dim">{more}</span>}</label>;
const Tabs = ({ list, now, set }) => <div className="flex flex-wrap" role="tablist">{list.map(([k, t]) => <button key={k} role="tab" aria-selected={now === k} onClick={() => set(k)} className={"tab " + (now === k ? "tab-on" : "")}>{t}{now === k && <span className="tab-line" />}</button>)}</div>;
const Key = ({ c, dash, children }) => <span className="inline-flex items-center gap-1.5"><svg width="18" height="6" aria-hidden="true"><line x1="0" y1="3" x2="18" y2="3" stroke={c} strokeWidth="2.5" strokeDasharray={dash ? "4 3" : undefined} /></svg>{children}</span>;

function Value({ x }) {
  const box = useRef(), [at, set] = useState(null);
  useEffect(() => {
    const c = createChart(box.current, { autoSize: true, layout: { background: { color: "transparent" }, textColor: "#a6abb5", fontFamily: "Archivo, Segoe UI, sans-serif", fontSize: 11 }, grid: { vertLines: { visible: false }, horzLines: { color: "#ffffff12" } }, rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false, minBarSpacing: .05 }, localization: { locale: "en-IN", priceFormatter: v => v.toFixed(0) } });
    const add = (i, color, o = {}) => { const s = c.addSeries(LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, ...o }); s.setData(x.line.filter(r => r[i] != null).map(r => ({ time: r[0], value: r[i] * 100 }))); };
    add(4, LUCK, { lineWidth: 1, lineStyle: 2 }); add(5, LUCK, { lineWidth: 1, lineStyle: 2 }); add(3, SENSEX); add(2, ALL); add(1, MINE);
    c.timeScale().fitContent(); const by = new Map(x.line.map(r => [r[0], r]));
    c.subscribeCrosshairMove(p => set(p.time ? by.get(p.time) : null));
    return () => c.remove();
  }, [x]);
  const r = at || x.line.at(-1), v = i => r[i] == null ? "" : " " + num(Math.round(r[i] * 100));
  return <div className="chart"><div className="dim px-1">What ₹100 became, on {day(r[0])}</div>
    <div ref={box} className="h-64" role="img" aria-label="Value of the money over time. The figures are in the tables below." />
    <div className="flex flex-wrap gap-x-4 gap-y-1 px-1 pt-1 text-[12px] text-ink2"><Key c={MINE}>Your predictor{v(1)}</Key><Key c={ALL}>All shares equally{v(2)}</Key>{x.sensex && <Key c={SENSEX}>Sensex{v(3)}</Key>}<Key c={LUCK} dash>9 of 10 random choices{v(4)} to{v(5)}</Key></div></div>;
}

const Table = ({ head, rows }) => <table className="mt-1 w-full text-[13px] tabular-nums"><thead><tr className="dim border-b border-edge">{head.map((h, i) => <th key={i} className={"py-1 font-normal " + (i ? "text-right" : "text-left")}>{h}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i} className="border-b border-edge/50">{r.map((c, j) => <td key={j} className={"py-1.5 " + (j ? "pl-2 text-right" : "text-ink2")}>{c}</td>)}</tr>)}</tbody></table>;

function Result({ x }) {
  const L = x.luck, s = x.said, S = x.settings, better = Math.round(L.better * 100);
  const word = L.better >= .95 ? "better than almost every random choice of the same shares" : L.better >= .8 ? "better than most random choices, but luck can still explain it" : L.better > .2 ? "no better than choosing at random" : "worse than most random choices";
  const three = f => [f(x.mine), f(x.all), x.sensex && f(x.sensex)].filter(v => v !== null && v !== undefined);
  return <>
    <div className="grid gap-3 xl:grid-cols-[auto_1fr]"><div className="pr-5"><div className="dim">Your predictor, after costs</div><div className="mt-2 text-[56px] leading-[.95] font-medium tracking-[-.05em] tabular-nums">{pct(x.mine.total, 0)}</div><div className="dim mt-2">{day(x.line[0][0])} to {day(x.line.at(-1)[0])}</div></div><div className="self-center text-[13px] text-ink2">This was {word}: it beat {better} of 100 portfolios drawn by chance. All shares equally, before costs: {pct(x.all.total, 0)}.{L.better >= .8 && s.ic != null && (s.ic_sure == null || s.ic_sure < 2) && " But the ranking of the shares was no better than chance, so a few lucky shares may have made the result."}</div></div>
    {x.missing.length > 0 && <Note>No prices for {x.missing.join(", ")}.</Note>}
    {!s.asked && <Note>The predictor gave no opinion on any share, so nothing was bought. Some data starts late: the profit of four quarters is mostly known from 2026 on.</Note>}
    <Value x={x} />
    <H>Figures</H><Table head={["", "Your predictor", "All shares", ...(x.sensex ? ["Sensex"] : [])]} rows={[["A year", ...three(a => pct(a.year))], ["Swings a year", ...three(a => part(a.swing))], ["Return for the risk (Sharpe)", ...three(a => two(a.sharpe))], ["Deepest fall", ...three(a => pct(a.fall, 0))]]} />
    <p className="dim mt-1.5">{x.decisions} decisions, {x.held.toFixed(1)} of {x.places} places filled on average. {x.turned.toFixed(1)} times the money was traded each year; costs took {part(x.paid)} in all.{x.stuck > 0 && ` ${x.stuck} times a held share stopped trading; it was sold at its last price, which is often too kind.`}</p>
    <H>Were the predictions right?</H><Table head={["", ""]} rows={[["Up or down was right", part(s.direction)], ["Saying “up” every time would have been right", part(s.up)], ["Better or worse than the middle share was right", part(s.side)], ["Rank correlation with what came", s.ic == null ? "–" : (s.ic > 0 ? "+" : "") + s.ic.toFixed(3)], ["Predictions tested", num(s.tested)]]} />
    {s.ic != null && <p className="dim mt-1.5">Rank correlation: 0 is chance, 0.03 to 0.05 is already good.{s.ic_sure != null && Math.abs(s.ic_sure) < 2 ? " Here it cannot be told apart from chance." : ""}</p>}
    {s.groups && <><H more="change until the next decision, against the middle share">From the lowest to the highest predictions</H><div className="grid grid-cols-5 gap-1.5 text-center text-[12px]">{s.groups.map((g, i) => { const m = Math.max(...s.groups.map(Math.abs), 1e-6); return <div key={i}><div className="relative h-20">{<div className="absolute inset-x-2 rounded" style={{ background: g >= 0 ? "var(--color-up)" : "var(--color-down)", height: Math.abs(g) / m * 50 + "%", [g >= 0 ? "bottom" : "top"]: "50%" }} />}<div className="absolute inset-x-0 top-1/2 border-t border-edge" /></div>{pct(g, 2)}<div className="dim">{["lowest", "", "middle", "", "highest"][i]}</div></div>; })}</div></>}
    {x.last && <><H more={"since " + day(x.last.from)}>The last third alone</H><p className="text-[13px] text-ink2">{pct(x.last.mine.total)} against {pct(x.last.all.total)} for all shares; better than {Math.round(x.last.better * 100)} of 100 random choices. Tune the code on the time before and trust this part more.</p></>}
    <H>Year by year</H><Table head={["", "Your predictor", "All shares", "Sensex"]} rows={x.years.map(y => [y.year, <Change v={y.mine} />, <Change v={y.all} />, y.sensex == null ? "–" : <Change v={y.sensex} />])} />
    {x.now.length > 0 && <><H more={"on " + day(x.now_on)}>Its choice at the last decision</H><div className="flex flex-wrap gap-1.5">{x.now.map(([t, p]) => <span key={t} title={x.names[t]} className="rounded-md bg-raise px-2 py-0.5 text-[12px]">{t} <span className="text-ink3">{pct(p)}</span></span>)}</div></>}
    {x.printed && <><H>What the code printed</H><pre className="max-h-48 overflow-auto rounded-lg bg-raise p-3 text-[12px] whitespace-pre-wrap">{x.printed}</pre></>}
    <p className="dim mt-4">{num(x.asked)} predictions in {LANGS.find(l => l[0] === S.lang)[1]} took {x.took} s. Bought at the first price after each decision, {(S.cost * 100).toFixed(2)}% cost for each purchase and sale. Taxes and the effect of your own orders are left out. This is test number {x.tries}: the more versions you try, the more likely one looks good by luck. A past result does not say what comes next.</p>
  </>;
}

function Fan({ x }) {
  const [at, set] = useState(null), W = 640, HH = 260, n = x.fan[0].length - 1, all = [...x.fan[0], ...x.fan[4]], lo = Math.min(...all), hi = Math.max(...all), X = i => 8 + i / n * (W - 78), Y = v => HH - 20 - (v - lo) / (hi - lo || 1) * (HH - 32), line = a => a.map((v, i) => (i ? "L" : "M") + X(i).toFixed(1) + " " + Y(v).toFixed(1)).join(""), area = (a, b) => line(a) + b.map((_, i) => "L" + X(n - i).toFixed(1) + " " + Y(b[n - i]).toFixed(1)).join("") + "Z", f = v => v.toLocaleString("en-IN", { maximumFractionDigits: v < 100 ? 2 : 0 }), i = at ?? n;
  return <div className="chart"><div className="dim px-1">After {i} trading days: 9 of 10 paths between {f(x.fan[0][i])} and {f(x.fan[4][i])}, the middle one at {f(x.fan[2][i])}</div>
    <svg viewBox={`0 0 ${W} ${HH}`} className="w-full" role="img" aria-label="Simulated paths. The figures are in the table below." onPointerMove={e => { const b = e.currentTarget.getBoundingClientRect(); set(Math.max(0, Math.min(n, Math.round(((e.clientX - b.left) / b.width * W - 8) / (W - 78) * n)))); }} onPointerLeave={() => set(null)}>
      <path d={area(x.fan[0], x.fan[4])} fill={MINE} opacity=".14" /><path d={area(x.fan[1], x.fan[3])} fill={MINE} opacity=".22" />
      {x.some.map((p, k) => <path key={k} d={line(p)} fill="none" stroke="#ccd0d8" strokeWidth=".7" opacity=".35" />)}
      <path d={line(x.fan[2])} fill="none" stroke={MINE} strokeWidth="2" /><line x1={X(0)} x2={X(n)} y1={Y(x.start)} y2={Y(x.start)} stroke="#a6abb5" strokeDasharray="3 4" />
      {[0, 2, 4].map(k => <text key={k} x={X(n) + 6} y={Y(x.fan[k][n]) + 4} fill="#ccd0d8" fontSize="12">{f(x.fan[k][n])}</text>)}
      {at != null && <line x1={X(at)} x2={X(at)} y1="6" y2={HH - 20} stroke="#f2efe9" strokeWidth="1" opacity=".5" />}
    </svg></div>;
}

function Simulate({ tested }) {
  const [q, setQ] = useState(() => kept("simulation", { what: "share", ticker: "RELIANCE", days: 90, many: 5000, how: "past", past: 1100, drift: "", wild: 1, shock: 0, target: "", stop: "" })), [x, set] = useState(null), [wrong, setWrong] = useState(""), [busy, setBusy] = useState(false);
  const put = (k, v) => setQ(o => { const n = { ...o, [k]: v }; keep("simulation", n); return n; }), box = (k, o = {}) => <input type="number" step="any" className={field} value={q[k]} onChange={e => put(k, e.target.value)} {...o} />;
  const go = async e => { e?.preventDefault(); setBusy(true); setWrong(""); try { const r = await post("simulate", { ...q, seed: Math.floor(Math.random() * 1e9), what: q.what === "test" && tested ? "test" : "share", drift: q.drift === "" ? null : q.drift }), y = await r.json(); if (r.ok) set(y); else throw new Error(y.error); } catch (err) { setWrong(err.message); } setBusy(false); };
  return <form onSubmit={go}>
    <p className="text-[13px] text-ink2">Draws thousands of possible futures from past days. It shows how far the price can go, not where it will go.</p>
    <div className="mt-3 grid grid-cols-2 gap-3 xl:grid-cols-3">
      <Label t="Simulate"><select className={field} value={tested ? q.what : "share"} onChange={e => put("what", e.target.value)}><option value="share">a share</option><option value="test" disabled={!tested}>my tested predictor</option></select></Label>
      {(q.what === "share" || !tested) && <><Label t="Share"><input className={field} value={q.ticker} onChange={e => put("ticker", e.target.value.toUpperCase())} spellCheck={false} /></Label><Label t="Learn from the last"><select className={field} value={q.past} onChange={e => put("past", +e.target.value)}><option value={366}>1 year</option><option value={1100}>3 years</option><option value={1830}>5 years</option><option value={3650}>10 years</option></select></Label></>}
      <Label t="Trading days ahead">{box("days", { min: 5, max: 1250 })}</Label>
      <Label t="How"><select className={field} value={q.how} onChange={e => put("how", e.target.value)}><option value="past">Pieces of the real past</option><option value="walk">Random walk</option></select></Label>
      <Label t="Drift a year, %" more="Empty: that of the past">{box("drift")}</Label>
      <Label t="Swings, times the usual">{box("wild", { min: .1, max: 5 })}</Label>
      <Label t="Shock on day one, %">{box("shock")}</Label>
      <Label t="Reaches the price of">{box("target", { placeholder: "optional" })}</Label>
      <Label t="Falls to the price of">{box("stop", { placeholder: "optional" })}</Label>
      <Label t="Paths">{box("many", { min: 100, max: 20000 })}</Label>
    </div>
    <button className="btn main-btn mt-3" disabled={busy}><Dices size={15} />{busy ? "Drawing" : "Simulate"}</button>
    {wrong && <Note>{wrong}</Note>}
    {x && <><h3 className="mt-5 text-lg font-semibold">{x.name}</h3><div className="dim">{num(x.many)} paths from {num(x.from)} past days{x.last && `; starts at ${num(x.start)} on ${day(x.last)}`}</div><Fan x={x} />
      <Table head={["", ""]} rows={[["Ends higher than it starts", part(x.up)], ["Nine of ten end between", `${num(Math.round(x.ends[0]))} and ${num(Math.round(x.ends[4]))}`], ["The middle end", num(Math.round(x.ends[2]))], ["Deepest fall on the way, in the middle case", pct(x.fall, 0)], ...(x.target != null ? [["Reaches " + num(+q.target) + " on some evening", part(x.target)]] : []), ...(x.stop != null ? [["Touches " + num(+q.stop) + " on some evening", part(x.stop)]] : []), ...(x.first ? [["Reaches the upper price before the lower", part(x.first[0])]] : [])]} />
      <p className="dim mt-2">The drift matters most and is the least certain. With an empty field, a share that rose in the past goes on rising here.</p></>}
  </form>;
}

function Predictor() {
  const [s, setS] = useState(null), [wrong, setWrong] = useState(""), [q, setQ] = useState(() => kept("lab", { lang: "python", code: "", name: "", start: "", end: "", which: "top", tickers: "", top: 200, every: 21, places: 20, least: 0, cost: .15, fields: [] })), [step, setStep] = useState(null), [x, setX] = useState(null), [bad, setBad] = useState(null), [tab, setTab] = useState("result"), [runs, setRuns] = useState([]), [files, setFiles] = useState([]), [said, setSaid] = useState(""), stop = useRef(), insert = useRef();
  const put = o => setQ(b => { const n = { ...b, ...o }; keep("lab", n); return n; });
  useEffect(() => { get("lab").then(r => { setS(r); setRuns(r.runs); setFiles(r.files); setQ(b => ({ ...b, code: b.code || r.examples[0].code[b.lang], name: b.name || r.examples[0].name, start: b.start || "2019-01-01", end: r.last })); }).catch(e => setWrong(e.message)); }, []);
  const used = useMemo(() => new Set([...(q.code.replace(/\/\*[\s\S]*?\*\/|\/\/.*|#.*/g, "").matchAll(/\bd(?:\.|->)(\w+)/g))].map(m => m[1])), [q.code]);
  if (wrong) return <Note>{wrong}</Note>;
  if (!s) return <div className="p-6"><Wait /></div>;
  const example = s.examples.find(e => Object.values(e.code).includes(q.code));
  const language = l => put({ lang: l, ...(example ? { code: example.code[l] } : {}) });
  const go = async () => {
    if (stop.current) return;
    const c = stop.current = new AbortController(); setBad(null); setStep("Starting"); setTab("result");
    try {
      const r = await post("test", { ...q, tickers: q.which === "own" ? q.tickers : "" }, c.signal); if (!r.ok) throw new Error((await r.json()).error);
      const read = r.body.pipeThrough(new TextDecoderStream()).getReader(); let rest = "";
      for (;;) { const { done, value } = await read.read(); if (done) break; rest += value; const lines = rest.split("\n"); rest = lines.pop(); for (const l of lines) { const y = JSON.parse(l); if (y.step) setStep(y.step); else if (y.done) { setX(y.done); setRuns(y.done.runs); } else if (y.wrong) setBad({ code: y.wrong }); else if (y.error) setBad({ text: y.error }); } }
    } catch (e) { if (e.name !== "AbortError") setBad({ text: e.message }); }
    stop.current = null; setStep(null);
  };
  const store = async () => { const end = "." + s.ends[q.lang], base = prompt("Save as", (q.name || "my predictor").replace(/\.(py|c|cpp|rs)$/, "")); if (!base) return; const r = await post("save", { name: base.trim() + end, code: q.code }), y = await r.json(); if (r.ok) { setFiles(f => [...new Set([...f, y.name])].sort()); put({ name: y.name }); setSaid("Saved in " + y.path); } else setSaid(y.error); };
  const load = async v => { if (v.startsWith("e:")) { const e = s.examples.find(e => e.key === v.slice(2)); put({ code: e.code[q.lang], name: e.name }); } else { const y = await get("file", { name: v.slice(2) }); put({ code: y.code, name: y.name, lang: Object.entries(s.ends).find(([, e]) => y.name.endsWith("." + e))[0] }); } setSaid(""); };
  const at = { python: "[-1]", c: "[d->n - 1]", cpp: "[d.n - 1]", rust: "[d.n - 1]" }[q.lang], groups = [...new Set(s.fields.map(f => f.group))];
  return <div className="grid h-full overflow-auto lg:grid-cols-[290px_minmax(0,1fr)_minmax(0,1fr)] lg:overflow-hidden">
    <section aria-label="Data and settings" className="space-y-3 border-edge p-5 lg:overflow-auto lg:border-r">
      <h2 className="text-[17px]">Data</h2>
      <Label t="Shares"><select className={field} value={q.which} onChange={e => put({ which: e.target.value })}><option value="top">The most traded of each day</option><option value="own">My own list</option></select></Label>
      {q.which === "own" ? <Label t="Tickers"><textarea rows={3} className={field} value={q.tickers} onChange={e => put({ tickers: e.target.value.toUpperCase() })} placeholder="RELIANCE, TCS, INFY" spellCheck={false} /></Label> : <Label t="How many"><select className={field} value={q.top} onChange={e => put({ top: +e.target.value })}>{[50, 100, 200, 500].map(n => <option key={n}>{n}</option>)}</select></Label>}
      <div className="grid grid-cols-2 gap-2"><Label t="From"><input type="date" className={field} min={s.first} max={s.last} value={q.start} onChange={e => put({ start: e.target.value })} /></Label><Label t="To"><input type="date" className={field} min={s.first} max={s.last} value={q.end} onChange={e => put({ end: e.target.value })} /></Label></div>
      <div><div className="text-[13px] text-ink2">What the code can see</div><p className="dim">Tick to load it. + writes it into the code.</p>
        {groups.map(g => <div key={g} className="mt-2"><div className="dim">{g}</div>{s.fields.filter(f => f.group === g).map(f => { const on = f.always || used.has(f.name) || q.fields.includes(f.name); return <div key={f.name} className="flex items-center gap-2 py-0.5" title={f.says}><label className="flex min-w-0 flex-1 items-center gap-2"><input type="checkbox" className="accent-copper" checked={on} disabled={f.always || used.has(f.name)} onChange={e => put({ fields: e.target.checked ? [...q.fields, f.name] : q.fields.filter(n => n !== f.name) })} /><code className={used.has(f.name) ? "text-copper" : "text-ink2"}>{f.name}</code></label><button onClick={() => insert.current(`d${q.lang === "c" ? "->" : "."}${f.name}${at}`)} aria-label={"Write " + f.name + " into the code"} className="rounded p-1 text-ink3 hover:bg-raise hover:text-ink"><Plus size={13} /></button></div>; })}</div>)}</div>
      <h2 className="border-t border-edge pt-4 text-[17px]">Trading</h2>
      <Label t="Decide"><select className={field} value={q.every} onChange={e => put({ every: +e.target.value })}>{EVERY.map(([n, t]) => <option key={n} value={n}>{t}</option>)}</select></Label>
      <div className="grid grid-cols-2 gap-2"><Label t="Hold at most"><input type="number" min={1} max={200} className={field} value={q.places} onChange={e => put({ places: e.target.value })} /></Label><Label t="Cost a trade, %"><input type="number" step=".05" min={0} max={5} className={field} value={q.cost} onChange={e => put({ cost: e.target.value })} /></Label></div>
      <Label t="Buy only if it predicts more than, %"><input type="number" step=".5" className={field} value={q.least} onChange={e => put({ least: e.target.value })} /></Label>
    </section>
    <section aria-label="Code" className="flex min-h-[60vh] min-w-0 flex-col overflow-hidden border-edge bg-[#0a0f24] lg:border-r lg:min-h-0">
      <div className="flex flex-wrap items-center gap-2 border-b border-edge bg-panel px-4 py-2"><Tabs list={LANGS} now={q.lang} set={language} />
        <div className="ml-auto flex items-center gap-2"><label className="relative"><FolderOpen size={14} className="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 text-ink3" /><select aria-label="Open a predictor" value="" onChange={e => load(e.target.value).catch(e => setSaid(e.message))} className="btn w-28 pl-7"><option value="" disabled>Open</option><optgroup label="Examples">{s.examples.map(e => <option key={e.key} value={"e:" + e.key}>{e.name}</option>)}</optgroup>{files.length > 0 && <optgroup label="Saved">{files.map(f => <option key={f} value={"f:" + f}>{f}</option>)}</optgroup>}</select></label>
          <button className="btn" onClick={store}><Save size={14} />Save</button>{step ? <button className="btn border-copper font-semibold text-copper" onClick={() => stop.current?.abort()}><Square size={13} />Stop</button> : <button className="btn main-btn" onClick={go} disabled={!s.ready[q.lang]}><Play size={14} />Run backtest</button>}</div></div>
      <div className="dim flex justify-between gap-3 px-4 py-2"><span className="truncate">{said || q.name}{!s.ready[q.lang] && " · The compiler for this language is not on this PC"}</span><span className="whitespace-nowrap">Ctrl Enter runs it</span></div>
      <div className="min-h-0 flex-1"><Editor code={q.code} lang={q.lang} fields={s.fields} change={code => put({ code })} run={go} api={insert} /></div>
      <p className="dim border-t border-edge bg-panel px-4 py-2.5">The code runs on this PC with your rights, like any program you start. Run only code you trust.</p>
    </section>
    <section aria-label="Results" className="min-w-0 p-5 pt-3 lg:overflow-auto">
      <Tabs list={[["result", "Backtest"], ["simulate", "Simulation"], ["runs", "Earlier tests"]]} now={tab} set={setTab} />
      <div className="mt-4">
        <div hidden={tab !== "simulate"}><Simulate tested={!!x} /></div>
        {tab === "result" && <>{step && <div role="status" className="mb-4 flex items-center gap-2.5 text-ink2"><span className="size-2.5 animate-ping rounded-full bg-copper" />{step}</div>}
          {bad && <div role="alert" className="mb-4"><div className="font-semibold">{bad.code ? "The code did not run" : bad.text}</div>{bad.code && <pre className="mt-2 max-h-96 overflow-auto rounded-[9px] border border-rim bg-panel p-4 text-[12px] whitespace-pre-wrap">{bad.code}</pre>}</div>}
          {x ? <div className={step ? "opacity-40 transition" : "transition"}><Result x={x} /></div> : !step && !bad && <><h2 className="text-[27px]">Test a predictor on the past</h2><p className="mt-2 max-w-prose text-ink2">Your code gets one share at a time with everything known on that evening, and returns the change it expects. The Lab buys the shares with the highest predictions the next morning, and compares the result with all shares, the Sensex and choices made at random.</p><p className="mt-2 text-ink2">Four examples are under Open, each in all four languages. Press Run backtest to try the one shown.</p></>}</>}
        {tab === "runs" && (runs.length ? <div className="overflow-auto"><Table head={["Test", "Decides", "A year", "All shares", "Beats luck"]} rows={runs.map(r => [<><div className="text-ink">{r.name || "Unnamed"}</div><div className="dim">{LANGS.find(l => l[0] === r.lang)?.[1]} · {day(r.start)} to {day(r.end)} · {r.tickers.length ? r.tickers.slice(0, 3).join(", ") + (r.tickers.length > 3 ? " and more" : "") : "top " + r.top}</div></>, EVERY.find(e => e[0] === r.every)?.[1] || r.every + " days", pct(r.year), pct(r.all), part(r.better)])} /></div> : <p className="dim">No tests yet.</p>)}
      </div>
    </section>
  </div>;
}

export function Lab() {
  const [mode, setMode] = useState(() => localStorage.getItem("labMode") || "notebook");
  const set = m => { setMode(m); localStorage.setItem("labMode", m); };
  const [seen, setSeen] = useState({ [mode]: true }); useEffect(() => setSeen(o => ({ ...o, [mode]: true })), [mode]);  // a running test goes on when you switch
  return <div className="flex h-full flex-col">
    <div className="flex items-center gap-1 border-b border-edge px-4 py-2" role="tablist" aria-label="Lab">
      {[["notebook", "Notebook: GNN and AI models"], ["model", "Whole model"], ["predictor", "Test a predictor"]].map(([k, t]) => <button key={k} role="tab" aria-selected={mode === k} onClick={() => set(k)} className={"rounded-full px-3.5 py-1.5 text-[13px] transition " + (mode === k ? "bg-white/10 text-ink" : "text-ink3 hover:text-ink")}>{t}</button>)}
    </div>
    <div className="relative min-h-0 flex-1">
      {seen.notebook && <div hidden={mode !== "notebook"} className="h-full"><Notebook /></div>}
      {seen.model && <div hidden={mode !== "model"} className="h-full"><Model /></div>}
      {seen.predictor && <div hidden={mode !== "predictor"} className="h-full"><Predictor /></div>}
    </div>
  </div>;
}
