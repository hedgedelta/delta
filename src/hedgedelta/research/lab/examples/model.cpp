// HedgeDelta's predictor, whole, in C++: the same model as the Python default engine, with its own gradient-boosted trees.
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
// Print "input NAME WEIGHT", "pick TICKER", "places N" or "note TEXT" lines for the page; a line starting with \001 is a step.
// For research, not investment advice.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <functional>
#include <map>
#include <numeric>
#include <stdexcept>
#include <string>
#include <vector>

constexpr int F = 14, BINS = 32, TREES = 250, DEPTH = 4, LEAF = 200, PLACES = 20;
constexpr double RATE = 0.05, L2 = 1.0;
const std::array<const char *, F> INPUTS = {"momentum", "reversal", "calm", "high52", "ma200", "kalman", "steady", "busy", "size",
                                            "institutions", "insiders", "shorts", "delivery", "pledges"};
const double NA = std::nan("");
inline bool ok(double v) { return std::isfinite(v); }

// ------------------------------------------------------------------ 1. the panels
struct Panel {
    int D, S, A, P, ahead;
    std::vector<int> date, ask;
    std::vector<std::string> ticker;
    std::vector<uint8_t> pick;
    std::map<std::string, std::vector<double>> v;  // name: [day * S + share]

    explicit Panel(const char *path) {
        std::ifstream f(path, std::ios::binary);
        if (!f) throw std::runtime_error(std::string("cannot open ") + path);
        auto rd = [&](void *p, size_t n) { f.read(static_cast<char *>(p), static_cast<std::streamsize>(n)); };
        int h[5];
        rd(h, sizeof h);
        D = h[0]; S = h[1]; A = h[2]; P = h[3]; ahead = h[4];
        date.resize(D); rd(date.data(), 4 * D);
        for (int s = 0; s < S; s++) { char t[16]; rd(t, 16); ticker.emplace_back(t, strnlen(t, 16)); }
        ask.resize(A); rd(ask.data(), 4 * A);
        pick.resize(size_t(A) * S); rd(pick.data(), pick.size());
        for (int p = 0; p < P; p++) {
            char name[32]; rd(name, 32);
            auto &x = v[std::string(name, strnlen(name, 32))];
            x.resize(size_t(D) * S); rd(x.data(), x.size() * 8);
        }
    }
    const std::vector<double> &get(const std::string &name) const {
        auto it = v.find(name);
        if (it == v.end()) throw std::runtime_error("there is no panel " + name);
        return it->second;
    }
};

long days_of(int ymd) {  // days since 1970 of a date such as 20261230
    int y = ymd / 10000, m = ymd / 100 % 100, d = ymd % 100;
    y -= m <= 2;
    long era = (y >= 0 ? y : y - 399) / 400, yoe = y - era * 400, doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1, doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

// ------------------------------------------------------------------ 2. the inputs
struct Series {  // one share's column of a panel
    const std::vector<double> &v; int S, s;
    double operator[](int t) const { return v[size_t(t) * S + s]; }
};

double mean(const Series &x, int from, int to) {
    double sum = 0; int n = 0;
    for (int t = from; t <= to; t++) if (ok(x[t])) { sum += x[t]; n++; }
    return n ? sum / n : NA;
}

double sd_of_steps(const Series &lc, int from, int to) {
    double sum = 0, sq = 0; int n = 0;
    for (int t = from; t <= to; t++) { double r = lc[t] - lc[t - 1]; if (ok(r)) { sum += r; sq += r * r; n++; } }
    return n > 1 ? std::sqrt((sq - sum * sum / n) / (n - 1)) : NA;
}

double kalman(const Series &lc, int from, int to) {  // the trend now, from a local level and trend model, over its own swing
    double level = ok(lc[from]) ? lc[from] : 0, trend = 0, P00 = 1e-2, P01 = 0, P11 = 1e-4;
    for (int t = from + 1; t <= to; t++) {
        level += trend;
        double a = P00 + 2 * P01 + P11 + 1e-5, b = P01 + P11, c = P11 + 1e-7;
        P00 = a; P01 = b; P11 = c;
        if (!ok(lc[t])) continue;
        double k0 = P00 / (P00 + 4e-4), k1 = P01 / (P00 + 4e-4), y = lc[t] - level;
        level += k0 * y; trend += k1 * y;
        double n00 = P00 - k0 * P00, n01 = P01 - k0 * P01, n11 = P11 - k1 * P01;
        P00 = n00; P01 = n01; P11 = n11;
    }
    double sd = sd_of_steps(lc, from + 1, to);
    return sd > 0 ? trend / sd : NA;
}

void rank(std::vector<double> &v, const uint8_t *on) {  // places from 0 to 1 among the chosen shares, ties averaged
    std::vector<int> k;
    for (int s = 0; s < int(v.size()); s++) if (on[s] && ok(v[s])) k.push_back(s); else v[s] = NA;
    std::sort(k.begin(), k.end(), [&](int a, int b) { return v[a] < v[b]; });
    for (size_t i = 0; i < k.size();) {
        size_t j = i; while (j + 1 < k.size() && v[k[j + 1]] == v[k[i]]) j++;
        double r = ((i + j) / 2.0 + 1) / k.size();
        for (size_t q = i; q <= j; q++) v[k[q]] = r;
        i = j + 1;
    }
}

// ------------------------------------------------------------------ 3. gradient-boosted trees
struct Node { int feat = -1, cut = 0, left = 0, right = 0; double value = 0; };  // cut: bins <= cut (and missing) go left
using Tree = std::vector<Node>;
struct Model { std::vector<Tree> trees; double base = 0; std::array<double, F> gain{}; };

uint8_t bin_of(double x) { return ok(x) ? uint8_t(x >= 1 ? BINS - 1 : x * BINS) : uint8_t(BINS); }

int grow(Tree &t, Model &m, const std::vector<uint8_t> &X, const std::vector<double> &g, int *rows, int n, int depth) {
    int me = int(t.size()); t.emplace_back();
    double G = 0; for (int i = 0; i < n; i++) G += g[rows[i]];
    t[me].value = G / (n + L2) * RATE;
    if (depth == DEPTH || n < 2 * LEAF) return me;
    double best = 1e-12; int bf = -1, bc = -1;
    for (int f = 0; f < F; f++) {
        std::array<double, BINS + 1> hs{}; std::array<int, BINS + 1> hc{};
        for (int i = 0; i < n; i++) { int b = X[size_t(rows[i]) * F + f]; hs[b] += g[rows[i]]; hc[b]++; }
        double gl = hs[BINS]; int cl = hc[BINS];  // missing goes left
        for (int c = 0; c < BINS - 1; c++) {
            gl += hs[c]; cl += hc[c];
            int cr = n - cl;
            if (cl < LEAF || cr < LEAF) continue;
            double gr = G - gl, gain = gl * gl / (cl + L2) + gr * gr / (cr + L2) - G * G / (n + L2);
            if (gain > best) { best = gain; bf = f; bc = c; }
        }
    }
    if (bf < 0) return me;
    m.gain[bf] += best;
    int* mid = std::partition(rows, rows + n, [&](int r) { int b = X[size_t(r) * F + bf]; return b == BINS || b <= bc; });
    int k = int(mid - rows);
    t[me].feat = bf; t[me].cut = bc;
    int l = grow(t, m, X, g, rows, k, depth + 1), r = grow(t, m, X, g, rows + k, n - k, depth + 1);
    t[me].left = l; t[me].right = r;
    return me;
}

double says(const Tree &t, const uint8_t *x) {
    int i = 0;
    while (t[i].feat >= 0) { int b = x[t[i].feat]; i = (b == BINS || b <= t[i].cut) ? t[i].left : t[i].right; }
    return t[i].value;
}

double says(const Model &m, const uint8_t *x) {
    double p = m.base;
    for (auto &t : m.trees) p += says(t, x);
    return p;
}

Model fit(const std::vector<uint8_t> &X, const std::vector<double> &y) {
    Model m;
    int n = int(y.size());
    m.base = std::accumulate(y.begin(), y.end(), 0.0) / n;
    std::vector<double> pred(n, m.base), g(n);
    std::vector<int> rows(n);
    for (int k = 0; k < TREES; k++) {
        for (int i = 0; i < n; i++) { g[i] = y[i] - pred[i]; rows[i] = i; }
        Tree t;
        grow(t, m, X, g, rows.data(), n, 0);
        for (int i = 0; i < n; i++) pred[i] += says(t, &X[size_t(i) * F]);
        m.trees.push_back(std::move(t));
    }
    return m;
}

// ------------------------------------------------------------------ 4. walk forward
int main(int argc, char **argv) {
    if (argc < 3) { std::fprintf(stderr, "model panel.bin scores.bin\n"); return 2; }
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    Panel x(argv[1]);
    const int D = x.D, S = x.S, A = x.A;
    const auto &close = x.get("close"), &turn = x.get("turnover"), &dv = x.get("delivery");
    std::array<std::vector<double>, 4> cum;  // running sums of the money, so a window is one subtraction
    const char *money[4] = {"institutions", "insiders", "shorts", "pledges"};
    for (int k = 0; k < 4; k++) {
        const auto &v = x.get(money[k]);
        cum[k].assign(size_t(D) * S, 0);
        for (int s = 0; s < S; s++) { double run = 0; for (int t = 0; t < D; t++) { if (ok(v[size_t(t) * S + s])) run += v[size_t(t) * S + s]; cum[k][size_t(t) * S + s] = run; } }
    }
    std::vector<double> lc(close.size());
    for (size_t i = 0; i < lc.size(); i++) lc[i] = close[i] > 0 ? std::log(close[i]) : NA;

    std::printf("\001Working out the inputs for every month\n");
    std::vector<double> X(size_t(A) * S * F, NA), y(size_t(A) * S, NA), col(S);
    for (int i = 0; i < A; i++) {
        const int t = x.ask[i];
        const uint8_t *on = &x.pick[size_t(i) * S];
        for (int f = 0; f < F; f++) {
            for (int s = 0; s < S; s++) {
                double v = NA;
                if (on[s]) {
                    Series c{close, S, s}, l{lc, S, s}, tu{turn, S, s}, de{dv, S, s};
                    double avg = mean(tu, t - 62, t);
                    auto win = [&](int k, int n) { return cum[k][size_t(t) * S + s] - cum[k][size_t(t - n) * S + s]; };
                    switch (f) {
                        case 0: v = l[t - 21] - l[t - 252]; break;
                        case 1: v = -(l[t] - l[t - 5]); break;
                        case 2: v = -sd_of_steps(l, t - 62, t); break;
                        case 3: { double hi = -INFINITY; for (int u = t - 251; u <= t; u++) hi = std::max(hi, ok(c[u]) ? c[u] : -INFINITY); v = c[t] / hi; break; }
                        case 4: v = c[t] / mean(c, t - 199, t) - 1; break;
                        case 5: v = kalman(l, t - 249, t); break;
                        case 6: v = (l[t] - l[t - 250]) / (sd_of_steps(l, t - 249, t) * std::sqrt(250.0)); break;
                        case 7: v = mean(tu, t - 9, t) / mean(tu, t - 119, t); break;
                        case 8: v = std::log(avg); break;
                        case 9: v = win(0, 63) / (avg * 63); break;
                        case 10: v = win(1, 63) / (avg * 63); break;
                        case 11: v = win(2, 21) / (avg * 21); break;
                        case 12: v = mean(de, t - 20, t) - mean(de, t - 125, t); break;
                        case 13: v = win(3, 63); break;
                    }
                }
                col[s] = v;
            }
            rank(col, on);
            for (int s = 0; s < S; s++) X[(size_t(i) * S + s) * F + f] = col[s];
        }
        for (int s = 0; s < S; s++) {  // what came: the rise over the next month, from the next day on
            int a = t + 1, b = t + 1 + x.ahead;
            col[s] = b < D && on[s] ? close[size_t(b) * S + s] / close[size_t(a) * S + s] - 1 : NA;
        }
        rank(col, on);
        for (int s = 0; s < S; s++) y[size_t(i) * S + s] = col[s];
    }

    const size_t R = size_t(A) * S;
    std::vector<uint8_t> B(R * F), enough(R);
    for (size_t r = 0; r < R; r++) {
        int n = 0;
        for (int f = 0; f < F; f++) { B[r * F + f] = bin_of(X[r * F + f]); n += ok(X[r * F + f]); }
        enough[r] = n >= 6 && x.pick[r];  // chosen, with at least 6 inputs
    }
    std::vector<double> score(R, NA);
    const int first = x.date[x.ask[0]] / 10000 + 3, last = x.date[x.ask[A - 1]] / 10000;
    Model m;
    bool any = false;
    for (int yr = first; yr <= last + 1; yr++) {
        const bool final = yr == last + 1;  // after the walk: learn from everything, for today's picks
        const long cut = (final ? days_of(x.date[x.ask[A - 1]]) : days_of(yr * 10000 + 101)) - 35;  // a month between what it learns and what it is tested on
        if (final) std::printf("\001Learning from everything, for today's picks\n"); else std::printf("\001Learning from the years before %d, testing on %d\n", yr, yr);
        std::vector<uint8_t> TX; std::vector<double> TY;
        for (int i = 0; i < A && days_of(x.date[x.ask[i]]) < cut; i++)
            for (int s = 0; s < S; s++) { size_t r = size_t(i) * S + s; if (enough[r] && ok(y[r])) { TX.insert(TX.end(), &B[r * F], &B[r * F] + F); TY.push_back(y[r]); } }
        if (TY.size() < 2000) continue;
        m = fit(TX, TY);
        any = true;
        for (int i = 0; i < A; i++) {
            if (final ? i != A - 1 : x.date[x.ask[i]] / 10000 != yr) continue;
            for (int s = 0; s < S; s++) { size_t r = size_t(i) * S + s; if (enough[r]) score[r] = says(m, &B[r * F]); }
        }
    }
    if (!any) { std::fprintf(stderr, "not enough history to learn from\n"); return 1; }

    for (int f = 0; f < F; f++) std::printf("input %s %g\n", INPUTS[f], m.gain[f]);  // what it leaned on: split gain of the last trees
    std::printf("places %d\n", PLACES);
    std::vector<int> today;
    for (int s = 0; s < S; s++) if (ok(score[size_t(A - 1) * S + s])) today.push_back(s);
    std::sort(today.begin(), today.end(), [&](int a, int b) { return score[size_t(A - 1) * S + a] > score[size_t(A - 1) * S + b]; });
    for (int k = 0; k < PLACES && k < int(today.size()); k++) std::printf("pick %s\n", x.ticker[today[k]].c_str());
    std::printf("note The C++ engine: %d inputs, %d trees of depth %d, walking forward from %d.\n", F, TREES, DEPTH, first);
    std::ofstream(argv[2], std::ios::binary).write(reinterpret_cast<const char *>(score.data()), std::streamsize(score.size() * 8));
    return 0;
}
