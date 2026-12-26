import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/strategies/fuel"]
import run_fuel as F

CLOSE = "2026-12-24T04:59:00Z"
AT = pd.Timestamp("2026-12-24T02:07:00Z").timestamp()  # the evening run, three hours before the close


def mk(bid, ask, ticker="KXDIESELD-26DEC24-T5.0", size="50"):
    return dict(ticker=ticker, event_ticker=ticker.rsplit("-", 1)[0], close_time=CLOSE, yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), yes_bid_size_fp=size, yes_ask_size_fp=size)


def pick(m, now=AT, held=()):
    return [(side, price) for _, side, price, _, _ in F.picks([m], now, held)]


def test_buys_the_likely_side():
    assert pick(mk(.78, .80)) == [("YES", .80)]
    assert pick(mk(.20, .22)) == [("NO", .80)]


def test_skips_what_was_not_tested():
    assert pick(mk(.48, .50)) == []                       # no favourite
    assert pick(mk(.70, .80)) == []                       # spread too wide
    assert pick(mk(.98, .99)) == []                       # too expensive
    assert pick(mk(0, .90)) == []                         # empty side of the book
    assert pick(mk(.78, .80, size="0")) == []             # nothing on offer
    assert pick(mk(.78, .80), now=AT - 4 * 3600) == []    # seven hours early
    assert pick(mk(.78, .80), now=AT + 2.6 * 3600) == []  # the last half hour


def test_bets_from_the_six_pm_run():
    assert pick(mk(.78, .80), now=AT - 3 * 3600) == [("YES", .80)]     # 23:07 UTC on time
    assert pick(mk(.78, .80), now=AT - 2.5 * 3600) == [("YES", .80)]   # and half an hour late, as GitHub usually is


def test_an_evening_is_bet_once():
    """Later runs are a backup. Topping up an evening that already has bets made nothing in the backtest."""
    other = mk(.88, .90, ticker="KXDIESELD-26DEC24-T4.9")
    assert pick(other, held={"KXDIESELD-26DEC24"}) == []
    assert pick(other, held={"KXDIESELD-26DEC23"}) == [("YES", .90)]


def test_whole_run_from_an_empty_folder(tmp_path, monkeypatch):
    """Buys once, does not buy again on the next run, then books the result."""
    m = dict(mk(.78, .80), event_ticker="KXDIESELD-26DEC24", title="Diesel above $5?", status="active")
    monkeypatch.setattr(F, "HERE", str(tmp_path))
    monkeypatch.setattr(F, "ROOT", str(tmp_path))
    monkeypatch.setattr(F, "LEDGER", str(tmp_path / "data" / "ledger.csv"))
    monkeypatch.setattr(F.time, "time", lambda: AT)
    monkeypatch.setattr(F.K, "markets", lambda s: [m])
    monkeypatch.setattr(F.K, "series_fee", lambda s: ("quadratic", 1.0))
    update = F.ledger.update
    monkeypatch.setattr(F.ledger, "update", lambda df: update(df, market=lambda t: m))
    (tmp_path / "markets").mkdir()

    assert F.main() == 0 and F.main() == 0
    df = pd.read_csv(tmp_path / "data" / "ledger.csv")
    assert len(df) == 1 and df.status[0] == "OPEN" and df.price[0] == .80
    assert abs(df.mtm_pnl[0] - (.78 - .80 - .0112)) < 1e-9  # marked at the bid, after the fee

    m.update(status="finalized", result="yes")
    assert F.main() == 0
    df = pd.read_csv(tmp_path / "data" / "ledger.csv")
    assert len(df) == 1 and df.status[0] == "SETTLED" and abs(df.pnl[0] - (.20 - .0112)) < 1e-9
    assert (tmp_path / "summary.json").exists() and (tmp_path / "markets" / "fuel.html").exists()
