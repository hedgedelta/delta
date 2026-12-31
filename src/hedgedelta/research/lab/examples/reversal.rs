// Shares that fell more than usual over the last week are expected to come back a little.

fn predict(d: &Data) -> f64 {
    if d.n < 64 { return f64::NAN; }
    let c = &d.close[d.n - 64..];
    let r: Vec<f64> = c.windows(2).map(|w| w[1] / w[0] - 1.0).collect();
    let mean = r.iter().sum::<f64>() / r.len() as f64;
    let swing = (r.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / r.len() as f64).sqrt();
    let week = c[63] / c[58] - 1.0;
    if !(swing > 1e-6) { return f64::NAN; }
    -0.1 * week / (swing * 5f64.sqrt()) * 0.05
}
