// The research notebook (Nik, 1 Jan 2027): cells of Python that run in one live Python on this PC, their text, tables and charts under each
// cell, all the tables of the database at the right with their first rows, and the deployed models. Shift Enter runs a cell and goes on.
import { useEffect, useMemo, useRef, useState } from "react";
import { basicSetup } from "codemirror";
import { EditorState } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab } from "@codemirror/commands";
import { HighlightStyle, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";
import { python } from "@codemirror/lang-python";
import { ChevronRight, Database, Download, FastForward, FileCode2, FolderOpen, Play, Plus, Rocket, RotateCcw, Save, Search, Square, Table2, Trash2, Type, X } from "lucide-react";
import { Note, Wait, get, num, post } from "./bits.jsx";

const look = EditorView.theme({
  "&": { backgroundColor: "transparent", color: "#d3d7f2", fontSize: "13px" }, "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: '"JetBrains Mono",Consolas,monospace', fontVariantLigatures: "none", lineHeight: "1.55" }, ".cm-content": { caretColor: "#a9b8ff", padding: "8px 0" }, ".cm-cursor": { borderLeftColor: "#a9b8ff" },
  ".cm-gutters": { backgroundColor: "transparent", color: "#5d6593", border: "none" }, ".cm-activeLine": { backgroundColor: "#ffffff07" }, ".cm-activeLineGutter": { backgroundColor: "transparent", color: "#d3d7f2" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground": { backgroundColor: "#a9b8ff38" }, ".cm-tooltip": { backgroundColor: "#151c3d", color: "#d3d7f2", border: "1px solid #3a4680" },
}, { dark: true });
const ink = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.modifier, t.operatorKeyword, t.definitionKeyword], color: "#c6a8ff" }, { tag: [t.comment, t.meta], color: "#7b84b5", fontStyle: "italic" },
  { tag: [t.string], color: "#8fe8b8" }, { tag: [t.number, t.bool, t.null], color: "#ffb38a" }, { tag: [t.function(t.variableName), t.function(t.propertyName)], color: "#8ccaff" }, { tag: [t.className, t.typeName], color: "#ffe08a" },
]);

function Code({ text, change, run, focus }) {
  const box = useRef(), view = useRef(), now = useRef({});
  now.current = { change, run };
  useEffect(() => {
    const v = view.current = new EditorView({ parent: box.current, state: EditorState.create({ doc: text, extensions: [keymap.of([{ key: "Shift-Enter", run: () => { now.current.run(true); return true; } }, { key: "Mod-Enter", run: () => { now.current.run(false); return true; } }, indentWithTab]), basicSetup, look, syntaxHighlighting(ink), indentUnit.of("    "), python(), EditorView.lineWrapping, EditorView.updateListener.of(u => { if (u.docChanged) now.current.change(u.state.doc.toString()); })] }) });
    return () => v.destroy();
  }, []);
  useEffect(() => { const v = view.current; if (v.state.doc.toString() !== text) v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: text } }); }, [text]);
  useEffect(() => { if (focus) view.current.focus(); }, [focus]);
  return <div ref={box} />;
}

// a little markdown: headings, bold, italic, code and paragraphs
const inline = s => s.split(/(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/).map((p, i) => p.startsWith("**") ? <strong key={i} className="text-ink">{p.slice(2, -2)}</strong> : p.startsWith("`") ? <code key={i} className="rounded bg-white/10 px-1 text-[12px] text-copper">{p.slice(1, -1)}</code> : p.startsWith("*") && p.length > 2 ? <em key={i}>{p.slice(1, -1)}</em> : p);
function Markdown({ text }) {
  const blocks = []; let para = [];
  const flush = () => { if (para.length) blocks.push({ p: para.join(" ") }); para = []; };
  for (const line of text.split("\n")) { const m = line.match(/^(#{1,3})\s+(.*)/); if (m) { flush(); blocks.push({ h: m[1].length, t: m[2] }); } else if (!line.trim()) flush(); else para.push(line.trim()); }
  flush();
  return <div className="space-y-2 text-[13.5px] leading-relaxed text-ink2">{blocks.map((b, i) => b.h ? b.h === 1 ? <h2 key={i} className="text-[26px] leading-tight text-ink">{inline(b.t)}</h2> : <h3 key={i} className="pt-2 text-[17px] font-semibold text-ink">{inline(b.t)}</h3> : <p key={i}>{inline(b.p)}</p>)}</div>;
}

// tables of pandas, without anything that could run: only the parts of a table are kept
const KEEP = new Set(["TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TH", "TD", "CAPTION", "DIV", "SPAN", "B", "I", "STRONG", "EM", "BR", "P", "CODE", "PRE"]);
function clean(html) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const walk = n => { for (const c of [...n.children]) { if (!KEEP.has(c.tagName)) { c.remove(); continue; } for (const a of [...c.attributes]) if (!["colspan", "rowspan"].includes(a.name)) c.removeAttribute(a.name); walk(c); } };
  walk(doc.body); return doc.body.innerHTML;
}
function Out({ o }) {
  if (o.t === "stream") return <pre className={"text-[12.5px] leading-5 whitespace-pre-wrap " + (o.name === "stderr" ? "text-warn" : "text-ink2")}>{o.text.replaceAll("\u0001", "")}</pre>;
  if (o.t === "png") return <img src={"data:image/png;base64," + o.data} alt="A chart made by the cell" className="my-1 max-w-full rounded-lg" />;
  if (o.t === "html") return <div className="nb-table my-1 max-h-[460px] overflow-auto rounded-lg border border-edge" dangerouslySetInnerHTML={{ __html: clean(o.html) }} />;
  if (o.t === "text") return <pre className="text-[12.5px] leading-5 whitespace-pre-wrap text-ink2">{o.text.replaceAll("\u0001", "")}</pre>;
  if (o.t === "error") return <div className="my-1 rounded-lg border border-down/40 bg-down/10 p-3"><div className="font-semibold text-down">{o.ename}: {o.evalue}</div><pre className="mt-1 max-h-72 overflow-auto text-[11.5px] leading-5 whitespace-pre-wrap text-ink2">{o.tb}</pre></div>;
  return null;
}

function Cell({ c, i, on, pick, change, run, drop, add, kind }) {
  const [edit, setEdit] = useState(false);
  const code = c.kind === "code", busy = c.state === "running" || c.state === "waiting";
  return <div onClick={() => pick(i)} className={"group relative rounded-xl border transition " + (on ? "border-copper/60 bg-white/[0.025] shadow-[0_0_0_3px_#a9b8ff14]" : "border-transparent hover:border-edge")}>
    {busy && <div className="absolute inset-y-0 -left-px w-[3px] animate-pulse rounded-full bg-copper" />}
    <div className="flex gap-2 px-2 pt-1.5">
      <div className="w-12 shrink-0 pt-2 text-right font-mono text-[11px] text-ink3">{code ? c.state === "running" ? "[*]" : c.state === "waiting" ? "[ ]" : `[${c.count ?? " "}]` : ""}</div>
      <div className="min-w-0 flex-1">
        {code ? <div className="rounded-lg border border-edge bg-[#070b1c]"><Code text={c.text} change={v => change(i, v)} run={next => run(i, next)} focus={on && c.fresh} /></div>
          : edit ? <textarea autoFocus value={c.text} onChange={e => change(i, e.target.value)} onBlur={() => setEdit(false)} rows={Math.max(3, c.text.split("\n").length)} className="field w-full font-mono text-[12.5px]" />
            : <div onDoubleClick={() => setEdit(true)} title="Double-click to change" className="px-2 py-2"><Markdown text={c.text} /></div>}
        {code && (c.out?.length > 0 || c.seconds != null) && <div className="px-1 pt-2 pb-1">{c.out?.map((o, k) => <Out key={k} o={o} />)}{c.seconds != null && <div className="dim pt-1 text-right text-[11px]">{c.seconds} s</div>}</div>}
      </div>
      <div className="flex w-7 shrink-0 flex-col items-center gap-1 pt-1.5 opacity-0 transition group-hover:opacity-100">
        {code && <button title="Run (Shift Enter)" aria-label="Run this cell" onClick={e => { e.stopPropagation(); run(i, false); }} className="rounded p-1 text-ink3 hover:bg-white/10 hover:text-copper"><Play size={13} /></button>}
        <button title="Add a code cell below" aria-label="Add a code cell below" onClick={e => { e.stopPropagation(); add(i, "code"); }} className="rounded p-1 text-ink3 hover:bg-white/10 hover:text-ink"><Plus size={13} /></button>
        <button title="Add a text cell below" aria-label="Add a text cell below" onClick={e => { e.stopPropagation(); add(i, "markdown"); }} className="rounded p-1 text-ink3 hover:bg-white/10 hover:text-ink"><Type size={13} /></button>
        <button title={code ? "Make it text" : "Make it code"} aria-label="Change the kind of cell" onClick={e => { e.stopPropagation(); kind(i); }} className="rounded p-1 text-ink3 hover:bg-white/10 hover:text-ink"><FileCode2 size={13} /></button>
        <button title="Delete the cell" aria-label="Delete this cell" onClick={e => { e.stopPropagation(); drop(i); }} className="rounded p-1 text-ink3 hover:bg-white/10 hover:text-down"><Trash2 size={13} /></button>
      </div>
    </div>
  </div>;
}

function Side({ tables, deployed, put }) {
  const [q, setQ] = useState(""), [open, setOpen] = useState(null), [rows, setRows] = useState(null), [tab, setTab] = useState("tables");
  const shown = useMemo(() => { const w = q.trim().toLowerCase(); return !w ? tables : tables.filter(x => x.name.includes(w) || x.columns.some(c => c[0].toLowerCase().includes(w))); }, [q, tables]);
  const peek = async n => { setOpen(n); setRows(null); try { setRows(await get("nb/table", { name: n })); } catch (e) { setRows({ error: e.message }); } };
  return <aside aria-label="Tables and deployed models" className="flex min-h-0 flex-col border-l border-edge bg-well">
    <div className="flex gap-1 border-b border-edge px-3 py-2" role="tablist">{[["tables", "Tables", Database], ["deployed", "Deployed", Rocket]].map(([k, tt, I]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={"flex items-center gap-1.5 rounded-full px-3 py-1 text-[12.5px] " + (tab === k ? "bg-white/10 text-ink" : "text-ink3 hover:text-ink")}><I size={13} />{tt}</button>)}</div>
    {tab === "tables" ? open ? <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-edge px-3 py-2"><button onClick={() => setOpen(null)} className="rounded p-1 text-ink3 hover:text-ink" aria-label="Back to the tables"><X size={14} /></button><span className="min-w-0 truncate font-mono text-[12.5px] text-copper">{open}</span><button className="btn ml-auto py-1 text-[12px]" onClick={() => put(`df = hd.sql("SELECT * FROM ${open} LIMIT 1000")\ndf`)}>Use in a cell</button></div>
      <div className="min-h-0 flex-1 overflow-auto">{!rows ? <div className="p-4"><Wait /></div> : rows.error ? <Note>{rows.error}</Note> : <table className="nb-grid text-[11.5px]"><thead><tr>{rows.cols.map(c => <th key={c}>{c}</th>)}</tr></thead><tbody>{rows.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v == null ? "–" : typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 4 }) : String(v)}</td>)}</tr>)}</tbody></table>}</div>
      <p className="dim border-t border-edge px-3 py-1.5 text-[11px]">The first {rows?.rows?.length ?? ""} rows, read-only.</p></div>
      : <><div className="border-b border-edge p-3"><p className="dim">{tables.length} tables of delta's database. Click one to see its rows.</p><label className="relative mt-2 block"><Search size={13} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-ink3" /><input className="field w-full pl-8" placeholder="Find a table or column" value={q} onChange={e => setQ(e.target.value)} /></label></div>
        <div className="min-h-0 flex-1 overflow-auto p-2">{shown.map(x => <button key={x.name} onClick={() => peek(x.name)} className="group flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-white/[0.05]"><Table2 size={13} className="shrink-0 text-ink3 group-hover:text-copper" /><span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-ink">{x.name}</span><span className="text-[10.5px] text-ink3 tabular-nums">{x.view ? "view" : x.rows != null ? num(x.rows) : ""}</span><ChevronRight size={12} className="text-ink3" /></button>)}</div></>
      : <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">{deployed.length ? deployed.map(d => <div key={d.key} className="rounded-xl border border-white/10 bg-white/[0.03] p-3">
        <div className="flex items-center gap-2"><Rocket size={14} className="text-copper" /><span className="font-semibold">{d.name}</span></div>
        <div className="dim mt-0.5">{num(d.shares)} shares ranked · month {d.month} · deployed {String(d.at).replace("T", " ").slice(0, 16)}</div>
        <div className="mt-2 grid grid-cols-2 gap-1.5 text-[12px]">{Object.entries(d.metrics || {}).slice(0, 6).map(([k, v]) => <div key={k} className="rounded-lg bg-white/[0.04] px-2 py-1"><div className="text-[10.5px] text-ink3">{k}</div><div className="tabular-nums">{v == null ? "–" : Math.abs(v) < 2 ? (/year|fall|hit|random/.test(k) ? (v * 100).toFixed(1) + "%" : v.toFixed(3)) : v.toFixed(1)}</div></div>)}</div>
        <div className="dim mt-2 text-[12px]">Top now: <span className="text-ink2">{d.top.join(", ")}</span></div></div>) : <p className="dim">Nothing deployed yet. The last cell of the default notebook deploys the tuned network with <code className="text-copper">hd.deploy</code>.</p>}</div>}
  </aside>;
}

const kept = () => { try { return JSON.parse(localStorage.getItem("notebook")); } catch { return null; } };
let seq = 0; const make = (kind, text = "") => ({ id: ++seq, kind, text, out: [], fresh: true });

export function Notebook() {
  const [s, setS] = useState(null), [wrong, setWrong] = useState(""), [cells, setCells] = useState(null), [name, setName] = useState(() => kept()?.name || "Default: graph neural network"), [on, setOn] = useState(0), [said, setSaid] = useState(""), [busy, setBusy] = useState(false);
  const stop = useRef(null), queueRef = useRef([]), all = useRef([]), going = useRef(false);
  all.current = cells || [];
  useEffect(() => { get("nb").then(r => { setS(r); const k = kept(); setCells((k?.cells?.length ? k.cells : r.default).map(c => ({ ...make(c.kind, c.text), fresh: false }))); }).catch(e => setWrong(e.message)); }, []);
  useEffect(() => { if (cells) localStorage.setItem("notebook", JSON.stringify({ name, cells: cells.map(c => ({ kind: c.kind, text: c.text })) })); }, [cells, name]);
  if (wrong) return <Note>{wrong}</Note>;
  if (!s || !cells) return <div className="p-6"><Wait /></div>;
  const upd = (i, f) => setCells(cs => cs.map((c, k) => k === i ? { ...c, ...(typeof f === "function" ? f(c) : f) } : c));
  const exec = async i => {
    const c = all.current[i]; if (!c || c.kind !== "code") return true;
    upd(i, { state: "running", out: [], seconds: null }); setBusy(true);
    const ab = stop.current = new AbortController(); let ok = true;
    try {
      const r = await post("nb/run", { code: c.text }, ab.signal); if (!r.ok) throw new Error((await r.json()).error);
      const read = r.body.pipeThrough(new TextDecoderStream()).getReader(); let rest = "";
      for (;;) { const { done, value } = await read.read(); if (done) break; rest += value; const lines = rest.split("\n"); rest = lines.pop();
        for (const l of lines) { const y = JSON.parse(l);
          if (y.out) { if (y.out.t === "error") ok = false; upd(i, c2 => { const out = [...c2.out]; const last = out.at(-1); if (y.out.t === "stream" && last?.t === "stream" && last.name === y.out.name) out[out.length - 1] = { ...last, text: (last.text + y.out.text).slice(-60000) }; else out.push(y.out); return { out }; }); }
          else if (y.clear) upd(i, { out: [] }); else if (y.count) upd(i, { count: y.count }); else if (y.step) setSaid(y.step);
          else if (y.done) upd(i, { seconds: y.done.seconds, count: y.done.count }); else if (y.error) { ok = false; upd(i, c2 => ({ out: [...c2.out, { t: "error", ename: "Stopped", evalue: y.error, tb: "" }] })); } } }
    } catch (e) { ok = false; if (e.name !== "AbortError") upd(i, c2 => ({ out: [...c2.out, { t: "error", ename: "Not run", evalue: e.message, tb: "" }] })); }
    upd(i, { state: null }); stop.current = null; setSaid(""); return ok;
  };
  const drain = async () => { if (going.current) return; going.current = true; setBusy(true); while (queueRef.current.length) { const i = queueRef.current.shift(); const ok = await exec(i); if (!ok) { for (const k of queueRef.current) upd(k, { state: null }); queueRef.current = []; } } going.current = false; setBusy(false); get("nb/deployed").then(d => setS(x => ({ ...x, deployed: d }))).catch(() => {}); };
  const run = (i, next) => { if (!queueRef.current.includes(i)) { queueRef.current.push(i); upd(i, { state: "waiting" }); } if (next) { if (i === all.current.length - 1) setCells(cs => [...cs, make("code")]); setOn(i + 1); } drain(); };
  const runAll = (from = 0) => { for (let i = from; i < all.current.length; i++) if (all.current[i].kind === "code" && !queueRef.current.includes(i)) { queueRef.current.push(i); upd(i, { state: "waiting" }); } drain(); };
  const halt = async () => { for (const k of queueRef.current) upd(k, { state: null }); queueRef.current = []; await post("nb/stop", {}).catch(() => {}); };
  const restart = async () => { await halt(); setSaid("Starting a fresh Python"); const r = await post("nb/restart", {}); setSaid(r.ok ? "A fresh Python: run the cells again" : (await r.json()).error); setCells(cs => cs.map(c => ({ ...c, count: null, out: [], seconds: null }))); };
  const add = (i, kind) => { setCells(cs => [...cs.slice(0, i + 1), make(kind, kind === "markdown" ? "## A note" : ""), ...cs.slice(i + 1)]); setOn(i + 1); };
  const drop = i => setCells(cs => cs.length > 1 ? cs.filter((_, k) => k !== i) : cs);
  const kind = i => upd(i, c => ({ kind: c.kind === "code" ? "markdown" : "code", out: [] }));
  const save = async () => { const n = prompt("Save the notebook as", name.startsWith("Default") ? "My research" : name); if (!n) return; const r = await post("nb/save", { name: n, cells: cells.map(c => ({ kind: c.kind, text: c.text })) }), y = await r.json(); if (r.ok) { setName(y.name); setS(x => ({ ...x, mine: [...new Set([...x.mine, y.name])].sort() })); setSaid(`Saved as ${y.file}: JupyterLab and Visual Studio Code open it too`); } else setSaid(y.error); };
  const open = async v => { if (v === "default") { setName("Default: graph neural network"); setCells(s.default.map(c => make(c.kind, c.text))); } else { const y = await get("nb/file", { name: v }); setName(y.name); setCells(y.cells.map(c => make(c.kind, c.text))); } setOn(0); };
  const download = () => { const nb = { nbformat: 4, nbformat_minor: 5, metadata: { kernelspec: { name: "python3", display_name: "Python 3", language: "python" } }, cells: cells.map(c => ({ cell_type: c.kind, metadata: {}, source: c.text, ...(c.kind === "code" ? { outputs: [], execution_count: null } : {}) })) }; const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(nb, null, 1)], { type: "application/x-ipynb+json" })); a.download = name.replace(/[^\w .-]/g, "_") + ".ipynb"; a.click(); URL.revokeObjectURL(a.href); };
  const put = text => { setCells(cs => [...cs.slice(0, on + 1), make("code", text), ...cs.slice(on + 1)]); setOn(on + 1); };
  const ran = cells.filter(c => c.count).length, code = cells.filter(c => c.kind === "code").length;
  return <div className="grid h-full grid-rows-[auto_minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_380px] lg:grid-rows-1">
    <section aria-label="Notebook" className="flex min-h-0 min-w-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-edge bg-panel/60 px-4 py-2 backdrop-blur">
        <div className="min-w-0 mr-2"><div className="truncate text-[14px] font-semibold text-ink">{name}</div><div className="dim flex items-center gap-2 text-[11.5px]"><span className={"size-1.5 rounded-full " + (busy ? "animate-pulse bg-warn" : s.running || ran ? "bg-up" : "bg-ink3")} />Python {busy ? "busy" : s.running || ran ? "ready" : "starts on the first run"} · {ran} of {code} cells run{said && " · " + said}</div></div>
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <label className="relative"><FolderOpen size={14} className="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 text-ink3" /><select aria-label="Open a notebook" value="" onChange={e => open(e.target.value).catch(x => setSaid(x.message))} className="btn w-28 pl-7"><option value="" disabled>Open</option><option value="default">Default: GNN</option>{s.mine.length > 0 && <optgroup label="Mine">{s.mine.map(f => <option key={f} value={f}>{f}</option>)}</optgroup>}</select></label>
          <button className="btn" onClick={save}><Save size={14} />Save</button>
          <button className="btn" onClick={download} title="Download as .ipynb for JupyterLab or Visual Studio Code"><Download size={14} />.ipynb</button>
          <button className="btn" onClick={restart} title="A fresh Python: everything in memory is dropped"><RotateCcw size={14} />Restart</button>
          {busy ? <button className="btn border-copper font-semibold text-copper" onClick={halt}><Square size={13} />Stop</button> : <button className="btn main-btn" onClick={() => runAll(0)}><FastForward size={14} />Run all</button>}
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-1.5 overflow-auto px-3 py-4 lg:px-6">
        {cells.map((c, i) => <Cell key={c.id} c={c} i={i} on={on === i} pick={setOn} change={(k, v) => upd(k, { text: v, fresh: false })} run={run} drop={drop} add={add} kind={kind} />)}
        <div className="flex gap-2 pt-2 pl-16"><button className="btn" onClick={() => add(cells.length - 1, "code")}><Plus size={14} />Code</button><button className="btn" onClick={() => add(cells.length - 1, "markdown")}><Type size={14} />Text</button></div>
        <p className="dim pt-4 pl-16 text-[11.5px]">Runs on this PC in one live Python (a Jupyter kernel) with its rights; the database is only read. Shift Enter runs a cell and goes to the next. Saved notebooks are .ipynb files in {s.folder}: open them in JupyterLab or Visual Studio Code too.</p>
      </div>
    </section>
    <Side tables={s.tables} deployed={s.deployed} put={put} />
  </div>;
}
