"""The `delta(root)>> ` prompt: a numbered menu, plus every command typed directly.

Naming a company opens its own prompt, `delta(root)>>INFY>> `, where nothing asks for the ticker again."""
from __future__ import annotations

import re
import shlex
import sys

import duckdb
from rich.text import Text

from . import __version__, app, auth, columns, feeds, files, info, lists, sections, system, tables, tabs, tiers, warm
from .text import ask as ask_line, num
from .app import Stop, err, out

try:
    import readline

    system.rest_at_prompt(readline)
except ImportError:  # no history or completion, everything else works
    readline = None


def own_history(on: bool) -> None:
    """Whether the next line typed goes into the history. The Windows version of readline cannot do this."""
    if readline and hasattr(readline, "set_auto_history"):
        readline.set_auto_history(on)


def open_tab(line: str = "", said: str = "", title: str | None = None) -> None:
    """A new tab at the same company, with this line typed in it."""
    try:
        tabs.new(line, (State.ticker, State.name) if State.ticker else None, State.papers, title)
        if said:
            out.print(Text(said, "green"))
    except (Stop, OSError) as e:
        err.print(Text(f"No new tab: {e}", "red"))


def esc(mode):
    """The Esc key in Windows: one step back, as b does, also out of a question. With something typed it only clears that."""
    def go_back(e) -> bool:
        typed = mode.l_buffer.get_line_text().strip()
        mode.l_buffer.reset_line()
        if typed:
            return False
        mode.l_buffer.set_line("b")
        return True  # as if Enter was pressed

    return go_back


def key_for_tabs() -> None:
    """Ctrl+N opens a new tab, in the middle of a question too. At the prompt, what is typed already is opened there: 5 TCS and Ctrl+N."""
    if system.WINDOWS:
        def new_tab(e) -> bool:
            line = ""
            if State.at_prompt:
                line = mode.l_buffer.get_line_text().strip()
                mode.l_buffer.reset_line()
            open_tab(re.sub(r"^(?:t|tab)\s+", "", line, flags=re.I))
            return False  # the line is not finished: go on typing

        mode = readline.rl.mode
        mode._bind_key("Control-n", new_tab)
        mode._bind_key("Escape", esc(mode))
    elif getattr(readline, "backend", "") == "editline":
        readline.parse_and_bind('bind -s ^N "^At ^M"')
    else:
        readline.parse_and_bind(r'"\C-n": "\C-at \C-m"')


class Back(Exception):
    """Return to the prompt."""


class Home(Back):
    """/ typed: clear the screen and go to the main menu."""


class Instead(Exception):
    """A whole command was typed where a number was asked for: run that."""


class State:
    """The open company, and the last answers, offered again as defaults."""

    ticker: str | None = None
    name = ""
    at_prompt = False  # a command is being typed, not the answer to a question
    bar_above: str | None = None  # the key bar, while it is the line right above the prompt (redrawn live, see background.live)
    papers: str | bool = False  # "filings" or "bse" while that menu of the company is open
    ids = ""  # symbol, code, ISIN of the open company, for the line under its name
    answers: dict[str, str] = {}  # what was typed last, for each question of its own
    last: list[str] | None = None  # the last list shown, for `s`
    investor: str | None = None  # whose portfolio is open
    client: str | None = None  # whose totals are open: the number in the list of clients, or what was searched
    menu_last = False  # the menu is the last thing on the screen: a new window size draws it again
    chose = False  # a numbered entry asked to choose from its own list: when what was chosen has nothing, that list comes back
    child = False  # this window is a tab opened from the first menu: what is typed runs here


def own_tab() -> bool:
    """A screen that opens in a tab of its own does so from the first window; in a tab the first window opened, it runs there."""
    return system.WINDOWS and not State.child


# what stays in the first window when typed at its menu; everything else opens in a tab of its own (Nik, 1 Jan 2027)
STAY = {"b", "back", "..", "/", "clear", "cls", "sql", "sql mode", "sort", "m", "menu", "h", "help", "?"}


def tab_title(line: str) -> str:
    """The name of a tab, in capitals: the menu's name for a number or a name, with what follows it; else what was typed."""
    here = place()
    first, _, rest = line.strip().partition(" ")
    if first.isdigit() and int(first) in here:
        name = here[int(first)][1]
    elif re.fullmatch(r"\d+(\s*,\s*\d+)+", line.strip()):  # 1,4,5
        name, rest = " + ".join(here[int(x)][1] for x in re.findall(r"\d+", line) if int(x) in here) or line, ""
    else:
        s = " ".join(line.lower().split())
        name = next((nm for cmd, nm, *_ in here.values() if nm.lower() == s), None)
        if name:
            rest = ""
        else:
            for n, (cmd, nm, *_) in here.items():
                if cmd == s.split(" ")[0]:
                    name, rest = nm, line.strip().split(None, 1)[1] if " " in line.strip() else ""
                    break
        name = name or line
        rest = "" if name == line else rest
    return " ".join(f"{name} {rest}".upper().split())[:40]


def trail() -> str:
    """Where we are: delta(root)>>LENSKART>>c>>5>> """
    parts = [State.ticker, ("bse" if State.papers == "bse" else "filings") if State.ticker and State.papers else None, *(["investor", State.investor[:30].strip()] if State.investor else []), *(["c", State.client] if State.client else [])]
    return f"{auth.prompt()}{''.join(f'{x}>>' for x in parts if x)} "


def enter(ticker: str, name: str) -> str:
    State.ticker, State.name, State.papers, State.ids, State.client, State.investor = ticker, name, False, "", None, None
    try:
        with app.connect(wait=2) as con:
            nse, bse, isin, kind, live = con.execute("SELECT nse_symbol, bse_code, isin, instrument_type, currently_listed FROM companies WHERE ticker = ?", [ticker]).fetchall()[0]
        State.ids = "   ".join(x for x in (f"NSE {nse}" if nse else "not on NSE", f"BSE {bse}" if bse else "not on BSE", isin and f"ISIN {isin}", kind, "trading now" if live else "not traded now") if x)
    except (Stop, duckdb.Error, IndexError):  # only a heading
        pass
    if sys.stdin.isatty():
        warm.company(app.data(), ticker)
    return ticker


# --------------------------------------------------------------------------- asking
def ask(question: str, default: str | None = None, check=None, complete=None, enter: str = "Enter to skip", again: bool = False, at: str = "") -> str:
    """One answer. Enter takes the default, or goes back to the prompt if there is none. `q`, `b` or Ctrl+C cancels. `at`: ask at this prompt instead."""
    hint = f" [{default}{', your last choice' if again else ''}]" if default else ("" if default is None else f" [{enter}]")
    while True:
        Completer.options = complete
        own_history(False)
        try:
            s = ask_line(at or f"  {question}{hint}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            raise Back from None
        finally:
            Completer.options = None
            own_history(True)
        if not s or s.lower() == "all" and "for all" in enter.lower() and default is not None:  # all: the same as Enter where Enter means all
            if default is None:
                raise Back
            return default
        if s.lower() in ("t", "tab"):  # in the middle of a question too
            open_tab(said="  Opened a new tab. This question is still open here.")
            continue
        if s == "/":
            raise Home
        if s.lower() in ("q", "b") or s.startswith("\x1b"):  # the last one is the Esc key
            raise Back
        try:
            if check:
                check(s)
            return s
        except Instead:
            raise
        except Exception as e:  # noqa: BLE001 - whatever the check says is wrong with the answer
            err.print(Text(f"  {e}", "red"))


def number(s: str) -> None:
    if s.lower() not in ("all", "max") and (not s.isdigit() or int(s) < 1):
        raise ValueError("Type a whole number, for example 30, or all.")


def command_in(s: str) -> str | None:
    """The command, if this is one."""
    first, _, rest = s.partition(" ")
    if first.lower() in ("delta", "hdelta", "imc") and rest:
        return command_in(rest.strip())
    return s if first.lower() in (*commands(), *ALSO, "info", "logout", "tab") or first.lower() == "t" and rest else None


numbers = app.numbers


def choose(*options: str, keys: list[str] = (), groups: list[tuple[str, int]] = (), several: bool = False, title: str = "") -> int | list[int]:
    """The number of one option. `groups`: headings, and how many options stand below each. With several, a list of the numbers:
    1,2,4 or 1-3 picks more than one."""
    State.chose = True
    items = [(str(i), o) for i, o in enumerate(options, 1)]
    parts = []
    for title, n in groups or [("", len(items))]:
        parts.append((title, items[:n]))
        items = items[n:]
    if groups:
        out.print()
    for x in boxed_fit(title or ("Choose" if not groups else "Choose"), columns.menu(parts)):  # as the main menu: in a copper box (Nik, 1 Jan 2027)
        out.print(x)

    low = [k.lower() for k in keys]  # the ticker itself is an answer too

    def valid(s):
        if keys and (m := re.fullmatch(r"(?:t|tab)\s+(\d+)", s, re.I)) and 1 <= int(m[1]) <= len(keys):  # t 3: that company in a new tab
            raise Instead(f"t {keys[int(m[1]) - 1]}")
        if s.lower() not in low and (line := command_in(s)):
            raise Instead(line)
        if several and not s.isdigit() and numbers(s, len(options)):
            return
        if s.lower() not in low and (not s.isdigit() or not 1 <= int(s) <= len(options)):
            if not s.isdigit() and numbers(s, 10 ** 6):
                raise ValueError(f"Pick one here, a number from 1 to {len(options)}." if not several else f"Numbers from 1 to {len(options)}, such as 1,2,4 or 1-3.")
            raise ValueError(f"Type a number from 1 to {len(options)}" + (", or several such as 1,2,4 or 1-3" if several else "") + ", or q to cancel.")

    s = ask("Choose" + (" (1,2,4 or 1-3 for several)" if several else ""), check=valid, enter="q to cancel")
    n = low.index(s.lower()) + 1 if s.lower() in low else int(s) if s.isdigit() else None
    if several:
        return [n] if n else numbers(s, len(options))
    return n


MANY = 15  # companies offered in one list


def open_it(ticker: str, name: str, adding: bool = False) -> str:
    """Open a company. If it is not on this user's list yet, add it: after asking, or at once when that is what they came for."""
    if lists.missing(ticker):
        if lists.of(auth.user)[1]:
            raise Stop(f"{name} ({ticker}) is not on your list. {lists.LOCKED}")
        if not adding and not ask(f"{name} ({ticker}) is not on your list. Add it now? (Y/n)", "", yes_no, enter="Enter for yes").lower() in ("", "y", "yes"):
            raise Back
        lists.put(ticker, name)
    elif adding:
        out.print(Text(f"{name} ({ticker}) is already on your list.", "dim"))
    return enter(ticker, name)


def yes_no(s: str) -> None:
    if s.lower() not in ("y", "yes", "n", "no"):
        raise ValueError("Type y or n.")


def pick_company(text: str, adding: bool = False) -> str | None:
    """Open the company with this ticker, BSE code, ISIN or (part of a) name. None if there is none."""
    app.need_db()
    text = app.bare(text)
    for again in (False, True):
        with app.connect() as con:
            if found := app.by_id(con, text):
                hits, near = [], []
            else:
                hits = app.find(con, text, MANY + 1)
                near = [] if hits else app.similar(con, text, 5)
        if found or hits or again or not app.load_new_companies():  # not there: a newer company list may be downloaded already
            break
        out.print(Text("  Loaded the company list downloaded since the database was built.", "dim"))
    if found:
        return open_it(*found, adding)
    if sure := app.the_one(hits, text):
        return open_it(*sure[:2], adding)
    if not hits and (new := app.listed_since(text)):  # listed after the database was loaded: say so, not "no company"
        out.print(Text(f"  {new}", "#d8c39a"))
        return ""  # said why already
    if not hits:  # not listed, but it may have applied to list: its filings with SEBI
        from . import upcoming as _up
        with app.connect() as con:
            filed = _up.filed(con, text)
        if filed:
            _up.filed_card(filed)
            return ""
        from . import background
        if why := background.not_found(text):  # downloaded but not loaded yet, or the database being rebuilt
            out.print(Text(f"  {why}", "#d8c39a"))
            if not near:
                return ""
    if not hits and (people := investors_named(text)):  # not a company, but someone who trades: say so (Nik, 1 Jan 2027)
        out.print(Text.assemble(("  Investors with that name: ", "#d8c39a"), ", ".join(f"{n} ({num(d)} deals)" for n, d, _ in people[:3]),
                                (f". Type 25 {text} to see them.", "#d8c39a")), soft_wrap=True)
        if not near:
            return ""
    if near:
        out.print(Text(f"  There is no company '{text}'. Suggestions, or q to go back:", "#d8c39a"))
    elif len(hits) > MANY:
        out.print(Text(f"  Many companies match; here are {MANY}. Type q and then more of the name to narrow it down.", "#d8c39a"))
    shown = [(*h[:5], h[5] or "", *h[6:]) for h in (hits or near)[:MANY]]  # a type is missing until everything is loaded
    if not shown:
        return None
    wide = max(len(h[0]) for h in shown)
    name = max(len(h[1]) for h in shown)
    kind = max(len(h[5]) for h in shown)
    kind = 0 if all(h[5] == "Equity" for h in shown) else kind
    picked = choose(*(f"{h[0]:<{wide}}  {h[1]:<{name}}  {h[5] + '  ' if kind else '':<{kind + 2 if kind else 0}}{h[2] or ''}{'' if h[4] else '  (not traded now)'}" for h in shown),
                    keys=[h[0] for h in shown], several=True)
    first, *rest = picked
    if adding:  # every one onto the list
        for n in rest:
            open_it(*shown[n - 1][:2], adding)
        return open_it(*shown[first - 1][:2], adding)
    for n in rest:  # the others each in a tab of their own
        open_tab(shown[n - 1][0])
    if rest:
        out.print(Text(f"  {', '.join(shown[n - 1][0] for n in rest)} opened in new tabs; {shown[first - 1][0]} here.", "green"))
    return open_it(*shown[first - 1][:2], adding)


def investors_named(text: str) -> list:
    """Investors in the deals whose name has these words, most deals first; [] when there is none or the deals cannot be read."""
    if len(text.strip()) < 3:
        return []
    try:
        from . import investor as them

        return sorted(them.search(text, app.ALL, them.places(app.ALL)[0]), key=lambda x: -x[1])
    except Exception:
        return []


def portfolio_shares(most: int = 24) -> list[str]:
    """The shares in the user's portfolios, numbered on screen, so any tab that asks for a company offers them."""
    try:
        from . import portfolio
        held = portfolio.held()
    except Exception:
        return []
    shares = list(held)[:most]
    if shares:
        inner = max(20, min(app.out.width, 160) - 4)
        lines, ln = [], Text()
        for i, t_ in enumerate(shares, 1):
            bit = Text.assemble((f"{i:>2} ", f"bold {app.LIME}"), (f"{t_}   ", CHALK))
            if len(ln) + len(bit) > inner and len(ln):
                lines.append(ln)
                ln = Text()
            ln.append_text(bit)
        lines.append(ln)
        for x in boxed_fit("From your portfolios", lines):
            out.print(x)
    return shares


def from_portfolio(s: str, shares: list[str]) -> str:
    """A number from the list above, as its share; anything else as typed."""
    return shares[int(s) - 1] if s.strip().isdigit() and 0 < int(s) <= len(shares) and len(s.strip()) <= 2 else s


def ask_company(adding: bool = False) -> str:
    shares = [] if adding else portfolio_shares()
    while True:
        s = from_portfolio(ask("Ticker or company name" + (", or a number above" if shares else "") + (" to add" if adding else ""), complete=tickers), shares)
        if t := pick_company(s, adding):
            return t
        if t is None:
            err.print(Text(f"  {app.listed_since(s) or f'There is no company {app.bare(s)!r}. Try another spelling.'}", "red"))


def ask_again(key: str, question: str, default: str, check=None) -> str:
    """A question that offers the last answer to this same question. Each command has its own."""
    State.answers[key] = ask(question, State.answers.get(key, default), check, again=key in State.answers)
    return State.answers[key]


def ask_days(cmd: str, default: str = "30") -> str:
    return ask_again(cmd, "How many days back, or all", default, number)


def ask_file(stem: str) -> str:
    """A name for the file, in the user's own folder."""
    name, n = f"{stem}.csv", 1
    while (files.folder() / name).exists():
        n += 1
        name = f"{stem}_{n}.csv"
    out.print(Text(f"  Saved in {files.folder()}. A name ending in .csv or .xlsx opens in Excel; .parquet is for Python.", "dim"), soft_wrap=True)
    return ask("File name", name, files.place)


# --------------------------------------------------------------------------- the menu
def m_search(t=None):
    ask_company()  # opens it


def m_mine():
    """The list of this user, to open one by its number."""
    have = lists.own()
    if not have:
        raise Stop("Your own list is empty. Type 15 to add a company." if auth.full() else lists.header())
    with app.connect() as con:
        names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [have]).fetchall())
    have = [t for t in have if t in names]
    wide = max(map(len, have))
    return have, names, [n - 1 for n in choose(*(f"{t:<{wide}}  {names[t]}" for t in have), keys=have, several=True)]


def m_open_mine(t=None):
    have, names, picked = m_mine()
    for i in picked[1:]:  # 1,3: the others each in a tab of its own
        open_tab(have[i])
    enter(have[picked[0]], names[have[picked[0]]])


def m_add(t=None):
    if lists.of(auth.user)[1]:
        raise Stop(lists.LOCKED)
    ask_company(adding=True)


def m_remove(t=None):
    if lists.of(auth.user)[1]:
        raise Stop(lists.LOCKED)
    have, _, picked = m_mine()
    return ["remove", *(have[i] for i in picked)]


def m_price(t=None):
    t = t or ask_company()
    start = ask_again("price", "From date (YYYY-MM-DD), or all", "all", lambda s: s.lower() == "all" or app.day(s))
    adjusted = ask_again("adjusted", "Adjusted for splits and dividends? y/n", "n", yes_no).lower().startswith("y")
    return ["price", t, *([] if start.lower() == "all" else ["--from", start]), *(["--adjusted"] if adjusted else [])]


def m_deals(t=None):
    if t:
        return ["deals", t, "--days", ask_days("deals")]
    one = ask("Ticker or company name, or all", "all", complete=tickers)
    if one.lower() != "all" and not pick_company(one):
        raise Stop(f"There is no company '{one}'.")
    return ["deals", *([] if one.lower() == "all" else [State.ticker]), "--days", ask_days("deals")]


def client_totals(text: str = "") -> list[str]:
    """`c` after a list of deals: choose a client of that list, or search one, and see what they bought and sold."""
    last = State.last or []
    if last[:1] != ["deals"]:
        raise Stop("Show deals first, for example 5; then c gives the totals of one client.")
    base, skip = [], False
    for x in last:  # the same company and days
        if not skip and x not in ("--client", "--limit"):
            base.append(x)
        skip = x in ("--client", "--limit")
    a = app.parser().parse_args(base)
    _, res, _, days = feeds.widened(a)
    rows = res.rows
    if days != a.days and rows:  # the list showed earlier deals: their totals
        base = [x for i, x in enumerate(base) if x != "--days" and base[i - 1] != "--days"] + ["--days", "all" if days == app.ALL else str(days)]
    if not rows:
        raise Stop("There are no deals in that list.")
    everyone = feeds.clients(rows)  # a client keeps this number, in a search too
    shown = everyone
    State.client = None

    def open_(name: str) -> list[str]:
        State.client = str(everyone.index(name) + 1) if name in everyone else name
        return [*base, "--client", name]

    while True:
        if (picked := numbers(text, len(everyone))) and len(picked) > 1:  # 2,5: the first here, the others in tabs
            for n in picked[1:]:
                open_tab(shlex.join([*base, "--client", everyone[n - 1]]))
            out.print(Text(f"  {', '.join(everyone[n - 1] for n in picked[1:])}: in tabs of their own.", "green"))
            text = str(picked[0])
        if text.isdigit():  # c 5
            if 1 <= int(text) <= len(everyone):
                return open_(everyone[int(text) - 1])
            err.print(Text(f"  Type a number from 1 to {len(everyone)}, or part of a name.", "red"))
            text = ""
        if text:
            shown = sorted(feeds.find_clients(rows, text), key=everyone.index)
            if len(shown) == 1:
                return open_(shown[0])
            if not shown:
                err.print(Text(f"  No client named like '{text}' in this list.", "red"))
                shown = everyone
        offer, more = shown[:MANY], len(shown) - MANY
        together = shown is not everyone and len(shown) > 1
        for x in columns.menu([("", [*((str(everyone.index(n) + 1), n) for n in offer), *([("all", f"These {len(shown)} together")] if together else [])])], 1):
            out.print(x)
        if more > 0:
            out.print(Text(f"  and {more} more. Type part of a name to find one.", "dim"))
        out.print(Text("  Type a client's number, several like 2,5, or part of the name. b goes back.", "dim"))
        s = ask("Client", at=f"{trail()[:-1]}c>> ")
        if s.lower() == "all" and together:
            return open_(text)
        text = s


def investor(text: str = "", cmd: str = "investor") -> list[str]:
    """Numbers 25 and 29: ask for a name, and choose if several have it. With an investor open, the other number shows the same one."""
    from . import investor as them

    last = State.last or []
    if not text and State.investor and last[:1] != [cmd] and last[:1] and last[0] in INVESTOR:
        return [cmd, *last[1:]]
    State.investor = State.client = None
    where, shown = them.places(app.ALL)[0], []
    at = f"{trail().rstrip()}investor>> "
    if not text:
        out.print(Text("  Type the name of an investor, or part of it, for example: goldman sachs", "dim"))
        text = ask("Investor", at=at)
    while True:
        if text.isdigit() and 1 <= int(text) <= len(shown):
            State.investor = shown[int(text) - 1][0]
            return [cmd, State.investor]
        if shown and not text.isdigit() and (picked := numbers(text, min(len(shown), MANY))):  # 1,4,5 or 2-6: these together
            names = [shown[n - 1][0] for n in picked]
            State.investor = names[0] if len(names) == 1 else f"{len(names)} investors"
            return [cmd, *(x for n in names for x in ("--exact", n))]
        if text.lower() == "all" and len(shown) > 1:
            State.investor = asked
            return [cmd, asked, "--all"]
        found = [] if text.isdigit() else them.search(text, app.ALL, where)
        if len(found) == 1:
            State.investor = found[0][0]
            return [cmd, State.investor]
        if found:
            shown, asked = found, text
            for x in columns.menu([("", [*((str(i), f"{n}  ({num(deals)} deal{'s' * (deals > 1)}, {num(many)} compan{'ies' if many > 1 else 'y'})") for i, (n, deals, many) in enumerate(shown[:MANY], 1)),
                                         ("all", f"These {num(len(shown))} together")])], 1):
                out.print(x)
            if len(shown) > MANY:
                out.print(Text(f"  and {num(len(shown) - MANY)} more. Type more of the name to find one.", "dim"))
            out.print(Text("  Type a number, several like 1,4,5 or 2-6, all, or another name. b goes back.", "dim"))
        else:
            err.print(Text("  " + (f"Type a number from 1 to {min(len(shown), MANY)}, or a name." if text.isdigit() else them.unknown(text, where)), "red"))
        text = ask("Investor", at=at)


def m_news(t=None):
    return ["news", t or ask_company(), "--days", ask_days("news")]


def m_one(cmd):
    """A command that only needs the company."""
    return lambda t=None: [cmd, t or ask_company()]


def m_weather(learn: bool = False):
    """A place, then the weather in a tab of its own; in this window where there are no tabs. `learn`: with the ML and DL forecast."""
    place = ask("Town, state or country (for example: pune, india)")
    line = f"weather {place}" + (" --learn" if learn else "")
    if own_tab():
        open_tab(line, said=f"The weather of {place} opens in a tab of its own.")
        return None
    return line.split()


def m_options(t=None):
    """Number 12. With a company open: its stock options. Otherwise first the other screens, each in a tab of its own, then the
    question for a company. A number opens its screen; a name or ticker shows that company's options."""
    if t:
        return ["options", t]
    screens = [("Transportation", "ships, flights and roads", lambda: transport()),
               ("Blockage routes", "sea chokepoints, India's highways and border crossings", lambda: blockages()),
               ("Weather", "any town, state or country: 5 years back and ahead", m_weather),
               ("Weather, learned forecast", "the same, with ML and DL models trained on the place since 1981", lambda: m_weather(True)),
               ("Options desk", "NIFTY, BANKNIFTY or any F&O stock: chain, Greeks, IV, strategies with their odds, backtests", lambda: optdesk())]
    out.print(Text("Options", f"bold {app.LIME}"))
    for i, (name, what, _) in enumerate(screens, 1):
        out.print(Text.assemble((f"  {i:>3}  ", f"bold {app.LIME}"), (f"{name:<{max(len(s[0]) for s in screens) + 2}}", ""), (what, "#d8c39a")))
    out.print(Text("  Each opens in a tab of its own. Or search a company for its stock options.", "dim"))
    while True:
        s = ask(f"Search company, or 1 to {len(screens)}", complete=tickers)
        if picked := numbers(s, len(screens)):  # 3, or 1,3 for several
            got = None
            for k in picked:
                name, _, go = screens[k - 1]
                if not go:
                    out.print(Text(f"  {name} is not ready yet: it is being built in DeltaFutures.", "#d8c39a"))
                    continue
                args = go()
                got = got or args
            if got or any(screens[k - 1][2] for k in picked):
                return got
            continue
        if c := pick_company(s, False):
            return ["options", c]
        if c is None:
            err.print(Text(f"  {app.listed_since(s) or f'There is no company {app.bare(s)!r}. Try another spelling.'}", "red"))


def m_statements(t=None):
    """Number 26: which statement of the company."""
    t = t or ask_company()
    picked = choose("All of them", "Income statement", "Balance sheet", "Cash flow statement", "Income statement by quarter", several=True)
    made = [["financials", t, *([] if n == 1 else ["--type", ("income", "balance", "cash", "quarters")[n - 2]])] for n in picked]
    for args in made[1:]:  # 2,3: the others each in a tab of its own
        open_tab(shlex.join(args))
    return made[0]


def m_summary(t=None):
    return ["summary", t or ask_company(), "--days", ask_days("summary")]


def m_papers(t=None):
    """Open the menu with every kind of filing of one company."""
    t or ask_company()
    State.papers = "filings"


def m_section(key, cmd="filings"):
    def go(t):
        return [cmd, t, "--type", key, *([] if key in sections.UNDATED else ["--days", ask_days(cmd, "all")])]

    return go


def m_bse(t=None):
    """Open the menu with what BSE has about one company."""
    t or ask_company()
    State.papers = "bse"


def m_company_sql(t):
    out.print(Text("  Tables: deals, daily_prices, daily_prices_adjusted, financial_statements, corporate_actions, announcements ...", "dim"))
    return ["sql", ask("Query", f"SELECT * FROM deals WHERE ticker = '{t}' ORDER BY deal_date DESC")]


def m_sql(t=None):
    if t:
        return m_company_sql(t)
    return ["sql", ask("Query, for example SELECT * FROM deals LIMIT 10")]


def news_table():
    text = ask("Which company, ticker or name", "", lambda s: s and check_company(s), enter="Enter for all")
    return ["news", "table", *text.split()]


def check_company(s: str) -> None:
    with app.connect() as con:
        app.resolve(con, s)


def m_feed(t=None):
    """The news feed: of all companies, or of the open one."""
    who = [t] if t else []
    say = ["Live feed, line by line", "News table", "Sources", *(["Check now"] if auth.role == "root" else [])]
    picked = choose(*say, groups=[("News feed" + (f": {t}" if t else ""), len(say))], several=True)
    for k in picked[1:]:  # 1,3: the others each in a tab of its own
        open_tab(shlex.join(["news", ("live", "table", "sources", "check")[k - 1], *(who if k < 3 else [])]))
    n = picked[0]
    return news_table() if n == 2 and not t else ["news", ("live", "table", "sources", "check")[n - 1], *(who if n < 3 else [])]


def m_live(t=None):
    """Number 22, with what 74 did (Nik, 1 Jan 2027: one place for one thing): the live candles, or the price on both exchanges."""
    n = choose("Candle chart, live, with averages and a line to compare", "Price on NSE and BSE now")
    return market_tab(t or "") if n == 1 else ["live", t or ask_company()]


def m_investor(t=None):
    """Number 25, with 29 and 30: an investor's deals in total, each trade, or day by day."""
    n = choose("All their deals, in total", "Each trade, newest first", "Day by day, with the stock price")
    return investor(cmd=("investor", "trades", "daily")[n - 1])


def m_news_all(t=None):
    """Number 7, with 21: a company's headlines, or the live feed and the news table."""
    n = choose("Headlines" + (f" of {t}" if t else " of a company"), "Live feed, news table, sources")
    return m_news(t) if n == 1 else m_feed(t)


def m_results_all(t=None):
    """Number 26, with 8: results by quarter and year, or the statements."""
    n = choose("Results, by quarter and year", "Statements: income, balance sheet, cash flow")
    return m_one("results")(t) if n == 1 else m_statements(t)


def m_filings_all(t=None):
    """Number 6, with 27: every kind of filing by section, or the filings in short."""
    n = choose("Every kind, by section", "Filings in short, a line or two each")
    return m_papers(t) if n == 1 else m_summary(t)


def m_download(t=None):
    n = choose("Start or resume", "Pause", "Follow the log", "Start or resume", "Pause", "What is downloading now", groups=[("Full download", 3), ("Only BSE data, also at the same time", 2), ("Number 24", 1)])
    return ["downloads"] if n == 6 else ["download", ("start", "pause", "log", "bse", "bse-stop")[n - 1]]


def m_updates(t=None):
    n = choose("Show the schedule", "Update now", "Turn automatic updates on", "Turn automatic updates off", "How it is doing", "Turn it on", "Turn it off", groups=[("Market data", 4), ("News watcher", 3)])
    return (["schedule", "status"], ["update"], ["schedule", "on"], ["schedule", "off"], ["news", "status"], ["news", "on"], ["news", "off"])[n - 1]


def m_export(t=None):
    app.need_db()
    for x in tables.listing():
        out.print(x)
    out.print()
    return ask_table(ask("Number or name", check=tables.pick, complete=tables.names, enter="q to cancel"))


def ask_table(text: str) -> list[str]:
    """What to show of a table. Enter at every question shows all of it."""
    t = tables.pick(text)
    if t == tables.USERS:
        return ["users"]
    args, have, any_ = ["export", t], tables.columns(t), "Enter for all"
    out.print(Text(f"  {t}: press Enter at a question to leave it out.", "dim"))
    if "ticker" in have:
        def known(s):
            with app.connect() as con:
                app.resolve(con, s)

        if s := ask("Company (ticker or name)", "", known, complete=tickers, enter=any_):
            args += ["--ticker", s]
    if tables.ALL[t][1]:
        for flag, q in (("--from", "From date (YYYY-MM-DD)"), ("--to", "To date (YYYY-MM-DD)")):
            if s := ask(q, "", app.day, enter=any_):
                args += [flag, s]
    out.print(Text(f"  Columns: {', '.join(have)}", "dim"))
    if s := ask("Which columns, for example " + ", ".join(have[1:3]), "", lambda s: tables.wanted(t, s), complete=lambda: have, enter=any_):
        args += ["--columns", ",".join(tables.wanted(t, s))]
    if s := ask("How many rows", "", rows_, enter=any_):
        args += ["--limit", s]
    if s := ask("Save to a file (name ending in .csv, .xlsx or .parquet)", "", files.place, enter="Enter to show it here"):
        args.insert(2, s)
    return args


def rows_(s: str) -> None:
    if not s.isdigit() or int(s) < 1:
        raise ValueError("Type a whole number, for example 100.")


def upcoming(text: str = "") -> list[str] | None:
    """Number 33: the issues to come, in a tab of its own; in this window where there are no tabs. `text`: one company in detail."""
    if own_tab():
        open_tab(f"upcoming {text or 'all'}", said="Upcoming opens in a tab of its own.")  # with words, so that tab shows it there
        return None
    return ["upcoming", *text.split()]


def sectors(text: str = "") -> list[str] | None:
    """Number 37: the market by sector, in a tab of its own; in this window where there are no tabs."""
    if own_tab():
        open_tab(f"sectors {text or 'list'}", said="Sectors opens in a tab of its own.")  # with a word, or that tab would open another
        return None
    return ["sectors", *text.split()]


def hft(text: str = "") -> list[str] | None:
    """Number 38: the HFT terminal, in a tab of its own; in this window where there are no tabs."""
    if not text:
        try:
            from . import portfolio
            text = ask_company() if portfolio.held() else ""  # offers the shares of your portfolios by number
        except Exception:
            text = ""
    text = text or State.ticker or "RELIANCE"  # always a word, or the tab would open another
    if own_tab():
        open_tab(f"hft {text}".strip(), said="The HFT terminal opens in a tab of its own.")
        return None
    return ["hft", *text.split()]


def market_tab(text: str = "") -> list[str] | None:
    """Number 74: the live market, a share's candles, in a tab of its own; in this window where there are no tabs."""
    text = text or State.ticker or ask("Share or index (TCS, nifty 50, bank nifty, nifty it, sensex)")
    if not text:
        return None
    if own_tab():
        open_tab(f"candles {text}".strip(), said="The live market opens in a tab of its own.")
        return None
    return ["candles", *text.split()]


def m_indices(t=None) -> list[str] | None:
    """Number 76: the Indian indices and how each did, one in full, a chart, side by side, or an index of your own."""
    n = choose("All Indian indices, by group, with how each did", "One index in full: returns, swing, falls, every month",
               "Chart of one index (candles, averages, a line to compare)", "Side by side: two indices or more", "Make your own index",
               "Your own indices", title="Indices")
    if n == 1:
        return ["indices"]
    if n == 2:
        s = ask("Index (nifty 50, sensex, bank nifty, nifty it, bankex, or one of yours)", "")
        return ["indices", *s.split()] if s else None
    if n == 3:
        s = ask("Index (nifty 50, nifty it, bank nifty, sensex, or my NAME)", "")
        return market_tab(s) if s else None
    if n == 4:
        s = ask("Indices, with commas (nifty 50, nifty it, my banks)", "")
        return ["indices", "compare", *s.split()] if s else None
    if n == 5:
        return ["indices", "make"]
    return ["indices", "mine"]


def blockages(text: str = "") -> list[str] | None:
    """Blockage routes, in a tab of its own; in this window where there are no tabs."""
    if own_tab():
        open_tab(f"blockages {text}".strip(), said="Blockage routes opens in a tab of its own.")
        return None
    return ["blockages", *text.split()]


def optdesk(text: str = "") -> list[str] | None:
    """The options desk, in a tab of its own; in this window where there are no tabs."""
    if own_tab():
        open_tab(f"optdesk {text}".strip(), said="The options desk opens in a tab of its own.")
        return None
    return ["optdesk", *text.split()]


def m_portfolio(t=None):
    """Number 36: long and short in a company, create a portfolio, test one, or the ones saved."""
    from . import portfolio

    while True:
        n = choose("By company: who is long and short", "Create a portfolio", "Test a portfolio", "My portfolios", "Edit a portfolio", "Delete a portfolio")
        if n in (1, 2) or portfolio.saved():
            break
        out.print(Text("You have no portfolio yet. Choose 2 to make one, or b to go back.", "#d8c39a"))
    if n == 1:
        return ["portfolio", "holders", t or ask_company()]
    if n == 3:
        since = ask("From: Enter for the day you bought, or 1y, 3y, 5y back with the same weights", "", enter="since bought",
                    check=lambda s: None if re.fullmatch(r"\d+\s*y|\d{4}-\d\d-\d\d", s.strip().lower()) else (_ for _ in ()).throw(ValueError("1y, 3y, 5y or a date such as 2022-04-01")))
        return ["portfolio", "test", *(["--from", since] if since else [])]
    return ["portfolio", {2: "create", 4: "list", 5: "edit", 6: "delete"}[n]]


def institutions(text: str = "") -> list[str] | None:
    """Number 34: FII and DII, and the mutual funds, in a tab of its own; in this window where there are no tabs."""
    if own_tab():
        open_tab(f"institutions {text or 'all'}", said="Institutions opens in a tab of its own.")
        return None
    return ["institutions", *text.split()]


def transport(text: str = "") -> list[str] | None:
    """Ports, flights and roads in a tab of their own; in this window where there are no tabs."""
    from . import transport as t

    if State.child or not t.tab(text):  # in a tab the first window opened, it runs right there
        return ["transport", *text.split()]
    out.print(Text("Transport is open in its own tab.", "green"))
    return None


def trade(module: str, name: str, takes_text: bool = False):
    """A screen of the trading side (imc/ats), shown in this window; it returns to the menu after."""
    def run(t=None):
        from importlib import import_module

        fn = getattr(import_module(f".ats.{module}", __package__), name)
        try:
            fn(t or "") if takes_text else fn()
        except Stop as e:
            out.print(Text(str(e), "#d8c39a"))
        return None
    return run


ROOT, USER = ("root",), ("user",)
BOTH = ROOT + USER
# number: (command, name, what it asks, whose it is, also in the menu of a company?). A number means the same in every menu and for everyone
# who has it; only 1 differs, the first thing root and a user look at. The names are the ones used everywhere.
MENU = {
    1: {"root": ("status", "Status", lambda t=None: ["status"], False), "user": ("mylist", "My companies", m_open_mine, False)},
    **{n: {who: (cmd, name, fn, inside) for who in whose} for n, cmd, name, fn, whose, inside in [
        (2, "search", "Search", m_search, BOTH, True),
        (3, "company", "Profile", m_one("company"), BOTH, True),
        (4, "price", "Prices", m_price, BOTH, True),
        (5, "deals", "Deals", m_deals, BOTH, True),
        (6, "filings", "Corporate filings", m_filings_all, BOTH, True),
        (7, "news", "News", m_news_all, BOTH, True),
        (8, "results", "Results", m_one("results"), BOTH, True),
        (9, "shareholding", "Shareholding", m_one("shareholding"), BOTH, True),
        (10, "actions", "Dividends and splits", m_one("actions"), BOTH, True),
        (11, "futures", "Futures", m_one("futures"), BOTH, True),
        (12, "options", "Options", m_options, BOTH, True),
        (13, "export", "Tables", m_export, BOTH, True),
        (14, "files", "Saved files", lambda t=None: ["files"], BOTH, True),
        (15, "add", "Add a company", m_add, USER, False),
        (16, "remove", "Remove a company", m_remove, USER, False),
        (17, "sql", "Run SQL", m_sql, ROOT, True),
        (18, "download", "Downloads", m_download, ROOT, False),
        (19, "update", "Updates and schedule", m_updates, ROOT, False),
        (20, "refresh", "Refresh database", lambda t=None: ["refresh"], ROOT, False),
        (21, "newsfeed", "News feed", m_feed, BOTH, True),
        (22, "live", "Live market", m_live, BOTH, True),
        (23, "bse", "Insiders and ratings", m_bse, BOTH, True),
        (24, "downloads", "Current downloads", lambda t=None: ["downloads"], ROOT, False),
        (25, "investor", "Investor", m_investor, BOTH, True),
        (26, "financials", "Results and financials", m_results_all, BOTH, True),
        (27, "summary", "Filings in short", m_summary, BOTH, True),
        (28, "infra", "Infrastructure", lambda t=None: ["infra", *([State.name] if t and State.name else [])], BOTH, True),
        (29, "trades", "Investor, each trade", lambda t=None: investor(cmd="trades"), BOTH, True),
        (30, "daily", "Investor, day by day", lambda t=None: investor(cmd="daily"), BOTH, True),
        (31, "research", "HedgeDelta Research", lambda t=None: ["research", *([State.name] if t and State.name else [])], ROOT, True),
        (32, "transport", "Satellite: ports & routes", lambda t=None: transport(), ROOT, False),
        (33, "upcoming", "Upcoming IPO and FPO", lambda t=None: upcoming(), BOTH, False),
        (37, "sectors", "Sectors", lambda t=None: sectors(), BOTH, False),
        (34, "institutions", "Institutions", lambda t=None: institutions(), BOTH, False),
        (35, "investments", "Investments", m_one("investments"), BOTH, True),
        (36, "portfolio", "Portfolio", m_portfolio, BOTH, True),
        (38, "hft", "Microstructure / Depth", lambda t=None: hft(t or ""), BOTH, True),  # the L2/depth viewer hook; no execution engine runs here
        # The trading side, 39 to 61 (imc/ats): honest status screens until an OMS, a feed and a broker are configured. Nothing here sends an order.
        (39, "ticket", "Order ticket / Blotter", trade("oms_ems", "order_ticket"), ROOT, False),
        (40, "orders", "Active orders / Fills", trade("oms_ems", "active_orders"), ROOT, False),
        (41, "algos", "Exec algos (TWAP/VWAP)", trade("oms_ems", "exec_algos"), ROOT, False),
        (42, "broker", "Broker / FIX connections", trade("oms_ems", "broker"), ROOT, False),
        (43, "secmaster", "Security master & PIT", trade("oms_ems", "security_master", True), ROOT, True),
        (44, "curves", "Yield curve / VIX / SLBM", trade("oms_ems", "curves", True), ROOT, True),
        (45, "runner", "Strategy runner", trade("strategy_backtest", "runner"), ROOT, False),
        (46, "backtest", "Backtest & replay", trade("strategy_backtest", "backtest"), ROOT, False),
        (47, "costs", "Cost / STT / Margin sim", trade("strategy_backtest", "costs", True), BOTH, False),
        (48, "mock", "Paper trade / Mock session", trade("strategy_backtest", "paper"), ROOT, False),
        (49, "factors", "Factor & signal library", trade("strategy_backtest", "factors"), ROOT, False),
        (50, "limits", "Pre-trade limits & caps", trade("risk_compliance", "limits"), ROOT, False),
        (51, "otr", "OTR & rate monitor", trade("risk_compliance", "otr"), ROOT, False),
        (52, "greeks", "Greeks, VaR & exposure", trade("risk_compliance", "greeks"), ROOT, False),
        (53, "surveillance", "ASM / GSM / F&O ban check", trade("risk_compliance", "surveillance"), ROOT, False),
        (54, "algoid", "Algo-ID / Static IP / Auth", trade("risk_compliance", "identity"), ROOT, False),
        (55, "kill", "Kill switch", trade("risk_compliance", "kill"), ROOT, False),
        (56, "positions", "Positions & live PnL", trade("post_trade_ops", "positions"), ROOT, False),
        (57, "recon", "EOD reconciliation", trade("post_trade_ops", "recon"), ROOT, False),
        (58, "nav", "NAV, fees & tax lots", trade("post_trade_ops", "nav"), ROOT, False),
        (59, "tca", "TCA & slippage report", trade("post_trade_ops", "tca"), ROOT, False),
        (60, "audit", "Audit log & alerts", trade("post_trade_ops", "audit"), ROOT, False),
        (61, "health", "Latency & health telemetry", trade("post_trade_ops", "health"), ROOT, False),
        (74, "candles", "Live market (candles)", lambda t=None: market_tab(t or ""), BOTH, True),
        (76, "index", "Indices: how each did, charts, your own", m_indices, BOTH, False),
        (77, "blockages", "Blockage routes", lambda t=None: blockages(), BOTH, False),
        (78, "weather", "Weather", lambda t=None: m_weather(), BOTH, False),
        (79, "optdesk", "Options desk", lambda t=None: optdesk(), BOTH, False),
        (80, "ships", "Live ships and sea lanes", lambda t=None: ["ships"], BOTH, False),
        (81, "projects", "Infrastructure projects", lambda t=None: ["projects"], BOTH, False),
        (75, "ws", "Workspaces", lambda t=None: ["ws", *(["research", t] if t else [])], BOTH, True),
        # every kind of investment, the usual list, each where delta has it
        (62, "stocks", "Stocks", lambda t=None: sectors(), BOTH, False),
        (63, "commodities", "Commodities", lambda t=None: sectors("commodities"), BOTH, False),
        (64, "upcoming", "IPOs", lambda t=None: upcoming(), BOTH, False),
        (65, "fno", "F&O", m_options, BOTH, True),
        (66, "bonds", "Bonds", lambda t=None: sectors("bonds"), BOTH, False),
        (67, "funds", "Mutual funds", lambda t=None: sectors("funds"), BOTH, False),
        (68, "mld", "MLD", lambda t=None: sectors("mld"), BOTH, False),
        (69, "insurance", "Insurance", lambda t=None: sectors("insurance"), BOTH, False),
        (70, "fds", "Corporate FDs", lambda t=None: sectors("fds"), BOTH, False),
        (71, "loans", "Loans", lambda t=None: sectors("loans"), BOTH, False),
        (72, "aif", "AIF", lambda t=None: sectors("aif"), BOTH, False),
        (73, "pms", "PMS", lambda t=None: sectors("pms"), BOTH, False)]},
}
PAPERS = {i: ("filings", name, m_section(key), True) for i, (key, (name, *_)) in enumerate(sections.ALL.items(), 1)}
BSE = {i: ("bse", name, m_section(key, "bse"), True) for i, (key, (name, *_)) in enumerate(sections.BSE.items(), 1)}
BSE |= {i: (cmd, name, fn, True) for i, (cmd, name, fn) in enumerate([("actions", "Dividends and splits", m_one("actions")), ("results", "Results", m_one("results")), ("shareholding", "Shareholding", m_one("shareholding")),
                                                                  ("deals", "Block and bulk deals", m_deals), ("live", "Live stock price", m_live)], len(BSE) + 1)}
BSE_GROUPS = [("Owners and insiders", (1, 2, 6)), ("Pledged shares", (3, 4, 5)), ("Ratings", (7, 8)), ("Meetings", (9, 10)), ("The company", (11, 12, 13, 14)), ("NSE and BSE together", (15, 16, 17, 18, 19))]
ASKS = {**{cmd: fn for x in MENU.values() for cmd, _, fn, _ in x.values() if cmd not in ("status", "downloads", "files", "refresh", "update", "filings", "bse", "deals", "news", "newsfeed", "index", "blockages", "weather", "optdesk")}}  # these four typed alone keep doing what they did
ALSO = {"prices": "price", "profile": "company", "deal": "deals", "filing": "filings", "result": "results", "dividends": "actions", "table": "export", "my": "mylist", "indices": "index", "ipo": "ipos",
        "future": "futures", "option": "options", "file": "files", "summaries": "summary", "infrastructure": "infra", "graph": "research", "statements": "financials", "saved": "files", "newsfeed": "news"}


def everything() -> dict:
    """Every number of this user: {number: (command, name, what it asks, inside a company too?)}"""
    # root's menu for everyone (Nik, 30 Dec 2026): what a user may not do (downloads, accounts) is left out by allowed()
    return {n: x["root"] for n, x in MENU.items() if "root" in x and auth.allowed(x["root"][0])}


def place() -> dict:
    """The numbers shown where we are: the same menu everywhere, except inside the corporate filings."""
    if State.ticker and State.papers:
        return BSE if State.papers == "bse" else PAPERS
    return everything()


# Where each number stands in the menu. The numbers themselves never change. Two rows: research and data, then trading, risk and operations.
# Screens coming in a future version (Nik, 1 Jan 2027): until then they say what they need; their numbers are red.
from .ats import COMING as _COMING  # noqa: E402

PENDING = frozenset(map(str, _COMING))
TRADING = [("Execution (OMS / EMS)", (39, 40, 41, 42)), ("Strategy & Backtest", (45, 46, 47, 48, 49)), ("Risk & Compliance", (50, 51, 52, 53, 54, 55)),
           ("Post-Trade & Ops", (56, 57, 58, 59, 60, 61)), ("Invest in", (63, 66, 67, 68, 69, 70, 71, 72, 73))]
# Merged (Nik, 1 Jan 2027: no two numbers for one thing): 74 into 22, 29 and 30 into 25, 21 into 7, 8 into 26, 27 into 6, 24 into 18,
# and in Invest in 62 (= 37), 64 (= 33) and 65 (= 12). They leave the menu; typed, they still open what they did.
MERGED = frozenset({74, 29, 30, 21, 8, 27, 24, 62, 64, 65})
# Market data split in three (Nik, 1 Jan 2027), and Transport moved to News and events as the satellite view of ports and routes
GROUPS = [("Companies", (1, 2, 3, 37, 15, 16)), ("Investors", (25, 34, 35, 36)), ("Prices and trading", (22, 76, 4, 5, 38)), ("Derivatives and rates", (11, 12, 79, 44)),
          ("Listings and actions", (33, 10, 43)), ("Filings and results", (26, 9, 6, 23)), ("Research", (31, 75)), ("Infrastructure", (28,)), ("News and events", (7, 80, 32, 81, 77, 78)), ("Tables and files", (13, 14, 17)), ("Download and updates", (1, 18, 19, 20))]  # in this order the columns come out of about one height
SAYS = {32: "satellite photos, ships", 80: "tankers, cargo, live AIS", 81: "govt and private, by stage", 76: "charts, P/E history", 77: "sea, roads, borders", 78: "5 years back, ahead", 79: "chain, Greeks, odds", 31: "who is tied to whom", 28: "projects, contractors", 30: "with the stock price", 29: "by date, newest first", 26: "quarters, statements", 27: "a line or two each", 2: "ticker or name", 3: "size, P/E, range", 4: "day by day", 5: "block and bulk", 6: "by section, in short", 7: "headlines, live feed", 8: "quarters, years", 9: "who owns it", 10: "with dates", 11: "latest day", 12: "latest day",
        13: "show or save", 14: "in your folder", 15: "to your list", 16: "from your list", 17: "your own query", 18: "start, stop, log, now", 19: "on, off, now", 20: "load new files", 21: "live feed, table", 22: "candles, price now", 23: "pledges, holders, votes", 24: "what, how far, ===", 25: "totals, trades, days"}  # shown when all fit
EQUITY = ("Companies", "Investors", "Prices and trading", "Derivatives and rates", "Listings and actions", "Filings and results")  # the four boxes of the main menu
RESEARCH = ("Research", "Infrastructure", "News and events")
HELPDB = ("Tables and files", "Download and updates")
# With a company open, only what is about that company.
OF_COMPANY = [("This company", (3, 22, 75, 35, 36, 15, 16)), ("Prices and derivatives", (4, 5, 10, 11, 12, 38)), ("Filings and results", (26, 9, 6, 23)), ("News", (7,)), ("Infrastructure", (28,))]
PAPER_GROUPS = [("From the company", (1, 2, 14, 11)), ("Results and owners", (4, 8, 5)), ("Shares and offers", (3, 12, 7, 10)), ("Rules", (9, 6, 13))]


def menu_parts() -> list:
    """The numbered menu for this place and this user, as printable parts."""
    here = place()
    if State.papers:
        groups = [(title, [(str(n), here[n][1]) for n in numbers if n in here]) for title, numbers in (BSE_GROUPS if State.papers == "bse" else PAPER_GROUPS)]
    else:
        first = "Companies" if not auth.full() else "Download and updates"  # where number 1 belongs
        groups = [(title, [(str(n), here[n][1], SAYS.get(n, "your list" if not auth.full() else "how far, how big")) for n in numbers if n in here and (n != 1 or title == first)])
                  for title, numbers in (OF_COMPANY if State.ticker else GROUPS)]
    back = [("b", "Back", "to the company" if State.papers else "one step")] if State.ticker else []
    groups.append(("Keys", [("s", "Save this list"), *back, ("t", "New tab", "also Ctrl+N"), ("/", "Main menu", "clears the screen"), ("clear", "Clear the screen", "stay here"), ("sort", "Sort the last list", "sort asc -name, sort dec -name"), ("sql", "SQL on this page", "select * from here"), ("0", "Show this menu again"), ("i", "All commands"), ("K", "Kill switch (confirm)", "type HALT"), ("q", "Quit")]))
    if State.ticker and not State.papers:
        groups.insert(-1, ("", []))
        top_note = [Text("Only what is about this company. / goes to the main menu for everything else; another ticker or name opens that company.", "dim")]
    else:
        top_note = []
    if State.ticker:
        top = [Text(f"{State.name} ({State.ticker})" + ({"bse": ": insiders and ratings, from BSE"}.get(State.papers, ": corporate filings") if State.papers else ""), "bold"), *([Text(State.ids, "dim")] if State.ids else [])]
    else:
        top = [Text(tiers.mine(), "bold")] + ([Text(lists.header(), "green")] if lists.header() else [])
    added = ("32", "33", "34", "35", "36", "37", "43", "44", "74", "75")
    from .ats import indicator

    if State.ticker:  # the company's menu in boxes too: what is about it, and the keys beside (Nik, 1 Jan 2027)
        width = app.out.width
        keys = groups.pop()
        main = [g for g in groups if g[1]]
        key = max(len(x[0]) + 1 for _, g in main + [keys] for x in g)
        each = max(max(key + 2 + len(x[1]) for _, g in main + [keys] for x in g), *(len(g[0]) + 1 for g in main + [keys])) + columns.SPACE
        drawn = tiles([*main, *key_tiles(keys[1])], width, key, red=PENDING)
        bar = _bar([Text(top[0].plain)], indicator(), width)
        return [*bar, *[Text(x.plain, QUIET) for x in top[1:]], Text(), *drawn, *[Text(x.plain, QUIET) for x in top_note]]

    width = app.out.width
    keys = groups.pop()
    first = [g for g in groups if g[1]]
    trading = [g for g in [(title, [(str(n), here[n][1]) for n in numbers if n in here]) for title, numbers in TRADING] if g[1]]
    part = lambda names: [g for g in first if g[0] in names]  # noqa: E731
    # each section in a box of its own (Nik, 1 Jan 2027), in the order of the four parts: equity and debt, research, the trading desk, help and the database
    drawn = tiles([*part(EQUITY), *part(RESEARCH), *trading, *part(HELPDB), *key_tiles(keys[1])], width, red=PENDING)
    return [*_bar(top, indicator(), width), *_market(width), Text(), *drawn,
            Text.assemble(("Red", "bold #ff6b68"), (": coming in a future version." + ("   75 or ws opens the workspaces." if width >= 80 else ""), QUIET))]


EDGE = "#8a6f45"      # the box lines: copper, dimmed, still clear on a see-through window
CHALK = "#f0e2c0"     # the names: bright enough on any background
QUIET = "#b8a888"     # what was "dim": the terminal's dim is too faint on a transparent window


def _clear(ln: Text) -> Text:
    """A line of the menu, readable: plain text in chalk, dim text in a lighter tone."""
    ln = ln.copy()
    ln.style = CHALK
    ln.spans = [s._replace(style=QUIET) if str(s.style) == "dim" else s for s in ln.spans]
    return ln


def _bar(top: list, state: str, width: int) -> list[Text]:
    """The top line, as on the workspaces: delta in copper, who you are, the trading state and the time."""
    from datetime import datetime
    t = Text()
    t.append(" delta ", f"bold #0c0e12 on {app.LIME}")
    t.append("  " + top[0].plain, f"bold {app.LIME}")
    right = f"{state}   {datetime.now():%d %b %Y  %H:%M}"
    gap = width - len(t) - len(right) - 1
    t.append(" " * max(2, gap) + right if gap >= 2 else "", QUIET)
    out_ = [t] if gap >= 2 else [t, Text(state, QUIET)]
    return out_ + top[1:]


def _market(width: int) -> list[Text]:
    """One line of the market, from the database: the main indices, their last close and the day's change."""
    try:
        from .workspace.data import _con, _index_rows
        with _con() as con:
            rows = _index_rows(con, ["Nifty 50", "Nifty Bank", "Nifty Midcap 100", "Nifty IT", "India VIX"])
    except Exception:  # noqa: BLE001  no database yet: no line
        return []
    if not rows:
        return []
    t = Text(" ")
    for n, d, c, a, *_ in rows:
        bit = Text.assemble((n.replace("Nifty ", "") if n != "Nifty 50" else "Nifty 50", QUIET), " ", (f"{c:,.2f}", f"bold {CHALK}"), " ",
                            (f"{a:+.2f}%" if a is not None else "", "#4fd18b" if (a or 0) >= 0 else "#ff6b68"), "    ")
        if len(t) + len(bit) > width:
            break
        t.append_text(bit)
    t.append(f"close of {rows[0][1]:%d %b}", QUIET) if len(t) + 16 <= width else None
    return [t]


def _boxed(title: str, lines: list[Text], width: int, pad: int = 4, tall: int = 0) -> list[Text]:
    """Lines in a thin box with its name in copper on the top edge, as the panels of the workspaces.
    `pad`: 4, a line and a space each side; 2, a line; 0, no sides, where the window is too narrow to spare them."""
    inner = width - pad
    left, right = {4: ("│ ", " │"), 2: ("│", "│"), 0: ("", "")}[pad]
    head = Text("╭─ ", EDGE)
    head.append(title.upper(), f"bold {app.LIME}")
    head.append(" " + "─" * max(0, width - len(title) - 5) + ("╮" if pad else "─"), EDGE)
    if not pad:
        head = Text("── ", EDGE) + head[3:]
    out_ = [head]
    for ln in [*lines, *[Text()] * max(0, tall - len(lines))]:  # `tall`: as many lines as the box beside it
        ln = _clear(ln)
        ln.truncate(inner)
        row = Text(left, EDGE)
        row.append_text(ln)
        row.append(" " * (inner - len(ln)) + right, EDGE)
        out_.append(row)
    out_.append(Text(("╰" + "─" * (width - 2) + "╯") if pad else "─" * width, EDGE))
    return out_


def tiles(groups: list, width: int, key: int = 3, red: frozenset = frozenset()) -> list[Text]:
    """Each section in a box of its own (Nik, 1 Jan 2027: "divide each section"), the boxes in even columns that fill the window,
    the sections in their order down each column, and the last box of a column as tall as the others, so the edges meet."""
    key = max([key, *(len(x[0]) + 1 for _, g in groups for x in g)])
    least = max(max(key + 2 + len(x[1]) for _, g in groups for x in g), *(len(title) + 4 for title, _ in groups)) + 6
    cols = max(1, min(len(groups), width // least))
    size = lambda g: len(g[1]) + 2  # noqa: E731  the lines of a box: its options and the two edges
    parts = columns.split(groups, cols, size)
    cols = len(parts)
    widths = [width // cols + (1 if i < width % cols else 0) for i in range(cols)]
    tall = max(sum(map(size, p)) for p in parts)
    blocks = []
    for p, w in zip(parts, widths):
        lines = []
        for i, (title, items) in enumerate(p):
            body = [Text.assemble((f"{k:>{key}}", f"bold {'#ff6b68' if k.isdigit() and int(k) in red else app.LIME}"), ("  " + name_, CHALK)) for k, name_, *_ in items]
            extra = tall - sum(map(size, p)) if i == len(p) - 1 else 0  # the last box reaches the bottom
            lines += _boxed(title, body, w, 4 if w >= 16 else 0, len(body) + extra)
        blocks.append(lines)
    return [Text("").join([b[i] for b in blocks]) for i in range(tall)]


def key_tiles(items: list) -> list:
    """The keys in two boxes, so no box runs much longer than the sections beside it."""
    half = (len(items) + 1) // 2
    return [("Keys", items[:half]), ("More keys", items[half:])]


def halves(keys: tuple) -> list:
    """The keys as two groups, so they stand in the same grid as the groups beside them, in one column or two."""
    half = (len(keys[1]) + 1) // 2
    return [(keys[0], keys[1][:half]), ("", keys[1][half:])]


def boxed_fit(title: str, lines: list[Text]) -> list[Text]:
    """A box just wide enough for these lines (and never wider than the window), as the boxes of the main menu."""
    w = min(app.out.width, max([len(x.plain.rstrip()) for x in lines] + [len(title) + 6]) + 4)
    lines = [x.copy() for x in lines]
    for x in lines:
        x.rstrip()
    return _boxed(title, lines, w, 4 if w >= 24 else 0)


def wipe() -> None:
    """clear: an empty window, the lines above it too; where you are stays the same."""
    out.clear()
    if out.is_terminal:
        out.file.write("\x1b[3J\x1b[H")  # the lines scrolled out of sight as well
        out.file.flush()


def sql_tables() -> None:
    """What SQL can ask in this tab: the tables on the page, then the database's."""
    page = app.page_tables()
    if page:
        out.print(Text("Tables on this page", f"bold {app.LIME}"))
        for name, n, cols in page:
            out.print(Text.assemble((f"  {name:<10}", "bold"), (f"{num(n)} rows: ", "dim"), ", ".join(f'"{c}"' if not re.fullmatch(r"[A-Za-z_]\w*", c) else c for c in cols)))
    else:
        out.print(Text("No table on this page yet. Open a list, then sql again to ask it; here is always the last one shown.", "dim"))
    out.print(Text.assemble(("  commands  ", "bold"), ("every command of delta: kind, section, command, menu number, what it does, options, examples, notes, who", "dim")))
    if auth.allowed("sql"):
        out.print(Text("Tables of the database", f"bold {app.LIME}"))
        out.print(Text("  " + ", ".join([*app.TABLES, *app.EXTRAS]), "dim"))
        out.print(Text("  .schema deals shows a table's columns.", "dim"))
    else:
        out.print(Text("The database's own tables are for accounts with SQL access; the tables on the page are yours to ask.", "dim"))


def sql_mode() -> None:
    """sql: every line after it is SQL, on the tables of this page (here, t1, t2 ...) and, with SQL access, the database, until exit.
    A query may run over several lines; it runs once it is whole, or at a ;"""
    out.print(Text.assemble(("SQL mode. ", f"bold {app.LIME}"), ("Type a query, for example ", "dim"), ("select * from here where Ticker = 'TCS'", "bold"),
                            (". .tables lists the tables, exit or q leaves.", "dim")))
    sql_tables()
    buf = ""
    while True:
        try:
            line = ask_line("sql>> " if not buf else "  ... ")
        except EOFError:
            break
        except KeyboardInterrupt:
            print()
            buf = ""
            continue
        s = line.strip()
        if not buf and s.lower() in ("exit", "q", "quit", ".quit", ".exit", "b", "/"):
            if s == "/":
                home()
            break
        if not buf and s.lower() in (".tables", "tables", ".t"):
            sql_tables()
            continue
        if not buf and (m := re.fullmatch(r"\.?schema\s+(\w+)", s, re.I)):
            page = {k: cols for n, _, cols in app.page_tables() for k in n.split(" = ")}
            if m[1].lower() in page:
                out.print(", ".join(page[m[1].lower()]))
            else:
                answer, said = app.ask_table(f"SELECT column_name, column_type FROM (DESCRIBE {m[1]})", database=True)
                out.print(Text(said, "#d8c39a")) if not answer else app.emit(answer)
            continue
        if not s and not buf:
            continue
        buf = f"{buf}\n{line}" if buf else line
        whole = buf.rstrip().endswith(";") or not s  # a ; or an empty line ends a query
        if not whole and re.search(r"\bfrom\b", buf, re.I) and not re.search(r"(,|\b(select|from|where|and|or|join|on|by|having|not|in|like|as|union|limit))\s*$", buf, re.I):
            try:  # one whole query on a line runs at once
                import duckdb

                duckdb.connect().extract_statements(buf)
                whole = True
            except Exception:  # noqa: BLE001 - not whole yet
                whole = False
        if not whole:
            continue
        query, buf = buf, ""
        answer, said = app.ask_table(query, database=True)
        out.print(Text(said, "#d8c39a"))
        if answer:
            app.emit(answer)
            app.GO_SQL = False
            if app.GO_HOME:
                home()
                break
        out.print()
    out.print(Text("Left SQL mode.", "dim"))


def home() -> None:
    """/: a clean screen with the main menu, as just after logging in."""
    app.GO_HOME = False
    State.ticker, State.papers, State.client, State.investor = None, False, None, None
    out.clear()
    show_menu()


def show_menu() -> None:
    State.menu_last = True
    out.print()
    for x in menu_parts():
        out.print(x)
    out.print()
    out.print(Text("Type a number, or another ticker or company name to switch to it." if State.ticker else "Type a number, a ticker such as INFY, or part of a company name.", QUIET))
    out.print(Text(info.HINT + "\n", "#d8c39a"))


def show_info(about: str = "") -> None:
    """`info`, or `info news` (a number from the menu works too)."""
    about = about.lower()
    if about == "all":
        about = "more"
    if not about and State.papers:
        app.emit([*menu_parts(), *info.papers(State.papers == "bse")])
        return
    if not about and State.ticker:  # short enough to need no paging
        app.emit([*menu_parts(), *info.short()])
        return
    if about in ("", "more"):
        app.emit(info.screen(State.ticker, State.name))
        return
    if about.isdigit() and (x := place().get(int(about)) or everything().get(int(about))):
        about = x[0]
    about = ALSO.get(about, about)
    if not auth.allowed(about):
        raise Stop(auth.DENIED)
    if about not in info.EXAMPLES:
        raise Stop(f"There is no command '{about}'.{closest(about)} Type info for all commands.")
    app.emit(info.about(about, State.ticker))


def closest(word: str) -> str:
    import difflib

    near = difflib.get_close_matches(word.lower(), [*permitted(), *(k for k, v in ALSO.items() if auth.allowed(v)), "logout"], 1, 0.75)
    return f" Did you mean {near[0]}?" if near else ""


# --------------------------------------------------------------------------- history and Tab completion
def commands() -> list[str]:
    return [*app.parser()._subparsers._group_actions[0].choices, "menu", "back", "quit", "clear"]


def permitted() -> list[str]:
    return [c for c in commands() if auth.allowed(c)]


def _background_note() -> str:
    """The background work running now, for the key bar: ⟳ Rebuilding the database 65%."""
    try:
        from . import background
        return background.bar_note()
    except Exception:  # noqa: BLE001 - never in the way of the key bar
        return ""


def short() -> str:
    """The reminder after each command."""
    return "   ".join(["/ Menu", "info", *(["b Back"] if State.ticker or State.client or State.investor else []), *([x for n, x in (("investor", "25 Totals"), ("trades", "29 Each trade"), ("daily", "30 By day")) if n != (State.last or [""])[0]] if State.investor else []), "s Save this list", "Ctrl+N New tab", *(["c Another client" if State.client else "c Client totals"] if (State.last or [])[:1] == ["deals"] else []), "q Quit",
                        *([note] if (note := _background_note()) else [])])


def tickers() -> list[str]:
    if Completer.tickers is None:
        if not app.db_path().exists():
            return []
        with app.connect(wait=0) as con:
            Completer.tickers = [t for (t,) in con.execute("SELECT ticker FROM companies ORDER BY ticker").fetchall()]
    return Completer.tickers


INVESTOR = ("investor", "trades", "daily")
FOR_COMPANY = ("company", "investments", "price", "deals", "filings", "bse", "news", "results", "shareholding", "actions", "futures", "options", "quote", "live", "financials", "summary")
SECOND = {"download": ["start", "pause", "resume", "stop", "log", "bse", "bse-stop"], "schedule": ["on", "off", "status"], "export": tables.names(), "info": list(info.EXAMPLES), "files": ["show", "open", "delete"], "news": list(feeds.WORDS)}


class Completer:
    options = None  # for the question being asked; None at the main prompt
    tickers: list[str] | None = None
    found: list[str] = []

    @classmethod
    def complete(cls, text: str, state: int) -> str | None:
        if state == 0:
            try:
                cls.found = cls.matches(text, readline.get_line_buffer()[:readline.get_begidx()].split())
                if len(cls.found) == 1 and getattr(readline, "backend", "") == "editline":
                    cls.found = [cls.found[0] + " "]
            except Exception:  # noqa: BLE001 - completion must never break typing
                cls.found = []
        return cls.found[state] if state < len(cls.found) else None

    @classmethod
    def matches(cls, text: str, before: list[str]) -> list[str]:
        if cls.options:
            pool = cls.options()
        elif not before:
            pool = permitted() + ["logout", "tab"] + (tickers() if text else [])
        elif len(before) == 1 and before[0] in SECOND:
            pool = [x for x in SECOND[before[0]] if before[0] != "info" or auth.allowed(x)]
        elif before[0] in FOR_COMPANY and (len(before) == 1 or before[-1] == "--symbol"):
            pool = tickers()
        else:
            return []
        return [w for w in pool if w.lower().startswith(text.lower())][:200]


def history(load: bool) -> None:
    if not readline or not sys.stdin.isatty():
        return
    p = auth.history(auth.user)
    try:
        if load:
            readline.clear_history()
            readline.read_history_file(p)
        else:
            readline.set_history_length(1000)
            readline.write_history_file(p)
    except OSError:
        pass


# --------------------------------------------------------------------------- the prompt
def words(line: str) -> list[str]:
    """Split a typed command. A query after `sql` needs no quotes."""
    if m := re.match(r"sql\s+(?![\"'-])(.+)$", line, re.S | re.I):
        q, opts = m.group(1), []
        while o := re.search(r"\s+(--force|--(?:csv|limit)\s+(?:\"[^\"]+\"|'[^']+'|\S+))\s*$", q):
            q, opts = q[:o.start()], shlex.split(o.group(1)) + opts
        return ["sql", q, *opts]
    try:
        w = shlex.split(line)
    except ValueError:  # a lone apostrophe, as in: search dr reddy's
        w = line.split()
    return [w[0].lower(), *w[1:]] if w else []


def with_ticker(args: list[str]) -> list[str]:
    """Fill in the open company, and open a company that is named."""
    cmd, rest = args[0], args[1:]
    if cmd == "news" and rest and rest[0].lower() in feeds.WORDS:  # `news live`; inside a company that of the company
        return ["news", rest[0].lower(), *(rest[1:] or ([State.ticker] if State.ticker and rest[0].lower() in ("live", "table") else []))]
    if cmd == "live" and rest[:1] == ["delay-check"]:
        return [*args, *([State.ticker] if State.ticker and len(args) == 2 else [])]
    if cmd not in FOR_COMPANY or "-h" in rest or "--help" in rest or "--symbol" in rest:
        return args
    named = []
    if rest and rest[0].lower() in ("all", "max"):  # `5 all`: every year; prices show every year anyway
        rest = rest[1:] if cmd == "price" else ["--days", *rest]
    while rest and not rest[0].startswith("-") and not re.fullmatch(r"\d{1,4}|\d{4}-\d\d-\d\d" if not (named or State.ticker) else r"\d{1,5}|\d{4}-\d\d-\d\d", rest[0]):
        named.append(rest.pop(0))
    if named:  # `news infosys 2`, `price tata consultancy`
        if not pick_company(" ".join(named)):
            raise Stop(f"There is no company '{' '.join(named)}'.")
    if not State.ticker and rest and re.fullmatch(r"\d{1,4}|\d{4}-\d\d-\d\d", rest[0]):  # `4 10` in the first menu
        if cmd == "deals":
            return [cmd, "--days", *rest]
        ask_company()
    if not State.ticker:
        return args
    if rest and not rest[0].startswith("-") and cmd not in ("price", "deals", "filings", "news", "summary") and not (cmd in ("futures", "options") and "-" in rest[0]):
        raise Stop(f"{cmd} takes no number of days. For prices type 4 {rest[0]}, for deals 5, filings 6, news 7.")
    if rest and not rest[0].startswith("-"):  # `news 2`, `price 2024-01-01`
        rest = (["--from"] if "-" in rest[0] else ["--rows"] if cmd == "price" else ["--days"]) + rest
    return [cmd, State.ticker, *rest]


def typed(line: str) -> list[str] | None:
    """The command for a line at the prompt. None if there is nothing to run."""
    save = re.search(r"\s*>\s*(\S+\.(?:csv|xlsx|parquet)|\"[^\"]+\")\s*$", line, re.I)  # 5 > deals.csv
    if save:
        line = line[:save.start()].strip()
    if not State.papers and (n := by_name(line)) is not None:  # Stocks, live market, trading desk: a name works as its number
        if n == 0:
            return None
        line = str(n)
    if (picked := numbers(line, 10 ** 4, spaces=False)) and len(picked) > 1 and all(place().get(n) or everything().get(n) for n in picked):
        for n in picked[1:]:  # 1,4,5 at the menu: the first here, the others each in a tab of its own
            open_tab(str(n)) if system.WINDOWS else None
        if system.WINDOWS:
            out.print(Text(f"  {', '.join(map(str, picked[1:]))} " + ("opens in a tab of its own." if len(picked) == 2 else "open in tabs of their own."), "green"))
        line = str(picked[0])
    number_, _, more = line.partition(" ")
    more = more.strip()
    if number_.isdigit() and len(number_) < 5:
        n = int(number_)
        x = place().get(n) or (None if State.papers else everything().get(n))
        if not x:
            if not State.papers and n in MENU:
                raise Stop(auth.DENIED if auth.role != "root" else f"{n} is for users with a list of companies. Root sees every company.")
            raise Stop(f"Type a number from the menu, 0 to {max(place())}.")
        cmd, _, fn, _ = x
        if State.papers:  # 2 365, 4 all
            if not more:
                args = fn(State.ticker)
            elif more.isdigit() or more.lower() in ("all", "max"):
                args = [cmd, State.ticker, *(["--type", list(sections.BSE if cmd == "bse" else sections.ALL)[n - 1]] if cmd in ("bse", "filings") else []), *(["--days", more] if cmd in ("bse", "filings", "deals") else [])]
            else:
                raise Stop(f"Type {n} and a number of days, for example {n} 365, or {n} all.")
        elif not more:
            args = fn(State.ticker)
        elif cmd == "search":  # 2 infosys
            open_company(more)
            return None
        elif cmd == "infra":  # 28 larsen toubro
            args = ["infra", more]
        elif cmd == "ws":  # 75 markets, 75 research TCS
            args = ["ws", *more.split()]
        elif cmd == "research":  # 31 mukul agrawal
            args = ["research", more]
        elif cmd == "transport":  # 32 air mumbai
            args = transport(more)
        elif cmd == "upcoming":  # 33 oswal
            args = upcoming(more)
        elif cmd == "sectors":  # 37 cement
            args = sectors(more)
        elif cmd == "institutions":  # 34 mf
            args = institutions(more)
        elif cmd == "portfolio":  # 36 TCS: who is long and short in it; 36 create, 36 test
            args = ["portfolio", *(more.split() if more.split()[:1] and more.split()[0].lower() in ("create", "test", "show", "delete", "list", "holders", "edit") else ["holders", more])]
        elif cmd in INVESTOR:  # 25 goldman
            args = investor(more, cmd)
        elif cmd == "export":  # 13 deals
            return ask_table(more)
        elif cmd in FOR_COMPANY:
            args = with_ticker([cmd, *words("x " + more)[1:]])
        elif cmd in ("add", "remove", "files", "sql"):  # 15 TCS
            return typed(f"{cmd} {more}")
        elif cmd in ("secmaster", "costs", "curves"):  # 43 TCS 2024-06-30, 47 futures 500000 505000 40
            return place()[int(n)][2](more)
        else:
            raise Stop(f"{n} takes nothing after it. Type info {n} for what it can do.")
    elif State.ticker and State.papers == "filings" and (found := offer_words(line)):
        args = found
    else:
        args = [m[1].lower(), m[2]] if (m := re.match(r"(infra|research)\s+(?!-)(.+)", line, re.I)) and "--" not in line else words(line)  # a question needs no quotes
        args[:1] = [ALSO.get(args[0], args[0])]
        if not auth.allowed(args[0]):
            raise Stop(auth.DENIED)
        if args[0] not in commands():
            args = other(line)
        elif args[0] == "search" and len(args) > 1 and not any(x.startswith("--") for x in args):
            open_company(" ".join(args[1:]))
            return None
        elif args[0] in INVESTOR and (State.investor or len(args) > 1) and not any(x.startswith("--") for x in args):
            args = investor(" ".join(args[1:]), args[0])
        elif args[0] == "add" and len(args) > 1 and auth.role != "root" and "," not in line:  # a name with several matches: choose
            with app.connect() as con:
                one = not all(app.by_id(con, w) for w in args[1:]) or len(args) == 2
            if one:
                if not pick_company(" ".join(args[1:]), adding=True):
                    raise Stop(f"There is no company '{' '.join(args[1:])}'.")
                show_menu()
                return None
        elif args[0] == "transport":
            args = transport(" ".join(args[1:]))
        elif len(args) == 1 and args[0] in ASKS and not (State.ticker and args[0] in FOR_COMPANY):
            args = ASKS[args[0]]()  # typed without its details: ask for them
        else:
            args = with_ticker(args)
    if args and save:
        if args[0] == "news" and not savable(args):
            raise Stop(feeds.READING.format(args[1] if len(args) > 1 else State.ticker or "TCS"))
        if not savable(args):
            raise Stop("This one cannot be saved to a file.")
        args = saved(args, save.group(1).strip('"'))
    return args


BOXES = {"equity and debt": EQUITY, "research": RESEARCH, "trading desk": tuple(g for g, _ in TRADING), "help and database": HELPDB}


def by_name(line: str) -> int | None:
    """A menu name typed instead of its number (Nik, 1 Jan 2027): the number; 0 when it named a box or a group, whose
    options were shown; None when it is no name (a command, a ticker or a company goes on as before)."""
    s = " ".join(line.lower().split())
    if not s or s.isdigit():
        return None
    here = place()
    for n, (cmd, name, *_) in here.items():
        if name.lower() == s:
            return n
    if s in commands() or s in ALSO:
        return None
    boxes = {**BOXES, **{w: v for k, v in BOXES.items() for w in k.split() if w != "and"}}
    titles = {g.lower(): (g,) for g, _ in GROUPS + TRADING}
    want = boxes.get(s) or titles.get(s)
    if not want:
        return None
    groups = [(g, [(str(n), here[n][1]) for n in ns if n in here]) for g, ns in GROUPS + TRADING if g.lower() in {w.lower() for w in want}]
    for x in columns.menu([g for g in groups if g[1]], red=PENDING):
        out.print(_clear(x))
    out.print(Text("Type a number or a name from these.", QUIET))
    return 0


def by_part(line: str) -> list[tuple[int, str]]:
    """Menu options whose name has these letters: stock, candle, fund."""
    s = line.lower().strip()
    if len(s) < 3:
        return []
    return [(n, name) for n, (cmd, name, *_) in sorted(place().items()) if s in name.lower()]


def offer_words(line: str) -> list[str] | None:
    """In the corporate filings: `read 2`, `read 2 35` and `search risk factors` are about the offer documents."""
    if m := re.fullmatch(r"read\s+(\d+)(?:\s+(?:page\s+)?(\d+))?", line, re.I):
        return ["filings", State.ticker, "--type", "offer", "--read", m[1], *(["--page", m[2]] if m[2] else [])]
    if m := re.fullmatch(r"(?:search|find)\s+(.+)", line, re.I):
        return ["filings", State.ticker, "--type", "offer", "--find", m[1].strip("\"'")]
    return None


def other(line: str) -> None:
    """Not a command: a ticker, a misspelt command, or part of a company name."""
    app.need_db()
    with app.connect() as con:
        known = app.by_id(con, line) or len(line) > 2 and con.execute(  # a word of some company name starts like this
            "SELECT 1 FROM companies WHERE contains(' ' || lower(company_name), ' ' || ?) LIMIT 1", [line.lower()]).fetchall()
    if not known and (hits := by_part(line)):  # part of a menu name: that option, or the ones to choose from
        if len(hits) == 1:
            n = hits[0][0]
            return place()[n][2](State.ticker)
        raise Stop(f"'{line}' is in " + ", ".join(f"{n} {name}" for n, name in hits[:8]) + ". Type the number or the whole name.")
    if not known and (near := closest(line)):
        raise Stop(f"Unknown command '{line}'.{near} Type info for all commands.")
    open_company(line)


def open_company(text: str) -> None:
    picked = pick_company(text)
    if picked == "":  # not opened, and it said why already
        return
    if not picked:
        from . import background
        why = background.not_found(text)  # downloaded but not loaded yet, or the database being rebuilt: say so
        raise Stop(f"Unknown command or company '{text}'." + (f"\n  {why}" if why else " Type info for all commands."))
    show_menu()


def savable(args: list[str]) -> bool:
    return (args[0] in ("price", "deals", "filings", "bse", "results", "shareholding", "actions", "futures", "options", "index", "ipos", "sql", "export", "investor", "trades", "daily", "financials", "infra") and args != ["infra"] or args[:2] == ["news", "table"]) and "--csv" not in args and not {"--read", "--find"} & set(args) and not (args[0] == "export" and len(args) > 2 and not args[2].startswith("-"))


def saved(args: list[str], file: str) -> list[str]:
    return [*args[:2], file, *args[2:]] if args[0] == "export" else [*args, "--csv", file]


def save_last() -> list[str]:
    if not State.last:
        raise Stop("Show a list first, for example prices or deals; then s saves it.")
    cmd = State.last[0]
    if cmd == "news" and not savable(State.last):
        raise Stop(feeds.READING.format(State.last[1]))
    who = State.last[1] if len(State.last) > 1 and not State.last[1].startswith("-") else "all"
    return saved(State.last, ask_file({"sql": "query", "export": who, "news": "company_news", "investor": re.sub(r"\W+", "_", who).strip("_")[:40] + "_investor", "trades": re.sub(r"\W+", "_", who).strip("_")[:40] + "_trades", "daily": re.sub(r"\W+", "_", who).strip("_")[:40] + "_daily", "infra": re.sub(r"\W+", "_", who).strip("_")[:50] + "_infra"}.get(cmd, f"{who}_{cmd}")))


def execute(args: list[str]) -> int | None:
    """Run one command; whatever goes wrong, come back to the prompt. 0 if all went well."""
    code = None
    own_history = args[0] == "db"
    if own_history:
        history(load=False)
        if readline:
            readline.clear_history()
            readline.set_completer(None)
    try:
        code = app.main(args)
    except SystemExit:  # wrong options (already explained), or the end of `update`
        pass
    except KeyboardInterrupt:
        print()
    except Exception as e:  # noqa: BLE001
        err.print(Text(f"Something went wrong: {type(e).__name__}: {e}", "red"))
    finally:
        if own_history and readline:
            readline.set_completer(Completer.complete)
            history(load=True)
    if args[0] == "remove" and State.ticker and lists.missing(State.ticker):
        State.ticker, State.papers = None, False
    if args[0] in ("refresh", "update"):
        Completer.tickers = None
    return code


def run(first: dict | None = None) -> int:
    """Log in or register, use the prompt, and after `logout` start again. `first`: what a new tab should show."""
    from . import system
    system.full_screen()
    again = False
    while True:
        if not again and tabs.join():
            out.print(f"\nYou are logged in as {auth.user}, as in your other delta window.", style="green", highlight=False)
        elif auth.start():
            tabs.keep()
        else:
            return 0
        again = True
        try:
            if not session(first):
                return 0
            first = None
        finally:
            tabs.leave()
            auth.logout()


def sure_to_quit() -> bool:
    if not sys.stdin.isatty() and sys.stdin is sys.__stdin__:  # commands from a file or a pipe
        return True
    own_history(False)
    try:
        return input("Quit delta? (y/N): ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return True
    except KeyboardInterrupt:
        print()
        return False
    finally:
        own_history(True)


def welcome():
    """What is new to know before the first menu: how fresh the data is, how far the download."""
    yield Text(f"delta {__version__}", f"bold {app.LIME}")
    yield Text("Sources: NSE, BSE and news publishers' feeds. " + (app.loaded_at() if app.db_path().exists() else "No database yet."), "dim")
    try:
        if said := app.resume_download():
            yield Text(said, app.LIME)
    except Exception as e:  # noqa: BLE001 - the menu comes first
        yield Text(f"The download could not be taken up by itself: {e}. Type download start.", "dim")
    if line := app.download_line():
        yield line
    yield Text("For research and study, not investment advice. The exchanges allow your own use of their data, not passing it on.", "dim")
    seen = app.data() / "_cache" / f"menu_numbers_{auth.user}"
    if not seen.exists():
        if auth.history(auth.user).exists():  # someone who knows the old numbers
            yield Text("The menu numbers have changed: a number now means the same in every menu. 2 to 7 are Search, Profile, Prices, Deals, Filings and News everywhere. "
                       "Words such as news or prices work as before.", "#d8c39a")
        seen.parent.mkdir(parents=True, exist_ok=True)
        seen.touch()


def broken(line: str) -> None:
    """Keep the details of an error for whoever repairs it."""
    import traceback
    from datetime import datetime

    try:
        with (app.PROJECT / "logs" / "errors.log").open("a", encoding="utf-8") as f:
            f.write(f"##### {datetime.now():%Y-%m-%d %H:%M:%S} {line}\n{traceback.format_exc()}\n")
    except OSError:
        pass


_following = False


def follow_the_window() -> None:
    """While the menu waits for a line, a window made wider, narrower, taller or shorter gets the menu drawn again to fit it."""
    import os
    import threading
    import time

    global _following
    if _following or not (out.is_terminal and sys.stdin.isatty()):
        return
    _following = True

    def size():
        try:
            return tuple(os.get_terminal_size(sys.stdout.fileno()))  # wider, narrower, taller or shorter
        except OSError:
            return None

    def watch():
        seen = size()
        while True:
            time.sleep(0.4)
            now = size()
            if now is None or now == seen:
                continue
            time.sleep(0.4)  # still being dragged: wait for it to settle
            if size() != now:
                continue
            seen = now
            if State.at_prompt and State.menu_last:
                try:
                    from .text import ACCENT_CODE

                    out.file.write("\x1b[0m\x1b[2J\x1b[3J\x1b[H")
                    show_menu()  # the console measures the window each time
                    out.file.write(f"{ACCENT_CODE}{trail()}")
                    out.file.flush()
                except Exception:  # noqa: BLE001 - a menu not redrawn is no reason to stop
                    pass

    threading.Thread(target=watch, daemon=True, name="window size").start()


def session(first: dict | None = None) -> bool:
    """The prompt, for the user who logged in. True after `logout`, False after `q`."""
    again = False
    follow_the_window()
    from . import background
    background.live(State, short)
    if auth.allowed("refresh") and app.db_path().exists() and sys.stdin.isatty():  # root: a company new on the exchange is fetched as soon as it shows
        from . import listings

        listings.watch_in_background(app.data())
    if readline:
        readline.set_completer(Completer.complete)
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("bind ^I rl_complete" if getattr(readline, "backend", "") == "editline" else "tab: complete")
        history(load=True)
        try:
            key_for_tabs()
        except Exception:  # noqa: BLE001 - t still opens one
            pass
    State.ticker, State.last, State.answers, State.papers, State.client, State.investor = None, None, {}, False, None, None
    out.print()
    instead = ""  # a command typed at another question
    State.child = bool(first)
    if first:
        if first.get("company"):
            enter(*first["company"])
            State.papers = first.get("papers") or False
        instead = first.get("line") or ""
    else:
        for x in welcome():
            out.print(x)
    if not instead:
        show_menu()
    while True:
        given, instead = instead, ""
        try:
            if app.GO_SQL:  # sql typed in a list
                app.GO_SQL = False
                sql_mode()
            State.at_prompt = True
            tabs.at((State.ticker, State.name) if State.ticker else None, State.papers)
            line = given or ask_line(trail()).strip()
            State.menu_last = False
        except EOFError:
            print()
            if sure_to_quit():
                break
            continue
        except KeyboardInterrupt:
            print("\n(b to go back, q to quit)" if State.ticker else "\n(q to quit)")
            continue
        finally:
            State.at_prompt = False
            State.bar_above = None  # what comes next is printed under the prompt: the bar is no longer the line above
        first, _, after = line.partition(" ")
        if first.lower() in ("delta", "hdelta", "imc") and (after.split() or ["-"])[0].lower() in (*commands(), *ALSO, "info", "logout"):
            line = after.strip()  # `delta status` works here too; `delta corp` is a company
        low = line.lower()
        if tabs.ended():
            out.print("You logged out in another delta window. Log in again.", style="#d8c39a")
            again = True
            break
        try:
            auth.look_up_tier()
        except Stop:
            pass  # the accounts are busy: what was true a moment ago
        if low in ("q", "quit", "exit"):
            if sure_to_quit():
                break
            continue
        if line == "K":  # uppercase only, so that a stray k does nothing; the same as 55
            from .ats import risk_compliance

            risk_compliance.kill()
            out.print()
            continue
        if low == "logout":
            tabs.leave(everywhere=True)
            again = True
            break
        if not line:
            continue
        if m := re.fullmatch(r"(?:t|tab)(?:\s+(.+))?", line, re.I):
            open_tab(m[1] or "", "Opened in a new tab." if m[1] else "Opened a new tab. Type t and a number, command or company to open just that, for example t 5 or t INFY.")
            continue
        if (system.WINDOWS and not State.child and State.ticker is None and not State.papers and not State.client and not State.investor
                and low not in STAY and not low.startswith("sort ") and not re.match(r"(select|with|from)\b", low)):
            name = tab_title(line)  # at the first menu: each thing asked opens in a tab of its own, named in capitals
            open_tab(line, f"{name} opens in a new tab.", name)
            continue
        if State.client and low in ("b", "back", ".."):
            line = low = "c"  # from one client back to the list of them
        elif State.investor and low in ("b", "back", ".."):
            line = low = (State.last or [""])[0] if (State.last or [""])[0] in INVESTOR else "investor"
            State.investor = None  # so that it asks for a name again
        if m := re.fullmatch(r"(?:c|client)\s*>>\s*(.*)", line, re.I):  # typed the way the prompt shows it
            line = f"c {m[1]}".strip()
        if low in ("b", "back", ".."):
            if State.ticker is None:
                out.print("You are at the first menu. Type q to quit, or logout to change the user.", style="#d8c39a")
            if State.papers:
                State.papers = False
            else:
                State.ticker = None
            show_menu()
            continue
        if low == "/":
            home()
            continue
        if low in ("clear", "cls"):
            wipe()
            continue
        if low in ("sql", "sql mode"):
            sql_mode()
            continue
        if re.match(r"(select|with|from)\b", low) and app.SORTABLE and re.search(r"\b(here|t\d+)\b", low):  # SQL on the tables shown
            answer, said = app.ask_table(line)
            out.print(Text(said, "#d8c39a"))
            if answer:
                app.emit(answer)
                if app.GO_HOME:
                    home()
                    continue
                out.print()
            continue
        if low == "sort" or low.startswith("sort "):  # the last table again, sorted
            if not app.SORTABLE:
                out.print("Show a list first; then sort and a column sorts it: " + app.SORT_HELP, style="#d8c39a")
                continue
            again, said = app.sorted_table(app.SORTABLE, line[4:])
            out.print(Text(said, "#d8c39a"))
            if again is not None:
                app.emit(again)
                if app.GO_HOME:
                    home()
                    continue
                out.print()
            continue
        if low in ("0", "menu", "delta", "hdelta", "imc"):
            State.client = State.investor = None
            show_menu()
            continue
        try:
            word, _, more = line.partition(" ")
            if word.lower() in ("info", "help", "h", "i", "?"):
                show_info(more.strip())
                out.print()
                continue
            from_list = False
            if word.lower() in ("c", "client") and (not more or (State.last or [])[:1] == ["deals"]):
                args = client_totals(more.strip().strip("\"'"))
            else:
                State.chose = False
                args = save_last() if low in ("s", "save") else typed(line)
                from_list = State.chose and word.isdigit()
                if low not in ("s", "save"):
                    State.client = None
                    if (args or [""])[0] not in INVESTOR:
                        State.investor = None
            if args:
                code = execute(args)
                if app.GO_HOME:  # / typed in a long list
                    home()
                    continue
                if code not in (0, None) and from_list:
                    out.print()
                    instead = word  # nothing to show: one step up, to the list it was chosen from
                    continue
                if (savable(args) or args[0] == "news" and len(args) > 1) and not {"-h", "--help", "--force"} & set(args):
                    State.last = args
                out.print()
            elif line.isdigit():
                show_menu()
                continue
            else:
                continue
        except Instead as e:
            instead = str(e)
            continue
        except Home:
            home()
            continue
        except Back:
            out.print(Text("Cancelled.", "dim"))
        except (Stop, duckdb.Error) as e:
            err.print(Text(str(e), "red"))
        except Exception as e:  # noqa: BLE001 - never lose the window for one command
            err.print(Text(f"Something went wrong: {type(e).__name__}: {e}", "red"))
            broken(line)
        State.bar_above = short()  # the bar is the line right above the next prompt: kept current while it waits
        out.print(Text(State.bar_above, "dim"))
    history(load=False)
    return again
