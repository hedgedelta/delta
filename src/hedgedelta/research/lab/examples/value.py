# Cheap against its profit, earning well on its capital, and growing. Results count from the day after they were published.

def predict(d):
    pe, roe, growth = d.pe[-1], d.roe[-1], d.profit_growth[-1]
    if not (pe > 0 and roe == roe):      # x == x is false for a missing figure
        return None
    growth = min(max(growth, -1), 1) if growth == growth else 0
    return 0.2 / pe + 0.02 * min(max(roe, 0), 0.5) + 0.01 * growth
