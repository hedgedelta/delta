# Shares that rose over the last year, without the last month, are expected to go on rising.
# d.close[-1] is today's price, d.n the number of days known, d.ahead the days until the next decision.
# Return the change you expect: 0.02 is +2%. None: no opinion.

def predict(d):
    if d.n < 252:
        return None
    rise = d.close[-22] / d.close[-252] - 1
    return 0.1 * rise
