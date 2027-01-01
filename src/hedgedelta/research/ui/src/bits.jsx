import { useEffect, useRef } from "react";
import { shape, COLOR } from "./graph.js";

export const KIND = { company: "Company", person: "Person", firm: "Firm, fund or public body", project: "Infrastructure project", news: "News", market: "Sector or market", move: "Strong price move", action: "Dividend, bonus or split", meeting: "Board meeting", filing: "Filing", sector: "Sector", signal: "Signal the papers study" };
// What the server put into the page: the last globe and news, so that there is something to see before the graph is open. Their numbers are from the last time: below zero until asked for by name.
const START = window.START || {}, was = id => typeof id === "number" && !START.live ? -1 - id : id;
export const begin = { live: !!START.live, last: START.last, id: was(START.id), news: (START.news || []).map(n => ({ ...n, id: was(n.id) })), globe: START.globe && { nodes: START.globe.nodes.map(n => ({ ...n, id: was(n.id) })), links: START.globe.links.map(l => ({ ...l, a: was(l.a), b: was(l.b) })) } };
const soon = () => new Promise(r => setTimeout(r, 150));
export const real = async id => {
  if (!(id < 0)) return id;
  const n = [...begin.news, ...(begin.globe?.nodes || [])].find(x => x.id === id), r = await get("search", { q: (n.ticker && n.kind === "company" ? n.ticker : n.name).slice(0, 100) });
  return (r.find(x => x.name === n.name) || r[0])?.id;
};
// Who opened the page: delta puts a ticket in the address (#t=...); it is kept here and sent with each question, never shown.
const hashT = new URLSearchParams(location.hash.slice(1)).get("t");
if (hashT) { try { localStorage.setItem("who", hashT); } catch { /* private window */ } history.replaceState(null, "", location.pathname + location.search + location.hash.replace(/(^#|&)t=[^&]*/, "").replace(/^#&/, "#").replace(/^#$/, "")); }
const who = () => { try { return localStorage.getItem("who") || hashT || ""; } catch { return hashT || ""; } };
export const get = async (path, q = {}) => {
  const u = path + (Object.keys(q).length ? "?" + new URLSearchParams(q) : ""), h = { headers: { "X-Who": who() } }; let r = await fetch(u, h), x = await r.json();
  while (r.status === 503 && begin.globe) { await soon(); r = await fetch(u, h); x = await r.json(); }
  if (!r.ok) throw Object.assign(new Error(x.error || x.wait || "No answer"), x);
  return x;
};
export const post = async (path, body, signal) => {
  const ask = () => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Who": who() }, body: JSON.stringify(body), signal }); let r = await ask();
  while (r.status === 503 && begin.globe) { await soon(); r = await ask(); }
  return r;
};
export const day = d => { if (!d) return ""; const x = new Date(String(d).slice(0, 10) + "T00:00"); return isNaN(x) ? String(d) : x.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }); };
export const num = v => (v || 0).toLocaleString("en-IN");
export const inr = v => {
  if (v == null) return "";
  const c = Math.abs(v) / 1e7;
  return "₹" + (c >= 1e5 ? (v / 1e12).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " lakh crore" : c >= 0.01 ? (v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: c >= 10 ? 0 : 2 }) + " crore" : v.toLocaleString("en-IN", { maximumFractionDigits: 0 }));
};
export const web = u => /^https?:/.test(u || "");

export function Icon({ kind, size = 14 }) {
  const ref = useRef();
  useEffect(() => { const c = ref.current.getContext("2d"); c.clearRect(0, 0, 32, 32); shape(c, kind, 16, 16, 11); c.fillStyle = COLOR[kind]; c.fill(); }, [kind]);
  return <canvas ref={ref} width={32} height={32} role="img" aria-label={KIND[kind]} style={{ width: size, height: size }} className="shrink-0" />;
}
// Gains are green and losses red on every tab. A zero, and an amount that is neither (a price, a size), keeps the colour of the text.
export const tone = v => v == null || Math.abs(v) < .00005 ? "" : v > 0 ? "text-up" : "text-down";
export const Gain = ({ v, children }) => <span className={"tabular-nums " + tone(v)}>{children}</span>;
export const Pct = ({ v, n = 1 }) => v == null ? "–" : <Gain v={+(v * 100).toFixed(n) / 100}>{(v > 0 ? "+" : "") + (v * 100).toFixed(n)}%</Gain>;
export const tint = t => typeof t !== "string" ? t : t.split(/((?<![\w.])[+-]\d[\d,.]*%)/).map((x, i) => i % 2 ? <Gain key={i} v={parseFloat(x.replace(/,/g, "")) / 100}>{x}</Gain> : x);
export const Change = ({ v }) => v == null ? null : <span className={"tabular-nums whitespace-nowrap " + (Math.abs(v) < .0005 ? "" : tone(v))}><span className="text-[10px]">{Math.abs(v) < .0005 ? "●" : v > 0 ? "▲" : "▼"}</span> {(v >= .0005 ? "+" : "") + (Math.abs(v) < .0005 ? 0 : v * 100).toFixed(1)}%</span>;
export const Source = ({ at, source, link }) => <div className="dim">{[day(at), source].filter(Boolean).join(" · ")}{web(link) && <>{at || source ? " · " : ""}<a href={link} target="_blank" rel="noopener noreferrer" className="text-ink2 underline underline-offset-2 hover:text-ink">open source</a></>}</div>;
export const money = f => f.text + (f.amount && !/₹/.test(f.text) ? ", " + inr(f.amount) : "");
export const H = ({ children, more }) => <h3 className="mt-6 mb-1.5 flex items-baseline gap-2 text-[15px] font-semibold">{children}{more != null && <span className="dim font-normal">{more}</span>}</h3>;
export const Row = ({ children, ...p }) => <div {...p} className={"border-b border-edge py-3 wrap-anywhere " + (p.className || "")}>{children}</div>;
export const Note = ({ children }) => <div className="my-2.5 border-l-2 border-copper/70 py-0.5 pl-3.5 text-[13px] text-ink2">{children}</div>;
export const Wait = () => <div className="space-y-3 pt-2" aria-label="Loading">{[80, 55, 95, 70, 88].map((w, i) => <div key={i} className="h-4 animate-pulse rounded bg-raise" style={{ width: w + "%", animationDelay: i * 90 + "ms" }} />)}</div>;
