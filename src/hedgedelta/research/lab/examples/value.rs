// Cheap against its profit, earning well on its capital, and growing. Results count from the day after they were published.

fn predict(d: &Data) -> f64 {
    let t = d.n - 1;
    let (pe, roe, growth) = (d.pe[t], d.roe[t], d.profit_growth[t]);
    if !(pe > 0.0) || roe.is_nan() { return f64::NAN; }
    0.2 / pe + 0.02 * roe.clamp(0.0, 0.5) + 0.01 * if growth.is_nan() { 0.0 } else { growth.clamp(-1.0, 1.0) }
}
