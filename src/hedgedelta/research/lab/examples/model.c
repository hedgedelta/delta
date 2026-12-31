// HedgeDelta's predictor, whole, in C: the same model as the Python default engine, with its own gradient-boosted trees.
//
// What it does:
//   1. Gets the panels (one number for each day and share): prices, trading, and the money (institutions' deals, insiders,
//      short selling, pledges, delivery), each from the day it was public. delta writes them before it runs; see read_panel.
//   2. Works out 14 inputs for the 250 most traded shares at each monthly decision, each a signal the papers study,
//      and turns each into a place from 0 to 1 within its month.
//   3. Learns with gradient-boosted trees (written out below) which shares beat the others over the next 21 trading days,
//      walking forward: each year is predicted by trees that learned only from the years before it, with a month between.
//   4. Writes a score for each decision and share; delta backtests them: the best 20 each month, 0.15% a trade.
//
// Ask for more data with a line that starts with "// panel NAME:" and a query giving date, ticker and a value, from any table at the side.
// For example (take out "e.g." to use it, then read it with panel(&x, "profit")):
// e.g. panel profit: SELECT known_from AS date, ticker, net_profit FROM fundamentals WHERE months = 3
// Settings delta reads: years of history, shares a month, days between decisions.
// years: 11
// top: 250
// ahead: 21
// Print "input NAME WEIGHT", "pick TICKER", "places N" or "note TEXT" lines for the page; a line starting with \001 is a step.
// For research, not investment advice.

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define F 14          // inputs
#define BINS 32       // each input, a place from 0 to 1, is cut into 32 steps; a missing one has its own
#define TREES 250
#define RATE 0.05
#define DEPTH 4       // 16 leaves at most
#define LEAF 200      // rows at least in a leaf
#define L2 1.0
#define PLACES 20

static const char *INPUTS[F] = {"momentum", "reversal", "calm", "high52", "ma200", "kalman", "steady", "busy", "size",
                                "institutions", "insiders", "shorts", "delivery", "pledges"};

// ------------------------------------------------------------------ 1. the panels
typedef struct {
    int D, S, A, P, ahead;
    int *date, *ask;
    char (*ticker)[16];
    unsigned char *pick;
    char (*name)[32];
    double **v;  // v[p][day * S + share]
} Panel;

static void *must(void *p) { if (!p) { fprintf(stderr, "out of memory\n"); exit(2); } return p; }

static Panel read_panel(const char *path) {
    Panel x;
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(2); }
    int h[5];
    if (fread(h, 4, 5, f) != 5) exit(2);
    x.D = h[0]; x.S = h[1]; x.A = h[2]; x.P = h[3]; x.ahead = h[4];
    x.date = must(malloc(4 * (size_t)x.D)); fread(x.date, 4, x.D, f);
    x.ticker = must(malloc(16 * (size_t)x.S)); fread(x.ticker, 16, x.S, f);
    x.ask = must(malloc(4 * (size_t)x.A)); fread(x.ask, 4, x.A, f);
    x.pick = must(malloc((size_t)x.A * x.S)); fread(x.pick, 1, (size_t)x.A * x.S, f);
    x.name = must(malloc(32 * (size_t)x.P));
    x.v = must(malloc(sizeof(double *) * x.P));
    for (int p = 0; p < x.P; p++) {
        fread(x.name[p], 32, 1, f);
        x.v[p] = must(malloc(sizeof(double) * (size_t)x.D * x.S));
        fread(x.v[p], sizeof(double), (size_t)x.D * x.S, f);
    }
    fclose(f);
    return x;
}

static double *panel(Panel *x, const char *name) {
    for (int p = 0; p < x->P; p++) if (!strcmp(x->name[p], name)) return x->v[p];
    fprintf(stderr, "there is no panel %s\n", name);
    exit(2);
}

// days since 1970 of a date such as 20261230, to count back a month
static long days_of(int ymd) {
    int y = ymd / 10000, m = ymd / 100 % 100, d = ymd % 100;
    y -= m <= 2;
    long era = (y >= 0 ? y : y - 399) / 400, yoe = y - era * 400, doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1, doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

// ------------------------------------------------------------------ 2. the inputs
static double nanmean(const double *v, int S, int from, int to, int s) {
    double sum = 0; int n = 0;
    for (int t = from; t <= to; t++) { double a = v[(size_t)t * S + s]; if (a == a) { sum += a; n++; } }
    return n ? sum / n : NAN;
}

static double kalman(const double *lc, int S, int from, int to, int s) {
    double level = lc[(size_t)from * S + s], trend = 0, P00 = 1e-2, P01 = 0, P11 = 1e-4, sum = 0, sq = 0; int n = 0;
    if (level != level) level = 0;
    for (int t = from + 1; t <= to; t++) {
        level += trend;
        double a = P00 + 2 * P01 + P11 + 1e-5, b = P01 + P11, c = P11 + 1e-7;  // F P F' + Q
        P00 = a; P01 = b; P11 = c;
        double z = lc[(size_t)t * S + s], prev = lc[(size_t)(t - 1) * S + s];
        if (z == z && prev == prev) { double d = z - prev; sum += d; sq += d * d; n++; }
        if (z != z) continue;
        double k0 = P00 / (P00 + 4e-4), k1 = P01 / (P00 + 4e-4), y = z - level;
        level += k0 * y; trend += k1 * y;
        double n00 = P00 - k0 * P00, n01 = P01 - k0 * P01, n11 = P11 - k1 * P01;
        P00 = n00; P01 = n01; P11 = n11;
    }
    double sd = n > 1 ? sqrt((sq - sum * sum / n) / (n - 1)) : NAN;
    return sd > 0 ? trend / sd : NAN;
}

static const double *cmp_vals;
static int by_value(const void *a, const void *b) { double x = cmp_vals[*(int *)a], y = cmp_vals[*(int *)b]; return (x > y) - (x < y); }

// each value among the chosen shares, turned into its place from 0 to 1 (as pandas' rank(pct=True), ties averaged)
static void rank(double *v, const unsigned char *on, int S) {
    int *k = must(malloc(sizeof(int) * S)), n = 0;
    for (int s = 0; s < S; s++) if (on[s] && v[s] == v[s] && isfinite(v[s])) k[n++] = s; else v[s] = NAN;
    cmp_vals = v; qsort(k, n, sizeof(int), by_value);
    for (int i = 0; i < n;) {
        int j = i; while (j + 1 < n && v[k[j + 1]] == v[k[i]]) j++;
        double r = ((i + j) / 2.0 + 1) / n;
        for (int q = i; q <= j; q++) v[k[q]] = r;
        i = j + 1;
    }
    free(k);
}

// ------------------------------------------------------------------ 3. gradient-boosted trees
typedef struct { int feat, cut, left, right; double value; } Node;  // cut: bins <= cut (and missing) go left
typedef struct { Node node[2 << DEPTH]; int n; } Tree;
typedef struct { Tree tree[TREES]; double base, gain[F]; } Model;

static unsigned char bin_of(double x) { return x == x ? (unsigned char)(x >= 1 ? BINS - 1 : x * BINS) : BINS; }

static int grow(Tree *t, Model *m, const unsigned char *X, const double *g, int *rows, int n, int depth) {
    int me = t->n++;
    Node *nd = &t->node[me];
    double G = 0; for (int i = 0; i < n; i++) G += g[rows[i]];
    nd->feat = -1; nd->value = G / (n + L2) * RATE;
    if (depth == DEPTH || n < 2 * LEAF) return me;
    double best = 1e-12; int bf = -1, bc = -1;
    for (int f = 0; f < F; f++) {
        double hs[BINS + 1] = {0}; int hc[BINS + 1] = {0};
        for (int i = 0; i < n; i++) { int b = X[(size_t)rows[i] * F + f]; hs[b] += g[rows[i]]; hc[b]++; }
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
    m->gain[bf] += best;
    int k = 0;
    for (int i = 0; i < n; i++) { int b = X[(size_t)rows[i] * F + bf]; if (b == BINS || b <= bc) { int r = rows[k]; rows[k++] = rows[i]; rows[i] = r; } }
    nd->feat = bf; nd->cut = bc;
    int l = grow(t, m, X, g, rows, k, depth + 1), r = grow(t, m, X, g, rows + k, n - k, depth + 1);
    t->node[me].left = l; t->node[me].right = r;
    return me;
}

static double tree_says(const Tree *t, const unsigned char *x) {
    int i = 0;
    while (t->node[i].feat >= 0) { int b = x[t->node[i].feat]; i = (b == BINS || b <= t->node[i].cut) ? t->node[i].left : t->node[i].right; }
    return t->node[i].value;
}

static double model_says(const Model *m, const unsigned char *x) {
    double p = m->base;
    for (int k = 0; k < TREES; k++) p += tree_says(&m->tree[k], x);
    return p;
}

static Model *fit(const unsigned char *X, const double *y, int n) {
    Model *m = must(calloc(1, sizeof(Model)));
    double *pred = must(malloc(sizeof(double) * n)), *g = must(malloc(sizeof(double) * n));
    int *rows = must(malloc(sizeof(int) * n));
    for (int i = 0; i < n; i++) m->base += y[i] / n;
    for (int i = 0; i < n; i++) pred[i] = m->base;
    for (int k = 0; k < TREES; k++) {
        for (int i = 0; i < n; i++) { g[i] = y[i] - pred[i]; rows[i] = i; }
        m->tree[k].n = 0;
        grow(&m->tree[k], m, X, g, rows, n, 0);
        for (int i = 0; i < n; i++) pred[i] += tree_says(&m->tree[k], X + (size_t)i * F);
    }
    free(pred); free(g); free(rows);
    return m;
}

// ------------------------------------------------------------------ 4. walk forward
int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "model panel.bin scores.bin\n"); return 2; }
    setvbuf(stdout, NULL, _IONBF, 0);
    Panel x = read_panel(argv[1]);
    int D = x.D, S = x.S, A = x.A;
    double *close = panel(&x, "close"), *turn = panel(&x, "turnover"), *dv = panel(&x, "delivery");
    const char *money[4] = {"institutions", "insiders", "shorts", "pledges"};
    double *cum[4];
    for (int k = 0; k < 4; k++) {  // running sums, so a window is one subtraction
        double *v = panel(&x, money[k]);
        cum[k] = must(malloc(sizeof(double) * (size_t)D * S));
        for (int s = 0; s < S; s++) { double run = 0; for (int t = 0; t < D; t++) { double a = v[(size_t)t * S + s]; if (a == a) run += a; cum[k][(size_t)t * S + s] = run; } }
    }
    double *lc = must(malloc(sizeof(double) * (size_t)D * S));
    for (size_t i = 0; i < (size_t)D * S; i++) lc[i] = close[i] > 0 ? log(close[i]) : NAN;

    printf("\001Working out the inputs for every month\n");
    double *X = must(malloc(sizeof(double) * (size_t)A * S * F)), *y = must(malloc(sizeof(double) * (size_t)A * S)), *col = must(malloc(sizeof(double) * S));
    for (size_t i = 0; i < (size_t)A * S * F; i++) X[i] = NAN;
    for (int i = 0; i < A; i++) {
        int t = x.ask[i];
        const unsigned char *on = x.pick + (size_t)i * S;
        for (int f = 0; f < F; f++) {
            for (int s = 0; s < S; s++) {
                double v = NAN;
                if (on[s]) {
                    size_t at = (size_t)t * S + s;
                    double avg = nanmean(turn, S, t - 62, t, s);
                    #define W(k, n) ((cum[k][at] - cum[k][(size_t)(t - (n)) * S + s]))
                    switch (f) {
                        case 0: v = lc[(size_t)(t - 21) * S + s] - lc[(size_t)(t - 252) * S + s]; break;
                        case 1: v = -(lc[at] - lc[(size_t)(t - 5) * S + s]); break;
                        case 2: { double sum = 0, sq = 0; int n = 0; for (int u = t - 62; u <= t; u++) { double r = lc[(size_t)u * S + s] - lc[(size_t)(u - 1) * S + s]; if (r == r) { sum += r; sq += r * r; n++; } } v = n > 1 ? -sqrt((sq - sum * sum / n) / (n - 1)) : NAN; break; }
                        case 3: { double hi = -INFINITY; for (int u = t - 251; u <= t; u++) if (close[(size_t)u * S + s] > hi) hi = close[(size_t)u * S + s]; v = close[at] / hi; break; }
                        case 4: v = close[at] / nanmean(close, S, t - 199, t, s) - 1; break;
                        case 5: v = kalman(lc, S, t - 249, t, s); break;
                        case 6: { double sum = 0, sq = 0; int n = 0; for (int u = t - 249; u <= t; u++) { double r = lc[(size_t)u * S + s] - lc[(size_t)(u - 1) * S + s]; if (r == r) { sum += r; sq += r * r; n++; } } double sd = n > 1 ? sqrt((sq - sum * sum / n) / (n - 1)) : NAN; v = (lc[at] - lc[(size_t)(t - 250) * S + s]) / (sd * sqrt(250)); break; }
                        case 7: v = nanmean(turn, S, t - 9, t, s) / nanmean(turn, S, t - 119, t, s); break;
                        case 8: v = log(avg); break;
                        case 9: v = W(0, 63) / (avg * 63); break;
                        case 10: v = W(1, 63) / (avg * 63); break;
                        case 11: v = W(2, 21) / (avg * 21); break;
                        case 12: v = nanmean(dv, S, t - 20, t, s) - nanmean(dv, S, t - 125, t, s); break;
                        case 13: v = W(3, 63); break;
                    }
                }
                col[s] = v;
            }
            rank(col, on, S);
            for (int s = 0; s < S; s++) X[((size_t)i * S + s) * F + f] = col[s];
        }
        for (int s = 0; s < S; s++) {  // what came: the rise over the next month, from the next day on
            int a = t + 1, b = t + 1 + x.ahead;
            col[s] = b < D && on[s] ? close[(size_t)b * S + s] / close[(size_t)a * S + s] - 1 : NAN;
        }
        rank(col, on, S);
        for (int s = 0; s < S; s++) y[(size_t)i * S + s] = col[s];
    }

    // the rows that can be learned from: chosen, with what came, and at least 6 inputs
    unsigned char *B = must(malloc((size_t)A * S * F));
    for (size_t r = 0; r < (size_t)A * S; r++) for (int f = 0; f < F; f++) B[r * F + f] = bin_of(X[r * F + f]);
    int *enough = must(malloc(sizeof(int) * (size_t)A * S));
    for (size_t r = 0; r < (size_t)A * S; r++) { int n = 0; for (int f = 0; f < F; f++) n += X[r * F + f] == X[r * F + f]; enough[r] = n >= 6 && x.pick[r]; }

    double *score = must(malloc(sizeof(double) * (size_t)A * S));
    for (size_t r = 0; r < (size_t)A * S; r++) score[r] = NAN;
    unsigned char *TX = must(malloc((size_t)A * S * F));
    double *TY = must(malloc(sizeof(double) * (size_t)A * S));
    int first = x.date[x.ask[0]] / 10000 + 3, last = x.date[x.ask[A - 1]] / 10000;
    Model *m = NULL;
    for (int yr = first; yr <= last + 1; yr++) {
        int final = yr == last + 1;  // after the walk: learn from everything, for today's picks
        long cut = final ? days_of(x.date[x.ask[A - 1]]) - 35 : days_of(yr * 10000 + 101) - 35;  // a month between what it learns and what it is tested on
        if (final) printf("\001Learning from everything, for today's picks\n"); else printf("\001Learning from the years before %d, testing on %d\n", yr, yr);
        size_t n = 0;
        for (int i = 0; i < A && days_of(x.date[x.ask[i]]) < cut; i++)
            for (int s = 0; s < S; s++) { size_t r = (size_t)i * S + s; if (enough[r] && y[r] == y[r]) { memcpy(TX + n * F, B + r * F, F); TY[n++] = y[r]; } }
        if (n < 2000) continue;
        free(m);
        m = fit(TX, TY, (int)n);
        for (int i = 0; i < A; i++) {
            if (!final && x.date[x.ask[i]] / 10000 != yr) continue;
            if (final && i != A - 1) continue;
            for (int s = 0; s < S; s++) { size_t r = (size_t)i * S + s; if (enough[r]) score[r] = model_says(m, B + r * F); }
        }
    }
    if (!m) { fprintf(stderr, "not enough history to learn from\n"); return 1; }

    // what it leaned on (split gain of the last trees), and today's picks
    for (int f = 0; f < F; f++) printf("input %s %g\n", INPUTS[f], m->gain[f]);
    printf("places %d\n", PLACES);
    for (int k = 0; k < PLACES; k++) {
        int best = -1;
        for (int s = 0; s < S; s++) { double v = score[(size_t)(A - 1) * S + s]; if (v == v && (best < 0 || v > score[(size_t)(A - 1) * S + best])) best = s; }
        if (best < 0) break;
        printf("pick %s\n", x.ticker[best]);
        score[(size_t)(A - 1) * S + best] = -score[(size_t)(A - 1) * S + best] - 1e9;  // taken; put back below
    }
    for (int s = 0; s < S; s++) { double *v = &score[(size_t)(A - 1) * S + s]; if (*v < -1e8) *v = -(*v + 1e9); }
    printf("note The C engine: %d inputs, %d trees of depth %d, walking forward from %d.\n", F, TREES, DEPTH, first);
    FILE *out = fopen(argv[2], "wb");
    fwrite(score, sizeof(double), (size_t)A * S, out);
    fclose(out);
    return 0;
}
