# delta by HedgeDelta

**Entire India in one terminal.** delta downloads Indian market data from the public NSE and BSE websites onto your own computer,
keeps it in one DuckDB database, and lets you look at it from a menu: prices, deals, filings, results, shareholding, dividends,
futures and options, investors, institutions, news, IPOs, sectors, portfolios, and HedgeDelta Research (a page with papers,
a predictor you can retrain, a Lab for your own models, and what-if tools for your portfolios).

Everything stays on your computer. delta has no server of its own and sends nothing about you anywhere.

> For research and study. Not investment advice. The exchanges allow you to use their data yourself, not to pass it on:
> what you download is yours to use, not to republish.

## Install

You need Python 3.11 or newer ([python.org](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH").

```bash
pip install hedgedelta
delta-admin setup      # once: makes the first account, root, with a password you choose
delta                  # the menu
```

Or download the source:

```bash
git clone https://github.com/hedgedelta/delta.git
cd delta
pip install .
```

On Windows you can also run `install-windows.ps1` from the downloaded folder in PowerShell: it makes its own Python environment in
that folder, installs delta into it and puts a **delta** shortcut on the desktop. On a Mac or Linux, `install.sh` does the same.

### The first download

```bash
delta download start     # every listed company: a few hours the first time, then only what is new
delta downloads          # how far it is, with bars and the time left
delta schedule on        # keep it up to date every day
```

Run it from a normal Indian internet connection (home, office, campus). NSE blocks most cloud servers.

## Where everything is

Nothing is hidden. Type `delta paths` to see every folder delta uses and every website it reads from.

| What | Where |
|---|---|
| delta's folder | `HedgeDelta` in your home folder, or the folder in the `HEDGEDELTA_HOME` setting |
| Downloads | `<delta's folder>/data` |
| The database | `<delta's folder>/data/market.duckdb` (open it with any DuckDB tool) |
| Accounts | `<delta's folder>/data/users.duckdb` (IDs and password hashes, never passwords) |
| Research | `<delta's folder>/data/research` |
| Your saved files | `<delta's folder>/data/exports/<your ID>` |
| Logs | `<delta's folder>/logs` |

To keep everything somewhere else, set `HEDGEDELTA_HOME` before you start delta, for example
`setx HEDGEDELTA_HOME D:\HedgeDelta` on Windows or `export HEDGEDELTA_HOME=~/data/hedgedelta` on a Mac or Linux.

### Websites delta reads from

The exchanges through the open-source clients [`nse`](https://pypi.org/project/nse/) and [`bse`](https://pypi.org/project/bse/)
(www.nseindia.com, nsearchives.nseindia.com, www.bseindia.com, api.bseindia.com); live prices through
[`yfinance`](https://pypi.org/project/yfinance/); SEBI (offer documents of IPOs); RBI; AMFI and fund houses (mutual funds);
news publishers' RSS feeds (Economic Times, Mint, The Hindu, BusinessLine, Times of India, Indian Express, Google News);
arXiv, Crossref and Quantocracy (papers for Research); World Bank, data.gov sources and MoSPI (infrastructure projects);
NOAA, NASA, Open-Meteo, Meteostat and IMD (weather); OpenStreetMap, Photon and GeoNames (places). `delta paths` prints the
complete list, read from the code itself.

## Accounts

`delta-admin setup` makes root. Others can register from the first screen of `delta`. Every account sees the same data and the
same menu. Root alone manages accounts and runs downloads and updates. SQL is read-only on the market data for everyone, so it
can't read the accounts or files on your computer. Forgot a password: `delta-admin reset-password <ID>`.

## Optional extras

* **Ask me anything** in Research writes its answers with [Ollama](https://ollama.com) if it runs on your computer; without it
  you get everything that was found, without the summary in words.
* **Lab** in Research runs models in Python, and in C, C++ and Rust when a compiler is installed. Only root can run code there.
* **Infrastructure** (number 28) keeps its projects in a PostgreSQL database of its own; install [PostgreSQL](https://www.postgresql.org/download/) and delta makes that database itself.
* Weather forecasts with a neural network: `pip install "hedgedelta[weather]"`.

## Commands

`delta info` lists every command. A few:

```bash
delta company TCS         # one company: size, P/E, range
delta price INFY --from 2024-01-01   # prices, day by day
delta deals --days 7      # block and bulk deals
delta sql "SELECT ..."    # your own query on the database
delta research            # the HedgeDelta Research page in your browser
delta paths               # every folder and website
```

## Develop

```bash
git clone https://github.com/hedgedelta/delta.git && cd delta
python -m venv .venv && .venv/bin/pip install -e ".[test]"     # on Windows: .venv\Scripts\pip
.venv/bin/pytest
```

## Licence

The code is under the MIT licence (see LICENSE). The data it downloads is not: it belongs to NSE, BSE and the other sources, under their terms.

Version 0.1.0.
