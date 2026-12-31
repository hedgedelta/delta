// Learns while it goes: it looks at what each share looked like `ahead` days ago and at what happened since,
// fits a ridge regression to all of that, and uses it for today. A small brother of the Forecast in delta.
// What it learned stays between the calls. It never sees a day after today.
use std::cell::RefCell;

const K: usize = 9;

struct Ridge { a: [[f64; K]; K], b: [f64; K], weights: [f64; K], seen: usize, day: i32 }

thread_local! {
    static RIDGE: RefCell<Ridge> = RefCell::new({
        let mut a = [[0.0; K]; K];
        for i in 0..K { a[i][i] = 50.0; }
        Ridge { a, b: [0.0; K], weights: [0.0; K], seen: 0, day: 0 }
    });
}

impl Ridge {
    fn learn(&mut self, x: &[f64; K], y: f64) {
        for i in 0..K { self.b[i] += x[i] * y; for j in 0..K { self.a[i][j] += x[i] * x[j]; } }
        self.seen += 1;
    }
    fn solve(&mut self) {                             // Gauss, with the largest number of each column first
        let (mut m, mut v) = (self.a, self.b);
        for i in 0..K {
            let mut p = i;
            for r in i + 1..K { if m[r][i].abs() > m[p][i].abs() { p = r; } }
            m.swap(i, p); v.swap(i, p);
            for r in 0..K { if r != i { let f = m[r][i] / m[i][i]; for c in i..K { m[r][c] -= f * m[i][c]; } v[r] -= f * v[i]; } }
        }
        for i in 0..K { self.weights[i] = v[i] / m[i][i]; }
    }
}

fn look(d: &Data, t: usize) -> ([f64; K], f64) {
    let c = d.close;
    let r: Vec<f64> = (t - 62..=t).map(|i| (c[i] / c[i - 1]).ln()).collect();
    let mean = r.iter().sum::<f64>() / 63.0;
    let swing = (r.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / 63.0).sqrt().max(0.005);
    let rise = |n: usize| ((c[t] / c[t - n]).ln() / (swing * (n as f64).sqrt())).clamp(-3.0, 3.0);
    let top = c[t - 249..=t].iter().cloned().fold(0.0, f64::max);
    let size = d.turnover[t - 62..=t].iter().sum::<f64>() / 63.0;
    let busy = if size > 0.0 { (d.turnover[t - 4..=t].iter().sum::<f64>() / 5.0 / size - 1.0).min(3.0) } else { 0.0 };
    let cheap = if d.pe[t] > 0.0 { (10.0 / d.pe[t]).min(2.0) } else { 0.0 };
    ([1.0, rise(5), rise(21), rise(63), rise(250), c[t] / top - 1.0, swing * 30.0, busy, cheap], swing)
}

fn predict(d: &Data) -> f64 {
    let (t, h) = (d.n - 1, d.ahead);
    if t < 251 + h { return f64::NAN; }
    let root = (h as f64).sqrt();
    RIDGE.with_borrow_mut(|ridge| {
        let (x, swing) = look(d, t - h);              // learn: what it looked like then, and what came of it
        let y = ((d.close[t] / d.close[t - h]).ln() / (swing * root)).clamp(-3.0, 3.0);
        if d.today != ridge.day { ridge.solve(); ridge.day = d.today; }   // once a day
        ridge.learn(&x, y);
        if ridge.seen < 1000 { return f64::NAN; }
        let (x, swing) = look(d, t);
        x.iter().zip(&ridge.weights).map(|(a, b)| a * b).sum::<f64>() * swing * root
    })
}
