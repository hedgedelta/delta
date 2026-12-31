/* Cheap against its profit, earning well on its capital, and growing. Results count from the day after they were published. */

double predict(const Data *d) {
    int t = d->n - 1;
    double pe = d->pe[t], roe = d->roe[t], growth = d->profit_growth[t];
    if (!(pe > 0) || isnan(roe)) return NAN;
    growth = isnan(growth) ? 0 : fmin(fmax(growth, -1), 1);
    return 0.2 / pe + 0.02 * fmin(fmax(roe, 0), 0.5) + 0.01 * growth;
}
