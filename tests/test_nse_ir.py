"""NSE's own announcements: what the page says, and each entry once."""
import duckdb
import pytest

from hedgedelta import db, nse_ir, update
from hedgedelta.storage import Store

FILES = "https://nsearchives.nseindia.com//web/"


def row(title, day, *links, size="392KB"):
    a = "".join(f'<a href="{FILES}{u}">{"<img src=x>" if seen else "&nbsp;"}</a>' for u, seen in links)
    return f"<tr><td><p>{title}</p></td><td>{day}</td><td>{a}</td><td><span>{size}</span></td></tr>"


def page(now, archive):
    head = "<tr><th>Subject</th><th>Announcement Date</th><th>Attachment</th><th>File Size</th></tr>"
    return ('<a href="#tab-x1-0">Board Meetings &amp; Others</a><a href="#tab-x1-1">Archives</a><table><tr><td>Menu</td><td>1-Jan-26</td><td></td></tr></table>'
            f'<div id="tab-x1-0"><table>{head}{"".join(now)}</table></div><div id="tab-x1-1"><table>{head}{"".join(archive)}</table></div>')


class Nse:
    """c.nse._transport.request(url).text"""

    def __init__(self, text):
        self.text = text
        self.nse = self._transport = self

    def request(self, url):
        return self


ONE, TWO = row("Outcome &amp; results", "18-Dec-2026", ("a_20261218214404.pdf", True)), row("Change in KMP", "8- Jul- 26", ("old.pdf", False), ("new.pdf", True), size="1.5 MB")
THREE = row("Bonus", "27-July-23", ("b.pdf", True), size="&nbsp;")


def test_the_page():
    d = nse_ir.read(page([ONE, TWO], [THREE]))
    assert list(d["category"]) == ["Board Meetings & Others"] * 2 + ["Archives"] and d["title"][0] == "Outcome & results"
    assert [f"{x:%Y-%m-%d}" for x in d["announcement_date"]] == ["2026-12-18", "2026-07-08", "2023-07-27"] and str(d["file_uploaded_at"][0]) == "2026-12-18 21:44:04"
    assert d["attachment_url"][1].endswith("new.pdf") and d["other_urls"][1].endswith("old.pdf") and list(d["file_size_kb"])[:2] == [392, 1536] and d["file_size"].isna()[2]


def test_each_entry_once(tmp_path):
    s = Store(tmp_path)
    assert nse_ir.collect(Nse(page([ONE, TWO], [THREE])), s) == 3
    first = s.read("nse_ir")
    at = s.path("nse_ir", "announcements").stat().st_mtime_ns
    assert nse_ir.collect(Nse(page([ONE, TWO], [THREE])), s) == 0 and s.path("nse_ir", "announcements").stat().st_mtime_ns == at  # nothing to write
    four = row("New", "19-Dec-26", ("n.pdf", True))
    moved = row("Change in KMP (corrected)", "8-Jul-26", ("new.pdf", True))  # to the archive, with other words
    replaced = row("Outcome &amp; results", "18-Dec-2026", ("a2.pdf", True))
    assert nse_ir.collect(Nse(page([four, replaced], [moved, THREE])), s) == 1
    d = s.read("nse_ir")
    assert len(d) == 4 and d["announcement_id"].is_unique and d["on_page"].all() and list(d["fetched_at"])[:3] == list(first["fetched_at"])
    assert d["category"][1] == "Archives" and d["title"][1].endswith("(corrected)") and d["attachment_url"][0].endswith("a2.pdf")
    twin = row("Bonus", "27-July-23", ("c.pdf", True))  # the same title and day, another file, before the one that is known
    assert nse_ir.collect(Nse(page([four, replaced], [moved, twin, THREE])), s) == 1
    d = s.read("nse_ir")
    assert len(d) == 5 and d["announcement_id"].is_unique and d["announcement_id"][2].endswith("b.pdf") and d["attachment_url"][2].endswith("b.pdf")
    with pytest.raises(RuntimeError):
        nse_ir.collect(Nse("<html>Busy</html>"), s)
    assert len(s.read("nse_ir")) == 5
    b = db.Database(s)
    for _ in range(2):
        b._load("nse_ir", lambda _: b.load_nse_ir(), whole=True)
    assert b.con.execute("SELECT count(*), count(DISTINCT announcement_id), min(announcement_date)::VARCHAR FROM nse_ir_announcements").fetchall() == [(5, 5, "2023-07-27")]
    b.con.execute("INSERT INTO loaded_files VALUES (?, 0)", [db.LAYOUT])
    b.con.close()
    assert db.sync_nse_ir(s) == 0 and duckdb.connect(str(tmp_path / "market.duckdb"), read_only=True).execute("SELECT count(*) FROM nse_ir_announcements").fetchall() == [(5,)]
    assert "nse_ir" in update.DATASETS and "nse_ir" in update.RUN
