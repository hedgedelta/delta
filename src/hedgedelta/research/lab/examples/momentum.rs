// Shares that rose over the last year, without the last month, are expected to go on rising.
// d.close[d.n - 1] is today's price, d.n the number of days known, d.ahead the days until the next decision.
// Return the change you expect: 0.02 is +2%. f64::NAN: no opinion.

fn predict(d: &Data) -> f64 {
    if d.n < 252 { return f64::NAN; }
    let t = d.n - 1;
    let rise = d.close[t - 21] / d.close[t - 251] - 1.0;
    0.1 * rise
}
