# Learns while it goes: it looks at what each share looked like `ahead` days ago and at what happened since,
# fits a ridge regression to all of that, and uses it for today. A small brother of the Forecast in delta.
# What it learned stays between the calls. It never sees a day after today.
import numpy as np

K = 9
A, b, seen = np.eye(K) * 50.0, np.zeros(K), 0
weights, weights_of = np.zeros(K), 0

def num(x):
    return x if x == x else 0.0                       # a missing figure counts as nothing

def look(d, t):
    c = d.close
    swing = max(np.std(np.log(c[t-62:t+1] / c[t-63:t])), 0.005)
    rise = lambda n: min(max(np.log(c[t] / c[t-n]) / (swing * n ** 0.5), -3), 3)
    size = np.mean(d.turnover[t-62:t+1])
    busy = np.mean(d.turnover[t-4:t+1]) / size - 1 if size > 0 else 0.0
    pe = d.pe[t]
    x = np.array([1.0, rise(5), rise(21), rise(63), rise(250), c[t] / np.max(c[t-249:t+1]) - 1, swing * 30,
                  min(busy, 3.0), num(min(10 / pe, 2.0) if pe > 0 else 0.0)])
    return x, swing

def predict(d):
    global A, b, seen, weights, weights_of
    t, h = d.n - 1, d.ahead
    if t < 251 + h:
        return None
    x, swing = look(d, t - h)                         # learn: what it looked like then, and what came of it
    y = min(max(np.log(d.close[t] / d.close[t-h]) / (swing * h ** 0.5), -3), 3)
    if d.today != weights_of:                         # once a day: turn what was learned until yesterday into weights
        weights, weights_of = np.linalg.solve(A, b), d.today
    A += np.outer(x, x); b += x * y; seen += 1
    if seen < 1000:
        return None
    x, swing = look(d, t)
    return float(x @ weights) * swing * h ** 0.5
