import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight, Database, FolderOpen, Play, RotateCcw, Save, Search, Square, Table2, Trash2 } from "lucide-react";
import { Pct, Wait, Note, get, post, num } from "./bits.jsx";
import { Editor } from "./editor.jsx";
import { Curve } from "./desk.jsx";

const keptCode = () => { try { return JSON.parse(localStorage.getItem("model") || "null"); } catch { return null; } };
const part = v => v == null ? "–" : Math.round(v * 100) + "%";
const LANGS = [["python", "Python"], ["c", "C"], ["cpp", "C++"], ["rust", "Rust"]];
const END = { python: "py", c: "c", cpp: "cpp", rust: "rs" };
const SAYS = Object.fromEntries(LANGS);

function Tables({ list, put }) {
  const [q, setQ] = useState(""), [open, setOpen] = useState({});
  const shown = useMemo(() => { const w = q.trim().toLowerCase(); return !w ? list : list.filter(t => t.name.includes(w) || t.columns.some(c => c[0].toLowerCase().includes(w))); }, [q, list]);
  return <aside aria-label="Tables" className="flex min-h-0 flex-col border-edge lg:border-r">
    <div className="border-b border-edge p-4"><div className="flex items-center gap-2 text-[15px] font-semibold text-ink"><Database size={15} className="text-copper" />Tables</div>
      <p className="dim mt-1">{list.length} tables of delta's database. Click a name to put it in the code; hd.sql reads it from memory.</p>
      <label className="relative mt-3 block"><Search size={13} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-ink3" /><input className="field w-full pl-8" placeholder="Find a table or column" value={q} onChange={e => setQ(e.target.value)} /></label></div>
    <div className="min-h-0 flex-1 overflow-auto px-2 py-2">{shown.map(t => { const on = open[t.name] || q.trim().length > 1; return <div key={t.name} className="mb-0.5">
      <div className="group flex items-center gap-1 rounded-lg px-1.5 py-1 hover:bg-white/[0.04]">
        <button aria-expanded={on} aria-label={(on ? "Close " : "Open ") + t.name} onClick={() => setOpen(o => ({ ...o, [t.name]: !o[t.name] }))} className="rounded p-0.5 text-ink3 hover:text-ink"><ChevronRight size={13} className={"transition " + (on ? "rotate-90" : "")} /></button>
        <Table2 size={13} className="shrink-0 text-ink3" /><button onClick={() => put(t.name)} className="min-w-0 truncate text-left font-mono text-[12.5px] text-ink hover:text-copper" title={"Put " + t.name + " in the code"}>{t.name}</button>
        <span className="ml-auto shrink-0 text-[10.5px] text-ink3 tabular-nums">{t.view ? "view" : t.rows != null ? num(t.rows) : ""}</span></div>
      {on && <div className="mb-1 ml-7 border-l border-white/10 pl-2">{t.columns.filter(c => !q.trim() || t.name.includes(q.trim().toLowerCase()) || c[0].toLowerCase().includes(q.trim().toLowerCase())).map(([c, k]) =>
        <button key={c} onClick={() => put(c)} title={"Put " + c + " in the code"} className="flex w-full items-baseline gap-2 rounded px-1.5 py-0.5 text-left hover:bg-white/[0.04]"><span className="truncate font-mono text-[12px] text-ink2 hover:text-copper">{c}</span><span className="ml-auto shrink-0 text-[10px] text-ink3 uppercase">{k.replace(/\(.*\)/, "").toLowerCase()}</span></button>)}</div>}
    </div>; })}</div>
  </aside>;
}

function Stat({ t, children }) { return <div className="rounded-2xl border border-white/10 bg-white/[0.03] px-4 py-3"><div className="text-[11.5px] text-ink3">{t}</div><div className="mt-0.5 text-[20px] font-semibold tabular-nums">{children}</div></div>; }

// The user's portfolios beside what the model says today: each share's place among the ones it ranked.
function Mine({ today, on, picks }) {
  const [p, setP] = useState(null);
  useEffect(() => { get("folio/holdings").then(r => setP(r.portfolios)).catch(() => setP({})); }, []);
  if (!today || !p || !Object.keys(p).length) return null;
  const top = new Set(picks || []), word = r => r == null ? "not ranked" : r >= .8 ? "top fifth" : r >= .6 ? "above middle" : r >= .4 ? "middle" : r >= .2 ? "below middle" : "bottom fifth";
  return <div><h3 className="text-[14px] font-semibold">Your portfolios, as it sees them today</h3><p className="dim mt-0.5">Each share's place among the {num(Object.keys(today).length)} it ranked on {on}: 100 is its first choice. A share it did not rank was outside the most traded, or short of history.</p>
    <div className="mt-3 grid gap-3">{Object.entries(p).map(([name, ts]) => { const known = ts.filter(t => today[t] != null), avg = known.length ? known.reduce((a, t) => a + today[t], 0) / known.length : null;
      return <div key={name} className="rounded-2xl border border-white/10 bg-white/[0.03] p-3.5"><div className="flex items-baseline gap-2"><span className="font-semibold text-ink">{name}</span><span className="dim">{ts.length} {ts.length === 1 ? "share" : "shares"}{avg != null && ` · average place ${Math.round(avg * 100)}`}</span></div>
        <div className="mt-2 grid gap-1">{ts.map(t => { const r = today[t]; return <div key={t} className="flex items-center gap-3 text-[13px]"><span className="w-28 truncate font-mono">{t}</span><span className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">{r != null && <span className={"absolute inset-y-0 left-0 rounded-full " + (r >= .6 ? "bg-up/70" : r >= .4 ? "bg-white/30" : "bg-down/70")} style={{ width: `${Math.max(3, r * 100)}%` }} />}</span><span className="w-10 text-right tabular-nums">{r != null ? Math.round(r * 100) : "–"}</span><span className="dim w-28">{top.has(t) ? "among its picks" : word(r)}</span></div>; })}</div></div>; })}</div></div>;
}

function Result({ x }) {
  const inputs = Object.entries(x.inputs || {}).sort((a, b) => b[1] - a[1]), most = Math.max(...inputs.map(i => i[1]), 1e-9);
  return <div className="space-y-5">
    <div className="grid grid-cols-2 gap-2.5 xl:grid-cols-3">
      <Stat t="A year, after costs"><Pct v={x.year} /></Stat><Stat t="All its shares"><Pct v={x.all} /></Stat><Stat t="Sensex"><Pct v={x.sensex} /></Stat>
      <Stat t="Worst fall"><Pct v={x.fall} /></Stat><Stat t="Sharpe">{x.sharpe == null ? "–" : x.sharpe.toFixed(2)}</Stat><Stat t="Picks beat the average">{part(x.hit)}</Stat>
    </div>
    {x.line?.length > 1 && <div><div className="flex flex-wrap gap-4 text-[11.5px] text-ink3"><span className="text-copper">● The model</span><span>┄ All its shares</span><span>— Sensex</span><span className="ml-auto">{x.start} to {x.end} · {x.decisions} decisions · best {x.places} · {(x.cost * 100).toFixed(2)}% a trade</span></div><div className="mt-2 h-64"><Curve x={x} color="#e0915a" /></div></div>}
    <p className="dim">Order matched what came with a rank correlation of {x.ic?.toFixed(3) ?? "–"}. Ran in {x.took}s on this PC. Past results do not say what comes next; for research, not investment advice.</p>
    {inputs.length > 0 && <div><h3 className="text-[14px] font-semibold">What it leaned on</h3><div className="mt-2 grid gap-1.5">{inputs.map(([k, v]) => <div key={k} className="grid grid-cols-[120px_1fr_44px] items-center gap-3 text-[12.5px]"><code className="truncate text-ink2">{k}</code><div className="h-2 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full rounded-full bg-gradient-to-r from-copper/60 to-copper" style={{ width: (v / most * 100) + "%" }} /></div><span className="text-right tabular-nums text-ink3">{Math.round(v * 100)}%</span></div>)}</div></div>}
    {x.picks?.length > 0 && <div><h3 className="text-[14px] font-semibold">Its picks today</h3><div className="mt-2 flex flex-wrap gap-1.5">{x.picks.map(p => <span key={p} className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 font-mono text-[12px]">{p}</span>)}</div></div>}
    <Mine today={x.today} on={x.today_on} picks={x.picks} />
    {x.notes && <Note>{x.notes}</Note>}
    {x.printed && <details><summary className="cursor-pointer text-[13px] text-ink2">What it printed</summary><pre className="mt-2 max-h-72 overflow-auto rounded-xl border border-white/10 bg-panel p-3 text-[12px] whitespace-pre-wrap">{x.printed}</pre></details>}
  </div>;
}

export function Model() {
  const [s, setS] = useState(null), [wrong, setWrong] = useState(""), [code, setCode] = useState(() => keptCode()?.code || ""), [name, setName] = useState(() => keptCode()?.name || "Default engine"), [lang, setLang] = useState(() => keptCode()?.lang || "python"), [files, setFiles] = useState([]);
  const [step, setStep] = useState(null), [x, setX] = useState(null), [bad, setBad] = useState(null), [said, setSaid] = useState(""), stop = useRef(), insert = useRef();
  const keep = (c, n, l = lang) => localStorage.setItem("model", JSON.stringify({ code: c, name: n, lang: l }));
  useEffect(() => { get("model").then(r => { setS(r); setFiles(r.files); setCode(c => c || r.defaults[keptCode()?.lang || "python"]); }).catch(e => setWrong(e.message)); }, []);
  if (wrong) return <Note>{wrong}</Note>;
  if (!s) return <div className="p-6"><Wait /></div>;
  const change = c => { setCode(c); keep(c, name); };
  const isDefault = name === "Default engine", base = s.defaults[lang];
  const language = l => { if (l === lang) return; if (!isDefault || code !== base) { if (!confirm(`Open the default engine in ${SAYS[l]}? What is in the editor now stays only if you saved it.`)) return; } setLang(l); setName("Default engine"); setCode(s.defaults[l]); keep(s.defaults[l], "Default engine", l); setSaid(""); };
  const go = async () => {
    if (stop.current) return;
    const c = stop.current = new AbortController(); setBad(null); setStep("Starting");
    try {
      const r = await post("model/run", { code, lang }, c.signal); if (!r.ok) throw new Error((await r.json()).error);
      const read = r.body.pipeThrough(new TextDecoderStream()).getReader(); let rest = "";
      for (;;) { const { done, value } = await read.read(); if (done) break; rest += value; const lines = rest.split("\n"); rest = lines.pop(); for (const l of lines) { const y = JSON.parse(l); if (y.step) setStep(y.step); else if (y.done) setX(y.done); else if (y.wrong) setBad({ code: y.wrong }); else if (y.error) setBad({ text: y.error }); } }
    } catch (e) { if (e.name !== "AbortError") setBad({ text: e.message }); }
    stop.current = null; setStep(null);
  };
  const store = async () => { const n = prompt("Save your model as", isDefault ? "My model" : name.replace(/\.(py|c|cpp|rs)$/, "")); if (!n) return; const r = await post("model/save", { name: n, code, lang }), y = await r.json(); if (r.ok) { setFiles(f => [...new Set([...f, y.name])].sort()); setName(y.name); keep(code, y.name); setSaid("Saved as " + y.name); } else setSaid(y.error); };
  const open = async v => { if (v === "default") { setCode(base); setName("Default engine"); keep(base, "Default engine"); } else { const y = await get("model/file", { name: v }); setCode(y.code); setName(y.name); setLang(y.lang); keep(y.code, y.name, y.lang); } setSaid(""); };
  const drop = async () => { if (!files.includes(name) || !confirm(`Delete your model "${name}"?`)) return; await post("model/delete", { name }); setFiles(f => f.filter(n => n !== name)); setSaid("Deleted " + name); setName("Default engine"); setCode(base); keep(base, "Default engine"); };
  const changed = code !== base;
  return <div className="grid h-full overflow-auto lg:grid-cols-[280px_minmax(0,1.15fr)_minmax(0,1fr)] lg:overflow-hidden">
    <Tables list={s.tables} put={t => insert.current?.(t)} />
    <section aria-label="Model code" className="flex min-h-[60vh] min-w-0 flex-col overflow-hidden border-edge bg-[#0a0f24] lg:min-h-0 lg:border-r">
      <div className="flex flex-wrap items-center gap-2 border-b border-edge bg-panel px-4 py-2">
        <div className="flex rounded-full border border-white/10 bg-white/[0.03] p-0.5" role="tablist" aria-label="Language">{LANGS.map(([k, t]) => <button key={k} role="tab" aria-selected={lang === k} onClick={() => language(k)} disabled={!!step} className={"rounded-full px-3 py-1 text-[12.5px] transition " + (lang === k ? "bg-white/12 text-ink shadow-sm" : "text-ink3 hover:text-ink")}>{t}</button>)}</div>
        <div className="min-w-0"><div className="truncate text-[14px] font-semibold text-ink">{name}{changed && isDefault && <span className="ml-2 rounded-full bg-copper/15 px-2 py-0.5 text-[11px] font-normal text-copper">changed</span>}</div><div className="dim">{SAYS[lang]} · the whole predictor{s.ready && !s.ready[lang] && " · its compiler is not on this PC"}</div></div>
        <div className="ml-auto flex items-center gap-2">
          <label className="relative"><FolderOpen size={14} className="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 text-ink3" /><select aria-label="Open a model" value="" onChange={e => open(e.target.value).catch(e => setSaid(e.message))} className="btn w-28 pl-7"><option value="" disabled>Open</option><option value="default">Default engine</option>{files.length > 0 && <optgroup label="Mine">{files.map(f => <option key={f} value={f}>{f}</option>)}</optgroup>}</select></label>
          <button className="btn" onClick={() => open("default")} title="Back to the default engine" disabled={!changed}><RotateCcw size={14} />Reset</button>
          <button className="btn" onClick={store}><Save size={14} />Save</button>
          {files.includes(name) && <button className="btn" onClick={drop} aria-label="Delete this model"><Trash2 size={14} /></button>}
          {step ? <button className="btn border-copper font-semibold text-copper" onClick={() => stop.current?.abort()}><Square size={13} />Stop</button> : <button className="btn main-btn" onClick={go} disabled={s.ready && !s.ready[lang]}><Play size={14} />Train and test</button>}</div></div>
      {said && <div className="dim px-4 py-1.5">{said}</div>}
      <div className="min-h-0 flex-1"><Editor code={code} lang={lang} fields={[]} change={change} run={go} api={insert} /></div>
      <p className="dim border-t border-edge bg-panel px-4 py-2.5">Runs on this PC with your rights, in its memory; the database is only read. The default engine stays as it is: your changes are kept in this browser until you save them under your name.</p>
    </section>
    <section aria-label="Results" className="min-w-0 p-5 lg:overflow-auto">
      {step && <div role="status" className="mb-4 flex items-center gap-2.5 text-ink2"><span className="size-2.5 animate-ping rounded-full bg-copper" />{step}</div>}
      {bad && <div role="alert" className="mb-4"><div className="font-semibold">{bad.code ? "The model did not run" : bad.text}</div>{bad.code && <pre className="mt-2 max-h-96 overflow-auto rounded-xl border border-rim bg-panel p-4 text-[12px] whitespace-pre-wrap">{bad.code}</pre>}</div>}
      {x ? <div className={step ? "opacity-40 transition" : "transition"}><Result x={x} /></div> : !step && !bad && <div className="max-w-prose">
        <h2 className="text-[27px]">The whole model, yours to change</h2>
        <p className="mt-2 text-ink2">This is HedgeDelta's predictor, all of it: the data it reads, the 14 inputs, the gradient-boosted trees that learn year by year, and the backtest. Change any line, add a column from any table on the left, and press Train and test (Ctrl Enter). It is written in Python, C, C++ and Rust: the same model in each, with the same result. Python takes about four minutes, the others about half a minute.</p>
        <p className="mt-2 text-ink2">In C, C++ and Rust, delta reads the tables into one file of days and shares before the model runs. A line <code className="text-copper">// panel name: SELECT date, ticker, value FROM …</code> in the code adds any column you want to it.</p>
        <div className="mt-4 rounded-2xl border border-white/10 bg-white/[0.03] p-4 font-mono text-[12px] leading-6 text-ink2">
          <div><span className="text-copper">hd.sql</span>("SELECT … FROM any_table")  <span className="text-ink3"># a pandas table, from memory</span></div>
          <div><span className="text-copper">hd.backtest</span>(scores, places=20, cost=0.0015)  <span className="text-ink3"># scores: date, ticker, score</span></div>
          <div><span className="text-copper">hd.show</span>(result, inputs=…, picks=…, notes=…)  <span className="text-ink3"># on this page</span></div>
          <div><span className="text-copper">hd.say</span>("a step")  <span className="text-ink3"># shown while it runs</span></div></div>
      </div>}
    </section>
  </div>;
}
