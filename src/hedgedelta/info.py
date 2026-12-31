"""What `info` shows: every command at the delta>> level and at the company level."""
from __future__ import annotations

import argparse

from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from . import app, auth, columns

# (what to type, what it does). T stands for the open company.
MAIN = [
    ("Open a company", [
        ("INFY", "open a company by its ticker, BSE code or ISIN"),
        ("tata motors", "or by its name, or part of it"),
        ("2", "the same, step by step; then nothing asks for it again"),
        ("SGBJUL28IV", "gold bonds, ETFs, REITs and company bonds open the same way"),
        ("search gold --type sgb", "list one type: sgb, etf, reit, invit, bond, gsec, tbill ..."),
        ("search --type etf", "all of that type"),
    ]),
    ("Look at data", [
        ("3  to  12", "profile, prices, deals, filings, news, results ... (asks for the company)"),
        ("deals --days 7", "block and bulk deals of all companies"),
        ("investor goldman sachs", "one investor in all companies: invested, withdrawn, held (same as 25)"),
        ("trades goldman sachs", "every trade of an investor on its own line, newest first (same as 29)"),
        ("daily goldman sachs", "an investor day by day, with the low, high and average price of each stock (same as 30)"),
        ("infra larsen toubro", "infrastructure projects of a company; also a question: infra metro projects in Gujarat (same as 28)"),
        ("research mukul agrawal", "everything tied to a name, on a globe in the browser: news, money, boards, trades, price moves (same as 31)"),
        ("financials TCS", "income statement, balance sheet and cash flow (same as 26)"),
        ("summary TCS", "its recent filings, each in a sentence or two (same as 27)"),
        ("news TCS", "one command for one company; also price, deals, filings,"),
        ("", "results, shareholding, actions, company, futures, options"),
        ("index nifty 50", "an index, day by day;  index  lists them all"),
        ("ipos 2024", "public issues of a year"),
        ("21", "news feed: live line by line, as a table, the sources;  news live,  news table TCS"),
        ("22", "live stock price, second by second;  live TCS,  quote TCS"),
    ]),
    ("Tables and files", [
        ("13", "pick a table from the list, then show or save it;  13 deals"),
        ("tables", "every table: rows and what is in it"),
        ("14", "the files you saved;  files show 1,  files open 1,  files delete 1"),
        ("sql SELECT * FROM deals LIMIT 5", "run one query"),
        ("db", "type several queries; .tables lists the tables"),
        ("refresh", "add newly downloaded files to the database"),
        ("cache", "what is kept to be quick;  cache clear  removes it"),
    ]),
    ("Download and updates", [
        ("status", "progress, schedule, database size (same as 1)"),
        ("dashboard", "the same, live; Ctrl+C closes it"),
        ("downloads", "what is being downloaded now, with bars (same as 24)"),
        ("download start", "start or continue; also: download stop, download log"),
        ("download bse", "only what BSE has, also next to the full download;  download bse-stop"),
        ("update", "fetch what is new now"),
        ("schedule", "show automatic updates; also: schedule on, schedule off"),
    ]),
]
COMPANY = [
    ("Look at {T}", [
        ("3", "profile: latest price, results, filings, deals, news"),
        ("4", "prices;  4 10 = last 10 days;  4 2024-01-01 = since that day"),
        ("5", "block and bulk deals;  5 365 = last 365 days;  5 all = every year"),
        ("6", "corporate filings: board meetings, results, offers ... with links;  6 10 = announcements of 10 days"),
        ("23", "Insiders and ratings: from BSE, insider trading, pledged shares, large holders, credit ratings, votes, directors, peers"),
        ("7", "news;  7 2 = last 2 days;  news --all  also shows market round-ups and repeats"),
        ("21", "news feed of {T}: live line by line, or as a table"),
        ("22", "live price of {T} on NSE and BSE, second by second;  quote  shows it once"),
        ("open 3", "open number 3 of the last list of news or filings in your browser"),
        ("8", "results of every quarter and year"),
        ("26", "financials: income statement, balance sheet, cash flow, by quarter"),
        ("28", "infrastructure projects and orders of {T}"),
        ("31", "HedgeDelta Research on {T}: who is tied to it, news, forecast"),
        ("27", "recent filings, each in a sentence or two;  27 90 = last 90 days"),
        ("9", "shareholding: promoters and public"),
        ("10", "dividends, splits, bonuses"),
        ("11  12", "futures and options of the latest day; add --from 2024-01-01 for more"),
        ("17", "SQL, with a query for {T} ready"),
    ]),
    ("The same in words", [
        ("prices --adjusted", "adjusted for splits and dividends; add --from 2024-01-01"),
        ("news 7", "also: deals, filings, results, shareholding, dividends"),
        ("sql SELECT * FROM deals LIMIT 5", "any query"),
    ]),
    ("Move around", [
        ("2", "search another company by ticker or name;  2 tata motors"),
        ("{other}", "switch to another company, by ticker or name"),
        ("b", "back to the first menu; its numbers, such as 13 and 14, work here too"),
    ]),
]
SAVE = ("Save to a file", [
    ("s", "save the list you just saw, in your own folder; it shows where"),
    ("{save}", "save without showing; .csv and .xlsx open in Excel, .parquet is for Python"),
    ("files", "everything you saved; it asks before replacing a file"),
])
LOGIN = ("Your login", [("whoami", "who is logged in, and your tier"), ("passwd", "change your password"), ("email", "see or change your email"), ("logout", "end the login in every tab; otherwise it lasts until the last tab is closed")])
ACCOUNTS = ("Accounts", [("users", "all accounts, with role and last login"), ("passwd ravi", "give ravi a new password"),
                         ("tiers", "the tiers: price, what they open, how many have them"), ("tier ravi 299 --until 2027-03-31", "give a tier until that day;  tier ravi  shows it,  tier ravi none  takes it away"),
                         ("role ravi root", "let ravi do everything;  role ravi user  takes it back"), ("deluser ravi", "delete the account"),
                         ("list ravi", "the companies ravi may see; root sees every company"), ("assign ravi TCS INFY", "add companies to that list;  unassign ravi TCS  takes one off"),
                         ("lock ravi", "ravi can no longer change the list;  unlock ravi"),
                         ("delta-admin reset-password root", "in the Terminal or Command Prompt, not here: if root forgot the password")])
MINE = ("Your companies", [("1", "the companies you can open; pick one by its number"), ("15", "add a company; or type  add TCS INFY"), ("16", "take one off; or type  remove TCS"),
                           ("search tata", "find any company by ticker or name")])
LISTS = ("In a long list", [("b  or  q", "close the list"), ("Enter  Space", "next line, next page"), ("Up arrow  /word", "back up, find a word")])
KEYS = ("Any time", [("0", "menu"), ("Ctrl+N", "a new tab at this place, from anywhere in Windows Terminal"), ("t 5  t INFY", "the same in words: a number, command or company in a new tab"), ("info news", "more about one command"), ("commands", "every command as one table, to sort and search"), ("q  b  Ctrl+C", "inside a question: cancel it"), ("q", "quit delta; it asks first"), ("Up arrow  Tab", "earlier commands, complete a word")])

EXAMPLES = {
    "commands": ["commands", "commands deal"], "upcoming": ["upcoming", "upcoming 3", "upcoming oswal"], "sectors": ["sectors", "sectors 5", "sectors cement", "sectors all"], "hft": ["hft RELIANCE", "hft TCS --strategy imbalance", "hft RELIANCE --replay"], "listings": ["listings", "listings --now"], "investments": ["investments TCS"], "blockages": ["blockages", "blockages sea", "blockages roads", "blockages borders"],  "optdesk": ["optdesk", "optdesk chain BANKNIFTY", "optdesk build NIFTY --strategy iron-condor --capital 500000", "optdesk build NIFTY --legs +1 CE 25300 -1 CE 25500", "optdesk ideas NIFTY --view volatile", "optdesk backtest NIFTY --strategy short-straddle --dte 7", "optdesk paper", "optdesk paper open NIFTY --strategy iron-condor --lots 2", "optdesk paper close 1", "optdesk paper history", "optdesk paper reset --capital 500000"], "portfolio": ["portfolio", "portfolio holders TCS", "portfolio create", "portfolio test growth --from 3y"], "institutions": ["institutions", "institutions fii", "institutions mf", "institutions hdfc bank"], "status": ["status"], "paths": ["paths"], "dashboard": ["dashboard", "dashboard --every 10"], "downloads": ["downloads", "downloads --once"], "download": ["download start", "download stop", "download log", "download bse", "download bse-stop"],
    "update": ["update", "update --only deals,filings"], "schedule": ["schedule", "schedule on", "schedule off"], "refresh": ["refresh"], "cache": ["cache", "cache clear"],
    "search": ["search tata", "search state bank", "search gold --type sgb", "search --type reit"], "company": ["company TCS"],
    "price": ["price TCS", "price TCS --from 2024-01-01 --to 2024-12-31", "price TCS --adjusted --csv tcs.csv"],
    "daily": ["daily goldman sachs", "daily graviton --days 30", "daily svf --csv svf.csv"],
    "trades": ["trades goldman sachs", "trades graviton --days 30", "trades svf --all --csv svf.csv"],
    "research": ["research", "research mukul agrawal", "research tata steel", "research --stop"],
    "infra": ["infra", "infra larsen toubro", "infra compare L&T and Tata Projects", "infra metro projects in Maharashtra", "infra \"NCC\" --csv ncc.xlsx"],
    "weather": ["weather pune", "weather jaipur, rajasthan", "weather india", "weather pune --learn"],
    "transport": ["transport", "transport sea oil india", "transport air mumbai", "transport road mumbai to delhi"],
    "investor": ["investor goldman sachs", "investor \"societe generale\" --all", "investor svf --days 365", "investor svf --csv svf.csv"],
    "deals": ["deals TCS --days 365", "deals --days 7", "deals TCS --days 90 --client \"hdfc mutual\""], "filings": ["filings TCS --days 10", "filings TCS --days all", "filings TCS --type board", "filings TCS --type governance --days 365", "filings TCS --type results --csv results.csv", "filings TCS --type calendar", "filings SWIGGY --type offer --find \"risk factors\"", "filings SWIGGY --type offer --read 1 --page 20"],
    "bse": ["bse TCS", "bse TCS --type pledges", "bse TCS --type votes --days 365", "bse TCS --type peers --csv peers.csv"], "news": ["news TCS --days 2", "news TCS --links", "news live", "news live TCS", "news table", "news table TCS --csv news.csv", "news sources", "news check", "news on", "news off"],
    "financials": ["financials TCS", "financials TCS --type balance", "financials TCS --type quarters", "financials TCS --standalone", "financials TCS --csv tcs.csv"],
    "summary": ["summary TCS", "summary TCS --days 90", "summary TCS --days all --limit 40"],
    "results": ["results TCS"], "shareholding": ["shareholding TCS"], "actions": ["actions TCS"],
    "futures": ["futures TCS", "futures TCS --from 2024-01-01 --to 2024-03-31", "futures NIFTY --csv nifty.csv"], "options": ["options TCS", "options TCS --kind CE --expiry 2026-12-29"],
    "index": ["index", "index nifty 50", "index nifty bank --from 2020-01-01"], "ipos": ["ipos", "ipos 2024"],
    "sql": ["sql SELECT * FROM deals WHERE ticker = 'TCS'", "sql SELECT sector, count(*) FROM companies GROUP BY sector --csv sectors.csv"],
    "db": ["db", "db --check"], "tables": ["tables"], "files": ["files", "files show 1", "files open 1", "files delete 1"], "open": ["open 3"],
    "export": ["export 3", "export daily_prices --ticker TCS --from 2024-01-01 --columns date,close", "export deals", "export deals deals.csv", "export companies nse.csv --where \"exchange_name = 'NSE'\""],
    "quote": ["quote TCS", "quote TCS --json"], "live": ["live TCS", "live delay-check TCS"],
    "whoami": ["whoami"], "email": ["email", "email ravi"], "mytier": ["mytier"], "tiers": ["tiers"], "tier": ["tier ravi 599 --until 2027-03-31 --ref UPI-1234", "tier ravi 299", "tier ravi", "tier ravi none"], "passwd": ["passwd"],
    "users": ["users"], "mylist": ["mylist"], "add": ["add TCS", "add TCS INFY", "add tata motors"], "remove": ["remove TCS"],
    "list": ["list ravi"], "assign": ["assign ravi TCS INFY"], "unassign": ["unassign ravi TCS"], "lock": ["lock ravi"], "unlock": ["unlock ravi"], "role": ["role ravi root", "role ravi user"], "deluser": ["deluser ravi"],
    "collect": ["collect prices --from 2024-01-01"],
}
ROOT_ROWS = {"17": "sql"}  # menu numbers that only root has
NOTES = {
    "weather": ["Options (12), then 3, opens it in a tab of its own. A town, a state or a country; for a state or country the figures are those of its centre point.",
                "The past: the nearest weather station, with ERA5-Land (9 km) and NASA POWER for its gaps. Ahead: seven climate models, corrected against that record, with their range and how far off they were over the last two years.",
                "No one can say a day's weather a year ahead: the models give the likely average and the spread of a month or a year. Events nearby: NASA EONET."],
    "transport": ["Opens in a tab of its own (number 32). Tab changes between sea, air and road; closing it changes nothing here.",
                  "Ships and aircraft are only seen where a volunteer has a receiver. No free source follows single trucks. Live buses: Norway and Boston.",
                  "The ship positions (Open Waters) are free for non-commercial use only, which is why only root has this."],
    "research": ["Opens a page in your browser that only this computer can reach. Ollama reads the news and answers questions here; nothing is sent to an AI service.", "Patterns such as money that goes round, or insider trades before results, are leads from public filings, not proof.",
                 "At the bottom of the page you can ask anything, for example: relationship between Tata Steel and JSW Steel."],
    "infra": ["From official and public papers only: the government's monthly report on central projects, World Bank contracts, and what listed companies tell BSE and NSE about orders. Every line has its source.",
              "Filings are read by rules, not by a person: Read by program. Open the source before you rely on one."],
    "financials": ["From the data files that the company sent to BSE or NSE with its results, since about 2020. Consolidated accounts if the company has them; --standalone shows the company alone.",
                   "In the cash flow statement a minus is money that went out. A dash means that the company gave no figure."],
    "summary": ["NSE writes an AI summary of many filings; that is shortened here. For the others the most telling sentences are taken from the document itself, word for word.",
                "A summary can miss something. open 1 opens the document of number 1."],
    "filings": ["Of filings since December 2026 NSE writes an AI summary of its own; it stands below the text, as NSE wrote it. It can be wrong: check the document.",
                "Offer documents: read 1 shows the text of number 1 of the list, search risk factors finds words in all of the company's. Only documents that someone asked for are fetched, up to 20 MB each."],
    "bse": ["Types: insider, takeover, pledges, depository, pledged, holders, ratings, esg, meetings, votes, people, peers, limits, papers. The first letters are enough.",
            "BSE's website fails now and then; what could not be fetched is said above the list, and the next look tries again.",
            "PAN, addresses and phone numbers of insiders are not saved."],
    "live": ["While the market is open, the price comes from Yahoo Finance as it pushes it, about once a second at most, and everything else from the websites of NSE and BSE every 5 seconds. Yahoo's service is unofficial, for personal use, and may lag behind the exchange: live delay-check TCS measures it.",
             "A second without a trade shows no new price. Every price received while the screen is open is kept in the tables ticks and bars_1s.",
             "When the market is closed it shows the last close. Every single trade needs the feed of a broker."],
    "quote": ["From the websites of NSE and BSE. BSE gives its volume and value rounded, and no upper price limit for many shares."],
    "tier": ["delta takes no payments: you give the tier by hand. --ref keeps the payment reference with it.", "It counts from the user's next command. The last day still counts; after it the user is back to the companies on their list.",
             "Giving a tier again replaces the end date too. Without --until there is no end."],
    "news": ["news live shows each story and filing the moment it is here; inside a company only those that name it. The watcher asks the sources every minute on weekdays from 8:30 to 20:30 IST, else every 5 minutes; it sleeps when the computer sleeps. news sources shows how they are doing.",
             "The sources are the feeds that papers, RBI, SEBI, NSE and BSE publish: titles, summaries and links, not the articles. Of the official papers the first words of the PDF are read too. They are for your own, non-commercial use; check each publisher's terms before passing anything on, selling it, or training a model with it.",
             "The table company_news has one row for each company that a story or filing names. Companies are recognised by name, well known short name or ticker, and a word can be mistaken for a company.",
             "news TCS also looks further back, for up to a year, with Google News. Those headlines are only shown: they are not in the tables or in saved files.",
             "Repeats of a story count as one. Market round-ups are left out unless you add --all."],
    "deals": ["c after a list of deals: pick a client, or search one (c goldman), and see the quantity, average price and crore they bought and sold in it.",
              "*  the same trade appears as a block deal and as a bulk deal: count it once. A saved file has the column Also reported as.",
              "+  the client is in the promoter group, by the company's latest shareholding pattern on NSE. Only exact names are recognised, so a missing + does not prove that the client is an outsider.",
              "NSE and BSE publish deals with a date only. The time below the list, and in saved files, is when delta fetched the rows.",
              "Quantities are grouped the Indian way: 86,00,000. Values are in crore rupees, rounded to 2 decimals."],
    "files": ["Files go to data/exports/<your ID>. A full path, or one starting with ./ or ~, saves elsewhere; such files are not in this list.",
              "CSV files are UTF-8 and marked so that Excel shows ₹ correctly."],
}
HINT = "Type info for all commands."


SHORT = [
    ("4 10", "prices of the last 10 days; also 5 deals, 6 filings, 7 news"),
    ("6 all", "every announcement since listing; also 5 all, 7 all"),
    ("open 3", "open number 3 of the last list in your browser"),
    ("2 tata motors", "switch to another company; tata motors alone works too"),
    ("5 > deals.csv", "save to your folder without showing it"),
    ("b", "back; also cancels a question and closes a long list"),
    ("info news", "more about one command"),
    ("info more", "every command, with your login and the keys"),
]


def short():
    """What goes under the company menu."""
    yield Text()
    yield from columns.commands([("Shortcuts", SHORT[:4]), ("", SHORT[4:])] if app.out.width >= 116 else [("Shortcuts", SHORT)])


def papers(bse: bool = False):
    """What goes under the corporate filings menu, and the one of BSE."""
    yield Text()
    yield from columns.commands([("Shortcuts", [("4 all", "every year, without the question"), ("2 365", "the last 365 days"), ("4 > results.csv", "save to your folder without showing it"),
                                 *([] if bse else [("read 1 20", "the text of offer document 1, from page 20"), ("search risk factors", "words in the offer documents")]), ("b", "back to the company")])])


def screen(ticker: str | None, name: str = ""):
    """Every command available here, as printable parts."""
    groups = [*([MINE] if not auth.full() else []), *(COMPANY if ticker else MAIN), SAVE, LISTS, LOGIN, *([ACCOUNTS] if auth.role == "root" and not ticker else []), KEYS]
    groups = [(title, [r for r in rows if auth.allowed(ROOT_ROWS.get(r[0]) or r[0].split(" ")[0])]) for title, rows in groups]
    if not auth.full():
        groups = [(t, [(a, b.replace("of all companies", "of the companies on your list")) for a, b in rows]) for t, rows in groups]
    fill = {"{T}": ticker or "", "{other}": "INFY" if ticker == "TCS" else "TCS", "{save}": "5 > deals.csv" if ticker else "deals --days 7 > deals.csv"}

    def put(x):
        for k, v in fill.items():
            x = x.replace(k, v)
        return x

    yield Text(f"Commands for {name} ({ticker})" if ticker else f"Commands at {auth.prompt()}", "bold")
    yield Text()
    yield from columns.commands([(put(title), [(put(a), put(b)) for a, b in rows]) for title, rows in groups])


def about(cmd: str, ticker: str | None):
    """Details of one command: what it does, examples, options."""
    sub = app.parser()._subparsers._group_actions[0].choices[cmd]
    yield Text.assemble((cmd, "bold"), f"   {sub.description}")
    yield Text("\nExamples", f"bold {app.LIME}")
    for x in EXAMPLES[cmd]:
        yield Text("  " + (x.replace("TCS", ticker).replace("tcs.csv", f"{ticker.lower()}.csv") if ticker else x))
    if ticker and cmd in ("company", "price", "deals", "filings", "news", "results", "shareholding", "actions"):
        yield Text(f"  At {auth.prompt()}{ticker}>> you can leave the ticker out.", "dim")
    options = [a for a in sub._actions if a.option_strings and a.help != argparse.SUPPRESS and a.dest != "help"]
    if cmd in NOTES:
        yield Text("\nGood to know", f"bold {app.LIME}")
        for x in NOTES[cmd]:
            yield Padding(Text(x.strip()), (0, 0, 0, 2))
    if options:
        yield Text("\nOptions", f"bold {app.LIME}")
        rows = [(", ".join(a.option_strings) + (f" {a.metavar or ('|'.join(a.choices) if a.choices else a.dest.upper())}" if a.nargs != 0 else ""), a.help or "") for a in options]
        pad = max(len(a) for a, _ in rows) + 2
        for a, b in rows:
            row = Table.grid(padding=(0, 0))
            row.add_column(width=pad + 2, no_wrap=True)
            row.add_column()
            row.add_row(Text("  " + a, "bold"), Text(b))
            yield row
