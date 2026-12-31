"""Short summaries of filings, and the order of the lines in the financial statements."""
from datetime import datetime, timedelta

from hedgedelta import digest, statements

T = datetime(2026, 12, 11, 10)


def test_the_sentence_that_matters():
    text = ("Dear Sir, Sub: Disclosure under Regulation 30. We wish to inform you that the Board has approved the acquisition of 51% of Foo Pvt. Ltd. for Rs. 120 crore. "
            "Kindly take the same on your record. Yours faithfully, A B, Company Secretary")
    assert digest.gist(text) == "The Board has approved the acquisition of 51% of Foo Pvt. Ltd. for Rs. 120 crore."
    assert digest.gist("Dear Sir, kindly take this on your record.") is None


def test_one_filing_on_both_exchanges_is_shown_once():
    row = lambda at, x, text, ai=None: (at, x, "Updates", None, text, f"https://{x}/1.pdf", ai, None, None)  # noqa: E731
    got = digest.together([row(T, "NSE", "Foo has informed the Exchange about settlement agreement with the Government", "Foo settled."),
                           row(T - timedelta(minutes=3), "BSE", "Settlement agreement executed with the Government"), row(T - timedelta(days=2), "BSE", "Settlement agreement executed with the Government")])
    assert [x["on"] for x in got] == [["NSE", "BSE"], ["BSE"]] and got[0]["ai"] == "Foo settled."


def test_only_the_exchanges_are_asked(tmp_path):
    assert digest.read(tmp_path, "https://example.com/a.pdf", None) is None and digest.read(tmp_path, "https://bseindia.com.evil.org/a.pdf", None) is None


def test_lines_stand_in_the_order_of_print():
    got = [statements.label(e) for e in statements.order("income", ["RevenueFromOperations", "OtherIncome", "Income", "ProfitBeforeTax"])]
    at = [got.index(x) for x in ("Revenue from operations", "Other income", "Total income", "Profit before tax")]
    assert at == sorted(at)
