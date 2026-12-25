import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/strategies/cross_venue"]
import pytest

import match
from brain import fees, ledger, page
from brain import kalshi as K


def test_fees():
    assert fees.taker_fee(0.5) == 0.0175  # not rounded up to 2 cents
    assert fees.maker_fee(0.5, "quadratic") == 0
    assert fees.maker_fee(0.5, "quadratic_with_maker_fees") == 0.0044


def trade(p, when="2026-12-20T00:00:00Z"):
    return {"yes_price_dollars": str(p), "created_time": when}


def test_fill_needs_a_trade_strictly_through_the_price():
    assert ledger.fill_time("YES", 0.30, [trade(0.30), trade(0.31)]) is None
    assert ledger.fill_time("YES", 0.30, [trade(0.29)])
    assert ledger.fill_time("NO", 0.40, [trade(0.60)]) is None
    assert ledger.fill_time("NO", 0.40, [trade(0.61)])


def one(status="OPEN", side="YES", price=0.30, fee=0.0):
    return ledger.add(ledger.load("/nonexistent"), [dict(
        opened_utc="2026-12-19T00:00:00Z", strategy="s", series="S", event="S-1", ticker="S-1-A", title="t", side=side,
        kind="maker", price=price, fee=fee, fair=0.5, status=status, filled_utc="", note="")])


def run(df, market, trades=()):
    out, errors = ledger.update(df, market=lambda t: market, trades=lambda t, ts: list(trades))
    assert not errors
    return out.iloc[0]


ACTIVE = {"status": "active", "result": "", "yes_bid_dollars": "0.35", "yes_ask_dollars": "0.45"}


def test_resting_order_is_worth_nothing_until_filled():
    r = run(one("RESTING"), ACTIVE)
    assert r.status == "RESTING" and r.mtm_pnl != r.mtm_pnl


def test_open_position_is_marked_at_the_bid():
    r = run(one("RESTING"), ACTIVE, [trade(0.25)])
    assert r.status == "OPEN" and r.mark == 0.35 and r.mtm_pnl == pytest.approx(0.05)
    assert run(one(side="NO"), ACTIVE).mark == pytest.approx(0.55)


def test_empty_bid_marks_to_zero():
    assert run(one(), dict(ACTIVE, yes_bid_dollars="0.0000")).mark == 0


def test_settlement_including_fee_and_scalar():
    won = {"status": "finalized", "result": "yes", "settlement_value_dollars": "1.0000"}
    assert run(one(fee=0.01), won).pnl == pytest.approx(0.69)
    assert run(one(side="NO", price=0.6), won).pnl == pytest.approx(-0.6)
    half = {"status": "finalized", "result": "scalar", "settlement_value_dollars": "0.5000"}
    assert run(one(), half).pnl == pytest.approx(0.2)


def test_unfilled_order_never_reaches_pnl():
    df, _ = ledger.update(one("RESTING"), market=lambda t: {"status": "finalized", "result": "yes", "settlement_value_dollars": "1.0"}, trades=lambda t, ts: [])
    assert df.iloc[0].status == "UNFILLED" and ledger.stats(df)["realized"] == 0


def test_failed_lookup_is_reported_not_hidden():
    def boom(t):
        raise K.KalshiError("down")
    df, errors = ledger.update(one(), market=boom, trades=None)
    assert errors and df.iloc[0].status == "OPEN"


NOW = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


def poly(slug, bid, ask, names, start="2027-01-10 00:00:00+00"):
    return dict(slug=slug, question=" vs. ".join(names), outcomes=json.dumps(names), bestBid=bid, bestAsk=ask, gameStartTime=start)


def test_nets_never_match_hornets():
    assert match.game_slug("KXNBAGAME-26DEC21PORBKN") == "nba-por-bkn-2026-12-21"
    k = [dict(ticker="KXNBAGAME-27JAN10BKNCHA-BKN"), dict(ticker="KXNBAGAME-27JAN10BKNCHA-CHA")]
    got = {p["market"]["ticker"][-3:]: (p["poly_bid"], p["poly_ask"]) for p in
           match.pair_game(k, poly("nba-bkn-cha-2027-01-10", .29, .31, ["Nets", "Hornets"]), NOW)}
    assert got == {"BKN": (.29, .31), "CHA": (.69, .71)}


def test_games_in_play_are_skipped():
    k = [dict(ticker="KXNBAGAME-26NOV30BKNCHA-BKN")]
    assert match.pair_game(k, poly("nba-bkn-cha-2026-11-30", .29, .31, ["Nets", "Hornets"], "2026-11-30 23:00:00+00"), NOW) == []


@pytest.mark.parametrize("text,key", [
    ("Will the Federal Reserve Hike rates by 0bps at their March 2027 meeting?", ("2027", "march", "hold")),
    ("Will there be no change in Fed interest rates after the March 2027 meeting?", ("2027", "march", "hold")),
    ("Will the Fed decrease interest rates by 25 bps after the March 2027 meeting?", ("2027", "march", "cut25")),
    ("Will the Federal Reserve Hike rates by 25bps at their March 2027 meeting?", ("2027", "march", "hike25")),
    ("Will the Federal Reserve Cut rates by >25bps at their March 2027 meeting?", None),
    ("Will the Fed decrease interest rates by 50+ bps after the March 2027 meeting?", None),
    ("Will the Fed decrease rates by 50bps in March 2027?", None),
])
def test_fed_key(text, key):
    assert match.fed_key(text) == key


@pytest.mark.parametrize("events,shown", [(0, "too few (0 of 30)"), (2, "too few (2 of 30)"), (29, "too few (29 of 30)"), (30, "+2.3")])
def test_evidence_score_waits_for_enough_events(events, shown):
    st = dict(open=0, settled=events, wins=events, losses=0, realized=0.07, events=events, t=2.3)
    assert page.record(st)[-1][1] == shown
