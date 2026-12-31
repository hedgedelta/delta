import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { Change, H, Pct, tint, Icon, Note, Row, Source, Wait, day, get, num, post } from "./bits.jsx";
import { Lead, Tabs, Tested, Way } from "./profile.jsx";

const useGet = (path, again) => { const [x, set] = useState(), [wrong, fail] = useState(); useEffect(() => { let on = true; get(path).then(r => on && set(r)).catch(e => on && fail(e)); return () => { on = false; }; }, [path, again]); return [x, wrong]; };
const Title = ({ children, sub }) => <><h2 className="text-[27px]">{children}</h2>{sub && <p className="dim mt-0.5">{sub}</p>}</>;
const Wrong = ({ e }) => <Note>That did not work: {e.message}</Note>;

export function Latest({ news, open }) {
  return <><Title sub="Click an entry for everything on it. Double-click one on the globe to centre it.">Latest news</Title>
    <div tabIndex={0} role="region" aria-label="News list" className="mt-3 -mr-3 min-h-0 flex-1 overflow-y-auto overscroll-contain border-t border-edge pr-3">{news.slice(0, 80).map((x, i) => <motion.div key={x.about.link || x.id} initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: Math.min(i, 14) * .025 }}><Row className="flex gap-3"><span className={"grid size-9 shrink-0 place-items-center rounded-[9px] border border-edge text-[11px] " + (x.about.tone > 0 ? "text-up" : x.about.tone < 0 ? "text-down" : "text-ink3")} aria-label={x.about.tone ? (x.about.tone > 0 ? "good news" : "bad news") : "neutral"} title={x.about.tone ? (x.about.tone > 0 ? "Good news for the companies in it" : "Bad news for the companies in it") : "Not judged, or no clear effect"}>{x.about.tone ? (x.about.tone > 0 ? "▲" : "▼") : "·"}</span><div><button className="name" onClick={() => open(x.id)}>{x.name}</button><Source at={x.about.when} source={x.about.source} link={x.about.link} /></div></Row></motion.div>)}</div></>;
}

// Each of the user's portfolios: its shares (click one to centre it on the globe) and the latest stories and filings about them.
export function Mine({ open }) {
  const [x, setX] = useState(null), [wrong, setWrong] = useState(""), [pick, setPick] = useState(() => localStorage.getItem("minePick") || "");
  useEffect(() => { get("folio/news").then(setX).catch(e => setWrong(e.message)); }, []);
  if (wrong) return <Note>{wrong}</Note>; if (!x) return <Wait />;
  if (!x.portfolios.length) return <><Title sub="The same portfolios as in the terminal and in Papers and strategies.">My portfolios</Title><p className="dim mt-3">No portfolio yet. Make one in Papers and strategies, or in the terminal with portfolio create.</p></>;
  const p = x.portfolios.find(y => y.name === pick) || x.portfolios[0], choose = n => { setPick(n); localStorage.setItem("minePick", n); };
  return <><Title sub="Your portfolios' shares, and the latest news and filings that name them. Click a share to centre it on the globe.">My portfolios</Title>
    <div className="mt-2 flex flex-wrap gap-1.5">{x.portfolios.map(y => <button key={y.name} onClick={() => choose(y.name)} className={"rounded-full px-3 py-1 text-[12.5px] transition " + (y.name === p.name ? "bg-copper/20 text-copper" : "bg-white/[0.04] text-ink3 hover:text-ink")}>{y.name}</button>)}</div>
    <div className="mt-3 flex flex-wrap gap-1.5">{p.holdings.map(h => <button key={h.ticker} disabled={h.id == null} onClick={() => open(h.id)} title={h.name} className="rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[12px] hover:border-copper/50 disabled:opacity-50">{h.ticker}</button>)}</div>
    <div tabIndex={0} role="region" aria-label="News about your portfolio" className="mt-3 -mr-3 min-h-0 flex-1 overflow-y-auto overscroll-contain border-t border-edge pr-3">{p.news.length ? p.news.map(n => <Row key={n.id} className="flex gap-3"><span className={"grid size-9 shrink-0 place-items-center rounded-[9px] border border-edge text-[11px] " + (n.about.tone > 0 ? "text-up" : n.about.tone < 0 ? "text-down" : "text-ink3")}>{n.about.tone ? (n.about.tone > 0 ? "▲" : "▼") : "·"}</span><div className="min-w-0"><button className="name" onClick={() => open(n.id)}>{n.name}</button><div className="mt-0.5 flex flex-wrap items-center gap-1.5">{n.holds.map(t => <span key={t} className="rounded bg-copper/10 px-1.5 font-mono text-[11px] text-copper">{t}</span>)}<Source at={n.about.when} source={n.about.source} link={n.about.link} /></div></div></Row>) : <p className="dim mt-3">No story or filing about these shares in the graph yet.</p>}</div></>;
}

export function Pulls({ open, again }) {
  const [x, wrong] = useGet("pulls", again); if (wrong) return <Wrong e={wrong} />; if (!x) return <Wait />;
  const row = r => <Row key={r.id}><div className="flex flex-wrap items-center gap-2"><button className="name font-semibold" onClick={() => open(r.id)}>{r.name}</button><Way v={r.news}>news {r.good} good, {r.bad} bad</Way>{r.change != null && !r.late && <Way v={r.price}><span>price <Pct v={r.change} /></span></Way>}</div><p className="dim mt-1">{tint(r.says)}</p>{r.top.map(s => <div key={s.id} className="mt-1 flex gap-2 text-[13px]"><span className={s.effect > 0 ? "text-up" : "text-down"}>{s.effect > 0 ? "▲" : "▼"}</span><div><button className="name" onClick={() => open(s.id)}>{s.title}</button> <span className="dim">{day(s.at)}</span></div></div>)}</Row>;
  const R = x.rows, set = f => () => { const rows = R.filter(f); return rows.length ? rows.slice(0, 80).map(row) : <p className="dim mt-3">None now</p>; }, c = x.check;
  return <><Title sub="Stories of the last ten days that tell of an event, beside the price against the market since about a week ago.">Is the news pushing prices up or down?</Title>
    {x.left > 0 && <Note>The local model still has {num(x.left)} stories to judge, the newest first.</Note>}
    <Note>{c ? `Checked so far: on the day of a good or bad story, the share went the same way against the market in ${(c.agreed * 100).toFixed(0)}% of ${num(c.many)} cases. A coin gets 50%.` : "There are too few stories with a price on the day after them to check how often this is right."} The same way does not prove that the news was the cause.</Note>
    <Tabs id="pull" items={[["up", "Pulling up", set(r => r.news > 0 && r.price > 0)], ["down", "Pulling down", set(r => r.news < 0 && r.price < 0)], ["odd", "Price goes against the news", set(r => r.news && r.price === -r.news)], ["wait", "No effect seen yet", set(r => r.news && !r.price)], ["mixed", "Unclear", set(r => !r.news)]]} /></>;
}

const LEADS = { round: "Money that goes round", ring: "Trading with each other", timing: "Insider trades before results", rating: "Sold before a rating cut", pledge: "Pledged shares taken" };
export function Patterns({ show }) {
  const [x, wrong] = useGet("leads"); if (wrong) return <Wrong e={wrong} />; if (!x) return <Wait />;
  return <><Title>Patterns worth a look</Title><Note>These come from public filings. None of them proves anything wrong: read the evidence and the other explanations.</Note>
    <Tabs id="leads" items={Object.entries(LEADS).filter(([k]) => x.some(y => y.kind === k)).map(([k, t]) => [k, t, () => x.filter(y => y.kind === k).slice(0, 80).map((y, i) => <Lead key={i} x={y} show={show} />)])} /></>;
}

export function Moves({ open }) {
  const [x, wrong] = useGet("moves"); if (wrong) return <Wrong e={wrong} />; if (!x) return <Wait />;
  const row = r => <Row key={r.id}><button className="name" onClick={() => open(r.id)}>{tint(r.name)}</button>{r.around.length ? r.around.map(o => <div key={o.id} className="mt-1 flex items-baseline gap-2"><Icon kind={o.kind} size={12} /><button className="name text-[13px] text-ink2" onClick={() => open(o.id)}>{o.name}</button></div>) : <p className="dim">No story or filing within days of it</p>}</Row>;
  const strong = x.filter(r => r.kind === "move");
  return <><Title sub="Each with the news and filings from three days before to two days after.">Price moves of the last weeks</Title>
    <Tabs id="moves" items={[["news", "With news or filings", () => strong.filter(r => r.around.length).slice(0, 120).map(row)], ["none", "Without", () => strong.filter(r => !r.around.length).slice(0, 120).map(row)], ["pay", "Dividends, bonuses, splits", () => x.filter(r => r.kind === "action").slice(0, 150).map(row)]]} /></>;
}

export function About({ s }) {
  const [f] = useGet("tested"), [text, set] = useState(null), t = s?.tested || {}, c = s?.count || {}, [on, setOn] = useState(s?.reading);
  return <><Title sub={s && "Made " + day(s.made)}>About HedgeDelta Research</Title>
    <table className="mt-2 w-full"><tbody>{[["Companies", c.company], ["People", c.person], ["Firms, funds and public bodies", c.firm], ["Infrastructure projects", c.project], ["Stories", c.news], ["Filings and board meetings", (c.filing || 0) + (c.meeting || 0)], ["Dates of board and committee meetings", s?.meetings], ["Links", s?.links], ["Patterns", s?.leads]].map(([k, v]) => <tr key={k} className="border-b border-edge/50"><td className="py-1">{k}</td><td className="text-right tabular-nums">{num(v)}</td></tr>)}</tbody></table>
    <H>The green and red lines</H><p>To a share or sector, a line shows how closely the prices moved together over the last year, after taking out what the whole market did. To a story, it shows good or bad news.</p>
    <H>The graph network</H>{t.auc ? <><p>It was tested on {num(t.tested)} links first seen after {day(t.since)}, which it had not been shown. Of a real and a made-up link it picks the real one in {(t.auc * 100).toFixed(1)}% of cases. Counting shared contacts, the simple way, gets {(t.auc_common * 100).toFixed(1)}%, and a coin 50%.</p>
      <table className="mt-2 w-full text-[13px]"><tbody>{Object.entries(t.by_kind || {}).map(([k, v]) => <tr key={k} className="border-b border-edge/50"><td className="py-1">{k}</td><td className="text-right tabular-nums">{num(v[0])} tested</td><td className="text-right tabular-nums">{(v[1] * 100).toFixed(0)}% right</td></tr>)}</tbody></table></> : <p>It is not trained yet.</p>}
    {f && <Tested h={f.horizons} />}
    <p className="dim mt-3">The network and the forecast learn only from prices, filings and deals, never from the stories of the papers. The local model reads the news on this computer. For research, not investment advice.</p>
    <div className="mt-3 flex gap-2"><button className="btn" onClick={async () => { const x = await (await post("reading", { on: !on })).json(); setOn(x.reading); }}>{on ? "Pause reading" : "Go on reading"}</button><button className="btn" disabled={!!text} onClick={async () => { await post("rebuild", {}); set("Making it again, about 10 minutes"); }}>{text || "Make the graph again"}</button></div></>;
}
