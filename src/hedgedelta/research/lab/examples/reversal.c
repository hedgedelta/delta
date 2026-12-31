/* Shares that fell more than usual over the last week are expected to come back a little. */

double predict(const Data *d) {
    if (d->n < 64) return NAN;
    const double *c = d->close + d->n - 64;
    double sum = 0, squares = 0;
    for (int i = 1; i < 64; i++) { double r = c[i] / c[i - 1] - 1; sum += r; squares += r * r; }
    double mean = sum / 63, swing = sqrt(squares / 63 - mean * mean), week = c[63] / c[58] - 1;
    if (!(swing > 1e-6)) return NAN;
    return -0.1 * week / (swing * sqrt(5)) * 0.05;
}
