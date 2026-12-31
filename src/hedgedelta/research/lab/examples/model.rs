// HedgeDelta's predictor, whole, in Rust: the same model as the Python default engine, with its own gradient-boosted trees.
//
// What it does:
//   1. Gets the panels (one number for each day and share): prices, trading, and the money (institutions' deals, insiders,
//      short selling, pledges, delivery), each from the day it was public. delta writes them before it runs; see Panel.
//   2. Works out 14 inputs for the 250 most traded shares at each monthly decision, each a signal the papers study,
//      and turns each into a place from 0 to 1 within its month.
//   3. Learns with gradient-boosted trees (written out below) which shares beat the others over the next 21 trading days,
//      walking forward: each year is predicted by trees that learned only from the years before it, with a month between.
//   4. Writes a score for each decision and share; delta backtests them: the best 20 each month, 0.15% a trade.
//
// Ask for more data with a line that starts with "// panel NAME:" and a query giving date, ticker and a value, from any table at the side.
// For example (take out "e.g." to use it, then read it with x.get("profit")):
// e.g. panel profit: SELECT known_from AS date, ticker, net_profit FROM fundamentals WHERE months = 3
// Settings delta reads: years of history, shares a month, days between decisions.
// years: 11
// top: 250
// ahead: 21
// Print "input NAME WEIGHT", "pick TICKER", "places N" or "note TEXT" lines for the page; a line starting with \x01 is a step.
// For research, not investment advice.

use std::collections::HashMap;
use std::fs;

const F: usize = 14;
const BINS: usize = 32;
const TREES: usize = 250;
const DEPTH: usize = 4;
const LEAF: usize = 200;
const RATE: f64 = 0.05;
const L2: f64 = 1.0;
const PLACES: usize = 20;
const INPUTS: [&str; F] = ["momentum", "reversal", "calm", "high52", "ma200", "kalman", "steady", "busy", "size",
                           "institutions", "insiders", "shorts", "delivery", "pledges"];
const NA: f64 = f64::NAN;

// ------------------------------------------------------------------ 1. the panels
struct Panel { d: usize, s: usize, a: usize, ahead: usize, date: Vec<i32>, ask: Vec<usize>, ticker: Vec<String>, pick: Vec<u8>, v: HashMap<String, Vec<f64>> }

impl Panel {
    fn read(path: &str) -> Panel {
        let b = fs::read(path).expect("cannot read the panels");
        let mut at = 0usize;
        let mut i32s = |n: usize, at: &mut usize| -> Vec<i32> { let v = (0..n).map(|k| i32::from_le_bytes(b[*at + 4 * k..*at + 4 * k + 4].try_into().unwrap())).collect(); *at += 4 * n; v };
        let h = i32s(5, &mut at);
        let (d, s, a, p, ahead) = (h[0] as usize, h[1] as usize, h[2] as usize, h[3] as usize, h[4] as usize);
        let date = i32s(d, &mut at);
        let text = |x: &[u8]| String::from_utf8_lossy(x.split(|c| *c == 0).next().unwrap()).to_string();
        let ticker = (0..s).map(|k| text(&b[at + 16 * k..at + 16 * k + 16])).collect();
        at += 16 * s;
        let ask = i32s(a, &mut at).into_iter().map(|x| x as usize).collect();
        let pick = b[at..at + a * s].to_vec();
        at += a * s;
        let mut v = HashMap::new();
        for _ in 0..p {
            let name = text(&b[at..at + 32]);
            at += 32;
            let x: Vec<f64> = (0..d * s).map(|k| f64::from_le_bytes(b[at + 8 * k..at + 8 * k + 8].try_into().unwrap())).collect();
            at += 8 * d * s;
            v.insert(name, x);
        }
        Panel { d, s, a, ahead, date, ask, ticker, pick, v }
    }
    fn get(&self, name: &str) -> &Vec<f64> { self.v.get(name).unwrap_or_else(|| panic!("there is no panel {name}")) }
}

fn days_of(ymd: i32) -> i64 { // days since 1970 of a date such as 20261230
    let (mut y, m, d) = ((ymd / 10000) as i64, (ymd / 100 % 100) as i64, (ymd % 100) as i64);
    if m <= 2 { y -= 1; }
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let doy = (153 * (m + if m > 2 { -3 } else { 9 }) + 2) / 5 + d - 1;
    era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468
}

// ------------------------------------------------------------------ 2. the inputs
struct Col<'a> { v: &'a [f64], s: usize, n: usize } // one share's column of a panel
impl<'a> Col<'a> { fn at(&self, t: usize) -> f64 { self.v[t * self.n + self.s] } }

fn mean(x: &Col, from: usize, to: usize) -> f64 {
    let (mut sum, mut n) = (0.0, 0);
    for t in from..=to { let v = x.at(t); if v.is_finite() { sum += v; n += 1; } }
    if n > 0 { sum / n as f64 } else { NA }
}

fn sd_of_steps(lc: &Col, from: usize, to: usize) -> f64 {
    let (mut sum, mut sq, mut n) = (0.0, 0.0, 0);
    for t in from..=to { let r = lc.at(t) - lc.at(t - 1); if r.is_finite() { sum += r; sq += r * r; n += 1; } }
    if n > 1 { ((sq - sum * sum / n as f64) / (n - 1) as f64).sqrt() } else { NA }
}

fn kalman(lc: &Col, from: usize, to: usize) -> f64 { // the trend now, from a local level and trend model, over its own swing
    let mut level = if lc.at(from).is_finite() { lc.at(from) } else { 0.0 };
    let (mut trend, mut p00, mut p01, mut p11) = (0.0, 1e-2, 0.0, 1e-4);
    for t in from + 1..=to {
        level += trend;
        let (a, b, c) = (p00 + 2.0 * p01 + p11 + 1e-5, p01 + p11, p11 + 1e-7);
        p00 = a; p01 = b; p11 = c;
        let z = lc.at(t);
        if !z.is_finite() { continue; }
        let (k0, k1, y) = (p00 / (p00 + 4e-4), p01 / (p00 + 4e-4), z - level);
        level += k0 * y; trend += k1 * y;
        let (n00, n01, n11) = (p00 - k0 * p00, p01 - k0 * p01, p11 - k1 * p01);
        p00 = n00; p01 = n01; p11 = n11;
    }
    let sd = sd_of_steps(lc, from + 1, to);
    if sd > 0.0 { trend / sd } else { NA }
}

fn rank(v: &mut [f64], on: &[u8]) { // places from 0 to 1 among the chosen shares, ties averaged
    let mut k: Vec<usize> = Vec::new();
    for s in 0..v.len() { if on[s] != 0 && v[s].is_finite() { k.push(s) } else { v[s] = NA } }
    k.sort_by(|a, b| v[*a].partial_cmp(&v[*b]).unwrap());
    let n = k.len();
    let mut i = 0;
    while i < n {
        let mut j = i;
        while j + 1 < n && v[k[j + 1]] == v[k[i]] { j += 1; }
        let r = ((i + j) as f64 / 2.0 + 1.0) / n as f64;
        for q in i..=j { v[k[q]] = r; }
        i = j + 1;
    }
}

// ------------------------------------------------------------------ 3. gradient-boosted trees
#[derive(Clone, Default)]
struct Node { feat: Option<usize>, cut: usize, left: usize, right: usize, value: f64 } // cut: bins <= cut (and missing) go left
struct Model { trees: Vec<Vec<Node>>, base: f64, gain: [f64; F] }

fn bin_of(x: f64) -> u8 { if x.is_finite() { if x >= 1.0 { (BINS - 1) as u8 } else { (x * BINS as f64) as u8 } } else { BINS as u8 } }

fn grow(t: &mut Vec<Node>, gain: &mut [f64; F], x: &[u8], g: &[f64], rows: &mut [usize], depth: usize) -> usize {
    let me = t.len();
    t.push(Node::default());
    let n = rows.len();
    let total: f64 = rows.iter().map(|r| g[*r]).sum();
    t[me].value = total / (n as f64 + L2) * RATE;
    if depth == DEPTH || n < 2 * LEAF { return me; }
    let (mut best, mut bf, mut bc) = (1e-12, usize::MAX, 0usize);
    for f in 0..F {
        let (mut hs, mut hc) = ([0.0f64; BINS + 1], [0usize; BINS + 1]);
        for r in rows.iter() { let b = x[r * F + f] as usize; hs[b] += g[*r]; hc[b] += 1; }
        let (mut gl, mut cl) = (hs[BINS], hc[BINS]); // missing goes left
        for c in 0..BINS - 1 {
            gl += hs[c]; cl += hc[c];
            let cr = n - cl;
            if cl < LEAF || cr < LEAF { continue; }
            let gr = total - gl;
            let gn = gl * gl / (cl as f64 + L2) + gr * gr / (cr as f64 + L2) - total * total / (n as f64 + L2);
            if gn > best { best = gn; bf = f; bc = c; }
        }
    }
    if bf == usize::MAX { return me; }
    gain[bf] += best;
    let mut k = 0;
    for i in 0..n { let b = x[rows[i] * F + bf] as usize; if b == BINS || b <= bc { rows.swap(k, i); k += 1; } }
    t[me].feat = Some(bf); t[me].cut = bc;
    let (l, r) = rows.split_at_mut(k);
    let left = grow(t, gain, x, g, l, depth + 1);
    let right = grow(t, gain, x, g, r, depth + 1);
    t[me].left = left; t[me].right = right;
    me
}

fn tree_says(t: &[Node], x: &[u8]) -> f64 {
    let mut i = 0;
    while let Some(f) = t[i].feat { let b = x[f] as usize; i = if b == BINS || b <= t[i].cut { t[i].left } else { t[i].right }; }
    t[i].value
}

fn says(m: &Model, x: &[u8]) -> f64 { m.base + m.trees.iter().map(|t| tree_says(t, x)).sum::<f64>() }

fn fit(x: &[u8], y: &[f64]) -> Model {
    let n = y.len();
    let mut m = Model { trees: Vec::new(), base: y.iter().sum::<f64>() / n as f64, gain: [0.0; F] };
    let mut pred = vec![m.base; n];
    let mut g = vec![0.0; n];
    let mut rows: Vec<usize> = Vec::with_capacity(n);
    for _ in 0..TREES {
        for i in 0..n { g[i] = y[i] - pred[i]; }
        rows.clear(); rows.extend(0..n);
        let mut t = Vec::new();
        grow(&mut t, &mut m.gain, x, &g, &mut rows, 0);
        for i in 0..n { pred[i] += tree_says(&t, &x[i * F..i * F + F]); }
        m.trees.push(t);
    }
    m
}

// ------------------------------------------------------------------ 4. walk forward
fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 3 { eprintln!("model panel.bin scores.bin"); std::process::exit(2); }
    let x = Panel::read(&args[1]);
    let (d, s_n, a_n) = (x.d, x.s, x.a);
    let (close, turn, dv) = (x.get("close"), x.get("turnover"), x.get("delivery"));
    let cum: Vec<Vec<f64>> = ["institutions", "insiders", "shorts", "pledges"].iter().map(|k| { // running sums, so a window is one subtraction
        let v = x.get(k);
        let mut c = vec![0.0; d * s_n];
        for s in 0..s_n { let mut run = 0.0; for t in 0..d { let a = v[t * s_n + s]; if a.is_finite() { run += a; } c[t * s_n + s] = run; } }
        c
    }).collect();
    let lc: Vec<f64> = close.iter().map(|c| if *c > 0.0 { c.ln() } else { NA }).collect();

    println!("\x01Working out the inputs for every month");
    let mut xs = vec![NA; a_n * s_n * F];
    let mut y = vec![NA; a_n * s_n];
    let mut col = vec![NA; s_n];
    for i in 0..a_n {
        let t = x.ask[i];
        let on = &x.pick[i * s_n..(i + 1) * s_n];
        for f in 0..F {
            for s in 0..s_n {
                col[s] = NA;
                if on[s] == 0 { continue; }
                let (c, l, tu, de) = (Col { v: close, s, n: s_n }, Col { v: &lc, s, n: s_n }, Col { v: turn, s, n: s_n }, Col { v: dv, s, n: s_n });
                let avg = mean(&tu, t - 62, t);
                let win = |k: usize, n: usize| cum[k][t * s_n + s] - cum[k][(t - n) * s_n + s];
                col[s] = match f {
                    0 => l.at(t - 21) - l.at(t - 252),
                    1 => -(l.at(t) - l.at(t - 5)),
                    2 => -sd_of_steps(&l, t - 62, t),
                    3 => c.at(t) / (t - 251..=t).map(|u| c.at(u)).filter(|v| v.is_finite()).fold(f64::NEG_INFINITY, f64::max),
                    4 => c.at(t) / mean(&c, t - 199, t) - 1.0,
                    5 => kalman(&l, t - 249, t),
                    6 => (l.at(t) - l.at(t - 250)) / (sd_of_steps(&l, t - 249, t) * 250f64.sqrt()),
                    7 => mean(&tu, t - 9, t) / mean(&tu, t - 119, t),
                    8 => avg.ln(),
                    9 => win(0, 63) / (avg * 63.0),
                    10 => win(1, 63) / (avg * 63.0),
                    11 => win(2, 21) / (avg * 21.0),
                    12 => mean(&de, t - 20, t) - mean(&de, t - 125, t),
                    _ => win(3, 63),
                };
            }
            rank(&mut col, on);
            for s in 0..s_n { xs[(i * s_n + s) * F + f] = col[s]; }
        }
        for s in 0..s_n { // what came: the rise over the next month, from the next day on
            let (a, b) = (t + 1, t + 1 + x.ahead);
            col[s] = if b < d && on[s] != 0 { close[b * s_n + s] / close[a * s_n + s] - 1.0 } else { NA };
        }
        rank(&mut col, on);
        for s in 0..s_n { y[i * s_n + s] = col[s]; }
    }

    let rows_n = a_n * s_n;
    let bins: Vec<u8> = xs.iter().map(|v| bin_of(*v)).collect();
    let enough: Vec<bool> = (0..rows_n).map(|r| x.pick[r] != 0 && xs[r * F..r * F + F].iter().filter(|v| v.is_finite()).count() >= 6).collect();
    let mut score = vec![NA; rows_n];
    let year = |i: usize| x.date[x.ask[i]] / 10000;
    let (first, last) = (year(0) + 3, year(a_n - 1));
    let mut model: Option<Model> = None;
    for yr in first..=last + 1 {
        let fin = yr == last + 1; // after the walk: learn from everything, for today's picks
        let cut = if fin { days_of(x.date[x.ask[a_n - 1]]) } else { days_of(yr * 10000 + 101) } - 35; // a month between what it learns and what it is tested on
        if fin { println!("\x01Learning from everything, for today's picks"); } else { println!("\x01Learning from the years before {yr}, testing on {yr}"); }
        let (mut tx, mut ty) = (Vec::new(), Vec::new());
        for i in (0..a_n).take_while(|i| days_of(x.date[x.ask[*i]]) < cut) {
            for s in 0..s_n { let r = i * s_n + s; if enough[r] && y[r].is_finite() { tx.extend_from_slice(&bins[r * F..r * F + F]); ty.push(y[r]); } }
        }
        if ty.len() < 2000 { continue; }
        let m = fit(&tx, &ty);
        for i in 0..a_n {
            if if fin { i != a_n - 1 } else { year(i) != yr } { continue; }
            for s in 0..s_n { let r = i * s_n + s; if enough[r] { score[r] = says(&m, &bins[r * F..r * F + F]); } }
        }
        model = Some(m);
    }
    let m = model.unwrap_or_else(|| { eprintln!("not enough history to learn from"); std::process::exit(1) });

    for f in 0..F { println!("input {} {}", INPUTS[f], m.gain[f]); } // what it leaned on: split gain of the last trees
    println!("places {PLACES}");
    let lastrow = &score[(a_n - 1) * s_n..];
    let mut today: Vec<usize> = (0..s_n).filter(|s| lastrow[*s].is_finite()).collect();
    today.sort_by(|a, b| lastrow[*b].partial_cmp(&lastrow[*a]).unwrap());
    for s in today.iter().take(PLACES) { println!("pick {}", x.ticker[*s]); }
    println!("note The Rust engine: {F} inputs, {TREES} trees of depth {DEPTH}, walking forward from {first}.");
    let bytes: Vec<u8> = score.iter().flat_map(|v| v.to_le_bytes()).collect();
    fs::write(&args[2], bytes).expect("cannot write the scores");
}
