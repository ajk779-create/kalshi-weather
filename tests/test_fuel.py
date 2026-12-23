import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/strategies/fuel"]
import run_fuel as F

CLOSE = "2026-12-24T04:59:00Z"
AT = pd.Timestamp("2026-12-24T02:07:00Z").timestamp()  # the evening run, three hours before the close


def mk(bid, ask, ticker="KXDIESELD-26DEC24-T5.0", size="50"):
    return dict(ticker=ticker, close_time=CLOSE, yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), yes_bid_size_fp=size, yes_ask_size_fp=size)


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
    assert pick(mk(.78, .80), now=AT - 3 * 3600) == []    # the 23:07 run, where the edge is weaker
    assert pick(mk(.78, .80), held={"KXDIESELD-26DEC24-T5.0"}) == []
