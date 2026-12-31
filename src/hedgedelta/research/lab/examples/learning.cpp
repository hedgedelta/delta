// Learns while it goes: it looks at what each share looked like `ahead` days ago and at what happened since,
// fits a ridge regression to all of that, and uses it for today. A small brother of the Forecast in delta.
// What it learned stays between the calls. It never sees a day after today.
constexpr int K = 9;
using Row = std::array<double, K>;

struct Ridge {
    std::array<Row, K> A{};
    Row b{}, weights{};
    int seen = 0, day = 0;
    Ridge() { for (int i = 0; i < K; i++) A[i][i] = 50; }

    void learn(const Row &x, double y) {
        for (int i = 0; i < K; i++) { b[i] += x[i] * y; for (int j = 0; j < K; j++) A[i][j] += x[i] * x[j]; }
        seen++;
    }
    void solve() {                                    // Gauss, with the largest number of each column first
        auto M = A; auto v = b;
        for (int i = 0; i < K; i++) {
            int p = i;
            for (int r = i + 1; r < K; r++) if (std::abs(M[r][i]) > std::abs(M[p][i])) p = r;
            std::swap(M[i], M[p]); std::swap(v[i], v[p]);
            for (int r = 0; r < K; r++) if (r != i) { const double f = M[r][i] / M[i][i]; for (int c = i; c < K; c++) M[r][c] -= f * M[i][c]; v[r] -= f * v[i]; }
        }
        for (int i = 0; i < K; i++) weights[i] = v[i] / M[i][i];
    }
    double say(const Row &x) const { return std::inner_product(x.begin(), x.end(), weights.begin(), 0.0); }
};
static Ridge ridge;

static double look(const Data &d, int t, Row &x) {
    const double *c = d.close;
    double sum = 0, squares = 0;
    for (int i = t - 62; i <= t; i++) { const double r = std::log(c[i] / c[i - 1]); sum += r; squares += r * r; }
    const double swing = std::max(std::sqrt(std::max(squares / 63 - sum / 63 * sum / 63, 0.0)), 0.005), pe = d.pe[t];
    const double size = std::accumulate(d.turnover + t - 62, d.turnover + t + 1, 0.0) / 63, week = std::accumulate(d.turnover + t - 4, d.turnover + t + 1, 0.0) / 5;
    auto rise = [&](int n) { return std::clamp(std::log(c[t] / c[t - n]) / (swing * std::sqrt(n)), -3.0, 3.0); };
    x = {1, rise(5), rise(21), rise(63), rise(250), c[t] / *std::max_element(c + t - 249, c + t + 1) - 1, swing * 30, size > 0 ? std::min(week / size - 1, 3.0) : 0, pe > 0 ? std::min(10 / pe, 2.0) : 0};
    return swing;
}

double predict(const Data &d) {
    const int t = d.n - 1, h = d.ahead;
    if (t < 251 + h) return NAN;
    Row x;
    double swing = look(d, t - h, x);                 // learn: what it looked like then, and what came of it
    const double y = std::clamp(std::log(d.close[t] / d.close[t - h]) / (swing * std::sqrt(h)), -3.0, 3.0);
    if (d.today != ridge.day) { ridge.solve(); ridge.day = d.today; }   // once a day
    ridge.learn(x, y);
    if (ridge.seen < 1000) return NAN;
    swing = look(d, t, x);
    return ridge.say(x) * swing * std::sqrt(h);
}
