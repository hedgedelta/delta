// Cheap against its profit, earning well on its capital, and growing. Results count from the day after they were published.

double predict(const Data &d) {
    const int t = d.n - 1;
    const double pe = d.pe[t], roe = d.roe[t], growth = d.profit_growth[t];
    if (!(pe > 0) || std::isnan(roe)) return NAN;
    return 0.2 / pe + 0.02 * std::clamp(roe, 0.0, 0.5) + 0.01 * (std::isnan(growth) ? 0.0 : std::clamp(growth, -1.0, 1.0));
}
