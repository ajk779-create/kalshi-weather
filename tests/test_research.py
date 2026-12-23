import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/research"]
import pandas as pd
import pytest

import hourly
import maker_sim
import poly_test

H = 3600


def quotes(hi, lo):
    base = dict(series="S", fee_type="quadratic", mult=1.0, event="S-1", ticker="S-1-A", cut=20 * H, bid=.40, ask=.44, vol=5, y=0)
    return pd.DataFrame([dict(base, t=8 * H, hi=.99, lo=.01), dict(base, t=12 * H, hi=hi, lo=lo)])


def test_resting_order_ignores_trades_before_it_and_at_its_price():
    x = maker_sim.orders(quotes(hi=.44, lo=.40), 12).query("improve == 0").set_index("order")
    assert not x.filled.any()


def test_resting_order_fills_when_traded_through():
    x = maker_sim.orders(quotes(hi=.45, lo=.40), 12).query("improve == 0").set_index("order")
    assert x.filled["sell YES"] and not x.filled["buy YES"]
    assert x.pnl["sell YES"] == pytest.approx(.44)


def test_sports_cutoff_is_the_start_of_play():
    m = dict(close_time="2026-12-23T03:41:43Z", occurrence_datetime="2026-12-23T04:00:00Z", latest_expiration_time="2026-12-25T01:00:00Z")
    assert hourly.cutoff(m, True) == hourly.ts("2026-12-23T01:00:00Z")
    assert hourly.cutoff(m, False) == hourly.ts("2026-12-23T03:41:43Z")


def test_empty_polymarket_book_is_not_a_price():
    base = dict(id="1", event="e", fee="sports_fees_v3", game=100 * H, sched=100 * H, close=104 * H, y=0)
    flat = pd.DataFrame([dict(base, t=90 * H, p=.5, vol=9999), dict(base, t=95 * H, p=.505, vol=9999)])
    assert poly_test.entries(flat, 2).empty
    real = flat.assign(p=[.40, .42])
    assert len(poly_test.entries(real, 2)) == 2
    assert poly_test.entries(real.assign(vol=10), 2).empty
