/* Learns while it goes: it looks at what each share looked like `ahead` days ago and at what happened since,
   fits a ridge regression to all of that, and uses it for today. A small brother of the Forecast in delta.
   What it learned stays between the calls. It never sees a day after today. */
#define K 9
static double A[K][K], b[K], weights[K];
static int seen = 0, weights_of = 0, begun = 0;

static double clip(double x, double low, double high) { return x < low ? low : x > high ? high : x; }

static double rise(const double *c, int t, int n, double swing) { return clip(log(c[t] / c[t - n]) / (swing * sqrt(n)), -3, 3); }

static double look(const Data *d, int t, double *x) {
    const double *c = d->close;
    double sum = 0, squares = 0, size = 0, week = 0, top = 0;
    for (int i = t - 62; i <= t; i++) { double r = log(c[i] / c[i - 1]); sum += r; squares += r * r; size += d->turnover[i] / 63; }
    for (int i = t - 4; i <= t; i++) week += d->turnover[i] / 5;
    for (int i = t - 249; i <= t; i++) top = fmax(top, c[i]);
    double swing = fmax(sqrt(fmax(squares / 63 - sum / 63 * sum / 63, 0)), 0.005), pe = d->pe[t];
    double busy = size > 0 ? week / size - 1 : 0;
    double v[K] = {1, rise(c, t, 5, swing), rise(c, t, 21, swing), rise(c, t, 63, swing), rise(c, t, 250, swing), c[t] / top - 1, swing * 30, fmin(busy, 3), pe > 0 ? fmin(10 / pe, 2) : 0};
    memcpy(x, v, sizeof v);
    return swing;
}

static void solve(void) {                             /* Gauss, with the largest number of each column first */
    double M[K][K + 1];
    for (int i = 0; i < K; i++) { memcpy(M[i], A[i], sizeof A[i]); M[i][K] = b[i]; }
    for (int i = 0; i < K; i++) {
        int p = i;
        for (int r = i + 1; r < K; r++) if (fabs(M[r][i]) > fabs(M[p][i])) p = r;
        for (int c = 0; c <= K; c++) { double m = M[i][c]; M[i][c] = M[p][c]; M[p][c] = m; }
        for (int r = 0; r < K; r++) if (r != i) { double f = M[r][i] / M[i][i]; for (int c = i; c <= K; c++) M[r][c] -= f * M[i][c]; }
    }
    for (int i = 0; i < K; i++) weights[i] = M[i][K] / M[i][i];
}

double predict(const Data *d) {
    int t = d->n - 1, h = d->ahead;
    double x[K];
    if (!begun) { begun = 1; for (int i = 0; i < K; i++) A[i][i] = 50; }
    if (t < 251 + h) return NAN;
    double swing = look(d, t - h, x);                 /* learn: what it looked like then, and what came of it */
    double y = clip(log(d->close[t] / d->close[t - h]) / (swing * sqrt(h)), -3, 3);
    if (d->today != weights_of) { solve(); weights_of = d->today; }   /* once a day */
    for (int i = 0; i < K; i++) { b[i] += x[i] * y; for (int j = 0; j < K; j++) A[i][j] += x[i] * x[j]; }
    if (++seen < 1000) return NAN;
    swing = look(d, t, x);
    double said = 0;
    for (int i = 0; i < K; i++) said += x[i] * weights[i];
    return said * swing * sqrt(h);
}
