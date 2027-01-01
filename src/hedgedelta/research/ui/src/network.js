// The map of connections, in place of the globe (Nik, 1 Jan 2027), drawn the way science maps are (Nik's VOSviewer pictures): every name a
// round dot sized by its ties, each sector in its own colour, companies in the full shade, news lighter, funds, people and projects in a
// deeper shade of the sector they are most tied to; thin curved ties in the colour of where they start, see-through, so the dense middle
// reads as a cloud. Words grow with the weight of the name. The layout settles before your eyes (ForceAtlas2, a little each frame), and a
// dot can be dragged: the others follow. Drawn with WebGL (sigma), so a thousand dots stay smooth.
// Same calls as the globe had: show, set, refit, destroy, nodes, links.
import Graph from "graphology";
import Sigma from "sigma";
import EdgeCurveProgram from "@sigma/edge-curve";
import forceAtlas2 from "graphology-layout-forceatlas2";

export const UP = "#5be3a0", DOWN = "#ff7a86", TIE = "#9fa6cf";
export const way = r => r == null || Math.abs(r) < .1 ? TIE : r > 0 ? UP : DOWN;

// one hue for each sector, spread around the wheel and fixed by the sector's name, so a sector keeps its colour between visits
const HUES = { "Financial Services": 210, "Information Technology": 265, "Capital Goods": 30, "Healthcare": 140, "Fast Moving Consumer Goods": 50,
  "Automobile and Auto Components": 0, "Oil, Gas & Consumable Fuels": 185, "Metals & Mining": 320, "Power": 95, "Chemicals": 300,
  "Consumer Durables": 15, "Consumer Services": 345, "Construction": 75, "Construction Materials": 160, "Realty": 235, "Services": 285,
  "Telecommunication": 195, "Textiles": 335, "Diversified": 115, "Media Entertainment & Publication": 250, "Forest Materials": 105 };
const hueOf = s => { if (!s) return null; if (s in HUES) return HUES[s]; let h = 0; for (const ch of s) h = (h * 31 + ch.charCodeAt(0)) % 360; return h; };
// the drawing takes rgb, not hsl: worked out here
function rgb(h, s, l) { s /= 100; l /= 100; const k = n => (n + h / 30) % 12, a = s * Math.min(l, 1 - l), f = n => Math.round(255 * (l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1))))); return [f(0), f(8), f(4)]; }
const css = ([r, g, b], a = 1) => `rgba(${r},${g},${b},${a})`;
export const shade = (h, kind, a = 1) => css(h == null ? rgb(230, 12, 62) : kind === "news" ? rgb(h, 85, 80) : kind === "company" || kind === "sector" ? rgb(h, 78, 63) : rgb(h, 55, 48), a);
// see-through for the drawing, which adds colours up (its blending takes them premultiplied): each channel times the opacity
const alpha = (c, a) => { const [r, g, b] = c.match(/[\d.]+/g).map(Number); return `rgba(${Math.round(r * a)},${Math.round(g * a)},${Math.round(b * a)},${a})`; };
const FONT = 'Archivo,"Segoe UI",system-ui,sans-serif';
const DIM = "rgba(40,48,92,1)", EDGE_DIM = "rgba(3,4,6,0.05)";

// words: the size grows with the dot; light ink with a thin dark halo, as on the page
function label(c, d) {
  if (!d.label) return;
  const size = Math.round(Math.max(10, Math.min(22, 7 + d.size * 1.05)));
  c.font = `${size > 14 ? 600 : 500} ${size}px ${FONT}`; c.textAlign = "center"; c.lineJoin = "round";
  c.lineWidth = 3; c.strokeStyle = "rgba(11,16,38,.85)"; c.strokeText(d.label, d.x, d.y + size / 3);
  c.fillStyle = d.dim ? "#6b739e" : d.ink || "#eef0ff"; c.fillText(d.label, d.x, d.y + size / 3); c.textAlign = "left";
}
function hoverLabel(c, d) {
  d = { ...d, label: d.full || d.label }; const size = 13; c.font = `600 ${size}px ${FONT}`; const w = c.measureText(d.label || "").width;
  c.fillStyle = "rgba(16,22,52,.94)"; c.strokeStyle = d.color; c.lineWidth = 1.2; c.beginPath(); c.roundRect(d.x + d.size + 5, d.y - 12, w + 16, 24, 8); c.fill(); c.stroke();
  c.fillStyle = "#f4f5ff"; c.fillText(d.label || "", d.x + d.size + 13, d.y + 4.5);
  c.beginPath(); c.arc(d.x, d.y, d.size + 2.5, 0, 7); c.strokeStyle = "#f4f5ff"; c.lineWidth = 1.6; c.stroke();
}

export class Network {
  constructor(box, on) {
    Object.assign(this, { box, on, nodes: [], links: [], hidden: new Set(), since: "", picked: null, hover: null, off: false, drag: null, moving: 0,
      g: new Graph({ multi: false, type: "undirected" }) });
    this.sigma = new Sigma(this.g, box, {
      renderLabels: true, labelRenderedSizeThreshold: 8, labelDensity: .55, labelGridCellSize: 80, labelFont: FONT, labelWeight: "600",
      defaultDrawNodeLabel: label, defaultDrawNodeHover: hoverLabel, defaultEdgeType: "curved", edgeProgramClasses: { curved: EdgeCurveProgram },
      minCameraRatio: 0.05, maxCameraRatio: 1, cameraPanBoundaries: { tolerance: 0 },  // the map stays in its frame: no zooming out past the whole map, no panning it away zIndex: true, stagePadding: 56, enableEdgeEvents: false,
      nodeReducer: (k, a) => this.paintNode(k, a), edgeReducer: (k, a) => this.paintEdge(k, a),
    });
    const s = this.sigma;
    box.style.overflow = "hidden";  // nothing drawn outside the map's own box
    box.network = this;  // for checking the page by hand
    s.on("enterNode", ({ node, event }) => { this.hover = node; const n = this.g.getNodeAttributes(node); this.on.hover?.({ x: event.x, y: event.y, n: n.data, l: this.g.edges(node).slice(0, 3).map(e => this.g.getEdgeAttributes(e).data) }); s.refresh({ skipIndexation: true }); box.style.cursor = "grab"; });
    s.on("leaveNode", () => { if (this.drag) return; this.hover = null; this.on.hover?.(null); s.refresh({ skipIndexation: true }); box.style.cursor = ""; });
    s.on("clickNode", ({ node }) => { if (Date.now() - (this.dropped || 0) < 700) return;  // the end of a drag is not a click (it comes late, after the wait for a double click)
      this.picked = node; const d = this.g.getNodeAttribute(node, "data"); s.refresh({ skipIndexation: true }); this.on.open?.(d.id); });
    s.on("doubleClickNode", ({ node, preventSigmaDefault }) => { preventSigmaDefault(); this.on.centre?.(this.g.getNodeAttribute(node, "data").id); });
    s.on("clickStage", () => { this.picked = null; s.refresh({ skipIndexation: true }); });
    // drag a dot: it follows the pointer, the rest of the map eases around it
    s.on("downNode", ({ node }) => { this.drag = node; this.dragged = false; this.g.setNodeAttribute(node, "fixed", true); box.style.cursor = "grabbing"; });
    s.getMouseCaptor().on("mousemovebody", e => {
      if (!this.drag) return;
      // a dragged dot stays inside the frame (20 px from its edges)
      const w = box.clientWidth, h = box.clientHeight;
      const p = s.viewportToGraph({ x: Math.min(w - 20, Math.max(20, e.x)), y: Math.min(h - 20, Math.max(20, e.y)) }); this.g.mergeNodeAttributes(this.drag, { x: p.x, y: p.y }); this.dragged = true;
      e.preventSigmaDefault(); e.original.preventDefault(); e.original.stopPropagation(); s.refresh({ skipIndexation: true }); this.settle(40);
    });
    const up = () => { if (!this.drag) return; this.g.removeNodeAttribute(this.drag, "fixed"); this.drag = null; box.style.cursor = ""; if (this.dragged) this.dropped = Date.now(); this.dragged = false; this.settle(50); };
    s.getMouseCaptor().on("mouseup", up); s.on("upNode", up);
  }
  destroy() { cancelAnimationFrame(this.frame); this.sigma.kill(); }

  // run the layout a few steps each frame for `frames` frames: the map moves into place instead of appearing at once
  settle(frames = 90) {
    this.moving = Math.max(this.moving, frames);
    if (this.frame || this.g.order < 2) return;
    const step = () => {
      forceAtlas2.assign(this.g, { iterations: this.g.order > 600 ? 1 : 2, settings: this.fa });
      this.sigma.refresh();
      this.frame = --this.moving > 0 ? requestAnimationFrame(step) : 0;
    };
    this.frame = requestAnimationFrame(step);
  }

  show(data, { focus = [], picked = null, calm = false } = {}) {
    const g = this.g; g.clear(); cancelAnimationFrame(this.frame); this.frame = 0; this.moving = 0;
    const f = new Set(focus.map(String));
    // short words on the map, as in the pictures: "Tata Steel", not "Tata Steel Limited"; the full name shows on hover and click
    const short = s => String(s || "").replace(/\b(Private|Pvt\.?)\s+(Limited|Ltd\.?)$/i, "").replace(/\s+(Limited|Ltd\.?|LLP|Pvt\.? Ltd\.?|Co\.? Ltd\.?)$/i, "").replace(/\s+(Limited|Ltd\.?)$/i, "").trim();
    for (const n of data.nodes) g.addNode(String(n.id), { label: short(n.name), full: n.name, data: n, size: 2, x: Math.random() * 10, y: Math.random() * 10, kind: n.kind });
    const pairs = new Map();
    for (const l of data.links) {
      const a = String(l.a), b = String(l.b); if (!g.hasNode(a) || !g.hasNode(b) || a === b) continue;
      const k = a < b ? a + "|" + b : b + "|" + a, p = pairs.get(k);
      if (p) { p.all.push(l); p.w += l.w ?? 1; } else pairs.set(k, { a, b, all: [l], w: l.w ?? 1 });
    }
    for (const p of pairs.values()) g.addEdge(p.a, p.b, { weight: Math.log1p(p.w) + .2, size: Math.min(1.4, .3 + Math.log1p(p.w) * .15), data: p.all[0], all: p.all });
    // each dot's sector: its own, else the one most of its ties lead to (news, funds, people, projects)
    const own = k => { const d = g.getNodeAttribute(k, "data"); return d.sector || (d.kind === "sector" ? d.name : null); };
    g.forEachNode(k => {
      let s = own(k);
      if (!s) { const c = new Map(); g.forEachNeighbor(k, (m) => { const t = own(m); if (t) c.set(t, (c.get(t) || 0) + g.getEdgeAttribute(g.edge(k, m), "weight")); }); s = [...c.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || null; }
      g.setNodeAttribute(k, "group", s || "Across sectors");
    });
    const most = Math.max(1, ...g.mapNodes(k => g.degree(k)));
    g.forEachNode((k, a) => {
      const d = g.degree(k), h = hueOf(a.group === "Across sectors" ? null : a.group), color = shade(h, a.kind);
      g.mergeNodeAttributes(k, { deg: d, hue: h, color, ink: h == null ? "#e4e6f5" : css(rgb(h, 90, 88)),
        size: (f.has(k) ? 7 : 2.4) + 15 * Math.pow(d / most, .65) * (a.kind === "sector" || a.kind === "signal" ? .75 : a.kind === "news" ? .6 : 1),
        forceLabel: f.has(k) || d / most > .3 });
    });
    g.forEachEdge((e, a, s, t) => { const from = g.getNodeAttribute(g.degree(s) >= g.degree(t) ? s : t, "color"); g.setEdgeAttribute(e, "color", alpha(from, .3)); });
    // a company is pulled hardest to its own sector, so each sector gathers as one coloured region, as in the pictures
    g.forEachEdge((e, a, s, t) => { if (g.getNodeAttribute(s, "kind") === "sector" || g.getNodeAttribute(t, "kind") === "sector") g.setEdgeAttribute(e, "weight", a.weight * 6 + 4); });
    // compact, like the pictures: strong pull to the middle, ties pull hard, dots keep a little room
    this.fa = { ...forceAtlas2.inferSettings(g), gravity: 1.4, scalingRatio: 9, strongGravityMode: true, barnesHutOptimize: g.order > 250, linLogMode: false,
      adjustSizes: false, edgeWeightInfluence: 1, slowDown: 4 };
    if (g.order > 1) forceAtlas2.assign(g, { iterations: calm ? 380 : 220, settings: this.fa });  // most of the way at once, the rest moves in
    this.picked = picked == null ? null : String(picked); this.hover = null;
    this.nodes = g.mapNodes((k, a) => ({ ...a.data, deg: a.deg, community: a.group }));
    this.links = g.mapEdges((k, a, s, t) => ({ source: g.getNodeAttribute(s, "data"), target: g.getNodeAttribute(t, "data"), all: a.all }));
    this.clusters = this.groups();
    this.sigma.refresh(); this.refit();
    if (!calm) this.settle(110);
  }

  // the sectors on the map, for the legend, each with its colour and heaviest names
  groups() {
    const by = new Map(); this.g.forEachNode((k, a) => { if (!by.has(a.group)) by.set(a.group, []); by.get(a.group).push(a); });
    return [...by.entries()].map(([c, list]) => ({ c, color: shade(list[0].hue, "company"), size: list.length, names: [c] })).sort((a, b) => b.size - a.size);
  }

  near(k) { return k != null && this.g.hasNode(k) ? new Set([k, ...this.g.neighbors(k)]) : null; }
  paintNode(k, a) {
    const r = { ...a }, on = this.near(this.hover ?? this.picked);
    if (this.hidden.has(a.kind) || this.cluster != null && a.group !== this.cluster) { r.hidden = true; return r; }
    if (on && !on.has(k)) { r.color = DIM; r.label = ""; r.zIndex = 0; r.dim = true; }
    else if (on) { r.zIndex = 2; r.forceLabel = true; if (k === (this.hover ?? this.picked)) { r.highlighted = true; r.size = a.size * 1.35; } }
    return r;
  }
  paintEdge(k, a) {
    const r = { ...a }, at = this.hover ?? this.picked, [s, t] = this.g.extremities(k);
    if (this.hidden.has(this.g.getNodeAttribute(s, "kind")) || this.hidden.has(this.g.getNodeAttribute(t, "kind"))) { r.hidden = true; return r; }
    if (this.since && a.data?.last && String(a.data.last) < this.since) { r.hidden = true; return r; }
    if (this.cluster != null && (this.g.getNodeAttribute(s, "group") !== this.cluster || this.g.getNodeAttribute(t, "group") !== this.cluster)) { r.hidden = true; return r; }
    if (at != null) { if (s === at || t === at) { r.color = alpha(this.g.getNodeAttribute(at, "color"), .85); r.size = a.size + .6; r.zIndex = 2; } else r.color = EDGE_DIM; }
    return r;
  }
  set(k, v) { if (k === "picked") v = v == null ? null : String(v); this[k] = v; if (k === "off") return; this.sigma.refresh({ skipIndexation: true }); }
  refit() { this.sigma.getCamera().animatedReset({ duration: 500 }); }
}
