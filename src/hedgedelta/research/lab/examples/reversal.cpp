// Shares that fell more than usual over the last week are expected to come back a little.

double predict(const Data &d) {
    if (d.n < 64) return NAN;
    const double *c = d.close + d.n - 64;
    std::vector<double> r;
    for (int i = 1; i < 64; i++) r.push_back(c[i] / c[i - 1] - 1);
    const double mean = std::accumulate(r.begin(), r.end(), 0.0) / r.size();
    double squares = 0;
    for (double x : r) squares += (x - mean) * (x - mean);
    const double swing = std::sqrt(squares / r.size()), week = c[63] / c[58] - 1;
    if (!(swing > 1e-6)) return NAN;
    return -0.1 * week / (swing * std::sqrt(5.0)) * 0.05;
}
