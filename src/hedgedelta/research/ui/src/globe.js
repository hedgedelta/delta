// The globe on a canvas: one name in front, lines over the sphere to all that is tied to it. Green goes with it, red (dashed) against it, grey has no direction.
import { COLOR, shape } from "./graph.js";
import { LAND } from "./land.js";

export const UP = "#45f0a4", DOWN = "#ff5f7a", TIE = "#8a93b8";
export const way = r => r == null || Math.abs(r) < .1 ? TIE : r > 0 ? UP : DOWN;
const FONT = ' Archivo,"Segoe UI",system-ui,sans-serif', RAD = Math.PI / 180;
const at = (away, round) => [Math.sin(away) * Math.cos(round), Math.sin(away) * Math.sin(round), Math.cos(away)];
// The look Nik asked for (30 Dec 2026): the Earth at night from space, golden city lights, orange and white routes arcing over it, a blue rim of air, and stars.
const sphere = (la, lo) => [Math.cos(la * RAD) * Math.sin(lo * RAD), Math.sin(la * RAD), Math.cos(la * RAD) * Math.cos(lo * RAD)];
// turned so that India (22° N, 79° E) faces the viewer at rest: the asked name sits on India, and what is tied to it around, in South Asia
const HOME = { lat: 22 * RAD, lon: 79 };
const home = ([x, y, z]) => [x, y * Math.cos(HOME.lat) - z * Math.sin(HOME.lat), y * Math.sin(HOME.lat) + z * Math.cos(HOME.lat)];
const land = []; for (let i = 0; i < LAND.length; i += 2) land.push(home(sphere(LAND[i] / 10, LAND[i + 1] / 10 - HOME.lon)));
// towns gather in patches, as lights do at night: a smooth wave over the sphere says how lit each place is
const town = ([x, y, z]) => Math.sin(x * 9 + 1) + Math.sin(y * 11 + 2) + Math.sin(z * 8 + 4) + .6 * Math.sin((x + y) * 23) + .5 * Math.sin((y - z) * 31);
// worked out once, not each frame: which dots are towns, and how bright
const TOWN = land.map(d => town(d)), LIT = TOWN.map((v, i) => v > .6 || v > -.2 && i % 3 === 0);
// 120 frames a second: dots of nearly the same brightness are drawn together in one fill, not one by one
const BANDS = 10, bands = () => Array.from({ length: BANDS }, () => []);
const fillBands = (cx, b, alpha, size, color) => { for (let k = 0; k < BANDS; k++) { const L = b[k]; if (!L.length) continue; cx.globalAlpha = alpha(k); cx.fillStyle = color; cx.beginPath(); for (let i = 0; i < L.length; i += 2) cx.rect(L[i] - size / 2, L[i + 1] - size / 2, size, size); cx.fill(); } };
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const web = []; for (let i = 0; i < 150; i++) { const la = Math.asin(2 * rnd() - 1) / RAD, lo = rnd() * 360 - 180; web.push({ p: sphere(la, lo), h: 1.01 + rnd() * .06, warm: rnd() < .16, big: rnd() < .3, ph: rnd() * 7 }); }
const routes = []; for (let k = 0; k < 34; k++) { const i = Math.floor(rnd() * web.length), j = Math.floor(rnd() * web.length), a = web[i].p, b = web[j].p, d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; if (i !== j && d < .6 && d > -.85) routes.push({ i, j, w: Math.acos(d), h: .03 + rnd() * .09, warm: rnd() < .55 }); }
const stars = []; for (let i = 0; i < 320; i++) stars.push({ x: rnd(), y: rnd(), r: rnd() < .04 ? 1.4 : .3 + rnd() * .7, warm: false, ph: rnd() * 7, sp: .5 + rnd() * 1.5 });
// a soft round glow, drawn once and stamped where it is needed
const glow = c => { const s = document.createElement("canvas"); s.width = s.height = 64; const x = s.getContext("2d"), g = x.createRadialGradient(32, 32, 0, 32, 32, 32); g.addColorStop(0, "#ffffff"); g.addColorStop(.12, c); g.addColorStop(.4, c + "55"); g.addColorStop(1, c + "00"); x.fillStyle = g; x.fillRect(0, 0, 64, 64); return s; };
const halos = {}; const halo = c => halos[c] || (halos[c] = glow(c));
let COOL, WARM; const sprites = () => COOL || (COOL = glow("#9fe3ff"), WARM = glow("#ffb340"));

export class Globe {
  constructor(canvas, on) {
    Object.assign(this, { cv: canvas, cx: canvas.getContext("2d"), on, nodes: [], links: [], at: new Map(), focus: new Set(), picked: null, hover: null, hidden: new Set(), since: "", yaw: 0, tilt: -.12, zoom: 1, to: null, drag: null, last: 0, rest: 0, begun: 0, off: false, still: matchMedia("(prefers-reduced-motion: reduce)").matches });
    this.watch = new ResizeObserver(() => this.wake()); this.watch.observe(canvas);
    const h = this.handlers = { pointerdown: e => this.down(e), pointermove: e => this.move(e), pointerup: () => this.up(), pointercancel: () => { this.drag = null; }, dblclick: e => { const n = this.hit(e.offsetX, e.offsetY); if (n) this.on.centre(n.id); }, pointerleave: () => { this.hover = null; this.on.hover(null); this.wake(); }, wheel: e => { e.preventDefault(); this.zoom = Math.max(.6, Math.min(4, this.zoom * Math.exp(-e.deltaY * .0012))); this.wake(); } };
    for (const [k, f] of Object.entries(h)) canvas.addEventListener(k, f, { passive: false });
    this.seen = () => { if (!document.hidden) this.wake(); }; document.addEventListener("visibilitychange", this.seen);
  }
  destroy() { cancelAnimationFrame(this.frame); this.watch.disconnect(); document.removeEventListener("visibilitychange", this.seen); for (const [k, f] of Object.entries(this.handlers)) this.cv.removeEventListener(k, f); }

  show(g, { focus = [], picked = null, calm = false } = {}) {
    const old = this.at;
    this.focus = new Set(focus); this.picked = picked; this.hover = null;
    this.nodes = g.nodes.map(n => ({ ...n, deg: 0, sum: 0, weight: 0 })); this.at = new Map(this.nodes.map(n => [n.id, n]));
    const pairs = new Map(), seen = new Set();
    for (const l of g.links) {
      if (!this.at.has(l.a) || !this.at.has(l.b) || seen.has(l.id)) continue;
      seen.add(l.id); const k = [l.a, l.b].map(String).sort().join("|");
      if (!pairs.has(k)) pairs.set(k, { source: this.at.get(l.a), target: this.at.get(l.b), all: [], phase: Math.random() });
      pairs.get(k).all.push(l);
    }
    this.links = [...pairs.values()];
    for (const l of this.links) {
      const r = l.all.map(x => x.r).filter(x => x != null); l.r = r.length ? r.reduce((a, b) => Math.abs(a) > Math.abs(b) ? a : b) : null; l.color = way(l.r);
      for (const [n, o] of [[l.source, l.target], [l.target, l.source]]) { n.deg++; if (this.focus.has(o.id)) { n.weight += 1; if (Math.abs(l.r || 0) >= .1) n.sum += l.r; } }
    }
    // the asked names in front; what goes with them to the right, what goes against them to the left, ties without a direction above and below
    const mid = this.nodes.filter(n => this.focus.has(n.id)), rest = this.nodes.filter(n => !this.focus.has(n.id));
    mid.forEach((n, i) => { n.p = mid.length < 2 ? at(0, 0) : at(.12, Math.PI + i / mid.length * 2 * Math.PI); });
    const parts = [rest.filter(n => n.sum > 0), rest.filter(n => !n.sum), rest.filter(n => n.sum < 0)], share = parts.map(p => p.length ? Math.max(p.length / rest.length, .16) : 0), all = share.reduce((a, b) => a + b, 0) || 1, wide = share.map(x => x / all * 2 * Math.PI);
    const place = (list, from, width) => { const m = list.length, rings = Math.max(1, Math.min(4, Math.ceil(m / 5))); list.forEach((n, i) => { const ring = i % rings, k = Math.floor(i / rings), c = Math.ceil((m - ring) / rings); n.p = at((13 + ring * 6.5) * RAD, from + (k + .3 + .4 * ring / rings) / c * width); }); };
    parts[0].sort((a, b) => b.sum - a.sum); parts[2].sort((a, b) => a.sum - b.sum);
    place(parts[0], -wide[0] / 2, wide[0]); place(parts[1].filter((_, i) => i % 2), wide[0] / 2, wide[1] / 2); place(parts[2], wide[0] / 2 + wide[1] / 2, wide[2]); place(parts[1].filter((_, i) => !(i % 2)), wide[0] / 2 + wide[1] / 2 + wide[2], wide[1] / 2);
    for (const n of this.nodes) { n.r = this.focus.has(n.id) ? 13 : 5 + Math.min(4, Math.abs(n.sum) * 6 + Math.sqrt(n.deg) * .5); n.from = old.get(n.id)?.p; }
    this.yaw = this.yaw % (2 * Math.PI); this.to = { yaw: Math.abs(this.yaw) > Math.PI ? Math.sign(this.yaw) * 2 * Math.PI : 0, tilt: -.12 }; this.zoom = Math.max(this.zoom, 1.15); this.begun = this.still || calm ? -1e9 : performance.now(); this.rest = performance.now(); this.wake();
  }
  set(k, v) { this[k] = v; this.wake(); }
  shown = n => !this.hidden.has(n.kind) || this.focus.has(n.id);
  live = l => this.shown(l.source) && this.shown(l.target) && (!this.since || l.all.some(x => (x.last || "") >= this.since));
  refit() { this.zoom = 1.15; this.to = { yaw: Math.round(this.yaw / 2 / Math.PI) * 2 * Math.PI, tilt: -.12 }; this.rest = performance.now(); this.wake(); }
  hit(x, y) { let best = null, d = 1e9; for (const n of this.nodes) if (n.z > -.1 && this.shown(n)) { const q = Math.hypot(n.x - x, n.y - y); if (q < n.r * n.s + 8 && q < d) { best = n; d = q; } } return best; }
  down(e) { this.cv.setPointerCapture(e.pointerId); this.drag = { n: this.hit(e.offsetX, e.offsetY), x: e.offsetX, y: e.offsetY, far: 0 }; }
  move(e) {
    const d = this.drag;
    if (d) { const dx = e.offsetX - d.x, dy = e.offsetY - d.y; d.far += Math.abs(dx) + Math.abs(dy); d.x = e.offsetX; d.y = e.offsetY; if (d.far > 4) { this.to = null; this.yaw += dx / this.R; this.tilt = Math.max(-1.4, Math.min(1.4, this.tilt + dy / this.R)); this.rest = performance.now() + 4000; } return this.wake(); }
    const n = this.hit(e.offsetX, e.offsetY);
    if ((n?.id ?? null) !== this.hover) { this.hover = n?.id ?? null; this.cv.style.cursor = n ? "pointer" : "grab"; this.wake(); }
    const l = n && this.links.filter(x => (x.source === n && this.focus.has(x.target.id)) || (x.target === n && this.focus.has(x.source.id))).flatMap(x => x.all);
    this.on.hover(n && { n, l, x: e.offsetX, y: e.offsetY });
  }
  up() { const d = this.drag; this.drag = null; if (d && d.far < 4) { this.picked = d.n?.id ?? null; if (d.n) this.on.open(d.n.id); this.wake(); } }
  wake() { if (!this.frame && !this.off) this.frame = requestAnimationFrame(t => this.loop(t)); }
  loop(t) {
    this.frame = 0; if (document.hidden || this.off) return;
    if (t - this.last > 4) {  // every frame of a 120 Hz screen (and up to 240)
      const gone = Math.min(50, t - this.last); this.last = t;
      if (this.to) { const q = this.still ? 1 : 1 - Math.exp(-gone / 260); this.yaw += (this.to.yaw - this.yaw) * q; this.tilt += (this.to.tilt - this.tilt) * q; if (Math.abs(this.to.yaw - this.yaw) + Math.abs(this.to.tilt - this.tilt) < .002) { this.yaw = this.to.yaw; this.to = null; this.rest = t; } }
      const s0 = performance.now(); this.draw(t); this.pace(performance.now() - s0);
    }
    if (!this.still || this.to || this.drag) this.wake();
  }
  // keeps it at the screen's own rate (120 Hz needs a frame in 8 ms): when drawing takes longer, it draws with fewer pixels, and more again when there is room
  pace(ms) { this.cost = (this.cost ?? ms) * .9 + ms * .1; const q = this.q ?? 1;
    if (this.cost > 6 && q > .5 && performance.now() - (this.moved || 0) > 600) { this.q = Math.max(.5, q - .125); this.moved = performance.now(); }
    else if (this.cost < 3 && q < 1 && performance.now() - (this.moved || 0) > 2000) { this.q = Math.min(1, q + .125); this.moved = performance.now(); } }
  // a point of the sphere on the screen; z > 0 is the front
  spot(p, h = 1) { const [x, y, z] = p, a = this.turn, u = x * a.cy + z * a.sy, w = -x * a.sy + z * a.cy, v = y * a.ct - w * a.st, q = y * a.st + w * a.ct, s = 3.4 / (3.4 - q * h); return [this.X + u * h * s * this.R, this.Y - v * h * s * this.R, q, s]; }

  draw(t) {
    const { cv, cx } = this, p = (devicePixelRatio || 1) * (this.q ?? 1), W = cv.clientWidth, H = cv.clientHeight; if (!W) return;
    if (cv.width !== Math.round(W * p) || cv.height !== Math.round(H * p)) { cv.width = Math.round(W * p); cv.height = Math.round(H * p); }
    cx.setTransform(p, 0, 0, p, 0, 0); cx.clearRect(0, 0, W, H);
    this.R = Math.min(W * .36, (H - 100) * .4) * this.zoom; this.X = W / 2 + (W > 900 ? 50 : 0); this.Y = (H - 60) / 2 + 6;
    // it sways, so that the asked name stays in sight; dragging turns it all the way
    const sway = this.still || this.drag || this.to || t < this.rest ? 0 : Math.sin((t - this.rest) / 7000) * .1, yaw = this.yaw + sway; this.turn = { cy: Math.cos(yaw), sy: Math.sin(yaw), ct: Math.cos(this.tilt), st: Math.sin(this.tilt) };
    const { R, X, Y } = this, big = R * 1.045;
    sprites(); const tw = this.still ? 0 : t / 1000;
    // stars, some of them twinkling
    for (const s of stars) { const a = .35 + .65 * Math.abs(Math.sin(tw * s.sp + s.ph)); cx.globalAlpha = a; if (s.r > 1) cx.drawImage(s.warm ? WARM : COOL, s.x * W - 7, s.y * H - 7, 14, 14); else { cx.fillStyle = "#dfe8ff"; cx.fillRect(s.x * W, s.y * H, s.r, s.r); } }
    cx.globalAlpha = 1;
    // the air around it, the dark sea
    let g = cx.createRadialGradient(X, Y, R * .95, X, Y, R * 1.35); g.addColorStop(0, "#4aa8ff50"); g.addColorStop(.2, "#4aa8ff1c"); g.addColorStop(1, "#4aa8ff00"); cx.fillStyle = g; cx.beginPath(); cx.arc(X, Y, R * 1.35, 0, 7); cx.fill();
    g = cx.createRadialGradient(X - R * .3, Y - R * .35, R * .05, X, Y, big); g.addColorStop(0, "#14263f"); g.addColorStop(.65, "#0b1830"); g.addColorStop(1, "#060e1f"); cx.fillStyle = g; cx.beginPath(); cx.arc(X, Y, big, 0, 7); cx.fill();
    // the land, dark, and the lights of its towns
    const dot = Math.max(1.3, R / 210), lamp = 9 * (R / 300) ** .5, lit = [];
    const ground = bands(), amber = bands(), white = bands(), lamps = [];
    for (let i = 0; i < land.length; i++) { const [x, y, z] = this.spot(land[i]); if (z <= -.05) continue; const f = Math.max(0, z); ground[Math.min(BANDS - 1, Math.floor(f * BANDS))].push(x, y);
      if (LIT[i]) { const v = TOWN[i], a = (.25 + .75 * f) * Math.min(1, .5 + v * .3); (i % 11 ? amber : white)[Math.min(BANDS - 1, Math.floor(a * BANDS))].push(x, y); if (v > 1.2 && i % 5 === 0 && f > .1) lamps.push(x, y, f); } }
    fillBands(cx, ground, k => .4 + .6 * (k + .5) / BANDS, dot, "#466580");
    cx.globalCompositeOperation = "lighter";
    fillBands(cx, amber, k => (k + .5) / BANDS, 1.8, "#ffc35a"); fillBands(cx, white, k => (k + .5) / BANDS, 1.8, "#fff0c8");
    for (let i = 0; i < lamps.length; i += 3) { cx.globalAlpha = .6 * lamps[i + 2]; cx.drawImage(WARM, lamps[i] - lamp / 2, lamps[i + 1] - lamp / 2, lamp, lamp); }
    // routes arcing over the Earth
    for (const r of routes) { const a = web[r.i].p, b = web[r.j].p, sn = Math.sin(r.w); cx.beginPath(); let last = null;
      for (let k = 0; k <= 40; k++) { const u = k / 40, i = Math.sin((1 - u) * r.w) / sn, j = Math.sin(u * r.w) / sn, [x, y, z] = this.spot([a[0] * i + b[0] * j, a[1] * i + b[1] * j, a[2] * i + b[2] * j], 1.005 + r.h * Math.sin(Math.PI * u)); if (z < -.25) { last = null; continue; } cx[last ? "lineTo" : "moveTo"](x, y); last = 1; }
      cx.strokeStyle = r.warm ? "#ffa53d" : "#8fd4ff"; cx.globalAlpha = .06; cx.lineWidth = 4; cx.stroke(); cx.globalAlpha = .28; cx.lineWidth = .6; cx.stroke(); }
    // where the routes meet
    const ends = new Set(routes.flatMap(r => [r.i, r.j]));
    web.forEach((n, i) => { if (!ends.has(i)) return; const [x, y, z] = this.spot(n.p, 1.005); if (z < -.1) return; const s = (n.big ? 20 : 12) * (.5 + .5 * Math.max(0, z)) * (R / 300) ** .5; cx.globalAlpha = Math.max(.1, (.4 + .6 * z) * (.8 + .2 * Math.sin(tw * 1.3 + n.ph))); cx.drawImage(n.warm ? COOL : WARM, x - s / 2, y - s / 2, s, s); });
    // the thin bright rim of air
    cx.globalAlpha = 1; g = cx.createRadialGradient(X, Y, big * .93, X, Y, big * 1.03); g.addColorStop(0, "#6fc3ff00"); g.addColorStop(.7, "#6fc3ff38"); g.addColorStop(.88, "#bfe6ffaa"); g.addColorStop(1, "#6fc3ff00"); cx.fillStyle = g; cx.beginPath(); cx.arc(X, Y, big * 1.03, 0, 7); cx.fill();
    cx.globalCompositeOperation = "source-over"; cx.globalAlpha = 1;
    const grown = Math.min(1, (t - this.begun) / 900), ease = 1 - (1 - grown) ** 3, mid = this.hover ?? null, near = mid == null ? null : new Set(this.links.flatMap(l => l.source.id === mid ? [l.target.id, mid] : l.target.id === mid ? [l.source.id, mid] : []));
    for (const n of this.nodes) { let q = n.p; if (n.from && ease < 1) { const m = q.map((v, i) => n.from[i] + (v - n.from[i]) * ease), k = Math.hypot(...m) || 1; q = m.map(v => v / k); } n.now = q; [n.x, n.y, n.z, n.s] = this.spot(q, 1.02); }
    const lines = this.links.filter(this.live).sort((a, b) => Math.abs(a.r || 0) - Math.abs(b.r || 0));
    for (const l of lines) {
      const a = l.source.now, b = l.target.now, dot = Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2])), w = Math.acos(dot); if (w < .01) continue;
      const main = this.focus.has(l.source.id) || this.focus.has(l.target.id), on = mid != null && (l.source.id === mid || l.target.id === mid), force = Math.abs(l.r || 0), sn = Math.sin(w), high = .05 + .2 * w / Math.PI * (main ? 1.3 : .8);
      const point = u => { const i = Math.sin((1 - u) * w) / sn, j = Math.sin(u * w) / sn; return this.spot([a[0] * i + b[0] * j, a[1] * i + b[1] * j, a[2] * i + b[2] * j], 1.02 + high * Math.sin(Math.PI * u)); };
      const flip = this.focus.has(l.target.id) && !this.focus.has(l.source.id), many = 26, pts = []; for (let i = 0; i <= many * ease; i++) pts.push(point(flip ? 1 - i / many : i / many));
      if (pts.length < 2) continue;
      const depth = Math.min(1, Math.max(.12, .55 + .6 * (l.source.z + l.target.z) / 2)), alpha = (on ? 1 : near ? .1 : main ? .5 + .5 * Math.min(1, force * 1.6) : .14) * depth;
      // optical fibre: a hair-thin white core inside a coloured sheath of light, with pulses of light running from the asked name outwards
      const thick = main ? 1 + .9 * force : .6;
      cx.lineCap = "round"; cx.lineJoin = "round"; cx.beginPath(); pts.forEach(([x, y], i) => cx[i ? "lineTo" : "moveTo"](x, y));
      cx.globalCompositeOperation = "lighter";
      cx.strokeStyle = l.color;
      cx.globalAlpha = alpha * (main || on ? .07 : .04); cx.lineWidth = thick * 9; cx.stroke();
      cx.globalAlpha = alpha * (main || on ? .18 : .1); cx.lineWidth = thick * 3.6; cx.stroke();
      cx.globalAlpha = alpha * .7; cx.lineWidth = thick * 1.5; cx.stroke();
      cx.strokeStyle = "#ffffff"; cx.globalAlpha = alpha * (main || on ? .9 : .45); cx.lineWidth = Math.max(.5, thick * .45); cx.stroke();
      if ((main || on) && !this.still && ease === 1 && !(near && !on)) {
        const pulses = 3, speed = 3200 - 1400 * force;
        for (let k = 0; k < pulses; k++) {
          const u0 = ((t / speed + l.phase + k / pulses) % 1);
          const tail = (this.q ?? 1) < 1 ? 3 : 5;  // the same trail in fewer, wider steps: far fewer glow images a frame
          for (let j = 0; j < tail; j++) { const u = u0 - j * .1 / tail; if (u < 0) break; const [x, y, z] = point(flip ? 1 - u : u); if (z < -.2) continue;
            const fade = 1 - j / tail, q = (5 + 7 * force) * fade; cx.globalAlpha = depth * fade * .85; cx.drawImage(halo(l.color), x - q, y - q, q * 2, q * 2);
            if (j < 2) { cx.globalAlpha = depth; cx.fillStyle = "#ffffff"; cx.beginPath(); cx.arc(x, y, 1.3 + force, 0, 7); cx.fill(); } }
        }
      }
      cx.globalCompositeOperation = "source-over";
    }
    const N = this.nodes.filter(this.shown).sort((a, b) => a.z - b.z);
    for (const n of N) { const focus = this.focus.has(n.id), chosen = focus || n.id === this.picked, lit = (n.z < 0 ? .22 : .55 + .45 * n.z) * (near && !near.has(n.id) ? .3 : 1), r = n.r * n.s * Math.max(.75, Math.min(1.5, this.zoom)), c = COLOR[n.kind]; n.lit = lit;
      // a halo of its own colour, a lit glassy body, a thin light rim
      cx.globalCompositeOperation = "lighter"; const hs = r * (chosen ? 7 : 4.2) * (chosen && !this.still ? 1 + .08 * Math.sin(t / 420) : 1); cx.globalAlpha = lit * (chosen ? .75 : .45); cx.drawImage(halo(c), n.x - hs / 2, n.y - hs / 2, hs, hs); cx.globalCompositeOperation = "source-over";
      cx.globalAlpha = Math.min(1, lit + .1); shape(cx, n.kind, n.x, n.y, r); const g = cx.createRadialGradient(n.x - r * .35, n.y - r * .4, r * .1, n.x, n.y, r * 1.2); g.addColorStop(0, "#ffffff"); g.addColorStop(.35, c); g.addColorStop(1, c + "99"); cx.fillStyle = g; cx.fill();
      cx.lineWidth = chosen ? 1.8 : .8; cx.strokeStyle = chosen ? "#ffffff" : "#ffffff55"; cx.stroke();
      if (chosen && !this.still) { const k = (t / 1600) % 1; cx.globalAlpha = (1 - k) * .6 * lit; cx.beginPath(); cx.arc(n.x, n.y, r * (1.3 + 1.6 * k), 0, 7); cx.strokeStyle = c; cx.lineWidth = 1.2; cx.stroke(); } }
    cx.textBaseline = "middle"; cx.lineJoin = "round"; const boxes = [];
    for (const n of N.sort((a, b) => (b.id === mid) - (a.id === mid) || this.focus.has(b.id) - this.focus.has(a.id) || Math.abs(b.sum) - Math.abs(a.sum) || b.z - a.z)) {
      const must = this.focus.has(n.id) || n.id === mid; if (n.z < -.05 && !must || near && !near.has(n.id)) continue;
      cx.font = (must ? "600 14px" : "12px") + FONT; let text = n.kind === "company" && n.ticker && !must ? n.ticker : n.name; const most = must ? 54 : n.kind === "news" ? 30 : 24; if (text.length > most) text = text.slice(0, most - 1) + "…";
      const w = cx.measureText(text).width, left = n.x < X - 4 && !must, x = left ? n.x - n.r * n.s - 6 - w : n.x + n.r * n.s + 6, b = [x, n.y - 8, w, 16];
      if (!must && (x < 4 || x + w > W - 4 || boxes.some(o => b[0] < o[0] + o[2] && o[0] < b[0] + b[2] && b[1] < o[1] + o[3] && o[1] < b[1] + b[3]))) continue;
      boxes.push(b); cx.globalAlpha = ease * Math.min(1, n.lit + .25); cx.lineWidth = 4; cx.strokeStyle = "#050d26"; cx.strokeText(text, x, n.y); cx.fillStyle = must ? "#f2efe9" : "#ccd0d8"; cx.fillText(text, x, n.y);
    }
    cx.globalAlpha = 1;
  }
}
