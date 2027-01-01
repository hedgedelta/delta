import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { Activity, ArrowLeft, Briefcase, ChevronDown, FlaskConical, Library, Globe2, Info, Maximize, Network as Web, MessageCircle, Radar, Search, Table2, TrendingUp } from "lucide-react";
import { Network } from "./network.js";
import { Lab } from "./lab.jsx";
import { Desk } from "./desk.jsx";
import { Personal } from "./personal.jsx";
import { Icon, KIND, Row, begin, day, get, inr, num, real } from "./bits.jsx";
import { Profile } from "./profile.jsx";
import mark from "./mark.webp";
import { About, Latest, Mine, Moves, Patterns, Pulls } from "./views.jsx";
import { Answer, AskBar, SUGGEST, useAsk } from "./ask.jsx";


const VIEWS = [["home", "Map and news", Web], ["desk", "Papers and strategies", Library], ["personal", "Personal portfolio", Briefcase], ["lab", "Lab", FlaskConical], ["about", "About", Info]];
// one tab, the globe with its side panel: these are its parts
const PARTS = [["home", "News", Globe2], ["mine", "My portfolios", Briefcase], ["pulls", "News and prices", TrendingUp], ["leads", "Patterns", Radar], ["moves", "Price moves", Activity], ["asked", "Answers", MessageCircle]];
const ONGLOBE = new Set([...PARTS.map(p => p[0]), "table"]);
// The globe shows the closest of a long answer; the list at the side has all of it.
const few = (g, focus, most = 42) => {
  const f = new Set(focus), worth = new Map(); for (const l of g.links) for (const [a, b] of [[l.a, l.b], [l.b, l.a]]) if (f.has(a) && !f.has(b)) { const w = worth.get(b) || { ends: new Set(), more: 0 }; w.ends.add(a); w.more += Math.abs(l.r || 0) * 3 + (l.amount ? .5 : 0) + .1; worth.set(b, w); }
  const v = n => { const w = worth.get(n.id); return w ? w.ends.size * 10 + w.more : 0; }, keep = new Set([...f, ...g.nodes.filter(n => !f.has(n.id)).sort((a, b) => v(b) - v(a)).slice(0, most).map(n => n.id)]);
  return { nodes: g.nodes.filter(n => keep.has(n.id)), links: g.links.filter(l => keep.has(l.a) && keep.has(l.b)) };
};
const saved = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }, save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } };

function Find({ open }) {
  const [q, set] = useState(""), [hits, setHits] = useState(null), [sel, setSel] = useState(0), box = useRef(), turn = useRef(0);
  useEffect(() => { const f = e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" || e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !document.activeElement.isContentEditable) { e.preventDefault(); box.current.focus(); box.current.select(); } }; addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, []);
  useEffect(() => { const my = ++turn.current; if (q.trim().length < 2) { setHits(null); return; } const t = setTimeout(() => get("search", { q: q.trim() }).then(r => { if (my === turn.current) { setHits(r); setSel(0); } }).catch(() => {}), 90); return () => clearTimeout(t); }, [q]);
  const pick = n => { if (!n) return; open(n.id); set(""); setHits(null); box.current.blur(); };
  return <div className="relative min-w-40 flex-1 max-w-xl" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setHits(null); }}>
    <Search size={15} className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-ink3" />
    <input ref={box} value={q} onChange={e => set(e.target.value)} onKeyDown={e => { if (!hits?.length) { if (e.key === "Escape") e.target.blur(); return; } if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setSel((sel + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length); } else if (e.key === "Enter") pick(hits[sel]); else if (e.key === "Escape") setHits(null); }} role="combobox" aria-expanded={!!hits} aria-label="Find a name" autoComplete="off" spellCheck={false} placeholder="Find a company, investor, director, project" className="w-full rounded-[9px] border border-rim bg-panel py-1.5 pr-16 pl-10 transition outline-none placeholder:text-ink3 focus:border-copper" />
    <kbd className="dim pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 px-1 font-sans">Ctrl K</kbd>
    <AnimatePresence>{hits && <motion.div initial={{ opacity: 0, y: -6, scale: .98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: .13 }} className="glass absolute inset-x-0 top-full z-40 mt-1.5 max-h-[60vh] overflow-auto p-1.5">
      {hits.length ? hits.map((n, i) => <button key={n.id} onMouseEnter={() => setSel(i)} onClick={() => pick(n)} className={"flex w-full items-center gap-2.5 rounded-[9px] px-3 py-2 text-left " + (i === sel ? "bg-edge" : "")}><Icon kind={n.kind} /><span className="min-w-0 flex-1 truncate">{n.name}</span><span className="dim">{n.ticker || KIND[n.kind]}</span><span className="dim w-16 text-right">{num(n.links)} links</span></button>) : <p className="dim px-3 py-2">There is no such name in the graph</p>}
    </motion.div>}</AnimatePresence>
  </div>;
}

function App() {
  const cv = useRef(), graph = useRef(), side = useRef(), input = useRef(), turn = useRef(0);
  const [now, setNow] = useState({ view: "home" }), [past, setPast] = useState([]), [s, setS] = useState(null), [ready, setReady] = useState(!!begin.globe), [news, setNews] = useState(begin.news), [where, setWhere] = useState(""), [tip, setTip] = useState(null), [hidden, setHidden] = useState(new Set()), [since, setSince] = useState(""), [key, setKey] = useState(false), [wide, setWide] = useState(() => saved("wide", 460)), [question, setQuestion] = useState(""), [fresh, setFresh] = useState(0), [ended, setEnded] = useState(false), [again, setAgain] = useState(0);
  const [lab, setLab] = useState(false); useEffect(() => { if (now.view === "lab") setLab(true); }, [now.view]);  // once open it stays, so that a running test goes on
  const bar = useRef(), [head, setHead] = useState(56);
  useEffect(() => { const w = new ResizeObserver(() => setHead(bar.current.offsetHeight)); w.observe(bar.current); return () => w.disconnect(); }, []);
  const go = useCallback(x => { setNow(o => { setPast(p => [...p.slice(-30), o]); return x; }); side.current?.scrollTo(0, 0); }, []);
  const draw = useCallback((g, focus, picked, text, calm) => { graph.current?.show(g, { focus, picked, calm }); setWhere(text || ""); setClusters(graph.current?.clusters || []); }, []);
  const centre = useCallback(async (id, calm) => { const my = ++turn.current; const g = await get("globe", { id }); if (my === turn.current) draw(g, [id], id, "", calm); }, [draw]);
  const open = useCallback(async (id, move = true) => { if (typeof id !== "number") return; if (id < 0) { setWhere("Opening"); id = await real(id).catch(() => null); setWhere(""); if (id == null) return; } go({ id }); if (move) centre(id).catch(() => {}); else graph.current?.set("picked", id); }, [go, centre]);
  const show = useCallback(async (ids, text) => { const my = ++turn.current, n = new Map(), l = new Map(); for (const p of await Promise.all(ids.slice(0, 6).map(i => get("around", { id: i, most: ids.length > 2 ? 8 : 16 })))) { p.nodes.forEach(x => n.set(x.id, x)); p.links.forEach(x => l.set(x.id, x)); } if (my === turn.current) draw({ nodes: [...n.values()], links: [...l.values()] }, ids, null, text); }, [draw]);
  const [sector, setSector] = useState(""), [sectors, setSectors] = useState([]), [clusters, setClusters] = useState([]), [cluster, setCluster] = useState(null);
  const whole = useCallback(async (sec = "") => { const my = ++turn.current; setWhere("Drawing the map"); const m = await get("atlas", { sector: sec }); if (my !== turn.current) return; if (m.sectors?.length && !sec) setSectors(m.sectors); draw(m, [], null, `${num(m.nodes.length)} names and ${num(m.links.length)} ties${sec ? " in " + sec : ", the heaviest of the whole market"}`); setClusters(graph.current?.clusters || []); setCluster(null); }, [draw]);
  const home = useCallback(async paint => { if (paint) whole(sector).catch(() => setWhere("")); setNews((await get("home")).news); }, [whole, sector]);
  const talk = useAsk(f => { if (f.graph.nodes.length) { ++turn.current; const g = few(f.graph, f.focus); draw(g, f.focus, null, g.nodes.length < f.graph.nodes.length ? `The closest ${g.nodes.length} of ${f.graph.nodes.length} names in the answer` : ""); } });
  const ask = (q, deep) => { talk.ask(q, deep); setNow(o => { if (o.view !== "asked") setPast(p => [...p, o]); return { view: "asked" }; }); setTimeout(() => side.current?.scrollTo({ top: side.current.scrollHeight }), 60); };
  const suggest = (q, send) => { if (send) ask(q, false); else { setQuestion(q); input.current?.focus(); } };
  const view = v => { if (v !== "home" || now.view !== "home") go({ view: v }); if (v === "home") home(true).catch(() => {}); };
  const back = () => { const x = past.at(-1); if (!x) return; setPast(past.slice(0, -1)); setNow(x); if (x.id != null) centre(x.id).catch(() => {}); else if (x.view === "home") home(true).catch(() => {}); };

  useEffect(() => { const g = graph.current = new Network(cv.current, { open: id => open(id, false), centre: id => open(id), hover: setTip }); return () => g.destroy(); }, [open]);
  useEffect(() => { graph.current?.set("cluster", cluster); }, [cluster]);
  useEffect(() => { let on = true, timer, stories = null;
    const named = async () => { const q = new URLSearchParams(location.hash.slice(1)).get("q"); if (!q) return false; const r = await get("search", { q }); if (!r.length) return false; open(r[0].id); return true; };
    const state = async () => { try { const x = await get("state"); if (!on) return; setS(x); setEnded(false);
      if (x.ready) { const n = x.count.news || 0; if (stories == null) { setReady(true); if (!await named()) await home(true); else home(false).catch(() => {}); } else if (n > stories) { setFresh(n - stories); setTimeout(() => setFresh(0), 6000); home(false).catch(() => {}); } setAgain(a => a + 1); stories = n; } } catch (e) { if (e instanceof TypeError) setEnded(true); } if (on) timer = setTimeout(state, stories == null ? 150 : 12000); };
    state(); addEventListener("hashchange", named); return () => { on = false; clearTimeout(timer); removeEventListener("hashchange", named); }; }, [home, open]);
  useEffect(() => { graph.current?.set("off", now.view === "lab" || now.view === "desk"); }, [now.view]);
  useEffect(() => { graph.current?.set("hidden", hidden); }, [hidden]); useEffect(() => { graph.current?.set("since", since); }, [since]);

  const drag = e => { e.preventDefault(); const f = x => setWide(Math.max(340, Math.min(innerWidth * .62, innerWidth - x.clientX))), end = () => { removeEventListener("pointermove", f); removeEventListener("pointerup", end); setWide(w => { save("wide", w); return w; }); }; addEventListener("pointermove", f); addEventListener("pointerup", end); };
  const doing = !s ? "" : s.making || s.forecast || s.reader || s.papers || (s.left.tone ? `Judging ${num(s.left.tone)} stories` : s.left.reading ? `${s.reading ? "Reading" : "Paused, left to read"}: ${num(s.left.reading)} stories and filings` : s.board || "Up to date"), year = new Date().getFullYear(), N = graph.current?.nodes || [], newsOnly = now.id == null && now.view === "home";
  return <MotionConfig reducedMotion="user"><div className="relative grid h-full grid-rows-[auto_minmax(0,1fr)_46%] md:grid-rows-[auto_minmax(0,1fr)] md:[grid-template-columns:minmax(0,1fr)_min(var(--wide),42vw)]" style={{ "--wide": wide + "px", "--head": head + "px" }}>
    <header ref={bar} className="relative z-30 flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-edge px-5 md:col-span-2">
      <h1 className="flex items-center gap-2.5 text-[17px] py-3 font-semibold whitespace-nowrap"><img src={mark} alt="" className="h-7" /><span>HedgeDelta <span className="font-medium text-ink3">Research</span></span></h1>
      <Find open={open} />
      <nav className="flex gap-0.5 self-stretch overflow-x-auto">{VIEWS.map(([v, t, I]) => <button key={v} aria-current={(v === "home" ? ONGLOBE.has(now.view) || now.id != null : now.view === v) ? "page" : undefined} onClick={() => view(v)} title={t} className={"relative flex items-center gap-1.5 px-2.5 py-3 whitespace-nowrap transition-colors duration-300 " + ((v === "home" ? ONGLOBE.has(now.view) || now.id != null : now.view === v) ? "text-copper" : "text-ink3 hover:text-ink")}>{(v === "home" ? ONGLOBE.has(now.view) || now.id != null : now.view === v) && <motion.span layoutId="view" className="tab-line" transition={{ type: "spring", stiffness: 450, damping: 36 }} />}<I size={15} className="relative" /><span className="relative hidden xl:inline">{t}</span></button>)}</nav>
      <div className="dim ml-auto hidden max-w-72 text-right leading-tight 2xl:block" role="status"><div>{s?.count && `${num((s.count.company || 0) + (s.count.person || 0) + (s.count.firm || 0) + (s.count.project || 0))} names, ${num(s.links)} links`}</div><div className="truncate">{doing}</div></div>
    </header>
    <main className="relative min-h-0 min-w-0 overflow-hidden bg-[radial-gradient(56%_70%_at_52%_44%,#a9b8ff17,#a9b8ff00_75%)]">
      <div ref={cv} className="absolute inset-0 size-full cursor-grab touch-none" aria-label="Map of connections. The same entries are listed under Table." />
      <div className="glass absolute top-4 left-4 text-[13px]"><button onClick={() => setKey(!key)} aria-expanded={key} className="flex w-full items-center justify-between gap-4 px-4 py-2.5">What it shows<ChevronDown size={14} className={"transition-transform " + (key ? "rotate-180" : "")} /></button>
        <AnimatePresence initial={false}>{key && <motion.div initial={{ height: 0 }} animate={{ height: "auto" }} exit={{ height: 0 }} className="overflow-hidden"><div className="max-h-[38vh] space-y-0.5 overflow-auto px-4 pb-2 text-[12px]"><p className="dim pb-1">Size: ties · colour: its sector; news lighter, funds and people deeper, in the shade of the sector they are most tied to. Drag a dot; click a sector to see it alone.</p>{clusters.slice(0, 24).map(c => <button key={c.c} aria-pressed={cluster === c.c} onClick={() => setCluster(cluster === c.c ? null : c.c)} className={"flex w-full items-center gap-2 rounded px-1 py-0.5 text-left " + (cluster === c.c ? "bg-white/10" : "hover:bg-white/5")}><span className="size-2.5 shrink-0 rounded-full" style={{ background: c.color }} /><span className="min-w-0 flex-1 truncate">{c.names.join(", ")}</span><span className="dim">{c.size}</span></button>)}</div><div className="grid gap-0.5 px-4 pt-2 pb-4">{Object.entries(KIND).map(([k, t]) => <button key={k} aria-pressed={!hidden.has(k)} onClick={() => setHidden(h => { const n = new Set(h); n.has(k) ? n.delete(k) : n.add(k); return n; })} className={"flex items-center gap-2 text-left transition-opacity " + (hidden.has(k) ? "line-through opacity-40" : "")}><Icon kind={k} />{t}</button>)}</div></motion.div>}</AnimatePresence></div>
      <div className="absolute top-4 right-4 left-52 flex flex-wrap items-center justify-end gap-2 text-[13px]"><button className="btn" onClick={() => { go({ view: "home" }); whole(sector); }}><Web size={14} />Whole market</button><label className="btn py-[5px]">Sector<select value={sector} onChange={e => { setSector(e.target.value); whole(e.target.value); }} className="max-w-40 bg-panel outline-none"><option value="">all</option>{sectors.map(x => <option key={x}>{x}</option>)}</select></label><label className="btn py-[5px]">Links since<select value={since} onChange={e => setSince(e.target.value)} className="bg-panel outline-none"><option value="">always</option><option value={new Date(Date.now() - 92 * 864e5).toISOString().slice(0, 10)}>last 3 months</option>{[...Array(9)].map((_, i) => <option key={i} value={String(year - i)}>{year - i}</option>)}</select></label><button className="btn" onClick={() => go({ view: "table" })}><Table2 size={14} />Table</button><button className="btn" onClick={() => graph.current.refit()}><Maximize size={14} />Fit</button></div>
      <AnimatePresence>{fresh > 0 && <motion.button initial={{ opacity: 0, y: -20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -20 }} onClick={() => view("home")} className="glass absolute top-14 left-1/2 -translate-x-1/2 px-4 py-1.5 font-semibold text-copper">{fresh} new {fresh === 1 ? "story" : "stories"}</motion.button>}</AnimatePresence>
      {tip && <div className="glass pointer-events-none absolute z-20 max-w-80 px-4 py-2.5 text-[13px]" style={{ left: Math.min(tip.x + 14, (cv.current?.clientWidth || 900) - 330), top: Math.min(tip.y + 14, (cv.current?.clientHeight || 600) - 100) }}>{tip.n.name}<div className="dim">{[KIND[tip.n.kind], tip.n.about.source, day(tip.n.about.when)].filter(Boolean).join(" · ")}</div>{tip.l?.slice(0, 3).map((x, i) => <div key={i} className="mt-0.5 text-[12px] text-ink2">{x.says}{x.label && ": " + x.label}{x.means && ` (${x.means})`}</div>)}</div>}
      <div className="dim absolute bottom-[4.6rem] left-6">{where}</div>
      <AskBar value={question} set={setQuestion} ask={ask} busy={talk.busy} stop={talk.stop} input={input} />
      <AnimatePresence>{(!ready || ended) && <motion.div exit={{ opacity: 0 }} className="absolute inset-0 z-20 grid place-items-center bg-bg p-6 text-center text-ink2">{ended ? "The page has ended. Open Research in delta again." : s?.making ? `The graph is being made for the first time, about 10 minutes: ${s.making}` : s?.error || <div className="size-14 animate-spin rounded-full border-2 border-copper border-t-transparent" aria-label="Opening the graph" />}</motion.div>}</AnimatePresence>
    </main>
    {now.view === "desk" && <div className="absolute inset-x-0 bottom-0 z-20 bg-[linear-gradient(160deg,#0d1433,#0a0e22_60%,#120f2e)]" style={{ top: "var(--head)" }}><div className="pointer-events-none absolute -top-40 left-[10%] size-[520px] rounded-full bg-[#3b4cc0]/25 blur-[120px]" /><div className="pointer-events-none absolute right-[5%] bottom-[-10%] size-[480px] rounded-full bg-[#7b4cc0]/20 blur-[120px]" /><div className="relative h-full"><Desk s={s} /></div></div>}
    {/* Personal portfolio stays drawn once opened, hidden on other tabs: it comes back at once (Nik: "Make it super fast") */}
    <div hidden={now.view !== "personal"} className="absolute inset-x-0 bottom-0 z-20 bg-[linear-gradient(160deg,#0d1433,#0a0e22_60%,#120f2e)]" style={{ top: "var(--head)" }}><div className="pointer-events-none absolute -top-40 left-[10%] size-[520px] rounded-full bg-[#3b4cc0]/25 blur-[120px]" /><div className="pointer-events-none absolute right-[5%] bottom-[-10%] size-[480px] rounded-full bg-[#7b4cc0]/20 blur-[120px]" /><div className="relative h-full"><Personal s={s} /></div></div>
    {lab && <div hidden={now.view !== "lab"} className="absolute inset-x-0 bottom-0 z-20 bg-bg" style={{ top: "var(--head)" }}><Lab /></div>}
    <aside className="relative min-h-0 p-3 md:pl-1">
      <div onPointerDown={drag} className="absolute inset-y-0 -left-1 z-20 hidden w-[5px] cursor-col-resize transition-colors hover:bg-copper/50 md:block" aria-hidden="true" />
      <div ref={side} className={"h-full rounded-[14px] border border-rim bg-well px-5 pt-5 " + (newsOnly ? "flex flex-col overflow-hidden" : "overflow-auto pb-8")}>
        {now.id == null && ONGLOBE.has(now.view) && <div role="tablist" aria-label="Map and news" className="-mx-1 mb-3 flex flex-wrap gap-1">{PARTS.map(([v, t, I]) => <button key={v} role="tab" aria-selected={now.view === v} onClick={() => view(v)} className={"flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[12.5px] transition " + (now.view === v ? "bg-white/10 text-ink" : "text-ink3 hover:bg-white/[0.05] hover:text-ink")}><I size={13} />{t}</button>)}</div>}
        {past.length > 0 && <button onClick={back} className="dim mb-2 inline-flex items-center gap-1 self-start hover:text-ink"><ArrowLeft size={13} />Back</button>}
        <motion.div key={now.id ?? now.view} initial={{ opacity: 0, x: 18 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: .22, ease: "easeOut" }} className={newsOnly ? "flex min-h-0 flex-1 flex-col" : ""}>
          {now.id != null ? <Profile id={now.id} open={open} show={show} ask={suggest} /> : now.view === "home" ? <Latest news={news} open={open} /> : now.view === "mine" ? <Mine open={open} /> : now.view === "pulls" ? <Pulls open={open} again={Math.floor(again / 3)} /> : now.view === "leads" ? <Patterns show={show} /> : now.view === "moves" ? <Moves open={open} /> : now.view === "about" ? <About s={s} />
            : now.view === "table" ? <><h2 className="text-[27px]">Entries in the graph now</h2>{[...N].sort((a, b) => b.deg - a.deg).map(n => <Row key={n.id} className="flex items-baseline gap-2"><Icon kind={n.kind} /><button className="name min-w-0 flex-1" onClick={() => open(n.id)}>{n.name}</button><span className="dim">{n.deg} here</span></Row>)}<h2 className="mt-5 text-lg font-semibold">Links</h2>{graph.current.links.slice(0, 400).map((l, i) => <Row key={i}>{l.source.name} – {l.target.name}<div className="dim">{l.all.map(x => [x.says, x.label, x.means, x.amount ? inr(x.amount) : "", day(x.last)].filter(Boolean).join(", ")).join("; ")}</div></Row>)}</>
              : talk.list.length ? talk.list.map(x => <Answer key={x.id} x={x} open={open} show={show} />) : <><h2 className="text-[27px]">Ask me anything</h2><p className="dim mt-0.5">About one name, two names, or the whole market.</p><div className="mt-3 grid gap-2">{SUGGEST.map(q => <button key={q} onClick={() => ask(q, false)} className="btn justify-start py-2.5 text-left">{q}</button>)}</div></>}
        </motion.div>
      </div>
    </aside>
  </div></MotionConfig>;
}
createRoot(document.getElementById("app")).render(<App />);
