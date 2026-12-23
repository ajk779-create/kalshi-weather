import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/research"]
import pandas as pd
import pytest

import arbitrage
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
    for missing in (None, float("nan"), ""):
        assert hourly.cutoff(dict(m, occurrence_datetime=missing), True) == hourly.ts("2026-12-23T01:00:00Z")


def test_empty_polymarket_book_is_not_a_price():
    base = dict(id="1", event="e", fee="sports_fees_v3", game=100 * H, sched=100 * H, close=104 * H, y=0)
    rows = lambda ps, vol: pd.DataFrame([dict(base, t=(90 + i) * H, p=p, vol=vol) for i, p in enumerate(ps)])
    assert poly_test.entries(rows([.5, .505, .5, .495, .51], 9999), 2).empty
    assert poly_test.entries(rows([.40, .40, .40, .40, .40], 9999), 2).empty
    assert len(poly_test.entries(rows([.40, .42, .41, .43, .44], 1), 2)) == 2  # final volume must not matter


def rung(strike, bid, ask, prefix="KXT-1", sub="Above", kind="greater"):
    return dict(ticker=f"{prefix}-T{strike}", strike_type=kind, floor_strike=strike, yes_sub_title=f"{sub} {strike}", status="active",
                yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), yes_bid_size_fp="10", yes_ask_size_fp="20")


def test_ladder_arbitrage_needs_a_real_contradiction():
    assert arbitrage.ladders([rung(50, .58, .60), rung(60, .50, .52)]) == []
    assert arbitrage.ladders([rung(50, .48, .50), rung(60, .50, .52)]) == []  # equal prices do not cover fees
    (profit, size, wide, narrow), = arbitrage.ladders([rung(60, .60, .62), rung(50, .48, .50)])
    assert (wide, narrow, size) == ("KXT-1-T50", "KXT-1-T60", 10) and 0 < profit < .10
    assert arbitrage.ladders([rung(50, .48, .50, sub="Heat over"), rung(60, .60, .62, sub="Bulls over")]) == []


def test_exactly_n_markets_are_not_a_ladder():
    exact = [dict(rung(n, b, a, kind="less"), cap_strike=n) for n, b, a in ((5, .99, .995), (7, .005, .01))]
    assert arbitrage.ladders(exact) == []


def test_one_of_buys_no_on_everything_only_above_a_dollar():
    e = dict(event_ticker="E", mutually_exclusive=True, markets=[rung(1, .55, .60), rung(2, .55, .60)])
    no, yes = arbitrage.one_of(e)
    assert no[0] == pytest.approx(.10 - 2 * .0174, abs=1e-3) and yes is None
    assert arbitrage.one_of(dict(e, mutually_exclusive=False)) == (None, None)


def test_early_closing_markets_are_timed_from_the_scheduled_end():
    """A market that closes the moment YES happens must not be entered 'one hour before close'."""
    import find_edges
    day, rows = 86400, []
    for i in range(4):
        end = (i + 1) * day
        for ticker, own, y in ((f"E{i}-hit", end - 10 * 3600 - 7 * i, 1), (f"E{i}-miss", end, 0)):
            for h in range(1, 20):
                rows.append(dict(series="KXQ", category="Climate and Weather", event=f"E{i}", ticker=ticker, cut=own, t=end - h * 3600, bid=.3, ask=.32, y=y))
    d = find_edges.scheduled(pd.DataFrame(rows))
    assert (d.groupby("event").cut.nunique() == 1).all() and (d.cut % day == 0).all()
    assert set(find_edges.snapshot(d, 1).ticker) == {f"E{i}-miss" for i in range(4)}   # the hit had already closed
    assert find_edges.snapshot(d, 12).ticker.nunique() == 8                            # both were still open
