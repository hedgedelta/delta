import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Check, LoaderCircle, SendHorizontal, Square } from "lucide-react";
import { H, Row, Source, post, tint } from "./bits.jsx";

export const SUGGEST = ["Is Reliance undervalued?", "Why is SpiceJet down?", "Relationship between JSW Steel and JSW Energy", "Is the news pushing prices up or down?", "Where will TCS be in 30 days?", "Which companies move money in circles?"];

// One question at a time: a new one stops the one before. Every answer stays in the list.
export function useAsk(onFound) {
  const [list, set] = useState([]), run = useRef(null), n = useRef(0);
  const change = (id, f) => set(l => l.map(x => x.id === id ? { ...x, ...(typeof f === "function" ? f(x) : f) } : x));
  const stop = () => { run.current?.ctl.abort(); };
  const ask = async (q, deep) => {
    stop();
    const id = ++n.current, ctl = new AbortController(), mine = run.current = { ctl }; let raw = "";
    set(l => [...l.slice(-11), { id, q, steps: [], text: "", began: Date.now(), busy: true }]);
    try {
      const r = await post("ask", { q, deep }, ctl.signal); if (!r.ok) { const x = await r.json(); throw new Error(x.error || x.wait || "No answer"); }
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true }); let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const x = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
          if (x.step) change(id, o => ({ steps: [...o.steps, x.step] }));
          if (x.thought) change(id, { thought: x.thought });
          if (x.found) { change(id, { found: x.found }); onFound(x.found); }
          if (x.word) { raw += x.word; change(id, { text: raw }); }
          if (x.done) change(id, { text: x.done.text, model: x.done.model });
          if (x.error) change(id, { wrong: x.error });
        }
      }
    } catch (e) { change(id, { wrong: e.name === "AbortError" ? "Stopped" : e.message }); }
    finally { change(id, o => ({ busy: false, took: Date.now() - o.began })); if (run.current === mine) run.current = null; }
  };
  return { list, ask, stop, busy: list.some(x => x.busy) };
}

function Clock({ from }) { const [, tick] = useState(0); useEffect(() => { const t = setInterval(() => tick(x => x + 1), 200); return () => clearInterval(t); }, []); return <span className="tabular-nums">{((Date.now() - from) / 1000).toFixed(1)} s</span>; }

export function Answer({ x, open, show }) {
  const go = n => { const r = document.getElementById(`e${x.id}-${n}`); if (!r) return; r.closest("details")?.setAttribute("open", ""); r.scrollIntoView({ block: "center", behavior: "smooth" }); r.animate([{ background: "#a9b8ff40" }, { background: "transparent" }], 1600); };
  const f = x.found, by = new Map(); (f?.evidence || []).forEach(r => { if (!by.has(r.group)) by.set(r.group, []); by.get(r.group).push(r); });
  return <motion.section initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} className="mb-6">
    <div className="ml-6 rounded-[14px] rounded-br-[4px] border border-rim bg-panel px-4 py-2.5 text-[15px]">{x.q}</div>
    {(x.busy || !x.text) && <ul className="mt-3 space-y-1 text-[13px]" role="status">{x.steps.map((s, i) => { const last = x.busy && i === x.steps.length - 1; return <motion.li key={i} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} className={"flex items-center gap-2 " + (last ? "text-ink" : "text-ink3")}>{last ? <LoaderCircle size={14} className="animate-spin text-copper" /> : <Check size={14} />}{s}{last && x.thought > 0 && !x.text && <span className="dim">{x.thought} words thought</span>}</motion.li>; })}{x.busy && <li className="dim pl-6"><Clock from={x.began} /></li>}</ul>}
    {x.wrong && <p className="mt-2 text-ink2">{x.wrong === "Stopped" || x.wrong.startsWith("a newer") ? "Stopped." : "That did not work: " + x.wrong}</p>}
    {x.text && <div className="mt-3 text-[15px] leading-relaxed whitespace-pre-wrap" aria-live="off">{x.text.split(/(\[\d+\])/).map((s, i) => { const m = /^\[(\d+)\]$/.exec(s); return m ? <button key={i} onClick={() => go(m[1])} title={f?.evidence[m[1] - 1]?.text} className="mx-px rounded bg-raise px-1 align-[2px] text-[11px] text-ink2 transition hover:bg-copper hover:text-bg">{m[1]}</button> : <span key={i}>{tint(s.replace(/\*\*/g, ""))}</span>; })}{x.busy && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-copper align-[-2px]" />}</div>}
    {!x.busy && x.text && <p className="dim mt-2">{x.model ? `Put into words by ${x.model} on this computer in ${(x.took / 1000).toFixed(0)} seconds. It can be wrong, so check the numbered evidence.` : ""}</p>}
    {f?.names.filter(n => n.found && n.others.length).map(n => <p key={n.asked} className="dim mt-1">"{n.asked}" was read as <button className="name" onClick={() => open(n.found.id)}>{n.found.name}</button>. Others: {n.others.slice(0, 3).map((o, i) => <span key={o.id}>{i ? ", " : ""}<button className="name" onClick={() => open(o.id)}>{o.name}</button></span>)}</p>)}
    {f?.evidence.length > 0 && <><H more={f.evidence.length}>{f.focus.length > 1 ? "Every connection that was found" : "What was found"}</H>
      {[...by].map(([g, rs], k) => <details key={g} open={k < 4} className="border-b border-edge/50 py-1.5"><summary className="cursor-pointer text-[13px]">{g} <span className="dim">{rs.length}</span></summary>{rs.map(r => <div key={r.n} id={`e${x.id}-${r.n}`} className="mt-1.5 rounded-md px-1.5 py-1 wrap-anywhere"><p><span className="dim">{r.n}</span> {tint(r.text)}</p>{r.sources.slice(0, 3).map((s, i) => <Source key={i} {...s} />)}{r.nodes.length > 1 && <button className="btn mt-1 px-2 py-0.5 text-[12px]" onClick={() => show(r.nodes, "")}>Show</button>}</div>)}</details>)}</>}
    {f?.not_found.length > 0 && <><H>Looked for and not found</H>{f.not_found.map((t, i) => <p key={i} className="dim my-0.5">{t}</p>)}</>}
  </motion.section>;
}

export function AskBar({ value, set, ask, busy, stop, input }) {
  const [deep, setDeep] = useState(false), [near, setNear] = useState(false);
  return <form onSubmit={e => { e.preventDefault(); const q = value.trim(); if (q) { ask(q, deep); set(""); } }} onFocus={() => setNear(true)} onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setNear(false); }} className="absolute inset-x-3 bottom-3 z-10 mx-auto max-w-3xl">
    <AnimatePresence>{near && !value && <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }} className="mb-2 flex flex-wrap gap-1.5">{SUGGEST.map((s, i) => <motion.button key={s} type="button" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * .03 }} onClick={() => { ask(s, deep); setNear(false); }} className="rounded-md border border-rim bg-panel px-2.5 py-1 text-[12px] text-ink2 transition hover:border-copper hover:text-ink">{s}</motion.button>)}</motion.div>}</AnimatePresence>
    <div className={"relative overflow-hidden rounded-[14px] p-px shadow-[0_30px_60px_-30px_#000]"}>
      <div className={"absolute top-1/2 left-1/2 -mt-[450px] -ml-[450px] size-[900px] bg-[conic-gradient(from_0deg,#363c48,#a9b8ff,#363c48,#363c48,#363c48)] motion-safe:animate-[spin_7s_linear_infinite] " + (near || busy ? "opacity-100" : "opacity-60")} style={busy ? { animationDuration: "1.6s" } : undefined} />
      <div className="relative flex items-center gap-2 rounded-[13px] bg-panel p-1.5 pl-4">
        <input ref={input} value={value} onChange={e => set(e.target.value)} maxLength={600} autoComplete="off" aria-label="Ask me anything" placeholder="Ask me anything" className="min-w-0 flex-1 bg-transparent py-1.5 text-[15px] outline-none placeholder:text-ink3" />
        <button type="button" role="switch" aria-checked={deep} onClick={() => setDeep(!deep)} title="Slower, about half a minute" className="flex items-center gap-1.5 text-[12px] whitespace-nowrap text-ink2"><span className={"flex h-4 w-7 rounded-full p-0.5 transition-colors " + (deep ? "justify-end bg-copper" : "bg-edge")}><motion.span layout className={"size-3 rounded-full " + (deep ? "bg-bg" : "bg-ink")} /></span>Think longer</button>
        {busy && !value ? <button type="button" onClick={stop} className="btn px-4 py-2"><Square size={14} />Stop</button> : <button disabled={!value.trim()} className="btn main-btn px-4 py-2"><SendHorizontal size={15} />Ask</button>}
      </div>
    </div>
  </form>;
}
