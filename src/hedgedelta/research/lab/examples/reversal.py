# Shares that fell more than usual over the last week are expected to come back a little.
import numpy as np

def predict(d):
    if d.n < 64:
        return None
    c = d.close[-64:]
    swing = np.std(c[1:] / c[:-1] - 1)
    week = c[-1] / c[-6] - 1
    if swing < 1e-6:
        return None
    return -0.1 * week / (swing * 5 ** 0.5) * 0.05
