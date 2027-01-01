"""News: the latest, who is in it, and from where."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("news", "News", "the latest news, the companies most in it, and each source")
def news(text, w, h):
    import duckdb

    from ... import app
    items = _news(max(12, h - 16))
    top, srcs = [], []
    f = app.data() / "news.duckdb"
    if f.exists():
        with duckdb.connect(str(f), read_only=True) as c:
            top = c.execute("""SELECT k.ticker, count(*) FROM news_companies k JOIN news n USING (news_id) WHERE n.published_at > (now() - INTERVAL 3 DAY)::TIMESTAMP
                               GROUP BY 1 ORDER BY 2 DESC LIMIT 12""").fetchall()
            srcs = c.execute("SELECT source, count(*) FROM news WHERE published_at > (now() - INTERVAL 3 DAY)::TIMESTAMP GROUP BY 1 ORDER BY 2 DESC LIMIT 12").fetchall()
    side = w // 3
    out = [(1, [(2, _news_panel(items, w * 2 // 3, "Latest", "7 news, 21 feed")),
                (1, Group(panel("Most in the news, 3 days", bars([(t, n) for t, n in top], side - 4)), panel("Sources, 3 days", bars([(s or "?", n) for s, n in srcs], side - 4))))])]
    return out, "news", f"{items[0][0]:%d %b %Y %H:%M}" if items and items[0][0] else ""
