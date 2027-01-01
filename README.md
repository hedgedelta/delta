<p align="center">
  <img src="https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/logo.png" alt="HedgeDelta" width="96">
</p>

<h1 align="center">delta by HedgeDelta</h1>

<p align="center"><b>Entire India in one terminal.</b><br>
Indian market data from NSE and BSE, on your own computer, in one menu.</p>

<p align="center">
  <a href="https://pypi.org/project/hedgedelta/"><img alt="pip install hedgedelta" src="https://img.shields.io/badge/pip%20install-hedgedelta-c8875a"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
  <img alt="Windows, macOS, Linux" src="https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-555">
  <img alt="Proprietary licence" src="https://img.shields.io/badge/licence-proprietary-b87333">
</p>

delta downloads Indian market data from the public NSE and BSE websites onto your own computer, keeps it in one DuckDB database,
and lets you look at it from a menu or with SQL. HedgeDelta Research, its companion page in the browser, ties companies,
people, news and papers together and lets you test and retrain its predictor.

Everything stays on your computer. delta has no server of its own and sends nothing about you anywhere.

> For research and study. Not investment advice. The exchanges allow you to use their data yourself, not to pass it on:
> what you download is yours to use, not to republish.

![The delta menu](https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/terminal-menu.svg)

![HedgeDelta Research: the map of companies, investors, directors and news, coloured by sector](https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/research-map.jpg)

<sub>Screenshots of the real program, 1 January 2027.</sub>

## What it does

**Market data**
* Every Indian index from NSE and BSE with returns, swing and falls, side by side, and indices of your own
* Daily prices of every NSE and BSE share since 2015, adjusted for splits and bonuses, and live prices while the market is open
* Block and bulk deals, futures and options, dividends, splits and bonuses, upcoming IPOs and FPOs with SEBI's offer documents
* Results, financial statements (XBRL), shareholding, insiders, pledges and credit ratings, and every corporate filing with its text

**People and money**
* Investors: what a person or fund holds, each trade, and how their portfolio moved day by day
* Institutions: FII and DII flows, mutual fund holdings and their changes
* Sectors and the companies in each

**Your portfolios**
* Build a portfolio with the date and price of each purchase; profit and loss by second, minute, hour, day, week, month and year
* Dividends counted in the return
* What if: take out the weakest shares and try others, saved as a new portfolio
* Suggest: a portfolio on the efficient frontier for your risk, as diverse as it can be

**HedgeDelta Research** (number 31, opens in your browser)
* A map of companies, directors, investors, projects, sectors and news, and how they connect, coloured by sector
* Papers from arXiv, Crossref and Quantocracy, the ideas they test, and how each idea did on Indian shares
* A predictor that retrains itself as new papers and prices arrive
* A notebook for the AI lab: a graph neural network and other models side by side, sector by sector, tuned and deployed
* The market as a heat map by sector, an exchange-style price board, and a portfolio optimiser in n dimensions (least risk, most return per risk, a 3D surface)
* The Lab: the whole predictor's code, in Python, C, C++ and Rust, to change, train and backtest on your own data
* Ask me anything, answered from the database (with a local [Ollama](https://ollama.com) model if you have one)

![The market as a heat map by sector, with the exchange-style price board](https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/research-market.jpg)

![The portfolio optimiser: every mix by risk and return, the efficient frontier, and a 3D slice through n dimensions](https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/research-optimiser.jpg)

![The Lab notebook: a graph neural network beside other models, with every table of the database on the right](https://raw.githubusercontent.com/hedgedelta/delta/main/docs/images/research-lab.jpg)

**Practice, with pretend money only**
* An options desk: chains, strategy builder, backtests and paper trading
* An HFT terminal that replays and simulates strategies on live or past prices

**Also**
* News from publishers' feeds, matched to companies, live
* Infrastructure projects (number 28), transport and supply routes, weather
* Your own SQL on every table, and any list saved to CSV or Excel

## Install

You need Python 3.11 or newer ([python.org](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH").

```bash
pip install hedgedelta
delta-admin setup      # once: makes the first account, root, with a password you choose
delta                  # the menu
```

`pip install "hedgedelta[all]"` adds the AI lab's libraries too (PyTorch, Optuna, Jupyter, Matplotlib).

### From GitHub, everything in one step

```bash
git clone https://github.com/hedgedelta/delta.git
cd delta
```

Then on Windows double-click **Install delta.bat** (or run `install-windows.ps1` in PowerShell); on a Mac or Linux run `bash install.sh`.
It makes a Python environment of its own in that folder, installs delta with every library it uses, asks you to make the first
account (root), and on Windows puts a **delta** shortcut on the desktop. It starts brand new: no data and no accounts come with it;
your data goes to `~/HedgeDelta` (or the folder in `HEDGEDELTA_HOME`). Add `-Light` (Windows) or `--light` (Mac, Linux) to leave
out the AI lab's libraries.

To update later: `git pull`, then run the installer again; your data and accounts stay.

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
* The AI lab (graph neural networks and other models side by side in a notebook, tuning with Optuna): `pip install "hedgedelta[lab]"`; `[all]` has everything.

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

## Contributors

- [@iKnott](https://github.com/iKnott): author and maintainer

## Licence

delta is **not open source**. From version 0.2.0 it is under the HedgeDelta Proprietary Licence (see [LICENSE](LICENSE)): you may read the code and run it for your own personal, non-commercial use. You may not copy, share, change, sell or host it, use it in a business, or use it to train AI models, without HedgeDelta's written permission. Versions before 0.2.0 were MIT.

The names and the delta mark are covered in [TRADEMARKS.md](TRADEMARKS.md). Libraries and fonts built into the Research page keep their own licences, and the data delta downloads belongs to NSE, BSE and the other sources, under their terms: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Version 0.2.0.
