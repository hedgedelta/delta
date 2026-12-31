// Shares that rose over the last year, without the last month, are expected to go on rising.
// d.close[d.n - 1] is today's price, d.n the number of days known, d.ahead the days until the next decision.
// Return the change you expect: 0.02 is +2%. NAN: no opinion.

double predict(const Data &d) {
    if (d.n < 252) return NAN;
    const int t = d.n - 1;
    const double rise = d.close[t - 21] / d.close[t - 251] - 1;
    return 0.1 * rise;
}
